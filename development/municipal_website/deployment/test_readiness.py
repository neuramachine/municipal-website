from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from readiness import (BASEMAPS, CITY, district_tile, govmap_parity,
                       coverage_differences, question_coverage, question_data, resident_citation_routes, resident_sources, run,
                       verify_public_sources)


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


class DistrictMapTests(unittest.TestCase):
    origin = 'http://127.0.0.1:31988'
    street = BASEMAPS + 'backgroundMaps/streets_and_buildings_9_2026/12/1/2.png'
    aerial = BASEMAPS + 'tms/orto2025me_update/12/1/2.jpg'

    def tile(self):
        request = Mock(url=self.street, method='GET', resource_type='image', headers={})
        request.frame.url = 'https://www.govmap.gov.il/viewer'
        request.response.return_value = Mock(ok=True, headers={'content-type': 'image/png'})
        return request

    def test_only_provider_images_and_credential_free_local_probes_are_allowed(self):
        request = self.tile()
        self.assertEqual(district_tile(request, self.origin), 0)
        request.url = self.aerial
        self.assertEqual(district_tile(request, self.origin), 1)
        request.resource_type = 'fetch'
        self.assertIsNone(district_tile(request, self.origin))
        request.frame.url = self.origin + '/govmap-focus.html?layout=inline'
        self.assertEqual(district_tile(request, self.origin), 'probe')
        for field, value in [('method', 'POST'), ('resource_type', 'script'), ('headers', {'cookie': 'x'}),
                             ('headers', {'authorization': 'x'}), ('url', self.street + '?secret=x'),
                             ('url', BASEMAPS + 'api/other'), ('url', self.street.replace('.il/', '.il.test/'))]:
            with self.subTest(field=field), patch.object(request, field, value):
                self.assertIsNone(district_tile(request, self.origin))

    def test_district_outage_and_one_native_return_are_separate(self):
        for mode in ('offline', 'return', 'no new image', 'stays local', 'wrong provider'):
            with self.subTest(mode=mode):
                page, request = Mock(), self.tile()
                frame = Mock(url=self.origin + '/govmap-focus.html', child_frames=[request.frame])
                page.frames = [frame]
                local = dict(status='rendered', provider='local', drawn=True, background=0, health=None)
                native = dict(local, provider='govmap', health='reachable')
                back = page.frame_locator.return_value.locator.return_value
                back.inner_text.return_value = 'חזרה ל־GovMap'
                frame.evaluate.side_effect = [native if mode == 'wrong provider' else local,
                                              local if mode == 'stays local' else native]
                # No image from the abandoned viewer may count on Return.
                page.goto.side_effect = lambda *a, **kw: page.on.call_args.args[1](request)
                if mode == 'return':
                    back.click.side_effect = lambda: page.on.call_args.args[1](request)
                with patch('readiness.monotonic', side_effect=[0, 1, 2, 26]):
                    if mode in ('offline', 'return'):
                        govmap_parity(page, self.origin, offline=mode == 'offline')
                    else:
                        with self.assertRaisesRegex(RuntimeError, 'District 12'):
                            govmap_parity(page, self.origin, offline=mode == 'wrong provider')
                self.assertEqual(back.click.call_count, int(mode not in ('offline', 'wrong provider')))

    def test_render_needs_matching_download_and_healthy_viewer(self):
        for mode in ('valid', 'offline', 'local', 'old frame', 'aerial', 'undrawn', 'probe', 'html', 'failed'):
            with self.subTest(mode=mode):
                page, request = Mock(), self.tile()
                frame = Mock(url=self.origin + '/govmap-focus.html')
                frame.child_frames = [Mock() if mode == 'old frame' else request.frame]
                frame.evaluate.return_value = dict(status='rendered', provider='local' if mode == 'local' else 'govmap',
                                                   drawn=mode != 'undrawn', background=int(mode == 'aerial'),
                                                   health='failed' if mode == 'offline' else 'reachable')
                if mode == 'probe':
                    request.resource_type, request.frame = 'fetch', frame
                if mode == 'html':
                    request.response.return_value.headers = {'content-type': 'text/html'}
                request.response.return_value.ok = mode != 'failed'
                page.frames = [frame]
                page.goto.side_effect = lambda *a, **kw: page.on.call_args.args[1](request)
                with patch('readiness.monotonic', side_effect=[0, 1, 26]):
                    if mode == 'valid':
                        govmap_parity(page, self.origin)
                    else:
                        with self.assertRaisesRegex(RuntimeError, 'District 12'):
                            govmap_parity(page, self.origin)
                page.remove_listener.assert_called_once_with(*page.on.call_args.args)


