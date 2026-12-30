"""Audit corpus organization read-only; source text accuracy is outside scope."""
from pathlib import Path
import collections
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import collect_2020 as k

PROTECTED = {'sealed_not_opened', 'excluded_by_existing_inventory', 'excluded_non_israeli'}


def reviewed_search_exclusions(db, active, issue):
    """Authenticate existing withholding decisions without creating new labels.

    Some source responses and failed native text are deliberately retained as
    evidence but withheld from search. Their saved review, DB review and source
    identity must agree; a metadata flag alone cannot waive the transport check.
    """
    excluded = set()
    receipts = []
    for row in db.execute("SELECT id,metadata_json FROM documents WHERE json_valid(metadata_json) AND (json_extract(metadata_json,'$.source_response_diagnostic.search_text_withdrawn')=1 OR json_type(metadata_json,'$.native_text_source_reviews') IS NOT NULL)"):
        did = row['id']
        if did not in active:
            continue
        metadata = json.loads(row['metadata_json'])
        decisions = []
        response = metadata.get('source_response_diagnostic', {})
        if response.get('search_text_withdrawn') is True:
            decisions.append((response['review_item_id'], response['original_source_review'], None, None))
        for review in metadata.get('native_text_source_reviews', []):
            if review.get('page_search_excluded') is True:
                decisions.append((review['item_id'], review['review_path'], review['page'], review.get('review_sha256')))
        for item_id, review_path, page, expected_review_hash in decisions:
            try:
                path = Path(review_path)
                assert path.resolve().is_relative_to(k.ROOT.resolve()), 'Review outside consolidated folder'
                review_hash = k.digest(path)
                if expected_review_hash:
                    assert review_hash == expected_review_hash, 'Saved review hash changed'
                matches = [r for r in json.loads(path.read_bytes())['items'] if r['item_id'] == item_id]
                assert len(matches) == 1, 'Review item missing or ambiguous'
                item = matches[0]
                assert item.get('independent_validation_label') is not None and item.get('final_label') is not None, 'Review incomplete'
                assert item['final_label'] == item['independent_validation_label'] or item.get('adjudication'), 'Unresolved disagreement'
                saved = []
                for record in db.execute('SELECT review_json FROM corpus_source_reviews WHERE document_id=?', (did,)):
                    value = json.loads(record[0])
                    value = value.get('review', value)
                    if value.get('item_id') == item_id:
                        saved.append(value)
                assert saved == [item], 'Database review differs from saved review'
                source = item['source']
                assert source['source_sha256'] == active[did]['sha256'], 'Review belongs to another original'
                assert k.digest(source['source_path']) == active[did]['sha256'] == k.digest(active[did]['source_path']), 'Original bytes changed'
                assert source.get('document_id', did) == did, 'Review document locator differs'
                if page is not None:
                    assert source['page'] == page, 'Review page locator differs'
                    raw = db.execute('SELECT raw_text FROM pages WHERE document_id=? AND page=?', (did, page)).fetchone()
                    assert raw is not None, 'Reviewed page missing'
                    candidate = Path(source['candidate_text_path']).read_bytes()
                    assert k.digest(source['candidate_text_path']) == source['candidate_text_sha256'], 'Reviewed candidate changed'
                    assert candidate == raw[0].encode('utf-8'), 'Page text differs from reviewed candidate'
                excluded.add((did, page))
                receipts.append({'document_id': did, 'page': page, 'item_id': item_id,
                                 'review_path': str(path), 'review_sha256': review_hash,
                                 'source_sha256': active[did]['sha256']})
            except (AssertionError, KeyError, TypeError, ValueError, OSError) as exc:
                issue('invalid_search_exclusion_evidence', document_id=did, page=page, item_id=item_id, reason=str(exc))
    return excluded, receipts


