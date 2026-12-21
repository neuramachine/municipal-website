"""Scheduler and real Desk ledger against controlled Hebrew responses."""
from contextlib import closing
from datetime import datetime, timedelta
import json
import sqlite3

import pytest

import automation
import hebrew_runs as runs
import server
import store
from test_hebrew_collection import catalogue, check, managed, scripted
from test_hebrew_desk import finished, mock_api


@pytest.fixture
def arrival(managed, monkeypatch):
    f = managed
    # One prior original in the queue, one arriving after authorization.
    with closing(sqlite3.connect(f.src)) as src, src:
        original = src.execute("select * from documents where id='a'").fetchone()
        src.execute("delete from documents where id='a'")
        src.execute("insert into documents select 'prior',source_path,sha256,'Example',pages,text_pages,"
                    "metadata_json,retrieval_status,metadata_status from documents where id='excluded'")
    f.work = f.work / "automatic"
    f.api = scripted.API([check(), *scripted.scenario()])
    mock_api(monkeypatch, f.api)
    f.manager = runs.Manager(f.work)
    f.auto = automation.Automation(f.manager)
    f.settings = dict(automation.DEFAULT, **f.body, enabled=True, daily=2_000_000)

    def insert():
        with closing(sqlite3.connect(f.src)) as src, src:
            src.execute("insert into documents values(?,?,?,?,?,?,?,?,?)", original)
    f.insert = insert
    monkeypatch.setattr(server, "automatic", f.auto)
    monkeypatch.setattr(server, "candidates", f.manager)
    monkeypatch.setattr(server, "connect", lambda: store.connect(f.work))
    monkeypatch.setattr(server, "CORPUS", f.src)
    monkeypatch.setattr(server, "watch", dict(interval=300, error=""))
    monkeypatch.setattr(server, "sync", lambda db, **kw: store.sync(db, f.src, f.base, **kw))
    with store.connect(f.work) as f.db:
        f.sync()
        yield f
        if f.manager.worker:
            f.manager.worker.join(5)


@pytest.mark.parametrize("interval", automation.INTERVALS)
def test_timing_and_manual_sync(arrival, interval):
    f = arrival
    server.change(f.db, "automation", dict(automation.DEFAULT, interval=interval))
    assert server.info(f.db)["watch"]["interval"] == interval
    assert automation.settings(f.db)["interval"] == interval
    f.insert()
    assert bool(server.refresh()) == bool(interval)
    assert server.change(f.db, "sync", {})["added"] == int(not interval)
    assert server.refresh() is None
    assert not f.api.creates


@pytest.mark.parametrize("fields", [dict(interval=1), dict(enabled=1), dict(daily=999999), dict(daily=True),
                                     dict(start="23:61", end="05:00"), dict(start="06:00", end="06:00"),
                                     dict(confirmed=False), dict(authorizeAPI=False), dict(authorizeModels=False)])
def test_reject_invalid_before_enabling(arrival, fields):
    f = arrival
    with pytest.raises(ValueError):
        server.change(f.db, "automation", f.settings | fields)
    assert not f.auto.api and automation.settings(f.db) == automation.DEFAULT


def test_collection_to_results_and_restart(arrival):
    f = arrival
    now = datetime.now()
    server.change(f.db, "automation", f.settings)
    f.auto.dispatch(f.db, now)
    assert not f.manager.jobs
    assert "sk-" not in json.dumps(server.info(f.db)) + str(list(map(tuple, f.db.execute("select * from meta"))))
    f.insert()
    assert server.refresh()["added"] == 1
    f.auto.dispatch(f.db, now)
    f.auto.dispatch(f.db, now)
    key, = f.manager.jobs
    data = finished(f.manager, key)
    assert data["state"] == "finished", data["note"]
    assert data["automatic"] and data["counts"]["api"] == 2
    assert len(f.api.creates) == 4
    assert f.auto.status(f.db)["used"] > 0 and not f.auto.status(f.db)["reserved"]
    assert not f.db.execute("select count(*) from records").fetchone()[0]
    restarted = runs.Manager(f.work)
    restarted.recover()
    other = automation.Automation(restarted)
    assert not other.status(f.db)["armed"] and other.status(f.db)["enabled"]
    other.save(f.db, f.settings, f.src)
    other.dispatch(f.db, now)
    assert list(restarted.jobs) == [key]
    assert len(f.api.creates) == 4


def test_hours_and_dollars(arrival):
    f = arrival
    now = datetime.now()
    s = dict(f.settings, daily=1_000_000, start="22:00", end="06:00")
    f.auto.save(f.db, s, f.src)
    f.insert()
    f.sync()
    for hour in (6, 12, 21):
        f.auto.dispatch(f.db, now.replace(hour=hour))
    assert not f.manager.jobs
    assert automation.in_window(s, now.replace(hour=1))
    f.auto.dispatch(f.db, now.replace(hour=22, minute=0))
    finished(f.manager, next(iter(f.manager.jobs)))
    f.auto.dispatch(f.db, now.replace(hour=23))
    assert "tomorrow" in f.auto.note
    assert automation.spending(f.manager, (now + timedelta(days=1)).date()) == (0, 0)
    f.auto.save(f.db, dict(s, enabled=False), f.src)
    assert not f.auto.api
    assert not automation.settings(f.db)["enabled"]


