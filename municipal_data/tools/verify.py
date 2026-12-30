"""Verify storage, provenance, accounting, and retrieval; preserve quality gaps."""
import collections
import hashlib
import json
import sqlite3
from pathlib import Path
from corpus import ROOT, DB, connect, digest, dump, now


def verify():
    c = connect()
    checks = []
    def check(value, description):
        if not value:
            raise AssertionError(description)
        checks.append(description)
    pending = c.execute("SELECT status,count(*) FROM download_queue WHERE status IN ('pending','resolve_source') GROUP BY status").fetchall()
    check(not pending, 'Every queued file or protocol-index candidate has a terminal acquisition status')
    check(c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'SQLite integrity')
    c.execute("INSERT INTO page_search(page_search) VALUES('integrity-check')")
    c.commit()
    checks.append('Full-text index internal integrity')
    check(not c.execute('PRAGMA foreign_key_check').fetchall(), 'Foreign-key integrity')
    check(c.execute('SELECT count(*) FROM download_queue q LEFT JOIN documents d ON d.id=q.document_id WHERE q.document_id IS NOT NULL AND d.id IS NULL').fetchone()[0] == 0,
          'Every acquisition document reference resolves')
    check(c.execute("SELECT count(*) FROM download_queue WHERE status IN ('downloaded','duplicate_bytes','already_local') AND document_id IS NULL").fetchone()[0] == 0,
          'Every successful acquisition points to a registered document')
    imported = json.loads((ROOT / 'metadata/research-import.json').read_text())
    for table, expected in imported['copied_tables'].items():
        actual = c.execute('SELECT count(*) FROM "' + table.replace('"', '""') + '"').fetchone()[0]
        check(actual == expected, 'Preserved research snapshot count: ' + table)
    check(c.execute('SELECT count(*) FROM existing_record_documents').fetchone()[0] == imported['existing_record_document_links'],
          'Preserved existing research-to-source mappings')
    check(not c.execute('SELECT sha256 FROM documents GROUP BY sha256 HAVING count(*)>1').fetchall(), 'One document per distinct source byte sequence')
    check(c.execute('SELECT count(*) FROM pages p LEFT JOIN documents d ON d.id=p.document_id WHERE d.id IS NULL').fetchone()[0] == 0, 'Every page belongs to a registered document')
    check(c.execute('SELECT count(*) FROM page_search s LEFT JOIN pages p ON p.document_id=s.document_id AND p.page=CAST(s.page AS INTEGER) WHERE p.document_id IS NULL').fetchone()[0] == 0, 'Every search result has an original page locator')
    check(c.execute('SELECT count(*) FROM (SELECT document_id,page,count(*) n FROM page_search GROUP BY document_id,page HAVING n>1)').fetchone()[0] == 0, 'No duplicate search rows')
    mismatches = c.execute('''SELECT d.id FROM documents d LEFT JOIN
      (SELECT document_id,count(*) n FROM pages GROUP BY document_id) p ON p.document_id=d.id
      LEFT JOIN (SELECT document_id,count(*) n FROM page_search GROUP BY document_id) s ON s.document_id=d.id
      WHERE d.pages!=coalesce(p.n,0) OR d.text_pages!=coalesce(s.n,0)''').fetchall()
    check(not mismatches, 'Every document page and searchable-page count reconciles')
    copied = [dict(r) for r in c.execute('SELECT * FROM documents') if Path(r['source_path']).is_relative_to(ROOT / 'sources')]
    registered_paths = {Path(r['source_path']) for r in copied}
    physical_paths = {p for p in (ROOT / 'sources').glob('*/originals/*') if p.is_file()}
    check(registered_paths == physical_paths, 'Every consolidated original is registered; no abandoned or duplicate source copies')
    check(c.execute('SELECT count(*) FROM documents d LEFT JOIN document_formats f ON f.document_id=d.id WHERE d.source_path LIKE ? AND f.document_id IS NULL', (str(ROOT / 'sources') + '/%',)).fetchone()[0] == 0, 'Every active original has a registered file format')
    for i, row in enumerate(copied, 1):
        check(Path(row['source_path']).is_file(), 'Source exists: ' + row['id'])
        if digest(row['source_path']) != row['sha256']:
            raise AssertionError('Source hash mismatch: ' + row['id'])
        meta = json.loads(row['metadata_json'])
        announced = (meta.get('response_headers') or {}).get('Content-Length')
        if announced and announced.isdigit():
            check(Path(row['source_path']).stat().st_size == int(announced),
                  'HTTP response size matches: ' + row['id'])
        if i % 500 == 0:
            print(json.dumps({'verified_source_files': i, 'total': len(copied)}), flush=True)
    checks = [x for x in checks if not x.startswith(('Source exists: ', 'HTTP response size matches: '))]
    checks.append('Every consolidated original exists and matches its recorded SHA-256')
    checks.append('Every saved HTTP Content-Length matches the stored source size when the server supplied that header')
    protected = [dict(r) for r in c.execute("SELECT * FROM documents WHERE retrieval_status IN ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli')")]
    check(all(not Path(r['source_path']).is_relative_to(ROOT / 'sources') for r in protected), 'Protected and excluded originals were not copied into the active source collection')
    check(all(r['pages'] == 0 for r in protected), 'Protected and excluded originals were not indexed')
    check(c.execute("SELECT count(*) FROM documents WHERE id IN (SELECT document_id FROM download_queue WHERE status='downloaded') AND semantic_status!='validation_not_run'").fetchone()[0] == 0, 'New raw documents were not admitted as verified semantic evidence')
    # Independent accounting from per-document raw rows and registered originals.
    counts = dict(c.execute('SELECT retrieval_status,count(*) FROM documents GROUP BY retrieval_status'))
    queue = dict(c.execute('SELECT status,count(*) FROM download_queue GROUP BY status'))
    cities = [dict(r) for r in c.execute('''SELECT municipality,count(*) documents,sum(pages) pages,
      sum(text_pages) searchable_pages,sum(characters) characters FROM documents
      GROUP BY municipality ORDER BY documents DESC''')]
    delta = [dict(r) for r in c.execute('''SELECT municipality,count(*) documents,sum(pages) pages,sum(text_pages) searchable_pages
      FROM documents WHERE json_extract(metadata_json,'$.acquisition_collection') IS NOT NULL GROUP BY municipality''')]
    acquisition_collections = [dict(r) for r in c.execute('''SELECT
      json_extract(metadata_json,'$.acquisition_collection') collection,count(*) documents
      FROM documents WHERE json_extract(metadata_json,'$.acquisition_collection') IS NOT NULL
      GROUP BY collection''')]
    gaps = [dict(r) for r in c.execute("SELECT url,municipality,collection,status,error FROM download_queue WHERE status IN ('download_failed','resolve_failed') ORDER BY municipality,url")]
    alternatives = collections.defaultdict(list)
    later_retries = []
    transport_retries = []
    for row in c.execute('SELECT url,status,document_id,catalog_json FROM download_queue'):
        metadata = json.loads(row['catalog_json'])
        if metadata.get('retry_of'):
            alternatives[metadata['retry_of']].append({'url': row['url'], 'status': row['status'], 'document_id': row['document_id']})
        if metadata.get('slow_retry_previous_state'):
            later_retries.append({'url': row['url'], 'final_status': row['status'],
                                 'document_id': row['document_id'], 'previous': metadata['slow_retry_previous_state']})
        if metadata.get('transport_repair_previous_state'):
            transport_retries.append({'url':row['url'],'final_status':row['status'],
                'document_id':row['document_id'],'previous':metadata['transport_repair_previous_state']})
    for row in gaps:
        row['alternative_candidates'] = alternatives.get(row['url'], [])
    discovery_gaps = [dict(r) for r in c.execute("SELECT url,municipality,error FROM acquisition_pages WHERE status='failed'")]
    incomplete = [dict(r) for r in c.execute("SELECT id,source_path,pages,text_pages FROM documents WHERE retrieval_status='index_failed'")]
    dump(ROOT / 'metadata/download-gaps.json', {'gaps': gaps, 'discovery_page_gaps': discovery_gaps,
         'bounded_later_timeout_retries': later_retries,
         'bounded_transport_retries': transport_retries,
         'meaning': 'Failed original URLs remain recorded even where an alternative public URL was acquired. This does not mean every failed URL represents a missing unique document.'})
    with (ROOT / 'metadata/documents.jsonl').open('w') as f:
        for row in c.execute('SELECT * FROM documents ORDER BY municipality,id'):
            value = dict(row)
            value['metadata'] = json.loads(value.pop('metadata_json'))
            value['source_urls'] = [u[0] for u in c.execute('SELECT url FROM source_urls WHERE document_id=?', (value['id'],))]
            f.write(json.dumps(value, ensure_ascii=False) + '\n')
    receipt = {'at': now(), 'status': 'passed', 'checks': checks,
               'consolidated_source_files': len(copied), 'source_bytes': sum(Path(r['source_path']).stat().st_size for r in copied),
               'documents': c.execute('SELECT count(*) FROM documents').fetchone()[0],
               'pages': c.execute('SELECT count(*) FROM pages').fetchone()[0],
               'searchable_pages': c.execute('SELECT count(*) FROM page_search').fetchone()[0],
               'retrieval_statuses': counts, 'download_statuses': queue, 'municipalities': cities,
               'incomplete_extractions': incomplete,
               'downloaded_delta_by_municipality': delta, 'database': str(DB),
               'downloaded_delta_by_collection': acquisition_collections,
               'collection_note': 'Acquisition route, not an independently validated classification of each document.',
               'nonsearchable_pages': c.execute('SELECT (SELECT count(*) FROM pages)-(SELECT count(*) FROM page_search)').fetchone()[0],
               'nonsearchable_page_note': 'Pages without indexed text include scanned content and truly blank pages; no unverified OCR labels are inferred.',
               'new_semantic_decisions': 0, 'new_semantic_links': 0,
               'download_year_scope': 'Expanded discovery from 2023 onward. Local history is preserved. expansion_scope records unvalidated catalog-date inclusion and date-review gaps; it does not assert verified publication dates.',
               'discovery_scope': 'Bounded first collection, not an exhaustive archive of every document published by these municipalities. Remaining category-page frontiers and blocked pages are recorded in discovery logs.',
               'semantic_validation': 'New source text and catalog fields remain unvalidated. Existing research judgments are preserved verbatim.',
               'website_changed': False, 'live_databases_changed': False}
    c.execute('INSERT OR REPLACE INTO corpus_metadata VALUES(?,?)', ('verification', json.dumps(receipt, ensure_ascii=False)))
    c.commit()
    if c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0] != 0:
        raise AssertionError('Database checkpoint is busy; do not deliver a partial standalone database file')
    c.close()
    dump(ROOT / 'validation/database-checks.json', receipt)
    print(json.dumps({k: receipt[k] for k in ['status', 'consolidated_source_files', 'documents', 'pages', 'searchable_pages', 'download_statuses']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    verify()
