"""Source and selection boundaries. No resident data or live models."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import pymupdf
import evidence_selection as es
import factual_answers as fa
import official_web
import research_context
from resident_catalog import visible_page


class FactualRegressions(TestCase):
    def test_definition_reserves_citation(self):
        blocks = ['"מכולה" – כלי קיבול לפסולת בלבד.', 'אין להציב מכולה בחצר ציבורית.']
        body = ' '.join(blocks)
        hit = dict(ident='item', title='מכולה', body=body,
                   focus=dict(history=False,dates=dict(published=None),blocks=blocks))
        catalog = SimpleNamespace(source=lambda ident:(None,'text/plain','verified'),
                                  rows={'item':dict(sha256='verified')})
        def answer(selection):
            chat = Mock(return_value=dict(blocks=selection,conflict=False,support='direct'))
            a = official_web.answer(chat,'האם מותר להציב מכולה בחצר ציבורית?',None,
                                    [hit],[dict(reference=1,text=body)],catalog)
            self.assertEqual(chat.call_args.args[2]['properties']['blocks']['maxItems'],1)
            return a
        a=answer([2])
        self.assertEqual([a['quote'],a['additional'][0]['quote']],blocks)
        self.assertEqual(answer([2,3])['reference'],0)

    def test_bounded_vote_does_not_prove_better_coverage(self):
        best = dict(unit='decision',body='מימון תכנית שיקום')
        page = dict(unit='html',body='תכנית שיקום רחובות מועדים')
        words = es.terms('מועדים תכנית שיקום רחובות')
        self.assertTrue(es.competing_answer(best,[best,page],words))
        self.assertFalse(es.competing_answer(best,[best,dict(page,body='מועדים')],words))

    def test_only_matching_selected_destinations(self):
        words = es.terms('טופס בקשה לתמיכה')
        directory = dict(unit='html',title='מדריך',body='support@example.test')
        block = 'בקשה לתמיכה (https://example.test/request) support@example.test'
        form = dict(unit='refreshed_web',title='טופס בקשה לתמיכה',body=block,
                    focus=dict(blocks=[block],history=False))
        pair = [directory,form]
        self.assertEqual(es.prefer_instructions([1,2],pair,words),[2,1])
        self.assertEqual(es.prefer_instructions([1],pair,words),[1])
        form['focus']['history']=True
        self.assertEqual(es.prefer_instructions([1,2],pair,words),[1,2])
        form['focus']['history']=False
        directory['body']='other@example.test'
        self.assertEqual(es.prefer_instructions([1,2],pair,words),[1,2])

    def test_identity_and_genuine_partial(self):
        head='ספריית אורן נמצאת בשכונת הגן'
        text=head+', ומשמשת גם למפגשי קריאה.'
        hit=dict(unit='html',title='תרבות',body=text,focus=dict(blocks=[text]))
        q='איזו ספרייה נמצאת בשכונת הגן?'
        self.assertTrue(fa.prose_identification(q,[hit]))
        self.assertEqual(fa.identity_span(q,text),head)
        bounded=head+', ורק אם המבנה פתוח.'
        self.assertEqual(fa.identity_span(q,bounded),bounded)
        question=q[:-1]+' ומתי היא פתוחה?'
        self.assertFalse(fa.prose_identification(question,[hit]))
        request=dict(question=question,passages=[dict(reference=1,text=text)])
        result=fa.answer(Mock(return_value=dict(support='partial',units=[1])),request,None,[hit],None)
        self.assertIn('לשאר חלקי השאלה',result['text'])

    def test_subtle_highlight_and_real_covers(self):
        for opacity,color,repeats,allowed in ((.5,(1,1,0),1,True),(1,(1,1,0),1,False),
                                             (.5,(1,1,0),2,False),(1,(1,1,1),1,False)):
            with self.subTest(opacity=opacity,color=color,repeats=repeats), pymupdf.open() as pdf:
                page=pdf.new_page()
                page.insert_text((45,100),'A sufficiently long paragraph for a small annotation.')
                for _ in range(repeats):
                    page.draw_rect((48,91,54,100),fill=color,color=None,fill_opacity=opacity)
                self.assertIs(visible_page(page),allowed)

    def test_document_creation_does_not_date_the_work(self):
        context=research_context.Context.__new__(research_context.Context)
        context.municipality='שקד'
        title='גבעת אלון'
        clause='שלב א בביצוע תשתיות ושלב ב בתכנון'
        period='Q2/29 צפי סיום'
        body=' '.join([title,clause,period])
        info=dict(date='2025-08-12',issuer='חברה',place=title,heading=title,
                  fields=[('clause',clause),('period',period)])
        index=SimpleNamespace(catalog=SimpleNamespace(rows={'source':dict(title=title)}))
        with patch.object(es,'dated_pages',return_value=[(0,'source',7,body,info)]):
            hit,=context.collect(index,None,'מה מצב גבעת אלון',None,set(),set(),None)
        self.assertEqual(hit['page'],7)
        self.assertEqual(hit['focus']['date'],info['date'])
        self.assertIn(clause,hit['focus']['text'])
        self.assertIn('צפי סיום',hit['focus']['text'])
        self.assertNotIn('2025',hit['focus']['text'])

    def test_unrelated_project_cannot_supply_an_alias(self):
        hits=[dict(unit='reviewed_context',ident=str(i),page=1,body='evidence',
                   focus=dict(subject=str(i),role=role,text='claim'))
              for i,role in enumerate(['dated report','place name'])]
        passages=[dict(reference=i,text='evidence') for i in (1,2)]
        with self.assertRaises(ValueError):
            research_context.synthesize(None,'',None,hits,passages)
