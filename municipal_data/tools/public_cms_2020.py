"""Collect public catalogs from source-reviewed municipal client applications.

Requests reproduce observed read-only UI routes, without credentials or script
execution. Catalog fields remain publisher claims. Only literal file links are
registered; a shared API host is never admitted for unrestricted crawling.
"""
import argparse
import collections
import hashlib
import json
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

import collect_2020 as k


def verified_read(path, sha):
    path = Path(path)
    if k.digest(path) != sha:
        raise ValueError('Original changed: ' + str(path))
    return path.read_bytes()


def sources(review_path):
    review = json.loads(review_path.read_text())
    for item in review['items']:
        if item['final_label'] != 'public_api_context_supported':
            continue
        source = item['source']
        for name in ['original_homepage', 'original_script']:
            original = source[name]
            verified_read(original['path'], original['sha256'])
        yield source


def fetch(folder, source, route, key, budget, seed=None):
    receipt = folder / (key + '.json')
    url = source['api_base'] + route
    if receipt.exists():
        record = json.loads(receipt.read_text())
        if record['url'] != url:
            raise ValueError('Catalog receipt identity differs')
        return record
    record = {'city': source['city'], 'source_review_item': source['item_id'],
              'url': url, 'at': k.now(), 'authentication': 'none',
              'source_validation': 'catalog fields not individually validated'}
    if seed:
        if seed['url'] != url:
            raise ValueError('Seed response URL differs')
        verified_read(seed['path'], seed['sha256'])
        record.update(status=seed['status'], path=seed['path'], sha256=seed['sha256'],
                      pagination=seed.get('pagination'), http_status=seed['http_status'],
                      reused_original=True)
    else:
        if not budget[0]:
            return None
        budget[0] -= 1
        try:
            request = Request(url, headers={'User-Agent': k.UA,
                              'Accept-Language': 'he', 'Accept': 'text/plain'})
            with urlopen(request, timeout=30) as response:
                raw = response.read(25_000_001)
                if len(raw) > 25_000_000:
                    raise ValueError('25 MB catalog guard reached')
                record.update(http_status=response.status, final_url=response.url,
                              pagination=response.headers.get('pagination'))
            path = folder / (key + '.response')
            path.write_bytes(raw)
            record.update(status='saved_unvalidated', path=str(path),
                          sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
        except HTTPError as exc:
            # Retain the actual rejection. No retry, cookie or login workaround.
            raw = exc.read(1_000_001)
            path = folder / (key + '.response')
            path.write_bytes(raw)
            record.update(status='http_failure_retained', http_status=exc.code,
                          path=str(path), sha256=hashlib.sha256(raw).hexdigest(),
                          error=str(exc))
        except Exception as exc:
            record.update(status='fetch_failed', error=type(exc).__name__ + ': ' + str(exc))
        time.sleep(.8)
    k.dump(receipt, record)
    print(json.dumps({'city': source['city'], 'catalog': key, 'status': record['status'],
                      'receipt': str(receipt), 'error': record.get('error')}), flush=True)
    return record


def data(record):
    if not record or record['status'] != 'saved_unvalidated':
        return None
    value = json.loads(verified_read(record['path'], record['sha256']))
    if not isinstance(value, list):
        raise ValueError('Unexpected public catalog shape: ' + record['url'])
    return value


def capture(review_path, limit):
    budget = [limit]
    for source in sources(review_path):
        folder = review_path.parent.parent / 'catalogs' / k.slug(source['city'])
        folder.mkdir(parents=True, exist_ok=True)
        routes = {r['literal'] for r in source['observed_public_get_routes']}
        protocol_prefix = 'PublicCmsReportProtocol/GetReportsByType?typeId=3&page='
        category_route = 'PublicCmsCategory/GetByCategory?type=4'
        reports_prefix = 'PublicCmsReportProtocol/GetReportsByCategory?catId='
        assert {protocol_prefix, category_route, reports_prefix} <= routes

        def pages(prefix, key, seed=None, suffix='&rows=10'):
            page = 1
            while True:
                record = fetch(folder, source, prefix + str(page) + suffix,
                               key + '-' + str(page), budget, seed if page == 1 else None)
                if data(record) is None:
                    return
                pagination = json.loads(record.get('pagination') or '{}')
                if pagination.get('pageNumber') != page:
                    raise ValueError('Missing/mismatched pagination: ' + record['url'])
                if not pagination.get('hasNextPage'):
                    return
                if pagination.get('pageCount', 0) <= page:
                    raise ValueError('Contradictory next-page evidence')
                page += 1

        pages(protocol_prefix, 'protocols', source['original_protocol_catalog'])
        categories = fetch(folder, source, category_route, 'report-categories', budget)
        for category in data(categories) or []:
            ident = category.get('id')
            if not isinstance(ident, int):
                raise ValueError('Non-integer source category ID')
            pages(reports_prefix + str(ident) + '&page=', 'reports-' + str(ident))
        forms_prefix = 'PublicCmsOnlineForm/GetForms?rows='
        assert forms_prefix in routes
        pages(forms_prefix + '10&page=', 'forms', suffix='')
    print(json.dumps({'capture_finished': True, 'new_requests': limit - budget[0],
                      'request_limit_reached': budget[0] == 0,
                      'coverage_complete': False}), flush=True)


def register(review_path):
    counts = collections.Counter()
    with k.task_lock():
        c = k.state_db()
        for source in sources(review_path):
            folder = review_path.parent.parent / 'catalogs' / k.slug(source['city'])
            for receipt in sorted(folder.glob('*.json')):
                if receipt.stem == 'report-categories':
                    continue
                record = json.loads(receipt.read_text())
                for item in data(record) or []:
                    attachments = list(item.get('files') or [])
                    if isinstance(item.get('file'), str) and item['file']:
                        attachments.append({'fileUrl': item['file'], 'title': item.get('title')})
                    if isinstance(item.get('outlink'), str) and item['outlink'].startswith(('https://', 'http://')):
                        # An external form link is discovery evidence, not a
                        # retrieved form or permission to submit it.
                        c.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?)',
                            (source['city'], k.canonical(item['outlink']), record['url'], item.get('title', ''),
                             'external_page', json.dumps({'source_context_review': str(review_path),
                             'source_catalog_original': record['path'], 'validation': 'discovery_only'})))
                        counts['external_form_references_seen'] += 1
                    if not attachments:
                        counts['publisher_records_without_files'] += 1
                    for attachment in attachments:
                        literal = attachment.get('fileUrl')
                        if not isinstance(literal, str) or not literal:
                            counts['attachment_without_url'] += 1
                            continue
                        # The observed client concatenates an empty asset prefix,
                        # so relative links resolve against its website origin.
                        target = urljoin(source['original_homepage']['url'], literal)
                        if not target.startswith(('https://', 'http://')):
                            counts['non_http_reference'] += 1
                            continue
                        metadata = {'discovery_page': record['url'],
                            'publisher_link_text': item.get('title', ''),
                            'catalog_date': item.get('date'),
                            'publisher_catalog_category': item.get('categoryName'),
                            'publisher_record_id': item.get('id'),
                            'publisher_attachment_id': attachment.get('id'),
                            'publisher_attachment_title': attachment.get('title'),
                            'source_catalog_original': record['path'],
                            'source_catalog_sha256': record['sha256'],
                            'source_context_review': str(review_path),
                            'source_context_review_item': source['item_id'],
                            'catalog_provenance': 'source_reviewed_public_UI_catalog',
                            'document_type': None, 'date_validation': 'validation_not_run'}
                        existed = c.execute('SELECT 1 FROM frontier WHERE city=? AND url=?',
                                            (source['city'], k.canonical(target))).fetchone()
                        k.add(c, source['city'], target, 'attachment_external', priority=9, meta=metadata)
                        counts['new_file_pointers'] += int(existed is None)
                        c.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?)',
                            (source['city'], k.canonical(target), record['url'], item.get('title', ''),
                             'public_catalog_file', json.dumps(metadata, ensure_ascii=False)))
                        counts['literal_file_links_seen'] += 1
                c.commit()
        c.close()
    number = 1
    folder = review_path.parent.parent
    while (folder / ('registration-' + str(number) + '.json')).exists():
        number += 1
    result = {'at': k.now(), 'counts': dict(counts), 'review': str(review_path),
              'coverage_complete': False, 'individual_document_labels': 'validation_not_run'}
    k.dump(folder / ('registration-' + str(number) + '.json'), result)
    print(json.dumps(result), flush=True)


