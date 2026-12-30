"""Check capture receipts against an independently observed HTTP endpoint."""
import hashlib
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import collect_2020 as collector


class TransportReceiptChecks(unittest.TestCase):
    def test_status_request_redirect_and_rejection(self):
        payload = b'Public fixture source bytes\n'
        observations = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status = 302 if self.path == '/redirect' else 403 if self.path == '/denied' else 200
                observations.append({'path': self.path, 'method': self.command,
                                     'status': status,
                                     'authorization': self.headers.get('Authorization'),
                                     'cookie': self.headers.get('Cookie')})
                self.send_response(status)
                if status == 302:
                    self.send_header('Location', '/original')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                body = b'Access denied' if status == 403 else payload
                self.send_header('Content-Type', 'text/plain')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(('127.0.0.1', 0), Handler)
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        try:
            with tempfile.TemporaryDirectory() as temporary, patch.object(collector, 'OUT', Path(temporary)):
                for transport in ('urllib', 'curl'):
                    for path in ('/original', '/redirect'):
                        before = len(observations)
                        row = {'city': 'Transport fixture', 'url': base + path}
                        # Calling the curl branch directly checks its real wire
                        # behavior without simulating a TLS failure or weakening TLS.
                        _, result, error = (collector.fetch(row) if transport == 'urllib'
                                            else collector.fetch_curl(row, 'fixture branch selection'))
                        self.assertIsNone(error)
                        self.assertEqual(result['request_url'], row['url'])
                        self.assertEqual(result['request_method'], 'GET')
                        self.assertEqual(result['authentication'], 'none')
                        self.assertEqual(result['http_status'], 200)
                        self.assertEqual(result['final_url'], base + '/original')
                        self.assertEqual(Path(result['path']).read_bytes(), payload)
                        self.assertEqual(result['sha256'], hashlib.sha256(payload).hexdigest())
                        observed = observations[before:]
                        self.assertEqual([x['path'] for x in observed],
                                         ['/redirect', '/original'] if path == '/redirect' else ['/original'])
                        self.assertEqual(observed[-1]['status'], result['http_status'])
                        self.assertTrue(all(x['method'] == 'GET' and x['authorization'] is None
                                            and x['cookie'] is None for x in observed))
                    row = {'city': 'Transport fixture', 'url': base + '/denied'}
                    _, result, error = (collector.fetch(row) if transport == 'urllib'
                                        else collector.fetch_curl(row, 'fixture branch selection'))
                    self.assertEqual(result, {})
                    self.assertTrue(error)
                    self.assertEqual(observations[-1]['status'], 403)
                self.assertFalse(list(Path(temporary).rglob('*.partial')))
        finally:
            server.shutdown()
            worker.join(timeout=5)
            server.server_close()
        self.assertFalse(worker.is_alive())


if __name__ == '__main__':
    unittest.main()
