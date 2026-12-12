"""Compare the live preview with the pre-update edition and the reviewed export."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch
from urllib.request import urlopen

from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import transform

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from municipal_intelligence_refresh.resident_geography import address_updates, local_maps, publish

CITY = 'municipality-katzrin'
AUDIT = HERE.parent / 'katzrin-addresses'
DATA = address_updates.SOURCES / 'katzrin' / 'address-updates.json'
DB = address_updates.SOURCES.parents[1] / 'progress_pilot' / 'pilot.sqlite3'


def read(path):
    return json.loads(path.read_bytes())


def check():
    origin = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8769'
    records = read(AUDIT / 'validation.json')
    changes = read(AUDIT / 'locations.geojson')['features']
    data = read(DATA)
    for name, digest in data['review'].items():
        assert sha256((AUDIT / name).read_bytes()).hexdigest() == digest
    url = origin+'/context-api/resident-geography?municipality='+CITY+'&research=1&progress_preview=1'
    with urlopen(url, timeout=60) as response:
        live = json.load(response)
    with sqlite3.connect(DB.as_uri()+'?mode=ro', uri=True) as db:
        # The previous 55-feature review is a historical edition. Verify the
        # live response against the full publication, check the scope of the
        # later supplement, then replay the original assertions at its cutoff.
        supplement = DATA.with_name('address-revisions.json')
        if supplement.is_file():
            current = publish.city_pack(db, CITY)
            assert live['decision_places'] == json.loads(json.dumps(current['decision_places']))
            with patch.object(address_updates, 'load_revisions', return_value=None):
                previous = publish.city_pack(db, CITY)
            old = previous['decision_places']
            new = live['decision_places']
            assert set(old['records']) == set(new['records'])
            delta = {i for i in old['records'] if any(old[k][i] != new[k][i]
                     for k in ('records', 'record_info'))}
            assert delta == set(read(supplement)['records'])
            print('Current live supplement checked separately from the original edition',len(delta))
            live = previous
        with patch.object(address_updates, 'apply_address_updates', return_value=None):
            base = publish.city_pack(db, CITY)
            edition = local_maps.read_edition(db, CITY)
        # Negative controls. Both a changed vote and a changed base feature
        # must prevent use of the old binding for that decision only.
        one = next(i for i, c in data['records'].items() if c['remove'])
        two = next(i for i in data['records'] if i != one)
        edition['records'][one][0]['limit_he'] += ' changed'
        data['records'][two]['vote']['pages'] = []
        with patch.object(address_updates, 'SOURCES') as root, patch.object(address_updates, 'load_revisions'):
            path = (root / 'katzrin' / 'address-updates.json')
            path.read_bytes.return_value = json.dumps(data).encode()
            address_updates.apply_address_updates(db, edition)
        assert set(edition['address_updates']) == set(data['records']) - {one, two}
    if len(sys.argv)>2:
        captured = read(Path(sys.argv[2]))
        assert json.loads(json.dumps(base['decision_places'])) == captured['decision_places'], 'inventory changed since capture'

    before, after = base['decision_places'], live['decision_places']
    assert set(before['records']) == set(after['records']) == set(after['record_info'])
    audit = {r['id']: r for r in records['records']}
    assert len(audit) == 295 and set(audit) <= set(after['records'])
    evidence = {r['uid'] for r in records['results'] if r['result'] in ('confirmed','corrected')}
    changed = set()
    for i, old in before['records'].items():
        row = audit.get(i)
        current = after['records'][i]
        prior = before['record_info'][i]
        info = after['record_info'][i]
        assert info['source'] == prior['source'] and info['title'] == prior['title']
        if row:
            s = info['source']
            original = dict(sha=s['sha'], pages=s['pages'], stage=s['stage'], display=info['title'], places=old)
            serialized = json.dumps(original, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            assert sha256(serialized.encode()).hexdigest() == row['source_anchor'], i
            assert s['url'] == row['decision_url']
        if not row or row['action'] in ('retain_with_limits', 'no_site_needed','leave_unplaced'):
            assert old == current and prior == info, i
        else:
            changed.add(i)
        layer = info.get('context_layer', {}).get('places', [])
        assert all(p['orientation_only'] and p['use']=='optional' for p in layer)
        assert all(p.get('use')!='optional' for p in current)
        old_ids = {p['site_id']:p for p in old if p['object']}
        keep = set(old_ids) - set(row['changed_site_ids'] if row else [])
        expected = keep | {f['properties']['feature_id'] for f in changes
                           if f['properties']['record_id']==i and f['properties']['default_use']!='off_map'}
        mapped = [p for p in current+layer if p['object']]
        # Separate claims can share a coordinate (two registered preschools).
        # The map controller checks that the drawing itself occurs only once.
        assert len(mapped) == len(expected), i
        if i in changed:
            assert len({p['object'] for p in mapped}) == len(mapped), i
        assert {p['site_id'] for p in mapped} == expected, i
        for p in mapped:
            if p['site_id'] in keep:
                old_p = old_ids[p['site_id']]
                assert p['object']==old_p['object'] and p['sha']==old_p['sha']
        if i in changed:
            assert {p['site_id'] for p in current if p['object']} <= set(live['local_map']['record_sites'][i])
            assert not {p['site_id'] for p in layer} & set(live['local_map']['record_sites'][i])
    assert changed==set(data['records']) and len(changed)==20
    project = Transformer.from_crs(4326,2039,always_xy=True).transform
    match = set()
    errors = []
    uses = Counter()
    for g in changes:
        p = g['properties']
        i, key = p['record_id'], p['feature_id']
        assert set(p['support']) <= evidence
        if p['replaces']:
            assert any(old['site_id']==p['replaces'] and old['object']==p['previous_object']
                       for old in before['records'][i])
        use = p['default_use']
        uses[use]+=1
        items = (after['record_info'][i]['context_layer']['places'] if use=='optional'
                 else after['records'][i])
        item, = [z for z in items if z['site_id']==key]
        assert (item['name'],item['limit']) == (p['label_he'],p['note_he']), key
        assert item['sha']==p['geometry_source_sha256'], key
        if use=='off_map':
            assert item['object'] is None and item['role']=='direction_only'
            geom = data['geometry'][key]
        else:
            geom = after['objects'][item['object']]['geometry']
        original = transform(project, shape(g['geometry']))
        delta = original.hausdorff_distance(local_maps.geom(geom))
        assert delta < 0.005, (key, delta)
        errors.append(delta)
        if p['mention_numbers']:
            refs = [before['records'][i][k-1]['site_id'] for k in p['mention_numbers']]
            assert refs == item['mention_ids'] and not match.intersection(refs)
            match.update(refs)
    assert len(match)==40
    ids = {r['n']:r['id'] for r in audit.values()}
    assert len(after['records'][ids[31]])==47
    assert 'עפולה' in after['records'][ids[17]][0]['name'] and not after['records'][ids[17]][0]['object']
    assert 'מייקרים' in after['records'][ids[112]][0]['name']
    assert '112' in after['records'][ids[137]][0]['name']
    assert all('112' not in after['records'][ids[n]][0]['name'] for n in (204,236))
    print('Inventory votes',len(after['records']),'reviewed',len(audit),'changed',len(changed))
    print('Newer, unchanged',sorted(set(after['records'])-set(audit)))
    print('Verified geometries',len(errors),'maximum difference in metres',max(errors),dict(uses))
    print('Matched lighting names',len(match),'of 47. Stale vote and geometry controls passed.')


if __name__=='__main__':
    check()
