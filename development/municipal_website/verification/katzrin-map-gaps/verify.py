"""Verify the Katzrin supplement against the local API and archived source geometries."""
from hashlib import sha256
from pathlib import Path
import csv
import json
import sqlite3
import sys
from unittest.mock import patch
from urllib.request import urlopen

from pyproj import Transformer
from shapely import force_2d, from_wkt, union_all
from shapely.geometry import shape
from shapely.ops import transform

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from municipal_intelligence_refresh.resident_geography import address_updates, local_maps, publish

BASE = address_updates.SOURCES / 'katzrin' / 'address-updates.json'
DB = address_updates.SOURCES.parents[1] / 'progress_pilot' / 'pilot.sqlite3'


def read(path):
    return json.loads(path.read_bytes())


def project(geometry, crs):
    return transform(Transformer.from_crs(crs, 2039, always_xy=True).transform, force_2d(geometry))


def coverage(places, revision_ids):
    """Export observed reference fields without inferring address precision from distance."""
    yield ['decision_id', 'decision_title', 'stage_id', 'source_url', 'pages', 'source_sha256',
           'revised', 'default_objects', 'orientation_objects', 'text_mentions',
           'municipal_fallback', 'optional_objects', 'finding', 'unlocated_subject',
           'default_ids', 'optional_ids', 'reference_limits', 'review_note']
    for i, items in sorted(places['records'].items()):
        info = places['record_info'][i]
        source = info['source']
        mapped = [p for p in items if p['object']]
        optional = info.get('context_layer', {}).get('places', [])
        yield [i, info['title'], source['stage'], source['url'], ','.join(map(str, source['pages'])),
               source['sha'], int(i in revision_ids), len({p['object'] for p in mapped}),
               len({p['object'] for p in mapped if p['orientation_only']}),
               sum(not p['object'] and not p['fallback'] for p in items),
               int(any(p['fallback'] for p in items)), len({p['object'] for p in optional}),
               info.get('finding') or '', info.get('unlocated_subject') or '',
               ' • '.join(p['site_id'] for p in mapped), ' • '.join(p['site_id'] for p in optional),
               ' • '.join(dict.fromkeys(p['limit'] for p in mapped if p.get('limit'))),
               info.get('note') or '']


