"""Offline controls for the ordinary precision-first contract. No historical labels."""
from copy import deepcopy
from unittest import TestCase

from . import contract as C, precision as X, approval as A, workflow as W, document as D
from . import test_classification as B, test_document as F, test_passage_proof as P


def packet():
    p=B.packet()
    p['bound']['published']['file']='https://example.invalid/original.pdf'
    del p['excerpts']['2'],p['proof_images']['p2.image']
    p['coverage']['units']=1
    p['coverage']['ocr']=[]
    p['text_recovery']['original']=C.digest(p['excerpts'])
    return X.prepare(C.passage_proof.plan(p))


def pair():
    a=F.pair()
    for v in a.values():
        v.update(essential_topics=[])
        v['coverage'][0]['locator']=''
    return a


def warning(scope,**kw):
    w=dict(field='topic',kind='conflict',source='p1.001',scope=scope,pages=[],
           subjects=['culture'],literal='reading programme',reason='Conflicting individual totals')
    return dict(w,**kw)


def add_topic(v,t='transport',**kw):
    v['claims'].append(dict(F.field(v,'topic'),value=t,**kw))
    v['coverage'][0]['topics'].append(t)


def two_sections():
    p=B.packet()
    p['coverage']['units']=2
    p['atoms']['b']=dict(unit=2,refs=['p2.image'])
    p['images']['p2.image']=dict(page=2)
    p['sections']['s0002']=dict(p['sections']['s0001'],metadata=False,keys=['b'])
    a=pair()
    a['initial']['uncertain']=[warning('outside_section',kind='missing',pages=['2'])]
    b=pair()
    for v in b.values():
        for k in ('meeting_status','date_notes'):
            del v[k]
        v.update(signals=[],claims=[dict(F.field(v,'topic'),source='p2.image',quote='Library services')],
                 visuals=[dict(source='p2.image',legible=True,observation='Committee programme')])
        v['coverage'][0].update(unit='b',source='p2.image')
    return X.prepare(p),dict(s0001=a,s0002=b)


