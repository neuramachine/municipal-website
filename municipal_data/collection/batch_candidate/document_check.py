"""Read-only diagnostic. Authenticate sealed work before projecting individual dependencies.

There is no simulated judgment here. A smaller plan is not a receipt. Keep every old
binding and run only complete original proof groups under the tighter release rules.
"""
from contextlib import closing
import json
from unittest.mock import patch

import ledger as L
import process
from . import approval as A, contract as C, evidence as E, investigation as I, investigation_check as old
from . import passage_proof as P, store as S, worker_result as V, workflow as W


def plan(p,reads):
    result=C.resolve(p,reads,preview=True)
    jobs=[I.body(p,group,W.models()) for group in result['questions'].values()]
    return result,dict(groups=len(jobs),questions=sum(map(len,result['questions'].values())),
        views=sum(part['type']=='input_image' for job in jobs for part in job['input'][0]['content']),
        local_input_estimate=sum(map(W.estimate,jobs)))


def preserved(p,reads,groups,saved,db,preview):
    """Reassess the original passage questions and any identical individual questions.

    Never inject old replies into a new group, create a receipt or stage a result.
    """
    proofs={}
    changed=[]
    scope=set(saved['required_parts'])
    scoped=dict(p,proof_keys=scope)
    for name,a in groups.items():
        if 'proof' not in a:
            continue
        phase,group=name.split('.')
        if not P.targets(scoped,group,phase,proofs):
            changed.append(name)
            continue
        body=C.body(P.scope(scoped,name,proofs),'proof',{},W.models())
        assert body==W.message(db,p['bound']['id'],'proof',name)
        proofs[name]=a['proof']
    proof=P.assess(p,proofs,set(),required=scope)
    assert proof and not proof.get('pending')
    original=saved['proof']
    withdrawn=sorted(set(original['accepted'])-proof['accepted'].keys())
    formatting=[k for k in withdrawn if any(a['finding']=='format_only'
                for a in proof['history'][k]['readings'].values())]
    unsupported=[k for k in withdrawn if k not in formatting]
    assert all(proof['history'][k]['status']=='rejected' and
               not P.corroborated(p,k,original['accepted'][k]) for k in unsupported)
    assert all(original['accepted'][k]==v for k,v in proof['accepted'].items())
    date=preview['claims']['date']
    locations={}
    targets=P.citation_parts(p,{'date':date},locations=locations)
    hit,=locations[date['source']]
    assert not P.unverified(p,{'date':date},proof)
    assert p['excerpts'][hit['page']][hit['start']:hit['end']]==date['quote']
    # Check only question-local outcomes against the same original and exact
    # submitted question. Other questions in the batch changed, so these are
    # diagnostics under the historical bindings, never reusable authorizations.
    prior={q['id']:(name,q) for name,batch in saved['questions'].items() for q in batch}
    local=I.Investigation(p,reads)
    local.inventory()
    previous=I.Investigation(dict(p,investigation_policy=C.X.DOCUMENT),reads)
    previous.inventory()
    checked={}
    for batch in preview['questions'].values():
        for q in batch:
            key=q['id']
            name,original_q=prior.get(key,(None,None))
            if original_q!=q:
                continue
            history=saved['investigation']['history'][key]
            if len(history)!=1:
                continue
            row,=history
            answer=groups[name]['adjudicate'][row['key']]
            assert row['request']==name and row['answer']==answer
            original_body=W.message(db,p['bound']['id'],'adjudicate',name)
            single=I.body(p,[q],W.models())
            def spec(body,k):
                return body['text']['format']['schema']['properties'][k]
            if (spec(single,'q0')!=spec(original_body,row['key']) or
                    single['instructions']!=original_body['instructions']):
                continue
            local.judgments[key]=(q,answer)
            local.conclude(q)
            issue=local.issues[-1]
            checked[key]=dict(request=name,key=row['key'],outcome=issue['outcome'])
            if 'secondary' in issue:
                previous.judgments[key]=(q,answer)
                previous.conclude(q)
                checked[key].update(previous_outcome=previous.issues[-1]['outcome'],
                    secondary=issue['secondary'],warning=issue['warning'],rejected_judgment=answer,
                    reason=issue['reason'],primary=local.claims[q['field']]['value'])
            if q['kind']=='field' and issue['outcome']=='adjudicated':
                c=local.claims[q['field']]
                checked[key].update(value=c['value'],literal=c['quote'],source=c['source'],
                                    missing_proof=P.unverified(p,{q['field']:c},proof))
    for pairs in local.candidates.values():
        for b,q in pairs:
            checked[q['id']].update(literal=b['quote'],source=b['source'],
                missing_proof=P.unverified(p,{'subject':b},proof))
    return dict(unchanged_proof_questions=len(proofs),unneeded_proof_questions=changed,
        previously_accepted=len(original['accepted']),
        single_read_format_only=sorted(k for k in formatting if len(original['history'][k]['readings'])==1),
        surviving_parts=sorted(proof['accepted']),withheld_format_only=formatting,
        withheld_uncorroborated=unsupported,
        corrected_parts=[v['part'] for v in P.passages(p,proof) if v['transcription']=='corrected'],
        date=dict(value=date['value'],citation=hit,required_parts=targets,
                  old_parts=P.citation_parts(S.packet(db,p['bound']['id']),{'date':date})),
        unchanged_native_or_visual_support=[k for k,c in preview['claims'].items()
                                            if not P.unverified(p,{k:c},proof)],
        missing_native_proof={k:missing for k,c in preview['claims'].items()
                              if (missing:=P.unverified(p,{k:c},proof))},
        historical_questions_only=checked)


