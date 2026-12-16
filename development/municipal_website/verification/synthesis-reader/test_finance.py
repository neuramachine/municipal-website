"""Synthetic single-clause boundaries with the actual PDF matching code."""
from unittest import TestCase
from unittest.mock import Mock,patch
import decision_synthesis as ds


class MoneyTests(TestCase):
    def extract(self, body, reviewed):
        with patch.object(ds.pymupdf,'open') as pdf:
            pdf.return_value.__enter__.return_value=[Mock(get_text=Mock(return_value=body))]
            return [s for _,parts in ds.page_clauses(None,[1],reviewed,{'גשר','צפוני'}) for s in parts]

    def test_joint_items(self):
        unrelated='הגדלת התקציב למבנה אחר בסך 75,000 ₪'
        exact='גשר צפוני יוגדל בסך 33,000 ₪'
        body=unrelated+' '+exact
        parts=self.extract(body,unrelated+' […] '+exact)
        self.assertNotIn(body,parts)
        self.assertEqual([x for x in parts if ds.applies({'גשר','צפוני'},set(),x)],[exact])
        self.assertEqual(self.extract(body,body),[])

    def test_repeated_amount_not_merged(self):
        body='תקציב לגשר צפוני 15,000 ₪ וסכום נוסף לאולם 15,000 ₪'
        self.assertEqual(self.extract(body,body),[])

    def test_single_spoken_amount(self):
        clause='מעדכנים את מסגרת המימון ל-2.750 מלש״ח'
        body='גשר צפוני פרויקט 724 '+clause
        self.assertEqual(self.extract(body,clause),[body])

    def test_no_expansion_with_added_value(self):
        lead='מליאת המועצה מאשרת את עבודות הפיתוח'
        body='החלטה: '+lead+' בכפוף למימון של 42,000 ₪ אושר פה אחד'
        self.assertEqual(self.extract(body,lead),[])
