"""Agent-selected catalogue facts for opt-in native PDFs. Preserve the two original readings."""
import re
from datetime import date

import ledger as L
from review_model import obj, array, STR
from . import contract as C, information_dates as info, catalogue_prompt as prompts


# Preserve the original instructions for blind readers and earlier sealed reviews.
TOPIC_SCOPE = """For each topic look for concrete duties, funding, eligibility or a distinct
rate for an activity, including in secondary clauses, schedules and tables.
Require the defined activity itself. An association or likely benefit alone
is insufficient."""
SCOPE = """Date the fact. When did it happen (event), start to apply (effective),
or close (deadline, including expiry and last valid day)? A measurement includes
the reference year used for a threshold or calculation. Keep each observation,
including comparison columns, separate from the rule's applicable year. A period
requires TWO printed endpoints of one continuous right. A condition is no proof
it was satisfied. Withhold unverified conditional rights and incidental history.
Prefer the principal heading over a parent or filing label. If the cover gives
only a number, look for the work's specific subject. Read across line breaks.
""" + TOPIC_SCOPE + """ Use a short source phrase for a straightforward reason. Reserve
explanations for real conflicts or limits. Avoid repeated citations. Keep notes
empty unless needed for a material uncertainty, restriction or inspection."""

JUDGE = """You own the final catalogue record. Use original evidence to correct ANY
candidate, even a sole or unanimous one. Candidates are suggestions, never evidence.
Resolve each required key. You may also add a clearly evidenced missing
topic from subjects or correct a previously absent catalogue field.
For any key in may_keep that you endorse unchanged
give ONLY its key in keep. Otherwise give one finding. For each correction or
dispute choose an offered value (option ID allowed for
title, issuer, subtype and purpose), supply a corrected supported value with its
original citation, or explicitly abstain with the reason. New facts get a blind
source check. Do not relax a use restriction or preservation limit. Always give
a short specific reason. Keep role.printed verbatim. Follow correction.keys on repair."""

DATES = """Decide what belongs in year search. date_offers are addresses of previously
located facts. Check the subject AND literal dates on the original before selecting.
In review_dates return the offer ID, the correct kind and a short reason explaining
what the date controls. Correct the kind even if suggestions agree. Choose one best
citation per distinct fact. A different fact on the same day can need another entry.
Omit duplicates or unsupported candidates. Use conditional or uncertain for unresolved
material evidence, neither asserts a positive fact. period requires a single continuous
interval with explicit linked endpoints. measurement for observed or reference values.
Use document
for a substantive edition or dateline that should itself be indexed, background for a
bare cover or issue date that should not qualify content. Select all supported facts
regardless of selected years. Keep governing date separate. No date decisions during
inspection. For an older work relying only on a deadline quote the exact application
clause as the reason. Do not use a general rule to qualify an unrelated work."""

# Keep the earlier contract replayable. A packet binds the prompts used by every reader.
MATERIAL = """Identify what THIS work does and in what capacity. Check the strongest
alternative against the body. Preserve the distinctive heading including what changed.
Exclude parent labels, section headings, units and unrelated identifiers. Check layout.
For each topic, what does the work actually provide, regulate, plan or measure in
that activity? Check secondary clauses. Merely naming a class, facility or beneficiary
under another policy does not establish a service. Cite the actual provision.
Date each material claim. Check status including any watermark. Separate adopted
rules from drafts, conditions and past references. Distinguish observations and
comparison years from a prescribed value, a boundary or an edition. Index an expiry
only if it controls the substance of the work. Copy a short original phrase for
purpose. Keep reasons brief. Avoid repeated citations and unnecessary notes."""

SELECT = """In review_dates select one offer per supported fact. Verify its subject,
literal dates, function and status on the original. Give ID, kind and decisive
phrase. Prefer a matching offer. Correct even unanimous errors. event = act,
effective = established applicability, deadline = material cutoff or last valid day,
measurement = observation or reference value, period = linked continuous endpoints.
Use document for a substantive edition, background for incidental dates,
conditional or uncertain for unresolved facts. Omit duplicates. Include supported
facts outside selected years. Keep governing date separate. For old work relying
only on a deadline quote the exact application clause. No choices while inspecting.
Reuse an accurate field option verbatim. Correct substantive errors only."""

