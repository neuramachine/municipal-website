"""One offline check of unchanged receipts. Quality references are consulted after resolution."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path

import ledger as L
from . import contract as C, simplified_review as X, workflow as W, store as S
from . import passage_proof as P, context_review as V, handoff_check

PAID=S.ROOT/'simplified/validation'
REFERENCE=PAID/'result.json'
OUTPUT=S.ROOT/'source-review.json'


def readings(history,recovery,i):
    """Return compatible source judgments and their request identities, before scoring."""
    p,_,_,rows,missing,_=X.fold(history,i)
    groups=defaultdict(dict)
    sources={}
    def remember(row):
        key=row['section']+'/'+row['stage']
        L.require(key not in sources,'Duplicate judgment')
        sources[key]=dict(request=row['id'],response=row['remote'],model=row['model'],effort='low',
                          seal=row['seal'],cost=row['cost'],response_sha256=L.sha(row['response'].encode()))
    for row in rows:
        sid,stage=row['section'],row['stage']
        if stage=='adjudicate' and sid+'/adjudicate' in missing:
            continue
        _,groups[sid][stage]=X.read_receipt(history,S.packet(history,i),row)
        remember(row)
    for row in recovery.execute("""select r.*,j.remote,j.state job_state from requests r
            join jobs j on j.id=r.job where doc=? order by j.rowid""",(i,)):
        L.require(S.packet(recovery,i)==p and row['stage']=='proof' and row['section'] not in groups,
                  'Recovery input changed')
        body,answer=X.read_receipt(recovery,p,row)
        sid=row['section']
        prior={s:v['proof'] for s,v in groups.items() if 'proof' in v}
        L.require(body==C.body(P.scope(p,sid,prior),'proof',{},W.models()),'Proof request changed')
        groups[sid]['proof']=answer
        remember(row)
    new=dict(p,source_review=True)
    L.require(S.current_contract(new),'Review contract changed')
    # Only the local release rules changed. The original readings and schema are unchanged.
    for sid,answers in groups.items():
        for stage in answers:
            def body(packet):
                if stage=='proof':
                    prior={s:v['proof'] for s,v in groups.items() if 'proof' in v}
                    return C.body(P.scope(packet,sid,prior),stage,{},W.models())
                return C.body(packet,stage,answers,W.models(),sid)
            L.require(body(p)==body(new),'Source review changed the question')
    return p,groups,sources


def recover(history,recovery,i):
    p,groups,sources=readings(history,recovery,i)
    new=dict(p,source_review=True)
    before=C.resolve(p,groups,preview=True)
    reviewed=C.resolve(new,groups,preview=True)
    assert not reviewed['proof'].get('pending') and reviewed['claims']==before['claims']
    primary=dict(new,classification_mode='primary')
    inputs={s:{'initial':v['initial']} for s,v in groups.items() if 'initial' in v}
    first=C.resolve(primary,inputs)
    assert first['validation']=='validation_not_run' and first['proof'] is None
    assert not first['merge_authorized'] and not first['date_gate_passed'] and not V.passages(primary,first)
    assert set(W.preflight(primary,W.models())['limits'])=={s+'/initial' for s in inputs}
    return new,reviewed,before,first,sum(v['cost'] for k,v in sources.items() if k.endswith('/initial'))


def evaluate(j,run,reference,original):
    p,r,prior,first,cost=run
    record=reference['documents'][j]
    assert C.digest(prior)==record['result_sha256'] and p['bound']['sha']==record['sha']
    approved=set(record['by_status']['supported'])
    before=prior['proof']['accepted']
    after=r['proof']['accepted']
    assert all(before.get(k)==text for k,text in after.items())
    assert set(before)==set().union(*(keys for status,keys in record['by_status'].items() if status!='withheld'))
    page,count,queries=X.search_checks(p,r)
    assert not page['publication_authorized'] and not r['merge_authorized'] and not r['decision_extraction_authorized']
    parts=p['passage_plan']['parts']
    pos=lambda keys:sum(parts[k]['end']-parts[k]['start'] for k in keys)
    # Include any rejected release itself in a negative lookup, even when no
    # alternative was retained as a proposal by the old worker.
    ctx=dict(id=page['id'],original=page['original'],sha=page['sha'],gates=r['gates'],passages=V.passages(p,r))
    removed={}
    for k in sorted(before.keys()-after.keys()):
        a=parts[k]
        hits=V.page_preview(p,r['proof'],before[k])['passages']+V.search([ctx],before[k])
        assert not any((v['source'],v['start'],v['end'])==(a['unit'],a['start'],a['end']) for v in hits)
        removed[k]=dict(reason=r['proof']['history'][k]['reason'],prior=next(
            name for name,keys in record['by_status'].items() if k in keys))
    truth=original['documents'][j]['reference']
    assert all(truth[k]['result'] in ('confirmed','corrected') for k in X.FIELDS)
    matched=[k for k in X.FIELDS if first['claims'].get(k,{}).get('value')==truth[k]['value']]
    context=r['date_context'] if r['date_gate_passed'] else None
    if context:
        assert r['claims']['date']['value']==truth['date']['value'] and truth['date']['source']==context['source']
    assert not prior['date_gate_passed']
    accepted=approved.intersection(after)
    return dict(city=record['city'],original=page['original'],sha=page['sha'],pages=page['pages'],
        role=r['label']['role'],topics=r['label']['topics'],proposals=r['proposals'],gates=r['gates'],
        initial_bound_matches=matched,prior_bound_matches=record['preview']['bound_matched'],initial_cost_nanousd=cost,
        date=context,date_reference=truth['date'],date_notes=r['date_notes'],omitted=removed,
        before=record['preview'],previous_supported=record['supported'],source_positions=record['total']['positions'],
        current=dict(preview=len(after),supported=len(accepted),positions=pos(accepted),unsupported=sorted(set(after)-approved),
                     lost=sorted(approved-set(after)),context=count,search_checks_per_path=queries),
        remaining_classification=record['remaining_classification'],issues=r['issues'],
        held={k:v.get('reason') for k,v in r['proof']['history'].items() if k not in after})


def run():
    if not __debug__:
        raise RuntimeError('Checks require assertions')
    assert L.digest(REFERENCE)=='0963205bb6ce088d086f28bda3c1e65b918b5d907714ae98974576dd125e2786'
    with closing(L.connect(X.ROOT/'sol.sqlite3','ro')) as h,closing(L.connect(PAID/'sol.sqlite3','ro')) as db:
        current={str(i):recover(h,db,i) for i, in h.execute('select id from docs')}
        assert len(current)==4
        assert W.spent(db)==W.planned_spend(db)
        total=W.spent(db)+W.spent(h)
    reference=L.read(REFERENCE)
    original=L.read(X.BASELINE)
    for group in reference['index'].values():
        assert all(L.digest(Path(f))==sha for f,sha in group.items())
    assert total==reference['finance']['both_runs']
    docs={}
    for j,t in current.items():
        d=docs[j]=evaluate(j,t,reference,original)
        print(j,d['current'],d['gates']['classification']['state'],d['date'],d['omitted'],flush=True)
    history=X.historical()
    context=L.read(S.ROOT/'context.json')
    history['documents']=[{k:d[k] for k in ('city','id','sha','original','gates','issues','date_gate_passed','date_context')}
                          for d in context['documents']]
    print('Historical replay exact',flush=True)
    check=handoff_check.check({int(j):(t[0],t[1],Path(docs[j]['original'])) for j,t in current.items()})
    summarize(docs,history,check,total,reference)


def summarize(docs,history,check,total,reference,repairs=None):
    cities=check['downstream']['cities']
    for d in [*docs.values(),*history['documents']]:
        d['in_sync_scope']=d['city'] in cities
    print('Readback',check['private_readback'],check['downstream']['sync'],flush=True)
    costs=dict(known_four_pdf_nanousd=total,initial_only_estimate_nanousd=sum(d['initial_cost_nanousd'] for d in docs.values()),
        measured_new_calls=0,measured_new_cost=0,assumption='Initial classification only at saved Standard token counts. No searchable proof or independent verification. Full reviewed path costs unchanged for the same responses.')
    totals=dict(positions=sum(d['current']['positions'] for d in docs.values()),supported=sum(d['current']['supported'] for d in docs.values()),
        source_positions=sum(d['source_positions'] for d in docs.values()),context=sum(d['current']['context'] for d in docs.values()),
        lost=sum(len(d['current']['lost']) for d in docs.values()),unsupported=sum(len(d['current']['unsupported']) for d in docs.values()),
        bound_matches=sum(len(d['initial_bound_matches']) for d in docs.values()),date_admitted=sum(bool(d['date']) for d in docs.values()),
        verified=sum(d['gates']['classification']['state']=='verified' for d in docs.values()),
        pending_approval=sum(d['gates']['archive']['state']=='pending_approval' for d in docs.values()))
    result=dict(scope='One offline replay of previously studied documents. Reused independent AI judgments only. No human validation. Positions are original extraction offsets. No approval, translation or decision created.',
        documents=docs,before=reference['totals'],after=totals,historical=history,finance=costs,handoff=check,
        evidence=[str(REFERENCE),*reference['index']['files_sha256'],*reference['index']['historical_inputs_sha256'],
                  *history['sources'],*L.read(S.ROOT/'replay.json')['sources'],*(v['review'] for v in check['archived'].values())])
    if repairs:
        result['development_checks']=repairs
        result['evidence'].append(repairs['initial_output'])
    print(totals,costs,flush=True)
    expected=json.loads(L.encode(result))
    with OUTPUT.open('x',encoding='utf-8') as f:
        OUTPUT.chmod(0o600)
        json.dump(result,f,ensure_ascii=False,indent=2)
        f.write('\n')
    assert L.read(OUTPUT)==expected


if __name__=='__main__':
    run()
