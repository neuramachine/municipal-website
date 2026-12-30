"""Offline joining, citation and conflict checks using synthetic fields. No model calls."""
from types import SimpleNamespace
from unittest.mock import patch,Mock
import unittest

import answer_verifier

import search
import history
import run
import unified
import evidence_pool
from evidence_pool import Passage, Pool, website, focus
from inputs import CITY


class Contracts(unittest.TestCase):
    def test_refresh_preserves_holds_dependencies_and_existing_context(self):
        row=dict(source=dict(sha='first',physical=4,passages=['גוף']),final='supported')
        old=dict(withdrawn_reviews=[],studies=[{'receipt':'r'}],review={'a':row},held_readings={})
        def enrich(**updates):
            return dict(old,review={'b':dict(row,source=dict(row['source'],**updates))},studies=[])
        new=enrich(context=['יחידה'])
        with patch('content_export.review_data',side_effect=lambda data:data):
            self.assertEqual(run.enriched_review(old,new),new['review'])
            for change in [enrich(passages=['שונה']),dict(new,held_readings={'b':'held'}),
                           dict(new,studies=[{'receipt':'other'}]),dict(new,withdrawn_reviews=['x']),
                           dict(new,review={'a':dict(row,final='rejected')}),
                           dict(new,review={'a':row,'b':row})]:
                with self.assertRaises(ValueError):
                    run.enriched_review(old,change)
            with self.assertRaises(ValueError):
                run.enriched_review(new,dict(old,studies=[]))

    def test_archive_restriction_is_bound_to_the_bytes(self):
        state=dict(bank={'b':{}},model_access={'c':True})
        manifest=dict(studies=[dict(index_only={'a':'grant','c':'prior'})])
        docs={'doc1':'a','doc2':'a','doc3':'b','doc4':'c','doc5':'other'}
        self.assertEqual(history.restricted_originals(docs,state,manifest),{'doc1','doc2','doc3'})

    def test_selection_can_only_return_complete_server_sections(self):
        h=SimpleNamespace(rows={'x':{'origin':'historical_unlinked'}},snapshot='old',
                          search=SimpleNamespace(edition={'edition':'e'}),guard=Mock())
        site=Passage('website','x','הסבר','אישור זמני','v',notes=('לשנה אחת',))
        sections=('בקשות שהוגשו\nסה"כ · 50','מספר בקשות בבדיקה\n…\nטרם הסתיים · 4')
        page=Passage('reviewed','y','כותרת','\n…\n'.join(sections),'v',(('doc-y','h',5),),
                     notes=('מועד הדיווח · 2028',),sections=sections)
        for model in (unified.answer_model.MODEL,answer_verifier.MODEL):
            result=dict(purpose='information',needs={'whole':3},extra=[1],coverage='partial')
            with patch.object(unified.llm,'MODEL',model),patch.object(unified.llm,'chat',return_value=result) as chat:
                answer=unified.select_passages(h,'מה טרם הסתיים?',[site,page],{})
            chat.assert_called_once()
            prompt=chat.call_args.args[1]['sources']
            self.assertEqual(prompt['B']['sections']['3'],sections[1])
            self.assertFalse(answer['generated'])
            self.assertTrue(answer['partial'] and answer['warnings'])
            first,second=answer['statements']
            self.assertEqual(first['text'],sections[1])
            self.assertEqual(first['quote'],sections[1])
            self.assertEqual(first['context'],page.notes)
            self.assertEqual(answer['results'][0]['citations'][0]['material'],page.prompt())
            self.assertNotIn('quote',second)
            self.assertEqual(second['text'],'לפי האתר · '+site.text)
            self.assertEqual(answer['results'][1]['origin'],'historical_unlinked')

    def test_distinct_requests_require_explicit_choices_and_allow_one_shared_answer(self):
        h=SimpleNamespace(guard=Mock())
        sites={'A':dict(title='Information',basis='website',sections={'1':'first','2':'second'})}
        question='When does the ferry leave? When does it get back?'
        for model in (unified.answer_model.MODEL,answer_verifier.MODEL):
            reply=dict(purpose='information',needs={'part1':1,'part2':2},extra=[],coverage='complete')
            with patch.object(unified.llm,'MODEL',model),patch.object(unified.llm,'chat',return_value=reply) as chat:
                select=lambda:unified.choose(h,question,sites,{})
                self.assertEqual(select(),([1,2],False,False))
                chat.assert_called_once()
                payload,schema=chat.call_args.args[1:3]
                self.assertEqual(payload['question'],question)
                self.assertEqual(payload['parts'],dict(part1='When does the ferry leave',part2='When does it get back'))
                self.assertEqual(schema['properties']['needs']['required'],['part1','part2'])
                chat.return_value=dict(reply,needs={'part2':1,'part1':1})
                self.assertEqual(select(),([1],False,False))
                chat.return_value=dict(reply,needs={'part2':0,'part1':2})
                self.assertEqual(select(),([2],True,False))
                chat.return_value=dict(reply,needs={'part1':1})
                self.assertIsNone(select())
                chat.return_value=dict(reply,needs={'part1':1,'part2':2,'part3':1})
                self.assertIsNone(select())
                chat.return_value=dict(reply,extra=[1])
                self.assertIsNone(select())

    def test_coverage_checks_the_same_material_and_outputs_only_original_sections(self):
        h=SimpleNamespace(rows={'s':{'origin':'historical_unlinked'}},snapshot='live',
                          search=SimpleNamespace(edition={'edition':'old'}),guard=Mock())
        site=Passage('website','s','הנגשה','מותר להיכנס עם כלב נחייה.','s1')
        text=('האולם פתוח כל יום.','פתיחת הבריכה מותנית באישור.','הבריכה נגישה בכיסא גלגלים.')
        page=Passage('reviewed','d','מידע','\n…\n'.join(text),'v',(('doc-x','h',7),),
                     notes=('לפי הודעה מוקדמת',),sections=text)
        query='מתי תיפתח הבריכה? האם יש נגישות לכיסא גלגלים?'
        draft=dict(purpose='information',needs={'part1':2,'part2':1},extra=[],coverage='complete')
        verdict=dict(exact_quote=False,keep={'2':False,'1':False},
                     needs={'part1':['add:3','missing'],'part2':['add:4']})
        for model in (unified.answer_model.MODEL,answer_verifier.MODEL):
            log={}
            with patch.object(unified.llm,'MODEL',model),patch.object(unified.llm,'chat',side_effect=[draft,verdict])as chat:
                result=unified.select_passages(h,query,[site,page],log,check_coverage=True)
            first,last=chat.call_args_list
            self.assertNotEqual(first.args[0],last.args[0])
            request=last.args[1]
            self.assertEqual(request,dict(first.args[1],draft=[2,1]))
            self.assertEqual(log['coverage'],dict(proposed=[2,1],accepted=[3,4],missing=1,facts=3))
            self.assertTrue(result['partial'] and result['warnings'])
            self.assertEqual([s['text']for s in result['statements']],['\n…\n'.join(text[1:])])
            self.assertEqual(result['statements'][0]['context'],page.notes)
            self.assertEqual(result['results'][0]['citations'][0]['sections'],[1,2])
            self.assertNotIn('add:4',str((result,log)))
            choices=last.args[2]['properties']['needs']['properties']['part1']['items']['enum']
            self.assertEqual(choices,['covered','missing','add:3','add:4'])

    def test_coverage_reuses_sections_can_abstain_or_recover_and_obeys_quote_requirement(self):
        q='Where is the ferry landing? When does it open?'
        h=SimpleNamespace(guard=Mock())
        sources={'A':dict(basis='website',title='Landing',sections={'1':'East side at 09:00.'}),
                 'B':dict(basis='original',title='Notice',sections={'2':'Pier A, 10:00.'})}
        draft=dict(purpose='information',needs={'part1':0,'part2':0},extra=[],coverage='missing')
        def verdict(decision,keep=False,quote=False):
            return dict(exact_quote=quote,keep={'2':keep},needs={k:[decision] for k in draft['needs']})
        for model in (unified.answer_model.MODEL,answer_verifier.MODEL):
            with patch.object(unified.llm,'MODEL',model),patch.object(unified.llm,'chat')as chat:
                def choice(a,b):
                    chat.side_effect=[a,b]
                    return unified.choose(h,q,sources,{},check_coverage=True)
                recover=verdict('add:1')
                del recover['keep']
                self.assertEqual(choice(draft,recover),([1],False,False))
                self.assertIsNone(choice(draft,dict(recover,needs={'part1':['covered'],'part2':['missing']})))
                proposed=dict(draft,coverage='complete',needs={'part1':2,'part2':2})
                self.assertEqual(choice(proposed,verdict('missing')),([],False,False))
                self.assertIsNone(choice(proposed,verdict('add:1',quote=True)))
                self.assertIsNone(choice(dict(proposed,purpose='exact_quote'),verdict('add:1')))
                self.assertEqual(choice(proposed,verdict('covered',True,True)),([2],False,True))
                fixed=verdict('covered',True)
                fixed['needs']['part2']=['add:1','missing']
                self.assertEqual(choice(proposed,fixed),([2,1],True,False))
                for v in [None,{},recover,dict(fixed,exact_quote=1),dict(fixed,extra=[1]),
                          verdict(True),verdict(-1),verdict('add:3'),verdict('add:2'),
                          verdict('covered'),verdict('missing',True),verdict('covered',1),
                          dict(fixed,keep={}),dict(fixed,keep={'2':True,'1':True}),
                          dict(fixed,needs={'part1':[]}),dict(fixed,needs={'part1':[],'part2':[]})]:
                    self.assertIsNone(choice(proposed,v))

    def test_coverage_rejects_bad_or_oversized_selections_and_invalidated_sources(self):
        h=SimpleNamespace(guard=Mock())
        sources={'B':dict(basis='original',title='Notice',sections={str(i):'word' for i in range(1,9)})}
        request=dict(sources=sources,parts={'a':'one','b':'two'},question='one and two')
        for rows in [[f'add:{i}'for i in range(3,9)], ['covered']*7, [dict(text='cannot be shown')],
                     ['untrusted answer'], [1], 'x']:
            verdict=dict(exact_quote=False,keep={'2':True},needs={'a':rows,'b':['covered']})
            with patch.object(unified.llm,'chat',return_value=verdict):
                self.assertIsNone(unified.check_parts(h,request,([2],False,False),{}))
        h.guard.side_effect=[None,ValueError('withdrawn')]
        with patch.object(unified.llm,'chat',return_value={}),self.assertRaisesRegex(ValueError,'withdrawn'):
            unified.check_parts(h,request,([1],False,False),{})
        with self.assertRaises(ValueError):
            unified.Combined(h,check_coverage=True)

    def test_coverage_keeps_unverified_answers_private_without_retry(self):
        h=SimpleNamespace(guard=Mock(),rows={'a':{'origin':'historical_unlinked'}},
                          snapshot='current',search=SimpleNamespace(edition={'edition':'e'}))
        site=Passage('website','a','Hours','Open at 10.','v')
        query='When does the park open?'
        good=dict(purpose='information',needs={'whole':1},extra=[],coverage='complete')
        keep=dict(exact_quote=False,keep={'1':True},needs={'whole':['covered']})
        for model in (unified.answer_model.MODEL,answer_verifier.MODEL):
            with patch.object(unified.llm,'MODEL',model),patch.object(unified.llm,'chat') as chat:
                def answer(*values,checked=True):
                    chat.reset_mock()
                    chat.side_effect=values
                    result=unified.select_passages(h,query,[site],{},check_coverage=checked)
                    self.assertEqual(chat.call_count,len(values))
                    return result
                plain=answer(good,checked=False)
                self.assertEqual(plain,answer(good,keep))
                self.assertEqual(plain['results'][0]['origin'],'historical_unlinked')
                for result in (answer({}),answer(good,{}),answer(good,dict(keep,exact_quote=True)),
                               answer(dict(good,purpose='exact_quote'),keep)):
                    self.assertFalse(result['statements'] or result['results'])

    def test_parent_precedes_exact_paragraph_without_inventing_scope_or_losing_a_caveat(self):
        rows={'part:r':dict(kind='part',payload={'metadata':{'parent':'r'}}),
              'question:r':dict(kind='question'),'question:s':dict(kind='question')}
        short=Passage('website','part:r','Fee','Ten credits.','v',notes=('One class',))
        full=Passage('website','question:r','Fee','Only on weekdays.\n\nTen credits.','v')
        near=Passage('website','question:r','Fee','Not ten credits.\n\nTen credits. Extra.','w')
        other=Passage('website','question:s','Fee',full.text,'u')
        order=evidence_pool.reading_order
        self.assertEqual(order([short,other,full],rows),[full,short,other])
        self.assertEqual(order([short,other],rows),[short,other])
        self.assertEqual(order([short,near],rows),[short,near])
        self.assertEqual(order([short],rows),[short])
        self.assertEqual(order([full,short],rows),[full,short])

    def test_missing_corrupt_or_unsafe_section_is_never_shown(self):
        h=SimpleNamespace(guard=Mock())
        site=Passage('website','x','אתר','הסבר ישן','v')
        good=dict(purpose='information',needs={'whole':1},extra=[],coverage='complete')
        for data in [{},dict(good,purpose='exact_quote'),dict(good,purpose=True),
                     dict(good,coverage='missing'),dict(good,needs={'whole':0}),
                     dict(good,needs={'whole':True}),dict(good,needs={'whole':2}),
                     dict(good,needs={'whole':0},extra=[1],coverage='missing'),
                     dict(good,extra=[1]),dict(good,needs={'whole':0},coverage='missing'),
                     dict(good,text='free'),dict(good,extra=[True]),dict(good,extra=[1,1]),
                     dict(good,extra=[0]),dict(good,extra=[2]),dict(good,extra=[{}]),
                     dict(good,needs=[]),dict(good,needs={'extra':1}),dict(good,needs={})]:
            with patch.object(unified.llm,'chat',return_value=data):
                self.assertFalse(unified.select_passages(h,'?',[site],{})['statements'])
        with patch.object(unified.llm,'chat',return_value=good):
            for text in ('<script>','תעודת זהות 123456789','doc-'+'a'*20):
                item=Passage('website','x','אתר',text,'v')
                self.assertFalse(unified.select_passages(h,'?',[item],{})['statements'])
            with self.assertRaises(ValueError):
                unified.select_passages(h,'?',[Passage('reviewed','y','t','א','v',sections=('ב',))],{})

    def test_reformulated_question_preserves_the_original_subject_and_answer(self):
        h=SimpleNamespace(rows={'r':{'origin':'historical_referenced'}},snapshot='old',
                          search=SimpleNamespace(edition={'edition':'e'}),guard=Mock())
        p=Passage('website','r','האם כל הגנים נפתחו?','לא. שני גנים נפתחו.','v')
        for model in (unified.answer_model.MODEL,answer_verifier.MODEL):
            with patch.object(unified.llm,'MODEL',model),patch.object(unified.llm,'chat',
                    return_value=dict(needs={'whole':1},extra=[],coverage='complete',purpose='information')):
                answer=unified.select_passages(h,'היו גנים שנפתחו?',[p],{})
                self.assertEqual(answer['statements'][0]['text'],'לפי האתר · '+p.title+'\n'+p.text)
                self.assertEqual(answer['results'][0]['citations'][0]['material'],p.prompt())

    def test_card_groups_keep_all_conditions_and_pass_existing_gateway(self):
        key='question:example'
        fields=[('part:0','A','פתוח ביום שישי.'),('part:0','A','בהרשמה מראש.'),
                ('part:1','B','הכניסה חופשית.')]
        h=SimpleNamespace(cards={key:('זמנים',fields,[])},bound_selection=Mock(return_value=True),
                          available={key},active=SimpleNamespace(index=SimpleNamespace(tables={})),
                          guard=Mock(),approve=Mock(return_value={'status':'answered'}))
        ctx=dict(records=[],card=key)
        for model in (unified.answer_model.MODEL,answer_verifier.MODEL):
            with patch.object(unified.llm,'MODEL',model),patch.object(unified.llm,'chat',
                    return_value=dict(needs={'whole':1},extra=[],coverage='complete',purpose='information')) as chat:
                self.assertIsNone(unified.select_card(h,'מתי?',dict(ctx,links=[]),{}))
                self.assertIsNone(unified.select_card(h,'מתי?',dict(ctx,card='bad'),{}))
                chat.assert_not_called()
                result=unified.select_card(h,'מתי?',ctx,{})
                self.assertEqual(result,h.approve.return_value)
                self.assertEqual(h.approve.call_args.args[0]['reading']['indices'],[1,2])
                self.assertEqual(chat.call_args.args[1]['sources']['A']['sections']['1'],
                                 'A · פתוח ביום שישי. בהרשמה מראש.')
                chat.return_value=dict(needs={'whole':1},extra=[],coverage='complete',purpose='exact_quote')
                self.assertEqual(unified.select_card(h,'ציטוט',ctx,{})['status'],'insufficient_evidence')
                chat.side_effect=[dict(needs={'whole':1},extra=[],coverage='complete',purpose='information'),
                                  dict(exact_quote=False,keep={'1':False},needs={'whole':['add:2']})]
                self.assertEqual(unified.select_card(h,'מחיר?',ctx,{},check_coverage=True),h.approve.return_value)
                self.assertEqual(h.approve.call_args.args[0]['reading']['indices'],[3])

    def test_distinguish_independent_publications_only_with_a_signed_full_heading(self):
        rows=[dict(doc=d,valid=True,layout='detail',title='מכרז 92/2034 '+title)
              for d,title in [('a','הקמת אגף הנוער'),('b','חידוש מרכז המוזיקה')]]
        index=SimpleNamespace(tenders=SimpleNamespace(by_key={'92/2034':rows}),catalog=object())
        h=SimpleNamespace(index=index,hidden=set(),blocked_originals=set())
        block=SimpleNamespace(key='page/review',quote=rows[0]['title']+'\nהבהרה')
        p=Passage('reviewed','item','א','תנאים','v',(('doc-test','h',4),),blocks=(block,))
        q='מכרז 92/2034 הקמת אגף הנוער מה נדרש?'
        def pages(text=q):
            return evidence_pool.identified_pages(h,text,['a','b'],[(1,p)])
        with patch('municipal_tenders.checked') as checked:
            self.assertEqual(pages(),set(p.pages))
            checked.assert_called_once_with(rows[0],index.catalog)
            self.assertFalse(pages('מכרז 92/2034 מה נדרש?'))
            self.assertFalse(pages(q+' וגם חידוש מרכז המוזיקה'))
            self.assertFalse(pages('מכרז 92/2034 חידוש מרכז המוזיקה'))
            rows[1]['listing_conflict']=True
            self.assertFalse(pages())
            rows[1]['listing_conflict']=False
            h.hidden.add('a')
            self.assertFalse(pages())
            h.hidden.clear()
            block.quote='כותרת אחרת\n'+rows[0]['title']
            self.assertFalse(pages())
            block.quote=rows[0]['title']
            block.key='unreviewed'
            self.assertFalse(pages())
            block.key='page/review'
            rows[1]['title']=rows[0]['title']
            self.assertFalse(pages())

    def test_navigation_uses_only_current_reachable_endpoints(self):
        def row(kind,links=(),**payload):
            return dict(kind=kind,revision='v1',uses=dict(index=True),dependencies=links,payload=payload)
        versions={'event:t':'v1','card:n':'v1','question:q':'v1'}
        rows={'event:t':row('event',['card:p']), 'question:q':row('question'),
              'card:p':row('card',binding=dict(claims={'a':'old'})),
              'card:n':row('card',binding=dict(claims={'b':'new'})),
              'update_link:test':row('update_link',list(versions),prior='event:t',cards=['card:n'],
                                      outputs=['question:q'],versions=versions)}
        blocks={'a':SimpleNamespace(revision='old'),'b':SimpleNamespace(revision='new')}
        actual,active=history.update_neighbors(rows,set(),blocks)
        self.assertEqual(active,{'update_link:test'})
        self.assertEqual(actual,{'a':{'b'},'b':{'a'}})
        self.assertFalse(history.update_neighbors(rows,set(),{'a':blocks['a']})[0])
        self.assertEqual(history.update_neighbors(rows,{'event:t'},{'b':blocks['b']})[0],
                         {'event:t':{'b'},'b':{'event:t'}})
        for change in ({'revision':'v2'},{'uses':dict(index=False)}):
            changed={**rows,'question:q':dict(rows['question:q'],**change)}
            self.assertEqual(history.update_neighbors(changed,set(),blocks),({},set()))
        rows.pop('event:t')
        self.assertFalse(history.update_neighbors(rows,set(),blocks)[0])

    def test_navigation_is_one_hint_not_a_citation(self):
        q=SimpleNamespace(ids=set(),features=lambda x:(set(),0),total=1,weights={})
        def rank(ref,links=None):
            ranked=[(1.,Passage('website','prior','','מידע 52/2032','a')),
                    (.7,Passage('website','unrelated','','בדיקה '+ref,'b')),
                    (.6,Passage('reviewed','later','','הודעה '+ref,'c'))]
            return [r.key for r in focus(q,ranked,maximum=2,neighbors=links)]
        adjacent={'prior':{'later'}}
        self.assertEqual(rank('52/2032'),['prior','unrelated'])
        self.assertEqual(rank('52/2032',adjacent),['prior','later'])
        self.assertEqual(rank('56/2032',adjacent),['prior','unrelated'])

    def test_city_headings_are_independent_from_card_registration(self):
        site={'question:a':('question','first'), 'map-question:b':('map-question','first'),
              'renter-question:c':('renter-question','other')}
        h=SimpleNamespace(index=None,search=None,available={'question:a','map-question:b'},
            unranked=set(),rows={k:dict(kind=r,payload=dict(title=t)) for k,(r,t) in site.items()})
        pool=Pool(h)
        first,other=[search.knowledge.title_key(x) for x in ('first','other')]
        self.assertEqual(pool.headings(first),['question:a'])
        self.assertEqual(pool.headings(first,'map-question:b'),['map-question:b'])
        self.assertEqual(pool.headings(first,'renter-question:c'),[])
        self.assertEqual(pool.headings(other),['renter-question:c'])
        self.assertEqual(pool.headings(other,'renter-question:c'),[])

    def test_supplement_needs_printed_identity_and_verified_attachment(self):
        hsh='a'*64
        doc=search.knowledge.doc(hsh)
        blocks={'b':SimpleNamespace(quote='תכנית 61/2031',pages=((hsh,1),)),
                'c':SimpleNamespace(quote='המשך ההוראות',pages=((hsh,2),))}
        reader=Mock()
        engine=SimpleNamespace(root=None,blocks=blocks,verify=Mock(),state=dict(model_access={hsh:'grant'}))
        h=SimpleNamespace(hidden=set(),retired_pages=set(),server=SimpleNamespace(citations={doc:hsh}),
                          index=SimpleNamespace(reader=reader),search=engine)
        query='פרטי תכנית 61/2031'
        with patch.object(unified.saved,'options',return_value=['entry'])as choices, \
             patch.object(unified.saved,'display',return_value=dict(statements=['text'],results=['link'])):
            self.assertIsNone(unified.related_readings(h,query,['one','two']))
            self.assertIsNone(unified.related_readings(h,'62/2031',['one']))
            reader.tender_pages.assert_not_called()
            reader.tender_pages.return_value=set()
            self.assertIsNone(unified.related_readings(h,query,['one']))
            choices.assert_not_called()
            reader.tender_pages.return_value={(doc,1)}
            out=unified.related_readings(h,query,['one'])
            self.assertFalse(out['generated'])
            self.assertEqual(out['mode'],'related')
            self.assertEqual(choices.call_args.args[-1],{(doc,1),(doc,2)})
            h.retired_pages.add((doc,2))
            unified.related_readings(h,query,['one'])
            self.assertEqual(choices.call_args.args[-1],{(doc,1)})
            h.retired_pages.add((doc,1))
            self.assertIsNone(unified.related_readings(h,query,['one']))

    def test_transcription_is_separate_from_active_facts(self):
        h='b'*64
        page={(search.knowledge.doc(h),3)}
        source=dict(sha=h,physical=3)
        bundle={'bad':dict(source=source,final='unsupported'),
                'good':dict(source=source,final='supported')}
        self.assertEqual(search.review_blocks(bundle,['bad'],[]),(page,set()))
        self.assertEqual(search.review_blocks(bundle,['bad'],['bad']),(page,page))
        self.assertEqual(search.review_blocks(bundle,['bad','good'],[]),(page,page))
        self.assertEqual(search.review_blocks(bundle,[],['good']),(page,page))

    def test_original_page_removed_before_gateway(self):
        obj=object.__new__(history.History)
        obj.hidden=set()
        obj.blocked_originals={('doc',2)}
        raw=dict(results=[dict(ident='doc',page=1,pages=[1,2])])
        with patch.object(history.gateway.Proxy,'approved_results')as gate:
            self.assertEqual(obj.approve(raw,'?')['status'],'insufficient_evidence')
            gate.assert_not_called()

    def test_page_in_link_or_secondary_source_is_checked(self):
        obj=object.__new__(history.History)
        doc='doc-'+'b'*20
        ref='/context-api/corpus-source/'+doc+'?research=1#page=3'
        obj.hidden={'withdrawn'}
        obj.blocked_originals={(doc,3)}
        self.assertFalse(obj.blocked_citation(dict(ident=doc,page=1)))
        self.assertTrue(obj.blocked_citation(dict(source=ref)))
        self.assertTrue(obj.blocked_citation(dict(ident=doc,page=1,sources=[dict(href=ref)])))
        self.assertTrue(obj.blocked_citation(dict(ident=doc,sources=[dict(ident='withdrawn',page=1)])))
        self.assertTrue(obj.blocked_citation(dict(ident='other',href=ref.replace('=3','=2'))))

    def test_revision_invalidates_dependents_only(self):
        base={k:dict(dependencies=deps,revision='1') for k,deps in
              [('doc',[]),('part',['doc']),('q',['part']),('other',[])]}
        for changed in [dict(base,doc=dict(revision='2')), {k:v for k,v in base.items() if k!='doc'}]:
            self.assertEqual(history.unchanged(base,changed,()),{'other'})
        self.assertEqual(history.unchanged(base,base,['doc']),{'other'})
        self.assertEqual(history.unchanged(base,base,()),base.keys())

    def test_reject_panel_changes(self):
        key='finance:demo'
        entry=dict(revision='a',uses={'attributed':True},payload={'title':'t','fields':[dict(text='a',heading='y')]})
        rows={'panel:'+key:entry}
        cards={key:('t',[('panel:0','y','a')],[])}
        self.assertTrue(history.compatible_panels({key:'a'},cards,rows))
        self.assertFalse(history.compatible_panels({key:'x'},cards,rows))
        entry['payload']['fields'][0]['text']='other'
        self.assertFalse(history.compatible_panels({key:'a'},cards,rows))

    def test_quote_roles(self):
        q=website('question:abc',dict(kind='question',payload=dict(title='?',text='',metadata=dict(answer='מקור')),
                                      revision='a'))
        orig=Passage('reviewed','o','108','הנתון היה 22.5% ב-03/04/2026. ההצעה מ-12/10/2024.', 'r')
        self.assertTrue(unified.checked('22.5%',[orig]))
        for fake in ('108','03/10/2026','22.4%', '12.5%', '22.5% [א](bad)'):
            self.assertFalse(unified.checked(fake,[orig]))
        self.assertTrue(unified.checked('22.5%',[orig,q]))
        self.assertFalse(unified.checked('23.5%',[orig,q]))
        self.assertTrue(unified.checked('מקור',[q]))
        self.assertFalse(unified.checked('a@city.co.il',[q]))

    def test_retired_page(self):
        state=dict(links={'a':dict(sources=[dict(sha='h',pages=[2])])},
                   superseded=[],model_access={'h':'grant'},retirements=[dict(retired=[['h',2]])])
        obj=dict(sha='h',physical=2,access='grant',anchors=search.anchors(state,'h',2))
        self.assertFalse(search.current_source(state,obj))

    @patch.object(unified.llm,'MODEL',answer_verifier.MODEL)
    def test_typed_sources(self):
        h=SimpleNamespace(rows={'k':{'origin':'historical_unlinked'}},snapshot='snap',
                          search=SimpleNamespace(edition={'edition':'e'}),guard=Mock())
        website=Passage('website','k','c','טקסט ישן','r')
        a=Passage('original','o1','א','שנה 2024','t',(('doc-x','hash',1),))
        b=Passage('reviewed','o2','ב','שנה 2023','u',(('doc-y','other',3),))
        response={'claims':[dict(refs=[1],text='טקסט ישן'),dict(refs=[2,3],text='2024 / 2023')], 'partial':False}
        verify=dict(claims={'1':dict(citations={'1':True},supported=True,relevant=True),
                            '2':dict(citations={'2':True,'3':True},supported=True,relevant=True)},complete=True)
        with patch.object(unified.llm,'chat',side_effect=[response,verify]):
            out=unified.compose(h,'?', [website,a,b],{})
        self.assertFalse(out['partial'])
        self.assertEqual(out['results'][0]['kind'],'website')
        self.assertNotIn('href',out['results'][0])
        self.assertIn('לפי האתר',out['statements'][0]['text'])
        self.assertEqual([q['ident'] for q in out['results'][1]['citations']],['doc-x','doc-y'])

    @patch.object(unified.llm,'MODEL',answer_verifier.MODEL)
    def test_missing_or_false_reference_does_not_escape(self):
        h=SimpleNamespace(guard=Mock())
        a=Passage('original','o','ט','שנה 2024','r',(('doc-x','hash',1),))
        for refs in [[0],[2],[True],['1'],[]]:
            with patch.object(unified.llm,'chat',return_value={'claims':[dict(refs=refs,text='2024')], 'partial':False}):
                self.assertFalse(unified.compose(h,'?',[a],{})['statements'])
        with patch.object(unified.llm,'chat',side_effect=[dict(claims=[dict(refs=[1],text='2024')],partial=False),
                                                             dict(claims={},complete=True)]):
            self.assertFalse(unified.compose(h,'?',[a],{})['statements'])

    def test_unsupported_scope_is_closed(self):
        combined=object.__new__(unified.Combined)
        combined.guard=Mock()
        combined.updated={}
        combined.history=SimpleNamespace(server=SimpleNamespace(records={},citations={}),legacy=Mock())
        combined.pool=Mock()
        for payload in (dict(scope='city',context={}),dict(scope='context',context={'pages':[['x',1]]}),
                        dict(scope='city',municipality='other'),dict(scope='city',record='x'),
                        dict(scope='context',context={'card':True}), dict(scope='context',context={'records':['x']}),
                        dict(scope='city',evidence='injected'),dict(scope='context',context={'doc':'d','page':True})):
            value=combined.answer(dict({'municipality':CITY,'query':'כללי'},**payload),{})
            self.assertFalse(value['statements'])
        combined.pool.gather.assert_not_called()
        combined.history.legacy.assert_not_called()

    def test_complete_context(self):
        q=SimpleNamespace(ids=set(),features=lambda x:(set(x.split()),0),total=2,
                          weights=dict(a=1,b=1))
        entries=[(score,Passage('original',text,'',text,'')) for score,text in
                 [(1.,'a'),(.99,'a'),(.8,'b')]]
        self.assertEqual([r.text for r in focus(q,entries,maximum=2)],['a','b'])
        self.assertFalse(focus(q,entries,budget=2))

if __name__=='__main__':
    unittest.main()
