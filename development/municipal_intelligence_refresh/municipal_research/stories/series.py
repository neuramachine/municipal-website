"""Consecutive Katzrin deliveries, each visible only after earlier reviews have finished."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from ..contracts import STR,array,choice,digest,obj,require
from . import editorial,incremental,packet,sources,study,subject
from .discovery import Browser

AUDIT="""Audit the proposed Hebrew website items independently against the original page images.
You have no earlier votes or scores. Treat quoted lines as claims to check, never proof.
Identify context, scope, date roles, names, amounts, caveats, and the difference between a notice,
a question, an official answer, a binding decision and actual performance. No inferred completion.
Check the precise cited Hebrew including omissions. Spacing and typographic layout may differ,
words and numbers may not. Check each title, body and all its supporting passages. Inspect
the header and search aliases as a separate item. Use the exact supplied IDs, once each.
For each give a short evidence-based reason, uncertainty in limits (empty if none), and ALL
relevant original image handles. Withhold any unverified inference or sensitive personal detail.
Use supported only for accurate copy with every cited passage checked. Otherwise use partial,
unsupported or unable_to_judge. Do not draft a new article."""

RESOLVE="""Adjudicate only the supplied disagreements from the original physical images. Interpretations
have no preferred order. Decide by evidence. Verify the exact original quotes, quantities, context,
scope and all cited pages including the opening image. Return one result per disputed item only.
Use confirmed if correct as supplied, corrected for a precise supported Hebrew text replacement,
withheld for an unsupported assertion or a faulty quotation, unable_to_judge for missing evidence.
A correction cannot change which sources are cited. A mistaken source quotation must be withheld.
List ALL supporting original image handles and a brief reason. Give only changed text fields in
the replacement, leaving unchanged fields empty. For header only title may change. For cards only
heading and body may change. Do not add facts, change dates or silently introduce new evidence."""

def reviewer_version():
    import story_review
    return sources.file_sha(Path(story_review.__file__))


def capacity(desk,ordinary):
    """One explicit signature over up to four bounded inbox selections. Normal jobs are unchanged."""
    if 'archive_research' in desk:
        from . import web_snapshots
        require(desk['archive_research']==web_snapshots.FORMAT,'Unknown webpage research contract')
        return web_snapshots.capacity(desk,ordinary)
    groups=desk['deliveries']
    require(isinstance(groups,list) and 1<=len(groups)<=4 and
            all(isinstance(g,list) and 1<=len(g)<=5 for g in groups),'Choose one to five PDFs per delivery')
    documents=[h for group in groups for h in group]
    prior=desk.get('references',[])
    if 'subject_research' in desk:
        require(type(desk['subject_research']) is int and desk['subject_research']==1
                and desk.get('knowledge')==1 and isinstance(desk.get('background'),dict)
                and set(desk['background'])==set(desk['subjects']),'Invalid subject research scope')
    if 'navigation' in desk:
        nav=desk['navigation']
        require(desk.get('subject_research')==1 and isinstance(nav,list) and len(nav)==len(groups)
                and all(isinstance(row,dict) and all(k=='R'+digest(v)[:14] and v.get('title') and
                        v.get('kind') for k,v in row.items()) for row in nav),
                'Different specialist directory or delivery')
    require(type(desk.get('knowledge',0)) is int and desk.get('knowledge',0) in (0,1)
            and isinstance(prior,list) and len(set(prior))==len(prior) and not set(prior)&set(documents)
            and len(prior)+len(documents)<=20 and (not prior or desk.get('knowledge')==1),
            'Invalid original reference scope')
    require(len(set(documents))==len(documents) and set(documents)|set(prior)==set(desk['documents']),
            'The exact original must occur once across the deliveries')
    if 'reference_delivery' in desk:
        assigned=desk['reference_delivery']
        require(isinstance(assigned,dict) and set(assigned)==set(prior) and
                all(type(i) is int and 0<=i<len(groups) for i in assigned.values()),
                'Invalid first delivery for an earlier original')
    n=len(documents)
    # A dedicated, separately signed brief has one delivery. Reserve room for one
    # final review packet even when discovery and the first source readings were long.
    reserve=0
    if 'focus' in desk:
        focus=desk['focus']
        require(len(groups)==1 and desk.get('knowledge')==1 and isinstance(focus,list)
                and focus and all(k in subject.SPECIAL for k in focus)
                and focus==sorted(set(focus)),'Unknown or repeated specialist question')
        reserve=120000
    limits=dict(ordinary,documents=n+len(prior),topics=n,pages=16*len(groups),images=16,
                image_views=80*len(groups),turns=6*n+len(groups),seconds=10800,
                tokens=min(900000,120000+39000*n+reserve))
    if 'resident_updates' in desk:
        from . import continuing
        return continuing.capacity(desk,limits)
    if 'resident_questions' in desk:
        from . import resident
        return resident.capacity(desk,limits)
    return limits


def _opinion(case,claims,conflict=None):
    import story_review as review
    items=review.review_items(claims)
    pending=list(conflict or items)
    picked={k:items[k] for k in pending}
    refs={k for v in picked.values() for k in v.get('support',[])}
    pages={k:v['pages'] for k,v in claims['passages'].items() if k in refs}
    visible=set(claims['originals']) if 'header' in picked else {p for group in pages.values()for p in group}
    media={}
    for p in sorted(visible):
        file=Path(claims['originals'][p]['path'])
        require(sources.file_sha(sources.private(file))==claims['originals'][p]['image'],'Unverified review image')
        media[p]=packet.margins(file.read_bytes())[0]
    require(media,'No evidence in review')
    document=dict(items=picked,passages={k:claims['passages'][k] for k in sorted(refs)},
                  images={k:dict(physical=claims['originals'][k]['physical']) for k in media})
    spec=dict(id=choice(*pending),reason=STR,limits=STR,pages=array(choice(*media)))
    if conflict:
        document['interpretations']=conflict
        spec.update(status=choice('confirmed','corrected','withheld','unable_to_judge'),
                    replacement=obj(title=STR,heading=STR,body=STR))
    else:
        spec.update(status=choice('supported','partial','unsupported','unable_to_judge'))
    task=RESOLVE if conflict else AUDIT
    if any(x.get('kind') in set(subject.KINDS)-set(subject.hebrew.KINDS) for x in items.values()):
        task+=subject.AUDIT
    answer=case.ask('source disagreement' if conflict else 'independent source audit',
                    task,document,obj(items=array(obj(**spec)),reason=STR),media)
    if len(answer['items'])!=len(pending):
        return None
    rows=[]
    for key,v in picked.items():
        matching=[x for x in answer['items']if x['id']==key]
        if len(matching)!=1:
            return None
        row=dict(matching[0])
        if not row['reason'].strip() or not set(row['pages'])<=media.keys():
            return None
        required={p for k in v.get('support',[]) for p in pages[k]}
        if row['status'] in ('confirmed','supported','corrected') and (
                not row['pages'] or not required<=set(row['pages'])):
            row.update(status='withheld' if conflict else 'partial',
                       reason='The review did not cover every supporting page. '+row['reason'])
        if conflict:
            patch={k:x.strip()for k,x in row.pop('replacement').items()if x.strip()}
            if row['status']=='corrected':
                if patch and patch.keys()<=v.keys() and (key=='header' or
                        not editorial.backed(dict(v|patch,key=key),claims['passages'],None)):
                    row['replacement']=patch
                else:
                    row.update(status='withheld',reason='No valid replacement. '+row['reason'])
        rows.append(row)
    return dict(story=claims['story'],method='independent AI',human=False,items=rows)


def verify_content(case,tag,value):
    """Audit the actual assembled copy. No model sees another verdict before adjudication."""
    import story_review as review
    out=case.root.parent/'review'
    out.mkdir(mode=0o700,exist_ok=True)
    folder=out/tag
    claims=review.review_packet(case.root,tag,out)
    initial=review.provisional(value,claims)
    review.artifact(folder/'initial.json',initial)
    case.keep(tag+'.initial',initial)
    independent=_opinion(case,claims)
    if not independent:
        return None,'validation_incomplete'
    review.artifact(folder/'independent.json',independent)
    case.keep(tag+'.opinion',independent)
    disputes=review.disputes(folder,initial)
    if disputes:
        review.artifact(folder/'disputes.json',disputes)
        resolved=_opinion(case,claims,disputes)
        if not resolved:
            return None,'validation_incomplete'
        review.artifact(folder/'adjudication.json',resolved)
        case.keep(tag+'.adjudication',resolved)
    report=review.integrate(value,folder)
    final=review.reviewed_story(value,report)
    review.artifact(folder/'review.json',report)
    review.artifact(folder/'reviewed.json',final)
    case.keep(tag+'.audit',report)
    return final,'reviewed'


def remember(directory,story,route):
    """Make reviewed prior proposals navigable without giving them any evidentiary weight."""
    if not story or route.get('action') not in ('new','extend'):
        return
    target=route['target'] or story['id']
    group=next((v for v in directory.values() if v['id']==target),None)
    if group is None:
        if not any(c['kind']=='milestone' for c in story['cards']):
            return
        group=dict(id=target,title=story['title'],events={},questions={})
        directory['T'+str(len(directory)+1)]=group
    for card in story['cards']:
        if card['kind']=='answer':
            key=digest([target,story['id'],'answer',card['id']])
            group['questions']['Q'+str(len(group['questions'])+1)]=dict(
                 id='research-'+key[:22],title=card['heading'],text=card['body'])
        elif card['kind']=='milestone':
            refs=[p for k in card['support']for p in story['checked'][k]['pages']]
            if len({r['sha'] for r in refs})==1:
                group['events']['E'+str(len(group['events'])+1)]=dict(
                    id='research-'+card['id'],title=card['heading'],text=card['body'],date=card['date'],
                    sha=refs[0]['sha'],pages=sorted({r['physical']for r in refs}))


def delivery(case,desk,index):
    """Only the current changes, signed reference set and earlier deliveries can be inspected."""
    group=desk['deliveries'][index]
    prior=set()
    if desk.get('knowledge')==1:
        # A document suggested by a later arrival must not hint at its contents now.
        first=desk.get('reference_delivery',{})
        prior.update(h for h in desk.get('references',[]) if first.get(h,0)<=index)
        for earlier in desk['deliveries'][:index]:
            prior.update(earlier)
    visible=prior|set(group)
    require(visible<=case.inv.handles.keys() and not prior.intersection(group),'Unknown intake source')
    browser=Browser(case.inv,set(case.inv.handles)-visible)
    limits=dict(case.limits,pages=16,documents=len(visible),topics=len(group))
    return browser,limits,prior


def execute(case):
    desk=sources.read(sources.private(case.root/'desk.json'))
    require(digest(desk)==case.scope['desk'] and desk['parent']==case.scope['edition'] and
            desk['deliveries']==case.scope['deliveries'] and case.scope['reviewer']==reviewer_version() and
            set(desk['documents'])==case.inv.handles.keys(),'Changed update inputs')
    if 'archive_research' in desk:
        from . import web_snapshots
        return web_snapshots.execute(case,desk)
    require(not getattr(case,'snapshot',{}).get('format'),'Separate capture workflow required')
    if 'resident_updates' in desk:
        from . import continuing
        return continuing.execute(case,desk)
    if 'resident_questions' in desk:
        from . import resident
        return resident.execute(case,desk)
    results,seen,issues,delivery_log={},set(),[],[]
    directory=deepcopy(desk['subjects'])
    complete=desk.get('subject_research')==1
    require('focus' not in desk or complete,'Specialist questions require subject research')
    if complete:
        require(desk.get('knowledge')==1 and set(desk['background'])==set(directory),
                'Missing subject navigation context')
    count=0
    for index,group in enumerate(desk['deliveries'],1):
        browser,limits,prior=delivery(case,desk,index-1)
        case.active.update(group,prior)
        view=SimpleNamespace(inv=case.inv,limits=limits)
        current=dict(desk,subjects=directory)
        if 'navigation' in desk:
            current['related']=subject.navigation(browser,desk['navigation'][index-1])
        body,schema=incremental.navigation(view,browser,current,earlier=prior)
        task=incremental.SURVEY+(incremental.EARLIER if prior else '')
        if complete:
            task+=subject.SURVEY+subject.assignment(desk,discovery=True)
            schema=subject.survey_schema(schema,body)
        survey=case.ask('discover editorial changes',task,body,schema)
        case.keep('delivery'+str(index)+'.survey',survey)
        remaining=16
        delivered=[]
        # Reserve the full independent research, comparison and audit allowance
        # for every selected subject before offering discretionary follow-ups.
        inspections=survey['inspections'][:limits['topics']]
        total=sum(len(r['pages']) for row in inspections for r in row['open'])
        spare_views=80-5*total
        spare_turns=6*(len(group)-len(inspections))
        for num,row in enumerate(survey['inspections'],1):
            topic=row['topic'].strip()
            ident=study.identity(topic)
            pairs,errors=browser.validate(row['open'],set(browser.docs),dict(limits,pages=remaining))
            if prior and not any(case.inv.docs[browser.docs[k]]['sha'] in group for k,n in pairs):
                errors.append('No changed original selected')
            if not pairs or errors or not topic or len(topic)>180 or num>limits['topics'] or ident in results:
                issues.append(dict(delivery=index,request=row,reason=errors or ['Repeated, missing or over-budget topic']))
                continue
            near,gaps=row['near'],[]
            tag='s'+str(count+1)
            if complete and row.get('follow'):
                before=len(pairs)
                room=max(0,min(16-total,(spare_views-before)//5))
                pairs,near,gaps=subject.plan_more(case,tag,row,browser,body,pairs,
                                                 room,spare_turns>0,spare_views)
                if room and spare_turns and subject.remaining_files(row,browser,pairs[:before]):
                    spare_turns-=1
                    total+=len(pairs)-before
                    spare_views-=before+5*(len(pairs)-before)
            remaining-=len(pairs)
            selected=[dict(doc=k,physical=n,sha=case.inv.docs[browser.docs[k]]['sha']) for k,n in pairs]
            seen.update(p['sha'] for p in selected if p['sha'] in group)
            count+=1
            selection=dict(pages=selected,near=sorted(set(near)),gaps=gaps)
            brief=current
            if complete:
                # The survey chooses what to investigate. Only product types pass into
                # both independent readings, never its answer or expected source facts.
                focus=sorted(set(row['focus'])|set(desk.get('focus',())))
                selection['focus']=focus
                brief=dict(current,focus=focus)
            if row.get('consult'):
                selection['consult']=sorted(set(row['consult']))
            if prior:
                selection['earlier']=sorted({p['doc'] for p in selected if p['sha'] in prior})
            case.keep(tag+'.selection',selection)
            checked,content,route,gaps=incremental.investigate(case,tag,topic,selection,brief)
            gaps=selection['gaps']+gaps
            case.keep(tag+'.hebrew',dict(checked=checked,gaps=gaps))
            value=study.checkpoint(case,tag,dict(id=ident,topic=topic,language='he',
                selection=selection,checked=checked,content=content,routing=route,holds=gaps,
                state='requires_source_review' if content else 'retained_pending_review'))
            final,state=verify_content(case,tag,value) if content else (None,'no_proposal')
            if state!='validation_incomplete':
                results[ident]=value
            else:
                issues.append(dict(delivery=index,request=row,reason=[state]))
            item=dict(tag=tag,subject=ident,documents=sorted({v['sha']for v in selected}),
                      state=state,review=digest(final))
            delivered.append(item)
            remember(directory,final,route)
        log=dict(number=index,documents=group,inspected=sorted(seen.intersection(group)),
                 topics=delivered,unassigned=sorted(set(group)-seen))
        case.keep('delivery'+str(index),log)
        delivery_log.append(log)
    pending=sorted(set(desk['documents'])-set(desk.get('references',[]))-seen)
    case.keep('pending',dict(holds=issues,unassigned=pending))
    revision=case.keep('candidate',results)
    result=dict(job=case.job,phase='editorial discovery',before=desk['parent'],revision=revision,
        topics=count,authored=sum(bool(v['content']) for v in results.values()),deliveries=delivery_log,
        unassigned=pending,state='validation_incomplete' if any(x['state']=='validation_incomplete'
            for d in delivery_log for x in d['topics']) else 'private_review',
        assignments=case.seq,tokens=case.tokens,publication=False,decision_admission=False,mode='private')
    case.keep('receipt',result)
    return result
