"""Synthetic city publications. No resident records, editions or test answers."""
from collections import defaultdict
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import json

import evidence_selection as evidence
from public_records import Line
from public_search import PublicSearch
from source_reader import FactRequest, Question, Reader


def title(row):
    return 'Publication '+row.doc


def review(query,needs,rows,checks,gap='none',operation='none',**kwargs):
    plan=dict(needs=needs,operation=operation)
    reply=dict(checks=checks,gap=gap,**kwargs)
    chat=Mock(side_effect=[plan,reply])
    operations=[]
    request=FactRequest(query,chat,-1)
    result=request.check(rows,title,operations=operations)
    return result,operations,chat


class LinkedPublications(TestCase):
    def indexed(self,block,kind='web',**kwargs):
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(title=title)
        reader.rows=[]
        reader.pages=defaultdict(list)
        reader.by_reference=defaultdict(list)
        reader.posts=defaultdict(set)
        reader.literal=defaultdict(set)
        reader.spellings=defaultdict(set)
        reader.field_keys={}
        line=Line('town',kind,block,quote=block,**kwargs)
        reader.add(line)
        reader.add(line)
        return reader

    def test_attachment_cannot_erase_direct_text_or_replace_original(self):
        text=('עמותת החינוך תקבל תמיכה בתנאים הבאים:\n'
              'בתקופת הלימודים בלבד,\nובהצגת אישור. מקורות נוספים (https://local.invalid/123456789.pdf)')
        reader=self.indexed(text)
        self.assertEqual([r.text for r in reader.rows],[text.split(' מקורות')[0]])
        row,=reader.rows
        self.assertEqual((row.doc,row.kind,row.text),('town','web',row.quote))
        self.assertIn(row.quote,text)
        self.assertNotIn('123456789',reader.literal)

    def test_separate_passages_never_bridge_link_or_address(self):
        a='The music room is available on weekends.'
        b='The classroom fee is 19 dollars per visit.'
        block='\n'.join([a,'Map (https://local.invalid/plan)','Details at staff@local.invalid',b])
        reader=self.indexed(block,document_only=True)
        self.assertEqual([r.text for r in reader.rows],[a,b])
        self.assertTrue(all(r.text==r.quote and r.quote in block and r.document_only for r in reader.rows))
        self.assertFalse(reader.posts)

    def test_parenthesized_caption_does_not_split_a_condition_list(self):
        conditions='The permit requires both:\na signed waiver,\na deposit of 40 dollars.'
        text=conditions+' Ordinance (current edition) 2031 (https://local.invalid/rules)'
        self.assertEqual([r.text for r in self.indexed(text).rows],[conditions])
        self.assertFalse(self.indexed(conditions.replace('40 dollars.','')+
                                     ' see requirements (https://local.invalid/rules)').rows)

    def test_credit_only_what_is_printed_before_reference_line(self):
        a='The registration window opens on Tuesday'
        b='Area = East | End date = 23/09/2038 | Type = Public'
        for body in [a,b]:
            reader=self.indexed(body+'\nDownload (https://external.invalid/catalog)')
            self.assertEqual([r.text for r in reader.rows],[body])

    def test_reject_clipped_unsafe_and_link_only_fields(self):
        for block in ['https://external.invalid/notice',
                      'Refer to the following conditions:\nhttps://external.invalid/rules',
                      'See rules (https://external.invalid/terms) before registering.',
                      'Fees are payable if,\nhttps://external.invalid/terms',
                      'The event starts on Tuesday.\nsource_path (https://external.invalid/1)',
                      'A private ID 123456789 is printed.\nhttps://external.invalid/rules',
                      'Obtain a permit from staff@local.invalid (https://external.invalid/form)']:
            self.assertFalse(self.indexed(block).rows,block)
        for kind in ('pdf','preview','decision','page','record'):
            self.assertFalse(self.indexed('Opening hours are 07:30 until 11:30.\nhttps://local.invalid',kind).rows)

    def test_existing_web_row_with_no_link_is_unchanged(self):
        text='New services start April 12.'
        self.assertEqual(self.indexed(text).rows,[Line('town','web',text,quote=text)])


