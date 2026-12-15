"""Synthetic safeguards. These exercise the joins without Ollama or resident questions."""
from datetime import date
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock

import gateway
import factual_answers
import research_context as rc
from research_index import ResearchIndex
from reviewed_pdfs import latest_approval, ReviewedPDFs


class ContextChecks(TestCase):
    def test_period_and_ambiguous_approval(self):
        def record(year,update=None,approved=True,actual=False,issued='02.01.2023'):
            return dict(letter=dict(date=issued,approved=approved,actual=actual,year=year,update=update))
        current = record(2023,2)
        rows = [record(2022,3),record(2023,1),current,record(2024,approved=False),
                record(2024,actual=True),record(2024,issued='02.02.2025')]
        today = date(2024,12,1)
        self.assertEqual(latest_approval(rows,today),[current])
        self.assertEqual(len(latest_approval(rows+[record(2023,2)],today)),2)

    def test_no_implicit_version_for_past_or_actual(self):
        pdf = ReviewedPDFs.__new__(ReviewedPDFs)
        pdf.municipality='עיר אגם'
        pdf.records = [dict(letter=dict(year=2021,approved=True,actual=False,update=2,date='28.02.2022'))]
        pdf.construction = Mock()
        pdf.construction.lookup.return_value = None
        for q in ('מה היה התקציב הקודם','מה התקציב בפועל','מה התקציב המקורי','מה התקציב אחרי עדכון 9'):
            self.assertFalse(pdf.lookup(q,Mock()))

    def test_approval_table_must_not_swallow_vote(self):
        pdf = ReviewedPDFs.__new__(ReviewedPDFs)
        pdf.municipality='עיר אגם'
        pdf.records = [dict(letter=dict(year=2022,approved=True,actual=False))]
        pdf.construction = Mock()
        pdf.construction.lookup.return_value = None
        for question in ('מה החליטה המועצה על התקציב לשנת 2022','מה הוחלט לגבי התקציב'):
            self.assertIsNone(pdf.lookup(question,Mock()))

    def test_topic_and_scope(self):
        kind,terms=rc.subject('מה הוחלט בעיר אגם בנושא גשר 71','עיר אגם')
        self.assertEqual(kind,'decision')
        self.assertTrue(rc.covers(terms,'תקציב לגשר 71'))
        self.assertFalse(rc.covers(terms,'תקציב לגשר 710'))
        self.assertIsNone(rc.subject('מה לא הוחלט בעניין הגשר','עיר אגם'))
        self.assertFalse(rc.covers(['בצפון','גשר'],'הגשר בדרום'))

    def test_graph_reaches_linked_event(self):
        import numpy as np
        from collections import defaultdict
        ctx=rc.Context.__new__(rc.Context)
        ctx.routes=defaultdict(set,{0:{9}})
        ctx.timeline={'project':[10]}
        ctx.entities=[('question','a',dict(issue='project'))]+[('event','',{})]*10
        self.assertEqual(set(ctx.expand(np.arange(11,0,-1))[8:]),{9,10})

    def test_conflict_reference_and_quote_guards(self):
        hits=[dict(unit='reviewed_context',ident='s'+str(i),page=i,body='q'+str(i),
                   focus=dict(role='reviewed decision',text='Answer '+str(i))) for i in (1,2)]
        passages=[dict(reference=i,text=h['body']) for i,h in enumerate(hits,1)]
        def render(conflict,refs):
            chat = Mock(return_value=dict(conflict=conflict,references=refs))
            return rc.synthesize(chat,'query',None,hits,passages)
        self.assertEqual(render(True,[1,2])['reference'],0)
        self.assertEqual(render(False,[False,3])['reference'],0)
        reply = render(False,[2,1])
        self.assertEqual((reply['quote'],reply['additional'][0]['quote']),('q1','q2'))
        passages[1]['text']='different'
        with self.assertRaises(ValueError):
            render(False,[1,2])

    def test_distinct_providers_and_partial(self):
        index = ResearchIndex.__new__(ResearchIndex)
        index.context=True
        a=dict(unit='official_service',body='instruction',focus='steps',ident='a')
        b=dict(unit='official_contact',body='contact',focus='phone',ident='b')
        index.structured=Mock(side_effect=[[a],[b],[a],None])
        q='איך מגישים בקשה? מי מנהל את המשרד?'
        hits=index.query(q,[])
        self.assertEqual(hits,[a,b])
        reply=factual_answers.answer(Mock(side_effect=AssertionError),dict(question=q,passages=[
            dict(reference=i,text=h['body']) for i,h in enumerate(hits,1)]),None,hits,None)
        self.assertEqual(reply['additional'][0]['quote'],'contact')
        partial,=index.query(q,[])
        self.assertEqual(partial['unit'],'official_partial')
        self.assertIn('לא נמצא',partial['focus'])

    def test_navigation_is_not_a_citation(self):
        server=SimpleNamespace(records={'d'},citations={})
        row=dict(kind='decision',city=gateway.CITY,ident='d',title='safe title')
        value=dict(status='answered',results=[row,dict(row,ident='missing'),dict(row,city='other')],
                   statements=[dict(reference=1,text='must not be cited')])
        out=gateway.Proxy.approved_results(SimpleNamespace(server=server),value,'/context-api/ask')
        self.assertEqual(len(out['results']),1)
        self.assertEqual(out['statements'],[])
        self.assertEqual(out['status'],'insufficient_evidence')


if __name__=='__main__':
    main()
