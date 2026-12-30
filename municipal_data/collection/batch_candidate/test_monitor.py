"""Isolated provider simulations. No network, production ledger or trial data."""
import io
import json
import sqlite3
from contextlib import redirect_stdout
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from . import monitor, store as S, workflow as W, test_candidate as fixture, __main__ as cli
from .transport import RemoteError


class Monitor(TestCase):
    start = fixture.Pilot.start
    run_ticks = fixture.Pilot.run_ticks

    def setUp(self):
        fixture.Pilot.setUp(self)
        self.api.cancel = Mock()
        self.clock = 1767225600  # The synthetic meeting took place in 2025.
        self.output = io.StringIO()
        self.enterContext(redirect_stdout(self.output))
        self.enterContext(patch.object(monitor.time, 'time', lambda: self.clock))
        self.enterContext(patch.object(S, 'ROOT', Path(self.dir.name)))

    def submit(self, n=1, minutes=15):
        self.start(n,budget=2*W.DOLLAR)
        W.authorize(self.db, 2*W.DOLLAR, stall_minutes=minutes)
        self.run_ticks(1)
        self.job = next(iter(self.api.jobs.values()))
        self.assertEqual(len(self.api.requests),n)
        self.job.update(status='in_progress', request_counts=dict(total=n, completed=0, failed=0))
        self.run_ticks(1, False)

    def restart(self):
        self.db.close()
        self.db = S.init(sqlite3.connect(self.path))

    def test_stall_restart_and_partial_receipts(self):
        self.submit(12)
        self.job['request_counts']['completed'] = 8
        self.clock += 30
        self.run_ticks(1, False)
        self.clock += 300
        self.run_ticks(1, False)
        self.assertIn('no batch progress', self.output.getvalue())
        self.clock += 599
        self.run_ticks(1, False)
        self.api.cancel.assert_not_called()
        self.restart()
        self.clock += 1
        self.run_ticks(1)
        self.assertFalse(S.setting(self.db, 'paused'))
        self.restart()
        self.run_ticks(1, False)
        self.job['status'] = 'cancelling'
        self.run_ticks(1, False)
        self.clock += 601
        self.run_ticks(1, False)
        self.assertIn('cancellation overdue', self.output.getvalue())
        self.api.cancel.assert_not_called()

        # Even on cancellation the remote counter can say zero failures.
        out = self.job['output_file_id']
        lines = self.api.files[out].splitlines()
        self.api.files[out] = b'\n'.join(lines[:8])
        self.job.update(status='cancelled', error_file_id='errors')
        self.api.files['errors'] = b'\n'.join(json.dumps(dict(
            custom_id=json.loads(line)['custom_id'], error=None,
            response=dict(status_code=503, request_id=f'req_{i}',
                          body=dict(error=dict(code='server_is_overloaded', message='private body'))))
        ).encode() for i, line in enumerate(lines[8:]))
        self.run_ticks(2,False)
        states = dict(self.db.execute('select state,count(*) from requests where job is not null group by state'))
        self.assertEqual(states, {'done':8, 'error':4})
        self.assertEqual(len(self.api.jobs), 1)
        self.assertEqual(len(self.api.deleted), 3)
        self.assertEqual(self.db.execute('select count(*) from requests where response is not null').fetchone()[0], 12)
        failures = self.db.execute("select detail from events where kind='request error'").fetchall()
        self.assertEqual({json.loads(r[0])['request_id'] for r in failures}, {f'req_{i}' for i in range(4)})
        self.assertIn('HTTP 503 (server_is_overloaded)', self.output.getvalue())
        self.assertNotIn('private body', self.output.getvalue())
        self.assertEqual(len(list(monitor.server_errors(self.db))),4)
        self.assertEqual(W.spent(self.db), 8*W.cost('gpt-6.2-sol',900,100,50) +
                         4*W.reserve('gpt-6.2-sol',1000,3000))

    def test_progress_and_finalization_do_not_cancel(self):
        self.submit(3, minutes=2)
        for key in ['completed','failed']:
            self.clock += 115
            self.job['request_counts'][key] += 1
            self.run_ticks(1, False)
        self.clock += 119
        self.run_ticks(1, False)
        self.assertFalse(S.setting(self.db, 'paused'))
        self.job['status'] = 'finalizing'
        self.clock += 180
        self.run_ticks(1, False)
        self.job['status'] = 'completed'
        self.run_ticks(1, False)
        self.api.cancel.assert_not_called()
        self.assertEqual(len(self.api.jobs), 1)

    def overload(self,job):
        out=job['output_file_id']
        rows=self.api.files[out].splitlines()
        bad=json.loads(rows.pop())
        bad.update(error=None,response=dict(status_code=503,request_id='req_overload',
                   body=dict(error=dict(code='server_is_overloaded'))))
        self.api.files[out]=b'\n'.join(rows)
        job.update(status='cancelled',error_file_id='err_'+out)
        self.api.files[job['error_file_id']]=json.dumps(bad).encode()
        return bad

    def test_cancelled_overload_retry_once_and_preserve_success(self):
        self.submit(2)
        bad=self.overload(self.job)
        self.run_ticks(1,False)
        self.assertEqual(len(self.api.jobs),1)
        self.restart()
        self.run_ticks(1)
        retry=next(j for j in list(self.api.jobs.values())[1:] if
                   bad['custom_id'].encode() in self.api.files[j['input_file_id']])
        self.assertEqual(len(self.api.files[retry['input_file_id']].splitlines()),1)
        self.overload(retry)
        self.run_ticks(6)
        self.assertEqual([x['custom_id'] for x in self.api.requests].count(bad['custom_id']),2)
        self.assertEqual([x['custom_id'] for x in self.api.requests].count(self.api.requests[1]['custom_id']),1)
        self.assertEqual({r[0] for r in self.db.execute('select state from docs')},{'held','pending_approval'})
        saved=self.db.execute('select * from retries').fetchall()
        self.assertEqual(len(saved),1)
        self.assertEqual(json.loads(saved[0]['response']),bad)
        self.assertEqual(saved[0]['cost'],W.reserve('gpt-6.2-sol',1000,3000))
        self.assertEqual(len(list(monitor.server_errors(self.db))),2)

    def test_retry_recovers_without_duplicating_charges(self):
        self.submit()
        self.overload(self.job)
        self.run_ticks(6)
        self.assertEqual(self.db.execute('select state from docs').fetchone()[0],'pending_approval')
        self.assertEqual(W.spent(self.db),W.reserve('gpt-6.2-sol',1000,3000)+3*W.cost('gpt-6.2-sol',900,100,50))
        self.assertEqual(len(self.api.requests),4)
        self.assertTrue(next(monitor.server_errors(self.db))['previous_attempt'])

    def test_unconfirmed_failure_is_never_replayed(self):
        self.submit()
        bad=self.overload(self.job)
        body=bad['response']['body']
        self.assertFalse(W.overload_receipt(bad,'wrong_id'))
        self.assertFalse(W.overload_receipt({},bad['custom_id']))
        body.update(output=[])
        self.assertFalse(W.overload_receipt(bad,bad['custom_id']))
        body.pop('output')
        body['error']['code']='unknown'
        self.api.files[self.job['error_file_id']]=json.dumps(bad).encode()
        self.run_ticks(4)
        self.assertEqual(len(self.api.requests),1)

    def test_late_success_after_warning_never_reposts(self):
        self.submit()
        self.clock += 901
        self.run_ticks(1)
        self.restart()
        self.run_ticks(1, False)
        self.job['status'] = 'completed'
        self.run_ticks(1, False)
        self.api.cancel.assert_not_called()
        self.assertFalse(S.setting(self.db,'paused'))
        self.assertEqual(self.db.execute("select state from jobs").fetchone()[0],'received')

    def test_wrong_identity_cannot_be_cancelled(self):
        self.submit()
        self.clock += 901
        self.job['input_file_id'] = 'unrelated'
        self.run_ticks(1, False)
        self.api.cancel.assert_not_called()
        self.assertIn('Remote batch mismatch',self.output.getvalue())

    def test_poll_failure_does_not_reset_progress(self):
        self.submit(2)
        self.clock += 895
        with patch.object(self.api,'lookup',side_effect=RemoteError(503,'server_is_overloaded')):
            self.run_ticks(1, False)
        self.assertIn('poll error',self.output.getvalue())
        self.api.cancel.assert_not_called()
        self.clock += 5
        self.run_ticks(1, False)
        self.api.cancel.assert_not_called()

    def test_remote_warning_and_completed_counts(self):
        self.submit()
        self.job.update(errors={'data':[{'code':'overloaded','message':'private body'}]})
        self.job['request_counts']['completed']=1
        self.run_ticks(1,False)
        self.clock += 910
        self.run_ticks(1,False)
        self.api.cancel.assert_not_called()
        self.assertIn('overloaded',self.output.getvalue())
        self.assertNotIn('private body',self.output.getvalue())
        self.assertFalse(S.setting(self.db,'paused'))

    def test_monitor_unreachable(self):
        self.submit()
        self.api.lookup = Mock(side_effect=RemoteError(503,'server_is_overloaded'))
        self.db.close()
        Path(self.path).rename(S.ROOT/'holdout.sqlite3')
        with patch.object(W.time,'sleep'), self.assertRaisesRegex(RuntimeError,'poll to recover'):
            W.follow('holdout', self.api)
        with S.open_pilot('holdout') as db:
            self.assertTrue(S.setting(db,'paused'))
            self.assertEqual(db.execute('select state from jobs').fetchone()[0],'active')
        self.api.cancel.assert_not_called()
        self.assertEqual(self.api.lookup.call_count,3)

    def test_cli_run_follows_until_terminal_receipts(self):
        self.start()
        self.db.close()
        Path(self.path).rename(S.ROOT/'holdout.sqlite3')
        def lookup(key):
            job=self.api.jobs[key]
            step=(self.clock-1767225600)//30
            job.update(status=['in_progress','in_progress','in_progress','cancelling','cancelled'][step],
                       request_counts=dict(total=1,completed=int(step==4),failed=0))
            return job
        def sleep(seconds):
            self.assertEqual(seconds,30)
            with S.open_pilot('holdout') as db:  # status and pause must remain available
                self.assertTrue(S.setting(db,'config'))
            self.clock+=seconds
        self.api.lookup=lookup
        args=['candidate','--sample','holdout','run','--queued-tokens','10000','--approved-usd','1',
              '--send-public-evidence','--stall-minutes','1']
        tick=W.tick
        with patch('sys.argv',args), patch.object(cli.transport,'API',return_value=self.api), \
                patch.object(W.time,'sleep',sleep), patch.object(W,'tick',side_effect=lambda db,api,run,**kw:
                    tick(db,api,run,verify=lambda p:None)):
            cli.main()
        self.api.cancel.assert_not_called()
        self.assertEqual(len(self.api.jobs),1)
        self.assertEqual(len(self.api.deleted),2)
        self.assertIn('no batch progress',self.output.getvalue())
        with S.open_pilot('holdout') as db:
            self.assertFalse(S.setting(db,'paused'))
            self.assertEqual(db.execute('select count(*) from requests where answer is not null').fetchone()[0],1)
