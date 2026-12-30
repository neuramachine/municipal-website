"""Fold independent, source-backed judgments into the existing Desk approval contract."""
import re
from datetime import date

import ledger as L
from . import reader_flow, record_review
import review
from . import information_dates, contract as C, document as D, agent_source as source

REQUIRED = ('decision', 'municipality', 'publisher', 'issuer', 'relationship', 'role',
            'title', 'subtype', 'purpose', 'date', 'use')
BOUND = ('municipality', 'publisher')
GOVERNMENT_ATTRIBUTION = 'Government original requires a verified issuer and municipal relationship'
MUNICIPAL_EVIDENCE = 'Independent original readings did not verify the municipal relationship'
INTERPRETED = tuple(k for k in REQUIRED if k not in BOUND)
OPTIONS = dict(decision=('retain', 'exclude'), relationship=('municipal', 'external_context'),
               role=C.TYPES, use=('clear', 'description_only', 'restricted'))


def reported_limit(options):
    return any(r['value'] in ('restricted', 'description_only') for r in options)


def provenance(p, reads=None):
    b = p['bound']
    external=source.external_pdf(p)
    L.require(source.authenticated(b,external=external), 'Conflicting municipal provenance')
    if external:
        record=b['external_publication']
        claims=dict(publisher=dict(field='publisher',value=record['publisher_host'],sources=['publisher'],
                    verified_by=['provenance'],evidence=dict(publisher=record),
                    reason=('Verified delivery of these bytes from this host. Issuer and jurisdiction checked separately.'
                            if record.get('review_only') else
                            'Verified government delivery of these bytes. Issuer and jurisdiction checked separately.')))
        evidence={}
        for stage in C.READS:
            rows=reads[stage]['rows']
            relation=rows.get('relationship',{})
            decision=rows.get('decision',{})
            if (relation.get('status')!='supported' or relation.get('value')!='external_context'
                    or decision.get('status')!='supported' or decision.get('value')!='retain'
                    or not decision.get('evidence') or not relation.get('reason','').strip()):
                return claims
            # JSON persistence sorts the evidence map. Only the reader's
            # ordered references retain the order used in the signed claim.
            locations = relation['evidence']
            refs = relation['refs']
            L.require(len(refs) == len(locations) and set(refs) == locations.keys(),
                      'Changed municipal relationship evidence')
            named={k:locations[k] for k in refs if k.startswith('t')
                   and source.authority_named(record['registered_name'],locations[k]['text'],
                                              separators=p.get('compact_review',0)>=4)}
            if not named:
                return claims
            evidence.update(named)
        claims['municipality']=dict(field='municipality',value=b['city'],sources=list(evidence),
            verified_by=list(C.READS),evidence=evidence,
            reason='Both original readings independently cited the municipal relationship.')
        return claims
    return {k: dict(field=k, value=b['city'], sources=['publisher'], verified_by=['provenance'],
                    evidence=dict(publisher=b['published']),
                    reason='Authenticated municipal hosting of these exact bytes. Issuer checked separately.')
            for k in BOUND}


def named_date(stamp, literal):
    """Check a single observed date token, never search disconnected numbers on a page."""
    # Allow one connecting word on either side of a named month. Keep the day,
    # month and four-digit year in source order. Two month names are ambiguous.
    parts = literal.casefold().split()
    if not 4 <= len(parts) <= 5 or not re.fullmatch(r'\d{1,2}',parts[0]) or parts[-1]!=stamp[:4]:
        return False
    words = [part.removesuffix(',') for part in parts[1:-1]]
    if not all(s.isalpha() and len(s)<=12 for s in words):
        return False
    months = [i for i,w in enumerate(words) if any(w==name.casefold() for names in D._MONTHS for name in names)]
    return (len(months)==1 and (len(words)==2 or months[0]==1)
            and D.dated_line(stamp, ' '.join((parts[0],words[months[0]],parts[-1])), full_year=True))


def check_date(value, evidence, printed, *, legacy=False, observations=(), extended=False):
    """Calendar syntax and explicit century only. The readers determine the date's function."""
    basis, stamp = C.date_parts(value)
    L.require(stamp and basis in ('meeting', 'issued', 'reporting'), 'Invalid calendar date or period')
    ranges = [(k, v['text']) for k, v in evidence.items() if k.startswith('t')]
    if 'register_date' in evidence:
        full=evidence['register_date']['printed']
        # The official row corroborates a century only. The original still supplies
        # the date, its function and its location, separately for each reader.
        L.require(basis in ('meeting','issued') and re.fullmatch(r'\d{1,2}[-./]\d{1,2}[-./]\d{2}',printed)
                  and D.dated_line(stamp,full,full_year=True) and D.dated_line(stamp,printed,full),
                  'Municipal register does not corroborate this date')
        for obs in observations:
            if not (obs['century'] and obs['function']==basis and obs['printed']==printed
                    and obs['reason'].strip()):
                continue
            for key,text in ranges:
                if key in obs['refs'] and re.search(r'(?<!\d)'+re.escape(printed)+r'(?!\d)',text):
                    return key
            if not ranges and any(k.startswith('p') and k!='publisher' and k in obs['refs'] for k in evidence):
                return None
        raise ValueError('Confirm the original date and its register entry')
    # Do not combine unrelated fields or infer a century from the URL, current year or session ID.
    def matches(text):
        if basis == 'reporting':
            return bool(re.search(r'(?<!\d)' + stamp + r'(?!\d)', text))
        return D.dated_line(stamp, ' '.join(text.split()), full_year=not legacy)
    for key, text in ranges:
        if matches(text):
            return key
    if observations and basis != 'reporting':
        # Readers establish the functions and link. Check the actual short token
        # and an independently located, dated Gregorian anchor, never bare years.
        for obs in observations:
            if obs['function']!=basis or obs['century'] or not set(obs['refs']).intersection(evidence):
                continue
            token = obs['printed']
            if extended and named_date(stamp, token):
                for key,text in ranges:
                    if key in obs['refs'] and re.search(r'(?<!\d)' + re.escape(token) + r'(?!\d)', text):
                        return key
                if not ranges and printed == token and any(k.startswith('p') and k!='publisher' for k in evidence):
                    return None
            if not re.fullmatch(r'\d{1,2}[-./]\d{1,2}[-./]\d{2}', token):
                continue
            for other in observations:
                if (other['century'] and other['function'] not in (basis, 'unknown', 'deadline','referenced_event')
                        and dated_anchor(stamp[:4], other['printed'])
                        and D.dated_line(stamp, token, other['printed'])):
                    if ranges:
                        for key,text in ranges:
                            if key in obs['refs'] and token in text:
                                return key
                        continue
                    L.require(printed == token, 'Cite the literal abbreviated date')
                    return None
    # Original-only: the visual observation stays private. It cannot supply an archive quote.
    L.require(not ranges and any(k.startswith('p') and k != 'publisher' for k in evidence)
              and matches(printed), 'Select the printed date with its full Gregorian year')
    return None


def dated_anchor(year, token):
    # The year must belong to a real calendar date, not a session number.
    for raw in re.findall(r'(?<!\d)(?:\d{1,2}[-./]\d{1,2}[-./]'+year+'|'+year+r'[-./]\d{1,2}[-./]\d{1,2})(?!\d)',token):
        a,b,c = re.split(r'[-./]',raw)
        y,m,d = (a,b,c) if len(a)==4 else (c,b,a)
        try:
            date(int(y),int(m),int(d))
            return True
        except ValueError:
            continue
    return False


def date_spacing(text):
    """Ignore layout gaps around punctuation and words. Never join adjacent numbers."""
    return re.sub(r'(?<!\d) +| +(?!\d)', '', ' '.join(text.split()))


def printed_day(stamp, printed, *, calendar_version=None):
    """Validate a claimed complete day against its own literal, including PDF layout gaps."""
    if not C.date_parts('issued:'+stamp)[1]:
        return False
    token=C.norm(printed)
    spaced=re.sub(r'(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)', ' ', token)
    return (D.dated_line(stamp,spaced,full_year=True) or named_date(stamp,spaced)
            or information_dates.calendar_literal(stamp,token)
            or information_dates.calendar_literal(stamp,date_spacing(token))
            or calendar_version==1 and information_dates.named_day(stamp,token))


def date_observations(s, answer, seen):
    observations = []
    for obs in answer.get('date_observations', []):
        try:
            # An explicitly undated signature stays in the audit, never in the
            # set of observations that can corroborate a date or century.
            if s.p['agent_policy'] in source.CACHE_TRIALS:
                L.require(obs['printed'].strip(), 'No date printed')
            if s.p['agent_policy'] in source.DATE_POLICIES and obs['function']=='register':
                register = s.p.get('register_date',{})
                L.require(obs['refs']==['register_date'] and not obs['century'] and obs['reason'].strip()
                          and register.get('document')==s.p['bound']['sha']
                          and any(re.search(r'(?<!\d)'+re.escape(obs['printed'])+r'(?!\d)',cell)
                                  for cell in register.get('cells',[])), 'Missing authenticated register citation')
                observations.append(dict(obs))
                continue
            refs = s.select(obs['refs'], seen)
            L.require('publisher' not in refs, 'Only original dates qualify')
            evidence = s.evidence(refs, seen)
            texts = [v['text'] for k,v in evidence.items() if k.startswith('t')]
            if s.p['agent_policy'] in source.DATE_POLICIES:
                token = obs['printed'].strip()
                if (s.p['agent_policy'] in source.DIRECT_DATE_POLICIES and obs['function']=='signature'
                        and obs['printed']=='' and not obs['normalized'] and not obs['century']
                        and obs['weekday']=='none' and obs['reason'].strip()):
                    observations.append(dict(obs,refs=refs,undated=True))
                    continue
                L.require(token and obs['reason'].strip(), 'Explain the printed date and its ownership')
                if (s.p.get('compact_review',0)>=4 and len(obs['normalized'])==10
                        and (obs['function'] in ('meeting','issued') or obs['century'])
                        and re.search(r'\d{4}',token)):
                    extra = (s.p.get('layout_review') and obs['function']=='document_dateline'
                             and information_dates.numeric_day(obs['normalized'],token))
                    L.require(extra or printed_day(obs['normalized'],token,calendar_version=s.p.get('calendar_version')),
                              'Cite a full matching calendar day. Check the original or abstain.')
                # Preserve real boundaries before tolerating PDF layout gaps.
                exact = s.p.get('information_dates') in (3,4,5,6) and any(
                    re.search(r'(?<!\d)'+re.escape(token)+r'(?!\d)', text) for text in texts)
                if s.text_first and not exact:
                    texts = [date_spacing(text) for text in texts]
                    token = date_spacing(token)
                L.require(not texts or any(re.search(r'(?<!\d)'+re.escape(token)+r'(?!\d)', text)
                                           for text in texts), 'Cite the exact text or use the original image alone')
            else:
                L.require(not texts or any(obs['printed'] in text for text in texts), 'Missing literal date')
            observations.append(dict(obs, refs=refs))
        except ValueError as exc:
            observations.append(dict(obs, error=str(exc)))
    return observations


def explicit_year(obs, year):
    # Check the reader's supplied year against its cited token. Never scan the page.
    if obs['function']!='reporting' and obs['printed'].strip()==year:
        return False
    return bool(re.search(r'(?<!\d)'+year+r'(?!\d)', obs['printed']))


def separate_text(key, refs):
    """A corroborating text range must be separate from the short date citation."""
    if not key.startswith('t'):
        return False
    unit, lines = key.split(':')
    first, last = map(int, lines.split('-'))
    for ref in refs:
        if ref.startswith('p'+unit[1:]+'.'):
            return False
        if ref.startswith(unit+':'):
            start, end = map(int, ref.split(':')[1].split('-'))
            if first <= end and start <= last:
                return False
    return True


def administrative_year(obs, stamp, observations):
    """Check the readers' separate year citations, never search the document for a date."""
    short = re.fullmatch(r'(\d{1,2})[-./](\d{1,2})[-./](\d{2})',date_spacing(obs['printed']))
    day = date.fromisoformat(stamp)
    if (not short or short[3] != stamp[2:4] or obs['weekday'] != day.strftime('%A')
            or (int(short[1]),int(short[2])) not in ((day.day,day.month),(day.month,day.day))):
        return False
    return any(a['century'] and a['function']=='administrative' and a['weekday']=='none'
               and a['printed']==a['normalized']==stamp[:4] and a['reason'].strip()
               and a['refs'] and all(separate_text(k, obs['refs']) for k in a['refs'])
               for a in observations)


