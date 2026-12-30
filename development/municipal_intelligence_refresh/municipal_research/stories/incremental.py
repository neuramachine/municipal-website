"""Discover private editorial changes on an enrolled subset. No benchmark, publication or register writes."""
from . import findings, hebrew, packet, sources, study, subject
from .discovery import Browser, PICK
from ..contracts import STR, array, choice, digest, encode, obj, require


SURVEY = """You are the assignment editor. Discover material updates across the changed documents.
Use native Hebrew only for navigation. Text can be garbled or reordered. Publisher labels and
classification are clues. Only the selected original images will count as evidence. Nothing in
the project directory is a source. Each entry has a T handle and an existing Reader title.
Use the full directory. In near include any plausible existing projects for comparison, even
when the title uses a different name. Group related documents when useful. Check specific
identifiers, other events in the same document, table answers, context and dates. Identify
potential original subjects even without decisions. Earlier information can be important.
For each investigation give a short, unique, NEUTRAL Hebrew topic, near handles and the exact
document and physical pages to inspect. Use the strongest relevant pages including necessary
context and continuations. Avoid redundant pages. Stay within the TOTAL stated topic and page
budgets. Explain your selections, unassigned documents, possible text gaps and limits in reason.
Make no findings. Your reasoning will not be shown to the two independent investigators."""

EARLIER = """ Files in earlier are available original references, not new arrivals.
For a potential change, decide which earlier source pages to open alongside the incoming
record. Look for the exact scope, earlier terms, changes, qualifications and conflicting
details that matter to residents. Choose pages from both sides when needed, including any
relevant continuation. Each investigation must involve at least one incoming document.
An earlier delivery may describe a later event. The order of arrival is not evidence."""

FRAME = """Independently decide what, if anything, this evidence changes for residents.
Read the original images directly in Hebrew. Do not translate. The subject is a lead only.
Optional frame [full width,height,x,y] indicates trimmed exterior blank margins. Page handles
refer to physical images, file labels distinguish documents. Inspect necessary context, headings,
continuations, obligations versus performance, proposals versus votes, figures and uncertainty.
Existing T projects, their E event and Q question handles and their text are navigation context
for placement and avoiding duplicates ONLY. They can be partial. Never cite them or trust them
as proof. Verify every new assertion solely on the original Hebrew images. Check the identity of
the matter independently. Compare precise identifiers, entities, scope and date roles. Do not merge
unrelated matters on a similar name. Distinguish dates of actions from document dates, deadlines
and effective periods. Never substitute the date a file arrived. Explain any uncertain association.
Choose one action. For extend identify the matching target T and any directly related E or Q anchors.
This includes earlier or undated new details. For correct identify the target T and the specific
anchor(s) contradicted by the original. Express the supported correction, never silently erase history.
For new use an empty target and no anchors. Prefer the right existing topic. Use unchanged if already
covered, unrelated for an irrelevant source, uncertain when identity or support is inadequate.
For these last three return no cards. Each anchor is a local E or Q handle in the chosen target.
"""
DELTA = """Write only the DELTA, not an entire replacement. Give each new development as a concise milestone
and, when supported, one or two useful new resident questions and answers. Add context, status,
connections or a council question only where distinctive and relevant. Do not restate other cards.
Do not repeat old claims or questions. No quota. """
EVIDENCE = """Include exact brief literal Hebrew evidence on
each card and all qualifications. A question or requested term is not the official answer.
Give a self-contained factual title, short search aliases and concise natural Hebrew for residents.
No personal details or internal handles in copy. Write an answer as a question heading and a
direct answer in the body. Each milestone cites one file. A connection needs two distinct files.
Use short verbatim Hebrew excerpts, one per support entry. Repeat a page for separate excerpts. Include dates,
qualifications and decisive context. For an answer or milestone the opening is the cited image
that shows the principal evidence. Otherwise use empty. Give a milestone date in ISO YYYY-MM-DD,
YYYY-MM or YYYY and its role in Hebrew. Leave date and role empty if unknown or inapplicable.
Keep your reason brief and explain material differences, omissions and uncertainties."""
DRAFT=FRAME+DELTA+EVIDENCE

