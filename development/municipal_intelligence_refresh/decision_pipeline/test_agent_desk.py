"""Focused offline integration tests. Invented PDF text, fake provider and isolated authorities only."""
from copy import deepcopy
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time
import pytest

import agent_desk as desk
import agent_diagnostic as diagnostic
import agent_evidence as evidence
import agent_review as review
import decision_history
import decision_knowledge as knowledge
import decision_transfer as transfer
import desk_scope as scope
import pipeline
import store
from store import dump
from test_decision_transfer import Example

REAL_TRANSPORT = evidence.invoke


def unit(text,n=1,**kw):
    return dict(dict(view=f"P{n}",original=text,english=[text],form="text",state="readable",
                     date_role="none",iso=None,finance="none",impact=None,reason="Visible"),**kw)


def pages(day="2025-01-01"):
    return [[unit("Box opening 2024-12-26", date_role="opening",iso="2024-12-26"),
             unit("Vendor Y guarantee NIS 8240",finance="guarantee")],
            [unit("Roads Committee meeting "+day,2,date_role="meeting",iso=day),
             unit("Vendor Y was disqualified for its guarantee amount",2),
             unit("Recommend Vendor Z subject to inspection",2),
             unit("Council head signed and accepted the recommendation",2,state="signed"),
             unit("Council seal",2,state="stamped"),
             unit("Signature date blank",2,state="blank",date_role="signature")]]


def action(at,**changes):
    return dict(dict(at=at,subject=None,type="approved",scope="authorization",who=None,ref=None,when="meeting",
                     depends=[],evidence=[],facts=[],limitations=[],reason="Operative clause",independence=None),
                **changes)


def terms():
    return dict(kind="amount",at=2,value="NIS 8240",component=None,role="guarantee",subject="Vendor Y",
                function="guarantee",currency="NIS",scale=None,stage=None,period=None,vat=None,
                group=None,part=None,unit=None,owner=None)


def decisions():
    return dict(meeting=dict(at=3,authority="Roads Committee",number=None,meeting_type="Meeting"),
                coverage="All rows and closing considered",context=[dict(at=[1,3],reason="Opening and identity")],
                tables=[],actions=[
        action(4,type="rejected",when="recorded",facts=[terms()],evidence=[dict(role="financial",at=[2])],
               limitations=["Maker and original date not stated"]),
        action(5,type="recommended",scope="preliminary",subject="Vendor Z",
               facts=[dict(kind="condition",at=5,value="subject to inspection",component=None)]),
        action(6,type="accepted",when="signature",who="Council head",depends=[5],
               evidence=[dict(role="signature",at=[7,8])],limitations=["Signature date blank"])])


def setup(root,rows,research=True):
    f = Example(root,dict(pages=[dict(page=n,english="\n".join(u["original"] for u in row))
                                  for n,row in enumerate(rows,1)]))
    if research:
        f.paths["research"] = True
    f.select()
    return f


def vote(**parts):
    return dict(dict(choose="first",uncertainty="",reason="Confirmed on source page"),**parts)


class Fake:
    def __init__(self,rows,findings=None,change=None):
        self.rows = rows
        self.findings = findings or decisions()
        self.change = change
        self.calls = []

    def __call__(self,req,views,check,record):
        stage = req["stage"]
        check()
        self.calls.append(stage)
        assert self.calls.count(stage)==1
        record("thread","worker-"+stage)
        record("turn","turn-"+stage)
        assert req["profile"]["effort"]=="low" and req["profile"]["serviceTier"]=="default"
        extra = req["input"].get("disputes")
        assert bool(extra)==stage.startswith("resolve")
        if not extra:
            assert req["profile"]==evidence.BASE
        if stage in ("read","check_read"):
            assert set(req["input"])=={"municipality","native_discovery"}
            assert "private first note" not in dump(req)
            answer = dict(source=dict(eligibility="original",issuer="Katzrin",purpose="Procurement",
                                      reason="Signed committee record"),coverage="All pages",
                          pages=[dict(page=n,observation="Committee record",units=deepcopy(units))
                                 for n,units in enumerate(self.rows,1)])
            if stage=="read":
                answer["coverage"]="private first note"
        elif stage in ("extract","check_extract"):
            assert set(req["input"])=={"passages","unresolved","outcomes"}
            assert views and req["pages"]==views.full
            assert "Independently verify each conclusion against the original" in req["instructions"]
            assert "private first note" not in dump(req)
            answer = deepcopy(self.findings)
        else:
            answer = {}
            for k in ("source","meeting"):
                if k in extra:
                    answer[k]=vote(choose="second")
            if "pages" in extra:
                answer["groups"]=[vote(page=p["page"],first=[i],second=[i])
                                  for p in extra["pages"] for i in range(1,len(p["first"])+1)]
            if "actions" in extra:
                answer["pairs"]=[vote(first=a["at"],second=a["at"]) for a in extra["actions"][0]]
        if self.change:
            self.change(stage,answer,req,views)
        for pair in answer.get("pairs",[]):
            # A generic choice does not attest to any differently structured fact.
            pair.setdefault("basis",[])
        return dump(answer),dict(id="turn-"+stage,model=req["profile"]["model"],
                                 usage=dict(inputTokens=100,outputTokens=25,totalTokens=125))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def denied(*a,**kw):
        pytest.fail("No signed-in worker in an offline test")
    monkeypatch.setattr(evidence,"invoke",denied)


def test_document_disagreement_revisit_acceptance_transfer(tmp_path):
    rows = pages()
    f = setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage in ("read","check_read"):
            # Both investigators have equivalent access and independently choose different extents.
            v.read(dict(page=2,box=[0,0,1000,1000],zoom=0))
            v.read(dict(page=1,box=[0,0,800,900 if stage=="read" else 910],zoom=5))
            a["pages"][0]["units"][1]["view"] = v.history[-1]["view"]
            if stage=="read":
                a["source"]["eligibility"]="uncertain"
            else:
                a["pages"][1]["units"][2]["english"]=["Vendor Z recommended subject to inspection"]
        if stage=="resolve_read":
            assert req["profile"]==evidence.HARD and "source" in a
        if stage=="check_extract":
            v.read(dict(page=2,box=[100,50,900,820],zoom=4))
            a["actions"].reverse()
            a["actions"][1]["subject"]="Recommend Vendor Z"
            a["actions"][2]["evidence"].append(dict(role="identity",at=[3]))
        if stage=="resolve_extract":
            assert req["profile"]==evidence.HARD
    fake = Fake(rows,change=change)
    result = desk.run(f.work,simulate=fake)
    assert result["complete"] and list(result["verified"]) and result["tokens"]==750
    assert fake.calls==["read","check_read","resolve_read","extract","check_extract","resolve_extract"]
    research=f.work/"research"
    assert (desk.read(research/"extract"/"request.json")["request"]["input"]==
            desk.read(research/"check_extract"/"request.json")["request"]["input"])
    assert desk.read(research/"check_extract"/"response.json")["views"][0]["evidence"]["page"]==2
    assert result["book"]["kind"]=="original" and result["book"]["meeting"]=="2025-01-01"
    assert transfer.status(f.work)["register_admitted"]
    export = transfer.export(f.work)
    file = Path(export["file"])
    assert decision_history.validate(f.work,file)["valid"]
    data = knowledge.live(f.work,file)
    assert data["verification"]["evidence_review"]==4 and data["synthetic"]
    assert not data["permissions"]["website_use"] and not data["permissions"]["search"]
    exclusion,proposal,accepted = data["decisions"].values()
    assert exclusion["interpretation"]["authority"] is None
    assert exclusion["interpretation"]["recorded_by"]=="Roads Committee"
    assert exclusion["interpretation"]["decision_day"] is None
    assert exclusion["limitations"]==["Maker and original date not stated"]
    assert exclusion["facts"][0]["function"]=="guarantee" and exclusion["facts"][0]["number"]=="8240"
    assert proposal["interpretation"]["outcome"]=="recommended"
    assert accepted["interpretation"]["outcome"]=="accepted" and accepted["interpretation"]["decision_day"] is None
    assert accepted["depends"]==[proposal["anchor"]]
    assert accepted["limitations"]==["Signature date blank"] and "decision_day" in accepted["no_verified_value"]
    assert len(exclusion["reviewed_english"][0]["regions"])==2
    assert transfer.export(f.work)["file"]==str(file)
    assert not any(knowledge.changes(knowledge.dependencies(data),knowledge.live(f.work,file)).values())
    with pytest.raises(ValueError):
        desk.run(f.work,simulate=fake)
    with (f.work/"research"/"read"/"response.json").open("w") as h:
        h.write("{}")
    with pytest.raises((ValueError,KeyError)):
        knowledge.live(f.work,file)


def test_collection_conflict_private_only(tmp_path):
    rows = pages("2025-01-09")
    f = setup(tmp_path,rows)
    r = desk.run(f.work,simulate=Fake(rows))
    status = transfer.status(f.work)
    assert not r["complete"] and status["action"]=="partial_review" and status["verified_decisions"]==3
    assert_three(r,"2025-01-09")
    assert not status["register_admitted"] and not status["export_eligible"]
    assert status["discrepancy"]["collection"]=="2025-01-01" and status["discrepancy"]["verified"]=="2025-01-09"
    assert f.observe()["source"]["review"]["dates"]=={"meeting":"2025-01-01"}
    with pytest.raises(ValueError):
        transfer.export(f.work)


def assert_three(r,meeting="2025-01-01"):
    assert not r["failures"] and not r["concerns"]
    assert all(not a["omitted"] and not a["failures"] for a in r["accounts"])
    x,y,z = r["verified"].values()
    assert [v["type"] for v in (x,y,z)]==["rejected","recommended","accepted"]
    assert x["recorded_by"]=="Roads Committee" and x["authority"] is None
    assert x["date_role"]=="separate_action" and x["date_status"]=="unspecified"
    assert x["gaps"]==["Maker and original date not stated"]
    amount,=x["facts"]
    assert (amount["subject"],amount["function"],amount["currency"],amount["number"])==(
        "Vendor Y","guarantee","NIS","8240")
    assert y["authority"]=="Roads Committee" and y["title"]=="Vendor Z" and y["scope"]=="preliminary"
    assert y["facts"]==[dict(kind="condition",role="condition",value="subject to inspection",proof=0)]
    assert y["date_status"]=="meeting" and review.contract.decision_day(y,r["meeting"])==meeting
    assert z["authority"]=="Council head" and z["depends"]==[y["anchor"]] and not z["facts"]
    assert z["date_role"]=="signature" and z["date_status"]=="blank" and z["gaps"]==["Signature date blank"]
    assert [r["book"]["evidence"][k]["state"] for k in z["operative"]]==["signed","stamped","blank"]
    for row in (x,z):
        assert row["action_date"] is None and review.contract.decision_day(row,r["meeting"]) is None
    for row in (x,y,z):
        assert set(row["regions"])==set(row["evidence_ids"])
        assert all(len(sides)==2 and all(sides) for sides in row["regions"].values())


def private_only(f,r):
    status=transfer.status(f.work)
    assert not r["complete"] and status["action"]=="partial_review"
    assert not status["register_admitted"] and not status["export_eligible"]
    assert status["verified_decisions"]==len(r["verified"]) and status["unresolved_items"]==r["failures"]
    with store.connect(f.work) as db:
        assert not db.execute("select 1 from records").fetchone()
    with pytest.raises(ValueError):
        transfer.export(f.work)
    assert not (f.work/"exports"/(f.sha+".json")).exists()


@pytest.mark.parametrize("state",["uncertain_handwriting","ambiguous_amount","unreadable","missing",
                                   "contradiction","inline"])
def test_only_checked_regions_reach_semantics(tmp_path,state):
    rows = pages()
    u = unit("Margin",2,impact=dict(kind="detached",links=[]),
             reason="Isolated marginal note outside the closed form without a reference to a provision")
    if state=="inline":
        u["english"]=["Margin [[GAP]] hidden"]
    else:
        u.update(state=state,english=["Unreliable value"])
    rows[1].append(u)
    f = setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage in ("extract","check_extract"):
            assert "hidden" not in dump(req) and "Unreliable" not in dump(req)
            gap,=req["input"]["unresolved"]
            assert gap==dict(page=2,after=8,before=None,kind="detached",affected=[],finance="none",
                             state="unverified" if state=="inline" else state,date_role="none")
            assert "Isolated marginal" not in dump(req) and "Margin" not in dump(req)
            assert req["input"]["passages"][-1]["date_role"]=="signature"
            for act in a["actions"]:
                act["independence"]="The margin is unrelated to these explicit terms"
    result = desk.run(f.work,simulate=Fake(rows,change=change))
    assert not result["complete"] and len(result["book"]["passages"])==8
    assert_three(result)
    assert result["turns"]==4
    private_only(f,result)


