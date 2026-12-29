"""Check both resident presentations against one release manifest."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway import CITY, RESIDENT_RESOURCES
from readiness import require


CLALIT = 'intake-kz-clalit-clinic-lease'
CLALIT_QUESTION = 'katzrin/health-services:old-clinic'
SOURCE = 'doc-db4876c9a4338c2cdb74'
QUESTION = 'כמה כסף אישרה מועצת קצרין בישיבה 312 לשיפוץ מוזיאון קצרין?'
GEO_QUERY = urlencode({'municipality': CITY, 'research': 1, 'progress_preview': 1})


def fetch(origin, path, snapshot, *, payload=None):
    request = Request(origin + path, data=payload, headers={'User-Agent': 'Mozilla/5.0'})
    if payload is not None:
        request.add_header('Origin', origin)
        request.add_header('Content-Type', 'application/json')
    with urlopen(request, timeout=35) as response:
        require(response.headers.get('X-Municipal-Edition') == snapshot, f'Wrong shared edition at {path}')
        return response.headers.get_content_type(), response.read()


def reject(origin, path):
    try:
        with urlopen(Request(origin + path, headers={'User-Agent': 'Mozilla/5.0'}), timeout=10):
            raise RuntimeError(f'An unapproved route is reachable at {path}')
    except HTTPError as error:
        with error:
            require(error.code == 404, f'Expected the restricted route {path} to return 404')


def open_timeline(page, origin, route):
    # The dashboard mounts before the separate reviewed timeline arrives.
    # Keep a bounded cold-load wait distinct from the interaction deadline.
    timeout = 60_000 if urlsplit(origin).scheme == 'https' else 12_000
    response = page.goto(origin + route, wait_until='domcontentloaded', timeout=timeout)
    require(response and response.ok, 'Could not load the decision page')
    frame = page.frame_locator('main > iframe')
    frame.locator('#pt-dialog').wait_for(state='attached', timeout=timeout)
    page.locator('#reader-welcome').wait_for(state='hidden', timeout=timeout)
    return frame


def observe_assets(page, origin):
    # No query strings, cookies or login callback values in diagnostics.
    def log(request, status):
        url = urlsplit(request.url)
        if (url.netloc == urlsplit(origin).netloc and
                (url.path.endswith(('.js', '.css', '/reviewed.json')) or
                 url.path in ('/api/presentation', '/municipalities/ask'))):
            print('Reader asset', url.path, status, file=sys.stderr, flush=True)
    page.on('requestfailed', lambda request: log(request, 'not completed'))
    page.on('response', lambda result: log(result.request, result.status) if result.status >= 400 else None)


def check_map_navigation(presentation, timeline, geography):
    # Identical responses on two hosts can still share an incomplete edition.
    expected = {'record:' + row['id'] for row in presentation['episodes']}
    expected.update('scenario:' + row['id'] for row in presentation['topic_graph']['scenarios'])
    expected.update('stage:' + key for key in timeline['events'])
    expected.update('project:' + row['id'] for row in timeline['issues'])
    expected.update('question:' + row['id'] for row in timeline['questions'])
    expected.update(row['kind'] + ':' + row['id'] for row in timeline['menu_questions'])
    stories = geography.get('map_stories', {})
    require(stories and set(stories) == expected, 'Reader map navigation does not match the published edition')
    require(geography.get('map_guides', {}).get('groups'), 'Missing Reader map guides')


def check_unified_home(page, origin, width):
    response = page.goto(origin + '/', wait_until='domcontentloaded', timeout=60_000)
    require(response and response.ok and page.url == origin + '/_account/reader/',
            'Reader resident landing page did not load')
    pin = response.headers.get('x-reader-release')
    require(pin and page.evaluate('window.readerRelease') == pin and not page.evaluate('!!window.localKatzrin'),
            'Unpinned or private Reader landing page')
    choices = page.locator('#near-latest .choice:visible')
    choices.first.wait_for(timeout=30_000)
    require(choices.count() == (1 if width < 800 else 3)
            and page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'),
            'Reader resident layout did not fit the viewport')
    page.locator('#top .account').first.click()
    page.locator('#identity[open]').wait_for()
    page.keyboard.press('Escape')
    page.locator('#identity[open]').wait_for(state='hidden')


def check_reader_browser(original, reader, *, test_recovery=False, reader_only=False, offline=False, unified=False):
    from playwright.sync_api import sync_playwright

    if offline:
        require(reader_only and test_recovery and all(
            urlsplit(o).hostname == '127.0.0.1' and urlsplit(o).scheme == 'http'
            and urlsplit(o).port and urlsplit(o).port not in (8767,8768,8769,31981,31982)
            for o in (original, reader)), 'Offline check requires private Reader workers')
    route = '/progress-timeline/?' + urlencode({
        'municipality': CITY, 'view': 'records', 'scope': 'record:' + CLALIT,
        'record': CLALIT, 'event': 'record-' + CLALIT,
    })
    question = '#' + urlencode({'question': CLALIT_QUESTION})
    readings = {}
    # One recovery across both interfaces and all widths in this staging run.
    recovery_available = test_recovery
    with sync_playwright() as playwright:
        with playwright.chromium.launch(channel='chrome', timeout=15_000) as browser:
            for origin, label in ((original, 'primary' if reader_only else 'original'), (reader, 'reader')):
                is_reader = label != 'original'
                readings[label] = []
                for width, height in ((1280, 900), (390, 844)):
                    page = browser.new_page(viewport={'width': width, 'height': height})
                    if offline:
                        page.route(GOVMAP + '/**', lambda route: route.abort())
                        page.route(BASEMAPS + '/**', lambda route: route.abort())
                    observe_assets(page, origin)
                    page.set_default_timeout(12_000)
                    try:
                        if reader_only:
                            if unified:
                                check_unified_home(page, origin, width)
                            home = '/progress-timeline/' if unified else '/'
                            response = page.goto(origin + home, wait_until='domcontentloaded', timeout=60_000)
                            require(response and response.ok, 'Reader home did not load')
                            page.locator('#reader-home #rh-query').wait_for(timeout=30_000)
                            page.locator('#rh-content .rh-row').first.wait_for(timeout=60_000)
                            require(page.locator('#rh-city option').evaluate_all('a => a.map(o => o.value)') == [CITY],
                                    'Reader home must show only the approved municipality')
                        print(f'Checking {label} Clalit and search at width {width}', file=sys.stderr, flush=True)
                        frame = open_timeline(page, origin, route)
                        record = frame.locator(f'#narrative-timeline-detail[data-episode-id="{CLALIT}"]')
                        record.wait_for(state='attached')
                        if is_reader:
                            title = frame.locator('.r-title')
                            title.wait_for()
                            require('כללית' in title.inner_text(), 'Reader displayed a different Clalit decision')
                        search = frame.locator('#ask-question')
                        search.wait_for(state='attached')
                        require(search.evaluate('el => el.ownerDocument.documentElement.scrollWidth') <= width + 2,
                                f'{label} has horizontal page overflow')
                        answer = frame.locator('#pt-dialog[open] .qaContent, .pt-docked-answer[open] .qaContent').first
                        # The dashboard canonicalizes its query string on load.
                        # Use the visible decision URL so only the fragment changes.
                        # Rebuilding the query here caused four full document loads.
                        base = page.url.split('#', 1)[0]
                        document = page.evaluate('performance.timeOrigin')
                        dashboard = search.evaluate('el => el.ownerDocument.defaultView.performance.timeOrigin')
                        page.goto(base + question, wait_until='domcontentloaded')
                        answer.wait_for()
                        require('כללית' in answer.inner_text(), f'{label} displayed a different Clalit answer')
                        page.go_back(wait_until='domcontentloaded')
                        answer.wait_for(state='hidden')
                        record.wait_for(state='attached')
                        require(page.url == base, f'{label} Back did not restore the Clalit decision')
                        page.go_forward(wait_until='domcontentloaded')
                        answer.wait_for()
                        require(page.url == base + question and 'כללית' in answer.inner_text(),
                                f'{label} Forward did not restore the Clalit answer')
                        require(page.evaluate('performance.timeOrigin') == document and
                                search.evaluate('el => el.ownerDocument.defaultView.performance.timeOrigin') == dashboard,
                                f'{label} reloaded during question navigation')
                        readings[label].append({'width': width, 'clalit_question_and_history': 'passed',
                                                'same_document': True})
                        explicit_search(page, origin, route)
                        readings[label][-1]['explicit_submitted_answer'] = 'passed'
                        if reader_only:
                            readings[label][-1]['reader_home'] = 'passed'
                            if unified:
                                readings[label][-1]['unified_home'] = 'passed'
                    finally:
                        # Stop the search page's map preload before the cold check.
                        page.close()
                    if offline:
                        # Separate receipts. Never report a local map as native imagery.
                        readings[label][-1]['offline_maps'] = {
                            record: check_map_start(browser, origin, True, width, height, interrupt=True,
                                                    record=record, offline=True)
                            for record in ((BOUNDARY, PLAN) if label == 'reader' else (BOUNDARY,))
                        }
                        continue
                    print(f'Checking {label} GovMap at width {width}', file=sys.stderr, flush=True)
                    # Use an isolated context so a cached response from the
                    # previous decision cannot satisfy the catalogue check.
                    receipt = readings[label][-1]
                    check_staged_map(browser, origin, is_reader, width, height, receipt,
                                     allow_recovery=recovery_available)
                    readings[label][-1]['govmap_catalogue'] = 'passed'
                    if test_recovery and label == 'reader':
                        readings[label][-1]['interrupted_recovery'] = {
                            record: check_staged_map(browser, origin, True, width, height, receipt,
                                                     allow_recovery=recovery_available,
                                                     interrupt=True, record=record)
                            for record in (BOUNDARY, PLAN)
                        }
                        readings[label][-1]['interrupted_map_start'] = 'recovered'
                        readings[label][-1]['interrupted_timeline'] = 'recovered'
                    if 'govmap_recovery' in receipt:
                        recovery_available = False
                    receipt['map_layers_and_aerial'] = 'passed'
    return readings


def explicit_search(page, origin, route):
    frame = open_timeline(page, origin, route)
    frame.locator('#municipal-menu-matches').wait_for(state='attached')
    field = frame.locator('#ask-question')
    ask = origin + '/context-api/ask'
    pending = []
    page.on('request', lambda request: pending.append(request) if request.url == ask else None)
    with page.expect_response(origin + '/context-api/search-suggestions', timeout=25_000) as suggested:
        field.fill(QUESTION)
    require(suggested.value.ok and suggested.value.json()['results'] and not pending,
            'Typing did not produce suggestions without starting generation')
    with page.expect_response(ask, timeout=25_000) as submitted:
        field.press('Enter')
    response = submitted.value
    require(response.ok, 'Explicit search submission failed')
    reply = response.json()
    require(reply.get('status') == 'answered' and any(
        re.search(r'(?<![\d.,])50[,. ]?000(?![\d.,])', statement.get('text', ''))
        and SOURCE in reply['results'][statement['reference']-1].get('href', '')
        for statement in reply.get('statements', [])), 'Explicit answer lacks the reviewed amount and citation')


def verify_catalogue(statuses):
    # A redundant request may be cancelled by GovMap itself. A page with
    # only cancellations or any failed catalogue response must never pass.
    require(bool(statuses) and all(200 <= code < 300 for code in statuses),
            f'GovMap layer catalogue did not load cleanly. HTTP responses {statuses}')


BOUNDARY = 'intake-kz-jubilee-tax-arrears'
PLAN = 'intake-kz-planning-5744-3-2023'

# Use the same clock in the owning dashboard across provider document changes.
TRACE = """addEventListener('message', e=>{
  const m=e.data;
  if(e.origin!==location.origin || m?.type!=='municipal-map-status' ||
     e.source!==document.querySelector('#layout-govmap')?.contentWindow)return;
  (window.mapTrace??=[]).push({ms:performance.now(),epoch:m.epoch||'',id:m.requestId,
    status:m.status,provider:m.provider,probe:!!m.probe,complete:!!m.complete,
    aliases:m.layer_statuses?.map(row=>row.alias).sort()});
})"""


def check_fallback_time(events):
    start = next(e for e in events if e['status'] == 'starting')
    render = next(e for e in events if e['status'] == 'rendered')
    require(not start['epoch'] and render['epoch'] == '1' and render['provider'] == 'local',
            'Expected automatic local recovery on the first switch')
    elapsed = render['ms'] - start['ms']
    limit = 5900 if any(e['status'] == 'frame_loaded' and not e['epoch'] for e in events) else 4000
    require(0 < elapsed < limit, f'Local render missed startup bound ({elapsed:.0f} ms)')
    return round(elapsed)


def verify_view(view, record, geometry, level, provider):
    require(view['record'] == record and view['provider'] == provider and view['status'] == 'rendered',
            f'Wrong decision or provider for {record}, expected {provider}')
    require(view['orientation'] == (record == BOUNDARY) and view['wkts'] == geometry['wkts']
            and view['drawn'] >= len(geometry['wkts']) > 0, f'Incorrect geographic representation for {record}')
    x, y, u, v = geometry['bounds']
    require(view['level'] == level and (view['x']-(x+u)/2)**2 + (view['y']-(y+v)/2)**2 < 25,
            f'Incorrect camera for {record} at level {level}')
    if record == PLAN:
        require(view['selected'] == ['15', '203'] and
                view['layers'] == ['mehoziot_app_taba', 'parcel_all'], 'Plan or parcel layer missing')


def decision_view(frame):
    return frame.locator('#layout-govmap').evaluate("""n=>{
      const w=n.contentWindow,s=w.municipalMapState,f=s.focus,e=s.extent;
      const panel=n.closest('#narrative-map');
      return {provider:s.provider,status:s.status,level:s.level,background:s.background,
        record:n.ownerDocument.querySelector('#narrative-timeline-detail').dataset.episodeId,
        orientation:!!f.town_only,wkts:f.shapes[0].wkts,drawn:s.geometries.length,
        x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2,
        fit:w.MunicipalMapFocus.fittedLevel(f,n.clientWidth,n.clientHeight,true),
        selected:[...panel.querySelectorAll('[data-national][aria-pressed=true]')].map(n=>n.dataset.national).sort(),
        layers:s.layers.slice().sort()};
    }""")


def reject_stale(frame, provider):
    # Use the active WindowProxy and request ID but the abandoned generation.
    host = frame.locator('#layout-govmap')
    host.content_frame.locator('body').evaluate("""()=>{
      const id=parent.mapTrace.filter(e=>!e.probe&&e.status==='rendered').at(-1).id;
      for(const status of ['camera','rendered','background_failed'])
        parent.postMessage({type:'municipal-map-status',epoch:'',requestId:id,status,provider:'obsolete',
                            camera:{x:0,y:0,level:1},probe:true},location.origin);
    }""")
    host.evaluate("""n=>new Promise(resolve=>setTimeout(resolve,200))""")
    count = host.evaluate('n=>n.ownerDocument.defaultView.mapTrace.filter(e=>e.probe).length')
    require(count == (3 if provider == 'local' else 6) and
            frame.locator('#narrative-map').get_attribute('data-map-provider') == provider,
            'Stale callback protection failed')


def exercise_local(frame, record, geometry, aerial):
    host = frame.locator('#layout-govmap')
    elapsed = check_fallback_time(host.evaluate('n=>n.ownerDocument.defaultView.mapTrace'))
    print(f'{record} automatic local render {elapsed} ms', file=sys.stderr, flush=True)
    view = decision_view(frame)
    verify_view(view, record, geometry, view['fit'], 'local')
    require(aerial.is_disabled() and 'ללא תצלום' in aerial.inner_text() and view['background'] == 0,
            'Missing local aerial limitation')
    host.content_frame.locator('.ol-viewport canvas').first.wait_for()
    frame.locator('.pt-map-why').click()
    sources = frame.locator('.pt-map-sources[open]')
    sources.locator('.pt-map-pages a[href]').first.wait_for()
    sources.locator('header button').click()
    host.content_frame.locator('.ol-zoom-in').click()
    host.evaluate("""async (n,level)=>{
      const end=performance.now()+5000;
      while(n.contentWindow.municipalMapState.level!==level){
        if(performance.now()>end)throw Error('Local zoom not confirmed');
        await new Promise(r=>setTimeout(r,60));
      }
    }""", view['level'] + 1)
    reject_stale(frame, 'local')
    zoomed = decision_view(frame)
    verify_view(zoomed, record, geometry, view['level'] + 1, 'local')
    return zoomed


GOVMAP = 'https://www.govmap.gov.il'
BASEMAPS = 'https://basemaps.govmap.gov.il'
CATALOGUE = '/api/layers-catalog/baseLayers'
# Scoped to the embedded Reader map controls, never authentication or search.
CATALOGUES = {'public', 'authenticated'}
GUEST_PROBES = {'guest profile', 'guest refresh', 'guest account'}
RECOVERABLE = CATALOGUES | GUEST_PROBES | {'personal workspace', 'maintenance notice', 'feature flags'}


def map_request(request, origin):
    url = urlsplit(request.url)
    host = f'{url.scheme}://{url.netloc}'
    if host == origin:
        return 'Reader'
    if host not in (GOVMAP, BASEMAPS):
        return None
    if host == GOVMAP and url.path == CATALOGUE and request.method == 'GET':
        return 'authenticated' if 'apiToken' in parse_qs(url.query, keep_blank_values=True) else 'public'
    frame = urlsplit(request.frame.url)
    provider = (frame.scheme, frame.netloc) == ('https', 'www.govmap.gov.il')
    if host == BASEMAPS and request.method == 'GET' and url.path.startswith(
            ('/backgroundMaps/streets_and_buildings_9_2026/', '/tms/orto2025me_update/')):
        if provider and request.resource_type == 'image':
            return 'native image'
        if (request.resource_type == 'fetch' and frame.path == '/govmap-focus.html' and
                not url.query and not {'authorization', 'cookie'}.intersection(request.headers)):
            return 'connectivity probe'
    if host == GOVMAP and provider and (request.method, url.path) in {
            ('GET', '/api/users-management/me'), ('GET', '/api/users-management/refresh'),
            ('POST', '/api/layers-catalog/api/auth')}:
        return 'provider account'
    if host == GOVMAP and url.path.startswith('/api/layers-catalog/layer/'):
        return 'national layer'
    if host == GOVMAP and url.path == '/api/search-service/autocomplete':
        return 'address autocomplete'
    # Use fixed labels only. Request URLs can include personal data or SDK credentials.
    if host == GOVMAP:
        if url.path == '/govmap/api/govmap.api.js':
            return 'GovMap SDK'
        if provider and request.resource_type == 'xhr':
            operation = {
                ('GET', '/api/personal-workspace/workspaces'): 'personal workspace',
                ('GET', '/api/layers-catalog/configuration/maintenanceAlert'): 'maintenance notice',
                ('GET', '/api/layers-catalog/configuration/featureFlags'): 'feature flags',
                ('GET', '/api/layers-catalog/catalog'): 'layer directory',
                ('POST', '/api/search-service/getTypes'): 'search types',
            }.get((request.method, url.path))
            if operation:
                return operation
        if request.resource_type == 'document':
            return 'provider document'
        if url.path.startswith('/assets/') and request.resource_type in ('script', 'stylesheet', 'image', 'font'):
            return 'provider static ' + request.resource_type
    return 'other provider'


class OptionalGovMap502(RuntimeError):
    """All resident checks passed, but this specific SDK request still needs proof."""
    def __init__(self, kind, resource, outcome=None):
        super().__init__(f'{kind} HTTP 502')
        self.kind = kind
        self.resource = resource
        self.outcome = outcome


class CatalogueCancellation(RuntimeError):
    """A public 200 was cancelled by the SDK. Only a clean private replay can clear it."""
    kind = 'public catalogue cancellation'
    def __init__(self, resource, outcome):
        super().__init__('public catalogue cancelled after HTTP 200')
        self.resource = resource
        self.outcome = outcome


class LocalStartup(RuntimeError):
    """The selected map rendered locally instead of reaching the primary provider."""
    verified_delay = None
    scripts = frozenset()


class MapAudit:
    """Keep each SDK document's evidence separate, including across Return to GovMap."""
    def __init__(self, page, origin):
        self.origin = origin
        self.frames, self.requests, self.cancelled = {}, {}, []
        self.errors, self.diagnostics = [], set()
        self.optional = []
        self.boot = {}
        self.detached = {}
        self.stalled = frozenset()
        self.aborted_images = []
        self.directory = []
        self.directory_order = 0
        self.expected_failures, self.failed = set(), []
        page.on('framenavigated', lambda frame: self.frames.pop(frame, None))
        page.on('framedetached', self.detach)
        page.on('request', self.request)
        page.on('response', self.response)
        page.on('requestfinished', lambda req: self.complete(req, True))
        page.on('requestfailed', lambda req: self.complete(req, False))
        page.on('pageerror', self.exception)
        page.expose_binding('mapEvidence', self.event)
        page.add_init_script(path=Path(__file__).with_name('map-evidence.js'))

    def detach(self, frame):
        self.frames.pop(frame, None)
        self.detached[frame] = monotonic()

    def request(self, req):
        kind = map_request(req, self.origin)
        if req.url == self.origin + '/context-api/map-config' and req.resource_type == 'fetch':
            kind = 'configuration'
        if kind in ('configuration', 'GovMap SDK', 'provider document', 'provider static script'):
            owner = req.frame if kind in ('configuration', 'GovMap SDK') else req.frame.parent_frame
            if (owner and owner.url.split('?')[0] == self.origin + '/govmap-focus.html'
                    and req.method == 'GET' and req.redirected_from is None
                    and (kind != 'GovMap SDK' or (req.resource_type == 'script'
                         and req.url == GOVMAP + '/govmap/api/govmap.api.js'))):
                self.boot[req] = dict(owner=owner, frame=req.frame, kind=kind, start=monotonic())
        if kind == 'provider account':
            url = urlsplit(req.url)
            if req.method == 'POST' and not url.query and req.resource_type == 'fetch':
                kind = 'guest account'
            elif req.method == 'GET' and req.resource_type == 'xhr' and not req.post_data_buffer:
                kind = 'guest profile' if url.path == '/api/users-management/me' else 'guest refresh'
        if kind not in ('native image', 'layer directory') and kind not in RECOVERABLE:
            return
        frame = req.frame
        if not (frame.url.startswith(GOVMAP+'/') and frame.parent_frame and
                frame.parent_frame.url.split('?')[0] == self.origin+'/govmap-focus.html'):
            return
        doc = self.frames.setdefault(frame, dict(gets=[], images=set(), view=None))
        item = {'kind': kind}
        if kind == 'layer directory':
            params = parse_qs(urlsplit(req.url).query, keep_blank_values=True)
            auth = 'apiToken' in params
            keys = {'lang', 'apiToken', 'viewerOnly'} if auth else {'lang'}
            item.update(doc=doc, frame=frame, owner=frame.parent_frame, auth=auth, lang=params.get('lang'),
                        direct=req.redirected_from is None and not req.post_data_buffer,
                        valid=set(params) == keys and all(len(v) == 1 and v[0] for v in params.values()))
            item['resource'] = sha256(req.url.encode()).digest()
            self.directory.append(item)
        if kind in RECOVERABLE:
            # Match the complete URL, including its query, only in memory.
            item.update(resource=sha256(req.url.encode()).digest(), direct=req.redirected_from is None, frame=frame)
            if kind in GUEST_PROBES:
                item['resource'] = sha256(req.url.encode()+b'\0'+(req.post_data_buffer or b'')).digest()
            self.optional.append((doc, item))
        if kind in CATALOGUES:
            item['direct'] = item['direct'] and req.resource_type == 'xhr'
            params = parse_qs(urlsplit(req.url).query, keep_blank_values=True)
            item.update(language=params.get('language'), valid=(
                set(params) <= {'language', 'includeAllLayers', 'apiToken'} and
                (kind == 'public' or bool(params['apiToken'][0]))))
            doc['gets'].append(item)
        self.requests[req] = doc, item
        if kind in GUEST_PROBES:
            # Reading full headers can dispatch response and completion events
            # synchronously. Register the request first so none are lost.
            item['anonymous'] = not {'cookie', 'authorization'}.intersection(req.all_headers())

    def response(self, response):
        req = response.request
        kind = map_request(req, self.origin)
        if req in self.boot:
            self.boot[req]['status'] = response.status
        if kind and response.status >= 400:
            if response.status == 401 and kind in ('provider account', 'connectivity probe'):
                if kind not in self.diagnostics:
                    print('GovMap HTTP 401', kind, '(no imagery credit)', file=sys.stderr)
                self.diagnostics.add(kind)
                self.expected_failures.add(req)
            else:
                # Attribute a 502 to the request that failed, never to a
                # different account probe that happened to run in this map.
                if kind == 'provider account' and req in self.requests:
                    kind = self.requests[req][1]['kind']
                error = f'{kind} HTTP {response.status}'
                # Preserve the first cause even when map_controls subsequently times out.
                if error not in self.errors:
                    print('Map request failed:', error, file=sys.stderr, flush=True)
                self.errors.append(error)
        if req in self.requests:
            _, item = self.requests[req]
            item['status'] = response.status
            if item['kind'] == 'layer directory':
                self.directory_order += 1
                item['response_order'] = self.directory_order
            if item['kind'] in RECOVERABLE or item['kind'] == 'layer directory':
                item['direct'] = item['direct'] and not response.from_service_worker
                if kind == 'feature flags' and response.status == 200:
                    item['response'] = response
            if kind == 'native image' and response.ok and response.headers.get('content-type', '').startswith('image/'):
                item['image'] = int(urlsplit(req.url).path.startswith('/tms/'))

    def complete(self, req, success):
        if req in self.boot:
            self.boot[req].update(done=success, failure=req.failure, end=monotonic())
        if not success and req not in self.expected_failures:
            doc, item = self.requests.get(req, (None, {}))
            if item.get('kind') == 'native image':
                self.aborted_images.append((req.frame, doc, req.failure, monotonic()))
            if item.get('kind') != 'layer directory':
                self.failed.append((doc, item.get('kind') or map_request(req, self.origin)))
        if req in self.requests:
            doc, item = self.requests.pop(req)
            item['done'] = success
            if item['kind'] == 'layer directory':
                self.directory_order += 1
                item['finished'] = self.directory_order
                if not success:
                    item['failure'] = req.failure
            if success and 'image' in item:
                doc['images'].add(item['image'])

    def event(self, source, event, view=None):
        frame = source['frame']
        if event == 'catalogue502':
            doc = self.frames.get(frame)
            if doc is None:
                self.errors.append('Unattributed catalogue error')
            else:
                doc['rejections'] = doc.get('rejections', 0) + 1
        elif event == 'cancel':
            self.cancelled.append(self.frames.get(frame))
        elif event == 'render' and frame.url.split('?')[0] == self.origin+'/govmap-focus.html':
            children = [f for f in frame.child_frames if f.url.startswith(GOVMAP+'/')]
            if len(children) > 1 and 'layer directory HTTP 502' in self.errors:
                # Chrome can retain the abandoned child after the owner navigates.
                # Only the successful directory document can claim the render.
                # verify_directory also checks the iframe mounted in the live DOM.
                children = [item['frame'] for item in self.directory if item['frame'] in children
                            and item['auth'] and item.get('done') and item.get('status') == 200]
            doc = self.frames.get(children[0]) if len(children) == 1 else None
            if doc and doc['view'] is None:
                doc['view'] = view
                doc['replaced'] = len(doc['gets']) == 2 and doc['gets'][1].get('done') is True

    def stalled_scripts(self, owner, config):
        # Chrome can tear down a whole viewer before emitting requestfailed
        # for its pending modules. Bind the stall to that one document.
        scripts = [(req, item) for req, item in self.boot.items()
                   if item['owner'] is owner and item['kind'] == 'provider static script']
        pending = [(req, item) for req, item in scripts if not item.get('done')]
        require(pending, 'Missing stalled viewer scripts')
        viewer = pending[0][1]['frame']
        end = self.detached.get(viewer)
        require(end and config['end'] < end and abs(end - config['start'] - 5.4) < .5
                and all(item['frame'] is viewer for _, item in scripts)
                and any(item['frame'] is viewer and item['owner'] is owner and item['kind'] == 'provider document'
                        and item.get('done') and item.get('status') == 200 for item in self.boot.values())
                and any(item.get('done') and item.get('status') == 200 for _, item in scripts),
                'Missing progress in detached viewer')
        require(all(item.get('status') in (None, 200) and end - item['start'] >= 2
                    and ('done' not in item or (item.get('failure') == 'net::ERR_ABORTED'
                         and abs(item['end'] - end) < .5)) for _, item in pending),
                'Unconfirmed viewer script stall')
        return frozenset(sha256(req.url.encode()).digest() for req, _ in pending)

    def verify_scripts(self, mounted, expected):
        completed = {sha256(req.url.encode()).digest() for req, item in self.boot.items()
                     if item['frame'] is mounted and item['kind'] == 'provider static script'
                     and item.get('status') == 200 and item.get('done')}
        require(expected <= completed, 'Incomplete GovMap script recovery')

    def check_viewer_exit(self, boot, config):
        # The owner can hit its visible deadline after both catalogues
        # completed but while the discarded document still has tiles in flight.
        images = self.aborted_images
        require(images and len(images) == len(self.failed), 'Unrelated failed request at viewer exit')
        viewer, doc, _, _ = images[0]
        end = self.detached.get(viewer)
        require(end and abs(end - config['start'] - 5.4) < .5
                and all(f is viewer and d is doc and reason == 'net::ERR_ABORTED' and abs(t-end) < .5
                        for f, d, reason, t in images), 'Unproven viewer cancellation')
        require(any(x['frame'] is viewer and x['kind'] == 'provider document' for x in boot)
                and any(x['kind'] == 'GovMap SDK' for x in boot)
                and any(x['frame'] is viewer and x['kind'] == 'provider static script' for x in boot)
                and all(x.get('status') == 200 and x.get('done') for x in boot),
                'Incomplete provider startup')
        for entry in self.directory:
            require(entry['frame'] is viewer and entry['direct'] and entry['valid'] and (
                entry.get('done') and entry.get('status') == 200 or
                not entry['auth'] and 'status' not in entry and entry.get('done') is False and
                entry.get('failure') in ('net::ERR_ABORTED', 'cancelled')),
                'Unresolved directory request at viewer exit')
        gets = [(d, g) for d, g in self.optional if g['kind'] in CATALOGUES]
        require([g['kind'] for _,g in gets] == ['public','authenticated']
                and all(d is doc and g['frame'] is viewer and g['valid'] and g['direct']
                        and g.get('done') and g.get('status') == 200 for d, g in gets)
                and gets[0][1]['language'] == gets[1][1]['language'], 'Unconfirmed initial catalogue')

    def slow_start(self, owner, deadline, events):
        # No inferred network timeout from a local map alone. The owner must
        # have cancelled a slow SDK download at its *first* visible deadline.
        boot = [x for x in self.boot.values() if x['owner'] is owner]
        config = [x for x in boot if x['kind'] == 'configuration']
        stopped = [x for x in boot if x.get('failure') == 'net::ERR_ABORTED']
        require(not self.errors and not self.cancelled
                and len(config) == 1 and config[0].get('done') and config[0].get('status') == 200,
                'Unconfirmed provider delay or another map failure')
        require(events, 'Missing startup trace')
        initial = [e for e in events if not e['epoch']]
        start = next((e for e in initial if e['status'] == 'starting'), None)
        local = next((e for e in events if e['status'] == 'rendered'), None)
        loaded = any(e['status'] == 'frame_loaded' for e in initial)
        limit = 5400 if loaded else 3750
        require(start and local and start.get('id') and start['id'] == local.get('id')
                and all(e['status'] in ('ready', 'starting', 'frame_loaded') and not e['complete'] for e in initial)
                and all(e.get('id') == start['id'] for e in initial if e['status'] != 'ready')
                and deadline == str(limit) and limit - 50 <= check_fallback_time(events),
                'Unproven GovMap cold deadline')
        if loaded and self.aborted_images:
            self.check_viewer_exit(boot, config[0])
            return 'viewer exit'
        require(not self.optional and not self.directory, 'Unexpected activity before the first map loaded')
        unfinished = [item for item in boot if not item.get('done')]
        if loaded and (self.stalled or len(stopped) != 1 or len(unfinished) != 1):
            require(all(item['kind'] == 'provider static script' for item in unfinished)
                    and self.failed == [(None, 'provider static script')] * len(stopped)
                    and any(item['kind'] == 'GovMap SDK' and item.get('status') == 200 and item.get('done')
                            for item in boot), 'Other failure during GovMap document teardown')
            self.stalled = self.stalled_scripts(owner, config[0])
            return 'provider static script'
        require(len(stopped) == 1 and self.failed == [(None, stopped[0]['kind'])],
                'Unconfirmed GovMap download')
        resource = stopped[0]
        require(resource.get('status') in (None, 200)
                and resource['kind'] in (('provider static script',) if loaded else ('GovMap SDK', 'provider document'))
                and resource['end'] - resource['start'] >= 2
                and config[0]['end'] < resource['end'], 'Unproven GovMap cold start')
        return resource['kind']

    def verify_cold_replay(self, mounted):
        # verify() already checks the SDK's normal, pre-response public GET
        # replacement. A cancelled response or another failure cannot retry.
        doc = self.frames.get(mounted)
        require(doc and doc['images'] == {0, 1} and len(doc['gets']) == 2
                and not doc.get('rejections'), 'Incomplete native GovMap recovery')
        if not self.cancelled:
            require(not self.failed, 'Failed request during GovMap recovery')
            self.catalogue_pair(cancelled=False)
            return
        first, auth = doc['gets']
        require(len(self.cancelled) == 1 and self.cancelled[0] is doc
                and len(self.failed) == 1 and self.failed[0][0] is doc and self.failed[0][1] == 'public'
                and 'status' not in first
                and first['direct'] and auth['direct'] and auth.get('status') == 200,
                'Unverified catalogue replacement on fresh startup')

    def exception(self, error):
        if (error.name, error.message) in (('AxiosError', 'Request failed with status code 502'),
                                          ('Unhandled Promise Rejection', 'AxiosError: Request failed with status code 502')):
            self.errors.append('HTTP 502 exception')
            return
        paired = (error.name, error.message) in (('CanceledError', 'canceled'),
                                                  ('Unhandled Promise Rejection', 'CanceledError: canceled'))
        self.errors.append('cancel' if paired else 'Browser exception '+error.name)

    def optional_resource(self, kind, status):
        matches = [(doc, item) for doc, item in self.optional if item['kind'] == kind]
        if kind in GUEST_PROBES:
            # The SDK may send either anonymous GET twice. Require
            # a single failure, then matching completed reads on fresh startup.
            if status == 502:
                matches = [(doc, item) for doc, item in matches if item.get('status') == 502]
            require(matches and all(item.get('status') == status and item['direct'] and item['anonymous'] and item.get('done')
                    and doc is matches[0][0] and item['resource'] == matches[0][1]['resource']
                    for doc, item in matches), f'Unverified {kind} HTTP {status}')
            if kind in ('guest profile', 'guest refresh') and status == 401 and len(matches) == 2:
                matches = matches[:1]
        require(len(matches) == 1, f'Missing or ambiguous {kind} request')
        doc, item = matches[0]
        view = doc['view']
        # verify() has already proved the only permitted missing HTTP response.
        catalogue = doc['gets'][1:] if any(d is doc for d in self.cancelled) else doc['gets']
        if kind in CATALOGUES:
            require([entry['kind'] for entry in catalogue]==['public','authenticated'] and
                    all(entry['direct'] and entry.get('status')==(status if entry is item else 200)
                        for entry in catalogue) and doc.get('rejections',0)==int(status==502), 'Missing catalogue request or rejection')
        if kind in GUEST_PROBES:
            require(item['anonymous'] and any(c['kind']=='authenticated' and c['direct'] and c.get('status')==200
                                               for c in catalogue), 'Unproven guest account')
        require(catalogue and all(entry['valid'] and entry.get('done') and
                (entry.get('status')==status if entry is item else 200 <= entry.get('status', 0) < 300)
                for entry in catalogue), 'Incomplete same-map catalogue')
        require(item['direct'] and item.get('done') and item.get('status') == status and
                any(current is doc for current in self.frames.values()) and
                view and view['primary'] and view['geometry'] and view['layers'] and
                doc['images'] == {0, 1},
                f'Unproven {kind} HTTP {status} or incomplete same-map journey')
        if kind == 'feature flags' and status == 200:
            try:
                flags = item['response'].json()['data']
            except Exception:
                raise RuntimeError('Unreadable GovMap feature settings') from None
            require(isinstance(flags, dict) and flags and all(isinstance(v, bool) for v in flags.values()),
                    'Invalid GovMap feature settings')
        return item['resource']

    def catalogue_pair(self, *, cancelled):
        # Hash both URLs in memory. Never include SDK credentials in diagnostics.
        gets = [(doc, item) for doc, item in self.optional if item['kind'] in CATALOGUES]
        require(len(gets) == 2, 'Ambiguous catalogue recovery')
        (doc, public), (other, auth) = gets
        view = doc['view']
        require(other is doc and any(current is doc for current in self.frames.values())
                and doc.get('replaced') and not doc.get('rejections')
                and (public['kind'], auth['kind']) == ('public', 'authenticated')
                and all(row['direct'] and row['valid'] and row.get('status') == 200 for row in (public, auth))
                and public['language'] == auth['language'] and auth.get('done') is True
                and type(public.get('done')) is bool and (cancelled or public['done'])
                and view and view['primary'] and view['geometry'] and view['layers']
                and view['background'] in doc['images'] and doc['images'] == {0, 1},
                'Unverified catalogue recovery or native map')
        if cancelled:
            require(self.errors == ['cancel'] and len(self.cancelled) == 1 and self.cancelled[0] is doc,
                    'Ambiguous SDK cancellation')
        else:
            require(not self.errors and not self.cancelled, 'Unclean catalogue replay')
        return public['resource'], auth['resource']

    def direct_directory(self, page, status, statuses):
        # Normal visit only. Bind the directory, catalogues and imagery to
        # the viewer still mounted in the decision, never an abandoned frame.
        host = page.frame_locator('main > iframe').locator('#layout-govmap')
        owner = host.element_handle().content_frame()
        mounted = owner.locator('#map iframe').element_handle().content_frame()
        doc = self.frames.get(mounted)
        expected = ['layer directory HTTP 502'] if status == 502 else []
        replaced = status == 200 and bool(self.cancelled)
        if replaced:
            # Only the SDK's documented pre-response cancellation can leave a
            # single catalogue response. verify() also checks the browser error.
            self.verify_cold_replay(mounted)
            expected = ['cancel']
        require(doc and mounted.parent_frame is owner and len(self.directory) == 2
                and self.errors == expected and (replaced or not (self.cancelled or self.failed)),
                'Unverified GovMap directory journey')
        public, auth = self.directory
        require(all(item['owner'] is owner and item['frame'] is mounted and item['doc'] is doc
                    and item['valid'] and item['direct'] for item in self.directory)
                and not public['auth'] and auth['auth'] and public['lang'] == auth['lang']
                and 'status' not in public and public.get('failure') in ('net::ERR_ABORTED', 'cancelled')
                and auth.get('done') and auth.get('status') == status
                and public['finished'] < auth['response_order'] < auth['finished'],
                'Missing ordered GovMap directory requests')
        view = doc['view']
        gets = doc['gets']
        require(doc.get('replaced') and not doc.get('rejections')
                and [g['kind'] for g in gets] == ['public', 'authenticated']
                and statuses == ([200] if replaced else [200, 200])
                and all(g['direct'] and g['valid'] for g in gets)
                and all(g.get('done') and g.get('status') == 200 for g in (gets[1:] if replaced else gets))
                and gets[0]['language'] == gets[1]['language']
                and view and view['primary'] and view['geometry'] and view['layers'] and view['drawn'] > 0
                and view['background'] in doc['images'] and doc['images'] == {0, 1},
                'Missing same-viewer GovMap catalogue, geometry, layers or native imagery')
        # Compare exact requests in memory only. Their URLs contain SDK credentials.
        return tuple(item['resource'] for item in (public, auth, *gets))

    def verify_directory(self, owner, mounted):
        # A directory lookup is separate from the baseLayers catalogue.
        # Count events, never retain directory URLs or export credentials.
        def cancelled(item):
            return ('status' not in item and item.get('failure') in ('net::ERR_ABORTED', 'cancelled'))

        def completed(item, status):
            return item.get('done') and item.get('status') == status

        require(all(kind == 'public' and doc is not None and any(doc is c for c in self.cancelled)
                    for doc, kind in self.failed), 'Unresolved request failure during GovMap directory recovery')
        require(owner is not None and len(self.directory) in (3, 4) and
                all(item['valid'] and item['direct'] and item['owner'] is owner
                    and item['lang'] == self.directory[0]['lang'] for item in self.directory),
                'Invalid GovMap directory requests')
        public, failed, *anonymous, fresh = self.directory
        require(not public['auth'] and cancelled(public) and failed['auth'] and completed(failed, 502)
                and fresh['auth'] and completed(fresh, 200) and public['doc'] is failed['doc']
                and public['finished'] < failed['response_order'] < failed['finished'] < fresh['response_order'],
                'Missing ordered GovMap directory replacement')
        doc = fresh['doc']
        require(doc is not failed['doc'] and self.frames.get(mounted) is doc and mounted is fresh['frame']
                and mounted.parent_frame is owner, 'Stale GovMap directory replacement')
        for item in anonymous:
            require(not item['auth'] and item['doc'] is doc and (cancelled(item) or completed(item, 200))
                    and item['finished'] < fresh['response_order'], 'Unresolved replacement directory request')
        view = doc['view']
        require(view and view['primary'] and view['geometry'] and view['layers'] and view['selected'] > 0
                and view['background'] in doc['images'] and doc['images'] == {0, 1} and any(get['kind'] == 'authenticated' and get['valid']
                    and get['direct'] and completed(get, 200) for get in doc['gets']),
                'Missing replacement GovMap selection, imagery or authenticated catalogue')
        print('GovMap directory event order', public['finished'], failed['finished'], fresh['finished'],
              'selected', view['selected'], 'drawn', view['drawn'], file=sys.stderr, flush=True)

    def verify(self, outcome=None, owner=None):
        # Resolving the mounted iframe can dispatch additional browser events.
        if outcome == 'directory_recovery':
            require(owner is not None, 'Missing GovMap owner')
            mounted = owner.locator('#map iframe').element_handle().content_frame()
        require(self.errors.count('cancel') == len(self.cancelled), f'Unexpected map errors {self.errors}')
        for doc in self.cancelled:
            require(doc and len(doc['gets']) == 2 and doc.get('replaced') and
                    sum(other is doc for other in self.cancelled) == 1, 'Unproven catalogue replacement')
            first, auth = doc['gets']
            if first.get('status') == 200:
                raise CatalogueCancellation(self.catalogue_pair(cancelled=True), outcome)
            require(first['kind'] == 'public' and first['valid'] and first.get('done') is False and
                    'status' not in first and auth['kind'] == 'authenticated' and auth['valid'] and
                    auth['language'] == first['language'] and auth.get('done') and 200 <= auth.get('status', 0) < 300,
                    'Missing successful replacement of cancelled public catalogue')
            view = doc['view']
            require(view['primary'] and view['geometry'] and view['layers'] and
                    view['background'] in doc['images'], 'Missing same-map render, selection or imagery')
        other = [error for error in self.errors if error != 'cancel']
        if outcome == 'directory_recovery':
            require(other == ['layer directory HTTP 502'], 'Unexpected errors during directory recovery')
            self.verify_directory(owner, mounted)
            other = []
        optional = next((kind for kind in RECOVERABLE-CATALOGUES if other == [f'{kind} HTTP 502']), None)
        for kind in CATALOGUES:
            if sorted(other)==sorted([f'{kind} HTTP 502','HTTP 502 exception']):
                optional = kind
        require(not other or optional, f'Unexpected map errors {self.errors}')
        for doc in self.cancelled:
            view = doc['view']
            print('WARNING verified GovMap catalogue replacement', doc['gets'][1]['status'],
                  'background', view['background'], 'selected', view['selected'], 'drawn', view['drawn'],
                  file=sys.stderr, flush=True)
        if optional:
            raise OptionalGovMap502(optional, self.optional_resource(optional, 502), outcome)


