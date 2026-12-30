"""Synthetic sources only. No model, private ledger, or reference labels."""
import json
import sqlite3
from unittest import TestCase
import ledger as L
from . import contract as C, document as D, store as S, workflow as W, test_candidate as fixture


def source(i=1):
    return D.organize(dict(fixture.packet(i),proof_needed=False))


def reading():
    a=fixture.read()
    a.update(meeting_status='dated',date_notes=[])
    a['claims'].append(dict(a['claims'][1],field='issuer'))
    for claim in a['claims']:
        claim['detail']=''
    field(a,'date')['quote']=fixture.TEXT
    return a


def field(a,name):
    return next(c for c in a['claims'] if c['field']==name)


def pair():
    return dict(initial=reading(),independent=reading())


def secondary():
    return dict(claims=[dict(field(reading(),'topic'),source='p2.001')],
                coverage=[dict(reading()['coverage'][0],unit='b',source='p2.001')],
                visuals=[],uncertain=[],signals=[],reason='Library programme')


def split():
    p=source()
    p['atoms']['b']=dict(unit=2,refs=['p2.001'])
    p['spans']['p2.001']='Another council names a different issuer. Library programme.'
    p['sections']['s0002']=dict(keys=['b'],context=[],metadata=False,scope=D.PROFILE)
    return p,dict(s0001=pair(),s0002=dict(initial=secondary(),independent=secondary()))


def verdict(choice):
    return dict(choice=choice,reason='Checked the passage against the specific claim')


