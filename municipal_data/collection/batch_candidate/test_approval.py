"""Structural regression tests. No live Desk, model or operator."""
from contextlib import closing
import sqlite3
from unittest import TestCase

import ledger as L

from . import approval as A, test_source_review as F, test_passage_proof as T, test_document as D


def example():
    p=F.packet('Second page')
    p['bound'].update(published={'municipality':p['bound']['city']},other_editions=[],other_archive=None)
    r=T.result(p,T.answers(p))
    return p,r


class Approval(TestCase):
    def test_worker_cannot_stage_provisional_or_pending_output(self):
        p,_=example()
        p.update(revision=A.E.REVISION)
        with closing(A.S.init(sqlite3.connect(':memory:'))) as worker:
            with worker:
                A.S.setting(worker,'config',A.worker_result.W.models())
                A.S.setting(worker,'contract',A.C.REVISION)
            for mode,state in [('primary','held'),('verify','waiting')]:
                packet=dict(p,classification_mode=mode)
                with worker:
                    worker.execute('insert or replace into docs values(?,?,?,?,?,?)',
                        (1,A.C.digest(packet),L.encode(packet),state,'',L.encode(dict(state=state))))
                with self.subTest(mode=mode),self.assertRaisesRegex(ValueError,'provisional'):
                    A.worker_result.completed(worker,1)

    def test_pending_view_keeps_uncertainty_separate(self):
        _,r=example()
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript(L.SCHEMA)
            db.execute("insert into items(id,step) values(1,'merge')")
            db.execute('create table merge_proposals(item,signature,payload)')
            data=dict(model='gpt-6.2-sol',effort='low',topics=r['label']['topics'],
                      field_review=dict(resolution=r,index=False,passages=[]))
            db.execute('insert into merge_proposals values(1,?,?)',(A.queue.digest(data),L.encode(data)))
            v=A.status(db,1)
            self.assertEqual(('pending','original_only',None),(v['approval'],v['remaining']['text'],v['remaining']['storage']))
            self.assertFalse(v['recovery_pending'])

    def test_only_disposable(self):
        with self.assertRaisesRegex(ValueError,'disposable'):
            A.isolated(None)

    def test_no_legacy_stitching(self):
        parts=[dict(source='1',page=1,text=t) for t in ['first','third line','last']]
        proof=dict(pages=[1,2],passages=parts,format_extension='.pdf')
        self.assertEqual(([(1,'third line'),(2,'')],[(1,'first'),(1,'last')]),A.pages_for(proof))
        parts[-1]['page']=2
        with self.assertRaisesRegex(ValueError,'locator'):
            A.pages_for(proof)

    def test_governing_roles_and_calendar(self):
        p,r=example()
        self.assertEqual(2,len(A.eligible(p,r)))
        for key in ('issued','publication','deadline','reporting','signature'):
            label=dict(r['label'],dates={key:'2025-06-12'},year_field=key)
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'date role'):
                A.eligible(p,dict(r,label=label))
        with self.assertRaises(ValueError):
            A.eligible(p,dict(r,label=dict(r['label'],dates={'meeting':'2025-02-29'})))
        with self.assertRaisesRegex(ValueError,'governing date'):
            A.eligible(p,dict(r,date_gate_passed=False))

    def test_optional_is_separate_from_disputed(self):
        p,r=example()
        with self.assertRaisesRegex(ValueError,'registered topic'):
            A.eligible(p,dict(r,label=dict(r['label'],topics=['new.test'])))
        reads=D.pair()
        D.field(reads['independent'],'topic')['value']='education'
        disputed=T.result(p,T.answers(p),reads)
        self.assertEqual('held',disputed['classification'])
        with self.assertRaises(ValueError):
            A.eligible(p,disputed)

    def test_no_ocr_requires_original_support(self):
        p,r=example()
        with self.assertRaisesRegex(ValueError,'text-dependent'):
            A.eligible(p,dict(r,proof=None))
        p['images']['p1.image']={'page':1}
        p['atoms']['a']['refs'].append('p1.image')
        p['defects']=['No OCR']
        p['excerpts']={}
        reads=D.pair()
        for read in reads.values():
            for claim in read['claims']:
                claim.update(source='p1.image',quote=D.fixture.TEXT)
            read['coverage'][0]['source']='p1.image'
            read['visuals']=[dict(source='p1.image',legible=True,observation='Original visible')]
        r=T.result(p,{},reads)
        self.assertIsNone(r['proof'])
        self.assertEqual('verified',r['classification'],r['issues'])
        self.assertEqual([],A.eligible(p,r))
