"""Controlled source corrections. No credentials, real provider calls or retrospective scoring."""
from copy import deepcopy
import json

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import (
    drafts, money, test_pipeline as f, validation,
)
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import contract, direct, responses
from .test_comparison import Client
from .test_evidence_reconciliation import both
from .test_investigation import inspect


@pytest.mark.parametrize("printed", ["- 1,200.50", "−1,200.50", "﹣ 1,200.50", "－1,200.50",
                                     "\u200f−\u200e 1,200.50", "1,200.50 -"])
def test_sign_context_and_wrong_row(src, printed):
    src.text[1] = "הוצאות 1,200.50\nהכנסות " + printed
    lines = [f.proof(line) for line in src.text[1].splitlines()]
    revenue = f.amount(printed, number="-1200.50", stage="הכנסות")
    expense = f.amount("1,200.50", stage="הוצאות")
    validation.facts([revenue, expense], lines, src)
    assert lines[1]["quote"].endswith(printed)
    for proof in ([lines[1]], [lines[0]], lines, [f.proof("1,200.50")]):
        with pytest.raises(ValueError):
            validation.amount(dict(expense, stage="הכנסות"), proof, src)
    with pytest.raises(ValueError):
        validation.amount(dict(revenue, basis=dict(citation=1, context=[2])), lines, src)
    with pytest.raises(ValueError):
        validation.facts([expense, dict(expense, stage="הכנסה נטו")], lines, src)


def test_signed_token_requires_complete_evidence(src):
    src.text[1] = "אומדן – 3,500\nתוספת ＋ 3,500\n− 3,500\n- 3,500.01"
    for line, literal, number in zip(src.text[1].splitlines(),
            ("3,500", "＋ 3,500", "−3,500", "- 3,500.01"), ("3500", "3500", "-3500", "-3500.01")):
        stage = "אומדן" if literal == "3,500" else "תוספת" if literal.startswith("＋") else "הפרש"
        validation.amount(f.amount(literal, number=number, stage=stage), [f.proof(line)], src)
    for bad in ("+ -3,500", "- 3,50", "3,500.01.5", "1 000", "3,500 + -"):
        with pytest.raises(ValueError):
            money.parse(bad)
    src.text[1] = "סך - 3,500"
    with pytest.raises(ValueError):
        validation.amount(f.amount("3,500"), [f.proof("3,500", source="visual")], src)


def test_matching_unsigned_cell_alone_cannot_establish_attribution(src):
    src.text[1] = "900,000\nסכום אחר\n900,000 -"
    positive = f.amount("900,000", stage="יתרה מעודכנת")
    with pytest.raises(ValueError):
        validation.amount(positive, [f.proof("900,000")], src)
    with pytest.raises(ValueError):
        validation.facts([positive], [f.proof("900,000"), f.proof("- 900,000", source="visual")], src)
    with pytest.raises(ValueError):
        validation.amount(f.amount("900,000", scale="1000"), [f.proof("900,000")], src)


def test_repeated_values_need_their_own_context(src):
    src.text[1] = "מרכז צפון 2025 2.5 מיליון\nמרכז דרום 2025 2.5 מיליון"
    quotes = [f.proof(t) for t in src.text[1].splitlines()]
    amounts = [f.amount("2.5", scale="1000000", stage="אומדן בקירוב", owner=owner, period="2025",
                        basis=dict(citation=n, context=[]))
               for n, owner in enumerate(("מרכז צפון", "מרכז דרום"), 1)]
    validation.facts(amounts, quotes, src)
    with pytest.raises(ValueError):
        validation.facts(amounts, quotes[::-1], src)
    with pytest.raises(ValueError):
        validation.amount(f.amount("2.5"), [f.proof("2.5")], src)


