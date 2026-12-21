"""Offline OCR navigation, blind review and date regression tests."""
from contextlib import closing, contextmanager
from copy import deepcopy
import sqlite3

import pytest
from . import evidence as E, findings as F, responses, scan_search as S, test_readings as T
from .test_pipeline import catalogue, src, synthetic_catalogue
from development.municipal_intelligence_refresh.decision_comparison import direct


def index():
    return dict(version="test", pages={
        "1":dict(via="collection", lines=[["שגיאהמכוונת", 80], ["דנה ליפשיץ", 640]]),
        "2":dict(via="local", lines=[["2,650,000", 500], ["7.8.24", 575], ["ועדת מכרזים", 590]]),
        "3":dict(via="collection", lines=[["דנה ליפשיש", 900], ["חתימה", 980]])})


def test_repeated_names_numeric_forms_boundaries_and_cost_limit():
    scan = index()
    assert [i[1] for i in S.hits(scan,"ליפשיץ")] == [1,3]
    assert S.hits(scan,"דנה ליפשיץ")[0][1]==1
    assert S.hits(scan,"2650000")[0][1]==2
    assert S.hits(scan,"07/08/24")[0][1]==2
    assert not S.hits(scan,"650000")
    assert not S.hits(scan,"07/08/2024")
    assert not S.hits(scan,".*")
    assert S.hits(scan,"שגיאהמכוונת דנה")[0][0] != 0  # Separate cells are never an exact match.
    assert not S.hits(scan,"א"*200)


def test_search_returns_originals_not_text_and_never_earns_page_credit(src):
    src.scan = index()
    pages, regions = {1}, set()
    found = S.search(src, ["ליפשיץ","07/08/24","ועדת מכרזים","לאנמצא"], pages, regions)
    assert pages=={1,2,3} and len(regions)==3 and found[-1]["matches"]==0
    assert found[1]["views"] == found[2]["views"]
    full = E.Evidence(src, pages)
    with pytest.raises(ValueError):
        full.resolve("p3.zoom1")
    with pytest.raises(ValueError):
        E.Evidence(src,pages,["p3.zoom42"])
    ev = E.Evidence(src,pages,regions)
    for key in regions:
        loc = ev.resolve(key)
        assert loc["quote"]=="" and loc["source"]=="visual"
        view=loc["view"]
        assert E.digest(src.render(view["page"],view["box"]))==view["sha256"]
        assert f'p{view["page"]}.image' in ev.views
    assert "שגיאהמכוונת" not in E.encode(ev.content)
    for ref in ("find:ליפשיץ", "p2.zoom1", "p2.region0", "p2.ocr1"):
        with pytest.raises(ValueError):
            ev.resolve(ref)
    regions = {f"p1.region{i}" for i in range(1,10)}
    assert S.search(src,["ליפשיץ"],pages,regions)[0]["views"] == ["p1.image"]
    assert len(regions)==9


def test_collection_assisted_locations_hidden_lines_and_tampering(src, tmp_path):
    o=S.collection()
    p=o.scan_pixels(src.pdf[0])
    v=o.worker.VERSION
    line=dict(box=[12,11,367,101],text="מקורי",status=o.worker.USABLE[0])
    page=dict(lines=[line,line], assist=dict(hidden=[2], regions=[dict(id=1,box=line["box"],text="תיקון")]),
              width=p.width,height=p.height,version=v,render_sha256=E.digest(p.tobytes("png")))
    sha=src.info["sha256"]
    with closing(o.open_index(tmp_path/'cache.db'))as db:
        o.save(db,sha,1,page)
        assert o.cached(db,sha,2,src.pdf) is None
        def read():return S.lines(o,o.cached(db,sha,1,src.pdf))
        assert [v[0] for v in read()]==["תיקון"]
        db.execute("update scan_pages set draft='forged'")
        with pytest.raises(ValueError):read()
        o.save(db,sha,1,dict(page,render_sha256="0"*64))
        with pytest.raises(ValueError):read()
        o.save(db,sha,1,page)
        db.execute("update scan_pages set version='old'")
        assert o.cached(db,sha,1,src.pdf) is None
        db.execute("update scan_pages set version=?,page=2",(v,))
        with pytest.raises(ValueError):o.cached(db,sha,2,src.pdf)


