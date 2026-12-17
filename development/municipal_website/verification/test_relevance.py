"""Synthetic Reader cases. Mocks test the contract, not model accuracy."""
from unittest import TestCase
from unittest.mock import Mock, patch

import factual_answers as fa
import local_answers
from verification.test_composition import passage


class RelevanceTests(TestCase):
    def test_public_search_cannot_verify_private_status(self):
        with patch.dict('os.environ', MUNICIPAL_DECISION_SYNTHESIS='0'), patch.object(
                local_answers.search_index, 'snapshot', return_value=(None,{'town':'עיר הגפן'},None,{})), patch.object(
                local_answers, 'ask_from_passages') as ask:
            result=local_answers.ask('האם הפנייה שלי עדיין פתוחה?', 'town', '')
            self.assertEqual((result['status'],result['statements'],result['results']),
                             ('insufficient_evidence',[],[]))
            ask.assert_not_called()
            local_answers.ask('איפה אוכל לבדוק את מצב הפנייה שלי?', 'town', '')
            ask.assert_called_once()

    def choose(self, chat, question='למי מגישים ערר על החלטת ועדת השילוט בעיר הגפן?'):
        sources=[dict(title='עיר הגפן',blocks=[
            [1,'חברת השילוט תגיש למנהל העבודה תצהיר חתום.'],
            [2,'תושבים יכולים להגיש ערר על החלטת ועדת השילוט למזכירות הוועדה.'],
            [3,'המזכירות שולחת פרוטוקול לחברי הוועדה.']])]
        shape=dict(properties=dict(blocks=dict(type='array',items=dict(type='integer'),maxItems=2),
                                   conflict=dict(type='boolean')))
        return fa.select_units(chat,question,sources,shape,'',80,None)

    def test_recipient_requires_direct_evidence_for_same_actor(self):
        proposed=dict(request='recipient',evidence_kind='recipient',support='direct',blocks=[1],conflict=False)
        chat=Mock(return_value=proposed)
        self.assertFalse(self.choose(chat))
        chat.assert_called_once()

    def test_conflict_or_missing_evidence_never_retries(self):
        reply=dict(request='rule',evidence_kind='rule',support='direct',blocks=[1],conflict=False)
        for update in [dict(conflict=True),dict(support='wrong_action'),dict(support='wrong_actor'),
                       dict(request='private_live'),dict(evidence_kind='unsupported'),dict(blocks=[4]),
                       dict(request='phone',evidence_kind='phone')]:
            chat=Mock(return_value=dict(reply,**update))
            self.assertFalse(self.choose(chat))
            chat.assert_called_once()
        chat=Mock(return_value=reply)
        self.assertEqual(self.choose(chat)['blocks'],[1])
        chat.assert_called_once()

    def test_disagreement_abstains_without_an_extra_call(self):
        chat=Mock(return_value=dict(request='status',evidence_kind='rule',support='direct',blocks=[1]))
        self.assertFalse(self.choose(chat))
        chat.assert_called_once()

    def test_separate_scope_and_date_pairs(self):
        text=('הנהלת המועצה קבעה שמועד פתיחת המרכז עבור הקהל הרחב נקבע ליום 8.3.2032 '
              'והמועד הנוסף עבור חברי המועדון נקבע ליום 6.3.2032.')
        rendered=fa.scheduled_dates(text)
        self.assertIn('הקהל הרחב — 8.3.2032',rendered)
        self.assertIn('חברי המועדון — 6.3.2032',rendered)
        for unsupported in [text+' בכפוף לקבלת אישור.', 'בתנאי שיתקבל אישור '+text,
                            'בישיבה 21 '+text,text.replace('והמועד','והמחיר')]:
            self.assertIsNone(fa.scheduled_dates(unsupported))

    def test_time_has_to_describe_the_requested_event(self):
        def answer(question,statement,asked,observed):
            chat=Mock(return_value=dict(intent=asked,established=observed,units=[1],
                                        support='direct',address_lookup=False))
            hit=passage(statement,doc='גבעת גלים')
            request=dict(question=question,municipality='גבעת גלים',passages=[dict(reference=1,text=statement)])
            return fa.compose_passages(chat,request,None,[hit],dict(used=[]),
                                       lambda *_:dict(reference=0))
        past='מתי נפתח מרכז האמנות?'
        fact='מרכז האמנות נפתח לציבור ביום 2.4.2030.'
        future='פתיחת מרכז האמנות צפויה ביום 5.8.2031.'
        self.assertEqual(answer(past,fact,'past_event','past_event')['quote'],fact)
        self.assertEqual(answer('מה התחזית לפתיחת מרכז האמנות?',future,'forecast','forecast')['quote'],future)
        for requested in ('past_event','schedule','guarantee','previous_schedule'):
            self.assertFalse(answer(past,future,requested,'forecast')['reference'])

    def test_bounded_procedure_preserves_numbering_and_conditions(self):
        full='איך נרשמים? 1. ממלאים טופס. 2. מצרפים מסמכים. 3. שולחים למזכירות.'
        self.assertEqual(fa.numbered_steps(full)[1],'2. מצרפים מסמכים.')
        for invalid in [full.replace('2.', '4.'),full+' בתנאי שהרישום פתוח.',full.split('? ')[1]]:
            self.assertEqual(fa.numbered_steps(invalid),[invalid])

    def test_no_removal_of_dependent_amounts(self):
        statement='נרשמו מאה משתתפים (חוג ספורט כולל 30 ילדים ועוד 20 מבוגרים) '+('לפרטים נוספים '*8)
        self.assertNotIn('נוספים',fa.scoped_breakdown(statement,{'חוג','ספורט'}))
        for suffix in [' בתנאי שהאולם ייפתח.', ' ללא אישור.']:
            self.assertEqual(fa.scoped_breakdown(statement+suffix,{'חוג','ספורט'}),statement+suffix)
