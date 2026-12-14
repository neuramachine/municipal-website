"""Exercise the real dispatcher with synthetic documents and provider doubles only."""

import json
from copy import deepcopy

import pymupdf
import pytest

import batches
import decision_models as dm
from store import connect, dump, get, issue
from test_pipeline import AGENDA, CITY, READ, Fixture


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


def another(f):
    pdf = f.pdf.parent / "second.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((40, 40), "Second test")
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
    dm.from_api("gpt-5.4-mini", "high", KEY, ("rules", "data", [page]), lambda *x: used.append(x))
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
            assert body["input"][-1]["type"] == "localImage" and body["input"][0]["text"] == "payload"
            return {"turn": {"id": "t"}}

    @contextmanager
    def session(check):
        yield Client(), str(desk.work)

    monkeypatch.setattr(dm.codex_plan, "session", session)
    receipts = []
    result = dm.from_codex(
        "fake", "medium", ("rules", "payload", [desk.pdf]), lambda *x: receipts.append(x)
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
    another(f)

    def respond(role, key, data, usage):
        step = json.loads(data[1])["task"]
        if step.endswith("read"):
            return answer(READ)
        a = deepcopy(AGENDA)
        a["meeting"]["date"] = a["meeting"]["number"] = None
        return answer(a, step != "extract")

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
