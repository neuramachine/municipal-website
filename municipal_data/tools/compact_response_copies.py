"""Share duplicate download storage without removing files or source references.

Responses used by earlier original-copy receipts remain anchors and are never
replaced. Each operation has a durable backup and checks bytes and OS metadata.
This changes only the extra response's inode and creation/change times.
"""
from pathlib import Path
import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess

import collect_2020 as k
from compact_document_copies import (
    attributes, metadata, checked, CLONE, COPY, sync_directory,
    database_signatures, FORMATS, PROTECTED,
)

AREA = k.OUT / 'finalization/response_copy_compaction'


def replace_extra(source, target, expected_sha256, work, item_id, record):
    """Replace one extra copy; preserve its own metadata and both file paths."""
    source, target = Path(source), Path(target)
    a, b = source.stat(), target.stat()
    assert not source.is_symlink() and not target.is_symlink()
    assert stat.S_ISREG(a.st_mode) and stat.S_ISREG(b.st_mode)
    assert a.st_dev == b.st_dev and a.st_ino != b.st_ino
    assert a.st_nlink == b.st_nlink == 1
    assert a.st_uid == b.st_uid == os.getuid() and not a.st_flags and not b.st_flags
    assert a.st_size == b.st_size
    assert k.digest(source) == k.digest(target) == expected_sha256
    assert attributes(source) == attributes(target), 'Extended attributes differ; no replacement attempted'
    source_metadata, target_metadata = metadata(source), metadata(target)
    backup, replacement = work / (item_id + '.backup'), work / (item_id + '.clone')
    assert not backup.exists() and not replacement.exists()
    record({'item_id': item_id, 'status': 'started', 'source': str(source), 'target': str(target),
        'sha256': expected_sha256, 'bytes': b.st_size, 'source_inode': a.st_ino,
        'target_inode': b.st_ino, 'source_metadata': source_metadata,
        'target_metadata': target_metadata, 'backup': str(backup), 'replacement': str(replacement)})
    try:
        os.link(target, backup)
        checked(CLONE, os.fsencode(source), os.fsencode(replacement), 1)
        checked(COPY, os.fsencode(backup), os.fsencode(replacement), None, 7)
        assert k.digest(replacement) == k.digest(backup) == expected_sha256
        assert metadata(replacement) == target_metadata
        with replacement.open('rb') as stream:
            os.fsync(stream.fileno())
        assert target.stat().st_ino == b.st_ino and metadata(target) == target_metadata
        os.replace(replacement, target)
        sync_directory(target.parent)
        assert k.digest(source) == k.digest(target) == k.digest(backup) == expected_sha256
        assert metadata(source) == source_metadata and metadata(target) == target_metadata
        assert source.stat().st_ino == a.st_ino != target.stat().st_ino
        assert source.stat().st_nlink == target.stat().st_nlink == 1
        backup.unlink()
        sync_directory(work)
    except Exception as exc:
        restored = False
        if backup.exists() and k.digest(backup) == expected_sha256:
            if target.exists() and k.digest(target) == expected_sha256:
                os.replace(backup, target)
                sync_directory(target.parent)
                restored = True
        record({'item_id': item_id, 'status': 'failed', 'error': repr(exc),
            'target_restored': restored, 'backup': str(backup), 'replacement': str(replacement)})
        raise
    result = {'item_id': item_id, 'status': 'verified', 'source': str(source), 'target': str(target),
        'sha256': expected_sha256, 'bytes': b.st_size, 'source_inode': a.st_ino,
        'prior_target_inode': b.st_ino, 'new_target_inode': target.stat().st_ino,
        'source_metadata': source_metadata, 'target_metadata': target_metadata,
        'bytes_and_metadata_preserved': True, 'separate_files': True, 'temporary_files_removed': True}
    record(result)
    return result


