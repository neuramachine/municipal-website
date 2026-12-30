"""Read-only historical inputs, in-memory recovery ledger and simulated transport."""
import json
import sqlite3
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
import ledger as L
from .holdout_fixture import historical_inputs
from . import recovery as R, store as S, workflow as W, contract as C
from .test_responses import Simulated
from .transport import RemoteError


@skipUnless((S.ROOT/'holdout.sqlite3').exists(),'Private holdout required')
class SingleRecovery(TestCase):
    def setUp(self):
        self.enterContext(historical_inputs())
        self.db=S.init(sqlite3.connect(':memory:'))
        self.addCleanup(self.db.close)
        self.api=Simulated()
        self.enterContext(patch.object(L,'running'))
        R.prepare(self.db)
        self.row=R.validate(self.db)
        self.addCleanup(self.assert_frozen)

    def assert_frozen(self):
        self.assertEqual(L.digest(S.ROOT/'holdout.sqlite3'),R.FROZEN)

    def run_once(self):
        W.tick(self.db,self.api,run=True)

    def test_bridge_and_strict_choices(self):
        R.prepare(self.db)
        self.assertEqual(self.row['state'],'queued')
        self.assertIsNone(S.setting(self.db,'limit'))
        p,reads=R.original()
        before=C.digest(reads)
        with self.assertRaisesRegex(ValueError,'Wrong response fields'):
            C.body(p,'adjudicate',reads,W.models(),'s0003')
        request=R.body(p,reads)
        self.assertEqual(before,C.digest(reads))
        choices=json.loads(request['input'][0]['content'][0]['text'])['choices']
        self.assertEqual({c['field']:list(c['proposals']) for c in choices.values()},
                         {'topic/finance.budget':['A'],'topic/new.accessibility':['B'],
                          'topic/new.public_site_accessibility':['A']})
        self.assertEqual(len(S.setting(self.db,'recovery')['issues']),2)
        with self.assertRaises(ValueError):
            self.run_once()
        with self.assertRaises(ValueError):
            W.authorize(self.db,R.CAP+1)
        self.assertFalse(self.api.calls)

    def test_non_target_never_sent(self):
        W.authorize(self.db,R.CAP)
        with self.db:
            self.db.execute("""INSERT INTO requests(id,doc,stage,model,state,seal)
                              SELECT 'extra',doc,'proof',model,'queued',seal FROM requests""")
        with self.assertRaises(ValueError):
            self.run_once()
        with self.db:
            self.db.execute("DELETE FROM requests WHERE id='extra'")
            self.db.execute("UPDATE requests SET section='s0002'")
        with self.assertRaises(ValueError):
            self.run_once()
        self.assertFalse(self.api.calls)

    def test_boundary_fresh_count_terminal_receipt_and_no_followup(self):
        W.authorize(self.db,R.CAP)
        self.db.execute("UPDATE requests SET counted=1")
        self.api.count=Mock(side_effect=[5401,None,5400])
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.run_once()
            self.assertFalse(self.api.calls)
        self.run_once()
        self.assertEqual(self.api.count.call_count,3)
        self.assertEqual(W.spent(self.db),R.CAP)
        payload=self.api.calls[0][2]
        self.assertEqual(payload['background_options'],{'completion_window':'8h'})
        self.assertEqual((payload['model'],payload['reasoning']['effort']),('gpt-6.2-sol','low'))
        for key,value in self.api.count.call_args.args[0].items():
            self.assertEqual(payload[key],value)
        answer={k:dict(choice='unresolved',reason='Synthetic unresolved fixture')
                for k in payload['text']['format']['schema']['properties']}
        self.api.remote['resp_1']['output'][0]['content'][0]['text']=L.encode(answer)
        self.api.complete('resp_1')
        self.run_once()
        self.run_once()
        R.prepare(self.db)
        self.assertEqual(R.validate(self.db)['state'],'done')
        self.assertEqual(len(self.api.remote),1)
        self.assertEqual(self.api.count.call_count,3)

    def test_no_direct_bypass_or_altered_payload(self):
        W.authorize(self.db,R.CAP)
        self.db.execute('UPDATE requests SET counted=1')
        with self.assertRaises(ValueError):
            W.responses.send(self.db,self.api,self.row['id'],{},W.recheck)
        with self.assertRaises(ValueError):
            W.send(self.db,self.api,[(self.row['id'],b'')])
        self.assertFalse(self.api.calls)

    def test_unknown_create_no_repost(self):
        W.authorize(self.db,R.CAP)
        self.api.lost=RemoteError(503,'server_is_overloaded')
        self.run_once()
        self.run_once()
        self.assertEqual(len(self.api.remote),1)
        self.assertEqual(W.spent(self.db),16800000)
        self.assertEqual(self.db.execute("SELECT state FROM jobs").fetchone()[0],'uncertain')
