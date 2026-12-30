"""Exercise the real dispatcher with synthetic documents and provider doubles only."""

import json
from copy import deepcopy

import pymupdf
import pytest

import batches
import decision_models as dm
from store import connect, dump, get, issue
from test_pipeline import AGENDA, CITY, PAGE, READ, Fixture


@pytest.fixture
def desk(tmp_path):
    with connect(tmp_path / "work") as db:
        f = Fixture(tmp_path, db)
        m = batches.Manager(f.work)
        m.catalog = {"fake": {"efforts": ["medium"]}}
        f.manager = m
        yield f


KEY = "sk-" + "a" * 32


def spec(provider="local", **kw):
    result = dict(
        cities=[CITY],
        limit=2,
        maxPages=10,
        band="all",
        format="all",
        start=None,
        end=None,
        undated=True,
        mode="prepare" if provider == "local" else "full",
        topics="",
        exclude="",
        budget=3_000_000,
        service=provider,
    )
    result.update(kw)
    result["roles"] = {
        r: dict(
            model="gpt-5.4-mini"
            if provider == "responses" and r in ("translation", "extraction")
            else "fake",
            effort="medium",
        )
        for r in ("translation", "extraction", "review", "adjudication")
    }
    return result


def preview(f, s):
    return f.manager.post(f.db, "batch-preview", {"spec": s})


def request(f, s):
    return {
        "spec": s,
        "fingerprint": preview(f, s)["fingerprint"],
        "confirmed": True,
        "authorizeModels": True,
        "authorizeAPI": True,
        "key": KEY,
    }


def start(f, s):
    return f.manager.start(f.db, request(f, s))["batch"]


def tick(f):
    step = f.manager.next_step(f.db)
    if step:
        f.manager.perform(f.db, step)
    return step


def summary(f):
    return batches.snapshot(f.db)["batches"][0]


def another(f, text="Second test"):
    pdf = f.pdf.parent / "second.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((40, 40), text)
        doc.save(pdf)
    f.add("b", path=pdf)
    f.sync()


def answer(value, images=True):
    return dump(
        dict(
            inspected=True,
            data=value,
            page_checks=[dict(page=1, observation="Complete page")] if images else [],
        )
    )


def test_full_cycle_mocked_providers(desk):
    f = desk
    seen = []

    def invoke(role, key, data, usage):
        rules, raw, images = data
        packet = json.loads(raw)
        step = packet["task"]
        seen.append(step)
        assert "token" not in raw and str(f.work) not in raw and str(f.pdf) not in raw
        if role["provider"] == "responses":
            assert key == KEY and step in ("read", "extract")
        else:
            assert key is None
        if step.startswith("check"):
            assert "disagreements" not in packet
        if step == "extract":
            assert not images and "municipality" not in packet and "original" not in packet
        else:
            assert len(images) == 1
        usage(200, 60, {"id": "test"})
        if step == "read":
            return answer(READ)
        if step == "check_read":
            other = deepcopy(READ)
            other["pages"][0]["english"] += " Check"
            return answer(other)
        if step == "resolve_read":
            assert set(packet["disagreements"]) == {"1"}
            return answer(
                {"resolutions": {"1": {"choose": "first", "reason": "p1", "uncertainty": ""}}}
            )
        if step == "extract":
            return answer(AGENDA, False)
        if step == "check_extract":
            other = deepcopy(AGENDA)
            other["items"][0]["title"] = "Other"
            return answer(other)
        assert step == "resolve_extract"
        return answer({"resolutions": {"1": {"choose": "first", "reason": "p1", "uncertainty": ""}}})

    f.manager.invoke = invoke
    bid = start(f, spec("responses"))
    assert not f.claim()["task"]
    for _ in range(7):
        assert f.count("records") == 0
        assert tick(f)
    assert seen == ["read", "check_read", "resolve_read", "extract", "check_extract", "resolve_extract"]
    assert get(f.db, "a")["stage"] == "done" and f.count("records") == 1
    b = summary(f)
    assert b["used"] == 2 * dm.price("gpt-5.4-mini", 200, 60) and b["reserved"] == 0 and b["calls"] == 6
    assert (
        b["input"] == 1200
        and b["output"] == 360
        and b["runs"][0]["outcomes"] == 1
        and not f.manager.keys
    )
    assert batches.source_text(f.db, f.key, 1, f.work)["english"] == READ["pages"][0]["english"]
    assert len(batches.details(f.db, dict(batch=bid, tab="activity"))["rows"]) == 7
    doc = batches.details(f.db, dict(batch=bid))["rows"][0]
    passes = batches.readings(f.db, doc["id"], f.work)
    assert doc["passes"] and doc["prepared"]
    assert batches.details(f.db, dict(batch=bid, filter="outcomes", search=doc["doc"]))["total"] == 1
    assert not batches.details(f.db, dict(batch=bid, filter="failed"))["total"]
    assert [p["stage"] for p in passes["rows"]] == seen and "token" not in dump(passes)
    assert passes["rows"][0]["data"] == READ and passes["rows"][1]["data"] != READ
    for t in ("batches", "batch_runs", "batch_steps", "jobs"):
        assert KEY not in str(list(map(tuple, f.db.execute("select * from " + t))))
    assert not tick(f)


def test_preview_filters_and_changed_membership(desk):
    f = desk
    s = spec()
    assert not preview(f, spec(undated=False))["total"]
    assert preview(f, spec(topics="title"))["total"] == 1
    assert not preview(f, spec(exclude="title"))["total"]
    assert not preview(f, spec(format="image"))["total"]
    assert not f.count("jobs") and not f.count("batch_runs")
    body = request(f, s)
    with f.db:
        issue(f.db, f.key, "Note", "Check table", block=True)
    with pytest.raises(ValueError, match="changed"):
        f.manager.start(f.db, body)
    assert not f.count("batches")


