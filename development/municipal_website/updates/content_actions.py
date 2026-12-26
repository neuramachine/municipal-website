"""Website Updates actions under the document renderer environment."""
from contextlib import redirect_stdout
import fcntl
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlencode

from inputs import read,encode,check
import content_jobs as jobs
import content_editions as editions


def route(link):
    if link.get('kind')=='answer':
        params=dict(question=link['reader'],layer=2)
    elif link.get('kind')=='council' and link.get('reader'):
        params={'council-question':link['reader'],'layer':1}
    else:
        params=dict(project=link['subject'],layer=3 if link.get('placement')=='source_checks' else 2)
        if link.get('kind')=='milestone' and link.get('reader'):
            params['at']=link['reader']
    return '/?'+urlencode(params)


def load(home):
    view=editions.current(home)
    path=Path(view['path'])
    if view['seed']:
        parent=editions.parent_for(jobs.settings(home)['parent'])
        site=editions.context(home,view,parent)
        choices={}
    else:
        info,state=editions.verify(home,path)
        check(view['edition']==info['edition'],'Unexpected edition')
        site=state['site']
        choices=read(path/'decisions.json')
    return view,site,choices,read(path/'study.json')


def cards(home,site,choices,detail,*,batch=None,inspected=None):
    labels={r['id']:r['title']for r in site['issues']}
    titles={editions.knowledge.title_key(q['title']) for q in site['questions']}
    for job in jobs.jobs(home) if batch is None else (batch,):
        if inspected is not None:
            check(job==batch and home.name=='simulation','Inspection is limited to a single simulation')
            values=inspected
        else:
            if not (job/'review/replay.json').exists():
                continue
            values,report,_,pending=editions.read_batch(job)
        labels.update({v['id']:v['title'] for v in values if not v['change']['target']})
        for story in values:
            change=story['change']
            issue=change['target'] or story['id']
            judgements=read(job/'review'/story['tag']/'review.json')['rows']
            primary=bool(editions.preview.overview_lead(story,story['cards'])) or any(c['kind']=='milestone' and c.get('opening') and
                    len({h for h,n in editions.source_pages(story,c)})==1 for c in story['cards'])
            for card in story['cards']:
                key=card['id']
                linked=detail['links'].get(key)
                item=choices.get(key,{}).get('action','pending')
                hold=''
                if card['kind']=='decision':
                    hold='Requires Decision Desk verification.'
                elif ('opening' in card or card['kind'] in ('milestone','answer')) and not card.get('opening'):
                    hold='No independently verified opening page.'
                elif change['action']=='new' and not primary and card['kind']!='answer':
                    hold=('Select a verified overview or a milestone with a primary source.'
                          if story.get('subject_research')==1 else 'Needs a verified milestone with a primary source.')
                elif (card['kind']=='answer' and item!='accept' and change['action']!='correct' and
                      editions.knowledge.title_key(card['heading']) in titles):
                    hold='This question already exists. It needs an explicit revision.'
                options=[]
                anchors=[]
                for ident in change['anchors']:
                    try:
                        x=editions.targets.row(site,ident)
                        anchors.append(dict(id=ident,title=x.get('title',x.get('heading')),
                                         body=x.get('answer',x.get('body')),pages=sorted(editions.targets.source_set(x))))
                        if change['action']=='correct' and item!='accept':
                            options.append(editions.correction(site,story,card,ident))
                    except (ValueError,KeyError):
                        pass
                proof=editions.source_pages(story,card)
                if change['action']=='correct' and not options and item!='accept':
                    hold='Needs a compatible earlier entry with no protected dependencies.'
                quotes=[story['checked'][k]['original'] for k in card['support']]
                yield dict(id=key,action=change['action'],title=card['heading'],body=card['body'],kind=card['kind'],
                        subject_research=story.get('subject_research')==1,
                        topic=labels.get(issue,story['title']),topic_id=issue,when=card['date'],role=card['role'],
                        pages=proof,quotes=quotes,anchors=anchors,options=options,token=editions.review_token(story,card),
                        batch=job.name,delivery=story['delivery'],choice=item,review=judgements[key]['status'],
                        explanation=judgements[key]['reason'],limits=judgements[key]['limits'],
                        supported=not hold,hold=hold,standalone=change['action']=='new' and not primary and card['kind']=='answer',
                        url=route(linked) if linked else None)


def subject_records(rows):
    """Group source-reviewed proposals by subject. Referrals are never register entries."""
    groups={}
    for row in rows:
        if not row.get('subject_research'):
            continue
        topic=row['topic_id']
        result=groups.setdefault(topic,dict(id=topic,title=row['topic'],overview={},items={},
                            referrals=[],held=[],publication=False))
        ref=row['id']
        kind=row['kind']
        if kind=='decision':
            result['referrals'].append(dict(card=ref,pages=row['pages'],reason=row['hold'],admitted=False))
        if not row['supported']:
            result['held'].append(ref)
            continue
        result['items'].setdefault(kind,[]).append(ref)
        field=editions.preview.research.OVERVIEW.get(kind)
        if field:
            result['overview'].setdefault(field,[]).append(ref)
    for result in groups.values():
        result['unproposed']=[f for f in editions.preview.research.OVERVIEW.values()
                              if f not in result['overview']]
    return list(groups.values())


