"""Desk integration tests use synthetic originals and provider doubles, or sealed pilot data."""
import json
import threading

import pytest

import hebrew_runs as runs
import hebrew_results as results
from store import connect
from test_pipeline import Fixture, CITY
from development.municipal_intelligence_refresh.decision_comparison import contract, test_comparison as pair
from development.municipal_intelligence_refresh.decision_hebrew import test_pipeline as fake, test_readings as scripted
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue


def test_scan_detail_matches_the_checked_original_and_rejects_edits(monkeypatch):
    class Scan:
        pages = 1
        info = dict(sha256="source")
        def __init__(self, doc):
            self.full = False
        def render(self, n, box):
            if not box:
                self.full = True
                return b"full"
            return b"detail" if self.full and box == [0, 160, 1000, 304] else b"other"
        def close(self):
            pass

    job = dict(manifest=dict(documents=[dict(doc="a",source=Scan.info)]))
    monkeypatch.setattr(results, "locate", lambda *args: (None, job))
    monkeypatch.setattr(results, "Source", Scan)
    q = dict(id="job", doc="a", page="1", box="0,160,1000,304", view=runs.evidence.digest(b"detail"))
    assert results.original(None, q) == (b"detail", "image/jpeg")
    for change in (dict(doc="b"), dict(page="2"), dict(view="stale"),
                   dict(box="0,160,999,304"), dict(box="0,15,1001,300"), dict(box="1,1,1,1")):
        with pytest.raises(ValueError):
            results.original(None, dict(q, **change))


def test_scan_history_hides_queries_and_only_lists_enlargements():
    view = dict(page=1, box=[0,150,1000,300], sha256="digest")
    search = dict(term="private", matches=2, requested=True, originals={
        "p1.zoom2":view, "p1.image":dict(page=1,box=[],sha256="full")})
    pages = [dict(page=i, via=name, lines=0 if name=="unavailable" else 1) for i,name in
             enumerate(("collection","desk","catalogue","local","unavailable"),1)]
    visible = results.scan_details(dict(scan_search=dict(pages=pages,searches=[search,search])))
    assert visible["usage"] == dict(reused=3,processed=1,unavailable=1,incremental_api_cost=0)
    assert visible["views"] == {"p1.zoom2":view}
    assert visible["requested"] == 2 and "private" not in json.dumps(visible)


def test_grouped_history_binds_only_known_members_without_mutating_saved_rows():
    def rows(*positions):
        return [dict(position=i, value=dict(subject=str(i))) for i in positions]

    members = dict(initial=rows(3, 4), independent=rows(2, 7))
    old = dict(initial=members["initial"][0], independent=members["independent"][0],
               members=members, adjudication=dict(a=[3, 4], b=[7, 2], choose="b"))
    history = {"agenda:3": old, "agenda:4": old}
    before = json.dumps(history)
    result = results.display_review(history)
    assert result["agenda:3"]["independent"]["position"] == 7
    assert result["agenda:4"]["independent"]["position"] == 2
    assert result["agenda:4"]["initial"] is None
    assert result["agenda:4"]["members"] == members
    assert json.dumps(history) == before
    old["adjudication"]["choose"] = "a"
    assert results.display_review(history)["agenda:4"]["initial"]["position"] == 4
    old["adjudication"]["choose"] = "unresolved"
    unknown = results.display_review(history)["agenda:4"]
    assert unknown["initial"] is unknown["independent"] is None
    assert unknown["members"] == members
    # A one-to-many ruling allocates new output slots after the initial one.
    members["initial"] = rows(3)
    old["adjudication"] = dict(a=[3], b=[7, 2], choose="b")
    expanded = results.display_review({"agenda:10": old, "agenda:3": old})
    assert expanded["agenda:10"]["independent"]["position"] == 2
    assert expanded["agenda:10"]["initial"] is None
    # Reader B can also supply a whole group absent from reader A.
    members["initial"] = []
    old["adjudication"]["a"] = []
    extra = results.display_review({"agenda:10": old, "agenda:9": old})
    assert [extra[k]["independent"]["position"] for k in ("agenda:9", "agenda:10")] == [7, 2]


