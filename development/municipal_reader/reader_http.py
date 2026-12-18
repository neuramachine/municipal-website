"""Reader presentation only. Delegate data, search, maps and new routes to the website."""
from http.client import HTTPConnection, HTTPException
from pathlib import Path
import shutil
from urllib.parse import urlsplit

from server import Handler, corpus_api
from source_viewer import serve_preview
from reader_dashboard import DATE_MODULES, archive_availability

SITE = Path(__file__).resolve().parent / 'site'
# Only UI owned by this branch may shadow a shared URL. Data files and map
# controllers always come from the backend, including ones introduced later.
VIEWS = {
    '/' + name: SITE / name for name in (
        'ask-layout.js', 'mark.svg', 'reader.css', 'reader.js',
        'source-viewer.css', 'source-viewer.js', 'welcome.css',
        'progress-timeline/index.html', 'progress-timeline/shell.js',
        'progress-timeline/duty-records.js', 'progress-timeline/public-duties.js',
        'progress-timeline/decision-changes.js', 'progress-timeline/change-cases.js',
        'progress-timeline/finance.js', 'progress-timeline/finance-cases.js',
        'progress-timeline/timeline.js', 'progress-timeline/question-header.js',
        'progress-timeline/city-questions.js', 'progress-timeline/national-statistics.js',
    )
}
VIEWS.update(DATE_MODULES)
# Older archive backends omit the text for highlighted passages.
VIEWS['/citizen-guidance.js'] = SITE.parents[1] / 'municipal_website/site/citizen-guidance.js'
VIEWS['/progress-timeline/'] = VIEWS['/progress-timeline/index.html']
EXTRAS = (b'<script defer data-live-catalog src="/source-viewer.js"></script><link rel="stylesheet" href="/source-viewer.css">'
          b'<script defer src="/reader.js"></script><link rel="stylesheet" href="/reader.css">')
SKIP_HEADERS = {'server', 'date', 'connection', 'keep-alive', 'transfer-encoding',
                'proxy-authenticate', 'proxy-authorization', 'upgrade', 'te', 'trailer'}


class Reader(Handler):
    archive_port = 31981

    def log_message(self, fmt, *args):
        if len(args) > 1 and str(args[1]).startswith('5'):
            super().log_message(fmt, *args)

    def do_GET(self):
        self.route()

    def do_HEAD(self):
        self.route()

    def do_POST(self):
        self.route()

    def route(self):
        if self.headers.get('Host') not in self.local_hosts():
            return self.send_error(403, 'Local reader only')
        path = urlsplit(self.path).path
        if not self.path.startswith('/'):
            return self.send_error(400)
        if self.command == 'GET' and path == '/reader-health':
            port = self.server.backend_port
            connection = HTTPConnection('127.0.0.1', port, timeout=2)
            try:
                connection.request('GET', '/')
                response = connection.getresponse()
                ready = response.status == 302 and response.getheader('Location') == '/progress-timeline/'
            except (OSError, HTTPException):
                ready = False
            finally:
                connection.close()
            return self.send_context(dict(app='municipal-reader', port=self.server.server_port,
                                          backend=port, connected=ready))
        if self.command == 'GET' and path.startswith('/context-api/reader-source/'):
            # Reader-only PDF/image rendering uses the shared checkout's source
            # admission and the same database verified at launch.
            return serve_preview(self, corpus_api, path)
        if self.command in ('GET', 'HEAD') and path in VIEWS:
            asset = VIEWS[path]
            try:
                data = asset.read_bytes()
                if self.server.server_port == self.archive_port and asset == VIEWS['/progress-timeline/']:
                    data = data.replace(b'</head>', b'<meta name="reader-live-archive"></head>', 1)
            except OSError:
                return self.send_error(500, 'Missing reader view')
            self.send_response(200)
            self.send_header('Content-Type', self.guess_type(str(asset)))
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            try:
                self.end_headers()
                if self.command == 'GET':
                    self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                # The user switched city while its background view was loading.
                self.close_connection = True
            return
        # The public Reader exposes the compact presentation at this URL.
        # The local website serves the same collection under /municipalities.
        if path == '/api/presentation' and self.command == 'GET':
            self.path = '/municipalities' + self.path
        self.forward_shared(path)

    def forward_shared(self, path):
        upstream = f'127.0.0.1:{self.server.backend_port}'
        headers = {k: self.headers[k] for k in ('Content-Type', 'Accept', 'Range', 'If-Range')
                   if k in self.headers}
        # Preserve the backend's research/source routing without trusting a
        # foreign referrer or turning a cross-origin form into a local POST.
        ref = urlsplit(self.headers.get('Referer', ''))
        if ref.scheme == 'http' and ref.netloc == self.headers['Host']:
            headers['Referer'] = ref._replace(netloc=upstream).geturl()
        body = None
        if self.command == 'POST':
            if self.headers.get_all('Origin') != ['http://' + self.headers['Host']]:
                return self.send_error(403)
            sizes = self.headers.get_all('Content-Length', [])
            if (len(sizes) != 1 or 'Transfer-Encoding' in self.headers or
                    not sizes[0].isascii() or not sizes[0].isdigit() or
                    len(sizes[0]) > 6 or not 0 < int(sizes[0]) <= 100000):
                return self.send_error(400)
            headers['Origin'] = 'http://' + upstream
            body = self.rfile.read(int(sizes[0]))
            if len(body) != int(sizes[0]):
                return self.send_error(400)
        conn = HTTPConnection('127.0.0.1', self.server.backend_port, timeout=180)
        started = False
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            response = conn.getresponse()
            html = None
            # Adapt only the dashboard shell. Evidence downloads, including
            # archived HTML, must pass through byte for byte.
            if (self.command == 'GET' and path == '/municipalities/ask' and response.status == 200
                    and response.getheader('Content-Type', '').startswith('text/html')):
                html = response.read()
                if b'</head>' not in html:
                    return self.send_error(502, 'Shared dashboard layout unavailable')
                html = archive_availability(html).replace(b'</head>', EXTRAS + b'</head>', 1)
            self.send_response(response.status)
            for name, value in response.getheaders():
                key = name.lower()
                if key in SKIP_HEADERS or (html is not None and key in ('content-length','etag','last-modified')):
                    continue
                if key == 'location' and value.startswith('http://' + upstream + '/'):
                    value = value[len('http://' + upstream):]
                self.send_header(name, value)
            if html is not None:
                self.send_header('Content-Length', str(len(html)))
            self.end_headers()
            started = True
            if self.command != 'HEAD':
                if html is not None:
                    self.wfile.write(html)
                else:
                    shutil.copyfileobj(response, self.wfile, length=128 * 1024)
        except (HTTPException, OSError):
            if not started:
                self.send_error(503, 'Shared municipal website unavailable')
            self.close_connection = True
        finally:
            conn.close()