def register_year(register, short, stamp, *, equivalent=False):
    """Check an agent-cited year cell and the abbreviated date on this file's own link."""
    cells=register.get('cells',[])
    caption=register.get('caption','')
    year=stamp[:4]
    # The caption and the year must be separate. A posting day, a URL or
    # digits embedded in a title are never the year cell. Reject mixed years.
    if (not caption or caption not in cells or cells.count(year)!=1
            or not re.fullmatch(r'\d{1,2}[-./]\d{1,2}[-./]\d{2}',short)
            or not D.dated_line(stamp,short,year)):
        return False
    row=' '.join(cells)
    dates=r'(?<!\d)\d{1,2}[-./]\d{1,2}[-./]\d{2}(?!\d)'
    if equivalent:
        # Some registers repeat the caption in the link and display the same
        # day in another cell. Compare all the components, not their padding.
        # A full posting date elsewhere cannot supply the missing caption.
        days=re.findall(dates,row)
        return (set(re.findall(r'(?<!\d)[12]\d{3}(?!\d)',row))=={year}
                and bool(re.search(dates,caption))
                and all(D.dated_line(stamp,d,year) for d in days)
                and all(D.dated_line(stamp,d,full_year=True) for d in
                        re.findall(r'(?<!\d)\d{1,2}[-./]\d{1,2}[-./]\d{4}(?!\d)',caption)))
    return (set(re.findall(r'(?<!\d)[12]\d{3}(?!\d)',row))=={year}
            and re.findall(dates,caption)==[short] and re.findall(dates,row)==[short])


def agent_date(row, refs, observations, *, flow=False, direct=False, matched=False, nested=False, anchored=False, context_date=False):
    """Check the agent's normalized answer and evidence, without interpreting the original."""
    basis, stamp = C.date_parts(row['value'])
    L.require(stamp and basis in ('meeting','issued','reporting'), 'Invalid calendar date or period')
    for obs in observations:
        if (obs['function'] != basis or obs.get('normalized') != stamp
                or row['printed'] and row['printed'] != obs['printed']):
            continue
        shared = [k for k in obs['refs'] if k in refs]
        if (not shared and nested and len(obs['refs'])==1 and not obs['century']
                and explicit_year(obs,stamp[:4])):
            # date_observations has already checked the printed token on the
            # single text citation. Require one field span to contain it all.
            for unit,a,b in source.Source.intervals(obs['refs']):
                shared=[k for k in refs if source.contains([k],str(unit),a,b)]
        if not shared:
            continue
        full = explicit_year(obs, stamp[:4])
        if anchored and basis!='reporting':
            token=date_spacing(obs['printed'])
            if (re.fullmatch(r'\d{1,4}[./-]\d{1,2}[./-]\d{1,4}',token)
                    and not D.dated_line(stamp,token,stamp[:4])):
                continue
        # A full original may also establish the century of a short heading.
        if direct and full and basis!='reporting':
            return next((k for k in shared if k.startswith('t')), shared[0])
        if obs['century'] or not full:
            # A missing or conflicting full year cannot masquerade as an abbreviation.
            if re.search(r'\d{4}', obs['printed']) or not re.search(r'(?<!\d)'+stamp[2:4]+r'(?!\d)', obs['printed']):
                continue
        if obs['century']:
            linked = [o for o in observations if o['function']=='register']
            if ('register_date' not in refs or basis=='reporting' or len(linked)!=1
                    or linked[0]['normalized']!=stamp
                    or linked[0]['weekday'] not in ('none',date.fromisoformat(stamp).strftime('%A'))):
                continue
            if not explicit_year(linked[0],stamp[:4]):
                if (basis=='meeting' and linked[0]['printed']==stamp[:4] and linked[0]['weekday']=='none'
                        and register_year(refs['register_date'],date_spacing(obs['printed']),stamp,
                                          equivalent=anchored)):
                    return next((k for k in shared if k.startswith('t')),shared[0])
                continue
            if refs['register_date'].get('anchorSha256') or refs['register_date'].get('caption'):
                # The register can supply the century, never a different day.
                # Check both literal citations, even if the normalized votes agree.
                short=date_spacing(obs['printed'])
                full_day=' '.join(linked[0]['printed'].split())
                if (not re.fullmatch(r'\d{1,2}[-./]\d{1,2}[-./]\d{2}',short)
                        or not D.dated_line(stamp,short,full_day)
                        or not D.dated_line(stamp,full_day,full_year=True)):
                    continue
        elif not full:
            if flow and basis=='meeting' and reader_flow.adjacent_anchor(obs,stamp,observations):
                return next((k for k in shared if k.startswith('t')), shared[0])
            if matched and basis=='meeting' and administrative_year(obs, stamp, observations):
                return next((k for k in shared if k.startswith('t')), shared[0])
            if basis == 'reporting' or not any(
                    anchor['century'] and anchor['function'] not in ('unknown','deadline','referenced_event','register','reporting')
                    and (not context_date or anchor['function']=='document_dateline')
                    and (anchor['function']!=basis or direct and set(obs['refs']).isdisjoint(anchor['refs']))
                    and anchor.get('normalized','')[:4] == stamp[:4]
                    and C.date_parts('issued:'+anchor['normalized'])[1] and explicit_year(anchor,stamp[:4])
                    and (not direct or anchor['weekday'] in ('none',date.fromisoformat(anchor['normalized']).strftime('%A')))
                    for anchor in observations):
                continue
        return next((k for k in shared if k.startswith('t')), shared[0])
    if anchored:
        raise ValueError('Match the literal date, day, role, refs and normalized value. For a short year cite '
                         'the separate complete contemporary dateline with century=true or the matching '
                         'authenticated register. If unproved select ambiguous with empty value and printed.')
    raise ValueError('Cite a matching normalized date observation and original evidence for its century')


def validate_date(row, refs, legacy=False, *, flow=False, extended=False, policy=None, matched=False, nested=False, anchored=False, context_date=False, record_version=0):
    observations = [v for v in row.get('observations', []) if not v.get('error') and not v.get('undated')]
    if policy in source.DATE_POLICIES:
        if record_version>=5 and (link := record_review.weekday_link(
                row,refs,image_year=matched and record_version>=6)):
            return link[0]
        return agent_date(row, refs, observations, flow=flow, direct=policy in source.DIRECT_DATE_POLICIES,
                          matched=matched,nested=nested,anchored=anchored,context_date=context_date)
    return check_date(row['value'], refs, row['printed'], legacy=legacy, observations=observations, extended=extended)


def weekday_conflict(policy, basis, stamp, observations):
    if not stamp or len(stamp) != 10:
        return False
    day = ('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')[date.fromisoformat(stamp).weekday()]
    return any(obs['function']==basis and obs['weekday'] not in ('none',day)
               for obs in observations
               if not (policy in source.DIRECT_DATE_POLICIES and obs['century']
                       and obs.get('normalized')!=stamp and not obs.get('error')))


def validate(s, row, seen, *, judging):
    k, v = row['field'], row['value']
    legacy = s.p['agent_policy'] == source.LEGACY
    if k == 'topic':
        L.require(v in C.VOCAB or re.fullmatch(r'new\.[a-z][a-z0-9_]{1,60}', v),
                  'Unknown subject ID')
    else:
        L.require(k in (REQUIRED if legacy else INTERPRETED), 'Unknown classification field')
    status = row['status']
    if status == 'immaterial':
        L.require(judging and k == 'topic', 'Only adjudication can clear a flagged omission')
    subject_check = judging and k == 'topic' and s.p['agent_policy'] in source.SUBJECT_CHECKS
    if subject_check:
        L.require(row['reason'].strip(), 'Explain subject support or omission from the original')
    if not subject_check and status not in ('supported', 'immaterial'):
        return {}
    L.require(v.strip() and (k not in OPTIONS or v in OPTIONS[k]), 'Invalid registry value')
    if k == 'municipality':
        L.require(v == s.p['bound']['city'], 'Municipality differs from authenticated directory')
    if row['refs'] == ['publisher']:
        L.require(k in ('publisher', 'municipality') and v == s.p['bound']['city'],
                  'Hosting cannot establish this field')
        return dict(publisher=s.p['bound']['published'])
    L.require('publisher' not in row['refs'] or k in ('publisher','municipality'),
              'Hosting cannot establish this field')
    refs = s.evidence(row['refs'], seen)
    if (k=='use' and v in ('clear','description_only') and s.p.get('reader_flow',0)>=4
            and (overlay:=s.p.get('overlay_page'))):
        L.require(f'p{overlay}.image' in refs,
                  f'Inspect and cite p{overlay}.image in use. Check any markings before clearance.')
    if k=='relationship' and source.external_pdf(s.p):
        name=s.p['bound']['external_publication']['registered_name']
        L.require(v=='external_context' and row['reason'].strip() and any(
                  ref.startswith('t') and source.authority_named(name,loc['text'],
                      separators=s.p.get('compact_review',0)>=4) for ref,loc in refs.items()),
                  'Verify external jurisdiction. Cite text naming the authority and explain the connection or abstain.')
    if k == 'date':
        if s.p['agent_policy'] in source.DATE_POLICIES:
            basis, stamp = C.date_parts(v)
            if s.p.get('register_date') and any(
                    o['century'] and not o.get('error') and o['function']==basis and o.get('normalized')==stamp
                    and o['printed']==row['printed'] and (s.p['agent_policy'] not in source.DIRECT_DATE_POLICIES
                    or stamp and not explicit_year(o,stamp[:4])) for o in row['observations']):
                refs['register_date']=s.p['register_date']
        elif (s.p['agent_policy'] in source.REGISTER_POLICIES and s.p.get('register_date')
                and any(o['century'] and o['printed']==row['printed'] and not o.get('error')
                        and o['function']==C.date_parts(v)[0] for o in row.get('observations',[]))
                and re.fullmatch(r'\d{1,2}[-./]\d{1,2}[-./]\d{2}',row['printed'])):
            refs['register_date']=s.p['register_date']
        validate_date(row, refs, legacy, flow=s.p.get('reader_flow'), policy=s.p['agent_policy'], matched=source.matched(s.p),
                      record_version=s.p.get('record_review',0),
                      anchored=s.p.get('compact_review',0)>=3, context_date=bool(s.p.get('layout_review')),
                      nested=s.p.get('workspace_version')==2,
                      extended=s.p['agent_policy'] in source.PRESERVATION_POLICIES)
        if s.p.get('record_review',0) >= 5:
            # Report the existing final check while this reader can still clarify ownership.
            L.require(not weekday_conflict(s.p['agent_policy'],basis,stamp,row['observations']),
                      'The governing role has a conflicting weekday. Recheck which observations '
                      'date this work and which describe other events (referenced_event). '
                      'Preserve printed weekdays. If the original conflicts, report conflict.')
    return refs


def key(row):
    return 'topic/' + row['value'] if row['field'] == 'topic' else row['field']


def date_repairs(s, proposed, accepted, seen):
    """Ask about failed original citations only, never a guessed or unopened address."""
    seen_text={k for k in seen if k.startswith('t')}
    targets=[]
    for g in proposed:
        # A rejected document date can strand two otherwise sound readings.
        # Reopen only this reader's own cited text. Never trim a submitted
        # literal or treat the other reader's date as a replacement.
        document_gap=(s.p.get('compact_review')==7 and g['kind']=='document'
                      and g['scope']=='document' and not accepted
                      and any(d['value'][:4] in d['printed'] and len(d['value'])>=4
                              for d in g['dates']))
        if not document_gap and g['kind'] not in ('event','effective','deadline','term','period'):
            continue
        if not information_dates.possible_overlap([g],s.p['scope_years'],series=True):
            continue
        refs=s.select(g['refs'],seen)
        # checked() canonicalizes whole-page aliases, prefers a cited view
        # and may sort dates. None of those changes invalidates evidence.
        keys=[k for k in refs if k.startswith('p')] or refs
        if s.p.get('layout_review') and g['kind']=='period' and any(
                a in accepted for a in information_dates.checked(s,[g],seen)):
            continue
        if any(all(a[k]==g[k] for k in ('kind','scope','subject'))
               and a['refs'] in (refs,keys) and all(d in a['dates'] for d in g['dates']) for a in accepted):
            continue
        targets.extend(k for k in refs if k.startswith('t') and s.displayed(k,seen_text))
    return targets


