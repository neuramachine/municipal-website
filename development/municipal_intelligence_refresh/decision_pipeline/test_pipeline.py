"""Synthetic mechanics only. These fixtures are not municipal labels or model scores."""

import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import pymupdf
import pytest

import contract
import pipeline as p
import server
import store
from store import connect, digest, dump, get, issue, resolve_note, sync

CITY = "municipality-example"
DATE_LINE = "Committee 007 met on 2025-01-01."
PAGE = DATE_LINE + " Request 0410 was approved."
READ = {
    "kind": "original",
    "basis": "Page 1 complete",
    "pages": [{
        "page": 1, "english": PAGE, "blocked": False, "reason": "Full sheet",
        "source_date": {"role": "meeting", "value": "2025-01-01", "quote": DATE_LINE},
    }],
}
ITEM = {
    "ref": "0410",
    "date_role": "meeting",
    "action_date": None,
    "type": "approved",
    "title": "Requisition",
    "summary": "Approved",
    "authority": "Committee",
    "topics": ["Purchasing"],
    "proof": [{"page": 1, "quote": PAGE}],
    "facts": [{"kind": "identifier", "value": "0410", "proof": 0, "role": "Request"}],
    "gaps": [],
    "reason": "Operative line",
    "question": "Was there a contract?",
}
AGENDA = {
    "meeting": {
        "authority": "Committee",
        "number": "007",
        "date": "2025-01-01",
        "meeting_type": "Meeting",
        "participants": [],
    },
    "items": [ITEM],
    "coverage": "Heading to closing, p. 1",
    "pages_seen": [1],
}


class Fixture:
    def __init__(self, folder, db):
        self.db = db
        self.base = folder / "history.sqlite3"
        self.src = folder / "sources.sqlite3"
        self.work = folder / "work"
        with closing(sqlite3.connect(self.base)) as h:
            h.executescript("""
              create table cities(id,city);
              insert into cities values('municipality-example','Example');
              create table snapshot(city,sha,document_id,catalog_title,source_url);
              create table reviewed_documents(document_id,kind,coverage_limit);
              create table protocols(document_id,physical_pages,number,authority_he);
              create table meetings(doc,date);
              create table source_eligibility(document_id,final);
              create table remaining_catalogue_protocol_leads(document_id,queue_band);
              create table office_pagination(document_id,rendered_pages);
              create table supplemental_file_references(document_id,file_review);
              create table source_type_details(document_id);
            """)
        with closing(sqlite3.connect(self.src)) as c:
            c.executescript("""
               create table documents(id text primary key, source_path, sha256, municipality, pages, text_pages,metadata_json);
               create virtual table page_search using fts5(document_id unindexed,page unindexed,content);
            """)
        self.pdf = folder / "doc.pdf"
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((40, 40), PAGE)
            pdf.save(self.pdf)
        self.add("a")
        self.add("excluded", "Ramla")
        self.sync()
        self.key = get(db, "a")["key"]

    def add(self, name, city="Example", path=None, count=1):
        path = path or self.pdf
        with closing(sqlite3.connect(self.src)) as c, c:
            c.execute(
                "insert or replace into documents values(?,?,?,?,?,?,?)",
                (
                    name,
                    str(path),
                    digest(path),
                    city,
                    count,
                    count,
                    dump({"catalog_title": "A title"}),
                ),
            )
            c.execute("insert into page_search values(?,?,?)", (name, 1, PAGE))

    def sync(self):
        return sync(self.db, self.src, self.base)

    def claim(self, stage=None, actor=None):
        return p.claim(self.db, actor or stage or "author", doc="a", stage=stage, work=self.work)

    def submit(self, job, data):
        return p.submit(
            self.db,
            job["token"],
            dump({"token": job["token"], "inspected": True, "data": data}),
            self.work,
        )

    def send(self, stage, data):
        return self.submit(self.claim(stage), data)["next"]

    def translated(self):
        assert self.send(None, READ) == "check_read"
        assert self.send("check_read", READ) == "extract"

    def finish(self):
        self.translated()
        assert self.send("extract", AGENDA) == "check_extract"
        return self.send("check_extract", AGENDA)

    def count(self, table):
        return self.db.execute("select count(*) from " + table).fetchone()[0]


