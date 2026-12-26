"""Check saved question data and browser regressions before admitting traffic."""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import platform
import sys
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen
from zipfile import ZipFile

import packing_parity


TIMELINE = '/progress-timeline/reviewed.json'
CITY = 'municipality-katzrin'
ANSWER_KINDS = {'comparison-question', 'service-question'}
AUDIT_SHA = 'cca186600e815c9b8205ee8d13d6553b025503b4d322ff21614084b01cb26571'
DISTRICT_BRANDING = 'intake-kz-district12-branding'
CARDBOARD_OFFER = 'intake-kz-cardboard-paper-offer'
QUESTION_MENUS = {'resident': '#pt-resident-questions', 'decision': '#pt-council-questions'}


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def source_hash(source):
    return source.get('sha256') or source.get('sha')


def question_coverage(data):
    """Project the reviewed catalogue before the release filters its evidence."""
    menus = {audience: {} for audience in QUESTION_MENUS}
    unavailable = {audience: [] for audience in QUESTION_MENUS}
    for row in data['menu_questions']:
        # Live dashboard entries have their own catalogue. This compares saved
        # timeline questions, which both editions receive from reviewed.json.
        if row['city'] == CITY and row['kind'] != 'dashboard-question':
            key = f"{row['kind']}:{row['id']}"
            menus[row['audience']][key] = row['title']
            if row.get('detail', {}).get('awaiting_source_review') is True:
                unavailable[row['audience']].append(key)
    linked = {}
    for row in data['questions']:
        if row['city'] == CITY:
            for record in row['records']:
                linked.setdefault(record, {})[row['id']] = row['title']
    return {'menus': menus, 'unavailable': unavailable, 'linked_answers': linked}


def coverage_differences(reference, deployed, published_records):
    def difference(expected, actual):
        return {
            'missing': sorted(expected.keys() - actual.keys()),
            'extra': sorted(actual.keys() - expected.keys()),
            'changed_titles': sorted(key for key in expected.keys() & actual.keys() if expected[key] != actual[key]),
        }

    menus = {}
    for audience in QUESTION_MENUS:
        expected, actual = reference['menus'][audience], deployed['menus'][audience]
        changes = menus[audience] = difference(expected, actual)
        changed = set(reference['unavailable'][audience]) ^ set(deployed['unavailable'][audience])
        changes['changed_availability'] = sorted(changed & expected.keys() & actual.keys())
    # Editions may have different decision inventories. Each decision the
    # candidate actually publishes must keep its reviewed linked answers.
    decisions = {}
    for record in sorted(published_records):
        result = difference(reference['linked_answers'].get(record, {}), deployed['linked_answers'].get(record, {}))
        if any(result.values()):
            decisions[record] = result
    return {'menus': menus, 'decisions': decisions}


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
            elif ref in citations:
                required_sources.add(citations[ref]['sha'])
        for part in parts:
            for source in part.get('sources', []):
                hashed = source_hash(source)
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
            matches = [name for name in (f'{ident}.{ext}' for ext in ('pdf', 'html', 'xml', 'xlsx', 'json',
                                                                    'txt', 'jpg', 'png'))
                       if name in members]
            require(ident and len(matches) == 1, f'Required question source {digest} is missing from the release archive')
            with archive.open(matches[0]) as original:
                require(file_digest(original, 'sha256').hexdigest() == digest,
                        f'Required question source {ident} differs from its registered hash')


def resident_citation_routes(data, citations):
    """The links used by the browser must address the same exact archives."""
    routes = data.get('source_copies', {})
    require(bool(routes) and all(citations.get(ident) == digest for digest, ident in routes.items())
            and set(routes.values()) == citations.keys(),
            'Saved citation links differ from the approved source archive')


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


def decision_frame(page, origin, decision):
    query = urlencode({'research': 1, 'municipality': CITY, 'view': 'records', 'record': decision,
                       'scope': 'record:' + decision, 'event': 'record-' + decision})
    page.goto(f'{origin}/progress-timeline/?{query}#' + urlencode({'selected-view': decision}),
              wait_until='domcontentloaded')
    frame = page.frame_locator('main > iframe')
    frame.locator('#municipal-menu-matches').wait_for(state='attached')
    return frame