def holds(home):
    for job in jobs.jobs(home):
        if not (job/'review/replay.json').exists():
            continue
        root=job/'case'
        with editions.database(root) as db:
            key=editions.job_info(db)[0]
            receipt=editions.stored(db,key,'receipt')
            pending=editions.stored(db,key,'pending')
            for entry in pending['holds']:
                yield dict(title=entry['request']['topic'],reason=entry['reason'])
            for delivery in receipt['deliveries']:
                for h in delivery['unassigned']:
                    yield dict(title=h[:12],reason=['Survey did not assign pages'])
                for row in delivery['topics']:
                    tag=row['tag']
                    story=editions.stored(db,key,tag+'.story')
                    gaps=story['holds']
                    if row['state']!='reviewed' or gaps:
                        yield dict(title=story['topic'],reason=[row['state'],*gaps])
                    if row['state']!='reviewed':
                        continue
                    result=editions.stored(db,key,tag+'.audit')
                    packet=read(job/'review'/tag/'claims.json')
                    titles={x['id']:x['heading'] for x in packet['cards']}
                    for k,r in result['rows'].items():
                        if not r['accepted']:
                            yield dict(title=titles.get(k,story['topic']),reason=[r['status'],r['reason']])


def api(home,owner):
    old,now,report=jobs.scan(home)
    view,site,choices,detail=load(home)
    history=editions.history(home)
    work=jobs.jobs(home)
    progress=[]
    for j in work:
        if not (j/'intake.json').exists():
            continue
        v=jobs.progress(j)
        record=read(j/'intake.json')
        references=record.get('references',{})
        v.update(batch=j.name,budget=record['budget'],count=len(record['observations'])+len(references),
                 groups=len(record['deliveries']),references=len(references))
        if owner and v['state'] in ('signature','signed'):
            v['scope']=jobs.prepared_originals(j,record)
        if owner and v['state']=='review' and (j/'handoff.json').exists():
            v['handoff']=read(jobs.permit.private(j/'handoff.json'))
        if owner and v['state']=='review' and record.get('navigation'):
            import subject_sources
            try:
                v['directory']=subject_sources.selected(j,site)
            except (OSError,KeyError,ValueError):
                v['directory_hold']='Source directory changed. Check the current Reader before using these leads.'
        if references and 'deliveries' in v:
            v['inspected']=len({h for group in v['deliveries'] for topic in group['topics']
                                for h in topic['documents']})
        if not owner:
            v.pop('job',None)
        progress.append(v)
    rows=list(cards(home,site,choices,detail))
    check(len({v['id'] for v in rows})==len(rows),'Ambiguous proposal key')
    if not owner:
        for row in rows:
            for key in ('token','options','explanation','quotes','limits'):
                row.pop(key,None)
    nav=[dict(title=r.get('heading',''),kind=r['kind'],href=route(r)) for r in detail['links'].values()]
    # Collection review identifiers belong to the owner interface.
    if not owner:
        for item in report['items']:
            item.pop('collection',None)
    return dict(mode=home.name,view=view['edition'],seed=view['seed'],scan=report['scan'],
                version=report['version'],owner=owner,observed=report['observed'],items=report['items'],
                withdrawn=report['withdrawn'],progress=progress,proposals=rows,holds=list(holds(home)),
                history=history,links=nav,search=detail.get('search'),publication=False,
                subjects=subject_records(rows) if owner else [],
                standing=bool(owner and report['items'] and jobs.automatic(home)),
                counts={n:len(site[n])for n in ('issues','events','records','questions')})


def decide(home,req):
    view,site,choices,detail=load(home)
    check(req['view']==view['edition'],'Reload after an edition change')
    rows={x['id']:x for x in cards(home,site,choices,detail)}
    changes=req['changes']
    check(isinstance(changes,list) and 0<len(changes)<=200 and len(changes)==len({v['id']for v in changes}),
          'Expected separate choices')
    for item in changes:
        key,action=item['id'],item['action']
        row=rows[key]
        check(action in ('accept','reject','pending') and item['token']==row['token'],'Stale review or invalid choice')
        choice=dict(batch=row['batch'],token=item['token'],action=action)
        if action=='accept':
            check(row['supported'],'Cannot accept a withheld change')
            if row['action']=='correct':
                check(item.get('correction') in row['options'],'Review the old citations explicitly')
                choice.update(correction=item['correction'])
        if action=='pending':
            choices.pop(key,None)
        else:
            choices[key]=choice
    return editions.build(home,choices,view['edition'])


