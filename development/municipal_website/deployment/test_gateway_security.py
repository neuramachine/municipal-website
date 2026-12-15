import gzip
from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'macos'))
from gateway import CITY, Gateway, LOCAL, PAGE, READER_INTERNAL
from resident_server import Handler, SITE, load_app_page


@contextmanager
def serving(server):
    with server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class MapSourceTests(unittest.TestCase):
    def test_page_excerpts_do_not_alias_the_whole_document(self):
        from resident_server import map_documents
        publications = {'excerpt': {'sha256': 'a', 'source_version': {'publisher_sha256': 'b', 'publisher_pages': [2]}},
                        'version': {'sha256': 'c'}}
        versions = {'d': {'document_id': 'version', 'sha256': 'c'}}
        self.assertEqual(map_documents(publications, versions), {'a': 'excerpt', 'c': 'version', 'd': 'version'})
        with self.assertRaises(ValueError):
            map_documents(publications, {'d': {'document_id': 'version', 'sha256': 'e'}})


    def test_unsourced_context_does_not_shift_marker_witnesses(self):
        from resident_server import resident_place
        data = {'episodes': [{'id': 'r', 'subject': 's', 'date': '2025', 'municipality_id': CITY,
                              'evidence_ids': ['e']}],
                'evidence': [{'id': 'e', 'physical_pages': [1]}],
                'municipalities': [{'id': CITY, 'name_he': 'city'}]}
        def point(key):
            return dict(id=key, name_he=key, kind='plan', provider='map', limit_he='note',
                        geometry={}, source_sha='a' * 64, map_url='https://www.govmap.gov.il/' + key)
        context = {**point('context'), 'source_sha': ''}
        place = resident_place('r', data, [context, point('a'), context, point('b')])
        self.assertEqual([(x['id'], x['source_url']) for x in place['features']],
                         [(k, 'https://www.govmap.gov.il/' + k) for k in ('a', 'b')])
        self.assertIsNone(resident_place('r', data, [context]))
        archived = resident_place('r', data, [point('a')], {'a' * 64: 'doc-' + 'b' * 20})
        self.assertEqual(archived['features'][0]['source_url'], '/context-api/corpus-source/doc-' + 'b' * 20)


