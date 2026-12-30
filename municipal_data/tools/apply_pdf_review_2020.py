"""Apply a bounded, source-reviewed recovery while retaining its first result."""
import argparse
import json
from pathlib import Path
import collect_2020 as collect
from corpus import connect, digest, dump, index_document, now


def apply(folder):
    items = json.loads((folder / 'items.json').read_text())
    initial = {i['item_id']: i for i in json.loads((folder / 'initial.json').read_text())}
    review = json.loads((folder / 'independent.json').read_text())
    independent = {i['item_id']: i for i in review['items']}
    adjudication_path = folder / 'adjudication.json'
    adjudication = json.loads(adjudication_path.read_text()) if adjudication_path.exists() else {'items': []}
    adjudicated = {i['item_id']: i for i in adjudication['items']}
    finals = []
    for item in items:
        ident = item['item_id']; a = initial[ident]; b = independent[ident]
        same = a['initial_label'] == b['independent_validation_label']
        if not same and ident not in adjudicated:
            raise ValueError('Disagreement has no committed adjudication: ' + ident)
        label = b['independent_validation_label'] if same else adjudicated[ident]['final_label']
        if digest(Path(item['source_path'])) != item['source_sha256']:
            raise ValueError('Source identity changed: ' + ident)
        finals.append({**a, 'source': item, 'independent_validation_label': b['independent_validation_label'],
                       'result': 'confirmed' if same else 'corrected', 'final_label': label,
                       'validation_reason': b['reason'], 'source_evidence': b['evidence'],
                       'uncertainty': b['uncertainty'], 'adjudication': adjudicated.get(ident),
                       'date_observations': b.get('date_evidence_not_publication_date_validation')})
    final = {'scope': review['scope'], 'method': review['method'],
             'adjudication_method': adjudication.get('method'), 'items': finals}
    target = folder / 'final.json'
    if target.exists() and json.loads(target.read_text()) != final:
        raise ValueError('Existing final record differs')
    dump(target, final)
    db = connect(); results = []
    for item, judged in zip(items, finals):
        ident = item['item_id']; did = item['document_id']
        before = json.loads((folder / (ident + '-before.json')).read_text())
        candidate = json.loads((folder / (ident + '-extraction.json')).read_text())
        current = db.execute('SELECT * FROM documents WHERE id=?', (did,)).fetchone()
        assert current['sha256'] == before['sha256'] == candidate['sha256'] == item['source_sha256']
        metadata = json.loads(current['metadata_json'])
        metadata.update(page_error_recovery_attempted=now(), recovery_initial_record=str(folder / (ident + '-before.json')),
                        recovery_candidate_record=str(folder / (ident + '-extraction.json')),
                        source_quality_review={'review_file': str(target), 'item_id': ident, 'page': item['page'],
                                               'final_label': judged['final_label'], 'status': 'needs_review',
                                               'scope': 'Physical page text coverage only; not semantic acceptance.'},
                        source_date_observations=judged['date_observations'])
        index_document(db, did, Path(current['source_path']), current['municipality'], current['sha256'],
                       metadata, 'application/pdf', replace_text=True,
                       pdf_extraction=(candidate['pages'], candidate['reader']))
        if judged['final_label'] == 'partial_text':
            db.execute("UPDATE documents SET retrieval_status='partial_native_text' WHERE id=?", (did,))
        db.execute('INSERT OR IGNORE INTO corpus_source_reviews VALUES(?,?,?,?)',
                   ('recovery_2020:' + ident, did, item['page'], json.dumps(judged, ensure_ascii=False)))
        db.commit()
        result = dict(db.execute('SELECT id,pages,text_pages,retrieval_status FROM documents WHERE id=?', (did,)).fetchone())
        result.update(source_bytes_unchanged=digest(Path(current['source_path'])) == current['sha256'],
                      quality_label=judged['final_label'])
        assert result['source_bytes_unchanged']
        results.append(result)
        print(json.dumps(result), flush=True)
    db.close()
    dump(folder / 'application.json', {'at': now(), 'items': results,
         'semantic_validation': 'validation_not_run', 'publication_date_validation': 'validation_not_run'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    with collect.task_lock():
        apply(args.folder.resolve())
