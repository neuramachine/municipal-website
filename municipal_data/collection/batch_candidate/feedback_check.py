"""Offline historical diagnostics. Never create a worker, an answer or an approval."""
from contextlib import closing
import json
from unittest.mock import patch

import ledger as L
import process
from . import approval as A, contract as C, evidence as E, investigation as I
from . import passage_proof as P, store as S, worker_result as V, workflow as W


def authenticate(root,count):
    with (patch.object(L,'STATE',root),patch.object(L,'ARCHIVE',root/'corpus.sqlite3'),
          closing(L.connect(root/'field-reviews/832.sqlite3','ro')) as db):
        item,b=E.origin(832)
        process.candidate(item)
        assert L.digest(L.original(item))==L.digest(root/'832.pdf')==b['sha']
        p,groups,receipts,saved=V.completed(db,832,verified_bound=b)
        index=L.read(root/'receipts.json')['documents']['832']
        assert b==dict(p['bound'],stage='held',step='review_failed',revision=p['bound']['revision']+1)
        assert saved==index['classification']==C.resolve(p,groups) and saved['state']=='held'
        assert index['doc']['packet']==C.digest(p) and index['doc']['sha256']==b['sha']
        assert index['usage']==dict(W.pricing.totals(db.execute('select * from requests'),'standard'))
        assert not db.execute('select 1 from retries').fetchone()
        assert len(index['requests'])==len(receipts)==len({v['response'] for v in receipts.values()})==count
        for row in index['requests']:
            k=row['section']+'/'+row['stage']
            rec=receipts[k]
            assert (rec['seal'],rec['response'],rec['request'])==(C.digest(p),row['response_id'],row['request'])
            assert all(rec[f]==row[f] for f in ('rendered_sha256','response_sha256'))
        try:
            A.eligible(p,saved)
        except ValueError as exc:
            refusal=str(exc)
        else:
            raise AssertionError('Historical hold authorized')
        return p,groups,saved,dict(policy=p['investigation_policy'],original=str(root/'832.pdf'),
            seal=C.digest(p),result_sha256=C.digest(saved),state=saved['state'],refusal=refusal,
            usage=index['usage'],receipt_index=str(root/'receipts.json'),authenticated=receipts)


