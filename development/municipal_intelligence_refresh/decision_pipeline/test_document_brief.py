"""Originals outside the register never confer decision authority."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
import document_brief as b


def sample():
    return dict(municipality=dict(code=4100),access="legacy",reason="Context only",
                relevance="context_only",role="public_notice",editions=[],pages=1,
                review=dict(signature="receipt",review_sha256="checked",other_editions=[],
                            date_role="issued",dates={"issued":"2024-02-01"},issuer="Council"))


def test_only_approved_document_inputs():
    s=sample()
    b.eligible(s)
    for patch in (dict(review={}),dict(role=""),dict(pages=21),dict(access="restricted"),
                  dict(municipality={"code":4000}),dict(reason=None),dict(editions=["other"]),
                  dict(review=dict(s["review"],dates={"issued":"2024-02-01","meeting":"2024-01-31"}))):
        with pytest.raises(ValueError):
            b.eligible(dict(s,**patch))


def test_checked_document_review_empty_decisions_and_date_hold():
    s=sample()
    point=dict(kind="fact",title="תנועה",actor="העירייה",value="הסדרת תנועה",passages=[1])
    x=dict(status="supported",topic="תנועה",headline="הסדר תנועה",event="הודעה",answer="נמסרה הודעה",
           reason="Printed notice",limits="מועד פתוח",issued="2024-02-01",issuer="העירייה",
           aliases=["תנועה"],points=[point],passages=[1])
    calls=[]
    def dispatch(name,packet,schema,check):
        calls.append((name,deepcopy(packet)))
        return {**x,"reason":name},{}
    review=SimpleNamespace(source=s,dispatch=dispatch)
    book=dict(passages=dict(page=dict(page=1,quote="Traffic notice"),pending=dict(page=1,quote="Other")),
              limited={},evidence=dict(page={},pending={"observation_only":True}),missing=[])
    r=b.investigate(review,book,"מה נאמר?")
    assert calls[0][1]==calls[1][1] and len(calls[0][1]["checked"])==1 and "accounts" not in calls[1][1]
    assert len(calls[2][1]["accounts"])==2
    assert r["actions"]=={} and r["evidence"]==["page"] and r["knowledge"]["points"][0]["passages"]==["page"]
    x["issued"]="2024-03-01"
    assert b.investigate(review,book,"מתי?")["status"]=="hold"
    point["passages"]=[2]
    with pytest.raises(ValueError):
        b.investigate(review,book,"מתי?")


def test_additional_evidence_cannot_replace_base_date_or_detach_a_prerequisite():
    base=dict(passages={"a":dict(page=1,quote="A")},evidence={"a":{}},limited={},
              missing=["gap"],dates=["existing"],source="original")
    unit=dict(date_role="none",iso="",requires=[])
    extra=dict(passages={"b":dict(page=1,quote="B"),"c":dict(page=1,quote="C")},
               evidence={"b":unit,"c":dict(unit,requires=["b"])},limited={"b":["uncertain"]})
    before=deepcopy(base)
    result=b.extend_passages(base,extra,["b","c"])
    assert base==before and result["dates"]==base["dates"] and result["missing"]==base["missing"]
    assert result["limited"]["b"]==["uncertain"] and result["evidence"]["c"]["requires"]==["b"]
    for ids in (["c"],["a"],["missing"]):
        with pytest.raises(ValueError):
            b.extend_passages(base,extra,ids)
    for risk in (dict(date_role="issued"),dict(iso="2016-03-04"),dict(observation_only=True)):
        with pytest.raises(ValueError):
            b.extend_passages(base,dict(extra,evidence={"b":dict(unit,**risk)}),["b"])


def test_complete_brief_has_no_edits_or_empty_confirmation():
    review=b.Document.__new__(b.Document)
    review.grant={"plan":{"inputs":{"full_answer":True}}}
    captured=[]
    def dispatch(stage,payload,schema,validate):
        captured.append((stage,validate))
        req=review.make_request(stage,payload,schema,{})
        assert req["schema"]==b.SCHEMA and "submission" not in req["schema"]["properties"]
        assert "answer" in req["schema"]["required"]
        return dict(status="hold",reason="Cannot determine"),{}
    review.dispatch=dispatch
    book=dict(passages=dict(p=dict(page=1,quote="Notice")),evidence=dict(p={}),limited={},missing=[])
    assert b.investigate(review,book,"Question")["status"]=="hold"
    assert captured==[("compose",None),("blind",None)]


def test_scope_check_preserves_historical_prompts_and_does_not_supply_answers():
    reader=b.Document.__new__(b.Document)
    reader.grant={"plan":{"inputs":{"full_answer":True,"projection":3}}}
    packet={"question":"What does this source establish?"}
    for role in ("read","check_read","compose","blind","resolve"):
        reader.grant["plan"]["inputs"].pop("scope_check",None)
        old=reader.make_request(role,packet,{},[])
        reader.grant["plan"]["inputs"]["scope_check"]=True
        new=reader.make_request(role,packet,{},[])
        assert dict(new,instructions=old["instructions"])==old and new["input"]==packet
        assert new["instructions"].startswith(old["instructions"]) and new!=old
