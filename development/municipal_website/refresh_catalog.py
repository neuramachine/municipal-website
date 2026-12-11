"""Create a new local metadata snapshot; never edit the owner corpus or old snapshot."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3


def refresh(config_path, source, destination, municipality):
    config = json.loads(config_path.read_text())
    previous = Path(config['snapshot_database']).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    snapshot = destination / 'catalog.sqlite3'
    output_config = destination / 'catalog.json'
    if snapshot.exists() or output_config.exists():
        raise FileExistsError('Choose a new output directory; previous snapshots are preserved.')
    # Read-only connections and a single source transaction give one consistent
    # metadata view. The full-text index remains the existing read-only corpus.
    with sqlite3.connect(previous.as_uri() + '?mode=ro', uri=True) as old:
        with sqlite3.connect(snapshot) as target:
            old.backup(target)
    with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as live:
        live.execute('BEGIN')
        with sqlite3.connect(snapshot) as target:
            old_ids = {row[0] for row in target.execute('SELECT id FROM documents WHERE municipality=?', (municipality,))}
            new_ids = {row[0] for row in live.execute('SELECT id FROM documents WHERE municipality=?', (municipality,))}
            if not new_ids:
                raise ValueError('Municipality has no registered source documents.')
            tables = [('documents', 'id'), ('document_formats', 'document_id'),
                      ('expansion_scope', 'document_id'), ('source_urls', 'document_id')]
            for table, key in tables:
                columns = [row[1] for row in target.execute(f'PRAGMA table_info({table})')]
                live_columns = {row[1] for row in live.execute(f'PRAGMA table_info({table})')}
                if not set(columns) <= live_columns:
                    raise ValueError('Incompatible metadata schemas: ' + table)
                target.executemany(f'DELETE FROM {table} WHERE {key}=?', [(ident,) for ident in old_ids])
                quoted = ','.join('"' + column + '"' for column in columns)
                rows = live.execute(f'SELECT {quoted} FROM {table} WHERE {key} IN '
                                    '(SELECT id FROM documents WHERE municipality=?)', (municipality,))
                target.executemany(f'INSERT INTO {table} ({quoted}) VALUES ({",".join("?" for _ in columns)})', rows)
            assert target.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            membership = '\n'.join(ident + ':' + digest for ident, digest in target.execute('SELECT id,sha256 FROM documents ORDER BY id'))
            counts = {table: target.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table, _ in tables}
    result = dict(status='scope_pinned', captured_at=datetime.now(timezone.utc).isoformat(),
                  source_database=str(source.resolve()), snapshot_database=str(snapshot.resolve()),
                  previous_snapshot=str(previous), refreshed_municipality=municipality,
                  counts=counts, membership_sha256=hashlib.sha256(membership.encode()).hexdigest(),
                  scope='Updated metadata for the requested municipality; other snapshot membership retained. Existing path, hash and current exclusion checks still apply.',
                  source_database_written=False,
                  refresh_delta=dict(previous_documents=len(old_ids), current_documents=len(new_ids),
                                     added=sorted(new_ids-old_ids), removed=sorted(old_ids-new_ids)))
    output_config.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return output_config


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--municipality', required=True)
    args = parser.parse_args()
    print(refresh(args.config, args.source, args.output, args.municipality))