def check_staged_map(browser, origin, reader, width, height, receipt, *, allow_recovery,
                     interrupt=False, record=BOUNDARY):
    url = urlsplit(origin)
    available = (allow_recovery and 'govmap_recovery' not in receipt and reader and
                 url.scheme == 'http' and url.hostname == '127.0.0.1'
                 and url.port and url.port not in (31981, 31982))

    def journey(confirm=None):
        return check_map_start(browser, origin, reader, width, height, interrupt=interrupt,
                               record=record, confirm=confirm,
                               allow_start_recovery=bool(available and not interrupt and confirm is None))

    try:
        outcome = journey()
        if outcome == 'directory_recovery':
            require(available and interrupt, 'Directory recovery requires unused private staging recovery')
            # The Reader has already replaced the viewer. Never replay this journey.
            receipt['govmap_recovery'] = dict(request='layer directory', initial_status=502, verified_status=200,
                                              record=record, interrupted=interrupt, outcome=outcome)
            print('WARNING verified GovMap directory recovery: HTTP 502 then 200', file=sys.stderr, flush=True)
        return outcome
    except LocalStartup as failure:
        if not available or interrupt or not failure.verified_delay:
            raise
        # Exercise the very same normal route from scratch. Nothing on the
        # failed document, including its tiles, counts towards native readiness.
        print('Verifying slow GovMap startup in a fresh context:', failure.verified_delay, file=sys.stderr)
        outcome = journey(confirm=failure)
        require(outcome == 'direct_govmap', 'Clean native GovMap startup required')
        receipt['govmap_recovery'] = dict(request=failure.verified_delay, record=record,
                                          initial_status='timeout', verified_status=200,
                                          interrupted=False, outcome=outcome)
        print('WARNING verified GovMap cold-start recovery', file=sys.stderr, flush=True)
        return outcome
    except (OptionalGovMap502, CatalogueCancellation) as failure:
        if not available:
            raise
        # The first context is closed. No error from this second run is recoverable.
        print('Checking fresh GovMap session after', failure, file=sys.stderr, flush=True)
        outcome = journey(confirm=failure)
        require(outcome == failure.outcome, 'Recovery took a different map startup path')
        expected = 401 if failure.kind in GUEST_PROBES else 200
        print('WARNING verified GovMap recovery:', failure, 'then HTTP', expected, file=sys.stderr, flush=True)
        initial = 200 if isinstance(failure, CatalogueCancellation) else 502
        receipt['govmap_recovery'] = dict(request=failure.kind, initial_status=initial, verified_status=expected,
                                          record=record, interrupted=interrupt, outcome=outcome)
        return outcome


