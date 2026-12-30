"""Reconcile actual formats and finish supported legacy extraction after downloads."""
import json
from pathlib import Path
from acquire import detect_format, normalize_url
from corpus import ROOT, connect, digest, dump, index_document, log, source_name


def main():
    c = connect()
    pending = c.execute("SELECT count(*) FROM download_queue WHERE status IN ('pending','resolve_source')").fetchone()[0]
    if pending:
        raise RuntimeError('Finish acquisition before final format reconciliation')
    c.execute('CREATE INDEX IF NOT EXISTS source_urls_document ON source_urls(document_id)')
    c.commit()
    rows = list(c.execute('SELECT d.*,f.media_type FROM documents d LEFT JOIN document_formats f ON f.document_id=d.id'))
    inspected, repaired = 0, []
    for row in rows:
        path = Path(row['source_path'])
        if not path.is_relative_to(ROOT / 'sources'):
            continue
        if row['media_type'] in {'text/html', 'text/plain'}:
            continue
        media, extension = detect_format(path)
        inspected += 1
        new_path = path.with_name(source_name(path, {}, extension))
        changed_format = media != row['media_type']
        reindex = changed_format or row['retrieval_status'] == 'non_pdf_not_indexed'
        if reindex or new_path != path:
            # Preserve the initial extraction before any correction.
            prior = dict(row)
            if reindex:
                prior['initial_pages'] = [dict(p) for p in c.execute('SELECT * FROM pages WHERE document_id=?', (row['id'],))]
            log('format-repairs', {'initial': prior, 'detected_media_type': media, 'new_path': str(new_path)})
            if new_path != path:
                if new_path.exists():
                    if digest(new_path) != row['sha256']:
                        raise ValueError('Canonical format filename collision: ' + str(new_path))
                    path.unlink()
                else:
                    path.rename(new_path)
                c.execute('UPDATE documents SET source_path=? WHERE id=?', (str(new_path), row['id']))
            if reindex:
                index_document(c, row['id'], new_path, row['municipality'], row['sha256'],
                               json.loads(row['metadata_json']), media, replace_text=True)
            else:
                c.execute('UPDATE document_formats SET extension=? WHERE document_id=?', (extension, row['id']))
            if digest(new_path) != row['sha256']:
                raise ValueError('Source bytes changed during format reconciliation')
            repaired.append({'document_id': row['id'], 'path': str(new_path), 'reindexed': reindex, 'source_bytes_unchanged': True})
            c.commit()
    # Register observed final redirect URLs as aliases; no guessed URL mapping.
    for row in list(c.execute("SELECT document_id,payload_json FROM provenance WHERE source_kind='official_download'")):
        meta = json.loads(row['payload_json'])
        if meta.get('final_url'):
            c.execute('INSERT OR IGNORE INTO source_urls VALUES(?,?,?)',
                      (normalize_url(meta['final_url']), row['document_id'], row['payload_json']))
    c.commit()
    c.close()
    result = {'inspected_original_formats': inspected, 'corrections': repaired,
              'status': 'passed', 'meaning': 'File-format and byte-preservation check only; no semantic validation.'}
    dump(ROOT / 'validation/format-checks.json', result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