@pytest.fixture
def setup(tmp_path, catalogue, monkeypatch):
    def source(doc):
        return runs.evidence.Source(doc, *catalogue)

    def unexpected(*a, **kw):
        pytest.fail("Provider access was not expected")

    monkeypatch.setattr(runs, "Source", source)
    monkeypatch.setattr(runs, "WorkerSource", source)
    monkeypatch.setattr(results, "Source", source)
    monkeypatch.setattr(runs.models, "api_request", unexpected)
    monkeypatch.setattr(runs.models, "codex_models", unexpected)
    monkeypatch.setattr(runs.models.codex_plan, "session", unexpected)
    monkeypatch.setattr(runs.ProjectAPI, "call", unexpected)
    with connect(tmp_path / "work") as db:
        f = Fixture(tmp_path, db)
        f.add("a", path=catalogue[1] / "synthetic.pdf", count=3)
        f.sync()
        manager = runs.Manager(f.work)
        spec = dict(mode="hebrew_api", budget=2_000_000, service="responses", cities=[CITY],
                    format="all", maxPages=3, limit=1, start=None, end=None, undated=True, band="all",
                    topics="", exclude="")
        body = dict(spec=spec, confirmed=True, authorizeModels=True, authorizeAPI=True,
                    key="sk-only-in-memory-synthetic")
        yield db, manager, body
        if manager.worker:
            manager.worker.join(3)


def preview(db, body):
    _, p = runs.scope(db, body["spec"])
    body["fingerprint"] = p["fingerprint"]
    return p


def finished(manager, key):
    manager.worker.join(5)
    assert not manager.worker.is_alive()
    return results.details(manager, key)


def mock_api(monkeypatch, api):
    monkeypatch.setattr(runs.models, "api_request", lambda key: {"data": [{"id": runs.MODEL}]})
    monkeypatch.setattr(runs, "ProjectAPI", lambda key: api)


def test_preview_authorization_and_stale_scope(setup):
    db, m, body = setup
    p = preview(db, body)
    assert p["total"] == 1 and p["pages"] == 3 and p["estimateNano"] == 540_000_000
    for field in ("authorizeModels", "authorizeAPI", "confirmed"):
        with pytest.raises(ValueError, match="Confirm"):
            m.start(db, dict(body, **{field: False}))
    body["spec"]["maxPages"] = 1
    with pytest.raises(ValueError, match="Preview"):
        m.start(db, body)
    assert "page limit" in preview(db, body)["excluded"][0]["reason"]
    body["spec"].update(maxPages=3, budget=100000)
    preview(db, body)
    with pytest.raises(ValueError, match="Insufficient"):
        m.start(db, body)
    assert not m.jobs


def test_api_only_pause_recovery_no_duplicate(setup, monkeypatch):
    db, m, body = setup
    started, release = threading.Event(), threading.Event()
    api = fake.script()
    original = api.call

    def request(path, key, data):
        if path == "" and not api.creates:
            started.set()
            assert release.wait(5)
        return original(path, key, data)

    api.call = request
    mock_api(monkeypatch, api)
    preview(db, body)
    key = m.start(db, body)["batch"]
    assert started.wait(3)
    live = results.details(m, key)
    assert live["costs"]["api"]["reserved"] > 0
    m.control(dict(id=key, action="pause"))
    release.set()
    paused = finished(m, key)
    assert paused["state"] == "paused" and not paused["documents"][0]["arms"]["api"]["initial"]
    assert paused["documents"][0]["arms"]["api"]["final"]["stages"]["initial"]["complete"]
    m.update(m.jobs[key], state="running")
    recovered = runs.Manager(m.home.parent)
    recovered.recover()
    assert recovered.jobs[key]["state"] == "paused"
    with pytest.raises(ValueError, match="Confirm"):
        recovered.control(dict(id=key, action="resume"))
    recovered.control(dict(body, id=key, action="resume"))
    data = finished(recovered, key)
    assert data["state"] == "finished", data["note"]
    assert len(api.creates) == len(api.counts) == 3
    assert data["counts"] == {"api": 2}
    scope, = data["documents"][0]["arms"]["api"]["final"]["source_coverage"]
    assert scope["status"]=="complete" and scope["proof"] and scope["reason"]
    assert set(scope)=={"status","reason","proof","questions"}
    assert data["costs"]["api"]["receipts"] == 3 * runs.responses.receipt(fake.usage())["cost"]
    assert "1,200" in json.dumps(data)
    assert [x["stage"] for x in data["activity"] if x.get("stage")][-4:] == [
        "Independent review","Resolving findings","Saving results","Completed"]
    assert body["key"] not in json.dumps(data)
    assert db.execute("select count(*) from records").fetchone()[0] == 0
    assert db.execute("select count(*) from batches").fetchone()[0] == 0
    with pytest.raises(ValueError, match="already exists"):
        recovered.start(db, body)


