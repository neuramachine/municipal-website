"""Owner actions for Katzrin resident research. Process arguments select fixed workspaces."""
import json
import os
from pathlib import Path
import sys

import content_control as control
import content_jobs as jobs
from inputs import check,digest,encode,read,sha
from municipal_research import permit,worker
import resident_dispatch as dispatch
import resident_intake as intake
import resident_preview as preview
import resident_revision as revision
import resident_state as state


def summary(home,case,owner):
    job=dispatch.folder(home,case)
    if not job.exists():
        return dict(state='ready',tokens=0,turns=0,**worker.RESIDENT_MODEL)
    status=jobs.progress(job)
    view={k:v for k,v in status.items() if k in
        ('state','turns','tokens','completed','model','effort','audits')}
    if owner:
        view['reason']=status.get('reason','')
        if status.get('unconfirmed'):
            view['unconfirmed']=status['unconfirmed']
            with dispatch.story_review.database(job/'case') as db:
                row=db.execute("select json_extract(packet,'$.packet.role') from turns where job=? and seq=?",
                    (status['job'],status['unconfirmed']['sequence'])).fetchone()
                view['stage']=row[0] if row else ''
                view['saved_reviews']=db.execute("select count(*) from findings where job=? and field like '%.checked'",
                    (status['job'],)).fetchone()[0]
    if (job/'intake.json').exists():
        req=read(permit.private(job/'intake.json'))
        check(case==req['resident_case'],'Wrong investigation')
        view.update(groups=len(req['deliveries']),budget=req['budget']['tokens'],
                    files=len(req['observations'])+len(req.get('references',{})))
    return view


def evidence_holds(item):
    """Show each recorded limitation, without exposing rejected drafts or raw readings."""
    if isinstance(item,list):
        for part in item:
            yield from evidence_holds(part)
    elif isinstance(item,dict) and ('gap' in item or 'gaps' in item):
        records=list(evidence_holds(item.get('gap',item.get('gaps'))))
        yield from records or [dict(reason='Unresolved evidence')]
    else:
        row=item if isinstance(item,dict) else dict(hold=str(item))
        yield dict(reason=row.get('hold') or row.get('reason') or 'Unresolved evidence',
                   details=row.get('reason',''),doc=row.get('doc',''))


def gap_pages(job,review,issue):
    """Link only image handles that resolve in this group's authenticated reading."""
    gap=issue.get('gap') if isinstance(issue,dict) else None
    data=gap.get('data') if isinstance(gap,dict) else None
    if not isinstance(data,dict) or not data.get('pages'):
        return []
    field=issue.get('group','')+'.checked'
    if field not in review.get('fields',{}):
        return []
    with dispatch.story_review.database(job/'case') as db:
        record=dispatch.story_review.stored(db,review['job'],field)
    check(digest(record)==review['fields'][field],'Changed reading references')
    return [dict(sha=p['sha'],page=p['physical'],title=intake.updates.publisher_hint(p['sha'])[:120])
            for key in dict.fromkeys(data['pages']) if (p:=record['refs'].get(key))]


def comparison(home,proposal,owner,*,parent=None):
    info={k:{name:proposal[k][name] for name in ('questions','rows','links','referrals','view')}
          for k in ('before','after')}
    info.update(changed=len(proposal['changed']),pending=len(proposal['pending']),held=len(proposal['held']),
                screened='screen' in proposal)
    if not owner:
        return info
    job=dispatch.folder(home,proposal['case'])
    review=read(permit.private(job/'review/replay.json'))
    check(digest(review)==proposal['review'],'Changed study review')
    def edition(k):
        path=home/'views'/proposal[k]['view']
        return state.verify_packet(path,path.name)['body']
    prior=edition('before')
    next_data=edition('after')['data']
    before=intake.follow.all_questions(prior['data'])
    after=intake.follow.all_questions(next_data)
    projects={q['id']:p for p in next_data['projects'] for q in p['questions']}
    history={}
    if parent:
        release,site,_=dispatch.story_inbox.baseline(parent)
        check(release==prior['review']['reader'],'Different project history')
        history=dispatch.project_history(site)
    cards=[]
    for ident in proposal['changed']:
        if ident not in after:
            continue
        q=after[ident]
        v=q['versions'][-1]
        project=projects[ident]
        cards.append(dict(id=ident,title=q['title'],answer=v['answer'],unknown=v['missing'],change=v['delta'],
              project=project['id'],subject=project['label'],history=history.get(project['id'],[]),
              was=before[ident]['versions'][-1]['answer'] if ident in before else None,
              notice=v['notice'],views=v['knowledge']['views'],pages=[
                  dict(sha=p['sha'],page=p['page'],title=p['title'],excerpt=p['note']) for p in v['proof']]))
    decisions={}
    holds=[dict(reason=h['reason']) for h in proposal['held']]
    withheld={k:h['reason'] for h in proposal['held'] for k in h.get('sources',[])}
    for group in review['deliveries']:
        for h in group['documents']:
            record=group['decisions'].get('d'+h[:7],{}).get('row',{})
            decisions[h]=dict(status='pending' if h in group['unassigned'] else record.get('status','pending'),
                              reason=record.get('reason',''),pages=[x['physical'] for x in group['selection'] if x['sha']==h])
            if h in withheld:
                decisions[h].update(status='Held after review',reason=withheld[h])
        for issue in group['holds']:
            pages=gap_pages(job,review,issue)
            holds.extend(dict(group=group['number'],pages=pages,**row) for row in evidence_holds(issue))
    for field,expected in review.get('fields',{}).items():
        if field.endswith(('.evidence_holds','.link_holds')):
            with dispatch.story_review.database(job/'case') as db:
                items=dispatch.story_review.stored(db,review['job'],field)
            check(digest(items)==expected,'Changed private review exceptions')
            for issue in items:
                n=len(issue.get('keys',issue.get('compared',[])))
                holds.append(dict(reason='Offline search · '+issue['hold'],
                    details=(str(n)+' proposals. ' if n else '')+issue.get('reason','')))
    return dict(info,cards=cards,decisions=decisions,holds=holds)


