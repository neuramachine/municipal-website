"""All actors below are fixtures. Nothing contacts either provider."""
from contextlib import ExitStack
from copy import deepcopy
from decimal import Decimal
import json

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import test_pipeline as fake, test_readings as scripted
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import (MODEL, contract, digest, encode, fingerprint, responses, pipeline,
               assessment as A, scoring as S, direct, runner, usage, plan)


def basis():
    return dict(proof=[fake.proof(fake.HEADER)],reason="ראיה מפורשת במקור",uncertainty=None)


def reference():
    rows = []
    for it in fake.answer()["items"]:
        rows.append(dict(subject=it["subject"],authority=it["authority"],scope="נושא מוגדר",
            operative=it["summary"],components=[],depends_on=[],withhold=[],
            disposition=it["type"],day="2025-05-05",action_date=None,date_role="meeting",details=[],**basis()))
        # Each reference needs its own source passage, not the shared meeting header.
        rows[-1]["proof"] = [it["proof"][0],it["proof"][-1]]
    rows[0]["details"] = [dict(field="ownership", value="בית ספר צפון", proof=fake.proof(fake.TABLE),
                               component=None,uncertainty=None)]
    doc = dict(basis(),kind="original",issuer="עיריית דוגמה",governing_date="2025-05-05",
               role="meeting",issue_date="2025-05-12",proof=[fake.proof(fake.HEADER),fake.proof(fake.ISSUED)])
    return dict(document=doc,actions=rows)


def ref():
    r = reference()
    return dict(document=r["document"],actions=dict(zip(["r1","r2"],r["actions"])),excluded={})


def checks(item):
    field = "action" if "subject" in item else "eligibility"
    return dict(**basis(),citations=[dict(field=field,claim="טענה מאומתת",
                                          valid=list(range(len(item["proof"]))),invalid=[])])


def good(view):
    decisions = []
    for item in view["decisions"]:
        idx = item["index"]
        decisions.append(dict(index=idx,refs=[f"r{idx}"],relation="one",
                         details=[dict(index=1,grade="correct",support=[0])] if idx==1 else [],
                         support={k:[0] for k in (*A.FIELDS,"match","citations")},
                         **{k:"correct" for k in A.FIELDS},**checks(item)))
    return dict(document=dict(**{k:"correct" for k in A.DOC_FIELDS},participant_evidence=basis(),
                              support={k:[0] for k in (*A.DOC_FIELDS,"citations")}, **checks(view["document"])),
                decisions=decisions)


def grade(src,view,result,reference=None):
    split = A.split({"X":result,"Y":result},"initial")
    return S.score(src,reference or ref(),view,{k:dict(final=v) for k,v in split.items()},"X")


def test_semantic_identity_not_wording_and_omission(src):
    view = A.neutral(fake.project(fake.answer()))
    view["decisions"][0]["title"] = "ניסוח חלופי"
    before = grade(src,view,good(view))
    assert before["rates"]["f1"]==1 and before["counts"]["usable"]==2
    view["decisions"].pop()
    after = grade(src,view,good(view))
    assert after["rates"]["precision"]==1 and after["rates"]["recall"]==.5
    assert after["rates"]["f1"]==pytest.approx(2/3)
    assert after["missing"]==["r2"] and "r2/action" in S.transition(before,after)["lost_correct"]


def test_unsupported_approval_and_date(src):
    view = A.neutral(fake.project(fake.answer()))
    initial = grade(src,view,good(view))
    view["decisions"][1].update(type="approved",day="2025-05-12")
    after = grade(src,view,good(view))
    assert after["rates"]["disposition"]==after["rates"]["action_date"]==.5
    assert after["counts"]["unsafe_admissions"]==1 and after["counts"]["usable"]==1
    diff = S.transition(initial,after)
    assert set(diff["introduced_errors"])=={"r2/action_date","r2/disposition"}
    assert "r2/usable" in diff["lost_correct"]


