"""Independent adjudication contracts. Invented municipal examples, local transport only."""
from copy import deepcopy
import pytest

import agent_desk as desk
import agent_review as ar
from store import dump
from test_agent_desk import Fake, action, offline, private_only, setup, unit, vote
from test_agent_verification import account, book, grouped


def needs(*units):
    return dict(kind="requires",links=[dict(page=1,unit=n) for n in units])


def context(n):
    return dict(unit=n,page=1,view="P1",reason="Explains the choice without conditioning it.")


def resolution():
    return grouped([1],[1],1,choose="second",requires=[1],
                   reason="The heading supplies the subject. The minutes state approval separately.",
                   uncertainty="No separate finding on the justification.")


def test_private_cycle_resolution_and_conserved_proof(tmp_path):
    # The references use physical unit numbers. The disputed excerpt begins at unit 2.
    rows=[[unit("Library Board 2025-01-01",date_role="meeting",iso="2025-01-01"),
           unit("La bibliothèque est approuvée.",english=["The library is approved."],impact=needs(1,3)),
           unit("Accessibilité",english=["Accessibility"],impact=needs(2))]]
    data=dict(meeting=dict(at=1,authority="Library Board",number=None,meeting_type="Meeting"),
              context=[dict(at=[1,3],reason="Heading and separate rationale")],tables=[],coverage="Full",
              actions=[action(2,subject="library")])
    f=setup(tmp_path,rows)
    def change(stage,answer,req,views):
        if stage=="read":
            draft,=views.read(dict(draft=dump(answer)))
            assert "circular support via P1 unit 3" in draft["text"]
        if stage=="check_read":
            answer["pages"][0]["units"][1]["impact"]=needs(1)
        if stage=="resolve_read":
            context_rows=req["input"]["disputes"]["linked_context"]
            assert [(u["reader"],u["unit"]) for u in context_rows]==[("first",1),("first",3),("second",1)]
            g=resolution()
            answer["groups"]=[g]
            draft,=views.read(dict(draft=dump(answer)))
            assert "circular prerequisite" in draft["text"]
            g["support"].update(use="passage",context_only=[context(3)])
        if stage in ("extract","check_extract"):
            passage=req["input"]["passages"][1]
            assert passage["requires"]==[1] and passage["limited"]
            assert "context_only" not in dump(req["input"]) and "Explains the choice" not in dump(req)
    task=Fake(rows,data,change)
    result=desk.run(f.work,simulate=task)
    assert task.calls==["read","check_read","resolve_read","extract","check_extract"]
    first,second,third=result["book"]["passages"]
    assert result["book"]["evidence"][second]["requires"]==[first]
    assert result["book"]["evidence"][third]["requires"]==[second]
    row=result["book"]["pages"][0]["regions"][1]
    assert row["context_only"][third]["view"]=="P1"
    assert result["private"].keys()=={second} and not result["verified"]
    private_only(f,result)


@pytest.mark.parametrize("damage",["shared","unsupported","duplicate","wrong_unit","unissued","self",
                                   "unexplained","no_limit","foreign_render","invalid_link","no_ruling"])
def test_disputed_link_cannot_silently_disappear(damage):
    rows=[unit("Title"),unit("Grant renewed",impact=needs(1,3)),unit("Other clause",impact=needs(2))]
    peer=deepcopy(rows)
    peer[1].update(impact=needs(1),english=["Renewal of grant"])
    g=resolution()
    c=context(3)
    if damage=="shared":peer[1]["impact"]=needs(1,3)
    if damage=="unsupported":g["support"]["requires"].append(dict(page=1,unit=3))
    if damage=="wrong_unit":c["unit"]=4
    if damage=="self":c["unit"]=2
    if damage=="unissued":c["view"]="R9000"
    if damage=="unexplained":c["reason"]=" "
    if damage=="no_limit":g["uncertainty"]=""
    if damage=="invalid_link":rows[1]["impact"]=needs(1,3,6)
    if damage!="no_ruling":
        g["support"].update(use="passage",context_only=[c,c] if damage=="duplicate" else [c])
    if damage=="foreign_render":c["view"]="R2"
    views=dict(P1=dict(page=1,pdf="a",render="x"))
    arbiter=dict(views,R2=dict(page=1,pdf="a",render="different"))
    result=ar.translated(account(rows),account(peer),dict(groups=[g]),[views,views],None,arbiter)
    lines=ar.neutral(result)["passages"]
    assert not lines[0].get("observation_only") and all(line["observation_only"] for line in lines[1:])
    assert ar.alignment_issues(result)


