"""Subject research on a signed delivery. Only investigators select evidence and interpret it."""
from ..contracts import STR, array, choice, encode, obj
from . import hebrew
from .discovery import PICK


OVERVIEW={'status':'status','place':'place','affected':'affected','context':'why','gap':'gap'}
SPECIAL=('finance','financial_execution','official','committee','insight','geography','service','tender','directory','planning',
         'comparison','chain')
KINDS=(*hebrew.KINDS,'place','affected','gap','story',*SPECIAL)


def assignment(desk,*,discovery=False):
    """An editorial question names products, never a document, conclusion or minimum count."""
    if not desk.get('focus'):
        return ''
    requested=', '.join(desk['focus'])
    if discovery:
        return (" The editor asks specifically about "+requested+". Prioritize evidence that could"
                " answer those questions, including qualifications, not just a general overview."
                " Follow any other material changes in the intake. You decide which records belong together.")
    return (" The main assignment is to investigate "+requested+". Give each supported type its"
            " own specialist card first. Make each card about one clear question. Prefer a specific"
            " well-evidenced example to a long inventory of unrelated actions. Use separate cards"
            " for distinct contributions. Explain any evidence gap in reason. A milestone, generic"
            " place or status alone cannot answer a specialist question. Keep additional context"
            " concise. There is no presumption that any requested type is supported.")

SURVEY=""" Research whole municipal subjects, not a separate summary per file. Identify
records that belong together, changes across time and the earlier project if applicable.
Look beyond the first page and beyond the title. Seek evidence of actual delivery,
exceptions, financial scope, decisions and later changes. A contract, an approval and
completion are distinct. Inspect enough context to tell what matters to a resident.
Use related, when supplied, as a directory of specialist sources. Select relevant handles
in consult for local follow-up. A title without files has no original in this job.
A directory label proves nothing. Where an original
is available use its file and physical pages in open to inspect it. Identify important
unavailable sources briefly in reason. The same issuer, person or place alone proves no link.
Put all essential pages in open. You may ask one follow-up per subject to decide on
additional pages AFTER seeing those images. Only do so when you have a specific question
that unopened pages may answer. Name those files in follow_in and state the question in
follow. Otherwise leave both empty. Initial selections are kept even without a follow-up.
For specialist records look for the actual results table and units, who served and acted
in which official capacity, the operative text of a plan, and the documented location
or area it covers. Choose the useful evidence for each subject, including distinct printed
qualifications. A cover page by itself rarely answers these questions.
For each inquiry choose the useful specialist questions for that subject in focus.
What could be learned about actual spending, named official contributions, committee
proceedings, plan status, geography, service access or other supported subjects?
These are research leads, never findings. An empty list is appropriate when none apply."""

FOLLOW="""Investigate the open question using these initial page images and navigation clues.
Choose additional physical pages to inspect for this same subject. Look for earlier authority,
changes, context, qualifiers and evidence of actual performance. You may use other listed files.
The original selection stays open. Return only additional pages in open, plus any other
plausible project handles in near. Stop with an empty list when nothing else is needed.
Say briefly what you checked and what is still missing. Make no findings in this step."""

