"""Additional offline tests. No live assets, accounts or inferred reference labels."""
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import ledger as L
from . import test_candidate as fixture, contract as C, pricing, workflow as W, store as S
from . import formats, evidence as E, report as R, quality
from .transport import RemoteError, API

SOL='gpt-6.2-sol'


class Accounts(TestCase):
    def test_cost_and_reserves(self):
        u=dict(input_tokens=12000,output_tokens=10,input_tokens_details=dict(cached_tokens=4000,
               cache_write_tokens=7000,cache_write_tokens_details=dict(ttl_30m_tokens=3000,ttl_12h_tokens=4000)))
        body=dict(model=SOL,usage=u,status='incomplete')
        self.assertEqual(pricing.receipt(SOL,body)['ordinary'],1000)
        self.assertEqual(W.usage(SOL,body),15000000)
        self.assertEqual(W.reserve(SOL,12000,10),30050000)
        self.assertEqual(W.cost(SOL,272000,100),272500000)
        self.assertEqual(W.cost(SOL,272001,100),544752000)
        self.assertEqual(W.reserve(SOL,272001,100),1360755000)
        self.assertIsNone(W.usage('gpt-6-luna',body))
        u['input_tokens_details']['cache_write_tokens']=7001
        self.assertIsNone(W.usage(SOL,body))
        del u['input_tokens_details']['cache_write_tokens_details']
        self.assertIsNone(W.usage(SOL,body))

    def test_configuration_and_blind_read(self):
        config=W.models(adjudicate_model='gpt-6-luna',proof_effort='high',review_effort='medium')
        self.assertEqual(config['adjudicate'],['gpt-6-luna','medium'])
        self.assertEqual(config['proof'],[SOL,'high'])
        p=fixture.packet(2)
        b=C.body(p,'independent',dict(initial='secret_prior'),config)
        self.assertNotIn('secret_prior',L.encode(b))
        self.assertEqual(b['prompt_cache_options']['mode'],'explicit')
        self.assertNotIn('prompt_cache_breakpoint',L.encode(b))
        self.assertEqual(b['input'],C.body(p,'initial',{},config)['input'])
        self.assertTrue(b['text']['format']['strict'])

    def test_incomplete_remote_listing(self):
        api=API.__new__(API)
        with patch.object(api,'call',return_value=dict(data=[dict(id='file_1',filename='x.jsonl')],has_more=True)):
            with self.assertRaisesRegex(ValueError,'Incomplete reconciliation'):
                api.recover('x',None)


