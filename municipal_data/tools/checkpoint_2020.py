"""Read-only corpus checks and explicit, provisional coverage counts."""
import collections
import json
import sqlite3
from pathlib import Path
import collect_2020 as k


def checkpoint():
    # Hold the acquisition lock so this checkpoint describes one completed batch.
    with k.task_lock():
        before = json.loads((k.OUT / 'before.json').read_text())['documents']
        c = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
        c.row_factory = sqlite3.Row
        c.execute('BEGIN')
        documents = list(c.execute('SELECT id,sha256,source_path,municipality,pages,text_pages,retrieval_status FROM documents'))
        current = {r['id']: r['sha256'] for r in documents}
        baseline_changes = [did for did, sha in before.items() if current.get(did) != sha]
        fresh = [r for r in documents if r['id'] not in before]
        file_errors, page_errors = [], []
        for r in fresh:
            if r['retrieval_status'] in {'sealed_not_opened', 'excluded_by_existing_inventory', 'excluded_non_israeli'}:
                continue
            source = Path(r['source_path'])
            if not source.is_file() or k.digest(source) != r['sha256']:
                file_errors.append(r['id'])
            texts = [row[0] for row in c.execute('SELECT raw_text FROM pages WHERE document_id=?', (r['id'],))]
            if len(texts) != r['pages'] or sum(bool(t.strip()) for t in texts) != r['text_pages']:
                page_errors.append(r['id'])
        integrity = [r[0] for r in c.execute('PRAGMA quick_check')]
        foreign_keys = [list(r) for r in c.execute('PRAGMA foreign_key_check')]
        excluded = {'sealed_not_opened', 'excluded_by_existing_inventory', 'excluded_non_israeli'}
        cities = {}
        for r in c.execute('SELECT municipality,metadata_json,retrieval_status,f.extension FROM documents d LEFT JOIN document_formats f ON f.document_id=d.id'):
            if r['retrieval_status'] in excluded:
                continue
            city = r['municipality'] or 'Unassigned'
            bucket = cities.setdefault(city, {'originals': 0, 'formats': collections.Counter(),
                                              'retrieval_statuses': collections.Counter(),
                                              'new_collection_scope_hints': collections.Counter(),
                                              'new_collection_year_hints': collections.Counter()})
            bucket['originals'] += 1
            bucket['formats'][r['extension'] or 'unknown'] += 1
            bucket['retrieval_statuses'][r['retrieval_status']] += 1
            m = json.loads(r['metadata_json'])
            if m.get('acquisition_collection') == 'expansion_2020':
                bucket['new_collection_scope_hints'][m.get('scope_status', 'unknown')] += 1
                for year in set(m.get('catalog_year_strings') or []):
                    bucket['new_collection_year_hints'][str(year)] += 1
        authorities = []
        for r in c.execute('SELECT authority_code,municipality,primary_site_candidate,validation_json FROM municipal_authority_catalog ORDER BY authority_code'):
            review = json.loads(r['validation_json']) if r['validation_json'] else None
            authorities.append({'code': r['authority_code'], 'municipality': r['municipality'],
                                'website_candidate': r['primary_site_candidate'],
                                'identity_review': review.get('final_label') if review else 'validation_not_run',
                                'originals': cities.get(r['municipality'], {}).get('originals', 0)})
        c.close()
        s = sqlite3.connect(k.STATE.as_uri() + '?mode=ro', uri=True)
        frontier = dict(s.execute('SELECT state,count(*) FROM frontier GROUP BY state'))
        s.close()
        number = 1
        while (k.OUT / f'checks-{number}.json').exists():
            number += 1
        checks = {'at': k.now(), 'baseline_rows_checked': len(before),
                  'baseline_id_hash_changes': baseline_changes, 'new_documents': len(fresh),
                  'new_original_hashes_checked': len(fresh), 'original_hash_failures': file_errors,
                  'new_page_count_errors': page_errors, 'quick_check': integrity,
                  'foreign_key_errors': foreign_keys,
                  'passed': not (baseline_changes or file_errors or page_errors or foreign_keys) and integrity == ['ok'],
                  'scope': 'Byte identity and database structure; not extraction or semantic accuracy. Protected baseline source bytes are not opened.'}
        coverage = {'at': checks['at'], 'active_originals': sum(x['originals'] for x in cities.values()),
                    'non_content_response_records': sum(r['retrieval_status'] in {'source_response_empty','source_access_gate','source_error_response'} for r in documents),
                    'municipalities_with_originals': sum(x['originals'] > 0 for x in authorities),
                    'cities': cities, 'authority_register': authorities, 'frontier': frontier,
                    'coverage_complete': False,
                    'interpretation': 'Catalog years and municipality bindings are provisional unless separately source reviewed. Counts do not establish completeness; raw retrieval text is not accepted semantic evidence.'}
        k.dump(k.OUT / f'checks-{number}.json', checks)
        k.dump(k.OUT / f'coverage-{number}.json', coverage)
        print(json.dumps({'checks': str(k.OUT / f'checks-{number}.json'), 'passed': checks['passed'],
                          'active_originals': coverage['active_originals'], 'new_originals': len(fresh),
                          'municipalities_with_originals': coverage['municipalities_with_originals'],
                          'katzrin_originals': cities.get('Katzrin', {}).get('originals'), 'frontier': frontier}))
        if not checks['passed']:
            raise SystemExit('Checkpoint failed; inspect the saved check before further corpus writes.')


if __name__ == '__main__':
    checkpoint()