def test_pause_stop_and_persistence(desk):
    f = desk
    another(f)
    b = start(f, spec())
    assert preview(f, spec())["cities"][0]["busy"]
    step = f.manager.next_step(f.db)
    f.manager.control(f.db, dict(action="pause_all"))
    assert summary(f)["runs"][0]["state"] == "pausing"
    f.manager.perform(f.db, step)
    assert summary(f)["runs"][0]["state"] == "paused" and not tick(f)
    f.manager.control(f.db, dict(action="resume", batch=b))
    with pytest.raises(ValueError):
        f.manager.control(f.db, dict(action="stop", batch=b))
    f.manager.control(f.db, dict(action="stop", batch=b, confirmed=True))
    r = summary(f)["runs"][0]
    assert (r["state"], r["done"], r["stopped"]) == ("stopped", 1, 1)
    assert preview(f, spec())["total"] == 1


def test_restart_recovers_pending_without_replay(desk):
    f = desk
    b = start(f, spec())
    assert f.manager.next_step(f.db)
    new = batches.Manager(f.work)
    new.recover(f.db)
    assert summary(f)["runs"][0]["state"] == "paused" and not new.next_step(f.db)
    new.control(f.db, dict(action="resume", batch=b))
    new.perform(f.db, new.next_step(f.db))
    assert summary(f)["runs"][0]["done"] == 1
    assert [x["state"] for x in batches.details(f.db, dict(batch=b, tab="activity"))["rows"]] == [
        "done",
        "interrupted",
    ]


def test_restart_after_committed_step(desk):
    f = desk
    start(f, spec())
    step = f.manager.next_step(f.db)
    batches.pipeline.prepare(f.db, "a", f.work, run_id=step["file"]["run"])
    f.manager.recover(f.db)
    assert summary(f)["runs"][0]["state"] == "finished"
    assert not tick(f)


def test_api_authorization_budget_and_resume(desk):
    f = desk
    another(f)
    s = spec("responses", mode="draft", budget=dm.reserve("gpt-5.4-mini"))
    body = request(f, s)
    for k in ("confirmed", "authorizeModels", "authorizeAPI", "key"):
        with pytest.raises(ValueError):
            f.manager.start(f.db, {**body, k: False})
    b = start(f, s)

    def invoke(role, key, data, usage):
        usage(1500, 300, {"id": "ok"})
        return answer(READ)

    f.manager.invoke = invoke
    for _ in range(3):
        assert tick(f)
    assert not tick(f) and summary(f)["runs"][0]["state"] == "paused"
    assert summary(f)["runs"][0]["nextReserve"] == dm.reserve("gpt-5.4-mini")
    with pytest.raises(ValueError, match=r"limit of at least \$0\.26"):
        f.manager.control(f.db, dict(action="resume", batch=b))
    assert not tick(f) and f.count("jobs") == 1
    f.manager.control(f.db, dict(action="budget", batch=b, budget=2 * s["budget"]))
    f.manager.control(f.db, dict(action="resume", batch=b))
    assert tick(f) and not tick(f)
    assert summary(f)["runs"][0]["done"] == 2 and f.count("records") == 0
    assert f.count("jobs") == 2 and not f.manager.keys


def test_invalid_reply_is_preserved_and_model_failure_pauses(desk):
    f = desk
    another(f)
    f.manager.invoke = lambda *a: "invalid"
    b = start(f, spec("responses", mode="draft"))
    tick(f)
    tick(f)
    r = summary(f)
    assert r["runs"][0]["state"] == "paused" and r["reserved"] > 0 and r["runs"][0]["failed"] == 1
    assert not tick(f) and f.count("records") == 0
    assert next((f.work / "packets").glob("*/provider.txt")).read_text() == "invalid"
    file = batches.details(f.db, dict(batch=b))["rows"][0]
    assert batches.readings(f.db, file["id"], f.work)["rows"][0]["unaccepted"] == "invalid"
    assert batches.details(f.db, dict(batch=b, tab="activity"))["rows"][0]["state"] == "failed"


def test_claim_blocking_and_role_whitelist(desk):
    f = desk
    job = f.claim()
    assert not preview(f, spec("codex"))["total"]
    batches.pipeline.release(f.db, job["token"], "Test finished")
    s = spec("responses")
    s["roles"]["review"] = {"model": "gpt-5.4-mini", "effort": "medium", "provider": "responses"}
    with pytest.raises(ValueError, match="Codex"):
        preview(f, s)
    with pytest.raises(ValueError):
        preview(f, spec("local", cities=["ramla"]))
    with pytest.raises(ValueError):
        preview(f, spec("local", mode="full"))


def test_strict_model_response():
    with pytest.raises(ValueError, match="observation"):
        dm.parse_answer(answer(READ, False), "bound", 1)
    with pytest.raises(ValueError, match="Duplicate"):
        dm.parse_answer('{"data":{}, "data":{}}', "bound", 1)
    assert json.loads(dm.parse_answer(answer(READ), "bound", 1))["token"] == "bound"


def test_limited_responses_request(desk, monkeypatch):
    sent = []

    def call(key, raw):
        sent.append(json.loads(raw))
        return dict(
            status="completed",
            model="gpt-5.4-mini",
            usage=dict(input_tokens=7, output_tokens=5),
            output=[dict(type="message", content=[dict(type="output_text", text=answer(READ))])],
        )

    monkeypatch.setattr(dm, "api_request", call)
    used = []
    page = desk.work / "page.png"
    page.write_bytes(b"test")
    packet = dump({"reply": {"data": {"kind": "..."}}})
    dm.from_api("gpt-5.4-mini", "high", KEY, ("rules", packet, [page]), lambda *x: used.append(x))
    assert sent[0]["text"]["format"] == dm.translation_format(True)
    dm.from_api("gpt-5.4-mini", "low", KEY, ("rules", "data", []), lambda *x: used.append(x))
    assert "JSON" in sent[1]["input"][0]["content"][0]["text"]
    assert sent[1]["text"]["format"] == dm.extraction_format()
    assert used[0][:2] == (7, 5)
    assert (
        sent[0]["store"] is False and sent[0]["reasoning"]["effort"] == "high" and KEY not in dump(sent)
    )
    assert sent[0]["input"][0]["content"][-1]["type"] == "input_image"