def restore(home,request):
    expected=request['view']
    check(editions.current(home)['edition']==expected,'Stale restore request')
    version=request['restore']
    check(version in {v['edition']for v in editions.history(home)},'Unknown prior version')
    return editions.swap(home,home/'editions'/version,expected)


def handoff(home,job,pointer):
    """This is post-processing only. A failed export never changes the signed job."""
    import content_export
    check(job.parent==home/'jobs' and home==jobs.folder('simulation'),'Wrong private workspace')
    intake=read(jobs.permit.private(job/'intake.json'))
    if intake.get('knowledge')!=1:
        return
    try:
        check(pointer.get('export') and pointer['edition']==intake['edition'],
              'No paired private export for the study edition')
        # Offline audit prints progress. The control protocol reserves stdout for JSON.
        with redirect_stdout(sys.stderr):
            key=content_export.stage_updates(pointer,job=job)
        meta,_=content_export.pinned(home/'exports',key)
        result=dict(candidate=key,previous=pointer['export'],edition=meta['edition'],
                    findings=meta['counts'].get('finding',0),relations=meta['counts'].get('finding_link',0),
                    held=len(meta['held_findings']),publication=False)
        jobs.story_review.artifact(job/'handoff.json',result)
    except Exception as exc:
        raise ValueError('Research completed. Private search staging stopped. '
                         'Recover with stage_updates without repeating research. '+str(exc)) from exc
    return result


def research_results(kind):
    """Read on demand. Only verified, still-authorized records leave the operator process."""
    import re
    rows=[]
    held=0
    if kind=='web':
        import archived_research as web
        for job in reversed(jobs.jobs(web.HOME)):
            try:
                result=web.current(job)
                for c in result['cards']:
                    rows.append(dict(heading=c['heading'],body=c['body'],kind=c['kind'],
                        limits=c['limits'],sections=[{k:e[k] for k in ('sha','section','text')}
                            for e in c['evidence']]))
            except (ValueError,OSError,KeyError):
                held+=1
    elif kind=='register':
        import automatic_actions as actions
        package=jobs.latest()[1]
        citations=read(jobs.permit.private(package/'release.json'))['citations']
        for p in sorted(actions.ROOT.glob('*')):
            if not re.fullmatch('[0-9a-f]{64}',p.name):
                continue
            try:
                result=actions.current(p.name)
                check(result['state']=='registered' and not result['website'] and
                      citations.get('doc-'+p.name[:20])==p.name,'Check the original and register')
                for d in result['decisions']:
                    rows.append(dict(heading=d['subject'],body=d['content'],kind='decision',
                        authority=d['authority'],meeting=result['meeting'],
                        limits=' '.join(dict.fromkeys(d['limitations'])),
                        pages=[(p.name,n) for n in sorted({r['page'] for group in d['regions'].values()
                                                           for r in group})]))
            except (ValueError,OSError,KeyError):
                held+=1
    else:
        raise ValueError('Unknown research source')
    return dict(items=rows,unavailable=held,publication=False)


def act(mode,request,owner=True):
    home=jobs.folder(mode)
    action=request['action']
    if action=='status':
        return api(home,owner)
    check(owner,'Open the owner launcher')
    if action=='inspect':
        check(mode=='simulation','Private inspection only')
        with redirect_stdout(sys.stderr):
            return research_results(request['source'])
    with (home/'write.lock').open('a')as fd:
        fcntl.flock(fd,fcntl.LOCK_NB|fcntl.LOCK_EX)
        if action=='prepare':
            jobs.prepare(home,request['selected'],request['version'],request['view'],
                         knowledge=True,references=None)
        elif action=='process':
            job=jobs.process(home,request)
            if mode=='simulation':
                pointer=read(jobs.permit.private(home/'current.json')) if (home/'current.json').exists() else {}
        elif action=='build':
            decide(home,request)
        elif action=='restore':
            restore(home,request)
        elif action=='open':
            check(not editions.current(home)['seed'],'No cumulative preview yet')
        else:
            raise ValueError('Unknown content operation')
    # stage_updates owns the write lock and checks this exact pointer again.
    if action=='process' and mode=='simulation':
        handoff(home,job,pointer)
    return editions.current(home)


if __name__=='__main__':
    os.umask(0o077)
    mode,command=sys.argv[1:3]
    if command=='serve':
        import reader
        home=jobs.folder(mode)
        view=editions.current(home)
        check(not view['seed'],'No cumulative edition')
        root=Path(view['path'])
        identity=read(root/'edition.json')['parent']
        reader.serve(editions.parent_for(identity),'content-'+mode,identity,registered_case=root)
    elif command in ('read','write'):
        result=act(mode,json.load(sys.stdin),command=='write')
        print(encode(result))
