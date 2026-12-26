"""Capture reviewed Katzrin content and compare it with a release's served data."""

import argparse
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen


CITY = 'municipality-katzrin'
TIMELINE = '/progress-timeline/reviewed.json'
REFERENCE_FILE = 'packing-parity.json'
MAP_POINT = {'x': 264818, 'y': 766695, 'layers': '17,18,43,330'}
CONTEXT_DECISIONS = ('intake-kz-district12-branding', 'intake-kz-tender-lighting-disqualification')
SOURCE_HASH = re.compile(r'[a-f0-9]{64}')
DOCUMENT_ID = re.compile(r'doc-[a-f0-9]{20}')
MAP_RETRY_DELAYS = (1, 3)
MAP_RETRY_STATUSES = {404, 429, 500, 502, 503, 504}
ADDITIONAL_SECTIONS = {'decision_topics', 'map_decision_places', 'map_decision_context',
                       'map_place_objects', 'map_site_context', 'map_symbol_overrides',
                       'map_drawing_groups', 'map_municipality_area'}


class MapBehaviorMismatch(RuntimeError):
    """An observed map inventory differs from the reviewed inventory."""


def fields(row, names):
    return {key: row[key] for key in names.split() if key in row}


def indexed(rows, names):
    return {row['id']: fields(row, names) for row in rows}


def approved_versions(reference, site, citations):
    """Check explicit publisher-version receipts against the actual citation register."""
    versions = reference.get('approved_citation_versions', {})
    if not versions:
        return {}
    publications = json.loads((site / 'publishers.json').read_bytes())
    targets = set()
    for old, version in versions.items():
        ident, new = version['document_id'], version['sha256']
        source = publications.get(ident, {})
        provenance = version['provenance']
        proof = ('review_receipt_sha256' if provenance.get('kind') == 'reviewed_public_summary'
                 else 'publisher_sha256')
        if (not SOURCE_HASH.fullmatch(old) or not SOURCE_HASH.fullmatch(new) or old == new
                or not DOCUMENT_ID.fullmatch(ident) or new in versions or new in targets
                or citations.get(ident) != new or source.get('sha256') != new
                or version['publisher_url'] not in source.get('urls', [])
                or source.get('source_version') != provenance
                or provenance.get('replaces_sha256') != old
                or not SOURCE_HASH.fullmatch(provenance.get(proof, ''))):
            raise RuntimeError(f'Invalid or unarchived approved publisher version for {old}')
        targets.add(new)
    return versions


def source_target(href, documents):
    """Identify a saved source through either the review or release viewer."""
    url = urlsplit(href)
    named = re.fullmatch(r'/context-api/corpus-source/(doc-[a-f0-9]{20})', url.path)
    if named and (not url.netloc or url.hostname in ('127.0.0.1', 'localhost')):
        return documents.get(named[1], named[1]), url.fragment
    digest = parse_qs(url.query).get('id', [''])[0]
    if (url.hostname in ('127.0.0.1', 'localhost') and url.path == '/source'
            and re.fullmatch(r'[a-f0-9]{64}', digest)):
        return 'doc-' + digest[:20], url.fragment
    return href


def source_entry(row, digests):
    digest = row.get('sha256') or row.get('sha')
    # An archived source may move to a new endpoint. Preserve its identity
    # and page locator. A link-only source has no file hash to compare.
    target = digests.get(digest, digest) or source_target(row.get('url') or row.get('href') or '', {})
    return {**fields(row, 'key title label publisher pages page'), 'target': target}


def saved_questions(timeline, digests):
    def reviewed_refs(refs):
        return [f'web:{digests.get(ref[4:], ref[4:])}' if ref.startswith('web:') else ref for ref in refs]

    answers = {}
    for row in timeline.get('questions', []):
        if row['city'] == CITY:
            parts = [
                {**fields(part, 'basis kind text reading table map_question service_link'),
                 'refs': reviewed_refs(part.get('refs', [])),
                 'sources': [source_entry(source, digests) for source in part.get('sources', [])],
                 'map_sources': [{key: value for key, value in source.items() if key != 'file'}
                                 for source in part.get('map_sources', [])]}
                for part in row['parts']
            ]
            answers[row['id']] = {**fields(row, 'title issue category answer records'),
                                  'citations': reviewed_refs(row.get('citations', [])), 'parts': parts}

    menu, order = {}, {}
    for row in timeline.get('menu_questions', []):
        if row['city'] != CITY or row['kind'] == 'dashboard-question':
            continue
        ident = row['audience'] + ' / ' + row['kind'] + ':' + row['id']
        detail = row['detail']
        menu[ident] = {**fields(row, 'title records relevance_year priority_order'),
                       'detail': fields(detail, 'answer parts record_note related_question summary '
                                               'limitation action cross_topic_story awaiting_source_review'),
                       'sources': [source_entry(source, digests) for source in detail.get('sources', [])]}
        order.setdefault(row['audience'], []).append(ident)
    return {'saved_answers': answers, 'question_menu_entries': menu, 'question_menu_order': order}