@pytest.mark.parametrize("change",["role","currency","sign","owner","mark","blank","no_reason"])
def test_limited_observations_cannot_supply_terms(change):
    a=unit("Tasa -30 USD",finance="bid",english=["Fee -30 USD"])
    b=dict(a,finance="other")
    g=grouped([1],[1],1,uncertainty="Disputed purpose")
    g["support"].update(use="literal",context_only=[])
    if change in ("currency","sign","owner"):
        b["original"],b["english"]={"currency":("Tasa -30 EUR",["Fee -30 EUR"]),
                                     "sign":("Tasa 30 USD",["Fee 30 USD"]),
                                     "owner":("Sala -30 USD",["Hall -30 USD"])}[change]
    if change=="mark":b["state"]="marked"
    if change=="blank":b["state"]="blank"
    if change=="no_reason":g["uncertainty"]=""
    result=book([a],[b],[g])
    if change=="role":
        p,=ar.neutral(result)["passages"]
        assert p["limited"] and p["observation_only"] and "finance" not in p
        assert p["text"]=="Fee -30 USD" and not ar.alignment_issues(result)
    else:
        assert not result["passages"] and result["missing"] and ar.alignment_issues(result)


def decide(x,y,ruling):
    rows=[unit("Transit Board 2025-01-01",date_role="meeting",iso="2025-01-01"),
          unit("East plan 3 including ferries and trains"),unit("West plan including trams"),
          unit("The board approved the plans."),unit("The board deferred the route extension.")]
    checked=book(rows,deepcopy(rows),[])
    raw=[dict(meeting=dict(at=1,authority="Transit Board",number=None,meeting_type="Meeting"),
              actions=[proposal,action(5,type="deferred",scope="preliminary")],tables=[],
              context=[dict(at=[1],reason="Identity")],coverage="All") for proposal in (x,y)]
    cases=[ar.assemble(data,checked) for data in raw]
    assert all(not case["failures"] for case in cases)
    delta,_=ar.differences(*cases,raw,checked)
    if x["depends"] or y["depends"]:
        linked,=ar.decision_disputes(ar.neutral(checked),delta,raw)["disputes"]["linked_context"]
        assert linked["at"]==5 and "reason" not in linked
    parsed=ar.parse(dump(dict(pairs=[ruling])),ar.ruling_schema(delta))
    result=ar.reconcile(*cases,raw,checked,parsed)
    return result,ar.decision_issues(*cases,parsed,list(checked["passages"]),result)


def proposal():
    return action(4,subject="plans",evidence=[dict(at=[2,3],role="adopted")],
                  facts=[dict(at=2,kind="component",value="East plan 3 including ferries and trains",component=None),
                         dict(at=3,kind="component",value="West plan including trams",component=None)])


@pytest.mark.parametrize("change",["complete","different","missing","wrong","shorter","number","scope","hold"])
def test_extent_of_two_independently_cited_components(change):
    a,b=proposal(),proposal()
    b["facts"][0]["value"]="East plan 3"
    b["facts"][1]["value"]="West plan"
    g=vote(first=4,second=4,basis=[2,3,4],reason="Both adopt the complete plans, one quotes headings.")
    if change=="different":
        b["facts"][1]["value"]="trams"
        a["facts"][1]["value"]="West plan"
    if change=="number":b["facts"][0]["value"]="East plan"
    if change=="missing":g["basis"]=[2,3]
    if change=="wrong":g["basis"]=[1,2,3,4]
    if change=="shorter":g["choose"]="second"
    if change=="scope":b.update(type="recommended",scope="preliminary")
    if change=="hold":g.update(choose="withhold",basis=[])
    result,issues=decide(a,b,g)
    assert [x["type"] for x in result["verified"].values()]==["deferred"]
    assert not result["complete"]
    assert bool(result["private"])==(change=="complete")
    if change=="complete":
        item,=result["private"].values()
        assert item["adjudication"]==g and item["facts"] and item["private_limits"]
    if change=="missing":
        assert "incomplete basis" in dump(issues)
        assert list(result["failures"].values())==["Unsupported or materially disputed decision"]
    assert bool(issues)==(change not in ("complete","hold"))


