"""Collection Desk incremental HTML operation. Use Desk's Python, never the answer worker."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit,urljoin,unquote
from urllib.robotparser import RobotFileParser
from zipfile import ZipFile

from official_web import approved,check,content,digest,encoded,review_key,verified_object


def save(path,value):
    path.parent.mkdir(exist_ok=True,parents=True)
    data=value if isinstance(value,bytes) else encoded(value)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name,path)


def now():
    return datetime.now(timezone.utc).isoformat()


def route(url,hosts):
    # Only registered public navigation. No account routes, downloads, tokenized
    # links, submission endpoints or JavaScript. Desk rechecks DNS for every GET.
    from collect_2020 import canonical,FILE,IMAGE,ASSET
    import ledger as L
    if not L.allowed(url,hosts) or re.search(r'%2f|%5c|%2e%2e',url,re.I):
        return ''
    u=canonical(url)
    if not L.allowed(u,hosts) or any(p.search(u) for p in (FILE,IMAGE,ASSET)):
        return ''
    if re.search(r'(^|[/?.&=_-])(preview|nonce|csrf|apikey|signature|access_token|login|signin|logon|cdn-cgi|buy|cart|register-account|logout|session|auth|oauth|admin|wp-admin|password|submit|unsubscribe|delete|checkout|captcha|token|sign-in|כניסה|התחברות|אזור-אישי)([/?.&=_-]|$)',unquote(u),re.I):
        return ''
    if re.search(r'(^|/)order(/|$)',unquote(urlsplit(u).path),re.I):
        return ''
    return u


class Desk:
    def __init__(self,args):
        import ledger as L
        from collect_2020 import STATE
        self.args=args
        config=L.read(args.edition/'municipalities.json')['municipalities']
        city=args.city or (next(iter(config)) if len(config)==1 else '')
        check(city in config and re.fullmatch(r'[\w-]+',city),'Choose one edition municipality ID')
        self.city=city
        self.root=args.state/city
        self.file=self.root/'queue.json'
        self.queue=L.read(self.file) if self.file.exists() else dict(routes={},history=[],reviews={},runs=[])
        self.routes=self.queue['routes']
        self.base={}
        self.known={}
        self.seeds={}
        self.archive={}
        with closing(L.ledger('ro')) as db:
            auth=db.execute('select * from authorities where code=?',(config[city]['authority_code'],)).fetchone()
            check(auth and auth['he']==config[city]['name_he'],'Municipal ownership mismatch')
            self.name=auth['city']
            self.hosts=json.loads(auth['hosts'])
            sources=list(db.execute('SELECT * FROM sources WHERE city=?',(self.name,)))
            self.held={route(r['url'],self.hosts) for r in sources if r['status']!='ready'}
            self.add(auth['home'],'register','authority')
            for r in sources:
                if r['status']=='ready' and r['kind'] in ('sitemap','register','article'):
                    u=self.add(r['url'],r['kind'],'desk:'+str(r['id']))
                    if u and r['sha']:
                        # Reuse the last successful Desk response, including
                        # its original retrieval time after any later 304s.
                        event=db.execute("""select info from events where entity='source' and ref=?
                            and action='checked' order by id desc limit 1""",(r['id'],)).fetchone()
                        receipt=json.loads(event[0]).get('receipt',{}) if event else {}
                        if (receipt.get('sha256')==r['sha'] and receipt.get('authentication')=='none'
                                and receipt.get('observed_at') and receipt.get('path')
                                and route(receipt.get('final_url',''),self.hosts)
                                and (r['kind']=='sitemap' or receipt.get('media') in ('text/html','application/xhtml+xml'))):
                            self.archive[u]=(receipt['path'],r['sha'],receipt['observed_at'],receipt['final_url'])
        self.registered=len(self.seeds)
        with closing(L.connect(args.research,'ro')) as db:
            sig=json.loads(db.execute('select data from settings').fetchone()[0])['signature']
            check(sig['city']==city and L.digest(args.edition/'corpus.sqlite3')==sig['corpus.sqlite3'],'Wrong research edition')
            self.signature=digest(encoded(sig))
            indexed={r[0] for r in db.execute("""select distinct json_extract(details,'$.doc') from items
                where kind='source'""")}
        pub=L.read(args.edition/'publishers.json')
        with closing(L.connect(args.edition/'corpus.sqlite3','ro')) as db:
            for r in db.execute("""select * from documents where municipality=? and
                      json_extract(metadata_json,'$.source_capture_type')='official_web_page'""",(self.name,)):
                doc=r['id']
                check(pub[doc]['sha256']==r['sha256'],'Publisher mismatch')
                self.base[doc]=dict(sha=r['sha256'],urls=pub[doc]['urls'],indexed=doc in indexed)
                for url in pub[doc]['urls']:
                    u=self.add(url,'page','edition')
                    if u:
                        self.known.setdefault(u,[]).append(doc)
        self.aliases={self.alias(url) for url in self.known}
        self.base_hashes={v['sha'] for v in self.base.values()}
        desk_bodies=len(self.archive)
        with closing(L.connect(L.ARCHIVE,'ro')) as db:
            for r in db.execute("""select * from documents where municipality=? and
                  json_extract(metadata_json,'$.source_capture_type')='official_web_page'""",(self.name,)):
                if r['sha256'] in self.base_hashes:
                    continue
                m=json.loads(r['metadata_json'])
                if r['retrieval_status'].startswith(('sealed','excluded')) or db.execute(
                        'select 1 from context_document_exclusions where document_id=?',(r['id'],)).fetchone():
                    self.held.add(route(m.get('source_url',''),self.hosts))
                    continue
                u=self.add(m.get('source_url',''),'page','archive')
                if u and route(m.get('final_url',u),self.hosts):
                    self.archive.setdefault(u,(r['source_path'],r['sha256'],m.get('retrieved_at'),m.get('final_url',u)))
        self.archived=len(self.archive)-desk_bodies
        if STATE.exists():
            with closing(L.connect(STATE,'ro')) as db:
                for r in db.execute("""select * from frontier where city=? and kind in ('page','sitemap')
                              and state in ('discovery_saved','pending','imported_new')""",(self.name,)):
                    u=self.add(r['url'],r['kind'],'frontier')
                    if u and r['state']=='discovery_saved' and r['path'] and r['sha256'] and route(r['final_url'] or u,self.hosts):
                        self.archive.setdefault(u,(r['path'],r['sha256'],r['checked_at'],r['final_url'] or u))
        self.inventory=dict(municipality=city,registered_web_routes=self.registered,
             web_captures=len(self.base),searchable=sum(d['indexed'] for d in self.base.values()),
             desk_responses=desk_bodies,archive_outside_edition=self.archived,including_saved_discovery=len(self.archive),
             public_routes=len(self.seeds),url_candidates_outside_edition=len(self.seeds.keys()-self.known.keys()),
             approved_hosts=self.hosts,signature=self.signature)
        check(self.queue.setdefault('signature',self.signature)==self.signature,'Stage a separate directory for this edition')

    @staticmethod
    def alias(url):
        p=urlsplit(url)
        return p.hostname.removeprefix('www.'),p.path,p.query

    def add(self,url,kind,origin):
        u=route(url,self.hosts)
        if u and u not in self.held:
            self.seeds.setdefault(u,dict(kind=kind,origin=origin))
            return u
        return ''

    def schedule(self):
        automatic = not self.args.url and not self.args.saved
        for url,seed in self.seeds.items():
            self.routes.setdefault(url,dict(**seed,due=0))
        todo=[]
        for url,r in self.routes.items():
            if not route(url,self.hosts) or url in self.held:
                continue
            if r.get('blocked') and not (url in self.args.url and self.args.retry and not self.args.saved):
                continue
            if self.args.saved:
                if url not in self.archive or r.get('last') or r.get('saved'):
                    continue
            elif not url.startswith('https://') or r['due']>time.time():
                continue
            if self.args.url and url not in self.args.url:
                continue
            if r['kind']=='sitemap' or r['origin']=='authority':
                priority=0
            elif automatic and self.args.intervals.get(url,self.args.page_hours)<self.args.page_hours:
                priority=1  # Explicit shorter refresh interval for a time-sensitive source.
            else:
                priority=2 if r.get('last') else 3 if self.alias(url) not in self.aliases else 4
            todo.append((priority,r['due'],url))
        # Interleave public sections so thousands of rows in one directory
        # cannot consume the batch before a new public notice or index.
        seen=Counter()
        ordered=[]
        for priority,due,url in sorted(todo):
            parts=urlsplit(url)
            group=(parts.hostname,parts.path.split('/')[1])
            ordered.append((priority,seen[group],due,url))
            seen[group]+=1
        ranked=[row[-1] for row in sorted(ordered)]
        limit=self.args.limit
        if not automatic or limit<2 or len(ranked)<=limit:
            return ranked[:limit]

        # Reserve half for each group. Spare and odd slots follow the original
        # ranking. Only a successful live check sets last, including a 304.
        reserved=set()
        counts=Counter()
        for url in ranked:
            checked=bool(self.routes[url].get('last'))
            if counts[checked]<limit//2:
                reserved.add(url)
                counts[checked]+=1
        spare=[url for url in ranked if url not in reserved]
        reserved.update(spare[:limit-len(reserved)])
        return [url for url in ranked if url in reserved]

    def store(self,url,raw,receipt):
        import intake
        row=self.routes[url]
        current=digest(raw)
        final=receipt['final_url']
        check(route(final,self.hosts) and route(final,self.hosts) not in self.held,'Unapproved destination')
        if current==row.get('sha') and final==row.get('final',url):
            return 'unchanged'
        if row['kind']=='sitemap':
            for kind,link,_,proof in intake.entries(raw,row,final,self.hosts,include_pages=True):
                if kind!='file':
                    self.add(link,kind,url)
            row.update(sha=current,final=final)
            return 'sitemap'
        check(receipt['media'] in ('text/html','application/xhtml+xml') and len(raw)<=5_000_000,'Not an official HTML page within size limit')
        from document_links_2020 import extract
        parsed=extract(raw,final,self.hosts)
        for link in parsed['items']:
            if link['route_kind']=='page':
                self.add(link['canonical_url'],'page',url)
        if current in self.base_hashes:
            row.update(sha=current,key=None,meaning=None,final=final)
            return 'edition-identical'
        # Avoid interpreting an error page or navigation shell as a new edition.
        extracted=content(raw,final)
        original=self.root/'objects'/(current+'.html')
        if not original.exists():
            save(original,raw)
        verified_object(self.root,current)
        old=row.get('meaning')
        if not old and url in self.known:
            with ZipFile(self.args.edition/'official-sources.zip') as z:
                for doc in self.known[url]:
                    existing=z.read(doc+'.html')
                    check(digest(existing)==self.base[doc]['sha'],'Edition source changed')
                    try:
                        prior=content(existing,url)
                    except ValueError:
                        continue
                    if prior['meaning']==extracted['meaning']:
                        old=prior['meaning']
                        break
        key=review_key(self.city,url,extracted['meaning'])
        result=('decoration' if old==extracted['meaning'] else
                'changed' if old or url in self.known else 'new')
        item=dict(city=self.city,url=url,meaning=extracted['meaning'],key=key,sha=current,
                  title=extracted['title'],source=row['origin'],change=result,**receipt)
        self.queue['history'].append(item)
        row.update(sha=current,meaning=item['meaning'],key=key,final=final)
        if result!='decoration':
            save(self.root/'candidates'/(key+'.json'),dict(item=item,**extracted))
        return result

    def run(self):
        import ledger as L
        import intake
        from collect_2020 import DOWNLOAD_DISK_RESERVE
        check(shutil.disk_usage(self.root.parent).free>=DOWNLOAD_DISK_RESERVE,'Desk disk reserve reached')
        L.running()
        links=self.schedule()
        check(not self.args.url or set(self.args.url).issubset(self.routes),'Use only registered or discovered URLs')
        session=Public(self)
        start=time.monotonic()
        batch=dict(start=now(),mode='saved' if self.args.saved else 'live',planned=len(links),items=[])
        self.queue['runs'].append(batch)
        save(self.file,self.queue)
        for n,url in enumerate(links,1):
            L.running()
            r=self.routes[url]
            detail=''
            if not self.args.saved and urlsplit(url).netloc in session.unavailable:
                # Do not touch the server again in this batch.
                r['due']=max(r['due'],time.time()+1800)
                batch['items'].append(dict(url=url,status='deferred',sha=r.get('sha'),
                                           detail='Host on hold',checked=now()))
                continue
            try:
                if self.args.saved:
                    location,sha,retrieved,final=self.archive[url]
                    path=Path(location).resolve()
                    check(path.is_relative_to(L.DATA) and path.stat().st_size<=5_000_000,'Invalid archive path or size')
                    raw=path.read_bytes()
                    check(digest(raw)==sha and retrieved,'Invalid archive evidence')
                    outcome=self.store(url,raw,dict(retrieved=retrieved,final_url=final,media='text/html',mode='saved'))
                else:
                    session.allow(url)
                    request=dict(url=url,kind=r['kind'],etag=r.get('etag'),modified=r.get('modified'),sha=r.get('sha'))
                    response=intake.fetch(request,self.hosts,before_redirect=session.allow)
                    if response is None:
                        outcome='not-modified'
                    else:
                        raw,receipt=response
                        outcome=self.store(url,raw,dict(retrieved=now(),mode='live',**receipt))
                        r.update(etag=receipt.get('etag'),modified=receipt.get('modified'))
                    r.pop('blocked',None)
                    r.pop('incomplete',None)
                    r.update(attempts=0,last=now(),removed=False)
                    interval=self.args.index_hours if r['kind'] in ('register','sitemap') else self.args.page_hours
                    r['due']=time.time()+3600*self.args.intervals.get(url,interval)
            except (OSError,ValueError,AssertionError,UnicodeError,SyntaxError) as error:
                L.running()
                code=getattr(error,'code',None)
                outcome='removed' if code in (404,410) else 'restricted' if code in (401,403,451) or isinstance(error,PermissionError) else 'failed'
                detail=str(error)[:200]
                if not self.args.saved and outcome=='failed' and code is None and isinstance(error, ValueError):
                    # A 200 login wall or unparseable replacement is not an
                    # authoritative fresh version. Require a new complete body.
                    r.update(incomplete=True,etag=None,modified=None)
                if not self.args.saved:
                    if code in (429,503) or outcome=='restricted' and code:
                        session.unavailable.add(urlsplit(url).netloc)
                    tries=r.get('attempts',0)+1
                    r.update(attempts=tries,due=time.time()+min(604800,1800*4**min(tries-1,5)))
                    if outcome in ('restricted','removed') and (code or 'disallows' in detail):
                        r['blocked']=outcome
                    if outcome=='removed':
                        r['removed']=True
                else:
                    outcome='saved-unusable'
            if self.args.saved:
                r['saved']=True
            item=dict(url=url,status=outcome,sha=r.get('sha'),detail=detail,checked=now())
            batch['items'].append(item)
            for link,seed in self.seeds.items():
                self.routes.setdefault(link,dict(**seed,due=0))
            save(self.file,self.queue)
            print(n,len(links),outcome,unquote(url)[:110],detail,flush=True)
        batch.update(seconds=round(time.monotonic()-start,3),end=now(),routes=len(self.routes),
                     counts=dict(Counter(r['status'] for r in batch['items'])),robots=session.audit)
        save(self.file,self.queue)
        print('Batch',batch['counts'],batch['seconds'],'seconds',len(self.routes),'routes',session.audit)


class Public:
    """Desk fetch policy wrapper. Robots failures never grant access."""
    def __init__(self,desk):
        self.desk=desk
        self.robots={}
        self.unavailable=set()
        self.audit={}
        self.next=0

    def pace(self,interval):
        import ledger as L
        while time.monotonic()<self.next:
            L.running()
            time.sleep(min(.5,max(0,self.next-time.monotonic())))
        L.running()
        self.next=time.monotonic()+max(interval,self.desk.args.delay)

    def allow(self,url):
        import intake
        from collect_2020 import UA
        parts=urlsplit(url)
        check(parts.scheme=='https' and route(url,self.desk.hosts) and route(url,self.desk.hosts) not in self.desk.held,'Disallowed web route')
        host=parts.netloc
        if host in self.unavailable:
            raise PermissionError('Host on hold')
        if host not in self.robots:
            rules=RobotFileParser()
            origin='https://'+host+'/robots.txt'
            self.pace(2)
            def stop_redirect(target):
                # Some official servers canonicalize even robots.txt to a directory.
                check(target.rstrip('/')==origin,'Unexpected robots redirect')
                self.pace(2)
            try:
                raw,receipt=intake.fetch(dict(kind='robots',url=origin,etag=None,modified=None,sha=None),
                                         self.desk.hosts,before_redirect=stop_redirect)
                check(receipt['media']=='text/plain' and len(raw)<=512000,'Invalid robots response')
                rules.parse(raw.decode('utf-8-sig').splitlines())
                self.audit[host]=dict(status=200,sha=digest(raw))
                for sitemap in rules.site_maps() or ():
                    self.desk.add(sitemap,'sitemap',origin)
            except HTTPError as ex:
                self.audit[host]=dict(status=ex.code)
                if ex.code not in (404,410):
                    self.unavailable.add(host)
                    raise PermissionError('Robots unavailable') from ex
                rules.parse([])
            except Exception as ex:
                self.audit[host]=dict(error=str(ex)[:160])
                self.unavailable.add(host)
                raise OSError('Robots unavailable') from ex
            self.robots[host]=rules
        rules=self.robots[host]
        if not rules.can_fetch(UA,url):
            raise PermissionError('Robots disallows this address')
        rate=rules.request_rate(UA)
        delay=max(rules.crawl_delay(UA) or 0, rate.seconds/max(1,rate.requests) if rate else 0)
        if delay>120:
            raise PermissionError('Long crawl delay requires manual scheduling')
        self.next=max(self.next,time.monotonic()+delay)
        self.pace(delay)


def publish(d):
    """Publish a digest-bound local snapshot, retaining all previous snapshots for rollback."""
    import ledger as L
    from official_web import load_release,version
    from collections import defaultdict
    L.running()
    root=d.root
    root.mkdir(exist_ok=True,parents=True)
    pointer=root/'current.json'
    def stage(pages,hidden):
        blob=encoded(dict(format=1,signature=d.signature,city=d.city,pages=pages,hidden=sorted(hidden)))
        key=digest(blob)
        path=root/'editions'/(key+'.json')
        if not path.exists():
            save(path,blob)
        load_release(root,key,d.signature,d.city,verify=True)
        return key

    if pointer.exists():
        current=L.read(pointer)
    else:
        current=dict(active=stage([],[]),previous=None)
    if d.args.action=='rollback':
        key=stage([],[]) if d.args.base else current['previous']
        check(key,'No previous index')
        load_release(root,key,d.signature,d.city,verify=True)
        save(pointer,dict(active=key,previous=current['active']))
        print('Restored',key)
        return
    reviews=d.queue['reviews']
    if d.args.reviews:
        for proof in L.read(d.args.reviews)['items'].values():
            if proof.get('result') not in ('confirmed','corrected') or proof['final']['decision']!='retain':
                continue
            matches=[r for r in d.queue['history'] if r['key']==proof['key'] and r['sha']==proof['sha']]
            check(matches,'No captured page for review')
            approved(matches[0],proof)
            reviews[proof['key']]=proof
    # Keep question references outside the serving index. Only reviewed
    # scope, evidence pointers and the receipt fingerprint belong here.
    for key,proof in list(reviews.items()):
        if 'review_digest' in proof:
            continue
        compact={k:proof[k] for k in ('key','sha','result','final')}
        compact['review_digest']=digest(encoded(proof))
        for role in ('initial','independent','adjudication'):
            if proof.get(role) and 'label' in proof[role]:
                compact[role]={k:proof[role][k] for k in ('reviewer','sha','label','reason','evidence')}
        reviews[key]=compact
    # Reuse previously built passages verbatim. A new HTML wrapper cannot
    # change which original a prior judgment supports.
    prior=load_release(root,current['active'],d.signature,d.city)
    cached={(row['key'],row['sha']):row for row in prior['pages']}
    pages={}
    groups=defaultdict(list)
    hidden=set()
    rebuilt=0
    for u,r in d.routes.items():
        if r.get('removed') or r.get('incomplete') or r.get('blocked') or u in d.held:
            hidden.update(d.known.get(u,()))
    for r in d.queue['history']:
        u=r['url']
        latest=d.routes[u]
        if r['change']=='changed' and latest.get('key')==r['key'] and latest.get('last'):
            hidden.update(d.known.get(u,()))
        if (r['key'] not in reviews or not route(u,d.hosts) or not route(r['final_url'],d.hosts)
                or u in d.held or route(r['final_url'],d.hosts) in d.held or latest.get('blocked')=='restricted'):
            continue
        proof=reviews[r['key']]
        if proof['sha']!=r['sha']:
            # A decoration-only revision keeps the original approved citation.
            continue
        item=cached.get((r['key'],r['sha']))
        if item and item['proof']==proof:
            item=dict(item)
        else:
            item=version(root,r,proof)
            rebuilt+=1
        # An archive copy may predate the edition. Do not supersede an
        # existing page without a successful live check of its content.
        item['active']=(latest.get('key')==r['key'] and not latest.get('blocked') and not latest.get('incomplete')
                        and (u not in d.known or bool(latest.get('last'))))
        item['conflict']=False
        # Identical publisher content is one passage set even across alternate URLs.
        previous=pages.get(item['meaning'])
        if previous and (previous['active'] or not item['active']):
            continue
        pages[item['meaning']]=item
    for r in pages.values():
        if r['active']:
            groups[d.alias(r['final_url'])].append(r)
    for rows in groups.values():
        if len(rows)>1:
            for r in rows:
                r['conflict']=True
    key=stage(list(pages.values()),hidden)
    L.running()
    save(d.file,d.queue)
    if key!=current['active'] or not pointer.exists():
        save(pointer,dict(active=key,previous=current['active']))
    print('Index',key,'reviewed pages',len(pages),'active',sum(
        r['active'] and not r['conflict'] for r in pages.values()),'rebuilt',rebuilt,
        'blocks',sum(len(r['blocks']) for r in pages.values()),'hidden edition rows',len(hidden))


def main():
    a=argparse.ArgumentParser(description=__doc__)
    for name in ('desk','edition','research','state'):
        a.add_argument('--'+name,type=Path,required=True)
    a.add_argument('--city')
    a.add_argument('--limit',default=10,type=int)
    a.add_argument('--saved',action='store_true')
    a.add_argument('--retry',action='store_true',help='Recheck a withdrawn --url after its next due time. All access gates still apply.')
    a.add_argument('--base',action='store_true',help='Rollback to the original edition without additions')
    a.add_argument('--url',action='append',default=[])
    a.add_argument('--index-hours',type=float,default=24)
    a.add_argument('--page-hours',type=float,default=168)
    a.add_argument('--delay',type=float,default=2)
    a.add_argument('--intervals',type=json.loads,default={})
    a.add_argument('--reviews',type=Path)
    a.add_argument('--output',type=Path)
    a.add_argument('action',choices=['inventory','collect','status','publish','rollback','refresh'])
    args=a.parse_args()
    check(not args.output or not args.output.exists(),'Choose a new output path')
    check(not args.retry or (args.url and not args.saved),'Retry needs explicit registered URLs')
    check(1<=args.limit<=50 and 2<=args.delay<=120 and
          all(1<=v<=8760 for v in [args.index_hours,args.page_hours,*args.intervals.values()]),'Invalid limits')
    sys.path.insert(0,str(args.desk.resolve()))
    import ledger as L
    os.umask(0o077)
    args.state.mkdir(parents=True,exist_ok=True)
    with L.exclusive(args.state.resolve()/'operation.lock'):
        d=Desk(args)
        print(d.inventory)
        if args.action=='inventory':
            if args.output:
                save(args.output,dict(summary=d.inventory,documents=d.base))
            return
        if args.action=='status':
            latest=next(iter(d.queue['runs'][-1:]),{})
            pending={r['key'] for r in d.queue['history'] if r['change']!='decoration'
                     and r['key'] not in d.queue['reviews'] and d.routes[r['url']].get('key')==r['key']}
            if args.output:
                # A blind reviewer receives immutable originals and IDs only.
                original={}
                for r in d.queue['history']:
                    if r['key'] in pending and r['sha']==d.routes[r['url']].get('sha'):
                        original[r['key']]=dict(url=r['url'],final=r['final_url'],owner=d.city,
                            sha=r['sha'],original=str(verified_object(d.root,r['sha']).resolve()))
                save(args.output,original)
            print('Latest batch',latest.get('start'),'processed',len(latest.get('items',[])),
                  'of',latest.get('planned',0),'finished',latest.get('end'),'counts',latest.get('counts'))
            print('Versions',len(d.queue['history']),'pending review',len(pending),
                  'held locally',sum(bool(r.get('blocked')) for r in d.routes.values()),
                  'next bounded batch',len(d.schedule()))
            return
        if args.action in ('collect','refresh'):
            with L.exclusive('.worker.lock'):
                d.run()
        if args.action in ('refresh','publish','rollback'):
            publish(d)


if __name__=='__main__':
    main()
