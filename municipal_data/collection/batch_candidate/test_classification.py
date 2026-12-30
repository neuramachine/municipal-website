"""Mechanical acceptance controls. All readings and judgments here are test doubles."""
from contextlib import closing
from copy import deepcopy
import sqlite3
import unittest

import ledger as L
from . import approval as A, contract as C, passage_proof as P, resolution as R, store as S, workflow as W
from . import test_document as D, test_passage_proof as F, test_selective as V, test_topics as T


def packet():
    return R.prepare(T.verified(V.packet()))


def review(p,reads,*,proof=None,**judgments):
    return C.resolve(p,dict(s0001=reads,**judgments,**{k:dict(proof=v) for k,v in (proof or {}).items()}),preview=True)


def judgment(p,reads,**choices):
    body=C.body(p,'adjudicate',reads,W.models())
    return dict(reads,adjudicate=C.bind_judge(p,'s0001',body,choices))


def answer(p,r,choices):
    sid,=r['pending_resolution']
    body=R.question_body(p,r['questions'][sid],W.models())
    rows={'q'+str(i):dict(choice=choice,source=source,quote=quote,reason='Simulated original check')
          for i,(choice,source,quote) in enumerate(choices)}
    return {sid:dict(adjudicate=C.bind_judge(p,sid,body,rows))}


