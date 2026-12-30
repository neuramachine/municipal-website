"""Offline evaluation only. Inputs are distinct IDs and independent source checks.

Use None for unassessed checks. Keep failures in the population. An unassessed
claim is never counted as verified or assumed false.
"""


def ratio(n,d):
    return n/d if d else None


def accuracy(checks):
    checks=list(checks)
    known=[v for v in checks if v is not None]
    if not all(type(v) is bool for v in known):
        raise ValueError('Expected independent boolean checks or None')
    return dict(total=len(checks),correct=sum(known),incorrect=len(known)-sum(known),
                unassessed=len(checks)-len(known),accuracy=ratio(sum(known),len(known)))


def topics(reference,predicted,*,withheld=(),citations=None):
    """Evaluate ID membership separately from the citation selected for each ID."""
    ref,pred=set(reference),set(predicted)
    citations=citations or {}
    checks={t:citations.get(t,{}) for t in pred}
    supported={t for t in pred & ref if checks[t].get('exact') is True and checks[t].get('sufficient') is True}
    unsupported=(pred-ref)|{t for t in pred if any(checks[t].get(k) is False for k in ('exact','sufficient'))}
    return dict(predicted=sorted(pred),reference=sorted(ref),matches=sorted(pred & ref),
                false_positives=sorted(pred-ref),missed=sorted(ref-pred),withheld=sorted(set(withheld)),
                supported=sorted(supported),unsupported=sorted(unsupported),
                unassessed=sorted(pred-supported-unsupported),missed_supported=sorted(ref-supported),
                precision=ratio(len(pred & ref),len(pred)),recall=ratio(len(pred & ref),len(ref)),
                supported_precision=None if pred-supported-unsupported else ratio(len(supported),len(pred)),
                exact_citation=accuracy(c.get('exact') for c in checks.values()),
                citation_sufficiency=accuracy(c.get('sufficient') for c in checks.values()))


def records(rows):
    """One row per attempted document, including holds and unsuccessful storage."""
    rows=list(rows)
    if len({r['id'] for r in rows})!=len(rows):
        raise ValueError('Duplicate document')
    accepted=[r for r in rows if r['approved']]
    eligible=[r for r in rows if r['eligible']]
    stored=[r for r in rows if r['stored']]
    def ids(group):
        return [r['id'] for r in group]
    def population(k):
        return {r['id']:r[k] for r in rows if r.get(k) is not None}
    def totals(k):
        values=population(k)
        return dict(total=sum(values.values()) if len(values)==len(rows) else None,
                    known=sum(values.values()),missing=[r['id'] for r in rows if r['id'] not in values])
    def pool(k,group):
        return {(r['id'],t) for r in group for t in r[k]}
    def score(name,group):
        return topics(pool('reference',rows),pool(name,group),
                      withheld=pool('withheld',group),citations={
                          (r['id'],t):v for r in group for t,v in r.get('citations',{}).items()})
    holds=[r for r in rows if not r['stored']]
    return dict(attempted=ids(rows),eligible=ids(eligible),approved=ids(accepted),stored=ids(stored),
                completion=ratio(len(stored),len(rows)),
                eligible_stored=ids([r for r in eligible if r['stored']]),
                eligible_storage_rate=ratio(sum(bool(r['stored']) for r in eligible),len(eligible)),
                unexpected_storage=ids([r for r in stored if not r['approved'] or not r['eligible']]),
                technical_holds=ids([r for r in holds if r.get('technical_hold')]),
                justified_holds=ids([r for r in holds if r.get('evidence_hold')]),
                unclassified_failures=ids([r for r in holds if not r.get('technical_hold') and not r.get('evidence_hold')]),
                accepted_claims=score('approved_topics',accepted),candidates=score('candidates',rows),
                verified=score('verified',rows),
                metadata=accuracy(r.get('metadata_correct') for r in accepted),
                governing_date=accuracy(r.get('date_correct') for r in accepted),
                searchable_fidelity=accuracy(v for r in rows for v in r['passage_checks']),
                actual_usd=totals('actual_usd'),estimated_usd=totals('estimated_usd'))


def catalogue_fields(rows):
    """Score stored values against independently reviewed alternatives, including missed files.

    Each row has id, eligible, stored and fields. Each field carries a list of
    accepted reference strings (empty when genuinely absent) and the returned
    string or None. A governing date includes its basis. Topics are separate.
    """
    keys=('role','date','title','issuer')
    counts={key:dict(supported=0,submitted=0,correct=0) for key in keys}
    seen=set()
    eligible=stored=clean=complete=0
    for row in rows:
        if row['id'] in seen:
            raise ValueError('Duplicate document')
        seen.add(row['id'])
        if type(row['eligible']) is not bool or type(row['stored']) is not bool:
            raise ValueError('Unresolved document eligibility or storage')
        if not row['eligible'] and not row['stored']:
            continue
        eligible+=row['eligible']
        stored+=row['stored']
        precise=row['eligible'] and row['stored']
        full=precise
        has_value=False
        for key in keys:
            field=row['fields'][key]
            if field.get('status') in ('unable_to_judge','validation_incomplete','validation_not_run','pending','provisional'):
                raise ValueError('Unresolved field review')
            alternatives=field['reference']
            value=field['returned']
            if not isinstance(alternatives,list) or not all(isinstance(v,str) and v.strip() for v in alternatives):
                raise ValueError('Expected reviewed field alternatives')
            if value is not None and (not row['stored'] or not isinstance(value,str) or not value.strip()):
                raise ValueError('Only stored values can be submitted')
            has_value|=value is not None
            supported=row['eligible'] and bool(alternatives)
            correct=supported and value in alternatives
            counts[key]['supported']+=supported
            counts[key]['submitted']+=value is not None
            counts[key]['correct']+=correct
            if value is not None and not correct:
                precise=False
            if supported and not correct:
                full=False
        clean+=precise and has_value
        complete+=full and precise and has_value

    def metrics(supported,submitted,correct):
        return dict(supported=supported,submitted=submitted,correct=correct,
                    precision=ratio(correct,submitted),recovery=ratio(correct,supported))

    totals={k:sum(v[k] for v in counts.values()) for k in ('supported','submitted','correct')}
    return dict(fields={k:metrics(**v) for k,v in counts.items()},pooled=metrics(**totals),
                eligible=eligible,stored=stored,without_incorrect_fields=clean,complete_and_correct=complete)
