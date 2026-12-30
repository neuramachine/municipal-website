"""The qualification operator uses invented records and a fake transport only."""
from copy import deepcopy

import pytest

import agent_desk as desk
import agent_evidence as ev
import desk_scope as scope
import diagnostic_grading as grading
import qualification as q
import qualification_run as op
import render
from store import dump
from test_agent_desk import offline
from test_decision_transfer import Example


def test_seeded_selection_uses_six_distinct_sources_or_none():
    def row(role,n,txt):
        return dict(role=role,pages=n,text_pages=txt,reason="Context only" if role in scope.CONTEXT else None)
    rows=dict(a=row("agenda",1,0),b=row("budget",1,1),c=row("committee_minutes",1,1),
              d=row("procurement_minutes",4,0),e=row("procurement_minutes",2,0),
              f=row("committee_minutes",2,0),g=row("committee_minutes",2,0))
    selection,counts=op.sample(rows)
    assert len(set(selection.values()))==6 and selection["longer_proceeding"]=="d"
    assert selection==op.sample(dict(reversed(list(rows.items()))))[0]
    assert counts["image_only"]==4 and selection["short_proceeding"]=="c"
    for k in ("a","b","d","e"):
        smaller={n:r for n,r in rows.items() if n!=k}
        assert not op.sample(smaller)[0]
    rows["c"].update(reason="Restricted original or alias")
    assert "c" not in op.sample(rows)[0].values()


def test_missing_mix_cannot_create_permit_or_start_work(tmp_path,monkeypatch):
    monkeypatch.setattr(op,"inventory",lambda *_:({},None,{}))
    path=tmp_path/"nonexistent"
    assert op.plan(tmp_path,path)["inputs"] is None
    with pytest.raises(ValueError,match="Insufficient"):
        op.run(tmp_path,path,None)
    assert not path.exists()


def recorded_reference():
    notes=dict(pages=[1],reason="Visible heading and separate motion",uncertainty="")
    return dict(notes,status="decisions",actions=[dict(notes,id="P1A1",subject="Clinic",
        procedure="Deferred",authority="Committee",date="Meeting date 2025-01-01",
        vote=None,finance=None,conditions=None,evidence="Page 1 clinic motion")])


def candidate_case(sha):
    return dict(mode="diagnostic",source=sha,admission_credit=False,export=False,
                research=dict(extract=dict(actions=[dict(at=1,type="deferred")])),
                items={"A":dict(subject="Clinic",outcome="deferred",regions={"internal":"private"})},
                private={"B":dict(subject="Clinic",outcome="deferred")},meeting=None,
                complete=False,checked_input=dict(passages=[dict(at=1,text="Clinic deferred")]))


