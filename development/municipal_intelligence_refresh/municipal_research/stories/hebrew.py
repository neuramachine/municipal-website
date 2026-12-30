"""Private Hebrew investigation. Two blind source-to-story drafts, then differences only.
The result is provisional until the separate visual audit of the resident copy.
"""
from . import editorial, packet
from .. import evidence
from ..contracts import STR, array, choice, digest, encode, obj, require

TASK = """Investigate the subject as a municipal researcher writing for residents. Read the
original pages directly in Hebrew. Do not translate. Decide what to investigate and connect.
Page keys refer to physical images, file IDs distinguish documents. The topic is a lead only.
An optional frame [full width,height,x,y] means only blank white margins were removed.
The pages are a selection, not the entire archive. Check continuations, headings and conflicting
identifiers or dates. Distinguish discussion, funding, commitment, vote, award, implementation
and evidence of delivery. Preserve each distinct action, terms, parties, quantities, units,
unit prices versus totals, vote count, reasons, conditions and objections. Never infer a year from a file number or
today's service from a tender. Qualify gaps, contradictions and absence claims. Keep supported
actions when a detail is uncertain. Separate similar projects, also within joint approvals.
Write concise, natural Hebrew for all content. Give title, short search aliases and cards:
status (latest supported position with limits), context (affected people and significance),
milestone (each distinct dated or explicitly undated development in chronological order, including
non-votes), connection (explain links and limits across documents), answer (2–4 useful resident
questions with direct answers), council (specific unanswered questions and evidence to request).
A specification is not evidence of performance. Group related provisions. Include a card only
if it advances this subject. Leave unrelated business from the same source out of the story.
Where a similar record risks confusion, explain the distinction once, without giving it a milestone.
Keep each heading and body self-contained. Avoid repeating long explanations across cards.
Use no internal IDs in resident copy. For each card cite every
necessary page, including applicable dates, headings, qualifications and links. For each citation
give a short literal Hebrew quote from that page, separate omissions with …, never paraphrase in
a quote. Preserve decisive words, names, quantities and negation. No personal details.
Each milestone cites one file. A connection must cite at least two different files.
Use context or an answer for relationships within a single document. Use ISO YYYY-MM-DD,
YYYY-MM, YYYY or empty for a milestone's established date, and its precise role in Hebrew.
Leave date and role empty if unknown or inapplicable. The opening page for an answer or milestone
must be the cited page most directly supporting it. Otherwise use an empty opening.
Report source limitations and unresolved matters in reason. Omit ungrounded claims."""

UPDATE = """Assess whether the incoming original images add or change information for this topic,
including corrections, earlier developments or qualifications. The Q handles are prior Hebrew
excerpts, each tied to an earlier original. Prior excerpts are not a complete history. For Q
citations use an empty quote to cite the entire saved excerpt, without changing its content.
If there is new evidence, compose the updated story using both sets. Preserve prior developments.
If the new material only repeats existing information or remains uncertain, report the reason
and return no cards. Do not infer an update from a similar name, a header or a bare date."""

RESOLVE = """Resolve differences between two independent readings using the actual Hebrew images.
Compare propositions, evidence, omissions, chronology and grouping. Never decide by vote.
Unchanged matches are already retained. For each remaining supported item list the IDs considered
in compared, with the evidence-based explanation in basis. To retain an intact card, use take with
one of those IDs. Prefer this wherever possible. Otherwise use revised with a complete corrected
card, including all its literal citations. Check every quoted word against the cited image,
including numbers. Correct wrong roles, overstatements, missing context and unsupported dates.
Preserve all distinct supported historical actions, including findings missed by one researcher,
after checking the page yourself. Do not repeat a card just because it was phrased differently.
Give an ordered set of resolved cards. Explain omissions and remaining doubts in reason."""

KINDS=('status','milestone','connection','answer','council','context','decision')