class GatewaySecurityTests(unittest.TestCase):
    public = {'Host': 'residents.example', 'X-Forwarded-Proto': 'https'}

    @classmethod
    def setUpClass(cls):
        origin = ThreadingHTTPServer((LOCAL, 0), Handler)
        origin.edition = SimpleNamespace(records={}, pages={
            PAGE: load_app_page(SITE / 'site/progress-timeline/index.html'),
            '/govmap-focus.html': load_app_page(SITE / 'site/govmap-focus.html', map_sdk=True),
        })
        cls.enterClassContext(serving(origin))
        cls.gateway = cls.enterClassContext(serving(Gateway(
            (LOCAL, 0), origin.server_port, {'anonymous': True, 'hostname': cls.public['Host']},
            {}, {'/api/presentation': b'{"episodes":[]}'})))
        cls.gateway.ready = True

    def request(self, method, path, headers, body=None):
        conn = HTTPConnection(LOCAL, self.gateway.server_port, timeout=3)
        try:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            return response.status, response.headers, response.read()
        finally:
            conn.close()

    def test_timeline_compression_preserves_bytes_and_cache_policy(self):
        path = '/progress-timeline/reviewed.json'
        body = b'{"events":[]}' + b' ' * 2048
        with serving(Gateway((LOCAL, 0), 1, {'anonymous': True}, {}, {path: body})) as gateway:
            gateway.ready = True
            for encoding in ('gzip, br', 'gzip;q=0', 'identity'):
                conn = HTTPConnection(LOCAL, gateway.server_port, timeout=3)
                try:
                    conn.request('GET', path, headers={'Accept-Encoding': encoding})
                    res = conn.getresponse()
                    self.assertEqual(res.status, 200)
                    self.assertIn('no-store', res.getheader('Cache-Control'))
                    self.assertEqual(res.getheader('Vary'), 'Accept-Encoding')
                    if encoding == 'gzip, br':
                        self.assertEqual(res.getheader('Content-Encoding'), 'gzip')
                        self.assertEqual(gzip.decompress(res.read()), body)
                    else:
                        self.assertIsNone(res.getheader('Content-Encoding'))
                        self.assertEqual(res.read(), body)
                finally:
                    conn.close()

    def test_reader_only_serves_both_hosts_without_opening_private_routes(self):
        primary = self.public['Host']
        settings = {'anonymous': True, 'hostname': primary, 'reader_hostname': 'new.' + primary,
                    'reader_only': True}
        origin = ThreadingHTTPServer((LOCAL, 0), Handler)
        origin.edition = SimpleNamespace(pages={PAGE: (b'old', ''), READER_INTERNAL + PAGE: (b'reader', '')})
        with serving(origin), serving(Gateway((LOCAL, 0), origin.server_port, settings, {}, {})) as gateway:
            gateway.ready = True
            for host in (primary, 'new.' + primary):
                for path, status in ((PAGE, 200), (READER_INTERNAL + PAGE, 404), ('/admin', 404)):
                    with self.subTest(host=host, path=path):
                        conn = HTTPConnection(LOCAL, gateway.server_port, timeout=3)
                        try:
                            conn.request('GET', path, headers={**self.public, 'Host': host})
                            response = conn.getresponse()
                            self.assertEqual(response.status, status)
                            if status == 200:
                                self.assertEqual(response.read(), b'reader')
                        finally:
                            conn.close()

    def test_reader_uses_a_host_specific_view_with_shared_scope_and_data(self):
        resident = {'/api/presentation': b'{"episodes":[]}'}
        primary = self.public['Host']
        reader = {**self.public, 'Host': 'new.' + primary}
        origin = ThreadingHTTPServer((LOCAL, 0), Handler)
        digest, source = 'a' * 64, 'doc-' + 'a' * 20
        previews = SimpleNamespace(get=lambda ident, page: (b'{"kind":"pdf"}', 'application/json', digest))
        origin.edition = SimpleNamespace(reader_previews=previews, pages={
            PAGE: (b'original presentation', ''),
            READER_INTERNAL + PAGE: (b'reader presentation', ''),
        })
        with serving(origin), serving(Gateway(
                (LOCAL, 0), origin.server_port, {'anonymous': True, 'hostname': primary,
                                                'reader_hostname': reader['Host']},
                {source: digest}, resident, snapshot='b' * 64)) as gateway:
            gateway.ready = True
            def get(host, path):
                conn = HTTPConnection(LOCAL, gateway.server_port, timeout=3)
                try:
                    conn.request('GET', path, headers=host)
                    response = conn.getresponse()
                    return response.status, response.getheader('X-Municipal-Edition'), response.read()
                finally:
                    conn.close()
            self.assertEqual(get(self.public, PAGE)[2], b'original presentation')
            self.assertEqual(get(reader, PAGE)[2], b'reader presentation')
            self.assertEqual(get(self.public, '/api/presentation'), get(reader, '/api/presentation'))
            self.assertEqual(get(reader, '/api/presentation')[1], 'b' * 64)
            preview = '/context-api/reader-source/' + source
            self.assertEqual(get(reader, preview)[0], 200)
            self.assertEqual(get(self.public, preview)[0], 404)
            self.assertEqual(get(reader, preview + '?live=1')[0], 404)
            self.assertEqual(get(reader, READER_INTERNAL + PAGE)[0], 404)
            self.assertEqual(get(reader, '/context-api/reader-source/doc-' + '1' * 20)[0], 404)
            self.assertEqual(get(reader, '/api/presentation?municipality=municipality-akko')[0], 404)

    def test_reader_text_source_declares_utf8_without_changing_registered_bytes(self):
        body = 'מכתב החלטה ודרישות פתוחות'.encode()
        digest = sha256(body).hexdigest()
        source = 'doc-' + digest[:20]
        with TemporaryDirectory() as folder:
            file = Path(folder) / 'source.txt'
            file.write_bytes(body)
            origin = ThreadingHTTPServer((LOCAL, 0), Handler)
            origin.edition = SimpleNamespace(pages={}, catalog=SimpleNamespace(
                source=lambda ident: (file, 'text/plain', digest)))
            with serving(origin), serving(Gateway((LOCAL, 0), origin.server_port,
                    {'anonymous': True}, {source: digest}, {}, local_reader=True)) as reader:
                reader.ready = True
                conn = HTTPConnection(LOCAL, reader.server_port, timeout=3)
                try:
                    conn.request('GET', '/context-api/corpus-source/' + source)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers.get_content_charset(), 'utf-8')
                    self.assertEqual(response.read(), body)
                finally:
                    conn.close()

    def test_public_headers_cover_pages_data_redirects_and_errors(self):
        for method, path, status in [('GET', PAGE, 200), ('HEAD', PAGE, 200),
                                     ('GET', '/api/presentation', 200), ('GET', '/', 302),
                                     ('GET', '/missing-page', 404)]:
            with self.subTest(path=path, method=method):
                code, headers, body = self.request(method, path, self.public)
                self.assertEqual(code, status)
                self.assertEqual(headers.get_all('Strict-Transport-Security'), ['max-age=31536000'])
                self.assertEqual(headers.get_all('X-Frame-Options'), ['SAMEORIGIN'])
                self.assertEqual(headers.get_all('X-Content-Type-Options'), ['nosniff'])
                self.assertEqual(headers.get_all('Cache-Control'), ['private, no-store'])
                self.assertEqual(headers.get_all('Referrer-Policy'), ['strict-origin-when-cross-origin'])
                if method == 'HEAD':
                    self.assertEqual(body, b'')

    def test_http_and_loopback_do_not_set_hsts(self):
        status, headers, _ = self.request('GET', '/', {**self.public, 'X-Forwarded-Proto': 'http'})
        self.assertEqual((status, headers['Location']), (308, 'https://residents.example/'))
        self.assertNotIn('Strict-Transport-Security', headers)
        status, headers, _ = self.request('GET', PAGE, {'X-Forwarded-Proto': 'https'})
        self.assertEqual(status, 200)
        self.assertNotIn('Strict-Transport-Security', headers)

    def test_only_map_page_can_load_the_official_map_script(self):
        for path in (PAGE, '/govmap-focus.html'):
            status, headers, _ = self.request('GET', path, self.public)
            self.assertEqual(status, 200)
            sources = next(d.split()[1:] for d in headers['Content-Security-Policy'].split(';')
                           if d.strip().startswith('script-src '))
            if path == PAGE:
                self.assertEqual(sources[0], "'self'")
                self.assertEqual(len(sources), 2)
                self.assertRegex(sources[1], r"^'sha256-[A-Za-z0-9+/]{43}='$")
            else:
                self.assertEqual(sources, ["'self'", 'https://www.govmap.gov.il'])

    def test_script_digest_matches_browser_line_endings_and_excludes_json(self):
        with TemporaryDirectory() as directory:
            page = Path(directory) / 'dashboard.html'
            body = b'<script type="application/json">null</script><script>/* app */\r\n</script>'
            page.write_bytes(body)
            served, policy = load_app_page(page)
            digest = b64encode(sha256(b'/* app */\n').digest()).decode('ascii')
            self.assertEqual(served, body)
            self.assertIn(f"script-src 'self' 'sha256-{digest}';", policy)
            page.write_bytes(body + b'<script>/* second block */</script>')
            with self.assertRaisesRegex(ValueError, 'Multiple application startup scripts'):
                load_app_page(page)
            page.write_bytes(b'<script src="/app.js"></script>')
            self.assertIn("script-src 'self';", load_app_page(page)[1])

    def test_incomplete_questions_leave_answer_capacity_available(self):
        headers = {**self.public, 'Origin': 'https://residents.example', 'Content-Type': 'application/json'}
        with patch.object(self.gateway, 'allow_answer') as reserve:
            status, _, _ = self.request('POST', '/context-api/ask', headers, b'{"query":"  "}')
            self.assertEqual(status, 400)
            reserve.assert_not_called()

    def test_valid_question_reaches_the_resident_answer_service(self):
        headers = {**self.public, 'Origin': 'https://residents.example', 'Content-Type': 'application/json'}
        result = {'status': 'insufficient_evidence', 'results': [], 'statements': []}
        with patch('resident_server.local_answers.ask', return_value=result) as answer:
            status, _, _ = self.request('POST', '/context-api/ask', headers, b'{"query":"Meeting date?"}')
            self.assertEqual(status, 200)
            answer.assert_called_once_with('Meeting date?', 'municipality-katzrin', '')
