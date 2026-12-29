"""Predict a requested PDF view once, before sealing. The model never proposes a field."""
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import re
import unicodedata

MODEL = Path(__file__).with_name('layout_v1.json')
PIN = '65bfcb25a69fb8114d7f74eb88efb5ec2508ee61c07bc21f3dc0c468d5ba4eac'
THRESHOLD = .84


@lru_cache(maxsize=1)
def model():
    raw = MODEL.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError('Changed PDF layout predictor')
    return json.loads(raw)


def stats(text):
    """The fitted feature order is fixed. No words or actual digit values are used."""
    shape = ''.join('A' if c.isalpha() else 'D' if c.isdecimal() else '\n' if c=='\n'
                    else ' ' if c.isspace() else 'P' if unicodedata.category(c).startswith('P')
                    else 'X' for c in text)
    lines = [line.strip() for line in shape.splitlines() if line.strip()]
    n = max(1, len(lines))
    width = len(shape.replace(' ', ''))
    values = [len(shape), width, n, width/n, sum(len(s)<=3 for s in lines)/n,
              sum(len(s)<=8 for s in lines)/n, sum('D' in s for s in lines)/n,
              sum('D' in s and 'A' not in s for s in lines)/n]
    for pattern in (r'A+',r'D+',r'D{4}',r'\bD\b',r'P+',r'X+',r' +',r'\n',r'\n *\n',
                    r'DP+D',r'D+PD+PD+',r'DDDD\W*P\W*D',r'DPDDDD',r'D\W+P\W*D',
                    r'D *\n *D',r'D *\n *P',r'P *\n *D',r'A *\n *A',r'P *\n *A',
                    r'D +D',r'P +D',r'D +P',r'D+A',r'A+D'):
        spans = re.findall(pattern, shape)
        values.extend((len(spans), sum(map(len, spans))/max(1,len(shape))))
    return values


def features(p):
    coverage, text = p['coverage'], p['excerpts']
    first, ocr = text['1'], coverage['ocr']
    return [int(1 in ocr), int(bool(ocr)), len(ocr)/coverage['pages'], len(first), len(text),
            sum(map(len, text.values())), len(coverage.get('flags',{}).get('1',[])),
            int(bool(p.get('register_date'))), len(p.get('number_rows',{}).get('1',())),
            len(p.get('meeting_candidates',())), len(coverage.get('headings',{}).get('1',()))
            ] + stats(first[:480]) + stats(first)


def probability(p):
    # Only numeric thresholds and leaf scores. The runtime needs no training packages.
    weights, values = model(), features(p)
    score = weights['baseline']
    for tree in weights['trees']:
        node = tree[0]
        while isinstance(node, list):
            feature, threshold, left, right = node
            node = tree[left if values[feature] <= threshold else right]
        score += node
    return 1 / (1 + math.exp(-score))


def eligible(p):
    from . import agent_source as source
    if (p.get('agent_policy') != source.V5 or p.get('compact_review') != 4 or p.get('focused_review') != 1
            or not p.get('require_year') or not p.get('scope_years')
            or p.get('format') != '.pdf' or p.get('bound',{}).get('archive')
            or p.get('nonbidder_run') or (p.get('listing_group') and not p.get('listing_context'))
            or p.get('date_warnings') or p.get('graphic_page') or p.get('cache_opening')
            or '1' not in p.get('excerpts',{}) or sum(map(len,p['excerpts'].values())) > source.MAX_CHARS):
        return False
    c = p.get('coverage', {})
    if (p.get('scan') or c.get('ocr') or not 1 <= c.get('pages',0) <= 4
            or c['pages'] != len(p['excerpts']) or any(not v.strip() for v in p['excerpts'].values())
            or p['bound'].get('external_publication')):
        return False
    if 'register_date' in p:
        listing = p['register_date']
        if (not isinstance(listing, dict) or not isinstance(listing.get('cells'), list)
                or not all(isinstance(cell, str) for cell in listing['cells'])
                or not listing.get('sha256') or not listing.get('document')
                or listing['document'] != p['bound'].get('sha')):
            return False
    return True


