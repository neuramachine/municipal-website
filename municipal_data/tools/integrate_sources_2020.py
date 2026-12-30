"""Register independently reviewed source bindings without changing old evidence.

The source identity/context judgment does not validate dates, extraction quality,
domain ownership or decisions. Shared regional portals require page-specific
collection scope and are deliberately not admitted as entire hosts here.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit, urljoin

import collect_2020 as collect
from corpus import connect, digest, dump, now


def integrate(folder, kind, receipt_override=None):
    items = json.loads((folder / 'items.json').read_text())
    initial = {x['item_id']: x for x in json.loads((folder / 'initial.json').read_text())}
    independent = json.loads((folder / 'independent.json').read_text())
    reviewed = {x['item_id']: x for x in independent['items']}
    expected = 'source_identity_matches_registry_authority' if kind == 'authority' else 'municipality_context_supported'
    finals = []
    # Complete the comparison before changing any collection state.
    for item in items:
        ident = item['item_id']; first = initial[ident]; check = reviewed[ident]
        if first['initial_label'] != check['independent_validation_label']:
            raise ValueError('Adjudication required: ' + ident)
        if digest(Path(item['source_path'])) != item['source_sha256'] or not check['source_hash_matches']:
            raise ValueError('Original identity mismatch: ' + ident)
        finals.append({**first, 'independent_validation_label': check['independent_validation_label'],
                       'final_label': check['independent_validation_label'], 'result': 'confirmed', 'validation_reason': check['reason'],
                       'source_evidence': check['evidence'], 'source': item,
                       'actual_publisher_as_presented_by_source': check['actual_publisher_as_presented_by_source'],
                       'uncertainty': check.get('uncertainty_and_limitations', check.get('uncertainty')), 'adjudication': None})
    final = {'scope': independent['scope'], 'method': independent['method'], 'items': finals}
    target = folder / 'final.json'
    if target.exists():
        if json.loads(target.read_text()) != final:
            raise ValueError('A different final record already exists: ' + str(target))
    else:
        dump(target, final)
    c = collect.state_db(); db = connect(); registered = []
    c.execute('''CREATE TABLE IF NOT EXISTS publisher_bindings(city TEXT,host TEXT,review_item_id TEXT,
                 source_url TEXT,role_json TEXT,PRIMARY KEY(city,host,review_item_id))''')
    for item, judgment in zip(items, finals):
        if judgment['final_label'] != expected:
            registered.append({'item_id': item['item_id'], 'status': 'not_admitted',
                               'reason': judgment['validation_reason']})
            continue
        if kind == 'authority':
            record = db.execute('SELECT * FROM municipal_authority_catalog WHERE authority_code=?',
                                (item['authority_code'],)).fetchone()
            cities = [record['municipality']]
        else:
            cities = item['municipalities']
        page_only = item.get('collection_scope') == 'page_only'
        if len(cities) != 1 and not page_only:
            raise ValueError('Shared portal needs narrower collection scope: ' + item['item_id'])
        receipt_path = receipt_override or Path(item.get('receipt_path') or Path(item['source_path']).with_suffix('.receipt.json'))
        receipt = json.loads(receipt_path.read_text())
        result = {**receipt['result'], 'path': item['source_path'], 'sha256': item['source_sha256']}
        if receipt.get('error') or receipt['source_sha256'] != item['source_sha256']:
            raise ValueError('Receipt/source mismatch: ' + item['item_id'])
        host = (urlsplit(result['final_url']).hostname or '').removeprefix('www.')
        url = collect.canonical(item['source_url'])
        meta = {'publisher_context_review': str(target), 'publisher_context_review_item': item['item_id'],
                'actual_publisher': judgment['actual_publisher_as_presented_by_source'],
                'source_binding_scope': independent['scope'], 'date_validation': 'validation_not_run'}
        for city in cities:
            if not page_only:
                hosts = json.loads(c.execute('SELECT hosts FROM authorities WHERE city=?', (city,)).fetchone()[0])
                if host not in hosts:
                    hosts.append(host)
                c.execute('UPDATE authorities SET hosts=? WHERE city=?', (json.dumps(hosts), city))
                c.execute('INSERT OR IGNORE INTO publisher_bindings VALUES(?,?,?,?,?)',
                          (city, host, item['item_id'], result['final_url'], json.dumps(judgment, ensure_ascii=False)))
            collect.add(c, city, url, priority=0, meta=meta)
            row = c.execute('SELECT * FROM frontier WHERE city=? AND url=?', (city, url)).fetchone()
            if row['sha256'] and row['sha256'] != item['source_sha256']:
                raise ValueError('Existing frontier version differs: ' + url)
            if row['state'] not in ('imported_new', 'duplicate_bytes'):
                row = {**dict(row), 'meta': json.dumps({**json.loads(row['meta']), **meta}, ensure_ascii=False)}
                if page_only:
                    # A regional homepage is context for linked municipalities;
                    # it does not bind every other document on that host to them.
                    from bs4 import BeautifulSoup
                    soup = BeautifulSoup(Path(item['source_path']).read_bytes(), 'html.parser')
                    metadata = {**json.loads(row['meta']), 'actual_media': 'text/html', 'actual_extension': '.html',
                                'source_capture_type': 'regional_planning_context_page', 'collection_scope': 'page_only',
                                'publisher_title': soup.title.get_text(' ', strip=True) if soup.title else ''}
                    years, status, clue = collect.scope(metadata, result['final_url'])
                    metadata.update(catalog_year_strings=years, scope_status=status, date_evidence=clue)
                    state = 'ready'
                else:
                    state, metadata = collect.process(c, row, result)
                c.execute('''UPDATE frontier SET state=?,path=?,sha256=?,media=?,final_url=?,meta=?,checked_at=?,error=NULL
                             WHERE city=? AND url=?''',
                          (state, item['source_path'], item['source_sha256'], result['media'], result['final_url'],
                           json.dumps(metadata, ensure_ascii=False), receipt.get('at') or now(), city, url))
            if not page_only:
                for name in ['robots.txt', 'sitemap.xml', 'sitemap_index.xml']:
                    collect.add(c, city, urljoin(result['final_url'], '/' + name),
                                'robots' if name == 'robots.txt' else 'sitemap', priority=2, meta=meta)
            registered.append({'item_id': item['item_id'], 'city': city, 'host': host, 'source_url': url,
                               'collection_scope': 'page_only' if page_only else 'publisher_host'})
        if kind == 'authority':
            # Initial bindings and earlier unsuccessful reviews remain intact.
            db.execute('UPDATE municipal_authority_catalog SET primary_site_candidate=?,validation_json=? WHERE authority_code=?',
                       (result['final_url'], json.dumps(judgment, ensure_ascii=False), item['authority_code']))
            c.execute('UPDATE authorities SET site=? WHERE city=?', (result['final_url'], city))
        existing = db.execute('SELECT id FROM documents WHERE sha256=?', (item['source_sha256'],)).fetchone()
        prefix = 'authority_2020:' if kind == 'authority' else 'planning_2020:'
        db.execute('INSERT OR IGNORE INTO corpus_source_reviews VALUES(?,?,?,?)',
                   (prefix + item['item_id'], existing[0] if existing else None, None, json.dumps(judgment, ensure_ascii=False)))
        c.commit(); db.commit()
    c.close(); db.close()
    dump(folder / 'registration.json', {'at': now(), 'sources': registered,
         'semantic_validation': 'validation_not_run', 'dates': 'validation_not_run'})
    print(json.dumps({'registered_sources': len(registered), 'review': str(target)}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--review', type=Path, required=True)
    parser.add_argument('--kind', choices=['authority', 'planning'], required=True)
    parser.add_argument('--receipt', type=Path)
    args = parser.parse_args()
    with collect.task_lock():
        integrate(args.review.resolve(), args.kind, args.receipt.resolve() if args.receipt else None)
