"""One on-demand signed study for eligible changes in an observed Katzrin batch."""
from datetime import datetime
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

from inputs import CODE,WORK,check,digest,read,sha
import collection_bridge
import content_jobs as jobs
from municipal_research import permit,qualification
from municipal_research.stories import sources
import resident_followup as follow
import resident_intake as intake
import resident_state as state
import story_approval
import story_inbox
import story_review
import story_worker_copy


def folder(home,case):
    check(re.fullmatch('[0-9a-f]{64}',case),'Invalid observation')
    return home/'jobs'/str(int(case[:28],16))


def bank():
    return jobs.settings(jobs.folder('live'))


def account_choice():
    """Only the local operator can record a preference. HTTP has no account selector."""
    profile=sha(permit.private(permit.OWNER/'profile.json'))
    setup=bank()
    standing=story_approval.policy(setup['registration'])
    check(standing and profile!=setup['registration'],'No alternative registered account required')
    story_approval.operator_policy(None,dict(research_account=profile,standing=standing),profile)
    return dict(profile=profile,standing=standing,city=CODE,workflow='resident',publication=False)


def selected_profile():
    config=story_approval.HOME/'resident-choice.json'
    standing=bank()['registration']
    if not config.exists() or sha(permit.private(permit.OWNER/'profile.json'))==standing:
        return standing
    choice=read(permit.private(config))
    check(choice==account_choice(),'Registered resident account or owner policy changed')
    return choice['profile']


def eligible(base,observed,report,setup):
    """Neither archive inclusion nor a prior website citation grants model access."""
    root=permit.private(Path(setup['bank']))
    archive=observed['archive']
    snap=read(permit.private(root/'snapshot.json'))
    grants=read(permit.private(root/'permissions.json'))
    cache=qualification.load_catalogue(root,snap)
    new=[]
    for h,change in report['documents'].items():
        row=archive['rows'].get(h)
        grant=grants.get(h)
        if h in observed['denied']:
            reason=observed['denied'][h]
            before=base['archive']['rows'].get(h)
            if (reason=='Source file or owner grant has changed' and change['permitted']
                    and change['kind']=='reclassified' and grant and before
                    and base['bindings'].get(h,{}).get('owner')==before['owner']==grant['owner']
                    and base['bindings'][h]['file']==before['file']
                    and collection_bridge.can_refresh(change['kind'],before,row,grant)):
                new.append(h)
        elif not change['permitted'] or not row or not row['reader']:
            reason='Source withdrawn or outside Reader research permissions'
        elif not grant or any(grant.get(k)!=row[k] for k in ('owner','file')):
            reason='A current source grant is required'
            if collection_bridge.can_refresh(change['kind'],base['archive']['rows'].get(h),row,grant):
                new.append(h)
        elif grant.get('withdrawn') or grant.get('pages') or grant['city']!=CODE or (
              not all(grant['uses'].get(k) is True for k in ('model','research','inspect')) or
              grant['uses'].get('publication') is not False or digest(grant)!=snap['objects'][h]['grant']):
            reason='Grant is restricted or no longer bound'
        elif not any(s.strip() for s in cache[h]['words'].values()):
            reason='Image-only source requires separate review'
        else:
            reason=''
        yield dict(sha=h,kind=change['kind'],hold=reason,pages=cache.get(h,{}).get('pages'),
                   required=change['required'])
    if new:
        report['fresh']=collection_bridge.receipts(Path(report['parent']),report['scan'],archive,new)


def selection(home,report):
    base,seen,data=intake.context(home,report['case'])
    setup=bank()
    rows=list(eligible(base,seen,report,setup)) if report['documents'] else []
    for row in rows:
        if r:=report.get('fresh',{}).get(row['sha']):
            row.update(hold='',pages=r['count'],collection=r)
        h=row['sha']
        if not row['hold']:
            before=base['archive']['rows'].get(h,{}).get('classification',{})
            after=seen['archive']['rows'][h]['classification']
            fields=sorted(k for k in before.keys() | after.keys() if before.get(k)!=after.get(k))
            prior=base['archive']['rows'].get(h)
            if prior and prior.get('reading')!=seen['archive']['rows'][h].get('reading'):
                fields.append('reading')
            report['documents'][h]=dict(report['documents'][h],fields=fields)
    # Include older dates, preserve unread material in the queue. Priority is
    # mechanical dependency only. Researchers decide what changes are meaningful.
    rows.sort(key=lambda r:(bool(r['hold']),not r['required'],r['sha']))
    for row in rows:
        if not row['hold'] and row['sha'] in report.get('paused',[]):
            row['hold']='Unfinished signed investigation. No repeat submission.'
    # Keep completed and pre-existing signed jobs replayable at their exact scope.
    # New local runs bound the number of sources waiting on one editorial turn.
    existing=folder(home,report['case'])/'intake.json'
    limit=20
    if base.get('mode')=='local':
        limit=len(read(permit.private(existing))['observations']) if existing.exists() else 2
        check(0<limit<=20,'Invalid resident batch size')
    eligible_rows=[r['sha'] for r in rows if not r['hold']]
    selected=eligible_rows[:limit]
    report['waiting']=len(eligible_rows)-len(selected)
    report.update(items=rows,selected=selected)
    return base,seen,data


