"""Capture source-bound public CMS JSON and its literal document links.

The route contract comes from saved public client code and a separate source
review. No private endpoints, preview keys, authentication or script execution
are used. Responses and publisher metadata remain unvalidated source material.
"""
import argparse
import collections
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urljoin, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

import collect_2020 as k
from linked_publications_2020 import queue_public_social


def read_original(record):
    path = Path(record['path'])
    if k.digest(path) != record['sha256']:
        raise ValueError('Original bytes changed: ' + str(path))
    return path.read_bytes()


def source(folder):
    rows = json.loads((folder / 'items.json').read_text())
    if len(rows) != 1:
        raise ValueError('One reviewed public client contract is required')
    item = rows[0]
    for record in [item['original_homepage'], item['original_script'],
                   item['original_environment'], *item['scripts']]:
        read_original(record)
    return item


def capture_folder(item):
    return Path(item['captures'][0]['path']).parent


def links(value, location='$', parent=None):
    """Retain literal JSON link fields and HTML attributes, with source position."""
    if isinstance(value, dict):
        for key, part in value.items():
            if isinstance(part, str):
                if (part.startswith(('https://', 'http://', '/')) and
                        any(token in key.lower() for token in ('url', 'link', 'image', 'icon'))):
                    yield part, location + '.' + key, value
                if '<' in part and '>' in part:
                    for tag in BeautifulSoup(part, 'html.parser').select('a[href],img[src]'):
                        pointer = tag.get('href') or tag.get('src')
                        if pointer:
                            yield pointer, location + '.' + key + '.html', value
            else:
                yield from links(part, location + '.' + key, value)
    elif isinstance(value, list):
        for index, part in enumerate(value):
            yield from links(part, f'{location}[{index}]', parent)


def resolved(item, literal):
    # This technical CMS convention is verified against its original media pipe.
    base = item['asset_base'] if literal.startswith('/media/') else item['website']
    return urljoin(base, literal)


def page_route(item, literal):
    """Use only the two route grammars in this source contract; no guessed IDs."""
    target = urlsplit(urljoin(item['website'], literal))
    if target.netloc != urlsplit(item['website']).netloc:
        return None
    if target.query or target.fragment:
        # The original resolver drops queries. Preview/query-only routes are not
        # collection targets; retain them as discovery pointers instead.
        return None
    path = target.path
    if any(unquote(part) in ('.', '..') or '/' in unquote(part) or '\\' in unquote(part)
           for part in path.split('/')):
        return None
    if re.fullmatch(r'/[^/]+/(?:content-pages|articles)/[^/]+/?', path):
        return 'ContentPage' + path
    match = re.fullmatch(r'/([^/]+)/business-units/([^/]+)/?', path)
    if match:
        return f'businessUnit/{match[2]}/he/parent/{match[1]}'
    return None


def validate_request_record(item, record):
    """Bind every saved response to an observed request, not just a shared host."""
    for seed in item['captures']:
        if (seed['url'] == record['url'] and seed.get('sha256') == record.get('sha256')
                and seed.get('request_body') == record.get('request_body')):
            return
    parent = record.get('parent')
    if not parent:
        raise ValueError('Missing original public request context')
    original = json.loads(read_original(parent))
    payload = record.get('request_body')
    if payload:
        if (record['url'] != item['api_base'] + 'Protocol/search' or
                set(payload) != {'skip', 'take'} or payload['take'] != 15 or
                not isinstance(payload['skip'], int) or payload['skip'] < 0 or
                payload['skip'] % 15 or payload['skip'] >= original['totalRecords']):
            raise ValueError('Request differs from public catalog pagination')
        seeds = [s for s in item['captures'] if s.get('request_body') == {'skip': 0, 'take': 15}]
        if len(seeds) != 1 or seeds[0]['sha256'] != parent['sha256']:
            raise ValueError('Pagination parent differs from reviewed original')
    else:
        literal = parent['literal']
        if not any(link == literal and position == parent['json_position']
                   for link, position, _ in links(original)):
            raise ValueError('Exact public page pointer absent from original parent')
        route = page_route(item, literal)
        if not route or record['url'] != item['api_base'] + route:
            raise ValueError('Request differs from original public page pointer')