@pytest.mark.parametrize("phase,code", [("count", 503), ("create", 429), ("create", 403)])
def test_pause_during_retry_and_restart(setup, monkeypatch, phase, code):
    from contextlib import closing
    from datetime import date
    from unittest.mock import Mock
    import automation

    db, manager, body = setup
    waiting, release = threading.Event(), threading.Event()
    provider = fake.script()
    refused = []

    def connect(*args, **kwargs):
        conn = Mock()

        def reply():
            _, url = conn.request.call_args.args
            params = conn.request.call_args.kwargs
            path = url.removeprefix("/v1/responses")
            key = params["headers"]["X-Client-Request-Id"]
            if not refused and phase == ("count" if path else "create"):
                refused.append(key)
                status, trace, raw = code, "refused", b"{}"
            else:
                status, trace, raw = provider.call(path, key, json.loads(params["body"]))
            response = Mock(status=status)
            response.getheader.side_effect = {"x-request-id": trace}.get
            response.read.return_value = raw
            return response

        conn.getresponse.side_effect = reply
        return conn

    def backoff(seconds):
        waiting.set()
        assert release.wait(5)

    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setattr(runs.responses, "HTTPSConnection", connect)
    monkeypatch.setattr(runs.responses.api_retry.time, "sleep", backoff)
    mock_api(monkeypatch, runs.responses.API())
    preview(db, body)
    key = manager.start(db, body)["batch"]
    assert waiting.wait(5)
    manager.control(dict(id=key, action="pause"))
    release.set()
    paused = finished(manager, key)
    assert paused["state"] == "paused" and paused["costs"]["api"]["reserved"] == 0
    assert not provider.creates
    with closing(runs.read_db(manager.home / key / "api/ledger.sqlite3")) as ledger:
        event = ledger.execute("select * from events where kind=?", (phase + "_paused",)).fetchone()
        assert event["http"] == code and event["request_id"] == "refused"
        assert json.loads(event["raw"]) == {"next_attempt": 1}
    recovered = runs.Manager(manager.home.parent)
    recovered.recover()
    recovered.control(dict(body, id=key, action="resume"))
    result = finished(recovered, key)
    assert result["state"] == "finished", result["note"]
    assert len(provider.creates) == len(provider.counts) == 3
    if phase == "create":
        assert refused == [provider.creates[0]["metadata"]["decision_request"]]
    recovered.jobs[key]["automatic"] = True
    assert automation.spending(recovered, date.today()) == (result["costs"]["api"]["receipts"], 0)


def test_unreconciled_failure_blocks_resume(setup, monkeypatch):
    db, m, body = setup
    mock_api(monkeypatch, fake.script(lose=2))
    preview(db, body)
    key = m.start(db, body)["batch"]
    result = finished(m, key)
    assert result["state"] == "failed" and result["costs"]["api"]["reserved"] > 0
    assert result["documents"][0]["status"] == "failed"
    m.update(m.jobs[key], state="running")
    recovered = runs.Manager(m.home.parent)
    recovered.recover()
    assert recovered.jobs[key]["state"] == "failed"
    with pytest.raises(ValueError):
        recovered.control(dict(body, action="resume", id=key))


