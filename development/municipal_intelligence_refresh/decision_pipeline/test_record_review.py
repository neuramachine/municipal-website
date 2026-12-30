"""Fictitious records in multiple languages. No live or historical document data."""
from copy import deepcopy
import pytest

import agent_review as ar
import record_review as rr
import record_decisions as dc
from test_agent_desk import unit
from test_agent_verification import account, book

def group(n,**changes):
    return dict(dict(page=1,first=[n],second=[n],view="P1",choose="second",reason="Confirmed visually",
                     uncertainty="",ordinary_prose=False,labels=[],joins=[]),**changes)

def translate(a,b,groups):
    readings=[account(a),account(b)]
    untouched=deepcopy(readings)
    views=dict(P1=dict(page=1,pdf="one",render="two"))
    value=rr.checked(readings,[views,views],None,dict(groups=groups),views)
    assert readings==untouched
    return value


def test_quoted_term_may_be_translated_in_peer_only_with_explicit_adjudication():
    pair=[[unit("מקום אביב",english=["Place Aviv"])],[unit("מקום אביב",english=["Place אביב"])]]
    ruling=group(1,choose="first",labels=["אביב"])
    with pytest.raises(ValueError):
        rr.annotated(deepcopy(pair),ruling)
    for which in (pair,pair[::-1]):
        rr.annotated(deepcopy(which),ruling,translated=True)
    for bad in ("other","אביב 8","סתיו"):
        with pytest.raises(ValueError):
            rr.annotated(deepcopy(pair),dict(ruling,labels=[bad]),translated=True)
    for bad in ("Place אביב 5","Place אביב אביב"):
        with pytest.raises(ValueError):
            rr.annotated([pair[0], [unit("מקום אביב",english=[bad])]],ruling,translated=True)
    with pytest.raises(ValueError):
        rr.annotated([pair[0],pair[0]],ruling,translated=True)

def test_bilingual_source_and_corrected_ownership_keep_independent_reasons():
    a=[unit("Section-6",english=["Section 6"]),
       unit("התכנית אביב",english=["Program אביב"]),
       unit("No fee",finance="other")]
    b=deepcopy(a)
    b[0].update(english=["Part 6"])
    b[1].update(english=["The אביב plan"])
    b[2].update(finance="none")
    groups=[group(1,joins=["Section-6"]),group(2,labels=["אביב"]),group(3,ordinary_prose=True)]
    out=translate(a,b,groups)
    assert not ar.alignment_issues(out) and not out["annotation_issues"]
    count,title,fee=out["evidence"].values()
    assert count["word_joins"]==["Section-6"] and title["original"]=="התכנית אביב"
    assert fee["finance"]=="none" and fee["limitations"]==["No financial classification or amount established."]
    groups[1]["labels"]=["סתיו"]
    o=translate(a,b,groups)
    assert len(o["passages"])==2 and len(o["missing"])==1 and o["annotation_issues"]

@pytest.mark.parametrize("text,english,joins",[
    ("Zone-2","Zone 4",["Zone-2"]),("Zone-2","Zone -2",["Zone-2"]),
    ("NIS Zone-8","NIS Zone 8",["Zone-8"]),("NIS -8","NIS 8",["-8"]),
    ("2025-06-11","2025 06 11",["2025-06-11"]),("Π-4","Π 4",["Π-5"])])
def test_numerical_interpretation_is_not_an_override(text,english,joins):
    a=unit(text,english=[english])
    with pytest.raises(ValueError):
        rr.annotated([[a],[deepcopy(a)]],group(1,joins=joins))

@pytest.mark.parametrize("text",["€ 100","100","12%","NIS"])
def test_disputed_financial_ownership_cannot_be_dropped(text):
    with pytest.raises(ValueError):
        rr.annotated([[unit(text)],[unit(text,finance="other")]],group(1,ordinary_prose=True))

def test_omit_duplicate_or_invent_binding():
    a=[unit("Nominated")]
    b=[unit("Nominated",english=["Proposed"])]
    for g in ([],[group(1),group(1)],[group(1,second=[])],[group(1,view="Rno")]):
        with pytest.raises(ValueError):
            translate(a,b,g)


