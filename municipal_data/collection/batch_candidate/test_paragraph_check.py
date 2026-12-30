"""Offline checks only. The fake transport has no API credential or network calls."""
from contextlib import closing,redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless
from unittest.mock import patch
import ledger as L
from .holdout_fixture import historical_inputs
from . import paragraph_check as P, workflow as W, contract as C, fidelity_review as F
from .test_responses import Simulated
from .transport import RemoteError


class FakeProof(Simulated):
    def create_response(self,job,rid,body,mode):
        value,ref=super().create_response(job,rid,body,mode)
        value.update(reasoning=body['reasoning'],instructions=body['instructions'],
                     max_output_tokens=body['max_output_tokens'])
        return value,ref


@skipUnless(P.PLAN.is_file(),'Private proof plan unavailable')
class Paragraph(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(historical_inputs())
        cls.original=P.target()

    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(P,'DB',root/'test.sqlite3'))
        self.enterContext(patch.object(P,'target',return_value=self.original))
        self.enterContext(patch.object(L,'running'))
        self.enterContext(redirect_stdout(StringIO()))
        self.api=FakeProof()

    def test_scope_no_classification_or_other_judgments(self):
        P.submit(self.api)
        self.assertEqual(['responses/input_tokens','responses'],[v[1] for v in self.api.calls])
        count,request=[v[2] for v in self.api.calls]
        self.assertEqual(count,{k:request[k] for k in count})
        self.assertFalse(request['background'] or request['store'])
        self.assertEqual(request['reasoning']['effort'],'low')
        contents=request['input'][0]['content']
        data=json.loads(contents[0]['text'])
        self.assertEqual(set(data),{'format','excerpts','original','word_original'})
        self.assertEqual(data['excerpts'],{'1':'בס"ד'})
        self.assertEqual(data['word_original']['1']['xml'],data['excerpts']['1'])
        self.assertEqual(len(contents),3)
        self.assertEqual(contents[1]['text'],'p1.image')
        self.assertNotIn(self.original[2]['prior_proof']['observations']['1']['observation'],L.encode(request))
        with self.assertRaises(FileExistsError):
            P.submit(self.api)
        result=P.receipt()
        self.assertEqual(11,len(result['unchanged_paragraphs']))
        self.assertEqual('held',result['document_state'])
        self.assertEqual(1,len(self.api.remote))

    def test_cost_boundary_and_invalid_counts(self):
        body=self.original[1]
        self.assertEqual(P.reservation(body,3680),P.CAP)
        for n in (3681,0,-1,True,1.5,None):
            with self.assertRaises(ValueError):
                P.reservation(body,n)
        with patch.object(self.api,'count',return_value=3681),self.assertRaises(ValueError):
            P.submit(self.api)
        self.assertFalse(self.api.remote)

    def test_lost_acknowledgement_keeps_reservation(self):
        self.api.lost=RemoteError(503,'server_is_overloaded')
        P.submit(self.api)
        with closing(L.connect(P.DB,'ro')) as db:
            self.assertEqual('uncertain',db.execute('SELECT state FROM jobs').fetchone()[0])
            self.assertEqual(W.spent(db),6600000)
        with self.assertRaises(ValueError):
            P.receipt()
        with self.assertRaises(FileExistsError):
            P.submit(self.api)
        self.assertEqual(len(self.api.remote),1)

    def test_altered_receipt_is_rejected(self):
        P.submit(self.api)
        with closing(L.connect(P.DB)) as db,db:
            db.execute('UPDATE requests SET answer=?',(L.encode({'1':dict(finding='ocr',observation='Edited')}),))
        with self.assertRaises(ValueError):
            P.receipt()

    def test_input_changed_during_count_cannot_be_sent(self):
        from copy import deepcopy
        def change(body):
            body['input'][0]['content'][0]['text']='changed'
            return 1000
        with patch.object(P,'target',return_value=deepcopy(self.original)),patch.object(self.api,'count',change):
            with self.assertRaisesRegex(ValueError,'Counted input changed'):
                P.submit(self.api)
        self.assertFalse(self.api.remote)

    def test_claimed_medium_effort_is_rejected(self):
        P.submit(self.api)
        with closing(L.connect(P.DB)) as db,db:
            line=json.loads(db.execute('SELECT response FROM requests').fetchone()[0])
            line['response']['body']['reasoning']['effort']='medium'
            db.execute('UPDATE requests SET response=?',(L.encode(line),))
        with self.assertRaises(ValueError):
            P.receipt()

    def test_failure_remains_a_failure(self):
        create=self.api.create_response
        def negative(*args):
            value,ref=create(*args)
            value['output'][0]['content'][0]['text']=L.encode({'1':dict(finding='unreadable',observation='Unclear')})
            return value,ref
        with patch.object(self.api,'create_response',negative):
            P.submit(self.api)
        result=P.receipt()
        self.assertEqual(result['answer']['finding'],'unreadable')
        self.assertFalse(result['publication_authorized'] or result['merge_authorized'])

    def test_spoofed_quote_and_wrong_page_are_rejected(self):
        p,_,saved=self.original
        prior=dict(proof=saved['prior_proof'],sha256=saved['sha'],id=P.DOC)
        _,full,_,_,_=next(row for row in F.cases() if row[1]['bound']['id']==P.DOC)
        word=dict(p['word_evidence']['1'],xml="בס'ד")
        for bad in (dict(full,word_evidence={'1':word}),
                    dict(full,proof_images={'p1.image':full['images']['p2.image']})):
            with self.assertRaises(ValueError):
                F.failed_paragraph(bad,prior)
        with self.assertRaises(ValueError):
            C.resolve(p,{})


@skipUnless(P.DB.is_file(),'No live receipt saved yet')
class SavedReceipt(TestCase):
    def test_read_only_replay(self):
        self.enterContext(historical_inputs())
        result=P.receipt()
        self.assertLessEqual(result['reservation_nanousd'],20_000_000)
        self.assertEqual(result['unchanged_paragraphs'],list(map(str,[2,3,4,5,6,7,9,10,11,13,14])))
        self.assertEqual('held',result['document_state'])
        self.assertFalse(result['publication_authorized'] or result['decision_extraction_authorized'])
        self.assertEqual(result['previous']['finding'],'ocr')
        self.assertEqual(result['answer']['finding'],'faithful')
        self.assertIn(result['source']['xml'],result['answer']['observation'])
        self.assertEqual(result['counted'],result['usage']['input_tokens'])
        self.assertEqual(result,L.read(F.ROOT/'proof.json'))
