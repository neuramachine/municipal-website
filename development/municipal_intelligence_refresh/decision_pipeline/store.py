"""Local, append-audited work queue. Only this SQLite file is writable."""

import hashlib
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import collection_targets
import editions

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CORPUS = ROOT / "municipal_data/database/corpus.sqlite3"
BASE = HERE.parent / "protocol_research/revision-29/research.sqlite3"
WORK = Path(os.environ.get("DECISION_WORK", ROOT / "runs/municipal_decisions")).resolve()
TAXONOMY = HERE / "taxonomy.json"
TYPES = json.loads(TAXONOMY.read_text())
# Bump the contract when the interpretation or required coverage changes.
PRE_DATE_RULES = hashlib.sha256(b"municipal-1.0\n" + TAXONOMY.read_bytes()).hexdigest()
RULES = hashlib.sha256(b"municipal-1.1\n" + TAXONOMY.read_bytes()).hexdigest()
STAGES = {
    "inbox": "Prepare pages",
    "read": "Read source",
    "check_read": "Check translation",
    "resolve_read": "Resolve translation",
    "extract": "Extract agenda",
    "check_extract": "Check decisions",
    "resolve_extract": "Resolve decisions",
    "compare": "Compare editions",
    "hold": "On hold",
    "done": "Reviewed",
    "context": "Supporting source",
    "screened": "Discovery only",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs(
 key TEXT PRIMARY KEY, city TEXT NOT NULL, sha TEXT NOT NULL,
 doc TEXT NOT NULL, title TEXT NOT NULL, path TEXT NOT NULL, url TEXT, format TEXT,
 indexed INTEGER, text_pages INTEGER, physical INTEGER, band TEXT, origin TEXT, stage TEXT,
 active INTEGER DEFAULT 1, added INTEGER, updated INTEGER, kind TEXT, rules TEXT,
 manifest TEXT, cursor INTEGER DEFAULT 1, meeting TEXT, summary TEXT,
 UNIQUE(city,sha));
CREATE INDEX IF NOT EXISTS queue ON docs(active,stage,band,city);
CREATE INDEX IF NOT EXISTS by_id ON docs(doc);
CREATE TABLE IF NOT EXISTS aliases(
 doc TEXT PRIMARY KEY, key TEXT REFERENCES docs, path TEXT, url TEXT, details TEXT);
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER PRIMARY KEY, key TEXT REFERENCES docs, at INTEGER, event TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS events_doc ON events(key);
CREATE TABLE IF NOT EXISTS issues(
 id INTEGER PRIMARY KEY, key TEXT REFERENCES docs, category TEXT, note TEXT, page INTEGER,
 item TEXT, target TEXT, origin TEXT, blocking INTEGER, opened INTEGER,
 closed INTEGER, resolution TEXT, unique_id TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS by_source ON issues(key,closed);
CREATE TABLE IF NOT EXISTS jobs(
 token TEXT PRIMARY KEY, key TEXT REFERENCES docs, stage TEXT, first INTEGER, actor TEXT,
 started INTEGER, expires INTEGER, packet TEXT, state TEXT, response TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS lock_doc ON jobs(key) WHERE state='open';
CREATE INDEX IF NOT EXISTS history ON jobs(key,stage,state);
CREATE TABLE IF NOT EXISTS attempts(
 seq INTEGER PRIMARY KEY, token TEXT REFERENCES jobs, at INTEGER, raw TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS readings(
 key TEXT REFERENCES docs, page INTEGER, english TEXT, digest TEXT,
 token TEXT REFERENCES jobs, PRIMARY KEY(key,page));
CREATE TABLE IF NOT EXISTS verdicts(
 key TEXT REFERENCES docs, phase TEXT, unit INTEGER, token TEXT REFERENCES jobs,
 result TEXT, final TEXT, reason TEXT, PRIMARY KEY(key,phase,unit));
CREATE TABLE IF NOT EXISTS records(
 id TEXT PRIMARY KEY, key TEXT REFERENCES docs, position INTEGER, code TEXT, title TEXT,
 day TEXT, body TEXT, data TEXT, search TEXT);
CREATE INDEX IF NOT EXISTS by_record_source ON records(key);
CREATE TABLE IF NOT EXISTS syncs(
 seq INTEGER PRIMARY KEY, at INTEGER, summary TEXT, fingerprint TEXT);
CREATE TABLE IF NOT EXISTS meta(name TEXT PRIMARY KEY,value TEXT);
"""

# A batch freezes document membership, while decisions and job proofs stay in the
# existing tables. Only queued / running rows own a source. A paused run keeps it.
BATCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS batches(
 id INTEGER PRIMARY KEY, started INTEGER NOT NULL,spec TEXT NOT NULL,budget INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS batch_runs(
 id INTEGER PRIMARY KEY,batch INTEGER REFERENCES batches,city TEXT,state TEXT,
 updated REAL,note TEXT DEFAULT '', UNIQUE(batch,city));
CREATE UNIQUE INDEX IF NOT EXISTS busy_city ON batch_runs(city)
 WHERE state IN ('queued','running','pausing','paused','stopping');
CREATE TABLE IF NOT EXISTS batch_files(
 id INTEGER PRIMARY KEY,run INTEGER REFERENCES batch_runs, key TEXT REFERENCES docs,
 initial TEXT,stage TEXT,cursor INTEGER,state TEXT,note TEXT DEFAULT '',updated REAL,
 outcomes INTEGER DEFAULT 0, UNIQUE(run,key));
CREATE UNIQUE INDEX IF NOT EXISTS busy_file ON batch_files(key)
 WHERE state IN ('queued','running');
CREATE INDEX IF NOT EXISTS files_by_run ON batch_files(run,state,id);
CREATE TABLE IF NOT EXISTS batch_steps(
 id INTEGER PRIMARY KEY,file INTEGER REFERENCES batch_files,stage TEXT,started REAL,ended REAL,
 provider TEXT,model TEXT,effort TEXT,token TEXT REFERENCES jobs,state TEXT,note TEXT DEFAULT '',
 input INTEGER,output INTEGER,charge INTEGER DEFAULT 0,receipt TEXT);
CREATE INDEX IF NOT EXISTS steps_by_file ON batch_steps(file,id);
"""


def dump(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def now():
    return int(time.time())


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_db(path):
    c = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute("pragma query_only=ON")
    return c


@contextmanager
def connect(work=WORK):
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    marker = work / ".single-source"
    if marker.exists():
        require((work / "desk.sqlite3").is_file(), "Incomplete isolated workspace")
    db = sqlite3.connect((work / "desk.sqlite3").as_uri(), uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("pragma foreign_keys=on")
    try:
        if not db.execute("pragma user_version").fetchone()[0]:
            db.execute("pragma journal_mode=wal")
            db.executescript(SCHEMA + "PRAGMA user_version=1;")
        if db.execute("pragma user_version").fetchone()[0] == 1:
            db.executescript("BEGIN IMMEDIATE;" + BATCH_SCHEMA + " PRAGMA user_version=2; COMMIT;")
        isolated = single_source(db)
        require(bool(isolated) == marker.exists(), "Incomplete isolated workspace")
        if isolated:
            require(marker.read_text() == isolated["binding"], "Isolated selection changed")
        yield db
    finally:
        db.close()


def single_source(db):
    row = db.execute("select value from meta where name='single_source'").fetchone()
    return json.loads(row[0]) if row else None


def event(db, key, action, detail):
    db.execute("insert into events(key,at,event,detail) values(?,?,?,?)", (key, now(), action, detail))


def issue(
    db,
    key,
    category,
    note,
    *,
    page=None,
    item=None,
    target=None,
    origin="system",
    block=False,
    uid=None,
):
    require(
        isinstance(note, str) and 0 < len(note.strip()) <= 20000,
        "A short issue description is required",
    )
    if key:
        doc = get(db, key, active=False)
        require(
            page is None
            or type(page) is int
            and page >= 1
            and (not doc["physical"] or page <= doc["physical"]),
            "Invalid physical page",
        )
    if target:
        get(db, target, active=False)
        require(key != target, "Choose a different source")
    cur = db.execute(
        """insert into issues(key,category,note,page,item,target,origin,blocking,opened,unique_id)
                   values(?,?,?,?,?,?,?,?,?,?) on conflict(unique_id) do nothing""",
        (key, category, note.strip(), page, item, target, origin, int(block), now(), uid),
    )
    if cur.rowcount and origin != "history":
        event(db, key, "Issue recorded", category + " · " + note[:240])
    return cur.lastrowid


def resolve_note(db, num, note):
    require(isinstance(note, str) and 0 < len(note.strip()) <= 2000, "Record how this was resolved")
    with db:
        row = db.execute("select * from issues where id=?", (num,)).fetchone()
        require(
            row and row["origin"] == "manual" and not row["closed"],
            "Only open manual notes can be closed here",
        )
        require(
            db.execute(
                "update issues set closed=?,resolution=? where id=? and closed is null",
                (now(), note, num),
            ).rowcount,
            "Issue already resolved",
        )
        event(db, row["key"], "Note resolved", note)


def get(db, key, active=True):
    row = db.execute("select * from docs where key=?", (key,)).fetchone()
    if not row:
        row = db.execute(
            "select d.* from aliases a join docs d using(key) where a.doc=?", (key,)
        ).fetchone()
    require(row and (not active or row["active"]), "Source missing or no longer current")
    return dict(row)


def fingerprint(corpus):
    # Refresh older queues once when catalogue fields or interpretation rules change.
    return "collection-targets-v3:" + RULES + ":" + dump(
        [
            (p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else None
            for p in (corpus, Path(str(corpus) + "-wal"), editions.REVIEWS)
        ]
    )


def import_cards(db, history, keys):
    """Resolve edition notes and their actual source pages from the prior review."""
    for r in history.execute("""select d.*,p.consolidated_code code,p.conclusion,a.sequence,
                              ec.limitation,ec.source_evidence,alt.topic_he,
                              ev.excerpt_he,ps.page,ps.document_id alternate_doc
                              from decisions d join consolidated_dispositions29 p on p.record_id=d.id
                              left join agenda_items a on a.id=d.id
                              left join edition_comparison29 ec on ec.source_evidence=p.source_evidence
                              left join agenda_items alt on alt.id=ec.alternative_item
                              left join evidence ev on ev.id=ec.source_evidence
                              left join passages ps on ps.id=ev.passage"""):
        key = keys.get(r["doc"])
        if not key:
            continue
        card = json.loads(r["card_json"])
        title = card.get("title_he") or card.get("title") or r["id"]
        if r["conclusion"] in ("vote_conflict", "additional_text"):
            # A superseded summary or unsupported tally would misrepresent the merged review.
            card.pop("vote", None)
            card.pop("summary_he", None)
            card["warning"] = r["limitation"]
            card["edition_note"] = r["conclusion"]
            card["edition_evidence"] = {
                "id": r["source_evidence"],
                "source": r["alternate_doc"],
                "key": keys.get(r["alternate_doc"]),
                "page": r["page"],
                "excerpt": r["excerpt_he"],
            }
            if r["conclusion"] == "additional_text":
                title = card["title_he"] = r["topic_he"] or title
                card.pop("source_text_he", None)
        card["action"] = r["code"]
        db.execute(
            """insert into records values(?,?,?,?,?,?,?,?,?) on conflict(id) do update set
            title=excluded.title, data=excluded.data, search=excluded.search, code=excluded.code
            where records.key=excluded.key and records.data<>excluded.data""",
            (
                r["id"],
                key,
                r["sequence"],
                r["code"],
                title,
                r["meeting_date"],
                r["authority"],
                dump(card),
                dump(card).lower(),
            ),
        )


def seed(db, history):
    """Carry over only reviewed material from a matching historical hash."""

    # Publisher IDs and catalogue paths may change independently of content.
    # Resolve each archived ID against its original municipality and bytes.
    bound = {
        (r["city"], r["sha"]): r["key"]
        for r in db.execute("select city,sha,key from docs where origin='history' and active")
    }
    keys = {
        r["document_id"]: bound[(r["city"], r["sha"])]
        for r in history.execute("select document_id,city,sha from snapshot")
        if (r["city"], r["sha"]) in bound
    }
    if not keys:
        return
    mapping = keys.get
    import_cards(db, history, keys)
    # A legacy field ID may identify a single item, or a discrepancy across editions.
    ids = {
        r[0]: keys.get(r[1])
        for r in history.execute(
            "select a.id,m.doc from agenda_items a join meetings m on m.id=a.meeting"
        )
    }
    for r in history.execute(
        "select id,reason,initial_json from field_validation where result='unable_to_judge'"
    ):
        ref = max((s for s in ids if r["id"].startswith(s)), key=len, default=None)
        if not ref:
            ref = next((s for s in ids if s in r["initial_json"]), None)
        if not ids.get(ref):
            continue
        issue(
            db,
            ids.get(ref),
            "Field uncertainty",
            r["reason"],
            item=ref,
            origin="history",
            uid="field/" + r["id"],
        )
    for r in history.execute("select id,reason from source_review where result='unable_to_judge'"):
        if not ids.get(r["id"]):
            continue
        issue(
            db,
            ids.get(r["id"]),
            "Disposition",
            r["reason"],
            item=r["id"],
            origin="history",
            uid="outcome/" + r["id"],
        )
    for r in history.execute(
        "select l.* from discovery_leads l left join lead_resolutions r using(id) where r.id is null"
    ):
        if not mapping(r["origin_doc"]):
            continue
        issue(
            db,
            mapping(r["origin_doc"]),
            "Reference",
            r["reason"],
            target=mapping(r["candidate_doc"]),
            item=r["origin_item"],
            origin="history",
            uid="ref/" + r["id"],
        )
    for r in history.execute("select * from office_pagination where status='render_incomplete'"):
        if not mapping(r["document_id"]):
            continue
        issue(
            db,
            mapping(r["document_id"]),
            "Rendering",
            "Previous Office render incomplete. Retry with an isolated converter.",
            origin="history",
            uid="office/" + r["document_id"],
        )


def collection_inputs(path):
    """Read the checkpoint and keep discovery hints only for older saved filters."""
    from contextlib import closing

    if not path or not path.exists():
        return {}, {}, None
    links = {}
    with closing(read_db(path)) as desk:
        inventory, warning = collection_targets.inventory(desk)
        for city, doc, digest_, hints in desk.execute(
            "select city,doc,sha,hints from items where stage='stored' and doc is not null"
        ):
            links.setdefault((city, doc, digest_), set()).update(json.loads(hints or "[]"))
    return links, inventory, warning


def additional_authorities(src, hist, collection, *, reader=read_db):
    """Preserve historical identifiers. Admit only exact, approved registry bindings."""
    from contextlib import closing

    require(collection and collection.is_file(), "Collection authority ledger unavailable")
    with closing(reader(collection)) as desk:
        registered = dict(desk.execute("select city,code from authorities"))
    history = {r["city"]: (r["authority_code"], r["id"]) for r in hist.execute(
        "select city,authority_code,id from cities"
    )}
    codes = {code for code, _ in history.values()}
    ids = {key for _, key in history.values()}
    extra = {}
    for name, code, he in src.execute("""
        select s.municipality,s.authority_code,a.registry_name_he
        from municipal_collection_scope s join municipal_authority_catalog a
          on a.authority_code=s.authority_code and a.municipality=s.municipality
        where s.collection_decision='collect' order by s.authority_code"""):
        if name in history or registered.get(name) != code or code in codes:
            continue
        key = f"authority-{code}"
        require(key not in ids and key not in extra, "Municipality identifier collision")
        extra[key] = dict(name=name, code=code, he=he or "")
    return extra


def archive_access(meta, marker, digest_, retrieval, *, reviewed_metadata=None):
    """Legacy rows retain their workflow. A new-format grant must be complete and consistent."""
    evidence = meta.get("collection_evidence")
    proof = meta.get("collection_review")
    evidence = evidence if isinstance(evidence, dict) else {}
    proof = proof if isinstance(proof, dict) else {}
    managed = retrieval in ("archive_verified_passages", "archive_original_only")
    if not (managed or str(marker).startswith("municipal_archive_")
            or "archive_class" in evidence or "archive_policy" in proof):
        return None
    date_basis = evidence.get("date_basis")
    stamp = evidence.get("date_value")
    # Only the source-scoped Desk authenticates a separate information-year
    # index against the signed resolution. A raw archive scan cannot opt in.
    basis = meta.get("catalogue_year_basis")
    indexed = (basis == "information_dates" and reviewed_metadata is not None
               and reviewed_metadata == sha(dump(meta).encode()))
    if (managed and marker == "municipal_archive_verified"
            and date_basis in ("meeting","issued") and isinstance(stamp, str) and len(stamp) == 10
            and meta.get("verified_source_dates") == {date_basis: stamp}
            and (basis == date_basis or indexed) and meta.get("issuer_relationship") == "municipal"
            and evidence.get("policy") == proof.get("archive_policy") == "municipal-archive-1"
            and evidence.get("archive_class") == proof.get("archive_class") == "verified"
            and evidence.get("original_sha256") == proof.get("original_sha256") == digest_
            and evidence.get("archive") == "approved_and_stored"
            and evidence.get("source_review_eligible") is True and evidence.get("source_review") == "required"
            and evidence.get("decision_extraction") is False and evidence.get("classification") == "verified"
            and evidence.get("governing_date") == "supported"
            and proof.get("approved_signature") and isinstance(meta.get("collection_approval"),dict)
            and proof["approved_signature"] == meta["collection_approval"].get("signature")):
        return "review"
    return "context"


def live_access(src, digest_, municipality, *, reviewed_metadata=None):
    """Check all matching originals, even when an alias has changed since sync."""
    columns = {r[1] for r in src.execute("pragma table_info(documents)")}
    marker = "metadata_status" if "metadata_status" in columns else "null"
    retrieval = "retrieval_status" if "retrieval_status" in columns else "null"
    grants = set()
    for raw, status, text_status in src.execute(
            f"select metadata_json,{marker},{retrieval} from documents where sha256=? and municipality=?",
            (digest_, municipality)):
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            meta = {}
        found = archive_access(meta if isinstance(meta,dict) else {}, status, digest_, text_status,
                               reviewed_metadata=reviewed_metadata)
        if found == "context":
            return None
        if found:
            evidence = meta["collection_evidence"]
            grants.add((evidence["date_basis"], evidence["date_value"]))
    return grants


def sync(db, corpus=CORPUS, base=BASE, *, collection=None, collection_authorities=False):
    """Rescan the selected scope. Explicit expansion persists in this queue only."""
    from contextlib import closing

    if single_source(db):
        from desk_scope import refresh
        require(not collection_authorities, "An isolated workspace cannot expand")
        return refresh(db)
    start = fingerprint(corpus)
    if collection is None and corpus == CORPUS:
        collection = ROOT / "municipal_data/collection/state/collection.sqlite3"
    hints, inventory, warning = collection_inputs(collection)
    with closing(read_db(corpus)) as src, closing(read_db(base)) as hist:
        src.execute("begin")
        cities = {r["city"]: r["id"] for r in hist.execute("select id,city from cities")}
        labels = {r["id"]: r["city"] for r in hist.execute("select id,city from cities")}
        prior_scope = db.execute("select value from meta where name='collection_authorities'").fetchone()
        expanded = collection_authorities or prior_scope is not None
        if expanded:
            extra = additional_authorities(src, hist, collection)
            require(extra, "No matching additional collection authorities")
            if prior_scope:
                saved = json.loads(prior_scope[0])
                for key, row in saved.items():
                    require(extra.get(key, {}).get("name") == row["name"],
                            "Collection authority missing or changed. Check the registry before sync.")
                if not collection_authorities:
                    extra = {key: extra[key] for key in saved}
            labels.update({key: row["name"] for key, row in extra.items()})
            cities.update({row["name"]: key for key, row in extra.items()})
        # Limit historical membership to its city AND exact bytes.
        prior = {
            (r["city"], r["sha"]): r
            for r in hist.execute("""
          select s.city,s.sha,s.document_id,s.catalog_title,s.source_url,r.kind,r.coverage_limit,
          p.physical_pages,m.date,p.number,p.authority_he,e.final,q.queue_band,o.rendered_pages
          from snapshot s left join reviewed_documents r using(document_id)
          left join protocols p using(document_id) left join meetings m on m.doc=s.document_id
          left join source_eligibility e using(document_id)
          left join remaining_catalogue_protocol_leads q using(document_id)
          left join office_pagination o using(document_id)""")
        }
        supplemental = {
            r[0]
            for r in hist.execute(
                "select distinct document_id from supplemental_file_references where file_review='validation_not_run' and document_id not in (select document_id from source_type_details)"
            )
        }
        status = (
            "retrieval_status"
            if any(r[1] == "retrieval_status" for r in src.execute("pragma table_info(documents)"))
            else "null"
        )
        marker = "metadata_status" if any(r[1]=="metadata_status" for r in src.execute("pragma table_info(documents)")) else "null"
        rows = src.execute(
            f"""select id,municipality,source_path,sha256,pages,text_pages,metadata_json,{status} retrieval,{marker} marker
               from documents where municipality in ("""
            + ",".join("?" * len(cities))
            + ") order by rowid",
            list(cities),
        )
        # Build a transient index outside the write transaction so agents can still submit.
        db.execute("drop table if exists temp.incoming")
        db.execute("""create temp table incoming(doc text primary key,key text,city text,sha text,
                path text,url text,title text,format text,indexed integer,text_pages integer,details text)""")

        reviewed = editions.links()
        possible = {}

        def incoming():
            for d in rows:
                city = cities[d["municipality"]]
                digest_ = (d["sha256"] or "").lower()
                key = sha(dump([city, digest_ or d["id"]]).encode())[:24]
                old = prior.get((city, digest_))
                path = d["source_path"] or ""
                try:
                    meta = json.loads(d["metadata_json"] or "{}")
                except ValueError:
                    meta = {}
                if not isinstance(meta, dict):
                    meta = {}
                url = meta.get("source_url") or (old and old["source_url"])
                title = (
                    meta.get("catalog_title")
                    or meta.get("publisher_title")
                    or (old and old["catalog_title"])
                    or Path(path).name
                    or d["id"]
                )
                details = {
                    x: meta[x]
                    for x in (
                        "catalog_date",
                        "catalog_year_strings",
                        "source_topics",
                        "collection_evidence",
                        "collection_observations",
                        "collection_topic_coverage",
                        "collection_withheld_topics",
                        "discovery_page",
                        "source_urls",
                        "document_type",
                        "publisher_link_text",
                    )
                    if x in meta
                }
                # Same precedence as Collection Desk's Archive detail. Role metadata
                # narrows work only and never supplies a decision or evidence label.
                verified = meta.get("verified_document_type")
                role = (
                    (verified.get("role") if isinstance(verified, dict) else None)
                    or meta.get("original_document_role")
                    or meta.get("document_type")
                )
                if role:
                    details["archive_role"] = str(role)
                link = (d["municipality"], d["id"], digest_)
                if link in hints:
                    details["collection_hints"] = sorted(hints[link])
                if d["retrieval"] == "sealed_not_opened":
                    details = {"sealed": True}
                    title = "Sealed original"
                    url = ""
                elif coverage := collection_targets.coverage(meta, *link, inventory, ROOT):
                    details["coverage"] = coverage
                access = archive_access(meta, d['marker'], digest_, d['retrieval'])
                if d["retrieval"] != "sealed_not_opened":
                    if link := reviewed.get((d["municipality"], digest_)):
                        details["edition"] = link
                    if d["marker"] == "municipal_archive_verified" and digest_:
                        if group := editions.candidate(city, meta):
                            possible.setdefault(group, {}).setdefault(digest_, []).append(d["id"])
                if access:
                    details['archive_access'] = access
                yield (
                    d["id"],
                    key,
                    city,
                    digest_ or "missing-" + d["id"],
                    path,
                    str(url or ""),
                    str(title),
                    Path(path).suffix.lower().lstrip(".") or "unknown",
                    d["pages"],
                    d["text_pages"],
                    dump(details),
                )

        with db:
            db.executemany("insert into incoming values(?,?,?,?,?,?,?,?,?,?,?)", incoming())
            editions.candidates(db, possible)
            db.execute("create index temp.upcoming on incoming(key)")
        with db:
            db.execute("begin immediate")
            require(db.execute("select value from meta where name='collection_authorities'").fetchone() == prior_scope,
                    "Municipality scope changed during sync. Run sync again.")
            first = not db.execute("select 1 from syncs limit 1").fetchone()
            stamp = now()
            db.execute("insert or replace into meta values('cities',?)", (dump(labels),))
            if expanded:
                db.execute("insert or replace into meta values('collection_authorities',?)", (dump(extra),))
            db.execute("insert or replace into meta values('corpus',?)", (str(corpus),))
            db.execute("insert or replace into meta values('history',?)", (str(base),))
            require(
                db.execute("select count(*) from incoming").fetchone()[0], "Empty scope, sync cancelled"
            )
            changed = db.execute(
                "select count(*) from aliases a join incoming i using(doc) where a.key<>i.key"
            ).fetchone()[0]
            retired = db.execute(
                "select key from docs where active and not exists(select 1 from incoming i where i.key=docs.key)"
            ).fetchall()
            for row in retired:
                db.execute("update docs set active=0,updated=? where key=?", (stamp, row[0]))
                db.execute("update jobs set state='retired' where key=? and state='open'", (row[0],))
                event(db, row[0], "Source retired", "No matching bytes in the current catalogue")
                for old in db.execute(
                    "select distinct key from issues where target=? and closed is null", (row[0],)
                ):
                    issue(
                        db,
                        old[0],
                        "Dependency changed",
                        "An earlier source is no longer current. Check the replacement before relying on this reference.",
                        target=row[0],
                        origin="sync",
                    )
            added = 0
            for d in db.execute("""select i.* from incoming i left join docs d using(key)
                              where d.key is null group by i.key having i.doc=min(i.doc)"""):
                old = prior.get((d["city"], d["sha"]))
                band, stage, origin = "new", "inbox", "live"
                kind = summary = physical = meeting = None
                if old:
                    origin = "history"
                    band = {"priority": "priority", "earlier_or_undated": "archive"}.get(
                        old["queue_band"], "linked" if old["document_id"] in supplemental else "other"
                    )
                    kind, summary, physical = old["kind"], old["coverage_limit"], old["physical_pages"]
                    if old["rendered_pages"] and not physical:
                        physical = old["rendered_pages"]
                    if kind:
                        stage = "done"
                        meeting = dump(
                            {
                                "date": old["date"],
                                "number": old["number"],
                                "authority": old["authority_he"],
                            }
                        )
                    elif old["final"] == "discovery_only":
                        stage = "screened"
                db.execute(
                    """insert into docs(key,city,sha,doc,title,path,url,format,indexed,text_pages,physical,
                           band,origin,stage,added,updated,kind,rules,meeting,summary)
                           values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        d["key"],
                        d["city"],
                        d["sha"],
                        d["doc"],
                        d["title"],
                        d["path"],
                        d["url"],
                        d["format"],
                        d["indexed"],
                        d["text_pages"],
                        physical,
                        band,
                        origin,
                        stage,
                        stamp,
                        stamp,
                        kind,
                        "revision-29" if stage != "inbox" else None,
                        meeting,
                        summary,
                    ),
                )
                added += 1
            db.execute(
                """update docs set active=1 where not active and exists(select 1 from incoming i where i.key=docs.key)"""
            )
            db.execute("""update docs set (doc,path,url,title,format,indexed,text_pages)=
                 (select doc,path,url,title,format,indexed,text_pages from incoming i where i.key=docs.key order by i.doc limit 1)
                 where active and not exists(select 1 from incoming i where i.doc=docs.doc and i.key=docs.key and
                 (i.path,i.url,i.title,i.format,i.indexed,i.text_pages) is (docs.path,docs.url,docs.title,docs.format,docs.indexed,docs.text_pages))""")
            db.execute("delete from aliases where doc not in (select doc from incoming)")
            db.execute("""insert into aliases select doc,key,path,url,details from incoming where true
                on conflict(doc) do update set key=excluded.key,path=excluded.path,url=excluded.url,details=excluded.details
                where (aliases.key,aliases.path,aliases.url,aliases.details) is not (excluded.key,excluded.path,excluded.url,excluded.details)""")
            # Collapse permissions by exact source, regardless of the preferred alias.
            # A context restriction survives removal of the original alias and restart.
            db.execute('''update docs set stage='context',kind='archive_context',
                       summary='Archive only. Decision processing is not authorized.',updated=?
                       where active and stage!='done' and (kind is not 'archive_context' or stage!='context')
                       and (kind='archive_context' or key in
                            (select key from incoming where json_extract(details,'$.archive_access')='context'))''', (stamp,))
            db.execute('''update jobs set state='retired' where state='open' and key in
                       (select key from docs where kind='archive_context')''')
            if first or added:
                seed(db, hist)
            # Rendering is unchanged. Reuse only preparations with no assignments.
            # Completed older work remains historical and is outside new exports.
            db.execute(
                """update docs set rules=? where active and rules=? and stage='read' and cursor=1
                   and not exists(select 1 from jobs where jobs.key=docs.key)""",
                (RULES, PRE_DATE_RULES),
            )
            for r in db.execute(
                """select key from docs where active and rules not in (?, 'revision-29')
                   and not (rules=? and stage in ('done','context'))""",
                (RULES, PRE_DATE_RULES),
            ).fetchall():
                hold(
                    db,
                    r["key"],
                    "Rules changed",
                    "Rules have changed. Revalidate this version before reuse.",
                )
            counts = {
                "sources": db.execute("select count(*) from docs where active").fetchone()[0],
                "catalog_rows": db.execute("select count(*) from aliases").fetchone()[0],
                "added": added,
                "changed": changed,
                "retired": len(retired),
                "at": stamp,
            }
            if warning:
                counts["coverage_warning"] = warning
            db.execute(
                "insert into syncs(at,summary,fingerprint) values(?,?,?)", (stamp, dump(counts), start)
            )
        return counts


def hold(db, key, category, message):
    db.execute("update docs set stage='hold',updated=? where key=?", (now(), key))
    db.execute("update jobs set state='blocked' where key=? and state='open'", (key,))
    uid = "hold/" + key + "/" + sha(message.encode())
    if not db.execute("select 1 from issues where unique_id=? and closed is null", (uid,)).fetchone():
        issue(
            db,
            key,
            category,
            message,
            block=True,
            uid=None
            if db.execute("select 1 from issues where unique_id=?", (uid,)).fetchone()
            else uid,
        )
