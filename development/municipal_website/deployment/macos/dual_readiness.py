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


def check_reader_browser(original, reader, *, test_recovery=False, reader_only=False):
    from playwright.sync_api import sync_playwright

    route = '/progress-timeline/?' + urlencode({
        'municipality': CITY, 'view': 'records', 'scope': 'record:' + CLALIT,
        'record': CLALIT, 'event': 'record-' + CLALIT,
    })
    question = '#' + urlencode({'question': CLALIT_QUESTION})
    readings = {}
    with sync_playwright() as playwright:
        with playwright.chromium.launch(channel='chrome', timeout=15_000) as browser:
            for origin, label in ((original, 'primary' if reader_only else 'original'), (reader, 'reader')):
                is_reader = label != 'original'
                readings[label] = []
                for width, height in ((1280, 900), (390, 844)):
                    page = browser.new_page(viewport={'width': width, 'height': height})
                    observe_assets(page, origin)
                    page.set_default_timeout(12_000)
                    try:
                        if reader_only:
                            response = page.goto(origin + '/', wait_until='domcontentloaded', timeout=60_000)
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
                        print(f'Checking {label} GovMap at width {width}', file=sys.stderr, flush=True)
                        # Use an isolated context so a cached response from the
                        # previous decision cannot satisfy the catalogue check.
                        check_map_start(browser, origin, is_reader, width, height)
                        readings[label][-1]['govmap_catalogue'] = 'passed'
                        if test_recovery and label == 'reader':
                            check_map_start(browser, origin, True, width, height, interrupt=True)
                            readings[label][-1]['interrupted_map_start'] = 'recovered'
                            readings[label][-1]['interrupted_timeline'] = 'recovered'
                        readings[label][-1]['map_layers_and_aerial'] = 'passed'
                    finally:
                        page.close()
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


def check_map_start(browser, origin, reader, width, height, *, interrupt=False):
    if interrupt:
        require(urlsplit(origin).hostname == '127.0.0.1', 'Map fault injection requires an isolated gateway')
    page = browser.new_page(viewport={'width': width, 'height': height})
    statuses, attempts, timeline = [], [], []

    def observe(response):
        url = urlsplit(response.url)
        if (url.scheme, url.netloc, url.path) == ('https', 'www.govmap.gov.il', '/api/layers-catalog/baseLayers') \
                and response.request.method == 'GET':
            statuses.append(response.status)

    def interrupt_once(route):
        calls = timeline if route.request.url.endswith('/reviewed.json') else attempts
        calls.append(True)
        if len(calls) == 1:
            route.abort('aborted')
        else:
            route.continue_()

    try:
        page.on('response', observe)
        if not interrupt:
            observe_assets(page, origin)
        if interrupt:
            page.route(origin + '/context-api/map-config', interrupt_once)
            page.route(origin + '/progress-timeline/reviewed.json', interrupt_once)
        page.set_default_timeout(12_000)
        map_controls(page, origin, reader, width)
        verify_catalogue(statuses)
        if interrupt:
            require(len(timeline) == 2, 'Interrupted timeline must recover with one download retry')
            require(len(attempts) >= 2, 'Interrupted map configuration was not retried')
    finally:
        page.close()


def map_controls(page, origin, reader, width):
    record = 'intake-kz-jubilee-tax-arrears'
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
    map_rendered(page, origin, width, int(original == 'true'), 'initial')
    aerial.click()
    expected = 0 if original == 'true' else 1
    require(aerial.get_attribute('aria-pressed') == ('true' if expected else 'false'),
            'The aerial imagery control did not change the selected background')
    map_rendered(page, origin, width, expected, 'selected')


def map_rendered(page, origin, width, expected, phase):
    deadline = monotonic() + 25
    host = urlsplit(origin).netloc
    state = None
    while monotonic() < deadline:
        provider = next((item for item in page.frames if urlsplit(item.url).netloc == host
                         and urlsplit(item.url).path == '/govmap-focus.html'), None)
        if provider:
            state = provider.evaluate("""() => {
                const map = window.municipalMapState;
                return map && {status: map.status, background: map.background, provider: map.provider};
            }""")
            if state == {'status': 'rendered', 'background': expected, 'provider': 'govmap'}:
                return
        page.wait_for_timeout(350)
    raise RuntimeError(f'GovMap at {host} width {width} did not render {phase} background {expected}. '
                       f'Last observed state {state!r}')


def verify(original, reader, manifest, *, browser=True, test_recovery=False):
    expected = manifest['snapshot']
    paths = {path: manifest['files']['resident/' + filename] for path, filename in RESIDENT_RESOURCES.items()}
    paths['/context-api/resident-geography?' + GEO_QUERY] = None
    paths['/context-api/context?' + GEO_QUERY + '&section=municipalities&view=records&record=' + CLALIT] = None
    paths['/context-api/corpus?' + GEO_QUERY] = None
    hashes = {}
    questions = None
    for path, digest in paths.items():
        _, original_bytes = fetch(original, path, expected)
        _, reader_bytes = fetch(reader, path, expected)
        got = sha256(original_bytes).hexdigest()
        require(original_bytes == reader_bytes and (digest is None or got == digest),
                f'Interfaces disagree on the shared data at {path}')
        hashes[path] = got
        if path == '/progress-timeline/reviewed.json':
            questions = json.loads(original_bytes)['menu_questions']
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
            for route in ('/privacy', '/terms'):
                mime, page = fetch(origin, route, expected)
                require(mime == 'text/html', 'Wrong disclosure MIME type at ' + origin + route)
                require(b'<h1>' in page, 'Missing disclosure heading at ' + origin + route)
                require(b'mailto:neuramachine99@gmail.com' in page,
                        'Missing support link at ' + origin + route)
                require(f'href="{route}"'.encode() in homepage, 'Missing homepage link to ' + origin + route)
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
        report['browser'] = check_reader_browser(original, reader, test_recovery=test_recovery, reader_only=reader_only)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original')
    parser.add_argument('reader')
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.original.rstrip('/'), args.reader.rstrip('/'),
                            json.loads(args.manifest.read_bytes())), ensure_ascii=False, indent=2))
