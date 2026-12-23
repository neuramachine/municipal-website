"""Source boundaries and multi-part questions. All examples are fabricated."""
import json
from types import SimpleNamespace
from unittest import TestCase
import pymupdf
import paper_records as paper
import public_records as records
import source_reader as reader


class SourceLocation(TestCase):
    def locate(self,rows,part,other=(),selector='Minutes',owners=(3,),count=2,sheets=None):
        import decision_claims as dc
        sheets=sheets or {3:[(20*j,r) for j,r in enumerate(rows)]}
        quoted=' […] '.join(other or [part])
        return dc.repeated_location(part,quoted,sheets,3,count,selector,set(owners))

    def test_an_answer_needs_quoted_anchors_on_both_sides(self):
        pre='The playing fields need maintenance'
        post='The club will cover materials'
        part='Work has started'
        response='Lou Moss: · Work has started.'
        mention='Rae Wood: I understand Work has started this month.'
        rows=[pre,response,mention,post]
        parts=(pre,part,post)
        self.assertEqual(self.locate(rows,part,parts),3)
        for change in ([pre,mention,mention,post],[pre,response,response,post],
                       [pre,response+' · 17',mention,post],[pre,response[:-1]+'?',mention,post],
                       [pre,'Lou Moss: No, '+part+'.',mention,post],[post,response,mention,pre]):
            self.assertIsNone(self.locate(change,part,parts))
        self.assertIsNone(self.locate(rows,part,parts[:2]))
        self.assertIsNone(self.locate(rows,part,parts,owners=(4,)))
        self.assertIsNone(self.locate(rows,part,parts,count=3))
        self.assertIsNone(self.locate(rows,part,parts,selector=''))
        self.assertIsNone(self.locate(rows,part,parts,sheets={
            3:list(enumerate(rows)),4:[(0,part)]}))

    def test_question_requires_full_response_and_following_evidence(self):
        pre='We chose a location for rehearsals'
        post='The hall is accessible to everyone'
        part='Above the theatre'
        rows=[pre,'Jo Lim: '+part+'?','Lu Lim: '+part+'. '+post+'.']
        self.assertEqual(self.locate(rows,part,(pre,part,post)),3)
        self.assertIsNone(self.locate(rows[:2]+['Lu Lim: '+part+'. Maybe.',post],part,(pre,part,post)))

    def test_only_an_identified_signed_action_can_resolve_a_vote(self):
        lead='The council grants an extension.'
        part='Work has not begun'
        rows=['Application 481-3/2022','Residents say '+part+'.','Decision:',lead,part+'.']
        self.assertEqual(self.locate(rows,part,selector='481-3/2022'),3)
        self.assertEqual(self.locate(rows,part,(lead,part)),3)
        self.assertIsNone(self.locate(rows,part,selector='481-3/2021'))
        self.assertIsNone(self.locate(rows+['Decision:'],part,(lead,part)))
        self.assertIsNone(self.locate(rows[:-1]+[part+'?'],part,(lead,part)))
        self.assertIsNone(self.locate(rows[:-2]+[lead[:-1],part],part,(lead,part)))
        self.assertIsNone(self.locate(rows[:-1]+['Note · '+part],part,(lead,part)))


