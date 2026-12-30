"""Offline fixtures only. No saved votes are replaced and no provider is used."""
import base64
from contextlib import closing
from copy import deepcopy
import json

import pytest

from . import Source, contract, direct, encode, history, responses, review, runner
from . import assessment as A, test_comparison as pair
from development.municipal_intelligence_refresh.decision_hebrew import test_legacy as legacy
from development.municipal_intelligence_refresh.decision_hebrew import test_pipeline as fake
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src

BOX = [30, 40, 800, 420]


def crop(call="crop"):
    return dict(fake.tool(count=1, box=BOX), call_id=call)


def test_crop_first_same_images_per_role_and_replay(src, tmp_path):
    args = json.loads(crop()["arguments"])
    api = fake.Script([crop(),crop("again"),dict(fake.tool(),call_id="all"),fake.message(fake.answer())]*2, lose=2)
    with responses.workspace(tmp_path) as db:
        ledger = runner.MeasuredLedger(db,api,responses.USD,responses.USD)
        def investigate(role):
            return legacy.investigate(src,role,ledger)
        with pytest.raises(TimeoutError):
            investigate("initial")
        with pytest.raises(ValueError,match="Uncertain"):
            investigate("initial")
        assert not db.execute("SELECT 1 FROM events WHERE kind='viewer'").fetchone()
        rid = responses.spending(db)["unknown"][0]["rid"]
        responses.reconcile(db,api,rid,"resp_2")
        for role in ("initial","independent"):
            result = investigate(role)
            assert result["images"] == [1,2,3] and investigate(role) == result
            assert [t["images"] for turn in result["trace"] for t in turn["tools"]] == [2,1,3,0]
        assert len(api.creates) == len(api.counts) == 10
        assert [r["images"] for r in runner.api_details(db)] == [0,2,1,3,0]*2
        assert not responses.spending(db)["unknown"]
        for start in (0,5):
            delivered = set()
            for n, boxes in [(1, [[],BOX]), (2, [BOX])]:
                request = api.creates[start+n]
                assert request["input"] == api.counts[start+n]["input"]
                payload = request["input"][0]["output"]
                items, trace = direct.viewer(src,args,delivered)
                assert [json.loads(p["text"])["box"] for p in payload[::2]] == boxes
                assert trace["images"] == len(boxes)
                assert trace["pages"] == ([1] if n == 1 else [])
                delivered.update(trace["pages"])
                for p, q, box in zip(payload[1::2],items[1::2],boxes,strict=True):
                    assert p["image_url"] == q["imageUrl"]
                    assert base64.b64decode(q["imageUrl"].split(",")[1]) == src.render(1,box)


def test_crop_unavailable_and_spending_limit(src,tmp_path,monkeypatch):
    actual = src.render
    monkeypatch.setattr(src,"render",lambda page,box: actual(page,box) if box else b"")
    items, trace = direct.viewer(src,json.loads(crop()["arguments"]))
    assert not trace["images"] and not trace["pages"]
    with pytest.raises(ValueError,match="coverage"):
        A.validation.units(fake.answer(),src,set(trace["pages"]))
    monkeypatch.setattr(src,"render",actual)
    api = fake.Script([crop()])
    with responses.workspace(tmp_path) as db:
        ledger = runner.MeasuredLedger(db,api,responses.USD,responses.reserve(1000,32768))
        with pytest.raises(ValueError,match="budget"):
            legacy.investigate(src,"initial",ledger)
        assert len(api.creates)==1 and len(api.counts)==2
        assert not responses.spending(db)["unknown"]
        assert not db.execute("SELECT 1 FROM events WHERE kind='viewer'").fetchone()


