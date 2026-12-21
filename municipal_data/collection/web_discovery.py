"""Optional external discovery. Search hits are leads, never publisher evidence."""
import json
from contextlib import closing
import os
from pathlib import Path, PurePosixPath
import stat
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, unquote, urldefrag
from urllib.request import Request, build_opener, HTTPRedirectHandler

import ledger as L
import scope
from bootstrap import survey_tools
from document_links_2020 import DOCUMENT_SUFFIXES

PROVIDERS=('serper','brave')
LOCK=threading.Lock()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def key(provider):
    L.require(provider in PROVIDERS,'Choose a search provider.')
    path=Path.home()/'.config/municipal-research'/(provider+'.key')
    value=os.environ.get(provider.upper()+'_API_KEY','').strip()
    if not value:
        try:
            info=path.lstat()
            L.require(stat.S_ISREG(info.st_mode) and not info.st_mode&0o077,'Use a private key file (mode 600).')
            value=path.read_text().strip()
        except OSError:
            raise ValueError(f'Missing {provider} key. Set {provider.upper()}_API_KEY or create {path} (mode 600).') from None
    L.require(value.isascii() and value.isprintable() and value and ' ' not in value,'Invalid search key.')
    return value


def serper_balance(token):
    """Account metadata only. The credits on a search response are its cost."""
    req=Request('https://google.serper.dev/account',headers={'X-API-KEY':token,'Accept':'application/json'})
    try:
        with build_opener(NoRedirect).open(req,timeout=8) as response:
            data=json.loads(response.read(65536))
    except HTTPError as exc:
        raise ValueError(f'Serper account check failed (HTTP {exc.code}). Check your key and dashboard.') from None
    except Exception:
        raise ValueError('Serper balance unavailable. Try again or check the dashboard.') from None
    amount=data.get('balance') if isinstance(data,dict) else None
    L.require(type(amount) in (int,float) and 0<=amount<=2**53-1 and int(amount)==amount,
              'Serper did not report a valid credit balance. Check the dashboard.')
    return int(amount)


def balance(db,body):
    provider=body.get('provider')
    L.require(provider in PROVIDERS,'Choose a search provider.')
    ready=configure({'provider':provider})['ready']
    if provider=='serper':
        if not ready:
            return dict(ready=False)
        return dict(ready=True,credits=serper_balance(key(provider)),checked=int(time.time()))

    # Brave rate-limit headers measure quota, not the account's dollar balance.
    # Keep the dashboard reading in thousandths of a dollar ($5 per 1,000).
    if 'milliUSD' in body:
        amount=body['milliUSD']
        L.require(type(amount) is int and 0<=amount<=10**12,'Enter the remaining Brave balance in USD.')
        with db:
            db.execute('BEGIN IMMEDIATE')
            last,busy=db.execute("""SELECT coalesce(max(id),0),count(*) FILTER (WHERE status='running')
                FROM steps WHERE lane='web' AND label='brave'""").fetchone()
            L.require(not busy,'Wait for the current Brave search before updating the balance.')
            db.executemany("INSERT OR REPLACE INTO desk_settings VALUES(?,?)",
                           [('brave.balance',amount),('brave.step',last),('brave.at',int(time.time()))])
    settings=dict(db.execute("SELECT name,value FROM desk_settings WHERE name LIKE 'brave.%'"))
    if 'brave.balance' not in settings:
        return dict(ready=ready)
    calls,unknown=db.execute("""SELECT count(*) FILTER (WHERE status='ok'),
        count(*) FILTER (WHERE status NOT IN ('ok','skipped')) FROM steps
        WHERE lane='web' AND label='brave' AND id>?""",(settings['brave.step'],)).fetchone()
    return dict(ready=ready,checked=settings['brave.at'],calls=calls,unknown=unknown,
                milliUSD=max(0,settings['brave.balance']-5*calls))


# Search hints only. A hit cannot close a gap or establish a document type.
GAP_TERMS={'council':'פרוטוקול מליאה','signed_audit':'דוח כספי מבוקר',
           'budget_book':'ספר תקציב','adoption':'פרוטוקול אישור תקציב',
           'ministry':'משרד הפנים תקציב','planning':'תכנון ובניה','programme':'תכנית עבודה'}
FAMILY_TERMS={'protocols':'פרוטוקול','finance':'תקציב','audit':'ביקורת',
              'planning':'תכנון ובניה','work_plans':'תכנית עבודה','procurement':'מכרזים'}


def query(db,s):
    home,hosts=db.execute('SELECT home,hosts FROM authorities WHERE city=?',(s['city'],)).fetchone()
    hosts=json.loads(hosts)
    host=L.domain(home) if home else ''
    host=host if host in hosts else next(iter(hosts),'')
    L.require(host,'Web search requires an approved municipal domain.')
    terms=' '.join(s['webQuery'].split())
    if not terms:
        targets=scope.coverage_targets(db,s,scope.years(db,s))
        # A specific type or topic should never be narrowed by an unrelated gap.
        clues=' '.join(s['types']+s['topics'])[:200]
        year=s['end']
        if targets and (not clues or s['gap']):
            year,kind=targets[0]
            clues=(GAP_TERMS[kind]+' '+clues).strip()
        if not clues:
            clues=next((FAMILY_TERMS[f] for f in s['families'] if f in FAMILY_TERMS),'')
        terms=f'{clues} {year} filetype:pdf'.strip()
    return f'site:{host} {terms}',hosts


