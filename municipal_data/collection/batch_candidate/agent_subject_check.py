"""Offline replay and controlled subject rulings. Never create or migrate historical receipts."""
from contextlib import closing
import json
from unittest.mock import patch

import ledger as L
from . import agent as G, approval as A, store as S, workflow as W, worker_result as V

CASES = {1332: 'approval-activation-agent-2', 30852: 'approval-activation-agent-2',
         6921: 'approval-activation-agent-2', 832: 'approval-agent-2-832'}


def authenticate(i):
    root = S.ROOT / CASES[i]
    worker = root / f'field-reviews/{i}.sqlite3'
    files = [worker, *(root/name for name in ('collection.sqlite3', 'corpus.sqlite3', 'receipts.json',
                                               'result.json', 'assessment.json', 'selection.json'))]
    before = {str(f): L.digest(f) for f in files}
    index = L.read(root/'receipts.json')['documents'][str(i)]
    with (patch.object(L, 'STATE', root), patch.object(L, 'ARCHIVE', root/'corpus.sqlite3'),
          closing(L.connect(worker, 'ro')) as db):
        item, bound = G.E.origin(i)
        p, groups, sources, r = V.completed(db, i, verified_bound=bound)
        assert p['agent_policy'] == 'source-agent-2'
        assert all(bound[k] == p['bound'][k] for k in ('sha','city','published','receipt','links','saved','url'))
        assert G.C.digest(p) == index['doc']['packet'] and L.digest(item['extraction']) == bound['saved']
        assert L.digest(L.original(item)) == index['doc']['sha256'] == bound['sha']
        assert G.replay(p, groups) == (None, r) and r == index['classification']
        assert A.eligible(p, r) == [] and r['state'] == 'pending_approval'
        assert len(sources) == len(index['requests'])
        for q in index['requests']:
            v = sources[q['section']+'/'+q['stage']]
            assert v['response'] == q['response_id'] and groups[q['section']][q['stage']] == q['answer']
            assert all(v[k] == q[k] for k in ('request','job','response_sha256','rendered_sha256'))
        assert dict(W.pricing.totals(db.execute('SELECT * FROM requests').fetchall(), 'standard')) == index['usage']
    assert all(L.digest(f) == h for f,h in before.items())
    print('Authenticated', i, len(sources), r['label']['topics'], flush=True)
    return p, groups, index, before


