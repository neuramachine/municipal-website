"""Recover later pages once after introducing page-level error isolation."""
import json
from pathlib import Path
from corpus import ROOT, connect, digest, dump, index_document, log, now


def main():
    c = connect()
    if c.execute("SELECT count(*) FROM download_queue WHERE status IN ('pending','resolve_source')").fetchone()[0]:
        raise RuntimeError('Finish acquisition before bounded extraction recovery')
    results = []
    for row in list(c.execute("SELECT * FROM documents WHERE retrieval_status='index_failed' ORDER BY id")):
        metadata = json.loads(row['metadata_json'])
        if metadata.get('page_error_recovery_attempted'):
            continue
        media = c.execute('SELECT media_type FROM document_formats WHERE document_id=?', (row['id'],)).fetchone()[0]
        if media != 'application/pdf':
            continue
        initial = {'document': dict(row), 'pages': [dict(p) for p in c.execute(
            'SELECT * FROM pages WHERE document_id=? ORDER BY page', (row['id'],))]}
        log('incomplete-repairs', {'initial': initial,
            'repair': 'One bounded retry with page-level isolation and a 6,000,000 stream-work limit; cap each child at 180 seconds and 2 GB RSS. Preserve failed pages explicitly.'})
        metadata['page_error_recovery_attempted'] = now()
        index_document(c, row['id'], Path(row['source_path']), row['municipality'], row['sha256'],
                       metadata, media, replace_text=True)
        updated = c.execute('SELECT * FROM documents WHERE id=?', (row['id'],)).fetchone()
        details = json.loads(updated['metadata_json'])
        assert digest(row['source_path']) == row['sha256']
        result = {'document_id': row['id'], 'source_path': row['source_path'],
                  'initial_text_pages': row['text_pages'], 'text_pages': updated['text_pages'],
                  'pages': updated['pages'], 'source_bytes_unchanged': True,
                  'extraction_complete': details.get('extraction_complete', False),
                  'reader_diagnostics': details.get('isolated_pdf_readers'),
                  'semantic_status': updated['semantic_status']}
        results.append(result)
        c.commit()
        print(json.dumps(result, ensure_ascii=False), flush=True)
    remaining = c.execute("SELECT count(*) FROM documents WHERE retrieval_status='index_failed'").fetchone()[0]
    c.close()
    # Never silently replace an earlier recovery record on a later invocation.
    target = ROOT / 'validation/incomplete-checks.json'
    number = 2
    while target.exists():
        target = ROOT / ('validation/incomplete-checks-' + str(number) + '.json')
        number += 1
    dump(target, {'at': now(), 'status': 'partial' if remaining else 'passed', 'items': results,
                 'remaining_incomplete_documents': remaining,
                 'meaning': 'Originals retained. Successfully read pages are searchable; failed page numbers remain explicit.',
                 'next_step': 'Use a separate source-checked text/OCR recovery pass for remaining complex pages; do not interpret missing text as absence of content.'})


if __name__ == '__main__':
    main()