def snapshot(timeline, presentation, geography, *, source_versions=None):
    """Compare public fields by ID. Ignore machine paths and rewritten URLs."""
    versions = source_versions or {}
    digests = {row['sha256']: old for old, row in versions.items()}
    documents = {row['document_id']: 'doc-' + old[:20] for old, row in versions.items()}
    episodes = [row for row in presentation['episodes'] if row['municipality_id'] == CITY]
    decisions = indexed(episodes, 'date subject summary procedural_status is_protocol_decision decision_type decision_subject')
    hebrew = presentation['hebrew_presentation']['records']
    evidence = {row['id']: row for row in presentation['evidence']}
    for row in episodes:
        ident = row['id']
        decisions[ident]['display'] = fields(hebrew.get(ident, {}), 'subject summary')
        decisions[ident]['evidence'] = indexed((evidence[key] for key in row['evidence_ids']),
                                               'document_sha256 sha256 physical_pages')

        for item in decisions[ident]['evidence'].values():
            actual = item.get('document_sha256')
            original = digests.get(actual)
            if original:
                proof = versions[original]['provenance']
                if proof.get('kind') == 'publisher_page_render' and proof.get('publisher_sha256') == original:
                    item['document_sha256'] = original

    issues = indexed((row for row in timeline['issues'] if row['city'] == CITY), 'title seed latest history_stages status')
    events = {}
    for ident, row in timeline['events'].items():
        if row['issue'] in issues:
            digest = row['source']['sha']
            events[ident] = {**fields(row, 'issue record heading body display_date pages source_title'),
                             'source_sha256': digests.get(digest, digest)}
    timeline_links = {(row['issue'], row['src'], row['dst'], row['relation']): fields(row, 'reason label')
                      for row in timeline['links'] if row['issue'] in issues}
    context = {key: value for key, value in presentation['resident_decision_context'].items() if key in decisions}
    decision_links = {(key, row['other'], row['id']): fields(row, 'relation_label_he reason_he theme_he limit_he')
                      for key, value in context.items() for row in value['links']}
    context_documents = {
        key: [{**fields(row, 'title_he reason_he limit_he'),
               'references': [{**fields(ref, 'label pages'), 'target': source_target(ref.get('href', ''), documents)}
                              for ref in row.get('references', [])]}
              for row in value['context_documents']]
        for key, value in context.items() if value.get('context_documents')
    }
    stories = {row['id']: {'label': row['label'], 'events': [fields(e, 'id episode_id') for e in row['events']]}
               for row in presentation['topic_graph']['scenarios'] if row['municipality_id'] == CITY}
    atlas = geography['local_map']
    places = geography.get('decision_places', {})
    def role(row):
        visible = fields(row, 'object site_id name kind provider sha role fallback orientation_only '
                              'limit context_for map_url source_url')
        if 'role_links' in row:
            visible['role_links'] = [
                {**fields(link, 'label'), 'target': source_target(link['href'], documents)}
                for link in row['role_links']
            ]
        return visible

    place_roles = {
        ident: [role(row) for row in rows]
        for ident, rows in places.get('records', {}).items() if ident in decisions
    }
    place_keys = {row['object'] for rows in place_roles.values() for row in rows if row.get('object')}
    return {
        'decisions': decisions,
        'decision_topics': {row['episode_id']: fields(row, 'topic_ids primary_topic_id') for row in
                            presentation['topic_graph'].get('assignments', []) if row['episode_id'] in decisions},
        'decision_links': {' / '.join(key): value for key, value in decision_links.items()},
        'decision_context_documents': context_documents,
        'stories': stories,
        'timeline_issues': issues,
        'timeline_records': indexed((row for row in timeline['records'] if row['issue'] in issues),
                                    'issue milestone is_decision role'),
        'timeline_events': events,
        'timeline_links': {' / '.join(key): value for key, value in timeline_links.items()},
        'timeline_web_sources': {
            row['issue'] + ' / ' + digests.get(row['sha'], row['sha']): fields(row, 'title_he page text_he role_he')
            for row in timeline['web'] if row['issue'] in issues
        },
        'map_layers': atlas['labels'],
        'map_extra_layers': indexed(geography['extra_layers'], 'label_he aliases'),
        'map_objects': {key: fields(row, 'name layer geometry symbol')
                        for key, row in atlas['objects'].items()},
        'map_event_layers': atlas.get('event_layers', {}),
        'map_event_objects': {
            key: fields(row, 'name layer geometry symbol source url copy note_he date match_he clipped')
            for key, row in atlas['objects'].items() if row['layer'] in atlas.get('event_layers', {})
        },
        'map_event_links': atlas.get('site_links', {}),
        'map_event_notices': atlas.get('site_notices', {}),
        'map_event_matches': atlas.get('matched_sites', {}),
        'map_decision_places': place_roles,
        'map_decision_context': {
            ident: fields(row, 'title source review_state finding note unlocated_subject non_site_context uncertain_mentions')
            for ident, row in places.get('record_info', {}).items() if ident in decisions
        },
        'map_place_objects': {key: fields(row, 'id name name_he geometry kind provider source_sha map_symbol')
                              for key, row in places.get('objects', {}).items() if key in place_keys},
        'map_site_context': atlas.get('site_context_from', {}),
        'map_symbol_overrides': atlas.get('display_symbols', {}),
        'map_drawing_groups': atlas.get('drawing_groups', {}),
        'map_municipality_area': atlas.get('municipality_area', {}),
        'map_places_by_decision': atlas['record_sites'],
        'map_layers_by_decision': atlas['decisions'],
        'map_question_decisions': {row['id']: row.get('decisions', [])
                                   for kind in ('questions', 'renters') for row in geography[kind]},
        **saved_questions(timeline, digests),
    }


