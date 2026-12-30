"""Resident updates within the signed, replayable stories worker.

An assignment is shared across all residents. Only the operator knows subscriber
state. Candidate research and independent review run in separate Codex sessions.
"""
from collections import Counter
from contextlib import closing
import sqlite3
from . import discovery, hebrew, reading, sources
from ..contracts import STR, array, choice, digest, encode, obj, require

VIEWS=('issue','story','timeline','decision','commitment','finance','financial_execution','place',
       'participation','fact_check','official','committee','planning','connection','service',
       'directory','comparison','chain','insight','tender')

DISCOVER="""You own the municipal investigation. Choose which pages and documents deserve close
reading. Aim for useful, evidence-bound answers to real residents, including new questions where
prior coverage is weak. Changes may be older history, a corrected version or enrichment of an
existing record. Look for neglected subjects, context, dependencies and contradictions. Include
relevant dates, conditions, continuations and the final outcome. A new classification need not
change any answer. The current catalogue and resident questions are navigation, never proof.
Review every incoming document. Opening a short original in full can establish that it adds
nothing. Leaving it unread leaves it pending. Do not let a reference displace the incoming
original. Use open for the complete desired set, in order. Within the stated room you may ask
for a search in Hebrew. Each query is an AND of literal substrings on a page, offset starts at
zero. Prior picks remain visible. Give a brief selection rationale only. No claims yet."""

SCOPE="""Independently read what a resident needs to know from each selected municipal original.
Translate concise substantive passages on decisions, practical changes, dated actions, eligibility,
finances, public participation, places, projects and qualifications as applicable. For a routine or
duplicate record retain enough of the original to establish its limited scope. Include key context,
not lists of private names. Prioritize one or two short passages per page.
Each checked passage must stand on one original. Keep its pages, compared readings, quotations,
translation and limits on that doc handle. Even if a related file resolves or contradicts it,
retain each side separately. Leave the cross-document comparison to the investigators."""

AUTHOR="""Investigate independently. Use only the checked English evidence for new facts. Treat
the prior catalogue, reader_history and question history as navigation and change context, never
as proof. Distinguish what THIS document leaves open from what nobody knows. Earlier entries
can point to an outcome already reported elsewhere. Do not erase that outcome, present it as
missing everywhere or adopt it as a new fact. Scope limitations explicitly to the cited record.
Check that a project and every search alias refer to the right service even when names overlap.
An archive location alone cannot establish whose actions or failures a document describes.
Show the checked evidence linking it to the authority or leave the local finding pending.
When a benefit or exception depends on eligibility, include what qualifies a person or business.
If brevity requires narrowing the answer, narrow the claim and retain its deciding conditions.
Write natural, concise Hebrew for residents. Protect personal information. Identify what genuinely
deserves a new question, what updates an existing answer, what should stay unchanged and where the
source does not settle the question. A notice is not a decision, a budget is not a payment, and a
past invitation is not a current opportunity. Distinguish meeting, publication, service and deadline
dates. Never assume completed work, a winning bid, today's status or approval by silence. Preserve
unknowns, proposals, dependencies, amounts, units, exclusions and scope. Prefer a material update
over rephrasing. A historical finding can be useful if its period and limits are explicit.

For every incoming doc give one disposition with its reason and supporting passage IDs. Use update
when it contributes to a proposed answer, unchanged for a checked repetition or no useful resident
development, uncertain if evidence is insufficient. Address required questions in the reason.
For each worthwhile development give a project and a concise resident question, direct answer,
what remains unknown (limit), useful next check (action), the documented time and role (when),
the change summary, and support. Use an existing question handle only for the same question.
Use new for a genuinely new question. Match an existing project where accurate, otherwise use new
and supply its name in topic. For new questions notice must be baseline. For an existing question
choose silent for historical or minor detail, inform for a material change to residents, correct
for a supported correction. Never notify for a mere tag change. Provide the reason for that choice.
Indicate only applicable views. A decision is a private referral. For a timeline give a distinct
dated or explicitly undated development. Include exact place handles only when a reviewed feature
is identified by the evidence, never infer boundaries. Select relevant explicit interests, if any.
Use [] when none. Supply the most useful search terms and cite ALL decisive checked passage IDs,
including headings, dates, conditions and exceptions. A connection needs at least two originals.
When comparing records, cite the separate checked passages for each side. Keep conflicts explicit.
Make every sentence, title, relationship and qualifier independently supportable. An unanswered
question can be useful if the answer states precisely what the evidence establishes. Each proposed
answer must depend on an incoming original. Give its practical significance in effect. If timeline
applies, supply event_date as YYYY-MM-DD only for an explicit complete date and explain its role
in role. Otherwise give an empty event_date. For participation give deadline as local YYYY-MM-DD
HH:MM only if explicit and unambiguous, else empty. For a fact check state the claim being tested
in claim, else empty. Do not put internal IDs or source handles in displayed Hebrew. For required
fields without a known answer, state the limitation. Respect the topic limit. Do not fill a quota."""

