"""Synthetic sites and controlled responses only. No provider or historical labels."""
from copy import deepcopy
from unittest import TestCase

import ledger as L
from . import approval as A, contract as C, investigation as I, passage_proof as P, workflow as W
from . import test_document as D, test_document_boundary as DB, test_investigation as B
from . import test_passage_proof as T, test_precision as F


def source(text):
    return dict(DB.source(text),investigation_policy=I.POLICY)


def row(*args,**kwargs):
    return dict(T.row(*args,**kwargs),context_complete=True,standalone=True)


def direct(q):
    d=B.finding(q)
    if q['kind']=='topic':
        d.update(basis='direct',substance=d['quote'])
    return d


def reply(p,record,**changes):
    ranges=record['ranges']
    body=C.body(P.range_scope(p,ranges),'proof',{},W.models())
    answer={k:dict(dict(site=v['site'],literal=v['literal'],finding='verified',owned=True,
                    context_complete=True,observation='Synthetic complete printed range'),**changes)
            for k,v in ranges.items()}
    return C.decode(L.encode(answer),body['text']['format']['schema'],'proof',isolated=True)


class Ranges(TestCase):
    def split(self,text,quote):
        p=source(text)
        c=dict(source='p1.001',quote=quote,source_unit='a',section='s0001')
        locations={}
        targets=P.citation_parts(p,{'claim':c},locations=locations)
        self.assertTrue(targets['p1.001'])
        return p,{'claim':c},locations

    def test_literal_cross_part_and_private_release(self):
        for before,restriction,tail in [('No permission for','building work','without consent.'),
                                          ('אין היתר עבור','עבודות בנייה','ללא הסכמה.'),
                                          ('لا ترخيص','للبناء','دون موافقة.')]:
            p,c,loc=self.split('\n'.join([before,restriction,tail,'Unrelated closing.']),restriction)
            self.assertEqual(P.citation_parts(p,c)['p1.001'],['t1','t2','t3'])
            a={'proof.1':dict(t1=row('format_only'),t2=row(),t3=row(),t4=row())}
            proof=P.assess(p,a,set(),locations=loc)
            P.recover(p,proof,loc,{})
            self.assertEqual(proof['pending'],['range.t1'])
            self.assertEqual(P.missing_parts(p,c,proof),{'p1.001':['t1']})
            self.assertEqual(set(proof['context_only']),{'t2','t3'})
            self.assertEqual([v['part'] for v in P.passages(p,proof)],['t4'])
            request=proof['recovery']['range.t1']
            v,=request['ranges'].values()
            self.assertEqual(v['literal'],before+'\n')
            self.assertEqual(v['context'],before+'\n'+restriction+'\n'+tail)
            for change in [dict(owned=False),dict(context_complete=False),dict(literal=before),
                           dict(literal=''),dict(site='other'),dict(finding='uncertain',literal=''),{}]:
                result=P.assess(p,a,set(),locations=loc)
                P.recover(p,result,loc,{'range.t1':reply(p,request,**change)})
                self.assertEqual(bool(P.unverified(p,c,result)),bool(change))
                self.assertFalse(result.get('pending'))
                self.assertEqual(set(result['accepted']),{'t4'})
            result['recovery']['range.t1']['response']['r0']['literal']='changed'
            self.assertTrue(P.unverified(p,c,result))

    def test_wrapped_request_is_part_of_private_proof(self):
        text='Other business.\nAuthority asks the board\nto consider restricting\nnew permits.'
        p,c,loc=self.split(text,'new permits.')
        required=P.citation_parts(p,c)['p1.001']
        self.assertEqual(required,['t2','t3','t4'])
        answers={'proof.1':dict(t2=row('format_only'),t3=row(),t4=row())}
        with self.assertRaisesRegex(ValueError,'Unrecorded missing passage'):
            P.assess(p,answers,set(),locations=loc)
        def check(results):
            proof=P.assess(p,answers,set(),required=set(required),locations=loc)
            self.assertEqual(proof['history']['t1']['status'],'deferred')
            P.recover(p,proof,loc,results)
            return proof
        record=check({})['recovery']['range.t2']
        site,=record['ranges'].values()
        self.assertEqual(site['context'],text.split('\n',1)[1])
        for changes in [{},dict(context_complete=False),dict(literal='Authority orders the board\n')]:
            proof=check({'range.t2':reply(p,record,**changes)})
            self.assertEqual(bool(P.unverified(p,c,proof)),bool(changes))
            self.assertFalse(P.passages(p,proof))

    def test_changed_negation_spelling_and_units_are_not_ground_for_revote(self):
        for original,changed in [('Do not permit','Do permit'),('License','Licence'),
                                  ('Limit 210 kg','Limit 120 kg'),('Limit 210 kg','Limit 210 g'),
                                  ('Permit 31','Permit31')]:
            p,c,loc=self.split(original+'\nTransport only.',original)
            wrong=row('corrected',changed)
            a={'proof.1':dict(t1=wrong,t2=row()),'review.1':dict(t1=wrong)}
            proof=P.assess(p,a,set(),locations=loc)
            P.recover(p,proof,loc,{})
            self.assertEqual(proof['history']['t1']['status'],'rejected')
            self.assertFalse(proof['recovery'] or P.passages(p,proof))
            self.assertTrue(P.unverified(p,c,proof))

    def test_word_separator_defect_and_reflow_elsewhere(self):
        for word in ['Road31','רחוב31','شارع31']:
            text='\n'.join([word,'A','B','C','D','E','F','Subject to review','Work restricted.'])
            p,c,loc=self.split(text,'Work restricted.')
            self.assertEqual(len(p['passage_plan']['parts']),1)
            # F is the first line of the bound context. Reflow across it must stay blocked.
            crossed=dict(row('corrected'),replacement=[word[:-2]+' 31','A B C D E F',
                                                        'Subject to review','Work restricted.'])
            proof=P.assess(p,{'proof.1':dict(t1=crossed),'review.1':dict(t1=crossed)},set(),locations=loc)
            P.recover(p,proof,loc,{})
            self.assertTrue(P.unverified(p,c,proof))
            self.assertFalse(proof['recovery'] or P.passages(p,proof))
            changed=dict(crossed,replacement=[word[:-2]+' 31','A B C D E','F',
                                              'Subject to review','Work restricted.'])
            for a in [{'proof.1':dict(t1=changed),'review.1':dict(t1=changed)},
                      {'proof.1':dict(t1=row('format_only'))}]:
                proof=P.assess(p,a,set(),locations=loc)
                self.assertTrue(P.unverified(p,c,proof))
                P.recover(p,proof,loc,{})
                record=proof['recovery']['range.t1']
                site,=record['ranges'].values()
                self.assertEqual(site['literal'],'F\nSubject to review\nWork restricted.')
                resolved=P.assess(p,a,set(),locations=loc)
                P.recover(p,resolved,loc,{'range.t1':reply(p,record)})
                self.assertFalse(P.unverified(p,c,resolved) or P.passages(p,resolved))
                self.assertTrue(P.unverified(p,{'other':dict(c['claim'],quote=word)},resolved))
                self.assertFalse(resolved.get('pending'))

    def test_harmless_space_matches_locator_only_and_adjacent_owner_is_bound(self):
        p,c,loc=self.split('Unless   amended\nOriginal   wording.\nUnrelated.','Original wording.')
        self.assertEqual(loc['p1.001'][0]['literal'],'Original   wording.')
        a={'proof.1':dict(t1=row(),t2=row('format_only'),t3=row())}
        proof=P.assess(p,a,set(),locations=loc)
        P.recover(p,proof,loc,{})
        record=proof['recovery']['range.t2']
        for literal,missing in [('Original wording.',True),('Original   wording.',False)]:
            proof=P.assess(p,a,set(),locations=loc)
            P.recover(p,proof,loc,{'range.t2':reply(p,record,literal=literal)})
            self.assertEqual(bool(P.unverified(p,c,proof)),missing)
        self.assertFalse(P.citation_parts(p,{'c':dict(c['claim'],source_unit='elsewhere')})['p1.001'])
        p['spans']=dict(head='Unless amended',clause='Original wording.')
        p['atoms']['a']['refs']=['head','clause']
        self.assertEqual(P.citation_parts(p,{'c':dict(c['claim'],source='clause')})['clause'],['t1','t2'])

    def test_no_transfer_between_repeated_occurrences(self):
        p,c,loc=self.split('No fee for\nWater.\nExtra fee for\nWater.','No fee for')
        quote=dict(c['claim'],quote='Water.')
        self.assertEqual(P.citation_parts(p,{'c':quote}),{'p1.001':[]})
        p['spans']['p1.001']='No fee for\nWater.'
        p['atoms']['b']=dict(unit=1,refs=['other'])
        p['spans']['other']='Extra fee for\nWater.'
        p['sections']['s0001']['keys'].append('b')
        other=dict(quote,source='other',source_unit='b')
        loc={}
        P.citation_parts(p,{'c':quote,'d':other},locations=loc)
        a={'proof.1':dict(t1=row(),t2=row('format_only'),t3=row(),t4=row('format_only'))}
        proof=P.assess(p,a,set(),locations=loc)
        P.recover(p,proof,loc,{})
        left=reply(p,proof['recovery']['range.t2'])
        wrong=reply(p,proof['recovery']['range.t4'],site=left['r0']['site'])
        self.assertIn('_rejected',wrong)
        proof=P.assess(p,a,set(),locations=loc)
        P.recover(p,proof,loc,{'range.t2':left,'range.t4':wrong})
        self.assertFalse(P.unverified(p,{'c':quote},proof))
        self.assertTrue(P.unverified(p,{'c':other},proof))
        self.assertFalse(P.passages(p,proof))

    def test_table_must_keep_verified_header_and_complete_row(self):
        p,c,loc=self.split('Item\tAmount\nRates\t400\nWater\t900','Water')
        proof=P.assess(p,{'proof.1':{k:row(table=True) for k in ('t1','t2','t3')}},set(),locations=loc)
        self.assertEqual(P.passages(p,proof)[1]['text'],'Item\tAmount\nWater\t900')
        self.assertFalse(P.unverified(p,c,proof))
        for key in ['t1','t3']:
            a={'proof.1':{k:row(table=True) for k in ('t1','t2','t3')}}
            a['proof.1'][key]=row('format_only',table=True)
            proof=P.assess(p,a,set(),locations=loc)
            P.recover(p,proof,loc,{})
            self.assertTrue(P.unverified(p,c,proof))
            if key=='t1':
                self.assertFalse(P.passages(p,proof))
                self.assertEqual(proof['pending'],['range.t1'])
                record=proof['recovery']['range.t1']
                resolved=P.assess(p,a,set(),locations=loc)
                P.recover(p,resolved,loc,{'range.t1':reply(p,record)})
                self.assertFalse(P.passages(p,resolved) or P.unverified(p,c,resolved))
                self.assertEqual(resolved['context_only']['t3'],'Water\t900')
            else:
                record=proof['recovery']['range.t3']
                v,=record['ranges'].values()
                self.assertEqual(v['literal'],'Water\t900')
                self.assertEqual(P.range_request(p,record['ranges'])[0]['header'],'Item\tAmount\n')
        p,c,loc=self.split('Item\tAmount\nRates\t400\nWater\t','Water')
        proof=P.assess(p,{'proof.1':dict(t1=row(table=True),t2=row(table=True),
                                              t3=row('format_only',table=True))},set(),locations=loc)
        P.recover(p,proof,loc,{})
        self.assertFalse(proof['recovery'])
        self.assertTrue(P.unverified(p,c,proof))

    def test_standalone_and_citation_context_are_separate(self):
        p,c,loc=self.split('A self contained line.','contained')
        a={'proof.1':dict(t1=dict(row(),standalone=False))}
        proof=P.assess(p,a,set(),locations=loc)
        P.recover(p,proof,loc,{})
        self.assertFalse(P.unverified(p,c,proof) or P.passages(p,proof) or proof['recovery'])
        proof['accepted'].update(proof['context_only'])
        with self.assertRaises(ValueError):
            P.passages(p,proof)
        a['proof.1']['t1']=dict(row(),context_complete=False)
        proof=P.assess(p,a,set(),locations=loc)
        self.assertTrue(P.unverified(p,c,proof))
        self.assertFalse(P.passages(p,proof))

    def test_private_proof_is_specific_to_the_sealed_original(self):
        p,c,loc=self.split('Local reading programme.','reading programme')
        a={'proof.1':dict(t1=row('format_only'))}
        proof=P.assess(p,a,set(),locations=loc)
        P.recover(p,proof,loc,{})
        response=reply(p,proof['recovery']['range.t1'])
        verified=P.assess(p,a,set(),locations=loc)
        P.recover(p,verified,loc,{'range.t1':response})
        self.assertFalse(P.unverified(p,c,verified))
        other=dict(p,bound=dict(p['bound'],sha='0'*64))
        self.assertTrue(P.unverified(other,c,verified))
        with self.assertRaises(ValueError):
            P.passages(other,verified)


