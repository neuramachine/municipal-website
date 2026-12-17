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
        self.assertEqual(result['text'],text+' — ייתכן שהתשובה חלקית.')
        self.assertEqual(result['quote'],text)

    def test_tender_selection_does_not_establish_absence(self):
        # N26, doc-0345c01a970c40f3264e, page 1. Supply the saved blocks as ordinary HTML.
        blocks = ['היקף משרה: 100%',
                  'מכרז פנימי חיצוני 78-2026 מזכיר.ה ליחידה לפיתוח כלכלי ומיצוי משאבים >>>> '
                  '(https://katsrin.com/uploads/n/1783438969.3234.pdf)']
        body = ' '.join(blocks)
        hit = dict(unit='html', title='מכרז כ"א פנימי חיצוני מס\' 78/2026 מזכיר/ה ליחידה לפיתוח כלכלי ומיצוי משאבים',
                   body=body, focus=dict(blocks=blocks))
        question = ('ראיתי מכרז למזכירות ביחידה לפיתוח כלכלי ומיצוי משאבים. '
                    'מה אחוז המשרה והאם גם מועמד מבחוץ יכול לגשת?')
        request = dict(question=question, passages=[dict(reference=1, text=body)])
        for support, units, expected in [
                ('partial', [1], blocks[0]+' — ייתכן שהתשובה חלקית.'),
                ('direct', [1,2], blocks[0]+' · '+blocks[1].split(' (')[0]),
                ('unrelated', [1], ''), ('partial', [], '')]:
            with self.subTest(support=support, units=units):
                chat = Mock(return_value=dict(support=support, units=units))
                result = fa.answer(chat, request, None, [hit], None)
                chat.assert_called_once()
                self.assertEqual(result['text'], expected)
                self.assertEqual(result['quote'], body if expected else '')
                self.assertEqual(result['reference'], 1 if expected else 0)
                self.assertEqual(result['additional'], [])

    def test_partial_selection_without_relevant_evidence_abstains(self):
        text = 'הרישום לסדנת ציור פתוח למבוגרים בלבד.'
        hit = dict(unit='html', title='פעילויות', body=text)
        request = dict(question='מתי פתוחה הבריכה וכמה עולה הכניסה?',
                       passages=[dict(reference=1, text=text)])
        chat = Mock(return_value=dict(support='partial', units=[1]))
        result = fa.answer(chat, request, None, [hit], None)
        chat.assert_called_once()
        self.assertEqual((result['reference'], result['text'], result['quote'], result['additional']),
                         (0, '', '', []))

    def test_partial_notice_once_across_qualified_statements(self):
        texts = ['הרישום לסדנת ציור פתוח למבוגרים בלבד.', 'סדנת ציור מותנית באישור מראש.']
        hits = [dict(unit='html', title='סדנת ציור', body=text) for text in texts]
        request = dict(question='למי מיועדת סדנת ציור, מה התנאים וכמה עולה הרישום?',
                       passages=[dict(reference=i, text=t) for i,t in enumerate(texts,1)])
        chat = Mock(return_value=dict(support='partial', units=[1,2]))
        result = fa.answer(chat, request, None, hits, None)
        chat.assert_called_once()
        self.assertEqual((result['reference'], result['text'], result['quote']), (1, texts[0], texts[0]))
        self.assertEqual(result['additional'], [dict(reference=2, quote=texts[1],
                                                    text=texts[1]+' — ייתכן שהתשובה חלקית.')])

    def test_specialist_verification_limit_is_preserved(self):
        quote = 'פניות בנושא רישום בטלפון 04-0000000'
        focus = quote+' לשאלה הנוספת לא נמצא מענה מאומת.'
        hit = dict(unit='official_partial', body=quote, focus=focus)
        request = dict(question='מה הטלפון לרישום ומתי פתוח?', passages=[dict(reference=1, text=quote)])
        chat = Mock()
        result = fa.answer(chat, request, None, [hit], None)
        chat.assert_not_called()
        self.assertEqual((result['reference'], result['text'], result['quote']), (1, focus, quote))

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
