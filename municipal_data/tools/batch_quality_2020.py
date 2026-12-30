"""Summarize committed ingestion receipts without treating raw text as validated."""
import argparse
import collections
import json
import sqlite3
from pathlib import Path
import collect_2020 as k


def summarize(logs, output, expected=None):
    if output.exists():
        raise ValueError('Preserve the earlier quality record: ' + str(output))
    rows, non_json = [], []
    for path in logs:
        # JSONL records end at physical LF. A source excerpt may legitimately
        # contain U+2028/U+2029; str.splitlines() would split that JSON string.
        for number, line in enumerate(path.read_text().split('\n'), 1):
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                non_json.append({'log': str(path), 'line': number, 'text': line})
                continue
            if 'document' in row and 'added' in row:
                rows.append(row)
    if expected is not None and len(rows) != expected:
        raise ValueError(f'Expected {expected} committed source rows, found {len(rows)}')
    c = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
    c.row_factory = sqlite3.Row
    items = []
    for row in rows:
        document = c.execute('SELECT * FROM documents WHERE id=?', (row['document'],)).fetchone()
        if document is None:
            raise ValueError('Committed source absent: ' + row['document'])
        metadata = json.loads(document['metadata_json'])
        items.append({**row, 'source_path': document['source_path'],
                      'source_sha256': document['sha256'],
                      'current_retrieval_status': document['retrieval_status'],
                      'reader_evidence': metadata.get('isolated_pdf_readers', []),
                      'processing_reason': metadata.get('processing_reason', '')})
    c.close()
    fresh = [r for r in items if r['added']]
    result = {'at': k.now(), 'logs': [str(p) for p in logs],
              'sources_processed': len(items), 'new_originals': len(fresh),
              'duplicates': len(items) - len(fresh),
              'new_statuses': dict(collections.Counter(r['status'] for r in fresh)),
              'new_pages': sum(r['pages'] for r in fresh),
              'new_text_pages': sum(r['text_pages'] for r in fresh),
              'municipalities': dict(collections.Counter(r['city'] for r in fresh)),
              'scope': 'Raw retrieval availability only; dates, full-source text and semantics remain unvalidated. Original ingestion states are retained even if a separate reviewed recovery later changes the current state.',
              'non_json_log_evidence': non_json,
              'errors': [r for r in fresh if r['status'] in ('index_failed', 'partial_native_text', 'fallback_text_needs_review')],
              'items': items}
    k.dump(output, result)
    print(json.dumps({key: result[key] for key in ('sources_processed', 'new_originals', 'duplicates', 'new_statuses', 'new_pages', 'new_text_pages')}))
    print(json.dumps({'quality_record': str(output), 'non_json_log_lines': len(non_json)}))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--log', type=Path, action='append', required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--expected', type=int)
    a = p.parse_args()
    summarize([path.resolve() for path in a.log], a.output.resolve(), a.expected)
