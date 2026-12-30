"""Copy existing research records into the consolidated source database.

This preserves the previous labels and review artifacts verbatim. It neither
creates nor promotes semantic relationships and never writes a live database.
"""
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
from corpus import ROOT, PROJECT, connect, dump, now


def integrate():
    source = PROJECT / 'development/municipal_context_research_v2/data/research.sqlite3'
    c = connect()
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='research_records'").fetchone():
        raise SystemExit('Research snapshot already imported; preserve its original review evidence.')
    # Read a transactionally consistent snapshot while the other session works.
    with tempfile.TemporaryDirectory(prefix='municipal-research-') as temp:
        snapshot = Path(temp) / 'research.sqlite3'
        src = sqlite3.connect('file:' + str(source) + '?mode=ro', uri=True)
        saved = sqlite3.connect(snapshot)
        src.backup(saved)
        src.close()
        tables = [(name, sql) for name, sql in saved.execute("SELECT name,sql FROM sqlite_master WHERE type='table'")
                  if name != 'search' and not name.startswith(('search_', 'sqlite_'))]
        counts = {}
        for name, _ in tables:
            columns = list(saved.execute('PRAGMA table_info("' + name + '")'))
            definitions = ','.join('"' + row[1] + '" ' + (row[2] or 'TEXT') for row in columns)
            c.execute('CREATE TABLE "research_' + name + '"(' + definitions + ')')
            rows = saved.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall()
            c.executemany('INSERT INTO "research_' + name + '" VALUES(' + ','.join('?' for _ in columns) + ')', rows)
            # Compare the actual full copied values, not only row counts.
            copied = [tuple(r) for r in c.execute('SELECT * FROM "research_' + name + '" ORDER BY rowid')]
            if copied != rows:
                raise ValueError('Research snapshot mismatch: ' + name)
            counts['research_' + name] = len(rows)
        c.execute('CREATE INDEX research_record_id ON research_records(id)')
        c.execute('CREATE INDEX research_record_source ON research_records(source_sha256)')
        c.execute('''CREATE VIEW existing_record_documents AS
          SELECT r.id AS record_id,d.id AS document_id,r.municipality_id,
                 r.status AS existing_record_status,r.origin,d.source_path,d.sha256
          FROM research_records r JOIN documents d ON d.sha256=r.source_sha256''')
        snapshot_sha = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        receipt = {'at': now(), 'source_database': str(source), 'snapshot_sha256': snapshot_sha,
                   'copied_tables': counts, 'comparison': 'Every value in every copied row equals the consistent source snapshot',
                   'existing_record_document_links': c.execute('SELECT count(*) FROM existing_record_documents').fetchone()[0],
                   'new_semantic_decisions': 0, 'new_semantic_links': 0,
                   'review_status': 'Existing review statuses copied unchanged; no new semantic labels admitted',
                   'live_database_modified': False}
        c.execute('INSERT INTO corpus_metadata VALUES(?,?)', ('research_snapshot', json.dumps(receipt, ensure_ascii=False)))
        c.commit()
        saved.close()
    c.close()
    dump(ROOT / 'metadata/research-import.json', receipt)
    print(json.dumps(receipt, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    integrate()
