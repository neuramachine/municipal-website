"""Small deterministic contract checks on the approved, installed pages."""
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock

import numpy as np

from admit_pages import build,counts,Path,folder,site,read
from resident_catalog import ResidentCatalog
from reviewed_pdfs import ReviewedPDFs,evidence
import factual_answers
import evidence_selection


class BuildingChecks(TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(os.environ['L'])
        cls.review,cls.payload=build(Path(os.environ['R']),Path(os.environ['M']))
        city=cls.payload['city']
        name,={v['name'] for v in read(root/'presentation.json')['municipalities'] if v['id']==city}
        tmp=TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.catalog=ResidentCatalog(root,Path(tmp.name),name)
        cls.pdfs=ReviewedPDFs(city,read(root/'municipalities.json')['municipalities'][city]['name_he'])

    def test_admission(self):
        self.assertEqual(self.payload,read(site/'data/construction-pages.json'))
        self.assertEqual(self.review,read(folder/'validation.json'))
        self.assertEqual(counts(self.review,self.payload,Path(os.environ['R'])),read(folder/'coverage.json'))
        self.assertFalse(ReviewedPDFs('other','other').construction.rows)
        for r in self.pdfs.construction.rows:
            self.assertTrue(evidence(self.catalog,r,1,r['body']))
            self.assertFalse(evidence(self.catalog,dict(r,sha='0'*64),1,r['body']))
            self.assertFalse(evidence(self.catalog,r,2,r['body']))

    def ask(self,q):
        hits=self.pdfs.lookup(q,self.catalog)
        self.assertIsNotNone(hits,q)
        if not hits:
            print(q,'=> no compatible record')
            return []
        answer=factual_answers.answer(Mock(side_effect=AssertionError('unexpected model')),
            dict(question=q,passages=[dict(text=h['body'],reference=i) for i,h in enumerate(hits,1)]),0,hits,self.catalog)
        rows=[x['text'] for x in [answer,*answer['additional']] if x['text']]
        print(q,'=>',rows or 'source only')
        return rows

    def test_constraints(self):
        for q in ['מה כולל היתר 5740 במגרש 507?', 'האם הסתיימה הבנייה לפי היתר 5842?',
                  'מתי אכלסו את מגרש 167 לפי היתר 5814?', 'מה כולל היתר הבנייה במגרש 802?',
                  'האם ניתן להתחיל בעבודות לפי היתר 5525?', 'מה כולל היתר 5740 בגוש 201000?',
                  'מה כולל היתר 5740 ולא 5758?', 'האם יש אישור תחילת עבודות להיתר 5675?',
                  'האם יש אישור תחילת עבודות להיתר 5686 במגרש 504?']:
            with self.subTest(q=q):
                self.assertFalse(self.ask(q))

    def test_fields(self):
        self.assertIn('92',self.ask('כמה יחידות דיור מופיעות בהיתר 5740?')[0])
        self.assertIn('501',self.ask('אילו עבודות אושרו לפי בקשה 5742-3/2024?')[0])
        self.assertIn('חדר חשמל',self.ask('מה כולל היתר 5627?')[0])
        self.assertIn('ולא לאכלוס',self.ask('האם מותר לאכלס לפי האישור להיתר 5209?')[0])
        first,second=self.ask('האם אפשר להתחיל בעבודות לפי היתר 5814 במגרש 167?')
        self.assertIn('אינו מהווה',first)
        self.assertIn('היתר בנייה בתוקף',second)
        self.assertNotIn('31',second)

    def test_selector(self):
        # Isolate eligibility in the existing selector without running an encoder.
        index=SimpleNamespace(split=0,pdfs=self.pdfs,catalog=self.catalog)
        query='מטבח מחמם במבנה יביל'
        zeros=np.zeros(0)
        self.assertIsNone(self.pdfs.lookup(query,self.catalog))
        candidates=evidence_selection.select(index,None,query,(),(zeros,zeros,zeros,{}),None)
        print(query,'=>',[(c['unit'],c['page'],c['body']) for c in candidates])
        self.assertEqual(len(candidates),2)
        self.assertTrue(all(c['unit']=='reviewed_pdf' and 'מטבח מחמם' in c['body'] for c in candidates))


if __name__=='__main__':
    main()
