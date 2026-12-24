"""No provider or archive access. Exercise the CLI worker with synthetic Responses."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import ledger as L
from . import workflow as W, responses, store as S, test_candidate as fixture, report, pricing
from .transport import API, RemoteError


class Simulated(API):
    def __init__(self):
        self.calls=[]
        self.remote={}
        self.lost=None
        self.offline=set()

    def call(self,method,path,data=None,**options):
        self.calls.append((method,path,data,options))
        if path=='responses/input_tokens':
            return {'input_tokens':1000}
        if method=='GET':
            remote=path.split('/')[1]
            if remote in self.offline:
                raise RemoteError(503,'server_is_overloaded','req_failure')
            return self.remote[remote], 'req_get'
        assert path=='responses'
        rid='resp_'+str(len(self.remote)+1)
        stage=data['text']['format']['name']
        answer=fixture.read() if stage!='source_proof' else {
            '1':dict(finding='faithful',observation='Correct reading programme')}
        result=dict(id=rid,created_at=100,metadata=data['metadata'],model=data['model'],
                    service_tier='default',background=data['background'],
                    status='queued' if data['background'] else 'completed',
                    output=[dict(type='message',content=[dict(type='output_text',text=L.encode(answer))])],
                    usage=dict(input_tokens=900,output_tokens=100,
                               input_tokens_details=dict(cached_tokens=50,cache_write_tokens=0)))
        self.remote[rid]=result
        if self.lost:
            ex,self.lost=self.lost,None
            raise ex
        return result,'req_post_'+rid

    def complete(self,rid):
        self.remote[rid].update(status='completed',completed_at=200)


class ResponseParsing(TestCase):
    def test_accept_only_an_unambiguous_final_message(self):
        def message(phase, text='ok'):
            return dict(type='message', role='assistant', status='completed', phase=phase,
                        content=[dict(type='output_text', text=text)])
        legacy = dict(type='message', content=[dict(type='output_text', text='legacy')])
        interim = message('commentary', 'unfinished')
        final = message('final_answer')
        refusal = dict(interim, content=[dict(type='refusal')])
        def read(*rows):
            return W.structured_text(dict(output=rows))
        self.assertEqual(read(legacy), 'legacy')
        self.assertEqual(read(final), 'ok')
        self.assertEqual(read(interim, dict(type='reasoning'), final), 'ok')
        for rows in [(), (interim,), (interim, legacy), (legacy, final), (refusal, final),
                     (final, final), (final, interim), (message('unknown'), final),
                     (dict(final, content=final['content']*2),), (dict(final, role='user'),),
                     (dict(final, status='incomplete'),)]:
            with self.assertRaises(ValueError):
                read(*rows)


class Individual(TestCase):
    run_ticks=fixture.Pilot.run_ticks
    states=fixture.Pilot.states

    def setUp(self):
        fixture.Pilot.setUp(self)
        self.api=Simulated()
        self.log=StringIO()
        self.enterContext(redirect_stdout(self.log))

    def start(self,n=1,mode='8h',budget=W.DOLLAR):
        for i in range(1,n+1):
            p=fixture.packet(i)
            self.db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(i,W.E.digest(p),L.encode(p)))
        W.plan(self.db,W.models(),mode)
        W.authorize(self.db,budget)

    def test_short_write_ceiling_covers_a_full_miss_and_checks_individual_overrides(self):
        point={'mode':'explicit'}
        body=dict(prompt_cache_options=dict(mode='explicit',ttl='30m'),
                  input=[dict(content=[dict(prompt_cache_breakpoint=point)])])
        self.assertTrue(pricing.explicit_short_write(body))
        self.assertFalse(pricing.explicit_short_write({}))
        self.assertFalse(pricing.explicit_short_write(dict(body,prompt_cache_options=dict(mode='explicit',ttl='12h'))))
        point['ttl']='12h'
        self.assertFalse(pricing.explicit_short_write(body))
        for n in (1000,272000,272001):
            for mode in ('standard','8h'):
                cap=pricing.reserve('gpt-6.2-sol',n,8192,mode,short_write=True)
                self.assertEqual(cap,pricing.cost('gpt-6.2-sol',n,8192,write30=n,mode=mode))
                self.assertGreater(cap,pricing.cost('gpt-6.2-sol',n,8192,mode=mode))
                self.assertLess(cap,pricing.reserve('gpt-6.2-sol',n,8192,mode))

    def test_tariffs_and_no_fallback(self):
        for mode,rate in [('batch',1),('8h',1.2),('standard',2)]:
            self.assertEqual(pricing.cost('gpt-6.2-sol',12000,10,4000,3000,4000,mode=mode),15000000*rate)
            self.assertEqual(pricing.reserve('gpt-6.2-sol',1000,3000,mode),17500000*rate)
        with self.assertRaises(ValueError):
            W.plan(self.db,W.models(effort='high'),'8h')
        self.start(budget=1000)
        with self.assertRaises(ValueError):
            W.plan(self.db,W.models(),'standard')
        self.run_ticks(2)
        self.assertFalse(self.api.calls)

    def test_late_success_restart_and_independent_progress(self):
        self.start(2)
        with patch.object(W.time,'time',return_value=1767225600):
            self.run_ticks(1)
        self.assertEqual(W.spent(self.db),42000000)
        self.db.close()
        self.db=S.init(sqlite3.connect(self.path))
        with patch.object(W.time,'time',return_value=1767255600):
            self.api.complete('resp_2')
            self.run_ticks(1)
            self.assertIn('no response progress',self.log.getvalue())
            self.assertFalse(S.setting(self.db,'paused'))
            self.api.offline.add('resp_1')
            self.api.complete('resp_3')
            self.run_ticks(1)
            self.api.complete('resp_4')
            self.run_ticks(1)
            self.assertEqual(self.states(),['waiting','pending_approval'])
            self.api.offline.clear()
            self.api.complete('resp_1')
            self.run_ticks(2,False)
        info=report.report(self.db)
        self.assertEqual(len(info['individual']),4)
        first=info['individual'][0]
        self.assertEqual(first['response_id'],'resp_1')
        self.assertEqual(first['create_request_id'],'req_post_resp_1')
        self.assertEqual(first['last_error']['http'],503)
        self.assertEqual((first['created_at'],first['completed_at']),(100,200))
        self.assertEqual(first['usage']['input'],900)
        self.assertEqual(info['receipt_priced_usd'],4*pricing.cost('gpt-6.2-sol',900,100,50,mode='8h')/W.DOLLAR)
        for method,path,data,options in self.api.calls:
            self.assertNotIn('cancel',path)
            if path=='responses':
                self.assertEqual(data['background_options'],dict(completion_window='8h'))
                self.assertTrue(data['background'])
                self.assertEqual(options['client_id'],data['metadata']['desk_candidate'])
                self.assertEqual(data['service_tier'],'default')
                self.assertFalse(data['store'])
                self.assertEqual(data['reasoning'],dict(effort='low'))
        self.assertEqual(len({r['metadata']['request'] for r in self.api.remote.values()}),4)

    def test_ambiguous_post_and_reconciliation(self):
        self.start(2)
        self.api.lost=RemoteError(503,'server_is_overloaded','req_503')
        self.run_ticks(3)
        self.assertEqual(len(self.api.remote),2)
        job=self.db.execute("SELECT id FROM jobs WHERE state='uncertain'").fetchone()[0]
        self.assertEqual(W.spent(self.db),42000000)
        with self.assertRaises(ValueError):
            responses.reconcile(self.db,self.api,job,'resp_2',lambda p:None)
        self.api.complete('resp_1')
        responses.reconcile(self.db,self.api,job,'resp_1',lambda p:None)
        self.run_ticks(2,False)
        self.assertEqual(len(self.api.remote),2)
        self.assertEqual(self.db.execute("SELECT state FROM jobs WHERE id=?",(job,)).fetchone()[0],'received')
        with self.assertRaises(ValueError):
            responses.reconcile(self.db,self.api,job,'resp_1',lambda p:None)

    def test_cancelled_and_partial_usage_never_retried(self):
        self.start(2)
        self.run_ticks(1)
        self.api.remote['resp_1'].update(status='cancelled',usage=None)
        self.api.remote['resp_2'].update(status='failed',error={'code':'server_error'})
        self.run_ticks(4)
        self.assertEqual(self.states(),['held','held'])
        self.assertEqual(len(self.api.remote),2)
        self.assertEqual(W.spent(self.db),21000000+pricing.cost('gpt-6.2-sol',900,100,50,mode='8h'))

    def test_standard_timeout_and_immediate_result(self):
        self.start(2,'standard')
        self.api.lost=TimeoutError()
        self.run_ticks(4)
        self.assertEqual(self.states(),['waiting','pending_approval'])
        self.assertEqual(len(self.api.remote),4)
        self.assertTrue(all(not d['background'] and 'background_options' not in d
                            for m,path,d,o in self.api.calls if path=='responses'))
        self.assertEqual(W.spent(self.db),35000000+3*pricing.cost('gpt-6.2-sol',900,100,50,mode='standard'))

    def test_watcher_isolates_repeated_poll_errors(self):
        self.start(2)
        self.run_ticks(1)
        self.api.offline.add('resp_1')
        self.db.close()
        root=Path(self.dir.name)
        Path(self.path).rename(root/'candidate.sqlite3')
        def finish():
            for rid in list(self.api.remote)[1:]:
                self.api.complete(rid)
        finish()
        with patch.object(S,'ROOT',root), patch.object(W.time,'sleep',side_effect=lambda _:finish()):
            with self.assertRaisesRegex(RuntimeError,'poll to recover'):
                W.follow('candidate',self.api,verify=lambda p:None,run=True)
            with S.open_pilot() as db:
                self.assertEqual(db.execute('SELECT state FROM docs WHERE id=2').fetchone()[0],'pending_approval')
                self.assertFalse(S.setting(db,'paused'))
                self.assertEqual(len(self.api.remote),4)

    def test_count_rejection_pauses_without_model_work(self):
        self.start()
        with patch.object(self.api,'count',side_effect=RemoteError(429,'insufficient_quota')):
            with self.assertRaises(RemoteError):
                self.run_ticks(1)
        self.assertTrue(S.setting(self.db,'paused'))
        self.run_ticks(1)
        self.assertFalse(self.api.calls)

    def test_single_post_rejection_never_spends_or_retries_a_success(self):
        self.start()
        self.api.lost=RemoteError(400,'invalid_request_error')
        self.run_ticks(2)
        self.assertEqual(self.states(),['held'])
        self.assertEqual(len(self.api.remote),1)
        self.assertEqual(W.spent(self.db),0)
        self.assertEqual(report.report(self.db)['individual'][0]['last_error']['http'],400)

    def test_balance_rejection_before_submission_explains_the_funding_stop(self):
        from . import collection_run as F
        api=F.Provider('sk-'+'offline'*4,'2099-01-01')
        with patch.object(API,'count',side_effect=RemoteError(429,'credit_balance_exhausted')):
            with self.assertRaisesRegex(F.NoFunds,'credit_balance_exhausted.*Billing'):
                api.count({})
            api.fallback=True
            with self.assertRaisesRegex(F.NoFunds,'declined at token count'):
                api.count({})

    def test_saved_balance_rejection_is_not_a_transient_rate_limit(self):
        self.start(mode='standard')
        self.api.lost=RemoteError(429,'credit_balance_exhausted','req_rejected')
        self.run_ticks(1)
        row=self.db.execute('SELECT * FROM requests WHERE job IS NOT NULL').fetchone()
        self.assertEqual(row['cost'],0)
        self.assertIn('credit_balance_exhausted',row['error'])
        with self.db:
            self.db.execute("UPDATE requests SET error='rate limited before acceptance' WHERE id=?",(row['id'],))
        W.retry_unexecuted(self.db)
        self.assertFalse(self.db.execute('SELECT 1 FROM retries').fetchone())
        self.assertEqual(W.spent(self.db),0)

    def test_genuine_rate_limit_retains_explicit_retry(self):
        self.start(mode='standard')
        self.api.lost=RemoteError(429,'rate_limit_exceeded','req_throttle')
        self.run_ticks(1)
        W.retry_unexecuted(self.db)
        self.assertEqual(self.db.execute('SELECT count(*) FROM retries').fetchone()[0],1)
        self.assertEqual(W.spent(self.db),0)

    def test_crash_after_terminal_receipt(self):
        self.start()
        self.run_ticks(1)
        self.api.complete('resp_1')
        with patch.object(responses,'ingest',side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):
            self.run_ticks(1,False)
        self.api.remote.clear()
        self.run_ticks(1,False)
        self.assertEqual(self.db.execute("SELECT state FROM requests WHERE job IS NOT NULL").fetchone()[0],'done')
