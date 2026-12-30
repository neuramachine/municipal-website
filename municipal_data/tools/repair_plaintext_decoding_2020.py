"""Withdraw lossy text only from explicitly selected, unvalidated batch files."""
from pathlib import Path
import argparse
import json
import collect_2020 as k
from apply_page_recovery_2020 import snapshot


def repair(quality_paths):
    folder = k.OUT / 'finalization/plaintext_decoding_repair'
    assert not folder.exists(), 'Preserve previous repair evidence'
    fixture = k.OUT / 'finalization/plaintext-decoding-fixture-checks.json'
    assert json.loads(fixture.read_text())['passed']
    ids = set()
    for quality in quality_paths:
        ids.update(r['document'] for r in json.loads(quality.read_text())['items'] if r['added'])
    with k.task_lock():
        db = k.connect()
        scanned, failed = [], []
        for did in sorted(ids):
            fmt = db.execute('SELECT media_type FROM document_formats WHERE document_id=?', (did,)).fetchone()
            if fmt[0] != 'text/plain':
                continue
            before = snapshot(db, did)
            doc = before['document']
            assert doc['retrieval_status'] not in {'sealed_not_opened', 'excluded_by_existing_inventory', 'excluded_non_israeli'}
            path = Path(doc['source_path'])
            assert path.resolve().is_relative_to((k.ROOT / 'sources').resolve())
            assert k.digest(path) == doc['sha256']
            raw = path.read_bytes()
            try:
                expected = raw.decode('utf-8', errors='strict').replace('\r\n', '\n').replace('\r', '\n')
                assert [r['raw_text'] for r in before['pages']] == [expected]
                error = None
            except UnicodeDecodeError as exc:
                error = str(exc)
                expected_lossy = raw.decode('utf-8', errors='replace').replace('\r\n', '\n').replace('\r', '\n')
                assert [r['raw_text'] for r in before['pages']] == [expected_lossy]
                assert '\ufffd' in expected_lossy and doc['retrieval_status'] == 'native_text_indexed'
                meta = json.loads(doc['metadata_json'])
                assert meta['text_validation'] == 'validation_not_run'
                assert not db.execute('SELECT 1 FROM corpus_source_reviews WHERE document_id=?', (did,)).fetchone()
                failed.append(before)
            scanned.append({'document_id': did, 'source_path': str(path), 'source_sha256': doc['sha256'],
                            'source_prefix_hex': raw[:40].hex(), 'strict_utf8_error': error})
        folder.mkdir()
        k.dump(folder / 'selection.json', {'at': k.now(), 'inputs': [str(p) for p in quality_paths], 'items': scanned,
            'scope': 'Mechanical strict decoding against original bytes; no guessed encoding or semantic label.'})
        k.dump(folder / 'before.json', {'items': failed})
        results = []
        with db:
            for before in failed:
                doc = before['document']
                did = doc['id']
                assert snapshot(db, did) == before
                meta = json.loads(doc['metadata_json'])
                meta['prior_lossy_text_evidence'] = {'path': str(folder / 'before.json'),
                    'sha256': k.digest(folder / 'before.json'), 'document_id': did,
                    'reason': 'Original is not valid UTF-8. Prior replacement-character text retained as failed output, removed from search; encoding not inferred.'}
                k.index_document(db, did, doc['source_path'], doc['municipality'], doc['sha256'], meta,
                                 'text/plain', replace_text=True)
                after = snapshot(db, did)
                assert after['document']['retrieval_status'] == 'index_failed'
                assert not after['pages'] and not after['search_rows']
                assert k.digest(doc['source_path']) == doc['sha256']
                for key, value in doc.items():
                    if key not in {'pages', 'text_pages', 'characters', 'retrieval_status', 'metadata_json'}:
                        assert after['document'][key] == value
                current_meta = json.loads(after['document']['metadata_json'])
                for key, value in json.loads(doc['metadata_json']).items():
                    assert current_meta[key] == value
                results.append({'document_id': did, 'source_sha256': doc['sha256'],
                    'original_unchanged': True, 'failed_text_preserved': True, 'search_rows_after': 0,
                    'retrieval_status': 'index_failed', 'reason': current_meta['processing_reason']})
        db.close()
        k.dump(folder / 'checks.json', {'at': k.now(), 'passed': True, 'plain_text_documents_checked': len(scanned),
            'documents_repaired': len(results), 'items': results, 'fixture_check': str(fixture),
            'scope': 'Byte-decoding diagnostic and preservation check. No semantic labels, no inferred replacement text, no independent semantic review.'})
        print(json.dumps({'passed': True, 'checked': len(scanned), 'withdrawn': len(results), 'checks': str(folder / 'checks.json')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--quality', type=Path, action='append', required=True)
    args = parser.parse_args()
    repair([path.resolve() for path in args.quality])
