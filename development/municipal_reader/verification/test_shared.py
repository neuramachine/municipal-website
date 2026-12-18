"""Exercise live forwarding without changing any municipal data or running service."""
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Thread
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import start
sys.path.insert(0, str(start.inputs()/start.WEB))
from reader_http import Reader

@contextmanager
def running(handler):
    with ThreadingHTTPServer((start.HOST, 0), handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.last_path = self.path
        if self.path.startswith('/municipalities/ask?'):
            payload = b'<html><head></head><body>dashboard</body></html>'
            kind = 'text/html'
        elif self.path == '/evidence':
            payload = b'<html><head></head><body>source</body></html>'
            kind = 'text/html'
        else:
            payload = self.server.edition
            kind = 'application/json'
        self.send_response(200)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        self.server.request_body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.received = self.headers
        self.do_GET()


class SharedRoutes(TestCase):
    def setUp(self):
        self.backend = self.enterContext(running(Fixture))
        self.backend.edition = b'{"version":1}'
        self.reader = self.enterContext(running(Reader))
        self.reader.backend_port = self.backend.server_port
        self.origin = f'http://127.0.0.1:{self.reader.server_port}'

    def get(self, route, body=None, **headers):
        conn = HTTPConnection(start.HOST, self.reader.server_port, timeout=5)
        try:
            conn.request('GET' if body is None else 'POST', route, body, headers)
            response = conn.getresponse()
            return response.status, response.read(), response.headers
        finally:
            conn.close()

    def test_changes_and_new_routes_visible_without_a_restart(self):
        for route in ('/progress-timeline/reviewed.json', '/govmap-focus.js',
                      '/context-api/future?municipality=example', '/future-view.js'):
            for version in (1, 2):
                self.backend.edition = json.dumps({'version':version}).encode()
                code, data, headers = self.get(route)
                self.assertEqual((code, data), (200, self.backend.edition))
                self.assertEqual(self.backend.last_path, route)
                self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')

    def test_home_uses_live_presentation(self):
        query = '?research=1&progress_preview=1'
        self.assertEqual(self.get('/api/presentation' + query)[1], self.backend.edition)
        self.assertEqual(self.backend.last_path, '/municipalities/api/presentation' + query)

    def test_source_panel_uses_current_renderer_with_an_older_backend(self):
        script = Path(__file__).resolve().parents[2] / 'municipal_website/site/citizen-guidance.js'
        status, body, _ = self.get('/citizen-guidance.js?v=20')
        self.assertEqual((status, body), (200, script.read_bytes()))

    def test_timeline_uses_reader_date_modules_with_an_older_backend(self):
        self.backend.edition = b'export function indexDecisionHistory() {}'
        site = Path(__file__).resolve().parents[2] / 'municipal_website/site/progress-timeline'
        for name in ('decision-history.js', 'timeline-background.js', 'menu-search.js'):
            status, body, headers = self.get('/progress-timeline/' + name + '?v=1')
            self.assertEqual(status, 200)
            self.assertEqual(body, (site / name).read_bytes())
            self.assertIn('javascript', headers['Content-Type'])
        history = self.get('/progress-timeline/decision-history.js?v=1')[1]
        for symbol in (b'withDateContext', b'bindDecisionDates', b'indexDecisionHistory'):
            self.assertIn(b'export function ' + symbol, history)

    def test_dashboard_only_and_original_sources(self):
        self.assertIn(b'reader-welcome', self.get('/progress-timeline/')[1])
        self.assertIn(b'reader.js', self.get('/municipalities/ask?research=1')[1])
        self.assertEqual(self.get('/evidence')[1], b'<html><head></head><body>source</body></html>')

    def test_same_origin_and_request_body(self):
        body = b'{"query":"test"}'
        path = '/context-api/search-suggestions'
        self.assertEqual(self.get(path, body, Origin='https://other.invalid')[0], 403)
        self.assertEqual(self.get(path, Host='other.invalid')[0], 403)
        self.assertFalse(hasattr(self.backend, 'request_body'))
        ref = '/municipalities/ask?research=1'
        self.assertEqual(self.get(path, body, Origin=self.origin, Referer=self.origin+ref,
                                  **{'Content-Type':'application/json'})[0], 200)
        expected = f'http://127.0.0.1:{self.backend.server_port}'
        self.assertEqual(self.backend.received['Origin'], expected)
        self.assertEqual(self.backend.received['Referer'], expected+ref)
        self.assertEqual(self.backend.request_body, body)

    def test_outage_never_serves_a_private_copy(self):
        with patch('reader_http.HTTPConnection') as connection:
            connection.return_value.request.side_effect = ConnectionRefusedError
            self.assertEqual(self.get('/progress-timeline/reviewed.json')[0], 503)
        self.assertEqual(self.get('/progress-timeline/reviewed.json')[1], self.backend.edition)

    def test_existing_services_are_reused_and_left_running(self):
        source = start.inputs()
        with patch.object(start, 'listening', return_value=True), patch.object(start, 'verify_backend'), \
                patch.object(start.subprocess, 'Popen') as spawn:
            with start.services(source, sys.executable):
                pass
            spawn.assert_not_called()

    def test_cold_start_only_owns_missing_dependencies(self):
        source = start.inputs()
        with patch.object(start, 'listening', side_effect=[True,False,True,True]), \
                patch.object(start, 'verify_backend'), patch.object(start.subprocess, 'Popen') as spawn:
            spawn.return_value.poll.return_value = None
            with start.services(source, sys.executable):
                spawn.assert_called_once()
                self.assertEqual(spawn.call_args.args[0][-1], '8768')
            spawn.return_value.terminate.assert_called_once()


if __name__ == '__main__':
    main()
