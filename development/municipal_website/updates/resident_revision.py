"""Build the Reader and private retrieval changes from one independently reviewed finding."""
from collections import Counter
from copy import deepcopy
from datetime import date
from pathlib import Path

import content_export as export
from inputs import CODE,check,digest,read,sha
from municipal_research import permit
from municipal_research.stories import continuing
import resident_dispatch as dispatch
import resident_followup as follow
import resident_intake as intake
import resident_lenses as lenses
import resident_questions as questions
import resident_state as state
import story_inbox
import story_preview as preview


def source_links(findings,site,titles):
    facts,refs={},{}
    for passage,v in findings.items():
        check(v['pages'] and v['english'].strip() and v['original'].strip() and v['review'],
              'Unverified or empty passage')
        fact={k:v[k] for k in ('english','original','limits','review','pages')}
        key=digest(fact)
        facts[key]=fact
        for p in v['pages']:
            h,n=p['sha'],p['physical']
            check(site['source_copies'].get(h)==preview.knowledge.doc(h) and type(n) is int and n>=1,
                  'Unbound original page')
            record=refs.setdefault((h,n),dict(sha=h,page=n,doc=site['source_copies'][h],
                image=p['image'],grant=p['grant'],title=titles.get(h) or 'מסמך מקור',source_review=[]))
            check(record['image']==p['image'] and record['grant']==p['grant'],'Mixed page grants')
            record['source_review'].append(key)
    for record in refs.values():
        record['source_review'].sort()
        record['note']=' … '.join(facts[k]['original'] for k in record['source_review'])
    check(facts and refs,'Evidence required')
    return facts,list(refs.values())


def update_version(item,previous,brief,site,titles):
    row=item['row']
    original=item['evidence']
    check(item['result'] in ('confirmed','corrected') and item['review'] and item['reason']
          and original and len(set(row['support']))==len(original)
          and (previous is None)==(row['notice']=='baseline')
          and set(row['views'])<=set(continuing.VIEWS),'Incomplete or unsupported proposal')
    facts,proof=source_links(original,site,titles)
    views=list(dict.fromkeys('decision-referral' if k=='decision' else k for k in row['views']))
    nav={k:brief['places'][k] for k in row['places']}
    knowledge=dict(views=views,aliases=list(dict.fromkeys(row['aliases'])),claims=facts,places=nav,
                   role=row['role'],event_date=row['event_date'],deadline=row['deadline'],claim=row['claim'])
    version=dict(proof=proof,previous=previous and previous['revision'],heading=row['question'],
        effect=row['effect'],answer=row['answer'],missing=row['limit'],action=row['action'],
        lead=row['limit'],why=row['reason'],when=row['when'],delta=row['change'],message=row['change'],
        development=digest([brief['case'],item['review']]),notice=row['notice'],
        inquiry='שלום, '+row['question']+' אשמח לקבל אסמכתה עדכנית ותאריך. תודה.',
        review=item['review'],resolution=item['reason'] if item.get('judgment') else None,
        scope='supported',coverage='על סמך העמודים המפורטים במקורות בלבד',result=item['result'],
        knowledge=knowledge,decisions=[])
    return dict(version,revision=digest(version))