def simulate(old, groups, index, hashes, *, reject=()):
    """Exercise routing with fixed nominations. Script all new rulings outside the worker."""
    from . import test_agent as T
    p = dict(old, agent_policy=G.source.V3)
    assert G.C.digest(old) != G.C.digest(p)
    prior = index['classification']
    history, old_sizes = {}, []
    for sid, turn in groups.items():
        role, = turn
        (_, _, body), _ = G.replay(old, history)
        if role in G.C.READS:
            assert G.replay(p, history)[0] == (sid, role, body)
        else:
            old_sizes.append(W.estimate(body))
        history[sid] = turn
    history = {sid: t for sid,t in groups.items() if 'adjudicate' not in t}
    rows = prior['readings']['adjudicate']['rows']
    offered = {k for stage in G.C.READS for k,v in prior['readings'][stage]['rows'].items()
               if v['field']=='topic' and v['value'] in G.C.VOCAB and v['status']=='supported'}
    checks, views, sizes = {}, [], []
    while True:
        (sid, stage, body),_ = G.replay(p, history)
        assert stage == 'adjudicate'
        sizes.append(W.estimate(body))
        data = json.loads(body['input'][0]['content'][0]['text'])
        assert not data['correction'] and not data['results']['errors'], data['results']['errors']
        checks = data['subject_checks']
        assert set(checks) == offered and not offered.intersection(data['disputes'])
        assert set(data['required']) == offered | set(rows)
        views.extend(ref for ref in data['delivered'] if ref.startswith('p') and ref not in views)
        targets = {ref for refs in checks.values() for ref in refs}
        targets.update(ref for k in data['disputes'] for opt in data['disputes'][k] for ref in opt['refs'])
        missing = sorted(ref for ref in targets if ref.startswith('p') and ref not in views)
        if not missing:
            break
        history[sid] = {stage:T.submit(policy=G.source.V3,inspect=missing[:G.source.MAX_VIEWS])}
    # Fixed scripted selections, never external calls. Do not consult the independent assessment here.
    findings = []
    for k in data['required']:
        row = rows.get(k) or prior['readings']['initial']['rows'][k]
        if k in reject:
            findings.append(T.row('topic',row['value'],*row['refs'],status='absent',
                reason='Fixture rejection. The cited contribution does not establish services or beneficiaries.'))
        else:
            findings.append({key: v for key,v in row.items() if key!='evidence'})
    history[sid] = {stage:T.submit(*findings,policy=G.source.V3)}
    step, result = G.replay(p, history)
    assert not step and A.eligible(p,result) == [] and result['state']=='pending_approval'
    assert all(result['claims'][k] == prior['claims'][k] for k in G.review.REQUIRED)
    assert all(result['readings'][stage] == prior['readings'][stage] for stage in G.C.READS)
    assert set(result['withheld_topics']) == {k[6:] for k in reject}
    assert all('adjudicate' in result['claims'][k]['verified_by'] for k in offered - set(reject))
    assert len(views) == sum(len(t['views']) for t in result['inspections'] if t['stage']=='adjudicate')
    # Evaluate only after terminal resolution. No reference data enters a role input.
    i = p['bound']['id']
    assessment = L.read(S.ROOT/CASES[i]/'assessment.json')
    if 'documents' in assessment:
        assessment = assessment['documents'][str(i)]
    assert assessment['result_sha256'] == G.C.digest(prior)
    reference = set(assessment['reference_topics'])
    assert set(result['label']['topics']) == reference.intersection(prior['label']['topics'])
    old_calls = [q for q in index['requests'] if q['stage']=='adjudicate']
    old_in, old_out = (sum(q['usage'][k] for q in old_calls) for k in ('input','output'))
    extra = len(offered - set(rows))
    # Calibrate local input estimates on each original's actual judge calls. Retain the
    # historical inspection output and allow the same final output per additional key.
    inputs = round(old_in * sum(sizes) / sum(old_sizes))
    outputs = old_out + round(extra * old_calls[-1]['usage']['output'] / len(rows))
    cost = W.cost(W.models()['adjudicate'][0], inputs, outputs, mode='standard')
    delta = cost - sum(q['usage']['cost'] for q in old_calls)
    return dict(id=i, original_sha256=p['bound']['sha'], historical_files=hashes,
        authenticated_responses=len(groups), genuine_v2=dict(registered=prior['label']['topics'],
        adjudicated=sorted(rows), eligible=True, cost_usd=index['usage']['cost']/W.DOLLAR),
        simulated_only=dict(subject_checks=checks, added=extra, views=views, calls=len(sizes),
            judgments={k:result['judgments'][k] for k in checks}, supported=result['label']['topics'],
            withheld=result['withheld_topics'], excluded=result['excluded_proposals'],
            unchanged_omissions=sorted(reference-set(result['label']['topics'])),
            eligible=True, passages=[], metadata_unchanged=True, storage_attempted=False),
        estimate=dict(old_local_sizes=old_sizes, new_local_sizes=sizes, old_judge_inputs=old_in,
            old_judge_outputs=old_out, estimated_judge_inputs=inputs, estimated_judge_outputs=outputs,
            additional_usd=delta/W.DOLLAR, projected_total_usd=(index['usage']['cost']+delta)/W.DOLLAR))


def cases():
    authenticated = {i:authenticate(i) for i in CASES}
    return {i:simulate(*case, reject={'topic/social_services'} if i==1332 else set())
            for i,case in authenticated.items()}
