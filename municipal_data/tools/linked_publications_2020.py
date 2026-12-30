"""Download exact external publication links found on saved municipal pages.

This never admits an entire shared publisher host or indexes a response. Original
parent links and response bytes are retained for a separate source review.
"""
import argparse
import collections
import hashlib
import json
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
import collect_2020 as k

OUT = k.OUT / 'external_publications'


def queue_public_social(c, city, target, parent, evidence):
    """Retain public Facebook references without inferring account ownership."""
    host = (urlsplit(target).hostname or '').lower()
    if host != 'facebook.com' and not host.endswith('.facebook.com'):
        return False
    if any(part in target for part in ['sharer', 'dialog/', 'plugins/']):
        return False
    target = k.canonical(target)
    c.execute('INSERT OR IGNORE INTO social(city,url,parent) VALUES(?,?,?)', (city, target, parent))
    c.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?)',
              (city, target, parent, '', 'public_facebook_reference', json.dumps(evidence, ensure_ascii=False)))
    return True


def capture(manifest, limit, retry_binding=False):
    folder = OUT / 'captures'
    folder.mkdir(exist_ok=True)
    groups = collections.defaultdict(list)
    for row in json.loads(manifest.read_text()):
        groups[row['city']].append(row)
    # Rotate municipalities rather than finishing one large mailing archive first.
    rows = [row for turn in range(max(map(len, groups.values()), default=0))
            for city in sorted(groups) for row in groups[city][turn:turn+1]]
    known = {}
    for receipt in OUT.glob('EP*.receipt.json'):
        item = json.loads(receipt.read_text())
        if item.get('source_url') and item.get('city'):
            known[(item['city'], k.canonical(item['source_url']))] = (receipt, item)
    parents = {}
    done = 0
    for row in rows:
        name = k.slug(row['city']) + '-' + hashlib.sha256(row['url'].encode()).hexdigest()[:16]
        receipt = folder / (name + '.json')
        previous_binding = None
        if receipt.exists():
            old = json.loads(receipt.read_text())
            if not (retry_binding and old.get('status') == 'fetch_or_binding_failed'
                    and old.get('error') == 'AssertionError: Exact original parent anchor not found'):
                continue
            history = folder / 'binding_history'
            history.mkdir(exist_ok=True)
            previous_binding = history / receipt.name
            if previous_binding.exists():
                raise ValueError('Binding repair already attempted: ' + name)
            k.dump(previous_binding, old)
        record = {**row, 'at': k.now(), 'manifest': str(manifest),
                  'content_validation': 'not_run', 'status': 'pending',
                  'prior_binding_attempt': str(previous_binding) if previous_binding else None}
        try:
            parent = Path(row['parent_path'])
            key = (str(parent), row['parent_sha256'])
            if key not in parents:
                assert k.digest(parent) == row['parent_sha256'], 'Parent bytes changed'
                soup = BeautifulSoup(parent.read_bytes(), 'html.parser')
                base = k.document_base(soup, row['discovery_page'])
                parents[key] = {k.canonical(urljoin(base, a['href'])): {'kind': 'html_anchor'}
                                for a in soup.select('a[href]')
                                if a['href'].startswith(('http:', 'https:', '/', './', '../'))}
                embedded, _ = k.embedded_urls(soup)
                for literal, evidence in embedded.items():
                    parents[key].setdefault(k.canonical(urljoin(base, literal)),
                                           {'kind': 'serialized_literal_url', 'evidence': evidence})
            assert k.canonical(row['url']) in parents[key], 'Exact original parent anchor not found'
            record['parent_link_check'] = {'hash_match': True,
                'reference': parents[key][k.canonical(row['url'])]}
            prior = known.get((row['city'], k.canonical(row['url'])))
            if prior:
                previous_path, previous = prior
                record.update(status=previous['status'], previous_receipt=str(previous_path),
                              response=previous.get('response'), error=previous.get('error'))
            else:
                path = folder / (name + '.response')
                try:
                    response = urlopen(Request(row['url'], headers={'User-Agent': k.UA}), timeout=30)
                except HTTPError as error:
                    # Retain the server's failure body too; it is not a document.
                    response = error
                with response:
                    raw = response.read(25_000_001)
                    if len(raw) > 25_000_000:
                        raise ValueError('25MB response guard; no truncated original accepted')
                    path.write_bytes(raw)
                    record['response'] = {'path': str(path), 'sha256': k.digest(path),
                        'bytes': len(raw), 'final_url': response.url, 'http_status': response.status,
                        'media': response.headers.get_content_type()}
                    record['status'] = 'saved_unvalidated' if response.status == 200 else 'http_failure_retained'
                time.sleep(.8)
        except Exception as error:
            record.update(status='fetch_or_binding_failed', error=type(error).__name__ + ': ' + str(error))
        k.dump(receipt, record)
        done += 1
        print(json.dumps({'city': row['city'], 'status': record['status'],
                          'receipt': str(receipt), 'error': record.get('error')}, ensure_ascii=False), flush=True)
        if done >= limit:
            break