class PublicFields(TestCase):
    def test_public_institution_fields_stay_with_their_row(self):
        school=dict(shem_yishuv='נתניה',shem_misgeret='אלומות',migzar='כללי',
                    semel_misgeret_irgunit=154277,sug_pikuach='עצמאי',maamad='מוכר',
                    objectId=99241,private_note='private')
        other=dict(school,shem_yishuv='עפולה',sug_pikuach='אחר')
        data=dict(features=[dict(properties=school),dict(attributes=other)])
        [(text,raw)]=list(records.feature_records(data,'נתניה'))
        self.assertIn('סוג פיקוח עצמאי',text)
        self.assertIn('סמל מוסד 154277',text)
        self.assertEqual(json.loads(raw)['maamad'],'מוכר')
        self.assertFalse(any(s in text+raw for s in ('אחר','עפולה','99241','private')))

    def test_contacts_are_boundaries_not_neighbouring_content(self):
        before='יעד הפעילות הוא לסייע לעולים חדשים בתעסוקה'
        after='זכאים להגיש בקשה תושבי האזור'
        lines=[before,'מוקד: 054-1234567','דואר: desk@example.invalid',after]
        self.assertEqual(list(records.public_paragraphs('\n'.join(lines),directory=True)),[before,after])
        self.assertFalse(list(records.public_paragraphs('טלפון = לא זמין\nטלפון = 03-9876543',directory=True)))

    def test_flattened_fields_exclude_unfinished_tail(self):
        sentence='מחוז: צפון סיווג: דרך מקומית קבוצה: ציבורית'
        self.assertEqual(records.labelled_preview(sentence+' אחריות: יחי'),sentence)
        for bad in [sentence, sentence+' מחוז: אחר',sentence+' פרטים: 0987654321',
                    'Home: Next: About: History: Search',sentence+' | next: draft']:
            self.assertFalse(records.labelled_preview(bad))

    def test_ruled_sections_do_not_share_totals(self):
        with pymupdf.open() as doc:
            pg=doc.new_page()
            for y,label,num in [(130,'Applications',18),(270,'Inspections',36)]:
                pg.insert_text((42,y-5),label,fontsize=10)
                for yy in range(y,y+81,20):
                    pg.draw_line((40,yy),(250,yy))
                for x in [40,160,250]:
                    pg.draw_line((x,y),(x,y+80))
                for i,(key,value)in enumerate([('','Count'),('Open',1),('Closed',num-1),('Total',num)]):
                    if key:pg.insert_text((43,y+14+20*i),key,fontsize=10)
                    pg.insert_text((165,y+14+20*i),str(value),fontsize=10)
            rows=paper.printed_grid(pg,paper.characters(pg))
            totals=[s for s in rows if 'Total'in s]
            self.assertEqual(totals,['Applications · Total | Count = 18','Inspections · Total | Count = 36'])

    def test_unclear_caption_cannot_be_attached_to_another_table(self):
        with pymupdf.open() as doc:
            pg=doc.new_page()
            pg.insert_text((35,78),'Much earlier',fontsize=10)
            pg.insert_text((302,126),'Other section',fontsize=10)
            for y in [130,152,174]:
                pg.draw_line((40,y),(240,y))
            for x in [40,140,240]:
                pg.draw_line((x,130),(x,174))
            for x,y,value in [(44,145,'Type'),(145,145,'Value'),(44,165,'Large'),(145,165,'41')]:
                pg.insert_text((x,y),value,fontsize=10)
            self.assertEqual(paper.printed_grid(pg,paper.characters(pg)),['Type = Large | Value = 41'])



class NoticeDates(TestCase):
    def test_versions_keep_all_dates_and_never_infer_a_winner(self):
        from municipal_tenders import Tenders
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from hashlib import sha256
        folder=Path(self.enterContext(TemporaryDirectory()))
        title='מכרז 73/2031 לשיפוץ הספרייה העירונית'
        records=[]
        for i,end in enumerate(['07/09/2031','22/09/2031']):
            html=('<main><table><tr><th>שם המכרז</th><th>מועד פרסום המכרז</th><th>מועד סיום המכרז</th></tr>'
                  f'<tr><td>{title}</td><td>01/08/2031</td><td>{end}</td></tr></table></main>')
            (folder/str(i)).write_text(html)
            records.append(dict(valid=True,layout='detail',title=title,doc=str(i),sha=sha256(html.encode()).hexdigest()))
        cat=SimpleNamespace(source=lambda d:(folder/d,'text/html',records[int(d)]['sha']))
        index=Tenders.__new__(Tenders)
        index.city='נהריה'
        index.by_key={'73/2031':records}
        question='מתי נסגר מכרז 73/2031 לשיפוץ הספרייה העירונית?'
        found=index.dated_notices(question,cat)
        self.assertEqual([s['ident']for s in found],['0','1'])
        for item,end in zip(found,['07/09/2031','22/09/2031']):
            self.assertIn(end,item['focus']['text'])
            self.assertIn(end,item['body'])
        self.assertIn('שונים',found[0]['focus']['text'])
        for invalid in ['האם מכרז 73/2031 עדיין פתוח?', 'מתי נסגר מכרז 73/2031 לתכנון מגרש הכדורגל?',
                        'מה מועד סיור הקבלנים למכרז 73/2031?', 'מתי נסגר מכרז 73/2031 ומכרז 80/2031?']:
            self.assertFalse(index.dated_notices(invalid,cat))
        for change in [dict(valid=False),dict(blocked=['closing']),dict(listing_conflict=True),
                       dict(fields=dict(cancellation='בוטל'))]:
            index.by_key['73/2031']=[records[0],dict(records[1],**change)]
            self.assertFalse(index.dated_notices(question,cat))

