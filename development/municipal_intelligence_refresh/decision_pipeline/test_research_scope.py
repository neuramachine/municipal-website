"""Synthetic Decision Desk evidence, approval and attribution checks. No signed-in requests."""
from contextlib import contextmanager
import json

import pytest

import agent_desk as desk
import agent_evidence as ev
import agent_review as ar
import decision_transfer as transfer
from store import dump
from test_agent_desk import (Fake, REAL_TRANSPORT, decisions, offline, pages,
                             setup, unit, vote)


@pytest.mark.parametrize("case",["same","other_host","ambiguous","changed_file","unbound_link",
                                 "bad_offset","different_delivery","wrong_document","unsigned",
                                 "missing","not_research","outside"])
def test_signed_publisher_alias(tmp_path,monkeypatch,case):
    from contextlib import closing
    import sqlite3
    from store import digest
    monkeypatch.setattr(desk.store,"ROOT",tmp_path)
    base=tmp_path/"municipal_data/expansion_2020"
    base.mkdir(parents=True)
    primary="https://example.invalid/minutes.pdf"
    url="https://example.invalid/files/meeting.pdf"
    if case=="other_host":url="https://other.invalid/files/meeting.pdf"
    listing=base/"listing"
    pdf=base/"pdf"
    tag=f'<a href="{url}">'
    listing.write_text(tag)
    pdf.write_bytes(b"synthetic bytes")
    def capture(file,address):
        return dict(path=str(file),http_status=200,request_url=address,final_url=address,sha256=digest(file))
    link=dict(resolved_url=url,raw_start_tag=tag,source_tag_bytes=len(tag),
              source_byte_offset=int(case=="bad_offset"))
    register=dict(capture=capture(listing,primary),failure=None,
                  public_attachment_links=[] if case=="unbound_link" else [link])
    delivery=dict(capture=capture(pdf,url),failure=None,observed_at="2025-02-05")
    rpath=(tmp_path if case=="outside" else base)/"register.json"
    rpath.write_text(dump(register))
    dpath=base/"delivery.json"
    dpath.write_text(dump(delivery))
    entry=dict(literal_link=link,register_capture=str(rpath),delivery=str(dpath),
               method="literal_official_register_link_and_exact_source_bytes",original_sha256=digest(pdf))
    row=dict(id="doc",sha256=digest(pdf))
    signed=dict(source_url=primary,source_urls=[primary,url])
    data=dict(update=dict(encoded=dump(signed)),field_review=dict(
        capture=dict(delivery["capture"],observed_at=delivery["observed_at"])))
    meta=dict(signed,collection_field_completion=True)
    if case=="changed_file":pdf.write_bytes(b"replacement")
    if case=="missing":dpath.unlink()
    if case=="unsigned":data["update"]["encoded"]=dump(dict(signed,source_urls=[primary]))
    if case=="different_delivery":data["field_review"]["capture"]["observed_at"]="2020-01-01"
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("create table source_urls(url,document_id,metadata_json)")
        db.execute("insert into source_urls values(?,?,?)",(url,"doc",dump(entry)))
        db.execute("insert into source_urls values(?,?,?)",(primary,"other" if case=="wrong_document" else "doc","{}"))
        if case=="ambiguous":db.execute("insert into source_urls values(?,?,?)",(url,"other","{}"))
        if case=="same":
            desk.scope.verify_publisher_alias(db,row,meta,data,url)
        else:
            with pytest.raises((ValueError,FileNotFoundError)):
                desk.scope.verify_publisher_alias(None if case=="not_research" else db,row,meta,data,url)


def counters(i,c,o,r):
    return dict(inputTokens=i,cachedInputTokens=c,outputTokens=o,reasoningOutputTokens=r,totalTokens=i+o)


