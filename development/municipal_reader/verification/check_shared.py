"""Check both live sites against the current publication. No model submissions."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from start import BACKEND, PORT, WEB, inputs


def read(port, path, query=None):
    origin = f'http://127.0.0.1:{port}'
    request = Request(origin + path)
    if query is not None:
        request.data = json.dumps(query).encode()
        request.add_header('Content-Type', 'application/json')
        request.add_header('Origin', origin)
    with urlopen(request, timeout=90) as response:
        if response.status != 200:
            raise RuntimeError(f'{port} {path} returned {response.status}')
        return response.read()


def compare(path, query=None):
    shared, reader = (read(port, path, query) for port in (BACKEND, PORT))
    if shared != reader:
        raise ValueError(f'Responses differ at {path}. Check for a concurrent publication.')
    print(f'Identical {path} ({len(shared):,} bytes)', flush=True)
    return shared


def main():
    source = inputs()
    data = json.loads(compare('/progress-timeline/reviewed.json'))
    database = source/'development/municipal_intelligence_refresh/progress_pilot/pilot.sqlite3'
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro', uri=True)) as db:
        mapped = {city for city, in db.execute('SELECT city FROM resident_geography')}
        registry = set(db.execute('''SELECT i.city, r.id FROM records r JOIN issues i ON r.issue=i.id
            WHERE r.is_decision=1 AND r.original_live=1'''))
    cities = {i['id']:i['city'] for i in data['issues']}
    records = [(cities[r['issue']], r['id']) for r in data['records']
               if r.get('is_decision') and r.get('original_live')]
    if not registry or len(records) != len(registry) or set(records) != registry:
        raise ValueError(f'Decision IDs differ from {database}: {set(records)^registry}')
    print(f'{len(records)} decision IDs match the registry across {len(set(cities.values()))} municipalities')
    for path in ('/map-focus.js','/govmap-focus.js','/progress-timeline/decision-map.js',
                 '/progress-timeline/entity-places.js'):
        if compare(path) != (source/WEB/'site'/path.lstrip('/')).read_bytes():
            raise ValueError(f'Unexpected source file for {path}')
    compare('/context-assets/protocol-map.js')
    compare('/municipalities/api/presentation?research=1&progress_preview=1')
    for city in sorted({c for c,_ in registry}):
        params = '?research=1&progress_preview=1&municipality=' + city
        compare('/context-api/municipality-document-counts' + params)
        compare('/context-api/intelligence' + params)
        pack = json.loads(compare('/context-api/resident-geography' + params))
        ids = {key for owner,key in registry if owner == city}
        # Cities without a published edition must return null on both sites.
        if city not in mapped:
            if pack is not None:
                raise ValueError(f'Unexpected unpublished map for {city}')
            print(f'{city} has no published map edition')
            continue
        if not ids or not pack or set(pack['decision_places']['records']) != ids:
            raise ValueError(f'Unexpected map membership for {city}')
        print(f'{city} has {len(ids)} registered decisions in the geography response')
    query = dict(municipality='municipality-katzrin', query='כללית', record='intake-kz-clalit-clinic-lease')
    results = json.loads(compare('/context-api/search-suggestions', query))
    if not results['results']:
        raise ValueError('Expected search results for כללית')
    print('Shared search suggestions returned results for כללית')


if __name__ == '__main__':
    main()
