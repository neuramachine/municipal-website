"""Deliver task outputs with explicit size exclusions, then verify every byte.

Original municipal publications and discovery pages are source inputs, retained
in sources/ but excluded from this convenience output ZIP. The full database
also stays beside the ZIP when it exceeds the user's per-file size limit.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from corpus import ROOT, digest, dump, now

FILE_LIMIT = 50_000_000
ZIP_LIMIT = 200_000_000


def main(baseline=None):
    receipt = json.loads((ROOT / 'validation/database-checks.json').read_text())
    if receipt['status'] != 'passed':
        raise RuntimeError('Finish database verification before delivery')
    before = json.loads(Path(baseline).read_text())['files_before'] if baseline else None
    output_folder = Path(baseline).resolve().parent if baseline else ROOT
    archive = output_folder / 'task-outputs.zip'
    number = 2
    while archive.exists():
        archive = output_folder / ('task-outputs-' + str(number) + '.zip')
        number += 1
    manifest_path = archive.with_suffix('.manifest.json')
    outputs = []
    candidates = []
    for directory in ['database', 'metadata', 'validation', 'logs', 'tools']:
        candidates.extend(sorted((ROOT / directory).rglob('*')))
    if baseline:
        candidates.extend(sorted(output_folder.rglob('*')))
    candidates.append(ROOT / 'result-json-paths.txt')
    for path in candidates:
        if not path.is_file() or '__pycache__' in path.parts or path.suffix == '.pyc':
            continue
        # SQLite shared-memory / WAL files are transient, not deliverables.
        if path.name.endswith(('-shm', '-wal')) or path.name == 'download-process.txt':
            continue
        if path.suffix == '.zip' or path.name.startswith('task-outputs') or 'before-validation' in path.parts:
            continue
        if before is not None and before.get(str(path.relative_to(ROOT))) == path.stat().st_mtime_ns:
            continue
        size = path.stat().st_size
        outputs.append({'path': str(path.relative_to(ROOT)), 'original_bytes': size,
                        'included': size <= FILE_LIMIT,
                        'reason': 'task output' if size <= FILE_LIMIT else 'original exceeds 50,000,000 bytes',
                        'sha256': digest(path)})
    manifest = {'created_at': now(), 'zip': str(archive), 'per_file_limit_bytes': FILE_LIMIT,
                'zip_limit_bytes': ZIP_LIMIT, 'outputs': outputs,
                'source_inputs': 'sources/ is excluded: original publications and discovery inputs remain available in the consolidated folder.',
                'scratch_exclusions': '__pycache__, bytecode, transient SQLite files, download-process.txt and previous bundles',
                'baseline': str(baseline) if baseline else None,
                'selection': 'Only new or updated outputs since baseline; historical input snapshots excluded.' if baseline else 'All corpus support outputs',
                'manifest': 'This manifest is itself included. Its size is checked and printed with the archive verification result.'}
    dump(manifest_path, manifest)
    members = [ROOT / row['path'] for row in outputs if row['included']] + [manifest_path]
    if any(path.stat().st_size > FILE_LIMIT for path in members):
        raise AssertionError('Manifest or member exceeds per-file limit')
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path in members:
            z.write(path, str(path.relative_to(ROOT)))
    if archive.stat().st_size > ZIP_LIMIT:
        raise AssertionError('Archive exceeds 200,000,000 bytes; originals are preserved')
    expected = {str(path.relative_to(ROOT)): path for path in members}
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None or set(z.namelist()) != set(expected) or len(z.namelist()) != len(expected):
            raise AssertionError('ZIP integrity or membership failure')
        for name, path in expected.items():
            if z.getinfo(name).file_size != path.stat().st_size or z.getinfo(name).file_size > FILE_LIMIT:
                raise AssertionError('ZIP member size mismatch: ' + name)
            h = hashlib.sha256()
            with z.open(name) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    h.update(block)
            if h.hexdigest() != digest(path):
                raise AssertionError('Archived bytes differ from delivered original: ' + name)
    verification = {'at': now(), 'status': 'passed', 'zip': str(archive),
                    'zip_bytes': archive.stat().st_size, 'zip_sha256': digest(archive),
                    'members': len(members), 'manifest_bytes': manifest_path.stat().st_size,
                    'checks': ['CRC integrity', 'exact membership', 'every archived file matches original SHA-256',
                               'every member at most 50,000,000 bytes', 'archive at most 200,000,000 bytes'],
                    'excluded_outputs': [row for row in outputs if not row['included']]}
    print(json.dumps(verification, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', help='Current task before.json; include only changed outputs')
    main(parser.parse_args().baseline)