@pytest.fixture
def f(tmp_path):
    with connect(tmp_path / "work") as db:
        yield Fixture(tmp_path, db)


def test_direct_reader_rejects_matching_managed_alias(f):
    import hebrew_runs
    f.add("new")
    with closing(sqlite3.connect(f.src)) as c, c:
        c.execute("alter table documents add column retrieval_status")
        c.execute("create table pages(document_id,page,raw_text)")
        c.execute("update documents set retrieval_status='native_text_indexed'")
        c.execute("update documents set retrieval_status='archive_original_only' where id='new'")
    with pytest.raises(ValueError, match="independent English review"):
        hebrew_runs.evidence.Source("a", f.src, f.pdf.parent)
    with closing(hebrew_runs.evidence.Source("excluded", f.src, f.pdf.parent)) as other:
        assert other.info["municipality"] == "Ramla"


def test_restricted_alias_blocks_open_job_before_sync_and_after_restart(f):
    f.translated()
    job = f.claim("extract")
    f.add("duplicate")
    with closing(sqlite3.connect(f.src)) as c, c:
        c.execute("alter table documents add column retrieval_status")
        # Even losing the metadata must not convert a managed row to a legacy grant.
        c.execute("update documents set retrieval_status='archive_verified_passages',metadata_json='{' where id='duplicate'")
    with pytest.raises(ValueError, match="Archive restriction"):
        f.submit(job, AGENDA)
    f.sync()
    assert get(f.db, "a")["kind"] == "archive_context"
    assert not f.db.execute("select 1 from jobs where state='open'").fetchone()
    assert not f.count("records")
    with closing(sqlite3.connect(f.src)) as c, c:
        c.execute("delete from documents where id='duplicate'")
    f.sync()
    with connect(f.work) as db:
        assert p.audit(db, f.work)["errors"] == []
        assert get(db, "a")["stage"] == "context"
        with pytest.raises(ValueError, match="Archive only"):
            p.current(db, get(db, "a"))
        assert not p.claim(db, "retry", doc="a", stage="extract", work=f.work)["task"]


def test_approved_collection_scope(f, tmp_path):
    import batches
    ledger = tmp_path / "collection.sqlite3"
    with closing(sqlite3.connect(f.base)) as h:
        h.executescript("alter table cities add column authority_code; update cities set authority_code=1")
    with closing(sqlite3.connect(ledger)) as desk:
        desk.executescript("""
            create table items(city, doc, sha, hints, stage);
            create table authorities(city, code);
            insert into authorities values ('Example',1),('Ramla',2),('Other',3),('Mismatch',5),('Reuse',1);
        """)
    with closing(sqlite3.connect(f.src)) as src:
        src.executescript("""
            create table municipal_collection_scope(municipality,authority_code,collection_decision);
            create table municipal_authority_catalog(municipality,authority_code,registry_name_he);
            insert into municipal_collection_scope values ('Example',1,'collect'),('Ramla',2,'collect'),
                ('Other',3,'pending_source_review'),('Mismatch',4,'collect'),('Reuse',1,'collect');
            insert into municipal_authority_catalog select municipality,authority_code,'test'
                from municipal_collection_scope;
        """)
    def rescan(expand=False):
        return sync(f.db, f.src, f.base, collection=ledger, collection_authorities=expand)
    assert rescan()['added']==0
    assert rescan(True)['added']==1
    assert batches.known_cities(f.db)=={CITY:'Example','authority-2':'Ramla'}
    assert get(f.db,'a')['key']==f.key
    with closing(sqlite3.connect(f.src)) as src, src:
        src.execute("update municipal_collection_scope set collection_decision='collect' where authority_code=3")
    assert rescan()['retired']==0 and 'authority-3' not in batches.known_cities(f.db)
    rescan(True)
    assert batches.city_info(f.db)['authority-3']['code']==3
    with closing(sqlite3.connect(ledger)) as desk, desk:
        desk.execute("delete from authorities where code=2")
    with pytest.raises(ValueError,match="missing or changed"):
        rescan()
    assert get(f.db,'excluded')['active'] and batches.known_cities(f.db)['authority-2']=='Ramla'


