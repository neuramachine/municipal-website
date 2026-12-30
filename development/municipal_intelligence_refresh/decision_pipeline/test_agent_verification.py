"""Offline evidence-bound examples. No model, municipal data or grading labels."""
from contextlib import contextmanager
from copy import deepcopy
import json
import pytest

import agent_desk as desk
import agent_evidence as ev
import agent_review as ar
from store import dump
from test_agent_desk import Fake, action, decisions, pages, setup, unit, vote, offline, REAL_TRANSPORT


def account(units):
    return dict(source=dict(eligibility="original",issuer="District"),
                pages=[dict(page=1,units=units)])


def book(left,right,groups,views=None):
    a,b=account(left),account(right)
    resolution=dict(groups=groups) if groups else {}
    delta=ar.read_differences(a,b)
    assert ar.parse(dump(resolution),ar.ruling_schema(delta))==resolution
    return ar.translated(a,b,resolution,views or [dict(P1=dict(page=1))]*2,None,
                         adjudicator=dict(P1=dict(page=1)))


def grouped(first,second,*retain,requires=(),peer=None,**kw):
    return vote(page=1,first=first,second=second,
                support=dict(view="P1",retain=list(retain),peer=list(peer or range(1,len(second)+1)),requires=[dict(page=1,unit=n) for n in requires]),**kw)


def test_qualified_issuer_choice_only_permits_private_investigation(tmp_path):
    rows = pages()
    f = setup(tmp_path,rows)
    note = "Individual recorder unknown. The issuing office is established."
    def change(stage,answer,req,views):
        if stage=="check_read":
            answer["source"]["issuer"] = "Katzrin Council"
        if stage=="resolve_read":
            answer["source"] = vote(choose="second",uncertainty=note)
        if stage in ("extract","check_extract"):
            assert note not in dump(req)
    result = desk.run(f.work,simulate=Fake(rows,change=change))
    checked = result["book"]
    assert checked["kind"]=="original" and checked["can_extract"]
    assert checked["source"]["issuer"]=="Katzrin Council" and checked["source"]["limitation"]==note
    assert not checked["missing"] and not checked["limited"]
    assert len(result["private"])==3 and not result["verified"] and not result["complete"]
    assert not desk.transfer.status(f.work)["register_admitted"]


@pytest.mark.parametrize("eligibility,choice",[
    ("original","withhold"),("uncertain","first"),("context","first")])
def test_source_conflict_cannot_be_settled_by_a_qualified_choice(eligibility,choice):
    a,b = [account([unit("Minutes 2024-02-01",date_role="meeting",iso="2024-02-01")]) for _ in range(2)]
    b["source"].update(eligibility=eligibility,issuer="Regional Office")
    ruling = vote(choose=choice,uncertainty="Issuing authority unresolved")
    result = ar.translated(a,b,dict(source=ruling),[dict(P1=dict(page=1))]*2,None)
    assert result["meeting"]=="2024-02-01" and result["kind"]=="uncertain"
    assert not result["can_extract"] and result["source"] is None


def test_checked_heading_keeps_literal_date_and_binds_iso_across_a_layout_dispute():
    heading = unit("Réunion 1.2.2024",english=["Meeting 1.2.2024"],form="header",
                   date_role="meeting",iso="2024-02-01")
    prose = dict(heading,form="text",english=["Session on 1.2.2024"])
    result = book([heading],[prose],[grouped([1],[1],1)])
    proof = ar.contract.source_date([ar.inv.checked_page(result["pages"][0])])
    assert result["can_extract"] and proof["value"]==result["meeting"]=="2024-02-01"
    assert proof["quote"]=="[[HEAD]] |Meeting 1.2.2024 (2024-02-01)|"
    pid, = result["passages"]
    assert pid in result["limited"] and result["evidence"][pid]["original"]==heading["original"]
    assert heading["english"]==["Meeting 1.2.2024"]


@pytest.mark.parametrize("form",["header","row"])
def test_annotate_only_the_verified_date_cell(form):
    cells = ["Panel 7","01/03/2024",""]
    u = unit("|"+"|".join(cells)+"|",english=cells,form=form,date_role="meeting",iso="2024-03-01")
    result = book([u],[u],[])
    assert result["can_extract"]
    passage, = result["passages"].values()
    assert passage["cells"]==["Panel 7","01/03/2024 (2024-03-01)",""]
    literal = dict(u,original="2024-03-01",english=["2024-03-01"])
    assert ar.line(literal).count("2024-03-01")==1


