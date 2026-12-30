"""Classification-3 controls. Only synthetic readings, judgments and transport."""
from contextlib import closing
from copy import deepcopy
import json
import sqlite3
from unittest import TestCase

import ledger as L
from . import approval as A, contract as C, precision as X, store as S, workflow as W, worker_result as V
from . import test_precision as F, test_classification as B, test_document as D, test_passage_proof as P


class Location(TestCase):
    def test_only_layout_whitespace(self):
        text='הודעה: אף\nאחד  לא\u00a0הגיע 15.4.2021, "כאן".'
        submitted='אף אחד לא הגיע 15.4.2021, "כאן".'
        hit=X.match(text,submitted)
        self.assertTrue(hit['normalized'])
        self.assertEqual(text[hit['start']:hit['end']],hit['literal'])
        self.assertEqual(hit['submitted'],submitted)
        for change in ['אחד לא הגיע 15.4.2022','אף אחד לא הגיע 15.4.2021.', 'גיע 15.4.2021',
                       'אףאחד','אחד לא יגיע','15.4.202','"כאן״','אף א חד','']:
            self.assertIsNone(X.match(text,change),change)
        self.assertIsNone(X.match(text+'\n'+submitted,submitted))
        self.assertIsNone(X.match('x x x','x x'))

    def test_unique_across_siblings_never_across_units_or_pages(self):
        p=F.packet()
        p['images']['p1.image']=dict(page=1)
        p['atoms']['a']['refs'].append('p1.image')
        p['atoms']['b']=dict(unit=1,refs=['b1','p1.image'])
        p['spans']['b1']='unique\ncandidate'
        self.assertTrue(X.located(p,'p1.image','unique candidate','b'))
        self.assertFalse(X.located(p,'p1.image','unique candidate','a'))
        self.assertFalse(X.located(p,'p1.image','programme. unique','b'))
        self.assertFalse(X.located(p,'p2.image','unique candidate','b'))
        p['spans']['p1.001']='unique candidate and unique  candidate'
        self.assertFalse(X.located(p,'p1.image','unique candidate','b'))
        p['atoms']['b']['refs'].append('p1.001')
        p['sections']['s0001']['keys'].append('b')
        self.assertFalse(X.complete(p))

    def test_raw_offsets_and_unchanged_searchable_text(self):
        p,a=F.packet(),F.pair()
        original=p['spans']['p1.001'].replace('reading programme','reading\n  programme')
        p['spans']['p1.001']=p['excerpts']['1']=original
        p['text_recovery']['original']=C.digest(p['excerpts'])
        p=C.passage_proof.plan(p)
        for v in a.values():
            D.field(v,'topic')['quote']='reading programme'
            v['uncertain']=[F.warning('detail')]
        a['independent']['uncertain'][0]['literal']='reading\tprogramme'
        before=deepcopy(a)
        r=B.review(p,a,proof=P.answers(p))
        self.assertEqual(a,before)
        self.assertEqual(''.join(row['text'] for row in A.eligible(p,r)),original)
        self.assertTrue(r['claims']['date']['anchor']['normalized'])
        self.assertTrue(r['claims']['topic/culture']['anchor']['normalized'])
        self.assertTrue(all(x['warning']['anchor']['normalized'] for x in r['observations']))
        self.assertEqual(r['date_context']['quote'],original)
        p['excerpts']['1']+='\n'+original.replace('\n  ',' ')
        self.assertFalse(C.passage_proof.citation_parts(p,{},['p1.001'])['p1.001'])

    def test_no_punctuation_repair_or_short_governing_year(self):
        p=F.packet()
        c=D.field(F.pair()['initial'],'date')
        s=p['sections']['s0001']
        self.assertIsNone(C.bind(p,s,dict(c,quote=c['quote'].replace('12.', '12,')),{'p1.001'}))
        p['spans']['p1.001']='Council meeting 12.06.25'
        self.assertIsNone(C.bind(p,s,dict(c,quote=p['spans']['p1.001']),{'p1.001'}))

    def test_disagreement_is_not_a_spelling_rule(self):
        p,a=F.packet(),F.pair()
        D.field(a['initial'],'subtype')['value']='regular_meeting'
        D.field(a['independent'],'subtype')['value']='regular_minutes'
        D.field(a['independent'],'purpose')['value']='Adopted programme'
        r=B.review(p,a)
        self.assertEqual({q['claim'] for q in r['disputed']},{'purpose','subtype'})
        self.assertTrue(B.review(p,B.judgment(p,a,c0=D.verdict('unresolved'),c1=D.verdict('A')))['blocked'])
        D.field(a['initial'],'purpose')['value']='Reading   programme'
        D.field(a['independent'],'purpose')['value']='Reading\nprogramme'
        self.assertEqual([v['claim'] for v in B.review(p,a)['disputed']],['subtype'])
        D.field(a['independent'],'subtype')['value']='Regular meeting'
        self.assertFalse(B.review(p,a)['disputed'])

    def test_targeted_warning_cannot_cite_another_phrase_or_clear_restriction(self):
        p,a=F.packet(),F.pair()
        a['initial']['uncertain']=[F.warning('detail',field='decision',kind='caution',literal='reading  programme')]
        body=C.body(p,'adjudicate',a,W.models())
        self.assertNotIn('resolved',body['text']['format']['schema']['properties']['initial_0']['properties']['choice']['enum'])
        for quote,blocked in [('reading\nprogramme',False),('Council meeting',True),('reading programmes',True)]:
            pair=B.judgment(p,a,initial_0=dict(choice='observation',reason='p1.001 [['+quote+']]'))
            self.assertEqual(B.review(p,pair)['blocked'],blocked)


