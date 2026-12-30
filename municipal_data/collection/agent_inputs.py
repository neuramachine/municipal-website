"""Short-lived, text-only projections of otherwise hash-only municipal agent inputs."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3
import time

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = re.compile(r'(?i)sk-[a-z0-9_-]{6,}|bearer\s+\S+|https?://\S+|data:\S+|'
                     r'(?<!\w)(?:password|passphrase|api[_ -]?key|secret|token|cookie|authorization)'
                     r"""["']?\s*[:=]\s*[^\n]+|"""
                     r'[\w.+-]+@[\w.-]+|(?<!\w)\+?\d[\d -]{7,}\d|/Users/\S+|[A-Za-z0-9+/=]{80,}')


def redact(text):
    return PRIVATE.sub('[hidden]',text)


def visible(value):
    if isinstance(value,dict):
        return {k:visible(v) for k,v in value.items() if not re.search(
            'secret|cookie|auth|password|passphrase|token|api.?key|reasoning|image_url|path|credential|session',k,re.I)}
    if isinstance(value,list):
        return [visible(v) for v in value[:100]]
    if isinstance(value,str):
        if value.lstrip().startswith(('{','[')):
            try:
                return visible(json.loads(value))
            except ValueError:
                pass
        return redact(value)
    return value


def capture(db, key, body):
    # Only the two managed workspaces are eligible. No additional evidence, network
    # operations, evaluation packets, provider keys or model settings are collected.
    try:
        path = Path(db.execute('PRAGMA database_list').fetchone()[2]).resolve()
        collection = ROOT/'municipal_data/collection/state/field-reviews'
        hebrew = ROOT/'runs/municipal_decisions/hebrew'
        if path==collection.parent/'runs.sqlite3':
            folder = collection.parent
            job,attempt = key
            key = 'review-'+str(job)+'-'+sha256(attempt.encode()).hexdigest()
        elif path.parent==collection and path.stem.isdigit():
            folder = collection
            key = path.stem+':'+key
        elif (path.name=='ledger.sqlite3' and path.parent.name in ('direct','api')
              and path.parent.parent.parent==hebrew and re.fullmatch('[a-f0-9]{16}',path.parent.parent.name)):
            folder = hebrew
            # A resume reads the original receipt. Never reconstruct or refresh an old input.
            job,hashed,request = key
            if job!=path.parent.parent.name:
                return
            if path.parent.name=='api':
                if db.execute('SELECT 1 FROM requests WHERE doc=? AND role=? AND turn=?',request).fetchone():
                    return
            elif db.execute('SELECT 1 FROM turns WHERE rid=?',(hashed,)).fetchone():
                return
            key = job+':'+hashed
        else:
            return
        parts = []
        for msg in body['input']:
            content = msg.get('content',[])
            if isinstance(content,str):
                parts.append(dict(type='input_text',text=content))
            elif isinstance(content,list):
                parts.extend(part for part in content if isinstance(part,dict))
        text = []
        for part in parts:
            if part.get('type')=='input_text':
                value = part['text']
                try:
                    value = json.loads(value)
                except ValueError:
                    pass
                text.append(visible(value))
        data = json.dumps(dict(instructions=redact(body.get('instructions','')),text=text,
                               images=sum(p.get('type')=='input_image' for p in parts)),
                          ensure_ascii=False,indent=2)
        if len(data)>16000:
            data = data[:16000]+'\n[truncated]'
        directory = folder/'private-inputs'
        directory.mkdir(mode=0o700,exist_ok=True)
        target = directory/'previews.sqlite3'
        if target.resolve()!=target or target.exists() and target.stat().st_nlink!=1:
            return
        with closing(sqlite3.connect(target,timeout=.05)) as store,store:
            target.chmod(0o600)
            store.execute('PRAGMA secure_delete=ON')
            store.execute('CREATE TABLE IF NOT EXISTS inputs(id TEXT PRIMARY KEY,at REAL,preview TEXT)')
            now = time.time()
            store.execute('DELETE FROM inputs WHERE at<?',(now-7*86400,))
            store.execute('INSERT OR IGNORE INTO inputs VALUES(?,?,?)',(key,now,data))
            store.execute('DELETE FROM inputs WHERE rowid <= (SELECT rowid FROM inputs ORDER BY rowid DESC LIMIT 1 OFFSET 2000)')
    except Exception:
        # Optional diagnostics must never affect an authorized call or its receipt.
        return