@pytest.mark.parametrize("field", ["owner", "stage", "period"])
def test_equal_positive_amount_in_another_row_is_not_evidence(src, field):
    src.text[1] = "מרכז צפון קודם 2024 1,200\nמרכז דרום מתוקן 2025 1,200"
    quotes = [f.proof(line) for line in src.text[1].splitlines()]
    claim = f.amount(owner="מרכז דרום", stage="מתוקן", period="2025")
    validation.facts([claim], quotes[1:], src)
    claim[field] = dict(owner="מרכז צפון", stage="קודם", period="2024")[field]
    with pytest.raises(ValueError, match=field):
        validation.facts([claim], quotes[1:], src)


@pytest.mark.parametrize("field,value", [("owner", "מוסד אחר"), ("stage", "שולם"), ("period", "2030"),
                                          ("scale", "1000"), ("number", "-1200"), ("currency", "דולר")])
def test_unwitnessed_financial_revision_is_local(src, field, value):
    initial, other = f.answer(), f.answer()
    other["items"][0]["subject"] = "בקשה"
    row = deepcopy(other["items"][0])
    row["facts"][2][field] = value
    result = f.result(initial, src, other, [f.ruling(items=[row])])
    assert set(result["blocked"]) == {"items:1"}
    assert result["agenda"]["agenda:1"]
    assert result["records"][0]["id"].endswith("items:2")
    draft = drafts.Draft(src, contract.READING, {}, "initial")
    assert not draft.check("check_draft", initial, set(src.text))["blocked"]
    other["items"][0] = row
    assert draft.check("check_draft", other, set(src.text))["rejected"]
    assert draft.value == initial
    assert validation.units(other, src, set(src.text), initial)["items"][1]["error"]


@pytest.mark.parametrize("change", ["condition", "association", "ref", "fabricated"])
def test_protected_claims(src, change):
    first, second = f.answer(), f.answer()
    second["items"][0]["subject"] = "בקשה"
    row = deepcopy(second["items"][0])
    if change == "condition":
        row["facts"].pop(3)
    elif change == "association":
        row["positions"] = [2]
    elif change == "ref":
        row["ref"] = "99"
    else:
        row["proof"].append(f.proof("ציטוט בדוי"))
    assert "items:1" in f.result(first, src, second, [f.ruling(items=[row])])["blocked"]


def edit(path, anchor, quote, page=1, source="text"):
    return dict(replace=path, anchor=anchor, evidence=f.proof(quote, page, source))


def test_both_transports_group_structure_and_bind_only_selected_correction(src, tmp_path):
    initial, other = f.answer(), f.answer()
    initial["agenda"][0]["proof"] = f.proof("רכש שנתי")
    other["agenda"][0]["proof"] = f.proof("01 רכוש שנתי", source="visual")
    saved = deepcopy(initial)
    def script(role, packet):
        yield inspect()
        if role == "adjudication":
            group = f.ruling("agenda", choice="a", citations=[f.proof("01 רכש שנתי")])
            item = f.ruling(choice="a")
            answer = dict(resolutions=[group, item])
            feedback = yield "check_draft", answer
            assert "resolutions/0" in feedback["blocked"]
            group["proof"] = [edit("proof", "רכש שנתי", "01 רכש שנתי")]
        else:
            assert "disputes" not in packet
            answer = initial if role == "initial" else other
            bad = deepcopy(answer)
            bad["meeting"]["dates"][0]["proof"] = [f.proof(f.ISSUED)]
            bad["participants"] = [dict(name="אדם", role="חבר", attendance="נוכח", proof=[])]
            bad["agenda"][0]["proof"] = dict(page=1, quote="רכש שנתי", mode="text")
            bad["items"][0]["facts"][2]["number"] = 1200
            feedback = yield "check_draft", bad
            assert feedback["invalid"] and feedback["checks_left"] == 2
            errors = feedback["structure"]
            assert {p.split("/")[1] for e in errors for p in e["paths"]} == set(contract.SECTIONS)
            assert {e["code"] for e in errors} == {"type", "missing", "unexpected"}
            assert "text | visual" in str(errors) and "proof" in feedback["guidance"]
        feedback = yield "check_draft", answer
        if role == "adjudication":
            assert not feedback["blocked"]
        elif feedback["blocked"]:
            assert feedback["checks_left"] == 1
            feedback = yield "check_draft", answer
            assert feedback["rejected"] and feedback["checks_left"] == 0
        return f.seal(feedback)
    final, stages = both(src, tmp_path, script)
    assert final["status"] == "complete" and len(final["records"]) == 2
    unit = final["review"]["agenda:1"]
    assert unit["affects"] == ["items:1"] and unit["result"] == "corrected"
    assert unit["final"]["proof"]["quote"] == "01 רכש שנתי"
    assert initial == saved == stages["initial"]["answer"]