def reading(s, answer, seen, questions=None):
    """Discard bad references locally. Never discard a warning on a mandatory field silently."""
    judging = questions is not None
    legacy = s.p['agent_policy'] == source.LEGACY
    rows, rejected, invalid = {}, [], set()
    attachment = None
    attachment_rows = [row for row in answer['findings'] if row['field']=='attachment']
    if s.p['agent_policy']==source.V5 and attachment_rows and not judging:
        link = attachment_rows[0]
        available = {row['parent'] for row in s.p.get('meeting_candidates',())}
        try:
            L.require(len(attachment_rows)==1 and link['reason'].strip()
                      and not any(e.get('submitted',{}).get('field')=='attachment'
                                  for e in answer.get('_rejected',[]) if isinstance(e.get('submitted'),dict)),
                      'Unverified meeting reference')
            refs = s.select(link['refs'],seen)
            evidence = s.evidence(refs,seen)
            if link['status']=='absent':
                # A reader can cite the missing annex on a different line from the retention decision.
                rejected.append(dict(key='attachment',reason='Reported missing annex',
                                     submitted=link,absence_evidence=evidence))
            else:
                L.require(link['status']=='supported' and
                          (link['value'] in available or 'meeting/'+link['value'] in seen),
                          'Unverified meeting reference')
                attachment = dict(link,refs=refs,evidence=evidence)
        except ValueError as exc:
            rejected.append(dict(key='attachment',reason=str(exc),submitted=link))

    def assigned(row):
        # subject_checks names a question as topic/<id>, subjects names it as <id>.
        # Accept either exact spelling for that same assigned registry entry.
        value = row.get('value')
        if (judging and s.p['agent_policy'] in source.SCREEN_POLICIES and row.get('field') == 'topic'
                and isinstance(value, str) and value in questions and value.startswith('topic/')
                and value[6:] in C.VOCAB):
            return dict(row, value=value[6:])
        return row

    for issue in answer.get('_rejected', []):
        if issue['path'].startswith('findings['):
            if s.p['agent_policy']==source.V5 and issue['submitted'].get('field')=='attachment':
                rejected.append(dict(issue,key='attachment'))
                continue
            name = key(assigned(issue['submitted']))
            invalid.add(name)
            rejected.append(dict(issue, key=name))
    for row in answer['findings']:
        if s.p['agent_policy']==source.V5 and row['field']=='attachment':
            continue
        row = assigned(row)
        name = key(row)
        try:
            if name == 'use' and row.get('value') == 'bidder_only':
                L.require(not judging and s.p.get('nonbidder_run') and row['status']=='supported'
                          and row['printed'].strip() and row['reason'].strip(),
                          'A bidder-only finding requires a non-bidder declaration and a cited clause')
                row = dict(row, value='description_only', bidder_only=True)
            prior = rows.get(name)
            repeat = (prior and s.catalogue and s.p['review_format'] >= 6 and not judging
                      and row['field']=='topic' and row['value'] in C.VOCAB
                      and prior['status']==row['status']=='supported')
            L.require(name not in invalid and (not prior or repeat), 'Duplicate finding')
            if not legacy and (row['status'] in ('supported', 'immaterial') or
                               judging and row['field']=='topic' and s.p['agent_policy'] in source.SUBJECT_CHECKS):
                row = dict(row, refs=s.select(row['refs'], seen))
            if judging:
                L.require(name in questions or s.p.get('record_review') and record_review.added(name),
                          'Outside the assigned disputes')
                if row['status'] == 'supported':
                    allowed = {r['option']:r['value'] for r in questions.get(name,[]) if r['status'] == 'supported'}
                    # Readers normalize retain_context to retain plus a limit.
                    # A checker may impose the same limit on supported retention.
                    # Keep competing exclusions and all evidence checks intact.
                    if (name=='decision' and s.catalogue and s.p['review_format']>=7
                            and set(allowed.values())=={'retain'}):
                        allowed['limited']='retain_context'
                    if name in ('title','issuer','publisher','subtype','purpose') and row['value'] in allowed:
                        row = dict(row, value=allowed[row['value']])
                    if not s.p.get('record_review') or name in ('decision','use'):
                        L.require(row['value'] in allowed.values(), 'A single new judgment cannot establish a fact')
                    if name == 'use' and reported_limit(questions[name]):
                        L.require(row['value'] != 'clear', 'A reported limit requires a supported notice finding')
            if (name=='decision' and s.p['agent_policy'] in source.PRESERVATION_POLICIES
                    and row['status']=='supported' and row['value']=='retain_context'):
                L.require(row['reason'].strip(), 'Explain the preservation limit')
                row = dict(row, value='retain', context_only=True)
            if name=='date' and s.p['agent_policy'] in source.ARCHIVE_POLICIES:
                row = dict(row, observations=date_observations(s, answer, seen))
                if s.p['agent_policy']==source.V5:
                    errors = [e['reason'] for e in answer.get('_rejected', [])
                              if e['path'].startswith('date_observations[')]
                    if s.text_first:
                        errors.extend(o['error'] for o in row['observations'] if o.get('error')
                                      and o['function'] in ('document_dateline', 'register', 'issued', 'meeting', 'reporting'))
                    L.require(not errors, 'Recheck date observations only: ' + ', '.join(errors))
            refs = validate(s, row, seen, judging=judging)
            if name == 'use' and row.get('bidder_only'):
                quote = ' '.join(row['printed'].split())
                L.require(any(quote in ' '.join(v['text'].split()) for k,v in refs.items() if k.startswith('t')),
                          'Cite the exact bidder-only clause in the original text')
            if (name=='role' and s.p.get('compact_review',0)>=5 and row['status']=='supported'
                    and row['printed'] and C.norm(row['printed'])!=C.norm(row['reason'])):
                # Match only a unique same-length quote variant in this reader's
                # own cited text. Keep the submission and the literal separately.
                # The paired check still requires both quotes on the same page.
                cited=[v['text'] for k,v in refs.items() if k.startswith('t')]
                literal=D.recover_literal(row['printed'],'\0'.join(cited))
                if literal and literal!=row['printed'] and any(literal in text for text in cited):
                    row=dict(row,submitted_printed=row['printed'],printed=literal)
            if (name=='role' and judging and s.p.get('record_review',0)>=5
                    and row['status']=='supported'):
                options={v['value']:v for v in questions.get('role',()) if v['status']=='supported'}
                if len(options)>1 and row['value'] in options:
                    chosen=options[row['value']]
                    # Only the verified locations cross the boundary. The reader
                    # still has to find and quote support for its own conclusion.
                    original={k:s.location(k) for k in chosen['refs'] if k.startswith('t')}
                    locations=[k for k,v in original.items()
                               if chosen.get('printed') and C.norm(chosen['printed']) in C.norm(v['text'])]
                    extra=record_review.image_role_text(s,row,list(options.values()),seen)
                    if extra:
                        row=dict(row,verified_role_text=extra)
                    L.require(locations or extra,
                              'The other quotation for this disputed type could not be located verbatim. '
                              'Reassess what this work does in its stated capacity. A related activity or '
                              'department alone is insufficient. Never switch types just to pass a check.')
                    L.require(extra or role_citations(dict(row,evidence=refs),
                                            dict(chosen,evidence=original),True),
                              f'The quotations for this disputed type do not share a cited passage. '
                              f'Recheck {locations} on the original. Cite your own exact phrase there '
                              'only if it supports your conclusion. Preserve uncertainty or disagreement.')
            if repeat:
                # Each citation has passed validation separately. Keep one nomination
                # with all evidence and send it for the same independent topic check.
                refs = {**prior['evidence'], **refs}
                row = dict(row, refs=list(refs), essential=prior['essential'] or row['essential'],
                           reason='\n'.join(dict.fromkeys([prior['reason'], row['reason']])))
            rows[name] = dict(row, evidence=refs)
        except ValueError as exc:
            prior = rows.pop(name, None)
            invalid.add(name)
            issue = dict(key=name, reason=str(exc), submitted=row)
            if not legacy and prior and prior['essential']:
                issue['essential'] = True
            rejected.append(issue)
    expected = questions if judging else REQUIRED if legacy else INTERPRETED
    missing = sorted(set(expected) - rows.keys())
    searchable = [] if judging else answer['searchable']
    if not legacy:
        searchable = [dict(v, ref=s.address(v['ref'])) for v in searchable]
        for v in searchable:
            if not v['exact'] or not v['standalone'] or s.p['format'] not in ('.pdf','.txt','.csv'):
                continue
            try:
                location = s.location(v['ref'])
                refs = [v['ref']] + ([f"p{location['page']}.image"] if s.pdf else [])
                s.evidence(refs, seen)
            except ValueError as exc:
                v['selection_error'] = str(exc)
    dates = {}
    if judging and s.p.get('layout_review') and answer.get('information_dates') and not answer.get('inspect'):
        dates['action_review'] = information_dates.checked(s, answer['information_dates'], seen)
    if judging and s.p.get('information_dates') in (4,5,6) and answer.get('measurement_rulings') and not answer.get('inspect'):
        dates['measurement_rulings'] = answer['measurement_rulings']
    if s.p.get('information_dates') and not judging:
        proposed = information_dates.substantive(s.p,answer.get('information_dates', []),dates)
        if s.p.get('date_relevance') and any(issue.get('path','').startswith('information_dates[')
                                            for issue in answer.get('_rejected',[])):
            dates['conditional_period']=dates['possible_overlap']=True
        if s.p.get('layout_review'):
            dates['sitting_actions']=[g for g in proposed if g['kind']=='sitting']
            proposed=[g for g in proposed if g['kind']!='sitting']
        if s.p.get('information_dates')==6:
            if any(g['kind']=='conditional' for g in proposed):
                dates['conditional_period']=True
            proposed=[g for g in proposed if g['kind']!='conditional']
        if s.p.get('date_review'):
            dates['proposed_measurements']=sorted({d['value'] for g in proposed
                if g['kind']=='measurement' for d in g['dates']})
        candidates=[]
        dates['information_dates'] = information_dates.checked(s, proposed, seen, rejected=candidates)
        if s.p.get('scope_investigation'):
            # One blind opportunity to fix this reader's own unanchored fact.
            if s.p.get('compact_review',0)>=3:
                failed=date_repairs(s,proposed,dates['information_dates'],seen)
            else:
                failed=[r for g in proposed if g['kind'] in ('event','effective','deadline','term','period')
                        and g not in dates['information_dates'] and information_dates.possible_overlap(
                            [g],s.p['scope_years'],series=True) for r in g['refs'] if r in seen and r.startswith('t')]
            if failed:
                dates['date_recheck']=list(dict.fromkeys(failed))[:3]
        if candidates:
            dates['date_candidates']=candidates
        if s.p.get('information_dates')==6 and (sum(g['kind'] in ('term','period') for g in proposed)>
                sum(g['kind'] in ('term','period') for g in dates['information_dates'])):
            dates['conditional_period']=True
        if s.p['information_dates'] in (5,6):
            def measurements(groups):
                return sum(len(g['dates']) for g in groups if g['kind']=='measurement')
            if measurements(proposed)>measurements(dates['information_dates']):
                dates['unresolved_measurements']=True
        # An edition does not indicate overlap when the reader identified
        # separately dated content. Keep even rejected content proposals here.
        if s.p.get('information_dates')==6:
            proposed=[g for g in proposed if g['kind']!='document'] or proposed
        # A rejected citation can veto an early skip, never authorize a year.
        if s.p['information_dates']>=2 and information_dates.possible_overlap(
                proposed,s.p.get('scope_years',[]),series=s.p['information_dates'] in (3,4,5,6)):
            dates['possible_overlap']=True
    if not judging and s.p.get('layout_review') and answer.get('context'):
        dates['context']=context_quotes(s,answer['context'],seen)
    return dict(rows=rows, rejected=rejected, missing=missing, seen=sorted(seen), **dates,
                **(dict(attachment=attachment) if attachment else {}),
                coverage=[] if judging else s.required(seen), notes=answer['notes'],
                invalid_output=answer.get('_rejected', []), searchable=searchable)


def context_quotes(s, axes, seen):
    accepted={}
    for axis, row in axes.items():
        q=row['quote'].strip()
        if not q or not row['ref'].startswith('t') or not row.get('value',q):
            continue
        try:
            ref=s.address(row['ref'])
            ev=s.evidence([ref],seen)[ref]
        except (ValueError,KeyError,IndexError):
            continue
        if q in ev['text']:
            accepted[axis]=dict(value=row.get('value',q),quote=q,ref=ref)
    return accepted


def paired_context(reads):
    # Descriptive only. Never use this to admit, reject or change a document.
    a,b=(reads[k].get('context',{}) for k in C.READS)
    return {key:dict(value=row['value'],evidence=[row,b[key]])
            for key,row in a.items() if key in b and row['value']==b[key]['value']}