class Claims(TestCase):
    def setUp(self):
        self.p=fixture.packet(1)
        self.s=self.p['sections']['s0001']
        self.a={s:fixture.read() for s in C.READS}
        self.p['proof_needed']=False

    def result(self):
        return C.resolve(self.p,{'s0001':self.a})

    def test_missing_proposal_not_selectable(self):
        a=self.a['initial']
        a['claims'].pop()
        a['coverage'][0].update(status='incidental',topics=[])
        conflicts=C.compare(self.p,self.a,self.s)[1]
        schema=C.judge_schema(conflicts)
        self.assertNotIn('A',schema['properties']['c0']['properties']['choice']['enum'])
        with self.assertRaises(ValueError):
            C.check(dict(c0=dict(choice='A',reason='absent')),schema)
        self.a['adjudicate']=dict(c0=dict(choice='B',reason='Supported topic'))
        self.assertEqual(self.result()['state'],'pending_approval')

    def test_equivalent_anchor_and_bad_title(self):
        self.p['spans']['p1.002']='Another Council meeting'
        self.p['atoms']['a']['refs'].append('p1.002')
        title=next(c for c in self.a['initial']['claims'] if c['field']=='title')
        title['source']='p1.002'
        self.assertFalse(C.compare(self.p,self.a,self.s)[1])
        title['value']='Unrelated appointment'
        self.assertEqual(list(C.compare(self.p,self.a,self.s)[1]['title']),['B'])

    def test_deadline_and_host_are_not_issuer_proof(self):
        self.p['bound']['published']={'file':'https://example.org'}
        for a in self.a.values():
            for c in a['claims']:
                if c['field']=='date':
                    c['value']='deadline:2025-06-12'
                if c['field']=='publisher':
                    c['source']='publisher'
                if c['field']=='relationship':
                    c['value']='external_context'
        result=self.result()
        self.assertEqual(result['state'],'held')
        self.assertIn('external issuer unverified',result['issues'])
        self.assertEqual(result['label']['dates'],{})
        self.assertIn('topic/culture',result['claims'])

    def test_unreviewed_proposal(self):
        for a in self.a.values():
            a['claims'][-1]['value']='new.large_theme'
            a['coverage'][0]['topics']=['new.large_theme']
        self.assertEqual(self.result()['proposals'],['new.large_theme'])
        self.assertEqual(self.result()['state'],'held')
        self.assertEqual(C.canonical('Finance Budget'),'finance.budget')
        self.assertEqual(C.canonical('public-safety'),'public_safety')

    def test_unknown_coverage(self):
        self.a['initial']['coverage'][0].update(status='unresolved',topics=[])
        self.assertEqual(self.result()['state'],'held')
        self.a['initial']['coverage']=[]
        with self.assertRaises(ValueError):
            self.result()

    def test_bad_image_reference(self):
        self.p['images']={'p1.image':'jpeg'}
        self.p['atoms']['a']['refs'].append('p1.image')
        for a in self.a.values():
            a['claims'][-1].update(source='p1.image',quote='ok')
        self.assertEqual(self.result()['state'],'held')

    def test_text_date_specific_error(self):
        self.p['proof_needed']=True
        for defect in ('numeric','unit','alignment','reading_order','ocr','omission','unreadable','format_only'):
            rows={'1':dict(observation='Reading programme',finding=defect)}
            r=C.resolve(self.p,dict(s0001=self.a,document={'proof':rows}))
            self.assertEqual(r['proof']['accept'],defect=='format_only')
            self.assertEqual(r['classification'],'verified')


