"""Synthetic evidence only. All model actions are controlled response fixtures."""
from copy import deepcopy
from contextlib import closing
import sqlite3
from unittest import TestCase
from unittest.mock import patch
import json

import ledger as L
from . import approval as A, contract as C, feedback as F, investigation as I, passage_proof as P, workflow as W
from . import test_document as D, test_document_boundary as DB, test_investigation as B
from . import store as S, test_precision as T
from . import test_passage_proof as proof


class Feedback(TestCase):
    def setUp(self):
        self.p=DB.current(T.packet())
        self.a=T.pair()
        self.g=dict(s0001=self.a)
        self.key='s0001/topic/culture'
        for a in self.a.values():
            D.field(a,'topic')['quote']='reading programme'

    def finish(self,reply=B.finding,**args):
        return B.finish(self.p,self.g,reply,**args)

    def held(self,r):
        self.assertEqual(r['state'],'held')
        self.assertFalse(r['gates']['investigation']['eligible'])
        with self.assertRaises(ValueError):
            A.eligible(self.p,r)

    def test_exact_feedback_preserves_siblings_and_binding(self):
        for a in self.a.values():
            T.add_topic(a,'education',quote='library')
        before=deepcopy(self.g)
        def first(q):
            if q['subjects']==['education']:
                return B.finding(q,value='education',quote='library')
            return B.finding(q,quote='Reading program')
        r=B.decide(self.p,self.g,first)
        self.assertEqual(len(r['pending_resolution']),1)
        sid,=r['pending_resolution']
        self.assertTrue(sid.startswith('repair.'))
        q,=r['questions'][sid]
        feedback=q['feedback']
        self.assertEqual(feedback['code'],'citation_location')
        self.assertEqual(feedback['reader_index'][0]['literal'],'reading programme')
        self.assertEqual(q['id'],self.key)
        self.assertFalse(r['proof'].get('pending'))
        self.assertEqual(r,C.resolve(self.p,deepcopy(self.g),preview=True))
        with patch.object(W,'queue') as queue:
            W.advance_fields(None,self.p,self.g,set(),[])
        self.assertEqual(queue.call_args.args[2:],(sid,'adjudicate',[q]))
        body=I.body(self.p,[q],W.models())
        self.assertEqual(json.loads(body['input'][0]['content'][0]['text'])['investigation']['q0'],q)
        r=self.finish()
        self.assertTrue(A.eligible(self.p,r))
        self.assertEqual(self.g['s0001'],before['s0001'])
        self.assertEqual(len(r['investigation']['history']['s0001/topic/education']),1)
        self.assertEqual(len(r['investigation']['history'][self.key]),2)
        self.assertEqual(r['claims']['topic/culture']['quote'],'reading programme')
        self.g['investigate.1']['adjudicate']['q0']['quote']='changed'
        with self.assertRaises(ValueError):
            C.resolve(self.p,self.g)

    def test_no_revote_or_resubmission_after_terminal_findings(self):
        for choice,code in [('conflict','source_conflict'),('missing','missing_evidence'),
                            ('damaged','extraction_damage'),('withheld','semantic_disagreement')]:
            with self.subTest(choice=choice):
                r=B.finish(self.p,deepcopy(self.g),lambda q:B.finding(q,choice=choice))
                self.held(r)
                only,=r['investigation']['history'][self.key]
                self.assertEqual(only['failure']['code'],code)
                self.assertFalse(only['failure']['actions'])
        r=self.finish(lambda q:B.finding(q,quote='Reading   program' if 'feedback' in q else 'Reading program'))
        self.held(r)
        first,last=r['investigation']['history'][self.key]
        self.assertTrue(first['failure']['actions'])
        self.assertFalse(last['failure']['actions'])

    def test_invalid_response_is_operational_failure(self):
        r=self.finish(lambda q:{'choice':'supported'})
        self.held(r)
        entry,=r['investigation']['history'][self.key]
        self.assertIsNone(entry['answer'])
        self.assertEqual(entry['failure']['code'],'operational_failure')
        self.assertTrue(any(i.get('submitted') for i in r['resolution_issues']))

    def test_structural_repair_cannot_change_the_assigned_topic(self):
        for a in self.a.values():
            T.add_topic(a,'education',quote='library')
        def mixed(q):
            if q['subjects']==['education']:
                return B.finding(q,choice='withheld',value='education',supports=False)
            return B.finding(q,value='education',quote='library' if 'feedback' in q else 'bad site')
        r=self.finish(mixed)
        self.held(r)
        self.assertFalse(r['label']['topics'])
        self.assertEqual(r['investigation']['history'][self.key][-1]['failure']['code'],'semantic_disagreement')

    def test_search_looks_on_current_page_and_supplies_structural_context(self):
        def reply(q):
            if 'inspection' in q:
                site,=q['inspection']['locations']
                self.assertIn('Council meeting',site['before'])
                self.assertEqual(site['literal'],'reading programme')
                return B.finding(q)
            if 'feedback' in q:
                return B.finding(q,choice='inspect',query='reading programme')
            return B.finding(q,quote='bad text')
        r=self.finish(reply)
        self.assertTrue(A.eligible(self.p,r))
        self.assertEqual(len(r['investigation']['history'][self.key]),3)
        site,=F.locations(DB.source('Branch\tHours\nSouth\t12\nNorth\t10'),'North')
        self.assertEqual(site['headers'],{'t1':'Branch\tHours\n'})

    def test_repeated_image_text_cannot_be_moved_to_another_occurrence(self):
        p=self.p
        p['atoms']['a']['refs']+=['other','p1.image']
        p['spans']['other']='Another reading programme.'
        p['images']['p1.image']=dict(page=1)
        p['excerpts']['1']+='\n'+p['spans']['other']
        p['text_recovery']['original']=C.digest(p['excerpts'])
        self.p=C.X.prepare(P.plan(p))
        for a in self.a.values():
            a['visuals']=[dict(source='p1.image',legible=True,observation='Reading programmes')]
            D.field(a,'topic').update(source='p1.image')
        r=self.finish(lambda q:B.finding(q,source='other' if 'feedback' in q else 'p1.image'))
        self.held(r)
        first,last=r['investigation']['history'][self.key]
        self.assertEqual(first['failure']['code'],'ambiguous_ownership')
        self.assertEqual(len(first['failure']['locations']),2)
        self.assertIn('relocated',last['failure']['reason'])

    def test_missing_date_lookup_can_request_new_view_then_requires_confirmation(self):
        for a in self.a.values():
            a['claims'].remove(D.field(a,'date'))
            a['meeting_status']='uncertain'
        def lookup(q):
            if q['kind']=='locate':
                self.assertNotIn('readings',q)
                if 'inspection' not in q:
                    return B.finding(q,choice='inspect',page='1',region='2')
            return B.finding(q)
        r=self.finish(lookup)
        self.assertTrue(A.eligible(self.p,r))
        entries=r['investigation']['history']['s0001/field/date']
        self.assertEqual(len(entries),3)
        self.assertEqual(entries[0]['inspection']['region'],2)
        self.assertTrue(entries[2]['request'].startswith('verify.'))

    def test_overlap_is_local_and_needs_two_identical_independent_sites(self):
        for a in self.a.values():
            D.field(a,'topic')['quote']='The library will host'
        d=B.finding(dict(kind='field'),quote='will host a reading programme')
        p=self.p
        r=B.finish(p,deepcopy(self.g),lambda q:d)
        self.assertTrue(A.eligible(p,r))
        self.assertEqual(r['claims']['topic/culture']['overlap']['literal'],'will host')
        self.assertEqual(r['claims']['topic/culture']['quote'],d['quote'])
        self.assertEqual(len(r['investigation']['history'][self.key]),1)
        for text in ['host a reading programme','will host another programme']:
            self.held(B.finish(p,deepcopy(self.g),lambda q:dict(d,quote=text)))
        for sep in ('\n','\t','; '):
            p=DB.source(self.p['spans']['p1.001'].replace('will host','will'+sep+'host'))
            self.assertFalse(F.overlap(p,dict(kind='topic'),d,
                [dict(D.field(a,'topic'),admissible=True,stage=s) for s,a in self.a.items()]))
        D.field(self.a['initial'],'topic')['quote']='The library'
        self.held(self.finish(lambda q:d))

    def split(self):
        p=self.p
        first='The agenda would restrict access to'
        last='library services pending the review.'
        p['spans'].update(left=first,right=last)
        p['atoms']['a']['refs']+=['left','right','p1.image']
        p['images']['p1.image']=dict(page=1)
        p['excerpts']['1']+='\n'+first+'\n'+last+'\nAnother section.'
        p['atoms']['b']=dict(unit=1,refs=['other','p1.image'])
        p['spans']['other']='Another section.'
        p['sections']['s0001']['keys'].append('b')
        p['text_recovery']['original']=C.digest(p['excerpts'])
        self.p=C.X.prepare(P.plan(p))
        for a in self.a.values():
            a['essential_topics']=['culture']
            a['visuals']=[dict(source='p1.image',legible=True,observation='Library access')]
            a['coverage'].append(dict(unit='b',status='incidental',topics=[],locator='',source='other',
                                      reason='Separate heading'))
            D.field(a,'topic').update(source='p1.image',quote='restrict access to library services')

    def select(self,q):
        if q['kind']=='dependency':
            return B.finding(q,choice='unresolved')
        if q.get('confirmation'):
            self.assertFalse({'feedback','readings','inspection'}&q.keys())
            piece=q['confirmation']['pieces'][0]
            return B.finding(q,source=piece['source'],quote=piece['quote'])
        if q.get('feedback'):
            site,=q['feedback']['candidates']
            self.assertEqual(q['feedback']['code'],'missing_context')
            self.assertEqual([v['source'] for v in site['pieces']],['left','right'])
            return B.finding(q,choice='select',source=site['id'],quote=site['pieces'][0]['quote'])
        return B.finding(q,source='right',quote='library services')

    def test_split_site_needs_new_selection_confirmation_and_each_piece(self):
        self.split()
        for changed in ('confirmation','selection','proof',None):
            def reply(q):
                answer=self.select(q)
                if changed=='confirmation' and 'confirmation' in q:
                    answer.update(quote='restrict access')
                if changed=='selection' and q.get('feedback'):
                    answer.update(source='foreign')
                return answer
            r=B.finish(self.p,deepcopy(self.g),reply,bad=['t3'] if changed=='proof' else [])
            if changed:
                self.held(r)
                continue
            self.assertTrue(A.eligible(self.p,r))
            claim=r['claims']['topic/culture']
            self.assertEqual(claim['source'],'left')
            self.assertEqual(claim['supporting_rows'][0]['source'],'right')
            self.assertTrue({'t2','t3'}<=set(r['required_parts']))
            self.assertEqual(len(r['investigation']['history'][self.key]),3)
            self.assertEqual(len([i for i in r['resolution_issues'] if i['outcome']=='rejected']),2)
            claim['supporting_rows']=[]
            with self.assertRaises(ValueError):
                A.eligible(self.p,r)

    def test_impossible_direct_repair_stays_unavailable_after_inspection(self):
        self.split()
        r=B.decide(self.p,self.g,self.select)
        for inspected in (False,True):
            group=r['questions'][r['pending_resolution'][0]]
            q,=group
            body=I.body(self.p,group,W.models())
            choices=body['text']['format']['schema']['properties']['q0']['properties']['choice']['enum']
            self.assertNotIn('correct_citation',q['feedback']['actions'])
            self.assertNotIn('supported',choices)
            self.assertIn('select',choices)
            self.assertEqual('inspect' in choices,not inspected)
            if not inspected:
                r=B.decide(self.p,self.g,lambda q:B.finding(q,choice='inspect',page='1',region='5'))
        self.assertTrue(A.eligible(self.p,self.finish(self.select)))

    def test_image_with_repeated_quotation_has_no_unique_direct_fragment(self):
        p=self.p
        p['images']['p1.image']=dict(page=1)
        p['excerpts']['1']+=' Another reading programme.'
        r=dict(source='p1.image',admissible=True,units=['a'],quote='reading programme')
        self.assertFalse(F.direct_possible(p,[r]))
        self.assertTrue(F.direct_possible(p,[r,dict(r,quote='Another reading programme')]))
        self.assertTrue(F.direct_possible(p,[dict(r,quote='An image with no index match')]))

    def test_no_link_through_unknown_gap_or_different_owner(self):
        self.split()
        self.p['excerpts']['1']=self.p['excerpts']['1'].replace('to\nlibrary','to\nunless\nlibrary')
        self.p['text_recovery']['original']=C.digest(self.p['excerpts'])
        self.p=P.plan(self.p)
        r=B.decide(self.p,self.g,self.select)
        q,=r['questions'][r['pending_resolution'][0]]
        self.assertFalse(q['feedback']['candidates'])
        self.held(self.finish(lambda q:B.finding(q,unit='b',source='other',quote='Another section')))

    def test_dependency_is_a_separate_question_and_cannot_create_a_subject(self):
        for a in self.a.values():
            a['essential_topics']=['education']
            T.add_topic(a,'education',quote='library')
        def reply(q):
            if q['kind']=='dependency':
                self.assertEqual(q['dependency']['flagged_by'],list(C.READS))
                return B.finding(q,choice='immaterial',value='',quote='library',
                                 reason='A library event does not identify the document as an education report.')
            if q['subjects']==['education']:
                return B.finding(q,choice='withheld',value='education',supports=False)
            return B.finding(q)
        r=B.finish(self.p,deepcopy(self.g),reply)
        self.assertTrue(A.eligible(self.p,r))
        self.assertEqual(r['label']['topics'],['culture'])
        self.assertEqual(r['withheld_topics'],['education'])
        self.assertEqual(r['topic_coverage'],'partial')
        self.assertEqual(len(r['investigation']['history']['s0001/topic/education']),2)
        self.held(B.finish(self.p,deepcopy(self.g),lambda q:dict(reply(q),quote='missing')
                          if q['kind']=='dependency' else reply(q)))
        self.held(B.finish(self.p,deepcopy(self.g),lambda q:dict(reply(q),choice='conflict')
                          if q['subjects']==['education'] else reply(q)))
        self.held(B.finish(self.p,deepcopy(self.g),reply,bad=['t1']))

    def test_essential_missing_or_unknown_triggers_impact_and_never_supplies_minimum(self):
        for t in ('education','new.unsupported'):
            for a in self.a.values():
                a['essential_topics']=[t]
            def omit(q):
                if q['kind']=='dependency':
                    return B.finding(q,choice='immaterial',value='')
                return B.finding(q)
            r=B.finish(self.p,deepcopy(self.g),omit)
            self.assertTrue(A.eligible(self.p,r))
            self.assertEqual(r['label']['topics'],['culture'])
            self.assertEqual(r['topic_coverage'],'partial')
            self.assertIn('s0001/topic/'+t,r['investigation']['history'])
            self.held(B.finish(self.p,deepcopy(self.g),lambda q:B.finding(q,choice='unresolved')))

    def test_flag_without_a_citation_can_locate_only_a_registered_subject_with_a_second_check(self):
        for a in self.a.values():
            a['essential_topics']=['culture']
            a['claims'].remove(D.field(a,'topic'))
            a['coverage'][0].update(status='incidental',topics=[])
        for wrong in (True,False):
            def lookup(q):
                if q.get('lookup'):
                    self.assertNotIn('dependency',q)
                    return B.finding(q,quote='library' if wrong else 'reading programme')
                self.assertTrue(q['locatable'])
                return B.finding(q)
            r=B.finish(self.p,deepcopy(self.g),lookup)
            if wrong:
                self.held(r)
            else:
                self.assertTrue(A.eligible(self.p,r))
                self.assertEqual(len(r['investigation']['history'][self.key]),2)

    def test_no_inference_from_an_unverified_or_contradictory_date(self):
        line='Another meeting on 2025-06-14.'
        p=DB.source(self.p['excerpts']['1']+'\n'+line)
        D.field(self.a['independent'],'date').update(quote=line,value='meeting:2025-06-14')
        for choice in ('unresolved','conflict'):
            r=B.finish(p,deepcopy(self.g),lambda q:B.finding(q,choice=choice)
                       if q['field']=='date' else B.finding(q))
            self.assertFalse(r['date_gate_passed'] or r['proof']['accepted'])
            self.assertEqual(r['state'],'held')
            self.assertEqual(len(r['investigation']['history']['s0001/field/date']),1)

    def test_mandatory_source_and_irreversible_conflict(self):
        for change in [dict(proof_images={}),dict(excerpts={}),dict(defects=['unreadable'])]:
            with self.assertRaisesRegex(ValueError,'Mandatory original evidence unavailable'):
                C.resolve(dict(self.p,**change),self.g)
        for a in self.a.values():
            a['uncertain']=[T.warning('classification',field='date',kind='conflict',
                                       literal='Council meeting on 2025-06-12')]
        r=self.finish(lambda q:B.finding(q,choice='conflict') if q['kind']=='scope' else B.finding(q))
        self.held(r)
        self.assertFalse(r['proof']['accepted'] or r['pending_resolution'])

    def test_lost_proof_reopens_only_a_distinct_independently_cited_site(self):
        p=self.p
        p['spans']['other']='Library events in the summer.'
        p['atoms']['a']['refs'].append('other')
        p['excerpts']['1']+='\n'+p['spans']['other']
        p['text_recovery']['original']=C.digest(p['excerpts'])
        self.p=p=C.X.prepare(P.plan(p))
        for a in self.a.values():
            a['essential_topics']=['culture']
            a['claims'].append(dict(D.field(a,'topic'),source='other',quote='Library events'))
        original=B.decide(p,self.g,lambda q:B.finding(q,source='other',quote='Library events'))
        self.g['proof.1']=dict(proof={'t1':proof.row(),'t2':proof.row('format_only')})
        r=C.resolve(p,self.g,preview=True)
        self.assertEqual(r['pending_resolution'],['alternate.1'])
        self.assertEqual(r['required_parts'],original['required_parts'])
        q,=r['questions']['alternate.1']
        self.assertEqual(q['proof_failure']['missing'],{'other':['t2']})
        self.assertEqual({v['source'] for v in q['readings']},{'p1.001'})
        r=self.finish()
        self.assertEqual([v['part'] for v in A.eligible(p,r)],['t1'])
        self.assertEqual(r['claims']['topic/culture']['source'],'p1.001')
        self.assertEqual(r['required_parts'],original['required_parts'])
        self.assertEqual(r['questions']['investigate.1'],original['questions']['investigate.1'])
        self.assertEqual(set(self.g),{'s0001','investigate.1','proof.1','alternate.1'})
        with closing(S.init(sqlite3.connect(':memory:'))) as db:
            i=p['bound']['id']
            db.execute("insert into docs values(?,?,?,'waiting',null,null)",(i,C.digest(p),L.encode(p)))
            S.setting(db,'config',W.models())
            for sid,answers in self.g.items():
                for stage,d in answers.items():
                    db.execute("""insert into requests(id,doc,seal,section,stage,model,state,answer)
                        values(?,?,?,?,?,'fixture','done',?)""",(sid+stage,i,C.digest(p),sid,stage,L.encode(d)))
            for sid,group in r['questions'].items():
                self.assertEqual(W.message(db,i,'adjudicate',sid),I.body(p,group,W.models()))
            self.assertEqual(W.message(db,i,'proof','proof.1'),C.body(P.scope(
                dict(p,proof_keys=original['required_parts']),'proof.1',{}),'proof',{},W.models()))
        self.g['proof.1']['proof']['t2']=proof.row()
        with self.assertRaisesRegex(ValueError,'obsolete investigation'):
            C.resolve(p,self.g)