class Documents(TestCase):
    def test_pack_and_blind_read(self):
        p=fixture.packet(1)
        p['coverage'].update(units=9,headings={'6':['Heading']})
        for n in range(2,10):
            k='p'+str(n)
            p['images'][k+'.image']=dict(page=n)
            p['atoms'][k]=dict(unit=n,refs=[k+'.image'])
            p['sections']['s0001']['keys'].append(k)
        old=C.digest(p)
        q=D.organize(p)
        self.assertEqual(old,C.digest(p))
        main=q['sections']['s0001']
        self.assertTrue({'a','p6','p9'}<=set(main['keys']))
        self.assertIn('p1.image',C.refs(q,main))
        self.assertEqual(1,sum(s['metadata'] for s in q['sections'].values()))
        self.assertCountEqual(p['atoms'],[k for s in q['sections'].values() for k in s['keys']])
        b=[C.body(q,stage,{'initial':'SECRET'},W.models()) for stage in C.READS]
        self.assertEqual(b[0]['input'],b[1]['input'])
        self.assertNotIn('SECRET',L.encode(b))

    def test_verified_date_never_authorizes_extraction(self):
        r=C.resolve(source(),dict(s0001=pair()))
        self.assertEqual('pending_approval',r['state'])
        self.assertTrue(r['date_gate_passed'])
        self.assertEqual(('2025-06-12',1,fixture.TEXT),(r['meeting_date'],r['date_context']['page'],r['date_context']['quote']))
        self.assertFalse(r['decision_extraction_authorized'] or r['merge_authorized'])

    def test_issue_fallback_and_undated_signature(self):
        p=source()
        p['spans']['p1.001']='Example Borough Council meeting. Issued 19 במרץ 2025. Signature ____'
        a=pair()
        for v in a.values():
            v.update(meeting_status='undated',date_notes=[dict(role='signature',source='p1.001',quote='Signature ____',value='')])
            field(v,'date').update(value='issued:2025-03-19',quote='Issued 19 במרץ 2025.')
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual('document',r['date_context']['role'])
        self.assertTrue(r['date_gate_passed'])
        self.assertIsNone(r['meeting_date'])
        self.assertTrue(all(n['action_date'] is None for n in r['date_notes']))
        a['initial']['meeting_status']='uncertain'
        self.assertFalse(C.resolve(p,dict(s0001=a))['date_gate_passed'])

    def test_non_governing_roles(self):
        for role in ('publication','production','deadline','signature','reporting_end','upload','catalogue'):
            a=pair()
            a['initial']['date_notes']=[dict(role=role,value='2025-06-12',quote=fixture.TEXT,source='p1.001')]
            self.assertFalse(C.resolve(source(),dict(s0001=a))['date_gate_passed'])
        for quote in ('','12.06.2025','Example Borough','2025'):
            a=pair()
            for v in a.values():
                field(v,'date')['quote']=quote
            self.assertFalse(C.resolve(source(),dict(s0001=a))['date_gate_passed'])
        self.assertFalse(D.dated_line('2025-06-12','2025 item 6 with 12 points'))
        self.assertFalse(D.dated_line('2025-06-12','12.6.25'))
        self.assertTrue(D.dated_line('2025-06-12','12.6.25','2025 session 12.6.25'))

    def test_reporting_year_separate(self):
        a=pair()
        for v in a.values():
            field(v,'role')['value']='budget'
            field(v,'date').update(field='reporting',value='reporting:2025',quote='')
            v['meeting_status']='not_applicable'
        r=C.resolve(source(),dict(s0001=a))
        self.assertEqual('reporting',r['label']['year_field'])
        self.assertEqual('pending_approval',r['state'])
        self.assertFalse(r['date_gate_passed'])
        for v in a.values():
            v['claims'].remove(field(v,'reporting'))
        self.assertEqual('held',C.resolve(source(),dict(s0001=a))['state'])

    def test_topic_scope_and_citation(self):
        p,a=split()
        sec=p['sections']['s0002']
        r=C.resolve(p,a)
        self.assertTrue(r['date_gate_passed'])
        self.assertEqual('p2.001',r['claims']['topic/culture']['other_sections'][0]['source'])
        self.assertNotIn('target',json.loads(C.body(p,'initial',{},W.models(),'s0002')['input'][0]['content'][0]['text']))
        v=a['s0002']['independent']
        v['uncertain']=[dict(field='date',kind='missing',reason='No date here')]
        with self.assertRaises(ValueError):
            C.check(v,C.read_schema(sec))
        v['uncertain']=[]
        v['signals']=[dict(field='issuer',kind='conflict',source='p1.001',quote=fixture.TEXT,reason='Out of scope')]
        with self.assertRaises(ValueError):
            C.resolve(p,a)

    def test_real_contradiction_requires_specific_verdict(self):
        a=pair()
        a['initial']['uncertain']=[dict(kind='conflict',field='issuer',source='p1.001',reason='Two possible issuers')]
        a['adjudicate']=dict(c0=verdict('A'),initial_0=verdict('unresolved'))
        self.assertEqual('held',C.resolve(source(),dict(s0001=a))['state'])
        a['adjudicate']['initial_0']=verdict('resolved')
        r=C.resolve(source(),dict(s0001=a))
        self.assertEqual('resolved',r['audit']['s0001'][0]['state'])
        self.assertEqual('pending_approval',r['state'])

    def test_source_and_extraction_defects_and_proof(self):
        for kind in ('source_defect','extraction_defect'):
            a=pair()
            a['initial']['uncertain'].append(dict(kind=kind,field='title',source='p1.001',reason='Illegible title'))
            self.assertEqual('held',C.resolve(source(),dict(s0001=a))['state'])
        p=dict(source(),proof_needed=True)
        self.assertIsNone(C.resolve(p,dict(s0001=pair())))
        r=C.resolve(p,dict(s0001=pair(),document=dict(proof={'1':dict(finding='numeric',observation='Wrong amount')})))
        self.assertFalse(r['date_gate_passed'])
        self.assertEqual('held',r['state'])

    def test_explicit_detail_preserved(self):
        a=pair()
        field(a['initial'],'topic')['detail']='libraries and public events'
        r=C.resolve(source(),dict(s0001=a))
        self.assertEqual(['culture'],r['label']['topics'])
        self.assertEqual([],r['disputed'])
        self.assertEqual('libraries and public events',r['audit']['s0001'][0]['evidence']['detail'])

    def test_comparative_adjudication(self):
        a=pair()
        for v,t in zip(a.values(),['new.library','new.library_access']):
            field(v,'topic')['value']=t
            v['coverage'][0]['topics']=[t]
        choices=C.body(source(),'adjudicate',a,W.models())['text']['format']['schema']['properties']
        self.assertEqual(['c0'],list(choices))
        for choice,expected in [('both',['new.library','new.library_access']),('B',['new.library_access'])]:
            a['adjudicate']=dict(c0=verdict(choice))
            r=C.resolve(source(),dict(s0001=a))
            self.assertEqual(expected,r['proposals'])
            self.assertEqual(2,len(r['disputed'][0]['alternatives']))
            self.assertEqual('held',r['state'])
        field(a['initial'],'topic')['source']='invalid'
        a['adjudicate']=dict(c0=verdict('both'))
        with self.assertRaises(ValueError):
            C.resolve(source(),dict(s0001=a))

    def test_signal_queued_once_and_unrelated_document_advances(self):
        p,a=split()
        a['s0002']['initial']['signals']=[dict(field='issuer',kind='conflict',source='p2.001',
                    quote='Another council',reason='Issuer conflict')]
        db=S.init(sqlite3.connect(':memory:'))
        self.addCleanup(db.close)
        for item in (p,source(2)):
            db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(item['bound']['id'],C.digest(item),L.encode(item)))
        W.plan(db,W.models(),'standard')
        for stage in C.READS:
            for row in db.execute("SELECT * FROM requests WHERE stage=?",(stage,)).fetchall():
                if stage=='independent' and row['section']=='s0002':
                    continue
                db.execute("UPDATE requests SET state='done',answer=? WHERE id=?",(L.encode(a[row['section']][stage]),row['id']))
            W.advance(db)
        self.assertEqual('pending_approval',db.execute('SELECT state FROM docs WHERE id=2').fetchone()[0])
        self.assertFalse(db.execute("SELECT 1 FROM requests WHERE stage='adjudicate'").fetchone())
        db.execute("UPDATE requests SET state='done',answer=? WHERE state='queued'",(L.encode(secondary()),))
        W.advance(db)
        W.advance(db)
        rows=db.execute("SELECT * FROM requests WHERE stage='adjudicate'").fetchall()
        self.assertEqual(1,len(rows))
        b=W.message(db,1,'adjudicate')
        self.assertEqual(rows[0]['id'],W.identity(db,1,'adjudicate',b))
        data=json.loads(b['input'][0]['content'][0]['text'])
        self.assertEqual(['issuer'],[v['field'] for v in data['choices'].values()])
        self.assertEqual({'p1.001','p2.001'},{r for r,_ in data['passages']})
        db.execute("UPDATE requests SET state='done',answer=? WHERE state='queued'",
                   (L.encode(dict(c0=verdict('A'),signal_0=verdict('unresolved'))),))
        W.advance(db)
        self.assertEqual('held',db.execute('SELECT state FROM docs WHERE id=1').fetchone()[0])

    def test_incomplete_or_conflicting_date_has_no_pass(self):
        a=pair()
        for v in a.values():
            v['claims'].remove(field(v,'date'))
            v['meeting_status']='undated'
        self.assertFalse(C.resolve(source(),dict(s0001=a))['date_gate_passed'])
        a=pair()
        p=source()
        p['spans']['p1.001']+='\nChanged to 2025-06-13.'
        field(a['independent'],'date').update(value='meeting:2025-06-13',quote='Changed to 2025-06-13.')
        self.assertFalse(C.resolve(p,dict(s0001=a))['date_gate_passed'])
        a['adjudicate']=dict(c0=verdict('unresolved'))
        self.assertFalse(C.resolve(p,dict(s0001=a))['date_gate_passed'])

    def test_mixed_date_requires_legible_original(self):
        p=source()
        p['images']['p1.image']='fixture'
        p['atoms']['a']['refs'].append('p1.image')
        a=pair()
        for v in a.values():
            v['visuals']=[dict(source='p1.image',legible=True,observation='Meeting header')]
            field(v,'date').update(source='p1.image',quote='Meeting on 12 June 2025')
        self.assertTrue(C.resolve(p,dict(s0001=a))['date_gate_passed'])
        a['initial']['visuals'][0]['legible']=False
        self.assertFalse(C.resolve(p,dict(s0001=a))['date_gate_passed'])

    def test_uncited_conflict_cannot_be_cleared(self):
        a=pair()
        a['initial']['uncertain']=[dict(kind='conflict',field='title',source='',reason='Other title')]
        with self.assertRaises(ValueError):
            C.body(source(),'adjudicate',a,W.models())

    def test_unrelated_and_ambiguous_topics_not_paired(self):
        def make(side,term,source):
            return {side:dict(field='topic',source=source,value='new.'+term)}
        items={'topic/new.library':make('A','library','r'),
               'topic/new.library_funding':make('B','library_funding','r'),
               'topic/new.library_staff':make('B','library_staff','r'),
               'topic/new.safety':make('A','safety','r'),
               'topic/new.safety_measures':make('B','safety_measures','s')}
        D.group_topics(items)
        self.assertEqual(5,len(items))

    def test_standard_interrupted_pair_no_duplicate(self):
        from unittest.mock import patch
        from .test_responses import Simulated
        db=S.init(sqlite3.connect(':memory:'))
        self.addCleanup(db.close)
        api=Simulated()
        api.lost=TimeoutError()
        for i in (1,2):
            p=source(i)
            db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(i,C.digest(p),L.encode(p)))
        W.plan(db,W.models(),'standard')
        W.authorize(db,W.DOLLAR)
        with patch.object(L,'running'),patch.object(fixture,'read',return_value=reading()):
            for _ in range(4):
                W.tick(db,api,run=True,verify=lambda p:None)
            self.assertEqual(['waiting','pending_approval'],[r[0] for r in db.execute('SELECT state FROM docs ORDER BY id')])
            self.assertEqual(3,len(api.remote))
            job=db.execute("SELECT id FROM jobs WHERE state='uncertain'").fetchone()[0]
            W.responses.reconcile(db,api,job,'resp_1',lambda p:None)
            for _ in range(3):
                W.tick(db,api,run=True,verify=lambda p:None)
        self.assertEqual(4,len(api.remote))
        self.assertEqual(2,db.execute("SELECT count(*) FROM docs WHERE state='pending_approval'").fetchone()[0])
