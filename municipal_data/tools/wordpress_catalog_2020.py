"""Capture advertised, anonymous WordPress publication catalogs with receipts.

Only posts, pages and media are considered. The exact route and read parameters
must occur in the saved public API index. Dates are publisher claims, not labels.
The first responses require source review before pagination or link admission.
"""
import argparse
import collections
import hashlib
import json
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit, urljoin, parse_qsl
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

import collect_2020 as k

FOLDER = k.OUT / 'wordpress_catalogs_1'
NAMES = ('posts', 'pages', 'media')


def original(record):
    raw = Path(record['path']).read_bytes()
    if hashlib.sha256(raw).hexdigest() != record['sha256']:
        raise ValueError('Original changed: ' + record['path'])
    return raw


def route_url(item, page=1):
    root = json.loads(original(item['api_index']))
    route = root['routes']['/wp/v2/' + item['collection']]
    literal = route['_links']['self'][0]['href']
    if literal != item['route'] or urlsplit(literal).netloc != urlsplit(item['api_index']['url']).netloc:
        raise ValueError('Route is not bound to the original public index')
    args = next(e['args'] for e in route['endpoints'] if e['methods'] == ['GET'])
    if (args['context']['default'] != 'view' or 'view' not in args['context']['enum']
            or args['per_page']['maximum'] < 100 or args['page']['minimum'] != 1
            or not isinstance(page, int) or page < 1):
        raise ValueError('Unsupported public read/pagination contract')
    return literal + '?' + urlencode({'context': 'view', 'per_page': 100, 'page': page})