def diagnose(old,groups,saved,root):
    # No old response is bound to a changed request. Evaluate only the local
    # validation function against the previously submitted individual citations.
    p=dict(old,investigation_policy=I.X.FEEDBACK)
    assert S.current_contract(p) and C.digest(old)!=C.digest(p)
    review=I.Investigation(p,{s:groups[s] for s in old['sections']})
    review.inventory()
    tasks={q['id']:q for q in review.tasks}
    checked={}
    repairs=[]
    for j,q in enumerate(saved['questions']['investigate.1']):
        key=q['id']
        assert tasks[key]==q
        entry,=saved['investigation']['history'][key]
        assert entry['answer']==groups[entry['request']]['adjudicate'][entry['key']]
        review.history[key].append(dict(entry))
        d=entry['answer']
        child=review.validate(q,d)
        row=review.history[key][-1]
        if child:
            assert child[0]=='repair' and child[1]['feedback']==row['failure']
            repairs.append(child[1])
            checked[key]=dict(status='new evidence required',feedback=row['failure'])
        elif 'local_binding' in row:
            claim=review.claim(q,d)
            assert claim['quote']==d['quote'] and claim['source']==d['source']
            checked[key]=dict(status='local range established, unverified passage',site=row['local_binding'],
                              proof=P.citation_parts(p,{key:claim}))
        else:
            assert 'failure' not in row
    plan=[]
    for batch in I.batches(p,repairs):
        body=I.body(p,batch,W.models())
        plan.append(dict(questions=[q['id'] for q in batch],body_sha256=C.digest(body),submitted=False))
    # Only now compare against the saved independent source assessment.
    assessment=L.read(root/'assessment.json')
    assert assessment['result_sha256']==C.digest(saved) and assessment['sha256']==p['bound']['sha']
    original=L.read(root/'result.json')
    assert {v['id'] for v in original['blocked']}==set(checked)
    for j in (2,3,5,7):
        key=saved['questions']['investigate.1'][j]['id']
        ref=assessment['review'][f'Q{j}']
        assert ref['result']=='confirmed' and ref['final'] is True
        checked[key]['prior_assessment']={k:ref[k] for k in ('source','reason','uncertainty')}
    a,b,c,e=[checked[saved['questions']['investigate.1'][j]['id']] for j in (2,3,5,7)]
    assert a['feedback']['reader_index'] and a['feedback']['code']=='ambiguous_ownership'
    assert b['feedback']['code']=='ambiguous_ownership'
    assert [v['source'] for v in b['feedback']['candidates'][0]['pieces']]==['u12.1.1.7']
    assert c['proof']=={'u13.2.1.1':['t129']}
    assert e['feedback']['code']=='missing_context'
    assert [v['source'] for v in e['feedback']['candidates'][0]['pieces']]==['u13.1.1.2','u13.1.1.3']
    assert len(repairs)==3 and len(plan)==1
    for case in (b,e):
        site,=case['feedback']['candidates']
        ranges={}
        case['prospective_parts']=P.citation_parts(p,dict(enumerate(site['pieces'])),locations=ranges)
        case['prospective_ranges']=ranges
        assert all(case['prospective_parts'].values())
    earlier=L.read(S.ROOT/'range-evidence/replay.json')
    site,=b['feedback']['candidates']
    assert earlier['sha256']==p['bound']['sha'] and earlier['original_t123']==P.original(p,'t123')
    assert earlier['preceding_context']==site['preceding']
    assert earlier['t123']['intact_ranges']==[[site['context_start'],site['pieces'][0]['start']]]
    intact,=[v for v in earlier['unpublished_passages'] if v['part']=='t124']
    assert intact['text']==P.original(p,'t124') and site['pieces'][0]['quote'] in intact['text']
    assert b['prospective_parts']=={'u12.1.1.7':['t123','t124']}
    assert e['prospective_parts']=={'u13.1.1.2':['t127','t128'],'u13.1.1.3':['t128']}
    b['prior_context_comparison']='Inside earlier intact ranges. No passage or judgment transferred.'
    return dict(policy=p['investigation_policy'],mode='Local diagnostics on authenticated citations only',
                assessment=str(root/'assessment.json'),cases=checked,prospective=plan,
                skipped_historically=assessment['remaining'],eligible=False,stored=False,assigned=False)


def run():
    roots=[S.ROOT/f'approval-{key}' for key in ('auto-1218','dependencies-832','ranges-832')]
    files=[h/f for h in roots for f in ('832.pdf','result.json','receipts.json','field-reviews/832.sqlite3',
           'collection.sqlite3','corpus.sqlite3','runs.sqlite3','assessment.json') if (h/f).exists()]
    frozen={str(path):L.digest(path) for path in [*files,S.ROOT/'range-evidence/replay.json']}
    runs=[]
    for root,count in zip(roots,(28,9,5)):
        p,g,r,record=authenticate(root,count)
        runs.append(record)
    assert len({v['seal'] for v in runs})==3 and len({L.digest(v['original']) for v in runs})==1
    projection=diagnose(p,g,r,roots[-1])
    earlier=L.read(S.ROOT/'range-evidence/replay.json')
    assert earlier['historical_result_sha256']==runs[1]['result_sha256']
    assert earlier['t123']['status']=='rejected' and earlier['fields']['date']=='verified'
    assert all(L.digest(k)==v for k,v in frozen.items())
    return dict(document=832,sha256=p['bound']['sha'],historical=runs,projection=projection,
                prior_range_check=str(S.ROOT/'range-evidence/replay.json'),unchanged=frozen,
                authorized_reuse=0,new_answers=0,external_counts=0,spent_usd=0)


if __name__=='__main__':
    print(json.dumps(run(),ensure_ascii=False,indent=2))