def test_disputed_material_withholds_dependent_acceptance(tmp_path):
    rows = pages()
    f = setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage=="check_extract":
            a["actions"][1]["facts"]=[]
    result = desk.run(f.work,simulate=Fake(rows,change=change))
    assert [x["type"] for x in result["verified"].values()]==["rejected"]
    assert list(result["failures"].values())==["Unsupported or materially disputed decision","Unconfirmed dependency"]
    private_only(f,result)
    assert transfer.status(f.work)["verified_decisions"]==1


def test_false_financial_relationship_rejected(tmp_path):
    rows = pages()
    f = setup(tmp_path,rows)
    fake = Fake(rows)
    fake.findings["actions"][0]["facts"][0]["function"]="award"
    result = desk.run(f.work,simulate=fake)
    assert [x["type"] for x in result["verified"].values()]==["recommended","accepted"]
    assert len(result["failures"])==1 and "financial purpose" in dump(result["failures"])
    private_only(f,result)


def test_dense_financial_annex_with_shared_mapping(tmp_path):
    def cells(values,form):
        return unit(" ".join(values),form=form,english=values,finance="table")
    header = ["Line","Service","Original NIS","Negotiated NIS","Outcome"]
    blocks = [pages()[1][0],cells(header,"header")]
    blocks[0]["view"]="P1"
    for i in range(16):
        blocks.append(cells([str(i).zfill(3),"Route "+str(i),"450",str(390+i),"Accepted"],"row"))
    f = setup(tmp_path,[blocks])
    data = decisions()
    data["meeting"]["at"]=1
    data["context"]=[dict(at=[1],reason="Heading")]
    data["tables"]=[dict(header=2,subject=2,outcome=5,prices=[
        dict(column=i,stage=kind,currency="NIS",scale=None,basis=None,unit=None,basis_column=None)
        for i,kind in [(3,"original"),(4,"negotiated")]])]
    data["actions"]=[action(i,type="accepted") for i in range(3,19)]
    fake = Fake([blocks],data)
    r = desk.run(f.work,simulate=fake)
    assert len(fake.calls)==4 and len(r["verified"])==16 and r["complete"]
    file = Path(transfer.export(f.work)["file"])
    items = list(knowledge.live(f.work,file)["decisions"].values())
    assert len(items)==16
    for it in items:
        assert [x["stage"] for x in it["facts"]]==["original","negotiated"]
        assert it["facts"][1]["value"]==it["table"]["cells"][3]



def test_no_repeated_dispatch_after_unknown_result(tmp_path):
    rows = pages()
    f = setup(tmp_path,rows)
    def interrupt(stage,answer,req,views):
        if stage=="check_read":
            raise TimeoutError("Lost connection")
    fake=Fake(rows,change=interrupt)
    with pytest.raises(TimeoutError):
        desk.run(f.work,simulate=fake)
    with pytest.raises(ValueError,match="No redispatch"):
        desk.run(f.work,simulate=fake)
    assert fake.calls==["read","check_read"]
    assert not transfer.status(f.work)["export_eligible"]


def test_resume_saved_receipt_only(tmp_path,monkeypatch):
    rows = pages()
    f = setup(tmp_path,rows)
    fake=Fake(rows)
    old = desk.save
    def stop(path,value):
        old(path,value)
        if path.name=="seal.json" and path.parent.name=="read":
            raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(desk,"save",stop)
        with pytest.raises(KeyboardInterrupt):
            desk.run(f.work,simulate=fake)
    assert desk.run(f.work,simulate=fake)["complete"]
    assert fake.calls==["read","check_read","extract","check_extract"]


def test_role_ownership_and_limits(tmp_path):
    f=setup(tmp_path,pages())
    with store.connect(f.work) as db:
        rec,d=scope.selected(db)
        assert pipeline.available(db) is None
        pipeline.prepare(db,d["key"],f.work)
        info=pipeline.manifest(store.get(db,d["key"]),f.work,True)
    views=evidence.Views(f.work,d,info,lambda:None)
    with pytest.raises(ValueError,match="Invalid evidence request"):
        views.read(dict(path="/",page=1,zoom=1,box=[1,2,3,4]))
    for args in [dict(page=0,zoom=1,box=[0,0,1,1]),dict(page=2,zoom=7,box=[0,2,3,4]),
                 dict(page=True,zoom=1,box=[0,0,1,1]),
                 dict(page=1,zoom=1,box=[0,0,1001,500])]:
        n=views.allowance()["views_left"]
        denial,=views.read(args)
        assert denial["type"]=="inputText" and json.loads(denial["text"])["denied"]
        assert views.located()==views.full and views.used==0 and views.allowance()["views_left"]==n-1
    for _ in range(views.allowance()["views_left"]):
        views.read(dict(page=1,zoom=3,box=[0,0,20,30]))
    replay=evidence.Views(f.work,d,info,lambda:None)
    for step in views.history:
        replay.read(step["request"])
    assert replay.history==views.history and replay.located()==views.located()
    assert len(views.located())==3
    with pytest.raises(ValueError,match="limit"):
        views.read(dict(page=1,zoom=3,box=[0,0,20,30]))
    # A foreign-page handle alone cannot support a unit. The review continues
    # under the same evidence limits. The full path is exercised below.
    check=review.unit_evidence(unit("Unknown",view="P2"),1,1,views.located())
    assert check["issues"]==["No direct view on the physical page"]


def test_unequal_region_boundaries_and_different_signature_day(tmp_path):
    rows=pages()
    rows[-1][-1]=unit("Council head signed 2025-01-03",2,iso="2025-01-03",date_role="signature")
    f=setup(tmp_path,rows)
    def change(stage,answer,req,views):
        if stage=="check_read":
            answer["pages"][1]["units"][2:3]=[unit("Recommend Vendor Z",2),unit("subject to inspection",2)]
        if stage=="resolve_read":
            groups=answer["groups"]
            assert len(groups)==1
            groups[0]["second"]=[1,2]
    fake=Fake(rows,change=change)
    fake.findings["actions"][-1].update(limitations=[],facts=[
        dict(kind="date",role="signature",value="2025-01-03",subject="Council head",owner=None,
             unit=None,component=None,at=8)])
    result=desk.run(f.work,simulate=fake)
    assert result["complete"]
    signed=list(result["verified"].values())[-1]
    assert signed["action_date"]=="2025-01-03" and signed["date_status"]=="verified"
    file=Path(transfer.export(f.work)["file"])
    assert desk.read(file)["decisions"][-1]["decision_day"]=="2025-01-03"


def test_unsupported_meeting_or_disputed_number(tmp_path):
    rows=pages()
    f=setup(tmp_path,rows)
    def change(stage,answer,req,views):
        if stage=="check_read":
            answer["pages"][1]["units"][0]["iso"]="2025-02-01"
    fake=Fake(rows,change=change)
    r=desk.run(f.work,simulate=fake)
    assert r["book"]["meeting"] is None and not r["verified"] and len(fake.calls)==3
    assert not transfer.status(f.work)["export_eligible"]


@pytest.mark.parametrize("bad",["role","usage","identity","permission","duplicate","expired"])
def test_closed_on_bad_provider_or_revocation(tmp_path,bad):
    rows=pages()
    f=setup(tmp_path,rows)
    fake=Fake(rows)
    def broken(req,views,check,record):
        def identity(k,v):
            record(k,"reused" if k=="thread" and bad=="identity" else v)
        raw,rec=fake(req,views,check,identity)
        if bad=="role":rec["model"]="other"
        if bad=="usage":rec["usage"]["inputTokens"]=0
        if bad=="permission":f.patch(retrieval_status="removed",verified_document_type="changed")
        if bad=="duplicate":raw=raw.replace('"coverage":','"coverage":"extra","coverage":')
        if bad=="expired":raise TimeoutError("Expired")
        return raw,rec
    with pytest.raises((ValueError,TimeoutError)):
        desk.run(f.work,simulate=broken)
    assert len(fake.calls)<=2 and not (f.work/"exports").exists()


def predecessor(tmp_path,case):
    """Fabricate only the three known failure shapes with a normal synthetic selection."""
    root = tmp_path/"parent"
    root.mkdir()
    rows=pages()
    if case=="D5":
        rows += [[unit("Attachment page "+str(i),i)] for i in range(3,7)]
    f=setup(root,rows,research=False)
    index={}
    failed=case!="D5"
    stages=["read","check_read","resolve_read"]+(["extract"] if case=="D3" else [])
    with store.connect(f.work) as db,db:
        record,doc=scope.selected(db)
        key=doc["key"]
        db.execute("update docs set kind=?,stage=?",
                   ("original" if case=="D3" else None,stages[-1] if failed else "hold"))
        db.execute("insert into batches values(1,1,'{}',0)")
        db.execute("insert into batch_runs(id,batch,state) values(1,1,?)",("failed" if failed else "review",))
        db.execute("insert into batch_files(id,run,key,state,outcomes) values(1,1,?,?,0)",
                   (key,"failed" if failed else "attention"))
        for n,stage in enumerate(stages,1):
            final=failed and stage==stages[-1]
            token=store.sha(stage.encode())[:32]
            folder=f.work/"packets"/token
            folder.mkdir(parents=True)
            db.execute("""insert into jobs(token,key,stage,first,actor,packet,state,response)
                           values(?,?,?,1,?,'{}',?,?)""",
                       (token,key,stage,stage,"released" if final else "accepted",None if final else "{}"))
            db.execute("""insert into batch_steps(file,stage,state,provider,receipt,ended,input,output,token,note)
                          values(1,?,?,'codex',?,1,80,45,?,?)""",
                       (stage,"failed" if final else "done",dump(dict(id=stage)),token,
                        "Fact outside selected operative evidence" if final and case=="D3" else "Reviewed"))
            files=["request.json","provider.txt"]
            if not (final and case=="D3"):
                files.append("reply.json")
                err="Provide the full source and independently checked English pages when eligibility differs"
                db.execute("insert into attempts(token,at,raw,error) values(?,1,'{}',?)",
                           (token,err if final else None))
            for name in files:
                path=folder/name
                path.write_text("{}")
                index[str(path.relative_to(root))]=dict(sha256=store.digest(path))
        for n in {"D3":[1,2],"D5":[3,4],"33663":[]}[case]:
            db.execute("insert into readings(key,page,token) values(?,?,?)",(key,n,token))
        if case=="D5":
            for n in (1,2):
                store.issue(db,key,"Translation","Missing text",page=n,block=True)
            store.event(db,key,"On hold","Test")
        else:
            if case=="33663":
                store.event(db,key,"Submission rejected",err)
            store.event(db,key,"Released","Test")
    desk.save(root/"results.json",dict(files=index))
    return f,(f.work,11,f.sha,store.digest(f.work/"desk.sqlite3"),store.digest(root/"results.json")),rows


def permission(path,plan):
    desk.save(path,dict(plan=plan,owner_reference="explicit synthetic authorization",issued=time.time()-1,
                        expires=time.time()+600,authorize_signed_in=True))


@pytest.mark.parametrize("case",["D3","D5","33663"])
def test_single_diagnostic_never_registers(tmp_path,case):
    f,fixture,rows=predecessor(tmp_path,case)
    plan,doc,source=diagnostic.inspect(case,fixture=fixture)
    p=tmp_path/"permit"
    fake=Fake(rows)
    if case=="D5":
        fake.findings["context"][0]["at"].extend([9,10,11,12])
    with pytest.raises((ValueError,FileNotFoundError)):
        diagnostic.run(case,p,simulate=fake,fixture=fixture)
    permission(p,plan)
    root=Path(plan["destination"])
    log=scope.selection_log(f.paths,scope.fingerprint(["authority-4100",f.sha])[:24])
    before=(log.read_bytes(),store.digest(f.work/"desk.sqlite3"))
    r=diagnostic.run(case,p,simulate=fake,fixture=fixture)
    assert len(r["items"])==3 and not r["admission_credit"] and not r["export"]
    assert not (root/"desk.sqlite3").exists() and not (root/".single-source").exists()
    assert r==diagnostic.run(case,p,simulate=fake,fixture=fixture) and len(fake.calls)==4
    with pytest.raises(ValueError):
        transfer.export(root)
    assert before==(log.read_bytes(),store.digest(f.work/"desk.sqlite3"))
    f.patch(verified_document_type="different")
    with pytest.raises(ValueError):
        diagnostic.run(case,p,simulate=fake,fixture=fixture)
    assert len(fake.calls)==4



