"""Fabricated publications. No local names, edition data or expected Reader answers."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import json

import numpy as np
from evidence_selection import admitted_pool
import public_records as pr
import paper_records
from source_reader import Reader, consistent, page_rows, read, readable, references


class PrintedFields(TestCase):
    def test_city_lookup_routes_by_scope_instead_of_question_length(self):
        from source_reader import PublicationNames
        from unittest.mock import Mock
        rd=Reader.__new__(Reader)
        rd.names=PublicationNames([('one','North Harbor Passenger Register'),
                                   ('two','Airport Terminal Visitor Register')],set())
        rd.sync=Mock()
        prior=[dict(ident='verified-record')]
        expanded=[dict(ident='verified-publication')]
        rd.public=SimpleNamespace(select=Mock(return_value=prior))
        rd.select=Mock(return_value=expanded)
        def verify(query,expected,scope=None,guard=''):
            rd.select.reset_mock()
            rd.public.select.reset_mock()
            result=rd.answer(query,scope,None,-1,{},(),guard)
            self.assertIs(result,expected)
            self.assertEqual((rd.public.select.call_count,rd.select.call_count),
                             (1,0) if expected is prior else (0,1))
            args=(rd.public.select if expected is prior else rd.select).call_args.args
            self.assertEqual(args[:2],(query,scope))
        for question in ['רכישת כרטיסים', 'איך אפשר לרכוש כרטיסים למשפחה עם ילדים בסוף השבוע?',
                         'What are the seating limits for visitors at the new sports center?']:
            verify(question,prior)
        verify('How many people in North Harbor Passenger Register?',expanded)
        verify('North Harbor Passenger and Airport Terminal Visitor',expanded)
        verify('Compare 89/2031 and 81/2031',expanded)
        verify('Hours?',expanded,dict(doc='doc',page=11))
        verify('Contact',prior,dict(contact='office'))
        verify('Meeting',prior,dict(records=['chosen']))
        verify('Notice 82/2035',expanded,guard='tender')
        verify('Notice 82/2035',expanded,guard='unregistered')
        verify('Notice 82/2035',prior,guard='procedure')

    def test_city_fallback_respects_misses_limits_and_deadlines(self):
        from source_reader import PublicationNames
        from unittest.mock import Mock
        rd=Reader.__new__(Reader)
        rd.names=PublicationNames([],set())
        rd.sync=Mock()
        query='How many entries were registered during the summer festival?'
        second=[dict(ident='signed')]
        def run(first,feedback,remaining=14):
            rd.public=SimpleNamespace(select=Mock(return_value=first))
            rd.select=Mock(return_value=second)
            with patch('answer_deadline.remaining',return_value=remaining):
                answer=rd.answer(query,None,None,-1,feedback,(), '')
            self.assertEqual(rd.public.select.call_count,1)
            self.assertEqual(rd.select.call_count,int(answer is second))
            return answer
        self.assertIs(run(None,{}),second)
        self.assertIsNone(run(None,{},6))
        self.assertEqual(run([],{}),[])
        for reason in ['private','live','conflict','date_range','missing_subject']:
            self.assertIsNone(run(None,dict(reason=reason)))
        partial=[dict(ident='known-side')]
        self.assertIs(run(partial,dict(partial=True)),partial)
        rd.select=Mock(return_value=None)
        rd.public.select=Mock(side_effect=AssertionError('unregistered key scope widened'))
        self.assertIsNone(rd.answer('Notice 82/2035',None,None,-1,{},(),'unregistered'))

    @staticmethod
    def columns(label,caption='לפי שכונה · נוסעים'):
        return pr.Line('sheet','pdf',caption+' | '+label+' | 2032 = 780 | 2031 = 715 | 2030 = 640',
                       fields='printed_columns',page=3)

    def test_table_identity_uses_the_row_not_the_shared_caption(self):
        from source_reader import matching_rows
        rows=[self.columns(v) for v in ['גבעת החורש','גבעת הזיתים','אפיק הנחל']]
        def focus(query,items):
            scored=[(i,i,r,set(),set()) for i,r in enumerate(items)]
            return [x[2] for x in matching_rows(scored,SimpleNamespace(text=query))]
        for order in (rows,rows[::-1]):
            self.assertEqual(focus('כמה נוסעים בגבעת החורש ב-2031?',order),[rows[0]])
            self.assertCountEqual(focus('גבעת החורש לעומת אפיק הנחל',order),[rows[0],rows[2]])
            self.assertCountEqual(focus('גבעת החורש לעומת הזיתים',order),rows[:2])
            self.assertEqual(focus('נוסעים ב-2031',order),order)
            self.assertEqual(focus('גבעת החורש בשנת 2038',order),order)
            self.assertEqual(focus('גבעת החורש',order+[self.columns('גבעת החורש','דוח אחר')]),
                             order+[self.columns('גבעת החורש','דוח אחר')])
        en=[self.columns(v,'Transit · journeys') for v in ['East Shore','East Market','Food Market']]
        self.assertEqual(focus('East Market in 2030 and 2032?',en),en[1:2])
        # A caption, repeated measure or acronym in the headings is not a subject.
        duplicate=[self.columns(v,'Coastal Facilities') for v in ['Coastal Facilities','Port Authority']]
        self.assertEqual(focus('Coastal Facilities in 2032',duplicate),duplicate)
        arabic=[self.columns(v,'ركاب') for v in ['شارع البحر','شارع الجبل']]
        self.assertEqual(focus('شارع الجبل 2031',arabic),arabic[1:])

    def test_table_scope_rejects_unverified_fallback_and_unsolicited_arithmetic(self):
        from unittest.mock import Mock
        reader=Reader.__new__(Reader)
        index=SimpleNamespace(catalog=SimpleNamespace(rows={'sheet':dict(title='תחבורה')}))
        reader.index=index
        reader.public=SimpleNamespace(index=index,title=lambda r:'תחבורה',scope=set(),
                                      select=Mock(side_effect=AssertionError('lost the column labels')))
        reader.sync=lambda:None
        reader.rows=[]
        reader.posts=reader.literal={}
        wanted=self.columns('רחוב הנמל')
        other=self.columns('רחוב הברושים')
        viewer=dict(doc='sheet',page=3)
        def attempt(select,check):
            feedback={}
            requests=[]
            def model(prompt,data,schema,*args,**kw):
                requests.append(data)
                self.assertEqual([v[-1] for v in data['fields']],[wanted.text])
                if len(requests)==1:
                    self.assertEqual(schema['required'][0],'operation')
                    return dict(findings=[dict(field='E1')] if select else [],gap='none',operation='none')
                self.assertNotIn('operation',schema['properties'])
                self.assertEqual(data['roles'],['fact' if select else 'candidate'])
                if check=='timeout':
                    raise TimeoutError()
                return dict(checks=[check],gap='none',operation='change_percent',values=['715','780'])
            with patch.object(reader,'candidates',return_value=[(('sheet',3),[(other,1.),(wanted,0.)])]), \
                    patch('public_search.verified',return_value=True):
                hits=reader.answer('כמה נוסעים ברחוב הנמל בשנת 2032 ובשנת 2031?',viewer,model,None,
                                   feedback,(), '')
            self.assertEqual(len(requests),2)
            self.assertNotIn('arithmetic',feedback)
            return [hit['focus']['text'] for hit in hits],feedback
        self.assertEqual(attempt(True,'answer'),([wanted.text],{}))
        self.assertEqual(attempt(False,'source'),([wanted.text],{}))
        for action in ('omit','answer','timeout'):
            self.assertEqual(attempt(False,action),([],dict(reason='missing_value')))

    def test_empty_selection_cannot_expand_the_source_or_switch_periods(self):
        from source_reader import unselected_fields
        row=pr.Line('bulletin','page','Summer workshops begin in April 2031.')
        self.assertEqual(unselected_fields('Summer workshops in April 2031?', [row],'none',True,()),[row])
        for q,opened in [('Summer workshops in April 2031?',False),('Summer workshops in 2032?',True),
                         ('Summer workshops in May 2031?',True),('Summer hours?',True)]:
            self.assertEqual(unselected_fields(q,[row],'none',opened,()),[])
        for reason in ('private','live','conflict','which_item','which_period','unrelated_sources','unrelated'):
            self.assertEqual(unselected_fields('Summer workshops?', [row],reason,True,()),[])

    def test_unagreed_calculations_preserve_the_evidence_without_a_result(self):
        row=pr.Line('pass','page','Single ticket 17 ₪. Family ticket 45 ₪.')
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'pass':dict(title='Admission')})),title=lambda r:'Admission')
        for action,amounts in [('change_percent',['17','45']),('gap',['45','99']),('gap',[]),('none',[])]:
            ops=[]
            answers=iter([dict(operation='gap',gap='none',findings=[dict(field='E1')]),
                          dict(operation=action,values=amounts,checks=['answer'],gap='none')])
            result=read('How much more is the family ticket?', [row],provider,
                        lambda *a,**kw:next(answers),None,True,operations=ops)
            self.assertEqual(result,([(row,row.text)],'missing_value'))
            self.assertEqual(ops,[])

    def test_table_numbers_need_one_shared_axis_and_one_binding(self):
        from source_reader import comparable_columns
        def line(label,a,b):
            return pr.Line('ledger','pdf','Stores | '+label+' | Trucks 2030 = '+a+
                           ' | Trucks 2031 = '+b+' | Volume 2031 = 16',fields='printed_columns')
        north=line('Northern site','32','49')
        south=line('Southern site','57','81')
        def check(a,b,*rows):
            return comparable_columns([(r,r.text) for r in rows],[a,b])
        self.assertTrue(check('32','49',north))
        self.assertTrue(check('32','57',north,south))
        self.assertFalse(check('32','81',north,south))
        self.assertFalse(check('49','16',north))
        self.assertFalse(check('32','49',north,line('Third site','32','51')))
        self.assertFalse(check('32','49',north,pr.Line('annex','page','Remaining vehicles')))
        self.assertFalse(check('32','49',line('Mixed','32','49%')))
        self.assertFalse(check('2030','49',north))
        self.assertFalse(check('32','49',line('Reduced','32','(49)')))

    def test_single_table_row_supports_only_comparable_periods(self):
        row=pr.Line('x','pdf','כמות ספרים | מדור סיפורת | מלאי 2032 = 940 | מלאי 2031 = 820 | סניפים = 3',
                    fields='printed_columns')
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
                 rows={'x':dict(title='ספרייה')})),title=lambda r:'ספרייה')
        def attempt(a,b):
            ops=[]
            def chat(prompt,data,schema,*args,**kw):
                self.assertIn('operation',schema['required'])
                if 'proposals' not in data:
                    return dict(operation='gap',findings=[dict(field='E1')],gap='none')
                return dict(operation='gap',values=[a,b],checks=['answer'],gap='none')
            facts,gap=read('מה ההפרש במלאי של מדור סיפורת בין 2032 ל-2031?',
                           [row],provider,chat,None,True,operations=ops)
            self.assertEqual(facts,[(row,row.text)])
            return gap,ops
        self.assertEqual(attempt('940','820'),('',[dict(operation='gap',values=['940','820'])]))
        self.assertEqual(attempt('940','3'),('missing_value',[]))

    def test_terminal_dates_are_not_instrument_numbers(self):
        import source_passages as sp
        from source_reader import numbers
        self.assertEqual(numbers('2033-04-22.'),numbers('22/04/2033.'))
        self.assertNotEqual(numbers('2033-04-22.08'),numbers('22/04/2033.'))
        for end in ('ב-22/4/2033.', '22/04/33. ', '2033-04-22.', 'ב־22/04/2033.'):
            self.assertEqual(sp.query_months(end),{(2033,4)})
            self.assertEqual(references('בקשה 51/2033 נרשמה '+end),{'51/2033'})
        self.assertEqual(sp.query_months('22.4.2033.09'),set())
        self.assertEqual(references('תיק 412-3/2034.'),{'412-3/2034'})

    def test_rank_cutoff_must_preserve_distinct_reference_numbers_in_one_register(self):
        from source_reader import Question
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(scope=set(),reviews={},title=lambda r:'רשימת בקשות')
        reader.index=SimpleNamespace(catalog=SimpleNamespace(rows={
            'table':dict(media_type='application/json',retrieval_status='active')}))
        reader.semantic=SimpleNamespace(by_page={},items=[])
        reader.posts=reader.literal={}
        reader.exceptions=set()
        reader.rows=[pr.Line('table','registry',f'בקשה = {n}/2031 · תקציב = {n+300}') for n in range(10,125)]
        reader.rows.append(pr.Line('table','registry','בקשה = 00851/2031 · תקציב = 4,905'))
        where=('table',1)
        positions=list(range(len(reader.rows)))
        reader.pages={where:positions}
        q=Question('מה תקציב הבקשה 851/2031?',reader)
        result,=reader.candidates(q,[where])
        self.assertEqual(len(result[1]),80)
        self.assertEqual(result[1][0][0],reader.rows[-1])
        self.assertIn(reader.rows[-1],reader.packet(q,[where]))
        # A single frequently repeated number can win every semantic
        # nomination. The next subject still needs its own row.
        reader.rows[:-1]=[pr.Line('table','registry',f'בקשה = 88/2031 · שינוי = {i}') for i in positions[:-1]]
        q=Question('השוו את מספרי הבקשות 88/2031 ו-851/2031',reader)
        selected=reader.shortlist(q,positions,{i:.95 for i in positions[:-1]})
        self.assertEqual(selected[:2],[0,len(reader.rows)-1])
        self.assertNotIn(positions[-1],reader.shortlist(q,positions[:-1],{}))

    def test_compound_number_index_cannot_promote_a_local_only_record_or_title(self):
        from collections import defaultdict
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(title=lambda row:'בקשות 21/2033')
        reader.rows=[]
        reader.pages=defaultdict(list)
        reader.by_reference=defaultdict(list)
        reader.posts=defaultdict(set)
        reader.literal=defaultdict(set)
        reader.spellings=defaultdict(set)
        reader.field_keys={}
        reader.add(pr.Line('a','page','בקשה 51/2033 מתאריך 22/4/2033.'))
        reader.add(pr.Line('b','page','בקשה 71/2033 עדיין ממתינה.',document_only=True))
        self.assertEqual(dict(reader.by_reference),{'51/2033':[0]})

    def test_a_long_field_does_not_require_rewriting_a_short_price(self):
        detail='הכניסה דרך השער הצפוני של האולם. '*7
        price=pr.Line('b','page','מחיר הכניסה למבוגר 38 ₪.')
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'a':dict(title='ניווט'),'b':dict(title='מחירון')})),title=lambda r:r.doc)
        def model(prompt,data,shape,maximum,*args,**kw):
            if 'proposals' not in data:
                self.assertEqual(set(shape['properties']['findings']['items']['properties']),{'field'})
                self.assertLessEqual(maximum,96)
                return dict(findings=[dict(field='E2')],gap='none')
            self.assertEqual(data['fields'][0][-1],price.text)
            return dict(checks=['answer'],gap='none')
        result=read('מה מחיר הכניסה?', [pr.Line('a','page',detail),price],provider,model,None,False)
        self.assertEqual(result,([(price,price.text)],''))

    def test_literal_sentence_needs_the_full_field_in_a_successful_check(self):
        first='בבית התרבות העירוני מוצעות סדנאות פתוחות למשפחות מאזור העמק, בבניין הראשי מול השוק. '
        quote='מחיר הסדנה לצילום למבוגר הוא 38 שקלים.'
        tail=' הרישום נעשה באמצעות הטופס המצורף לפני מועד הפתיחה.'
        q='מה מחיר הסדנה לצילום?'
        row=pr.Line('a','page',first+quote+tail)
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'a':dict(title='סדנאות')})),title=lambda r:'סדנאות')
        for choice,expected in [('answer',quote),('source',row.text),('omit',None),('timeout',None)]:
            def model(prompt,data,*a,**kw):
                if 'proposals' not in data:
                    return dict(findings=[dict(field='E1')],gap='none')
                self.assertEqual(data['fields'][0][-1],row.text)
                self.assertEqual(data['proposals'],[quote])
                if choice=='timeout':
                    raise TimeoutError()
                return dict(checks=[choice],gap='none')
            result=read(q,[row],provider,model,None,True)
            self.assertEqual(result,([(row,expected)],'') if expected else None)
        from source_reader import answer_span
        for suffix in [' כפוף להרשמה מראש.', ' ההנחה היא 25%.', ' מחיר הסדנה לצילום כולל ביטוח.']:
            r=pr.Line('a','page',row.text+suffix)
            self.assertEqual(answer_span(q,r),r.text)

    def test_missing_period_requires_matching_subject_and_its_own_verdict(self):
        query='בכמה השתנה מספר המבקרים במוזיאון בין מרץ 2033 לאפריל 2033?'
        rows=[pr.Line('d','sheet',s)for s in ['מספר המבקרים במוזיאון מרץ 2033 · 114',
            'מספר המבקרים באצטדיון אפריל 2033 · 12','מספר המבקרים במוזיאון אפריל 2033 · 185']]
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'d':dict(title='דוח')})),title=lambda r:'דוח')
        for action in ('source','omit','answer'):
            def model(prompt,data,*a,**kw):
                if 'proposals' not in data:
                    return dict(findings=[dict(field='E1')],gap='missing_value')
                self.assertEqual(data['roles'],['fact','candidate'])
                self.assertEqual(data['proposals'],[rows[0].text,rows[2].text])
                return dict(checks=['answer',action],gap='none' if action=='source' else 'missing_value')
            facts,gap=read(query,rows,provider,model,None,True)
            self.assertEqual([r for r,t in facts],rows[::2] if action=='source' else rows[:1])
            self.assertEqual(gap,'' if action=='source' else 'missing_value')

    def test_expired_check_cannot_authorize_a_literal_substring_that_drops_negation(self):
        r=pr.Line('d','page','לא ניתן להיכנס לאחר סגירת הקופה.')
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'d':dict(title='מוזיאון')})),title=lambda r:'מוזיאון')
        def model(prompt,data,*args,**kw):
            if 'proposals' in data:
                raise TimeoutError()
            return dict(findings=[dict(field='E1',answer=r.text.split(' ',1)[1])],gap='none')
        self.assertIsNone(read('ניתן להיכנס אחרי הסגירה?',[r],provider,model,None,True))

    def test_an_opaque_selection_is_bound_before_a_short_checker_timeout(self):
        row=pr.Line('doc','page','הרישום נסגר ב-4/8/2030 בשעה 11:30.')
        pub=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'doc':dict(title='תחרות')})),title=lambda r:'תחרות')
        def verdict(prompt,packet,schema,*args,**kw):
            if 'proposals' in packet:
                raise TimeoutError()
            self.assertEqual(schema['properties']['findings']['items']['required'],['field'])
            return dict(findings=[selection],gap='none')
        selection={'field':'E1'}
        self.assertEqual(read('מתי נסגר הרישום?',[row],pub,verdict,None,True),([(row,row.text)],''))
        selection={'field':'E1','role':'fact','answer':'אפשר להירשם אחרי השעה 11:30.'}
        self.assertIsNone(read('האם אוכל להירשם אחרי הסגירה?',[row],pub,verdict,None,True))

    def test_a_conditional_approval_must_not_be_rewritten_as_final(self):
        r=pr.Line('source','decision','אושרה הקמת מרכז בכפוף לאישור התקציב.')
        self.assertFalse(consistent('אושרה הקמת מרכז.',r))
        self.assertTrue(consistent('הקמת המרכז אושרה בכפוף לאישור התקציב.',r))

    def test_secondary_publication_needs_a_separate_positive_check(self):
        rows=[pr.Line('x','page','אגרת ביקור היא 32 ₪.'),pr.Line('y','page','אגרת ביקור היא 18 ₪.')]
        pub=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={r.doc:dict(title='מחירון '+r.doc)for r in rows})),title=lambda r:'מחירון '+r.doc)
        for choice in ('source','omit','answer'):
            def respond(prompt,data,schema,*args,**kwargs):
                if 'proposals' not in data:
                    return dict(findings=[dict(field='E1')],gap='none')
                self.assertEqual(data['roles'],['fact','candidate'])
                return dict(checks=['answer',choice],gap='none')
            result=read('אגרות ביקור?',rows,pub,respond,None,False,named={'x','y'})
            self.assertEqual([r for r,_ in result[0]],rows if choice=='source' else rows[:1])
            self.assertEqual(result[1],'' if choice=='source' else 'missing_value')

    def test_identical_prices_require_distinct_proof_on_both_sides(self):
        titles={'road':'כביש החוף הצפוני','pass':'מעבר הנחל הדרומי'}
        rows=[pr.Line(d,'page','אגרת המעבר היא 16 ₪.') for d in titles]
        pub=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={d:dict(title=t)for d,t in titles.items()})),title=lambda r:titles[r.doc])
        query='מה אגרת המעבר בכביש החוף הצפוני ובמעבר הנחל הדרומי?'
        def chat(prompt,data,*args,**kwargs):
            if 'proposals' not in data:
                self.assertCountEqual(data['separate_publications'],[['D1'],['D2']])
                return dict(findings=[dict(field='E1')],gap='none')
            self.assertEqual(data['roles'],['fact','candidate'])
            self.assertEqual([p[1]for p in data['fields']],list(titles.values()))
            return dict(checks=['answer','source'],gap='none')
        selected,gap=read(query,rows,pub,chat,None,False,named=set(titles))
        self.assertEqual([r.doc for r,_ in selected],list(titles))
        self.assertEqual(gap,'')

    def test_complete_named_pair_preserves_both_values_before_nearby_reports(self):
        from source_reader import PublicationNames,Question
        names={'a':'טיולי שביל הכפר','b':'טיולי גבעות העמק','c':'טיולים ישנים'}
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(scope=set(),title=lambda r:names[r.doc])
        reader.names=PublicationNames(names.items(),set())
        reader.posts=reader.literal={}
        reader.rows=[pr.Line(k,'page',t)for k,t in names.items()]
        def candidates(q,opened):
            q.named=reader.names.find(q.text)
            for h in reader.rows:
                if h.doc=='c':
                    yield ('c',1),[(pr.Line('c','page','טיולי שביל הכפר טיולי גבעות העמק 99 ₪'),.99)]
                else:
                    yield (h.doc,1),[(h,.95),(pr.Line(h.doc,'page','תשלום 12 ₪'),.56)]
        reader.candidates=candidates
        q=Question('כמה משלמים על טיולי שביל הכפר ועל טיולי גבעות העמק?',reader)
        packet=reader.packet(q,[])
        self.assertEqual({r.doc for r in packet},{'a','b'})
        self.assertEqual([r.doc for r in packet if '12' in r.text],['a','b'])

    def test_tied_or_contradictory_publication_is_never_reserved(self):
        from source_reader import PublicationNames
        names=PublicationNames([('a','תחנת נחל זית'),('b','תחנת נחל הרים'),
             ('c','שיוך רחובות המזרח 2031'),('d','Harbor admission fees'),
             ('e','דוח חוף העיר'),('f','דוח חוף העיר')],set())
        self.assertEqual(set(names.find('מה דמי הכניסה לתחנת נחל זית ולתחנת נחל הרים?')),{'a','b'})
        self.assertEqual(set(names.find('Where do we pay the Harbor admission fees?')),{'d'})
        for text in ['האם הופיע בדוח חוף העיר?', 'שינוי בשנת 2032 ביחס לשיוך רחובות המזרח',
                     'מה המחיר בתחנת נחל?','2031','מועד אחרון בירושלים']:
            self.assertFalse(names.find(text),text)

    def test_publication_selection_protects_separate_evidence_and_does_not_bypass_ids(self):
        from source_reader import Question,PublicationNames
        reports={'a':'מחירי גן העמק','b':'מחירי גן המטע'}
        titles={**reports,**{'other'+str(i):'לוח תעריפים' for i in range(8)}}
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(scope=set(),title=lambda row:titles[row.doc])
        reader.posts=reader.literal={}
        docs=[pr.Line(k,'registry','תשלום = '+str(n+2)+' ₪') for n,k in enumerate(reports)]
        other=[pr.Line(k,'record','הפרש מחירי גן העמק גן המטע '+str(i)+' ₪') for i,k in enumerate(titles) if k not in reports]
        reader.rows=other+docs
        names=PublicationNames(titles.items(),set())
        def candidates(q,opened):
            q.named=names.find(q.text)
            for r in reader.rows:
                yield (r.doc,1),[(r,.89 if r in other else .5)]
        reader.candidates=candidates
        s='מה ההפרש בין מחירי גן העמק ומחירי גן המטע?'
        result=reader.packet(Question(s,reader),[])
        self.assertEqual({r.doc for r in result[:2]},set(reports))
        self.assertEqual(reader.packet(Question('במסמך 432/2040 '+s,reader),[]),[])
        import evidence_selection as es
        q=Question(s,reader)
        capture={}
        token=es.trace.set(capture)
        try:
            self.assertEqual(reader.packet(q,[]),result)
        finally:
            es.trace.reset(token)
        self.assertEqual(q.text,s)
        self.assertEqual(len(q.facets()),2)
        self.assertTrue(all('ההפרש'in facet and ('המטע'in facet)!=('העמק'in facet) for facet in q.facets()))
        trace,=capture['publication_search']
        self.assertEqual(set(trace['candidates']),{(d,1)for d in titles})
        self.assertEqual({d for d,_ in trace['packed'][:2]},set(reports))
        self.assertNotIn('packets',capture)

    def test_known_gap_in_a_named_publication_survives_city_response(self):
        import os
        import local_answers as api
        import source_reader
        engine=SimpleNamespace(strict_selection=True,city='town',context=None)
        def retrieve(q,city,*,full=False,select_sources=None):
            if not full:
                return [dict(title='unrelated browsing suggestion')],[]
            self.assertTrue(full)
            self.assertEqual(select_sources.public(provider),[])
            return [],[]
        def refuse(q,sel,chat,keep,feedback,preferred,guard):
            feedback['reason']=reason
            return []
        engine.reader=SimpleNamespace(answer=refuse)
        provider=SimpleNamespace(index=engine)
        env={'MUNICIPAL_RESEARCH_INDEX':'local','MUNICIPAL_REVIEWED_ENRICHMENT':'local'}
        for reason in source_reader.GAPS:
            with self.subTest(reason=reason),patch.dict(os.environ,env,clear=True),patch.object(
                  api.search_index.corpus_api,'catalog',return_value=SimpleNamespace(research=engine)),patch.object(
                  api.search_index,'retrieve',side_effect=retrieve) as calls:
                result=api.ask_from_passages('האם נמסר מועד במסמך 25/2040?', 'town', 'Town', None, None, scope='city')
                self.assertEqual(result['status'],'insufficient_evidence')
                self.assertEqual(result.get('reason'),reason)
                self.assertFalse(result['statements'] or result['results'])
                calls.assert_called_once()

    def test_large_pdf_does_not_suppress_an_already_loaded_record(self):
        reader=Reader.__new__(Reader)
        reader.index=SimpleNamespace(catalog=SimpleNamespace(rows={
            'report':dict(media_type='application/pdf',retrieval_status='admitted'),
            'register':dict(media_type='text/plain',retrieval_status='admitted')}))
        reader.semantic=SimpleNamespace(by_page={})
        reader.public=SimpleNamespace(reviews={})
        reader.exceptions=set()
        row=pr.Line('register','registry','Services = transportation')
        reader.rows=[row]
        reader.pages={('register',1):[0]}
        with patch('answer_deadline.remaining',return_value=7.9),patch('source_reader.page_rows') as physical:
            result=list(reader.candidates(SimpleNamespace(text='services'),[('report',1),('register',1)]))
        self.assertEqual(result,[(('register',1),[(row,0.)])])
        physical.assert_not_called()

    def test_one_verified_line_can_supply_both_prices(self):
        from answer_arithmetic import calculate
        row=pr.Line('a','page','כניסה לילד 25 ₪ ולמבוגר 42 ₪.')
        public=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
          rows={'a':dict(title='כרטיסים')})),title=lambda r:'כרטיסים')
        def chat(prompt,payload,schema,*args,**kw):
            if 'proposals' not in payload:
                self.assertIn('operation',schema['required'])
                return dict(operation='gap',gap='none',findings=[dict(field='E1',role='fact',answer=row.text)])
            self.assertIn('operation',schema['properties'])
            return dict(checks=['answer'],gap='none',operation='gap',values=['42','25'])
        ops=[]
        chosen,_=read('מה ההפרש בין שני המחירים?',[row],public,chat,None,True,operations=ops)
        self.assertEqual(chosen,[(row,row.text)])
        self.assertIn('17',calculate(ops,row.text)[0]['formula'])
        self.assertFalse(calculate(ops,'כניסה לילד 25 ₪ בלבד.'))

    def test_export_names_can_locate_but_never_replace_a_signed_field(self):
        import archive_pages as ap
        import sqlite3
        from contextlib import closing
        from tempfile import TemporaryDirectory
        from pathlib import Path
        sig={'corpus.sqlite3':'town','official-sources.zip':'publication'}
        with TemporaryDirectory() as directory:
            record=dict(sha256='verified',media_type='text/html',retrieval_status='active')
            catalog=SimpleNamespace(rows={'html':record},cache=Path(directory)/'cache')
            idx=SimpleNamespace(catalog=catalog,web=SimpleNamespace(hidden=set()),settings=dict(signature=sig))
            path=ap.destination(catalog,sig)
            with closing(sqlite3.connect(path)) as db,db:
                db.executescript("""CREATE TABLE files(doc TEXT PRIMARY KEY, sha TEXT, pages INTEGER);
                    CREATE TABLE pages(doc TEXT, number INTEGER, kind TEXT, words INTEGER);
                    CREATE TABLE metadata(binding TEXT);
                    CREATE VIRTUAL TABLE lookup USING fts5(title,body,variants);""")
                db.execute("INSERT INTO files VALUES('html','verified',1)")
                db.execute('INSERT INTO metadata VALUES(?)',(ap.key(sig),))
                ap.add_keys(db,'html',1,'navigation','port administration','harbor transit routes')
            terms=['harbor','transit']
            self.assertEqual(ap.locate(idx,terms,publications=True),[('html',1,'navigation')])
            self.assertFalse(ap.locate(idx,terms))
            idx.web.hidden.add('html')
            self.assertFalse(ap.locate(idx,terms,publications=True))
            idx.web.hidden.clear()
            record['sha256']='changed'
            self.assertFalse(ap.locate(idx,terms,publications=True))

    def test_typo_lookup_only_supplies_unique_alpha_candidates(self):
        from source_reader import correction,spellings,Question
        from collections import defaultdict
        table=defaultdict(set)
        def include(value):
            for variant in spellings(value):
                table[variant].add(value)
        include('מתנדבים')
        include('123456')
        self.assertEqual(correction('מנתדבים',table),'מתנדבים')
        self.assertEqual(correction('מתנדים',table),'מתנדבים')
        self.assertEqual(correction('מתנדכים',table),'מתנדבים')
        self.assertIsNone(correction('123465',table))
        self.assertIsNone(correction('מתנבדימ',table))
        query='מה תאריך ההכשרה של מנתדבים?'
        reader=SimpleNamespace(literal={'מתנדבים':{0}},posts={},rows=[0],
                               spellings=table,public=SimpleNamespace(scope=set()))
        q=Question(query,reader)
        self.assertEqual(q.text,query)
        self.assertEqual(q.approximate,{'מנתדבים':'מתנדבים'})
        self.assertIn('מנתדבים',q.features('למתנדבים נדרשת הכשרה')[0])
        include('מתנדגים')
        self.assertIsNone(correction('מתנדכים',table))

    def test_native_terms_exclude_unavailable_pages_and_wrong_editions(self):
        import archive_pages as ap
        import sqlite3
        from contextlib import closing
        from tempfile import TemporaryDirectory
        from pathlib import Path
        sig={'corpus.sqlite3':'city','official-sources.zip':'public'}
        with TemporaryDirectory() as directory:
            meta=dict(sha256='ok',media_type='application/pdf',retrieval_status='active')
            docs={d:dict(meta)for d in ['pdf','hidden','sealed','stale','exception','other']}
            docs['sealed']['retrieval_status']='sealed_version'
            docs['other']['media_type']='text/html'
            catalog=SimpleNamespace(rows=docs,cache=Path(directory)/'cache')
            index=SimpleNamespace(catalog=catalog,web=SimpleNamespace(hidden={'hidden'}),settings=dict(signature=sig))
            path=ap.destination(catalog,sig)
            with closing(sqlite3.connect(path)) as db,db:
                db.executescript("""CREATE TABLE files(doc TEXT PRIMARY KEY, sha TEXT, pages INTEGER);
                    CREATE TABLE pages(doc TEXT, number INTEGER, kind TEXT, words INTEGER);
                    CREATE TABLE metadata(binding TEXT);
                    CREATE VIRTUAL TABLE lookup USING fts5(title,body,variants);""")
                db.execute('INSERT INTO metadata VALUES(?)',(ap.key(sig),))
                for d in docs:
                    db.execute('INSERT INTO files VALUES(?,?,?)',(d,'old' if d=='stale' else 'ok',12))
                    if d!='pdf':
                        ap.add_keys(db,d,1,'native','navigation','unavailable')
                for n in range(1,10):
                    ap.add_keys(db,'pdf',n,'native','caption','pedestrians pedestrians'+(' מתנדבים' if n==3 else ''))
                ap.add_keys(db,'pdf',10,'native','','restricted')
                ap.add_keys(db,'pdf',11,'withheld','','clipped')
                ap.add_keys(db,'pdf',13,'native','','invalid')
            total,counts,rare=ap.native_terms(index,{'exception'},{('pdf',10)})
            self.assertEqual(total,9)
            self.assertEqual(counts,{'pedestrians':9,'מתנדבים':1})
            self.assertEqual(rare,{'מתנדבים':[('pdf',3)]})
            with closing(sqlite3.connect(path)) as db,db:
                db.execute("UPDATE metadata SET binding='wrong'")
            self.assertEqual(ap.native_terms(index,set(),{}),(0,{},{}))

    def test_recognized_pdf_term_is_not_corrected_to_an_unrelated_public_word(self):
        from source_reader import Question,spellings
        from collections import defaultdict
        spelling=defaultdict(set)
        for t in spellings('מעברים'):
            spelling[t].add('מעברים')
        reader=SimpleNamespace(literal={},posts={},rows=[1],spellings=spelling,
            public=SimpleNamespace(scope=set()))
        self.assertEqual(Question('מעבדים',reader).approximate,{'מעבדים':'מעברים'})
        reader.native_terms=(100,{'מעבדים':1},{'מעבדים':[('minutes',2)]})
        q=Question('מעבדים',reader)
        self.assertEqual(q.approximate,{})
        self.assertEqual(set(q.rare_pages),{('minutes',2)})
        self.assertIn('מעבדים',q.distinct)
        for t in spellings('מעבדים'):
            spelling[t].add('מעבדים')
        q=Question('מעבדדים',reader)
        self.assertEqual(q.approximate,{'מעבדדים':'מעבדים'})
        self.assertEqual(set(q.rare_pages),{('minutes',2)})
        self.assertEqual(q.text,'מעבדדים')

    def test_omitted_second_source_needs_separate_audit_and_own_reference(self):
        rows=[pr.Line('a','page','אגרת רישום בתיק 16/2032 היא 100 ש״ח.'),
              pr.Line('b','page','אגרת רישום בתיק 17/2032 היא 150 ש״ח.'),
              pr.Line('c','page','אגרת רישום בתיק 18/2032 היא 200 ש״ח.')]
        pub=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={r.doc:dict(title='פרסום')for r in rows})),title=lambda r:'פרסום')
        question='מה אגרת הרישום בתיקים 16/2032 ו-18/2032?'
        for second in ('source','omit','answer'):
            def chat(prompt,packet,*a,**kw):
                if 'proposals' not in packet:
                    return dict(gap='missing_value',findings=[dict(field='E1',role='fact',answer=rows[0].text)])
                self.assertEqual(packet['roles'],['fact','candidate'])
                self.assertEqual(packet['proposals'],[rows[0].text,rows[2].text])
                return dict(checks=['answer',second],gap='none' if second=='source' else 'missing_value')
            chosen,gap=read(question,rows,pub,chat,None,False)
            self.assertEqual([r for r,t in chosen], [rows[0],rows[2]] if second=='source' else [rows[0]])
            self.assertEqual(gap,'' if second=='source' else 'missing_value')

    def test_compared_months_retain_their_own_year(self):
        from source_passages import query_months
        for value in ('ממרץ 2030 ועד אוגוסט 2031','במרץ 2030 ובאוגוסט 2031',
                      'March 2030 and August 2031', '2020-8/2022 ב-14.03.2030 ובאוגוסט 2031',
                      'March 2030 and 2031-08-05', 'תיק 714-5/2003 מרץ 2030 מול 12/08/2031'):
            with self.subTest(value=value):
                self.assertEqual(query_months(value),{(2030,3),(2031,8)})
        self.assertEqual(query_months('מרץ ואפריל 2031'),{(2031,3),(2031,4)})
        self.assertEqual(query_months('July 2033 and 2034'),{(2033,7),(2034,7)})
        self.assertEqual(query_months('מכרז 37/2034 בנושא יריד מאי'),set())
        self.assertEqual(query_months('1.02.31 לעומת 3/04/32'),{(2031,2),(2032,4)})
        self.assertEqual(query_months('תיק 220-3172023 תקרת המחיר 4,100'),set())

    def test_both_requested_periods_survive_a_crowded_page(self):
        from source_reader import Question
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(scope=set(),title=lambda r:'דיווח חודשי')
        reader.posts=reader.literal={}
        reader.rows=[pr.Line('x','registry',f'הכנסות · מרץ 2030 · קופה {i} · 120 ₪')for i in range(30)]
        early=reader.rows[0]
        late=pr.Line('x','registry','הכנסות · אוגוסט 2031 · מכירה 44 ₪')
        records=[(r,.98) for r in reader.rows]+[(late,.3)]
        reader.candidates=lambda q,opened:[(('x',1),records)]
        q=Question('מה ההכנסות במרץ 2030 ובאוגוסט 2031?',reader)
        result=reader.packet(q,[('x',1)])
        self.assertIn(early,result)
        self.assertIn(late,result)
        self.assertLess(len(result),len(records))
        question='כמה משלמים במכרזים 14/2032 ו-40/2032 בתאריך 15/1/2033?'
        q=Question(question,reader)
        self.assertEqual(q.periods,{(2033,1)})
        self.assertEqual([references(f)for f in q.facets()],[{'14/2032'},{'40/2032'}])
        self.assertTrue(all('משלמים' in f for f in q.facets()))
        self.assertEqual(q.text,question)

    def test_unselected_literal_requires_matching_scope_and_positive_audit(self):
        row=pr.Line('exhibit','page','בחוזה 91/2035 המחיר 870 ₪ למשתתף.')
        wrong=pr.Line('exhibit','page','בחוזה 10/2035 המחיר 920 ₪ למשתתף.')
        publ=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'exhibit':dict(title='הצעות מחיר')})),title=lambda r:'הצעות מחיר')
        def attempt(gap,decision):
            calls=[]
            def chat(prompt,packet,schema,*a,**kw):
                calls.append(packet)
                if 'proposals' not in packet:
                    return dict(findings=[],gap=gap)
                self.assertEqual(packet['roles'],['candidate'])
                self.assertEqual(packet['proposals'],[row.text])
                self.assertNotIn('920',str(packet))
                self.assertEqual(schema['properties']['checks']['items']['enum'],['source','omit'])
                if decision=='timeout':
                    raise TimeoutError
                return dict(checks=[decision],gap='none' if decision=='source' else gap)
            result=read('מה המחיר בחוזה 91/2035?', [wrong,row],publ,chat,None,True)
            return len(calls),result
        self.assertEqual(attempt('missing_value','source'),(2,([(row,row.text)],'')))
        for check in ['omit','answer','timeout']:
            self.assertEqual(attempt('missing_value',check),(2,([],'missing_value')))
        for gap in ('private','live','conflict','which_item','which_period','unrelated_sources','missing_date'):
            self.assertEqual(attempt(gap,'source'),(1,([],gap)))

    def test_subqueries_never_replace_the_question_or_expand_the_viewer(self):
        from source_reader import clauses
        first='מה הביקוש להרחבת מסילות'
        second='ומה התקציב לתחזוקת גנים'
        query=first+', '+second+'?'
        self.assertEqual(clauses(query),[first,second])
        self.assertEqual(clauses('Was the 102-9/2031 contract worth 12,000 on 15/7/2031?'),[])
        self.assertEqual(clauses('מתי ייפתח התיאטרון ואיפה?'),[])
        self.assertEqual(clauses('מה נאמר על הצגות ותחנות אוטובוס?'),[])
        from unittest.mock import Mock
        reader=Reader.__new__(Reader)
        idx=reader.index=SimpleNamespace(
            catalog=SimpleNamespace(rows={'chosen':dict(media_type='text/html',retrieval_status='active')}),
            embed_many=Mock(return_value=[0,1,2]))
        reader.semantic=SimpleNamespace(by_page={},items=[1],
            field_scores=Mock(side_effect=[{1:.6},{5:.8},{18:.9}]))
        reader.public=SimpleNamespace(reviews={})
        reader.exceptions=set()
        reader.rows=[pr.Line('chosen','page',str(i))for i in range(20)]
        reader.pages={('chosen',1):list(range(20))}
        q=SimpleNamespace(text=query)
        found=list(reader.candidates(q,[('chosen',1)]))
        self.assertEqual(len(found),1)
        idx.embed_many.assert_called_once_with([query,first,second])
        self.assertEqual(q.text,query)
        self.assertAlmostEqual(found[0][1][1][1],.6)
        self.assertAlmostEqual(found[0][1][5][1],.8*.95)
        self.assertAlmostEqual(found[0][1][18][1],.9*.95)

    def test_printed_row_vectors_are_separate_and_require_rebinding(self):
        import archive_pages as ap
        from tempfile import TemporaryDirectory
        from pathlib import Path
        first=pr.Line('p','pdf','A public loading dock.',page=2)
        second=pr.Line('p','pdf','Tuesday morning delivery.',page=2)
        catalog=SimpleNamespace(rows={'p':dict(media_type='application/pdf',retrieval_status='admitted'),
                                      'other':{},'hidden':{}})
        public=SimpleNamespace(reviews={})
        calls=[]
        idx=SimpleNamespace(catalog=catalog,settings=dict(encoder='e',
            signature={'corpus.sqlite3':'one','official-sources.zip':'two'}),
            web=SimpleNamespace(hidden={'hidden'}),matrix=np.empty((0,2)),
            embed=lambda text:calls.append(text) or np.array([1.,0.]))
        reader=idx.reader=Reader.__new__(Reader)
        reader.public=public
        reader.exceptions=set()
        reader.pages={}
        reader.index=idx
        with patch('source_reader.page_rows',return_value=[first,second,second]) as original:
            self.assertEqual(list(ap.passage_inputs(idx,'hidden',1)),[])
            public.reviews['p',2]=True
            self.assertEqual(list(ap.passage_inputs(idx,'p',2)),[])
            public.reviews.clear()
            originals=list(ap.passage_inputs(idx,'p',2))
            self.assertEqual([t for k,t in originals],[first.text,second.text])
            original.assert_called_once_with(idx,'p',2)
        with TemporaryDirectory() as tmp:
            catalog.cache=Path(tmp)/'cache'
            keys=[('p',2,'native','doc'),originals[0][0],('other',1,'passage','a'),
                  ('hidden',1,'passage','b'),originals[1][0]]
            path=ap.destination(catalog,idx.settings['signature']).with_suffix('.npz')
            np.savez(path,items=json.dumps(keys),encoder='e',binding=ap.key(idx.settings['signature']),
                     vectors=np.array([[.1,0],[.22,0],[.98,0],[1,0],[.72,0]]))
            store=reader.semantic=ap.SemanticPages(idx)
        self.assertEqual(store.matrix.shape,(1,2))
        vec=np.array([1.,0.])
        self.assertEqual(list(store.passage_scores(vec,[],scoped=False)),[('other',1),('p',2)])
        self.assertEqual(list(store.passage_scores(vec,[('p',2)],scoped=True)),[('p',2)])
        self.assertEqual(list(store.passage_scores(vec,[('p',2)],scoped=True,subjects={'other'})),[('p',2)])
        self.assertEqual(list(store.passage_scores(vec,[],scoped=False,limit=0,subjects={'p','hidden'})),[('p',2)])
        self.assertFalse(store.passage_scores(vec,[('hidden',1)],scoped=True))
        q=SimpleNamespace(text='schedule')
        corrected=pr.Line('p','pdf','Thursday morning delivery.',page=2)
        with patch('source_reader.page_rows',return_value=[first,corrected]):
            loc,rows=next(reader.candidates(q,[('p',2)]))
        self.assertEqual(loc,('p',2))
        self.assertAlmostEqual(rows[0][1],.22)
        self.assertEqual(rows[1],(corrected,0.))
        self.assertEqual(calls,['schedule'])

    def test_repeated_captions_keep_their_scope_but_do_not_crowd_out_city_evidence(self):
        import archive_pages as ap
        from tempfile import TemporaryDirectory
        from pathlib import Path
        header=ap.passage_key('Council session')
        fact=ap.passage_key('Youth transit charge cancelled')
        signature={'corpus.sqlite3':'city','official-sources.zip':'docs'}
        with TemporaryDirectory() as folder:
            catalog=SimpleNamespace(cache=Path(folder)/'cache')
            index=SimpleNamespace(catalog=catalog,settings=dict(encoder='fixture',signature=signature),
                                  matrix=np.empty((0,2)))
            keys=[('minutes'+str(i),1,'passage',header) for i in range(10)]+[('fare',3,'passage',fact)]
            np.savez(ap.destination(catalog,signature).with_suffix('.npz'),
                     binding=ap.key(signature),encoder='fixture',items=json.dumps(keys),
                     vectors=np.array([[.86,0]]*10+[[.8,0]]))
            store=ap.SemanticPages(index)
        vec=np.array([1,0])
        ranked=store.passage_scores(vec,[],scoped=False)
        self.assertEqual(list(ranked),[('fare',3),('minutes0',1)])
        inside=store.passage_scores(vec,[('minutes7',1)],scoped=True)
        self.assertEqual(list(inside),[('minutes7',1)])
        self.assertAlmostEqual(inside[('minutes7',1)][header],.86)
        self.assertEqual(len(store.items),0)
        self.assertFalse(store.by_field)

    def test_units_and_decimal_precision_are_bound_to_their_own_number(self):
        entry=pr.Line('x','page','25 משתתפים שילמו 300 שקלים. למארגנים הוקצו 3 מיליון ₪.')
        self.assertTrue(consistent('המשתתפים שילמו 300 ₪.',entry))
        self.assertTrue(consistent('הוקצו 3 מיליון שקלים.',entry))
        self.assertFalse(consistent('המשתתפים שילמו 25 ₪.',entry))
        self.assertFalse(consistent('הוקצו 3 שקלים.',entry))
        grant=pr.Line('x','registry','סכום העברה 1020.00 · פיתוח 25.50 מיליון · שינוי −4 %')
        self.assertTrue(consistent('סכום העברה 1,020',grant))
        self.assertTrue(consistent('פיתוח 25.5 מיליון',grant))
        self.assertTrue(consistent('שינוי -4%',grant))
        for s in ['פיתוח 25.5 אלף','פיתוח 25.5','שינוי 4%','שינוי -4','סכום העברה 102.00']:
            self.assertFalse(consistent(s,grant),s)

    def test_money_cannot_move_between_labels_in_the_same_source(self):
        for sep in [' · ',' | ','; ','. ']:
            r=pr.Line('doc','registry','הכנסה שנתית 1,032 ₪'+sep+'הוצאה שנתית 952 שקלים')
            self.assertTrue(consistent('הכנסה שנתית 1032 שקלים',r))
            self.assertFalse(consistent('הוצאה שנתית 1,032 ₪',r))
            self.assertFalse(consistent('הכנסה שנתית 952 ₪',r))
            self.assertFalse(consistent('הכנסה מחנויות למזון ולביגוד',r))
        r=pr.Line('doc','page','מועד הרישום 5/2/2032. טיול הפתיחה 25/2/2032.')
        self.assertTrue(consistent('טיול הפתיחה 25.02.2032',r))
        self.assertFalse(consistent('מועד הרישום 25.02.2032',r))

    def test_compact_reading_keeps_original_in_check_without_repeating_it(self):
        sentence='הצגת ילדים ביום רביעי באולם הספורט, מחיר לכרטיס בודד 18 שקלים. '
        row=pr.Line('doc','page',sentence+sentence.strip())
        pub=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'doc':dict(title='לוח הופעות')})),title=lambda r:'לוח הופעות')
        def model(instruction,packet,schema,*a,**kw):
            if 'proposals' not in packet:
                choices=schema['properties']['findings']['items']['properties']
                self.assertEqual(set(choices),{'field'})
                return dict(gap='none',findings=[dict(field='E1')])
            self.assertEqual(packet['proposals'],[None])
            self.assertEqual(packet['fields'][0][-1],row.text)
            return dict(gap='none',checks=['answer'])
        self.assertEqual(read('מתי ההצגה?', [row],pub,model,None,True),([(row,row.text)],''))

    def test_excluding_a_private_field_preserves_other_form_labels(self):
        html='''<main><form><h2>פעילויות</h2>
           <label for="n">מסלול</label><input id="n" required>
           <label for="x">תעודת זהות</label><input id="x">
           <label for="t">מועד</label><input id="t" required></form></main>'''
        self.assertEqual(list(pr.form_fields(html)),['פעילויות · מסלול (חובה) · מועד (חובה)'])

    def test_form_ignores_invisible_sections_and_explicit_values(self):
        src='''<main><form><legend>Library</legend>
            <section aria-hidden="true"><label for="a">confidential</label><input id="a"></section>
            <section style="display: none"><label for="b">private</label><input id="b"></section>
            <label for="x">Permission</label><input id="x" type="HIDDEN">
            <label for="d">Duplicate</label><input id="d"><input id="d">
            <label for="v">Venue</label><textarea required id="v">unpublished</textarea>
            <template><label for="v">hidden caption</label></template></form></main>'''
        self.assertEqual(list(pr.form_fields(src)),['Library · Venue (חובה)'])
        many=''.join(f'<label for="field{i}">Publication number {i}</label><input id="field{i}">'
                     for i in range(40))
        groups=list(pr.form_fields(f'<main><form><h2>Exports</h2>{many}</form></main>'))
        self.assertTrue(all(g.startswith('Exports') and len(g)<=500 for g in groups))
        self.assertEqual(sum(t.count('Publication number') for t in groups),40)

    def test_authenticated_paragraphs_never_bridge_a_speaker_or_export_header(self):
        one='The land appraisal was postponed.'
        two='The separate maintenance request was approved.'
        stamp='a'*64
        version=dict(kind='publisher_text_excerpt',publisher_sha256=stamp)
        source=f'Cover.\n{stamp}\n\n{one}\n\n<< New Speaker >>\n\n{two}\n\nA confidential URL https://example.org.\n\nbroken tail'.encode()
        self.assertEqual(list(pr.original_paragraphs(source,version)),[one,two])
        self.assertEqual(list(pr.original_paragraphs(source+stamp.encode(),version)),[])
        self.assertEqual(list(pr.original_paragraphs(source,dict(version,publisher_sha256='b'*64))),[])

    def test_public_point_code_has_no_implied_municipality(self):
        row=dict(name='First and Second',code='00122',id=830,
                 geometry=dict(type='Point',coordinates=[32.03,34.82]))
        entry,=pr.public_tables('map',[row,dict(row,code='123456789')],'Westport')
        self.assertTrue(entry.document_only)
        self.assertEqual(json.loads(entry.quote),dict(name=row['name'],code='00122'))
        self.assertNotIn('Westport',entry.text)
        addr=dict(title='East College Westport',address='12 Hill Avenue',latitude=44,longitude=63)
        item,=pr.public_tables('places',[addr,dict(addr,title='East College Newtown')],'Westport')
        self.assertIn('12 Hill Avenue',item.text)
        self.assertNotIn('latitude',item.quote)

    def test_counts_come_from_an_unambiguous_station_and_add_up(self):
        base=dict(name='מרכז נמלים',Address='חוף',op='Company',count=7,cnt_fast=3,cnt_slow=4)
        def stations(*rows):
            return list(pr.public_tables('points',dict(total=400,residents=list(rows)),'נמלים'))
        station,=stations(base,base,dict(base,name='מקום אחר'),dict(base,name='חוף נמלים',count=4))
        self.assertEqual(json.loads(station.quote),base)
        self.assertNotIn('400',station.text)
        self.assertFalse(stations(base,dict(base,cnt_fast=2,cnt_slow=5)))
        self.assertFalse(stations(dict(base,cnt_fast=-1,cnt_slow=8)))

    def test_short_published_list_explains_missing_fields_and_preserves_original_route(self):
        from published_reading import PublishedReadings
        p=PublishedReadings.__new__(PublishedReadings)
        card='service-question:registration'
        p.cards={card:('פנאי',[('answer','','ההרשמה בחודש מאי.')],[])}
        p.tables={}
        def select(prompt,data,schema,*args,**opts):
            self.assertEqual(schema['properties']['fields']['items']['enum'],[1])
            return dict(intent='original',fields=[],gap='missing_place')
        scoped=dict(card=card,records=[])
        self.assertEqual(p.select('איפה נרשמים?',scoped,select,None),
                         dict(status='insufficient_evidence',reason='missing_place'))

        p.cards[card]=('פנאי',[('answer','','נרשמים במאי.'),('answer','','הפעילות מתחילה ביולי.')],[])
        def every(*args,**kwargs):
            return dict(intent='single',fields=[1,2],gap='none')
        both=p.select('מתי נפתחת ההרשמה ומתי מתחילה הפעילות?',scoped,every,None)
        self.assertEqual(both['reading']['indices'],[1,2])
        single=p.select('מתי נרשמים?',scoped,every,None)
        self.assertEqual(single['reading']['indices'],[1])
        p.cards[card]=('פנאי',[('answer','','ההרשמה בחודש מאי.')],[])
        self.assertIsNone(p.select('איפה נרשמים?',dict(scoped,links=[['d',2]]),select,None))

    def test_repeated_vote_requires_a_unique_local_subject(self):
        from decision_claims import unique_subject
        from decision_synthesis import normal
        action=normal('Approved with conditions.')
        def accepts(text,subject):
            return unique_subject(text,action,subject)
        lines='North Wharf.\nDecision: Approved with conditions.\nEast Library.\nDecision: Approved with conditions.'
        self.assertTrue(accepts(lines,'North Wharf lease'))
        self.assertTrue(accepts(lines,'Repairs to East Library'))
        self.assertFalse(accepts(lines,'Outdoor Market'))
        self.assertFalse(accepts(lines+' Outdoor Market','Outdoor Market'))
        self.assertFalse(accepts(lines.replace('East Library','North Wharf'),'North Wharf'))
        self.assertFalse(accepts('Outdoor Market '+('unrelated '*60)+lines,'Outdoor Market'))
        self.assertFalse(accepts(lines.replace('Decision:','Proposed:'),'North Wharf'))
        advice='North Wharf. Proposed: Approved with conditions.\nEast Library.\nDecision: Approved with conditions.'
        self.assertFalse(accepts(advice,'North Wharf'))
        self.assertTrue(accepts(advice,'East Library'))
        page='מעבר מוצל.\nהחלטה: הסכום אושר.\nכיכר צפונית.\nהחלטה: הסכום אושר.'
        self.assertTrue(unique_subject(page,normal('הסכום אושר.'),'תאורה · כיכר צפונית'))
        self.assertFalse(unique_subject(page,normal('הסכום אושר.'),'עבודות בגינה ציבורית'))

    def test_linked_explanations_only_route_to_active_originals(self):
        from archive_pages import SemanticPages
        search=SemanticPages.__new__(SemanticPages)
        catalog=SimpleNamespace(rows={'a':{},'b':{},'gone':{},'closed':{'retrieval_status':'sealed'}})
        search.index=SimpleNamespace(split=6,catalog=catalog,web=SimpleNamespace(hidden={'gone'}),
          matrix=np.array([[.9,0.],[.8,0.],[.7,0.],[.2,0.],[.5,0.],[.4,0.]]),
          links={0:[('gone',[3])],1:[('closed',[1])],2:[('a',[2])],
                 3:[('a',[4,6]),('b',[9,10])],4:[('a',[2])],5:[('a',[3])]})
        search.routing=np.array([3,3]),np.array([[.1,0.],[.97,0.]])
        x=np.array([1.,0.])
        self.assertEqual(list(search.linked_pages(x,2)),[('a',4),('b',9)])
        self.assertEqual(search.linked_pages(x)[('a',2)],.7)
        search.index.web.hidden.add('b')
        self.assertEqual(search.linked_pages(x),{('a',2):.7})
        self.assertEqual(search.index.matrix[3,0],.2)

    def test_motion_uses_its_own_pages_not_a_nearby_resolution(self):
        reader=Reader.__new__(Reader)
        named=pr.Line('p','decision','תיקון למימון קונסרבטוריון',page=2,quote='סכום אושר',fields=1)
        ctx=SimpleNamespace(decisions={1:({'id':'D1'},'p',[2,3],named.quote)})
        reader.index=SimpleNamespace(context=ctx)
        def offered(record,pages):
            hit=dict(focus=dict(record=record),pages=pages,ident='p',body=named.quote)
            ctx.claims=SimpleNamespace(bind=lambda *args:hit)
            return reader.bind_decisions('מימון',[named],[])
        self.assertEqual(offered('D2',[2,3]),([],{}))
        self.assertEqual(offered('D1',[2]),([],{}))
        self.assertEqual(offered('D1',[2,4]),([],{}))
        entries,proof=offered('D1',[3,2])
        self.assertEqual(entries,[named])
        self.assertEqual(proof[1]['pages'],[3,2])
        self.assertEqual(reader.bind_decisions('מימון',[named],[('p',2)]),([],{}))

    def test_administrative_columns_stay_attached_across_reordering(self):
        columns=['סוג פרסום','מספר בקשה','תאריך  פרסום\nsort','תאריך לידה','תיק בניין']
        a=['תכנית','31-8/2032','05/11/2032','01/04/1951','11/9']
        b=['הודעה','35-1/2033',None,'04/08/1977','11/9']
        for items in [[columns,a,b],[x[::-1] for x in (columns,a,b)]]:
            first,second=pr.public_tables('register',items,'')
            self.assertIn('תאריך פרסום = 05/11/2032',first.text)
            self.assertEqual(json.loads(first.quote)['תאריך  פרסום'],a[2])
            self.assertNotIn('1951',first.text+first.quote)
            self.assertNotIn('1977',second.text+second.quote)
            self.assertEqual(second.fields['empty'],('תאריך פרסום',))
            self.assertNotIn(a[2],second.text+second.quote)
        self.assertEqual(list(pr.public_tables('x',[columns+['תאריך פרסום'],a+[a[2]]],'')),[])

    def test_empty_and_zero_remain_different_after_projection(self):
        from source_reader import supplied
        base=dict(entity_name='מועצת גפן',entity_kind='municipality',
                  amount_approved=9102,year_requested=2030,support_title='קידום תרבות')
        empty,zero,omitted=pr.public_tables('city',[dict(base,amount_paid=None),
                                dict(base,amount_paid=0),base],'גפן')
        self.assertEqual(supplied(empty)['empty_columns'],('סכום ששולם',))
        self.assertIn('סכום ששולם = 0',supplied(zero))
        self.assertEqual(supplied(omitted),omitted.text)
        self.assertNotIn('סכום ששולם',omitted.text)

    def test_explicit_limit_is_not_overwritten_with_unrelated_columns(self):
        row=pr.Line('x','record','מרכז ספורט · כתובת שדרות הראשונים')
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
                    rows={'x':dict(title='מתקנים')})),title=lambda r:'מתקנים')
        line='בשורה המצוטטת לא מופיע גיל הכניסה למרכז.'
        for verdict in ['answer','source','omit','bad']:
            def model(prompt,data,*a,**kw):
                if 'roles' not in data:
                    return dict(gap='missing_terms',findings=[dict(field='E1',role='limit',answer=line)])
                self.assertEqual(data['roles'],['limit'])
                self.assertEqual(data['proposals'],[line])
                return dict(checks=[verdict],gap='none')
            facts,gap=read('מה גיל הכניסה?', [row],provider,model,None,True)
            self.assertEqual(facts,[(row,line)] if verdict=='answer' else [])
            self.assertEqual(gap,'missing_terms')
        self.assertFalse(consistent('גיל הכניסה הוא 55',row,limitation_for='גיל הכניסה 55?'))

    def test_shared_column_labels_do_not_make_unrelated_projects_relevant(self):
        from source_reader import matching_rows
        class Query:
            def features(self,text):
                return set(text.split()),0
        def item(i,title,year):
            row=pr.Line('r','registry',f'Project = {title} · Year = {year} · Cost = {12*i}')
            terms={'Year','Cost','2032','Music','Clubs','Sports','Fields'}
            return (1,i,row,terms&set(row.text.split()),set())
        rows=[item(1,'Music Clubs',2032),item(2,'Sports Fields',2032),
              item(3,'West',2032),item(4,'Music Clubs',2031)]
        self.assertEqual([v[1]for v in matching_rows(rows,Query())],[1,2,4])
        self.assertEqual(matching_rows(rows[:2],Query()),rows[:2])

    def test_keep_comparable_operands_and_recalculate_after_audit(self):
        rows=[pr.Line('a','page','אולם קטן מכיל 28 מושבים'),pr.Line('b','page','אולם גדול מכיל 77 מושבים')]
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
               rows={r.doc:dict(title=r.doc)for r in rows})),title=lambda r:r.doc)
        def model(prompt,data,schema,*a,**kw):
            if 'proposals' not in data:
                self.assertIn('operation',schema['required'])
                return dict(operation='gap',gap='none',findings=[dict(field='E1',role='fact',answer=rows[0].text),
                  dict(field='E2',role='fact',answer=rows[1].text),
                  dict(field='E1',role='fact',answer='ההפרש בין האולמות הוא 59 מושבים')])
            self.assertEqual(data['proposals'],[r.text for r in rows])
            self.assertEqual(schema['required'][:2],['operation','values'])
            return dict(gap='none',operation='gap',values=['28','77'],checks=['answer','answer'])
        ops=[]
        claims,gap=read('מה ההפרש במספר המושבים?',rows,provider,model,None,True,operations=ops)
        self.assertEqual(claims,[(r,r.text)for r in rows])
        self.assertEqual(ops,[dict(operation='gap',values=['28','77'])])
        self.assertEqual(gap,'')

    def test_non_latin_body_and_encoded_font_modifiers_are_distinct(self):
        from source_reader import words
        line='Культурный центр открывается в апреле.'
        self.assertEqual(list(paper_records.paragraphs([(18,line)])),[line])
        self.assertIn('культурный',words('מה נכתב על Культурный центр?'))
        for x in ('2345 · 19','\u02f1\u02f1\u02f1\u02e8','\ue070\ue071'):
            self.assertFalse(paper_records.printed_words(x))
        self.assertTrue(paper_records.printed_words('בית פתוח'))

    def test_only_the_actual_embedded_font_can_fill_a_missing_unicode_mapping(self):
        import pymupdf
        # Keep the original embedded character map, remove the PDF's text
        # mapping, and paint the quantity in a separate, ordinary font.
        with pymupdf.open() as pdf:
            page=pdf.new_page()
            page.insert_font(fontname='local',fontbuffer=pymupdf.Font('helv').buffer)
            page.insert_text((64,65),'West river',fontname='local')
            page.insert_text((182,65),'33')
            page.insert_text((64,95),'South 17')
            xref=page.get_fonts()[0][0]
            kind,ref=pdf.xref_get_key(xref,'ToUnicode')
            self.assertEqual(kind,'xref')
            pdf.update_stream(int(ref.split()[0]),b'/CIDInit /ProcSet findresource begin\n12 dict begin\n'
                b'begincmap\n/CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\n'
                b'endcodespacerange\nendcmap\nend\nend')
            raw=pdf.tobytes()
        with pymupdf.open(stream=raw,filetype='pdf') as src:
            page=src[0]
            self.assertTrue(all(c==65533 for c,g,o,r in page.get_texttrace()[0]['chars']))
            self.assertEqual([t for y,t in paper_records.lines(page)],['West river · 33','South 17'])
            with patch.object(paper_records,'font_characters',return_value={}):
                self.assertEqual([t for y,t in paper_records.lines(page)],['South 17'])

    def test_ambiguous_font_or_multiple_letters_per_glyph_are_never_guessed(self):
        from paper_records import font_characters
        first=(1,'ttf','Type0','ACDEFG+LongFont','F','Identity-H')
        other=(2,'ttf','Type0','VWXYZA+LongFont','G','Identity-H')
        page=SimpleNamespace(get_fonts=lambda:[first,other],parent=None)
        self.assertEqual(font_characters(page,'LongFont'),{})
        page.get_fonts=lambda:[first]
        page.parent=SimpleNamespace(extract_font=lambda xref:('','','',b'embedded'))
        glyphs={'ן':2,'ו':2,'ב':3,' ':4,'\xa0':4,'\xad':5,'-':5,'x':0}
        face=SimpleNamespace(valid_codepoints=lambda:map(ord,glyphs),
                             has_glyph=lambda cp,fallback:glyphs[chr(cp)] if not fallback else 1)
        with patch('paper_records.pymupdf.Font',return_value=face):
            self.assertEqual(font_characters(page,'LongFont'),{3:'ב',4:' ',5:'-'})
            self.assertEqual(font_characters(page,'OtherFont'),{})

    def test_hidden_pages_never_spend_dense_or_identifier_capacity(self):
        idx=SimpleNamespace(split=2,numbers={'123':{4,68,69},'333':{4,68}})
        scores=np.arange(70,dtype=float)
        scores[3:17]=float('-inf')
        dense=-np.arange(70,dtype=float)
        pool,matches,mask=admitted_pool(idx,dense,dense,scores,{'123','333'})
        self.assertEqual(matches,{68})
        self.assertEqual(set(pool),{2,*range(17,70)})
        self.assertFalse(mask[4])
        self.assertTrue(all(np.isfinite(scores[n])for n in pool))
        json.dumps([float(scores[n])for n in pool],allow_nan=False)

    def test_exclusion_before_top_k_preserves_stable_tie_order(self):
        idx=SimpleNamespace(split=1)
        dense=np.ones(100)
        scores=dense.copy()
        scores[1:41]=-np.inf
        pool,matches,_=admitted_pool(idx,dense,dense,scores,set())
        self.assertIsNone(matches)
        self.assertEqual(list(pool),list(range(41,89)))

    def test_spanning_labels_preserve_columns_and_blank_header(self):
        row=lambda *pairs: SimpleNamespace(cells=[(l,0,r,1) if r else None for l,r in pairs])
        parsed=[['Market charges','','','',''],['Area','West','','East',''],
                ['','Adult','Child','Adult','Child'],['C','28','14','33','16']]
        merged=[row((1,6),*(4*[(0,0)])),row((1,2),(2,4),(0,0),(4,6),(0,0))]
        separate=row(*[(i,i+1) for i in range(1,6)])
        self.assertEqual(paper_records.grid_header(parsed,merged+[separate,separate]),
                         (3,['Area','West Adult','West Child','East Adult','East Child']))
        self.assertEqual(paper_records.grid_header([['North','222'],['South','118']],
                         [row((1,2),(2,3))]*2),(0,[]))

    def test_signed_article_and_menu_boundaries(self):
        key='a'*64
        version=dict(kind='publisher_text_view',publisher_sha256=key)
        def rows(line,stamp=key):
            raw=(line+'\n\nhttps://city.invalid/article\n\nPublished SHA-256: '+stamp).encode()
            return list(pr.signed_preview(raw,version))
        line='Council debated the wetlands protection proposal this morning.'
        self.assertEqual(rows(line),[line])
        self.assertEqual(rows(line,'b'*64),[])
        self.assertEqual(rows('Back to menu | Calendar | Next | Contact'),[])
        self.assertEqual(rows('Search offers current details for someone@somewhere.invalid'),[])
        article='Summer wetlands access starts on Sunday. No fee. Gates close at sunset.'
        line='Summer wetlands – Publisher Summer wetlandsHome '+article+' More'*120
        self.assertEqual(' '.join(rows(line)),article)
        self.assertEqual(rows(line+' 555-320-1120'),[])
        self.assertEqual(rows(line.replace('Summer wetlands access','Wildlife access')),[])
        self.assertEqual(rows('Trade news: a new party for the port is A. N. Coastal Holdings'),[])
        self.assertEqual(rows('New edition: full access is granted to residents. Other fees will'),
                         ['New edition: full access is granted to residents.'])

    def test_only_unambiguous_dated_entries_from_a_numbered_list(self):
        a='8/2031 קבלת מסמכים עבור מסלול א עד 03.04.31 בשעה 9:00'
        b='54/2031 Inscripción para el curso de verano el 4/4/2031 a las 15:30'
        last='7/2031 New evening classes start 12-05-31 at 19:30'
        line='Schedule '+a+' נספח מסלול '+b+' More details '+last
        self.assertEqual(list(pr.dated_entries(line)),[a,b])
        for ambiguous in [line.replace('7/2031','8/2031'),line.replace('04.31','14.31'),
                          line.replace('9:00','9:00 או 10:00'),line.replace('15:30','25:30'),
                          line.replace('9:00','9:00 01/05/31'),line+' 8/2031',
                          line.replace('More details','person@example.org')]:
            self.assertEqual(list(pr.dated_entries(ambiguous)),[])
        key='7'*64
        capture=(line+'\nhttps://town.invalid/events\nSHA-256 '+key).encode()
        version=dict(kind='publisher_text_view',publisher_sha256=key)
        self.assertEqual(pr.signed_line(capture,version),line)
        self.assertIsNone(pr.signed_line(capture+b'bad',version))
        self.assertIsNone(pr.signed_line(capture,dict(version,kind='other')))
        self.assertIsNone(pr.signed_line(capture,dict(version,publisher_sha256='9'*64)))

    def test_named_entry_owns_its_time_even_when_list_title_names_a_different_entry(self):
        from source_reader import Question
        first='42/2033 מפגש על תכנית הרחוב ב-10.08.33 בשעה 14:00'
        second='43/2033 מפגש על תכנית הרחוב ב-11.08.33 בשעה 09:00'
        rows=lambda d:[(pr.Line(d,'preview',s,document_only=True,fields={'listing':'one'}),1.)
                       for s in [first,second]]
        title='42/2033 מפגש על תכנית הרחוב'
        reader=Reader.__new__(Reader)
        catalog=SimpleNamespace(rows={d:dict(title=title)for d in ('a','b')})
        reader.public=SimpleNamespace(scope=set(),title=lambda r:title,index=SimpleNamespace(catalog=catalog))
        reader.rows=[row for row,_ in rows('a')]
        reader.posts=reader.literal={}
        reader.candidates=lambda q,scope: (((d,n),rows(d))for d,n in scope)
        scope=[('a',1),('b',1)]
        q=Question('מתי המפגש על תכנית הרחוב לפי 43/2033?',reader)
        choices=reader.packet(q,scope)
        self.assertEqual([(r.doc,r.text)for r in choices],[('a',second)])
        def chat(instruction,data,*args,**kwargs):
            self.assertNotIn('42/2033',str(data))
            self.assertNotIn('14:00',str(data))
            self.assertIn(second,str(data))
            if 'proposals' in data:
                return dict(checks=['answer'],gap='none')
            return dict(findings=[dict(field='E1',answer='המפגש בשעה 09:00',role='fact')],gap='none')
        result,gap=read(q.text,choices,reader.public,chat,None,True)
        self.assertEqual((result[0][1],gap),('המפגש בשעה 09:00',''))
        absent=Question('מה נקבע לגבי 99/2033?',reader)
        self.assertEqual(reader.packet(absent,scope),[])
        both=Question('מה ההבדל בין 42/2033 לבין 43/2033?',reader)
        self.assertEqual({r.text for r in reader.packet(both,scope)},{first,second})

    def test_second_subject_gets_space_before_long_supporting_material(self):
        from source_reader import Question
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(scope=set(),title=lambda r:'מועדי ביצוע')
        reader.posts=reader.literal={}
        reader.rows=[]
        for i in range(5):
            name='73/2031' if i==4 else '22/2031'
            row=pr.Line(str(i),'record',name+' מועדי ביצוע באתר רחוק'+(' תקופת הביצוע'*58 if i<4 else ' בחודש ינואר'))
            reader.rows.append(row)
        reader.candidates=lambda q,scope: (((r.doc,1),[(r,.8)])for r in reader.rows)
        q=Question('מועדי הביצוע באתר 22/2031 ובאתר 73/2031',reader)
        result=reader.packet(q,[(str(i),1)for i in range(5)])
        self.assertEqual(set.union(*(references(r.text)for r in result)),{'22/2031','73/2031'})

    def test_no_changing_values_or_scope_from_the_question(self):
        row=pr.Line('doc','record','שכר לימוד 2,020 ₪. מועד אחרון 31/12/2030 בשעה 11:45.')
        self.assertTrue(consistent('שכר הלימוד 2020 ₪.',row))
        self.assertFalse(consistent('שכר הלימוד 2000 ₪.',row))
        self.assertFalse(consistent('מועד אחרון 12/31/2030',row))
        self.assertFalse(consistent('מועד אחרון 11:15.',row))
        self.assertEqual(references('טופס 39/2028, מיום 19/2/2028'),{'39/2028'})
        self.assertFalse(readable(pr.Line('x','preview','Contact owner at user@example.org')))
        self.assertFalse(readable(pr.Line('x','page','fields','title','source_path')))

    def test_clock_in_wrapped_line_and_unrelated_address(self):
        a=pr.Line('a','pdf','Request due 4/7/2029 at')
        b=pr.Line('a','pdf','16:30, info: local@town.invalid')
        with patch('paper_records.native',return_value=[a,b]):
            rows=page_rows(SimpleNamespace(catalog=None),'a',1)
            self.assertEqual([r.text for r in rows],[a.text+' 16:30'])

    def test_field_binding_cannot_leak_between_answers(self):
        field=pr.Line('left','page','מחיר לכרטיס 35 שקלים לילד')
        other=pr.Line('right','page','מחיר לכרטיס 35 שקלים למבוגר')
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(rows={
            'left':dict(title='left'), 'right':dict(title='right')})),title=lambda r:r.doc)
        claim='המחיר לילד 35 שקלים.'
        response=dict(gap='none',findings=[dict(field=key,answer=claim) for key in ('E1','E2')])
        answers=iter([response,dict(checks=['answer','omit'],gap='none')])
        selected,_=read('מחיר?', [field,other],provider,lambda *a,**kw:next(answers),None,True)
        self.assertEqual(selected,[(field,claim)])
        tampered=dict(gap='none',findings=[dict(field='E7',answer=claim)])
        self.assertIsNone(read('מחיר?', [field],provider,lambda *a,**kw:tampered,None,True))

    def test_explicit_protected_scope_never_widens(self):
        reader=Reader.__new__(Reader)
        for sel in [dict(records=['R']),dict(directory='private'),dict(parent='P'),dict(contact='name')]:
            self.assertIsNone(reader.select('question',sel,None,None,{}))

    def test_discard_irrelevant_exact_rows_without_changing_cell_dates(self):
        a=pr.Line('a','sheet','מחוז מערב · שנה 2031 · ממוצע 34')
        b=pr.Line('a','sheet','מחוז מזרח · שנה 2030 · ממוצע 42')
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(rows={
                    'a':dict(title='טבלה')})),title=lambda r:r.doc)
        first=dict(gap='none',findings=[dict(field='E1',answer='34'),dict(field='E2',answer=b.text)])
        answers=iter([first,dict(checks=['answer','omit'],gap='none')])
        selected,gap=read('מה הממוצע במערב בשנת 2031?', [a,b],provider,lambda *a,**kw:next(answers),None,True)
        self.assertEqual((selected,gap),([(a,a.text)],''))

    def test_no_rebinding_on_missing_or_bad_verification(self):
        a=pr.Line('a','pdf','הנחה של 25% באוגוסט')
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(rows={
                    'a':dict(title='הסדר')})),title=lambda r:r.doc)
        for text in ['הנחה של 25% במרץ','הנחה של 30% באוגוסט']:
            first=dict(gap='none',findings=[dict(field='E1',answer=text)])
            answers=iter([first,dict(checks=[],gap='none')])
            self.assertIsNone(read('הנחה?', [a],provider,lambda *a,**kw:next(answers),None,True))

    def test_bare_number_requires_labelled_source_and_distinct_side(self):
        rows=[pr.Line('a','page','מחיר למבוגר 22 ₪'),pr.Line('b','page','מחיר לילד 13 ₪')]
        provider=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
                    rows={r.doc:dict(title=r.doc)for r in rows})),title=lambda r:r.doc)
        first=dict(operation='gap',gap='missing_value',findings=[dict(field='E1',answer='22'),dict(field='E2',answer='13')])
        answers=iter([first,dict(checks=['answer','source'],gap='none',operation='gap',values=['22','13'])])
        ops=[]
        selected,gap=read('מה הפער במחיר בין מבוגר לילד?',rows,provider,lambda *a,**kw:next(answers),None,True,operations=ops)
        self.assertEqual((selected,gap),([(r,r.text)for r in rows],''))
        self.assertEqual(ops,[dict(operation='gap',values=['22','13'])])

    def test_preserve_sign_and_time_despite_display_padding(self):
        r=pr.Line('a','pdf','שינוי -56 ב-7/1/2031 בשעה 13:30')
        self.assertTrue(consistent('שינוי -56 ב-07.01.2031',r))
        self.assertFalse(consistent('שינוי 56 ב-07.01.2031',r))
        self.assertFalse(consistent('שינוי -56 ב-01.07.2031',r))

    def test_clock_precision_and_order_of_iso_fields(self):
        r=pr.Line('a','registry','שעת פתיחה 2031-07-01 בשעה 09:45:00')
        self.assertTrue(consistent('פתיחה ב-1.7.2031 בשעה 9:45',r))
        self.assertFalse(consistent('פתיחה ב-7.1.2031 בשעה 09:45',r))
        r=pr.Line('a','registry','שעת פתיחה 09:45:42')
        self.assertFalse(consistent('פתיחה ב-09:45',r))
        self.assertTrue(consistent('פתיחה ב-09:45:42',r))
        zone=pr.Line('a','registry','שעת פתיחה 19:00:00+03:00')
        self.assertTrue(consistent('שעת פתיחה 19:00',zone))
        self.assertFalse(consistent('שעת פתיחה 03:00',zone))

    def test_verifier_never_receives_unsupported_draft_numbers(self):
        row=pr.Line('x','page','העלות היא 82 ש״ח כולל מע״מ')
        pub=SimpleNamespace(index=SimpleNamespace(catalog=SimpleNamespace(
            rows={'x':dict(title='מידע')})),title=lambda r:'מידע')
        for action in ('omit','answer','source'):
            def call(prompt,packet,*a,**kw):
                if 'proposals' not in packet:
                    return dict(gap='none',findings=[dict(field='E1',answer='העלות היא 811 ש״ח')])
                self.assertEqual(packet['proposals'],[row.text])
                return dict(checks=[action],gap='none')
            result=read('מה העלות?',[row],pub,call,None,True)
            self.assertEqual(result,None if action=='omit' else ([(row,row.text)],''))

    def test_wrapped_value_cannot_cross_an_excluded_line(self):
        a=pr.Line('a','pdf','Opening time printed below')
        bad=pr.Line('a','pdf','admin@example.org')
        b=pr.Line('a','pdf','13:40 transfer details')
        with patch('paper_records.native',return_value=[a,bad,b]):
            self.assertEqual(page_rows(SimpleNamespace(catalog=None),'a',1),[a,b])

    def test_register_excludes_private_fields_and_never_shifts_blank_cells(self):
        table=[['סטטוס','מספר בקשה','מגרש','דואר פרטי','גוש'],
               ['ממתין','02-5/2031','','a@example.org','8117'],
               ['אושר','02-5/2031','8117'],
               ['הושלם','','1','3','9']]
        item,=pr.public_tables('registry',table,'בית גפן')
        self.assertIn('ממתין',item.text)
        self.assertIn('גוש = 8117',item.text)
        self.assertNotIn('מגרש',item.text)
        self.assertNotIn('example.org',item.text+item.quote)
        self.assertEqual(list(pr.public_tables('x',[table[0]+['גוש'],table[1]+['3']],'בית גפן')),[])

    def test_payment_period_and_recipient_are_bound_to_one_body(self):
        row=dict(entity_name='עיריית בית גפן',entity_kind='municipality',amount_paid=0,
                 amount_approved=1712,years_requested=[2029],year_paid=2030,entity_id='123456789')
        entries=[row,dict(row,entity_kind='person'),dict(row,entity_name='עיריית גבעה')]
        result,=pr.public_tables('records',entries,'בית גפן')
        for text in ['שנת תשלום = 2030','סכום ששולם = 0','סכום מאושר = 1712']:
            self.assertIn(text,result.text)
        self.assertNotIn('123456789',result.quote)
        self.assertIn('amount_paid',result.quote)

    def test_register_has_standalone_location_without_permit_status(self):
        header=['כתובת','מספר בקשה','תיק בניין','פרטי קשר']
        row=['מגדל 30','28-2/2030','9/2','050-1234567']
        result,=pr.public_tables('register',[header,row],'')
        self.assertEqual(json.loads(result.quote),dict(zip(header[:3],row[:3])))
        self.assertNotIn('סטטוס',result.text)
        self.assertNotIn('1234567',result.text+result.quote)
        self.assertEqual(list(pr.public_tables('x',[header,[row[0],row[1],'',row[3]]],'')),[])

    def test_xml_fields_separate_from_contact_directory(self):
        raw=b'<rows><row><name>ABC</name><city>Port</city><address>East</address><telephone>030-0000001</telephone></row><row><name>West</name><city>Bay</city></row></rows>'
        text,quote=next(pr.xml_records(raw,'Port',include_contact=False))
        self.assertIn('East',text)
        self.assertNotIn('0000001',text+quote)
        self.assertNotIn('West',text+quote)
        self.assertIn('030-0000001',next(pr.xml_records(raw,'Port'))[1])

    def test_procedure_rejects_conflicts_and_ignores_offers(self):
        item=dict(MichrazName='83/2033',MichrazID=20330083,YechidotDiur=40,
                  SgiraDate='2034-04-13T16:59:00+02:00',PtichaDate='unknown',
                  Tik=[dict(owner='A',price=77)],StatusMichraz=50)
        raw=[item,dict(MichrazID=item['MichrazID']),dict(item)]
        row,=pr.public_tables('doc',raw,'')
        self.assertEqual(json.loads(row.quote),{k:item[k] for k in
            ('MichrazName','YechidotDiur','SgiraDate')})
        self.assertIn('יחידות דיור = 40',row.text)
        self.assertIn('16:59:00+02:00',row.text)
        self.assertTrue(readable(row))
        self.assertEqual(list(pr.public_tables('doc',raw+[dict(item,YechidotDiur=42)],'')),[])
        self.assertEqual(list(pr.public_tables('doc',dict(item,MichrazID=20340083),'')),[])

    def test_omit_long_codes_without_dropping_public_grant_amounts(self):
        item=dict(recipient_entity_name='עיריית חוף ירוק',recipient_entity_kind='municipality',
                  year_paid=2028,years_requested=[2026,2027],amount_paid=100.75,
                  amount_approved=240,budget_code='4020210045',entity_id='875647380')
        result,=pr.public_tables('awards',[item],'חוף ירוק')
        self.assertTrue(readable(result))
        self.assertIn('סכום ששולם = 100.75',result.text)
        self.assertEqual(json.loads(result.quote)['years_requested'],[2026,2027])
        for code in [item['budget_code'],item['entity_id']]:
            self.assertNotIn(code,result.text+result.quote)

    def test_null_payment_remains_unknown_and_never_inherits_a_date(self):
        item=dict(entity_name='עיריית חוף ירוק',entity_kind='municipality',amount_paid=None,
                  amount_approved=740,year_requested=2032,support_title='הדרכה',payments=[])
        result,=pr.public_tables('requests',[item,dict(item,amount_approved=False),
            dict(item,amount_approved=float('nan')),dict(item,year_requested='2032-03-01')],'חוף ירוק')
        self.assertEqual(json.loads(result.quote),{k:item[k]for k in
            ('entity_name','amount_approved','year_requested','support_title')})
        self.assertIn('שנת הבקשה = 2032',result.text)
        self.assertNotIn('ששולם',result.text)
        self.assertNotIn('שנת תשלום',result.text)
