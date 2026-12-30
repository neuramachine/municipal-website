"""Independently checked studies on the active private simulation. No installation or generation."""
from pathlib import Path
import json
import os
import sqlite3
import sys

import content_actions as actions
import content_editions as ed
import content_export as export
import content_jobs as jobs
import content_rag
import knowledge_updates
from inputs import WORK,check,digest,encode,read,ro,sha
from municipal_research import permit
from municipal_research.stories import sources

PORTS={'subject-preview':(32320,32321),'subject-comparison':(32322,32323),'subject-studies':(32324,32325)}


def preview_selection(rows):
    """Simulate the Desk's pending additions without writing a choice."""
    return {r['id']:dict(token=r['token']) for r in rows if r['supported']
            and r['choice']=='pending' and r['action'] in ('new','extend') and r['kind']!='decision'}


def inspect_job(job,state):
    """Unfinished work can be inspected, never included in a release or an index."""
    if (job/'review/replay.json').is_file():
        pin=knowledge_updates.pin_study(job)
        knowledge_updates.study_records(pin,state)
        batch=ed.read_batch(job)
        check(sha(job/'review/replay.json')==pin['receipt'],'Different reviewed batch')
        return (*batch,pin,batch[1]['fields']['candidate'])
    root=job/'case'
    values,receipt,files=ed.preview._single_study(root,job/'review','finished_deliveries')
    desk=read(permit.private(root/'desk.json'))
    intake=read(permit.private(job/'intake.json'))
    check(desk['intake']==digest(intake) and desk['prior_edition']==intake['edition'] and
          desk['deliveries']==intake['deliveries'] and not receipt['approved_for_publication'],
          'Changed signed intake')
    by_id={x['id']:x for x in values}
    stories=[dict(by_id[r['subject']],batch=job.name,delivery=b['number'],tag=r['tag'])
            for b in receipt['deliveries'] for r in b['topics'] if r['subject'] in by_id]
    check(len(stories)==len(values),'Unpaired delivery review')
    key=receipt['job']
    owner=ed.preview.review.approval_records(key)
    files.update({job/'intake.json',owner/'approver.pem',*(owner/(key+ext) for ext in ('.sig','.json','.revoked'))})
    binding=digest(receipt)
    return stories,receipt,files,dict(untouched=receipt['untouched']),dict(prefix=binding),binding


