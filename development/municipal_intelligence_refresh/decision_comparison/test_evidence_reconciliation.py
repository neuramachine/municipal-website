"""Two scripted transports, two generated municipalities and multiple layouts."""
from contextlib import closing
from copy import deepcopy
import json

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import test_legacy as legacy
from development.municipal_intelligence_refresh.decision_hebrew import test_pipeline as f
from . import Source, direct, encode, replay, responses
from .test_investigation import Agent, ScriptedAPI, ScriptedClient, inspect


THRESHOLD = "יותר מ־3 נרשמים וגם מעל 12%"
BASE = "בהשוואה לרישום בתחילת השנה"
TIME = "עד סוף יוני"
RULE = "המועצה אישרה החזר אגרה רק בירידה של "+THRESHOLD+", "+BASE+", "+TIME+"."
EXCEPT = "למעט מסגרות פרטיות"
POPULATION = "בכל המסגרות שבהן התפוסה נמוכה מ־65% ביחס לדוח האחרון"
VISIT = EXCEPT+", הומלצו ביקורות חוזרות "+POPULATION+"."
REFUSAL = "לא אושר שינוי תעריף."
CITE = "הפניה לפרוטוקול מועצת העיר מספר 71/36."
FULL = "המזכירות מסרה למבקשת העתק ובו "+CITE
CONDITION = "בכפוף לאישור ועדת התקציב"
DECISION = "אושר עדכון הקצאת הספורט "+CONDITION+"."
BUDGET = "הוצע שינוי בתקציב הספורט בסך 2 אלפי שקלים."
STRAY = "הוצע שינוי בתקציב החינוך בסך 2 אלפי דולר."
BRIDGE = "בעקבות שינוי זה חושבה ההקצאה לכל אגודה לפי הטבלה שלהלן."
OWNER = "אגודת הגבעה"
HEADINGS = ["מוסד","קודם לשנת 2027","שינוי","סה״כ לשנת 2027"]
VALUES = ["7,200", "1,800", "9,000"]
SUBJECTS = ["החזר אגרה", "ביקורות חוזרות", "שינוי תעריף", "הקצאת הספורט"]
FOLLOW = "אם תתקבל בקשה נוספת, המזכירות תעביר אותה לבדיקה."
WRITTEN = "הוצע שינוי בתקציב הספורט בסך אלפיים שקלים."


def example(second=False, variant=False):
    separator = "\t" if variant else " | "
    header = f.HEADER.replace("עיריית דוגמה", "עיריית גבעות") if variant else f.HEADER
    table = separator.join(HEADINGS) + "\n" + separator.join([OWNER, *VALUES])
    decision = ("העדכון " + CONDITION + ".\nאושר עדכון הקצאת הספורט.") if variant else DECISION
    budget = WRITTEN if variant else BUDGET
    pages = [header + "\n" + f.ISSUED + "\n" + "\n".join(SUBJECTS),
             "\n".join([RULE, VISIT, FULL, REFUSAL + " " + FOLLOW, STRAY, budget, BRIDGE]),
             "\n".join([decision, table] if variant else [table, decision])]
    data = f.answer()
    meeting = data["meeting"]
    meeting["issuer"] = header.split(" מועצת")[0]
    meeting["proof"][0]["quote"] = meeting["dates"][1]["proof"]["quote"] = header
    data["agenda"] = [dict(subject=s, ref=None, proof=f.proof(s), reason="נושא בסדר היום") for s in SUBJECTS]

    def item(n, summary, citations, facts, kind="approved", **extra):
        return dict(data["items"][1], positions=[n], ref=None, type=kind, subject=SUBJECTS[n-1],
                    summary=summary, proof=citations, facts=facts, **extra)

    rule = ([f.fact("condition", THRESHOLD), f.fact("reference", BASE)] if second
            else [f.fact("condition", THRESHOLD + ", " + BASE)])
    amount = f.amount("אלפיים" if variant else "2", number="2000" if variant else "2",
                      scale="1" if variant else "1000", currency="שקלים", owner="תקציב הספורט",
                      stage="הצעת תקציב", period=None, vat=None)
    amounts = [f.amount(v, vat=None, owner=OWNER, currency="שקלים", period="2027",
                        part="total" if i == 2 else "line", group="הקצאה",
                        stage=["בסיס", "תוספת מותנית", "סכום חדש"][i])
               for i, v in enumerate(VALUES)]
    evidence = [f.proof(budget + "\n" + BRIDGE, 2), f.proof(pages[2], 3)]
    if second:
        evidence = [f.proof(budget, 2), f.proof(BRIDGE, 2), f.proof(table, 3), f.proof(decision, 3)]
        amounts[1]["owner"] = "אגודת העמק"
    money = [f.fact("condition", "נדרש אישור ועדת התקציב" if second else CONDITION), amount, *amounts]
    rejection = f.proof(REFUSAL if second else REFUSAL + " " + FOLLOW, 2)
    data["items"] = [
        item(1, RULE, [f.proof(RULE, 2)], rule + [f.fact("period", TIME)]),
        item(2, VISIT, [f.proof(VISIT, 2)], [f.fact("exception", EXCEPT)], "recommended",
             gaps=["לא צוין מועד הביקורת"]),
        item(3, REFUSAL, [rejection], [], "rejected"),
        item(3, FOLLOW, [f.proof(FOLLOW, 2)], [f.fact("organization", "המזכירות"),
            f.fact("condition", "אם תתקבל בקשה נוספת")], "referred"),
        item(4, DECISION, evidence, money)]
    if not second:
        data["items"][2]["subject"] = "בקשה לשינוי תעריף האגרה"
    return pages, data


