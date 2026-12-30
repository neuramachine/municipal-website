"""Regression tests for Desk admission, interruptions and ambiguous submissions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier, Event
import unittest
from unittest.mock import patch

import ledger as L
import runs
from . import collection_run as F, run_check as U


class ManagedReview(unittest.TestCase):
    supervised=False

    def setUp(self):
        self.db,_,_,_=self.enterContext(U.fixture())
        self.i=U.T.NEW
        self.m=runs.Manager(field_runs=not self.supervised,supervised_agent=self.supervised)
        self.addCleanup(self.m.shutdown)
        self.ctrl=self.enterContext(closing(runs.database()))
        self.enterContext(patch.object(F.transport.API,'call',side_effect=AssertionError('Network disabled')))
        self.enterContext(patch.object(F.Provider,'count',return_value=10000))
        self.auth=dict(allowAPI=True,availableCents=1000,apiKey='sk-'+'offline'*4)
        self.spec=dict(city='Karmiel',lanes=['classify'],fieldReview=True,reviewBeforeMerge=True,
                       completeArchive=True,sectional=True,classModel='gpt-6.2-sol',classEffort='low',
                       budgetCents=500,workflow='complete',grantUntil='2099-01-01',start=2020,end=2027)
        self.body=dict(action='start',spec=self.spec,cities=['Karmiel'],shareOriginals=True,
                       allowStore=False,**self.auth)

    def status(self):
        return tuple(self.ctrl.execute('select status,message from runs where id=1').fetchone())

    def capped_launch(self, body):
        # Only select the pre-change terms at preview/start. Exercise the real
        # reservations, receipts and restart logic against the saved terms.
        with patch.object(runs, 'collection_classification', return_value=False):
            result=self.m.command(self.db,body)
        if body['action']=='start':
            self.assertFalse(runs.batch_budget(self.ctrl,result['batch'])['unlimitedClassification'])
        return result

    def test_new_classification_accounts_even_without_a_monetary_cap(self):
        self.spec['budgetCents']=0
        body=dict(self.body,availableCents=0)
        self.assertEqual(self.m.command(self.db,dict(body,action='preview'))['reserve'],0)
        self.m.command(self.db,body)
        with self.ctrl:
            self.ctrl.execute("INSERT INTO field_work(item,run,revision,sha,status) VALUES(1,1,1,'sha','active')")
        F.reserve(self.ctrl,1,1,100_000_000,runs.funded_budget)
        budget=runs.batch_budget(self.ctrl,1)
        self.assertTrue(budget['unlimitedClassification'])
        self.assertEqual((budget['held'],budget['limitedSpend']),(100_000_000,0))
        self.assertEqual(runs.api_credit(self.ctrl)['held'],100_000_000)
        with patch.object(runs.api_plan,'cutoff_reached',return_value=True),self.assertRaises(F.NoFunds):
            F.reserve(self.ctrl,1,1,200_000_000,runs.funded_budget)
        self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],100_000_000)

    def test_explicit_access_and_approval(self):
        disabled=runs.Manager()
        self.addCleanup(disabled.shutdown)
        with self.assertRaisesRegex(ValueError,'disabled'):
            disabled.command(self.db,self.body)
        for change in [dict(reviewBeforeMerge=False),dict(classEffort='medium'),dict(budgetCents=-1)]:
            with self.assertRaises(ValueError):
                self.m.command(self.db,dict(self.body,spec=dict(self.spec,**change)))
        with self.assertRaisesRegex(ValueError,'spending limit'):
            self.capped_launch(dict(self.body,spec=dict(self.spec,budgetCents=0)))
        for change in [dict(allowAPI=False),dict(allowStore=True),dict(shareOriginals=False)]:
            with self.assertRaises(ValueError):
                self.m.command(self.db,dict(self.body,**change))
        self.assertFalse(self.ctrl.execute('select 1 from runs').fetchone())

    def test_parallel_review_allows_download_extraction_and_ledger_writes(self):
        for bad in (0,True,1.5,runs.MAX_WORKERS+1):
            with self.assertRaises(ValueError):
                self.m.command(self.db,dict(action='classificationLimit',classificationLimit=bad))
        def limit(n):
            self.m.command(self.db,dict(action='classificationLimit',classificationLimit=n))
            self.assertEqual(runs.activity(self.ctrl)['classificationLimit'],n)
        self.assertEqual(runs.activity(self.ctrl)['classificationLimit'],4)
        limit(1)
        self.m.command(self.db,self.body)
        spec=dict(self.spec,city='Ashdod',lanes=['register','file','process','classify'])
        self.m.command(self.db,dict(self.body,cities=['Ashdod'],spec=spec))
        entered,release=Event(),Event()
        cities=[]
        def review(worker,control,ledger,job,item,api,admit):
            cities.append(item['city'])
            if item['city']=='Karmiel':
                entered.set()
                if not release.wait(15):
                    raise AssertionError('Concurrent work stalled')
            raise F.DocumentHold('Offline response')
        def tick():
            with closing(runs.database()) as db:
                return self.m.tick(db)
        with patch.object(F,'execute',review),ThreadPoolExecutor(max_workers=1) as pool:
            first=pool.submit(tick)
            try:
                self.assertTrue(entered.wait(5),self.status())
                for _ in range(10):
                    if not self.m.tick(self.ctrl):
                        break
                waiting=self.ctrl.execute('SELECT message FROM runs WHERE id=2').fetchone()[0]
                self.assertIn('Waiting for classification (API and Codex) · 1/1',waiting)
                self.assertEqual(cities,['Karmiel'])
                limit(2)
                self.assertTrue(self.m.tick(self.ctrl))
                self.assertEqual(cities,['Karmiel','Ashdod'])
                self.assertEqual(self.db.execute("SELECT count(*) FROM items WHERE city='Ashdod' AND stage='held'").fetchone()[0],1)
                self.assertFalse(first.done())
            finally:
                release.set()
            self.assertTrue(first.result())
        self.assertFalse(self.m.slots)
        self.assertEqual(self.ctrl.execute("SELECT count(*) FROM field_work WHERE status='active'").fetchone()[0],0)

    def test_four_classifications_share_capacity_and_release_it_on_pause(self):
        cities=['Karmiel','Ashdod','Katzrin','Haifa','Tiberias']
        with self.db:
            for city in cities[1:]:
                self.db.execute("""INSERT INTO items(sha,city,url,title,hints,years,priority,media,stage,step,revision)
                    SELECT ?,?,url,title,hints,years,priority,media,stage,step,revision FROM items WHERE id=?""",
                    (L.sha(city.encode()),city,self.i))
        self.m.command(self.db,dict(action='workers',workers=5))
        self.m.command(self.db,dict(self.body,cities=cities))
        ready,release=Barrier(5),Event()
        def review(worker,control,ledger,job,item,api,admit):
            admit(10_000_000)
            ready.wait(timeout=10)
            release.wait(15)
            L.running()
            raise F.DocumentHold('Offline response')
        def tick(_):
            with closing(runs.database()) as db:
                return self.m.tick(db)
        with patch.object(F,'execute',review),ThreadPoolExecutor(max_workers=4) as pool:
            tasks=[pool.submit(tick,i) for i in range(4)]
            try:
                ready.wait(timeout=10)
                self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],40_000_000)
                self.assertTrue(self.m.tick(self.ctrl))
                self.assertFalse(self.m.tick(self.ctrl))
                self.assertEqual(len(self.m.deferred),1)
                self.assertEqual(list(self.m.slots.values()),['field-classify']*4)
                with closing(L.connect(L.ARCHIVE)) as arc,arc:
                    arc.execute('BEGIN IMMEDIATE')
                    arc.execute('CREATE TABLE parallel_write_check(i INTEGER)')
                self.m.command(self.db,dict(action='pause',id=1,city='Karmiel'))
            finally:
                release.set()
            self.assertTrue(all(t.result() for t in tasks))
        self.assertEqual(self.status()[0],'paused')
        self.assertFalse(self.m.slots)
        self.assertEqual(self.ctrl.execute("SELECT count(*) FROM runs WHERE status='queued'").fetchone()[0],4)

    def test_one_balance_for_two_municipalities(self):
        self.spec['budgetCents']=100
        self.capped_launch(dict(self.body,cities=['Karmiel','Ashdod']))
        with self.ctrl:
            self.ctrl.executemany("""INSERT INTO field_work(item,run,revision,sha,status)
                      VALUES(?,?,1,'fixture','active')""",[(1,1),(2,2)])
        barrier=Barrier(2)
        def admit(i):
            with closing(runs.database()) as conn:
                barrier.wait(timeout=5)
                try:
                    F.reserve(conn,1,i,700_000_000,runs.batch_budget)
                except F.Pause:
                    return False
                return True
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(admit,[1,2])),[True,False])
        self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],700_000_000)
        self.assertEqual(runs.batch_budget(self.ctrl,1)['left'],300_000_000)
        self.assertEqual(runs.api_credit(self.ctrl)['available'],9_300_000_000)
        with self.assertRaisesRegex(ValueError,'reserved'),self.ctrl:
            runs.adjust_budget(self.ctrl,dict(batch=1,cents=65,previous=100))

    def test_desk_snapshot_does_not_block_twenty_writers_or_overspend(self):
        self.spec['budgetCents']=100
        self.capped_launch(self.body)
        count=runs.MAX_WORKERS
        with self.ctrl:
            self.ctrl.executemany("""INSERT INTO field_work(item,run,revision,sha,status)
                    VALUES(?,1,1,'fixture','active')""",[(i,) for i in range(1,count+1)])
        barrier=Barrier(count)
        def admit(i):
            with closing(runs.database()) as db:
                db.execute('PRAGMA busy_timeout=2500')
                barrier.wait(timeout=10)
                try:
                    F.reserve(db,1,i,100_000_000,runs.batch_budget)
                except F.NoFunds:
                    return False
                return True
        # /api/runs retains one consistent read transaction while assembling its response.
        self.ctrl.execute('BEGIN')
        self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],0)
        with ThreadPoolExecutor(count) as pool:
            self.assertEqual(sum(pool.map(admit,range(1,count+1))),10)
        self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],0)
        self.ctrl.rollback()
        self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],1_000_000_000)
        self.assertGreaterEqual(self.ctrl.execute('PRAGMA synchronous').fetchone()[0],2)
        self.assertEqual(self.db.execute('PRAGMA journal_mode').fetchone()[0],'delete')

    def test_limit_is_not_an_upfront_charge(self):
        self.spec['budgetCents']=5000
        body=dict(self.body,availableCents=1,creditRevision=0)
        preview=self.capped_launch(dict(body,action='preview'))
        self.assertEqual(preview['reserve'],1)
        with self.assertRaises(ValueError):
            self.capped_launch(dict(body,availableCents=0))
        self.capped_launch(body)
        initial=runs.activity(self.ctrl)
        self.assertEqual(initial['budgets'][1]['left'],50_000_000_000)
        self.assertEqual(initial['credit']['available'],10_000_000)
        with patch.object(F.Provider,'create_response') as send:
            self.m.tick(self.ctrl)
            self.assertEqual(self.status()[0],'paused')
            self.assertIn('estimated API credit',self.status()[1])
            send.assert_not_called()
        self.m.command(self.db,dict(action='budget',batch=1,previous=5000,cents=6000))
        self.assertEqual(runs.credit_left(self.ctrl),10_000_000)
        self.m.command(self.db,dict(action='updateCredit',confirmed=True,availableCents=100,
                                   creditRevision=1,grantUntil=self.spec['grantUntil']))
        self.assertEqual(self.status()[0],'paused')
        self.assertEqual(runs.credit_left(self.ctrl),1_000_000_000)
        self.assertEqual(runs.batch_budget(self.ctrl,1)['limit'],6000)
        self.m.keys.clear()
        self.m.command(self.db,dict(action='resume',batch=1,**dict(self.auth,creditRevision=2,availableCents=100)))
        self.assertEqual(self.status()[0],'queued')
        self.assertEqual(runs.api_credit(self.ctrl)['revision'],2)

    def test_estimate_tracks_receipts_hidden_work_and_replaced_holds(self):
        self.capped_launch(dict(self.body,availableCents=100))
        with self.ctrl:
            self.ctrl.execute("""INSERT INTO field_work(item,run,revision,sha,status,spent,held,calls)
                          VALUES(1,1,1,'sha','active',150000000,500000000,1)""")
        F.reserve(self.ctrl,1,1,900_000_000,runs.funded_budget)
        self.assertEqual(runs.api_credit(self.ctrl)['available'],100_000_000)
        with self.assertRaisesRegex(F.Pause,'API credit'):
            F.reserve(self.ctrl,1,1,1_000_000_001,runs.funded_budget)
        with self.ctrl:
            self.ctrl.execute("UPDATE field_work SET spent=200000000,held=0,status='held'")
            self.ctrl.execute("UPDATE runs SET status='paused'")
        view=runs.activity(self.ctrl)
        self.assertEqual(view['budgets'][1]['documents'],1)
        self.assertEqual(view['credit']['available'],800_000_000)
        with self.ctrl:
            self.ctrl.execute("UPDATE runs SET status='finished'")
            self.ctrl.execute("INSERT INTO desk_settings VALUES('deleted-result:1',1)")
        hidden=runs.activity(self.ctrl)
        self.assertFalse(hidden['runs'])
        self.assertEqual(hidden['credit'],view['credit'])
        self.m.command(self.db,dict(self.body,cities=['Ashdod'],creditRevision=1))
        self.assertEqual(runs.api_credit(self.ctrl)['available'],800_000_000)

    def test_two_batches_cannot_spend_the_same_credit(self):
        for city in ('Karmiel','Ashdod'):
            self.capped_launch(dict(self.body,cities=[city],availableCents=100))
        with self.ctrl:
            self.ctrl.executemany("""INSERT INTO field_work(item,run,revision,sha,status)
                                  VALUES(?,?,1,'sha','active')""",[(1,1),(2,2)])
        barrier=Barrier(2)
        def admit(i):
            with closing(runs.database()) as conn:
                barrier.wait(timeout=5)
                try:
                    F.reserve(conn,i,i,600_000_000,runs.funded_budget)
                except F.Pause as exc:
                    self.assertIn('API credit',str(exc))
                    return False
                return True
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(admit,[1,2])),[True,False])
        self.assertEqual(runs.api_credit(self.ctrl)['available'],400_000_000)

    def test_credit_confirmation_rejects_stale_edits_and_keeps_unreported_work(self):
        self.assertEqual(runs.api_credit(self.ctrl)['revision'],0)
        self.m.command(self.db,self.body)
        with self.ctrl:
            self.ctrl.execute("""INSERT INTO field_work(item,run,revision,sha,status,spent,held)
                          VALUES(1,1,1,'sha','held',350000000,200000000)""")
        body=dict(action='updateCredit',confirmed=True,creditRevision=1,availableCents=80,
                  grantUntil=self.spec['grantUntil'])
        for change in (dict(confirmed=False),dict(availableCents=-1),dict(availableCents=True),
                       dict(grantUntil='2000-01-01'),dict(creditRevision=0)):
            with self.assertRaises(ValueError):
                self.m.command(self.db,dict(body,**change))
        self.m.command(self.db,body)
        with self.assertRaisesRegex(ValueError,'balance changed'):
            self.m.command(self.db,body)
        c=runs.api_credit(self.ctrl)
        self.assertEqual((c['used'],c['remaining'],c['available']),(0,800_000_000,600_000_000))
        with self.ctrl:
            self.ctrl.execute("UPDATE desk_settings SET value=1 WHERE name='credit-until'")
        self.assertTrue(runs.api_credit(self.ctrl)['expired'])
        self.assertEqual(runs.api_credit(self.ctrl)['available'],0)
        with self.assertRaisesRegex(ValueError,'expired'):
            self.m.command(self.db,dict(self.body,cities=['Ashdod']))

    def test_lost_acknowledgement_allows_next_document(self):
        with self.db:
            second=self.db.execute("""INSERT INTO items(sha,city,url,title,hints,years,priority,media,stage,step,revision,extraction)
                SELECT ?,city,url,title,hints,years,priority+5,media,stage,step,revision,extraction
                FROM items WHERE id=?""",('a'*64,self.i)).lastrowid
        self.m.command(self.db,self.body)
        with patch.object(F.Provider,'create_response',side_effect=BrokenPipeError('lost reply')) as send:
            self.m.tick(self.ctrl)
            reserved=runs.batch_budget(self.ctrl,1)['held']
            self.assertGreater(reserved,0,self.status())
            with patch.object(F,'execute',side_effect=F.DocumentHold('second document reviewed')) as review:
                self.m.tick(self.ctrl)
                self.assertEqual(review.call_count,1,self.status())
                self.assertEqual(review.call_args.args[4]['id'],second)
            self.assertEqual(send.call_count,1)
            self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],reserved)
            self.assertEqual(dict(self.ctrl.execute('select item,status from field_work')),
                             {self.i:'uncertain',second:'held'})

    def gateway(self,error,probe=None):
        self.m.command(self.db,self.body)
        with (patch.object(F.Provider,'create_response',side_effect=error) as send,
              patch.object(F.Provider,'call',side_effect=probe or AssertionError('Unexpected probe')) as check):
            self.m.tick(self.ctrl)
            self.assertEqual(send.call_count,1)
            if probe:check.assert_called_once_with('GET','models/gpt-6.2-sol')
            else:check.assert_not_called()
            hold=runs.batch_budget(self.ctrl,1)['held']
            self.assertGreater(hold,0)
            self.assertEqual(runs.batch_budget(self.ctrl,1)['spent'],0)
            self.assertEqual(L.get(self.db,'items',self.i)['step'],'initial')
        return hold

    def test_gateway_without_acknowledgement_never_repeats_a_paid_create(self):
        value=self.gateway(F.transport.RemoteError(520,'requesterror'),
                           lambda *args:dict(id='gpt-6.2-sol'))
        self.assertEqual(self.status()[0],'queued',self.status())
        self.assertEqual(self.ctrl.execute('select status from field_work').fetchone()[0],'uncertain')
        with patch.object(F.Provider,'create_response',side_effect=AssertionError('duplicate create')):
            self.m.tick(self.ctrl)
        self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],value)
        self.assertEqual(self.status()[0],'finished',self.status())

    def test_gateway_outage_still_pauses(self):
        self.gateway(F.transport.RemoteError(504,'gateway'),OSError('service unavailable'))
        self.assertEqual(self.status()[0],'paused',self.status())

    def test_gateway_wrong_model_still_pauses(self):
        self.gateway(F.transport.RemoteError(502,'gateway'),lambda *a:dict(id='unexpected'))
        self.assertEqual(self.status()[0],'paused',self.status())

    def test_server_error_with_provider_request_id_still_pauses(self):
        self.gateway(F.transport.RemoteError(502,'gateway','req_123'))
        self.assertEqual(self.status()[0],'paused',self.status())

    def test_second_unacknowledged_gateway_still_pauses(self):
        self.m.command(self.db,self.body)
        with self.ctrl:
            self.ctrl.execute("""INSERT INTO field_work(item,run,revision,sha,status,held)
                VALUES(999999,1,1,'other','uncertain',5000000)""")
        with (patch.object(F.Provider,'create_response',side_effect=F.transport.RemoteError(520,'gateway')) as send,
              patch.object(F.Provider,'call',side_effect=AssertionError('No second probe'))):
            self.m.tick(self.ctrl)
        self.assertEqual(send.call_count,1)
        self.assertEqual(self.status()[0],'paused',self.status())
        self.assertGreater(runs.batch_budget(self.ctrl,1)['held'],5000000)

    def test_lost_acknowledgement_and_restart(self):
        self.m.command(self.db,self.body)
        with patch.object(F.Provider,'create_response',side_effect=OSError('lost reply')) as send:
            self.m.tick(self.ctrl)
            self.assertEqual(send.call_count,1,self.status())
            self.assertEqual(self.status()[0],'queued',self.status())
            self.assertTrue(self.m.keys)
            reserved=runs.batch_budget(self.ctrl,1)['held']
            self.assertEqual(self.ctrl.execute('select status from field_work where item=?',(self.i,)).fetchone()[0],'uncertain')
            self.assertGreater(runs.batch_budget(self.ctrl,1)['held'],0)
            with self.assertRaises(ValueError):
                F.exclude_active(self.ctrl,self.i)
            with self.ctrl:
                self.ctrl.execute("update runs set status='running'")
            self.m.shutdown()
            m=runs.Manager(field_runs=not self.supervised,supervised_agent=self.supervised)
            self.addCleanup(m.shutdown)
            self.assertEqual(self.status()[0],'paused')
            with self.assertRaisesRegex(ValueError,'key'):
                m.command(self.db,dict(action='resume',id=1,city='Karmiel'))
            m.command(self.db,dict(action='resume',id=1,city='Karmiel',**self.auth))
            m.tick(self.ctrl)
            self.assertEqual(self.status()[0],'finished',self.status())
            self.assertEqual(send.call_count,1)
            self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],reserved)
            self.assertGreater(runs.batch_budget(self.ctrl,1)['held'],0)
            self.assertEqual(runs.batch_budget(self.ctrl,1)['spent'],0)
            self.assertEqual(L.get(self.db,'items',self.i)['step'],'initial')

    def test_invalidated_key_at_count_reuses_worker(self):
        self.m.command(self.db,self.body)
        with patch.object(F.Provider,'count',side_effect=F.transport.RemoteError(401,'token_invalidated')), \
             patch.object(F.Provider,'create_response') as send:
            self.m.tick(self.ctrl)
            send.assert_not_called()
        self.assertEqual(self.status()[0],'paused')
        self.assertIn('valid project key',self.status()[1])
        self.assertFalse(self.m.keys)
        self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],0)
        self.m.command(self.db,dict(action='resume',id=1,city='Karmiel',**self.auth))
        with patch.object(F.Provider,'create_response',side_effect=OSError('lost reply')) as send:
            self.m.tick(self.ctrl)
        self.assertEqual(send.call_count,1)
        self.assertGreater(runs.batch_budget(self.ctrl,1)['held'],0)

    def test_exhausted_project_balance_pauses_before_retry(self):
        self.m.command(self.db,self.body)
        error = F.transport.RemoteError(429,'credit_balance_exhausted','req_fixture')
        with patch.object(F.Provider,'create_response',side_effect=error) as send:
            self.m.tick(self.ctrl)
            self.assertEqual(self.status()[0],'paused')
            self.assertIn('credit_balance_exhausted',self.status()[1])
            self.assertIn('Billing',self.status()[1])
            self.assertEqual(send.call_count,1)
            row = self.ctrl.execute('select calls,spent,held from field_work').fetchone()
            self.assertEqual(tuple(row),(1,0,0))
            data = runs.run_costs.breakdown(self.ctrl,1,self.spec,{},(0,0))
            doc, = data['documents']
            self.assertEqual(doc.get('unknown',0),0)
            self.assertEqual(doc['rejected_before_inference'],1)
            self.assertEqual((doc['usd'],doc['reserved']),(0,0))
            with closing(F.A.open_managed(self.i)) as worker:
                saved = worker.execute('select state,cost,error from requests where job is not null').fetchone()
                self.assertEqual(tuple(saved),('error',0,str(error)))
                F.W.retry_unexecuted(worker)
                self.assertFalse(worker.execute('select 1 from retries').fetchone())
            self.m.command(self.db,dict(action='resume',id=1,city='Karmiel',**self.auth))
            self.m.tick(self.ctrl)
            self.assertEqual(send.call_count,1)
            self.assertEqual(L.get(self.db,'items',self.i)['step'],'review_failed')

    def test_bad_credentials_pause_batch(self):
        self.m.command(self.db,dict(self.body,cities=['Karmiel','Ashdod']))
        with patch.object(F.Provider,'create_response',side_effect=F.transport.RemoteError(401,'invalid_key')) as send:
            self.m.tick(self.ctrl)
            self.assertEqual(send.call_count,1,self.status())
            self.assertFalse(self.m.keys)
            self.assertEqual([r[0] for r in self.ctrl.execute('select status from runs')],['paused']*2)
            self.m.command(self.db,dict(action='resume',id=1,city='Karmiel',**self.auth))
            self.m.tick(self.ctrl)
            self.assertEqual(send.call_count,1)
            self.assertEqual(L.get(self.db,'items',self.i)['step'],'review_failed',self.status())

    def test_terminal_reply_without_usage_never_frees_credit(self):
        self.spec['budgetCents']=100
        self.m.command(self.db,self.body)
        def incomplete(job,rid,body,mode):
            return dict(id='resp_unknown',status='failed',metadata=dict(desk_candidate=job,request=rid),
                        service_tier='default',background=False), 'req_missing_usage'
        with patch.object(F.Provider,'create_response',side_effect=incomplete) as send:
            self.m.tick(self.ctrl)
            self.assertEqual(self.status()[0],'paused')
            first=runs.batch_budget(self.ctrl,1)
            self.assertGreater(first['held'],0)
            data = runs.run_costs.breakdown(self.ctrl,1,self.spec,{},(first['spent'],first['held']))
            doc, = data['documents']
            self.assertGreater(doc['unknown'],0)
            self.assertEqual(doc.get('rejected_before_inference',0),0)
            self.assertEqual(doc['reserved'],first['held'])
            self.m.command(self.db,dict(action='resume',id=1,city='Karmiel',**self.auth))
            self.m.tick(self.ctrl)
            self.assertEqual(runs.batch_budget(self.ctrl,1),first)
            self.assertEqual(send.call_count,1)

    def test_stop_before_admission_releases_claim(self):
        self.spec['budgetCents']=1
        self.capped_launch(self.body)
        with patch.object(F.Provider,'create_response') as send:
            self.m.tick(self.ctrl)
            self.assertIn('Insufficient',self.status()[1])
            self.m.command(self.db,dict(action='stop',id=1,city='Karmiel'))
            F.exclude_active(self.ctrl,self.i)
            send.assert_not_called()
            self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],0)

    def test_saved_history_is_bound_to_the_original_run(self):
        self.m.command(self.db,dict(action='start',spec=dict(city='Karmiel',lanes=['file'],workflow='complete')))
        with self.ctrl:
            self.ctrl.execute("UPDATE runs SET status='finished' WHERE id=1")
            self.ctrl.execute("""INSERT INTO steps(run,pass,lane,status,detail)
                                 VALUES(1,1,'file','ok',?)""",(L.encode(dict(item=self.i)),))
        self.spec.update(history='run:1',lanes=['process','classify','store'])
        self.assertEqual(self.m.specs(self.db,self.body)[0]['_items'],[self.i])
        with self.assertRaisesRegex(ValueError,'outside selected history'):
            self.m.specs(self.db,dict(self.body,cities=['Ashdod']))
        self.m.command(self.db,self.body)
        with patch.object(F.Provider,'create_response',side_effect=F.transport.RemoteError(422,'invalid_file')) as send:
            self.m.tick(self.ctrl)
            self.assertEqual(send.call_count,1)
        item=L.get(self.db,'items',self.i)
        info=U.dashboard.classification_job(self.ctrl,item)
        self.assertEqual((info['run'],info['status']),(2,'failed'))
        self.assertIn('HTTP 422',info['message'])
        self.assertEqual(self.m.specs(self.db,self.body)[0]['_items'],[])

    def test_missing_receipts_cannot_release_or_repeat_a_reservation(self):
        self.m.command(self.db,self.body)
        with self.ctrl:
            F.claim(self.ctrl,1,L.get(self.db,'items',self.i))
        F.reserve(self.ctrl,1,self.i,800_000_000,runs.batch_budget)
        with patch.object(F.Provider,'create_response') as send:
            self.m.tick(self.ctrl)
            self.assertIn('Missing worker history',self.status()[1])
            self.m.command(self.db,dict(action='stop',id=1,city='Karmiel'))
            self.assertEqual(runs.batch_budget(self.ctrl,1)['held'],800_000_000)
            send.assert_not_called()