REFEREE="""You are the responsible editor for these disagreements, unresolved items and omissions.
Neither draft has precedence. Decide what residents can rely on from the checked passages and
physical page images. You can write the final Hebrew yourself. Even both drafts may be mistaken.
Read the relevant originals first. Check the actor, service, dates, figures, scope, exceptions,
every alias and navigation link. Test whether a different project or reading would make the copy
misleading. Cite both sides of a conflict, distinguish their roles and explain its practical limit.
Where a useful conclusion survives a doubtful detail, write the narrower supported answer. Keep
material conditions together. If attribution is uncertain and no local update can be supported,
explain that for the document and avoid a local claim. Do not silently drop useful information.

Account for each supplied alternative ID exactly once in compared. Group competing answers,
omissions and corresponding dispositions as needed. For one complete, accurate row you may
take its exact ID. For a correction use revised with the full final items and/or document rows
for that group. You may merge, split, retarget, remove a false link, correct citations or write
an answer missing from a draft. Leave the other list empty. Do not repeat any already settled rows.
Every document under review needs its own final disposition consistent with the answers. Use
an empty take only to withhold, explaining why. For each judgment list in pages all inspected
physical image IDs including every page of every retained citation. Write the reason in concise
Hebrew explaining what the sources establish without internal IDs or discussion of drafts.
These are the resident writing and evidence requirements for your final copy:
""" + AUTHOR

PROOF="""Independently check the exact proposed Hebrew copy for residents. No earlier decisions
or votes are supplied. Start with the physical originals, then check what the cited English
passages actually support. Look for a plausible way the reader could be misled, including by
a heading, topic, search alias, project placement, date role, missing exception, contradiction,
amount, source scope, notification, instruction or unsupported implication. Earlier website
headings are navigation only. A correct narrower answer need not cover every detail. Uncertainty
is legitimate if clearly scoped. The archive location cannot by itself identify the actor.
Check all material assertions against the attached supporting passages AND the images, including
relevant contrary context elsewhere on the supplied pages. Return a verdict for each supplied
copy ID once. Use supported only for accurate, faithful copy with sufficient citations. Otherwise
use unsupported or unable_to_judge. Give a specific brief reason in Hebrew and all physical image
IDs checked including every cited page. Do not rewrite the answer or treat a draft as evidence."""


def capacity(desk,limits):
    assignment=desk['resident_updates']
    require(desk.get('knowledge')==1 and not set(desk).intersection(
        ('focus','archive_research','subject_research','resident_questions','navigation')) and
        set(assignment)-{'evidence_version'}=={'case','code','as_of','questions','projects','interests','places','changes','reuse'}
        and ('evidence_version' not in assignment or assignment['evidence_version']=='private-v1')
        and assignment['code']==4100 and assignment['case'] and assignment['as_of'] and
        set(assignment['changes'])=={h for group in desk['deliveries'] for h in group} and
        all(set(v['required'])<=assignment['questions'].keys() for v in assignment['changes'].values()),
        'Incomplete resident assignment')
    require(all(not p.get('people') and p['name'] for p in assignment['projects'].values())
            and all(q['project'] in assignment['projects'] and q['revision'] and q['title']
                    for q in assignment['questions'].values()),'Unbound resident context')
    # In the worst case the original readers, translation reviewer, second writer,
    # editor and final proofreader all need the complete set of original images.
    groups=len(desk['deliveries'])
    return dict(limits,turns=max(limits['turns'],9*groups),image_views=96*groups,
                tokens=min(900000,limits['tokens']+130000*groups))