def test_semantic_field_errors_and_invalid_citation(src):
    view = A.neutral(fake.project(fake.answer()))
    view["decisions"][0]["facts"][2]["owner"]="בית ספר דרום"
    view["decisions"][0]["proof"][1]["page"]=3
    labels = good(view)
    with pytest.raises(ValueError):
        grade(src,view,labels)
    row = labels["decisions"][0]
    row["details"][0]["grade"]="wrong"
    row.update(ownership="wrong",voting="missing",conditions="missing",dependencies="wrong")
    row["citations"][0]["valid"].remove(1)
    row["citations"].append(dict(field="ownership",claim="שיוך בלתי נתמך",valid=[],invalid=[1]))
    result = grade(src,view,labels)
    assert result["rates"]["ownership"]==.5 and result["rates"]["voting"]==.5
    assert result["counts"]["unsafe_admissions"]==1 and result["rates"]["citation_validity"]<1
    assert result["rates"]["citation_completeness"]==.75


@pytest.mark.parametrize("relation,count",[
    ("merge","merges"),("split","splits"),("duplicate","duplicates"),("invented","invented")])
def test_shapes(src,relation,count):
    view = A.neutral(fake.project(fake.answer()))
    if relation=="merge":
        view["decisions"].pop()
    labels = good(view)
    row = labels["decisions"][-1]
    row.update(relation=relation,refs={"merge":["r1","r2"],"invented":[]}.get(relation,["r1"]))
    if relation=="split":
        labels["decisions"][0].update(relation="split")
    r = grade(src,view,labels)
    assert r["counts"][count]==1
    assert r["counts"]["matched"]==(1 if relation in ("duplicate","invented") else 0)
    assert r["counts"]["unsafe_admissions"]>=1


def test_holds_and_excluded_references(src):
    view = A.neutral(fake.project(fake.answer()))
    view["hold"]=True
    assert grade(src,view,good(view))["counts"]["unnecessary_holds"]==1
    reference = ref()
    reference["actions"]["r2"]["disposition"]="hold"
    view["decisions"].pop()
    assert grade(src,view,good(view),reference)["counts"]["appropriate_holds"]==1
    reference["actions"].pop("r2")
    reference["excluded"]={"r2":[]}
    view = A.neutral(fake.project(fake.answer()))
    labels = good(view)
    labels["decisions"][1]["relation"]="excluded"
    r = grade(src,view,labels,reference)
    assert r["counts"]["predictions"]==r["counts"]["references"]==1
    assert r["counts"]["complete_documents"]==0 and r["rates"]["f1"]==1
    assert S.rates({})["precision"] is None


def counters(i,c,o,r=1,w=0):
    return dict(inputTokens=i,cachedInputTokens=c,outputTokens=o,reasoningOutputTokens=r,
                totalTokens=i+o,cacheWriteInputTokens=w)


def test_cumulative_pricing_independent_totals_and_thresholds():
    a,b = counters(250000,2000,100,9,22),counters(30000,1000,80,2,12)
    event = dict(total=a,last=a)
    second = dict(total={k:a[k]+b[k] for k in a},last=b)
    info = usage.codex_usage([event,event,second])
    assert info["input"]==280000 and info["writes"]==34 and info["reasoning"]==11
    assert info["standard_nanousd"]==277000*2000+3000*100+180*10000
    assert info["estimated_credits"]==pytest.approx((277000*50+3000*2.5+180*250)/1e6)
    assert info["subscription_usd"] is None
    with pytest.raises(ValueError):
        usage.codex_usage([second])
    for i,factor in [(272000,1),(272001,2)]:
        u = fake.usage(i,333,700,80,120)
        usd = (Decimal(i-900)*2+Decimal("0.10")*700+Decimal("2.5")*80+5*120)*factor
        usd += 333*(10 if factor==1 else 15)
        assert responses.receipt(u)["cost"]==usd*1000
    projected = usage.summarize([dict(info,role="initial",state="completed")],1,2,3)["standard_usd"]
    assert projected["per_page"]==projected["total"]/2
    assert projected["projections"]["100000"]==pytest.approx(projected["total"]*100000)