@pytest.mark.parametrize("change",["supported","swap","invent","no_reason","no_link","no_proof","omit"])
def test_one_sided_action_dependencies(change):
    a,b=proposal(),proposal()
    b["depends"]=[5]
    link=dict(at=5,reason="Separate referral. It is not a condition of adopting the plans.")
    g=vote(first=4,second=4,basis=[4],context_only=[link],uncertainty="No finding on implementation")
    if change=="swap":a,b=b,a;g["choose"]="second"
    if change=="invent":link["at"]=99
    if change=="no_reason":link["reason"]=""
    if change=="no_link":g["context_only"]=[]
    if change=="no_proof":g["basis"]=[]
    if change=="omit":del g["context_only"]
    result,issues=decide(a,b,g)
    good=change in ("supported","swap")
    assert bool(result["private"])==good and bool(issues)!=good
    assert len(result["verified"])==1 and not result["complete"]


@pytest.mark.parametrize("change",["resolved","reverse","unbound","number","withhold","missing","blank"])
def test_source_resolution_preserves_a_whole_account_privately(change):
    a,b=proposal(),proposal()
    b.update(type="recommended",scope="preliminary")
    a["facts"][1]["value"]="West plan"
    b["facts"][1]["value"]="trams"
    g=vote(first=4,second=4,basis=[2,3,4],uncertainty="Implementation is unknown.",
           resolution="The vote approves the plans. Trams identifies the same western proposal.")
    if change=="reverse":a,b=b,a;g["choose"]="second"
    if change=="unbound":g["basis"]=[1,2,3,4]
    if change=="missing":g["basis"]=[4]
    if change=="blank":g["resolution"]=" "
    if change=="number":b["facts"][0]["value"]="East plan"
    if change=="withhold":g.update(choose="withhold",basis=[])
    result,issues=decide(a,b,g)
    ok=change in ("resolved","reverse")
    assert bool(result["private"])==ok
    assert bool(issues)==(not ok and change!="withhold")
    assert [x["type"] for x in result["verified"].values()]==["deferred"]
    if ok:
        item,=result["private"].values()
        assert item["type"]=="approved" and item["adjudication"]==g
        assert item["private_limits"]["adjudication"]==[g["uncertainty"]]


@pytest.mark.parametrize("change",["merged","cycle","self","repeat","missing"])
def test_combined_passage_keeps_external_prerequisites(change):
    left=[unit("Transport plan"),unit("Route proposed",impact=needs(1)),
          unit("Approved",impact=needs(2)),unit("Notify",impact=needs(3))]
    right=[unit("Transport plan"),unit("Route proposed Approved",impact=needs(1)),
           unit("Notify",impact=needs(2))]
    if change=="cycle":left[1]["impact"]=needs(3)
    if change=="self":left[2]["impact"]=needs(3)
    if change=="repeat":left[2]["impact"]=needs(2,2)
    if change=="missing":left[2]["impact"]=needs(9)
    groups=[vote(page=1,first=[1,2],second=[1],choose="second"),
            vote(page=1,first=[3],second=[2])]
    result=book(left,right,groups)
    title,decision,notify=result["passages"]
    if change=="merged":
        assert result["evidence"][decision]["requires"]==[title]
        assert result["evidence"][notify]["requires"]==[decision]
        assert not ar.alignment_issues(result)
    else:
        assert result["evidence"][decision]["observation_only"]
        assert result["evidence"][notify]["observation_only"]


