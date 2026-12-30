"""Exercise the live private handoff. Scripted synthetic inputs only."""
from copy import deepcopy
from pathlib import Path

import pytest
import decision_knowledge as knowledge
import decision_transfer as tx
import desk_scope
import store
from test_decision_transfer import Example
from test_evidence import continuation
from test_passages import fact, finish, motion, scripted, english, passages


def admitted(tmp_path):
    reading, _ = continuation()
    f = Example(tmp_path, reading)
    assert finish(f, scripted(reading)) == "done"
    file = Path(tx.export(f.work)["file"])
    return f, file, knowledge.live(f.work, file)


def test_bound_terms_and_missing_fields(tmp_path):
    f, file, view = admitted(tmp_path)
    assert view["private"] and view["synthetic"] and not view["permissions"]["search"]
    assert view["source"]["sha256"] == f.sha
    assert view["meeting"]["authority_proof"]["page"] == 1
    assert view["meeting"]["date_context"]["role"] == "meeting"
    first, second = view["decisions"].values()
    assert not first["reviewed_links"] and first["discovery"]["identifier_facts"] == [0]
    assert all(x["kind"] != "condition" for x in first["facts"])
    assert "condition" in first["no_verified_value"] and "condition" not in second["no_verified_value"]
    assert "vote" in second["no_verified_value"]
    condition, = second["facts"]
    proof = second["reviewed_english"][condition["proof"]]
    assert proof["page"] == 2 and proof["english_quote"] == "subject to funding."
    original = view["source"]["pages"][proof["page"] - 1]
    assert original["image_sha256"] and original["reviewed_english_sha256"]
    assert "question" not in second and not second["discovery"]["identifier_facts"]
    assert knowledge.changes(knowledge.dependencies(view), knowledge.live(f.work, file))["refresh"] == {}


def test_two_entities_same_value_and_reference(tmp_path):
    reading = deepcopy(continuation()[0])
    lines = ["West Trust received USD 500 under Tender 002.", "West Trust North received USD 500 under Tender 020."]
    reading["pages"][0]["english"] = "Committee 007 met on 2025-01-01.\n" + lines[0]
    reading["pages"][1]["english"] = lines[1]
    header, *ids = passages.index(english(reading))
    data = dict(meeting=dict(authority="Committee", number="007", meeting_type="Meeting", passage=header),
                items=[], coverage="Two acts on separate pages")
    for key, name, line, ref in zip(ids, ("West Trust", "West Trust North"), lines, ("002", "020")):
        amount = fact("amount", "USD 500", key, "received", subject=name, owner=name, link=line,
                      number="500", currency="USD", scale=None, period=None, unit=None, stage="received",
                      vat=None, group=None, part=None)
        reference = fact("reference", "Tender "+ref, key, "Tender")
        data["items"].append(motion(name, [key], scope="payment", facts=[amount,reference],
                                     gaps=["VAT and period not stated"]))
    f = Example(tmp_path, reading)
    assert finish(f, data) == "done"
    view = knowledge.live(f.work, Path(tx.export(f.work)["file"]))
    entries = list(view["decisions"].values())
    for i, item in enumerate(entries):
        by_kind = {f["kind"]: f for f in item["facts"]}
        a = by_kind["amount"]
        assert a["subject"] == ("West Trust", "West Trust North")[i]
        assert a["vat"] is a["period"] is a["scale"] is None
        assert item["reviewed_english"][a["proof"]]["page"] == i+1
        assert by_kind["reference"]["value"] == ("Tender 002", "Tender 020")[i]
        assert not item["reviewed_links"] and item["limitations"]


@pytest.mark.parametrize("relation", ["supersedes", "corrects", "withdraws", "supports"])
def test_incremental(tmp_path, relation):
    f, old, view = admitted(tmp_path)
    before = knowledge.dependencies(view)
    key, other = before
    with store.connect(f.work) as db:
        tx.relate(db, f.work, key, relation, "earlier", "c"*64, 1, "b"*64)
    with pytest.raises(ValueError):
        knowledge.live(f.work, old)
    update = knowledge.live(f.work, Path(tx.export(f.work)["file"]))
    delta = knowledge.changes(before, update)
    assert list(delta["invalidate"]) == list(delta["refresh"]) == [key]
    assert knowledge.dependencies(update)[other] == before[other]
    if relation == "supports":
        assert not delta["invalidate_prior"]
    else:
        assert delta["invalidate_prior"][0]["revision"] == "c"*64


@pytest.mark.parametrize("issue", ["withdrawn", "bytes", "permission"])
def test_invalidate_source(tmp_path, issue):
    f, file, view = admitted(tmp_path)
    if issue == "withdrawn":
        with store.connect(f.work) as db:
            desk_scope.revoke(db, "Synthetic withdrawal")
    elif issue == "permission":
        f.patch(source_permissions={"semantic_processing": False})
    else:
        f.pdf.write_bytes(b"changed")
    with pytest.raises(ValueError):
        knowledge.live(f.work, file)
    before = knowledge.dependencies(view)
    assert knowledge.changes(before,None)["invalidate"] == before

