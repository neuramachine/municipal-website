"""Make a checked Reader account snapshot in a private directory. Never replace a live DB."""
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import stat
import sys
from tempfile import NamedTemporaryFile


def checked_copy(source, target):
    parent = target.parent
    if (parent.resolve() != parent or parent.stat().st_uid != os.geteuid()
            or parent.stat().st_mode & 0o077 or source.resolve(strict=True) != source
            or not stat.S_ISREG(source.lstat().st_mode)):
        raise ValueError('Use an absolute regular source and a private, owned output directory')
    if any(os.path.lexists(str(target)+suffix) for suffix in ('', '-wal', '-shm', '-journal')):
        raise FileExistsError('Use a fresh destination without SQLite sidecars')
    with NamedTemporaryFile(dir=parent) as tmp:
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as src, \
                closing(sqlite3.connect(tmp.name)) as db:
            src.backup(db)
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or db.execute(
                    'PRAGMA foreign_key_check').fetchone():
                raise sqlite3.DatabaseError('Invalid account snapshot')
            db.execute('SELECT id,identity,email,salt,password,admin FROM users LIMIT 0')
            db.execute('SELECT user,state FROM memberships LIMIT 0')
            db.execute('SELECT user,token,expires FROM sessions LIMIT 0')
            db.execute('SELECT key,session,expires FROM search_keys LIMIT 0')
            db.execute('SELECT subject,feature,expires,pending_until FROM usage LIMIT 0')
            for table in ('invitations', 'oauth', 'attempts'):
                db.execute('SELECT 1 FROM '+table+' LIMIT 0')
        checksum = sha256()
        for block in iter(lambda: tmp.read(1024*1024), b''):
            checksum.update(block)
        os.link(tmp.name, target)
    return checksum.hexdigest()


if __name__ == '__main__':
    os.umask(0o077)
    if len(sys.argv) != 3:
        sys.exit('Usage: account_copy.py /absolute/source.sqlite3 /private/directory/new.sqlite3')
    print(checked_copy(Path(sys.argv[1]), Path(sys.argv[2])))
