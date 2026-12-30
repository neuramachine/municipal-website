"""Read-only compatibility check. Compare the next ordinary question before folding
each authenticated answer in memory. Never issue a new request or create a receipt.
"""
from contextlib import closing
import json
from unittest.mock import patch

import ledger as L
import process
from . import approval as A, contract as C, evidence as E, investigation as I
from . import passage_proof as P, store as S, worker_result as V, workflow as W


def next_question(p,seen):
    # Intercept at the queue boundary, before any storage, count or transport.
    with patch.object(W,'queue') as queue:
        W.advance_fields(None,p,seen,set(),[])
    queue.assert_called_once()
    _,_,sid,stage,inputs=queue.call_args.args
    if stage=='adjudicate':
        body=I.body(p,inputs,W.models())
    elif stage=='proof':
        scope=C.resolve(p,seen,preview=True)['required_parts']
        proofs={k:a['proof'] for k,a in seen.items() if 'proof' in a}
        body=C.body(P.scope(dict(p,proof_keys=scope),sid,proofs),stage,{},W.models())
    else:
        body=C.body(p,stage,{},W.models(),sid)
    return sid,stage,body


def replay(h,db):
    item,b=E.origin(832)
    process.candidate(item)
    assert L.digest(L.original(item))==b['sha']==L.digest(h/'832.pdf')
    old,groups,sources,saved=V.completed(db,832,verified_bound=b)
    assert b==dict(old['bound'],stage='held',step='review_failed',revision=old['bound']['revision']+1)
    assert old['investigation_policy']==C.X.DEPENDENCIES and saved==C.resolve(old,groups)
    index=L.read(h/'receipts.json')['documents']['832']
    assert index['classification']==saved and saved['state']=='held'
    assert index['doc']['packet']==C.digest(old) and index['doc']['sha256']==b['sha']
    assert not db.execute('select 1 from retries').fetchone()
    assert len(index['requests'])==len(sources)==len({v['response'] for v in sources.values()})==9
    assert index['usage']==dict(W.pricing.totals(db.execute('select * from requests'),'standard'))
    p=dict(old,investigation_policy=C.X.RANGES)
    assert S.current_contract(p) and C.digest(p)!=C.digest(old)
    reads={k:groups[k] for k in old['sections']}
    questions=C.resolve(p,reads,preview=True)['questions']
    assert questions==saved['questions']
    seen={}
    verified=[]
    for entry in index['requests']:
        sid,stage,body=next_question(old,seen)
        assert (sid,stage)==(entry['section'],entry['stage'])
        receipt=sources[sid+'/'+stage]
        assert (receipt['request'],receipt['response'])==(entry['request'],entry['response_id'])
        assert receipt['seal']==C.digest(old)
        assert body==W.message(db,832,stage,sid)
        if stage=='adjudicate':
            assert body==I.body(p,questions[sid],W.models())
        elif stage=='proof':
            scope=dict(p,proof_keys=saved['required_parts'])
            proofs={k:a['proof'] for k,a in seen.items() if 'proof' in a}
            assert body==C.body(P.scope(scope,sid,proofs),stage,{},W.models())
        else:
            assert body==C.body(p,stage,{},W.models(),sid)
        assert C.digest(V.rendered(dict(p,bound=b),body))==receipt['rendered_sha256']
        assert all(entry[k]==receipt[k] for k in ('rendered_sha256','response_sha256'))
        assert W.request_id(832,C.digest(p),sid,stage,body,'standard')!=receipt['request']
        verified.append(dict(section=sid,stage=stage,**receipt))
        seen.setdefault(sid,{})[stage]=groups[sid][stage]
    assert seen==groups
    # Keep the original question bindings. Only the proof policy is projected
    # onto the already authenticated judgments. No new worker result exists.
    review=I.Investigation(old,seen)
    review.investigate()
    assert not review.pending and not any(v['outcome']=='blocked' for v in review.issues)
    review.p=p
    proof,required,locations,waiting=review.verify([])
    assert required==saved['required_parts'] and waiting and not proof.get('skipped')
    fields={key:'requires_proof' if P.unverified(p,{key:c},proof) else 'verified'
            for key,c in review.claims.items()}
    try:
        A.eligible(old,saved)
    except ValueError as e:
        refusal=str(e)
    else:
        raise AssertionError('Incomplete investigation admitted')
    scoped=dict(p,proof_keys=required)
    answers={k:a['proof'] for k,a in seen.items() if 'proof' in a}
    pending={}
    for name in proof['pending']:
        phase,group=name.split('.')
        keys=P.targets(scoped,group,phase,answers)
        body=C.body(P.scope(scoped,name,answers),'proof',{},W.models())
        assert all(proof['history'][k]['status']=='pending' for k in keys)
        users=[key for key,c in review.claims.items() if any(set(keys).intersection(missing)
               for missing in P.missing_parts(p,{key:c},proof).values())]
        pending[name]=dict(parts=keys,fields=users,rendered_sha256=C.digest(V.rendered(dict(p,bound=b),body)),
                           essential=any(
            q['essential'] for key in users for _,q in review.candidates.get(key,[])))
    assert len(pending)==5 and sum(len(v['parts']) for v in pending.values())==7
    claim=review.claims['topic/planning.rights']
    hit,=locations[claim['source']]
    assert not P.unverified(p,{'topic/planning.rights':claim},proof)
    assert fields['date']==fields['topic/planning.rights']=='verified'
    context=p['excerpts'][hit['page']][hit['context_start']:hit['start']]
    entry=proof['history']['t123']
    assert entry['status']=='rejected' and entry['intact_ranges']==[[hit['context_start'],hit['start']]]
    passages=P.passages(p,proof)
    assert [row['part'] for row in passages]==['t3','t124'] and not proof['accept']
    assert all(row['text']==P.original(p,row['part']) for row in passages)

    # Evaluate against the previously completed visual review only after replay.
    earlier=L.read(S.ROOT/'approval-auto-1218/receipts.json')['documents']['832']
    assert earlier['doc']['sha256']==b['sha'] and earlier['doc']['packet']!=C.digest(p)
    for name,row in pending.items():
        previous,=[v for v in earlier['requests'] if v['section']==name and v['stage']=='proof']
        row['earlier_render_identical']=previous['rendered_sha256']==row['rendered_sha256']
    prior=L.read(h/'result.json')
    assert prior['verdict']=='HOLD' and prior['contract']==old['investigation_policy']
    assert prior['usage']['new']['usd']==index['usage']['cost']/W.DOLLAR
    assert hit==prior['trace']['source_range'] and context==prior['trace']['verbatim_context']
    assert prior['withheld_additional_site']['quote']==hit['literal']==claim['quote']
    assert prior['trace']['native_t123']==P.original(p,'t123')
    assert entry['withheld']==prior['trace']['accepted_t123']==saved['proof']['accepted']['t123']
    for key in ('C06','t123','t124'):
        assessment=prior['review'][key]
        assert assessment['final']==(key!='t123') and assessment['result']=='confirmed'
        for filename,role in [('initial','initial'),('blind','independent')]:
            assert L.read(h/f'source/{filename}.json')['entries'][key]==assessment[role]
    return dict(id=832,mode='Diagnostic replay only. No new answers or receipt migration.',
        sha256=b['sha'],original=str(L.original(item)),historical_policy=old['investigation_policy'],
        historical_result_sha256=C.digest(saved),historical_usage=index['usage'],authenticated=verified,
        compatible_question_bodies=len(verified),authorized_reuse=0,policy=C.X.RANGES,packet=C.digest(p),
        submissions=0,external_counts=0,spent_usd=0,fields=fields,historical_state=saved['state'],
        historical_approval_refusal=refusal,diagnostic_state='pending proof',
        date=review.claims['date'],historical_date_gate_passed=saved['date_gate_passed'],
        citation=claim,source_range=hit,
        preceding_context=context,original_t123=P.original(p,'t123'),t123=entry,
        pending=pending,unpublished_passages=passages,stored=False,assigned=False)


def run():
    h=S.ROOT/'approval-dependencies-832'
    files=['832.pdf','receipts.json','result.json','collection.sqlite3','corpus.sqlite3','runs.sqlite3',
           'field-reviews/832.sqlite3','source/initial.json','source/blind.json','source/crop-12.png']
    frozen={str(h/f):L.digest(h/f) for f in files}
    with (patch.object(L,'STATE',h),patch.object(L,'ARCHIVE',h/'corpus.sqlite3'),
          closing(L.connect(h/'field-reviews/832.sqlite3','ro')) as db):
        result=replay(h,db)
    assert all(L.digest(h/f)==frozen[str(h/f)] for f in files)
    return dict(result,unchanged=frozen)


if __name__=='__main__':
    print(json.dumps(run(),ensure_ascii=False,indent=2))
