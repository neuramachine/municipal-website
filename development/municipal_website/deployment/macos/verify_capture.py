"""Recheck a private Katzrin capture and create the comparison reference."""

import argparse
from contextlib import closing
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sqlite3
import sys
from time import sleep
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import packing_parity


CORPUS = 'municipal_data/database/corpus.sqlite3'
PILOT = 'development/municipal_intelligence_refresh/progress_pilot/pilot.sqlite3'
EXPORT_ROUTES = {
    'timeline.json': packing_parity.TIMELINE,
    'presentation.json': '/municipalities/api/presentation',
    'geography.json': '/context-api/resident-geography',
    'guidance.json': '/citizen-guidance.json',
    'answers.json': '/question-answers.json',
    'municipalities.json': '/municipality-menu.json',
    'map-sample.json': '/context-api/context',
}


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    with path.open('x') as stream:
        json.dump(data, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write('\n')


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def corpus_edition(path):
    tables = {}
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as database:
        database.execute('BEGIN')
        for table, fields in (('documents', None), ('source_urls', 'x.document_id,x.url'),
                              ('document_formats', 'x.document_id,x.media_type'),
                              ('pages', 'x.document_id,x.page')):
            query = ("SELECT * FROM documents WHERE municipality=? ORDER BY id" if fields is None else
                     f"SELECT x.* FROM documents d JOIN {table} x ON x.document_id=d.id "
                     f"WHERE d.municipality=? ORDER BY {fields}")
            value = sha256()
            rows = 0
            for row in database.execute(query, ('Katzrin',)):
                value.update(json.dumps(row, separators=(',', ':'), ensure_ascii=False).encode() + b'\n')
                rows += 1
            tables[table] = {'rows': rows, 'sha256': value.hexdigest()}
    return tables


def map_reference(origin):
    for delay in (0, *packing_parity.MAP_RETRY_DELAYS):
        sleep(delay)
        try:
            sample = packing_parity.map_behavior(origin)
            if sample.get('archive_capture'):
                raise packing_parity.MapBehaviorMismatch('A new reference requires a live archive')
            if not sample.get('archive_circle_markers'):
                raise packing_parity.MapBehaviorMismatch('Empty GovMap archive response during capture')
            return sample
        except (TimeoutError, URLError, packing_parity.MapBehaviorMismatch) as error:
            if isinstance(error, HTTPError) and error.code not in packing_parity.MAP_RETRY_STATUSES:
                raise
            if delay == packing_parity.MAP_RETRY_DELAYS[-1]:
                raise
            if isinstance(error, HTTPError):
                error.close()


def check(checkout, work, previous, origin):
    origin = packing_parity.reviewed_origin(origin)
    preview, exports = work / 'private-site', work / 'development-exports'
    captured = read(work / 'snapshot-summary.json')
    files = {}
    for name in read(checkout / 'runtime-data.json')['read_only']:
        if name.endswith('.sqlite3') and name != CORPUS:
            frozen = digest(preview / name)
            if digest(checkout / name) != frozen:
                raise RuntimeError(f'The backing database changed during capture: {name}')
            files[name] = {'sha256': frozen, 'bytes': (preview / name).stat().st_size}
    corpus = corpus_edition(preview / CORPUS)
    if corpus_edition(checkout / CORPUS) != corpus:
        raise RuntimeError('The scoped Katzrin corpus changed during capture')

    data = {name: read(exports / name) for name in EXPORT_ROUTES}
    live = {}
    for name, route in EXPORT_ROUTES.items():
        if digest(exports / name) != captured['routes'][name]:
            raise RuntimeError(f'The private export changed after capture: {name}')
        extra = {'section': 'municipalities'} if name == 'map-sample.json' else {}
        live[name] = packing_parity.lookup(route, origin, **extra)
        if name == 'map-sample.json':
            fields = 'municipality_overview decision_map section'
            matches = packing_parity.fields(data[name], fields) == packing_parity.fields(live[name], fields)
        else:
            matches = data[name] == live[name]
        if not matches:
            raise RuntimeError(f'The reviewed service changed after capture: {name}')
    if digest(exports / 'dashboard.html') != captured['routes']['dashboard.html']:
        raise RuntimeError('The private dashboard template changed after capture')
    catalogue = packing_parity.catalogue_ids(origin)
    if catalogue != set(read(exports / 'catalogue.json')):
        raise RuntimeError('The reviewed catalogue changed during capture')

    timeline, presentation, geography = (data[name] for name in ('timeline.json','presentation.json','geography.json'))
    issues = {row['id'] for row in timeline['issues'] if row['city'] == packing_parity.CITY}
    records = {row['id'] for row in timeline['records'] if row['issue'] in issues
               and row['is_decision'] and row['original_live']}
    with closing(sqlite3.connect((preview / PILOT).as_uri() + '?mode=ro', uri=True)) as database:
        registry = {ident for ident, in database.execute('''
            SELECT r.id FROM records r JOIN issues i ON r.issue=i.id
            WHERE r.is_decision=1 AND r.original_live=1 AND i.city=?''', (packing_parity.CITY,))}
    published = {row['id'] for row in presentation['episodes'] if row['municipality_id'] == packing_parity.CITY}
    if not records or records != registry or published != registry:
        raise RuntimeError('Snapshot decision IDs disagree between the registry, timeline and presentation')
    fingerprints = packing_parity.fingerprints(packing_parity.snapshot(timeline, presentation, geography))
    old = read(previous / 'site/resident/packing-parity.json')
    reference = {**old, 'content': fingerprints, 'map_behavior': map_reference(origin),
                 'catalog_ids': sorted(catalogue), 'required_source_sha256': captured['reviewed_source_sha256']}
    write(exports / 'packing-parity.json', reference)
    differences = {}
    for section, after in fingerprints.items():
        before = old['content'].get(section, {})
        differences[section] = {'added': sorted(after.keys() - before),
                                'removed': sorted(before.keys() - after),
                                'changed': sorted(key for key in before.keys() & after if before[key] != after[key])}
    write(work / 'reviewed-data-diff.json', differences)
    write(work / 'capture-inventory.json', {
        'reviewed_origin': origin, 'decisions': len(registry), 'decision_ids': sorted(registry),
        'source_catalogue': len(catalogue), 'exports': captured['routes'], 'database_files': files,
        'scoped_corpus': corpus, 'reference_sha256': digest(exports / 'packing-parity.json'),
    })
    print(f'Verified {len(registry)} Katzrin decisions and {len(catalogue)} catalogue IDs in the stable capture.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path)
    parser.add_argument('work', type=Path)
    parser.add_argument('previous', type=Path)
    parser.add_argument('--reviewed-origin', default='http://127.0.0.1:8769')
    args = parser.parse_args()
    check(args.checkout.resolve(), args.work.resolve(), args.previous.resolve(), args.reviewed_origin)