def assemble(job):
    """Check every study against the same retained simulation, then compose in memory."""
    studies=job if isinstance(job,tuple) else (job,)
    check(studies and len(studies)==len(set(studies)),'Empty or repeated private study')
    home=jobs.folder('simulation')
    active=read(permit.private(home/'current.json'))
    view=ed.current(home)
    info,state=ed.verify(home,Path(view['path']))
    parent=ed.parent_for(info['parent'])
    scan=jobs.latest()
    release=read(parent/'release.json')
    original=state['site']
    subjects=jobs.inbox.catalogue(original)
    # A saved simulation serializes event keys in canonical order. An in-memory
    # build can contain the same events in creation order, with different E handles.
    saved=read(permit.private(Path(view['path'])/'timeline.json'))
    check(saved==original,'Different saved Reader content')
    persisted=jobs.inbox.catalogue(saved)
    background=jobs.inbox.subject_context(original,subjects)
    choices=read(Path(view['path'])/'decisions.json')
    watched=state['watched']|{home/'current.json',Path(__file__),Path(ed.preview.__file__),
                              Path(actions.__file__),Path(ed.__file__)}
    before=set(state['links'])
    rows,parts,pins,selected=[],[],[],{}
    for item in studies:
        check(item.is_relative_to(WORK) and permit.private(item)==item and item.name.isdigit(),
              'Expected a private research job')
        intake=read(permit.private(item/'intake.json'))
        check(not view['seed'] and intake['mode']=='simulation' and intake.get('subject_research')==1 and
              active['edition']==intake['edition']==view['edition'],'Open a job on the current simulation')
        check(scan[1]==parent and jobs.same_release(intake['parent'],parent,scan=intake['scan'])==info['parent'],
              'Review a changed Reader first')
        root=item/'case'
        stories,receipt,files,pending,pin,binding=inspect_job(item,state)
        desk=read(permit.private(root/'desk.json'))
        check(desk['subjects'] in (subjects,persisted) and desk['background']==background
              and intake.get('focus')==desk.get('focus'),'Different source navigation context')
        local=list(actions.cards(home,original,choices,state,batch=item,inspected=stories))
        group=preview_selection(local)
        # A specialist supplement to a subject already covered in this preview
        # must not add a second set of general summaries of the same episode.
        covered={row['topic_id'] for row in rows if row['id'] in selected}
        if desk.get('focus'):
            for row in local:
                if (row['id'] in group and row['topic_id'] in covered and
                        row['kind'] not in desk['focus']):
                    row['hold']='Outside requested supplement'
                    del group[row['id']]
        check(group and not set(group)&selected.keys(),'Missing or conflicting reviewed changes')
        rows.extend(local)
        selected.update(group)
        pins.append(pin)
        parts.append(dict(job=receipt['job'],state=receipt['state'],pending=pending))
        snapshot=read(permit.private(root/'snapshot.json'))
        grants,bank=ed.preview.enroll(stories,original,release,snapshot,info['parent'],binding)
        needed={h for row in local if row['id'] in group for h,_ in row['pages']}
        check(needed<=bank.keys(),'Unavailable original in subject proposal')
        sources.check(snapshot,root,needed)
        state['roots'][root]=needed
        watched.update(files)
        watched.update(root/(h+'.pdf') for h in needed)
        for h in needed:
            if h in state['bank']:
                ed.reuse_grant(state['permissions'][h],grants[h])
            else:
                state['bank'][h]=bank[h]
                state['permissions'][h]=grants[h]
                state['paths'][h]=root
        with ro(parent/'site/resident/corpus.sqlite3') as db:
            titles={h:json.loads(m or '{}').get('catalog_title')for h,m in db.execute(
                'select sha256,metadata_json from documents') if h in needed}
        for story in stories:
            ed.add(state,story,state['bank'],group,titles)
    check(len({r['id']for r in rows})==len(rows),'Ambiguous private proposals')
    watched.update(state['watched'])
    state['observed_scan']=scan
    state['closed_reader']=info['parent']
    check(set(state['links'])-before==set(selected),'Proposal coverage differs')
    ed.prune(state)
    site=state['site']
    check(site['records']==original['records'] and site['source_copies']==original['source_copies']
          and all(site['events'].get(k)==v for k,v in original['events'].items())
          and all(q in site['questions'] for q in original['questions']),'Previous content changed')
    links={}
    for row in rows:
        key=row['id']
        if key not in selected:
            continue
        link=state['links'][key]
        check(row['body']==content_rag.reviewed_text(site,key,link) and
              set(row['pages'])=={(s['sha'],n)for s in link['sources']for n in s['pages']},
              'Reviewed wording or source changed')
        links[key]=dict(kind=row['kind'],subject=link['subject'],title=row['title'],
                        href=actions.route(link),sources=link['sources'],claims=link['claims'])
    stamp=digest([active,pins[0] if len(pins)==1 else pins,site,links])
    summary=dict(edition=stamp,parent=info['parent'],base=active,job=parts[0]['job'] if len(parts)==1 else None,
                 subjects=actions.subject_records([r for r in rows if r['id'] in selected] if len(parts)>1 else rows),
                 links=links,pending=parts[0]['pending'] if len(parts)==1 else parts,
                 not_previewed=[dict(id=r['id'],reason=r['hold'] or r['action'])for r in rows if r['id'] not in selected],
                 publication=False,installed=False,decision_admission=False)
    guard=export.guard_for(watched,release,state)
    check(read(home/'current.json')==active and all('prefix' in p or sha(j/'review/replay.json')==p['receipt']
          for p,j in zip(pins,studies)), 'Edition changed during assembly')
    guard()
    return state,summary,guard


def open_pair(job,parent,identity,name):
    check(name in PORTS and ed.parent_for(identity)==parent,'Invalid private preview')
    state,summary,guard=assemble(job)
    check(summary['parent']==identity,'Different Reader source')
    def valid():
        try:
            guard()
            return True
        except (ValueError,KeyError,OSError,sqlite3.Error):
            return False
    return dict(timeline=encode(state['site']).encode(),edition=summary['edition']),valid


if __name__=='__main__':
    os.umask(0o077)
    job=Path(sys.argv[1]).resolve()
    if sys.argv[1]=='--studies' and len(sys.argv)>=3:
        import reader
        parent=jobs.latest()[1]
        cases=tuple(Path(s).resolve() for s in sys.argv[2:])
        reader.serve(parent,'subject-studies',sha(parent/'release.json'),registered_case=cases)
    elif sys.argv[2:] in (['--serve'],['--compare']):
        import reader
        parent=jobs.latest()[1]
        name='subject-comparison' if sys.argv[2:] == ['--compare'] else 'subject-preview'
        reader.serve(parent,name,sha(parent/'release.json'),registered_case=job)
    else:
        check(len(sys.argv)==2,'Use JOB [--serve|--compare]')
        _,summary,guard=assemble(job)
        guard()
        print(encode(summary))
