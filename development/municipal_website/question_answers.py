"""Serve only the exact original evidence registered for reviewed answers."""
from contextlib import closing
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock

import pymupdf

from municipal_assets import registered_asset

REGISTRY = Path(__file__).resolve().parent / 'validation/question_answers/SOURCE_REGISTRY.json'
# Protect MuPDF calls in the threaded website server.
PAGE_RENDER_LOCK = Lock()


def source_file(identifier, page=None):
    sources = json.loads(REGISTRY.read_text())
    source = sources[identifier]
    original = registered_asset(source['path'])
    if hashlib.sha256(original.read_bytes()).hexdigest() != source['sha256']:
        raise ValueError('Answer evidence changed')
    if page is not None:
        image = source['images'][str(int(page))]
        path = registered_asset(image['path'])
        if hashlib.sha256(path.read_bytes()).hexdigest() != image['sha256']:
            raise ValueError('Answer evidence image changed')
        return path, 'image/png'
    # Saved external HTML is evidence, never executable content on localhost.
    safe_types = {'application/pdf', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
    return original, source['mime'] if source['mime'] in safe_types else 'text/plain; charset=utf-8'


def archived_format(database, sha):
    if not re.fullmatch(r'[0-9a-f]{64}', sha):
        raise ValueError('Invalid source')
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        for table in ('sources','menu_source_files'):
            if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                row = db.execute(f'SELECT format FROM {table} WHERE sha=?', (sha,)).fetchone()
                if row:
                    return row[0]
    return 'other'


@lru_cache(maxsize=24)
def archived_page(database, sha, page):
    """Rasterize a page of a hash-verified PDF from the reviewed source registry."""
    if not re.fullmatch(r'[0-9a-f]{64}', sha) or not re.fullmatch(r'[1-9][0-9]{0,5}', page):
        raise ValueError('Invalid source or page')
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        source = db.execute('SELECT path, format FROM sources WHERE sha=?', (sha,)).fetchone()
        if source is None and db.execute("SELECT 1 FROM sqlite_master WHERE name='menu_source_files'").fetchone():
            source = db.execute('SELECT path, format FROM menu_source_files WHERE sha=?', (sha,)).fetchone()
    if source is None or source[1] != 'pdf':
        raise KeyError(sha)
    original = registered_asset(source[0]).read_bytes()
    if hashlib.sha256(original).hexdigest() != sha:
        raise ValueError('Answer evidence changed')
    with PAGE_RENDER_LOCK, pymupdf.open(stream=original, filetype='pdf') as document:
        number = int(page)
        if document.needs_pass or number > len(document):
            raise ValueError('Source page unavailable')
        sheet = document[number - 1]
        scale = min(1.75, 1280 / max(sheet.rect.width, sheet.rect.height))
        return sheet.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes('png')
