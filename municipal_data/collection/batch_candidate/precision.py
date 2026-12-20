"""Local policy for newly sealed Verified fields packets. Never reads evaluation data."""
from collections import defaultdict
import re

PREVIOUS='classification-2'
POLICY='classification-3'
DOCUMENT='investigation-2'
DEPENDENCIES='investigation-3'
RANGES='investigation-4'
FEEDBACK='investigation-5'
RECOVERY='investigation-6'
DOCUMENT_POLICIES=(DOCUMENT,DEPENDENCIES,RANGES,FEEDBACK,RECOVERY)
SCOPES=('classification','outside_section','missing_annex','detail','optional_topic',
        'transcription','restriction','unreadable','unknown')

INSTRUCTIONS="""
Report essential_topics as IDs whose omission could change document identity, purpose,
disposition, date or eligibility. For any such risk also flag the affected field. Where
a page image repeats, inspect it once in its printed order. Account for EACH assigned
unit. For coverage on a shared image give locator, a unique verbatim fragment in that
unit, otherwise empty. For a topic on a shared image use an exact quote unique to its
own unit. A neighboring row, heading or agenda item is never evidence for another.
Do not rely on damaged extraction. Always verify the original where provided.
For every warning give scope, subjects (affected topic IDs), literal (short exact
source excerpt, empty if unavailable), and pages (decimal physical PDF page strings
ONLY for outside_section, otherwise []). Separate distinct limitations. The PDF
page_assignments index describes routing only. Never infer another section's content.
Use outside_section only for specified physical pages outside your assignment, never
for missing attachments. Use missing_annex for absent referenced supplementary material
only if no classification depends on it. Use detail for a discrepancy limited to an
individual decision, optional_topic for uncertain subjects safe to omit, transcription
for damaged text with legible original. These scopes require no restriction downstream
and cannot affect any essential field or the support of other claims. Use restriction
if downstream use must be limited, unreadable for illegibility, classification for
essential field issues including date or publisher observations, unknown for doubt.
A municipal host need not appear in print. Verify issuer separately. Never infer
annex contents, adoption, individual amounts or missing dates."""


def active(p):
    return p.get('resolution_policy') in (PREVIOUS,POLICY)


def revised(p):
    return p.get('resolution_policy')==POLICY


def document_only(p):
    return p.get('investigation_policy') in DOCUMENT_POLICIES


def range_proof(p):
    return p.get('investigation_policy') in (RANGES,FEEDBACK,RECOVERY)


def feedback(p):
    return p.get('investigation_policy') in (FEEDBACK,RECOVERY)


def recovery(p):
    return p.get('investigation_policy')==RECOVERY


def new_reads(p):
    return revised(p) or p.get('read_policy')==POLICY


def prepare(p):
    sections={}
    for sid,s in p['sections'].items():
        refs=list(dict.fromkeys(r for u in s['keys'] for r in p['atoms'][u]['refs']))
        sections[sid]=dict(s,warning_refs=refs,precision=True)
    return dict(p,resolution_policy=PREVIOUS if p.get('resolution_policy')==PREVIOUS else POLICY,
                sections=sections)


def complete(p):
    keys=[u for s in p['sections'].values() for u in s['keys']]
    if sorted(keys)!=sorted(p['atoms']) or not all(s.get('precision') for s in p['sections'].values()):
        return False
    if revised(p):
        native=[r for a in p['atoms'].values() for r in a['refs'] if r in p['spans']]
        if len(native)!=len(set(native)) or p['spans'].keys() & p['images'].keys():
            return False
    if p['format']!='.pdf':
        return True
    if {a['unit'] for a in p['atoms'].values()}!=set(range(1,p['coverage']['units']+1)):
        return False
    if any(isinstance(plan,dict) and ref!=f"p{plan.get('page')}.image"
           for ref,plan in p['images'].items()):
        return False
    if revised(p) and any(isinstance(plan,dict) and ref!=f"p{plan.get('page')}.image"
                          for ref,plan in p['proof_images'].items()):
        return False
    for atom in p['atoms'].values():
        view=f"p{atom['unit']}.image"
        if set(atom['refs']) & p['images'].keys()!=({view} & p['images'].keys()):
            return False
    return True


