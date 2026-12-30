"""Commit agreed text-presence reviews without treating examples as OCR text."""
import argparse
import json
from pathlib import Path

from bs4 import BeautifulSoup
import collect_2020 as k


def evidence(number):
    folder = k.OUT / f'facebook_page_image_review_{number}'
    sources = json.loads((folder / 'items.json').read_text())['items']
    initial = {r['item_id']: r for r in json.loads((folder / 'initial.json').read_text())['items']}
    independent = {r['item_id']: r for r in json.loads((folder / 'independent.json').read_text())['items']}
    assert set(initial) == set(independent) == {s['item_id'] for s in sources}
    for source in sources:
        review = independent[source['item_id']]
        assert initial[source['item_id']]['initial_label'] == review['independent_validation_label'], 'Separate adjudication required'
        for name in ('source', 'image', 'parent'):
            assert k.digest(source[name + '_path']) == source[name + '_sha256']
        assert all(c['matches'] for c in review['source_hash_checks'].values())
        assert review['pixel_mapping_checks']['RGB_bytes_equal']
        assert review['pixel_mapping_checks']['original_frames'] == 1
        assert review['parent_og_image_evidence']['exact_url_match_count'] == 1
        assert review['whole_preview_inspected']
        assert all(c['hash_matches'] and c['exact_crop_and_nearest_neighbor_pixels_match'] for c in review.get('detail_mapping_checks', []))
    return folder, sources, initial, independent


def finalize(number):
    folder, sources, initial, independent = evidence(number)
    assert not (folder / 'final.json').exists()
    rows = []
    for source in sources:
        ident = source['item_id']
        review = independent[ident]
        rows.append({'item_id': ident, 'source': source,
                     'initial_label': initial[ident]['initial_label'],
                     'initial_record': str(folder / 'initial.json'),
                     'independent_record': str(folder / 'independent.json'),
                     'independent_validation_label': review['independent_validation_label'],
                     'final_label': review['independent_validation_label'],
                     'result': 'unable_to_judge' if review['independent_validation_label'] == 'unable_to_judge' else 'confirmed',
                     'reason': review['reason'], 'independent_evidence': review,
                     'uncertainty': review['uncertainty'], 'adjudication': None})
    k.dump(folder / 'final.json', {
        'at': k.now(), 'items': rows,
        'scope': 'Readable-text presence in exact public OpenGraph preview only; no OCR transcription, dates, authorship, complete attachments or semantic acceptance.',
        'validation': 'One initial and one blind independent source review; labels agree. No adjudication required. Codex judgments, not human ground truth.',
        'transcription_limit': 'Review examples remain evidence only and are never inserted as page text.'})
    print(json.dumps({'finalized': len(rows), 'ready_text_images': sum(r['final_label'] == 'visible_text_present' for r in rows)}))


def register(number):
    folder, sources, initial, independent = evidence(number)
    final_path = folder / 'final.json'
    final = json.loads(final_path.read_text())
    assert not (folder / 'registration.json').exists()
    prepared = []
    for row in final['items']:
        source = row['source']
        assert row['final_label'] == independent[row['item_id']]['independent_validation_label']
        receipt = k.OUT / f'facebook_page_media_{number}' / (row['item_id'] + '.json')
        record = json.loads(receipt.read_text())
        response = record['response']
        assert response['sha256'] == source['source_sha256']
        assert k.digest(record['parent_path']) == record['parent_sha256']
        og = BeautifulSoup(Path(record['parent_path']).read_bytes(), 'html.parser').find('meta', property='og:image')
        assert og['content'] == source['image_url']
        # MIME alone is insufficient: bind it to both byte signature and the
        # independently decoded format. Never rename a JPEG as AVIF.
        head = Path(source['source_path']).read_bytes()[:64]
        decoded = independent[row['item_id']]['pixel_mapping_checks']['original_format']
        if decoded == 'JPEG':
            assert head.startswith(b'\xff\xd8\xff')
            media, extension = 'image/jpeg', '.jpg'
        elif decoded == 'AVIF':
            assert head[4:8] == b'ftyp' and b'avif' in head[8:]
            media, extension = 'image/avif', '.avif'
        else:
            raise ValueError('Unsupported reviewed image format: ' + decoded)
        assert response['media'] == source['source_media'] == media
        assert source['source_extension'] == extension
        metadata = {
            'source_capture_type': 'facebook_public_preview_image', 'actual_media': media,
            'actual_extension': extension, 'parent_post_url': source['parent_post_url'],
            'image_text_status': row['final_label'],
            'capture_extent': 'Exact OpenGraph still preview only; full attachments unknown',
            'visual_text_review': {'path': str(final_path), 'sha256': k.digest(final_path), 'item_id': row['item_id']},
            'discovery_page': source['parent_post_url'], 'catalog_provenance': 'public_facebook_original_response',
            'date_validation': 'validation_not_run', 'catalog_year_strings': [],
            'scope_status': 'date_unknown_needs_review', 'date_evidence': '', 'document_type': None,
            'account_ownership': 'not_authenticated',
            'municipality_association': 'referring_website_context_only; not municipal authorship',
            'capture_receipt': str(receipt)}
        prepared.append((row, record, metadata, k.canonical(source['image_url'])))
    with k.task_lock():
        db, state = k.connect(), k.state_db()
        registrations = []
        try:
            for row, record, metadata, url in prepared:
                response = record['response']
                k.add(state, record['city'], url, 'social_capture', priority=13, meta=metadata)
                assert state.execute('SELECT state FROM frontier WHERE city=? AND url=?', (record['city'], url)).fetchone()[0] == 'pending'
                status = 'ready' if row['final_label'] == 'visible_text_present' else 'image_candidate_saved'
                state.execute('UPDATE frontier SET state=?,path=?,sha256=?,media=?,final_url=?,checked_at=?,meta=? WHERE city=? AND url=?',
                              (status, response['path'], response['sha256'], response['media'], response['final_url'], record['at'], json.dumps(metadata, ensure_ascii=False), record['city'], url))
                payload = {'scope': final['scope'], 'review': row, 'review_path': str(final_path), 'review_sha256': k.digest(final_path)}
                db.execute('INSERT INTO corpus_source_reviews VALUES(?,?,?,?)',
                           ('facebook_page_image_2020:' + row['item_id'], None, 1, json.dumps(payload, ensure_ascii=False)))
                db.commit()
                state.commit()
                registrations.append({'item_id': row['item_id'], 'city': record['city'], 'source_url': url,
                                      'source_sha256': response['sha256'], 'state': status, 'label': row['final_label'],
                                      'media': metadata['actual_media'], 'extension': metadata['actual_extension']})
                k.dump(folder / 'registration-progress.json', {'at': k.now(), 'items': registrations, 'complete': False})
        finally:
            db.close()
            state.close()
        k.dump(folder / 'registration.json', {'at': k.now(), 'items': registrations, 'complete': True})
        print(json.dumps({'registered_previews': len(registrations), 'ready': sum(r['state'] == 'ready' for r in registrations)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['finalize', 'register'])
    parser.add_argument('number', type=int)
    args = parser.parse_args()
    (finalize if args.action == 'finalize' else register)(args.number)
