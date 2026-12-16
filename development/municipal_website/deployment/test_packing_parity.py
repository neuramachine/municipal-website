from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import packing_parity as parity
import readiness
from macos.build_resident import portable, stage_code, timeline as build_timeline


def reviewed_data():
    timeline = {
        'issues': [{'id': 'issue', 'city': parity.CITY, 'seed': 'decision', 'latest': 'event'}],
        'records': [{'id': 'decision', 'issue': 'issue', 'milestone': 'event'}],
        'events': {'event': {'issue': 'issue', 'record': 'decision', 'heading': 'Council vote',
                             'source': {'sha': 'pdf-hash', 'format': 'pdf',
                                        'original_url': 'https://katsrin.com/protocol.pdf'}}},
        'links': [{'issue': 'issue', 'src': 'event', 'dst': 'audit', 'relation': 'followup'}],
        'web': [{'issue': 'issue', 'sha': 'audit-hash', 'title_he': 'Audit source'}],
    }
    presentation = {
        'episodes': [{'id': 'decision', 'municipality_id': parity.CITY, 'evidence_ids': ['evidence']}],
        'evidence': [{'id': 'evidence', 'document_sha256': 'pdf-hash', 'physical_pages': [2]}],
        'hebrew_presentation': {'records': {'decision': {'subject': 'Reviewed decision'}}},
        'resident_decision_context': {'decision': {
            'links': [{'id': 'relation', 'other': 'another-decision'}],
            'context_documents': [{'title_he': 'Audit context', 'references': [
                {'label': 'Audit report', 'pages': [2],
                 'href': f'http://127.0.0.1:8794/source?id={"a" * 64}#page=2'}]}],
        }},
        'topic_graph': {'scenarios': [{'id': 'story', 'municipality_id': parity.CITY, 'label': 'Story',
                                       'events': [{'id': 'one', 'episode_id': 'decision'}]}]},
    }
    geography = {
        'local_map': {'labels': {'layer': 'Layer'}, 'objects': {}, 'decisions': {}, 'record_sites': {}},
        'features': {}, 'extra_layers': [], 'questions': [], 'renters': [],
    }
    return timeline, presentation, geography