def schema(pages, claims=None, *, kinds=KINDS):
    card=obj(kind=choice(*kinds),heading=STR,body=STR,date=STR,role=STR,
             support=array(obj(page=choice(*pages),quote=STR)),opening=choice('',*pages))
    if claims:
        ref=choice(*claims)
        card=dict(anyOf=[obj(take=ref,compared=array(ref),basis=STR),
                         obj(revised=card,compared=array(ref),basis=STR)])
    extra=dict(change=choice('new evidence','no material change','uncertain')) if any(k.startswith('Q')for k in pages) else {}
    return obj(title=STR,aliases=array(STR),cards=array(card),reason=STR,**extra)


def problems(card, refs):
    used={x['page'] for x in card['support']}
    errors=editorial.backed(dict(card,key='source',support=list(used)),refs,None)
    if any(not x['quote'].strip() for x in card['support']):
        errors.append('Missing literal quotation')
    if card['kind'] in ('answer','milestone') and card['opening'] not in used:
        errors.append('Open a cited page that directly supports the claim')
    if card['kind']=='connection' and len({refs[k]['sha'] for k in used if k in refs})<2:
        errors.append('Missing second original')
    return errors


def reconcile(case, tag, topic, media, refs, pages, first, second):
    """Never infer semantic equivalence from similarity. Exact matches can be reused."""
    papers={side+str(i):v for side,draft in [('A',first),('B',second)]
            for i,v in enumerate(draft['cards'],1)}
    previous={k:v['excerpt']for k,v in pages.items() if 'excerpt' in v}
    def expand(card):
        return dict(card,support=[dict(r,quote=previous[r['page']]) if r['page'] in previous
                                  and not r['quote'] else r for r in card['support']])
    errors={k:v for k,x in papers.items()if (v:=problems(expand(x),refs))}
    agreed=[]
    pending=dict(papers)
    for k,v in papers.items():
        if k.startswith('B') or k in errors:
            continue
        peer=next((j for j,x in pending.items()if j.startswith('B') and x==v),None)
        if peer:
            agreed.append(dict(take=k,compared=[k,peer],basis='קריאות עצמאיות זהות'))
            del pending[k],pending[peer]
    if (not pending and first['title']==second['title'] and first['aliases']==second['aliases']
            and first.get('change')==second.get('change')):
        final=dict(first,cards=agreed,reason=' / '.join(dict.fromkeys([first['reason'],second['reason']])))
    elif papers:
        # A difference concerning only the title still requires independent resolution.
        if not pending:
            pending=papers
            agreed=[]
        used={s['page'] for x in pending.values() for s in x['support']}
        if previous or not used or first['title']!=second['title'] or first['aliases']!=second['aliases']:
            used=set(pages)
        selected={k:v for k,v in pages.items() if k in used}
        body=dict(subject=topic,pages=selected,proposals=pending,corrections=errors,
                  retained=[papers[r['take']]['heading']for r in agreed],
                  readings=[{k:d[k] for k in ('title','aliases','reason','change') if k in d}for d in (first,second)])
        task=TASK+' '+RESOLVE+(' '+UPDATE if previous else '')
        if case.scope.get('evidence_view')=='lossless':
            body['proposals']=packet.proposals(pending)
            task+=' Input support uses [page,quote] pairs. Omitted dates, roles or opening pages are empty. Return complete objects for revisions.'
        if len(encode(body))+len(task)+900>case.limits['characters']:
            return {},{},['Combined proposals exceed adjudication budget']
        final=case.ask('Hebrew adjudication',task,body,schema(selected,pending),
                       {k:media[k]for k in selected if k in media})
        final=dict(final,cards=agreed+final['cards'])
    else:
        return {},{},[first['reason'],second['reason']]
    revision=case.keep(tag+'.resolution',dict(readings=[digest(first),digest(second)],decision=final,refs=refs))
    if previous:
        if final['change']!='new evidence':
            return {},{},[final['change'],final['reason']]
        original_papers={k:expand(v)for k,v in papers.items()}
        expanded=[dict(r,revised=expand(r['revised'])) if 'revised' in r else r for r in final['cards']]
        valid,copy,holds=assemble(dict(final,cards=expanded),original_papers,refs,revision,previous)
        if not any(p['sha'] in {refs[k]['sha']for k in media} for v in valid.values() for p in v['pages']):
            return {},{},holds+['No cited incoming evidence']
        return valid,copy,holds
    return assemble(final,papers,refs,revision)


