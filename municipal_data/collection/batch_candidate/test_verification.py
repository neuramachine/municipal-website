"""Offline checks for the document-3 review path and five-case continuation."""
from contextlib import closing
import json
import sqlite3
from unittest import TestCase,skipUnless
from unittest.mock import patch
import ledger as L
from .holdout_fixture import historical_inputs
from . import contract as C,document as D,comparison as X,comparison_run as J,store as S,workflow as W
from . import test_document as F,test_candidate as fixture,sol_trial as T
from .test_responses import Simulated


class Verification(TestCase):
    def test_held_and_missing_classification_require_proof(self):
        p=dict(F.source(),proof_needed=True)
        a=F.pair()
        for v in a.values():
            v['claims'].remove(F.field(v,'date'))
        self.assertIsNone(C.resolve(p,dict(s0001=a)))
        for finding,ok in [('numeric',False),('faithful',True)]:
            r=C.resolve(p,dict(s0001=a,document=dict(proof={'1':dict(finding=finding,observation='Compared numbers')})))
            self.assertEqual((r['state'],r['classification'],r['proof']['accept']),('held','held',ok))
            self.assertFalse(r['merge_authorized'] or r['date_gate_passed'])
        self.assertIsNone(C.resolve(p,{}))
        self.assertIsNone(C.resolve(p,dict(document={})))

    def test_proof_is_independent_and_sent_once(self):
        p=dict(F.source(),proof_needed=True)
        with closing(S.init(sqlite3.connect(':memory:'))) as db,patch.object(L,'running'):
            db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(1,C.digest(p),L.encode(p)))
            W.plan(db,W.models(),'standard')
            W.authorize(db,W.DOLLAR)
            self.assertCountEqual([r[0] for r in db.execute('select stage from requests')],['initial','proof'])
            api=Simulated()
            a=F.reading()
            a['uncertain'].append(dict(field='issuer',kind='missing',source='',reason='Unidentified'))
            with patch.object(fixture,'read',return_value=a):
                for _ in range(4):
                    W.tick(db,api,run=True,verify=lambda v:None)
            self.assertEqual(len(api.remote),3)
            self.assertEqual(1,db.execute("select count(*) from requests where stage='proof'").fetchone()[0])
            r=json.loads(db.execute('select result from docs').fetchone()[0])
            self.assertTrue(r['proof']['accept'])
            self.assertEqual('held',r['state'])
            self.assertNotIn('Unidentified',L.encode(W.message(db,1,'proof','document')))

    def test_recover_only_unique_literal(self):
        self.assertIsNone(D.recover_literal("מס' 6","מס׳ 6 מס’ 6"))
        self.assertIsNone(D.recover_literal("מס' 6","מס׳ 7"))
        r=dict(field='topic',value='transport',quote='מס׳ 6',page=2)
        c=dict(r,quote="מס' 6")
        self.assertEqual(r,J.bind_proposal(c,[r]))
        for candidates in ([r,dict(r,quote='מס’ 6')],[dict(r,page=3)],[dict(r,value='culture')]):
            self.assertIsNone(J.bind_proposal(c,candidates))
        p,a=F.source(),F.pair()
        p['spans']['p1.001']='Council’s meeting 2025-06-12. '+fixture.TEXT
        for v in a.values():
            F.field(v,'date')['quote']="Council's meeting 2025-06-12"
        out=C.resolve(p,dict(s0001=a))
        self.assertEqual(out['date_context']['quote'],p['spans']['p1.001'])
        self.assertEqual(out['audit']['s0001'][0]['kind'],'recovered punctuation')
        p['spans']['p1.001']+=' Council’s meeting 2025-06-12'
        self.assertFalse(C.resolve(p,dict(s0001=a))['date_gate_passed'])

    def test_caution_needs_verdict_without_reselecting_verified_date(self):
        p,a=F.source(),F.pair()
        a['initial']['uncertain']=[dict(kind='caution',field='date',source='p1.001',reason='Other dates in table')]
        b=C.body(p,'adjudicate',a,W.models())
        self.assertEqual(['initial_0'],list(b['text']['format']['schema']['properties']))
        self.assertIn('date',json.loads(b['input'][0]['content'][0]['text'])['supported'])
        for choice,held in [('resolved',False),('unresolved',True)]:
            a['adjudicate']=dict(initial_0=F.verdict(choice))
            out=C.resolve(p,dict(s0001=a))
            self.assertIn('date',out['claims'])
            self.assertEqual(held,out['state']=='held')

    def test_challenge_does_not_erase_agreement(self):
        p,a=F.source(),F.pair()
        a['independent']['uncertain']=[dict(kind='conflict',field='issuer',source='p1.001',reason='Conflicting authority')]
        for choice,reason,kept in [('unresolved','Insufficient evidence',True),('unsupported','Unclear',True),
                                   ('unsupported','Conflicting attribution in p1.001',False)]:
            a['adjudicate']=dict(c0=dict(choice=choice,reason=reason),independent_0=F.verdict('unresolved'))
            out=C.resolve(p,dict(s0001=a))
            self.assertEqual(kept,'issuer' in out['claims'])
            self.assertEqual('held',out['state'])

    def test_common_repeated_anchor_only(self):
        p,a=F.source(),F.pair()
        p['images']['p1.image']='sample'
        p['atoms']['a']['refs'].append('p1.image')
        for v,label in zip(a.values(),['Arts group','Library hours']):
            v['visuals']=[dict(source='p1.image',legible=True,observation='Schedule')]
            c=F.field(v,'topic')
            v['claims'].insert(0,dict(c,source='p1.image',quote=label))
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual([],r['disputed'])
        self.assertEqual('p1.001',r['claims']['topic/culture']['source'])
        a['independent']['claims'].pop(next(j for j,c in enumerate(a['independent']['claims']) if c['field']=='topic' and c['source']=='p1.001'))
        self.assertEqual('held',C.resolve(p,dict(s0001=a))['state'])

    def test_preserve_only_jointly_bound_rows(self):
        p,a=F.source(),F.pair()
        p['images']['p1.image']='sample'
        p['atoms']['a']['refs'].append('p1.image')
        for v,quote in zip(a.values(),['Museum classes on weekends','Museum classes']):
            v['visuals']=[dict(source='p1.image',legible=True,observation='Schedule')]
            v['claims'].append(dict(F.field(v,'topic'),source='p1.image',quote=quote))
        before=L.encode(a)
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual(before,L.encode(a))
        self.assertEqual(r['label']['topics'],['culture'])
        rows=r['claims']['topic/culture']['supporting_rows']
        self.assertEqual(rows[0]['corroboration']['quote'],'Museum classes')
        a['initial']['claims'].append(dict(a['initial']['claims'][-1],quote='Museum classes for adults'))
        r=C.resolve(p,dict(s0001=a))
        self.assertNotIn('supporting_rows',r['claims']['topic/culture'])

    def test_unique_print_location(self):
        spans={'a':'Council meeting 03/2024','b':'Budget summary','c':'Issue 15 20','d':'rate 55'}
        pages=['Council meeting03/2024\nBudget summary\nIssue 1520','Budget summary and rate 550']
        self.assertEqual(X.print_locators(spans,pages),{'a':1})

    @skipUnless((X.REMAINING_ROOT/'results.json').is_file(),'Private five-case results unavailable')
    def test_offline_continuation(self):
        self.enterContext(historical_inputs())
        from .comparison_report import remaining_report
        from collections import defaultdict
        path=X.REMAINING_ROOT
        with closing(L.connect(path/'standard.sqlite3','ro')) as db:
            report=remaining_report(db)
            saved=L.read(path/'results.json')
            self.assertEqual(saved['api_nanousd'],report['api_nanousd'])
            for arm,stats in report['aggregate'].items():
                for key,value in stats.items():
                    self.assertEqual(saved['aggregate'][arm][key],json.loads(L.encode(value)))
            self.assertEqual(2,sum(d['pipeline']['proof_required'] for d in report['documents']))
            for i in X.REMAINING:
                p=S.packet(db,i)
                a=defaultdict(dict)
                for row in db.execute('SELECT section,stage,answer FROM requests WHERE doc=?',(i,)):
                    a[row['section']][row['stage']]=json.loads(row['answer'])
                v=C.resolve(p,a)
                old=L.read(path/str(i)/'pipeline.json')['result']
                for field in ('state','issues','proof','date_gate_passed','decision_extraction_authorized','merge_authorized'):
                    self.assertEqual(v[field],old[field])
                if i==12602:
                    self.assertTrue(v['claims']['topic/transport']['supporting_rows'])
                if p['format']=='.docx':
                    before,after=(X.pipeline_views(db,i,locate=locate)[1] for locate in (False,True))
                    for a,b in zip(before['claims'],after['claims']):
                        self.assertEqual(dict(a,page=b['page']),b)
                    self.assertGreater(sum(isinstance(c['page'],int) for c in after['claims']),
                                       sum(isinstance(c['page'],int) for c in before['claims']))

    @skipUnless((T.ROOT/'results.json').is_file(),'Private comparison unavailable')
    def test_remaining_scope(self):
        api=Simulated()
        with closing(sqlite3.connect(':memory:')) as db:
            total=X.initialize(db,[F.source(i) for i in X.REMAINING],api,verify=lambda p:None,remaining=True)
            self.assertLess(total,X.REMAINING_CAP)
            self.assertFalse(api.remote)
            for i in (*T.IDS,27125):
                with self.assertRaises(ValueError):
                    X.activate(db,i)
            X.activate(db,X.REMAINING[0])
            with self.assertRaises(ValueError):
                X.activate(db,X.REMAINING[0])