def units(p,ref):
    return [u for u,a in p['atoms'].items() if ref in a['refs']]


def space(text):
    return ' '.join(text.split())


def same_value(field,a,b):
    """Formatting of a descriptive subtype is separate from its literal evidence."""
    if field=='subtype' and all(re.fullmatch(r'[a-zA-Z0-9]+(?:[_\s-][a-zA-Z0-9]+)*',v)
                                for v in (a,b)):
        return re.split(r'[_\s-]',a.lower())==re.split(r'[_\s-]',b.lower())
    return space(a)==space(b)


def matches(text,submitted,*,whole=True):
    """Yield original character ranges, including overlapping occurrences. Never join words."""
    tokens=submitted.split()
    if not tokens:
        return
    pattern=r'\s+'.join(map(re.escape,tokens))
    if whole and re.match(r'\w',tokens[0]):
        pattern=r'(?<!\w)'+pattern
    if whole and re.search(r'\w$',tokens[-1]):
        pattern+=r'(?!\w)'
    for m in re.finditer('(?=('+pattern+'))',text):
        start,end=m.span(1)
        yield dict(start=start,end=end,literal=text[start:end],submitted=submitted,
                   normalized=text[start:end]!=submitted)


def match(text,submitted):
    found=matches(text,submitted)
    first=next(found,None)
    return first if next(found,None) is None else None


def anchor(p,ref,literal):
    """A native reference owns its passage. For a shared image check every sibling."""
    if ref in p['spans']:
        return match(p['spans'][ref],literal)
    if ref not in p['images'] or sum(c.isalnum() for c in literal)<4:
        return None
    owners=units(p,ref)
    if len(owners)==1:
        # An unshared scan locates a unit, never an offset or a verified transcription.
        return dict(unit=owners[0],literal=literal,submitted=literal,visual_only=True)
    hits=(dict(hit,unit=u,passage=r) for u in owners for r in p['atoms'][u]['refs']
          if r in p['spans'] for hit in matches(p['spans'][r],literal))
    first=next(hits,None)
    return first if next(hits,None) is None else None


def located(p,ref,literal,unit):
    """A shared view locates a unit only via a unique, intact local fragment."""
    if revised(p):
        if ref not in p['atoms'][unit]['refs']:
            return False
        if not literal and (ref not in p['images'] or len(units(p,ref))==1):
            return True
        hit=anchor(p,ref,literal)
        return bool(hit and hit.get('unit',unit)==unit)
    if ref not in p['images'] or not active(p):
        return True
    owners=units(p,ref)
    if len(owners)<=1:
        return True
    if sum(c.isalnum() for c in literal)<4:
        return False
    hits=[u for u in owners for r in p['atoms'][u]['refs'] if r in p['spans']
          for _ in re.finditer(r'(?<!\w)'+re.escape(literal)+r'(?!\w)',p['spans'][r])]
    return hits==[unit]


def essential(answers):
    return {'topic/'+t for stage in ('initial','independent')
            for t in answers[stage].get('essential_topics',[])}


def partition(p,answers,same,conflicts,notes):
    """Keep exclusions auditable. Neither weak support nor a proposal fills the minimum."""
    from .contract import VOCAB
    required=essential(answers)
    flagged={'topic/'+t for w in notes if w.get('scope')=='optional_topic' for t in w['subjects']}
    keys={n['claim'] for n in notes if n['kind']=='unbound topic'} | {
        k for k in conflicts if k.startswith('topic/')} | flagged | {
        k for k in same if k.startswith('topic/new.')}
    # Without an independent anchor an actual pair of competing citations may
    # determine eligibility. Never ask a judge to invent a second reading.
    stable=any('topic/'+t in same and 'topic/'+t not in flagged for t in VOCAB)
    for k in sorted(keys):
        pair=conflicts.get(k,{})
        if (len(pair)==2 and k not in flagged and k[6:] in VOCAB and
                (k in required or not stable and not answers.get('_other_anchor'))):
            continue
        rows={s:[c for c in answers[s]['claims'] if c['field']=='topic' and 'topic/'+c['value']==k]
              for s in ('initial','independent')}
        conflicts.pop(k,None)
        same.pop(k,None)
        reason=('Unregistered proposal. No classification authority' if k.startswith('topic/new.') else
                'Explicit uncertainty about subject support' if k in flagged else
                'No admissible citation' if not pair else
                'No independent corroboration' if len(pair)<2 else 'No common original citation')
        notes.append(dict(kind='withheld topic',claim=k,readings=rows,reason=reason))


