"""One operation owns each incident, across browser retries and gateway replays."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Thread, Event
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent/'macos'))
import accounts
import agent_history
import gateway
import operation_log
import production_activity as public

LOGS = '/_account/logs/'


class Logs(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.site = self.enterContext(gateway.Gateway(('127.0.0.1',0),1,
            dict(hostname='city.example',anonymous=True),{}, {},local_reader=True))
        self.origin = 'http://127.0.0.1:'+str(self.site.server_port)
        self.site.operations = self.log = self.enterContext(operation_log.Operations(self.root,'edition'))
        self.site.accounts = self.users = accounts.Accounts(self.root/'users',SimpleNamespace(folder=self.root),
                                                           email_only=True)
        self.users.agent_root = self.root
        with closing(self.users.db()) as db,db:
            for identity in ('member','admin'):
                token = self.users.issue(db,(identity,identity+'@example.test',None,None),'','')
                setattr(self,identity,{'Cookie':'municipal_local_sid='+token})
            db.execute("UPDATE users SET admin=1 WHERE identity='admin'")
        self.site.ready = True
        thread = Thread(target=self.site.serve_forever,kwargs={'poll_interval':.03})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.site.shutdown)

    def request(self,path,data=None,headers=None):
        h = {'Content-Type':'application/json','Origin':self.origin,**(headers or {})}
        with closing(HTTPConnection('127.0.0.1',self.site.server_port,timeout=5)) as conn:
            conn.request('GET' if data is None else 'POST',path,None if data is None else json.dumps(data),h)
            response = conn.getresponse()
            return response.status,response.read(),response.headers

    def rows(self,**filters):
        self.log.queue.join()
        return self.log.query(filters)['rows']

    def test_access(self):
        for path,body in [(LOGS,None),(LOGS+'logs.js',None),(LOGS+'query',{'source':'local'}),
                          (LOGS+'inspect',{'trace':'plan-1'})]:
            self.assertEqual(self.request(path,body)[0],401)
            self.assertEqual(self.request(path,body,self.member)[0],403)
            public_headers = {**self.admin,'Host':'city.example','X-Forwarded-Proto':'https','Origin':'https://city.example'}
            self.assertEqual(self.request(path,body,public_headers)[0],404)
        for role in ({},self.member):
            navigation = {**role,'Sec-Fetch-Dest':'document'}
            for link in (LOGS,LOGS.rstrip('/')):
                code,body,headers = self.request(link,headers=navigation)
                self.assertEqual((code,body,headers.get('Location')),(303,b'','/_account/#logs'))
            self.assertIn(self.request(LOGS+'query',{'source':'local'},navigation)[0],(401,403))
        self.assertEqual(self.request(LOGS,headers=self.admin)[0],200)
        self.assertIn(b'name="inspection" content=""',self.request(LOGS,headers=self.admin)[1])
        self.assertEqual(self.request(LOGS+'query',{'source':'local'},{**self.admin,'Origin':'https://other.test'})[0],403)
        self.assertEqual(self.request(LOGS+'query',{'source':'local','path':'../users'},self.admin)[0],400)
        self.assertEqual(self.request(LOGS+'inspect',{'trace':'plan-1'},self.admin)[0],403)
        self.assertIn(LOGS.encode(),self.request('/_account/session',headers=self.admin)[1])
        self.assertNotIn(LOGS.encode(),self.request('/_account/session',headers=self.member)[1])
        self.assertEqual(self.rows(),[])

    @patch('gateway.HTTPConnection')
    def test_page_probes_do_not_count_as_navigations(self,client):
        upstream = client.return_value.getresponse.return_value
        upstream.status = 200
        upstream.headers.get_content_type.return_value = 'text/html'
        upstream.read.return_value = b'<html><head></head><body></body></html>'
        upstream.getheader.return_value = "default-src 'self'"
        for headers in ({},{},{'Sec-Fetch-Dest':'document'}):
            status,html,_ = self.request(gateway.PAGE,headers=headers)
            self.assertEqual(status,200)
            self.assertEqual(html.count(b'/_diagnostics/browser.js'),1)
        row, = self.rows()
        self.assertEqual((row['event'],row['service']),('ok','Reader'))

    def test_browser_retry_grouping_and_validation(self):
        path = operation_log.REPORT
        packet = dict(id='a'*32,event='provider_timeout',page='reader',ms=270)
        for bad in [dict(packet,note='secret'),dict(packet,event='secret'),dict(packet,ms=True)]:
            self.assertEqual(self.request(path,bad)[0],400)
        self.assertEqual(self.request(path,packet,{'Origin':'https://other.test'})[0],403)
        for data in [packet,packet,dict(packet,id='b'*32),dict(packet,event='recovered')]:
            self.assertEqual(self.request(path,data)[0],204)
        self.assertEqual(len(self.rows()),3)
        self.assertEqual(self.rows(view='incidents')[0]['n'],2)
        self.assertEqual(self.rows(view='services')[0]['warnings'],2)
        self.assertEqual(len(self.rows(search=self.rows()[0]['trace'])),2)
        for _ in range(2):
            status,body,_ = self.request(LOGS+'query',dict(source='local',service='GovMap'),self.admin)
            self.assertEqual(status,200)
            self.assertEqual(len(json.loads(body)['rows']),3)
        self.assertEqual(len(self.rows()),3)
        self.assertNotIn(b'secret',self.log.path.read_bytes())

    @patch('gateway.HTTPConnection')
    def test_search_in_flight_and_completed_replay(self,client):
        # The client can finish before the handler queues its log record.
        # Wait for the real enqueue before draining the asynchronous log.
        queued = Event()
        emit = self.log.emit
        def observed(service, *args, **kwargs):
            emit(service, *args, **kwargs)
            if service == 'Ollama':
                queued.set()
        self.enterContext(patch.object(self.log, 'emit', side_effect=observed))
        start,finish = Event(),Event()
        response = client.return_value.getresponse.return_value
        response.status = 200
        detail = [dict(phase='ollama_chat',ms=125,model='model-v1',input=10),
                  dict(phase='unknown',secret='hidden')]
        response.getheader.side_effect = lambda name,*a: json.dumps(detail) if name=='X-Municipal-Steps' else None
        response.headers.get_content_type.return_value = 'application/json'
        def read(*args):
            start.set()
            if not finish.wait(3):
                raise TimeoutError
            return b'{"status":"insufficient_evidence","results":[]}'
        response.read.side_effect = read
        h = self.request('/_account/session')[2]
        meter = next(c.split(';')[0] for c in h.get_all('Set-Cookie') if '_meter=' in c)
        headers = {'Cookie':meter,'X-Reader-Search':str(uuid4())}
        def ask():
            return self.request('/context-api/ask',dict(query='private question'),headers)
        original = []
        t = Thread(target=lambda:original.append(ask()))
        t.start()
        try:
            self.assertTrue(start.wait(2),original)
            self.assertEqual(json.loads(ask()[1])['status'],'busy')
        finally:
            finish.set()
            t.join()
        self.assertEqual(ask()[:2],original[0][:2])
        self.assertEqual(original[0][0],200)
        self.assertIsNone(original[0][2].get('X-Municipal-Steps'))
        self.assertEqual(client.call_count,1)
        self.assertTrue(queued.wait(2))
        row, = self.rows()
        self.assertEqual((row['service'],row['event'],row['detail']),('Ollama','insufficient_evidence',detail[:1]))
        with closing(self.users.db()) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM usage').fetchone()[0],1)
        self.assertNotIn(b'private question',self.log.path.read_bytes())
        self.assertNotIn(b'hidden',self.log.path.read_bytes())

    def test_provider_http_failure_is_one_redacted_owner_event(self):
        import enrich_batch
        self.users.desk.action = lambda action,data: enrich_batch.API(data['key']).send('files')
        with patch.object(enrich_batch,'HTTPSConnection') as client:
            reply = client.return_value.getresponse.return_value
            reply.status = 429
            reply.getheader.return_value = 'req_verified'
            code,_,_ = self.request('/_account/desk/submit',dict(key='sk-synthetic-redacted'),self.admin)
            self.assertEqual(code,400)
            self.assertEqual(client.call_count,1)
        row, = self.rows()
        self.assertEqual(row['service'],'OpenAI')
        step, = row['detail']
        self.assertEqual((step['phase'],step['request'],step['http']),('OpenAI','req_verified',429))
        self.assertNotIn(b'sk-synthetic-redacted',self.log.path.read_bytes())

    def test_retention_and_restart_replay(self):
        self.log.emit('Search','answered',trace='same')
        self.log.queue.join()
        self.log.__exit__()
        with closing(sqlite3.connect(self.log.path)) as db,db:
            for day,level in [(20,'info'),(20,'warning'),(91,'error')]:
                db.execute('INSERT INTO events(key,at,level,service,event) VALUES(?,?,?,?,?)',
                           (level,time()-day*86400,level,'Service','fixture'))
        with operation_log.Operations(self.root) as log:
            log.emit('Search','answered',trace='same')
            log.queue.join()
            with closing(sqlite3.connect(log.path)) as db:
                self.assertCountEqual([r[0] for r in db.execute('SELECT key FROM events')],['same','warning'])

    def test_storage_failure_does_not_change_handler(self):
        (self.root/'file').write_text('occupied')
        with operation_log.Operations(self.root/'file') as bad:
            self.site.operations = bad
            self.assertEqual(self.request(operation_log.REPORT,dict(id='c'*32,event='promise',page='reader',ms=0))[0],204)
            bad.queue.join()
            self.assertEqual(bad.dropped,1)
            self.assertEqual(self.request('/_account/session',headers=self.admin)[0],200)
            self.assertEqual(self.request(LOGS+'query',dict(source='local'),self.admin)[0],503)

    @unittest.skipUnless(sys.platform=='darwin','Uses macOS peer credentials')
    def test_only_local_peer_can_query_public_log(self):
        self.site.public_activity = public.PublicActivity(self.root)
        self.site.public_log = True
        address = self.root/'read.sock'
        with closing(sqlite3.connect(self.root/'corpus.sqlite3')) as db,db:
            db.execute('CREATE TABLE documents(id,metadata_json)')
        self.log.emit('Service','worker_ready')
        self.log.queue.join()
        with public.serve(self.site,self.root,address), patch.object(public.pwd,'getpwnam',
                return_value=SimpleNamespace(pw_uid=os.getuid())):
            with patch.object(public,'mac_admin',return_value=False),self.assertRaises(OSError):
                public.public_operations({},address)
            with patch.object(public,'mac_admin',return_value=True):
                result = public.public_operations({},address)
            self.assertEqual(result['source'],'public')
            self.assertEqual(result['rows'][0]['event'],'worker_ready')

    def seed(self):
        folder = self.root/'municipal_data/collection/state'
        folder.mkdir(parents=True)
        path = folder/'runs.sqlite3'
        with closing(sqlite3.connect(path)) as db,db:
            db.executescript("""
            CREATE TABLE runs(id,city,updated,status,spec);
            CREATE TABLE steps(id,run,at,lane,status,label,detail);
            CREATE TABLE transcript(id,run,at,event,body);
            CREATE TABLE field_work(run,item,calls);
            """)
            for i,state in enumerate(('finished','running'),1):
                stamp = time()
                db.execute("INSERT INTO runs VALUES(?, 'עיר',?,?, '{}')",(i,time(),state))
                db.execute("INSERT INTO steps VALUES(?,?,?,'codex','ok','model',?)",
                           (i,i,stamp,json.dumps(dict(answer='test result',password='hidden',output_tokens=50))))
                db.execute("INSERT INTO transcript VALUES(?,?,?,'codex input',?)",
                           (i,i,stamp,json.dumps(dict(content='sample question',api_key='hidden',email='test@example.test'))))
        return path

    def test_review_retry_has_one_reply_and_never_exposes_a_comparison(self):
        path = self.seed()
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE verification_calls(job,step,at,inputs,outputs);
                CREATE TABLE verification_jobs(id,run,city,item,status,comparison,model);
                CREATE TABLE review_rates(job,step,model);
                CREATE TABLE section_reviews(job,step,receipt,answer);
                INSERT INTO verification_jobs VALUES(1,1,'City',2,'staged',0,'codex:test');
                INSERT INTO verification_jobs VALUES(2,1,'City',3,'staged',1,'codex:test');
            """)
            for job,stage in [(1,'read'),(1,'read / retry 1'),(2,'blind')]:
                db.execute("INSERT INTO verification_calls VALUES(?,?,?,7,4)",(job,stage,time()))
            db.execute("INSERT INTO section_reviews VALUES(1,'read','{}',?)",
                       (json.dumps(dict(label='answer',metadata='{"token":"private"}')),))
        result = agent_history.query(self.root,self.users.desk,dict(search='review-'))
        self.assertEqual(len(result['rows']),2)
        self.assertCountEqual([r['state'] for r in result['rows']],['completed','unconfirmed'])
        for row in result['rows']:
            if row['event']=='read':
                with self.assertRaises(PermissionError):
                    agent_history.query(self.root,self.users.desk,{},row['trace'])
            else:
                content = agent_history.query(self.root,self.users.desk,{},row['trace'])
                self.assertIn('answer',content['output'])
                self.assertNotIn('private',content['output'])

    def test_agents_audit_protection_and_redaction(self):
        path = self.seed()
        original = path.read_bytes()
        self.log.emit('Service','reader_ready')
        self.log.queue.join()
        rows = json.loads(self.request(LOGS+'query',dict(source='agents'),self.admin)[1])['rows']
        self.assertEqual(len(rows),2)
        self.assertNotIn('sample question',str(rows))
        self.assertNotIn('test result',str(rows))
        doc = self.request(LOGS,headers={**self.admin,'Sec-Fetch-Dest':'document'})[1]
        proof = re.search(rb'name="inspection" content="([a-f0-9]+)"',doc)[1].decode()
        headers = {**self.admin,'X-Log-Inspection':proof}
        def inspect(trace):
            return self.request(LOGS+'inspect',dict(trace=trace),headers)
        self.assertEqual(inspect('plan-2')[0],403)
        with patch.object(self.log,'audit',side_effect=sqlite3.OperationalError):
            self.assertEqual(inspect('plan-1')[0],503)
        code,raw,_ = inspect('plan-1')
        self.assertEqual(code,200)
        self.assertIn(b'sample question',raw)
        self.assertIn(b'test result',raw)
        self.assertNotIn(b'password',raw)
        self.assertNotIn(b'api_key',raw)
        self.assertNotIn(b'test@example.test',raw)
        self.assertEqual(len(self.rows(service='Admin')),1)
        self.assertNotIn(b'sample question',self.log.path.read_bytes())
        self.assertEqual(path.read_bytes(),original)