def check_map_start(browser, origin, reader, width, height, *, interrupt=False, record=BOUNDARY,
                    confirm=None, allow_start_recovery=False, offline=False):
    if offline:
        url = urlsplit(origin)
        require(interrupt and url.scheme == 'http' and url.port and url.port not in (8767, 8768, 8769),
                'Offline test requires isolated interruption')
    if interrupt:
        require(reader and urlsplit(origin).hostname == '127.0.0.1' and urlsplit(origin).port not in (31981, 31982),
                'Map fault injection requires an isolated gateway')
    page = browser.new_page(viewport={'width': width, 'height': height})
    statuses, attempts, timeline = [], [], []
    recovered = set()

    def observe(response):
        url = urlsplit(response.url)
        if interrupt and response.ok and response.url in (origin+'/progress-timeline/reviewed.json',
                                                         origin+'/context-api/map-config'):
            recovered.add(url.path)
        if (url.scheme, url.netloc, url.path) == ('https', 'www.govmap.gov.il', '/api/layers-catalog/baseLayers') \
                and response.request.method == 'GET':
            statuses.append(response.status)

    def interrupt_once(route):
        calls = timeline if route.request.url.endswith('/reviewed.json') else attempts
        calls.append(True)
        if len(calls) == 1:
            audit.expected_failures.add(route.request)
            route.abort('aborted')
        else:
            route.continue_()

    try:
        page.on('response', observe)
        audit = MapAudit(page, origin)
        if offline:
            def disconnect(route):
                if route.request.url == GOVMAP + '/govmap/api/govmap.api.js':
                    audit.expected_failures.add(route.request)
                route.abort('internetdisconnected')
            page.route(GOVMAP + '/**', disconnect)
            page.route(BASEMAPS + '/**', disconnect)
        if not interrupt:
            observe_assets(page, origin)
        if reader:
            page.add_init_script(TRACE)
        if interrupt:
            page.route(origin + '/context-api/map-config', interrupt_once)
            page.route(origin + '/progress-timeline/reviewed.json', interrupt_once)
        page.set_default_timeout(12_000)
        try:
            args = page, origin, reader, width, record, interrupt, statuses
            outcome = map_controls(*args, offline=True) if offline else map_controls(*args)
        except LocalStartup as failure:
            if not allow_start_recovery:
                raise
            frame = page.frame_locator('main > iframe')
            host = frame.locator('#layout-govmap')
            deadline, events = host.evaluate('(n)=>[n.dataset.coldTimeout,n.ownerDocument.defaultView.mapTrace]')
            kind = audit.slow_start(host.element_handle().content_frame(), deadline, events)
            pack = page.request.get(origin + '/context-api/resident-geography?' + GEO_QUERY).json()
            exercise_local(frame, record, map_geometry(pack, record), frame.locator('.protocolAerial:visible').first)
            if kind == 'viewer exit':
                require(statuses == [200, 200] and audit.slow_start(
                    host.element_handle().content_frame(), deadline, events) == kind, 'Changed viewer exit')
            elif audit.stalled:
                failure.scripts = audit.stalled
                require(audit.slow_start(host.element_handle().content_frame(), deadline, events) == kind
                        and audit.stalled == failure.scripts, 'Changed provider failure')
            else:
                require(len(audit.failed) == 1, 'Unexpected request failure during local recovery')
            require(not audit.errors and (not statuses or kind == 'viewer exit'), 'Local map recovery failed')
            failure.verified_delay = kind
            raise
        if interrupt:
            require(len(timeline) == 2, 'Interrupted timeline must recover with one download retry')
            require(len(attempts) >= 2, 'Interrupted map configuration was not retried')
            require(len(recovered) == 2, 'Missing successful timeline or configuration response')
        if offline:
            require(outcome == 'offline_local' and not statuses and not audit.errors and not audit.failed
                    and any(r['kind'] == 'GovMap SDK' and r.get('done') is False for r in audit.boot.values()),
                    'Missing SDK interruption or failed local recovery')
            return outcome
        if isinstance(confirm, LocalStartup):
            require(statuses in ([200], [200, 200]), 'Unexpected catalogue responses during cold replay')
            host = page.frame_locator('main > iframe').locator('#layout-govmap')
            mounted = host.content_frame.locator('#map iframe').element_handle().content_frame()
        elif isinstance(confirm, CatalogueCancellation):
            require(statuses == [200, 200] and audit.catalogue_pair(cancelled=False) == confirm.resource,
                    'Different or incomplete public catalogue replay')
        elif confirm is not None and confirm.kind == 'layer directory':
            require(reader and not interrupt and outcome == 'direct_govmap'
                    and audit.direct_directory(page, 200, statuses) == confirm.resource,
                    'Different or incomplete GovMap directory replay')
        elif confirm is not None:
            if confirm.kind in CATALOGUES:
                require(statuses==[200,200], 'Incomplete recovered catalogue pair')
            expected = 401 if confirm.kind in GUEST_PROBES else 200
            require(audit.optional_resource(confirm.kind, expected) == confirm.resource,
                    'GovMap recovery fetched a different resource')
        # Reading the settings body can deliver additional browser events.
        try:
            owner = None
            if outcome == 'directory_recovery':
                require(interrupt and confirm is None, 'Unexpected directory recovery on replay')
                host = page.frame_locator('main > iframe').locator('#layout-govmap')
                owner = host.element_handle().content_frame()
            if (allow_start_recovery and outcome == 'direct_govmap'
                    and audit.errors == ['layer directory HTTP 502']):
                raise OptionalGovMap502('layer directory', audit.direct_directory(page, 502, statuses), outcome)
            audit.verify(outcome, owner)
            if isinstance(confirm, LocalStartup):
                audit.verify_cold_replay(mounted)
                if confirm.scripts:
                    audit.verify_scripts(mounted, confirm.scripts)
        except CatalogueCancellation:
            require(statuses == [200, 200], 'Missing public and authenticated HTTP 200 pair')
            raise
        except OptionalGovMap502 as failure:
            if failure.kind in CATALOGUES:
                require(statuses==([502,200] if failure.kind=='public' else [200,502]),
                        'Incomplete initial catalogue pair')
            else:
                verify_catalogue(statuses)
            raise
        verify_catalogue(statuses)
        print(f'Map {record} width {width}: {outcome}, catalogue {statuses}', file=sys.stderr, flush=True)
        return outcome
    except Exception as error:
        if not isinstance(error, LocalStartup) or not error.verified_delay:
            print(f'Map {record} width {width} failed, interrupted={interrupt}, catalogue {statuses}', file=sys.stderr)
        raise
    finally:
        page.close()


