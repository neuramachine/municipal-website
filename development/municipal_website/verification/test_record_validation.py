"""Synthetic records and deliberately misleading extractions. No live service."""
from hashlib import sha256
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock

import factual_answers as facts
import local_answers
import search_index

HEAD = ('שם המכרז','תאריך פרסום המכרז','מועד סיום המכרז')
EAST = ('מכרז 79/2031 גינון במזרח','02/03/2031 08:15','23/03/2031 15:45')
WEST = ('מכרז 80/2031 סלילה במערב','03/03/2031 08:15','27/03/2031 14:30')
QUESTION = 'מתי נסגר מכרז 79/2031?'
CLOSE = HEAD[2]+' = '+EAST[2]
POST = HEAD[1]+' = '+EAST[1]


def record(values, labels=HEAD):
    return ' | '.join(f'{k} = {v}' for k,v in zip(labels,values,strict=True))


def table(rows, labels):
    def tr(tag, cells):
        return '<tr>'+''.join(f'<{tag}>{escape(c)}</{tag}>' for c in cells)+'</tr>'
    return '<main><table>'+tr('th',labels)+''.join(tr('td',r) for r in rows)+'</table></main>'


class RecordTests(TestCase):
    def answer(self, query=QUESTION, extraction=CLOSE, *, rows=(EAST,), labels=HEAD,
               passage=None, second=None, support='direct', unit='html', html=None,
               status='native_text_indexed', corrupt=False, link=None, title='נושא'):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'sheet.html'
            path.write_text(html or table(rows,labels),encoding='utf-8')
            digest = sha256(path.read_bytes()).hexdigest()
            if corrupt:
                path.write_bytes(path.read_bytes()+b' ')
            source = Mock(return_value=(path,'text/html',digest))
            catalog = SimpleNamespace(rows={'paper':dict(sha256=digest,retrieval_status=status)},source=source)
            hit = dict(unit=unit,ident='paper',title=title,page=1,pages=[1],status='page_text',
                       source=link if link is not None else search_index.original('paper'),
                       body='[עמודים 1] '+(passage or record(rows[0],labels)))
            hits = [hit] if not second else [hit,dict(hit,body='[עמודים 1] '+second)]
            passages = local_answers.passage_evidence(hits)
            request = dict(question=query,municipality='Town',selected_record_title=None,passages=passages)
            reply = dict(reference=1,text=extraction,address_lookup=False,support=support)
            chat = Mock(return_value=reply)
            answer = facts.answer(chat,request,0,hits,catalog)
            chat.assert_called_once()
            if status.startswith(('sealed','excluded')):
                source.assert_not_called()
            return local_answers.quoted_statements(answer,passages)

    def test_label_and_identifier_in_one_row(self):
        self.assertEqual(self.answer(),[dict(reference=1,quote=record(EAST),
                                            text=record(EAST).split(' | ')[0]+' | '+CLOSE)])
        self.assertTrue(self.answer('עד איזו שעה ניתן להגיש הצעות למכרז 79/2031?'))
        self.assertTrue(self.answer('מה תאריך פרסום המכרז 79/2031?',POST))

    def test_both_requested_complete_fields_only(self):
        q = 'מתי פורסם מכרז 79/2031 ומתי נסגר?'
        for join in [' | ','\n']:
            self.assertEqual(self.answer(q,POST+join+CLOSE)[0]['text'],record(EAST))
        self.assertFalse(self.answer(q,CLOSE))
        self.assertFalse(self.answer(q,POST))
        self.assertFalse(self.answer(q,POST+'\n'+CLOSE+'\n'+POST))

    def test_reordered_columns_and_alternate_record_type(self):
        labels = ('תאריך סגירת ההליך','שם ההליך','מועד פרסום ההליך')
        row = ('8.10.2032','הליך 614 תחבורה','5.9.2032')
        self.assertTrue(self.answer('מתי נסגר הליך 614?',labels[0]+' = '+row[0],rows=[row],labels=labels))

    def test_single_digit_component_and_linked_listing(self):
        row = ("מכרז מס' 6/2031 לפיתוח הנמל", *EAST[1:])
        listing = (row[0]+' (https://example.org/archive/17/)', *EAST[1:])
        answer = self.answer('במכרז 6/2031 לנמל, מתי נסגרה ההרשמה?',
                             rows=[row],second=record(listing))
        self.assertEqual(answer[0]['text'],"שם המכרז = מכרז מס' 6/2031 לפיתוח הנמל | "+CLOSE)
        self.assertEqual(answer[0]['reference'],1)

    def test_two_subjects_on_one_page(self):
        self.assertTrue(self.answer(rows=[WEST,EAST],passage=record(EAST)))
        other = HEAD[2]+' = '+WEST[2]
        self.assertFalse(self.answer(extraction=other,rows=[EAST,WEST],passage=record(WEST),title=EAST[0]))
        self.assertFalse(self.answer(extraction=other,rows=[EAST,WEST],passage=record(EAST)+' '+record(WEST)))
        self.assertFalse(self.answer(extraction=other,rows=[EAST,WEST],passage=record((EAST[0],EAST[1],WEST[2]))))

    def test_publication_and_closing_are_distinct(self):
        self.assertFalse(self.answer(extraction=POST))
        self.assertFalse(self.answer('מתי פורסם מכרז 79/2031?'))
        for part in [EAST[2], CLOSE.split(' 15:')[0], 'סיום המכרז = '+EAST[2], POST+' | '+CLOSE]:
            self.assertFalse(self.answer(extraction=part))

    def test_date_qualifiers_and_scope(self):
        for q in ['מתי נסגר מכרז 79/2031 במקור?', 'מה מועד סיום המכרז 79/2031 הנוכחי?',
                  'מתי נסגר מכרז 79/2031 בינואר?', 'מתי נסגר מכרז 79/2031 בשנת 2030?',
                  'מתי נסגר הגשר במכרז 79/2031?', 'מתי נסגר מכרז 79/2031 ומתי נמסר המבנה?',
                  'מתי נסגר מכרז 79/2031 ומי זכה?', 'מתי נסגר מכרז 79/2031 שלב ב׳?']:
            with self.subTest(q=q):
                self.assertFalse(self.answer(q))
        self.assertFalse(self.answer('מתי פורסם הזוכה במכרז 79/2031?', POST))
        self.assertFalse(self.answer('מתי נסגר מכרז 79/2031 לסלילה במערב?'))
        self.assertFalse(self.answer('מתי יצאה ההודעה על הזוכה במכרז 79/2031?', POST))
        self.assertFalse(self.answer('מתי נסגר מכרז לפרויקט 79/2031?'))
        self.assertFalse(self.answer('עד מתי ניתן להגיש ערעור על מכרז 79/2031?'))
        self.assertFalse(self.answer('מתי נסגר מכרז 79/2031 כולל שעה?',CLOSE[:-6],
                                     rows=[(*EAST[:2],EAST[2][:-6])]))

    def test_invalid_and_conflicting_fields(self):
        for invalid in ['31/02/2031 11:00','20/03/2031 25:00','01/03/2031 12:00',EAST[2]+' או '+WEST[2]]:
            self.assertFalse(self.answer(extraction=HEAD[2]+' = '+invalid,rows=[(*EAST[:2],invalid)]))
        for caption in [HEAD[2],'תאריך סגירת המכרז','מועד סיום מקורי']:
            self.assertFalse(self.answer(labels=(*HEAD,caption),rows=[(*EAST,WEST[2])]))
        conflict = (*EAST[:2],WEST[2])
        self.assertFalse(self.answer(rows=[EAST,conflict]))
        self.assertFalse(self.answer(second=record(conflict)))

    def test_model_or_title_alone_cannot_supply_support(self):
        for s in ('missing','incidental','wrong_time_or_scope',None):
            self.assertFalse(self.answer(support=s))
        self.assertFalse(self.answer('מה קרה במכרז 79/2031?'))
        self.assertFalse(self.answer('מתי נסגר תיק 79/2031?',title='תיק 79/2031'))
        self.assertFalse(self.answer('מתי נסגר מכרז 9/2031?'))
        self.assertFalse(self.answer('מתי נסגר מכרז 79/2031 ומכרז 80/2031?'))

    def test_pseudo_rows_and_malformed_boundaries(self):
        self.assertFalse(self.answer(html='<main><p>'+record(EAST)+'</p></main>'))
        self.assertFalse(self.answer(html=table([EAST],HEAD).replace('<td>','<td rowspan="2">',1)))
        self.assertFalse(self.answer(html=table([EAST],HEAD).replace('</td>', '</td><td></td>',1)))
        self.assertFalse(self.answer(html=table([EAST],HEAD).replace('<th>','<td>').replace('</th>','</td>')))
        self.assertFalse(self.answer(unit='text'))

    def test_access_and_citation_binding(self):
        self.assertFalse(self.answer(corrupt=True))
        for status in ['sealed_review','excluded_by_policy']:
            self.assertFalse(self.answer(status=status))
        for link in ['',search_index.original('other'),search_index.original('paper',2),'https://example.org/']:
            self.assertFalse(self.answer(link=link))

    def test_multiple_roles_and_different_people(self):
        line = 'בקשה 917 | מבקש = יעל לב | עורך = ניר בר | בודק = יעל לב'
        for person in ['מבקש = יעל לב','בודק = יעל לב','יעל לב']:
            self.assertFalse(self.answer('מי עורך בקשה 917?',person,passage=line,unit='text'))

    def test_attendance_is_not_a_vote_or_a_supplier_award(self):
        line = 'ישיבה 611 נוכחות רות לוי מלאה. הזמנה 714 נדונה.'
        for q in ['איך הצביעה רות לוי בישיבה 611?', 'מי הספק שנבחר בהזמנה 714?']:
            self.assertFalse(self.answer(q,'רות לוי מלאה',passage=line,unit='text'))

    def test_amounts_cannot_borrow_units_periods_or_basis(self):
        line = 'תיק 483 ברבעון הקודם תוספת 65 אלף שקלים. סך 310.'
        for value in ['65','תוספת 65 אלף שקלים','סך 310']:
            self.assertFalse(self.answer('מה הסכום הכולל בתיק 483 ברבעון הנוכחי?',value,passage=line,unit='text'))

    def test_completion_and_handover_require_actual_evidence(self):
        for question in ['מתי נמסר הפרויקט במכרז 79/2031?', 'מתי הושלמו העבודות במכרז 79/2031?']:
            self.assertFalse(self.answer(question))
        self.assertFalse(self.answer('מתי הובטחה מסירה בפרויקט 638?', 'צפי מסירה בסתיו',
                                     unit='text',passage='פרויקט 638 שלב א צפי מסירה בסתיו'))


if __name__ == '__main__':
    main()