WRITE="""Independently research the subject as a resident would experience it. Reconstruct
the supported story across the selected originals, even when no formal decision is present.
Decide what the documents establish together and what remains uncertain. First consider
these distinct aspects of the whole project, including earlier evidence:
status = what is actually documented and as of when, separating proposals, conditions,
deadlines, approval, payment and delivery. place = precise supported location or service
area only. affected = who is directly concerned and on what terms. context = why it
matters, explaining a concrete consequence without speculation. gap = what evidence a
resident still needs to determine the outcome. Limit an absence to the materials examined.
Use at most one concise, self-contained card for each supported aspect. Body text for
place or affected is a short answer, not a generic label. Cover each supported aspect
even if the same fact also informs an event. For others explain the missing evidence
briefly in reason. Never fill a field with a guess or assume all residents are affected.
Use story for a coherent account when it adds to individual events, connection for a
supported relationship between files, council for a precise open question tied to evidence.
Build the timeline as well as the overview. Use a separate milestone for each material
development or participation cutoff the sources actually date. Give the date its real
role. Preserve the time, eligibility, response method and basis for an objection when
material. No invented outcome or year. A deadline does not show that anything occurred.
Do not lose a milestone merely because the status also mentions a date. Provide useful
resident questions with direct answers and a specific council question when meaningful.
Avoid duplicate events and questions already represented. For existing issues add context,
new developments and material changes. Never silently replace earlier information.
When relevant, give concrete specialized findings as separate focused cards:
finance (funding, amounts, period, stage and exclusions), financial_execution (what was
actually received or spent, the fiscal period, fund, units, and comparable budget figures
where shown, including material differences or limitations). Read column headings on the
image. Cite the row, period, units and column labels, keeping budget and actual distinct.
official (a named public office holder's documented role and contribution as of that record),
committee (which body met, its business, who participated in which capacity, the outcome
and material conditions, distinguishing individual proposals from collective action),
service (who, how, when and conditions), tender (scope and binding changes),
planning (proposal, permit and implementation distinguished), geography (documented
location and relationship, never infer boundaries or coordinates), directory (institution
and verified official contact only), insight (an evidenced synthesis beyond one event),
comparison (cite both sides, state what can actually be compared and scope differences),
chain (trace supported links between specific actions, including limits on causation).
Identify a plan by its official number and scope. When geographic evidence adds information
give it its own geography card, with the named locality, relevant landmarks or parcel
references and any qualifications about partial coverage. Never infer a map polygon.
For officials distinguish appointment, membership, presence, authority and action.
Attribute a precise contribution to the documented speaker, with office and date where
shown. Keep it distinct from a collective outcome or a personal vote. A name in a
public function is distinct from private details. Do not infer ongoing tenure.
Omit private contact and biographical details.
Retain each distinct useful specialist answer even when there is a general status card.
These are options, not quotas. Use decision only to refer a specific formal action for
separate review. Keep questions, recommendations and actual votes distinct. No repetition.
For a correction choose a specific earlier event or answer and supply only its replacement.
Each card must be independently understandable, fully supported by its own exact original
quotes including dates, limits and links between claims. Cite short contiguous excerpts
exactly as printed. A page can occur in several support entries. Separate passages,
speakers and table rows into their own entries, even on the same page. Include the
speaker label as printed, the decisive words and any limiting terms. Preserve titles,
spelling, signs and units. Never turn a summary or a reconstructed header into a quote.
If an omission within a clause is unavoidable mark it with … and verify both sides.
Before returning, read the copy as a person trying to act on it. Which omitted condition,
barrier, responsibility or supporting document could change what they do? Include those
details in resident copy even when also recorded in findings. Distinguish an official
contact role or public service channel from personal contact details. If a notice cannot
be dated, explain that limit and what it means for someone considering it now. Keep
relevant uncertainty in visible text, even when you also explain it in reason."""

ALIGN=""" Compare the functions of cards as well as their content. A status summary, a
location, an affected group, an open question and a dated event can share evidence without
being substitutes. Preserve distinct supported functions. Different kinds or material
qualifications require visual adjudication. For each overview field prefer one complete
 supported formulation. Omit unavailable information, never manufacture completeness.
Check whether important facts in either reading or its structured findings have been
lost from the resident copy. Even matching cards can share an omission. If material,
include affected card IDs in disputed, their supporting pages in context, and a concise
question for the visual reviewer in reason. A knowledge finding is only a lead for this
check. Do not use it as proof or accept a finding as a card."""