class Precision(TestCase):
    def setUp(self):
        self.p=packet()
        self.a=pair()

    def review(self):
        return B.review(self.p,self.a,proof={'proof.1':P.answers(self.p)['proof.1']})

    def test_full_and_missing_fields(self):
        r=self.review()
        self.assertEqual(r['topic_coverage'],'reviewed')
        self.assertEqual(r['withheld_topics'],[])
        self.assertEqual(len(A.eligible(self.p,r)),1)
        for field in ('issuer','purpose','relationship','date','title','role','subtype','publisher'):
            with self.subTest(field=field):
                self.a=pair()
                for v in self.a.values():
                    v['claims'].remove(F.field(v,field))
                self.assertTrue(B.review(self.p,self.a)['blocked'])

    def test_exclude_single_sided_and_unbound_without_a_judgment(self):
        add_topic(self.a['initial'])
        for v in self.a.values():
            add_topic(v,'education',quote='Not in the source')
        r=self.review()
        self.assertEqual(r['withheld_topics'],['education','transport'])
        self.assertEqual(r['label']['topics'],['culture'])
        self.assertFalse(r['disputed'] or r['questions'])
        self.assertEqual(r['topic_coverage'],'partial')
        self.assertEqual(len(A.eligible(self.p,r)),1)
        self.a['independent']['essential_topics']=['education']
        self.assertTrue(B.review(self.p,self.a)['blocked'])

    def test_no_registration_no_approval(self):
        self.a['independent']['claims'].remove(F.field(self.a['independent'],'topic'))
        self.a['independent']['coverage'][0].update(status='incidental',topics=[])
        r=B.review(self.p,self.a)
        self.assertEqual(r['withheld_topics'],['culture'])
        self.assertTrue(r['blocked'])
        self.assertFalse(r['pending_resolution'] or r['proof'].get('pending'))

    def test_blank_publisher_never_supplies_issuer(self):
        for v in self.a.values():
            F.field(v,'publisher').update(source='publisher')
        self.a['initial']['uncertain']=[warning('classification',field='publisher',kind='missing',subjects=[])]
        r=self.review()
        self.assertEqual(len(r['observations']),1)
        self.assertEqual(len(A.eligible(self.p,r)),1)
        for v in self.a.values():
            F.field(v,'issuer').update(source='publisher')
        self.assertTrue(B.review(self.p,self.a)['blocked'])

    def test_separate_signature_not_governing(self):
        for v in self.a.values():
            v['date_notes']=[dict(role='signature',source='p1.001',value='',quote='Example Borough')]
            v['uncertain']=[warning('classification',kind='missing',field='date',subjects=[])]
        r=self.review()
        self.assertEqual(r['meeting_date'],'2025-06-12')
        self.assertTrue(all(n['action_date'] is None for n in r['date_notes']))
        self.assertEqual(len(A.eligible(self.p,r)),1)

    def test_detail_preserved_only_with_bound_impact(self):
        for v in self.a.values():
            v['uncertain']=[warning('detail')]
        r=self.review()
        self.assertEqual(len(A.eligible(self.p,r)),1)
        self.assertEqual(len(r['observations']),2)
        self.assertFalse(r['disputed'])
        self.a['independent']['uncertain']=[]
        r=B.review(self.p,self.a)
        self.assertEqual([x['outcome'] for x in r['resolution_issues']],['requires_adjudication'])
        a=B.judgment(self.p,self.a,initial_0=dict(choice='decision_only',reason='p1.001 [[reading programme]]'))
        self.assertTrue(B.review(self.p,a)['blocked'])
        for scope in ('restriction','unknown','unreadable'):
            self.a['initial']['uncertain']=[warning(scope)]
            self.assertTrue(B.review(self.p,self.a)['blocked'])

    def test_financial_details_and_absent_annex(self):
        text='Example Borough Council meeting 2025-06-12. Budget report totals 50 and 55. See Annex B.'
        self.p['spans']['p1.001']=self.p['excerpts']['1']=text
        self.p['text_recovery']['original']=C.digest(self.p['excerpts'])
        self.p=C.passage_proof.plan(self.p)
        for v in self.a.values():
            F.field(v,'date')['quote']=text
            F.field(v,'purpose')['value']='Budget review'
            F.field(v,'topic').update(value='finance.budget',quote='Budget report')
            v['coverage'][0]['topics']=['finance.budget']
            v['uncertain']=[warning('detail',subjects=['finance.budget'],literal='totals 50 and 55'),
                warning('missing_annex',subjects=['finance.budget'],literal='Annex B',kind='missing',
                        reason='Annex absent from original')]
        r=self.review()
        self.assertEqual(len(A.eligible(self.p,r)),1)
        self.assertEqual(len(r['observations']),4)
        self.assertEqual(r['label']['topics'],['finance.budget'])
        self.a['initial']['uncertain'][-1]['literal']='Annex X'
        self.assertTrue(B.review(self.p,self.a)['blocked'])

    def test_optional_warning_excludes_subject_even_when_readers_agree(self):
        for v in self.a.values():
            add_topic(v,'education')
        self.a['initial']['uncertain']=[warning('optional_topic',subjects=['education'])]
        r=self.review()
        self.assertEqual(r['withheld_topics'],['education'])
        self.assertEqual(len(A.eligible(self.p,r)),1)
        self.a['initial']['uncertain'][0]['field']='purpose'
        self.assertTrue(B.review(self.p,self.a)['blocked'])

    def test_external_pages_need_two_complete_readings(self):
        p,g=two_sections()
        import json
        body=C.body(p,'independent',{},W.models())
        payload=json.loads(body['input'][0]['content'][0]['text'])
        self.assertEqual(payload['page_assignments'],{'s0001':[1],'s0002':[2]})
        self.assertEqual(payload['section'],'s0001')
        r=C.resolve(p,dict(g,**{'proof.1':dict(proof=P.answers(p)['proof.1'])}),preview=True)
        self.assertEqual(len(A.eligible(p,r)),1)
        self.assertEqual(len(r['resolution_issues'][0]['checked']['b']['readings']),2)
        for pages in ([],['1'],['2','3'],['999'],['p2']):
            h=deepcopy(g)
            h['s0001']['initial']['uncertain'][0]['pages']=pages
            self.assertTrue(C.resolve(p,h,preview=True)['blocked'])
        for mode in ('missing','unreadable','unresolved','conflict'):
            h=deepcopy(g)
            other=h['s0002']['independent']
            if mode=='missing':
                del h['s0002']['independent']
            elif mode=='unreadable':
                other['visuals'][0]['legible']=False
            elif mode=='unresolved':
                other['coverage'][0].update(status='unresolved')
            else:
                other['uncertain']=[warning('unknown',source='p2.image')]
            self.assertTrue(C.resolve(p,h,preview=True)['blocked'],mode)

    def test_shared_image_is_not_a_unit_locator(self):
        p=self.p
        p['images']['p1.image']=dict(page=1)
        p['atoms']['b']=dict(unit=1,refs=['row2'])
        p['spans']['row2']='Public health clinic'
        p['sections']['s0001']['keys'].insert(0,'b')
        # Native item order differs from print. The view is sent exactly once.
        del p['profile']
        p=X.prepare(D.organize(p,shared_views=True))
        self.assertTrue(X.complete(p))
        body=C.body(p,'initial',{},W.models())
        self.assertEqual(sum(x['type']=='input_image' for x in body['input'][0]['content']),1)
        for v in self.a.values():
            v['visuals']=[dict(source='p1.image',legible=True,observation='Two distinct items')]
            F.field(v,'topic').update(source='p1.image',quote='reading programme')
            v['coverage'][0].update(source='p1.image',locator='reading programme')
            v['claims'].append(dict(F.field(v,'topic'),value='health',quote='Public health clinic'))
            v['coverage'].append(dict(unit='b',source='p1.image',status='topic',topics=['health'],
                                      locator='Public health clinic',reason='Separate row'))
        self.p=p
        r=self.review()
        self.assertEqual(r['label']['topics'],['culture','health'])
        self.assertEqual(len(A.eligible(p,r)),1)
        for v in self.a.values():
            v['claims'][-1]['quote']='reading programme'
        r=self.review()
        self.assertEqual(r['withheld_topics'],['health'])
        self.assertEqual(r['coverage']['s0001']['b']['status'],'reviewed_partial')
        self.assertEqual(len(A.eligible(p,r)),1)
        self.a['initial']['coverage'][1]['locator']='reading programme'
        self.assertTrue(B.review(p,self.a)['blocked'])

    def test_unread_page_is_not_optional(self):
        self.p['coverage']['units']=2
        self.assertTrue(B.review(self.p,self.a)['blocked'])

    def test_essential_claim_cannot_borrow_another_sections_topic(self):
        p,g=two_sections()
        v=g['s0002']['independent']
        v['essential_topics']=['culture']
        v['claims'].clear()
        v['coverage'][0].update(status='incidental',topics=[])
        r=C.resolve(p,g,preview=True)
        self.assertIn('culture',r['label']['topics'])
        self.assertTrue(r['blocked'])
        self.assertIn('s0002/essential/topic/culture',[v['id'] for v in r['resolution_issues']])

    def test_wrong_page_and_wrong_municipality(self):
        p,g=two_sections()
        p['images']['p2.image']['page']=1
        self.assertTrue(C.resolve(p,g,preview=True)['blocked'])
        p['images']['p2.image']['page']=2
        for city in ('Haifa','Ashdod'):
            p['bound']['city']=city
            p['bound']['published']={'municipality':city,'file':'https://example.invalid/source'}
            self.assertTrue(C.resolve(p,g,preview=True)['blocked'])

    def test_incompatible_warning_does_not_clear_by_page_presence(self):
        p,g=two_sections()
        for stage in C.READS:
            g['s0002'][stage]['uncertain']=[warning('restriction',source='p2.image')]
        r=C.resolve(p,g,preview=True)
        self.assertTrue(r['blocked'])
        self.assertEqual(r['resolution_issues'][0]['outcome'],'blocked')

    def test_no_adjudication_or_proof_for_a_proposal(self):
        for v in self.a.values():
            add_topic(v,'new.library')
        r=self.review()
        self.assertEqual(r['excluded_proposals'],['new.library'])
        self.assertFalse(r['questions'] or r['disputed'])
        self.assertEqual(r['label']['topics'],['culture'])
        self.assertEqual(len(A.eligible(self.p,r)),1)

    def test_image_only_against_defective_extraction(self):
        p,g=two_sections()
        p['atoms']['b']['refs'].insert(0,'r2')
        p['spans']['r2']=p['excerpts']['2']
        p=X.prepare(p)
        for v in g['s0002'].values():
            v['uncertain']=[warning('transcription',source='r2',kind='extraction_defect',literal='Second page')]
        g['s0001']['initial']['uncertain']=[]
        r=C.resolve(p,dict(g,**{'proof.1':dict(proof=P.answers(p)['proof.1'])}),preview=True)
        self.assertEqual(r['required_parts'],['t1'])
        self.assertEqual([v['page'] for v in A.eligible(p,r)],[1])
        self.assertEqual(r['page_states']['2'],'original_only')

    def test_visual_discrepancy_requires_original_impact_verdict(self):
        p,g=two_sections()
        g['s0001']['initial']['uncertain']=[]
        g['s0002']['initial']['uncertain']=[warning('detail',source='p2.image',literal='Library services')]
        sid='s0002'
        result=C.resolve(p,g,preview=True)
        self.assertEqual(result['resolution_issues'][0]['outcome'],'requires_adjudication')
        question=C.body(p,'adjudicate',g[sid],W.models(),sid)
        for reason,ok in [('p2.image [[Library services]]',True),('p2.image [[Other source]]',False)]:
            verdict=dict(initial_0=dict(choice='observation',reason=reason))
            g[sid]['adjudicate']=C.bind_judge(p,sid,question,verdict)
            r=C.resolve(p,g,preview=True)
            self.assertEqual(not r['blocked'],ok)

    def test_corrected_optional_citation_is_never_a_verified_topic(self):
        p,g=two_sections()
        p['images'].clear()
        p['atoms']['b']['refs']=['r2']
        p['spans']['r2']=p['excerpts']['2']='Library accounting and budget figures'
        p['text_recovery']['original']=C.digest(p['excerpts'])
        p=X.prepare(C.passage_proof.plan(p))
        g['s0001']['initial']['uncertain']=[]
        for v in g['s0002'].values():
            v.update(visuals=[])
            v['coverage'][0].update(source='r2',topics=['finance.budget'])
            v['claims'][0].update(value='finance.budget',source='r2',quote='budget figures')
        first=P.answers(p)
        self.assertEqual(C.resolve(p,g,preview=True)['required_parts'],['t1','t2'])
        for sid in ('proof.2','review.2'):
            first[sid]=dict(t2=P.row('corrected','Library accounting and visitor figures'))
        r=C.resolve(p,dict(g,**{s:dict(proof=v) for s,v in first.items()}),preview=True)
        self.assertEqual(r['withheld_topics'],['finance.budget'])
        self.assertEqual(r['label']['topics'],['culture'])
        historical=A.eligible(p,r,already_stored=True)
        self.assertNotIn('budget figures',str(historical))
        self.assertIn('visitor figures',str(historical))
        with self.assertRaisesRegex(ValueError,'Uncorroborated transcription'):
            A.eligible(p,r)
        g['s0002']['initial']['essential_topics']=['finance.budget']
        r=C.resolve(p,dict(g,**{s:dict(proof=v) for s,v in first.items()}),preview=True)
        self.assertTrue(r['blocked'])