def combine(previous, current, targets):
    """Only repair rejected/missing fields. Never ask a valid sibling to vote again."""
    if previous is None:
        return current
    rows = previous['rows'].copy()
    targets = set(targets)
    if previous['coverage']:
        # An early submission can omit subjects on the pages still outstanding.
        targets.update(k for k in current['rows'] if k not in rows)
        targets.update(x['key'] for x in current['rejected'] if x['key'] not in rows)
    essential = {x['key'] for x in previous['rejected'] if x['key'].startswith('topic/') and
                 (x.get('essential') or x['submitted'].get('essential') is not False)}
    missing = set(previous['missing'])
    if 'keep' in previous or 'keep' in current:
        current['keep']=sorted(set(previous.get('keep',[])) |
                               (set(current.get('keep',[])) & targets))
        missing.difference_update(current['keep'])
    # A lock prevents a second positive vote. It must never conceal a new
    # warning, including one with a broken citation.
    def warning(k, row):
        if k not in rows or rows[k]['status']!='supported':
            return False
        if k=='use':
            return row.get('status')!='supported' or row.get('value')=='restricted' or (
                rows[k]['value']=='clear' and row.get('value')=='description_only')
        return row.get('status')!='supported' or k=='decision' and (
            row.get('value')=='exclude' or row.get('context_only') and not rows[k].get('context_only'))
    for k, row in [*current['rows'].items(), *((x['key'],x['submitted']) for x in current['rejected'])]:
        if warning(k,row):
            if rows.pop(k)['essential']:
                essential.add(k)
            if k in INTERPRETED:
                missing.add(k)
            targets.add(k)
    for k, row in current['rows'].items():
        if k in targets and k not in rows:
            rows[k] = dict(row, essential=True) if k in essential else row
    rejected = {x['key']: x for x in previous['rejected'] if x['key'] not in rows}
    for x in current['rejected']:
        if x['key'] in targets:
            rejected[x['key']] = x
    for k in essential & rejected.keys():
        rejected[k] = dict(rejected[k], essential=True)
    # Later views cannot certify an earlier transcription. Only a fresh
    # check on that same range may repair an undelivered selection.
    retry = {v['ref'] for v in previous['searchable'] if 'searchable/'+v['ref'] in targets}
    updates = [v for v in current['searchable'] if v['ref'] in retry or not v['exact'] or not v['standalone']]
    replaced = retry & {v['ref'] for v in updates}
    retained = [dict(v, closed=True) if v['ref'] in retry else v for v in previous['searchable']
                if v['ref'] not in replaced or not v.get('selection_error')]
    if previous.get('attachment'):
        if current.get('attachment', previous['attachment']) != previous['attachment'] or 'attachment' in rejected:
            current.pop('attachment', None)
        else:
            current['attachment'] = previous['attachment']
    if 'context' in previous and 'role' not in targets:
        current['context']=previous['context']
    if 'sitting_actions' in previous and not previous['coverage']:
        current['sitting_actions']=previous['sitting_actions']
    if 'action_review' in previous:
        current['action_review'] = previous['action_review']
    if 'review_dates' in previous:
        current['review_dates'] = previous['review_dates']
    if 'information_dates' in previous and not previous['coverage']:
        current['information_dates'] = previous['information_dates']
        if 'proposed_measurements' in previous:
            current['proposed_measurements']=previous['proposed_measurements']
        current.pop('date_candidates',None)
        if previous.get('date_candidates'):
            current['date_candidates']=previous['date_candidates']
    if previous.get('conditional_period'):
        current['conditional_period']=True
    if previous.get('unresolved_measurements'):
        current['unresolved_measurements']=True
    if previous.get('possible_overlap'):
        current['possible_overlap']=True
    return dict(current, rows=rows, rejected=list(rejected.values()),
                missing=sorted(missing - rows.keys()),
                notes=previous['notes'] + current['notes'],
                invalid_output=previous['invalid_output'] + current['invalid_output'],
                searchable=retained + updates)


def swapped_title_numbers(titles):
    """Only a change in the order of the same numbers, not a longer subtitle."""
    if len(titles)!=2 or any(row.get('status')!='supported' for row in titles):
        return False
    left,right=[re.findall(r'\d+',row['value']) for row in titles]
    return left!=right and sorted(left)==sorted(right)


def critical_conflict(disputes):
    """Route mutually incompatible positive readings. Never select the correct value here."""
    return (any(len({r['value'] for r in disputes.get(k,()) if r['status']=='supported'})>1
                for k in ('date','role')) or swapped_title_numbers(disputes.get('title',())))


def questions(reads, *, policy=source.POLICY, verify_catalogue=False):
    """Collect subject checks and disputed catalogue values for a single adjudicator."""
    legacy = policy == source.LEGACY
    left, right = [reads[stage]['rows'] for stage in C.READS]
    pending = {}
    for name in sorted(left.keys() | right.keys()):
        if name.startswith('topic/new.'):
            continue
        pair = [r[name] for r in (left, right) if name in r]
        if not legacy and name in INTERPRETED:
            # No judge can supply an omitted blind reading. This affects only this key.
            if len(pair) != 2:
                continue
            if name in ('decision','relationship') and any(r['status']=='conflict' for r in pair):
                continue
        if not legacy and len(pair) < 2 and (not left or not right):
            # With no second submission at all there is no independent omission to judge.
            continue
        supported = [r for r in pair if r['status'] == 'supported']
        if not supported and not (name.startswith('topic/') and any(r['essential'] for r in pair)):
            continue
        if policy in source.SUBJECT_CHECKS and name.startswith('topic/'):
            # Pool only validated locations. Keep the positive allowlist private and
            # identical for a single nomination and two matching nominations.
            refs = sorted({ref for row in pair for ref in row['evidence']})
            pending[name] = [dict(value=name[6:], refs=refs, option='subject',
                                  status='supported' if supported else 'ambiguous')]
            continue
        if (not verify_catalogue and len(supported) == 2 and len({r['value'] for r in pair}) == 1
                and (name != 'use' or pair[0]['value'] != 'description_only')):
            continue
        # Strip expanded extraction, reader identity and ordering.
        alternatives = sorted([{k: v for k, v in r.items() if k != 'evidence'} for r in pair], key=L.encode)
        if verify_catalogue and len(supported)==2 and pair[0]['value']==pair[1]['value']:
            # The final reader checks positive catalogue fields even on agreement.
            # Supply one candidate and both locations, without votes or reasons.
            alternatives = [dict(value=pair[0]['value'], status='supported',
                                 refs=sorted({ref for row in pair for ref in row['refs']}))]
        pending[name] = [dict(row, option=f'option_{j}') for j,row in enumerate(alternatives,1)]
    return pending


def incomplete(reads):
    # An explicit abstention is a judgment. A missing mandatory response is not.
    return any(reads[stage]['coverage'] or reads[stage]['missing'] or
               reads[stage].get('stopped') for stage in C.READS)


def focused(p):
    return p.get('compact_review',0)>=3 or (p.get('information_dates') in (3,4,5,6) and source.efficient_pdf(p))


def agreed_day(rows):
    """Only previously validated evidence. Never reconcile different dates or roles."""
    if len(rows)!=2 or any(r.get('status')!='supported' or not r.get('evidence') for r in rows):
        return False
    basis,stamp=C.date_parts(rows[0]['value'])
    if basis not in ('meeting','issued') or rows[1]['value']!=rows[0]['value']:
        return False
    weekday=date.fromisoformat(stamp).strftime('%A')
    for r in rows:
        observations=r.get('observations',())
        if not observations or any(o.get('error') for o in observations):
            return False
        same=[o for o in observations if (o['function'] in (basis,'register') and not o['century'])
              or (o['function']==basis and o['printed']==r['printed'])]
        if not same or any(o['normalized']!=stamp or o['weekday'] not in ('none',weekday) for o in same):
            return False
    return True


def checked_warning_pages(s, reads):
    """For exclusion only. Every warning needs two matching original-page readings."""
    if s.p.get('compact_review',0)<4 or not s.p.get('date_warnings') or incomplete(reads):
        return False
    pages={f'p{n}.image' for n in s.p['date_warnings']}
    votes=[]
    for stage in C.READS:
        reading=reads[stage]
        if not pages.issubset(reading['seen']):
            return False
        days=set()
        for obs in reading['rows']['date']['observations']:
            refs=obs['refs']
            stamp=obs.get('normalized','')
            if (obs.get('error') or obs['century'] or len(stamp)!=10
                    or obs['function']=='unknown' or not printed_day(stamp,obs['printed'],calendar_version=s.p.get('calendar_version'))
                    or obs['weekday'] not in ('none',date.fromisoformat(stamp).strftime('%A'))):
                return False
            if len(refs)==1 and refs[0] in pages:
                days.add((refs[0],obs['function'],stamp))
        votes.append(days)
    if votes[0]!=votes[1] or {k for k,_,_ in votes[0]}!=pages:
        return False
    # Literal observations alone cannot establish which information they date.
    facts={(g['refs'][0],v['value']) for g in information_dates.confirmed(s,reads)
           if len(g['refs'])==1 and g['refs']==g['independent_refs'] for v in g['dates']}
    return all((key,stamp) in facts for key,_,stamp in votes[0])


def formatting_agreement(p, reads, pending):
    """Only skip an otherwise unnecessary turn. Never change options for a real dispute."""
    # Issuer and relationship are adjudicated together. Recheck the latter
    # unchanged when an issuer layout mismatch pulled it into the assignment.
    keys=pending.keys()-({'relationship'} if 'issuer' in pending else set())
    if not keys or not keys <= {'title','issuer','purpose','subtype'}:
        return reads
    left,right=(reads[k]['rows'] for k in C.READS)
    rows=right.copy()
    for k in keys:
        a,b=left.get(k),right.get(k)
        if not (a and b and a['status']==b['status']=='supported' and a['evidence'] and b['evidence']
                and a['value']!=b['value'] and a['value'].split()==b['value'].split()):
            return reads
        # Preserve literal evidence and the saved replies. Use the first layout
        # for the catalogue value only when both token sequences are identical.
        rows[k]=dict(b,value=a['value'])
    trial=dict(reads,independent=dict(reads['independent'],rows=rows))
    return reads if catalogue_questions(p,trial) else trial


def catalogue_questions(p, reads):
    pending=_catalogue_questions(p, reads)
    if p.get('record_review'):
        return record_review.questions(p, reads, pending)
    if p.get('reader_flow',0)>=6 and pending and not incomplete(reads):
        # If an adjudicator is already needed, include even matching topic
        # nominations. Expose only the source locations, never votes or reasons.
        options = questions(reads,policy=p['agent_policy'],verify_catalogue=True)
        pending.update((k,v) for k,v in options.items() if k.startswith('topic/'))
    return reader_flow.narrow(p, reads, pending) if p.get('reader_flow') else pending