def decision_question_links(frame, decision, coverage):
    expected = coverage['linked_answers'].get(decision, {})
    require(expected, f'The reviewed decision {decision} has no published questions of interest')
    guide = frame.locator('#pt-record-guidance')
    guide.wait_for()
    guide.locator('summary').click()
    links = guide.get_by_role('link').evaluate_all('links => links.map(link => [link.href, link.textContent])')
    actual = {parse_qs(urlsplit(href).fragment).get('question', [''])[0]: title for href, title in links}
    require(actual == expected, f'The decision {decision} does not show its saved questions of interest')
    guide.get_by_role('link').first.click()
    frame.locator('#pt-dialog[open] .qaContent p').first.wait_for()


def decision_guidance_and_question_menus(page, origin, data, resident):
    coverage = question_coverage(data)
    frame = decision_frame(page, origin, DISTRICT_BRANDING)
    for audience, selector in QUESTION_MENUS.items():
        links = frame.locator(f'{selector} [data-menu-id]:not([data-menu-kind="dashboard-question"])')
        actual = links.evaluate_all('links => Object.fromEntries(links.map(link => '
                                    '[link.dataset.menuKind + ":" + link.dataset.menuId, link.textContent]))')
        require(actual == coverage['menus'][audience], f'The rendered {audience} menu differs from its saved catalogue')
    decision_question_links(frame, DISTRICT_BRANDING, coverage)


def cardboard_offer_questions(page, origin, data, resident):
    frame = decision_frame(page, origin, CARDBOARD_OFFER)
    decision_question_links(frame, CARDBOARD_OFFER, question_coverage(data))


def standalone_resident_answer(page, origin, data, resident):
    # Select a reviewed standalone answer so this check follows catalogue edits.
    standalone = [q for q in data['questions'] if q['city'] == CITY and q.get('issue') is None
                  and not q['records'] and any(source_hash(s) for part in q['parts'] for s in part.get('sources', []))]
    require(standalone, 'No reviewed standalone resident answer is available')
    row = standalone[0]
    frame, card = open_card(page, origin, 'question', row['id'])
    card.locator('.qaContent p').first.wait_for()
    require(card.locator('.qaContent').inner_text().strip(), 'The standalone question has no visible answer')
    if resident:
        copied = data['source_copies']
        digest = next(source_hash(s) for part in row['parts'] for s in part.get('sources', [])
                      if source_hash(s) in copied)
        path = '/context-api/corpus-source/' + copied[digest]
        frame.locator(f'.pt-question-sources a[href*="{path}"]').first.wait_for()
        citation = page.request.get(origin + path, timeout=25000)
        require(citation.ok and sha256(citation.body()).hexdigest() == digest,
                'The standalone question citation cannot be opened')


# Add a case here when fixing a new release regression. Each case also runs on
# the real origin before the public gateway opens.
BROWSER_CASES = (permit_audit_card, unavailable_question_card, decision_guidance_and_question_menus,
                 cardboard_offer_questions, standalone_resident_answer, rag_timeout_and_retry)


def browser_checks(origin, data, resident, *, offline=False):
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
            if resident:
                govmap_parity(page, origin, offline=offline)
                passed.append('district_local_map' if offline else govmap_parity.__name__)
        finally:
            browser.close()
    return passed


# The SDK and its imagery use separate origins. Keep the rest of the
# browser check offline, including arbitrary requests to the tile host.
BASEMAPS = 'https://basemaps.govmap.gov.il/'
BACKGROUNDS = ('/backgroundMaps/streets_and_buildings_9_2026/', '/tms/orto2025me_update/')


def district_tile(request, origin):
    if request.method != 'GET' or not request.url.startswith(BASEMAPS):
        return None
    url = urlsplit(request.url)
    if not url.path.startswith(BACKGROUNDS):
        return None
    if request.resource_type == 'image' and request.frame.url.startswith('https://www.govmap.gov.il/'):
        return int(url.path.startswith(BACKGROUNDS[1]))
    if (request.resource_type == 'fetch' and not url.query
            and request.frame.url.split('?')[0] == origin + '/govmap-focus.html'
            and not {'authorization', 'cookie'}.intersection(request.headers)):
        return 'probe'
    return None