def test_direct_role_local_coverage(src):
    def run():
        class Incomplete(pair.Client):
            count = 0
            def call(self, name, args):
                reply = super().call(name, args)
                if name == "turn/start" and "feedback" in json.loads(args["input"][0]["text"]):
                    self.count += 1
                    turn = reply["turn"]["id"] = "retry" + str(self.count)
                    for method, data in [("item/completed", dict(item=dict(type="agentMessage", text=encode(fake.seal({}))))),
                                         ("turn/completed", dict(turn=dict(id=turn, status="completed")))]:
                        self.pending.append(dict(method=method, params=dict(threadId="t", turnId=turn, **data)))
                return reply
        client = Incomplete()
        def msg(i,method,**kwargs):
            return dict(id=i,method=method,params=dict(threadId="t",turnId="u",**kwargs))
        counter = pair.counters(100,10,20)
        client.pending = [msg(i,"item/tool/call",tool="inspect_original",arguments=json.loads(crop()["arguments"]))
                          for i in (1,2)] + [
            msg(3,"thread/tokenUsage/updated",tokenUsage=dict(total=counter,last=counter)),
            msg("draft","item/tool/call",tool="check_draft",arguments=fake.answer()),
            msg(5,"turn/completed",turn=dict(id="u",status="completed"))]
        events=[]
        with pytest.raises(ValueError,match="coverage"):
            direct.interact(client,"/tmp",src,"",{},contract.READING,lambda k,v:events.append((k,v)),10)
        return [v for k,v in events if k=="tool"]
    for _ in range(2):
        calls = run()
        assert [t["images"] for t in calls]==[2,1,0]
        assert json.loads(calls[-1]["feedback"])["missing_full_pages"]==[2,3]


def visual(text,page=1):
    return fake.proof(text,page,"visual")


@pytest.mark.parametrize("changed", [
    "אושרו 2,000 ש״ח לדנה בכפוף להיתר",
    "אושרו 1,000 ש״ח לדינה בכפוף להיתר",
    "אושרו 1,000 ש״ח מדנה בכפוף להיתר",
    "לא אושרו 1,000 ש״ח לדנה בכפוף להיתר",
    "אושרו 1,000 ש״ח לדנה ללא היתר",
    "אושרו 1,000 ש״ח לדנה בכפוף להיתר ובתנאי נוסף",
    "אושרו 1,000 ש״ח לדנה", "הישיבה נפתחה"])
def test_complete_visual_only(changed):
    v = visual("אושרו 1,000 ש״ח לדנה בכפוף להיתר")
    assert review.corroborated(v,[visual('סדר היום. אושרו  1,000 ש"ח לדנה בכפוף להיתר. דיון נוסף')])
    for wrong in [visual(changed),visual(v["quote"],2)]:
        assert not review.corroborated(v,[wrong])
    assert not review.corroborated(visual("100"),[visual("1,100")])
    assert not review.corroborated(visual("דנה"),[visual("עדנה")])


def test_claim_scoping_and_visual_adjudication(src):
    views = {k:A.neutral(fake.project(fake.answer())) for k in ("X","Y")}
    proof = visual("התקציב מותנה באישור",2)
    class Actor:
        def ask(self,source,role,instructions,packet,schema):
            if schema==A.PICKS:
                pending = packet["disputes"]
                assert set(pending) == {"X.1/conditions","X.1/detail/1","X.1/finance"}
                assert set(pending["X.1/conditions"]) == {"shared"}
                assert pending["X.1/conditions"]["shared"]["proof"] == [proof]
                assert "הנוכחים" not in encode(pending)
                answer = dict(resolutions=[
                    dict(fake.pick("X.1/conditions","confirm"),proof=[visual("דיון. התקציב מותנה באישור. סיום",2)]),
                    dict(fake.pick("X.1/detail/1","confirm"),proof=[visual("הנוכחים")]),
                    dict(fake.pick("X.1/finance"),proof=[fake.proof(fake.HEADER)])])
            else:
                answer = {k:pair.good(v) for k,v in views.items()}
                row = answer["X"]["decisions"][0]
                row["proof"] += [proof, visual("הנוכחים"), visual("שיוך לבית הספר")]
                row["support"].update(conditions=[1],finance=[99])
                row["details"][0]["support"] = [3]
            return dict(answer=answer,images=[1,2,3])
    audit = A.assess(Actor(),src,"initial",dict(reference=pair.ref(),pair=views))
    units = audit["units"]
    assert units["X.1/conditions"]["final"]["grade"]=="correct"
    assert units["X.1/conditions"]["dispute"]=="visual_check"
    assert "visual_unconfirmed" in units["X.1/detail/1"]["failure_codes"]
    assert "invalid_evidence" in units["X.1/finance"]["failure_codes"]
    assert units["X.1/finance"]["final"] is None
    assert all(units[k]["initial"] and units[k]["independent"] for k in units)


