"""One offline exercise with real subprocess exits. No approval or model call in a live service."""
from contextlib import closing,contextmanager
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ledger as L
import collect_2020
import merge_queue as Q
import reader
from . import approval as A, approval_check as H, contract as C, store as S, worker_result as R, workflow as W

NEW,UPDATE=H.NEW,H.UPDATE
OUTPUT=S.ROOT/'storage-recovery.json'
# Only the original worker ledgers are inputs. No reference labels or expected readings.
INPUTS={S.ROOT/'retest/sol.sqlite3':'c01c794a4746c43421c4a3dd7c9248b9f597dd7fdb0b1b7c8b64e95c9ee9eb28',
        S.ROOT/'simplified/validation/sol.sqlite3':'0c7b715e156628907766073f85e01ba675bc9c343b15ca29e63e09b4cd9b35c9'}


def feed(db,i):
    """Supply authenticated saved envelopes to the actual worker's queued questions."""
    available={}
    with db:
        for path,digest in INPUTS.items():
            assert L.digest(path)==digest
            with closing(L.connect(path,'ro')) as old:
                source=S.packet(old,i)
                db.execute('insert into revisions select ?,?,?,?,?,?',
                           tuple(old.execute('select * from docs where id=?',(i,)).fetchone()))
                p=dict(source,classification_mode='verify',source_review=True)
                assert source.get('classification_mode','verify')=='verify'
                db.execute("insert or ignore into docs values(?,?,?,'ready',null,null)",(i,C.digest(p),L.encode(p)))
                assert S.packet(db,i)==p
                for r in old.execute('select * from requests where doc=? and job is not null',(i,)):
                    sid,stage=r['section'],r['stage']
                    assert r['seal']==C.digest(source) and r['id']==W.identity(old,i,stage,W.message(old,i,stage,sid),sid)
                    assert (sid,stage) not in available
                    available[sid,stage]=r
                    job=old.execute('select * from jobs where id=?',(r['job'],)).fetchone()
                    db.execute('insert into jobs values(?,?,?,?,?)',tuple(job))
    W.plan(db,W.models(),'standard')
    # No transport, spend authority, invented job or replacement response. Two old
    # proof parse errors are retained in the journal and decoded by the current schema.
    while pending:=db.execute("select * from requests where state='queued'").fetchall():
        with db:
            for task in pending:
                r=available.pop((task['section'],task['stage']))
                answer,src=R.receipt(db,p,r)
                assert src['seal']==r['seal'] and (answer==json.loads(r['answer']) if r['answer'] else
                    r['stage']=='proof' and r['state']=='error' and r['error']=='Missing or unexpected field value')
                S.event(db,'saved receipt',dict(current=task['id'],source=src,prior_error=r['error']))
                db.execute("""update requests set id=?,job=?,response=?,cost=?,counted=?,answer=?,state='done'
                          where id=?""",(r['id'],r['job'],r['response'],r['cost'],r['counted'],L.encode(answer),task['id']))
        W.advance(db)
    assert not available and not S.setting(db,'limit')
    p,groups,sources,r=R.completed(db,i)
    assert C.resolve(p,groups)==r
    return dict(packet=C.digest(p),result=C.digest(r),receipts=sources,
                prior_errors=[json.loads(v)['prior_error'] for v, in db.execute(
                    "select detail from events where kind='saved receipt'") if json.loads(v)['prior_error']])



@contextmanager
def case(example):
    with H.private([NEW]) as (db,arc,root):
        assert db.execute('pragma journal_mode').fetchone()[0]=='delete'
        assert arc.execute('pragma journal_mode=wal').fetchone()[0]=='wal'
        with closing(L.connect(root/'worker.sqlite3','rwc')) as worker:
            example.backup(worker)
            A.stage(db,NEW,worker)
            assert A.status(db,NEW)['approval']=='pending'
            yield db,arc,root,worker,H.selection(db,NEW),H.selection(db,UPDATE)


