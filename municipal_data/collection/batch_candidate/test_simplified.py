"""Offline controls. Synthetic fixtures exercise routing and receipt integrity, never quality scores."""
from contextlib import redirect_stdout
from io import StringIO
import json
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import ledger as L
from . import contract as C, context_review as V, passage_proof as P, report, store as S, workflow as W
from . import test_candidate as F, test_document as D, test_passage_proof as T
from .test_responses import Simulated


def packet(*args):
    return dict(T.planned(*args),classification_mode='verify')


def decoded(p,text):
    return C.decode(text,P.schema(p,p['passage_plan']['groups']['2']),'proof',isolated=True)


class Proof(TestCase):
    def test_literal_separator_only(self):
        p=packet()
        a=T.answers(p)
        rows=a['proof.2']
        rows['t3']=dict(T.row('corrected'),replacement=['Heading','','Updated amount 25'])
        a['proof.2']=decoded(p,L.encode(rows))
        self.assertNotIn('_rejected',a['proof.2'])
        a['review.2']={'t3':rows['t3']}
        proof=T.result(p,a)['proof']
        self.assertEqual('Heading\n\nUpdated amount 25\n',proof['accepted']['t3'])
        with self.assertRaises(ValueError):
            C.check(rows,P.schema(p,rows))  # historical local validation
        for bad in [dict(observation=' '),dict(finding=''),dict(replacement=[None])]:
            rows['t3']=dict(T.row(),**bad)
            result=decoded(p,L.encode(rows))
            self.assertIn('t3',result['_rejected'][0]['reason'])
            self.assertNotIn('t3',result)

    def test_malformed_duplicate_missing_and_foreign_passages(self):
        p=packet()
        a=T.answers(p)
        rows=a['proof.2']
        for middle in ['', '"t3":{},', '"t3":null,"t3":'+L.encode(T.row())+',',
                       '"t3":'+L.encode(T.row())[:-1]+',"finding":"faithful"},']:
            text='{"t2":'+L.encode(rows['t2'])+','+middle+'"t99":{},"t4":'+L.encode(rows['t4'])+'}'
            a['proof.2']=decoded(p,text)
            r=T.result(p,a)
            self.assertEqual({'t1','t2','t4'},set(r['proof']['accepted']))
            self.assertEqual({'t3','t99'},{v['path'] for v in r['proof']['rejected']['proof.2']})
            self.assertEqual('held',r['state'])
            with patch.object(W,'recheck'):
                parts=V.passages(p,r)
            d=dict(id=1,sha='sha',original='fixture',gates=r['gates'],passages=parts)
            self.assertTrue(V.search([d],'Opening paragraph'))
            self.assertFalse(V.search([d],'amount'))
            self.assertFalse(V.search([d],'paragraph Closing'))

    def test_equivalence_keeps_token_and_punctuation_order(self):
        p=packet()
        self.assertTrue(P.equivalent(p,'t3','Name  , next','Name, next'))
        for left,right in [('1.23','12.3'),('₪ 35','35 ₪'),('1,200','1200'),('-55','55-'),
                           ('3%','3'),('7-10','7/10'),('2 5','25'),('AB 12','AB12'),
                           ('العنوان: نص',':العنوان نص'),('תאריך: 25',':תאריך 25'),
                           ('1\t\t3','1\t3\t'),('א\u200fב','אב'),('a\nb','a b')]:
            self.assertFalse(P.equivalent(p,'t3',left,right))
        self.assertTrue(P.needs_word_check(packet('A\nPart of a word\nx\n'),'t4',T.row('format_only')))

    def test_disagreement_needs_original_decision_on_an_offered_reading(self):
        p=packet()
        a=T.answers(p)
        a['proof.2']['t3']=T.row('corrected','Amount -20.00')
        a['review.2']={'t3':T.row('corrected','Amount 20.00')}
        self.assertIsNone(T.result(p,a))
        data,pics,_,_=P.request(P.scope(p,'confirm.2',a))
        self.assertEqual(['t3'],list(data['alternatives']))
        self.assertEqual(['p2.image'],list(pics))
        for value in ('Amount -20.00','Amount 20.00','Amount 2.00'):
            a['confirm.2']={'t3':T.row('corrected',value)}
            proof=T.result(p,a)['proof']
            self.assertEqual(value!='Amount 2.00','t3' in proof['accepted'])
            if proof['accept']:
                self.assertEqual(value+'\n',proof['accepted']['t3'])

    def test_incomplete_ocr_and_broken_table_cannot_become_prose(self):
        p=packet()
        a=T.answers(p)
        a['proof.2']['t3']=dict(T.row('incomplete'),layout='uncertain')
        a['review.2']={'t3':T.row()}
        r=T.result(p,a)
        self.assertEqual('verified',r['classification'])
        self.assertEqual('partial',r['page_states']['2'])
        self.assertNotIn('t3',r['proof']['accepted'])
        self.assertEqual('held',r['gates']['decision_extraction']['state'])

    def test_financial_rows_keep_blank_cells_headers_units_and_signs(self):
        p=packet('Item\tUSD\tTax\nNorth\t-10.50\t\nEast\t\t12%\nSouth\t10.00\t9%',True)
        a=T.answers(p)
        self.assertIsNone(P.proposal(p,'t4',T.row('corrected','East\t0\t12%',True)))
        self.assertIsNone(P.proposal(p,'t3',T.row('corrected','North\t-10.50',True)))
        a['proof.2']['t5']=T.row('unreadable',table=True)
        a['review.2']={'t5':T.row('incomplete',table=True)}
        r=T.result(p,a)
        self.assertEqual(['Item\tUSD\tTax\nNorth\t-10.50\t\n','Item\tUSD\tTax\nEast\t\t12%\n'],
                         [v['text'] for v in P.passages(p,r['proof']) if v['page']==2])
        for sid in ('proof.2','review.2'):
            a[sid]['t2']=T.row('incomplete',table=True)
        self.assertEqual('original_only',T.result(p,a)['page_states']['2'])


