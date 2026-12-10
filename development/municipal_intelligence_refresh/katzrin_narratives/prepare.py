"""Rebuild the Katzrin narrative editions on a copy of an attached progress database."""

import argparse
from contextlib import closing
import importlib.util
import os
from pathlib import Path
import sqlite3
import tempfile

HERE = Path(__file__).resolve().parent


def prepare(source, destination):
    source = source.resolve(strict=True)
    if destination.exists() or destination.is_symlink():
        raise ValueError('Select an unused output path. The input database stays available.')
    fd, name = tempfile.mkstemp(dir=destination.parent, prefix='.narratives-')
    os.close(fd)
    try:
        with (
            closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as original,
            closing(sqlite3.connect(name)) as out,
        ):
            original.backup(out)
            out.execute('PRAGMA foreign_keys=ON')
            with out:
                out.execute('BEGIN')
                for publisher in (HERE / 'publish.py', HERE / 'services/publish.py', HERE / 'community/publish.py',
                                  HERE / 'public-space/publish.py', HERE / 'resident-followup/publish.py',
                                  HERE / 'public-money/publish.py', HERE / 'municipal-balances/publish.py', HERE / 'schools-and-facilities/publish.py', HERE / 'community-investment/publish.py', HERE / 'everyday-services/publish.py', HERE / 'cross-topic/publish.py'):
                    spec = importlib.util.spec_from_file_location('narrative_edition', publisher)
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    module.apply(out)
                if out.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or list(
                    out.execute('PRAGMA foreign_key_check')
                ):
                    raise ValueError('Prepared database failed its integrity checks')
        # Linking a completed sibling file also prevents overwriting a concurrent run.
        os.link(name, destination)
    finally:
        Path(name).unlink(missing_ok=True)


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('source', type=Path)
    args.add_argument('destination', type=Path)
    opts = args.parse_args()
    prepare(opts.source, opts.destination)
    print('Prepared ' + str(opts.destination.resolve()))