def test_meeting_annotation_cannot_turn_a_financial_date_cell_into_an_amount():
    header = unit("Vendor|Bond|Day",form="header",finance="guarantee",english=["Vendor","Bond","Day"])
    row = unit("V|950|1.2.2024",form="row",finance="guarantee",english=["V","950","1.2.2024"],
               date_role="meeting",iso="2024-02-01")
    result = book([header,row],[header,row],[])
    _,k = result["passages"]
    claim = dict(at=2,subject_column=1,column=2,function="guarantee",currency=None,
                 unit=None,scale=None,stage=None,period=None,vat=None)
    item = dict(summary="V",evidence_roles={k:"related_row"},evidence_ids=list(result["passages"]))
    assert ar.supporting_amount(claim,k,result,item)["value"]=="950"
    with pytest.raises(ValueError,match="Missing printed amount"):
        ar.supporting_amount(dict(claim,column=3),k,result,item)
    assert result["passages"][k]["cells"]==row["english"]


@pytest.mark.parametrize("original,english,iso",[
    ("1.2.24",["1.2.24"],"2024-02-01"),
    ("1.2.2024",["1.2.2024"],"2024-01-02"),
    ("1.2.2024",["1.2.2024"],None),
    ("31.2.2024",["31.2.2024"],"2024-02-31"),
    ("1.2.2024|3.2.2024",["1.2.2024","3.2.2024"],"2024-02-01"),
    ("1.2.2024|2024-03-05",["1.2.2024","2024-03-05"],"2024-02-01"),
    ("1.2.2024|Panel",["Panel","1.2.2024"],"2024-02-01")])
def test_no_new_date_proof_without_a_unique_supported_literal(original,english,iso):
    u = unit(original,english=english,form="header",date_role="meeting",iso=iso)
    result = book([u],[u],[])
    assert not result["can_extract"] and not result["pages"][0]["source_date"]


def test_disputed_dates_and_roles_stay_blocked():
    u = unit("1.2.2024",form="header",date_role="meeting",iso="2024-02-01")
    other = unit("2.2.2024",form="header",date_role="meeting",iso="2024-02-02")
    for peer in (other,dict(u,date_role="opening")):
        assert not book([u],[peer],[grouped([1],[1],1)])["can_extract"]
    assert not book([u,other],[u,other],[])["can_extract"]


@pytest.mark.parametrize("language,original,second",[
    ("French","Le conseil reporte le projet.","Le conseil reporte le projet"),
    ("Japanese","委員会は審議を延期。","委員会は審議を延期"),
    ("Spanish","La junta aplaza el estudio.","La junta aplaza el estudio")])
def test_literal_variation_is_private_and_bound(language,original,second):
    a=unit(original,english=["The board deferred consideration."])
    b=unit(second,english=["Consideration was postponed by the board."])
    g=vote(page=1,first=[1],second=[1],uncertainty="Next meeting not stated")
    result=book([a],[b],[g])
    k,=result["passages"]
    assert result["passages"][k]["quote"]==a["english"][0]
    assert result["limited"][k]==[g["uncertainty"]]
    assert all(result["evidence"][k]["evidence"])


@pytest.mark.parametrize("failure",["none","negated","opposed","wrong_mark","wrong_number","wrong_role",
                                     "foreign","bad_unit","off_page","missing_source","unissued_review"])
def test_no_vote_can_manufacture_evidence(failure):
    a=unit("Authorize park works.")
    b=dict(a,english=["Park works authorized."])
    g=grouped([1],[1],1,uncertainty="Contract date unknown",
              reason="Both complete readings support this act after independent inspection.")
    if failure=="negated":
        b.update(original="Do not authorize park works.",english=["Park works not authorized."])
    if failure=="opposed":
        b["english"]=["Authorization declined."]
        g.update(choose="withhold",reason="Readers disagree about negation on page one")
    if failure=="wrong_mark":
        b.update(state="signature_only")
    if failure=="wrong_number":
        b.update(original="Authorize park works 901",english=["Authorize park works 901"])
    if failure=="wrong_role":
        b.update(finance="award")
        a.update(finance="guarantee")
    if failure=="unissued_review":g["support"]["view"]="R12345"
    if failure=="foreign":b.update(view="R0000000000000000")
    if failure=="off_page":b.update(view="P2")
    if failure=="bad_unit":g.update(second=[998])
    if failure=="missing_source":b.update(original="")
    result=book([a],[b],[g])
    if failure=="none":
        assert result["limited"]
    else:
        assert not result["passages"] and result["missing"]
        if failure=="bad_unit":assert "region alignment" in dump(ar.alignment_issues(result))