def status(home,mode,owner):
    if not (home/'current.json').exists():
        return dict(mode=mode,owner=False,available=False)
    key,base=intake.current(home)
    case=read(permit.private(home/'observed.json'))['case']
    progress=summary(home,case,owner)
    result=dict(mode=mode,owner=owner,available=True,edition=key,case=case,progress=progress,
                count=len(intake.follow.all_questions(base['data'])),pending=len(base.get('pending',[])))
    try:
        item,prior,seen,n,parent,proposal=preview.validate(home,case,key)
    except ValueError as e:
        return dict(result,stale=str(e))
    report=dict(item['report'],case=case,parent=str(parent),scan=n)
    result.update(scan=n,changes=report['changes'],withheld=len(report['withheld']),
        affected=len(report['affected']),geo_held=report['geo_held'],reader_changed=report['reader_changed'])
    if owner:
        dispatch.selection(home,report)
        result.update(selected=len(report['selected']),waiting=report.get('waiting',0),items=[dict(sha=r['sha'],kind=r['kind'],
            pages=r['pages'],reason=r['hold'],required=len(r['required']),selected=r['sha'] in report['selected'],
            title=intake.updates.publisher_hint(r['sha'])[:140] if not r['hold'] else '',
            fields=report['documents'][r['sha']].get('fields',[])) for r in report['items']])
        holds=jobs.text_holds()
        for row in result['items']:
            if row['sha'] in holds:
                row.update(kind='text_processing_hold',reason='New text processing on hold. Existing citations require separate display rights.',
                           held_pages=holds[row['sha']])
    if proposal:
        result.update(proposal=comparison(home,proposal,owner,parent=parent),accepted=key==proposal['target'])
        if mode=='resident' and owner:
            target=proposal['target']
            handoff=home/'deliveries'/(target+'.json')
            result['delivery_pending']=not handoff.exists()
            if not result['delivery_pending']:
                receipt=read(permit.private(handoff))
                check(receipt['proposal']==digest(proposal),'Knowledge receipt changed')
                result['properties']=receipt['properties']
                if not result['accepted']:
                    result['approval_hold']=revision.approval_hold(proposal,receipt['properties'])
    opened=home/'open.json'
    if opened.exists():
        view=read(permit.private(opened))
        if view['case']==case:
            result['views']={k:view[k] for k in ('before','after') if k in view}
    return result


def update(home):
    """One explicit owner action. Never resubmit a job or advance an approval."""
    report=intake.scan(home)
    case=report['case']
    dispatch.selection(home,report)
    proposal=home/'proposals'/(case+'.json')
    pointer=read(permit.private(home/'current.json')) if (home/'current.json').exists() else {}
    if pointer.get('rollback') and pointer.get('case')==case:
        return dict(message='This proposal was rolled back. Review the existing comparison.')
    if not report['selected'] and not proposal.exists():
        message=('No eligible changes. Review the held sources.' if report['documents']
                 else 'No source changes since the included edition.')
        return dict(message=message,views=preview.prepare(home,case,report['edition']))
    if not proposal.exists():
        # Keep the approved comparison usable during a long or interrupted investigation.
        preview.prepare(home,case,report['edition'])
        dispatch.process(home,case)
        revision.propose(home,case)
    import resident_delivery
    receipt=resident_delivery.stage(home,case)
    hold=revision.approval_hold(read(permit.private(proposal)),0) if not receipt['properties'] else ''
    return dict(message=hold or f"Private proposal ready · {receipt['properties']} reviewed properties in this batch.",
                views=preview.prepare(home,case,report['edition']))