def lookup(path, origin, **params):
    query = urlencode({'research': 1, 'progress_preview': 1, 'municipality': CITY, **params})
    with urlopen(origin + path + '?' + query, timeout=20) as response:
        return json.load(response)


def check_resident_content(origin, manifest):
    # The editorial family has its own revision, independent of the historical
    # packing reference for extracted records.
    expected = manifest['files'].get('resident/content.json')
    if expected:
        with urlopen(origin + '/api/resident-content', timeout=20) as response:
            if (response.headers.get('X-Municipal-Edition') != manifest['snapshot']
                    or sha256(response.read()).hexdigest() != expected):
                raise RuntimeError('Served decision briefs differ from the pinned resident edition')


def served_content(origin, timeline=None, *, resident=False, source_versions=None):
    if timeline is None:
        timeline = lookup(TIMELINE, origin)
    presentation = '/api/presentation' if resident else '/municipalities/api/presentation'
    return snapshot(timeline, lookup(presentation, origin), lookup('/context-api/resident-geography', origin),
                    source_versions=source_versions)


CLICK_RESOLUTION, CLICK_LEVEL, CIRCLE_RADIUS = 3, 10, 650


def archive_request():
    return dict(MAP_POINT, resolution=CLICK_RESOLUTION, level=CLICK_LEVEL, radius=CIRCLE_RADIUS)


def markers(rows):
    return sorted(map(list, {(str(row['layerId']), row['name'], round(row['x']), round(row['y']))
                             for row in rows}))