def subjects(p,section,answers,notes):
    """Offer a registration question only for one paired matter at the same cited site.

    A rejected word fragment can point to a question, never supply its answer. Both
    independent dispositions must identify that very passage as substantive.
    """
    from .contract import READS,VOCAB,coverage
    withheld={w['claim'] for w in notes if w['kind']=='withheld topic'}
    required=essential(answers)
    uncertain={t for a in READS for w in answers[a]['uncertain']
               if w.get('scope')=='optional_topic' for t in w['subjects']}
    pairs=[coverage(answers[a],section) for a in READS]
    candidates=[]
    for unit in section['keys']:
        rows=[side[unit] for side in pairs]
        ref=rows[0]['source']
        if not all(row['status']=='topic' and row['source']==ref and
                   located(p,ref,row['locator'],unit) for row in rows):
            continue
        choices=[]
        for stage,row in zip(READS,rows):
            claims=[c for c in answers[stage]['claims'] if c['field']=='topic' and
                    c['value'] in row['topics'] and 'topic/'+c['value'] in withheld and
                    c['value'] not in uncertain and c['source']==ref]
            essential_here=[c for c in claims if 'topic/'+c['value'] in required]
            if essential_here:
                claims=essential_here
            if len(claims)!=1:
                break
            c=claims[0]
            if (sum(x.isalnum() for x in c['quote'])<4 or
                    c['value'] not in VOCAB and not re.fullmatch(r'new\.[a-z][a-z0-9_]{1,60}',c['value'])):
                break
            if ref in p['spans']:
                if len(list(matches(p['spans'][ref],c['quote'],whole=False)))!=1:
                    break
            elif ref not in p['images'] or not located(p,ref,c['quote'],unit):
                break
            choices.append(c)
        if len(choices)!=2 or not any(c['value'].startswith('new.') for c in choices):
            continue
        ids={c['value'] for c in choices}
        fields={'topic/'+t for t in ids}
        if not fields.intersection(required) or any(sum(c['field']=='topic' and c['value'] in ids
                for c in answers[s]['claims'])!=1 for s in READS):
            continue
        if ref in p['images'] and space(choices[0]['quote'])!=space(choices[1]['quote']):
            continue
        registered=ids & VOCAB.keys()
        candidates.append(dict(kind='registration',unit=unit,source=ref,fields=sorted(fields),
                               proposals=choices,readings=rows,
                               options={k:VOCAB[k] for k in sorted(registered or VOCAB)}))
    return [q for q in candidates if not any(other is not q and set(other['fields']) & set(q['fields'])
                                             for other in candidates)]


