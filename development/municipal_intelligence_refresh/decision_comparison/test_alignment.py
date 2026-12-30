"""Scripted local source inventories only. No inference, scoring of archives or provider access."""
from copy import deepcopy

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import test_legacy as legacy
from development.municipal_intelligence_refresh.decision_hebrew import drafts, test_pipeline as fake
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import assessment as A, contract, direct, encode, responses, review, scoring
from . import test_comparison as pair

TAX = "המועצה אישרה את צו המס בשיעור 3.05%."
NORTH = "אושר תקציב בית ספר צפון."
SOUTH = "אושר תקציב בית ספר דרום."
BOTH = NORTH+" "+SOUTH
NEXT = "המועצה אישרה ערבות לחברה."
VOTE = "בעד 4 נגד 1 נמנעים 0 סך הכל 5"


def reading(src, grouped=False):
    data = fake.answer()
    if TAX not in src.text[1]:
        src.text[1] += "\n"+TAX+" "+BOTH+" "+NEXT
    parts = [("צו המס",TAX), ("בית ספר צפון",NORTH), ("בית ספר דרום",SOUTH), ("ערבות",NEXT)]
    data["agenda"] = [dict(subject=s, ref=None, proof=fake.proof(q),reason="מקור מפורש") for s,q in parts]
    example = data["items"][1]
    data["items"] = [dict(example,subject=s,ref=None,type="approved",positions=[i],
                          summary=q,proof=[fake.proof(q)],facts=[]) for i,(s,q) in enumerate(parts,1)]
    tax = data["items"][0]
    tax["proof"].append(fake.proof(VOTE,2))
    tax["facts"] = [fake.fact("quantity","3.05%",0),
                    fake.fact("vote",VOTE,1,yes=4,no=1,abstain=0,total=5,unanimous=False)]
    if grouped:
        data["items"][1:3] = [dict(data["items"][1],subject="תקציב",positions=[2,3],
                                   summary=BOTH, proof=[fake.proof(BOTH)],
                                   facts=[fake.fact("component",s,0) for s,_ in parts[1:3]])]
    return data


def inventories(src):
    return reading(src), reading(src,True)


def pick(key,side,*quotes):
    return dict(fake.pick(key,side),proof=[fake.proof(q) for q in quotes])


def reference(data):
    base = pair.reference()
    base["actions"] = [dict(base["actions"][0],subject=row["subject"],scope=row["subject"],
                            operative=row["summary"],
                            details=[],proof=row["proof"][:1]) for row in data["items"]]
    return base


def test_reference_reordering_missing_and_grouping(src):
    a,b = inventories(src)
    b["items"].reverse()
    left,right = [A.split(reference(x),"reference") for x in (a,b)]
    rows,pending,_ = A.reconcile(left,right,src,True)
    assert list(pending)==["r2"] and pending["r2"]["alignment"]["b"]==["r2"]
    assert rows["r4"]["independent"]["subject"]=="ערבות"
    assert rows["r1"]["alignment"]["b"]==["r3"]
    left.pop("r4")
    rows,pending,_ = A.reconcile(left,right,src,True)
    missing, = [k for k,p in pending.items() if p["dispute"]=="missing"]
    assert pending[missing]["a"] is None and pending[missing]["b"]["subject"]=="ערבות"
    assert not rows[missing]["final"]


def test_offline_both_candidates_reference_and_blinded_exclusions(src,tmp_path):
    a,b = inventories(src)
    hold = dict(resolutions=[fake.ruling(a=[2,3], b=[2], choice="unable_to_judge", citations=[fake.proof(BOTH)])])
    hold["resolutions"][0]["reason"]=f"«{BOTH}» לא הוכח אם שתי ההחלטות אושרו יחד"
    calls = []
    class Reader:
        def ask(self,source,role,instructions,packet,schema):
            calls.append(role)
            if schema in (contract.READING,A.REFERENCE):
                assert not set(packet)-{"source","limits"}
                answer = a if role.endswith("initial") else b
                if schema==A.REFERENCE:
                    answer = reference(answer)
            elif schema==A.JUDGMENTS:
                assert "alignment" not in encode(packet) and "original_id" not in encode(packet)
                assert set(packet["pair"])=={"X","Y"}
                answer = {side:pair.good(view) for side,view in packet["pair"].items()}
                for value in answer.values():
                    for row in value["decisions"]:
                        row["details"] = []
                        row["refs"] = ["r1" if row["index"]==1 else "r4"]
            else:
                key, = packet["disputes"]
                if schema == contract.RULING:
                    assert key == "items" and list(packet["disputes"][key]["a"]) == ["2", "3"]
                    answer = hold
                else:
                    assert packet["disputes"][key]["dispute"] == "grouping"
                    answer = dict(resolutions=[pick("r2","unable_to_judge",BOTH)])
            if schema in (contract.READING, contract.RULING):
                return fake.checked(source, packet, schema, answer, role)
            return dict(answer=deepcopy(answer),images=[1,2,3])

    agent = Reader()
    api = fake.Script([fake.tool(),fake.message(a),fake.tool(),fake.message(b),fake.tool(),fake.message(hold)])
    with responses.workspace(tmp_path) as db:
        out = legacy.run_document(src,responses.Ledger(db,api,responses.USD,responses.USD),tmp_path/"a")
        initial,other = legacy.baseline(src,agent)
        audit = A.assess(agent,src,"reference",{})
        ref = A.reference_view(audit)
        assert set(ref["actions"])=={"r1","r4"} and list(ref["excluded"])==["r2"]
        assert len(ref["excluded"]["r2"])==3
        assert len(api.creates)==9 and calls==["initial","independent","adjudication",
            "reference.initial","reference.independent","reference.adjudication"]
        for result in (out,other):
            assert result["status"]=="partial" and [r["summary"] for r in result["records"]]==[TAX,NEXT]
            assert [r["proof"][0]["quote"] for r in result["records"]] == [TAX, NEXT]
        views = A.blind(db,"a","final",dict(api=A.neutral(a,out),direct=A.neutral(initial,other)))
        audit = A.assess(agent,src,"final",dict(reference=ref,pair=views))
        for score in scoring.paired(src,ref,views,audit["units"]).values():
            assert score["excluded_reference_ids"]==["r2"]
            assert score["counts"]["usable"]==score["counts"]["references"]==2


def test_reference_choices_do_not_create_extra_exclusions_or_inherit_missing_days(src):
    a,b = inventories(src)
    refs = [reference(a),reference(b)]
    class Reader:
        def ask(self,source,role,instructions,packet,schema):
            if role.endswith("adjudication"):
                reply = dict(resolutions=[pick("r2","a",NORTH,SOUTH)])
            else:
                reply = refs[int(role.endswith("independent"))]
            return dict(answer=reply,images=list(src.text))
    view = A.reference_view(A.assess(Reader(),src,"reference",{}))
    assert len(view["actions"])==4 and not view["excluded"]
    refs[0]["actions"][1]["day"]=None
    view = A.reference_view(A.assess(Reader(),src,"reference",{}))
    assert set(view["actions"])=={"r1","r4"} and list(view["excluded"])==["r2"]