def map_behavior(origin):
    """Exercise the same map requests before and after packaging."""
    point = lookup('/context-api/map-object', origin, **MAP_POINT, resolution=CLICK_RESOLUTION, level=CLICK_LEVEL)
    if point.get('limited'):
        raise MapBehaviorMismatch('Incomplete archive point coverage')
    circle = lookup('/context-api/map-circle-points', origin, **MAP_POINT, radius=CIRCLE_RADIUS)
    pending = circle['remaining_layers']
    points = list(circle['points'])

    def live_response(layers):
        request = {**MAP_POINT, 'layers': ','.join(layers)}
        return lookup('/context-api/map-circle-points', origin, **request, radius=CIRCLE_RADIUS, archive=1)

    def live_points(result, layers):
        # Marker equality alone cannot distinguish a verified empty layer
        # from a failed fetch, or a truncated response from a complete one.
        if (result.get('incomplete_layers', []) != []
                or not isinstance(result.get('complete_layers'), list)
                or sorted(result['complete_layers'], key=str) != sorted(layers)
                or not isinstance(result.get('points'), list)
                or any(not isinstance(row, dict) or str(row.get('layerId')) not in layers for row in result['points'])):
            raise MapBehaviorMismatch(f'Unverified live map coverage for {layers!r}, '
                                      f'completed {result.get("complete_layers")!r}')
        return result['points']

    required = MAP_POINT['layers'].split(',')
    if not isinstance(pending, list) or any(layer not in required for layer in pending):
        raise MapBehaviorMismatch('Invalid map continuation')
    # Exercise both paths even when one reports partial coverage. No
    # successful layer in either response can fill a gap in the other.
    followup = live_response(pending) if pending else None
    full = live_response(required)
    if pending:
        points.extend(live_points(followup, pending))
    archive = live_points(full, required)
    # Compare the final visible inventory, regardless of which request
    # supplied its points. Round positions to metres to ignore float noise.
    captures = [r['archive_capture'] for r in [point, followup, full] if r and 'archive_capture' in r]
    contexts = {}
    for record in CONTEXT_DECISIONS:
        context = lookup('/context-api/context', origin, section='municipalities', view='records',
                         record=record, event='record-'+record, scope='record:'+record)
        contexts[record] = {
            'flags': fields(context['decision_map'], 'administrative_scope reviewed_no_site office_as_reference'),
            'layers': context['preview_auto_layers'],
            'places': indexed(context['places'], 'name_he'),
        }
    return {**({'archive_capture': captures} if captures else {}),
            'point_matches': sorted([row['name'], row['layer']] for row in point['matches']),
            'circle_markers': markers(points), 'archive_circle_markers': markers(archive), 'contexts': contexts}


def differences(expected, actual):
    if expected.keys() != actual.keys():
        raise RuntimeError('Reviewed packing reference has missing or unexpected sections')
    changed = {}
    for section, before in expected.items():
        after = actual[section]
        delta = {'missing': sorted(before.keys() - after.keys()), 'extra': sorted(after.keys() - before.keys()),
                 'changed': sorted(key for key in before.keys() & after.keys() if before[key] != after[key])}
        if any(delta.values()):
            changed[section] = delta
    return changed


def summarize(changes):
    return json.dumps({section: {kind: {'count': len(ids), 'examples': ids[:4]}
                                 for kind, ids in delta.items() if ids}
                       for section, delta in changes.items()}, ensure_ascii=False, indent=2)


def content_differences(reference, actual):
    observed = fingerprints(actual)
    # Earlier approved editions can be staged for code-only updates. A
    # reference captured with the new fields compares every section.
    if not reference.keys() & ADDITIONAL_SECTIONS:
        observed = {name: value for name, value in observed.items() if name not in ADDITIONAL_SECTIONS}
    return differences(reference, observed)


TRANSPORT_REFERENCE = 'reader-transport.json'


def transport_reference(reference, reviewed, packaged):
    """Only extend the archive with stops independently served by the local Reader."""
    inventory = reviewed['transport_inventory']
    ids = inventory['ids']
    if not ids or len(ids) != len(set(ids)) or inventory != packaged['transport_inventory']:
        raise RuntimeError('Reader transport inventory mismatch')
    rows = {key: reviewed['objects'][key] for key in ids}
    if any(row['layer'] != 'transport' or row != packaged['objects'][key] for key, row in rows.items()):
        raise RuntimeError('Reader transport evidence mismatch')
    objects = {key: fields(row, 'name layer geometry symbol') for key, row in reviewed['objects'].items()}
    hashes = fingerprints({'map_objects': objects})['map_objects']
    base = reference['map_objects']
    if hashes.keys() != base.keys() | set(ids) or any(hashes[key] != value for key, value in base.items()):
        raise RuntimeError('Reader map differs from reviewed archive beyond transport additions')
    return {key: hashes[key] for key in ids if key not in base}


