"""Apply source-reviewed recovery pages together without losing sibling pages."""
import collections
import json
import sys
from pathlib import Path

import collect_2020 as k
from corpus import search_text

SCOPE = ('Specified physical pages and keyword-retrieval extent only. Other pages, '
         'original reader diagnostics, source bytes and dates are preserved. '
         'No complete transcription, semantic acceptance or human ground truth.')
ACCEPTED = {'usable_for_keyword_retrieval', 'partial_text'}


def snapshot(db, document_id):
    return {
        'document': dict(db.execute('SELECT * FROM documents WHERE id=?', (document_id,)).fetchone()),
        'pages': [dict(r) for r in db.execute('SELECT * FROM pages WHERE document_id=? ORDER BY page', (document_id,))],
        'search_rows': [dict(r) for r in db.execute('SELECT * FROM page_search WHERE document_id=? ORDER BY page', (document_id,))],
    }


def apply_group(db, records, before, review_path, review_sha256):
    """One transaction for all pages, aggregating metadata once per document.

    The caller retains the complete before snapshot before entering here.
    A failed preservation check rolls back every update in this group.
    """
    grouped = collections.defaultdict(list)
    for record in records:
        grouped[record['source']['document_id']].append(record)
    results = []
    with db:
        for did, group in grouped.items():
            old = before[did]
            assert snapshot(db, did) == old, 'Document changed after preflight'
            doc = old['document']
            metadata = json.loads(doc['metadata_json'])
            original_metadata = json.loads(doc['metadata_json'])
            touched = set()
            admitted = set()
            for record in group:
                s = record['source']
                page, ident = s['page'], s['item_id']
                assert page not in touched
                touched.add(page)
                assert not old['pages'][page - 1]['raw_text'].strip()
                candidate = Path(s['candidate_text_path']).read_bytes().decode('utf-8')
                assert k.digest(s['candidate_text_path']) == s['candidate_text_sha256']
                accepted = record['final_label'] in ACCEPTED
                if accepted:
                    assert candidate.strip()
                    admitted.add(page)
                    db.execute('UPDATE pages SET raw_text=? WHERE document_id=? AND page=?', (candidate, did, page))
                    db.execute('DELETE FROM page_search WHERE document_id=? AND page=?', (did, page))
                    db.execute('INSERT INTO page_search VALUES(?,?,?)', (did, page, search_text(candidate)))
                metadata.setdefault('reviewed_native_page_recoveries', []).append({
                    'page': page, 'item_id': ident, 'review_path': str(review_path),
                    'review_sha256': review_sha256, 'candidate_sha256': s['candidate_text_sha256'],
                    'candidate_applied': accepted, 'final_label': record['final_label'],
                    'scope': SCOPE, 'original_processing_reason': original_metadata.get('processing_reason'),
                    'original_extraction_complete': original_metadata.get('extraction_complete')})
                db.execute('INSERT INTO corpus_source_reviews VALUES(?,?,?,?)',
                           ('page_limit_recovery_2020:' + ident, did, page,
                            json.dumps({'scope': SCOPE, 'review': record, 'review_path': str(review_path),
                                        'review_sha256': review_sha256}, ensure_ascii=False)))
                current = db.execute('SELECT raw_text FROM pages WHERE document_id=? AND page=?', (did, page)).fetchone()[0]
                assert current == (candidate if accepted else old['pages'][page - 1]['raw_text'])
                if accepted:
                    assert db.execute('SELECT text FROM page_search WHERE document_id=? AND page=?', (did, page)).fetchone()[0] == search_text(candidate)

            after = snapshot(db, did)
            # Compare against the original document once, excluding only pages
            # actually admitted. Reviewed-but-rejected pages remain unchanged.
            for key in ('pages', 'search_rows'):
                assert [p for p in after[key] if p['page'] not in admitted] == [p for p in old[key] if p['page'] not in admitted]
            pages = after['pages']
            text_pages = sum(bool(p['raw_text'].strip()) for p in pages)
            characters = sum(len(p['raw_text']) for p in pages)
            status = doc['retrieval_status']
            if admitted:
                # These were failed documents. Reviewing selected failed pages
                # does not certify the quality of every remaining page.
                status = 'partial_native_text'
                metadata['processing_reason'] = ('Bounded native candidates were compared with the specified original pages '
                    'in separate initial and blind independent reviews. Only reviewed usable/partial candidates were '
                    'added for retrieval. Original reader errors remain recorded; other pages are not certified.')
            for key, value in original_metadata.items():
                if key not in ('processing_reason', 'reviewed_native_page_recoveries'):
                    assert metadata[key] == value
            db.execute('UPDATE documents SET text_pages=?,characters=?,retrieval_status=?,metadata_json=? WHERE id=?',
                       (text_pages, characters, status, json.dumps(metadata, ensure_ascii=False), did))
            updated = dict(db.execute('SELECT * FROM documents WHERE id=?', (did,)).fetchone())
            for key, value in doc.items():
                if key not in ('text_pages', 'characters', 'retrieval_status', 'metadata_json'):
                    assert updated[key] == value
            assert k.digest(doc['source_path']) == doc['sha256']
            assert len(pages) == doc['pages']
            for record in group:
                s = record['source']
                results.append({'item_id': s['item_id'], 'document_id': did, 'page': s['page'],
                    'candidate_applied': s['page'] in admitted, 'final_label': record['final_label'],
                    'retrieval_status': status, 'pages': doc['pages'], 'text_pages': text_pages,
                    'source_bytes_unchanged': True, 'other_pages_and_search_rows_unchanged': True,
                    'original_reader_diagnostics_preserved': True, 'raw_and_search_text_checked': True})
    return results


