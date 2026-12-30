"""Register an original legacy PPT and its explicitly partial retrieval text.

Conversion and independent page review must already exist. This command never
converts, OCRs, or replaces the original. A PDF derivative is evidence for the
retrieval text, not a replacement original or accepted financial interpretation.
"""
import argparse
import json
from pathlib import Path

import olefile

import collect_2020 as k
from corpus import connect, search_text, store_file


def checked_packet(folder):
    conversion = json.loads((folder / 'conversion.json').read_text())
    extraction = json.loads((folder / 'pdf-extraction.json').read_text())
    final = json.loads((folder / 'final.json').read_text())
    # Bind the adjudicated result to the separately preserved judgments, not
    # merely to a plausible label in a later JSON file.
    for name in ('review-items.json', 'rules.json', 'initial.json', 'independent.json'):
        if final.get('input_sha256', {}).get(name) != k.digest(folder / name):
            raise ValueError('Final review is not bound to its original inputs')
    initial = {r['item_id']: r for r in json.loads((folder / 'initial.json').read_text())['items']}
    independent = {r['item_id']: r for r in json.loads((folder / 'independent.json').read_text())['items']}
    items = json.loads((folder / 'review-items.json').read_text())['items']
    source = Path(conversion['source_path'])
    sha = conversion['source_sha256']
    if k.digest(source) != sha or extraction['original_ppt_sha256'] != sha:
        raise ValueError('Original presentation identity changed')
    with olefile.OleFileIO(source) as original:
        if not original.exists('PowerPoint Document'):
            raise ValueError('Original is not a legacy PowerPoint container')
    attempt = next(x for x in conversion['attempts'] if x['format'] == 'pdf')
    if attempt['returncode'] or attempt.get('guard') or k.digest(Path(attempt['path'])) != attempt['sha256']:
        raise ValueError('Rendering derivative is missing or changed')
    if extraction['source_pdf_sha256'] != attempt['sha256']:
        raise ValueError('Text belongs to a different rendering derivative')
    pages = [(int(page), text) for page, text in extraction['pages']]
    if not pages or [p for p, _ in pages] != list(range(1, len(pages) + 1)):
        raise ValueError('Physical slide sequence is incomplete')
    if not extraction['diagnostics']['extraction_complete']:
        raise ValueError('Reader did not finish; preserve this case for separate recovery')
    reviews = {r['item_id']: r for r in final['items']}
    ids = {r['item_id'] for r in items}
    if (len(reviews) != len(final['items']) or len(ids) != len(items)
            or set(reviews) != ids or set(initial) != ids or set(independent) != ids
            or sorted(r['page'] for r in items) != list(range(1, len(pages) + 1))):
        raise ValueError('Every physical slide needs its own completed source review')
    allowed = {'usable_for_keyword_retrieval', 'partial_text', 'missing_visible_text', 'no_visible_text'}
    for item in items:
        review = reviews[item['item_id']]
        if review.get('final_label') not in allowed or not review.get('independent_validation_label'):
            raise ValueError('Pending or unresolved source review blocks registration')
        if review.get('source') != item:
            raise ValueError('Final judgment refers to a different source item')
        first = initial[item['item_id']]['initial_label']
        second = independent[item['item_id']]['independent_validation_label']
        if review.get('initial_label') != first or review['independent_validation_label'] != second:
            raise ValueError('Final record changed an earlier judgment')
        if first == second:
            if review.get('result') != 'confirmed' or review['final_label'] != first:
                raise ValueError('Agreement was changed without source adjudication')
        else:
            if final.get('input_sha256', {}).get('adjudication.json') != k.digest(folder / 'adjudication.json'):
                raise ValueError('Disagreement lacks bound adjudication')
            adjudication = json.loads((folder / 'adjudication.json').read_text())
            adjudications = adjudication.get('items', [adjudication])
            judgments = [r for r in adjudications if r['item_id'] == item['item_id']]
            if (len(judgments) != 1 or review.get('result') not in {'confirmed', 'corrected'}
                    or review['final_label'] != judgments[0]['adjudication_label']):
                raise ValueError('Final label differs from the committed adjudication')
        if item['original_sha256'] != sha or item['render_pdf_sha256'] != attempt['sha256']:
            raise ValueError('Page review refers to another original or derivative')
        for path, expected in [(item['render_path'], item['render_sha256']),
                               (item['candidate_text_path'], item['candidate_text_sha256'])]:
            if k.digest(Path(path)) != expected:
                raise ValueError('Reviewed page or candidate text changed')
        text = pages[item['page'] - 1][1]
        if Path(item['candidate_text_path']).read_text() != text:
            raise ValueError('Registration text differs from reviewed candidate')
        # Invalid parser code points must never be silently replaced.
        text.encode('utf-8', errors='strict')
    return conversion, extraction, final, pages