@pytest.mark.parametrize("mode,api_first", [("hebrew_pair", False), ("hebrew_pair", True), ("hebrew_direct", False)])
def test_signed_modes_and_blinding(mode, api_first, setup, monkeypatch):
    db, m, body = setup
    body["spec"].update(mode=mode)
    if mode == "hebrew_direct":
        body["spec"]["service"] = "codex"
        del body["key"]
    else:
        api = fake.script()
        mock_api(monkeypatch, api)
    if api_first:
        old = preview(db, body)
        body["spec"]["apiFirst"] = True
        with pytest.raises(ValueError, match="Preview"):
            m.start(db, body)
        assert preview(db, body)["apiFirst"] and old["fingerprint"] != body["fingerprint"]
        original = api.call
        def pause_once(path, key, data):
            if path == "" and not api.creates:
                assert calls == [pair.A.REFERENCE] * 2
                m.pause_all()
            return original(path, key, data)
        api.call = pause_once
    stops = dict(direct=35, evaluation=75)
    monkeypatch.setattr(runs.plan, "CREDIT_STOPS", stops)
    assert preview(db, body)["creditStops"] == stops
    monkeypatch.setattr(runs.models, "codex_models", lambda: {})
    with pytest.raises(ValueError, match="Sign in"):
        m.start(db, body)
    monkeypatch.setattr(runs.models, "codex_models", lambda: {runs.MODEL: {"efforts": ["low"]}})
    calls = []
    readings = iter(scripted.scenario(dispute=True))
    candidate = [scripted.F.READING, scripted.F.JUDGMENT]

    def actor(src, rules, packet, schema, log, remaining):
        count = sum(s in candidate for s in calls)
        if schema in candidate:
            assert remaining == stops["direct"] - count
        else:
            assert remaining == stops["evaluation"] - (len(calls) - count)
        calls.append(schema)
        if schema in candidate:
            assert ("proposals" in scripted.packet(packet)) == (count == 2)
            if mode == "hebrew_pair":
                assert len(api.creates) == (3 if api_first else 0)
            return dict(thread=str(count+1), turn="1", answer=scripted.wire(next(readings)),
                        usage=dict(estimated_credits=1,standard_nanousd=200),evidence={})
        elif schema == pair.A.REFERENCE:
            assert set(packet) == {"source"}
            answer = pair.reference()
            for it in answer["actions"]:
                it["day"] = None
        else:
            assert schema == pair.A.JUDGMENTS
            current = results.details(m, next(iter(m.jobs)))
            assert current["documents"][0]["blind"] and not current["documents"][0]["arms"]
            assert "private" not in json.dumps(current)
            answer = {k: pair.good(v) for k, v in packet["pair"].items()}
        stage = dict(answer=answer, images=[1,2,3])
        return dict(stage, usage=dict(estimated_credits=1, standard_nanousd=200), evidence={})
    monkeypatch.setattr(runs, "signed_in", actor)
    key = m.start(db, body)["batch"]
    if api_first:
        assert finished(m, key)["state"] == "paused"
        assert len(api.creates) == 1
        monkeypatch.setattr(runs.plan, "CREDIT_STOPS", dict(direct=180, evaluation=600))
        m = runs.Manager(m.home.parent)
        m.recover()
        saved = m.jobs[key]["manifest"]["spec"]
        assert saved["apiFirst"]
        saved["apiFirst"] = False
        with pytest.raises(ValueError, match="binding"):
            m.control(dict(body, id=key, action="resume"))
        saved["apiFirst"] = True
        m.control(dict(body, id=key, action="resume", spec={}))
    data = finished(m, key)
    assert data["state"] == "finished", data["note"]
    assert data["counts"]["direct"] == 2
    doc = data["documents"][0]
    if mode == "hebrew_pair":
        assert doc["scores"]["api"]["final"]["counts"]["usable"] == 2
        assert len(calls) == 9 and data["costs"]["evaluation"]["credits"] == 6
    else:
        assert list(doc["arms"]) == ["direct"] and len(calls) == 3
        load = results.load
        def annotated(path):
            raw = load(path)
            return dict(raw, internal="private marker") if path.name == "direct.json" else raw
        monkeypatch.setattr(results, "load", annotated)
        reopened = results.details(m, key)["documents"][0]["arms"]["direct"]
        assert set(reopened) == {"initial", "final"} and reopened == doc["arms"]["direct"]


def test_stop_at_request_boundary(setup, monkeypatch):
    db, m, body = setup
    api = fake.script()
    original = api.call
    def stop(path, key, data):
        if path == "":
            m.control(dict(id=next(iter(m.jobs)), action="stop", confirmed=True))
        return original(path, key, data)
    api.call = stop
    mock_api(monkeypatch, api)
    preview(db, body)
    key = m.start(db, body)["batch"]
    assert finished(m, key)["state"] == "stopped"
    assert len(api.creates) == 1
    with pytest.raises(ValueError):
        m.control(dict(body, id=key, action="resume"))


@pytest.mark.skipif(not (results.RUN / "unresolved.json").is_file(), reason="Local pilot unavailable")
def test_pilot_is_read_only_and_unresolved_scores_absent():
    data = results.details(None, "pilot")
    assert [d["status"] for d in data["documents"]] == ["scored", "excluded"] + ["unrun"]*4
    assert data["costs"]["api"]["receipts"] == 361991800
    assert data["costs"]["direct"]["credits"] == pytest.approx(23.225635)
    one,two = data["documents"][:2]
    assert len(one["arms"]) == 2 and all(not a["final"]["records"] for a in one["arms"].values())
    assert two["scores"] is None and len(two["issues"]) == 3
    assert "private" not in json.dumps(data) and '"X":' not in json.dumps(data)
    with pytest.raises(ValueError):
        results.original(None,dict(id="pilot",doc="../api",page=1))
    with pytest.raises(ValueError):
        results.original(None,dict(id="pilot",doc=one["doc"],page=2))


@pytest.mark.skipif(not (results.RUN / "unresolved.json").is_file(), reason="Local pilot unavailable")
def test_saved_codex_never_executes_current_contract(monkeypatch):
    def changed(*args):
        pytest.fail("Historical retrieval must not execute the current workflow")
    results.saved_direct.cache_clear()
    monkeypatch.setattr(runs.direct, "baseline", changed)
    monkeypatch.setattr(runs.assessment, "neutral", changed)
    cases = results.details(None,"pilot")["documents"][:2]
    assert [len(d["arms"]["direct"]["final"]["records"]) for d in cases] == [0,4]
    assert [len(d["arms"]["api"]["final"]["records"]) for d in cases] == [0,2]
    results.saved_direct.cache_clear()
    monkeypatch.setattr(results.archive, "SNAPSHOTS", set())
    assert all("warning" in d and "direct" not in d["arms"]
               for d in results.details(None,"pilot")["documents"][:2])
