"""Local research inbox. A scan, a research grant and an editorial decision have distinct scopes."""
from pathlib import Path
from contextlib import contextmanager,nullcontext
import fcntl
import json
import os
import subprocess
import sys
import time

from inputs import WORK,REFRESH,DOCS,check,sha,read,digest,ro,encode
import story_inbox as inbox
import story_preview as preview
import story_review
import story_worker_copy
import story_approval
import collection_bridge
from municipal_research import permit,qualification
from municipal_research.preflight import transport
from municipal_research.stories import sources,runtime,series,visibility


def folder(mode):
    check(mode in ('live','simulation'),'Unknown content workspace')
    return permit.private(WORK/'content'/mode)


def settings(home):
    setup=read(permit.private(home/'setup.json'))
    check(home.name==setup['mode'] and setup['simulation']==(home.name=='simulation'),
          'Unexpected content workspace')
    return setup


def automatic(home):
    """Only the installed private research policy can authorize a combined action."""
    try:
        return bool(story_approval.policy(settings(home)['registration']))
    except (OSError,ValueError,KeyError):
        return False


def latest():
    with ro(WORK/'updates.sqlite3') as db:
        row=db.execute('select id,status,result from scans order by id desc limit 1').fetchone()
    check(row and row[1]=='complete' and row[2],'Finish the current source scan')
    data=json.loads(row[2])
    path=Path(data['candidate']['path'])
    check(path.parent==WORK/'candidates' and path.resolve()==path and
          sha(path/'release.json')==data['candidate']['manifest'],'Unverified scan candidate')
    return row[0],path


def same_release(origin, parent, *, scan=None):
    """Resolve a closed review against a verified copy. Never move a signed request."""
    origin=Path(origin)
    for path in (origin,parent):
        check(path.parent==WORK/'candidates' and path.resolve(strict=True)==path and
              not (path/'release.json').is_symlink(),'Unexpected private Reader path')
    identity=sha(parent/'release.json')
    check(sha(origin/'release.json')==identity,'Different Reader release')
    with ro(WORK/'updates.sqlite3') as db:
        for path,number in ((origin,scan),(parent,None)):
            check(db.execute("""select 1 from scans where status='complete'
                and json_extract(result,'$.candidate.path')=?
                and json_extract(result,'$.candidate.manifest')=?
                and (? is null or id=?)""",(str(path),identity,number,number)).fetchone(),
                'Reader copy is not bound to its completed scan')
    if origin!=parent:
        import reader
        from compare import inspect
        inspect(parent)
        check(reader.access_guard(read(parent/'release.json'))() and
              sha(parent/'release.json')==identity,'Changed private Reader access')
    return identity


def jobs(home):
    return sorted(k for k in (home/'jobs').glob('*') if k.name.isdigit() and k.is_dir())


def unconfirmed(db,key):
    """Count an acknowledged submission separately from completed responses and known usage."""
    row=db.execute("select seq from turns where job=? and state='submitted' order by seq limit 1",
                   (key,)).fetchone()
    if not row:
        return {}
    events={name:json.loads(raw) for name,raw in db.execute(
        "select stage,detail from history where job=? and json_extract(detail,'$.seq')=? order by rowid",
        (key,row[0]))}
    notices=events.get('transport_failure',{}).get('client_notices',[])
    statuses=[v['status'] for v in notices if type(v.get('status')) is int and 100<=v['status']<=599]
    # Neither a prospective reservation nor an intermediate reading is a final charge.
    detail={}
    for name,value in (('reserved_tokens',events.get('intent',{}).get('reserve')),
                       ('provisional_tokens',events.get('usage',{}).get('id',{}).get('totalTokens'))):
        if type(value) is int and value>=0:
            detail[name]=value
    return dict(**detail,acknowledged='turn' in events,dispatched='dispatch' in events,
                http_status=statuses[-1] if statuses else None,final_usage_known=False,
                sequence=row[0],retry=False)


def progress(job):
    result=_progress(job)
    if (job/'intake.json').is_file():
        withheld=read(permit.private(job/'intake.json')).get('withheld_references',{})
        if withheld:
            detail=', '.join(h[:12]+' pp. '+', '.join(map(str,pages)) for h,pages in withheld.items())
            result['reason']=((result.get('reason') or '')+' Earlier sources held for possible hidden text. '+detail).strip()
    return result