def child(root,point):
    """Break at a real call boundary in this process, never in application code."""
    assert root.parent==S.ROOT and root.name.startswith('approval-')
    L.STATE=L.corpus.ROOT=root
    L.ARCHIVE=L.corpus.DB=root/'corpus.sqlite3'
    collect_2020.OUT=root/'expansion'

    def stop():
        os.kill(os.getpid(),signal.SIGKILL)
        raise AssertionError('SIGKILL failed')

    def stop_after(fn):
        def wrapped(*args,**kwargs):
            fn(*args,**kwargs)
            stop()
        return wrapped
    if point=='before_insert':
        A._finish=lambda *args:stop()
    elif point=='after_copy':
        L.corpus.store_file=stop_after(L.corpus.store_file)
    elif point=='during_insert':
        L.corpus.index_document=stop_after(L.corpus.index_document)
    elif point in ('after_commit','legacy_commit'):
        change=L.change
        def boundary(db,i,stage,step,*args,**kwargs):
            if step=='done':
                stop()
            return change(db,i,stage,step,*args,**kwargs)
        L.change=boundary
    elif point=='during_receipt':
        event=L.event
        def final_event(db,entity,i,action,info):
            event(db,entity,i,action,info)
            if action=='operator_merge':
                stop()
        L.event=final_event
    with closing(L.connect(root/'worker.sqlite3','ro')) as worker:
        if point=='restart':
            with A.open_desk(worker) as (_,outcomes):
                print(L.encode(outcomes))
            return
        with closing(L.ledger()) as db:
            if point=='concurrent':
                print('ready',flush=True)
            body=json.loads(sys.stdin.readline())
            out=A.decide(db,body,worker)
            if point=='after_completion':
                stop()
            print(L.encode(out))


def command(root,point):
    return [sys.executable,'-B','-m','batch_candidate.recovery_check',str(root),point]


def invoke(root,point,body=None):
    proc=subprocess.run(command(root,point),cwd=L.HERE,input=L.encode(body)+'\n',text=True,
                        stdout=subprocess.PIPE,timeout=45)
    if point=='restart':
        assert proc.returncode==0
        return json.loads(proc.stdout)
    assert proc.returncode==-signal.SIGKILL,(point,proc.returncode,proc.stdout)


def count(db,i,action):
    return db.execute("select count(*) from events where entity='item' and ref=? and action=?",(i,action)).fetchone()[0]


def observe(db,arc,i):
    item=L.get(db,'items',i)
    did='doc-'+item['sha'][:20]
    rows=arc.execute('select id from documents where sha256=?',(item['sha'],)).fetchall()
    assert not rows or len(rows)==1 and rows[0][0]==did
    files=[p for p in (L.STATE/'sources').rglob('*.pdf') if L.digest(p)==item['sha']]
    return dict(approved=count(db,i,'storage_approved'),copies=len(files),documents=len(rows),
        search_rows=arc.execute('select count(*) from page_search where document_id=?',(did,)).fetchone()[0],
        provenance=arc.execute('select count(*) from provenance where document_id=?',(did,)).fetchone()[0],
        completed=count(db,i,'operator_merge'),step=item['step'])


def verified(db,arc,worker,body):
    result=A.decide(db,body,worker)
    assert result['already_complete']
    i=body['item']
    did=result['document']
    snap=observe(db,arc,i)
    assert snap['step']=='done' and snap['approved']==snap['completed']==snap['documents']==snap['copies']==1
    assert [r['item'] for r in Q.queue(db,status='approved')].count(i)==1
    assert all(d.execute('pragma integrity_check').fetchone()[0]=='ok' and not d.execute(
        'pragma foreign_key_check').fetchone() for d in (db,arc,worker))
    if i==NEW:
        actual=H.check_new(db,arc,did,lambda ident:R.completed(worker,ident)[:3],index=True)
        assert actual['approval']['signature']==body['signature'] and snap['search_rows']==14 and snap['provenance']==1
        view=A.status(db,i)
        assert view['storage']=='done' and not view['recovery_pending'] and view['approval']=='approved'
        assert len(view['withheld'])==11 and len(view['searchable'])==14
        snap['receipt_sha256']=actual['receipt_sha256']
    else:
        data=json.loads(db.execute('select payload from merge_proposals where item=?',(i,)).fetchone()[0])
        assert H.archive_row(arc,did)['metadata_json']==data['update']['encoded']
        assert count(db,i,'archive_completed' if data['update']['complete'] else 'topics_added')==1
        assert reader.load(db,dict(doc=did),original=True)[1]==data['item']['sha']
    return snap