def test_count_only_reconciled_steps():
    a,b,total = counters(80,0,5,1),counters(95,70,10,0),counters(175,70,15,1)
    one = dict(total=a,last=a,elapsed_ms=11)
    two = dict(total=total,last=b,elapsed_ms=30)
    report = ev.steps([one,one,two],total)
    assert report["model_steps"]==2 and report["steps"][1]["cachedInputTokens"]==70
    for events in ([],[two],[one,dict(two,last={})],[two,one],[one,dict(two,last=total)]):
        assert ev.steps(events,total)["model_steps"] is None


def test_edited_draft_retains_packet_and_usage(monkeypatch):
    schema = ar.obj(pages=ar.array(ar.obj(view=ar.TEXT,original=ar.TEXT)))
    original = dict(pages=[dict(view="bad",original="a"),dict(view="P2",original="b")])
    edit = dict(path="pages/1/view",json=dump("P1"))
    v=object.__new__(ev.Views)
    v.files=[];v.history=[];v.draft=None;v.check=lambda:None
    v.validate_draft=lambda raw:["Invalid view"]
    count=counters(1200,500,15,1)
    class Client:
        review_turn="A"
        def turn(self,cwd,profile,packet,**kw):
            self.call("thread/start",{})
            self.call("turn/start",{})
            self.meter("T","A",dict(total=count,last=count))
            kw["source"].read(dict(draft=dump(original)))
            return dump(dict(submission=dict(edits=[edit]))),count
        def call(self,*args):
            return dict(thread=dict(id="T"),turn=dict(id="A"))
    @contextmanager
    def isolated(check):
        yield Client(),"."
    monkeypatch.setattr(ev,"isolated",isolated)
    monkeypatch.setattr(ev,"require_profiles",lambda *args:None)
    raw,rc=REAL_TRANSPORT(desk.request("read",{},schema,{}),v,lambda:None,lambda *args:None)
    assert rc["model_steps"]==1 and rc["submission"]=="edited_draft"
    assert json.loads(v.draft["raw"])==original
    assert raw==ev.edited(v.draft,rc["edits"],schema)
    original["pages"][0]["view"]="P1"
    assert json.loads(raw)==original
    for edits in ([],[edit,edit],[dict(edit,path="pages/0")],[dict(edit,path="pages/01")],
                  [dict(edit,path="pages/3")],[dict(edit,path="pages/1/secret")],
                  [dict(edit,json='{"a":1,"a":2}')],[dict(edit,json="null")],
                  [edit,dict(path="pages/1",json=dump(original["pages"][0]))]):
        with pytest.raises(ValueError):
            ev.edited(v.draft,edits,schema)
    with pytest.raises(ValueError):
        ev.edited(None,[edit],schema)


def test_explicit_edit_can_select_a_richer_schema_without_creating_a_path():
    schema=ar.obj(items=ar.array({"anyOf":[ar.obj(text=ar.TEXT),
        ar.obj(text=ar.TEXT,source=ar.obj(view=ar.TEXT))]}))
    draft={"raw":dump({"items":[{"text":"Correspondence"}]})}
    assert ev.apply_submission(draft,[],schema)==draft["raw"]
    with pytest.raises(ValueError):
        ev.apply_submission(None,[],schema)
    with pytest.raises(ValueError):
        ev.apply_submission({"raw":"{}"},[],schema)
    edit={"path":"items/1/source","json":dump({"view":"P3"})}
    assert json.loads(ev.edited(draft,[edit],schema))=={
        "items":[{"text":"Correspondence","source":{"view":"P3"}}]}
    assert "source" not in json.loads(draft["raw"])["items"][0]
    for bad in [dict(edit,path="items/1/extra"),dict(edit,path="items/2/source"),
                dict(edit,path="items/1/source/view",json='"P3"'),
                dict(edit,json='{"view":3}'),dict(edit,json='{"view":"P3","extra":1}')]:
        with pytest.raises(ValueError):
            ev.edited(draft,[bad],schema)