def conversation(role, packet, variant=False):
    yield inspect()
    _, a = example(False, variant)
    _, b = example(True, variant)
    if role == "adjudication":
        disputed = packet["disputes"]["items"]
        assert set(disputed["a"]) == set(disputed["b"]) == {"1", "3", "5"}
        corrected = deepcopy(b["items"][4])
        corrected["facts"][0]["support"] = dict(citations=[4], reason="סעיף ההחלטה מתנה את העדכון באישור ועדת התקציב")
        corrected["facts"][-2]["owner"] = OWNER
        corrected["reason"] = "הטבלה מפרטת את ההקצאה לאגודה בשקלים וההחלטה מותנית באישור"
        answer = dict(resolutions=[
            f.ruling(citations=[f.proof(RULE, 2)]),
            f.ruling(a=[3], b=[3], choice="a", citations=[f.proof(REFUSAL, 2)]),
            f.ruling(a=[5], b=[5], items=[corrected], citations=corrected["proof"])])
    else:
        assert set(packet) == {"source", "limits"} and "SECRET" not in encode(packet)
        answer = b if role == "independent" else a
        if role == "initial":
            bad = deepcopy(a)
            bad["items"][4]["facts"][-1]["number"] = "9001"
            response = yield "check_draft", bad
            assert "facts/4" in response["blocked"]["items/4"]
            yield inspect("text", 2, 2)
            yield inspect("image", 3, 1, box=[5, 5, 990, 700])
    response = yield "check_draft", answer
    assert not response["blocked"], response
    return f.seal(response)


def both(src, tmp, script):
    api = ScriptedAPI(script=script)
    doc = src.info["document"]
    with responses.workspace(tmp / "api") as db:
        ledger = responses.Ledger(db, api, responses.USD, responses.USD)
        result = legacy.run_document(src, ledger, tmp / "api" / doc)
        count = len(api.creates)
        assert legacy.run_document(src, ledger, tmp / "api" / doc) == result
        assert len(api.creates) == len(api.counts) == count
        assert not responses.spending(db)["unknown"]
    final, stages = replay.saved_api(src, tmp)
    assert final == result and len({s["receipt"] for s in stages.values()}) == 3
    agent = Agent(script)

    def call(source, *args):
        return direct.interact(ScriptedClient(agent), "/tmp", source, *args)

    with responses.workspace(tmp / "direct") as db:
        sessions = direct.Sessions(db, 20, call)
        initial, other = legacy.baseline(src, sessions, tmp)
        assert legacy.baseline(src, sessions, tmp) == (initial, other)
        assert json.loads((tmp / "direct.json").read_text())["final"] == other
    assert agent.traces == api.agent.traces
    for key in ("status", "records", "blocked", "review", "issues", "investigations"):
        assert other[key] == result[key]
    return result, stages