def test_uncertainty_and_grade_only_agreement_blocked():
    a = dict(pair.basis(), grade="correct")
    assert not A.equivalent(a, dict(a,proof=[fake.proof(fake.OTHER,3)]))
    assert not A.equivalent(a, dict(a,grade="wrong"))
    b = dict(a,grade="unresolved",uncertainty="זהות לא ברורה")
    assert not A.equivalent(b,b)
    assert set(A.adjudication_failures(b,a))=={"reader_uncertainty","unresolved_grade"}
    assert A.adjudication_failures(a,dict(a,proof=[fake.proof(fake.TABLE)]))==["claim_unconfirmed"]
    assert not A.equivalent(dict(a,proof=[]),dict(a,proof=[]))


def test_context_links_across_stages_and_blinding(src,tmp_path):
    a = fake.answer()
    context = dict(deepcopy(a["items"][0]),type="context")
    a["items"].insert(0, context)
    a["items"][2]["depends_on"] = [2]
    final = fake.result(a,src)
    assert len(final["records"])==2
    final["agenda"] = dict(reversed(list(final["agenda"].items())))
    with responses.workspace(tmp_path) as db:
        for stage, output in [("initial",None), ("final",final)]:
            view = A.neutral(fake.project(a),output)
            blind = A.blind(db,"a",stage,dict(api=view,direct=deepcopy(view)))
            for v in blind.values():
                first,second = v["decisions"]
                assert first["item_index"]==2 and second["item_index"]==3
                assert second["depends_on"]==[1] and second["links_resolved"]
                assert v["document"]["agenda"][second["positions"][0]-1]["subject"]==second["subject"]
                assert "items:" not in encode(v)
    assert a["items"][2]["depends_on"] == final["records"][1]["depends_on"] == [2]


def test_held_missing_and_cyclic_links(src):
    a = fake.answer()
    a["items"][0]["depends_on"]=[2]
    a["items"][1]["depends_on"]=[1]
    view = A.neutral(fake.project(a))
    assert [v["depends_on"] for v in view["decisions"]]==[[2],[1]]
    assert not any(v["links_resolved"] for v in view["decisions"])
    assert pair.grade(src,view,pair.good(view))["counts"]["usable"]==0
    a["items"][0]["uncertainty"]="אין הכרעה"
    a["items"][1].update(positions=[2,5],depends_on=[1,8])
    only, = A.neutral(fake.project(a))["decisions"]
    assert only["unresolved_dependencies"]==[1,8] and only["depends_on"]==[]
    assert only["unresolved_positions"]==[5] and not only["links_resolved"]
    final = fake.result(fake.answer(),src)
    final["agenda"]["agenda:2"] = None
    final["records"].pop(0)
    final["records"][0]["depends_on"] = [1]
    only, = A.neutral(a,final)["decisions"]
    assert only["unresolved_positions"] == [2] and only["unresolved_dependencies"] == [1]
    assert not only["links_resolved"]


def test_same_dates_on_initial_final_and_reference(src):
    a = fake.answer()
    anchor = dict(role="signature",printed="9 במאי 2025",value="2025-05-09",proof=fake.proof(fake.SIGN,3))
    a["items"][1].update(date_role="signature",action_date=anchor)
    final = fake.result(a,src)
    r = pair.reference()
    r["actions"][1].update(day=anchor["value"],date_role="signature",action_date=anchor)
    for unit in A.split(r,"reference").values():
        A.validate_vote(unit,src,set(src.text))
    refs = A.reference_view(dict(units={k:dict(initial=v,independent=v,final=v,result="confirmed")
                                      for k,v in A.split(r,"reference").items()}))
    for output in (None,final):
        view = A.neutral(fake.project(a),output)
        assert view["document"]["governing_date"]=="2025-05-05"
        for i, row in enumerate(view["decisions"],1):
            for k in ("day","day_source","action_date","date_role"):
                assert row[k] == refs["actions"][f"r{i}"][k]
        assert pair.grade(src,view,pair.good(view),refs)["rates"]["action_date"]==1
        view["decisions"][0]["date_evidence"]=anchor
        assert pair.grade(src,view,pair.good(view),refs)["rates"]["action_date"]==.5
    with pytest.raises(ValueError):
        A.validate_vote(dict(r["actions"][0],action_date=anchor),src,set(src.text))
    with pytest.raises(ValueError):
        A.validate_vote(dict(r["actions"][1],day="2025-05-10"),src,set(src.text))
    a["meeting"]["dates"].pop()
    assert A.neutral(fake.project(a))["decisions"][0]["day"] is None