def test_compact_prose_and_private_english_replay(tmp_path):
    rows = pages()
    f = setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage.endswith("read"):
            u = a["pages"][1]["units"][2]
            a["pages"][1]["units"][2]=dict(view=u["view"],original=u["original"],english=u["english"][0])
    fake=Fake(rows,change=change)
    result=desk.run(f.work,simulate=fake)
    assert result["complete"] and fake.calls==["read","check_read","extract","check_extract"]
    packet=desk.checked_input(f.work)
    assert packet["synthetic"] and packet["input"]==ar.neutral(result["book"])
    assert packet["original"]==f.sha and packet["scope"]=="same_private_selection"
    for h,line in zip(packet["handles"],packet["input"]["passages"],strict=True):
        assert h["at"]==line["at"] and result["book"]["passages"][h["passage"]]["quote"]==line["text"]
        assert h["render"]==desk.digest(f.work/"pages"/f.sha/("page-%d.png"%line["page"]))
    assert "private first note" not in dump(packet) and "actions" not in packet["input"]
    for name in ("checked.json","checked.seal.json","read/response.json","check_read/request.json"):
        file=f.work/"research"/name
        saved=file.read_bytes()
        file.write_text(dump(dict(desk.read(file),tampered=True)))
        with pytest.raises(ValueError):
            desk.checked_input(f.work)
        file.write_bytes(saved)
    for file in (f.work/"pages"/f.sha/"page-2.png",f.work/"pages"/f.sha/"page-1.txt",f.pdf):
        saved=file.read_bytes()
        file.write_bytes(saved+b"changed")
        with pytest.raises(ValueError):
            desk.checked_input(f.work)
        file.write_bytes(saved)
    assert desk.checked_input(f.work)==packet
    f.patch(verified_document_type="reclassified")
    with pytest.raises(ValueError):
        desk.checked_input(f.work)


def test_dispute_omits_only_exact_unique_alignment(tmp_path):
    rows = [[unit("Budget committee 2025-01-01",date_role="meeting",iso="2025-01-01"),
             unit("A"),unit("Unique bridge"),unit("B"),unit("C")]]
    f=setup(tmp_path,rows)
    data=dict(meeting=dict(at=1,authority="Budget committee",number=None,meeting_type="Meeting"),
              coverage="All administration",context=[dict(at=[1,2,3,4,5],reason="Administration")],
              tables=[],actions=[])
    def change(stage,a,req,v):
        if stage=="check_read":
            units=a["pages"][0]["units"]
            units[1]["english"]=["Letter A"]
            units[3:]=[unit("B C")]
        if stage=="resolve_read":
            assert "native_discovery" not in req["input"]
            assert "Unique bridge" not in dump(req["input"])
            p,=req["input"]["disputes"]["pages"]
            assert [u["pos"] for u in p["first"]]==[1,3,4]
            assert p["second"][0]["original_from"]==1
            a["groups"]=[vote(page=1,first=[1],second=[1]),vote(page=1,first=[3,4],second=[3])]
    result=desk.run(f.work,simulate=Fake(rows,data,change))
    assert result["complete"] and not result["verified"]
    assert [p["quote"] for p in result["book"]["passages"].values()][1:]==["A","Unique bridge","B","C"]


@pytest.mark.parametrize("case",["no_crop","identical","alternative","mismatch","disjoint","same_scale",
                                 "two","legacy","forged","duplicate","foreign","withheld","corrected"])