def _catalogue_questions(p, reads):
    """Lock only two independently evidenced votes. Never promote a single nomination."""
    # Reconstruct the assignment before any adjudicator ruling was available.
    reads = {stage: reads[stage] for stage in C.READS}
    pending = questions(reads, policy=p['agent_policy'], verify_catalogue=True)
    pair = [reads[k] for k in C.READS]
    # The internal vote is retain plus a preservation limit. Keep that
    # limit when presenting a single combined option to the final reader.
    decision=pending.get('decision',[])
    if (p.get('critical_review',0)>=3 and len(decision)==1 and decision[0]['value']=='retain'
            and any(r['rows'].get('decision',{}).get('context_only') for r in pair)):
        decision[0]['context_only']=True
    if incomplete(reads) or any(r.get(k) for r in pair for k in
            ('restriction','attachment','invalid_output','rejected')):
        return pending
    left,right = [r['rows'] for r in pair]
    scan=p.get('compact_review',0)>=3 and not source.efficient_pdf(p)
    if (p.get('compact_review',0)>=3 and not p.get('date_warnings')
            and (not scan or any(k.endswith('.image') for r in (left,right) for k in r['date']['evidence']))
            and agreed_day([r['date'] for r in (left,right)])):
        # A use notice or optional detail cannot reopen an agreed sitting.
        pending.pop('date',None)
    if scan:
        # Agreement on the same OCR text can reproduce the same error.
        # Keep the full final check except for a separately verified day.
        return pending
    if any(r['decision']['value']!='retain' or r['use']['value']!='clear' or any(o.get('error') for o in r['date']['observations'])
           for r in (left,right)):
        return pending
    # A date disagreement does not invalidate two independent, evidenced use
    # checks. Leave every restriction, absence or conflict open.
    if p.get('critical_review') and all(r['use']['status']=='supported' and r['use']['evidence']
                                        for r in (left,right)):
        pending.pop('use',None)
    # Municipal hosting by itself can only establish hosted-only context.
    hosted = (hosting_only(reads) and source.authenticated(p['bound']) and
              all(r[k]['status']=='absent' for r in (left,right) for k in ('issuer','relationship')))
    attribution = {'issuer','relationship'}
    disputed_identity = not hosted and any(
        left[k]['value']!=right[k]['value'] or left[k]['status']!=right[k]['status']
        for k in attribution)
    if any(r['date']['status']!='supported' for r in (left,right)):
        if not (all(r['date']['status']=='absent' for r in (left,right))
                and information_dates.confirmed(source.Source(p),reads)):
            return pending
    for name in left.keys() & right.keys():
        if name in attribution and disputed_identity:
            continue
        if name=='decision' and any(r[name].get('context_only') for r in (left,right)):
            continue
        a,b=left[name],right[name]
        if (a['status']==b['status']=='supported' and a['value']==b['value']
                and a['evidence'] and b['evidence']
                and (not name.startswith('topic/') or a['essential']==b['essential'])):
            pending.pop(name,None)
    # Keep one independently supported description as required by the archive.
    # An optional paraphrase must not trigger review or become an accepted value.
    # Never downgrade a potentially verified record to context to save a call.
    if hosted or all(r['date']['status']=='absent' for r in (left,right)):
        for k,other in (('purpose','subtype'),('subtype','purpose')):
            if (other not in pending and left[other]['status']==right[other]['status']=='supported'
                    and left[other]['value']==right[other]['value']
                    and all(r[k]['status']!='conflict' for r in (left,right))):
                pending.pop(k,None)
    # A date-only dispute still needs a final reader even on a fully agreed title.
    if not pending and p.get('information_dates')==6 and information_dates.disputed(source.Source(p),reads):
        original=questions(reads,policy=p['agent_policy'],verify_catalogue=True)
        if 'title' in original:
            pending['title']=original['title']
    return pending


def agreed_pdf(p, reads):
    if not source.efficient_pdf(p) or set(reads)!=set(C.READS) or incomplete(reads):
        return False
    for reading in reads.values():
        if any(reading.get(k) for k in ('restriction','attachment','invalid_output','rejected')):
            return False
        rows = reading['rows']
        if (not set(INTERPRETED) <= rows.keys() or rows['decision']['value']!='retain'
                or rows['decision'].get('context_only') or rows['use']['value']!='clear'
                or any(r['status']!='supported' or not r['evidence'] for r in rows.values())
                or any(o.get('error') for o in rows['date']['observations'])):
            return False
    left,right = [reads[k]['rows'] for k in C.READS]
    if left.keys()!=right.keys() or any(k.startswith('topic/new.') for k in left):
        return False
    if any(left[k].get('essential')!=right[k].get('essential') for k in left):
        return False
    changed = {k for k in left if left[k]['value']!=right[k]['value']}
    # Withhold a differently worded optional description. At least one must match.
    return changed < {'subtype','purpose'}


def legacy_can_adjudicate(reads):
    # A judge can confirm a supported alternative, never originate a mandatory fact alone.
    values = {k:{r['value'] for stage in C.READS if (r:=reads[stage]['rows'].get(k))
                 and r['status']=='supported'} for k in REQUIRED}
    return (not incomplete(reads) and all(values.values())
            and 'retain' in values['decision'] and values['use'] != {'restricted'}
            and any(C.date_parts(d)[0] == (C.required_basis(role) or 'issued')
                    for d in values['date'] for role in values['role']))


def transcription(s, reads):
    """Only the same exact, independently certified, self-contained range can enter FTS."""
    history, accepted, passages, coordinates = {}, {}, [], {}
    def malformed(issue, key):
        if not issue['path'].startswith('searchable[') or not isinstance(issue['submitted'], dict):
            return False
        ref = issue['submitted'].get('ref')
        return isinstance(ref,str) and (ref if s.p['agent_policy']==source.LEGACY else s.address(ref))==key
    candidates = {v['ref'] for t in C.READS for v in reads[t]['searchable']}
    for k in sorted(candidates):
        try:
            L.require(s.p['format'] in ('.pdf', '.txt', '.csv'), 'No exact print-to-section mapping')
            loc = s.location(k)
            L.require(not s.p.get('local_ocr_sha') or loc['page'] not in s.p['coverage']['ocr'],
                      'Supplementary local OCR is for catalogue use only')
            coordinates[k] = {k:v for k,v in loc.items() if k!='text'}
            for stage in C.READS:
                r = reads[stage]
                L.require(not any(malformed(x,k) for x in r['invalid_output']),
                          'Malformed search declaration')
                checks = [v for v in r['searchable'] if v['ref'] == k]
                L.require(len(checks)==1 and checks[0]['exact'] and checks[0]['standalone'],
                          'Missing or disputed standalone transcription check')
                L.require('selection_error' not in checks[0],checks[0].get('selection_error'))
                refs = [k] + ([f"p{loc['page']}.image"] if s.pdf else [])
                s.evidence(refs, r['seen'])
            L.require('\ufffd' not in loc['text'], 'Damaged extraction')
            accepted[k] = loc['text']
            history[k] = dict(status='verified', standalone=True, readers=list(C.READS))
            passages.append(dict(loc, part=k, transcription='original'))
        except ValueError as exc:
            history[k] = dict(status='withheld', reason=str(exc))
    for u, text in s.p['excerpts'].items():
        if not any(v['source'] == u and v['start'] == 0 and v['end'] == len(text) for v in passages):
            history['t'+u] = dict(status='private', reason='Unselected text remains private')
            coordinates['t'+u] = dict(page=int(u) if s.pdf else None,start=0,end=len(text))
    return dict(accepted=accepted, history=history, pending=[], passages=passages,
                source_sha256=s.p['bound']['sha'], original_sha256=C.digest(s.p['excerpts']),
                coordinates=coordinates)


def safe_subject_omission(s, reads):
    """Only the original-checking judge can clear the last proposed subject."""
    if s.p['agent_policy'] not in source.OMISSION_POLICIES:
        return False
    judge = reads.get('adjudicate')
    if not judge or judge.get('stopped') or judge['missing'] or judge['rejected']:
        return False
    keys = {k for stage in C.READS for k in reads[stage]['rows'] if k.startswith('topic/')}
    if s.p['agent_policy'] in (source.V44, *source.SCOPE_POLICIES):
        # New vocabulary proposals stay private. They are never in the set
        # of registered checks assigned to the adjudicator.
        keys = {k for k in keys if k[6:] in C.VOCAB}
    if not keys or any(v['key'].startswith('topic/') for stage in C.READS for v in reads[stage]['rejected']):
        return False
    for name in keys:
        row = judge['rows'].get(name)
        if (not row or key(row) != name or row['status'] != 'immaterial' or not row['evidence']
                or row['evidence'] != validate(s, row, judge['seen'], judging=True)):
            return False
    return True


def issuer_hint(p, claim):
    """A reading aid only. A logo can be visible in the image and absent from native text."""
    def compact(text):
        return ''.join(c for c in text.casefold() if c.isalnum())
    name = compact(claim['value'])
    pages = sorted({ref['page'] for ref in claim['evidence'].values() if ref.get('page')})
    if name and pages and not any(name in compact(p['excerpts'].get(str(n), '')) for n in pages):
        where = ('page ' if len(pages)==1 else 'pages ') + ', '.join(map(str, pages))
        return (f'Check the issuer on {where}. The extracted text there does not show the full name '
                'as a single phrase. It may appear in a logo.')


def role_citations(ruling,original,paired):
    quote=C.norm(ruling.get('printed',''))
    other=C.norm(original.get('printed',''))
    if not any(ch.isalpha() for ch in quote) or quote==C.norm(ruling['reason']):
        return
    if paired and (not any(ch.isalpha() for ch in other) or other==C.norm(original['reason'])):
        return
    for ref,loc in ruling['evidence'].items():
        if not ref.startswith('t') or quote not in C.norm(loc['text']):
            continue
        for key,part in original['evidence'].items():
            if not key.startswith('t') or part['page']!=loc['page'] or quote not in C.norm(part['text']):
                continue
            if paired and (other not in C.norm(part['text']) or other not in C.norm(loc['text'])):
                continue
            return ref,key


def role_resolution(result, *, source_check=None):
    """Verify both original citations and the adjudicator's own quotation."""
    reads=result['readings']
    paired=result.get('catalogue_review',{}).get('paired_role_quotes')
    ruling=reads.get('adjudicate',{}).get('rows',{}).get('role',{})
    claim=result['claims'].get('role',{})
    if (ruling.get('status')!='supported' or not ruling.get('reason','').strip()
            or ruling['value']!=claim.get('value') or 'adjudicate' not in claim['verified_by']):
        return
    for stage in C.READS:
        original=reads[stage]['rows'].get('role',{})
        if (stage not in claim['verified_by'] or original.get('status')!='supported'
                or original.get('value')!=ruling['value']):
            continue
        if paired and (text:=ruling.get('verified_role_text')):
            pair=[reads[k]['rows'].get('role',{}) for k in C.READS]
            page=record_review.shared_image(ruling,pair)
            if (not page or text not in reads['adjudicate']['seen']
                    or not text.startswith('t'+page[1:-6]+':')
                    or any(page not in reads[k]['seen'] or page not in reads[k]['rows']['role']['evidence']
                           for k in (*C.READS,'adjudicate'))):
                return
            if source_check is not None and record_review.image_role_text(
                    source_check,ruling,pair,reads['adjudicate']['seen'])!=text:
                return
            return dict(value=ruling['value'],reading=stage,source=page,printed=ruling['printed'],
                        reader_source=page,reader_printed=original['printed'],text_source=text)
        if match:=role_citations(ruling,original,paired):
            ref,key=match
            proof=dict(value=ruling['value'],reading=stage,source=ref,printed=ruling['printed'])
            if paired:
                proof.update(reader_source=key,reader_printed=original['printed'])
            return proof


def partial_outside(s, both, pairs):
    """No ruling can add missing pages to a reader's coverage or invent an in-scope date."""
    p=s.p
    years=set(p.get('scope_years',()))
    if (p.get('compact_review',0)<5 or not years or p.get('information_dates')!=6 or not s.pdf
            or not p.get('require_year') or not p.get('relevance_review') or p.get('date_warnings')
            or not any(r.get('seen') and s.incomplete_original(r['seen']) for r in both)):
        return False
    # Limit this hold to matching governing dates. A possible fact, open term,
    # disputed period or unresolved date still gets the usual investigation.
    days=[r['rows']['date'] for r in both]
    if days[0]['value']!=days[1]['value'] or any(d['status']!='supported' for d in days):
        return False
    _,stamp=C.date_parts(days[0]['value'])
    if not stamp or int(stamp[:4]) in years:
        return False
    groups=list(pairs.values())
    for r in both:
        if any(r.get(k) for k in ('possible_overlap','conditional_period','unresolved_measurements',
                                  'date_candidates','date_recheck')):
            return False
        if any(o.get('error') or not o.get('normalized') or o['normalized'][:4] in {str(y) for y in years}
               for o in r['rows']['date'].get('observations',())):
            return False
        groups.extend(r.get('information_dates',()))
    return (all(g.get('kind') and not g.get('roles') for g in groups)
            and not information_dates.possible_overlap(groups,years,series=True))


def missing_offer(s, reads, pairs, *, date_gap=None):
    """A judge can settle offers but cannot originate a critical field.

    Run after the blind follow-up, never in place of the independent reading.
    An unresolved question remains a hold. This never authorizes an exclusion.
    """
    p=s.p
    if p.get('compact_review',0)<4 or incomplete(reads):
        return
    both=[reads[k] for k in C.READS]
    if any(r.get(k) for r in both for k in ('invalid_output','rejected','restriction','attachment')):
        return
    for field in (('use',) if p.get('record_review') else ('use','title','role')):
        if all(r['rows'][field]['status']!='supported' for r in both):
            return f'Neither reader established {field}. A final reviewer cannot add a new value.'
    if partial_outside(s,both,pairs):
        return 'Incomplete source coverage. Verify applicability before exclusion.'
    if (not date_gap or not p.get('require_year') or not p.get('scope_years') or pairs
            or information_dates.confirmed(s,reads)):
        return
    # Once both readings and blind date follow-ups have finished, directory
    # hints alone cannot create a new date or attachment. Preserve the hold
    # and the specific gap. Do not buy a ruling on unrelated fields.
    if (p.get('compact_review')!=5 and
            (p.get('meeting_candidates') or p.get('register_date') or p.get('date_warnings'))):
        return
    for reading in both:
        day=reading['rows']['date']
        if (day.get('value') or day['status']=='supported'
                or any(o.get('function')=='document_dateline' for o in day.get('observations',()))):
            return
    return date_gap


