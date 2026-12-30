"""Offline comparison safeguards with synthetic evidence and simulated API replies."""
from collections import Counter
import sqlite3
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import ledger as L
from . import comparison as X, direct_agent as A, test_document as F, test_candidate, pricing
from .test_responses import Simulated


class Comparison(TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.enterContext(patch.object(L,'running'))
        self.api=Simulated()
        self.items=[F.source(i) for i in X.IDS]
        self.enterContext(patch.object(test_candidate,'read',return_value=F.reading()))

    def start(self):
        return X.initialize(self.db,self.items,self.api,verify=lambda p:None)

    def run_doc(self,i):
        return X.pipeline(self.db,i,self.api,verify=lambda p:None)

    def test_counts_before_inference_and_order(self):
        with self.assertRaises(ValueError):
            X.create_ledger(None,self.api)
        self.assertLess(self.start(),X.CAP)
        self.assertFalse(self.api.remote)
        self.assertEqual(14,len(self.api.calls))
        with self.assertRaises(ValueError):
            self.run_doc(31850)
        with self.assertRaises(ValueError):
            self.run_doc(27125)
        for i in X.IDS[:2]:
            self.assertEqual('pending_approval',self.run_doc(i)['state'])
            self.assertEqual(2,len(X.pipeline_views(self.db,i)))
            self.assertEqual(2,X.usage(self.db,i)['standard']['requests'])
        for i in (32453,12602):
            with self.assertRaises(ValueError):
                self.run_doc(i)
        self.assertEqual(4,len(self.api.remote))
        self.assertFalse(any(v['background'] for v in self.api.remote.values()))

    def test_no_inference_over_budget(self):
        self.api.count=lambda body:100000
        with self.assertRaisesRegex(ValueError,'ceiling'):
            self.start()
        self.assertFalse(self.api.remote)
        self.assertEqual(0,self.db.execute('SELECT count(*) FROM docs').fetchone()[0])

    def test_lost_post_stays_reserved(self):
        self.start()
        self.api.lost=TimeoutError()
        for i in (32453,32453,31850):
            with self.assertRaises(ValueError):
                self.run_doc(i)
        self.assertEqual(1,len(self.api.remote))
        self.assertGreater(X.W.spent(self.db),0)

    def test_nonadditive_counters(self):
        events=[dict(kind='usage',seconds=1,data=dict(total=dict(inputTokens=n,outputTokens=20,
                cachedInputTokens=10,reasoningOutputTokens=6,totalTokens=n+20))) for n in (100,110,110)]
        r=A.measured(events)
        self.assertEqual(130,r['usage']['totalTokens'])
        self.assertEqual(pricing.cost(A.MODEL,110,20,10,mode='standard'),r['standard_equivalent_nanousd'])
        self.assertIsNone(r['subscription_dollars'])

    def test_pair_keys_private_and_not_reusable(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            view=dict(claims=[],defects=[],uncertainty=['s0001 initial missing title'],
                      date_notes=[],disposition=None,decision_eligibility=None)
            records=dict(direct=dict(view,model='secret'),pipeline=view)
            public=X.blind(path,'initial',records)
            self.assertEqual(public['X'],public['Y'])
            self.assertNotIn('secret',L.encode(public))
            self.assertNotIn('s0001',L.encode(public))
            self.assertEqual(X.C.digest(public),L.read(path/'initial-key.json')['digest'])
            with self.assertRaises(FileExistsError):
                X.blind(path,'initial',records)

    def test_undefined_and_duplicate_topics(self):
        self.assertIsNone(X.rates(Counter())['f1'])
        r=X.rates(Counter(covered=2,missed=1,unsupported=1,duplicates=2,unknown=4))
        self.assertAlmostEqual(2/3,r['f1'])

    def test_first_two_require_source_assessments(self):
        self.start()
        for i in X.IDS[:2]:
            self.run_doc(i)
            views=X.pipeline_views(self.db,i)
            with tempfile.TemporaryDirectory() as d:
                folder=Path(d)
                assessment=dict(sha=X.S.packet(self.db,i)['bound']['sha'],visual_pages=[1],
                                reviewer_method='simulation',reference_ids=['fixture'])
                for stage,view in zip(('initial','final'),views):
                    public=X.blind(folder,stage,dict(direct=view,pipeline=view))
                    claims=[dict(index=n,verdict='supported',reason='synthetic source') for n,_ in enumerate(view['claims'])]
                    assessment[stage]=dict(digest=X.C.digest(public),X=dict(claims=claims),Y=dict(claims=claims))
                row=assessment['final']['X']['claims'].pop()
                with self.assertRaises(ValueError):
                    X.record_evaluation(self.db,i,folder,assessment)
                assessment['final']['X']['claims'].append(row)
                X.record_evaluation(self.db,i,folder,assessment)
        self.assertEqual('pending_approval',self.run_doc(X.IDS[2])['state'])

    def test_local_rejection_stops_extension_but_preserves_both_assigned_cases(self):
        self.start()
        self.run_doc(X.IDS[0])
        self.db.execute("UPDATE docs SET state='held',result=NULL,detail='Validation failed' WHERE id=?",(X.IDS[0],))
        self.assertEqual('pending_approval',self.run_doc(X.IDS[1])['state'])
        for i in X.IDS[:2]:
            X.S.setting(self.db,'checked/'+str(i),'simulation')
        with self.assertRaisesRegex(ValueError,'Previous case incomplete'):
            self.run_doc(X.IDS[2])
        self.assertEqual(4,len(self.api.remote))
