"""Clause scope is a scripted, independent decision. No archived verdicts or network."""
from copy import deepcopy

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import test_pipeline as f
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import assessment as A, contract, direct, pipeline, replay, responses, review
from .test_alignment import reference

ACTION = "המועצה אישרה את תכנית הפארק בשיעור 3.05%"
OTHER = "והמועצה אישרה את מיזם הספרייה"
INTRO = "לאחר הצגת הדוח, "
LIST = "אושרו ההצעות הבאות:\n✓ "
CONDITION = ", בכפוף לקבלת היתר בנייה"
REASON = "המקור מפרט בנפרד את היקף ההכרעה ואין סייג שהושמט"


def draft(src, context, operative=ACTION, *, visual=False, cite=None):
    data = f.answer()
    if not visual:
        src.text[2] += "\n" + context
    proof = f.proof(cite or context,2,"visual" if visual else "text")
    data["items"] = [dict(data["items"][1],positions=[1],ref=None,type="approved",
                          subject="תכנית הפארק",summary=operative,proof=[proof],
                          facts=[f.fact("quantity","3.05%",0)])]
    data["agenda"] = [dict(data["agenda"][0],subject="תכנית הפארק",ref=None,proof=f.proof("תכנית הפארק",1))]
    src.text[1] += "\nתכנית הפארק"
    return data


def ruling(context, before="none", after="none", *, key="items:1", choose="confirm", visual=False):
    check = dict(operative=ACTION,proof=0,before=before,after=after,reason=REASON)
    return dict(id=key,choose=choose,reason=REASON,uncertainty=None,clause_checks=[check],
                proof=[f.proof(context,2,"visual" if visual else "text")])


@pytest.mark.parametrize("different",["של 72.6%","של -72.5%","של 7 2.5%","ש ל 72.5%",
                                      "של 72.5","של\n72.5%","שלא 72.5%","של 72.5% בתנאי"])
def test_percentage_gap_never_changes_claim_or_crosses_lines(different):
    text="מימון של72.5%, "+ACTION
    altered=text.replace("של72.5%",different)
    assert not review.clauses.context_covered(altered,text,text)


def test_percentage_gap_requires_unique_physical_context():
    text="מימון של72.5%, "+ACTION
    display=text.replace("של72","של 72")
    assert not review.clauses.context_covered(display,text,text+"\n"+display)
    assert not review.clauses.context_covered(display+" "+display,text,text)


@pytest.mark.parametrize("visual", [False,True])
@pytest.mark.parametrize("verdict",["separate_action","missing","material","short"])
def test_reference_uses_same_clause_check_and_keeps_unresolved_excluded(src,visual,verdict):
    context = ACTION+", "+OTHER+"."
    data = draft(src,context,cite=ACTION,visual=visual)
    ref = reference(data)
    ref["actions"][0]["proof"].append(f.proof(context,2,"visual" if visual else "text"))
    pick = ruling(context,after="separate_action",key="r1",visual=visual)
    if verdict=="missing":
        del pick["clause_checks"]
    elif verdict=="material":
        pick["clause_checks"][0]["after"]="material"
    elif verdict=="short":
        pick["proof"][0]["quote"]=ACTION
    calls = []
    class Reader:
        def ask(self,source,role,instructions,packet,schema):
            calls.append(role)
            if schema==A.REFERENCE:
                assert set(packet)=={"source"}
                answer=ref
            else:
                assert packet["disputes"]["r1"]["clause_review"]
                answer=dict(resolutions=[pick])
            return dict(answer=deepcopy(answer),images=list(src.text))
    audit = A.assess(Reader(),src,"reference",{})
    view = A.reference_view(audit)
    assert calls==["reference.initial","reference.independent","reference.adjudication"]
    assert bool(view["actions"])==(verdict=="separate_action")
    assert bool(view["excluded"])==(verdict!="separate_action")
    if view["actions"]:
        assert "clause_review" not in view["actions"]["r1"]


def test_reference_primary_citation_cannot_be_swapped_silently(src):
    context = ACTION+", "+OTHER
    row = reference(draft(src,context,cite=ACTION))["actions"][0]
    row["proof"].append(f.proof(context,2))
    other = dict(row,proof=row["proof"][::-1])
    assert A.dispute_reason(row,other)=="different_evidence"