def limited(p,section,answers,same,w,registrations,unit,rows):
    """Bound limitations by independent coverage. Pending registration remains a gate."""
    from .contract import READS,coverage
    scope,src=w['scope'],w['source']
    atom=p['atoms'][unit]
    image=f"p{atom['unit']}.image"
    visual=image in atom['refs'] and all(any(v['source']==image and v['legible']
            for v in answers[s]['visuals']) for s in READS)
    if not all(row['status'] in ('topic','repetitive') for row in rows):
        return
    groups={k:q for q in registrations for k in q['fields']}
    def subjects(ids):
        return {tuple(groups[k]['fields']) if k in groups else (k,) for k in ('topic/'+t for t in ids)}
    affected=subjects(w['subjects'])
    fields=sorted(g[0] for g in affected if g[0] not in groups)
    if not affected or not all(same.get(k,{}).get('corroboration') for k in fields):
        return
    pending=[groups[g[0]] for g in sorted(affected) if g[0] in groups]
    local=[subjects(row['topics']) for row in rows]
    shared=affected<=local[0]&local[1]
    linked=dict(unit=unit,readings=rows,supported_fields=fields,
                pending_subjects=[q['fields'] for q in pending],
                subject_sources=sorted({q['source'] for q in pending}))
    if scope=='transcription' and w['kind']=='extraction_defect' and visual and src==image:
        if (atom['refs']==[image] and shared and local[0]==local[1] and
                all(r['source']==image and r['status']=='repetitive' for r in rows)):
            w.update(**linked,state='observed',impact='text_only',independent_sources=[image],
                     consequence='Both readers covered the repeated original. No native text supplied.')
        return
    if not w.get('anchor'):
        return
    if scope=='transcription' and shared and not pending and all(
            c['source']==image for k in fields for c in (same[k],same[k]['corroboration'])):
        return  # The existing direct image rule below already checks both citations.
    if scope=='missing_annex' and w['field']=='topic' and w['kind'] in ('caution','missing') and shared:
        other=READS[1-READS.index(w['stage'])]
        pair=[v for v in answers[other]['uncertain'] if v['scope']==scope and v['source']==src and
              v['field']=='topic' and v['kind'] in ('caution','missing') and not v['pages'] and
              subjects(v['subjects'])==affected and space(v['literal'])==space(w['literal'])]
        if len(pair)==1:
            w.update(**linked,state='observed',impact='observation',corroboration=pair[0],
                     consequence='Both readers scope the absent supplement outside classification. Contents unknown.')
        return
    if scope=='detail' and shared and pending and w['kind'] in ('conflict','caution','source_defect'):
        w.update(**linked,state='for adjudication',impact_choices=['observation','decision_only'])
        return
    if (not visual or not all(r['source']==image for r in rows) or
            scope not in ('transcription','detail') or scope=='transcription' and
            (src not in p['spans'] or w['kind']!='extraction_defect') or
            scope=='detail' and (src!=image or w['kind'] not in ('caution','source_defect','conflict'))):
        return
    # Different references may describe an order problem. Require two anchored reports
    # in this unit and coverage on this page before asking for an original judgment.
    reports=[]
    for s in READS:
        alerts=[v for v in answers[s]['uncertain'] if v['scope']=='transcription' and
                v['kind']=='extraction_defect' and v['field']=='topic' and not v['pages'] and
                v['source'] in atom['refs'] and v['source'] in p['spans'] and
                sum(c.isalnum() for c in v['literal'])>=4 and anchor(p,v['source'],v['literal']) and
                affected<=subjects(v['subjects'])]
        if len(alerts)!=1:
            return
        reports.extend(alerts)
        covered={t for u,row in coverage(answers[s],section).items() if image in p['atoms'][u]['refs']
                 and row['status'] in ('topic','repetitive') for t in row['topics']}
        if not affected<=subjects(covered):
            return
    if subjects(reports[0]['subjects'])!=subjects(reports[1]['subjects']):
        return
    w.update(**linked,state='for adjudication',original=image,defects=reports,
             impact_choices=['text_only'] if scope=='transcription' else ['observation','decision_only'])