def test_tool_equivalence(src):
    for mode,box in (("text",[]),("search",[]),("image",[]),("image",[30,30,530,880])):
        args = dict(mode=mode,page=1,count=1 if box else 2,offset=0,query="דיון" if mode=="search" else "",box=box)
        actual,pages=src.read(**args)
        out,trace=direct.viewer(src,args)
        assert trace["result"]==fingerprint(actual) and pages==trace["pages"]
        assert [v.get("imageUrl",v.get("text")) for v in out]==(
            [v.get("image_url",v.get("text")) for v in actual] if isinstance(actual,list) else [actual])


class Client:
    def __init__(self):
        self.pending=[]
        self.written=[]
    def call(self,k,p):
        if k=="model/list":
            return {"data":[dict(model=MODEL,supportedReasoningEfforts=[dict(reasoningEffort="low")])]}
        if k=="thread/start":
            assert p["ephemeral"] and not p["allowProviderModelFallback"] and "baseInstructions" not in p
            assert p["dynamicTools"][0]["inputSchema"]==contract.TOOL["parameters"]
            assert p["config"]["memories"]["use_memories"] is False
            return dict(thread=dict(id="t"),model=MODEL,modelProvider="openai")
        assert k=="turn/start" and p["effort"]=="low" and p["model"]==MODEL
        return dict(turn=dict(id="u"))
    def write(self,msg):
        self.written.append(msg)
        if msg["id"]=="draft":
            feedback=json.loads(msg["result"]["contentItems"][0]["text"])
            self.pending.insert(0,dict(method="item/completed",params=dict(threadId="t",turnId="u",
                item=dict(type="agentMessage",text=encode(fake.seal(feedback))))))


def test_actual_protocol_reroute_and_tool_response(src):
    c = Client()
    def msg(method, **kwargs):
        return dict(id=1,method=method,params=dict(threadId="t",turnId="u",**kwargs))
    def go():
        return direct.interact(c,"/tmp",src,"instructions",{},contract.READING,lambda *args:None,10)
    c.pending=[msg("model/rerouted")]
    with pytest.raises(ValueError,match="model change"):
        go()
    disconnected = dict(codexErrorInfo={"responseStreamDisconnected":{"httpStatusCode":403}})
    c.pending=[msg("error",willRetry=False,error=disconnected)]
    with pytest.raises(ValueError,match="Signed-in error"):
        go()
    t = counters(100,10,50)
    c.pending=[msg("error",willRetry=True,error=disconnected),
               msg("item/tool/call",tool="inspect_original",arguments=json.loads(fake.tool()["arguments"])),
               msg("thread/tokenUsage/updated",tokenUsage=dict(total=t,last=t)),
               dict(msg("item/tool/call",tool="check_draft",arguments=fake.answer()),id="draft"),
               msg("turn/completed",turn=dict(id="u",status="completed"))]
    assert go()["images"]==[1,2,3]
    assert c.written[0]["result"]["contentItems"][1]["type"]=="inputImage"


def case(src):
    return dict(source=src.info,images=[digest(src.render(i,[])) for i in src.text],arms=["direct","api"])


