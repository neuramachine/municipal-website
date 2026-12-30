"""Private, source-only snapshots for blind municipal story investigations."""
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from .. import evidence, ledger, qualification
from ..contracts import digest, encode, require
from ..permit import file_sha, private


def read(path):
    return json.loads(path.read_bytes())


def save(path, payload):
    import os
    with path.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(encode(payload).encode())
        f.flush()
        os.fsync(f.fileno())


def available():
    """A listing, a prior grant or Reader inclusion alone never authorizes source access."""
    import store
    base = store.ROOT/"municipal_data/sources/katzrin/originals"
    with closing(sqlite3.connect(store.CORPUS.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("pragma query_only=on")
        rows = db.execute("""select d.id,d.sha256,d.source_path,d.pages,d.retrieval_status,
              d.metadata_status,d.metadata_json from documents d join document_formats f
              on f.document_id=d.id where municipality=? and f.media_type='application/pdf'
              and not exists (select 1 from context_document_exclusions e
              where e.document_id=d.id and e.source_sha256=d.sha256)""", ("Katzrin",)).fetchall()
    result = {}
    for doc,h,name,pages,status,marker,raw in rows:
        m = json.loads(raw or '{}')
        path = Path(name or '')
        host = urlsplit(m.get("source_url") or "").hostname or ""
        if (path.parent != base or path.suffix.lower() != '.pdf' or path.resolve()!=path
                or not path.is_file() or doc!='doc-'+h[:20] or status.startswith(('excluded','sealed'))
                or store.archive_access(m,marker,h,status) is not None
                or m.get('issuer_relationship') not in (None,'municipal')
                or m.get('source_permissions') is not None
                or any(m.get(k) for k in ('paid','paywall','requires_payment','subscription_required',
                                           'municipal_context_source','restrictions'))
                or not (host.removeprefix('www.') in ('katsrin.com','katsrin.co.il') or host.endswith('.gov.il'))):
            continue
        require(h not in result, "Duplicate archive source")
        result[h] = dict(path=str(path), pages=pages, publisher=host, sha=h, marker=marker, status=status,
                         metadata=sha256(raw.encode()).hexdigest())
    return result


def check(snapshot, folder, keys=None):
    """Recheck use rights, source identity, per-page grants and live classification."""
    require(folder.resolve()==folder and snapshot["city"]==4100 and snapshot["synthetic"] is False,
            "Private Katzrin originals only")
    sources = snapshot["objects"]
    grants = read(private(folder/'permissions.json'))
    require(set(sources)==set(grants)==set(ledger.source_slice(snapshot)), "Changed membership")
    if snapshot.get('format'):
        from . import web_snapshots
        require(snapshot['format']==web_snapshots.FORMAT and (keys is None or set(keys)<=set(sources)),
                'Unrecognized archived source set')
        return web_snapshots.check(snapshot,folder,grants)
    live = available()
    for h in (sources if keys is None else keys):
        s, g = sources[h], grants[h]
        require(h in live and h==s['sha'] and digest(g)==s['grant'] and digest(live[h])==g['owner']
                and g['city']==4100 and g["uses"]==s["rights"] and not g.get("pages")
                and not g.get("withdrawn") and g["uses"].get("publication") is False,
                "Source or permissions changed")
        path=Path(live[h]["path"])
        state=path.stat()
        require(g["file"]==[state.st_dev,state.st_ino,state.st_size,state.st_mtime_ns],
                "Archive source file changed")
        if keys is not None:
            require(file_sha(path)==h, "Archive original changed")


def prepare(folder, records, listings, cutoff, owner):
    """Rebuild neutral coordinates using Collection's versioned PDF reader."""
    from shutil import copyfile
    folder.mkdir(mode=0o700)
    live=available()
    grants={}
    rows=[]
    for h,row in sorted(records.items()):
        require(h==row["sha"] and not row["hold"] and row["city"]==4100 and row['original']
                and row["family"]==h and row["paid"] is False, "Source not enrolled")
        record=live[h]
        require((row["publisher"],row["pages"])==(record["publisher"],record["pages"]), "Different archive metadata")
        path=Path(record["path"])
        copy=folder/(h+".pdf")
        copyfile(path,copy)
        require(file_sha(copy)==h, "Original mismatch")
        s=path.stat()
        grants[h]=dict(city=4100, owner=digest(record), file=[s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns],
                       uses=dict(inspect=True,research=True,model=True,publication=False),
                       owner_reference=owner)
        rows.append(row)
    save(folder/"permissions.json",grants)
    snap=qualification.inventory(folder, rows, cutoff)
    cache=qualification.load_catalogue(folder,snap)
    for h,item in cache.items():
        require(item["pages"]==records[h]["pages"], "Unverified physical page count")
        if h in listings:
            item.update(listing=listings[h]["listing"],listing_digest=digest(listings[h]))
    snap=qualification.save_catalogue(folder,snap,cache)
    check(snap,folder)
    save(folder/"snapshot.json",snap)
    return snap


def inventory(folder):
    snap=read(private(folder/'snapshot.json'))
    check(snap,folder)
    qualification.load_catalogue(folder,snap)
    return snap, evidence.Inventory(folder,snap)