def check(db):
    data = read(BASE.with_name('address-revisions.json'))
    origin = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8769'
    city = data['city']
    url = origin + '/context-api/resident-geography?municipality=' + city + '&research=1&progress_preview=1'
    with urlopen(url, timeout=60) as response:
        live = json.load(response)
    with patch.object(address_updates, 'load_revisions', return_value=None):
        old = json.loads(json.dumps(publish.city_pack(db, city)['decision_places']))
    places = live['decision_places']
    current = places['records']
    info = places['record_info']
    assert len(current) == 299 and set(current) == set(old['records']) == set(info)
    changed = {i for i in current if any(old[k][i] != places[k][i] for k in ('records', 'record_info'))}
    assert len(changed) == 13 and changed == set(data['records'])
    for i in current:
        assert current[i] and all(info[i][k] == old['record_info'][i][k] for k in ('title', 'source'))
        if i in changed:
            assert [p['site_id'] for p in current[i] if p['object']] == live['local_map']['record_sites'].get(i, [])
            assert info[i]['note'] == data['records'][i]['note']

    audit = read(HERE.parent / 'katzrin-addresses' / 'validation.json')
    validation = read(HERE / 'validation.json')
    for file, digest in {**data['review'], **validation['inputs']}.items():
        assert sha256((HERE / file).read_bytes()).hexdigest() == digest
    labels = validation['records']
    assert len(labels) == 17 and sum(row['result'] == 'corrected' for row in labels.values()) == 2
    assert all(row['result'] in ('corrected', 'confirmed') and row['final'] for row in labels.values())
    older = {row['uid'] for row in audit['results'] if row['result'] in ('confirmed', 'corrected')}
    used = {k for entry in data['records'].values() for k in entry['review_ids']}
    assert set(labels) <= used <= set(labels) | older
    assert set(current) - {r['id'] for r in audit['records']} == {
        k for k, v in labels.items() if 'parcel' in v['final']['precision']}
    paths = {e['sha256']: Path(e['path']) for row in labels.values() for e in row['evidence']}
    assert len(paths) == 25
    with (HERE / 'sources.csv').open(encoding='utf-8-sig', newline='') as file:
        assert {row['sha256'] for row in csv.DictReader(file)} == set(paths)
    with (HERE / 'coverage.csv').open(encoding='utf-8-sig', newline='') as file:
        assert list(csv.reader(file)) == [list(map(str, row)) for row in coverage(places, changed)]
    for sha, path in paths.items():
        # The municipal archive can move. For separately captured evidence,
        # a supplied directory of snapshots named by SHA also works.
        cached = HERE.parents[3] / '.local' / 'katzrin-map-inputs' / path.name
        if cached.is_file():
            path = cached
        if len(sys.argv) > 2 and (Path(sys.argv[2]) / sha).is_file():
            path = Path(sys.argv[2]) / sha
        if not path.is_file():
            source = db.execute('SELECT path FROM sources WHERE sha=?', (sha,)).fetchone()
            assert source, ('Missing source', path, sha)
            path = Path(source[0])
        assert sha256(path.read_bytes()).hexdigest() == sha, path
        paths[sha] = path
    print('Verified 25 source digests, 17 judgments, 299 votes, 13 edits, 286 unchanged')

    def mapped(item):
        return force_2d(local_maps.geom(places['objects'][item['object']]['geometry']))

    def original(item):
        return read(paths[item['sha']])['features']

    ids = {r['n']: r['id'] for r in audit['records']}
    for n in (12, 24, 54, 59, 61):
        i = ids[n]
        assert info[i]['unlocated_subject'] and info[i]['finding'] == 'evidence_gap'
        assert all(not p['object'] for p in current[i]) and not info[i].get('context_layer')
    for i in ('intake-kz-licensing-5742-3-2024', 'intake-kz-licensing-5743-3-2024',
              'intake-kz-tech-5525-extension', 'intake-kz-tech-5479'):
        keys = labels[i]['final']['identifiers']
        if i == 'intake-kz-tech-5479':
            assert not any(p['object'] for p in current[i])
            assert all(n in current[i][0]['name'] for n in ('201000', '8', '2022'))
            item, = info[i]['context_layer']['places']
            assert item['orientation_only'] and item['use'] == 'optional'
            assert item['object'] == current['intake-kz-tech-5525-extension'][0]['object']
            block, parcels = 201092, [5]
        else:
            item, = current[i]
            block, parcels = keys['block'], keys['parcels']
            assert not item['orientation_only']
        selected = [g for g in original(item) if g['properties']['blocknumber'] == block
                    and g['properties']['parcelnumber'] in parcels]
        assert sorted(g['properties']['objectid'] for g in selected) == sorted(keys['parcel_all'])
        expected = union_all([project(shape(g['geometry']), 3857) for g in selected])
        error = mapped(item).symmetric_difference(expected).area / expected.area
        assert error < 0.0001, (i, error)
        print(i, block, parcels, 'area difference fraction', round(error, 8))

    plan, = current[ids[90]]
    district, = current[ids[268]]
    for item, field, key in ((plan, 'pl_id', 99000514015), (district, 'objectId', 24434)):
        g, = [g for g in original(item) if g['properties'][field] == key]
        expected = project(shape(g['geometry']), 4326)
        distance = mapped(item).hausdorff_distance(expected)
        assert item['orientation_only'] and distance < 0.001, (field, distance)
        print(field, key, 'boundary difference in metres', round(distance, 7))
    assert plan['object'] == current[ids[192]][0]['object']
    for table, flag in ((live['local_map']['objects'], 'clipped'), (live['features'], 'local_clipped')):
        entry = table['plan-תמל/ 1032']
        assert not entry.get(flag) and mapped(plan).equals(local_maps.geom(entry['geometry']))
    grants = current[ids[118]]
    assert {p['object'] for p in grants if p['object']} == {
        p['object'] for p in old['records'][ids[118]] if p['site_id'] != plan['site_id']}
    assert grants[-1]['role'] == 'discussion_example' and grants[-1]['object'] is None

    tender = ids[31]
    sites = info[tender]['context_layer']['places']
    assert len(sites) == len({p['object'] for p in sites}) == 27
    assert all(p['orientation_only'] and p['use'] == 'optional' for p in sites)
    assert len(current[tender]) == 47 and not any(p['object'] for p in current[tender])
    linked = {identifier: p for p in sites for identifier in p['mention_ids']}
    assert len(linked) == sum(len(p['mention_ids']) for p in sites) == 42
    by_number = {n: linked.get(p['site_id']) for n, p in enumerate(current[tender], 1)}
    assert {n for n, p in by_number.items() if not p} == {18, 31, 44, 46, 47}
    for n, other in ((32, 5), (33, 34)):
        item = by_number[n]
        assert item == by_number[other]
        street = labels[tender+'::'+str(n)]['final']['identifiers']['street_mid_point']
        hit, = [r for r in read(paths[item['sha']])['results'] if r['id'] == item['site_id']]
        assert hit['type'] == 'street' and int(hit['id'].split('|')[2]) == street
        assert mapped(item).distance(project(from_wkt(hit['shape']), 3857)) < 0.001
    # An older edition edited between reviews must not take the supplement.
    stale = read(BASE)
    previous = stale['records'][tender]
    previous['note'] += ' modified'
    original_hash = address_updates.fingerprint(previous)
    address_updates.load_revisions(BASE, stale)
    assert address_updates.fingerprint(stale['records'][tender]) == original_hash
    print('Five missing sites left unpinned. Lighting list 42/47, 27 objects. Stale edition refused.')


if __name__ == '__main__':
    with sqlite3.connect(DB.as_uri()+'?mode=ro', uri=True) as connection:
        check(connection)