class Classification(unittest.TestCase):
    def setUp(self):
        self.p=packet()
        self.a=D.pair()
        self.first={'proof.1':F.answers(self.p)['proof.1']}

    def test_complete_vocabulary_preserved(self):
        self.assertEqual(len(C.VOCAB),25)
        self.assertEqual(len(C.LEGACY_TOPICS),20)
        for topic in C.VOCAB:
            for a in self.a.values():
                D.field(a,'topic')['value']=topic
                a['coverage'][0]['topics']=[topic]
            r=review(self.p,self.a,proof=self.first)
            self.assertEqual(r['label']['topics'],[topic])
            self.assertEqual(len(A.eligible(self.p,r)),1)

    def test_never_promote_or_rewrite_a_proposal(self):
        for topic in ['new.employment','Employment','public safety','finance_debt','unsupported']:
            for a in self.a.values():
                D.field(a,'topic')['value']=topic
                a['coverage'][0]['topics']=[topic]
            r=review(self.p,self.a)
            self.assertEqual(r['state'],'held')
            self.assertFalse(r['proof'].get('pending'))
            self.assertFalse(r['label']['topics'])
            if topic.startswith('new.'):
                self.assertEqual(r['proposals'],[topic])

    def test_unresolvable_missing_date_skips_disputes(self):
        D.field(self.a['initial'],'purpose')['value']='Other'
        for a in self.a.values():
            a['claims'].remove(D.field(a,'date'))
        r=review(self.p,self.a)
        self.assertTrue(r['blocked'])
        self.assertIn('document/missing_date',[v['id'] for v in r['resolution_issues']])
        with closing(S.init(sqlite3.connect(':memory:'))) as db:
            db.execute("insert into docs values(?,?,?,'ready',null,null)",(1,C.digest(self.p),L.encode(self.p)))
            W.advance_fields(db,self.p,dict(s0001=self.a),set(),[])
            self.assertEqual(db.execute('select state from docs').fetchone()[0],'held')
            self.assertFalse(db.execute('select 1 from requests').fetchone())

    def test_missing_date_stops_before_unrelated_subject_section(self):
        p=self.p
        p['atoms']['b']=dict(unit=2,refs=['r2'])
        p['spans']['r2']=p['excerpts']['2']
        p['sections']['s0002']=dict(p['sections']['s0001'],metadata=False,keys=['b'])
        p=R.prepare(p)
        for a in self.a.values():
            a['claims'].remove(D.field(a,'date'))
        with closing(S.init(sqlite3.connect(':memory:'))) as db:
            db.execute("insert into docs values(?,?,?,'waiting',null,null)",(1,C.digest(p),L.encode(p)))
            W.advance_fields(db,p,dict(s0001=self.a),set(),[])
            state,saved=db.execute('select state,result from docs').fetchone()
            self.assertEqual(state,'held')
            self.assertIn('document/missing_date',saved)
            self.assertEqual(saved,L.encode(C.resolve(p,dict(s0001=self.a))))
            self.assertFalse(db.execute('select 1 from requests').fetchone())

    def test_dispute_and_changed_question(self):
        D.field(self.a['independent'],'issuer')['value']='Other'
        a=judgment(self.p,self.a,c0=D.verdict('unresolved'))
        r=review(self.p,a)
        self.assertTrue(r['blocked'])
        self.assertFalse(r['proof'].get('pending'))
        D.field(a['independent'],'issuer')['value']='Different'
        with self.assertRaisesRegex(ValueError,'question changed'):
            review(self.p,a)

    def test_invalid_citation_cannot_be_used(self):
        for a in self.a.values():
            D.field(a,'topic')['quote']='Not in this passage'
        r=review(self.p,self.a)
        self.assertEqual(r['state'],'held')
        self.assertFalse(r['proof'].get('pending'))
        self.assertNotIn('topic/culture',r['claims'])
        self.assertTrue(all('substantive' not in v.get('options',{}) for v in r['resolution_issues']))

    def test_independent_unit_alternative_and_duplicate_protection(self):
        for a in self.a.values():
            D.field(a,'topic').update(source='wrong')
        r=review(self.p,self.a)
        self.assertFalse(r['blocked'])
        one=answer(self.p,r,[('substantive','p1.001','reading programme')])
        ok=review(self.p,self.a,proof=self.first,**one)
        self.assertEqual(ok['state'],'pending_approval')
        self.assertEqual(ok['claims']['topic/culture']['source'],'p1.001')
        self.assertFalse(ok['pending_resolution'])
        self.assertEqual(ok,review(self.p,self.a,proof=self.first,**one))
        forged=answer(self.p,r,[('substantive','p1.001','absent reference')])
        self.assertTrue(review(self.p,self.a,**forged)['blocked'])
        D.field(self.a['initial'],'topic')['value']='education'
        self.a['initial']['coverage'][0]['topics']=['education']
        with self.assertRaises(ValueError):
            review(self.p,self.a,**one)

    def test_invalid_first_but_valid_other_reference(self):
        for a in self.a.values():
            a['claims'].insert(0,dict(D.field(a,'topic'),source='wrong'))
        r=review(self.p,self.a,proof=self.first)
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(len([v for v in r['resolution_issues'] if 'citation/' in v['id']]),2)

    def test_alternatives_must_be_settled_for_each_unit(self):
        p=self.p
        p['atoms']['b']=dict(unit=2,refs=['r2'])
        p['spans']['r2']=p['excerpts']['2']
        p['sections']['s0001']['keys'].append('b')
        p=R.prepare(p)
        for a in self.a.values():
            D.field(a,'topic')['source']='wrong'
            a['coverage'].append(dict(unit='b',source='r2',status='topic',topics=['culture'],reason='Another matter'))
        r=review(p,self.a)
        choices=[('substantive','p1.001','library'),('incidental','r2','Second page')]
        result=review(p,self.a,proof=F.answers(p),**answer(p,r,choices))
        self.assertEqual(result['state'],'pending_approval')
        self.assertEqual(result['coverage']['s0001']['b']['topics'],[])
        self.assertEqual(result['coverage']['s0001']['b']['status'],'incidental')
        self.assertEqual(result['coverage']['s0001']['a']['status'],'topic')
        self.assertEqual(set(result['required_parts']),{'t1','t2'})

    def test_invalid_citation_cannot_supply_only_subject_or_proof(self):
        for a in self.a.values():
            D.field(a,'topic')['quote']='not present'
        r=review(self.p,self.a)
        self.assertTrue(r['blocked'])
        self.assertIn('document/no_registered_topic',[v['id'] for v in r['resolution_issues']])
        self.assertEqual(P.citation_parts(self.p,{},['absent']),{'absent':[]})

    def test_failed_read_is_structured_and_stops_proof(self):
        r=review(self.p,dict(initial=self.a['initial']))
        self.assertTrue(r['blocked'])
        self.assertEqual(r['resolution_issues'][-1]['id'],'document/incomplete_readings')
        self.assertFalse(r['proof'].get('pending'))

    def test_coverage_gap_cannot_borrow_a_verified_subject(self):
        p=self.p
        p['atoms']['b']=dict(unit=2,refs=['r2'])
        p['spans']['r2']=p['excerpts']['2']
        p['sections']['s0001']['keys'].append('b')
        p=R.prepare(p)
        for a in self.a.values():
            a['coverage'].append(dict(unit='b',status='unresolved',source='r2',topics=[],reason='Unreadable'))
        r=review(p,self.a)
        self.assertTrue(r['blocked'])
        self.assertEqual(r['coverage']['s0001']['b']['status'],'unresolved')
        self.assertFalse(r['proof'].get('pending'))
        self.a['initial']['coverage'][-1].update(status='incidental')
        r=review(p,self.a)
        self.assertFalse(r['blocked'])
        judgment=answer(p,r,[('A','r2','Second page')])
        r=review(p,self.a,proof=self.first,**judgment)
        self.assertEqual(r['coverage']['s0001']['b']['status'],'incidental')
        self.assertEqual(r['proof']['pending'],['proof.2'])
        self.assertEqual(r['state'],'held')
        self.assertEqual(review(p,self.a,proof=F.answers(p),**judgment)['state'],'pending_approval')

    def test_mixed_question_cannot_create_an_answer(self):
        for a in self.a.values():
            a['claims'].append(dict(D.field(a,'topic'),value='education'))
            a['coverage'][0]['topics'].append('education')
        r=review(self.p,self.a)
        self.assertEqual(len(r['questions']),1)
        for choice,allowed in [('unresolved',False),('incidental',True)]:
            one=answer(self.p,r,[('substantive','p1.001','library'),(choice,'p1.001','reading programme')])
            a=review(self.p,self.a,**one)
            self.assertEqual(a['blocked'],not allowed)
            self.assertEqual(a['label']['topics'],['culture'])
        wrong=answer(self.p,r,[('other','p1.001','library')]*2)
        with self.assertRaises(ValueError):
            review(self.p,self.a,**wrong)

    def test_unverified_text_on_same_page_is_withheld(self):
        p=self.p
        p['excerpts']['1']+='\nA different matter cannot be published.'
        p=P.plan(p)
        r=review(p,self.a)
        self.assertEqual(r['required_parts'],['t1'])
        r=review(p,self.a,proof=self.first)
        self.assertEqual(r['proof']['history']['t2']['status'],'deferred')
        self.assertEqual(len(A.eligible(p,r)),1)
        self.assertNotIn('different matter',A.eligible(p,r)[0]['text'])

    def test_warning_source_is_mandatory_and_cannot_be_inferred_from_prose(self):
        p,groups=D.split()
        p=R.prepare(p)
        for sid,section in p['sections'].items():
            schema=C.read_schema(section)
            shape=schema['properties']['uncertain']['items']
            self.assertEqual(shape['properties']['source']['enum'],C.refs(p,section))
            for src in [None,'',section['keys'][0],'bad']:
                a=deepcopy(groups[sid]['initial'])
                warning=dict(field='topic',kind='conflict',reason='decision_only p1.001')
                if src is not None:
                    warning.update(source=src)
                a['uncertain']=[warning]
                parsed=C.decode(L.encode(a),schema,'initial',isolated=True)
                self.assertTrue(parsed['_rejected'])
                self.assertEqual(parsed['uncertain'],[])

    def test_legacy_subject_warning_remains_unbound(self):
        p,groups=D.split()
        p=dict(p,resolution_policy=R.POLICY,topic_policy=C.T.POLICY)
        groups['s0002']['initial']['uncertain']=[dict(field='topic',kind='conflict',reason='p2.001')]
        audit=[]
        C.compare(p,groups['s0002'],p['sections']['s0002'],audit=audit)
        w=next(v for v in audit if 'id' in v)
        self.assertTrue(w['rejection'])
        self.assertNotIn('source',w)

    def test_source_bound_observation_requires_exact_literal_and_no_downstream_hold(self):
        a=self.a
        a['initial']['uncertain']=[dict(field='topic',source='p1.001',kind='conflict',reason='Names differ')]
        for choice,lit,ok in [('decision_only','library',False),('observation','fabrication',False),
                              ('unresolved','library',False),('observation','library',True)]:
            v=dict(choice=choice,reason=f'p1.001 [[{lit}]] detail only')
            reviewed=judgment(self.p,a,initial_0=v)
            r=review(self.p,reviewed)
            self.assertEqual(not r['blocked'],ok)
            if ok:
                r=review(self.p,reviewed,proof=self.first)
                self.assertTrue(A.eligible(self.p,r))
                self.assertEqual(r['observations'][0]['warning']['reason'],'Names differ')
            else:
                self.assertFalse(r['proof'].get('pending'))

    def test_disjoint_extraction_defect_does_not_publish_or_block(self):
        p=self.p
        p['atoms']['a']['refs'].append('marginal')
        p['spans']['marginal']='Page heading'
        p['excerpts']['1']+='\nPage heading'
        p['bound']['published']['file']='https://example.invalid/'
        p=R.prepare(P.plan(p))
        for a in self.a.values():
            D.field(a,'publisher')['source']='publisher'
            a['uncertain']=[dict(field='publisher',source='marginal',kind='extraction_defect',reason='Broken margin')]
        r=review(p,self.a,proof=self.first)
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['proof']['history']['t2']['status'],'deferred')
        self.assertEqual(len(A.eligible(p,r)),1)
        self.a['initial']['uncertain'][0]['source']='p1.001'
        self.assertTrue(review(p,self.a)['blocked'])

    def test_terminal_passage_failure_stops_other_groups(self):
        p=self.p
        p['spans']['r2']=p['excerpts']['2']
        p['atoms']['b']=dict(unit=2,refs=['r2'])
        p['sections']['s0001']['keys'].append('b')
        for a in self.a.values():
            D.field(a,'purpose')['source']='r2'
            a['coverage'].append(dict(unit='b',source='r2',status='incidental',topics=[],reason='Closing'))
        p=R.prepare(p)
        initial={'proof.1':{'t1':F.row('unreadable')}}
        self.assertEqual(review(p,self.a,proof=initial)['proof']['pending'][0],'review.1')
        initial['review.1']=initial['proof.1']
        r=review(p,self.a,proof=initial)
        self.assertEqual(r['proof']['pending'],[])
        self.assertEqual(r['proof']['skipped'],['proof.2'])
        self.assertFalse(r['date_gate_passed'])
        self.assertIn('document/proof',[v['id'] for v in r['resolution_issues']])

    def test_signed_date_unknown(self):
        p=self.p
        p['excerpts']['1']=p['spans']['p1.001']=p['spans']['p1.001']+' Signature ____'
        for a in self.a.values():
            a['date_notes']=[dict(role='signature',value='',source='p1.001',quote='Signature ____')]
            a['uncertain']=[dict(field='date',kind='missing',source='p1.001',reason='Signature date unknown')]
        p=P.plan(p)
        r=review(p,self.a)
        self.assertTrue(all(v['action_date'] is None for v in r['date_notes']))
        self.assertFalse(r['date_gate_passed'])
        r=review(p,self.a,proof={'proof.1':F.answers(p)['proof.1']})
        self.assertTrue(r['date_gate_passed'])
        self.assertEqual(r['state'],'pending_approval')
        self.assertTrue(all(v['action_date'] is None and not v['value'] for v in r['date_notes']))
        self.assertEqual(len(r['observations']),2)