@pytest.mark.parametrize("bad", ["fabricated", "unwitnessed", "page", "anchor", "ref", "duplicate", "wrong_field"])
def test_bad_evidence_edits_do_not_repair_or_reassign(src, bad):
    a, b = f.answer(), f.answer()
    a["agenda"][0]["proof"] = f.proof("רכש שנתי")
    change = edit("proof", "רכש שנתי", "01 רכש שנתי")
    if bad in ("fabricated", "unwitnessed"):
        change["evidence"].update(quote="01 רכש שנתי מומצא", source="visual" if bad == "unwitnessed" else "text")
    elif bad == "page":
        change["evidence"]["page"] = 2
    elif bad == "anchor":
        change["anchor"] = "תכנית"
    elif bad == "ref":
        change["evidence"]["quote"] = "רכש שנתי"
    elif bad == "wrong_field":
        change["replace"] = "subject"
    ruling = f.ruling("agenda", choice="a", citations=[change] * (2 if bad == "duplicate" else 1))
    final = f.result(a, src, b, [ruling, f.ruling(choice="a")])
    assert "agenda:1" in final["blocked"] and "items:1" in final["blocked"]
    assert len(final["records"]) == 1


def test_participant_and_meeting_proof_corrections(src):
    a, b = f.answer(), f.answer()
    src.text[1] += "\nמשתתפת דנה"
    for data in (a,b):
        data["participants"] = [dict(name="דנה", role="חברה", attendance="נוכחת", proof=f.proof("משתתפת דנה"))]
    a["participants"][0]["proof"] = f.proof("משתתפת")
    a["meeting"]["proof"][0] = f.proof("עיריית דוגמה")
    picks = [f.ruling("participants", choice="a", citations=[edit("proof", "משתתפת", "משתתפת דנה")]),
             f.ruling("meeting", choice="a", citations=[edit("proof/0", "עיריית דוגמה", f.HEADER)])]
    final = f.result(a, src, b, picks)
    assert final["status"] == "complete"
    assert final["review"]["participants:1"]["final"]["name"] == "דנה"


def test_unexpected_operation_is_blocked_and_diagnosed_without_payload(src, tmp_path):
    client = Client()
    client.pending = [dict(method="item/started", params=dict(threadId="t", turnId="u",
        item=dict(type="commandExecution", command="PRIVATE", env={"token": "CREDENTIAL"})))]
    with responses.workspace(tmp_path) as db:
        def call(source, *args):
            return direct.interact(client, "/tmp", source, *args)
        session = direct.Sessions(db, 10, call)
        with pytest.raises(ValueError, match="Unrelated Codex operation"):
            session.ask(src, "reference.independent", "instructions", {}, contract.READING)
        events = [row[0] for row in db.execute("select raw from events")]
        assert all("PRIVATE" not in raw and "CREDENTIAL" not in raw for raw in events)
        result, = direct.rows(db)
        assert result["state"] == "failed" and result["partial_usage"] is None
        assert result["rejection"] == dict(operation="commandExecution", role="reference.independent",
            stage="item/started", reason="operation_not_allowed", usage_updates=0, accounting="incomplete")
        with pytest.raises(ValueError, match="Unreconciled"):
            session.ask(src, "different", "instructions", {}, contract.READING)
