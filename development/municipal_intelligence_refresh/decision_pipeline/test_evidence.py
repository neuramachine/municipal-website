"""Invented proceedings, scripted responses and real Desk gates. No inference."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

import batches
import contract
import decision_models as models
import decision_transfer as tx
import store
from test_decision_transfer import DECISIONS, Example, PAGE, READ, READING


def continuation():
    reading, agenda = deepcopy(READING), deepcopy(DECISIONS)
    start, end = "Request 0411 was approved", "subject to funding."
    reading["pages"][0]["english"] = PAGE + "\n" + start
    reading["pages"].append(dict(page=2, english=end, source_date=None, blocked=False,
                                 reason="Continuation of the last sentence of page 1."))
    agenda.update(pages_seen=[1, 2], coverage="Two requests on page 1. Second concludes on page 2.")
    first, second = agenda["items"]
    first.update(title="Request 0410", summary="Request 0410 was approved.",
                 proof=[dict(page=1, quote="Request 0410 was approved.")])
    second.update(title="Request 0411", summary=start + "\n" + end,
                  reason="The approval sentence continues onto page 2.",
                  proof=[dict(page=1, quote=start), dict(page=2, quote=end)])
    second["facts"][0]["proof"] = 1
    return reading, agenda


def pick(value):
    return dict(choose="corrected", value=value, reason="Checked the operative passages", uncertainty="")


def blocked(f, message):
    with store.connect(f.work) as db:
        assert message in db.execute("select note from issues where blocking").fetchone()[0]
        assert not db.execute("select 1 from records").fetchone()
        assert not db.execute("select 1 from meta where name='register_seal'").fetchone()
    with pytest.raises(ValueError):
        tx.export(f.work)


def test_continuation_export(tmp_path):
    reading, agenda = continuation()
    f = Example(tmp_path, reading)
    assert f.finish(agenda) == "done"
    path = Path(tx.export(f.work)["file"])
    assert tx.validate(f.work, path)["valid"]
    a, b = json.loads(path.read_bytes())["decisions"]
    assert a["register_id"] != b["register_id"]
    assert [p["page"] for p in a["proof"]] == [1]
    assert [p["page"] for p in b["proof"]] == [1, 2]
    fact, = b["facts"]
    assert fact["kind"] == "condition" and fact["proof"] == 1
    assert fact["value"] in b["proof"][1]["english_quote"] and fact["value"] in b["content"]


@pytest.mark.parametrize("change", ["split", "merge", "omit", "drop condition", "change action", "move"])
def test_adjudication_cannot_lose_evidence(tmp_path, change):
    reading, initial = continuation()
    f = Example(tmp_path, reading)
    other = deepcopy(initial)
    a, b = other["items"]
    if change in ("split", "merge"):
        if change == "split":
            other["items"].append(dict(b, ref=None, proof=b["proof"][1:], facts=[],
                                       summary=b["proof"][1]["quote"]))
        else:
            other["items"] = [dict(a, proof=a["proof"] + b["proof"])]
        key, value, issue = "agenda", other["items"], "split, merge or omission"
    else:
        key, value = "2", b
        issue = "operative scope"
        if change == "omit":
            b.update(facts=[], proof=b["proof"][:1], summary=b["proof"][0]["quote"])
        if change == "drop condition":
            b["facts"] = []
            issue = "Missing or changed condition"
        if change == "change action":
            b.update(type="discussed")
            issue = "Unconfirmed action"
        if change == "move":
            b["facts"] = []
            b["proof"].reverse()
            b["summary"] = "\n".join(p["quote"] for p in b["proof"])
            issue = "out of order"
    assert f.finish(initial, other) == "resolve_extract"
    assert f.send("resolve_extract", dict(resolutions={key: pick(value)})) == "hold"
    blocked(f, issue)


def test_agreed_missing_page_cannot_pass(tmp_path):
    reading, agenda = continuation()
    f = Example(tmp_path, reading)
    b = agenda["items"][1]
    b.update(facts=[], summary=b["proof"][0]["quote"])
    assert f.finish(agenda) == "hold"  # even a loose second quote is not an operative passage
    blocked(f, "Missing physical page")


def notice(clause="The new clinic is located at Bay Road."):
    reading = deepcopy(READ)
    date = "Council met on 2025-01-01."
    line = "Council approved publishing a notice of intent for the new clinic."
    reading["pages"][0]["english"] = date + "\n" + line + "\n" + clause
    reading["pages"][0]["source_date"]["quote"] = date
    item = dict(DECISIONS["items"][0], ref=None, authority="Council", title="new clinic",
                summary=line, topics=["Health"], question="Was the notice published?",
                proof=[dict(page=1, quote=line), dict(page=1, quote=clause)],
                facts=[dict(kind="location", value="Bay Road", role="is located at",
                            subject="new clinic", link=clause, proof=1)])
    return reading, dict(DECISIONS, meeting=dict(DECISIONS["meeting"], authority="Council", number=None),
                         items=[item])


def test_explicit_location_and_preliminary_action(tmp_path):
    reading, agenda = notice()
    f = Example(tmp_path, reading)
    assert f.finish(agenda) == "done"
    decision, = json.loads(Path(tx.export(f.work)["file"]).read_bytes())["decisions"]
    assert decision["facts"][0]["subject"] == "new clinic"
    assert decision["facts"][0]["link"] == decision["proof"][1]["english_quote"]
    assert decision["content"] == "Council approved publishing a notice of intent for the new clinic."


def test_preliminary_is_not_final_approval(tmp_path):
    reading, agenda = notice()
    agenda["items"][0]["summary"] = "Council approved the new clinic."
    f = Example(tmp_path, reading)
    assert f.finish(agenda) == "hold"
    blocked(f, "operative text")


@pytest.mark.parametrize("kind, role, value", [
    ("location", "is located at", "Bay Road"), ("organization", "is run by", "North Trust"),
    ("amount", "received", "USD 800"), ("person", "is managed by", "Anne"),
    ("date", "opened on", "2021-06-18"), ("quantity", "has", "10 staff"),
    ("project", "was renovated under", "Project 002"),
])
def test_mention_for_different_entity_is_not_support(kind, role, value):
    reading, agenda = notice(f"The old office {role} {value}.")
    items = agenda["items"]
    f = items[0]["facts"][0]
    f.update(kind=kind, role=role, value=value)
    if kind == "amount":
        f.update(number="800", currency="USD", scale=None, owner=None, period=None, vat=None, stage=None)
    english = {1: reading["pages"][0]["english"]}
    contract.verify_semantics(agenda, english)
    with pytest.raises(ValueError, match="subject and relationship"):
        contract.review_evidence(items, items, items, english)
    supporting = f"The new clinic {role} {value}."
    english[1] = english[1].replace(f["link"], supporting)
    items[0]["proof"][1]["quote"] = f["link"] = supporting
    contract.verify_semantics(agenda, english)
    contract.review_evidence(items, items, items, english)


@pytest.mark.parametrize("change", ["wrong entity", "different role", "missing subject", "two sentences",
                                     "unsupported owner", "adjudicator only", "omit with gap", "omit silently"])
def test_disputed_attribution(tmp_path, change):
    reading, first = notice()
    item = first["items"][0]
    fact = item["facts"][0]
    if change in ("wrong entity", "omit with gap", "omit silently"):
        reading, first = notice("The old office is located at Bay Road.")
        item = first["items"][0]
    elif change == "two sentences":
        reading, first = notice("They discussed the new clinic. The old office is located at Bay Road.")
        item = first["items"][0]
    elif change == "different role":
        fact.update(role="mailing address")
    elif change == "missing subject":
        del fact["subject"]
    elif change == "unsupported owner":
        fact.update(owner="Another hospital")
    blind = deepcopy(first)
    blind["items"][0].update(facts=[], gaps=["No site evidenced by the operative action"])
    final = deepcopy(item)
    if change == "adjudicator only":
        item["facts"] = []
    if change.startswith("omit"):
        final["facts"] = []
        if change == "omit with gap":
            final["gaps"] = blind["items"][0]["gaps"]
    f = Example(tmp_path, reading)
    assert f.finish(first, blind) == "resolve_extract"
    result = f.send("resolve_extract", dict(resolutions={"1": pick(final)}))
    if change == "omit with gap":
        assert result == "done"
        record, = json.loads(Path(tx.export(f.work)["file"]).read_bytes())["decisions"]
        assert not record["facts"] and record["limitations"] and record["content"] == item["summary"]
    else:
        assert result == "hold"
        blocked(f, "withheld" if change == "omit silently" else "relationship" if change != "missing subject" else "subject")


def raw_answer(data, pages=1):
    return store.dump(dict(data=data, inspected=True,
                           page_checks=[dict(page=n + 1, observation="Complete") for n in range(pages)]))


@pytest.mark.parametrize("stage", ["extract", "check_extract", "resolve_extract", "agenda"])
def test_unique_reference_normalization(stage):
    reading, data = notice()
    item = data["items"][0]
    item["facts"][0]["proof"] = 0
    key = "agenda" if stage == "agenda" else "1"
    corrected = stage in ("resolve_extract", "agenda")
    if corrected:
        data = dict(resolutions={key: pick([item] if key == "agenda" else item)})
    raw = raw_answer(data)
    result = json.loads(models.parse_answer(raw, "test", 0 if stage == "extract" else 1,
                        english={1: reading["pages"][0]["english"]}, strict_evidence=True,
                        disputes={key: [item, item]} if corrected else None))
    evidence = result["citation_normalizations"]
    assert evidence["submitted_sha256"] == store.sha(raw.encode())
    change, = evidence["changes"]
    assert (change["fact"], change["old"], change["new"], change["page"], change["added"]) == (0, 0, 1, 1, False)
    fixed = result["data"]["resolutions"][key]["value"] if corrected else result["data"]["items"]
    if isinstance(fixed, list):
        fixed = fixed[0]
    assert fixed["facts"][0]["proof"] == 1 and item["facts"][0]["proof"] == 0
    assert fixed == dict(item, facts=[dict(item["facts"][0], proof=1)])


@pytest.mark.parametrize("change", ["duplicate quotes", "duplicate value", "other page", "absent", "invalid index",
                                     "bad quote", "other action", "fragment", "bad link"])
def test_no_guessing(change):
    reading, data = notice()
    item = data["items"][0]
    fact = item["facts"][0]
    fact["proof"] = 0
    english = {1: reading["pages"][0]["english"]}
    if change == "duplicate quotes":
        item["proof"].append(dict(page=1, quote="at Bay Road"))
    elif change == "duplicate value":
        english[1] += "\nAnother building on Bay Road."
    elif change == "other page":
        english[2] = item["proof"][1]["quote"]
        english[1] = item["proof"][0]["quote"]
        item["proof"][1]["page"] = 2
        data["pages_seen"] = [1, 2]
    elif change == "absent":
        fact["value"] = "Nowhere"
    elif change == "invalid index":
        fact["proof"] = 3
    elif change == "bad quote":
        item["proof"][0]["quote"] = "Unapproved quote"
    elif change == "other action":
        data["items"].append(dict(item, proof=[item["proof"].pop()], facts=[]))
    elif change == "fragment":
        fact["value"] = "Bay Ro"
    elif change == "bad link":
        fact["link"] = "Unsupported connection"
    parsed = json.loads(models.parse_answer(raw_answer(data), "test", 1, english=english, strict_evidence=True))
    assert "citation_normalizations" not in parsed
    with pytest.raises(ValueError):
        contract.verify_semantics(parsed["data"], english)


@pytest.mark.parametrize("reinstate", [True, False])
def test_bound_adjudication_is_still_checked_for_meaning(tmp_path, reinstate):
    reading, first = notice("The former office is located at Bay Road.")
    item = first["items"][0]
    line = "The notice follows Resolution 082."
    reading["pages"][0]["english"] += "\n" + line
    item["proof"].append(dict(page=1, quote=line))
    item["facts"].insert(0, dict(kind="reference", role="procedure", value="Resolution 082", proof=2))
    other = deepcopy(first)
    other["items"][0]["facts"].pop()
    other["items"][0]["gaps"] = ["The new clinic's site is unspecified."]
    f = Example(tmp_path, reading)
    assert f.finish(first, other) == "resolve_extract"
    corrected = deepcopy((first if reinstate else other)["items"][0])
    corrected["facts"][0]["proof"] = 0
    raw = raw_answer(dict(resolutions={"1": pick(corrected)}))
    with store.connect(f.work) as db:
        job = batches.pipeline.claim(db, "third", doc=f.doc, stage="resolve_extract", work=f.work,
                                     legacy_fixture=True)
        folder = Path(job["request"]).parent
        packet = json.loads(Path(job["request"]).read_bytes())
        assert packet["evidence_review"]
        schema = models.codex_schema(packet)
        assert "subject" in store.dump(schema) and "link" in store.dump(schema)
        (folder / "provider.txt").write_text(raw)
        reply = batches.parse_saved(db, store.get(db, store.single_source(db)["key"]), packet, raw)
        (folder / "reply.json").write_text(reply)
        result = batches.pipeline.submit(db, job["token"], reply, f.work)["next"]
        assert (folder / "provider.txt").read_text() == raw
        assert json.loads(reply)["citation_normalizations"]["changes"][0]["new"] == 2
    if reinstate:
        assert result == "hold"
        blocked(f, "subject and relationship")
    else:
        assert result == "done"
        result, = json.loads(Path(tx.export(f.work)["file"]).read_bytes())["decisions"]
        assert result["facts"] == [item["facts"][0]] and result["limitations"]
        (folder / "provider.txt").write_text(raw + " ")
        with pytest.raises(ValueError, match="normalization"):
            tx.export(f.work)


def test_moving_condition_between_two_actions(tmp_path):
    reading, first = continuation()
    f = Example(tmp_path, reading)
    other = deepcopy(first)
    a, b = other["items"]
    a["proof"].append(b["proof"].pop())
    a["facts"].append(b["facts"].pop())
    a["summary"] += "\n" + a["proof"][1]["quote"]
    b["summary"] = b["proof"][0]["quote"]
    assert f.finish(first, other) == "resolve_extract"
    assert f.send("resolve_extract", dict(resolutions={"1": pick(a), "2": pick(b)})) == "hold"
    blocked(f, "operative scope")


def test_adjudication_may_keep_material_text_with_a_different_descriptive_role(tmp_path):
    reading, first = continuation()
    f = Example(tmp_path, reading)
    other = deepcopy(first)
    other["items"][1]["facts"][0]["role"] = "Requirement for approval"
    assert f.finish(first, other) == "resolve_extract"
    assert f.send("resolve_extract", dict(resolutions={"2": pick(other["items"][1])})) == "done"
    assert tx.export(f.work)["valid"]