def navigation(data,new,as_of):
    """Link only reviewed identifiers. Keep prior controls when their evidence is unchanged."""
    choices={x['id']:x for x in data['interests']}
    result=intake.retained(data,set(),changed=set(new))
    result['as_of']=as_of
    nav=result['continuing']
    for field in ('checks','windows'):
        nav[field]=[v for v in nav[field] if v['question'] not in new]
    nav['collections']=[g for g in nav['collections'] if all(s['question'] not in new for s in g['steps'])]
    indexes={x['id']:x for x in result['interests']}
    for p in result['projects']:
        for q in p['questions']:
            if q['id'] not in new:
                continue
            v=q['versions'][-1]
            k=v['knowledge']
            binding=dict(question=q['id'],revision=v['revision'],step=len(q['versions']),field='answer',
                         label=q['title'])
            for key in dict.fromkeys(new[q['id']]['interests']):
                if key not in indexes:
                    indexes[key]=dict(choices[key],picks=[])
                    result['interests'].append(indexes[key])
                indexes[key]['picks'].append(dict(question=q['id'],revision=v['revision'],why=v['effect'] or v['delta']))
            if set(k['views'])&{'finance','financial_execution','commitment'}:
                nav['collections'].append(dict(id='update-'+v['review'][:20],title=p['label'],
                    subtitle=v['when'],intro=v['missing'],steps=[binding]))
            if 'fact_check' in k['views'] and k['claim'].strip():
                nav['checks'].append(dict(binding,claim=k['claim'],summary=v['delta']))
            if 'participation' in k['views']:
                row=dict(binding,kind=q['title'],subject=p['label'],display=v['when'],status='unconfirmed')
                day,_,hour=k['deadline'].partition(' ')
                if day and hour:
                    try:
                        row=lenses.window(dict(row,date=day,hour=hour),as_of)
                    except (ValueError,TypeError):
                        # Keep the reviewed account. Do not interpret a malformed time.
                        pass
                nav['windows'].append(row)
            for area in nav['places']:
                if any(loc['project']==p['id'] for loc in area['projects']):
                    continue
                # A point's area was checked against this precise geometry in the source study.
                candidates=[area,*area['points'],*(loc['feature'] for loc in area['projects'])]
                for feature in candidates:
                    f=feature['id']
                    if f not in k['places'] or feature['binding']!=k['places'][f]['binding']:
                        continue
                    same=f==area['id']
                    prior=next((loc for loc in area['projects'] if loc['feature']['id']==f),{})
                    loc={key:feature[key] for key in ('id','name','kind','as_of','binding','source')}
                    area['projects'].append(dict(project=p['id'],feature=loc,same=same,
                        share=prior.get('share'),limit=v['missing'],question=q['id']))
                    break
    result['notices']=questions.announcements(result['projects'])
    return result


def revise(data,brief,receipt,site,titles,*,exclude=None):
    """Validate proposal bindings and append immutable versions, never rewrite the prior edition."""
    result=deepcopy(data)
    accepted,held={},[]
    entries=[entry for d in receipt['deliveries'] for entry in d['topics']]
    check(len({item['review'] for item in entries})==len(entries) and
          receipt['revision']==digest({item['review']:item for item in entries}), 'Modified proposal set')
    targets=Counter(item['row']['target'] for item in entries)
    owners={p['id']:p for p in result['projects']}
    current=follow.all_questions(result)
    titles_used={preview.knowledge.title_key(q['title']) for q in current.values()}
    new_titles=Counter(preview.knowledge.title_key(e['row']['question']) for e in entries if e['row']['target']=='new')
    for item in entries:
        x=item['row']
        key=x['target']
        ident=item['review']
        needed={p['sha'] for passage in item['evidence'].values() for p in passage['pages']}
        if exclude and ident in exclude:
            held.append(dict(review=ident,reason=exclude[ident],sources=sorted(needed)))
            continue
        if needed&set(receipt['unassigned']):
            held.append(dict(review=ident,reason='Unresolved document disposition'))
            continue
        if key!='new' and targets[key]!=1:
            held.append(dict(review=ident,reason='Competing revisions of the same question'))
            continue
        title=preview.knowledge.title_key(x['question'])
        if key=='new' and (not title or title in titles_used or new_titles[title]!=1):
            held.append(dict(review=ident,reason='Question identity needs reconciliation'))
            continue
        project=brief['projects'].get(x['project'])
        # The editor names a new topic within a single independently checked
        # set. Citations belong to each answer. Never infer joins across reviews.
        identity=[CODE,ident]
        if not project and item.get('proof'):
            identity=[CODE,brief['case'],item['proof']['receipt'],x['topic']]
        family=project['id'] if project else 'katzrin/story-'+digest(identity)[:18]
        if key=='new':
            q=dict(id='resident-'+digest([family,ident])[:22],title=x['question'],teaser=x['change'],versions=[])
            check(q['id'] not in current,'Duplicate new question')
            prior=None
        else:
            base=brief['questions'][key]
            q=current[base['id']]
            prior=q['versions'][-1]
            check(prior['revision']==base['revision'] and base['project']==x['project']
                  and q in owners[family]['questions'],'Wrong target or changed prior answer')
            if (prior['answer'],prior['missing'])==(x['answer'],x['limit']):
                held.append(dict(review=ident,reason='Identical answer and limitations'))
                continue
        v=update_version(item,prior,brief,site,titles)
        if family not in owners:
            check(project or x['project']=='new','Unknown project')
            p=dict(id=family,label=project['name'] if project else x['topic'],icon='doc',
                   questions=[],matches=[dict(key='project:'+family,why=x['change'])])
            owners[family]=p
            result['projects'].append(p)
        q['versions'].append(v)
        if key=='new':
            owners[family]['questions'].append(q)
            titles_used.add(title)
        accepted[q['id']]=x
    result=navigation(result,accepted,brief['as_of'])
    return result,sorted(accepted),held