def test_worker_slots_and_one_city_control(desk):
    f = desk
    from contextlib import closing
    from sqlite3 import connect as sqlite_connect

    with closing(sqlite_connect(f.base)) as h, h:
        h.execute("insert into cities values('another','Another')")
    f.add("another-doc", "Another")
    f.sync()
    s = spec(cities=[CITY, "another"])
    f.manager.control(f.db, dict(action="workers", workers=1))
    bid = start(f, s)
    first = f.manager.next_step(f.db)
    assert first and not f.manager.next_step(f.db)
    second = next(r["id"] for r in summary(f)["runs"] if r["id"] != first["file"]["run"])
    f.manager.control(f.db, dict(action="pause", batch=bid, run=second))
    f.manager.control(f.db, dict(action="workers", workers=2))
    assert not f.manager.next_step(f.db)
    f.manager.control(f.db, dict(action="resume", batch=bid, run=second))
    other = f.manager.next_step(f.db)
    assert other["file"]["run"] == second and not f.manager.next_step(f.db)
    f.manager.perform(f.db, first)
    f.manager.perform(f.db, other)
    assert all(r["state"] == "finished" for r in summary(f)["runs"])


def test_codex_turn_transport_with_fake_stdio(desk, monkeypatch):
    from contextlib import contextmanager

    class Client:
        def __init__(self):
            self.pending = [
                {
                    "method": "thread/tokenUsage/updated",
                    "params": {
                        "threadId": "one",
                        "turnId": "t",
                        "tokenUsage": {"total": {"inputTokens": 60, "outputTokens": 20}},
                    },
                },
                {
                    "method": "item/completed",
                    "params": {
                        "threadId": "one",
                        "turnId": "t",
                        "item": {"type": "agentMessage", "text": answer(READ)},
                    },
                },
                {
                    "method": "turn/completed",
                    "params": {"threadId": "one", "turn": {"id": "t", "status": "completed"}},
                },
            ]

        def call(self, name, body):
            if name == "account/read":
                return {"account": {"type": "chatgpt"}}
            if name == "thread/start":
                assert body["model"] == "fake" and body["ephemeral"] and body["sandbox"] == "read-only"
                return {"thread": {"id": "one"}, "model": "fake"}
            assert name == "turn/start" and body["effort"] == "medium"
            assert body["input"][-1]["type"] == "localImage"
            assert body["outputSchema"] == dm.translation_format(True)["schema"]
            return {"turn": {"id": "t"}}

    @contextmanager
    def session(check):
        yield Client(), str(desk.work)

    monkeypatch.setattr(dm.codex_plan, "session", session)
    receipts = []
    packet = dump(dict(task="check_read", reply={"data": {"kind": "..."}}))
    result = dm.from_codex(
        "fake", "medium", ("rules", packet, [desk.pdf]), lambda *x: receipts.append(x)
    )
    assert result == answer(READ) and receipts[0][:2] == (60, 20)


def test_restart_after_unconfirmed_provider_keeps_reservation(desk):
    f = desk
    another(f)
    bid = start(f, spec("responses", mode="draft"))
    tick(f)
    step = f.manager.next_step(f.db)
    assert step["role"]["provider"] == "responses"
    new = batches.Manager(f.work)
    new.recover(f.db)
    assert summary(f)["reserved"] > 0 and summary(f)["runs"][0]["attention"] == 1
    assert not new.next_step(f.db)
    with pytest.raises(ValueError, match="key"):
        new.control(f.db, dict(action="resume", batch=bid))
    new.control(f.db, dict(action="resume", batch=bid, key=KEY, authorizeAPI=True))
    assert new.next_step(f.db)["file"]["id"] != step["file"]["id"]


def test_no_repeated_oversized_source(desk, monkeypatch):
    f = desk
    another(f)
    monkeypatch.setattr(dm, "MAX_BYTES", 1)
    s = spec("codex", limit=1)
    start(f, s)
    tick(f)
    tick(f)
    assert summary(f)["calls"] == 0 and not f.count("jobs")
    remaining = preview(f, s)
    assert remaining["total"] == 1 and remaining["supervised"] == 1
    assert remaining["cities"][0]["sample"][0]["doc"] == "b"


def test_multi_year_and_manual_preview(desk):
    f = desk
    with f.db:
        f.db.execute("update aliases set details=?", (dump({"catalog_date": [2023, 2024]}),))
        f.db.execute("update docs set format='docx'")
    assert preview(f, spec(start=2024, end=2025, undated=False))["total"] == 1
    assert not preview(f, spec(start=2025, undated=True))["total"]
    p = preview(f, spec("codex", mode="draft"))
    assert p["supervised"] == 1 and not p["total"]


