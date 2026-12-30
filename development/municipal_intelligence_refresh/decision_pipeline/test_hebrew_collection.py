"""Offline Collection approval → Hebrew source review → isolated Desk results."""
from contextlib import closing
from copy import deepcopy
import json
import sqlite3

import pytest

import hebrew_results as results
import hebrew_runs as runs
import store
from test_hebrew_desk import finished, mock_api, preview
from test_pipeline import CITY, Fixture
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, TEXTS
from development.municipal_intelligence_refresh.decision_hebrew import test_readings as scripted


def permission(sha, basis="meeting", day="2025-05-05"):
    return dict(issuer_relationship="municipal", catalogue_year_basis=basis, verified_source_dates={basis:day},
                collection_evidence=dict(policy="municipal-archive-1", archive_class="verified",
                    archive="approved_and_stored", original_sha256=sha, source_review_eligible=True,
                    decision_extraction=False, classification="verified", governing_date="supported",
                    source_review="required", date_basis=basis, date_value=day),
                collection_approval=dict(signature="PRIVATE_SIGN"),
                collection_review=dict(approved_signature="PRIVATE_SIGN", original_sha256=sha,
                    archive_policy="municipal-archive-1", archive_class="verified", sources=dict(date=["p1.image"])))


def check(role="meeting", day="2025-05-05", at="p1.image", **kw):
    return dict(matches_target=True, issuer="עיריית דוגמה", reason="תאריך הישיבה בכותרת",
                date=dict(value=day, role=role, at=at), inspect=[]) | kw


@pytest.fixture()
def managed(tmp_path, catalogue, monkeypatch):
    with store.connect(tmp_path / "work") as db:
        f = Fixture(tmp_path, db)
        pdf = catalogue[1] / "synthetic.pdf"
        f.add("a", path=pdf, count=3)
        f.grant = permission(store.digest(pdf))
        with closing(sqlite3.connect(f.src)) as c, c:
            c.executescript("""alter table documents add column retrieval_status;
                               alter table documents add column metadata_status;
                               create table pages(document_id,page,raw_text);""")
            c.executemany("insert into pages values('a',?,?)",enumerate(TEXTS,1))
            c.execute("""update documents set metadata_json=?,retrieval_status='archive_verified_passages',
                         metadata_status='municipal_archive_verified' where id='a'""", (store.dump(f.grant),))
        f.sync()
        f.body = dict(spec=dict(mode="hebrew_api", budget=2_000_000, service="responses", cities=[CITY],
                      format="all", maxPages=3, limit=1, start=None, end=None, undated=True, band="all",
                      topics="", exclude=""), confirmed=True, authorizeModels=True, authorizeAPI=True,
                      key="sk-only-in-memory-synthetic")

        def source(doc, **options):
            return runs.evidence.Source(doc, f.src, catalogue[1], **options)

        monkeypatch.setattr(runs, "Source", source)
        monkeypatch.setattr(runs, "WorkerSource", source)
        monkeypatch.setattr(results, "Source", source)
        monkeypatch.setattr(runs.models, "api_request", lambda *_: pytest.fail("Unexpected provider access"))
        f.open = lambda: source("a", archive_check=runs.collection_review)
        yield f


def change(f, grant):
    with closing(sqlite3.connect(f.src)) as c, c:
        c.execute("update documents set metadata_json=? where id='a'",(store.dump(grant),))


def test_single_provider_only_and_live_approval(managed):
    f = managed
    for mode, service, count in (("hebrew_pair", "responses", 0), ("hebrew_direct", "codex", 1),
                                 ("hebrew_api", "responses", 1)):
        f.body["spec"].update(mode=mode, service=service)
        p = preview(f.db, f.body)
        assert p["total"] == p["sourceReviews"] == count
    with pytest.raises(ValueError, match="restricted"):
        runs.Source("a")
    f.grant["collection_review"]["sources"]["date"] = ["t1:1"]
    change(f, f.grant)
    with pytest.raises(ValueError, match="Preview again"):
        runs.Manager(f.work).start(f.db, f.body)
    change(f, permission(f.grant["collection_evidence"]["original_sha256"], day="2025-05-06"))
    assert preview(f.db, f.body)["total"] == 0


@pytest.mark.parametrize("bad", ["conflicting", "context", "sealed", "unapproved"])
def test_alias_rechecked_after_selection(managed, bad):
    f = managed
    with closing(f.open()) as src:
        other = permission(src.info["sha256"], day="2025-05-09")
        status = "archive_verified_passages"
        if bad == "context":
            other["collection_evidence"]["source_review_eligible"] = False
        if bad == "sealed":
            status, other = "sealed_not_opened", {}
        if bad == "unapproved":
            other["collection_approval"]["signature"] = "mismatch"
        with closing(sqlite3.connect(f.src)) as c, c:
            c.execute("""insert into documents select 'alias',source_path,sha256,municipality,pages,text_pages,
                         ?,?,? from documents where id='a'""", (json.dumps(other),status,
                         None if bad == "sealed" else "municipal_archive_verified"))
        with pytest.raises(ValueError, match="restricted"):
            src.recheck_archive()
        assert preview(f.db, f.body)["total"] == 0