def test_correlated_visual_risk_requires_an_alternative_view(tmp_path,case):
    rows=pages()
    f=setup(tmp_path,rows)
    def change(stage,a,req,v):
        if stage in ("read","check_read"):
            v.read(dict(page=1,box=[0,0,600,300],zoom=3))
            x=a["pages"][0]["units"][1]
            x.update(impact=dict(kind="recheck",links=[]),view=v.history[-1]["view"],reason="Digit in ink")
            if case=="mismatch" and stage=="check_read":
                x.update(original="Vendor Y guarantee NIS 8210",english=["Vendor Y guarantee NIS 8210"])
        if stage=="resolve_read":
            assert {r["reader"] for r in req["input"]["reader_regions"]}=={"first","second"}
            if case!="no_crop":
                box={"disjoint":[0,500,600,700],"same_scale":[0,0,700,310]}.get(case,[0,0,600,300])
                info=json.loads(v.read(dict(page=1,box=box,
                    zoom=3 if case in ("identical","same_scale","corrected") else 5))[0]["text"])
                assert info["views_left"]==ev.LIMITS["views_per_turn"]-1
                assert info["image_bytes_left"]==ev.LIMITS["view_bytes_per_turn"]-v.used
                assert bool(info["geometric_matches"])==(case not in ("identical","disjoint","corrected"))
                h=info["view"]
                cite={"two":["P1",h],"legacy":h+", P1","forged":[h,"missing"],
                      "duplicate":[h,h],"foreign":[h,"P2"]}.get(case,h)
                group=a["groups"][0]
                group["support"]=dict(view=cite,retain=[1],peer=[1],requires=[])
                if case=="withheld":
                    group.update(choose="withhold",reason="Cannot verify the digit")
                if case=="corrected":
                    feedback=json.loads(v.read(dict(draft=dump(a)))[0]["text"])
                    assert feedback["views_left"]==info["views_left"]
                    assert "support.view" in dump(feedback["mechanical_issues"])
                    v.read(dict(page=1,box=[0,0,750,420],zoom=3))
                    group["support"]["view"]=v.history[-1]["view"]
    result=desk.run(f.work,simulate=Fake(rows,change=change))
    assert "resolve_read" in [s.name for s in (f.work/"research").iterdir()]
    book=result["book"]
    assert ("8240" in book["pages"][0]["english"])==(case in ("alternative","same_scale","two","legacy","corrected"))
    if case in ("two","legacy"):
        proof=book["pages"][0]["regions"][1]["adjudicator_evidence"]
        assert len(proof)==2 and {x["handle"][0] for x in proof}=={"P","R"}
    assert not result["complete"] and not transfer.status(f.work)["register_admitted"]


@pytest.mark.parametrize("case",["matching","wrong_page","wrong_role","unsigned","ambiguous","wrong_print",
                                 "withhold","different_date","wrong_receipt"])
def test_corroboration_after_both_blind_readings(tmp_path,case):
    from test_decision_transfer import Example
    rows=pages()
    f=Example(tmp_path,dict(pages=[dict(page=n,english="\n".join(x["original"] for x in row))
                                 for n,row in enumerate(rows,1)]))
    day="2025-01-01"
    judgments=dict(role=dict(result="confirmed",final="committee_minutes"),
                   use=dict(result="confirmed",final="clear"),
                   date=dict(result="confirmed",final="meeting:"+day))
    notes=[dict(stage=s,status="supported",observations=[dict(function="meeting",
           normalized=day,printed=day,refs=["p2.image"])]) for s in ("initial","independent")]
    peer=notes[1]["observations"][0]
    if case=="wrong_page":peer["refs"]=["p1.image"]
    if case=="wrong_role":peer["function"]="signature"
    if case=="unsigned":judgments["date"]["result"]="pending"
    if case=="ambiguous":peer["refs"].append("p1.image")
    if case=="wrong_print":peer["printed"]="01.01.25"
    if case=="wrong_receipt":judgments["date"]["final"]="meeting:2025-01-02"
    f.review(judgments=judgments,date_notes=notes)
    f.paths["research"]=True
    f.select()
    def change(stage,ans,req,v):
        if stage in ("read","check_read"):
            assert "corroborated_meeting" not in req["input"]
            if stage=="read":
                v.read(dict(page=2,box=[0,0,800,320],zoom=3))
                ans["pages"][1]["units"][0].update(impact=dict(kind="recheck",links=[]),
                    view=v.history[-1]["view"],reason="Check the final digit")
            elif case=="different_date":
                ans["pages"][1]["units"][0]=unit("Meeting 2025-01-02",2,date_role="meeting",iso="2025-01-02")
        elif stage=="resolve_read":
            assert ("corroborated_meeting" in req["input"])==(case in ("matching","withhold"))
            group=ans["groups"][0]
            if case=="withhold":
                group.update(choose="withhold",reason="Original inconclusive")
                return
            v.read(dict(page=2,box=[0,0,880,350],zoom=3))
            group["support"]=dict(view=["P2",v.history[-1]["view"]],retain=[1],peer=[1],requires=[])
    fake=Fake(rows,change=change)
    check=desk.run(f.work,simulate=fake,reading_only=True)
    assert fake.calls==["read","check_read","resolve_read"]
    assert ("meeting" in check["collection_dates"])==(case=="matching")
    if case=="matching":
        marker=check["collection_dates"]["meeting"]
        assert marker["value"]==day and marker["page"]==2 and marker["review_sha256"]
        packet=desk.checked_input(f.work)
        assert packet["collection_dates"]["meeting"]==marker and "review_sha256" not in dump(packet["input"])
    if case in ("withhold","different_date"):
        assert not check["can_extract"]