def test_scope_duplicate_replacement_and_release(f):
    assert f.sync()["added"] == 0
    assert f.count("docs") == 1
    f.add("alias")
    assert f.sync()["catalog_rows"] == 2 and get(f.db, "alias")["key"] == f.key
    assert p.search(f.db, "0410", CITY)[0]["key"] == f.key
    job = f.claim()
    assert not f.claim()["task"]
    p.release(f.db, job["token"], "Confirmed no worker")
    with pytest.raises(ValueError, match="no longer"):
        f.submit(job, READ)
    job = f.claim()
    f.pdf.write_bytes(b"changed")
    f.add("a")
    f.add("alias")
    stats = f.sync()
    assert (stats["changed"], stats["retired"], stats["added"]) == (2, 1, 1)
    assert get(f.db, "a")["key"] != f.key and not p.list_jobs(f.db)
    with pytest.raises(ValueError, match="no longer"):
        f.submit(job, READ)
    assert not get(f.db, f.key, False)["active"]
    assert not f.db.execute("pragma foreign_key_check").fetchall()


def test_blind_capture_release_and_retry(f):
    one = f.claim()
    with pytest.raises(ValueError):
        f.submit(one, {**READ, "pages": []})
    assert f.submit(one, READ)["next"] == "check_read"
    assert f.submit(one, READ)["state"] == "already accepted"
    assert f.count("attempts") == 2
    with pytest.raises(ValueError, match="separate"):
        f.claim("check_read", "author")
    check = f.claim("check_read")
    assert PAGE not in Path(check["request"]).read_text()
    assert not f.count("verdicts")
    assert f.submit(check, READ)["next"] == "extract"
    task = f.claim("extract")
    packet = Path(task["request"])
    assert not any(
        t in packet.read_text() for t in [str(f.pdf), CITY, "source_url", "source_id", "native_text"]
    )
    assert (packet.parent / "1.txt").read_text() == PAGE
    with pytest.raises(ValueError, match="Quote"):
        f.submit(task, {**AGENDA, "items": [{**ITEM, "proof": [{"page": 1, "quote": "fabrication"}]}]})
    assert f.submit(task, AGENDA)["next"] == "check_extract"
    assert not f.count("records")
    with pytest.raises(ValueError, match="separate"):
        f.claim("check_extract", "check_read")
    assert f.send("check_extract", AGENDA) == "done"
    assert f.count("records") == 1 and p.audit(f.db, f.work)["errors"] == []
    assert p.export(f.db, f.work / "sample", f.work)["decisions"] == 1


def dated_source(f, text, proof):
    # Render the same evidence the simulated readers return.
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((42, 40), text)
        pdf.save(f.pdf)
    f.add("a")
    f.sync()
    f.key = get(f.db, "a")["key"]
    return dict(READ, pages=[dict(READ["pages"][0], english=text, source_date=proof)])


@pytest.mark.parametrize("proof", [
    None,
    dict(role="deadline", value="2025-04-30", quote="Deadline 2025-04-30"),
    dict(role="meeting", value="2025-04-31", quote="Meeting 2025-04-31"),
    dict(role="document", value="2025", quote="Year 2025"),
    dict(role="meeting", value="2025-01-01", quote="Invented meeting 2025-01-01"),
])
def test_no_verified_date_stops_before_extraction(f, proof):
    read = dated_source(f, "Year 2025. Deadline 2025-04-30. Meeting 2025-04-31.", proof)
    with f.db:
        f.db.execute("update aliases set details=?", (dump({"catalog_date": "2025-01-01"}),))
    assert f.send(None, read) == "check_read"
    assert f.send("check_read", read) == "hold"
    assert not f.claim("extract")["task"] and not f.count("records")
    problem = server.detail(f.db, f.key)["issues"][0]
    assert problem["category"] == "Document date" and problem["blocking"]