@pytest.mark.parametrize("bad",["none","missing","duplicate","unresolved","wrong_page","withheld","ambiguous"])
def test_original_review_grades_and_replay_are_isolated(tmp_path,bad):
    f=Example(tmp_path)
    work=tmp_path/"board"
    (work/"research").mkdir(parents=True)
    doc=dict(path=str(f.pdf),sha=f.sha,format="pdf",manifest=None)
    render.render(doc,work)
    case=dict(doc=f.doc,sha256=f.sha,pages=1)
    grant=dict(plan=dict(mode="qualification"),synthetic=True)
    observed=[]
    def send(req,views,check,record):
        stage=req["stage"]
        assert views.validate_draft is None and len(views.files)==1
        assert "draft" not in views.tool["inputSchema"]["properties"]
        check()
        observed.append(deepcopy(req))
        assert "private" not in str(req["input"].get("inventory",{}).get("verified:A",{}))
        record("thread","worker-"+stage)
        if bad=="ambiguous" and stage=="reference_initial":raise TimeoutError()
        record("turn","turn-"+stage)
        notes=dict(pages=[1],reason="Source page one",uncertainty="")
        if "adjudication" in stage:
            assert req["profile"]==ev.HARD
            choices=[dict(id=k,choose="initial",reason="Checked on page 1") for k in req["input"]["disputes"]]
            if bad=="unresolved":choices[0]["choose"]="unable_to_judge"
            if stage=="grade_adjudication":
                assert set(req["input"]["inventory"])=={"private:B"}
            answer=dict(notes,choices=choices)
        elif stage.startswith("reference"):
            assert set(req["input"])=={"municipality"}
            answer=recorded_reference()
            if stage=="reference_independent":answer["actions"][0]["procedure"]="Proposed"
            if bad=="duplicate":answer["actions"]*=2
            if bad=="wrong_page":answer["pages"]=[1,2]
        else:
            assert "disputes" not in req["input"]
            labels=[]
            for key in req["input"]["inventory"]:
                label=dict(notes,id=key,result="whole",matches=["P1A1"])
                if key.startswith("private:"):
                    label.update(supported=stage=="grade_initial")
                if key.startswith("verified:"):
                    label.update(unsupported_relations=0,complete=True,identity=True,no_invention=True,
                                 **{k:None if k in q.OPTIONAL else True for k in q.FIELDS})
                    if bad=="withheld":label["authority"]=False
                labels.append(label)
            if bad=="missing":labels.pop()
            answer=dict(notes,labels=labels)
        return dump(answer),dict(id="turn-"+stage,model=req["profile"]["model"],
            usage=dict(inputTokens=1200,cachedInputTokens=500,outputTokens=80,totalTokens=1280))
    def board(replay=False):
        return op.Board(work,doc,case,grant,lambda:None,simulate=send,replay=replay)
    reviewer=board()
    def reference(r):
        return r.pair("reference",case,"reference-binding",dict(municipality="Example"))
    if bad=="ambiguous":
        with pytest.raises(TimeoutError):reference(reviewer)
        with pytest.raises(ValueError,match="No redispatch"):reference(board())
        assert len(observed)==1
        return
    if bad in ("unresolved","duplicate","wrong_page"):
        with pytest.raises(ValueError):reference(reviewer)
        assert (work/"research"/"reference_initial"/"response.json").is_file()
        return
    ref=reference(reviewer)
    assert observed[0]["input"]==observed[1]["input"] and "P1A1" not in dump(observed[1]["input"])
    audit=op.review_record(ref,"reference-binding",case,"original_only")
    assert audit["P1A1"]["final"]["procedure"]=="Deferred" and audit["P1A1"]["adjudication"]
    truth=dict(status="decisions",items={"P1A1":audit["P1A1"]["final"]})
    prediction=candidate_case(f.sha)
    def grades(r):
        return r.pair("grade",case,scope.fingerprint([case,truth,prediction]),op.grading_packet(truth,prediction))
    if bad=="missing":
        with pytest.raises(ValueError):grades(reviewer)
        return
    responses=grades(reviewer)
    score=grading.score(case,truth,prediction,responses)
    assert score["discovery"]["matched"]==score["private"]["matched"]==["P1A1"]
    assert score["strict"]["precision"]["rate"]==(0 if bad=="withheld" else 1)
    assert len(observed)==6 and observed[3]["input"]==observed[4]["input"]
    original=board(replay=True)
    assert reference(original)==ref and grades(original)==responses and len(observed)==6
    assert all(v["sealed"] for v in op.summarize_usage(work/"research").values())


def test_separate_cached_usage_and_credit_equivalent():
    record=dict(receipt=dict(model=ev.BASE["model"],usage=dict(inputTokens=100000,cachedInputTokens=95000,
                outputTokens=10000,totalTokens=110000,reasoningOutputTokens=234)),started=1,ended=2,views=[])
    use=op.usage(record,ev.BASE)
    assert use["uncached"]==5000 and use["standard_credit_estimate"]==2.9875
    assert use["actual_credits"] is None and use["model_steps"] is None
    del record["receipt"]["usage"]["cachedInputTokens"]
    assert op.usage(record,ev.BASE)["standard_credit_estimate"] is None


def test_incomplete_sample_and_holds_stay_visible():
    truth,scores,states={},{},{}
    for i,n in enumerate([7,1,1,1,0,0]):
        key=str(i)
        truth[key]=dict(status="decisions" if n else "zero",items=dict.fromkeys(range(n)))
        states[key]="admitted" if n else "screened_context"
        scores[key]=dict(strict=dict(matched=list(range(n)),precision=q.rate(n,n),failures={}),checks=op.strict_fields({}),
                         private=dict(matched=[]),discovery=dict(matched=list(range(n))))
    r=op.report(scores,truth,states)
    assert r["accuracy"]=="passed" and not r["production_qualified"] and r["largest"]=="0"
    assert r["without_largest"]["recall"]==q.rate(3,3)
    for k in ("1","2","3"):
        states[k]="held";scores[k]["strict"].update(matched=[],precision=q.rate(0,0))
    r=op.report(scores,truth,states)
    assert r["accuracy"]=="failed" and r["strict"]["recall"]==q.rate(7,10)
    assert r["without_largest"]["precision"]["rate"] is None
    truth["0"]["items"].pop(0)
    assert op.report(scores,truth,states)["accuracy"]=="insufficient"