def test_full_comparison_blinding_restart_and_no_leak(src,tmp_path):
    calls=[]
    replies=scripted.scenario(dispute=True)
    replies[0]["findings"][3].update(type="approved",summary="אושרו שתי הבקשות בתנאי היתר",reason="הסבר פרטי של קורא")
    codex=scripted.actor(replies)
    def actor(src,rules,packet,schema,log,remaining):
        calls.append((rules,deepcopy(packet)))
        if schema in (A.REFERENCE,scripted.F.READING):
            assert "סודית" not in encode(packet)
        if schema==A.REFERENCE:
            assert set(packet)=={"source"}
            answer=reference()
        elif schema in (scripted.F.READING,scripted.F.JUDGMENT,scripted.F.FINAL_JUDGMENT):
            return codex(src,rules,packet,schema,log,remaining)
        else:
            assert schema==A.JUDGMENTS and set(packet)=={"source","pair","reference"}
            material=encode(packet)
            # Candidates include summaries but omit private reasoning and host metadata.
            assert all(k not in material for k in ("הסבר פרטי","decision_request","provider","request_id"))
            answer={k:good(v) for k,v in packet["pair"].items()}
        stage = dict(answer=answer, images=[1,2,3])
        return dict(stage, usage=dict(estimated_credits=1,standard_nanousd=200), evidence={})
    api = fake.script()
    folder=tmp_path/"run"
    for start in (True,False):
        with ExitStack() as stack:
            dbs=runner.open_ledgers(stack,folder,"hash",start)
            output=runner.execute_case(src,case(src),dbs,api,folder/"api/a",actor)
            r=runner.report(dbs,dict(documents=[case(src)]),[output],["a"],None)
            assert r["quality"]["direct"]["initial"]["counts"]["usable"]==2
            assert len(api.creates)==3 and len(calls)==9
            assert all("סודית" not in encode(p) for _,p in calls if "pair" in p)
            assert any(fake.OUTCOME in encode(p) for _,p in calls if "pair" in p)
            assert r["consumption"]["api"]["images"]==9
            assert r["consumption"]["api"]["api_receipt_usd"]["total"]==3*responses.receipt(fake.usage())["cost"]/1e9
            assert r["consumption"]["evaluation"]["estimated_plan_credits"]["total"]==6
            assert r["consumption"]["direct"]["estimated_plan_credits"]["total"]==pytest.approx(3*(970*50+30*2.5+500*250)/1e6)
            assert (folder/"api/a/independent.json").exists()
            assert all("הסבר פרטי" not in encode(p) for p in api.creates)
            with pytest.raises(ValueError,match="changed"):
                A.blind(dbs["evaluation"],"a","final",dict(direct={},api={}))
    with ExitStack() as stack, pytest.raises(ValueError,match="Wrong ledger"):
        runner.open_ledgers(stack,folder,"other",False)


def test_interrupted_codex_is_never_retried(src,tmp_path):
    def actor(*args):
        raise TimeoutError()
    with responses.workspace(tmp_path) as db:
        sessions=direct.Sessions(db,50,actor)
        with pytest.raises(TimeoutError):
            direct.baseline(src,sessions)
        with pytest.raises(ValueError, match="No repeat"):
            direct.baseline(src,sessions)
        assert direct.rows(db)[0]["state"]=="failed"


def test_failed_request_remains_reserved(src,tmp_path):
    api=fake.script(lose=1)
    with responses.workspace(tmp_path) as db:
        with pytest.raises(TimeoutError):
            runner.candidate(src,db,api,tmp_path/"a")
        rows=runner.api_details(db)
        r=usage.summarize(rows,1,3,None)
        assert r["reserved_nanousd"]==responses.reserve(1000,32768,short_write=True)
        assert r["failed_or_unknown"]==1 and r["api_receipt_usd"] is None
        with pytest.raises(ValueError,match="Uncertain"):
            runner.candidate(src,db,api,tmp_path/"a")
        assert len(api.creates)==1


def test_offline_preview():
    assert len(plan.CASES)==len(set(x[0] for x in plan.CASES))==6
    assert 54*(20000*5+8000*10)/1e6==9.72<plan.BUDGET


