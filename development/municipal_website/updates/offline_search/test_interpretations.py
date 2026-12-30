"""Synthetic projections through the same pipeline writer and the offline answer boundary."""
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import unittest
import json
import answer_verifier

import evidence_pool as pool
import interpretations
import knowledge_updates
import search
import unified
from inputs import digest


class Evidence(unittest.TestCase):
    def setUp(self):
        self.state=dict(site=dict(source_copies=dict(a='left',b='right')),retirements=[],
                        model_access={'a':True,'b':True},bank={h:dict(grant=h) for h in 'ab'})
        self.engine=NS(state=self.state,withdrawn_pages=set(),blocks={},routes={},
                       interpretations={},interpretation_routes={},edition={'edition':'active'})
        pages={'P1':dict(sha='a',physical=1,grant='a'),'P2':dict(sha='b',physical=3,grant='b')}
        value=dict(subject='הקמת מרכז',statement='השלב הראשון אושר. מועד הביצוע אינו ידוע.',
                   limits='לא הוכרזה פתיחה',stage='אישור',context='עדכון',conditions='בכפוף להיתר',
                   entities=[],dates=[dict(page='P2',role='מועד הדיון',value='2030')],
                   quantities=[dict(page='P1',printed='12',unit='מקומות',scope='שלב ראשון')],
                   support=[dict(page=k,quote='support only') for k in pages],basis='NOT EVIDENCE',
                   relations=[dict(from_page='P1',to_page='P2',kind='clarifies',scope='היקף',effect='הרחבה')])
        rows={}
        knowledge_updates.add_finding(rows,self.state,
            dict(value=value,pages=pages,method='agreement',status='corrected'),'receipt')
        k=next(k for k in rows if k.startswith('finding:'))
        self.row=dict(rows[k],key=k)
        self.export=NS(get=Mock(return_value=self.row),manifest={'index':'new'},
                       db=NS(execute=Mock(return_value=[(k,)])))
        self.history=NS(search=self.engine,export=self.export,guard=Mock(),index=None,rows={},snapshot='snap')
        self.pool=pool.Pool(self.history)

    def test_reviewed_finding_preserves_both_pages_and_roles(self):
        interpretations.index(self.engine,self.export)
        item=self.engine.interpretations[self.row['key']]
        self.assertTrue(item.local and self.engine.routes)
        self.assertFalse(item.in_scope({('left',1)}))
        self.assertTrue(item.in_scope({('left',1),('right',3)}))
        passage=pool.interpretation(item,self.engine)
        notes=json.loads(passage.notes[0])
        self.assertEqual(notes['dates'][0]['role'],'מועד הדיון')
        self.assertEqual(notes['quantities'][0]['scope'],'שלב ראשון')
        self.assertEqual(notes['relations'][0]['to_page'],'P2')
        self.assertNotIn('support only',str(passage.prompt()))
        self.assertNotIn('NOT EVIDENCE',str(passage.prompt()))
        self.assertTrue(unified.checked('12 מקומות בשנת 2030',[passage]))
        self.assertFalse(unified.checked('2 מקומות',[passage]))  # P2 is a locator.
        self.assertFalse(unified.checked('1 מקום',[passage]))
        ref=passage.citation(self.history)
        self.assertEqual(ref['review'],'corrected')
        self.assertEqual([(s['handle'],s['ident'],s['page']) for s in ref['sources']],
                         [('P1','left',1),('P2','right',3)])
        self.pool.validate([passage],None,None)
        self.export.get.return_value=dict(self.row,revision='newer')
        with self.assertRaises(ValueError):
            self.pool.validate([passage],None,None)

    def test_only_an_attributable_written_link_with_current_events_can_answer(self):
        def event(k):
            return dict(kind='event',revision=k,origin='historical_referenced',
                        payload=dict(title=k,metadata=dict(body='תיאור')),
                        uses={'index':True,'attributed':True})
        r=dict(kind='relationship',revision='r',origin='registered_relationship',
               dependencies=['event:a','event:b'],uses={'index':True,'attributed':True},
               payload=dict(src='a',dst='b',reason='האישור תלוי בהשלמת התכנון.'))
        h=self.history
        h.rows={'event:a':event('a'),'event:b':event('b'),'relationship:x':r}
        h.unranked=set()
        candidates=pool.Pool(h)
        p=candidates.explanations['relationship:x'][0]
        self.assertEqual(p.text,r['payload']['reason'])
        self.assertEqual(p.notes,('a · תיאור','b · תיאור'))
        h.rows['event:a']['payload']['metadata']['body']='נתון חדש'
        with self.assertRaises(ValueError):
            candidates.validate([p],None,None)
        h.rows['event:a']['payload']['metadata']['body']='תיאור'
        self.assertEqual(p.citation(h)['events'],{'event:a':'a','event:b':'b'})
        candidates.validate([p],None,None)
        with self.assertRaises(ValueError):
            candidates.validate([p],{('d',1)},None)
        h.rows['event:b']['uses']['attributed']=False
        self.assertFalse(pool.Pool(h).explanations)
        with self.assertRaises(ValueError):
            candidates.validate([p],None,None)
        h.rows['event:b']=event('b')
        r['payload']['reason']=''
        self.assertFalse(pool.Pool(h).explanations)
        r['payload']['reason']=p.text
        del h.rows['event:a']
        self.assertFalse(pool.Pool(h).explanations)

    def test_no_model_permission_no_vector_or_prompt(self):
        del self.state['model_access']['b']
        interpretations.index(self.engine,self.export)
        item=self.engine.interpretations[self.row['key']]
        self.assertFalse(item.local or self.engine.routes)
        self.assertIsNone(self.pool.limited_readings(item.title,{('right',3)}))
        self.assertEqual(self.pool.limited_readings(item.title,None)['mode'],'related')
        with self.assertRaises(ValueError):
            self.pool.validate([pool.interpretation(item,self.engine)],None,None)

    def test_related_uses_qualified_fields_but_rejects_other_reference_and_stale_source(self):
        del self.state['model_access']['a']
        self.row['payload']['finding']['subject']+=' 37/2030'
        interpretations.index(self.engine,self.export)
        self.assertIsNone(self.pool.limited_readings('מה מועד הדיון בנושא הקמת המרכז 38/2030?',None))
        related=self.pool.limited_readings('מה מועד הדיון?',None)
        self.assertEqual(related['results'][0]['details']['dates'][0]['role'],'מועד הדיון')
        self.assertEqual(related['results'][0]['details']['relations'][0]['to_page'],'P2')
        self.assertNotIn('support only',str(related))
        self.export.get.return_value=dict(self.row,revision='replacement')
        with self.assertRaises(ValueError):
            self.pool.limited_readings('37/2030',None)

    def test_authorized_second_order_selection_has_its_own_text_and_both_citations(self):
        interpretations.index(self.engine,self.export)
        item=self.engine.interpretations[self.row['key']]
        value=pool.interpretation(item,self.engine)
        self.pool.validate([value],None,None)
        choice=dict(needs={'whole':1},extra=[],coverage='complete',purpose='information')
        for model in (unified.answer_model.MODEL,answer_verifier.MODEL):
            with patch.object(unified.llm,'MODEL',model),patch.object(unified.llm,'chat',return_value=choice):
                out=unified.select_passages(self.history,'איזה שלב אושר?',[value],{})
            self.assertTrue(out['statements'][0]['text'].endswith(item.text))
            self.assertNotIn('quote',out['statements'][0])
            self.assertEqual(len(out['results'][0]['sources']),2)
            self.assertEqual(out['results'][0]['details']['quantities'][0]['scope'],'שלב ראשון')

    def test_withdrawal_and_change(self):
        self.state['retirements'].append(dict(retired=[['b',3]]))
        self.assertIsNone(interpretations.project(self.row,self.engine))
        self.state['retirements'].clear()
        self.engine.withdrawn_pages.add(('left',1))
        self.assertIsNone(interpretations.project(self.row,self.engine))
        self.engine.withdrawn_pages.clear()
        self.state['bank']['a']['grant']='changed'
        with self.assertRaises(ValueError):
            interpretations.project(self.row,self.engine)
        self.row['uses']['attributed']=False
        self.assertIsNone(interpretations.project(self.row,self.engine))

    def test_annotation_never_restores_withdrawn_transcript(self):
        src=dict(sha='a'*64,physical=7,passages=['first','second'])
        edited=dict(src,context=[dict(passages=[1],unit='kg')])
        blocked,revoked=search.review_blocks({'edited':dict(source=edited,final='supported')},[],[digest(src)])
        self.assertEqual(blocked,revoked)
        self.assertEqual(len(revoked),1)

    @patch.object(unified.llm,'MODEL',answer_verifier.MODEL)
    def test_mixed_provenance_and_independent_relevance(self):
        self.history.rows={'question:a':dict(origin='historical_unlinked')}
        page=pool.Passage('original','doc/1','מקור','הדיון נערך בשנת 2004. הוגשו 36 בקשות.','v',
                          (('doc','sha',1),))
        site=pool.Passage('website','question:a','אתר','אושרה הקמת המרכז.','s',
                          notes=('מועד ההחלטה אינו מועד הפתיחה.',))
        statements=[dict(refs=[1,2],text='הקמת המרכז אושרה בדיון בשנת 2004.'),
                    dict(refs=[2],text='הוגשו 36 בקשות.')]
        verify=dict(claims={'1':dict(citations={'1':True,'2':True},supported=True,relevant=True),
                            '2':dict(citations={'2':True},supported=True,relevant=False)},complete=False)
        with patch.object(unified.llm,'chat',side_effect=[dict(claims=statements,partial=False),verify]):
            out=unified.compose(self.history,'מה אושר ומתי?', [site,page],{})
        self.assertEqual(len(out['statements']),1)
        self.assertTrue(out['partial'])
        self.assertEqual([r['kind'] for r in out['results'][0]['citations']],['website','document'])
        self.assertEqual([r['material'] for r in out['results'][0]['citations']],
                         [site.prompt(),page.prompt()])
        self.assertNotIn('material',out['results'][0])
        verify['claims']['1']['relevant']=False
        with patch.object(unified.llm,'chat',side_effect=[dict(claims=statements,partial=False),verify]):
            self.assertFalse(unified.compose(self.history,'מה קרה?', [site,page],{})['statements'])

    @patch.object(unified.llm,'MODEL',answer_verifier.MODEL)
    def test_unlinked_account_is_independent_evidence(self):
        self.history.rows={'part:x':dict(origin='historical_unlinked')}
        self.history.snapshot='snap'
        item=pool.Passage('website','part:x','מועד','הפתיחה נקבעה לחודש מאי.','v')
        draft=dict(claims=[dict(refs=[1],text='הפתיחה מתוכננת למאי.')],partial=False)
        verify=dict(claims={'1':dict(citations={'1':True},supported=True,relevant=True)},complete=True)
        with patch.object(unified.llm,'chat',side_effect=[draft,verify]):
            result=unified.compose(self.history,'מתי מתכננים לפתוח?', [item],{})
        self.assertEqual(result['status'],'answered')
        self.assertFalse(result['partial'])
        self.assertNotIn('href',result['results'][0])
        self.assertEqual(result['results'][0]['origin'],'historical_unlinked')

    @patch.object(unified.llm,'MODEL',unified.answer_model.MODEL)
    def test_compact_reader_compares_only_answers_with_same_sources(self):
        self.history.rows={'part:a':dict(origin='historical_unlinked'),'part:b':dict(origin='historical_unlinked')}
        pages=[pool.Passage('website','part:a','א','בסדנה יש 14 מקומות.','v'),
               pool.Passage('website','part:b','ב','ברחבה יש 25 שולחנות.','v')]
        prompt='כמה מקומות בסדנה?'
        claim=dict(refs=[1,2],fact='הערת כתיבה',text='יש 14 מקומות.')
        other=dict(refs=[2],fact='שולחנות',text='ברחבה יש 25 שולחנות.')
        first=dict(request='הגדרת הכותב',claims=[claim,other],partial=False)
        verdict=dict(observed='14 מקומות בסדנה',citations={'1':True,'2':False},outcome='direct')
        rejected=dict(observed='פרט על הרחבה',citations={'2':True},outcome='other')
        second=dict(requested='מספר מקומות',claims={'1':verdict,'2':rejected},complete=True)
        with patch.object(unified.llm,'chat',side_effect=[first,second])as chat:
            result=unified.compose(self.history,prompt,pages,{})
        self.assertEqual(chat.call_count,2)
        writer,auditor=[call.args for call in chat.call_args_list]
        self.assertEqual(writer[1]['sources'],auditor[1]['sources'])
        self.assertEqual(writer[1]['question'],auditor[1]['question'])
        self.assertNotIn(first['request'],str(auditor[1]))
        self.assertEqual(auditor[1]['claims']['1'],dict(refs=[1,2],text=claim['text']))
        self.assertTrue(result['partial'])
        self.assertEqual([s['text']for s in result['statements']],['לפי האתר · יש 14 מקומות.'])
        self.assertEqual([c['ident']for c in result['results'][0]['citations']],['part:a'])
        self.assertEqual(result['results'][0]['citations'][0]['material'],pages[0].prompt())
        self.assertNotIn(pages[1].text,str(result))
        self.assertNotIn(claim['fact'],str(result))
        self.assertNotIn(second['requested'],str(result))
        for status in ('other','overstatement','unproven','conflict','unknown',True):
            verdict['outcome']=status
            with patch.object(unified.llm,'chat',side_effect=[first,second]):
                self.assertFalse(unified.compose(self.history,prompt,pages,{})['statements'])
        verdict['outcome']='direct'
        # Neither a planning field nor an audit observation can supply an invented figure.
        for refs in ([0],[3],[True],['1'],[],[1]):
            proposal=dict(refs=refs,fact='82',text='יש 82 מקומות.')
            with patch.object(unified.llm,'chat',return_value=dict(first,claims=[proposal]))as chat:
                self.assertFalse(unified.compose(self.history,prompt,pages,{})['statements'])
                self.assertEqual(chat.call_count,1)

    def test_incomplete_compact_audit_cannot_authorize_claims(self):
        claim={'1':dict(refs=[1],text='תוכן')}
        verdict=dict(observed='תוכן',citations={'1':True},outcome='direct')
        reply=dict(requested='פרט',claims={'1':verdict},complete=True)
        for bad in (dict(reply,requested=''),dict(reply,claims={}),dict(reply,complete=1),
                    dict(reply,claims={'1':dict(verdict,observed='')}),dict(reply,claims={'1':None}),
                    dict(reply,claims={'1':dict(verdict,outcome='accept')})):
            self.assertFalse(unified.audited(bad,claim))

    def test_verifier_must_rule_on_each_citation(self):
        sources=[pool.Passage('website',k,'',s,k) for k,s in
                 [('a','יש תשעה תלמידים ותלמידה אחת'),('b','יש 17 מורים')]]
        claims={'1':dict(refs=[1,2],text='9 תלמידים')}
        verdict=dict(citations={'1':True,'2':False},supported=True,relevant=True)
        reply=dict(complete=True,claims={'1':verdict})
        self.assertEqual(unified.verified_links(reply,claims,sources),{'1':[sources[0]]})
        self.assertTrue(unified.checked('9 תלמידים',[sources[0]]))
        self.assertFalse(unified.checked('9%',[sources[0]]))
        self.assertFalse(unified.checked('9.1',[sources[0]]))
        compound=pool.Passage('website','c','','תשעה עשר מבנים. 2027-05-04 או 2026-07-03','h')
        self.assertFalse(unified.checked('9 מבנים',[compound]))
        self.assertFalse(unified.checked('2027-07-04',[compound]))
        claims['1']['text']='17 מורים'
        self.assertFalse(unified.verified_links(reply,claims,sources))
        claims['1']['text']='9 תלמידים'
        for field,value in (('citations',{'1':True}),('citations',{'1':True,'2':1}),
                            ('supported',1),('relevant',False),('citations',{'1':False,'2':False})):
            obj=dict(verdict,**{field:value})
            self.assertFalse(unified.verified_links(dict(reply,claims={'1':obj}),claims,sources))

    def test_complete_page_occupies_a_bounded_slot(self):
        opts=[(1.1,pool.Passage('original','p','a','ab '*400,'1')),
              (1.,pool.Passage('reviewed','t','b','cd '*940,'2',notes=('full units',)))]
        budget=pool.packet_budget(opts,[])
        self.assertLessEqual(budget,5100)
        self.assertGreaterEqual(budget,sum(pool.prompt_cost(p) for _,p in opts))

    def test_private_directory_does_not_bypass_another_veto(self):
        class Directory:
            def lookup(self,*args,**kwargs):
                return []
        class Index:
            directory=Directory()
            public=NS(scope=())
            def structured(self,*args,**kwargs):
                return self.directory.lookup() if self.directory_only else []
        index=Index()
        original=index.directory
        for flag in (True,False):
            index.directory_only=flag
            self.assertEqual(unified.specialist(index,'שאלה',None),([],flag))
            self.assertIs(index.directory,original)

    def test_procedure_requires_approved_site_field_and_directory_release(self):
        index=NS(reader=None,catalog=None,directory=NS(lookup=Mock(return_value=[])))
        records={k:dict(kind='service-question',revision=k,payload=dict(title=k,text=text))
                 for k,text in [('a','ניתן להירשם מראש'),('b','contact@service.example'),
                                ('c','ליצירת קשר 03-1245678')]}
        h=NS(index=index,rows=records)
        q=NS(features=lambda s:(set(),.8),ids=set(),total=1,weights={})
        with patch.object(unified.source_reader,'Question',return_value=q):
            self.assertEqual(unified.procedure_sources(h,'שאלה'),[])
            index.directory.lookup.return_value=None
            self.assertEqual([p.key for p in unified.procedure_sources(h,'שאלה')],['a'])
            self.assertEqual(index.directory.lookup.call_args.kwargs,dict(page_title='a'))


if __name__=='__main__':
    unittest.main()