def test_guarantee_bound_to_table_header_not_empty_offer_total(tmp_path):
    rows=pages()
    rows[1][1]["finance"]="guarantee"
    rows[0][0]=unit("Envelope Vendor Guarantee NIS Offer total",form="header",finance="guarantee",
                    english=["Envelope","Vendor","Guarantee NIS","Offer total"])
    rows[0][1]=unit("002 Vendor Y 8240",form="row",finance="guarantee",english=["002","Vendor Y","8240",""])
    f=setup(tmp_path,rows)
    fake=Fake(rows)
    row=fake.findings["actions"][0]
    row.update(evidence=[dict(role="related_row",at=[2])],
               facts=[dict(kind="table_amount",at=2,subject_column=2,column=3,function="guarantee",
                           scale=None,unit=None,vat=None,currency="NIS",period=None,stage=None)])
    r=desk.run(f.work,simulate=fake)
    assert r["complete"]
    file=Path(transfer.export(f.work)["file"])
    view=knowledge.live(f.work,file)
    act=next(iter(view["decisions"].values()))
    fact,=act["facts"]
    assert fact["value"]=="8240" and fact["subject"]=="Vendor Y" and fact["function"]=="guarantee"
    assert fact["subject_column"]==2 and fact["column"]==3
    assert act["reviewed_english"][fact["header_proof"]]["english_quote"]=="|Envelope|Vendor|Guarantee NIS|Offer total|"
    assert act["reviewed_english"][fact["proof"]]["english_quote"].endswith("8240||")
    assert review.readable(unit('ערבות 1,234 ש"ח',english=["Guarantee 1,234 NIS"]))
    assert not review.readable(unit('ערבות 1,234 ש"ח',english=["Guarantee 1,234 USD"]))


@pytest.mark.parametrize("case",["ok","api","no_astra","hidden","no_image","no_low"])
def test_isolated_client_preflight_is_discovery_only(tmp_path,monkeypatch,case):
    from contextlib import contextmanager
    from tempfile import TemporaryDirectory
    calls=[]
    class Client:
        def call(self,method,params):
            calls.append(method)
            if method=="account/read":
                assert params=={"refreshToken":False}
                return dict(account=dict(type="apiKey" if case=="api" else "chatgpt"))
            assert method=="model/list" and params=={"includeHidden":False}
            rows=[dict(model=p["model"],inputModalities=["image"],supportedReasoningEfforts=[
                dict(reasoningEffort="low")]) for p in (evidence.BASE,evidence.HARD)]
            if case=="no_astra":rows.pop()
            if case=="hidden":rows[1]["hidden"]=True
            if case=="no_image":rows[1]["inputModalities"]=["text"]
            if case=="no_low":rows[1]["supportedReasoningEfforts"]=[dict(reasoningEffort="high")]
            return dict(data=rows)
    @contextmanager
    def isolated(check):
        with TemporaryDirectory(dir=tmp_path) as root:
            yield Client(),str(Path(root)/"packet")
    monkeypatch.setattr(evidence,"isolated",isolated)
    if case=="ok":
        check=evidence.check_client()
        assert check["turns"]==0 and check["profile_removed"] and check["profiles"]==[evidence.BASE,evidence.HARD]
    else:
        with pytest.raises(ValueError,match="ChatGPT" if case=="api" else evidence.HARD["model"]):
            evidence.check_client()
    assert calls==(["account/read"] if case=="api" else ["account/read","model/list"])
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(not Path("/usr/bin/sandbox-exec").exists(),reason="Requires macOS sandbox")
def test_sandbox_resolves_private_profile_without_neighbor_access(tmp_path):
    import subprocess
    base=tmp_path.resolve()/"worker"
    home=base/"profile"
    home.mkdir(parents=True)
    inside=home/"test.txt"
    outside=base.parent/"sibling.txt"
    inside.write_text("visible")
    outside.write_text("private")
    def run(program,*args):
        policy=evidence.sandbox_policy(program,base)
        return subprocess.run(["/usr/bin/sandbox-exec","-p",policy,program,*args],
                              cwd=base,capture_output=True,timeout=5)
    assert run("/usr/bin/stat","-f","%N",*home.parents).returncode==0
    assert run("/bin/cat",inside).stdout==b"visible"
    assert run("/bin/cat",evidence.SYSTEM_CA).stdout==evidence.SYSTEM_CA.read_bytes()
    denied=run("/bin/cat",outside)
    assert denied.returncode!=0 and not denied.stdout
    assert run("/bin/ls",base.parent).returncode!=0


def test_startup_error_redacts_paths_and_stderr():
    from tempfile import TemporaryFile
    from types import SimpleNamespace
    with TemporaryFile() as errors:
        errors.write(b"failed to canonicalize CODEX_HOME /private/confidential-path secret-value")
        errors.flush()
        message=evidence.startup_error(SimpleNamespace(poll=lambda:1),errors)
        assert message=="Isolated Codex startup failed: cannot resolve the isolated CODEX_HOME path (exit 1)"


def test_collection_client_transport_offline(tmp_path,monkeypatch):
    """Keep Client.turn and dynamic tool routing real. Replace only the stdio server."""
    from contextlib import contextmanager
    rows=pages()
    f=setup(tmp_path,rows)
    with store.connect(f.work) as db:
        _,d=scope.selected(db)
        pipeline.prepare(db,d["key"],f.work)
        info=pipeline.manifest(store.get(db,d["key"]),f.work,True)
    v=evidence.Views(f.work,d,info,lambda:None)
    req=desk.request("read",dict(municipality="Katzrin",native_discovery={}),review.READING,v.full)
    seen={}
    checks={}
    @contextmanager
    def fake(check):
        client=evidence.codex_plan.Client(None,check)
        def call(method,params):
            seen[method]=params
            if method=="account/read":
                return dict(account=dict(type="chatgpt"))
            if method=="model/list":
                return dict(data=[dict(model=evidence.BASE["model"],inputModalities=["image"],
                                       supportedReasoningEfforts=[dict(reasoningEffort="low")])])
            if method=="thread/start":
                return dict(thread=dict(id="fresh"),model=evidence.BASE["model"],modelProvider="openai")
            assert method=="turn/start"
            def message(method,**kw):
                return dict(method=method,params=dict(threadId="fresh",turnId="unique",**kw))
            client.pending += [
                dict(message("item/tool/call",tool="inspect_original",
                             arguments=dict(page=2,box=[0,0,650,990],zoom=4)),id=31),
                message("item/completed",item=dict(type="agentMessage",text="{}")),
                message("thread/tokenUsage/updated",tokenUsage=dict(total=dict(totalTokens=123))),
                message("turn/completed",turn=dict(id="unique",status="completed"))]
            return dict(turn=dict(id="unique"))
        client.call=call
        client.write=lambda msg:seen.update(tool_reply=msg)
        yield client,str(tmp_path)
    monkeypatch.setattr(evidence,"isolated",fake)
    raw,receipt=REAL_TRANSPORT(req,v,lambda:None,lambda key,val:checks.update({key:val}))
    assert checks==dict(thread="fresh",turn="unique") and raw=="{}" and receipt["id"]=="unique"
    assert seen["thread/start"]["ephemeral"] and seen["thread/start"]["approvalPolicy"]=="never"
    assert seen["thread/start"]["dynamicTools"]==[v.tool] and seen["thread/start"]["config"]["web_search"]=="disabled"
    assert not seen["thread/start"]["allowProviderModelFallback"] and seen["turn/start"]["effort"]=="low"
    assert seen["tool_reply"]["result"]["contentItems"][1]["type"]=="inputImage" and len(v.history)==1
    assert str(tmp_path) not in dump(seen["turn/start"]["input"])



def test_verified_zero_distinct_from_uncertain_source(tmp_path):
    rows=[[pages()[1][0],unit("Meeting closed without business")]]
    rows[0][0]["view"]="P1"
    f=setup(tmp_path,rows)
    data=decisions()
    data["actions"]=[]
    data["meeting"]["at"]=1
    data["context"]=[dict(at=[1,2],reason="No substantive outcome")]
    r=desk.run(f.work,simulate=Fake(rows,data))
    status=transfer.status(f.work)
    assert r["complete"] and status["verified_decisions"]==0 and not status["export_eligible"]
    assert not r["failures"] and not r["verified"] and not r["concerns"] and not r["book"]["missing"]
    with pytest.raises(ValueError):
        transfer.export(f.work)


def test_dependency_cycle_withheld(tmp_path):
    rows=pages()
    f=setup(tmp_path,rows)
    fake=Fake(rows)
    fake.findings["actions"][1]["depends"]=[6]
    r=desk.run(f.work,simulate=fake)
    assert not r["complete"] and len(r["verified"])==1 and "circular" in dump(r["failures"])


def test_accounting_stops_before_next_turn(tmp_path,monkeypatch):
    rows=pages()
    f=setup(tmp_path,rows)
    fake=Fake(rows)
    monkeypatch.setitem(desk.LIMITS,"stop_after_tokens",125)
    with pytest.raises(ValueError,match="ceiling"):
        desk.run(f.work,simulate=fake)
    assert fake.calls==["read"] and not (f.work/"research"/"check_read"/"intent.json").exists()



def linked(n,position,kind="material"):
    return dict(kind=kind,links=[dict(page=n,unit=position)])


@pytest.mark.parametrize("case",["condition","price","occurrence","authority","unscoped","bad_link",
                                  "conflicting_bounds","missing_assessment"])
def test_scope_requires_original_support(tmp_path,case):
    rows=pages()
    data=decisions()
    gap=unit("Further condition illegible",2,state="unreadable",impact=linked(2,3),
             reason="Reference to the recommendation in a separate rider",english=["not checked"])
    if case=="price":
        gap.update(original="Correction to guarantee amount",state="ambiguous_amount",finance="guarantee",
                   impact=linked(1,2),reason="Corrects guarantee in the opening register")
    if case=="authority":
        gap.update(original="Signing capacity disputed",state="contradiction",impact=linked(2,4),
                   reason="Annotation on the signature block")
    if case=="occurrence":
        gap.update(original="Rate annex unclear",state="ambiguous_amount",finance="rate",
                   reason="Amount in the recommended schedule")
        # The attestation is itself complete. No vendor, price or schedule is asserted by this finding.
        rows[1][3]=unit("Council head signed the acceptance",2,state="signed")
        data["actions"][2].update(depends=[],limitations=["Signature date blank","No verified schedule"],
                                  reason="Only the separate signed act is asserted")
    if case=="unscoped":
        gap["impact"]=None
    if case=="bad_link":
        gap["impact"]=linked(12,400)
    rows[1].append(gap)
    f=setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage=="check_read" and case=="conflicting_bounds":
            a["pages"][1]["units"][-1]["impact"]=dict(kind="detached",links=[])
        if stage in ("extract","check_extract"):
            assert "not checked" not in dump(req) and gap["original"] not in dump(req)
            risk,=req["input"]["unresolved"]
            if case=="price":
                assert risk["affected"]==[2] and risk["finance"]=="guarantee"
            for act in a["actions"]:
                act["independence"]="All decisions independently supported"
            if case=="missing_assessment" and stage=="check_extract":
                a["actions"][0]["independence"]=None
    r=desk.run(f.work,simulate=Fake(rows,data,change))
    private_only(f,r)
    expected={"price":["recommended","accepted"],"authority":["rejected","recommended"],
              "condition":["rejected"],"occurrence":["rejected","accepted"]}.get(case,[])
    assert [a["type"] for a in r["verified"].values()]==expected
    assert len(r["failures"])==3-len(expected)
    if case in ("unscoped","bad_link","conflicting_bounds"):
        assert all("Unbounded unresolved region" in msg for msg in r["failures"].values())
    else:
        assert "Material unresolved region" in dump(r["failures"])
    if case=="missing_assessment":
        assert "No assessment" in dump(r["failures"])
    if case=="condition":
        assert "Unconfirmed dependency" in dump(r["failures"])
    if case=="occurrence":
        z=list(r["verified"].values())[-1]
        assert not z["depends"] and not z["facts"] and "No verified schedule" in z["gaps"]
        assert all("rate" not in p["quote"] for p in z["proof"])


