"""Source-unit and rendering contracts. No external data or inference."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import evidence_selection as es
import factual_answers as facts
import local_answers


def passage(*blocks, doc='north', page=3, unit='original', **focus):
    return dict(ident=doc, title='פרסום עירוני', unit=unit, page=page, pages=[page],
                body=' '.join(blocks), focus=dict(blocks=list(blocks), **focus))


def compose(question, hits, units, *, support='direct', intent='other', change=None):
    request = dict(question=question, municipality='עיר הנחל',
                   passages=[dict(text=h['body'], reference=n) for n,h in enumerate(hits,1)])
    def select(*args, **kwargs):
        if change:
            change()
        return dict(units=units, support=support, intent=intent, address_lookup=False)
    return facts.compose_passages(select, request, None, hits, dict(used=[]),
                                  lambda *args: dict(reference=0, text='', additional=[]))


class CompositionTests(TestCase):
    def test_revised_scopes_stay_together(self):
        old = 'פתיחת גשר הנחל נקבעה תחילה ליום 1.5.2031.'
        revised = 'פתיחת גשר הנחל נדחתה ליום 4.7.2031 להולכי רגל וליום 5.9.2031 לרכב.'
        h = passage(old, revised)
        q = 'מתי צפויה פתיחת גשר הנחל?'
        result = compose(q,[h],[2],intent='schedule')
        self.assertEqual(result['quote'],revised)
        self.assertIn(revised,result['text'])
        self.assertNotIn('1.5.2031',result['text'])
        for intent in ('past_event','guarantee','forecast'):
            self.assertFalse(compose(q,[h],[2],intent=intent)['reference'])
        self.assertFalse(compose(q,[h],[1,2],support='conflict',intent='schedule')['reference'])

    def test_period_requires_verified_column_and_scope(self):
        label = 'Q3/32 מועד פתיחת הספרייה'
        header = 'מרכז תרבות הגבעה'
        flat = header+' '+label+' 460 מיליון ₪ הכנסות שנתיות'
        q = 'מה הצפי למועד פתיחת הספרייה במרכז תרבות הגבעה?'
        self.assertFalse(list(facts.prose_units(passage(flat,metrics={}))))
        hit = passage(flat,metrics=dict(heading=header,fields=[('period',label)]))
        result = compose(q,[hit],[1],intent='forecast')
        self.assertIn('Q3/32',result['text'])
        self.assertIn(header,result['quote'])
        self.assertNotIn('460',result['quote']+result['text'])
        for intent in ('past_event','schedule','guarantee'):
            self.assertFalse(compose(q,[hit],[1],intent=intent)['reference'])
        self.assertFalse(compose('מה צפי ההכנסות במרכז תרבות הגבעה?',[hit],[1],intent='forecast')['reference'])

    def test_bound_sources_and_independent_part(self):
        age = 'קייטנת החורף פתוחה לילדים מגיל שש.'
        apply = 'הרישום לקייטנת החורף נעשה באתר העירייה.'
        q = 'מה גיל הכניסה לקייטנת החורף ואיך מתבצע הרישום?'
        a,b = passage(age),passage(apply,doc='south',page=8)
        result = compose(q,[a,b],[2,1])
        self.assertEqual((result['reference'],result['quote']),(2,apply))
        self.assertEqual(result['additional'],[dict(reference=1,quote=age,text=age)])
        change = lambda: b.update(body='changed')
        part = compose(q,[a,b],[1,2],support='independent_part',change=change)
        self.assertEqual(part['text'],age+facts.PARTIAL_NOTICE)
        b['body'] = apply
        self.assertFalse(compose(q,[a,b],[1,2],change=change)['reference'])

    def test_untrusted_ids_subject_and_number(self):
        h = passage('ההרשמה לחוג שחייה נפתחת בחודש יוני.')
        for ids in ([True],[0],[3],['1'],[1,1,1],[]):
            self.assertFalse(compose('מתי ההרשמה לחוג שחייה?',[h],ids)['reference'])
        self.assertFalse(compose('היכן נמצא מסוף הרכבת?',[h],[1])['reference'])
        self.assertFalse(compose('מתי ההרשמה לחוג שחייה 49?',[h],[1])['reference'])
        self.assertFalse(compose('מתי אקבל הודעה על ההרשמה לחוג שחייה?',[h],[1])['reference'])

    def test_conditions_missing_and_money(self):
        statement = 'הכניסה לגן העירוני תתאפשר למבקרים.'
        condition = 'בכפוף לאישור מראש של מנהל האתר.'
        h = passage(statement,condition)
        self.assertEqual(list(facts.prose_units(h)),[('clause',h['body'],'')])
        h['body'] = statement
        self.assertFalse(list(facts.prose_units(h)))
        for text in ['אושר לגינה תקציב בסך 52,000 ₪.', 'סכום ששולם בפועל 45 שקלים.',
                     'Q2/30 תאריך פתיחה 45 מיליון ₪ רווח.']:
            self.assertFalse(list(facts.prose_units(passage(text))))
        self.assertFalse(compose('מה עלות הגינה?',[],[])['reference'])

    def test_cut_cell_must_be_unique_and_contiguous(self):
        cell = ('בעיר הגבעה נקבעה תכנית פיתוח לפארק הציבורי החדש ' * 3)+'הכוללת גם גן משחקים.'
        window = 'שורה אחרת '+cell[:95]
        page = Mock()
        page.get_text.side_effect = lambda **kw: cell if kw else 'שורה אחרת '+cell
        row = SimpleNamespace(cells=[(1,2,3,4)])
        page.find_tables.return_value.tables = [SimpleNamespace(rows=[row])]
        terms = es.terms('תכנית פיתוח לפארק הציבורי בעיר הגבעה')
        self.assertEqual(es.complete_cell(page,window,terms),cell)
        self.assertIsNone(es.complete_cell(page,window,{'תזמורת'}))
        row.cells.append((1,2,3,4))
        self.assertIsNone(es.complete_cell(page,window,terms))

    def test_only_whole_lines_inside_selected_window(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'source.txt'
            title = 'המחלקה לחינוך ותרבות בעיר החוף'
            line = 'ההרשמה לצהרונים מתבצעת באתר עיר החוף.'
            path.write_text(title+'\nתפריט\n'+line+'\n'+title+'\nשורה נוספת מחוץ לציטוט')
            h = passage(line,title)
            es.passage_layout(SimpleNamespace(source=lambda _:(path,'text/plain','verified')), h,set())
            self.assertEqual(h['focus']['lines'],[line,title])

    def test_wire_ids_cannot_set_dates_or_links(self):
        part = 'פתיחת פארק האגם נקבעה ליום 1.5.2032.'
        h = passage(part)
        q = 'מתי פתיחת פארק האגם?'
        request = dict(question=q,municipality='עיר האגם',
                       passages=[dict(reference=1,text=part,title=h['title'])])
        fake = dict(units=['E1'],support='direct',intent='schedule',address_lookup=False,
                    reference=91,text='1.4.2045',href='http://invalid.example')
        with patch.object(local_answers,'chat',return_value=fake) as chat:
            out = facts.compose_passages(local_answers.evidence_chat,request,None,[h],dict(used=[]),Mock())
        chat.assert_called_once()
        self.assertEqual(out['reference'],1)
        self.assertEqual(out['quote'],part)
        self.assertNotIn('2045',str(out))
        self.assertNotIn('href',out)