def assemble(final, papers, refs, revision, previous=None):
    checked,cards,holds,seen={},[],[],set()
    for r in final['cards']:
        ids=r['compared']
        if (not ids or not set(ids)<=papers.keys() or not r['basis'].strip()
                or ('take' in r and r['take'] not in ids)):
            holds.append(dict(row=r,reason='Missing independent review trace'))
            continue
        v=papers[r['take']] if 'take' in r else r['revised']
        issues=problems(v,refs)
        if previous and any(s['page'] in previous and s['quote']!=previous[s['page']] for s in v['support']):
            issues.append('Changed prior evidence')
        if issues:
            holds.append(dict(row=r,reason=issues))
            continue
        if digest(v) in seen:
            continue
        seen.add(digest(v))
        keys=[]
        for s in v['support']:
            page=refs[s['page']]
            quote=s['quote'].strip()
            key='h'+digest([page,quote])[:16]
            checked[key]=dict(original=quote,language='he',limits='',pages=[page],review=revision)
            keys.append(key)
        card=dict(v,key=digest(v)[:16],support=list(dict.fromkeys(keys)),review=revision,
                  basis=r['basis'],compared=ids)
        card.pop('opening')
        if v['kind'] in ('milestone','answer'):
            p=refs[v['opening']]
            card['opening']='o'+p['sha'][:9]+'p'+str(p['physical'])
        cards.append(card)
    if not cards or not final['title'].strip():
        return {},{},holds+[final['reason']]
    return checked,dict(final,cards=cards),holds


def originals(case, selection):
    refs,media,pages={},{},{}
    require(len(selection)<=case.limits['images'],'Selected originals exceed the signed image limit')
    for i,p in enumerate(selection,1):
        h,n=p['sha'],p['physical']
        key='P'+str(i)
        doc=case.inv.handles[h]
        src=case.inv.docs[doc]
        require(p['doc']=='d'+h[:7] and src['sha']==h and n in case.inv.state[doc]['allowed'],
                'Unknown physical original')
        case.active.add(h)
        frame,proof=evidence.render(case.root,src,n,*evidence.PROCESS)
        refs[key]=dict(proof,grant=src['grant'])
        pages[key]=dict(file=p['doc'],physical=n,total=case.inv.state[doc]['total'])
        if case.scope.get('evidence_view')=='lossless':
            frame,offset=packet.margins(frame)
            if offset:
                pages[key]['frame']=offset
        media[key]=frame
    return refs,media,pages


def investigate(case, topic, selection, tag, prior=None):
    refs,media,pages=originals(case,selection)
    if not pages:
        return {},{},['No original pages selected']
    for i,(old,entry) in enumerate((prior or {}).items(),1):
        require(entry.get('language')=='he' and len(entry['pages'])==1,'Incompatible prior reading')
        p=entry['pages'][0]
        src=case.inv.docs[case.inv.handles[p['sha']]]
        case.active.add(p['sha'])
        require(src['grant']==p['grant'] and old=='h'+digest([p,entry['original']])[:16],
                'Prior excerpt or grant changed')
        key='Q'+str(i)
        refs[key]=p
        pages[key]=dict(file='d'+p['sha'][:7],physical=p['physical'],excerpt=entry['original'])
    body=dict(subject=topic,pages=pages)
    shape=schema(pages)
    task=TASK+(' '+UPDATE if prior else '')
    if len(encode(body))+len(task)+900>case.limits['characters']:
        return {},{},['Evidence exceeds update budget']
    first=case.ask('Hebrew investigator',task,body,shape,media)
    case.keep(tag+'.draft',first)
    second=case.ask('Hebrew investigator',task,body,shape,media)
    case.keep(tag+'.independent',second)
    return reconcile(case,tag,topic,media,refs,pages,first,second)