def reviewed(home,case):
    job=folder(home,case)
    request=read(permit.private(job/'intake.json'))
    desk=read(permit.private(job/'case/desk.json'))
    receipt=story_worker_copy.audit_closed(job/'case')
    check(request['resident_case']==case==desk['resident_updates']['case']
          and request['edition']==desk['prior_edition'] and digest(request)==desk['intake']
          and receipt==read(permit.private(job/'review/replay.json'))
          and receipt['phase']=='resident updates' and receipt['originals_checked']
          and not receipt['publication'] and not receipt['decision_admission']
          and receipt['threads']==receipt['assignments'] and receipt['sources']==len(desk['documents']),
          'Inconsistent resident research or review')
    return desk,receipt


def reusable_sources(report,seen,keys):
    return {h for h in keys if h not in seen['denied'] and
            'reading' not in report['documents'].get(h,{}).get('fields',[])}


def reusable(home,base,allowed):
    """Signed prior readings can travel only with the same page, file and grant."""
    cache={}
    for entry in base.get('research',[]):
        if not set(entry['documents'])&allowed:
            continue
        try:
            _,verified=reviewed(home,entry['case'])
            check(digest(verified)==entry['review'],'Unbound historical research')
            # Answer citations are only a subset of the checked readings. A
            # quiet document can still have useful evidence on a later scan.
            earlier={}
            with story_review.database(folder(home,entry['case'])/'case') as db:
                db.execute('begin')
                for group in verified['deliveries']:
                    field='delivery'+str(group['number'])+'.passages'
                    if field not in verified['fields']:
                        continue
                    record=story_review.stored(db,verified['job'],field)
                    check(digest(record)==verified['fields'][field],'Unbound prior passages')
                    for k,r in record['checked'].items():
                        if r['pages'] and all(p['sha'] in allowed for p in r['pages']):
                            earlier[k]=r
            cache.update(earlier)
        except (ValueError,OSError,sqlite3.Error):
            # A withdrawn research grant cannot authenticate cached research.
            continue
    return cache


def project_history(site):
    """Only reviewed, public-facing navigation. No original text or personal choices."""
    result={}
    for event in site.get('events',{}).values():
        title=' · '.join(event[k] for k in ('display_date','date_role','heading','source_title')
                         if event.get(k))
        if title:
            result.setdefault(event['issue'],[]).append(title)
    return result


def assignment(report,data,site,cache,as_of):
    projects={}
    index={}
    def project(ident,name):
        if ident not in index:
            k='T'+str(len(projects)+1)
            projects[k]=dict(id=ident,name=name)
            index[ident]=k
        return index[ident]
    questions={}
    for p in data['projects']:
        topic=project(p['id'],p['label'])
        for q in p['questions']:
            latest=q['versions'][-1]
            questions['Q'+str(len(questions)+1)]=dict(id=q['id'],project=topic,title=q['title'],
                revision=latest['revision'],answer=latest['answer'],limit=latest['missing'])
    prior=project_history(site)
    for t in site['issues']:
        handle=project(t['id'],t['title'])
        if t['id'] in prior:
            projects[handle]['history']=prior[t['id']]
    aliases={q['id']:k for k,q in questions.items()}
    changes={}
    for h in report['selected']:
        row=report['documents'][h]
        changes[h]=dict(kind=row['kind'],changed_fields=row.get('fields',[]),
                        required=[aliases[k] for k in row['required'] if k in aliases],
                        related=[aliases[k] for k in row['leads'] if k in aliases])
    places={}
    for area in data.get('continuing',{}).get('places',[]):
        for f in [area,*area['points'],*(p['feature'] for p in area['projects'])]:
            places[f['id']]={k:f[k] for k in ('name','binding','kind')}
    return dict(case=report['case'],code=CODE,as_of=as_of,questions=questions,projects=projects,
        changes=changes,places=places,interests={p['id']:p['label'] for p in data['interests']},reuse=cache)


