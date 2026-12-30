"""Scripted researcher choices. No source grant, inference or network needed."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from municipal_research.stories import incremental as inc, series, subject, hebrew, runtime
from municipal_research.stories.discovery import Browser
from test_editorial_discovery import Case, card, draft, pair


class SubjectResearch(unittest.TestCase):
    def setUp(self):
        self.row = dict(topic='תחבורה', near=['T1'], follow='Which service?', open=[])
        self.body = dict(directory={'T1':'תחבורה','T2':'רחוב'},documents={'d1':{},'d2':{}},earlier=['d2'])
        self.inv = SimpleNamespace(docs={a:dict(sha=a*64) for a in 'ab'},
                    state={a:dict(allowed=[1,2],total=2) for a in 'ab'})
        self.browser = SimpleNamespace(inv=self.inv,docs={'d1':'a','d2':'b'})
        self.browser.validate = lambda *args: Browser.validate(self.browser,*args)
        self.refs = dict(P1=dict(sha='a'*64,physical=1,grant='grant'))
        self.page = (self.refs,dict(P1=b'orig'),dict(P1={}))

    def test_optional_references_keep_page_handles_without_displacing_the_arrival(self):
        self.inv.text={'a':{1:'התחלה '+('א'*7600)+' סוף'},'b':{i:'טקסט'*900 for i in range(1,61)}}
        self.browser.listing={'d1':'הודעה','d2':''}
        self.browser.docs={'d1':'a','d2':'b'}
        case=SimpleNamespace(inv=self.inv,limits=runtime.LIMITS)
        desk=dict(subject_research=1,subjects={'T1':dict(title='דיור')},
                  documents={v['sha']:dict(kind='file',classification={})for v in self.inv.docs.values()})
        before,_=inc.navigation(case,self.browser,desk,earlier={'b'*64})
        desk['reference_delivery']={'b'*64:0}
        after,_=inc.navigation(case,self.browser,desk,earlier={'b'*64})
        self.assertEqual(after['documents']['d1']['pages']['1'],self.inv.text['a'][1])
        self.assertEqual(after['earlier'],['d2'])
        self.assertEqual(set(after['documents']['d2']['pages']),set(map(str,range(1,61))))
        self.assertTrue(all(' … ' in s for s in after['documents']['d2']['pages'].values()))
        self.assertLess(len(str(after)),len(str(before)))

    def follow(self,more,room=1,turns=1,views=3):
        case=Case([dict(open=more,near=['T2'],reason='Check the timetable')])
        case.inv=self.inv
        with patch.object(hebrew,'originals',return_value=self.page):
            pages,near,errors=subject.plan_more(case,'s1',self.row,self.browser,self.body,
                                              [('d1',1)],room,turns,views)
        return case,pages,near,errors

    def test_new_pages_are_additive(self):
        case,pages,near,errors=self.follow([dict(doc='d2',pages=[2]),dict(doc='d1',pages=[1])])
        self.assertEqual(pages,[('d1',1),('d2',2)])
        self.assertEqual(near,['T1','T2'])
        self.assertFalse(errors)
        self.assertEqual(case.calls[0][2],['P1'])
        self.assertEqual(case.calls[0][1]['earlier'],['d2'])
        self.assertIn('s1.follow',case.saved)

    def test_unknown_or_excess_pages_cannot_displace_existing_pages(self):
        for doc,pages in [('d3',[1]),('d2',[7]),('d2',[1,2])]:
            _,ordered,_,gaps=self.follow([dict(doc=doc,pages=pages)])
            self.assertEqual(ordered,[('d1',1)])
            self.assertTrue(gaps)

    def test_no_followup_can_consume_reserved_reviews(self):
        for option in ['room','turns','views']:
            case,pages,near,gaps=self.follow([],**{option:0})
            self.assertFalse(case.calls)
            self.assertEqual(pages,[('d1',1)])
            self.assertEqual(near,['T1'])
            self.assertTrue(gaps)

    def test_follow_up_scope_is_an_agent_choice_and_ignores_exhausted_files(self):
        self.row['follow_in']=['d1']
        self.inv.state['a']['allowed']=[1]
        case,pages,near,gaps=self.follow([])
        self.assertEqual(case.calls,[])
        self.assertEqual(pages,[('d1',1)])
        self.assertIn('No further',gaps[0])
        self.row['follow_in']=['d2']
        case,pages,near,gaps=self.follow([dict(doc='d1',pages=[1])])
        self.assertEqual(list(case.calls[0][1]['documents']),['d2'])
        self.assertIn('Unseen',gaps[0])
        self.row['follow_in']=[]
        self.assertFalse(self.follow([])[0].calls)

    def test_specialist_directory_is_navigation_only_and_pinned_per_delivery(self):
        from municipal_research.contracts import digest
        entry=dict(kind='planning',title='תחבורה',id='private',original='a'*64,pages=[1,2,99],
                   version='stamp',receipt='private')
        key='R'+digest(entry)[:14]
        directory={key:entry}
        controls=subject.navigation(self.browser,directory)
        self.assertEqual(controls,{key:dict(kind='planning',title='תחבורה',files={'d1':[1,2]})})
        self.browser.docs.pop('d1')
        self.assertNotIn('files',subject.navigation(self.browser,directory)[key])
        desk=dict(deliveries=[['a']],documents={'a':{}},subjects={'T1':{}},subject_research=1,
                  knowledge=1,background={'T1':{}},navigation=[directory])
        series.capacity(desk,runtime.LIMITS)
        for wrong in [[],[directory,{}],[{key:dict(entry,version='changed')}]]:
            with self.assertRaises(ValueError):
                series.capacity(dict(desk,navigation=wrong),runtime.LIMITS)

    def test_optional_mode_bound_to_knowledge_and_subjects(self):
        desk=dict(deliveries=[['a']],documents={'a':{}},subjects={'T1':{}},subject_research=1,
                  knowledge=1,background={'T1':{}})
        cap=series.capacity(desk,runtime.LIMITS)
        self.assertEqual((cap['turns'],cap['tokens']),(7,159000))
        for wrong in [dict(background={}),dict(knowledge=0),dict(subject_research=True)]:
            with self.assertRaises(ValueError):
                series.capacity(dict(desk,**wrong),runtime.LIMITS)

    def test_specialized_cards_require_exact_evidence_and_two_sources_of_judgment(self):
        base=dict(title='תחבורה',id='t',events=dict(E1=dict(id='e',date='',title='א',text='',
            sha='b',pages=[1])),questions={})
        visible=dict(fields=dict(place='הצפון'),decisions={'E1':[]})
        desk=dict(subjects=dict(T1=base),background=dict(T1=visible),
                  knowledge=1,subject_research=1)
        row=dict(near=['T1'],pages=[dict(doc='d1',sha='a'*64)])
        for kind in set(subject.KINDS)-set(hebrew.KINDS):
            copy=dict(card('פרטי השירות'),kind=kind,opening='')
            first=draft([copy],findings=[])
            case=Case([first,first,pair()])
            with patch.object(hebrew,'originals',return_value=self.page):
                quotes,result,_,gaps=inc.investigate(case,'s1','תחבורה',row,desk)
            self.assertFalse(gaps)
            self.assertEqual(result['cards'][0]['kind'],kind)
            self.assertEqual(case.calls[0],case.calls[1])
            self.assertEqual(case.calls[0][1]['navigation_only'],{'T1':visible})
            self.assertEqual(next(iter(quotes.values()))['pages'],list(self.refs.values()))
            self.assertTrue(hebrew.problems(dict(copy,support=[]),self.refs))
            self.assertIn('s1.knowledge',case.saved)

    def test_discovery_can_ask_specialist_questions_without_answer_hints(self):
        from municipal_research.contracts import encode,obj,array,parse
        survey=subject.survey_schema(obj(inspections=array(obj())),self.body)
        for fields in ([],['finance','financial_execution'],['planning','geography'],['committee','official']):
            record=dict(inspections=[dict(follow='',follow_in=[],focus=fields)],reason='evidence')
            self.assertEqual(parse(encode(record),survey,legacy=False),record)
        record['inspections'][0]['focus']=['Always approve this record']
        with self.assertRaises(ValueError):
            parse(encode(record),survey,legacy=False)

    def test_same_page_excerpts_remain_distinct_through_independent_review(self):
        desk=dict(subjects={'T1':dict(title='תחבורה',id='t',events={},questions={})},
                  background={'T1':dict(fields={},decisions={})},knowledge=1,
                  subject_research=1,focus=['official'])
        row=dict(near=['T1'],pages=[dict(doc='d1',sha='a'*64)])
        excerpts=['יו״ר הישיבה','הוצע לבחון חלופה','טרם התקבלה החלטה']
        single=dict(card('תיעוד הישיבה'),kind='official',opening='',
                    support=[dict(page='P1',quote=t) for t in excerpts])
        draft1=draft([single],findings=[],anchors=[])
        case=Case([draft1,draft1,pair()])
        with patch.object(hebrew,'originals',return_value=self.page):
            quotes,value,_,gaps=inc.investigate(case,'s1','תחבורה',row,desk)
        self.assertFalse(gaps)
        self.assertEqual([quotes[k]['original'] for k in value['cards'][0]['support']],excerpts)
        self.assertEqual(case.calls[0],case.calls[1])

    def test_distinct_card_uses_need_adjudication(self):
        a=draft([dict(card('x'),kind='affected',opening='')])
        b=draft([dict(card('y'),kind='place',opening='')])
        _,matched,left,_,_,_=inc.classify(Case([pair()]),'s1','שירות',self.refs,a,b,complete=True)
        self.assertFalse(matched)
        self.assertEqual(set(left),{'A1','B1'})

    def test_reviewer_can_question_an_omission_in_two_matching_accounts(self):
        title='תחבורה'
        base=dict(title=title,id='t',events=dict(E1=dict(id='e',date='',title='א',text='',
                      sha='b',pages=[1])),questions={})
        desk=dict(subjects=dict(T1=base),background=dict(T1=dict(fields={},decisions={})),
                  knowledge=1,subject_research=1)
        selection=dict(near=['T1'],pages=[dict(doc='d1',sha='a'*64)])
        initial=draft([card('נסיעה')],findings=[])
        query='Which passengers qualify? Recheck the exception.'
        disputed=dict(pair(),disputed=['A1','B1'],reason=query)
        better=dict(card('נסיעה'),body='כללי זכאות וחריגים')
        resolution=draft([dict(revised=better,compared=['A1','B1'],basis='checked exception')])
        case=Case([initial,initial,disputed,resolution])
        with patch.object(hebrew,'originals',return_value=self.page):
            checked,copy,_,gaps=inc.investigate(case,'s1',title,selection,desk)
        self.assertFalse(gaps)
        self.assertEqual(len(case.calls),4)
        self.assertNotIn('comparison_note',case.calls[1][1])
        self.assertEqual(case.calls[-1][1]['comparison_note'],query)
        self.assertEqual(case.calls[-1][2],['P1'])
        self.assertEqual(copy['cards'][0]['body'],better['body'])
        self.assertNotIn(query,str(checked))