@pytest.mark.parametrize("variant", [False, True])
def test_complete_pipeline(tmp_path, variant):
    pages, _ = example(variant=variant)
    with closing(Source("b" if variant else "a", *f.synthetic_catalogue(tmp_path, pages))) as src:
        result, stages = both(src, tmp_path, lambda *args: conversation(*args, variant))
    assert result["status"] == "complete" and not result["human_review"]
    assert result["investigations"]["initial"]["corrections"] == 1
    assert stages["initial"]["first_checked"]["items"][4]["facts"][-1]["number"] == "9001"
    rule, visit, reject, follow, allocation = result["records"]
    assert [f["kind"] for f in rule["facts"]] == ["condition", "reference", "period"]
    assert visit["gaps"] and reject["type"] == "rejected" and follow["type"] == "referred"
    assert reject["positions"] == follow["positions"] == [3]
    assert reject["subject"] != SUBJECTS[2] and reject["proof"][0]["quote"].endswith(FOLLOW)
    condition, proposal, base, increase, total = allocation["facts"]
    assert condition["value"] == "נדרש אישור ועדת התקציב" and allocation["type"] == "approved"
    assert allocation["summary"] and allocation["operative"] is None
    assert proposal["value"] == ("אלפיים" if variant else "2")
    assert int(proposal["number"]) * int(proposal["scale"]) == 2000
    assert increase["owner"] == OWNER and increase["currency"] == "שקלים"
    assert int(base["number"]) + int(increase["number"]) == int(total["number"]) == 9000
    assert [p["page"] for p in allocation["proof"]] == [2, 2, 3, 3]
    assert result["review"]["items:5"]["independent"]["value"]["facts"][-2]["owner"] != OWNER


@pytest.mark.parametrize("variant", [False, True])
@pytest.mark.parametrize("repair", [False, True])
def test_visual_feedback_in_both_transports(tmp_path, variant, repair):
    pages, data = example(variant=variant)
    # One vote spans a budget paragraph and the next page's decision and table.
    money = data["items"][-1]
    money["proof"] = [f.proof(BRIDGE, 2, "visual"), f.proof(pages[1].splitlines()[-2], 2, "visual"),
                      f.proof(pages[2], 3, "visual")]
    witness = deepcopy(data)
    witness["items"][-1]["proof"] = [f.proof(pages[1].splitlines()[-2], 2, "visual"),
                                      f.proof(pages[2], 3, "visual")]

    def script(role, packet):
        yield inspect()
        if role != "adjudication":
            assert "disputes" not in packet
            value = data if role == "initial" else witness
        else:
            assert set(packet["disputes"]) == {"items"}
            pick = f.ruling(a=[5], b=[5], choice="a", citations=[f.proof(RULE, 2)])
            value = dict(resolutions=[pick])
            response = yield "check_draft", deepcopy(value)
            issues = response["citation_issues"]["resolutions/0"]
            assert [i["page"] for i in issues] == [2, 2, 3]
            for index, issue in enumerate(issues):
                assert issue["path"] == f"disputes/items/a/5/value/proof/{index}"
                assert issue["quote"] == money["proof"][index]["quote"]
                assert issue["repair"] and issue["code"] == "attestation"
            # The scripted reviewer has the fixture's original evidence, separate from feedback.
            yield inspect(page=2, count=2)
            pick["proof"] = deepcopy(money["proof"])
            if not repair:
                pick["proof"][-1]["page"] = 2
        feedback = yield "check_draft", value
        if role == "adjudication" and not repair:
            assert [i["page"] for i in feedback["citation_issues"]["resolutions/0"]] == [3]
            feedback = yield "check_draft", value
            assert feedback["rejected"] and not feedback["checks_left"]
        else:
            assert not feedback["blocked"] and "citation_issues" not in feedback
        return f.seal(feedback)

    with closing(Source("b" if variant else "a", *f.synthetic_catalogue(tmp_path, pages))) as src:
        final, stages = both(src, tmp_path, script)
    assert len(stages["adjudication"]["checks"]) == (2 if repair else 3)
    assert len(final["records"]) == (5 if repair else 4)
    if repair:
        assert not final["blocked"] and final["records"][-1]["proof"] == money["proof"]
    else:
        assert set(final["blocked"]) == {"items:5"} and final["agenda"]["agenda:4"]
        assert len(final["review"]["items:5"]["adjudication"]["citation_issues"]) == 1