def test_extra_refusal_for_an_already_unreadable_agreement_changes_no_support():
    before=unit("א",english=["12"])
    item=unit("City",english=["City"])
    reading=[before,item]
    other=[before,unit("City",english=["Town"])]
    refusal=group(1,choose="withhold")
    actual=translate(reading,other,[refusal,group(2)])
    assert actual["redundant_withholds"]==[refusal] and len(actual["passages"])==1
    assert actual["passages"]==translate(reading,other,[group(2)])["passages"]
    with pytest.raises(ValueError):
        translate(reading,other,[group(1),group(2)])
    with pytest.raises(ValueError):
        translate([item,item],[item,other[1]],[refusal,group(2)])


def test_both_readers_and_arbiter_can_confirm_a_spaced_connector():
    a=unit("μέχρι- 09",english=["Within 09"],word_joins=["μέχρι- 09"])
    b=dict(a,english=["Within 09 days"])
    book=translate([a],[b],[group(1,joins=["μέχρι-09"])])
    assert len(book["passages"])==1
    assert next(iter(book["evidence"].values()))["original"]==a["original"]
    assert "word_joins" in a
    for change in (dict(english=["Within -09"]),dict(english=["Within 9"]),dict(finance="other"),
                   dict(original="€ μέχρι- 09"),dict(word_joins=["μέχρι-08"])):
        assert not translate([a],[dict(b,**change)],[group(1,joins=["μέχρι-09"])])["passages"]


def test_adjudicated_typography_keeps_both_independent_submissions_and_date_role():
    a=unit('מפגש מא"י 09.01.24',english=['Meeting of מא"י 09.01.24'],
           iso="2024-01-09",date_role="meeting")
    b=dict(a,original="מפגש מא״י 09.01.24",english=["Session of מא״י 09.01.24"])
    for pick,u in zip(("first","second"),(a,b)):
        book=translate([a],[b],[group(1,choose=pick)])
        k,=book["passages"]
        assert book["meeting"]==a["iso"] and book["evidence"][k]["original"]==u["original"]
        row,=book["pages"][0]["regions"]
        assert [s[0]["original"] for s in row["mapping"]["transcriptions"]]==[a["original"],b["original"]]
        assert all(row["evidence"]) and row["adjudicator_evidence"]["page"]==1
    assert not translate([a],[b],[group(1,choose="withhold")])["passages"]
    assert not translate([a],[dict(b,date_role="opening")],[group(1)])["passages"]


def test_visual_order_and_single_paragraph_rendering_do_not_create_extra_passages():
    a=unit("Comité\nSecrétariat [Sud]",english=["Board\nSecretariat [South]"])
    b=unit("Secrétariat [Sud]. Comité",english=["Secretariat [South]. Board"])
    p,=translate([a],[b],[group(1,choose="first")])["passages"].values()
    assert p["quote"]=="Board Secretariat (South)"
    assert not translate([a],[dict(b,english=["[NEW] [[ROW]]"])],[group(1)])["passages"]


@pytest.mark.parametrize("other",["B receives 007 A","A receives 7 B","A receives -007 B",
        "A never receives 007 B","A receives 007 C","A receives $007 B"])
def test_compared_prose_cannot_invent_or_move_protected_values(other):
    output=translate([unit("A receives 007 B.")],[unit(other)],[group(1)])
    assert not output["passages"] and len(output["missing"])==1


def test_split_abbreviation_comparison_preserves_provenance_and_rejects_changed_values():
    combined=[unit('מחוז א ועד דו"ח 72',english=["District A board report 72"])]
    split=[unit('מחוז א',english=["District A"]),unit('ועד דו״ח 72',english=["Board report 72"])]
    def check(second,grouped=True):
        pages=[account(combined),account(second)]
        before=deepcopy(pages)
        views=dict(P1=dict(page=1,pdf="one",render="two"))
        result=rr.checked(pages,[views,views],None,dict(groups=[group(1,second=[1,2])]),
                          views,translated=True,grouped=grouped)
        assert pages==before
        return result
    assert not check(split,False)["passages"]
    ready=check(split)
    assert len(ready["passages"])==2
    proof=ready["pages"][0]["regions"][0]["mapping"]["transcriptions"]
    assert proof[0][0]["original"]==combined[0]["original"] and proof[1][1]["original"]==split[1]["original"]
    for changed in (unit('ועד דו״ח 73',english=["Board report 73"]),
                    unit('ועד דו״ח -72',english=["Board report -72"]),
                    unit('ועד דו״ק 72',english=["Board item 72"])):
        assert not check([split[0],changed])["passages"]