def dispute_data():
    rows=pages()
    rows[0]=[unit("Supplier Bond NIS",form="header",finance="guarantee",english=["Supplier","Bond NIS"]),
             unit("Another vendor 8240",form="row",finance="guarantee",english=["Another vendor","8240"])]
    data=decisions()
    data["context"][0]["at"]=[1,2,3]
    a=data["actions"][0]
    a.update(independence="Exclusion directly stated, separate opening column is unnecessary.",
             evidence=[dict(role="related_row",at=[2])],
             facts=[dict(kind="table_amount",at=2,subject_column=1,column=2,function="guarantee",
                         currency="NIS",period=None,scale=None,unit=None,stage=None,vat=None)])
    return rows,data


@pytest.mark.parametrize("case",["separate","no_certificate","wrong_withheld","no_shared_basis",
    "no_independence","no_limit","no_authority","other_subject","condition","dependency",
    "unresolved","unissued","attached","wrong_stage","independent_omission","wrong_owner",
    "extra_valid","missing_header","binding_only","unconfirmed_actor","first_account",
    "same_bad_support","overlap","separate_lookup","required_lookup"])
def test_independence_is_a_source_judgment_not_a_repair(tmp_path,case):
    rows,data=dispute_data()
    if case=="missing_header":
        rows[0][0]=unit("Opening register")
    if case=="attached":
        rows[1][1]=unit("Vendor Y excluded for guarantee NIS 30",2,finance="guarantee")
    if case=="extra_valid":
        rows[1].append(unit("Reference code AF",2))
    f=setup(tmp_path,rows)
    if case=="dependency":
        data["actions"][1]["depends"]=[4]
    if case in ("separate_lookup","required_lookup"):
        data["actions"][0].update(evidence=[dict(at=[1],role="background")],
                                   facts=[dict(at=1,kind="identifier",value="not in proof",component=None)])
        if case=="required_lookup":
            data["actions"][0]["ref"]="not in proof"
    if case=="first_account":
        data["actions"][0]["reason"]="The disqualification and the other company's 8240"
    if case=="overlap":
        data["actions"][0]["evidence"].append(dict(at=[2],role="adopted"))
    def change(stage,a,req,v):
        if stage in ("extract","check_extract"):
            act=a["actions"][0]
            if stage=="check_extract" and case!="same_bad_support":
                act.update(evidence=[],facts=[],independence="The statement alone establishes the exclusion.")
                if case=="no_independence":act.update(independence=None)
                if case=="unresolved":act.update(type="unresolved")
                if case=="wrong_stage":act.update(scope="preliminary")
                if case=="other_subject":act.update(subject="Different company")
                if case=="condition":act.update(facts=[dict(kind="condition",at=4,component=None,value="guarantee amount")])
                if case=="independent_omission":a["actions"].pop(0)
                if case=="unconfirmed_actor":act.update(when="meeting")
            if case=="unissued" and stage=="extract":act["evidence"][0]["at"]=[2000]
            if case=="wrong_owner" and stage=="extract":act["independence"]=None
            if case=="no_authority":a["meeting"].update(at=None,authority=None)
            if case=="extra_valid":
                act["evidence"].append(dict(role="background",at=[9]))
                act["facts"].append(dict(kind="identifier",value="AF",at=9,component=None))
        if stage=="resolve_extract":
            if case=="independent_omission":
                a["pairs"]=[vote(first=4,second=None,choose="withhold",basis=[])]
                return
            if not a.get("pairs"):return
            pair=next((p for p in a["pairs"] if p["first"]==4),None)
            if not pair:return
            pair.update(choose="second",basis=[4],uncertainty="The separate amount is unverified",
                        reason="Both accounts exclude Vendor Y without relying on an opening amount")
            if "supporting" in req["input"]["disputes"]:
                pair.update(independent_of=[2])
                if case=="first_account":pair["choose"]="first"
                if case in ("separate_lookup","required_lookup"):pair["independent_of"]=[1]
                if case=="no_certificate":pair.pop("independent_of")
                if case=="wrong_withheld":pair.update(independent_of=[1])
                if case=="no_shared_basis":pair.update(basis=[])
                if case=="no_limit":pair.update(uncertainty="")
                if case=="binding_only":pair.update(choose="withhold",basis=[])
    result=desk.run(f.work,simulate=Fake(rows,data,change))
    assert not result["complete"] and not transfer.status(f.work)["register_admitted"]
    assert not any(row["type"]=="rejected" for row in result["verified"].values())
    private=[row for row in result["private"].values() if row["type"]=="rejected"]
    assert bool(private)==(case in ("separate","no_authority","dependency","missing_header","extra_valid",
                                    "same_bad_support","first_account","separate_lookup"))
    if private:
        row,=private
        pos=0 if case=="separate_lookup" else 1
        assert "8240" not in dump(row) and row["withheld_claims"]==[list(result["book"]["passages"])[pos]]
        assert "not in proof" not in dump(row)
        assert row["reason"]==row["adjudication"]["reason"]
        assert not row["facts"] or case=="extra_valid" and row["facts"][0]["kind"]=="identifier"
        assert "supporting" in result["accounts"][0]
    if case=="dependency":
        assert not result["verified"] and len(result["private"])==1
    if case=="wrong_owner":
        assert "Unbound supporting row subject" in dump(result["failures"])
    assert not (f.work/"exports").exists()


