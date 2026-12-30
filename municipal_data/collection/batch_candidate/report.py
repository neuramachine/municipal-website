"""Read frozen baselines only after forming model requests. No cross-feeding references."""
from collections import Counter
import json
from statistics import median
import ledger as L
from . import store as S, workflow as W, evidence as E, contract as C, monitor


def baseline():
    base=L.HERE
    checks=base/'session-check'
    session=L.read(checks/'comparison.json')
    L.require(session['raw_sha256']==L.digest(checks/'results.json'),'Original session checks changed')
    results=L.read(checks/'results.json')
    out={}
    for i,r in session['cases'].items():
        src=results[i]
        L.require(src['sha']==r['sha256'],'Mismatched session check')
        receipts=[row['receipt'] for row in src['desk']]
        L.require(all(x['provider']=='codex' and x['model']=='codex:gpt-6.2-sol' and
                      x['effort']=='low' for x in receipts),'Unexpected baseline model')
        out[int(i)]=dict(sha=r['sha256'],group='session-check',
            tokens=sum(x['input_tokens']+x['output_tokens'] for x in receipts),
            reference=dict(r['final_metadata'],topics=r['final_topics']),
            desk=r['desk_effective_draft'],status=r['status']['status'])
    L.require(sum(x['tokens'] for x in out.values())==session['desk']['tokens'],'Session totals changed')
    # The cost and switch studies had different task boundaries. Do not pool.
    for f in ('model-cost/comparison','model-cost/revised-rules','model-switch/comparison'):
        for t in L.read(base/(f+'.json'))['trials']:
            if (t['model'],t['effort'])!=('gpt-6.2-sol','low'):
                continue
            i=t['item']
            if i in out:
                L.require(out[i]['sha']==t['sha256'],'Source changed between comparisons')
            usage=t['usage']
            counted=sum(r['receipt']['input_tokens']+r['receipt']['output_tokens'] for r in t['turns'])
            out[i]=dict(sha=t['sha256'],group=f,tokens=None if t.get('usage_may_be_incomplete')
                        or counted!=usage['totalTokens'] else counted)
    # These adjudicated references were sampled. Missing topics are not negatives.
    for i,v in L.read(base/'economy/comparison/results.json')['documents'].items():
        b=out.setdefault(int(i),dict(sha=v['sha'],group='economy',tokens=None))
        L.require(b['sha']==v['sha'],'Different economy original')
        if v['reviewed_fields_complete']:
            claims={k:c['final'] for k,c in v['claims'].items() if c['result'] in ('confirmed','corrected')}
            b['reference']={k:claims[k] for k in ('role','title','date') if k in claims}
            b['reference']['topics']=[k[6:] for k,x in claims.items() if k.startswith('topic:') and x is True]
            b['negative']=[k[6:] for k,x in claims.items() if k.startswith('topic:') and x is False]
    return out


def freeze(db):
    b=baseline()
    for i,r in b.items():
        if db.execute('SELECT 1 FROM docs WHERE id=? AND packet IS NOT NULL',(i,)).fetchone():
            L.require(r['sha']==S.packet(db,i)['bound']['sha'],'Different baseline bytes')
    with db:
        if S.setting(db,'baselines') is None:
            S.setting(db,'baselines',b)
        else:
            L.require(S.setting(db,'baselines')==json.loads(L.encode(b)),'Frozen historical results changed')


def diagnostics(result,ref):
    # Literal comparisons are diagnostic. Equivalent translations, role granularity
    # and new topics all need a separate, source-bound assessment.
    claims=result['claims']
    topics={v['value'] for k,v in claims.items() if k.startswith('topic/')}
    reference=ref['reference']
    known=set(reference['topics'])
    return dict(literal_match={k:C.norm(str(claims.get(k,{}).get('value','')))==C.norm(str(reference[k]))
                               for k in ('role','title','date') if k in reference},
                matched_topics=sorted(known&topics),missing_ids=sorted(known-topics),
                other_ids=sorted(topics-known),known_negatives=sorted(topics&set(ref.get('negative',[]))))


