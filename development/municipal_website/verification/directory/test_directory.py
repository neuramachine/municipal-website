"""Product regression checks. Pass the approved or local resident root in RESIDENT."""
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase, main
from unittest.mock import Mock

import factual_answers
from municipal_directory import Directory, checked
from official_pages import canonical
from resident_catalog import ResidentCatalog


class DirectoryChecks(TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ['RESIDENT'])
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.catalog = ResidentCatalog(root,Path(tmp.name),'Katzrin')
        cls.city, = json.loads((root/'municipalities.json').read_bytes())['municipalities']
        cls.directory = Directory(root,cls.city,cls.catalog)

    def search(self, query):
        hits = self.directory.lookup(query,self.catalog)
        print(query, '=>', 'general search' if hits is None else
              [h.get('focus',h['body'][:65]) for h in hits] or 'no direct answer')
        return hits

    def test_all_source_receipts(self):
        entries = self.directory.entries
        self.assertTrue(entries)
        for row,_,valid in entries:
            self.assertTrue(valid)
            self.assertEqual(checked(row,self.catalog)['body'],row['quote'])
        print(len(entries),'entries checked in',os.environ['RESIDENT'])

    def test_question_scope(self):
        for query in ('מי ראש המועצה?', 'מי ראש המועצה בבית שמש?'):
            self.assertEqual(canonical(query,{'בית שמש'}),'מי ראש המועצה')
        self.assertEqual(canonical('מי ראש המועצה בשמש?',{'בית שמש'}),'מי ראש המועצה בשמש')
        for q in ('מי היה ראש המועצה ב-2020?', 'מי לא ראש המועצה?', 'מי סגן ראש המועצה?',
                  'מי ראש המועצה 17?', 'מי ראש המועצה בחיפה?', 'מה הטלפון של יעל שרביט גזבר המועצה?'):
            self.assertEqual(self.search(q),[])

    def test_unrelated_requests(self):
        for q in ('איזו טיילת מחברת את קצרין לפארק התעשייה?', 'איך מקבלים חשבון במייל?',
                  'מה החליט ראש המועצה לגבי התקציב?', 'עד כמה שעות טיפול יש פטור מאגרה?', 'הזית 12'):
            self.assertIsNone(self.search(q))

    def test_roles_offices_and_contacts(self):
        for q,value in [('מי המנכ״ל של המועצה?', 'ישי ליבשטיין'),
                        ('מה המייל של מנהלת מחלקת החינוך?', 'Chinuch@Qatzrin.muni.il'),
                        ('מי רכז הנגישות?', 'גולן דהן'),
                        ('מה שעות קבלת הקהל במחלקת הגבייה?', 'אין קבלת קהל'),
                        ('מה שעות קבלת קהל בהנדסה?', 'מענה טלפוני בלבד'),
                        ('מה הטלפון של מוקד 106?', '6962536'),
                        ('מה התפקיד של יעל שרביט?', 'מהנדסת מועצה'),
                        ('מה הטלפון של יעל שרביט?', '04-6969601')]:
            hit, = self.search(q)
            chat = Mock(side_effect=AssertionError('Unexpected model generation'))
            answer = factual_answers.answer(chat,dict(question=q,passages=[dict(text=hit['body'])]),0,[hit],self.catalog)
            self.assertIn(value,answer['text'])
            self.assertEqual(answer['quote'],hit['body'])

    def test_ambiguous_or_restricted(self):
        for q in ('מה הטלפון של מפקח בניה?', 'מה הפקס של דובר המועצה?', 'מה המייל של מחלקת הנדסה?'):
            hits = self.search(q)
            self.assertTrue(hits)
            self.assertEqual({h['unit'] for h in hits},{'directory_result'})
            if 'מפקח' in q:
                self.assertEqual(len(hits),2)

    def test_changed_evidence(self):
        row = self.directory.entries[0][0]
        for changed in [dict(row,sha='0'*64), dict(row,quote=row['quote']+'!')]:
            with self.assertRaises(ValueError):
                checked(changed,self.catalog)

    def test_answer_name_is_not_a_query_constraint(self):
        text = 'שם = יעל שרביט | תפקיד = מהנדסת מועצה | טלפון = 04-6969601'
        hit = dict(ident='synthetic',unit='directory',pages=[1])
        for q,proposed,ok in [
                ('מה הטלפון של מהנדסת המועצה?', 'יעל שרביט', True),
                ('מה הטלפון של יעל שרביט?', 'יעל שרביט', True),
                ('מה הטלפון של יעל כהן?', 'יעל כהן', False),
                ('מה הטלפון של יעל כהן?', 'יעל שרביט', False),
                ('מה הטלפון של יעל כהן?', '', False)]:
            chat = Mock(return_value=dict(fields=[1],complete=True,address_lookup=False,requested_person=proposed))
            request = dict(question=q, municipality='Town', passages=[dict(reference=1,title='הנדסה',text=text)])
            result = factual_answers.answer(chat,request,0,[hit],self.catalog)
            print(q,proposed,'=>',result['text'] or 'withheld')
            self.assertEqual(bool(result['reference']),ok)


if __name__=='__main__':
    main()