def test_six_source_operator_with_frozen_synthetic_predictions(tmp_path,monkeypatch):
    """Run the operator state machine. Replace the corpus, owner, register and model at their boundaries."""
    root=tmp_path/"qualification"
    live,rows,counts={}, {}, {}
    for i,(role,n,published) in enumerate([("council_minutes",1,2),("committee_minutes",3,4),
            ("committee_minutes",2,2),("procurement_minutes",2,2),("agenda",1,0),("budget",1,0)]):
        folder=tmp_path/str(i)
        folder.mkdir()
        f=Example(folder,dict(pages=[dict(page=j+1,english=f"Example {i} page {j}") for j in range(n)]))
        reason=None if published else "Context only"
        source=dict(sha256=f.sha,doc=f.doc,pages=n,reason=reason,role=role,contract=scope.research_contract(),
                    municipality=dict(name="Invented",desk="authority-4100",code=4100))
        rows[f.sha]=dict(doc=f.doc,sha256=f.sha,pages=n,text_pages=n if i!=2 else 0,
                         role=role,binding=scope.fingerprint(source),reason=reason)
        live[f.sha]=dict(source=source,path=str(f.pdf),binding=scope.fingerprint(source))
        counts[f.sha]=published
    selection,_=op.sample(rows)
    monkeypatch.setattr(op,"inventory",lambda edition:(dict(edition=str(edition)),selection,rows))
    monkeypatch.setattr(scope,"observe",lambda p,code,doc,k,**kw:live[k])
    monkeypatch.setattr(scope,"inputs",lambda edition:dict(corpus=str(tmp_path/"archive"/"test.sqlite3")))
    owner=object()
    approved=op.plan(tmp_path,root)
    def consent(permit,plan):
        if permit is not owner or plan!=approved:
            raise ValueError("No consent")
        return "test"
    monkeypatch.setattr(desk,"approval",consent)
    calls=[]
    def send(req,views,check,record):
        key=views.sha
        stage=req["stage"]
        assert views.validate_draft is None and "selection" not in dump(req["input"])
        check()
        calls.append((key,stage))
        assert calls.count(calls[-1])==1
        identity=key+"-"+stage
        record("thread","actor-"+identity)
        record("turn","turn-"+identity)
        info=dict(pages=list(range(1,rows[key]["pages"]+1)),reason="All physical pages",uncertainty="")
        if stage.startswith("reference"):
            assert req["input"]=={"municipality":"Invented"}
            act=recorded_reference()["actions"][0]
            entries=[dict(act,id=f"P1A{n+1}",subject=f"Item {n}") for n in range(counts[key])]
            answer=dict(info,status="decisions" if entries else "zero",actions=entries)
        else:
            assert (root/"predictions.json").exists() and (root/"references.json").exists()
            assert stage.startswith("grade") and "actor-" not in dump(req["input"])
            labels=[dict(info,id=uid,matches=[uid.split(":")[1]],result="whole",
                         unsupported_relations=0,identity=True,complete=True,no_invention=True,
                         **{k:None if k in q.OPTIONAL else True for k in q.FIELDS})
                    for uid in req["input"]["inventory"]]
            answer=dict(info,labels=labels)
        count=dict(inputTokens=100,cachedInputTokens=20,outputTokens=30,reasoningOutputTokens=10,totalTokens=130)
        event=dict(last=count,total=count,turn="turn-"+identity,elapsed_ms=10)
        return dump(answer),dict(id="turn-"+identity,model=req["profile"]["model"],provider="openai",
                                 usage=count,**ev.steps([event],count))
    monkeypatch.setattr(ev,"invoke",send)
    def capture(inputs,runs,edition):
        assert len(calls)>=12 and (root/"references.json").exists()
        assert sum(work is None for work in runs.values())==2
        return {key:dict(receipt="test",status="admitted" if n else "screened_context",
                         items={f"P1A{j+1}":dict(title=f"Item {j}") for j in range(n)})
                for key,n in counts.items()}
    monkeypatch.setattr(q,"capture",capture)
    monkeypatch.setattr(op,"candidate",lambda case,pred,work:dict(candidate_case(case["sha256"]),
                    items=pred["items"],private={},research={},complete=True))
    with pytest.raises(ValueError,match="No consent"):
        op.run(tmp_path,root,None)
    assert not root.exists() and not calls
    summary=op.run(tmp_path,root,owner)
    assert summary["status"]=="references_sealed" and summary["eligible_decisions"]==10 and len(calls)==12
    assert op.run(tmp_path,root,owner)==summary and len(calls)==12
    with pytest.raises(ValueError,match="No consent"):
        op.run(tmp_path,root,None,grade=True)
    results=op.run(tmp_path,root,owner,grade=True)
    assert results["strict"]["fields_on_whole"]["finance"]==q.rate(0,0)
    assert results["strict"]["fields_on_whole"]["authority"]==q.rate(10,10)
    assert results["accuracy"]=="passed" and not results["qualified_for_expansion"]
    assert results["usage"]["totals"]["reference"]["model_steps"]==12
    assert results["usage"]["totals"]["grading"]["reported"]==1560
    assert results["usage"]["totals"]["research"]["assignments"]==0
    assert op.run(tmp_path,root,owner,grade=True)==results and len(calls)==24
    for name in ("references.json","predictions.json"):
        path=root/name
        saved=path.read_bytes()
        path.write_text("{}")
        with pytest.raises(ValueError,match="Changed evidence"):
            op.run(tmp_path,root,owner,grade=True)
        path.write_bytes(saved)
    live[next(iter(live))]["binding"]="changed"
    with pytest.raises(ValueError,match="Source or access changed"):
        op.run(tmp_path,root,owner,grade=True)
    assert len(calls)==24