def reader_data(home,side,search,view):
    """Resolve the approved pointer on every read, including after a rollback."""
    check(side in ('current','before','after') and isinstance(search,str) and
          isinstance(view,str) and (not search or view),'Invalid Reader request')
    opened=read(permit.private(home/'open.json'))
    current=state.pointer(home)
    if side=='current':
        side=next((s for s in ('before','after') if opened.get(s,{}).get('edition')==current),None)
    check(side in ('before','after') and side in opened,'No such comparison')
    info=opened[side]
    if current==info['edition'] and intake.load(home,'editions',current).get('research'):
        import resident_delivery
        pointer=read(permit.private(home/'current.json'))
        check(pointer.get('knowledge')==resident_delivery.verify(home,current),
              'Missing or superseded knowledge approval')
    check(not view or view==info['view'],'Edition changed')
    parent=jobs.latest()[1]
    packet,allowed=preview.open_pair(home,parent,sha(parent/'release.json'),'resident-local-resident-'+side)
    check(packet['edition']==info['view'] and allowed(),'Reader changed')
    if search:
        value=packet['answer'](dict(resident_search=search))
    else:
        site=json.loads(packet['timeline'])
        data=site['resident_questions']
        _,original,_=dispatch.story_inbox.baseline(parent)
        # Only transmit extensions to the approved catalogue. Keep all historical IDs.
        old={i['id']:i for i in original['issues']}
        changes=[i for i in site['issues'] if i!=old.get(i['id'])]
        additions={i:v for i,v in site['events'].items() if i not in original['events']}
        value=dict(data,edition=packet['edition'],issues=changes,events=additions,
                   sections=packet['sections'],
                   source_formats=site.get('source_formats',{}))
    check(allowed() and state.pointer(home)==current,'Edition changed while reading')
    return dict(value,side=side,approved=current==info['edition'],pointer=current,
                revision=info['edition'],case=opened['case'])


def act(mode,payload,owner):
    home=control.resident[mode][0]
    if payload.get('action')=='reader':
        check(owner and mode=='resident' and home==intake.HOME,'Expected local Reader')
        return reader_data(home,payload['side'],payload['search'],payload['view'])
    if payload=={'action':'baseline'}:
        check(owner and mode=='resident' and home==intake.HOME,'Expected local baseline')
        intake.seed_revisions()
        return {}
    if payload=={'action':'update'}:
        check(owner and mode=='resident' and home==intake.HOME,'Expected local owner update')
        return update(home)
    if payload=={'action':'status'}:
        return status(home,mode,owner)
    check(owner and set(payload)=={'action','case','edition'},'Use the local owner launcher')
    action,case,key=payload['action'],payload['case'],payload['edition']
    actual,base=intake.current(home)
    check(actual==key and case==read(permit.private(home/'observed.json'))['case']
          and base['mode']==('local' if mode=='resident' else 'simulation'),'Outdated operator view')
    if action=='scan':
        intake.scan(home)
        return {}
    if action in ('approve','rollback'):
        revision.change(home,case,key,rollback=action=='rollback')
        return {}
    if action=='process':
        retry=(home/'proposals'/(case+'.json')).exists()
        desk=dispatch.folder(home,case)/'case/desk.json'
        def evidence_job():
            return (mode=='resident-test' and desk.exists() and
                    read(permit.private(desk))['resident_updates'].get('evidence_version')=='private-v1')
        check(not retry or evidence_job() or mode=='resident','Proposal already prepared')
        intake.scan(home,expected=case)
        if not retry:
            dispatch.process(home,case)
            revision.propose(home,case)
        if mode=='resident':
            import resident_delivery
            resident_delivery.stage(home,case)
        elif evidence_job():
            # Also recover an interrupted handoff. Never re-dispatch a completed job.
            import research_evidence_auto
            research_evidence_auto.complete(home,case)
    else:
        check(action=='open','Unknown operator action')
    return dict(views=preview.prepare(home,case,key))


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:2]==['inspect']:
        import reader
        _,_,mode,side,folder=sys.argv
        check(mode in preview.INSPECTIONS and side in ('before','after'),'Unknown inspection view')
        parent=jobs.latest()[1]
        reader.serve(parent,'resident-local-'+mode+'-'+side,sha(parent/'release.json'),
                     registered_case=permit.private(Path(folder)))
        sys.exit(0)
    mode,action=sys.argv[1:]
    if action=='serve':
        import reader
        name,_=mode.rsplit('-',1)
        parent=jobs.latest()[1]
        reader.serve(parent,'resident-local-'+mode,sha(parent/'release.json'),
                     registered_case=control.resident[name][0])
    else:
        check(action in ('read','write'),'Invalid access')
        print(encode(act(mode,json.load(sys.stdin),action=='write')))