@pytest.mark.parametrize("case",["date_only","timing_condition","missing_signature","unsigned","no_date_limit",
                                  "meeting","opening","document","omitted_date","unknown_signer"])
def test_signed_act_and_its_date_are_separate_claims(tmp_path,case):
    rows=pages()
    data=decisions()
    z=data["actions"][-1]
    if case in ("date_only","timing_condition"):
        rows[1][-1]=unit("Illegible date",2,state="unreadable",date_role="signature",
                         impact=linked(2,4,"date_only" if case=="date_only" else "material"),
                         reason="Signature date only" if case=="date_only" else "Timeliness governs validity")
        z.update(limitations=["Signature date cannot be established"],evidence=[dict(role="signature",at=[7])])
        for a in data["actions"]:
            a["independence"]="The dated heading and the signed disposition are both clear"
    elif case in ("missing_signature","unsigned"):
        rows[1][3]=unit("Council head acceptance section",2,state="unsigned" if case=="unsigned" else "readable")
    elif case=="no_date_limit":
        z["limitations"]=[]
    elif case=="meeting":
        z.update(when="meeting",limitations=[])
    elif case=="omitted_date":
        rows[1][-1]=unit("Signature 2025-01-12",2,date_role="signature",iso="2025-01-12")
    elif case=="unknown_signer":
        z["who"]=None
    else:
        rows[0][0].update(date_role=case,original="Filing 2024-12-26",english=["Filing 2024-12-26"])
        z["facts"]=[dict(kind="date",at=1,value="2024-12-26",subject="Filing",role="signature",
                         component=None,unit=None,owner=None)]
    f=setup(tmp_path,rows)
    r=desk.run(f.work,simulate=Fake(rows,data))
    private_only(f,r)
    if case=="date_only":
        assert not r["failures"] and [x["type"] for x in r["verified"].values()]==["rejected","recommended","accepted"]
        act=list(r["verified"].values())[-1]
        assert act["action_date"] is None and act["date_status"]=="unverified" and act["gaps"]==z["limitations"]
        assert all(p["quote"]!="Illegible date" for p in act["proof"])
    else:
        assert [x["type"] for x in r["verified"].values()]==["rejected","recommended"]
        reason,=r["failures"].values()
        assert {"timing_condition":"Material unresolved", "no_date_limit":"date or a limitation",
                "meeting":"Cannot borrow", "opening":"Wrong role", "document":"Wrong role",
                "unknown_signer":"Unverified separate authority","omitted_date":"omitted action date"}.get(
                    case,"Missing or disputed signature") in reason


def test_invalid_support_handle_stays_local_but_missing_coverage_blocks(tmp_path):
    for skip in (False,True):
        root=tmp_path/str(skip)
        root.mkdir()
        rows=pages()
        f=setup(root,rows)
        data=decisions()
        data["actions"][0]["evidence"][0]["at"]=[500] if skip else [2,500]
        r=desk.run(f.work,simulate=Fake(rows,data))
        assert "Unbound evidence handle" in dump(r["failures"])
        assert [x["type"] for x in r["verified"].values()]==([] if skip else ["recommended","accepted"])
        assert r["concerns"]==(["Unexamined passages"] if skip else [])
        private_only(f,r)



@pytest.mark.parametrize("case",["wording","adjacent","not_subject","unsettled","two_actions"])
def test_adjudicate_same_disposition_without_merging_neighbors(tmp_path,case):
    rows=pages()
    rows[1][2]=unit("Recommend Vendor Z for road repair subject to inspection",2)
    if case=="adjacent":
        rows[1].insert(3,unit("Committee vote in favor",2))
    f=setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage in ("extract","check_extract"):
            x,y,z=a["actions"]
            if case=="adjacent":
                i,j=(5,6) if stage=="extract" else (6,5)
                y.update(at=i,evidence=[dict(role="continuation",at=[j])])
                z.update(at=7,evidence=[dict(role="signature",at=[8,9])],depends=[i])
            elif stage=="check_extract":
                y["subject"]="subject to inspection" if case=="not_subject" else "road repair"
                y["reason"]="Conditional recommendation for repair work"
                if case=="two_actions":
                    y["evidence"]=[dict(role="continuation",at=[4])]
        if stage=="resolve_extract":
            if case=="adjacent":
                a["pairs"][0].update(second=6,choose="second")
            if case=="unsettled":
                a["pairs"][0].update(choose="withhold",uncertainty="Subject could refer to a different motion")
    fake=Fake(rows,change=change)
    r=desk.run(f.work,simulate=fake)
    assert fake.calls[-1]=="resolve_extract"
    if case in ("wording","adjacent"):
        x,y,z=r["verified"].values()
        assert r["complete"] and not r["failures"]
        assert (x["type"],y["type"],z["type"])==("rejected","recommended","accepted")
        assert y["title"]=="Vendor Z" and y["facts"][0]["value"]=="subject to inspection"
        assert z["depends"]==[y["anchor"]]
        file=Path(transfer.export(f.work)["file"])
        _,proposal,accepted=knowledge.live(f.work,file)["decisions"].values()
        assert accepted["depends"]==[proposal["anchor"]]
        if case=="adjacent":
            assert y["anchor"]==list(r["book"]["passages"])[5]
            assert list(r["accounts"][0]["actions"].values())[-1]["depends"]!=z["depends"]
    else:
        assert [x["type"] for x in r["verified"].values()]==["rejected"]
        assert "Unconfirmed dependency" in dump(r["failures"]) and len(r["failures"])==2
        private_only(f,r)


def test_uncertain_financial_correction_across_pages_and_split_readings(tmp_path):
    rows=pages()
    rows.append([unit("Revised guarantee NIS 8140",3,finance="guarantee",impact=linked(1,2),
                      reason="Correction refers to the guarantee entry on the first page")])
    f=setup(tmp_path,rows)
    def change(stage,a,req,views):
        if stage=="check_read":
            a["pages"][0]["units"][0:1]=[unit("Box opening"),unit("2024-12-26",date_role="opening",iso="2024-12-26")]
            a["pages"][2]["units"][0].update(original="Revised guarantee NIS 8740",
                                             english=["Revised guarantee NIS 8740"],impact=linked(1,3))
        if stage=="resolve_read":
            a["groups"][0]["second"]=[1,2]
        if stage in ("extract","check_extract"):
            assert "8140" not in dump(req) and "8740" not in dump(req)
            gap,=req["input"]["unresolved"]
            assert gap["affected"]==[2] and gap["page"]==3 and gap["kind"]=="material"
            for act in a["actions"]:
                act["independence"]="The original terms are clear"
    r=desk.run(f.work,simulate=Fake(rows,change=change))
    assert [x["type"] for x in r["verified"].values()]==["recommended","accepted"]
    assert len(r["failures"])==1 and "Material unresolved region" in dump(r["failures"])
    assert all(not x["facts"] or x["facts"][0]["kind"]=="condition" for x in r["verified"].values())
    private_only(f,r)




def test_qualified_observations_survive_private_review_without_terms(tmp_path):
    rows=pages()
    rows[1][1]["finance"]="guarantee"
    rows[1][2]=unit("Rate XYZ",2,state="ambiguous_amount",finance="rate",
                    reason="Overwritten amount",impact=None)
    rows[1][3]=unit("Council head accepts [ticked] / declines",2,state="marked")
    rows[1][4]=unit("Council head [signature]",2,state="signed")
    f=setup(tmp_path,rows)
    data=decisions()
    data["actions"].pop(1)
    data["actions"][0].update(independence="The reason is explicit. No rate is asserted.")
    data["actions"][1].update(at=5,depends=[],evidence=[dict(role="signature",at=[6,7])],
                              limitations=["Date blank","Schedule not established"],
                              independence="Only the checked choice and signature are asserted.")
    def change(stage,a,req,views):
        if stage=="check_read":
            units=a["pages"][1]["units"]
            units[3]["finance"]="award"
            # Force alignment beginning with a separate field, without changing the reason.
            units[0]["english"]=["Roads Committee session 2025-01-01"]
        if stage=="resolve_read":
            a["groups"][1]["uncertainty"]="Threshold unspecified"
            a["groups"][2]["choose"]="withhold"
            a["groups"][3]["choose"]="second"
        if stage in ("extract","check_extract"):
            block=req["input"]
            assert "Rate XYZ" not in dump(block) and "Threshold unspecified" not in dump(block)
            assert [p["at"] for p in block["passages"] if p.get("limited")]==[4,5]
            assert "finance" not in block["passages"][4]
    result=desk.run(f.work,simulate=Fake(rows,data,change))
    assert not result["verified"] and not result["complete"]
    rejected,signed=result["private"].values()
    assert rejected["type"]=="rejected" and rejected["facts"][0]["function"]=="guarantee"
    assert "Threshold unspecified" in dump(rejected["private_limits"])
    assert signed["type"]=="accepted" and signed["date_status"]=="blank" and signed["action_date"] is None
    assert not signed["facts"] and not signed["depends"] and "Rate XYZ" not in dump(result["private"])
    assert all(len(views)==2 for row in (rejected,signed) for views in row["regions"].values())
    private_only(f,result)


def test_limited_reading_alone_prevents_publication(tmp_path):
    rows=pages()
    f=setup(tmp_path,rows)
    def change(stage,a,req,views):
        if stage=="check_read":
            a["pages"][1]["units"][3]["finance"]="award"
    result=desk.run(f.work,simulate=Fake(rows,change=change))
    assert not result["book"]["missing"] and result["book"]["limited"]
    assert [v["type"] for v in result["private"].values()]==["accepted"]
    assert [v["type"] for v in result["verified"].values()]==["rejected","recommended"]
    private_only(f,result)


@pytest.mark.parametrize("authority",[None,"Unprinted municipality"])
def test_missing_meeting_binding_keeps_both_reviews_and_source(tmp_path,authority):
    rows=pages()
    f=setup(tmp_path,rows)
    def change(stage,a,req,views):
        if stage=="extract":
            a["meeting"]["authority"]=authority
    fake=Fake(rows,change=change)
    result=desk.run(f.work,simulate=fake)
    assert fake.calls==["read","check_read","extract","check_extract"]
    assert result["meeting"] is None and result["accounts"][1]["meeting"]
    assert not result["verified"] and not result["complete"]
    rejected,recommended,signed=result["private"].values()
    assert rejected["recorded_by"] is None and rejected["authority"] is None
    assert recommended["authority"] is None and recommended["date_status"]=="unverified"
    assert signed["authority"]=="Council head" and signed["action_date"] is None
    assert all("meeting" in row["private_limits"] for row in result["private"].values())
    assert "Unbound meeting" in dump(result["concerns"])
    assert len(result["book"]["passages"])==8
    assert not transfer.status(f.work)["export_eligible"]
    with store.connect(f.work) as db:
        _,doc=scope.selected(db)
        assert desk.verify(db,f.work,doc)[1]==result
        assert not db.execute("select 1 from records").fetchone()


def test_qualified_reading_is_not_a_way_to_override_conflicts():
    def checked(a,b,**ruling):
        return review.checked_region(vote(**ruling),[[a],[b]])[0]
    x=unit("Further instructions",finance="bid")
    assert checked(x,x,choose="withhold") is None
    assert checked(x,dict(x,finance="award")) is None
    assert checked(x,dict(x,english=["Conflicting account"]),uncertainty="May be different") is None
    for text in ("Price 6280","Marked NIS","Amount 10%"):
        a=unit(text,finance="budget")
        assert checked(a,dict(a,finance="none")) is None
        assert checked(a,a,uncertainty="Unclear") is None
    for text in ("[ ]","[mark","[?]","[xx] ]","[[GAP]]","[marked 20]"):
        assert not review.readable(unit(text,state="marked"))
    assert not review.readable(unit("Original [guess]"))
    assert checked(unit("[chosen]",state="marked"),unit("[chosen]",state="signed")) is None
    assert checked(unit("Name ____",state="blank"),unit("Date ___",state="blank"),uncertainty="Unknown") is None


