"""Regression tests for Desk admission, interruptions and ambiguous submissions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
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

    def test_explicit_access_and_approval(self):
        disabled=runs.Manager()
        self.addCleanup(disabled.shutdown)
        with self.assertRaisesRegex(ValueError,'disabled'):
            disabled.command(self.db,self.body)
        for change in [dict(reviewBeforeMerge=False),dict(classEffort='medium'),dict(budgetCents=0)]:
            with self.assertRaises(ValueError):
                self.m.command(self.db,dict(self.body,spec=dict(self.spec,**change)))
        for change in [dict(allowAPI=False),dict(allowStore=True),dict(shareOriginals=False)]:
            with self.assertRaises(ValueError):
                self.m.command(self.db,dict(self.body,**change))
        self.assertFalse(self.ctrl.execute('select 1 from runs').fetchone())

    def test_one_balance_for_two_municipalities(self):
        self.spec['budgetCents']=100
        self.m.command(self.db,dict(self.body,cities=['Karmiel','Ashdod']))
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

    def test_limit_is_not_an_upfront_charge(self):
        self.spec['budgetCents']=5000
        body=dict(self.body,availableCents=1,creditRevision=0)
        preview=self.m.command(self.db,dict(body,action='preview'))
        self.assertEqual(preview['reserve'],1)
        with self.assertRaises(ValueError):
            self.m.command(self.db,dict(body,availableCents=0))
        self.m.command(self.db,body)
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
        self.m.command(self.db,dict(self.body,availableCents=100))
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
            self.m.command(self.db,dict(self.body,cities=[city],availableCents=100))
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

    def test_lost_acknowledgement_and_restart(self):
        self.m.command(self.db,self.body)
        with patch.object(F.Provider,'create_response',side_effect=OSError('lost reply')) as send:
            self.m.tick(self.ctrl)
            self.assertEqual(send.call_count,1,self.status())
            self.assertEqual(self.status()[0],'paused')
            self.assertFalse(self.m.keys)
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
            self.assertEqual(self.status()[0],'paused',self.status())
            self.assertEqual(send.call_count,1)
            m.command(self.db,dict(action='stop',id=1,city='Karmiel'))
            self.assertEqual(self.status()[0],'stopped')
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
            self.m.command(self.db,dict(action='resume',id=1,city='Karmiel',**self.auth))
            self.m.tick(self.ctrl)
            self.assertEqual(runs.batch_budget(self.ctrl,1),first)
            self.assertEqual(send.call_count,1)

    def test_stop_before_admission_releases_claim(self):
        self.spec['budgetCents']=1
        self.m.command(self.db,self.body)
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