@pytest.mark.parametrize("damage",["none","missing_binding","self","missing_context","material","bad_view",
                                    "wrong_date","unsupported_authority","signature_alone","bad_subset"])
def test_partial_ruling_propagates_through_both_reviews(tmp_path,damage):
    # Same visual source, separate acts. One account splits a marginal uncertainty.
    rows=[[unit("Comité 2025-01-01",english=["Committee 2025-01-01"],date_role="meeting",iso="2025-01-01"),
           unit("Le musée est approuvé.",english=["The museum is approved."]),
           unit("Annexe",state="unreadable",english=[],reason="Marginal note",impact=None),
           unit("Après inspection",english=["After inspection"]),
           unit("Maire [signé] approuve.",english=["Mayor [signed] approves."],state="signed_action",
                date_role="separate_action"),
           unit("Date ___",state="blank",date_role="signature"),
           unit("Cachet",state="stamped",english=["Seal"])]]
    if damage=="material":
        rows[0][2].update(impact=dict(kind="material",links=[dict(page=1,unit=2)]))
    f=setup(tmp_path, rows)
    acts=[action(2,evidence=[dict(role="continuation",at=[3])],limitations=["Unresolved margin"],
                 independence="The recorded museum act and inspection term are clear."),
          action(4,who="Mayor",when="signature",limitations=["No date"],evidence=[dict(role="signature",at=[5])],
                 independence="The separate signature and disposition both appear.")]
    prop=dict(meeting=dict(at=1,authority="Committee",number=None,meeting_type="Meeting"),
              coverage="Read complete form",context=[dict(at=[1,6],reason="Heading and seal")],
              tables=[],actions=acts)
    def change(s,a,req,v):
        if s=="check_read":
            u=a["pages"][0]["units"]
            u[1]["english"]=["The museum received approval."]
            u[4]["date_role"]="none"
            u[5:]=u[5:][::-1]
        if s=="resolve_read":
            # First and second positions refer to the excerpt, which begins after the date.
            dep={"missing_binding":900,"self":2}.get(damage,4)
            page,=req["input"]["disputes"]["pages"]
            # The agreed inspection term stays at physical unit 4, outside the dispute.
            assert [u["pos"] for u in page["first"]]==[1,2,4,5,6]
            a["groups"]=[grouped([1,2],[1,2],1,peer=[1],requires=[dep],uncertainty="Marginal detail unresolved",
                                 reason="The grant stands independently but requires inspection"),
                         vote(page=1,first=[4],second=[4]),
                         vote(page=1,first=[5,6],second=[5,6],uncertainty="Signing day blank")]
        if s in ("extract","check_extract"):
            packet=req["input"]["passages"]
            assert "Marginal detail unresolved" not in dump(req)
            if damage in ("missing_binding","self"):assert packet[1]["observation_only"]
            else:assert packet[1]["requires"]==[3]
            if damage=="missing_context":
                a["actions"][0]["evidence"]=[]
                a["context"][0]["at"].append(3)
            if damage=="unsupported_authority":a["actions"][1]["who"]="Chair"
            if damage=="signature_alone":a["actions"][1]["at"]=6
            if damage=="wrong_date":
                a["actions"][1]["facts"]=[dict(at=1,kind="date",role="signature",value="2025-01-01",
                    owner=None,component=None,unit=None,subject="Mayor")]
    if damage in ("bad_view","bad_subset"):
        x=unit("Budget approved")
        y=unit("Schedule unclear",state="unreadable",english=[],reason="Torn")
        right=[dict(x,english=["The budget was approved"]),dict(y,reason="Smudged")]
        if damage=="bad_view":right[0]["view"]="foreign"
        g=grouped([1,2],[1,2],1 if damage=="bad_view" else 9,peer=[1],uncertainty="Damaged schedule")
        assert not book([x,y],right,[g])["passages"]
        return
    r=desk.run(f.work,simulate=Fake(rows,prop,change))
    assert not r["verified"] and not r["complete"]
    private={a["authority"]:a for a in r["private"].values()}
    assert ("Committee" in private)==(damage not in ("missing_binding","self","missing_context","material"))
    assert ("Mayor" in private)==(damage not in ("unsupported_authority","wrong_date","signature_alone"))
    if "Mayor" in private:
        assert private["Mayor"]["action_date"] is None and private["Mayor"]["date_status"]=="blank"
    if "Committee" in private:
        assert "After inspection" in private["Committee"]["summary"]
        assert "Marginal detail unresolved" in dump(private["Committee"]["private_limits"])