class Support(TestCase):
    def setUp(self):
        self.fields=[Line('notice','web','הרישום לחוג מתחיל ביום 02/06/2031.'),
                     Line('fee','record','מחיר ההרשמה לחוג הוא 45 ₪.')]
        self.query='מתי מתחיל הרישום לחוג וכמה עולה ההרשמה?'
        self.needs=['מועד הרישום לחוג','מחיר ההרשמה']

    def test_no_evidence_in_plan_and_no_model_text_in_answer(self):
        trace={}
        token=evidence.trace.set(trace)
        try:
            result,ops,chat=review(self.query,self.needs,self.fields,dict(F1='E1',F2='E2'),
                                   text='untrusted',answer='other')
        finally:
            evidence.trace.reset(token)
        self.assertEqual(result,([(r,r.text) for r in self.fields],''))
        self.assertEqual(ops,[])
        plan,check=chat.call_args_list
        self.assertEqual(plan.args[1],dict(question=self.query))
        self.assertEqual(check.args[1]['question'],self.query)
        self.assertEqual(check.args[2]['properties']['checks']['required'],['F1','F2'])
        self.assertEqual(trace['fact_support'][0]['locations'],{'E1':['notice',1],'E2':['fee',1]})

    def test_unchecked_detail_survives_a_false_global_success(self):
        (claims,gap),ops,_=review(self.query,self.needs,self.fields,dict(F1='E1',F2='missing_value'))
        self.assertEqual(claims,[(self.fields[0],self.fields[0].text)])
        self.assertEqual(gap,'missing_value')
        self.assertFalse(ops)

    def test_missing_entire_part_retains_the_declared_reason(self):
        (claims,gap),_,_=review(self.query,self.needs,self.fields,dict(F1='missing_date',F2='E2'))
        self.assertEqual([r.doc for r,_ in claims],['fee'])
        self.assertEqual(gap,'missing_date')

    def test_single_field_can_supply_both_facts_without_duplicate_citation(self):
        combined=Line('register','page',' '.join(r.text for r in self.fields))
        result,_,_=review(self.query,self.needs,[combined],dict(F1='E1',F2='E1'))
        self.assertEqual(result,([(combined,combined.text)],''))

    def test_hard_veto_even_when_other_fields_were_chosen(self):
        for blocker in ('conflict','private','live'):
            result,ops,_=review(self.query,self.needs,self.fields,dict(F1='E1',F2='E2'),blocker)
            self.assertEqual(result,([],blocker))
            self.assertFalse(ops)

    def test_omitted_slot_fabricated_key_and_bad_type_do_not_release(self):
        for bindings in [dict(F1='E1'),dict(F1='E2',F2='E3'),dict(F1=1,F2='E1'),
                         dict(F1='E1',F2=['E2']),dict(F1='E1',F2='E2',F3='E1')]:
            result,_,_=review(self.query,self.needs,self.fields,bindings)
            self.assertIsNone(result)

    def test_invalid_or_expired_step_cannot_release_fields(self):
        for exc in [TimeoutError(),json.JSONDecodeError('cut','{',1)]:
            for replies in [[exc],[dict(needs=self.needs,operation='none'),exc]]:
                request=FactRequest(self.query,Mock(side_effect=replies),None)
                self.assertIsNone(request.check(self.fields,title))
        request=FactRequest(self.query,Mock(return_value=dict(needs=['מחיר 999 ₪'],operation='none')),None)
        self.assertFalse(request.needs)
        self.assertFalse(request.parts)

    def test_original_question_has_the_last_word(self):
        query='What is the museum address? When is the autumn festival?'
        plan=FactRequest(query,Mock(return_value=dict(needs=['museum address'],operation='none')),None)
        self.assertEqual(len(plan.needs),2)
        self.assertIn('festival',plan.needs['F2'])
        plan=FactRequest(self.query,Mock(return_value=dict(needs=['חוג הרישום בנמל','מחיר ההרשמה'],operation='none')),None)
        self.assertNotIn('נמל',' '.join(plan.parts))

    def test_same_amount_is_not_the_same_period(self):
        rows=[Line(str(y),'sheet',f'Transit {y} monthly passes 290') for y in [2032,2033]]
        q='Transit passes in 2032 and 2033?'
        terms=['Transit 2032','Transit 2033']
        (selected,gap),_,_=review(q,terms,rows,dict(F1='E1',F2='E1'))
        self.assertEqual(selected,[(rows[0],rows[0].text)])
        self.assertTrue(gap)
        (selected,gap),_,_=review(q,terms,rows,dict(F1='E1',F2='E2'))
        self.assertEqual([r for r,_ in selected],rows)
        self.assertFalse(gap)
        (_,gap),_,_=review(q,['Transit passes'],rows,dict(F1='E1'))
        self.assertEqual(gap,'missing_date')

    def test_reference_cannot_migrate_between_independent_records(self):
        rows=[Line('store','registry',f'Permit {n}/2033 price 36') for n in [25,27]]
        q='Fees for permits 25/2033 and 27/2033?'
        needs=['Permit 25/2033','Permit 27/2033']
        (selected,gap),_,_=review(q,needs,rows,dict(F1='E2',F2='E1'))
        self.assertFalse(selected)
        self.assertTrue(gap)

    def test_direct_field_distinguishes_records_with_the_same_public_key(self):
        query='מה כתובת החזר ציוד עבור מתחם המים 617?'
        rows=[Line('a','record','מתחם המים 617 · כתובת קופה ברחוב הדקלים 81'),
              Line('b','record','(617) · החזר ציוד · רציף מזרחי')]
        labels={f'E{i}':(r,r.text) for i,r in enumerate(rows,1)}
        request=FactRequest(query,Mock(return_value=dict(needs=['כתובת מרכז'],operation='none')),None)
        self.assertEqual(request.admissible(labels,lambda r:'מתחם המים'),dict(F1=['E2']))
        # Two documents matching different keys must not compete as fields of a single record.
        request.query+=' 915'
        other=Line('b','record','(915) · החזר ציוד · רציף מזרחי')
        labels['E2']=(other,other.text)
        self.assertEqual(request.admissible(labels,lambda r:'מתחם המים'),dict(F1=['E1','E2']))

    def test_omitted_or_wrong_period_never_authorizes_a_neighbor(self):
        query='כמה נרשמו בפברואר 2032?'
        rows=[Line('m','sheet','נרשמו במרץ 2032 61 אנשים.'),Line('m','sheet','נרשמו בפברואר 2033 61 אנשים.')]
        for key in ('E1','E2'):
            (selected,gap),_,_=review(query,['מספר נרשמים'],rows,dict(F1=key))
            self.assertFalse(selected)
            self.assertTrue(gap)

    def test_table_interval_is_not_two_monthly_measurements(self):
        row=Line('stats','statistic','חוגים · 4–7/2034 · מבקרים 915')
        query='כמה ביקרו בחוגים מאפריל עד יולי 2034?'
        (selected,gap),_,_=review(query,['מבקרים בחוגים'],[row],dict(F1='E1'))
        self.assertEqual(selected,[(row,row.text)])
        self.assertFalse(gap)
        question='כמה ביקרו בחוגים באפריל 2034 וכמה ביולי 2034?'
        (selected,gap),_,_=review(question,['חוגים אפריל 2034','חוגים יולי 2034'],
                                  [row],dict(F1='E1',F2='E1'))
        self.assertFalse(selected)
        self.assertTrue(gap)
        # A day-month-year in a notice is still an ordinary date.
        notice=Line('notice','web','4-7/2034')
        self.assertEqual(FactRequest.periods(query,notice,notice.text),{(2034,7)})

    def test_blank_cell_stays_unknown_despite_a_nearby_printed_value(self):
        q='מה מחיר סדנה 71/2034 ומתי התחילה?'
        rows=[Line('a','registry','סדנה 71/2034 · התחילה ביום חמישי',fields={'empty':['מחיר סדנה']}),
              Line('a','registry','סדנה 79/2034 · מחיר סדנה 53 ₪')]
        needs=['מחיר סדנה 71/2034','מתי התחילה סדנה 71/2034']
        (selected,gap),_,chat=review(q,needs,rows,dict(F1='E1',F2='E1'))
        self.assertEqual(selected,[(rows[0],rows[0].text)])
        self.assertEqual(gap,'missing_value')
        self.assertFalse(set(chat.call_args.args[2]['properties']['checks']['properties']['F1']['enum'])&{'E1','E2'})

    def test_wrong_publication_cannot_donate_an_unnumbered_clause(self):
        rows=[Line('x','page','Permit 62/2033'),Line('x','page','The fee is 30.'),
              Line('y','page','Permit 63/2033'),Line('y','page','The fee is 80.')]
        (selected,gap),_,_=review('Fee of permit 62/2033?', ['fee'],rows,dict(F1='E4'))
        self.assertFalse(selected)
        self.assertTrue(gap)
        (selected,gap),_,_=review('Fee of permit 62/2033?', ['fee'],rows,dict(F1='E2'))
        self.assertEqual(selected,[(rows[1],rows[1].text)])
        self.assertFalse(gap)

    def test_ambiguous_page_does_not_lend_a_reference_to_an_unlabelled_statement(self):
        rows=[Line('x','page','Permit 31/2038'),Line('x','page','Permit 39/2038'),
              Line('x','page','The fee is 65.')]
        (selected,gap),_,_=review('Fee of permit 39/2038?', ['fee'],rows,dict(F1='E3'))
        self.assertFalse(selected)
        self.assertTrue(gap)

    def test_lookup_cannot_become_a_missing_calculation_on_planner_authority(self):
        for op in ('sum','gap','share_percent','change_percent'):
            for printed in ['The route arrives at noon.', 'The route connects stops 82 and 73.']:
                row=Line('line','page',printed)
                for verdict in ['none',op]:
                    check=dict(checks=dict(F1='E1'),gap='none',operation=verdict)
                    if '82' in printed:
                        check['values']=[]
                    chat=Mock(side_effect=[dict(needs=['route details'],operation=op),check])
                    request=FactRequest('What are the route details?',chat,None)
                    operations=[]
                    claims,gap=request.check([row],title,operations=operations)
                    self.assertIn('operation',chat.call_args.args[2]['properties'])
                    self.assertEqual(claims,[(row,printed)])
                    self.assertEqual(bool(gap),verdict!='none')
                    self.assertFalse(operations)

    def test_plan_failure_falls_back_to_original_clauses_and_still_requires_a_check(self):
        q='What is the museum address? When is the autumn festival?'
        for initial in [TimeoutError(),dict(needs=['price 999'],operation='sum'),None]:
            chat=Mock(side_effect=[initial,dict(checks=dict(F1='E1',F2='missing_date'),gap='none')])
            request=FactRequest(q,chat,None)
            self.assertFalse(request.needs)
            request.literal()
            rows=[Line('x','page','The museum address is 23 Surrey Square.')]
            operations=[]
            selected,gap=request.check(rows,title,operations=operations)
            self.assertTrue(selected)
            self.assertEqual(gap,'missing_date')
            self.assertFalse(operations)
            self.assertNotIn('999',json.dumps(chat.call_args.args[1]))
            self.assertNotIn('operation',chat.call_args.args[2]['properties'])

    def test_proof_from_another_subject_is_not_an_allowed_choice(self):
        query='How do I register at the observatory and what is the fee?'
        needs=['observatory registration','observatory fee']
        rows=[Line('a','web','The observatory has an online registration form.'),
              Line('b','web','The aquarium charges a fee of 9.')]
        (selected,gap),_,chat=review(query,needs,rows,dict(F1='E1',F2='E2'))
        self.assertNotIn('E2',chat.call_args.args[2]['properties']['checks']['properties']['F2']['enum'])
        self.assertEqual(selected,[(rows[0],rows[0].text)])
        self.assertTrue(gap)
        # Two clauses of one publication can rely on the same subject.
        rows[1]=Line('a','web','The fee is 9.')
        (selected,gap),_,_=review(query,needs,rows,dict(F1='E1',F2='E2'))
        self.assertEqual(len(selected),2)
        self.assertFalse(gap)

    def test_even_valid_json_cannot_release_a_truncated_verdict(self):
        import io, local_answers
        for telemetry in [dict(done_reason='length'),dict(eval_count=60),
                          dict(prompt_eval_count=4090,eval_count=8)]:
            output=dict(model=local_answers.MODEL,message=dict(content='{"checks":{"F1":"E1"},"gap":"none"}'),**telemetry)
            with patch.object(local_answers,'urlopen',return_value=io.BytesIO(json.dumps(output).encode())):
                verdict=local_answers.chat('verify',dict(needs=self.needs),dict(properties={'checks':{}}),60,None)
            self.assertEqual(verdict,{})

    def test_mixed_units_and_both_operands_on_one_side_are_rejected(self):
        request=FactRequest('difference',Mock(return_value=dict(needs=['north','south'],operation='gap')),None)
        op=dict(operation='gap',values=['29','74'])
        for first,second,want in [('North 29 chairs','South 74 chairs',True),
                                  ('North 29 chairs','South 74 tables',False),
                                  ('North 29 chairs or 74 chairs','South 47 chairs',False)]:
            rows=[Line('r','web',text) for text in [first,second]]
            self.assertEqual(request.supported_operation(op,[(r,r.text) for r in rows]),want)

    def test_missing_facts_cannot_trigger_a_gateway_calculation(self):
        from gateway import Proxy
        d='doc-'+'a'*20
        row=dict(ident=d,unit='public_line',source='/context-api/corpus-source/'+d+'#page=1',
                 pages=[1],page=1)
        raw=dict(status='answered',results=[row],statements=[dict(reference=1,text='70 ₪, 45 ₪')],
                 arithmetic=[dict(operation='gap',values=['70','45'])],
                 partial=True,reason='missing_value',incomplete_facts=True)
        proxy=SimpleNamespace(server=SimpleNamespace(citations={d:'a'*64}))
        with patch('answer_arithmetic.reading',side_effect=AssertionError('unbound calculation')):
            result=Proxy.approved_results(proxy,raw,'/context-api/ask',query='difference')
        self.assertEqual(result['status'],'answered')
        self.assertTrue(result['partial'])
        for key in ('derived','arithmetic','incomplete_facts'):
            self.assertNotIn(key,result)

    def test_different_units_cannot_supply_an_empty_operand_list(self):
        rows=[Line('r','web','במרכז הצפוני 70 ₪.'),Line('s','web','במרכז הדרומי 10 שקיות.')]
        chat=Mock(side_effect=[dict(needs=['מרכז צפוני','מרכז דרומי'],operation='sum'),
                               dict(checks=dict(F1='E1',F2='E2'),gap='none',operation='sum',values=[])])
        ops=[]
        _,gap=FactRequest('מה הסכום במרכז הצפוני והדרומי?',chat,-1).check(rows,title,operations=ops)
        self.assertFalse(ops)
        self.assertTrue(gap)
        request=FactRequest('sum',Mock(return_value=dict(needs=['first','second'],operation='sum')),None)
        self.assertFalse(request.supported_operation(dict(operation='sum',values=['70','10']),[(r,r.text)for r in rows]))

    def test_publication_needed_twice_cannot_substitute_for_the_other(self):
        q=FactRequest(self.query,Mock(side_effect=[dict(needs=self.needs,operation='none'),
                      dict(checks=dict(F1='E1',F2='E1'),gap='none')]),-1)
        selected,gap=q.check(self.fields,title,named={'notice','fee'},operations=[])
        self.assertEqual(len(selected),1)
        self.assertEqual(gap,'missing_value')

    def test_a_single_request_can_not_authorize_an_unasked_calculation(self):
        q=FactRequest(self.query,Mock(side_effect=[dict(needs=self.needs,operation='none'),
                      dict(checks=dict(F1='E1',F2='E2'),gap='none',operation='sum',values=['70','45'])]),-1)
        ops=[]
        q.check(self.fields,title,operations=ops)
        self.assertEqual(ops,[])
        self.assertNotIn('operation',q.chat.call_args.args[2]['properties'])

    def test_wrong_operation_missing_side_and_uncited_operand_are_blocked(self):
        rows=[Line('r','page','עלות המסלול הצפוני 60 ₪.'),Line('s','page','עלות המסלול הדרומי 45 ₪.')]
        needs=['עלות המסלול הצפוני','עלות המסלול הדרומי']
        question='מה הפער בעלות המסלול הצפוני והדרומי?'
        for both,op,values,valid in [(True,'gap',['60','45'],True),(False,'gap',['60','45'],False),
                                    (True,'sum',['60','45'],False),(True,'gap',['60','92'],False),
                                    (True,'gap',[],True)]:
            chat=Mock(side_effect=[dict(needs=needs,operation='gap'),
                                   dict(checks=dict(F1='E1',F2='E2' if both else 'missing_value'),
                                        gap='none',operation=op,values=values)])
            ops=[]
            _,gap=FactRequest(question,chat,-1).check(rows,title,operations=ops)
            self.assertEqual((bool(ops),bool(gap)),(valid,not valid))