def govmap_parity(page, origin, *, offline=False):
    origin_parts = urlsplit(origin)
    images = set()

    def route_tile(route):
        if district_tile(route.request, origin) is not None:
            route.continue_()
        else:
            route.abort()

    def finished(request):
        background = district_tile(request, origin)
        if background in (0, 1):
            response = request.response()
            if response and response.ok and response.headers.get('content-type', '').startswith('image/'):
                images.add((request.frame, background))

    page.on('requestfinished', finished)
    if not offline:
        page.route(BASEMAPS + '**', route_tile)
        page.route('https://www.govmap.gov.il/**', lambda route: route.continue_())
    query = urlencode({'municipality': CITY, 'view': 'records', 'record': DISTRICT_BRANDING,
                       'scope': 'record:' + DISTRICT_BRANDING})
    try:
        page.goto(origin + '/progress-timeline/?' + query, wait_until='domcontentloaded')
        end = monotonic() + 25
        view = None
        returned = False
        while monotonic() < end:
            for frame in page.frames:
                url = urlsplit(frame.url)
                if url.netloc == origin_parts.netloc and url.path == '/govmap-focus.html':
                    view = frame.evaluate("""() => {
                        const m = window.municipalMapState;
                        return m && {status: m.status, provider: m.provider, background: m.background,
                                     drawn: !!m.geometries?.length, health: m.backgroundHealth};
                    }""")
                    if (view and view['status'] == 'rendered' and view['provider'] == 'local'
                            and view['drawn'] and not returned):
                        if offline:
                            frame.locator('.ol-viewport canvas').first.wait_for()
                            return
                        # One explicit Return on this decision. A local canvas
                        # never earns credit for a native background.
                        back = page.frame_locator('main > iframe').locator('.protocolSwitch')
                        require('חזרה ל־GovMap' in str(back.inner_text()), 'Missing District 12 Return')
                        print('District 12 rendered locally. Checking one Return to GovMap.', file=sys.stderr, flush=True)
                        images.clear()
                        back.click()
                        returned = True
                        continue
                    if (not offline and view and view['status'] == 'rendered' and view['provider'] == 'govmap'
                            and view['drawn'] and view.get('health') == 'reachable'
                            and any((child, view['background']) in images for child in frame.child_frames)):
                        return
            page.wait_for_timeout(350)
        if offline:
            raise RuntimeError(f'District 12 local map did not render. View {view}')
        raise RuntimeError(f'District 12 did not render in GovMap. View {view}, native backgrounds {len(images)}')
    finally:
        page.remove_listener('requestfinished', finished)
        if not offline:
            page.unroute(BASEMAPS + '**', route_tile)
            page.unroute('https://www.govmap.gov.il/**')