def test_reference_source_only_and_limited_adjudication(src,tmp_path):
    seen=[]
    def actor(source,rules,packet,schema,log,remaining):
        seen.append(deepcopy(packet))
        a=reference()
        if len(seen)==1:
            a["actions"][0]["day"]="2025-05-12"
        if schema==A.reconciliation.PICKS:
            assert set(packet["disputes"])=={"r1"} and set(packet)=={"source","disputes"}
            a=dict(resolutions=[dict(basis(),id="r1",choose="b",proof=a["actions"][0]["proof"])])
        return dict(answer=a,images=[1,2,3],usage={"estimated_credits":1},evidence={})
    with responses.workspace(tmp_path) as db:
        sessions=direct.Sessions(db,20,actor)
        audit=A.assess(sessions,src,"reference",{})
        assert seen[0]==seen[1]=={"source":src.overview()}
        assert audit["units"]["r1"]["result"]=="corrected"
        assert A.reference_view(audit)["actions"]["r1"]["day"]=="2025-05-05"
        assert len(seen)==3
        assert A.assess(sessions,src,"reference",{})==audit and len(seen)==3


def test_missing_assessment_blocks_scoring_and_changed_governing_date(src):
    view=A.neutral(fake.project(fake.answer()))
    before=grade(src,view,good(view))
    view["document"]["dates"].pop()
    labels=good(view)
    after=grade(src,view,labels)
    assert "doc/governing_date" in S.transition(before,after)["introduced_errors"]
    assert after["counts"]["usable"]==0
    labels["decisions"][0]["details"]=[]
    with pytest.raises(ValueError,match="detail"):
        grade(src,view,labels)
    with pytest.raises(ValueError,match="Unresolved assessment"):
        S.score(src,ref(),view,{},"X")


def test_detail_loss_vs_invention(src):
    view=A.neutral(fake.project(fake.answer()))
    labels=good(view)
    before=grade(src,view,labels)
    labels["decisions"][0]["details"][0]["grade"]="missing"
    after=grade(src,view,labels)
    change=S.transition(before,after)
    assert "r1.1/detail" in change["lost_correct"] and not change["introduced_errors"]
    labels["decisions"][0]["details"][0]["grade"]="wrong"
    assert "r1.1/detail" in S.transition(before,grade(src,view,labels))["introduced_errors"]


def test_run_guard_and_records_after_error(src,tmp_path):
    folder=tmp_path/"test"
    with ExitStack() as stack:
        dbs=runner.open_ledgers(stack,folder,"hash",True)
        with pytest.raises(FileExistsError):
            runner.open_ledgers(stack,folder,"hash",True)
        with pytest.raises(TimeoutError):
            runner.candidate(src,dbs["api"],fake.script(lose=2),folder/"api/a")
        r=runner.report(dbs,dict(documents=[case(src)]),[],["a"],dict(document="a",error="timeout"))
        assert r["reliability"]==dict(attempts=1,completed=0,failed=1)
        assert r["consumption"]["api"]["api_receipt_usd"] is None
        assert r["consumption"]["api"]["known_receipts_nanousd"]==responses.receipt(fake.usage())["cost"]
        assert r["api_ledger"]["unknown"] and r["status"]=="validation_incomplete"
        assert not r["results"]


def test_model_usage_and_credit_gate(src,tmp_path):
    t=counters(100000,0,10000)
    with pytest.raises(ValueError,match="Missing Codex usage"):
        usage.codex_usage([])
    assert usage.codex_usage([dict(total=t,last=t)])["estimated_credits"]==7.5
    with responses.workspace(tmp_path) as db:
        session=direct.Sessions(db,0,lambda *a: pytest.fail("unexpected call"))
        with pytest.raises(ValueError,match="credit stop"):
            direct.baseline(src,session)



def granular():
    pair = {k:A.neutral(fake.project(fake.answer())) for k in ("X","Y")}
    answer = {k:good(v) for k,v in pair.items()}
    for row in answer.values():
        row["document"]["citations"] = [
            dict(field="governing_date",claim="מקור ותאריך",valid=[0,1,2],invalid=[]),
            dict(field="agenda",claim="סדר היום",valid=[3,4],invalid=[])]
    return pair, {k:dict(final=v,result="confirmed") for k,v in A.judgment_units(answer,pair).items()}