def warning(p,section,answers,same,w,registrations=()):
    """Only structured, anchored claims can narrow a discrepancy's effect."""
    scope=w.get('scope')
    src=w.get('source')
    field=w['field']
    if scope in ('restriction','unknown','unreadable') or scope!='outside_section' and w.get('pages'):
        w.update(state='blocked',consequence='Unbounded impact or required downstream restriction')
        return
    if revised(p) and w.get('literal'):
        w['anchor']=anchor(p,src,w['literal'])
        if not w['anchor'] or sum(c.isalnum() for c in w['literal'])<4:
            w.update(state='blocked',consequence='Invalid or ambiguous warning citation')
            return
    if (scope=='classification' and field=='date' and w['kind']=='missing'
            and same.get('date',{}).get('value','').startswith('meeting:')
            and all(answers[s]['meeting_status']=='dated' and any(
                n['role']=='signature' and n['source']==src and not n['value']
                for n in answers[s]['date_notes']) for s in ('initial','independent'))):
        w.update(state='observed',impact='informational',supported_fields=['date'],
                 consequence='Separate signature date remains unknown. Meeting date checked independently.')
        return
    if field=='publisher' and w['kind']=='missing' and scope in (None,'classification'):
        host=same.get('publisher',{})
        if (p['bound']['published'] and host.get('source')=='publisher' and
                host.get('corroboration',{}).get('source')=='publisher'):
            w.update(state='observed',impact='informational',supported_fields=['publisher'],
                     consequence='Authenticated hosting only. Printed issuer still required.')
        return
    if scope in (None,'classification'):
        return
    if revised(p):
        w['require_citation']=True
    w.update(state='blocked',consequence='Insufficient independent evidence of limited impact')
    if field not in ('decision','topic'):
        return
    if scope=='outside_section':
        if (field=='topic' and w['kind']=='missing' and p['format']=='.pdf' and w['pages']
                and all(re.fullmatch('[1-9][0-9]{0,5}',x) for x in w['pages'])):
            w.update(state='check assignment')
        return
    if w['pages'] or (not w['subjects'] and scope!='missing_annex') or (scope=='optional_topic' and
            any('topic/'+t in essential(answers) for t in w['subjects'])):
        return
    owners=[u for u in section['keys'] if src in p['atoms'][u]['refs']]
    literal=w['literal']
    if revised(p):
        if not literal and not (scope=='transcription' and src in p['images']):
            return
    elif sum(c.isalnum() for c in literal)<4 or src in p['spans'] and p['spans'][src].count(literal)!=1:
        return
    owners=[u for u in owners if located(p,src,literal,u)]
    if len(owners)!=1:
        return
    unit=owners[0]
    from .contract import coverage,READS
    rows=[coverage(answers[stage],section)[unit] for stage in READS]
    subjects=set(w['subjects'])
    local=[set(r['topics']) for r in rows]
    fields=sorted('topic/'+t for t in subjects)
    if scope=='optional_topic':
        if (field=='topic' and w['kind'] in ('caution','conflict')
                and subjects<=local[0]|local[1] and all(r['status']!='unresolved' for r in rows)):
            w.update(state='observed',impact='informational',unit=unit,
                     consequence='Uncertain subjects excluded. No inference of absence.',readings=rows)
        return
    if revised(p):
        limited(p,section,answers,same,w,registrations,unit,rows)
        if w['state']!='blocked':
            return
    if not subjects<=local[0]&local[1] or not all(k in same for k in fields):
        return
    if scope=='transcription':
        img=f"p{p['atoms'][unit]['unit']}.image"
        if (w['kind']=='extraction_defect' and src in p['spans'] and img in p['atoms'][unit]['refs']
                and all(c['source']==img for k in fields for c in (same[k],same[k]['corroboration']))):
            w.update(state='observed',impact='text_only',supported_fields=fields,
                     independent_sources=[img],unit=unit,readings=rows,
                     consequence='Use corroborated original view only. Exclude damaged text.')
        return
    if (scope=='missing_annex' and (field!='topic' or w['kind']!='missing') or
            scope=='detail' and w['kind'] not in ('conflict','caution','source_defect')):
        return
    other='initial' if w['stage']=='independent' else 'independent'
    matches=[u for u in answers[other]['uncertain'] if u.get('scope')==scope and
             u['field']==field and u['source']==src and (space(u['literal'])==space(literal)
             if revised(p) else u['literal']==literal) and
             not u['pages'] and set(u['subjects'])==subjects]
    if len(matches)==1:
        w.update(state='observed',impact='observation',unit=unit,supported_fields=fields,
                 corroboration=matches[0],readings=rows,consequence=(
                     'Referenced annex unavailable. Its contents cannot support any claim.' if scope=='missing_annex' else
                     'Detail unresolved. No individual outcome or downstream restriction inferred.'))
    elif scope=='detail':
        w.update(state='for adjudication',supported_fields=fields,unit=unit,readings=rows,
                 impact_choices=['observation','decision_only'])


