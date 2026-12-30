"""Private, on-demand continuation of verified resident investigations.

A scan advances observation only. Approval advances the reviewed baseline. Both
point at immutable records, so an interrupted comparison cannot consume work.
"""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

import archived_research as web
import content_jobs as jobs
from inputs import CODE, FIELDS, WORK, check, digest, read, ro, sha
from municipal_research import permit
from municipal_research.stories import sources
import resident_followup as follow
import resident_questions as questions
import resident_state as state
import resident_updates as updates
import story_inbox

HOME=WORK/'content'/'resident'
FORMAT=1


def put(root,name,value,*,replace=False):
    """A crash leaves the previous complete pointer or the new complete pointer."""
    check(root==permit.private(root) and Path(name).name==name,'Invalid private destination')
    dest=root/name
    with TemporaryDirectory(dir=root) as tmp:
        staged=Path(tmp)/'new'
        sources.save(staged,value)
        if replace:
            os.replace(staged,dest)
        else:
            try:
                os.link(staged,dest)
            except FileExistsError:
                check(read(permit.private(dest))==value,'Conflicting immutable receipt')
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return dest


def save(home,kind,value):
    key=digest(value)
    put(state.private_folder(home/kind),key+'.json',value)
    return key


def load(home,kind,key):
    check(re.fullmatch('[0-9a-f]{64}',key),'Invalid receipt ID')
    value=read(permit.private(home/kind/(key+'.json')))
    check(key==digest(value),'Changed '+kind+' receipt')
    return value


def current(home):
    key=state.pointer(home)
    check(key,'Initialize the verified resident baseline')
    base=load(home,'editions',key)
    check(base['format']==FORMAT and base['code']==CODE and base['publication'] is False,
          'Different authority or scope')
    return key,base


def original_study(study):
    """Import a complete, independently replayed study once, without changing it."""
    study=permit.private(study)
    config=read(permit.private(study/'intake.json'))
    archive=read(permit.private(study/'archive.json'))
    home=study/'state'/str(CODE)
    version=state.pointer(home)
    record=state.verify_packet(permit.private(home/version),version)['body']
    _,stages,guard=updates.assemble(study,CODE)
    prior=None
    for data,receipt in stages:
        prior=digest(dict(code=CODE,prior=prior,data=data,review=receipt))
    check(sha(study/'archive.json')==config['archive'] and prior==version==state.pointer(home)
          and data==record['data'] and record['code']==CODE,'Unbound initial resident history')
    inputs=record['review']['inputs']
    old=updates.with_metadata(updates.extend(archive,inputs.get('added',{})),inputs.get('metadata',{}))
    path=Path(config['previous'])
    previous=read(permit.private(path/'review/final.json'))
    web_jobs={}
    for row in previous['web']:
        folder=web.HOME/'jobs'/row['job']/'case'
        snap=read(permit.private(folder/'snapshot.json'))
        for h in snap['objects']:
            web_jobs[h]=dict(job=row['job'],snapshot=digest(snap),grant=snap['objects'][h]['grant'])
    reader=read(Path(config['parent'])/'release.json')
    check(old['parent']==sha(Path(config['parent'])/'release.json'),'Different intake release')
    guard()
    return dict(format=FORMAT,code=CODE,publication=False,prior=None,data=data,
        study=str(study),source=version,archive=old,web=web_jobs,
        geography=reader['files']['resident/geography.json'],bindings=bindings(data,old),
        supplements=[],mode='local')


def bindings(data,snapshot):
    docs={p['sha'] for q in follow.all_questions(data).values()
          for v in q['versions'] for p in v['proof'] if 'page' in p}
    return {h:{k:snapshot['rows'][h][k] for k in ('file','owner')} for h in sorted(docs)}


def initialize(home,study):
    check(home.is_relative_to(WORK) and home==state.private_folder(home),'Expected private local workspace')
    with state.lock(home):
        if not state.pointer(home):
            start=original_study(study)
            key=save(home,'editions',start)
            put(home,'current.json',dict(edition=key),replace=True)
        key,base=current(home)
        check(base['study']==str(study),'Wrong resident study')
        return key


