"""Check saved question data and browser regressions before admitting traffic."""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import platform
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen
from zipfile import ZipFile


TIMELINE = '/progress-timeline/reviewed.json'
CITY = 'municipality-katzrin'
ANSWER_KINDS = {'comparison-question', 'service-question'}
AUDIT_SHA = 'cca186600e815c9b8205ee8d13d6553b025503b4d322ff21614084b01cb26571'


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def source_hash(source):
    return source.get('sha256') or source.get('sha')


def question_data(data):
    """Validate references, returning the hashes required by available cards."""
    questions = {(row['city'], row['id']): row for row in data['questions']}
    menu = {(row['city'], row['kind'], row['id']): row for row in data['menu_questions']}
    records = {row['id'] for row in data['records']}
    citations = dict(data['events'])
    citations.update({'web:' + row['sha']: row for row in data['web']})
    require(questions and menu, 'Saved question data is empty')
    require(len(questions) == len(data['questions']) and len(menu) == len(data['menu_questions']),
            'Saved question data contains duplicate IDs')
    errors, required_sources = [], set()

    def check(condition, key, reason):
        if not condition:
            errors.append(f'{key[-1]}: {reason}')

    for key, row in questions.items():
        parts = row['parts']
        check(parts and all(part.get('text', '').strip() for part in parts), key, 'answer text is missing')
        refs = set(row['citations']) | {ref for part in parts for ref in part['refs']}
        for ref in sorted(refs):
            check(ref in citations, key, f'cited timeline or web entry {ref} is missing')
            if ref in data['events']:
                hashed = source_hash(data['events'][ref]['source'])
                check(hashed, key, f'cited timeline entry {ref} has no source hash')
                if hashed:
                    required_sources.add(hashed)
        for record in row['records']:
            check(record in records, key, f'related record {record} is missing')

    unavailable = 0
    for key, row in menu.items():
        city, kind, ident = key
        detail = row['detail']
        if kind == 'question':
            if detail.get('awaiting_source_review') is True:
                check((city, ident) not in questions, key, 'unavailable menu entry exposes a saved answer')
                unavailable += 1
            else:
                check((city, ident) in questions, key, 'menu entry has no saved answer')
        if kind not in ANSWER_KINDS:
            continue
        if detail.get('awaiting_source_review') is True:
            unavailable += 1
            continue
        check(detail.get('answer', '').strip(), key, 'answer text is missing')
        check(detail.get('sources'), key, 'answer has no sources')
        for source in detail.get('sources', []):
            hashed = source_hash(source)
            check(hashed or source.get('url'), key, 'source has no hash or publisher URL')
            if hashed:
                required_sources.add(hashed)
        links = list(detail.get('parts', []))
        if detail.get('related_question'):
            links.append(detail['related_question'])
        for link_kind, target in links:
            match = menu.get((city, link_kind, target))
            check(match and not match['detail'].get('awaiting_source_review') and
                  (link_kind != 'question' or (city, target) in questions),
                  key, f'linked answer {target} is unavailable')
        for record in row['records']:
            check(record in records, key, f'related record {record} is missing')

    if errors:
        raise RuntimeError(f'Saved question checks failed ({len(errors)}):\n' + '\n'.join(errors))
    return required_sources, {'saved_questions': len(questions), 'menu_entries': len(menu),
                              'awaiting_source_review': unavailable}


def resident_sources(archive_path, citations, required_sources):
    """Check the packaged source bytes and the same IDs the gateway admits."""
    by_hash = {digest: ident for ident, digest in citations.items()}
    with ZipFile(archive_path) as archive:
        members = set(archive.namelist())
        for digest in sorted(required_sources):
            ident = by_hash.get(digest)
            matches = [name for name in (f'{ident}.pdf', f'{ident}.html') if name in members]
            require(ident and len(matches) == 1, f'Required question source {digest} is missing from the release archive')
            with archive.open(matches[0]) as original:
                require(file_digest(original, 'sha256').hexdigest() == digest,
                        f'Required question source {ident} differs from its registered hash')