class JointEvidence(TestCase):
    def test_grammar_is_per_fact_and_rejects_invalid_groups(self):
        import local_answers as api
        from unittest.mock import patch
        available=['E1','E2','E4','missing_value']
        spec=api.schema(dict(
            checks=api.schema({f:dict(type='string',enum=available)for f in ('F1','F2')}),
            companions=api.schema(dict(F1=api.array(dict(type='string',enum=['E1','E4']),1))),
            gap={'type':'string','enum':['none']}))
        def check(value,**add):
            payload=dict(checks=dict(F1=value,F2='E2'),gap='none',**add)
            with patch.object(api,'chat',return_value=payload)as chat:
                chosen=api.evidence_chat('check',{},spec,99,0,timeout=1)
            grammar=chat.call_args.args[2]['properties']
            self.assertNotIn('companions',grammar)
            choices=grammar['checks']['properties']
            self.assertEqual(choices['F1']['enum'],[*available,'E1+E4'])
            self.assertEqual(choices['F2']['enum'],available)
            return chosen
        self.assertEqual(check('E1+E4'),dict(checks={'F1':'E1','F2':'E2'},gap='none',
                                              companions={'F1':['E4']}))
        for value in available:
            self.assertEqual(check(value)['companions'],{'F1':[]})
        for value in ('E1+E1','E1+E2','E1+E9','E4+E1','E4+missing_value',None):
            self.assertIsNone(check(value))
        self.assertIsNone(check('E1',companions={'F1':['E1']}))


class DisclosureBoundaries(TestCase):
    def test_missing_fact_guard_uses_full_publication_names(self):
        names=reader.PublicationNames([('x','מרוץ הנשים השנתי'),('y','רשימת מרכזי אימון'),
                                       ('z','ערב המתנדבים השנתי והזוכים במלגות')],set())
        guessed={d:s[:3] for d,s in names.names.items()}
        self.assertEqual(set(names.required(guessed)),{'x','y'})
        self.assertEqual(set(names.required(names.names)),{'x','y','z'})

    def test_closing_before_publication_cannot_establish_a_deadline(self):
        import municipal_tenders as mt
        row=f'{mt.TITLE} = סיור תכנון | {mt.PUBLISHED} = 12/06/2032 17:00 | {mt.CLOSING} = 11/06/2032 09:00 | תנאי = במשרד'
        valid=row.replace('11/06','13/06')
        self.assertTrue(mt.notice_text(row).startswith(row))
        self.assertIn('קודם',mt.notice_text(row))
        for v in (valid,row.replace('11/06','--/--'),row+' | '+row,row.replace(mt.TITLE,'מכרז')):
            self.assertEqual(mt.notice_text(v),v)