@pytest.mark.parametrize("change",["same","moved","digits","currency","owner","purpose","blank"])
def test_column_conservation_with_detached_note(change):
    head=unit("Owner|Cap|Price|Notes",english=["Owner","Cap","Price","Notes"],form="header",finance="budget")
    first=unit("Pool | 510 | |",english=["Pool","510","",""],form="row",finance="budget")
    date=unit("2024-07-01",date_role="other",iso="2024-07-01")
    second=unit("Pool | 510 | | 2024-07-01",english=["Pool","510","","2024-07-01"],
                form="row",finance="budget",date_role="other",iso="2024-07-01")
    if change=="moved":second["english"][1:3]=["","510"]
    if change=="digits":second["english"][1]="0510"
    if change=="currency":second["english"][1]="USD 510"
    if change=="owner":second.update(original="Library | 510 | | 2024-07-01",
                                      english=["Library","510","","2024-07-01"])
    if change=="purpose":second.update(finance="bid")
    if change=="blank":second["english"][0]=""
    g=grouped([1,2],[1],1,2,uncertainty="Date function unknown")
    result=book([head,first,date],[head,second],[g])
    packet=ar.neutral(result)["passages"]
    if change=="same":
        assert len(packet)==3 and packet[1]["header"]==1 and packet[1]["limited"]
        assert packet[1]["text"]=="|Pool|510|||"
    else:
        assert len(packet)==1 and result["missing"]


@pytest.mark.parametrize("change",["reason","context","withheld","missing","opposite","wrong_basis","wrong_price","missing_pair"])
def test_condition_in_prose_never_becomes_strict(tmp_path,change):
    rows=pages()
    rows[-1].append(unit("Only after soil testing",2))
    f=setup(tmp_path,rows)
    data=decisions()
    x=data["actions"][1]
    x["evidence"]=[dict(role="condition",at=[9])]
    x["facts"].append(dict(kind="condition",at=9,value="Only after soil testing",component=None))
    x["limitations"]=["No testing date supplied"]
    def edit(s,a,req,v):
        if s=="check_extract":
            y=a["actions"][1]
            y["facts"].pop()
            y["reason"]="Soil testing is also required for the recommendation."
            if change=="opposite":y["type"]="approved"
            if change=="context":y["evidence"]=[dict(role="context",at=[9])]
            if change=="missing":y["evidence"]=[]
            if change=="wrong_price":y["facts"].append(dict(kind="condition",value="USD 50",at=9,component=None))
        if s=="resolve_extract":
            a["pairs"]=[vote(first=5,second=5,basis=[9],reason="Both bind the same test to the proposal")]
            if change=="withheld":a["pairs"][0].update(choose="withhold",basis=[])
            if change=="wrong_basis":a["pairs"][0]["basis"]=[4]
            if change=="missing_pair":a["pairs"]=[]
    result=desk.run(f.work,simulate=Fake(rows,data,edit))
    assert not result["complete"]
    assert all(x["type"]!="recommended" for x in result["verified"].values())
    found=[v for v in result["private"].values() if v["type"]=="recommended"]
    assert bool(found)==(change in ("reason","context"))
    if change=="missing_pair":
        assert "Incomplete or repeated decision match" in dump(result["concerns"])
        assert [a["type"] for a in result["private"].values()]==["rejected"]
    if found:
        assert found[0]["adjudication"]["basis"]==[9]
        assert "Only after soil testing" in found[0]["summary"]
        assert found[0]["private_limits"]