def test_archive_precedence_family_and_exact_source(desk):
    import sqlite3
    from contextlib import closing

    from store import sync

    f = desk
    ledger = f.base.parent / "collection.sqlite3"
    with closing(sqlite3.connect(f.src)) as corpus, corpus:
        meta = {
            "verified_document_type": {"role": "verified role"},
            "original_document_role": "original role",
            "document_type": "generic role",
            "source_topics": ["education"],
            "catalog_year_strings": ["2026"],
        }
        corpus.execute("update documents set metadata_json=? where id='a'", (dump(meta),))
        sha = corpus.execute("select sha256 from documents where id='a'").fetchone()[0]
    with closing(sqlite3.connect(ledger)) as c, c:
        c.execute("create table items(stage,city,doc,sha,hints)")
        c.executemany(
            "insert into items values(?,?,?,?,?)",
            [
                ("stored", "Example", "a", sha, '["finance"]'),
                ("stored", "Another", "a", sha, '["audit"]'),
                ("stored", "Example", "a", "other", '["planning"]'),
                ("downloaded", "Example", "a", sha, '["protocols"]'),
            ],
        )
    sync(f.db, f.src, f.base, collection=ledger)
    import server

    assert server.detail(f.db, "a")["archiveRole"] == "verified role"
    assert "roles" not in batches.archive_options(f.db)
    assert batches.archive_options(f.db)["assigned"] == 0
    assert not preview(f, spec(gap="budget_book"))["total"]
    assert (
        preview(
            f,
            spec(
                archiveRole="verified role",
                family="finance",
                topics="education",
                start=2026,
                undated=False,
            ),
        )["total"]
        == 1
    )
    for role in ["original role", "generic role", "__missing__"]:
        assert not preview(f, spec(archiveRole=role))["total"]
    for family in ["audit", "planning", "protocols", "other"]:
        assert not preview(f, spec(family=family))["total"]
    with closing(sqlite3.connect(f.src)) as c, c:
        meta.pop("verified_document_type")
        c.execute("update documents set metadata_json=? where id='a'", (dump(meta),))
    f.sync()
    assert preview(f, spec(archiveRole="original role"))["total"] == 1
    assert not preview(f, spec(family="other"))[
        "total"
    ]  # No link is different from an empty hint list.


def test_sealed_files_stay_closed(desk):
    import sqlite3
    from contextlib import closing

    import server

    f = desk
    with closing(sqlite3.connect(f.src)) as c, c:
        c.execute("alter table documents add column retrieval_status")
        c.execute("update documents set retrieval_status='sealed_not_opened' where id='a'")
    with pytest.raises(ValueError, match="sealed"):
        batches.pipeline.current(f.db, get(f.db, "a"))
    f.sync()
    assert not preview(f, spec(maxPages=0))["total"]
    assert not f.claim()["task"]
    assert not server.detail(f.db, f.key)["can_prepare"]
    with pytest.raises(ValueError, match="Sealed"):
        server.preview(f.db, {"key": f.key, "page": 1})


def test_decisions_visible_before_next_document_finishes(desk):
    f = desk
    another(f, PAGE.replace("2025-01-01", "2026-01-01"))

    def respond(role, key, data, usage):
        step = json.loads(data[1])["task"]
        # Same meeting number in two different years, so no edition comparison.
        day = "2026-01-01" if visible() else "2025-01-01"
        if step.endswith("read"):
            return answer(READ).replace("2025-01-01", day)
        return answer(AGENDA, step != "extract").replace("2025-01-01", day)

    f.manager.invoke = respond
    bid = start(f, spec("codex"))

    def visible():
        return batches.details(f.db, dict(batch=bid, tab="decisions"))["rows"]

    for n in range(2):
        for _ in range(5):
            assert len(visible()) == n
            assert tick(f)
        assert summary(f)["runs"][0]["state"] == ("queued" if n == 0 else "finished")
        assert len(visible()) == n + 1
        assert visible()[0]["body"] == AGENDA["items"][0]["summary"]
    assert [r["doc"] for r in visible()] == ["b", "a"]
    assert batches.details(f.db, dict(batch=bid, tab="decisions", search="0410"))["total"] == 2


def test_date_hold_allows_next_source_in_batch(desk):
    another(desk, PAGE.replace("007", "008"))
    tasks = []

    def respond(role, key, data, usage):
        task = json.loads(data[1])["task"]
        tasks.append(task)
        if len(tasks) <= 2:
            return answer(dict(READ, pages=[dict(READ["pages"][0], source_date=None)]))
        value = READ if task.endswith("read") else AGENDA
        return answer(value, task != "extract").replace("007", "008")

    desk.manager.invoke = respond
    bid = start(desk, spec("codex"))
    for _ in range(8):
        assert tick(desk)
    assert not tick(desk)
    assert tasks == ["read", "check_read", "read", "check_read", "extract", "check_extract"]
    assert get(desk.db, "a")["stage"] == "hold" and get(desk.db, "b")["stage"] == "done"
    run = summary(desk)["runs"][0]
    assert run["state"] == "review" and run["attention"] == run["outcomes"] == 1
    assert batches.details(desk.db, dict(batch=bid, tab="decisions"))["rows"][0]["doc"] == "b"


def collection_meta(digest, targets, corrected=False):
    fields = {kind: {"date_field": kind + "_date", "evidence": "page 3"} for kind in targets}
    dates = {kind + "_date": when for kind, when in targets.items()}
    winner = dict(
        decision="retain", municipality="Example", sha256=digest, coverage=fields, dates=dates
    )
    judgments = dict(
        initial={"body": deepcopy(winner)},
        independent={"body": dict(winner, source_only=True)},
        proof={"body": {"accept": True}},
    )
    if corrected:
        judgments["initial"]["body"]["coverage"] = {}
        judgments["adjudicate"] = {"body": {"choose": "independent"}}
    return dict(
        catalog_year_strings=["2024"],
        verified_source_dates=dates,
        verified_coverage=fields,
        collection_review=dict(
            city="Example",
            original_sha256=digest,
            judgments=judgments,
            validation="corrected" if corrected else "confirmed",
            selection="independent" if corrected else "initial",
        ),
    )


def resync_meta(f, meta):
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(f.src)) as db, db:
        db.execute("update documents set metadata_json=? where id='a'", (dump(meta),))
    f.sync()


def test_collection_target_contract(desk):
    import ast

    import server
    from store import ROOT

    # Read the actual classifier contract without importing collection services.
    tree = ast.parse((ROOT / "municipal_data/collection/review.py").read_text())
    keys = next(
        ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "COVERAGE"
    )
    assert batches.TARGETS.keys() == keys.keys()
    f = desk
    for kind in keys:
        resync_meta(f, collection_meta(get(f.db, "a")["sha"], {kind: "2025"}))
        assert preview(f, spec(gap=kind))["total"] == 1
        assert server.listing(f.db, {"gap": kind})["total"] == 1
        assert server.detail(f.db, "a")["coverage"][0]["kind"] == kind
        assert sum(batches.archive_options(f.db)["counts"].values()) == 1
    with pytest.raises(ValueError, match="Unknown coverage"):
        preview(f, spec(gap="finance"))
    with pytest.raises(ValueError, match="older archive"):
        preview(f, spec(gap="programme", family="finance"))