def attach(p, *, pilot=False):
    if (not pilot and os.environ.get('COLLECTION_LAYOUT_REVIEW') != '1') or not eligible(p):
        return
    try:
        preload=probability(p)>=THRESHOLD
    except (OSError,ValueError):
        return
    marker = dict(version=7,model=PIN,preload=preload)
    navigation = locate(p)
    if navigation is not None:
        marker['navigation'] = navigation
    p['layout_review'] = marker


ADAPTER = '65ff943858eae8ad0b30585344a3daf50485b23c1003ba73e55bda462cbe5c70'


def anchored(p, row):
    if (type(row) is not dict or set(row) != {'model','page','start','end','proof'}
            or row['model'] != ADAPTER or any(type(row[k]) is not int for k in ('page','start','end'))):
        return False
    text = p['excerpts'].get(str(row['page']), '')
    start,end = row['start'],row['end']
    if not 0 <= start < end <= len(text):
        return False
    passage = text[start:end].strip()
    return bool(passage) and hashlib.sha256(passage.encode()).hexdigest() == row['proof']


def locate(p):
    """An optional offline selector can point to text. Missing pointers imply nothing."""
    name = os.environ.get('DESK_HINTS')
    if not name:
        return
    try:
        hints = json.loads(Path(name).read_bytes())
        if type(hints) is not dict or hints.get('adapter') != ADAPTER:
            return
        candidates = hints['selection'][p['bound']['sha']]
        if type(candidates) is list and candidates and type(candidates[0]) is dict:
            row = dict(candidates[0],model=ADAPTER)
            if anchored(p,row):
                return row
    except (KeyError,ValueError,OSError,TypeError):
        return


def reference(source):
    row=source.p['layout_review'].get('navigation')
    if not row:
        return None
    page=row['page']
    offsets=source.lines[str(page)]
    lines=[n for n,(a,b) in enumerate(zip(offsets,offsets[1:]),1)
           if row['start'] < b and a < row['end']]
    if lines:
        return f't{page}:{lines[0]}-{lines[-1]}'


def valid(p):
    hint = p.get('layout_review')
    if type(hint) is dict and 'declared_run' in hint:
        run=hint['declared_run']
        if (type(run) is not int or run<=0 or p.get('nonbidder_run')!=run or 'use_search' in p):
            return False
        p={k:v for k,v in p.items() if k!='nonbidder_run'}
        hint={k:v for k,v in hint.items() if k!='declared_run'}
    return (type(hint) is dict and type(hint.get('version')) is int and hint['version']==7
            and hint.get('model')==PIN and type(hint.get('preload')) is bool
            and eligible(p) and (set(hint)=={'version','model','preload'} or
             set(hint)=={'version','model','preload','navigation'} and anchored(p,hint['navigation'])))


def pages(p):
    return (1,) if p['layout_review']['preload'] else ()


def main(p,data):
    return (bool(p.get('layout_review')) and 'turns_left' in data and not data.get('date_only')
            and not data.get('use_check') and data.get('correction') is not True)


PERIOD = """An explicitly named Hebrew year for the work (including a school year) itself denotes a period. Report fact/period with TWO overlapping Gregorian YYYY values in order, repeating the printed Hebrew year token for both. Copy the short period descriptor through the token as subject, cite original text. No exact endpoints required for this year precision. Never use this to resolve a meeting or issue day."""