class Classification(TestCase):
    def test_one_read_is_never_a_verified_classification(self):
        p=dict(D.source(),classification_mode='primary')
        self.assertEqual(['s0001/initial'],list(W.preflight(p,W.models())['limits']))
        r=C.resolve(p,dict(s0001=dict(initial=D.reading())))
        self.assertEqual(('provisional','held','validation_not_run'),(r['classification'],r['state'],r['validation']))
        self.assertFalse(r['date_context'] or r['date_gate_passed'] or r['merge_authorized'])
        self.assertEqual('held',r['gates']['context_search']['state'])
        self.assertEqual('Example Borough',r['label']['issuer'])
        self.assertEqual('council_minutes',r['label']['role'])
        self.assertNotIn('corroboration',r['claims']['role'])

    def test_bad_warning_preserves_independent_fields_and_material_hold(self):
        p=dict(D.source(),classification_mode='verify')
        for issue in [dict(field='date',kind='conflict',source='publisher',reason='Wrong source'),
                      dict(field='role',kind='conflict',reason='Missing ID')]:
            a=D.pair()
            a['independent']['uncertain']=[issue]
            a['independent']=C.decode(L.encode(a['independent']),C.read_schema(p['sections']['s0001']),
                                      'independent',isolated=True)
            r=C.resolve(p,dict(s0001=a))
            self.assertEqual('held',r['state'])
            self.assertIn('corroboration',r['claims']['issuer'])
            self.assertIn(issue['reason'],L.encode(r['audit']))
            self.assertFalse(r['date_gate_passed'])

    def test_proposed_topic_does_not_erase_registered_topic_or_pass_approval(self):
        p=packet()
        a=D.pair()
        for read in a.values():
            t=D.field(read,'topic')
            read['claims'].extend([t,dict(t,value='new.civic_activity')])
            read['coverage'][0]['topics'].append('new.civic_activity')
        r=T.result(p,T.answers(p),a)
        self.assertEqual(['culture'],r['label']['topics'])
        self.assertEqual(['new.civic_activity'],r['proposals'])
        self.assertEqual('verified',r['classification'])
        self.assertEqual('verified_excerpts',r['gates']['context_search']['state'])
        self.assertEqual('held',r['gates']['archive']['state'])

    def test_topic_proposal_name_matching_registry_stays_a_proposal(self):
        p=packet()
        self.assertEqual('new.culture',C.canonical('new.culture',p))
        self.assertEqual('culture',C.canonical('new.culture'))  # historical contract

    def test_disputed_text_includes_its_own_original_page(self):
        p=dict(D.source(),classification_mode='verify')
        p['images']={'p1.image':'source1','p2.image':'source2'}
        p['atoms']['a']['refs'].append('p1.image')
        a=D.pair()
        for read in a.values():
            read['visuals']=[dict(source='p1.image',legible=True,observation='Heading')]
        D.field(a['independent'],'purpose')['value']='Library access'
        body=C.body(p,'adjudicate',a,W.models())
        self.assertIn('source1',L.encode(body))
        self.assertNotIn('source2',L.encode(body))

    def test_one_malformed_judgment_cannot_lose_other_verdict(self):
        p=dict(D.source(),classification_mode='verify')
        a=D.pair()
        D.field(a['independent'],'subtype')['value']='library_session'
        D.field(a['independent'],'purpose')['value']='Library access'
        spec=C.body(p,'adjudicate',a,W.models())['text']['format']['schema']
        a['adjudicate']=C.decode(L.encode(dict(c0=D.verdict('B'),c1=dict(choice='A',reason=''))),
                                  spec,'adjudicate',isolated=True)
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual('Library access',r['label']['purpose'])
        self.assertFalse(r['label']['subtype'])
        self.assertEqual('held',r['state'])
        self.assertIn('c1.reason',L.encode(r['audit']))

    def test_budget_with_unreadable_row_keeps_reporting_and_classification(self):
        p=packet('Item\tCost\nA\t-12.50\nB\t45.30',True)
        a=D.pair()
        for read in a.values():
            D.field(read,'role')['value']='budget'
            D.field(read,'date').update(field='reporting',value='reporting:2025',quote='')
            read['meeting_status']='not_applicable'
        proofs=T.answers(p)
        proofs['proof.2']['t4']=T.row('incomplete',table=True)
        proofs['review.2']={'t4':T.row('unreadable',table=True)}
        r=T.result(p,proofs,a)
        self.assertEqual('verified',r['classification'])
        self.assertFalse(r['date_gate_passed'])
        self.assertEqual('partial_excerpts',r['gates']['context_search']['state'])
        self.assertEqual('held',r['gates']['archive']['state'])
        self.assertEqual('held',r['gates']['decision_extraction']['state'])

    def test_missing_wrong_or_nonmeeting_date(self):
        for date in (None,'meeting:2025-02-30','meeting:2025-06-11','issued:2025-06-12'):
            a=D.pair()
            for read in a.values():
                claim=D.field(read,'date')
                if date:
                    claim['value']=date
                else:
                    read['claims'].remove(claim)
                if not date or date.startswith('issued'):
                    read['meeting_status']='undated'
            r=C.resolve(dict(D.source(),classification_mode='verify'),dict(s0001=a))
            self.assertFalse(r['date_gate_passed'] or r['date_context'])
            self.assertEqual('held',r['gates']['decision_extraction']['state'])

    def test_auxiliary_conflict_and_missing_signing_date(self):
        p=dict(D.source(),classification_mode='verify')
        for role in ('deadline','signature','publication','upload','reporting_end'):
            a=D.pair()
            for read in a.values():
                read['date_notes']=[dict(role=role,value='2025-06-12',source='p1.001',quote=F.TEXT)]
            self.assertFalse(C.resolve(p,dict(s0001=a))['date_gate_passed'])
        a=D.pair()
        for read in a.values():
            read['date_notes']=[dict(role='signature',value='',source='p1.001',quote='Council meeting')]
        r=C.resolve(p,dict(s0001=a))
        self.assertTrue(r['date_gate_passed'])
        self.assertFalse(r['decision_extraction_authorized'])

    def test_changed_governing_line_clears_date(self):
        p=packet()
        a=T.answers(p)
        a['proof.1']['t1']=T.row('corrected',F.TEXT.replace('Council meeting','publication'))
        a['review.1']=a['proof.1']
        r=T.result(p,a)
        self.assertIsNone(r['date_context'])
        self.assertIsNone(r['meeting_date'])
        self.assertEqual('2025-06-12',r['prior_date_context']['date'])
        self.assertEqual('held',r['gates']['decision_extraction']['state'])


