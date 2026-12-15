"""Offline integrity and routing checks against an existing resident edition."""
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock
import os

from admit import admit, read, site, Path
from municipal_services import Services, checked
from resident_catalog import ResidentCatalog
import factual_answers


class ServiceChecks(TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ['L'])
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.review, cls.data = admit(Path(os.environ['R']),Path(os.environ['D'])/'references.json')
        city = cls.data['city']
        municipality = read(root/'municipalities.json')['municipalities'][city]['name_he']
        city_name, = {p['city'] for p in read(Path(__file__).with_name('inventory.json')).values()}
        cls.catalog = ResidentCatalog(root,Path(tmp.name),city_name)
        cls.services = Services(city,cls.catalog,municipality)

    def test_bindings(self):
        self.assertEqual(self.data,read(site/'data/municipal-services.json'))
        self.assertEqual(self.review,read(Path(__file__).with_name('validation.json')))
        self.assertEqual(len(self.services.sections),len(self.data['records']))
        for record,valid,*_ in self.services.sections:
            self.assertTrue(valid)
            self.assertEqual(record['quote'],checked(record,self.catalog))
        with self.assertRaises(ValueError):
            checked(dict(record,sha='0'*64),self.catalog)
        with self.assertRaises(ValueError):
            checked(dict(record,quote='wrong section'),self.catalog)
        self.assertFalse(Services('other-city',self.catalog,'other').sections)

    def ask(self, question):
        hits = self.services.lookup(question,self.catalog)
        self.assertTrue(hits,question)
        request = dict(question=question,passages=[dict(text=h['body']) for h in hits])
        reply = factual_answers.answer(Mock(side_effect=AssertionError('model called')),request,0,hits,self.catalog)
        print(question,'=>',reply['text'] or 'source only',[h['ident'] for h in hits])
        return reply['text']

    def test_procedures(self):
        for question,expected in [
                ('מה צריך כדי לקבל אישור הגשה לרישיון עסק?', 'מסירתו לפקיד הרישוי'),
                ('איך מגישים קורות חיים למשרה במועצה?', 'מסמכים'),
                ('מה התנאים להתחלת הטיפול בבקשת חופש המידע?', 'אגרת בקשה'),
                ('איך משלמים דוח חניה?', 'ניתן לשלם דוחות'),
                ('איזה סיוע מציעה מחלקת הקליטה לעולים חדשים?', 'תרגום')]:
            with self.subTest(question=question):
                self.assertIn(expected,self.ask(question))

    def test_restrictions(self):
        for q in ['האם הבקשה שלי לרישיון עסק אושרה?', 'האם מגיע לי החזר אגרה אם משכתי בקשה לרישיון עסק?',
                  'האם נרשמים לגן עכשיו?', 'האם מרכז הצעירים כבר מצא לי עבודה?',
                  'מה גובה המקדמה להיתר בנייה בשנת 2020?', 'האם קיבלתי אישור תושב?']:
            with self.subTest(question=q):
                self.assertFalse(self.ask(q))

    def test_other_routes(self):
        for q in ['מי ראש המועצה?', 'איפה טיילת חרמון?', 'מה עלות המכרז להסעות תלמידים 98/2026?',
                  'מה הטלפון של מנהלת מרכז הצעירים?', 'דליות 6']:
            self.assertIsNone(self.services.lookup(q,self.catalog))


if __name__=='__main__':
    main()
