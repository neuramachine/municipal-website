"""Scripted independent research roles. No model or owner state."""
from copy import deepcopy

import pytest
import registered_brief as b


def example():
    return dict(decisions=[dict(authority="Committee",content="Authorized a survey",
             subject="Road",decision_day="2020-02-01",register_id="record",revision="revision",
             limitations=["No construction date"],evidence_ids=["p"],
             proof=[dict(page=2,id="p",original="Autorisation",english_quote="Survey authorized")])])


class Script:
    def __init__(self,changes=None):
        self.calls=[]
        self.changes=changes or {}

    def dispatch(self,role,payload,schema,check):
        self.calls.append((role,deepcopy(payload)))
        value=dict(topic="סקר",headline="החלטה",answer="אושר סקר",event="אושר סקר",
                   limits="מועד לא ידוע",reason="The resolution",status="supported",passages=[1])
        if role!="blind":
            value["actions"]=[1]
        value.update(self.changes.get(role,{}))
        check(value,None)
        return value,{}


def test_blind_source_check_receives_no_decisions_or_draft():
    agent=Script()
    result=b.investigate(agent,example(),"מה הוחלט?")
    assert result["actions"]=={"record":"revision"}
    assert [k for k,_ in agent.calls]==["compose","blind"]
    assert set(agent.calls[1][1])=={"question","checked"}
    assert agent.calls[0][1]["checked"]==agent.calls[1][1]["checked"]
    assert result["evidence"]==["p"]


def test_disagreement_uses_source_ruling():
    agent=Script(dict(blind=dict(status="hold"),resolve=dict(status="hold",reason="missing authority")))
    result=b.investigate(agent,example(),"מה הוחלט?")
    assert result==dict(status="hold",reason="missing authority")
    assert [k for k,_ in agent.calls]==["compose","blind","resolve"]
    assert len(agent.calls[-1][1]["accounts"])==2


@pytest.mark.parametrize("changes",[dict(actions=[0]),dict(passages=[1,1]),dict(passages=[2]),
                                    dict(reason=""),dict(headline=""),dict(actions=[])])
def test_unbound_or_incomplete_output_rejected(changes):
    with pytest.raises(ValueError):
        b.investigate(Script({"compose":changes}),example(),"שאלה")


def test_structured_knowledge_stays_blind_and_cites_exact_passages():
    value=dict(kind="fact",stage="authorization",actor="ועדה",value="אושר סקר",outcome="אישור",
               target="",limits="טרם בוצע",title="סקר",passages=[1])
    common=dict(points=[value],aliases=["סקר תנועה","סקר תנועה"])
    changes=dict(compose=common,blind=dict(common,points=[dict(value,stage="proposal")]),resolve=common)
    agent=Script(changes)
    result=b.investigate(agent,example(),"מה הוחלט?",structured=True)
    assert result["knowledge"]==dict(aliases=["סקר תנועה"],points=[dict(value,passages=["p"])])
    assert set(agent.calls[1][1])=={"question","checked"}
    assert len(agent.calls[2][1]["accounts"])==2
    for change in (dict(passages=[2]),dict(passages=[1,1]),dict(kind="gap",limits="")):
        with pytest.raises(ValueError):
            b.check_knowledge(dict(points=[value,dict(value,**change)]),{1})
    edge=dict(value,kind="relation",target="גורם נוסף",passages=[1,2])
    b.check_knowledge(dict(points=[value,edge]),{1,2})
    with pytest.raises(ValueError):
        b.check_knowledge(dict(points=[value,dict(edge,target=value["actor"])]),{1,2})
