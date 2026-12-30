"""Share storage for identical task-owned document copies; preserve their paths.

Only 2020-expansion documents with a matching saved response are eligible.
Native APFS clones remain independent files. A temporary hard-link backup keeps
the prior inode until the replacement's bytes and metadata have been checked.
No corpus or acquisition database row is written by this maintenance tool.
"""
from pathlib import Path
import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import collect_2020 as k

FOLDER = k.OUT / 'finalization' / 'document_copy_compaction'
FORMATS = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx',
           '.rtf', '.txt', '.csv', '.odt', '.ods'}
PROTECTED = {'sealed_not_opened', 'excluded_by_existing_inventory', 'excluded_non_israeli'}
LIB = ctypes.CDLL(None, use_errno=True)
CLONE = LIB.clonefile
CLONE.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
CLONE.restype = ctypes.c_int
COPY = LIB.copyfile
COPY.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
COPY.restype = ctypes.c_int
LIST_ATTRS = LIB.listxattr
LIST_ATTRS.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
LIST_ATTRS.restype = ctypes.c_ssize_t
GET_ATTR = LIB.getxattr
GET_ATTR.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p,
                     ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
GET_ATTR.restype = ctypes.c_ssize_t


def checked(function, *args):
    if function(*args) != 0:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))


def attributes(path):
    encoded = os.fsencode(path)
    size = LIST_ATTRS(encoded, None, 0, 0)
    if size < 0:
        raise OSError(ctypes.get_errno(), 'listxattr failed')
    assert size <= 1_000_000, 'Attribute-name metadata exceeds this bounded pass'
    if not size:
        return {}
    names = ctypes.create_string_buffer(size)
    assert LIST_ATTRS(encoded, names, size, 0) == size
    values = {}
    for name in filter(None, names.raw[:size].split(b'\0')):
        length = GET_ATTR(encoded, name, None, 0, 0, 0)
        if length < 0:
            raise OSError(ctypes.get_errno(), 'getxattr failed')
        assert length <= 16_000_000, 'Extended attribute exceeds this bounded pass'
        value = ctypes.create_string_buffer(max(length, 1))
        assert GET_ATTR(encoded, name, value, length, 0, 0) == length
        values[os.fsdecode(name)] = hashlib.sha256(value.raw[:length]).hexdigest()
    return values


def metadata(path):
    info = path.stat()
    values = {key: getattr(info, key) for key in
              ('st_mode', 'st_uid', 'st_gid', 'st_mtime_ns', 'st_flags')}
    values['extended_attributes'] = attributes(path)
    values['acl'] = subprocess.check_output(['/bin/ls', '-leb', str(path)], text=True).splitlines()[1:]
    return values


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def database_signatures():
    paths = [k.DB, k.STATE, Path(str(k.DB) + '-wal'), Path(str(k.STATE) + '-wal')]
    return {str(p): {'bytes': p.stat().st_size, 'mtime_ns': p.stat().st_mtime_ns}
            for p in paths if p.exists()}