def fetch(item, folder, route, name, budget, payload=None, parent=None):
    target = folder / (name + '.json')
    url = item['api_base'] + route
    if target.exists():
        old = json.loads(target.read_text())
        if old['url'] != url or old.get('request_body') != payload:
            raise ValueError('Saved request identity changed')
        if old.get('path'):
            read_original(old)
        return old
    if budget[0] <= 0:
        return None
    budget[0] -= 1
    record = {'city': item['city'], 'url': url, 'method': 'POST' if payload else 'GET',
              'request_body': payload, 'authentication': 'none', 'at': k.now(),
              'source_review_item': item['item_id'], 'parent': parent}
    data = json.dumps(payload).encode('utf-8') if payload else None
    headers = {'User-Agent': k.UA, 'Accept': 'application/json'}
    if data:
        headers['Content-Type'] = 'application/json'
    try:
        request = Request(quote(url, safe=':/?=&%'), data=data, headers=headers)
        with urlopen(request, timeout=45) as response:
            raw = response.read(25_000_001)
            if len(raw) > 25_000_000:
                raise ValueError('25 MB response guard reached')
            record.update(http_status=response.status, final_url=response.url)
        path = folder / (name + '.response')
        path.write_bytes(raw)
        record.update(path=str(path), sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
        parsed = json.loads(raw)
        record['status'] = 'saved_unvalidated' if isinstance(parsed, dict) else 'unexpected_json_shape'
    except HTTPError as exc:
        raw = exc.read(1_000_001)
        path = folder / (name + '.response')
        path.write_bytes(raw)
        record.update(status='http_failure_retained', http_status=exc.code,
                      path=str(path), sha256=hashlib.sha256(raw).hexdigest(), error=str(exc))
    except Exception as exc:
        record.update(status='fetch_failed', error=type(exc).__name__ + ': ' + str(exc))
    k.dump(target, record)
    print(json.dumps({'capture': name, 'status': record['status'], 'error': record.get('error')}), flush=True)
    time.sleep(.8)
    return record


def seed_originals(item, folder):
    for record in item['captures']:
        if not record['url'].startswith(item['api_base']):
            continue
        read_original(record)
        name = Path(record['path']).stem
        target = folder / (name + '.json')
        if not target.exists():
            k.dump(target, record)


def capture(review_folder, limit):
    item = source(review_folder)
    folder = capture_folder(item)
    folder.mkdir(exist_ok=True)
    seed_originals(item, folder)
    budget = [limit]
    # Follow the public table's actual desktop pagination, including all
    # catalog metadata. Year strings are not enough to exclude a source file.
    first = json.loads((folder / 'protocol-search-0.json').read_text())
    first_payload = json.loads(read_original(first))
    total = first_payload['totalRecords']
    for skip in range(0, total, 15):
        result = fetch(item, folder, 'Protocol/search', 'protocol-search-' + str(skip),
                       budget, {'skip': skip, 'take': 15},
                       {'path': first['path'], 'sha256': first['sha256'], 'pagination_total': total})
        if result is None:
            break

    # Breadth-first traversal of literal page links. Re-running resumes from
    # receipt files. An HTTP rejection is evidence, not permission to retry.
    pending = []
    seen = set()
    for receipt in sorted(folder.glob('*.json')):
        record = json.loads(receipt.read_text())
        if record.get('status') == 'saved_unvalidated' and record.get('path'):
            pending.append(record)
    index = 0
    while index < len(pending):
        record = pending[index]
        index += 1
        value = json.loads(read_original(record))
        for literal, position, publisher in links(value):
            route = page_route(item, literal)
            if not route or route in seen:
                continue
            seen.add(route)
            name = 'page-' + hashlib.sha256(route.encode()).hexdigest()[:20]
            parent = {'path': record['path'], 'sha256': record['sha256'],
                      'literal': literal, 'json_position': position}
            response = fetch(item, folder, route, name, budget, parent=parent)
            if response and response['status'] == 'saved_unvalidated':
                pending.append(response)
    print(json.dumps({'capture_complete': True, 'new_requests': limit-budget[0],
                      'source_catalog_total': total, 'coverage_complete': False}), flush=True)


def register(review_folder):
    item = source(review_folder)
    final = json.loads((review_folder / 'final.json').read_text())
    approved = next(r for r in final['items'] if r['item_id'] == item['item_id'])
    if approved['final_label'] != 'public_api_context_supported':
        raise ValueError('Independent source-context validation is not complete')
    if approved['source'] != item:
        raise ValueError('Source contract changed since independent validation')
    folder = capture_folder(item)
    counts = collections.Counter()
    with k.task_lock():
        connection = k.state_db()
        for receipt in sorted(folder.glob('*.json')):
            record = json.loads(receipt.read_text())
            if record.get('status') != 'saved_unvalidated' or not record.get('path'):
                continue
            validate_request_record(item, record)
            value = json.loads(read_original(record))
            metadata = {'source_capture_type': 'public_ui_json_response',
                'text_extent': 'Verbatim public JSON response, not rendered webpage or accepted semantic extraction.',
                'source_context_review': str(review_folder / 'final.json'),
                'source_context_review_item': item['item_id'], 'document_type': None,
                'date_validation': 'validation_not_run', 'source_catalog_original': record['path'],
                'source_catalog_sha256': record['sha256'], 'discovery_page': record['url']}
            # POST result pages share one request URL. Preserve them as catalog
            # evidence; only their linked originals become document records.
            if not record.get('request_body'):
                content = value.get('content') or {}
                seo = value.get('seoData') or {}
                metadata.update(publisher_title=seo.get('title') or content.get('title') or '',
                                actual_media='application/json', actual_extension='.json')
                years, status, clue = k.scope(metadata, record['url'])
                metadata.update(catalog_year_strings=years, scope_status=status, date_evidence=clue)
                url = k.canonical(record['url'])
                k.add(connection, item['city'], url, 'public_api_capture', priority=13, meta=metadata)
                connection.execute("""UPDATE frontier SET state='ready',path=?,sha256=?,media=?,final_url=?,checked_at=?,meta=?
                    WHERE city=? AND url=? AND state='pending'""", (record['path'], record['sha256'],
                    'application/json', record.get('final_url', record['url']), record['at'],
                    json.dumps(metadata, ensure_ascii=False), item['city'], url))
                counts['new_json_pages_ready'] += connection.execute('SELECT changes()').fetchone()[0]
            for literal, position, publisher in links(value):
                target = resolved(item, literal)
                if not target.startswith(('https://', 'http://')):
                    continue
                context = dict(source_context_review=str(review_folder / 'final.json'),
                    source_context_review_item=item['item_id'], document_type=None,
                    date_validation='validation_not_run', source_catalog_original=record['path'],
                    source_catalog_sha256=record['sha256'], discovery_page=record['url'],
                    source_json_position=position,
                    publisher_link_text=publisher.get('title') or publisher.get('name') or '',
                    catalog_date=publisher.get('date') or publisher.get('dateTime'),
                    publisher_catalog_category=publisher.get('subCategory'), literal_source_pointer=literal)
                if k.FILE.search(target) or k.IMAGE.search(target):
                    existed = connection.execute('SELECT 1 FROM frontier WHERE city=? AND url=?',
                                                 (item['city'], k.canonical(target))).fetchone()
                    k.add(connection, item['city'], target, 'attachment_external', priority=9, meta=context)
                    counts['new_file_pointers'] += int(existed is None)
                    kind = 'public_catalog_file'
                else:
                    if queue_public_social(connection, item['city'], target, record['url'], context):
                        counts['public_facebook_references_seen'] += 1
                        continue
                    kind = 'external_page'
                connection.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?)',
                    (item['city'], k.canonical(target), record['url'], context['publisher_link_text'],
                     kind, json.dumps(context, ensure_ascii=False)))
                counts['literal_links_seen'] += 1
            connection.commit()
        connection.close()
    number = 1
    while (folder / f'registration-{number}.json').exists():
        number += 1
    result = {'counts': dict(counts), 'source_review': str(review_folder / 'final.json'),
              'individual_document_labels': 'validation_not_run', 'coverage_complete': False}
    k.dump(folder / f'registration-{number}.json', result)
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['capture', 'register'])
    parser.add_argument('review_folder', type=Path)
    parser.add_argument('--limit', type=int, default=200)
    args = parser.parse_args()
    if args.action == 'capture':
        capture(args.review_folder.resolve(), args.limit)
    else:
        register(args.review_folder.resolve())