def register(folder):
    if (folder / 'registration.json').exists():
        raise ValueError('Registration receipt already exists; preserve it')
    conversion, extraction, final, pages = checked_packet(folder)
    source = Path(conversion['source_path'])
    sha = conversion['source_sha256']
    url = k.canonical(conversion['source_url'])
    city = conversion['city']
    with k.task_lock():
        state, db = k.state_db(), connect()
        row = state.execute('SELECT * FROM frontier WHERE city=? AND url=?', (city, url)).fetchone()
        if not row or row['sha256'] != sha or k.digest(Path(row['path'])) != sha:
            raise ValueError('Original public acquisition binding is missing')
        existing = db.execute('SELECT id,retrieval_status FROM documents WHERE sha256=?', (sha,)).fetchone()
        if existing:
            raise ValueError('Original already registered; do not replace existing text')
        did = 'doc-' + sha[:20]
        if db.execute('SELECT 1 FROM source_urls WHERE url=?', (url,)).fetchone():
            raise ValueError('Source URL already belongs to another corpus record')
        meta = json.loads(row['meta'])
        years, scope, clue = k.scope(meta, url)
        meta.update(source_url=url, source_urls=[url], final_url=row['final_url'],
                    retrieved_at=row['checked_at'], acquisition_collection='expansion_2020',
                    source_capture_type='original_ppt_with_reviewed_pdf_derivative',
                    actual_media='application/vnd.ms-powerpoint', actual_extension='.ppt',
                    scope_status=scope, catalog_year_strings=years, date_evidence=clue,
                    text_validation='validation_not_run',
                    retrieval_text_extent='Native text from original-derived PDF only; missing slide text remains empty',
                    derivative_extraction=str(folder / 'pdf-extraction.json'),
                    derivative_extraction_sha256=k.digest(folder / 'pdf-extraction.json'),
                    conversion_record=str(folder / 'conversion.json'),
                    conversion_record_sha256=k.digest(folder / 'conversion.json'),
                    page_source_review=str(folder / 'final.json'),
                    page_source_review_sha256=k.digest(folder / 'final.json'),
                    source_review_limit='Keyword retrieval only; financial meaning, dates and complete transcription not accepted')
        original = store_file(source, city, meta, sha, '.ppt')
        text_pages = sum(bool(text.strip()) for _, text in pages)
        status = 'partial_native_text' if text_pages < len(pages) else 'native_text_indexed'
        db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (did, city, str(original), sha, len(pages), text_pages, sum(len(t) for _, t in pages),
                    status, 'validation_not_run', 'catalog_only_not_source_validated', json.dumps(meta, ensure_ascii=False)))
        db.execute('INSERT INTO document_formats VALUES(?,?,?)', (did, 'application/vnd.ms-powerpoint', '.ppt'))
        for page, text in pages:
            db.execute('INSERT INTO pages VALUES(?,?,?)', (did, page, text))
            if text.strip():
                db.execute('INSERT INTO page_search VALUES(?,?,?)', (did, page, search_text(text)))
        db.execute('INSERT INTO source_urls VALUES(?,?,?)', (url, did, json.dumps(meta, ensure_ascii=False)))
        db.execute('INSERT INTO provenance VALUES(?,?,?,?)', (did, 'official_download_2020', url, json.dumps(meta, ensure_ascii=False)))
        db.execute('INSERT INTO collection_2020_sources VALUES(?,?,?,?,?,?)',
                   (did, city, url, scope, json.dumps(years), json.dumps({'date_evidence': clue, 'validation': 'not_run'})))
        for review in final['items']:
            page = next(r['page'] for r in json.loads((folder / 'review-items.json').read_text())['items'] if r['item_id'] == review['item_id'])
            db.execute('INSERT INTO corpus_source_reviews VALUES(?,?,?,?)',
                       ('converted_ppt_2020:' + did + ':' + review['item_id'], did, page, json.dumps(review, ensure_ascii=False)))
        if db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('Database reference check failed')
        db.commit()
        state.execute("UPDATE frontier SET state='imported_new',document_id=? WHERE city=? AND url=?", (did, city, url))
        receipt = {'document_id': did, 'original_sha256': sha, 'pages': len(pages), 'text_pages': text_pages,
                   'status': status, 'conversion_record': str(folder / 'conversion.json'),
                   'source_review': str(folder / 'final.json'), 'original_preserved': True,
                   'semantic_validation': 'not_run'}
        state.execute('INSERT INTO receipts(city,url,status,at,payload) VALUES(?,?,?,?,?)',
                      (city, url, 'imported_new', k.now(), json.dumps(receipt)))
        state.commit()
        db.close()
        state.close()
        k.dump(folder / 'registration.json', receipt)
        print(json.dumps(receipt), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    register(args.folder.resolve())
