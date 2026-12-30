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
    def test_local_cutoff_is_precise_and_preserves_legacy_midnight(self):
        from datetime import datetime
        class Clock(datetime):
            @classmethod
            def now(cls,zone):
                return cls(2026,12,23,10,0,tzinfo=zone)
        with patch.object(api_plan,'datetime',Clock):
            self.assertTrue(api_plan.cutoff_reached('2026-12-23'))
            self.assertTrue(api_plan.cutoff_reached('2026-12-23T10:00'))
            self.assertFalse(api_plan.cutoff_reached('2026-12-23T10:01'))
            self.assertFalse(api_plan.cutoff_reached(''))
            for invalid in ('2026-12-23T25:01','2026-12-23T10:01Z',None):
                with self.assertRaises(ValueError):
                    api_plan.cutoff_reached(invalid)

    def test_previous_paid_revision_is_excluded_before_claim(self):
        import sqlite3
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript('''
                CREATE TABLE items(id,revision);
                CREATE TABLE field_work(item);
                CREATE TABLE verification_jobs(id,item,revision,status);
                CREATE TABLE verification_calls(job);
                INSERT INTO items VALUES(1,2),(2,2),(3,2),(4,2),(5,2);
                INSERT INTO verification_jobs VALUES(11,1,2,'held'),(12,2,1,'held'),
                    (13,3,1,'queued'),(14,4,2,'interrupted');
                INSERT INTO verification_calls VALUES(11),(12);
                INSERT INTO field_work VALUES(5);
            ''')
            self.assertEqual(runs.claimed_reviews(db,db),{('classify',i) for i in (1,3,5)})


    def test_build_defers_only_searchable_topic_backfills(self):
        s=dict(agentReview=True,finishSaved=True,lanes=['file','classify'])
        meta=dict(document_type='budget',catalog_date='2025',publisher_title='Budget')
        row=dict(text_pages=1)
        self.assertTrue(scope.defer_topics(s,row,meta))
        for change in (dict(history='prior'),dict(lanes=['process','classify']),dict(topics=['budget'])):
            self.assertFalse(scope.defer_topics(dict(s,**change),row,meta))
        self.assertFalse(scope.defer_topics(s,dict(text_pages=0),meta))
        self.assertFalse(scope.defer_topics(s,row,dict(meta,document_type='unknown')))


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

    def test_empty_preview_reports_only_matching_future_checks(self):
        now=int(time.time())
        with self.db:
            for n,(kind,year) in enumerate([('register',2021),('register',2025),('file',2021),('file',2025)]):
                url=INDEX+str(n)
                sid=L.add_source(self.db,OTHER,kind,url,'Minutes',[],[year],'register',{},['example.test'])
                self.db.execute('UPDATE sources SET due=? WHERE id=?',(now+600+n,sid))
                if n==3:
                    L.insert_item(self.db,'test-sha','file','application/pdf',1,
                        [dict(municipality=OTHER,url=url,year_cues=[2021])],'downloaded','process','monitor','')
        spec=dict(lanes=['register','file','process'],mode='new',start=2023,end=2026)
        def preview(**changes):
            return self.command('preview',cities=[OTHER],spec=dict(spec,**changes))['rows'][0]
        row=preview()
        self.assertEqual(row['skip'],'No matching work')
        self.assertEqual(row['exclusions'],dict(links=dict(year=1,known=1),saved=dict(year=1),
                         indexes=dict(filters=1,scheduled=1),nextCheck=now+601))
        self.assertNotIn('nextCheck',preview(lanes=['file'])['exclusions'])
        self.assertFalse(preview(start=2020)['skip'])
        self.assertIsNone(preview(mode='refresh')['exclusions'])

    def test_serper_account_only(self):
        web=runs.web_discovery
        with patch.object(web,'key',return_value='fixture'),patch.object(web,'build_opener') as build:
            response=build.return_value.open.return_value.__enter__.return_value
            for value in (0,1234):
                response.read.return_value=L.encode(dict(balance=value,rateLimit=50,credits=1))
                result=self.command('searchBalance',provider='serper')
                self.assertEqual(result['credits'],value)
                self.assertNotIn('fixture',L.encode(result))
                req=build.return_value.open.call_args.args[0]
                self.assertEqual((req.get_method(),req.full_url),('GET','https://google.serper.dev/account'))
            for data in (b'{}',b'{"balance":true}',b'{"credits":1}',b'not JSON',b'{"balance":-1}'):
                response.read.return_value=data
                with self.assertRaises(ValueError):
                    self.command('searchBalance',provider='serper')
            build.return_value.open.side_effect=TimeoutError('fixture')
            with self.assertRaisesRegex(ValueError,'balance unavailable'):
                self.command('searchBalance',provider='serper')
        with patch.object(web,'key',side_effect=ValueError),patch.object(web,'build_opener') as build:
            self.assertEqual(self.command('searchBalance',provider='serper'),dict(ready=False))
            build.assert_not_called()

    def test_serper_setup_checks_before_saving(self):
        web=runs.web_discovery
        path=self.fixture.root/'.config/municipal-research/serper.key'
        with patch.object(Path,'home',return_value=self.fixture.root),patch.object(
                web,'serper_balance',side_effect=[ValueError('invalid'),0,15,15]),patch.dict(web.os.environ,{'SERPER_API_KEY':''}):
            with self.assertRaises(ValueError):
                self.command('searchKey',provider='serper',value='invalid-token')
            self.assertFalse(path.exists())
            result=self.command('searchKey',provider='serper',value='test-only-token')
            self.assertEqual(result['credits'],0)
            self.assertNotIn('test-only-token',L.encode(result))
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(self.command('searchBalance',provider='serper')['credits'],15)
            with self.assertRaises(FileExistsError):
                self.command('searchKey',provider='serper',value='different-token')
            self.assertEqual(path.read_text(),'test-only-token')

    def test_opinion_progress_separates_rounds_and_prices_cached_tokens(self):
        progress=runs.run_costs.opinion_progress
        db=self.control
        self.assertIsNone(progress(db))
        model='codex:gpt-6.2-sol'
        with db:
            db.executemany("""INSERT INTO verification_jobs(id,batch,item,comparison,status,updated,units,model)
                            VALUES(?,?,?,?,?,?,?,?)""",[
                (1,1,80,'previous','agreement',90,1,model),
                (2,2,80,'selected','differences',120,1,model),
                (3,2,81,'next','working',140,3,model),
                (4,2,82,'last','queued',100,1,model),
                (5,5,83,None,'working',150,1,model)])
            db.executemany("INSERT INTO verification_calls VALUES(?,?,?,?,?)",[
                (1,'a',80,500,50),(2,'a',100,1000,200),(3,'b',120,200,100),(3,'c',140,None,None)])
            for j,step,i,o,c in [(1,'a',500,50,0),(2,'a',1000,200,400),(3,'b',200,100,100)]:
                receipt=dict(model=model,input_tokens=i,output_tokens=o,cachedInputTokens=c)
                db.execute('INSERT INTO section_reviews VALUES(?,?,?,?,?)',(j,step,'hash','{}',L.encode(receipt)))
        r=progress(db)
        self.assertEqual((r['batch'],r['total'],r['returned'],r['item'],r['queued']),(2,3,1,81,1))
        self.assertEqual(r['estimatedFinish'],200) # Two sections at 20 seconds each, three remaining.
        self.assertEqual((r['sectionsSaved'],r['sections'],r['stepStarted']),(2,5,140))
        self.assertEqual(r['creditUnits'],700*5000+500*250+300*25000)
        self.assertIsNone(r['usd'])
        self.assertEqual(r['unknown'],1)
        self.assertTrue(r['awaiting'])
        with db:
            db.execute("UPDATE verification_jobs SET status='interrupted',updated=147 WHERE id IN (3,4)")
            db.execute("UPDATE section_reviews SET receipt='invalid' WHERE job=3")
        r=progress(db)
        self.assertEqual((r['failed'],r['returned'],r['finishedAt'],r['unknown']),(2,1,147,2))
        self.assertFalse(r['awaiting'])
        self.assertIsNone(r['estimatedFinish'])
        self.assertEqual(r['creditUnits'],600*5000+400*250+200*25000)
        self.assertIsNone(r['stepStarted'])

    def selected_queue(self,count):
        with self.control:
            self.control.execute('CREATE TABLE selected_review_jobs(job INTEGER PRIMARY KEY,authorized REAL,archive INTEGER)')
            for ident in range(1,count+1):
                self.control.execute("""INSERT INTO verification_jobs(id,batch,item,comparison,status,updated,model,effort)
                    VALUES(?,1,?,'fixture','queued',100,'codex:gpt-6.3-astra','high')""",(ident,ident))
                self.control.execute('INSERT INTO selected_review_jobs VALUES(?,100,1)',(ident,))

    def test_selected_reviews_limit_to_five_and_isolate_document_timeout(self):
        import selected_review
        self.selected_queue(12)
        verifier=self.manager.verifier
        ready=threading.Event()
        first_group=threading.Barrier(5,action=ready.set)
        release=threading.Event()
        lock=threading.Lock()
        running=set()
        seen=[]
        peak=0

        def review(db,control,job):
            nonlocal peak
            ident=job['id']
            with lock:
                running.add(ident)
                seen.append(ident)
                peak=max(peak,len(running))
            try:
                with control:
                    control.execute("INSERT INTO verification_calls VALUES(?,'first',100,NULL,NULL)",(ident,))
                if ident<=5:
                    first_group.wait(10)
                    release.wait(10)
                if ident==2:
                    raise TimeoutError('unconfirmed turn')
                with control:
                    control.execute("UPDATE verification_calls SET inputs=10,outputs=5 WHERE job=?",(ident,))
                return 'agreement','Automatically archived'
            finally:
                with lock:
                    running.remove(ident)

        with patch.object(selected_review,'run',side_effect=review):
            worker=threading.Thread(target=verifier.work,args=(1,None,None))
            worker.start()
            try:
                self.assertTrue(ready.wait(10))
                self.assertEqual(len(seen),5)
                progress=runs.run_costs.opinion_progress(self.control)
                self.assertEqual((progress['activeCount'],progress['queued']),(5,7))
                self.assertEqual(progress['awaitingCount'],5)
            finally:
                release.set()
                worker.join(20)
        self.assertFalse(worker.is_alive())
        self.assertEqual(peak,5)
        self.assertEqual(sorted(seen),list(range(1,13)))
        self.assertEqual(self.control.execute("SELECT count(*) FROM verification_jobs WHERE status='agreement'").fetchone()[0],11)
        self.assertEqual(tuple(self.control.execute("SELECT status FROM verification_jobs WHERE id=2").fetchone()),('needs review',))
        self.assertIsNone(self.control.execute("SELECT inputs FROM verification_calls WHERE job=2").fetchone()[0])

    def test_selected_reviews_stop_new_turns_after_shared_access_failure(self):
        import selected_review
        self.selected_queue(10)
        verifier=self.manager.verifier
        first_group=threading.Barrier(5)
        seen=[]
        lock=threading.Lock()

        def review(db,control,job):
            with lock:
                seen.append(job['id'])
            first_group.wait(10)
            if job['id']==1:
                raise codex_plan.AccessUnavailable('Sign in again')
            self.assertTrue(verifier.cancel.wait(10))
            L.running()

        with patch.object(selected_review,'run',side_effect=review):
            verifier.work(1,None,None)
        self.assertEqual(sorted(seen),list(range(1,6)))
        self.assertEqual(self.control.execute("SELECT count(*) FROM verification_jobs WHERE status='interrupted'").fetchone()[0],9)
        self.assertEqual(self.control.execute("SELECT count(*) FROM verification_jobs WHERE status='working' OR status='queued'").fetchone()[0],0)
        self.assertEqual(self.control.execute("SELECT count(*) FROM verification_calls").fetchone()[0],0)

    def test_selected_reviews_pause_saves_submitted_turns_without_starting_queued_documents(self):
        import selected_review
        self.selected_queue(8)
        verifier=self.manager.verifier
        ready=threading.Event()
        submitted=threading.Barrier(5,action=ready.set)

        def review(db,control,job):
            with control:
                control.execute("INSERT INTO verification_calls VALUES(?,'first',100,NULL,NULL)",(job['id'],))
            submitted.wait(10)
            self.assertTrue(verifier.cancel.wait(10))
            # The model turn is already submitted and its reply may still arrive.
            with control:
                control.execute("UPDATE verification_calls SET inputs=10,outputs=5 WHERE job=?",(job['id'],))
            L.running()

        with patch.object(selected_review,'run',side_effect=review):
            worker=threading.Thread(target=verifier.work,args=(1,None,None))
            worker.start()
            try:
                self.assertTrue(ready.wait(10))
            finally:
                verifier.cancel.set()
                worker.join(20)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.control.execute("SELECT count(*) FROM verification_calls WHERE outputs=5").fetchone()[0],5)
        self.assertEqual(self.control.execute("SELECT count(*) FROM verification_jobs WHERE status='interrupted'").fetchone()[0],8)
        self.assertEqual(self.control.execute("SELECT count(*) FROM verification_calls WHERE job>5").fetchone()[0],0)

    def test_opinion_progress_first_call_and_api_finish(self):
        db=self.control
        with db:
            db.execute("""INSERT INTO verification_jobs(id,batch,item,comparison,status,updated,units,model)
                        VALUES(1,1,80,'one','working',100,1,'gpt-5.4-mini')""")
            db.execute("INSERT INTO verification_calls VALUES(1,'a',100,NULL,NULL)")
        r=runs.run_costs.opinion_progress(db)
        self.assertIsNone(r['estimatedFinish'])
        self.assertIsNone(r['usd'])
        with db:
            db.execute("UPDATE verification_calls SET inputs=1000,outputs=200")
            db.execute("UPDATE verification_jobs SET status='uncertain',updated=123")
        r=runs.run_costs.opinion_progress(db)
        self.assertEqual((r['returned'],r['failed'],r['finishedAt']),(1,0,123))
        self.assertIsNone(r['creditUnits'])
        a,b,_=api_plan.RATES['gpt-5.4-mini']
        self.assertEqual(r['usd'],round(a*1e6+b*2e5))

    def test_usage_reuses_visible_documents_and_includes_hidden_costs(self):
        first,second=self.start(),self.start(OTHER)
        with self.control:
            self.control.executemany("""INSERT INTO field_work(item,run,revision,sha,status,spent,calls)
                VALUES(?,?,0,'missing','failed',?,1)""",[(91,first,100),(92,second,200)])
        costs=runs.run_costs
        expected=costs.reported(self.control)
        visible=costs.breakdown(self.control,first,{'fieldReview':True},{},(0,0,0,0))
        with patch.object(costs,'breakdown',wraps=costs.breakdown) as prices:
            actual=costs.reported(self.control,documents={first:visible['documents']})
        self.assertEqual(actual,expected)
        self.assertEqual(actual['usd'],300)
        self.assertEqual(actual['unknown'],2)
        self.assertEqual([c.args[1] for c in prices.call_args_list],[second])

    def test_scope_queries_respect_run_and_selected_members(self):
        first,second=self.start(),self.start(OTHER)
        with self.control:
            self.control.executemany("""INSERT INTO field_work(item,run,revision,sha,status,message)
                VALUES(?,?,0,'test',?,?)""",[(10,first,'outside',''),(11,first,'unchanged',''),
                  (12,second,'held','Verified year outside selected scope'),
                  (13,second,'held',runs.fields.UNCHANGED[0])])
        for query,one,two in ((runs.fields.skipped_ids,10,12),(runs.fields.unchanged_ids,11,13)):
            self.assertEqual(query(self.control),{one,two})
            self.assertEqual(query(self.control,first),{one})
            self.assertEqual(query(self.control,members='[12,13]'),{two})
            self.assertEqual(query(self.control,members='[]'),set())

    def test_mixed_run_costs_and_missing_usage(self):
        record=runs.run_costs.breakdown
        model='gpt-6.2-sol'
        spec=dict(model=model,webProvider='serper')
        usage=dict(inputTokens=1000,outputTokens=500,cachedInputTokens=600)
        i=self.start()
        with self.control:
            for status in ('skipped','ok'):
                runs.log(self.control,{'id':i,'pass':1},'web',0,'serper',status,dict(searchCredits=3))
        report=record(self.control,i,spec,dict(codexUsage=usage),(900,700,0,0))
        self.assertEqual((report['total']['usd'],report['reserved']),(900,700))
        self.assertEqual(report['total']['serper'],3)
        self.assertEqual(report['total']['creditUnits'],400*5000+600*250+500*25000)
        self.assertEqual(report['total']['equivalent'],400*2000+600*100+500*10000)
        self.assertFalse(report['total']['unknown'])
        old=record(self.control,i,spec,dict(tokens=152),(0,0,0,0))
        self.assertEqual(old['total']['unpriced'],152)
        self.assertTrue(old['total']['unknown'])
        self.assertNotIn('creditUnits',old['total'])

    def test_manual_storage_does_not_own_scheduler(self):
        other=self.start(OTHER,lanes=['file'])
        def store(ledger,body,**kwargs):
            with L.worker_write(ledger):
                ledger.execute('BEGIN IMMEDIATE')
                self.assertFalse(self.manager.lock.locked())
                self.assertTrue(self.manager.review_lock.locked())
                self.tick()
                self.assertEqual(self.job(other)['status'],'finished')
            return dict(ok=True)
        with patch.object(runs.merge_queue,'decide',store):
            self.assertTrue(self.command('mergeDecision',item=99,decision='merge')['ok'])

    def test_busy_search_releases_worker_for_unrelated_work(self):
        with patch.object(runs.web_discovery,'key',return_value='fixture'),patch.object(
                runs.web_discovery,'search',return_value=[]) as search:
            spec=dict(city=CITY,webProvider='brave',webQuery='library',lanes=['file'])
            run=self.command('start',spec=spec,allowSearch='brave')['id']
            other=self.start(OTHER,lanes=['file'])
            self.manager.slots[-1]='web'
            self.tick()
            self.assertIn('Waiting for paid web search',self.job(run)['message'])
            self.tick()
            self.assertEqual(self.job(other)['status'],'finished')
            search.assert_not_called()
            self.manager.slots.pop(-1)
            self.tick()
            search.assert_called_once()

    def test_brave_estimate_and_explicit_search(self):
        def check(**values):
            return self.command('searchBalance',provider='brave',**values)
        spec=dict(city=CITY,webProvider='brave',webQuery='library',lanes=['file'])
        with patch.object(runs.web_discovery,'key',return_value='fixture'),patch.object(
                runs.web_discovery,'search',return_value=[]) as search:
            self.assertNotIn('milliUSD',check())
            for value in (False,-1,1.25,'10'):
                with self.assertRaises(ValueError):
                    check(milliUSD=value)
            self.assertEqual(check(milliUSD=1000)['milliUSD'],1000)
            self.command('preview',spec=spec)
            with self.assertRaisesRegex(ValueError,'Confirm the external'):
                self.command('start',spec=spec)
            search.assert_not_called()
            run=self.command('start',spec=spec,allowSearch='brave')['id']
            self.tick()
            search.assert_called_once()
            self.assertEqual(check()['milliUSD'],995)
            self.assertEqual(self.job(run)['charges']['total']['webUSD'],5000000)
            with self.control:
                for provider,status in [('serper','ok'),('brave','skipped'),('brave','error')]:
                    runs.log(self.control,{'id':run,'pass':1},'web',0,provider,status,{})
            self.manager=runs.Manager()
            result=check()
            self.assertEqual((result['milliUSD'],result['calls'],result['unknown']),(995,1,1))
            self.assertEqual(check(milliUSD=0)['calls'],0)
            self.assertEqual(check()['milliUSD'],0)

    def test_delete_and_restore_results_only(self):
        first=self.start()
        second=self.start(OTHER)
        self.command('stop',id=first,city=CITY)
        self.command('pause',id=second,city=OTHER)
        for ids in ([first,second],[first,first],[],[False],[999999]):
            with self.assertRaises(ValueError):
                self.command('deleteResults',ids=ids)
        self.assertFalse(runs.activity(self.control)['deletedResults'])
        self.command('stop',id=second,city=OTHER)
        with self.control:
            self.control.execute('INSERT INTO api_usage VALUES(?,?,?)',(first,120,20))
            runs.log(self.control,dict(id=first,**{'pass':1}),'register',11,'Example','ok',dict(added=4))
        before=runs.activity(self.control)
        self.assertEqual(self.command('deleteResults',ids=[first,second])['changed'],2)
        after=runs.activity(self.control)
        self.assertEqual(after['runs'],[])
        self.assertEqual({x['id'] for x in after['deletedResults']},{first,second})
        self.assertEqual(after['usage'],before['usage'])
        self.assertEqual(self.job(first)['results']['links'],4)
        self.command('restoreResults',ids=[first,second])
        self.assertEqual(runs.activity(self.control)['runs'],before['runs'])
        self.assertFalse(runs.activity(self.control)['deletedResults'])

    def test_delete_current_work_keeps_completed_results_and_checks_selection(self):
        group=self.file_pair()
        a,b=group['ids']
        self.command('pause',batch=group['batch'])
        delete=dict(batch=group['batch'],targets={str(a):'paused',str(b):'paused'},confirm=True)
        with self.assertRaisesRegex(ValueError,'Confirm'):
            self.command('deleteWork',**dict(delete,confirm=False))
        self.command('resume',id=b,city=OTHER)
        with self.assertRaisesRegex(ValueError,'changed'):
            self.command('deleteWork',**delete)
        self.assertEqual(self.job(a)['status'],'paused')
        self.assertFalse(runs.activity(self.control)['deletedResults'])
        self.command('stop',id=b,city=OTHER)
        self.command('deleteWork',batch=group['batch'],targets={str(a):'paused'},confirm=True)
        state=runs.activity(self.control)
        self.assertEqual([j['id'] for j in state['runs']],[b])
        self.assertEqual([j['id'] for j in state['deletedResults']],[a])
        self.assertEqual(self.job(a)['status'],'stopped')
        self.command('restoreResults',ids=[a])
        self.assertEqual(self.job(a)['status'],'stopped')
        self.assertFalse(runs.activity(self.control)['active'])

    def test_delete_running_work_waits_for_acknowledgment(self):
        group=self.file_pair()
        a,b=group['ids']
        self.command('pause',id=b,city=OTHER)
        entered,release=threading.Event(),threading.Event()
        def fetch(row,hosts):
            entered.set()
            release.wait(6)
            L.running()
            raise AssertionError('The deleted run should have been cancelled')
        with patch.object(intake,'fetch',fetch):
            self.start_workers()
            try:
                self.assertTrue(entered.wait(4))
                self.command('deleteWork',id=a,city=CITY,confirm=True,targets={str(a):'active'})
                self.assertEqual(self.job(a)['status'],'stopping')
                self.assertFalse(runs.activity(self.control)['deletedResults'])
            finally:
                release.set()
            self.wait_for(lambda:self.job(a)['status']=='stopped')
        self.assertEqual(self.job(a)['steps'][0]['status'],'interrupted')
        self.assertEqual(self.job(b)['status'],'paused')
        self.assertEqual([j['id'] for j in runs.activity(self.control)['deletedResults']],[a])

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

    def wait_for(self,predicate):
        until=time.monotonic()+6
        while time.monotonic()<until:
            if predicate():
                return
            time.sleep(.03)
        self.fail('Timed out waiting for workers: '+str([tuple(r) for r in self.control.execute(
            "SELECT city,status,message FROM runs")]))

    def start_workers(self):
        self.manager.start()
        def shutdown():
            self.manager.shutdown()
            self.assertFalse(any(t.is_alive() for t in self.manager.threads))
        self.addCleanup(shutdown)

    def file_pair(self):
        with self.db:
            for code,city in enumerate([CITY,OTHER]):
                host=f'publisher-{code}.test'
                self.db.execute('UPDATE authorities SET hosts=? WHERE city=?',(L.encode([host]),city))
                L.add_source(self.db,city,'file',f'https://{host}/minutes.txt','Minutes',[],['2025'],
                             'fixture',{},[host])
        return self.command('start',cities=[CITY,OTHER],spec=dict(lanes=['file'],workflow='complete'))

    def test_downloads_commit_while_collection_snapshot_is_open(self):
        ids=self.file_pair()['ids']
        entered=threading.Event()
        release=threading.Event()
        def fetch(row,hosts):
            entered.set()
            self.assertTrue(release.wait(8))
            return row['url'].encode(),dict(final_url=row['url'],media='text/plain')
        with patch.object(intake,'fetch',side_effect=fetch) as requests:
            self.start_workers()
            try:
                self.assertTrue(entered.wait(4))
                self.db.execute('BEGIN')
                self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],0)
                release.set()
                self.wait_for(lambda:self.control.execute(
                    "SELECT count(*) FROM steps WHERE lane='file' AND status='ok'").fetchone()[0]==2)
                self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],0)
            finally:
                release.set()
                self.db.rollback()
            self.wait_for(lambda:all(self.job(i)['status']=='finished' for i in ids))
        self.assertEqual(requests.call_count,2)
        self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],2)
        self.assertFalse(self.db.execute('SELECT 1 FROM issues').fetchone())

    def test_register_receipt_survives_multiple_history_timeouts(self):
        source=self.fixture.route('register',INDEX)
        run=self.start(lanes=['register'],workflow='complete')
        self.control.execute('PRAGMA busy_timeout=10')
        work=runs.collect.do_work
        attempts=[]
        with closing(runs.database()) as writer:
            def block_history(*args,**kwargs):
                result=work(*args,**kwargs)
                writer.execute('BEGIN IMMEDIATE')
                return result
            def trace(sql):
                if writer.in_transaction and sql.startswith('BEGIN'):
                    attempts.append(sql)
                    if len(attempts)==3:
                        writer.rollback()
            self.control.set_trace_callback(trace)
            try:
                with patch.object(intake,'fetch',return_value=(DATA,dict(final_url=INDEX,media='text/html'))) as fetch, \
                        patch.object(runs.collect,'do_work',side_effect=block_history):
                    self.tick()
                    fetch.assert_called_once()
            finally:
                self.control.set_trace_callback(None)
        self.assertEqual(len(attempts),3)
        step=self.job(run)['steps'][0]
        self.assertEqual(step['status'],'ok')
        saved=self.db.execute("SELECT info FROM events WHERE entity='source' AND ref=? AND action='checked'",
                              (source,)).fetchall()
        self.assertEqual(len(saved),1)
        self.assertEqual(json.loads(step['detail']),dict(source=source,**json.loads(saved[0][0])['outcome']))

    def test_busy_process_receipt_does_not_repeat_extraction(self):
        self.fixture.poll(self.fixture.route('file',fixtures.URL),fixtures.fixture())
        run=self.start(lanes=['process'],workflow='complete',undated=True)
        self.control.execute('PRAGMA busy_timeout=10')
        work=runs.collect.do_work
        with closing(runs.database()) as writer:
            def block_after_commit(*args,**kwargs):
                result=work(*args,**kwargs)
                writer.execute('BEGIN IMMEDIATE')
                return result
            attempts=[]
            def trace(sql):
                if writer.in_transaction and sql.startswith('BEGIN'):
                    attempts.append(sql)
                    if len(attempts)==2:
                        writer.rollback()
            self.control.set_trace_callback(trace)
            try:
                with patch.object(runs.collect,'do_work',side_effect=block_after_commit) as calls:
                    self.tick()
                    calls.assert_called_once()
            finally:
                self.control.set_trace_callback(None)
        self.assertEqual(len(attempts),2)
        self.assertEqual(self.job(run)['steps'][0]['status'],'ok')
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE action='extracted'").fetchone()[0],1)

    def test_parallel_download_stop_isolated_and_cli_exclusion(self):
        group=self.file_pair()
        a,b=group['ids']
        entered=[threading.Event(),threading.Event()]
        release=threading.Event()
        def fetch(row,hosts):
            self.assertEqual(row['city'],CITY if L.run_id.get()==a else OTHER)
            entered[row['city']==OTHER].set()
            if row['city']==CITY:
                L.cancelled.get().wait(6)
                L.running()
                raise AssertionError('City was not stopped')
            self.assertTrue(release.wait(6))
            L.running()
            return b'Council meeting. Vote on item 2.',dict(final_url=row['url'],media='text/plain')
        with patch.object(intake,'fetch',fetch):
            self.start_workers()
            try:
                self.assertTrue(all(e.wait(4) for e in entered))
                self.assertEqual(runs.activity(self.control)['groups'][0]['running'],2)
                with self.assertRaisesRegex(ValueError,'Another operation'):
                    with L.exclusive('.worker.lock'):
                        pass
                self.command('stop',id=a,city=CITY)
                self.wait_for(lambda:self.job(a)['status']=='stopped')
                self.assertEqual(self.job(b)['status'],'running')
            finally:
                release.set()
            self.wait_for(lambda:self.job(b)['status']=='finished')
        self.assertEqual(self.job(b)['results']['deliveries'],1)
        self.assertEqual(self.job(a)['steps'][0]['status'],'interrupted')
        self.assertFalse(self.db.execute('SELECT 1 FROM issues').fetchone())

    def test_progress_resets_on_resume_and_terminal_is_scoped(self):
        previous=self.start()
        self.command('stop',id=previous,city=CITY)
        a,b=self.file_pair()['ids']
        def step(run,lane,status,detail):
            with self.control:
                return runs.log(self.control,self.job(run),lane,42,'fixture',status,detail)
        step(a,'register','ok',dict(added=99))
        self.command('pause',batch=a)
        self.command('resume',batch=a)
        step(a,'register','ok',dict(added=7))
        step(b,'file','ok',dict(item=1,step='done'))
        step(a,'file','ok',dict(same_bytes=3))
        step(a,'process','ok',dict(candidate='example'))
        step(b,'register','error',dict(error='404'))
        with self.control:
            runs.set_state(self.control,b,'running','Working')
        step(b,'file','active',{})
        stats=runs.activity(self.control)['groups'][0]['progress']
        self.assertTrue(stats['resumed'])
        self.assertEqual((stats['completed'],stats['errors'],stats['links'],stats['files']),(4,1,7,1))
        self.assertEqual((stats['matched'],stats['duplicates'],stats['processed'],stats['stored']),(1,1,1,0))
        self.assertEqual([row['run'] for row in stats['live']],[b])
        lines=runs.console_log.page(self.control,batch=a)
        self.assertTrue(lines)
        self.assertFalse(any(f'#{previous} ' in r['text'] for r in lines))
        self.assertEqual(runs.console_log.page(self.control,batch=a,after=lines[-2]['id']),lines[-1:])
        self.assertEqual(runs.console_log.page(self.control,batch=a,before=lines[1]['id']),lines[:1])

    def test_busy_host_yields_slot_to_next_city(self):
        third='Third Borough'
        with self.db:
            self.db.execute('INSERT INTO authorities VALUES(?,?,?,?,?,?,?,?)',
                            (third,3,'','https://third.test','["third.test"]','{}',0,0))
            for n,city in enumerate((CITY,OTHER,third)):
                host='third.test' if city==third else 'example.test'
                L.add_source(self.db,city,'file',f'https://{host}/{n}.txt','Minutes',[],['2025'],
                             'fixture',{},[host])
        self.command('workers',workers=2)
        group=self.command('start',cities=[CITY,OTHER,third],spec=dict(lanes=['file']))
        entered=set()
        def wait_for_pause(row,hosts):
            entered.add(row['city'])
            L.cancelled.get().wait(5)
            L.running()
        with patch.object(intake,'fetch',wait_for_pause):
            self.start_workers()
            self.wait_for(lambda:third in entered and len(entered)==2)
            waiting=next(i for i in group['ids'] if self.job(i)['city'] not in entered)
            self.assertEqual(self.job(waiting)['status'],'queued')
            self.assertEqual(self.job(waiting)['steps'],[])
            self.command('pause',batch=group['batch'])
            self.wait_for(lambda:all(self.job(i)['status']=='paused' for i in group['ids']))
            self.assertFalse(self.manager.deferred or self.manager.slots)

    def test_concurrent_identical_files_preserve_provenance(self):
        group=self.file_pair()
        both=threading.Barrier(2,timeout=4)
        def fetch(row,hosts):
            both.wait()
            return b'Same official attachment for multiple cities',dict(final_url=row['url'],media='text/plain')
        with patch.object(intake,'fetch',fetch):
            self.start_workers()
            self.wait_for(lambda:all(self.job(i)['status']=='finished' for i in group['ids']))
        self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],1)
        self.assertEqual({r[0] for r in self.db.execute('SELECT city FROM links')},{CITY,OTHER})
        self.assertEqual(sum(self.job(i)['results']['duplicates'] for i in group['ids']),1)

    def test_fifty_live_classification_slots(self):
        for setting in ('workers','classificationLimit'):
            self.command(setting,**{setting:50})
            self.assertEqual(runs.worker_limit(self.control,setting),50)
            with self.assertRaises(ValueError):
                self.command(setting,**{setting:51})
        self.manager.slots.update(dict.fromkeys(range(49),'field-classify'))
        try:
            self.assertFalse(self.manager.waiting_for(self.control,'field-classify'))
            self.command('classificationLimit',classificationLimit=4)
            self.assertTrue(self.manager.waiting_for(self.control,'field-classify'))
            self.assertEqual(len(self.manager.slots),49)
            self.command('classificationLimit',classificationLimit=50)
            self.manager.slots[49]='field-classify'
            self.assertTrue(self.manager.waiting_for(self.control,'field-classify'))
        finally:
            self.manager.slots.clear()

    def test_live_pool_limit_and_parallel_reservations(self):
        for invalid in [0,runs.MAX_WORKERS+1,True,'2',None]:
            with self.assertRaises(ValueError):
                self.command('workers',workers=invalid)
        self.command('workers',workers=1)
        self.manager=runs.Manager()
        self.assertEqual(runs.activity(self.control)['workers'],1)
        group=self.command('start',**self.api_args())
        a,b=group['ids']
        entered=[threading.Event(),threading.Event()]
        def plan(spec,packet,key,usage):
            entered[spec['city']==OTHER].set()
            L.cancelled.get().wait(6)
            L.running()
        with patch.object(api_plan,'plan',plan):
            self.start_workers()
            self.assertTrue(entered[0].wait(3))
            self.assertEqual(self.job(b)['status'],'queued')
            self.assertFalse(self.manager.tick(self.control))
            self.command('workers',workers=2)
            self.assertTrue(entered[1].wait(3))
            self.assertEqual(self.job(a)['budget']['held'],60000000)
            with self.assertRaisesRegex(ValueError,'below spent'):
                self.command('budget',batch=a,previous=6,cents=5)
            self.command('workers',workers=1)
            self.assertEqual(len(self.manager.cancels),2)
            self.command('pauseAll')
            self.wait_for(lambda:all(self.job(i)['status']=='paused' for i in (a,b)))
            self.assertFalse(self.manager.cancels)
            self.assertTrue(all(self.job(i)['resumeBlocked'] for i in (a,b)))

    def test_api_failure_preserves_user_paused_city(self):
        args=self.api_args()
        a,b=self.command('start',**args)['ids']
        self.command('pause',id=b,city=OTHER)
        with patch.object(api_plan,'plan',side_effect=api_plan.BatchError('Quota exhausted')):
            self.tick()
        self.assertEqual([self.job(i)['status'] for i in (a,b)],['failed','paused'])
        self.assertFalse(self.manager.keys)
        self.assertFalse(self.manager.tick(self.control))
        with self.assertRaisesRegex(ValueError,'Confirm API access'):
            self.command('resume',id=b,city=OTHER)
        self.command('resume',id=b,city=OTHER,apiKey=args['apiKey'],allowAPI=True,availableCents=6)
        self.assertEqual(self.job(b)['status'],'queued')

    def test_planning_schema_and_rejected_ids_are_request_local(self):
        packet=dict(registers=[dict(id=-i,title='a'*360) for i in range(1,81)],topics=[],investigate={})
        raw,sent=api_plan.payload(packet,'low')
        routes=json.loads(raw)['text']['format']['schema']['properties']['routes']
        self.assertLessEqual(len(raw),24000)
        self.assertLess(len(sent['registers']),80)
        self.assertEqual(routes['items']['enum'],[r['id'] for r in sent['registers']])
        self.assertNotIn('enum',codex_plan.SHAPE['properties']['routes']['items'])
        answer=dict(aliases=[],lead='Test',routes=[1,-2,82])
        result=dict(status='completed',model=api_plan.MODEL,usage=dict(input_tokens=15,output_tokens=20),
                    output=[dict(type='message',content=[dict(type='output_text',text=json.dumps(answer))])])
        plan=api_plan.parse_plan(dict(model=api_plan.MODEL),sent,result)
        self.assertEqual(plan['routes'],[-2])
        self.assertEqual(plan['ignored_routes'],[1,82])
        self.assertEqual(json.loads(result['output'][0]['content'][0]['text']),answer)

    def test_local_plan_error_leaves_unrelated_city_queued(self):
        a,b=self.command('start',**self.api_args())['ids']
        with patch.object(api_plan,'plan',side_effect=ValueError('Invalid Codex search phrases')):
            self.tick()
        self.assertEqual([self.job(i)['status'] for i in (a,b)],['failed','queued'])
        self.assertIn(b,self.manager.keys)
        self.assertFalse(self.job(a)['restorable'])

    def test_legacy_navigation_receipt_never_rebinds_a_changed_source(self):
        args=self.api_args()
        args.update(cities=[CITY],availableCents=13)
        args['spec'].update(investigator='gpt-5.4',workflow='complete')
        a=self.command('start',**args)['id']
        s=self.job(a)['spec']
        packet=dict(city=CITY,topics=[],investigate={},registers=[dict(id=-1,path='/original')])
        raw,_=api_plan.payload(packet,s['effort'],s['investigator'],legacy=True)
        answer=dict(aliases=[],routes=[-1,1],lead='Fixture')
        result=dict(status='completed',model=s['investigator'],usage=dict(input_tokens=20,output_tokens=10),
                    output=[dict(type='message',content=[dict(type='output_text',text=json.dumps(answer))])])
        self.command('pause',id=a,city=CITY)
        with self.control:
            plan=dict(aliases=[],routes=[],investigate_now=True)
            self.control.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(plan),a))
            step=runs.log(self.control,self.job(a),'investigate',None,'API','active',
                          dict(packet=packet,effort=s['effort'],model=s['investigator']))
            runs.console_log.record(self.control,a,'API input',json.loads(raw))
            runs.console_log.record(self.control,a,'API output',result)
            self.control.execute("INSERT INTO extra_usage VALUES(?,?,?)",(a,20,10))
            self.control.execute("UPDATE steps SET status='interrupted' WHERE id=?",(step,))
        self.assertTrue(self.job(a)['recoverable'])
        self.manager=runs.Manager()
        self.command('resume',id=a,city=CITY)
        changed=dict(packet,registers=[dict(id=-1,path='/different')])
        with patch.object(runs,'investigation',return_value=(changed,{})), patch.object(api_plan,'plan') as request:
            self.tick()
            request.assert_not_called()
        saved=self.job(a)['plan']['followup']
        self.assertEqual(saved['routes'],[])
        self.assertEqual(saved['ignored_routes'],[1,-1])
        self.assertEqual(self.job(a)['status'],'queued')
        self.assertEqual(runs.activity(self.control)['usage']['calls'],1)

    def test_legacy_batch_restore_is_paused_and_preserves_history(self):
        args=self.api_args()
        a,b=self.command('start',**args)['ids']
        with self.control:
            runs.set_state(self.control,a,'failed','Batch halted after API error. Review usage before a fresh run.')
            runs.set_state(self.control,b,'stopped','Stopped by user')
        self.manager=runs.Manager()
        self.command('pauseAll')
        state=runs.activity(self.control)
        self.assertEqual(state['groups'][0]['restoreIds'],[a])
        self.assertEqual(list(state['budgets']),[a])
        self.assertTrue(all('budget' not in j for j in state['runs']))
        self.assertEqual(self.command('restore',batch=a,ids=[a,b])['changed'],1)
        self.assertEqual([self.job(i)['status'] for i in (a,b)],['paused','stopped'])
        self.assertTrue(self.control.execute("SELECT 1 FROM transcript WHERE run=? AND event='failed'",(a,)).fetchone())
        self.assertTrue(L.paused())
        self.assertFalse(self.manager.tick(self.control))
        self.assertEqual(runs.activity(self.control)['usage'],state['usage'])

    def test_credential_rejection_drains_an_already_paid_peer_before_pausing(self):
        group=self.command('start',**self.api_args())
        both=threading.Barrier(2,timeout=4)
        release=threading.Event()
        calls=[]
        def plan(spec,packet,key,usage):
            calls.append(spec['city'])
            both.wait()
            if spec['city']==CITY:
                raise api_plan.AuthenticationError(api_plan.AUTH_PAUSE)
            if not release.wait(5):
                raise ValueError('Test did not release accepted response')
            usage(30,12)
            return dict(aliases=[],routes=[],tokens=42,provider='responses')
        with patch.object(api_plan,'plan',plan):
            self.start_workers()
            try:
                self.wait_for(lambda:self.control.execute(
                    "SELECT status FROM runs WHERE city=?",(CITY,)).fetchone()[0]=='paused')
            finally:
                release.set()
            self.wait_for(lambda:not self.manager.cancels)
        rows={r['city']:r for r in self.control.execute('SELECT id,city,status,plan FROM runs')}
        self.assertEqual(sorted(calls),sorted([CITY,OTHER]))
        self.assertTrue(all(r['status']=='paused' for r in rows.values()))
        self.assertTrue(rows[OTHER]['plan'],'Paid peer plan missing')
        self.assertEqual(json.loads(rows[OTHER]['plan'])['tokens'],42)
        self.assertEqual(self.control.execute('SELECT count(*) FROM api_usage').fetchone()[0],1)
        self.assertFalse(self.job(rows[OTHER]['id'])['resumeBlocked'])
        self.assertFalse(self.manager.keys)

    def test_parallel_api_failure_does_not_requeue_a_peer(self):
        group=self.command('start',**self.api_args())
        both=threading.Barrier(2,timeout=4)
        def plan(spec,packet,key,usage):
            both.wait()
            if spec['city']==CITY:
                raise api_plan.BatchError('Quota exhausted')
            L.cancelled.get().wait(5)
            L.running()
        with patch.object(api_plan,'plan',plan):
            self.start_workers()
            self.wait_for(lambda:all(self.job(i)['status']=='failed' for i in group['ids']))
        self.assertFalse(self.manager.keys)
        self.assertFalse(self.manager.cancels)
        self.assertEqual(self.control.execute("SELECT count(*) FROM steps WHERE status='active'").fetchone()[0],0)

    @patch.object(api_plan,'HTTPSConnection')
    def test_pause_after_response_reuses_verified_receipt(self,connection):
        args=self.api_args()
        group=self.command('start',**args)
        a,b=group['ids']
        response=connection.return_value.getresponse.return_value
        response.status=200
        def late_response(*unused):
            self.command('pause',batch=a)
            content=dict(type='output_text',text=json.dumps(dict(aliases=['books'],routes=[])))
            return json.dumps(dict(status='completed',model=api_plan.MODEL,
                output=[dict(type='message',content=[content])],usage=dict(input_tokens=21,output_tokens=7))).encode()
        response.read.side_effect=late_response
        self.tick()
        self.assertTrue(self.job(a)['recoverable'])
        self.assertIsNone(self.job(a)['plan'])
        # A corrupt receipt must never be used. Roll back this fixture change before resume.
        self.control.execute('UPDATE api_usage SET input_tokens=0 WHERE run=?',(a,))
        self.assertTrue(self.job(a)['resumeBlocked'])
        self.control.rollback()
        self.manager=runs.Manager()
        self.command('resume',batch=a,apiKey=args['apiKey'],allowAPI=True,availableCents=6)
        self.assertEqual(self.job(a)['plan']['aliases'],['books'])
        self.assertTrue(self.job(a)['plan']['recovered'])
        self.assertEqual(self.job(a)['steps'][0]['status'],'interrupted')
        self.command('pause',id=b,city=OTHER)
        self.tick()
        self.assertEqual(connection.call_count,1)
        activity=runs.activity(self.control)
        self.assertEqual(activity['usage'],dict(calls=1,inputs=21,outputs=7))
        a_rate,b_rate,_=api_plan.RATES[args['spec']['model']]
        self.assertEqual(activity['usageCosts'],dict(usd=21*round(a_rate*1000)+7*round(b_rate*1000)))
        self.assertEqual(self.job(a)['status'],'finished')

    def test_batch_resume_skips_only_unsafe_cities(self):
        group=self.command('start',**self.api_args())
        a,b=group['ids']
        self.command('pause',batch=a)
        with self.control:
            runs.log(self.control,self.job(a),'codex',None,'API','interrupted',{})
        result=self.command('resume',batch=a)
        self.assertEqual(result['changed'],1)
        self.assertEqual(result['skipped'][0]['city'],CITY)
        self.assertEqual([self.job(i)['status'] for i in (a,b)],['paused','queued'])
        with self.assertRaisesRegex(ValueError,'interrupted'):
            self.command('resume',id=a,city=CITY)

    @staticmethod
    def explore_spec(**changes):
        return dict(dict(provider='codex',model='fixture',effort='low',explore=True,
                         lanes=['register'],workflow='complete',mode='new',seed=INDEX,undated=True),**changes)

    def test_literal_and_escaped_urls_share_a_request_but_not_versions(self):
        literal=INDEX+'/דוח-بلد 2025.pdf?v=5'
        wire=L.request_url(literal)
        self.assertNotEqual(wire,literal)
        with self.db:
            for n,url in enumerate((wire,literal+'0',INDEX+'/a%2Fb.pdf',INDEX+'/a%FF.pdf')):
                self.db.execute('INSERT INTO links VALUES(?,?,?,?)',(n,CITY,url,'{}'))
        def known(url):
            return scope.known_url(self.db,self.fixture.arc,CITY,url)
        self.assertTrue(known(literal))
        self.assertTrue(known(wire+'0'))
        self.assertFalse(known(literal+'1'))
        self.assertFalse(known(INDEX+'/a/b.pdf'))
        self.assertFalse(known(INDEX+'/a�.pdf'))
        self.assertFalse(scope.known_url(self.db,self.fixture.arc,OTHER,wire))
        row=dict(kind='file',years='[]',hints='[]',title='',url=literal,due=0,attempts=0)
        s=scope.validate(self.db,dict(city=CITY,mode='new',undated=True))
        for mode,result in [('new','known'),('refresh','fetch'),('due','fetch')]:
            self.assertEqual(scope.file_decision(self.db,self.fixture.arc,row,dict(s,mode=mode),{2025},{},1),result)

    def test_host_alias_needs_the_same_official_listing_and_keeps_refresh(self):
        address='https://example.test/book.pdf?v=1'
        alias=address.replace('://','://www.')
        old_page=INDEX.replace('://','://www.')
        tag='Council book'
        arc=self.fixture.arc
        with arc:
            arc.execute("INSERT INTO documents(id,municipality,sha256) VALUES('stored',?,'digest')",(CITY,))
            arc.execute("INSERT INTO source_urls VALUES(?,'stored','{}')",(alias,))
        with self.db:
            parent=L.add_source(self.db,CITY,'register',INDEX,'Minutes',[],[],'fixture',{},['example.test'])
        self.fixture.poll(parent,b'<a href="/book.pdf?v=1">Council book</a>','text/html')
        source=dict(self.db.execute("SELECT * FROM sources WHERE url=?",(address,)).fetchone())
        def decision(mode='new'):
            spec=scope.validate(self.db,dict(city=CITY,mode=mode,undated=True))
            return scope.file_decision(self.db,arc,source,spec,{2025},{},time.time())
        self.assertEqual(decision(),'fetch')
        old=dict(source_url=alias,discovery_page=old_page,publisher_link_text=tag)
        for change in (dict(source_url=alias+'0'),dict(discovery_page=old_page+'/other'),dict(publisher_link_text='Second edition'),{}):
            with arc:
                arc.execute("UPDATE source_urls SET metadata_json=?",(L.encode(dict(old,**change)),))
            self.assertEqual(decision(),'fetch' if change else 'known')
        self.assertEqual(decision('refresh'),'fetch')
        self.assertEqual(decision('due'),'fetch')
        self.assertFalse(scope.known_url(self.db,arc,CITY,address+'1',source['id']))
        self.assertFalse(scope.known_url(self.db,arc,CITY,address))
        with arc:
            arc.execute("UPDATE documents SET municipality=?",(OTHER,))
        self.assertEqual(decision(),'fetch')

    def test_new_only_skips_corroborated_aliases_from_both_stores_before_fetch(self):
        www=INDEX.replace('://','://www.')
        links=b'<a href="/a.pdf">Minutes</a><a href="/b.pdf">Budget</a>'
        self.fixture.poll(self.fixture.route('register',www),links,'text/html')
        def source(url):
            return self.db.execute('select id from sources where url=?',(url,)).fetchone()[0]
        self.fixture.poll(source('https://www.example.test/a.pdf'),fixtures.fixture())
        with self.fixture.arc as arc:
            arc.execute("insert into documents(id,municipality,sha256) values('saved',?,'prior')",(CITY,))
            arc.execute("insert into source_urls values(?,'saved',?)",('https://www.example.test/b.pdf',
                L.encode(dict(discovery_page=www+'?filter=1',publisher_link_text='Budget'))))
        self.fixture.poll(self.fixture.route('register',INDEX),
                          links+b'<a href="/a.pdf?v=2">Minutes</a>','text/html')
        options=dict(workflow='complete',mode='new',lanes=['file'],undated=True)
        preview=scope.preview(self.db,scope.validate(self.db,dict(options,city=CITY)))
        self.assertEqual(preview['counts']['file'],1)
        self.assertEqual(preview['sample'][0]['url'],'https://example.test/a.pdf?v=2')
        run=self.start(**options)
        with patch.object(intake,'fetch',return_value=(b'%PDF-new',dict(media='application/pdf',
                          final_url='https://example.test/a.pdf?v=2',http_status=200))) as get:
            self.tick()
            self.tick()
            get.assert_called_once()
            self.assertEqual(get.call_args.args[0]['url'],'https://example.test/a.pdf?v=2')
        skipped={x[0] for x in self.control.execute('select source from skipped_urls where run=?',(run,))}
        for name in ('a','b'):
            ref=source('https://example.test/'+name+'.pdf')
            self.assertIn(ref,skipped)
            self.assertIsNone(L.get(self.db,'sources',ref)['last'])

    def test_alias_requires_original_and_current_unambiguous_matching_lists(self):
        alias='https://www.example.test/index'
        link=b'<a href="/a.pdf">Record</a>'
        parent=self.fixture.route('register',alias)
        self.fixture.poll(parent,link,'text/html')
        self.fixture.poll(self.fixture.route('register',INDEX),link,'text/html')
        original='https://www.example.test/a.pdf'
        new='https://example.test/a.pdf'
        ref=self.db.execute('select id from sources where url=?',(new,)).fetchone()[0]
        def known():
            return scope.known_url(self.db,self.fixture.arc,CITY,new,ref)
        self.assertFalse(known())
        target=self.db.execute('select id from sources where url=?',(original,)).fetchone()[0]
        self.fixture.poll(target,b'<html>Viewer</html>','text/html')
        self.assertFalse(known())
        self.fixture.poll(target,fixtures.fixture())
        self.assertTrue(known())
        with self.fixture.arc as arc:
            arc.execute("insert into documents(id,municipality,sha256) values('saved',?,'different')",(CITY,))
            arc.execute("insert into source_urls values(?,'saved','{}')",(original,))
        self.assertFalse(known())
        with self.fixture.arc as arc:
            arc.execute("delete from source_urls where url=?",(original,))
        self.fixture.poll(parent,link+b'<a href="/a.pdf">Revised</a>','text/html')
        self.assertFalse(known())
        self.fixture.poll(parent,b'<a href="/a.pdf">Revised</a>','text/html')
        self.assertFalse(known())

    def test_complete_discovers_after_a_match_and_checks_coverage(self):
        spec=dict(MODEL,workflow='complete',lanes=['register','file'],mode='new',
                  start=2025,end=2025,undated=True)
        with self.db:
            self.db.execute('UPDATE authorities SET home=? WHERE city=?',(INDEX,CITY))
        pages={'index':b'<a href="/one.pdf">2025</a><a href="/board">Board</a>',
               'board':b'<a href="/minutes">Minutes</a><a href="/index#x">Back</a>',
               'minutes':b'<a href="/two.pdf">Report 2025</a><a href="/one.pdf">2025</a>'}
        fetched=[]
        def receive(row,hosts):
            key=row['url'].split('/')[-1]
            fetched.append(key)
            raw=pages.get(key,key.encode())
            return raw,dict(final_url=row['url'],media='text/html' if key in pages else 'application/pdf',http_status=200)
        def turn(cwd,s,content,**kwargs):
            packet=json.loads(content[0]['text'])
            choices=packet['registers']
            self.assertEqual([r['title'] for r in choices],{1:['Board'],2:['Minutes'],3:[]}[packet['explore']])
            self.assertTrue(kwargs['isolated'])
            return dict(aliases=[],routes=[r['id'] for r in choices],sufficient=not choices,
                        reason='Checked the council indexes.',evidence_ids=[packet['coverage']['pages'][-1]['id']]),dict(totalTokens=20,inputTokens=18,outputTokens=2)
        self.assertEqual(self.command('preview',spec=dict(spec,city=CITY))['turns'],5)
        ident=self.start(**spec)
        with patch.object(intake,'fetch',receive),patch.object(codex_plan,'session') as session,patch.object(codex_plan,'signed_in'):
            client=session.return_value.__enter__.return_value=(unittest.mock.Mock(),None)
            client[0].turn.side_effect=turn
            for _ in range(25):
                if not self.manager.tick(self.control):
                    break
        job=self.job(ident)
        self.assertEqual(job['status'],'incomplete',job['message'])
        self.assertIn('Missing verified archive years',job['message'])
        self.assertEqual(fetched,['index','one.pdf','board','minutes','two.pdf'])
        self.assertEqual(job['linksReport']['counts'],dict(checked=2))
        self.assertEqual(job['charges']['total']['unpriced'],60)
        self.assertEqual(job['plan']['discovery']['rounds'],3)

    def test_new_skips_stale_404_until_publisher_relists(self):
        parent=self.fixture.route('register',INDEX)
        raw=b'<a href="/gone.pdf">2025</a><a href="/also.pdf">2025</a>'
        self.fixture.poll(parent,raw,'text/html')
        for ident in (2,3):
            with self.db,intake.HTTPError(INDEX,404,'missing',{},None) as exc:
                intake.failure(self.db,L.get(self.db,'sources',ident),exc)
        spec=scope.validate(self.db,dict(city=CITY,start=2025,end=2025,mode='new',lanes=['file']))
        def eligible(**changes):
            return [r['id'] for _,r in scope.candidates(self.db,dict(spec,**changes),{},set())]
        self.assertEqual(eligible(mode='refresh'),[])
        burst=self.fixture.route('register',INDEX+'-mirror')
        self.fixture.poll(burst,raw,'text/html')
        for ident in (2,3):
            row=L.get(self.db,'sources',ident)
            self.assertEqual(scope.file_decision(self.db,self.fixture.arc,row,spec,{2025},{},row['due']+1),'blocked')
        with self.db:
            self.db.execute("UPDATE sources SET due=? WHERE kind='file'",(time.time(),))
        self.assertEqual(eligible(),[])
        self.assertEqual(scope.preview(self.db,spec)['exclusions']['links'],dict(blocked=2))
        self.assertEqual(eligible(mode='refresh'),[2,3])
        evidence=runs.exploration.coverage(self.control,self.db,dict(id=99,spec=spec),[])
        self.assertEqual(evidence['missingLinks'],dict(count=2,listings={'/index':2}))
        evidence.update(archive=[dict(year=2025,types={'budget':1})],pages=[dict(id=1)],limited=False)
        result=runs.exploration.assessment(dict(coverage=evidence,coverage_gaps=[]),
            dict(sufficient=True,reason='Checked',routes=[],evidence_ids=[1]))
        self.assertFalse(result['sufficient'])
        self.fixture.poll(parent,None)
        self.fixture.poll(parent,raw+b'<footer>Changed</footer>','text/html')
        self.assertEqual(eligible(),[])
        self.fixture.poll(parent,b'<a href="/also.pdf">2025</a>','text/html')
        self.fixture.poll(parent,raw,'text/html')
        self.assertEqual(eligible(),[2])
        other=self.fixture.route('register',INDEX+'2')
        self.fixture.poll(other,raw,'text/html')
        self.assertEqual(eligible(),[2,3])
        with self.db,intake.HTTPError(INDEX,404,'still missing',{},None) as exc:
            intake.failure(self.db,L.get(self.db,'sources',2),exc)
        self.assertEqual(eligible(),[3])

    def test_failed_ranking_drains_known_work_without_replaying_codex(self):
        self.fixture.route('register',INDEX+'2')
        ident=self.start(**MODEL,workflow='complete',lanes=['register','file'],mode='new',
                         start=2025,end=2025,undated=True,seed=INDEX)
        fetched=[]
        def receive(row,hosts):
            fetched.append(row['url'])
            page=row['kind']=='register'
            return (DATA if page else b'file'),dict(final_url=row['url'],request_url=row['url'],
                authentication='none',media='text/html' if page else 'application/pdf',http_status=200)
        with patch.object(intake,'fetch',receive),patch.object(codex_plan,'plan',
                side_effect=codex_plan.IncompleteTurn('Codex did not finish this turn.')) as plan, \
                patch.object(runs.exploration,'signed_plan') as search:
            for _ in range(12):
                if not self.manager.tick(self.control):
                    break
            plan.assert_called_once()
            search.assert_not_called()
        job=self.job(ident)
        self.assertEqual(job['status'],'incomplete',job['message'])
        self.assertIn('unconfirmed',job['message'])
        self.assertEqual(fetched.count('https://example.test/library-2025.pdf'),1)
        self.assertIn(INDEX+'2',fetched)
        self.assertNotIn('https://example.test/minutes',fetched)
        held=job['plan']['discovery']['heldStep']
        self.assertEqual(self.control.execute('SELECT status FROM steps WHERE id=?',(held,)).fetchone()[0],'error')
        self.assertFalse(runs.resume_check(self.control,ident,job['spec'],job['plan'])[0])
        job['plan']['discovery']['nextRound']=True
        self.assertTrue(runs.resume_check(self.control,ident,job['spec'],job['plan'])[0])

    def test_discovery_follows_xml_index_and_stops_on_coverage_timeout(self):
        pages={
            'index':(b'<a href="/index.xml">Map</a>','text/html'),
            'index.xml':(b'<sitemapindex><sitemap><loc>https://example.test/files.xml</loc></sitemap></sitemapindex>','text/xml'),
            'files.xml':(b'<urlset><url><loc>https://example.test/2025/new.pdf</loc></url>'
                         b'<url><loc>https://example.test/2012/old.pdf</loc></url></urlset>','application/xml'),
            'new.pdf':(b'example file','application/pdf')}
        fetched=[]
        def receive(row,hosts):
            key=row['url'].split('/')[-1]
            fetched.append(key)
            raw,media=pages[key]
            return raw,dict(final_url=row['url'],request_url=row['url'],authentication='none',
                            media=media,http_status=200)
        def turn(cwd,s,content,**kwargs):
            packet=json.loads(content[0]['text'])
            if not packet['registers']:
                raise TimeoutError('timeout')
            return dict(routes=[r['id'] for r in packet['registers']],aliases=[],sufficient=False,
                        reason='More entries',evidence_ids=[packet['coverage']['pages'][-1]['id']]),None
        i=self.start(**MODEL,workflow='complete',lanes=['register','file'],mode='new',seed=INDEX,
                     start=2025,end=2025,undated=True)
        with patch.object(intake,'fetch',receive),patch.object(codex_plan,'session') as session,patch.object(codex_plan,'signed_in'):
            client=unittest.mock.Mock()
            session.return_value.__enter__.return_value=(client,None)
            client.turn.side_effect=turn
            for _ in range(18):
                if not self.manager.tick(self.control):
                    break
        job=self.job(i)
        self.assertEqual(job['status'],'incomplete',job['message'])
        self.assertIn('unconfirmed',job['message'])
        self.assertEqual(client.turn.call_count,3)
        self.assertEqual(fetched,['index','index.xml','files.xml','new.pdf'])
        self.assertEqual(job['linksReport']['counts'],dict(checked=1,year=1))
        self.assertEqual(job['plan']['discovery']['rounds'],2)

    def test_missing_files_defer_only_one_directory(self):
        self.check_missing_files(False)

    def test_successful_probe_reopens_directory(self):
        self.check_missing_files(True)

    def check_missing_files(self,recover):
        from urllib.error import HTTPError
        from io import BytesIO
        with self.db:
            self.db.execute('UPDATE authorities SET home=? WHERE city=?',(INDEX,CITY))
        i=self.start(**MODEL,workflow='complete',lanes=['register','file'],mode='new',
                     start=2025,end=2025,undated=True)
        failed=[]
        downloaded=[]
        def fetch(row,hosts):
            url=row['url']
            if row['kind']=='register':
                raw=(''.join(f'<a href="/old/{n}.pdf">2025</a>' for n in range(12))+
                     '<a href="/current/budget.pdf">2025</a><a href="/replacement">Archive</a>'
                     if url==INDEX else '<a href="/other/minutes.pdf">2025</a>')
                return raw.encode(),dict(final_url=url,media='text/html',http_status=200)
            if '/old/' in url and (not recover or len(failed)<4):
                failed.append(url)
                raise HTTPError(url,404,'Not Found',{},BytesIO())
            downloaded.append((url,len(failed)))
            return url.encode(),dict(final_url=url,media='application/pdf',http_status=200)
        packets=[]
        def turn(cwd,s,content,**kw):
            packet=json.loads(content[0]['text'])
            packets.append(packet)
            return dict(routes=[r['id'] for r in packet['registers']],aliases=[],reason='Checked archive',
                        sufficient=False,evidence_ids=[packet['coverage']['pages'][0]['id']]),dict(totalTokens=20,inputTokens=18,outputTokens=2)
        with patch.object(intake,'fetch',fetch),patch.object(codex_plan,'session') as session,patch.object(codex_plan,'signed_in'):
            client=unittest.mock.Mock()
            session.return_value.__enter__.return_value=(client,None)
            client.turn.side_effect=turn
            self.tick()
            # Put the failing directory first, independent of archive gap ranking.
            with self.db:
                self.db.execute("UPDATE sources SET hints='[]',years='[2025]',priority=CASE WHEN url LIKE '%/old/%' THEN 1 ELSE 2 END WHERE kind='file'")
            for _ in range(30):
                if not self.manager.tick(self.control):
                    break
        job=self.job(i)
        self.assertEqual(job['status'],'incomplete',job['message'])
        self.assertIn(('https://example.test/current/budget.pdf',4),downloaded)
        self.assertIn('https://example.test/other/minutes.pdf',[x for x,_ in downloaded])
        if recover:
            self.assertEqual(len(downloaded),10)
            self.assertNotIn('missingDirectories',packets[0]['coverage'])
        else:
            self.assertEqual(len(set(failed)),6)
            self.assertIn('6 eligible links deferred',job['message'])
            self.assertEqual(packets[0]['coverage']['missingDirectories'][0]['missing'],6)
            self.assertEqual(self.db.execute("SELECT count(*) FROM sources WHERE url LIKE '%/old/%' AND last IS NULL AND status='ready'").fetchone()[0],6)

    def test_discovery_recovers_prior_embed_and_pagination(self):
        parent=self.fixture.route('register',INDEX)
        def response(url,body):
            return body,dict(final_url=url,request_url=url,media='text/html',
                             authentication='none',http_status=200)
        raw=b'<base href="/archive/"><iframe src="folder?x=4"></iframe><iframe src="https://other.test/"></iframe>'
        with self.db:
            intake.poll(self.db,L.get(self.db,'sources',parent),lambda *_:response(INDEX,raw))
        spec=dict(MODEL,workflow='complete',lanes=['register','file'],mode='new',seed=INDEX,
                  start=2025,end=2025,undated=True)
        base='https://example.test/archive/'
        folder=base+'folder?x=4'
        second=base+'next'
        pdf=base+'new.pdf'
        requested=[]
        def receive(row,hosts):
            u=row['url']
            requested.append(u)
            if u==pdf:
                return b'fixture',dict(final_url=u,media='application/pdf')
            return response(u,{folder:b'<a rel="next" href="next">More</a>',
                               second:b'<a href="new.pdf">2025</a><a rel="next" href="folder?x=4">Loop</a>'}[u])
        i=self.start(**spec)
        self.assertEqual(self.db.execute("select status from sources where url=?",(folder,)).fetchone()[0],'check')
        def end(*_):
            return dict(routes=[],aliases=[],assessment=dict(sufficient=False,reason='Open',issues=[]))
        with patch.object(intake,'fetch',receive),patch.object(codex_plan,'plan',side_effect=end),patch.object(
                runs.exploration,'signed_plan',side_effect=end):
            for _ in range(15):
                if not self.manager.tick(self.control):break
        job=self.job(i)
        self.assertEqual(requested,[folder,second,pdf],job['message'])
        self.assertEqual(job['results']['deliveries'],1)
        self.assertEqual(self.db.execute("select status from sources where url='https://other.test/'").fetchone()[0],'check')

    def test_discovery_skips_changed_parent_and_paused_embed(self):
        parent=self.fixture.route('register',INDEX)
        def save(html):
            with self.db:
                intake.poll(self.db,L.get(self.db,'sources',parent),lambda *_:(html,
                    dict(final_url=INDEX,request_url=INDEX,media='text/html',authentication='none',http_status=200)))
        save(b'<iframe src="/a"></iframe><iframe src="/b"></iframe>')
        s=dict(scope.DEFAULT,city=CITY,seed=INDEX)
        rows=list(scope.embedded_indexes(self.db,s,set()))
        self.assertEqual(len(rows),2)
        with self.db:self.db.execute("update sources set status='paused' where id=?",(rows[1]['id'],))
        save(b'<iframe src="/b"></iframe>')
        self.assertEqual(list(scope.embedded_indexes(self.db,s,set())),[])
        with self.assertRaises(ValueError):scope.open_embedded(self.db,s,rows[0])

    def test_coverage_reviewed_dates_count_once_and_scans_are_only_leads(self):
        with self.fixture.arc as arc:
            for i,(status,metadata) in enumerate([
                    ('ok',dict(reviewed_source_dates=dict(meeting_date='2025-02-03',another='2025-02-03'))),
                    ('ok',dict(reviewed_source_dates=dict(catalogue_year='2025'))),
                    ('ok',dict(reviewed_source_dates=dict(meeting_date='2025-02-03'),
                               verified_source_dates=dict(meeting='2025-02-03'))),
                    ('image_only_needs_text',dict(catalog_date=2025)),
                    ('sealed_not_opened',dict(verified_source_dates=dict(meeting='2025-05-02')))]):
                arc.execute("""insert into documents(id,municipality,retrieval_status,metadata_status,metadata_json)
                   values(?,?,?,'primary_source_role_and_date_reviewed',?)""",
                   (str(i),CITY,status,L.encode(dict(document_type='minutes',**metadata))))
        data=runs.exploration.coverage(self.control,self.db,
            dict(id=1,spec=dict(scope.DEFAULT,city=CITY,start=2025,end=2025)),[])
        self.assertEqual(data['archive'],[dict(year=2025,types={'minutes':2})])
        self.assertEqual(data['pendingScans'],{'2025':1})

    def test_scan_leads_use_all_catalogue_years_once_per_original(self):
        with self.fixture.arc as arc:
            for i,(status,meta) in enumerate([
                    ('image_only_needs_text',dict(catalog_year_strings=['2024','2024',2025,'2022',None])),
                    ('image_only_needs_text',dict(catalog_date='2025-02-03',catalog_year_strings=['2025'])),
                    ('image_only_needs_text',dict(catalog_date='2024-02-30',catalog_year_strings=['2025junk',{},False])),
                    ('image_only_needs_text',dict(catalog_year_strings=['2025'],verified_source_dates=dict(meeting='2024-03-11'))),
                    ('sealed_not_opened',dict(catalog_year_strings=['2024'])),
                    ('ok',dict(verified_source_dates=dict(issued='2025-03-01'),catalog_year_strings=['2024']))]):
                arc.execute("""insert into documents(id,municipality,retrieval_status,metadata_status,metadata_json)
                   values(?,?,?,'validation_not_run',?)""",(str(i),CITY,status,L.encode(dict(document_type='minutes',**meta))))
        job=dict(id=1,spec=dict(scope.DEFAULT,city=CITY,start=2024,end=2025))
        data=runs.exploration.coverage(self.control,self.db,job,[])
        self.assertEqual(data['pendingScans'],{'2024':1,'2025':2})
        self.assertEqual(data['pendingScanCount'],2)
        self.assertEqual([r['types'] for r in data['archive']],[dict(minutes=1),dict(minutes=1)])
        check=runs.exploration.assessment(dict(coverage=dict(data,limited=False,pages=[dict(id=10)]),coverage_gaps=[]),
                dict(sufficient=True,evidence_ids=[10],routes=[],reason='Complete'))
        self.assertFalse(check['sufficient'])
        self.assertEqual(check['issues'],['2 saved scans need text and date review'])

    def test_scan_leads_visible_on_old_results_and_recoverable_only_when_selected(self):
        import final_results
        run=self.start(**MODEL,workflow='complete',lanes=['register','file'],mode='new',seed=INDEX,
                       start=2024,end=2025)
        f=self.fixture
        f.poll(f.route('file',fixtures.URL),fixtures.fixture())
        with self.db:
            self.db.execute("UPDATE items SET stage='stored',step='recover',doc='scan',years='[]' WHERE id=1")
        item=L.get(self.db,'items',1)
        with f.arc as arc:
            arc.execute("""INSERT INTO documents(id,municipality,sha256,retrieval_status,pages,text_pages,
                metadata_status,metadata_json) VALUES('scan',?,?,'image_only_needs_text',2,0,'validation_not_run',?)""",
                (CITY,item['sha'],L.encode(dict(catalog_date='',catalog_year_strings=['2025','2024']))))
        result=final_results.results(self.db,self.control,dict(run=run))
        self.assertEqual(result['scanLeads'],dict(count=1,years={'2024':1,'2025':1}))
        self.assertEqual(result['total'],0)
        def saved(**options):
            s=dict(scope.DEFAULT,city=CITY,lanes=['classify'],sectional=True,completeArchive=True,
                   fieldReview=True,finishSaved=True,undated=False)
            s.update(options)
            return [r['id'] for _,r in scope.saved_candidates(self.db,s,{2025},{},set(),None,time.time(),False)]
        self.assertEqual(saved(),[1])
        self.assertEqual(saved(_archiveScope='new'),[])
        self.assertEqual(saved(finishSaved=False),[])
        self.assertEqual(saved(topics=['unrelated subject']),[])
        self.assertEqual(L.get(self.db,'items',1),item)

    def test_discovery_retries_public_timeouts_once_after_backoff(self):
        sid=self.fixture.route('register',INDEX)
        i=self.start(**MODEL,workflow='complete',lanes=['register','file'],mode='new',seed=INDEX)
        with patch.object(intake,'fetch',side_effect=TimeoutError('timed out')) as fetch:
            self.tick()
            self.tick()  # No eligible registers. Skip initial planning.
            self.tick()
            job=self.job(i)
            self.assertEqual(job['status'],'queued',job['message'])
            self.assertGreater(job['due'],time.time())
            self.assertEqual(fetch.call_count,1)
            with self.control:self.control.execute("update runs set due=0 where id=?",(i,))
            with self.db:self.db.execute("update sources set due=0 where id=?",(sid,))
            self.tick()
            self.assertEqual(fetch.call_count,2)
        seen={('register',sid)}
        runs.retry_timeouts(self.control,self.db,self.job(i),seen)
        self.assertIn(('register',sid),seen)

    def test_public_index_redirects_require_exact_https_origin(self):
        nav=runs.public_navigation
        import base64
        ok=dict(status=200,ip='1.1.1.1',body=base64.b64encode(DATA),type='text/html')
        with patch.object(nav,'request',side_effect=[dict(status=308,location='/index'),ok]) as get:
            raw,receipt=nav.exact_get(INDEX+'/', ['example.test'],'register',navigation=True)
            self.assertEqual(raw,DATA)
            self.assertEqual(receipt['request_url'],INDEX+'/')
            self.assertEqual(receipt['final_url'],INDEX)
            self.assertEqual(receipt['redirects'][0]['status'],308)
            self.assertEqual(get.call_args.args[0],INDEX)
        for target in ['http://example.test/a','https://other.test/a','//user@example.test/a',
                       'https://example.test:444/a','/index','//127.0.0.1/path','']:
            with patch.object(nav,'request',return_value=dict(status=308,location=target)) as get:
                with self.assertRaises(ValueError):
                    nav.exact_get(INDEX,['example.test','other.test'],'register',navigation=True)
                self.assertEqual(get.call_count,1)
        for kind in ('register','file'):
            with patch.object(nav,'request',return_value=dict(status=301,location='/another')) as get:
                with self.assertRaises(ValueError):nav.exact_get(INDEX,['example.test'],kind)
                self.assertEqual(get.call_count,1)
        with patch.object(nav,'request',side_effect=[dict(status=302,location='/page'+str(n)) for n in range(7)]) as get:
            with self.assertRaises(ValueError):nav.exact_get(INDEX,['example.test'],'register',navigation=True)
            self.assertEqual(get.call_count,6)

    def test_scripted_index_with_only_a_home_link_needs_a_menu(self):
        nav=runs.public_navigation
        raw=b'<a href="/lang">Home</a><script>render()</script>'
        url='https://example.test/lang/meetings'
        with patch.object(nav,'request',return_value=dict(html='<a href="/lang/archive">Archive</a>')):
            self.assertTrue(nav.rendered_links(url,['example.test'],raw,'text/html'))
        with patch.object(nav,'request',return_value=dict(html=raw.decode())), self.assertRaises(ValueError):
            nav.rendered_links(url,['example.test'],raw,'text/html')

    def test_rendered_menu_is_only_a_checked_navigation_hint(self):
        parent=self.fixture.route('register',INDEX)
        raw=b'<html><script>render()</script></html>'
        html='<a href="/folder">More</a><a href="https://other.test/list">Other</a><a href="/download.pdf">PDF</a>'
        def poll():
            return intake.poll(self.db,dict(L.get(self.db,'sources',parent),municipal_discovery=True,exploring=True),
                lambda *_:(raw,dict(final_url=INDEX,request_url=INDEX,media='text/html',
                                    authentication='none',http_status=200)))
        with patch.object(runs.public_navigation,'request',return_value=dict(html=html)), self.db:
            poll()
        s=dict(scope.DEFAULT,city=CITY,seed=INDEX)
        links=scope.navigation(self.db,s)
        self.assertEqual([r['url'] for r in links],['https://example.test/folder'])
        self.assertFalse(self.db.execute("select 1 from sources where kind='file'").fetchone())
        receipt=links[0]['proof']['receipt']
        self.assertEqual(Path(receipt['path']).read_bytes(),raw)
        Path(receipt['rendered_navigation']['path']).write_bytes(b'changed')
        with self.assertRaises(ValueError):scope.navigation(self.db,s)
        with patch.object(runs.public_navigation,'request',side_effect=ValueError('unavailable')), self.db:
            self.assertTrue(poll()['navigation_incomplete'])

    def test_missing_issuer_uses_verified_os_trust_only_on_direct_get(self):
        from email.message import Message
        from unittest.mock import MagicMock
        import sys
        if sys.platform!='darwin':
            self.skipTest('macOS trust verification')
        row=dict(url=INDEX,kind='file',etag=None,modified=None)
        error=intake.ssl.SSLCertVerificationError()
        error.verify_code=20
        failure=intake.URLError(error)
        response=MagicMock(status=200,headers=Message())
        response.geturl.return_value=INDEX
        response.headers['Content-Type']='application/pdf'
        response.read.side_effect=[b'%PDF-123',b'']
        with patch.object(intake,'check_public') as check,patch.object(intake,'build_opener') as opener:
            opener.return_value.open.side_effect=[failure,response]
            raw,receipt=intake.fetch(row,['example.test'])
            self.assertEqual(raw,b'%PDF-123')
            self.assertEqual(receipt['tls_verification'],'macOS system trust')
            self.assertEqual(check.call_count,2)
            ctx=opener.call_args.args[1]._context
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(ctx.verify_mode,intake.ssl.CERT_REQUIRED)
            for code,flags in [(62,{}),(10,{}),(18,{}),(20,dict(shortlisted=True)),
                               (20,dict(direct_storage=True)),(20,dict(kind='article'))]:
                error.verify_code=code
                opener.reset_mock()
                opener.return_value.open.side_effect=failure
                with self.assertRaises(intake.URLError):intake.fetch(dict(row,**flags),['example.test'])
                self.assertEqual(opener.call_count,1)
            opener.reset_mock()
            with self.assertRaises(intake.URLError):
                intake.publisher_open(intake.Request(INDEX),object,row,['example.test'],[{}])
            self.assertEqual(opener.call_count,1)
            opener.reset_mock()
            with self.assertRaises(intake.URLError):intake.fetch(row,['example.test'])
            self.assertEqual(opener.call_count,2)

    def test_unlabeled_panel_toggles_are_not_municipal_pages(self):
        parent=self.fixture.route('register',INDEX)
        tag='<a data-click-toggle data-target="#panel" href="unused.html">'
        self.fixture.poll(parent,(tag+'<img src="/icon.png"></a>'
            '<a href="/menu/" data-toggle="collapse" data-target="#panel">Minutes</a>'
            '<a href="/icon/" aria-label="Archive" data-toggle="collapse" data-target="#panel"></a>'
            '<a href="/budget/"></a>').encode(),'text/html')
        s=dict(scope.DEFAULT,city=CITY,seed=INDEX,lanes=['register'])
        self.assertEqual([r['url'].split('.test')[-1] for r in scope.navigation(self.db,s)],
                         ['/menu/','/icon/','/budget/'])
        saved=self.fixture.route('register',INDEX+'-old',dict(pointer=dict(raw_start_tag=tag)))
        with self.db:
            self.db.execute("update sources set origin='publisher_navigation' where id=?",(saved,))
        self.assertEqual(list(scope.candidates(self.db,s,{},set())),[])
        self.assertEqual(scope.seed_row(self.db,dict(s,seed=INDEX+'-old'),set())['id'],saved)

    def test_publisher_certificate_backoff_recovers_in_regular_collection(self):
        self.check_publisher_backoff(True)

    def test_publisher_handshake_backoff_and_recovery(self):
        self.check_publisher_backoff(True,handshake=True)

    def test_repeated_tls_failure_leaves_document_queue_intact(self):
        ids=[self.fixture.route('file',INDEX+str(n)+'.pdf') for n in range(154)]
        run=self.start(workflow='complete',lanes=['file'],undated=True)
        with patch.object(intake,'check_public'),patch.object(intake,'build_opener') as opener:
            opener.return_value.open.side_effect=intake.URLError(intake.ssl.SSLCertVerificationError())
            for _ in range(3):self.tick()
            self.assertEqual(opener.call_count,2)
            self.assertGreater(self.job(run)['due'],time.time())
            with self.control,self.db:
                self.control.execute("update steps set at=at-1900 where run=?",(run,))
                self.control.execute("update runs set due=0 where id=?",(run,))
                self.db.execute('update sources set due=0')
            self.tick()
            self.tick()
            self.assertEqual(opener.call_count,3)
            self.assertEqual(self.job(run)['status'],'incomplete')
            self.assertEqual(sum(not L.get(self.db,'sources',i)['attempts'] for i in ids),152)

    def test_forbidden_backoff_stops_after_one_new_link_and_preserves_queue(self):
        self.check_publisher_backoff(False)

    def check_publisher_backoff(self,tls,handshake=False):
        from io import BytesIO
        count=2 if tls else 3
        urls=[INDEX+str(n) for n in range(8)]
        ids=[self.fixture.route('register',url) for url in urls]
        other='https://www.example.test/other'
        self.fixture.route('register',other)
        run=self.start(workflow='complete',lanes=['register'])
        calls=[]
        def send(request,timeout):
            url=request.full_url
            calls.append(url)
            if url!=other and (not tls or len(calls)<=count):
                if handshake:
                    error=intake.ssl.SSLError()
                    error.reason='SSLV3_ALERT_HANDSHAKE_FAILURE'
                    raise intake.URLError(error)
                if tls:
                    raise intake.URLError(intake.ssl.SSLCertVerificationError())
                raise intake.HTTPError(url,403,'Forbidden',{},BytesIO())
            from email.message import Message
            r=unittest.mock.MagicMock(status=200,headers=Message())
            r.headers['Content-Type']='text/html'
            r.geturl.return_value=url
            r.read.side_effect=[b'<html>Index</html>',b'']
            return r
        with patch.object(intake,'check_public'),patch.object(intake,'build_opener') as opener:
            opener.return_value.open.side_effect=send
            for _ in range(count+2):self.tick()
            self.assertEqual(calls,urls[:count]+[other])
            self.assertGreater(self.job(run)['due'],time.time()+1700)
            self.assertEqual(L.get(self.db,'sources',ids[count])['attempts'],0)
            with self.control,self.db:
                self.control.execute("update steps set at=at-1900 where run=?",(run,))
                self.control.execute("update runs set due=0 where id=?",(run,))
                self.db.execute('update sources set due=0')
            for _ in range(12):
                if not self.manager.tick(self.control):break
            if tls:
                self.assertEqual(calls[count+1:],urls)
                self.assertTrue(all(L.get(self.db,'sources',i)['attempts']==0 for i in ids))
            else:
                self.assertEqual(calls[count+1:],[urls[count]])
                self.assertEqual(self.job(run)['status'],'incomplete')
                self.assertEqual(L.get(self.db,'sources',ids[count+1])['attempts'],0)

    def test_tls_fallback_never_bypasses_certificate_or_external_controls(self):
        row=dict(url=INDEX,kind='register',municipal_discovery=True,etag=None,modified=None)
        handshake=intake.ssl.SSLError()
        handshake.reason='SSLV3_ALERT_HANDSHAKE_FAILURE'
        with patch.object(intake,'check_public'),patch.object(intake,'build_opener') as opener,patch.object(
                runs.public_navigation,'exact_get',return_value='checked') as get:
            opener.return_value.open.side_effect=intake.URLError(handshake)
            self.assertEqual(intake.fetch(row,['example.test']),'checked')
            for flags in (dict(municipal_discovery=False),dict(shortlisted=True),dict(direct_storage=True)):
                with self.assertRaises(intake.URLError):intake.fetch(dict(row,**flags),['example.test'])
            opener.return_value.open.side_effect=intake.URLError(intake.ssl.SSLCertVerificationError())
            with self.assertRaises(intake.URLError):intake.fetch(row,['example.test'])
            get.assert_called_once_with(INDEX,['example.test'],'register',navigation=True)
            opener.return_value.open.side_effect=intake.URLError(handshake)
            get.side_effect=runs.public_navigation.TransportFailure('Transport failed')
            with self.assertRaises(runs.public_navigation.TransportFailure) as failed:
                intake.fetch(row,['example.test'])
            self.assertEqual(failed.exception.publisher_failure,'TLS handshake')

    def test_connection_outage_preserves_retries_until_reachable(self):
        ids=[self.fixture.route('register',INDEX+str(n)) for n in range(2)]
        i=self.start(**MODEL,workflow='complete',lanes=['register','file'],seed=INDEX+'0')
        with self.control,self.db:
            self.control.execute("update runs set plan=? where id=?",(L.encode(dict(routes=[],aliases=[])),i))
            for sid in ids:
                for _ in range(2):
                    intake.failure(self.db,L.get(self.db,'sources',sid),TimeoutError('timed out'))
                    runs.log(self.control,self.job(i),'register',sid,'Page','error',dict(error='timed out'))
            self.control.execute('update steps set at=at-10000 where run=?',(i,))
            self.db.execute('update sources set due=0')
        with patch.object(intake,'fetch') as get,patch.object(intake,'reachable',return_value=False) as probe:
            for n in range(3):
                self.tick()
                self.tick()
                self.assertEqual(probe.call_count,n+1)
                if n<2:
                    self.assertGreater(self.job(i)['due'],time.time())
                    with self.control:
                        self.control.execute("update transcript set at=at-7300 where run=? and event='Connection check' and at>?",(i,time.time()-5))
                        self.control.execute("update runs set due=0 where id=?",(i,))
            self.assertEqual(self.job(i)['status'],'paused')
            self.assertEqual([L.get(self.db,'sources',k)['attempts'] for k in ids],[2,2])
            get.assert_not_called()
            self.command('resume',id=i,city=CITY)
            probe.return_value=True
            self.tick()
            self.assertEqual(probe.call_count,4)
            get.return_value=(b'<html>Index</html>',dict(final_url=INDEX+'0',media='text/html'))
            self.tick()
            self.assertEqual(get.call_args.args[0]['id'],ids[0])
            self.assertEqual(L.get(self.db,'sources',ids[0])['attempts'],0)
            get.return_value=(b'<html>Second index</html>',dict(final_url=INDEX+'1',media='text/html'))
            self.tick()
            self.assertEqual(get.call_args.args[0]['id'],ids[1])
            self.assertEqual(L.get(self.db,'sources',ids[1])['attempts'],0)

    def test_connection_checks_require_public_https_and_use_alternate_address(self):
        with patch.object(intake.socket,'create_connection') as connect:
            self.assertFalse(intake.reachable('https://other.test/', ['example.test']))
            self.assertFalse(intake.reachable('http://example.test/', ['example.test']))
            self.assertFalse(intake.reachable('https://127.0.0.1/', ['127.0.0.1']))
            connect.assert_not_called()
            with patch.object(intake,'check_public',return_value=['1.1.1.1','8.8.8.8']):
                connect.side_effect=[TimeoutError(),unittest.mock.MagicMock()]
                self.assertTrue(intake.reachable(INDEX,['example.test']))
                self.assertEqual(connect.call_count,2)

    def test_delivery_recovers_saved_resets_after_restart(self):
        ids=[self.fixture.route('file',INDEX+str(n)+'.pdf') for n in range(19)]
        other=self.fixture.route('file','https://www.example.test/other.pdf')
        run=self.start(workflow='complete',lanes=['file'],undated=True,mode='new')
        job=self.job(run)
        with self.control,self.db:
            for sid in ids:
                error=ConnectionResetError(54,'Connection reset by peer')
                intake.failure(self.db,L.get(self.db,'sources',sid),error)
                runs.log(self.control,job,'file',sid,'PDF','error',dict(error=str(error)))
            self.db.execute('update sources set due=0')
        def respond(row,hosts):
            return b'%PDF-1.4 '+str(row['id']).encode(),dict(final_url=row['url'],request_url=row['url'],
                    http_status=200,media='application/pdf',authentication='none')
        with patch.object(intake,'fetch',side_effect=respond) as get,patch.object(
                intake,'reachable',return_value=True) as probe,patch.object(threading.Event,'wait',return_value=False):
            self.tick()
            self.assertEqual(get.call_args.args[0]['id'],other)
            self.tick()
            self.assertGreater(self.job(run)['due'],time.time())
            probe.assert_not_called()
            with self.control:
                self.control.execute('update steps set at=at-1900 where run=?',(run,))
                self.control.execute('update runs set due=0 where id=?',(run,))
            self.tick()
            self.assertEqual(probe.call_count,1)
            for _ in ids:
                self.tick()
            self.assertCountEqual([call.args[0]['id'] for call in get.call_args_list],[other]+ids)
            self.assertEqual(self.db.execute("select count(distinct sha) from items").fetchone()[0],20)
            self.assertEqual(self.db.execute("select count(*) from issues where resolved is null").fetchone()[0],0)

    def test_delivery_bounds_retries_and_respects_server_delay(self):
        sid=self.fixture.route('file',INDEX+'.pdf')
        run=self.start(workflow='complete',lanes=['file'],undated=True)
        errors=[intake.HTTPError(INDEX,503,'Busy',{'Retry-After':'4000'},None),
                intake.URLError(ConnectionRefusedError()),ConnectionResetError()]
        self.addCleanup(errors[0].close)
        with patch.object(intake,'fetch',side_effect=errors) as get,patch.object(
                threading.Event,'wait',return_value=False):
            for count,delay in enumerate((4000,7200),1):
                self.tick()
                self.tick()
                job=self.job(run)
                self.assertEqual(job['status'],'queued',job['message'])
                self.assertGreater(job['due'],time.time()+delay-5)
                self.assertEqual(get.call_count,count)
                with self.control,self.db:
                    self.control.execute('update runs set due=0 where id=?',(run,))
                    self.db.execute('update sources set due=0 where id=?',(sid,))
            self.tick()
            self.tick()
            self.assertEqual(get.call_count,3)
            self.assertEqual(self.job(run)['status'],'incomplete')
            self.assertEqual(L.get(self.db,'sources',sid)['status'],'failed')

    def test_delivery_throttle_blocks_only_the_affected_host(self):
        for n in range(3):
            self.fixture.route('file',INDEX+str(n)+'.pdf')
        other=self.fixture.route('file','https://www.example.test/free.pdf')
        run=self.start(workflow='complete',lanes=['file'],undated=True)
        with intake.HTTPError(INDEX,429,'Busy',{},None) as error,patch.object(
                intake,'fetch',side_effect=error) as fetch,patch.object(threading.Event,'wait',return_value=False):
            self.tick()
            self.tick()
            self.tick()
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(fetch.call_args.args[0]['id'],other)
            self.assertGreater(self.job(run)['due'],time.time())

    def test_delivery_distinguishes_denials_and_temporary_errors(self):
        for code in (401,403,404,410,408,429,500,502,503,504):
            error=intake.HTTPError(INDEX,code,'fixture',{},None)
            self.addCleanup(error.close)
            expected=code in (408,429,500,502,503,504)
            self.assertEqual(intake.temporary_failure(error),expected)
            self.assertEqual(runs.temporary_source_error(dict(error=str(error))),expected)
        self.assertFalse(intake.temporary_failure(intake.URLError(intake.ssl.SSLCertVerificationError())))
        self.assertTrue(intake.temporary_failure(intake.URLError(TimeoutError())))
        self.assertTrue(intake.temporary_failure(intake.socket.gaierror(intake.socket.EAI_AGAIN,'try again')))

    def test_host_cools_down_after_two_timeout_sources(self):
        ids=[self.fixture.route('register',INDEX+str(n)) for n in range(2)]
        job=dict(id=self.start(**MODEL,workflow='complete',lanes=['register','file']),city=CITY)
        job['pass']=1
        with self.db,self.control:
            for sid in ids:
                intake.failure(self.db,L.get(self.db,'sources',sid),TimeoutError('timed out'))
                runs.log(self.control,job,'register',sid,'Page','error',dict(error='timed out'))
        pending,cooling=runs.retry_timeouts(self.control,self.db,job,set())
        self.assertEqual(len(pending),2)
        self.assertGreater(cooling['example.test'],time.time()+1700)

    def test_discovery_proves_migration_from_authority_home_only(self):
        nav=runs.public_navigation
        old='https://www.example.muni.il/'
        new='https://example.muni.gov.il/ar'
        path=self.fixture.root/'homepage'
        path.write_bytes(b'Original homepage')
        with self.db:
            self.db.execute('update authorities set home=?,hosts=? where city=?',(old,'["example.muni.il"]',CITY))
        with self.fixture.arc as arc:
            arc.execute('create table municipal_authority_catalog(municipality,authority_code,primary_site_candidate,validation_json)')
            arc.execute('insert into municipal_authority_catalog values(?,1,?,?)',(CITY,old,L.encode(dict(
                result='confirmed',final_label='source_identity_matches_registry_authority',
                source=dict(source_path=str(path),source_url=old,authority_code=1,source_sha256=L.digest(path))))))
        with self.fixture.arc as arc,patch.object(nav,'request') as request:
            original=arc.execute('select validation_json from municipal_authority_catalog').fetchone()[0]
            for missing in (None,'null','[]','{"source":{"source_path":null}}'):
                arc.execute('update municipal_authority_catalog set validation_json=?',(missing,))
                arc.commit()
                self.assertIsNone(nav.confirm_move(self.db,CITY))
            request.assert_not_called()
            arc.execute('update municipal_authority_catalog set validation_json=?',(original,))
        for bad in ('https://other.muni.gov.il/','https://example.muni.gov.il.invalid/','http://example.muni.gov.il/'):
            with patch.object(nav,'request',return_value=dict(status=301,location=bad)), self.assertRaises(ValueError):
                nav.confirm_move(self.db,CITY)
        i=self.start(**MODEL,workflow='complete',lanes=['register','file'],mode='new')
        with patch.object(intake,'fetch',side_effect=ValueError('URL requires a checked official host and a public GET route')):
            self.tick()
        self.command('pause',id=i,city=CITY)
        self.command('resume',id=i,city=CITY)
        response=(b'<html><a href="/index">Meetings</a></html>',dict(request_url=new,final_url=new,
                  authentication='none',http_status=200,media='text/html'))
        with patch.object(nav,'request',return_value=dict(status=301,location=new)) as home,patch.object(
                nav,'exact_get',return_value=response),patch.object(intake,'fetch',return_value=response) as fetch,patch.object(
                codex_plan,'plan',side_effect=AssertionError('Unexpected provider request')):
            self.tick()
            home.assert_called_once_with(old,['example.muni.il'])
            self.assertEqual(fetch.call_args.args[0]['url'],new)
        self.assertEqual(scope.navigation(self.db,dict(scope.DEFAULT,city=CITY,seed=new))[0]['url'],
                         'https://example.muni.gov.il/index')
        spec=dict(scope.DEFAULT,**MODEL,workflow='complete',city=CITY,lanes=['register','file'])
        self.assertEqual(scope.discovery_seed(self.db,spec)['seed'],new)
        self.assertEqual(self.db.execute('select home from authorities where city=?',(CITY,)).fetchone()[0],old)

    def test_discovery_moves_past_twelve_saved_menus_and_downloads(self):
        # Only an older index points to a repository. None of these indexes
        # is due for a refresh. The run may only fetch the new route and file.
        for n in range(14):
            url=INDEX+'/'+str(n) if n else INDEX
            raw=b'<a href="/deep">Reports</a>' if n==1 else b'<html>Menu</html>'
            with self.db:
                sid=L.add_source(self.db,CITY,'register',url,'Index',[],[],'fixture',{},['example.test'])
            intake.poll(self.db,L.get(self.db,'sources',sid),lambda *_:(raw,dict(final_url=url,media='text/html')))
            with self.db:
                self.db.execute('UPDATE sources SET last=?,due=? WHERE id=?',(n,time.time()+3600,sid))
        spec=dict(MODEL,workflow='complete',lanes=['register','file'],mode='new',seed=INDEX,
                  start=2025,end=2025,undated=True)
        run=self.start(**spec)
        def choose(s,packet):
            links=packet['registers']
            if links:
                self.assertEqual([r['path'] for r in links],['/deep'])
            return dict(routes=[r['id'] for r in links],aliases=[],tokens=12,coverage=packet['coverage'],
                        assessment=dict(sufficient=False,reason='Open gaps',issues=[]))
        def receive(row,hosts):
            if row['url'].endswith('/deep'):
                return b'<a href="/new.pdf">Report 2025</a>',dict(final_url=row['url'],media='text/html')
            return b'pdf fixture',dict(final_url=row['url'],media='application/pdf')
        with patch.object(intake,'fetch',side_effect=receive) as fetch,patch.object(
                runs.exploration,'signed_plan',side_effect=choose):
            for _ in range(15):
                if not self.manager.tick(self.control):
                    break
        job=self.job(run)
        self.assertEqual([r.args[0]['url'] for r in fetch.call_args_list],
                         ['https://example.test/deep','https://example.test/new.pdf'],job['message'])
        self.assertEqual(job['results']['deliveries'],1)
        self.assertEqual(job['status'],'incomplete')

    def test_discovery_prioritizes_new_files_and_previously_unoffered_menus(self):
        spec=dict(MODEL,workflow='complete',lanes=['register','file'],mode='new',seed=INDEX,
                  start=2025,end=2025,undated=True)
        with self.db:
            L.add_source(self.db,CITY,'file',fixtures.URL,'Old',[],[2025],'fixture',{},['example.test'])
        earlier=self.start(**spec)
        with self.control:
            runs.log(self.control,dict(id=earlier,**{'pass':1}),'codex',None,'fixture','ok',
                     dict(offered=[L.sha(b'https://example.test/prior')]))
            self.control.execute("UPDATE runs SET status='finished' WHERE id=?",(earlier,))
        ident=self.start(**spec)
        raw=b'<a href="/fresh.pdf">Report</a><a href="/prior">Earlier</a><a href="/new">New</a>'
        def receive(row,hosts):
            if row['url']==INDEX:
                return raw,dict(final_url=INDEX,media='text/html')
            return row['url'].encode(),dict(final_url=row['url'],media='application/pdf')
        def choose(s,packet):
            self.assertEqual([link['title'] for link in packet['registers']],['New','Earlier'])
            return dict(routes=[],aliases=[],tokens=12,coverage=packet['coverage'],
                        assessment=dict(sufficient=False,reason='Open gaps',issues=[]))
        with patch.object(intake,'fetch',side_effect=receive) as fetch,patch.object(
                runs.exploration,'signed_plan',side_effect=choose) as planner:
            for _ in range(15):
                if not self.manager.tick(self.control):
                    break
        job=self.job(ident)
        self.assertEqual([r.args[0]['url'] for r in fetch.call_args_list],
                         [INDEX,'https://example.test/fresh.pdf',fixtures.URL],job['message'])
        self.assertEqual(job['status'],'incomplete',job['message'])
        planner.assert_called_once()

    def test_discovery_checks_existing_coverage_without_new_downloads(self):
        with self.db:
            self.db.execute('DELETE FROM gaps')
        with self.fixture.arc:
            self.fixture.arc.execute("""INSERT INTO documents(id,municipality,retrieval_status,metadata_json)
                VALUES('local',?,'ok',?)""",(CITY,L.encode(dict(document_type='minutes',
                        verified_source_dates=dict(meeting='2025-03-01')))))
        spec=dict(MODEL,workflow='complete',lanes=['register','file'],mode='new',
                  seed=INDEX,start=2025,end=2025)
        def answer(cwd,s,content,**kwargs):
            packet=json.loads(content[0]['text'])
            self.assertEqual(packet['coverage']['archive'],[dict(year=2025,types={'minutes':1})])
            self.assertEqual(packet['registers'],[])
            page=packet['coverage']['pages'][0]
            return dict(aliases=[],routes=[],sufficient=True,reason='Checked the council listing.',
                        evidence_ids=[page['id']]),None
        ident=self.start(**spec)
        with patch.object(intake,'fetch',return_value=(b'<html>Minutes</html>',dict(final_url=INDEX,media='text/html',http_status=200))),patch.object(codex_plan,'session') as session,patch.object(codex_plan,'signed_in'):
            client=unittest.mock.Mock()
            session.return_value.__enter__.return_value=(client,None)
            client.turn.side_effect=answer
            for _ in range(10):
                if not self.manager.tick(self.control):
                    break
        job=self.job(ident)
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertTrue(job['plan']['discovery']['assessment']['sufficient'])
        self.assertEqual(client.turn.call_count,1)

    def test_discovery_bounds_deep_navigation_and_preserves_single_index(self):
        spec=dict(MODEL,workflow='complete',lanes=['register','file'],mode='new',seed=INDEX)
        for options in [dict(onlySeed=True),dict(provider='responses'),dict(model=''),dict(workflow='quick')]:
            self.assertFalse(scope.discover(dict(spec,**options)))
        fetched=[]
        def receive(row,hosts):
            fetched.append(row['url'])
            return f'<a href="/board{len(fetched)}">Board</a>'.encode(),dict(
                final_url=row['url'],media='text/html',http_status=200)
        def pick(s,packet):
            return dict(aliases=[],routes=[packet['registers'][0]['id']],tokens=10,
                        assessment=dict(sufficient=False,reason='More pages',issues=[]))
        ident=self.start(**spec)
        with patch.object(intake,'fetch',receive),patch.object(runs.exploration,'signed_plan',side_effect=pick) as calls:
            for _ in range(30):
                if not self.manager.tick(self.control):
                    break
        job=self.job(ident)
        self.assertEqual(job['status'],'incomplete',job['message'])
        self.assertIn('limit',job['message'])
        self.assertEqual(calls.call_count,scope.EXPLORE_ROUNDS)
        self.assertEqual(len(fetched),1+scope.EXPLORE_ROUNDS)
        self.assertEqual(len(set(fetched)),len(fetched))

    def test_coverage_requires_citations_and_years(self):
        packet=dict(coverage=dict(archive=[dict(year=2025,types={'minutes':2})],
                    pages=[dict(id=42)],limited=False,errors=0),coverage_gaps=[])
        reply=dict(reason='Council records present.',routes=[],sufficient=True,evidence_ids=[42])
        assess=runs.exploration.assessment
        self.assertTrue(assess(packet,reply)['sufficient'])
        for changes in [dict(routes=[-1]),dict(evidence_ids=[]),dict(sufficient=False)]:
            self.assertFalse(assess(packet,dict(reply,**changes))['sufficient'])
        with self.assertRaises(ValueError):
            assess(packet,dict(reply,evidence_ids=[99]))
        for changes in [dict(limited=True),dict(errors=1),dict(archive=[dict(year=2025,types={})])]:
            self.assertFalse(assess(dict(packet,coverage=dict(packet['coverage'],**changes)),reply)['sufficient'])
        self.assertFalse(assess(dict(packet,coverage_gaps=[(2025,'council')]),reply)['sufficient'])

    def test_explore_new_navigation_beyond_first_menu_and_despite_a_match(self):
        first=b''.join(b'<a href="/menu%d">Menu</a>'%i for i in range(160))
        menu=b'<a href="/other">Unrelated</a><a href="https://other.test/a">Other host</a>'
        pages={INDEX:first+menu+b'<a href="/board">Board</a><a href="/old.pdf">2021</a>',
               INDEX.replace('index','board'):menu+b'<a href="/new.pdf">2025</a><a href="/minutes">Minutes</a>',
               INDEX.replace('index','minutes'):menu+b'<a href="/new.pdf">2025</a><a href="/known.pdf">2025</a>'}
        def fetch(row,hosts):
            return pages[row['url']],dict(final_url=row['url'],media='text/html',http_status=200)
        def pick(s,packet):
            self.assertNotIn('Other host',str(packet))
            choice='Board' if packet['explore']==1 else 'Minutes'
            n=next(v['id'] for v in packet['registers'] if v['title']==choice)
            return dict(routes=[n],aliases=[],tokens=20,usageModel='fixture',codexUsage=dict(totalTokens=20,inputTokens=18,outputTokens=2))
        with self.db:
            L.add_source(self.db,CITY,'register',INDEX+'unrelated','not selected',[],[],'fixture',{},['example.test'])
            self.db.execute("INSERT INTO links VALUES(1,?,?,?)",(CITY,'https://example.test/known.pdf','{}'))
        spec=self.explore_spec()
        self.assertEqual(self.command('preview',spec=dict(spec,city=CITY))['turns'],4)
        i=self.start(**spec)
        with patch.object(intake,'fetch',side_effect=fetch) as get,patch.object(runs.exploration,'signed_plan',side_effect=pick) as calls:
            for _ in range(14):
                if not self.manager.tick(self.control):
                    break
        job=self.job(i)
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual((get.call_count,calls.call_count),(3,2))
        self.assertEqual(job['linksReport']['counts'],dict(year=1,candidate=1,known=1))
        self.assertEqual(job['plan']['tokens'],40)
        self.assertEqual(job['charges']['total']['unpriced'],40)
        dashboard=runs.activity(self.control)
        self.assertEqual(dashboard['usage'],dict(calls=2,inputs=36,outputs=4))
        self.assertEqual(dashboard['usageCosts']['unpriced'],40)
        self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],0)
        parent=self.db.execute("SELECT json_extract(proof,'$.parent') FROM sources WHERE url LIKE '%/minutes'").fetchone()[0]
        self.assertEqual(L.get(self.db,'sources',parent)['url'],'https://example.test/board')

    def test_explore_uses_verified_saved_menus_without_forcing_current_pages(self):
        def page(url,raw,status='ready'):
            with self.db:
                source=L.add_source(self.db,CITY,'register',url,'Saved',[],[],'fixture',{},['example.test'])
            intake.poll(self.db,L.get(self.db,'sources',source),lambda *_:(raw,dict(final_url=url,media='text/html')))
            with self.db:
                self.db.execute('UPDATE sources SET status=? WHERE id=?',(status,source))
            return source
        page(INDEX,b'<html>Home</html>')
        page(INDEX+'/private',b'<a href="/ignore">Paused link</a>','paused')
        saved=page(INDEX+'/extra',b'<a href="/active">New index</a><a href="/2020">Old 2020</a>')
        spec=self.explore_spec(start=2025,end=2025)
        result=self.command('preview',spec=spec,cities=[CITY])
        self.assertFalse(result['rows'][0]['skip'])
        self.assertEqual(result['counts']['register'],0)
        run=self.start(**spec)
        def choose(s,packet):
            self.assertEqual(packet['registers'],[dict(id=-1,title='New index')])
            return dict(routes=[-1],aliases=[],tokens=23)
        def menu(row,hosts):
            self.assertEqual(row['url'],'https://example.test/active')
            return b'<a href="/active">Self</a>',dict(final_url=row['url'],media='text/html')
        with patch.object(intake,'fetch',side_effect=menu) as get,patch.object(runs.exploration,'signed_plan',side_effect=choose) as calls:
            for _ in range(8):
                if not self.manager.tick(self.control):break
        job=self.job(run)
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual((calls.call_count,get.call_count),(1,1))
        route=job['plan']['routes'][0]
        self.assertEqual(json.loads(L.get(self.db,'sources',route)['proof'])['parent'],saved)
        self.assertFalse(self.db.execute("SELECT 1 FROM issues WHERE entity='source' AND ref=?",(route,)).fetchone())

    def test_explore_paused_source_during_planning_cannot_add_routes(self):
        run=self.start(**self.explore_spec())
        def pause(*_):
            with self.db:
                self.db.execute("UPDATE sources SET status='paused' WHERE url=?",(INDEX,))
            return dict(routes=[-1],aliases=[],tokens=23)
        with patch.object(intake,'fetch',return_value=(DATA,dict(final_url=INDEX,media='text/html'))),patch.object(
                runs.exploration,'signed_plan',side_effect=pause) as planner:
            for _ in range(6):
                if not self.manager.tick(self.control):break
        self.assertEqual(planner.call_count,1)
        self.assertFalse(self.db.execute("SELECT 1 FROM sources WHERE origin='publisher_navigation'").fetchone())
        self.assertIn('Navigation source changed',self.job(run)['message'])

    def test_resume_interrupted_signed_discovery_requires_current_step(self):
        i=self.start(**MODEL,workflow='complete',lanes=['register','file'],mode='new',seed=INDEX)
        plan=dict(discovery=dict(rounds=1,nextRound=True),routes=[],aliases=[])
        with self.control:
            self.control.execute("UPDATE runs SET status='paused',plan=? WHERE id=?",(L.encode(plan),i))
            for status in ('ok','ok','interrupted'):
                step=runs.log(self.control,{'id':i,'pass':1},'codex',None,'fixture',status,{})
        job=self.job(i)
        self.assertFalse(job['resumeBlocked'])
        self.assertEqual(job['retryDiscovery'],step)
        for approvals in ({},{str(i):step-1}):
            with self.assertRaisesRegex(ValueError,'confirm the interrupted'):
                self.command('resume',batch=i,retryDiscovery=approvals)
        self.command('resume',batch=i,retryDiscovery={str(i):step})
        self.assertEqual(self.job(i)['status'],'queued')
        self.assertEqual([r[0] for r in self.control.execute(
            'SELECT status FROM steps WHERE run=? ORDER BY id',(i,))],['ok','ok','retry_authorized'])
        self.command('pause',batch=i)
        self.assertNotIn('retryDiscovery',self.job(i))
        self.command('resume',batch=i)

    def test_explore_forbids_other_lanes_and_unconfirmed_later_request(self):
        spec=self.explore_spec()
        for changes in (dict(lanes=['register','file']),dict(workflow='scheduled'),dict(onlySeed=True),dict(seed='')):
            with self.assertRaises(ValueError):
                self.start(**dict(spec,**changes))
        i=self.start(**spec)
        with self.control:
            plan=dict(rounds=1,nextRound=True,routes=[],aliases=[])
            self.control.execute("UPDATE runs SET status='paused',plan=? WHERE id=?",(L.encode(plan),i))
            for status in ('ok','interrupted'):
                runs.log(self.control,{'id':i,'pass':1},'codex',None,'fixture',status,{})
        self.assertIn('Exploration was interrupted',self.job(i)['resumeBlocked'])
        with self.assertRaisesRegex(ValueError,'interrupted'):
            self.command('resume',id=i,city=CITY)

    @patch.object(api_plan,'HTTPSConnection')
    def test_explore_api_bound_and_billing(self,conn):
        spec=self.explore_spec(provider='responses',model=api_plan.MODEL,budgetCents=12)
        args=dict(spec=spec,cities=[CITY],allowAPI=True,apiKey='sk-'+'fixture'*4,availableCents=12)
        self.assertEqual(self.command('preview',spec=spec,cities=[CITY])['reserve'],12)
        with self.assertRaises(ValueError):
            self.command('start',**dict(args,availableCents=11))
        i=self.command('start',**args)['id']
        response=conn.return_value.getresponse.return_value
        response.status=200
        def reply(*_):
            self.assertEqual(runs.batch_budget(self.control,i)['held'],30_000_000)
            return L.encode(dict(status='completed',model=api_plan.MODEL,usage=dict(input_tokens=100,output_tokens=20),
                        output=[dict(type='message',content=[dict(type='output_text',text='{"aliases":[],"routes":[-1]}')])])).encode()
        response.read.side_effect=reply
        def fetch(row,hosts):
            return b'<a href="/page%d">Minutes</a>'%row['id'],dict(final_url=row['url'],media='text/html')
        with patch.object(intake,'fetch',side_effect=fetch) as get:
            for _ in range(22):
                if not self.manager.tick(self.control):
                    break
        job=self.job(i)
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual((get.call_count,response.read.call_count),(5,4))
        self.assertEqual((job['input_tokens'],job['output_tokens']),(400,80))
        self.assertEqual(job['charges']['total']['usd'],660000)
        self.assertEqual(job['budget']['spent'],660000)
        self.assertEqual(job['budget']['held'],0)
        self.assertEqual(runs.activity(self.control)['usage']['calls'],4)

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
        self.assertEqual(self.job(group['ids'][1])['status'],'queued')
        self.assertEqual(runs.activity(self.control)['usage'],dict(inputs=9,outputs=2400,calls=1))
        self.manager=runs.Manager()
        self.assertEqual(runs.activity(self.control)['usage']['calls'],1)

    def test_codex_hold_applies_to_unfunded_fallback_only(self):
        spec=dict(agentReview=True,classModel='gpt-6.2-sol',codexFallback=True)
        hold='Codex authorization unavailable'
        self.assertTrue(runs.classification_waits_for_codex(spec,hold,True))
        self.assertFalse(runs.classification_waits_for_codex(spec,hold,False))
        self.assertFalse(runs.classification_waits_for_codex(spec,'',True))
        self.assertTrue(runs.classification_waits_for_codex(
            dict(spec,classModel=scope.AGENT_CODEX_MODEL),hold))
        self.assertFalse(runs.classification_waits_for_codex(
            dict(spec,codexFallback=False),hold,True))

    def test_quick_status_does_not_read_historical_receipts(self):
        ident=self.start()
        full=runs.activity(self.control)
        with patch.object(runs.run_costs,'breakdown',side_effect=AssertionError), \
             patch.object(runs.run_costs,'reported',side_effect=AssertionError):
            quick=runs.activity(self.control,costs=False)
        self.assertIsNone(quick['usageCosts'])
        for key in ('usage','budgets','credit','active','groups'):
            self.assertEqual(quick[key],full[key])
        job=next(j for j in quick['runs'] if j['id']==ident)
        self.assertNotIn('charges',job)
        self.assertIn('charges',full['runs'][0])

    def test_batch_poll_uses_only_selected_steps_without_global_accounting(self):
        a=self.start()
        self.start(OTHER)
        with self.control:
            runs.log(self.control,{'id':a,'pass':1},'register',1,'Index','ok',dict(added=3))
        full=self.job(a)
        with patch.object(runs.run_costs,'reported',side_effect=AssertionError):
            data=runs.batch_activity(self.control,a)
        self.assertEqual([j['id'] for j in data['runs']],[a])
        for key in ('counts','failures','used','results'):
            self.assertEqual(data['runs'][0][key],full[key])
        self.assertEqual(data['progress']['links'],3)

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

    def test_change_models_on_resume(self):
        self.manager.models.append(dict(name='other',efforts=['medium']))
        spec=dict(lanes=['register','classify'],workflow='complete',model='fixture',effort='low',
                  classModel='codex:fixture',classEffort='low',reviewBeforeMerge=True)
        with patch.object(codex_plan,'models',return_value=self.manager.models):
            group=self.command('start',cities=[CITY,OTHER],spec=spec,allowCodex=True,shareOriginals=True,allowStore=False)
        a,b=group['ids']
        self.command('pause',batch=a)
        stamps={str(i):self.job(i)['updated'] for i in (a,b)}
        changes=dict(model=dict(name='other',effort='medium'),classModel=dict(name='other',effort='medium'))
        args=dict(batch=a,modelChanges=changes,modelSnapshot=stamps,allowCodex=True)
        for bad in (dict(allowCodex=False),dict(modelSnapshot={str(a):stamps[str(a)]}),
                    dict(modelChanges=dict(classModel=dict(name='other',effort='low'))),
                    dict(modelChanges=dict(classModel=dict(name='gpt-5.4',effort='high')))):
            with self.assertRaises(ValueError):
                self.command('resume',**{**args,**bad})
            for i in (a,b):
                self.assertEqual(self.job(i)['status'],'paused')
                self.assertEqual(self.job(i)['spec']['model'],'fixture')
        self.command('resume',**args)
        for i in (a,b):
            current=self.job(i)['spec']
            self.assertEqual((current['model'],current['classModel'],current['classEffort'],current['effort']),
                             ('other','codex:other','medium','medium'))
            self.assertTrue(current['reviewBeforeMerge'])
            self.assertEqual(self.control.execute("SELECT count(*) FROM transcript WHERE run=? AND event='Models changed'",(i,)).fetchone()[0],1)
        self.command('pause',id=a,city=CITY)
        self.command('resume',id=a,city=CITY,allowCodex=True,modelSnapshot={str(a):self.job(a)['updated']},
                     modelChanges=dict(classModel=dict(name='fixture',effort='low')))
        self.assertEqual(self.job(a)['spec']['classModel'],'codex:fixture')
        self.assertEqual(self.job(b)['spec']['classModel'],'codex:other')

    def test_planner_change_respects_budget_and_plan(self):
        args=self.api_args()
        group=self.command('start',**args)
        a,b=group['ids']
        self.command('pause',batch=a)
        args=dict(id=a,city=CITY,modelSnapshot={str(a):self.job(a)['updated']},allowAPI=True,
                  modelChanges=dict(model=dict(name='gpt-5.4',effort='medium')))
        with self.assertRaises(ValueError):
            self.command('resume',availableCents=6,**args)
        with self.control:
            self.control.execute('UPDATE runs SET plan=? WHERE id=?',('{"routes":[]}',a))
        self.assertNotIn('model',self.job(a)['editableModels'])
        with self.assertRaises(ValueError):
            self.command('resume',availableCents=100,**args)
        self.assertEqual(self.job(a)['spec']['model'],api_plan.MODEL)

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

    def test_shared_credit_during_search_and_restart(self):
        args=self.api_args()
        group=self.command('start',**args,creditRevision=0)
        snapshot=runs.api_credit(self.control)
        self.assertEqual(snapshot['available'],60_000_000)
        self.manager=runs.Manager()
        self.command('resume',batch=group['batch'],allowAPI=True,apiKey=args['apiKey'],
                     creditRevision=1,availableCents=6)
        with self.control:
            self.control.execute("INSERT INTO steps(run,pass,lane,status) VALUES(1,1,'codex','active')")
        self.assertEqual(runs.credit_left(self.control),30_000_000)
        with self.control:
            self.control.execute('INSERT INTO api_usage VALUES(1,30,12)')
        self.assertEqual(runs.credit_left(self.control),60_000_000-30*750-12*4500)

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
    def test_search_authentication_pause_and_resume(self,connection):
        args=self.api_args()
        group=self.command('start',**args)
        response=connection.return_value.getresponse.return_value
        response.status=401
        self.tick()
        self.assertFalse(self.manager.tick(self.control))
        self.assertFalse(self.manager.keys)
        self.assertEqual(connection.call_count,1)
        self.assertEqual(runs.batch_budget(self.control,group['batch'])['held'],0)
        for i in group['ids']:
            job=self.job(i)
            self.assertEqual(job['status'],'paused')
            self.assertFalse(job['resumeBlocked'])
            self.assertIn('OpenAI HTTP 401',job['message'])
        with self.assertRaisesRegex(ValueError,'temporary API key'):
            self.command('resume',batch=group['batch'])
        replacement='sk-'+'replacement'*3
        self.command('resume',batch=group['batch'],apiKey=replacement,allowAPI=True,availableCents=6)
        response.status=200
        content=dict(type='output_text',text=json.dumps(dict(aliases=['biblioteca'],routes=[])))
        response.read.return_value=json.dumps(dict(status='completed',model=api_plan.MODEL,
            output=[dict(type='message',content=[content])],usage=dict(input_tokens=50,output_tokens=10))).encode()
        self.tick()
        self.assertEqual(connection.return_value.request.call_args.kwargs['headers']['Authorization'],'Bearer '+replacement)
        self.assertTrue(any(self.job(i)['plan'] for i in group['ids']))
        self.assertNotIn(replacement,json.dumps(runs.activity(self.control)))

    def test_investigation_auth_keeps_completed_search(self):
        args=self.api_args()
        args.update(cities=[CITY],availableCents=13)
        args['spec'].update(investigator='gpt-5.4',workflow='complete')
        i=self.command('start',**args)['id']
        plan=dict(aliases=[],routes=[],investigate_now=True)
        with self.control:
            self.control.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(plan),i))
            self.control.execute('INSERT INTO api_usage VALUES(?,30,12)',(i,))
        with patch.object(api_plan,'plan',side_effect=api_plan.AuthenticationError(api_plan.AUTH_PAUSE)):
            self.tick()
        self.assertEqual(self.job(i)['status'],'paused')
        self.assertFalse(self.job(i)['resumeBlocked'])
        self.command('resume',id=i,city=CITY,apiKey='sk-'+'replacement'*3,allowAPI=True,availableCents=13)
        with patch.object(api_plan,'plan',return_value=dict(aliases=[],routes=[],lead='Fixture')) as call:
            self.tick()
        self.assertEqual(call.call_args.args[0]['model'],'gpt-5.4')
        self.assertIn('followup',self.job(i)['plan'])

    def test_opt_in_keychain_replacement(self):
        import dashboard
        ref='mac-'+'A'*43
        key=self.api_args()['apiKey']
        with patch.object(dashboard.mac_key,'lookup',return_value=True) as lookup:
            result=dashboard.tab_key(dict(action='saveMacKey',tabRef=ref,replaceSaved=True,apiKey=key))
            lookup.assert_called_once_with(ref,replacement=key)
            self.assertEqual(result,dict(tabRef=ref))
            lookup.return_value=None
            with self.assertRaisesRegex(ValueError,'no longer exists'):
                dashboard.tab_key(dict(action='saveMacKey',tabRef=ref,replaceSaved=True,apiKey=key))

    @patch('api_retry.time.sleep',lambda _:None)
    @patch.object(api_plan,'HTTPSConnection')
    def test_api_first_planner_distinguishes_quota_from_throttle_and_invalid_access(self,connection):
        args=self.api_args()
        spec=dict(args['spec'],_searchFallback=True)
        response=connection.return_value.getresponse.return_value
        for status,code,kind in [(401,'invalid_api_key',api_plan.AuthenticationError),
                                 (403,'permission_denied',api_plan.AuthenticationError),
                                 (402,'unknown',api_plan.AccessRejected),
                                 (429,'rate_limit_exceeded',api_plan.AccessRejected),
                                 (429,'insufficient_quota',api_plan.CreditExhausted),
                                 (402,'credit_balance_exhausted',api_plan.CreditExhausted),
                                 (429,None,api_plan.AccessRejected),
                                 (503,'insufficient_quota',api_plan.BatchError)]:
            with self.subTest(status=status,code=code):
                response.status=status
                response.read.return_value=L.encode(dict(error=dict(code=code))) if code else b'not JSON'
                with self.assertRaises(api_plan.BatchError) as error:
                    api_plan.plan(spec,dict(registers=[]),args['apiKey'],lambda *_:self.fail('No model receipt'))
                self.assertIs(type(error.exception),kind)
                self.assertNotIn(args['apiKey'],str(error.exception))

    def test_finished_municipality_cannot_report_a_missing_key_for_a_connected_batch(self):
        a,b=self.command('start',**self.api_args())['ids']
        self.command('pause',batch=a)
        with self.control:
            self.control.execute("UPDATE runs SET status='finished' WHERE id=?",(b,))
        self.manager.keys.pop(b)
        data=runs.activity(self.control)
        self.manager.funding_status(self.control,data)
        jobs={j['id']:j for j in data['runs']}
        self.assertTrue(jobs[a]['needsKey'])
        self.assertFalse(jobs[b]['needsKey'])
        self.assertFalse(any(j['keyMissing'] for j in jobs.values()))
        self.manager.keys.pop(a)
        self.manager.funding_status(self.control,data)
        self.assertTrue(jobs[a]['keyMissing'])
        self.assertFalse(jobs[b]['keyMissing'])

    def test_forget_removes_only_the_saved_restart_binding(self):
        import dashboard
        args=self.api_args()
        ref='mac-'+'B'*43
        spoofed=dict(args,action='start',_macRef=ref,restoreKey=True)
        dashboard.tab_key(spoofed)
        self.assertNotIn('_macRef',spoofed)
        key=args.pop('apiKey')
        args.update(action='start',tabRef=ref,restoreKey=True)
        with patch.object(dashboard.mac_key,'lookup',return_value=key):
            dashboard.tab_key(args)
            group=self.manager.command(self.db,args)
            self.command('pause',batch=group['batch'])
            self.assertEqual(self.control.execute('SELECT count(*) FROM run_keychain').fetchone()[0],2)
            dashboard.tab_key(dict(action='forgetKey',tabRef=ref))
            self.assertFalse(self.control.execute('SELECT 1 FROM run_keychain').fetchone())
            self.assertEqual(len(self.manager.keys),2)
            self.assertFalse(runs.Manager().keys)

    def test_invalid_key_cannot_reconnect_or_erase_a_different_credential(self):
        key=self.api_args()['apiKey']
        group=self.command('start',**self.api_args())
        a,b=group['ids']
        self.command('pause',id=b,city=self.job(b)['city'])
        self.manager.keys[b]='sk-'+'replacement'*3
        with self.control:
            runs.bind_access(self.control,[a],dict(_macRef='mac-'+'a'*43))
            runs.bind_access(self.control,[b],dict(_macRef='mac-'+'b'*43))
        prior=self.job(b)['message']
        with patch.object(api_plan,'plan',side_effect=api_plan.AuthenticationError(api_plan.AUTH_PAUSE)):
            self.tick()
        self.assertNotIn(a,self.manager.keys)
        self.assertNotEqual(self.manager.keys[b],key)
        self.assertEqual(self.job(b)['message'],prior)
        self.assertEqual([x[0] for x in self.control.execute('SELECT run FROM run_keychain')],[b])
        with patch.object(runs.mac_key,'lookup',return_value=self.manager.keys[b]):
            self.assertEqual(set(runs.Manager().keys),{b})

    def test_restore_legacy_search_authentication(self):
        args=self.api_args()
        group=self.command('start',**args)
        with patch.object(api_plan,'plan',side_effect=api_plan.BatchError(api_plan.LEGACY_AUTH)):
            self.tick()
        i=next(i for i in group['ids'] if self.job(i)['message']==api_plan.LEGACY_AUTH)
        self.assertTrue(self.job(i)['restorable'])
        with self.control:
            self.control.execute('INSERT INTO api_usage VALUES(?,30,12)',(i,))
            self.assertFalse(self.job(i)['restorable'])
            self.control.execute('DELETE FROM api_usage WHERE run=?',(i,))
        self.command('restore',batch=group['batch'],ids=[i])
        self.assertEqual(self.job(i)['status'],'paused')
        self.assertFalse(self.job(i)['resumeBlocked'])
        self.assertEqual(runs.batch_budget(self.control,group['batch'])['held'],0)

    @patch.object(api_plan,'HTTPSConnection')
    def test_api_quota_error_stops_pending_requests(self,connection):
        args=self.api_args()
        response=connection.return_value.getresponse.return_value
        response.status=429
        response.read.return_value=b'{"error":{"code":"insufficient_quota"}}'
        group=self.command('start',**args)
        self.tick()
        self.assertFalse(self.manager.tick(self.control))
        self.assertEqual(connection.call_count,1)
        response.read.assert_called_once_with(65536)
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

    def test_future_collection_waits_and_stops_at_last_pass(self):
        start=int(time.time())+3600
        args=dict(workflow='calendar',startAt=start,passes=2,minutes=30,lanes=['register'])
        for value in (0,True,'tomorrow',start-4000):
            with self.assertRaisesRegex(ValueError,'future date'):
                self.start(**dict(args,startAt=value))
        self.assertFalse(self.command('preview',spec=args,cities=[CITY])['rows'][0]['skip'])
        i=self.start(**args)
        self.assertFalse(self.manager.tick(self.control))
        self.command('pause',id=i,city=CITY)
        self.command('resume',id=i,city=CITY)
        self.assertEqual(self.job(i)['due'],start)
        self.assertFalse(self.manager.tick(self.control))
        with patch.object(time,'time',return_value=start+1):
            self.tick()
            self.assertEqual(self.job(i)['status'],'waiting')
            self.assertEqual(self.job(i)['due'],start+1800)
            self.command('pause',id=i,city=CITY)
            self.command('resume',id=i,city=CITY)
            self.assertFalse(self.manager.tick(self.control))
        with patch.object(time,'time',return_value=start+1801):
            self.tick()
            self.assertEqual(self.job(i)['pass'],2)
            self.assertEqual(self.job(i)['status'],'finished')
            self.assertFalse(self.manager.tick(self.control))

    def test_future_collection_restart_and_cancel(self):
        start=int(time.time())+3600
        i=self.start(workflow='calendar',startAt=start)
        self.manager.shutdown()
        self.manager=runs.Manager()
        self.addCleanup(self.manager.shutdown)
        self.assertEqual(self.job(i)['due'],start)
        self.command('stop',id=i,city=CITY)
        with patch.object(time,'time',return_value=start+1):
            self.assertFalse(self.manager.tick(self.control))
        self.assertEqual(self.job(i)['status'],'stopped')

    def test_calendar_missed_start_and_overlap_do_not_catch_up(self):
        start=int(time.time())+3600
        i=self.start(workflow='calendar',startAt=start,passes=2,minutes=5,lanes=['register'])
        self.manager.shutdown()
        with patch.object(time,'time',return_value=start+600):
            self.manager=runs.Manager()
            self.addCleanup(self.manager.shutdown)
            self.assertEqual(self.job(i)['status'],'paused')
            self.assertFalse(self.manager.tick(self.control))
            self.command('resume',id=i,city=CITY)
            self.tick()
            self.assertEqual(self.job(i)['status'],'paused')
            self.assertEqual(self.job(i)['pass'],1)
            self.assertFalse(self.manager.tick(self.control))

    def test_calendar_single_run_never_repeats(self):
        start=int(time.time())+600
        i=self.start(workflow='calendar',startAt=start,lanes=['register'])
        with patch.object(time,'time',return_value=start):
            self.tick()
            self.assertEqual(self.job(i)['status'],'finished')
            self.assertFalse(self.manager.tick(self.control))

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

    def test_codex_transport_error_keeps_status_only(self):
        client=codex_plan.Client(None,lambda:None)
        client.call=lambda name,p: {'thread':{'id':'ours'}} if name=='thread/start' else {'turn':{'id':'active'}}
        error=dict(message='private message',codexErrorInfo=dict(responseStreamDisconnected=dict(
                   httpStatusCode=503,additionalDetails='private text')))
        client.read=lambda:dict(method='turn/completed',params=dict(threadId='ours',turn=dict(
                            id='active',status='failed',error=error)))
        with self.assertRaises(codex_plan.IncompleteTurn) as failed:
            client.turn('/tmp',MODEL,{})
        self.assertIn('responseStreamDisconnected HTTP 503',str(failed.exception))
        self.assertNotIn('private',str(failed.exception))
        error['codexErrorInfo']='unauthorized'
        with self.assertRaises(codex_plan.AccessUnavailable):
            client.turn('/tmp',MODEL,{})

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