def open_card(page, origin, kind, ident):
    url = origin + '/progress-timeline/?' + urlencode({'municipality': CITY})
    response = page.goto(url + '#' + urlencode({kind: ident}), wait_until='domcontentloaded')
    require(response and response.ok, f'Cannot open the timeline for {ident}')
    frame = page.frame_locator('main > iframe')
    card = frame.locator('#pt-dialog[open]')
    card.wait_for()
    return frame, card


def permit_audit_card(page, origin, data, resident):
    frame, card = open_card(page, origin, 'comparison-question', 'katzrin/permits-tracking')
    require('להשוות זמני טיפול' in card.locator('.pt-main-answer').inner_text(),
            'The permit audit card lost its reviewed answer')
    context = card.get_by_role('link', name='אישור דוחות הביקורת לשנים 2023 ו־2024')
    context.wait_for()
    require('intake-kz-audit-reports-2023-24' in context.get_attribute('href'), 'Wrong related decision')
    card.locator('a.pt-topic').filter(has_text='מה מצאה הביקורת').wait_for()
    card.get_by_role('link', name='האם ההצבעה על דוחות הביקורת מלמדת שהליקויים כבר תוקנו?').wait_for()
    if resident:
        doc = data['source_copies'][AUDIT_SHA]
        path = f'/context-api/corpus-source/{doc}'
        frame.locator(f'.pt-question-sources a[href*="{path}"]').first.wait_for()
        source = page.request.get(origin + path)
        require(source.ok and sha256(source.body()).hexdigest() == AUDIT_SHA, 'The permit audit PDF cannot be opened')
    else:
        query = urlencode({'sha': AUDIT_SHA, 'page': 3})
        source = page.request.get(origin + '/question-source-page?' + query)
        require(source.ok and source.body().startswith(b'\x89PNG\r\n\x1a\n'),
                'The permit audit source page cannot be opened')
    card.get_by_role('link', name='מה ידוע על העיכובים בהיתרי בנייה, והאם המספרים הם זמן ההמתנה שלי?').click()
    card.get_by_text('המבקרת תיארה מחסור בבודקים', exact=False).wait_for()


def unavailable_question_card(page, origin, data, resident):
    plain = next((row for row in data['menu_questions'] if row['city'] == CITY and row['kind'] == 'question'
                  and row['detail'].get('awaiting_source_review')), None)
    if plain:
        _, card = open_card(page, origin, plain['kind'], plain['id'])
        card.get_by_text('התשובה עדיין אינה זמינה', exact=False).wait_for()
    row = next((row for row in data['menu_questions'] if row['city'] == CITY and row['kind'] in ANSWER_KINDS
                and row['detail'].get('awaiting_source_review')), None)
    if row is None:
        # An edition with every source present still exercises the empty state
        # using a browser-only response. The served edition stays untouched.
        row = next(row for row in data['menu_questions'] if row['city'] == CITY
                   and row['id'] == 'katzrin/permits-tracking' and row['kind'] == 'comparison-question')
        fixture = {**data, 'menu_questions': [
            {**entry, 'detail': {'awaiting_source_review': True}} if entry is row else entry
            for entry in data['menu_questions']]}
        page.route(origin + TIMELINE, lambda route: route.fulfill(json=fixture))
        page.goto('about:blank')
    try:
        _, card = open_card(page, origin, row['kind'], row['id'])
        card.get_by_text('התשובה עדיין אינה זמינה', exact=False).wait_for()
    finally:
        if not row['detail'].get('awaiting_source_review'):
            page.unroute(origin + TIMELINE)