@pytest.mark.parametrize("change",["qualified","wrong_role","conflict","withhold","missing","invalid","no_year"])
def test_source_readers_establish_written_month_with_context(change):
    stamp=unit("du 7 avril 2025",english=["Of 7 April 2025"],iso="2025-04-07",
               date_role="meeting",impact=needs(1))
    if change=="missing":stamp["impact"]=needs(99)
    if change=="invalid":stamp["iso"]="2025-04-31"
    if change=="no_year":stamp.update(original="du 7 avril",english=["Of 7 April"],iso=None)
    left=[unit("Library board"),stamp]
    peer=deepcopy(left)
    peer[1]["english"]=["Dated "+stamp["english"][0].removeprefix("Of ")]
    if change=="wrong_role":peer[1]["date_role"]="signature"
    if change=="conflict":peer[1]["iso"]="2025-07-04"
    g=vote(page=1,first=[1],second=[1],uncertainty="Does not establish the signing date.")
    if change=="withhold":g["choose"]="withhold"
    result=book(left,peer,[g])
    assert result["can_extract"]==(change=="qualified")
    if change=="qualified":
        assert ar.contract.source_date(result["pages"])["value"]=="2025-04-07"
        line=ar.neutral(result)["passages"][1]
        assert line["requires"]==[1] and line["limited"]
    else:
        assert not result["pages"][0]["source_date"]


def test_calendar_normalization_does_not_invent_literal_numbers():
    x=unit("ט״ו אדר תשפ״ג",english=["ט״ו Adar תשפ״ג"],date_role="document",iso="2023-03-08")
    y=dict(x,english=["15 Adar 5783"])
    g=vote(page=1,first=[1],second=[1],choose="second",uncertainty="Conflicting datelines")
    result=book([x],[y],[g])
    row,=result["pages"][0]["regions"]
    assert row["date_observation"]==dict(role="document",value=x["iso"],original=x["original"],
                                         observation_only=True)
    assert not result["dates"] and not result["passages"] and not result["can_extract"]
    g["choose"]="withhold"
    assert "date_observation" not in book([x],[y],[g])["pages"][0]["regions"][0]


def test_translated_designation_is_bound_to_original():
    x=unit("עו״ד בן",english=["Attorney Ben"])
    y=dict(x,english=["עו״ד (attorney) Ben"])
    g=vote(page=1,first=[1],second=[1],choose="second",uncertainty="Spelling uncertain")
    result=book([x],[y],[g])
    k,=result["passages"]
    assert result["evidence"][k]["source_labels"]==["עו״ד"] and k in result["limited"]
    assert not book([dict(x,original="רו״ח בן")],[y],[g])["passages"]


def test_private_review_from_spelled_date_through_decision(tmp_path):
    rows=[[unit("Library Board"),unit("1er janvier 2025",english=["1 January 2025"],
           date_role="meeting",iso="2025-01-01",impact=needs(1)),
           unit("La bibliothèque est approuvée.",english=["The library is approved."])]]
    data=dict(meeting=dict(at=1,authority="Library Board",number=None,meeting_type="Meeting"),
              context=[dict(at=[1,2],reason="Heading and date")],tables=[],coverage="Full",
              actions=[action(3,subject="library")])
    f=setup(tmp_path,rows)
    def change(stage,answer,req,views):
        if stage=="check_read":
            answer["pages"][0]["units"][1]["english"]=["January 1, 2025"]
        if stage=="resolve_read":
            answer["groups"][0]["uncertainty"]="Record preparation date unknown."
        if stage=="check_extract":
            answer["actions"][0].update(type="recommended",scope="preliminary")
            answer["meeting"]["meeting_type"]="Board session"
        if stage=="resolve_extract":
            assert req["input"]["passages"][1]["requires"]==[1]
            answer["meeting"].update(resolution="Passage 1 names the board.",
                                     uncertainty="Session number unknown.")
            answer["pairs"][0].update(basis=[3],resolution="Passage 3 records approval, beyond a recommendation.")
            draft,=views.read(dict(draft=dump(answer)))
            assert not views.draft["issues"],draft["text"]
    task=Fake(rows,data,change)
    result=desk.run(f.work,simulate=task)
    assert task.calls==["read","check_read","resolve_read","extract","check_extract","resolve_extract"]
    assert result["meeting"]["meeting_type"]=="Board session"
    item,=result["private"].values()
    assert item["type"]=="approved" and item["adjudication"]["basis"]==[3]
    assert "Session number unknown." in item["private_limits"]["coverage"]
    assert not result["verified"]
    private_only(f,result)