@pytest.mark.parametrize("case",["missing_amount","empty_column","wrong_role","missing_claim","linked_risk"])
def test_financial_subject_cannot_waive_actual_amount_proofs(tmp_path,case):
    rows=pages()
    rows[1][1]["finance"]="guarantee"
    data=decisions()
    action=data["actions"][0]
    if case=="missing_amount":
        rows[1][1]=unit("Vendor Y excluded for guarantee NIS 120",2,finance="guarantee")
    else:
        rows[0]=[unit("Seller Guarantee Bid",form="header",finance="guarantee",
                      english=["Seller","Guarantee","Bid"]),
                 unit("Vendor Y 8240",form="row",finance="guarantee",english=["Vendor Y","8240",""])]
        action.update(evidence=[dict(role="related_row",at=[2])],facts=[])
        if case!="missing_claim":
            action["facts"].append(dict(kind="table_amount",at=2,subject_column=1,
                column=3 if case=="empty_column" else 2,function="bid" if case=="wrong_role" else "guarantee",
                scale=None,unit=None,vat=None,currency=None,period=None,stage=None))
    if case=="linked_risk":
        rows[1].append(unit("Unclear correction",2,state="ambiguous_amount",finance="guarantee",
                            reason="Refers to price column",impact=linked(1,2)))
        for a in data["actions"]:
            a["independence"]="Stated independently"
    def change(stage,a,req,views):
        if case=="linked_risk" and stage=="check_read":
            a["pages"][1]["units"][-1]["impact"]=None
        if case=="linked_risk" and stage in ("extract","check_extract"):
            gap,=req["input"]["unresolved"]
            assert gap["kind"]=="unknown" and gap["affected"]==[2]
    f=setup(tmp_path,rows)
    r=desk.run(f.work,simulate=Fake(rows,data,change))
    assert "rejected" not in [x["type"] for x in (*r["verified"].values(),*r["private"].values())]
    expected={"missing_amount":"Missing financial terms","empty_column":"Missing printed amount",
              "wrong_role":"Unverified row or column purpose","missing_claim":"Unaccounted supporting",
              "linked_risk":"Unbounded unresolved region linked to terms"}
    assert expected[case] in dump(r["failures"])
    private_only(f,r)


def test_packaged_tool_host_access_is_exact_and_fails_closed(tmp_path):
    package=tmp_path.resolve()/"CLI"
    client=package/"CodexCLI.app/Contents/MacOS/codex"
    helper=package/"bin/codex-code-mode-host"
    manifest=package/"codex-package.json"
    helper.parent.mkdir(parents=True)
    manifest.write_text("{}")
    base=tmp_path.resolve()/"private"
    with pytest.raises(ValueError,match="tool helper"):
        evidence.sandbox_policy(client,base)
    helper.touch(mode=0o700)
    policy=evidence.sandbox_policy(client,base)
    assert f'(allow process-exec (literal "{helper}"))' in policy
    assert f'(literal "{manifest}")' in policy
    assert f'(subpath "{package}' not in policy and '/bin/sh' not in policy
    helper.rename(package/"other")
    helper.symlink_to(package/"other")
    with pytest.raises(ValueError,match="tool helper"):
        evidence.sandbox_policy(client,base)


@pytest.mark.parametrize("case",["same_cell","other_gap","different_note","width","purpose","different_field","new_header"])
def test_header_survives_only_independent_row_annotation(tmp_path,case):
    rows=pages()
    def table(text,kind="row",purpose="guarantee"):
        return unit(text,form=kind,finance=purpose,english=text.split("|"))
    def note():
        return unit("31.02.25",state="contradiction",date_role="other",reason="Invalid printed date",
                    impact=linked(1,2))
    rows[0]=[table("Supplier|Security|Offer|Note","header"),table("Supplier B|810||31.02.25"),
             note(),table("Vendor Y|8240||30.03.25")]
    if case=="width":
        rows[0][3]=table("Vendor Y|8240|")
    if case=="purpose":
        rows[0][3]["finance"]="bid"
    if case=="different_field":
        rows[0][2]["date_role"]="meeting"
    if case=="other_gap":
        rows[0][2].update(original="No printed date",english=["No printed date"])
    if case=="new_header":
        rows[0].insert(3,table("Company|Deposit|Offer|Remarks","header"))
    readings=[]
    for side in range(2):
        result=dict(source=dict(eligibility="original",issuer="District"),pages=[dict(page=n,units=deepcopy(row))
                    for n,row in enumerate(rows,1)])
        if case=="different_note" and side:
            result["pages"][0]["units"][2]["original"]="30.02.25"
        readings.append(result)
    rulings={} if case!="different_note" else dict(groups=[vote(page=1,first=[1],second=[1],choose="withhold")])
    book=review.translated(*readings,rulings,[dict(P1=dict(page=1),P2=dict(page=2))]*2,None)
    packet=review.neutral(book)
    row=next(p for p in packet["passages"] if "Vendor Y|" in p["text"])
    assert row["header"]=={"same_cell":1,"new_header":3}.get(case)
    gap,=packet["unresolved"]
    assert gap["affected"]==[2] and gap["kind"]=="material"


@pytest.mark.parametrize("change", ["unrelated", "permission", "pages", "review", "bytes"])
def test_live_commit_after_response(tmp_path, change):
    f,fixture,rows=predecessor(tmp_path,"33663")
    plan,_,_=diagnostic.inspect("33663",fixture=fixture)
    permit=tmp_path/"permit"
    permission(permit,plan)
    root=Path(plan["destination"])/"research"
    path=f.col if change=="review" else f.arc
    with closing(sqlite3.connect(path)) as writer:
        assert writer.execute("pragma journal_mode=wal").fetchone()[0]=="wal"
        def commit(stage,answer,req,views):
            if stage!="check_read":return
            if change=="permission":
                meta=json.loads(writer.execute("select metadata_json from documents where id=?",(f.doc,)).fetchone()[0])
                meta["source_permissions"]={"semantic_processing":False}
                writer.execute("update documents set metadata_json=? where id=?",(dump(meta),f.doc))
            elif change=="pages":
                writer.execute("update pages set raw_text='changed' where document_id=?",(f.doc,))
            elif change=="review":
                writer.execute("delete from events")
            else:
                writer.execute("update documents set text_pages=2 where id='other'")
                if change=="bytes":f.pdf.write_bytes(b"changed")
            writer.commit()
            assert Path(str(path)+"-wal").stat().st_size
            with pytest.raises(ValueError,match="Uncheckpointed"):
                scope.stamp(path)  # immutable predecessor checks remain strict
        fake=Fake(rows,change=commit)
        if change=="unrelated":
            result=diagnostic.run("33663",permit,simulate=fake,fixture=fixture)
            assert result["complete"] and len(result["items"])==3
            assert fake.calls==["read","check_read","extract","check_extract"]
        else:
            with pytest.raises(ValueError,match="Source or permissions changed"):
                diagnostic.run("33663",permit,simulate=fake,fixture=fixture)
            assert fake.calls==["read","check_read"]
            assert (root/"check_read"/"response.json").exists()
            assert not (root/"check_read"/"seal.json").exists() and not (root/"extract").exists()


@pytest.mark.parametrize("overlap",["unrelated","withdraw","continuous"])
@pytest.mark.parametrize("research",[False,True])
def test_concurrent_commit_during_source_snapshot(tmp_path,monkeypatch,overlap,research):
    f=Example(tmp_path)
    f.paths["research"]=research
    before=f.observe()
    assert before["source"]["reason"] is None
    original=scope.review
    scans=[]
    with closing(sqlite3.connect(f.arc)) as writer:
        writer.execute("pragma journal_mode=wal")
        def concurrent(*args,**kwargs):
            assert (kwargs.get("archive") is not None)==research
            scans.append(1)
            if len(scans)==1 or overlap=="continuous":
                writer.execute("update documents set text_pages=text_pages+1 where id='other'")
                writer.commit()
                if overlap=="withdraw":f.patch(source_permissions={"semantic_processing":False})
            return original(*args,**kwargs)
        monkeypatch.setattr(scope,"review",concurrent)
        if overlap=="continuous":
            with pytest.raises(scope.SourceCommit):f.observe()
            assert len(scans)==3
        else:
            current=f.observe()
            assert len(scans)==2
            if overlap=="withdraw":
                assert current["source"]["reason"] and before["binding"]!=current["binding"]
            else:
                assert before==current


def test_live_snapshot_read_only_and_detects_replacement(tmp_path):
    f=Example(tmp_path)
    before=f.observe()
    with closing(sqlite3.connect(f.arc)) as writer:
        writer.execute("pragma journal_mode=wal")
        writer.execute("delete from documents")
        assert f.observe()==before  # no dirty reads
        writer.rollback()
    with pytest.raises(ValueError,match="replaced"):
        with scope.snapshot(f.paths) as dbs:
            for db in dbs:
                with pytest.raises(sqlite3.OperationalError,match="readonly"):
                    db.execute("create table unsafe(x)")
            other=tmp_path/"copy"
            other.write_bytes(f.arc.read_bytes())
            other.replace(f.arc)


def test_diagnostic_slot_and_three_independent_counts(tmp_path):
    import diagnostic_grading as grading
    case="33663"
    f,fixture,rows=predecessor(tmp_path,case)
    plan,doc,_=diagnostic.inspect(case,fixture=fixture)
    root=Path(plan["destination"])
    assert root.parent.name=="after-5c17" and root.name==doc["sha"]
    previous=[root.parent.parent/slot/doc["sha"] for slot in ("5c14","after-5c15")]
    for folder in previous:
        folder.mkdir(parents=True)
        (folder/"diagnostic.json").write_text("prior artifact")
    def change(stage,a,req,views):
        if stage in ("extract","check_extract"):
            a["meeting"]["authority"]=None
        if stage=="check_extract":
            # The two matching acts may stand alone. The middle account conflicts.
            a["actions"][1]["facts"]=[]
    data=decisions()
    data["actions"][2]["depends"]=[]
    fake=Fake(rows,data,change)
    for i,folder in enumerate(previous):
        old=tmp_path/f"expired-scope-{i}"
        permission(old,dict(plan,destination=str(folder)))
        with pytest.raises(ValueError,match="authorization"):
            diagnostic.run(case,old,simulate=fake,fixture=fixture)
        assert not root.exists() and not fake.calls
    p=tmp_path/"new-permit"
    permission(p,plan)
    snapshot=diagnostic.run(case,p,simulate=fake,fixture=fixture)
    assert root not in previous
    assert all((folder/"diagnostic.json").read_text()=="prior artifact" for folder in previous)
    assert not snapshot["items"] and not snapshot["complete"]
    assert len(snapshot["private"])==2 and len(snapshot["research"])==2
    assert all(len(r["actions"])==3 for r in snapshot["research"].values())
    assert desk.read(root/"grading.json")==snapshot and not (root/"desk.sqlite3").exists()
    # Synthetic judgments only. Each role's copy maps to the same reference ID.
    original=dict(sha256=doc["sha"],pages=2)
    refs=dict(items={k:{} for k in ("rejected","accepted","recommended")})
    labels={k:dict(result="whole",matches=[v["type"]],pages=[2],reason="Operative clause",
                   uncertainty="",supported=True) for k,v in grading.inventories(snapshot).items()}
    def grade(actor):
        return dict(actor=actor,method="AI",visibility="original_reference_prediction",pages=[1,2],
                    binding=scope.fingerprint([original,refs,snapshot]),reason="Synthetic test",uncertainty="",
                    labels=deepcopy(labels))
    pair=dict(initial=grade("A"),independent=grade("B"),adjudication=None)
    scored=grading.score(original,refs,snapshot,pair)
    assert [scored[k]["recall"]["numerator"] for k in ("discovery","private","verified","strict")]==[3,2,0,0]
    assert scored["strict"]["precision"]["rate"] is None and not scored["register_eligible"]
    pair["independent"]["actor"]="A"
    with pytest.raises(ValueError):
        grading.score(original,refs,snapshot,pair)
    assert diagnostic.inspect(case,fixture=fixture)[0]==plan
    other=tmp_path/"other-permit"
    permission(other,plan)
    with pytest.raises(ValueError,match="Different diagnostic attempt"):
        diagnostic.run(case,other,simulate=fake,fixture=fixture)
    assert all((folder/"diagnostic.json").read_text()=="prior artifact" for folder in previous)