def select_candidates(limit, max_bytes):
    """Exclude all protected bodies and prior receipt anchors before opening bytes."""
    anchors = set()
    copy_log = k.ROOT / 'logs/source-copy.jsonl'
    if copy_log.exists():
        for line in copy_log.open():
            anchors.add(json.loads(line)['source_path'])
    for path in (k.OUT / 'finalization/document_copy_compaction').glob('selection-*.json'):
        for row in json.loads(path.read_text())['items']:
            anchors.add(row['response'])
    done = set()
    for path in AREA.glob('receipts-*.jsonl'):
        for line in path.open():
            row = json.loads(line)
            if row['status'] == 'verified':
                done.add((row['target'], row['sha256']))
                anchors.add(row['source'])
    db = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
    protected = {row[0] for row in db.execute("SELECT sha256 FROM documents WHERE retrieval_status IN ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli')")}
    protected_urls = {k.canonical(row[0]) for row in db.execute("SELECT url FROM source_urls WHERE document_id IN (SELECT id FROM documents WHERE retrieval_status IN ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli'))") if row[0].startswith(('http://', 'https://'))}
    allowed = {row[0] for row in db.execute('SELECT d.sha256,f.extension,d.retrieval_status FROM documents d JOIN document_formats f ON f.document_id=d.id') if row[1] in FORMATS and row[2] not in PROTECTED}
    # Original paths, including any legacy paths, must never become targets.
    anchors.update(row[0] for row in db.execute('SELECT source_path FROM documents') if row[0])
    db.close()
    state = sqlite3.connect(k.STATE.as_uri() + '?mode=ro', uri=True)
    groups = collections.defaultdict(set)
    for sha, path, url in state.execute("SELECT sha256,path,url FROM frontier WHERE state IN ('imported_new','duplicate_bytes') AND sha256 IS NOT NULL AND path IS NOT NULL"):
        if sha in protected or sha not in allowed or k.canonical(url) in protected_urls:
            continue
        p = Path(path)
        if not p.is_symlink() and p.resolve().is_relative_to((k.OUT / 'responses').resolve()):
            groups[sha].add(path)
    state.close()
    candidates = []
    for sha, paths in groups.items():
        valid = []
        for path in sorted(paths):
            p = Path(path)
            info = p.stat()
            if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1 and not info.st_flags:
                valid.append((path, info))
        if len(valid) < 2:
            continue
        # Prefer the response whose blocks already back an original file.
        valid.sort(key=lambda item: (item[0] not in anchors, item[0]))
        source, source_info = valid[0]
        for target, info in valid[1:]:
            if target in anchors or (target, sha) in done:
                continue
            if info.st_size < 1024**2 or info.st_size != source_info.st_size or info.st_dev != source_info.st_dev or info.st_ino == source_info.st_ino:
                continue
            candidates.append({'source': source, 'target': target, 'sha256': sha, 'bytes': info.st_size,
                'source_inode': source_info.st_ino, 'target_inode': info.st_ino})
    candidates.sort(key=lambda row: (-row['bytes'], row['target']))
    selected, held, total = [], [], 0
    for row in candidates:
        if total + row['bytes'] > max_bytes:
            continue
        if attributes(Path(row['source'])) != attributes(Path(row['target'])):
            held.append({'target': row['target'], 'reason': 'Extended attributes differ; no file change.'})
            continue
        row['item_id'] = f'RC{len(selected) + 1:04d}'
        selected.append(row)
        total += row['bytes']
        if len(selected) == limit:
            break
    assert all(row['target'] not in anchors and row['sha256'] not in protected for row in selected)
    return selected, held, {'prior_receipt_and_original_anchors': len(anchors), 'protected_hashes': len(protected), 'candidate_pairs_before_metadata_check': len(candidates)}