def audit():
    folder = k.OUT / 'finalization'
    folder.mkdir(parents=True, exist_ok=True)
    number = 1
    while (folder / f'organization-audit-{number}.json').exists():
        number += 1
    output = folder / f'organization-audit-{number}.json'
    errors_path = folder / f'organization-errors-{number}.jsonl'
    assert not errors_path.exists()
    counts = collections.Counter()
    totals = collections.Counter()
    started = time.monotonic()
    pressure = subprocess.check_output(['memory_pressure', '-Q'], text=True)
    percent = int(re.search(r'free percentage:\s+(\d+)', pressure)[1])
    available = int(subprocess.check_output(['sysctl', '-n', 'hw.memsize'], text=True)) * percent // 100
    # A full-size audit was observed around 1.5 GB RSS, including SQLite's
    # integrity scan. Use that measured scale instead of the small-fixture cost.
    assert available > 3_000_000_000, 'Insufficient available memory for the bounded streaming audit'
    resource = {'available_estimate_bytes': available, 'estimated_peak_additional_bytes': 2_000_000_000}
    with k.task_lock(), tempfile.TemporaryDirectory(prefix='corpus-audit-', dir=folder) as scratch, errors_path.open('x') as errors:
        os.environ['SQLITE_TMPDIR'] = scratch
        db = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA temp_store=FILE')
        db.execute('PRAGMA cache_size=-8192')
        db.execute('BEGIN')

        def issue(kind, **detail):
            counts[kind] += 1
            errors.write(json.dumps({'kind': kind, **detail}, ensure_ascii=False) + '\n')

        documents = {r['id']: dict(r) for r in db.execute('SELECT id,municipality,source_path,sha256,pages,text_pages,characters,retrieval_status FROM documents')}
        active = {did: d for did, d in documents.items() if d['retrieval_status'] not in PROTECTED}
        for row in db.execute('SELECT sha256,count(*) AS n FROM documents GROUP BY sha256 HAVING count(*)>1'):
            issue('duplicate_original_hash', sha256=row['sha256'], records=row['n'])
        for did, d in active.items():
            source = Path(d['source_path'])
            if not source.is_relative_to(k.ROOT) or not source.is_file():
                issue('original_path_not_consolidated_or_missing', document_id=did, path=str(source))
            if not re.fullmatch('[0-9a-f]{64}', d['sha256'] or ''):
                issue('invalid_original_hash', document_id=did)
        for table in ('document_formats', 'provenance'):
            for row in db.execute(f'SELECT d.id FROM documents d LEFT JOIN {table} t ON t.document_id=d.id WHERE t.document_id IS NULL'):
                if row['id'] in active:
                    issue('missing_' + table, document_id=row['id'])
        for table in ('collection_2020_sources', 'corpus_source_reviews'):
            for row in db.execute(f'SELECT t.document_id FROM {table} t LEFT JOIN documents d ON d.id=t.document_id WHERE t.document_id IS NOT NULL AND d.id IS NULL'):
                issue('orphan_' + table, document_id=row['document_id'])
        for row in db.execute('SELECT id FROM documents WHERE NOT json_valid(metadata_json)'):
            issue('invalid_document_metadata_json', document_id=row['id'])
        excluded, exclusion_receipts = reviewed_search_exclusions(db, active, issue)
        integrity = [r[0] for r in db.execute('PRAGMA integrity_check')]
        if integrity != ['ok']:
            issue('sqlite_integrity', result=integrity)
        foreign_keys = [list(r) for r in db.execute('PRAGMA foreign_key_check')]
        for row in foreign_keys:
            issue('foreign_key', evidence=row)
        fts_count = db.execute('SELECT count(*) FROM page_search_content').fetchone()[0]
        required_scratch = fts_count * 400 + 512_000_000
        assert shutil.disk_usage(folder).free > 25 * 1024**3 + required_scratch, 'Insufficient audit scratch reserve'
        resource['estimated_temporary_disk_bytes'] = required_scratch
        # A thin temporary key table avoids sorting or duplicating the full text.
        db.execute('CREATE TEMP TABLE search_keys(document_id TEXT,page INTEGER,search_row INTEGER,PRIMARY KEY(document_id,page)) WITHOUT ROWID')
        for row in db.execute('SELECT id,c0,c1 FROM page_search_content'):
            did, page = row['c0'], row['c1']
            try:
                db.execute('INSERT INTO temp.search_keys VALUES(?,?,?)', (did, page, row['id']))
            except sqlite3.IntegrityError:
                issue('duplicate_search_page', document_id=did, page=page)
            if did not in documents:
                issue('orphan_search_document', document_id=did, page=page)
        statistics = collections.defaultdict(lambda: [0, 0, 0])
        for row in db.execute('SELECT p.document_id,p.page FROM pages p LEFT JOIN documents d ON d.id=p.document_id WHERE d.id IS NULL'):
            issue('orphan_page_document', document_id=row['document_id'], page=row['page'])
        pages = db.execute("SELECT p.document_id,p.page,p.raw_text,s.search_row FROM pages p JOIN documents d ON d.id=p.document_id LEFT JOIN temp.search_keys s ON s.document_id=p.document_id AND s.page=p.page WHERE d.retrieval_status NOT IN ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli') ORDER BY p.document_id,p.page")
        lookup = db.cursor()
        for row in pages:
            did = row['document_id']
            if did not in documents:
                issue('orphan_page_document', document_id=did, page=row['page'])
                continue
            if did not in active:
                continue
            raw = row['raw_text']
            stats = statistics[did]
            stats[0] += 1
            stats[1] += bool(raw.strip())
            stats[2] += len(raw)
            if row['page'] != stats[0]:
                issue('nonsequential_page_locator', document_id=did, page=row['page'], expected=stats[0])
            search_row = row['search_row']
            withheld = (did, None) in excluded or (did, row['page']) in excluded
            if not withheld and bool(raw.strip()) != (search_row is not None):
                issue('search_presence_mismatch', document_id=did, page=row['page'])
            if search_row is not None:
                stored = lookup.execute('SELECT c2 FROM page_search_content WHERE id=?', (search_row,)).fetchone()[0]
                # Search alternatives may vary by index version, but the exact
                # raw page must remain its prefix; this is a transport check.
                if withheld and stored.strip():
                    issue('withheld_page_present_in_search', document_id=did, page=row['page'])
                elif not withheld and not stored.startswith(raw):
                    issue('search_raw_prefix_mismatch', document_id=did, page=row['page'])
                totals['search_pages_checked'] += 1
            if withheld:
                totals['reviewed_withheld_pages_checked'] += 1
            totals['active_pages_checked'] += 1
            if totals['active_pages_checked'] % 100000 == 0:
                errors.flush()
                print(json.dumps({'pages_checked': totals['active_pages_checked'], 'issue_counts': dict(counts)}), flush=True)
        for did, d in active.items():
            actual = statistics[did]
            expected = [d['pages'], d['text_pages'], d['characters']]
            if actual != expected:
                issue('document_page_counters', document_id=did, stored=expected, observed=actual)
        for row in db.execute('SELECT s.document_id,s.page FROM temp.search_keys s LEFT JOIN pages p ON p.document_id=s.document_id AND p.page=s.page WHERE p.document_id IS NULL'):
            issue('search_page_without_raw_page', document_id=row['document_id'], page=row['page'])
        totals.update(documents=len(documents), active_originals=len(active), protected_records=len(documents)-len(active), search_records=fts_count)
        formats = dict(db.execute('SELECT f.media_type,count(*) FROM document_formats f JOIN documents d ON d.id=f.document_id GROUP BY f.media_type'))
        statuses = dict(db.execute('SELECT retrieval_status,count(*) FROM documents GROUP BY retrieval_status'))
        pending_reviews = db.execute('SELECT count(*) FROM corpus_source_reviews WHERE document_id IS NULL').fetchone()[0]
        db.close()
        errors.flush()
    result = {'at': k.now(), 'passed': not counts, 'totals': dict(totals), 'issue_counts': dict(counts), 'errors': str(errors_path), 'formats': formats, 'retrieval_statuses': statuses, 'unattached_source_reviews': pending_reviews, 'sqlite_integrity': integrity, 'foreign_key_errors': foreign_keys, 'resources': resource, 'seconds': round(time.monotonic()-started, 2), 'temporary_files_removed': not Path(scratch).exists(), 'scope': 'Read-only database organization, source-path consolidation, duplicate identities, page counters and search/raw transport. Protected source text not inspected. This does not validate OCR, dates, municipality authorship, semantic decisions or municipal coverage completeness.'}
    result['authenticated_search_exclusions'] = exclusion_receipts
    k.dump(output, result)
    print(json.dumps({'output': str(output), 'passed': result['passed'], 'totals': result['totals'], 'issue_counts': result['issue_counts']}), flush=True)
    if not result['passed']:
        raise SystemExit('Organization audit found issues; preserve evidence and repair only supported defects.')


if __name__ == '__main__':
    audit()