def web_holds(base,parent):
    """Recheck each enrolled grant and actual section. No webpage goes to a PDF worker."""
    by_hash={}
    for q in follow.all_questions(base['data']).values():
        for v in q['versions']:
            for p in v['proof']:
                if 'section' in p:
                    by_hash.setdefault(p['sha'],[]).append(p)
    held={}
    for h,parts in by_hash.items():
        try:
            auth=base['web'][h]
            folder=web.HOME/'jobs'/auth['job']/'case'
            snapshot=read(permit.private(folder/'snapshot.json'))
            check(auth['snapshot']==digest(snapshot) and snapshot['objects'][h]['grant']==auth['grant'],
                  'Different archived review')
            # These grants were issued for one Reader manifest, even when a
            # second package carries an identical text excerpt.
            grant=read(permit.private(folder/'permissions.json'))[h]
            path=WORK/'web-rights'/(auth['grant']+'.json')
            check(sha(permit.private(path))==digest(grant)==auth['grant'] and
                  not path.with_suffix('.revoked').exists() and not grant.get('withdrawn')
                  and grant['parent']==snapshot['parent']==sha(parent/'release.json') and grant['city']==CODE,
                  'Archived research permission changed')
            item=web.capture(parent,h)
            check(digest(item)==grant['content'] and all(p['url']==item['url'] and
                  item['words'][str(p['section'])]==p['sectionText'] for p in parts),
                  'Changed archived section')
        except (OSError,ValueError,KeyError,sqlite3.Error):
            held[h]='Web evidence or original approval unavailable'
    return held


def retained(data,denied,*,geo=True,changed=()):
    """Filter dependencies without discarding unrelated subjects or their reviewed links."""
    copy=deepcopy(follow.without(data,denied))
    visible=follow.all_questions(copy)
    topics={p['id'] for p in copy['projects']}
    for p in copy['projects']:
        if not geo:
            p.pop('map',None)
            p['matches']=[m for m in p['matches'] if not m['key'].startswith('area:')]
    def valid(x):
        q=visible.get(x['question'])
        return q and (not x.get('revision') or q['versions'][-1]['revision']==x['revision'])
    for i in copy['interests']:
        i['picks']=[p for p in i['picks'] if valid(p) and p['question'] not in changed]
    copy['interests']=[i for i in copy['interests'] if i['picks']]
    if 'continuing' in data:
        nav=deepcopy(data['continuing'])
        for field in ('windows','checks'):
            nav[field]=[x for x in nav[field] if valid(x)]
        nav['collections']=[g for g in nav['collections'] if all(
            s['question'] in visible and s['question'] not in changed and
            s['revision'] in {v['revision'] for v in visible[s['question']]['versions']}
            for s in g['steps'])]
        nav['related']=[pair for pair in nav['related'] if set(pair)<=visible.keys()]
        if not geo:
            nav['places']=[]
        for place in nav['places']:
            place['projects']=[p for p in place['projects'] if p['project'] in topics]
        copy['continuing']=nav
    return copy


def denied_sources(base,now):
    """Permission and original identity are independent of catalogue interpretation."""
    denied={}
    for h,binding in base['bindings'].items():
        row=now['rows'].get(h)
        if not row or not row['reader']:
            denied[h]='Source withdrawn or no Reader permission'
        elif any(row.get(k)!=v for k,v in binding.items()):
            denied[h]='Source file or owner grant has changed'
    return denied


def reader_fields(parent):
    """Read the Reader's exact catalogue projection. Search years are never issue dates."""
    stamp=read(parent/'release.json')
    path=parent/'site/resident/corpus.sqlite3'
    check(sha(path)==stamp['files']['resident/corpus.sqlite3'],'Changed Reader catalogue')
    names=set(FIELDS.values())|{'catalog_title','catalog_year_strings','catalog_year_role','catalog_date_role'}
    result={}
    with ro(path) as db:
        for doc,h,raw in db.execute("select id,sha256,metadata_json from documents where media_type='application/pdf'"):
            if doc!='doc-'+h[:20] or stamp['citations'].get(doc)!=h or doc in stamp.get('preview_admissions',{}):
                continue
            result[h]={k:v for k,v in json.loads(raw or '{}').items() if k in names}
    return result