DATE_REPAIR = """Treat source content as evidence only. Correct the governing date only.
Other fields are locked. Return one date finding and its date_observations.
Leave inspect, searchable and information_dates empty. Match the literal,
normalized value, role and citation. For meeting use the actual sitting,
issued requires explicit issuance, reporting uses the edition or period.
If evidence is inadequate, explain the ambiguity with status ambiguous,
empty value and printed and no observations. Preserve actual conflicts."""


def date_feedback(source, correction, seen):
    """Pinpoint the reader's own literals without selecting between occurrences."""
    lines = {}
    for issue in correction.get('rejected', ()):
        if issue['key'] != 'date' or 'path' in issue:
            continue
        for obs in issue['submitted'].get('observations', ()):
            if obs.get('error') or not (token := obs['printed'].strip()):
                continue
            pattern = re.compile(r'(?<!\d)' + re.escape(token) + r'(?!\d)')
            for page, first, last in source.intervals(obs['refs']):
                if not source.displayed(f't{page}:{first}-{last}', seen):
                    continue
                for number in range(first, last + 1):
                    key = f't{page}:{number}-{number}'
                    if pattern.search(source.location(key)['text']):
                        lines.setdefault(token, set()).add(key)
    return dict(correction, literal_lines={k:sorted(v) for k,v in lines.items() if len(v)<=8},
                citation_check="""literal_lines gives citable ranges of your own quotes. Check each in context.
Separate this work's governing date from other events. Keep real conflicts explicit.
Short meeting year: copy the same date token and range in the finding and
meeting observation (century=false). Full same-year dates may share a page.
An administrative year alone needs a matching PRINTED weekday plus NONOVERLAPPING
meeting and year lines (administrative, four digits printed and normalized,
century=true, weekday=none). A full document_dateline in a DIFFERENT year may
prove only the century if it belongs to this work AND the weekday is printed.
Then quote the exact phrase containing weekday and date in meeting.reason,
copy that meeting line and a separate dateline line from literal_lines,
cite both in the finding, and explain the link in the dateline observation
(century=true). Never compute an unprinted weekday. If unresolved, abstain.""")


def weekday_link(row, evidence, *, image_year=False):
    """Validate the reader's explicit weekday and century proof, never look for a date."""
    if row.get('status') != 'supported' or not row['value'].startswith('meeting:'):
        return
    _, stamp = C.date_parts(row['value'])
    short = re.fullmatch(r'(\d{1,2})[./-](\d{1,2})[./-](\d{2})',row['printed'])
    if not stamp or not short or short[3] != stamp[2:4]:
        return
    day = date.fromisoformat(stamp)
    if (int(short[1]),int(short[2])) not in ((day.day,day.month),(day.month,day.day)):
        return
    obs = row.get('observations',())
    meetings = [o for o in obs if o['function']=='meeting']
    dates = [o for o in obs if o['function']=='document_dateline']
    if image_year and not dates:
        dates = [o for o in obs if o['function']=='administrative']
    if len(meetings)!=1 or len(dates)!=1:
        return
    meeting, anchor = meetings[0], dates[0]
    if any(o.get('error') or len(o['refs'])!=1 for o in (meeting,anchor)):
        return
    key, other = meeting['refs'][0], anchor['refs'][0]
    from .agent_review import printed_day, separate_text
    phrase = C.norm(meeting['reason'])
    full = anchor['normalized']
    if (key not in evidence or other not in evidence
            or meeting['century'] or meeting['normalized']!=stamp
            or meeting['printed']!=row['printed'] or meeting['weekday']!=day.strftime('%A')
            or not anchor['century'] or not anchor['reason'].strip()):
        return
    if anchor['function']=='administrative':
        # The agents can cite the original pages when extracted digits are corrupt.
        # Each needs two separate delivered pages. The pair must agree on both
        # literals and the weekday, even when the budget year appears more than once.
        if (key!=other and phrase and anchor['weekday']=='none'
                and full==stamp[:4]==anchor['printed']
                and all(type(evidence[k].get('page')) is int
                        and k==f"p{evidence[k].get('page')}.image" for k in (key,other))):
            return key, (stamp,meeting['printed'],meeting['weekday'],full,anchor['printed'])
        return
    if (not key.startswith('t') or not separate_text(other,[key])
            or meeting['printed'] not in phrase or not any(c.isalpha() for c in phrase)
            or phrase not in C.norm(evidence[key]['text'])
            or full[:2]!=stamp[:2] or full[:4]==stamp[:4] or len(full)!=10
            or not C.date_parts('issued:'+full)[1] or not printed_day(full,anchor['printed'])
            or anchor['weekday'] not in ('none',date.fromisoformat(full).strftime('%A'))):
        return
    return key, (stamp, meeting['printed'], phrase, full, anchor['printed'])