class ReadinessTests(unittest.TestCase):
    def test_resident_parity_blocks_unapproved_catalog_entries(self):
        reference = {'catalog_ids': [DOC], 'approved_additional_catalog_ids': []}
        with self.assertRaisesRegex(RuntimeError, 'Source catalog differs'):
            verify_public_sources('http://127.0.0.1:29070', reference, {DOC: DIGEST, 'extra': DIGEST})

    def test_served_source_catalogue_must_match_the_manifest(self):
        reference = {'catalog_ids': [DOC], 'approved_additional_catalog_ids': []}
        with patch('readiness.packing_parity.catalogue_ids', return_value={'doc-wrong'}):
            with self.assertRaisesRegex(RuntimeError, 'served source catalogue differs'):
                verify_public_sources('http://127.0.0.1:29070', reference, {DOC: DIGEST})

    def test_valid_subset_still_fails_if_questions_disappear_from_either_menu_or_decision(self):
        reference = {'menu_questions': [
            {'city': CITY, 'kind': 'question', 'id': 'resident-card', 'audience': 'resident', 'title': 'Resident question'},
            {'city': CITY, 'kind': 'question', 'id': 'decision-card', 'audience': 'decision', 'title': 'Decision question'},
        ], 'questions': [
            {'city': CITY, 'id': 'decision-card', 'title': 'Decision question', 'records': ['district']},
        ]}
        expected = question_coverage(reference)
        deployed = question_coverage({'menu_questions': [], 'questions': []})
        changes = coverage_differences(expected, deployed, {'district'})
        self.assertEqual(changes['menus']['resident']['missing'], ['question:resident-card'])
        self.assertEqual(changes['menus']['decision']['missing'], ['question:decision-card'])
        self.assertEqual(changes['decisions']['district']['missing'], ['decision-card'])
        self.assertFalse(coverage_differences(expected, expected, {'district'})['decisions'])

    def test_coverage_reports_title_edits_and_audience_changes(self):
        expected = {'menus': {'resident': {'question:one': 'Original'}, 'decision': {'question:two': 'Second'}},
                    'unavailable': {'resident': [], 'decision': []}, 'linked_answers': {}}
        deployed = {'menus': {'resident': {'question:one': 'Edited', 'question:two': 'Second'}, 'decision': {}},
                    'unavailable': {'resident': ['question:one'], 'decision': []}, 'linked_answers': {}}
        differences = coverage_differences(expected, deployed, set())
        self.assertEqual(differences['menus']['resident']['changed_titles'], ['question:one'])
        self.assertEqual(differences['menus']['resident']['changed_availability'], ['question:one'])
        self.assertEqual(differences['menus']['resident']['extra'], ['question:two'])
        self.assertEqual(differences['menus']['decision']['missing'], ['question:two'])

    def test_valid_candidate_is_rejected_before_browser_when_a_menu_entry_is_missing(self):
        data = saved_questions()
        for row in data['questions']:
            row.update(city=CITY, title='Supporting question')
        for row in data['menu_questions']:
            row.update(city=CITY, audience='decision', title=row['id'])
        reference = question_coverage(data)
        data['menu_questions'].pop()
        with (patch('readiness.urlopen', return_value=BytesIO(json.dumps(data).encode())),
              patch('readiness.browser_checks') as browser):
            with self.assertRaisesRegex(RuntimeError, 'Released question coverage differs'):
                run('http://127.0.0.1:8769', reference=reference)
            browser.assert_not_called()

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

    def test_reviewed_map_source_is_verified_as_archived_json(self):
        body = b'{"type":"FeatureCollection","features":[]}'
        digest = sha256(body).hexdigest()
        ident = 'doc-' + digest[:20]
        with TemporaryDirectory() as directory:
            archive = Path(directory) / 'official-sources.zip'
            with ZipFile(archive, 'w') as sources:
                sources.writestr(ident + '.json', body)
            resident_sources(archive, {ident: digest}, {digest})

    def test_citation_link_must_target_the_archived_copy(self):
        another_digest = 'a' * 64
        another_doc = 'doc-' + another_digest[:20]
        approved = {DOC: DIGEST, another_doc: another_digest}
        resident_citation_routes({'source_copies': {DIGEST: DOC, another_digest: another_doc}}, approved)
        with self.assertRaisesRegex(RuntimeError, 'Saved citation links differ'):
            resident_citation_routes({'source_copies': {DIGEST: another_doc, another_digest: DOC}}, approved)