def compact(limit, max_bytes, space_recovery=False):
    assert 1 <= limit <= 100 and 0 < max_bytes <= 5 * 1024**3
    capability = k.OUT / 'finalization/clone-capability-check-2.json'
    proof = json.loads(capability.read_text())
    assert proof['passed'] and proof['fixture_cleanup_verified']
    # Recovery only shares existing blocks; native clone failure never falls
    # back to allocating a full content copy. Keep ordinary collection/import
    # limits unchanged and require a separate measured temporary-space proof.
    minimum_free = 25 * 1024**3 + 512 * 1024**2
    admission = {'space_recovery': space_recovery, 'minimum_free_bytes': minimum_free}
    if space_recovery:
        space_check = k.OUT / 'finalization/clone-space-check.json'
        space_proof = json.loads(space_check.read_text())
        assert space_proof['passed'] and space_proof['fixture_cleanup_verified']
        assert space_proof['known_bytes_and_metadata_match']
        assert space_proof['separate_file_identities']
        assert space_proof['observed_peak_extra_disk_bytes'] <= 128 * 1024**2
        assert space_proof['native_operation_contract'] == {
            'clone_flags': 1, 'metadata_copy_flags': 7,
            'explicit_content_copy_fallback': False}
        minimum_free = 2 * 1024**3
        admission.update(minimum_free_bytes=minimum_free,
            proof=str(space_check), proof_sha256=k.digest(space_check))
    # Hashing streams one file at a time; the source lookup is the main memory
    # allocation. Keep a conservative allowance before building that lookup.
    pressure = subprocess.check_output(['memory_pressure', '-Q'], text=True)
    available = int(subprocess.check_output(['sysctl', '-n', 'hw.memsize'], text=True)) * int(re.search(r'free percentage:\s+(\d+)', pressure)[1]) // 100
    estimated_peak = 512 * 1024**2
    assert available > estimated_peak + 1024**3
    with k.task_lock():
        FOLDER.mkdir(exist_ok=True)
        # An unfinished pass must be reconciled before another can start.
        for selection in FOLDER.glob('selection-*.json'):
            number = selection.stem.split('-')[-1]
            assert (FOLDER / f'checks-{number}.json').exists(), 'Earlier compaction needs recovery'
            assert json.loads((FOLDER / f'checks-{number}.json').read_text())['passed']
        number = 1
        while (FOLDER / f'selection-{number}.json').exists():
            number += 1
        done = set()
        for receipt_file in FOLDER.glob('receipts-*.jsonl'):
            for line in receipt_file.read_text().splitlines():
                row = json.loads(line)
                if row.get('status') == 'verified':
                    done.add((row['document_id'], row['sha256']))
        # New imports already share response storage. Do not count re-cloning
        # those files as fresh space recovery; retain the checked copy receipts.
        already_cloned = set()
        copy_log = k.ROOT / 'logs/source-copy.jsonl'
        if copy_log.exists():
            with copy_log.open() as copies:
                for line in copies:
                    receipt = json.loads(line)
                    if receipt.get('method') == 'native_clone' and receipt.get('separate_file_identity'):
                        already_cloned.add((receipt['target_path'], receipt['sha256']))
        state = sqlite3.connect(k.STATE.as_uri() + '?mode=ro', uri=True)
        responses = {}
        for sha, path in state.execute("SELECT sha256,path FROM frontier WHERE state IN ('imported_new','duplicate_bytes') AND sha256 IS NOT NULL AND path IS NOT NULL ORDER BY path"):
            candidate = Path(path)
            if sha not in responses and not candidate.is_symlink() and candidate.resolve().is_relative_to((k.OUT / 'responses').resolve()):
                responses[sha] = candidate
        state.close()
        database = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
        database.row_factory = sqlite3.Row
        candidates = []
        for row in database.execute("SELECT d.id,d.sha256,d.source_path,d.retrieval_status,f.extension FROM documents d JOIN document_formats f ON f.document_id=d.id WHERE json_extract(d.metadata_json,'$.acquisition_collection')='expansion_2020'"):
            if row['extension'] not in FORMATS or row['retrieval_status'] in PROTECTED or (row['id'], row['sha256']) in done:
                continue
            original = Path(row['source_path'])
            if (str(original), row['sha256']) in already_cloned:
                continue
            response = responses.get(row['sha256'])
            if response is None or original.is_symlink() or not original.resolve().is_relative_to((k.ROOT / 'sources').resolve()):
                continue
            a, b = original.stat(), response.stat()
            if not (stat.S_ISREG(a.st_mode) and stat.S_ISREG(b.st_mode)):
                continue
            if a.st_size < 1024**2 or a.st_size != b.st_size or a.st_dev != b.st_dev or a.st_ino == b.st_ino:
                continue
            if a.st_nlink != 1 or b.st_nlink != 1 or a.st_uid != os.getuid() or a.st_flags or b.st_flags:
                continue
            candidates.append({'document_id': row['id'], 'sha256': row['sha256'],
                'original': str(original), 'response': str(response), 'bytes': a.st_size,
                'original_inode': a.st_ino, 'response_inode': b.st_ino})
        database.close()
        candidates.sort(key=lambda row: (-row['bytes'], row['document_id']))
        selected, total, metadata_holds = [], 0, []
        for row in candidates:
            if total + row['bytes'] <= max_bytes:
                # Native cloning inherits the response's extended attributes.
                # Metadata copying may retain extra OS access attributes. Leave
                # incompatible pairs untouched instead of stripping attributes
                # or discovering the mismatch after creating a replacement.
                original_attributes = attributes(Path(row['original']))
                response_attributes = attributes(Path(row['response']))
                if original_attributes != response_attributes:
                    metadata_holds.append({**row,
                        'reason': 'Original and response extended attributes differ; no storage-sharing mutation attempted.',
                        'original_attributes': original_attributes,
                        'response_attributes': response_attributes})
                    continue
                selected.append(row)
                total += row['bytes']
            if len(selected) == limit:
                break
        assert selected, 'No eligible uncompacted document copies in this bound'
        free_before = shutil.disk_usage(k.ROOT).free
        assert free_before > minimum_free, 'Insufficient free space for the selected compaction mode'
        signatures = database_signatures()
        # Authenticate the complete frozen selection before replacing any file.
        for row in selected:
            assert k.digest(row['original']) == k.digest(row['response']) == row['sha256']
            row['metadata'] = metadata(Path(row['original']))
        selection = FOLDER / f'selection-{number}.json'
        receipts = FOLDER / f'receipts-{number}.jsonl'
        checks = FOLDER / f'checks-{number}.json'
        work = FOLDER / f'work-{number}'
        work.mkdir()
        k.dump(selection, {'at': k.now(), 'items': selected, 'logical_duplicate_bytes': total,
            'metadata_incompatible_pairs_not_selected': metadata_holds,
            'free_disk_before': free_before, 'disk_admission': admission,
            'database_signatures_before': signatures,
            'available_memory_estimate_bytes': available,
            'estimated_peak_additional_memory_bytes': estimated_peak,
            'capability_check': str(capability), 'capability_sha256': k.digest(capability),
            'scope': 'Task-owned document copies only. Preserve content, paths, mode/owner/mtime/flags, ACL and extended attributes. Physical inode and creation/change times may change. No database rows, source responses or semantic labels are changed.'})
        completed = []
        with receipts.open('x') as journal:
            def record(value):
                journal.write(json.dumps(value, ensure_ascii=True) + '\n')
                journal.flush()
                os.fsync(journal.fileno())
            for row in selected:
                # Recheck before each mutation because other jobs may consume space.
                # An interrupted cohort retains its journal and blocks later cohorts.
                assert shutil.disk_usage(k.ROOT).free > minimum_free
                original, response = Path(row['original']), Path(row['response'])
                backup = work / (row['document_id'] + '.original')
                replacement = work / (row['document_id'] + '.clone')
                assert original.stat().st_ino == row['original_inode'] and original.stat().st_nlink == 1
                assert metadata(original) == row['metadata']
                assert k.digest(original) == k.digest(response) == row['sha256']
                record({**row, 'status': 'started', 'backup': str(backup), 'replacement': str(replacement)})
                try:
                    os.link(original, backup)
                    checked(CLONE, os.fsencode(response), os.fsencode(replacement), 1)
                    checked(COPY, os.fsencode(backup), os.fsencode(replacement), None, 7)
                    assert k.digest(replacement) == k.digest(backup) == row['sha256']
                    assert metadata(replacement) == metadata(original) == row['metadata']
                    with replacement.open('rb') as handle:
                        os.fsync(handle.fileno())
                    assert original.stat().st_ino == row['original_inode']
                    os.replace(replacement, original)
                    sync_directory(original.parent)
                    assert k.digest(original) == k.digest(backup) == k.digest(response) == row['sha256']
                    assert metadata(original) == row['metadata']
                    assert original.stat().st_ino != response.stat().st_ino
                    assert original.stat().st_nlink == response.stat().st_nlink == 1
                    backup.unlink()
                    sync_directory(work)
                    result = {'document_id': row['document_id'], 'sha256': row['sha256'],
                        'status': 'verified', 'bytes': row['bytes'], 'original': str(original),
                        'response': str(response), 'new_inode': original.stat().st_ino,
                        'byte_identity_verified': True, 'metadata_verified': True,
                        'separate_files_verified': True, 'temporary_files_removed': True}
                    record(result)
                    completed.append(result)
                    print(json.dumps(result), flush=True)
                except Exception as exc:
                    # Keep recovery evidence; restore the old file only when the
                    # replacement is still exactly the expected immutable data.
                    restored = False
                    if backup.exists() and k.digest(backup) == row['sha256']:
                        if original.exists() and k.digest(original) == row['sha256']:
                            os.replace(backup, original)
                            sync_directory(original.parent)
                            restored = True
                    record({'document_id': row['document_id'], 'status': 'failed',
                        'error': type(exc).__name__ + ': ' + str(exc),
                        'original_restored': restored, 'backup': str(backup), 'replacement': str(replacement)})
                    raise
        assert not list(work.iterdir())
        work.rmdir()
        after = database_signatures()
        assert after == signatures, 'Database file signatures changed during compaction'
        free_after = shutil.disk_usage(k.ROOT).free
        result = {'at': k.now(), 'passed': True, 'documents': len(completed),
            'metadata_incompatible_pairs_not_selected': len(metadata_holds),
            'logical_duplicate_bytes_shared': total, 'disk_admission': admission,
            'free_disk_before': free_before,
            'free_disk_after': free_after, 'observed_free_disk_change': free_after - free_before,
            'database_file_signatures_unchanged': True, 'all_temporary_files_removed': True,
            'source_response_files_modified': 0, 'corpus_or_acquisition_rows_modified': 0,
            'selection': str(selection), 'receipts': str(receipts),
            'scope': 'Byte/metadata-preserving filesystem organization only. Observed free-space change can also reflect unrelated system activity; no text, date or semantic validation.'}
        k.dump(checks, result)
        print(json.dumps({'checks': str(checks), **result}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, required=True)
    parser.add_argument('--max-bytes', type=int, required=True)
    parser.add_argument('--space-recovery', action='store_true',
        help='Use measured native-clone recovery admission; collection/import limits are unchanged')
    arguments = parser.parse_args()
    compact(arguments.limit, arguments.max_bytes, arguments.space_recovery)
