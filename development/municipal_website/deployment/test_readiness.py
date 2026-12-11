from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from readiness import question_data, resident_sources


PDF = b'%PDF-fixture for the archive hash check'
DIGEST = sha256(PDF).hexdigest()
DOC = 'doc-' + DIGEST[:20]


def saved_questions():
    return {
        'records': [{'id': 'council-decision'}],
        'events': {'audit-source': {'record': None, 'source': {'sha': DIGEST}}},
        'web': [],
        'questions': [{'city': 'fixture-city', 'id': 'supporting-question',
                       'parts': [{'text': 'Reviewed answer', 'refs': ['audit-source']}],
                       'citations': ['audit-source'], 'records': ['council-decision']}],
        'menu_questions': [
            {'city': 'fixture-city', 'kind': 'question', 'id': 'supporting-question', 'detail': {}},
            {'city': 'fixture-city', 'kind': 'comparison-question', 'id': 'audit-card',
             'records': ['council-decision'], 'detail': {'answer': 'Compare the processing times.',
                'sources': [{'sha': DIGEST}], 'parts': [['question', 'supporting-question']]}},
        ],
    }


class ReadinessTests(unittest.TestCase):
    def test_audit_source_does_not_need_a_council_record(self):
        digests, summary = question_data(saved_questions())
        self.assertEqual(digests, {DIGEST})
        self.assertEqual(summary['menu_entries'], 2)

    def test_missing_supporting_entry_blocks_readiness(self):
        data = saved_questions()
        data['questions'][0]['id'] = 'unrelated-question'
        with self.assertRaisesRegex(RuntimeError, 'audit-card: linked answer supporting-question'):
            question_data(data)

    def test_title_only_card_blocks_readiness(self):
        data = saved_questions()
        data['menu_questions'][1]['detail'] = {}
        with self.assertRaisesRegex(RuntimeError, 'audit-card: answer text is missing'):
            question_data(data)

    def test_explicit_unavailable_state_is_counted(self):
        data = saved_questions()
        data['menu_questions'][1]['detail'] = {'awaiting_source_review': True}
        self.assertEqual(question_data(data)[1]['awaiting_source_review'], 1)

    def test_unavailable_saved_question_cannot_expose_an_answer(self):
        data = saved_questions()
        marked = data['menu_questions'][0]
        marked['detail'] = {'awaiting_source_review': True}
        with self.assertRaisesRegex(RuntimeError, 'unavailable menu entry exposes a saved answer'):
            question_data(data)
        data['menu_questions'][1]['detail'] = {'awaiting_source_review': True}
        data['questions'][0]['id'] = 'other-question'
        self.assertEqual(question_data(data)[1]['awaiting_source_review'], 2)

    def test_missing_audit_pdf_blocks_readiness(self):
        with TemporaryDirectory() as directory:
            archive = Path(directory) / 'official-sources.zip'
            with ZipFile(archive, 'w'):
                pass
            with self.assertRaisesRegex(RuntimeError, 'missing from the release archive'):
                resident_sources(archive, {DOC: DIGEST}, {DIGEST})

    def test_source_bytes_must_match_the_registered_hash(self):
        with TemporaryDirectory() as directory:
            archive = Path(directory) / 'official-sources.zip'
            with ZipFile(archive, 'w') as sources:
                sources.writestr(DOC + '.pdf', PDF)
            resident_sources(archive, {DOC: DIGEST}, {DIGEST})
            with ZipFile(archive, 'w') as sources:
                sources.writestr(DOC + '.pdf', PDF + b'changed')
            with self.assertRaisesRegex(RuntimeError, 'differs from its registered hash'):
                resident_sources(archive, {DOC: DIGEST}, {DIGEST})