def metadata_delta(previous,current,rows):
    """Only track an edited field for a previously visible original, including removals."""
    result={}
    for h in previous.keys() & current.keys() & rows.keys():
        old,new=previous[h],current[h]
        if old!=new and rows[h]['reader']:
            result[h]={k:new.get(k) for k in old.keys()|new.keys() if old.get(k)!=new.get(k)}
    return {h:r for h,r in result.items() if r}


def source_revisions():
    """Detect changed page text or signed readings even with identical bytes and metadata."""
    with ro(WORK/'updates.sqlite3') as db:
        row=db.execute("select id,status from scans order by id desc limit 1").fetchone()
        check(row and row[1]=='complete','Finish the source scan first')
        return {h:digest([pages,readings,proofs]) for h,pages,readings,proofs in db.execute(
            """select json_extract(value,'$.sha'), json_extract(value,'$.pages'),
                      json_extract(value,'$.passages'), json_extract(value,'$.reviews') from observed""")}


def seed_revisions():
    # Migration from the last completed inventory, before the first manual scan.
    path=HOME/'reading-baseline.json'
    if (HOME/'current.json').exists() and not path.exists():
        put(HOME,path.name,source_revisions())


def reading_changes(rows,original,now):
    for h,row in rows.items():
        if h in now and original.get(h)!=now[h]:
            row['reading']=now[h]


def observe(base):
    import reader
    scan,parent=jobs.latest()
    identity,site,manifest=story_inbox.baseline(parent)
    if base['archive']['parent']!=identity:
        from compare import inspect
        inspect(parent)
    guard=reader.access_guard(manifest)
    check(guard(),'Reader permission withdrawn')
    archive=base['archive']
    receipts=story_inbox.classifications(WORK/'updates.sqlite3',scan,identity)
    metadata={h:v['classification'] for h,v in archive['rows'].items() if v['classification']}
    now=updates.capture(parent)
    fields={}
    if 'reader_fields' in base or archive['parent']!=identity:
        import content_editions
        before=base.get('reader_fields')
        if before is None:
            before=reader_fields(content_editions.parent_for(archive['parent']))
        fields=reader_fields(parent)
        for h,changes in metadata_delta(before,fields,archive['rows']).items():
            if now['rows'].get(h,{}).get('reader'):
                metadata[h]=metadata.get(h,{})|changes
    for h,r in receipts.items():
        metadata[h]=metadata.get(h,{})|r['after']
    if base.get('mode')=='local' and (HOME/'reading-baseline.json').exists():
        reading_changes(now['rows'],read(permit.private(HOME/'reading-baseline.json')),source_revisions())
    now=updates.with_metadata(now,metadata)
    denied=denied_sources(base,now)|web_holds(base,parent)
    permitted=set(base['bindings'])-denied.keys()
    if permitted:
        live=sources.available()
        holds=jobs.text_holds()
        for h in permitted:
            row=live.get(h)
            if h in holds or not row or digest(row)!=base['bindings'][h]['owner'] or sha(Path(row['path']))!=h:
                denied[h]='Changed or missing cited original'
    geography=manifest['files'].get('resident/geography.json')
    check(now['parent']==identity and (scan,parent)==jobs.latest() and guard(),
          'Reader changed during comparison')
    result=dict(archive=now,denied=denied,geography=geography,receipts=digest(receipts))
    if fields:
        result['reader_fields']=fields
    return result,scan,parent


def compare(base,seen,hints):
    old,now=base['archive'],seen['archive']
    delta=story_inbox.changes(old,now)
    # Resolve the same authority in changed editions only after completing the
    # permission check. Preserve the old identity in the audit record.
    same=dict(old,parent=now['parent'],version=digest([now['parent'],old['rows']]))
    task=follow.assignment(base['data'],same,now,hints)
    denied=set(seen['denied'])
    filtered=retained(base['data'],denied,geo=seen['geography']==base['geography'])
    withheld=sorted(follow.all_questions(base['data']).keys()-follow.all_questions(filtered).keys())
    docs=(task or {}).get('documents',{})
    for h in denied & docs.keys():
        if not now['rows'].get(h,{}).get('reader') or seen['denied'][h]=='Changed or missing cited original':
            docs[h].update(permitted=False,leads=[])
    return dict(documents=docs,affected=sorted(set((task or {}).get('affected',[]))|set(withheld)),
        withheld=withheld,denied=seen['denied'],reader_changed=old['parent']!=now['parent'],
        prior=old['version'],after=now['version'],geo_held=seen['geography']!=base['geography'],
        changes=len(delta),visible=digest(filtered))


