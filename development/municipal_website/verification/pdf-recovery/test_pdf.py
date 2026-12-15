"""Functional safeguards and integrity of the installed recovery sidecar."""
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock
import os
from admit import build
from recover import Path,read,folder,site
from reviewed_pdfs import ReviewedPDFs
from resident_catalog import ResidentCatalog
import factual_answers


class RecoveryChecks(TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(os.environ['L'])
        cls.review,cls.payload=build(Path(os.environ['R']),Path(os.environ['A'])/'municipal_data/database/corpus.sqlite3')
        city=cls.payload['city']
        meta=read(root/'municipalities.json')['municipalities'][city]
        temp=TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        name,={v['name'] for v in read(root/'presentation.json')['municipalities'] if v['id']==city}
        cls.catalog=ResidentCatalog(root,Path(temp.name),name)
        cls.index=ReviewedPDFs(city,meta['name_he'])

    def test_receipts(self):
        self.assertEqual(self.payload,read(site/'data/reviewed-pdfs.json'))
        self.assertEqual(self.review,read(folder/'validation.json'))
        self.assertFalse(ReviewedPDFs('other','other').records)
        self.assertEqual(len(self.index.records),3)
        for row in self.index.records:
            self.assertEqual(row['sha'],self.catalog.rows[row['doc']]['sha256'])
            for table in row['tables']:
                self.assertEqual(table['rows'][-1][1],row['letter']['total'])

    def ask(self,query):
        hits=self.index.lookup(query,self.catalog)
        self.assertIsNotNone(hits)
        if not hits:
            print(query,'=> no compatible document')
            return None,''
        passage,=hits
        answer=factual_answers.answer(Mock(side_effect=AssertionError('Unexpected generation')),
            {'question':query,'passages':[dict(text=passage['body'])]},0,hits,self.catalog)
        print(query,'=>',answer['text'] or 'source only',passage['page'])
        return passage['page'],answer['text']

    def test_related(self):
        for q,pg,value in [
            ('כמה מבנים מתוכננים לפי היתר 5980?',1,'17 מבנים דו קומתיים'),
            ('מה גובה תקציב החינוך לשנת 2026?',3,'49,405,000'),
            ('כמה הוקצה לשכר עובדי חינוך בשנת 2026?',3,'15,839,000'),
            ('מה תקציב הרווחה בשנת 2025 לאחר עדכון 1?',3,'13,733,000'),
            ('כמה ארנונה כללית בתקציב 2026?',2,'23,280,000')]:
            with self.subTest(q=q):
                page,text=self.ask(q)
                self.assertEqual(page,pg)
                self.assertIn(value,text)

    def test_limits(self):
        for q in ['מה היה התקציב המקורי בשנת 2025?', 'מה תקציב 2025 אחרי עדכון 2?',
                  'כמה הוציאה המועצה בפועל על חינוך בתקציב 2026?',
                  'מה תקציב החינוך והרווחה בשנת 2026?', 'מה תקציב תל אביב לשנת 2026?',
                  'האם היתר 5980 במגרש 167 מאפשר להתחיל בעבודות?', 'האם הבנייה הושלמה לפי היתר 5980?']:
            with self.subTest(q=q):
                self.assertFalse(self.ask(q)[1])

    def test_stale(self):
        wrong=Mock(rows={k:dict(v,sha256='0'*64) for k,v in self.catalog.rows.items()})
        self.assertEqual(self.index.lookup('מה התקציב לשנת 2026?',wrong),[])
        wrong.source.assert_not_called()


if __name__=='__main__':
    main()
