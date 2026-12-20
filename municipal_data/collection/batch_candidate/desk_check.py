"""Offline end-to-end check. Only disposable copies can be served or changed."""
from contextlib import closing,contextmanager
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading
from unittest.mock import patch

import dashboard
import ledger as L
import runs
from . import recovery_check as T

OUTPUT=T.S.ROOT/'desk-verified.json'


@contextmanager
def serve(db,worker,*,field_runs=False,supervised_agent=False):
    T.A.isolated(db)
    with ThreadingHTTPServer(('127.0.0.1',0),dashboard.Handler) as http:
        with patch.dict(dashboard.os.environ,COLLECTION_VERIFIED_FIELDS=str(int(field_runs)),
                        COLLECTION_SUPERVISED_AGENT=str(int(supervised_agent))):
            http.manager=dashboard.configured_manager(worker)
        thread=threading.Thread(target=http.serve_forever)
        http.manager.start()
        thread.start()
        try:
            assert not http.manager.worker_errors,http.manager.worker_errors
            yield http.manager,'http://127.0.0.1:'+str(http.server_port)
        finally:
            http.shutdown()
            thread.join(5)
            http.manager.shutdown()
            assert not any(t.is_alive() for t in [thread,*http.manager.threads])


def browser(url,width,phase,sha,*,selective=False):
    result=subprocess.run(['node',Path(__file__).with_suffix('.cjs'),url,str(width),phase,sha,'selective' if selective else 'full'],
                         check=True,text=True,stdout=subprocess.PIPE,timeout=75)
    data=json.loads(result.stdout)
    assert data['version']==L.digest(L.HERE/'verification.js')
    return data


def totals(db):
    city=L.get(db,'items',T.NEW)['city']
    spec=dict(city=city,lanes=['process','store'],start=2020,end=2026,gap='',undated=False,
              families=[],topics=['culture'],exclude=[])
    job={'id':101,'city':city,'pass':1,'spec':spec,'status':'finished','failures':0,'plan':{}}
    with closing(runs.database()) as control:
        runs.log(control,job,'process',T.NEW,'Fixture extraction','ok',dict(candidate=True))
        runs.completion(control,job)
        result={k:job[k] for k in ('waitingMerge','awaitingStorage','fieldImports','incomplete','completion')}
        result['successful']=runs.successful_work(control,job,db)
        control.rollback()
    result['classified']=[r['id'] for r in dashboard.listing(db,dict(view='documents',filter='classified'))['items']]
    return result


def run(width):
    with T.H.private([T.NEW]) as (db,arc,root),patch.object(L,'STOPS',()):
        assert db.execute('pragma journal_mode').fetchone()[0]=='delete'
        assert arc.execute('pragma journal_mode=wal').fetchone()[0]=='wal'
        with closing(L.connect(T.A.LIVE_STATE/'collection.sqlite3','ro')) as source_db,db:
            db.executemany('insert into meta values(?,?)',source_db.execute(
                "select key,value from meta where key in ('checkpoint','matrix')"))
        path=root/'worker.sqlite3'
        with closing(L.connect(path,'rwc')) as worker:
            T.S.init(worker)
            if width>=500:
                source=T.feed(worker,T.NEW)
        sha=L.get(db,'items',T.NEW)['sha']
        with serve(db,path) as (manager,url):
            if width<500:
                assert L.get(db,'items',T.NEW)['step']=='initial'
                with closing(L.connect(path)) as worker:
                    source=T.feed(worker,T.NEW)
                    with worker:
                        worker.execute("insert into docs values(-1,'invalid','{','held',null,'{')")
                manager.check_worker()
                assert manager.worker_errors=={-1:'Unreadable worker evidence'}
            before=totals(db)
            assert before['waitingMerge']==1 and not before['classified'] and not before['successful'],before
            original=T.H.selection(db,T.NEW)
            T.must_block(lambda:T.Q.decide(db,original),'Reconnect')
            assert not T.count(db,T.NEW,'operator_merge')
            T.must_block(lambda:manager.command(db,dict(original,action='mergeDecision',allowStore=False)),'Confirm')
            with patch.object(T.collect_2020,'task_lock',side_effect=ValueError('Temporary archive lock')):
                first=browser(url,width,'approve',sha)
            waiting=totals(db)
            assert waiting['awaitingStorage']==1 and not waiting['waitingMerge'] and not waiting['classified'],waiting
            assert T.observe(db,arc,T.NEW)['documents']==0
            assert T.count(db,T.NEW,'storage_approved')==1 and not T.count(db,T.NEW,'operator_merge')
            T.must_block(lambda:manager.command(db,dict(original,action='retryStorage')),'Stale')
            if width<500:
                second=browser(url,width,'retry',sha)
        if width>=500:
            with serve(db,path) as (manager,url):
                assert manager.storage_outcomes[T.NEW]['ok']
                assert L.get(db,'items',T.UPDATE)['step']=='merge'
                second=browser(url,width,'restart',sha)
        final=totals(db)
        assert final['fieldImports']==1 and final['successful'] and T.NEW in final['classified'],final
        assert final['completion']=='Fully classified' and not final['awaitingStorage'],final
        for i in [T.NEW,T.UPDATE]:
            assert T.count(db,i,'operator_merge')==T.count(db,i,'storage_approved')==1
        with closing(L.connect(path,'ro')) as worker:
            for i in (T.NEW,T.UPDATE):
                approval=T.A._operation(db,i)[3]
                snap=T.verified(db,arc,worker,dict(approval,item=i,decision='merge',allowStore=True))
                if i==T.NEW:
                    stored=snap
        did=L.get(db,'items',T.NEW)['doc']
        fields=dashboard.detail(db,'archive',did)['fields']
        assert len(fields['searchable'])==14 and len(fields['withheld'])==11
        result=dict(browser=[first,second],before=before,waiting=waiting,final=final,stored=stored,
                    staging='startup' if width>=500 else 'after startup with another malformed entry',
                    worker_result=source['result'],source_sha256=sha,legacy_update=T.UPDATE,
                    verified=fields['verified_topics'],proposed=fields['proposed_topics'],date=fields['governing_date'],
                    withheld=len(fields['withheld']))
        if width>=500:
            result['consumer']=T.downstream(arc,db,root)
            result['decision_browser']=json.loads(subprocess.check_output([L.HERE.parents[1]/'.venv/bin/python',
                '-B',Path(__file__).with_name('approval_consumer.py'),'--browser'],cwd=root,timeout=100))
        return result


if __name__=='__main__':
    if not __debug__ or OUTPUT.exists():
        raise RuntimeError('Requires assertions and a fresh evidence destination')
    report=dict(mode='Disposable loopback servers. Simulated operator. Existing AI evidence only.',
                prior=str(T.S.ROOT/'desk-integration.json'),
                correction='Copied both checkpoint and matrix references for historical inventory verification.',
                setup='The first Decision Desk browser selector matched three rows. Check the count before filtering.',
                paid_calls=0,live_writes=0,desktop=run(1366),mobile=run(390))
    assert not report['desktop']['consumer']['expanded'].get('coverage_warning')
    with OUTPUT.open('x') as out:
        json.dump(report,out,indent=2,ensure_ascii=False)
        out.write('\n')
    print(OUTPUT)
