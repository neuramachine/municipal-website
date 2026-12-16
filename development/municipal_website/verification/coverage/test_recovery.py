"""Synthetic contract checks. No model calls or resident evaluation data."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import answer_recovery as recovery
import local_answers


class RecoveryTests(TestCase):
    def test_rewrite_constraints(self):
        original='פרויקט 31/2031 לפני שלב 4 בסך 2.75% לא בוצע'
        for token in ['31/2031','לפני','4','2.75%','לא']:
            self.assertFalse(recovery.safe_query(original,original.replace(token,'')))
        self.assertTrue(recovery.safe_query(original,original+'?'))
        self.assertFalse(recovery.safe_query(original,original+' 90'))
        self.assertFalse(recovery.safe_query('אולם פתוח','חשבון סגור'))

    def test_protected(self):
        r=recovery.Recovery('x')
        r.observe(Mock(),[],[])
        chat=Mock()
        self.assertEqual(r.attempt(chat,None,[]),[])
        r.observe(Mock(),[],None)
        for unit in ['report','directory','directory_result','official_contact','reviewed_pdf','official_pdf']:
            self.assertEqual(r.attempt(chat,None,[dict(unit=unit)]),[])
        chat.assert_not_called()

    def test_no_new_financial_basis(self):
        index=SimpleNamespace(directory=SimpleNamespace(municipality='עיר'),
              pdfs=SimpleNamespace(records=[dict(doc='a',letter=dict(approved=True,actual=False,year=2034,update=None))]))
        for terms in ['הוצאה','ביצוע','תוספת','חינוך','עדכון 2','לא אושר']:
            self.assertEqual(recovery.approval_option(index,'תקציב 2034 '+terms,[dict(ident='a')]),[])

    def test_verified_evidence_only(self):
        hit=dict(body='abc',ident='a',pages=[3],page=3)
        for h,quote in [(hit,'d'),(dict(hit,pages=[2,3]),'a')]:
            with self.assertRaises(ValueError):
                local_answers.bind_recovery([(h,quote,'answer')],'c','city')
        rows,statements=local_answers.bind_recovery([(hit,'abc','answer')],'c','city')
        self.assertEqual(statements[0]['reference'],1)
        self.assertTrue(rows[0]['href'].endswith('#page=3'))

    def test_budget_and_conflict(self):
        index=SimpleNamespace(synthesis=True,web=SimpleNamespace(hidden=set()),catalog=None)
        q='פעילות במועדון'
        for refs,conflict,answer in [([1],True,False),([True],False,False),([3],False,False),([1],False,True)]:
            r=recovery.Recovery(q)
            r.observe(index,[],None)
            hit=dict(ident='one',body='abc',title='original',unit='official_service',focus='answer')
            chat=Mock(side_effect=[dict(search=q,public=True,multiple=False),
                                   dict(refs=refs,gap='none',conflict=conflict)])
            with patch.object(recovery,'services',return_value=[hit]):
                self.assertEqual(bool(r.attempt(chat,None,[])),answer)
                self.assertEqual(r.attempt(chat,None,[]),[])
            self.assertEqual(chat.call_count,2)
            self.assertEqual(chat.call_args.args[1]['question'],q)
