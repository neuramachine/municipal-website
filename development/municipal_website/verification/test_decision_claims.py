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

    def test_visibility_and_original_bytes(self):
        self.index.web = SimpleNamespace(hidden={DOC})
        self.assertIsNone(self.claims.bind(self.index,0,''))
        self.index.web.hidden.clear()
        with patch('source_passages.eligible',return_value=False) as eligible:
            self.assertIsNone(self.claims.bind(self.index,0,''))
            eligible.assert_called_once_with(self.index.catalog,DOC,[1,2])
        self.index.catalog.source(DOC)[0].write_bytes(b'replaced')
        self.assertIsNone(self.claims.bind(self.index,0,''))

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