class Recovery(TestCase):
    setUp=fixture.Pilot.setUp
    start=fixture.Pilot.start
    run_ticks=fixture.Pilot.run_ticks
    states=fixture.Pilot.states

    def output(self):
        return next(iter(self.api.jobs.values()))['output_file_id']

    def test_two_sections_one_proof(self):
        p=fixture.packet(1)
        p['atoms']['b']=dict(unit=2,refs=['p2.001'])
        p['spans']['p2.001']='Second reading programme'
        p['sections']['s0002']=dict(keys=['b'],context=[],metadata=False)
        self.db.execute("insert into docs values(?,?,?,'ready',null,null)",(1,E.digest(p),L.encode(p)))
        self.start(0)
        self.run_ticks()
        self.assertEqual(self.states(),['pending_approval'])
        self.assertEqual(len(self.api.requests),5)
        result=json.loads(self.db.execute('select result from docs').fetchone()[0])
        self.assertEqual(len(result['coverage']),2)
        self.assertEqual(result['label']['topics'],['culture'])
        self.assertEqual(len({r['custom_id'] for r in self.api.requests}),5)

    def test_explicit_expiry_keeps_reservation_and_retries_once(self):
        self.start()
        self.run_ticks(1)
        key=self.output()
        cid=self.api.requests[0]['custom_id']
        self.api.files[key]=L.encode(dict(custom_id=cid,response=None,error=dict(code='batch_expired'))).encode()
        self.run_ticks()
        self.assertEqual(self.states(),['pending_approval'])
        self.assertEqual(len(self.api.requests),4)
        self.assertEqual(self.api.requests[1]['custom_id'],cid)
        self.assertEqual(W.spent(self.db),W.reserve(SOL,1000,3000)+3*W.cost(SOL,900,100,50))

    def test_duplicate_receipt(self):
        self.start()
        self.run_ticks(1)
        key=self.output()
        self.api.files[key]+=b'\n'+self.api.files[key]
        self.run_ticks()
        self.assertEqual(len(self.api.requests),3)
        self.assertEqual(self.states(),['pending_approval'])

    def test_conflict_and_corrupt_lines(self):
        self.start()
        self.run_ticks(1)
        key=self.output()
        other=json.loads(self.api.files[key])
        other['other']=1
        self.api.files[key]+=b'\n{\n'+L.encode(other).encode()
        self.run_ticks()
        self.assertEqual(self.states(),['held'])
        self.assertEqual(self.db.execute('select count(*) from invalid').fetchone()[0],2)
        self.assertEqual(W.spent(self.db),W.reserve(SOL,1000,3000))

    def test_refusal_and_truncation_cost(self):
        self.start(2)
        self.run_ticks(1)
        key=self.output()
        rows=[json.loads(x) for x in self.api.files[key].splitlines()]
        rows[0]['response']['body']['status']='incomplete'
        rows[1]['response']['body']['output'][0]['content']=[dict(type='refusal')]
        self.api.files[key]=b'\n'.join(L.encode(r).encode() for r in rows)
        self.run_ticks()
        self.assertEqual(self.states(),['held','held'])
        self.assertEqual(W.spent(self.db),2*W.cost(SOL,900,100,50))
        self.assertEqual(len(self.api.requests),2)

    def test_credits_stop(self):
        self.start()
        with patch.object(self.api,'submit',side_effect=RemoteError(429,'insufficient_quota')):
            with self.assertRaises(RemoteError):
                self.run_ticks(1)
        self.run_ticks()
        self.assertTrue(S.setting(self.db,'paused'))
        self.assertEqual(self.states(),['held'])
        self.assertEqual(W.spent(self.db),0)

    def test_budget_defers_without_count(self):
        self.start(budget=1000)
        with patch.object(self.api,'count',side_effect=AssertionError):
            self.run_ticks()
        self.assertFalse(self.api.requests)
        self.assertIn('whole document',self.db.execute('select detail from docs').fetchone()[0])

    def test_queue_limit_and_independent_progress(self):
        self.start(2)
        S.setting(self.db,'queue_limit',1000)
        self.run_ticks(1)
        job=next(iter(self.api.jobs.values()))
        self.assertEqual(len(self.api.requests),1)
        job['status']='in_progress'
        self.run_ticks(1)
        self.assertEqual(len(self.api.requests),1)
        job['status']='completed'
        self.run_ticks(9)
        self.assertEqual(self.states(),['pending_approval']*2)


class Local(TestCase):
    def test_cell_display_and_visibility(self):
        from openpyxl import Workbook
        from datetime import date
        with TemporaryDirectory() as folder:
            b=Workbook()
            s=b.active
            s['A1']=1
            s['A1'].number_format='0%'
            s['B1']=1
            s['C1']='concealed'
            s.column_dimensions['C'].hidden=True
            s['A2']='private'
            s.row_dimensions[2].hidden=True
            s.merge_cells('A3:B3')
            s['A3']='header'
            s['A4']=date(2024,2,29)
            s['A4'].number_format='dd/mm/yyyy'
            b.create_sheet('hidden').sheet_state='hidden'
            path=Path(folder)/'book.xlsx'
            b.save(path)
            pages,sheets=formats.workbook(path,{'Sheet':{'A1':'1'}})
        self.assertIn('A1: 100%\tB1: 1',pages['1'])
        self.assertIn('29/02/2024',pages['1'])
        self.assertEqual(sheets['1']['merged'],['A3:B3'])
        self.assertNotIn('private',str(pages))
        self.assertNotIn('concealed',str(pages))
        self.assertFalse(pages['2'])
        self.assertEqual(formats.display(39.9433,'0.0'),'39.9')
        self.assertIsNone(formats.display(1,'[unrecognized]'))

    def test_excerpt_cuts_between_rows(self):
        self.assertEqual(E.excerpt('a\nbbbb\nccc',4),'a')
        self.assertFalse(E.excerpt('very long line',4))

    def test_article(self):
        with TemporaryDirectory() as folder:
            f=Path(folder)/'page'
            f.write_text('<main><nav>hidden</nav><p>'+fixture.TEXT*4+'</p></main>')
            self.assertNotIn('hidden',formats.article(f)[0])
            f.write_text('<main><a>'+fixture.TEXT*4+'</a></main>')
            with self.assertRaises(ValueError):
                formats.article(f)