def overlay(site,data):
    """Use the existing Reader's story, source and timeline projections. Never write its register."""
    stories=[]
    titles={}
    bank={}
    refers=[]
    for p in data['projects']:
        subject=p['id']
        existing=any(i['id']==subject for i in site['issues'])
        for q in p['questions']:
            v=q['versions'][-1]
            if 'knowledge' not in v:
                continue
            k=v['knowledge']
            views=set(k['views'])
            if 'decision-referral' in views:
                refers.append(dict(question=q['id'],revision=v['revision'],review=v['review'],
                    sources=[dict(sha=x['sha'],page=x['page']) for x in v['proof']],admission=False))
            material=views-{'decision-referral'}
            if not material:
                continue
            for proof in v['proof']:
                h=proof['sha']
                check(site['source_copies'].get(h)==proof['doc'],'Stale Reader source')
                titles[h]=proof['title']
                bank[h]=dict(grant=proof['grant'])
            ident='proposal-'+v['revision'][:20]
            checks=k['claims']
            def card(kind,body):
                return dict(id=digest([q['id'],v['revision'],kind])[:24],kind=kind,heading=q['title'],
                           body=body,date='',role='',support=sorted(checks),review=v['review'])
            text=v['answer']+' '+v['missing']
            cards=[]
            if 'timeline' in views:
                event=card('milestone',text)
                try:
                    event['date']=date.fromisoformat(k['event_date']).isoformat()
                except ValueError:
                    pass
                event['role']=k['role'] or v['when']
                cards.append(event)
            if not existing and (not cards or len({x['sha'] for x in v['proof']})>1):
                cards.append(card('status',text))
            elif not cards:
                cards.append(card('story',text))
            value=dict(id=ident if existing else subject,title=p['label'],aliases=k['aliases'],
                subject_research=1,checked=checks,cards=cards,qualification=v['review'],publication=False,
                change=dict(action='extend' if existing else 'new',target=subject if existing else '',
                            anchors=[],revision=v['revision']))
            stories.append(value)
            existing=True
    # Projection validates IDs against its input. Each additional finding may extend a newly created topic.
    result=site
    links={}
    for story in stories:
        result,graph,_,detail=preview.projection(result,[story],bank,titles)
        check(not detail['holds'] and set(detail['links'])=={c['id'] for c in story['cards']},
              'Incomplete reviewed story projection')
        links.update(detail['links'])
    check(result['records']==site['records'] and result['questions']==site['questions']
          and all(result['events'][i]==v for i,v in site['events'].items()),'Changed reviewed history')
    return dict(result,resident_questions=data),links,refers


def inspect(home,case):
    """Authenticate final English and Hebrew, assignment, original grants and current scope."""
    base,seen,data=intake.context(home,case)
    desk,receipt=dispatch.reviewed(home,case)
    report=intake.scan(home,expected=case)
    check(desk['parent']==seen['archive']['parent']==receipt['before']
          and desk['prior_edition']==report['edition'],'Changed parent')
    path=dispatch.folder(home,case)/'case'
    snapshot=read(permit.private(path/'snapshot.json'))
    _,site,manifest=story_inbox.baseline(Path(report['parent']))
    allowed=set(preview.eligible_originals(site,manifest))
    renewed=set()
    if seen['denied'].keys() & snapshot['objects'].keys():
        # Reauthorize only the new signed study. The previous grant stays invalid.
        request=dispatch.check_request(home,case,path.parent)
        renewed=set(request.get('collection',{})) & seen['denied'].keys()
        check(all(seen['denied'][h]=='Source file or owner grant has changed'
                  and desk['resident_updates']['changes'][h]['kind']=='reclassified'
                  for h in renewed),'Unsafe re-enrollment')
    for h,s in snapshot['objects'].items():
        row=seen['archive']['rows'].get(h)
        check(h in allowed and row and row['reader'] and (h not in seen['denied'] or h in renewed) and
              s['rights'].get('publication') is False and all(s['rights'].get(u,True) is True
              for u in ('include','index','display')),'No active private use permission')
    return report,base,seen,desk,receipt,site