def bidder_proof(p, reads):
    """A role declaration cannot overturn a restriction by itself."""
    prior = reads['initial'].get('prior_use', {})
    if (not p.get('nonbidder_run') or prior.get('value')!='restricted'
            or prior.get('status')!='supported'):
        return False
    pages = []
    for stage in C.READS:
        row = reads[stage]['rows'].get('use', {})
        if not (row.get('bidder_only') and row.get('value')=='description_only'
                and row.get('status')=='supported' and row.get('printed','').strip()):
            return False
        quote = ' '.join(row['printed'].split())
        pages.append({v['page'] for k,v in row['evidence'].items() if k.startswith('t')
                      and quote in ' '.join(v['text'].split())
                      and (stage!='initial' or prior['evidence'].get(k)==v)})
    return bool(pages[0] & pages[1])


def finish(s, reads, pending, trace, *, reassess=False, blocked=None):
    p, b = s.p, s.p['bound']
    legacy = p['agent_policy'] == source.LEGACY
    claims, issues, audit, withheld, proposals = {}, [], {}, set(), set()
    use_rows = [reads[k]['rows'].get('use', {}) for k in C.READS]
    if any(row.get('bidder_only') for row in use_rows) and not bidder_proof(p,reads):
        issues.append('The readers did not verify a bidder-only clause on the same original page')
    restricted = p.get('focused_review') and any(row.get('value')=='restricted' for row in use_rows)
    if restricted:
        confirmed = all(row.get('status')=='supported' and row['value']=='restricted' for row in use_rows)
        issues.append('Both readers confirmed a use restriction on this original.' if confirmed else
                      'Possible use restriction on this original. The readers did not both confirm it.')
    if 'adjudicate' not in reads and information_dates.measurement_blocked(s,reads):
        issues.append('Readers could not verify the measurement years after checking the cited source.')
    targeted = focused(p) and not incomplete(reads)
    agreed = agreed_pdf(p, reads) if not targeted else not pending
    decisions = reads.get('adjudicate', {}).get('rows', {})
    if p.get('record_review') and pending:
        pending = record_review.outstanding(pending, reads.get('adjudicate', {}))
    corrections = reads.get('corroborate', {}).get('rows', {}) if p.get('record_review') else {}
    if s.catalogue and p['review_format'] >= 6 and (pending or
            p.get('record_review') and 'adjudicate' in reads) and not restricted:
        judge = reads.get('adjudicate', {})
        if judge.get('stopped') or judge.get('rejected') or not pending.keys() <= decisions.keys():
            issues.append(blocked or 'Incomplete final catalogue check')
    names = set(REQUIRED if legacy else INTERPRETED)
    if p.get('record_review'):
        names.update(decisions)
    if not legacy:
        claims.update(provenance(p,reads))
        if source.external_pdf(p) and 'municipality' not in claims:
            issues.append(MUNICIPAL_EVIDENCE)
        for k, c in claims.items():
            audit[k] = dict(result='authenticated', final=c['value'], reason=c['reason'])
    optional = []
    for stage in C.READS:
        reading_ = reads[stage]
        if reading_.get('restriction'):
            issues.append(stage + ' requested a hold for a cited use restriction')
        if reading_.get('stopped'):
            issues.append(stage + ' ' + reading_['stopped'])
        if reading_['coverage']:
            issues.append(stage + ' incomplete source coverage')
        if reading_['missing']:
            issues.append(stage + ' missing mandatory responses ' + ', '.join(reading_['missing']))
        names.update(reading_['rows'])
        for failure in reading_['rejected']:
            row = failure['submitted']
            if row['field'] == 'topic':
                if row['value'] in C.VOCAB:
                    names.add(failure['key'])
                elif row['value']:
                    proposals.add(row['value'])
                if (failure.get('essential') or row.get('essential') is not False) and (row['value'] in C.VOCAB or
                                                 not legacy and not row['value'].startswith('new.')):
                    issues.append('Invalid essential evidence ' + failure['key'])
            elif p['agent_policy'] == source.V5 and row['field'] == 'attachment':
                decision = reading_['rows'].get('decision', {})
                limited = decision.get('context_only') and failure.get('absence_evidence')
                if limited:
                    optional.append('Missing annex · context only · ' + stage)
                elif row.get('essential') is False:
                    optional.append('Withheld meeting link · ' + stage)
                else:
                    issues.append('Unverified essential attachment · ' + stage)
            elif row['field'] not in REQUIRED:
                issues.append('Unknown unscoped finding ' + row['field'])
    for name in sorted(names):
        pair = [reads[t]['rows'].get(name) for t in C.READS]
        ruling = decisions.get(name)
        topic = name.startswith('topic/')
        if topic and name[6:] not in C.VOCAB:
            proposals.add(name[6:])
            continue
        check_topic = topic and not agreed and p['agent_policy'] in source.SUBJECT_CHECKS
        if targeted and name not in pending:
            check_topic = False
        agree = not check_topic and name not in pending and all(r and r['status'] == 'supported' for r in pair)
        if (agreed or targeted) and agree:
            agree = pair[0]['value']==pair[1]['value']
        chosen = pair[0] if agree else ruling
        ok = chosen and chosen['status'] == 'supported'
        witnesses = [t for t, r in zip(C.READS, pair) if ok and r and r['status']=='supported'
                     and r['value']==chosen['value']]
        if ok and p.get('record_review') and ruling and not witnesses:
            proof = corrections.get(name,{})
            if proof.get('status')=='supported' and proof['value']==chosen['value']:
                witnesses.append('corroborate')
            else:
                ok=False
        # Full individual evidence and reasons live once in readings[role].rows[name].
        if ok:
            same = pair[0] and pair[0]['status']=='supported' and pair[0]['value']==chosen['value']
            status = 'confirmed' if same else 'corrected'
        else:
            status = 'validation_incomplete' if not ruling and (name in pending or not all(pair)) else 'unable_to_judge'
        audit[name] = dict(result=status, final=chosen['value'] if ok else None,
                           reason=chosen['reason'] if chosen else 'No independently supported value')
        if not ok:
            if topic:
                withheld.add(name[6:])
                essential = any(r and r['essential'] for r in pair) or (check_topic and ruling and ruling['essential'])
                if not essential or ruling and ruling['status'] == 'immaterial':
                    continue
            issues.append('Unverified ' + name)
            continue
        claims[name] = dict(field=chosen['field'], value=chosen['value'], reason=chosen['reason'],
                            sources=chosen['refs'], evidence=chosen['evidence'],
                            verified_by=witnesses + (['adjudicate'] if ruling else []))
    general = p['agent_policy'] in source.ARCHIVE_POLICIES
    if general and 'date' in claims:
        basis, stamp = C.date_parts(claims['date']['value'])
        dates = [r['rows']['date'] for r in reads.values() if 'date' in r['rows']]
        conflict = any(row['status']=='conflict' for row in dates)
        if p.get('record_review',0)>=5:
            # A reviewer cannot supply a missing weekday or link from a different document.
            proofs={stage:link[1] for stage,reading in reads.items()
                    if (row:=reading['rows'].get('date'))
                    and (link:=record_review.weekday_link(row,row.get('evidence',{}),
                         image_year=source.matched(p) and p['record_review']>=6))}
            if proofs:
                conflict |= (not set(C.READS)<=proofs.keys() or len(set(proofs.values()))!=1
                             or not set(C.READS)<=set(claims['date']['verified_by']))
        if p.get('reader_flow') and any(reader_flow.anchors(row) for row in dates):
            # Two separate source readings must attest to both literals.
            links=[reader_flow.anchors(reads[k]['rows'].get('date',{})) for k in C.READS]
            conflict |= (len(links[0])!=1 or links[0]!=links[1] or
                         not set(C.READS)<=set(claims['date']['verified_by']))
        if (source.matched(p) and any(o['function']=='administrative' and o['century']
                and len(o['normalized'])==4 for row in dates for o in row['observations'] if not o.get('error'))):
            # A contextual year alone never dates the session. Both independent
            # readers must have substantiated the exact day before admission.
            conflict |= any(stage not in claims['date']['verified_by'] for stage in C.READS)
        if p.get('compact_review',0)>=3 and any('register_date' in row.get('evidence',{}) for row in dates):
            # Each reading must separately pass validate_date. One can cite
            # the full original and the other the register for the same day.
            conflict |= not agreed_day([reads[k]['rows'].get('date',{}) for k in C.READS])
        elif 'register_date' in claims['date']['evidence']:
            if p['agent_policy'] in source.DATE_POLICIES:
                citations = [[o['printed'] for o in reads[stage]['rows'].get('date',{}).get('observations',[])
                              if o['function']=='register' and not o.get('error')] for stage in C.READS]
                conflict |= len(citations[0])!=1 or citations[0]!=citations[1]
            for reader in C.READS:
                row=reads[reader]['rows'].get('date')
                if not (row and row['status']=='supported' and row['value']==claims['date']['value']
                        and row['evidence'].get('register_date')==p['register_date']):
                    conflict=True
        conflict |= weekday_conflict(p['agent_policy'],basis,stamp,
                                     (obs for row in dates for obs in row['observations']))
        if conflict:
            claims.pop('date')
            audit['date'] = dict(result='unable_to_judge', final=None, reason='Conflicting date or printed weekday')
            issues.append('Conflicting date or printed weekday')
    values = {k: c['value'] for k, c in claims.items()}
    if source.external_pdf(p):
        # The publisher and the authority affected by a government publication
        # have their own evidence. Preserve an absent issuer as an abstention.
        if p.get('critical_review',0)>=3 or reassess:
            if values.get('relationship')!='external_context':
                issues.append('Government original requires a verified municipal relationship')
        elif not values.get('issuer') or values.get('relationship')!='external_context':
            issues.append(GOVERNMENT_ATTRIBUTION)
    if values.get('use') not in ('clear', 'description_only'):
        issues.append('Use restriction or unresolved effect')
    topics = sorted(k[6:] for k in claims if k.startswith('topic/'))
    if not topics and not safe_subject_omission(s, reads):
        issues.append('No registered subject independently supported')
    if values.get('decision') != 'retain':
        issues.append('Retention not established')
    basis, stamp = C.date_parts(values.get('date', ''))
    date_ok = bool(stamp and 'role' in values and basis == (C.required_basis(values['role']) or 'issued'))
    if not date_ok:
        issues.append('Missing or conflicting governing date')
    date_context = None
    if date_ok and basis != 'reporting':
        d = claims['date']
        selected = decisions.get('date') or reads['initial']['rows']['date']
        ref = validate_date(selected, d['evidence'], legacy, flow=p.get('reader_flow'), policy=p['agent_policy'], matched=source.matched(p),
                            record_version=p.get('record_review',0),
                            anchored=p.get('compact_review',0)>=3, context_date=bool(p.get('layout_review')),
                            nested=p.get('workspace_version')==2,
                            extended=p['agent_policy'] in source.PRESERVATION_POLICIES)
        loc = d['evidence'][ref] if ref else next(v for v in d['evidence'].values() if 'page' in v)
        date_context = dict(date=stamp, role='meeting' if basis == 'meeting' else 'document',
                            page=loc['page'] or int(loc['source']), source=ref or d['sources'][0],
                            quote=selected['printed'] if s.text_first else loc.get('text', ''), reason=d['reason'])
    label = {k: values.get(k) for k in REQUIRED if k not in ('date', 'use')}
    label.update(dates={basis: stamp} if date_ok else {}, year_field=basis if date_ok else None,
                 topics=topics, coverage={}, reason=claims.get('decision', {}).get('reason', 'Unresolved'),
                 evidence=L.encode({k: v['sources'] for k, v in claims.items()}), uncertainty='')
    groups=information_dates.confirmed(s,reads,label=label) if p.get('information_dates') else []
    if (information_dates.application_pending(s, reads, groups)
            and not (basis=='meeting' and int(stamp[:4]) in p['scope_years'])):
        issues.append('Deadline alone cannot qualify the older work. Verify the specific application clause.')
    context_years=information_dates.historical_context(p,label,groups)
    if (s.focused_scope() and any(s.incomplete_original(reads[k]['seen']) for k in C.READS)):
        observed=information_dates.catalogue_years(dict(label=label,information_dates=groups,
                                                        information_date_version=p['information_dates']))
        if not observed and date_ok:
            observed=[int(stamp[:4])]
        if set(observed).isdisjoint(p['scope_years']):
            issues.append('Possible overlap. Partial catalogue readings cannot resolve the flagged period.')
    if not issues:
        try:
            review.valid_label(label, b, information_years=context_years)
        except ValueError as exc:
            if (p.get('scope_investigation')==2 and str(exc)=='Outside collection period'
                    and any(reads[k].get('conditional_period') for k in C.READS)):
                issues.append('Possible overlap. The effective period or its starting condition is unverified.')
            else:
                issues.append(str(exc))
    label['uncertainty'] = ' | '.join(issues)
    proof = transcription(s, reads)
    classification = 'held' if issues else 'verified'
    state = 'held' if issues else 'pending_approval'
    optional.extend('Withheld subject ' + t for t in sorted(withheld))
    gates = dict(original=dict(state='available', sha=b['sha']),
                 attribution=dict(state='supported' if all(k in claims for k in
                      ('municipality', 'publisher', 'issuer', 'relationship')) else 'needs_review'),
                 classification=dict(state=classification, issues=issues),
                 classification_evidence=dict(state=classification),
                 governing_date=dict(state='supported' if date_ok else 'held'),
                 archive=dict(state=state, merge_authorized=False),
                 extracted_text=dict(state='unavailable' if not any(x.strip() for x in p['excerpts'].values())
                                     else 'available' if all(x.strip() for x in p['excerpts'].values())
                                     else 'partial', reliability='unverified', private=True),
                 searchable_text=dict(state='partial' if proof['passages'] else 'original_only',
                                      publication_authorized=False),
                 optional_metadata=dict(issues=optional),
                 source_review=dict(state='requires_archive', downstream_verified=False),
                 decision_extraction=dict(state='needs_source_review' if not issues else 'held', authorized=False))
    if not legacy:
        gates['classification_evidence'].update(state='partial' if issues else 'verified',
                                                supported=sorted(claims), unresolved=sorted(set(REQUIRED)-claims.keys()))
        gates['archive'].update(eligible=not issues, approved=False, stored=False)
        gates['source_review'].update(eligible=False)
        gates['decision_extraction'].update(eligible=False)
    unfinished = incomplete(reads) or (not legacy and any(
        k in INTERPRETED and k not in decisions for k in (pending or {})))
    result = dict(agent_policy=p['agent_policy'], id=b['id'], sha256=b['sha'], classification=classification,
                state=state, validation='validation_incomplete' if unfinished
                else 'independently_reviewed', human_review=False, label=label, claims=claims, issues=issues,
                date_gate_passed=date_ok, date_context=date_context, date_notes=[], proof=proof, gates=gates,
                proposals=[], excluded_proposals=sorted(proposals), withheld_topics=sorted(withheld),
                topic_coverage='partial' if withheld or proposals else 'reviewed',
                audit={}, judgments=audit, readings=reads, inspections=trace,
                review_method=('Independent source readings, then original checks of all candidate subjects and disputed fields'
                               if p['agent_policy'] in source.SUBJECT_CHECKS else
                               'Independent source-only API readings, then unordered disputes and original evidence'),
                resolution_issues=[dict(id=v, outcome='blocked', reason=v) for v in issues],
                merge_authorized=False)
    if p.get('layout_review') and all(k in reads for k in C.READS):
        context=paired_context(reads)
        if context:
            result['meeting_context']=context


    if p.get('nonbidder_run') and bidder_proof(p,reads):
        result['use_context'] = dict(nonbidder_run=p['nonbidder_run'], purpose='archive_preservation')
    if s.catalogue:
        # Independently supported catalogue fields are distinct from a whole
        # source reading. Keep the actual extent and withhold unverified text.
        counts = {stage: len({s.view(ref)['page'] for ref in reads[stage]['seen']
                              if ref.startswith('p') and ref.endswith('.image')}) for stage in C.READS}
        result['catalogue_review'] = dict(pages=s.pages, inspected_pages=counts)
        result['review_method'] = 'Independent catalogue readings with original checks of all accepted fields and subjects'
        if s.text_first:
            result['catalogue_review'].update(text_first=True, image_pages=counts)
            counts = {stage: len({s.location(ref)['page'] if ref.startswith('t') else s.view(ref)['page']
                                  for ref in reads[stage]['seen'] if ref.startswith(('p','t'))})
                      for stage in C.READS}
            result['catalogue_review']['inspected_pages'] = counts
            if s.document:
                result['catalogue_review'].update(investigation=s.p['investigation_version'],
                    source_index=s.document.binding(),
                    delivery={role:s.coverage(reads[role]['seen']) for role in C.READS})
            result['review_method'] = 'Independent PDF text readings with targeted page checks and final catalogue verification'
        if targeted and pending:
            result['review_method'] = 'Independent PDF readings with targeted review of unresolved fields'
        if agreed:
            result['review_method'] = 'Two independent PDF readings with matching critical fields and topics'
        if p.get('record_review') and 'adjudicate' in reads:
            result['review_method'] = 'Two independent readings, source adjudication of the record and blind checks of new claims'
        if restricted:
            result['review_method'] = ('Independent check of the cited restriction against the original text'
                                       if any(t.get('use_check') and t.get('restriction') for t in trace)
                                       else 'Independent readings with a possible use restriction')
        if p['review_format'] >= 7 and 'issuer' in claims:
            if hint := issuer_hint(p, claims['issuer']):
                gates['optional_metadata']['issues'].append(hint)
        if p['review_format'] >= 5:
            roles = sorted({v['value'] for stage in C.READS
                            if (v := reads[stage]['rows'].get('role')) and v['status']=='supported'})
            if len(roles) > 1:
                result['catalogue_review']['role_options'] = roles
                if p.get('compact_review',0)>=4:
                    result['catalogue_review']['paired_role_quotes']=True
                resolved=role_resolution(result,source_check=s) if p.get('compact_review',0)>=3 else None
                if resolved:
                    result['catalogue_review']['role_resolution']=resolved
                else:
                    gates['optional_metadata']['issues'].append(
                        'Check the document type before approval. The readers proposed ' +
                        ' and '.join(role.replace('_', ' ') for role in roles) + '.')
        partial = s.text_first and any(
            any(t.strip() and not source.contains(reads[stage]['seen'], u, 1, s.sizes[u])
                and f'p{u}.image' not in reads[stage]['seen'] for u,t in p['excerpts'].items())
            for stage in C.READS)
        if partial or min(counts.values()) < s.pages:
            result['topic_coverage'] = 'partial'
            gates['optional_metadata']['issues'].append(
                'Selected original pages reviewed for catalogue fields. Document contents require separate review.')
    if 'archive_index' in p:
        # Locations only. Do not grant full-text, date or publication rights.
        result['catalogue_review']=dict(p['archive_index'],pages=s.pages,archive=True,
            inspected_pages={role:len({s.view(ref)['page'] for ref in reads[role]['seen']
                if ref.startswith('p') and ref.endswith('.image')}) for role in C.READS})
    if p.get('sheet_screen'):
        result['sheet_screen']=p['sheet_screen']
        result['topic_coverage']='partial'
    if p.get('literal_cells'):
        result['literal_cells']=True
    if p.get('information_dates'):
        result['information_dates'] = groups
        if p.get('layout_review') and any(g['kind']=='document' for g in groups):
            result['paired_dateline_check']=True
        if context_years:
            result['historical_context']=True
        if p['information_dates']>=2:
            result['information_date_version']=p['information_dates']
        if p.get('date_review'):
            retained={d['value'] for g in result['information_dates']
                      if g['kind']=='measurement' for d in g['dates']}
            if any(set(r.get('proposed_measurements',[]))-retained for r in reads.values()):
                gates['optional_metadata']['issues'].append(
                    'Partial measurement dates. Unconfirmed observations were withheld from year search.')
                result['partial_measurements']=True
    return archive_result(result, reassess=reassess, matched=source.matched(p),
                          critical=p.get('critical_review')) if general else result


