"""Small operational ledger. The municipal archive is a separate database."""
from contextlib import contextmanager
from contextvars import ContextVar
import fcntl
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time
from urllib.parse import parse_qsl, quote, unquote, urlsplit

NORMAL_BYTES = 80_000_000
PDF_BYTES = 256_000_000
HERE = Path(__file__).resolve().parent
DATA = HERE.parent
FINAL = DATA / 'expansion_2020/finalization'
COHORT = FINAL / 'municipal-public-documents-30'
REMAINING = COHORT / 'remaining-municipalities'
STATE = HERE / 'state'
ARCHIVE = DATA / 'database/corpus.sqlite3'
STOPS = (FINAL / 'thin-business-directories/STOP', STATE / 'PAUSE')
sys.path.insert(0, str(DATA / 'tools'))
# The archive environment has the Office readers. The project environment has MuPDF.
project_packages = DATA.parent / f'.venv/lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages'
if project_packages.is_dir():
    sys.path.append(str(project_packages))
import corpus

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE authorities(city TEXT PRIMARY KEY,code INTEGER UNIQUE,he TEXT,home TEXT,hosts TEXT,
                         baseline TEXT,archive_count INTEGER,searchable INTEGER);
CREATE TABLE gaps(city TEXT,kind TEXT,year INTEGER,closed_by TEXT,PRIMARY KEY(city,kind,year));
CREATE TABLE sources(id INTEGER PRIMARY KEY,city TEXT,kind TEXT,url TEXT,title TEXT,
    hints TEXT,years TEXT,priority INTEGER,origin TEXT,proof TEXT,status TEXT,
    last REAL,due REAL DEFAULT 0,etag TEXT,modified TEXT,sha TEXT,attempts INTEGER DEFAULT 0,
    UNIQUE(city,kind,url));
CREATE INDEX scheduled ON sources(kind,status,due,priority);
CREATE INDEX source_city ON sources(city);
CREATE TABLE items(id INTEGER PRIMARY KEY,sha TEXT UNIQUE,city TEXT,url TEXT,title TEXT,
    hints TEXT,years TEXT,priority INTEGER,path TEXT,media TEXT,size INTEGER,
    stage TEXT,step TEXT,origin TEXT,detail TEXT,doc TEXT,receipt TEXT,
    extraction TEXT,updated REAL,owner TEXT,expires REAL,revision INTEGER DEFAULT 0);
CREATE INDEX work ON items(step,priority,id);
CREATE INDEX item_city ON items(city);
CREATE TABLE links(item INTEGER,city TEXT,url TEXT,proof TEXT,PRIMARY KEY(item,city,url));
CREATE INDEX link_target ON links(city,url);
CREATE TABLE events(id INTEGER PRIMARY KEY,at REAL,entity TEXT,ref INTEGER,action TEXT,info TEXT);
CREATE INDEX event_target ON events(entity,ref);
CREATE TABLE issues(id INTEGER PRIMARY KEY,city TEXT,entity TEXT,ref INTEGER,category TEXT,
    message TEXT,at REAL,resolution TEXT,resolved REAL);
