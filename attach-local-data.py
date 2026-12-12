"""Attach the existing municipal archive to a local checkout."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

ROOT = Path(__file__).resolve().parent
PROGRESS = Path('development/municipal_intelligence_refresh/progress_pilot/pilot.sqlite3')


def attach_progress(original, target):
    """Pair this checkout's decision links with its reviewed database edition."""
    from development.municipal_intelligence_refresh.katzrin_narratives import prepare
    from development.municipal_intelligence_refresh.progress_expansion.release_check import expected_local_stories
    editions = {'katzrin-narratives/release.json': prepare.HERE / 'release.json',
                'katzrin-narratives/services/edition.json': prepare.HERE / 'services/edition.json',
                'katzrin-narratives/community/edition.json': prepare.HERE / 'community/edition.json',
                'katzrin-narratives/public-space/edition.json': prepare.HERE / 'public-space/edition.json',
                'katzrin-narratives/resident-followup/edition.json': prepare.HERE / 'resident-followup/edition.json',
                'katzrin-narratives/public-money/edition.json': prepare.HERE / 'public-money/edition.json',
                'katzrin-narratives/municipal-balances/edition.json': prepare.HERE / 'municipal-balances/edition.json',
                'katzrin-narratives/schools-and-facilities/edition.json': prepare.HERE / 'schools-and-facilities/edition.json',
                'katzrin-narratives/community-investment/edition.json': prepare.HERE / 'community-investment/edition.json',
                'katzrin-narratives/everyday-services/edition.json': prepare.HERE / 'everyday-services/edition.json',
                'katzrin-narratives/cross-topic/edition.json': prepare.HERE / 'cross-topic/edition.json'}
    with closing(sqlite3.connect(original.as_uri() + '?mode=ro', uri=True)) as reader:
        slots = ','.join('?' for _ in editions)
        receipts = dict(reader.execute(f'SELECT name,sha256 FROM research_results WHERE name IN ({slots})', tuple(editions)))
    expected = {k:hashlib.sha256(p.read_bytes()).hexdigest() for k,p in editions.items()}
    private = target.parent.resolve() / '.local'
    if target.exists() or target.is_symlink():
        if not target.is_symlink() or (target.resolve() != original and target.resolve().parent != private):
            raise ValueError(f'Existing progress database has a different data source: {target}')
    dest = original
    if receipts != expected:
        # Prepare a derived copy. A restored archive stays intact. The input and edition
        # hashes prevent an older derived copy from hiding an updated archive.
        with original.open('rb') as f:
            key = hashlib.file_digest(f, 'sha256')
        key.update(''.join(expected.values()).encode())
        private.mkdir(mode=0o700,exist_ok=True)
        dest = private / (key.hexdigest()+'.sqlite3')
        if not dest.exists():
            try:
                prepare.prepare(original, dest)
            except FileExistsError:
                if not dest.is_file():
                    raise
    expected_local_stories(dest)
    if not target.is_symlink() or target.resolve() != dest:
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            link = Path(folder) / 'pilot.sqlite3'
            link.symlink_to(dest)
            os.replace(link, target)


def entries(source, paths):
    for name in paths:
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError(f'Expected a project-relative data path: {name}')
        original = (source / relative).resolve(strict=True)
        target = ROOT / relative
        if not original.is_relative_to(source) or not target.parent.resolve().is_relative_to(ROOT):
            raise ValueError(f'Data path leaves the selected project: {name}')
        yield original, target


def copy_cache(original, target):
    if target.is_symlink():
        raise ValueError(f'Expected a local cache file: {target}')
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    pending = target.with_suffix('.new')
    pending.touch(mode=0o600, exist_ok=False)
    try:
        with closing(sqlite3.connect(original.as_uri() + '?mode=ro', uri=True)) as reader:
            with closing(sqlite3.connect(pending)) as writer:
                reader.backup(writer)
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path, help='Path to the existing DocSegmantation data')
    source = parser.parse_args().project.expanduser().resolve(strict=True)
    manifest = json.loads((ROOT / 'runtime-data.json').read_text())
    mounts = list(entries(source, manifest['read_only']))
    caches = list(entries(source, manifest['sqlite_caches']))
    for original, target in mounts:
        if target == ROOT / PROGRESS:
            continue
        if target.exists() or target.is_symlink():
            if target.resolve() != original:
                raise ValueError(f'Existing path has a different data source: {target}')
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(original, target_is_directory=original.is_dir())
    # Source references must resolve against the attached archive before preparation.
    progress = next(pair for pair in mounts if pair[1] == ROOT / PROGRESS)
    attach_progress(*progress)
    for original, target in caches:
        copy_cache(original, target)
    print(f'Attached {len(mounts)} data paths and prepared {len(caches)} local SQLite caches.')


if __name__ == '__main__':
    main()
