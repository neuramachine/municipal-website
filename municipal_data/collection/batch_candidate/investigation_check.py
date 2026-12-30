"""Offline diagnostic. Read sealed historical work, queue once in RAM, never dispatch.

The retrospective mapping runs AFTER the worker constructs its requests. No
reference assessment or expected label enters a request or a source receipt.
"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

import ledger as L
from . import contract as C, evidence as E, investigation as I, store as S, worker_result as V, workflow as W

HISTORY=S.ROOT/'approval-final-1218'


def queue(p,g):
    i=p['bound']['id']
    with closing(S.init(sqlite3.connect(':memory:'))) as db:
        S.setting(db,'config',W.models())
        S.setting(db,'mode','standard')
        db.execute("insert into docs values(?,?,?,'ready',null,null)",(i,C.digest(p),L.encode(p)))
        W.advance_fields(db,p,g,set(),[])
        row,=db.execute('select * from requests')
        assert row['stage']=='adjudicate' and row['state']=='queued' and row['job'] is None
        assert not W.spent(db) and row['counted'] is None
        return dict(row)


def preview(i):
    """Read only the authenticated original, packet and receipts before planning."""
    worker=HISTORY/f'field-reviews/{i}.sqlite3'
    item,b=E.origin(i)
    with closing(L.connect(worker,'ro')) as db:
        old,g,sources,saved=V.completed(db,i,verified_bound=b)
        assert saved['state']=='held' and saved==C.resolve(old,g)
        assert b==dict(old['bound'],stage='held',step='review_failed',revision=old['bound']['revision']+1)
        assert W.mode(db)=='standard' and S.setting(db,'config')==W.models()
        assert not db.execute('select 1 from retries').fetchone()
        assert set(g)==set(old['sections']) and all(set(a)==set(C.READS) for a in g.values())
        p=dict(old,investigation_policy=I.PREVIOUS)
        assert S.current_contract(p) and C.digest(p)!=C.digest(old)
        for sid in old['sections']:
            for stage in C.READS:
                new=C.body(p,stage,{},W.models(),sid)
                assert new==W.message(db,i,stage,sid)
                # completed() also checks the actual render against the stored intent.
                receipt=sources[sid+'/'+stage]
                assert receipt['seal']==C.digest(old) and receipt['rendered_sha256']
                receipt['unchanged_request_sha256']=C.digest(new)
    first=queue(p,g)
    result=C.resolve(p,g,preview=True)
    assert first['section']==result['pending_resolution'][0]
    assert result['gates']['investigation']['state']=='required' and result['state']=='held'
    groups={}
    for name,batch in result['questions'].items():
        request=I.body(p,batch,W.models())
        actual=V.rendered(dict(p,bound=b),request)
        rid=W.request_id(i,C.digest(p),name,'adjudicate',request,'standard')
        if name==first['section']:
            assert first['id']==rid
        n=W.estimate(request)
        maximum=request['max_output_tokens']
        groups[name]=dict(request=rid,rendered_sha256=C.digest(actual),output_limit=maximum,
                          local_estimate=n,estimated_reservation_usd=W.reserve(
                              request['model'],n,maximum,'standard')/W.DOLLAR,
                          views=[v['text'] for v in request['input'][0]['content'][1:] if 'text' in v],
                          questions=[q['id'] for q in batch])
    assert len(set(v['request'] for v in groups.values()))==len(groups)
    return dict(worker=str(worker),original=str(L.original(item)),original_seal=C.digest(old),
                policy_seal=C.digest(p),receipts=sources,first_queued_in_memory=first['id'],
                planned_groups=groups,preview=result,old=saved)


def control():
    """Check the old negative against today's literal date binder. No new answers."""
    import process
    h=S.ROOT/'approval-qual-1218'
    i=1942
    with patch.object(L,'STATE',h),patch.object(L,'ARCHIVE',h/'corpus.sqlite3'):
        item,b=E.origin(i)
        path=L.original(item)
        assert L.digest(path)==L.digest(h/'1942.pdf')==L.read(HISTORY/'control.json')['sha256']
        with closing(L.connect(h/f'field-reviews/{i}.sqlite3','ro')) as db:
            p,g,s,v=V.completed(db,i,verified_bound=b)
        assert v==C.resolve(p,g) and not v['date_gate_passed']
        raw=E.build(path,b,process.extract(path,item['media'],[]),process.candidate(item),
                    selective=True,item=item)
        new=S.organize(raw,path,'verify',selective=True)
        sec=new['sections']['s0001']
        assert I.active(new)
        for t in C.READS:
            c,=[c for c in g['s0001'][t]['claims'] if c['field']=='date']
            assert C.bind(new,sec,c,set(C.refs(new,sec))) is None
        return dict(id=i,sha256=b['sha'],history=str(HISTORY/'control.json'),
                    result='Both short-year citations remain invalid. No new classification or date.',
                    submitted=0,external_counts=0)


