"""Check the live research API against the reviewed change list, including empty controls."""
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
CITY = 'municipality-katzrin'


def check(record, expected, added):
    params = dict(research=1, progress_preview=1, municipality=CITY, view='records',
                  record=record, scope='record:' + record, event='record-' + record)
    url = 'http://127.0.0.1:8769/context-api/context?' + urlencode(params)
    with urlopen(url, timeout=20) as response:
        data = json.load(response)
    assert data['municipality_id'] == CITY and data['local_record_ids'] == [record], record
    site_ids = data['local_map']['record_sites'][record]
    features = {f['id']: f for place in data['places'] for f in place['features']}
    sites = [features[site_id] for site_id in site_ids]
    assert set(expected) == {s['name_he'] for s in sites}, record
    if sites:
        assert not data['decision_map']['office_as_reference'], record
    for site in sites:
        assert site['geometry']['wkts'], site['id']
        if site['name_he'] in added:
            assert site['limit_he'] and site['role_links'], site['id']
    return dict(names=[s['name_he'] for s in sites],
                municipal_office_reference=data['decision_map']['office_as_reference'])


def main():
    changes = json.loads((HERE / 'coverage.json').read_text())['changed']
    results = {}
    for record, change in changes.items():
        added = set(change['after']) - set(change['before'])
        results[record] = check(record, change['after'], added)
    for record in ['intake-kz-operating-budget-2026', 'intake-kz-summer-schools-ratification']:
        results[record] = check(record, [], set())
    (HERE / 'api.json').write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')
    print(f'Passed {len(changes)} changed decisions and two controls.')


if __name__ == '__main__':
    main()