class Workflow(TestCase):
    def setUp(self):
        self.p=dict(F.packet(),investigation_policy=I.POLICY)
        self.g={'s0001':F.pair()}

    def decide(self,judgment=direct):
        for _ in range(8):
            r=C.resolve(self.p,self.g,preview=True)
            if not r['pending_resolution']:
                return r
            B.decide(self.p,self.g,judgment)
        self.fail('Unbounded judgment loop')

    def two(self):
        p,g=F.two_sections()
        p['atoms']['b']['refs'].insert(0,'p2')
        p['spans']['p2']=p['excerpts']['2']
        for a in g['s0002'].values():
            a['claims'][0].update(source='p2',quote='Second page',value='education')
            a['coverage'][0]['topics']=['education']
        self.p,self.g=dict(C.X.prepare(p),investigation_policy=I.POLICY),g
        def decide(q):
            if q['section']=='s0002':
                return dict(direct(q),source='p2',quote='Second page',value='education',substance='Second page')
            return direct(q)
        self.decide(decide)

    def test_recoverable_uncertainty_preserves_work_restart_and_approval_boundary(self):
        self.two()
        self.g['proof.1']=dict(proof=dict(t1=row('format_only')))
        r=C.resolve(self.p,self.g,preview=True)
        self.assertEqual(r['proof']['pending'],['proof.2','range.t1'])
        self.assertFalse(r['blocked'] or r['date_gate_passed'])
        self.assertEqual(r['gates']['investigation']['fields']['date'],'recovery_required')
        self.assertEqual(r['gates']['investigation']['fields']['topic/education'],'pending')
        self.assertEqual(r,C.resolve(self.p,deepcopy(self.g),preview=True))
        self.g['proof.2']=dict(proof=dict(t2=row()))
        next_result=C.resolve(self.p,self.g,preview=True)
        self.assertEqual(next_result['proof']['pending'],['range.t1'])
        self.assertEqual(next_result['gates']['investigation']['fields']['topic/education'],'verified')
        self.assertEqual(set(next_result['proof']['accepted']),{'t2'})
        with self.assertRaises(ValueError):
            A.eligible(self.p,next_result)
        record=next_result['proof']['recovery']['range.t1']
        # A separate registered subject is now proven. Only mandatory sites remain.
        self.assertLess(len(record['ranges']),len(r['proof']['recovery']['range.t1']['ranges']))
        self.assertEqual(next_result,C.resolve(self.p,deepcopy(self.g),preview=True))
        for change,status in [(dict(finding='uncertain',literal=''),'rejected'),
                              (dict(finding='unsupported',literal=''),'unsupported'),({},'verified')]:
            g=deepcopy(self.g)
            g['range.t1']=dict(proof=reply(self.p,record,**change))
            final=C.resolve(self.p,g)
            proof=final['proof']
            self.assertFalse(proof.get('pending') or final['pending_resolution'])
            self.assertEqual(proof['history']['t1']['citation_status'],status)
            self.assertEqual(proof['history']['t1']['status'],'needs_review')
            self.assertEqual(set(proof['accepted']),{'t2'})
            self.assertFalse(final['gates']['decision_extraction']['authorized'])
            if change:
                self.assertTrue(final['blocked'])
                with self.assertRaises(ValueError):
                    A.eligible(self.p,final)
            else:
                self.assertEqual(final['state'],'pending_approval')
                self.assertTrue(final['date_gate_passed'])
                self.assertEqual([s['part'] for s in A.eligible(self.p,final)],['t2'])
                proof['recovery']['range.t1']['response']['r0']['owned']=False
                with self.assertRaises(ValueError):
                    A.eligible(self.p,final)

    def test_optional_proof_does_not_trigger_paid_recovery_if_other_subject_survives(self):
        self.two()
        self.g.update({'proof.1':dict(proof=dict(t1=row())),'proof.2':dict(proof=dict(t2=row('format_only')))})
        r=C.resolve(self.p,self.g)
        self.assertFalse(r['proof']['recovery'])
        self.assertEqual(r['label']['topics'],['culture'])
        self.assertIn('education',r['withheld_topics'])
        self.assertTrue(A.eligible(self.p,r))

    def test_distinct_reader_site_already_scheduled_stays_available(self):
        p=self.p
        p['spans']['other']='Library events in summer.'
        p['atoms']['a']['refs'].append('other')
        p['excerpts']['1']+='\n'+'Unrelated context. '*120+'\n'+p['spans']['other']
        p['text_recovery']['original']=C.digest(p['excerpts'])
        p=self.p=C.X.prepare(P.plan(p))
        for a in self.g['s0001'].values():
            a['essential_topics']=['culture']
            D.field(a,'topic')['quote']='reading programme'
            a['claims'].append(dict(D.field(a,'topic'),source='other',quote='Library events'))
        self.decide(lambda q:dict(direct(q),source='other',quote='Library events',substance='Library events'))
        wrong=row('corrected','Library events in winter.')
        self.g['proof.3']=self.g['review.3']=dict(proof=dict(t3=wrong))
        pending=C.resolve(p,self.g,preview=True)
        self.assertFalse(pending['blocked'])
        self.assertEqual(pending['proof']['pending'],['proof.1'])
        self.g['proof.1']=dict(proof=dict(t1=row()))
        r=C.resolve(p,self.g,preview=True)
        self.assertEqual(r['pending_resolution'],['alternate.1'])
        B.decide(p,self.g,direct)
        final=C.resolve(p,self.g)
        self.assertEqual(final['claims']['topic/culture']['source'],'p1.001')
        self.assertEqual([v['part'] for v in A.eligible(p,final)],['t1'])

    def test_unperformed_omission_check_is_skipped_after_irreversible_loss(self):
        p,g=F.two_sections()
        p['atoms']['b']['refs'].insert(0,'p2')
        p['spans']['p2']=p['excerpts']['2']
        for a in g['s0002'].values():
            a['claims'][0].update(source='p2',quote='Second page',value='new.civic_sale')
            a['coverage'][0]['topics']=a['essential_topics']=['new.civic_sale']
        self.p,self.g=dict(C.X.prepare(p),investigation_policy=I.POLICY),g
        def answer(q):
            if q['kind']=='dependency':
                return B.finding(q,choice='immaterial',quote='Second page',source='p2',unit='b',value='')
            return direct(q)
        self.decide(answer)
        wrong=row('corrected',P.original(self.p,'t1').replace('2025','2026'))
        self.g.update({'proof.1':dict(proof=dict(t1=wrong)),'review.1':dict(proof=dict(t1=wrong))})
        r=C.resolve(self.p,self.g)
        self.assertTrue(r['blocked'])
        self.assertEqual(r['proof']['skipped'],['proof.2'])
        omissions=[v for v in r['resolution_issues'] if v['id'].endswith('/dependency')]
        self.assertEqual([v['outcome'] for v in omissions],['skipped'])

    def test_localized_damage_elsewhere_in_native_source_needs_private_original_check(self):
        text=self.p['excerpts']['1']
        self.p=source(text+'\nSeparate heading.\nWord31\nA\nB\nC\nD\nE\nF')
        for a in self.g['s0001'].values():
            a['uncertain']=[F.warning('transcription',kind='extraction_defect',literal='Word31',subjects=[])]
            D.field(a,'topic').update(quote='reading programme')
        def judge(q):
            if q['kind']=='field':
                return B.finding(q,value=q['readings'][0]['value'],quote=text)
            return direct(q)
        r=self.decide(judge)
        self.assertFalse(r['blocked'])
        self.assertEqual(r['proof']['pending'],['range.t1'])
        record=r['proof']['recovery']['range.t1']
        self.assertTrue(all('Word31' not in v['context'] for v in record['ranges'].values()))
        self.g['range.t1']=dict(proof=reply(self.p,record))
        r=C.resolve(self.p,self.g)
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(A.eligible(self.p,r),[])

    def test_warning_over_the_claim_or_unknown_location_cannot_be_ignored(self):
        for literal in ('reading programme','','Not on this page'):
            g=deepcopy(self.g)
            for a in g['s0001'].values():
                D.field(a,'topic')['quote']='reading programme'
                a['uncertain']=[F.warning('transcription',kind='extraction_defect',literal=literal)]
            review=I.Investigation(self.p,g)
            review.inventory()
            q=next(q for q in review.tasks if q['kind']=='topic')
            fault=[]
            self.assertIsNone(review.claim(q,direct(q),fault))
            self.assertEqual(fault[0][0],'extraction_damage')

    def test_unreadable_review_exhaustion_and_missing_reply(self):
        self.decide()
        self.g['proof.1']=dict(proof=dict(t1=row('incomplete')))
        self.assertEqual(C.resolve(self.p,self.g,preview=True)['proof']['pending'],['review.1'])
        self.g['review.1']=dict(proof=dict(t1=row('unreadable')))
        r=C.resolve(self.p,self.g,preview=True)
        self.assertEqual(r['proof']['pending'],['range.t1'])
        record=r['proof']['recovery']['range.t1']
        schema=P.range_request(self.p,record['ranges'])[3]
        self.g['range.t1']=dict(proof=C.decode('{}',schema,'proof',isolated=True))
        final=C.resolve(self.p,self.g)
        self.assertFalse(final['proof'].get('pending') or final['pending_resolution'])
        self.assertEqual(final['proof']['history']['t1']['citation_status'],'rejected')
        self.assertTrue(final['blocked'])
        self.g['range.t999']=self.g['range.t1']
        with self.assertRaises(ValueError):
            C.resolve(self.p,self.g)

    def test_unchanged_faithful_proof_requires_no_recovery_and_tampering_fails(self):
        self.decide()
        self.g['proof.1']=dict(proof=dict(t1=row()))
        r=C.resolve(self.p,self.g)
        self.assertFalse(r['proof']['recovery'])
        self.assertTrue(A.eligible(self.p,r))
        d=r['investigation']['history']['s0001/topic/culture'][-1]['answer']
        d['basis']='procedure_only'
        with self.assertRaisesRegex(ValueError,'substantive'):
            A.eligible(self.p,r)

    def test_selected_adjacent_site_still_needs_confirmation_and_both_pieces(self):
        from .test_feedback import Feedback
        fixture=Feedback()
        fixture.setUp()
        fixture.split()
        self.p=dict(fixture.p,investigation_policy=I.POLICY)
        self.g=fixture.g
        def choose(q):
            d=fixture.select(q)
            if q['kind']=='topic':
                d.update(basis='direct',substance='library services')
            return d
        r=self.decide(choose)
        self.assertEqual(len(r['investigation']['history']['s0001/topic/culture']),3)
        self.assertTrue({'t2','t3'}<=set(r['required_parts']))
        self.g['proof.1']=dict(proof={k:row() for k in r['required_parts']})
        final=C.resolve(self.p,self.g)
        self.assertEqual(final['state'],'pending_approval')
        self.assertFalse({'t2','t3'}&{v['part'] for v in A.eligible(self.p,final)})
        final['claims']['topic/culture']['supporting_rows']=[]
        with self.assertRaises(ValueError):
            A.eligible(self.p,final)

    def test_procedure_only_flag_requires_omission_anchor_and_its_own_proof(self):
        text='Committee minutes tabled.'
        p=self.p
        p['atoms']['a']['refs'].append('record')
        p['spans']['record']=text
        p['excerpts']['1']+='\n'+text
        p['text_recovery']['original']=C.digest(p['excerpts'])
        self.p=C.X.prepare(P.plan(p))
        for a in self.g['s0001'].values():
            F.add_topic(a,'social_services',quote=text,source='record')
            a['essential_topics']=['social_services']
        def judge(q):
            if 'social_services' not in q.get('subjects',[]):
                return direct(q)
            if q['kind']=='dependency':
                return B.finding(q,source='record',choice='immaterial',quote=text,value='',
                                 reason='Document function unchanged by omitting the procedural mention.')
            return dict(direct(q),source='record',quote=text,value='social_services',
                        basis='procedure_only',substance='')
        r=self.decide(judge)
        key='s0001/topic/social_services'
        first,second=r['investigation']['history'][key]
        self.assertEqual(first['failure']['code'],'semantic_disagreement')
        self.assertTrue(second['request'].startswith('impact.'))
        self.assertEqual(r['label']['topics'],['culture'])
        self.assertIn('t2',r['required_parts'])
        self.g['proof.1']=dict(proof=dict(t1=row(),t2=row('format_only')))
        pending=C.resolve(self.p,self.g,preview=True)
        self.assertEqual(pending['proof']['pending'],['range.t2'])
        self.assertFalse(pending['blocked'])
        record=pending['proof']['recovery']['range.t2']
        for ok in (False,True):
            self.g['range.t2']=dict(proof=reply(self.p,record,owned=ok))
            final=C.resolve(self.p,self.g)
            self.assertEqual(final['label']['topics'],['culture'])
            self.assertEqual(final['state']=='pending_approval',ok)
            if ok:
                self.assertEqual(A.eligible(self.p,final),[])  # Both parts remain private.
                self.assertEqual(final['withheld_topics'],['social_services'])
                self.assertFalse(final['proof']['accepted'].get('t2'))
            else:
                with self.assertRaises(ValueError):
                    A.eligible(self.p,final)

    def test_each_registered_subject_requires_explicit_direct_evidence(self):
        for topic in C.VOCAB:
            g=deepcopy(self.g)
            for a in g['s0001'].values():
                D.field(a,'topic')['value']=topic
                a['coverage'][0]['topics']=[topic]
            result=B.decide(self.p,g,lambda q:dict(direct(q),value=topic,basis='incidental',substance=''))
            self.assertFalse(result['label']['topics'] or result['pending_resolution'])
            self.assertTrue(result['blocked'])
        for judge in [B.finding,lambda q:dict(direct(q),substance='Uncited new work')]:
            r=B.decide(self.p,deepcopy(self.g),judge)
            self.assertTrue(r['blocked'])
            self.assertFalse(r['label']['topics'] or r['proof'].get('pending'))

    def test_restriction_and_conflicting_dates_are_never_treated_as_range_failures(self):
        base=self.p['excerpts']['1']
        notice='Indexing restricted.'
        self.p=source(base+' '+notice)
        g=deepcopy(self.g)
        g['s0001']['initial']['uncertain']=[F.warning('restriction',kind='caution',field='role',literal=notice)]
        r=B.decide(self.p,g,lambda q:B.finding(q,choice='restricted') if q['kind']=='scope' else direct(q))
        self.assertTrue(r['blocked'])
        self.assertFalse(r['proof']['recovery'] or r['proof'].get('pending'))
        other='Council meeting on 2025-06-13'
        self.p=source(base+' '+other)
        D.field(self.g['s0001']['independent'],'date').update(value='meeting:2025-06-13',quote=other)
        r=self.decide(lambda q:B.finding(q,choice='conflict') if q.get('field')=='date' else direct(q))
        self.assertFalse(r['date_gate_passed'] or r['proof']['recovery'] or r['proof'].get('pending'))
        with self.assertRaises(ValueError):
            A.eligible(self.p,r)