def register_reviewed(review_path):
    """Admit reviewed exact pages; shared publishing hosts stay outside the crawl."""
    review = json.loads(review_path.read_text())
    with k.task_lock():
        c = k.state_db()
        db = k.connect()
        registrations = []
        for item in review['items']:
            source = item['source']
            response = source.get('response')
            if response and k.digest(Path(response['path'])) != source['source_sha256']:
                raise ValueError('Reviewed original changed: ' + item['item_id'])
            if k.digest(Path(source['parent_path'])) != source['parent_sha256']:
                raise ValueError('Reviewed municipal parent changed: ' + item['item_id'])
            did = db.execute('SELECT id FROM documents WHERE sha256=?',
                             (source.get('source_sha256'),)).fetchone()
            db.execute('INSERT OR IGNORE INTO corpus_source_reviews VALUES(?,?,?,?)',
                ('external_publication_2020:' + item['item_id'], did[0] if did else None,
                 1, json.dumps(item, ensure_ascii=False)))
            # The corpus includes public forms and service information too.
            # Preserve their reviewed kind so a signup page is never represented
            # as a retrieved newsletter. No form is filled or submitted.
            if item['final_label'] not in {'public_context_document', 'public_context_form'}:
                registrations.append({'item_id': item['item_id'], 'state': 'retained_outside_corpus',
                                      'reason': item['final_label']})
                continue
            assert response and response['media'] in ('text/html', 'application/xhtml+xml')
            soup = BeautifulSoup(Path(response['path']).read_bytes(), 'html.parser')
            title = soup.title.get_text(' ', strip=True) if soup.title else source['publisher_link_text']
            metadata = {'publisher_title': title, 'publisher_link_text': source['publisher_link_text'],
                'discovery_page': source['parent_url'], 'parent_original': source['parent_path'],
                'parent_sha256': source['parent_sha256'], 'actual_media': 'text/html',
                'actual_extension': '.html', 'source_capture_type': 'municipally_linked_publication',
                'source_context_review': str(review_path), 'source_context_review_item': item['item_id'],
                'source_context_kind': item['final_label'],
                'catalog_provenance': 'original_municipal_link_to_external_publication',
                'publisher_identity': 'Shared hosting service; context association only, authorship not inferred',
                'date_validation': 'validation_not_run', 'document_type': None,
                'html_visibility_validation': 'not_run',
                'html_text_limit': 'Static markup text may include hidden elements; images and browser rendering are not transcribed.'}
            years, scope, clue = k.scope(metadata, source['source_url'])
            metadata.update(catalog_year_strings=years, scope_status=scope, date_evidence=clue)
            url = k.canonical(source['source_url'])
            k.add(c, source['city'], url, 'external_publication_capture', priority=13, meta=metadata)
            c.execute("""UPDATE frontier SET state='ready',path=?,sha256=?,media=?,final_url=?,checked_at=?,meta=?
                WHERE city=? AND url=? AND state='pending'""", (response['path'], response['sha256'],
                response['media'], response['final_url'], k.now(), json.dumps(metadata, ensure_ascii=False), source['city'], url))
            # Only literal files/images linked by this reviewed publication are
            # queued. No navigation across the shared publisher host is admitted.
            base = k.document_base(soup, response['final_url'])
            for tag in soup.select('a[href],img[src],img[data-src]'):
                reference = tag.get('href') or tag.get('src') or tag.get('data-src')
                target = urljoin(base, reference)
                if not target.startswith(('https://', 'http://')):
                    continue
                if queue_public_social(c, source['city'], target, url,
                        {'source_context_review': str(review_path), 'source_context_review_item': item['item_id'],
                         'association': 'Link in reviewed public context; account authorship not inferred.'}):
                    continue
                if not (k.FILE.search(target) or k.IMAGE.search(target)):
                    continue
                child = {'discovery_page': url, 'publisher_link_text': tag.get('alt') or tag.get_text(' ', strip=True),
                    'catalog_provenance': 'reviewed_external_publication_attachment',
                    'source_context_review': str(review_path), 'source_context_review_item': item['item_id'],
                    'date_validation': 'validation_not_run', 'document_type': None}
                k.add(c, source['city'], target, 'attachment_external', priority=24, meta=child)
            registrations.append({'item_id': item['item_id'], 'state': 'ready', 'url': url})
        c.commit()
        db.commit()
        c.close()
        db.close()
        k.dump(review_path.parent / 'registration.json', {'at': k.now(), 'items': registrations})
        print(json.dumps({'publications_ready': sum(r['state'] == 'ready' for r in registrations),
                          'retained_outside_corpus': sum(r['state'] != 'ready' for r in registrations)}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--limit', type=int, default=24)
    parser.add_argument('--retry-binding', action='store_true')
    parser.add_argument('--register-reviewed', action='store_true')
    args = parser.parse_args()
    if args.register_reviewed:
        register_reviewed(args.manifest.resolve())
    else:
        capture(args.manifest.resolve(), args.limit, args.retry_binding)