class Registration(TestCase):
    def setUp(self):
        self.p,self.a=F.packet(),F.pair()
        for i,v in enumerate(self.a.values()):
            subject=('new.book_club','new.community_reading')[i]
            D.field(v,'topic').update(value=subject,quote='eading programme',detail=('Reading group','Book group')[i])
            v['coverage'][0]['topics']=v['essential_topics']=[subject]

    def test_dispositions_can_prompt_but_not_supply_an_answer(self):
        r=B.review(self.p,self.a)
        self.assertFalse(r['blocked'])
        self.assertFalse(r['label']['topics'] or r['proof'].get('pending'))
        self.assertEqual(len([i for i in r['resolution_issues'] if i.get('submitted')]),2)
        for choice,quote in [('culture','eading programme'),('culture','Council meeting'),
                             ('unresolved','reading programme'),('culture','reading programmes')]:
            ans=B.answer(self.p,r,[(choice,'p1.001',quote)])
            bad=B.review(self.p,self.a,**ans)
            self.assertTrue(bad['blocked'])
            self.assertFalse(bad['label']['topics'])
            with self.assertRaises(ValueError):
                A.eligible(self.p,bad)
        ans=B.answer(self.p,r,[('culture','p1.001','reading\tprogramme')])
        done=B.review(self.p,self.a,proof=P.answers(self.p),**ans)
        self.assertEqual(len(A.eligible(self.p,done)),1)
        self.assertEqual(done['label']['topics'],['culture'])
        self.assertEqual(done['coverage']['s0001']['a']['topics'],['culture'])
        self.assertEqual(len(done['excluded_proposals']),2)
        self.assertEqual(done['claims']['topic/culture']['quote'],'reading programme')
        self.assertEqual(done['claims']['topic/culture']['corroboration']['detail'],'Book group')
        self.assertEqual(done['questions'],r['questions'])
        self.assertTrue(done['claims']['topic/culture']['anchor']['normalized'])
        D.field(self.a['independent'],'topic')['reason']='Changed'
        with self.assertRaisesRegex(ValueError,'question changed'):
            B.review(self.p,self.a,**ans)

    def test_unregistered_or_unrelated_or_ambiguous_cannot_advance(self):
        for mode in ['one reader','changed text','unresolved','duplicated','other unit','optional warning']:
            a=deepcopy(self.a)
            side=a['independent']
            c=D.field(side,'topic')
            if mode=='one reader':
                side['claims'].remove(c)
            elif mode=='changed text':
                c['quote']='literacy programme'
            elif mode=='unresolved':
                side['coverage'][0]['status']='unresolved'
            elif mode=='duplicated':
                side['claims'].append(dict(c))
            elif mode=='other unit':
                c['source']='p2.image'
            else:
                side['uncertain']=[F.warning('optional_topic',subjects=[c['value']])]
            r=B.review(self.p,a)
            self.assertTrue(r['blocked'],mode)
            self.assertFalse(r['questions'],mode)
        r=B.review(self.p,self.a)
        with self.assertRaises(ValueError):
            B.review(self.p,self.a,**B.answer(self.p,r,[('new.book_club','p1.001','reading programme')]))

    def test_only_existing_supported_category_offered_when_one_reader_uses_it(self):
        v=self.a['initial']
        D.field(v,'topic').update(value='culture',quote='reading programme')
        v['coverage'][0]['topics']=v['essential_topics']=['culture']
        r=B.review(self.p,self.a)
        q=r['questions'][r['pending_resolution'][0]][0]
        self.assertEqual(set(q['options']),{'culture'})
        with self.assertRaises(ValueError):
            B.review(self.p,self.a,**B.answer(self.p,r,[('transport','p1.001','reading programme')]))
        done=B.review(self.p,self.a,proof=P.answers(self.p),
                      **B.answer(self.p,r,[('culture','p1.001','reading programme')]))
        self.assertEqual(len(A.eligible(self.p,done)),1)
        self.assertNotIn('culture',done['withheld_topics'])

    def test_missing_annex_never_supplies_a_missing_classification(self):
        for v,kind in zip(self.a.values(),('missing','caution')):
            v['uncertain']=[F.warning('missing_annex',kind=kind,subjects=v['essential_topics'])]
        r=B.review(self.p,self.a)
        self.assertEqual(len(r['observations']),2)
        self.assertFalse(r['label']['topics'])
        self.assertTrue(B.review(self.p,self.a,**B.answer(self.p,r,[
            ('unresolved','p1.001','reading programme')]))['blocked'])
        self.a['initial']['uncertain'][0]['scope']='classification'
        self.assertTrue(B.review(self.p,self.a)['blocked'])


