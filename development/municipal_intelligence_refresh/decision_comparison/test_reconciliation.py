"""Scripted independent actors on controlled Hebrew originals. No historical labels."""
from contextlib import closing
from copy import deepcopy

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import drafts, test_pipeline as f
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import (MODEL, EFFORT, Source, assessment as A, contract, digest, direct, encode, fingerprint,
               pipeline, plan, reconciliation as R, responses, runner, scoring, sealed, test_comparison as pair)
from development.municipal_intelligence_refresh.decision_hebrew import test_readings as scripted

WHY = "נבדק הנוסח המלא בעמוד המקורי והקשרו"
VOTE = "כל ההחלטות אושרו פה אחד."
REPORT = "הגזבר הציג את נתוני הגבייה"
OFFER = "והוצע לבחון פריסה חודשית."
LEVY = "המועצה אישרה את שיעור המס."
BUDGET = "אושר תקציב השיפוץ."
GUARANTEE = "הוועדה אישרה ערבות לחברה."
PURCHASE = "הוועדה החליטה לרכוש ציוד לפני התכנון."
LINK = "רכישת הציוד תלויה באישור שיעור המס."
JOINT = "אושרו יחד בהצבעה אחת שתי ההקצבות."
NORTH = "מתנ״ס צפון 800 שקלים"
SOUTH = "מתנ״ס דרום 800 שקלים"


def action(op, *quotes, page=1, **fields):
    row = dict(pair.reference()["actions"][1],subject=op,operative=op,disposition="approved",
               proof=[f.proof(q,page) for q in quotes or (op,)])
    return dict(row,**fields)


def detail(field,value,quote,page=1,component=None,uncertainty=None):
    return dict(field=field,value=value,proof=f.proof(quote,page),component=component,uncertainty=uncertainty)


def vote(key,choice,*proof,**kw):
    if "withhold" in kw:
        kw.setdefault("withhold_details",[])
        kw.setdefault("clause_checks",[])
    return dict(id=key,choose=choice,reason=WHY,proof=list(proof),uncertainty=None,**kw)


def part(relation,members,select,*proof):
    return dict(relation=relation,members=members,select=select,proof=list(proof),
                reason=WHY,uncertainty=None,clause_checks=[],withhold=[],withhold_details=[])


def reference(src,first,second=None,votes=None):
    calls = []
    class Reader:
        def ask(self,source,role,instructions,packet,schema):
            assert role not in calls
            calls.append(role)
            if role=="reference.adjudication":
                assert set(packet)=={"source","disputes"} and schema==R.PICKS
                assert votes is not None,packet["disputes"].keys()
                response=dict(resolutions=votes)
            else:
                assert schema==A.REFERENCE and packet==dict(source=src.overview())
                response=dict(pair.reference(),actions=first if len(calls)==1 or second is None else second)
            # Use the actual private checks, feedback and sealing on each side.
            draft=drafts.Draft(source,schema,packet,role,A.draft_feedback)
            status=draft.check("check_draft",deepcopy(response),set(src.text))
            assert not status.get("invalid") and "receipt" not in status,status
            return draft.finish(f.seal(status),set(src.text))
    audit=A.assess(Reader(),src,"reference",{})
    assert len(calls)==(3 if votes is not None else 2)
    return audit,A.reference_view(audit)


