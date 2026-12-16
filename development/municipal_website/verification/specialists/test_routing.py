"""Provider contract checks. No model, network or municipality data required."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from municipal_directory import Directory
from research_index import ResearchIndex, Resolution, resolution


class RoutingTests(TestCase):
    def setUp(self):
        self.index = index = ResearchIndex.__new__(ResearchIndex)
        index.enrichment = SimpleNamespace(pointers={})
        index.catalog = Mock()
        index.ranked_pages = Mock(return_value=[dict(unit='original', ident='page')])
        for provider in ('tenders', 'pdfs', 'services', 'directory'):
            obj = Mock(municipality='עיר אגם')
            obj.lookup.return_value = None
            setattr(index, provider, obj)

    def test_direct_and_protected_results_are_terminal(self):
        for provider, direct, card in [('tenders','official_tender','tender_result'),
                                       ('pdfs','official_pdf','pdf_result'),
                                       ('services','official_service','service_result'),
                                       ('directory','official_contact','directory_result')]:
            lookup = getattr(self.index, provider).lookup
            for hits, outcome in [([], Resolution.ABSTAIN), ([dict(unit=card)], Resolution.ABSTAIN),
                                  ([dict(unit=direct)], Resolution.DIRECT)]:
                lookup.return_value = hits
                self.assertEqual(resolution(hits), outcome)
                self.assertEqual(self.index.query('question', []), hits)
            lookup.return_value = None
        self.index.ranked_pages.assert_not_called()

    def test_conflicting_excerpts_stop_before_ranking(self):
        self.index.enrichment.pointers['subject'] = [('a','sha',1,'x'),('b','sha',1,'y')]
        self.assertEqual(self.index.query('subject', []), [])
        self.index.tenders.lookup.assert_not_called()
        self.index.ranked_pages.assert_not_called()

    def test_incidental_title_and_protected_identity(self):
        directory = self.index.directory = Directory.__new__(Directory)
        directory.municipality = 'עיר אגם'
        directory.entries = [(dict(department='אגף', fields={'name':'אור לוי'}), [], True)]
        for q in ('מי מנהל אגף אחר בעיר אגם?', 'מה הטלפון של מנהל אגף אחר?',
                  'מי אור לוי מנהל האגף?', 'מי היה מנהל האגף בשנת 2022?'):
            self.assertEqual(self.index.query(q, []), [])
        self.index.ranked_pages.assert_not_called()
        q = 'מי מקבל את מסמכי המיזם לפני אישור מנהל האגף?'
        self.assertEqual(self.index.query(q, []), self.index.ranked_pages.return_value)
        self.index.ranked_pages.assert_called_once_with(q, [], None)

    def test_topic_is_not_a_claim_or_a_veto(self):
        topic = [dict(unit='service_result', ident='topic', topic_only=True)]
        self.index.services.lookup.return_value = topic
        self.assertEqual(self.index.query('question', []), self.index.ranked_pages.return_value)
        self.index.ranked_pages.return_value = []
        self.assertEqual(self.index.query('question', []), topic)
        self.index.directory.lookup.return_value = []
        self.assertEqual(self.index.query('question', []), [])
        self.assertEqual(self.index.ranked_pages.call_count, 2)

    def test_hidden_conflict_cannot_become_a_search(self):
        self.index.web = Mock(hidden={'old'})
        self.index.tenders.lookup.return_value = [dict(unit='tender_result', ident='old')]
        self.assertEqual(self.index.query('question', []), [])
        self.index.ranked_pages.assert_not_called()