def register_pages(review_path):
    """Index saved public article responses verbatim, with their source links."""
    results = []
    with k.task_lock():
        c = k.state_db()
        for source in sources(review_path):
            folder = review_path.parent.parent / 'pages' / k.slug(source['city'])
            catalog = json.loads((folder / 'articles.json').read_text())
            known = {item['id']: item for item in data(catalog)}
            for receipt in sorted(folder.glob('article-*.json')):
                record = json.loads(receipt.read_text())
                if record['status'] != 'saved_unvalidated':
                    continue
                payload = json.loads(verified_read(record['path'], record['sha256']))
                ident = payload['id']
                if ident not in known or record['url'] != source['api_base'] + 'PublicCmsPage/Get?id=' + str(ident):
                    raise ValueError('Article not linked by saved public listing')
                metadata = {'publisher_title': payload.get('title', ''),
                    'publisher_link_text': known[ident].get('title', ''),
                    'catalog_date': known[ident].get('publishDate'),
                    'discovery_page': catalog['url'], 'source_listing_original': catalog['path'],
                    'source_listing_sha256': catalog['sha256'],
                    'source_capture_type': 'public_ui_json_response',
                    'text_extent': 'Verbatim public JSON response; not a rendered webpage or accepted semantic extraction.',
                    'source_context_review': str(review_path),
                    'source_context_review_item': source['item_id'],
                    'actual_media': 'application/json', 'actual_extension': '.json',
                    'catalog_provenance': 'source_reviewed_public_UI_catalog',
                    'document_type': None, 'date_validation': 'validation_not_run'}
                years, scope, clue = k.scope(metadata, record['url'])
                metadata.update(catalog_year_strings=years, scope_status=scope, date_evidence=clue)
                url = k.canonical(record['url'])
                k.add(c, source['city'], url, 'public_api_capture', priority=13, meta=metadata)
                c.execute("""UPDATE frontier SET state='ready',path=?,sha256=?,media=?,final_url=?,checked_at=?,meta=?
                    WHERE city=? AND url=? AND state='pending'""", (record['path'], record['sha256'],
                    'application/json', record.get('final_url', record['url']), record['at'],
                    json.dumps(metadata, ensure_ascii=False), source['city'], url))
                queued = c.execute('SELECT changes()').fetchone()[0]
                # Literal linked media from the original article HTML/JSON only.
                pointers = []
                if isinstance(payload.get('imageUrl'), str):
                    pointers.append(payload['imageUrl'])
                soup = BeautifulSoup(payload.get('description') or '', 'html.parser')
                for tag in soup.select('a[href],img[src]'):
                    pointers.append(tag.get('href') or tag.get('src'))
                for pointer in pointers:
                    target = urljoin(source['original_homepage']['url'], pointer)
                    if target.startswith(('https://', 'http://')) and (k.FILE.search(target) or k.IMAGE.search(target)):
                        k.add(c, source['city'], target, 'attachment_external', priority=15,
                              meta={'discovery_page': url, 'source_context_review': str(review_path),
                                    'source_catalog_original': record['path'], 'source_catalog_sha256': record['sha256'],
                                    'catalog_provenance': 'literal_public_article_attachment',
                                    'document_type': None, 'date_validation': 'validation_not_run'})
                results.append({'city': source['city'], 'publisher_id': ident, 'new_ready': bool(queued),
                                'source_sha256': record['sha256'], 'source_url': record['url']})
                c.commit()
        c.close()
    number = 1
    target = review_path.parent.parent / ('page-registration-' + str(number) + '.json')
    while target.exists():
        number += 1
        target = target.with_name('page-registration-' + str(number) + '.json')
    k.dump(target, {'items': results, 'source_text_quality': 'validation_not_run', 'coverage_complete': False})
    print(json.dumps({'public_json_pages_ready': sum(r['new_ready'] for r in results)}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['capture', 'register', 'register-pages'])
    parser.add_argument('review', type=Path)
    parser.add_argument('--limit', type=int, default=80)
    args = parser.parse_args()
    if args.action == 'capture':
        capture(args.review.resolve(), args.limit)
    elif args.action == 'register':
        register(args.review.resolve())
    else:
        register_pages(args.review.resolve())