def test_same_paragraph_shared_vote_and_financial_context(src):
    sentence=REPORT+", "+OFFER
    src.text[1]+="\n"+sentence+"\n"+LEVY+" "+BUDGET+"\n"+GUARANTEE+" "+PURCHASE
    src.text[2]+="\n"+VOTE
    rows=[action(REPORT,sentence,disposition="reported"),action(OFFER,sentence,disposition="proposed"),
          action(LEVY,LEVY+" "+BUDGET),action(BUDGET,LEVY+" "+BUDGET),
          action(GUARANTEE,GUARANTEE,PURCHASE),action(PURCHASE,PURCHASE,GUARANTEE)]
    for item in rows[2:]:
        item["proof"].append(f.proof(VOTE,2))
        item["details"].append(detail("voting","פה אחד",VOTE,2))
    choices=[vote(f"r{i}","confirm",f.proof(sentence),clause_checks=[
             dict(operative=op,proof=0,before=before,after=after,reason=WHY)])
             for i,op,before,after in ((1,REPORT,"none","separate_action"),(2,OFFER,"separate_action","none"))]
    audit,view=reference(src,rows,rows[::-1],choices)
    assert len(view["actions"])==6 and not view["excluded"]
    assert all(audit["units"][k]["alignment"]["kind"]=="one" for k in view["actions"])
    assert view["actions"]["r2"]["disposition"]=="proposed"
    assert view["actions"]["r5"]["proof"]==rows[4]["proof"]
    assert view["actions"]["r6"]["operative"]==PURCHASE
    choices[1]["clause_checks"][0]["before"]="uncertain"
    audit,view=reference(src,rows,votes=choices)
    assert set(view["excluded"])=={"r2"} and len(view["actions"])==5


def test_ambiguous_overlap_partition_keeps_unaffected_approval(src):
    wide=LEVY+" "+BUDGET
    src.text[1]+="\n"+wide
    left=[action(LEVY,wide),action(BUDGET,wide,uncertainty="מזהה התקציב סותר")]
    right=[action(LEVY),action(wide,subject="תקציב")]
    valid=part("one",["r1","r3"],"r1",f.proof(wide))
    disputed=part("unresolved",["r2","r4"],None,f.proof(wide))
    parts=[valid,disputed]
    def check():
        return reference(src,left,right,[dict(id="r1",choose="partition",parts=parts)])
    audit,view=check()
    assert set(view["actions"])=={"r1"} and list(view["excluded"])==["r2"]
    assert len(view["excluded"]["r2"])==2 and not audit["units"]["r3"]["final"]
    assert audit["units"]["r3"]["representative"]=="r1"
    disputed.update(relation="one",select="r2")
    # A blocked alternative and a mistaken supporting page affect this decision only.
    for bad in (True,False):
        left[1]["uncertainty"]="סתירה" if bad else None
        if not bad:
            disputed["proof"]=[f.proof(wide,3)]
        audit,view=check()
        assert set(view["actions"])=={"r1"} and list(view["excluded"])==["r2"]
    disputed["members"].append("r3")
    audit,view=check()
    assert not view["actions"] and audit["units"]["r1"]["failure_codes"]==["invalid_partition"]


def test_joint_components_cannot_be_split_or_dropped(src):
    src.text[1]+="\n"+LEVY+"\n"+JOINT
    src.text[3]+="\n"+NORTH+"\n"+SOUTH
    rows=[f.proof(q,3) for q in (NORTH,SOUTH)]
    left=[action(LEVY),action(JOINT,components=rows)]
    right=[action(LEVY),action(NORTH,page=3),action(SOUTH,page=3)]
    def read(parts):
        return reference(src,left,right,[dict(id="r2",choose="partition",parts=parts)])
    joint=part("joint",["r2","r3","r4"],"r2",f.proof(JOINT),*rows)
    audit,ref=read([joint])
    assert len(ref["actions"])==2 and ref["actions"]["r2"]["components"]==rows
    assert audit["units"]["r4"]["result"]=="superseded"
    joint["proof"].pop()
    assert list(read([joint])[1]["actions"])==["r1"]
    split=[part("omission",[k],k,q) for k,q in zip(["r2","r3","r4"],[f.proof(JOINT),*rows])]
    assert list(read(split)[1]["actions"])==["r1"]
    for choices in ([vote("r2","b",*rows)], [vote("r2","unable_to_judge",*rows)]):
        _,view=reference(src,left,right,choices)
        assert list(view["actions"])==["r1"] and list(view["excluded"])==["r2"]