def test_pending_and_duplicate_usage_notifications(monkeypatch):
    """Real Collection stdio parser, including a notification before the turn/start reply."""
    from io import BytesIO
    from types import SimpleNamespace
    one,two,total=counters(10,0,3,1),counters(15,8,4,0),counters(25,8,7,1)
    def msg(method,**params):
        return dict(method=method,params=dict(threadId="T",turnId="A",**params))
    early=msg("thread/tokenUsage/updated",tokenUsage=dict(last=one,total=one))
    messages=[
        dict(id=1,result=dict(account=dict(type="chatgpt"))),
        dict(id=2,result=dict(data=[dict(model=ev.BASE["model"],inputModalities=["image"],
                                        supportedReasoningEfforts=[dict(reasoningEffort="low")])])),
        dict(id=3,result=dict(thread=dict(id="T"),model=ev.BASE["model"],modelProvider="openai")),
        early,dict(id=4,result=dict(turn=dict(id="A"))),early,
        msg("item/completed",item=dict(type="agentMessage",text="{}")),
        msg("thread/tokenUsage/updated",tokenUsage=dict(last=two,total=total)),
        msg("turn/completed",turn=dict(id="A",status="completed"))]
    client=ev.MeteredClient(SimpleNamespace(stdin=BytesIO()),lambda:None)
    client.buf=bytearray("".join(dump(msg)+"\n" for msg in messages).encode())
    @contextmanager
    def isolated(check):
        yield client,"."
    monkeypatch.setattr(ev,"isolated",isolated)
    v=object.__new__(ev.Views)
    v.files=[];v.history=[];v.draft=None;v.validate_draft=None
    v.images_only()
    record={}
    raw,receipt=REAL_TRANSPORT(desk.request("read",{},ar.obj(),{}),v,lambda:None,record.__setitem__)
    assert raw=="{}" and record==dict(thread="T",turn="A") and not client.buf
    assert receipt["usage"]==total and len(receipt["usage_events"])==3 and receipt["model_steps"]==2
    assert sum(s["totalTokens"] for s in receipt["steps"])==32


