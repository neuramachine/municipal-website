"""Controlled investigation controls. No provider, scoring or municipal answers."""
from contextlib import closing
from copy import deepcopy
import json
import sqlite3
from unittest import TestCase

import ledger as L
from . import approval as A, contract as C, investigation as I, passage_proof as P, workflow as W
from . import test_precision as F, test_document as D, test_passage_proof as T
from . import collection_run as R, store as S, worker_result as V


def finding(q,**changes):
    result=dict(choice='supported',source='p1.001',unit='a',quote='reading programme',value='culture',
                exact=True,owned=True,supports=True,context='Library programme',reason='Fixture original',
                page='',region='',query='')
    if q['kind']=='scope':
        w=q['warning']
        result.update(choice='observation',source=w['source'],unit=q['units'][0],
                      quote=w.get('literal',w.get('quote')),value='')
    elif q['kind']=='unit':
        result.update(value='')
    elif q.get('field')=='date':
        result.update(value='meeting:2025-06-12',quote='Council meeting on 2025-06-12')
    elif q['kind']=='topic' and q['section']=='s0002':
        result.update(source='p2.image',unit='b',quote='Library services')
    return dict(result,**changes)


def decide(p,g,reply=finding):
    """Simulate just the next original judgment and validate its response wire schema."""
    r=C.resolve(p,g,preview=True)
    name=r['pending_resolution'][0]
    group=r['questions'][name]
    body=I.body(p,group,W.models())
    rows={f'q{j}':reply(q) for j,q in enumerate(group)}
    answer=C.decode(L.encode(rows),body['text']['format']['schema'],'adjudicate',isolated=True)
    g[name]=dict(adjudicate=C.bind_judge(p,name,body,answer))
    return C.resolve(p,g,preview=True)


def finish(p,g,reply=finding,bad=()):
    for _ in range(10):
        r=C.resolve(p,g,preview=True)
        if r['pending_resolution']:
            decide(p,g,reply)
        elif r['proof'].get('pending'):
            name=r['proof']['pending'][0]
            phase,group=name.split('.')
            wanted=P.targets(dict(p,proof_keys=r['required_parts']),group,phase,
                             {k:v['proof'] for k,v in g.items() if 'proof' in v})
            g[name]=dict(proof={k:T.row('unreadable' if k in bad else 'faithful') for k in wanted})
        else:
            return C.resolve(p,g)
    raise AssertionError('Unbounded investigation')