def test_catalogue_ocr_cannot_become_an_original_quote(tmp_path):
    catalogue, sources = synthetic_catalogue(tmp_path,["מסמך מקור"])
    with closing(sqlite3.connect(catalogue)) as db, db:
        db.execute("update documents set retrieval_status='reviewed_ocr_text_indexed'")
        db.execute("update pages set raw_text='תמלול שגוי'")
    with closing(E.Source("a",catalogue,sources)) as src, closing(sqlite3.connect(":memory:")) as db:
        assert not src.text[1]
        S.pin(src,db)
        assert S.search(src,["תמלול"],set(),set())[0]["views"]==["p1.image"]
        ev=E.Evidence(src,[1])
        assert "תמלול" not in E.encode(ev.content)
        with pytest.raises(ValueError):ev.resolve("t1:1")


def test_collection_first_then_verified_legacy_reuse_without_recognition(tmp_path, monkeypatch):
    o = S.collection()
    archive, desk = tmp_path/"archive.db", tmp_path/"scan-search.sqlite3"
    monkeypatch.setattr(o, "database", lambda: archive)
    monkeypatch.setattr(o.L, "DATA", tmp_path)
    monkeypatch.setattr(o, "DEFAULT_INDEX", archive)
    monkeypatch.setattr(o, "LEGACY_INDEXES", [desk])
    monkeypatch.setattr(o, "installed", lambda: pytest.fail("Every scan was cached"))
    with closing(E.Source("a", *synthetic_catalogue(tmp_path, ["", "", "מכתב מקורי"]))) as source:
        source.scan_work = S.WORK
        pix = o.scan_pixels(source.pdf[0])
        stamp = E.digest(pix.tobytes("png"))
        for path, numbers in ((archive, [1, 2]), (desk, [1, 2])):
            with closing(o.open_index(path)) as db:
                for n in numbers:
                    line = dict(box=[0, 20, 100, 70], text="מיקום", status=o.worker.USABLE[0])
                    page = dict(lines=[line], width=pix.width, height=pix.height,
                                render_sha256=stamp, version=o.worker.VERSION)
                    if path == archive and n == 2:
                        page["render_sha256"] = "0"*64
                    o.save(db, source.info["sha256"], n, page)
        before = E.digest(desk.read_bytes())
        cached = S.prepare(source)["pages"]
        assert {n:v["via"] for n,v in cached.items()} == {"1":"collection", "2":"desk"}
        assert E.digest(desk.read_bytes()) == before
        assert S.prepare(source)["pages"]["2"]["via"] == "collection"


def test_pausing_local_ocr_does_not_pin_an_empty_snapshot(tmp_path, monkeypatch):
    o = S.collection()
    monkeypatch.setattr(o, "database", lambda: tmp_path/"absent.db")
    monkeypatch.setattr(o, "installed", lambda: True)
    class Pause(BaseException):
        pass
    def paused():
        raise Pause()
    with closing(E.Source("a", *synthetic_catalogue(tmp_path, [""]))) as source, \
            closing(sqlite3.connect(":memory:")) as db:
        source.scan_work = tmp_path
        source.scan_check = paused
        with pytest.raises(Pause):
            S.pin(source, db)
        assert not db.execute("SELECT * FROM scan_snapshot").fetchall()
        assert not (tmp_path/"scan-search.sqlite3").exists()