def test_source_confirmed_omission_duplicate_and_uncertain_alternative(src):
    src.text[1]+="\n"+LEVY+"\n"+BUDGET
    left=[action(LEVY),action(LEVY),action(BUDGET)]
    right=[action(LEVY)]
    pick=dict(id="r1",choose="partition",parts=[part("duplicate",["r1","r2","r4"],"r4",f.proof(LEVY))])
    votes=[pick,vote("r3","a",f.proof(BUDGET))]
    audit,ref=reference(src,left,right,votes)
    assert set(ref["actions"])=={"r3","r4"} and not ref["excluded"]
    assert audit["units"]["r1"]["result"]=="superseded"
    left[2]["day"]=None
    _,ref=reference(src,left,right,votes)
    assert list(ref["excluded"])==["r3"] and list(ref["actions"])==["r4"]
    pick["parts"][0]["select"]="r3"
    assert not reference(src,left,right,votes)[1]["actions"]


def test_disputed_fact_repeated_amount_and_dependent_only(src):
    src.text[1]+="\n"+"\n".join([JOINT,NORTH,SOUTH,LEVY,PURCHASE,BUDGET,LINK])
    rows=[action(JOINT,components=[f.proof(NORTH),f.proof(SOUTH)],
             details=[detail("finance","800",NORTH,component="צפון"),
                      detail("finance","800",SOUTH,component="צפון")]),
          action(LEVY,withhold=["conditions"]),
          action(PURCHASE,depends_on=[2],details=[detail("dependencies",LINK,LINK)]),action(BUDGET)]
    audit,ref=reference(src,rows,votes=[vote("r1","a",f.proof(JOINT),f.proof(NORTH),f.proof(SOUTH)),
                                       vote("r2","a",f.proof(LEVY))])
    assert list(ref["excluded"])==["r3"] and audit["units"]["r3"]["failure_codes"]==["unresolved_dependency"]
    assert ref["actions"]["r1"]["details"]==rows[0]["details"][:1]
    assert ref["actions"]["r1"]["withhold"]==["finance"]
    assert ref["actions"]["r2"]["withhold"]==["conditions"]
    assert not ref["actions"]["r4"]["withhold"]


@pytest.mark.parametrize("field",["finance","voting","conditions","disposition","action_date","citations"])
def test_symmetric_reference_field_masks_keep_verified_detail_and_other_action(src,field):
    ref=pair.ref()
    ref["actions"]["r1"]["withhold"]=[field]
    views,units=pair.granular()
    grades=scoring.paired(src,ref,views,units)
    for g in grades.values():
        assert g["counts"]["matched"]==g["counts"]["references"]==2
        assert g["counts"]["usable"]==g["counts"]["usable_references"]==1
        assert g["counts"]["detail_correct"]==1
        assert set(g["omissions"])=={"r1/"+field}
        if field!="citations":
            assert g["counts"][field+"_total"]==1
        else:
            assert "r1/citations" not in g["correct"]+g["incorrect"]


def test_only_real_dependencies_propagate_exclusions(src):
    views,units=pair.granular()
    ref=pair.ref()
    ref["excluded"]={"r3":[]}
    ref["actions"]["r1"]["depends_on"]=["r2"]
    views["X"]["decisions"][0]["depends_on"]=[2]
    result=scoring.paired(src,ref,views,units)
    assert result["X"]["counts"]["usable"]==2 and result["Y"]["counts"]["usable"]==1
    assert "r1/dependencies" in result["Y"]["incorrect"]
    for g in result.values():
        assert g["counts"]["references"]==2 and g["excluded_reference_ids"]==["r3"]
    units["Y.2/authority"]["final"]=None
    for g in scoring.paired(src,ref,views,units).values():
        assert set(g["excluded_reference_ids"])=={"r1","r2","r3"}