def test_diagnostic_strict_credit_excludes_duplicates_unsupported_and_incomplete():
    import diagnostic_grading as grading
    case=dict(sha256="synthetic",pages=1)
    refs=dict(items={k:dict(vote=None) for k in "ABCDE"})
    snapshot=dict(mode="diagnostic",source="synthetic",complete=False,admission_credit=False,
                  export=False,research={},private={},items={str(i):{} for i in range(6)})
    labels={}
    for i,target in enumerate("ABBCDE"):
        labels["verified:"+str(i)]=dict(result="whole",matches=[target],pages=[1],reason="Test",uncertainty="",
            identity=True,procedure=True,authority=True,finance=True,conditions=True,vote=None,evidence=True,
            no_invention=True,date=target!="E",complete=target!="C",unsupported_relations=int(target=="D"))
    def actor(name):
        return dict(actor=name,method="AI",visibility="original_reference_prediction",pages=[1],
                    binding=scope.fingerprint([case,refs,snapshot]),reason="Test",uncertainty="",labels=labels)
    result=grading.score(case,refs,snapshot,dict(initial=actor("A"),independent=actor("B"),adjudication=None))
    assert result["verified"]["matched"]==list("ABCDE")
    assert not result["verified_passing_document_checks"]["matched"]
    assert result["strict"]["matched"]==["A"]
    assert result["strict"]["precision"]["rate"]==1/6
    assert result["strict"]["recall"]["rate"]==1/5


def test_conflicting_meeting_actors_cannot_erase_separately_signed_act(tmp_path):
    rows=pages()
    f=setup(tmp_path,rows)
    def change(stage,a,req,views):
        if stage=="check_extract":
            a["meeting"]["authority"]="Committee"
        if stage=="resolve_extract":
            a["meeting"]=vote(choose="withhold",uncertainty="Unresolved authority")
    r=desk.run(f.work,simulate=Fake(rows,change=change))
    assert r["meeting"] is None and not r["verified"] and not r["complete"]
    signed=next(v for v in r["private"].values() if v["type"]=="accepted")
    assert signed["authority"]=="Council head" and signed["action_date"] is None
    assert "meeting" in signed["private_limits"] and not transfer.status(f.work)["export_eligible"]


def test_multi_view_proof_survives_all_stages(tmp_path):
    rows=pages()
    f=setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage in ("read","check_read"):
            v.read(dict(page=1,box=[0,0,800,800],zoom=3))
            v.read(dict(page=2,box=[100,100,900,950],zoom=4))
            ids=["P1",v.history[0]["view"],v.history[1]["view"]]
            a["pages"][0]["units"][1]["view"]=ids if stage=="check_read" else "; ".join(ids)
    result=desk.run(f.work,simulate=Fake(rows,change=change))
    assert result["complete"]
    file=Path(transfer.export(f.work)["file"])
    verified=knowledge.live(f.work,file)
    act=next(iter(verified["decisions"].values()))
    proof=act["reviewed_english"][0]["regions"]
    assert len(proof)==2 and proof[0]==proof[1]
    for side in proof:
        assert [v["role"] for v in side]==["direct","direct","context"]
        assert [v["page"] for v in side]==[1,1,2]
        assert all(v["pdf"]==f.sha and v["unit"]==2 for v in side)
        assert len({v["region"] for v in side})==3
    assert all(p["page"]==1 for p in act["reviewed_english"][:1])
    assert decision_history.validate(f.work,file)["valid"]


@pytest.mark.parametrize("bad",["P2","P1; Rinvalid","P1,,P2","P1;P1",["P1","unknown"],[]])
def test_bad_view_stays_a_gap_and_blocks_only_linked_claims(tmp_path,bad):
    rows=pages()
    rows[0].append(unit("Correction withheld",state="uncertain_handwriting",
                        reason="Annotation affects only the separate guarantee",impact=linked(1,2)))
    f=setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage=="read":
            a["pages"][0]["units"][2]["view"]=bad
        if stage in ("extract","check_extract"):
            assert "Correction withheld" not in dump(req) and "Rinvalid" not in dump(req)
            gap,=req["input"]["unresolved"]
            assert gap["affected"]==[2] and gap["kind"]=="material"
            for row in a["actions"]:
                row["independence"]="No reliance on the correction"
    fake=Fake(rows,change=change)
    result=desk.run(f.work,simulate=fake)
    assert fake.calls[:4]==["read","check_read","extract","check_extract"]
    gap=result["book"]["pages"][0]["regions"][2]
    assert gap["result"]=="unable_to_judge" and not gap.get("passages")
    assert gap["issues"][0]["unit"]==3 and gap["issues"][0]["reader"]=="first"
    assert [v["type"] for v in result["verified"].values()]==["recommended","accepted"]
    assert not result["private"] and len(result["failures"])==1
    private_only(f,result)


def test_unsupported_readable_evidence_never_reaches_english(tmp_path):
    rows=pages()
    rows[1].append(unit("Uninspected note",2))
    f=setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage=="check_read":
            a["pages"][1]["units"][-1]["view"]=["P2","forged"]
        if stage in ("extract","check_extract"):
            assert "Uninspected note" not in dump(req)
            for row in a["actions"]:
                row["independence"]="Independent clauses"
    r=desk.run(f.work,simulate=Fake(rows,change=change))
    assert not r["verified"] and len(r["private"])==3
    assert len(r["book"]["missing"])==1 and r["book"]["pages"][1]["regions"][-1]["issues"]
    private_only(f,r)


def test_uncertain_cross_page_comparison_and_heading_are_distinct(tmp_path):
    rows=pages()
    rows[0].extend([unit("כותרת אב״ג",english=["Period אב״ג."]),
                    unit("Uncertain name",state="uncertain_handwriting",reason="Name crosses pages",
                         view="P1; P2",impact=dict(kind="detached",links=[]))])
    data=decisions()
    # The new heading is a context passage before the meeting.
    data["context"][0]["at"]=[1,3,4]
    data["meeting"]["at"]=4
    for a in data["actions"]:
        a["at"]+=1
        a["depends"]=[n+1 for n in a["depends"]]
        a["independence"]="Signature and conditions stand independently"
        for group in a["evidence"]:
            group["at"]=[n+1 if n>=3 else n for n in group["at"]]
        for fact in a["facts"]:
            if fact["at"]>=3:fact["at"]+=1
    f=setup(tmp_path,rows)
    r=desk.run(f.work,simulate=Fake(rows,data))
    assert_three(r)
    gap=r["book"]["pages"][0]["regions"][-1]
    assert gap["result"]=="unable_to_judge" and not gap.get("issues")
    assert all([v["role"] for v in side]==["direct","context"] for side in gap["evidence"])
    pid=list(r["book"]["passages"])[2]
    assert r["book"]["evidence"][pid]["source_labels"]==["אב״ג"]
    assert r["book"]["passages"][pid]["quote"]=="Period (Hebrew letters Alef Bet Gimel)."
    assert "Uncertain name" not in dump(review.neutral(r["book"]))
    private_only(f,r)


def test_mixed_script_identifiers_preserve_digits_and_require_exact_original():
    good=unit("מכרז 09 תשפ״ד",english=["Tender 09 for school year תשפ״ד."])
    assert review.readable(good)
    for text in ("Tender 09 for school year תשפ״ה.","Tender 9 for school year תשפ״ד.",
                 "Tender 09 for school year 5784 (תשפ״ד).","מכרז 09 תשפ״ד",
                 "Tender 09 תשפ״ד תשפ״ד","Tender 09 תשפ״ד [[GAP]]"):
        assert not review.readable(dict(good,english=[text]))
    alternate=unit("מכרז 09 תשפ״ה",english=["Tender 09 for school year תשפ״ה."])
    assert not review.same_material([good],[alternate])


@pytest.mark.parametrize("case",["valid","unresolved","conflict","different_cell","invalid_view"])
def test_date_annotation_cannot_promote_amount_or_shadow_table(case):
    day="03.04.25" if case=="valid" else "31.02.25"
    rows=pages()
    rows[0]=[unit("Provider|Bond|Price|Date",form="header",finance="guarantee",
                  english=["Provider","Bond","Price","Date"]),
             unit("B|950||"+day,form="row",finance="guarantee",english=["B","950","",day]),
             unit(day,finance="guarantee",date_role="other",state="contradiction",
                  reason="The date belongs to the preceding row",impact=linked(1,2)),
             unit("Y|600||",form="row",finance="guarantee",english=["Y","600","",""])]
    if case=="valid":
        rows[0][2].update(state="readable",iso="2025-04-03",impact=None)
    if case=="conflict":rows[0][2]["finance"]="bid"
    if case=="different_cell":rows[0][2].update(original="950",english=["950"])
    if case=="invalid_view":rows[0][2]["view"]="P2"
    account=dict(source=dict(eligibility="original",issuer="District"),
                 pages=[dict(page=n,units=row) for n,row in enumerate(rows,1)])
    book=review.translated(account,deepcopy(account),{},[dict(P1=dict(page=1),P2=dict(page=2))]*2,None)
    packet=review.neutral(book)
    row=next(p for p in packet["passages"] if "Y|600" in p["text"])
    assert row["header"]==(1 if case in ("valid","unresolved") else None)
    if case=="valid":
        assert packet["passages"][2]["annotation_of"]==2 and "finance" not in packet["passages"][2]
    else:
        gap,=packet["unresolved"]
        assert gap["affected"]==[2]
    ids=list(book["passages"])
    with pytest.raises(ValueError,match="Missing printed amount"):
        review.supporting_amount(dict(subject_column=1,column=4,function="guarantee"),ids[1],book,
                                 dict(evidence_roles={ids[1]:"related_row"}))


@pytest.mark.parametrize("field",["context","action","header","meeting","duplicate"])
def test_local_semantic_handle_failure_keeps_independent_review(tmp_path,field):
    rows=pages()
    f=setup(tmp_path,rows)
    def change(stage,a,req,views):
        if stage!="extract":return
        if field=="context":a["context"][0]["at"].append(900)
        if field=="action":a["actions"].append(action(0))
        if field=="header":a["tables"].append(dict(header=-1,subject=1,outcome=2,prices=[]))
        if field=="meeting":a["meeting"]["at"]=0
        if field=="duplicate":a["actions"].append(deepcopy(a["actions"][0]))
    fake=Fake(rows,change=change)
    r=desk.run(f.work,simulate=fake)
    assert "check_extract" in fake.calls and not r["complete"]
    assert not transfer.status(f.work)["export_eligible"]
    if field=="meeting":
        assert len(r["private"])==3 and not r["verified"]
    else:
        assert len(r["verified"])==(2 if field=="duplicate" else 3)
        private_only(f,r)