def test_target_dates_and_changed_coverage(desk):
    import server

    f = desk
    digest = get(f.db, "a")["sha"]
    meta = collection_meta(
        digest,
        dict(
            council="2025-12-08",
            adoption="2026",
            signed_audit="2024",
            planning="2022",
            programme="2023",
        ),
        corrected=True,
    )
    resync_meta(f, meta)
    assert preview(f, spec(start=2024, end=2024))["total"] == 1
    assert preview(f, spec(gap="council", start=2025, end=2025))["total"] == 1
    assert not preview(f, spec(gap="council", start=2026))["total"]
    assert not preview(f, spec(gap="adoption", end=2025))["total"]
    assert preview(f, spec(gap="adoption", start=2026))["total"] == 1
    opts = batches.archive_options(f.db)
    assert opts["assigned"] == 1
    assert {k for k, v in opts["counts"].items() if v} == {"council", "adoption", "programme"}
    assert not server.listing(f.db, {"gap": "ministry"})["total"]
    body = request(f, spec(gap="council"))
    resync_meta(f, collection_meta(digest, {}))
    with pytest.raises(ValueError, match="changed"):
        f.manager.start(f.db, body)
    resync_meta(f, meta)
    start(f, spec(gap="council"))
    resync_meta(f, collection_meta(digest, {}))
    tick(f)
    assert get(f.db, "a")["stage"] == "inbox"
    assert f.db.execute("select state from batch_steps").fetchone()[0] == "skipped"


def test_untrusted_descriptions_and_incomplete_coverage(desk):
    f = desk
    meta = collection_meta(get(f.db, "a")["sha"], dict(council="2025"))
    meta["document_type"] = "Council minutes"
    for bad in [
        {"city": "Elsewhere"},
        {"original_sha256": "different"},
        {"validation": "pending"},
        {"selection": "independent"},
        {"judgments": {}},
    ]:
        resync_meta(f, dict(meta, collection_review={**meta["collection_review"], **bad}))
        assert not preview(f, spec(gap="council"))["total"]
        assert preview(f, spec())["total"] == 1
    resync_meta(
        f, dict(meta, verified_coverage={"ministry": {"date_field": "council_date", "evidence": "p.4"}})
    )
    assert not batches.archive_options(f.db)["assigned"]


def test_historical_coverage_bindings(tmp_path):
    import sqlite3
    from contextlib import closing

    from collection_targets import coverage, inventory
    from store import sha

    digest = "1" * 64
    doc = "doc-" + digest[:20]
    matrix = tmp_path / "matrix.tsv"
    matrix.write_text("checked")
    data = tmp_path / "inventory.json"
    data.write_text(
        dump(
            {
                "items": [
                    {
                        "municipality": "Example",
                        "planning_instruction_documents": [dict(document_id=doc, years=[2022, 2025])],
                        "annual_work_programme_documents": [
                            dict(document_id=doc, years=[2023], original_sha256="wrong")
                        ],
                    }
                ]
            }
        )
    )
    proof = tmp_path / "proof.json"
    proof.write_text(
        dump(
            dict(
                matrix_sha256=sha(matrix.read_bytes()),
                planning_and_programme_coverage=str(data),
                planning_and_programme_coverage_sha256=sha(data.read_bytes()),
            )
        )
    )
    (tmp_path / "checkpoint-5-readback.json").write_text(
        dump(
            dict(
                municipality_gap_table=str(matrix),
                municipality_gap_table_sha256=sha(matrix.read_bytes()),
                municipality_gap_table_source_proof=str(proof),
            )
        )
    )
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("create table meta(key,value)")
        db.executemany(
            "insert into meta values(?,?)", [("matrix", dump(str(matrix))), ("checkpoint", "5")]
        )
        index, warning = inventory(db)
        assert not warning
        data.write_text("{}")
        assert inventory(db)[1]

    def read(meta, city="Example", h=digest):
        return coverage(meta, city, doc, h, index, tmp_path)

    assert list(read({})) == ["planning"]
    assert read({})["planning"]["years"] == [2025]
    assert not read({}, city="Another")
    assert not read({}, h="0" * 64)
    assert not read(collection_meta(digest, {}))
    fields = {"held_meeting_date_iso": "2025-12-05"}
    proof.write_text(dump({"items": [dict(source_sha256=digest, hashes_verified=True, fields=fields)]}))
    meta = {
        "independently_verified_held_council_meeting": dict(
            original_sha256=digest,
            fields=fields,
            source={"path": str(proof), "sha256": sha(proof.read_bytes())},
        )
    }
    assert read(meta)["council"]["years"] == [2025]
    fields["held_meeting_date_iso"] = "2026-01-02"
    assert "council" not in read(meta)
    fields["held_meeting_date_iso"] = "2025-12-05"
    proof.write_text("{}")
    assert "council" not in read(meta)


def test_page_attestation_and_provisional_english():
    raw = json.loads(answer(READ))
    data = raw["data"]
    data["pages"][0]["reason"] = ""
    data["page_checks"] = raw.pop("page_checks")
    parsed = json.loads(dm.parse_answer(dump(raw), "bound", 1))
    assert parsed["data"]["pages"][0]["reason"] == parsed["page_checks"][0]["observation"]
    data["pages"][0]["blocked"] = True
    blocked = json.loads(dm.parse_answer(dump(raw), "bound", 1))
    with pytest.raises(ValueError, match="english reason"):
        batches.pipeline.rules.read_check(blocked["data"], [1], True)
    data["kind"] = "uncertain"
    uncertain = json.loads(dm.parse_answer(dump(raw), "bound", 1))["data"]
    assert not uncertain["pages"] and uncertain["provisional_pages"] == data["pages"]
    assert "source" in batches.pipeline.differences(READ, uncertain, "read")