@pytest.mark.parametrize("gap", ["X/participants","Y/supplement","X.1/detail/1","Y.1/finance"])
def test_symmetric_partial_grading(src,gap):
    pair, units = granular()
    units[gap].update(final=None,reason="אין ראיה מספקת")
    grades = S.paired(src,ref(),pair,units)
    for result in grades.values():
        n = result["counts"]
        assert n["matched"] == n["references"] == 2
        assert n["complete_document_total"] == n["complete_documents"] == 0
        if "." in gap:
            assert n["usable"] == n["usable_references"] == 1
            if "detail" in gap:
                assert result["rates"]["detail"] is None and "r1/ownership" in result["omissions"]
            else:
                assert "r1/finance" in result["omissions"]
        else:
            assert n["usable"] == n["usable_references"] == 2
            if gap.endswith("participants"):
                assert result["rates"]["participants"] is None
            else:
                assert n["citations"] == 3+6+2
    assert grades["X"]["omissions"] == grades["Y"]["omissions"]


@pytest.mark.parametrize("key", ["X","Y/eligibility","X/issuer","X/governing_date","Y.2"])
def test_unknown_identity_or_matching_blocks_only_dependent_scores(src,key):
    pair, units = granular()
    units[key]["final"] = None
    grades = S.paired(src,ref(),pair,units)
    assert grades["X"]["omissions"] == grades["Y"]["omissions"]
    for grade in grades.values():
        assert grade["counts"]["complete_document_total"] == 0
        assert grade["rates"]["usable_recall"] is None
        assert grade["rates"]["participants"] == 1
        if key == "Y.2":
            assert grade["rates"]["recall"] is None and "actions" in grade["omissions"]
        else:
            assert grade["rates"]["recall"] == 1
            assert grade["counts"]["usable_references"] == 0
            if "/" in key:
                assert grade["rates"][key.split("/")[1]] is None
            else:
                assert "doc/citations" in grade["omissions"]


@pytest.mark.parametrize("key", ["X.1/dependencies","Y.1/citations","X.1/authority"])
def test_identifiable_action_hold_propagates_symmetrically(src,key):
    pair, units = granular()
    units[key]["final"] = None
    for result in S.paired(src,ref(),pair,units).values():
        assert result["counts"]["references"] == result["counts"]["matched"] == 1
        assert result["excluded_reference_ids"] == ["r1"]
        assert result["counts"]["complete_document_total"] == 0
    pair["Y"]["decisions"][1]["depends_on"] = [1]
    for result in S.paired(src,ref(),pair,units).values():
        assert result["rates"]["recall"] is None
        assert result["excluded_reference_ids"] == ["r1","r2"]


def test_disputed_match_cannot_borrow_facts(src):
    pair, units = granular()
    units["X.1/finance"]["final"]["refs"] = ["r2"]
    with pytest.raises(ValueError,match="another action"):
        S.paired(src,ref(),pair,units)


def test_consensus_day_adapter_and_missing_meeting(src):
    r = reference()
    r["actions"][0]["day"] = None
    audit = dict(units={k:dict(initial=v,independent=deepcopy(v),final=deepcopy(v),result="confirmed")
                        for k,v in A.split(r,"reference").items()})
    assert A.reference_view(audit)["actions"]["r1"]["day"]=="2025-05-05"
    assert audit["units"]["r1"]["final"]["day"] is None
    audit["units"]["r1"]["independent"]["day"]="2025-05-06"
    with pytest.raises(ValueError,match="consensus"):
        A.reference_view(audit)
    held = A.neutral(fake.project(fake.answer()),dict(status="needs_review",meeting=None,records=[],review={},agenda={}))
    assert grade(src,held,good(held))["rates"]["governing_date"]==0
    held["hold"] = False
    with pytest.raises(ValueError,match="missing dates"):
        grade(src,held,good(held))