def must_block(call,expected):
    try:
        call()
    except (ValueError,sqlite3.OperationalError) as exc:
        assert expected in str(exc),str(exc)
        return str(exc)
    raise AssertionError('Unexpected admission: '+expected)


def conflicts(db,arc,worker,root,body):
    out={}
    def merge():
        return A.decide(db,body,worker)
    out['no_confirmation']=must_block(lambda:A.decide(db,dict(body,allowStore=False),worker),'Confirm')
    out['signature']=must_block(lambda:A.decide(db,dict(body,signature='different'),worker),'Stale selection')
    out['revision']=must_block(lambda:A.decide(db,dict(body,revision=0),worker),'Stale selection')
    item=L.get(db,'items',NEW)
    damaged=root/'modified.pdf'
    damaged.write_bytes(L.original(item).read_bytes()+b'changed')
    with db:
        db.execute('update items set path=? where id=?',(str(damaged),NEW))
    out['changed_source']=must_block(merge,'Original missing or changed')
    with db:
        db.execute('update items set path=? where id=?',(item['path'],NEW))
    with arc:
        arc.execute('insert into source_urls values(?,?,?)',(item['url'],H.CONTROLS[0],'{}'))
    out['url_edition']=must_block(merge,'Stale source evidence')
    with arc:
        arc.execute('delete from source_urls where url=?',(item['url'],))
    saved=R.completed(worker,NEW)[3]
    for name,table,col,key,value,reason in [
        ('changed_result','docs','result','id=?',L.encode(dict(saved,classification='altered')),'Worker classification changed'),
        ('unfinished','docs','state','id=?','waiting','Incomplete or provisional'),
        ('seal','docs','seal','id=?','changed','Pilot evidence'),
        ('missing_independent','requests','state',"stage='independent' and doc=?",'submitted','Incomplete worker'),
        ('answer','requests','answer',"stage='initial' and doc=?",'{}','Worker answer changed')]:
        prior=worker.execute(f'select {col} from {table} where {key}',(NEW,)).fetchone()[0]
        with worker:
            worker.execute(f'update {table} set {col}=? where {key}',(value,NEW))
        out[name]=must_block(merge,reason)
        with worker:
            worker.execute(f'update {table} set {col}=? where {key}',(prior,NEW))
    with closing(L.ledger()) as lock,lock:
        lock.execute('begin immediate')
        db.execute('pragma busy_timeout=150')
        out['ledger_lock']=must_block(merge,'locked')
        db.execute('pragma busy_timeout=10000')
    assert not count(db,NEW,'storage_approved') and H.selection(db,NEW)==body
    assert invoke(root,'restart')=={}
    return out



def simultaneous(root,body):
    workers=[subprocess.Popen(command(root,'concurrent'),cwd=L.HERE,stdin=subprocess.PIPE,
                 stdout=subprocess.PIPE,text=True) for _ in range(2)]
    try:
        for child in workers:
            assert child.stdout.readline().strip()=='ready'
        for child in workers:
            child.stdin.write(L.encode(body)+'\n')
            child.stdin.flush()
        replies=[json.loads(c.communicate(timeout=45)[0]) for c in workers]
        assert all(c.returncode==0 for c in workers)
        assert sorted(v['already_complete'] for v in replies)==[False,True]
        assert replies[0]['document']==replies[1]['document']
        return replies
    finally:
        for child in workers:
            if child.poll() is None:
                child.kill()
                child.wait()