class OriginalQuestion(TestCase):
    def test_unanchored_or_repeated_plan_falls_back_to_original_words(self):
        question='כמה סטודנטים השתתפו בכנס בשנת 2038?'
        for labels in [['annual conference rate 2038'],['משתתפים בכנס','משתתפים בכנס']]:
            chat=Mock(return_value=dict(needs=labels,operation='gap'))
            request=FactRequest(question,chat,None)
            request.align()
            self.assertEqual(request.needs,{'F1':question})
            self.assertIsNone(request.operation)
            self.assertFalse(request.parts)
            self.assertEqual(chat.call_count,1)

    def test_interval_and_single_month_are_not_subject_names(self):
        question='כמה משתתפים בחודש אוגוסט 2032 ומה היקף החזרי הנסיעה ממאי עד אוגוסט 2032?'
        rows=[Line('workshop','sheet','משתתפים אוגוסט 2032 · 79'),
              Line('workshop','sheet','החזרי הנסיעה 5-8/2032 · 403')]
        needs=['משתתפים אוגוסט 2032','החזרי הנסיעה ממאי עד אוגוסט 2032']
        (chosen,gap),_,chat=review(question,needs,rows,dict(F1='E1',F2='E2'))
        self.assertEqual([r for r,t in chosen],rows)
        self.assertFalse(gap)
        choices=chat.call_args.args[2]['properties']['checks']['properties']
        self.assertNotIn('E1',choices['F2']['enum'])
        self.assertNotIn('E2',choices['F1']['enum'])

    def test_requested_result_is_confirmed_without_suggesting_a_plan_or_operands(self):
        question='Compare the adult and youth fees.'
        rows=[Line('desk','page','Adult fee 45 ₪.'),Line('desk','page','Youth fee 20 ₪.')]
        for output in ['reported','derived','unclear',None,TimeoutError()]:
            plan=dict(needs=['adult fee','youth fee'],operation='gap')
            verdict=dict(checks=dict(F1='E1',F2='E2'),gap='none',operation='gap',values=['45','20'])
            chat=Mock(side_effect=[plan,output if isinstance(output,Exception) else dict(checks=output),verdict])
            request=FactRequest(question,chat,None)
            request.align()
            ops=[]
            selected,gap=request.check(rows,title,operations=ops)
            self.assertEqual(chat.call_args_list[1].args[1],dict(question=question))
            self.assertEqual(len(selected),2)
            self.assertEqual(bool(gap),output not in ('reported','derived'))
            self.assertEqual(bool(ops),output=='derived')
            self.assertEqual('operation' in chat.call_args.args[2]['properties'],output=='derived')

    def test_unused_model_numbers_never_authorize_math_or_invalidate_a_lookup(self):
        row=Line('parking','page','Platforms 17 and 34 serve the line.')
        for output in [None,'derived']:
            chat=Mock(side_effect=[dict(needs=['platforms'],operation='sum'),
                        dict(checks=dict(F1='E1'),gap='none',operation='none',values=['17','34'])])
            request=FactRequest('Which platforms?',chat,None)
            request.output=output
            ops=[]
            claims,gap=request.check([row],title,operations=ops)
            self.assertEqual(claims,[(row,row.text)])
            self.assertFalse(ops)
            self.assertEqual(bool(gap),output=='derived')

    def setUp(self):
        self.question='What is the collection window for cardboard waste under permit 71/2038?'
        self.heading=Line('notice','pdf','Permit 71/2038')
        self.clause=Line('notice','pdf','Cardboard waste collection window is from noon until dusk.')
        self.missing=dict(checks=dict(F1='missing_outcome'),gap='none')
        self.direct=dict(checks='explicit',quote='from noon until dusk')

    def read(self,rows,reply,verdict=None):
        chat=Mock(side_effect=[dict(needs=['cardboard waste window'],operation='none'),
                                verdict or self.missing,reply])
        request=FactRequest(self.question,chat,None)
        return request.check(rows,title,operations=[]),chat

    def test_one_constrained_read_uses_the_original_question_and_the_literal_source(self):
        (selected,gap),chat=self.read([self.heading,self.clause],self.direct)
        self.assertEqual(selected,[(self.clause,self.clause.text)])
        self.assertFalse(gap)
        self.assertEqual(chat.call_args.args[1],dict(question=self.question,heading=self.heading.text,
                                                    body=self.clause.text))

    def test_neither_a_header_nor_a_generated_or_incomplete_quote_is_a_fact(self):
        failures=[{},TimeoutError(),dict(checks='incomplete',quote='from noon until dusk'),
                  *(dict(checks='explicit',quote=q) for q in ['Permit 71/2038','from noon to dusk',
                       'waste collection','noo','',None])]
        for reply in failures:
            result,chat=self.read([self.heading,self.clause],reply)
            self.assertEqual(result,([],'missing_outcome'))
            self.assertEqual(chat.call_count,3)

    def test_recheck_never_widens_a_refusal_empty_cell_ambiguous_or_separate_record(self):
        for reason in ['conflict','unrelated','private','live','additional']:
            (selected,_),chat=self.read([self.heading,self.clause],self.direct,dict(self.missing,gap=reason))
            self.assertFalse(selected)
            self.assertEqual(chat.call_count,2)
        for other in [Line('notice','pdf','Permit 72/2038'),self.clause]:
            result,chat=self.read([self.heading,self.clause,other],self.direct)
            self.assertEqual(result,([],'missing_outcome'))
            self.assertEqual(chat.call_count,2)
        for kind,options in [('registry',{}),('pdf',dict(page=2)),('pdf',dict(fields='printed_columns')),
                             ('web',dict(fields=dict(empty=['closing']))),('decision',{})]:
            result,chat=self.read([self.heading,Line('notice',kind,self.clause.text,**options)],self.direct)
            self.assertEqual(result,([],'missing_outcome'))
            self.assertEqual(chat.call_count,2)


