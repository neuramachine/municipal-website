"""Controlled candidate continuations only. No providers, scoring or reference answers."""
from copy import deepcopy
import json

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import test_legacy as legacy
from development.municipal_intelligence_refresh.decision_hebrew import (
    contract, drafts, money, responses, review, test_pipeline as f, validation,
)
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import direct
from .test_evidence_reconciliation import both
from .test_investigation import Agent, ScriptedAPI, ScriptedClient, inspect


def check(src, a, pending=None):
    d = drafts.Draft(src, contract.RULING if pending else contract.READING,
                     dict(disputes=pending) if pending else {}, "adjudication" if pending else "initial")
    return d, d.check("check_draft", a, set(src.text))


def revise(d, edits, revision=1):
    return d.check("revise_draft", dict(revision=revision, edits=edits), set(d.source.text))


def broken():
    a = f.answer()
    a["items"][0]["facts"][2]["number"] = "1300"
    return a


def scenario(role, packet):
    yield inspect()
    if role == "adjudication":
        assert set(packet["disputes"]) == {"items"}
        g = f.ruling(choice="b", citations=[f.proof("טעות במקור")])
        answer = dict(resolutions=[g])
        edit = dict(unit="resolutions/0", record=f.ruling(choice="a"))
    else:
        assert "disputes" not in packet
        answer = broken()
        if role == "independent":
            answer["items"][0]["summary"] = "שתי בקשות לרכש אושרו בכפוף להיתר"
        edit = dict(unit="items/0", index=2, fact=f.amount())
    status = yield "check_draft", answer
    assert status["required"] == [edit["unit"]]
    prompt = yield "submit", f.seal(status)
    assert prompt["feedback"] == status and status["next"] == "revise_draft"
    yield inspect("text")
    status = yield "revise_draft", dict(revision=status["revision"], edits=[edit])
    assert not status["blocked"] and status["checks_left"] == 1
    return f.seal(status)


def test_continuation_same_investigation_each_adapter(src, tmp_path):
    result, stages = both(src, tmp_path, scenario)
    assert result["status"] == "complete"
    for role, stage in stages.items():
        assert stage["redirects"] == [dict(revision=1, audit=f.seal({})["audit"])]
        assert stage["checks"][1]["tool"] == "revise_draft"
        assert stage["checks"][1]["changes"] and stage["first_checked"] != stage["answer"]
        assert result["investigations"][role]["corrections"] == 1
    with responses.workspace(tmp_path / "direct") as db:
        for turn in db.execute("SELECT output FROM turns"):
            stored = json.loads(turn[0])
            assert len(set(stored["turns"])) == 2
            assert stored["evidence"]["draft_checks"] == 2 and stored["evidence"]["revisions"] == 1


def test_interrupted_correction_is_recovered_exactly_once(src, tmp_path):
    api = ScriptedAPI(lose=5, script=scenario)
    with responses.workspace(tmp_path) as db:
        ledger = responses.Ledger(db, api, responses.USD, responses.USD)
        with pytest.raises(TimeoutError):
            legacy.investigate(src, "initial", ledger)
        rid = responses.spending(db)["unknown"][0]["rid"]
        with pytest.raises(ValueError, match="Uncertain"):
            legacy.investigate(src, "initial", ledger)
        assert len(api.creates) == 5 and api.creates[3]["previous_response_id"] == "resp_3"
        assert all(r["tool_choice"] == "required" for r in api.creates[2:5])
        responses.reconcile(db, api, rid, "resp_5")
        stage = legacy.investigate(src, "initial", ledger)
        assert stage["answer"] == f.answer()
        assert stage == legacy.investigate(src, "initial", ledger)
        assert len(api.creates) == len(api.counts) == 6
        assert not responses.spending(db)["unknown"]


def test_stop_before_unaffordable_continuation(src, tmp_path):
    api = ScriptedAPI(script=scenario)
    cap = responses.reserve(1000,32768) + 2 * responses.receipt(f.usage())["cost"]
    with responses.workspace(tmp_path) as db:
        ledger = responses.Ledger(db, api, responses.USD, cap)
        for _ in range(2):
            with pytest.raises(ValueError, match="budget"):
                legacy.investigate(src, "initial", ledger)
        assert len(api.creates) == 3 and len(api.counts) == 4
        assert not responses.spending(db)["unknown"]
    client = ScriptedClient(Agent(scenario))
    with pytest.raises(ValueError, match="credit"):
        direct.interact(client, "/tmp", src, "", {}, contract.READING, lambda *_:None, 0.0001)


