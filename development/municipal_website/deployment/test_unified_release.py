"""Check the public Reader mount with the real gateway and release assets."""
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / 'macos'))
from gateway import Gateway, LOCAL, ASSETS, READER_ASSETS
from release_assets import pin_gateway
from unified_site import PUBLIC, ROOT


class UnifiedRelease(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        site = base / 'site'
        self.resident = site / 'resident'
        self.resident.mkdir(parents=True)
        self.manifest = base / 'release.json'
        files = {}
        paths = set(PUBLIC.values())
        for url in ASSETS | READER_ASSETS:
            if url in READER_ASSETS:
                paths.add('development/municipal_reader/site' + url)
            elif url.startswith('/context-assets/'):
                paths.add('development/municipal_context_map/web/' + Path(url).name)
            else:
                paths.add('development/municipal_website/site' + url)
        for filename in paths:
            if not (Path(__file__).resolve().parents[3] / filename).is_file():
                continue
            file = site / filename
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes((Path(__file__).resolve().parents[3] / filename).read_bytes())
            files[filename] = sha256(file.read_bytes()).hexdigest()
        self.info = dict(files=files, reader_only=True, unified_reader=True,
                         email_accounts=True, google_accounts=True)
        self.manifest.write_text(json.dumps(self.info))
        self.hosts = ('residents.example', 'new.residents.example')
        self.gateway = self.enterContext(Gateway((LOCAL, 0), 0, {
            'anonymous': True, 'reader_only': True, 'hostname': self.hosts[0],
            'reader_hostname': self.hosts[1]}, {}, {}))

    def request(self, host, path, method='GET'):
        http = HTTPConnection(LOCAL, self.gateway.server_port, timeout=4)
        try:
            http.request(method, path, headers={'Host': host, 'X-Forwarded-Proto': 'https'})
            response = http.getresponse()
            return response.status, response.headers, response.read()
        finally:
            http.close()

    def test_identical_pinned_public_mount(self):
        pin_gateway(self.gateway, self.resident)
        worker = Thread(target=self.gateway.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.gateway.shutdown)
        pin = sha256(self.manifest.read_bytes()).hexdigest()
        self.assertEqual(self.request(self.hosts[0], ROOT)[0], 503)
        self.gateway.ready = True
        pages = []
        for host in self.hosts:
            status, headers, _ = self.request(host, '/?record=abc')
            self.assertEqual((status, headers['Location']), (302, ROOT + '?record=abc'))
            status, headers, body = self.request(host, ROOT)
            pages.append(body)
            self.assertEqual((status, headers['X-Reader-Release']), (200, pin))
            self.assertIn('no-store', headers['Cache-Control'])
            self.assertIn('script-src', headers['Content-Security-Policy'])
            self.assertIn(('./app.js?__release=' + pin).encode(), body)
            self.assertNotIn(b'localKatzrin', body)
            status, _, script = self.request(host, ROOT + 'app.js?__release=' + pin)
            self.assertEqual(status, 200)
            self.assertIn(('./catalog.js?__release=' + pin).encode(), script)
            self.assertEqual(self.request(host, ROOT + 'app.js?__release=' + '0'*64)[0], 409)
            for private in ('serve.py', 'resident-guide.js', '../account.sqlite3', 'app.js?other=1'):
                self.assertEqual(self.request(host, ROOT + private)[0], 404)
            self.assertGreaterEqual(self.request(host, ROOT, 'POST')[0], 400)
        self.assertEqual(*pages)
        self.assertGreaterEqual(self.request('other.example', ROOT)[0], 400)

    def test_refuse_partial_or_modified_release(self):
        for setting in ('reader_only', 'google_accounts', 'email_accounts'):
            self.manifest.write_text(json.dumps({**self.info, setting: False}))
            with self.assertRaisesRegex(ValueError, 'Incomplete unified'):
                pin_gateway(self.gateway, self.resident)
        self.manifest.write_text(json.dumps(self.info))
        (self.resident.parent / PUBLIC['app.js']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Unverified resident'):
            pin_gateway(self.gateway, self.resident)


class NavigationCoverage(unittest.TestCase):
    def test_reject_shared_omissions_on_both_hosts(self):
        from dual_readiness import check_map_navigation
        presentation = dict(episodes=[dict(id='a')], topic_graph=dict(scenarios=[dict(id='b')]))
        timeline = dict(events={'e': {}}, issues=[dict(id='i')], questions=[dict(id='q')],
                        menu_questions=[dict(kind='map-question', id='m')])
        stories = dict.fromkeys(('record:a', 'scenario:b', 'stage:e', 'project:i', 'question:q',
                                 'map-question:m'), {'mode': 'needs_review'})
        geo = dict(map_stories=stories, map_guides={'groups': ['g']})
        check_map_navigation(presentation, timeline, geo)
        for omitted in stories:
            partial = {k: v for k, v in stories.items() if k != omitted}
            with self.assertRaisesRegex(RuntimeError, 'map navigation'):
                check_map_navigation(presentation, timeline, dict(geo, map_stories=partial))
        with self.assertRaisesRegex(RuntimeError, 'map guides'):
            check_map_navigation(presentation, timeline, dict(geo, map_guides={}))
