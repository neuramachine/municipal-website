"""Offline contracts for scoped decision search and evidence-bound answers."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import pymupdf

import decision_claims
import factual_answers
import gateway
import local_answers
from research_context import Context
from research_index import ResearchIndex
import search_index


DOC = 'doc-' + 'a'*20
REPLY = dict(request='decision', support='direct', refs=[1], gap='none')


class Decisions(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)/'minutes.pdf'
        with pymupdf.open() as pdf:
            for line in ['Meeting 12. Public agenda.', 'Meeting 12. Approved 456-2/2022 with conditions.']:
                pdf.new_page().insert_text((40,40), line)
            pdf.save(path)
        digest = sha256(path.read_bytes()).hexdigest()
        self.record = dict(id='selected', subject='הרחבת בית הספר', summary='אושר בכפוף לתנאים.',
                           date='2022-04-03', evidence_ids=['e'], municipality_id='city')
        self.source = dict(id='e', primary_page=1, physical_pages=[1,2])
        self.view = dict(episode_id='selected', evidence_ids=['e'],
                         passages=[dict(evidence_id='e',page=p) for p in (1,2)])
        self.ctx = SimpleNamespace(decisions={0:(self.record,DOC,[1,2],'Approved 456-2/2022')},
                                   municipality='עיר', issues={}, projects={}, hit=Context.hit)
        self.index = ResearchIndex.__new__(ResearchIndex)
        self.index.context = self.ctx
        self.index.city = 'city'
        self.index.catalog = SimpleNamespace(rows={DOC:dict(title='Minutes',sha256=digest)},
                                             source=lambda doc:(path,'application/pdf',digest))
        self.claims = self.build()

    def build(self, corrections=None):
        return decision_claims.DecisionClaims(self.index, self.ctx, {'e':self.source},
                                             {'record:selected':self.view}, corrections or {})

    def test_primary_page_follows_quote_and_preserves_support(self):
        hit = self.claims.bind(self.index,0,'456-2/2022')
        self.assertEqual((hit['page'],hit['pages']),(2,[2,1]))
        self.assertEqual(hit['focus']['identifiers'],['456-2/2022'])
        self.assertFalse(self.claims.bind(self.index,0,'456-2/2023'))
        self.ctx.decisions[0] = self.record,DOC,[1,2],'Approved 456-2/2022 […] Public agenda'
        self.assertEqual(self.claims.bind(self.index,0,'')['pages'],[2,1])

    def test_ambiguous_missing_or_unavailable_support(self):
        for quote in ['Meeting 12','Approved 456-2/2022 […] Missing','Meeting 1']:
            self.ctx.decisions[0] = self.record,DOC,[1,2],quote
            self.assertIsNone(self.claims.bind(self.index,0,''))
        self.ctx.decisions[0] = self.record,DOC,[2,3],'Approved 456-2/2022'
        self.assertIsNone(self.claims.bind(self.index,0,''))

    def test_alternate_order_needs_one_whole_unbroken_literal(self):
        part='ההקצבה המאושרת לשיפוץ עומדת על 50,003.20 ₪ מאוצר המדינה'
        rows=[(105,'ההקצבה המאושרת לשיפוץ עומדת על'),(120,'50,003.20 ₪ מאוצר המדינה.')]
        def page(source=rows,quote=part,others=()):
            return decision_claims.printed_location(quote,{4:source,8:others},[],'',set())
        self.assertEqual(page(),4)
        self.assertIsNone(page(quote=part.replace('50,003','5,003')))
        self.assertIsNone(page(quote=part.replace('המאושרת','מאושרת')))
        self.assertIsNone(page(quote='אוצר המדינה'))
        self.assertIsNone(page(others=rows))
        self.assertIsNone(page([rows[0],(150,rows[1][1])]))
        self.assertIsNone(page([rows[0],(115,'לא'),rows[1]]))
        self.assertIsNone(page([rows[0],(120,'50,003.20 ₪ · מאוצר המדינה.')]))

    def test_repeated_recommendation_has_one_identified_operative_block(self):
        part='Approved with reservations'
        heading=[(20,'Application 784-5/2019'),(47,part)]
        action=[(71,'Decision:'),(85,part+'.')]
        def locate(first=heading,last=action,selector='784-5/2019',unique=(2,3),matches=(2,3),n=3):
            return decision_claims.printed_location(part,{2:first,n:last},matches,selector,set(unique))
        self.assertEqual(locate(),3)
        self.assertIsNone(locate(selector='784-5/2018'))
        self.assertIsNone(locate(selector='05/19'))
        self.assertIsNone(locate(first=heading+action))
        self.assertIsNone(locate(last=[(12,'784-6/2019')]+action))
        self.assertIsNone(locate(last=[(71,'Recommendation:')]+action[1:]))
        self.assertIsNone(locate(last=[(71,'Decision: Declined.')]+action[1:]))
        self.assertIsNone(locate(last=[(71,'Decision:'),(132,part)]))
        self.assertIsNone(locate(matches=(2,)))
        self.assertIsNone(locate(unique=(3,)))
        self.assertIsNone(locate(unique=(2,3,4),matches=(2,4),n=4))
        self.assertEqual(locate(first=heading+action,last=[],matches=(2,)),2)

    def test_visibility_and_original_bytes(self):
        self.index.web = SimpleNamespace(hidden={DOC})
        self.assertIsNone(self.claims.bind(self.index,0,''))
        self.index.web.hidden.clear()
        with patch('source_passages.eligible',return_value=False) as eligible:
            self.assertIsNone(self.claims.bind(self.index,0,''))
            eligible.assert_called_once_with(self.index.catalog,DOC,[1,2])
        self.index.catalog.source(DOC)[0].write_bytes(b'replaced')
        self.assertIsNone(self.claims.bind(self.index,0,''))

    def test_selected_financial_motion_stays_attached_to_the_decision(self):
        hit=self.claims.bind(self.index,0,'')
        line='המועצה מאשרת הקצבה בסך 27,500 ₪ מקרן הפיתוח של הרשות.'
        hit['body']=line
        hit['focus'].update(subject='תיקון הספרייה בסך 27.5 אלף ש״ח',
                            text='ההקצבה אושרה בכפוף לאישור נוסף.')
        chat=Mock(return_value=dict(REPLY,lead='Q1',requested_amount='allocation',
                                    supported_amount='allocation'))
        selected=decision_claims.select(chat,'מה הסכום המדויק שאושר?',0,[hit],{},True)
        focus=selected[0]['focus']
        self.assertNotIn('brief',focus)
        result=factual_answers.answer(None,dict(passages=[dict(reference=1,text=line)]),0,selected,None)
        self.assertIn(line,result['text'])
        self.assertIn('בכפוף',result['text'])
        self.assertEqual(result['quote'],line)
        del focus['description']
        for wrong in [line.replace('27,500','275,000'),line.replace('27,500','27.5'),line+' ועוד 600 ₪.']:
            self.assertIsNone(decision_claims.selected_motion(focus,'מה הסכום?',{'Q1':wrong},'Q1','allocation'))
        for field in ('parent_page','binding','limit','description'):
            self.assertIsNone(decision_claims.selected_motion(dict(focus,**{field:True}),
                              'מה הסכום?',{'Q1':line},'Q1','allocation'))
        self.assertIsNone(decision_claims.selected_motion(focus,'כמה בוצע?',{'Q1':line},'Q1','payment'))
        self.assertIsNone(decision_claims.selected_motion(focus,'מי הצביע?',{'Q1':line},'Q1','other'))

    def test_unknown_completion_keeps_the_explicitly_selected_resolution_conditions(self):
        line='אישור הקמה בכפוף לתנאים. מסירת תכנית וליווי הנדסי.'
        q='מהם תנאי ההקמה והאם הסתיימה העבודה?'
        def sample():
            return dict(unit='reviewed_claim',ident=DOC,pages=[5],page=5,body='אישור הקמה בכפוף לתנאים.',
                focus=dict(record='r',subject='הקמת מגרש משחקים',text='ההקמה אושרה בתנאים.',
                           date='2030-04-02',operative=line))
        verdict=dict(REPLY,support='partial',gap='completion',follow_up_supported=False,descriptions=['L1_1'])
        for selected in [True,False]:
            hit=sample()
            result=decision_claims.select(Mock(return_value=dict(verdict,descriptions=['L1_1'] if selected else [])),
                                          q,0,[hit],{},True)
            self.assertEqual(len(result),1)
            text=result[0]['body']
            answer=factual_answers.answer(None,dict(passages=[dict(reference=1,text=text)]),0,result,None)
            self.assertEqual(line in answer['text'],selected)
            self.assertEqual(line in answer['quote'],selected)
            self.assertIn(result[0]['focus']['limit'],answer['text'])
        status=Mock(return_value=dict(verdict,request='outcome_only',support='unsupported',refs=[]))
        self.assertEqual(decision_claims.select(status,'האם הסתיימה העבודה?',0,[sample()],{},True),[])

    def test_selected_description_cannot_displace_a_compatible_condition_or_its_support(self):
        detail='הוספת רחבת כניסה ומתקן הצללה.'
        action='אישור בכפוף לבדיקת יציבות.'
        hit=dict(unit='reviewed_claim',ident=DOC,pages=[5],page=5,body='אישור בכפוף',
                 focus=dict(record='r',subject='שינוי בחצר',text='אושר השינוי.',
                            date='2030-04-02',operative=action,details=[detail]))
        reply=dict(REPLY,lead='S1',descriptions=['L1_1','L1_2'])
        result=decision_claims.select(Mock(return_value=reply),'מה אושר ובאילו תנאים?',0,[hit],{},True)
        self.assertEqual(result[0]['focus']['description'],detail+'\n'+action)
        self.assertIn(action,result[0]['body'])
        self.assertNotIn('brief',result[0]['focus'])

    def test_short_summary_does_not_hide_selected_identifier(self):
        focus=dict(subject='שינוי תכנית',text='התכנית הוחזרה לתיקון.')
        value='בקשה 643-4/2026'
        self.assertEqual(decision_claims.concise_finding(focus,'מה מספר הבקשה?',
                         {'identifier':value},'identifier',selected=True),value)

    def test_only_the_anchored_operative_block_can_extend_a_short_excerpt(self):
        part='אישור העבודה בכפוף לתנאים'
        def read(*lines):
            rows=[(12*i,t) for i,t in enumerate(lines)]
            return decision_claims.operative_text(rows,part)
        original=['החלטה:',part+'.','התנאים הם:','א: מסירת תכנית','ב: ליווי הנדסי']
        self.assertEqual(read(*original,'החלטה: נושא אחר.'),' '.join(original[1:]))
        self.assertIsNone(read(*original,*original))
        self.assertIsNone(read('החלטה:',part+'שלא נבדקו במסמך הנלווה.'))
        self.assertIsNone(read(part+' בתוספת דרישות.','החלטה: סירוב למתן אישור.'))
        self.assertIsNone(read('החלטה: הוחלט לדחות.',part,'א: אינו ציטוט'))
        self.assertIsNone(read('החלטה:',part+'.','דובר [מהנדס]: בקשה נוספת.'))
        self.assertIsNone(read(*original[:3],'17 Public meeting: 94/19 date: 06/09/2019'))
        self.assertIsNone(read(*original[:3],'א: תעודת זהות 111222333'))
        self.assertIsNone(read(*original[:3],'א: סעיף )43( לחוק'))
        self.assertIsNone(read(*original[:3],*['א: תנאי נוסף']*55))
        self.assertIsNone(decision_claims.operative_text([(10,'החלטה'),(62,part+' מחייבים נוספים')],part))

    def test_verified_extension_is_shown_only_with_its_reviewed_finding_and_citation(self):
        def select(request=REPLY,scoped=True,**extra):
            hit=self.claims.bind(self.index,0,'')
            hit['focus'].update(operative='Approved 456-2/2022 with guard rails and suitable lighting.',**extra)
            chat=Mock(return_value=dict(request,descriptions=['L1_1']))
            return decision_claims.select(chat,'מהם תנאי האישור?',0,[hit],{},scoped)
        item,=select()
        self.assertIn('guard rails',item['body'])
        self.assertIn('guard rails',item['focus']['description'])
        self.assertNotIn('brief',item['focus'])
        self.assertNotIn('description',select(dict(REPLY,gap='completion'))[0]['focus'])
        self.assertFalse(select(scoped=False))
        self.assertFalse(select(binding='reviewed_images'))
        self.assertFalse(select(parent_page=2))

    def test_join_requires_original_review_and_exact_pages(self):
        self.assertFalse(self.build({'record:selected':True}).records)
        self.view['passages'].pop()
        self.assertFalse(self.build().records)
        self.view['passages'].append(dict(page=2,evidence_id='other'))
        self.assertFalse(self.build().records)

    def test_dates_identifiers_and_scope(self):
        for query in ('456-2/2023','04.04.2022','2021','12',''):
            self.assertFalse(self.claims.candidates(query,'unknown',None))
            if query:
                self.assertFalse(self.claims.candidates(query,'selected',None))
        self.assertEqual(self.claims.candidates('03.04.2022','selected',None),[0])
        self.assertEqual(self.claims.candidates('456-2/2022','',None),[0])
        self.record['date'] = '2999-01-01'
        self.assertFalse(self.claims.candidates('','selected',None))

    def test_selection_accepts_only_public_ids_and_valid_pages(self):
        def valid(**value):
            return gateway.valid_context(value, {'selected'}, {DOC: 'sha'})
        self.assertTrue(valid(records=['selected'], focus='selected'))
        self.assertTrue(valid(records=[], doc=DOC, page=3))
        self.assertTrue(valid(records=[], pages=[[DOC, 7]]))
        for invalid in [dict(records=[]), dict(records=['unknown']), dict(records=['selected']*2),
                        dict(records=['selected'], focus='unknown'), dict(records=['selected'], text='answer'),
                        dict(records=[], doc='unknown', page=2), dict(records=[], doc=DOC, page=True),
                        dict(records=[], doc=DOC, page=0), dict(records=[], pages=[[DOC, -1]]),
                        dict(records=[], pages=[[DOC, 1]], doc=DOC), dict(records=[], contact='user')]:
            self.assertFalse(valid(**invalid), invalid)
        with self.assertRaises(ValueError), patch.object(search_index,'snapshot',return_value=(None,{'city':'עיר'},None,{})):
            local_answers.ask('מה הוחלט?', 'city', '', scope='city', selection={'records': ['selected']})

    def test_current_stage_and_explicit_month_without_year(self):
        other = dict(self.record, id='later', date='2022-07-03')
        self.ctx.decisions[1] = other, DOC, [1,2], 'Approved 456-2/2022'
        self.claims.records['later'] = 1
        self.claims.fields[1] = self.claims.fields[0]
        chat = Mock(return_value=REPLY)
        def lookup(query, **selection):
            return [h['focus']['record'] for h in self.claims.selected(self.index, query, selection, chat, 0)]
        ids = ['selected', 'later']
        self.assertEqual(lookup('מה הוחלט?', records=ids, focus='selected'), ['selected'])
        self.assertEqual(lookup('מה הוחלט ביולי?', records=ids, focus='selected'), ['later'])
        self.assertEqual(lookup('מה הוחלט ביולי?', records=['selected']), [])
        self.assertEqual(lookup('מה הוחלט?', records=ids), [])
        self.assertEqual(lookup('מה הוחלט?', records=['selected'], doc=DOC, page=3), [])
        self.assertEqual(lookup('מה הוחלט?', records=['selected'], doc=DOC, page=2), ['selected'])
        self.assertEqual(chat.call_count, 3)

    def test_final_citation_cannot_escape_document_or_investigation(self):
        hit = self.claims.bind(self.index, 0, '')
        self.assertTrue(decision_claims.within(dict(records=['selected'], doc=DOC, page=1), hit))
        self.assertFalse(decision_claims.within(dict(records=['other'], doc=DOC, page=1), hit))
        self.assertFalse(decision_claims.within(dict(records=['selected'], doc=DOC, page=3), hit))
        self.assertFalse(decision_claims.within(dict(records=[], doc=DOC, page=1), hit))
        self.assertFalse(decision_claims.within(dict(records=[], pages=[[DOC, 2]]), hit))
        original = dict(ident=DOC, unit='original', pages=[2])
        self.assertTrue(decision_claims.within(dict(records=[], pages=[[DOC, 2]]), original))
        self.assertFalse(decision_claims.within(dict(records=[], pages=[[DOC, 1]]), original))

    def test_factual_fields_are_bound_to_the_admitted_decision(self):
        self.ctx.by_doc = {DOC:[0]}
        event = dict(source=dict(sha=self.index.catalog.rows[DOC]['sha256']), pages=[1,2],
                     observed=self.record['date'], selector='Application 456-2/2022 · Application 456-3/2022')
        self.claims.events['selected'] = event
        hit = self.claims.bind(self.index,0,'')
        self.assertEqual(hit['focus']['selector'], 'Application 456-2/2022')
        event['source']['sha'] = 'wrong'
        self.assertNotIn('selector', self.claims.bind(self.index,0,'')['focus'])
        hit['focus']['details'] = ['A printed line']
        fake = Mock(return_value=dict(REPLY, descriptions=['model authored text']))
        self.assertFalse(decision_claims.select(fake,'',0,[hit],{},True))
        good = Mock(return_value=dict(REPLY, descriptions=['L1_1']))
        result = decision_claims.select(good,'',0,[hit],{},True)
        self.assertEqual(result[0]['focus']['description'], 'A printed line')

    def test_citywide_question_needs_a_referent(self):
        with (patch.object(search_index, 'snapshot', return_value=(None,{'city':'עיר'},None,{})),
              patch.object(search_index, 'retrieve', side_effect=AssertionError)):
            for query in ('כמה אושר?', 'מה הוחלט?'):
                result = local_answers.ask(query,'city','',scope='city')
                self.assertEqual(result['status'], 'needs_context')
                self.assertFalse(result['results'])

    def test_no_global_or_specialist_fallback_for_selected_record(self):
        self.index.structured = Mock(side_effect=[[],[dict(unit='official_contact')],None])
        self.index.ranked_pages = Mock(side_effect=AssertionError)
        select = SimpleNamespace(scope='decision', claims=Mock(return_value=None))
        for _ in range(3):
            self.assertEqual(self.index.query('question',set(),select),[])
        select.claims.assert_called_once_with(self.index,None)

    def test_wrong_record_or_scope_is_refused(self):
        with patch.object(search_index,'snapshot',return_value=(None,{'city':'עיר'},None,{})):
            for scope, record in [('decision','unknown'),('city','selected'),('wrong','')]:
                with self.assertRaises(ValueError):
                    local_answers.ask('מה הוחלט?', 'city', record, scope=scope)

    def test_model_cannot_substitute_text_or_unsafe_selections(self):
        hit = self.claims.bind(self.index,0,'')
        for change in [dict(refs=[True]),dict(refs=[2]),dict(refs=[]),dict(request='outcome_only'),
                       dict(request='private_live'),dict(support='conflict'),dict(gap='invented')]:
            chat = Mock(return_value={**REPLY,**change})
            self.assertEqual(decision_claims.select(chat,'',0,[hit],{},True),[])
        chosen = decision_claims.select(Mock(return_value=dict(REPLY,text='invented',gap='completion')),
                                        '',0,[hit],{},True)
        request = dict(passages=[dict(reference=1,text=hit['body'])])
        result = factual_answers.answer(Mock(side_effect=AssertionError),request,0,chosen,None)
        self.assertIn(self.record['summary'],result['text'])
        self.assertNotIn('invented',result['text'])
        self.assertIn('הושלמו',result['text'])
        with self.assertRaises(ValueError):
            factual_answers.answer(None,dict(passages=[dict(reference=1,text='changed')]),0,chosen,None)

    def test_partial_summary_keeps_specific_limits(self):
        hit = self.claims.bind(self.index,0,'')
        def limit(question, gap):
            chat = Mock(return_value=dict(REPLY,support='partial',gap=gap))
            return decision_claims.select(chat,question,0,[hit],{},True)[0]['focus']['limit']
        self.assertIn('תקציר חלקי',limit('מה הוחלט?', 'none'))
        self.assertIn('מענה חלקי',limit('מה הוחלט?', 'partial'))
        self.assertIn('השלמת עבודות',limit('מה הוחלט והאם העבודות הסתיימו?', 'none'))
        self.assertIn('הושלמו',limit('מה הוחלט והאם העבודות הסתיימו?', 'completion'))

    def test_payment_cannot_be_inferred_from_a_budget(self):
        hit = self.claims.bind(self.index,0,'')
        hit['focus']['text'] = 'תקציב של 35,000 ₪'
        for approved in ('allocation','payment'):
            chat = Mock(return_value=dict(REPLY,requested_amount='payment',supported_amount=approved))
            self.assertEqual(decision_claims.select(chat,'',0,[hit],{},True),[])

    def test_history_requires_a_common_project_and_keeps_distinct_votes(self):
        newer = self.claims.bind(self.index,0,'')
        older = dict(newer,focus=dict(newer['focus'],record='older',date='2022-03-17'))
        chat = Mock(return_value=dict(REPLY,refs=[1,2,1]))
        self.assertEqual(decision_claims.select(chat,'',0,[newer,older],{},False),[])
        issues = {'older':['common'],'selected':['common']}
        hits = decision_claims.select(chat,'',0,[newer,older],issues,False)
        self.assertEqual(hits,[older,newer])
        self.index.query = Mock(return_value=hits)
        self.index.catalog.research = self.index
        results = search_index.city_page_hits(self.index.catalog,'עיר','city',set(),['one'])
        self.assertEqual([r['focus']['record'] for r in results],['older','selected'])

    def test_two_parts_keep_sources_and_fail_together_if_claim_is_removed(self):
        contact = dict(unit='official_contact',ident='doc-'+'b'*20,body='Clerk, phone 123',focus='Clerk')
        decision = self.claims.bind(self.index,0,'')
        self.index.structured = Mock(side_effect=[[contact],None])
        select = SimpleNamespace(scope='city',claims=Mock(return_value=[decision]))
        hits = self.index.query('מי מנהל המשרד? מה הוחלט בישיבה?',set(),select)
        self.assertEqual(hits,[contact,decision])
        request = dict(passages=[dict(reference=n,text=h['body']) for n,h in enumerate(hits,1)])
        result = factual_answers.answer(None,request,0,hits,None)
        self.assertEqual((result['text'],result['additional'][0]['reference']),('Clerk',2))
        server = SimpleNamespace(citations={h['ident']:'allowed' for h in hits},records={'selected'})
        rows = [dict(h,source=search_index.original(h['ident'],h.get('page',1))) for h in hits]
        def approve():
            return gateway.Proxy.approved_results(SimpleNamespace(server=server),
                dict(results=rows,statements=[dict(reference=1),dict(reference=2)]),'/context-api/ask')
        self.assertEqual(approve()['results'][1]['record'],'selected')
        server.records.clear()
        self.assertEqual(approve()['status'],'unavailable')
