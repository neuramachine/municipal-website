"""Compose updates from checked source passages. Every piece of resident copy owns its sources."""
from datetime import date
from ..contracts import require, digest, encode, STR, array, obj, choice

WRITE = """You are an autonomous municipal investigative editor for residents of Katzrin. You have only
the independently checked passages in English. Read them closely. Write a self-contained, useful story
in fluent, natural Hebrew for a resident. Use the topic as a search brief, never as proof. Identify
the actual subject, who it affects, why it matters, what happened in order, the latest evidenced
position and what is still missing. Distinguish documents and dates and connect earlier and later
evidence. Keep separate projects separate. Check alternatives, different scopes, budgets versus
spending, tenders versus awards, votes versus execution, promises versus service. Explain material
figures, units, time limits and exceptions in context. Never infer a year from a reference number,
a date from nearby documents, or today's status from a historical record. Do not imply that a
missing record means something did not happen. Never claim a decision was registered. Omit personal
contact information. Do not print internal codes or citations in the prose.
Return a neutral, concise Hebrew title. Use one card per self-contained item with an instructive
Hebrew heading and body, and only the checked passage IDs needed for ALL its claims, in support.
Types: 'status' for one current summary scoped to the sources, 'milestone' for EACH distinct
documented action in the history (include non-votes and disputed outcomes with clear limits),
'connection' for well founded relationships across records (explain the basis and its limits),
'answer' for 2-4 specific resident questions as headings with direct useful answers, 'council'
for unanswered concrete follow-up questions and missing evidence to request, 'context' for affected
groups, place and why it matters. Use 'decision' only as a private lead for independent Decision
Desk processing, never as a substitute for the historical event. A chronology with no register
decision is fine. For a milestone give date YYYY-MM-DD, YYYY-MM, YYYY or empty when unknown, plus
the precise Hebrew date role. Use the date of the event, not the date retrieved. If the date is
uncertain describe it in the body instead. Use empty strings for unused date and role. Present
milestones in chronological order and keep the historical actions distinct. Use a concise stable
key per card. Cite date and context in addition to the action. Include short Hebrew aliases for
search, only if supported. Keep the summary concise. Give the underlying details in the milestone
cards. Retain material terms and concrete examples, beneficiaries, conditions, vote counts and
the separate scopes of related projects, even in a joint vote. Preserve site or identity ambiguities.
Check the document heading against the passage. Use a relevant cover or other page in the same
file to support dates or identifiers when clearly applicable, citing both. When the heading and
body conflict, keep the supported action, state the discrepancy and withhold the disputed date.
The Reader opens one original for a milestone. Tie each milestone to the precise action in one
file, with all necessary dates and pages. Give a separate milestone for another record. Put
cross-document interpretations in the resident answers and connection cards. For a documented
relationship cite the passages of both endpoints. Do not claim that a later or prior record
was absent merely because the supplied excerpts stop before or start after it. Use the resident
questions to explain conflicting scopes, outcomes and unresolved evidence clearly. Use neutral
attribution if English does not establish gender. Do not expand initials or technical abbreviations
without evidence. Report the number and scope of approvals only when the source specifies them.
For opening, identify the original page a resident should see first to check the concrete
answer or milestone, using exactly file/page, for example F2/7. Choose a page from support.
Prefer the page with the decisive statement, table row or vote over a supporting title page.
Keep all other necessary citations in support. For other kinds, opening may be empty.
Write concrete records that a resident can find and check. Distinguish goals, resolutions,
and documented delivery. Preserve material amounts from the detailed schedule, including
the quantity and total of each distinct type of work when those figures are available. If one
record covers several actions, use separate cards as needed. Retain the official names of public bodies,
printed identifiers for the exact item, deadlines, date roles, eligibility conditions, exceptions and
units. A date in a file number is not necessarily an event date. Give supporting details and
evidence of delivery or the limits of available proof in the relevant milestone, even if the same
detail also appears in a question. Keep council-wide figures out of a project unless the link matters.
File handles tell you which pages come from the same file. The pages you were given are a selection.
Say what was inspected if that matters. Never imply the remaining pages or attachments are unavailable
or absent. Avoid irrelevant actions, even if nearby. Use as many distinct milestones as needed,
under 25 cards altogether. If nothing is supported use no cards. Record specific gaps and why in reason."""

DECIDE = """Two independent editors worked from these English passages. Differences include omissions,
scope and emphasis as well as contradictions. Keep common ground and settle only the differences
against the English. You can combine supported details or correct a reading, and isolate unresolved
elements in the limitations. Preserve each distinct supported milestone from either reading, actual
dates with roles and relevant amounts. Do not decide by voting. Personally verify each assertion,
including implications in questions and their answers. Keep all material qualifications. Never
let one disputed amount erase an independently verified action. Require exact support for each
number, action, date and condition. For each final card cite which editor card IDs you assessed
in compared and a concise explanation of the resolution in basis. Use only the supplied passage
IDs in support. Before returning the edition, check each material chronological action in the
verified English against the proposed copy. Resolve omitted qualifications and material terms
against that evidence, including ones dropped in both drafts of an action. Be specific about the
actors, exact record identifiers, figures, conditions, deadlines and remaining uncertainty.
Correct the supported action rather than discarding it for a disputed detail. Return the final
edition, including unchanged cards. Do not introduce facts beyond the checked passages."""