def screen_path(home,case):
    return home/'screened'/(case+'.json')


def propose(home,case,*,screen=None):
    """An optional post-run assessment can only withhold complete answers from a simulation."""
    report,base,seen,desk,receipt,site=inspect(home,case)
    brief=desk['resident_updates']
    titles={h:intake.updates.publisher_hint(h).strip()[:140] for h in desk['documents']}
    exclude={}
    if screen is not None:
        original=read(permit.private(home/'proposals'/(case+'.json')))
        submitted=follow.all_questions(intake.load(home,'editions',original['target'])['data'])
        ids={submitted[q]['versions'][-1]['review']:q for q in original['changed']}
        exclude=screen['exclude']
        check(base['mode']=='simulation' and digest(original)==screen['proposal'] and
              original['review']==digest(receipt) and screen['evidence'] and exclude and
              exclude.keys()<=ids.keys() and all(str(v).strip() for v in exclude.values()),
              'Invalid independent review scope')
    data,changed,held=revise(base['data'],brief,receipt,site,titles,exclude=exclude)
    completed={h for r in receipt['deliveries'] for h in r['documents']}
    current=seen['archive']
    before=base['archive']
    rows=before['rows']|{h:current['rows'][h] for h in completed}
    new_archive=dict(parent=current['parent'],rows=rows,version=digest([current['parent'],rows]))
    bindings=dict(base['bindings'])
    for q in changed:
        for proof in follow.all_questions(data)[q]['versions'][-1]['proof']:
            h=proof['sha']
            bindings[h]={k:current['rows'][h][k] for k in ('file','owner')}
    research=dict(case=case,review=digest(receipt),documents=sorted(completed))
    revision=dict(base,prior=report['edition'],archive=new_archive,data=data,bindings=bindings,
        research=base.get('research',[])+[research],pending=sorted(set(receipt['unassigned'])|
        (set(base.get('pending',[]))-completed)),held=held)
    if 'reader_fields' in seen:
        # Do not acknowledge later deliveries when only part of a catalogue was reviewed.
        prior=base.get('reader_fields')
        if prior is None:
            import content_editions
            prior=intake.reader_fields(content_editions.parent_for(base['archive']['parent']))
        revision['reader_fields']=prior|{h:v for h,v in seen['reader_fields'].items() if h in completed}
    if screen is not None:
        kept=follow.all_questions(data)
        check(set(changed)==set(original['changed'])-{ids[k] for k in exclude}
              and all(kept[q]==submitted[q] for q in changed),'Review may only withhold proposed answers')
        revision['screen']=digest(screen)
    target=intake.save(home,'editions',revision)
    earlier=materialize(home,report['edition'],base,seen,site,Path(report['parent']))
    proposed=materialize(home,target,revision,seen,site,Path(report['parent']),previous=earlier)
    check(sha(Path(report['parent'])/'release.json')==current['parent'],'Different Reader at proposal')
    view=dict(case=case,before=earlier,after=proposed,base=report['edition'],target=target,
              scope=digest(seen),changed=changed,held=held,review=digest(receipt),
              pending=revision['pending'],publication=False,admission=False)
    intake.scan(home,expected=case)
    if screen is None:
        intake.put(state.private_folder(home/'proposals'),case+'.json',view)
    else:
        view['screen']=screen
        path=screen_path(home,case)
        with state.lock(home):
            check(state.pointer(home)==view['base'] and original['before']==earlier and
                  read(permit.private(home/'observed.json'))['case']==case,'Changed sample')
            intake.put(state.private_folder(path.parent),path.name,view)
    return view


def visible_data(base,seen,*,updated=False):
    denied=dict(seen['denied'])
    if updated and base.get('research'):
        for h in base['research'][-1]['documents']:
            if (denied.get(h)=='Source file or owner grant has changed'
                    and h not in intake.denied_sources(base,seen['archive'])):
                denied.pop(h)
    return intake.retained(base['data'],denied,geo=seen['geography']==base['geography'])