def guidance(stage, data):
    parts = ['']
    if 'title' in data['required']:
        parts.append('Identify the whole work before its contents. A structural heading governing attendees, business and signatures outranks an individual subject even for a single-item meeting. Keep its qualifiers and identifiers. Never substitute a section, agenda item, referenced title or comparison table.')
    if 'role' in data['required']:
        parts.append('An actual briefing delivered by identified speakers to a recipient counts as a presentation even if details are withheld. For a formal panel administering its own competition, an explicitly executed procedural act at this sitting can also establish proceedings. An offer list or evaluation alone cannot. Cite a short continuous body phrase proving the distinction, with its text ref if available.')
        if stage != 'initial':
            parts.append('Look for attributed speech at this sitting. A speaker heading introducing a substantive explanation to the assembled body can record a presentation without a speech verb. Distinguish a signature, a written recommendation or a bare result.')
        if stage!='adjudicate':
            parts.append('For meetings give context separately before classifying. body=short verbatim convening body, proceedings=how the sitting is recorded, procedure=process actually administered here. For each supply a literal quote from delivered text and its t ref. Describe uncertainty with empty strings. No meeting: empty fields. Substantive subjects belong in topics independent of type. Never infer a formal competition from prices or number of offers.')
    if 'date' in data['required']:
        parts.append('If extraction obscures a possible governing date, request the relevant pN.image in inspect with reason in notes before abstaining. Compare the original and listing identifiers BEFORE using a register year. State both numbers if present. A different serial, even swapped digits with identical day and month, blocks corroboration. Do not import its year. A full date heading a single record with attendees may date that sitting. Check placement and competing dates. Never use a detached dateline alone. Preserve independently established information dates even if the governing date is ambiguous.')
    if data.get('subject_checks') and stage == 'adjudicate':
        parts.append('For each assigned topic first cite the decisive phrase in printed. Name the specific registry function the work actually performs or explicitly targets. Could the cited activity be fully explained by a narrower function without this additional one? Explain in reason before status. If yes and no separate evidence establishes this function, reject it. Objects of study, professional qualifications, possible consequences or institutional setting alone cannot prove a service. A stated sector objective, investment in its dedicated resource or conditional duty can qualify. Preserve secondary coverage with essential=false. Never add unassigned IDs.')
    elif data.get('subjects') and stage=='independent':
        parts.append('Audit by function. Read every item, condition, correction and allocation. For each check separately the service bought, stated purpose, assigned duties, oversight and administration. Cite a concrete action per supported definition. Report secondary coverage even if conditional. Do not infer the means of a generic improvement, a policy objective from the object studied, or a downstream project from preliminary advice. Public works require the works or system itself to be specified. Count dedicated facilities for their sector as well. Separate operational staffing from institutional governance. For corrections include the actual subject and change of record. Never infer a mandate just from a department.')
    elif data.get('subjects'):
        parts.append('Check both the explicit public objective and the means used. A stated objective supports its own sector but cannot establish an unspecified method. Improving a sector-specific resource concerns that service as well as the project. Public facilities include operations. Infrastructure needs actual public works, their engineering, installed systems or utilities. Routine supplies and private upkeep alone do not qualify. Governance needs institutional policy, powers, changes to organizational structure or appointments. Distinguish an institutional change from staffing an operational task. A gathering objective, venue or provider cannot establish its content. Require an actual cultural or leisure offering for culture. Read abbreviations in context, including mental health services. Public safety includes explicit prevention of danger or violence and emergency operations. Separate a concrete assignment from a generic availability clause.')
    if stage!='adjudicate':
        parts.append('sitting_acts: group distinct acts decided or performed AT this meeting by identical date and refs. Give the printed meeting day and its verified ISO value once. Include the date and act citations. For subjects copy one short, continuous identifying phrase per action verbatim from the body, including table rows. Exclude vague headings and generic briefing statements. [] if no verified meeting day or no confirmed act. Use information_dates for all other dates: event for separate actions, deadline for due dates. Never attach a meeting date to a referenced, planned or earlier act. Preserve separate opening and disposition acts. No register refs in facts. Keep each reason brief and specific.')
    if data.get('speech_location'):
        parts.append('speech_location is a fallible navigation clue to a possible presentation. Independently verify against the delivered original. Never cite a hint.')
    if any(pair.get('kind')=='sitting' for pair in data.get('measurement_pairs',{}).values()):
        parts.append('For sitting pairs require the SAME specific act performed or decided here. Check both phrases against the cited pages. Reject mere shared subjects, dates, venues or plans. Choose left when both quotations are equally supported, including identical wording. Use unresolved only for uncertain support or different acts. One-to-one matches only.')
    if data.get('action_pages'):
        parts.append('Read action_pages independently. In information_dates give only independently supported material acts with verbatim subjects and exact dates and citations. Separate deadlines. Omit uncertain facts.')
    if any('dateline' in pair for pair in data.get('measurement_pairs',{}).values()):
        parts.append('Resolve a short action date only on the same act, role and separate full dateline. Explain the exact century anchor.')
    return '\n'.join(parts)