@pytest.mark.parametrize("case",["confirm","correct","invalid_confirm","direct","invalid_draft"])
def test_same_turn_submission_and_feedback(monkeypatch,case):
    # Real one-turn tool protocol. No login or process.
    v=object.__new__(ev.Views)
    v.files=[];v.history=[];v.draft=None;v.check=lambda:None
    schema=ar.obj(page=ar.INT)
    def validate(raw):
        return [] if ar.parse(raw,schema)["page"]==2 else ["page: reference is not issued"]
    v.validate_draft=validate
    calls=[]
    class Client:
        review_turn="A"
        def turn(self,cwd,profile,packet,**kw):
            calls.append(kw["schema"])
            if case not in ("invalid_confirm","direct"):
                value=2 if case=="confirm" else 10
                res,=kw["source"].read(dict(draft=dump(dict(page=value))))
                assert ("not issued" in res["text"])==(value==10)
                with pytest.raises(ValueError,match="One draft"):
                    v.read(dict(draft="{}"))
            final=dict(page=2) if case in ("correct","direct") else None
            return dump(dict(submission=final)),{}
        def call(self,*args):
            raise AssertionError("No external call")
    @contextmanager
    def isolated(check):
        yield Client(),"."
    monkeypatch.setattr(ev,"isolated",isolated)
    monkeypatch.setattr(ev,"require_profiles",lambda *args:None)
    req=desk.request("read",{},schema,{})
    def send():
        return REAL_TRANSPORT(req,v,lambda:None,lambda *args:None)
    if case=="invalid_confirm":
        with pytest.raises(ValueError,match="No draft"):send()
    else:
        raw,receipt=send()
        assert ar.parse(raw,schema)==dict(page=10 if case=="invalid_draft" else 2)
        assert receipt["submission"]=={"correct":"corrected","direct":"direct"}.get(case,"confirmed_draft")
        if case in ("correct","invalid_draft"):
            assert v.draft["issues"]==["page: reference is not issued"] and "10" in v.draft["raw"]
    assert len(calls)==1 and not v.history


def test_local_feedback_preserves_other_valid_units():
    a=unit("Declare recess")
    b=unit("Approve the plan")
    result=book([a,b],[dict(a,english=["Recess called"]),dict(b,english=["The plan was approved"])],
                [vote(page=1,first=[1],second=[93]),vote(page=1,first=[2],second=[2])])
    assert len(result["missing"])==1 and "region alignment" in dump(ar.alignment_issues(result))
    assert [x["quote"] for x in result["passages"].values()]==["Approve the plan"]
    assert "Declare recess" not in dump(ar.neutral(result))


def test_explicit_separable_proof_with_conflicting_financial_remainder():
    left=[unit("Se abre el parque.",english=["The park opens."]),
          unit("Coste 50",state="ambiguous_amount",english=["Cost 50"],finance="budget")]
    right=[unit("Se abre",english=["Opening"]),unit("el parque.",english=["of the park."]),
           unit("Coste 500",state="contradiction",english=["Cost 500"],finance="budget")]
    g=grouped([1,2],[1,2,3],1,peer=[1,2],uncertainty="Separate cost note disputed",
              reason="Independent opening notice above a separate cost note.")
    b=book(left,right,[g])
    p,=ar.neutral(b)["passages"]
    assert p["limited"] and p["text"]=="The park opens." and len(b["missing"])==1
    assert "50" not in dump(ar.neutral(b)["passages"])
    assert b["pages"][0]["regions"][0]["adjudicator_evidence"]["handle"]=="P1"
    meta,=b["evidence"].values()
    assert [[v["unit"] for v in side] for side in meta["evidence"]]==[[1],[1,2]]
    g["support"]["peer"]=[1,2,3]
    assert not book(left,right,[g])["passages"]


def test_circular_or_missing_prerequisite_only_disables_the_bound_evidence():
    left=[unit("Adopt A"),unit("Adopt B"),unit("Adopt C")]
    right=[dict(u,english=[u["original"]+"."]) for u in left]
    choices=[grouped([1],[1],1,requires=[2]),grouped([2],[2],1,requires=[1]),
             vote(page=1,first=[3],second=[3])]
    b=book(left,right,choices)
    assert [p.get("observation_only",False) for p in ar.neutral(b)["passages"]]==[True,True,False]
    assert len(ar.alignment_issues(b))==2