def compact(limit, max_bytes, fixture_check):
    assert 1 <= limit <= 100 and 0 < max_bytes <= 2 * 1024**3
    proof = json.loads(Path(fixture_check).read_text())
    assert proof['passed'] and proof['fixture_cleanup_verified']
    assert proof['implementation_sha256'] == k.digest(__file__)
    assert proof['helper_sha256'] == k.digest(k.ROOT / 'tools/compact_document_copies.py')
    for name, expected in {
        'clone-space-check.json': '1a5156ee8ffafa9030474209c058afa848f247a4f2b44d91d495174a8ba2f2f1',
        'clone-capability-check-2.json': '393f265ba64c80f2028c2d4bb446e2891eaf2add67278f6dca24a45ea7909351',
    }.items():
        path = k.OUT / 'finalization' / name
        assert k.digest(path) == expected and json.loads(path.read_text())['passed']
    pressure = subprocess.check_output(['memory_pressure', '-Q'], text=True)
    available = int(subprocess.check_output(['sysctl', '-n', 'hw.memsize'], text=True)) * int(re.search(r'free percentage:\s+(\d+)', pressure)[1]) // 100
    assert available > 2 * 1024**3
    minimum_free = 2 * 1024**3
    with k.task_lock():
        AREA.mkdir(exist_ok=True)
        for path in AREA.glob('selection-*.json'):
            check = AREA / ('checks-' + path.stem.split('-')[-1] + '.json')
            assert check.exists() and json.loads(check.read_text())['passed'], 'Reconcile unfinished response storage pass first'
        number = 1
        while (AREA / f'selection-{number}.json').exists():
            number += 1
        selection_path, journal_path, check_path = (AREA / f'{kind}-{number}{suffix}' for kind, suffix in [('selection','.json'), ('receipts','.jsonl'), ('checks','.json')])
        selected, held, selection_counts = select_candidates(limit, max_bytes)
        assert selected, 'No eligible extra response copies; no files changed'
        free_before = shutil.disk_usage(k.ROOT).free
        assert free_before > minimum_free
        signatures = database_signatures()
        for row in selected:
            assert k.digest(row['source']) == k.digest(row['target']) == row['sha256']
            row['source_metadata'] = metadata(Path(row['source']))
            row['target_metadata'] = metadata(Path(row['target']))
        work = AREA / f'work-{number}'
        work.mkdir()
        k.dump(selection_path, {'at': k.now(), 'items': selected, 'held': held, 'selection_counts': selection_counts,
            'database_signatures_before': signatures, 'free_disk_before': free_before,
            'available_memory_estimate_bytes': available, 'estimated_peak_memory_bytes': 1024**3,
            'minimum_free_disk_bytes': minimum_free, 'fixture_check': str(fixture_check),
            'fixture_check_sha256': k.digest(fixture_check), 'implementation_sha256': k.digest(__file__),
            'scope': 'Extra captured document response files only; preserve paths, bytes and OS metadata. Original files and previous copy-receipt anchors are excluded as targets. No database changes or semantic validation.'})
        results = []
        with journal_path.open('x') as journal:
            def record(row):
                journal.write(json.dumps(row, ensure_ascii=True) + '\n')
                journal.flush()
                os.fsync(journal.fileno())
            for row in selected:
                assert shutil.disk_usage(k.ROOT).free > minimum_free
                assert Path(row['source']).stat().st_ino == row['source_inode']
                assert Path(row['target']).stat().st_ino == row['target_inode']
                assert metadata(Path(row['source'])) == row['source_metadata']
                assert metadata(Path(row['target'])) == row['target_metadata']
                result = replace_extra(row['source'], row['target'], row['sha256'], work, row['item_id'], record)
                results.append(result)
                print(json.dumps({key: result[key] for key in ('item_id','status','bytes')}), flush=True)
        assert not list(work.iterdir())
        work.rmdir()
        assert database_signatures() == signatures
        free_after = shutil.disk_usage(k.ROOT).free
        k.dump(check_path, {'at': k.now(), 'passed': True, 'response_copies': len(results),
            'logical_duplicate_bytes_shared': sum(row['bytes'] for row in results),
            'free_disk_before': free_before, 'free_disk_after': free_after,
            'observed_free_disk_change': free_after - free_before,
            'database_file_signatures_unchanged': True, 'originals_and_copy_receipt_anchors_replaced': 0,
            'all_temporary_files_removed': True, 'selection': str(selection_path), 'receipts': str(journal_path),
            'scope': 'Byte/metadata-preserving response-file storage sharing. Observed physical free-space change includes other system activity; logical duplicate bytes are not a measured physical-savings guarantee.'})
        print(json.dumps({'checks': str(check_path), 'passed': True, 'response_copies': len(results), 'free_disk_bytes': free_after}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, required=True)
    parser.add_argument('--max-bytes', type=int, required=True)
    parser.add_argument('--fixture-check', type=Path, required=True)
    args = parser.parse_args()
    compact(args.limit, args.max_bytes, args.fixture_check)
