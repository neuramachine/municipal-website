"""Mechanical checks with invented inputs. No municipal labels or model calls."""
from unittest import TestCase
from unittest.mock import Mock, patch
from types import SimpleNamespace

import decision_synthesis as ds
import local_answers


class SynthesisTests(TestCase):
    def test_exact_alignment(self):
        phrase='המועצה אישרה הקצבה של 3.15 מיליון ש״ח למבנה'
        self.assertTrue(ds.aligned('8 '+phrase, phrase))
        for altered in ('315','3,15','33.15'):
            self.assertFalse(ds.aligned(phrase.replace('3.15',altered), phrase))
        self.assertFalse(ds.aligned(phrase.replace('מיליון','אלף'), phrase))

    def test_never_guess_page(self):
        text='המועצה אישרה את התקציב לפיתוח הדרך החדשה'
        pdf = [Mock(get_text=Mock(return_value=text)) for _ in range(3)]
        with patch.object(ds.pymupdf,'open') as opened:
            opened.return_value.__enter__.return_value=pdf
            self.assertEqual(list(ds.page_clauses(None,[1,3],text)),[])
            pdf[0].get_text.return_value=''
            self.assertEqual(list(ds.page_clauses(None,[1,3],text)),[(3,[text])])

    def setUp(self):
        self.query='מה השתנה בפיתוח הדרך?'
        self.passages=[dict(reference=i,text='מליאת המועצה מאשרת תקציב של '+str(i)+' מיליון ש״ח לפיתוח הדרך בכפוף להיתר') for i in range(1,5)]
        self.hits=[dict(ident=str(i),page=3,body=p['text'],unit='synthesis',
                        focus=dict(limit='vote',subject='מידע חסוי',role='decision',date=f'202{i}-01-01')) for i,p in enumerate(self.passages,1)]

    def render(self,refs,gap='none'):
        chat=Mock(return_value=dict(refs=refs,gap=gap))
        result=ds.compose(chat,self.query,None,self.hits,self.passages)
        return local_answers.quoted_statements(result,self.passages,limit=4)

    def test_preserve_four_distinct_bindings(self):
        items=self.render([1,2,3,4],'spending')
        self.assertEqual(len(items),4)
        for i,s in enumerate(items,1):
            self.assertEqual(s['quote'],self.passages[i-1]['text'])
            self.assertIn(str(i)+' מיליון ש״ח לפיתוח הדרך בכפוף להיתר',s['text'])
            self.assertNotIn('מידע חסוי',s['text'])
        self.assertIn(ds.GAPS['spending'],items[-1]['text'])

    def test_bad_plan_and_conflict(self):
        self.assertEqual(self.render([1,1]),self.render([1]))
        for refs in [[True],[0],[5],[],[1,2,'3']]:
            self.assertFalse(self.render(refs))
        self.assertFalse(self.render([2],'conflict'))
        self.assertFalse(self.render([2],gap='בוצע'))
        self.assertNotIn('בהמשך',self.render([4,2])[1]['text'])
        self.query+=' 875/2021'
        self.assertFalse(self.render([1]))
        self.query='מה השתנה?'
        self.passages[0]['text']='טקסט חדש'
        self.assertFalse(self.render([1]))

    def test_no_private_or_negative_scope(self):
        for q in ('מה החליטו לגבי הבקשה שלי?', 'מה לא השתנה?'):
            self.assertFalse(ds.broad(q))

    def test_hidden_web_and_duplicate(self):
        ctx=SimpleNamespace(decisions={})
        from research_context import Context
        ctx.hit=Context.hit
        row=dict(title='דרך',ident='x',page=1,pages=[1],body='הודעה על פיתוח הדרך וסלילה נוספת במתחם',unit='refreshed_web',score=1)
        row['focus']=dict(history=False,dates={'published':''},blocks=[row['body']])
        idx=SimpleNamespace(context=ctx,web=SimpleNamespace(hidden={'y'}),catalog=SimpleNamespace(rows={'x':{'title':'דרך'}}))
        with patch.object(ds,'decisions',return_value=[]):
            check=Mock()
            result=ds.assemble(idx,None,self.query,[],[],set(),set(),check,[(r,None,True) for r in [row,row,dict(row,ident='y')]],{})
            self.assertIsNone(result)
            check.assert_called_once_with('x')