def _progress(job):
    if (job/'review/replay.json').is_file():
        r=read(permit.private(job/'review/replay.json'))
        return dict(state='review',turns=r['assignments'],tokens=r['tokens'],deliveries=r['deliveries'],
                    unassigned=r['unassigned'],model=r['model'],effort=r['effort'])
    result=dict(state='preparing',turns=0,tokens=0)
    if (job/'operator/plan.json').is_file():
        plan=read(permit.private(job/'operator/plan.json'))
        key=plan['job']
        with story_review.database(job/'case') as db:
            status,reason=db.execute('select state,reason from jobs where id=?',(key,)).fetchone()
            turns,tokens=db.execute("""select count(*),coalesce(sum(json_extract(usage,'$.totalTokens')),0)
                                        from turns where job=? and state='returned'""",(key,)).fetchone()
            deliveries,audits=db.execute("""select
                count(*) filter(where field glob 'delivery[0-9]' or field glob 'delivery[0-9][0-9]'),
                count(*) filter(where field like '%.audit') from findings where job=?""",(key,)).fetchone()
            if status in ('running','submission_unknown'):
                pending=unconfirmed(db,key)
                if pending:
                    result['unconfirmed']=pending
            if status=='submission_unknown' and pending:
                http=pending['http_status']
                if pending['dispatched']:
                    reason=(('HTTP '+str(http)+'. ') if http else '')+(
                        'One submission has no final response or usage receipt. Totals cover completed responses only. No retry.')
        if status=='queued':
            owner=story_approval.records(key)
            status='signed' if (owner/(key+'.sig')).is_file() else 'signature'
            if (owner/(key+'.revoked')).exists() or time.time()>=read(owner/(key+'.json'))['expires']:
                status='closed'
            elif owner==story_approval.HOME:
                if status!='signed' or not story_approval.POLICY.exists():
                    status,reason='blocked','Standing approval unavailable. No dispatch.'
        if status=='review':
            status='verifying'
        result.update(state=status,job=key,turns=turns,tokens=tokens,reason=reason,
                      completed=deliveries,audits=audits,
                      model=plan['model'],effort=plan['effort'])
    if (job/'failure.json').exists() and result['state']!='submission_unknown':
        result.update(state='failed',reason=read(job/'failure.json')['reason'])
    return result


def prior(home):
    setup=settings(home)
    previous=read(permit.private(home/'baseline.json'))
    check(previous['version']==setup['baseline']==digest([previous['parent'],previous['rows']]),
          'Changed baseline observation')
    for job in jobs(home):
        if not (job/'intake.json').is_file():
            continue
        row=read(permit.private(job/'intake.json'))
        if not (job/'review/replay.json').exists():
            continue
        stamp=read(permit.private(job/'review/replay.json'))
        desk=read(permit.private(job/'case/desk.json'))
        check(digest(row)==desk['intake'] and sha(job/'case/research.sqlite3')==stamp['ledger'] and
              sha(job/'case/desk.json')==read(job/'operator/plan.json')['scope']['desk'],'Changed consumed intake')
        # Only advance the exact records covered by that run. Unassigned items remain in the review queue.
        previous['rows'].update(row['observations'])
    previous['version']=digest([previous['parent'],previous['rows']])
    return previous