def test_only_document_issue_date_is_context(f):
    line = "Issued on 2024-02-29."
    text = line + " Request 0410 was approved."
    read = dated_source(f, text, dict(role="document", value="2024-02-29", quote=line))
    f.send(None, read)
    assert f.send("check_read", read) == "extract"
    agenda = deepcopy(AGENDA)
    agenda["meeting"].update(date=None, number=None)
    agenda["items"][0]["proof"][0]["quote"] = text
    f.send("extract", agenda)
    assert f.send("check_extract", agenda) == "done"
    detail = server.detail(f.db, f.key)
    assert detail["meeting"]["date"] is None
    assert detail["meeting"]["date_context"] == dict(read["pages"][0]["source_date"], page=1)
    assert server.listing(f.db, {"view": "decisions"})["rows"][0]["day"] is None
    assert p.audit(f.db, f.work)["errors"] == []


def test_separate_signature_never_inherits_meeting_date(f):
    line = "Signed by chair. Signature date: blank."
    read = dated_source(f, PAGE + "\n" + line, READ["pages"][0]["source_date"])
    f.send(None, read)
    assert f.send("check_read", read) == "extract"
    signed = dict(ITEM, date_role="signature", title="Chair acceptance", summary="Signed",
                  authority="Chair", proof=[dict(page=1, quote=line)], facts=[],
                  gaps=["Signature date unknown"])
    agenda = dict(AGENDA, items=[ITEM, signed])
    f.send("extract", agenda)
    assert f.send("check_extract", agenda) == "done"
    folder = f.work / "export"
    assert p.export(f.db, folder, f.work)["decisions"] == 2
    doc, = json.loads((folder / "decisions.json").read_text())
    assert doc["meeting"]["date_context"] == dict(READ["pages"][0]["source_date"], page=1)
    first, second = doc["records"]
    assert first["day"] == "2025-01-01"
    assert second["date_role"] == "signature" and second["day"] is second["action_date"] is None
    with f.db:
        f.db.execute("update records set day='2025-01-01' where position=2")
    with pytest.raises(ValueError, match="Decision date changed"):
        p.export(f.db, f.work / "invalid", f.work)


def test_separate_dated_act_requires_its_own_proof():
    signed = dict(ITEM, date_role="signature", action_date="2025-03-04")
    agenda = dict(AGENDA, items=[signed])
    with pytest.raises(ValueError, match="own cited"):
        contract.verify_semantics(agenda, {1: PAGE})
    line = "Signed on 2025-03-04."
    signed.update(proof=[dict(page=1, quote=line)],
                  facts=[dict(kind="date", value="2025-03-04", role="signature", proof=0)])
    contract.verify_semantics(agenda, {1: PAGE + line})
    assert contract.decision_day(signed, agenda["meeting"]) == "2025-03-04"
    signed["facts"][0]["role"] = "meeting"
    with pytest.raises(ValueError, match="own cited"):
        contract.verify_semantics(agenda, {1: PAGE + line})


def test_blind_date_disagreement_on_scan_needs_resolution(f):
    with pymupdf.open(f.pdf) as source, pymupdf.open() as scan:
        page = scan.new_page()
        page.insert_image(page.rect, pixmap=source[0].get_pixmap())
        scan.save(f.pdf)
    f.add("a")
    f.sync()
    f.send(None, dict(READ, pages=[dict(READ["pages"][0], source_date=None)]))
    assert not (f.work / "pages" / digest(f.pdf) / "page-1.txt").read_text().strip()
    assert f.send("check_read", READ) == "resolve_read"
    choice = dict(choose="second", reason="Full date in heading on page 1", uncertainty="")
    assert f.send("resolve_read", {"resolutions": {"1": choice}}) == "extract"
    assert f.send("extract", AGENDA) == "check_extract"
    assert f.send("check_extract", AGENDA) == "done"
    with f.db:
        f.db.execute("update docs set meeting=json_set(meeting,'$.date_context.page',9)")
    with pytest.raises(ValueError, match="evidence changed"):
        p.export(f.db, f.work / "invalid", f.work)


@pytest.mark.parametrize("day", [None, "2025-01-03"])
def test_agreeing_extractors_cannot_omit_or_replace_date(f, day):
    f.translated()
    agenda = dict(AGENDA, meeting=dict(AGENDA["meeting"], date=day))
    f.send("extract", agenda)
    assert f.send("check_extract", agenda) == "hold"
    assert not f.count("records")


