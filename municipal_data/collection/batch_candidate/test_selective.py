"""Deterministic routing and billing checks. All model responses here are test doubles."""
from contextlib import closing
import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import ledger as L
import runs
from . import approval as A, contract as C, evidence as E
from . import passage_proof as P, run_check as U, store as S, workflow as W
from . import test_approval as examples, test_document as D, test_passage_proof as T


def packet():
    p,_=examples.example()
    return dict(p,selective=True,revision=E.REVISION)


class Selective(unittest.TestCase):
    def test_mixed_pdf_dated_margins_signature_and_late_change(self):
        import process
        import pymupdf
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'mixed.pdf'
            with pymupdf.open() as doc:
                for n in range(1,8):
                    page=doc.new_page()
                    if n==4:
                        pix=doc[0].get_pixmap()
                        page.insert_image(page.rect,pixmap=pix)
                        continue
                    stamp='2025-10-03' if n==6 else '2025-10-02'
                    page.insert_text((40,50),'Proceedings '+stamp)
                    page.insert_text((40,250),f'Item {n}. Public meeting about project 35618 with next review in 12/2025.')
                    if n==5:
                        page.draw_line((50,580),(180,580))
                        page.draw_line((220,580),(300,580))
                doc.save(path)
            d=process.extract(path,'application/pdf',[])
            b=dict(id=1,sha=L.digest(path),archive=None,city='Example Borough',published=None)
            p=S.organize(E.build(path,b,d,d,selective=True),path,'verify',selective=True)
            self.assertEqual(set(p['images']),{'p1.image','p4.image','p5.image','p7.image'})
            self.assertTrue(p['coverage']['repeated_margins'])
            self.assertIn('2025-10-03',' '.join(p['spans'].values()))
            self.assertEqual({v['unit'] for v in p['atoms'].values()},set(range(1,8)))

    def test_only_citations_can_open_search(self):
        p=packet()
        result=T.result(p,{'proof.1':T.answers(p)['proof.1']})
        self.assertTrue(result['date_gate_passed'])
        self.assertEqual(result['gates']['classification_evidence']['state'],'verified')
        self.assertEqual(result['gates']['searchable_text']['state'],'partial')
        self.assertEqual(result['page_states']['2'],'original_only')
        self.assertEqual([r['page'] for r in A.eligible(p,result)],[1])
        self.assertFalse(result['decision_extraction_authorized'])
        with self.assertRaisesRegex(ValueError,'Unexpected passage'):
            T.result(p,T.answers(p))
        result['proof']['accepted'].clear()
        with self.assertRaisesRegex(ValueError,'Unverified text'):
            A.eligible(p,result)

    def test_full_date_needs_its_own_evidence(self):
        p=packet()
        partial=C.resolve(p,{'s0001':D.pair()},preview=True)
        self.assertFalse(partial['date_gate_passed'])
        self.assertEqual(partial['proof']['pending'],['proof.1'])
        self.assertFalse(T.result(p,{'proof.1':{'t1':T.row('unreadable')},
                                    'review.1':{'t1':T.row('unreadable')}})['date_gate_passed'])
        a=D.pair()
        for r in a.values():
            r['date_notes']=[dict(source='p1.001',quote='2025-06-12',role='publication',value='2025-06-12')]
        self.assertFalse(T.result(p,{},a)['date_gate_passed'])

    def test_repeated_dates_are_not_interchangeable(self):
        p=packet()
        p['excerpts']['1']+='\n'+p['excerpts']['1']
        p=P.plan(p)
        self.assertEqual(P.citation_parts(p,dict(date=dict(source='p1.001'))),{'p1.001':[]})
        self.assertFalse(T.result(p,{})['date_gate_passed'])

    def test_late_subject_requires_its_page(self):
        p=packet()
        other,reads=D.split()
        p.update(atoms=other['atoms'],sections=other['sections'],spans=other['spans'])
        p['excerpts']['2']=p['spans']['p2.001']
        p=P.plan(p)
        r=C.resolve(p,reads,preview=True)
        self.assertEqual(r['proof']['pending'],['proof.1','proof.2'])
        self.assertIn('other_sections',r['claims']['topic/culture'])
        self.assertFalse(r['date_gate_passed'])

    def test_dispute_includes_page_outside_first_views(self):
        p=packet()
        a=D.pair()
        D.field(a['independent'],'purpose')['value']='Public reading'
        body=C.body(p,'adjudicate',a,W.models())
        self.assertEqual([v['image_url'] for v in body['input'][0]['content']
                          if v['type']=='input_image'],['data:image/jpeg;base64,pageone'])

    def test_reservation_for_proof_only_when_ready(self):
        p=packet()
        class Transport(T.API):
            check=staticmethod(L.running)
            def create_response(self,job,rid,body,mode):
                result,request=super().create_response(job,rid,body,mode)
                result['reasoning']=body['reasoning']
                return result,request
        api=Transport()
        caps=[]
        with closing(S.init(sqlite3.connect(':memory:'))) as db:
            db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(1,C.digest(p),L.encode(p)))
            W.plan(db,W.models(),'standard')
            for stage in ('initial','independent','proof'):
                self.assertEqual([r[0] for r in db.execute("select stage from requests where state='queued'")],[stage])
                prior=W.spent(db)
                W.dispatch(db,api,verify=lambda q:None,one=True,admit=caps.append)
                row=db.execute("select * from requests where stage=?",(stage,)).fetchone()
                self.assertEqual(caps[-1],prior+W.reserve(row['model'],1000,row['output_limit'],'standard'))
                self.assertEqual(W.planned_spend(db),W.spent(db))
            self.assertEqual(len(api.remote),3)
            self.assertEqual(len(api.views),1)
            self.assertTrue(json.loads(db.execute('select result from docs').fetchone()[0])['date_gate_passed'])

    def test_pause_between_readers_and_resume_with_next_receipt(self):
        with U.fixture() as (db,arc,root,item),U.Offline().provider():
            self._resume(db)

    def _resume(self,db):
        auth=dict(apiKey='sk-'+'offline'*4,allowAPI=True,availableCents=100)
        spec=dict(city='Karmiel',lanes=['classify'],fieldReview=True,reviewBeforeMerge=True,
                  completeArchive=True,sectional=True,classModel='gpt-6.2-sol',classEffort='low',
                  budgetCents=10,workflow='complete',grantUntil='2099-01-01',start=2020,end=2027)
        m=runs.Manager(field_runs=True)
        with closing(runs.database()) as ctrl:
            m.command(db,dict(action='start',spec=spec,shareOriginals=True,allowStore=False,**auth))
            m.tick(ctrl)
            first=runs.batch_budget(ctrl,1)
            self.assertEqual(first['held'],0)
            self.assertGreater(first['spent'],0)
            self.assertEqual(ctrl.execute('select status from runs').fetchone()[0],'paused')
            m.shutdown()
            m=runs.Manager(field_runs=True)
            try:
                m.command(db,dict(action='budget',batch=1,cents=100,previous=10))
                self.assertFalse(m.tick(ctrl))
                m.command(db,dict(action='resume',id=1,city='Karmiel',**auth))
                m.tick(ctrl)
                self.assertEqual(L.get(db,'items',U.T.NEW)['step'],'merge')
                self.assertEqual(tuple(ctrl.execute('select calls,held from field_work').fetchone()),(3,0))
            finally:
                m.shutdown()

