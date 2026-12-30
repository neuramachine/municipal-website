"""Exercise text ingestion on known bytes in a disposable corpus, offline."""
from pathlib import Path
import json
import sqlite3
import tempfile
import collect_2020 as k
import corpus


def check():
    output = k.OUT / 'finalization/plaintext-decoding-fixture-checks.json'
    assert not output.exists()
    real = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
    tables = ('documents', 'pages', 'page_search', 'document_formats',
              'source_urls', 'provenance')
    schemas = [real.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()[0]
               for name in tables]
    real.close()
    # Expected text comes from explicit fixture literals, not another extractor.
    cases = [('hebrew', 'שלום\nknown text', 'שלום\r\nknown text'.encode('utf-8')),
             ('arabic', 'مرحبا\n123', 'مرحبا\n123'.encode('utf-8')),
             ('literal_replacement', 'source �', 'source �'.encode('utf-8')),
             ('invalid_bytes', None, b'\xff\xfe\x80not-utf8')]
    results = []
    with tempfile.TemporaryDirectory(prefix='municipal-plaintext-check-') as temp:
        root = Path(temp)
        corpus.ROOT = k.ROOT = root
        corpus.DB = k.DB = root / 'fixture.sqlite3'
        k.OUT = root / 'acquisition'
        k.OUT.mkdir()
        k.STATE = k.OUT / 'state.sqlite3'
        (root / 'logs').mkdir()
        db = corpus.connect()
        for schema in schemas:
            db.execute(schema)
        db.commit()
        db.close()
        state = k.state_db()
        keys = []
        for name, expected, raw in cases:
            path = root / (name + '.txt')
            path.write_bytes(raw)
            url = 'https://fixture.invalid/' + name + '.txt'
            meta = {'actual_media': 'text/plain', 'actual_extension': '.txt',
                    'scope_status': 'date_unknown_needs_review'}
            state.execute("INSERT INTO frontier(city,url,kind,meta,state,path,sha256,final_url,checked_at) VALUES(?,?,?,?,'ready',?,?,?,?)",
                          ('Fixture', url, 'file', json.dumps(meta), str(path), k.digest(path), url, k.now()))
            keys.append(('Fixture', url))
        state.commit()
        state.close()
        k.ingest(limit=len(keys), source_keys=keys)
        db = corpus.connect()
        for name, expected, raw in cases:
            sha = k.digest(root / (name + '.txt'))
            doc = db.execute('SELECT * FROM documents WHERE sha256=?', (sha,)).fetchone()
            assert Path(doc['source_path']).read_bytes() == raw
            pages = list(db.execute('SELECT raw_text FROM pages WHERE document_id=?', (doc['id'],)))
            search = list(db.execute('SELECT text FROM page_search WHERE document_id=?', (doc['id'],)))
            if expected is None:
                assert doc['retrieval_status'] == 'index_failed'
                assert not pages and not search
                assert doc['pages'] == doc['text_pages'] == doc['characters'] == 0
                assert 'decode' in json.loads(doc['metadata_json'])['processing_reason']
            else:
                assert doc['retrieval_status'] == 'native_text_indexed'
                assert [r[0] for r in pages] == [expected]
                assert len(search) == 1 and search[0][0].startswith(expected)
            results.append({'case': name, 'passed': True,
                            'expected_from_literal_fixture': expected,
                            'retrieval_status': doc['retrieval_status'], 'original_bytes_unchanged': True})
        db.close()
    assert not root.exists()
    corpus.dump(output, {'at': corpus.now(), 'passed': True, 'items': results,
        'fixture_cleanup_verified': True, 'network_requests': 0, 'real_corpus_mutations': 0,
        'scope': 'Known-byte integration checks, including invalid-byte abstention. No source semantic labels or encoding inference.'})
    print(json.dumps({'passed': True, 'cases': len(results), 'output': str(output)}))


if __name__ == '__main__':
    check()
