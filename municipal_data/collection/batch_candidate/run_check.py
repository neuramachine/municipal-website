"""Offline browser run. Only the transport and publication inputs are fixtures."""
from contextlib import closing,contextmanager
import json
from pathlib import Path
import shutil
import subprocess
import threading
from unittest.mock import patch

import dashboard
import intake
import ledger as L
import runs
from . import collection_run as F, recovery_check as T, desk_check as D

OUTPUT=T.S.ROOT/'verified-fields-browser.json'


class Offline:
    def __init__(self):
        self.sent=[]
        self.saved={}
        self.failures=[]
        self.block=False
        self.original_send=T.W.responses.send
        for path,sha in T.INPUTS.items():
            assert L.digest(path)==sha
            with closing(L.connect(path,'ro')) as old:
                for r in old.execute("SELECT * FROM requests WHERE job IS NOT NULL AND doc=?",(T.NEW,)):
                    self.saved[r['section'],r['stage']]=(path,r)

    def send(self,w,api,rid,body,verify):
        task=w.execute('select * from requests where id=?',(rid,)).fetchone()
        i=task['doc']
        if i!=T.NEW:
            return self.original_send(w,api,rid,body,verify)
        # Only at the dispatch boundary. Match the rendered request and prior receipt.
        sid,stage=task['section'],task['stage']
        assert (sid,stage) not in self.sent
        path,r=self.saved[sid,stage]
        packet=T.S.packet(w,i)
        verify(packet)
        with closing(L.connect(path,'ro')) as old,w:
            assert T.W.message(old,i,stage,sid,render=True)==body
            assert r['id']==T.W.identity(old,i,stage,T.W.message(old,i,stage,sid),sid)
            w.execute('insert or ignore into revisions values(?,?,?,?,?,?)',
                      tuple(old.execute('select * from docs where id=?',(i,)).fetchone()))
            w.execute('insert into jobs values(?,?,?,?,?)',tuple(old.execute('select * from jobs where id=?',(r['job'],)).fetchone()))
            answer,src=T.R.receipt(w,packet,r)
            assert src['seal']==r['seal'] and src['cost']==r['cost'] and r['counted']<=task['counted']
            T.S.event(w,'replayed dispatch',dict(current=rid,source=src,prior_error=r['error']))
            w.execute("""update requests set id=?,job=?,response=?,cost=?,counted=?,answer=?,state='done'
                          where id=?""",(r['id'],r['job'],r['response'],r['cost'],r['counted'],L.encode(answer),rid))
        self.sent.append((sid,stage))
        if self.block and len(self.sent)==1:
            assert L.cancelled.get().wait(25),'Expected browser pause'

    def reject(self,*args):
        self.failures.append('simulated document HTTP 422')
        raise F.transport.RemoteError(422,'fixture_rejection')

    @contextmanager
    def provider(self):
        # The browser restart control is a previously sealed reader contract.
        # Never pass these envelopes off as replies to the new warning schema.
        prepare=T.S.source_packet
        organize=T.S.organize
        def historical(i,*args,**kwargs):
            with patch.object(T.S,'organize',side_effect=lambda *a,**kw:organize(
                    *a,**kw,policy=T.S.resolution.POLICY)):
                p=prepare(i,*args,**kwargs)
            if i==T.NEW:
                p.pop('resolution_policy')
                for section in p['sections'].values():
                    section.pop('warning_refs')
            return p
        with (patch.object(F.Provider,'count',return_value=10000),
              patch.object(T.S,'source_packet',historical),
              patch.object(F.Provider,'create_response',side_effect=self.reject),
              patch.object(F.transport.API,'call',side_effect=AssertionError('Network disabled')),
              patch.object(T.W.responses,'send',self.send)):
            yield