KINDS = ('document', 'event', 'deadline', 'effective', 'measurement', 'period', 'term')
RULINGS = array(obj(offer=STR, kind=C.enum([*KINDS, 'background', 'conditional', 'uncertain']), reason=STR))


def shared_image(ruling, pair):
    """Two blind transcriptions of one original and a different deciding passage."""
    if (len(pair)!=2 or any(o.get('status')!='supported' for o in pair)
            or pair[0]['value']==pair[1]['value']
            or ruling['value'] not in {o['value'] for o in pair}):
        return
    first, second, extra = [C.norm(r.get('printed','')) for r in (*pair,ruling)]
    if (first!=second or extra in first or first in extra
            or any(not any(c.isalpha() for c in q) or q==C.norm(r['reason'])
                   for q,r in zip((first,second,extra),(*pair,ruling)))):
        return
    pages=pair[0]['refs']
    if (len(pages)==1 and pages==pair[1]['refs'] and re.fullmatch(r'p[1-9]\d*\.image',pages[0])
            and pages[0] in ruling['refs']):
        return pages[0]


def image_role_text(s, ruling, pair, seen):
    """Check the judge's own independent quote against the text of the delivered page."""
    page = shared_image(ruling,pair)
    if not page or page not in seen or s.p.get('record_review') not in (6, 7):
        return
    quote = C.norm(ruling['printed'])
    for key in sorted(seen):
        if key.startswith('t'+page[1:-6]+':') and C.norm(s.location(key)['text']).count(quote)==1:
            return key


# The existing judge still reads the full text and settles every required key.
# This is a single evidence test, including for nominations shared by both readers.
TOPIC_PROOF = """Test every ID, even may_keep. What does the passage actually
change, provide or measure? A category identifying a row, user or object of
another rule proves only that rule, even with a separate amount. Check other
clauses too. Count actual conditions for access to the service, contracts,
specific relief, authorized uses and measures targeting the activity itself.
Require the precise definition. Preserve uncertainty. Essential only if omission
misleads. Use short reason phrases with refs. Leave printed empty for topics.
Use date_observations only for a governing date finding. Never repeat review_dates."""

FULL_TOPIC_PROOF = """Check each ID, even may_keep, against what each clause DOES.
Count actual acts, purchases, findings and proposals. A prerequisite for
permission or access itself governs that service, even in another policy.
A contract obligation counts even when incidental. Check secondary clauses.
A name defining the object, audience or category of a different measure
(even with a separate rate) supports only that measure. Require the activity
defined in subjects. Preserve uncertainty. Essential only if omission misleads."""

BRIEF_JUDGE = """Verify every required key from originals, including unanimous ones.
Keep only unchanged may_keep keys in keep. Otherwise give one finding. Choose an
option (IDs allowed for title, issuer, subtype, purpose), correct with evidence or
abstain with reason. Missing fields and topics may be added with blind checking.
Preserve use limits. Follow correction.keys. Use refs and terse reasons (2–5 words
when clear). Leave printed empty except for role, date or required quotes.
date_observations only for a governing date finding. Never repeat review_dates."""


def matching_record(reads):
    """Keep the full adjudication when identification or dating needs attention."""
    for key in ('title', 'role', 'date'):
        left, right = [reads[role]['rows'].get(key, {}) for role in C.READS]
        if key == 'date' and left.get('status') == right.get('status') == 'absent':
            continue
        if not (left.get('status') == right.get('status') == 'supported'
                and left.get('value') == right.get('value')
                and left.get('evidence') and right.get('evidence')):
            return False
    return True