def refine(case,browser,topic,selected,checkpoint):
    """A navigation preview is not a commitment to send images or a verified reading."""
    from .discovery import PICK
    from .followup import notebook
    first=selected['pages'][:checkpoint['count']]
    library,_,_=notebook(browser,dict(inspected=first,checked={},gaps=[],leads=checkpoint['leads']))
    current=[(p['doc'],p['physical']) for p in selected['pages']]
    body=dict(subject=topic,notebook=library,provisional=current,
              limits={k:case.limits[k] for k in ('documents','pages')})
    task="""Choose the final pages for independent image review. Extracts are navigation clues
only, sometimes just the beginning and end of a page. No images have been sent. Retain every
provisional page by default. List only additions in open and only deliberate removals in drop.
You can drop a previewed page. Preserve distinct developments with enough evidence of dates,
scope, terms and outcomes. Check continuations and avoid unrelated or redundant pages.
Explain replacements, omissions and any unresolved gaps in reason. No need to fill the quota."""
    room=case.limits['characters']-len(encode(body))-len(task)-1000
    width=min(1600,max(0,room//len(first)-100))
    body['previews']=[]
    for p in first:
        text=browser.inv.text[browser.docs[p['doc']]].get(p['physical'],'')
        if len(text)>width:
            part=max(0,(width-3)//2)
            text=text[:part]+' … '+text[-part:] if part else ''
        body['previews'].append(dict(doc=p['doc'],physical=p['physical'],text=text))
    if len(encode(body))+len(task)+900>case.limits['characters']:
        selected['gaps'].append('Preview exceeds budget, retained the current selection')
        return
    changes=case.ask('supporting context',task,body,obj(open=array(PICK),drop=array(PICK),reason=STR))
    removed={(x['doc'],n) for x in changes['drop'] for n in x['pages']}
    kept=[dict(doc=k,pages=[n])for k,n in current if (k,n) not in removed]
    pairs,errors=browser.validate(kept+changes['open'],{v['doc'] for v in library},case.limits)
    if removed and (not removed.issubset(current) or removed.intersection(pairs) or not changes['reason'].strip()):
        errors.append('Unclear or conflicting page removal')
    selected['plan']+=' / '+changes['reason']
    if errors:
        selected['gaps'].extend(errors)
        # Keep all previous selections when a proposed replacement is invalid.
        original=[dict(doc=k,pages=[n])for k,n in current]
        pairs,_=browser.validate(original+changes['open'],{v['doc'] for v in library},case.limits)
    selected['pages']=[dict(doc=k,physical=n,sha=browser.inv.docs[browser.docs[k]]['sha'])for k,n in pairs]


def select(case, browser, topic, leads):
    if case.scope.get('matched_pages'):
        # A signed, separately identified cost comparison, never a discovery result.
        raw=case.scope['matched_pages'][topic]
        pairs,errors=browser.validate(raw,set(browser.docs),case.limits)
        require(not errors and len(pairs)==sum(len(d['pages'])for d in raw) and pairs,
                'Invalid matched page inventory')
        return dict(pages=[dict(doc=k,physical=n,sha=case.inv.docs[browser.docs[k]]['sha'])
                           for k,n in pairs],gaps=[],plan='Matched source comparison')
    selected=browser.choose(case,topic,leads,adaptive=True)
    interim=selected.pop('checkpoint',None)
    if interim:
        refine(case,browser,topic,selected,interim)
    return selected


def story(case,browser,topic,tag,leads=()):
    from .study import checkpoint, identity
    selection=select(case,browser,topic,leads)
    case.keep(tag+'.selection',selection)
    checked,content,holds=investigate(case,topic,selection['pages'],tag)
    case.keep(tag+'.hebrew',dict(checked=checked,gaps=holds))
    return checkpoint(case,tag,dict(id=identity(topic),topic=topic,language='he',selection=selection,
        checked=checked,content=content,routing={},holds=holds,
        state='requires_source_review' if content else 'incomplete'))
