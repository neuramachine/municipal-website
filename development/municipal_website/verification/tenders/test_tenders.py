"""Functional and source-integrity tests for the local tender route, without inference."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock

from extract import folder,read,save
import factual_answers
from municipal_tenders import Tenders, checked, render, TIME, VENUE
from resident_catalog import ResidentCatalog


class TenderTests(TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(os.environ['RESIDENT'])
        tmp=TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.catalog=ResidentCatalog(root,Path(tmp.name),'Katzrin')
        city,=read(root/'municipalities.json')['municipalities']
        name=read(root/'municipalities.json')['municipalities'][city]['name_he']
        cls.tenders=Tenders(city,cls.catalog,name)

    def ask(self,q,related=None):
        hits=self.tenders.lookup(q,self.catalog,related)
        print(q,'=>',[h.get('focus',h['ident']) for h in hits or []])
        self.assertTrue(hits)
        request=dict(question=q,passages=[dict(text=h['body']) for h in hits])
        reply=factual_answers.answer(Mock(side_effect=AssertionError('unexpected generation')),
                                     request,0,hits,self.catalog)
        if reply['reference']:
            self.assertEqual(len(hits),1)
            self.assertEqual(reply['quote'],hits[0]['body'])
        else:
            self.assertTrue(all(h['unit']=='tender_result' for h in hits))
        return reply['text']

    def test_all_approved_sources(self):
        self.assertTrue(self.tenders.items)
        for item in self.tenders.items:
            self.assertTrue(item['valid'],item['doc'])
            checked(item,self.catalog)
            if 'fields' not in item:
                self.assertNotIn('review',item)
        print(len(self.tenders.items),'source locators checked in',os.environ['RESIDENT'])

    def test_version_boundaries(self):
        for q in ['האם מכרז 98/2026 פתוח?', 'מתי נסגר מכרז 81/2025?',
                  'מתי נסגר מכרז 75/2025?', 'מתי נסגר מכרז 44/2026?',
                  'מה מועד הסיום המקורי של מכרז 63/2024?',
                  'מתי נסגר מכרז 25/2021?', 'מתי נסגר מכרז 91/2025?',
                  'מתי נסגר מכרז 29/2024?', 'מתי פורסם מכרז 58/2025?',
                  'מתי התקיים סיור הקבלנים במכרז 30/2025?',
                  'מה מחיר מסמכי מכרז 17/2024?', 'מי זכה במכרז 81/2025?']:
            self.assertFalse(self.ask(q,Mock(side_effect=AssertionError('unsafe fallback'))))
        self.assertIn('12/12/2024 12:00',self.ask('עד מתי אפשר להגיש הצעות למכרז 63/2024?'))
        self.assertIn('בוטל המכרז',self.ask('האם מכרז 81/2025 בוטל?'))
        self.assertIn('עודכן ביום',self.ask('האם מכרז 5/2026 עודכן?'))

    def test_requested_field(self):
        for q,value in [('מה מחיר המכרז לשירותי מדידה?', '300 ₪'),
                        ('מה מחיר מסמכי מכרז 56/2024?', 'בתוספת מע"מ'),
                        ('מה כולל המכרז לעמדות טעינה לרכב חשמלי?', '(DC)'),
                        ('לאן מגישים את ההצעות במכרז 30/2025?', 'בתיבת המכרזים'),
                        ('מתי פורסם מכרז 98/2026?', '06/10/2026 16:00'),
                        ('מתי נסגר מכרז 85/2025?', '21/01/2026 12:00'),
                        ('מתי התקיים סיור המציעים במכרז 86/2025?', '04/01/2026'),
                        ('מה הטלפון לפרטים במכרז 25/2021?', '04-6969630')]:
            self.assertIn(value,self.ask(q))

    def test_unsupported_and_ambiguous(self):
        for q in ['מתי נסגר מכרז לשיפוץ כיכר תרבות?', 'מתי נסגר מכרז הסעות תלמידים?',
                  'כמה עלה לקנות את מכרז הניקיון 98/2026?', 'מתי נסגר מכרז 50/2025?',
                  'מה שווי החוזה במכרז 98/2026?', 'מתי נסגר מכרז 98/2026 או 35/2025?',
                  'באיזו שעה אפשר לשלוח שאלות הבהרה במכרז 85/2025?']:
            self.assertFalse(self.ask(q))

    def test_approved_evidence_fallback_only(self):
        related=Mock(return_value=[dict(ident='one',body='מכרז 98/2026 פרטים',unit='original'),
                                   dict(ident='two',body='מכרז 98/2025 פרטים',unit='original')])
        hits=self.tenders.lookup('מתי סיור הקבלנים במכרז 98/2026?',self.catalog,related)
        related.assert_called_once()
        self.assertEqual([x['ident'] for x in hits[1:]],['one'])
        self.assertTrue(all(x['unit']=='tender_result' for x in hits))

    def test_changed_source(self):
        record=next(r for r in self.tenders.items if 'fields' in r)
        for changed in (dict(record,sha='0'*64),dict(record,fields=dict(record['fields'],closing='01/01/2030'))):
            with self.assertRaises(ValueError):
                checked(changed,self.catalog)

    def test_general_routing(self):
        for q in ['מי ראש המועצה בקצרין?', 'מה הטלפון של מהנדסת המועצה?',
                  'איזו טיילת מחברת את קצרין לפארק התעשייה?', 'דליות 6']:
            self.assertIsNone(self.tenders.lookup(q,self.catalog))


if __name__=='__main__':
    main()