def test_beer_sheva_saved_fragments(tmp_path):
    """Exercise transport with saved AI text only. No fresh labels or historical scoring."""
    runs = f.HERE.parents[2] / "runs"
    batch = runs / "decision-hebrew-live-v16/hebrew/a7b7fca09a8e2ba1"
    if not (batch / "api/ledger.sqlite3").is_file() or not f.CORPUS.exists():
        pytest.skip("Archived Beer Sheva source unavailable")
    comparison = replay.load(batch.parents[1] / "comparison.json")
    assert comparison["failure"]["differing_character_positions"] == [32]
    reference = replay.load(runs / "decision-hebrew-evaluation-v14/reference.json")["actions"]
    with closing(Source("doc-e12027ea5d36aa506937")) as src:
        saved, stages = replay.saved_api(src, batch)
        assert saved["status"] == "partial" and len(saved["records"]) == 4
        assert f.drafts.initial_reading(stages["initial"]) == stages["initial"]["first_checked"]
        assert f.drafts.summary(stages["initial"])["corrections"] == 4
        original = deepcopy(stages)
        a, b = [stages[r]["answer"] for r in ("initial", "independent")]
        assert a["items"][3]["subject"] != b["items"][3]["subject"]
        assert a["items"][3]["proof"][0] == b["items"][3]["proof"][0]
        choices = {r["id"]: r for r in stages["adjudication"]["answer"]["resolutions"]}
        assert choices["items:4"]["choose"] == "a"
        assert choices["items:6"]["choose"] == "unable_to_judge"

        # Project just the last two agenda topics. Both scripted readers use the same
        # saved summary so only the historical differences in detail are exercised.
        def fragment(reader):
            rows = []
            for i, old in enumerate(reader["items"][3:], 4):
                ref = reference["r" + str(i)]
                facts = []
                for fact in old["facts"]:
                    if fact["kind"] == "amount":
                        money = {k: fact[k] for k in f.amount()}
                        if fact.get("stage_code") == "budget":
                            money["value"] = fact["number"]
                        facts.append(money)
                    elif fact["kind"] in ("condition", "statement", "organization", "implementation"):
                        facts.append({k: fact[k] for k in ("kind", "role", "value")})
                row = {k: old[k] for k in f.contract.ITEM["properties"]}
                row.update(facts=facts, summary=ref["decision"], reason=row["reason"] or ref["reason"],
                           positions=[row["positions"][0] - 1])
                rows.append(row)
            return dict(meeting=a["meeting"], agenda=a["agenda"][1:], participants=[], items=rows)

        first, second = fragment(a), fragment(b)
        resolutions = [f.ruling("meeting", choice="a", citations=list(f.review.proofs(a["meeting"])))]
        for section in ("agenda", "items"):
            for n, row in enumerate(first[section], 1):
                source_id = f"{section}:{n + (1 if section == 'agenda' else 3)}"
                # Exercise the explicit supported finding from v14 on the table,
                # retaining the separate v16 abstention in its original file.
                support = source_id == "items:6"
                pick = f.ruling(section, [n], [n], "b" if support else "a",
                                list(f.review.proofs(second[section][n-1] if support else row)))
                pick["reason"] = reference["r6"]["reason"] if support else choices[source_id]["reason"]
                resolutions.append(pick)

        def script(role, packet):
            yield inspect(count=2)
            answer = {"initial": first, "independent": second,
                      "adjudication": {"resolutions": resolutions}}[role]
            feedback = yield "check_draft", answer
            assert not feedback["blocked"], feedback
            return f.seal(feedback)

        result, _ = both(src, tmp_path, script)
        assert stages == original
        rejection, followup, theatre = result["records"]
        assert rejection["subject"] == a["items"][3]["subject"]
        assert (rejection["type"], followup["type"]) == ("rejected", "referred")
        assert [x["number"] for x in theatre["facts"] if x.get("part")] == ["4523440", "1500000", "6023440"]
        assert any("ועדת כספים" in x["value"] for x in theatre["facts"] if x["kind"] == "condition")
        resolutions[-1].update(choose="unable_to_judge", reason=choices["items:6"]["reason"])
        held = f.result(first, src, second, resolutions, seen=[1, 2])
        assert held["review"]["items:3"]["result"] == "unable_to_judge" and len(held["records"]) == 2