@pytest.mark.parametrize("attack", ["stale", "duplicate", "unrelated", "delete", "omit", "condition",
                                    "dependency", "identity", "component", "amount", "context", "repeat", "note"])
def test_only_targeted_edits_survive(src, attack):
    a = broken()
    d, fb = check(src, a)
    row = deepcopy(a["items"][0])
    edit = dict(unit="items/0", record=row)
    if attack == "unrelated":
        edit = dict(unit="items/1",record=row)
    if attack in ("condition", "component", "amount"):
        row["facts"].pop(dict(condition=3, component=0, amount=2)[attack])
        row["facts"].append(f.fact("statement","הצבעה"))
    if attack == "delete":
        row["facts"].clear()
    if attack == "dependency":
        row["depends_on"] = [2]
    if attack == "identity":
        row["ref"] = "002"
    if attack == "context":
        row["type"] = "context"
    if attack == "note":
        row["reason"] = "אני מודע לבעיה בבדיקה"
    if attack == "omit":
        fb = d.check("check_draft", dict(a, items=a["items"][1:]), set(src.text))
    else:
        fb = revise(d, [edit]*(2 if attack=="duplicate" else 1), int(attack!="stale"))
    assert fb["rejected"] and d.value == a and fb["required"] == ["items/0"]
    with pytest.raises(ValueError, match="Correction"):
        d.finish(f.seal({}),set(src.text))
    fb = revise(d,[dict(unit="items/0",index=2,fact=f.amount())],2)
    stage = d.finish(f.seal(fb),set(src.text))
    assert stage["answer"] == f.answer() and stage["first_checked"] == a
    assert drafts.summary(stage)["corrections"] == 1 and len(stage["checks"]) == 3
    with pytest.raises(ValueError):
        d.finish(f.seal(fb),set(src.text))


@pytest.mark.parametrize("outcome", ["ambiguous","alternative","limitation"])
def test_finding_needs_relevant_source_and_never_approves_claim(src,outcome):
    d, fb = check(src,broken())
    note = dict(unit="items/0", outcome=outcome, claim="בית ספר צפון", proof=f.proof(f.TABLE), reason="אין פתרון")
    assert revise(d, [note])["rejected"]
    note["reason"] = "בשורת בית ספר צפון לא מופיע הסכום שצוין בטיוטה ויש לבדוק את הפער"
    status = revise(d,[note],2)
    assert status["blocked"] and d.finish(f.seal(status),set(src.text))["findings"]
    d, _ = check(src,broken())
    status = revise(d,[note])
    assert status["blocked"] and not d.required and status["checks_left"] == 1
    stage = d.finish(f.seal(status),set(src.text))
    assert stage["answer"] == broken()
    assert not validation.units(stage["answer"],src,set(src.text))["items"][2]["error"]
    assert "items:1" in f.result(stage["answer"],src)["blocked"]
    for proof in (f.proof(f.HEADER), f.proof("ציטוט בדוי"), f.proof(f.TABLE,source="visual")):
        d,_ = check(src,broken())
        assert revise(d,[dict(note,proof=proof)])["rejected"]


def test_graceful_exhaustion_does_not_erase_sibling(src,tmp_path):
    def script(role,packet):
        yield inspect()
        value = broken() if role != "adjudication" else dict(resolutions=[f.ruling()])
        status = yield "check_draft",value
        for _ in range(2):
            status = yield "check_draft",value
            assert status["rejected"]
        return f.seal(status)
    result, stages = both(src,tmp_path,script)
    assert [r["id"] for r in result["records"]] == ["a/items:2"]
    assert set(result["blocked"]) == {"items:1"}
    assert all(s["stop"] == "checks_exhausted" and drafts.summary(s)["corrections"] == 0 for s in stages.values())
    with responses.workspace(tmp_path / "direct") as db:
        assert all(json.loads(r[0])["evidence"]["revisions"] == 0 for r in db.execute("SELECT output FROM turns"))