def rag_timeout_and_retry(page, origin, data, resident):
    page.goto(origin + '/progress-timeline/', wait_until='domcontentloaded')
    frame = page.frame_locator('main > iframe')
    frame.locator('#municipal-menu-matches').wait_for(state='attached')
    query = frame.locator('#ask-question')
    dropdown = frame.locator('#municipal-search-dropdown')
    ask_url = origin + '/context-api/ask'
    suggestions_url = origin + '/context-api/search-suggestions'
    hit = {'title': 'Timeout test source', 'kind': 'document', 'status': 'page_text',
           'href': '/progress-timeline/', 'body': 'Timeout test passage'}
    asks = []

    def answer(route):
        asks.append(route)
        if len(asks) > 1:
            route.fulfill(json={'status': 'answered', 'results': [hit], 'warnings': [],
                                 'statements': [{'text': 'Retry succeeded', 'quote': hit['body'], 'reference': 1}]})

    page.route(ask_url, answer)
    page.route(suggestions_url, lambda route: route.fulfill(json={'results': [hit]}))
    try:
        query.fill('כמה תושבים חיים בקצרין')
        dropdown.get_by_role('option', name='Timeout test source').wait_for()
        page.clock.install()
        with page.expect_request(ask_url):
            query.press('Enter')
        with page.expect_event('requestfailed', predicate=lambda req: req.url == ask_url):
            page.clock.fast_forward(15001)
        asks[0].fulfill(json={'status': 'answered', 'results': [hit], 'warnings': [],
                              'statements': [{'text': 'Late answer', 'quote': hit['body'], 'reference': 1}]})
        frame.locator('#municipal-search-dropdown[data-search-state="timed_out"]').wait_for()
        require(dropdown.locator('#municipal-search-links').get_attribute('aria-busy') == 'false',
                'Timed-out search still appears busy')
        require(not dropdown.get_by_text('Late answer', exact=True).count(), 'Timed-out answer replaced the results')
        dropdown.get_by_role('option', name='Timeout test source').wait_for()
        query.press('Enter')
        dropdown.get_by_text('Retry succeeded', exact=True).wait_for()
        require(len(asks) == 2, 'Each search attempt must send one answer request')
    finally:
        page.unroute(ask_url)
        page.unroute(suggestions_url)


# Add a case here when fixing a new release regression. Each case also runs on
# the real origin before the public gateway opens.
BROWSER_CASES = (permit_audit_card, unavailable_question_card, rag_timeout_and_retry)


def browser_checks(origin, data, resident):
    from playwright.sync_api import sync_playwright

    passed = []
    with sync_playwright() as playwright:
        # The Mac service has access to the system Chrome installation. GPU
        # staging uses Playwright's pinned headless Chromium build.
        options = {'channel': 'chrome'} if platform.system() == 'Darwin' else {}
        browser = playwright.chromium.launch(timeout=15000, **options)
        try:
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(origin + '/') else route.abort())
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            for case in BROWSER_CASES:
                try:
                    case(page, origin, data, resident)
                    require(not errors, f'Browser error: {errors[0]}' if errors else '')
                except Exception as error:
                    raise RuntimeError(f'Readiness browser check {case.__name__} failed: {error}') from error
                passed.append(case.__name__)
        finally:
            browser.close()
    return passed


def run(origin, *, resident_dir=None, manifest=None):
    origin = origin.rstrip('/')
    parsed = urlsplit(origin)
    require(parsed.scheme == 'http' and parsed.hostname == '127.0.0.1', 'Readiness checks require the loopback origin')
    with urlopen(origin + TIMELINE, timeout=15) as response:
        body = response.read()
    digest = sha256(body).hexdigest()
    if manifest is not None:
        require(digest == manifest['files']['resident/timeline.json'], 'Served question data differs from the release manifest')
    data = json.loads(body)
    required_sources, report = question_data(data)
    if resident_dir is not None:
        resident_sources(resident_dir / 'official-sources.zip', manifest['citations'], required_sources)
    report['browser_checks'] = browser_checks(origin, data, resident_dir is not None)
    report['timeline_sha256'] = digest
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('origin')
    parser.add_argument('--package', type=Path, help='Mac resident release directory')
    args = parser.parse_args()
    if args.package:
        resident = args.package / 'site/resident'
        manifest = json.loads((args.package / 'release.json').read_bytes())
        print(json.dumps(run(args.origin, resident_dir=resident, manifest=manifest), indent=2))
    else:
        print(json.dumps(run(args.origin), indent=2))
