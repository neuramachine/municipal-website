"""Store research cases and provider observations outside the published map databases."""
import hashlib
import json
import math
import sqlite3
from contextlib import closing, contextmanager
from urllib.parse import urlsplit


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def revision(record):
    # Several decisions can share a PDF and even a page. Bind reviews and external
    # hits to the selected item, its title and its cited version of the source.
    keys = ("city", "record_id", "milestone", "title", "sha256", "pages")
    return hashlib.sha256(encode([record[key] for key in keys]).encode()).hexdigest()


@contextmanager
def connect(path, *, create=False, readonly=False):
    mode = "ro" if readonly else ("rwc" if create else "rw")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=30)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        # Refuse to initialize the research schema inside an unrelated database.
        app_id = 0x504C4345
        if readonly:
            if db.execute("PRAGMA application_id").fetchone()[0] != app_id:
                raise ValueError("Select a separate place-research database")
            yield db
            return
        with db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA application_id").fetchone()[0] != app_id:
                if not create or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                    raise ValueError("Select a separate place-research database")
                db.execute(f"PRAGMA application_id={app_id}")
                db.execute("""CREATE TABLE cases (
                    revision TEXT PRIMARY KEY, record_id TEXT NOT NULL, city TEXT NOT NULL,
                    current INTEGER NOT NULL, status TEXT NOT NULL, packet TEXT NOT NULL)""")
                db.execute("CREATE UNIQUE INDEX current_case ON cases(record_id) WHERE current=1")
                db.execute("""CREATE TABLE provider_hits (
                    revision TEXT NOT NULL REFERENCES cases, lead_id TEXT NOT NULL,
                    observation TEXT NOT NULL, PRIMARY KEY(revision,lead_id,observation))""")
        yield db


def save(db, case):
    record = case["decision"]
    with db:
        db.execute("UPDATE cases SET current=0 WHERE record_id=? AND revision<>? AND current=1",
                   (record["record_id"], case["revision"]))
        db.execute("""INSERT INTO cases VALUES (?,?,?,1,?,?)
            ON CONFLICT(revision) DO UPDATE SET current=1,status=excluded.status,packet=excluded.packet""",
                   (case["revision"], record["record_id"], record["city"], case["status"], encode(case)))


def show(db, record_id, version=None):
    where = "revision=?" if version else "current=1"
    args = (record_id, version) if version else (record_id,)
    row = db.execute("SELECT revision,packet FROM cases WHERE record_id=? AND " + where, args).fetchone()
    if not row:
        raise ValueError("No collected case for that record and version")
    packet = json.loads(row[1])
    packet["provider_hits"] = [json.loads(raw) for raw, in db.execute(
        "SELECT observation FROM provider_hits WHERE revision=? ORDER BY lead_id,observation", (row[0],))]
    return packet


def add_hit(db, hit):
    # Incoming providers supply observations only. They cannot set a review
    # state, modify a case assessment or write a decision-to-feature binding.
    required = ("revision", "lead_id", "provider", "query", "name", "url")
    if not isinstance(hit, dict) or any(not isinstance(hit.get(k), str) or not hit[k].strip() for k in required):
        raise ValueError("A provider hit requires " + ", ".join(required))
    allowed = {*required, "provider_id", "address", "latitude", "longitude", "retrieved_at", "feature_type",
               "excerpt", "source_locator"}
    if hit.keys() - allowed:
        raise ValueError("Unknown provider-hit fields: " + ", ".join(sorted(hit.keys() - allowed)))
    for key in hit.keys() - {"latitude", "longitude"}:
        if not isinstance(hit[key], str):
            raise ValueError(f"{key} must be text")
    url = urlsplit(hit["url"])
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ValueError("A provider hit requires a source URL")
    if "latitude" in hit or "longitude" in hit:
        for key, limit in (("latitude", 90), ("longitude", 180)):
            value = hit.get(key)
            if type(value) not in (float, int) or not math.isfinite(value) or abs(value) > limit:
                raise ValueError("Supply valid WGS84 latitude and longitude together")
    row = db.execute("SELECT packet FROM cases WHERE revision=?", (hit["revision"],)).fetchone()
    if not row or hit["lead_id"] not in {lead["id"] for lead in json.loads(row[0])["leads"]}:
        raise ValueError("Unknown case revision or lead")
    with db:
        cur = db.execute("INSERT OR IGNORE INTO provider_hits VALUES (?,?,?)",
                         (hit["revision"], hit["lead_id"], encode(dict(hit, status="unreviewed"))))
    return cur.rowcount
