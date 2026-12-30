"""The Katzrin preview's single HTTP entry point."""

from collections import deque
from hashlib import sha256
from hmac import compare_digest
from html import escape, unescape
import site_activity
import operation_log
from uuid import uuid4
from resident_catalog import SOURCE_RESPONSE_TYPES
from reader_public import ReaderPages
from reader_sources import ReaderSources, POLICY as TEXT_POLICY
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import gzip
import json
from pathlib import Path
import re
import sqlite3
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

CITY = 'municipality-katzrin'
LOCAL = '127.0.0.1'
PAGE = '/progress-timeline/'
POLICY_FILES = {'/privacy':'privacy.html', '/terms':'terms.html', '/policy.css':'policy.css'}
MAP_ROUTES = {
    '/context-api/context', '/context-api/places', '/context-api/place',
    '/context-api/resident-geography', '/context-api/map-config',
    '/context-api/map-center', '/context-api/map-object',
    '/context-api/map-circle-points', '/context-api/geo-search',
    '/context-api/corpus', '/context-api/municipality-document-counts',
}
POST = {'/context-api/ask', '/context-api/search-suggestions'}
PAGES = {PAGE, '/municipalities/ask', '/govmap-focus.html'}
ASSETS = frozenset('/' + name for name in '''
layout.css ask-layout.css ask-layout.js ask-mobile.css ask-typography.css
research-mode.js municipality-menu.js citizen-guidance.js question-answers.css
question-answers.js map-focus.js govmap-focus.js local-map.js local-geography.js local-osm.json vendor/ol.js vendor/ol.css
progress-timeline/decision-history.js progress-timeline/evidence-map.js
progress-timeline/decision-map.js progress-timeline/entity-places.js
progress-timeline/menu-search.js progress-timeline/neighborhoods.js
progress-timeline/question-header.js progress-timeline/question-previews.js
progress-timeline/shell.js progress-timeline/timeline-background.js
progress-timeline/timeline.css progress-timeline/timeline.js
context-assets/protocol-map.js context-assets/protocol-map.css
fonts/assistant-hebrew.woff2 fonts/assistant-latin.woff2
'''.split())
RESIDENT_RESOURCES = {
    '/api/presentation': 'presentation.json',
    '/progress-timeline/reviewed.json': 'timeline.json',
    '/citizen-guidance.json': 'guidance.json',
    '/question-answers.json': 'answers.json',
    '/municipality-menu.json': 'municipalities.json',
}
# Older editions and their preview tools load the mandatory resources above.
RESOURCE_PATHS = RESIDENT_RESOURCES.keys() | {'/api/resident-content'}
# Retain only fields used by the resident views. Source routes have separate
# admission based on their registered Katzrin hash.
QUERY_KEYS = set('v q id page sha record event scope view timeline from to x y radius '
                 'easting northing center layer key name topic place question shape '
                 'lat lon lng center_x center_y margin mode municipality research '
                 'progress_preview history stage evidence-key citizen_question search_label '
                 'document_from document_to outcome layer_ids section resolution layers level archive raw live date_from date_to layout'.split())
NARRATIVE_SOURCE = '/municipalities/api/ui/rag-dashboard/narratives/source/'
CORPUS_SOURCE = re.compile(r'/context-api/corpus-source/(doc-[0-9a-f]{20})')
READER_SOURCE = re.compile(r'/context-api/reader-source/(doc-[0-9a-f]{20})')
READER_INTERNAL = '/__resident_reader'
READER_ASSETS = frozenset('/' + name for name in '''
ask-layout.js mark.svg reader.css reader.js source-viewer.css source-viewer.js welcome.css
progress-timeline/index.html progress-timeline/shell.js progress-timeline/timeline.js
progress-timeline/duty-records.js progress-timeline/public-duties.js
progress-timeline/decision-changes.js
progress-timeline/finance.js progress-timeline/finance-cases.js
progress-timeline/question-header.js
progress-timeline/city-questions.js progress-timeline/national-statistics.js
'''.split())
READER_VIEWS = READER_ASSETS | {PAGE, '/municipalities/ask'}