@pytest.mark.parametrize("doc", ["doc-6f99dd46a1be18aef24a","doc-6d5fbc454472f643790e"])
def test_pinned_attempts_keep_identity_and_edges(doc):
    if not (history.ARCHIVE / (doc+".json")).exists():
        pytest.skip("Sealed prior attempts unavailable")
    with closing(Source(doc)) as source:
        saved,_ = history.saved(source)
        for final in (None,saved["final"]):
            view = A.neutral(saved["initial"],final)
            projected = {v["index"]:v["item_index"] for v in view["decisions"]}
            for row in view["decisions"]:
                original = (saved["initial"]["items"][row["item_index"]-1] if final is None else
                            next(r for r in final["records"] if r["id"]==doc+"/items:"+str(row["item_index"])))
                assert row["positions"] == original["positions"]
                assert sorted([projected[k] for k in row["depends_on"]] + row["unresolved_dependencies"]) == sorted(original["depends_on"])


def test_grouped_vote_then_separate_instruction_and_request(src):
    a = fake.answer()
    group, task = a["items"]
    group["date_role"] = "meeting"
    task.update(positions=[1],depends_on=[1],subject=group["subject"],
                proof=[fake.proof(fake.OTHER,3),group["proof"][-1]])
    request = "המועצה ביקשה מהוועדה לדווח בתוך חמישה ימים מקבלת ההיתר"
    src.text[3] += "\n"+request
    follow = dict(deepcopy(task),type="recommended",summary=request,
                  facts=[fake.fact("condition","בתוך חמישה ימים מקבלת ההיתר",0)])
    follow["proof"][0] = fake.proof(request,3)
    a["agenda"].pop()
    a["items"].append(follow)
    final = fake.result(a,src)
    assert final["status"] == "complete"
    assert [r["type"] for r in final["records"]] == ["approved","referred","recommended"]
    assert sum(f["kind"]=="component" for f in final["records"][0]["facts"]) == 2
    assert all(r["action_date"] is None for r in final["records"])
    assert final["records"][2]["facts"][0]["kind"] == "condition"


def test_declared_visual_stays_visual_and_accepted_citation_needs_verification(src):
    views = {k:A.neutral(fake.project(fake.answer())) for k in ("X","Y")}
    proof = visual(fake.HEADER)
    A.validation.cite(proof,src,{1})
    assert proof["source"] == "visual"
    views["X"]["document"]["proof"][0] = proof
    units = A.judgment_units({k:pair.good(v) for k,v in views.items()},views)
    assert not A.equivalent(units["X"],units["X"])
    assert not A.equivalent(units["X"],units["Y"])
    assert A.equivalent(units["X/issuer"],units["Y/issuer"])


def test_same_turn_crop_once_and_missing_full_page_does_not_pass(src,tmp_path):
    class Batch(fake.Script):
        def call(self,path,key,body=None):
            status,trace,raw = super().call(path,key,body)
            if not path and len(self.creates)==1:
                first = json.loads(raw)
                first["output"].append(crop("second"))
                raw = encode(first).encode()
            return status,trace,raw
    api = Batch([crop(),fake.message(fake.answer())])
    with responses.workspace(tmp_path) as db:
        ledger = runner.MeasuredLedger(db,api,responses.USD,responses.USD)
        with pytest.raises(ValueError,match="coverage"):
            legacy.investigate(src,"initial",ledger)
        assert [len(t["output"])//2 for t in api.creates[1]["input"]]==[2,1]
        assert runner.api_details(db)[1]["images"]==3
        assert json.loads(api.creates[2]["input"][0]["output"])["missing_full_pages"]==[2,3]


def test_reference_date_role_and_future_condition(src):
    row = pair.reference()["actions"][0]
    row.update(date_role="separate_action",day="2025-05-09",
               action_date=dict(role="signature",printed="9 במאי 2025",value="2025-05-09",
                                proof=fake.proof(fake.SIGN,3)))
    with pytest.raises(ValueError):
        A.validate_vote(row,src,set(src.text))
    row["action_date"]["role"]="separate_action"
    A.validate_vote(row,src,set(src.text))
    row.update(action_date=None)
    with pytest.raises(ValueError):
        A.validate_vote(row,src,set(src.text))