def materialize(home,key,base,seen,site,parent,*,previous=None):
    """Reader presentation and private retrieval share one revision and no writable external state."""
    data=visible_data(base,seen,updated=bool(previous))
    projected,links,referrals=overlay(site,data)
    body=dict(code=CODE,prior=previous and previous['view'],data=data,
        review=dict(edition=key,reader=seen['archive']['parent'],content=digest(projected),links=links,
                    referrals=referrals,publication=False))
    directory=state.private_folder(home/'views')
    previous_rows=state.rows_for(state.verify_packet(directory/previous['view'],previous['view'])['body']['data']) if previous else {}
    with state.lock(directory):
        view,rows=state.build(directory,body,previous_rows,parent/'site/resident')
    return dict(edition=key,view=view,index=sha(directory/view/export.DB),rows=len(rows),
                questions=len(follow.all_questions(data)),referrals=len(referrals),
                links=len(links),content=body['review']['content'])


def proposal(home,case):
    check(len(case)==64 and all(c in '0123456789abcdef' for c in case),'Invalid proposal ID')
    original=read(permit.private(home/'proposals'/(case+'.json')))
    path=screen_path(home,case)
    screened=path.exists()
    result=read(permit.private(path)) if screened else original
    pending=intake.load(home,'editions',result['target'])
    if screened:
        check(pending['mode']=='simulation' and pending.get('screen')==digest(result.get('screen')) and
              result['screen']['proposal']==digest(original) and result['before']==original['before']
              and result['held']==pending['held'] and set(result['changed'])<set(original['changed']),
              'Invalid independent review binding')
    elif (home/'open.json').exists():
        opened=read(permit.private(home/'open.json'))
        check(opened['case']!=case or 'after' not in opened or opened['after']==original['after'],
              'Missing independent review for the displayed proposal')
    check(result['case']==case==pending['research'][-1]['case'] and pending['prior']==result['base']
          and result['review']==pending['research'][-1]['review'] and result['publication'] is False
          and result['admission'] is False,'Different resident proposal')
    for index,key in (('before','base'),('after','target')):
        info=result[index]
        view=info['view']
        record=state.verify_packet(permit.private(home/'views'/view),view)
        check(info['edition']==result[key]==record['body']['review']['edition'] and
              info['index']==record['index'] and info['content']==record['body']['review']['content'],
              'Mixed website and search revisions')
    return result


def approval_hold(item,properties):
    if not properties and not item['changed'] and item['pending']:
        return 'Review incomplete. No new answers or facts were verified. The current edition remains in use.'
    return ''


def change(home,case,expected,*,rollback=False):
    """One atomic private inclusion or rollback. Never publish, notify or admit a decision."""
    item=proposal(home,case)
    check('screen' not in item,'Failed sample is for inspection only')
    before,after=('target','base') if rollback else ('base','target')
    check(item[before]==expected,'Outdated approval target')
    if not rollback:
        # Reconstruct against signed receipts. An edited proposal cannot authorize itself.
        check(propose(home,case)==item,'Different independently reviewed proposal')
    _,current=intake.current(home)
    seen,_,_=intake.observe(current)
    check(digest(seen)==item['scope'],'Changed archive or permissions')
    dest=intake.load(home,'editions',item[after])
    check(not (set(intake.denied_sources(dest,seen['archive']))-set(seen['denied'])),
          'Restoration would expose withdrawn evidence')
    knowledge={}
    if dest['mode']=='local' and dest.get('research'):
        import resident_delivery
        knowledge['knowledge']=resident_delivery.verify(home,item[after])
        if not rollback:
            receipt=read(permit.private(home/'deliveries'/(item['target']+'.json')))
            hold=approval_hold(item,receipt['properties'])
            check(not hold,hold)
    with state.lock(home):
        check(not screen_path(home,case).exists(),'Failed sample is for inspection only')
        check(state.pointer(home)==expected,'Another private review finished first')
        cursor=read(permit.private(home/'observed.json'))
        if not rollback:
            check(cursor['case']==case,'Observation changed before private inclusion')
        receipt=dict(edition=item[after],case=case,view=item['before' if rollback else 'after']['view'],
                     previous=expected,rollback=rollback,publication=False,**knowledge)
        intake.save(home,'history',dict(receipt,previous_pointer=digest(read(home/'current.json'))))
        intake.put(home,'current.json',receipt,replace=True)
    return receipt