def test_keychain_ref_round_trip_and_reconnect(desk, monkeypatch):
    import server

    ref = "mac-" + "a" * 43

    class Result:
        returncode = 0
        stdout = ('"acct"<blob>="' + ref + '"').encode()

    def metadata(command, **kwargs):
        assert "-w" not in command and "-g" not in command
        return Result()

    monkeypatch.setattr(server.subprocess, "run", metadata)
    link = server.DesktopLink()
    code = link.issue()
    with pytest.raises(ValueError):
        link.redeem("")
    assert link.redeem(code) == {"tabRef": ref}
    with pytest.raises(ValueError):
        link.redeem(code)
    code = link.issue()
    with monkeypatch.context() as patch:
        patch.setattr(server.time, "monotonic", lambda: float("inf"))
        with pytest.raises(ValueError):
            link.redeem(code)

    monkeypatch.setattr(dm.mac_key, "lookup", lambda value: KEY if value == ref else None)
    monkeypatch.setattr(dm, "api_models", lambda key: ["ok"] if key == KEY else [])
    f = desk
    assert f.manager.post(f.db, "batch-models", dict(service="responses", tabRef=ref)) == {
        "models": ["ok"]
    }
    body = request(f, spec("responses"))
    body.pop("key")
    with pytest.raises(ValueError, match="Saved key"):
        f.manager.start(f.db, dict(body, tabRef="missing"))
    with pytest.raises(ValueError, match="Authorize API"):
        f.manager.start(f.db, dict(body, tabRef=ref, authorizeAPI=False))
    bid = f.manager.start(f.db, dict(body, tabRef=ref))["batch"]
    assert f.manager.keys[bid] == KEY
    new = batches.Manager(f.work)
    new.recover(f.db)
    with pytest.raises(ValueError, match="Confirm"):
        new.control(f.db, dict(action="resume", batch=bid, tabRef=ref))
    new.control(f.db, dict(action="resume", batch=bid, tabRef=ref, authorizeAPI=True))
    assert new.keys[bid] == KEY
    assert not any(secret in dump(summary(f)) for secret in (KEY, ref))


def test_api_handles_a_temporary_403_without_changing_the_request(monkeypatch):
    from unittest.mock import Mock
    from types import SimpleNamespace
    conn = Mock()
    conn.getresponse.side_effect = [
        SimpleNamespace(status=403, read=lambda size: b'Forbidden'),
        SimpleNamespace(status=200, read=lambda size: b'{"id":"resp_ok"}'),
    ]
    waits = []
    monkeypatch.setattr(dm, "HTTPSConnection", lambda *a, **kw: conn)
    monkeypatch.setattr(dm.api_retry.time, "sleep", waits.append)
    assert dm.api_request(KEY, b'{}') == {"id": "resp_ok"}
    assert len(waits) == 1 and conn.request.call_count == 2
    assert conn.request.call_args_list[0] == conn.request.call_args_list[1]


def test_rejected_input_preserves_failure_without_false_reservation(desk, monkeypatch):
    class Connection:
        status = 400

        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return self

        def read(self, size):
            return dump(
                {"error": {"type": "invalid_request_error", "param": "input", "message": KEY}}
            ).encode()

        def close(self):
            pass

    monkeypatch.setattr(dm, "HTTPSConnection", Connection)
    start(desk, spec("responses"))
    tick(desk)
    tick(desk)
    result = summary(desk)
    assert result["runs"][0]["state"] == "failed"
    assert "HTTP 400" in result["runs"][0]["note"] and KEY not in dump(result)
    assert not result["reserved"] and not result["used"] and not desk.manager.keys
    assert not desk.db.execute("select 1 from jobs where state='open'").fetchone()


def test_archived_publisher_link_requires_bound_captures(desk, monkeypatch):
    import publisher
    import sqlite3
    from contextlib import closing
    from store import sha

    f = desk
    monkeypatch.setattr(publisher, "ROOT", f.work)
    folder = f.work / "municipal_data"
    folder.mkdir()
    doc = dict(get(f.db, f.key), url="https://city.example/files/a.pdf")
    result = dict(http_status=200, request_url=doc["url"], final_url=doc["url"], sha256=doc["sha"])
    receipt = folder / "capture"
    receipt.write_text(dump({"at": "2026", "result": result}))
    post = dict(
        id=3,
        link="https://city.example/minutes/",
        content={"rendered": '<a href="/files/a.pdf">Minutes <b>June</b></a>'},
    )
    catalog = folder / "posts"
    catalog.write_text(dump([post]))
    meta = dict(
        download_capture_receipt=str(receipt),
        download_capture_receipt_sha256=sha(receipt.read_bytes()),
        source_catalog_path=str(catalog),
        source_catalog_sha256=sha(catalog.read_bytes()),
        source_record_index=0,
        publisher_record_id=3,
    )
    with closing(sqlite3.connect(f.src)) as src, src:
        src.execute("update documents set metadata_json=? where id=?", (dump(meta), doc["doc"]))
    assert publisher.evidence(f.db, doc)["link_text"] == "Minutes June"
    assert publisher.evidence(f.db, dict(doc, url="https://other.example/files/a.pdf")) is None
    catalog.write_text("[]")
    assert publisher.evidence(f.db, doc) is None


def test_draft_quote_links_only_with_unique_exact_text_on_same_page():
    data = deepcopy(AGENDA)
    item = data["items"][0]
    item["proof"] = [{"page": 1, "quote": "Meeting"}]
    fact = item["facts"][0]
    fact.update(component=None, unit=None)
    raw = answer(data, False)
    page = "Meeting\n\nApproved request 0410.\n\nSigned"
    parsed = json.loads(dm.parse_answer(raw, "bound", 0, english={1: page}))["data"]
    batches.pipeline.rules.verify_semantics(parsed, {1: page})
    output = parsed["items"][0]
    assert output["proof"][1] == dict(page=1, quote="Approved request 0410.")
    assert output["facts"] == [dict(AGENDA["items"][0]["facts"][0], proof=1)]
    assert output["type"] == "approved" and fact["proof"] == 0
    for other in ("Meeting", "Meeting 0410 or 0410", "Meeting 10410"):
        result = json.loads(dm.parse_answer(raw, "bound", 0, english={1: other, 2: page}))["data"]
        with pytest.raises(ValueError, match="verbatim"):
            batches.pipeline.rules.verify_semantics(result, {1: other})