def test_two_limited_findings_with_translated_reason_and_split_choice(tmp_path):
    # A different language and subject. Both source accounts and both semantic
    # accounts are synthetic. The schedule remains outside the evidence.
    rows=pages()
    rows[1][1]=unit("Le projet Bleu a été exclu pour sa garantie.",2,finance="guarantee",
                    english=["Blue project was excluded due to its guarantee."])
    rows[1][2]=unit("Unclear schedule",2,state="ambiguous_amount",reason="Rates overwritten",finance="rate")
    rows[1][3]=unit("Director: accepts [selected] / declines",2,state="marked",finance="award")
    rows[1][4]=unit("Director [signature]",2,state="signature_only")
    rows[1][5]=unit("Date: ____",2,state="blank",date_role="signature",english=["Date: ____"])
    f=setup(tmp_path,rows)
    data=decisions()
    data["context"][0]["at"]=[1,2,3]
    data["actions"]=[action(4,type="rejected",when="recorded",limitations=["No threshold or decision date"],
                            independence="Explicit exclusion, no amount or schedule relied upon"),
                     action(6,type="accepted",when="signature",who="Director",depends=[],
                            evidence=[dict(role="identity",at=[5]),dict(role="signature",at=[7,8])],
                            limitations=["Signature date blank","Rates unresolved"],
                            independence="The selected option and signature do not establish the rates")]
    def change(stage,a,req,v):
        if stage=="check_read":
            units=a["pages"][1]["units"]
            units[1]["english"]=["The Blue project was disqualified because of the guarantee."]
            units[3:4]=[unit("Director:",2,form="header",finance="award"),
                        unit("accepts [selected] / declines",2,state="marked",finance="award")]
            units[-1].update(original="Date:",english=["Date:"])
        if stage=="resolve_read":
            a["groups"]=[vote(page=2,first=[1],second=[1],choose="second",uncertainty="Threshold unstated"),
                         vote(page=2,first=[2],second=[2],choose="withhold"),
                         vote(page=2,first=[3],second=[3,4],choose="second"),
                         vote(page=2,first=[4],second=[5]),
                         vote(page=2,first=[5],second=[6],uncertainty="Signing day unknown")]
        if stage in ("extract","check_extract"):
            packet=req["input"]["passages"]
            assert packet[3]["limited"] and "disqualified" in packet[3]["text"]
            assert packet[4]["form"]=="HEAD" and packet[5]["state"]=="marked"
            assert packet[6]["state"]=="signature_only" and packet[7]["limited"]
            assert "Unclear schedule" not in dump(req) and "Threshold unstated" not in dump(req)
    r=desk.run(f.work,simulate=Fake(rows,data,change))
    assert not r["verified"] and r["failures"].keys()==r["private"].keys()
    assert all(msg.startswith("Private only.") for msg in r["failures"].values())
    assert all(not case["failures"] for case in r["accounts"])
    rejection,acceptance=r["private"].values()
    assert rejection["type"]=="rejected" and "Threshold unstated" in dump(rejection["private_limits"])
    assert acceptance["type"]=="accepted" and acceptance["authority"]=="Director"
    assert acceptance["action_date"] is None and acceptance["date_status"]=="blank"
    assert not rejection["facts"] and not acceptance["facts"]
    assert [len(x) for x in acceptance["regions"][acceptance["anchor"]]]==[1,2]
    assert "Unclear schedule" not in dump(r["private"])
    private_only(f,r)


@pytest.mark.parametrize("problem",["missing","other_actor","conflicting_purpose","priced","date","extra_column",
                                    "different_mark","withheld","wrong_order","unreadable"])
def test_split_heading_never_supplies_conflicting_evidence(problem):
    head=unit("Officer:",form="header",finance="budget")
    body=unit("Approves [ticked]",state="marked",finance="budget")
    whole=unit("Officer: Approves [ticked]",state="marked",finance="budget")
    if problem=="missing":head["english"]=[""]
    if problem=="other_actor":head["original"]="Other officer:"
    if problem=="conflicting_purpose":head["finance"]="award"
    if problem=="priced":
        for u in (whole,body):
            u["original"]+=" 50"
            u["english"]=[u["original"]]
    if problem=="date":head["date_role"]="opening"
    if problem=="extra_column":head["english"].append("B")
    if problem=="different_mark":body["state"]="signed"
    if problem=="unreadable":body["state"]="uncertain_handwriting"
    pair=[[whole],[head,body]]
    if problem=="wrong_order":pair[1].reverse()
    assert review.checked_region(vote(choose="withhold" if problem=="withheld" else "second"),pair)==(None,[])


@pytest.mark.parametrize("variant",["combined","signature_only","legacy","extra","wrong_role","unsigned"])
def test_signature_reuse_needs_independently_confirmed_signed_action(tmp_path,variant):
    rows=pages()
    z=rows[1][3]
    z["state"]=dict(signature_only="signature_only",legacy="signed",unsigned="unsigned").get(variant,"signed_action")
    if variant in ("signature_only","legacy"):z.update(original="Council head [signature]",english=["Council head [signature]"])
    data=decisions()
    evidence=data["actions"][-1]["evidence"]
    if variant!="signature_only":evidence[0]["at"].insert(0,6)
    if variant=="extra":evidence.append(dict(role="signature",at=[6]))
    if variant=="wrong_role":evidence[0]["role"]="identity"
    f=setup(tmp_path,rows)
    r=desk.run(f.work,simulate=Fake(rows,data))
    if variant=="combined":
        assert r["complete"] and len(r["verified"])==3 and not r["failures"]
        signed=list(r["verified"].values())[-1]
        assert signed["type"]=="accepted" and r["book"]["evidence"][signed["anchor"]]["state"]=="signed_action"
        assert signed["evidence_ids"].count(signed["anchor"])==1
        assert signed["evidence_roles"][signed["anchor"]]=="action"
        assert decision_history.validate(f.work,Path(transfer.export(f.work)["file"]))["valid"]
    else:
        assert [v["type"] for v in r["verified"].values()]==["rejected","recommended"]
        assert len(r["failures"])==1
        private_only(f,r)


def test_qualified_blank_and_identifier_are_not_financial_proof():
    left=unit("Estimate ___ NIS",finance="budget",state="blank")
    right=dict(left,finance="other")
    reviewer=vote(choose="second",uncertainty="No figure established")
    winner,limits=review.checked_region(reviewer,[[left],[right]])
    assert winner==1 and len(limits)==2
    for text in ("Estimate 10 NIS","Estimate ___ USD"):
        assert review.checked_region(reviewer,[[left],[dict(right,original=text,english=[text])]])==(None,[])
    header=unit("תוכנית אב״ג 04",english=["Plan אב״ג 04"],form="header")
    assert review.readable(header) and "Alef Bet Gimel" in review.line(header)
    assert not review.readable(dict(header,english=["Plan אב״ג 05"]))
    assert not review.readable(dict(header,english=["Plan אב״ג","04"]))
    assert not review.readable(dict(header,form="row"))
    assert not review.readable(dict(header,original="50 ש״ח",english=["50 ש״ח amount"]))


@pytest.mark.parametrize("variant",["linked","missing","wrong","different","withhold","price","other_date"])
def test_isolated_note_restores_only_a_supported_table_link(variant):
    rows=pages()
    rows[0]=[unit("Owner|Bond|Date",form="header",finance="guarantee",english=["Owner","Bond","Date"]),
             unit("B|200|",form="row",finance="guarantee",english=["B","200",""]),
             unit("31.02.24",state="contradiction",date_role="other",reason="Invalid note",impact=linked(1,2)),
             unit("Y|400|",form="row",finance="guarantee",english=["Y","400",""])]
    if variant=="other_date":rows[0][1].update(original="B|200|12.02.24",english=["B","200","12.02.24"])
    if variant=="price":rows[0][2].update(original="400",english=["400"])
    account=dict(source=dict(eligibility="original",issuer="School board"),
                 pages=[dict(page=n,units=row) for n,row in enumerate(rows,1)])
    other=deepcopy(account)
    note=other["pages"][0]["units"][2]
    note["finance"]="guarantee"
    if variant=="missing":note["impact"]=None
    if variant=="wrong":note["impact"]=linked(1,4)
    if variant=="different":note["original"]="30.02.24"
    g=vote(page=1,first=[1],second=[1],choose="withhold" if variant=="withhold" else "first")
    book=review.translated(account,other,dict(groups=[g]),[dict(P1=dict(page=1),P2=dict(page=2))]*2,None)
    packet=review.neutral(book)
    assert packet["passages"][2]["header"]==(1 if variant=="linked" else None)
    assert len(packet["unresolved"])==1 and not any("31.02.24" in p["text"] for p in packet["passages"])



def test_signed_action_requires_text_and_agreement_on_the_unit():
    assert not review.readable(unit("[signature]",state="signed_action"))
    signed=unit("Board appoints Pat [signature]",state="signed_action")
    assert review.readable(signed)
    assert not review.same_material([signed],[dict(signed,state="signature_only")])
    assert not review.same_material([signed],[dict(signed,state="signed")])
    assert not review.readable(dict(signed,form="row"))
    assert not review.same_material([signed],[dict(signed,finance="rate",english=["Board appoints Pat 40 [signature]"])])


@pytest.mark.parametrize("issue",["different_source","withhold","currency","digits","date","mark","finance"])
def test_qualified_translations_keep_material_conflicts_out(issue):
    a=unit("L'offre a été rejetée.",finance="bid",english=["The offer was rejected."])
    b=dict(a,english=["The bid was turned down."])
    pick=vote(choose="second",uncertainty="Other terms unknown")
    assert review.checked_region(pick,[[a],[b]])==(1,["Other terms unknown"])
    if issue=="different_source":b["original"]="L'offre a été retenue."
    if issue=="withhold":pick["choose"]="withhold"
    if issue=="finance":b["finance"]="award"
    if issue=="mark":a["state"]=b["state"]="marked"
    if issue in ("currency","digits","date"):
        for u in (a,b):
            suffix={"currency":" NIS","digits":" 9.25","date":" 2025-01-03"}[issue]
            u.update(original=u["original"]+suffix,english=[u["english"][0]+suffix])
            if issue=="date":u.update(date_role="separate_action",iso="2025-01-03")
    assert review.checked_region(pick,[[a],[b]])==(None,[])



@pytest.mark.parametrize("chosen",["first","second"])
def test_grouped_bylaw_and_separate_signature_preserve_both_accounts(tmp_path,chosen):
    # One Spanish minutes page, one grouped resolution, a separate signed act.
    rows=[[unit("Junta cultural, 2025-01-01",english=["Arts board, 2025-01-01"],
                date_role="meeting",iso="2025-01-01"),
           unit("Se aprueban sala y archivo previa inspección.",
                english=["Hall and archive approved subject to inspection."]),
           unit("Alcaldesa: acepta [X] / rechaza.",english=["Mayor: accepts [X] / rejects."],state="marked"),
           unit("Alcaldesa: [firma]",english=["Mayor: [signed]"],state="signature_only"),
           unit("Fecha: ___",english=["Date: ___"],state="blank",date_role="signature")]]
    f=setup(tmp_path,rows)
    answers=dict(coverage="Both acts",meeting=dict(at=1,authority="Arts board",meeting_type="Meeting",number=None),
                 context=[dict(at=[1],reason="Identity")],tables=[],actions=[
        action(2,subject="Hall and archive",reason="The grouped approval is conditional on inspection."),
        action(3,type="accepted",when="signature",who="Mayor",limitations=["Date blank"],
               evidence=[dict(role="signature",at=[4])])])
    def change(stage,a,req,v):
        if stage=="check_read":
            a["pages"][0]["units"][2:4]=[unit("Alcaldesa: [marca] acepta / rechaza. Alcaldesa: [firma]",
                english=["Mayor: accepts [selected] / rejects. Mayor: [signature]."],state="signed_action")]
        if stage=="resolve_read":
            a["groups"]=[vote(page=1,first=[1,2],second=[1],choose="second",
                              reason="Same selection and signature, one combined entry")]
        if stage in ("extract","check_extract"):
            assert len(req["input"]["passages"])==4
            assert req["input"]["passages"][2]["state"]=="signed_action"
            assert "Same selection" not in dump(req)
            v.read(dict(page=1,box=[0,200,950,850],zoom=2))
        if stage=="check_extract":
            a["actions"][0].update(subject="Hall and archive approved",reason="Both facilities require inspection.",
                facts=[dict(kind="condition",at=2,value="subject to inspection",component=None)])
        if stage=="resolve_extract":
            a["pairs"]=[vote(first=2,second=2,basis=[2],choose=chosen,
                reason="Both accounts include inspection for both facilities. Only one uses a field.",
                uncertainty="Opening month unstated. This does not change the condition.")]
    fake=Fake(rows,answers,change)
    result=desk.run(f.work,simulate=fake)
    assert len(fake.calls)==6 and not result["complete"]
    item,=result["private"].values()
    assert item["adjudication"]["basis"]==[2] and "Opening month" in dump(item["private_limits"])
    assert "subject to inspection" in item["summary"]
    assert bool(item["facts"])==(chosen=="second")  # No merging.
    assert all("private_limits" not in a["actions"][item["anchor"]] for a in result["accounts"])
    approval,=result["verified"].values()
    assert approval["date_status"]=="blank" and approval["action_date"] is None
    assert "accepts [selected]" in approval["summary"] and "[signature]" in approval["summary"]
    assert [len(v) for v in approval["regions"][approval["anchor"]]]==[2,1]
    private_only(f,result)