def served_reference(reference, resident):
    # Keep the original archive comparison intact for exports and preflight.
    if resident is None or not (resident / TRANSPORT_REFERENCE).exists():
        return reference
    additions = json.loads((resident / TRANSPORT_REFERENCE).read_bytes())
    if reference['map_objects'].keys() & additions.keys():
        raise RuntimeError('Transport additions cannot replace archive objects')
    return dict(reference, map_objects={**reference['map_objects'], **additions})


def content_check(reference, actual):
    changes = content_differences(reference, actual)
    if changes:
        raise RuntimeError('Packaged content differs from reviewed Katzrin:\n' + summarize(changes))


def behavior_check(reference, actual):
    # Index individual results so the failure names the exact missing marker
    # or point label, rather than dumping an entire map response to the log.
    def indexed_behavior(data):
        return {'contexts': data['contexts'], **{key: {json.dumps(row, ensure_ascii=False): True for row in data[key]}
                                                for key in ('point_matches', 'circle_markers', 'archive_circle_markers')
                                                if key in data}}

    changes = differences(indexed_behavior(reference), indexed_behavior(actual))
    if changes:
        raise MapBehaviorMismatch('Packaged GovMap behavior differs from the reviewed origin:\n' + summarize(changes))


def verify_map_behavior(origin, reference, *, capture=None):
    """Allow a transient lookup failure while requiring one complete matching sample."""
    delays = iter(MAP_RETRY_DELAYS)
    while True:
        try:
            sample = map_behavior(origin)
            notices = sample.get('archive_capture', [])
            for notice in notices:
                if (not capture or not capture.valid() or notice['captured'] != capture.at
                        or notice['digest'] != capture.digest or notice['source'] != capture.source or not notice['layers']
                        or not set(notice['layers']) <= set(capture.ids)):
                    raise MapBehaviorMismatch('Unverified archive fallback')
            behavior_check(reference, sample)
            return notices
        except (MapBehaviorMismatch, TimeoutError, URLError) as error:
            if isinstance(error, HTTPError) and error.code not in MAP_RETRY_STATUSES:
                raise
            delay = next(delays, None)
            if delay is None:
                raise
            if isinstance(error, HTTPError):
                reason = f'{urlsplit(error.url).path} returned HTTP {error.code}'
                error.close()
            else:
                reason = str(error).partition('\n')[0] or type(error).__name__
            logging.warning('Retrying the full GovMap check in %s seconds: %s', delay, reason)
            time.sleep(delay)


def reviewed_origin(origin):
    origin = origin.rstrip('/')
    parsed = urlsplit(origin)
    if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or parsed.username is not None or (
            parsed.path or parsed.query or parsed.fragment):
        raise RuntimeError('Capture the reference from the reviewed development loopback origin')
    return origin


def catalogue_ids(origin):
    identifiers = set()
    page = 1
    while True:
        response = lookup('/context-api/corpus', origin, page=page)
        identifiers.update(row['id'] for row in response['results'])
        if len(identifiers) > response['total'] or page > response['pages']:
            raise RuntimeError('The reviewed source catalogue changed during comparison')
        if page == response['pages']:
            if not identifiers or len(identifiers) != response['total']:
                raise RuntimeError('The reviewed source catalogue is empty or incomplete')
            return identifiers
        page += 1


def catalogue_check(expected, actual, *, approved_additions=()):
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected) - set(approved_additions))
    if missing or extra:
        raise RuntimeError(f'Source catalog differs from the reviewed edition: missing={missing}, extra={extra}')


def capture(origin):
    origin = reviewed_origin(origin)
    return {'content': fingerprints(served_content(origin)), 'map_behavior': map_behavior(origin)}


def fingerprints(content):
    # Release manifests need stable identities and checksums. The reference
    # need not carry the original development text.
    return {section: {key: sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                             separators=(',', ':')).encode()).hexdigest()
                      for key, value in rows.items()}
            for section, rows in content.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('origin', help='Reviewed development origin, for example http://127.0.0.1:8769')
    parser.add_argument('output', type=Path, help='New packing-parity.json reference')
    args = parser.parse_args()
    reference = capture(args.origin)
    with args.output.open('x') as stream:
        json.dump(reference, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write('\n')
    print(f'{args.output.resolve()} SHA-256 {sha256(args.output.read_bytes()).hexdigest()}')
