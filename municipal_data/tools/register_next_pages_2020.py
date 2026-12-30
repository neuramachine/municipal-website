"""Register a bounded set of independently source-reviewed public HTML data."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

import collect_2020 as k
import corpus
import next_page_data_2020 as page_data
from linked_publications_2020 import queue_public_social


def register(folder):
    items = json.loads((folder / 'items.json').read_text())
    final_path = folder / 'final.json'
    final = json.loads(final_path.read_text())
    baseline = json.loads((k.OUT / 'before.json').read_text())['documents']
    results = []
    with k.task_lock():
        state = k.state_db()
        database = corpus.connect()
        for item in items:
            judgment = next(row for row in final['items'] if row['item_id'] == item['item_id'])
            if judgment['final_label'] != 'public_page_data_supported' or judgment['source'] != item:
                raise ValueError('Original page-data source contract is not independently confirmed')
            for page in item['pages']:
                source = Path(page['path'])
                candidate = Path(page['candidate_payload_path'])
                if k.digest(source) != page['sha256'] or k.digest(candidate) != page['candidate_payload_sha256']:
                    raise ValueError('Reviewed page or candidate bytes changed')
                if page_data.page_payloads(source) != json.loads(candidate.read_text()):
                    raise ValueError('Page decoder differs from reviewed source values')
                url = k.canonical(page['url'])
                row = state.execute('SELECT * FROM frontier WHERE city=? AND url=?', (item['city'], url)).fetchone()
                metadata = json.loads(row['meta']) if row else {}
                soup = BeautifulSoup(source.read_bytes(), 'html.parser')
                metadata.update(actual_media='text/html', actual_extension='.html',
                    publisher_title=soup.title.get_text(' ', strip=True) if soup.title else '',
                    source_capture_type='official_web_page_with_public_embedded_data',
                    source_context_review=str(final_path), source_context_review_item=item['item_id'],
                    public_embedded_page_data={'source_sha256': page['sha256'], 'review_path': str(final_path),
                                              'review_sha256': k.digest(final_path), 'review_item': item['item_id']})
                years, scope, clue = k.scope(metadata, url)
                metadata.update(catalog_year_strings=years, scope_status=scope, date_evidence=clue,
                                date_validation='validation_not_run', text_validation='validation_not_run')
                k.add(state, item['city'], url, 'public_page_capture', priority=13, meta=metadata)
                existing = database.execute('SELECT * FROM documents WHERE sha256=?', (page['sha256'],)).fetchone()
                if existing:
                    if existing['id'] in baseline:
                        raise ValueError('Baseline record requires a separate explicit text-update review')
                    before = folder / ('before-' + existing['id'] + '.json')
                    if not before.exists():
                        k.dump(before, {'document': dict(existing), 'pages': [dict(r) for r in database.execute(
                            'SELECT * FROM pages WHERE document_id=?', (existing['id'],))]})
                    metadata = {**json.loads(existing['metadata_json']), **metadata}
                    # Preserve the already consolidated original path/extension;
                    # the review refers to an identical saved response copy.
                    consolidated = Path(existing['source_path'])
                    if k.digest(consolidated) != page['sha256']:
                        raise ValueError('Consolidated original differs from reviewed response')
                    corpus.index_document(database, existing['id'], consolidated, item['city'], page['sha256'],
                                          metadata, 'text/html', replace_text=True)
                    document_id, status = existing['id'], 'imported_new'
                else:
                    document_id, status = None, 'ready'
                state.execute('''UPDATE frontier SET state=?,path=?,sha256=?,media=?,final_url=?,meta=?,document_id=?,error=NULL
                    WHERE city=? AND url=?''', (status, str(source), page['sha256'], 'text/html', url,
                    json.dumps(metadata, ensure_ascii=False), document_id, item['city'], url))
                pointers = page_data.discover(source, url)
                for link in pointers['links']:
                    target = k.canonical(link['url'])
                    context = {'discovery_page': url, 'source_catalog_original': str(source),
                        'source_catalog_sha256': page['sha256'], 'source_json_position': link['position'],
                        'literal_source_pointer': link['literal'], 'pointer_derivation': link['method'],
                        'publisher_link_text': link['publisher_link_text'], 'source_context_review': str(final_path),
                        'source_context_review_item': item['item_id'], 'document_type': None,
                        'date_validation': 'validation_not_run'}
                    if queue_public_social(state, item['city'], target, url, context):
                        continue
                    internal = urlsplit(target).hostname == urlsplit(url).hostname
                    file = bool(k.FILE.search(target))
                    image = bool(k.IMAGE.search(target))
                    if file or image or internal:
                        kind = 'attachment_external' if file or image else 'page'
                        k.add(state, item['city'], target, kind, priority=12, meta=context)
                    state.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?)', (item['city'], target,
                        url, link['publisher_link_text'], 'public_page_data_pointer', json.dumps(context, ensure_ascii=False)))
                database.commit()
                state.commit()
                results.append({'url': url, 'source_sha256': page['sha256'], 'state': status,
                                'document_id': document_id, 'pointers_seen': len(pointers['links'])})
                print(json.dumps(results[-1], ensure_ascii=False), flush=True)
        state.close()
        database.close()
    number = 1
    while (folder / f'registration-{number}.json').exists():
        number += 1
    k.dump(folder / f'registration-{number}.json', {'items': results, 'source_review': str(final_path),
           'text_semantics_and_dates': 'validation_not_run'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    register(parser.parse_args().folder.resolve())
