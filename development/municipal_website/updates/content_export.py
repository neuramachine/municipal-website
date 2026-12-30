"""Private, additive Reader export. One pointer commits website and retrieval together."""
from collections import Counter, defaultdict, deque
from contextlib import contextmanager, closing
import fcntl
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from inputs import CITY, SITE, WORK, check, read, ro, sha, stamp, digest, encode, live_epoch
import content_editions as ed
import content_inventory as inventory
import published_reading as screens
import reader
from municipal_research import permit
from municipal_research.stories import sources

FORMAT = 'katzrin-private-reader/1'
DB = 'inventory.sqlite3'


def pinned(folder, key):
    check(isinstance(key,str) and len(key)==64 and all(c in '0123456789abcdef' for c in key),
          'Bad private export identifier')
    path = folder/key/'manifest.json'
    check(sha(permit.private(path))==key, 'Changed private export manifest')
    manifest = read(path)
    check(manifest['format']==FORMAT and manifest['city']==CITY, 'Different export contract')
    check(sha(permit.private(path.parent/DB))==manifest['index'], 'Changed private export')
    return manifest, path.parent


def check_base(parent):
    release = read(parent/'release.json')
    d = parent/'site/resident'
    settings = ed.knowledge.research_index.signature(d,CITY)
    with ro(d/'research.sqlite3') as db:
        check(json.loads(db.execute('select data from settings').fetchone()[0])['signature']==settings,
              'Stale full Reader research index')
    pins = {k:h for k,h in settings.items() if k not in ('format','city')}
    for name in ('content.json','research.sqlite3'):
        pins[name] = sha(d/name)
    check(all(not (d/n).is_symlink() and release['files']['resident/'+n]==h for n,h in pins.items()),
          'Reader file differs from retained release')
    return release, pins


def compare(previous, current, retired):
    """Compare revisions and traverse both old and new edges, including deleted supports."""
    dependents = defaultdict(set)
    for rows in (previous,current):
        for key,(_,deps) in rows.items():
            for ref in deps:
                dependents[ref].add(key)
    changes, queue = {}, deque()
    for key in sorted(previous.keys() | current.keys()):
        before = previous.get(key,(None,()))[0]
        after = current.get(key,(None,()))[0]
        state = ('new' if not before else 'unchanged' if before==after else
                 'superseded' if key in retired else 'withdrawn' if not after else 'changed')
        changes[key] = [state,before,after,False]
        if state!='unchanged':
            queue.append(key)
    seen = set(queue)
    while queue:
        for dep in dependents[queue.popleft()]:
            if dep in current:
                changes[dep][3] = True
            if dep not in seen:
                seen.add(dep)
                queue.append(dep)
    return changes


def revisions(rows):
    return {k:(v['revision'],v['dependencies']) for k,v in rows.items()}


def old_revisions(path):
    with ro(path/DB) as db:
        return {key:(rev,json.loads(deps)) for key,rev,deps in db.execute(
            'select key,revision,dependencies from entries')}


def impact(db, before, after, *, references=()):
    """Plan from exact source identities. A catalogue change is a reason to review, never a correction."""
    delta=ed.inbox.changes(before,after)
    result=dict(changes=delta,review=[],withhold=[],research_started=False)
    if not delta:
        return result
    previous={key:(rev,json.loads(deps)) for key,rev,deps in
              db.execute('select key,revision,dependencies from entries')}
    pending=previous.copy()
    withdrawn=previous.copy()
    earlier=set(references)
    leads={}
    check(all(h not in delta and before['rows'].get(h,{}).get('reader') for h in earlier),
          'Expected unchanged earlier Reader sources')
    for doc,h in db.execute("select key,json_extract(payload,'$.sha') from entries where kind='document'"):
        if h in earlier:
            leads[doc]=h
        if h not in delta:
            continue
        if delta[h]['kind'] in ('withdrawn','reader_withdrawn'):
            del withdrawn[doc]
            del pending[doc]
        else:
            pending[doc]=(delta[h]['after'],previous[doc][1])
    def affected(next_version):
        return {k for k,(status,_,__,dependent) in compare(previous,next_version,{}).items()
                if dependent or status!='unchanged'}
    blocked=affected(withdrawn)
    result.update(review=sorted(affected(pending)-blocked),withhold=sorted(blocked))
    if earlier:
        # These are candidates for an investigator. Nothing was retracted and
        # no factual update is authorized just because a source was suggested.
        check(set(leads.values())==earlier, 'Unknown earlier Reader source')
        result['possible_updates']=sorted(k for k,(_,deps) in previous.items()
            if k.startswith(('event:','reading:','fact:','finding:')) and
            k not in blocked and any(ref in leads for ref in deps))
    return result