class PublishedLookup(TestCase):
    def setUp(self):
        self.rd=reader.Reader.__new__(reader.Reader)
        self.rd.rows=[]
        self.rd.index=SimpleNamespace(versions={})
        self.rd.public=SimpleNamespace(title=lambda r:r.heading,scope=set())
        self.rd.exceptions=set()

    def test_complete_numbered_decisions_require_all_bindings_and_set_approval(self):
        from unittest.mock import Mock,patch
        rows=[records.Line(str(i),'decision',f'פרוטוקול דיון בבקשה {i}',fields=i)for i in (840,913)]
        self.rd.public.compared_applications=Mock(return_value=rows)
        proofs={i:dict(pages=[i-800],body='literal quote',focus=dict(record=str(i)))for i in (840,913)}
        self.rd.bind_decisions=Mock(return_value=(rows,proofs))
        job=SimpleNamespace(chat=Mock(return_value=dict(checks='latest_first')),keep=None,operation='none')
        query='מה ההחלטות ביחס לשתי הבקשות 840 ו-913 מהמאוחרת למוקדמת?'
        with patch.object(reader.public_search,'verified',return_value=True):
            a=self.rd.numbered_decisions(query,job)
            self.assertEqual([(r['ident'],r['page'])for r in a],[('913',113),('840',40)])
            job.chat.return_value=dict(checks='blocked')
            self.assertEqual(self.rd.numbered_decisions(query,job),[])
            job.chat.return_value=dict(checks='incomplete')
            self.assertIsNone(self.rd.numbered_decisions(query,job))
            job.chat.reset_mock()
            self.rd.bind_decisions.return_value=(rows[:1],proofs)
            self.assertIsNone(self.rd.numbered_decisions(query,job))
            self.rd.public.compared_applications.return_value=rows*2
            self.assertIsNone(self.rd.numbered_decisions(query,job))
            job.chat.assert_not_called()

    def test_map_locator_is_local_private_and_unambiguous(self):
        from unittest.mock import Mock,patch
        props=dict(shem_misgeret='המקיף החדש',shem_yishuv='הרצליה',sug_chinuch='מיוחד',
                   objectId=8369,semel_misgeret_irgunit=263533)
        data=dict(type='Feature',properties=props)
        line,=records.feature_lines('x',data,'הרצליה')
        self.rd.rows=[line]
        query='מה שם מוסד החינוך ברשומת המפה 8369?'
        job=SimpleNamespace(chat=Mock(side_effect=[dict(checks='map_record'),dict(checks='E1')]),
                            keep=None,operation='none')
        with patch.object(reader.public_search,'verified',return_value=True):
            hits=self.rd.typed_lookup(query,job)
            self.assertIn('המקיף החדש',hits[0]['focus']['text'])
            self.assertNotIn('8369',str(hits))
            self.assertNotIn('8369',str(job.chat.call_args.args[1]['fields']))
            self.assertEqual(job.chat.call_args_list[0].args[1],dict(question=query))
            job.chat.side_effect=[dict(checks='other')]
            self.assertIsNone(self.rd.typed_lookup(query,job))
            for steps in [[dict(checks='ambiguous')],[dict(checks='map_record'),dict(checks='missing')],
                          [dict(checks='E1')],[dict(checks='map_record'),dict(checks='E2')]]:
                job.chat.side_effect=steps
                self.assertEqual(self.rd.typed_lookup(query,job),[])
        self.assertFalse(self.rd.lookup_candidates(query.replace('8369','2032')))
        self.assertFalse(self.rd.lookup_candidates(query.replace('8369','8368')))
        self.assertFalse(self.rd.lookup_candidates('כמה עסקים נפתחו בשנת 8369?'))
        self.rd.rows.extend(records.feature_lines('y',data,'הרצליה'))
        self.assertFalse(self.rd.lookup_candidates(query))

    def test_matching_reports_can_describe_older_transactions(self):
        q='לפי דוח תשלומים לחודש הראשון בשנת 2034 מה היה סכום התשלום לציוד מתנפח לפארק הדרומי?'
        xs=[records.Line(str(i),'sheet','ציוד מתנפח לפארק הדרומי · תאריך מסמך 01/07/2028 · סכום התשלום 88 ILS',
                         heading=f'דוח תשלומים · חודש 1 לשנת {i}') for i in (2033,2034)]
        self.rd.rows=xs
        self.assertEqual(self.rd.lookup_candidates(q),('published_report',[xs[1]]))
        self.assertFalse(self.rd.lookup_candidates(q.replace('2034','2035')))
        self.assertFalse(self.rd.lookup_candidates(q.replace('הראשון','השלישי')))
        self.assertFalse(self.rd.lookup_candidates(q.replace('הראשון','3')))
        self.assertFalse(self.rd.lookup_candidates(q.replace('2034','2033 או 2034')))

    def test_publication_needs_an_independent_printed_key_and_name(self):
        claim='מחוז: מזרח שימוש: מבני ציבור נושא: מקלטים'
        caption='תוכנית 310-81128 פארק היער הירוק'
        capture=records.Line('signed','preview',claim,heading=caption)
        self.rd.rows=[capture]
        self.rd.pages={('signed',1):[0]}
        self.rd.index.versions={'signed':dict(kind='publisher_text_view')}
        self.rd.names=reader.PublicationNames([('signed',caption)],set())
        q=SimpleNamespace(ids={'310-81128'},named=self.rd.names.find(caption))
        def feature(name,number):
            obj={'type':'Feature','properties':dict(pl_name=name,pl_number=number,jurstiction_area_name='צפת')}
            return next(records.feature_lines('plan',obj,'צפת'))
        correct=feature('פארק היער הירוק','310-81128')
        self.assertEqual(self.rd.linked_capture(q,[correct]),(capture,correct))
        self.assertFalse(self.rd.linked_capture(q,[]))
        self.assertFalse(self.rd.linked_capture(q,[feature('פארק היער הירוק','310-81828')]))
        self.assertFalse(self.rd.linked_capture(q,[feature('פארק המדע והספורט','310-81128')]))
        self.rd.index.versions={}
        self.assertFalse(self.rd.linked_capture(q,[correct]))


