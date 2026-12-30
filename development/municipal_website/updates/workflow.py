"""Katzrin document updates. Observation, processing and the retained edition are independent."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import fcntl
import json
import argparse
import os
from pathlib import Path
import sqlite3

from inputs import (WORK, HERE, PACKAGE, FILES, NAME, check, live_epoch as checkpoint, digest, encode, observe, ro,
                    owner_snapshot, pinned_epoch, project, read, sha)
import admission
import impact
import edition
import editorial

VERSION = 'katzrin-edition-3'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def database(root=None):
    root=root or WORK
    root.mkdir(mode=0o700,exist_ok=True,parents=True)
    db = sqlite3.connect(root/'updates.sqlite3')
    db.executescript("""
        create table if not exists baseline(id text primary key, manifest text, catalogue text);
        create table if not exists missing(doc text primary key, value text);
        create table if not exists initial(doc text primary key, value text);
        create table if not exists observed(doc text primary key, value text);
        create table if not exists scans(id integer primary key, at text, status text, version text,
            inputs text, delta text, result text, error text);
        create table if not exists reviews(id integer primary key, doc text, binding text,
            scan integer, action text, at text, unique(doc,scan));
        create table if not exists exposure(doc text, sha text, evidence text, primary key(doc,sha));
        create table if not exists processing(id text primary key, scan integer, outcome text);
    """)
    if 'details' not in {r[1] for r in db.execute('pragma table_info(reviews)')}:
        db.execute('alter table reviews add column details text')
    return db


def install_reviews(db,cases):
    """Import source observations only. A review never grants website permissions."""
    with db:
        for case in cases:
            h=case['sha']
            check(case['doc']=='doc-'+h[:20] and len(h)==64 and sha(Path(case['path']))==h
                  and case['independent']['pages']==list(range(1,case['pages']+1))
                  and case['result']=='confirmed' and case['initial']['label']==case['independent']['label']==case['final']
                  and case['final'] in ('no_visible_flag','hold'),'Unresolved exposure review')
            db.execute('insert into exposure values(?,?,?)',(case['doc'],h,encode(case)))


def exposures(db):
    return {(doc,h):json.loads(data) for doc,h,data in db.execute('select * from exposure')}


def pin(db,base):
    current = db.execute('select id from baseline').fetchone()
    if current:
        check(current[0]==base['identity'],'Stale baseline. The pinned retained manifest changed.')
    else:
        with db:
            db.execute('insert into baseline values(?,?,?)',
                       (base['identity'],encode(base['manifest']),encode(base['catalogue'])))


def change(old,new):
    if new is None:
        return 'missing source'
    if not old:
        return 'addition'
    if old['sha']!=new['sha'] or old['actual']!=new['actual']:
        return 'changed original' if new['actual'] else 'missing original'
    if old['restricted']!=new['restricted']:
        return 'restriction' if new['restricted'] else 'permission changed'
    def relevant(row):
        # The review digest already covers the full proof. Exclude derived display fields.
        return {k:v for k,v in row.items() if k!='proof'}
    if old.get('proof',{}).get('receipt')!=new.get('proof',{}).get('receipt') or relevant(old)!=relevant(new):
        return 'enriched information'


def observe_delta(previous,current):
    return {doc:reason for doc in sorted(previous.keys()|current.keys())
            if (reason:=change(previous.get(doc),current.get(doc)))}


def metadata_processor(doc,row,web,base):
    if row['restricted'] or doc in base['hidden'] or web and web['status'].startswith(('sealed','excluded')):
        return 'restricted',admission.restriction(row) if row['restricted'] else 'Hidden or sealed website source',{}
    if row['error'] or row['actual']!=row['sha']:
        return 'unavailable',row['error'] or 'Unverified original',{}
    if not web:
        return 'pending','No approved website entry. Review source and relationships.',{}
    if row['sha']!=web['sha']:
        version = base['versions'].get(row['sha'],{})
        if version.get('document_id')==doc and version.get('sha256')==web['sha']:
            return 'preserved','Approved citation replacement',{}
        return 'pending','Changed original requires review',{}
    if not row['completion']:
        return 'preserved','No approved field completion',{}
    if not row['proof'].get('fields'):
        return 'unavailable','Missing verified evidence',{}
    try:
        patch = project(web['meta'],row)
    except ValueError as exc:
        return 'pending',str(exc),{}
    return ('eligible','Reviewed archive fields on identical bytes',patch) if patch else (
            'preserved','Reviewed fields already match',{})


def decision_processor(row, state, register):
    # A register match is an input for a future separately approved importer, never an approval.
    if state in ('restricted','unavailable'):
        return state,[]
    matched = [record['id'] for record in register if record['sha']==row.get('sha')]
    return ('pending' if matched else 'eligible' if row.get('access')=='review' else 'unavailable'), matched


def plan(base, rows, delta, previous, register, reviews=None):
    graph, names, aliases = impact.relationships(base)
    web = base['catalogue']
    by_sha = defaultdict(list)
    by_url = defaultdict(set)
    for k,x in rows.items():
        by_sha[x['sha']].append(k)
    def urls(meta):
        return {u for u in [meta.get('source_url'),meta.get('final_url'),*(meta.get('source_urls') or [])] if u}
    for inventory in (previous,rows):
        for k,x in inventory.items():
            for url in urls(x['meta']):
                by_url[url].add((k,x['sha']))
    derived=defaultdict(set)
    for k,x in base.get('publishers',{}).items():
        parent=x.get('source_version',{}).get('publisher_sha256')
        if parent and parent!=x['sha256']:
            derived[parent].add(k)
        for url in x['urls']:
            by_url[url].add((k,x['sha256']))
    patches, items = {}, []
    totals = Counter()
    for doc in sorted(web.keys()|rows.keys()|previous.keys()):
        row, website = rows.get(doc),web.get(doc)
        event = delta.get(doc)
        if not row:
            if doc in base['additions'] and doc not in previous:
                totals['website only']+=1
                continue
            state, reason, patch = 'pending','Archive row missing. Preserve retained evidence.',{}
            row = previous.get(doc,{})
            event = 'missing source'
        else:
            state,reason,patch = metadata_processor(doc,row,website,base)
        h = row.get('sha')
        target = aliases.get(h)
        exact = bool(website and website['sha']==h)
        if exact and doc in rows:
            totals['identical']+=1
        elif doc in rows and website and row and base['versions'].get(h,{}).get('document_id')==doc:
            totals['versions']+=1
        elif not website and doc in rows:
            totals['archive only']+=1
        # SHA aliases identify the same original. A shared URL can only raise a review flag.
        duplicates = sorted(set(by_sha[h])-{doc})
        if target and target!=doc:
            duplicates.append(target)
        duplicates = sorted(set(duplicates))
        possible = sorted({k for url in urls(row.get('meta',{})) for k,other in by_url[url] if other!=h})
        # A verified page copy has the same publisher URL as its parent. Never restore a
        # withheld full original via that relationship, even when its present URL differs.
        copies=sorted(derived[h])
        possible=sorted(set(possible)-derived[h])
        if event=='changed original' and doc in previous:
            possible=sorted(set(possible)|{doc})
        replacement=base['versions'].get(h)
        review=None
        if doc in rows and state not in ('restricted','unavailable'):
            if duplicates:
                state,reason,patch = 'pending','Duplicate or version alias · '+', '.join(duplicates),{}
                totals['duplicate']+=1
            elif not website and copies:
                state,reason,patch='pending','Only a derived copy is registered · '+', '.join(copies),{}
            elif (not website and possible) or (event=='changed original' and not replacement):
                state,reason,patch = 'pending','Possible revised original · '+', '.join(possible),{}
            elif not website:
                try:
                    review=admission.evaluate(doc,row,base,(reviews or {}).get(doc,[]))
                    state,reason=review['stage'],review['reason']
                except (ValueError,KeyError,TypeError,OSError,RuntimeError) as exc:
                    state,reason='unavailable','Admission held · '+str(exc)
            elif replacement and replacement['document_id']==doc and replacement['sha256']==website['sha']:
                state,reason,patch='preserved','Approved citation replacement',{}
        matches = [r for r in register if doc in rows and r['doc']==doc and r['sha']==h]
        if state=='preserved' and not event and not row.get('run') and not matches and not replacement:
            continue
        if state=='preserved' and event and not replacement and not row.get('completion'):
            state,reason = 'pending','Changed archive information requires review'
        meta = row.get('meta',{})
        current = website['meta'] if website else {}
        if patch:
            patches[doc] = {**current,**patch}
        edges = graph.get(target or doc,{})
        info = row.get('proof',{})
        decision,records = decision_processor(row, state if doc in rows else 'unavailable', matches)
        title = meta.get('publisher_title') or meta.get('catalog_title') or current.get('catalog_title') or doc
        proposal=review and review['proposal']
        items.append(dict(review=review,duplicates=duplicates,copies=copies,revisions=possible,replacement=replacement,
            item=info.get('item'),format=info.get('format'),fields=info.get('fields',[]),
            history=(reviews or {}).get(doc,[]),doc=doc,title=title,run=row.get('run'),sha=h,exact=exact,source=target or (doc if website else None),
            kind=event or ('field completion' if row.get('completion') else 'archive only' if not website else 'retained'),
            completion=row.get('completion'),state=state,reason=reason,decision=decision,records=records,
            original=bool(row.get('actual')==h and h and doc in rows and state not in ('restricted','unavailable')),
            before={k:current.get(k) for k in patch},after=proposal['meta'] if proposal else patch,role=meta.get('document_type'),
            topics=meta.get('source_topics',[]),dates=meta.get('verified_source_dates',{}),
            receipt=info.get('receipt'),evidence=(review and review.get('evidence')) or info.get('evidence'),impact=impact.display(edges,names)))
    items.sort(key=lambda x:(not bool(x['after'].get('catalog_title')),not bool(x['run']),not x['exact'],x['doc']))
    return items,patches,totals


def save_observation(db,scan,rows,delta,key):
    # One checkpoint even on interruption. A repeat always compares pending work to the pinned edition.
    with db:
        if not db.execute('select 1 from initial limit 1').fetchone():
            db.execute('insert into initial select * from observed')
        db.execute('insert or replace into missing select * from observed')
        db.execute('delete from observed')
        db.executemany('insert into observed values(?,?)',((doc,encode(x)) for doc,x in rows.items()))
        db.execute('delete from missing where doc in (select doc from observed)')
        if not db.execute('select 1 from initial limit 1').fetchone():
            db.execute('insert into initial select * from observed')
        db.execute("update scans set inputs=?,delta=?,status='processing' where id=?",(key,encode(delta),scan))


def candidate_ok(candidate):
    path = Path(candidate['path'])
    check(path.parent==WORK/'candidates' and not path.is_symlink(),'Invalid candidate path')
    check(sha(path/'release.json')==candidate['manifest'],'Candidate manifest changed')
    manifest = read(path/'release.json')
    check(manifest['preview_only'] and not manifest['resident_scope_approved']
          and manifest['snapshot']==candidate['summary']['snapshot'],'Candidate binding changed')
    check(not manifest.get('replay'),'Unexpected replay')
    for doc,record in manifest['preview_admissions'].items():
        admission.verify_selection(doc,record)
    edition.compare.inspect(path)
    editorial.validate(path,manifest)


def validate_request(request):
    fields={'scan','doc','binding','action'}
    action=request.get('action')
    if action!='request review':
        fields.update(('reviewer','reason'))
        for name,limit in [('reviewer',80),('reason',600)]:
            value=request.get(name)
            check(isinstance(value,str) and 0<len(value.strip())<=limit,'Missing reviewer or reason')
    if action=='approve':
        fields.update(('permissions','checked'))
        check(request.get('checked') is True and encode(request.get('permissions'))==encode(admission.CAPABILITIES),
              'Explicit private permissions and evidence check required')
    check(set(request)==fields and type(request['scan'])==int and isinstance(request['doc'],str),
          'Invalid review')


def record(db,request,fresh=None,method='local owner key'):
    validate_request(request)
    latest=db.execute("select id,result from scans where status!='observing' order by id desc limit 1").fetchone()
    check(latest and latest[0]==request['scan'] and latest[1],'Stale comparison')
    item=next((x for x in json.loads(latest[1])['items'] if x['doc']==request['doc']),None)
    action=request['action']
    for x in [item,fresh] if fresh is not None else [item]:
        review=x and x.get('review')
        check(review and review['binding']==request['binding'] and action in review['actions'],
              'Review unavailable for this evidence')
    check(fresh is not None or action=='request review','Fresh review required')
    details=dict(method=method,reviewer=request.get('reviewer','local operator'),
                 reason=request.get('reason','Queued for private review'),packet=review.get('packet'),
                 checked=request.get('checked'),permissions=request.get('permissions'))
    db.execute('insert into reviews(doc,binding,scan,action,at,details) values(?,?,?,?,?,?)',
               (item['doc'],review['binding'],latest[0],action,now(),encode(details)))


def history(db):
    reviews=defaultdict(list)
    for revision,doc,token,scan,action,at,raw in db.execute('select id,doc,binding,scan,action,at,details from reviews order by id'):
        details=json.loads(raw) if raw else {}
        reviews[doc].append(dict(binding=token,scan=scan or details['observed_scan'],action=action,
                                 at=at,revision=revision,details=details))
    return reviews


def invalidate(db,scan,items,reviews):
    current={x['doc']:x for x in items}
    with db:
        for doc,events in reviews.items():
            last=events[-1]
            item=current.get(doc,{})
            r=item.get('review') or {}
            if last['action'] in ('approve','include','exclude') and (
                    not r.get('inspection') or r['binding']!=last['binding'] or r['stage']=='held'):
                # The unique (doc,scan) slot belongs to the next operator response to this scan.
                details=dict(observed_scan=scan,method='automatic evidence check',reviewer='Website Updates',
                             reason='Evidence changed or no longer qualifies. '+item.get('reason','Source absent'))
                db.execute('insert into reviews(doc,binding,scan,action,at,details) values(?,?,?,?,?,?)',
                           (doc,last['binding'],None,'invalidate',now(),encode(details)))


class CollectionReads:
    """Keep the exact rows used for one comparison, including empty query results."""
    class Rows(list):
        def fetchall(self):
            return list(self)

    def __init__(self,connection):
        self.connection=connection
        self.reads=[]

    def execute(self,sql,args=()):
        rows=self.Rows(self.connection.execute(sql,args))
        self.reads.append((sql,args,rows))
        return rows

    def cursor(self):
        # additional_authorities requests a cursor through its read-only adapter.
        return self

    def close(self):
        pass  # owner_snapshot owns the SQLite connection

    def matches(self,connection):
        return all(connection.execute(q,args).fetchall()==rows for q,args,rows in self.reads)


def current_inventory(rows,mapping,holds,epoch):
    """Recheck all municipal inputs. Unrelated Collection WAL writes may continue."""
    if epoch==checkpoint():
        return epoch
    with owner_snapshot() as (dbs,fresh):
        sources=list(dbs)
        reads={n:CollectionReads(db) for n,db in enumerate(dbs) if n in (1,2)}
        for n,reader in reads.items():
            sources[n]=reader
        current,identity,pending,_=observe(PACKAGE/'site/resident',snapshot=(sources,fresh))
        check((current,identity,pending)==(rows,mapping,holds),'Stale inputs. Check again.')
        verified=pinned_epoch(FILES,fresh)
        if verified is not None:
            return verified
    # Re-open all ledgers together. Only the two busy Collection ledgers may
    # differ, and only when every query returns the exact same result.
    if reads and all(reader.reads for reader in reads.values()):
        for _ in range(3):
            with owner_snapshot() as (latest,signal):
                check(all(signal[3*n:3*n+2]==fresh[3*n:3*n+2] for n in range(len(FILES)) if n not in reads),
                      'Inputs changed during recheck. Check again.')
                check(all(reader.matches(latest[n]) for n,reader in reads.items()),
                      'Stale inputs. Check again.')
                verified=pinned_epoch(FILES,signal)
                if verified is not None:
                    return verified
    raise ValueError('Inputs changed during recheck. Check again.')


def process(db,scan,requests=(),method='local owner key'):
    base = edition.verify()
    pin(db,base)
    retained=editorial.baseline(db,base,WORK)
    before,original_book=editorial.resource(retained)
    author=editorial.capture()
    check(before.get('comparisons',{}).get('conflicts',{}).keys() <=
          author['book']['comparisons'].get('conflicts',{}).keys(),'Unresolved dispute removed')
    base['comparison_dependencies']=(before.get('comparisons',{}),author['book']['comparisons'])
    base['exposures']=exposures(db)
    rows,mapping,holds,epoch = observe(PACKAGE/'site/resident')
    check(rows, 'Empty authority inventory. Keep the last observation.')
    previous = {k:json.loads(raw) for k,raw in db.execute('select * from observed')}
    first = not previous
    delta = {} if first else observe_delta(previous,rows)
    # Keep missing and enriched rows visible across checks, even after a failed build.
    initial = {k:json.loads(v) for k,v in db.execute('select * from initial')} or previous or rows
    # Keep a tombstone for post-baseline arrivals too. An absent row cannot revoke a website source.
    for doc,raw in db.execute('select doc,value from missing'):
        if doc not in rows:
            initial.setdefault(doc,json.loads(raw))
    for doc in previous.keys()-rows.keys():
        initial.setdefault(doc,previous[doc])
    pending = observe_delta(initial,rows)
    processing_version = digest([VERSION,*[sha(HERE/(name+'.py')) for name in
                                      ('inputs','admission','edition','impact','workflow','editorial')],
                                 sha(Path(edition.build_resident.__file__)),sha(Path(edition.manage.__file__)),
                                 sha(Path(edition.compare.__file__)),author['validator']])
    reviews=history(db)
    items,patches,totals = plan(base,rows,pending,initial,mapping['register'],reviews)
    epoch=current_inventory(rows,mapping,holds,epoch)
    check(admission.approvals()[1]==base['approval_id'],'Stale inputs. Check again.')
    invalidate(db,scan,items,reviews)
    if requests:
        index={x['doc']:x for x in items}
        with db:
            for req in requests:
                check(req['doc'] in index,'Source no longer available')
                record(db,req,index[req['doc']],method)
    current=history(db)
    if current!=reviews:
        reviews=current
        items,patches,totals = plan(base,rows,pending,initial,mapping['register'],reviews)
    key = digest([processing_version,author,base['identity'],rows,mapping,holds,base['approval_id'],reviews,
                  sorted(base['exposures'].items())])
    additions={x['doc']:x['review']['proposal'] for x in items if x['state']=='proposed'}
    save_observation(db,scan,rows,delta,key)
    work_id = digest([processing_version,retained['manifest'],patches,additions,author])
    cached = db.execute('select outcome from processing where id=?',(work_id,)).fetchone()
    candidate = None
    if cached:
        candidate = json.loads(cached[0])
        candidate_ok(candidate)
        check(read(Path(candidate['path'])/'release.json')['preview_admissions']==additions,'Cached selection changed')
    elif patches or additions or author['authoring']!=original_book:
        destination = WORK/'candidates'/f'{scan}-{work_id[:12]}'
        candidate = edition.build(base,patches,destination,additions,editorial_inputs=author)
    after,prepared_book=editorial.resource(candidate or retained)
    check(author['authoring']==prepared_book and author==editorial.capture(),'Editorial inputs changed during processing')
    changes=editorial.differences(before,after,author['book'])
    editorial_result=dict(before=len(before['decision_briefs']),after=len(after['decision_briefs']),
                          authoring=prepared_book,changes=changes,inputs_changed=before['inputs']!=after['inputs'],
                          retained_authoring=original_book,
                          comparisons=editorial.comparison_differences(before,after,author['book']))
    edition.check_retained(base)
    check(admission.approvals()[1]==base['approval_id'],'Website approval file changed. Check again.')
    current_inventory(rows,mapping,holds,epoch)
    check(reviews==history(db) and base['exposures']==exposures(db),'Review changed during build')
    result = dict(baseline=retained['summary'],baseline_id=base['identity'],mapping=mapping,
                  retained=retained,original_snapshot=base['manifest']['snapshot'],editorial=editorial_result,
                  versions=len(base['versions']),additions=len(base['additions']),totals=totals,
                  archive=len(rows),catalogue=len(base['catalogue']),candidate=candidate,
                  items=items,holds=holds,first=first,delta=delta,reused=bool(cached),
                  admissions=additions,approval_id=base['approval_id'],approval_file=str(admission.APPROVALS),
                  changes=len(patches),version=VERSION,processor=processing_version,scan=scan,checked=now())
    with db:
        if candidate and not cached:
            db.execute('insert into processing values(?,?,?)',(work_id,scan,encode(candidate)))
        db.execute("update scans set result=?,status='complete' where id=?",(encode(result),scan))
    return result


def recover(db):
    with db:
        db.execute("""update scans set status='interrupted',error='Interrupted before completion'
                      where status in ('observing','processing')""")


@contextmanager
def exclusive():
    WORK.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (WORK/'scan.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def scan(request=None,*,method='local owner key'):
    with exclusive(), closing(database()) as db:
        recover(db)
        requests=request if isinstance(request,list) else [] if request is None else [request]
        with db:
            n = db.execute("insert into scans(at,status,version) values(?,'observing',?)",(now(),VERSION)).lastrowid
        try:
            return process(db,n,requests,method)
        except Exception as exc:
            with db:
                db.execute("update scans set status='failed',error=? where id=?",(str(exc),n))
            raise


def after_merge(item):
    """Opt-in hook for a future successful archive readback. No scheduler or queue writes."""
    checkpoint()
    with ro(FILES[1]) as db:
        row = db.execute("""select doc,sha from items i where i.id=? and city=?
            and stage='stored' and step='done' and exists
            (select 1 from events where entity='item' and ref=i.id and action='operator_merge')""",
                         (item,NAME)).fetchone()
    check(row, 'No successful Katzrin merge for item')
    with ro(FILES[0]) as db:
        check(db.execute('select 1 from documents where id=? and sha256=? and municipality=?',
                         (*row,NAME)).fetchone(),'Missing archive readback')
    return scan()


if __name__=='__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--merged-item',type=int)
    args=parser.parse_args()
    data=scan() if args.merged_item is None else after_merge(args.merged_item)
    print(data['scan'],data['totals'],data['changes'],'metadata updates',len(data['delta']),'new observations')