def test_individual_amount_exclusion_is_symmetric_and_no_usable_credit(src):
    src.text[1]+="\n"+JOINT+"\n"+NORTH+"\n"+SOUTH
    components=[f.proof(NORTH),f.proof(SOUTH)]
    a=action(JOINT,components=components,details=[detail("finance","800",NORTH,component="צפון"),
                                                  detail("finance","800",SOUTH,component="דרום")])
    b=deepcopy(a)
    b["details"][1]["uncertainty"]="לא ברור אם הסכום סופי"
    pick=vote("r1","a",f.proof(JOINT),*components,withhold=[],withhold_details=[2])
    other=pair.reference()["actions"][1]
    audit,ref=reference(src,[a,other],[b,other],[pick])
    assert len(audit["units"]["r1"]["initial"]["details"])==2
    assert ref["actions"]["r1"]["details"]==a["details"][:1]
    assert ref["actions"]["r1"]["withhold"]==["finance"]
    views,units=pair.granular()
    for view in views.values():
        view["decisions"][0].update(operative=JOINT,subject=JOINT,proof=[f.proof(JOINT),*components])
    for side in views:
        units[side+".1/citations"]["final"]["citations"][0]["valid"]=[0,1,2]
    for result in scoring.paired(src,ref,views,units).values():
        assert result["counts"]["detail_correct"]==result["counts"]["usable_references"]==1
        assert set(result["omissions"])=={"r1/finance"} and "r1/finance" not in result["correct"]
    pick["withhold_details"]=[3]
    assert list(reference(src,[a,other],[b,other],[pick])[1]["actions"])==["r2"]


def test_joint_alternate_and_omitted_conditions_cannot_disappear(src):
    first="בכפוף להסכמה"
    second="בכפוף להיתר"
    src.text[1]+="\n"+"\n".join([JOINT,NORTH,SOUTH,LEVY,PURCHASE,first,second,LINK])
    joint=action(JOINT,components=[f.proof(NORTH),f.proof(SOUTH)])
    one=action(LEVY,details=[detail("conditions",first,first)])
    two=deepcopy(one)
    two["details"].append(detail("conditions",second,second))
    dependent=action(PURCHASE,depends_on=[2],details=[detail("dependencies",LINK,LINK)])
    votes=[vote("r1","b",f.proof(JOINT)),vote("r2","a",f.proof(LEVY))]
    audit,ref=reference(src,[joint,one,dependent],[action(JOINT),two,dependent],votes)
    assert set(ref["excluded"])=={"r1","r3"}
    assert ref["actions"]["r2"]["withhold"]==["conditions"]
    assert audit["units"]["r3"]["failure_codes"]==["unresolved_dependency"]
    votes[0]=vote("r1","a",f.proof(JOINT),*joint["components"])
    votes[1]=vote("r2","b",f.proof(LEVY),f.proof(second))
    _,ref=reference(src,[joint,one,dependent],[action(JOINT),two,dependent],votes)
    assert len(ref["actions"])==3 and len(ref["actions"]["r2"]["details"])==2


def test_secondary_citation_does_not_invalidate_prerequisite_or_earn_credit(src):
    src.text[1]+="\n"+LEVY+"\n"+PURCHASE+"\n"+LINK
    first=action(LEVY)
    first["proof"].append(f.proof(VOTE,2,"visual"))
    second=action(PURCHASE,depends_on=[1],details=[detail("dependencies",LINK,LINK)])
    pick=vote("r1","confirm",f.proof(LEVY),withhold=["citations"])
    audit,ref=reference(src,[first,second],votes=[pick])
    assert not ref["excluded"] and ref["actions"]["r1"]["proof"]==[f.proof(LEVY)]
    assert audit["units"]["r1"]["initial"]["proof"]==first["proof"]
    assert ref["actions"]["r1"]["withhold"]==["citations"]
    pick["withhold"]=[]
    assert not reference(src,[first,second],votes=[pick])[1]["actions"]


def test_repeated_locations_cycles_and_invalid_relationships_remain_held(src):
    cycle="הרכישה מותנית בערבות והערבות מותנית ברכישה."
    src.text[1]+="\n"+"\n".join([LEVY,LEVY,GUARANTEE,PURCHASE,BUDGET,cycle])
    rows=[action(LEVY),action(GUARANTEE,depends_on=[3],details=[detail("dependencies",cycle,cycle)]),
          action(PURCHASE,depends_on=[2],details=[detail("dependencies",cycle,cycle)]),
          action(BUDGET,depends_on=[99])]
    votes=[vote(k,"a",f.proof(q)) for k,q in (("r1",LEVY),("r5",LEVY),("r4",BUDGET))]
    audit,ref=reference(src,rows,votes=votes)
    assert not ref["actions"] and set(ref["excluded"])=={"r1","r2","r3","r4","r5"}
    assert all(audit["units"][k]["failure_codes"]==["unresolved_dependency"] for k in ("r2","r3"))