def downstream(arc,db,root):
    inputs=dict(merged={},authorities=[],control=H.CONTROLS[0])
    for i in (NEW,UPDATE):
        did=L.get(db,'items',i)['doc']
        d=H.archive_row(arc,did)
        m=json.loads(d['metadata_json'])
        city=d['municipality']
        inputs['merged'][did]=dict(new=i==NEW,city=city,sha=d['sha256'],url=m['source_url'],pages=d['pages'],
            text_pages=d['text_pages'],topics=m['source_topics'],role=m['original_document_role'])
        code,he,home=db.execute('select code,he,home from authorities where city=?',(city,)).fetchone()
        path=arc.execute('select registry_source_path from municipal_authority_catalog where municipality=? and authority_code=?',
                         (city,code)).fetchone()[0]
        inputs['authorities'].append([city,code,he,home,path])
    child=subprocess.run([L.HERE.parents[1]/'.venv/bin/python','-B',Path(__file__).with_name('approval_consumer.py')],
            cwd=root,input=L.encode(inputs),text=True,stdout=subprocess.PIPE,check=True,timeout=240)
    return json.loads(child.stdout)


def blocked_recovery(root,reason):
    result=invoke(root,'restart')[str(NEW)]
    assert not result['ok'] and reason in result['problem'],result
    return result['problem']


def legacy_state(arc,db):
    did=L.get(db,'items',UPDATE)['doc']
    return C.digest([list(map(tuple,arc.execute(
        'select * from '+name+' where document_id=? order by rowid',(did,))))
        for name in ('pages','page_search','provenance','source_urls','collection_2020_sources','expansion_scope')])


def committed(db,arc,worker,root,body,update,report):
    """Break one committed original while an unrelated legacy update also needs recovery."""
    failures=report['refusals']
    did='doc-'+L.get(db,'items',NEW)['sha'][:20]
    stored=Path(H.archive_row(arc,did)['source_path'])
    assert stored.resolve().is_relative_to(root) and stored.stat().st_nlink==1
    failures['conflicting_retry']=must_block(lambda:A.decide(db,dict(body,signature='changed'),worker),'Conflicting retry')
    before=legacy_state(arc,db)
    invoke(root,'legacy_commit',update)
    assert L.get(db,'items',UPDATE)['step']==A.STORING and not count(db,UPDATE,'operator_merge')
    original=stored.read_bytes()
    stored.rename(root/'missing.pdf')
    result=invoke(root,'restart')
    assert result[str(UPDATE)]['ok'] and not result[str(NEW)]['ok'] and 'missing or damaged' in result[str(NEW)]['problem']
    failures['missing_copy']=result[str(NEW)]['problem']
    report['legacy_after_commit']=verified(db,arc,worker,update)
    assert before==legacy_state(arc,db)
    stored.write_bytes(original+b'damaged')
    failures['damaged_copy']=blocked_recovery(root,'missing or damaged')
    assert stored.read_bytes()==original+b'damaged'
    stored.unlink()
    (root/'missing.pdf').rename(stored)
    with db:
        db.execute('update items set revision=revision+1 where id=?',(NEW,))
    failures['revision_after_commit']=blocked_recovery(root,'Stale or conflicting')
    with db:
        db.execute('update items set revision=revision-1 where id=?',(NEW,))
    with arc:
        arc.execute("insert into page_search values(?,1,'unexpected')",(did,))
        extra=arc.execute('select last_insert_rowid()').fetchone()[0]
    failures['extra_search_row']=blocked_recovery(root,'Search rows changed')
    with arc:
        arc.execute('delete from page_search where rowid=?',(extra,))
        prior=arc.execute('select payload_json from provenance where document_id=?',(did,)).fetchone()[0]
        arc.execute("update provenance set payload_json='{}' where document_id=?",(did,))
    failures['altered_provenance']=blocked_recovery(root,'provenance changed')
    with arc:
        arc.execute('update provenance set payload_json=? where document_id=?',(prior,did))
    assert not count(db,NEW,'operator_merge')
    assert A.status(db,NEW)['recovery_pending']


def locked(db,arc,worker,root,body):
    connect=L.connect
    def brief(path,mode='rw'):
        connection=connect(path,mode)
        connection.execute('pragma busy_timeout=120')
        return connection
    with arc,patch.object(L,'connect',brief):
        arc.execute('begin immediate')
        message=must_block(lambda:A.decide(db,body,worker),'locked')
    assert L.get(db,'items',NEW)['step']==A.STORING
    assert invoke(root,'restart')[str(NEW)]['ok']
    return dict(error=message,final=verified(db,arc,worker,body))


