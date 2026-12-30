"""Deterministic examples only. The doubles do not judge new data."""
from copy import deepcopy
import json
from pathlib import Path

import pytest
import batches
import contract
import decision_models as models
import decision_transfer as tx
import passages
import pipeline
import store
from test_decision_transfer import Example, READING
from test_evidence import continuation, blocked


def english(reading):
    return {row["page"]: row["english"] for row in reading["pages"]}


def motion(title, ids, **values):
    return dict(dict(type="approved", scope="authorization", ref=None, authority="Committee", title=title,
                     operative=ids, support=[], facts=[], date_role="meeting", action_date=None, gaps=[],
                     reason="Operative line"), **values)


def fact(kind, value, passage, role, **values):
    return dict(kind=kind, value=value, passage=passage, role=role, component=None, **values)


def scripted(reading):
    header, first, second, *end = passages.index(english(reading))
    return dict(meeting=dict(authority="Committee", passage=header, number="007", meeting_type="Meeting"),
                coverage="First request then second including continuation.",
                items=[motion("Request 0410", [first], ref="0410",
                              facts=[fact("identifier", "0410", first, "Request")]),
                       motion("Request 0411", [second, *end], ref="0411",
                              facts=[fact("condition", "subject to funding", (end or [second])[0], "Funding")])])


def send(f, stage, data):
    with store.connect(f.work) as db:
        job = pipeline.claim(db, stage, doc=f.doc, stage=stage, work=f.work, legacy_fixture=2)
        folder = Path(job["request"]).parent
        packet = json.loads(Path(job["request"]).read_bytes())
        d = store.get(db, store.single_source(db)["key"])
        instructions, body, images = models.inputs(d, packet, folder, f.work)
        model = json.loads(body)
        assert model["order"] == list(passages.index(english(f.reading)))
        assert not {"original", "source_id", "source_url", "token", "review_ref"} & model.keys()
        assert "proof" not in store.dump(models.codex_schema(model))
        assert "question" not in store.dump(models.codex_schema(model))
        assert "zero-based" not in instructions
        if stage == "check_extract":
            assert "disagreements" not in model and "first secret" not in body and images
        if stage == "extract":
            assert not images and "municipality" not in model
        response = dict(inspected=True, data=data)
        if images:
            response["page_checks"] = [dict(page=n+1, observation="Full page") for n in range(len(images))]
        raw = store.dump(response)
        (folder / "provider.txt").write_text(raw)
        reply = batches.parse_saved(db, d, packet, raw)
        (folder / "reply.json").write_text(reply)
        result = pipeline.submit(db, job["token"], reply, f.work)
        saved = json.loads(db.execute("select response from jobs where token=?", (job["token"],)).fetchone()[0])
        assert saved["assembly"]["submitted_sha256"] == store.sha(raw.encode())
        assert (folder / "provider.txt").read_text() == raw
        return result["next"]


def finish(f, first, blind=None, selected=False):
    if not selected:
        f.select()
    assert f.send(None, f.reading) == "check_read"
    assert f.send("check_read", f.reading) == "extract"
    assert send(f, "extract", first) == "check_extract"
    return send(f, "check_extract", blind or first)


def test_transfer(tmp_path):
    reading, _ = continuation()
    f = Example(tmp_path, reading)
    initial = scripted(reading)
    blind = deepcopy(initial)
    initial["items"][0]["reason"] = "first secret"
    initial["items"][1]["operative"].reverse()
    blind["items"][0]["support"] = [next(iter(passages.index(english(reading))))]
    blind["items"][1]["facts"][0]["role"] = "Prerequisite"
    assert finish(f, initial, blind) == "done"
    path = Path(tx.export(f.work)["file"])
    assert tx.validate(f.work, path)["valid"]
    a, b = json.loads(path.read_bytes())["decisions"]
    assert a["subject"] == "Request 0410" and a["decision_day"] == "2025-01-01"
    assert b["content"] == "Request 0411 was approved\nsubject to funding."
    assert [p["page"] for p in b["proof"]] == [1, 2] and b["facts"][0]["proof"] == 1
    assert b["scope"] == "authorization" and b["operative"] == blind["items"][1]["operative"]
    raw = next((f.work / "packets").glob("*/provider.txt"))
    raw.write_text(raw.read_text() + " ")
    with pytest.raises(ValueError, match="assembly changed"):
        tx.export(f.work)


def pick(choice="first"):
    return dict(resolutions={"2": dict(choose=choice, reason="Page 2 continuation", uncertainty="")})