def capture(item, page=1):
    """One anonymous GET; saved rejections are never silently retried."""
    folder = FOLDER / k.slug(item['city'])
    folder.mkdir(exist_ok=True)
    key = item['collection'] + '-' + str(page)
    receipt = folder / (key + '.json')
    url = route_url(item, page)
    if receipt.exists():
        old = json.loads(receipt.read_text())
        if old['url'] != url:
            raise ValueError('Saved request identity differs')
        if old.get('path'):
            original(old)
        return old
    record = {'item_id': item['item_id'], 'city': item['city'], 'collection': item['collection'],
              'url': url, 'page': page, 'at': k.now(), 'method': 'GET',
              'authentication': 'none', 'source_status': 'unvalidated_capture'}
    request = Request(url, headers={'User-Agent': k.UA, 'Accept': 'application/json'})
    try:
        try:
            response = urlopen(request, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read(25_000_001)
            if len(raw) > 25_000_000:
                raise ValueError('25 MB response guard reached')
            record.update(http_status=response.code, final_url=response.url,
                          headers={key.lower(): value for key, value in response.headers.items()
                                   if key.lower() in ('content-type', 'link', 'x-wp-total', 'x-wp-totalpages')})
        path = folder / (key + '.response')
        with path.open('xb') as stream:
            stream.write(raw)
        record.update(path=str(path), sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
        if record['http_status'] != 200:
            record['error'] = 'HTTP ' + str(record['http_status'])
        else:
            data = json.loads(raw)
            if not isinstance(data, list):
                raise ValueError('Publication catalog response is not a list')
            record['records'] = len(data)
    except Exception as error:
        record['error'] = type(error).__name__ + ': ' + str(error)
    k.dump(receipt, record)
    print(json.dumps({key: record.get(key) for key in ('item_id', 'city', 'collection', 'page', 'http_status', 'records', 'error')}, ensure_ascii=False), flush=True)
    time.sleep(.8)
    return record


def seed():
    FOLDER.mkdir(exist_ok=False)
    c = sqlite3.connect(k.STATE.as_uri() + '?mode=ro', uri=True)
    c.row_factory = sqlite3.Row
    items = []
    for row in c.execute("SELECT * FROM frontier WHERE state='unsupported_retained' AND url LIKE '%/wp-json/' ORDER BY city"):
        index = {name: row[name] for name in ('url', 'path', 'sha256')}
        data = json.loads(original(index))
        metadata = json.loads(row['meta'])
        parent = c.execute('SELECT url,final_url,path,sha256 FROM frontier WHERE city=? AND url=?',
                           (row['city'], metadata['discovery_page'])).fetchone()
        if parent is None:
            raise ValueError('Missing original discovery page')
        original(dict(parent))
        for name in NAMES:
            item = {'item_id': 'WP' + str(len(items) + 1).zfill(2), 'city': row['city'],
                    'collection': name, 'original_parent': dict(parent), 'api_index': index,
                    'parent_pointer_evidence': metadata.get('embedded_url_evidence'),
                    'route': data['routes']['/wp/v2/' + name]['_links']['self'][0]['href']}
            route_url(item)
            items.append(item)
    c.close()
    # Save stable identifiers before the first network request.
    k.dump(FOLDER / 'items.json', items)
    for item in items:
        capture(item)


def reviewed_items():
    final = json.loads((FOLDER / 'final.json').read_text())
    supported = {r['item_id'] for r in final['items']
                 if r['final_label'] == 'public_read_catalog_supported'}
    for item in json.loads((FOLDER / 'review-items.json').read_text()):
        if item['item_id'] not in supported:
            continue
        original(item['original_parent'])
        original(item['api_index'])
        first = item['first_capture']
        if k.digest(first['receipt']) != first['receipt_sha256']:
            raise ValueError('Reviewed receipt changed')
        record = json.loads(Path(first['receipt']).read_text())
        if record['sha256'] != first['response_sha256'] or record['path'] != first['response_path']:
            raise ValueError('Reviewed response identity differs')
        original(record)
        yield item


def pagination():
    summary = []
    for item in reviewed_items():
        page, seen, total = 1, set(), 0
        discrepancies = []
        while True:
            # The bounded next-page cursor can advance beyond the last request.
            # Report observed requests, not that unrequested continuation cursor.
            last_requested_page = page
            record = capture(item, page)
            if record.get('error'):
                discrepancies.append(record['error'])
                break
            rows = json.loads(original(record))
            ids = [r['id'] for r in rows]
            if len(set(ids)) != len(ids) or seen.intersection(ids):
                discrepancies.append('Repeated source record IDs across catalog pages')
            seen.update(ids)
            total += len(rows)
            header = record['headers'].get('link', '')
            next_links = re.findall(r'<([^>]+)>;\s*rel="next"', header)
            if not next_links:
                reported_pages = int(record['headers'].get('x-wp-totalpages', 0))
                reported_total = int(record['headers'].get('x-wp-total', -1))
                if reported_pages > page or reported_total != total:
                    discrepancies.append('Delivered records/pagination do not match reported totals')
                break
            # Follow only the exact advertised next-page link. Never enumerate
            # guessed IDs, private contexts or additional route families.
            if len(next_links) != 1 or next_links[0] != route_url(item, page + 1):
                raise ValueError('Next-page link differs from reviewed public route')
            page += 1
            if page > 100:
                discrepancies.append('100-page bounded catalog guard reached')
                break
        summary.append({'item_id': item['item_id'], 'city': item['city'],
                        'collection': item['collection'], 'catalog_pages': last_requested_page,
                        'delivered_records': total, 'distinct_record_ids': len(seen),
                        'discrepancies': discrepancies,
                        'municipal_coverage_complete': False})
    output = FOLDER / 'pagination.json'
    if output.exists():
        raise ValueError('Preserve earlier pagination evidence')
    k.dump(output, {'at': k.now(), 'items': summary,
                    'scope': 'Catalog delivery counts, not publication-date or completeness validation.'})


def literal_links(record):
    """Return only original JSON URL fields and rendered HTML attributes."""
    for field in ('link', 'source_url'):
        literal = record.get(field)
        if isinstance(literal, str) and literal:
            yield literal, field
    for field in ('content', 'excerpt', 'description', 'caption'):
        value = record.get(field)
        if not isinstance(value, dict) or value.get('protected'):
            continue
        rendered = value.get('rendered')
        if not isinstance(rendered, str):
            continue
        soup = BeautifulSoup(rendered, 'html.parser')
        for node in soup.select('a[href],img[src],iframe[src],embed[src],object[data]'):
            for attr in ('href', 'src', 'data'):
                if node.get(attr):
                    yield node[attr], field + '.rendered:' + node.name + '[' + attr + ']'


def discover():
    output = FOLDER / 'pointers.json'
    if output.exists():
        raise ValueError('Preserve earlier discovery evidence')
    pointers, seen = [], set()
    for item in reviewed_items():
        folder = FOLDER / k.slug(item['city'])
        for receipt in sorted(folder.glob(item['collection'] + '-*.json')):
            cap = json.loads(receipt.read_text())
            if cap.get('error'):
                continue
            if cap['url'] != route_url(item, cap['page']):
                raise ValueError('Capture route mismatch')
            for index, record in enumerate(json.loads(original(cap))):
                if record.get('status') != ('inherit' if item['collection'] == 'media' else 'publish'):
                    continue
                if record.get('content', {}).get('protected'):
                    continue
                for literal, field in literal_links(record):
                    url = urljoin(record.get('link') or item['api_index']['url'], literal)
                    if urlsplit(url).scheme not in ('http', 'https'):
                        continue
                    url = k.canonical(url)
                    key = (item['city'], url, str(receipt), record['id'], field)
                    if key in seen:
                        continue
                    seen.add(key)
                    pointers.append({'city': item['city'], 'url': url, 'literal': literal,
                        'publisher_link_text': BeautifulSoup(record.get('title', {}).get('rendered', ''), 'html.parser').get_text(' ', strip=True),
                        'publisher_record_id': record['id'], 'publisher_date': record.get('date'),
                        'publisher_modified': record.get('modified'), 'publisher_mime_type': record.get('mime_type'),
                        'discovery_page': cap['url'], 'json_position': f'$[{index}].' + field,
                        'source_record_index': index, 'source_field': field,
                        'source_catalog_path': cap['path'], 'source_catalog_sha256': cap['sha256'],
                        'source_receipt': str(receipt), 'source_review_item': item['item_id'],
                        'source_review': str(FOLDER / 'final.json'),
                        'document_type': None, 'date_validation': 'validation_not_run',
                        'catalog_provenance': 'reviewed_public_catalog_literal_unvalidated_document'})
    k.dump(output, {'at': k.now(), 'items': pointers})
    print(json.dumps({'pointers': len(pointers), 'distinct_city_urls': len({(p['city'], p['url']) for p in pointers}), 'output': str(output)}))


def register():
    """Queue bounded, source-bound pointers; never index catalog JSON as prose."""
    from html.parser import HTMLParser
    from linked_publications_2020 import queue_public_social

    class Attributes(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.values = []

        def handle_starttag(self, tag, attrs):
            self.values.extend((tag, key, value) for key, value in attrs)

    output = FOLDER / 'registration.json'
    if output.exists():
        raise ValueError('Preserve earlier registration evidence')
    reviewed = {i['item_id']: i for i in reviewed_items()}
    cache, counts, changes = {}, collections.Counter(), []
    with k.task_lock():
        c = k.state_db()
        for pointer in json.loads((FOLDER / 'pointers.json').read_text())['items']:
            item = reviewed[pointer['source_review_item']]
            key = pointer['source_receipt']
            if key not in cache:
                cap = json.loads(Path(key).read_text())
                if cap['url'] != route_url(item, cap['page']) or cap.get('error'):
                    raise ValueError('Catalog receipt route differs')
                cache[key] = (cap, json.loads(original(cap)))
            cap, data = cache[key]
            if (cap['sha256'] != pointer['source_catalog_sha256'] or
                    cap['path'] != pointer['source_catalog_path']):
                raise ValueError('Pointer source differs')
            record = data[pointer['source_record_index']]
            if record['id'] != pointer['publisher_record_id']:
                raise ValueError('Source record identity differs')
            field = pointer['source_field']
            if ':' not in field:
                if record[field] != pointer['literal']:
                    raise ValueError('Literal JSON field differs')
            else:
                name, selector = field.split(':', 1)
                parser = Attributes()
                parser.feed(record[name.split('.')[0]]['rendered'])
                match = re.fullmatch(r'(\w+)\[(\w+)\]', selector)
                if not match or (match[1], match[2], pointer['literal']) not in parser.values:
                    raise ValueError('Original HTML attribute does not support pointer')
            target = k.canonical(urljoin(record.get('link') or item['api_index']['url'], pointer['literal']))
            if target != pointer['url']:
                raise ValueError('Literal target resolution differs')
            counts['original_literal_checks'] += 1
            city = pointer['city']
            host = urlsplit(target).hostname or ''
            hosts = json.loads(c.execute('SELECT hosts FROM authorities WHERE city=?', (city,)).fetchone()[0])
            internal = any(host == h or host.endswith('.' + h) for h in hosts)
            meta = {**pointer, 'literal_source_check': 'JSON fields checked directly; HTML attributes independently checked with stdlib HTMLParser',
                    'publisher_ownership': 'not_inferred_from_municipal_reference'}
            if queue_public_social(c, city, target, cap['url'], meta):
                counts['social_pointers'] += 1
                continue
            isfile, isimage = bool(k.FILE.search(target)), bool(k.IMAGE.search(target))
            kind = ('file' if internal else 'attachment_external') if isfile else 'image' if isimage and internal else 'page' if internal else 'external_page'
            c.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?)',
                      (city, target, cap['url'], pointer['publisher_link_text'], kind, json.dumps(meta, ensure_ascii=False)))
            if k.ASSET.search(target) or any(key.casefold() in {'logout', 'delete', 'remove', 'unsubscribe', 'action'} for key, _ in parse_qsl(urlsplit(target).query)):
                counts['technical_asset_or_action_pointer_only'] += 1
                continue
            if not internal and not isfile:
                counts['external_pointer_only'] += 1
                continue
            before = c.execute('SELECT state FROM frontier WHERE city=? AND url=?', (city, target)).fetchone()
            k.add(c, city, target, kind, depth=2, priority=12 if isfile else 24 if isimage else 18, meta=meta)
            after = c.execute('SELECT state FROM frontier WHERE city=? AND url=?', (city, target)).fetchone()
            if before is None:
                counts['new_' + (after[0] if after else 'not_queued')] += 1
                changes.append({'city': city, 'url': target, 'kind': kind, 'state': after[0] if after else None})
            else:
                counts['existing_pointers_preserved'] += 1
            c.commit()
        c.commit()
        c.close()
    k.dump(output, {'at': k.now(), 'counts': counts, 'changes': changes,
                    'document_rows_added': 0, 'individual_document_validation': 'validation_not_run'})
    print(json.dumps({'counts': counts, 'output': str(output)}))


def download_targets(mode='files', workers=None):
    """Capture a frozen subset of literal targets, with per-response resume."""
    kinds, prefix, worker_limit = {'files': (('file', 'attachment_external'), 'WF', 2),
                                   'pages': (('page',), 'WC', 1),
                                   'images': (('image',), 'WI', 1)}[mode]
    # A caller can reduce concurrency to share the collection's network limit.
    # This never raises the existing per-mode ceiling.
    workers = worker_limit if workers is None else workers
    if not isinstance(workers, int) or not 1 <= workers <= worker_limit:
        raise ValueError('Worker count exceeds the bounded mode limit')
    folder = FOLDER / (mode + '_1')
    folder.mkdir(exist_ok=True)
    targets_path = folder / 'targets.json'
    if targets_path.exists():
        targets = json.loads(targets_path.read_text())['items']
    else:
        # Registration already checked every original JSON/HTML pointer. Freeze
        # the exact pending subset so an interrupted capture cannot renumber it.
        assert (FOLDER / 'registration.json').is_file()
        c = sqlite3.connect(k.STATE.as_uri() + '?mode=ro', uri=True)
        c.row_factory = sqlite3.Row
        targets, seen = [], set()
        for pointer in json.loads((FOLDER / 'pointers.json').read_text())['items']:
            key = (pointer['city'], pointer['url'])
            if key in seen:
                continue
            seen.add(key)
            row = c.execute("SELECT * FROM frontier WHERE city=? AND url=? AND kind IN (" + ','.join('?' for _ in kinds) + ") AND state IN ('pending','delta_pending')", (*key, *kinds)).fetchone()
            if row is not None:
                targets.append({'item_id': prefix + str(len(targets) + 1).zfill(3),
                                'row': dict(row), 'pointer': pointer})
        c.close()
        # Alternate municipalities in newly frozen queues. Each municipality's
        # source order is preserved; existing queues keep their IDs and order.
        groups = collections.defaultdict(collections.deque)
        for target in targets:
            groups[target['row']['city']].append(target)
        targets = []
        while groups:
            for city in list(groups):
                target = groups[city].popleft()
                target['item_id'] = prefix + str(len(targets) + 1).zfill(3)
                targets.append(target)
                if not groups[city]:
                    del groups[city]
        k.dump(targets_path, {'at': k.now(), 'items': targets,
                             'order': 'Municipality rotation; original order within each municipality.'})

    def work(target):
        path = folder / (target['item_id'] + '.json')
        if path.exists():
            old = json.loads(path.read_text())
            if old['target'] != target:
                raise ValueError('Resumed target changed')
            if old.get('result', {}).get('path'):
                original(old['result'])
            return old
        pointer = target['pointer']
        original({'path': pointer['source_catalog_path'], 'sha256': pointer['source_catalog_sha256']})
        row, result, error = k.fetch(target['row'])
        record = {'at': k.now(), 'target': target, 'result': result, 'error': error,
                  'request_context': 'Anonymous read using the existing bounded collector; no credentials.'}
        k.dump(path, record)
        print(json.dumps({'item_id': target['item_id'], 'city': row['city'], 'captured': bool(result), 'error': error}), flush=True)
        time.sleep(.8)
        return record

    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = list(pool.map(work, targets))
    output = folder / 'captures.json'
    if not output.exists():
        k.dump(output, {'at': k.now(), 'items': records})
    print(json.dumps({'mode': mode, 'targets': len(records), 'successful': sum(not r['error'] for r in records),
                      'failed': sum(bool(r['error']) for r in records)}))


def snapshot_downloads(mode='files', part=1, limit=1000):
    """Freeze completed response receipts while other downloads continue.

    Earlier parts must be registered first. Snapshotting does not write either
    database, make a request, or invent a replacement for a missing receipt.
    """
    if mode not in ('files', 'pages', 'images') or part < 1 or limit < 1:
        raise ValueError('Invalid completed-download snapshot request')
    folder = FOLDER / (mode + '_1')
    output = folder / f'captures-part-{part}.json'
    if output.exists():
        raise ValueError('Preserve the earlier frozen download part')
    earlier = set()
    for number in range(1, part):
        previous = folder / f'captures-part-{number}.json'
        if not previous.is_file() or not (folder / f'registration-part-{number}.json').is_file():
            raise ValueError('Register earlier frozen parts before making another')
        earlier.update(r['target']['item_id'] for r in json.loads(previous.read_text())['items'])
    records = []
    for target in json.loads((folder / 'targets.json').read_text())['items']:
        if target['item_id'] in earlier:
            continue
        path = folder / (target['item_id'] + '.json')
        if not path.is_file():
            continue
        try:
            record = json.loads(path.read_text())
        except json.JSONDecodeError:
            # The capture worker may still be writing this receipt. Its next
            # snapshot can include it once the complete original is available.
            continue
        if record['target'] != target:
            raise ValueError('Completed receipt differs from frozen target')
        if record.get('result', {}).get('path'):
            original(record['result'])
        records.append(record)
        if len(records) >= limit:
            break
    if not records:
        raise ValueError('No new completed response receipts to register')
    k.dump(output, {'at': k.now(), 'items': records,
                    'scope': 'Completed captures in frozen target order; no missing request, retry, date or content inference.'})
    print(json.dumps({'part': part, 'completed_captures': len(records), 'output': str(output)}))


def register_downloads(mode='files', part=None):
    folder = FOLDER / (mode + '_1')
    if part is not None and (not isinstance(part, int) or part < 1):
        raise ValueError('Invalid frozen download part')
    suffix = '' if part is None else '-part-' + str(part)
    manifest = folder / ('captures' + suffix + '.json')
    output = folder / ('registration' + suffix + '.json')
    if output.exists():
        raise ValueError('Preserve earlier response registration')
    # Recheck the original reviewed catalogs before admitting downloaded bytes.
    reviewed = {i['item_id']: i for i in reviewed_items()}
    counts, rows = collections.Counter(), []
    with k.task_lock():
        c = k.state_db()
        for cap in json.loads(manifest.read_text())['items']:
            target = cap['target']
            capture_receipt = folder / (target['item_id'] + '.json')
            if json.loads(capture_receipt.read_text()) != cap:
                raise ValueError('Frozen part differs from original response receipt')
            capture_sha256 = k.digest(capture_receipt)
            pointer = target['pointer']
            item = reviewed[pointer['source_review_item']]
            receipt = json.loads(Path(pointer['source_receipt']).read_text())
            assert receipt['url'] == route_url(item, receipt['page'])
            assert receipt['sha256'] == pointer['source_catalog_sha256']
            data = json.loads(original(receipt))
            source = data[pointer['source_record_index']]
            assert source['id'] == pointer['publisher_record_id']
            assert (pointer['literal'], pointer['source_field']) in set(literal_links(source))
            assert k.canonical(urljoin(source.get('link') or item['api_index']['url'], pointer['literal'])) == target['row']['url']
            result, error = cap['result'], cap['error']
            if result:
                original(result)
                assert Path(result['path']).stat().st_size == result['bytes']
            row = dict(c.execute('SELECT * FROM frontier WHERE city=? AND url=?',
                                 (target['row']['city'], target['row']['url'])).fetchone())
            before = row['state']
            previous_metadata = json.loads(row['meta'])
            already_registered = previous_metadata.get('download_capture_receipt_sha256') == capture_sha256
            metadata = {**previous_metadata, **pointer, 'capture_manifest': str(manifest),
                        'download_capture_receipt': str(capture_receipt),
                        'download_capture_receipt_sha256': capture_sha256}
            row['meta'] = json.dumps(metadata, ensure_ascii=False)
            if already_registered:
                if row['sha256'] != result.get('sha256') or row['path'] != result.get('path'):
                    raise ValueError('Previously registered original response changed')
                state = before
            elif before in ('imported_new', 'duplicate_bytes') and row['sha256'] == result.get('sha256'):
                state = before
            else:
                if error:
                    state = 'fetch_failed'
                else:
                    state, metadata = k.process(c, row, result)
                c.execute('UPDATE frontier SET state=?,attempts=attempts+1,path=?,sha256=?,media=?,final_url=?,error=?,checked_at=?,meta=? WHERE city=? AND url=?',
                          (state, result.get('path'), result.get('sha256'), result.get('media'), result.get('final_url'), error, cap['at'], json.dumps(metadata, ensure_ascii=False), row['city'], row['url']))
            c.execute('INSERT INTO receipts(city,url,status,at,payload) VALUES(?,?,?,?,?)',
                      (row['city'], row['url'], state, k.now(), json.dumps(cap, ensure_ascii=False)))
            c.commit()
            counts[state] += 1
            rows.append({'item_id': target['item_id'], 'city': row['city'], 'url': row['url'], 'before': before, 'state': state, 'error': error})
        c.close()
    k.dump(output, {'at': k.now(), 'counts': counts, 'items': rows,
                    'date_and_text_validation': 'validation_not_run'})
    print(json.dumps({'registered': len(rows), 'states': counts}))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['seed', 'paginate', 'discover', 'register',
                                     'download-files', 'register-files', 'download-pages',
                                     'register-pages', 'download-images', 'register-images'])
    p.add_argument('--workers', type=int, choices=(1, 2), default=None)
    a = p.parse_args()
    if a.action == 'seed':
        seed()
    elif a.action == 'paginate':
        pagination()
    elif a.action == 'discover':
        discover()
    elif a.action == 'register':
        register()
    elif a.action.startswith('download-'):
        download_targets(a.action.removeprefix('download-'), workers=a.workers)
    else:
        register_downloads(a.action.removeprefix('register-'))