ALIGN = """Compare two independent Hebrew proposals by meaning, without deciding contested facts.
Find the cards that agree in substance, even when phrasing, punctuation, titles, ordering or
grouping differ. For each agreement choose the clearest intact card ID as take, list both sides'
corresponding IDs in compared and give a short basis. A card may be supported by several others.
Only take claims completely supported by the other reading, including dates, units, caveats,
identity and scope. Do not infer facts from old copy. Unmatched substantive facts, contradictions,
uncertain key evidence, needed repairs and material omissions require a visual check. List those
IDs in disputed and any necessary additional page handles in context. All remaining IDs will also
go to visual review. Do not rewrite text or dismiss a difference by vote. Return no other decisions."""

RESOLVE = """Independently resolve only the pending differences using the supplied original images.
Read each relevant original including adjacent explanations and answer columns. Do not vote.
Do not repeat the settled headings. No need to reproduce settled cards. For each supported
difference give compared IDs, a brief basis and either take an intact ID or supply a complete
revised card. Omit unresolved parts and unsupported claims. Correct citation errors. Preserve
supported omissions, uncertainty and unknown dates. Input support is [page,quote]. Missing optional
text is empty. Choose the editorial action and anchor handles; keep a previously settled placement
unless it is unsupported, in which case withhold it. Explain holds. Existing text is not proof."""

ACTIONS=('new','extend','correct','unchanged','unrelated','uncertain')
EDIT=('new','extend','correct')