def visual_checks(p,claims,issues):
    """Only a new, explicit image judgment can replace damaged native support."""
    from . import resolution as R, passage_proof as P
    seen=set()
    for v in list(issues):
        w=v.get('warning',{})
        if w.get('scope')!='transcription' or not w.get('defects'):
            continue
        img=w['original']
        damaged=P.citation_parts(p,{},[d['source'] for d in w['defects']])
        parts={k for keys in damaged.values() for k in keys}
        for key in w['supported_fields']:
            c=claims.get(key,{})
            b=c.get('corroboration')
            if not b or key in seen or c['section']!=v['section'] or b['source']!=c['source']:
                continue
            ref=c['source']
            if (ref not in p['spans'] or ref not in p['atoms'][w['unit']]['refs'] or
                    any(c['value'] not in row['topics'] for row in w['readings']) or
                    parts.isdisjoint(P.citation_parts(p,{key:c})[ref])):
                continue
            short,long=sorted([c['quote'],b['quote']],key=len)
            if not match(long,short) or not located(p,img,long,w['unit']):
                continue
            seen.add(key)
            issues.append(R.issue('original/'+key,v['section'],[key],[img],unit=w['unit'],
                outcome='requires_adjudication',dependencies=[img],readings=w['readings'],
                visual_claim=dict(c),visible_quote=long,options={'confirmed':'Both readings supported on original'}))


def reconcile(p,ledger,issues):
    """Reconcile only explicit page assignments against both completed unit readings."""
    from .contract import disposition_refs
    pages=defaultdict(list)
    for sid,section in p['sections'].items():
        for u in section['keys']:
            pages[str(p['atoms'][u]['unit'])].append((sid,u))
    for v in issues:
        w=v.get('warning',{})
        if w.get('state')!='check assignment':
            continue
        checked={}
        for page in sorted(set(w['pages'])):
            for sid,u in pages[page]:
                row=ledger[sid][u]
                pair=row['readings']
                refs=p['atoms'][u]['refs']
                if (sid==v['section'] or len(pair)!=2 or row['status']=='unresolved'
                        or any(r['status']=='unresolved' or not disposition_refs(r,refs) for r in pair)
                        or any(x['section']==sid and x['outcome']=='blocked'
                               and x.get('warning',{}).get('scope')!='outside_section' for x in issues)):
                    break
                checked[u]=dict(section=sid,readings=pair)
            else:
                if pages[page]:
                    continue
            break
        else:
            v.update(outcome='resolved',checked=checked,reason='Both readings cover every referenced external unit')
            w.update(state='resolved',consequence='Outside this assignment only. No missing evidence inferred.')
            continue
        w.update(state='blocked',consequence='Missing, unreadable, local or conflicting page assignment')


def other_anchor(p,readings,sid):
    """Use only the two original reads, never a later verdict, for request identity."""
    from . import contract as C
    for other,s in p['sections'].items():
        if other==sid:
            continue
        pair=readings.get(other,{})
        if any(not pair.get(stage) or '_rejected' in pair[stage] for stage in C.READS):
            continue
        same,_,_=C.compare(p,dict(pair,_other_anchor=True),s)
        if any('topic/'+t in same for t in C.VOCAB):
            return True
    return False