def main(number):
    folder = k.OUT / f'page_limit_recovery_{number}'
    sources = json.loads((folder / 'items.json').read_text())['items']
    initial = {r['item_id']: r for r in json.loads((folder / 'initial.json').read_text())['items']}
    independent = {r['item_id']: r for r in json.loads((folder / 'independent.json').read_text())['items']}
    assert set(initial) == set(independent) == {r['item_id'] for r in sources}
    assert not (folder / 'final.json').exists() and not (folder / 'application.json').exists()
    disagreements = {ident for ident in initial
                     if initial[ident]['initial_label'] != independent[ident]['independent_validation_label']}
    adjudication_path = folder / 'adjudication.json'
    adjudicated = {}
    if adjudication_path.exists():
        adjudicated = {r['item_id']: r for r in json.loads(adjudication_path.read_text())['items']}
    # A disagreement cannot be resolved by silently replacing the initial label.
    # Only the bounded, separately recorded adjudication may select its result.
    assert set(adjudicated) == disagreements, 'Unresolved or out-of-scope adjudication items'
    records = []
    for s in sources:
        ident = s['item_id']
        b = independent[ident]
        decision = adjudicated.get(ident)
        label = decision['adjudication_label'] if decision else b['independent_validation_label']
        assert label in ACCEPTED | {'missing_visible_text', 'no_visible_text', 'unable_to_judge'}
        for kind in ('source', 'image', 'candidate_text'):
            assert k.digest(s[kind + '_path']) == s[kind + '_sha256']
        for detail in s.get('detail_images', []):
            assert k.digest(detail['image_path']) == detail['image_sha256']
        records.append({'item_id': ident, 'source': s, 'initial_label': initial[ident]['initial_label'],
            'independent_validation_label': b['independent_validation_label'],
            'result': 'unable_to_judge' if label == 'unable_to_judge' else
                      ('confirmed' if label == initial[ident]['initial_label'] else 'corrected'),
            'final_label': label, 'reason': (decision or b)['reason'], 'independent_evidence': b,
            'initial_record': str(folder / 'initial.json'), 'independent_record': str(folder / 'independent.json'),
            'uncertainty': (decision or b)['uncertainty'], 'adjudication': decision,
            'adjudication_record': str(adjudication_path) if decision else None,
            'adjudication_sha256': k.digest(adjudication_path) if decision else None})
    with k.task_lock():
        db = k.connect()
        before = {}
        try:
            for s in sources:
                did = s['document_id']
                if did not in before:
                    before[did] = snapshot(db, did)
                old = before[did]
                prepared = json.loads((folder / (s['item_id'] + '-before.json')).read_text())
                assert old['document'] == prepared
                assert prepared['retrieval_status'] == 'index_failed'
                assert [p['page'] for p in old['pages']] == list(range(1, prepared['pages'] + 1))
                assert not old['pages'][s['page'] - 1]['raw_text'].strip()
            k.dump(folder / 'pages-before.json', {'at': k.now(), 'documents': before})
            review_path = folder / 'final.json'
            k.dump(review_path, {'at': k.now(), 'items': records, 'scope': SCOPE,
                'validation': ('Separate initial and blind independent original-page review. '
                    + (f'Bounded independent adjudication of {len(adjudicated)} disagreements. ' if adjudicated else '')
                    + 'Codex judgments, not human ground truth.'),
                'review_bindings': {name: k.digest(folder / name) for name in
                    ('items.json', 'rules.json', 'initial.json', 'independent.json')},
                'adjudication_sha256': k.digest(adjudication_path) if adjudicated else None})
            results = apply_group(db, records, before, review_path, k.digest(review_path))
        finally:
            db.close()
        for result in results:
            k.dump(folder / (result['item_id'] + '-application.json'), result)
        k.dump(folder / 'application.json', {'at': k.now(), 'items': results, 'scope': SCOPE,
                                            'transaction': 'All reviewed pages committed together.'})
    print(json.dumps({'reviewed': len(results), 'candidates_applied': sum(r['candidate_applied'] for r in results),
                      'labels': collections.Counter(r['final_label'] for r in results)}))


if __name__ == '__main__':
    main(int(sys.argv[1]))
