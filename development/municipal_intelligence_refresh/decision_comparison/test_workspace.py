"""The same host binding protects both candidates and independent evaluators."""
from copy import deepcopy
import json

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import test_legacy as legacy
from development.municipal_intelligence_refresh.decision_hebrew import drafts, test_pipeline as f
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import assessment, contract, direct, responses, test_comparison as pair
from .test_investigation import Agent, ScriptedClient, inspect


def current(src):
    return drafts.Draft(src, contract.READING, {"source": src.overview()}, "initial")


@pytest.mark.parametrize("change", ["answer", "role", "source", "packet", "schema", "coverage", "history"])
def test_cannot_submit_stale_or_foreign_check(src, change):
    seen = set(src.text)
    draft = current(src)
    draft.schema = deepcopy(contract.READING)
    msg, audit = draft.tool_result("check_draft", f.answer(), seen)
    assert audit["checked"] and audit["checked"] not in msg and "receipt" not in msg
    if change == "answer":
        draft.value["items"].clear()
    elif change == "role":
        draft.role = "independent"
    elif change == "source":
        src.info["document"] = "another"
    elif change == "packet":
        draft.packet.clear()
    elif change == "schema":
        draft.schema["required"].clear()
    elif change == "coverage":
        seen.remove(2)
    else:
        draft.history.pop()
    with pytest.raises(ValueError, match="stale"):
        draft.finish(f.seal({}), seen)


def test_invalid_replacement_forgets_prior_check_and_no_receipt_is_accepted(src):
    seen = set(src.text)
    draft = current(src)
    seal = f.seal({})
    with pytest.raises(ValueError, match="Unchecked"):
        draft.finish(seal, seen)
    draft.check("check_draft", f.answer(), seen)
    old = draft.current
    assert draft.check("check_draft", {"items": []}, seen)["invalid"]
    with pytest.raises(ValueError, match="Unchecked"):
        draft.finish(seal, seen)
    corrected = f.answer()
    corrected["items"][0]["reason"] = "בדקתי את הנוסח מחדש"
    assert draft.check("check_draft", corrected, seen)["checks_left"] == 0
    with pytest.raises(ValueError):
        draft.finish(dict(seal, receipt=old), seen)
    stage = draft.finish(seal, seen)
    assert stage["answer"] == corrected and stage["first_checked"] == f.answer()
    assert stage["receipt"] != old
    with pytest.raises(ValueError):
        draft.finish(seal, seen)
    stage["first_checked"]["items"].pop()
    with pytest.raises(ValueError, match="snapshot"):
        drafts.initial_reading(stage)


def test_check_limit_and_duplicate_fields(src):
    d = current(src)
    for _ in range(drafts.MAX_CHECKS):
        assert d.check("check_draft", f.answer(), {1})["missing_full_pages"] == [2, 3]
    with pytest.raises(ValueError, match="limit"):
        d.check("check_draft", f.answer(), set(src.text))
    with pytest.raises(ValueError):
        json.loads('{"submit":"current","submit":"current"}', object_pairs_hook=drafts.unique_fields)


def test_reference_and_evaluator_corrections_stay_private(src):
    views = {s: assessment.neutral(f.project(f.answer())) for s in ("X", "Y")}
    expected = {s: pair.good(view) for s, view in views.items()}
    for schema, packet, answer in [(assessment.REFERENCE, {}, pair.reference()),
                                   (assessment.JUDGMENTS, dict(pair=views), expected)]:
        def scenario(role, prompt):
            yield inspect()
            bad = deepcopy(answer)
            if schema == assessment.REFERENCE:
                bad["actions"][0]["details"][0]["field"] = "bad"
            else:
                bad["X"]["decisions"][0]["action"] = "bad"
            feedback = yield "check_draft", bad
            assert feedback["invalid"] and "receipt" not in feedback
            feedback = yield "check_draft", answer
            assert not feedback["blocked"]
            return f.seal(feedback)

        result = direct.interact(ScriptedClient(Agent(scenario)), "/tmp", src, contract.WORK,
                                 packet, schema, lambda *args: None, 10)
        assert result["first_checked_revision"] == 2 and result["answer"] == answer
        assert result["receipt"] and result["seal"] == f.seal({})


def test_no_second_reading_from_same_thread(src, tmp_path):
    def script(role, packet):
        yield inspect()
        return f.seal((yield "check_draft", f.answer()))

    def call(source, *args):
        return direct.interact(ScriptedClient(Agent(script)), "/tmp", source, *args)

    with responses.workspace(tmp_path / "direct") as db:
        with pytest.raises(ValueError, match="Reused"):
            legacy.baseline(src, direct.Sessions(db, 10, call), tmp_path)
    saved = json.loads((tmp_path / "direct.json").read_text())["final"]
    assert not saved["records"] and saved["stopped_at"] == "independent"
    assert saved["status"] == "validation_incomplete"


def test_reusing_an_initial_stage_is_not_independent(src):
    stage = f.checked(src, {}, contract.READING, f.answer(), "initial")
    progress = {}
    with pytest.raises(ValueError, match="reused"):
        legacy.extract(src, lambda role: stage, progress, lambda *_: None)
    assert not progress["records"] and progress["status"] == "validation_incomplete"


def test_interrupted_direct_preserves_invalid_submission_and_blocks_repeat(src,tmp_path):
    def script(role,packet):
        yield inspect()
        r=yield "check_draft",{"items":[]}
        assert r["invalid"]
        raise TimeoutError
    def call(source,*args):
        return direct.interact(ScriptedClient(Agent(script)),"/tmp",source,*args)
    with responses.workspace(tmp_path/"direct") as db:
        sessions=direct.Sessions(db,10,call)
        with pytest.raises(TimeoutError):
            legacy.baseline(src,sessions)
        with pytest.raises(ValueError,match="No repeat"):
            legacy.baseline(src,sessions)
        tools=[json.loads(v) for v, in db.execute("select raw from events where kind='tool' order by seq")]
        assert len(tools)==2 and json.loads(tools[-1]["feedback"])["invalid"]
        assert tools[-1]["arguments"]=={"items":[]} and db.execute("select output from turns").fetchone()[0] is None
