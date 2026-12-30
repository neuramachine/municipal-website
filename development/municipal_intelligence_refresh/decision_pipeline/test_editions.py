"""Offline edition checks with separate physical originals and no provider calls."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3

import pytest

import editions
import hebrew_runs
import pipeline
import server
import store
from test_hebrew_collection import managed, catalogue, permission


def test_candidates_are_leads_only(managed, monkeypatch, tmp_path):
    f = managed
    path = tmp_path / "reviews.json"
    monkeypatch.setattr(editions, "REVIEWS", path)
    with closing(sqlite3.connect(f.src)) as db, db:
        original, sha = db.execute("select source_path,sha256 from documents where id='a'").fetchone()
        second = Path(original).with_name("different.pdf")
        second.write_bytes(Path(original).read_bytes() + b"\n")
        other = store.digest(second)
        db.execute("update documents set metadata_json=? where id='a'",
                   (store.dump(dict(permission(sha), publisher_title="Committee  12")),))
        db.execute("""insert into documents select 'b',?,?,municipality,pages,text_pages,?,
                      retrieval_status,metadata_status from documents where id='a'""",
                   (str(second), other, store.dump(dict(permission(other), publisher_title="Committee 12"))))
        db.execute("insert into pages select 'b',page,raw_text from pages where document_id='a'")
    f.sync()
    spec = dict(f.body["spec"], limit=2)
    assert server.detail(f.db, "a")["editionCandidates"] == sorted([sha, other])
    assert hebrew_runs.scope(f.db, spec)[1]["total"] == 2
    verdict = dict(items=[1, 2], preferred=2, label="equivalent", reason="Same decisions pp1–3")
    record = dict(originals=[dict(item=1, sha256=sha), dict(item=2, sha256=other)],
                  initial=verdict, independent=verdict, result="confirmed", preferred=2,
                  final="equivalent", meeting="2025-05-05", municipality="Example")
    path.write_text(json.dumps([record]))
    # A saved preview must not bypass a later review, even before the next sync.
    with pytest.raises(ValueError, match="Equivalent original"):
        f.open()
    for _ in range(2):
        f.sync()
        manifest, preview = hebrew_runs.scope(f.db, spec)
        assert [d["doc"] for d in manifest["documents"]] == ["b"]
        assert preview["excluded"][0]["reason"] == "Equivalent original"
        assert not pipeline.available(f.db, key=store.get(f.db, "a")["key"])
        assert pipeline.available(f.db, key=store.get(f.db, "b")["key"])
        assert not server.detail(f.db, "a")["can_prepare"]
        assert server.detail(f.db, "b")["edition"]["equivalents"] == [sha]
        assert store.digest(original) == sha and store.digest(second) == other
    with pytest.raises(ValueError, match="Equivalent original"):
        pipeline.current(f.db, store.get(f.db, "a"))
    editions.require_primary("Different city", sha)
    editions.require_primary("Example", "c" * 64)
    # No silent promotion of the unsigned source if the signed copy disappears.
    with closing(sqlite3.connect(f.src)) as db, db:
        db.execute("delete from documents where id='b'")
    f.sync()
    assert hebrew_runs.scope(f.db, spec)[1]["total"] == 0
    path.write_text(json.dumps([dict(record, independent=dict(verdict, label="distinct"))]))
    with pytest.raises(ValueError, match="Invalid independent"):
        editions.links()


def test_scoped_desk_keeps_other_competing_editions_blocked(tmp_path, monkeypatch):
    from test_decision_transfer import Example

    f = Example(tmp_path)
    peer = "b" * 64
    dates = store.dump(dict(verified_source_dates=dict(meeting="2025-01-01")))
    f.sql("update documents set sha256=?, metadata_json=? where id='old'", peer, dates)
    assert "competing" in f.observe()["source"]["reason"]
    link = dict(equivalents=[peer], alternate=False, meeting="2025-01-01")
    monkeypatch.setattr(editions, "links", lambda: {("Katzrin", f.sha): link})
    source = f.observe()["source"]
    assert not source["reason"] and not source["editions"] and source["edition_review"] == link
    f.sql("insert into documents values('third','none',?,'Katzrin',1,1,?,'','')", "a"*64, dates)
    assert "competing" in f.observe()["source"]["reason"]
    link["alternate"] = True
    assert "Equivalent original" in f.observe()["source"]["reason"]
