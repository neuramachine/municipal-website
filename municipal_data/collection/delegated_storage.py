"""Public document delivery. A storage permission never authorizes a publisher or a crawl."""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit, urldefrag

import ledger as L


def digest(value):
    return L.sha(L.encode(value).encode())


def public(url):
    return urlsplit(url)._replace(query='',fragment='').geturl()


def checked(db,source,receipt):
    return any(json.loads(r[0]).get('receipt')==receipt for r in db.execute(
        "SELECT info FROM events WHERE entity='source' AND ref=? AND action='checked'",(source,)))


def listing(db,row):
    """Replay the exact municipal anchor, including the register's actual base URL."""
    from document_links_2020 import extract
    city=row['city']
    host,hosts=db.execute('SELECT home,hosts FROM authorities WHERE city=?',(city,)).fetchone()
    host=L.domain(host)
    L.require(host and host in json.loads(hosts) and row['kind']=='file' and
              not any(L.domain(x[0])==host for x in db.execute('SELECT home FROM authorities WHERE city<>?',(city,))),
              'Ambiguous publisher')
    trail=json.loads(row['proof'])
    L.require(isinstance(trail,dict) and all(k in trail for k in ('parent','receipt','pointer')),
              'Storage requires a municipal register link')
    parent=L.get(db,'sources',trail['parent'])
    r,p=trail['receipt'],trail['pointer']
    L.require(parent['kind']=='register' and parent['city']==city and parent['url']==r['request_url']
              and r['authentication']=='none' and r['http_status']==200 and checked(db,parent['id'],r)
              and all(L.allowed(h['target'],[host]) for h in r.get('redirects',()))
              and all(u.startswith('https://') and L.allowed(u,[host])
                      for u in (r['request_url'],r['final_url'],row['url'])), 'Unverified municipal register')
    path=Path(r['path']).resolve()
    L.require(path.is_relative_to(L.DATA) and path.is_file(),'Register unavailable')
    raw=path.read_bytes()
    L.require(L.sha(raw)==r['sha256'],'Register hash mismatch')
    parsed=extract(raw,r['final_url'],[host])
    L.require(L.allowed(parsed['base_url'],[host]) and p in parsed['items'] and p['tag']=='a'
              and p['attribute']=='href' and urldefrag(p['resolved_url']).url==row['url'],
              'Changed register link')
    return dict(city=city,register=public(r['final_url']),register_sha256=r['sha256'],
                register_receipt=digest(r),offset=p['source_byte_offset'],pointer=digest(p),
                source=row['id'],original=digest(row['url']))


def destination(url):
    """Exact HTTPS authority and unambiguous path. Never prefix-match decoded traversal."""
    u=urlsplit(url)
    L.require(u.scheme=='https' and u.netloc==u.hostname and u.hostname and not u.fragment
              and re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+',u.hostname)
              and L.allowed(url,[L.domain(url)]) and re.fullmatch(r'/[A-Za-z0-9_./~-]+',u.path)
              and not {'..','.'}.intersection(u.path.split('/')) and '//' not in u.path,
              'Unsafe storage destination')
    return public(url)


def grants(db):
    for row in db.execute("SELECT info FROM events WHERE entity='storage' AND ref=0 AND action='approved'"):
        grant=json.loads(row[0])
        stamp=L.encode(dict(sha256=digest(grant)))
        L.require(db.execute("""SELECT 1 FROM events WHERE entity='source' AND ref=?
                  AND action='storage_permission' AND info=?""",(grant['listing']['source'],stamp)).fetchone(),
                  'Storage permission changed')
        yield grant


def covers(grant,target,fingerprint):
    scope=grant['scope']
    if scope.endswith('/'):
        return target.startswith(scope) and fingerprint==digest(target)
    return target==scope and fingerprint==grant['target_sha256']


class Pending(Exception):
    def __init__(self,details):
        super().__init__('Storage destination needs verification')
        self.details=details


def approve(db,source,scope,evidence):
    """An operator must verify a specific observed target before the next poll."""
    L.require(destination(scope)==scope and evidence.strip() and len(evidence)<=1000
              and '?' not in evidence,'Supply a query-free scope and independent evidence')
    with L.desk_slot(),L.worker_write(db):
        db.execute('BEGIN IMMEDIATE')
        row=L.get(db,'sources',source)
        pending=db.execute("""SELECT info FROM events WHERE entity='source' AND ref=?
            AND action='storage_pending' ORDER BY id DESC LIMIT 1""",(source,)).fetchone()
        L.require(row['status']=='check' and pending,'No pending storage destination')
        details=json.loads(pending[0])
        L.require(details['listing']==listing(db,row),'Publisher changed')
        L.require(not any(L.domain(home)==L.domain(scope) for home, in db.execute(
            'SELECT home FROM authorities WHERE city<>?',(row['city'],))),
            'Storage destination belongs to another publisher')
        grant=dict(city=row['city'],scope=scope,evidence=evidence.strip(),**details)
        L.require(covers(grant,details['target'],details['target_sha256']),'Different destination')
        for old in grants(db):
            a,b=old['scope'],scope
            overlap=a==b or a.endswith('/') and b.startswith(a) or b.endswith('/') and a.startswith(b)
            L.require(not overlap or old['city']==row['city'],'Storage already assigned to another municipality')
        L.event(db,'storage',0,'approved',grant)
        db.execute("UPDATE sources SET status='ready',due=0,attempts=0 WHERE id=?",(source,))
        L.event(db,'source',source,'storage_permission',dict(sha256=digest(grant)))
        return dict(source=source,scope=scope,authorization=digest(grant))


def authorize(db,row,target,status):
    details=dict(target=destination(target),target_sha256=digest(target),status=status)
    try:
        details['listing']=listing(db,row)
    except (OSError,ValueError,KeyError,TypeError,AssertionError):
        # An ordinary source (e.g. a search result) may lack the verified register
        # needed for storage delegation. Hold only that route, without following it.
        raise Pending(dict(details,listing=None)) from None
    for grant in grants(db):
        if grant['city']==row['city'] and covers(grant,details['target'],details['target_sha256']):
            return details['listing'],grant
    raise Pending(details)


def validate(db,row,receipt):
    """Recheck each hop against the saved grant and the current source, without network access."""
    listing_record=listing(db,row)
    L.require(receipt['listing']==listing_record and receipt['request_url']==row['url']
              and receipt['authentication']=='none' and receipt['http_status']==200,'Changed storage binding')
    allowed=list(grants(db))
    external=False
    for hop in receipt['redirects']:
        target=hop['target']
        L.require(hop['status'] in (301,302,303,307,308) and target.startswith('https://')
                  and L.allowed(target,[L.domain(target)]),'Invalid redirect')
        if not external and L.domain(target)==L.domain(row['url']):
            L.require('authorization' not in hop,'Unexpected storage grant')
        else:
            external=True
            g=hop.get('authorization')
            L.require(g in allowed and g['city']==row['city'] and destination(target)==target
                      and covers(g,target,hop['target_sha256']),'Unverified storage authorization')
    L.require(external and receipt['final_url']==target,'Changed storage destination')


def verify_capture(db,item,link,receipt):
    source=L.get(db,'sources',link['source'])
    L.require(link['municipality']==item['city']==source['city'] and source['url']==item['url']
              and link['url']==item['url'] and checked(db,source['id'],receipt),
              'Storage receipt differs from capture history')
    validate(db,source,receipt)