def scan(home):
    config=settings(home)
    n,parent=latest()
    old=prior(home)
    current,changes=inbox.inspect_changes(parent,old,updates=WORK/'updates.sqlite3',scan=n)
    if config['simulation']:
        check(config['parent']==current['parent'],'The simulation needs its exact retained edition')
    bank=permit.private(Path(config['bank']))
    snap=read(permit.private(bank/'snapshot.json'))
    permissions=read(permit.private(bank/'permissions.json'))
    simulated={h for g in config['deliveries']for h in g}
    catalogue=qualification.load_catalogue(bank,snap) if changes['changed'] else {}
    admissions=read(parent/'release.json').get('preview_admissions',{}) if changes['changed'] else {}
    candidates=[]
    selected=[]
    for h,change in changes['changed'].items():
        if config['simulation'] and h not in simulated:
            continue
        row=current['rows'][h]
        grant=permissions.get(h,{})
        record=catalogue.get(h,{})
        reason=''
        if not row['reader']:
            reason='Needs separate Reader evidence permission'
            grant_record=admissions.get('doc-'+h[:20],{}).get('permissions',{})
            if grant_record.get('semantic_processing') is False:
                reason='Catalogue and PDF only. Semantic processing is not permitted.'
        elif not grant:
            reason='Needs research enrollment'
        elif any(row[k]!=grant[k] for k in ('owner','file')):
            reason='Needs a refreshed source grant'
        elif not any(v.strip() for v in record.get('words',{}).values()):
            reason='Scanned original requires separate review'
        if reason and not config['simulation'] and collection_bridge.can_refresh(
                change['kind'],old['rows'].get(h),row,grant):
            candidates.append(h)
        label=record.get('listing') or {}
        title=' · '.join(v for v in (label.get('title'),label.get('label')) if v)
        selected.append(dict(sha=h,kind=change['kind'],title=title or h[:12],
                             pages=record.get('pages'),hold=reason,observation=change['after']))
    if candidates and automatic(home):
        fresh=collection_bridge.receipts(parent,n,current,candidates)
        for item in selected:
            if record:=fresh.get(item['sha']):
                item.update(collection=record,title=record['title'],pages=record['count'],hold='')
    check((n,parent)==latest(),'The scan changed during comparison')
    return old,current,dict(scan=n,parent=str(parent),version=current['version'],items=selected,
                            withdrawn=changes['withdrawn'],observed=len(current['rows']))


def batch(home,report,selection):
    setup=settings(home)
    items={r['sha']for r in report['items']if not r['hold']}
    check(isinstance(selection,list) and len(set(selection))==len(selection) and set(selection)<=items,
          'Unknown, repeated, held or previously processed selection')
    if not selection:
        return []
    check(len(selection)<=20,'Select up to twenty searchable documents')
    if setup['simulation']:
        planned=setup['deliveries']
        check(set(selection)=={h for g in planned for h in g},'Use the complete declared simulation')
        return planned
    return [selection[i:i+5] for i in range(0,len(selection),5)]


def budget(groups, *, references=(), knowledge=False,focus=(),resident=None):
    documents={h:1 for g in groups for h in g} | dict.fromkeys(references,1)
    desk=dict(deliveries=groups,documents=documents,references=list(references),knowledge=int(knowledge))
    if focus:
        desk['focus']=sorted(focus)
    if resident:
        desk['resident_updates']=resident
    return series.capacity(desk,dict(runtime.LIMITS,images=16))


class DispatchHeld(ValueError):
    """The signed worker has not started and its grant is untouched."""


def check_account(profile):
    try:
        status=transport.allowance(profile)
    except (ValueError,OSError,subprocess.SubprocessError):
        raise DispatchHeld('Could not check signed-in Codex usage. No research request was sent.') from None
    if status['ordinaryUsageAllowed'] is False or status['reportedLimit'] or status['spendControlReached']:
        raise DispatchHeld('Codex reports a usage limit. No research request was sent. The signed job can start once the limit clears if still valid.')
    return status


