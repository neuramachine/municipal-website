"""Capture reviewed Katzrin content and compare it with a release's served data."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen


CITY = 'municipality-katzrin'
TIMELINE = '/progress-timeline/reviewed.json'
REFERENCE_FILE = 'packing-parity.json'
MAP_POINT = {'x': 264818, 'y': 766695, 'layers': '17,18,43,330'}
CONTEXT_DECISIONS = ('intake-kz-district12-branding', 'intake-kz-tender-lighting-disqualification')


def fields(row, names):
    return {key: row[key] for key in names.split() if key in row}


def indexed(rows, names):
    return {row['id']: fields(row, names) for row in rows}


def snapshot(timeline, presentation, geography):
    """Compare public fields by ID. Ignore machine paths and rewritten URLs."""
    episodes = [row for row in presentation['episodes'] if row['municipality_id'] == CITY]
    decisions = indexed(episodes, 'date subject summary procedural_status is_protocol_decision decision_type decision_subject')
    hebrew = presentation['hebrew_presentation']['records']
    evidence = {row['id']: row for row in presentation['evidence']}
    for row in episodes:
        ident = row['id']
        decisions[ident]['display'] = fields(hebrew.get(ident, {}), 'subject summary')
        decisions[ident]['evidence'] = indexed((evidence[key] for key in row['evidence_ids']),
                                               'document_sha256 sha256 physical_pages')

    issues = indexed((row for row in timeline['issues'] if row['city'] == CITY), 'title seed latest history_stages status')
    events = {}
    for ident, row in timeline['events'].items():
        if row['issue'] in issues:
            events[ident] = {**fields(row, 'issue record heading body display_date pages source_title'),
                             'source_sha256': row['source']['sha']}
    timeline_links = {(row['issue'], row['src'], row['dst'], row['relation']): fields(row, 'reason label')
                      for row in timeline['links'] if row['issue'] in issues}
    context = {key: value for key, value in presentation['resident_decision_context'].items() if key in decisions}
    decision_links = {(key, row['other'], row['id']): fields(row, 'relation_label_he reason_he theme_he limit_he')
                      for key, value in context.items() for row in value['links']}
    context_documents = {
        key: [{**fields(row, 'title_he reason_he limit_he'),
               'references': [fields(ref, 'label pages') for ref in row.get('references', [])]}
              for row in value['context_documents']]
        for key, value in context.items() if value.get('context_documents')
    }
    stories = {row['id']: {'label': row['label'], 'events': [fields(e, 'id episode_id') for e in row['events']]}
               for row in presentation['topic_graph']['scenarios'] if row['municipality_id'] == CITY}
    atlas = geography['local_map']
    return {
        'decisions': decisions,
        'decision_links': {' / '.join(key): value for key, value in decision_links.items()},
        'decision_context_documents': context_documents,
        'stories': stories,
        'timeline_issues': issues,
        'timeline_records': indexed((row for row in timeline['records'] if row['issue'] in issues),
                                    'issue milestone is_decision role'),
        'timeline_events': events,
        'timeline_links': {' / '.join(key): value for key, value in timeline_links.items()},
        'timeline_web_sources': {row['issue'] + ' / ' + row['sha']: fields(row, 'title_he page text_he role_he')
                                 for row in timeline['web'] if row['issue'] in issues},
        'map_layers': atlas['labels'],
        'map_extra_layers': indexed(geography['extra_layers'], 'label_he aliases'),
        'map_objects': {key: fields(row, 'name layer geometry symbol') for key, row in atlas['objects'].items()},
        'map_places_by_decision': atlas['record_sites'],
        'map_layers_by_decision': atlas['decisions'],
        'map_question_decisions': {row['id']: row.get('decisions', [])
                                   for kind in ('questions', 'renters') for row in geography[kind]},
    }


def lookup(path, origin, **params):
    query = urlencode({'research': 1, 'progress_preview': 1, 'municipality': CITY, **params})
    with urlopen(origin + path + '?' + query, timeout=20) as response:
        return json.load(response)


def served_content(origin, timeline=None, *, resident=False):
    if timeline is None:
        timeline = lookup(TIMELINE, origin)
    presentation = '/api/presentation' if resident else '/municipalities/api/presentation'
    return snapshot(timeline, lookup(presentation, origin), lookup('/context-api/resident-geography', origin))


def map_behavior(origin):
    """Exercise the same map requests before and after packaging."""
    point = lookup('/context-api/map-object', origin, **MAP_POINT, resolution=3, level=10)
    circle = lookup('/context-api/map-circle-points', origin, **MAP_POINT, radius=650)
    pending = circle['remaining_layers']
    points = list(circle['points'])
    if pending:
        followup = {**MAP_POINT, 'layers': ','.join(pending)}
        points.extend(lookup('/context-api/map-circle-points', origin, **followup, radius=650, archive=1)['points'])
    archive = lookup('/context-api/map-circle-points', origin, **MAP_POINT, radius=650, archive=1)['points']
    # Compare the final visible inventory, regardless of which request
    # supplied its points. Round positions to metres to ignore float noise.
    def markers(rows):
        return sorted(map(list, {(str(row['layerId']), row['name'], round(row['x']), round(row['y']))
                                 for row in rows}))
    contexts = {}
    for record in CONTEXT_DECISIONS:
        context = lookup('/context-api/context', origin, section='municipalities', view='records',
                         record=record, event='record-'+record, scope='record:'+record)
        contexts[record] = {
            'flags': fields(context['decision_map'], 'administrative_scope reviewed_no_site office_as_reference'),
            'layers': context['preview_auto_layers'],
            'places': indexed(context['places'], 'name_he'),
        }
    return {'point_matches': sorted([row['name'], row['layer']] for row in point['matches']),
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


def content_check(reference, actual):
    changes = differences(reference, fingerprints(actual))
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
        raise RuntimeError('Packaged GovMap behavior differs from the reviewed origin:\n' + summarize(changes))


def capture(origin):
    origin = origin.rstrip('/')
    parsed = urlsplit(origin)
    if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1':
        raise RuntimeError('Capture the reference from the reviewed development loopback origin')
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
