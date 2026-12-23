"""Withdrawn documents must stay out of specialist results, including joined permits."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from construction import Construction
from reviewed_pdfs import ReviewedPDFs, evidence


class HiddenCatalog(TestCase):
    def setUp(self):
        self.catalog = SimpleNamespace(web=SimpleNamespace(hidden={'withdrawn'}), rows={},
                                       source=Mock(side_effect=AssertionError('Unexpected source access')))
        self.pdfs = ReviewedPDFs(None, '')
        self.building = Construction(None)
        self.pdfs.construction = self.building

    def add(self, doc, kind, permit='78'):
        row = dict(doc=doc, permit=permit, kind=kind, lot='77', scope='גינה ציבורית',
                   body=doc, units=0, condition='', application='12')
        self.building.rows.append(row)
        self.building.groups[permit].append(row)

    def test_only_hidden_match_does_not_take_over_another_search(self):
        self.add('withdrawn', 'permit')
        self.pdfs.records = [dict(doc='withdrawn', permit={'number':'78'})]
        self.assertIsNone(self.pdfs.lookup('מה הוחלט לגבי היתר 78?', self.catalog, project=True))

    def test_no_hidden_companion_on_ambiguous_or_outcome_queries(self):
        self.add('withdrawn', 'start')
        self.add('current', 'permit')
        def collect(catalog, row, *args):
            return [row['doc']]
        lookup = lambda: self.building.lookup('מתי הסתיימו העבודות לפי היתר 78', str, self.catalog, collect)
        self.assertEqual(lookup(), ['current'])
        self.catalog.web.hidden.clear()
        self.assertEqual(lookup(), ['withdrawn', 'current'])

    def test_only_current_permit_can_claim_number(self):
        self.add('public', 'permit')
        self.pdfs.records = [dict(doc='withdrawn', permit={'number':'78'})]
        with patch('reviewed_pdfs.evidence', return_value=[{}]) as emit:
            self.pdfs.lookup('מה כולל היתר 78', self.catalog)
        self.assertEqual(emit.call_args.args[1]['doc'], 'public')

    def test_withdrawn_approval_does_not_make_an_older_budget_current(self):
        def approval(doc, year):
            return dict(doc=doc, letter=dict(year=year, date=f'01.01.{year}', approved=True,
                                             actual=False, update=0))
        self.pdfs.records = [approval('available', 2016), approval('withdrawn', 2017)]
        with patch('reviewed_pdfs.financial', return_value=['available']) as emit:
            self.assertEqual(self.pdfs.lookup('מה התקציב הנוכחי', self.catalog), [])
            self.assertEqual(self.pdfs.lookup('מה התקציב לשנת 2017', self.catalog), [])
            emit.assert_not_called()
            self.assertEqual(self.pdfs.lookup('מה התקציב לשנת 2016', self.catalog), ['available'])

    def test_stale_match_is_checked_again_at_the_point_of_use(self):
        row = dict(doc='withdrawn', sha='123', title='letter', status='metadata_only', pages=[1])
        self.catalog.rows[row['doc']] = dict(sha256='123', media_type='application/pdf',
                                             title='letter', retrieval_status='metadata_only')
        self.assertEqual(evidence(self.catalog, row, 1, 'text'), [])
        self.catalog.source.assert_not_called()

    def test_unbound_records_cannot_intercept_a_vote_or_replace_the_latest_approval(self):
        def approval(year):
            return dict(letter=dict(year=year, date=f'01.02.{year}', approved=True,
                                    actual=False, update=0))
        self.pdfs.municipality = 'עיר נחל'
        self.pdfs.records = [dict(approval(2018), doc='available'), approval(2019),
                             dict(permit={'number':'85'})]
        with patch('reviewed_pdfs.financial') as emit:
            self.assertIsNone(self.pdfs.lookup('מה החליטה המועצה על התקציב לשנת 2019', self.catalog))
            self.assertIsNone(self.pdfs.lookup('מה כולל היתר 85', self.catalog))
            self.assertEqual(self.pdfs.lookup('מה התקציב לשנת 2019', self.catalog), [])
            self.assertEqual(self.pdfs.lookup('מה התקציב הנוכחי', self.catalog), [])
            emit.assert_not_called()
        self.catalog.source.assert_not_called()
