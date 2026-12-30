"""Continue saved, reviewed public catalogs using only advertised next links."""
import argparse
import json
import re

import wordpress_catalog_2020 as w


def continue_catalogs(number):
    w.FOLDER = w.k.OUT / ('wordpress_catalogs_' + str(number))
    plan_path = w.FOLDER / 'continuation-1-plan.json'
    output = w.FOLDER / 'continuation-1.json'
    if output.exists():
        raise ValueError('Preserve completed continuation evidence')
    # Audit the original bounded pass before adding more response receipts.
    assert (w.FOLDER / 'pagination-audit.json').is_file()
    reviewed = {item['item_id']: item for item in w.reviewed_items()}
    if plan_path.exists():
        plan = json.loads(plan_path.read_text())
    else:
        summary = json.loads((w.FOLDER / 'pagination.json').read_text())
        plan = {'at': w.k.now(), 'items': []}
        for prior in summary['items']:
            if '100-page bounded catalog guard reached' not in prior['discrepancies']:
                continue
            item = reviewed[prior['item_id']]
            folder = w.FOLDER / w.k.slug(item['city'])
            receipts = [json.loads(p.read_text()) for p in folder.glob(item['collection'] + '-*.json')]
            pages = sorted(r['page'] for r in receipts)
            assert pages == list(range(1, len(pages) + 1))
            last = max(receipts, key=lambda r: r['page'])
            w.original(last)
            assert not last.get('error')
            plan['items'].append({'item_id': item['item_id'], 'previous_last_page': last['page'],
                                  'previous_last_sha256': last['sha256']})
        w.k.dump(plan_path, plan)
    results = []
    for entry in plan['items']:
        item = reviewed[entry['item_id']]
        previous = w.capture(item, entry['previous_last_page'])
        assert previous['sha256'] == entry['previous_last_sha256']
        captured, reason = [], None
        for _ in range(100):
            links = re.findall(r'<([^>]+)>;\s*rel="next"', previous['headers'].get('link', ''))
            if not links:
                reason = 'No further next link in saved response'
                break
            page = previous['page'] + 1
            if links != [w.route_url(item, page)]:
                raise ValueError('Next link differs from reviewed public route')
            record = w.capture(item, page)
            captured.append({'page': page, 'sha256': record.get('sha256'),
                             'records': record.get('records'), 'error': record.get('error')})
            if record.get('error'):
                reason = record['error']
                break
            previous = record
        if reason is None:
            reason = '100 further requests captured; continuation availability not yet checked'
        results.append({'item_id': item['item_id'], 'city': item['city'],
                        'collection': item['collection'], 'captures': captured, 'stop_reason': reason,
                        'municipal_coverage_complete': False})
    w.k.dump(output, {'at': w.k.now(), 'items': results,
                     'scope': 'Exact advertised continuation only; no date or completeness acceptance.'})
    print(json.dumps({'output': str(output), 'items': len(results),
                      'requests': sum(len(r['captures']) for r in results)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('number', type=int)
    continue_catalogs(parser.parse_args().number)