def test_reference_repair_cannot_change_document_identity(src):
    r=pair.reference()["document"]
    with pytest.raises(ValueError):
        A.resolve_vote(dict(a=r,b=r),vote("doc","repair",*r["proof"],withhold=[]),src)


def test_repair_requires_complementary_supported_claims(src):
    a,b=pair.reference()["actions"][:1],pair.reference()["actions"][:1]
    b[0]["details"]=[detail("conditions","בכפוף להיתר",f.OUTCOME,2)]
    pick=vote("r1","repair",*a[0]["proof"],f.proof(f.TABLE),withhold=[],clause_checks=[])
    audit,ref=reference(src,a,b,[pick])
    assert audit["units"]["r1"]["result"]=="reconstructed" and len(ref["actions"]["r1"]["details"])==2
    pick["proof"].pop()
    assert not reference(src,a,b,[pick])[1]["actions"]
    pick["proof"].append(f.proof(f.TABLE))
    b[0]["authority"]="גוף אחר"
    assert not reference(src,a,b,[pick])[1]["actions"]


@pytest.mark.parametrize("excluded",[True,False])
def test_document_work_only_when_no_action_reference(src,tmp_path,excluded):
    raw=f.answer()
    final=f.result(raw,src)
    raw=f.project(raw)
    _,ref=reference(src,[])
    if excluded:
        ref.update(excluded={"r1":[dict(subject="פנימי")]})
    answer=pair.good(A.neutral(raw))["document"]
    answer["citations"]=[dict(field="issuer",claim="זהות",valid=[0,1,2],invalid=[]),
                         dict(field="agenda",claim="רשימה",valid=[3,4],invalid=[])]
    calls=[]
    class Reader:
        def ask(self,src,role,instructions,packet,schema):
            calls.append(role)
            assert schema==A.DOCUMENTS
            assert all(set(v)=={"document"} for v in packet["pair"].values())
            assert "פנימי" not in encode(packet) and "decisions" not in encode(packet)
            return dict(answer={k:dict(document=deepcopy(answer)) for k in packet["pair"]},images=list(src.text))
    with responses.workspace(tmp_path) as db:
        reader=Reader()
        reader.db=db
        out=runner.evaluate(src,reader,ref,dict(api=(raw,final),direct=(raw,final)))
    assert calls==["initial.initial","initial.independent"]
    assert out["incomplete"] and out["assessments"]["final"]["reused_from"]=="initial"
    for arm,score in out["scores"].items():
        assert score["verification"] is None and out["measurements"][arm]["final"]["actions"]==2
        assert score["final"]["action_assessment"]=="no_eligible_reference"
        assert score["final"]["rates"]["issuer"]==1 and score["final"]["rates"]["precision"] is None
        assert "usable" not in score["final"]["counts"]