@contextmanager
def fixture():
    # New imports do not depend on a particular legacy update remaining pending.
    with T.H.private([T.NEW],include_update=False) as (db,arc,root),patch.object(L,'STOPS',()):
        assert db.execute('pragma journal_mode').fetchone()[0]=='delete'
        assert arc.execute('pragma journal_mode=wal').fetchone()[0]=='wal'
        with closing(L.connect(T.A.LIVE_STATE/'collection.sqlite3','ro')) as live,db:
            db.executemany('insert into meta values(?,?)',live.execute(
                "select key,value from meta where key in ('checkpoint','matrix')"))
            item=L.get(db,'items',T.NEW)
            db.execute('update items set extraction=? where id=?',(shutil.copy(item['extraction'],root),T.NEW))
            db.execute('update sources set due=9999999999')
            home,hosts=db.execute("select home,hosts from authorities where city='Ashdod'").fetchone()
            L.add_source(db,'Ashdod','register',home+'example','Council 2026',['protocols'],['2026'],'desk',{},json.loads(hosts))
        import pymupdf
        with pymupdf.open() as pdf:
            page=pdf.new_page()
            page.insert_text((30,80),'Synthetic control for local dispatch only. '*3)
            raw=pdf.tobytes()
        def fetch(row,hosts):
            assert row['city']=='Ashdod'
            index=row['kind']=='register'
            content=(b'<a href="a.pdf">Meeting 2026</a><a href="copy.pdf">Meeting 2026</a>' if index else raw)
            return content,dict(final_url=row['url'],request_url=row['url'],http_status=200,
                         media='text/html' if index else 'application/pdf',authentication='none')
        with patch.object(intake,'fetch',fetch):
            yield db,arc,root,item


def browser(url,width,phase):
    p=subprocess.run(['node',Path(__file__).with_suffix('.cjs'),url,str(width),phase],text=True,
                     stdout=subprocess.PIPE,check=True,timeout=65)
    result=json.loads(p.stdout)
    assert result['version']==L.digest(L.HERE/'runs.js')
    return result


def run(width):
    provider=Offline()
    with fixture() as (db,arc,root,item),provider.provider():
        ui=[]
        provider.block=width>500
        with D.serve(db,None,field_runs=True) as (manager,url):
            ui.append(browser(url,width,'start' if provider.block else 'budget'))
        if provider.block:
            assert len(provider.sent)==1
        with D.serve(db,None,field_runs=True) as (manager,url):
            assert not manager.keys
            ui.append(browser(url,width,'continue'))
            assert provider.sent==[('s0001',stage) for stage in ('initial','independent','adjudicate')]
            assert len(provider.failures)==1
            assert T.Q.load(db,T.NEW)[1]['run'] is not None
            assert T.Q.load(db,T.NEW)[2]['field_review']['resolution']['gates']['archive']['state']=='pending_approval'
            with patch.object(T.collect_2020,'task_lock',side_effect=ValueError('Temporary archive lock')):
                ui.append(D.browser(url,width,'approve',item['sha'],selective=True))
            if width<500:
                ui.append(D.browser(url,width,'retry',item['sha'],selective=True))
        if width>=500:
            with D.serve(db,None,field_runs=True) as (manager,url):
                assert manager.storage_outcomes[T.NEW]['ok']
                ui.append(D.browser(url,width,'restart',item['sha'],selective=True))
        with closing(runs.database()) as ctrl,closing(L.connect(T.A.managed_path(T.NEW),'ro')) as worker:
            jobs=runs.activity(ctrl)
            budget=jobs['budgets'][1]
            assert budget['spent']==T.W.spent(worker) and not budget['held'] and budget['left']>=0
            counts={j['city']:j['fieldCounts'] for j in jobs['runs']}
            assert counts['Karmiel']['stored']==counts['Ashdod']['failed']==1
            assert sum(j['results']['duplicates'] for j in jobs['runs'])==1
            assert all(c.execute('pragma integrity_check').fetchone()[0]=='ok' for c in [ctrl,worker,db,arc])
            snap=T.observe(db,arc,T.NEW)
            assert snap['approved']==snap['completed']==snap['documents']==snap['copies']==snap['provenance']==1
            assert snap['search_rows']==0
            assert len(T.A.status(db,T.NEW)['withheld'])==25
            assert not ctrl.execute('select 1 from verification_jobs').fetchone()
            data=dict(browser=ui,counts=counts,budget=budget,stored=snap,replayed=provider.sent,
                      simulated=provider.failures,duplicates=1,source_sha256=item['sha'])
        if width>500:
            data['consumer']=T.downstream(arc,db,root)
        return data


if __name__=='__main__':
    if not __debug__ or OUTPUT.exists():
        raise RuntimeError('Use a fresh evidence destination with assertions enabled')
    result=dict(mode='Loopback Desk, disposable copies. Simulated discovery, token counts, HTTP 422 and lock. '
                     'Three original saved Karmiel responses matched at dispatch. No new inference or human labels.',
                paid_calls=0,live_writes=0,desktop=run(1366),mobile=run(390))
    with OUTPUT.open('x') as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(OUTPUT)
