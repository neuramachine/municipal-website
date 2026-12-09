"""Attach the existing municipal archive to a local checkout."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parent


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
        if target.exists() or target.is_symlink():
            if target.resolve() != original:
                raise ValueError(f'Existing path has a different data source: {target}')
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(original, target_is_directory=original.is_dir())
    for original, target in caches:
        copy_cache(original, target)
    print(f'Attached {len(mounts)} data paths and prepared {len(caches)} local SQLite caches.')


if __name__ == '__main__':
    main()