def test_search_guides_both_adapters_in_isolation_and_replay_is_frozen(src,tmp_path,monkeypatch):
    src.scan = index()
    a,b,j=T.scenario()
    a["inspect"]=["find:ליפשיץ","find:חסר"]
    a["findings"][3]["uncertainty"]="בדיקת איות"
    corrected=deepcopy(a["findings"][3])
    corrected.update(refs=["t2:2","p1.zoom2","p3.zoom1"],uncertainty=None)
    j["rulings"][3]["refs"]=corrected["refs"]
    seq=[a,T.reply([corrected]),b,j]
    api=T.API(seq)
    result=T.run(src,tmp_path/"api",api)
    assert result["status"]=="complete",result["issues"]
    assert len(result["records"])==2
    task=T.packet(api.creates[1])
    assert task["scan_search"]["results"][0]["views"]==["p1.zoom2","p3.zoom1"]
    assert "שגיאהמכוונת" not in E.encode(api.creates)
    assert "ליפשיץ" not in E.encode(api.creates[2])
    assert "p1.zoom2" not in E.encode(api.creates[2])
    assert "p3.zoom1" in [p.get("text") for p in F.user_content(api.creates[3])]
    assert len([r for r in result["scan_search"]["searches"] if r["requested"]])==2
    codex=T.actor(seq)
    with responses.workspace(tmp_path/"direct") as db:
        _,final=direct.baseline(src,direct.Sessions(db,5,codex),tmp_path)
        assert final["records"]==result["records"]
        assert final["scan_search"]==result["scan_search"]
    del src.scan
    monkeypatch.setattr(S,"prepare",lambda _: pytest.fail("replay must use pinned OCR"))
    assert T.run(src,tmp_path/"api",api)==result
    assert len(api.creates)==4
    with responses.workspace(tmp_path/"api") as db, db:
        db.execute("UPDATE scan_snapshot SET data='{}'")
    with pytest.raises(ValueError,match="Changed scan snapshot"):
        T.run(src,tmp_path/"api",api)
    assert len(api.creates)==4


def test_missing_scan_worker_does_not_hold_original(src,tmp_path,monkeypatch):
    def unavailable(_): raise ImportError
    monkeypatch.setattr(S,"prepare",unavailable)
    result=T.run(src,tmp_path,T.API())
    assert result["status"]=="complete" and len(result["records"])==2
    assert result["scan_search"]["pages"]==[]


@pytest.mark.parametrize("kind",["signature","document","multiple"])
def test_no_shared_day_is_borrowed_or_invented(src,tmp_path,kind):
    a,b,j=T.scenario()
    for trial in (a,b):
        header=trial["findings"][0]
        if kind=="multiple":
            header["dates"][0]["role"]="meeting"
        else:
            header["dates"]=[dict(role=kind,value="2025-05-12",at="t1:2")]
        trial["findings"][-1]["date"]=dict(role="separate_action",value="2025-05-05",at="t1:1")
    j=T.judgment(a)
    j["coverage"]["status"]="complete_with_limits"
    result=T.run(src,tmp_path,T.API([a,b,j]))
    assert result["meeting"]["date"] is None
    assert result["records"][0]["day"] is None
    assert result["records"][1]["day"]=="2025-05-05"
    assert result["records"][1]["action_date_evidence"]["proof"]["page"]==1


def test_no_date_rule_cannot_override_original_identity_or_wrong_printed_day(src):
    ev=E.Evidence(src,[1,2,3])
    m=T.inventory()["findings"][0]
    for bad in (dict(dates=[],matches_target=False),dict(dates=[],authority=None),
                dict(dates=[dict(role="meeting",value="2025-06-01",at="t1:1")])):
        with pytest.raises(ValueError): F.project(dict(m,**bad),ev)


def test_checked_regions_do_not_crowd_out_an_unrelated_followup(src,tmp_path):
    src.scan=index()
    a,b,_=T.scenario()
    prior=[f"p1.region{i}" for i in range(1,10)]
    a["inspect"]=prior
    a["findings"][1].update(refs=prior)
    j=T.judgment(a)
    j["inspect"]=["find:ליפשיץ"]
    target=j["rulings"][-1]
    fixed=dict(target, refs=["t3:1","p3.zoom1"])
    target.update(keep="unresolved", material=None)
    api=T.API([a,T.reply([a["findings"][1]]),b,j,T.reply(rulings=[fixed])])
    result=T.run(src,tmp_path,api)
    views=T.packet(api.creates[-1])["scan_search"]["results"][0]["views"]
    assert "p3.zoom1" in views
    assert result["status"]=="complete" and len(result["records"])==2
    assert not set(prior).intersection(v.get("text") for v in F.user_content(api.creates[-1]))


def test_reviewed_scan_without_a_box_falls_back_to_full_page(src):
    src.scan=index()
    src.scan["pages"]["3"]=dict(via="catalogue",lines=[["נספח",None]])
    pages,regions={1},set()
    assert S.search(src,["נספח"],pages,regions)[0]["views"]==["p3.image"]
    assert pages=={1,3} and not regions
    with pytest.raises(ValueError):E.Evidence(src,pages,["p3.zoom1"])


