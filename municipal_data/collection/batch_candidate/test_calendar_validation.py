"""Calendar syntax, source identity and independent reading regression tests."""
from copy import deepcopy
from unittest import TestCase

from . import agent_review, agent_source, information_dates
from .test_agent import run
from . import test_compact_review


class CalendarValidation(TestCase):
    def test_complete_literals(self):
        for stamp,printed in [
            ('2024-03-19','19 מארס 2024'), ('2023-08-13','13 לאוגוסט 2023'),
            ('2025-12-01','1 לדצמבר 2025'), ('2019-02-06','6\u200fפברואר,\u200f2019'),
            ('2019-03-31','\u200f31\u200fמרץ,\u200f2019'),
            ('2019-12-01','1\u200fדצמבר,\u200f2019'),
            ('2025-12-11','2025 \u200fחמישי 11 דצמבר\u200e'),
            ('2024-02-29','29 בפברואר,2024'), ('2024-02-29','29February,2024'),
            ('2024-03-19','19 مارس،2024'), ('2024-03-19','2024 יום שלישי 19 במרס')]:
            with self.subTest(printed=printed):
                self.assertTrue(information_dates.named_day(stamp,printed))
                self.assertTrue(agent_review.printed_day(stamp,printed,calendar_version=1))

    def test_no_reconstruction_or_conflicting_weekday(self):
        for printed in ('2025 חמישי 12 דצמבר','2025 רביעי 11 דצמבר','11 לנובמבר 2025',
                        '11 לדצמבר 25','2025','11 ... לדצמבר 2025','11 לדצמבר 2024',
                        '11 לדצמבר 2025 2026','11 לדצמבר ינואר 2025','דצמבר112025',
                        '11 מדצמבר 2025','2025 11 12','11 לDecember 2025'):
            with self.subTest(printed=printed):
                self.assertFalse(information_dates.named_day('2025-12-11',printed))
                self.assertFalse(agent_review.printed_day('2025-12-11',printed,calendar_version=1))
        self.assertFalse(information_dates.named_day('2023-02-29','29 לפברואר 2023'))

    def test_short_meeting_needs_a_separately_cited_valid_dateline(self):
        case=test_compact_review.CompactReview()
        case.setUp()
        p=dict(case.p,compact_review=4)
        token='2025 \u200fשלישי 10 יוני'
        p['excerpts']['1']='Meeting 12.06.25\n'+token
        a=case.answer
        obs=a['date_observations'][0]
        obs.update(printed='12.06.25',weekday='Thursday')
        next(f for f in a['findings'] if f['field']=='date')['printed']='12.06.25'
        a['date_observations'].append(dict(obs,printed=token,normalized='2025-06-10',
                                         function='document_dateline',century=True,weekday='Tuesday'))
        self.assertEqual(run(p,a)[0][1],'initial')
        p['calendar_version']=1
        self.assertEqual(run(p,a)[0][1],'independent')
        _,result=run(p,a,a)
        self.assertEqual(result['label']['dates'],{'meeting':'2025-06-12'})
        for change in (dict(weekday='Friday'),dict(printed='10 ליוני 2025'),
                       dict(normalized='2025-06-11'),dict(function='deadline'),dict(century=False)):
            bad=deepcopy(a)
            bad['date_observations'][1].update(change)
            self.assertEqual(run(p,bad)[0][1],'initial',change)
        for version in (2,True,None):
            self.assertFalse(agent_source.current(dict(p,calendar_version=version)))

    def test_screen_needs_citation_and_year_outside_scope(self):
        token='19 מארס 2024'
        data=dict(selected=[2025],complete=True,excerpts={'1':token})
        vote=dict(screen_vote='outside',role_type='committee_minutes',basis='meeting',
                  stamp='2024-03-19',printed=token,ref='1',reason='Meeting dateline')
        self.assertIsNone(information_dates.outside_vote(data,vote))
        check=lambda d:information_dates.outside_vote(d,vote,calendar_version=1)
        self.assertEqual(check(data)['date'],'meeting:2024-03-19')
        self.assertIsNone(check(dict(data,selected=[2024])))
        self.assertIsNone(check(dict(data,excerpts={'1':'19 מרץ 2024'})))