@pytest.mark.parametrize("source,english,valid",[
    ("Delta −2","Delta −2",True),("Delta −2","Delta 2",False),
    ("Deficit -2 USD","Deficit 2 USD",False),("2 ו-2","2 and 2",False),
    ("Range 3-6","Range 3-6",True),("Balance +20 $","Balance +20 €",False)])
def test_signs_and_currency_cannot_be_silently_converted(source,english,valid):
    u=unit(source,english=[english])
    answer=dict(source=dict(issuer="Example",purpose="Minutes",reason="Heading"),
                pages=[dict(page=1,observation="Amounts",units=[u])],coverage="All")
    problems=ar.reading_issues(answer,{"P1":dict(page=1)},1)
    assert ar.readable(u)==valid
    assert bool(problems)!=valid
    if not valid:
        assert "Original tokens" in problems[0] and "English tokens" in problems[0]


@pytest.mark.parametrize("other",["same","opposite","different_count","missing","invalid"])
def test_marked_options_are_independent_physical_readings(other):
    def read(ordinal,count):
        state=dict(kind="marked",selected=ordinal,alternatives=count) if ordinal is not None else "marked"
        u=unit("A / B / C",state=state,english=["A / B / C"])
        raw=dict(source=dict(issuer="Town",purpose="Review",reason="Signature",eligibility="original"),
                 pages=[dict(page=1,observation="A marked form",units=[u])],coverage="Complete")
        return ar.submission(dump(raw),ar.READING)
    left=read(1,3)
    right=read({"opposite":2,"missing":None,"invalid":4}.get(other,1),2 if other=="different_count" else 3)
    delta=ar.read_differences(left,right)
    resolution={}
    if delta:
        focused=ar.focused_read(delta)
        assert focused["pages"][0]["first"][0]["choice"]==[1,3]
        resolution=dict(groups=[vote(page=1,first=[1],second=[1])])
    result=ar.translated(left,right,resolution,[dict(P1=dict(page=1))]*2,None)
    if other=="same":
        assert ar.neutral(result)["passages"][0]["choice"]==[1,3]
    else:
        assert not result["passages"] and result["missing"]


@pytest.mark.parametrize("ruling",["withhold","first"])
def test_unverified_multi_unit_gap_never_carries_a_header(ruling):
    header=unit("Owner | Fee",form="header",finance="rate",english=["Owner","Fee"])
    row=unit("Board | 12",form="row",finance="rate",english=["Board","12"])
    gap=unit("Unknown",state="unreadable",english=[],reason="Ink lost")
    last=unit("Club | 24",form="row",finance="rate",english=["Club","24"])
    def reading(text):
        return dict(source=dict(issuer="Town",eligibility="original"),
                    pages=[dict(page=1,units=[header,row,dict(gap,original=text),dict(gap,original=text),last])])
    g=vote(page=1,first=[1,2],second=[1,2],choose=ruling)
    result=ar.translated(reading("A"),reading("B"),dict(groups=[g]),[dict(P1=dict(page=1))]*2,None)
    a,b,c=ar.neutral(result)["passages"]
    assert result["missing"] and b["header"]==a["at"] and c["header"] is None


def test_bad_dispute_reference_cannot_overwrite_a_fixed_agreement():
    def reading(translation):
        return dict(source=dict(issuer="District",eligibility="original"),pages=[dict(page=1,units=[
            unit("First"),unit("A",english=[translation]),unit("Agreed"),
            unit("B",english=[translation]),unit("End")])])
    a,b=reading("One"),reading("Two")
    delta=ar.read_differences(a,b)
    for invalid in (0,2,4,500):
        groups=[vote(page=1,first=[1,invalid],second=[1]),vote(page=1,first=[3],second=[3])]
        resolution=ar.restore_agreements(delta,dict(groups=groups))
        result=ar.translated(a,b,resolution,[dict(P1=dict(page=1))]*2,None)
        assert result["missing"]
        assert [p["quote"] for p in result["passages"].values()]==["First","Agreed","One","End"]


