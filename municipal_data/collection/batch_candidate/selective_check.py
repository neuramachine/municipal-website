"""Offline source sizing and strict, receipt-matched replay. No provider or live writes."""
from contextlib import closing, ExitStack
import json
import sqlite3

import ledger as L
import process
from . import approval as A, contract as C, evidence as E, passage_proof as P
from . import recovery_check as T, simplified_review as X, store as S, workflow as W

OUTPUT=S.ROOT/'verified-fields-cost.json'
MODEL=W.models()['initial'][0]


def sizing(p):
    sections=p['sections']
    groups=p['passage_plan']['groups']
    reads=[]
    for sid,section in sections.items():
        for stage in C.READS:
            body=C.body(p,stage,{},W.models(),sid)
            n=W.estimate(body)
            out=body['max_output_tokens']
            reads.append(dict(section=sid,stage=stage,estimated_input=n,output_cap=out,
                              reservation=W.reserve(MODEL,n,out,'standard')))
    assigned=[p['atoms'][k]['unit'] for s in sections.values() for k in s['keys']]
    assert set(assigned)==set(range(1,p['coverage']['units']+1))
    assert sorted(k for s in sections.values() for k in s['keys'])==sorted(p['atoms'])
    before=not p.get('selective')
    planned=W.preflight(p,W.models(),transport='standard') if before else None
    potential=set(groups)
    if not before:
        # Image-only evidence is already read independently. Only groups
        # containing an anchorable native citation can be scheduled.
        refs=P.citation_parts(p,{r:dict(source=r) for r in p['spans']})
        keys={k for values in refs.values() for k in values}
        potential={g for g,v in groups.items() if not keys.isdisjoint(v)}
    proof_output=sum(P.limit(P.scope(p,'proof.'+g,{}))*len(P.ROUNDS) for g in potential)
    possible_output=sum(x['output_cap'] for x in reads)+C.output_limit(p,'adjudicate')*len(sections)+proof_output
    return dict(classification_pages=sorted(v['page'] for v in p['images'].values()),
                assigned_pages=sorted(set(assigned)),sections=len(sections),reads=reads,
                mandatory_reads=len(reads),initial_proof_groups=len(groups) if before else 0,
                mandatory_requests=len(reads)+(len(groups) if before else 0),
                max_requests_without_retries=len(reads)+len(sections)+len(potential)*len(P.ROUNDS),
                max_targeted_groups=len(potential),
                read_input_cost_no_cache=sum(W.cost(MODEL,r['estimated_input'],0,mode='standard') for r in reads),
                possible_output_only=W.cost(MODEL,0,possible_output,mode='standard'),
                estimated_read_inputs=sum(r['estimated_input'] for r in reads),
                estimated_first_reservation=planned['ceiling'] if before else reads[0]['reservation'],
                max_under_validation_cap=W.DOLLAR,
                first_request_input_ceiling_at_one_dollar=(W.DOLLAR-reads[0]['output_cap']*10000)//5000,
                proof_pages=sorted(map(int,p['excerpts'])) if before else None)


def replay(p,ledgers):
    i=p['bound']['id']
    old={}
    for db in ledgers:
        prior=db.execute("select packet from docs where id=?",(i,)).fetchone()
        if not prior:
            continue
        packet=S.packet(db,i)
        assert packet['bound']['sha']==p['bound']['sha']
        W.recheck(packet)
        for row in db.execute("""select r.*,j.remote,j.state job_state from requests r join jobs j on j.id=r.job
                                 where r.doc=? order by r.rowid""",(i,)):
            key=(row['section'],row['stage'])
            assert key not in old
            body,answer=X.read_receipt(db,packet,row)
            old[key]=(db,body,answer,row)
    history=[dict(section=k[0],stage=k[1],request=v[3]['id'],cost=v[3]['cost']) for k,v in old.items()]
    data=dict(historical_cost=sum(x['cost'] for x in history),historical_requests=history,
              matched=[],replay_cost=None,estimated_expected_cost=None)
    with closing(S.init(sqlite3.connect(':memory:'))) as worker:
        worker.execute("insert into docs values(?,?,?,'ready',null,null)",(i,C.digest(p),L.encode(p)))
        W.plan(worker,W.models(),'standard')
        while row:=worker.execute("select * from requests where state='queued' order by section limit 1").fetchone():
            sid,stage=row['section'],row['stage']
            name=sid+'/'+stage
            if (sid,stage) not in old:
                data['incomplete']='No saved reply for '+name
                return data
            source,body,answer,r=old[sid,stage]
            if (body!=W.message(worker,i,stage,sid) or
                W.message(worker,i,stage,sid,render=True)!=W.message(source,i,stage,sid,render=True)):
                data['incomplete']='Changed input for '+name
                return data
            data['matched'].append(name)
            if stage=='adjudicate':
                answer=C.bind_judge(p,sid,body,answer)
            with worker:
                worker.execute("UPDATE requests SET answer=?,state='done' WHERE id=? AND job IS NULL",
                               (L.encode(answer),row['id']))
            W.advance(worker)
        saved=worker.execute('select result,detail from docs').fetchone()
        assert saved['result'],saved['detail']
        r=json.loads(saved['result'])
    truth=L.read(X.BASELINE)['documents'][str(i)]['reference']
    assert all(truth[k]['result'] in ('confirmed','corrected') for k in X.FIELDS)
    cost=sum(old[tuple(k.split('/'))][3]['cost'] for k in data['matched'])
    try:
        searchable=len(A.eligible(p,r))
        eligible=True
    except ValueError:
        searchable=0
        eligible=False
    data.update(replay_cost=cost,estimated_expected_cost=cost,eligible=eligible,searchable=searchable,
                classification=r['classification'],issues=r['issues'],gates=r['gates'],
                date_passed=r['date_gate_passed'],governing_date=r['date_context'],topics=r['label']['topics'],
                proposed=r['proposals'],reference_comparison={k:dict(
                    observed=r['claims'].get(k,{}).get('value'),reference=truth[k]['value'],
                    result=truth[k]['result']) for k in X.FIELDS})
    if eligible:
        assert all(x['observed']==x['reference'] for x in data['reference_comparison'].values())
    return data


