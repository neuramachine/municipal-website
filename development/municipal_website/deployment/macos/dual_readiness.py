"""Check both resident presentations against one release manifest."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway import CITY, RESIDENT_RESOURCES
from readiness import require


CLALIT = 'intake-kz-clalit-clinic-lease'
CLALIT_QUESTION = 'katzrin/health-services:old-clinic'
SOURCE = 'doc-db4876c9a4338c2cdb74'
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


def check_reader_browser(original, reader):
    from playwright.sync_api import sync_playwright

    route = '/progress-timeline/?' + urlencode({
        'municipality': CITY, 'view': 'records', 'scope': 'record:' + CLALIT,
        'record': CLALIT, 'event': 'record-' + CLALIT,
    })
    readings = {}
    with sync_playwright() as playwright:
        with playwright.chromium.launch(channel='chrome', timeout=15_000) as browser:
            for origin, label in ((original, 'original'), (reader, 'reader')):
                readings[label] = []
                for width, height in ((1280, 900), (390, 844)):
                    page = browser.new_page(viewport={'width': width, 'height': height})
                    page.set_default_timeout(12_000)
                    try:
                        res = page.goto(origin + route, wait_until='domcontentloaded')
                        require(res and res.ok, f'{label} did not load the Clalit decision')
                        frame = page.frame_locator('main > iframe')
                        record = frame.locator(f'#narrative-timeline-detail[data-episode-id="{CLALIT}"]')
                        record.wait_for(state='attached')
                        if label == 'reader':
                            title = frame.locator('.r-title')
                            title.wait_for()
                            require('כללית' in title.inner_text(), 'Reader displayed a different Clalit decision')
                        search = frame.locator('#ask-question')
                        search.wait_for(state='attached')
                        require(search.evaluate('el => el.ownerDocument.documentElement.scrollWidth') <= width + 2,
                                f'{label} has horizontal page overflow')
                        readings[label].append({'width': width, 'clalit_decision': 'passed'})
                    finally:
                        page.close()
    return readings


def verify(original, reader, manifest, *, browser=True):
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
        kind, body = fetch(origin, path, expected)
        require(kind == 'application/pdf' and sha256(body).hexdigest() == manifest['citations'][SOURCE],
                'The two interfaces must serve the same approved citation')
        for private in ('/admin', '/api/tags', '/context-api/archive', '/export', '/.git/config',
                        '/__resident_reader/progress-timeline/', '/context-api/intelligence'):
            reject(origin, private)

    for path in ('/reader.js', '/context-api/reader-source/' + SOURCE):
        reject(original, path)
    reject(reader, '/context-api/reader-source/doc-00000000000000000000')
    preview = '/context-api/reader-source/' + SOURCE
    kind, metadata = fetch(reader, preview, expected)
    require(kind == 'application/json' and json.loads(metadata)['kind'] == 'pdf', 'Reader preview metadata failed')
    kind, image = fetch(reader, preview + '?page=35', expected)
    require(kind == 'image/png' and image.startswith(b'\x89PNG\r\n\x1a\n'), 'Reader PDF preview failed')
    report = {'snapshot': expected, 'data_sha256': hashes, 'shared_suggestions': 'passed',
              'approved_citation': 'passed', 'restricted_routes': 'passed', 'reader_preview': 'passed'}
    if browser:
        report['browser'] = check_reader_browser(original, reader)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original')
    parser.add_argument('reader')
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.original.rstrip('/'), args.reader.rstrip('/'),
                            json.loads(args.manifest.read_bytes())), ensure_ascii=False, indent=2))
