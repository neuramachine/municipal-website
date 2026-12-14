"""Temporary ledgers, fabricated publisher links, and simulated Codex messages only."""
from contextlib import closing
import json
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

import api_plan
import codex_plan
import intake
import ledger as L
import runs
import scope
import test_collection as fixtures

CITY = fixtures.CITY
OTHER = 'Another Borough'
INDEX = 'https://example.test/index'
DATA = b'<html><a href="/minutes">Council minutes</a><a href="/library-2025.pdf">Library minutes 2025</a><a href="/image.jpg">Photo</a></html>'
MODEL = {'model':'fixture','effort':'low'}

class Controls(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Workflow()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.db = self.fixture.db
        self.stops = patch.object(L,'STOPS',(self.fixture.root/'STOP',L.STATE/'PAUSE'))
        self.stops.start()
        self.addCleanup(self.stops.stop)
        self.manager = runs.Manager()
        self.manager.models = [dict(name='fixture',efforts=['low'])]
        self.control = runs.database()
        self.addCleanup(self.control.close)
        with self.db:
            self.db.execute('INSERT INTO authorities VALUES(?,?,?,?,?,?,?,?)',
                            (OTHER,2,'',INDEX,'["example.test"]','{}',0,0))

    def command(self,action,**kwargs):
        return self.manager.command(self.db,dict(action=action,**kwargs))

    def start(self,city=CITY,**options):
        return self.command('start',spec=dict(city=city,**options),allowCodex=True,allowStore=True)['id']

    def job(self,i):
        return runs.activity(self.control,ident=i)['runs'][0]

    def tick(self):
        self.manager.tick(self.control)

    def test_pause_switches_and_validation(self):
        L.STOPS[0].write_text('Paused by user after checkpoint 0.\n')
        with self.assertRaises(ValueError):
            self.start()
        self.command('preview',spec=dict(city=CITY))
        self.assertTrue(L.STOPS[0].exists())
        with self.assertRaises(ValueError):
            self.command('enable',key='old-token')
        self.command('enable',key=runs.pause_key())
        self.assertFalse(L.paused())
        for spec in [dict(city=''),dict(city='evil'),dict(city=CITY,start=2026,end=2020),
                     dict(city=CITY,limit=0),dict(city=CITY,seed='https://invalid.test/trap'),
                     dict(city=CITY,lanes=['store']),dict(city=CITY,**MODEL),
                     dict(city=CITY,lanes=['shell']),dict(city=CITY,limit=True)]:
            with self.assertRaises(ValueError):
                self.command('start',spec=spec)
        a=self.start()
        b=self.start(OTHER)
        self.command('pauseAll')
        self.assertEqual([self.job(i)['status'] for i in (a,b)],['paused','paused'])
        self.command('enable',key=runs.pause_key())
        self.assertFalse(self.manager.tick(self.control))
        self.command('resume',id=a,city=CITY)
        self.assertEqual(self.job(b)['status'],'paused')

    def test_exact_scope_and_gap(self):
        with self.db:
            for i,(city,family,year,title) in enumerate([(CITY,'protocols','2025','Library'),(OTHER,'protocols','2025','Library'),
              (CITY,'audit','2025','Library'),(CITY,'protocols','2024','Library'),(CITY,'protocols','','Library'),
              (CITY,'protocols','2025','Library addendum'),(CITY,'protocols','2025','Parking')]):
                L.add_source(self.db,city,'file',INDEX+str(i),title,[family],[year] if year else [],'fixture',{},['example.test'])
        s=dict(city=CITY,topics=['library'],exclude=['addendum'],gap='council')
        result=self.command('preview',spec=s)
        self.assertEqual(result['years'],[2025])
        self.assertEqual([t['url'] for t in result['sample']],[INDEX+'0'])
        self.assertEqual(self.command('preview',spec=dict(s,undated=True))['counts']['file'],2)
        self.assertEqual(self.command('preview',spec=dict(s,gap='planning'))['years'],[])
        with self.db:
            self.db.execute("UPDATE sources SET status='check'")
        self.assertEqual(self.command('preview',spec=dict(s,mode='refresh'))['sample'],[])

    def test_city_stop_inflight_and_recovery(self):
        self.fixture.route('register',INDEX)
        a=self.start()
        with self.assertRaises(ValueError):
            self.start()
        b=self.start(OTHER)
        with self.assertRaises(ValueError):
            self.command('stop',id=a,city=OTHER)
        started=threading.Event()
        def pending(row,hosts):
            started.set()
            L.cancelled.get().wait(5)
            L.running()
        def once():
            with closing(runs.database()) as db:
                self.manager.tick(db)
        with patch.object(intake,'fetch',pending):
            t=threading.Thread(target=once)
            t.start()
            self.assertTrue(started.wait(4))
            self.command('stop',id=a,city=CITY)
            t.join(4)
            self.assertFalse(t.is_alive())
        self.assertEqual(self.job(a)['status'],'stopped')
        self.assertEqual(self.job(b)['status'],'queued')
        self.assertEqual(self.job(a)['steps'][0]['status'],'interrupted')
        self.assertFalse(self.db.execute('SELECT 1 FROM issues').fetchone())
        self.manager=runs.Manager()
        self.assertEqual(self.job(b)['status'],'paused')
        self.command('resume',id=b,city=OTHER)
        self.tick()
        self.assertEqual(self.job(b)['status'],'finished')

    def test_bounded_codex_and_repeat(self):
        with self.db:
            L.add_source(self.db,CITY,'file',INDEX+'old.pdf','Library minutes 2025',['protocols'],['2025'],'fixture',{},['example.test'])
        ident=self.start(**MODEL,topics=['biblioteca'],limit=3,passes=2,minutes=5,seed=INDEX,fresh=True)
        def fetch(row,hosts):
            is_page=row['kind']=='register'
            return (DATA if is_page else b'Library minutes 2025. A vote to open the library.'),dict(
                media='text/html' if is_page else 'text/plain',final_url=row['url'],request_url=row['url'],
                http_status=200,authentication='none')
        def plan(spec,packet):
            self.assertEqual(packet['registers'][0]['path'],'/minutes')
            self.assertFalse(any('proof' in r for r in packet['registers']))
            return codex_plan.validate(dict(aliases=['Library'],routes=[]),packet,32)
        with patch.object(intake,'fetch',fetch),patch.object(codex_plan,'plan',side_effect=plan) as planner:
            for i in range(5):
                self.tick()
            job=self.job(ident)
            self.assertEqual(job['status'],'waiting',job)
            self.assertEqual(job['counts'],dict(register=1,codex=1,file=1,process=1))
            self.assertEqual(job['plan']['tokens'],32)
            self.assertEqual(job['results']['deliveries'],1)
            self.assertEqual(job['results']['imports'],0)
            self.assertIsNone(self.db.execute("SELECT last FROM sources WHERE url=?",(INDEX+'old.pdf',)).fetchone()[0])
            self.assertEqual(self.db.execute('SELECT step FROM items').fetchone()[0],'initial')
            self.assertEqual(self.fixture.arc.execute('SELECT count(*) FROM documents').fetchone()[0],0)
            self.assertFalse(self.manager.tick(self.control))
            with self.control:
                self.control.execute('UPDATE runs SET due=0')
            self.tick()
            self.assertEqual(self.job(ident)['status'],'finished')
            self.assertEqual(planner.call_count,1)

    def test_official_routes_exclude_unrelated_pages(self):
        ident=self.fixture.route('register',INDEX)
        self.fixture.poll(ident,DATA,'text/html')
        s=scope.validate(self.db,dict(city=CITY,topics=['library'],broad=True))
        packet,new=scope.plan_inputs(self.db,s,set())
        self.assertFalse(new)
        s['seed']=INDEX
        packet,new=scope.plan_inputs(self.db,s,set())
        self.assertEqual(len(new),1)
        self.assertEqual(new[-1]['url'],'https://example.test/minutes')
        plan=codex_plan.validate(dict(aliases=[],routes=[-1]),packet,None)
        with self.db:
            saved=scope.record_routes(self.db,s,plan,new)
        row=L.get(self.db,'sources',saved['routes'][0])
        self.assertEqual(row['url'],new[-1]['url'])
        self.assertEqual(json.loads(row['proof'])['parent'],ident)
        s['broad']=False
        self.assertFalse(scope.eligible(row,s,{2025},plan,'register'))
        s['broad']=True
        self.assertTrue(scope.eligible(row,s,{2025},plan,'register'))
        self.assertFalse(scope.eligible(dict(row,years='[2025]'),s,{2025},plan,'file'))

    def test_store_lane_requires_verified_source_and_proof(self):
        f=self.fixture
        source=f.route('file',fixtures.URL)
        f.poll(source,fixtures.fixture())
        with self.db:
            fixtures.process.process(self.db,L.get(self.db,'items',1))
        s=dict(city=CITY,lanes=['store'],topics=['library'])
        self.assertEqual(self.command('preview',spec=s)['counts']['store'],0)
        f.submit_label('first','initial')
        f.submit_label('second','independent')
        packet=fixtures.review.take(self.db,'second','proof',1)
        fixtures.review.submit(self.db,'second',dict(id=1,step='proof',sha256=packet['sha256'],accept=True,
             observations={'1':'Vote 7 to 1'},evidence='Page 1',reason='Fixture input',text_sha256=packet['text_sha256']))
        self.assertEqual(self.command('preview',spec=s)['counts']['store'],1)
        ident=self.start(**s)
        self.tick()
        job=self.job(ident)
        self.assertEqual(job['results']['imports'],1,job)
        self.assertEqual(f.arc.execute('SELECT count(*) FROM documents').fetchone()[0],1)
        self.assertEqual(f.arc.execute('SELECT raw_text FROM pages WHERE page=1').fetchone()[0],
                         'Council voted to open the library. Adopted 7 to 1.')

    def test_no_unplanned_codex_retry(self):
        ident=self.start(**MODEL,topics=["library"])
        with patch.object(codex_plan,'plan',side_effect=RuntimeError('usage denied')):
            self.tick()
        self.assertEqual(self.job(ident)['status'],'failed')
        self.assertEqual(self.job(ident)['failures'],1)
        self.assertFalse(self.manager.tick(self.control))
        with self.assertRaises(ValueError):
            codex_plan.validate(dict(routes=[8],aliases=[]),dict(registers=[],topics=[]),3)

    def test_custom_types_and_topics(self):
        s=scope.validate(self.db,dict(city=CITY,types=['public hearing','הודעה'],topics=['school']))
        row=dict(title='School',url=INDEX+'/Public%20Hearing',hints='[]',years='[2025]')
        self.assertTrue(scope.eligible(row,s,{2025},{},'file'))
        row.update(url=INDEX,title='School הודעה')
        self.assertTrue(scope.eligible(row,s,{2025},{},'file'))
        row.update(title='School',hints='["finance"]')
        self.assertFalse(scope.eligible(row,s,{2025},{},'file'))
        s.update(families=['finance'])
        self.assertTrue(scope.eligible(row,s,{2025},{},'file'))
        row.update(title='Public hearing')
        self.assertFalse(scope.eligible(row,s,{2025},{},'file'))

    @patch.object(api_plan,'HTTPSConnection')
    def test_incomplete_usage(self,connection):
        args=self.api_args()
        for effort in ['none','low','medium','high','xhigh']:
            args['spec']['effort']=effort
            self.command('preview',**args)
        response=connection.return_value.getresponse.return_value
        response.status=200
        response.read.return_value=json.dumps(dict(status='incomplete',usage=dict(input_tokens=9,output_tokens=2400))).encode()
        group=self.command('start',**args)
        self.tick()
        self.assertEqual(self.job(group['id'])['status'],'failed')
        self.assertEqual(runs.activity(self.control)['usage'],dict(inputs=9,outputs=2400,calls=1))
        self.manager=runs.Manager()
        self.assertEqual(runs.activity(self.control)['usage']['calls'],1)

    def test_batch_is_atomic_and_controllable(self):
        spec=dict(topics=['library'],passes=2)
        both=dict(spec=spec,cities=[CITY,OTHER])
        with self.assertRaises(ValueError):
            self.command('start',cities=[CITY,CITY],spec=spec)
        with self.assertRaises(ValueError):
            self.command('start',cities=[CITY,OTHER],spec=dict(seed=INDEX))
        self.assertEqual(self.command('preview',**both)['maximum'],40)
        busy=self.start(OTHER)
        preview=self.command('preview',**both)
        self.assertEqual(preview['rows'][1]['skip'],'Already active')
        self.assertEqual(preview['maximum'],20)
        with self.assertRaises(ValueError):
            self.command('start',**both)
        self.assertEqual(self.control.execute('SELECT count(*) FROM runs').fetchone()[0],1)
        self.command('stop',id=busy,city=OTHER)
        group=self.command('start',**both)
        a,b=group['ids']
        self.command('pause',id=a,city=CITY)
        self.assertEqual(self.job(b)['status'],'queued')
        self.command('pause',batch=group['batch'])
        self.assertEqual(runs.activity(self.control)['groups'][0]['paused'],2)
        self.command('resume',batch=group['batch'])
        self.assertEqual(runs.activity(self.control)['groups'][0]['active'],2)
        self.command('stop',batch=group['batch'])
        self.assertEqual([self.job(i)['status'] for i in (a,b)],['stopped','stopped'])

    def api_args(self):
        return dict(spec=dict(provider='responses',model=api_plan.MODEL,effort='none',grantUntil='2099-01-01',
                              topics=['library']),cities=[CITY,OTHER],
                    apiKey='sk-'+'fixture'*4,allowAPI=True,availableCents=6)

    @patch.object(api_plan,'HTTPSConnection')
    def test_api_approval_expiry_and_restart(self,connection):
        args=self.api_args()
        preview=self.command('preview',spec=args['spec'],cities=args['cities'])
        self.assertEqual((preview['turns'],preview['reserve']),(2,6))
        for change in [dict(availableCents=5),dict(allowAPI=False),dict(apiKey=''),
                       dict(spec=dict(args['spec'],grantUntil='2020-01-01'))]:
            with self.assertRaises(ValueError):
                self.command('start',**{**args,**change})
        group=self.command('start',**args)
        self.assertEqual(len(self.manager.keys),2)
        self.assertNotIn(args['apiKey'],json.dumps(runs.activity(self.control)))
        self.manager=runs.Manager()
        with self.assertRaisesRegex(ValueError,'temporary API key'):
            self.command('resume',batch=group['batch'])
        self.assertFalse(self.manager.tick(self.control))
        connection.assert_not_called()

    @patch.object(api_plan,'HTTPSConnection')
    def test_responses_plan_and_usage(self,connection):
        args=self.api_args()
        response=connection.return_value.getresponse.return_value
        response.status=200
        content=dict(type='output_text',text=json.dumps(dict(aliases=['biblioteca'],routes=[])))
        response.read.return_value=json.dumps(dict(status='completed',model=api_plan.MODEL,
            output=[dict(type='message',content=[content])],usage=dict(input_tokens=50,output_tokens=10))).encode()
        group=self.command('start',**args)
        self.tick()
        request=connection.return_value.request.call_args
        self.assertEqual(request.args,('POST','/v1/responses'))
        payload=json.loads(request.kwargs['body'])
        self.assertFalse(payload['store'])
        self.assertNotIn('tools',payload)
        self.assertEqual(request.kwargs['headers']['Authorization'],'Bearer '+args['apiKey'])
        self.assertNotIn(args['apiKey'],json.dumps(payload))
        self.assertEqual(len(self.manager.keys),1)
        self.command('stop',batch=group['batch'])
        self.assertFalse(self.manager.keys)
        a,b=[self.job(i) for i in group['ids']]
        self.assertNotIn(args['apiKey'],json.dumps([a,b]))
        self.assertEqual((a['plan'] or b['plan'])['tokens'],60)
        self.assertEqual(connection.call_count,1)

    @patch.object(api_plan,'HTTPSConnection')
    def test_api_quota_error_stops_pending_requests(self,connection):
        args=self.api_args()
        response=connection.return_value.getresponse.return_value
        response.status=429
        group=self.command('start',**args)
        self.tick()
        self.assertFalse(self.manager.tick(self.control))
        self.assertEqual(connection.call_count,1)
        response.read.assert_not_called()
        self.assertFalse(self.manager.keys)
        for i in group['ids']:
            self.assertEqual(self.job(i)['status'],'failed')
            self.assertNotIn(args['apiKey'],json.dumps(self.job(i)))

    def test_recurring_success_after_restart_and_delivery(self):
        ident=self.start(workflow='persistent',interval=5,lanes=['file'],undated=True)
        self.tick()
        self.assertEqual(self.job(ident)['status'],'waiting')
        self.manager=runs.Manager()
        self.assertFalse(self.manager.tick(self.control))
        self.assertEqual(self.job(ident)['status'],'waiting')
        source=self.fixture.route('file',fixtures.URL)
        with self.control:
            self.control.execute('UPDATE runs SET due=0')
        with patch.object(intake,'fetch',side_effect=TimeoutError('temporary outage')):
            self.tick()
        self.tick()
        self.assertEqual(self.job(ident)['status'],'waiting')
        with self.control,self.db:
            self.control.execute('UPDATE runs SET due=0')
            self.db.execute('UPDATE sources SET due=0 WHERE id=?',(source,))
        with patch.object(intake,'fetch',return_value=(b'Example library notice',dict(media='text/plain',
                request_url=fixtures.URL,final_url=fixtures.URL,http_status=200,authentication='none'))):
            self.tick()
        self.tick()
        job=self.job(ident)
        self.assertEqual((job['status'],job['results']['deliveries'],job['pass']),('finished',1,3))
        self.assertTrue(any('temporary outage' in x['text'] for x in runs.console_log.page(self.control,ident)))

    def test_repeat_pause_and_stop(self):
        for flow in ('scheduled','continuous'):
            ident=self.start(workflow=flow,interval=1440)
            self.tick()
            self.assertGreater(self.job(ident)['due'],time.time()+86000)
            self.command('pause',id=ident,city=CITY)
            self.manager=runs.Manager()
            self.assertEqual(self.job(ident)['status'],'paused')
            self.command('resume',id=ident,city=CITY)
            self.tick()
            self.assertEqual(self.job(ident)['pass'],2)
            self.command('stop',id=ident,city=CITY)
            self.assertEqual(self.job(ident)['status'],'stopped')

    def test_complete_and_quick(self):
        for i in range(3):
            self.fixture.route('file',INDEX+str(i))
        def receive(row,hosts):
            return row['url'].encode(),dict(media='text/plain',final_url=row['url'],request_url=row['url'],
                                         http_status=200,authentication='none')
        with patch.object(intake,'fetch',receive):
            for flow,want in [('quick',1),('complete',2)]:
                ident=self.start(workflow=flow,documents=1,limit=1,undated=True,lanes=['file'])
                for _ in range(want+1):
                    self.tick()
                self.assertEqual(self.job(ident)['status'],'finished')
                self.assertEqual(self.job(ident)['results']['deliveries'],want)

    @patch.object(api_plan,'HTTPSConnection')
    def test_project_access_and_investigation_budget(self,connection):
        args=self.api_args()
        reply=connection.return_value.getresponse.return_value
        reply.status=200
        reply.read.return_value=b'{"data":[{"id":"gpt-5.4-nano"},{"id":"unknown"}]}'
        self.assertEqual(self.command('projectModels',apiKey=args['apiKey'])['models'],['gpt-5.4-nano'])
        args.update(cities=[CITY],availableCents=11)
        args['spec'].update(model='gpt-5.4-nano',investigator='gpt-5.4',budgetCents=10,workflow='complete',
                            broad=True,seed=INDEX)
        with self.assertRaisesRegex(ValueError,'spending limit'):
            self.command('start',**args)
        self.assertEqual(connection.call_count,1)
        args['spec']['budgetCents']=11
        ident=self.command('start',**args)['id']
        with patch.object(intake,'fetch',return_value=(b'<html><a href="/minutes">Minutes</a></html>',
                dict(media='text/html',request_url=INDEX,final_url=INDEX,http_status=200,authentication='none'))):
            self.tick()
        for model,answer in [('gpt-5.4-nano',dict(aliases=[],routes=[])),
                             ('gpt-5.4',dict(aliases=[],routes=[-1],lead='Check the minutes index'))]:
            msg=dict(type='output_text',text=json.dumps(answer))
            reply.read.return_value=json.dumps(dict(status='completed',model=model,
                output=[dict(type='message',content=[msg])],usage=dict(input_tokens=30,output_tokens=5))).encode()
            self.tick()
            self.assertEqual(json.loads(connection.return_value.request.call_args.kwargs['body'])['model'],model)
            if model=='gpt-5.4-nano':
                self.tick()
        self.assertEqual(connection.call_count,3)
        job=self.job(ident)
        self.assertEqual(job['input_tokens'],60)
        self.assertEqual(job['plan']['followup']['lead'],'Check the minutes index')
        self.assertEqual(L.get(self.db,'sources',job['plan']['routes'][0])['url'],'https://example.test/minutes')
        self.assertNotIn(args['apiKey'],str(runs.console_log.page(self.control)))
        self.assertFalse(self.manager.keys)

    def test_public_excerpt_consent_and_reauthorization(self):
        args=self.api_args()
        args.update(cities=[CITY],availableCents=6)
        args['spec'].update(workflow='complete',budgetCents=6,investigator='gpt-5.4-mini',
                            excerpt=True,topics=[],undated=True,lanes=['process'])
        with self.assertRaisesRegex(ValueError,'excerpt'):
            self.command('start',**args)
        args['allowExcerpt']=True
        item=self.fixture.route('file',fixtures.URL)
        self.fixture.poll(item,b'Library meeting and notice.','text/plain')
        ident=self.command('start',**args)['id']
        self.manager=runs.Manager()
        self.command('resume',id=ident,city=CITY,allowAPI=True,apiKey=args['apiKey'],availableCents=6)
        captured=[]
        def fake(spec,packet,key,usage):
            captured.append(packet)
            usage(10,5)
            return dict(aliases=[],routes=[],lead='Inspect original',tokens=15)
        with patch.object(api_plan,'plan',side_effect=fake):
            for _ in range(6):
                self.tick()
        self.assertEqual(len(captured),1)
        self.assertEqual(captured[0]['investigate']['public_excerpt']['text'],'Library meeting and notice.')
        self.assertEqual(self.job(ident)['status'],'finished')
        self.assertFalse(self.manager.keys)

    def test_terminal_launch_fixed_viewer(self):
        with patch('subprocess.run') as launch:
            self.command('terminal',command='arbitrary')
            self.assertEqual(launch.call_args.args[0],['/usr/bin/open','-a','Terminal',str(L.HERE/'Collection Terminal.command')])
        self.assertNotIn('secret',runs.console_log.clean('https://example.test/index?k=secret'))
        self.assertNotIn(chr(27),runs.console_log.clean(chr(27)+'[2J'))

    def test_live_budget(self):
        args=self.api_args()
        group=self.command('start',**args)
        a,b=group['ids']
        def fake(spec,packet,key,usage):
            # A request already authorized reserves 3 cents until its usage arrives.
            self.assertEqual(self.job(a)['budget']['held'],30000000)
            with self.assertRaisesRegex(ValueError,'below spent'):
                self.command('budget',batch=a,previous=6,cents=1)
            self.command('budget',batch=a,previous=6,cents=3)
            usage(1000,100)
            return dict(aliases=[],routes=[],tokens=1100)
        with patch.object(api_plan,'plan',side_effect=fake) as request:
            self.tick()
            self.tick()
            self.assertEqual(request.call_count,1)
        self.assertEqual(self.job(b)['status'],'paused')
        self.assertEqual(self.job(b)['budget']['left'],28800000)
        self.assertEqual(self.job(a)['spec']['budgetCents'],3)
        self.assertFalse(self.job(b)['steps'])
        with self.assertRaisesRegex(ValueError,'Budget changed'):
            self.command('budget',batch=a,previous=6,cents=20)
        self.command('budget',batch=a,previous=3,cents=10)
        self.command('resume',id=b,city=OTHER)
        with patch.object(api_plan,'plan',return_value=dict(routes=[],aliases=[],tokens=0)) as request:
            self.tick()
            self.tick()
            self.assertEqual(request.call_count,1)
        self.command('stop',batch=a)
        with self.assertRaisesRegex(ValueError,'editable'):
            self.command('budget',batch=a,previous=10,cents=100)

    def test_run_document_access(self):
        f=self.fixture
        file=f.route('file',fixtures.URL)
        original=fixtures.fixture()
        f.poll(file,original)
        ident=self.start(undated=True,lanes=['process'])
        self.tick()
        def get(**q):
            return fixtures.dashboard.history_files(self.db,self.control,dict(run=ident,**q))
        item=get()['files'][0]
        self.assertEqual(item['path'],L.get(self.db,'items',1)['path'])
        self.assertEqual(get(item=1),original)
        with self.assertRaises(ValueError):
            get(item=99)
        with self.db:
            self.db.execute("UPDATE items SET stage='held'")
        with self.assertRaises(ValueError):
            get(item=1)
        self.assertFalse(get()['files'][0]['path'])

    def test_codex_interrupt(self):
        client=codex_plan.Client(None,lambda:None)
        client.call=lambda name,p: {'thread':{'id':'ours'}} if name=='thread/start' else {'turn':{'id':'active'}}
        client.check=lambda:None
        calls=[]
        client.send=lambda method,args:calls.append((method,args))
        with patch.object(client,'read',side_effect=[ValueError('stop'),dict(method='turn/completed')]):
            with self.assertRaisesRegex(ValueError,'stop'):
                client.turn('/tmp',MODEL,{})
        self.assertEqual(calls,[('turn/interrupt',{'threadId':'ours','turnId':'active'})])

if __name__=='__main__':
    unittest.main()