def test_issuer_uncertainty_keeps_context_separate_from_decisions():
    rows=[unit("Board meeting 2025-01-01",date_role="meeting",iso="2025-01-01"),
          unit("The board authorized a launch")]
    a,b=account(rows),account(deepcopy(rows))
    for r in (a,b):
        r["source"].update(eligibility="uncertain",issuer="Board, institutional issuer unknown")
    views=dict(P1=dict(page=1,pdf="one",render="two"))
    answer=dict(groups=[],source=dict(choose="second",reason="Board only",uncertainty="Unknown issuer"))
    checked=rr.checked([a,b],[views,views],"2025-01-01",answer,views)
    assert not checked["can_extract"]
    with pytest.raises(ValueError):
        dc.ordered(checked)
    class Reader:
        def dispatch(self,stage,packet,*args):
            assert packet["scope"] and "issuer_review" not in packet
            return dict(actions=[record(2)],unresolved=[],coverage="All reviewed"),None
    result=dc.decide(Reader(),checked,context=True)
    assert not result["private"] and not result["eligible_for_registration"] and result["contextual"]
    answer["source"]["choose"]="withhold"
    with pytest.raises(ValueError):
        dc.ordered(rr.checked([a,b],[views,views],"2025-01-01",answer,views),context=True)


@pytest.mark.parametrize("fault",["none","gap","unbound","retained","observation","detached","unlimited_date"])
def test_private_source_transfer_requires_qualified_review_for_every_unresolved_detail(fault):
    import direct_reading
    left=unit("River",english=["River"])
    right=dict(left,english=["The river"])
    b=translate([left],[right],[group(1,uncertainty="Unclear" if fault=="gap" else "")])
    item,=b["evidence"].values()
    region,=b["pages"][0]["regions"]
    if fault=="unbound":region.pop("adjudicator_evidence")
    if fault=="retained":region["retained"]=[1]
    if fault=="observation":item["observation_only"]=True
    if fault=="detached":region["context_only"]=["unresolved"]
    if fault=="unlimited_date":item.update(state="signed_action",date_role="signature",iso=None)
    assert direct_reading.disposition(item,region)==("corrected" if fault=="none" else "limited")
    assert region["result"]=="limited"

def example():
    rows=[unit("Board meeting 2025-01-01",date_role="meeting",iso="2025-01-01"),unit("Waterways"),
          unit("Canoe launch authorized",impact=dict(kind="requires",links=[dict(page=1,unit=2)])),
          unit("Buoy replacement deferred")]
    return dc.ordered(book(rows,deepcopy(rows),[]))

def record(idx,**kwargs):
    return dict(dict(subject="Canoe launch",authority="Parks board",kind="approved",stage="authorization",
                act="Building a launch was approved",reason="The text authorizes the launch",
                limits=[],evidence=[idx]),**kwargs)

def ruling(left,right,choice="first"):
    return dict(first=left,second=right,choose=choice,reason="Same operative passage",uncertainty="")

def test_grouped_evidence_non_taxonomy_and_private_limits():
    b=example()
    accounts=[dict(actions=[record(3,kind="unclassified"),record(4)]),
              dict(actions=[record(3,evidence=[2,3,4],limits=["No construction documented"])])]
    output=dc.reconcile(accounts,dict(groups=[ruling([1,2],[1])]),b)
    a,c=output["private"].values()
    assert a["type"] is None and a["limits"]==["No construction documented"]
    assert a["evidence_ids"]==list(b["passages"])[:3]
    assert not output["admitted"] and not output["held"]

