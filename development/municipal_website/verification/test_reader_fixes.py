"""Application contracts for Reader export, source handling and cross-page evidence."""
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock

import pymupdf

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB/'deployment/macos'), str(WEB)]
import evidence_selection
import factual_answers
from gateway import Proxy
from reader_relationships import check_questions, check_topics
from reader_sources import ReaderSources, checked_targets
import service


class SourceContracts(TestCase):
    def test_active_blocks_only(self):
        reader = ReaderSources(None, {})
        target = 'https://municipality.example/application.pdf'
        reader.targets = {target:dict(mime='application/pdf',title='Application')}
        block = f'Apply here ({target}). Contact office@example.org'
        reader.pages['digest'] = 'Permit', {block:block}
        self.assertEqual([link['href'] for link in reader.for_quote('digest',block)],
                         [target,'mailto:office@example.org'])
        self.assertFalse(reader.for_quote('digest',block + ' changed'))
        self.assertFalse(reader.for_quote('another',block))

    def test_reject_invalid_destination(self):
        target = 'https://municipality.example/form.pdf'
        for chain,mime in [(['https://attacker.example/form'],'application/pdf'),([], 'text/html')]:
            with self.assertRaises(ValueError):
                checked_targets({target:dict(redirects=chain,mime=mime,sha256='1'*64)})

    def test_inert_text_and_hash_check(self):
        reader = ReaderSources(None, {})
        body = 'רחוב 12 A <script>evil()</script> user@example.org'.encode()
        page = reader.document('/original',sha256(body).hexdigest(),body).decode()
        self.assertIn('lang="he" dir="rtl"',page)
        self.assertIn('&lt;script&gt;',page)
        self.assertNotIn('mailto:',page)
        with self.assertRaises(ValueError):
            reader.document('/original','wrong',body)

    def test_pdf_type_comes_from_the_approved_file(self):
        doc, digest = 'doc-' + 'a'*20, 'a'*64
        reader = ReaderSources(None, {})
        proxy = SimpleNamespace(server=SimpleNamespace(citations={doc:digest}, reader_sources=reader))
        row = dict(source='/context-api/corpus-source/'+doc+'#page=2', page=2, pages=[2,3])
        for endpoint in ['/context-api/ask', '/context-api/search-suggestions']:
            reader.formats[digest] = 'application/pdf'
            result = Proxy.approved_results(proxy, dict(results=[row]), endpoint)
            self.assertEqual(result['results'][0]['media_type'], 'application/pdf')
            reader.formats[digest] = 'text/plain'
            forged = dict(row, media_type='application/pdf')
            result = Proxy.approved_results(proxy, dict(results=[forged]), endpoint)
            self.assertNotIn('media_type', result['results'][0])

    def test_gateway_reconstructs_only_admitted_pages(self):
        doc = 'doc-' + 'a'*20
        path = '/context-api/corpus-source/' + doc
        proxy = SimpleNamespace(server=SimpleNamespace(citations={doc:'a'*64}))
        for pages in [[5,7], [5,0], [5,True], [4,5]]:
            row = dict(source=path+'?private=1#page=5',page=5,pages=pages,
                       sources=[dict(href='https://example.org/')])
            claim = dict(reference=1,text='Evidence',actions=[dict(href='javascript:bad()')])
            data = dict(results=[row],statements=[claim],status='answered')
            result = Proxy.approved_results(proxy,data,'/context-api/ask')
            if pages==[5,7]:
                self.assertEqual([s['href'] for s in result['results'][0]['sources']],
                                 [path+'#page=5',path+'#page=7'])
                self.assertNotIn('actions',result['statements'][0])
            else:
                self.assertEqual(result['status'],'insufficient_evidence')


class Decisions(TestCase):
    def test_interrupted_and_different_motions(self):
        path = Path(self.enterContext(TemporaryDirectory()))/'synthetic.pdf'
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((50,80),'Motion 765 - river planning')
            page.insert_text((50,180),'Chair: river planning 27,000')
            pdf.new_page().insert_text((50,100),'Decision: river planning 766 approved')
            pdf.new_page().insert_text((50,100),'Decision: river planning 765 approved')
            pdf.save(path)
        for pages in ([1,2,3],[1,3],[1]):
            results = evidence_selection.minutes(path,pages,{'river','planning'},set(),set(),set())
            self.assertFalse(any('27,000' in body for _,body in results))

    def test_outcome_must_match(self):
        for stage in factual_answers.STAGES:
            result = dict(same_motion=True,requested_stage='approved',resolution_stage=stage)
            self.assertEqual(factual_answers.supported_decision(result),stage=='approved')
            self.assertFalse(factual_answers.supported_decision(dict(result,same_motion=False)))
        self.assertTrue(factual_answers.supported_decision(dict(same_motion=True,
                             requested_stage='rejected',resolution_stage='rejected')))

    def test_conditional_planning_amount_is_not_a_final_approval(self):
        text = 'Chair: river planning 27,000 ₪. Decision: approved subject to a new survey.'
        request = dict(question='How much was approved for river planning?',municipality='Example',
                       passages=[dict(reference=1,title='Planning',text=text)])
        hit = dict(unit='decision',ident='A',pages=[3,5])
        reply = dict(complete=True,fields=[1],same_motion=True,requested_basis='allocation',
                     source_basis='allocation',requested_stage='approved',resolution_stage='conditional')
        result = factual_answers.answer(Mock(return_value=reply),request,False,[hit],None)
        self.assertFalse(result['reference'])

    def test_readiness_rejects_amount_only(self):
        doc = service.WARMUP_SOURCE
        path = '/context-api/corpus-source/' + doc + '#page=35'
        row = dict(source=path,resolution_stage='approved',sources=[dict(href=path,page=35)])
        value = dict(status='answered',model='stub',results=[row],
                     statements=[dict(reference=1,text='50,000 ₪',quote='50,000 ₪')])
        preview = SimpleNamespace(SITE='http://127.0.0.1',fetch=Mock(return_value=value))
        with self.assertRaisesRegex(RuntimeError,'Incomplete'):
            service.verify_citation(preview,{doc:'a'*64},'stub')


class Relationships(TestCase):
    def test_question_types_and_conflicts(self):
        row = dict(id='generic',title='How to apply?',detail={},kind='question')
        timeline = dict(menu_questions=[row],questions=[row],issues=[])
        geo = dict(city='demo',questions=[dict(row,title='Location')],renters=[])
        self.assertEqual(check_questions(timeline,geo,{}),1)
        with self.assertRaisesRegex(ValueError,'destination mismatch'):
            check_questions(dict(timeline,menu_questions=[dict(row,kind='map-question')]),geo,{})
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            check_questions(dict(timeline,menu_questions=[row,row]),geo,{})

    def test_topic_integrity(self):
        root = dict(id='main',kind='category',label='Main')
        topic = dict(id='item',kind='topic',label='Item',parent_id='main')
        graph = dict(nodes=[root,topic],assignments=[dict(id='1',topic_ids=['item'],municipality_id='city')],scenarios=[])
        check_topics(graph)
        for node in [dict(topic,parent_id='gone'),dict(topic,parent_id='item'),
                     dict(topic,municipality_id='other'),dict(topic,id='another')]:
            with self.assertRaises(ValueError):
                check_topics(dict(graph,nodes=[root,node]))


if __name__ == '__main__':
    main()