CREATE INDEX problem_ref ON issues(entity,ref,resolved);
CREATE TABLE reviews(item INTEGER,step TEXT,agent TEXT,at REAL,body TEXT,PRIMARY KEY(item,step));
"""

def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

def sha(value):
    return hashlib.sha256(value).hexdigest()

def digest(path):
    return corpus.digest(path)

def read(path):
    return json.loads(Path(path).read_bytes())

def require(ok, message):
    if not ok:
        raise ValueError(message)

def connect(path, mode='rw'):
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=' + mode, uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    if mode == 'ro':
        db.execute('PRAGMA query_only=ON')
    return db

def ledger(mode='rw'):
    db = connect(STATE / 'collection.sqlite3', mode)
    if mode != 'ro':
        db.execute('PRAGMA synchronous=FULL')
    return db

def paused():
    return [str(p) for p in STOPS if p.exists()]

# Desk runs can be interrupted without pausing other cities or command-line work.
cancelled = ContextVar('cancelled', default=None)
run_id = ContextVar('run_id', default=None)

def running():
    flag = cancelled.get()
    require(not (flag and flag.is_set()), 'Run interrupted')
    markers = paused()
    require(not markers, 'Collection paused by ' + ', '.join(markers))

# A CLI command still needs exclusive access. Desk workers can overlap across
# different municipalities, with one writer for deduplication and archive imports.
def exclusive(name, *, wait_check=None):
    return _file_lock(name,fcntl.LOCK_EX,wait_check)

def desk_slot():
    return _file_lock('.worker.lock',fcntl.LOCK_SH)

_writer=threading.Lock()

@contextmanager
def worker_write(db):
    with _writer,db:
        running()
        yield

@contextmanager
def _file_lock(name,mode,wait_check=None):
    with (STATE / name).open('a') as f:
        while True:
            try:
                fcntl.flock(f, mode | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if wait_check is None:
                    raise ValueError('Another operation owns ' + str(f.name)) from None
                wait_check()
                time.sleep(.1)
        yield

def get(db, table, ident):
    require(table in ('items','sources','issues'), 'Unknown table')
    row = db.execute(f'SELECT * FROM {table} WHERE id=?', (ident,)).fetchone()
    require(row, f'Unknown {table} ID {ident}')
    return dict(row)

def event(db, entity, ref, action, info):
    db.execute('INSERT INTO events(at,entity,ref,action,info) VALUES(?,?,?,?,?)',
               (time.time(),entity,ref,action,encode(info)))

def problem(db, city, entity, ref, category, message):
    db.execute('INSERT INTO issues(city,entity,ref,category,message,at) VALUES(?,?,?,?,?,?)',
               (city,entity,ref,category,str(message)[:2500],time.time()))

def change(db, ident, stage, step, detail, **fields):
    fields.update(stage=stage,step=step,detail=detail,updated=time.time(),owner=None,expires=None)
    updates = ','.join(key+'=?' for key in fields)
    db.execute(f'UPDATE items SET {updates},revision=revision+1 WHERE id=?', (*fields.values(),ident))
    event(db,'item',ident,stage,dict(step=step,detail=detail))
    if step=='done' and fields.get('doc'):
        import meetings
        try:
            meetings.parent_arrived(db,get(db,'items',ident)['city'],fields['doc'])
        except (OSError,ValueError,TypeError,KeyError,AttributeError,sqlite3.Error) as exc:
            event(db,'item',ident,'meeting_lookup_unavailable',dict(reason=str(exc)[:180]))

def score(hints, years):
    # Discovery clues order work only. They never decide the document's role or period.
    yr = max([int(y) for y in years if str(y).isdigit() and 1900 <= int(y) <= 2100], default=0)
    family = min([{'protocols':0,'finance':1,'audit':1,'planning':2,'work_plans':3}.get(f,4)
                  for f in hints], default=4)
    return (0 if yr>=2023 else 1 if yr>=2020 else 2 if not yr else 3)*10000 + family*1000 + (2100-yr if yr else 200)

def domain(url):
    return (urlsplit(url).hostname or '').lower().removeprefix('www.')

def government_host(host):
    # domain() canonicalizes www.gov.il to the government apex.
    return isinstance(host,str) and len(host)<=253 and bool(re.fullmatch(
        r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*gov\.il',host))

def attachment_page(alias=''):
    """An inspected HTML response has no delivered original."""
    prefix=alias+'.' if alias else ''
    return (f"coalesce(({prefix}step='inspect' AND {prefix}doc IS NULL AND {prefix}extraction IS NULL "
            f"AND {prefix}media IN ('text/html','application/xhtml+xml') AND {prefix}origin='monitor'),0)")


def document_link(pointer):
    """An official handler can carry the filename in a parameter instead of its path.
    This is a queue hint only. Keep the literal publisher pointer for verification."""
    if pointer['route_kind'] in ('file','attachment_external'):
        return True
    if pointer['route_kind']!='page':
        return False
    from document_links_2020 import DOCUMENT_SUFFIXES
    fields=parse_qsl(urlsplit(pointer['resolved_url']).query,keep_blank_values=True)
    if len(fields)!=1:
        return False
    name=fields[0][1]
    # Permit a relative folder in a single filename parameter. Always fetch
    # the literal publisher URL, never resolve the parameter as a second URL.
    return (not any(c in name for c in '\\:?#%\r\n\x00')
            and not any(part in ('','.','..') for part in name.split('/'))
            and Path(name).suffix.lower() in DOCUMENT_SUFFIXES)

def request_url(url):
    """The literal HTTP request target used by intake. Preserve escapes and versions."""
    return quote(url,safe=":/?&=+#,$;!@%'()*[]")

def url_spellings(url):
    """Only accept an alternate spelling if it produces the identical request."""
    wire=request_url(url)
    yield url
    if wire!=url:
        yield wire
    elif '%' in url:
        try:
            decoded=unquote(url,errors='strict')
        except UnicodeDecodeError:
            return
        if decoded!=url and request_url(decoded)==wire:
            yield decoded

def allowed(url, hosts):
    from document_links_2020 import public_pointer
    try:
        parts = urlsplit(url)
        return (public_pointer(url) and parts.port in (None,80,443)
                and not any(x in url for x in ('\\','\r','\n','\t'))
                and domain(url) in hosts)
    except ValueError:
        return False

def add_source(db, city, kind, url, title, hints, years, origin, proof, hosts, status=None):
    state = status or ('ready' if allowed(url,hosts) else 'check')
    cur = db.execute("""INSERT INTO sources(city,kind,url,title,hints,years,priority,origin,proof,status)
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(city,kind,url) DO NOTHING""",
        (city,kind,url,title[:480],encode(hints),encode(years),score(hints,years),origin,encode(proof),state))
    return cur.lastrowid if cur.rowcount else None

def insert_item(db, fingerprint, path, media, size, links, stage, step, origin, detail, doc=None, receipt=None):
    first = links[0]
    hints = sorted(set(f for l in links for f in l.get('family_cues',[])))
    years = sorted(set(str(y) for l in links for y in l.get('year_cues',[])))
    cur = db.execute("""INSERT INTO items(sha,city,url,title,hints,years,priority,path,media,size,stage,
        step,origin,detail,doc,receipt,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (fingerprint,first['municipality'],first['url'],first.get('title_hint','')[:480],encode(hints),
         encode(years),score(hints,years),str(path),media,size,stage,step,origin,detail,doc,
         encode(receipt) if receipt else None,time.time()))
    for link in links:
        db.execute('INSERT OR IGNORE INTO links VALUES(?,?,?,?)',
                   (cur.lastrowid,link['municipality'],link['url'],encode(link)))
    return cur.lastrowid

def save_bytes(data, suffix):
    # Content addressing also makes interrupted writes safe to retry.
    import os, tempfile
    key = sha(data)
    folder = STATE / 'objects' / key[:2]
    folder.mkdir(parents=True,exist_ok=True)
    path = folder / (key + suffix)
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=folder) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            try:
                os.link(tmp.name,path)
            except FileExistsError:
                pass
    require(digest(path)==key, 'Saved bytes failed their checksum')
    return path

def original(item):
    path = Path(item['path']).resolve()
    require(path.is_relative_to(DATA) and path.is_file() and digest(path)==item['sha'],
            'Original missing or changed. Reconcile the capture receipt before continuing.')
    return path