def test_unilateral_invalid_or_withheld_only_restricts_its_own_claim():
    b=example()
    accounts=[dict(actions=[record(3),record(4)]),dict(actions=[record(3),record(40)])]
    verdict=dict(groups=[ruling([1],[1]),ruling([2],[2])])
    assert len(dc.reconcile(accounts,verdict,b)["private"])==1
    accounts[1]["actions"].pop()
    verdict["groups"][1]=ruling([2],[])
    assert len(dc.reconcile(accounts,verdict,b)["private"])==1
    verdict["groups"][0]["choose"]="withhold"
    assert len(dc.reconcile(accounts,verdict,b)["private"])==0
    with pytest.raises(ValueError):
        dc.reconcile(accounts,dict(groups=[ruling([1],[1])]),b)

@pytest.mark.parametrize("fault",["gap","unverified","changed","cycle","contradictory"])
def test_missing_or_broken_evidence_fails_closed(fault):
    b=example()
    meeting,topic,act,other=b["passages"]
    if fault=="gap":b["evidence"][act]["requires"]=["absent"]
    if fault=="unverified":b["evidence"][topic]["observation_only"]=True
    if fault=="changed":b["passages"][act]["quote"]="Construction completed"
    if fault=="cycle":b["evidence"][topic]["requires"]=[act]
    if fault=="contradictory":b["discrepancy"]={"staff":"2025-04-02"}
    with pytest.raises(ValueError):
        dc.closure(dc.ordered(b),[3])


@pytest.mark.parametrize("direct",[False,True])
def test_fresh_prose_record_has_no_failure_prerequisite_and_replays(tmp_path,monkeypatch,direct):
    from test_agent_desk import setup
    from efficient_review import Direct
    import agent_desk as desk
    from store import dump
    rows=[unit("Board meeting 2025-01-01",date_role="meeting",iso="2025-01-01"),
          unit("El embarcadero fue aprobado.",english=["The canoe launch was approved."])]
    f=setup(tmp_path,[rows])
    seen=[]
    def respond(request,views,check,record_id):
        stage=request["stage"]
        seen.append(stage)
        record_id("thread","actor-"+stage)
        record_id("turn","turn-"+stage)
        if stage in ("read","check_read"):
            reply=account(deepcopy(rows))
            reply["source"].update(purpose="Proceedings",reason="Municipal minutes")
            reply.update(coverage="Whole meeting")
            reply["pages"][0]["observation"]="Meeting record"
            if stage=="check_read":
                reply["pages"][0]["units"][1]["english"]=["Approved the canoe launch."]
        elif stage=="review_source":
            reply=dict(source=dict(choose="second",reason="Identical issuer",uncertainty=""),groups=[group(2)])
        elif stage in ("decide","independent"):
            assert set(request["input"])=={"passages","unresolved","outcomes"}
            assert "Approved the canoe launch." in dump(request["input"])
            reply=dict(actions=[record(2)],unresolved=[],coverage=stage)
        else:
            assert stage=="compare"
            reply=dict(groups=[ruling([1],[1])])
        return dump(reply),dict(id="turn-"+stage,model=request["profile"]["model"],
                                 usage=dict(inputTokens=100,outputTokens=25,totalTokens=125))
    with desk.transfer.workspace(f.work,write=True) as db:
        rec,doc=desk.scope.selected(db)
        desk.pipeline.prepare(db,doc["key"],f.work)
        rec,doc=desk.scope.selected(db)
        source=rec["selected"]["source"]
        grant=dict(plan=desk.plan(source,f.work,"private_sol_medium"),synthetic=True)
        (f.work/"research").mkdir()
        for replay in (False,True):
            cls=Direct if direct else dc.DecisionReview
            review=cls(f.work,doc,source,grant,lambda:None,respond,replay,paths=f.paths)
            b=rr.align_source(review,*rr.pair(review))
            result=dc.decide(review,b)
            assert len(result["private"])==1 and review.tokens==750
    assert seen==["read","check_read","review_source","decide","independent","compare"]
    with pytest.raises(ValueError):
        rr.current(f.work)