def test_dangling_group_cannot_be_admitted_by_agreement():
    data = deepcopy(AGENDA)
    item = data["items"][0]
    item["facts"][0]["component"] = "missing child"
    page = item["proof"][0]["quote"]
    raw = answer(data, False)
    value = json.loads(dm.parse_answer(raw, "bound", 0, english={1: page}))["data"]
    batches.pipeline.rules.verify_semantics(value, {1: page})
    result = value["items"][0]
    assert result["type"] == "unresolved" and "missing child" in result["gaps"][0]
    assert "1" in batches.pipeline.differences(value, value, "extract")
    assert json.loads(raw)["data"]["items"][0] == item
    with pytest.raises(ValueError, match="Unknown component"):
        batches.pipeline.rules.verify_semantics(data, {1: page})


def test_trailing_brace_only_and_independent_citation_repair():
    data = deepcopy(AGENDA)
    item = data["items"][0]
    item["proof"] = [{"page": 1, "quote": "Meeting"}]
    item["facts"].append(dict(kind="project", value="Subject", proof=0, role="Purpose"))
    raw = answer(data)
    page = "Meeting\n\nSubject 0410\n\nSubject 0411"
    parsed = json.loads(dm.parse_answer(raw + "}\n", "bound", 1, english={1: page}))["data"]
    batches.pipeline.rules.verify_semantics(parsed, {1: page})
    assert [f["proof"] for f in parsed["items"][0]["facts"]] == [1, 1]
    assert parsed["items"][0]["proof"][1]["quote"] == "Subject 0410"
    for invalid in (raw + "}}", raw + raw, raw[:-1], raw + " text"):
        with pytest.raises(ValueError):
            dm.parse_answer(invalid, "bound", 1)


def test_detached_correction_requires_one_matching_follow_up_question():
    first = deepcopy(AGENDA["items"][0])
    second = dict(first, type="discussed", question="Another question?")
    corrected = dict(first, summary="Adjudicated")
    del corrected["question"]
    response = answer(dict(agenda=[corrected], resolutions={"1": dict(choose="corrected")}))

    def parse(disputes):
        out = json.loads(dm.parse_answer(response, "token", 1, disputes=disputes))
        return out["data"]["resolutions"]["1"].get("value")

    assert parse({"1": [first, second]}) == dict(corrected, question=first["question"])
    assert "question" not in parse({"1": [first, dict(first, question="Other?")]})
    assert not parse({"1": [first, second], "2": [first, second]})


def test_late_corrected_submission_updates_only_own_batch(desk):
    def invoke(role, key, data, usage):
        step = json.loads(data[1])["task"]
        usage(120, 30, {"id": "test"})
        if step.endswith("read"):
            return answer(READ)
        if step == "extract":
            return answer(AGENDA, False)
        if step == "check_extract":
            return answer(
                dict(AGENDA, coverage="Complete", items=[dict(AGENDA["items"][0], title="Other")])
            )
        return answer({"resolutions": {}})

    desk.manager.invoke = invoke
    bid = start(desk, spec("responses", mode="full", budget=1000000))
    while tick(desk):
        pass
    assert summary(desk)["runs"][0]["state"] == "failed"
    token = desk.db.execute(
        "select token from jobs where stage='resolve_extract' and state='open'"
    ).fetchone()[0]
    correction = json.loads(
        answer(dict(resolutions={"1": dict(choose="first", reason="p1", uncertainty="")}))
    )
    correction["token"] = token
    batches.pipeline.submit(desk.db, token, dump(correction), desk.work)
    assert summary(desk)["runs"][0]["state"] == "finished"
    assert batches.details(desk.db, dict(batch=bid, tab="decisions"))["total"] == 1
    assert batches.details(desk.db, dict(batch=bid, tab="activity"))["rows"][0]["state"] == "failed"
    assert not tick(desk)


def test_separate_inspection_fields_cannot_add_or_replace_a_judgment():
    document = dump({"data": READ})
    checks = dict(inspected=True, page_checks=[dict(page=1, observation="Read the full page")])
    suffix = "," + dump(checks)[1:] + "}"
    parsed = json.loads(dm.parse_answer(document + suffix, "bound", 1))
    assert parsed["data"] == READ and parsed["inspected"]
    for malformed in (
        document + suffix + "}",
        document + "," + dump(dict(checks, data=READ))[1:],
        document + "," + dump(dict(checks, inspected=False))[1:],
        dump(dict(data=READ, inspected=False)) + suffix,
        document + "," + dump(dict(inspected=True))[1:],
        document + "," + dump(dict(checks, page_checks=[]))[1:],
    ):
        with pytest.raises(ValueError):
            dm.parse_answer(malformed, "bound", 1)