def run():
    if not __debug__ or OUTPUT.exists():
        raise RuntimeError('Use assertions and preserve previous results')
    assert L.digest(H.OUTPUT)=='c6b1d85b9779784318f9eb53029fceb6a3f2ac95d4d5258717ac5f8fe9eecd0e'
    with closing(L.ledger('ro')) as live,closing(L.connect(L.ARCHIVE,'ro')) as archive:
        pending=Q.queue(live)
        modes=[db.execute('pragma journal_mode').fetchone()[0] for db in (live,archive)]
        assert modes==['delete','wal']
    result=dict(scope='Disposable SQLite copies. Simulated approvals, saved AI receipts. No paid requests or source submissions.',
                repair='First legacy interruption exposed an incorrect route for topics-only proposals with complete=true. The old route rolled back before committing. Preserved the original completion flag and event type in the recoverable path. Same signed proposal and interruption boundaries.',
                journals=dict(ledger=modes[0],archive=modes[1]),sources={str(k):v for k,v in INPUTS.items()},
                baseline=str(H.OUTPUT),crashes={},refusals={},new_paid_calls=0)
    with closing(S.init(sqlite3.connect(':memory:'))) as example:
        result['worker']=feed(example,NEW)
        print('Terminal worker result from verified receipts',flush=True)
        for point in ('before_insert','after_copy','during_insert','after_commit','during_receipt','after_completion'):
            with case(example) as (db,arc,root,worker,body,update):
                if point=='before_insert':
                    result['refusals'].update(conflicts(db,arc,worker,root,body))
                invoke(root,point,body)
                before=observe(db,arc,NEW)
                complete=point=='after_completion'
                written=point in ('after_commit','during_receipt','after_completion')
                assert before==dict(approved=1,copies=int(point!='before_insert'),documents=int(written),
                                    search_rows=14*int(written),provenance=int(written),completed=int(complete),
                                    step='done' if complete else A.STORING),before
                if point=='after_commit':
                    committed(db,arc,worker,root,body,update,result)
                recovered=invoke(root,'restart')
                assert recovered=={} if complete else recovered[str(NEW)]['ok'],recovered
                final=verified(db,arc,worker,body)
                assert invoke(root,'restart')=={}
                result['crashes'][point]=dict(signal='SIGKILL',before_restart=before,restart=recovered,final=final)
                if point=='after_commit':
                    result['desk']=A.status(db,NEW)
                    result['downstream']=downstream(arc,db,root)
                print(point,'verified',flush=True)
            assert not root.exists()
        with case(example) as (db,arc,root,worker,body,update):
            result['concurrent']=simultaneous(root,body)
            result['duplicate']=verified(db,arc,worker,body)
            result['refusals']['changed_completed_retry']=must_block(
                lambda:A.decide(db,dict(body,revision=body['revision']+1),worker),'Conflicting retry')
        with case(example) as (db,arc,root,worker,body,update):
            result['archive_lock']=locked(db,arc,worker,root,body)
    with closing(L.ledger('ro')) as live,closing(L.connect(L.ARCHIVE,'ro')) as archive:
        assert Q.queue(live)==pending and all(L.digest(k)==v for k,v in INPUTS.items())
        assert [db.execute('pragma journal_mode').fetchone()[0] for db in (live,archive)]==modes
        result['live_proposals_unchanged']=len(pending)
    assert not root.exists()
    result['earlier_passage_digest_matches']=C.digest(result['desk']['searchable'])==L.read(H.OUTPUT)['documents'][str(NEW)]['passages_sha256']
    assert result['earlier_passage_digest_matches']
    with OUTPUT.open('x',encoding='utf8') as f:
        OUTPUT.chmod(0o600)
        json.dump(result,f,ensure_ascii=False,indent=2)
        f.write('\n')
    assert L.read(OUTPUT)==result
    print('Verified',OUTPUT,flush=True)


if __name__=='__main__':
    if len(sys.argv)==1:
        run()
    else:
        child(Path(sys.argv[1]).resolve(),sys.argv[2])