def recover_readings(home,case,allowed,cache):
    """Opt-in, offline evidence only. Never resume a submitted turn or import an answer."""
    path=home/'reading-recovery'/(case+'.json')
    if not path.exists():
        return
    link=read(permit.private(path))
    root=permit.private(WORK/link['source'])
    check(root.is_relative_to(WORK) and root.name=='case' and root.parent.parent.name=='jobs'
          and root!=folder(home,case)/'case','Invalid reading source')
    verified=story_review.interrupted(root)
    check(verified['ledger']==link['ledger'] and verified['originals_checked']
          and verified['state']=='submission_unknown','Unverified reading source')
    recovered={}
    with story_review.database(root) as db:
        db.execute('begin')
        for field,version in verified['fields'].items():
            if not re.fullmatch(r'delivery[1-9][0-9]*\.passages',field):
                continue
            value=story_review.stored(db,verified['job'],field)
            check(digest(value)==version,'Changed interrupted readings')
            for key,row in value['checked'].items():
                if row['pages'] and all(page['sha'] in allowed for page in row['pages']):
                    check(key not in cache or cache[key]==row,'Conflicting checked readings')
                    check(key not in recovered or recovered[key]==row,'Conflicting historical readings')
                    recovered[key]=row
    check(recovered,'No eligible checked readings in the selected record')
    cache.update(recovered)


def private_brief(home,case,brief,allowed=None):
    """Optional local priorities are bound to one observation before signing. No free text."""
    from municipal_research.stories.continuing import VIEWS
    path=home/'priorities'/(case+'.json')
    if allowed is not None:
        recover_readings(home,case,allowed,brief['reuse'])
    brief['evidence_version']='private-v1'
    if path.exists():
        views=read(permit.private(path))
        check(type(views) is list and views and all(v in VIEWS for v in views)
              and len(views)==len(set(views)),'Invalid resident view priorities')
        brief['priorities']=views