@pytest.mark.parametrize("answer", [check("document"), check(day="2025-05-06"), check(matches_target=False),
                                    check(at="p1.region1"), check(date=None), check(issuer=None)])
def test_no_extraction_on_unverified_source(managed, monkeypatch, answer):
    f = managed
    api = scripted.API([answer])
    mock_api(monkeypatch, api)
    m = runs.Manager(f.work)
    preview(f.db, f.body)
    data = finished(m, m.start(f.db, f.body)["batch"])
    assert data["state"] == "review", data["note"]
    final = data["documents"][0]["arms"]["api"]["final"]
    assert len(api.creates) == len(api.counts) == 1 and not final["source_review"]["confirmed"]
    assert final["issues"] and final["status"] == "needs_review" and not final["records"]


def test_review_precedes_both_readers_and_replays_without_charges(managed, tmp_path):
    f = managed
    seq = [check(date=None, inspect=["p1.region1"]), check(at="p1.region1"), *scripted.scenario()]
    api, codex = scripted.API(deepcopy(seq)), scripted.actor(deepcopy(seq))
    with closing(f.open()) as src:
        for _ in range(2):
            result = scripted.run(src, tmp_path / "api", api)
            assert result["status"] == "complete" and len(result["records"]) == 2
            assert result["source_review"]["confirmed"] and result["source_review"]["at"] == "p1.region1"
            with runs.responses.workspace(tmp_path / "direct") as db:
                _, other = runs.direct.baseline(src, runs.direct.Sessions(db, 10, codex))
                assert other["records"] == result["records"]
    assert len(api.creates) == len(codex.clients) == len(api.counts) == 5
    for body in api.creates[:4]:
        encoded = json.dumps(scripted.packet(body), ensure_ascii=False)
        hidden = ("PRIVATE_SIGN", "archive_review", "2025-05-05", "תאריך הישיבה בכותרת")
        assert all(s not in encoded for s in hidden)
    assert "p1.region1" in json.dumps(api.creates[1])


def test_final_meeting_cannot_change_checked_date(managed, tmp_path):
    f = managed
    grant = permission(f.grant["collection_evidence"]["original_sha256"], "issued", "2025-05-12")
    change(f, grant)
    with closing(f.open()) as src:
        api = scripted.API([check("document", "2025-05-12"), *scripted.scenario()])
        result = scripted.run(src, tmp_path / "api", api)
    assert result["source_review"]["confirmed"]
    assert "meeting" in result["blocked"] and not result["records"]


@pytest.mark.parametrize("after", [1, 4])
def test_withdrawal_stops_before_next_request_or_admission(managed, tmp_path, after):
    f = managed

    class Withdrawing(scripted.API):
        def call(self, path, key, body=None):
            response = super().call(path, key, body)
            if not path and len(self.creates) == after:
                f.grant["collection_evidence"]["source_review_eligible"] = False
                change(f, f.grant)
            return response

    api = Withdrawing([check(), *scripted.scenario()])
    work = tmp_path / "api"
    with closing(f.open()) as src, pytest.raises(ValueError, match="not authorized"):
        scripted.run(src, work, api)
    final = json.loads((work / "a" / "result.json").read_text())
    assert len(api.creates) == len(api.counts) == after
    assert not final["records"] and final["failure"]


def test_completed_review_links_recheck_permissions(managed, monkeypatch):
    f = managed
    mock_api(monkeypatch, scripted.API([check(), *scripted.scenario()]))
    m = runs.Manager(f.work)
    preview(f.db, f.body)
    key = m.start(f.db, f.body)["batch"]
    data = finished(m, key)
    assert data["state"] == "finished"
    assert data["documents"][0]["arms"]["api"]["final"]["source_review"]["date"]["value"] == "2025-05-05"
    assert "PRIVATE_SIGN" not in json.dumps(data)
    assert not f.count("records")
    query = dict(id=key, doc="a", page="1")
    assert results.original(m, query)[1] == "image/jpeg"
    f.grant["collection_evidence"]["archive_class"] = "context"
    change(f, f.grant)
    with pytest.raises(ValueError, match="not authorized"):
        results.original(m, query)


