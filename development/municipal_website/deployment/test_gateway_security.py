import gzip
import json
from xml.etree import ElementTree
from base64 import b64encode
from contextlib import closing, contextmanager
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
from gateway import CITY, Gateway, LOCAL, PAGE, READER_INTERNAL, resolve_context
from resident_server import Handler, READER, SITE, load_app_page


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
        origin.edition = SimpleNamespace(reader_previews=object(),
                                         pages={PAGE: (b'old', ''), READER_INTERNAL + PAGE: (b'reader', '')})
        with serving(origin), serving(Gateway((LOCAL, 0), origin.server_port, settings, {}, {})) as gateway:
            gateway.ready = True
            # Discover public modules from disk, independently of the gateway allowlist.
            # A missing or misdirected import prevents the entire Reader from loading.
            root = READER / 'site'
            assets = {'/' + file.relative_to(root).as_posix(): file.read_bytes()
                      for file in root.rglob('*.js') if file != root / 'research-corpus.js'}
            self.assertIn('/progress-timeline/public-duties.js', assets)
            self.assertIn('/progress-timeline/duty-records.js', assets)
            for host in (primary, 'new.' + primary):
                for path, status in [(PAGE, 200), (READER_INTERNAL + PAGE, 404), ('/admin', 404),
                                     ('/research-corpus.js', 404), *[(path, 200) for path in assets]]:
                    with self.subTest(host=host, path=path):
                        conn = HTTPConnection(LOCAL, gateway.server_port, timeout=3)
                        try:
                            conn.request('GET', path, headers={**self.public, 'Host': host})
                            response = conn.getresponse()
                            self.assertEqual(response.status, status)
                            if status == 200:
                                self.assertEqual(response.read(), assets.get(path, b'reader'))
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

    def test_archive_counts_distinguish_companion_web_pages(self):
        with serving(ThreadingHTTPServer((LOCAL, 0), Handler)) as origin:
            origin.edition = SimpleNamespace(pages={}, coverage={'inventory': {'documents': 2}},
                catalog=SimpleNamespace(rows={'a': {}, 'b': {}, 'web': {}}, web=SimpleNamespace(paths={'web': 'page'})))
            for expected in (1, 0):
                with closing(HTTPConnection(LOCAL, origin.server_port, timeout=3)) as conn:
                    conn.request('GET', '/context-api/municipality-document-counts')
                    result = json.load(conn.getresponse())
                self.assertEqual(result['total'], 2)
                self.assertEqual(result['web_pages'], expected)
                origin.edition.catalog.web = None

    def test_archive_bookmarks_are_local_page_navigation_only(self):
        settings={'anonymous':True,'hostname':self.public['Host'],'reader_only':True}
        with serving(Gateway((LOCAL,0),1,settings,{}, {},local_reader=True)) as site:
            site.ready=True
            def response(path,headers=None):
                with closing(HTTPConnection(LOCAL,site.server_port,timeout=3)) as conn:
                    conn.request('GET',path,headers=headers or {})
                    reply=conn.getresponse()
                    return reply.status,reply.getheader('Location')
            query='?municipality=other&record=r&scope=record%3Ar'
            self.assertEqual(response(PAGE+query),(404,None))
            site.archive_cities={'other':'reviewed','files':'documents'}
            archive=f'http://{LOCAL}:31981{PAGE}'
            self.assertEqual(response(PAGE+query),(302,archive+query))
            self.assertEqual(response(PAGE+'?municipality=files'),(302,archive+'?municipality=files&view=records'))
            self.assertEqual(response(PAGE+query,self.public),(404,None))
            self.assertEqual(response(PAGE+'?municipality=unknown'),(404,None))
            self.assertEqual(response('/api/presentation'+query),(404,None))
            self.assertEqual(response(PAGE+query+'&municipality=another'),(400,None))

    def test_public_reader_metadata_sitemap_and_static_cache(self):
        page = load_app_page(SITE.parent / 'municipal_reader/site/progress-timeline/index.html', reader=True)
        origin = ThreadingHTTPServer((LOCAL, 0), Handler)
        origin.edition = SimpleNamespace(pages={READER_INTERNAL + PAGE: page}, reader_previews=object())
        record = dict(id='published', municipality_id=CITY, is_protocol_decision=True,
                      subject='A "title" <script>', summary='outdated', date='2026-01-23')
        collection = {'episodes': [record, dict(record, id='excluded', is_protocol_decision=False),
                                   dict(record, id='outside', municipality_id='other')],
                      'item_source_passages': {'presentation_corrections': {
                          'record:published': {'final_text_he': 'Reviewed & corrected'}}}}
        resources = {'/api/presentation': json.dumps(collection).encode()}
        settings = {'anonymous': True, 'hostname': self.public['Host'], 'reader_only': True,
                    'reader_hostname': 'new.' + self.public['Host']}
        with serving(origin), serving(Gateway((LOCAL, 0), origin.server_port, settings, {}, resources)) as gateway:
            gateway.ready = True
            def fetch(path, method='GET', **headers):
                conn = HTTPConnection(LOCAL, gateway.server_port, timeout=5)
                try:
                    conn.request(method, path, headers={**self.public, **headers})
                    response = conn.getresponse()
                    return response.status, response.headers, response.read()
                finally:
                    conn.close()

            status, headers, body = fetch(PAGE + '?record=published', Host=settings['reader_hostname'])
            self.assertEqual(status, 200)
            self.assertEqual(headers['Cache-Control'], 'private, no-store')
            self.assertEqual(headers['Content-Security-Policy'], page[1])
            self.assertEqual(body.split(b'<script>')[1], page[0].split(b'<script>')[1])
            self.assertIn(b'<h1>A &quot;title&quot; &lt;script&gt;</h1>', body)
            self.assertIn(b'Reviewed &amp; corrected', body)
            self.assertIn(b'property="og:type" content="article"', body)
            self.assertIn(b'rel="canonical" href="https://residents.example/progress-timeline/?', body)
            self.assertNotIn(b'outdated', body)
            for query in ('?record=outside', '?record=excluded', '?record=unknown',
                          '?record=published&q=private', '?record=published&scope=record:unknown'):
                landing = fetch(PAGE + query)[2]
                self.assertIn(b'property="og:type" content="website"', landing)
                self.assertNotIn(b'private', landing)
                self.assertNotIn(b'Reviewed &amp; corrected', landing)
            sitemap = ElementTree.fromstring(fetch('/sitemap.xml')[2])
            urls = [node.text for node in sitemap.findall('.//{*}loc')]
            self.assertEqual(len(urls), 2)
            self.assertEqual(urls[0], 'https://residents.example' + PAGE)
            self.assertIn('&record=published&', urls[1])
            self.assertIn(b'Sitemap: https://residents.example/sitemap.xml', fetch('/robots.txt')[2])
            self.assertEqual(fetch('/sitemap.xml?q=query')[0], 404)
            self.assertEqual(fetch('/robots.txt', 'POST')[0], 404)
            path = PAGE + 'question-header.js?v=20'
            code, headers, script = fetch(path)
            self.assertEqual(code, 200)
            self.assertIn(b'decisionSources', script)
            self.assertIn('public, max-age=300', headers['Cache-Control'])
            self.assertEqual(headers['ETag'], '"' + sha256(script).hexdigest() + '"')
            self.assertEqual(fetch(path, 'HEAD')[2], b'')
            self.assertEqual(fetch(path, **{'If-None-Match': headers['ETag']})[0], 304)
            for other in (PAGE + 'question-header.js', path + '&q=private', '/api/presentation?v=1', PAGE + '?v=1'):
                self.assertEqual(fetch(other)[1]['Cache-Control'], 'private, no-store')
            with serving(Gateway((LOCAL, 0), origin.server_port,
                                 dict(settings, anonymous=False, authorization_sha256=sha256(b'pass').hexdigest()),
                                 {}, resources)) as gated:
                gated.ready = True
                gateway = gated
                self.assertEqual(fetch('/sitemap.xml', Authorization='pass')[0], 404)
                self.assertEqual(fetch(path, Authorization='pass')[1]['Cache-Control'], 'private, no-store')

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

    def test_large_map_selection_requires_the_same_published_decisions(self):
        records = {f'decision-{i:03d}' for i in range(600)}
        indices = list(range(1, 465, 2))
        ids = [sorted(records)[i] for i in indices]
        digest = sha256(json.dumps(ids, separators=(',', ':')).encode()).hexdigest()
        value = dict(map_indices=indices, digest=digest)
        self.assertEqual(resolve_context(value, records, {}), dict(records=ids, directory='map'))
        self.assertIsNone(resolve_context(value, records - {ids[2]}, {}))
        self.assertIsNone(resolve_context(dict(records=ids, directory='map'), records, {}))
        for fields in [dict(digest='stale'), dict(links=[]), dict(map_indices=indices[::-1]),
                       dict(map_indices=[True] + indices[1:]), dict(map_indices=indices + [600]),
                       dict(map_indices=[-1] + indices), dict(map_indices=indices * 2),
                       dict(map_indices=list(range(513)))]:
            self.assertIsNone(resolve_context({**value, **fields}, records, {}))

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
