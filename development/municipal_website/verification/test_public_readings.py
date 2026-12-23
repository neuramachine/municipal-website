"""Offline contracts for public pages, selected screens and calculated answers."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import answer_arithmetic as math
import decision_claims as dc
import gateway
import public_records as records
import public_search
import published_reading as published
import reader_facts
import search_index

DOC = 'doc-'+'1'*20


class Calculations(TestCase):
    def test_summary_caution_cannot_replace_reported_specifics(self):
        q='אילו שינויים נרשמו בחוזה?'
        self.assertTrue(dc.summary_boundary(q,'הוצגו שינויים בהסכם.'))
        self.assertFalse(dc.summary_boundary(q,'הוסכם על ביטול סעיף ושינויים בהסכם.'))
        self.assertFalse(dc.summary_boundary('כמה נציגים הצביעו?', 'דווח על שינויים בהסכם.'))
        self.assertTrue(dc.summary_boundary('מה הבעיה במועד המסירה?', 'הדיון התקיים בגלל מועד המסירה.'))
        self.assertFalse(dc.summary_boundary('מדוע הסכימו למועד?', 'ההצבעה התקיימה עקב מועד המסירה. דווח על איחור.'))
        text='יש שתי חנויות וארבע עמדות מכירה. הוחלט על איחוד ותוספות.'
        self.assertTrue(dc.summary_boundary('האם אושר איחוד החנויות?',text))
        self.assertFalse(dc.summary_boundary('האם אושר איחוד החנויות?',text.replace('איחוד','איחוד החנויות')))

    def test_local_funding_needs_an_explicit_source_and_balanced_split(self):
        q='מה שיעור המימון המקומי בכל תקציב?'
        first=dict(basis='decision',text='01.03.2024 · שיקום הפארק · אושרו 62,000 ₪, כולם במימון משרד החקלאות.')
        text=('04.05.2024 · מרכז לקהילה · המועצה אישרה 100 אלף ש״ח. '
              '30 אלף ש״ח ממשרד החינוך ו־70 אלף מקרן עודפי התקציב הרגיל.')
        def read(line,kind='decision'):
            return [r['formula'] for r in math.budget_comparison(q,[first,dict(basis=kind,text=line)])]
        self.assertEqual(read(text),['62,000 − 62,000 = 0','70,000 ÷ 100,000 × 100 ≈ 70.0%'])
        self.assertFalse(read(text.replace('70','71')))
        self.assertFalse(read(text.replace('עודפי התקציב הרגיל','תרומות חיצונית')))
        self.assertFalse(read(text,'summary'))
        self.assertFalse(read(first['text']))

    def test_amounts_for_distinct_projects_need_a_unique_named_clause(self):
        text='01.03.2024 · תקציבים · לשבילים אושרו 750 אלף ₪, לגינות אושרו 250 אלף ₪.'
        self.assertEqual(math.appropriation('מה אושר לגינות?',text),250000)
        self.assertIsNone(math.appropriation('מה אושר?',text))
        self.assertIsNone(math.appropriation('כמה אושר לשבילים ולגינות?',text))
        self.assertIsNone(math.appropriation('מה אושר לגינות?','200 יחידות'))

    def test_age_series_requires_consistent_periods_town_and_provenance(self):
        q='מה השינוי באוכלוסייה, ילדים ואזרחים ותיקים בין 1.3.25 לבין 1.5.25?'
        early=[dict(source='public',as_of='2025-03-01',text=t) for t in
               ('אוכלוסייה 1,000','ילדים עד גיל 18 (לא כולל) 290','מבוגרים 130')]
        late=[dict(basis='statistic',text=t+' · 01/05/2025') for t in
              ('סה״כ אוכלוסייה · יישוב · 1,010 (100%)','ילדים עד 18 · יישוב · 285 (28.2%)',
               'אזרחים ותיקים · יישוב · 130 (12.9%)')]
        def read(before=early,after=late):
            return [r['formula'] for r in math.observed_comparison(q,after,before)]
        self.assertEqual(read(),['285 − 290 = -5','130 − 130 = 0','1,010 − 1,000 = 10'])
        self.assertFalse(read([dict(s,as_of='2025-07-01') for s in early]))
        self.assertFalse(read([*early[:2],dict(early[-1],source='another')]))
        for a,b in [('2025','2024'),('יישוב','ארצי'),('אזרחים ותיקים','תושבים')]:
            self.assertFalse(read(after=[*late[:2],dict(late[-1],text=late[-1]['text'].replace(a,b))]))

    def test_cross_source_measurements_keep_their_roles(self):
        permit=dict(basis='scan',text='היתר 929 · סה״כ שטח בנייה 140 מ״ר')
        request=dict(basis='decision',text='100 מ״ר שטח עיקרי ועוד 17 מ״ר שטחי שירות')
        q='בכמה שונה ההיתר מסכום השטח העיקרי ושטחי השירות?'
        self.assertEqual([s['formula'] for s in math.permit_areas(q,[request,permit])],
                         ['100 + 17 = 117','140 − 117 = 23'])
        self.assertFalse(math.permit_areas(q,[request,dict(permit,basis='summary')]))
        self.assertFalse(math.permit_areas(q,[request,dict(permit,text=permit['text'].replace('מ״ר','₪'))]))
        q='מה סכום המימון של משרד החינוך יחד?'
        a=dict(basis='decision',text='45 אלף ₪ ממשרד החינוך.')
        b=dict(basis='decision',text='12,000 ש״ח, כולם במימון משרד החינוך.')
        self.assertEqual(math.shared_funding(q,[a,b])[0]['formula'],'12,000 + 45,000 = 57,000')
        self.assertFalse(math.shared_funding(q,[a,dict(b,text=b['text'].replace('החינוך','הפנים'))]))
        self.assertFalse(math.shared_funding(q,[a,dict(b,text=b['text']*2)]))
        self.assertFalse(math.shared_funding(q,[a,a]))

    def test_tender_clocks_use_a_single_key_and_ordered_dates(self):
        q='כמה ימים עברו מהמלצת הוועדה?'
        a=dict(basis='scan',text='מכרז 8/2024 · דיון 28.02.24')
        b=dict(basis='scan',text='מכרז 8/2024 · ראש המועצה קיבל את המלצת הוועדה ב־01/03/24.')
        self.assertTrue(math.tender_periods(q,[b,a])[0]['formula'].endswith(' = 2'))
        for text in ('מכרז 9/2024 · דיון 28.02.24','מכרז 8/2024 · פתיחה 28.02.24',
                     'מכרז 8/2024 · דיון 28.02.25','מכרז 8/2024 · דיון 02.03.24',
                     'מכרז 8/2024 · דיון 31.02.24'):
            self.assertFalse(math.tender_periods(q,[dict(a,text=text),b]))

    def test_summary_comparison_matches_the_right_rooms_and_measure(self):
        q='עלות של שלושה חדרים שווה בשווה בין שני אנשים מול מעונות עם שני חדרים'
        rent=dict(text='דירה · 3 חדרים · מחיר מבוקש 4,200 ₪')
        dorm=dict(basis='summary',text='דירת שני חדרים · 1,200 ₪ לחודש לדייר')
        def read(example=rent,price=dorm):
            return [s['formula'] for s in math.observed_comparison(q,[price],[example])]
        self.assertEqual(read(),['4,200 ÷ 2 = 2,100','2,100 − 1,200 = 900'])
        self.assertFalse(read(dict(text=rent['text'].replace('3 חדרים','2 חדרים'))))
        self.assertFalse(read(price=dict(dorm,text=dorm['text'].replace('שני','שלושה'))))
        self.assertFalse(read(price=dict(dorm,text=dorm['text'].replace('לדייר','לדירה'))))
        a=dict(source='p',text='נקודה · גן · מרחק לתחנה 75 מטר')
        b=dict(source='p',text='נקודה · גן · מרחק לבנק 91 מטר')
        q='מה הפרש המרחקים במטרים?'
        self.assertEqual(math.observed_comparison(q,[],[a,b])[0]['formula'],'91 − 75 = 16')
        self.assertFalse(math.observed_comparison(q,[],[a,dict(b,source='q')]))
        self.assertFalse(math.observed_comparison(q,[],[a,dict(b,text=b['text'].replace('גן','אולם'))]))

    def test_count_only_mentioned_pairs_and_explicit_roll_call(self):
        q='מה היחס בין חדרים לדירות?'
        text='ארבעה חדרים ושתי דירות במגרש 13.'
        self.assertEqual(math.count_ratio(q,text)[0]['formula'],'4 : 2 = 2 : 1')
        self.assertFalse(math.count_ratio(q,text+' קודם היו שלוש דירות.'))
        self.assertFalse(math.count_ratio(q,'שני חדרים ואולם. בבניין אחר יש עשר דירות.'))
        q='כמה נמנעים?'
        a='יושב ראש: דנה נמנעת, דני?'
        b='יושב ראש: דני גם נמנע. כל השאר הצביעו בעד.'
        self.assertEqual(math.oral_abstentions(q,[a,b])[0]['formula'],'2')
        self.assertFalse(math.oral_abstentions(q,[a,a,b]))
        self.assertFalse(math.oral_abstentions(q,[a,b.replace('יושב ראש','חבר')]))
        self.assertFalse(math.oral_abstentions(q,[a,'חבר: אני נמנע.',b]))

    def test_clock_comparison_requires_one_start_per_announcement(self):
        def read(a,b):
            return math.calendar_reading('מה הפער בשעות ובדקות?',
                                         [dict(text=s,basis='image') for s in (a,b)])
        self.assertEqual(read('12:10','בשעה 9:45')[0]['formula'],'12:10 − 09:45 = 2:25')
        self.assertFalse(read('11:00 עד 12:00','12:30'))
        self.assertFalse(read('12:00','25:01'))

    def test_funding_shares_cannot_replace_or_duplicate_the_total(self):
        lines=['פתיחת תב״ר מבנה חינוך ע״ס 60,000 ₪:',
               '1. 25,000 ₪ - מענק',
               '2. 35,000 ₪ - קרן פיתוח הגדלת תב״ר דרך ציבורית ע״ס 8,000 ₪:']
        def check(rows,same=True):
            return math.reading('אם מחברים שני תקציבים?', [dict(basis='pdf',text=t) for t in rows],same_page=same)
        self.assertEqual(check(lines)[0]['formula'],'60,000 + 8,000 = 68,000')
        self.assertFalse(check(lines,False))
        self.assertFalse(check(lines[1:]))
        for change in ('36,000','3. 35,000'):
            self.assertFalse(check(lines[:2]+[lines[2].replace('35,000',change)]))
        self.assertTrue(math.subtotal(dict(operation='sum',values=['35,000','8,000']),
                                      [records.Line(DOC,'pdf',s) for s in lines]))

    def test_hypothetical_charges_keep_units_and_periods_separate(self):
        query='אם כל מיטה מושכרת חודש אחד בתעריף לדייר מה המחיר?'
        rows=[dict(basis='summary',text='חדר משותף · 950 ₪ לחודש לדייר'),
              dict(basis='decision',text='ירד היעד מ־60 ל־45 מיטות')]
        self.assertFalse(math.calculate([dict(operation='sum',values=['950','45'])],
                                        ' '.join(r['text'] for r in rows)))
        self.assertEqual(math.reading(query,rows,same_page=False)[0]['formula'],'45 × 950 = 42,750')
        self.assertFalse(math.capacity_month(query.replace('חודש אחד','שנה'),rows))
        self.assertFalse(math.capacity_month(query,[dict(rows[0],text='חדר · 950 ₪ לחודש'),rows[1]]))

    def test_no_same_year_answer_to_two_year_comparison(self):
        rows=[records.Line(DOC,'sheet',f'עיר · אוכלוסייה · {month} 2021 · {n}')
              for month,n in [('מרץ','150'),('יוני','170')]]
        self.assertTrue(math.column_gap('מה הפער?',rows))
        self.assertFalse(math.column_gap('מה הפער בין מרץ 2020 ליוני 2021?',rows))

    def test_compare_the_named_area_column_only(self):
        rows=[dict(basis='scan',text=f'תא שטח {i} · שטח מזערי {a} מ״ר · כיסוי 45%') for i,a in [(7,900),(8,450)]]
        self.assertTrue(math.page_reading('השטח המזערי כפול?',rows))
        self.assertFalse(math.page_reading('הכיסוי כפול?',rows))
        self.assertFalse(math.page_reading('שטח מזערי כפול?',rows[:1]*2))

    def test_calendar_never_borrows_a_second_notice(self):
        def read(text):
            return math.calendar_reading('כמה תאריכים וכמה מהם בפברואר 2025?',
                                         [dict(basis='image',text=text)])
        poster='פעילות 30.01.25, 04.02.25, 12.02.25, 03.03.25.'
        self.assertEqual([r['formula'] for r in read(poster)],['4','2'])
        self.assertFalse(read(poster.replace('12.02','04.02')))
        self.assertFalse(read(poster.replace('12.02','31.02')))
        self.assertFalse(read(poster.replace(', ',' עד ')))
        dates=[dict(basis='pdf',text='תאריך: 27/02/2024'),dict(basis='pdf',text='ישיבה ביום: 03/03/2024')]
        query='מה ההפרש בימים?'
        self.assertFalse(math.reading(query,dates,same_page=False))
        self.assertTrue(math.reading(query,dates,same_page=True)[0]['formula'].endswith(' = 5'))

    def test_capacity_comparison_needs_currency_and_the_requested_unit(self):
        query='מה התקציב לכל יחידה לפני ואחרי שינוי מספר החדרים?'
        text='היעד ירד מ־80 ל־50 חדרים, והתקציב מ־8 ל־5 מיליון ש״ח.'
        def read(s):
            return math.unit_budgets(query,[dict(text=s)])
        self.assertEqual([r['formula'] for r in read(text)],
                         ['8,000,000 ÷ 80 = 100,000','5,000,000 ÷ 50 = 100,000'])
        for bad in [text.replace('חדרים','חלונות'),text.replace('80','0'),
                    text.replace('ש״ח',''),text.replace('80','100000000')]:
            self.assertFalse(read(bad))
        self.assertFalse(math.unit_budgets('מה אושר?', [dict(text=text)]))

    def test_remaining_requires_a_completed_count_of_the_same_type(self):
        def read(text):
            return math.remaining('כמה משימות נותרו?',[dict(text=text)])
        self.assertEqual(read('הושלמו 5 מתוך 8 משימות')[0]['formula'],'8 − 5 = 3')
        for bad in ['הושלמו 9 מתוך 8 משימות','הושלמו 5 מתוך 8 תחנות','תוכננו 5 מתוך 8 משימות',
                    'הושלמו 5 מתוך 8 משימות, בוצעו 2 מתוך 9 משימות']:
            self.assertFalse(read(bad))

    def test_ballot_arithmetic_uses_explicit_counts_and_complete_columns(self):
        vote='הוצעו 25 דירות במקום 17. ארבעה הצביעו בעד ושניים נגד.'
        q='כמה קולות של תומכים ומתנגדים יחד ומה היחס?'
        self.assertEqual([x['formula'] for x in math.vote_reading(q,vote)],['4 + 2 = 6','4 : 2'])
        self.assertFalse(math.vote_reading(q,vote.split('.')[0]))
        self.assertFalse(math.vote_reading(q,vote+' בעד: 7. נגד: 2.'))
        self.assertFalse(math.vote_reading('כמה דירות נבנו?',vote))
        table='מ 1 2 3 4 · שמות · הצבעה בעד נמנע בעד לא השתתפה בהצבעה'
        q='כמה הצביעו בעד וכמה לא השתתפו?'
        self.assertEqual([x['formula'] for x in math.vote_reading(q,table)],['2','1'])
        self.assertFalse(math.vote_reading(q,table.replace(' 2 ', ' 3 ')))
        self.assertFalse(math.vote_reading(q,table.replace('נמנע','ספק')))

    def test_area_and_two_approved_budgets(self):
        def read(measurement):
            return math.page_reading('מה סכום השטח?', [dict(basis='pdf',text=measurement)])
        self.assertEqual(read('שטח 123.4 מ"ר + שירות 12.6 מ"ר')[0]['formula'],'123.4 + 12.6 = 136')
        self.assertFalse(read('שטח 123.4 מ"ר + שירות 12.6 מטרים'))
        self.assertFalse(read('שטח 123.4 מ"ר במקום 12.6 מ"ר'))
        rows=[dict(basis='decision',text='המליאה אישרה 60 אלף ₪. מתוכם 10 אלף ₪ מתרומות.'),
              dict(basis='pdf',text='המועצה מאשרת 15,000 ש"ח.')]
        query='מה ההפרש בין התקציבים?'
        self.assertEqual(math.page_reading(query,rows)[0]['formula'],'60,000 − 15,000 = 45,000')
        rows[0]['text']='אושרו 50 אלף ₪ ועוד 10 אלף ₪.'
        self.assertFalse(math.page_reading(query,rows))

    def test_column_comparisons_respect_dimension_and_period(self):
        def read(a,b,kind='statistic',q='מה ההפרש?'):
            return math.column_gap(q,[records.Line(DOC,kind,x) for x in (a,b)])
        a='שירות · עיר · 16 (8%) · 2025'
        b='שירות · ארצי · 140 (7%) · 2025'
        self.assertEqual(read(a,b)[0]['values'],['16','140'])
        self.assertEqual(read(a,b,q='מה הפער בנקודות אחוז?')[0]['values'],['8','7'])
        self.assertFalse(read(a,b.replace('2025','2023')))
        self.assertFalse(read(a,b.replace('שירות','רישום')))
        self.assertTrue(read('שכר · א · 60 שעות','שכר · ב · 90 שעות','sheet'))
        self.assertFalse(read('שכר · א · 60 שעות','שכר · ב · 90 ימים','sheet'))
        self.assertTrue(read('א · 140 ₪ לחודש','ב · 400 ₪ לחודש','summary'))
        self.assertFalse(read('א · 140 ₪ לשבוע','ב · 400 ₪ לחודש','summary'))

    def test_complete_category_set_reconciles_to_one_total(self):
        def row(label,n,rate):
            return records.Line(DOC,'statistic',f'{label} · עיר · {n} ({rate}%) · 2024')
        a,b,c,d=row('סך',100,100),row('א',20,20),row('ב',30,30),row('ג',50,50)
        def read(missing):
            return math.complete_column('דרג את שלוש הקבוצות בעיר','עיר',[a,b,c,missing],[a,b,c])
        self.assertEqual(read(d),[b,c,d])
        self.assertEqual(read(row('ג',49,49)),[a,b,c])

    def test_time_columns_keep_their_order_and_unit(self):
        query='מה הפער במסירות בכל תקופה?'
        left='נרשמו שלוש מסירות בין 08:00 ל־09:00 וארבע מסירות בין 10:00 ל־11:00.'
        right='באותן שעות 12 ו־16 מסירות.'
        self.assertEqual(math.interval_gaps(query,[left,right]),[
            dict(operation='gap',formula='16 − 4 = 12',unit='מסירות · 10:00–11:00'),
            dict(operation='gap',formula='12 − 3 = 9',unit='מסירות · 08:00–09:00')])
        for bad in [right.replace('באותן','ביתר'),right.replace('מסירות','דירות'),
                    right.replace('12','10, 12'),right+' עוד 5.']:
            self.assertFalse(math.interval_gaps(query,[left,bad]))
        self.assertFalse(math.interval_gaps(query,[left.replace('10:00','08:10'),right]))
        self.assertFalse(math.interval_gaps(query,[left.replace('שלוש','כמה'),right]))

    def test_elapsed_hours_respect_the_cutoff(self):
        lines=['דיווח שהתקבל עד 16:00 יטופל בתוך שלוש שעות.']
        self.assertEqual(math.interval_end('מסרתי ב־13:40. עד מתי?',lines)[0]['formula'],
                         '13:40 + 3:00 = 16:40')
        self.assertFalse(math.interval_end('מסרתי ב־17:20',lines))
        self.assertFalse(math.interval_end('בין 11:00 ל־14:15',lines))
        self.assertFalse(math.interval_end('מסרתי ב־14:15',lines*2))
        self.assertFalse(math.interval_end('מסרתי ב־22:00',[lines[0].replace('16','23')]))
        self.assertFalse(math.interval_end('מסרתי ב־14:15',['מ־16:00 ידווחו בתוך שלוש שעות.']))

    def test_totals_require_a_quantity_per_group(self):
        query='כמה כיתות יש בכל הגנים יחד?'
        group='תוכננו שלושה גנים, בכל אחד ארבע כיתות.'
        self.assertEqual(math.repeated_count(query,[group]),[
            dict(operation='product',formula='3 × 4 = 12',unit='כיתות')])
        self.assertFalse(math.repeated_count(query,[group.replace('בכל אחד','ובהם')]))
        self.assertFalse(math.repeated_count(query,[group,group.replace('ארבע','חמש')]))
        self.assertFalse(math.repeated_count('כמה כיתות יהיו בגן אחד?', [group]))
        self.assertFalse(math.repeated_count(query,[group.replace('כיתות','קבוצות')]))

    def test_annual_split_requires_a_single_frame_and_equal_allocation(self):
        query='מה הסכום לכל שנה בחלוקה שווה?'
        lines=['10.4 מיליון ₪ לתקופה 2024–2025.', 'ההקצאה מתחלקת שווה בין השנים.']
        self.assertEqual(math.equal_years(query,lines),[
            dict(operation='annual_split',formula='10.4 ÷ 2 = 5.2',unit='מיליון ₪ לשנה')])
        self.assertFalse(math.equal_years('מה סכום ההקצאה?',lines))
        self.assertFalse(math.equal_years(query,lines[:1]))
        self.assertFalse(math.equal_years(query,[lines[0],'החלוקה אינה שווה בין השנים.']))
        self.assertFalse(math.equal_years(query,[lines[0].replace('2025','2022'),lines[1]]))
        self.assertFalse(math.equal_years(query,[lines[0]+' יתרה 1 מיליון ₪.',lines[1]]))

    def test_named_area_components_and_bases(self):
        lines=['במגרש נוספו 12 אלף מ״ר למסחר מעל 102,000 מ״ר.',
               'למגורים נוספו 2,460 מ״ר מעל 73,000.']
        query='מה הסכום למסחר ולמגורים יחד?'
        op=dict(operation='sum',values=['12','2,460'])
        self.assertEqual(math.additional_areas(query,lines,op)[0]['formula'],'12,000 + 2,460 = 14,460')
        self.assertFalse(math.additional_areas('מסחר לבד',lines,op))
        self.assertFalse(math.additional_areas(query,lines,dict(op,values=['12','20'])))
        self.assertFalse(math.additional_areas(query,[line.replace('מעל','עד') for line in lines],op))

    def test_dated_comparisons_keep_quantities_separate(self):
        lines=['בשנת 2021 פעלו 12 כיתות ב־800 מ״ר.', 'בשנת 2024 פעלו 15 כיתות בכ־1,200 מ״ר.']
        query='מה הפער בכיתות ובשטח בין 2021 ובין 2024?'
        op=dict(operation='gap',values=['12','15'])
        self.assertEqual([(r['formula'],r['unit'])for r in math.area_comparison(query,lines,op)],
                         [('15 − 12 = 3','כיתות'),('1,200 − 800 ≈ 400','מ״ר')])
        self.assertFalse(math.area_comparison(query,lines+[lines[1]],op))
        self.assertFalse(math.area_comparison(query.replace('2024','2023'),lines,op))
        self.assertFalse(math.area_comparison(query,[lines[0],lines[1].replace('כיתות','חדרים')],op))

    def test_checked_card_rates_and_totals(self):
        rate='מחיר בסיס לשעה אחת 42 ש״ח ללא מס.'
        self.assertEqual(math.hourly_amount('מחיר עבור 3 שעות?', [rate])[0]['formula'],
                         '3 × 42 = 126')
        self.assertEqual(math.hourly_amount('כמה עולות שעתיים?', [rate])[0]['formula'],'2 × 42 = 84')
        self.assertFalse(math.hourly_amount('ביקור של 2 שעות או 4 שעות?', [rate]))
        self.assertFalse(math.hourly_amount('דמי רישום?', [rate]))
        self.assertFalse(math.hourly_amount('כמה עולות שעתיים?', [rate,rate.replace('42','84')]))
        self.assertFalse(math.hourly_amount('כמה עולות שעתיים?', ['מנוי חודשי 80 ש״ח.']))
        prices=['ביטוח 75 ש״ח לחודש ותוספת של 40 ש״ח לחודש.',
                'שירות אחר עולה 65 ש״ח בחודש.', 'יחד 180 ש״ח לחודש.']
        self.assertTrue(math.price_components(prices,['40','75']))
        self.assertFalse(math.price_components(prices,['40','180']))
        self.assertFalse(math.price_components(prices[:-1],['40','75']))

    def test_card_change_and_unit_scope(self):
        line='בתקציב נכתב 14 אלף ש״ח לעומת 9 אלף בשנה הקודמת.'
        self.assertEqual(math.contrasted_amounts(line),['14','9'])
        self.assertFalse(math.contrasted_amounts(line.replace('9 אלף','9 מיליון')))
        self.assertEqual(math.scale('מ־2.7 ל־3.4 מיליון ש״ח',['2.7','3.4']),'מיליון')
        self.assertIsNone(math.scale('מ־2.7 אלף ל־3.4 מיליון ש״ח',['2.7','3.4']))
        self.assertIsNone(math.scale('מ־2.7 ל־3.4 מיליון ש״ח, ומס 2.7%',['2.7','3.4']))
        line='30 כיתות בשני מבנים במתחם 42, במקום 21.'
        self.assertTrue(math.count_replaced('כמה כיתות נוספו?',line,['30','21']))
        self.assertFalse(math.count_replaced('כמה כיתות נוספו?',line,['42','21']))
        self.assertFalse(math.count_replaced('כמה מבנים נוספו?',line,['30','21']))
        limit='13.2.2024 · הוצג שלב של 125 מקומות לינה ואפשרות להגיע ל־230.'
        self.assertTrue(math.count_replaced('מה הפער במקומות?',limit,['125','230']))
        self.assertFalse(math.count_replaced('מה הפער במקומות?',limit.replace('230.','230 מיטות.'),['125','230']))

    def test_bridge_must_reconcile_exactly_in_same_paragraph(self):
        lines=[dict(name='part:3',text='היתרה היא 2.025 מיליון ש״ח.'),
               dict(name='part:3',text='בתחילה 1.9 מיליון, נכנסו 250 אלף ויצאו 125 אלף ש״ח.')]
        operands=['1.9','250','125']
        self.assertEqual(math.balance_check(lines,operands)[0]['formula'],'1,900 + 250 − 125 = 2,025')
        self.assertFalse(math.balance_check(lines,['1.9','262']))
        self.assertFalse(math.balance_check([lines[0],dict(lines[1],name='part:8')],operands))
        self.assertFalse(math.balance_check([dict(lines[0],text='2.02 מיליון ש״ח.'),lines[1]],operands))
        q='מה החישוב של היתרה באלפי ש״ח?'
        self.assertEqual(published.card_math([],lines,q),math.balance_check(lines,operands))
        self.assertFalse(published.card_math([],lines+lines,q))
        self.assertFalse(published.card_math([],lines,'איזו ריבית נרשמה?'))

    def test_subtraction_requires_one_named_exclusion_and_a_supported_total(self):
        lines=['מחירים. 340 ש״ח לחוגים, 120 להסעות ו־50 לציוד.',
               '340 ש״ח לחודש לחוגים ועוד 120 ש״ח בחודש להסעות.',
               'תוספת 50 ש״ח בחודש לציוד. יחד 510 ש״ח לחודש.']
        q='כמה יעלה הכל בלי ההסעות?'
        self.assertEqual(math.price_without(q,lines)[0]['formula'],'510 − 120 = 390')
        self.assertFalse(math.price_without(q,lines[1:]))
        self.assertFalse(math.price_without(q,lines+['סעיף נוסף 150 ש״ח לחודש.']))
        self.assertFalse(math.price_without(q.replace('הסעות','שיעורים'),lines))
        self.assertFalse(math.price_without('כמה בלי הסעות או ציוד?',lines))
        self.assertFalse(math.price_without(q,[lines[0].replace('לציוד','להסעות'),*lines[1:]]))

    def test_same_dimension_even_with_a_typo_or_a_vote_question(self):
        line='בוועדה אושרו פה אחד 46 כיתות במקום 34 במגרש 777.'
        q='כמה כיתות נוספו והאם היו קולות נגד?'
        self.assertEqual(math.reading(q,[dict(text=line)],same_page=True)[0]['formula'],'46 − 34 = 12')
        self.assertFalse(math.quantity_change(q.replace('כיתות','דירות'),[dict(text=line)]))
        line='46 כיתות במגרש 777, במקום 34.'
        self.assertTrue(math.count_replaced('כמה כיתוות?',line,['34','46']))
        self.assertFalse(math.count_replaced('כמה כיתוות?',line,['34','777']))
        fields=[dict(name='answer',text=t) for t in ('בדרום אושרו 35 אלף ש״ח.', 'בצפון אושרו 25 אלף ש״ח.')]
        self.assertEqual(published.card_math([],fields,'איפה אושר יותר?')[0]['formula'],'35 − 25 = 10')
        self.assertFalse(published.card_math([],fields,'מה אישרו?'))
        self.assertFalse(published.card_math([],fields+[dict(text='5 משתתפים')],'איפה אושר יותר?'))

    def test_screen_arithmetic_needs_comparable_evidence(self):
        def gap(*lines):
            items=[dict(operation='gap',values=['20','10'])]
            return published.card_math(items,[dict(text=s) for s in lines])
        self.assertFalse(gap('החל מגיל 20.', 'בבוקר היו 10 נסיעות.'))
        self.assertFalse(gap('נסקרו 10 אזורים.', 'באותו יום נספרו 20 נסיעות.'))
        self.assertFalse(gap('התקציב ירד מ־20 מיליון ש״ח ל־15 מיליון ש״ח.',
                             'ההוצאה בפועל הייתה 10 מיליון ש״ח.'))
        self.assertTrue(gap('המחיר בחנות 10 ש״ח ובמשלוח 20 ש״ח.'))
        self.assertTrue(gap('לבית הספר הראשון 20 אלף ש״ח.', 'לשני 10 אלף ש״ח.'))
        self.assertTrue(gap('המספר עלה מ־10 ל־20.'))
        self.assertEqual(gap('המרחק לשער 10 מטר ולבית 20 מטר.')[0]['unit'],'מטר')
        self.assertEqual(gap('10% מקבוצה א ו־20% מקבוצה ב.')[0]['unit'],'נקודות אחוז')
        self.assertFalse(gap('10 מטר לשער ו־20 ק״מ לעיר.'))
        self.assertFalse(gap('10 מ״ר ו־20 מטר.'))
        self.assertFalse(gap('10 מטר לשער.', '20 מטר מאתר אחר.'))

    def test_one_decision_needs_a_printed_relation(self):
        def selected(text, a, b, op='gap'):
            return math.decision_operations([dict(operation=op,values=[a,b])],text)
        for text,op in [
                ('תוספת של 4 מיליון ש״ח אחרי אישור קודם של 12 מיליון.', 'gap'),
                ('4 ש״ח לכל משתתף, 12 ש״ח בסך הכול.', 'sum'),
                ('12 יחידות במגרש 4.', 'gap'),
                ('גוש 12, חלקה 4.', 'gap'),
                ('סעיף 4 אושר ברוב של 12 קולות.', 'change_percent')]:
            self.assertFalse(selected(text,'4','12',op))
        self.assertTrue(selected('התקציב עלה מ־4 מיליון ש״ח ל־12 מיליון ש״ח.','4','12'))
        self.assertTrue(selected('התקציב עלה מ־4 מיליון ש״ח ל־12 מיליון ש״ח.','12','4'))
        self.assertFalse(selected('התקציב עלה מ־4 אלף ל־12 מיליון.','4','12'))
        self.assertTrue(selected('הוצעו 12 דירות במקום 4.','4','12','change_percent'))
        self.assertFalse(selected('הוצעו 12 דירות במקום 4.','12','4','change_percent'))
        self.assertTrue(selected('הצבעה ב־5 במרץ וחתימה ב־8 במרץ','8','5'))
        self.assertFalse(selected('הצבעה ב־5 במרץ וחתימה ב־8 במאי','8','5'))
        self.assertFalse(math.decision_operations([{'values':[1,2]}],'1 2'))

    def test_measured_areas_are_not_document_identifiers(self):
        question='בשנת 2025 לאזור ג סיווג 655 על 72 מ"ר'
        self.assertEqual(public_search.identities(question),{'655'})
        rate='2025 אזור ג סיווג 655 תעריף 12.50 ₪ לשנה למ״ר'
        later=rate.replace('2025','2026').replace('12.50','13.75')
        self.assertIn('900.00',math.annual_amounts(question,[rate])[0]['formula'])
        self.assertIn('90.00',math.annual_amounts(question+' ובשנת 2026',[rate,later])[-1]['formula'])
        for other in [later.replace('655','620'),later.replace('אזור ג','אזור ד')]:
            self.assertFalse(math.annual_amounts(question,[rate,other]))
        for text in ['72','72 מ"ר או 64 מ"ר','-75 מ"ר','סיווג 655','0 מ"ר']:
            self.assertFalse(math.annual_amounts(text,[rate]))
        self.assertFalse(math.annual_amounts(question,[rate.replace('לשנה','לחודש')]))

    def test_change_never_pairs_a_subgroup_with_an_unrelated_count(self):
        line = 'הוצעו 20 כיתות במקום 16.'
        self.assertEqual(math.calculate(math.printed_change(line),line)[0]['unit'],'כיתות')
        self.assertEqual(math.printed_change('קבעו 34 מקומות במקום 30.')[0]['values'],['30','34'])
        self.assertFalse(math.printed_change('40 מקומות ב־5 מבנים במקום 30 מקומות.'))
        self.assertFalse(math.printed_change('40 מקומות במקום 30. 11 מבנים במקום 10.'))
        rows=[records.Line(DOC,'decision','100 אלף, 35 אלף מענק ועוד 65 אלף.'),
              records.Line('other','decision','84 אלף')]
        self.assertTrue(math.subtotal({'values':['65','84']},rows))
        self.assertFalse(math.subtotal({'values':['100','84']},rows))

    def test_sort_homogeneous_dated_column_only(self):
        r=lambda s:records.Line(DOC,'statistic',s)
        a,b=r('א · עיר · 5 (1%) · 2024'),r('ב · עיר · 103 (8%) · 2024')
        self.assertEqual(math.ordered_statistics([a,b],'descending'),[b,a])
        c=r(b.text.replace('עיר','ארצי'))
        self.assertEqual(math.ordered_statistics([a,c],'descending'),[a,c])

    def test_table_comparisons_do_not_mix_columns(self):
        table=dict(columns=['עיר','מבקרים בבוקר','מבקרים בערב','מוסדות'],
                   rows=[['עיר אחת',18,16,4],['שנייה',28,21,9],['שלישית',4,2,3]])
        names,ops=published.compared_rows('הפרש מבקרים בעיר אחת ובשנייה',table)
        self.assertEqual(names,{'row:0','row:1'})
        self.assertEqual([op['values']for op in ops],[['18','28'],['16','21']])
        self.assertFalse(published.compared_rows('מספר המבקרים בעיר אחת',table)[1])

    def test_check_each_operand_and_the_operation(self):
        body='18 יחידות לעומת 15, מספר תיק 80-1/2025, ביום 23.07.2025'
        calc=lambda op,*n:math.calculate([dict(operation=op,values=list(n),result='BAD')],body)
        self.assertEqual(calc('gap','15','18'),[dict(operation='gap',formula='18 − 15 = 3')])
        self.assertEqual(calc('change_percent','15','18')[0]['formula'],'(18 − 15) ÷ 15 × 100 = 20%')
        for args in [('gap','15','80'),('sum','15','23'),('gap','15','100'),('sum','15','15'),
                     ('gap','15','2025'),('other','15','18'),('share_percent','18','15')]:
            self.assertEqual(calc(*args),[],args)

    def test_incompatible_scales_and_percentage_points(self):
        calc=lambda text:math.calculate([dict(operation='gap',values=['17','12'])],text)
        self.assertFalse(calc('17 מיליון לעומת 12 אלף'))
        self.assertFalse(calc('17 לעומת 12%'))
        self.assertEqual(calc('17% לעומת 12%')[0]['unit'],'נקודות אחוז')
        self.assertEqual(calc('17 אלף לעומת 12 אלף')[0]['unit'],'אלף')

    def test_explicit_currency_with_different_scales(self):
        gap=[dict(operation='gap',values=['1,250,000','700'])]
        txt='אושרו 1,250,000 ש״ח לעומת 700 אלף ₪'
        self.assertEqual(math.calculate(gap,txt),[
            dict(operation='gap',formula='1,250,000 − 700,000 = 550,000',unit='₪')])
        for raw in (txt.replace('₪',''),txt.replace('ש״ח','יחידות'),txt+' למגרש 700',
                    txt+' ו־700 מיליון ש"ח'):
            self.assertFalse(math.calculate(gap,raw))

    def test_ignore_malformed_requests(self):
        for bad in [False,{},None,[True],[{'operation':'sum','values':[2,3]}],
                    [{'operation':'sum','values':['2','3']}]*3]:
            self.assertEqual(math.calculate(bad,'2 and 3'),[])

    def test_calendar_difference_stays_in_one_month(self):
        gap=[dict(operation='gap',values=['7','10'])]
        self.assertEqual(math.calculate(gap,'ב־7 ביוני וב־10 ביוני')[0]['unit'],'ימים')
        self.assertFalse(math.calculate(gap,'ב־7 ביוני וב־10 ביולי'))
        self.assertFalse(math.calculate(gap,'ב־7 ביוני 2023 וב־10 ביוני 2024'))


class JoinedEvidence(TestCase):
    def index(self,*rows):
        u=public_search.PublicSearch.__new__(public_search.PublicSearch)
        u.scope=set()
        u.city='יישוב'
        u.rows=list(rows)
        u.sources={}
        u.title=lambda r:r.heading
        for i,r in enumerate(rows):
            u.sources.setdefault((r.doc,r.page),[]).append(i)
        return u

    def test_public_aggregates_cannot_disclose_personal_or_out_of_town_data(self):
        row=records.Line(DOC,'statistic','סיעוד · יישוב · 24 (2%) · 01/03/2025','מקבלי גמלאות')
        q='האם לפי הטבלה אפשר לדעת מי קיבל גמלת סיעוד?'
        self.assertEqual(self.index(row).public_scope(q,None),('aggregate',[row]))
        self.assertFalse(self.index(row).public_scope(q+' 1234567',None))
        self.assertFalse(self.index(row).public_scope(q,dict(doc=DOC,page=1,records=[])))
        self.assertFalse(self.index(row,row).public_scope(q,None))
        other=records.Line(DOC,'statistic',row.text.replace('יישוב','ארצי'),row.heading)
        self.assertFalse(self.index(other).public_scope(q,None))

    def test_partial_period_keeps_the_visible_application_and_header(self):
        header=records.Line(DOC,'pdf','מספר בקשה: 13-7/2024 בתאריך: 27/06/2024')
        detail=records.Line(DOC,'pdf','תיאור הבקשה: תוספת חדר למגורים עם מרפסת.')
        other=records.Line(DOC,'pdf','דיון קודם בתאריך 02/04/2024')
        q='מה השתנה בין אפריל ליוני בתוספת חדר עם מרפסת?'
        self.assertEqual(public_search.single_period(q,[detail,header]),[header,detail])
        self.assertFalse(public_search.single_period(q,[header,detail,other]))
        self.assertFalse(public_search.single_period(q,[header,header,detail]))
        self.assertFalse(public_search.single_period(q.replace('יוני','מרץ'),[header,detail]))
        self.assertFalse(public_search.single_period(q+' בשנת 2023',[header,detail]))

    def test_missing_letter_can_only_suggest_one_public_role_with_a_warning(self):
        def desk(name,job,number):
            return dict(doc=DOC,department='תכנון',restricted=[],
                        fields=dict(job=job,name=name,phone=number))
        first=desk('אור','אדריכל העיר','123')
        other=desk('אייל','סוקר העיר','345')
        line=records.Line(DOC,'office','אור · אדריכל העיר · טלפון 123',fields=first)
        q='תן לי את טלפון האדריכל וגם טלפון הסקר וציין את שני השמות'
        u=self.index(line)
        u.index=SimpleNamespace(directory=SimpleNamespace(entries=[(first,[],True),(other,[],True)]))
        feedback={}
        found=u.linked_services(q,[line],feedback)
        self.assertEqual(feedback.get('reason'),'role_spelling')
        self.assertIn('סוקר העיר',found[1].text)
        other['restricted']=['phone']
        self.assertFalse(u.linked_services(q,[line],{}))
        other['restricted']=[]
        u.index.directory.entries.append((desk('רמי','סוקר העיר','456'),[],True))
        self.assertFalse(u.linked_services(q,[line],{}))
        self.assertFalse(u.linked_services(q.replace('האדריכל','המנהל'),[line],{}))

    def test_registration_is_only_a_link_on_the_selected_page(self):
        row=records.Line(DOC,'service','רישום לגן הילדים https://example.org','רישום',page=3)
        sel=dict(doc=DOC,page=3,records=[])
        q='האם בעמוד הזה יש רישום לגן הילדים?'
        u=self.index(row)
        self.assertEqual(u.public_scope(q,sel),('registration',[row]))
        self.assertFalse(u.public_scope(q,dict(sel,page=1)))
        self.assertFalse(u.public_scope(q,dict(sel,records=['record-a'])))
        self.assertFalse(u.public_scope(q+' 123456',sel))
        self.assertFalse(u.public_scope('האם בעמוד הזה יש רשימת קייטנות?',sel))

    def test_map_cell_comparison_requires_the_same_linked_table(self):
        a,b=[records.Line(DOC,'scan',f'תוכנית 123 · מצב מוצע · תא שטח {k} · 2 קומות מעל הכניסה ו־1 מתחתיה.')
             for k in (801,802)]
        sel=dict(card='map-question:park',links=[[DOC,1]])
        q='מה מספר הקומות מתחת לקרקע בתאים 801 ו־802?'
        u=self.index(a,b)
        self.assertEqual(u.table_cells(q,sel),[a,b])
        self.assertFalse(u.table_cells(q,dict(sel,references=True)))
        self.assertFalse(u.table_cells(q,dict(sel,links=[[DOC,2]])))
        self.assertFalse(u.table_cells(q.replace('802','803'),sel))
        self.assertFalse(u.table_cells(q+' ומה במצב המופקד?',sel))
        self.assertFalse(u.table_cells('מה המחיר בתאים 801 ו־802?',sel))
        self.assertFalse(self.index(a,b,b).table_cells(q,sel))

    def test_provider_name_alone_cannot_supply_a_clinic_address(self):
        item=records.Line(DOC,'decision','04.05.2025 · שימוש במרפאה במרכז העיר · הסכם עם קופה','הסכם')
        u=self.index(item)
        self.assertFalse(u.service_addresses('מה כתובת בית מרקחת של קופה?',u.rows,{}))
        self.assertFalse(u.service_addresses('יש הסכם למרפאה במרכז העיר בשנת 2016?',u.rows,{}))

    def test_named_independent_pharmacy_retained_with_the_provider_branch(self):
        plan=records.Line(DOC,'statistic','אביב · יישוב · 125 (30%) · 01/04/2025','מבוטחים לפי קופות')
        branch=records.Line('a','record','שלג 2, יישוב','pharmacy אביב')
        other=records.Line('b','summary','שם גן הדס יישוב · כתובת גפן 7, יישוב','pharmacy')
        u=self.index(plan,branch,other)
        query='מה הכתובות של בתי מרקחת אביב וגן הדס?'
        lookup=lambda text,rows:u.service_addresses(text,rows,{}) or []
        self.assertEqual([r.doc for r in lookup(query,u.rows)],['a','b'])
        self.assertFalse(lookup(query.replace('הדס','תמר'),u.rows))
        self.assertFalse(lookup(query,[branch]))
        self.assertFalse(lookup(query,[other]))
        u.rows.append(records.Line('c','summary','שם גן הדס יישוב · כתובת אורן 9, יישוב','pharmacy'))
        self.assertFalse(lookup(query,u.rows))

    def test_one_directory_publisher_is_not_a_second_address_request(self):
        plan=records.Line(DOC,'statistic','אביב · יישוב · 125 (30%) · 01/04/2025','מבוטחים לפי קופות')
        branch=records.Line('a','record','שלג 2, יישוב','pharmacy אביב')
        other=records.Line('b','summary','שם גן הדס יישוב · כתובת גפן 7, יישוב','pharmacy מאגר אביב')
        u=self.index(plan,branch,other)
        query='במאגר בתי מרקחת של אביב מה הכתובת של גן הדס?'
        self.assertFalse(u.service_addresses(query,u.rows,{}))

    def test_a_residence_tariff_must_not_be_combined_with_another_building(self):
        rate=records.Line(DOC,'summary','דירת שני חדרים משותפת · 950 ₪ לחודש לדייר')
        extra=records.Line(DOC,'summary','בתשלום נפרד · חשמל')
        included=records.Line(DOC,'summary','כלול במחיר · אינטרנט')
        other=records.Line('other','summary',included.text)
        ad=records.Line('ad','extract','לוח · דירה, עוגן, יישוב · 2 חדרים · מחיר מבוקש 2,100 ₪')
        q='מה כלול לדייר בדירת שני חדרים במעונות לעומת דירת שני חדרים בעוגן?'
        u=self.index(ad,rate,extra,included)
        self.assertEqual(u.observed_lines(q,u.rows,[ad]),[rate,extra,included,ad])
        v=self.index(ad,rate,extra,other)
        self.assertEqual(v.observed_lines(q,v.rows,[ad]),[ad])
        self.assertEqual(u.observed_lines(q.replace('בעוגן','בצפון'),u.rows,[ad]),[ad])

    def test_amendment_must_name_the_same_law(self):
        first=records.Line(DOC,'web','בתאריך 23.6.24 הצביעו על תיקון 17 לחוק החינוך.','רפורמת החינוך')
        second=records.Line('other','web','הסבר חדש לתיקון 17 לחוק החינוך, לכלל הציבור.','חוק החינוך')
        q='מה מספר התיקון לחוק החינוך בשני פרסומי החינוך ומתי הצביעו עליו במליאה?'
        u=self.index(first,second)
        self.assertEqual(u.publications(q,u.rows,{}),[first,second])
        for a,b in (('17','15'),('החינוך','התרבות')):
            v=self.index(first,records.Line('other','web',second.text.replace(a,b),second.heading))
            self.assertFalse(v.publications(q,v.rows,{}))

    def test_labelled_publication_dates_are_chronological_and_unambiguous(self):
        a,b='חוגי משחק','תחרויות ריצה'
        first=records.Line('a','web','פורסם בתאריך: 13/01/2024',a)
        cap=records.Line('a','web','בכל קבוצה בחוגי משחק יתקבלו עד שלושה תלמידים.',a)
        second=records.Line('b','web','פורסם בתאריך: 02/12/2023',b)
        count=records.Line('b','web','בתחרויות ריצה ישתתפו 2,000 תלמידים.',b)
        q='מה פורסם קודם על חוגי משחק או תחרויות ריצה? תן תאריך ומספר מכל הודעה.'
        u=self.index(first,cap,second,count)
        self.assertEqual(u.publications(q,u.rows,{}),[second,count,first,cap])
        self.assertFalse(u.publications(q,[first,cap],{}))
        self.assertFalse(self.index(first,cap,cap,second,count).publications(q,u.rows,{}))
        self.assertFalse(self.index(cap,second,count).publications(q,u.rows,{}))

    def test_numbered_roll_calls_stop_at_a_new_motion(self):
        r=lambda text:records.Line(DOC,'pdf',text)
        head=r('1 · אבי ישראלי · חבר · בעד')
        rest=r('2 · מיה פלד · חברה · נמנעת')
        item=records.Line(DOC,'decision','לדיון')
        u=self.index(item)
        u.index=Mock()
        u.index.context.claims.bind.return_value=dict(ident=DOC,page=1,pages=[1,2])
        with patch.object(public_search.paper,'native') as read:
            read.side_effect=lambda c,d,p,roll=False:([head] if p==1 else [rest,head]) if roll else []
            self.assertEqual(u.vote_detail(item).text,rest.text)
            read.side_effect=lambda c,d,p,roll=False:[rest] if roll else []
            self.assertIsNone(u.vote_detail(item))
            read.side_effect=lambda c,d,p,roll=False:[head,rest,head] if roll else []
            self.assertIsNone(u.vote_detail(item))


class Sources(TestCase):
    def test_application_sheet_requires_matching_header_and_one_date(self):
        sheet=public_search.paper.application_fields
        title='מספר בקשה: 70-5/2022 תיק בניין: 8/70 בתאריך: 18/04/2023'
        land='גוש: 71 · חלקה: 6 · מגרש: 5'
        def read(header,code='70-5/2022'):
            return sheet([*header,land],'2023-04-18',code)
        self.assertIn(land,read([title]))
        self.assertFalse(read([title],'70-6/2022'))
        self.assertFalse(read([title],None))
        self.assertFalse(read([title,title]))
        self.assertFalse(read([title+' בתאריך: 10/04/2023']))
        self.assertFalse(read([title.replace('18/','19/')]))
        self.assertFalse(read([title,land.replace('71','72')]))

    def test_register_cannot_join_the_neighboring_case_or_a_title_only(self):
        key='827-4/2022'
        q='מה הסטטוס במרשם של בקשה '+key+'?'
        r=records.Line(DOC,'excerpt',f'פרטי בקשה {key} בקשה להיתר {key} מצב הבקשה: פתוח. הסטטוס הרשמי: בדיקה.')
        stage=records.Line(DOC,'excerpt','אישור ועדה 10/05/2022 – השלב הנוכחי.')
        u=public_search.PublicSearch.__new__(public_search.PublicSearch)
        u.rows=[r,stage]
        u.sources={(DOC,1):[0,1]}
        u.title=lambda _: 'בקשה '+key
        self.assertEqual(u.registrations(q,[r]),[r,stage])
        self.assertFalse(u.registrations(q.replace('827-4','827-5'),[r]))
        u.title=lambda _:'בקשה 827-5/2022'
        self.assertFalse(u.registrations(q,[r]))
        u.title=lambda _:'בקשה '+key
        u.rows.append(stage)
        u.sources[DOC,1].append(2)
        self.assertFalse(u.registrations(q,[r]))

    def test_application_history_pairs_meetings_by_header_not_file_number(self):
        key='827-4/2022'
        q='מה השתנה בבקשה '+key+' בין מאי ליולי 2023?'
        a=records.Line(DOC,'decision','10.05.2023 · בקשה',key,fields=3)
        b=records.Line(DOC,'decision','09.07.2023 · אישור',key,fields=4)
        u=public_search.PublicSearch.__new__(public_search.PublicSearch)
        u.index=Mock()
        with patch.object(public_search.paper,'application_page',return_value=(3,'מספר בקשה '+key,[])) as read:
            self.assertEqual([s.fields for s in u.application_history(q,[b,a],[b])],[3,4])
            self.assertFalse(u.application_history(q,[b,a,a],[b]))
            self.assertFalse(u.application_history(q,[b,public_search.replace(a,heading='827-7/2022')],[b]))
            read.return_value=(3,'מספר בקשה 827-7/2022',[])
            self.assertFalse(u.application_history(q,[b,a],[a]))

    def test_hidden_pages_are_ineligible_after_joining(self):
        index=SimpleNamespace(catalog=Mock(),web=SimpleNamespace(hidden={DOC}))
        self.assertFalse(public_search.verified(index,records.Line(DOC,'page','evidence')))
        index.catalog.source.assert_not_called()

    def test_invoice_requires_more_than_one_budget_quote(self):
        u=public_search.PublicSearch.__new__(public_search.PublicSearch)
        u.city='עיר'
        row=records.Line(DOC,'pdf','עבודות הרחבה בגינה. 100 אלף ₪ מימון משרד הפנים.')
        q='האם יש חשבונית על עבודות הרחבה?'
        self.assertEqual(u.spending_context(q,[row],True),row)
        self.assertFalse(u.spending_context(q,[row,records.Line(DOC,'pdf','חשבונית בסך 15 ₪')],True))
        self.assertFalse(u.spending_context('האם יש חשבונית על הסעות תלמידים?',[row],True))

    def test_tender_and_appointment_have_independent_timestamps(self):
        u=public_search.PublicSearch.__new__(public_search.PublicSearch)
        u.city='עיר'
        def stage(t):
            return records.Line(DOC,'scan','מכרז 45/2024 · '+t)
        subject='עבודות התאורה'
        minutes=[stage(subject+' · פתיחה 09/02/24'),stage(subject+' · דיון 01/03/24'),
                 stage('לא מתקיימים תנאי הסף. ראש המועצה קיבל את המלצת הוועדה ב־02/03/24.')]
        a=records.Line('other','decision','19.12.2023 · מינוי ועדה · דינה גורן נבחרה','ועדות',page=5)
        b=records.Line('other','decision','19.12.2023 · מינוי זמני · דינה גורן נבחרה','ועדות',page=4)
        u.rows=minutes+[a,b]
        q='מינוי דינה גורן בשנת 2023 ופסילה של מכרז התאורה במרץ אחר כך'
        self.assertEqual(u.tender_stages(q,[a]),[b,a]+minutes[1:])
        self.assertFalse(u.tender_stages(q.replace('מרץ','מאי'),[a]))
        self.assertFalse(u.tender_stages(q.replace('גורן','לב'),[a]))
        self.assertFalse(u.tender_stages(q.replace('תאורה','שילוט'),[a]))
        c=public_search.replace(a,text=a.text.replace('2023','2024'))
        u.rows=minutes+[c]
        self.assertFalse(u.tender_stages(q.replace('2023','2024'),[c]))

    def test_numbered_lists_and_missing_dimensions(self):
        page=[records.Line(DOC,'page',f'{n}. אתר') for n in (1,2,3)]
        self.assertEqual(public_search.page_lines(None,'מה במקום השני ברשימה?',page,page[1:],{}),[page[1]])
        self.assertEqual(public_search.page_scope('מה הרוחב בסנטימטרים?',page),'measure_field')
        self.assertIsNone(public_search.page_scope('מה הרוחב בסנטימטרים?',page+[records.Line(DOC,'page','רוחב 90 ס"מ')]))

    def test_contact_address_from_a_single_unambiguous_record(self):
        show=public_search.requested_channel
        text='שאלות לכתובת help@example.org'
        self.assertEqual(show('מה המייל?',text),'help@example.org')
        pair=text+' או news@example.org'
        self.assertEqual(show('מה המייל?',pair),pair)
        self.assertEqual(show('מה המייל והטלפון?',text),text)

    def test_street_code_needs_locality_and_complete_street_name(self):
        address=records.Line(DOC,'summary','שם בנק · כתובת הדקל 17, עיר')
        def code(town,street,num):
            return records.Line(DOC,'record',f'סמל ישוב 4 · סמל רחוב {num} · שם ישוב {town} · שם רחוב {street}',quote='{}')
        store=[code('אחר','הדקל',17),code('עיר','כיכר הדקל',80),code('עיר','הדקל',81)]
        def lookup():
            return public_search.address_pair('מה סמל הרחוב של הבנק?', 'עיר',[address],[address],
                                              {'הדקל':set(range(len(store)))},store)
        self.assertEqual(lookup(),[address,store[-1]])
        store.append(code('עיר','הדקל',82))
        self.assertFalse(lookup())

    def test_page_limits_distinguish_the_missing_evidence(self):
        def scope(question,kind,text):
            return public_search.page_scope(question,[records.Line(DOC,kind,text)])
        self.assertEqual(scope('מה שמות מקבלי הקצבה?', 'statistic','קשישים · עיר · 120 · 2021'),'aggregate')
        self.assertEqual(scope('מה סטטוס הפנייה שלי?', 'form','סוג הבקשה'),'public_form')
        self.assertIsNone(scope('מה נדרש בהגשת בקשה?', 'form','סוג הבקשה'))
        head='ישיבה מספר 04/24 מיום 10/03/2024'
        self.assertEqual(scope('מה גודל השטח?', 'pdf',head),'area_field')
        self.assertIsNone(scope('מה גודל השטח?', 'pdf',head+' · שטח 450 מ״ר'))
        self.assertEqual(scope('באיזה מגרש?', 'pdf',head),'parcel_field')

    def test_choice_with_two_conditions_keeps_the_qualification(self):
        rows=[records.Line(DOC,'pdf',s) for s in
              ('החלטה: לדחות','ניתן לבחור אחד מהבאים: 1. הסדרה','2. בקשה חדשה','הבהרה: בתיאום מראש')]
        select=lambda seq:public_search.page_lines(None,'מדוע נדחתה הבקשה?',seq,rows[:1],{})
        self.assertEqual(select(rows),rows)
        self.assertEqual(select(rows[:-1]),rows[:1])
        self.assertEqual(select(rows+[records.Line(DOC,'pdf','החלטה: לאשר')]),rows[:1])

    def test_vote_counts_require_a_contiguous_printed_block(self):
        def read(lines):
            with patch.object(public_search.paper,'lines',return_value=lines):
                return list(public_search.paper.ballots(None))
        rows=[(5,'הצבעה:'),(20,'בעד: 9.'),(40,'נגד: 1.')]
        self.assertEqual(read(rows),['הצבעה: בעד: 9. נגד: 1.'])
        self.assertFalse(read(rows[:2]+[(85,'נגד: 1.')]))
        self.assertFalse(read(rows[:2]+[(40,'נמנעים: 1.')]))

    def test_meeting_header_requires_registered_date_without_competition(self):
        head='ישיבה מספר: 4/21 בתאריך: 23/03/2021'
        self.assertEqual(dc.meeting_header([head],'2021-03-23'),'ישיבה מספר 4/21 · 23.03.2021')
        self.assertFalse(dc.meeting_header([head],'2021-03-24'))
        self.assertFalse(dc.meeting_header([head,head.replace('4/21','5/21')],'2021-03-23'))

    def test_named_presenter_requires_role_subject_and_amount(self):
        focus=dict(subject='תקציב פיתוח טיילת דרומית',text='הגזבר הציג תקציב פיתוח טיילת דרומית בסך 4 מיליון ₪.')
        word='אורי שדה [גזבר]: תקציב פיתוח טיילת דרומית בסך 4 מיליון ₪.'
        self.assertIn('אורי שדה',dc.presenter({2:[word]},focus))
        for other in (word.replace('גזבר','מזכיר'),word.replace('4','14'),word.replace('מיליון','אלף')):
            self.assertFalse(dc.presenter({2:[other]},focus))
        self.assertFalse(dc.presenter({2:[word],3:[word]},focus))

    def test_catalog_link_without_claiming_an_unread_page(self):
        records = [search_index.doc_row('document','city',title,'internal',i,'fields',i,'catalog',i)
                   for i,title in [('a','ספרייה'),('b','ספרייה עירונית'),('c','תקציב 2032')]]
        with patch.object(search_index,'metadata_rows',return_value=records):
            catalog=object()
            index=search_index.metadata_index(catalog,'Town',{})
            try:
                named=search_index.named_documents(index,'איפה אפשר לעיין בספר ספרייה עירונית?', 'city')
                self.assertEqual([item['ident'] for item in named],['b'])
                self.assertEqual(named[0]['body'],'')
                self.assertFalse(search_index.named_documents(index,'תקציב 2031','city'))
                self.assertFalse(search_index.named_documents(index,'תקציב 2032','other'))
            finally:
                search_index._metadata.pop((catalog,'Town'))
                index.db.close()

    def test_header_only_answers_the_requested_identifier_and_date(self):
        question='מה מספר הבקשה ותאריך הישיבה?'
        focus=dict(selector='בקשה 1234-7/2025',date='2025-04-03',date_role='meeting_date')
        self.assertEqual(dc.dated_identifier(question,focus),'בקשה 1234-7/2025 · מועד הישיבה 03.04.2025')
        self.assertFalse(dc.dated_identifier(question,dict(focus,date_role='publication_date')))
        self.assertFalse(dc.dated_identifier(question.replace('הישיבה','השלמת העבודות'),focus))
        self.assertFalse(dc.dated_identifier('מה התאריך של הבקשה השנייה?',focus))
        self.assertFalse(dc.dated_identifier(question+' ומה קרה ב־2024?',focus))

    def test_an_account_number_is_not_a_meeting_number(self):
        title='פרוטוקול ישיבת המועצה מספר 421'
        self.assertFalse(public_search.title_identities('תוספת לתקציב 421',title))
        self.assertEqual(public_search.title_identities('בפרוטוקול 421',title),{'421'})
        self.assertEqual(public_search.title_identities('איפה 7/26?', 'מכרז מס׳ 7/26'),{'7/26'})

    def test_inflected_adjacent_names(self):
        def pairs(text):
            return public_search.adjacent_names(public_search.md.words(text))
        query=pairs('בין מתחם הבילוי ובית התרבות')
        self.assertTrue(query & pairs('אישור למתחם בילוי'))
        self.assertFalse(query & pairs('מתחם פרטי עם אפשרויות בילוי'))
        self.assertFalse(query & pairs('בילוי במתחם'))

    def test_current_status_cannot_be_established_by_a_stale_extract(self):
        rank=public_search.PublicSearch.__new__(public_search.PublicSearch)
        rank.city='עיר'
        rank.scope=set()
        row=records.Line(DOC,'extract','בתיעוד הישן הוצעו דירות להשכרה',heading='דירות להשכרה')
        rank.packet=lambda *args:[row]
        rank.title=lambda r:r.heading
        feedback={}
        def select(prompt, packet, schema, *args, **kwargs):
            self.assertIn('time_scope',schema['properties'])
            return dict(time_scope='current_only',intent='lookup',complete=True,fields=[1])
        self.assertEqual(rank.select('האם הדירות להשכרה עדיין זמינות?',None,select,None,feedback),[])
        self.assertEqual(feedback.get('reason'),'live')

    def test_local_and_national_columns_can_share_the_quote(self):
        data=['מספר לפי יישוב','2025','עיר','ארצי','עיר','ארצי',
              'ראשון','12','42','23%','55%','שני','60','71','75%','89%']
        pairs=list(records.statistics(data,'עיר'))
        self.assertEqual(len(pairs),4)
        self.assertEqual(pairs[0][2],pairs[1][2])
        rows=[dict(ident=DOC,page=1,pages=[1],unit='public_line',score=1,
                   focus=dict(kind='statistic',text=value),body=quote,title=title)
              for value,title,quote in pairs[:2]]
        ix=SimpleNamespace(city='city',render_answer=True,query=lambda *a,**kw:rows+rows[:1])
        hits=search_index.city_page_hits(SimpleNamespace(research=ix),'עיר','city',set(),['compare'])
        self.assertEqual([h['focus']['text'] for h in hits],[a[0] for a in pairs[:2]])

    def test_label_text_never_includes_field_values_or_hidden_inputs(self):
        html='''<main><form><h2>פרטי הבקשה</h2><label for="p">טלפון</label>
        <input required id="p" value="secret"><label for="w">hidden</label><input id="w" type="hidden">
        <input id="s" type="password"><label for="s">password</label></form></main>'''
        self.assertEqual(list(records.form_fields(html)),['פרטי הבקשה · טלפון (חובה)'])

    def test_only_the_selected_town_can_supply_a_directory_row(self):
        raw='<root><row><city>א</city><name>אחד</name></row><row><city>ב</city><name>שני</name></row></root>'
        pairs=list(records.xml_records(raw,'ב'))
        self.assertEqual(len(pairs),1)
        self.assertIn('שני',pairs[0][0])
        self.assertNotIn('אחד',str(pairs))

    def test_a_page_cannot_speak_for_adjacent_pages(self):
        sel=dict(doc=DOC,records=['d'],page=2)
        hit=dict(ident=DOC,unit='public_line',page=2,pages=[2])
        self.assertTrue(dc.within(sel,hit))
        self.assertFalse(dc.within(sel,dict(hit,page=3,pages=[3])))
        self.assertFalse(dc.within(sel,dict(hit,pages=[2,3])))
        self.assertFalse(dc.within(dict(sel,contact='x'),hit))

    def test_different_identifiers_even_on_same_page_do_not_bind(self):
        search=public_search.PublicSearch.__new__(public_search.PublicSearch)
        search.city='יישוב'
        search.scope=set()
        search.index=SimpleNamespace(catalog=SimpleNamespace(rows={DOC:dict(title='החלטה')}))
        rows=[records.Line(DOC,'scan','דיון 5 · בקשה 3221-1/2024'),
              records.Line(DOC,'scan','דיון 6 · לא אושר')]
        search.packet=lambda *args:rows
        chat=Mock(return_value=dict(intent='lookup',fields=[2],complete=True))
        with patch.object(public_search,'verified',return_value=True):
            ask=lambda:search.select('מה לגבי 3221-1/2024?',dict(doc=DOC,page=1),chat,None,{})
            self.assertIsNone(ask())
            rows[1]=records.Line(DOC,'scan','דיון 5 · לא אושר')
            self.assertEqual(len(ask()),2)
            rows[0]=records.Line(DOC,'scan',rows[0].text,page=2)
            self.assertIsNone(ask())


class PublicScreen(TestCase):
    def test_map_question_must_be_about_the_linked_document(self):
        claims=dc.DecisionClaims.__new__(dc.DecisionClaims)
        claims.records={'a':1}
        claims.bind=Mock(return_value=dict(focus=dict(place='רחוב הארז')))
        self.assertEqual(claims.map_document(None,'מה הרחוב הרשום בבקשה?','a')['focus']['brief'],'רחוב הארז')
        self.assertFalse(claims.map_document(None,'מה המרחק לרחוב שבבקשה?','a'))
        self.assertFalse(claims.map_document(None,'מה הרחוב הרשום בבקשה?','b'))
        self.assertFalse(claims.map_document(None,'מה הרחוב הרשום בבקשה 63?','a'))
        claims.bind.return_value=None
        self.assertFalse(claims.map_document(None,'מה הרחוב הרשום בבקשה?','a'))

    def test_identifier_date_uses_only_the_selected_meeting(self):
        header=dict(date_role='meeting_date',date='2023-10-15',selector='בקשה 679-2/2023')
        q='מה מספר הבקשה ותאריך הישיבה באוקטובר?'
        self.assertIn('15.10.2023',dc.dated_identifier(q,header))
        self.assertFalse(dc.dated_identifier(q.replace('אוקטובר','נובמבר'),header))
        self.assertFalse(dc.dated_identifier(q,dict(header,date_role='publication_date')))

    def test_scoped_budget_pair_cannot_widen_the_selection(self):
        claims=dc.DecisionClaims.__new__(dc.DecisionClaims)
        claims.records={'a':0,'b':1}
        claims.decisions=[(dict(date=str(y)+'-05-13',subject='שיפוץ אולם ספורט',summary='אושר מימון 140 אלף ₪.'),)
                          for y in (2021,2022)]
        claims.context=SimpleNamespace(decisions={0,1},municipality='עיר')
        def bind(index,i,_):
            return dict(unit='reviewed_claim',focus=dict(record='ab'[i],date=claims.decisions[i][0]['date'],
                                                         text=claims.decisions[i][0]['summary']))
        claims.bind=bind
        q='השוואה בין תקציב שיפוץ אולם ספורט בשנת 2022 לעומת 2021'
        selection=dict(records=['b','a'])
        self.assertEqual([h['focus']['record'] for h in claims.budget_pair(None,q,selection)],['a','b'])
        for other in (q+' האם שולם בפועל?',q.replace('2022','2023'),q.replace('שיפוץ אולם ספורט','בניית גשר')):
            self.assertFalse(claims.budget_pair(None,other,selection))
        self.assertFalse(claims.budget_pair(None,q,dict(selection,doc=DOC,page=1)))
        self.assertFalse(claims.budget_pair(None,q,dict(records=['b','b'])))

    def test_observed_comparison_cannot_change_town_date_or_room_scope(self):
        entry=dict(topic='rent',extract_sha='fixture',samples=[
            dict(source=name,publisher=name,date='2024-06-09',url=f'https://{name}.example',
                 count=3,reported_median=price,source_sha='fixture') for name,price in [('one',2500),('two',2600)]])
        chat=Mock(return_value=dict(basis='different_scope',metric='compare',fields=[1,2]))
        q='מה ההפרש בין חציון המחיר המבוקש במדגם one ו two ב־9.6.2024?'
        def read(text):
            return reader_facts.observation_lookup(entry,text,'יישוב','rent',chat,0)
        self.assertEqual(read(q)['status'],'answered')
        self.assertEqual(read(q+' בחיפה')['reason'],'observation_scope')
        self.assertEqual(read(q+' בדירות שני חדרים')['reason'],'observation_scope')
        self.assertEqual(read(q.replace('9.6','8.6'))['reason'],'observation_date')

    def test_coordinated_counts_keep_the_second_field(self):
        a='הוועדה אישרה בתנאים 30 דירות במקום 25 במגרש 814.'
        b='הבקשה מתייחסת לשלושה מבני מגורים.'
        text=a+' '+b+' נדרשים אישורי התכן ועורך הבקשה וכן תשלומים על פי תנאי ההחלטה.'
        self.assertIsNone(dc.concise_finding(dict(text=text),'מה מספר הבניינים והדירות במגרש 814?',
                                              {'S1':a,'S2':b},'S1',selected=True))

    def test_selected_count_cannot_hide_an_earlier_condition(self):
        a='הבקשה לשינוי היקף המגורים והאירוח אושרה בתנאים ברוב של שישה מול אחד.'
        b='הבקשה שעברה לדיון המועצה כוללת שלוש דירות למגורים וארבע יחידות אירוח בבניין סמוך.'
        full=dict(subject='תוספת מגורים במגרש 987',text=a+' '+b,details=[b])
        self.assertIsNone(dc.concise_finding(full,'מה אושר לגבי מגורים ואירוח?',
                          {'S1':a,'S2':b},'S2',selected=True))
        self.assertEqual(dc.concise_finding(full,'באיזה רוב במגרש 987?',
                         {'S1':a,'S2':b},'S1',selected=True),a)

    def test_qualifiers_are_not_requests_for_currency(self):
        u=dict(subject='שיפוץ',statement='התקבלה בקשה לקומה נוספת.',excerpt='החלטה')
        reply=dict(request='decision',support='partial',gap='none')
        for q in ['מה הסיכום?', 'היכן תהיה המעלית?', 'לכמה שנים?']:
            self.assertEqual(dc.status_gap(q,[u],reply,{}),('decision','none'))
        self.assertEqual(dc.status_gap('מה העלות?',[u],reply,{}),('decision','amount'))
        self.assertEqual(dc.status_gap('מה השתלום בפועל?',[dict(u,statement='אושרו 10 שקלים.')],reply,{}),
                         ('outcome_only','spending'))

    def test_separate_sentences_cannot_be_reduced_to_the_first_answer(self):
        first='המהנדסת אמרה שלא התקבלו התנגדויות.'
        second='חברי הוועדה הסכימו פה אחד להעביר את התכנית להמשך הטיפול.'
        self.assertIsNone(dc.concise_finding(dict(text=first+' '+second),
            'התקבלו התנגדויות? מה עשו בהמשך?',{'S1':first,'S2':second},'S1',selected=True))

    def test_land_identifiers_can_stand_alone_unless_ambiguous(self):
        line='גוש 1012, חלקה 65, מגרש 94.'
        title='בקשה לחדר במגרש 94'
        text=('הוועדה אישרה את הבקשה בתנאים. '+line+
              ' מתן היתר מותנה בהשלמת הבדיקות ובתשלום. את כל האישורים יש להמציא לפני תחילת העבודות בשטח.')
        def short(query, extra=''):
            return dc.concise_finding(dict(subject=title, text=text+extra),query,
                                      {'S2':line},'S2',selected=True)
        self.assertEqual(short('באיזו חלקה מגרש 94?'),line)
        self.assertFalse(short('באיזו חלקה מגרש 94 ומה נדרש לתשלום?'))
        self.assertFalse(short('באיזו חלקה מגרש 95?'))
        self.assertFalse(short('באיזו חלקה מגרש 94?', ' במסמך אחר רשומה חלקה 66.'))

    def test_recorded_horizon_does_not_establish_current_status(self):
        line='בינואר 2024 החליטו על הארכה עד ספטמבר 2025.'
        hit=dict(body=line,focus=dict(subject='חוזה',text=line,date='2024-01-05'))
        reply=dict(request='decision',refs=[1],support='partial',lead='S1',gap='none')
        def choose(query,**override):
            return dc.select(Mock(return_value={**reply,**override}),query,None,[hit],{},True,{})
        self.assertIn('כיום',choose('מתי האריכו ועד מתי החוזה תקף עכשיו?')[0]['focus']['limit'])
        self.assertFalse(choose('מה הסטטוס עכשיו?'))
        self.assertFalse(choose('עד מתי תקף היום?',request='outcome_only'))

    def test_elapsed_days_distinguish_acceptance_from_a_signature(self):
        line='ב־9 במרץ קיבל ראש המועצה את המלצת הוועדה מ־4 במרץ.'
        reply=dict(request='decision',refs=[1],support='partial',lead='S1',
                   arithmetic=[dict(operation='gap',values=['4','9'])])
        for gap in ('none','permit'):
            hit=dict(body=line,focus=dict(subject='דיון',text=line,date='2024-03-09',
                                          date_role='head_decision_date'))
            feedback={}
            result=dc.select(Mock(return_value=dict(reply,gap=gap)),'כמה ימים עברו?',
                             None,[hit],{},True,feedback)
            self.assertEqual(result[0]['focus']['limit'],dc.HEAD_DATE_LIMIT)
            self.assertNotIn('reason', feedback)

    def test_permit_decision_does_not_establish_work_or_delivery(self):
        def check(request='decision', gap='none', **override):
            line='הוועדה אישרה בתנאים עבודות יסוד לשני מבנים.'
            hit=dict(body=line,focus=dict(application_approval=True,subject='דיון בבקשה',
                                          text=line,date='2024-08-21'))
            reply=dict(request=request,refs=[1],support='partial',lead='S1',gap=gap)
            feedback={}
            result=dc.select(Mock(return_value={**reply,**override}),'האם העבודות כבר בוצעו?',
                             None,[hit],{},True,feedback)
            return result,feedback
        self.assertIn(dc.APPLICATION_LIMIT,check()[0][0]['focus']['brief'])
        for gap in ('execution','completion','delivery'):
            result,feedback=check('outcome_only',gap)
            self.assertFalse(result)
            self.assertEqual(feedback['reason'],'application_limit')
        self.assertFalse(check('private_live','live')[0])
        self.assertFalse(check(refs=[])[0])
        self.assertFalse(dc.approval_limit(dict(text='approved'),'','completion'))
        approval=dict(application_approval=True,text='הוועדה נתנה את אישורה בתנאים.')
        self.assertFalse(dc.approval_limit(approval,'באיזה יום אושרו העבודות?', 'none'))
        self.assertFalse(dc.approval_limit(approval,'מה היה תאריך הישיבה?', 'none'))
        self.assertFalse(dc.approval_limit(approval,'מתי דנו בבקשה?', 'none'))
        self.assertTrue(dc.approval_limit(approval,'מה אושר ומתי הדירות יהיו מוכנות?', 'none'))

    def test_selected_vote_keeps_conditions_and_separates_unrelated_amounts(self):
        vote='שבעה תמכו ואחד נמנע.'
        extra=' בסעיף אחר אישרו הקצאה של 3 מיליון ש״ח.'*4
        choices={'S1':vote, 'S2':extra}
        def brief(text):
            return dc.concise_finding(dict(text=text),'כמה תמכו בהצבעה?',choices,'S1',
                                      selected=True,money_role='other')
        self.assertEqual(brief(vote+extra),vote)
        self.assertIsNone(brief(vote+' האישור מותנה בקבלת מסמכים.'+extra))

    def test_document_follow_up_resolves_a_named_role_without_hidden_fields(self):
        from hashlib import sha256
        def row(name,job,phone):
            return dict(doc=DOC,page=1,quote=name,department='מינהל תכנון',
                        fields=dict(name=name,job=job,phone=phone,email='masked'),restricted=['email'])
        a=row('אדם גפן','מנהל תכנון','111')
        b=row('נילי עוז','רכזת תכנון','222')
        selection=dict(doc=DOC,page=1,records=[],contact=sha256(a['quote'].encode()).hexdigest())
        directory=SimpleNamespace(municipality='עיר',entries=[(a,[],True),(b,[],True)])
        index=SimpleNamespace(catalog=object(),directory=directory)
        seen=[]
        def pick(prompt,data,*args,**kwargs):
            seen.append(data['fields'])
            self.assertNotIn('masked',str(data))
            return dict(fields=[2])
        def ask(q):
            return public_search.cited_contact(index,q,selection,pick,None)
        with patch.object(public_search.md,'checked',return_value=dict(ident=DOC,pages=[1])):
            self.assertIn('111',ask('מה מספר הטלפון בעבודה של אדם?')[0]['focus'])
            self.assertFalse(ask('מה הטלפון של נילי?'))
            self.assertIn('222',ask('מה הטלפון של רכזת התכנון נילי?')[0]['focus'])
            selection['contact']='0'*64
            self.assertFalse(ask('מה הטלפון שלו?'))
        self.assertEqual(len(seen),2)

    def test_gateway_rejects_unbound_or_modified_extracts(self):
        data={'sample':dict(as_of='2025',lines=['הנתון שנשמר'],receipt='v')}
        field=dict(source='sample',receipt='v',index=0)
        with patch.object(reader_facts,'observations',return_value=data):
            def checked(*items):
                server=SimpleNamespace(reader_sources=SimpleNamespace(resident='root'))
                return gateway.Proxy.approved_results(SimpleNamespace(server=server),
                    dict(status='answered',extracts=list(items),statements=[],results=[]),'/context-api/ask')
            self.assertEqual(checked(field)['extracts'][0]['text'],'הנתון שנשמר')
            for bad in [dict(index=-1),dict(index=True),dict(receipt='other'),
                        dict(source='other'),dict(text='forged'),dict(url='https://foo.invalid')]:
                self.assertEqual(checked({**field,**bad})['status'],'unavailable')
            self.assertEqual(checked(field,field)['status'],'unavailable')

    def test_no_locations_or_distances_cross_the_map_boundary(self):
        selected=dict(map_panel='nearby',records=['a'])
        valid=lambda **extra:gateway.valid_context({**selected,**extra},{'a'},set())
        self.assertTrue(valid())
        self.assertFalse(valid(coordinates=[0,0]))
        self.assertFalse(valid(distance=20))
        self.assertFalse(valid(map_panel='marker',records=[]))
        self.assertFalse(valid(card='question:topic'))
        self.assertFalse(valid(doc=DOC,page=1))
        self.assertFalse(valid(records=['not_here']))

    def test_scope_accepts_ids_only(self):
        sel=dict(records=['one'],card='finance:budget')
        valid=lambda **extra:gateway.valid_context({**sel,**extra},{'one'},set())
        self.assertTrue(valid(references=True))
        for extra in [dict(card='https://other/'),dict(text='answer'),dict(references=1),dict(references=False),
                      dict(topic='other'),dict(records=['unknown']),dict(links=[['unknown',1]]),dict(page=2)]:
            self.assertFalse(valid(**extra),extra)

    def test_comparisons_in_a_visible_source_list(self):
        lines=[('source:0','','משרד התחבורה · לוח נסיעות לחורף'),
               ('source:1','','משרד החינוך · לוח חופשות בתי הספר'),
               ('source:2','','ועדת תכנון · מסמכי התוכנית')]
        query='מי מפרסם את לוח הנסיעות לחורף ומי את לוח חופשות בתי הספר?'
        self.assertEqual(published.source_rows(query,lines,'read',[1]),('read',[1,2]))
        self.assertEqual(published.source_rows(query,lines,'unrelated',[]),('partial',[1,2]))
        self.assertEqual(published.source_rows(query,lines,'single',[1]),('single',[1]))
        self.assertFalse(published.source_rows(query,lines,'original',[])[1])
        self.assertFalse(published.source_rows('כמה עולה חניה?',lines,'unrelated',[])[1])

    def test_repeated_subject_in_one_title_survives_a_shared_source_fallback(self):
        lines=[('source:0','','חוברת קיץ · מחלקת בריאות'),
               ('source:1','','חוברת חוגים · מחלקת תרבות'),
               ('source:2','','מחלקת מים · נוהל חירום'),
               ('source:3','','פורטל עירוני · רשימת מתקנים')]
        query='מי פרסם את החוברת ומי את הנוהל, ומה התאריך בנוהל שמצאתי בפורטל?'
        self.assertEqual(published.source_rows(query,lines,'unrelated',[]),('partial',[1,2,3]))
        self.assertEqual(published.source_rows(query,lines,'single',[1]),('single',[1]))
        self.assertFalse(published.source_rows(query+' 91793',lines,'unrelated',[])[1])

    def test_panel_keeps_the_amount_and_direction_of_a_transfer(self):
        lines=[('panel:0','','90 אלף ₪ · העברה אושרה'),('panel:1','','ספורט ← חינוך'),
               ('panel:2','תקציב','השינוי אושר בהצבעה.')]
        query='איזה סכום הועבר מתקציב הספורט לתקציב החינוך?'
        expand=lambda intent,visible: published.panel_answer(query,'finance:transfer',lines,intent,[3],visible)
        self.assertEqual(expand('read',{1,2,3}),('read',[1,2,3]))
        self.assertEqual(expand('read',{1,3}),('read',[1,3]))
        self.assertEqual(expand('single',{1,2,3}),('single',[3]))
        self.assertEqual(expand('original',{1,2,3}),('original',[3]))

    def test_selected_paragraph_keeps_the_preceding_fact_when_needed(self):
        lines=[('answer','','חסרים מפקחים במחלקת הרישוי.'),
               ('answer','','משווים את זמני הטיפול לפני התיקון ואחריו.')]
        query='מה חסר במחלקת הרישוי ואיך משווים את זמני הטיפול?'
        expand=published.complete_paragraph
        self.assertEqual(expand(query,lines,'read',[2]),('read',[1,2]))
        self.assertEqual(expand(query,lines,'unrelated',[]),('partial',[1,2]))
        self.assertEqual(expand(query,lines,'single',[2]),('single',[2]))
        self.assertEqual(expand('מה חסר?',lines,'read',[1]),('read',[1]))
        self.assertEqual(expand(query,lines*4,'read',[1]),('read',[1]))
        self.assertFalse(expand(query,lines,'original',[])[1])
        self.assertFalse(expand('מה השעות שבהן ניתן להירשם בחוגים לילדים בחורף?',lines,'unrelated',[])[1])

    def test_part_boundaries_and_missing_context(self):
        lines=[('part:0','תכנון','נבחרו ספרייה ומוזיאון.'), ('part:0','תכנון','פורסם מכרז לבניית שני המבנים.'),
               ('part:1','מועד','המועד החדש לא ידוע.')]
        query='מהו המכרז שפורסם לגבי בניית שני המבנים ומה נכלל בו?'
        expand=published.complete_paragraph
        self.assertEqual(expand(query,lines,'read',[2]),('read',[1,2]))
        self.assertEqual(expand(query,lines,'read',[2],{2,3}),('read',[2]))
        self.assertEqual(expand(query,lines,'unrelated',[]),('partial',[1,2]))
        self.assertFalse(expand(query+' בשנת 2020?',lines,'unrelated',[])[1])
        self.assertFalse(expand(query,lines,'original',[])[1])
        self.assertFalse(expand(query,lines,'live',[])[1])
        self.assertEqual(expand(query,lines,'single',[2]),('single',[2]))

    def test_open_question_can_only_supply_its_request(self):
        obj=object.__new__(published.PublishedReadings)
        obj.tables={}
        key='council-question:park'
        obj.cards={key:('נושא',[('open','','מה נמסר?'),
                       ('request','','יש לבקש את לוח המועדים ואישור קבלת העבודות.')],[])}
        def ask(query,**overrides):
            reply=dict(intent='unrelated',fields=[])
            return obj.select(query,dict(card=key),Mock(return_value={**reply,**overrides}),None)
        self.assertEqual(ask('מה צריך לבקש לגבי קבלת העבודות?')['reading']['indices'],[2])
        self.assertFalse(ask('מה מחיר המים?'))
        self.assertFalse(ask('מה נדרש?',fields=[True],intent='read'))
        self.assertEqual(ask('מה מצב העבודות כעת?',intent='live')['reason'],'live')

    def test_gateway_reconstructs_displayed_passages_and_calculation(self):
        key='question:school'
        obj=SimpleNamespace(fields=lambda k,r:('title',[('part:0','','עברו מ־15 ל־18.')]) if k==key else ('',[]))
        data=dict(card=key,references=False,indices=[1],partial=False,text='BAD',
                  arithmetic=[dict(operation='gap',values=['18','15'])])
        with patch.object(published,'published',return_value=obj):
            read=lambda **kw:published.approved_reading('root','city',{**data,**kw})
            self.assertNotIn('BAD',str(read()))
            self.assertEqual(read()['derived'][0]['formula'],'18 − 15 = 3')
            self.assertIsNone(read(indices=[True]))
            self.assertIsNone(read(indices=[1,1]))
            self.assertIsNone(read(indices=[2]))
            self.assertIsNone(read(card='question:other'))

    def test_historical_day_and_live_status(self):
        unit=dict(statement='הנושא הוסר מסדר היום.',subject='סדר היום')
        def assess(q):
            return dc.status_gap(q,[unit],dict(request='decision',gap='none'),{})[1]
        self.assertEqual(assess('האם הנושא ירד מסדר היום?'),'none')
        self.assertEqual(assess('מה המצב היום?'),'live')
        self.assertEqual(assess('מה המצב עכשיו?'),'live')

    def test_search_stems_do_not_turn_ordinary_counts_into_finance(self):
        unit=dict(statement='אושר בתנאים.',subject='תוספת',excerpt='המליאה אישרה.')
        def gap(q):
            return dc.status_gap(q,[unit],dict(request='decision',gap='none',support='partial'),{})[1]
        for q in ['מה הסיכום?', 'כמה זמן הוקדש למעלית?', 'לכמה שנים ההסכם?']:
            self.assertEqual(gap(q),'none')
        for q in ['מה הסכום?', 'כמה כסף אושר?', 'מהי העלות?']:
            self.assertEqual(gap(q),'amount')