def crowded_dispute(reads):
    """Route a scope dispute, never decide a subject or remove a nomination."""
    rows = [reads[role]['rows'] for role in C.READS]
    left, right = rows
    if not any(left.get(key, {}).get('value') != right.get(key, {}).get('value')
               for key in ('purpose', 'subtype')):
        return False
    subjects = [{key for key, row in review.items()
                 if key.startswith('topic/') and row['status'] == 'supported'} for review in rows]
    if len(subjects[0] ^ subjects[1]) < 2:
        return False
    # Several labels are competing for the same passages. More labels than
    # cited locations is a reason to scrutinize scope, never a cap on labels.
    return any(len(keys) > len({ref for key in keys for ref in review[key]['evidence']})
               for keys, review in zip(subjects, rows))


def review_topics(step, reads, version):
    """Use the existing judge for a concentrated, multi-subject scope dispute."""
    sid, stage, message = step
    if version != 7 or stage != 'adjudicate':
        return step
    rules = message['instructions']
    if prompts.TOPICS not in rules or not matching_record(reads) or not crowded_dispute(reads):
        return step
    # The keep schema lets the reviewer endorse a pair without repeating its
    # proof. Retain the full instructions for checking those endorsements.
    from .agent import wire_schema
    can_keep = 'keep' in wire_schema(message)['properties']
    proof = TOPIC_PROOF if can_keep else FULL_TOPIC_PROOF
    rules = rules.replace(prompts.TOPICS, proof).replace(TOPIC_SCOPE + ' ', '')
    if not can_keep:
        rules = rules.replace(JUDGE, BRIEF_JUDGE)
    return sid, stage, dict(message, instructions=rules)


def candidates(reads):
    """Expose authenticated alternatives without votes, ordering or a preferred answer."""
    indexed = {L.encode(g):g for role in C.READS for g in reads[role].get('information_dates', [])}
    return {str(i):indexed[k] for i,k in enumerate(sorted(indexed), 1)}


def questions(p, reads, pending):
    from . import agent_review as review
    if review.incomplete(reads):
        return pending
    if not pending:
        # An otherwise matching record can still contain a single unverified fact.
        facts = [{(g['kind'],tuple(d['value'] for d in g['dates'])) for g in reads[k].get('information_dates',())}
                 for k in C.READS]
        if facts[0]==facts[1]:
            return pending
    options = review.questions(reads, policy=p['agent_policy'], verify_catalogue=True)
    expanded=dict(pending)
    for key in options.keys()-pending.keys():
        left,right=[reads[r]['rows'].get(key,{}) for r in C.READS]
        if (left.get('status')==right.get('status')=='supported' and left['value']==right['value']
                and left.get('evidence') and right.get('evidence')):
            expanded[key]=[dict(row,may_keep=True) for row in options[key]]
    return {k:expanded[k] for k in sorted(expanded)}


def added(key):
    return key in ('title','issuer','role','date','relationship','purpose','subtype') or (
        key.startswith('topic/') and key[6:] in C.VOCAB)


def outstanding(pending, judge):
    """Endorsed pairs keep both original proofs. A changed finding must stand on its own."""
    kept = judge.get('keep',[])
    L.require(len(set(kept))==len(kept) and not set(kept).intersection(judge.get('rows',{}))
              and all(k in pending and pending[k][0].get('may_keep') for k in kept),
              'Only an unmodified pair may keep both original proofs')
    assigned = {k:v for k,v in pending.items() if k not in kept}
    for key in judge.get('rows',{}):
        if added(key):
            assigned.setdefault(key,[])
    return assigned


