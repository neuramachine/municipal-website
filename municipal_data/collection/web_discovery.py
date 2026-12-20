"""Optional external discovery. Search hits are leads, never publisher evidence."""
import json
import os
from pathlib import Path, PurePosixPath
import stat
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, unquote, urldefrag
from urllib.request import Request, build_opener, HTTPRedirectHandler

import ledger as L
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


def query(db,s):
    home,hosts=db.execute('SELECT home,hosts FROM authorities WHERE city=?',(s['city'],)).fetchone()
    hosts=json.loads(hosts)
    host=L.domain(home) if home else ''
    host=host if host in hosts else next(iter(hosts),'')
    L.require(host,'Web search requires an approved municipal domain.')
    terms=s['webQuery'].strip() or ' '.join(s['types']+s['topics'])[:200] or 'filetype:pdf'
    return f'site:{host} {terms}',hosts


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


def discover(ledger,job):
    s=job['spec']
    provider=s['webProvider']
    q,hosts=query(ledger,s)
    hits=search(provider,q)
    tools=survey_tools()
    added=0
    with L.desk_slot(),L.worker_write(ledger):
        for hit in hits:
            if not isinstance(hit,dict):
                continue
            url=hit.get('url' if provider=='brave' else 'link')
            if not isinstance(url,str) or not L.allowed(url,hosts):
                continue
            url=urldefrag(url).url
            if PurePosixPath(unquote(urlsplit(url).path)).suffix.lower() not in DOCUMENT_SUFFIXES:
                continue
            title=str(hit.get('title') or '')[:480]
            hints=tools.register_types(title,url)
            years=tools.YEARS.findall(title) or tools.url_year_cues(url)
            proof=dict(run=job['id'],provider=provider,query=q,discovery_only=True)
            if L.add_source(ledger,s['city'],'file',url,title,hints,years,'web_search',proof,hosts):
                added+=1
    result=dict(provider=provider,query=q,results=len(hits),added=added)
    if provider=='brave':
        result['estimatedNanoUSD']=5000000  # same local estimate as balance()
    elif getattr(hits,'credits',None) is not None:
        result['searchCredits']=hits.credits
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
