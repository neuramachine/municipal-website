"""Historical Word screening uses complete print text and independent evidence."""
import json
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import agent, agent_source as source, information_dates as dates
from .test_workspace import units, payload, run


class WordScreen(TestCase):
    def setUp(self):
        p=units('Council meeting 12.06.2019','Historical report')
        p.update(format='.docx',focused_review=1,unit_delivery=1)
        del p['literal_cells']
        p['coverage']['pages']=30
        p['images']={f'p{i}.image':dict(page=i) for i in range(1,31)}
        pages={str(i):'Historical material' for i in range(1,31)}
        pages['1']=p['excerpts']['1']
        pages['30']='Appendix to meeting 12.06.2019'
        self.screen=dict(pages=pages,views=['p1.image','p30.image'])
        self.old=deepcopy(p)
        with patch.object(source,'word_screen',return_value=self.screen):
            source.seal_scope(p,1,item={'id':1})
        self.p=p
        self.vote=dict(screen_vote='outside',role_type='council_minutes',basis='meeting',
                       stamp='2019-06-12',printed='12.06.2019',ref='1',reason='Only historical decisions')

    def test_two_independent_checks_before_exclusion(self):
        first,_=run(self.p)
        second,_=run(self.p,self.vote)
        for step,role in [(first,'initial'),(second,'independent')]:
            self.assertEqual(step[1],role)
            self.assertEqual(step[2]['max_output_tokens'],512)
            self.assertEqual(payload(step)['excerpts'],self.screen['pages'])
            self.assertNotIn(self.vote['reason'],str(step))
            for mode in ('codex','standard','8h'):
                content=agent.for_transport(self.p,step[2],mode)['input'][0]['content']
                self.assertEqual([v['text'] for v in content[1::2]],self.screen['views'])
        step,result=run(self.p,self.vote,self.vote)
        self.assertIsNone(step)
        self.assertEqual(result['state'],'skipped')
        self.assertFalse(result['merge_authorized'])

    def test_uncertainty_restarts_normal_coverage(self):
        normal=run(self.old)[0]
        for answers in [({'screen_vote':'review'},),({'invalid':'bad response'},),
                        (dict(self.vote,stamp='2018-06-12'),),
                        (self.vote,dict(self.vote,screen_vote='review')),
                        (self.vote,dict(self.vote,ref='30'))]:
            step,result=run(self.p,*answers)
            self.assertIsNone(result)
            self.assertEqual(step[1],'initial')
            self.assertEqual(payload(step)['missing_coverage'],payload(normal)['missing_coverage'])
            self.assertNotIn(self.vote['reason'],str(step))
        self.screen['pages']['2']='12.06.2019'
        self.assertIsNone(dates.outside_vote(payload(run(self.p)[0]),dict(self.vote,ref='2')))
        self.screen['pages']['1']='12.06.19'
        self.assertIsNone(dates.outside_vote(payload(run(self.p)[0]),dict(self.vote,printed='12.06.19')))

    def test_in_scope_or_missing_material_bypasses_screen(self):
        for key in ('native','print','missing','optional'):
            p=deepcopy(self.p)
            if key=='native':
                p['excerpts']['2']='Extended through 2024'
            elif key=='print':
                p['word_screen']['pages']['30']='Amended in 2024'
            elif key=='missing':
                del p['word_screen']['pages']['29']
            else:
                p['require_year']=False
            self.assertIn('missing_coverage',payload(run(p)[0]))

    def test_historical_seals_and_warnings_keep_full_review(self):
        for fields in ({},{'date_relevance':1},{'date_warnings':[2]},{'meeting_candidates':[1]}):
            p=dict(self.old,**fields)
            original=deepcopy(p)
            source.seal_scope(p,1,previous=original if len(fields)==0 or 'date_relevance' in fields else None)
            self.assertNotIn('word_screen',p)

    def test_optional_print_failure_and_single_group_keep_normal_reading(self):
        for count in (source.MAX_VIEWS,source.MAX_VIEWS+1):
            p=deepcopy(self.old)
            p['coverage']['pages']=count
            with patch.object(source,'word_screen',side_effect=ValueError('Unusable print')) as screen:
                source.seal_scope(p,1,item={'id':1})
                self.assertEqual(screen.called,count>source.MAX_VIEWS)
                self.assertNotIn('word_screen',p)
        with patch.object(source,'word_screen',side_effect=ValueError('Changed print')):
            with self.assertRaisesRegex(ValueError,'Changed print'):
                source.seal_scope(deepcopy(self.old),1,previous=self.p,item={'id':1})

    def test_missing_or_untrusted_date_cannot_exclude(self):
        brief=payload(run(self.p)[0])
        for change in (dict(basis='issued'),dict(printed='12.06.18'),dict(stamp='2024-06-12'),
                       dict(reason=' '),dict(role_type='financial_report')):
            answer=agent.decode(json.dumps(dict(self.vote,**change)),self.p['agent_policy'],
                                wire=dates.screen_schema(brief))
            self.assertIsNone(dates.outside_vote(brief,answer))
            self.assertIn('missing_coverage',payload(run(self.p,answer)[0]))