def test_meeting_interpretation_and_ruling_correction(src):
    a = f.answer()
    a["items"][1]["depends_on"] = [1]
    src.text[1] += "\nפרוטוקול ועדה מספר 07"
    a["meeting"].update(authority="ועדת עיריית דוגמה",meeting_type="ועדה",
        proof=[f.proof("עיריית דוגמה"),f.proof("פרוטוקול ועדה מספר 07")])
    b = deepcopy(a)
    b["meeting"]["authority"] = "גוף אחר"
    g = f.ruling("meeting",choice="b",citations=a["meeting"]["proof"])
    before = f.result(a,src,b,[g])
    assert not before["records"] and set(before["blocked"]) == {"meeting","items:1","items:2"}
    assert before["review"]["items:1"]["candidate"] == a["items"][0]
    assert all(before["agenda"].values()) and before["review"]["items:2"]["blocked_by"] == ["items:1","meeting"]
    assert not f.result(a,src)["records"]  # agreement alone cannot confirm an interpretation
    assert not f.result(a,src,picks=[dict(g,proof=g["proof"][:1])])["records"]
    left,right = f.units(a,src),f.units(b,src)
    _,pending = review.compare(left,right)
    d,fb = check(src,dict(resolutions=[g]),pending)
    assert fb["tasks"][0]["section"] == "meeting"
    fixed = dict(g,proof=g["proof"]+[dict(meeting=a["meeting"])])
    status = revise(d,[dict(unit="resolutions/0",record=fixed)])
    assert not status["blocked"]
    after = f.result(a,src,b,[fixed])
    assert len(after["records"]) == 2 and after["meeting"]["interpretations"]["authority"]["citations"] == [2,1]
    for k in ("items:1","items:2"):
        assert before["review"][k]["candidate"] == after["review"][k]["final"]
    for field,value in (("authority","מועצת העיר"), ("issuer","עיריית אחרת"),("number","01")):
        override = dict(g,proof=g["proof"]+[dict(meeting=dict(a["meeting"],**{field:value}))])
        assert not f.result(a,src,b,[override])["records"]


def test_numbered_agenda_and_individual_participant_edits(src):
    a = f.answer()
    src.text[2] += "\nמיכל בר- לב"
    a["participants"] = [dict(name="מיכל בר-לב",role="חברה",attendance="נוכחת",proof=f.proof("מיכל",2))]
    for e in a["agenda"]:
        e["proof"] = f.proof(e["subject"])
    a["meeting"]["issuer"] = "עיריית אחרת"
    d,status = check(src,a)
    root,task,*_ = status["tasks"]
    assert root["section"] == "meeting" and [r["affects"] for r in task["records"]] == [[1],[2]]
    edits = [dict(unit="meeting/0",record=f.answer()["meeting"]),
             dict(unit="participants/0",index=0,proof=f.proof("מיכל בר- לב",2))]
    edits.extend(dict(unit=f"agenda/{i}",index=0,proof=e["proof"]) for i,e in enumerate(f.answer()["agenda"]))
    assert not revise(d,edits)["blocked"]
    assert d.value["items"]==a["items"]
    row=d.value["participants"][0]
    assert row["proof"]["quote"]=="מיכל בר- לב"
    assert validation.unit("participants",dict(row,name="מיכל בר-לוי"),src,set(src.text))["error"]


def test_name_and_title_have_separate_hyphens(src):
    line = "מיכל בר- לב- חברת ועדה"
    src.text[2] += "\n" + line
    row = dict(name="מיכל בר-לב", role="חברת ועדה", attendance="נוכחת", proof=f.proof(line, 2))
    checked = validation.unit("participants", row, src, set(src.text))
    assert not checked["error"] and checked["normalized"] == ["name"]
    assert checked["value"]["proof"]["quote"] == line
    for name in ("מיכל בר", "לב", "מיכל בר-לבי"):
        assert validation.unit("participants", dict(row, name=name), src, set(src.text))["error"]


def test_distinct_heading_parts_require_all_attestations(src):
    a = f.answer()
    src.text[1] = src.text[1].replace(f.HEADER, "עיריית\nדוגמה\nישיבת ועדה מספר 07 ביום 5/5/25")
    parts = [f.proof(x) for x in ("עיריית", "דוגמה", "ישיבת ועדה מספר 07")]
    a["meeting"]["dates"][1]["proof"] = f.proof("ביום 5/5/25")
    a["meeting"].update(meeting_type="ועדה", authority="ועדת עיריית דוגמה", proof=parts)
    g = f.ruling("meeting", citations=parts)
    result = f.result(a, src, picks=[g])
    assert len(result["records"]) == 2
    assert result["meeting"]["interpretations"]["issuer"]["citations"] == [1, 2]
    assert result["meeting"]["interpretations"]["authority"]["citations"] == [3, 1, 2]
    assert not f.result(a, src, picks=[dict(g, proof=parts[1:])])["records"]


