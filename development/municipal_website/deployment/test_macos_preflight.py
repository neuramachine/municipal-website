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


class MapRegressionTests(unittest.TestCase):
    def setUp(self):
        directory = str(Path(__file__).resolve().parent / 'macos')
        self.enterContext(patch.object(sys, 'path', [directory, *sys.path]))

    def test_cold_page_requires_both_timeline_and_visible_dashboard(self):
        from macos.dual_readiness import open_timeline
        for origin, timeout in (('https://example.org', 60_000), (ORIGIN, 12_000)):
            with self.subTest(origin=origin):
                page = Mock()
                frame = open_timeline(page, origin, '/progress-timeline/')
                frame.locator.assert_called_once_with('#pt-dialog')
                frame.locator.return_value.wait_for.assert_called_once_with(state='attached', timeout=timeout)
                page.locator.assert_called_once_with('#reader-welcome')
                page.locator.return_value.wait_for.assert_called_once_with(state='hidden', timeout=timeout)
                page.goto.return_value.ok = False
                with self.assertRaises(RuntimeError):
                    open_timeline(page, origin, '/progress-timeline/')

    def test_catalogue_must_succeed_without_http_failures(self):
        from macos.dual_readiness import verify_catalogue
        verify_catalogue([200])
        for results in ([], [502], [200, 502], [403, 200]):
            with self.subTest(results=results), self.assertRaises(RuntimeError):
                verify_catalogue(results)

    def test_map_interruption_only_on_private_gateway(self):
        from macos.dual_readiness import check_map_start
        for origin in ('https://example.org', 'http://127.0.0.1:31981', 'http://127.0.0.1:31982'):
            with self.assertRaisesRegex(RuntimeError, 'isolated gateway'):
                check_map_start(None, origin, True, 390, 844, interrupt=True)

    def test_worker_outage_is_private_and_requires_evidence(self):
        from macos import dual_readiness as gate
        local = 'http://127.0.0.1:32158'
        for origin in ('https://example.org', ORIGIN, 'http://127.0.0.1:31982'):
            with self.assertRaises(RuntimeError):
                gate.check_map_start(None, origin, True, 390, 844, offline=True, interrupt=True)
        with self.assertRaises(RuntimeError):
            gate.check_map_start(None, local, True, 390, 844, offline=True)
        for fault in ('missing', 'reader', 'catalogue', 'wrong', 'valid'):
            browser = Mock()
            page = browser.new_page.return_value
            audit = Mock(boot={} if fault == 'missing' else {1: dict(kind='GovMap SDK', done=False)},
                         errors=['Reader HTTP 502'] if fault == 'reader' else [], failed=[])

            def controls(*args, offline):
                self.assertTrue(offline)
                response = page.on.call_args_list[0].args[1]
                for registration in page.route.call_args_list:
                    url, handler = registration.args
                    if url.startswith(local + '/'):
                        for _ in range(2):
                            handler(Mock(request=Mock(url=url)))
                        response(Mock(url=url, ok=True))
                if fault == 'catalogue':
                    args[-1].append(502)
                return 'direct_govmap' if fault == 'wrong' else 'offline_local'

            with self.subTest(fault=fault), patch.object(gate, 'MapAudit', return_value=audit), \
                    patch.object(gate, 'map_controls', controls):
                def run():
                    return gate.check_map_start(browser, local, True, 390, 844, offline=True, interrupt=True)
                if fault == 'valid':
                    self.assertEqual(run(), 'offline_local')
                else:
                    with self.assertRaises(RuntimeError):
                        run()

    def test_only_first_interrupted_render_can_be_local(self):
        from macos import dual_readiness as gate
        frame = Mock(url=ORIGIN+'/govmap-focus.html')
        page = Mock(frames=[frame])
        for phase, provider, state, images, accepted in (
            ('healthy', 'local', 'rendered', {0}, False),
            ('healthy', 'govmap', 'rendered', set(), False),  # passive underlay only
            ('healthy', 'govmap', 'rendered', {1}, False),
            ('healthy', 'govmap', 'rendered', {0}, True),
            ('interrupted', 'local', 'unavailable', set(), False),
            ('interrupted', 'local', 'rendered', set(), True),
            ('restored', 'local', 'rendered', {0}, False),
            ('restored', 'govmap', 'rendered', set(), False),
            ('restored', 'govmap', 'starting', {0}, False),
        ):
            frame.evaluate.return_value = dict(status=state, provider=provider, background=0)
            with self.subTest(phase=phase, provider=provider, state=state, images=images), \
                    patch.object(gate, 'monotonic', side_effect=[0, 1, 26]):
                def check():
                    return gate.map_rendered(page, ORIGIN, 390, 0, phase, images, allow_local=phase == 'interrupted')
                if accepted:
                    self.assertEqual(check(), provider)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'did not render'):
                        check()

    def test_wrong_local_geography_or_restoration_is_blocking(self):
        from macos import dual_readiness as gate
        geometry = dict(wkts=['POLYGON ((0 0,20 0,20 20,0 0))'], bounds=[0, 0, 20, 20])
        view = dict(record=gate.PLAN, provider='local', status='rendered', drawn=1,
                    wkts=geometry['wkts'], orientation=False, x=10, y=10, level=10,
                    selected=['15','203'], layers=['mehoziot_app_taba','parcel_all'])
        gate.verify_view(view, gate.PLAN, geometry, 10, 'local')
        for key, value in dict(record=gate.BOUNDARY, drawn=0, wkts=['other'], orientation=True,
                               x=30, level=9, selected=[], layers=[]).items():
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                gate.verify_view({**view, key:value}, gate.PLAN, geometry, 10, 'local')
        with patch.object(gate, 'decision_view', return_value=view), self.assertRaises(RuntimeError):
            gate.verify_restored(None, gate.PLAN, geometry, view, 0)

    def test_fallback_must_meet_existing_bounds(self):
        from macos.dual_readiness import check_fallback_time
        events = [dict(ms=0, epoch='', status='starting'),
                  dict(ms=5529, epoch='1', status='rendered', provider='local')]
        with self.assertRaises(RuntimeError):
            check_fallback_time(events)
        events.insert(1, dict(ms=100, epoch='', status='frame_loaded'))
        self.assertEqual(check_fallback_time(events), 5529)
        events[-1]['ms'] = 5900
        with self.assertRaises(RuntimeError):
            check_fallback_time(events)

    def test_interrupted_path_cannot_hide_a_missing_download_or_catalogue_error(self):
        from macos import dual_readiness as gate
        for missing, statuses in [(True, [200]), (False, [502, 200]), (False, [200])]:
            browser = Mock()
            page = browser.new_page.return_value
            def controls(*args):
                response = page.on.call_args_list[0].args[1]
                for index, (url, handler) in enumerate(item.args for item in page.route.call_args_list):
                    route = Mock()
                    route.request.url = url
                    handler(route)
                    route.abort.assert_called_once_with('aborted')
                    handler(route)
                    route.continue_.assert_called_once()
                    if not missing or index:
                        response(Mock(url=url, ok=True))
                args[-1].extend(statuses)
                return 'local_then_govmap'
            with self.subTest(missing=missing, statuses=statuses), patch.object(gate, 'map_controls', controls):
                if missing or 502 in statuses:
                    with self.assertRaises(RuntimeError):
                        gate.check_map_start(browser, ORIGIN, True, 390, 844, interrupt=True)
                else:
                    self.assertEqual(gate.check_map_start(browser, ORIGIN, True, 390, 844, interrupt=True),
                                     'local_then_govmap')

    def test_cancelled_public_get_needs_same_document_replacement_and_render(self):
        from macos.dual_readiness import MapAudit, GOVMAP, BASEMAPS, CATALOGUE
        for defect in ('none', 'wrong-frame', 'navigation', 'missing', 'not-finished', 'public-401',
                       'failed', 'image-401', 'wrong-background', 'geometry', 'layers', 'primary', 'error'):
            with self.subTest(defect=defect):
                page = Mock()
                audit = MapAudit(page, ORIGIN)
                owner = Mock(url=ORIGIN+'/govmap-focus.html')
                frame = Mock(url=GOVMAP+'/', parent_frame=owner)

                def get(url, kind='xhr'):
                    req = Mock(url=url, resource_type=kind, method='GET', frame=frame)
                    audit.request(req)
                    return req

                def finish(req, status, done=True):
                    audit.response(Mock(request=req, status=status, ok=status == 200,
                                        headers={'content-type': 'image/png'}))
                    if done:
                        audit.complete(req, True)

                public = get(GOVMAP+CATALOGUE+'?language=he')
                if defect == 'public-401':
                    finish(public, 401)
                else:
                    audit.complete(public, False)
                audit.event({'frame': frame}, 'cancel')
                audit.exception(SimpleNamespace(name='CanceledError', message='canceled'))
                if defect == 'wrong-frame':
                    frame = Mock(url=GOVMAP+'/', parent_frame=owner)
                if defect == 'navigation':
                    dict(c.args for c in page.on.call_args_list)['framenavigated'](frame)
                owner.child_frames = [frame]
                if defect != 'missing':
                    finish(get(GOVMAP+CATALOGUE+'?language=he&apiToken=x'),
                           502 if defect == 'failed' else 200, defect != 'not-finished')
                tile = get(BASEMAPS+'/backgroundMaps/streets_and_buildings_9_2026/1/1/1.png', 'image')
                finish(tile, 401 if defect == 'image-401' else 200)
                view = dict(background=int(defect == 'wrong-background'), primary=defect != 'primary',
                            layers=defect != 'layers', geometry=defect != 'geometry', selected=2, drawn=1)
                audit.event({'frame': owner}, 'render', view)
                if defect == 'error':
                    audit.exception(SimpleNamespace(name='TypeError', message='other'))
                if defect == 'none':
                    audit.verify()
                else:
                    with self.assertRaises(RuntimeError):
                        audit.verify()

    def test_provider_502s_are_identified_without_logging_sensitive_urls(self):
        from macos.dual_readiness import MapAudit, GOVMAP
        for method, resource, path, label in (
                ('GET', 'script', '/govmap/api/govmap.api.js', 'GovMap SDK'),
                ('GET', 'script', '/assets/private.js', 'provider static script'),
                ('GET', 'document', '/private', 'provider document'),
                ('GET', 'xhr', '/api/personal-workspace/workspaces', 'personal workspace'),
                ('GET', 'xhr', '/api/layers-catalog/configuration/maintenanceAlert', 'maintenance notice'),
                ('GET', 'xhr', '/api/layers-catalog/configuration/featureFlags', 'feature flags'),
                ('GET', 'xhr', '/api/layers-catalog/catalog', 'layer directory'),
                ('POST', 'xhr', '/api/search-service/getTypes', 'search types'),
                ('POST', 'xhr', '/api/personal-workspace/workspaces', 'other provider'),
                ('GET', 'xhr', '/api/private', 'other provider')):
            with self.subTest(path=path), patch('sys.stderr') as log:
                audit = MapAudit(Mock(), ORIGIN)
                req = Mock(method=method, resource_type=resource, frame=Mock(url=GOVMAP+'/'),
                           url=GOVMAP+path+'?apiToken=private&x=123456')
                audit.response(Mock(request=req, status=502))
                self.assertEqual(audit.errors, [label+' HTTP 502'])
                self.assertIn(label+' HTTP 502', str(log.write.call_args_list))
                self.assertNotIn('private', str(log.write.call_args_list))
                self.assertNotIn('123456', str(log.write.call_args_list))
                with self.assertRaises(RuntimeError):
                    audit.verify()

    def test_optional_502_requires_two_complete_map_journeys_and_identical_request(self):
        from macos import dual_readiness as gate

        def exercise(defect):
            browser = Mock()
            first, second = Mock(), Mock()
            browser.new_page.side_effect = [first, second]

            def controls(page, origin, reader, width, record, interrupt, statuses):
                retry = page is second
                if retry:
                    first.close.assert_called_once()
                audit = page.expose_binding.call_args.args[1].__self__
                owner = Mock(url=origin+'/govmap-focus.html')
                frame = Mock(url=gate.GOVMAP+'/', parent_frame=owner)
                owner.child_frames = [frame]

                def request(url, code, resource='xhr', done=True):
                    req = Mock(method='GET', resource_type=resource, frame=frame, url=url, redirected_from=None)
                    audit.request(req)
                    response = Mock(request=req, status=code, ok=code == 200, from_service_worker=False,
                                    headers={'content-type': 'image/png'})
                    response.json.return_value = {'data': {'option': True}} if defect != 'invalid' else {'data': {}}
                    audit.response(response)
                    if done:
                        audit.complete(req, True)

                statuses.append(200)
                request(gate.GOVMAP+gate.CATALOGUE, 200)
                path = '/api/personal-workspace/workspaces' if defect == 'workspace' else (
                    '/api/layers-catalog/configuration/maintenanceAlert')
                if defect in ('flags', 'invalid'):
                    path = '/api/layers-catalog/configuration/featureFlags'
                if not (retry and defect == 'absent'):
                    query = '?id=2' if retry and defect == 'different' else '?id=1'
                    code = 200 if retry and defect != 'repeated' else 502
                    request(gate.GOVMAP+path+query, code, done=not (retry and defect == 'incomplete'))
                if defect == 'navigated':
                    dict(c.args for c in page.on.call_args_list)['framenavigated'](frame)
                request(gate.BASEMAPS+'/backgroundMaps/streets_and_buildings_9_2026/1', 200, 'image')
                if defect != 'missing-image':
                    request(gate.BASEMAPS+'/tms/orto2025me_update/1', 200, 'image')
                audit.event({'frame': owner}, 'render', dict(primary=True, geometry=True, layers=True, background=0))
                if defect == 'catalogue':
                    statuses.insert(0, 502)
                if defect == 'other':
                    request(gate.GOVMAP+'/api/unknown', 502)
                if defect == 'directory':
                    request(gate.GOVMAP+'/api/layers-catalog/catalog', 502)
                if defect == 'account':
                    request(gate.GOVMAP+'/api/layers-catalog/api/auth', 502)
                if defect == 'layer':
                    request(gate.GOVMAP+'/api/layers-catalog/layer/test', 502)
                if defect == 'reader':
                    request(origin+'/local-map.js', 502)
                if defect == 'cancellation':
                    audit.event({'frame': frame}, 'cancel')
                    audit.exception(SimpleNamespace(name='CanceledError', message='canceled'))
                if defect == 'interaction':
                    raise RuntimeError('Map did not render')
                return 'direct_govmap'

            with patch.object(gate, 'map_controls', controls), patch('sys.stderr'):
                receipt = {}
                if defect in ('notice', 'workspace', 'flags'):
                    outcome = gate.check_staged_map(browser, ORIGIN, True, 390, 844, receipt, allow_recovery=True)
                    self.assertEqual(outcome, 'direct_govmap')
                    kind = dict(notice='maintenance notice', workspace='personal workspace', flags='feature flags')
                    self.assertEqual(receipt['govmap_recovery'], dict(initial_status=502, verified_status=200,
                        request=kind[defect], record=gate.BOUNDARY, interrupted=False, outcome=outcome))
                else:
                    with self.assertRaises(RuntimeError):
                        gate.check_staged_map(browser, ORIGIN, True, 390, 844, receipt, allow_recovery=True)
            repeat = defect in ('notice', 'workspace', 'flags', 'invalid', 'repeated', 'absent', 'different', 'incomplete')
            self.assertEqual(browser.new_page.call_count, 2 if repeat else 1)
            first.close.assert_called_once()
            if repeat:
                second.close.assert_called_once()

        for defect in ('notice', 'workspace', 'flags', 'invalid', 'repeated', 'absent', 'different', 'incomplete', 'navigated',
                       'catalogue', 'missing-image', 'other', 'layer', 'directory', 'account', 'reader',
                       'cancellation', 'interaction'):
            with self.subTest(defect=defect):
                exercise(defect)

    def test_direct_directory_502_requires_exact_clean_replay_and_native_maps(self):
        from macos import dual_readiness as gate

        def exercise(defect, replay):
            browser = Mock()
            pages = [Mock(), Mock()]
            browser.new_page.side_effect = pages
            origin = 'https://reader.example.org' if defect == 'public' else 'http://127.0.0.1:31988'
            receipt = {'govmap_recovery': {}} if defect == 'spent' else {}
            before = deepcopy(receipt)

            def controls(page, site, reader, width, record, interrupt, statuses):
                first = page is pages[0]
                if not first:
                    pages[0].close.assert_called_once()
                audit = page.expose_binding.call_args.args[1].__self__
                owner = Mock(url=site+'/govmap-focus.html')
                frame = Mock(url=gate.GOVMAP+'/', parent_frame=owner)
                owner.child_frames = [frame]
                host = page.frame_locator.return_value.locator.return_value
                host.element_handle.return_value.content_frame.return_value = owner
                owner.locator.return_value.element_handle.return_value.content_frame.return_value = frame

                def get(url, status=200, resource='xhr', *, finish=True, proxy=False):
                    req = Mock(url=url, method='GET', frame=frame, resource_type=resource,
                               redirected_from=None, post_data_buffer=None, failure='net::ERR_ABORTED')
                    audit.request(req)
                    if status:
                        audit.response(Mock(request=req, status=status, ok=status==200, from_service_worker=proxy,
                                            headers={'content-type':'image/png'}))
                    if finish:
                        audit.complete(req, bool(status))

                public = gate.GOVMAP+'/api/layers-catalog/catalog?lang=he'
                auth = public+'&apiToken=private&viewerOnly=true'
                get(public, None)
                if not first and defect == 'changed-query':
                    auth = auth.replace('private', 'other')
                get(auth, 502 if first or defect=='repeat' else 200, finish=defect!='unfinished',
                    proxy=defect=='proxy')
                if defect == 'duplicate':
                    get(auth)
                base = gate.GOVMAP+gate.CATALOGUE+'?language=he'
                if not first and defect in ('replaced', 'unproven', 'after-headers'):
                    get(base, 200 if defect == 'after-headers' else None)
                    if defect != 'unproven':
                        audit.event(dict(frame=frame), 'cancel')
                        audit.exception(SimpleNamespace(name='CanceledError', message='canceled'))
                    if defect == 'after-headers':
                        statuses.append(200)
                else:
                    get(base)
                    statuses.append(200)
                get(base+'&apiToken=private', finish=defect!='incomplete-base')
                statuses.append(200)
                if defect == 'unmounted':
                    owner.locator.return_value.element_handle.return_value.content_frame.return_value = Mock()
                get(gate.BASEMAPS+'/backgroundMaps/streets_and_buildings_9_2026/1', 200, 'image')
                if defect != ('missing-first' if first else 'missing-replay'):
                    get(gate.BASEMAPS+'/tms/orto2025me_update/1', 200, 'image')
                if defect == 'other':
                    get(gate.GOVMAP+'/api/layers-catalog/layer/123', 502)
                view = dict(primary=True, geometry=True, layers=True, selected=0, drawn=1, background=0)
                if defect in view:
                    view[defect] = False
                audit.event(dict(frame=owner), 'render', view)
                return 'local_then_govmap' if defect=='fallback' else 'direct_govmap'

            with patch.object(gate, 'map_controls', controls), patch('sys.stderr') as log:
                def run():
                    return gate.check_staged_map(browser, origin, True, 390, 844, receipt,
                                                 allow_recovery=defect!='disabled')
                if defect in ('valid', 'replaced'):
                    self.assertEqual(run(), 'direct_govmap')
                    self.assertEqual(receipt['govmap_recovery'], dict(request='layer directory',
                        initial_status=502, verified_status=200, record=gate.BOUNDARY,
                        interrupted=False, outcome='direct_govmap'))
                else:
                    with self.assertRaises(RuntimeError):
                        run()
                    self.assertEqual(receipt, before)
                for private in ('apiToken', 'private', 'viewerOnly'):
                    self.assertNotIn(private, str(log.write.call_args_list)+str(receipt))
            self.assertEqual(browser.new_page.call_count, 2 if replay else 1)
            for page in pages[:browser.new_page.call_count]:
                page.close.assert_called_once()

        for defect in ('valid', 'changed-query', 'repeat', 'missing-replay', 'replaced', 'unproven', 'after-headers'):
            with self.subTest(defect=defect):
                exercise(defect, True)
        for defect in ('public', 'disabled', 'spent', 'unfinished', 'proxy', 'duplicate', 'incomplete-base',
                       'unmounted', 'missing-first', 'other', 'primary', 'geometry', 'layers', 'drawn', 'fallback'):
            with self.subTest(defect=defect):
                exercise(defect, False)

    def test_directory_recovery_needs_ordered_requests_and_a_live_replacement(self):
        from macos import dual_readiness as gate

        def exercise(defect):
            page = Mock()
            audit = gate.MapAudit(page, ORIGIN)
            owner = Mock(url=ORIGIN+'/govmap-focus.html')
            first = Mock(url=gate.GOVMAP+'/', parent_frame=owner)
            fresh = first if defect == 'same-document' else Mock(url=gate.GOVMAP+'/', parent_frame=owner)
            owner.child_frames = [first, fresh]
            owner.locator.return_value.element_handle.return_value.content_frame.return_value = (
                first if defect == 'unmounted' else fresh)

            def get(frame, path, status, *, finish=True, resource='xhr', proxied=False):
                req = Mock(url=gate.GOVMAP+path, method='GET', frame=frame, resource_type=resource,
                           redirected_from=None, post_data_buffer=None, failure='net::ERR_ABORTED')
                audit.request(req)
                if status:
                    audit.response(Mock(request=req, status=status, ok=status==200, from_service_worker=proxied))
                if finish:
                    audit.complete(req, bool(status))
                return req

            public = '/api/layers-catalog/catalog?lang=he'
            auth = public+'&apiToken=private&viewerOnly=true'
            pending = get(first, public, 200 if defect == 'answered' else None, finish=False)
            if defect != 'late':
                if defect == 'timeout':
                    pending.failure = 'net::ERR_TIMED_OUT'
                audit.complete(pending, False)
            failure = get(first, auth, 503 if defect == '503' else 502, finish=defect != 'unfinished')
            if defect == 'late':
                audit.complete(pending, False)
            get(fresh, public, None)
            if defect == 'language':
                auth = auth.replace('lang=he', 'lang=en')
            if defect == 'extra':
                auth += '&lang=he'
            if defect == 'anonymous':
                auth = public
            get(fresh, auth, 502 if defect == 'persistent' else 200,
                finish=defect != 'pending', proxied=defect == 'proxy')
            if defect == 'unfinished':
                audit.complete(failure, True)
            if defect == 'duplicate':
                get(fresh, auth, 200)
            catalogue = gate.CATALOGUE+'?language=he&apiToken=private'
            get(first if defect == 'old-catalogue' else fresh, catalogue, 200)
            for i, tile in enumerate(('/backgroundMaps/streets_and_buildings_9_2026/1', '/tms/orto2025me_update/1')):
                frame = first if defect == f'old-image-{i}' else fresh
                req = Mock(url=gate.BASEMAPS+tile, method='GET', frame=frame, resource_type='image')
                audit.request(req)
                audit.response(Mock(request=req, status=200, ok=True, headers={'content-type':'image/png'}))
                audit.complete(req, True)
            view = dict(primary=True, geometry=True, layers=True, selected=2, drawn=1, background=0)
            if defect in view:
                view[defect] = False
            audit.event(dict(frame=owner), 'render', view)
            if defect == 'unrelated':
                get(fresh, '/api/layers-catalog/layer/123', None)
            if defect == 'stale':
                dict(c.args for c in page.on.call_args_list)['framenavigated'](fresh)
            if defect == 'error':
                audit.exception(SimpleNamespace(name='TypeError', message='unrelated'))
            audit.verify('direct_govmap' if defect == 'no-transition' else 'directory_recovery',
                         Mock() if defect == 'wrong-map' else owner)

        with patch('sys.stderr') as log:
            exercise('valid')
            for defect in ('answered', 'late', 'timeout', '503', 'unfinished', 'persistent', 'pending',
                           'language', 'extra', 'anonymous', 'proxy', 'duplicate', 'same-document', 'wrong-map',
                           'stale', 'unmounted', 'old-catalogue', 'old-image-0', 'old-image-1', 'primary', 'geometry',
                           'layers', 'selected', 'error', 'unrelated', 'no-transition'):
                with self.subTest(defect=defect), self.assertRaises(RuntimeError):
                    exercise(defect)
            self.assertNotIn('apiToken', str(log.mock_calls))

    def test_directory_transition_keeps_the_original_request_and_layers(self):
        from macos.dual_readiness import verify_directory_transition
        layers = ['a', 'b']
        failed = dict(status='directory_failed', epoch='', id='request', ms=1, aliases=layers)
        restored = dict(status='rendered', epoch='1', id='request', ms=2, aliases=layers, provider='govmap')
        verify_directory_transition([failed, restored], layers)
        for events in ([restored], [failed, failed, restored], [failed, dict(restored, id='changed')],
                       [dict(failed, aliases=['a']), restored], [failed, dict(restored, aliases=[])],
                       [failed, dict(restored, provider='local')], [failed, dict(restored, ms=0)]):
            with self.subTest(events=events), self.assertRaises(RuntimeError):
                verify_directory_transition(events, layers)

    def test_directory_recovery_spends_one_private_allowance_without_replay(self):
        from macos import dual_readiness as gate
        for origin, allowed, interrupt in ((ORIGIN, True, True), (ORIGIN, False, True), (ORIGIN, True, False),
                                           ('https://example.org', True, True), ('http://127.0.0.1:31982', True, True)):
            receipt = {}
            with patch.object(gate, 'check_map_start', return_value='directory_recovery') as start:
                def run():
                    return gate.check_staged_map(None, origin, True, 390, 844, receipt,
                                                 allow_recovery=allowed, interrupt=interrupt, record=gate.PLAN)
                if origin == ORIGIN and allowed and interrupt:
                    self.assertEqual(run(), 'directory_recovery')
                    self.assertEqual(receipt['govmap_recovery'], dict(request='layer directory', initial_status=502,
                        verified_status=200, record=gate.PLAN, interrupted=True, outcome='directory_recovery'))
                    start.assert_called_once()
                    start.reset_mock()
                with self.assertRaises(RuntimeError):
                    run()
                start.assert_called_once()

    def test_public_200_cancellation_requires_one_clean_private_replay(self):
        from macos import dual_readiness as gate

        def exercise(defect):
            browser = Mock()
            pages = [Mock(), Mock()]
            browser.new_page.side_effect = pages
            receipt = {'govmap_recovery': {}} if defect == 'spent' else {}
            origin = 'https://reader.example.invalid' if defect == 'public-site' else ORIGIN

            def controls(page, origin, reader, width, record, interrupt, statuses):
                first = page is pages[0]
                if not first:
                    pages[0].close.assert_called_once()
                audit = page.expose_binding.call_args.args[1].__self__
                owner = Mock(url=origin+'/govmap-focus.html')
                frame = Mock(url=gate.GOVMAP+'/', parent_frame=owner)
                owner.child_frames = [frame]

                def get(url, resource='xhr', done=True, code=200):
                    req = Mock(url=url,method='GET',frame=frame,resource_type=resource,redirected_from=None)
                    audit.request(req)
                    audit.response(Mock(request=req, status=code, ok=code==200,
                                        from_service_worker=defect=='proxied',
                                        headers={'content-type':'image/png'}))
                    if done is not None:
                        audit.complete(req,done)
                    if resource=='xhr':
                        statuses.append(code)

                url = gate.GOVMAP+gate.CATALOGUE+'?language=he'
                done = (defect=='finished') if first else defect!='aborted-replay'
                get(url,done=None if first and defect=='pending' else done,
                    code=204 if defect=='not-200' else 200)
                if first or defect=='repeat':
                    audit.event(dict(frame=frame),'cancel')
                    if defect!='no-exception':
                        audit.exception(SimpleNamespace(name='CanceledError',message='canceled'))
                if defect=='navigation':
                    dict(c.args for c in page.on.call_args_list)['framenavigated'](frame)
                get(url+'&apiToken='+('changed' if not first and defect=='different' else 'key'),
                    done=defect!='failed-auth')
                get(gate.BASEMAPS+'/backgroundMaps/streets_and_buildings_9_2026/1','image')
                if defect!='no-aerial' and (first or defect!='replay-no-aerial'):
                    get(gate.BASEMAPS+'/tms/orto2025me_update/1','image')
                audit.event(dict(frame=owner),'render',dict(primary=True,background=0,
                            geometry=defect!='geometry',layers=defect!='layers'))
                if defect=='other':
                    audit.exception(SimpleNamespace(name='Error', message='unrelated'))
                return 'local_then_govmap' if not first and defect=='changed-path' else 'direct_govmap'

            with patch.object(gate,'map_controls',controls), patch('sys.stderr') as log:
                def run():
                    return gate.check_staged_map(browser,origin,True,1280,900,receipt,
                                                 allow_recovery=defect!='disabled')
                if defect in ('headers','finished'):
                    self.assertEqual(run(),'direct_govmap')
                    self.assertEqual(receipt['govmap_recovery']['request'],'public catalogue cancellation')
                    self.assertEqual(receipt['govmap_recovery']['initial_status'],200)
                else:
                    with self.assertRaises(RuntimeError):
                        run()
                    self.assertEqual(receipt,{'govmap_recovery': {}} if defect=='spent' else {})
                self.assertNotIn('apiToken',str(log.write.call_args_list))
            replay = defect in ('headers','finished','different','repeat','aborted-replay',
                                'replay-no-aerial','changed-path')
            self.assertEqual(browser.new_page.call_count,2 if replay else 1)
            for page in pages[:2 if replay else 1]:
                page.close.assert_called_once()

        for defect in ('headers','finished','different','repeat','aborted-replay','replay-no-aerial',
                       'changed-path','spent','disabled','public-site','navigation','proxied','not-200',
                       'failed-auth','pending','no-exception','no-aerial','geometry','layers','other'):
            with self.subTest(defect=defect):
                exercise(defect)

    def test_staged_catalogue_http_502_is_limited_to_one_verified_recovery(self):
        from macos import dual_readiness as gate
        for defect in ('none','repeat','no-sdk-error','wrong-query','screen','unrelated','no-images','no-content','proxied'):
            browser=Mock()
            pages=[Mock(),Mock()]
            browser.new_page.side_effect=pages
            def controls(page,origin,reader,width,record,interrupt,statuses):
                initial=page is pages[0]
                audit=page.expose_binding.call_args.args[1].__self__
                owner=Mock(url=origin+'/govmap-focus.html')
                frame=Mock(url=gate.GOVMAP+'/',parent_frame=owner)
                owner.child_frames=[frame]
                def done(url,code,resource='xhr'):
                    request=Mock(url=url,method='GET',frame=frame,resource_type=resource,redirected_from=None)
                    audit.request(request)
                    audit.response(Mock(request=request,status=code,ok=code==200,from_service_worker=defect=='proxied' and not initial,
                                        headers={'content-type':'image/png'}))
                    audit.complete(request,True)
                code=502 if initial or defect=='repeat' else 200
                companion=204 if not initial and defect=='no-content' else 200
                statuses.extend([companion,code])
                done(gate.GOVMAP+gate.CATALOGUE,companion)
                token='different' if not initial and defect=='wrong-query' else 'fixed'
                done(gate.GOVMAP+gate.CATALOGUE+'?apiToken='+token,code)
                if code==502 and defect!='no-sdk-error':
                    audit.event(dict(frame=frame),'catalogue502')
                    audit.exception(SimpleNamespace(name='AxiosError',message='Request failed with status code 502'))
                if defect=='unrelated':
                    audit.exception(SimpleNamespace(name='TypeError',message='other'))
                if defect!='no-images':
                    for path in ('/backgroundMaps/streets_and_buildings_9_2026/','/tms/orto2025me_update/'):
                        done(gate.BASEMAPS+path+'1/2/3.png',200,'image')
                audit.event(dict(frame=owner),'render',dict(primary=True,geometry=True,layers=defect!='screen'))
                return 'direct_govmap'
            with self.subTest(defect=defect),patch.object(gate,'map_controls',controls),patch('sys.stderr'):
                receipt={}
                if defect=='none':
                    gate.check_staged_map(browser,ORIGIN,True,390,844,receipt,allow_recovery=True)
                    self.assertEqual(receipt['govmap_recovery']['request'],'authenticated')
                else:
                    with self.assertRaises(RuntimeError):
                        gate.check_staged_map(browser,ORIGIN,True,390,844,receipt,allow_recovery=True)
                    self.assertFalse(receipt)
                self.assertEqual(browser.new_page.call_count,2 if defect in ('none','repeat','wrong-query','no-content','proxied') else 1)

    def test_anonymous_probe_recovery_binds_actual_failure_before_reading_headers(self):
        from macos import dual_readiness as gate
        probes = [('guest profile', 'GET', 'xhr', '/api/users-management/me?lang=he'),
                  ('guest refresh', 'GET', 'xhr', '/api/users-management/refresh'),
                  ('guest account', 'POST', 'fetch', '/api/layers-catalog/api/auth')]

        def observe(code, failure, defect=None):
            owner = Mock(url=ORIGIN+'/govmap-focus.html')
            frame = Mock(url=gate.GOVMAP+'/', parent_frame=owner)
            owner.child_frames = [frame]
            audit = gate.MapAudit(Mock(), ORIGIN)

            def send(url, status, method='GET', resource='xhr', probe=False):
                req = Mock(url=url, frame=frame, method=method, resource_type=resource,
                           post_data_buffer=b'guest' if method == 'POST' else None, redirected_from=None)

                def respond():
                    audit.response(Mock(request=req, status=status, ok=status == 200,
                                        from_service_worker=False, headers={'content-type':'image/png'}))
                    audit.complete(req, not (probe and defect == 'incomplete'))
                    return {'cookie':'session'} if defect == 'signed-in' else {}

                req.all_headers.side_effect = respond
                audit.request(req)
                if not probe:
                    respond()

            send(gate.GOVMAP+gate.CATALOGUE+'?apiToken=test', 200)
            for path in ('/backgroundMaps/streets_and_buildings_9_2026/', '/tms/orto2025me_update/'):
                send(gate.BASEMAPS+path+'1', 200, resource='image')
            audit.event({'frame':owner}, 'render', dict(primary=True, geometry=True, layers=True))
            for name, method, resource, path in probes:
                if name == failure and defect == 'absent':
                    continue
                status = code if name == failure else 401
                send(gate.GOVMAP+path, status, method, resource, True)
                if method == 'GET':
                    suffix = ('&' if '?' in path else '?') + 'other=1'
                    send(gate.GOVMAP+path+(suffix if defect == 'different' else ''), 401, method, resource, True)
            return audit

        for kind, *_ in probes:
            with self.subTest(kind=kind), patch('sys.stderr'):
                with self.assertRaises(gate.OptionalGovMap502) as raised:
                    observe(502, kind).verify('direct_govmap')
                self.assertEqual(raised.exception.kind, kind)
                fresh = observe(401, kind)
                self.assertEqual(fresh.optional_resource(kind, 401), raised.exception.resource)
                fresh.verify('direct_govmap')
                for defect in ('signed-in', 'incomplete', 'absent'):
                    with self.assertRaises(RuntimeError):
                        observe(502, kind, defect).optional_resource(kind, 502)
                    with self.assertRaises(RuntimeError):
                        observe(401, kind, defect).optional_resource(kind, 401)
                if kind in ('guest profile', 'guest refresh'):
                    with self.assertRaises(RuntimeError):
                        observe(401, kind, 'different').optional_resource(kind, 401)

    def test_detached_viewer_needs_exact_script_recovery(self):
        from macos import dual_readiness as gate
        for defect in ('none', 'aborted', 'mounted', 'early', 'short', 'wrong-viewer', 'http', 'transport',
                       'other-error', 'late-config', 'no-progress', 'replay-missing', 'replay-wrong-frame'):
            with self.subTest(defect=defect):
                audit = gate.MapAudit(Mock(), ORIGIN)
                owner, viewer = Mock(), Mock()
                events = [dict(status=status, ms=ms, epoch=epoch, id=1, complete=False, provider=provider)
                          for status,ms,epoch,provider in [('starting',0,'',None),('frame_loaded',500,'',None),
                                                          ('rendered',5550,'1','local')]]
                def part(kind, frame, name, **kw):
                    req = Mock(url=gate.GOVMAP+'/assets/'+name)
                    audit.boot[req] = dict(owner=owner, frame=frame, kind=kind, **kw)
                    return req
                part('configuration', owner, 'config', start=0, end=6 if defect=='late-config' else .1,
                     done=True, status=200)
                part('GovMap SDK', owner, 'sdk', done=True, status=200)
                part('provider document', viewer, 'viewer', done=True, status=200)
                script = 'provider static script'
                if defect != 'no-progress':
                    part(script, viewer, 'one.js', done=True, status=200)
                part(script, viewer, 'two.js', start=4 if defect=='short' else .5)
                req = part(script, Mock() if defect=='wrong-viewer' else viewer, 'three.js', start=.6)
                if defect in ('aborted', 'transport'):
                    audit.boot[req].update(done=False, end=5.39,
                                           failure='net::ERR_ABORTED' if defect=='aborted' else 'net::ERR_FAILED')
                    audit.failed.append((None, script))
                if defect == 'http':
                    audit.boot[req]['status'] = 502
                if defect == 'other-error':
                    audit.failed.append((None, 'Reader'))
                if defect != 'mounted':
                    audit.detached[viewer] = 4 if defect=='early' else 5.4
                if defect not in ('none', 'aborted', 'replay-missing', 'replay-wrong-frame'):
                    with self.assertRaises(RuntimeError):
                        audit.slow_start(owner, '5400', events)
                    continue
                self.assertEqual(audit.slow_start(owner, '5400', events), script)
                self.assertEqual(len(audit.stalled), 2)
                fresh = Mock()
                part(script, fresh, 'two.js', done=True, status=200)
                part(script, viewer if defect=='replay-wrong-frame' else fresh, 'three.js',
                     done=defect!='replay-missing', status=200)
                if defect.startswith('replay'):
                    with self.assertRaisesRegex(RuntimeError, 'script recovery'):
                        audit.verify_scripts(fresh, audit.stalled)
                else:
                    audit.verify_scripts(fresh, audit.stalled)

    def test_backgrounds_must_finish_in_the_same_mounted_viewer(self):
        from macos.dual_readiness import native_images
        host, mounted, stale = Mock(), Mock(), Mock()
        host.content_frame.locator.return_value.element_handle.return_value.content_frame.return_value = mounted
        images = {stale: {0, 1}, mounted: set()}
        self.assertFalse(native_images(images, host, 0, 'initial'))
        images[mounted].add(0)
        self.assertTrue(native_images(images, host, 0, 'initial'))
        self.assertFalse(native_images(images, host, 1, 'selected'))
        images[mounted] = {1}
        self.assertFalse(native_images(images, host, 1, 'selected'))
        images[mounted].add(0)
        self.assertTrue(native_images(images, host, 1, 'selected'))

    def test_only_tiles_cancelled_at_the_verified_viewer_deadline_can_recover(self):
        from macos import dual_readiness as gate
        for fault in ('valid', 'other', 'failed', 'early', 'no detach', 'auth', 'script',
                      'reader', 'wrong request', 'no tile', 'unconfirmed time', 'no script',
                      'broken directory', 'pending directory', 'public cancelled'):
            with self.subTest(fault=fault):
                audit = gate.MapAudit(Mock(), ORIGIN)
                owner, viewer, doc = Mock(), Mock(), {}
                audit.boot = {i: dict(kind=kind, frame=viewer, owner=owner, start=0, end=1,
                                      status=200, done=fault != 'script' or i != 3)
                              for i,kind in enumerate(['configuration','GovMap SDK','provider document',
                                                       'provider static script'])}
                audit.optional = [(doc, dict(kind=k, status=200, done=True, valid=True, direct=True,
                                             language='he', frame=viewer)) for k in ('public','authenticated')]
                if fault == 'no script':
                    audit.boot.pop(3)
                if fault in ('broken directory', 'pending directory', 'public cancelled'):
                    audit.directory.append(dict(frame=viewer, direct=True, valid=True, auth=fault != 'public cancelled',
                                                done=False if fault != 'pending directory' else None,
                                                failure='net::ERR_FAILED' if fault == 'broken directory' else 'net::ERR_ABORTED'))
                if fault == 'auth':
                    audit.optional[-1][1]['status'] = 502
                if fault != 'no detach':
                    audit.detached[viewer] = 5.4
                if fault != 'no tile':
                    audit.aborted_images = [(Mock() if fault == 'other' else viewer, doc,
                                             'net::ERR_FAILED' if fault == 'failed' else 'net::ERR_ABORTED',
                                             4 if fault == 'early' else 5.41)] * 16
                audit.failed = [(doc, 'native image')] * 16
                if fault == 'reader':
                    audit.errors.append('Reader HTTP 502')
                events = [dict(status='starting', epoch='', ms=0, id=1, complete=False),
                          dict(status='frame_loaded', epoch='', id=1, ms=500, complete=False),
                          dict(status='rendered', provider='local', epoch='1', ms=5570,
                               id=2 if fault == 'wrong request' else 1)]
                if fault in ('valid', 'public cancelled'):
                    self.assertEqual(audit.slow_start(owner, '5400', events), 'viewer exit')
                else:
                    with self.assertRaises(RuntimeError):
                        audit.slow_start(owner, None if fault == 'unconfirmed time' else '5400', events)

    def test_cold_delay_requires_the_owner_to_cancel_a_slow_download_at_its_deadline(self):
        from macos import dual_readiness as gate
        for defect in ('none', 'partial', 'wrong-owner', 'config', 'fast', 'xhr', 'other-error',
                       'network-error', 'late', 'manual', 'camera', 'changed-record'):
            with self.subTest(defect=defect):
                audit = gate.MapAudit(Mock(), ORIGIN)
                owner = Mock(url=ORIGIN+'/govmap-focus.html')
                partial = defect == 'partial'
                config = Mock(frame=owner, url=ORIGIN+'/context-api/map-config', resource_type='fetch',
                              method='GET', redirected_from=None)
                req = Mock(frame=Mock(url=gate.GOVMAP+'/', parent_frame=owner) if partial else owner,
                           url=gate.GOVMAP+('/assets/main.js' if partial else '/govmap/api/govmap.api.js'),
                           resource_type='xhr' if defect == 'xhr' else 'script', method='GET',
                           redirected_from=None, failure='net::ERR_FAILED' if defect == 'network-error'
                           else 'net::ERR_ABORTED')
                with patch.object(gate, 'monotonic', side_effect=[0, .02, .05, 1 if defect == 'fast' else 3.8]):
                    audit.request(config)
                    audit.response(Mock(request=config, status=403 if defect == 'config' else 200))
                    audit.complete(config, True)
                    audit.request(req)
                    audit.complete(req, False)
                if defect == 'other-error':
                    audit.errors.append('another error')
                limit = 5400 if partial else 3750
                events = [dict(status='starting', epoch='', ms=0, id=1, complete=False)]
                if partial or defect == 'camera':
                    events.append(dict(status='frame_loaded' if partial else 'camera_ready',
                                       epoch='', id=1, ms=800, complete=False))
                events.append(dict(status='rendered', provider='local', epoch='1',
                                   id=2 if defect == 'changed-record' else 1,
                                   ms=4200 if defect == 'late' else limit+120))
                if defect in ('none', 'partial'):
                    self.assertEqual(audit.slow_start(owner, str(limit), events),
                                     'provider static script' if partial else 'GovMap SDK')
                else:
                    with self.assertRaises(RuntimeError):
                        audit.slow_start(Mock() if defect == 'wrong-owner' else owner,
                                         None if defect == 'manual' else str(limit), events)

    def test_fresh_map_needs_both_native_backgrounds_on_the_mounted_viewer(self):
        from macos import dual_readiness as gate
        for defect in ('none', 'replaced', 'other-frame', 'no-aerial', 'failed-request', 'proxy', 'rejected'):
            with self.subTest(defect=defect):
                audit = gate.MapAudit(Mock(), ORIGIN)
                frame = Mock()
                public, auth = [dict(kind=kind, language=['he'], direct=defect != 'proxy', valid=True,
                                     done=True, status=200, resource=kind) for kind in ('public', 'authenticated')]
                doc = dict(gets=[public, auth], images={0} if defect == 'no-aerial' else {0, 1},
                           view=dict(primary=True, geometry=True, layers=True, background=0, selected=1, drawn=1),
                           replaced=True, rejections=int(defect == 'rejected'))
                audit.frames[frame] = doc
                audit.optional = [(doc, public), (doc, auth)]
                if defect == 'replaced':
                    del public['status']
                    public['done'] = False
                    audit.cancelled.append(doc)
                    audit.errors.append('cancel')
                    audit.failed.append((doc, 'public'))
                if defect == 'failed-request':
                    audit.failed.append((doc, 'native image'))
                audit.verify()
                if defect in ('none', 'replaced'):
                    audit.verify_cold_replay(frame)
                else:
                    with self.assertRaises(RuntimeError):
                        audit.verify_cold_replay(Mock() if defect == 'other-frame' else frame)

    def test_cold_delay_spends_one_private_recovery_and_needs_a_native_result(self):
        from macos import dual_readiness as gate
        for case in ('native', 'public', 'development', 'spent', 'unproven', 'interrupted',
                     'second-delay', 'local', 'new-error'):
            with self.subTest(case=case):
                failure = gate.LocalStartup()
                if case != 'unproven':
                    failure.verified_delay = 'GovMap SDK'
                receipt = {'govmap_recovery': {}} if case == 'spent' else {}
                origin = {'public': 'https://example.org', 'development': 'http://127.0.0.1:31982'}.get(case, ORIGIN)
                replay = {'second-delay': gate.LocalStartup(), 'local': 'local_then_govmap',
                          'new-error': RuntimeError('image error')}.get(case, 'direct_govmap')
                with patch.object(gate, 'check_map_start', side_effect=[failure, replay]) as start:
                    def run():
                        return gate.check_staged_map(None, origin, True, 390, 844, receipt,
                                                     allow_recovery=True, interrupt=case == 'interrupted')
                    if case == 'native':
                        self.assertEqual(run(), 'direct_govmap')
                        self.assertEqual(receipt['govmap_recovery']['initial_status'], 'timeout')
                        self.assertEqual(start.call_args_list[0].args, start.call_args_list[1].args)
                        self.assertIs(start.call_args.kwargs['confirm'], failure)
                    else:
                        with self.assertRaises(RuntimeError):
                            run()
                        self.assertEqual(receipt, {'govmap_recovery': {}} if case == 'spent' else {})
                    self.assertEqual(start.call_count, 2 if case in ('native','second-delay','local','new-error') else 1)

    def test_optional_recheck_requires_private_staging_and_unused_budget(self):
        from macos import dual_readiness as gate
        for origin, reader, allowed in (('https://example.org', True, True), ('http://127.0.0.1:31982', True, True),
                                        (ORIGIN, False, True), (ORIGIN, True, False)):
            with self.subTest(origin=origin, reader=reader, allowed=allowed), patch.object(
                    gate, 'check_map_start', side_effect=gate.OptionalGovMap502('maintenance notice', b'x')) as run:
                with self.assertRaises(gate.OptionalGovMap502):
                    gate.check_staged_map(None, origin, reader, 390, 844, {}, allow_recovery=allowed)
                run.assert_called_once()

    def test_one_recovery_repeats_the_same_interruption_and_decision(self):
        from macos import dual_readiness as gate
        for restored in ('direct_govmap', 'local_then_govmap'):
            failure = gate.OptionalGovMap502('feature flags', b'x', 'direct_govmap')
            receipt = {}
            with patch.object(gate, 'check_map_start', side_effect=[failure, restored, failure]) as start:
                def run():
                    return gate.check_staged_map(None, ORIGIN, True, 1280, 900, receipt,
                                                 allow_recovery=True, interrupt=True, record=gate.PLAN)
                if restored == 'direct_govmap':
                    self.assertEqual(run(), restored)
                    self.assertTrue(receipt['govmap_recovery']['interrupted'])
                    with self.assertRaises(gate.OptionalGovMap502):
                        run()
                    self.assertEqual(start.call_count, 3)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'different map startup path'):
                        run()
                    self.assertFalse(receipt)
                for invocation in start.call_args_list:
                    self.assertTrue(invocation.kwargs['interrupt'])
                    self.assertEqual(invocation.kwargs['record'], gate.PLAN)

    def test_only_specific_non_imagery_401s_are_diagnostic(self):
        from macos.dual_readiness import MapAudit, GOVMAP, BASEMAPS
        url = BASEMAPS+'/tms/orto2025me_update/1/1/1.jpg'
        for endpoint, owner, headers, blocked in (
                (url, ORIGIN+'/govmap-focus.html', {}, False),
                (url, ORIGIN+'/govmap-focus.html', {'authorization': 'x'}, True),
                (GOVMAP+'/api/users-management/me', GOVMAP+'/', {}, False),
                (GOVMAP+'/api/layers-catalog/layer/layer_sport', GOVMAP+'/', {}, True),
                (GOVMAP+'/api/search-service/autocomplete', GOVMAP+'/', {}, True),
                (GOVMAP+'/api/other', GOVMAP+'/', {}, True),
                (ORIGIN+'/local-map.js', ORIGIN+'/', {}, True)):
            audit = MapAudit(Mock(), ORIGIN)
            req = Mock(method='GET', resource_type='fetch', url=endpoint, frame=Mock(url=owner), headers=headers)
            audit.response(Mock(request=req, status=401))
            self.assertEqual(bool(audit.errors), blocked)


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
        (self.site.parent / 'release.json').write_text(json.dumps({'citations': citations, 'files': {}}))
        self.write('publishers.json', {ident: {'sha256': digest} for ident,digest in citations.items()})

    def test_search_tables_are_pinned_to_the_approved_edition(self):
        path = manage.LOOKUPS[0]
        (self.site / path).parent.mkdir(parents=True)
        for name in manage.LOOKUPS:
            (self.site / name).write_text(json.dumps({'city': 'town', 'records': [
                {'doc': 'source', 'sha': 'approved'}]}))
        manage.check_lookups(self.site, {'source': 'approved'}, 'town')
        with self.assertRaises(ValueError):
            manage.check_lookups(self.site, {'source': 'other'}, 'town')
        with self.assertRaises(ValueError):
            manage.check_lookups(self.site, {'source': 'approved'}, 'other')
        self.assertNotEqual(manage.snapshot_id({str(path): 'before'}), manage.snapshot_id({str(path): 'after'}))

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

    def test_decision_alias_or_missing_citation_blocks_release(self):
        ref = {'required_source_sha256': ['pdf-hash']}
        self.write('evidence-aliases.json', {'evidence': 'doc-original'})
        preflight.check_source_bindings(ref, self.resident, {'doc-original': 'pdf-hash'}, {}, self.reviewed[1])
        with self.assertRaisesRegex(RuntimeError, 'sources missing'):
            preflight.check_source_bindings(ref, self.resident, {}, {}, self.reviewed[1])
        with self.assertRaisesRegex(RuntimeError, 'aliases differ'):
            preflight.check_source_bindings(ref, self.resident, {'doc-other': 'pdf-hash'}, {}, self.reviewed[1])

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
              patch.object(manage, 'stage_reader_route') as route,
              patch.object(manage, 'switch') as switch,
              patch.object(manage, 'publish_controller') as publish):
            with self.assertRaisesRegex(RuntimeError, 'Candidate failed parity'):
                manage.update_release(staged, {}, settings)
            verify.assert_called_once_with(staged, ORIGIN)
            route.assert_not_called()
            switch.assert_not_called()
            publish.assert_not_called()

    def test_update_verifies_before_switching_and_saving_controller(self):
        staged = Path('/release/candidate')
        settings = SimpleNamespace(reviewed_origin=ORIGIN, anonymous_local=True)
        events = Mock()
        with (patch.object(manage.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=123)),
              patch.object(manage, 'install_release', return_value=staged),
              patch.object(manage, 'verify_candidate', events.verify),
              patch.object(manage, 'stage_reader_route', events.route),
              patch.object(manage, 'switch', events.switch),
              patch.object(manage, 'publish_controller', events.publish)):
            manage.update_release(staged, {}, settings)
        self.assertEqual(events.mock_calls, [call.verify(staged, ORIGIN), call.route(staged, {}, None, 123),
                                            call.switch(staged, anonymous_local=True),
                                            call.publish(staged, 123)])

    def test_reader_routing_inherits_access_and_preserves_the_primary_route(self):
        primary = {'hostname': 'residents.example', 'service': 'http://127.0.0.1:29070',
                   'originRequest': {'access': {'required': True}}}
        fallback = {'service': 'http_status:404'}
        tunnel = {'ingress': [primary, fallback]}
        settings, combined = manage.reader_routing({'hostname': 'residents.example'}, tunnel,
                                                   'new.residents.example')
        self.assertEqual(tunnel['ingress'], [primary, fallback])
        self.assertEqual(settings['reader_hostname'], 'new.residents.example')
        self.assertEqual(combined['ingress'], [primary, {**primary, 'hostname': 'new.residents.example'}, fallback])
        with self.assertRaisesRegex(RuntimeError, 'subdomain'):
            manage.reader_routing({'hostname': 'residents.example'}, tunnel, 'other.example')

    def test_ui_changes_do_not_change_the_shared_data_fingerprint(self):
        manifest = {'resident/timeline.json': 'a'*64, 'resident/dashboard.html': 'b'*64,
                    'development/municipal_reader/site/reader.js': 'c'*64}
        ui = {**manifest, 'resident/dashboard.html': 'd'*64, 'development/municipal_reader/site/reader.js': 'e'*64}
        self.assertEqual(manage.snapshot_id(manifest), manage.snapshot_id(ui))
        self.assertNotEqual(manage.snapshot_id(manifest), manage.snapshot_id({**ui, 'resident/timeline.json': 'f'*64}))


if __name__ == '__main__':
    unittest.main()