class Incremental(TestCase):
    def test_delta(self):
        prior=dict(city='City',links=[dict(city='City',url='a')],other_archive=None,other_editions=[],
                   saved=None,sha='digest',published={'file':'a'},archive='x',archive_info=dict(text_pages=2,gaps=['topics']))
        self.assertEqual(S.delta(None,prior),'missing topics')
        self.assertEqual(S.delta(prior,prior),'unchanged')
        self.assertEqual(S.delta(prior,prior,contract_ok=False),'changed contract')
        self.assertEqual(S.delta(prior,dict(prior,sha='new')),'changed bytes')
        self.assertEqual(S.delta(prior,dict(prior,saved='other')),'changed extraction')
        self.assertEqual(S.delta(prior,dict(prior,other_editions=[2])),'edition conflict')
        self.assertEqual(S.delta(prior,dict(prior,published=None)),'changed attribution')
        self.assertEqual(S.delta(prior,dict(prior,links=[dict(city='Elsewhere')])),'conflicting attribution')
        self.assertEqual(S.delta(prior,dict(prior,links=prior['links']+[dict(city='City',url='b')])),'additional URL')

    def test_external_review_keeps_original_municipality(self):
        primary = dict(city='City', url='https://example.org/file.pdf', url_hash='url', proof='receipt')
        other = dict(primary, city='Other City', proof='other receipt')
        publication = dict(file=primary['url'])
        sealed = dict(city='City', external_publication=publication, links=[primary])
        current = dict(sealed, links=[primary, other])
        self.assertEqual(E.review_binding(sealed, current), sealed)
        for changed in (dict(current, links=[other]),
                        dict(current, links=[primary, dict(other, url_hash='other URL')]),
                        dict(current, links=[primary, dict(other, city='City')]),
                        dict(current, external_publication=dict(publication, candidate='Other City'))):
            self.assertNotEqual(E.review_binding(sealed, changed), sealed)

    def test_recorded_fidelity(self):
        record=dict(id=1,sha256='digest',candidate_status='held',candidate={'topic/culture':{}},
                    proof_needed=True,units=['a'])
        assessment=dict(id=1,sha256='digest',prediction_sha256=E.digest(record),result='confirmed',
             source_only=True,reviewer='fixture',source_reference='pg1',independent_record='fixture',
             reason='synthetic',reference_topics=['culture'],candidate=dict(
             metadata=dict.fromkeys(('municipality','role','title','date'),True),
             citations={'topic/culture':True},topics={'topic/culture':'culture'},
             false_approval=False,sections={'a':True},outcome='correct_hold',fidelity='failed'))
        score=quality.summarize({1:record},[assessment])
        self.assertEqual(score['candidate']['outcomes'],{'correct_hold':1})
        self.assertNotIn('baseline',score)
        assessment['candidate']['sections']={}
        with self.assertRaises(ValueError):
            quality.summarize({1:record},[assessment])

    def test_unroutable_proof(self):
        p=fixture.packet(1)
        p['defects']=['insufficient evidence']
        with self.assertRaises(ValueError):
            W.preflight(p,W.models())

    def test_missing_pieces(self):
        p=fixture.packet(1)
        p['atoms']['unassigned']=dict(unit=2,refs=[])
        with self.assertRaises(ValueError):
            W.preflight(p,W.models())

    def test_repeated_margin_retained_once(self):
        doc=dict(extension='.pdf',sections={str(n):'Header of document\n'+fixture.TEXT+str(n)+'\nRunning footer'
                                          for n in range(1,7)})
        spans,_,_,repeats=E.structure(doc,{}, {},{}, {},{})
        self.assertEqual(len(repeats),10)
        self.assertEqual(''.join(spans.values()).count('Running footer'),1)
