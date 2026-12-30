"""Anonymous transport fallback and narrowly verified municipal homepage moves."""
import base64
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
from urllib.parse import urlsplit, urljoin

import ledger as L

_browser=threading.Lock()


class TransportFailure(ValueError):
    """An anonymous HTTPS request could not complete."""


def request(url,hosts,*,html=None,media=None,preferred=None):
    import intake
    target=urlsplit(url)
    L.require(target.scheme=='https' and target.netloc==target.hostname and not target.fragment,
              'Expected a public HTTPS site.')
    address=intake.check_public(url,hosts)
    if preferred in address:
        address.remove(preferred)
        address.insert(0,preferred)
    node=shutil.which('node')
    L.require(node,'Public site fallback requires Node.')
    env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR','LANG','NODE_PATH','PLAYWRIGHT_BROWSERS_PATH')
         if k in os.environ}
    env.setdefault('NODE_PATH',str(Path(node).parent.parent/'lib/node_modules'))
    data=dict(url=L.request_url(url),ip=address,agent=intake.UA)
    if html is not None:
        data.update(html=base64.b64encode(html).decode(),type=media)
    L.running()
    try:
        result=subprocess.run([node,Path(__file__).with_suffix('.cjs')],input=L.encode(data).encode(),
                              env=env,timeout=48 if html else 23,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,check=True)
    except subprocess.SubprocessError:
        raise TransportFailure('Anonymous HTTPS site check failed.') from None
    L.running()
    return json.loads(result.stdout)


def exact_get(url,hosts,kind,*,navigation=False):
    import delegated_storage as storage
    import intake
    original=url
    hops=[]
    seen={L.request_url(url)}
    data=request(url,hosts)
    while navigation and kind=='register' and data['status'] in (301,302,303,307,308):
        location=data.get('location')
        L.require(location and len(hops)<5,'Missing or excessive municipal redirects.')
        target=urljoin(url,location)
        parts=urlsplit(target)
        L.require(parts[:2]==urlsplit(original)[:2] and parts.scheme=='https'
                  and not parts.fragment and L.allowed(target,hosts)
                  and L.request_url(target) not in seen,'Unsafe or circular municipal redirect.')
        seen.add(L.request_url(target))
        hops.append(dict(status=data['status'],target=storage.public(target),target_sha256=storage.digest(target)))
        url=target
        # request revalidates DNS and pins a public address for every hop.
        data=request(url,hosts,preferred=data.get('ip'))
    L.require(data['status']==200,'Public site HTTP '+str(data['status'])+'. Redirects require separate verification.')
    raw=base64.b64decode(data['body'],validate=True)
    media=data['type'].partition(';')[0].strip().lower()
    L.require(raw and (kind!='register' or media in intake.INDEX_MEDIA),
              'Expected a complete public response.')
    return raw,dict(request_url=original,final_url=url,redirects=hops,media=media,http_status=200,
                    authentication='none',transport='node_https',address=data['ip'])


def rendered_links(url,hosts,raw,media,preferred=None):
    """Keep the original response. The rendered DOM may suggest navigation only."""
    if len(raw)>4000000 or not url.startswith('https://') or b'<script' not in raw.lower():
        return None
    from document_links_2020 import extract
    from scope import local_toggle
    links=extract(raw,url,hosts)['items']
    def useful(p):
        route=urlsplit(p['resolved_url'])
        here=urlsplit(url)
        # A site logo linking to a parent page is not a usable menu.
        return (p['route_kind']=='page' and not local_toggle(p) and route[:2]==here[:2] and L.allowed(p['resolved_url'],hosts)
                and (route.query or not (here.path.rstrip('/')+'/').startswith(route.path.rstrip('/')+'/'))
                and route[:4]!=here[:4])
    if any(L.document_link(p) or useful(p) for p in links):
        return None
    with _browser:
        html=request(url,hosts,html=raw,media=media,preferred=preferred)['html'].encode()
    if not any(useful(p) for p in extract(html,url,hosts)['items']):
        raise ValueError('No navigable routes after browser rendering.')
    path=L.save_bytes(html,'.dom')
    return dict(path=str(path),sha256=path.stem,original=L.sha(raw))


