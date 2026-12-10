"""Check the served preview against SQLite, archived originals and the source layers in WGS84."""

import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from urllib.request import urlopen

from pyproj import Geod, Transformer


def inside(ring, x, y):
    # Independent ray crossings against the original GeoJSON (including holes).
    crossings = 0
    for (ax, ay, *_), (bx, by, *_) in zip(ring, ring[1:]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            crossings += 1
    return crossings % 2 == 1


def check():
    city = 'municipality-katzrin'
    base = 'http://127.0.0.1:8769'
    with urlopen(base + '/context-api/resident-geography?research=1&progress_preview=1&municipality=' + city) as res:
        pack = json.load(res)
    places = pack['decision_places']
    pilot = Path(__file__).resolve().parents[3] / 'municipal_intelligence_refresh/progress_pilot/pilot.sqlite3'
    db = sqlite3.connect(pilot.resolve().as_uri()+'?mode=ro', uri=True)
    raw_areas = {}
    for source, id_field, prefix in [('zones', 'objectId', 'zone-'), ('plans', 'pl_number', 'plan-')]:
        digest = pack['checks']['sources/' + pack['sources'][source]['file']]
        raw = db.execute('SELECT payload_json FROM research_results WHERE sha256=?', (digest,)).fetchone()[0]
        assert hashlib.sha256(raw.encode()).hexdigest() == digest
        for f in json.loads(raw)['features']:
            shape = f['geometry']
            groups = shape['coordinates'] if shape['type']=='MultiPolygon' else [shape['coordinates']]
            raw_areas[prefix+str(f['properties'][id_field])] = groups
    convert = Transformer.from_crs(2039, 4326, always_xy=True)
    raw=db.execute('SELECT payload_json FROM research_results WHERE sha256=?',(pack['checks']['sources/transit.json'],)).fetchone()[0]
    assert hashlib.sha256(raw.encode()).hexdigest()==pack['checks']['sources/transit.json']
    feed=json.loads(raw)
    active={stop for trip,stop,_ in feed['calls'] if any(feed['trips'][trip][1] in service for service in feed['services'].values())}
    stops={k:v for k,v in feed['stops'].items() if k in active and v.get('location_type') in (None,'','0',0)}
    geod=Geod(ellps='WGS84')
    positives = stop_pairs = 0
    for obj in places['objects'].values():
        g = obj['geometry']
        if g['type'] != 'point':
            assert not obj['areas']
            continue
        assert len(g['wkts']) == 1
        point = g['wkts'][0].split('(')[1].split(')')[0]
        lon, lat = convert.transform(*map(float, point.split()))
        hits = {k for k, polys in raw_areas.items() if any(
            inside(outer, lon, lat) and not any(inside(hole, lon, lat) for hole in holes)
            for outer, *holes in polys)}
        assert hits == set(obj['areas']), (point, hits, obj['areas'])
        positives += len(hits)
        distances=sorted((geod.inv(lon,lat,float(s['stop_lon']),float(s['stop_lat']))[2],'stop-'+k) for k,s in stops.items())
        expected=[(d,k) for d,k in distances[:2] if d<=300]
        assert [k for _,k in expected]==[s['id'] for s in obj['stops']]
        for (distance,key), saved in zip(expected,obj['stops']):
            assert abs(distance-saved['metres'])<1 and places['context'][key]['code']==stops[key[5:]]['stop_code']
        stop_pairs += len(expected)
    originals = {}
    published = set()
    for rid, raw, minutes in db.execute("""SELECT r.id, p.places_json, m.sha FROM records r JOIN issues i ON i.id=r.issue
            JOIN milestones m ON m.id=r.milestone LEFT JOIN published_preview_locations p ON p.record_id=r.id
            WHERE i.city=? AND r.is_decision=1 AND r.original_live=1""",(city,)):
        published.add(rid)
        saved = json.loads(raw) if raw else []
        served = places['records'][rid]
        assert len(saved) == len(served)
        for a, b in zip(saved, served):
            assert (a['name_he'],a['limit_he'],a['source_sha']) == (b['name'],b['limit'],b['sha'])
            original, shown = a['geometry'], places['objects'][b['object']]['geometry']
            assert (original['type'],original['crs']) == (shown['type'],shown['crs'])
            # Older minutes format the same WKT ordinates to three decimals.
            # Compare all coordinates numerically; bounds are camera metadata.
            def ordinates(g):
                return [[float(v) for v in re.findall(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?', w)] for w in g['wkts']]
            assert ordinates(original) == ordinates(shown)
            assert all(abs(x-y)<0.001 for x,y in zip(original['bounds'],shown['bounds']))
            for digest in (b['sha'], minutes):
                if digest not in originals:
                    file = Path(db.execute('SELECT path FROM sources WHERE sha=?',(digest,)).fetchone()[0])
                    assert hashlib.sha256(file.read_bytes()).hexdigest() == digest
                    originals[digest] = True
    assert published == set(places['records'])
    with urlopen(base+'/progress-timeline/reviewed.json') as res:
        snapshot = json.load(res)
    questions = {q['id']:q for q in snapshot['questions']}
    records = {r['id']:r for r in snapshot['records']}
    counts = Counter()
    for row in snapshot['menu_questions']:
        if row['city'] != city or row['kind'] not in ('question','council-question','comparison-question','service-question'):
            continue
        ids = row['records']
        if row['kind']=='question':
            q=questions[row['id']]
            cited={ref for p in q['parts'] for ref in p['refs']}
            ids = [i for i in q['records'] if records.get(i,{}).get('milestone') in cited]
        if any(places['records'].get(i) for i in ids):
            counts[row['audience']] += 1
    db.close()
    return dict(protocol_decisions=len(published), located_decisions=sum(map(bool,places['records'].values())),
                distinct_geometries=len(places['objects']), matched_context_objects=dict(Counter(v['source'] for v in places['context'].values())),
                complete_archived_areas_checked=len(raw_areas), point_area_matches=positives,
                scheduled_stops_checked=len(stops), nearest_stop_matches=stop_pairs,
                original_location_and_protocol_files_checked=len(originals), menu_answers_with_decision_map=dict(counts))


if __name__=='__main__':
    result=json.dumps(check(),ensure_ascii=False,indent=2)
    print(result)
    if len(sys.argv)>1:
        Path(sys.argv[1]).write_text(result+'\n')