def test_disjoint_grid_crops_receive_a_scan_located_context_strip(src):
    src.scan=index()
    regions={"p2.region4","p2.region6","p3.region8"}
    new=list(S.row_context(src,sorted(regions),regions))
    assert new==[dict(across=["p2.region4","p2.region6"], matches=1, views=["p2.zoom1"])]
    ev=E.Evidence(src,[2,3],regions)
    assert ev.resolve("p2.zoom1")["view"]["box"]==[0,428,1000,572]


def test_status_only_archive_marker_protects_same_municipality_alias(tmp_path):
    catalogue, sources = synthetic_catalogue(tmp_path, ["Original"])
    with closing(sqlite3.connect(catalogue)) as db, db:
        db.execute("ALTER TABLE documents ADD COLUMN metadata_status")
        db.execute("UPDATE documents SET metadata_status='municipal_archive_context_only' WHERE id='b'")
        db.commit()
        with closing(E.Source("a",catalogue,sources)):
            pass  # Same bytes in another municipality.
        db.execute("UPDATE documents SET municipality='Example' WHERE id='b'")
    with pytest.raises(ValueError,match="English review"):
        E.Source("a",catalogue,sources)


def local_page(o, page):
    pix = o.scan_pixels(page)
    return dict(version=o.worker.VERSION,width=pix.width,height=pix.height,
                render_sha256=E.digest(pix.tobytes("png")),
                lines=[dict(text="מקור",status=o.worker.USABLE[0],box=[1,2,40,30])])


def test_both_directions_reuse_pin_and_ignore_experimental_cache(tmp_path, monkeypatch):
    o = S.collection()
    shared = tmp_path/"collection"
    shared.mkdir()
    monkeypatch.setattr(o.L,"STATE",shared)
    monkeypatch.setattr(o.L,"DATA",tmp_path)
    monkeypatch.setattr(o,"installed",lambda: True)
    calls = []

    @contextmanager
    def worker(check,**kwargs):
        def read(p):
            calls.append(p.number+1)
            return local_page(o,p)
        yield read

    monkeypatch.setattr(o,"recognizer",worker)
    inputs = synthetic_catalogue(tmp_path,["","","Native text"])
    with closing(E.Source("a",*inputs)) as source, closing(sqlite3.connect(":memory:")) as db:
        path,sha = source.info["source"],source.info["sha256"]
        source.scan_work = tmp_path
        o.recover(path,sha,pages=[2],check=lambda: None)
        S.pin(source,db)
        assert calls == [2,1]
        assert [p["via"] for p in S.summary(source)["pages"]] == ["local","collection"]
        assert not (tmp_path/"scan-search.sqlite3").exists()
        assert o.recover(path,sha,check=lambda: None)["cached"] == [1,2]
        assert calls == [2,1]
        o.database().rename(tmp_path/"scan-search.sqlite3")
        monkeypatch.setattr(o,"installed",lambda: False)
        assert all(p["via"]=="unavailable" for p in S.prepare(source)["pages"].values())
        with closing(E.Source("a",*inputs)) as resume:
            S.pin(resume,db)
            assert resume.scan == source.scan


def test_recheck_after_lock_and_preserve_late_paid_correction(tmp_path, monkeypatch):
    o = S.collection()
    monkeypatch.setattr(o.L,"STATE",tmp_path)
    monkeypatch.setattr(o,"installed",lambda: True)
    with closing(E.Source("a",*synthetic_catalogue(tmp_path,["",""]))) as source:
        source.scan_work = S.WORK
        sha = source.info["sha256"]
        page = local_page(o,source.pdf[0])
        def peer(n):
            corrected = dict(page,assist=dict(regions=[dict(page["lines"][0],id=1,text="תיקון")]))
            with closing(o.open_index()) as db:
                o.save(db,sha,n,corrected)
        @contextmanager
        def lock(name,*,wait_check):
            peer(1)
            yield
        @contextmanager
        def worker(check,**kwargs):
            def read(p):
                assert p.number == 1
                peer(2)
                return page
            yield read
        monkeypatch.setattr(o.L,"exclusive",lock)
        monkeypatch.setattr(o,"recognizer",worker)
        pages = S.prepare(source)["pages"]
        assert len(pages)==2 and all(p["lines"][0][0]=="תיקון" for p in pages.values())
        assert S.prepare(source)["pages"]==pages