def supersessions(state, prior):
    replacements = {}
    for edit in state['retirements']:
        target = edit['target']
        for kind in ('event','question'):
            key = kind+':'+target
            if key in prior:
                replacements[key] = 'card:'+edit['card']
                for part in prior:
                    if part.startswith('part:'+target+'#'):
                        replacements[part] = key
    for card in state['superseded']:
        replacements['card:'+card] = None
    return replacements


def write_index(path, rows, changes):
    check(all(set(v['dependencies'])<=rows.keys() for v in rows.values()), 'Unbound export dependency')
    with closing(sqlite3.connect(path)) as db:
        path.chmod(0o600)
        db.executescript("""
          CREATE TABLE entries(key TEXT PRIMARY KEY,kind TEXT NOT NULL,id TEXT NOT NULL,
            revision TEXT NOT NULL,origin TEXT NOT NULL,uses TEXT NOT NULL,
            dependencies TEXT NOT NULL,payload TEXT NOT NULL);
          CREATE INDEX categories ON entries(kind,id);
          CREATE TABLE changes(key TEXT PRIMARY KEY,status TEXT NOT NULL,before TEXT,
            after TEXT,revalidate INTEGER NOT NULL);
        """)
        db.executemany('insert into entries values(?,?,?,?,?,?,?,?)',(
            (k,v['kind'],v['id'],v['revision'],v['origin'],encode(v['uses']),
             encode(v['dependencies']),encode(v['payload'])) for k,v in sorted(rows.items())))
        db.executemany('insert into changes values(?,?,?,?,?)',((k,*v) for k,v in changes.items()))
        db.commit()
        check(db.execute('pragma integrity_check').fetchall()==[('ok',)], 'Broken private inventory')


def connect(db, resident):
    # The only inherited rows are allowlisted original passages. Never UNION old answers.
    # Older snapshots may still reference a subsequently concealed original.
    # Filter before joining any text, without changing the saved edition.
    held=ed.jobs.text_holds()
    if held:
        db.execute('create temp table held_text(sha text primary key)')
        db.executemany('insert into held_text values(?)',[(h,) for h in held])
        db.execute("""create temp view entries as select * from main.entries e
          where e.kind!='source' or not exists
            (select 1 from held_text h where h.sha=json_extract(e.payload,'$.locator.sha'))""")
    db.execute('attach database ? as retained',((resident/'research.sqlite3').as_uri()+'?mode=ro&immutable=1',))
    db.executescript("""
        CREATE TEMP VIEW items AS
        SELECT i.kind,i.id,i.title,i.body,i.details FROM retained.items i
          JOIN entries e ON e.kind=i.kind AND e.id=i.id WHERE i.kind='source'
        UNION ALL
        SELECT kind,id,json_extract(payload,'$.title'),json_extract(payload,'$.text'),
          json_object('links',json_extract(payload,'$.links'),'metadata',json_extract(payload,'$.metadata'))
          FROM entries WHERE json_type(payload,'$.metadata')='object';
        PRAGMA query_only=ON;
    """)
    # Do not accidentally fall through to historical answers through the attachment.
    def active_only(action, table, column, schema, via):
        if action==sqlite3.SQLITE_READ and schema=='retained' and via!='items':
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    db.set_authorizer(active_only)