def request(home,case,*,profile=None,private_evidence=False):
    """Never prepare a second attempt for an observed batch, including after a crash."""
    report=intake.scan(home,expected=case)
    base,seen,data=selection(home,report)
    selected=report['selected']
    check(selected,'No eligible searchable changes')
    setup=bank()
    check(story_approval.policy(setup['registration']),'Standing private research policy is inactive')
    if profile:
        check(profile==sha(permit.private(permit.OWNER/'profile.json')) and profile!=setup['registration'],
              'Different registered research profile')
    job=folder(home,case)
    check(not job.exists(),'This observation already has a research record')
    # Balance deliveries to avoid isolating a lone last document and leaving
    # most of its evidence capacity unused. Preserve intake order.
    count=(len(selected)+4)//5
    groups=[selected[i*len(selected)//count:(i+1)*len(selected)//count] for i in range(count)]
    original=base['archive']
    now=seen['archive']
    _,site,_=story_inbox.baseline(Path(report['parent']))
    from knowledge_updates import reference_candidates
    root=permit.private(Path(setup['bank']))
    snapshot=read(permit.private(root/'snapshot.json'))
    catalogue=qualification.load_catalogue(root,snapshot)
    grants=read(permit.private(root/'permissions.json'))
    references=reference_candidates(site,groups,original,now,catalogue,grants,80000,
                                     archive=set(base['bindings'])) if len(selected)<20 else {}
    references={h:v for h,v in references.items() if h not in report.get('paused',[])}
    references,_=jobs.screen_originals(root,references,optional=True)
    cache=reusable(home,base,reusable_sources(report,seen,set(selected)|set(references)))
    today=datetime.now(ZoneInfo('Asia/Jerusalem')).strftime('%d.%m.%Y')
    brief=assignment(report,data,site,cache,today)
    if private_evidence:
        private_brief(home,case,brief,reusable_sources(report,seen,set(selected)))
    with collection_bridge.study_sources(home,setup,report,original,now,selected,references) as (path,chosen):
        return jobs.prepare_job(job,dict(setup,bank=str(path),mode='simulation' if
            base['mode']=='simulation' else 'live'),report,original,now,site,groups,report['edition'],
            references=references,knowledge=True,collection=chosen,resident=brief,operator_profile=profile)


def check_request(home,case,job):
    report=intake.scan(home,expected=case)
    req=read(permit.private(job/'intake.json'))
    desk=read(permit.private(job/'case/desk.json'))
    base,seen,data=selection(home,report)
    keys=req['observations']|req.get('references',{})
    check(req['edition']==report['edition'] and req['resident_case']==case
          and report['selected']==[h for g in req['deliveries'] for h in g]
          and all(seen['archive']['rows'].get(h)==row for h,row in keys.items())
          and desk['parent']==seen['archive']['parent']
          and jobs.same_release(req['parent'],Path(report['parent']),scan=req['scan'])==desk['parent'],
          'Changed resident scope or underlying Reader')
    jobs.prepared_originals(job,req)
    if req.get('collection'):
        check(collection_bridge.check_current(bank(),report,base['archive'],seen['archive'],report['selected'])
              ==req['collection'],'Collection enrollment changed')
    _,site,_=story_inbox.baseline(Path(report['parent']))
    cache=reusable(home,base,reusable_sources(report,seen,set(keys)))
    expected=assignment(report,data,site,cache,desk['resident_updates']['as_of'])
    if 'evidence_version' in desk['resident_updates']:
        private_brief(home,case,expected,reusable_sources(report,seen,set(report['selected'])))
    check(desk['resident_updates']==expected,
          'Changed question, geography, history or source scope')
    jobs.screen_originals(job/'case',keys)
    return req


def process(home,case):
    """Operator entry point. Continue offline audit when isolated processing already finished."""
    from municipal_research.stories import continuing
    automatic=False
    if not folder(home,case).exists():
        mode=intake.current(home)[1]['mode']
        check(mode in ('local','simulation'),'Unknown private research mode')
        if not getattr(continuing,'AUTOMATIC_EVIDENCE',False):
            if mode=='local':
                import story_evidence_atomic as builder
            else:
                import story_evidence_auto as builder
            builder.launch(home,case)
            return reviewed(home,case)
        if mode=='local':
            from municipal_research.stories import reusable
            check(getattr(reusable,'ATOM_STATES',None),'Missing structured evidence processor')
        automatic=True
    _execute(home,case,automatic=automatic)
    return reviewed(home,case)


def _execute(home,case,*,automatic):
    # Run the signed processor in its own tree. The trusted host has the
    # complete replay environment and always audits before returning a job.
    with state.lock(state.private_folder(permit.private(home)/'jobs')):
        job=folder(home,case)
        if not job.exists():
            profile=selected_profile()
            try:
                jobs.check_account(profile)
            except jobs.DispatchHeld as exc:
                # Only an identity mismatch permits a fresh preflight on the standing
                # registration. Usage, transport and signing failures stay closed.
                standing=bank()['registration']
                if (profile==standing or str(exc.__context__)!='Signed-in account mismatch'
                        or not story_approval.policy(standing)):
                    raise
                profile=standing
                jobs.check_account(profile)
            if profile==bank()['registration']:
                request(home,case,private_evidence=automatic)
            else:
                request(home,case,profile=profile,private_evidence=automatic)
                plan=read(permit.private(job/'operator/plan.json'))
                check_request(home,case,job)
                check(selected_profile()==profile==plan['scope']['story_profile'],'Registered profile changed')
                authorize(job,plan)
        status=jobs.progress(job)['state']
        if status=='verifying':
            jobs.worker(job,'audit')
        elif status!='review':
            check(status=='signed','Existing investigation is '+status+'. No automatic resubmission.')
            check_request(home,case,job)
            jobs.worker(job,'run')



def operator_prepare(home,case):
    """Local operator only. A web request cannot select an account or grant an exception."""
    profile=sha(permit.private(permit.OWNER/'profile.json'))
    with state.lock(state.private_folder(permit.private(home)/'jobs')):
        job=folder(home,case)
        if not job.exists():
            request(home,case,profile=profile)
        check_request(home,case,job)
        desk=read(permit.private(job/'case/desk.json'))
        plan=read(permit.private(job/'operator/plan.json'))
        check(desk.get('research_account')==profile==plan['scope']['story_profile']
              and plan['scope']['desk']==digest(desk),'Different operator profile')
        story_approval.eligible(plan,desk,profile)
        return plan


def operator_sign(home,case,expected):
    """Bind an explicit local approval to one previously inspected job and unchanged permit."""
    plan=operator_prepare(home,case)
    check(plan['job']==expected,'Different authorization request')
    authorize(folder(home,case),plan)


def authorize(job,plan):
    expected=plan['job']
    desk=read(permit.private(job/'case/desk.json'))
    story_approval.eligible(plan,desk,plan['scope']['story_profile'])
    cfg=read(permit.private(story_approval.POLICY))
    record=dict(job=expected,registration=plan['scope']['story_profile'],standing=sha(story_approval.POLICY),
                public_key=cfg['public_key'],workspace=str(job/'case'),permit=plan['permit'])
    intake.put(story_approval.HOME,'once-'+expected+'.json',record)
    story_approval.issue(job)
    check(jobs.progress(job)['state']=='signed','Failed to verify the one-time signature')
