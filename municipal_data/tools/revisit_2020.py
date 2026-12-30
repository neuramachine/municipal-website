"""Recover embedded and external pointers from already saved original pages."""
import argparse
import json
from pathlib import Path
import collect_2020 as k


def revisit(limit):
    with k.task_lock():
        c = k.state_db()
        c.execute('CREATE TABLE IF NOT EXISTS page_revisits(city TEXT,url TEXT,rule_version TEXT,at TEXT,sha256 TEXT,result_json TEXT,PRIMARY KEY(city,url,rule_version))')
        version = 'serialized_and_gif_url_v3'
        rows = list(c.execute("""SELECT f.* FROM frontier f
            LEFT JOIN page_revisits r ON r.city=f.city AND r.url=f.url AND r.rule_version=?
            WHERE r.url IS NULL AND f.path IS NOT NULL
            AND (json_extract(f.meta,'$.source_capture_type')='official_web_page'
                 OR (f.kind IN ('catalog','catalog_year') AND f.state='discovery_saved'))
            ORDER BY f.depth,f.priority,f.city,f.url LIMIT ?""", (version, limit)))
        start = c.execute('SELECT count(*) FROM frontier').fetchone()[0]
        external_start = c.execute("SELECT count(*) FROM discoveries WHERE kind='external_page'").fetchone()[0]
        for row in rows:
            source = Path(row['path'])
            if k.digest(source) != row['sha256']:
                raise ValueError('Saved original changed: ' + str(source))
            before = c.execute('SELECT count(*) FROM frontier').fetchone()[0]
            result = {'path': str(source), 'sha256': row['sha256'], 'media': row['media'],
                      'final_url': row['final_url'], 'headers': {}}
            # Discovery is replayed from original bytes. Existing document text,
            # dates, reviews, originals and ingestion states are not replaced.
            state, metadata = k.process(c, row, result)
            receipt = {'source_processing_state': state,
                       'new_pointers': c.execute('SELECT count(*) FROM frontier').fetchone()[0] - before,
                       'html_decoding_used_replacement_characters': metadata.get('html_decoding_used_replacement_characters'),
                       'source_html_encoding': metadata.get('source_html_encoding')}
            if receipt['html_decoding_used_replacement_characters']:
                print(json.dumps({'status':'needs_review','source_path':str(source),'city':row['city'],
                    'reason':'HTML decoding used replacement characters; original bytes remain unchanged.',
                    'next_step':'Inspect original encoding and displayed source before accepting its extracted text.'}),flush=True)
            c.execute('INSERT INTO page_revisits VALUES(?,?,?,?,?,?)',
                      (row['city'], row['url'], version, k.now(), row['sha256'], json.dumps(receipt)))
            c.commit()
        report = {'pages_revisited': len(rows),
                  'new_pointers': c.execute('SELECT count(*) FROM frontier').fetchone()[0] - start,
                  'new_external_pointers': c.execute("SELECT count(*) FROM discoveries WHERE kind='external_page'").fetchone()[0] - external_start,
                  'network_requests': 0, 'original_bytes_and_corpus_text_changed': False}
        c.close()
        print(json.dumps(report), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--limit', type=int, default=500)
    revisit(p.parse_args().limit)