def recent(db,s,q):
    days=s.get('webCacheDays',7)
    if not days:
        return None
    # Include interrupted sends. An unknown acknowledgement can still be billable.
    row=db.execute("""SELECT run,at,status FROM steps WHERE lane='web' AND label=?
        AND status!='skipped' AND at>=? AND json_extract(detail,'$.query')=?
        ORDER BY id DESC LIMIT 1""",(s['webProvider'],time.time()-days*86400,q)).fetchone()
    return dict(row) if row else None


class Hits(list):
    credits=None


def search(provider,q):
    token=key(provider)
    if provider=='brave':
        req=Request('https://api.search.brave.com/res/v1/web/search?'+urlencode(dict(q=q,count=10)),
                    headers={'X-Subscription-Token':token,'Accept':'application/json'})
    else:
        req=Request('https://google.serper.dev/search',data=json.dumps(dict(q=q,gl='il',hl='he',num=10)).encode(),
                    headers={'X-API-KEY':token,'Content-Type':'application/json'})
    try:
        with build_opener(NoRedirect).open(req,timeout=25) as response:
            raw=response.read(5_000_001)
        L.require(len(raw)<=5_000_000,'Search response too large.')
        payload=json.loads(raw)
        rows=payload['web']['results'] if provider=='brave' else payload['organic']
        if not isinstance(rows,list):
            raise ValueError
        hits=Hits(rows[:10])
        if provider=='serper' and type(payload.get('credits')) is int and payload['credits']>=0:
            hits.credits=payload['credits']
        return hits
    except HTTPError as exc:
        raise ValueError(f'{provider} search HTTP {exc.code}. Check provider access and credits.') from None
    except Exception:
        raise ValueError(f'{provider} search unavailable or invalid response.') from None


def discover(ledger,job,q,hosts):
    s=job['spec']
    provider=s['webProvider']
    hits=search(provider,q)
    tools=survey_tools()
    seen=set()
    leads={}
    repeated=added=0
    with closing(L.connect(L.ARCHIVE,'ro')) as arc,L.desk_slot(),L.worker_write(ledger):
        for hit in hits:
            if not isinstance(hit,dict):
                continue
            url=hit.get('url' if provider=='brave' else 'link')
            if not isinstance(url,str) or not L.allowed(url,hosts):
                continue
            url=urldefrag(url).url
            if PurePosixPath(unquote(urlsplit(url).path)).suffix.lower() not in DOCUMENT_SUFFIXES:
                continue
            if url in seen:
                repeated+=1
                continue
            seen.add(url)
            captured=scope.known_url(ledger,arc,s['city'],url)
            title=str(hit.get('title') or '')[:480]
            hints=tools.register_types(title,url)
            years=tools.YEARS.findall(title) or tools.url_year_cues(url)
            proof=dict(run=job['id'],provider=provider,query=q,discovery_only=True)
            source=L.add_source(ledger,s['city'],'file',url,title,hints,years,'web_search',proof,hosts)
            if source:
                added+=1
            existing=not source
            if existing:
                source=ledger.execute("SELECT id FROM sources WHERE city=? AND kind='file' AND url=?",
                                      (s['city'],url)).fetchone()[0]
            leads[str(source)]='known' if captured or existing else 'new'
    result=dict(provider=provider,query=q,results=len(hits),added=added,leads=leads,
                repeated=repeated,filtered=len(hits)-len(leads)-repeated)
    if provider=='brave':
        result['estimatedNanoUSD']=5000000  # same local estimate as balance()
    elif getattr(hits,'credits',None) is not None:
        result['searchCredits']=hits.credits
    return result


def report(db,run):
    """One bucket per provider hit. Reconcile URL novelty with actual downloads."""
    step=db.execute("SELECT status,label,detail FROM steps WHERE lane='web' AND run=? ORDER BY id DESC LIMIT 1",
                    (run,)).fetchone()
    if not step:
        return None
    info=json.loads(step['detail'])
    result=dict(provider=step['label'],status=step['status'],**{k:info[k] for k in
                ('query','previous','error','reason','results','added') if k in info})
    if 'leads' in info:
        leads=info['leads']
        for ref,raw in db.execute("SELECT ref,detail FROM steps WHERE run=? AND lane='file' AND status='ok' ORDER BY id",(run,)):
            key=str(ref)
            if key not in leads:
                continue
            file=json.loads(raw)
            if file.get('updated'):
                leads[key]='updated'
            elif file.get('unchanged') or file.get('known'):
                leads[key]='known'
            elif file.get('same_bytes') or file.get('step') in ('done','recover'):
                leads[key]='duplicate'
        result['counts']={k:list(leads.values()).count(k) for k in ('new','known','updated','duplicate')}
        result['counts']['duplicate']+=info['repeated']
        result['counts']['filtered']=info['filtered']
    return result


def configure(body):
    """Install a missing provider key only on explicit request. Never replace a key."""
    provider=body.get('provider')
    L.require(provider in PROVIDERS,'Choose a provider.')
    value=body.get('value')
    if value is not None:
        L.require(isinstance(value,str) and 8<=len(value)<=512 and value.isascii() and
                  value.isprintable() and ' ' not in value and not value.startswith('sk-'),
                  'Enter a search provider key, separate from OpenAI.')
        credits=serper_balance(value) if provider=='serper' else None
        directory=Path.home()/'.config/municipal-research'
        directory.mkdir(mode=0o700,parents=True,exist_ok=True)
        path=directory/(provider+'.key')
        with open(path,'x',opener=lambda name,flags:os.open(name,flags,0o600)) as out:
            out.write(value)
        if credits is not None:
            return dict(ready=True,credits=credits,checked=int(time.time()))
    try:
        key(provider)
        return dict(ready=True)
    except ValueError:
        return dict(ready=False)
