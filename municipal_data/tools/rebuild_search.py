"""Rebuild retrieval alternatives after collection; never alter source text."""
import hashlib
import json
from corpus import ROOT, connect, dump, log, now, search_text


def main():
    c = connect()
    if c.execute("SELECT count(*) FROM download_queue WHERE status IN ('pending','resolve_source')").fetchone()[0]:
        raise RuntimeError('Finish acquisition before rebuilding the search index')
    before = hashlib.sha256()
    c.execute('DELETE FROM page_search')
    rows, indexed = 0, 0
    for row in c.execute('''SELECT p.document_id,p.page,p.raw_text,
                           coalesce(json_extract(d.metadata_json,
                             '$.source_response_diagnostic.search_text_withdrawn'),0) AS withdrawn
                           FROM pages p JOIN documents d ON d.id=p.document_id
                           ORDER BY p.document_id,p.page'''):
        before.update(json.dumps([row['document_id'], row['page'], row['raw_text']], ensure_ascii=False).encode())
        rows += 1
        # Independently reviewed delivery errors remain available as raw audit
        # evidence, but a later rebuild must not restore them to document search.
        if row['raw_text'].strip() and not row['withdrawn']:
            c.execute('INSERT INTO page_search VALUES(?,?,?)',
                      (row['document_id'], row['page'], search_text(row['raw_text'])))
            indexed += 1
        if rows % 10000 == 0:
            print(json.dumps({'source_pages_read': rows, 'searchable_pages_indexed': indexed}), flush=True)
    c.execute("INSERT INTO page_search(page_search) VALUES('optimize')")
    after = hashlib.sha256()
    for row in c.execute('SELECT document_id,page,raw_text FROM pages ORDER BY document_id,page'):
        after.update(json.dumps(list(row), ensure_ascii=False).encode())
    if before.digest() != after.digest():
        c.rollback()
        raise AssertionError('Raw source pages changed')
    receipt = {'at': now(), 'status': 'passed', 'source_pages_read': rows,
               'searchable_pages_indexed': indexed, 'raw_pages_unchanged': True,
               'raw_page_stream_sha256': before.hexdigest(),
               'change': 'Supplement generic joined letter/number tokens with separated alternatives. Raw text and reverse-line alternatives remain available.',
               'semantic_validation': 'No new semantic labels or source claims.'}
    c.execute('INSERT OR REPLACE INTO corpus_metadata VALUES(?,?)', ('search_index', json.dumps(receipt)))
    c.commit()
    c.close()
    dump(ROOT / 'validation/search-index-checks.json', receipt)
    log('repairs', receipt)
    print(json.dumps(receipt), flush=True)


if __name__ == '__main__':
    main()