def shape(passages, compared=None):
    locators=sorted({f'{doc}/{n}' for x in passages.values()for doc,n in x['source_pages']})
    fields=dict(key=STR,kind=choice('status','milestone','connection','answer','council','context','decision'),
                heading=STR,body=STR,date=STR,role=STR,support=array(choice(*passages)),opening=choice('',*locators))
    if compared:
        fields.update(compared=array(choice(*compared)),basis=STR)
    return obj(title=STR,aliases=array(STR),cards=array(obj(**fields)),reason=STR)


def valid_date(value):
    if not value:
        return True
    try:
        parsed=date.fromisoformat(value+{4:'-01-01',7:'-01',10:''}[len(value)])
    except (ValueError,KeyError):
        return False
    return parsed.isoformat()[:len(value)]==value


def packet(passages):
    aliases={}
    result={}
    for i,(k,x) in enumerate(passages.items(),1):
        pages=[]
        for r in x['pages']:
            ident=aliases.setdefault(r['sha'],'F'+str(len(aliases)+1))
            pages.append([ident,r['physical']])
        text=dict(hebrew=x['original']) if x.get('language')=='he' else dict(english=x['english'])
        result['E'+str(i)] = dict(**text,limits=x['limits'],source_pages=pages)
    return result


def backed(card, handles, authors):
    issues=[]
    refs=set(card['support'])
    if not refs or not refs<=handles.keys():
        issues.append('Missing or unknown checked passage IDs')
    if not card['body'].strip() or not card['heading'].strip() or not card['key'].strip():
        issues.append('Missing copy or identity')
    if not valid_date(card['date']) or (card['date'] and not card['role'].strip()):
        issues.append('Invalid calendar format or missing date role')
    if authors is not None and (not card.get('compared') or not set(card['compared'])<=authors.keys()
                                or not card.get('basis','').strip()):
        issues.append('Missing review trace')
    return issues


def prepare(case,topic,passages,batch):
    if not passages:
        return {}, {}, ['No independently checked text']
    languages={x.get('language','en') for x in passages.values()}
    require(len(languages)==1,'Do not mix review languages')
    native=languages=={'he'}
    write=WRITE.replace('English','Hebrew') if native else WRITE
    decide=DECIDE.replace('English','Hebrew') if native else DECIDE
    english=packet(passages)
    handles=dict(zip(english,passages))
    text=dict(subject=topic,checked=english)
    if len(encode(text))+len(WRITE)+800>case.limits['characters']:
        return {},{},['Checked passages exceed composition budget']
    initial=case.ask('editor',write,text,shape(english))
    case.keep(batch+'.draft',initial)
    independent=case.ask('editor',write,text,shape(english))
    case.keep(batch+'.independent',independent)
    authors={pre+str(i):row for pre,work in [('A',initial),('B',independent)] for i,row in enumerate(work['cards'],1)}
    if not authors:
        return {},{},[x['reason']for x in (initial,independent)]
    mechanical={k:backed(row,handles,None)for k,row in authors.items()}
    for key,row in authors.items():
        options={f'{d}/{n}'for k in row['support']for d,n in english[k]['source_pages']}
        if row['kind'] in ('answer','milestone') and row['opening'] not in options:
            mechanical[key].append('Choose a directly relevant opening page within support')
    check=dict(**text,proposals=authors,notes=[{k:v for k,v in doc.items() if k!='cards'}
                                              for doc in (initial,independent)],
               corrections={k:v for k,v in mechanical.items() if v})
    if initial==independent and not check['corrections']:
        final=dict(initial,cards=[dict(x,compared=[f'A{i}',f'B{i}'],basis='Identical independent copy')
                                  for i,x in enumerate(initial['cards'],1)])
    elif len(encode(check))+len(WRITE+DECIDE)+800<=case.limits['characters']:
        final=case.ask('editorial review',write+' '+decide,check,shape(english,authors))
    else:
        return {},{},['Combined drafts exceed review budget']
    rev=case.keep(batch+'.resolution',dict(inputs=digest(check),decision=final))
    approved=[]
    held=[]
    title=final['title'].strip()
    locations={f'{d}/{n}':'o'+p['sha'][:9]+'p'+str(n)
               for k,v in english.items() for (d,n),p in zip(v['source_pages'],passages[handles[k]]['pages'])}
    for row in final['cards']:
        errors=backed(row,handles,authors)
        if errors:
            held.append(dict(card=row,reason=errors))
            continue
        row=dict(row,support=list(dict.fromkeys(handles[k] for k in row['support'])),review=rev)
        target=locations.get(row.pop('opening',''))
        if row['kind'] in ('answer','milestone'):
            row['opening']=target or ''
        if row['kind']=='connection' and len({p['sha']for k in row['support']for p in passages[k]['pages']})<2:
            held.append(dict(card=row,reason='Cross-document link needs both endpoints'))
            continue
        approved.append(row)
    if not title or not approved:
        return {},{},held+[final['reason']]
    return dict(title=title,aliases=final['aliases'],cards=approved,reason=final['reason']),handles,held