@contextmanager
def signed_connection():
    """The isolated client reserves a single loopback port for a whole study."""
    lock=os.open(permit.private(WORK/'content'),os.O_RDONLY|os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise DispatchHeld('Signed-in research is busy. No request sent. Continue after the active study closes.') from None
        yield
    finally:
        os.close(lock)


def worker(job,mode):
    check(mode in ('prepare','run','audit'),'Unknown private action')
    tree=job/'operator/worker'
    code=tree/'development/municipal_intelligence_refresh'
    files=read(permit.private(job/'operator/files.json'))
    check(all(sha(permit.private(tree/name))==key for name,key in files.items()),'Worker changed')
    if mode=='run':
        plan=read(permit.private(job/'operator/plan.json'))
        state=progress(job)
        check(state['state']=='signed' and state['job']==plan['job'],'Need an unused signed job')
        check_account(plan['scope']['story_profile'])
    env={k:v for k,v in os.environ.items() if k in ('HOME','TMPDIR','PATH','LANG','LC_ALL','USER')}
    env['PYTHONPATH']=os.pathsep.join([str(code),str(REFRESH/'decision_pipeline'),str(tree),
                                       str(DOCS),os.environ.get('PYTHONPATH','')])
    with (nullcontext() if mode=='audit' else signed_connection()), (job/'run.log').open('ab') as log:
        result=subprocess.run([sys.executable,'-Bu',str(code/'story_batch.py'),mode,str(job)],cwd=tree,
                              env=env,stdout=log,stderr=log,timeout=11500 if mode=='run' else 280)
    if result.returncode:
        raise ValueError('The signed worker stopped. Inspect the private log in '+str(job))


def prepare(home,selection,version,edition, *, references=(), knowledge=False, expired=None):
    import content_editions
    setup=settings(home)
    old,now,report=scan(home)
    check(version==report['version'],'Incoming records changed')
    groups=batch(home,report,selection)
    if not groups:
        return
    check(all(progress(j)['state'] in ('review','closed','failed','submission_unknown')
              for j in jobs(home)),'Complete the active research job first')
    for job in jobs(home):
        if (job/'intake.json').exists() and (job/'case/research.sqlite3').exists():
            entry=read(job/'intake.json')
            same=any(entry['observations'].get(h)==now['rows'][h] for h in selection)
            with story_review.database(job/'case') as db:
                check(not same or not db.execute('select 1 from turns').fetchone(),
                      'An earlier dispatch already covers this observation. Inspect the prior job.')
    view=content_editions.current(home)
    check(edition==view['edition'],'The selected Reader changed')
    context=content_editions.context(home,view,Path(report['parent']))
    job=home/'jobs'/str(time.time_ns())
    if any(v.get('collection') and v['sha'] in selection for v in report['items']):
        check(knowledge,'Newly reviewed originals require independent research')
        if references is None:
            bank=permit.private(Path(setup['bank']))
            snap=read(permit.private(bank/'snapshot.json'))
            records=qualification.load_catalogue(bank,snap)
            for row in report['items']:
                if row['sha'] in selection and row.get('collection'):
                    records[row['sha']]=dict(listing=dict(title=row['title']),words={})
            from knowledge_updates import reference_candidates
            _,base,manifest=inbox.baseline(Path(report['parent']))
            archive=set(preview.eligible_originals(base,manifest))&set(snap['objects'])
            references=reference_candidates(context,groups,old,now,records,
                read(permit.private(bank/'permissions.json')),runtime.LIMITS['characters'],archive=archive)
        with collection_bridge.study_sources(home,setup,report,old,now,selection,references) as (local,entries):
            return prepare_job(job,dict(setup,bank=str(local)),report,old,now,context,groups,edition,
                               references=references,knowledge=True,expired=expired,complete=True,collection=entries)
    return prepare_job(job,setup,report,old,now,context,groups,edition,
                       references=references,knowledge=knowledge,expired=expired,complete=knowledge)


def expired_request(previous,intake,desk,files,registration):
    """Identify one untouched, expired signature request. The old plan stays byte-for-byte intact."""
    case=previous/'case'
    plan=read(permit.private(previous/'operator/plan.json'))
    with story_review.database(case) as db:
        key,scope,status=story_review.job_info(db)
        check(status=='queued' and key==plan['job'] and scope==plan['scope'] and
              not db.execute('select 1 from turns').fetchone() and
              not db.execute("select 1 from history where stage='started'").fetchone(),
              'Only a never-started request may be replaced')
    owner=story_approval.records(key)
    request=read(permit.private(owner/(key+'.json')))
    check(digest(request)==plan['permit'] and request['binding']==permit.binding(case,key,scope)
          and time.time()>=request['expires'] and not (owner/(key+'.sig')).exists()
          and not (owner/(key+'.revoked')).exists(),'Expected an expired, unsigned request')
    check(read(permit.private(previous/'intake.json'))==intake and
          digest(desk)==scope['desk']==sha(permit.private(case/'desk.json')) and
          files==read(permit.private(previous/'operator/files.json')) and
          registration==scope['story_profile'] and scope['limits']==intake['budget'],
          'The source selection, worker, model or limits changed')
    return key


def text_holds():
    """A local restriction follows the original bytes even across private snapshots."""
    directory=WORK/'content'/'text-holds'
    if not directory.exists() and not directory.is_symlink():
        return {}
    result={}
    for entry in permit.private(directory).glob('*.json'):
        item=read(permit.private(entry))
        check(item['original']==entry.stem and item['pages'],'Invalid local text hold')
        result[item['original']]=item['pages']
    return result


def screen_originals(bank,proposed,*,optional=False):
    """An optional lead can be left out. An explicitly selected file cannot."""
    selected,withheld={},{}
    known=text_holds()
    for h,delivery in proposed.items():
        pages=known.get(h) or visibility.holds(permit.private(bank/(h+'.pdf')),h)
        if pages:
            if h not in known and bank.is_relative_to(WORK):
                directory=WORK/'content'/'text-holds'
                directory.mkdir(mode=0o700,exist_ok=True)
                record=permit.private(directory)/(h+'.json')
                try:
                    sources.save(record,dict(original=h,pages=pages))
                except FileExistsError:
                    check(h in text_holds(),'Unavailable text hold')
            check(optional,f'Possible masked text in {h[:12]} on pages {pages}. '
                  'Hold this original for visual review. No research request sent.')
            withheld[h]=pages
        else:
            selected[h]=delivery
    return selected,withheld


def prepare_job(job,setup,report,old,now,context,groups,edition, *, references=(), knowledge=False,
                expired=None,complete=False,collection=None,focus=(),resident=None,operator_profile=None):
    """Also used by isolated simulations. Each intake has its own pinned worker and signed scope."""
    check(not complete or knowledge,'Subject research requires independent knowledge review')
    check(not operator_profile or resident,'Account selection is bound to the resident workflow')
    check(not resident or knowledge and not complete and not focus and not expired,
          'Expected a separate resident investigation')
    selection=[h for group in groups for h in group]
    withheld={}
    suggested = {}
    bank=permit.private(Path(setup['bank']))
    screen_originals(bank,dict.fromkeys(selection))
    catalogue=None
    if references is None:
        check(knowledge,'Automatic references require independent finding review')
        from knowledge_updates import reference_candidates
        if len(selection)<20:
            snap=read(permit.private(bank/'snapshot.json'))
            catalogue=qualification.load_catalogue(bank,snap)
            archive=()
            if complete:
                _,source_site,manifest=inbox.baseline(Path(report['parent']))
                archive=set(preview.eligible_originals(source_site,manifest)) & set(snap['objects'])
            references=reference_candidates(context,groups,old,now,catalogue,
                read(permit.private(bank/'permissions.json')),runtime.LIMITS['characters'],archive=archive)
        else:
            references={}
    if isinstance(references,dict):
        suggested,withheld=screen_originals(bank,references,optional=True)
        references=sorted(suggested)
    else:
        references=list(references)
        screen_originals(bank,dict.fromkeys(references))
    check(not focus or complete,'Specialist questions require full subject research')
    limits=budget(groups,references=references,knowledge=knowledge,focus=focus,resident=resident)
    check(all(now['rows'][h]['reader'] for h in selection),'Missing Reader grant for arrival')
    if expired is not None:
        check(expired.parent==job.parent and expired.name.isdigit() and progress(expired)['state']=='closed' and
              sorted(p for p in job.parent.iterdir() if p.is_dir() and p.name.isdigit())[-1:]==[expired],
              'Only the latest unsubmitted request may be replaced')
    job.mkdir(mode=0o700,parents=True)
    try:
        intake=dict(parent=report['parent'],edition=edition,deliveries=groups,
                    scan=report['scan'],observations={h:now['rows'][h]for h in selection},
                    mode=setup['mode'],budget=limits)
        if withheld:
            intake['withheld_references']=withheld
        desk=inbox.prepare(Path(setup['bank']),job/'case',Path(report['parent']),old,now,selection)
        if collection:
            check(set(collection)<=set(selection) and (complete or resident) and not setup['simulation'],
                  'Unexpected Collection source binding')
            intake['collection']=collection
            for h,binding in collection.items():
                desk['documents'][h]['classification']=dict(now['rows'][h]['classification'],
                    reviewed_source_pages=binding['pages'])
        if knowledge:
            from knowledge_updates import include_references
            include_references(job/'case',desk,Path(setup['bank']),Path(report['parent']),old,now,references)
            intake.update(knowledge=1,references={h:now['rows'][h] for h in references})
            if suggested:
                desk['reference_delivery']=suggested
        directory=resident['projects'] if resident else inbox.catalogue(context)
        if resident:
            intake['resident_case']=resident['case']
            desk['resident_updates']=resident
        if complete:
            import subject_sources
            if catalogue is None:
                root=job/'case'
                catalogue=qualification.load_catalogue(root,read(permit.private(root/'snapshot.json')))
            locators=subject_sources.local_directory(Path(report['parent']),context)
            navigation=subject_sources.suggestions(locators,groups,catalogue)
            desk.update(subject_research=1,background=inbox.subject_context(context,directory),
                        navigation=navigation)
            intake.update(subject_research=1,navigation=digest(navigation))
            if focus:
                desk['focus']=intake['focus']=sorted(focus)
        desk.update(subjects=directory,deliveries=groups,intake=digest(intake),
                    prior_edition=edition,budget=intake['budget'])
        standing=story_approval.policy(setup['registration'])
        if standing:
            desk['standing']=standing
        if operator_profile:
            desk['research_account']=operator_profile
            story_approval.operator_policy(job,desk,operator_profile)
        op=job/'operator'
        files=story_worker_copy.prepare(op/'worker')
        if knowledge:
            story_worker_copy.retain_release(files)
        if expired is not None:
            intake['replaces_unsigned']=expired_request(expired,intake,desk,files,setup['registration'])
            desk['intake']=digest(intake)
        sources.save(job/'intake.json',intake)
        sources.save(op/'files.json',files)
        sources.save(op/'registration.json',dict(id=operator_profile or setup['registration']))
        sources.save(op/'input.json',desk)
        worker(job,'prepare')
        if standing and not operator_profile:
            story_approval.issue(job)
    except Exception as e:
        sources.save(job/'failure.json',dict(reason=str(e)))
        raise
    return job


def prepared_originals(job,intake):
    """Show the operator the exact source set bound to this plan before dispatch."""
    case=job/'case'
    plan=read(permit.private(job/'operator/plan.json'))
    desk=read(permit.private(case/'desk.json'))
    snap=read(permit.private(case/'snapshot.json'))
    scope=plan['scope']
    changed=[h for group in intake['deliveries'] for h in group]
    previous=sorted(intake.get('references',{}))
    keys=changed+previous
    check(plan['job']==digest([4100,scope]) and digest(intake)==desk['intake'] and
          scope['desk']==digest(desk) and scope['snapshot']==digest(snap) and
          intake['deliveries']==desk['deliveries']==scope['deliveries'] and
          set(changed)==set(intake['observations']) and previous==sorted(desk.get('references',[])) and
          len(keys)==len(set(keys)) and set(keys)==set(snap['objects'])==set(desk['documents']),
          'Different prepared source selection')
    catalogue=qualification.load_catalogue(case,snap)
    return [dict(sha=h,earlier=h in previous,title=(catalogue[h].get('listing') or {}).get('title') or h[:12])
            for h in keys]


def start(home,key):
    import content_editions
    job=jobs(home)[-1]
    state=progress(job)
    intake=read(permit.private(job/'intake.json'))
    check(state['state']=='signed' and key==state['job'],'Missing signature or stale request')
    originals=prepared_originals(job,intake)
    # Applies to previously signed, still unused jobs with older worker code too.
    screen_originals(job/'case',{r['sha']:None for r in originals})
    check(content_editions.current(home)['edition']==intake['edition'],'Earlier proposals changed')
    old,now,report=scan(home)
    selected=intake['observations']|intake.get('references',{})
    check(all(now['rows'].get(h)==v for h,v in selected.items()) and
          read(job/'operator/input.json')['parent']==now['parent'],'Source material changed')
    if intake.get('collection'):
        check(collection_bridge.check_current(settings(home),report,old,now,intake['observations'])
              ==intake['collection'],'Collection approval is no longer current')
    if 'navigation' in intake:
        import subject_sources
        desk=read(permit.private(job/'case/desk.json'))
        check(digest(desk['navigation'])==intake['navigation'],'Changed source directory')
        site=content_editions.context(home,content_editions.current(home),Path(report['parent']))
        subject_sources.resolve(Path(report['parent']),site,
            {k:v for locators in desk['navigation'] for k,v in locators.items()})
    try:
        worker(job,'run')
    except DispatchHeld as e:
        # No turn was sent. Leave the existing grant usable until its original expiry.
        raise ValueError(str(e)) from None
    except Exception as e:
        sources.save(job/'failure.json',dict(reason=str(e)))
        raise
    return job


def process(home,request):
    """Use the exact request just prepared, or an existing signed job. Never resume by guessing."""
    if 'prepare' not in request:
        return start(home,request['job'])
    check(request['prepare'] is True and 'job' not in request and request.get('selected')
          and automatic(home),'Select originals under the active private research approval')
    job=prepare(home,request['selected'],request['version'],request['view'],
                knowledge=True,references=None)
    check(job and job.parent==home/'jobs','No new documents prepared')
    status=progress(job)
    check(status['state']=='signed','Review the prepared research scope first')
    return start(home,status['job'])