def synthetic_reuse(src, tmp_path):
    """Real transports with scripted tool responses. Second evaluation has no candidate actors."""
    root=tmp_path/"prior"
    manifest=dict(spec=dict(mode="hebrew_pair"),version=plan.version(),model=MODEL,effort=EFFORT,
                  tier="Standard",documents=[dict(doc=src.info["document"],source=src.info)])
    binding=fingerprint(manifest)
    expected=dict(source=src.info,version=manifest["version"],engine=pipeline.version(),execution=binding,
                  contract=contract.INTERPRETATION,pages=[digest(src.render(n,[])) for n in src.text])
    from contextlib import ExitStack
    with ExitStack() as stack:
        dbs=runner.open_ledgers(stack,root,binding,True)
        pipeline.save(root,"job",dict(state="incomplete",manifest=manifest,fingerprint=binding))
        candidate=scripted.actor(scripted.scenario(dispute=True))
        api=scripted.API()
        outputs=dict(api=runner.candidate(src,dbs["api"],api,root/"api"/"a"),
                     direct=direct.baseline(src,direct.Sessions(dbs["direct"],10,candidate)))
        first,last=outputs["direct"]
        (root/"a").mkdir()
        pipeline.save(root/"a","direct",dict(initial=first,final=last))
        for stage in ("initial","final"):
            A.blind(dbs["evaluation"],"a",stage,{k:A.neutral(x,y if stage=="final" else None)
                                                  for k,(x,y) in outputs.items()})
    expected["outputs"]=fingerprint(outputs)
    assert sealed.load_pair(src,root,expected)==outputs
    before={p:digest(p.read_bytes()) for p in root.rglob("*") if p.is_file()}
    rejected=[]
    for key in expected:
        with pytest.raises(ValueError):
            sealed.load_pair(src,root,{**expected,key:"changed"})
        rejected.append(key)
    seen=[]
    def evaluator(src,instructions,packet,schema,log,remaining):
        seen.append(schema)
        if schema==A.REFERENCE:
            assert packet==dict(source=src.overview())
            answer=pair.reference()
        else:
            assert schema==A.JUDGMENTS and set(packet)=={"source","pair","reference"}
            assert "decision_request" not in encode(packet) and "adjudication" not in encode(packet)
            answer={k:pair.good(x) for k,x in packet["pair"].items()}
        draft=drafts.Draft(src,schema,packet,"synthetic",A.draft_feedback)
        feedback=draft.check("check_draft",answer,set(src.text))
        return dict(draft.finish(f.seal(feedback),set(src.text)),usage=dict(estimated_credits=1),evidence={})
    with responses.workspace(tmp_path/"new") as db:
        sessions=direct.Sessions(db,plan.CREDIT_STOPS["evaluation"],evaluator)
        audit=A.assess(sessions,src,"reference",{})
        assert seen==[A.REFERENCE]*2
        folder=tmp_path/"new"/"results"
        changed=deepcopy(audit)
        changed["units"]["r1"]["final"]["subject"]="שינוי"
        for value,sha in [(audit,"stale"),(changed,fingerprint(changed))]:
            with pytest.raises(ValueError):
                sealed.evaluate(src,root,expected,value,sha,sessions,folder)
        assert not folder.exists()
        with pytest.raises(ValueError):
            sealed.evaluate(src,root,expected,audit,fingerprint(audit),sessions,root/"other")
        out=sealed.evaluate(src,root,expected,audit,fingerprint(audit),sessions,folder)
        for arm in outputs:
            assert out["scores"][arm]["final"]["counts"]["usable"]==2
        with pytest.raises(ValueError,match="Prior judgments"):
            sealed.evaluate(src,root,expected,audit,fingerprint(audit),sessions,tmp_path/"repeat")
    assert before=={p:digest(p.read_bytes()) for p in root.rglob("*") if p.is_file()}
    assert len(candidate.clients)==3 and seen[2:]==[A.JUDGMENTS]*4
    changed=deepcopy(last)
    changed["issues"]=["שינוי בתיעוד"]
    pipeline.save(root/"a","direct",dict(initial=first,final=changed))
    with pytest.raises(ValueError,match="snapshots"):
        sealed.load_pair(src,root,expected)
    changed["records"][0]["subject"]="נושא שונה"
    pipeline.save(root/"a","direct",dict(initial=first,final=changed))
    with pytest.raises(ValueError,match="projection"):
        sealed.load_pair(src,root,expected)
    return dict(scripted=True,first_reference_calls=2,fresh_blinded_calls=len(seen)-2,
                candidate_calls_during_reassessment=0, prior_unchanged=True,
                incompatible_inputs_rejected=rejected+["reference_digest","modified_reference","prior_judgments",
                    "archive_destination","tampered_candidate","tampered_observations"],
                validated_synthetic_actions={arm:x["final"]["counts"]["usable"] for arm,x in out["scores"].items()})


def test_compatible_reuse_is_fresh_and_explicit(src,tmp_path):
    synthetic_reuse(src,tmp_path)