def test_issue_date_cannot_be_promoted_to_meeting_day():
    evidence = dict(role="document", value="2025-01-01", page=1)
    with pytest.raises(ValueError, match="verified document date"):
        p.check_meeting_date(AGENDA["meeting"], evidence)


def test_conflicting_dates_across_read_packets(f):
    with pymupdf.open() as pdf:
        for day in ["2025-01-01"] * 4 + ["2025-01-02"]:
            pdf.new_page().insert_text((42, 40), PAGE.replace("2025-01-01", day))
        pdf.save(f.pdf)
    f.add("a", count=5)
    f.sync()
    start = dict(READ, pages=[dict(READ["pages"][0], page=n) for n in range(1, 5)])
    last = json.loads(dump(dict(READ["pages"][0], page=5)).replace("2025-01-01", "2025-01-02"))
    f.send(None, start)
    assert f.send("check_read", start) == "read"
    f.send("read", dict(pages=[last]))
    assert f.send("check_read", dict(pages=[last])) == "hold"
    assert "pages 1 and 5" in f.db.execute("select note from issues where blocking").fetchone()[0]
    assert not f.claim("extract")["task"]


def test_previous_contract_keeps_history_out_of_new_exports(f):
    p.prepare(f.db, "a", f.work)
    with f.db:
        f.db.execute("update docs set rules=?", (store.PRE_DATE_RULES,))
    f.sync()
    assert get(f.db, "a")["rules"] == store.RULES
    assert f.finish() == "done"
    with f.db:
        f.db.execute("update docs set rules=?", (store.PRE_DATE_RULES,))
        f.db.execute("update jobs set packet=json_set(packet,'$.contract',?)", (store.PRE_DATE_RULES,))
    f.sync()
    assert get(f.db, "a")["stage"] == "done" and f.count("records") == 1
    assert p.audit(f.db, f.work)["earlier_contract_sources_excluded_from_export"] == 1
    assert p.export(f.db, f.work / "historical", f.work)["decisions"] == 0


def test_arbitration_unresolved_never_admitted(f):
    f.translated()
    f.send("extract", AGENDA)
    assert (
        f.send("check_extract", {**AGENDA, "items": [{**ITEM, "type": "discussed"}]})
        == "resolve_extract"
    )
    with pytest.raises(ValueError):
        f.claim("resolve_extract", "extract")
    assert (
        f.send(
            "resolve_extract",
            {
                "resolutions": {
                    "1": {
                        "choose": "unable_to_judge",
                        "reason": "Conflict on page 1",
                        "uncertainty": "Cannot determine",
                    }
                }
            },
        )
        == "done"
    )
    assert f.count("records") == 0 and f.count("issues") == 1
    assert tuple(f.db.execute("select result,final from verdicts where phase='item'").fetchone()) == (
        "unable_to_judge",
        None,
    )


def test_original_vs_attachment_and_missing_coverage(f):
    f.send(None, READ)
    assert (
        f.send("check_read", {"kind": "context", "basis": "Appendix, p1", "pages": []})
        == "resolve_read"
    )
    job = f.claim("resolve_read")
    choice = {"choose": "first", "reason": "Page 1", "uncertainty": ""}
    with pytest.raises(ValueError, match="independently checked English"):
        f.submit(job, {"resolutions": {"source": choice}})
    assert (
        f.submit(job, {"resolutions": {"source": dict(choice, choose="second")}})["next"] == "context"
    )
    assert f.count("readings") == 0 and f.count("records") == 0
    with pytest.raises(ValueError):
        p.prepare(f.db, "a", f.work)


def test_blocked_translation(f):
    bad = {**READ, "pages": [dict(READ["pages"][0], blocked=True, reason="Unreadable name")]}
    f.send(None, bad)
    assert f.send("check_read", bad) == "resolve_read"
    assert (
        f.send(
            "resolve_read",
            {
                "resolutions": {
                    "1": {
                        "choose": "unable_to_judge",
                        "reason": "No readable action",
                        "uncertainty": "Missing passage",
                    }
                }
            },
        )
        == "hold"
    )
    assert not f.count("readings")
    assert not f.claim("extract")["task"]
    with pytest.raises(ValueError):
        p.restore(f.db, "a", f.work)