@pytest.mark.parametrize("case",["omitted","basis","withhold","opposite","authority","condition",
                                  "dependency","amount","numbered","unknown_date","qualified"])
def test_material_conflicts_cannot_be_waived_by_a_choice(case):
    rows=pages()
    rows[1][2]=unit("Recommend Vendor Z subject to inspection and insurance within 5 days",2)
    account=dict(source=dict(eligibility="original",issuer="North district"),
                 pages=[dict(page=n,units=row) for n,row in enumerate(rows,1)])
    book=review.translated(account,deepcopy(account),{},[dict(P1=dict(page=1),P2=dict(page=2))]*2,None)
    a,b=decisions(),decisions()
    x,y=a["actions"][1],b["actions"][1]
    y.update(reason="The stated requirements govern this recommendation.",subject="Recommend Vendor Z")
    match=vote(first=5,second=5,basis=[5],uncertainty="Other provision unstated")
    if case=="opposite":y["type"]="rejected"
    if case=="authority":b["actions"][2]["who"]="head"
    if case=="condition":y["facts"][0]["value"]="insurance"
    if case=="dependency":y["depends"]=[4]
    if case=="amount":b["actions"][0].update(evidence=[],facts=[])
    if case=="numbered":
        x["facts"][0]["value"]="within 5 days"
        y["facts"]=[]
    if case=="omitted":b["actions"].pop(1);match.update(second=None)
    if case=="withhold":match.update(choose="withhold",basis=[])
    if case=="basis":match.update(basis=[3])
    if case=="unknown_date":b["actions"][2]["limitations"]=[]
    cases=[review.assemble(v,book) for v in (a,b)]
    pairs=[match]
    if case=="authority":pairs.append(vote(first=6,second=6,basis=[6]))
    if case=="amount":pairs.append(vote(first=4,second=4,basis=[4]))
    r=review.reconcile(*cases,[a,b],book,dict(pairs=pairs))
    retained={v["type"] for v in (*r["private"].values(),*r["verified"].values())}
    if case in ("authority","unknown_date"):assert "accepted" not in retained
    elif case=="amount":assert "rejected" not in retained
    elif case=="qualified":
        assert len(r["private"])==1 and "recommended" not in {x["type"] for x in r["verified"].values()}
    else:
        assert "recommended" not in retained and "accepted" not in retained
    assert not r["complete"]


def test_local_draft_feedback_is_blind_bounded_and_replayable(tmp_path):
    rows=pages()
    f=setup(tmp_path,rows)
    def change(stage,a,req,v):
        draft=deepcopy(a)
        if stage=="read":
            draft["pages"][1]["units"][0]["view"]="unissued"
            v.read(dict(page=2,box=[30,100,350,600],zoom=2))
            expect="P2 unit 1: Unissued view handle"
        elif stage=="check_read":
            a["pages"][1]["units"][2]["english"]=["Vendor Z recommended subject to inspection"]
            return
        elif stage=="resolve_read":
            draft["groups"][0]["first"]=[]
            expect="region alignment"
        elif stage=="extract":
            draft["actions"][0]["facts"][0]["at"]=500
            expect="Passage 4: Unresolved disposition or invalid evidence: Unbound evidence handle"
        elif stage=="check_extract":
            a["actions"][1]["subject"]="Recommend Vendor Z"
            return
        else:
            a["pairs"][0]["basis"]=[5]
            draft["pairs"][0]["basis"]=[8]
            expect="Pair 1, passage 5: Basis includes a passage not cited by both accounts"
        message,=v.read(dict(draft=dump(draft)))
        assert expect in message["text"] and "private first note" not in message["text"]
        with pytest.raises(ValueError,match="One draft"):
            v.read(dict(draft=dump(a)))
        v.read(dict(page=1,box=[80,170,370,460],zoom=2))
    fake=Fake(rows,change=change)
    result=desk.run(f.work,simulate=fake)
    assert result["complete"] and len(fake.calls)==6
    with store.connect(f.work) as db:
        _,doc=scope.selected(db)
        assert desk.verify(db,f.work,doc)[1]==result
        saved=f.work/"research"/"read"/"response.json"
        receipt=desk.read(saved)
        assert receipt["draft"]["after_views"]==1 and len(receipt["views"])==2
        receipt["draft"]["issues"]=[]
        saved.write_text(dump(receipt))
        with pytest.raises(ValueError,match="Changed request"):
            desk.verify(db,f.work,doc)


@pytest.mark.parametrize("conflict",["pdf","render"])
def test_mixed_original_identity_stops_translation(conflict):
    page=dict(page=1,pdf="file",render="page")
    account=dict(source=dict(eligibility="original",issuer="North district"),
                 pages=[dict(page=1,units=[unit("Resolution")])])
    with pytest.raises(ValueError,match="Different"):
        review.translated(account,account,{},[dict(P1=page),dict(P1=dict(page,**{conflict:"foreign"}))],None)


@pytest.mark.parametrize("case",["both","one","different_columns","withheld","moved_amount"])
def test_only_corroborated_table_structure_can_bridge_a_gap(case):
    header=unit("Fund | Limit | Notes",form="header",finance="budget",english=["Fund","Limit","Notes"])
    gap=unit("Roads | 12 | ??",form="row",state="contradiction",finance="budget",
             english=["Roads","12",""],impact=linked(1,1),reason="Conflicting note about this heading")
    valid=unit("Library | 380 |",form="row",finance="budget",english=["Library","380",""])
    left=dict(source=dict(eligibility="original",issuer="Harbour district"),
              pages=[dict(page=1,units=[header,gap,valid])])
    right=deepcopy(left)
    _,unresolved,entry=right["pages"][0]["units"]
    unresolved["english"][0]="Streets"
    entry["english"][0]="Public library"
    if case=="one":unresolved["impact"]=None
    if case=="different_columns":unresolved["english"].append("")
    if case=="moved_amount":entry["english"]=["Library","","380"]
    groups=[vote(page=1,first=[1],second=[1],choose="withhold" if case=="withheld" else "first"),
            vote(page=1,first=[2],second=[2],uncertainty="Release date unstated")]
    b=review.translated(left,right,dict(groups=groups),[dict(P1=dict(page=1))]*2,None)
    packet=review.neutral(b)
    assert "Roads" not in dump(packet) and "Streets" not in dump(packet)
    if case=="moved_amount":
        assert len(packet["passages"])==1
    else:
        row=packet["passages"][1]
        assert row["limited"] and row["header"]==(1 if case=="both" else None)
    assert not b["can_extract"]  # No independent meeting date.


def test_whole_signed_provision_needs_an_act_and_a_signature():
    whole=unit("Adopt plan. Clerk [signed]",state="signed_action")
    split=[unit("Adopt plan."),unit("Clerk [signed]",state="signature_only")]
    assert review.checked_region(vote(),[[whole],split])==(0,[])
    assert review.checked_region(vote(),[[whole],[dict(split[0],form="header"),split[1]]])==(None,[])
    for changed in ("stamped","unsigned","readable"):
        assert review.checked_region(vote(),[[whole],[split[0],dict(split[1],state=changed)]])==(None,[])


def test_draft_message_locates_missing_fact_field():
    data=decisions()
    del data["actions"][0]["facts"][0]["currency"]
    with pytest.raises(ValueError,match=r"actions\[1\]\.facts\[1\].*currency"):
        review.parse(dump(data),review.FINDINGS)


def test_required_reference_is_support_not_a_new_disposition():
    rows = [unit("Transit Board meeting on 04.03.2024", date_role="meeting", iso="2024-03-04"),
            unit("Subject: revised bus timetables."),
            unit("The weekend changes were deferred.", impact=linked(1,2,"requires"))]
    reading = dict(source=dict(eligibility="original",issuer="Transit Board",purpose="Minutes",
                               reason="Dated meeting record"),coverage="All three lines",
                   pages=[dict(page=1,observation="One agenda heading",units=rows)])
    book = review.translated(reading,deepcopy(reading),{},[dict(P1=dict(page=1))]*2,"2024-03-04")
    item = action(3,type="deferred",scope="preliminary",evidence=[dict(role="reference",at=[2])])
    answer = dict(meeting=dict(at=1,authority="Transit Board",number=None,meeting_type="Meeting"),
                  context=[dict(at=[1],reason="Identity")],tables=[],coverage="Entire page",actions=[item])
    case = review.assemble(answer,book)
    assert not case["failures"] and case["meeting"]["date"]=="2024-03-04"
    result, = case["actions"].values()
    assert result["summary"]=="The weekend changes were deferred."
    assert result["action_date"] is None and not result["facts"]
    for unsupported in ([],[dict(role="context",at=[2])]):
        item["evidence"] = unsupported
        assert any("Missing required supporting passage" in issue
                   for issue in review.finding_issues(answer,book))


def test_supervised_astra_high_binds_both_reviews_and_replay(tmp_path):
    rows = pages()
    f = setup(tmp_path,rows)
    calls = []

    def send(req,views,check,record):
        stage = req["stage"]
        assert req["profile"]==dict(model="gpt-6.3-astra",effort="high",serviceTier="default")
        calls.append(stage)
        record("thread","worker-"+stage)
        record("turn","turn-"+stage)
        if stage in ("read","check_read"):
            result = dict(source=dict(eligibility="original",issuer="Katzrin",purpose="Procurement",
                                      reason="Dated official minutes"),coverage="Entire record",
                          pages=[dict(page=n,observation="Committee proceedings",units=row)
                                 for n,row in enumerate(rows,1)])
        else:
            assert stage in ("extract","check_extract")
            result = decisions()
        return dump(result),dict(id="turn-"+stage,model=req["profile"]["model"],
                                 usage=dict(inputTokens=100,outputTokens=25,totalTokens=125))

    desk.run(f.work,simulate=send,astra_high=True,reading_only=True)
    assert desk.checked_input(f.work)["binding"]
    with pytest.raises(ValueError,match="Changed evidence or scope"):
        desk.run(f.work,simulate=send)
    assert calls==["read","check_read"]
    result = desk.run(f.work,simulate=send,astra_high=True)
    assert calls==["read","check_read","extract","check_extract"]
    assert result["complete"] and len(result["verified"])==3
    assert transfer.status(f.work)["register_admitted"]


def test_group_subject_binds_to_the_matter_even_when_the_anchor_is_just_a_vote():
    rows = [unit("Transit Board meeting on 04.03.2024",date_role="meeting",iso="2024-03-04"),
            unit("Weekend service changes"),unit("Ferry timetable"),unit("Rail timetable"),
            unit("Carried 5-2.",impact=dict(kind="requires",links=[dict(page=1,unit=n) for n in (2,3,4)]))]
    reading = dict(source=dict(eligibility="original",issuer="Transit Board",purpose="Minutes",
                               reason="Dated official minutes"),coverage="All five lines",
                   pages=[dict(page=1,observation="Two schedules",units=rows)])
    book = review.translated(reading,deepcopy(reading),{},[dict(P1=dict(page=1))]*2,"2024-03-04")

    def proposal(title,limitation):
        item = action(5,subject=title,evidence=[dict(role="reference",at=[2]),dict(role="adopted",at=[3,4])],
                      facts=[dict(kind="component",at=3,value="Ferry timetable",component=None),
                             dict(kind="component",at=4,value="Rail timetable",component=None),
                             dict(kind="vote",at=5,value="Carried 5-2.",component=None,
                                  yes=5,no=2,abstain=None,total=None,unanimous=False)],
                      limitations=[limitation])
        return dict(meeting=dict(at=1,authority="Transit Board",meeting_type="Meeting",number=None),
                    actions=[item],tables=[],context=[dict(at=[1],reason="Identity")],coverage="All five lines")

    subject = "Ferry timetable\nRail timetable"
    for title in (None, "Carried 5-2.", subject):
        answers = [proposal(title,s) for s in ("No effective date","No starting date reported")]
        cases = [review.assemble(answer,book) for answer in answers]
        ruling = dict(pairs=[vote(first=5,second=5,basis=[],uncertainty="No effective date")])
        result = review.reconcile(*cases,answers,book,ruling)
        assert not result["verified"]
        assert [row["title"] for row in result["private"].values()]==([subject] if title==subject else [])
    unrelated = proposal("Ferry timetable and Rail timetable","No starting date")
    assert any("Unbound action subject" in issue for issue in review.finding_issues(unrelated,book))