@pytest.mark.parametrize("issued", [True, False])
def test_scheduled_meeting_is_context_only(managed, tmp_path, issued):
    reading = scripted.inventory()
    entry = reading["findings"][0]
    entry.update(document="context", dates=entry["dates"][:1] if issued else [],
                 reason="הזמנה בלבד, ללא תיעוד החלטות")
    reading["findings"] = [entry]
    seq = [check("scheduled"), reading, reading, scripted.judgment(reading)]
    api = scripted.API(deepcopy(seq))
    with closing(managed.open()) as src:
        result = scripted.run(src, tmp_path / "api", api)
        with runs.responses.workspace(tmp_path / "direct") as db:
            _, direct = runs.direct.baseline(src, runs.direct.Sessions(db, 10, scripted.actor(deepcopy(seq))))
    for out in (result, direct):
        assert out["status"] == "context", out["issues"]
        assert out["source_review"]["date"]["role"] == "scheduled"
        assert out["source_review"]["date"]["value"] == "2025-05-05"
        assert not out["records"] and out["meeting"]["date"] is None
        assert [d["value"] for d in out["meeting"]["dates"]] == (["2025-05-12"] if issued else [])
    for body in api.creates[:3]:
        assert "2025-05-05" not in json.dumps(scripted.packet(body))


def test_scheduled_date_never_authorizes_matching_vote(managed, tmp_path):
    with closing(managed.open()) as src:
        api = scripted.API([check("scheduled"), *scripted.scenario()])
        result = scripted.run(src, tmp_path / "api", api)
    assert result["source_review"]["confirmed"]
    assert "scheduled" in result["blocked"]["meeting"] and not result["records"]


@pytest.mark.parametrize("basis,day", [("meeting", "2025-05-06"), ("issued", "2025-05-05")])
def test_schedule_still_requires_correct_grant(managed, tmp_path, basis, day):
    change(managed, permission(managed.grant["collection_evidence"]["original_sha256"], basis, day))
    with closing(managed.open()) as src:
        api = scripted.API([check("scheduled")])
        result = scripted.run(src, tmp_path / "api", api)
    assert not result["source_review"]["confirmed"] and len(api.creates) == 1
    assert result["status"] == "needs_review" and not result["records"]

def planned(**values):
    return dict(check("scheduled"),scope="planned_only",checked=["p1.image","p2.image","p3.image"],
                issued=dict(role="document", value="2025-05-01",at="p1.image")) | values


def test_background_needs_two_blind_full_source_checks_and_replays(managed,tmp_path):
    seq = [planned(reason="נימוק פרטי של הבודק הראשון"),planned()]
    api = scripted.API(deepcopy(seq))
    with closing(managed.open()) as src:
        result = scripted.run(src,tmp_path/"api",api)
        repeat = scripted.API([])
        saved = scripted.run(src,tmp_path/"api",repeat)
        assert not repeat.creates and saved==result
        with runs.responses.workspace(tmp_path/"direct") as db:
            _,direct = runs.direct.baseline(src, runs.direct.Sessions(db,10,scripted.actor(deepcopy(seq))))
    for out in (result,direct):
        assert not out.get("verification_only") and out["status"]=="context" and out["records"]==[]
        assert set(out["stages"])=={"source_review","background_review"}
        assert out["meeting"]["date"] is None and out["meeting"]["scheduled"]["value"]=="2025-05-05"
        assert out["meeting"]["dates"][0]["value"]=="2025-05-01"
        assert out["review"]["meeting"]["independent"]["value"]["reason"]==seq[1]["reason"]
        assert len(out["source_coverage"])==2 and all(len(c["proof"])==3 for c in out["source_coverage"])
    assert len(api.creates)==2
    assert seq[0]["reason"] not in json.dumps(api.creates[1],ensure_ascii=False)
    assert api.creates[0]["input"][:2]==api.creates[1]["input"][:2]


@pytest.mark.parametrize("different", [
    dict(scope="uncertain"),dict(scope="other"),dict(checked=["p1.image","p2.image"]),
    dict(issued=None),dict(issuer="מחלקה אחרת"),dict(inspect=["p1.region3"]),
    dict(date=dict(role="meeting",value="2025-05-05",at="p1.image")),
    dict(date=dict(role="scheduled",value="2025-05-06",at="p1.image")),
    dict(issued=dict(role="document",value="2025-02-30",at="p1.image")),
])
def test_even_one_background_exception_requires_full_review(managed,tmp_path,different):
    seq=[planned(),planned(**different),*scripted.scenario()]
    api=scripted.API(seq)
    with closing(managed.open()) as src:
        result=scripted.run(src,tmp_path/"api",api)
    assert len(api.creates)==5 and not result["source_review"]["planned_only"]
    assert result["status"]=="needs_review" and not result["records"]
    assert not result.get("verification_only")
    assert all("planned_only" not in scripted.packet(req) for req in api.creates[2:4])


def test_partial_original_cannot_enter_short_path(managed,tmp_path):
    api=scripted.API([planned(checked=["p1.image"]),*scripted.scenario()])
    with closing(managed.open()) as src:
        result=scripted.run(src,tmp_path/"api",api)
    assert len(api.creates)==4 and "background_review" not in result["stages"]
    assert "meeting" in result["blocked"] and not result["records"]