def map_controls(page, origin, reader, width, record, interrupt, statuses, offline=False):
    # Only actual SDK image downloads qualify. A local render, HEAD check,
    # toolbar state or an optional GovMap layer cannot pass this gate.
    images = {} if reader else set()

    def observed(req):
        if map_request(req, origin) != 'native image':
            return
        response = req.response()
        if not response or not response.ok or not response.headers.get('content-type', '').startswith('image/'):
            return
        target = images.setdefault(req.frame, set()) if reader else images
        target.add(int(urlsplit(req.url).path.startswith('/tms/orto2025me_update/')))

    if reader:
        page.on('framenavigated', lambda f: images.pop(f, None))
        page.on('framedetached', lambda f: images.pop(f, None))
    page.on('requestfinished', observed)
    query = urlencode({'municipality': CITY, 'view': 'records', 'record': record,
                       'scope': 'record:' + record, 'event': 'record-' + record})
    frame = open_timeline(page, origin, '/progress-timeline/?' + query)
    frame.locator(f'#narrative-timeline-detail[data-episode-id="{record}"]').wait_for(state='attached')
    if reader:
        frame.locator('.r-open-map' if width > 900 else '.r-mobile-map').click()
    menu = frame.locator('.protocolLayerMenu summary').first
    menu.click()
    frame.locator('.protocolLayerMenu[open] label').first.wait_for()
    menu.click()
    aerial = frame.locator('.protocolAerial:visible').first
    original = aerial.get_attribute('aria-pressed')
    require(original in ('true', 'false'), 'Missing initial GovMap background selection')
    # Confirm the initial provider frame before testing a background change.
    # A visible toolbar can precede the asynchronous GovMap bootstrap.
    initial = int(original == 'true')
    owner = frame.locator('#layout-govmap') if reader else None
    provider = map_rendered(page, origin, width, initial, 'initial', images, allow_local=interrupt, owner=owner)
    local = provider == 'local'
    if reader:
        pack = page.request.get(origin + '/context-api/resident-geography?' + GEO_QUERY).json()
        geometry = map_geometry(pack, record)
        start_url = page.url
        if local:
            before = exercise_local(frame, record, geometry, aerial)
            back = frame.locator('.protocolSwitch')
            require('חזרה ל־GovMap' in back.inner_text(), 'Missing Return to GovMap')
            images.clear()
            previous = len(statuses)
            if offline:
                require(page.url == start_url, 'Offline map changed the decision URL')
                return 'offline_local'
            back.click()
            map_rendered(page, origin, width, initial, 'restored', images, owner=owner)
            # Check all statuses in the final audit after both backgrounds.
            require(any(200<=code<300 for code in statuses[previous:]), 'Missing restored catalogue')
            reject_stale(frame, 'govmap')
        else:
            before = decision_view(frame)
            verify_view(before, record, geometry, before['fit'], 'govmap')
        verify_restored(frame, record, geometry, before, initial)
    aerial.click()
    expected = 0 if original == 'true' else 1
    require(aerial.get_attribute('aria-pressed') == ('true' if expected else 'false'),
            'The aerial imagery control did not change the selected background')
    map_rendered(page, origin, width, expected, 'selected', images, owner=owner)
    if reader:
        verify_restored(frame, record, geometry, before, expected)
    if interrupt:
        require(page.url == start_url, 'Map recovery navigated away from the decision')
        events = owner.evaluate('n=>n.ownerDocument.defaultView.mapTrace')
        epochs = list(dict.fromkeys(e['epoch'] for e in events))
        if not local and epochs == ['', '1']:
            verify_directory_transition(events, before['layers'])
            return 'directory_recovery'
        require(epochs == (['', '1', '2'] if local else ['']), 'Unexpected provider transition')
    return 'local_then_govmap' if local else 'direct_govmap'