def verify_index(path, resident, rows, changes):
    with ro(path/DB) as db:
        connect(db,resident)
        check(db.execute('select count(*) from entries').fetchone()[0]==len(rows), 'Incomplete export')
        check({k:[s,a,b,bool(r)] for k,s,a,b,r in db.execute('select * from changes')}==changes,
              'Wrong export change set')
        for key,kind,ident,rev,origin,uses,deps,data in db.execute('select * from entries'):
            check(kind+':'+ident==key and
                  rev==rows[key]['revision']==inventory.revision(kind,key,origin,json.loads(data),
                                                                 json.loads(uses),json.loads(deps)) and
                  data==encode(rows[key]['payload']),
                  'Changed export entry')
        expected = {k for k,x in rows.items() if x['kind']=='source' or 'metadata' in x['payload']}
        for kind,ident,title,text,details in db.execute('select * from items'):
            key = kind+':'+ident
            item = rows[key]['payload']
            if kind=='source':
                check(item['content']==digest([title,text]) and item['locator']==json.loads(details),
                      'Source mismatch in joined index')
            else:
                check((title,text)==(item['title'],item['text']) and
                      digest(json.loads(details))==digest(dict(metadata=item['metadata'],links=item['links'])),
                      'Private Reader item differs')
            expected.remove(key)
        check(not expected, 'Missing active retrieval items')


def reading(resident, timeline, db, guard):
    index = screens.edition_readings(resident,CITY,timeline)
    panels = {k:json.loads(p) for k,p in db.execute("select id,payload from entries where kind='panel'")}
    screens.add_panels(index,{k:inventory.panel_card(v) for k,v in panels.items()})
    index.panel_sources = {k:[f['sources'] for f in v['fields']] for k,v in panels.items()}
    check(panels.keys()<=index.cards.keys(), 'Unavailable panel')
    return screens.PrivateReadings(CITY,index,guard)


def review_data(spec):
    if not spec:
        return {}
    path = Path(spec['path'])
    check(path.is_relative_to(WORK) and sha(permit.private(path))==spec['sha'], 'Unbound page reviews')
    data = read(path)
    check(sha(path)==spec['sha'], 'Page reviews changed')
    return data

def watched_inputs(home, resident, pins, state, review, files):
    state['text_holds']=ed.jobs.text_holds()
    watched = state['watched'] | {home/'current.json', inventory.EXTRACT, inventory.PROJECT}
    watched.update(resident/n for n in pins)
    watched.update(SITE.parent/p for p in files)
    for case in state['roots']:
        watched.update([case/'permissions.json',case/'snapshot.json'])
    if review:
        watched.add(Path(review['path']))
    return watched


def guard_for(watched, release, state):
    import store
    parent_active = reader.access_guard(release)
    epoch = None
    verified_scan=state.get('observed_scan')
    baseline = {p:stamp(p) for p in watched}
    def guard():
        nonlocal epoch,verified_scan
        if 'text_holds' in state:
            check(ed.jobs.text_holds()==state['text_holds'],'Source text access changed. Reopen the private export.')
        for _ in range(2):
            check(parent_active() and all(not p.is_symlink() and stamp(p)==s for p,s in baseline.items()),
                  'Stale private export. Reopen the current edition.')
            if state.get('observed_scan'):
                latest=ed.jobs.latest()
                if latest!=verified_scan:
                    number,folder=state['observed_scan']
                    check(state.get('closed_reader') and
                          ed.jobs.same_release(folder,latest[1],scan=number)==state['closed_reader']
                          and latest==ed.jobs.latest(),'Source scan changed. Reopen the current edition.')
                    verified_scan=latest
            now=live_epoch([store.CORPUS])
            if epoch==now:
                return
            # A concurrent write can affect an unrelated municipality. Only repeat
            # a successful check across a changed archive, never a rejected grant.
            for case, keys in state['roots'].items():
                sources.check(read(case/'snapshot.json'),case,keys)
            if now==live_epoch([store.CORPUS]):
                epoch=now
                return
        raise ValueError('Source archive changed during both permission checks. Reopen the current edition.')
    guard()
    return guard