def test_hash_mismatch_and_restore(f):
    job = f.claim()
    page = f.work / "pages" / digest(f.pdf) / "page-1.png"
    prev = page.read_bytes()
    page.write_bytes(b"wrong")
    with pytest.raises(p.Stale):
        f.submit(job, READ)
    assert get(f.db, "a")["stage"] == "hold" and p.audit(f.db, f.work)["errors"]
    with pytest.raises(ValueError):
        p.restore(f.db, "a", f.work)
    page.write_bytes(prev)
    assert p.restore(f.db, "a", f.work) == {"next": "read"}
    assert f.send("read", READ) == "check_read"


def test_changed_english_and_changed_original(f):
    f.translated()
    job = f.claim("extract")
    Path(job["request"]).with_name("1.txt").write_text("changed")
    with pytest.raises(p.Stale):
        f.submit(job, AGENDA)
    p.restore(f.db, "a", f.work)
    f.pdf.write_bytes(b"new source bytes")
    with pytest.raises(p.Stale):
        f.claim("extract")
    assert not f.count("records") and get(f.db, "a")["stage"] == "hold"


def test_notes_and_export_veto(f):
    job = f.claim()
    i = server.change(
        f.db,
        "issue",
        {
            "key": f.key,
            "category": "Note",
            "note": "Check missing attachment",
            "page": 1,
            "block": True,
        },
    )["id"]
    with pytest.raises(ValueError, match="blocking"):
        f.submit(job, READ)
    assert server.listing(f.db, {"view": "issues", "status": "blocked"})["total"] == 1
    assert server.listing(f.db, {"view": "queue", "group": "On hold"})["total"] == 1
    assert p.overview(f.db)["stages"] == {"hold": 1}
    resolve_note(f.db, i, "Resolved from source")
    f.submit(job, READ)
    f.send("check_read", READ)
    f.send("extract", AGENDA)
    f.send("check_extract", AGENDA)
    with f.db:
        issue(f.db, f.key, "Note", "Check dependencies", origin="manual", block=True)
    assert not p.export(f.db, f.work / "held", f.work)["decisions"]
    assert server.listing(f.db, {"view": "decisions", "q": "0410"})["rows"][0]["blocked"] == 1


def test_wrong_fact_quote_and_vote_ownership():
    bad = deepcopy(AGENDA)
    bad["items"][0]["facts"][0]["value"] = "0411"
    with pytest.raises(ValueError, match="verbatim"):
        contract.verify_semantics(bad, {1: PAGE})
    vote = {
        "kind": "vote",
        "role": "tally",
        "value": "approved",
        "proof": 0,
        "yes": 2,
        "no": 1,
        "abstain": 0,
        "total": 2,
        "unanimous": True,
    }
    assert len(list(contract.flags({"facts": [vote]}))) == 2
    with pytest.raises(ValueError, match="Repeated"):
        contract.verify_semantics({**AGENDA, "items": [{**ITEM, "facts": [vote, vote]}]}, {1: PAGE})
    bad["items"][0]["facts"] = [dict(vote, component="orphan")]
    with pytest.raises(ValueError, match="component"):
        contract.verify_semantics(bad, {1: PAGE})


def test_money_and_grouping():
    line = {
        "kind": "amount",
        "currency": "ILS",
        "owner": "Committee",
        "period": "2024",
        "stage": "request",
        "vat": None,
        "scale": 1000,
        "group": "fund",
        "part": "line",
        "number": "12.50",
    }
    total = dict(line, part="total", number="12500", scale="1")
    assert not list(contract.flags({"facts": [line, total]}))
    assert list(contract.flags({"facts": [line, dict(total, number="12499")]}))
    assert list(contract.flags({"facts": [line, dict(total, stage="award")]}))
    assert "agenda" in p.differences(AGENDA, {**AGENDA, "items": [ITEM, ITEM]}, "extract")