def finalize(p,readings,claims,ledger,result):
    """Preserve excluded local evidence even where another unit supports the same ID."""
    from . import resolution as R,contract as C
    issues=result['resolution_issues']
    reconcile(p,ledger,issues)
    for sid in p['sections']:
        for k in sorted(essential(readings[sid])):
            local=[v for v in issues if v['section']==sid and k in v['fields']]
            if any(v.get('proposals') and (v['outcome']=='requires_adjudication' or
                   v['outcome']=='adjudicated' and v['registered'] in claims and
                   v['registered'][6:] in ledger[sid][v['unit']]['topics']) for v in local):
                continue
            declared=all(any(c['field']=='topic' and c['value']==k[6:] for c in readings[sid][s]['claims'])
                         for s in C.READS)
            pending=any(v['outcome']=='requires_adjudication' for v in local)
            supported=k in claims and any(k[6:] in row['topics'] for row in ledger[sid].values())
            if (k[6:] not in C.VOCAB or not declared or not (supported or pending)
                    or any(v['outcome']=='withheld' for v in local)):
                refs=[r for v in local for r in v['sources']]
                issues.append(R.issue('essential/'+k,sid,[k],refs,reason='Essential subject lacks local support'))
    omitted={k[6:] for v in issues if v['outcome']=='withheld'
             for k in v['fields'] if k.startswith('topic/') and k not in claims}
    proposals={t for t in omitted if re.fullmatch(r'new\.[a-z][a-z0-9_]{1,60}',t)}
    result.update(withheld_topics=sorted(omitted-proposals),excluded_proposals=sorted(proposals),
                  topic_coverage='partial' if any(v['outcome']=='withheld' for v in issues) else 'reviewed')


def explain(issues,readings):
    for v in issues:
        w=v.get('warning',{})
        v.setdefault('impact',w.get('impact') or (
            'optional subject' if v['outcome']=='withheld' else 'classification'))
        if 'readings' not in v and 'alternatives' not in v and 'candidate' not in v:
            v['readings']={}
            for sid,pair in readings.items():
                if v['section'] not in ('document',sid) or not {'initial','independent'}.intersection(pair):
                    continue
                for stage in ('initial','independent'):
                    a=pair.get(stage)
                    v['readings'][sid+'/'+stage]=None if not a else [
                        c for c in a['claims'] if c['field']!='topic' and c['field'] in v['fields'] or
                        c['field']=='topic' and 'topic/'+c['value'] in v['fields']]
        v.setdefault('reason',(v.get('judgment') or {}).get('reason') or w.get('reason') or {
                         'requires_adjudication':'Independent readings require a source judgment',
                         'adjudicated':'Original evidence adjudicated',
                         'blocked':'Required original evidence is incomplete or conflicting'
                     }.get(v['outcome'],'See linked original evidence'))


def optional_keys(p,readings,claims,issues):
    """A dependency of a mandatory field or preserved warning is never optional."""
    required=set().union(*(essential(readings[sid]) for sid in p['sections']))
    for v in issues:
        required.update(v.get('warning',{}).get('supported_fields',[]))
        if v.get('registered'):
            required.add(v['registered'])
    return {k for k in claims if k.startswith('topic/') and k not in required}


def exclude(p,claims,ledger,issues,keys,reason):
    from . import resolution as R
    for k in sorted(keys):
        c=claims.pop(k)
        refs=[x['source'] for x in (c,c.get('corroboration')) if x]
        issues.append(R.issue('evidence/'+k,c['section'],[k],refs,outcome='withheld',
                              candidate=c,reason=reason))
        for section in ledger.values():
            for row in section.values():
                if c['value'] in row['topics']:
                    row['topics'].remove(c['value'])
                    if not row['topics'] and row['status']=='topic':
                        row['status']='reviewed_partial'


def proof_exclusions(p,readings,claims,ledger,result,proof,label,proposals):
    """Re-evaluate optional claims after the last evidence check, keeping the request scope immutable."""
    from . import passage_proof as P
    issues=result['resolution_issues']
    optional=optional_keys(p,readings,claims,issues)
    failed=set()
    for k in optional:
        parts=P.citation_parts(p,{k:claims[k]})
        if (P.unverified(p,{k:claims[k]},proof) and
                all(part in proof['accepted'] for keys in parts.values() for part in keys)):
            failed.add(k)
    if not failed or not any('topic/'+t not in failed for t in label['topics']):
        return
    exclude(p,claims,ledger,issues,failed,'Original passage not independently verified unchanged')
    result.update(topic_coverage='partial',withheld_topics=sorted(set(result['withheld_topics'])|
                  {k[6:] for k in failed}))
    label['topics']=[t for t in label['topics'] if 'topic/'+t not in failed]
    proposals[:]=[t for t in proposals if 'topic/'+t not in failed]
    import ledger as L
    label['evidence']=L.encode(claims)