def replacement(db,city):
    row=db.execute('''SELECT s.url FROM sources s JOIN authorities a ON a.city=s.city
                      WHERE s.city=? AND s.kind='register' AND s.origin='homepage_move' AND s.status='ready'
                      AND json_extract(s.proof,'$.target')=s.url AND json_extract(s.proof,'$.home')=a.home
                      AND json_extract(s.proof,'$.code')=a.code AND json_extract(s.proof,'$.status') IN (301,308)
                      AND EXISTS(SELECT 1 FROM events e WHERE e.entity='source' AND e.ref=s.id
                                 AND e.action='homepage_move' AND e.info=s.proof)''',(city,)).fetchone()
    if row:
        return row[0]


def confirm_move(db,city):
    """Never trust a deep link, shared parent domain, or a redirect alone."""
    old,code,stored_hosts=db.execute('SELECT home,code,hosts FROM authorities WHERE city=?',(city,)).fetchone()
    hosts=json.loads(stored_hosts)
    if not old:
        return
    u=urlsplit(old)
    match=re.fullmatch(r'([a-z0-9-]+)\.muni\.il',L.domain(old))
    if not (match and u.scheme=='https' and u.path in ('','/') and not u.query and not u.fragment
            and L.allowed(old,hosts)):
        return
    if db.execute("SELECT 1 FROM sources WHERE city=? AND url=? AND status!='ready'",(city,old)).fetchone():
        return
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        if not arc.execute("SELECT 1 FROM sqlite_master WHERE name='municipal_authority_catalog'").fetchone():
            return
        row=arc.execute("""SELECT validation_json FROM municipal_authority_catalog
                     WHERE municipality=? AND authority_code=? AND primary_site_candidate=?""",(city,code,old)).fetchone()
    if not row or not row[0]:
        return
    valid=json.loads(row[0])
    if not isinstance(valid,dict):
        return
    source=valid.get('original_source') or valid.get('source')
    if not isinstance(source,dict) or not all(isinstance(source.get(key),str) and source[key]
                                              for key in ('source_path','source_url','source_sha256')):
        return
    path=Path(source['source_path']).resolve()
    if not (valid.get('result')=='confirmed' and valid.get('final_label')=='source_identity_matches_registry_authority'
            and source.get('authority_code')==code and L.allowed(source.get('source_url',''),[L.domain(old)])
            and path.is_relative_to(L.DATA.resolve()) and path.is_file() and L.digest(path)==source.get('source_sha256')):
        return
    redirect=request(old,hosts)
    if redirect['status'] not in (301,308) or not redirect.get('location'):
        return
    url=urljoin(old,redirect['location'])
    dest=urlsplit(url)
    host=match[1]+'.muni.gov.il'
    L.require(dest.scheme=='https' and dest.netloc in (host,'www.'+host) and not dest.query
              and not dest.fragment and L.allowed(url,[host]),'Unverified municipal homepage move.')
    raw,_=exact_get(url,[host],'register')
    path=L.save_bytes(raw,'.response')
    evidence=dict(home=old,code=code,registry_sha256=source['source_sha256'],status=redirect['status'],
                  target=url,sha256=path.stem,run=L.run_id.get())
    with L.worker_write(db):
        db.execute('BEGIN IMMEDIATE')
        for other,home,names in db.execute('SELECT city,home,hosts FROM authorities'):
            if other!=city:
                L.require(host not in json.loads(names) and L.domain(home or '')!=host,'Conflicting municipality.')
        L.require(not db.execute('SELECT 1 FROM sources WHERE city=? AND url=?',(city,url)).fetchone(),
                  'Replacement homepage already registered. Check its status.')
        L.require(db.execute('UPDATE authorities SET hosts=? WHERE city=? AND code=? AND home=? AND hosts=?',
                  (L.encode(sorted(set(hosts+[host]))),city,code,old,stored_hosts)).rowcount,
                  'Authority changed. Check homepage again.')
        ident=L.add_source(db,city,'register',url,'Verified replacement homepage',[],[],'homepage_move',evidence,[host])
        L.event(db,'source',ident,'homepage_move',evidence)
    return url