@pytest.mark.parametrize("case",["shared","operative_only","unshared","missing","duplicate","unissued",
                                 "withhold","number","legacy","reverse","support_only"])
def test_resolution_separates_cited_context_from_operative_proof(case):
    a,b=proposal(),proposal()
    for item in (a,b):
        item["evidence"].append(dict(at=[1],role="identity"))
    a["facts"].append(dict(at=4,kind="reference",value="the plans",component=None))
    b["reason"]="The board refers to the plans in its approval."
    g=vote(first=4,second=4,basis=[1,2,3,4],
           resolution="Both identify the plans. The first also indexes the same words.")
    if case=="operative_only":g["basis"].remove(1)
    if case=="unshared":b["evidence"].pop()
    if case=="missing":g["basis"].remove(3)
    if case=="duplicate":g["basis"].append(4)
    if case=="unissued":g["basis"].append(99)
    if case=="withhold":g.update(choose="withhold",basis=[])
    if case=="number":
        for item in (a,b):
            item["evidence"][0]["role"]="continuation"
        a["facts"][-1].update(at=2,kind="identifier",value="3")
    if case=="legacy":del g["resolution"];g["basis"].remove(1)
    if case=="reverse":a,b=b,a;g["choose"]="second"
    if case=="support_only":a["facts"][-1].update(at=1,value="Transit Board")
    result,issues=decide(a,b,g)
    ok=case in ("shared","operative_only","reverse")
    assert bool(result["private"])==ok
    assert bool(issues)==(not ok and case!="withhold")
    assert [x["type"] for x in result["verified"].values()]==["deferred"]
    if ok:
        decision,=result["private"].values()
        assert decision["adjudication"]==g and len(decision["operative"])==3
        identity,=[k for k,r in decision["evidence_roles"].items() if r=="identity"]
        assert identity not in decision["operative"]
        assert any(f["kind"]=="reference" for f in decision["facts"])


@pytest.mark.parametrize("choice",["first","second"])
def test_reordered_blocks_do_not_overwrite_an_interior_agreement(choice):
    a=account([unit("Left block"),unit("Right block"),unit("Last")])
    b=account([unit("Right block",english=["Right panel"]),unit("Left block"),unit("Last")])
    delta=ar.read_differences(a,b)
    assert ar.common_positions(delta["pages"][0])==[(1,2)]
    group=vote(page=1,first=[2],second=[1],choose=choice)
    resolution=ar.restore_agreements(delta,dict(groups=[group]))
    result=ar.translated(a,b,resolution,[dict(P1=dict(page=1))]*2,None)
    captions=["Left block","Right block"] if choice=="first" else ["Right panel","Left block"]
    assert [p["quote"] for p in result["passages"].values()]==[*captions,"Last"]
    assert not result["missing"] and not ar.alignment_issues(result)


def test_cannot_join_across_fixed_position_in_either_account():
    a=account([unit("Left"),unit("Bridge"),unit("Right")])
    b=account([unit("Left Right"),unit("Bridge"),unit("Other")])
    delta=ar.read_differences(a,b)
    group=vote(page=1,first=[1,3],second=[1])
    resolution=ar.restore_agreements(delta,dict(groups=[group]))
    result=ar.translated(a,b,resolution,[dict(P1=dict(page=1))]*2,None)
    assert [p["quote"] for p in result["passages"].values()]==["Bridge"]
    assert result["missing"] and ar.alignment_issues(result)