def current(root,desk):
    """Recheck the operator's scope before every turn, including prior active sources."""
    import story_approval
    home=root.parents[2]
    require(home.is_relative_to(story_approval.WORK) and root.parent.parent.name=='jobs'
            and sources.read(sources.private(home/'current.json'))['edition']==desk['prior_edition']
            and sources.read(sources.private(home/'observed.json'))['case']==desk['resident_updates']['case'],
            'Superseded private research request')
    with closing(sqlite3.connect((story_approval.WORK/'updates.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        last=db.execute("""select status,json_extract(result,'$.candidate.manifest')
                           from scans order by id desc limit 1""").fetchone()
    require(last==('complete',desk['parent']),'Reader changed during investigation')
    holds=story_approval.WORK/'content'/'text-holds'
    require(not any((holds/(h+'.json')).exists() for h in desk['documents']),
            'An original has entered visual review')


def directory(brief):
    return dict(as_of=brief['as_of'],projects={k:p['name'] for k,p in brief['projects'].items()},
        questions={k:{a:v[a] for a in ('project','title','answer','limit')} for k,v in brief['questions'].items()},
        interests=brief['interests'],places={k:v['name'] for k,v in brief['places'].items()})


def include_history(packet,brief,handles,limit):
    """Fit requested prior headings into spare space without displacing original evidence."""
    packet.pop('reader_history',None)
    room=min(5000,limit-len(encode(packet))-1000)
    panel={}
    for key in dict.fromkeys(handles):
        entries=brief['projects'].get(key,{}).get('history',[])
        if not entries:
            continue
        item=dict(total=len(entries),entries=[])
        if len(encode({**panel,key:item}))>room:
            break
        panel[key]=item
        for line in entries:
            item['entries'].append(line)
            if len(encode(panel))>room:
                item['entries'].pop()
                break
    if panel:
        packet['reader_history']=panel


def select(case,tag,browser,group,brief,limits,extra):
    handles={'d'+h[:7]:h for h in group}
    current={k:brief['changes'][h] for k,h in handles.items()}
    rows={k:browser.summary(k) for k in browser.docs}
    for k in handles:
        text=browser.inv.text[browser.docs[k]]
        width=min(350,12000//max(1,len(text)))
        if width>=50:
            rows[k]['preview']={str(n):v[:width] for n,v in text.items() if v.strip()}
    body=dict(incoming=current,catalogue=rows,questions={k:v['title'] for k,v in brief['questions'].items()},
              projects={k:v['name'] for k,v in brief['projects'].items()},page_limit=limits['pages'],
              search_rounds=int(extra))
    if len(encode(body))>41000:
        for row in rows.values():
            row.pop('preview',None)
    available=[k for k,p in brief['projects'].items() if p.get('history')]
    schema,task=discovery.CHOICE,DISCOVER
    if available:
        schema=obj(**discovery.CHOICE['properties'],history=array(choice(*available)))
        task+=' In history request the most relevant project handles in priority order, or []. Earlier headings can help distinguish a related project or a later outcome. They are never proof.'
    plan=case.ask('choose original pages',task,body,schema)
    history=plan.get('history',[])
    case.keep(tag+'.survey',plan)
    pairs,errors=browser.validate(plan['open'],set(rows),limits)
    if extra and (plan['searches'] or errors):
        follow=dict(incoming=current,previous=plan['open'],problems=errors,page_limit=limits['pages'],
                    files={k:r['total'] for k,r in rows.items()},search_rounds=0,
                    **browser.panel(plan['searches'],limit=18))
        plan=case.ask('inspect search results',DISCOVER,follow,discovery.CHOICE)
        case.keep(tag+'.selection',plan)
        pairs,errors=browser.validate(plan['open'],set(rows),limits)
    if plan['searches']:
        errors.append('No further searches in this delivery')
    selection=[dict(doc=k,physical=n,sha=browser.inv.docs[browser.docs[k]]['sha']) for k,n in pairs]
    return selection,errors,history


def proposals(d,passages,incoming):
    support=array(choice(*passages))
    def handles(values):
        return array(choice(*values)) if values else array(STR)
    item=obj(project=choice('new',*d['projects']),topic=STR,target=choice('new',*d['questions']),
             question=STR,answer=STR,limit=STR,action=STR,when=STR,change=STR,reason=STR,
             effect=STR,role=STR,event_date=STR,deadline=STR,claim=STR,
             notice=choice('baseline','silent','inform','correct'),views=array(choice(*VIEWS)),
             places=handles(d['places']),interests=handles(d['interests']),aliases=array(STR),support=support)
    return obj(items=array(item),documents=array(obj(doc=choice(*incoming),
               status=choice('update','unchanged','uncertain'),reason=STR,support=support)),reason=STR)


def problem(row,group,brief,checked):
    """Check identifiers, references and scope. Meaning belongs to the reviewers."""
    support=row['support']
    if not row['reason'].strip() or not set(support)<=checked.keys():
        return 'Missing explanation or unknown evidence'
    involved={p['sha'] for k in support for p in checked[k]['pages']}
    if 'doc' in row:
        if row['status']!='uncertain' and row['doc'] not in {'d'+h[:7] for h in involved}:
            return 'Disposition lacks its original'
        return ''
    if not involved.intersection(group):
        return 'No changed evidence'
    if not all(row[k].strip() for k in ('topic','question','answer','limit','action','when','change')):
        return 'Incomplete resident answer'
    if not set(row['places'])<=brief['places'].keys() or not set(row['interests'])<=brief['interests'].keys():
        return 'Unbound navigation'
    if 'connection' in row['views'] and len(involved)<2:
        return 'Missing second source'
    if (row['target']=='new')!=(row['notice']=='baseline'):
        return 'Wrong notification scope'
    if row['target']!='new' and brief['questions'][row['target']]['project']!=row['project']:
        return 'Different project for an existing question'
    return ''


def compare(first,blind):
    """Only byte-equivalent substantive records can skip adjudication."""
    fixed,disputes=[],{}
    for name in ('documents','items'):
        remaining=dict(enumerate(blind[name],1))
        for n,row in enumerate(first[name],1):
            match=next((k for k,v in remaining.items() if v==row),None)
            if match is not None and row.get('status')!='uncertain':
                del remaining[match]
                fixed.append(dict(row=row,first=n,blind=match,result='confirmed',reason=row['reason']))
            else:
                disputes['A'+name[0]+str(n)]=row
        disputes.update({'B'+name[0]+str(n):v for n,v in remaining.items()})
    return fixed,disputes


def decide(answer,disputes,passages):
    counts=Counter(k for j in answer['judgments'] for k in j['compared'])
    accepted,held=[],[]
    for judgment in answer['judgments']:
        take=judgment.get('take','')
        compared=judgment['compared']
        if not compared or (take and take not in compared) or not judgment['reason'].strip() or any(
                counts[k]!=1 or k not in disputes for k in compared):
            held.append(judgment)
            continue
        edited=judgment.get('revised',{})
        rows=[disputes[take]] if take else edited.get('items',[])+edited.get('documents',[])
        if not rows:
            held.append(judgment)
        for row in rows:
            need={p for k in row['support'] for p in passages[k]['pages']}
            if not need<=set(judgment['pages']):
                held.append(dict(judgment,hold='Adjudicator did not cover the cited pages',row=row))
                continue
            # Do not embed sibling edits (which may later be withheld) in a retained finding.
            trace={k:v for k,v in judgment.items() if k!='revised'}
            if edited:
                trace['revision']=digest(edited)
            accepted.append(dict(row=row,judgment=trace,result='confirmed' if take.startswith('A') else 'corrected',
                                 reason=judgment['reason']))
    missing=sorted(disputes.keys()-counts.keys())
    if missing:
        held.append(dict(hold='validation_incomplete',missing=missing))
    return accepted,held


def editorial_schema(schema,disputes,pages):
    entry=dict(compared=array(choice(*disputes)),reason=STR,pages=array(choice(*pages)))
    proposals=schema['properties']
    revised=obj(items=proposals['items'],documents=proposals['documents'])
    decision=dict(anyOf=[obj(**entry,take=choice('',*disputes)),obj(**entry,revised=revised)])
    return obj(judgments=array(decision),reason=STR)


def proofread(case,tag,items,body,brief,media):
    """Blind review of the final copy, never an appeal or a second editorial pass."""
    if not items:
        return [],[]
    copy={'C'+str(i):x['row'] for i,x in enumerate(items,1)}
    packet=dict(context=body['context'],incoming=body['incoming'],pages=body['pages'],
                passages=body['passages'],proposed=copy)
    include_history(packet,brief,[v['project'] for v in copy.values()],case.limits['characters']-len(PROOF))
    if len(encode(packet))+len(PROOF)+1000>case.limits['characters']:
        return [],[dict(hold='validation_incomplete',reason='Final check packet too large')]
    schema=obj(reason=STR,checks=array(obj(key=choice(*copy),result=choice('supported','unsupported','unable_to_judge'),
                                reason=STR,pages=array(choice(*media)))))
    review=case.ask('independent final copy check',PROOF,packet,schema,media)
    stamp=case.keep(tag+'.proof',review)
    verified,held=[],[]
    for (key,row),item in zip(copy.items(),items):
        checks=[v for v in review['checks'] if v['key']==key]
        need={p for k in row['support'] for p in packet['passages'][k]['pages']}
        if len(checks)!=1 or not checks[0]['reason'].strip() or not need<=set(checks[0]['pages']):
            held.append(dict(hold='validation_incomplete',key=key,checks=checks))
        elif checks[0]['result']!='supported':
            held.append(dict(hold=checks[0]['result'],key=key,reason=checks[0]['reason']))
        else:
            verified.append(dict(item,proof=dict(verdict=checks[0],copy=digest(row),receipt=stamp)))
    return verified,held


def investigate(case,tag,brief,group,selection,cache,previous,history):
    refs,media,pages=hebrew.originals(case,selection)
    handles={(p['sha'],p['physical']):k for k,p in refs.items()}
    # Reuse only exact reviews covering all their original context. A previously
    # inspected page alone cannot clear a new passage.
    reused={k:v for k,v in cache.items() if v['pages'] and all(
        refs.get(handles.get((p['sha'],p['physical'])))==p for p in v['pages'])}
    covered={(p['sha'],p['physical']) for r in reused.values() for p in r['pages']}
    fresh=[x for x in selection if (x['sha'],x['physical']) not in covered]
    new,holds=reading.read(case,SCOPE,fresh,tag) if fresh else ({},[])
    checked=reused|new
    cache.update(new)
    case.keep(tag+'.passages',dict(checked=checked,holds=holds,reused=sorted(reused),pages=refs))
    if not checked:
        return [],holds+[dict(hold='No independently checked passage')],{},0
    keys={'E'+str(i):k for i,k in enumerate(sorted(checked),1)}
    passages={k:dict(english=checked[v]['english'],limits=checked[v]['limits'],
        pages=[handles[p['sha'],p['physical']] for p in checked[v]['pages']]) for k,v in keys.items()}
    incoming=['d'+h[:7] for h in group]
    nav=directory(brief)
    body=dict(context=nav,earlier_in_batch=previous,incoming=incoming,
              required={k:brief['changes'][h]['required'] for k,h in zip(incoming,group)},
              pages=pages,passages=passages,topic_limit=len(group))
    if len(encode(body))>50000:
        body['earlier_in_batch']=[]
    include_history(body,brief,history,case.limits['characters']-len(AUTHOR))
    schema=proposals(nav,passages,incoming)
    from . import reusable
    rich=(brief.get('evidence_version')=='private-v1' and
          len(encode(body))+len(AUTHOR+reusable.GUIDE)+1400<=case.limits['characters'])
    author=AUTHOR
    if rich:
        author+=reusable.GUIDE
        schema=obj(**schema['properties'],private_findings=array(reusable.finding(passages)))
    first=case.ask('compose resident changes',author,body,schema)
    case.keep(tag+'.initial',first)
    blind=case.ask('independent resident investigation',author+
        ' Inspect all supporting images independently against the checked English. '
        'Omit any claim with a wording, scope or translation problem.',body,schema,media)
    case.keep(tag+'.independent',blind)
    accepted,disputes=compare(first,blind)
    if rich:
        same,other=reusable.differences(first['private_findings'],blind['private_findings'])
    answer={}
    if disputes:
        judge=dict(body,alternatives=disputes,settled=[x['row'] for x in accepted])
        if len(encode(judge))+len(REFEREE)+1000>case.limits['characters']:
            judge['earlier_in_batch']=[]
        linked=[r['project'] for r in disputes.values() if 'project' in r]
        include_history(judge,brief,linked+history,case.limits['characters']-len(REFEREE)-100)
        if len(encode(judge))+len(REFEREE)+1000>case.limits['characters']:
            holds.append(dict(hold='validation_incomplete',reason='Comparison packet too large'))
        else:
            rules,form=REFEREE,editorial_schema(schema,disputes,pages)
            if rich:
                judge,rules,form=reusable.referee(judge,rules,form,other,case.limits['characters'])
            answer=case.ask('resolve resident disagreements',rules,judge,form,media)
            case.keep(tag+'.adjudication',answer)
            resolved,failures=decide(answer,disputes,passages)
            accepted.extend(resolved)
            holds.extend(failures)
    verified=[]
    for item in accepted:
        row=item['row']
        issue=problem(row,set(group),brief,{k:checked[v] for k,v in keys.items()})
        if issue:
            holds.append(dict(hold=issue,item=item))
            continue
        item['evidence']={keys[k]:checked[keys[k]] for k in row['support']}
        verified.append(item)
    dispositions={}
    items,failures=proofread(case,tag,[x for x in verified if 'doc' not in x['row']],body,brief,media)
    holds.extend(failures)
    for item in items+[x for x in verified if 'doc' in x['row']]:
        item['review']=digest([tag,digest(first),digest(blind),item])
    if rich:
        entries=reusable.settle(same,other,answer.get('private_checks',[]),passages)
        records=reusable.normalize(entries,keys,items[:len(group)],list(map(digest,(first,blind,answer))))
        case.keep(tag+'.assertions',records)
    for doc in incoming:
        matches=[x for x in verified if x['row'].get('doc')==doc]
        if len(matches)==1:
            dispositions[doc]=matches[0]
        else:
            holds.append(dict(hold='Missing or competing document judgments',doc=doc))
    return items,holds,dispositions,len(reused)


def execute(case,desk):
    from . import series,runtime
    require(case.limits==series.capacity(desk,dict(runtime.LIMITS,images=16)),'Different investigation limits')
    brief=desk['resident_updates']
    cache=dict(brief['reuse'])
    journal,results,previous=[],{},[]
    searches=case.limits['searches']
    changed={h for group in desk['deliveries'] for h in group}
    for index,group in enumerate(desk['deliveries'],1):
        tag='delivery'+str(index)
        browser,limits,prior=series.delivery(case,desk,index-1)
        case.active.update(group,prior)
        spare=case.limits['turns']-case.seq-8*(len(desk['deliveries'])-index+1)
        extra=searches>0 and spare>0
        before=case.seq
        selected,errors,history=select(case,tag,browser,group,brief,limits,extra)
        searches-=int(case.seq-before>1)
        items,holds,jury,reuse=investigate(case,tag,brief,group,selected,cache,previous,history) if selected else ([],[],{},0)
        holds=errors+holds
        if len(items)>len(group):
            holds.append(dict(hold='Remaining topics exceed the assigned capacity',items=items[len(group):]))
            items=items[:len(group)]
        seen={x['sha'] for x in selected}
        backed={p['sha'] for item in items for passage in item['evidence'].values() for p in passage['pages']}
        completed=[]
        for h in group:
            outcome=jury.get('d'+h[:7],{}).get('row',{}).get('status')
            if h in seen and outcome in ('unchanged','update') and (outcome=='update')==(h in backed):
                completed.append(h)
        record=dict(number=index,documents=group,inspected=sorted(seen.intersection(group)),
                    unassigned=sorted(set(group)-set(completed)),selection=selected,
                    decisions=jury,holds=holds,topics=items,reused=reuse)
        case.keep(tag,record)
        journal.append(record)
        for item in items:
            row=item['row']
            previous.append({k:row[k] for k in ('topic','question','answer','limit')})
            results[item['review']]=item
    unassigned=sorted(changed-{h for d in journal for h in d['documents'] if h not in d['unassigned']})
    revision=case.keep('candidate',results)
    receipt=dict(job=case.job,phase='resident updates',before=desk['parent'],revision=revision,
        topics=len(results),authored=len(results),deliveries=journal,unassigned=unassigned,
        state='partial' if unassigned else 'private_review',assignments=case.seq,tokens=case.tokens,
        publication=False,decision_admission=False,mode='private')
    case.keep('receipt',receipt)
    return receipt