def map_geometry(pack, record):
    if record == BOUNDARY:
        return pack['local_map']['municipality_area']['geometry']
    places = pack['decision_places']
    site = next(p for p in places['records'][record] if p.get('object') and not
                (p.get('fallback') or p.get('orientation_only') or p.get('context_for')))
    return places['objects'][site['object']]['geometry']


def verify_directory_transition(events, layers):
    failed = [e for e in events if e['status'] == 'directory_failed']
    require(layers and len(failed) == 1 and failed[0]['epoch'] == '' and failed[0].get('id')
            and failed[0].get('aliases') == layers, 'Missing original GovMap directory selection')
    rendered = next((e for e in events if e['status'] == 'rendered'), None)
    require(rendered and rendered['epoch'] == '1' and rendered.get('provider') == 'govmap'
            and rendered['ms'] > failed[0]['ms'] and rendered.get('id') == failed[0]['id']
            and rendered.get('aliases') == layers, 'GovMap replacement changed the requested map')


def verify_restored(frame, record, geometry, before, background):
    view = decision_view(frame)
    verify_view(view, record, geometry, before['level'], 'govmap')
    require(view['selected'] == before['selected'] and view['background'] == background and
            (view['x']-before['x'])**2 + (view['y']-before['y'])**2 < 25,
            'Provider switch lost selection or camera')


