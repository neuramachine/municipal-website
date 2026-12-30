"""Search source passages with exact document/page locators, without new claims."""
import argparse
from contextlib import closing
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / 'database/corpus.sqlite3'


def search(query, municipality=None, limit=20):
    words = re.findall(r'\w+', unicodedata.normalize('NFKC', query))[:16]
    if not words:
        return {'count': 0, 'results': [], 'retrieval_only': True}
    expression = ' AND '.join('("' + word + '" OR "' + word[::-1] + '")' for word in words)
    where = 'page_search MATCH ?'
    values = [expression]
    if municipality:
        where += ' AND d.municipality=?'
        values.append(municipality)
    with closing(sqlite3.connect('file:' + str(DATABASE) + '?mode=ro', uri=True)) as c:
        c.row_factory = sqlite3.Row
        join = 'page_search s JOIN documents d ON d.id=s.document_id LEFT JOIN document_formats f ON f.document_id=d.id'
        count = c.execute('SELECT count(*) FROM ' + join + ' WHERE ' + where, values).fetchone()[0]
        rows = c.execute('SELECT d.id,d.municipality,d.source_path,d.sha256,s.page,d.retrieval_status,d.semantic_status,f.media_type '
                         'FROM ' + join + ' WHERE ' + where + ' ORDER BY rank,d.id,s.page LIMIT ?', values + [max(1, min(limit,100))]).fetchall()
        results = []
        for row in rows:
            result = dict(row)
            result['raw_text'] = c.execute('SELECT raw_text FROM pages WHERE document_id=? AND page=?', (row['id'], row['page'])).fetchone()[0]
            result['source_urls'] = [r[0] for r in c.execute('SELECT url FROM source_urls WHERE document_id=?', (row['id'],))]
            result['locator_kind'] = 'pdf_page' if row['media_type'] == 'application/pdf' else 'sheet_or_document_section'
            results.append(result)
    return {'count': count, 'results': results, 'retrieval_only': True,
            'semantic_limit': 'Raw source discovery. A hit is not a verified decision, identity, or relationship.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('query')
    parser.add_argument('--municipality')
    parser.add_argument('--limit', type=int, default=20)
    args = parser.parse_args()
    print(json.dumps(search(args.query, args.municipality, args.limit), ensure_ascii=False, indent=2))