class Selection(TestCase):
    def silent_omission(self,query,needs,rows,checks,*,scope=None,complete=True,intent='lookup'):
        provider=PublicSearch.__new__(PublicSearch)
        provider.city='City'
        provider.index=SimpleNamespace(directory=SimpleNamespace(entries=[]))
        provider.scope=set()
        provider.title=title
        provider.rows=rows
        provider.packet=Mock(return_value=rows)
        provider.postings=defaultdict(set)
        provider.sources=defaultdict(list)
        feedback={}
        chat=Mock(side_effect=[dict(needs=needs,operation='none'),
                               dict(intent=intent,fields=[1],complete=complete),
                               dict(checks=checks,gap='none')])
        plan=FactRequest(query,chat,None)
        plan.align()
        with patch('public_search.verified',return_value=True):
            hits=provider.select(query,scope,chat,None,feedback,request=plan)
        return hits,feedback,chat

    def test_independent_facts_reach_check_even_when_first_pass_claims_complete(self):
        examples=[
            ('When are climbing courses offered? What is the sculpture workshop fee?',
             ['climbing courses schedule','sculpture workshop fee'],
             'Climbing courses are offered on Mondays.','Sculpture workshop fee is 60 dollars.'),
            ('מתי יתקיים חוג הציור ומה מחיר סדנת הבישול?',
             ['מועד חוג הציור','מחיר סדנת הבישול'],
             'חוג הציור יתקיים ביום שלישי.','מחיר סדנת הבישול הוא 45 שקלים.')]
        for query,needs,a,b in examples:
            rows=[Line('events','page',a),Line('fees','record',b)]
            with self.subTest(q=query):
                hits,feedback,chat=self.silent_omission(query,needs,rows,dict(F1='E1',F2='E2'))
                self.assertEqual(chat.call_count,3)
                self.assertEqual([x[3]for x in chat.call_args.args[1]['fields']],[a,b])
                self.assertEqual([h['focus']['text']for h in hits],[a,b])
                self.assertFalse(feedback['partial'])
                # No software rule may supply the second fact without a positive source check.
                hits,feedback,chat=self.silent_omission(query,needs,rows,dict(F1='E1',F2='missing_value'))
                self.assertEqual([h['focus']['text']for h in hits],[a])
                self.assertTrue(feedback['incomplete_facts'])
                for selection in ('single','lookup'):
                    hits,feedback,chat=self.silent_omission(
                        query,needs,rows,dict(F1='E1',F2='E1'),intent=selection)
                    options=chat.call_args.args[2]['properties']['checks']['properties']
                    self.assertNotIn('E1',options['F2']['enum'])
                    self.assertIn('E2',options['F2']['enum'])
                    self.assertNotIn('E2',options['F1']['enum'])
                    self.assertTrue(feedback['incomplete_facts'])
                    self.assertEqual([h['focus']['text']for h in hits],[a])

    def test_unproposed_fields_are_never_added_from_a_tie_or_lone_word(self):
        query='When are trail excursions? How much is the guitar class fee?'
        needs=['trail excursions','guitar class fee']
        a=Line('trails','page','Trail excursions leave on Sunday.')
        b=Line('prices','record','Guitar class fee is 80 dollars.')
        for extras in [[b,Line('other','page','Guitar class fee is 9 dollars.')],
                       [Line('fees','record','General fee is 60 dollars.')],
                       [Line('local','page',b.text,document_only=True)],
                       [Line('restricted','office',b.text)]]:
            hits,feedback,chat=self.silent_omission(query,needs,[a,*extras],dict(F1='E1',F2='missing_value'))
            self.assertEqual(len(chat.call_args.args[1]['fields']),1)
            self.assertEqual([r['ident']for r in hits],['trails'])
            self.assertTrue(feedback['incomplete_facts'])

    def test_supplementary_prose_cannot_borrow_the_required_year(self):
        rows=[Line('events','page','Robotics courses start in September 2035.'),
              Line('fees','web','Chess workshop fee was 15 dollars in 2033.')]
        query='When do robotics courses start in 2035? What is the chess workshop fee in 2035?'
        hits,feedback,chat=self.silent_omission(query,['robotics courses 2035','chess workshop fee 2035'],
            rows,dict(F1='E1',F2='E2'))
        options=chat.call_args.args[2]['properties']['checks']['properties']
        self.assertNotIn('E2',options['F2']['enum'])
        self.assertEqual([h['ident']for h in hits],['events'])
        self.assertTrue(feedback['incomplete_facts'])

    def test_typed_intent_and_coverage_are_independent_of_checklist_size(self):
        provider=PublicSearch.__new__(PublicSearch)
        provider.city='City'
        provider.index=SimpleNamespace(directory=SimpleNamespace(entries=[]))
        provider.scope=set()
        provider.title=title
        provider.rows=[Line('a','record','Youth studio opening hours and entrance on the east side.'),
                       Line('a','record','Youth studio new classes for beginners.')]
        provider.packet=Mock(return_value=provider.rows)
        provider.postings=defaultdict(set)
        provider.sources=defaultdict(list)
        for intent in ('lookup','calculate'):
            q='Youth studio opening hours and entrance?'
            chat=Mock(side_effect=[dict(needs=['studio hours','studio entrance'],operation='sum'),
                                   dict(intent=intent,fields=[1],complete=True),
                                   dict(checks=dict(F1='E1',F2='E1'),gap='none')])
            feedback={}
            req=FactRequest(q,chat,None)
            with patch('public_search.verified',return_value=True):
                hits=provider.select(q,None,chat,None,feedback,request=req)
            self.assertEqual(len(chat.call_args.args[1]['fields']),1)
            # The original selector has no access to the planner's guesses.
            self.assertNotIn('needs',chat.call_args_list[1].args[1])
            self.assertIn('needs',chat.call_args_list[2].args[1])
            self.assertEqual([h['focus']['text']for h in hits],[provider.rows[0].text])
            self.assertEqual(feedback['partial'],intent=='calculate')
            self.assertEqual(bool(feedback.get('incomplete_facts')),intent=='calculate')
            self.assertFalse(feedback['arithmetic'])

    def test_small_table_must_not_consume_another_requested_subjects_space(self):
        provider=PublicSearch.__new__(PublicSearch)
        provider.index=SimpleNamespace()
        provider.scope=provider.lists=set()
        provider.aliases=provider.routes={}
        provider.title=title
        provider.paper_rows=lambda *args:[]
        provider.rows=[Line('a','statistic',f'Bicycle commuters {i} '+('x'*190))for i in range(10)]
        provider.sources={('a',1):list(range(10))}
        second=Line('b','page','Pedestrian crossings '+('y'*260))
        provider.rows.append(second)
        ranked=[(35,i,{'bicycle':4,'commuters':3})for i in range(10)]
        provider.rank=lambda *args:ranked+[(8,10,{'pedestrian':3,'crossings':3})]
        query='Bicycle commuters and pedestrian crossings'
        with patch('public_search.contacts',return_value=[]):
            rows=provider.packet(query,parts=['Bicycle commuters','Pedestrian crossings'])
            self.assertIn(second,rows)
            self.assertTrue(any(r.doc=='a'for r in rows))
            self.assertLessEqual(sum(14+len(r.text)for r in rows),2350)

    def test_unlabelled_sheet_entries_cannot_replace_or_supply_a_column(self):
        provider=PublicSearch.__new__(PublicSearch)
        provider.city='עיר'
        provider.title=title
        rows=[Line('collection','sheet','פריטים שנמסרו למיחזור 24'),
              Line('collection','sheet','עיר · 2036 · סך הכל · 410'),
              Line('collection','sheet','עיר · 2037 · סך הכל · 380')]
        query='פריטים למיחזור בשנים 2036 ו-2037'
        for picked in [[rows[0]],rows[:2]]:
            self.assertEqual(provider.align(query,rows,picked),picked)
        # An unselected free-text neighbor leaves both the ordinary
        # single-year match and the two printed annual totals intact.
        self.assertEqual(provider.align('פריטים למיחזור בשנת 2036',rows,[rows[1]]),[rows[1]])
        self.assertEqual(provider.align(query,rows,[rows[1]]),rows[1:])

    def test_only_an_unblocked_typed_miss_can_widen_a_city_search(self):
        reader=Reader.__new__(Reader)
        reader.sync=Mock()
        reader.names=SimpleNamespace(find=lambda q:{})
        chat=Mock(return_value=dict(needs=['museum building'],operation='none'))
        def miss(*args,request):
            request.missing='missing_place'
        reader.public=SimpleNamespace(select=miss)
        reader.select=Mock(return_value=None)
        feedback={}
        self.assertEqual(reader.answer('museum building',None,chat,None,feedback,(),''),[])
        self.assertEqual(feedback,dict(reason='missing_place'))
        self.assertEqual(reader.select.call_count,1)
        reader.select.reset_mock()
        reader.public.select=Mock(return_value=[])
        self.assertEqual(reader.answer('museum building',None,chat,None,{},(),''),[])
        reader.select.assert_not_called()
        reader.public.select=miss
        feedback={}
        with patch('answer_deadline.remaining',return_value=6.5):
            self.assertEqual(reader.answer('museum building',None,chat,None,feedback,(),''),[])
        self.assertEqual(feedback,dict(reason='missing_place'))
        reader.select.assert_not_called()

    def test_different_screen_does_not_invoke_a_city_plan(self):
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(select=Mock(return_value=[]))
        chat=Mock(side_effect=AssertionError('citywide planner ran'))
        reader.answer('details',dict(records=['r']),chat,-1,{},(),'')
        self.assertNotIn('request',reader.public.select.call_args.kwargs)
        chat.assert_not_called()

    def test_archive_uses_the_original_packet_and_rechecks_the_selected_file(self):
        reader=Reader.__new__(Reader)
        reader.sync=Mock()
        reader.public=SimpleNamespace(scope=set(),title=title,select=Mock(side_effect=AssertionError('scope changed')))
        reader.posts=reader.literal=defaultdict(set)
        reader.index=SimpleNamespace()
        row=Line('doc','page','Permit 57/2034 closes Tuesday.')
        reader.rows=[row]
        reader.packet=Mock(return_value=[row])
        chat=Mock(side_effect=[dict(needs=['permit 57/2034 deadline','permit 57/2034 fee'],operation='none'),
                               dict(checks=dict(F1='E1',F2='missing_value'),gap='none')])
        feedback={}
        question='Permit 57/2034 deadline and fee?'
        with patch('public_search.verified',return_value=True) as verify:
            hits=reader.answer(question,None,chat,-1,feedback,(),'')
        self.assertEqual(verify.call_count,2)
        self.assertEqual([h['focus']['text']for h in hits],[row.text])
        self.assertEqual(feedback,dict(partial=True,reason='missing_value',incomplete_facts=True))
        self.assertEqual(reader.packet.call_args.args[0].text,question)
        self.assertEqual(chat.call_count,2)

    def test_public_shortlist_reserves_a_second_subject_before_top_k(self):
        provider=PublicSearch.__new__(PublicSearch)
        provider.index=SimpleNamespace()
        provider.scope=provider.lists=set()
        provider.aliases=provider.routes={}
        provider.title=title
        provider.paper_rows=lambda *args:[]
        provider.rows=[Line('a','record',f'Winning spring concert ticket {i}') for i in range(140)]
        second=Line('b','record','Autumn workshop at the river')
        provider.rows.append(second)
        ranked=[(40,i,{'spring':10,'concert':10,'ticket':10}) for i in range(140)]
        provider.rank=lambda *args:ranked+[(6,140,{'autumn':3,'workshop':3})]
        q='spring concert ticket and autumn workshop'
        with patch('public_search.contacts',return_value=[]):
            self.assertNotIn(second,provider.packet(q))
            rows=provider.packet(q,parts=['spring concert ticket','autumn workshop'])
        self.assertIn(second,rows)
        self.assertLessEqual(len(rows),14)

    def test_archive_reserves_the_second_subject_before_page_limit(self):
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(scope=set(),title=title)
        reader.posts=reader.literal=defaultdict(set)
        reader.rows=[Line(str(i),'record','Winter mountain tram opening price '+str(i)) for i in range(15)]
        second=Line('rare','record','Harbor cruise 2 hours')
        reader.rows.append(second)
        reader.candidates=lambda q,opened:[((r.doc,1),[(r,.43 if r is second else .98)]) for r in reader.rows]
        q=Question('Winter mountain tram opening price and harbor cruise duration',reader)
        q.parts=['winter mountain tram','harbor cruise']
        rows=reader.packet(q,[])
        self.assertIn(second,rows)
        self.assertLessEqual(len(rows),6)

    def test_short_planner_labels_do_not_remove_explicit_questions(self):
        query='Winter mountain tram price? Harbor cruise duration?'
        plan=FactRequest(query,Mock(return_value=dict(needs=['price','duration'],operation='none')),None)
        plan.align()
        reader=Reader.__new__(Reader)
        reader.public=SimpleNamespace(scope=set(),title=title)
        reader.posts=reader.literal=defaultdict(set)
        reader.rows=[Line(str(i),'record','Winter mountain tram price '+str(i)) for i in range(15)]
        second=Line('rare','record','Harbor cruise 2 hours')
        reader.rows.append(second)
        reader.candidates=lambda q,opened:[((r.doc,1),[(r,.43 if r is second else .98)]) for r in reader.rows]
        q=Question(query,reader)
        q.parts=plan.parts
        self.assertIn(second,reader.packet(q,[]))
        self.assertIn('Harbor cruise duration',q.parts)