def schema_and_rules(data, wire, rules, version):
    scope = MATERIAL if version == 3 else SCOPE
    if 'record_check' in data:
        rules = prompts.CONCISE + """
Independently resolve only required fields and record_check literal functions on the
supplied original. Verify principal heading and document identity from source layout.
No outside information. Cite delivered keys. Abstain explicitly if unclear. For
record_check give one review_dates per ID, with the role of that literal in context
and the decisive source phrase. A bare issue date is background. Submit now."""
        if 'role' in data['required']:
            rules += '\n' + prompts.PROCEEDINGS
        if 'date' in data['required']:
            rules += '\n' + prompts.SHORT_DATE
        if 'use' in data['required']:
            rules += '\n' + prompts.NOTICES
        props = dict(wire['properties'])
        props.pop('information_dates',None)
        if data['record_check']:
            props['review_dates'] = RULINGS
        if data.get('reconsider'):
            rules += """
This is the final check of an evidence conflict. Verify what the quoted date
controls on the original. Choose a supported function from the independently
cited options or uncertain to withhold. Record the decisive words in reason."""
        return obj(**props), rules + '\n' + scope
    if data.get('role') != 'adjudicate':
        if ('information_dates' in wire['properties'] and data.get('correction') is not True
                and not (version>=5 and data.get('date_only'))):
            rules += '\n' + scope
        return wire, rules
    rules = rules.replace(prompts.RESOLVE, JUDGE) + '\n' + scope
    if data.get('may_keep'):
        wire = obj(**dict(wire['properties'], keep=array(C.enum(data['may_keep']))))
        rules += '\nFor unchanged keys from may_keep, keep replaces findings, observations and topic rows.'
        if 'role' in data['may_keep']:
            rules = rules.replace(prompts.PROCEEDINGS, prompts.ROLE)
    if data.get('date_offers'):
        offers = data['date_offers'].values()
        allowed = RULINGS
        if all(len(g['dates'])==1 for g in offers):
            # Neither an interval nor a duration can be verified from a lone endpoint.
            fields = RULINGS['items']['properties']
            allowed = array(obj(**dict(fields,kind=C.enum(
                k for k in fields['kind']['enum'] if k not in ('period','term')))))
        wire = obj(**dict(wire['properties'], review_dates=allowed))
        rules += '\n' + (SELECT if version == 3 else DATES)
    return wire, rules


def adjudicated_dates(source, reads, *, offers=None):
    """One blind, cited observation plus a distinct source judgment. No prose inference."""
    judge = reads['adjudicate']
    validating = offers is not None
    if not validating:
        offers = candidates(reads)
    accepted = []
    used = set()
    for decision in judge['review_dates']:
        number, kind = decision['offer'], decision['kind']
        L.require(number in offers and number not in used and decision['reason'].strip(),
                  f'Unknown or repeated date offer {number}')
        used.add(number)
        g = offers[number]
        if not validating and kind in KINDS and kind!=g['kind']:
            correction = judge.get('reconsider', {})
            decisions = [d for d in correction.get('review_dates',[]) if d['offer']==number]
            if decisions:
                if (len(decisions)!=1 or not decisions[0]['reason'].strip()
                        or not all(source.displayed(r,correction.get('seen',())) for r in g['refs'])):
                    continue
                kind = decisions[0]['kind']
        if kind in ('conditional', 'uncertain', 'background'):
            continue
        L.require(all(source.displayed(r,judge['seen']) for r in g['refs']),
                  f'Open the original for offer {number} before selecting it: {g["refs"]}')
        if kind != g['kind']:
            scope = 'document' if kind == 'document' else 'section' if kind == 'measurement' else 'fact'
            g = dict(g, kind=kind, scope=scope)
        L.require(info.checked(source,[g],judge['seen']) == [g],
                  f'Offer {number} lacks literal support for {kind}. Recheck the reference or abstain.')
        if not validating and kind != offers[number]['kind']:
            proof = reads.get('corroborate', {})
            matches = [row for row in proof.get('review_dates',[]) if row['offer']==number]
            if not (len(matches)==1 and matches[0]['kind']==kind and matches[0]['reason'].strip() and
                    all(source.displayed(r, proof.get('seen',[])) for r in g['refs'])):
                continue
        group = dict(g, independent_refs=g['refs'])
        if kind == 'document':
            group['indexed'] = True
        accepted.append(group)
    return accepted


def challenges(reads):
    """A genuinely new positive needs another reading in an empty thread."""
    judge = reads['adjudicate']
    fields = {k:row['refs'] for k,row in judge['rows'].items()
              if row['status']=='supported' and not any(
                  x.get('status')=='supported' and x['value']==row['value']
                  for x in (reads[r]['rows'].get(k,{}) for r in C.READS))}
    offers = candidates(reads)
    dates = {}
    for decision in judge.get('review_dates', []):
        key = decision['offer']
        if decision['kind'] in KINDS and decision['kind'] != offers[key]['kind']:
            g = offers[key]
            dates[key] = dict(refs=g['refs'], literals=[d['printed'] for d in g['dates']])
    return fields, dates