def native_images(images, owner, expected, phase):
    if owner is None:
        return expected in images
    # Only the currently mounted document can prove both backgrounds.
    mounted = owner.content_frame.locator('#map iframe').element_handle().content_frame()
    needed = {0, 1} if phase == 'selected' else {expected}
    return needed <= images.get(mounted, set())


def map_rendered(page, origin, width, expected, phase, images, *, allow_local=False, owner=None):
    deadline = monotonic() + 25
    host = urlsplit(origin).netloc
    state = None
    while monotonic() < deadline:
        if owner is not None:
            # The SDK document is replaced on failover and on Return. Read
            # through the stable dashboard and wait for its acknowledgement.
            state = owner.evaluate("""(n,restoring)=>{
                const map=n.contentWindow?.municipalMapState;
                if (!map || n.closest('#narrative-map').dataset.mapRender!=='rendered') return null;
                if (restoring && !n.ownerDocument.defaultView.mapTrace.some(
                    e=>!e.probe && e.epoch==='2' && e.status==='rendered' && e.provider==='govmap')) return null;
                return {status:map.status,background:map.background,provider:map.provider};
            }""", phase == 'restored')
        else:
            provider = next((item for item in page.frames if urlsplit(item.url).netloc == host
                             and urlsplit(item.url).path == '/govmap-focus.html'), None)
            if not provider:
                page.wait_for_timeout(350)
                continue
            state = provider.evaluate("""() => {
                const map = window.municipalMapState;
                return map && {status: map.status, background: map.background, provider: map.provider};
            }""")
        if state and state.get('provider') == 'local':
            if not allow_local:
                if owner is not None and phase == 'initial' and state['status'] == 'rendered':
                    raise LocalStartup(f'GovMap at {host} width {width} did not render initial background {expected}: local')
                break
            if state['status'] == 'rendered':
                return 'local'
        if (state == {'status': 'rendered', 'background': expected, 'provider': 'govmap'}
                and native_images(images, owner, expected, phase)):
            return 'govmap'
        page.wait_for_timeout(350)
    raise RuntimeError(f'GovMap at {host} width {width} did not render {phase} background {expected}. '
                       f'Last observed state {state!r}, SDK imagery {list(images.values()) if owner else images!r}')


