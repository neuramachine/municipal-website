"""Archived text research is isolated from PDF locators and publication."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import archived_research as operator
from municipal_research.stories import web_snapshots as web,series,runtime
from municipal_research.contracts import encode,parse


def sample():
    return {x*64:dict(doc='doc-'+x*20,title=x,media='text/html',captured=None,
              url='https://katsrin.com/'+x,grant='grant',words={'1':'example','2':'second'}) for x in 'ab'}


def card(key='W1.1'):
    return dict(kind='answer',heading='כיצד?',body='הגשת בקשה',support=[key],basis='מקור',limits='')


class Session:
    job='job'
    def __init__(self,decisions):
        self.decisions=decisions
        self.traces=[]
    def ask(self,role,task,body,schema):
        self.traces.append(body)
        value=dict(items=self.decisions,reason='review')
        parse(encode(value),schema,legacy=False)
        return value
    def keep(self,k,value):
        return web.digest(value)


class WebsiteEvidence(unittest.TestCase):
    def test_operator_results_are_private_and_read_only(self):
        import content_actions
        request=dict(action='inspect',source='web')
        with patch.object(content_actions,'research_results') as verify:
            with self.assertRaises(ValueError):
                content_actions.act('simulation',request,owner=False)
            with self.assertRaises(ValueError):
                content_actions.act('live',request,owner=True)
            verify.assert_not_called()
            content_actions.act('simulation',request,owner=True)
            verify.assert_called_once_with('web')
        with self.assertRaises(ValueError):
            content_actions.research_results('unknown')

    def test_one_signed_connection_released_on_failure(self):
        with TemporaryDirectory() as tmp,patch.object(operator.jobs,'WORK',Path(tmp).resolve()):
            (operator.jobs.WORK/'content').mkdir()
            with operator.jobs.signed_connection():
                with self.assertRaises(operator.jobs.DispatchHeld):
                    with operator.jobs.signed_connection():
                        self.fail('Concurrent study')
            with operator.jobs.signed_connection():
                pass

    def test_startup_recovery_rejects_a_previously_recorded_attempt(self):
        with TemporaryDirectory() as tmp,patch.object(operator,'HOME',Path(tmp).resolve()):
            home=operator.HOME/'jobs'/'123'
            (home/'case').mkdir(parents=True)
            (home/'case/research.sqlite3').touch()
            with self.assertRaisesRegex(ValueError,'already recorded'),patch.object(operator.jobs,'worker') as worker:
                operator.finish_preflight(home)
            worker.assert_not_called()

    def setUp(self):
        self.body,self.proof=web.packet(sample())

    def test_exact_capture_and_section_never_become_an_invented_pdf(self):
        case=Session([])
        a=dict(cards=[card()])
        result=web.compare(case,self.body,self.proof,[a,deepcopy(a)])
        item,=result['cards']
        self.assertFalse(case.traces)
        self.assertFalse(item['publication'])
        original,=item['evidence']
        self.assertEqual(original['section'],1)
        self.assertIsNone(original['captured'])
        self.assertEqual(original['sha'],'a'*64)
        self.assertNotIn('physical',original)

    def test_only_disagreements_are_visible_to_adjudication(self):
        case=Session([dict(compared=['A2','B2'],take='B2',basis='checked')])
        result=web.compare(case,self.body,self.proof,[dict(cards=[card(),card('W2.1')]),
                 dict(cards=[card(),dict(card('W2.2'),body='פרט נוסף')])])
        self.assertEqual(len(result['cards']),2)
        self.assertEqual(set(case.traces[0]['proposals']),{'A2','B2'})
        self.assertEqual(result['cards'][1]['evidence'][0]['text'],'second')

    def test_disputed_omission_unknown_reference_and_ambiguous_choice_are_local(self):
        case=Session([dict(compared=['A2'],take='A2',basis='x')]*2)
        result=web.compare(case,self.body,self.proof,[dict(cards=[card(),card('W2.2'),card('W1.2')]),
                                                        dict(cards=[card()])])
        self.assertEqual(len(result['cards']),1)
        self.assertEqual(set(result['holds']),{'A2','A3'})
        self.assertFalse(web.valid(card('W1.0'),self.proof))
        self.assertFalse(web.valid(dict(card(),kind='relationship'),self.proof))

    def test_budget_and_format_are_separate_from_regular_pdf_discovery(self):
        desk=dict(archive_research=web.FORMAT,documents=sample(),deliveries=[list(sample())])
        self.assertEqual(series.capacity(desk,runtime.LIMITS)['turns'],3)
        for patching in (dict(archive_research='unknown'),dict(knowledge=1),dict(deliveries=[[]])):
            with self.assertRaises(ValueError):
                series.capacity(dict(desk,**patching),runtime.LIMITS)
        with self.assertRaises(ValueError):
            web.packet({'X':dict(next(iter(sample().values())),words={'1':'x'*27000})})
        with self.assertRaises(ValueError):
            operator.prepare(['X'],'')
        with self.assertRaises(ValueError):
            operator.capture(None,'../../not-a-hash')

    def test_no_grant_means_no_access(self):
        with patch.object(operator,'capture',side_effect=AssertionError):
            with self.assertRaises(ValueError):
                operator.prepare(['x','x'],'owner')