def application_pending(source, reads, groups):
    """A withheld cover still counts for the historical-work application check."""
    if source.p.get('reader_flow',0)<5:
        return False
    judge=reads['adjudicate']
    originals=candidates(reads)
    covers=[g for g in originals.values() if g['kind']=='document']
    if not info.deadline_questions(source, [*groups,*covers]):
        return False
    selected=source.p['scope_years']
    for ruling in judge.get('review_dates',[]):
        g=originals[ruling['offer']]
        if (ruling['kind']!='deadline' or set(info.years([g])).isdisjoint(selected)
                or not any(row['kind']=='deadline' and row['refs']==g['refs'] and row['dates']==g['dates']
                           for row in groups)):
            continue
        quote=C.norm(ruling['reason'])
        if quote!=C.norm(g['subject']) and any(c.isalpha() for c in quote) and any(
                ref.startswith('t') and quote in C.norm(source.location(ref)['text']) for ref in g['refs']):
            return False
    return True


def corroborate(s, reads, groups, trace, render, *, reconsider=False):
    """Targeted check of *new* proposals only. No reader values, votes, reasons or drafts."""
    from . import agent, agent_source, agent_review as review
    judge = reads['adjudicate']
    if judge.get('rejected') or judge.get('missing') or judge.get('stopped'):
        return
    fields, dates = challenges(reads)
    if reconsider:
        # A correction contradicted by another source reading goes back for a
        # decision. Supply the evidence and alternatives without resolving it here.
        fields = {}
        proof = {r['offer']:r for r in reads['corroborate'].get('review_dates',[])}
        proposals = {r['offer']:r for r in judge['review_dates']}
        original = candidates(reads)
        dates = {k:dict(d, original=original[k], proposal=proposals[k], check=proof[k])
                 for k,d in dates.items() if k in proof and proof[k]['kind'] in KINDS
                 and proof[k]['kind']!=proposals[k]['kind']}
    if not fields and not dates:
        return
    stage = 'adjudicate' if reconsider else 'independent'
    sid = f'agent.{len(trace)+1:03}'
    original = agent_source.Source(s.p,role=stage)
    refs = list(dict.fromkeys([ref for row in dates.values() for ref in row['refs']] +
                             [ref for rs in fields.values() for ref in rs]))
    output, views = original.open(list(dict.fromkeys(refs + original.cited_text(refs))))
    seen = sorted([*views, *output['text']])
    if sid not in groups:
        output['text'] = {k: ''.join(line for _,line in rows) for k,rows in output['text'].items()}
        data = dict(role=stage, source=original.overview(), results=output, delivered=seen,
                    turns_left=1, required=list(fields), roles=C.TYPES,
                    subjects={k[6:]:C.VOCAB[k[6:]] for k in fields if k.startswith('topic/')},
                    record_check=dates, locations=fields, correction=None, draft=None)
        if reconsider:
            data.update(reconsider=True, disputes={})
        return sid, stage, agent.body(original,stage,data,views,'',render,limit=3072)
    L.require(set(groups[sid])=={stage}, 'Missing independent correction check')
    answer = groups[sid][stage]
    trace.append(dict(section=sid, stage=stage, record_check=True, ranges=sorted(output['text']),
                      views=list(views), errors=output['errors'], structural_correction=False))
    saved = dict(rows={}, seen=seen, rejected=[], missing=[], coverage=[])
    if reconsider:
        judge['reconsider'] = saved
    else:
        reads['corroborate'] = saved
    if 'invalid' in answer or answer.get('inspect') or answer.get('_rejected'):
        saved['stopped'] = answer.get('invalid','Incomplete independent check')
        return
    for row in answer['findings']:
        key = review.key(row)
        if key not in fields or key in saved['rows'] or not row['reason'].strip():
            saved.update(rows={}, stopped='Unexpected or repeated confirmation')
            return
        try:
            row = dict(row, refs=original.select(row['refs'],seen))
            if key=='date':
                row['observations'] = review.date_observations(original,answer,seen)
            saved['rows'][key] = dict(row,evidence=review.validate(original,row,seen,judging=False))
        except ValueError as exc:
            saved['rejected'].append(dict(key=key, reason=str(exc), submitted=row))
    outcomes = answer.get('review_dates', [])
    if sorted(dates)==sorted(r['offer'] for r in outcomes):
        saved['review_dates'] = outcomes
    saved['missing'] = sorted(fields.keys()-saved['rows'].keys())
    if not reconsider and dates:
        return corroborate(s,reads,groups,trace,render,reconsider=True)