def test_reservation_survives_failure(arrival):
    f = arrival
    f.api.lose = 1
    f.auto.save(f.db, f.settings, f.src)
    f.insert()
    f.sync()
    f.auto.dispatch(f.db, datetime.now())
    key, = f.manager.jobs
    f.manager.worker.join(5)
    assert f.manager.jobs[key]["state"] == "failed"
    f.auto.dispatch(f.db, datetime.now())
    assert f.auto.api is None and f.auto.status(f.db)["reserved"] > 0
    assert len(f.api.creates) == 1


def test_registry_only_change_and_opt_out(arrival, monkeypatch):
    f = arrival
    ledger = f.work / "collection.sqlite3"
    with closing(sqlite3.connect(f.base)) as h:
        h.executescript("alter table cities add column authority_code; update cities set authority_code=1")
    with closing(sqlite3.connect(ledger)) as desk:
        desk.executescript("""create table items(city, doc, sha, hints, stage);
            create table authorities(city, code); insert into authorities values ('Example',1),('Ramla',2);""")
    with closing(sqlite3.connect(f.src)) as src:
        src.executescript("""create table municipal_collection_scope(municipality,authority_code,collection_decision);
            create table municipal_authority_catalog(municipality,authority_code,registry_name_he);
            insert into municipal_collection_scope values ('Ramla',2,'collect'),('Next',3,'collect'),('Later',4,'collect');
            insert into municipal_authority_catalog select municipality,authority_code,'test' from municipal_collection_scope;""")
    monkeypatch.setattr(server, "COLLECTION", ledger)
    monkeypatch.setattr(server, "sync", lambda db, **kw: store.sync(db, f.src, f.base, collection=ledger, **kw))
    server.change(f.db, "automation", dict(automation.DEFAULT, expand=True))
    server.refresh()
    assert "authority-2" in server.info(f.db)["cities"]
    with closing(sqlite3.connect(ledger)) as desk, desk:
        desk.execute("insert into authorities values ('Next',3)")
    server.refresh()
    assert "authority-3" in server.info(f.db)["cities"]
    server.change(f.db, "automation", automation.DEFAULT)
    with closing(sqlite3.connect(ledger)) as desk, desk:
        desk.execute("insert into authorities values ('Later',4)")
    server.refresh(True)
    cities = server.info(f.db)["cities"]
    assert "authority-3" in cities and "authority-4" not in cities


@pytest.mark.parametrize("control", ["pause", "disable", "pause_all"])
def test_pause_during_submission_and_explicit_resume(arrival, control):
    import threading

    f = arrival
    started, release = threading.Event(), threading.Event()
    original = f.api.call

    def request(path, key, data):
        if path == "" and not f.api.creates:
            started.set()
            assert release.wait(5)
        return original(path, key, data)

    f.api.call = request
    server.change(f.db, "automation", f.settings)
    f.insert()
    server.refresh()
    f.auto.dispatch(f.db, datetime.now())
    key, = f.manager.jobs
    try:
        assert started.wait(3)
        assert f.auto.status(f.db)["reserved"] > 0
        if control == "disable":
            server.change(f.db, "automation", dict(f.settings, enabled=False))
        elif control == "pause_all":
            server.change(f.db, "batch-control", dict(action="pause_all"))
        else:
            server.change(f.db, "candidate-control", dict(id=key, action="pause"))
    finally:
        release.set()
    assert finished(f.manager, key)["state"] == "paused"
    assert not f.auto.api
    assert len(f.api.creates) == 1
    f.auto.dispatch(f.db, datetime.now())
    assert len(f.api.creates) == 1
    server.change(f.db, "candidate-control", dict(f.body, id=key, action="resume"))
    data = finished(f.manager, key)
    assert data["state"] == "finished", data["note"]
    assert len(f.api.creates) == len(f.api.counts) == 4
    assert not f.auto.api and f.auto.status(f.db)["reserved"] == 0


def test_context_is_never_sent_and_prior_queue_excluded(arrival):
    f = arrival
    f.auto.save(f.db, f.settings, f.src)
    f.insert()
    f.grant["collection_evidence"]["source_review_eligible"] = False
    with closing(sqlite3.connect(f.src)) as db, db:
        db.execute("update documents set metadata_json=? where id='a'", (json.dumps(f.grant),))
    f.sync()
    f.auto.dispatch(f.db, datetime.now())
    assert not f.manager.jobs and not f.api.counts


def test_lowered_daily_limit_applies_to_resume_and_next_job(arrival):
    f = arrival
    f.auto.save(f.db, f.settings, f.src)
    f.insert()
    f.sync()
    f.auto.dispatch(f.db, datetime.now())
    key, = f.manager.jobs
    data = finished(f.manager, key)
    paid = data["costs"]["api"]["receipts"]
    assert automation.spending(f.manager, datetime.now().date()) == (paid, 0)
    f.auto.save(f.db, dict(f.settings, daily=1_000_000), f.src)
    assert f.auto.resume_budget(f.db, f.manager.jobs[key]) == 1_000_000_000
    f.auto.dispatch(f.db, datetime.now())
    assert "tomorrow" in f.auto.note and len(f.manager.jobs) == 1
