"""Image previews of authorized local archive sources only."""
import csv
import json
import os
import shutil
import sqlite3
import subprocess
import threading
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

HERE = Path(__file__).resolve().parent
with (HERE/'captures/index.csv').open() as f:
    CAPTURES = {row['sha256']: HERE/'captures'/row['image'] for row in csv.DictReader(f)}
# Bound concurrent browser work. PyMuPDF also requires serialized access.
render_lock = threading.Lock()


@lru_cache(maxsize=4)
def archive_page(path, fingerprint):
    node = shutil.which('node') or '/opt/homebrew/bin/node'
    modules = Path(node).parent.parent/'lib/node_modules'
    if path.stat().st_size > 16_000_000:
        raise ValueError('Large HTML file')
    with path.open('rb') as stream:
        return subprocess.run([node, str(HERE/'archive-shot.cjs')], stdin=stream,
            stdout=subprocess.PIPE, check=True, timeout=30,
            env={**os.environ, 'NODE_PATH': str(modules)}).stdout


def publisher(corpus, identifier, fingerprint):
    with closing(corpus.library.connection(corpus.CORPUS)) as db:
        row = db.execute('SELECT metadata_json FROM documents WHERE id=? AND sha256=?',
                         (identifier, fingerprint)).fetchone()
    metadata = json.loads(row[0] or '{}') if row else {}
    origin = metadata.get('publisher_origin') or {}
    for url in (origin.get('source_url'), metadata.get('source_url'), metadata.get('final_url')):
        parsed = corpus.publisher_url(url)
        if parsed.scheme in ('https','http') and parsed.hostname and not parsed.username:
            return url
    return None


def serve_preview(handler, corpus, path):
    q = {k:v[0] for k,v in parse_qs(urlsplit(handler.path).query).items()}
    if not handler.research_request(q):
        return handler.send_error(403)
    identifier = unquote(path.rsplit('/',1)[-1])
    try:
        # Reuse the archive's registration, identity and access checks on every
        # request, even when returning a previously captured image.
        file, mime, fingerprint = corpus.source(identifier, live=q.get('live')=='1',
                                                 municipality=q.get('municipality',''))
        pdf = mime == 'application/pdf'
        picture = mime in ('image/png','image/jpeg','image/webp','image/gif')
        kind = ('pdf' if pdf else 'image' if picture else 'capture' if fingerprint in CAPTURES
                else 'archive' if mime.split(';')[0]=='text/html' else 'text' if mime.split(';')[0]=='text/plain' else 'other')
        page = int(q.get('page','0'))
        if page == 0:
            info = dict(kind=kind, pages=1, original=publisher(corpus,identifier,fingerprint))
            if not pdf:
                return handler.send_context(info)
        if page < 0:
            return handler.send_error(404)
        with render_lock:
            if pdf:
                import pymupdf
                with pymupdf.open(file) as doc:
                    if not page:
                        info['pages'] = len(doc)
                        return handler.send_context(info)
                    if page > len(doc):
                        return handler.send_error(404)
                    sheet = doc[page-1]
                    scale = 2400/max(sheet.rect.width,sheet.rect.height)
                    image = sheet.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False).tobytes('png')
            elif page != 1:
                return handler.send_error(404)
            elif kind == 'capture':
                image = CAPTURES[fingerprint].read_bytes()
            elif kind == 'archive':
                image = archive_page(file, fingerprint)
            elif picture:
                return handler.send_context(file.read_bytes(), mime)
            else:
                return handler.send_error(415)
        return handler.send_context(image,'image/png')
    except (BrokenPipeError, ConnectionResetError):
        # A closed preview aborts its request while the renderer finishes.
        handler.close_connection = True
    except (KeyError,ValueError,IndexError,OSError,RuntimeError,sqlite3.Error,subprocess.SubprocessError):
        return handler.send_error(422,'Source preview unavailable')