def document(i,h):
    path=h/f'field-reviews/{i}.sqlite3'
    with (patch.object(L,'STATE',h),patch.object(L,'ARCHIVE',h/'corpus.sqlite3'),
          closing(L.connect(path,'ro')) as db):
        item,b=E.origin(i)
        process.candidate(item)
        p,g,receipts,saved=V.completed(db,i,verified_bound=b)
        assert b==dict(p['bound'],stage='held',step='review_failed',revision=p['bound']['revision']+1)
        assert saved==C.resolve(p,g) and saved['state']=='held' and not saved['date_gate_passed']
        assert not db.execute('select 1 from retries').fetchone()
        assert len({v['response'] for v in receipts.values()})==len(receipts)
        usage=dict(W.pricing.totals(db.execute('select * from requests'),'standard'))
        assert usage['done_requests']==len(receipts)
        doc=dict(original=str(L.original(item)),sha256=b['sha'],city=b['city'],worker=str(path),
                 receipt_index=str(h/'receipts.json'),historical_state=saved['state'],usage=usage,
                 original_packet=C.digest(p),original_result=C.digest(saved),state='held',
                 approved=False,requests_sent=0)
        if i==1942:
            doc.update(control=old.control(),compatible_reads=0,
                       reason='Earlier reader contract. Both submitted dates fail current literal binding.')
            try:
                A.eligible(p,saved)
            except ValueError as exc:
                doc['approval_refusal']=str(exc)
            else:
                raise AssertionError('Short year admitted')
        else:
            new=dict(p,investigation_policy=I.POLICY)
            assert S.current_contract(new)
            reads={s:g[s] for s in p['sections']}
            for sid,answers in reads.items():
                assert set(answers)==set(C.READS)
                for stage in answers:
                    assert C.body(new,stage,{},W.models(),sid)==W.message(db,i,stage,sid)
                    assert W.request_id(i,C.digest(new),sid,stage,W.message(db,i,stage,sid),'standard')!=receipts[sid+'/'+stage]['request']
            base,previous=plan(dict(p,investigation_policy=I.PREVIOUS),reads)
            preview,current=plan(new,reads)
            assert preview['state']=='held' and preview['pending_resolution']
            assert old.queue(new,reads)['section']==preview['pending_resolution'][0]
            doc.update(compatible_reads=len(reads)*2,authorized_reuse=0,planned_packet=C.digest(new),
                previous_investigation_plan=previous,document_investigation_plan=current,
                previous_plan_was_executed=I.active(p),
                fields=preview['gates']['investigation']['fields'],
                values={k:c['value'] for k,c in preview['claims'].items()},
                observations=[v['id'] for v in preview['observations']],
                proposals=preview['excluded_proposals'],
                withheld=[v['id'] for v in preview['resolution_issues'] if v['outcome']=='withheld'],
                open_fields={q['id']:[{k:c[k] for k in ('stage','value','source','quote','admissible')}
                                      for c in q['readings']]
                             for batch in preview['questions'].values() for q in batch if q['kind']=='field'},
                open_warnings={q['id']:q['warning'] for batch in preview['questions'].values()
                               for q in batch if q['kind']=='scope'},
                pending={n:[q['id'] for q in batch] for n,batch in preview['questions'].items()})
            if I.active(p):
                assert base['questions']==saved['questions']
                # Evaluate old proof questions only under their unchanged wire contract.
                # The new context and substance judgments remain completely unanswered.
                historical=dict(new,investigation_policy=C.X.FEEDBACK)
                doc['evidence_only']=dict(policy=C.X.FEEDBACK,
                    **preserved(historical,reads,g,saved,db,plan(historical,reads)[0]))
                doc['new_proof_answers']=0
                inputs=sum(W.pricing.from_line(row,'standard')['input'] for row in
                           db.execute("select * from requests where stage='adjudicate'"))
                doc['investigation_only_projection']=dict(recorded_inputs=inputs,
                    fewer_initial_groups=previous['groups']-current['groups'],
                    estimated_fewer_inputs=round(inputs*(1-current['local_input_estimate']/
                                                          previous['local_input_estimate'])))
        # Cross-check the external receipt index after runtime reconstruction.
        original=L.read(h/'receipts.json')['documents'][str(i)]
        assert original['classification']==saved and original['doc']['packet']==C.digest(p)
        assert original['doc']['sha256']==b['sha'] and original['usage']==usage
        for row in original['requests']:
            v=receipts[row['section']+'/'+row['stage']]
            assert (v['request'],v['response'])==(row['request'],row['response_id'])
            assert all(v[k]==row[k] for k in ('response_sha256','rendered_sha256'))
        return doc


def run():
    cases={832:'auto',12972:'final',801:'final',1942:'qual'}
    roots={i:S.ROOT/f'approval-{name}-1218' for i,name in cases.items()}
    frozen={h/f:L.digest(h/f) for i,h in roots.items() for f in ('collection.sqlite3','corpus.sqlite3',
           'runs.sqlite3','receipts.json','freeze.json',f'field-reviews/{i}.sqlite3','result.json') if (h/f).is_file()}
    documents={str(i):document(i,h) for i,h in roots.items()}
    assert all(L.digest(f)==digest for f,digest in frozen.items())
    return dict(mode='Authenticated historical AI evidence. No new judgments, human labels, scores or approvals.',
        reuse='Question and body comparisons are diagnostic only. Different packet seals prohibit receipt reuse.',
        policy=I.POLICY,paid_requests=0,external_counts=0,spent_usd=0,actual_savings='Not measured',
        estimate='Initial investigation groups only. Scale recorded inputs by the ratio of local request-size estimates. Excludes follow-ups and passage checks.',
        documents=documents,unchanged={str(k):v for k,v in frozen.items()})


if __name__=='__main__':
    print(json.dumps(run(),ensure_ascii=False,indent=2))