def run(origin, *, resident_dir=None, manifest=None, reference=None, packing_reference=None,
        archive_peer=None, offline=False):
    origin = origin.rstrip('/')
    parsed = urlsplit(origin)
    require(parsed.scheme == 'http' and parsed.hostname == '127.0.0.1', 'Readiness checks require the loopback origin')
    with urlopen(origin + TIMELINE, timeout=15) as response:
        body = response.read()
    digest = sha256(body).hexdigest()
    if manifest is not None:
        require(digest == manifest['files']['resident/timeline.json'], 'Served question data differs from the release manifest')
        packing_parity.check_resident_content(origin, manifest)
    data = json.loads(body)
    parity = None
    versions = {}
    if resident_dir is not None:
        packing_reference = resident_dir / packing_parity.REFERENCE_FILE
    if packing_reference is not None:
        require(packing_reference.is_file(), 'The release is missing the reviewed packing reference')
        parity_bytes = packing_reference.read_bytes()
        parity_digest = sha256(parity_bytes).hexdigest()
        if resident_dir is not None:
            expected = manifest['files'].get('resident/' + packing_parity.REFERENCE_FILE)
            require(parity_digest == expected, 'The reviewed parity reference differs from the release manifest')
        parity = json.loads(parity_bytes)
        if resident_dir is not None and parity.get('approved_citation_versions'):
            versions = packing_parity.approved_versions(parity, resident_dir, manifest['citations'])
        reviewed = packing_parity.served_reference(parity['content'], resident_dir)
        packing_parity.content_check(reviewed,
                                     packing_parity.served_content(origin, data, resident=resident_dir is not None,
                                                                  source_versions=versions))
        capture = None
        if resident_dir is not None and 'archive-pages.json' in manifest['files']:
            from archive_capture import load
            capture = load(resident_dir.parent, archive_peer)
        notices = packing_parity.verify_map_behavior(origin, parity['map_behavior'], capture=capture)
        if resident_dir is not None:
            require(parity['map_behavior'].get('archive_circle_markers'),
                    'The reviewed GovMap archive circle reference is incomplete')

    if resident_dir is not None:
        from reader_relationships import check_questions, check_topics
        presentation = json.loads((resident_dir/'presentation.json').read_bytes())
        geography = json.loads((resident_dir/'geography.json').read_bytes())
        check_topics(presentation['topic_graph'], {r['id']:r['municipality_id'] for r in presentation['episodes']})
        check_questions(data, geography, presentation)
        source = resident_dir / 'question-coverage.json'
        require(source.is_file(), 'The resident release is missing the independent question coverage reference')
        reference_bytes = source.read_bytes()
        require(sha256(reference_bytes).hexdigest() == manifest['files'].get('resident/question-coverage.json'),
                'The question coverage reference differs from the release manifest')
        reference = json.loads(reference_bytes)
        verify_public_sources(origin, parity, manifest['citations'], versions)
    required_sources, report = question_data(data)
    if parity is not None:
        report['packing_parity_sha256'] = parity_digest
        if notices:
            report['archive_capture'] = notices
    if resident_dir is not None:
        report['resident_parity'] = 'matches_reviewed_edition'
    if reference is not None:
        differences = coverage_differences(reference, question_coverage(data), {row['id'] for row in data['records']})
        require(not differences['decisions'] and not any(any(change.values()) for change in differences['menus'].values()),
                'Released question coverage differs from the reviewed catalogue:\n' + json.dumps(differences, indent=2))
        report['question_coverage'] = 'matches_reviewed_catalogue'
    if resident_dir is not None:
        resident_citation_routes(data, manifest['citations'])
        resident_sources(resident_dir / 'official-sources.zip', manifest['citations'], required_sources)
    report['browser_checks'] = browser_checks(origin, data, resident_dir is not None, offline=offline)
    report['timeline_sha256'] = digest
    return report


def verify_public_sources(origin, parity, citations, versions=None):
    packing_parity.catalogue_check(parity['catalog_ids'], citations,
                                  approved_additions=parity['approved_additional_catalog_ids'])
    if packing_parity.catalogue_ids(origin) != citations.keys():
        raise RuntimeError('The served source catalogue differs from the release manifest')
    by_hash = {digest: ident for ident, digest in citations.items()}
    require(parity['sample_pdf_sha256'], 'The source parity reference has no sampled PDFs')
    required_hashes = {(versions or {}).get(old, {}).get('sha256', old) for old in parity['required_source_sha256']}
    required_hashes.update(parity['sample_pdf_sha256'])
    missing_hashes = sorted(required_hashes - by_hash.keys())
    require(not missing_hashes, f'Reviewed source copies are missing: {missing_hashes}')
    verified = {}
    for digest in parity['sample_pdf_sha256']:
        path = '/context-api/corpus-source/' + by_hash[digest]
        with urlopen(origin + path, timeout=15) as response:
            require(response.headers.get_content_type() == 'application/pdf' and
                    file_digest(response, 'sha256').hexdigest() == digest,
                    f'The served PDF does not match the reviewed source {digest}')
            verified[digest] = by_hash[digest]
    for version in (versions or {}).values():
        digest = version['sha256']
        if digest in verified:
            continue
        ident = version['document_id']
        path = '/context-api/corpus-source/' + ident
        with urlopen(origin + path, timeout=15) as response:
            require(file_digest(response, 'sha256').hexdigest() == digest,
                    f'The served publisher version does not match its approved fingerprint {ident}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('origin')
    parser.add_argument('--package', type=Path, help='Mac resident release directory')
    parser.add_argument('--reference', type=Path, help='Reviewed timeline to compare with a CUDA or development origin')
    parser.add_argument('--packing-reference', type=Path, help='Packing reference captured from the reviewed origin')
    args = parser.parse_args()
    if args.package:
        resident = args.package / 'site/resident'
        manifest = json.loads((args.package / 'release.json').read_bytes())
        print(json.dumps(run(args.origin, resident_dir=resident, manifest=manifest), indent=2))
    else:
        reference = question_coverage(json.loads(args.reference.read_bytes())) if args.reference else None
        print(json.dumps(run(args.origin, reference=reference, packing_reference=args.packing_reference), indent=2))
