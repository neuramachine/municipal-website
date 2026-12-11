from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from macos import manage, preflight
import packing_parity
import readiness
from test_packing_parity import reviewed_data


ORIGIN = 'http://127.0.0.1:8769'


class MacPreflightTests(unittest.TestCase):
    def setUp(self):
        self.work = self.enterContext(TemporaryDirectory())
        self.site = Path(self.work) / 'site'
        self.resident = self.site / 'resident'
        self.resident.mkdir(parents=True)
        self.reviewed = reviewed_data()
        self.reviewed[0].update(questions=[], menu_questions=[])
        self.catalogue = {'doc-original'}
        self.write('packing-parity.json', {'content': packing_parity.fingerprints(packing_parity.snapshot(*self.reviewed)),
                                           'catalog_ids': sorted(self.catalogue),
                                           'approved_additional_catalog_ids': ['doc-approved-addition']})
        self.write_catalogue({'doc-original': 'a' * 64})
        self.write('question-coverage.json', readiness.question_coverage(self.reviewed[0]))
        for name, data in zip(('timeline.json', 'presentation.json', 'geography.json'), self.reviewed):
            self.write(name, data)
        self.live = deepcopy(self.reviewed)
        self.enterContext(patch.object(packing_parity, 'lookup', side_effect=lambda *_: self.live[0]))
        self.enterContext(patch.object(packing_parity, 'served_content', side_effect=lambda *_: packing_parity.snapshot(*self.live)))
        self.enterContext(patch.object(packing_parity, 'catalogue_ids', side_effect=lambda *_: self.catalogue))

    def write(self, name, data):
        (self.resident / name).write_text(json.dumps(data))

    def write_catalogue(self, citations):
        (self.site.parent / 'release.json').write_text(json.dumps({'citations': citations}))
        self.write('publishers.json', {ident: {'sha256': digest} for ident,digest in citations.items()})

    def test_staged_catalogue_missing_a_reviewed_source_is_rejected(self):
        self.write_catalogue({})
        with self.assertRaisesRegex(RuntimeError, "missing=.*doc-original"):
            preflight.compare_package(self.site, ORIGIN)

    def test_staged_catalogue_rejects_an_unapproved_replacement_with_the_same_count(self):
        self.write_catalogue({'doc-unexpected': 'a' * 64})
        with self.assertRaisesRegex(RuntimeError, "missing=.*doc-original.*extra=.*doc-unexpected"):
            preflight.compare_package(self.site, ORIGIN)

    def test_a_reviewed_addition_does_not_change_the_required_catalogue(self):
        self.write_catalogue({'doc-original': 'a' * 64, 'doc-approved-addition': 'b' * 64})
        self.assertEqual(preflight.compare_package(self.site, ORIGIN)['catalogue_documents'], 1)

    def test_staged_publishers_must_agree_with_the_manifest(self):
        self.write('publishers.json', {'doc-original': {'sha256': 'b' * 64}})
        with self.assertRaisesRegex(RuntimeError, 'staged source register differs'):
            preflight.compare_package(self.site, ORIGIN)

    def test_fresh_matching_candidate_passes(self):
        self.assertEqual(preflight.compare_package(self.site, ORIGIN)['timeline_events'], 1)

    def test_candidate_cannot_certify_itself_against_an_outdated_reference(self):
        self.live[0]['events']['event']['heading'] = 'A newer reviewed decision'
        with self.assertRaisesRegex(RuntimeError, 'review snapshot differs from the running development site'):
            preflight.compare_package(self.site, ORIGIN)

    def test_missing_timeline_event_fails_before_start(self):
        candidate = deepcopy(self.reviewed[0])
        candidate['events'].clear()
        self.write('timeline.json', candidate)
        with self.assertRaisesRegex(RuntimeError, 'Packaged content differs'):
            preflight.compare_package(self.site, ORIGIN)

    def test_source_catalogue_comparison_checks_ids_and_not_just_count(self):
        self.catalogue = {'doc-replacement'}
        with self.assertRaisesRegex(RuntimeError, 'different source catalogue'):
            preflight.compare_package(self.site, ORIGIN)

    def test_review_reference_must_be_loopback(self):
        with self.assertRaisesRegex(RuntimeError, 'loopback'):
            preflight.compare_package(self.site, 'https://municipalityguide.org')


class WarmupTests(unittest.TestCase):
    def test_warmup_retries_a_timeout_once_and_keeps_the_citation_requirement(self):
        support = str(Path(preflight.__file__).parent)
        with patch.object(sys, 'path', [support, *sys.path]):
            from macos import service
        timed_out = {'model': 'test-model', 'status': 'timed_out', 'statements': []}
        unsupported = {'model': 'test-model', 'status': 'insufficient_evidence', 'statements': []}
        preview = SimpleNamespace(SITE=ORIGIN, fetch=Mock(side_effect=[timed_out, unsupported]))
        with self.assertRaisesRegex(RuntimeError, 'status insufficient_evidence'):
            service.verify_citation(preview, {}, 'test-model')
        self.assertEqual(preview.fetch.call_count, 2)


class MacUpdateTests(unittest.TestCase):
    def test_update_leaves_current_release_running_on_preflight_failure(self):
        staged = Path('/release/candidate')
        settings = SimpleNamespace(reviewed_origin=ORIGIN, anonymous_local=False)
        with (patch.object(manage.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=123)),
              patch.object(manage, 'install_release', return_value=staged),
              patch.object(manage, 'verify_candidate', side_effect=RuntimeError('Candidate failed parity')) as verify,
              patch.object(manage, 'switch') as switch,
              patch.object(manage, 'publish_controller') as publish):
            with self.assertRaisesRegex(RuntimeError, 'Candidate failed parity'):
                manage.update_release(staged, {}, settings)
            verify.assert_called_once_with(staged, ORIGIN)
            switch.assert_not_called()
            publish.assert_not_called()

    def test_update_verifies_before_switching_and_saving_controller(self):
        staged = Path('/release/candidate')
        settings = SimpleNamespace(reviewed_origin=ORIGIN, anonymous_local=True)
        events = Mock()
        with (patch.object(manage.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=123)),
              patch.object(manage, 'install_release', return_value=staged),
              patch.object(manage, 'verify_candidate', events.verify),
              patch.object(manage, 'switch', events.switch),
              patch.object(manage, 'publish_controller', events.publish)):
            manage.update_release(staged, {}, settings)
        self.assertEqual(events.mock_calls, [call.verify(staged, ORIGIN), call.switch(staged, anonymous_local=True),
                                            call.publish(staged, 123)])


if __name__ == '__main__':
    unittest.main()