def verify(original, reader, manifest, *, browser=True, test_recovery=False, offline=False):
    expected = manifest['snapshot']
    paths = {path: manifest['files']['resident/' + filename] for path, filename in RESIDENT_RESOURCES.items()}
    if 'resident/content.json' in manifest['files']:
        paths['/api/resident-content'] = manifest['files']['resident/content.json']
    paths['/context-api/resident-geography?' + GEO_QUERY] = None
    paths['/context-api/context?' + GEO_QUERY + '&section=municipalities&view=records&record=' + CLALIT] = None
    paths['/context-api/corpus?' + GEO_QUERY] = None
    hashes = {}
    questions = None
    navigation = {}
    for path, digest in paths.items():
        _, original_bytes = fetch(original, path, expected)
        _, reader_bytes = fetch(reader, path, expected)
        got = sha256(original_bytes).hexdigest()
        require(original_bytes == reader_bytes and (digest is None or got == digest),
                f'Interfaces disagree on the shared data at {path}')
        hashes[path] = got
        if path == '/progress-timeline/reviewed.json':
            timeline = json.loads(original_bytes)
            questions = timeline['menu_questions']
        elif manifest.get('unified_reader') is True and path in (
                '/api/presentation', '/context-api/resident-geography?' + GEO_QUERY):
            navigation[path.split('?')[0]] = json.loads(original_bytes)
    if manifest.get('unified_reader') is True:
        check_map_navigation(navigation['/api/presentation'], timeline,
                             navigation['/context-api/resident-geography'])
    require(any(row['id'] == CLALIT_QUESTION and CLALIT in row['records'] for row in questions),
            'The reviewed Clalit clinic question is missing from the shared menus')

    query = json.dumps({'query': 'כללית', 'municipality': CITY, 'record': CLALIT}).encode()
    suggestion = '/context-api/search-suggestions'
    _, left = fetch(original, suggestion, expected, payload=query)
    _, right = fetch(reader, suggestion, expected, payload=query)
    require(json.loads(left)['results'] and json.loads(left) == json.loads(right),
            'Clalit search suggestions differ between interfaces')
    path = '/context-api/corpus-source/' + SOURCE
    for origin in (original, reader):
        if manifest.get('email_accounts'):
            request = Request(origin + '/_account/session', headers={'User-Agent': 'Mozilla/5.0'})
            with urlopen(request, timeout=10) as response:
                session = json.load(response)
                require('no-store' in response.headers.get('Cache-Control', ''),
                        'Account response can be cached')
            require(session['tier'] == 'guest' and not session['admin'] and not session['links']
                    and session['google'] is bool(manifest.get('google_accounts') and origin.startswith('https://'))
                    and session['email'] is None
                    and session['limits'] == {'guest': 10, 'free': 20, 'paid': 100, 'admin': None},
                    'Incorrect public account options')
            _, homepage = fetch(origin, '/progress-timeline/', expected)
            _, dashboard = fetch(origin, '/municipalities/ask', expected)
            dialog = dashboard.partition(b'<dialog id="account-dialog"')[2].partition(b'</dialog>')[0]
            for route in ('/privacy', '/terms'):
                mime, page = fetch(origin, route, expected)
                require(mime == 'text/html', 'Wrong disclosure MIME type at ' + origin + route)
                require(b'<h1>' in page, 'Missing disclosure heading at ' + origin + route)
                require(b'mailto:municipalityguide@gmail.com' in page,
                        'Missing support link at ' + origin + route)
                link = f'href="{route}"'.encode()
                require(link not in homepage, 'Unexpected homepage link to ' + origin + route)
                require(link in dialog and dashboard.count(link) == 1,
                        'Expected a single login dialog link to ' + origin + route)
            if session['google']:
                # Check the login request without following it or sending credentials.
                _, raw = fetch(origin, '/_account/google', expected, payload=b'{}')
                target = urlsplit(json.loads(raw)['url'])
                params = parse_qs(target.query)
                require(target.scheme == 'https' and target.netloc == 'accounts.google.com'
                        and target.path == '/o/oauth2/v2/auth'
                        and params.get('redirect_uri') == [origin + '/_account/google/callback']
                        and params.get('scope') == ['openid email']
                        and params.get('code_challenge_method') == ['S256']
                        and params.get('state') and params.get('code_challenge'),
                        'Incorrect Google authorization request')
            for private in ('/_account/desk/', '/_account/launcher', '/_account/members'):
                reject(origin, private)
        kind, body = fetch(origin, path, expected)
        require(kind == 'application/pdf' and sha256(body).hexdigest() == manifest['citations'][SOURCE],
                'The two interfaces must serve the same approved citation')
        for private in ('/admin', '/api/tags', '/context-api/archive', '/export', '/.git/config',
                        '/__resident_reader/progress-timeline/', '/context-api/intelligence'):
            reject(origin, private)

    reader_only = manifest.get('reader_only') is True
    if reader_only:
        for origin in (original, reader):
            for asset in ('reader.js', 'progress-timeline/shell.js'):
                _, script = fetch(origin, '/' + asset, expected)
                require(sha256(script).hexdigest() == manifest['files']['development/municipal_reader/site/' + asset],
                        'Wrong Reader code at ' + origin)
            reject(origin, '/context-api/reader-source/doc-00000000000000000000')
    else:
        for path in ('/reader.js', '/context-api/reader-source/' + SOURCE):
            reject(original, path)
    reject(reader, '/context-api/reader-source/doc-00000000000000000000')
    preview = '/context-api/reader-source/' + SOURCE
    kind, metadata = fetch(reader, preview, expected)
    require(kind == 'application/json' and json.loads(metadata)['kind'] == 'pdf', 'Reader preview metadata failed')
    kind, image = fetch(reader, preview + '?page=35', expected)
    require(kind == 'image/png' and image.startswith(b'\x89PNG\r\n\x1a\n'), 'Reader PDF preview failed')
    if reader_only:
        require(fetch(original, preview + '?page=35', expected) == (kind, image),
                'Reader preview differs on the primary hostname')
    report = {'snapshot': expected, 'data_sha256': hashes, 'shared_suggestions': 'passed',
              'approved_citation': 'passed', 'restricted_routes': 'passed', 'reader_preview': 'passed'}
    if browser:
        report['browser'] = check_reader_browser(original, reader, test_recovery=test_recovery,
                                                 reader_only=reader_only, offline=offline,
                                                 unified=manifest.get('unified_reader') is True)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original')
    parser.add_argument('reader')
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.original.rstrip('/'), args.reader.rstrip('/'),
                            json.loads(args.manifest.read_bytes())), ensure_ascii=False, indent=2))