def test_recheck_uses_disk_once_and_keeps_queue_paused_after_restart(desk, monkeypatch):
    f = desk
    raw = answer(READ)

    def provider(role, key, data, usage):
        usage(70, 80, {"id": "receipt"})
        return raw

    f.manager.invoke = provider
    bid = start(f, spec("responses", mode="full"))
    tick(f)
    with monkeypatch.context() as m:

        def old_parser(*args, **kwargs):
            raise ValueError("Old parser")

        m.setattr(dm, "parse_answer", old_parser)
        tick(f)
    first = summary(f)
    row = batches.details(f.db, dict(batch=bid))["rows"][0]
    assert row["state"] == "failed" and row["recheck"]
    manager = batches.Manager(f.work, invoke=lambda *a: pytest.fail("Must stay offline"))
    manager.recover(f.db)
    body = {"file": row["id"]}
    assert manager.post(f.db, "batch-recheck", body)["next"] == "check_read"
    current = summary(f)
    assert current["runs"][0]["state"] == "paused"
    assert not manager.next_step(f.db) and not manager.keys
    assert (current["calls"], current["used"]) == (first["calls"], first["used"])
    assert batches.details(f.db, dict(batch=bid, tab="activity"))["rows"][0]["state"] == "failed"
    assert not batches.details(f.db, dict(batch=bid))["rows"][0]["recheck"]
    with pytest.raises(ValueError, match="no failed open"):
        manager.post(f.db, "batch-recheck", body)
    assert next((f.work / "packets").glob("*/provider.txt")).read_text() == raw


def test_recovery_of_complete_resolutions_preserves_each_judgment():
    disputes = dict(agenda=[], meeting=[])
    pick = dict(choose="corrected", reason="Page 1", uncertainty="")
    resolutions = dict(
        meeting=dict(pick, value=[AGENDA["meeting"]]),
        agenda=dict(pick, value=AGENDA["items"]),
    )
    raw = answer(dict(resolutions=resolutions))
    parsed = json.loads(dm.parse_answer(raw[:-1], "bound", 1, disputes=disputes))
    picks = parsed["data"]["resolutions"]
    assert picks["meeting"]["value"] == AGENDA["meeting"]
    assert picks["agenda"] == resolutions["agenda"]
    for bad in (raw[:-2], raw[:70], answer(dict(resolutions=dict(agenda=resolutions["agenda"])))[:-1]):
        with pytest.raises(ValueError):
            dm.parse_answer(bad, "bound", 1, disputes=disputes)


def test_independent_formats_only_specify_structure():
    disputes = {"1": ["hidden judgment"], "2": [], "meeting": []}
    schema = dm.codex_schema(dict(task="resolve_extract", disagreements=disputes))
    assert "hidden judgment" not in dump(schema)
    expected = schema["properties"]["data"]["properties"]["resolutions"]
    assert set(expected["required"]) == set(disputes)
    assert set(schema["$defs"]) == {"meeting", "item"}
    assert "page_checks" in dm.codex_schema(dict(task="check_extract"))["required"]
    assert "page_checks" not in dm.codex_schema(dict(task="extract"))["required"]
    check = dm.codex_schema(dict(task="check_read", reply=dict(data={"pages": []})))
    assert check == dm.translation_format(False)["schema"]


def test_unresolved_items_shown_in_run_and_document_without_admission(desk):
    agenda = deepcopy(AGENDA)
    agenda["items"][0].update(type="unresolved", gaps=["No disposition"])

    def provider(role, key, data, usage):
        step = json.loads(data[1])["task"]
        usage(120, 30, {})
        if step.endswith("read"):
            return answer(READ)
        if step == "resolve_extract":
            return answer(
                dict(
                    resolutions={
                        "1": dict(choose="unable_to_judge", reason="Page 1", uncertainty="No vote")
                    }
                )
            )
        return answer(agenda, step != "extract")

    desk.manager.invoke = provider
    bid = start(desk, spec("responses", mode="full"))
    while tick(desk):
        pass
    run = summary(desk)["runs"][0]
    assert run["state"] == "finished" and run["unresolved"] == 1 and run["outcomes"] == 0
    assert batches.details(desk.db, dict(batch=bid))["rows"][0]["unresolved"] == 1
    assert not batches.details(desk.db, dict(batch=bid, tab="decisions"))["rows"]


def test_new_and_cached_blank_conversion_is_not_ready(desk):
    f = desk
    page = f.pdf.with_suffix(".html")
    page.write_text("<style>@media print {body {display:none}}</style><p>Archived minutes</p>")
    f.add("b", path=page)
    f.sync()
    start(f, spec(topics="b", format="web"))
    assert tick(f)
    assert summary(f)["runs"][0]["state"] == "review"
    assert summary(f)["calls"] == 0
    assert get(f.db, "b")["stage"] == "hold"
    assert "blank pages" in summary(f)["runs"][0]["note"]
    # Simulate retrying preparation with the existing cached printout.
    with pytest.raises(ValueError, match="blank pages"):
        batches.pipeline.prepare(f.db, "b", f.work)


def test_do_not_reject_a_scan_or_single_blank_page(tmp_path):
    import render

    folder = tmp_path / "pages" / "converted"
    folder.mkdir(parents=True)
    with pymupdf.open() as pdf:
        pdf.new_page().get_pixmap().save(folder / "page-1.png")
        pg = pdf.new_page()
        pg.draw_rect((12, 12, 25, 28), fill=(0, 0, 0))
        pg.get_pixmap().save(folder / "page-2.png")
    doc = dict(sha="converted", method="print", pages=[dict(page=1, chars=0), dict(page=2, chars=0)])
    render.check_conversion(doc, tmp_path)
    render.check_conversion(dict(doc, method="original", pages=doc["pages"][:1]), tmp_path)


def test_resuming_final_checks_does_not_request_an_api_key(desk):
    def provider(role, key, data, usage):
        step = json.loads(data[1])["task"]
        usage(10, 10, {})
        return answer(READ) if step.endswith("read") else answer(AGENDA, False)

    desk.manager.invoke = provider
    bid = start(desk, spec("responses"))
    for _ in range(4):
        assert tick(desk)
    assert get(desk.db, desk.key)["stage"] == "check_extract"
    desk.manager.control(desk.db, dict(action="pause", batch=bid))
    restarted = batches.Manager(desk.work)
    restarted.recover(desk.db)
    row = summary(desk)["runs"][0]
    assert row["nextReserve"] == 0 and not row["pendingApi"]
    restarted.control(desk.db, dict(action="resume", batch=bid))
    assert not restarted.keys
    assert restarted.next_step(desk.db)["role"]["provider"] == "codex"