def test_invented_condition_prior_outcome_and_missing_restriction(src):
    a=f.answer()
    original=deepcopy(a)
    a["items"][0]["facts"][3]["value"]="רק באישור בית המשפט"
    assert not any(r["id"].endswith(":1") for r in f.result(a,src,picks=[f.ruling()])["records"])
    a["items"][0]["facts"].pop(3)
    assert "items:1" in f.result(original,src,a,[f.ruling()])["blocked"]
    a["items"][0]["type"]="ratified"
    a["items"][0]["facts"].pop()
    assert "items:1" in f.result(a,src)["blocked"]
    a["items"][0]["facts"].append(f.fact("reference","08"))
    assert "items:1" in f.result(a,src,picks=[f.ruling()])["blocked"]
    assert len(f.result(a,src,picks=[f.ruling(citations=[f.proof(f.PRIOR,2)])])["records"])==2


def test_same_amount_wrong_heading_and_multiplier(src):
    src.text[1] = "מיזם 301\nתקציב 800,000\nמיזם 402\nתקציב 800,000\nאומדן 200 × 1000"
    quotes=[f.proof(q) for q in ("מיזם 301\nתקציב 800,000","מיזם 402\nתקציב 800,000")]
    a=f.amount("800,000",owner="מיזם 301",stage="תקציב",basis=dict(citation=1,context=[]))
    assert validation.amount(a,quotes,src)[0]==800000
    with pytest.raises(ValueError):
        validation.amount(a,list(reversed(quotes)),src)
    with pytest.raises(ValueError):
        validation.amount(f.amount("200",scale="1000000"),[f.proof("אומדן 200 × 1000")],src)
    with pytest.raises(ValueError):
        validation.amount(f.amount("200"),[f.proof("אומדן 200")],src)
    del a["basis"]
    with pytest.raises(ValueError):
        validation.amount(a, quotes[1:], src)
    src.text[1] = "מרכז צפון\nהקצבה 800,000\nמרכז דרום\nהקצבה 800,000"
    a.update(owner="מרכז דרום", stage="הקצבה")
    assert validation.amount(a, [f.proof("מרכז דרום\nהקצבה 800,000")], src)[0] == 800000
    with pytest.raises(ValueError):
        validation.amount(a, [f.proof("מרכז צפון\nהקצבה 800,000")], src)


def test_inspection_expands_coverage_before_targeted_ruling(src):
    a, b = f.answer(), broken()
    _, pending = review.compare(f.units(a, src), f.units(b, src))
    d = drafts.Draft(src, contract.RULING, dict(disputes=pending), "adjudication")
    fb = d.check("check_draft", dict(resolutions=[f.ruling()]), {1})
    assert fb["blocked"] and d.history[0]["seen"] == [1]
    with pytest.raises(ValueError, match="stale"):
        d.finish(f.seal(fb), {1, 2})
    fb = d.check("revise_draft", dict(revision=1, edits=[
        dict(unit="resolutions/0", record=f.ruling(choice="a"))]), {1, 2})
    assert not fb["blocked"] and not fb.get("rejected")
    assert d.finish(f.seal(fb), {1, 2})["images"] == [1, 2]


def test_tool_ceiling_keeps_last_checked_work_in_both_adapters(src, tmp_path, monkeypatch):
    def script(role, packet):
        yield inspect()
        value = broken() if role != "adjudication" else dict(resolutions=[f.ruling()])
        return f.seal((yield "check_draft", value))
    monkeypatch.setattr(legacy, "MAX_CALLS", 2)
    monkeypatch.setattr(direct.pipeline, "MAX_CALLS", 2)
    result, stages = both(src, tmp_path, script)
    assert [r["id"] for r in result["records"]] == ["a/items:2"]
    assert all(s["stop"] == "investigation_limit_reached" and not s["redirects"] for s in stages.values())


def test_repeated_premature_seals_stop_without_clearing_issues(src, tmp_path):
    def script(role, packet):
        yield inspect()
        value = broken() if role != "adjudication" else dict(resolutions=[f.ruling()])
        status = yield "check_draft", value
        for _ in range(2):
            again = yield "submit", f.seal(status)
            assert again["feedback"]["required"] and again["feedback"]["checks_left"] == 2
        return f.seal(status)
    result, stages = both(src, tmp_path, script)
    assert set(result["blocked"]) == {"items:1"}
    assert len(result["records"]) == 1
    assert all(s["stop"] == "continued_submission_refused" and len(s["redirects"]) == 2
               and not drafts.summary(s)["corrections"] for s in stages.values())