def navigation(case,browser,desk,*,earlier=()):
    """One bounded text survey. Show all eligible titles and a preview of every changed page."""
    docs=sorted(browser.docs)
    fields={k:row['title'] for k,row in desk['subjects'].items()}
    entries={}
    for k in docs:
        doc=browser.docs[k]
        change=desk['documents'][case.inv.docs[doc]['sha']]
        entries[k]=dict(listing=browser.listing[k],change=change['kind'],
                        metadata=change['classification'],pages={})
    pages=sum(len(case.inv.text[browser.docs[k]]) for k in docs)
    limits={k:case.limits[k] for k in ('pages','topics','documents')}
    body=dict(directory=fields,documents=entries,limits=limits)
    if desk.get('related'):
        body['related']=desk['related']
    if earlier:
        body['earlier']=[k for k in docs if case.inv.docs[browser.docs[k]]['sha'] in earlier]
    space=len(subject.SURVEY+subject.assignment(desk,discovery=True)) if desk.get('subject_research') else 0
    room=case.limits['characters']-len(encode(body))-len(SURVEY)-(len(EARLIER) if earlier else 0)-space-1600
    width=room//max(1,pages)-30
    require(width>=80,'Select a smaller document batch to preserve native navigation')
    prior_width=width
    optional=set(body.get('earlier',())) if desk.get('reference_delivery') and desk.get('subject_research') else set()
    if optional:
        # Reserve full attention for incoming material. Keep a search excerpt
        # and every page handle for each earlier lead, including untitled ones.
        older=sum(len(case.inv.text[browser.docs[k]]) for k in optional)
        incoming=sum(len(s) for k in docs if k not in optional for s in case.inv.text[browser.docs[k]].values())
        prior_width=min(width,max(216,incoming//max(1,older)))
        width=(room-30*pages-prior_width*older)//max(1,pages-older)
    for k in docs:
        size=prior_width if k in optional else width
        for n,raw in sorted(case.inv.text[browser.docs[k]].items()):
            if len(raw)>size:
                raw=raw[:size//2]+' … '+raw[-size//2:]
            entries[k]['pages'][str(n)]=raw
    shape=obj(inspections=array(obj(topic=STR,near=array(choice(*fields)),open=array(PICK))),reason=STR)
    return body,shape


def context(directory,handles,changed):
    """Prior copy and links are a bounded index. No hidden answer keys or prior reviewer verdicts."""
    groups={}
    for k in sorted(set(handles)):
        x=directory[k]
        events={a:[v['date'],v['title'],v['text'],changed.get(v['sha'],''),v['pages']]
                for a,v in x['events'].items()}
        questions={a:[v['title'],v['text']] for a,v in x['questions'].items()}
        groups[k]=dict(title=x['title'],events=events,questions=questions)
    for field in ('questions','events'):
        if len(encode(groups))>9500:
            for row in groups.values():
                for v in row[field].values():
                    v[1 if field=='questions' else 2]='…'
    return groups


def shape(pages,groups,claims=None,*,complete=False):
    common=hebrew.schema(pages,claims,kinds=subject.KINDS if complete else hebrew.KINDS)['properties']
    return obj(**common,action=choice(*ACTIONS),target=choice('',*groups),anchors=array(STR))


def placement(row,groups):
    """Check only the references the agent chose. No rules about topic words, chronology or numbers."""
    target=row['target']
    anchors=sorted(set(row['anchors']))
    action=row['action']
    if target and target not in groups:
        return None
    if action in ('extend','correct') and not target or action=='new' and target:
        return None
    if action=='correct' and not anchors:
        return None
    record=groups.get(target,{})
    items=record.get('events',{})|record.get('questions',{})
    if not set(anchors)<=items.keys() or not row['reason'].strip():
        return None
    return dict(action=action,target=record.get('id',''),anchors=[items[k]['id']for k in anchors])


def classify(case,tag,topic,refs,first,second,*,complete=False,focus=()):
    """An independent comparison aligns meanings. It cannot validate new assertions or repair text."""
    papers={a+str(i):v for a,d in [('A',first),('B',second)] for i,v in enumerate(d['cards'],1)}
    errors={k:e for k,v in papers.items() if (e:=hebrew.problems(v,refs))}
    facts=findings.proposals(first,second)
    errors.update({k:e for k,v in facts.items() if (e:=findings.problems(v,refs))})
    papers.update(facts)
    if not papers:
        return papers,[],{},errors,[],None
    handle=choice(*papers)
    spec=obj(agreed=array(obj(take=handle,compared=array(handle),basis=STR)),
             disputed=array(handle),context=array(choice(*refs)),reason=STR)
    body=dict(subject=topic,proposals=packet.proposals(papers),errors=errors)
    task=ALIGN+(findings.ALIGN if facts else '')+(subject.ALIGN if complete else '')
    if focus:
        task+=' Include omissions affecting the requested specialist subjects: '+', '.join(focus)+'.'
    if len(encode(body))+len(task)+900>case.limits['characters']:
        return papers,[],papers,errors,[],None
    match=case.ask('compare independent meaning',task,body,spec)
    case.keep(tag+'.alignment',match)
    disputed=set(match['disputed'])|set(errors)
    agreed=[]
    for row in match['agreed']:
        ids=set(row['compared'])
        if complete and len({papers[k].get('kind') for k in ids if k in papers})>1:
            continue
        if (ids<=papers.keys() and row['take'] in ids and {k[0] for k in ids}=={'A','B'}
                and not ids&disputed and row['basis'].strip()
                and (ids.isdisjoint(facts) or ids<=facts.keys() and findings.corroborated(row,facts))):
            agreed.append(row)
    settled={k for r in agreed for k in r['compared']}
    pending={k:v for k,v in papers.items() if k not in settled}
    return papers,agreed,pending,errors,match['context'],match['reason'] if complete else None


def investigate(case,tag,topic,selection,desk):
    refs,media,pages=hebrew.originals(case,selection['pages'])
    changed={v['sha']:v['doc']for v in selection['pages']}
    subjects={k:desk['subjects'][k] for k in selection['near']}
    prior=context(subjects,selection['near'],changed)
    body=dict(subject=topic,pages=pages,existing=prior,
              legend='Events [date,title,text,file if inspected,pages]. Questions [title,text]. … means omitted.')
    complete=desk.get('subject_research')==1
    spec=shape(pages,prior,complete=complete)
    # The two readings use different isolated sessions and identical original evidence.
    task=DRAFT
    if complete:
        task=FRAME+subject.assignment(desk)+' '+subject.WRITE+' '+EVIDENCE
        body['navigation_only']=subject.background(desk,selection['near'])
        if selection.get('consult'):
            body['specialist_directory']={k:desk['related'][k] for k in selection['consult']}
            task+=' Specialist titles and links are navigation only. Never use them as evidence.'
    knowledge=desk.get('knowledge')==1
    if knowledge:
        spec=obj(**spec['properties'],findings=findings.schema(pages))
        task+=findings.DRAFT
    if selection.get('earlier'):
        body['earlier']=selection['earlier']
        task+=""" Files in earlier were already available. Compare the actual pages of those and
the incoming records. A link or similarity alone does not establish supersession. Preserve
what each source establishes, what changed, what remained and what cannot be determined.
Use a connection with citations to both files for supported cross-document conclusions."""
    if len(encode(body))+len(task)+900>case.limits['characters']:
        return {},{},{},['Context exceeds budget']
    one=case.ask('independent update',task,body,spec,media)
    case.keep(tag+'.draft',one)
    two=case.ask('independent update',task,body,spec,media)
    case.keep(tag+'.independent',two)
    a,b=(placement(x,subjects) for x in (one,two))
    dispute=not a or not b or (a['action'],a['target'])!=(b['action'],b['target'])
    if not dispute and a['action']=='correct' and a['anchors']!=b['anchors']:
        dispute=True
    if not dispute and a['action'] not in EDIT and not knowledge:
        return {},{},a,[one['reason'],two['reason']]
    papers,agreed,pending,errors,extra,note=classify(case,tag,topic,refs,one,two,complete=complete,
                                                    focus=desk.get('focus',()))
    if not papers:
        return {},{},dict(action='uncertain') if dispute else a,[one['reason'],two['reason']]
    facts=findings.proposals(one,two)
    settled=[r for r in agreed if r['take'] in facts]
    agreed=[r for r in agreed if r['take'] not in facts]
    outstanding={k:v for k,v in pending.items() if k in facts}
    cards={k:v for k,v in pending.items() if k not in facts}
    papers={k:v for k,v in papers.items() if k not in facts}
    def preserve(answer):
        if knowledge:
            result=findings.assemble(facts,refs,settled,outstanding,answer.get('rulings',[]),
                                     answer.get('reason',''))
            case.keep(tag+'.knowledge',result)
    route=a
    if not dispute:
        route=dict(a,anchors=sorted(set(a['anchors'])&set(b['anchors'])))
    final=dict(one,cards=agreed)
    final.pop('findings',None)
    if pending or dispute:
        used={s['page'] for v in pending.values() for s in v['support']}|set(extra)
        if dispute or not used:
            used=set(pages)
        chosen={k:v for k,v in pages.items()if k in used}
        readings=[{k:v for k,v in x.items() if k not in ('cards','findings')} for x in (one,two)]
        review=dict(body,pages=chosen,readings=readings,proposals=packet.proposals(pending),
                    settled=[papers[r['take']]['heading'] for r in agreed],errors=errors)
        instructions=task+' '+RESOLVE
        if not cards:
            # Disputed placement only. No authority to generate another set of claims.
            schema=obj(action=choice(*ACTIONS),target=choice('',*prior),anchors=array(STR),reason=STR)
        else:
            schema=shape(chosen,prior,cards,complete=complete)
        if outstanding:
            schema=obj(**schema['properties'],rulings=findings.schema(chosen,outstanding))
            instructions+=findings.RESOLVE
        if note and cards:
            # Relay only a research question, never evidence. An optional note must
            # not crowd original images or an independent review out of the budget.
            proposed=dict(review,comparison_note=note)
            if len(encode(proposed))+len(instructions)+len(subject.REASSESS)+900<=case.limits['characters']:
                review=proposed
                instructions+=subject.REASSESS
        if len(encode(review))+len(instructions)+900>case.limits['characters']:
            preserve(dict(reason='Disagreement packet exceeds budget'))
            return {},{},{},['Disagreement packet exceeds budget']
        judged=case.ask('visual update adjudication',instructions,review,schema,
                        {k:media[k]for k in chosen})
        case.keep(tag+'.differences',judged)
        preserve(judged)
        decision=placement(judged,subjects)
        if dispute:
            route=decision
        elif not decision or (route['action'],route['target'])!=(decision['action'],decision['target']):
            return {},{},{},['Unresolved placement after adjudication',judged['reason']]
        final=dict(final,**{k:v for k,v in judged.items() if k!='rulings'})
        final['cards']=agreed+judged.get('cards',[])
    else:
        preserve({})
    if route and route['action']=='extend':
        final['anchors']=[k for k,v in (subjects[final['target']]['events']|subjects[final['target']]['questions']).items()
                          if v['id'] in route['anchors']]
    if not route or route['action'] not in EDIT:
        return {},{},route or dict(action='uncertain'),[final['reason']]
    revision=case.keep(tag+'.resolution',dict(readings=[digest(one),digest(two)],decision=final,
                                                placement=route,refs=refs))
    checked,content,holds=hebrew.assemble(final,papers,refs,revision)
    return checked,content,dict(route,revision=revision),holds


def execute(case):
    desk=sources.read(sources.private(case.root/'desk.json'))
    require(case.scope['phase']=='discovery' and not case.scope['arrivals'] and not case.scope['parent']
            and digest(desk)==case.scope['desk'] and desk['parent']==case.scope['edition']
            and set(desk['documents'])==case.inv.handles.keys(),'Unbound discovery material')
    browser=Browser(case.inv)
    case.active.update(case.inv.handles)
    body,schema=navigation(case,browser,desk)
    survey=case.ask('discover editorial changes',SURVEY,body,schema)
    case.keep('survey',survey)
    results,held,seen={},[],set()
    left=case.limits['pages']
    for i,row in enumerate(survey['inspections'],1):
        subject=row['topic'].strip()
        ident=study.identity(subject)
        if not subject or len(subject)>180 or ident in results or i>case.limits['topics']:
            held.append(dict(request=row,reason='Empty, duplicated or over-budget assignment'))
            continue
        pairs,errors=browser.validate(row['open'],set(browser.docs),dict(case.limits,pages=left))
        if not pairs or errors:
            held.append(dict(request=row,reason=errors or ['No supported page selection']))
            continue
        left-=len(pairs)
        pages=[dict(doc=k,physical=n,sha=case.inv.docs[browser.docs[k]]['sha']) for k,n in pairs]
        seen.update(p['sha'] for p in pages)
        tag='s'+str(i)
        selection=dict(pages=pages,near=sorted(set(row['near'])),gaps=[])
        case.keep(tag+'.selection',selection)
        checked,content,route,gaps=investigate(case,tag,subject,selection,desk)
        case.keep(tag+'.hebrew',dict(checked=checked,gaps=gaps))
        results[ident]=study.checkpoint(case,tag,dict(id=ident,topic=subject,language='he',
            selection=selection,checked=checked,content=content,routing=route,holds=gaps,
            state='requires_source_review' if content else 'retained_pending_review'))
    unassigned=sorted(set(desk['documents'])-seen)
    case.keep('pending',dict(holds=held,unassigned=unassigned))
    revision=case.keep('candidate',results)
    result=dict(job=case.job,phase='editorial discovery',before=desk['parent'],revision=revision,
                topics=len(results),authored=sum(bool(v['content'])for v in results.values()),
                unassigned=unassigned,state='validation_incomplete',assignments=case.seq,tokens=case.tokens,
                publication=False,decision_admission=False,mode='private')
    case.keep('receipt',result)
    return result
