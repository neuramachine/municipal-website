"""Exercise answer construction with controlled selections and no inference."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import factual_answers as fa
from verification.test_composition import passage


class NarrativeTests(TestCase):
    def construct(self, question, hits, reply, text_id=None, raw=None):
        with TemporaryDirectory() as folder:
            text = Path(folder)/'article.txt'
            if text_id:
                text.write_text(raw or next(h['body'] for h in hits if h['ident']==text_id))
            catalog = SimpleNamespace(source=lambda doc: (
                text if doc==text_id else Path(folder)/'paper.pdf', None, None))
            request = dict(question=question,municipality='Katzrin',passages=[
                dict(reference=n,title=h['title'],text=h['body']) for n,h in enumerate(hits,1)])
            chat = Mock(return_value=reply)
            out = fa.answer(chat, request, None, hits, catalog)
            self.assertLessEqual(chat.call_count,1)
            return out, chat.call_args.args[1] if chat.called else {}

    def test_saved_mixed_delivery(self):
        # D4, original page 87 block and the competing aligned rental line.
        question = 'לפי לוח הזמנים שפורסם, מתי מתוכננת המסירה במתחמים בפרויקט הרמה?'
        schedule = (
            'בהמשך, החליטה ועדת המכרזים העליונה במשב"ש לעדכ ן ולפצל את מועדי הביצוע והמסירה כך '
            'שמועד הסיום והמסירה ביחס למתחמיםC2 , B1 ו- D1 נקבע ליום 26.12.2029 והמועד האמור ביחס '
            'ליתרת הפרויקט נקבע ליום 31.12.2030 .'
        )
        raw = (
            'העסקה היא חלק מתוכנית של קק"ל לחיזוק הגליל, הגולן וקו העימות. הדירות שנרכשו ישמשו '
            'להשכרה ארוכת טווח בתנאים מועדפים עבור משפחות צעירות, אנשי חינוך וגרעינים משימתיים, '
            'במטרה לחזק את המרקם הקהילתי ולהגדיל את הביקוש למגורים באזור.'
        )
        notice = passage(schedule, doc='prospectus', page=87)
        article = passage(raw, doc='article', page=1, lines=[raw])
        hits = [notice, article]
        result, payload = self.construct(question,hits,dict(units=[1],intent='schedule',
            support='direct',address_lookup=False),article['ident'],raw)
        self.assertNotIn('fields',payload)
        self.assertEqual(result['quote'],schedule)
        self.assertEqual(result['quote'],payload['sources'][0]['units'][0][-1])
        self.assertEqual((result['reference'],hits[0]['page']),(1,87))
        self.assertIn('26.12.2029',result['text'])
        self.assertIn('31.12.2030',result['text'])
        self.assertIn('אישי',result['text'])
        self.assertNotIn('קק"ל',result['text'])

    def test_complete_field_cannot_bypass_relevance(self):
        text = 'תכנית הקיץ העירונית לתלמידי חטיבת הביניים'
        hit = passage(text,lines=[text])
        out, payload = self.construct('מתי פתיחת בריכת השחייה העירונית?', [hit],
            dict(fields=[1],complete=True,address_lookup=False),hit['ident'])
        self.assertTrue(payload['fields'])
        self.assertEqual(out['reference'],0)

    def test_mixed_sources_both_orders(self):
        line = 'מרכז האמנות העירוני מציע לציבור מגוון פעילויות לכל המשפחה.'
        fact = 'פתיחת מרכז האמנות העירוני נקבעה ליום 3.6.2032.'
        article = passage(line,doc='news',lines=[line])
        notice = passage(fact,doc='notice')
        for hits in ([article,notice],[notice,article]):
            out, payload = self.construct('מתי פתיחת מרכז האמנות העירוני?',hits,
                dict(units=[1],support='direct',intent='schedule',established='schedule',
                     address_lookup=False),'news')
            self.assertEqual(payload['sources'][0]['units'][0][-1],fact)
            self.assertEqual(out['reference'],hits.index(notice)+1)
            self.assertEqual(out['quote'],fact)

    def test_mismatched_event_and_unrelated_selection(self):
        line = 'מרכז האמנות העירוני הוקם ביום 3.6.2020.'
        hit = passage(line,lines=[line])
        for intent in ('schedule','other'):
            out,_ = self.construct('מתי פתיחת מרכז האמנות העירוני?', [hit],
                dict(units=[1],support='direct',intent=intent,established='past_event',
                     address_lookup=False),hit['ident'])
            self.assertFalse(out['reference'])

    def test_register_identity_preserved(self):
        fields = ['"id": 918','"name": "Town gallery"','"address": "Hill Street"']
        hit = passage(*fields,unit='record')
        hit['body'] = ', '.join(fields)
        out,_ = self.construct('address for record 918?', [hit],dict(support='direct',fields=[3]))
        self.assertIn('918',out['text'])
        self.assertIn('Hill Street',out['text'])

    def test_competing_sentences_survive_without_calendar_filter(self):
        one = 'ההרשמה לחוג המחול מתבצעת באתר העירייה.'
        two = 'חוג המחול מתקיים באולם המרכז הקהילתי.'
        hits = [passage(one,doc='notice'),passage(two,doc='article',lines=[two])]
        out, payload = self.construct('איך מתבצעת ההרשמה לחוג המחול והיכן מתקיים חוג המחול?',
            hits,dict(units=[1,2],support='direct',address_lookup=False),'article')
        self.assertEqual(len(payload['sources']),2)
        self.assertEqual(out['quote'],one)
        self.assertEqual(out['additional'][0]['quote'],two)