class CoverageMechanics(TestCase):
    def test_chronology_requires_distinct_real_publication_dates(self):
        def item(doc,stamp):
            return records.Line(doc,'web','פורסם בתאריך: '+stamp)
        dates=[item('one','01/04/2038'),item('two','21/11/2037')]
        check=reader.public_search.publication_order
        self.assertIn('המוקדם',check(dates)['two'])
        self.assertEqual(check(dates),check(dates[::-1]))
        for bad in (dates[:1],dates+dates[:1],dates+[item('three','03/03/2038')],
                    [dates[0],item('two','30/02/2035')],[dates[0],item('two','01/04/2038')],
                    [dates[0],records.Line('two','web','מועד הסיום: 04/04/2035')]):
            self.assertEqual(check(bad),{})

    def test_amount_comparison_names_the_higher_side_only_if_known(self):
        import answer_arithmetic as ar
        def compare(a,b):
            items=[dict(basis='decision',text=t) for t in (a,b)]
            return ar.budget_comparison('מה הפער בין שני סעיפי התקציב?',items)
        a='01.02.2030 · טיפוח הגינה · אושרו 54,000 ₪.'
        b='03.02.2031 · רכישת ספרים · אושרו 19,000 ₪.'
        self.assertEqual(compare(a,b),compare(b,a))
        self.assertIn('01.02.2030',compare(a,b)[0]['unit'])
        self.assertNotIn('03.02.2031',compare(a,b)[0]['unit'])
        self.assertIn('שווים',compare(a,b.replace('19,000','54,000'))[0]['unit'])
        self.assertFalse(compare(a,b.replace('₪','עותקים')))

    def test_period_reduction_requires_a_common_series_and_both_periods(self):
        from unittest.mock import Mock
        rd=reader.public_search.PublicSearch.__new__(reader.public_search.PublicSearch)
        rd.scope=set()
        rd.title=lambda r:r.heading
        query='כמה נסיעות דווחו ברכבת התחתית בתאריכים 01/04/2037 ו-01/05/2037?'
        rows=[records.Line(str(i),'statistic',f'נסיעות {30+i} · 01/0{i}/2037','הרכבת התחתית') for i in (4,5)]
        fillers=[records.Line(str(i),'web','הספרייה פתוחה') for i in range(3)]
        packet=rows+fillers
        rd.statistical_series=Mock(return_value=rows)
        def select(v):return rd.dated_rows(query,v,reader.FactRequest)
        self.assertEqual(select(packet),rows)
        rd.statistical_series.return_value=[rows[0],rows[0]]
        self.assertEqual(select(packet),packet)
        rd.statistical_series.return_value=[rows[0],records.Line('x','statistic',rows[1].text,'מערכת אחרת')]
        self.assertEqual(select(packet),packet)
        rd.statistical_series.return_value=rows
        rd.scope={'רכבת','התחתית'}
        self.assertEqual(select(packet),packet)

    def test_matching_captions_do_not_override_a_competing_literal(self):
        from unittest.mock import Mock
        q='באיזה מחוז נמצא הפרויקט ומי המפקח?'
        req=reader.FactRequest(q,Mock(return_value=dict(needs=['מחוז','מפקח'],operation='none')),None)
        labels={'E1':(None,'מחוז: מזרח מפקח: רשות מקומית'), 'E2':(None,'מפקח: נטע לוי')}
        allowed={k:list(labels) for k in req.needs}
        req.printed_labels(labels,allowed,'E1')
        self.assertEqual(allowed,{'F1':['E1'],'F2':['E1','E2']})

    def test_only_a_whole_statistical_page_can_use_the_column_reader(self):
        from unittest.mock import Mock
        rd=reader.Reader.__new__(reader.Reader)
        rd.sync=Mock()
        loc=('station',2)
        first=records.Line('station','statistic','כניסות · תחנה צפונית · 230 · 2034',page=2)
        second=records.Line('station','statistic','יציאות · תחנה צפונית · 190 · 2034',page=2)
        rd.pages={loc:[0,1]}
        rd.rows=[first,second]
        selected={'doc':'station','page':2}
        expected=[dict(ident='station',page=2)]
        rd.public=SimpleNamespace(rows=[second,first],sources={loc:[0,1]},select=Mock(return_value=expected))
        self.assertTrue(rd.statistical_page(loc))
        query='מה הפער בין כניסות ליציאות?'
        self.assertIs(rd.answer(query,selected,Mock(),None,{},(),''),expected)
        self.assertEqual(rd.public.select.call_count,1)
        self.assertEqual(rd.public.select.call_args.args[:2],(query,selected))
        self.assertFalse(rd.statistical_page(('station',3)))
        rd.public.sources[loc]=[0]
        self.assertFalse(rd.statistical_page(loc))
        rd.public.sources[loc]=[0,1]
        rd.public.rows[1]=records.Line('station','statistic',first.text,page=3)
        self.assertFalse(rd.statistical_page(loc))
        rd.public.rows[1]=first
        rd.rows[1]=records.Line('station','page','לרכישת כרטיס יש לפנות לדלפק',page=2)
        self.assertFalse(rd.statistical_page(loc))

    def test_one_question_with_two_separate_notices_and_attachments(self):
        from unittest.mock import Mock
        parts=['מה המחיר להשכרת אופניים חשמליים בטיילת באביב',
               'ומה המועד לסגירת הרשמה לסדנת קרמיקה מתקדמת בנמל?']
        req=reader.FactRequest(', '.join(parts),Mock(return_value=dict(needs=parts,operation='none')),None)
        rows=[records.Line('a','pdf','השכרת אופניים חשמליים בטיילת באביב'),
              records.Line('a','pdf','המחיר נקבע על 20 ₪'),
              records.Line('b','notice','מועד לסגירת הרשמה לסדנת קרמיקה מתקדמת בנמל'),
              records.Line('b','notice','המועד נקבע לחודש הבא')]
        labels={str(i):(r,r.text) for i,r in enumerate(rows)}
        allowed={k:list(labels) for k in req.needs}
        req.clause_sources(labels,allowed)
        self.assertEqual(allowed,{'F1':['0','1'],'F2':['2','3']})

    def test_ruled_table_preserves_the_sum_relation_without_assigning_an_answer(self):
        from unittest.mock import Mock
        rows=[records.Line('x','pdf','מסירות · '+label+' | ספרים = '+n,fields='ruled_grid')
              for label,n in [('אביב','5'),('סתיו','7'),('סכום','12')]]
        mock=Mock(side_effect=[dict(needs=['כמה ספרים נמסרו'],operation='none'),
                               dict(checks=dict(F1='missing_value'),gap='none')])
        job=reader.FactRequest('כמה ספרים נמסרו בסך הכול?',mock,None)
        result=job.check(rows,lambda r:r.doc)
        self.assertFalse(result[0])
        self.assertEqual(mock.call_args.args[1]['fields'][-1][-1],{'equals_sum_of':['E1','E2']})

    def test_service_link_preserves_the_literal_names_and_leading_zeroes(self):
        read=reader.public_search.service_parameters
        published='דף השירות https://host.invalid/#/start?branchCode=012&formId=44'
        q='מה קוד הסניף בקישור?'
        self.assertEqual(read(q,published),'קוד סניף (branchCode) = 012 · מספר טופס (formId) = 44')
        self.assertFalse(read('מה שעות הפעילות?',published))
        for tail in ('&branchCode=3','&secret=a','&actorId=13','&formId=','&cityId=123456789'):
            self.assertFalse(read(q,published+tail))

    def test_entire_set_requires_an_explicit_verdict_and_no_unresolved_fact(self):
        from unittest.mock import Mock
        rows=[records.Line(str(i),'web',f'תקופת התוכנית {i} חודשים') for i in (3,5,7)]
        def read(scope='entire_set',chosen='E1',gap='none'):
            mock=Mock(side_effect=[dict(needs=['תקופות התוכנית'],operation='none'),
                 dict(checks=dict(F1=chosen),gap=gap,companions=dict(F1=[]),coverage=scope)])
            job=reader.FactRequest('מה תקופות התוכנית?',mock,None)
            return job.check(rows,lambda r:r.doc,proposed=rows,collection='the three stages')
        self.assertEqual(len(read()[0]),3)
        self.assertEqual(len(read('only_checked')[0]),1)
        self.assertEqual(len(read(gap='additional')[0]),1)
        self.assertEqual(read(gap='private'),([], 'private'))
        self.assertIsNone(read('invented'))

    def test_dates_belong_to_their_own_verified_observation(self):
        r=records.Line('a','extract','רופאים 16','דוח · 2034-04-01',fields={'receipt':'a'})
        self.assertEqual(reader.FactRequest.periods('2034',r,r.text),{(2034,4)})
        altered=records.Line('x','record',r.text,r.heading)
        self.assertFalse(reader.FactRequest.periods('2034',altered,r.text))

    def test_same_project_series_requires_requested_count_and_single_year(self):
        search=reader.public_search.PublicSearch.__new__(reader.public_search.PublicSearch)
        decisions={i:({'id':i,'date':f'2036-0{i}-03'},) for i in (1,2,3,4)}
        context=SimpleNamespace(decisions=decisions,issues={i:{'b'} for i in decisions},
                                projects={'b':'שיפוץ גני הדרום'})
        search.index=SimpleNamespace(context=context)
        a,b,c,d=[records.Line(str(i),'decision','דיון בחלופות',fields=i)for i in decisions]
        search.rows=[a,c,b]
        q='סדר את שלוש הישיבות על שיפוץ גני הדרום בשנת 2036'
        self.assertEqual(search.project_series(q,[c,a]),[a,b,c])
        self.assertFalse(search.project_series(q.replace('2036','2035'),[c,a]))
        self.assertFalse(search.project_series(q.replace('שלוש','ארבע'),[c,a]))
        search.rows.append(d)
        self.assertFalse(search.project_series(q,[c,a]))
        context.issues[1]={'a'}
        self.assertFalse(search.project_series(q,[c,a]))