def pairs(db):
    """Only the four direct desk comparisons have like-for-like draft records."""
    historic=S.setting(db,'baselines') or {}
    records={}
    for i,raw in db.execute('SELECT id,result FROM docs WHERE result IS NOT NULL'):
        ref=historic.get(str(i),{})
        result=json.loads(raw)
        if result.get('validation') in ('validation_not_run','validation_incomplete'):
            continue
        if 'coverage' in result:
            p=S.packet(db,i)
            L.require(p['bound']['sha']==result['sha256'],'Mismatched source')
            records[i]=dict(id=i,sha256=result['sha256'],candidate=result['claims'],
                    candidate_status=result['state'],units=list(p['atoms']),proof_needed=p['proof_needed'],
                    result_hash=E.digest(result),evidence_hash=E.digest(p))
            if 'desk' in ref:
                old=ref['desk']
                before={k:old[k] for k in ('role','title','date') if old.get(k) and old[k].get('value')}
                before.update({'topic/'+v['label']:v for v in old['topics']})
                records[i].update(baseline=before,baseline_status=ref['status'])
            continue
        if 'desk' not in ref:
            continue
        L.require(result['sha256']==ref['sha'],'Wrong source for evaluation')
        old=ref['desk']
        before={k:old[k] for k in ('role','title','date') if old.get(k) and old[k].get('value')}
        before.update({'topic/'+v['label']:v for v in old['topics']})
        after={k:v for k,v in result['claims'].items()
               if k in ('role','title','date') or k.startswith('topic/')}
        records[i]=dict(id=i,sha256=ref['sha'],candidate=after,baseline=before,
                        municipality=S.packet(db,i)['bound']['city'],
                        candidate_status=result['state'],baseline_status=ref['status'])
    return records