class OriginalOrder(TestCase):
    def setUp(self):
        p,g=F.two_sections()
        g['s0001']['initial']['uncertain']=[]
        p['atoms']['b']['refs']=['m','n','o','p2.image']
        p['spans'].update(m='Primary school programme.',n='Second account.',o='First account.')
        p['excerpts']['2']=' '.join(p['spans'][r] for r in ('m','n','o'))
        p['text_recovery']['original']=C.digest(p['excerpts'])
        for v,ref in zip(g['s0002'].values(),('n','o')):
            v['claims'][0].update(source='m',quote='Primary school programme',value='education')
            v['coverage'][0]['topics']=v['essential_topics']=['education']
            v['uncertain']=[F.warning('transcription',source=ref,kind='extraction_defect',
                            subjects=['education'],literal=p['spans'][ref],reason='Blocks reversed')]
        self.p,self.g=X.prepare(C.passage_proof.plan(p)),g

    def test_original_must_confirm_the_claim_before_damaged_text_is_excluded(self):
        p,g=self.p,self.g
        a=g['s0002']
        r=C.resolve(p,g,preview=True)
        self.assertFalse(r['blocked'])
        self.assertEqual(len(r['pending_resolution']),1)
        q=C.body(p,'adjudicate',a,W.models(),'s0002')
        judgments={s+'_0':dict(choice='text_only',reason=f'{ref} m [[{p["spans"][ref]}]]')
                   for s,ref in zip(C.READS,('n','o'))}
        a['adjudicate']=C.bind_judge(p,'s0002',q,judgments)
        r=C.resolve(p,g,preview=True)
        self.assertFalse(r['blocked'])
        for quote in ['First account.','Primary school','Primary school programme']:
            ans=B.answer(p,r,[('confirmed','p2.image',quote)])
            v=C.resolve(p,dict(g,**ans),preview=True)
            if quote!='Primary school programme':
                self.assertTrue(v['blocked'])
                continue
            self.assertFalse(v['blocked'],v['issues'])
            v=C.resolve(p,dict(g,**ans,**{'proof.1':dict(proof=P.answers(p)['proof.1'])}),preview=True)
            self.assertEqual(v['claims']['topic/education']['source'],'p2.image')
            self.assertEqual(v['required_parts'],['t1'])
            self.assertEqual([t['page'] for t in A.eligible(p,v)],[1])
            self.assertEqual(v['page_states']['2'],'original_only')

    def test_one_sided_damage_or_changed_warning_stays_blocked(self):
        a=self.g['s0002']['initial']
        a['uncertain'][0]['literal']='Wrong account.'
        self.assertTrue(C.resolve(self.p,self.g,preview=True)['blocked'])
        a['uncertain']=[]
        self.assertTrue(C.resolve(self.p,self.g,preview=True)['blocked'])

    def test_order_impacts_and_registration_share_one_immutable_batch(self):
        p,g=self.p,self.g
        p['atoms']['c']=dict(unit=3,refs=['p3.image'])
        p['coverage']['units']=3
        p['images']['p3.image']=p['proof_images']['p3.image']=dict(page=3)
        p['excerpts']['3']=''
        p['sections']['s0002']['keys'].append('c')
        p['text_recovery']['original']=C.digest(p['excerpts'])
        p=X.prepare(C.passage_proof.plan(p))
        a=g['s0002']
        for v,t in zip(a.values(),('new.choir','new.music_group')):
            v['coverage'][0]['topics'].append(t)
            v['coverage'].append(dict(unit='c',source='p3.image',topics=[t],status='topic',
                                      locator='',reason='Public choir programme'))
            v['essential_topics'].append(t)
            v['visuals'].append(dict(source='p3.image',legible=True,observation='Choir programme'))
            v['claims'].append(dict(field='topic',value=t,quote='Public choir programme',
                                    source='p3.image',detail='Choir',reason='Printed item'))
            v['uncertain'][0]['subjects'].append(t)
        q=C.body(p,'adjudicate',a,W.models(),'s0002')
        judgments={s+'_0':dict(choice='text_only',reason=f'{ref} m p3.image [[{p["spans"][ref]}]]')
                   for s,ref in zip(C.READS,('n','o'))}
        a['adjudicate']=C.bind_judge(p,'s0002',q,judgments)
        r=C.resolve(p,g,preview=True)
        self.assertFalse(r['blocked'],r['issues'])
        ans=B.answer(p,r,[('culture','p3.image','Public choir programme'),
                          ('confirmed','p2.image','Primary school programme')])
        v=C.resolve(p,dict(g,**ans,**{'proof.1':dict(proof=P.answers(p)['proof.1'])}),preview=True)
        self.assertEqual(v['questions'],r['questions'])
        self.assertEqual(v['label']['topics'],['culture','education'])
        self.assertEqual([t['page'] for t in A.eligible(p,v)],[1])
        self.assertEqual(v['coverage']['s0002']['c']['topics'],['culture'])

    def test_repeated_image_table_is_not_searchable(self):
        p,g=F.two_sections()
        g['s0001']['initial']['uncertain']=[]
        p['sections'].pop('s0002')
        p['sections']['s0001']['keys'].append('b')
        p=X.prepare(p)
        for s,v in g['s0001'].items():
            v['coverage'].append(dict(g['s0002'][s]['coverage'][0],status='repetitive'))
            v['visuals']=g['s0002'][s]['visuals']
        g.pop('s0002')
        a=g['s0001']['initial']
        a['uncertain']=[F.warning('transcription',kind='extraction_defect',source='p2.image',literal='')]
        result=B.review(p,g['s0001'],proof={'proof.1':P.answers(p)['proof.1']})
        self.assertEqual([t['page'] for t in A.eligible(p,result)],[1])
        g['s0001']['independent']['coverage'][1]['topics']=[]
        self.assertTrue(C.resolve(p,g,preview=True)['blocked'])