class Investigation(TestCase):
    """Preserve the sealed investigation-1 replay and its original stopping rules."""
    def setUp(self):
        self.p=dict(F.packet(),investigation_policy=I.PREVIOUS)
        self.a=F.pair()
        self.g={'s0001':self.a}

    def two(self):
        p,self.g=F.two_sections()
        self.p=dict(p,investigation_policy=I.PREVIOUS)
        self.a=self.g['s0001']

    def missing(self):
        for a in self.a.values():
            a['claims'].remove(D.field(a,'date'))
            a['meeting_status']='uncertain'

    def test_missing_date_cannot_suppress_other_section_or_search_proof(self):
        self.two()
        self.missing()
        first=C.resolve(self.p,self.g,preview=True)
        self.assertEqual(first['gates']['investigation']['state'],'required')
        self.assertFalse(first['gates']['investigation']['eligible'])
        def reply(q):
            if q['kind']=='locate':
                self.assertNotIn('readings',q)
                return finding(q,choice='unresolved',supports=False)
            return finding(q)
        r=finish(self.p,self.g,reply)
        self.assertTrue(r['gates']['investigation']['insufficient_essential_evidence'])
        self.assertIn('s0002/topic/culture',r['investigation']['history'])
        self.assertEqual(r['gates']['investigation']['fields']['issuer'],'verified')
        self.assertEqual(list(r['proof']['accepted']),['t1'])
        self.assertFalse(r['date_gate_passed'] or r['pending_resolution'] or r['merge_authorized'])
        with self.assertRaises(ValueError):
            A.eligible(self.p,r)

    def test_blind_lookup_must_be_confirmed_on_the_same_new_evidence(self):
        self.missing()
        for changed in (False,True):
            def reply(q):
                if changed and q.get('lookup'):
                    return finding(q,quote='2025-06-12')
                return finding(q)
            r=finish(self.p,deepcopy(self.g),reply)
            self.assertEqual(len(r['investigation']['history']['s0001/field/date']),2)
            self.assertEqual(r['date_gate_passed'],not changed)
            if not changed:
                self.assertEqual(len(A.eligible(self.p,r)),1)

    def test_missing_auxiliary_is_private_and_conflicting_date_function_is_not(self):
        for quote,role,ok in [('Unknown date','other',True),('2025-06-12','signature',False)]:
            self.a['initial']['date_notes']=[dict(source='p1.001',role=role,quote=quote,value='2025-06-12')]
            r=finish(self.p,deepcopy(self.g))
            self.assertEqual(r['date_gate_passed'],ok)
            if ok:
                self.assertIn('document/invalid_auxiliary_date/0',r['gates']['investigation']['withheld'])
                self.assertEqual(len(A.eligible(self.p,r)),1)

    def test_rejected_citation_needs_new_anchor_and_original_passage(self):
        for a in self.a.values():
            D.field(a,'topic')['quote']='reading, programme'
        for quote,ok in [('reading programme',True),('reading, programme',False)]:
            r=finish(self.p,deepcopy(self.g),lambda q:finding(q,quote=quote))
            self.assertEqual(len([v for v in r['resolution_issues'] if v['outcome']=='rejected']),2)
            self.assertEqual(r['state']=='pending_approval',ok)
            if ok:
                c=r['claims']['topic/culture']
                self.assertEqual(c['anchor']['literal'],quote)
                self.assertEqual(c['investigation'],'s0001/topic/culture')
                self.assertTrue(A.eligible(self.p,r))
        self.assertTrue(finish(self.p,self.g,bad=['t1'])['blocked'])

    def test_agreement_never_substitutes_for_quote_ownership_or_semantics(self):
        for a in self.a.values():
            F.add_topic(a,'education',quote='reading programme')
        for flag in I.CHECKS:
            def reply(q):
                if q['subjects']==['education']:
                    return finding(q,value='education',**{flag:False})
                return finding(q)
            r=finish(self.p,deepcopy(self.g),reply)
            self.assertEqual(r['withheld_topics'],['education'])
            self.assertEqual(r['label']['topics'],['culture'])
            self.assertEqual(len(A.eligible(self.p,r)),1)
            r['investigation']['history']['s0001/topic/culture'][-1]['answer'][flag]=False
            with self.assertRaises(ValueError):
                A.eligible(self.p,r)

    def test_image_only_agreement_with_wrong_heading_is_excluded(self):
        self.two()
        for a in self.g['s0002'].values():
            a['claims'][0].update(value='education',quote='Library services')
            a['coverage'][0].update(topics=['education'])
        def reply(q):
            if q['section']=='s0002':
                return finding(q,value='education',context='Services for adult readers',supports=False)
            return finding(q)
        r=finish(self.p,self.g,reply)
        self.assertEqual(r['withheld_topics'],['education'])
        self.assertEqual([v['page'] for v in A.eligible(self.p,r)],[1])
        self.assertNotIn('topic/education',r['claims'])

    def test_essential_cannot_borrow_another_sections_topic(self):
        self.two()
        self.g['s0002']['initial']['essential_topics']=['culture']
        r=finish(self.p,self.g,lambda q:finding(q,owned=q['section']=='s0001'))
        self.assertTrue(r['blocked'])
        self.assertEqual(r['claims']['topic/culture']['section'],'s0001')
        self.assertEqual(list(r['proof']['accepted']),['t1'])

    def test_reject_unregistered_and_allow_two_independent_proposals(self):
        for a in self.a.values():
            D.field(a,'topic').update(value='new.community_reading',quote='reading programme')
            a['coverage'][0]['topics']=a['essential_topics']=['new.community_reading']
        for v in ('new.community_reading','Culture','culture'):
            r=finish(self.p,deepcopy(self.g),lambda q:finding(q,value=v))
            self.assertEqual(r['excluded_proposals'],['new.community_reading'])
            self.assertEqual(r['state']=='pending_approval',v=='culture')
            if v=='culture':
                self.assertTrue(A.eligible(self.p,r))
                self.assertIn('registration',r['claims']['topic/culture'])

    def test_duplicate_annex_warning_one_judgment_two_preserved_reports(self):
        for a in self.a.values():
            a['uncertain']=[F.warning('missing_annex',kind='missing',reason='Referenced material unavailable')]
        r=finish(self.p,self.g)
        self.assertEqual(len(r['observations']),2)
        self.assertEqual(len(r['investigation']['history']),2)
        self.assertTrue(A.eligible(self.p,r))
        self.assertEqual(r['observations'][1]['answered_by'],r['observations'][0]['id'])

    def test_unresolved_conflict_restriction_and_other_work(self):
        self.two()
        a=self.g['s0002']['initial']
        a['signals']=[dict(kind='conflict',field='purpose',source='p2.image',quote='Library services',
                           reason='Different event')]
        self.a['independent']['uncertain']=[F.warning('restriction')]
        r=finish(self.p,self.g,lambda q:finding(q,choice='unresolved') if q['kind']=='scope' else finding(q))
        self.assertEqual(r['state'],'held')
        self.assertTrue(r['proof']['accepted'])
        self.assertEqual(len([v for v in r['resolution_issues'] if v['outcome']=='blocked']),2)

    def test_unreadable_page_does_not_cancel_covered_work(self):
        self.two()
        self.g['s0002']['independent']['visuals'][0]['legible']=False
        r=finish(self.p,self.g,lambda q:finding(q,choice='unresolved') if q['kind']=='unit' else finding(q))
        self.assertEqual(r['coverage']['s0002']['b']['status'],'unresolved')
        self.assertEqual(r['state'],'held')
        self.assertTrue(r['proof']['accepted'])

    def test_displaced_text_uses_original_without_indexing_damage(self):
        self.two()
        p=self.p
        p['atoms']['b']['refs']=['m','n','p2.image']
        p['spans'].update(m='Primary school programme.',n='Misplaced heading.')
        p['excerpts']['2']='Primary school programme. Misplaced heading.'
        p['text_recovery']['original']=C.digest(p['excerpts'])
        for a in self.g['s0002'].values():
            a['claims'][0].update(source='m',quote='Primary school programme',value='education')
            a['coverage'][0]['topics']=a['essential_topics']=['education']
            a['uncertain']=[F.warning('transcription',source='n',kind='extraction_defect',
                       subjects=['education'],literal='Misplaced heading',reason='Blocks reversed')]
        p=C.X.prepare(P.plan(p))
        def reply(q):
            if q['kind']=='scope':
                return finding(q,choice='text_only')
            if q['section']=='s0002':
                return finding(q,value='education',quote='Primary school programme')
            return finding(q)
        r=finish(p,self.g,reply)
        self.assertEqual(r['claims']['topic/education']['source'],'p2.image')
        self.assertEqual([v['page'] for v in A.eligible(p,r)],[1])
        self.assertEqual(r['proof']['history']['t2']['status'],'deferred')

    def test_failed_optional_passage_only_removes_its_consumers(self):
        self.two()
        p=self.p
        p['atoms']['b']['refs'].insert(0,'m')
        p['spans']['m']=p['excerpts']['2']
        p=C.X.prepare(p)
        for a in self.g['s0002'].values():
            a['claims'][0].update(source='m',quote='Second page',value='education')
            a['coverage'][0]['topics']=['education']
        r=finish(p,self.g,lambda q:finding(q,source='m',quote='Second page',value='education')
                 if q['section']=='s0002' else finding(q),bad=['t2'])
        self.assertEqual(r['withheld_topics'],['education'])
        self.assertEqual([v['page'] for v in A.eligible(p,r)],[1])
        self.assertEqual(r['proof']['history']['t2']['status'],'needs_review')

    def test_query_and_crop_cannot_escape_original_or_create_a_loop(self):
        self.two()
        for query,page,region,want in [('Second','','',True),('No hit','','',False),('','3','',False),
                                        ('','1','4',True),('','1','',False)]:
            q=C.resolve(self.p,self.g,preview=True)['questions']['investigate.1'][0]
            d=finding(q,choice='inspect',query=query,page=page,region=region)
            self.assertEqual(bool(I.inspect(self.p,[q],q,d)),want)
        def reply(q):
            if q['section']=='s0001':
                return finding(q,choice='inspect',page='1',region='4')
            return finding(q)
        result=finish(self.p,self.g,reply)
        self.assertEqual(len(result['investigation']['history']['s0001/topic/culture']),2)
        self.assertNotIn('other_sections',result['claims']['topic/culture'])
        self.assertFalse(result['pending_resolution'])

    def test_question_binding_and_independent_siblings(self):
        self.a['initial']['uncertain']=[F.warning('detail')]
        r=decide(self.p,self.g,lambda q:finding(q,choice='invalid') if q['kind']=='scope' else finding(q))
        self.assertTrue(r['blocked'])
        self.assertEqual(r['proof']['pending'],['proof.1'])
        self.assertIn('topic/culture',r['claims'])
        self.assertEqual(r,C.resolve(self.p,json.loads(L.encode(self.g)),preview=True))
        self.a['initial']['uncertain'][0]['reason']='Changed'
        with self.assertRaisesRegex(ValueError,'question changed'):
            C.resolve(self.p,self.g)

    def test_tampered_original_and_identity_fail_closed(self):
        for field in ('publisher','municipality'):
            g=deepcopy(self.g)
            D.field(g['s0001']['initial'],field)['value']='Other City'
            with self.assertRaisesRegex(ValueError,'municipal identity'):
                C.resolve(self.p,g)
        self.p['bound']['published']['sha256']='changed'
        with self.assertRaisesRegex(ValueError,'Publisher'):
            C.resolve(self.p,self.g)


    def test_one_crop_shared_before_any_judgment(self):
        for a in self.a.values():
            F.add_topic(a,'education',quote='reading programme')
        def reply(q):
            if 'inspection' not in q:
                return finding(q,choice='inspect',page='1',region='4')
            return finding(q,choice='withheld') if q['subjects']==['education'] else finding(q)
        r=finish(self.p,self.g,reply)
        self.assertEqual([len(v) for v in r['questions'].values()],[2,2])
        self.assertEqual(len([name for name in r['questions'] if name.startswith('inspect.')]),1)
        self.assertEqual(len(A.eligible(self.p,r)),1)
        self.assertEqual(r['coverage']['s0001']['a']['topics'],['culture'])

    def test_recover_governing_date_on_image_without_releasing_damaged_text(self):
        p=self.p
        p['images']['p1.image']=dict(page=1)
        p['atoms']['a']['refs'].append('p1.image')
        for a in self.a.values():
            a['visuals']=[dict(source='p1.image',legible=True,observation=p['spans']['p1.001'])]
            a['uncertain']=[F.warning('transcription',kind='extraction_defect',literal='2025-06-12',
                                      field='date',subjects=[])]
            D.field(a,'topic')['quote']='reading programme'
        p=C.X.prepare(p)
        def reply(q):
            if q['kind']=='scope':
                return finding(q,choice='text_only')
            if q['kind']=='topic':
                return finding(q,source='p1.image')
            a=q['readings'][0]
            self.assertEqual(q['damaged_sources'],['p1.001'])
            return finding(q,source='p1.image',quote=a['quote'] or p['spans']['p1.001'],value=a['value'])
        r=finish(p,self.g,reply)
        self.assertEqual(r['claims']['date']['source'],'p1.image')
        self.assertTrue(r['date_gate_passed'])
        self.assertEqual(A.eligible(p,r),[])

    def test_investigation_admission_rejected_before_submission(self):
        class API(T.API):
            check=staticmethod(L.running)
            def create_response(self,job,rid,body,mode):
                result,request=super().create_response(job,rid,body,mode)
                for key in ('reasoning','instructions','store','prompt_cache_options','text','max_output_tokens'):
                    result[key]=body[key]
                result['output'][0]['content'][0]['text']=L.encode(F.pair()['initial'])
                return result,request
        api=API()
        with closing(S.init(sqlite3.connect(':memory:'))) as db:
            db.execute("insert into docs values(?,?,?,'ready',null,null)",(1,C.digest(self.p),L.encode(self.p)))
            W.plan(db,W.models(),'standard')
            self.assertFalse(W.preview_proof(db,self.p)['accepted'])
            for stage in C.READS:
                W.dispatch(db,api,verify=lambda _:None,one=True,admit=lambda _:None)
                row=db.execute('select * from requests where stage=?',(stage,)).fetchone()
                self.assertEqual(V.receipt(db,self.p,row)[0],self.a[stage])
            before=W.spent(db)
            r=db.execute("select * from requests where state='queued'").fetchone()
            self.assertEqual(r['stage'],'adjudicate')
            def deny(cap):
                self.assertEqual(cap,before+W.reserve(r['model'],1000,r['output_limit'],'standard'))
                raise R.Pause('Out of credit')
            with self.assertRaisesRegex(R.Pause,'Out of credit'):
                W.dispatch(db,api,verify=lambda _:None,one=True,admit=deny)
            W.tick(db,api,retry=False,verify=lambda _:None)
            self.assertEqual(W.spent(db),before)
            self.assertEqual(len(api.remote),2)
            self.assertEqual([tuple(v) for v in db.execute(
                "select id,job from requests where state='queued'")],[(r['id'],None)])


    def test_missing_subject_needs_fresh_citation_and_separate_confirmation(self):
        for a in self.a.values():
            a['claims'].remove(D.field(a,'topic'))
            a['coverage'][0].update(status='incidental',topics=[])
        r=decide(self.p,self.g)
        self.assertEqual(r['state'],'held')
        self.assertFalse(r['label']['topics'])
        confirmation=r['questions'][r['pending_resolution'][0]][0]
        self.assertNotIn('reason',confirmation['readings'][0])
        bad=finish(self.p,deepcopy(self.g),lambda q:finding(q,choice='unresolved'))
        self.assertTrue(bad['blocked'])
        valid=finish(self.p,self.g)
        self.assertEqual(len(valid['investigation']['history']['s0001/field/topic']),2)
        self.assertTrue(A.eligible(self.p,valid))

    def test_unsupported_reporting_year_does_not_supply_or_replace_meeting_date(self):
        for a in self.a.values():
            a['claims'].append(dict(D.field(a,'date'),field='reporting',value='reporting:2021'))
        r=finish(self.p,self.g,lambda q:finding(q,choice='unresolved') if q['kind']=='locate' else finding(q))
        self.assertEqual(r['label']['dates'],{'meeting':'2025-06-12'})
        self.assertTrue(A.eligible(self.p,r))

