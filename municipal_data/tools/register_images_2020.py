"""Promote only source-reviewed text-bearing image originals for indexing.

This records text presence; it neither generates nor accepts OCR text. Images
without observed text stay in the acquisition archive with their review record.
"""
import argparse
import json
from pathlib import Path
import collect_2020 as k
from corpus import connect, digest, dump, now


def register(folder):
    items = json.loads((folder / 'items.json').read_text())
    initial = {i['item_id']: i for i in json.loads((folder / 'initial.json').read_text())}
    review = json.loads((folder / 'independent.json').read_text())
    checked = {i['item_id']: i for i in review['items']}
    adjudication = json.loads((folder / 'adjudication.json').read_text()) if (folder / 'adjudication.json').exists() else {'items': []}
    adjudicated = {i['item_id']: i for i in adjudication['items']}
    finals = []
    for item in items:
        ident = item['item_id']; first = initial[ident]; check = checked[ident]
        # Review receipts use either the explicit validation field or a plain
        # label. Preserve the receipt itself; normalize only for integration.
        review_label = check.get('independent_validation_label') or check.get('label')
        hash_matches = check.get('source_hash_matches', check.get('source_hash_check', {}).get('matches'))
        same = first['initial_label'] == review_label
        if not same and ident not in adjudicated:
            raise ValueError('Unadjudicated disagreement: ' + ident)
        if digest(Path(item['source_path'])) != item['source_sha256'] or hash_matches is not True:
            raise ValueError('Original changed: ' + ident)
        label = review_label if same else adjudicated[ident]['final_label']
        finals.append({**first, 'source': item, 'independent_validation_label': review_label,
                       'final_label': label, 'result': 'unable_to_judge' if label == 'unable_to_judge' else 'confirmed' if same else 'corrected',
                       'validation_reason': check['reason'], 'source_evidence': check.get('source_evidence', check.get('evidence')),
                       'uncertainty': check['uncertainty'], 'adjudication': adjudicated.get(ident)})
    target = folder / 'final.json'
    final = {'scope': 'Image text presence only; no OCR, date, identity of pictured people or semantic acceptance.',
             'method': review['method'], 'adjudication_method': adjudication.get('method'), 'items': finals}
    if target.exists() and json.loads(target.read_text()) != final:
        raise ValueError('Earlier final review differs')
    dump(target, final)
    c = k.state_db(); db = connect(); registered = []
    for item, judgment in zip(items, finals):
        row = c.execute('SELECT * FROM frontier WHERE city=? AND url=?', (item['city'], k.canonical(item['source_url']))).fetchone()
        if not row or row['sha256'] != item['source_sha256']:
            raise ValueError('Frontier/source mismatch: ' + item['item_id'])
        metadata = json.loads(row['meta'])
        metadata.update(image_text_status=judgment['final_label'], image_presence_review=str(target),
                        image_presence_review_item=item['item_id'], text_validation='validation_not_run')
        state = row['state']
        if state == 'image_candidate_saved':
            # Both saved rule versions use the same negative presence judgment.
            # Keep its original label, but do not leave a completed review pending.
            state = 'ready' if judgment['final_label'] == 'visible_text_present' else 'image_reviewed_no_text' if judgment['final_label'] in {'no_text_observed', 'no_visible_text'} else 'image_candidate_saved'
        c.execute('UPDATE frontier SET state=?,meta=? WHERE city=? AND url=?',
                  (state, json.dumps(metadata, ensure_ascii=False), item['city'], row['url']))
        existing = db.execute('SELECT id FROM documents WHERE sha256=?', (item['source_sha256'],)).fetchone()
        db.execute('INSERT OR IGNORE INTO corpus_source_reviews VALUES(?,?,?,?)',
                   ('image_presence_2020:' + item['item_id'], existing[0] if existing else None, 1,
                    json.dumps(judgment, ensure_ascii=False)))
        c.commit(); db.commit()
        registered.append({'item_id': item['item_id'], 'city': item['city'], 'state': state, 'final_label': judgment['final_label']})
    c.close(); db.close()
    dump(folder / 'registration.json', {'at': now(), 'items': registered})
    print(json.dumps({'images_reviewed': len(items), 'with_text': sum(i['final_label'] == 'visible_text_present' for i in finals),
                      'no_text_observed': sum(i['final_label'] in {'no_text_observed', 'no_visible_text'} for i in finals),
                      'corrected_after_adjudication': sum(i['result'] == 'corrected' for i in finals)}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    with k.task_lock():
        register(args.folder.resolve())