def prepare(home, root, info, state, pointer, *, review=None, withdraw=(), studies=None):
    """Stage, close, read back and check. The caller owns write.lock and the sole pointer swap."""
    check(home==ed.jobs.folder('simulation'), 'Private simulation only')
    folder = home/'exports'
    folder.mkdir(mode=0o700,exist_ok=True)
    permit.private(folder)
    prior, previous = {}, None
    if pointer.get('export'):
        prior, previous = pinned(folder,pointer['export'])
        check(prior['edition']==pointer['edition'] and prior['receipt']==pointer['receipt'],
              'Previous site and retrieval receipts disagree')
    if review is None:
        review = prior.get('review')
    admitting = review!=prior.get('review')
    if admitting:
        check(review['edition']==info['edition'], 'Review belongs to a different originating edition')
    data = review_data(review)
    retired = inventory.retired_reviews(data,prior.get('withdrawn_reviews',[]),withdraw)
    parent = ed.parent_for(info['parent'])
    d = parent/'site/resident'
    release, pins = check_base(parent)
    base = read(d/'timeline.json')
    current = state['site']
    check(all(current[k]==base[k] for k in ('source_formats','source_copies')), 'Unreconciled source catalogue')
    p, geo, content = (read(d/n) for n in ('presentation.json','geography.json','content.json'))
    versions = ed.preview.citation_versions(parent)
    docs = inventory.catalogue(d,base,release)
    old = inventory.website_rows(base,p,geo,versions,docs)
    inventory.validate_history(d,old)
    owners = {v['reader']:k for k,v in state['links'].items() if v.get('reader')}
    rows = inventory.website_rows(current,p,geo,versions,docs,old,owners)
    a = inventory.project(base,p,content,pins['content.json'],info['parent'])
    b = inventory.project(current,p,content,pins['content.json'],info['edition'])
    panels, held = inventory.panels(base,current,old,rows,a,b,prior.get('panels'))
    if not previous:
        check(panels and not held, 'Establish the initial panel baseline against both editions')
    from knowledge_updates import placements, study_rows, pin_study
    if studies is None:
        studies = prior.get('studies',[])
    for pin in studies:
        if pin not in prior.get('studies',[]):
            check(pin==pin_study(Path(pin['path']),exclude=pin['exclude'],index_only=pin.get('index_only',{})),
                  'New study must reproduce from the signed source job')
    findings, pending = study_rows(studies,state)
    watched = watched_inputs(home,d,pins,state,review,b['files'])
    guard = guard_for(watched,release,state)
    inventory.reviewed_rows(rows,root,state)
    check(rows.keys().isdisjoint(findings), 'Conflicting study entries')
    rows.update(findings)
    held_links = placements(home,rows,state)
    withheld = inventory.independent_pages(rows,root,state,data,admitting=admitting,retired=retired)
    # An initial rebuild of the same edition can change the identity scheme.
    # Compare like with like against the retained Reader, never against foreign revisions.
    baseline = not previous or prior.get('revision_policy')!='content/1'
    check(not previous or not baseline or info['edition']==prior['edition'], 'Rebuild the current inventory first')
    for key,row in inventory.source_rows(d,docs):
        if row['payload']['locator']['sha'] in state['text_holds']:
            continue
        check(key not in rows,'Repeated source identity')
        rows[key] = row
        if baseline:
            old[key] = row
    before = revisions(old) if baseline else old_revisions(previous)
    replacements = supersessions(state,before)
    changes = compare(before,revisions(rows),replacements)
    with TemporaryDirectory(dir=folder) as tmp:
        dest = Path(tmp)
        write_index(dest/DB,rows,changes)
        verify_index(dest,d,rows,changes)
        with ro(dest/DB) as db:
            reading(d,current,db,guard)
        extract = read(inventory.EXTRACT)
        manifest = dict(format=FORMAT,city=CITY,edition=info['edition'],receipt=sha(root/'edition.json'),
            parent=info['parent'],previous=pointer.get('export'),index=sha(dest/DB),base=pins,
            revision_policy='content/1',compared_to='retained' if baseline else pointer['export'],
            review=review,withdrawn_reviews=retired,held_readings=withheld,held_links=held_links,
            studies=studies,held_findings=pending,held_source_text=state['text_holds'],
            panels=panels,held_panels=held,
            projection=b['files'],projector=sha(inventory.PROJECT),extract=sha(inventory.EXTRACT),
            file_match={k:extract[k]==pins[k+'.json'] for k in ('timeline','presentation')},
            replacements=replacements,retirements=state['retirements'],publication=False,
            counts=Counter(row['kind'] for row in rows.values()),changes=Counter(v[0] for v in changes.values()),
            revalidate=sum(v[3] for v in changes.values()))
        sources.save(dest/'manifest.json',manifest)
        key = sha(dest/'manifest.json')
        guard()
        if not (folder/key).exists():
            dest.rename(folder/key)
        pinned(folder,key)
    return key, guard


