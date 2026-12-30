"""Run a pending original through its collection classifier with the selected reviewer."""
from contextlib import closing
import json
import os
import sqlite3

import ledger as L
import merge_queue
import scope
import office_pages
from batch_candidate import agent_codex, agent_ocr, agent_source, approval, collection_run, reader_flow, store, workflow


def eligible(data):
    field=data.get('field_review',{})
    return (not data['item']['doc']
            and field.get('resolution',{}).get('agent_policy') in agent_source.SUBJECT_CHECKS)


def prepare(db,control,job):
    item,row,data=merge_queue.load(db,job['item'])
    L.require(eligible(data) and item['step']=='merge' and item['revision']==job['revision']
              and row['signature']==job['comparison'],'Pending proposal changed')
    source=control.execute('SELECT spec FROM runs WHERE id=? AND city=?',(row['run'],item['city'])).fetchone()
    L.require(source,'Missing collection scope')
    spec=json.loads(source[0])
    with closing(approval.open_managed(item['id'])) as prior:
        p=store.packet(prior,item['id'])
        L.require(approval.C.digest(p)==data['field_review']['packet_sha256'],'Original review packet changed')
        _,bound=approval.E.origin(item['id'])
        selected=dict(job=job['id'],signature=row['signature'],model=job['model'].removeprefix('codex:'))
        if job['effort']=='low':
            L.require(selected['model']=='gpt-6.3-astra','Unexpected low reasoning model')
            selected['effort']='low'
            agent_source.seal_guidance(p)
        expected=dict(p,bound=bound,selected_review=selected)
        p=agent_source.rebuild(item,expected)
        # Require the same edition, publication, extraction, policy and source
        # material. The new queue binding, model and local guidance are sealed above.
        old=store.packet(prior,item['id'])
        L.require(store.delta(dict(old['bound'],revision=bound['revision'],step=bound['step']),bound)
                  in ('unchanged','additional URL') and
                  expected==p and store.current_contract(p),
                  'Source or classification policy changed')
        hints=prior.execute("SELECT name,value FROM config WHERE name LIKE 'scan/%'").fetchall()
    L.require(job['effort'] in ('low','high') and job['model'].startswith('codex:') and
              set(p.get('scope_years',[]))==set(scope.years(db,spec)),'Selected model or year scope changed')
    return item,row['run'],data['field_review']['index'],spec,p,hints


@reader_flow.session()
@office_pages.session()
def run(db,control,job):
    item,run_id,index,spec,p,hints=prepare(db,control,job)
    ident=item['id']
    path=approval.selected_path(ident,job['id'])
    # Exclusive creation also protects unconfirmed calls after a crash.
    L.require(path.resolve()==path,'Unsafe selected review location')
    os.close(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600))
    with closing(store.init(sqlite3.connect(path))) as worker, agent_ocr.session(
            dict(id=run_id,spec=dict(spec,paidOcr=False)),item,None):
        with worker:
            worker.execute("INSERT INTO docs(id,seal,packet,state) VALUES(?,?,?,'ready')",
                           (ident,approval.C.digest(p),L.encode(p)))
            worker.executemany('INSERT INTO config VALUES(?,?)',hints)
        workflow.plan(worker,workflow.review_models(p),'codex')
        while True:
            L.running()
            record=worker.execute('SELECT state,detail FROM docs WHERE id=?',(ident,)).fetchone()
            if record['state']!='waiting':
                break
            agent_codex.dispatch(worker,control,p,selected_job=job['id'])
            workflow.advance(worker)
        if record['state']!='pending_approval':
            return 'uncertain',record['detail'] or 'Full classification held for source evidence.'
    with closing(L.connect(path,'ro')) as worker:
        years=scope.years(db,spec)
        current=json.loads(control.execute('SELECT spec FROM runs WHERE id=?',(run_id,)).fetchone()[0])
        L.require(years==scope.years(db,current) and all(spec.get(k)==current.get(k) for k in
                  ('archiveMode','requireYear','undated')), 'Collection scope changed during review')
        policy='verified' if spec.get('archiveMode')=='verified' else 'eligible'
        consent=dict(at=job['authorized'],policy=policy) if job['archiveConfirmed'] else None
        result=approval.stage(db,ident,worker,index=index,run=run_id,years=years,
            undated=collection_run.allow_undated(spec),selected=p['selected_review'],consent=consent)
    if result.get('stored'):
        return 'agreement','Automatically archived'
    if result.get('awaitingStorage'):
        return 'agreement',result['detail']
    # The new signature belongs to the stronger proposal. Its worker and the
    # history table retain the exact predecessor selected by the operator.
    new,row,_=merge_queue.load(db,ident)
    with control:
        L.require(row['job']==job['id'] and control.execute(
            'UPDATE verification_jobs SET comparison=?,revision=? WHERE id=? AND comparison=?',
            (row['signature'],new['revision'],job['id'],job['comparison'])).rowcount==1,
            'Completed review was superseded')
    return ('agreement','Full classification saved for approval.') if result['detail']==merge_queue.WAIT else ('differences',result['detail'])