class Gateway(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    # Several browsers can open whole bundles of connections before the
    # first worker finishes. Bound the backlog separately from active work.
    request_queue_size = 128

    def __init__(self, address, origin_port, settings, citations, resources, evidence=None, *,
                 local_reader=False, snapshot=None, resident=None, dispatched=False):
        super().__init__(address, Proxy, bind_and_activate=not dispatched)
        if dispatched:
            self.server_port = address[1]
        self.release_pin = None
        self.pinned_assets = {}
        self.unified = {}
        self.throttle = None
        self.origin_port = origin_port
        local_host = f'{LOCAL}:{self.server_port}'
        self.hosts = {local_host: 'http://' + local_host}
        if settings.get('hostname'):
            host = settings['hostname']
            if not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)+', host):
                raise ValueError('Invalid gateway hostname')
            self.hosts[host] = 'https://' + host
        self.reader_origins = {'http://' + local_host} if local_reader else set()
        reader_host = settings.get('reader_hostname')
        if reader_host:
            primary = settings.get('hostname', '')
            if not primary or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.' +
                                               re.escape(primary), reader_host):
                raise ValueError('The Reader hostname must be a subdomain of the primary site')
            self.hosts[reader_host] = 'https://' + reader_host
            self.reader_origins.add(self.hosts[reader_host])
        if settings.get('reader_only') is True:
            # Select the view only after constructing the exact host allowlist.
            self.reader_origins.update(self.hosts.values())
        anonymous = settings.get('anonymous', False)
        if type(anonymous) is not bool:
            raise ValueError('Gateway anonymous mode must be a boolean')
        self.authorization_sha256 = None if anonymous else settings.get('authorization_sha256', '')
        if not anonymous and not re.fullmatch(r'[0-9a-f]{64}', self.authorization_sha256):
            raise ValueError('Invalid gateway authorization digest')
        self.citations = citations
        self.evidence = evidence or {}
        self.reader_sources = ReaderSources(resident, citations)
        self.resources = resources
        self.resource_edition = snapshot
        self.brief_titles = {}
        self.content_headers = []
        if '/api/resident-content' in resources:
            raw = resources['/api/resident-content']
            content = json.loads(raw)
            checks = content['comparisons']
            conflicts = checks.get('conflicts', checks.get('warnings', []))
            if not all(re.fullmatch(r'[a-zA-Z0-9_.:-]+', key) for key in conflicts):
                raise ValueError('Invalid conflict identity')
            self.content_headers = [('X-Municipal-Content', sha256(raw).hexdigest()),
                                    ('X-Municipal-Conflicts', ','.join(sorted(conflicts)))]
            briefs = content['decision_briefs']
            for key, brief in briefs.items():
                self.brief_titles.setdefault(brief['title'], []).append(key)
        # Packaged Reader scripts and styles are immutable for this gateway's
        # lifetime. Keep one entry per admitted path, never per query or user.
        # Only a standalone, immutable preview uses this fallback. A gateway
        # with a release pin serves its own manifest-verified assets instead.
        self.reader_assets = {} if snapshot and anonymous else None
        # Only the local development launcher supplies a companion archive.
        self.archive_cities = {}
        self.reader_pages = None
        if anonymous and self.reader_origins and '/api/presentation' in resources:
            canonical = settings.get('hostname') if settings.get('reader_only') else reader_host
            pages = ReaderPages(resources, CITY, self.hosts[canonical or local_host], PAGE)
            if pages.records:
                self.reader_pages = pages
        # Compress immutable public data once, before it crosses the tunnel.
        # Account, search and personalized responses never enter this table.
        self.compressed = {key: gzip.compress(value, compresslevel=5, mtime=0)
                           for key, value in resources.items()
                           if key in RESOURCE_PATHS and len(value) >= 1024}
        self.snapshot = snapshot
        self.accounts = None
        self.public_activity = None
        self.operations = None
        self.public_log = False
        self.questions = site_activity.QuestionCatalog(CITY, resources)
        presentation = json.loads(resources.get('/api/presentation', b'{}'))
        self.records = {row['id'] for row in presentation.get('episodes', [])
                        if row.get('municipality_id') == CITY}
        self.ready = False
        self._lock = Lock()
        self._answers = deque()
        self._attempt_lock = Lock()
        self._attempts = {}
        self.slots = BoundedSemaphore(16)

    def question_menu(self, body, activity):
        # Optional reviewed cards publish their approved alternate wordings
        # in the resident page. Only the upstream catalogue can add IDs.
        if not activity or not self.accounts:
            return body
        if b'name="reviewed-questions"' in body and self.questions.version is None:
            match = re.search(rb'<meta name="reviewed-questions" content="([^"]*)"', body)
            if match:
                menu = json.loads(unescape(match[1].decode()))
                if menu['city'] == CITY:
                    catalog = site_activity.QuestionCatalog(CITY, self.resources)
                    catalog.version = menu['version']
                    for row in menu['rows']:
                        catalog.add('reviewed-question:'+row['id'], row['questions'])
                    self.questions = catalog
        try:
            levels = activity.question_levels(self.questions)
        except sqlite3.Error:
            return body
        content = escape(json.dumps(dict(city=CITY, levels=levels),separators=(',',':')))
        tag = f'<meta name="reader-question-interest" content="{content}">'.encode()
        return body.replace(b'</head>', tag+b'</head>', 1)

    def reserve_search(self, headers, origin, body):
        # Retries have the same random request ID. Never share answers across
        # meter tickets, hosts, records or questions, even for identical IDs.
        request_id = headers.get('X-Reader-Search', '')
        if not re.fullmatch('[a-f0-9-]{36}', request_id):
            return self.accounts.reserve('ai_search', headers, origin), None
        attempt = None

        def previous(ticket_hash):
            nonlocal attempt
            attempt = (ticket_hash, origin, request_id, sha256(body).digest())
            return self._attempts.get(attempt, (0, None))[1]

        # Serialize admission only. A duplicate in flight gets a retryable
        # busy response without taking another quota or model slot.
        with self._attempt_lock:
            now = monotonic()
            self._attempts = {k: v for k, v in self._attempts.items() if v[0] > now}
            res = self.accounts.reserve('ai_search', headers, origin, previous)
            if res.denial or res.replay is not None or res.admin:
                return res, None
            self._attempts[attempt] = (now+180, b'')
            return res, attempt

    def settle_search(self, reservation, attempt, payload=None):
        reservation.finish(payload is not None)
        if attempt is None:
            return
        with self._attempt_lock:
            self._attempts.pop(attempt, None)
            if payload is not None:
                # A short, memory-only receipt covers a lost browser response.
                # Keep at most one minute of successful rate-limited searches.
                self._attempts[attempt] = (monotonic()+60, payload)

    def allow_answer(self):
        now = monotonic()
        if self.throttle:
            # The six-per-minute ceiling belongs to the service, not each slot.
            from contextlib import closing
            with closing(sqlite3.connect(self.throttle)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                now = monotonic()
                db.execute('CREATE TABLE IF NOT EXISTS requests(at REAL)')
                db.execute('DELETE FROM requests WHERE at <= ? OR at > ?', (now - 60, now))
                if db.execute('SELECT COUNT(*) FROM requests').fetchone()[0] >= 6:
                    return False
                db.execute('INSERT INTO requests VALUES (?)', (now,))
                return True
        with self._lock:
            while self._answers and now - self._answers[0] >= 60:
                self._answers.popleft()
            if len(self._answers) >= 6:
                return False
            self._answers.append(now)
            return True

    def process_request(self, request, address):
        # A cold Reader page requests many modules together. Allow an
        # existing worker to finish instead of resetting the tunnel socket.
        if not self.slots.acquire(timeout=2):
            try:
                request.settimeout(1)
                request.sendall(b'HTTP/1.0 503 Busy\r\nRetry-After: 2\r\nCache-Control: no-store\r\nContent-Length: 0\r\n\r\n')
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


def resolve_context(value, records, citations):
    """Large map areas use positions in the published catalogue, never coordinates."""
    if not isinstance(value, dict) or 'map_indices' not in value:
        return value if valid_context(value, records, citations) else None
    indices = value['map_indices']
    if (set(value) != {'map_indices', 'digest'} or not isinstance(indices, list)
            or not 96 < len(indices) <= 512
            or not all(type(i) is int and 0 <= i < len(records) for i in indices)
            or indices != sorted(set(indices))):
        return None
    catalogue = sorted(records)
    ids = [catalogue[i] for i in indices]
    # Fail closed if the browser and server loaded different editions.
    digest = sha256(json.dumps(ids, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    if value['digest'] != digest:
        return None
    return {'records': ids, 'directory': 'map'}


def valid_context(value, records, citations):
    """Accept a bounded selection, never titles, locations, evidence text or URLs."""
    if not isinstance(value, dict) or set(value) - {
            'records', 'focus', 'doc', 'page', 'contact', 'pages', 'parent', 'links', 'directory', 'topic',
            'card', 'references', 'map_panel', 'record_pages'}:
        return False
    ids = value.get('records')
    if (not isinstance(ids, list) or len(ids) > 96 or
            not all(isinstance(i, str) and i in records for i in ids) or len(set(ids)) != len(ids)):
        return False
    if 'record_pages' in value and (value['record_pages'] is not True or not ids or 'card' not in value):
        return False
    def valid_pages(pages, maximum):
        return (isinstance(pages, list) and 1 <= len(pages) <= maximum
                and all(isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str)
                        and pair[0] in citations and type(pair[1]) is int and 1 <= pair[1] <= 100000 for pair in pages))
    if 'pages' in value:
        return set(value) == {'records', 'pages'} and valid_pages(value['pages'], 12)
    if 'map_panel' in value:
        return (set(value)=={'records','map_panel'} and (value['map_panel']=='about'
                or value['map_panel']=='marker' and len(ids)==1
                or value['map_panel']=='nearby' and len(ids)>0))
    if 'topic' in value and (not isinstance(value['topic'], str)
                            or not re.fullmatch('[a-zA-Z0-9_.-]{1,96}', value['topic'])):
        return False
    if 'references' in value and ('card' not in value or value['references'] is not True):
        return False
    if 'card' in value:
        from published_reading import CARD
        if isinstance(value['card'], str) and value['card'].startswith('event:'):
            return (set(value) == {'card','records','links'} and not ids and
                    bool(CARD.fullmatch(value['card'])) and valid_pages(value['links'], 96))
        return (set(value) <= {'records','links','card','topic','references','record_pages'} and
                isinstance(value['card'], str) and bool(CARD.fullmatch(value['card'])) and
                ('topic' not in value or value['card'].split(':', 1)[1] == value['topic']) and
                ('links' not in value or valid_pages(value['links'], 96 - (len(ids) if value.get('record_pages') else 0))))
    if not ids and set(value) == {'records', 'topic'}:
        # The backend can resolve just the published observation on this
        # card. This is never permission to fall through to a city search.
        return True
    if 'parent' in value and (ids or 'doc' not in value or 'contact' in value
                              or not isinstance(value['parent'], str) or value['parent'] not in records):
        return False
    if 'contact' in value and (ids or 'doc' not in value or not isinstance(value['contact'], str)
                               or not re.fullmatch('[a-f0-9]{64}', value['contact'])):
        return False
    if 'doc' in value or 'page' in value:
        return (not {'focus', 'links', 'directory'}.intersection(value)
                and isinstance(value.get('doc'), str) and value['doc'] in citations
                and type(value.get('page')) is int and 1 <= value['page'] <= 100000)
    if 'links' in value and not valid_pages(value['links'], 96):
        return False
    if 'directory' in value:
        directory = value['directory']
        if directory == 'map':
            return len(ids) > 1 and set(value) == {'records', 'directory'}
        if not isinstance(directory, str) or not re.fullmatch('[a-f0-9]{64}', directory):
            return False
    return bool(ids or value.get('links')) and ('focus' not in value or value['focus'] in ids)


class Proxy(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(12)
        super().setup()

    def log_request(self, code='-', size='-'):
        # Queries and credential headers must never enter the access log.
        pass

    def log_message(self, fmt, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.reply(405 if code == 501 else code)

    def request_origin(self):
        headers = getattr(self, 'headers', None)
        hosts = headers.get_all('Host', []) if headers is not None else []
        return self.server.hosts.get(hosts[0], '') if len(hosts) == 1 else ''

    def end_headers(self):
        # Keep the support address readable without proxy-injected JavaScript.
        cache = 'public, max-age=300, must-revalidate' if getattr(self, 'static_asset', False) else 'private, no-store'
        if getattr(self, 'pinned_asset', False):
            cache = 'private, max-age=31536000, immutable'
        if getattr(self, 'path', '') in POLICY_FILES:
            cache += ', no-transform'
        self.send_header('Cache-Control', cache)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'strict-origin-when-cross-origin')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')
        if self.server.release_pin:
            self.send_header('X-Reader-Release', self.server.release_pin)
        if self.server.ready and self.server.snapshot:
            self.send_header('X-Municipal-Edition', self.server.snapshot)
        # The tunnel supplies the visitor protocol. Local HTTP stays available.
        if self.request_origin().startswith('https://') and self.headers.get_all('X-Forwarded-Proto') == ['https']:
            self.send_header('Strict-Transport-Security', 'max-age=31536000')
        super().end_headers()

    def reply(self, code, body=b'', headers=()):
        if code == 200 and getattr(self, 'pinned_asset', False) and self.path.split('?', 1)[0].endswith(('.js', '.css')):
            from release_assets import encode_asset
            body, headers = encode_asset(body, headers, self.headers.get('Accept-Encoding', ''))
        self.send_response_only(code)
        self.send_header('Content-Length', str(len(body)))
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def send_response_only(self, code, message=None):
        self.response_code = code
        super().send_response_only(code,message)

    def do_GET(self):
        self.diagnostics = None
        self.diagnostic_steps = []
        self.outcome = ''
        self.response_code = 0
        self.replay = False
        self.trace = uuid4().hex
        started = monotonic()
        try:
            self.forward()
        except (BrokenPipeError,ConnectionResetError):
            self.outcome = 'disconnected'
            raise
        except Exception:
            self.outcome = 'exception'
            raise
        finally:
            if self.diagnostics and not self.replay:
                try:
                    self.record_operation(round((monotonic()-started)*1000))
                except Exception:
                    # Log storage is optional. Preserve the original response or exception.
                    self.diagnostics.dropped += 1

    def record_operation(self, elapsed):
        code = self.response_code
        event = self.outcome or ('http_'+str(code) if code>=400 else 'ok' if code else 'interrupted')
        failed = code>=500 or event in ('timed_out','failed','unavailable','model_unavailable','exception','interrupted')
        level = 'error' if failed else 'warning' if code>=400 or event in (
            'busy','google_failed','disconnected') else 'info'
        route = self.route
        # Startup probes and module refreshes fetch the same page on several ports.
        # Only a top-level browser navigation is a successful Reader page load.
        if level=='info' and route==PAGE and (self.command!='GET' or
                self.headers.get('Sec-Fetch-Dest')!='document'):
            return
        service = 'Gateway'
        if route.startswith('/_account/desk/'):
            service = 'OpenAI' if self.diagnostic_steps else 'Enrichment'
        elif route.startswith('/_account/'):
            service = 'Google' if 'google' in route else 'Account'
        elif route in POST:
            service = 'Ollama' if event=='model_unavailable' else 'Search'
        elif route in MAP_ROUTES:
            service = 'Map'
        elif route in PAGES:
            service = 'Reader'
        # The private origin reports phases on this request, never as a second event.
        # Choose the provider's own error when a wrapper re-raises it.
        for step in sorted(self.diagnostic_steps,key=lambda s: s['phase'] not in (
                'ollama_chat','verifier_chat','ollama_embedding','GovMap','Planning','Land','Archive','Census','OpenAI')):
            phase = step['phase']
            if phase in ('ollama_chat','verifier_chat','ollama_embedding'):
                service = 'Ollama'
            if step.get('error'):
                if phase in ('GovMap','Planning','Land','Archive','Census','OpenAI'):
                    service = phase
                if level=='info':
                    level = 'warning'
                event = phase+'_'+step['error']
                break
        if level=='info' and route not in {'/context-api/ask',PAGE,'/_account/login','/_account/register',
                '/_account/google/callback'} and service!='OpenAI':
            return
        self.diagnostics.emit(service,event,level,trace=self.trace,ms=elapsed,status=code,
                              route=route,detail=self.diagnostic_steps)

    def instrument(self, body):
        if self.diagnostics and b'/_diagnostics/browser.js' not in body:
            return body.replace(b'</head>', b'<script defer src="/_diagnostics/browser.js"></script></head>',1)
        return body

    do_HEAD = do_GET
    do_POST = do_GET

    def forward(self):
        self.static_asset = False
        self.pinned_asset = False
        self.versioned = False
        server = self.server
        public_origin = self.request_origin()
        if not public_origin:
            return self.reply(421)
        raw = self.requestline.split(' ')
        if (len(raw) != 3 or not raw[1].startswith('/') or raw[1].startswith('//')
                or len(self.path) > 4096 or any(not '!' <= char <= '~' for char in self.path)
                or self.headers.get('Transfer-Encoding')):
            return self.reply(400)
        # Cloudflare sets this header to the visitor's protocol. Local
        # loopback requests use their own HTTP origin.
        if public_origin.startswith('https://') and self.headers.get_all('X-Forwarded-Proto') != ['https']:
            if self.command == 'POST':
                return self.reply(403)
            return self.reply(308, headers=[('Location', public_origin + self.path)])
        if server.authorization_sha256 is not None:
            credentials = self.headers.get_all('Authorization', [])
            if (len(credentials) != 1 or not compare_digest(
                    sha256(credentials[0].encode()).hexdigest(), server.authorization_sha256)):
                return self.reply(401, headers=[('WWW-Authenticate', 'Basic realm="Katzrin preview"')])

        path = urlsplit(self.path).path
        if server.release_pin:
            from release_assets import TAG
            supplied = self.headers.get_all('X-Reader-Release', [])
            tag = TAG.search(self.path.encode())
            if tag and path.endswith(('.js', '.css')):
                self.versioned = True
                supplied.append(tag[2].decode())
                self.path = self.path[:tag.start()]
            if any(value != server.release_pin for value in supplied):
                # Reject stale data and writes before account or quota operations.
                return self.reply(409)
        if (server.operations and server.ready and
                public_origin.startswith('https://') == server.public_log):
            if path in (operation_log.REPORT,operation_log.SCRIPT):
                return server.operations.browser(self,public_origin)
            if path in POST | MAP_ROUTES | PAGES | ASSETS | READER_ASSETS | RESOURCE_PATHS or path in (
                '/_account/login','/_account/register','/_account/google','/_account/google/callback',
                '/_account/desk/submit','/_account/desk/collect','/_account/desk/cancel','/_account/desk/recover'):
                self.diagnostics = server.operations
                self.route = path
            elif CORPUS_SOURCE.fullmatch(path) or READER_SOURCE.fullmatch(path) or path in (
                    '/municipalities/api/source','/question-source-page') or path.startswith(NARRATIVE_SOURCE):
                self.diagnostics = server.operations
                self.route = 'source'
        # Public disclosures need no session, quota cookie or analytics request.
        if path in POLICY_FILES and server.accounts is not None:
            if self.command not in ('GET', 'HEAD') or self.path != path:
                return self.reply(404)
            if not server.ready:
                return self.reply(503)
            mime = 'text/css' if path == '/policy.css' else 'text/html'
            return self.reply(200, Path(__file__).with_name(POLICY_FILES[path]).read_bytes(), [
                ('Content-Type', mime + '; charset=utf-8'),
                ('Content-Security-Policy', "default-src 'none'; style-src 'self'; base-uri 'none'; frame-ancestors 'none'")])
        reader = public_origin in server.reader_origins
        if (reader and server.reader_pages and self.command in ('GET', 'HEAD')
                and self.path in ('/robots.txt', '/sitemap.xml') and not self.headers.get('Content-Length')):
            if not server.ready:
                return self.reply(503)
            if path == '/robots.txt':
                return self.reply(200, server.reader_pages.robots, [('Content-Type', 'text/plain; charset=utf-8')])
            return self.reply(200, server.reader_pages.sitemap, [('Content-Type', 'application/xml; charset=utf-8')])
        # Never mix localhost, staging or release probes with the public sites.
        self.public_activity = server.public_activity if public_origin.startswith('https://') else None
        self.reader_activity = self.public_activity if reader else None
        if reader and not public_origin.startswith('https://') and server.accounts:
            self.reader_activity = getattr(server.accounts, 'activity', None)
        if self.public_activity and path in ('/_account/activity', '/_account/activity.js'):
            if not server.ready:
                return self.reply(503)
            return self.public_activity.handle(self, public_origin, reader)
        # A public build uses only verified static bytes. Never grant local account privileges.
        if reader and server.unified and path.startswith('/_account/reader/'):
            if not server.ready:
                return self.reply(503)
            if (path not in server.unified or self.command not in ('GET','HEAD')
                    or self.headers.get('Content-Length','0') != '0'
                    or path != '/_account/reader/' and urlsplit(self.path).query):
                return self.reply(404)
            # Only verified, release-specific JS and CSS are reusable. Keep
            # the page, sessions, errors and unversioned requests uncached.
            self.pinned_asset = self.versioned
            return self.reply(200, *server.unified[path])
        # The development Reader separately handles the private account mount.
        # Existing archive links, data requests and public deployments keep their routes.
        reading = (reader and getattr(server,'katzrin_admin',False)
                   and public_origin == f'http://{LOCAL}:{server.server_port}')
        if server.accounts is not None and path.startswith('/_account/'):
            if not server.ready:
                return self.reply(503)
            return server.accounts.handle(self, public_origin)
        citation = CORPUS_SOURCE.fullmatch(path)
        preview = READER_SOURCE.fullmatch(path) if reader else None
        approved_source = citation and server.citations.get(citation[1])
        approved_preview = preview and server.citations.get(preview[1])
        reader_view = reader and path in READER_VIEWS
        posting = self.command == 'POST'
        narrative = unquote(path.removeprefix(NARRATIVE_SOURCE)) if path.startswith(NARRATIVE_SOURCE) else None
        if posting:
            if path not in POST:
                return self.reply(404)
        elif (path not in PAGES | ASSETS | MAP_ROUTES | RESOURCE_PATHS | {
                '/', '/municipalities/api/source', '/question-source-page'} and
                not (approved_source or approved_preview or narrative or reader_view)):
            return self.reply(404)

        if not server.ready:
            return self.reply(503, b'Starting. Please check back shortly.\n', [
                ('Content-Type', 'text/plain; charset=utf-8'), ('Retry-After', '10')])
        if path == '/':
            if reader and server.unified:
                return self.reply(302, headers=[('Location', '/_account/reader/' + self.path[1:])])
            return self.reply(302, headers=[('Location', '/_account/reader/' if reading else PAGE)])
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=24)
        except ValueError:
            return self.reply(400)
        if any(k not in QUERY_KEYS or len(values) != 1 for k, values in query.items()):
            return self.reply(400)
        city = query.get('municipality', [CITY])[0]
        if city != CITY:
            # Only redirect top-level Reader bookmarks for known cities.
            # API requests and public hosts retain the single-city boundary.
            if (reader and path == PAGE and self.command in ('GET', 'HEAD')
                    and public_origin == f'http://{LOCAL}:{server.server_port}'
                    and city in server.archive_cities):
                if server.archive_cities[city] == 'documents' and set(query) <= {'municipality', 'research'}:
                    query['view'] = ['records']
                destination = f'http://{LOCAL}:31981{PAGE}?' + urlencode(query, doseq=True)
                return self.reply(302, headers=[('Location', destination)])
            return self.reply(404)
        if narrative or path == '/municipalities/api/source':
            doc = server.evidence.get(narrative or query.get('id', [''])[0])
            if not doc or doc not in server.citations:
                return self.reply(404)
        if path == '/question-source-page' and query.get('sha', [''])[0] not in server.citations.values():
            return self.reply(404)
        if (reader and path in getattr(server, 'section_assets', {})
                and self.command in ('GET', 'HEAD') and (not query or self.versioned_asset())):
            return self.send_asset(*server.section_assets[path])
        if (reader and self.cache_reader_asset() and path in server.reader_assets
                and self.command in ('GET', 'HEAD') and (not query or self.versioned_asset())):
            return self.send_asset(*server.reader_assets[path])
        if path in RESOURCE_PATHS:
            if self.headers.get('X-Municipal-Edition',server.resource_edition) != server.resource_edition:
                return self.reply(409)
            payload = server.resources.get(path)
            if payload is None:
                return self.reply(404)
            headers = [('Content-Type', 'application/json; charset=utf-8'), ('Vary', 'Accept-Encoding')]
            if path in ('/api/presentation', '/progress-timeline/reviewed.json'):
                headers.extend(server.content_headers)
            if not server.snapshot and server.resource_edition:
                headers.append(('X-Municipal-Edition', server.resource_edition))
            if path in server.compressed and 'gzip' in {
                    part.strip().lower() for part in self.headers.get('Accept-Encoding', '').split(',')}:
                payload = server.compressed[path]
                headers.append(('Content-Encoding', 'gzip'))
            return self.reply(200, payload, headers)
        if reader and path in server.pinned_assets:
            if self.headers.get('Content-Length', '0') != '0':
                return self.reply(400)
            mime, raw, versioned = server.pinned_assets[path]
            self.pinned_asset = self.versioned
            return self.reply(200, versioned if self.versioned else raw, [('Content-Type', mime)])
        if approved_preview and (query.get('live', ['0']) != ['0'] or
                                 not re.fullmatch(r'[0-9]{1,5}', query.get('page', ['0'])[0])):
            return self.reply(404)
        if path in MAP_ROUTES or approved_source or approved_preview or path == '/municipalities/ask':
            query.update(municipality=[CITY], research=['1'], progress_preview=['1'])
        # The app uses research=1 internally for its timeline. No research pages,
        # archives, diagnostics, broad catalog routes, or exports are proxied.
        upstream_path = READER_INTERNAL + path if reader_view or approved_preview else path
        target = upstream_path + ('?' + urlencode(query, doseq=True) if query else '')
        internal_origin = f'http://{LOCAL}:{server.origin_port}'
        headers = {'Host': f'{LOCAL}:{server.origin_port}'}
        if self.diagnostics and path in POST | MAP_ROUTES:
            headers['X-Municipal-Trace'] = self.trace
        body = None
        selector = None
        submitted_at = monotonic()
        if posting:
            if self.headers.get_all('Origin') != [public_origin]:
                return self.reply(403)
            lengths = self.headers.get_all('Content-Length', [])
            if (len(lengths) != 1 or not re.fullmatch(r'[0-9]{1,5}', lengths[0])
                    or int(lengths[0]) > 8192 or not int(lengths[0])):
                return self.reply(413)
            if self.headers.get_content_type() != 'application/json':
                return self.reply(415)
            try:
                data = json.loads(self.rfile.read(int(lengths[0])))
                fields = {'query', 'municipality', 'record'}
                if reader and path == '/context-api/ask':
                    fields.update(('scope', 'context'))
                    if isinstance(data, dict) and 'rag' in data and getattr(server, 'resident_selector', None):
                        selector = server.resident_selector
                        fields.update(('rag', 'prefer'))
                        if (data['rag'] not in ('selector','context') or 'scope' not in data or
                                'prefer' in data and (data['scope'] != 'city' or data['rag'] != 'context')):
                            return self.reply(400)
                if reader and path == '/context-api/search-suggestions':
                    fields.update(('reviewed','catalogue'))
                if (not isinstance(data, dict) or set(data) - fields or
                        data.get('municipality', CITY) != CITY or
                        not all(isinstance(v, str) for k, v in data.items() if k not in ('context', 'prefer')) or
                        not 1 <= len(data.get('query', '').strip()) <= 500):
                    return self.reply(400)
                if ('context' in data) != (data.get('scope') == 'context'):
                    return self.reply(400)
                if 'scope' in data and not (
                        data['scope'] == 'context' and not data.get('record')
                        and resolve_context(data['context'], server.records, server.citations) is not None or
                        data['scope'] == 'city' and not data.get('record') or
                        data['scope'] == 'decision' and data.get('record') in server.records):
                    return self.reply(400)
                data['municipality'] = CITY
                if selector:
                    selector.directory.resolve(data)
                body = json.dumps(data, sort_keys=True).encode()
            except (ValueError, TypeError, AttributeError):
                return self.reply(400)
            headers.update({'Origin': internal_origin, 'Content-Type': 'application/json'})
        elif self.headers.get('Content-Length', '0') != '0':
            return self.reply(400)
        reservation = attempt = None
        outcome = None
        json_headers = [('Content-Type', 'application/json; charset=utf-8')]
        started = monotonic()
        try:
            if path == '/context-api/ask':
                if server.accounts is not None:
                    try:
                        reservation, attempt = server.reserve_search(self.headers, public_origin, body)
                    except sqlite3.Error:
                        return self.reply(503)
                    if reservation.replay is not None:
                        self.replay = True
                        return self.reply(200, reservation.replay or b'{"status":"busy","results":[]}', json_headers)
                    if reservation.denial:
                        status, reason = reservation.denial
                        outcome = reason
                        return self.reply(status, json.dumps({'access': reason}).encode(),
                                          [('Content-Type','application/json; charset=utf-8')])
                if not (reservation and reservation.admin) and not server.allow_answer():
                    outcome = 'busy'
                    if reservation:
                        server.settle_search(reservation, attempt)
                    return self.reply(429, b'{"status":"rate_limited"}', [*json_headers, ('Retry-After', '60')])
            result = (selector.dispatch(self, data, submitted_at) if selector else
                      self.proxy(target, body, headers, path, approved_source, approved_preview))
            if path == '/context-api/ask':
                status, payload, outcome = result
                if reservation:
                    completed = outcome in ('answered', 'insufficient_evidence')
                    # Retain only the duplicate guard. A stored answer could
                    # outlive a withdrawal, even within the same web edition.
                    receipt = b'' if selector else payload
                    server.settle_search(reservation, attempt, receipt if completed else None)
                return self.reply(status, payload, json_headers if payload else [])
        except (OSError, HTTPException, ValueError):
            self.close_connection = True
        finally:
            if path=='/context-api/ask' and not self.replay:
                if isinstance(outcome,str) and outcome in operation_log.OUTCOMES:
                    self.outcome = outcome
                elif outcome is not None:
                    self.outcome = 'failed'
            activity = self.public_activity
            if reservation and reservation.row is not None:
                server.settle_search(reservation, attempt)
            if reservation and reservation.replay is not None:
                activity = None
            elif reservation and not reservation.admin:
                activity = activity or server.accounts.activity
            if activity and path == '/context-api/ask' and outcome != 'address':
                if outcome not in ('answered', 'insufficient_evidence', 'busy', 'timed_out',
                                   'sign_in', 'upgrade', 'daily_limit'):
                    outcome = 'failed'
                try:
                    activity.count('reader' if reader else 'classic', outcome,
                                   elapsed_ms=round((monotonic()-started)*1000))
                    if reader and outcome in ('answered','insufficient_evidence') and activity is self.reader_activity:
                        key = server.questions.exact.get(site_activity.wording(data['query']))
                        activity.question(server,public_origin,self.headers,key,
                                          gap=outcome=='insufficient_evidence')
                except sqlite3.Error:
                    pass  # Counter contention must never affect the answer or its quota.

    def cache_reader_asset(self):
        return self.server.reader_assets is not None and not getattr(self.server, 'release_pin', None)

    def versioned_asset(self):
        return re.fullmatch(r'v=[0-9]{1,12}', urlsplit(self.path).query) is not None

    def send_asset(self, content, etag, content_type):
        if not self.versioned_asset():
            return self.reply(200, content, [('Content-Type', content_type)])
        # A data snapshot can be shared by different code releases. A
        # manual version alone must not keep the previous worker's script.
        self.static_asset = not self.server.snapshot
        if self.headers.get('If-None-Match') == etag:
            self.send_response_only(304)
            self.send_header('ETag', etag)
            return self.end_headers()
        return self.reply(200, content, [('ETag', etag), ('Content-Type', content_type)])

    def proxy(self, target, body, headers, path, source, preview=None):
        # Defer search replies until the charge or refund has committed.
        def failure(status):
            return (status, b'', 'failed') if path == '/context-api/ask' else self.reply(status)

        upstream = HTTPConnection(LOCAL, self.server.origin_port, timeout=135)
        try:
            # A few app routes have static-only HEAD handlers. Use the same
            # upstream admission for GET and HEAD.
            upstream.request('GET' if self.command == 'HEAD' else self.command, target, body, headers)
            response = upstream.getresponse()
        except (OSError, HTTPException):
            upstream.close()
            return failure(503)
        try:
            if self.diagnostics:
                self.diagnostic_steps = operation_log.steps(response.getheader('X-Municipal-Steps'))
            if not 200 <= response.status < 300:
                return failure(response.status if response.status in (400, 403, 404, 429, 503) else 502)
            mime = response.headers.get_content_type()
            # Compress the published directory before it competes with map
            # startup on the origin connection. Never compress account data.
            if path == '/context-api/resident-geography' and mime == 'application/json' and response.status == 200:
                payload = response.read()
                extra = [('Content-Type', response.getheader('Content-Type')), ('Vary', 'Accept-Encoding')]
                if 'gzip' in {part.strip().lower() for part in self.headers.get('Accept-Encoding','').split(',')}:
                    payload = gzip.compress(payload, compresslevel=3, mtime=0)
                    extra.append(('Content-Encoding','gzip'))
                return self.reply(200, payload, extra)
            if source and (mime not in SOURCE_RESPONSE_TYPES or
                           response.getheader('ETag') != '"' + source + '"'):
                return self.reply(404)
            if preview and (mime not in {'application/json', 'image/jpeg', 'image/png'} or
                            response.getheader('ETag') != '"' + preview + '"'):
                return self.reply(404)
            if path in POST:
                raw = response.read(4_000_001)
                if len(raw) > 4_000_000:
                    return failure(502)
                value = json.loads(raw)
                query = json.loads(body).get('query','') if path=='/context-api/ask' else ''
                result = self.approved_results(value, path, query=query)
                if path == '/context-api/ask':
                    outcome = 'address' if result.get('map_lookup') else result.get('status')
                    return 200, json.dumps(result).encode(), outcome
                # Exact editorial titles are navigation aliases only. Never add them
                # to generated answers, reviewed questions or the evidence index.
                submitted = json.loads(body)
                if (self.request_origin() in self.server.reader_origins
                        and set(submitted) <= {'municipality', 'query'} and not result.get('reviewed')):
                    title = submitted['query'].strip()
                    for key in reversed(self.server.brief_titles.get(title, [])):
                        if key in self.server.records:
                            href = PAGE + '?' + urlencode(dict(municipality=CITY, view='records', record=key))
                            result['results'] = [dict(kind='decision', title=title, href=href)] + [
                                r for r in result['results'] if r.get('href') != href]
                self.reply(200, json.dumps(result).encode(),
                           [('Content-Type', 'application/json; charset=utf-8')])
                if (self.reader_activity and result.get('status') == 'answered' and result.get('reviewed')):
                    submitted = json.loads(body)
                    if (submitted.get('reviewed') == result['reviewed']
                            and submitted.get('catalogue') == self.server.questions.version):
                        key = self.server.questions.by_id.get('reviewed-question:'+result['reviewed'])
                        try:
                            self.reader_activity.question(self.server,self.request_origin(),self.headers,key)
                        except sqlite3.Error:
                            pass
                return
            reader = self.request_origin() in self.server.reader_origins
            if (reader and self.server.authorization_sha256 is None and response.status == 200
                    and self.command in ('GET', 'HEAD') and path in ASSETS | READER_ASSETS
                    and path.endswith(('.js', '.css')) and mime in ('text/javascript', 'application/javascript', 'text/css')
                    and (self.versioned_asset() or
                         (self.cache_reader_asset() and not urlsplit(self.path).query))):
                # Versions are manually assigned. Revalidate the actual bytes
                # after a short lifetime even when a release reuses a version.
                content = response.read()
                etag = '"' + sha256(content).hexdigest() + '"'
                asset = content, etag, response.getheader('Content-Type')
                if self.cache_reader_asset():
                    self.server.reader_assets[path] = asset
                return self.send_asset(*asset)
            # Only full Reader document navigation requests a readable copy.
            # Fetches, hash checks and explicit downloads retain the exact bytes.
            if (reader and source and mime == 'text/plain' and 'text/html' in self.headers.get('Accept','')
                    and parse_qs(urlsplit(target).query).get('raw') != ['1']):
                raw = response.read()
                if sha256(raw).hexdigest() != source:
                    return self.reply(404)
                return self.reply(200,self.server.reader_sources.document(path,source,raw),[
                    ('Content-Type','text/html; charset=utf-8'), ('Vary','Accept'),
                    ('Content-Security-Policy',TEXT_POLICY)])
            pages = self.server.reader_pages if reader else None
            if (path == PAGE or (reader and path == PAGE+'index.html')) and (self.server.accounts or pages):
                body = response.read()
                policy = response.getheader('Content-Security-Policy')
                if mime != 'text/html' or not policy or body.count(b'</body>') != 1:
                    return self.reply(502)
                if pages:
                    body = pages.render(body, parse_qs(urlsplit(target).query, keep_blank_values=True))
                body = self.instrument(self.server.question_menu(body, self.reader_activity))
                if getattr(self.server,'katzrin_admin',False) and self.request_origin().startswith('http://127.0.0.1:'):
                    body=body.replace(b'</head>',b'<script src="/_account/katzrin.js"></script></head>',1)
                if self.server.release_pin:
                    from release_assets import page
                    body, policy = page(body, policy, self.server.release_pin)
                return self.reply(200, body, [
                    ('Content-Type', 'text/html; charset=utf-8'), ('Content-Security-Policy', policy)])
            # Use the same verified helper URL in the Reader and the inline viewer.
            # Keep the viewer's existing, narrower script policy and document lifetime.
            if (reader and self.server.release_pin and path == '/govmap-focus.html' and urlsplit(target).query
                    and self.command == 'GET' and response.status == 200 and mime == 'text/html'):
                from release_assets import assets
                policy = response.getheader('Content-Security-Policy')
                if not policy:
                    return self.reply(502)
                return self.reply(200, assets(response.read(), self.server.release_pin), [
                    ('Content-Type','text/html; charset=utf-8'), ('Content-Security-Policy',policy)])
            if path == '/municipalities/ask' and (self.server.accounts or self.public_activity):
                # Both interfaces share this approved dashboard. Leave its inline script hash intact.
                body = response.read()
                policy = response.getheader('Content-Security-Policy')
                if mime != 'text/html' or not policy or b'</head>' not in body or b'</body>' not in body:
                    return self.reply(502)
                body = self.instrument(body)
                if (reader and self.server.unified and self.headers.get('Sec-Fetch-Dest') == 'iframe'
                        and urlsplit(self.headers.get('Referer','')).path == '/_account/reader/'):
                    body = body.replace(b'</head>', b'<link rel="stylesheet" href="/_account/reader/desk.css"></head>', 1)
                elif self.server.accounts:
                    body = self.server.accounts.dashboard(body)
                if self.public_activity:
                    body = body.replace(b'</head>', b'<script defer src="/_account/activity.js"></script></head>', 1)
                if self.server.release_pin:
                    from release_assets import page
                    body, policy = page(body, policy, self.server.release_pin)
                return self.reply(200, body, [
                    ('Content-Type', 'text/html; charset=utf-8'), ('Content-Security-Policy', policy)])
            self.send_response_only(response.status)
            for name in ('Content-Type', 'Content-Length', 'Content-Security-Policy'):
                value = response.getheader(name)
                # The reviewed text copies are UTF-8. Without a charset, a
                # browser opening a plain-text source may guess Windows-1252.
                if (source and name == 'Content-Type' and value == 'text/plain'
                        and self.request_origin() in self.server.reader_origins):
                    value = 'text/plain; charset=utf-8'
                if value:
                    self.send_header(name, value)
            self.end_headers()
            if self.command != 'HEAD':
                while block := response.read(65536):
                    self.wfile.write(block)
        finally:
            upstream.close()

    def approved_results(self, value, path, *, query=''):
        incomplete=value.pop('incomplete_facts',False)
        results = []
        remapped = {}
        indivisible = value.get('reviewed') or any(
            row.get('unit') in ('reviewed_claim','public_line') for row in value.get('results', []))
        sources = getattr(self.server, 'reader_sources', None)
        extras = []
        if 'extracts' in value:
            from reader_facts import approved_observations
            extras = approved_observations(getattr(sources,'resident',None),CITY,value['extracts'])
            if (path!='/context-api/ask' or value.get('status')!='answered' or not extras
                    or any(k in value for k in ('reading','map_reading','observation'))
                    or 'statements' not in value or any(
                        r.get('unit')!='public_line' for r in value.get('results',()))):
                return dict(status='unavailable',results=[],statements=[],questions=[])
            value['extracts']=extras
            indivisible=True
        if 'map_reading' in value:
            item=value['map_reading']
            if (isinstance(item,dict) and set(item)=={'panel','part','record'}
                    and path=='/context-api/ask' and value.get('status')=='answered'
                    and not value.get('results') and not value.get('statements')
                    and not any(k in value for k in ('reading','observation'))
                    and isinstance(item['record'],str) and (
                        item['part']=='place' and item['panel'] in ('nearby','marker')
                        and item['record'] in self.server.records or
                        not item['record'] and (item['panel'],item['part']) in
                        (('about','about'),('nearby','count')))):
                return dict(status='answered',results=[],statements=[],map_reading=item,
                            model=value.get('model'),warnings=[],map_lookup=False)
            return dict(status='unavailable',results=[],statements=[],questions=[])
        if 'reading' in value:
            from published_reading import approved_reading
            checked = approved_reading(getattr(sources, 'resident', None), CITY, value['reading'], query=query)
            if (not checked or path != '/context-api/ask' or value.get('status') != 'answered'
                    or value.get('results') or value.get('statements') or value.get('observation')):
                return dict(status='unavailable', results=[], statements=[], questions=[])
            return dict(status='answered', results=[], statements=[], reading=checked, public_only=value.get('public_only') is True,
                        model=value.get('model'), warnings=[], map_lookup=False)
        if 'observation' in value:
            # Separate from original document citations. Reconstruct from
            # the dated extract and the matching edition, including all
            # numeric values. No arbitrary model text or URL is accepted.
            from reader_facts import approved_observation
            checked = approved_observation(getattr(sources, 'resident', None), CITY, value['observation'])
            if (not checked or path != '/context-api/ask' or value.get('status') != 'answered'
                    or value.get('results') or value.get('statements')):
                return dict(status='unavailable', results=[], statements=[], questions=[])
            return dict(status='answered', results=[], statements=[], observation=checked,
                        model=value.get('model'), warnings=[], map_lookup=False)
        for index, row in enumerate(value.get('results', []), 1):
            href = row.get('source') or row.get('href') or ''
            url = urlsplit(href)
            match = CORPUS_SOURCE.fullmatch(url.path)
            if match and not url.netloc and not url.scheme and match[1] in self.server.citations:
                link = url.path + ('#' + url.fragment if re.fullmatch(r'page=[0-9]+', url.fragment) else '')
                result = {key: row[key] for key in
                          ('city', 'kind', 'title', 'body', 'matched', 'status', 'page', 'ident') if key in row}
                # Derive the PDF hint from the approved file's digest.
                if sources and sources.formats.get(self.server.citations[match[1]]) == 'application/pdf':
                    result['media_type'] = 'application/pdf'
                if path == '/context-api/ask' and row.get('source_only') is True:
                    result['source_only'] = True
                if path == '/context-api/ask' and row.get('unit')=='public_line':
                    if row.get('ident')!=match[1] or not row.get('pages'):
                        continue
                    if len(row['pages'])==1:
                        result['page_evidence']=True
                    record=row.get('focus',{}).get('record')
                    if (record and record in self.server.records and getattr(sources,'resident',None)
                            and all(type(n) is int and n>0 for n in row['pages'])):
                        from published_reading import published
                        bound=(record,self.server.citations[match[1]],tuple(sorted(row['pages'])))
                        if bound in published(sources.resident,CITY).links:
                            result['record']=record
                if path == '/context-api/ask' and row.get('unit') == 'official_contact' and row.get('body'):
                    result['contact'] = sha256(row['body'].encode()).hexdigest()
                if path == '/context-api/ask' and row.get('unit') == 'reviewed_claim':
                    record = row.get('focus', {}).get('record')
                    if record not in self.server.records or row.get('ident') != match[1] or not row.get('pages'):
                        continue
                    result['record'] = record
                pages = row.get('pages')
                if pages:
                    if (not isinstance(pages,list) or not all(type(n) is int and n>0 for n in pages)
                            or pages[0]!=row.get('page') or url.fragment!=f'page={pages[0]}'):
                        continue
                    if len(pages)>1:
                        # Reconstruct links from the admitted document alone.
                        # Ignore upstream hrefs, including model-generated ones.
                        result['sources'] = [dict(page=n,href=f'{url.path}#page={n}')
                                             for n in dict.fromkeys(pages)]
                remapped[index] = len(results) + 1
                results.append({**result, 'href': link, 'source': link})
            elif (path in ('/context-api/search-suggestions','/context-api/ask') and row.get('kind') == 'decision'
                  and row.get('city') == CITY and row.get('ident') in self.server.records):
                # Decision suggestions navigate to a record in the approved
                # resident presentation. Their raw research fields stay internal.
                link = PAGE + '?' + urlencode({'municipality': CITY, 'view': 'records',
                                                'record': row['ident']})
                results.append({'kind': 'decision', 'title': row['title'], 'href': link})
        value['results'] = results
        value.pop('derived',None)
        if 'statements' in value:
            # A reviewed response is indivisible even if only one citation was removed.
            if indivisible and any(c['reference'] not in remapped for c in value['statements']):
                return dict(status='unavailable',results=[],statements=[],questions=[])
            value['statements'] = [{**claim, 'reference': remapped[claim['reference']]}
                                   for claim in value['statements'] if claim['reference'] in remapped]
            for claim in value['statements']:
                claim.pop('actions', None)
                row = results[claim['reference'] - 1]
                doc = CORPUS_SOURCE.fullmatch(urlsplit(row['source']).path)[1]
                if sources and (links := sources.for_quote(self.server.citations[doc],claim.get('quote',''))):
                    claim['actions'] = links
            if value.get('status') == 'answered' and not value['statements'] and not extras:
                value['status'] = 'insufficient_evidence'
            ops=value.pop('arithmetic',None)
            # An explicitly unbound part must not be filled in later by
            # a calculation over the remaining, separately cited facts.
            if incomplete:
                return value
            if path=='/context-api/ask' and query and value.get('status')=='answered' and not extras:
                from answer_arithmetic import reading, vote_question
                cited=[results[s['reference']-1] for s in value['statements']]
                same_page=(all(r.get('ident') and r.get('page') for r in cited) and
                           len({(r['ident'],r['page']) for r in cited})==1)
                bounded=reading(query,value['statements'],same_page=same_page)
                if bounded:
                    value['derived']=bounded
                    return value
                if vote_question(query):
                    ops=None
            if value.get('status')=='answered' and (ops or extras):
                from answer_arithmetic import annual_amounts, calculate, observed_comparison
                fields=[s.get('text','') for s in value['statements']+extras]
                computed=(annual_amounts(query,fields) or observed_comparison(query,value['statements'],extras)
                          if query and extras else [])
                value['derived']=computed or calculate(ops,' '.join(fields))
        return value