def test_same_interpretation_in_all_roles():
    for instructions in (A.SOURCE,A.JUDGE,A.DECIDE,
                         scripted.F.RULES + scripted.F.READ, scripted.F.RULES + scripted.F.JUDGE):
        assert contract.ACTIONS in instructions and contract.INTERPRETATION in instructions


def test_both_providers_missing_enrichment_and_partial_judgment(src,tmp_path):
    candidate = scripted.inventory()
    candidate["findings"][3]["ref"]=None
    answers = [candidate,candidate,scripted.judgment(candidate)]
    api = scripted.API(answers)
    codex = scripted.actor(answers)
    def actor(source,rules,packet,schema,log,remaining):
        if schema in (scripted.F.READING,scripted.F.JUDGMENT,scripted.F.FINAL_JUDGMENT):
            return codex(source,rules,packet,schema,log,remaining)
        elif schema == A.REFERENCE:
            reply = reference()
        elif schema == A.JUDGMENTS:
            reply = {k:good(v) for k,v in packet["pair"].items()}
            reply["X"]["document"]["participants"]="unresolved"
        else:
            assert schema == A.PICKS and list(packet["disputes"]) == ["X/participants"]
            reply = dict(resolutions=[dict(id="X/participants",choose="unable_to_judge",**basis())])
        stage = dict(answer=reply, images=[1,2,3])
        return dict(stage, usage=dict(estimated_credits=1,standard_nanousd=200),evidence={})
    with ExitStack() as stack:
        folder=tmp_path/"run"
        dbs=runner.open_ledgers(stack,folder,"hash",True)
        output=runner.execute_case(src,case(src),dbs,api,folder/"api/a",actor)
        assert output["incomplete"]
        for arm, scores in output["scores"].items():
            assert scores["verification"] is None and scores["final"]["counts"]["usable"] == 2
            assert scores["final"]["rates"]["participants"] is None
        report = runner.report(dbs,dict(documents=[case(src)]),[output],["a"],None)
        assert report["scored"] == 0 and report["status"] == "validation_incomplete"
        assert report["unscored"] == ["a"]


def test_bad_participant_proof_isolated_even_after_adjudication(src):
    pair = {k:A.neutral(fake.project(fake.answer())) for k in ("X","Y")}
    class Synthetic:
        def ask(self, source, role, instructions, packet, schema):
            if schema == A.PICKS:
                assert set(packet["disputes"]) == {"X/participants","X/supplement"}
                data = dict(resolutions=[dict(id=k,choose="unable_to_judge",**basis())
                                         for k in packet["disputes"]])
            else:
                data = {k:good(v) for k,v in pair.items()}
                for row in data.values():
                    row["document"]["citations"] = [
                        dict(field="governing_date",claim="מקור ותאריך",valid=[0,1,2],invalid=[]),
                        dict(field="agenda",claim="סדר היום",valid=[3,4],invalid=[])]
                data["X"]["document"]["participant_evidence"]["proof"] = [fake.proof("שם שלא קיים")]
            return dict(answer=data, images=[1,2,3])
    audit = A.assess(Synthetic(),src,"final",dict(pair=pair,reference=ref()))
    for result in S.paired(src,ref(),pair,audit["units"]).values():
        assert result["rates"]["participants"] is None
        assert result["counts"]["usable"] == result["counts"]["references"] == 2
        assert result["counts"]["complete_document_total"] == 0


def test_retired_plan_blocked_before_evidence_access(tmp_path,monkeypatch):
    old = tmp_path/"pilot.json"
    old.write_text('{"version":"previous"}')
    monkeypatch.setattr(plan,"PILOT",old)
    monkeypatch.setattr(plan,"proposal",lambda:pytest.fail("old sample opened"))
    with pytest.raises(ValueError,match="read-only"):
        plan.preview()