def report(db):
    from . import pricing
    config=S.setting(db,'config')
    docs=db.execute('SELECT id,state,detail,result,seal FROM docs ORDER BY id').fetchall()
    states=Counter(r['state'] for r in docs)
    gate_states={k:Counter() for k in ('classification','searchable_text','decision_extraction',
                                      'governing_date','context_search','archive')}
    reasons=Counter()
    cities=set()
    receipts=[]
    total=Counter()
    projected=Counter()
    costs={}
    active=0
    ordinary=[]
    comparisons={}
    verified=known=0
    for row in docs:
        i=row['id']
        receipt=dict(id=i,state=row['state'],detail=row['detail'])
        receipts.append(receipt)
        if row['state'] in ('held','blocked','deferred'):
            reasons.update(set((row['detail'] or 'unknown').split(' | ')))
        if not row['seal']:
            continue
        p=S.packet(db,i)
        b=p['bound']
        cities.add(b['city'])
        known+=int(bool(b['archive']))
        result=json.loads(row['result'] or 'null')
        if result and result.get('gates'):
            receipt['gates']=result['gates']
            if 'page_states' in result:
                receipt['pages']=dict(Counter(result['page_states'].values()))
            if (result.get('proof') or {}).get('history'):
                receipt['passages']=dict(Counter(v['status'] for v in result['proof']['history'].values()))
            if (result.get('proof') or {}).get('corrections'):
                receipt['corrections']={k:v['status'] for k,v in result['proof']['corrections'].items()}
            for gate,counts in gate_states.items():
                if gate in result['gates']:
                    counts[result['gates'][gate]['state']]+=1
        if result and result['classification']=='verified':
            verified+=1
        requests=db.execute('SELECT * FROM requests WHERE doc=? AND seal=?',(i,row['seal'])).fetchall()
        tokens=pricing.totals(requests,W.mode(db))
        active+=int(any(r['state']=='submitted' for r in requests))
        if tokens['requests']:
            role=result['label'].get('role') if result else None
            group=str(role or p['format'])+('/ordinary' if len(p['sections'])==1 else '/multi_section')
            entry=costs.setdefault(group,Counter())
            entry.update(documents=1,receipt_usd=tokens['cost']/W.DOLLAR,unknown=tokens['unknown'])
        total.update(tokens)
        estimates={}
        if S.setting(db,'recovery'):
            estimates={'isolated_reservation':S.setting(db,'recovery')['estimated_reserve_nanousd']/W.DOLLAR}
            projected.update(estimates)
        elif row['state'] not in ('blocked','deferred'):
            plan=W.preflight(p,config,transport=W.mode(db),legacy=S.setting(db,'contract')=='claims-2')
            estimates={k:plan[k]/W.DOLLAR for k in ('illustrative_without_disputes','maximum_without_disputes','ceiling')}
            projected.update(estimates)
        units=p['coverage']['units']
        if tokens['requests'] and len(p['sections'])==1 and not tokens['unknown'] and result:
            ordinary.append(tokens['cost']/W.DOLLAR)
        receipt.update(city=b['city'],sha=b['sha'],format=p['format'],archive=b['archive'],
                       gaps=b.get('archive_info',{}).get('gaps'),units=units,sections=len(p['sections']),
                       dispositions_required=len(p['atoms']),views=len(p['images']),
                       proof_needed=p['proof_needed'],proof_issues=p['defects'],estimates_usd=estimates,
                       tokens_nanousd=dict(tokens),usd=tokens['cost']/W.DOLLAR,
                       stages=dict(Counter(r['stage']+'/'+r['state'] for r in requests)))
        ref=(S.setting(db,'baselines') or {}).get(str(i),{})
        if (ref.get('tokens') and ref['sha']==b['sha'] and result and not tokens['unknown']
                and not any(r['retries'] or r['state']!='done' for r in requests)):
            comparisons[i]=dict(source=ref['group'],codex=ref['tokens'],batch=tokens['input']+tokens['output'])
    limit=(S.setting(db,'limit') or 0)/W.DOLLAR
    planned=W.planned_spend(db)/W.DOLLAR
    actual=total['cost']/W.DOLLAR
    done=sum(states[k] for k in ('pending_approval','excluded','held','blocked','deferred'))
    retry_missing=db.execute("SELECT count(*) FROM retries WHERE cost>0").fetchone()[0]
    attempted=sum(bool(r.get('tokens_nanousd',{}).get('requests')) for r in receipts)
    individual=[]
    if W.mode(db)!='batch':
        for r in db.execute('''SELECT r.*,j.remote,j.state AS job_state,j.detail FROM requests r
                               JOIN jobs j ON j.id=r.job ORDER BY j.rowid'''):
            individual.append(dict(job=r['job'],response_id=r['remote'],request=r['id'],
                        doc=r['doc'],section=r['section'],stage=r['stage'],state=r['job_state'],
                        error=r['error'],cost_nanousd=r['cost'],usage=pricing.from_line(r,W.mode(db)),
                        **json.loads(r['detail'])))
    return dict(mode=W.mode(db),recovery=S.setting(db,'recovery'),individual=individual,count=len(docs),active=active,submitted_documents=attempted,
        cost_by_role_size=costs,per_attempt_usd=actual/attempted if attempted else None,
        per_pending_usd=actual/states['pending_approval'] if states['pending_approval'] else None,cities=len(cities),states=dict(states),archive_known=known,imported=0,
        classification_verified=verified,gate_states=gate_states,holds=dict(reasons),budget_usd=limit,
        estimates_usd={k:round(v,9) for k,v in projected.items()},token_totals_nanousd=dict(total),receipt_priced_usd=actual,
        reserved_including_usage_usd=W.spent(db)/W.DOLLAR,unreported_or_pending=total['unknown']+retry_missing,
        retry_reservations_usd=db.execute('SELECT coalesce(sum(cost),0) FROM retries').fetchone()[0]/W.DOLLAR,
        remaining_usd=round(limit-planned,9),reserved_usd=round(planned-actual,9),organization_billing=None,
        median_ordinary_receipted_usd=median(ordinary) if ordinary else None,
        completion=(states['pending_approval']+states['excluded'])/len(docs) if docs and done==len(docs) else None,
        comparisons=comparisons,paused=bool(S.setting(db,'paused')),
        remote_jobs=[dict(r) for r in db.execute('SELECT id,remote,state FROM jobs')],
        monitoring={r['remote']:json.loads(r['detail'] or '{}') for r in db.execute(
            "SELECT remote,detail FROM jobs WHERE state='active'")},
        server_errors=list(monitor.server_errors(db)),
        undeleted_files=db.execute('SELECT count(*) FROM files WHERE deleted=0').fetchone()[0],
        quality=dict(status='validation_not_run',metadata_accuracy=None,topic_recall=None,
                     unsupported_topics=None,citation_validity=None,false_approvals=None),
        documents=receipts)