class PackingParityTests(unittest.TestCase):
    def test_reader_stops_extend_but_never_replace_the_archive(self):
        old = {'name': 'one', 'layer': 'transport'}
        new = {'name': 'two', 'layer': 'transport'}
        base = parity.fingerprints({'map_objects': {'a': old}})
        atlas = {'objects': {'a': old, 'b': new}, 'transport_inventory': {'ids': ['a', 'b']}}
        delta = parity.transport_reference(base, atlas, deepcopy(atlas))
        self.assertEqual(set(delta), {'b'})
        with TemporaryDirectory() as root:
            path = Path(root) / parity.TRANSPORT_REFERENCE
            path.write_text(json.dumps(delta))
            expected = parity.served_reference(base, Path(root))
            parity.content_check(expected, {'map_objects': atlas['objects']})
            for bad in ({'a': old}, {'a': old, 'b': old}, {**atlas['objects'], 'c': new}):
                with self.assertRaises(RuntimeError):
                    parity.content_check(expected, {'map_objects': bad})
            path.write_text(json.dumps(base['map_objects']))
            with self.assertRaises(RuntimeError):
                parity.served_reference(base, Path(root))
        changed = deepcopy(atlas)
        changed['objects']['a']['name'] = 'other'
        with self.assertRaises(RuntimeError):
            parity.transport_reference(base, changed, changed)
        with self.assertRaises(RuntimeError):
            parity.transport_reference(base, atlas, changed)

    def test_page_render_requires_original_publisher_digest_and_preserves_pages(self):
        from macos.build_resident import evidence_documents
        data = reviewed_data()
        old, new = '1' * 64, '2' * 64
        doc = 'doc-' + new[:20]
        sources = {doc: {'sha256': new, 'mime': 'application/pdf'}}
        versions = {old: {'sha256': new, 'document_id': doc, 'provenance': {
            'kind': 'publisher_page_render', 'publisher_sha256': old}}}
        data[1]['evidence'][0]['document_sha256'] = old
        before = parity.fingerprints(parity.snapshot(*data))
        data[1]['evidence'][0]['document_sha256'] = new
        self.assertEqual(evidence_documents(sources, versions)[old], doc)
        parity.content_check(before, parity.snapshot(*data, source_versions=versions))
        data[1]['evidence'][0]['physical_pages'] = [4]
        with self.assertRaisesRegex(RuntimeError, 'decisions'):
            parity.content_check(before, parity.snapshot(*data, source_versions=versions))
        versions[old]['provenance']['publisher_sha256'] = new
        self.assertNotIn(old, evidence_documents(sources, versions))

    def test_latest_stage_shared_by_two_timelines_remains_latest(self):
        data = reviewed_data()[0]
        data['cities'] = []
        data.update(questions=[], menu_questions=[], links=[], web=[])
        data['records'][0]['original_live'] = True
        first = data['issues'][0]
        first.update(latest='stage', history_stages=['stage'])
        data['issues'].append(dict(first, id='second', seed='another'))
        data['records'].append(dict(data['records'][0], id='another', issue='second', milestone='stage'))
        first_event = data['events']['event']
        first_event.update(id='event', pages=[2], seq=1)
        data['events']['stage'] = dict(first_event, id='stage', issue='second', record='another')
        edition = build_timeline(data, {'decision','another'}, {'pdf-hash': 'doc-public'})
        self.assertEqual(edition['issues'][0]['latest'], 'stage')

    def test_answer_only_story_requires_its_saved_answer(self):
        from macos.build_resident import story_visible
        row = {'events': [], 'reviewed_question_id': 'q'}
        self.assertTrue(story_visible(row, [], {'q'}))
        self.assertFalse(story_visible(row, [], {'other'}))
        self.assertFalse(story_visible(dict(row, events=[{}]), [], {'q'}))

    def test_publisher_parameters_are_limited_to_the_expected_routes(self):
        from urllib.parse import urlsplit
        from macos.build_resident import public_parameter
        url = urlsplit('https://qatzrin.erpgis.co.il/pub/rtl/VaadaMainPageRishuy')
        self.assertTrue(public_parameter(url, 'permit', ['123-4.2025']))
        self.assertFalse(public_parameter(url, 'permit', ['123-4.2025', 'duplicate']))
        self.assertFalse(public_parameter(url, 'permit', ['secret']))
        self.assertFalse(public_parameter(url._replace(path='/'), 'permit', ['123-4.2025']))
        self.assertFalse(public_parameter(url, 'token', ['secret']))

    def test_reviewed_map_role_links_keep_the_corpus_identity_and_page(self):
        from macos.build_resident import place_citations

        before = reviewed_data()
        digest = 'a' * 64
        source = 'doc-' + digest[:20]
        records = {'decision': [{'role_links': [
            {'label': 'Approved page', 'href': f'http://127.0.0.1:8767/source?id={digest}#page=19'}
        ]}]}
        before[2]['decision_places'] = {'records': records}
        after = deepcopy(before)
        place_citations(after[2]['decision_places']['records'], {digest: source})
        link = after[2]['decision_places']['records']['decision'][0]['role_links'][0]
        self.assertEqual(link['href'], f'/context-api/corpus-source/{source}#page=19')
        parity.content_check(parity.fingerprints(parity.snapshot(*before)), parity.snapshot(*after))
        absent = deepcopy(before)
        place_citations(absent[2]['decision_places']['records'], {})
        with self.assertRaisesRegex(RuntimeError, 'map_decision_places'):
            parity.content_check(parity.fingerprints(parity.snapshot(*before)), parity.snapshot(*absent))

    def test_same_size_edition_fails_when_the_packer_replaces_an_event(self):
        before = reviewed_data()
        after = deepcopy(before)
        timeline, presentation, geography = after
        timeline['events']['replacement'] = timeline['events'].pop('event')
        timeline['links'].clear()
        timeline['web'].clear()
        context = presentation['resident_decision_context']['decision']
        context['links'].clear()
        context['context_documents'].clear()
        presentation['topic_graph']['scenarios'][0]['events'].clear()
        geography['local_map']['labels']['layer'] = 'Different layer'
        changes = parity.differences(parity.snapshot(*before), parity.snapshot(*after))
        self.assertEqual(changes['timeline_events'], {'missing': ['event'], 'extra': ['replacement'], 'changed': []})
        self.assertEqual(set(changes), {'timeline_events', 'timeline_links', 'timeline_web_sources',
                                        'decision_links', 'decision_context_documents', 'stories', 'map_layers'})

    def test_source_change_is_detected_and_link_rewrites_are_allowed(self):
        data = reviewed_data()
        original = parity.snapshot(*data)
        timeline, presentation, _ = data
        document = presentation['resident_decision_context']['decision']['context_documents'][0]
        document['references'][0]['href'] = '/context-api/corpus-source/doc-' + 'a' * 20 + '#page=2'
        parity.content_check(parity.fingerprints(original), parity.snapshot(*data))
        document['references'][0]['href'] = '/context-api/corpus-source/doc-' + 'b' * 20 + '#page=2'
        timeline['events']['event']['source']['sha'] = 'different-pdf'
        changes = parity.differences(original, parity.snapshot(*data))
        self.assertEqual(changes['timeline_events']['changed'], ['event'])
        self.assertEqual(changes['decision_context_documents']['changed'], ['decision'])

    def test_matching_question_ids_and_titles_are_insufficient(self):
        data = reviewed_data()
        timeline = data[0]
        answer = {'id': 'question', 'city': parity.CITY, 'title': 'Question', 'answer': 'Reviewed answer',
                  'records': ['decision'], 'citations': ['event'], 'parts': [
                      {'text': 'Reviewed answer', 'refs': ['event'], 'sources': [{'sha': 'original', 'pages': [2]}]}]}
        timeline['questions'] = [answer]
        entry = {'id': 'question', 'city': parity.CITY, 'kind': 'question', 'audience': 'resident',
                 'title': 'Question', 'records': ['decision'], 'detail': {}}
        timeline['menu_questions'] = [entry, {**entry, 'id': 'other'}]
        baseline = parity.fingerprints(parity.snapshot(*data))
        answer['parts'][0]['sources'][0]['pages'] = [3]
        answer['answer'] = 'Different answer to the same question'
        entry['records'] = ['other-decision']
        timeline['menu_questions'].reverse()
        changes = parity.differences(baseline, parity.fingerprints(parity.snapshot(*data)))
        self.assertEqual(changes['saved_answers']['changed'], ['question'])
        self.assertEqual(changes['question_menu_entries']['changed'], ['resident / question:question'])
        self.assertEqual(changes['question_menu_order']['changed'], ['resident'])

    def test_verified_version_preserves_citation_identity_without_masking_answer_changes(self):
        timeline, presentation, geography = reviewed_data()
        original, updated = 'a' * 64, 'b' * 64
        timeline['web'][0]['sha'] = original
        timeline['questions'] = [{
            'id': 'sample', 'city': parity.CITY, 'title': 'Question', 'answer': 'Reviewed answer',
            'records': ['decision'], 'citations': ['web:' + original], 'parts': [
                {'text': 'Reviewed answer', 'refs': ['web:' + original], 'sources': [{'sha': original}]}
            ],
        }]
        expected = parity.fingerprints(parity.snapshot(timeline, presentation, geography))
        timeline['web'][0]['sha'] = updated
        question = timeline['questions'][0]
        question['citations'] = ['web:' + updated]
        question['parts'][0]['refs'] = ['web:' + updated]
        question['parts'][0]['sources'][0]['sha'] = updated
        versions = {original: {'document_id': 'doc-' + updated[:20], 'sha256': updated}}
        actual = parity.snapshot(timeline, presentation, geography, source_versions=versions)
        parity.content_check(expected, actual)
        question['answer'] = 'Different wording'
        with self.assertRaisesRegex(RuntimeError, 'saved_answers'):
            parity.content_check(expected, parity.snapshot(timeline, presentation, geography, source_versions=versions))

    def test_version_receipt_requires_exact_archived_bytes_and_publisher(self):
        old, new = 'a' * 64, 'b' * 64
        ident = 'doc-' + new[:20]
        provenance = {'replaces_sha256': old, 'publisher_sha256': 'c' * 64}
        url = 'https://katsrin.com/source'
        reference = {'approved_citation_versions': {old: {
            'sha256': new, 'document_id': ident, 'publisher_url': url, 'provenance': provenance,
        }}}
        with TemporaryDirectory() as directory:
            site = Path(directory)
            publications = {ident: {'sha256': new, 'urls': [url], 'source_version': provenance}}
            (site / 'publishers.json').write_text(json.dumps(publications))
            self.assertEqual(parity.approved_versions(reference, site, {ident: new}),
                             reference['approved_citation_versions'])
            with self.assertRaisesRegex(RuntimeError, 'unarchived approved publisher version'):
                parity.approved_versions(reference, site, {ident: old})
            publications[ident]['urls'] = ['https://katsrin.com/another-source']
            (site / 'publishers.json').write_text(json.dumps(publications))
            with self.assertRaisesRegex(RuntimeError, 'unarchived approved publisher version'):
                parity.approved_versions(reference, site, {ident: new})

    def test_standalone_questions_keep_their_answers_only_when_all_sources_are_archived(self):
        digest = 'a' * 64
        answer = {
            'id': 'standalone', 'city': parity.CITY, 'issue': None, 'title': 'Question',
            'records': [], 'citations': [], 'parts': [
                {'text': 'Reviewed answer', 'refs': [], 'sources': [{'sha': digest}]}
            ],
        }
        raw = {
            'cities': [], 'issues': [], 'events': {}, 'links': [], 'web': [], 'records': [],
            'questions': [answer, {**answer, 'id': 'orphan', 'issue': 'absent-issue'}],
            'menu_questions': [
                {'id': row['id'], 'city': parity.CITY, 'kind': 'question', 'audience': 'resident',
                 'title': row['title'], 'records': [], 'detail': {}}
                for row in (answer, {'id': 'orphan', 'title': 'Orphan'})
            ],
        }
        edition = build_timeline(raw, set(), {digest: 'doc-' + digest[:20]})
        self.assertEqual([row['id'] for row in edition['questions']], ['standalone'])
        self.assertFalse(edition['menu_questions'][0]['detail'].get('awaiting_source_review'))
        self.assertTrue(edition['menu_questions'][1]['detail']['awaiting_source_review'])
        incomplete = build_timeline(raw, set(), {})
        self.assertEqual(incomplete['questions'], [])
        self.assertTrue(incomplete['menu_questions'][0]['detail']['awaiting_source_review'])

    def test_public_map_archive_link_survives_packing_without_machine_paths(self):
        data = reviewed_data()
        source = {'file': '/Users/example/cache.json', 'title': 'Bus routes',
                  'url': 'https://www.gov.il/transport',
                  'copy': 'https://gtfs.mot.gov.il/gtfsfiles/israel-public-transportation.zip'}
        data[0]['questions'] = [{
            'id': 'sample', 'city': parity.CITY, 'parts': [{'map_sources': [source]}],
        }]
        candidate = (portable(data[0]), *data[1:])
        original = parity.fingerprints(parity.snapshot(*data))
        parity.content_check(original, parity.snapshot(*candidate))
        public = candidate[0]['questions'][0]['parts'][0]['map_sources'][0]
        self.assertNotIn('file', public)
        self.assertEqual(public['copy'], source['copy'])
        source['copy'] += '?session=private'
        unpublishable = portable(data[0])['questions'][0]['parts'][0]['map_sources'][0]
        self.assertNotIn('copy', unpublishable)
        public['copy'] = 'https://example.org/other'
        with self.assertRaisesRegex(RuntimeError, 'saved_answers'):
            parity.content_check(original, parity.snapshot(*candidate))

    def test_archive_failure_is_not_cached_and_complete_response_expires(self):
        import map_objects
        data = {'type': 'FeatureCollection', 'features': [{'id': 'example'}]}
        self.addCleanup(map_objects.archive_features.cache_clear)
        with patch.object(map_objects, 'fetch_json', side_effect=[OSError(), data, data]) as get:
            with self.assertRaises(OSError):
                map_objects.archive_features('test', 1)
            for window in (1, 1, 2):
                self.assertEqual(map_objects.archive_features('test', window), (data['features'], False))
            self.assertEqual(get.call_count, 3)

    def test_empty_archive_cannot_become_the_reference(self):
        from macos import verify_capture
        with patch.object(parity, 'map_behavior', return_value={'archive_circle_markers': []}), \
                patch.object(verify_capture, 'sleep'):
            with self.assertRaises(parity.MapBehaviorMismatch):
                verify_capture.map_reference('http://127.0.0.1:8769')

    def test_map_check_follows_archive_continuation_and_rejects_missing_marker(self):
        point = {'matches': [{'name': 'Council office', 'layer': 'Government'}]}
        marker = {'layerId': '43', 'name': 'Council office', 'x': 100, 'y': 200}
        context = {'decision_map': {'office_as_reference': True}, 'preview_auto_layers': [], 'places': []}
        with patch.object(parity, 'lookup', side_effect=[
            point, {'points': [], 'remaining_layers': ['43']}, {'points': [marker], 'complete_layers': ['43']},
            {'points': [marker], 'complete_layers': sorted(parity.MAP_POINT['layers'].split(','))}, context, context,
        ]) as lookup:
            expected = parity.map_behavior('http://127.0.0.1:8769')
        args, kwargs = lookup.call_args_list[2]
        self.assertEqual(args[0], '/context-api/map-circle-points')
        self.assertEqual((kwargs['layers'], kwargs['archive']), ('43', 1))
        self.assertEqual(lookup.call_args_list[3].kwargs['layers'], parity.MAP_POINT['layers'])
        actual = {**expected, 'circle_markers': []}
        with self.assertRaisesRegex(RuntimeError, 'Council office'):
            parity.behavior_check(expected, actual)

    def test_temporary_govmap_404_retries_the_full_check(self):
        origin = 'http://127.0.0.1:8769'
        reference = {'contexts': {}, 'point_matches': [['Council office', '17']]}
        missing = HTTPError(origin + '/context-api/map-object', 404, 'Missing', {}, None)
        mismatch = {**reference, 'point_matches': []}
        with (patch.object(parity, 'map_behavior', side_effect=[missing, mismatch, reference]) as sample,
              patch.object(parity.time, 'sleep') as sleep, self.assertLogs(level='WARNING') as logs):
            parity.verify_map_behavior(origin, reference)
        self.assertEqual(sample.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 3])
        self.assertIn('/context-api/map-object returned HTTP 404', logs.output[0])
        self.assertIn('behavior differs', logs.output[1])

    def test_persistent_govmap_difference_keeps_the_release_blocked(self):
        reference = {'contexts': {}, 'point_matches': [['Council office', '17']]}
        mismatch = {**reference, 'point_matches': []}
        with (patch.object(parity, 'map_behavior', return_value=mismatch) as sample,
              patch.object(parity.time, 'sleep'), self.assertLogs(level='WARNING'),
              self.assertRaisesRegex(parity.MapBehaviorMismatch, 'Council office')):
            parity.verify_map_behavior('http://127.0.0.1:8769', reference)
        self.assertEqual(sample.call_count, 3)

    def test_govmap_permission_failure_is_not_retried(self):
        origin = 'http://127.0.0.1:8769'
        forbidden = HTTPError(origin + '/context-api/map-object', 403, 'Forbidden', {}, None)
        self.addCleanup(forbidden.close)
        with (patch.object(parity, 'map_behavior', side_effect=forbidden) as sample,
              patch.object(parity.time, 'sleep') as sleep, self.assertRaises(HTTPError)):
            parity.verify_map_behavior(origin, {'contexts': {}})
        sample.assert_called_once_with(origin)
        sleep.assert_not_called()

    def test_context_cards_keep_only_archived_references(self):
        from macos.build_resident import context_cards

        base = 'http://127.0.0.1:8794/source?id='
        approved = {'approved': 'doc-01234567890123456789'}
        card = {'title_he': 'Reviewed context', 'references': [{'href': base + 'approved#page=4', 'pages': []}]}
        blocked = {**card, 'references': card['references'] + [{'href': base + 'missing', 'pages': []}]}
        result = context_cards([card, blocked], approved)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['references'][0]['href'], '/context-api/corpus-source/doc-01234567890123456789#page=4')

    def test_readiness_checks_packaged_content_before_starting_browser(self):
        data = reviewed_data()
        reviewed_content = parity.snapshot(*data)
        body = json.dumps(data[0]).encode()
        expected = {'content': parity.fingerprints(reviewed_content), 'map_behavior': {}}
        files = {'resident/timeline.json': sha256(body).hexdigest()}
        with TemporaryDirectory() as directory:
            package = Path(directory)
            reference = package / parity.REFERENCE_FILE
            raw = json.dumps(expected).encode()
            reference.write_bytes(raw)
            files['resident/' + parity.REFERENCE_FILE] = sha256(raw).hexdigest()

            served_content = {**reviewed_content, 'timeline_events': {}}
            with (patch.object(readiness, 'urlopen', return_value=BytesIO(body)),
                  patch.object(parity, 'served_content', return_value=served_content),
                  patch.object(readiness, 'browser_checks') as browser):
                with self.assertRaisesRegex(RuntimeError, 'Packaged content differs'):
                    readiness.run('http://127.0.0.1:29070', resident_dir=package, manifest={'files': files})
                browser.assert_not_called()

    def test_packaging_uses_committed_bytes_even_when_the_checkout_has_changed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / 'repo'
            repo.mkdir()
            path = Path('development/municipal_website/server.py')
            source = repo / path
            source.parent.mkdir(parents=True)
            git = ['git', '-C', repo]
            subprocess.run([*git, 'init', '-q'], check=True)
            source.write_bytes(b'committed code')
            subprocess.run([*git, 'add', path], check=True)
            subprocess.run([*git, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test',
                            'commit', '-qm', 'Fixture'], check=True)
            commit = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
            source.write_bytes(b'local edit')
            candidate = root / 'package'
            stage_code(repo, candidate, commit)
            self.assertEqual((candidate / path).read_bytes(), b'committed code')


if __name__ == '__main__':
    unittest.main()