class AnswerCoverage(TestCase):
    def request(self,query,needs):
        return reader.FactRequest(query,lambda *a,**kw:dict(needs=needs,operation='none'),None)
    def allowed(self,query,needs,items):
        request=self.request(query,needs)
        labels={f'E{i}':(row,row.text)for i,row in enumerate(items,1)}
        return request.admissible(labels,lambda r:r.doc)

    def test_mixed_directory_types_must_still_identify_each_institution(self):
        query='מהן הכתובות של בית הדקל, מועדון השחר ומגדלור?'
        needs=['כתובת בית הדקל','כתובת מועדון השחר','כתובת מגדלור']
        rows=[records.Line('a','summary','בית הדקל בדרך הירוקה 14'),
              records.Line('b','record','מועדון השחר ברחוב הנמל 33'),
              records.Line('c','summary','מגדלור נמצא ברחוב החדש 22')]
        self.assertEqual(self.allowed(query,needs,rows),dict(F1=['E1'],F2=['E2'],F3=['E3']))
        joint=records.Line('z','summary','בית הדקל ומגדלור נמצאים ברחוב החדש 22')
        for v in self.allowed(query,needs,[joint,*rows]).values():
            self.assertTrue(v)
        self.assertIn('E1',self.allowed(query,needs,[joint,*rows])['F3'])

    def test_joined_hebrew_years_do_not_change_sign_or_disappear(self):
        self.assertEqual(reader.numbers('ב־2031 וב־2032'),{'2031','2032'})
        self.assertEqual(reader.numbers('מהנתונים ל-2037 ול-2038.'),{'2037','2038'})
        for value in ['−2032','וב−2032','וב-2032.75','וב-2032%','וב-2001/2035','וב-56','-12.8%']:
            self.assertTrue(any(v.startswith('-')for v in reader.numbers(value)),value)
        rows=[records.Line('a','sheet',f'כניסות · {year} · {n}')
              for year,n in ((2031,70),(2032,74),(2033,83))]
        q='כמה כניסות היו ב־2031 וב־2032?'
        self.assertEqual(self.allowed(q,[q],rows),{'F1':['E1','E2']})

    def test_selected_parallel_columns_keep_their_shared_period(self):
        from unittest.mock import Mock
        q='באומדן מאפריל עד יולי 2034 מה מספר הלידות לעומת מאזן המתנדבים הזמניים והקבועים?'
        needs=['מספר הלידות','מאזן המתנדבים הזמניים והקבועים']
        titles=['מספר הלידות','מאזן המתנדבים הזמניים','מאזן המתנדבים קב׳']
        rows=[records.Line('table','sheet',f'כלל היישובים · {s} 4-7/2034 · {i+30}')
              for i,s in enumerate(titles)]
        request=self.request(q,needs)
        request.chat=Mock(return_value=dict(checks={'F1':'E1','F2':'E2'},
                                       companions={'F1':[],'F2':['E3']},period='one_interval',gap='none'))
        self.assertEqual(request.check(rows,lambda r:r.doc,proposed=rows),([(r,r.text)for r in rows],''))
        self.assertIn('period',request.chat.call_args.args[2]['properties'])
        separate=self.request(q.replace('מאפריל עד יולי','באפריל וביולי'),needs)
        for mode in ('separate_observations','unclear',None):
            separate.chat=Mock(return_value=dict(request.chat.return_value,period=mode))
            _,gap=separate.check(rows,lambda r:r.doc,proposed=rows)
            self.assertEqual(gap,'missing_date')
        # Unselected rows and other periods cannot join on a shared label.
        fields={f'E{i}':(r,r.text)for i,r in enumerate(rows,1)}
        self.assertNotIn('E3',request.admissible(fields,lambda r:r.doc,proposed=rows[:2])['F2'])
        request=self.request(q,[n+' מאפריל עד יולי 2034'for n in needs])
        other=records.Line('table','sheet',rows[2].text.replace('2034','2033'))
        fields['E3']=other,other.text
        self.assertNotIn('E3',request.admissible(fields,lambda r:r.doc,proposed=rows[:2]+[other])['F2'])

    def test_named_contacts_with_one_role_need_an_explicit_set_verdict(self):
        from unittest.mock import Mock
        q='מי שני מדריכי הרכיבה ואיך יוצרים קשר עם כל אחד?'
        needs=['שני מדריכי הרכיבה','יצירת קשר עם כל אחד']
        rows=[records.Line('team','office',n+' · מדריך רכיבה · '+v,
                     fields={'fields':dict(name=n,job='מדריך רכיבה',phone=v)})
              for n,v in [('עידו מגן','04-5550180'),('זוהר ניר','04-5550193')]]
        job=self.request(q,needs)
        for decision,n in [('only_checked',1),('entire_set',2)]:
            job.chat=Mock(return_value=dict(checks={'F1':'E1','F2':'E1'},gap='none',coverage=decision))
            selected,gap=job.check(rows,lambda r:r.doc,proposed=rows)
            self.assertIn('coverage',job.chat.call_args.args[2]['properties'])
            self.assertEqual(selected,[(r,r.text)for r in rows[:n]])
            self.assertFalse(gap)
        rows[1].fields['restricted']=['name']
        job.chat=Mock(return_value=dict(checks={'F1':'E1','F2':'E1'},gap='none'))
        job.check(rows,lambda r:r.doc,proposed=rows)
        self.assertNotIn('coverage',job.chat.call_args.args[2]['properties'])

    def test_field_name_is_not_a_shared_record_identity(self):
        query='מה הכתובת של מועדון הקט רגל ומה הכתובת של מרכז השיט?'
        needs=['כתובת מועדון הקט רגל','כתובת מרכז השיט']
        rows=[records.Line('a','record','כתובת מועדון הקט רגל · רחוב השקד 34'),
              records.Line('b','record','מרכז השיט · הרציף 7')]
        self.assertEqual(self.allowed(query,needs,rows),{'F1':['E1'],'F2':['E2']})
        # A shared organization or an explicit year still constrains the record.
        for common in ['עמותת השחר','2037']:
            qualified=query.replace(' של ',' של '+common+' ')
            filtered=self.allowed(qualified,[n+' '+common for n in needs],
                        [records.Line('a','record',rows[0].text+' · '+common),rows[1]])
            self.assertTrue(all('E2' not in v for v in filtered.values()),common)

    def test_aggregated_request_must_keep_shorter_distinct_label(self):
        query='מספר מבקרי בריכת השחייה העירונית לעומת הקולנוע בשנת 2030?'
        values=['בריכת השחייה העירונית · 2030 · 234', 'קולנוע · 2030 · 93']
        rows=[records.Line('x','statistic',s) for s in values]
        self.assertEqual(self.allowed(query,[query],rows),{'F1':['E1','E2']})
        needs=[query,'מספר מבקרים בשני המוסדות']
        req=self.request(query,needs)
        from unittest.mock import Mock
        chat=req.chat=Mock(return_value=dict(checks={'F1':'E1','F2':'E2'},
                                             companions={'F1':['E2']},coverage='only_checked',gap='none'))
        result=req.check(rows,lambda r:r.doc,proposed=rows)
        self.assertEqual(result,([(r,r.text)for r in rows],''))
        self.assertEqual(set(chat.call_args.args[2]['properties']['companions']['properties']),{'F1'})

    def test_a_rate_is_not_a_phone_number(self):
        query='מה התעריף לבריכה ומה הטלפון של המרכז?'
        needs=['התעריף לבריכה','הטלפון של המרכז']
        rows=[records.Line('doc','sheet','המרכז · התעריף לבריכה הוא 30 ש"ח'),
              records.Line('office','office','המרכז · טלפון 04-8000349')]
        self.assertEqual(self.allowed(query,needs,rows)['F2'],['E2'])

    def test_clause_split_keeps_antecedent_and_year(self):
        question='לפי דוח השירות, כמה פניות היו בשנת 2027, וכמה ב־2028?'
        parts=reader.clauses(question)
        self.assertEqual(len(parts),2)
        self.assertIn('דוח השירות',parts[0])
        self.assertIn('2028',parts[1])
        self.assertFalse(reader.clauses('איזו חברה עוסקת בפיתוח ובינוי בעיר?'))


    def test_official_attachment_needs_link_key_page_and_current_bytes(self):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        folder=Path(self.enterContext(TemporaryDirectory()))
        path=folder/'tender.html'
        raw=b'<base href="https://city.invalid/"><main><a href="uploads/one.pdf">details</a><nav><a href="uploads/two.pdf">old</a></nav></main>'
        path.write_bytes(raw)
        stamp=sha256(raw).hexdigest()
        rec=dict(doc='notice',layout='detail',sha=stamp,valid=True)
        cat=SimpleNamespace(source=lambda doc:(path,'text/html',stamp),rows={'a':dict(sha256='a'),'b':dict(sha256='b')})
        target=reader.Reader.__new__(reader.Reader)
        target.exceptions=set()
        target.index=SimpleNamespace(catalog=cat,tenders=SimpleNamespace(by_key={'98/2031':[rec]}))
        target.publishers={'notice':dict(sha256=stamp,urls=['https://city.invalid/bids/12/']),
            'a':dict(mime='application/pdf',sha256='a',urls=['https://city.invalid/uploads/one.pdf']),
            'b':dict(mime='application/pdf',sha256='b',urls=['https://city.invalid/uploads/two.pdf'])}
        page=lambda doc,num,text:records.Line(doc,'pdf',text,page=num)
        rows=[page('a',3,'Tender 98/2031'),page('a',3,'Capacity 310 people'),
              page('a',4,'Earlier tender 33/2031'),page('b',3,'Tender 98/2031')]
        admit=lambda:target.tender_pages(['notice'],{'98/2031'},rows)
        self.assertEqual(admit(),{('a',3)})
        rec['blocked']=['closing']
        self.assertFalse(admit())
        del rec['blocked']
        target.index.tenders.by_key['98/2031'].append(rec)
        self.assertFalse(admit())
        target.index.tenders.by_key['98/2031'].pop()
        rows.append(page('a',3,'See tender 33/2031'))
        self.assertFalse(admit())
        rows.pop()
        path.write_bytes(raw+b' ')
        self.assertFalse(admit())
