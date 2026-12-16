"""Synthetic checks. No resident questions, response labels or model calls."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import tempfile
import json
import numpy as np

import answer_records as ar
import answer_enrichment as ae
import factual_answers
import local_answers
from enrichment import digest
from research_index import ResearchIndex


class AnswerRecordsTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.html'
        self.quote = 'אישור לשימוש מותנה בהשלמת המסמכים'
        self.path.write_text('<header>ignored</header><main>'+self.quote+'</main>')
        self.sha = ar.fingerprint(self.path)
        catalog = Mock(rows={'one':dict(sha256=self.sha, title='one', retrieval_status='native_text_indexed')})
        catalog.source.return_value = self.path, 'text/html', self.sha
        self.index = SimpleNamespace(city='town', catalog=catalog, directory=SimpleNamespace(entries=[]))
        self.span = dict(doc='one', page=1, format='html', sha=self.sha, start=0, end=len(self.quote),
                         quote=self.quote, answer=self.quote)
        self.card = dict(id='a', city='town', scope='public', family='service', status='approved',
                         subject='אישור', questions=['איך מבקשים אישור?'], aliases=['שמועה'],
                         limit='conditional', spans=[self.span])

    def test_only_source_and_approved_answer_reach_selector(self):
        hits = ar.bind(self.index, self.card)
        choose = Mock(return_value=dict(support='direct',refs=[1]))
        self.assertEqual(ar.choose(choose, 'מה התנאי?', [(self.card,hits)]), hits)
        self.assertNotIn('שמועה',str(choose.call_args))
        self.assertNotIn('מבקשים',str(choose.call_args))

    def test_hidden_or_changed(self):
        with patch.object(ar.sp, 'eligible', return_value=False), self.assertRaises(ValueError):
            ar.bind(self.index,self.card)
        self.path.write_text('<main>another version</main>')
        with self.assertRaises(ValueError):
            ar.bind(self.index,self.card)

    def test_no_missing_continuation(self):
        for span in [dict(self.span, end=4),dict(self.span, page=2),
                     dict(self.span, answer='a'*64),dict(self.span, quote='ignored')]:
            with self.assertRaises(ValueError):
                ar.bind(self.index,dict(self.card,spans=[self.span,span]))

    def test_restricted(self):
        self.index.directory.entries=[(dict(doc='one',fields={'email':self.quote},restricted=['email']),[],True)]
        with self.assertRaises(ValueError):
            ar.bind(self.index,self.card)

    def test_unverified_or_changed_label(self):
        independent = dict(id='a', reviewer='blind', answer='x', reason='source', reference='p1',
                           uncertainty='scope', supported=True, visual_checked=False)
        for fmt in ('pdf','html'):
            card = dict(self.card,spans=[dict(self.span,format=fmt)])
            item = dict(id='a', initial=card, independent=independent, result='confirmed', final=card,
                        reason='matched',receipt=digest([card,independent,'confirmed',card,None]))
            if fmt == 'pdf':
                with self.assertRaises(ValueError):
                    ae.reviewed(item)
            else:
                self.assertEqual(ae.reviewed(item)['status'],'approved')
            with self.assertRaises(ValueError):
                ae.reviewed(dict(item,final=dict(card,subject='different')))

    def test_compatible_subject_is_not_enough(self):
        for query in ['אישור בשנת 2023','תיק 84/2021','שלב 2','האם בקשתי כבר אושרה?']:
            self.assertFalse(ar.permitted(query,self.card))
        for verdict in ['unrelated','private_live','wrong_scope','conflict']:
            self.assertFalse(ar.choose(Mock(return_value=dict(support=verdict,refs=[1])),
                                       'q',[(self.card,ar.bind(self.index,self.card))]))

    def test_amount_and_audience(self):
        hits = ar.bind(self.index,self.card)
        chat = Mock(return_value=dict(support='direct',refs=[1],business_request=False,
                    requested_amount='total',supported_amount='increase'))
        self.assertFalse(ar.choose(chat,'q',[(dict(self.card,scope='business'),hits)]))
        self.assertFalse(ar.choose(chat,'q',[(self.card,[dict(hits[0],focus='תוספת של 100 ₪')])]))

    def test_multi_source(self):
        hit, = ar.bind(self.index,self.card)
        other = dict(hit,ident='another',body='הגשת המסמכים במשרד',focus='ניתן להגיש במשרד')
        chat = Mock(return_value=dict(support='direct',refs=[1,2]))
        hits = ar.choose(chat,'q',[(self.card,[hit]),(self.card,[other])])
        evidence = local_answers.passage_evidence([dict(h,status='page_text') for h in hits])
        answer = factual_answers.answer(chat,dict(passages=evidence),None,hits,None)
        self.assertEqual(chat.call_count,1)
        self.assertEqual([s['quote'] for s in local_answers.quoted_statements(answer,evidence)],
                         [self.quote,other['body']])
        with self.assertRaises(ValueError):
            factual_answers.answer(chat,dict(passages=evidence[::-1]),None,hits,None)

    def test_specialist_or_protected_miss(self):
        index=ResearchIndex.__new__(ResearchIndex)
        index.answers=Mock()
        index.ranked_pages=Mock()
        for result in ([],[dict(unit='directory_result')],[dict(unit='official_contact')]):
            index.structured=Mock(return_value=result)
            self.assertEqual(index.query('שאלה',set(),Mock()),result)
        index.ranked_pages.assert_not_called()

    def test_locate_and_reject_invented(self):
        dst = self.path.with_name('proposal.jsonl')
        span = dict(self.span)
        del span['start'], span['end']
        ae.locate(self.index,[dict(self.card,spans=[span])],dst)
        self.assertEqual(json.loads(dst.read_text())['spans'], [self.span])
        span['quote'] = 'unauthorized answer'
        with self.assertRaises(ValueError):
            ae.locate(self.index,[dict(self.card,spans=[span])],dst.with_suffix('.bad'))

    def test_incremental_packet(self):
        dst=self.path.with_name('packet.jsonl')
        requested = [dict(doc='one',page=1,format='html',subject=name) for name in ('old','new')]
        with patch.object(ae,'reviewed',return_value=True):
            ae.packet(self.index,requested,[dict(initial=dict(subject='old'),final=self.card)],dst)
        self.assertEqual(json.loads(dst.read_text())['subject'],'new')

    def test_default_ranking_has_no_answer_selection(self):
        index = ResearchIndex.__new__(ResearchIndex)
        index.uri = ':memory:'
        index.answers = None
        index.embed = Mock(side_effect=AssertionError('unexpected extra embedding'))
        index.scores = Mock(return_value='ordinary')
        selector = Mock()
        with patch.object(ar.es, 'select', return_value=['page']) as ordinary:
            self.assertEqual(index.ranked_pages('q', set(), selector), ['page'])
        self.assertEqual(index.scores.call_args.args[1:], ('q', set()))
        self.assertFalse(index.scores.call_args.kwargs)
        self.assertEqual(ordinary.call_args.args[-2:], ('ordinary', selector))
        selector.answer_selection.assert_not_called()

    def test_partial_notice_depends_on_loaded_index(self):
        import os
        body = 'המחיר שפורסם למבוגרים הוא 44 שקלים בלבד.'
        web = dict(unit='refreshed_web', title='דמי כניסה', body=body,
                   focus=dict(blocks=[body], history=False, dates=dict(published=None)))
        fields = ['"id": 980', '"name": "Place"', '"address": "Street"']
        row = dict(unit='record', title='facilities', body=', '.join(fields), focus=dict(blocks=fields))
        research = ResearchIndex.__new__(ResearchIndex)
        research.catalog = self.index.catalog
        research.strict_selection = True
        env = dict(MUNICIPAL_RESEARCH_INDEX='local', MUNICIPAL_REVIEWED_ENRICHMENT='local')
        for hit, query, reply, suffix in [
                (web, 'מה המחיר למבוגרים ולילדים?', dict(blocks=[1], conflict=False),
                 ' לשאר חלקי השאלה לא נמצא מענה במקור.'),
                (row, 'address for record 980?', dict(fields=[3]), ' לשאר השאלה לא נמצא מענה במקור.')]:
            hit = dict(hit, ident='one', status='page_text', page=1, pages=[1])
            for enabled in (False, True):
                research.answers = object() if enabled else None
                with patch.dict(os.environ, env, clear=True), patch.object(
                        local_answers.search_index.corpus_api, 'catalog', return_value=SimpleNamespace(research=research)), patch.object(
                        local_answers.search_index, 'retrieve', return_value=([hit], [])) as retrieve, patch.object(
                        local_answers, 'SHARE_REQUESTS', False), patch.object(local_answers, 'lease'), patch.object(
                        local_answers, 'evidence_chat', return_value=dict(reply, support='partial')):
                    if enabled:
                        os.environ['MUNICIPAL_ANSWER_INDEX'] = 'synthetic'
                    result = local_answers.ask_from_passages(query, 'town', 'Town', None, None)
                    selector = retrieve.call_args.kwargs['select_sources']
                    self.assertEqual(hasattr(selector, 'answer_selection'), enabled)
                    self.assertEqual(result['status'], 'answered')
                    statement, = result['statements']
                    self.assertEqual(statement['quote'], hit['body'])
                    self.assertEqual(statement['text'].endswith(suffix), not enabled)

    def test_conditional_resolution_requires_qualification(self):
        import decision_synthesis as ds
        for word in ('כפוף', 'בכפוף'):
            record = dict(subject='אישור', summary='אושר '+word+' להשלמת המסמכים')
            self.assertFalse(ds.qualified(record, 'אושר'))
            self.assertTrue(ds.qualified(record, record['summary']))

    def test_no_second_embedding_on_fallback(self):
        index=ResearchIndex.__new__(ResearchIndex)
        index.uri=':memory:'
        index.embed=Mock(return_value=np.ones(3))
        index.scores=Mock()
        index.answers=Mock()
        index.answers.lookup.return_value=[]
        with patch.object(ar.es, 'select',return_value=[]) as fallback:
            index.ranked_pages('q',set(),Mock())
            fallback.assert_called_once()
        index.embed.assert_called_once()
        self.assertIs(index.scores.call_args.kwargs['vector'],index.embed.return_value)

    def test_partial_and_ordinary_share_choices(self):
        hits = ar.bind(self.index,self.card)
        model = Mock(return_value=dict(refs=[1,2],support='partial'))
        choice = ar.Selection('אישור',[(self.card,hits)],model)
        self.assertEqual(choice.select([[1,'title','another passage']]),[1])
        self.assertFalse(choice.direct)
        self.assertEqual(choice.hits[0]['focus'], self.quote)
        self.assertEqual(model.call_count,1)
        self.assertNotIn('שמועה', str(model.call_args))
        # A missing ordinary statement can recover the complete approved span.
        _,parts = local_answers.supplement(choice,self.index,'town','Town',[],[])
        self.assertEqual(parts,[dict(text=self.quote,reference=1,quote=self.quote)])
        model.return_value = dict(refs=[1,2],support='conflict')
        self.assertEqual(choice.select([[1,'title','another passage']]),[])
        self.assertTrue(choice.state['blocked'])
        self.assertFalse(choice.hits)

    def test_alignment_is_unambiguous_and_number_safe(self):
        clause='המועצה אישרה העברה של 35,000 שקלים'
        page='דיון. המועצה אישרה העברה של35,000 שקלים.'
        self.assertEqual(ae.locate_clause({5:page},clause)[0],5)
        for pages in [{4:page,5:page},{4:page+page},{5:page.replace('35,','135,')}]:
            self.assertIsNone(ae.locate_clause(pages,clause))

    def test_consistent_decision_scope(self):
        for family in ('decision','decisions'):
            with self.assertRaises(ValueError):
                ar.bind(self.index,dict(self.card,family=family))

    def test_publisher_header_and_version(self):
        marker='ab'*32
        self.path.write_text('Header '+marker+'\n\n'+self.quote)
        sha=ar.fingerprint(self.path)
        self.index.catalog.rows['one']['sha256']=sha
        self.index.catalog.source.return_value=self.path,'text/plain',sha
        self.index.versions={'one':dict(kind='publisher_text_excerpt',publisher_sha256=marker)}
        self.index.documents={'one':[2]}
        self.assertEqual(ar.source_text(self.index,'one',sha,1,'publisher'),self.quote)
        self.index.versions['one']['publisher_sha256']='cd'*32
        with self.assertRaises(ValueError):
            ar.source_text(self.index,'one',sha,1,'publisher')

    def test_missing_or_changed_inputs_disable_sidecar(self):
        from contextlib import closing
        import sqlite3
        path = self.path.with_suffix('.sqlite3')
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE edition(inputs TEXT)')
            db.execute('INSERT INTO edition VALUES (?)',(json.dumps(dict(version=1)),))
        with patch.object(ar,'dependencies',return_value=dict(version=2)), self.assertRaisesRegex(ValueError,'Stale'):
            ar.AnswerRecords(path,ar.fingerprint(path),self.index)
        with self.assertRaisesRegex(ValueError,'Changed'):
            ar.AnswerRecords(path,'00'*32,self.index)

    def test_verified_first_after_budget_only(self):
        hits = ar.bind(self.index,self.card)
        verifier = Mock(return_value=True)
        model = Mock(return_value=dict(refs=[1,2],support='partial'))
        selection = ar.Selection('q',[(self.card,hits),(dict(self.card,id='b'),hits)],model,verifier)
        self.assertIsNone(selection.select([[1,'title','x'*4400]]))
        verifier.assert_not_called()
        self.assertEqual(selection.select([[1,'title','more']]),[1])
        verifier.assert_called_once_with(self.card,hits)
        self.assertEqual(selection.state['selected'],['a'])
        self.assertEqual(len(model.call_args.args[1]['evidence']),2)

    def test_verified_is_partial_and_preserves_safeguards(self):
        hits = ar.bind(self.index,self.card)
        chat = Mock(return_value=dict(refs=[1],support='direct',business_request=False,
                                      requested_amount='total',supported_amount='increase'))
        s = ar.Selection('q',[(self.card,hits)],chat,Mock(return_value=True))
        s.select()
        self.assertEqual(s.hits,hits)
        self.assertFalse(s.direct)
        chat.assert_not_called()
        for card in (dict(self.card,scope='business'),dict(self.card,amount_role='total')):
            s = ar.Selection('q',[(card,hits)],chat,Mock(return_value=True))
            s.select()
            self.assertFalse(s.hits)

    def test_unavailable_or_declined_returns_to_unboosted_search(self):
        import answer_verifier as av
        index = ResearchIndex.__new__(ResearchIndex)
        index.uri = ':memory:'
        index.embed = Mock(return_value=np.ones(3))
        index.scores = Mock(side_effect=['boosted','regular']*2)
        index.answers = Mock()
        index.answers.lookup.return_value=[(self.card,ar.bind(self.index,self.card))]
        for verifier in (av.Verifier('http://127.0.0.1:1/api/', 'q'), Mock(return_value=False)):
            def select(*args):
                raise AssertionError('unexpected call')
            select.verifier = verifier
            select.answer_selection = Mock()
            with patch.object(ar.es,'select', return_value=['original']) as ordinary:
                self.assertEqual(index.ranked_pages(self.card['questions'][0],set(),select),['original'])
                self.assertEqual(ordinary.call_args.args[-2],'regular')
                self.assertIsNone(ordinary.call_args.args[0].answers)
                self.assertIsNotNone(index.answers)
                self.assertTrue(select.ordinary_only)
                self.assertFalse(hasattr(select,'enriched'))
                select.answer_selection.assert_not_called()
        self.assertEqual(index.embed.call_count,2)

    def test_verifier_contract_and_no_retries(self):
        import answer_verifier as av
        from io import BytesIO
        hits = ar.bind(self.index,self.card)
        def wire(r):
            return BytesIO(json.dumps(r).encode())
        for reply,ok in [({'supported':True},True),({'supported':False},False),
                         ({'supported':1},False),({'supported':True,'other':1},False)]:
            tag = wire(dict(models=[dict(name=av.MODEL,digest=av.DIGEST)]))
            result = wire(dict(model=av.MODEL,done=True,done_reason='stop',
                               message=dict(content=json.dumps(reply))))
            check = av.Verifier('http://127.0.0.1:1/api/', 'q')
            with patch.object(av,'urlopen',side_effect=[tag,result]) as call:
                self.assertIs(check(self.card,hits),ok)
                self.assertFalse(check(self.card,hits))
                self.assertEqual(call.call_count,2)
                packet=json.loads(call.call_args.args[0].data)
                self.assertEqual(packet['format'],av.FORMAT)
                self.assertEqual(packet['options'],av.OPTIONS)
                self.assertFalse(packet['think'])
        for scenario in (TimeoutError(),wire(dict(models=[dict(name=av.MODEL,digest='wrong')]))):
            with patch.object(av,'urlopen',side_effect=[scenario]) as call:
                self.assertFalse(av.Verifier('http://127.0.0.1:1/api/', 'q')(self.card,hits))
                self.assertEqual(call.call_count,1)
        with av._slot, patch.object(av,'urlopen') as call:
            self.assertFalse(av.Verifier('http://127.0.0.1:1/api/', 'q')(self.card,hits))
            call.assert_not_called()