class Snapshot:
    def __init__(self, manifest, db, resident, site, guard):
        self.manifest, self.db, self.guard = manifest,db,guard
        self.reading = reading(resident,site,db,guard)

    def get(self, key):
        self.guard()
        return self._entry(key)

    def _entry(self,key):
        row = self.db.execute('select * from entries where key=?',(key,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        for name in ('payload','uses','dependencies'):
            out[name] = json.loads(out[name])
        if out['kind']=='source':
            title,text = self.db.execute("select title,body from items where kind='source' and id=?",
                                         (out['id'],)).fetchone()
            out['payload'].update(title=title,text=text)
        return out

    def context(self,key):
        """Follow approved dependencies, keeping each item's provenance and allowed uses distinct."""
        self.guard()
        root=self._entry(key)
        if root is None:
            return None
        linked=[row[0] for row in self.db.execute(
            """SELECT e.key FROM entries e WHERE e.kind IN
                 ('card','finding_link','update_link','relationship','assignment')
               AND EXISTS (SELECT 1 FROM json_each(e.dependencies) d WHERE d.value=?)
               ORDER BY e.key""",(key,))]
        entries={key:root}
        # A researcher may cite the same passage in several conclusions.
        # Supply each approved interpretation with its other supporting passages.
        # Never copy one conclusion's date or limitations onto the source itself.
        if root['kind']=='fact':
            for consumer in linked:
                if consumer.startswith('card:'):
                    item=self._entry(consumer)
                    check(item['payload']['binding']['claims'].get(root['id'])==
                          root['payload']['finding']['revision'], 'Stale source interpretation')
                    entries[consumer]=item
        queue=deque(entries.values())
        while queue:
            row=queue.popleft()
            deps=list(row['dependencies'])
            if row['kind']=='event':
                record=row['payload']['metadata'].get('record')
                if record:
                    deps.append('decision:'+record)
            for ref in deps:
                if ref not in entries:
                    item=self._entry(ref)
                    check(item is not None, 'Missing current context for '+ref)
                    entries[ref]=item
                    queue.append(item)
        # Same-page readings supply context. They do not independently verify each
        # conclusion and must never be used to promote a placement to a fact.
        def locator(page):
            return (page['sha'],page['physical'],page['image'])
        pages=set()
        for row in entries.values():
            value=row['payload']
            if row['kind']=='finding':
                pages.update(map(locator,value['pages'].values()))
            elif row['kind']=='fact':
                pages.update(map(locator,value['finding']['evidence']))
            elif row['kind']=='reading':
                pages.add(locator(value['source']))
        nearby={}
        related={}
        if pages:
            for k,source in self.db.execute(
                    "select key,json_extract(payload,'$.source') from entries where kind='reading'"):
                page=json.loads(source)
                if k not in entries and locator(page) in pages:
                    nearby[k]=self._entry(k)
            # Look in both directions, but never spread to another page through
            # an unrelated co-citation. This is context, not a supersession order.
            for k,raw in self.db.execute(
                    "select key,json_extract(payload,'$.pages') from entries where kind='finding'"):
                if k not in entries and any(locator(p) in pages for p in json.loads(raw).values()):
                    related[k]=self._entry(k)
        self.guard()
        return dict(edition=self.manifest['edition'],key=key,entries=entries,
                    related_readings=nearby,related_findings=related,referenced_by=linked)

    def impact(self, before, after, *, references=()):
        self.guard()
        result=impact(self.db,before,after,references=references)
        self.guard()
        return result


@contextmanager
def open_current(home=None, *, staged=None):
    """Recheck grants at open and call guard again before releasing any cached answer."""
    home = home or ed.jobs.folder('simulation')
    check(home==ed.jobs.folder('simulation'), 'Private simulation only')
    pointer = read(permit.private(home/'current.json'))
    meta, path = pinned(home/'exports',pointer['export'] if staged is None else staged)
    if staged is not None:
        check(meta['previous']==pointer['export'], 'Staged export has a different active predecessor')
    check(meta['edition']==pointer['edition'] and meta['receipt']==pointer['receipt'], 'Unpaired export')
    root = Path(ed.current(home)['path'])
    info,state = ed.verify(home,root)
    check(info['parent']==meta['parent'] and info['edition']==meta['edition'], 'Stale source baseline')
    parent = ed.parent_for(meta['parent'])
    d = parent/'site/resident'
    release, pins = check_base(parent)
    check(pins==meta['base'] and meta['extract']==sha(inventory.EXTRACT) and
          meta['projector']==sha(inventory.PROJECT) and
          all(sha(SITE.parent/n)==h for n,h in meta['projection'].items()), 'Rebuild the Reader projection')
    from knowledge_updates import study_rows
    findings, pending = study_rows(meta.get('studies',[]),state)
    watched = watched_inputs(home,d,pins,state,meta['review'],meta['projection'])
    guard = guard_for(watched | {path/'manifest.json',path/DB},release,state)
    check(pointer==read(home/'current.json'), 'Edition switched during verification')
    pages = {}
    held = inventory.independent_pages(pages,root,state,review_data(meta['review']),
                                       retired=meta['withdrawn_reviews'])
    with ro(path/DB) as db:
        db.row_factory = sqlite3.Row
        connect(db,d)
        check(pending==meta.get('held_findings',{}) and
              dict(db.execute("select key,revision from entries where kind in ('finding','finding_link')"))
                  =={k:v['revision'] for k,v in findings.items()}, 'Different active knowledge or permissions')
        check(held==meta['held_readings'] and dict(db.execute("select key,revision from entries where kind='reading'"))
              =={k:v['revision'] for k,v in pages.items()}, 'Different active review permissions')
        snapshot = Snapshot(meta,db,d,state['site'],guard)
        guard()
        yield snapshot
        guard()


def stage(expected, *, studies=None, review=None, withdraw=()):
    """Build against the verified current edition without changing the active Reader or export."""
    home=ed.jobs.folder('simulation')
    with (home/'write.lock').open('a') as fd:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pointer=read(permit.private(home/'current.json'))
        check(pointer==expected and pointer.get('export'), 'Stale active Reader or retrieval snapshot')
        root=Path(ed.current(home)['path'])
        info,state=ed.verify(home,root)
        key,guard=prepare(home,root,info,state,pointer,studies=studies,review=review,withdraw=withdraw)
        guard()
        check(read(home/'current.json')==pointer, 'Changed active edition')
        return key


def stage_updates(expected, *, job=None, index_only=(), exclude=(), base=None):
    """Stage completed research without activating it or changing a source permission.

    The optional job, source grants and previous candidate are local operator inputs.
    An existing candidate contributes only study requests. Its rows are never trusted.
    """
    from knowledge_updates import study_requests
    home=ed.jobs.folder('simulation')
    check(read(permit.private(home/'current.json'))==expected and expected.get('export'),
          'Stale active Reader or retrieval snapshot')
    active,_=pinned(home/'exports',expected['export'])
    retained=active.get('studies',[])
    if base is not None:
        previous,_=pinned(home/'exports',base)
        check(previous['previous']==expected['export'] and previous['edition']==expected['edition']
              and previous['receipt']==expected['receipt'] and previous['review']==active['review']
              and previous['withdrawn_reviews']==active['withdrawn_reviews'],
              'Candidate belongs to a different active edition or review')
        pending=previous.get('studies',[])
        by_path={p['path']:p for p in pending}
        for pin in retained:
            other=by_path.get(pin['path'],{})
            check(other.get('receipt')==pin['receipt'] and set(pin['exclude'])<=set(other['exclude'])
                  and pin.get('index_only',{}).items()<=other.get('index_only',{}).items(),
                  'Candidate dropped an active study, grant or withdrawal')
        retained=pending
    studies=study_requests(home,retained,job=job,index_only=index_only,exclude=exclude)
    return stage(expected,studies=studies)


def install(expected, *, review=None, withdraw=()):
    """Local owner command. Never accept a file or a review pin from a web request."""
    home = ed.jobs.folder('simulation')
    with (home/'write.lock').open('a') as fd:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        current = ed.current(home)
        check(not current['seed'] and current['edition']==expected,'Wrong simulation edition')
        ed.swap(home,Path(current['path']),expected,export_options=dict(review=review,withdraw=withdraw))
    return read(home/'current.json')['export']