REASSESS=""" The comparison note flags possible omissions, not proof. Decide from the
originals. Revise the affected cards when needed, keeping practical qualifications in
the copy. Preserve distinct supported developments and their correct date roles when
combining descriptions. Do not lose a stage just because it also appears in another
kind of content. Never promote a separate structured finding into copy without original
evidence and independent review. Explain material limits and omissions in reason."""

AUDIT=""" Check each overview field against its own sources. Place and affected may be
short phrases. Distinguish a carefully scoped evidence gap or unanswered question from an
assertion that something did not happen. No assumed award, completion, cost or geography."""


def survey_schema(schema,body):
    row=schema['properties']['inspections']['items']['properties']
    extra=dict(consult=array(choice(*body['related']))) if body.get('related') else {}
    return obj(inspections=array(obj(**row,focus=array(choice(*SPECIAL)),follow=STR,
                       follow_in=array(choice(*body['documents'])),**extra)),reason=STR)


def navigation(browser,locators):
    """Show only directory labels and currently available original page handles."""
    opened={browser.inv.docs[v]['sha']:k for k,v in browser.docs.items()}
    result={}
    for key,entry in locators.items():
        row=dict(kind=entry['kind'],title=entry['title'])
        hashes=entry.get('originals',[]) + ([entry['original']] if entry.get('original') else [])
        files={}
        for h in hashes:
            if h in opened:
                doc=opened[h]
                allowed=browser.inv.state[browser.docs[doc]]['allowed']
                files[doc]=[n for n in entry.get('pages',[]) if n in allowed]
        if files:
            row['files']=files
        result[key]=row
    return result


def remaining_files(row,browser,pairs):
    requested=set(row.get('follow_in',browser.docs))
    return [d for d in browser.docs if d in requested and
            any((d,n) not in pairs for n in browser.inv.state[browser.docs[d]]['allowed'])]


def plan_more(case,tag,row,browser,body,pairs,room,extra_turns,extra_views):
    """Append only valid choices. The first selection cannot disappear on a bad follow-up."""
    question=row.get('follow','').strip()
    if not question:
        return pairs,row['near'],[]
    targets=remaining_files(row,browser,pairs)
    if not targets:
        return pairs,row['near'],['No further selected pages available: '+question]
    if not room or not extra_turns or len(pairs)>extra_views:
        return pairs,row['near'],['Follow-up outside reserved capacity: '+question]
    docs={d:dict(body['documents'][d]) for d in targets}
    for doc,record in docs.items():
        if 'pages' in record:
            record['pages']={s:t for s,t in record['pages'].items() if (doc,int(s)) not in pairs}
    request=dict(topic=row['topic'],question=question,additional_pages=room,
                 directory=body['directory'],documents=docs)
    if 'earlier' in body:
        request['earlier']=body['earlier']
    selected=[dict(doc=d,physical=n,sha=case.inv.docs[browser.docs[d]]['sha']) for d,n in pairs]
    _,media,request['images']=hebrew.originals(case,selected)
    if len(encode(request))+len(FOLLOW)+900>case.limits['characters']:
        return pairs,row['near'],['Follow-up exceeds the packet allowance: '+question]
    reply=case.ask('follow subject leads',FOLLOW,request,
                   obj(open=array(PICK),near=array(choice(*body['directory'])),reason=STR),media)
    case.keep(tag+'.follow',reply)
    more,errors=browser.validate(reply['open'],set(targets),case.limits)
    more=[item for item in more if item not in pairs]
    if len(more)>room:
        errors.append('Follow-up exceeded remaining pages')
        more=[]
    return pairs+more,sorted(set(row['near']+reply['near'])),errors


def background(desk,handles):
    """Short published navigation context, never a substitute for a selected original."""
    selected={h:desk['background'][h] for h in sorted(set(handles)) if h in desk['background']}
    return selected if len(encode(selected))<=11000 else {
        h:dict(fields=list(v['fields']),decisions=len(v['decisions'])) for h,v in selected.items()}