@pytest.mark.parametrize("issue", ["scope", "type", "missing", "omission", "uncertain", "correction", "wording"])
def test_resolution(tmp_path, issue):
    reading, _ = continuation()
    f = Example(tmp_path, reading)
    initial = scripted(reading)
    blind = deepcopy(initial)
    b = blind["items"][1]
    if issue == "scope":
        b["scope"] = "preliminary"
    elif issue == "type":
        b["type"] = "rejected"
    elif issue == "missing":
        b["facts"] = []
    elif issue == "omission":
        b["facts"] = []
        b["operative"].pop()
    else:
        b["title"] = "0411"
    assert finish(f, initial, blind) == "resolve_extract"
    if issue == "correction":
        response = pick("corrected")
        response["resolutions"]["2"]["value"] = b
        with pytest.raises(ValueError, match="third answer"):
            send(f, "resolve_extract", response)
        return
    result = send(f, "resolve_extract", pick("unable_to_judge" if issue == "uncertain" else "first"))
    if issue == "wording":
        assert result == "done" and tx.export(f.work)["valid"]
    else:
        assert result == "hold"
        blocked(f, {"scope": "scope", "type": "action", "missing": "condition",
                    "omission": "scope", "uncertain": "Unresolved"}[issue])



def case(text, name="Assembly"):
    en = {1: f"{name} met on 2024-08-19.\n{text}"}
    header, *ids = passages.index(en)
    initial = dict(meeting=dict(authority=name, passage=header, number=None, meeting_type="Hearing"),
                   coverage="Including signature and vote", items=[])
    return en, ids, initial


def validate(data, en):
    answer = passages.assemble(data, en, "2024-08-19", passages.index(en))
    contract.verify_semantics(answer, en)
    items = answer["items"]
    contract.review_evidence(items, items, items, en)
    passages.review(answer["meeting"], answer, answer, items)
    return answer


@pytest.mark.parametrize("name", ["Town Council", "Regional Board", "Finance Committee"])
def test_group_and_separate_votes(name):
    en, (head, count, other), data = case(
        "Road and Path approved as one package.\n4 yes, 2 no, 1 abstain, 7 total.\n"
        "Park rejected unanimously.", name)
    votes = fact("vote", en[1].splitlines()[2], count, "Motion", yes=4, no=2, abstain=1, total=7, unanimous=False)
    second = fact("vote", "unanimously", other, "Motion", yes=None, no=None, abstain=None, total=None, unanimous=True)
    data["items"] = [
        motion("Road and Path", [count, head], authority=name, facts=[votes] + [
            fact("component", v, head, "Package") for v in ("Road", "Path")]),
        motion("Park", [other], authority=name, type="rejected", scope="other", facts=[second])]
    result = validate(data, en)
    assert len(result["items"]) == 2 and len(result["items"][0]["facts"]) == 3
    votes["yes"] = 5
    with pytest.raises(ValueError, match="vote count"):
        validate(data, en)
    votes.update(yes=4, unanimous=True)
    with pytest.raises(ValueError, match="Unresolved"):
        validate(data, en)


def test_money():
    lines = ["Library received USD 800 for 2024.", "Library received USD 200 for 2024.",
             "Library received USD 1000 for 2024 in total."]
    en, ids, data = case("\n".join(lines))
    facts = [
        fact("amount", "USD " + number, key, "received", subject="Library", link=line, owner="Library",
             currency="USD", period="2024", stage="received", vat=None, unit=None, scale="1", number=number,
             group="funds", part="total" if n == 2 else "line")
        for n, (line, number, key) in enumerate(zip(lines, ["800", "200", "1000"], ids))]
    data["items"] = [motion("Library", ids, authority="Assembly", scope="payment", facts=facts)]
    assert validate(data, en)["items"][0]["scope"] == "payment"
    for field, bad in [("number", "80"), ("scale", "1000"), ("currency", "EUR"),
                       ("unit", "million"), ("period", "2023"), ("stage", "pledged")]:
        changed = deepcopy(data)
        changed["items"][0]["facts"][0][field] = bad
        with pytest.raises(ValueError, match="Unbound"):
            validate(changed, en)
    facts.pop(0)
    with pytest.raises(ValueError, match="Unresolved"):
        validate(data, en)


def test_location_and_material_continuation():
    line = "Old office is at West Street."
    en, (act, loc), data = case("Approved notice of intent for a new clinic.\n" + line)
    item = motion("new clinic", [act], authority="Assembly", scope="preliminary", support=[loc],
                  gaps=["Site of the clinic not established"])
    data["items"] = [item]
    assert validate(data, en)["items"][0]["summary"] == "Approved notice of intent for a new clinic."
    item["facts"] = [fact("location", "West Street", loc, "is at", subject="new clinic",
                          link=line, owner=None, unit=None)]
    with pytest.raises(ValueError, match="outside"):
        validate(data, en)
    item.update(operative=[act, loc], support=[])
    with pytest.raises(ValueError, match="subject and relationship"):
        validate(data, en)


def test_unknown_passage_and_context_and_dates():
    en, (key,), data = case("Proposal for pool discussed.")
    item = motion("pool", [key], type="discussed", authority="Assembly")
    data["items"] = [item]
    with pytest.raises(ValueError, match="scope"):
        validate(data, en)
    item.update(type="context", scope="context")
    assert validate(data, en)["items"][0]["type"] == "context"
    with pytest.raises(ValueError, match="Unknown"):
        validate(data, {1: en[1].replace("pool", "gym")})
    item.update(type="deferred", scope="other", action_date="2024-08-20", date_role="signature")
    with pytest.raises(ValueError, match="Separate action date"):
        validate(data, en)