def mapping(prior,result):
    """Crosswalk the old issue identifiers only, never route runtime cases here."""
    questions={q['id']:(name,q) for name,batch in result['questions'].items() for q in batch}
    issues={v['id']:v for v in result['resolution_issues']}
    old={v['id']:v for v in prior['all_issue_evidence']}
    causes={id_:v for v in prior['hard_stop_explanations'] for id_ in v['ids']}
    def row(id_):
        key=id_.replace('/field/topic/','/topic/').replace('/essential/topic/','/topic/').replace(
            '/uncovered/','/coverage/')
        if '/warning/signal_' in id_:
            index=id_.split('_')[-1]
            key,=[k for k in issues if '/signal/' in k and k.endswith('/'+index)]
        if id_=='document/invalid_auxiliary_date':
            ids=[k for k in issues if k.startswith(id_+'/')]
            assert ids and all(issues[k]['outcome']=='withheld' for k in ids)
            return dict(id=id_,original_cause=causes[id_]['explanation'],stage=causes[id_]['stage'],
                        dependency=['auxiliary notes only'],action='Check date literal and isolate both invalid notes',
                        evidence_required='A complete dated line and date function for any future use of the notes',
                        current='Both citations excluded. The independently dated heading remains separate.',
                        current_ids=ids,genuine_future_inference_required=False)
        issue=issues[key]
        name,q=questions.get(issue.get('answered_by',key),(None,{}))
        w=issue.get('warning',{})
        dependency=issue['fields']+w.get('subjects',[])
        if issue['outcome']=='resolved':
            action='Check every named physical page against both assigned readings'
            needed='Complete second-section coverage on '+', '.join(w['pages'])
            current='Resolved by coverage. No attachment inferred.'
        else:
            assert name and issue['outcome']=='requires_adjudication'
            if q['kind']=='unit':
                action='Reconstruct the printed block and seek a new intact locator'
                needed='Unique unambiguous text in the assigned block and correct visual reading order'
                dependency=[*q['units'],'structural coverage']
            elif q['kind']=='topic':
                action='Adjudicate category, printed context, quotation, ownership and material support'
                needed='Supported registry ID and a whole-word original anchor in the claimed matter'
                if q['registration']:
                    needed+=' with both independent subject readings at the site'
            elif q['kind']=='field':
                action='Compare field values and their physical source evidence'
                needed='Independently supported field meaning, role and exact citation'
                if q['field']=='date':
                    needed+=' with complete printed date and the governing function'
            elif w.get('scope')=='transcription':
                action='Inspect original reading order and isolate damaged extraction from search'
                needed='Legible printed sequence and support independent of damaged text'
                dependency+=['searchable passage '+w['source']]
            elif w.get('scope')=='missing_annex':
                action='Check the reference and whether the absent attachment limits classification'
                needed='Explicit local context sufficient without the attachment. No reconstruction.'
            elif w['field']=='date':
                action='Distinguish the governing heading from the signature or other date'
                needed='Original dated context, function and independent support for a separate governing date'
            else:
                action='Assess whether a discrepancy or later passage changes the document classification'
                needed='Cited original in context, limited scope and no unresolved material conflict or restriction'
            current='Planned for automatic investigation. No new judgment.'
        return dict(id=id_,original_cause=causes[id_]['explanation'] if id_ in causes else old[id_]['reason'],
                    stage=causes[id_]['stage'] if id_ in causes else 'Earlier adjudication queue',
                    dependency=dependency,action=action,evidence_required=needed,sources=issue['sources'],
                    current=current,current_id=key,question=q.get('id'),group=name,
                    genuine_future_inference_required=bool(name))
    return {k:[row(v) for v in prior['issue_ids'][k]] for k in ('blocked','requires_adjudication')}


def run():
    frozen=['result.json','receipts.json','freeze.json','control.json','12972-ruling.json',
            'collection.sqlite3','corpus.sqlite3','runs.sqlite3','field-reviews/12972.sqlite3','field-reviews/801.sqlite3']
    digests={str(HISTORY/f):L.digest(HISTORY/f) for f in frozen}
    with patch.object(L,'STATE',HISTORY),patch.object(L,'ARCHIVE',HISTORY/'corpus.sqlite3'):
        docs={str(i):preview(i) for i in (12972,801)}
    # Only now open scoring artifacts, for historical traceability.
    records=L.read(HISTORY/'receipts.json')['documents']
    prior=L.read(HISTORY/'result.json')['documents']
    for id_,doc in docs.items():
        d=prior[id_]
        source=doc['source']=d['source']
        assert L.digest(source['pdf'])==L.digest(doc['original'])==source['sha256']
        assert doc['original_seal']==source['packet']
        assert records[id_]['classification']==doc.pop('old')
        for r in records[id_]['requests']:
            a=doc['receipts'][r['section']+'/'+r['stage']]
            assert a['response']==r['response_id'] and a['request']==r['request']
            assert all(a[k]==r[k] for k in ('rendered_sha256','response_sha256'))
        result=doc.pop('preview')
        doc.update(mapping(d,result),investigation=result['gates']['investigation'],
                   excluded_originals=[v for v in result['resolution_issues'] if v['outcome']=='rejected'],
                   questions=result['questions'],verification_status='No new judgments or passage verification',
                   eligible=False)
    assert sum(len(d['receipts']) for d in docs.values())==6
    assert sum(len(d['blocked']) for d in docs.values())==25
    assert sum(len(d['requires_adjudication']) for d in docs.values())==14
    negative=control()
    assert all(L.digest(k)==v for k,v in digests.items())
    return dict(mode='Offline diagnostics. Saved AI readings only. No human ground truth or new provider judgments.',
                diagnostic_inputs=digests,policy=I.PREVIOUS,models=W.models(),transport='standard',
                paid_calls=0,external_counts=0,spent_usd=0,outstanding_usd=0,
                reuse='Historical seal and render authenticated. New planning in memory only. Held ledger revisions unchanged.',
                documents=docs,control=negative)


if __name__=='__main__':
    print(L.encode(run()))