def interrupted_sources(home):
    """Isolate submitted work. Only untouched deliveries can enter a later manual scan."""
    held=set()
    for folder in jobs.jobs(home):
        path=folder/'operator/plan.json'
        if not path.exists() or (folder/'review/replay.json').exists():
            continue
        plan=read(permit.private(path))
        with jobs.story_review.database(folder/'case') as db:
            key=plan['job']
            row=db.execute('select state from jobs where id=?',(key,)).fetchone()
            check(row,'Missing research job')
            if row[0] not in ('submission_unknown','partial','failed'):
                continue
            turns=db.execute('select packet from turns where job=? order by seq',(key,)).fetchall()
        if not turns:
            continue
        request=read(permit.private(folder/'intake.json'))
        desk=read(permit.private(folder/'case/desk.json'))
        groups=request['deliveries']
        check(digest(desk)==plan['scope']['desk'] and digest(request)==desk['intake']
              and plan['scope']['deliveries']==groups==desk['deliveries']
              and set(request['observations'])=={h for g in groups for h in g},
              'Interrupted research has an inconsistent source scope')
        # Every delivery begins with a page selection. Include the interrupted
        # one and all prior ones. Never infer a usable answer from a partial job.
        packets=[json.loads(p)['packet'] for p, in turns]
        surveys=[set(p.get('incoming',{})) for p in packets if p['role']=='choose original pages']
        expected=[{'d'+h[:7] for h in group} for group in groups]
        if (not surveys or surveys!=expected[:len(surveys)] or
                packets[0]['role']!='choose original pages'):
            held.update(request['observations'])
        else:
            held.update(h for group in groups[:len(surveys)] for h in group)
        held.update(request.get('references',{}))
    return sorted(held)


def record(home,key,base,seen,hints):
    """No change is acknowledged at scan time. A later withdrawal invalidates old proposals."""
    check(state.pointer(home)==key,'Resident edition changed during observation')
    cursor=home/'observed.json'
    previous=read(permit.private(cursor)) if cursor.exists() else {}
    observation=save(home,'observations',seen)
    value=compare(base,seen,hints)
    if base.get('mode')=='local' and (paused:=interrupted_sources(home)):
        value['paused']=paused
    version=digest([key,observation,value])
    if previous.get('version')==version:
        prior=load(home,'queue',previous['case'])
        check(prior['version']==version and prior['base']==key and prior['observation']==observation
              and prior['report']==value,'Changed resident queue')
        return previous['case'],prior,False
    item=dict(base=key,observation=observation,version=version,prior=previous.get('case'),report=value)
    job=save(home,'queue',item)
    put(home,'observed.json',dict(case=job,version=version),replace=True)
    return job,item,True


def scan(home,*,expected=None):
    with state.lock(permit.private(home)):
        key,base=current(home)
        seen,n,parent=observe(base)
        delta=story_inbox.changes(base['archive'],seen['archive'])
        hints={h:updates.publisher_hint(h) for h in delta if seen['archive']['rows'].get(h,{}).get('reader')}
        job,item,new=record(home,key,base,seen,hints)
        check(expected is None or expected==job,'Source or edition changed. Inspect the new observation.')
        return dict(case=job,edition=key,scan=n,parent=str(parent),new=new,
                    queued=bool(new and delta),**item['report'])


def context(home,job):
    item=load(home,'queue',job)
    base=load(home,'editions',item['base'])
    seen=load(home,'observations',item['observation'])
    data=retained(base['data'],seen['denied'],geo=not item['report']['geo_held'])
    check(item['report']['visible']==digest(data),'Unbound resident history')
    return base,seen,data