ARCHIVE_POLICY = 'municipal-archive-1'


def hosting_only(readings):
    """Both complete readings explicitly found no attribution. Never resolve opposing claims."""
    for stage in C.READS:
        rows = readings[stage]['rows']
        for field in ('issuer','relationship'):
            row = rows.get(field,{})
            if row.get('status') not in ('absent','ambiguous') or row.get('value') or not row['reason'].strip():
                return False
        decision = rows.get('decision',{})
        if decision.get('status')!='supported' or decision.get('value')!='retain':
            return False
    return True


def hosting_claim(publisher):
    return dict(publisher, field='relationship', value='hosted_only',
                reason='Verified municipal hosting only. Authorship and affiliation are unknown.')


def paired_day(result):
    """An explicit document day can separately corroborate a short date.
    Never treat this as evidence of issue, execution or measurement."""
    groups=result.get('information_dates',[])
    if (not result.get('paired_dateline_check') or len(groups)!=1
            or result.get('information_date_version')!=6 or result.get('partial_measurements')
            or C.required_basis(result['label']['role']) in ('meeting','reporting')):
        return None
    g=groups[0]
    if (g.get('kind')!='document' or g.get('scope')!='document' or len(g['dates'])!=1
            or not g.get('refs') or not g.get('independent_refs')):
        return None
    day=g['dates'][0]['value']
    if len(day)!=10 or not printed_day(day,g['dates'][0]['printed']):
        return None
    for stage,key in zip(C.READS,('refs','independent_refs')):
        read=result['readings'][stage]
        if read.get('unresolved_measurements'):
            return None
        obs=[o for o in read['rows'].get('date',{}).get('observations',[]) if o['function']=='document_dateline']
        if len(obs)!=1 or obs[0]['normalized']!=day or not printed_day(day,obs[0]['printed']):
            return None
        if set(obs[0]['refs']).isdisjoint(g[key]):
            return None
    return day


def agent_dateline(row, *, text_first=False, paired=None):
    """A dateline has no governing authority, even when both readers confirm it."""
    dates = [o for o in row.get('observations',[]) if o['function']=='document_dateline']
    if row.get('status') not in ('absent','ambiguous') or row.get('value') or len(dates)!=1:
        return None
    obs = dates[0]
    stamp = obs.get('normalized','')
    if (obs.get('error') or (obs['century'] and stamp!=paired) or not obs['reason'].strip()
            or not C.date_parts('issued:'+stamp)[1] or not explicit_year(obs,stamp[:4])):
        return None
    pages = {k for k in obs['refs'] if re.fullmatch(r'p[1-9]\d*\.image',k)}
    if text_first:
        pages = {int(k[1:].split('.')[0]) for k in pages}
        pages.update(int(k[1:].split(':')[0]) for k in obs['refs'] if k.startswith('t'))
    day = date.fromisoformat(stamp)
    if len(pages)==1 and obs['weekday'] in ('none',day.strftime('%A')):
        return day, pages.pop()


def context_year(r, *, matched=False):
    """Verify two independent document-level observations without creating a date claim."""
    if (r.get('agent_policy') not in (source.V462, *source.DATE_POLICIES) or r.get('classification') != 'context_only'
            or r.get('date_gate_passed') or r['label']['year_field'] or r['label']['dates']
            or 'Conflicting date or printed weekday' in r['issues']):
        return None
    if any(note['status'] in ('conflict','supported') for note in r['date_notes']):
        return None
    confirmed = []
    for stage in C.READS:
        row = r['readings'][stage]['rows'].get('date', {})
        if r['agent_policy'] in source.DATE_POLICIES:
            match = agent_dateline(row, text_first=r.get('catalogue_review', {}).get('text_first'), paired=paired_day(r))
            if not match:
                return None
            confirmed.append(match)
            continue
        if row.get('status') not in ('absent', 'ambiguous') or row.get('value'):
            return None
        dates = [o for o in row.get('observations',[]) if o['function']=='document_dateline']
        if len(dates)!=1:
            return None
        obs = dates[0]
        if obs.get('error') or not obs['reason'].strip() or obs['century']:
            return None
        pages = {k for k in obs['refs'] if re.fullmatch(r'p[1-9]\d*\.image', k)}
        if len(pages)!=1:
            return None
        token = obs['printed'].strip()
        match = re.fullmatch(r'(\d{1,4})[-./](\d{1,2})[-./](\d{1,4})', token)
        if not match:
            return None
        a,m,b = match.groups()
        y,d = (a,b) if len(a)==4 else (b,a)
        if len(y)!=4 or len(d)>2:
            return None
        try:
            stamp = date(int(y),int(m),int(d))
        except ValueError:
            return None
        if obs['weekday'] not in ('none',stamp.strftime('%A')):
            return None
        confirmed.append((stamp,pages.pop()))
    if confirmed[0]==confirmed[1]:
        return confirmed[0][0].year
    # Different pages can repeat the same dateline. Both readers must have
    # cited the identical full date in validated text. It grants no date claim.
    day = confirmed[0][0]
    if (matched and r['agent_policy'] in source.DATE_POLICIES and r.get('catalogue_review', {}).get('text_first')
            and day == confirmed[1][0]):
        pair = [o for stage in C.READS for o in r['readings'][stage]['rows']['date']['observations']
                if o['function']=='document_dateline']
        token = pair[0]['printed'].strip()
        if (all(any(k.startswith('t') for k in o['refs']) for o in pair)
                and token == pair[1]['printed'].strip() and D.dated_line(day.isoformat(),token,full_year=True)):
            return day.year


