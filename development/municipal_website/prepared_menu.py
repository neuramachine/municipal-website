"""Publish reviewed menu answers only while their registered local sources match."""
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import Lock

from municipal_assets import registered_asset

ROOT = Path(__file__).resolve().parent
EDITION = ROOT / 'site/progress-timeline/reviewed.json'
REGISTRY = ROOT.parent / 'municipal_intelligence_refresh/progress_pilot/pilot.sqlite3'
lock = Lock()


def revision(path):
    try:
        s = path.stat()
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    except OSError:
        return None


@lru_cache(maxsize=1)
def edition(path, version):
    raw = path.read_bytes()
    rows = json.loads(raw)['menu_questions']
    sources = {}
    for row in rows:
        if 'answer' in row['detail']:
            key = row['city'], row['kind'], row['id']
            sources[key] = {s.get('sha256') or s.get('sha') for s in row['detail'].get('sources', [])} - {None}
    # A comparison can depend on a service answer as well as its own citations.
    # Follow only exact same-city published links, guarding against cycles.
    links = {(r['city'], r['kind'], r['id']):
             [(r['city'], kind, ident) for kind, ident in r['detail'].get('parts', [])]
             for r in rows if 'answer' in r['detail']}
    def dependencies(key, seen):
        if key in seen:
            return set()
        seen.add(key)
        result = sources.get(key, set()).copy()
        for member in links.get(key, []):
            result.update(dependencies(member, seen))
        return result
    return raw, {key: dependencies(key, set()) for key in sources}


@lru_cache(maxsize=1)
def paths(path, version):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        return {digest: registered_asset(name) for digest, name in db.execute(
            'SELECT sha,path FROM sources UNION ALL SELECT sha,path FROM menu_source_files')}


@lru_cache(maxsize=512)
def digest(path, version):
    if version is None:
        return None
    try:
        with path.open('rb') as f:
            h = sha256()
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


@lru_cache(maxsize=1)
def render(version, stale):
    raw, _ = edition(EDITION, version)
    if stale:
        data = json.loads(raw)
        for row in data['menu_questions']:
            key = row['city'], row['kind'], row['id']
            if key in stale:
                row['detail'] = {'awaiting_source_review': True}
        raw = json.dumps(data, ensure_ascii=False).encode()
    return raw, '"' + sha256(raw).hexdigest() + '"'


def snapshot():
    # Concurrent visitors share one read and hash of each revised file.
    with lock:
        version = revision(EDITION)
        _, sources = edition(EDITION, version)
        try:
            registered = paths(REGISTRY, (revision(REGISTRY), revision(Path(str(REGISTRY) + '-wal'))))
        except (OSError, sqlite3.Error):
            registered = {}
        bad = set()
        for sha in set().union(*sources.values()):
            path = registered.get(sha)
            if path is None or digest(path, revision(path)) != sha:
                bad.add(sha)
        stale = frozenset(key for key, refs in sources.items() if refs & bad)
        return render(version, stale)