@pytest.mark.parametrize("case",["same","unverified_subject","wrong_column","conflicting_role"])
def test_single_table_claim_keeps_the_full_proof_contract(tmp_path,case):
    rows,data=dispute_data()
    rows[0][1]=unit("Vendor Y 8240",form="row",finance="guarantee",
                    english=["Vendor Y","8240"])
    if case=="unverified_subject":
        rows[0][1]=unit("Vendor X 8240",form="row",finance="guarantee",english=["Vendor X","8240"])
    first=data["actions"][0]
    first["independence"]=None
    if case=="wrong_column":
        first["facts"][0]["column"]=3
    f=setup(tmp_path,rows)
    def change(stage,answer,req,views):
        if stage=="extract":
            answer["actions"][0]["evidence"]=[] if case!="conflicting_role" else [dict(role="identity",at=[2])]
    fake=Fake(rows,data,change)
    result=desk.run(f.work,simulate=fake)
    if case=="same":
        assert result["complete"] and "resolve_extract" not in fake.calls
        fact,=next(iter(result["verified"].values()))["facts"]
        assert fact["subject"]=="Vendor Y" and fact["value"]=="8240" and fact["function"]=="guarantee"
        assert fact["header_proof"]!=fact["proof"]
        assert transfer.status(f.work)["register_admitted"]
    else:
        assert not result["complete"] and not transfer.status(f.work)["register_admitted"]
        assert not any(r["type"]=="rejected" for r in result["verified"].values())


@pytest.mark.parametrize("unrelated", [None, [], [2]])
def test_separation_is_scoped_to_one_disputed_act(tmp_path,unrelated):
    rows,data=dispute_data()
    f=setup(tmp_path,rows)
    def edit(stage,a,req,v):
        if stage=="check_extract":
            a["actions"][0].update(evidence=[],facts=[],independence="Direct exclusion in passage 4")
            a["actions"][1]["subject"]=None
        if stage=="resolve_extract":
            first,second=a["pairs"]
            first.update(basis=[4],independent_of=[2],uncertainty="Separate value held",
                         reason="Direct exclusion supported by both accounts")
            if unrelated is not None:
                second.update(independent_of=unrelated)
    result=desk.run(f.work,simulate=Fake(rows,data,edit))
    assert [r["type"] for r in result["private"].values()]==["rejected"]
    assert [r["type"] for r in result["verified"].values()]==([] if unrelated else ["recommended","accepted"])
    assert not transfer.status(f.work)["register_admitted"]


def test_corrected_draft_replays_and_detects_changed_patch(tmp_path):
    rows=pages()
    f=setup(tmp_path,rows)
    fake=Fake(rows)
    def provider(req,views,check,record):
        raw,receipt=fake(req,views,check,record)
        if req["stage"]=="read":
            draft=json.loads(raw)
            draft["pages"][0]["units"][0]["view"]="P999"
            views.read(dict(draft=dump(draft)))
            assert "Unissued view" in dump(views.draft["issues"])
            edits=[dict(path="pages/1/units/1/view",json=dump("P1"))]
            receipt.update(submission="edited_draft",edits=edits)
            assert ev.edited(views.draft,edits,req["schema"])==raw
        return raw,receipt
    assert desk.run(f.work,simulate=provider)["complete"]
    assert transfer.status(f.work)["register_admitted"] and desk.checked_input(f.work)["synthetic"]
    file=f.work/"research"/"read"/"response.json"
    response=desk.read(file)
    response["receipt"]["edits"][0]["json"]=dump("P2")
    file.write_text(dump(response))
    with pytest.raises(ValueError,match="draft edits"):
        desk.checked_input(f.work)
    assert len(fake.calls)==4