def archive_result(original, *, reassess=False, matched=False, critical=False):
    """Apply only preservation rules. Never infer fields or edit a sealed reading."""
    from copy import deepcopy
    r = deepcopy(original)
    label, claims, gates = r['label'], r['claims'], r['gates']
    optional = {'Unverified date','Missing or conflicting governing date','Conflicting date or printed weekday',
                'No registered subject independently supported'}
    # Hosting and the supported municipal relationship can suffice for context.
    # An explicit conflict of identities cannot be treated as a missing imprint.
    for k in ('issuer','purpose','subtype'):
        if all(x['rows'].get(k,{}).get('status') != 'conflict' for x in r['readings'].values()):
            optional.add('Unverified '+k)
    # A completed check can explicitly decline a topic. Withhold the topic
    # and release context only. Missing checks and invalid evidence still block.
    if critical and r['validation']=='independently_reviewed':
        for t in r['withheld_topics']:
            key='topic/'+t
            if (r['judgments'].get(key,{}).get('result')=='unable_to_judge'
                    and key in r['readings'].get('adjudicate',{}).get('rows',{})
                    and key not in claims and t not in label['topics']):
                optional.add('Unverified '+key)
    if ((r['agent_policy'] in source.PRESERVATION_POLICIES or reassess and r['agent_policy']==source.V4)
            and (critical!=4 or 'municipality' in claims) and hosting_only(r['readings'])):
        # No claim of authorship. This relationship can only describe a verified
        # publisher binding, and it can never authorize downstream reading.
        optional.add('Unverified relationship')
        claims['relationship'] = hosting_claim(claims['publisher'])
        label['relationship'] = 'hosted_only'
    limits = [v for v in r['issues'] if v in optional]
    if r.get('historical_context'):
        limits.append('Earlier original retained only for verified information in the selected years.')
    if r.get('sheet_screen'):
        limits.append('Review scoped to selected years. Other annual sheets remain in the original workbook.')
    if r.get('literal_cells'):
        limits.append('Only visible workbook literals reviewed. Formulas, links and print layout unverified.')
    if any(x['rows'].get('decision',{}).get('context_only') for x in r['readings'].values()):
        limits.append('Source review limits preservation to context.' if critical and critical>=3
                      else 'Incomplete source. Preserve for context only.')
        gates['classification_evidence']['state'] = 'partial'
    blocks = [v for v in r['issues'] if v not in optional]
    if any(x['rows'].get('use',{}).get('value')=='restricted' for x in r['readings'].values()):
        blocks.append('A reader identified a restriction on use')
    if not (label['subtype'] or label['purpose']) and not (critical and
            {'Unverified subtype','Unverified purpose'}<=set(limits)):
        blocks.append('Neither document subtype nor purpose was established')
    if r['validation']!='independently_reviewed':
        blocks.append('Independent review incomplete')
    if not label['topics'] and any(x['result']=='validation_incomplete'
                                   for k,x in r['judgments'].items() if k.startswith('topic/')):
        blocks.append('Subject review incomplete')
    if 'date' in claims and not r['date_gate_passed']:
        # A date in another role stays in the readings, never the catalogue.
        del claims['date']
    for stage, reading_ in r['readings'].items():
        row = reading_['rows'].get('date')
        if row:
            r['date_notes'].append(dict(stage=stage, status=row['status'], value=row['value'],
                                        printed=row['printed'], reason=row['reason'], refs=row['refs'],
                                        observations=row.get('observations', [])))
    state = 'held' if blocks else 'pending_approval'
    kind = 'held' if blocks else 'context_only' if limits else 'verified'
    label['uncertainty'] = ' | '.join(blocks + limits)
    r.update(archive_policy=ARCHIVE_POLICY, classification=kind, state=state, issues=blocks,
             resolution_issues=[dict(id=x,outcome='blocked',reason=x) for x in blocks])
    if year := context_year(r, matched=matched):
        r['context_year'] = year
    gates['classification'].update(state=kind,issues=blocks)
    gates['classification_evidence'].update(supported=sorted(claims),unresolved=sorted(set(REQUIRED)-claims.keys()))
    gates['archive'].update(state=state,eligible=not blocks)
    gates['optional_metadata']['issues'].extend(limits)
    gates['source_review'].update(state='requires_archive' if source_review_allowed(r) else 'ineligible')
    if not source_review_allowed(r):
        gates['decision_extraction'].update(state='held')
    return r


def source_review_allowed(r):
    return (r['classification']=='verified' and r['date_gate_passed']
            and r['label']['year_field'] in ('meeting','issued')
            and r['label']['relationship']=='municipal')


def authorize(p, r):
    """After replay of every receipt, check the archive projection against the sealed source."""
    s = source.Source(p)
    if p.get('scope_text_version')==2:
        # Reconstruct the exact mandatory opening from the replayed navigation.
        for entry in r['inspections']:
            if entry.get('suggested_pages'):
                s.scope_pages=set(entry['suggested_pages'])
    label, claims = r['label'], r['claims']
    if r.get('use_context') or r['readings']['initial'].get('prior_use'):
        L.require(bidder_proof(p,r['readings']) and claims['use']['value']=='description_only'
                  and r.get('use_context')==dict(nonbidder_run=p['nonbidder_run'],purpose='archive_preservation'),
                  'Changed bidder-only evidence or collection')
    if resolution:=r.get('catalogue_review',{}).get('role_resolution'):
        L.require(p.get('compact_review',0)>=3 and resolution==role_resolution(r,source_check=s)
                  and (p.get('compact_review',0)<4 or resolution.get('reader_printed'))
                  and resolution['value']==label['role'], 'Changed type adjudication')
    general = r.get('archive_policy') == ARCHIVE_POLICY and p['agent_policy'] in source.SUBJECT_CHECKS
    context = general and r['classification']=='context_only'
    required = set(REQUIRED) - ({'date','issuer','purpose','subtype'} if context else set())
    L.require(source.current(p) and r['agent_policy'] == p['agent_policy'] and r['state'] == 'pending_approval'
              and not incomplete(r['readings']) and not r['issues'] and required <= claims.keys()
              and claims['use']['value'] in ('clear', 'description_only')
              and label['decision']=='retain' and (label['subtype'] or label['purpose']
                  or p.get('critical_review') and context and
                  {'Unverified subtype','Unverified purpose'}<=set(r['gates']['optional_metadata']['issues']))
              and not set(label['topics']).intersection(r['withheld_topics'])
              and all(not s.required(r['readings'][role]['seen'],role=role) for role in C.READS),
              'Incomplete independent classification or unresolved restriction')
    if p.get('sheet_screen'):
        L.require(context and r.get('sheet_screen')==p['sheet_screen'] and r['topic_coverage']=='partial',
                  'Changed workbook review scope')
    if p.get('literal_cells'):
        L.require(context and r.get('literal_cells') and not r['proof']['passages'],'Workbook literals are context only')
    if p.get('information_dates'):
        expected = information_dates.confirmed(s,r['readings'],label=label)
        L.require(r.get('information_dates')==expected and r.get('information_date_version',1)==p['information_dates'],
                  'Changed information dates')
    L.require(r.get('context_year')==context_year(r, matched=source.matched(p)), 'Changed context year')
    if r['date_gate_passed']:
        L.require(label['year_field'] == (C.required_basis(label['role']) or 'issued')
                  and claims['date']['value'] == label['year_field'] + ':' + label['dates'][label['year_field']],
                  'Changed governing date')
    else:
        L.require(context and not label['dates'] and label['year_field'] is None and 'date' not in claims,
                  'Unverified governing date')
    if general and not context and not label['topics']:
        L.require(not any(k.startswith('topic/') for k in claims)
                  and safe_subject_omission(s, r['readings']), 'Missing independent subject omission evidence')
    bound = provenance(p,r['readings']) if p['agent_policy'] != source.LEGACY else {}
    if source.external_pdf(p):
        withheld=(context and label['issuer'] is None and 'issuer' not in claims
                  and 'Unverified issuer' in r['gates']['optional_metadata']['issues']
                  and all(row['rows'].get('issuer',{}).get('status')!='conflict'
                          for row in r['readings'].values()))
        L.require('municipality' in bound and all(k in claims for k in BOUND) and (label['issuer'] or withheld)
                  and label['relationship']=='external_context','Missing government source or independent jurisdiction evidence')
    if label.get('relationship')=='hosted_only':
        L.require(context and p['agent_policy'] in source.ARCHIVE_POLICIES and 'issuer' not in claims
                  and hosting_only(r['readings']), 'Missing proof of hosting-only context')
        bound['relationship'] = hosting_claim(bound['publisher'])
    if any(x['rows'].get('decision',{}).get('context_only') for x in r['readings'].values()):
        L.require(context, 'Incomplete source requires context-only storage')
    if bound:
        L.require(r['validation']=='independently_reviewed' and r['gates']['archive']['eligible']
                  and all(label[k] == claims.get(k,{}).get('value') for k in INTERPRETED if k not in ('use','date')),
                  'Changed classification or incomplete review')
    targeted = focused(p)
    pending = catalogue_questions(p,r['readings']) if targeted else {}
    agreed = not targeted and agreed_pdf(p, r['readings'])
    if targeted:
        judge = r['readings'].get('adjudicate',{})
        if p.get('record_review'):
            pending = record_review.outstanding(pending,judge)
        L.require(set(judge.get('rows',{}))==set(pending) and not judge.get('rejected')
                  and not judge.get('stopped'), 'Changed targeted catalogue check')
    # Reconstruct the same page detail that each reader received. A preview
    # cannot stand in for the independent reader's original, or vice versa.
    independent = (source.Source(p,role='independent')
                   if s.document and p.get('critical_review')==4 else s)
    witnesses = (*C.READS,'corroborate') if p.get('record_review') else C.READS
    for k, claim in claims.items():
        if k in bound:
            L.require(claim == bound[k] and label[k] == bound[k]['value'], 'Changed hosting evidence')
            continue
        L.require(len(set(claim['verified_by'])) >= 2, 'Insufficient original support')
        confirmed = agreed or targeted and k not in pending
        if confirmed:
            L.require(set(claim['verified_by'])==set(C.READS), 'Missing independent PDF confirmation')
        elif s.catalogue:
            L.require('adjudicate' in claim['verified_by']
                      and set(witnesses).intersection(claim['verified_by']),
                      'Missing final catalogue check')
        if not confirmed and p['agent_policy'] in source.SUBJECT_CHECKS and k.startswith('topic/'):
            ruling = r['readings'].get('adjudicate', {}).get('rows', {}).get(k)
            L.require(ruling and 'adjudicate' in claim['verified_by']
                      and set(witnesses).intersection(claim['verified_by'])
                      and key(ruling) == k and claim['reason'] == ruling['reason'],
                      'Missing or changed subject verification')
        selected = 'adjudicate' if 'adjudicate' in claim['verified_by'] else 'initial'
        row = r['readings'][selected]['rows'][k]
        L.require(claim['sources']==row['refs'] and claim['evidence']==row['evidence'],
                  'Changed claim evidence')
        for stage in claim['verified_by']:
            reading_ = r['readings'][stage]
            row = reading_['rows'][k]
            original = independent if stage in ('independent','corroborate') else s
            L.require(row['status'] == 'supported' and row['value'] == claim['value']
                      and row['evidence'] == validate(original, row, reading_['seen'], judging=stage=='adjudicate'),
                      'Changed classification evidence')
    proof = transcription(s, r['readings'])
    L.require(proof == r['proof'], 'Changed transcription evidence')
    return proof['passages']
