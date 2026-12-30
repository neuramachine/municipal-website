"""Disposable ledgers and invented source pages. Never contact a model."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3

import pymupdf
import pytest

import automation
import batches
import decision_transfer as tx
import desk_scope as scope
import pipeline
import store
from store import digest, dump, sha
from test_batches import answer, spec, start, tick
from test_pipeline import ITEM as BASE_ITEM, AGENDA as BASE_AGENDA, PAGE, READ

CITY = "authority-4100"
RESIDENT = "municipality-katzrin"
URL = "https://example.invalid/committee.pdf"
ITEM = dict(BASE_ITEM, title="Request 0410", summary="Request 0410 was approved.",
            proof=[dict(page=1, quote="Request 0410 was approved.")])
AGENDA = dict(BASE_AGENDA, items=[ITEM])
SECOND = "Request 0411 was approved subject to funding."
READING = deepcopy(READ)
READING["pages"][0]["english"] += "\n" + SECOND
DECISIONS = deepcopy(AGENDA)
DECISIONS["items"].append(dict(ITEM, ref="0411", title="Request 0411", summary=SECOND,
    facts=[dict(kind="condition", value="subject to funding", role="Funding", proof=0)],
    proof=[dict(page=1, quote=SECOND)]))


class Example:
    def __init__(self, root, reading=READING, *, draw_page=None):
        self.reading = reading
        pages = reading["pages"]
        self.work = root / "work"
        self.pdf = root / "sources" / "synthetic.pdf"
        self.pdf.parent.mkdir()
        with pymupdf.open() as pdf:
            for row in pages:
                page = pdf.new_page(width=460, height=max(145, 55 + 16*len(row["english"].splitlines())))
                if draw_page is None:
                    page.insert_text((20, 40), row["english"])
                else:
                    draw_page(page, row)
            pdf.save(self.pdf, no_new_id=True)
        self.sha = digest(self.pdf)
        self.doc = "doc-" + self.sha[:20]
        self.edition = root / "edition"
        (self.edition / "site/resident").mkdir(parents=True)
        self.registries()
        folder = root / "database"
        folder.mkdir()
        self.arc = folder / "corpus.sqlite3"
        self.col = root / "collection.sqlite3"
        history, pilot = root / "history.sqlite3", root / "pilot.sqlite3"
        with closing(sqlite3.connect(history)) as h, closing(sqlite3.connect(pilot)) as p:
            h.executescript("""create table cities(id,city,authority_code);
                insert into cities values('municipality-example','Example',99);""")
            p.executescript("""create table cities(id,label);
                insert into cities values('municipality-katzrin','קצרין');""")
        with closing(sqlite3.connect(self.col)) as c, c:
            c.executescript("""
                create table authorities(city,code,he);
                insert into authorities values('Katzrin',4100,'קצרין'),('Other',4000,'אחר');
                create table items(id,doc,city,sha,url,stage,step);
                create table merge_proposals(item,run,signature,payload);
                create table events(entity,action,ref,info,at);""")
            c.execute("insert into items values(11,?,'Katzrin',?,?,'stored','done')", (self.doc,self.sha,URL))
        with closing(sqlite3.connect(self.arc)) as c, c:
            c.executescript("""
                create table documents(id text primary key,source_path,sha256,municipality,pages,text_pages,
                   metadata_json,metadata_status,retrieval_status);
                create table source_urls(url,document_id);
                create table pages(document_id,page,raw_text);
                create table context_document_exclusions(document_id,source_sha256);
                create table municipal_collection_scope(authority_code,municipality,collection_decision);
                create table municipal_authority_catalog(authority_code,municipality,registry_name_he);
                insert into municipal_collection_scope values(4100,'Katzrin','collect'),(4000,'Other','collect');
                insert into municipal_authority_catalog values(4100,'Katzrin','קצרין'),(4000,'Other','אחר');
                insert into documents values('other','none','b','Other',1,1,'{}','',''),
                    ('old','none','c','Katzrin',1,1,'{}','','');""")
            c.execute("insert into documents values(?,?,?,'Katzrin',?,?,'{}','','native_text_indexed')",
                      (self.doc, str(self.pdf), self.sha, len(pages), len(pages)))
            c.executemany("insert into pages values(?,?,?)", [
                (self.doc, row["page"], row["english"]) for row in pages])
        self.paths = scope.inputs(self.edition, corpus=self.arc, collection=self.col, history=history, pilot=pilot)
        self.review()

    def registries(self, publishers=None, approved=None):
        registry = {"municipalities": dict(municipalities={RESIDENT: dict(authority_code=4100, name_he="קצרין")}),
                    "publishers": publishers or {}, "evidence-aliases": {},
                    "packing-parity": dict(approved_citation_versions=approved or {})}
        files = {}
        for k, v in registry.items():
            name = "resident/" + k + ".json"
            (self.edition / "site" / name).write_text(dump(v))
            files[name] = sha(dump(v).encode())
        (self.edition / "release.json").write_text(dump(dict(files=files,
            citations={doc: row["sha256"] for doc, row in (publishers or {}).items()})))

    def sql(self, statement, *args):
        with closing(sqlite3.connect(self.arc)) as c, c:
            return c.execute(statement, args).fetchall()

    def patch(self, **fields):
        meta = json.loads(self.sql("select metadata_json from documents where id=?", self.doc)[0][0])
        self.sql("update documents set metadata_json=? where id=?", dump(dict(meta, **fields)), self.doc)

    def review(self, role="committee_minutes", basis="meeting", **checked):
        label = dict(role=role, year_field=basis, dates={basis: "2025-01-01"}, relationship="municipal",
                     municipality="Katzrin", issuer="Synthetic committee", publisher="Example publisher",
                     decision="retain")
        resolution = dict(label=label, classification="verified", sha256=self.sha, validation="independently_reviewed",
                          date_gate_passed=True,
                          judgments={k: dict(result="confirmed", final=v) for k,v in [("role",role),("use","clear")]})
        resolution.update(checked)
        proof = dict(resolution=resolution, city="Katzrin", url=URL, original_sha256=self.sha,
                     capture=dict(http_status=200, request_url=URL, sha256=self.sha, observed_at="2026-11-01"),
                     packet_sha256="e"*64, binding=dict(id=11,archive=self.doc))
        data = dict(field_review=proof, item=dict(id=11,sha=self.sha,doc=self.doc))
        signature = scope.fingerprint(data)
        approval = dict(signature=signature, run=8, simulated=False)
        with closing(sqlite3.connect(self.col)) as c, c:
            c.execute("delete from merge_proposals")
            c.execute("insert into merge_proposals values(11,8,?,?)", (signature,dump(data)))
            c.execute("delete from events")
            c.execute("insert into events values('item','operator_merge',11,?,1797909987)", (dump(approval),))
        self.patch(source_url=URL, collection_field_completion=dict(approval=approval, sha256=self.sha,
                   review_sha256=scope.fingerprint(proof), packet_sha256=proof["packet_sha256"]))

    def observe(self):
        return scope.observe(self.paths, "4100", self.doc, self.sha)

    def select(self, authorize=True):
        binding = self.observe()["binding"]
        scope.select(self.work, self.paths, "4100", self.doc, self.sha, binding, synthetic=True)
        if authorize:
            with store.connect(self.work) as db:
                scope.authorize(db, binding, "synthetic approval")
        return binding

    def send(self, stage, data):
        with store.connect(self.work) as db:
            job = pipeline.claim(db, stage or "author", doc=self.doc, stage=stage, work=self.work,
                                 legacy_fixture=True)
            reply = dict(token=job["token"], inspected=True, data=data)
            return pipeline.submit(db, job["token"], dump(reply), self.work)["next"]

    def finish(self, agenda=DECISIONS, other=None):
        self.select()
        assert self.send(None, self.reading) == "check_read"
        assert self.send("check_read", self.reading) == "extract"
        assert self.send("extract", agenda) == "check_extract"
        return self.send("check_extract", other or agenda)


@pytest.fixture
def f(tmp_path):
    return Example(tmp_path)


def test_private_round_trip(f):
    assert f.finish() == "done"
    path = Path(tx.export(f.work)["file"])
    assert tx.export(f.work) == tx.validate(f.work, path)
    assert sha(path.read_bytes()) == path.stem
    assert not path.stat().st_mode & 0o277
    data = json.loads(path.read_bytes())
    assert data["synthetic"] and data["private"] and not data["permissions"]["publication"]
    assert data["verification"]["human_review"] == "not_documented"
    assert len(data["source"]["physical_pages"]) == 1
    assert len(data["decisions"]) == 2 and data["decisions"][1]["facts"][0]["kind"] == "condition"
    assert data["decisions"][0]["register_id"] != data["decisions"][1]["register_id"]
    assert str(f.work.parent) not in dump(data) and "synthetic approval" not in dump(data)
    assert tx.status(f.work)["action"] == "reuse"
    with store.connect(f.work) as db:
        assert not pipeline.claim(db, "another", work=f.work)["task"]
        assert store.sync(db)["added"] == 0
        assert db.execute("select count(*) from records").fetchone()[0] == 2


def test_isolated_selection_and_restart(f, monkeypatch):
    def never(*a, **kw):
        pytest.fail("Unexpected model or provider")

    for name in ("codex_models", "api_request", "from_codex", "invoke"):
        monkeypatch.setattr(batches.models, name, never)
    before = {p: digest(p) for p in (f.arc, f.col, Path(f.paths["history"]), Path(f.paths["pilot"]))}
    proposed = tx.preview(f.observe())
    assert proposed["relevance"] == "potential" and not proposed["source_qualification_permitted"]
    assert proposed["arrival"] == "existing_original_enriched" and not f.work.exists()
    binding = f.select(False)
    assert binding == proposed["binding"] and not (f.work / "pages").exists()
    for _ in range(2):
        with store.connect(f.work) as db:
            assert batches.known_cities(db) == {CITY: "Katzrin"}
            assert not automation.settings(db)["enabled"] and not automation.settings(db)["interval"]
            assert store.sync(db)["added"] == 0
            with pytest.raises(ValueError):
                store.sync(db, collection_authorities=True)
            assert [tuple(r) for r in db.execute("select city,doc,active from docs")] == [(CITY,f.doc,0)]
            assert not pipeline.claim(db, "author", work=f.work)["task"]
            with pytest.raises(ValueError):
                pipeline.prepare(db, f.doc, f.work)
            with pytest.raises(ValueError):
                scope.authorize(db, "old", "test")
            for service in ("responses", "codex"):
                with pytest.raises(ValueError):
                    batches.validate(db, spec(service, cities=[CITY]), {}, candidate={"full":service})
            with pytest.raises(ValueError):
                batches.validate(db, spec("responses", cities=[CITY]), {})
            assert db.execute("select count(*) from jobs").fetchone()[0] == 0
    assert before == {p: digest(p) for p in before}
    assert tx.status(f.work)["action"] == "await_permission"
    with pytest.raises(ValueError):
        f.select()
    (f.work / ".single-source").unlink()
    with pytest.raises(ValueError):
        with store.connect(f.work):
            pass


def test_mismatched_identity_and_receipt(f):
    with pytest.raises(ValueError):
        scope.observe(f.paths, "4000", f.doc, f.sha)
    with pytest.raises(ValueError):
        scope.observe(f.paths, "4100", f.doc, f.sha[:20] + "a"*44)
    with closing(sqlite3.connect(f.col)) as c, c:
        c.execute("delete from events")
    assert "receipt" in f.observe()["source"]["reason"].lower() or "evidence" in f.observe()["source"]["reason"]
    with pytest.raises(ValueError):
        f.select()
    f.sql("insert into municipal_authority_catalog values(4100,'Another','אחר')")
    with pytest.raises(ValueError, match="Conflicting"):
        f.observe()


def test_history_role_change_and_scheduled_date(f):
    f.review("agenda")
    older = f.observe()
    assert older["source"]["relevance"] == "context_only"
    with pytest.raises(ValueError):
        f.select()
    f.review(basis="scheduled")
    with pytest.raises(ValueError, match="Scheduled"):
        f.select()
    f.review()
    assert scope.changes(older, f.observe()) == "reclassified"
    f.select()
    f.review("public_notice")
    assert tx.status(f.work)["action"] == "reconsider_eligibility"
    with store.connect(f.work) as db:
        assert store.sync(db)["retired"] == 1
        assert not pipeline.claim(db, "author", work=f.work)["task"]


def test_metadata_alias_and_restricted_copy(f):
    f.finish()
    path = Path(tx.export(f.work)["file"])
    f.patch(catalog_title="An enriched heading", source_topics=["updated"])
    assert tx.status(f.work)["change"] == "metadata_only" and tx.validate(f.work, path)["valid"]
    f.sql("insert into documents select 'alias',source_path,sha256,municipality,pages,text_pages,?,"
          "metadata_status,retrieval_status from documents where id=?", dump(dict(source_url=URL+"2")), f.doc)
    assert tx.status(f.work)["change"] == "provenance_only"
    with pytest.raises(ValueError):
        tx.validate(f.work, path)
    with store.connect(f.work) as db:
        assert store.sync(db)["change"] == "provenance_only"
        assert db.execute("select count(*) from docs").fetchone()[0] == 1
    updated = json.loads(Path(tx.export(f.work)["file"]).read_bytes())
    assert updated["source"]["aliases"] == ["alias"]
    assert updated["decisions"] == json.loads(path.read_bytes())["decisions"]
    f.sql("update documents set retrieval_status='archive_original_only' where id='alias'")
    assert f.observe()["source"]["access"] == "restricted"
    with pytest.raises(ValueError):
        tx.export(f.work)


def test_citation_copies_only_as_locators(f):
    new = "d"*64
    doc = "doc-" + new[:20]
    version = dict(publisher_sha256=f.sha, replaces_sha256=f.sha, publisher_pages=[1], kind="excerpt")
    approved = {f.sha: dict(document_id=doc,sha256=new,publisher_url=URL,provenance=version)}
    f.registries({doc: dict(sha256=new,source_version=version,urls=[URL])}, approved)
    f.finish()
    source = json.loads(Path(tx.export(f.work)["file"]).read_bytes())["source"]
    assert source["sha256"] == f.sha and source["citations"][0]["publisher_pages"] == [1]
    f.registries()
    assert tx.status(f.work)["action"] == "review_editions"


def test_zero_is_not_failed_or_unresolved(f):
    assert f.finish(dict(AGENDA, items=[dict(ITEM, type="context")])) == "done"
    st = tx.status(f.work)
    assert st["register_admitted"] and st["verified_decisions"] == 0
    assert not st["export_eligible"] and st["action"] == "reuse"
    with pytest.raises(ValueError, match="no register decisions"):
        tx.export(f.work)


def test_review_incomplete_then_unresolved(f):
    assert f.finish(AGENDA, dict(AGENDA, items=[dict(ITEM, type="discussed")])) == "resolve_extract"
    with pytest.raises(ValueError):
        tx.export(f.work)
    assert f.send("resolve_extract", {"resolutions":{"1":dict(choose="unable_to_judge",
                  reason="Conflict on page 1",uncertainty="Unknown")}}) == "hold"
    assert not tx.status(f.work)["register_admitted"]
    with store.connect(f.work) as db:
        assert db.execute("select note from issues where blocking").fetchone()[0] == "Unresolved item 1"
    with pytest.raises(ValueError, match="incomplete"):
        tx.export(f.work)


def test_duplicate_outcome_not_two_admissions(f):
    assert f.finish(dict(AGENDA, items=[ITEM, dict(ITEM, title="0410")])) == "hold"
    with store.connect(f.work) as db:
        assert "Possible duplicate" in db.execute("select note from issues where blocking").fetchone()[0]
    with pytest.raises(ValueError, match="incomplete"):
        tx.export(f.work)


@pytest.mark.parametrize("change", [
    "bytes", "missing", "grant", "restriction", "permissions", "verdict", "page", "independent", "packet",
    "contract", "historic", "blocker", "record", "municipal", "file", "translation", "representation",
    "competing", "replacement", "reservation", "missing_review", "unauthorized_role",
])
def test_invalidations(f, change, monkeypatch):
    f.finish()
    path = Path(tx.export(f.work)["file"])
    with store.connect(f.work) as db, db:
        if change == "bytes":
            f.pdf.write_bytes(b"new revision")
        elif change == "missing":
            f.pdf.unlink()
        elif change == "grant":
            scope.revoke(db, "withdrawn")
        elif change == "restriction":
            f.sql("insert into context_document_exclusions values(?,?)", f.doc, f.sha)
        elif change == "permissions":
            f.patch(source_permissions={"semantic_processing": False})
        elif change == "verdict":
            db.execute("update verdicts set result='corrected' where phase='meeting'")
        elif change == "page":
            (f.work / "pages" / f.sha / "page-1.png").unlink()
        elif change == "independent":
            db.execute("update jobs set state='retired' where stage='check_read'")
        elif change == "packet":
            next((f.work / "packets").glob("*/request.json")).write_text("{}")
        elif change == "contract":
            monkeypatch.setattr(store,"RULES","new")
        elif change == "historic":
            db.execute("update docs set rules=?", (store.PRE_DATE_RULES,))
        elif change == "blocker":
            store.issue(db,store.get(db,f.doc)["key"],"Note","Review required",block=True)
        elif change == "record":
            db.execute("update records set data='{}' where position=2")
        elif change == "municipal":
            f.sql("update municipal_collection_scope set authority_code=123 where municipality='Katzrin'")
        elif change == "file":
            path.chmod(0o600)
            path.write_bytes(path.read_bytes()[:150])
        elif change == "translation":
            db.execute("update readings set english='Changed',digest=?", (sha(b"Changed"),))
        elif change == "representation":
            f.sql("update pages set raw_text='Correction'")
        elif change in ("competing","replacement"):
            meta = dict(verified_source_dates=dict(meeting_date="2025-01-01")) if change=="competing" else dict(source_url=URL)
            f.sql("update documents set metadata_json=? where id='old'", dump(meta))
            assert tx.status(f.work)["action"] == "review_editions"
        elif change == "reservation":
            db.execute("insert into batch_steps(state,charge) values('interrupted',900000)")
        elif change == "missing_review":
            f.patch(collection_field_completion=None)
        elif change == "unauthorized_role":
            f.review("agenda")
    with pytest.raises(tx.ERRORS):
        tx.validate(f.work, path)
    with pytest.raises(tx.ERRORS):
        tx.export(f.work)
    with store.connect(f.work) as db:
        assert db.execute("select count(*) from records").fetchone()[0] == 2
        assert db.execute("select count(*) from attempts").fetchone()[0] == 4
    assert path.exists()


def test_interrupted_export_and_changed_input(f, monkeypatch):
    f.finish()
    link = tx.os.link

    def fail(*args):
        raise OSError("Interrupted")

    monkeypatch.setattr(tx.os, "link", fail)
    with pytest.raises(OSError):
        tx.export(f.work)
    assert not list((f.work / "exports").iterdir())

    def change(*args):
        link(*args)
        f.patch(restrictions=["audit only"])

    monkeypatch.setattr(tx.os, "link", change)
    with pytest.raises(ValueError):
        tx.export(f.work)
    assert not list((f.work / "exports").iterdir())
    monkeypatch.setattr(tx.os, "link", link)
    f.patch(restrictions=None)
    assert tx.export(f.work)["valid"]


def test_selection_and_export_concurrency(f):
    def attempt(_):
        try:
            f.select(False)
            return True
        except (ValueError,OSError):
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1
    with store.connect(f.work) as db:
        scope.authorize(db,f.observe()["binding"],"synthetic")
    for phase, data in [(None,READING),("check_read",READING),("extract",AGENDA),("check_extract",AGENDA)]:
        f.send(phase, data)
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(tx.export, [f.work]*2)
    assert a == b and len(list((f.work / "exports").iterdir())) == 1


def test_relationship_replaces_only_current_revision(f):
    f.finish()
    old = Path(tx.export(f.work)["file"])
    first, second = json.loads(old.read_text())["decisions"]
    with store.connect(f.work) as db:
        tx.relate(db,f.work,first["register_id"],"corrects","earlier","b"*64,1,"a"*64)
    with pytest.raises(ValueError):
        tx.validate(f.work, old)
    new = json.loads(Path(tx.export(f.work)["file"]).read_text())["decisions"]
    assert new[0]["register_id"] == first["register_id"] and new[0]["revision"] != first["revision"]
    assert new[0]["relationships"][0]["prior"] == "earlier" and new[1] == second


def test_real_dispatcher_codex_only_with_doubles(f):
    f.select()
    calls = []

    def invoke(role, key, data, usage):
        assert role["provider"] == "codex" and not key
        stage = json.loads(data[1])["task"]
        calls.append(stage)
        usage(100,20,{"id":"test"})
        from test_investigation import scripted
        return answer(READING if stage.endswith("read") else scripted(json.loads(data[1])), images=stage != "extract")

    with store.connect(f.work) as db:
        f.db = db
        f.manager = batches.Manager(f.work,invoke=invoke)
        f.manager.catalog = {"fake":{"efforts":["medium"]}}
        start(f, spec("codex", cities=[CITY], limit=1))
        for _ in range(5):
            assert tick(f)
        assert calls == ["read","check_read","extract","check_extract"]
        assert db.execute("select sum(charge) from batch_steps").fetchone()[0] == 0
    assert tx.export(f.work)["valid"]


def managed(f):
    receipt = json.loads(f.sql("select metadata_json from documents where id=?",f.doc)[0][0])[
        "collection_field_completion"]
    evidence = dict(policy="municipal-archive-1",archive_class="verified",original_sha256=f.sha,
                    archive="approved_and_stored",source_review_eligible=True,source_review="required",
                    decision_extraction=False,classification="verified",governing_date="supported",
                    date_basis="meeting",date_value="2025-01-01")
    review = dict(archive_policy=evidence["policy"],archive_class="verified",original_sha256=f.sha,
                  approved_signature=receipt["approval"]["signature"],review_sha256=receipt["review_sha256"],
                  packet_sha256=receipt["packet_sha256"])
    f.patch(collection_field_completion=None,collection_review=review,collection_approval=receipt["approval"],
            collection_evidence=evidence,issuer_relationship="municipal",catalogue_year_basis="meeting",
            verified_source_dates={"meeting":"2025-01-01"}, document_type="committee_minutes")
    f.sql("update documents set metadata_status='municipal_archive_verified',"
          "retrieval_status='archive_original_only' where id=?", f.doc)


def indexed(f, *, basis="meeting", date_result="confirmed", refs=True):
    day = "2025-01-01"
    groups = [dict(scope="fact", kind="period", subject="Prior term", refs=["t1:1-1"],
                   independent_refs=["t1:1-1"] if refs else [],
                   dates=[dict(value=y, printed=y) for y in ("2021", "2023")])]
    f.review(basis=basis, information_dates=groups, information_date_version=6,
             judgments=dict(role=dict(result="confirmed",final="committee_minutes"),
                            use=dict(result="confirmed",final="clear"),
                            date=dict(result=date_result,final=f"{basis}:{day}")))
    managed(f)
    meta = json.loads(f.sql("select metadata_json from documents where id=?", f.doc)[0][0])
    years = [2021, 2022, 2023] + ([2025] if basis == "meeting" else [])
    f.patch(verified_source_dates={basis:day}, catalogue_year_basis="information_dates",
            information_dates=groups, catalog_year_strings=list(map(str, years)),
            collection_evidence=dict(meta["collection_evidence"], date_basis=basis, information_years=years))


@pytest.mark.parametrize("basis", ["meeting", "issued"])
def test_verified_date_separate_from_information_period(f, basis):
    indexed(f, basis=basis)
    current = f.observe()
    view = tx.preview(current)
    assert view["eligible_for_selection"] and not view["semantic_processing_authorized"]
    assert view["source_review"]["dates"] == {basis:"2025-01-01"}
    with closing(sqlite3.connect(f.arc)) as arc:
        assert store.live_access(arc, f.sha, "Katzrin") is None
    binding = f.select(authorize=False)
    with store.connect(f.work) as db:
        doc = lambda: store.get(db, scope.selected(db)[0]["key"])
        with pytest.raises(ValueError):
            pipeline.current(db, doc())
        scope.authorize(db, binding, "synthetic approval")
        pipeline.current(db, doc())
        f.patch(catalog_year_strings=["2025"])
        assert not tx.preview(f.observe())["eligible_for_selection"]
        with pytest.raises(ValueError):
            pipeline.current(db, doc())


@pytest.mark.parametrize("change", [
    dict(verified_source_dates={"meeting":"2021-01-01"}), dict(information_dates=[]),
    dict(catalogue_year_basis="year_only"), dict(restrictions=["limited"]),
    dict(collection_approval={"signature":"stale"})])
def test_index_does_not_override_archive_checks(f, change):
    indexed(f)
    f.patch(**change)
    assert not tx.preview(f.observe())["eligible_for_selection"]


@pytest.mark.parametrize("options", [dict(refs=False), dict(date_result="unresolved")])
def test_index_needs_independent_dates(f, options):
    indexed(f, **options)
    assert not tx.preview(f.observe())["eligible_for_selection"]


def test_managed_historical_arrival_then_grant_removed(f):
    managed(f)
    before = f.observe()
    assert scope.changes(None, before) == "historical_arrival"
    preview = tx.preview(before)
    assert preview["source_qualification_permitted"] and not preview["semantic_processing_authorized"]
    assert f.finish() == "done"
    path = Path(tx.export(f.work)["file"])
    assert json.loads(path.read_bytes())["meeting"]["date"] == "2025-01-01"
    f.patch(collection_evidence=None)
    assert f.observe()["source"]["access"] == "restricted"
    with pytest.raises(ValueError):
        tx.validate(f.work, path)


def test_new_recent_arrival_and_same_url_replacement(f):
    managed(f)
    with closing(sqlite3.connect(f.col)) as db, db:
        db.execute("update events set at=1750000000")
    new = f.observe()
    assert scope.changes(None,new) == "new_original"
    assert new["arrival"] == "current_year_arrival"
    revision = deepcopy(new)
    revision["source"]["sha256"] = "f"*64
    assert scope.changes(new, revision) == "revised_original"


def test_cross_workspace_reprocessing_and_prior_revision(f):
    f.finish()
    prior = f.work
    old_file = Path(tx.export(prior)["file"])
    old = json.loads(old_file.read_bytes())
    f.work = prior.parent / "next"
    with pytest.raises(ValueError, match="already selected"):
        f.select()
    f.sql("update pages set raw_text='A new evidence representation'")
    assert tx.status(prior)["action"] == "authorized_reprocessing"
    args = (f.work, f.paths, 4100, f.doc, f.sha, f.observe()["binding"])
    with pytest.raises(ValueError, match="Retire"):
        scope.select(*args, synthetic=True, previous=prior)
    with store.connect(prior) as db:
        assert store.sync(db)["retired"] == 1
        assert not db.execute("select active from docs").fetchone()[0]
        assert db.execute("select count(*) from records").fetchone()[0] == 2
    scope.select(*args, synthetic=True, previous=prior)
    assert not tx.status(f.work)["semantic_processing_authorized"]
    with store.connect(f.work) as db:
        scope.authorize(db, args[-1], "Second synthetic authorization")
    for stage, data in [(None, READING),("check_read", READING),("extract",DECISIONS),("check_extract",DECISIONS)]:
        f.send(stage, data)
    new = json.loads(Path(tx.export(f.work)["file"]).read_bytes())
    assert new["prior_processing"]["processing_revision"] == old["processing_revision"]
    assert new["processing_revision"] != old["processing_revision"]
    assert [r["register_id"] for r in new["decisions"]] == [r["register_id"] for r in old["decisions"]]
    with pytest.raises(ValueError):
        tx.validate(prior,old_file)
    assert old_file.exists()


def test_interrupted_claim_recovery_and_no_replay(f):
    f.select()
    with store.connect(f.work) as db:
        f.db = db
        f.manager = batches.Manager(f.work, invoke=lambda *a: pytest.fail("unexpected inference"))
        f.manager.catalog = {"fake":{"efforts":["medium"]}}
        start(f, spec("codex", cities=[CITY], limit=1))
        assert tick(f)
        assert f.manager.next_step(db)["role"]["provider"] == "codex"
    with store.connect(f.work) as db:
        manager = batches.Manager(f.work, invoke=lambda *a: pytest.fail("unexpected retry"))
        manager.recover(db)
        assert not manager.next_step(db)
        assert db.execute("select count(*) from batch_steps where state='interrupted'").fetchone()[0] == 1
    assert tx.status(f.work)["action"] == "review_interruption"
    with pytest.raises(ValueError):
        tx.export(f.work)


def test_adjudicated_evidence_ref_and_no_history_leak(f):
    other = dict(AGENDA, items=[dict(ITEM,title="Check heading")])
    assert f.finish(AGENDA,other) == "resolve_extract"
    assert f.send("resolve_extract", {"resolutions":{"1":dict(choose="first",reason="Page 1",uncertainty="")}}) == "done"
    out = json.loads(Path(tx.export(f.work)["file"]).read_bytes())
    adjudicated = next(v for v in out["verification"]["checks"] if v["phase"] == "item")
    assert len({adjudicated[k] for k in ("initial","independent","adjudication")}) == 3
    assert "Check heading" not in dump(out)
    with store.connect(f.work) as db:
        with pytest.raises(ValueError, match="decision_transfer"):
            pipeline.export(db, f.work / "raw", f.work)


def test_disabled_automation_and_single_claim(f):
    f.select()
    with store.connect(f.work) as db:
        with pytest.raises(ValueError):
            automation.Automation(None).save(db,dict(automation.DEFAULT,enabled=True))
        token = pipeline.claim(db,"author",work=f.work)["token"]
        assert not pipeline.claim(db,"second",work=f.work)["task"]
        scope.revoke(db,"withdrawn during processing")
        assert db.execute("select state from jobs where token=?",(token,)).fetchone()[0] == "retired"
        with pytest.raises(ValueError):
            pipeline.submit(db,token,dump(dict(token=token,inspected=True,data=READING)),f.work)
    assert not tx.status(f.work)["semantic_processing_authorized"]


def test_source_date_conflict_held_before_extraction(f):
    f.select()
    reading = deepcopy(READING)
    reading["pages"][0]["source_date"]["role"] = "document"
    assert f.send(None, reading) == "check_read"
    assert f.send("check_read", reading) == "hold"
    assert tx.status(f.work)["action"] == "review_interruption"
    with store.connect(f.work) as db:
        assert not pipeline.claim(db, "extract", stage="extract", work=f.work)["task"]
        assert db.execute("select count(*) from records").fetchone()[0] == 0


def test_command_contract_and_no_unapproved_probe(f,monkeypatch):
    binding = f.select(False)
    flags = ["--work", str(f.work)]
    with store.connect(f.work) as db:
        monkeypatch.setattr(batches.models, "codex_models", lambda: pytest.fail("unexpected model probe"))
        with pytest.raises(ValueError):
            batches.Manager(f.work).post(db,"batch-models",{"service":"codex"})
    assert tx.command(["status", *flags])["action"] == "await_permission"
    assert not tx.command(["authorize",*flags,"--binding",binding,"--approval-ref","simulated",
                           "--confirm-owner-approval"])["started"]
    assert not tx.command(["sync", *flags])["added"]
    assert tx.command(["status",*flags])["action"] == "ready_for_manual_start"
    for stage, data in [(None,READING),("check_read",READING),("extract",DECISIONS),("check_extract",DECISIONS)]:
        f.send(stage, data)
    result = tx.command(["export", *flags])
    assert tx.command(["validate",*flags,"--file",result["file"]]) == result
    assert tx.command(["revoke",*flags,"--reason","withdrawn"])["revoked"]
    with pytest.raises(ValueError):
        tx.command(["validate",*flags,"--file",result["file"]])


def test_untrusted_transfer_fields(f):
    f.finish(dict(AGENDA, items=[dict(ITEM,topics=["Synthetic secret sk-" + "x"*32])]))
    with pytest.raises(ValueError,match="Sensitive"):
        tx.export(f.work)
    assert not (f.work / "exports").exists()


def test_another_authority_and_unsupported_source(f):
    # Change the authority code in every authoritative table together.
    with closing(sqlite3.connect(f.col)) as c, c:
        c.execute("update authorities set code=4200 where code=4100")
    for table in ("municipal_collection_scope","municipal_authority_catalog"):
        f.sql(f"update {table} set authority_code=4200 where authority_code=4100")
    with closing(sqlite3.connect(f.paths["pilot"])) as p, p:
        p.execute("update cities set id='municipality-fixture'")
    name = "resident/municipalities.json"
    path = f.edition / "site" / name
    path.write_text(dump(dict(municipalities={"municipality-fixture":dict(authority_code=4200,name_he="קצרין")})))
    release = json.loads((f.edition/"release.json").read_bytes())
    release["files"][name] = digest(path)
    (f.edition/"release.json").write_text(dump(release))
    current = scope.observe(f.paths, "4200", f.doc, f.sha)
    assert current["source"]["municipality"]["resident"] == "municipality-fixture"
    assert current["source"]["municipality"]["desk"] == "authority-4200"
    f.sql("update documents set source_path=? where id=?", str(f.pdf.with_suffix(".docx")), f.doc)
    assert "Unsupported" in scope.observe(f.paths,"4200",f.doc,f.sha)["source"]["reason"]