def check():
    result=dict(units='USD billionths. Estimates use the offline size heuristic and local Standard tariff.',
                model=W.models(),cap=W.DOLLAR,external_calls=0,spent=0,
                scope='One local sizing pass. Actual receipts include both historical ledgers. Replay costs are conditional on identical answers, not a live forecast. Counts exclude token counting. Maximum calls assume all disputes and every possible proof group. The old starting estimate uses its original preflight formula. Output scenarios use actual schema caps including per-unit allowances.',
                deferred='Uncited passages remain private. Decision Desk already requires its own full original and translation review. No downstream or future transcription costs included.',
                earlier_check=str(S.ROOT/'selective-cost.json'),
                correction='Archive readiness reflects optional observations separately. Maximum proof groups now exclude pages with no anchorable native claims.',
                sources={str(f):h for f,h in T.INPUTS.items()},ai_reference=str(X.BASELINE),documents={})
    with ExitStack() as stack:
        assert L.digest(X.BASELINE)==X.BASELINE_HASH
        ledgers=[]
        for f,sha in T.INPUTS.items():
            assert L.digest(f)==sha
            ledgers.append(stack.enter_context(closing(L.connect(f,'ro'))))
        for i in [None,2312,32510,85,32481]:
            if i:
                item,bound=E.origin(i)
                path=L.original(item)
                saved=process.candidate(item)
            else:
                path=S.ROOT/'approval-live-69-15/original.pdf'
                m=L.read(path.parent/'preflight.json')
                # Sizing-only publisher context from the saved register. Never a capture receipt.
                bound=dict(id=0,sha=m['sha256'],city=m['city'],archive=None,
                           published=dict(municipality=m['city'],file=m['source'],listing=m['register']))
            doc=process.extract(path,'application/pdf',[])
            if not i:
                saved=doc
            row=dict(id=i,path=str(path),sha=L.digest(path),pages=len(doc['sections']),
                     native_pages=sum(bool(v.strip()) for v in doc['sections'].values()),
                     initial_flags=E.inspect_pdf(path,doc['sections']))
            for name in ['before','after']:
                selective=name=='after'
                base=E.build(path,bound,doc,saved,selective=selective)
                p=S.organize(base,path,'verify',selective=selective)
                assert S.current_contract(p)
                row[name]=sizing(p)
            assert all(v.strip() or 'p'+k+'.image' in p['images'] for k,v in doc['sections'].items())
            if i:
                row.update(replay(p,ledgers))
                if row['replay_cost'] is not None:
                    row['after']['proof_pages']=sorted({int(p['passage_plan']['parts'][k]['unit'])
                        for key in row['matched'] if key.startswith('proof.')
                        for k in p['passage_plan']['groups'][key.split('/')[0].split('.')[1]]})
            else:
                assert row['pages']==row['native_pages']==104 and not row['initial_flags']
                assert len(row['before']['classification_pages'])==104
                assert len(row['after']['classification_pages'])<52
                assert row['after']['estimated_first_reservation']<W.DOLLAR
                row['repeated_margin_occurrences']=len(p['coverage']['repeated_margins'])
                for k,text in doc['sections'].items():
                    if 'p'+k+'.image' in p['images']:
                        continue
                    full=''.join(p['spans'][ref] for a in p['atoms'].values() if a['unit']==int(k)
                                 for ref in a['refs'])
                    assert ''.join(text.split())==''.join(full.split()),k
            result['documents'][bound['city']]=row
    return result


if __name__=='__main__':
    if not __debug__ or OUTPUT.exists():
        raise RuntimeError('Use a fresh evidence path with checks enabled')
    data=check()
    with OUTPUT.open('x') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
    print(OUTPUT)