def test_arithmetic_references_and_competing_subjects(tmp_path):
    f = Example(tmp_path)
    initial = scripted(READING)
    b = initial["items"][1]
    b["facts"][0]["passage"] = initial["items"][0]["operative"][0]
    with pytest.raises(ValueError, match="outside"):
        finish(f, initial)
    with pytest.raises(ValueError):
        tx.export(f.work)



def test_saved_json_keys_are_not_document_order():
    en, (first, second), data = case("Clinic " + "x"*90 + " approved.\nOnly if funded.")
    data["items"] = [motion("Clinic", [second, first], authority="Assembly",
                            facts=[fact("condition", "Only if funded", second, "Funding")])]
    table = json.loads(store.dump(passages.index(en)))
    assert list(table).index(first) > list(table).index(second)
    row, = passages.assemble(data, en, "2024-08-19", table)["items"]
    assert row["summary"].startswith("Clinic ") and row["facts"][0]["proof"] == 1


def test_no_agreement_by_title_alone_or_subject_swap():
    en, (anchor,), data = case("Clinic and office approved.")
    data["items"] = [motion("Clinic", [anchor], authority="Assembly")]
    a = validate(data, en)
    b = deepcopy(a)
    b["items"][0]["title"] = "office"
    with pytest.raises(ValueError, match="subject"):
        passages.review(a["meeting"], a, b, a["items"])


def test_manual_compact_zero(tmp_path):
    f = Example(tmp_path)
    data = scripted(f.reading)
    for row in data["items"]:
        row.update(type="context", scope="context", facts=[])
    f.select()
    f.send(None, f.reading)
    f.send("check_read", f.reading)
    with store.connect(f.work) as db:
        for stage in ("extract", "check_extract"):
            job = pipeline.claim(db, stage, doc=f.doc, stage=stage, work=f.work, legacy_fixture=2)
            raw = store.dump(dict(token=job["token"], inspected=True, data=data))
            result = pipeline.submit(db,job["token"],raw,f.work)
            assert pipeline.submit(db,job["token"],raw,f.work)["state"] == "already accepted"
        assert result["next"] == "done"
    assert tx.status(f.work)["verified_decisions"] == 0
    with pytest.raises(ValueError, match="no register decisions"):
        tx.export(f.work)



def receipt(root, recovery=False):
    """Fresh website contract fixture for this processor. Only scripted synthetic responses."""
    import decision_history
    from test_decision_history import select_next

    reading, _ = continuation()
    root.mkdir(mode=0o700)
    f = Example(root, reading)
    initial = scripted(reading)
    if recovery:
        blind = deepcopy(initial)
        blind["items"][1]["facts"] = []
        assert finish(f, initial, blind) == "resolve_extract"
        with store.connect(f.work) as db:
            job = pipeline.claim(db, "arbiter", stage="resolve_extract", doc=f.doc, work=f.work, legacy_fixture=2)
            token = job["token"]
            invalid = dict(token=token, inspected=True, data=pick("corrected"))
            invalid["data"]["resolutions"]["2"]["value"] = initial["items"][1]
            with pytest.raises(ValueError, match="third answer"):
                pipeline.submit(db, token, store.dump(invalid), f.work)
            with db:
                store.issue(db, store.single_source(db)["key"], "Note", "Rejected synthetic resolution",
                            origin="manual", page=2, block=True)
            pipeline.release(db, token, "Retain rejected synthetic adjudication")
        select_next(f, "successor")
    assert finish(f, initial, selected=recovery) == "done"
    file = Path(tx.export(f.work)["file"])
    result = decision_history.validate(f.work, file)
    assert result["valid"] and result["synthetic"] and bool(result.get("recovery")) == recovery
    return file


@pytest.mark.parametrize("recovery", [True, False])
def test_current_transfer_receipts(tmp_path, recovery):
    assert receipt(tmp_path / "fixture", recovery).is_file()



@pytest.mark.parametrize("choice", ["first", "second"])
def test_optional_identifier_cannot_add_or_erase_a_claim(tmp_path, choice):
    f = Example(tmp_path)
    a = scripted(f.reading)
    b = deepcopy(a)
    b["items"][0]["facts"] = []
    assert finish(f, a, b) == "resolve_extract"
    response = dict(resolutions={"1":dict(choose=choice, uncertainty="",
        reason="Page 1 preserves Request 0410 verbatim and the same printed reference in both accounts.")})
    result = send(f, "resolve_extract", response)
    if choice == "first":
        assert result == "hold"
        blocked(f,"identifier relationship")
    else:
        assert result == "done"
        first, _ = json.loads(Path(tx.export(f.work)["file"]).read_bytes())["decisions"]
        assert first["reference"] == "0410" and "0410" in first["content"] and not first["facts"]