def test_page_batches_and_unprepared_recovery(f):
    assert p.page_range({"cursor": 1}, {"pages": [{"page": n, "chars": 0} for n in range(1, 9)]}) == [
        1,
        2,
        3,
        4,
    ]
    assert p.page_range(
        {"cursor": 1}, {"pages": [{"page": n, "chars": 6000} for n in range(1, 3)]}
    ) == [1]
    original = f.pdf.read_bytes()
    f.pdf.write_bytes(b"broken")
    with pytest.raises(ValueError):
        p.prepare(f.db, "a", f.work)
    assert get(f.db, "a")["stage"] == "hold"
    f.pdf.write_bytes(original)
    assert p.prepare(f.db, "a", f.work)["pages"] == 1
    assert not p.overview(f.db)["issues"]


def test_edition_hold(f):
    other = f.pdf.parent / "edition.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((42, 40), PAGE)
        pdf.save(other)
    f.add("edition", path=other)
    f.sync()
    with f.db:
        f.db.execute(
            "update docs set meeting=?,stage='done',physical=1 where doc='edition'",
            (dump(AGENDA["meeting"]),),
        )
    key = get(f.db, "edition")["key"]
    assert f.finish() == "compare"
    assert f.count("records") == 0
    assert (
        f.send(
            "compare",
            {
                "comparisons": {
                    key: {
                        "result": "alternate",
                        "reason": "Same order, different copy p1",
                        "pages": [1],
                        "other_pages": [1],
                    }
                }
            },
        )
        == "hold"
    )
    assert not f.count("records")


def test_multi_page_budget_and_resume(f):
    # The catalogue treats a five-page source as one indexed block.
    other = f.pdf.parent / "long.pdf"
    with pymupdf.open() as pdf:
        for n in range(1, 6):
            pdf.new_page().insert_text((42, 40), PAGE + str(n))
        pdf.save(other)
    f.add("a", path=other, count=1)
    f.sync()
    result = p.claim(f.db, "small", doc="a", max_pages=2, work=f.work)
    assert result["task"] is None and result["pages"] == 5 and not p.list_jobs(f.db)
    assert p.available(f.db, max_pages=4) is None
    assert p.available(f.db, max_pages=5)["physical"] == 5
    first = dict(
        READ, pages=[dict(READ["pages"][0], page=n, english=PAGE + str(n)) for n in range(1, 5)]
    )
    assert f.send("read", first) == "check_read"
    assert f.send("check_read", first) == "read"
    assert get(f.db, "a")["cursor"] == 5 and f.count("readings") == 4
    last = {"pages": [dict(READ["pages"][0], page=5, english=PAGE + "5")]}
    assert f.send("read", last) == "check_read"
    assert f.send("check_read", last) == "extract"
    assert p.english(f.db, get(f.db, "a")) == {n: PAGE + str(n) for n in range(1, 6)}
    assert p.overview(f.db)["issues"] == {"Pagination": 1}
    with pytest.raises(ValueError, match="every page"):
        f.send("extract", AGENDA)


def test_cross_document_reference_and_retired_target(f):
    other = f.pdf.parent / "target.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((55, 55), PAGE)
        pdf.save(other)
    f.add("b", path=other)
    f.sync()
    assert f.finish() == "done"
    results = p.leads(f.db, f.key)
    assert results[0]["term"] == "0410" and results[0]["candidates"][0]["document_id"] == "b"
    assert f.count("issues") == 0
    server.change(
        f.db, "issue", {"key": f.key, "category": "Reference", "note": "Inspect p1", "target": "b"}
    )
    assert server.detail(f.db, get(f.db, "b")["key"])["incoming"][0]["key"] == f.key
    with closing(sqlite3.connect(f.src)) as c, c:
        c.execute("delete from documents where id='b'")
    f.sync()
    assert p.overview(f.db)["issues"]["Dependency changed"] == 1


def test_layout_and_script_isolation(tmp_path):
    from render import render

    src = tmp_path / "wide.html"
    src.write_text(
        '<html dir="rtl"><body style="width:1500px"><table style="width:100%"><tr><td>FIRST</td><td>LAST</td></tr></table><script>document.body.innerText="UNSAFE"</script></body></html>'
    )
    data = render({"sha": digest(src), "path": str(src), "format": "html", "manifest": None}, tmp_path)
    raw = (tmp_path / "pages" / digest(src) / "page-1.txt").read_text()
    assert data["pages"][0]["points"][0] > 1100
    assert "FIRST" in raw and "LAST" in raw and "UNSAFE" not in raw