class LocalAPI(Simulated):
    def create_response(self,job,rid,body,mode):
        raw,request=super().create_response(job,rid,body,mode)
        raw['reasoning']=body['reasoning']
        raw['output'][0]['content'][0]['text']=L.encode(D.reading())
        return raw,request


class Worker(TestCase):
    setUp=F.Pilot.setUp
    run_ticks=F.Pilot.run_ticks

    def start(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.api=LocalAPI()
        for i in (1,2):
            p=dict(D.source(i),classification_mode='primary')
            self.db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(i,C.digest(p),L.encode(p)))
        W.plan(self.db,W.models(),'standard')
        W.authorize(self.db,W.DOLLAR)

    def test_timeout_and_restart_preserve_reservation_and_successful_sibling(self):
        self.start()
        self.api.lost=TimeoutError('unknown POST')
        self.run_ticks(2)
        before=W.planned_spend(self.db)
        self.db.close()
        self.db=S.init(sqlite3.connect(self.path))
        self.run_ticks()
        self.assertEqual(before,W.planned_spend(self.db))
        self.assertEqual(2,len(self.api.remote))
        self.assertEqual(['uncertain','received'],[v[0] for v in self.db.execute('select state from jobs order by rowid')])
        r=json.loads(self.db.execute('select result from docs where id=2').fetchone()[0])
        self.assertEqual('provisional',r['classification'])
        self.assertGreater(before,self.db.execute('select sum(cost) from requests').fetchone()[0])
        self.assertFalse(report.pairs(self.db))

    def test_worker_stores_raw_rejection_and_keeps_valid_siblings(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.api=LocalAPI()
        original=self.api.create_response
        def respond(job,rid,body,mode):
            raw,request=original(job,rid,body,mode)
            if body['text']['format']['name']=='source_proof':
                fields=body['text']['format']['schema']['properties']
                value={k:T.row() for k in fields}
                if 't3' in value:
                    value['t3']['observation']=''
                raw['output'][0]['content'][0]['text']=L.encode(value)
            return raw,request
        self.api.create_response=respond
        p=packet()
        self.db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(1,C.digest(p),L.encode(p)))
        W.plan(self.db,W.models(),'standard')
        W.authorize(self.db,W.DOLLAR)
        self.run_ticks()
        r=json.loads(self.db.execute('select result from docs').fetchone()[0])
        self.assertEqual({'t1','t2','t4'},set(r['proof']['accepted']))
        self.assertIn('t3.observation',L.encode(r['proof']['rejected']))
        receipt=self.db.execute("select response from requests where section='proof.2'").fetchone()[0]
        self.assertIn('t3',receipt)
        self.assertEqual(4,len(self.api.remote))

    def test_refusal_preserved_other_document_consolidates(self):
        self.start()
        original=self.api.create_response
        def refuse(*args):
            raw,r=original(*args)
            if len(self.api.remote)==1:
                raw['output'][0]['content']=[dict(type='refusal',refusal='Unavailable')]
            return raw,r
        self.api.create_response=refuse
        self.run_ticks()
        first,second=self.db.execute('select * from requests order by doc').fetchall()
        self.assertEqual(('error','Provider refusal','done'),(first['state'],first['error'],second['state']))
        self.assertIn('Unavailable',first['response'])
        self.assertEqual(2,len(self.api.remote))