class EvidenceBoundaries(TestCase):
    def reader(self):
        reader=Reader.__new__(Reader)
        reader.index=SimpleNamespace(web=SimpleNamespace(hidden=set()))
        reader.public=SimpleNamespace(scope=set(),title=title)
        reader.rows=[]
        reader.field_keys={}
        reader.pages=defaultdict(list)
        reader.posts=defaultdict(set)
        reader.literal=defaultdict(set)
        reader.spellings=defaultdict(set)
        reader.by_reference=defaultdict(list)
        return reader

    def test_inline_reference_keeps_following_columns_in_the_same_record(self):
        reader=self.reader()
        reader.add(Line('a','web','Workshop = Glass (https://example.org/crafts) | Duration = 17 days | Cost = 450'))
        reader.add(Line('a','web','Workshop = Fabric (https://example.org/textile) | Duration = 23 days'))
        self.assertEqual([r.text for r in reader.rows],
                         ['Workshop = Glass | Duration = 17 days | Cost = 450',
                          'Workshop = Fabric | Duration = 23 days'])
        self.assertEqual(reader.literal['450'],{0})
        self.assertNotIn('example',reader.literal)

    def test_link_removal_cannot_disclose_unsupported_contact_or_join_prose(self):
        reader=self.reader()
        reader.add(Line('a','web','סדנה = קרמיקה (https://example.org/attend) | כתובת = test@example.org'))
        reader.add(Line('a','web','Climbing begins now (https://example.org/ski) except on Fridays'))
        self.assertFalse(any('@' in row.text or 'Fridays' in row.text for row in reader.rows))

    def joint(self,extra,main='E1',other=None):
        rows=[Line('a','sheet','Bicycle lane use 2036 morning 42'),
              Line('a','sheet','Bicycle lane use 2036 afternoon 91'),
              Line('a','sheet','Bicycle lane use 2035 afternoon 12')]
        if other:
            rows.append(other)
        query='Bicycle lane use by shift in 2036?'
        reply=dict(checks={'F1':main},gap='none',companions={'F1':extra})
        chat=Mock(side_effect=[dict(needs=['Bicycle lane use by shift'],operation='none'),reply])
        request=FactRequest(query,chat,None)
        return request.check(rows,title,proposed=rows[:3]),chat,rows

    def test_grouped_question_can_require_several_independently_checked_fields(self):
        (claims,gap),chat,rows=self.joint(['E2'])
        self.assertEqual(gap,'')
        self.assertEqual(claims,[(r,r.text) for r in rows[:2]])
        choices=chat.call_args.args[2]['properties']['companions']['properties']['F1']
        self.assertEqual(set(choices['items']['enum']),{'E1','E2'})
        self.assertEqual(chat.call_count,2)

    def test_no_extra_period_unproposed_alternative_or_missing_primary(self):
        other=Line('b','sheet','Bicycle lane use 2036 forecast 99')
        for extra,main in [(['E3'],'E1'),(['E4'],'E2'),(['E1'],'missing_value'),
                           (['E2','E2'],'E1'),(['E1'],'E1'),('E2','E1')]:
            with self.subTest(extra=extra,main=main):
                answer,_,_=self.joint(extra,main,other)
                self.assertIsNone(answer)

    def test_bare_long_number_cannot_switch_to_another_record(self):
        question='Which collection schedule applies to zone 631947?'
        rows=[Line('a','record','Zone 631948 collection schedule is Monday.'),
              Line('a','record','Zone 631947 collection schedule is Friday.')]
        (claims,gap),_,chat=review(question,['collection schedule'],rows,{'F1':'E1'})
        self.assertEqual(claims,[])
        self.assertTrue(gap)
        self.assertNotIn('E1',chat.call_args.args[2]['properties']['checks']['properties']['F1']['enum'])
        (claims,gap),_,_=review(question,['collection schedule'],rows,{'F1':'E2'})
        self.assertEqual(claims,[(rows[1],rows[1].text)])
        self.assertFalse(gap)

    def test_grouped_amount_date_and_link_are_not_record_keys(self):
        from source_reader import record_numbers
        text='310,247,911, 45800 ₪, $ 12800, 23/07/2037, 72008/2034, https://county.org/213141'
        self.assertFalse(record_numbers(text))
        self.assertEqual(record_numbers('Code 063829 in 2032?'),{'063829'})

    def test_a_published_figure_can_be_checked_even_when_no_outcome_was_requested(self):
        query='What is the annual attendance target for West Pier Observatory?'
        item=Line('notice','web','West Pier Observatory annual attendance target is 8600 visitors.')
        reply=dict(checks={'F1':'missing_outcome'},gap='none')
        for quote,expected in [('8600 visitors',True),('7000 visitors',False),('West Pier Observatory',False)]:
            check=dict(checks='explicit',quote=quote)
            chat=Mock(side_effect=[dict(needs=['annual attendance target'],operation='none'),reply,check])
            request=FactRequest(query,chat,-1)
            claims,gap=request.check([item],title,proposed=[item])
            self.assertEqual(chat.call_count,3)
            self.assertEqual(bool(claims),expected)
            self.assertEqual(bool(gap),not expected)
        # One unverified, similarly named word does not license a recovery.
        row=Line('x','web','Pier concession tickets are 30 dollars.')
        chat=Mock(side_effect=[dict(needs=['annual attendance target'],operation='none'),reply])
        claims,gap=FactRequest(query,chat,None).check([row],title,proposed=[row])
        self.assertFalse(claims)
        self.assertEqual(chat.call_count,2)

    def test_typed_proposal_cannot_resolve_a_conflict_or_lift_a_veto(self):
        row=Line('n','web','המועד האחרון להגשת ציורים לתערוכה הוא יום ראשון בשעה עשר.')
        question='מה המועד האחרון להגשת ציורים לתערוכה?'
        for status in ['private','live','conflict','unrelated','additional']:
            reply=dict(checks={'F1':'missing_outcome'},gap=status)
            chat=Mock(side_effect=[dict(needs=['מועד להגשת ציורים'],operation='none'),reply])
            claims,_=FactRequest(question,chat,None).check([row],title,proposed=[row])
            self.assertFalse(claims)
            self.assertEqual(chat.call_count,2)

    def test_independent_topics_on_one_page_need_separate_support(self):
        query='What did the committee decide on river dredging and theater lighting?'
        needs=['committee decision river dredging','committee decision theater lighting']
        rows=[Line('minutes','decision','The committee approved river dredging.'),
              Line('minutes','decision','The committee rejected theater lighting.')]
        (claims,gap),_,chat=review(query,needs,rows,dict(F1='E1',F2='E1'))
        self.assertEqual(claims,[(rows[0],rows[0].text)])
        self.assertEqual(gap,'missing_value')
        choices=chat.call_args.args[2]['properties']['checks']['properties']
        self.assertNotIn('E2',choices['F1']['enum'])
        self.assertNotIn('E1',choices['F2']['enum'])
        (claims,gap),_,_=review(query,needs,rows,dict(F1='E1',F2='E2'))
        self.assertEqual(len(claims),2)
        self.assertFalse(gap)

    def test_single_cross_subject_summary_and_tied_sources_remain_eligible(self):
        q='מה אושר עבור תאורת הרחובות ובניית הגשרים?'
        needs=['תאורת הרחובות','בניית הגשרים']
        rows=[Line('x','decision','אושרו תאורת הרחובות ובניית הגשרים.'),
              Line('y','decision','הוגשה הצעה לתאורת הרחובות.'),
              Line('z','decision','הוגשה הצעה לבניית הגשרים.')]
        (claims,gap),_,chat=review(q,needs,rows,dict(F1='E1',F2='E1'))
        self.assertEqual(claims,[(rows[0],rows[0].text)])
        self.assertFalse(gap)
        self.assertIn('E1',chat.call_args.args[2]['properties']['checks']['properties']['F2']['enum'])

    def test_unambiguous_record_key_nominates_a_whole_row_before_other_publications(self):
        reader=self.reader()
        reader.add(Line('soil','registry','Sample 774253 · Sulphur 12 mg'))
        reader.add(Line('soil','registry','Sample 774254 · Sulphur 93 mg'))
        reader.sync=Mock()
        reader.names=SimpleNamespace(find=lambda q:{})
        reader.select=Mock(return_value=['verified record'])
        reader.public.select=Mock(return_value=['other result'])
        chat=Mock(return_value=dict(needs=['sulphur measure'],operation='none'))
        self.assertEqual(reader.answer('Sulphur in sample 774253?',None,chat,None,{},(),''),['verified record'])
        reader.public.select.assert_not_called()
        # A reference appearing in the question alone does not select an archive.
        self.assertEqual(reader.answer('Sulphur in sample 774255?',None,chat,None,{},(),''),['other result'])
        self.assertEqual(reader.select.call_count,1)
        reader.index.web.hidden.add('soil')
        self.assertEqual(reader.answer('Sulphur in sample 774253?',None,chat,None,{},(),''),['other result'])
        self.assertEqual(reader.select.call_count,1)

    def test_key_survives_large_table_and_dense_distractors(self):
        reader=self.reader()
        for i in range(150):
            reader.add(Line('vehicles','record','Fleet vehicle registration address '+str(828000+i)))
        reader.add(Line('vehicles','record','Fleet vehicle 932177 at Juniper Street.'))
        last=len(reader.rows)-1
        q=Question('Fleet vehicle registration address 932177?',reader)
        dense={i:1.0 for i in range(last)}
        keep=reader.shortlist(q,list(range(last+1)),dense)
        self.assertIn(last,keep)
        self.assertNotIn(last,reader.shortlist(q,list(range(last)),dense))
        reader.candidates=lambda q,opened:[(('vehicles',1),[(reader.rows[i],dense.get(i,0)) for i in keep])]
        self.assertIn(reader.rows[last],reader.packet(q,[]))