class Capacity(TestCase):
    def test_reader_identity_and_floor(self):
        p=F.packet()
        for stage in C.READS:
            old=dict(p,resolution_policy=X.PREVIOUS)
            a,b=(C.body(x,stage,{},W.models()) for x in (old,p))
            self.assertEqual([a['max_output_tokens'],b['max_output_tokens']],[4200,8192])
            self.assertIn('new.core_subject',a['instructions'])
            self.assertNotIn('new.core_subject',b['instructions'])
            self.assertNotEqual(C.digest(a),C.digest(b))
            self.assertTrue(S.current_contract(old) and S.current_contract(p))
        p['sections']['s0001']['keys']*=24
        self.assertGreater(C.body(p,'initial',{},W.models())['max_output_tokens'],8192)

    def test_count_reserve_dispatch_readback_and_no_retries(self):
        p=F.packet()
        class API(P.API):
            check=staticmethod(L.running)
            def count(self,body):
                self.counted=deepcopy(body)
                return 1000
            def create_response(self,job,rid,body,mode):
                assert body==self.counted
                result,request=super().create_response(job,rid,body,mode)
                for key in ('reasoning','instructions','store','prompt_cache_options','text','max_output_tokens'):
                    result[key]=body[key]
                result['output'][0]['content'][0]['text']=L.encode(F.pair()['initial'])
                if self.error=='wrong limit':
                    result['max_output_tokens']=4200
                if self.error=='truncated':
                    result['output'][0]['content'][0]['text']='{"claims":['
                if self.error=='incomplete':
                    result.update(status='incomplete',incomplete_details=dict(reason='max_output_tokens'))
                return result,request
        for error in ['wrong limit','truncated','incomplete',None]:
            api=API()
            api.error=error
            caps=[]
            with closing(S.init(sqlite3.connect(':memory:'))) as db:
                db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(1,C.digest(p),L.encode(p)))
                W.plan(db,W.models(),'standard')
                for stage in C.READS:
                    prior=W.spent(db)
                    W.dispatch(db,api,verify=lambda _:None,one=True,admit=caps.append)
                    row=db.execute('select * from requests where stage=?',(stage,)).fetchone()
                    self.assertEqual(row['output_limit'],8192)
                    self.assertEqual(caps[-1],prior+W.reserve(row['model'],1000,8192,'standard'))
                    self.assertEqual(W.spent(db),W.planned_spend(db))
                    if error:
                        self.assertEqual(row['state'],'error')
                        self.assertIsNone(row['answer'])
                        W.tick(db,api,retry=False,verify=lambda _:None)
                        self.assertEqual(len(api.remote),1)
                        self.assertEqual(db.execute('select count(*) from requests').fetchone()[0],1)
                        break
                    self.assertEqual(row['state'],'done')
                    self.assertEqual(V.receipt(db,p,row)[0],json.loads(row['answer']))
