"""Synthetic source judgments exercising the active request and ledger boundaries offline."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import json
import re

import pytest

from . import contract, evidence, findings as F, pipeline, responses, test_pipeline as old
from .test_pipeline import catalogue, src, usage
from development.municipal_intelligence_refresh.decision_comparison import direct


def row(kind, key, site, **fields):
    return dict(kind=kind, id=key, refs=[site], reason="לפי המקור", uncertainty=None, **fields)


def amount(number="1200", at="t1:5", **fields):
    return dict(number=number, at=at, basis=at, form="digits", owner="בית ספר צפון", stage="אישור",
                currency="ש״ח", scale="1", vat="כולל מע״מ", period="לשנה") | fields


def action(key="d1", at="t2:2", **kw):
    return row("decision", key, at, type="approved", scope="single", ref="01", title="רכש שנתי", summary=old.OUTCOME,
               authority="מועצת העיר", agenda=["g1"], depends_on=[], date=None, money="inapplicable",
               vote="absent", limits="absent", details=[]) | kw


def reply(findings=None, **fields):
    key = "findings" if findings is not None else "rulings"
    extra = dict(questions=[]) if findings is not None else dict(
        coverage=dict(status="complete",reason="נבדק כל המקור וכל ההכרעות תועדו.",refs=["t1:1"]))
    return dict(inspect=[], withdraw=[], **extra, **{key:findings or []}) | fields


def inventory():
    return reply([
        row("meeting","m","t1:1", document="original", matches_target=True, issuer="עיריית דוגמה",
            authority="מועצת העיר", meeting_type="ישיבה", number="07",
            dates=[dict(role="document",value="2025-05-12",at="t1:2"),
                   dict(role="meeting",value="2025-05-05",at="t1:1")]),
        row("agenda","g1","t1:3", ref="01", subject="רכש שנתי", outcome="action"),
        row("agenda","g2","t1:4", ref="01", subject="דיון בתכנית", outcome="action"),
        action(scope="group",money=dict(amounts=[amount()], calculations=[]),
               vote=dict(at="t2:3", outcome="התקבל ברוב", yes=4, no=1, abstain=0, total=5, unanimous=False),
               limits=[dict(kind="condition", value="נדרש היתר", refs=["t2:2"])],
               details=[dict(kind="component",role="בקשה",value="001",at="t1:5"),
                        dict(kind="component",role="בקשה",value="002",at="t2:1")]),
        action("d2","t3:1", type="referred", title="דיון בתכנית", summary=old.OTHER, agenda=["g2"])
    ])


def judgment(reading, side="A"):
    # No inference. These scripted checks are separately mutated in the negative controls.
    return reply(rulings=[dict(members=["A."+r["id"],"B."+r["id"]],keep=side+"."+r["id"],scope_note=None,
                 reason="בדיקה נפרדת מול המקור", refs=r["refs"],
                 material=F.material(r) if r["kind"] == "decision" else None) for r in reading["findings"]])


def scenario(dispute=False):
    a, b = inventory(), inventory()
    a["findings"][3]["reason"] = "קריאה סודית"
    if dispute:
        a["findings"][3]["type"] = "proposed"
    judge = judgment(b)
    if dispute:
        judge["rulings"][3]["keep"] = "B.d1"
    return [a,b,judge]


def wire(answer):
    if "findings" not in answer:
        return answer
    reply = dict(answer)
    rows = reply.pop("findings")
    return dict(reply, meetings=[v for v in rows if v["kind"]=="meeting"],
                participants=[v for v in rows if v["kind"]=="participant"],
                agenda=[v for v in rows if v["kind"]=="agenda"],
                decisions=[v for v in rows if v["kind"]=="decision"])


class API:
    def __init__(self, outputs=None, lose=None):
        self.outputs = iter(outputs or scenario())
        self.lose = lose
        self.counts, self.creates, self.remote = [], [], {}

    def call(self, path, key, body=None):
        if path == "/input_tokens":
            assert "tools" not in body and "max_output_tokens" not in body
            self.counts.append(body)
            return 200, "offline", b'{"input_tokens":1000}'
        if path:
            return 200, "offline", evidence.encode(self.remote[path[1:]]).encode()
        assert key == body["metadata"]["decision_request"]
        assert body["store"] is False and body["background"] is False
        assert body["model"] == "gpt-6.2-sol" and body["service_tier"] == "default"
        assert body["reasoning"] == {"effort":"low"} and body["text"]["format"]["strict"]
        assert all(k not in body for k in ("previous_response_id","tools","tool_choice"))
        assert all(s not in body["instructions"] for s in ("check_draft","revise_draft","submit=current"))
        self.creates.append(body)
        i = len(self.creates)
        output = wire(next(self.outputs))
        result = dict(id=f"resp_{i}", status="completed", usage=usage(), store=False,
                      output=[dict(type="message",content=[dict(type="output_text",text=evidence.encode(output))])],
                      **{k:body[k] for k in ("background","service_tier","model","reasoning","metadata")})
        self.remote[result["id"]] = result
        if i == self.lose:
            raise TimeoutError()
        return 200, "offline", evidence.encode(result).encode()


def run(src, tmp, api):
    with responses.workspace(tmp) as db:
        return pipeline.run_document(src, responses.Ledger(db,api,responses.USD,5*responses.USD),tmp/"a")


def packet(body):
    messages = [m for m in body["input"] if m.get("role") == "user"]
    assert len(messages) == 2
    return {k:v for m in messages for k,v in json.loads(m["content"][0]["text"]).items()}


class Client:
    def __init__(self, seq, answer):
        self.seq, self.answer, self.pending = str(seq), answer, []

    def call(self, method, args):
        if method == "model/list":
            return dict(data=[dict(model="gpt-6.2-sol",supportedReasoningEfforts=[dict(reasoningEffort="low")])])
        if method == "thread/start":
            assert args["ephemeral"] and not args["dynamicTools"] and args["sandbox"]=="read-only"
            assert not args["allowProviderModelFallback"] and args["serviceTier"]=="default"
            self.start = args
            self.instructions = args["developerInstructions"]
            return dict(thread=dict(id=self.seq),model="gpt-6.2-sol",modelProvider="openai")
        assert method == "turn/start" and args["threadId"] == self.seq and args["effort"]=="low"
        self.turn = args
        def emit(method, **data):
            self.pending.append(dict(method=method,params=dict(threadId=self.seq,turnId="u",**data)))
        count = dict(inputTokens=1000, cachedInputTokens=30, outputTokens=500,
                     reasoningOutputTokens=10, totalTokens=1500)
        emit("thread/tokenUsage/updated",tokenUsage=dict(total=count,last=count))
        emit("item/completed",item=dict(type="agentMessage",text=evidence.encode(self.answer)))
        emit("turn/completed",turn=dict(id="u", status="completed"))
        return dict(turn=dict(id="u"))


def actor(outputs=None):
    replies, clients = iter(outputs or scenario()), []
    def ask(source, *args):
        client = Client(len(clients)+1, wire(next(replies)))
        clients.append(client)
        return direct.interact(client,"/tmp",source,*args)
    ask.clients = clients
    return ask


def test_same_three_requests_both_transports(src, tmp_path):
    api, codex = API(), actor()
    result = run(src, tmp_path/"api", api)
    assert result["status"] == "complete" and len(result["records"]) == 2, result["issues"]
    assert result["records"][0]["day"] == "2025-05-05"
    for _ in range(2):
        with responses.workspace(tmp_path/"direct") as db:
            initial, final = direct.baseline(src, direct.Sessions(db, 5, codex), tmp_path)
            assert final["records"] == result["records"] and len(initial["items"]) == 2
            assert not responses.spending(db)["receipted_nanousd"]
            assert all(r["estimated_credits"] > 0 and not r["tool_calls"] for r in direct.rows(db))
    assert len(codex.clients) == len(api.creates) == 3
    for i, (client, body) in enumerate(zip(codex.clients, api.creates)):
        assert client.instructions == body["input"][0]["content"][0]["text"] + body["instructions"]
        assert contract.ACTIONS in client.instructions
        assert client.turn["outputSchema"] == (F.JUDGMENT if i==2 else F.READING)
        assert client.turn["outputSchema"] == (body["input"][2] if i==2 else body)["text"]["format"]["schema"]
        assert client.turn["input"] == [dict(type="image",url=v["image_url"],detail="high")
                    if v["type"]=="input_image" else dict(type="text",text=v["text"])
                    for m in body["input"] if m.get("role")=="user" for v in m["content"]]
        assert ("proposals" in packet(body)) == (i==2)
        assert "SECRET" not in evidence.encode(body)
    assert api.creates[0]["input"] == api.creates[1]["input"]
    assert "קריאה סודית" not in evidence.encode(api.creates[1])
    assert "קריאה סודית" in evidence.encode(api.creates[2])


def test_stateless_cache_boundaries_and_effective_schema(src, tmp_path):
    api = API()
    run(src, tmp_path, api)
    a, b, judge = api.creates
    assert a["input"][:2] == b["input"][:2] == judge["input"][:2]
    assert a["text"] == b["text"] == judge["text"]
    assert len({r["metadata"]["decision_request"] for r in api.creates}) == 3
    for i, (count, sent) in enumerate(zip(api.counts, api.creates, strict=True)):
        assert count == {k:sent[k] for k in ("model","instructions","input","text","reasoning")}
        assert sent["prompt_cache_options"] == dict(mode="explicit", ttl="30m")
        header, source, *tail = sent["input"]
        assert header["role"] == "developer" and header["content"][0]["text"] == F.RULES
        assert header["content"][0]["prompt_cache_breakpoint"] == {"mode":"explicit"}
        assert set(json.loads(source["content"][0]["text"])) == {"source"}
        marks = [source["content"][j-1]["text"] for j,c in enumerate(source["content"])
                 if c.get("prompt_cache_breakpoint")=={"mode":"explicit"}]
        assert marks == ["p1.image","p3.image"]
        assert "prompt_cache_breakpoint" not in evidence.encode(tail)
        assert "קריאה סודית" not in evidence.encode((header,source))
        assert sent["instructions"] == (F.JUDGE if i==2 else F.READ)
        if i==2:
            assert tail[0] == dict(type="configuration_update",
                text=dict(format=dict(type="json_schema",name="municipal_judgment",strict=True,schema=F.JUDGMENT)))
        else:
            assert len(tail)==1 and set(packet(sent)) == {"source","assigned"}


def test_private_history_and_crops_never_enter_cache(src):
    ev = evidence.Evidence(src,[2],["p2.region5"])
    data = dict(source={"sha256":"first"}, assigned=[2], continuity={"previous":"פרטי"},
                focus={"questions":["להשלים"],"problems":{"1":"סודי"}})
    original = deepcopy(ev.content)
    a = F.request("initial", data, ev)
    b = F.request("adjudication", dict(data,proposals={"A.1":"טענה"},reader_questions=["שאלה"]), ev)
    for body in (a,b):
        page = body["input"][1]["content"]
        assert page[-3]["prompt_cache_breakpoint"] == {"mode":"explicit"}
        assert page[-2]["text"] == "p2.region5"
        assert all("prompt_cache_breakpoint" not in c for c in page[-2:])
        assert sum("prompt_cache_breakpoint" in c for c in page) == 1
        assert not any(k in evidence.encode(body["input"][:2]) for k in ("סודי","להשלים","A.1"))
        assert packet(body)["focus"] == data["focus"] and packet(body)["continuity"] == data["continuity"]
    assert ev.content == original and a["input"][:2] == b["input"][:2]
    other = F.request("initial",dict(data,source={"sha256":"other"}),ev)
    assert a["input"][1] != other["input"][1]
    with pytest.raises(ValueError,match="isolation"):
        F.request("independent",dict(data,proposals={}),ev)


def test_cache_miss_and_hit_still_execute_all_three_checks(src, tmp_path):
    class Metered(API):
        def call(self, path, key, body=None):
            code, trace, raw = super().call(path, key, body)
            if path:
                return code, trace, raw
            response = json.loads(raw)
            response["usage"] = self.charge
            return code, trace, evidence.encode(response).encode()
    outcomes = []
    for label,cached,writes in [("cold",0,800),("warm",800,0)]:
        api = Metered()
        api.charge = usage(cached=cached, write30=writes, write12=0)
        result = run(src,tmp_path/label,api)
        assert len(api.creates)==len(api.counts)==3
        with responses.workspace(tmp_path/label) as db:
            paid = responses.spending(db)
            assert not paid["unknown"] and not paid["reserved_nanousd"]
            assert paid["receipted_nanousd"] == 3*responses.receipt(api.charge)["cost"]
        outcomes.append((result["records"], paid["receipted_nanousd"]))
    assert outcomes[0][0]==outcomes[1][0] and outcomes[0][1]>outcomes[1][1]


@pytest.mark.parametrize("scope,components", [("group",False),("single",True)])
def test_verified_scope_is_independent_of_detail_format(src, tmp_path, scope, components):
    a, b, j = scenario()
    for reading in (a, b):
        claim = reading["findings"][3]
        if not components:
            claim["details"] = []
        claim["scope"] = "single" if scope == "group" else "group"
    b["findings"][3]["scope"] = scope
    j["rulings"][3]["keep"] = "B.d1"
    result = run(src, tmp_path, API([a,b,j]))
    assert result["status"] == "complete"
    assert result["review"]["items:1"]["final"]["scope"] == result["records"][0]["scope"] == scope
    assert result["review"]["items:1"]["initial"]["value"]["scope"] != scope


@pytest.mark.parametrize("side", ["A", "B"])
def test_source_reviewer_can_retain_a_decision_found_by_only_one_reader(src, tmp_path, side):
    a, b = inventory(), inventory()
    complete, other = (a, b) if side == "A" else (b, a)
    other["findings"].pop()  # One reading overlooked the referral.
    other["findings"][2].update(subject="תכנית", outcome="no_decision")
    # The two topics share the same printed number. The reviewer can still
    # identify the second by its evidence, regardless of local ID or order.
    agenda = complete["findings"][2]
    agenda["id"] = "plan"
    complete["findings"][-1].update(id="transfer", agenda=["plan"])
    judge = judgment(complete, side)
    topic = judge["rulings"][2]
    topic.update(members=["A.plan","B.g2"] if side == "A" else ["A.g2","B.plan"],
                 reason="בעמוד השלישי מתועדת העברה לוועדה", refs=["t1:4","t3:1"])
    judge["rulings"][-1].update(members=[side+".transfer"], reason="הדיון הועבר לוועדה לפי שורת ההכרעה")
    other["findings"][1:3] = reversed(other["findings"][1:3])
    api = API([a,b,judge])
    result = run(src, tmp_path/"api", api)
    assert api.creates[0]["input"] == api.creates[1]["input"] and len(api.creates) == 3
    assert result["status"] == "complete" and not result["blocked"]
    purchase, referral = result["records"]
    assert referral["type"] == "referred" and referral["summary"] == old.OTHER
    assert referral["positions"] != purchase["positions"]
    assert result["agenda"]["agenda:"+str(referral["positions"][0])]["subject"] == agenda["subject"]
    with responses.workspace(tmp_path/"direct") as db:
        _, saved = direct.baseline(src, direct.Sessions(db, 5, actor([a,b,judge])), tmp_path)
        assert saved["records"] == result["records"] and not saved["blocked"]


@pytest.mark.parametrize("kind", ["reported", "discussed", "proposed", "approved", "referred", "recommended"])
def test_reviewed_non_dispositions_are_compatible_with_an_unresolved_agenda_item(src, tmp_path, kind):
    # Assembly mechanics only. The fixture's provider supplies the same source
    # links and an explicit ruling for each type, without any keyword rules.
    reading = inventory()
    reading["findings"][2]["outcome"] = "no_decision"
    reading["findings"][-1]["type"] = kind
    # A reader may decline to revise an ambiguity. The final check must still hold it.
    stable = kind in {"reported", "discussed", "proposed"}
    attempts = [reading] if stable else [reading, reply([])]
    api = API([*attempts, *attempts, judgment(reading)])
    result = run(src, tmp_path, api)
    assert result["records"][0]["type"] == "approved"
    if stable:
        assert result["status"] == "complete" and result["records"][1]["type"] == kind
        assert not result["blocked"] and not result["no_decision"]
    else:
        assert set(packet(api.creates[1])["focus"]["problems"]) == {"d2","g2"}
        assert len(result["records"]) == 1 and result["status"] == "partial"
        assert result["blocked"]["items:2"] == "Conflicting agenda coverage"


@pytest.mark.parametrize("repair", [False, True])
def test_source_reviewed_request_without_a_resolution(src, tmp_path, repair):
    reading = inventory()
    reading["findings"][2]["outcome"] = "no_decision"
    request = reading["findings"][-1]
    request.update(type="recommended", vote="inapplicable", authority="רכזת התכנית",
                   summary="רכזת התכנית ביקשה להפיץ את התכנית לעיון. לא התקבלה החלטה.")
    first = deepcopy(reading)
    if repair:
        first["findings"][-1]["vote"] = "absent"
    replies = [first] + ([reply([request])] if repair else []) + [reading, judgment(reading)]
    api = API(replies)
    result = run(src, tmp_path/"api", api)
    assert result["status"] == "complete" and not result["blocked"]
    assert [r["type"] for r in result["records"]] == ["approved", "recommended"]
    assert result["records"][1]["summary"] == request["summary"]
    assert result["agenda"]["agenda:2"]["outcome"] == "no_decision"
    assert result["review"]["items:2"]["adjudication"]["material"]["vote"] == "inapplicable"
    assert len(api.creates) == (4 if repair else 3)
    if repair:
        focus = packet(api.creates[1])["focus"]
        assert {r["id"] for r in focus["findings"]} == {"g2", "d2"}
        assert "no_decision" in focus["problems"]["d2"]
        assert "focus" not in packet(api.creates[2])
    with responses.workspace(tmp_path/"direct") as db:
        _, other = direct.baseline(src, direct.Sessions(db, 5, actor(replies)), tmp_path)
        assert other["records"] == result["records"] and not other["blocked"]


def test_voted_recommendation_requires_compatible_agenda_and_can_fix_the_agenda(src, tmp_path):
    reading = inventory()
    reading["findings"][1]["outcome"] = "no_decision"
    reading["findings"][3]["type"] = "recommended"
    held = run(src, tmp_path/"held", API([reading, reply([]), reading, reply([]), judgment(reading)]))
    assert held["blocked"] == {"items:1":"Conflicting agenda coverage"}
    assert [r["type"] for r in held["records"]] == ["referred"]
    corrected = deepcopy(reading)
    topic = corrected["findings"][1]
    topic["outcome"] = "action"
    ok = run(src, tmp_path/"corrected", API([reading, reply([topic]), corrected, judgment(corrected)]))
    assert ok["status"] == "complete" and ok["records"][0]["type"] == "recommended"
    assert ok["review"]["items:1"]["adjudication"]["material"]["vote"]["yes"] == 4


def test_reviewer_cannot_substitute_a_different_vote_status(src, tmp_path):
    reading = inventory()
    reading["findings"][2]["outcome"] = "no_decision"
    reading["findings"][-1].update(type="recommended", vote="inapplicable")
    judge = judgment(reading)
    judge["rulings"][-1]["material"]["vote"] = "absent"
    result = run(src, tmp_path, API([reading, reading, judge, reply(rulings=[judge["rulings"][-1]])]))
    assert "items:2" in result["blocked"] and [r["type"] for r in result["records"]] == ["approved"]
    assert any("vote" in issue for issue in result["issues"])


@pytest.mark.parametrize("kind", ["approved", "referred", "rejected", "accepted"])
def test_vote_inapplicable_does_not_override_an_unresolved_formal_action(src, tmp_path, kind):
    reading = inventory()
    reading["findings"][2]["outcome"] = "no_decision"
    reading["findings"][-1].update(type=kind, vote="inapplicable")
    result = run(src, tmp_path, API([reading, reply([]), reading, reply([]), judgment(reading)]))
    assert result["blocked"] == {"items:2":"Conflicting agenda coverage"}
    assert [r["type"] for r in result["records"]] == ["approved"]


def test_request_needs_source_adjudication_even_when_both_readers_agree(src, tmp_path):
    reading = inventory()
    reading["findings"][2]["outcome"] = "no_decision"
    reading["findings"][-1].update(type="recommended", vote="inapplicable")
    judge = judgment(reading)
    judge["rulings"][-1].update(keep="unsupported", material=None,
                                reason="המקור כולל רק כותרת ללא בקשה מתועדת")
    result = run(src, tmp_path, API([reading, reading, judge]))
    assert [r["type"] for r in result["records"]] == ["approved"]
    assert result["review"]["items:2"]["unsupported"]


def extra_topic():
    a, b = inventory(), inventory()
    for reading in (a, b):
        reading["findings"][-1].update(type="recommended", vote="inapplicable", agenda=["g1"])
    a["findings"].pop(2)
    a["findings"][-1]["depends_on"] = ["d1"]
    b["findings"][2]["outcome"] = "no_decision"
    b["findings"][-1]["agenda"] = ["g2","g1"]
    j = judgment(b, "B")
    j["rulings"][2].update(members=["B.g2"], keep="unsupported",
                           reason="הבקשה תועדה במסגרת הנושא הקיים ולא כנושא נפרד.")
    return a,b,j


@pytest.mark.parametrize("side", ["A", "B"])
def test_reviewer_can_discard_extra_heading_without_discarding_the_action(src, tmp_path, side):
    replies = extra_topic()
    if side == "A":
        a,b,j = replies
        a["findings"][-1]["depends_on"] = []
        b["findings"][-1]["depends_on"] = ["d1"]
        j["rulings"][-1].update(keep="A.d2", material=F.material(a["findings"][-1]))
    api = API(replies)
    out = run(src, tmp_path/"api", api)
    assert out["status"] == "complete" and len(api.creates) == 3
    assert not out["no_decision"] and not out["blocked"] and list(out["agenda"]) == ["agenda:1"]
    assert out["records"][1]["positions"] == [1] and out["records"][1]["depends_on"] == []
    assert out["review"]["agenda:2"]["unsupported"]
    saved = out["review"]["items:2"]
    assert saved["removed_agenda"] == ["agenda:2"]
    assert saved["result"] == ("corrected" if side == "B" else "confirmed")
    assert saved["independent"]["value"]["positions"] == [2,1]
    assert saved["initial" if side == "B" else "independent"]["value"]["depends_on"] == [1]
    with responses.workspace(tmp_path/"direct") as db:
        _, other = direct.baseline(src, direct.Sessions(db, 5, actor(replies)), tmp_path)
        assert other["records"] == out["records"] and not other["blocked"]


@pytest.mark.parametrize("problem", ["only_link", "unresolved", "wrong_page", "dependency"])
def test_discarding_a_heading_cannot_repair_missing_evidence_or_action_links(src, tmp_path, problem):
    a,b,j = extra_topic()
    ruling = j["rulings"][2]
    followup = []
    if problem == "only_link":
        b["findings"][-1]["agenda"] = ["g2"]
    elif problem == "unresolved":
        ruling["keep"] = "unresolved"
    elif problem == "wrong_page":
        ruling["refs"] = ["t3:1"]
        followup = [reply(rulings=[ruling])]
    else:
        b["findings"][-1]["depends_on"] = ["d1"]
        j["rulings"][-1]["material"]["depends_on"] = ["d1"]
        j["rulings"][3].update(keep="unsupported", material=None)
    out = run(src, tmp_path, API([a,b,j,*followup]))
    assert "items:2" in out["blocked"]
    if problem == "dependency":
        assert not out["records"] and "items:1" in out["blocked"]
    else:
        assert [r["type"] for r in out["records"]] == ["approved"]
        assert "agenda:2" in out["blocked"]


def test_targeted_correction_and_late_warning(src,tmp_path):
    a,b,j = scenario()
    a["findings"][3]["refs"] = ["t2:99"]
    a["inspect"] = ["p2.region5"]
    a["questions"] = ["האם נדרש היתר?"]
    new = reply([b["findings"][3]], withdraw=["d2"])
    api = API([a,new,b,j,reply(rulings=[dict(j["rulings"][-1],keep="unresolved",material=None)])])
    result = run(src,tmp_path,api)
    focus = packet(api.creates[1])["focus"]
    assert [r["id"] for r in focus["findings"]] == ["d1"]
    assert "p2.region5" in [v.get("text") for v in F.user_content(api.creates[1])]
    assert result["status"] == "partial" and [r["subject"] for r in result["records"]] == ["רכש שנתי"]
    assert not packet(api.creates[2]).get("focus") and len(api.creates) == 5


def test_agenda_alone_prompts_both_providers_to_complete_inventory(src,tmp_path):
    a,b,j = scenario()
    answers = [reply(a["findings"][1:3]),reply([a["findings"][0],*a["findings"][3:]]),b,j]
    api = API(answers)
    out = run(src,tmp_path/"api",api)
    assert out["status"]=="complete" and len(out["records"])==2
    query = packet(api.creates[1])
    assert len(query["focus"]["missing"])==2 and query["focus"]["agenda"]==a["findings"][1:3]
    assert not packet(api.creates[2]).get("focus")
    schema = api.creates[0]["text"]["format"]["schema"]
    assert "findings" not in schema["properties"]
    assert set(F.GROUPS) <= set(schema["required"])
    codex = actor(answers)
    with responses.workspace(tmp_path/"codex") as db:
        _, direct_out = direct.baseline(src, direct.Sessions(db, 5, codex), tmp_path)
    assert direct_out["records"] == out["records"]
    assert codex.clients[1].turn["outputSchema"] == schema


def test_unreported_vote_tally_repaired_as_a_field_without_losing_outcome(src,tmp_path):
    a,b,_ = scenario()
    vote = dict(at="t2:2",outcome="התקבל פה אחד",yes=None,no=None,abstain=None,total=None,unanimous=True)
    b["findings"][3]["vote"] = vote
    a["findings"][3]["vote"] = dict(vote,no=0)
    api = API([a,reply([b["findings"][3]]),b,judgment(b)])
    out = run(src,tmp_path,api)
    problem = packet(api.creates[1])["focus"]["problems"]["d1"]
    assert "vote.no=0" in problem and "t2:2" in problem and "null" in problem
    assert out["status"]=="complete" and not out["issues"]
    tally, = [f for f in out["records"][0]["facts"] if f["kind"]=="vote"]
    assert tally["unanimous"] and tally["no"] is None


@pytest.mark.parametrize("bad", ["money","vote","limits","amount","owner","sign","invented","authority","name","address"])
def test_negative_controls_keep_unrelated_result(src,tmp_path,bad):
    a,b,j = scenario()
    check = j["rulings"][3]
    if bad in ("money","vote","limits"):
        a["findings"][3][bad] = "absent"
    elif bad in ("amount","owner","sign"):
        value = check["material"]["amounts"][0]
        value.update({"amount":dict(number="1201"), "owner":dict(basis="t2:1"), "sign":dict(number="-1200")}[bad])
    elif bad == "address":
        check["refs"] = ["t2:99"]
    else:
        # A location cannot disprove an invented name or action. The independent
        # substantive ruling must reject even an identical response by both readers.
        if bad=="name":
            for reading in (a,b):
                reading["findings"].append(row("participant","p","t1:1",name="פלוני",role="מנהל",attendance="נוכח"))
            j["rulings"].append(dict(members=["A.p","B.p"],keep="unsupported",refs=["t1:1"],scope_note=None,
                                     reason="השם אינו מופיע במקור",material=None))
        else:
            for reading in (a,b):
                reading["findings"][3]["authority" if bad=="authority" else "summary"] = "ועדה שלא פעלה"
            check.update(keep="unsupported",material=None)
    api = API([a,b,j,reply(rulings=[check])])
    out = run(src,tmp_path,api)
    assert out["status"]=="partial" and out["records"][-1]["subject"]=="דיון בתכנית"
    assert len(out["records"]) == (2 if bad=="name" else 1)
    assert not out["human_review"]


def test_batches_link_across_boundaries_and_reconcile(src,tmp_path,monkeypatch):
    monkeypatch.setattr(evidence,"MAX_PAGES",2)
    a,b,j = scenario()
    chunks = [reply(r["findings"][:4]) for r in (a,b)]
    second = reply([dict(b["findings"][-1],depends_on=["d1"])])
    j["rulings"][-1]["material"]["depends_on"] = ["d1"]
    api = API([chunks[0],second,chunks[1],second,reply(rulings=j["rulings"][:-1]),reply(rulings=j["rulings"][-1:])])
    out = run(src,tmp_path,api)
    assert out["status"] == "complete" and out["records"][1]["depends_on"] == [1]
    assert [packet(body)["assigned"] for body in api.creates] == [[1,2],[3]]*3
    assert packet(api.creates[1])["continuity"]["d1"] == "רכש שנתי"
    assert not packet(api.creates[2]).get("continuity")


def test_interrupted_codex_and_credit_stop(src,tmp_path):
    replies = actor()
    def call(source,*args):
        if replies.clients:
            raise TimeoutError
        return replies(source,*args)
    with responses.workspace(tmp_path/"db") as db:
        with pytest.raises(ValueError,match="credit stop"):
            direct.baseline(src,direct.Sessions(db,0,call),tmp_path)
        with pytest.raises(TimeoutError):
            direct.baseline(src,direct.Sessions(db,4,call),tmp_path)
    saved = json.loads((tmp_path/"direct.json").read_text())
    assert saved["final"]["status"]=="validation_incomplete" and not saved["final"]["records"]
    assert saved["final"]["stages"]["initial"]["complete"]
    with responses.workspace(tmp_path/"db") as db, pytest.raises(ValueError,match="No repeat"):
        direct.baseline(src,direct.Sessions(db,4,call),tmp_path)
    assert len(replies.clients)==1


LAKHISH = "doc-04d222f9502339e26019"
RAMAT_GAN = "doc-008a444d4bbf02fb8379"


def lakhish_subset():
    """Scripted transport cases using previously reviewed sites. Deliberately incomplete inventory."""
    def cash(n, at, owner, stage, basis=None, currency="₪"):
        return amount(str(n),at,basis=basis or at,owner=owner,stage=stage,period=None,vat=None,currency=currency)

    def decision(key, title, ref, vote, amounts=None, calculations=None, **changes):
        return action(key,ref, title=title, summary=title, authority="מליאה", ref=None, agenda=[],
                      vote=dict(at=vote, outcome="מאושר פה אחד", yes=None, no=None, abstain=None, total=None,
                                unanimous=True) if vote else "absent",
                      money=dict(amounts=amounts,calculations=calculations or []) if amounts else "inapplicable") | changes

    rows = [row("meeting","m","t1:23-26", document="original", matches_target=True,
                issuer="המועצה האזורית לכיש",authority="מליאה", meeting_type="מליאה",number="555-15/15",
                dates=[dict(role="meeting",value="2019-12-11",at="t1:26")])]
    for project, town, start, a, b in [("857","עוצם",26,600000,200000),("757","זוהר",33,133050,666950)]:
        end = 32 if start==26 else 40
        owner = 'תב״ר '+project+' · '+town
        basis = f"t3:{start}-{start+1}"
        rows.append(decision(project, "אישור "+owner, f"t3:{start}-{end}", f"t3:{end}", [
            cash(800000,f"t3:{start+2}",owner,"סכום חדש",basis),
            cash(a,f"t3:{end-3}",owner,"מימון מהסדר הימורים וספורט",basis),
            cash(b,f"t3:{end-2}",owner,"מימון מקל״פ",basis)],
            [dict(add=[2,3],subtract=[],equals=1)]))
    rows.append(decision("report","אישור דוח הביקורת","t4:38-49","t4:49"))
    rows.append(decision("follow","בקשת הוועדה לתיקון הליקויים","t4:38-47",None,
                         type="recommended",authority="ועדת הביקורת"))
    rows.append(decision("budget","תיקון התקציב","t6:31-75","t6:75", [
        cash(n,"t6:"+str(line),"תקציב המועצה",stage,currency=None)
        for line,n,stage in [(31,8605849,"הפרש הוצאות"),(34,101090195,"סך הוצאות"),
                             (66,-8605849,"הפרש הכנסות"),(73,-101090195,"סך הכנסות")]]))
    amounts, equations = [], []
    for i, (line, values) in enumerate([(41,[97000,36000,61000]), (42,[4405,2400,2005]),
                                         (45,[106000,62000,44000]), (46,[108651,50000,58651])]):
        amounts.extend(cash(v,f"t7:{line}",f"שורה {i+1}",stage,"t7:38-40")
                       for stage,v in zip(("חוב","מחיקה","פשרה"),values))
        equations.append(dict(add=[3*i+1],subtract=[3*i+2],equals=3*i+3))
    amounts.extend([cash(316056,"t7:49","ארבע פשרות","סך חוב"),cash(150400,"t7:50","ארבע פשרות","סך מחיקה")])
    equations.extend([dict(add=[1,4,7,10],subtract=[],equals=13),dict(add=[2,5,8,11],subtract=[],equals=14)])
    rows.append(decision("settle","אישור ארבע פשרות","t7:37-51","t7:51",amounts,equations))
    a = reply(rows, questions=["דוגמת בדיקה חלקית בלבד"])
    b = deepcopy(a)
    b["findings"][0].update(authority="ישיבת מליאה", refs=["t1:23","t1:25-26"])
    j = judgment(a)
    j["coverage"] = dict(status="incomplete", reason="תועדו רק חלק מההחלטות במקור.", refs=["p1.image","p7.image"])
    return [a, b, j]


@pytest.mark.skipif(not evidence.CORPUS.is_file(),reason="Original archive unavailable")
def test_real_originals_offline(tmp_path):
    import base64
    with closing(evidence.Source(LAKHISH)) as original:
        api = API(lakhish_subset())
        result = run(original,tmp_path,api)
        assert len(api.creates)==3 and result["status"]=="partial"
        assert len(result["records"])==6 and not result["blocked"]
        assert result["review"]["meeting"]["independent"]["value"]["authority"] == "ישיבת מליאה"
        for call in api.creates:
            data = packet(call)
            assert data["source"]["sha256"] == original.info["sha256"]
            assert data["source"]["municipality"] == "Lakhish" and "source" not in data["source"]
            assert data["assigned"] == list(range(1,8))
            text, *content = call["input"][1]["content"]
            for p in range(1,8):
                lines, view, image = content[(p-1)*3:p*3]
                assert view["text"] == f"p{p}.image"
                assert base64.b64decode(image["image_url"].split(",",1)[1]) == original.render(p,[])
                assert lines["text"] == "".join(f"t{p}:{i} {line}" for i,line in
                        enumerate(original.text[p].splitlines(keepends=True),1))
        a,b,report,follow,budget,settlement = result["records"]
        assert a["facts"][0]["number"] == b["facts"][0]["number"] == "800000"
        assert a["facts"][0]["owner"] != b["facts"][0]["owner"]
        assert report["type"] == "approved" and follow["type"]=="recommended"
        assert [f["number"] for f in budget["facts"][:-1]] == ["8605849","101090195","-8605849","-101090195"]
        assert len(settlement["facts"])==15 and len(settlement["calculations"])==6
        for f in settlement["facts"][:-1]:
            assert f["kind"] == "amount"
        loc = result["review"]["items:1"]["locations"]["t3:26-32"]
        assert original.text[3][loc["start"]:loc["end"]] == loc["quote"]
        assert "857" in loc["quote"] and "757" not in loc["quote"]
        ev = evidence.Evidence(original,[3,6,7])
        for n,addr in [("800001","t3:28"),("101090195","t6:73"),("-101090195","t6:34"),("8605849","t6:66")]:
            with pytest.raises(ValueError, match="signed amount"):
                F.project(action(at=addr,money=dict(amounts=[amount(n,addr)],calculations=[])),ev)
        bad = lakhish_subset()[0]["findings"][-1]
        bad["money"]["calculations"][0]["subtract"] = [5]
        with pytest.raises(ValueError, match="reconcile"):
            F.project(bad,ev)
        for ref in ("p3.region5","p1.image","t3:34-33","t3:0","t3:700","not-a-source"):
            with pytest.raises(ValueError):
                ev.resolve(ref)
    with closing(evidence.Source(RAMAT_GAN)) as original:
        ev = evidence.Evidence(original,[1,2])
        assert ev.source.info["municipality"] == "Ramat Gan"
        before, increase = [ev.resolve(f"t1:{line}") for line in (16,19)]
        assert before["end"] < increase["start"] and "2,000,000" in before["quote"] and "2,000,000" in increase["quote"]
        assert "5195" in ev.resolve("t1:15")["quote"]


def test_repeat_on_same_line_requires_source_judgment_and_cannot_be_reused(tmp_path):
    texts = [old.HEADER, "עלות 3,250, הסכום 3,250 שקלים\nסך קודם 3,250\nאושר\n3,250 וכן 3,250 × 100"]
    with closing(evidence.Source("b",*old.synthetic_catalogue(tmp_path,texts))) as doc:
        ev = evidence.Evidence(doc,[1,2])
        f = amount("3250","t2:1")
        a = action(at="t2:3",money=dict(amounts=[f], calculations=[]))
        value, sites = F.project(a,ev)
        assert len(value["facts"]) == 1 and value["facts"][0]["printed"] is None
        pick = judgment(reply([a]))["rulings"][0]
        sides = dict.fromkeys(pick["members"],dict(error=None,sites=sites,raw=a,section="items"))
        with pytest.raises(ValueError,match="visual"):
            F.verify(pick,sides,ev)
        pick["refs"].append("p2.image")
        assert F.verify(pick,sides,ev)
        pick["material"]["amounts"][0]["number"] = "3251"
        with pytest.raises(ValueError,match="material"):
            F.verify(pick,sides,ev)
        a["money"]["amounts"].append(amount("3250.00","t2:1-1"))
        with pytest.raises(ValueError,match="Duplicated"):
            F.project(a,ev)
        for at,err in [("t2:1-2","signed amount"), ("t2:4","Multiplier")]:
            a["money"]["amounts"] = [amount("3250",at)]
            with pytest.raises(ValueError,match=err):
                F.project(a,ev)


def test_repeated_amount_reviewer_can_confirm_after_focused_feedback(tmp_path):
    texts = [old.TEXTS[0] + " (סך הכל 1,200 ש״ח)", *old.TEXTS[1:]]
    with closing(evidence.Source("a",*old.synthetic_catalogue(tmp_path,texts))) as doc:
        a,b,j = scenario()
        verified = dict(j["rulings"][3], refs=["t2:2","p1.image"])
        api = API([a,b,j,reply(rulings=[verified])])
        result = run(doc,tmp_path/"api",api)
        assert result["status"] == "complete" and len(result["records"]) == 2
        assert [f["number"] for f in result["records"][0]["facts"] if f["kind"]=="amount"] == ["1200"]
        for body in api.creates[2:]:
            task = packet(body)
            for key in ("A.d1","B.d1"):
                assert task["proposals"][key]["verify_images"] == ["p1.image"]
            assert body["input"][:2] == api.creates[0]["input"][:2]
        assert set(task["proposals"]) == {"A.d1","B.d1"}
        assert "visual" in task["focus"]["problems"]["A.d1"]
        with responses.workspace(tmp_path/"direct") as db:
            client = actor([a,b,j,reply(rulings=[verified])])
            _,final = direct.baseline(doc,direct.Sessions(db,5,client),tmp_path)
            assert final["records"] == result["records"] and len(client.clients) == 4


def test_written_amount_multiplier_and_visual_confirmation(tmp_path):
    texts = [old.HEADER, "תקציב של אלפיים שקלים\nתקציב 2 × 1,000\nהתקציב אושר"]
    with closing(evidence.Source("b",*old.synthetic_catalogue(tmp_path,texts))) as doc:
        ev = evidence.Evidence(doc,[1,2])
        for f in [amount("2000","t2:1",form="words"), amount("2","t2:2",scale="1000")]:
            a = action(at="t2:3",money=dict(amounts=[f],calculations=[]))
            projected, sites = F.project(a,ev)
            assert int(f["number"])*int(f["scale"])==2000
            checked = judgment(reply([a]))["rulings"][0]
            checked["material"]["amounts"][0]["scale"] = "3"
            with pytest.raises(ValueError,match="material"):
                F.verify(checked,dict.fromkeys(checked["members"],dict(error=None,sites=sites,raw=a,section="items")),ev)
        f["scale"]="1"
        with pytest.raises(ValueError,match="Multiplier"):
            F.project(a,ev)
        a.update(refs=["p2.image"],money=dict(amounts=[amount("2000","p2.image",form="visual")],calculations=[]))
        value, sites = F.project(a,ev)
        assert value["proof"][0] == dict(page=2,quote="",source="visual")
        pick = judgment(reply([a]))["rulings"][0]
        sides = dict.fromkeys(pick["members"],dict(error=None,sites=sites,raw=a,section="items"))
        assert F.verify(pick,sides,ev)
        with pytest.raises(ValueError,match="visual"):
            F.verify(dict(pick,refs=["t2:1"]),sides,ev)


def test_secondary_date_gap_and_missing_adjudication_are_local(src,tmp_path):
    a,b,j = scenario()
    for reading in (a,b):
        reading["findings"][0]["dates"][0]["at"] = "t1:99"
    j["rulings"].pop(3)
    api = API([a,b,j,reply(rulings=[])])
    result = run(src,tmp_path,api)
    assert result["status"] == "partial"
    assert [r["subject"] for r in result["records"]] == ["דיון בתכנית"]
    assert result["records"][0]["day"] == "2025-05-05"
    assert any("t1:99" in issue for issue in result["issues"])
    assert len(api.creates) == 4
    assert set(packet(api.creates[3])["proposals"]) == {"A.d1","B.d1"}


def test_cycle_and_duplicate_rows_never_admitted(src,tmp_path):
    a,b,j = scenario()
    for reading in (a,b):
        reading["findings"][3].update(depends_on=["d2"])
        reading["findings"][4].update(depends_on=["d1"])
    result = run(src,tmp_path/"cycle",API([a,b,judgment(a)]))
    assert not result["records"] and {"items:1","items:2"} <= result["blocked"].keys()
    a,b,j = scenario()
    for reading in (a,b):
        reading["findings"].append(dict(reading["findings"][3],id="duplicate"))
    result = run(src,tmp_path/"duplicate",API([a,b,judgment(a)]))
    assert result["status"]=="partial" and [r["subject"] for r in result["records"]] == ["דיון בתכנית"]


def test_overlapping_addresses_cannot_double_count_a_single_token(src):
    row = inventory()["findings"][3]
    row["money"]["amounts"].append(amount("1200.00","t1:4-5",basis="t1:3"))
    with pytest.raises(ValueError, match="Duplicated monetary occurrence"):
        F.project(row,evidence.Evidence(src,[1,2]))


def test_enlargement_revisits_only_uncertain_finding(src,tmp_path):
    a,b,j = scenario()
    a["findings"][3].update(uncertainty="האם נדרש היתר?")
    a.update(inspect=["p2.region5"],questions=["האם נדרש היתר?"])
    api = API([a,reply([b["findings"][3]]),b,j])
    result = run(src,tmp_path,api)
    assert len(result["records"]) == 2 and result["status"] == "complete"
    assert packet(api.creates[1])["focus"]["findings"] == [a["findings"][3]]
    assert packet(api.creates[3])["proposals"]["A.d1"]["previous"] == a["findings"][3]
    assert "previous" not in packet(api.creates[3])["proposals"]["B.d1"]


def test_interrupted_count_never_repeated(src,tmp_path):
    class Interrupted(API):
        def call(self,path,key,body=None):
            assert path=="/input_tokens"
            self.counts.append(body)
            raise TimeoutError
    api = Interrupted()
    with pytest.raises(TimeoutError):
        run(src,tmp_path,api)
    with pytest.raises(ValueError,match="Uncertain token count"):
        run(src,tmp_path,api)
    assert len(api.counts)==1 and not api.creates


def test_both_contracts_require_typed_money_addresses():
    for schema in (F.AMOUNT, F.MATERIAL["properties"]["amounts"]["anyOf"][1]["items"]):
        for field in ("number","scale"):
            pattern = schema["properties"][field]["pattern"]
            assert all(re.fullmatch(pattern, s) for s in ("7.25","1000","1","-15"))
            assert not any(re.fullmatch(pattern, s) for s in ("אלפים","3 מיליון","1,000","1e6",""))
        for field in ("at", "basis"):
            pattern = schema["properties"][field]["pattern"]
            assert all(re.fullmatch(pattern, s) for s in ("t2:7", "t2:7-9", "p4.image", "p4.region3"))
            assert not any(re.fullmatch(pattern, s) for s in ("תקציב", "8", "t1:0", "p2.region10"))


def test_external_prerequisite_is_not_a_link_and_wrong_target_is_held(src,tmp_path):
    a,b,_ = scenario()
    for reading in (a,b):
        reading["findings"][3]["limits"][0]["kind"] = "dependency"
        reading["findings"][4]["depends_on"] = ["d1"]
    j = judgment(a)
    material = j["rulings"][3]["material"]
    assert material["has_limits"] and material["depends_on"] == []
    j["rulings"][4]["material"]["depends_on"] = ["d2"]
    api = API([a,b,j,reply(rulings=j["rulings"][4:])])
    out = run(src,tmp_path,api)
    assert "depends_on" in packet(api.creates[-1])["focus"]["problems"]["A.d2"]
    assert out["records"][0]["facts"] and not out["records"][0]["depends_on"]
    assert any(f["kind"] == "dependency" for f in out["records"][0]["facts"])
    assert out["status"] == "partial" and len(out["records"]) == 1


def test_invalid_scale_feedback_keeps_printed_mantissa(src,tmp_path):
    a,b,j = scenario()
    a["findings"][3]["money"]["amounts"][0]["scale"] = "אלף"
    api = API([a,reply([b["findings"][3]]),b,j])
    out = run(src,tmp_path,api)
    assert out["status"] == "complete"
    assert "amounts[1].scale" in packet(api.creates[1])["focus"]["problems"]["d1"]


def test_money_correction_explains_addresses_and_arithmetic_together(src, tmp_path):
    a,b,j = scenario()
    bad = a["findings"][3]
    bad["money"]["amounts"][0]["basis"] = "סכום תקציב"
    bad["money"]["calculations"] = [dict(add=[1], subtract=[], equals=1200)]
    bad["uncertainty"] = "לא נמסר מועד המימוש"
    api = API([a,reply([b["findings"][3]]),b,j])
    result = run(src,tmp_path,api)
    focus = packet(api.creates[1])["focus"]
    problem = focus["problems"]["d1"]
    assert "amounts[1].basis" in problem and "calculations[1]" in problem and "equals" in problem
    assert result["status"] == "complete" and len(result["records"]) == 2
    assert packet(api.creates[3])["proposals"]["A.d1"]["previous"] == bad


def test_secondary_caveat_requires_independent_explanation_and_full_window(src,tmp_path):
    a,b,j = scenario()
    b["findings"][0]["uncertainty"] = "אין תאריך חתימה"
    j["rulings"][0]["keep"] = "B.m"
    corrected = dict(j["rulings"][0], scope_note="מועד הישיבה מפורש. לא יוחס מועד לחתימה.")
    api = API([a,b,j,reply(rulings=[corrected])])
    result = run(src,tmp_path,api)
    assert all(x["instructions"] == F.READ for x in api.creates[:2])
    assert all(x["instructions"] == F.JUDGE for x in api.creates[2:])
    assert result["status"] == "complete" and result["meeting"]["date"] == "2025-05-05"
    assert result["meeting"]["scope_note"] == corrected["scope_note"]
    focus = packet(api.creates[3])
    assert sorted(focus["proposals"]) == ["A.m","B.m"]
    assert focus["focus"]["rulings"] == j["rulings"][:1]
    assert focus["assigned"] == [1,2,3]
    assert api.creates[2]["input"][1]["content"] == api.creates[3]["input"][1]["content"]
    blocked = run(src,tmp_path/"no-check",API([a,b,j,reply(rulings=j["rulings"][:1])]))
    assert not blocked["records"] and not blocked["meeting"]


@pytest.mark.parametrize("confirmed", [True,False])
def test_source_conflict_remains_the_reviewers_decision(tmp_path,confirmed):
    texts = list(old.TEXTS)
    texts[0] += "\nנוכחים: מיה לוי, גזברית\nנעדרים: מיה לוי, גזברית"
    entry = row("participant","p","t1:6-7",name="מיה לוי",role="גזברית",attendance="רישום סותר")
    entry["uncertainty"] = "אי אפשר לקבוע נוכחות"
    a,b = inventory(),inventory()
    for reading in (a,b):
        reading["findings"].append(entry)
    judge = judgment(a)
    ruling = judge["rulings"][-1]
    ruling.update(refs=["t1:6-7","p1.image"],scope_note="שתי הרשימות סותרות. אין עדות מכרעת לנוכחות.")
    if not confirmed:
        ruling.update(keep="unresolved",reason="זהות בעלת התפקיד עודנה מוטלת בספק.")
    with closing(evidence.Source("a",*old.synthetic_catalogue(tmp_path,texts))) as doc:
        api = API([a,b,judge])
        out = run(doc,tmp_path/"api",api)
        assert len(out["records"]) == 2 and len(api.creates) == 3
        assert all(body["instructions"] == F.READ for body in api.creates[:2])
        assert api.creates[-1]["instructions"] == F.JUDGE
        assert api.creates[0]["input"][:2] == api.creates[2]["input"][:2]
        participant = out["review"]["participants:1"]["final"]
        if confirmed:
            assert out["status"] == "complete" and participant["attendance"] == entry["attendance"]
            assert participant["uncertainty"] == entry["uncertainty"] and participant["scope_note"] == ruling["scope_note"]
        else:
            assert out["status"] == "partial" and participant is None and "participants:1" in out["blocked"]
        with responses.workspace(tmp_path/"direct") as db:
            client = actor([a,b,judge])
            _,other = direct.baseline(doc,direct.Sessions(db,5,client),tmp_path)
            assert other["status"] == out["status"] and other["records"] == out["records"]
            assert client.clients[-1].instructions.endswith(F.JUDGE)


def test_review_can_confirm_only_the_supported_resolution(src,tmp_path):
    a,b,j = scenario()
    a["findings"][3]["uncertainty"] = "לא נמסר אם ניתן ההיתר או אם הרכש בוצע"
    j["rulings"][3]["scope_note"] = "האישור מותנה בהיתר. אין קביעה שההיתר ניתן או שהרכש בוצע."
    api = API([a,b,j])
    out = run(src,tmp_path,api)
    assert api.creates[-1]["instructions"] == F.JUDGE
    assert len(api.creates)==3 and out["status"]=="complete"
    first = out["records"][0]
    assert first["scope_note"]==j["rulings"][3]["scope_note"]
    assert first["uncertainty"]==a["findings"][3]["uncertainty"]
    assert any(f["kind"]=="condition" and f["value"]=="נדרש היתר" for f in first["facts"])


def test_material_unknown_cannot_be_waived_by_scope_note(src,tmp_path):
    a,b,j = scenario()
    for side in (a,b):
        side["findings"][3].update(money="unresolved",uncertainty="סתירה מהותית בסכום")
    j["rulings"][3]["scope_note"] = "הצבעה קיימת"
    api = API([a,reply([]),b,reply([]),j,reply(rulings=j["rulings"][3:4])])
    result = run(src,tmp_path,api)
    assert api.creates[-1]["instructions"] == F.JUDGE
    assert [r["subject"] for r in result["records"]] == ["דיון בתכנית"]
    assert packet(api.creates[-1])["assigned"] == [1,2,3]
    assert "items:1" in result["blocked"]


def test_reader_questions_are_blind_and_coverage_is_source_judged(src,tmp_path):
    a,b,j = scenario()
    a["questions"] = ["האם נרשם תאריך ביצוע נפרד?"]
    b["questions"] = ["האם ההיתר כבר ניתן?"]
    j["coverage"] = dict(status="complete_with_limits",refs=["t2:2"],
                         reason="ההחלטה מחייבת היתר. המקור לא מעיד על מתן היתר או על תאריך ביצוע.")
    api = API([a,b,j])
    out = run(src,tmp_path,api)
    assert api.creates[0]["input"] == api.creates[1]["input"]
    questions = a["questions"] + b["questions"]
    assert packet(api.creates[2])["reader_questions"] == questions
    assert out["status"] == "complete" and not out["issues"]
    check, = out["source_coverage"]
    assert check["questions"] == questions and check["proof"][0]["page"] == 2
    assert check["reason"] == j["coverage"]["reason"] and check["status"]=="complete_with_limits"


@pytest.mark.parametrize("bad", ["unanswered","empty","rejected","unavailable","gap","no_proof"])
def test_source_limits_cannot_clear_material_gaps_or_unverified_work(src,tmp_path,bad):
    a,b,j = scenario()
    a["questions"] = ["האם הופיעו תנאים נוספים?"]
    scope = j["coverage"] = dict(status="complete_with_limits",reason="אין מועד להיתר.",refs=["t2:2"])
    if bad == "unanswered":
        j.pop("coverage")
    elif bad == "empty":
        scope["reason"] = ""
    elif bad == "rejected":
        j["rulings"][3].update(keep="unresolved",material=None)
    elif bad == "unavailable":
        scope["refs"] = ["t5:47"]
    elif bad == "no_proof":
        scope["refs"] = []
    elif bad == "gap":
        scope.update(status="incomplete",reason="חסרה החלטה.")
    api = API([a,b,j,reply(rulings=[],coverage=j.get("coverage"))])
    out = run(src,tmp_path,api)
    assert out["status"] == "partial"
    if bad=="rejected":
        assert len(out["records"])==1 and out["blocked"]
    elif bad=="gap":
        assert out["issues"] == [scope["reason"]]
    else:
        assert len(api.creates)==4 and not out["source_coverage"]
        assert a["questions"][0] in out["issues"]


def test_question_cannot_cross_windows(src,tmp_path,monkeypatch):
    monkeypatch.setattr(evidence,"MAX_PAGES",2)
    a,b,j = scenario()
    q = "האם צוינה תוספת?"
    first = reply(rulings=j["rulings"][:-1],coverage=dict(status="incomplete",reason="חסר נספח מהותי.",refs=["p1.image"]))
    api = API([reply(a["findings"][:4],questions=[q]),reply(a["findings"][4:]),
               reply(b["findings"][:4]),reply(b["findings"][4:]),first,reply(rulings=j["rulings"][-1:])])
    out = run(src,tmp_path,api)
    assert packet(api.creates[-2])["reader_questions"] == [q]
    assert not packet(api.creates[-1])["reader_questions"]
    assert [v["questions"] for v in out["source_coverage"]] == [[q],[]]
    assert out["status"] == "partial" and out["issues"] == [first["coverage"]["reason"]]


def test_review_can_correct_coverage_citation_without_repeating_rulings(src,tmp_path):
    a,b,j = scenario()
    j["coverage"]["refs"] = ["t1:200"]
    api = API([a,b,j,reply(rulings=[])])
    out = run(src,tmp_path,api)
    assert len(out["records"]) == 2 and out["status"] == "complete"
    assert packet(api.creates[3])["focus"]["coverage"] == j["coverage"]
    assert packet(api.creates[3])["focus"]["rulings"] == []


def test_same_physical_evidence_accepts_address_and_list_variations(src,tmp_path):
    a,b,j = scenario()
    r=a["findings"][3]
    r["refs"]*=2
    r["agenda"]*=2
    m=j["rulings"][3]["material"]
    for f in [m["vote"],*m["amounts"]]:
        f["at"] += "-"+f["at"].split(":")[1]
    out=run(src,tmp_path,API([a,b,j]))
    assert len(out["records"])==2 and out["status"]=="complete"
    assert out["records"][0]["positions"]==[1]


def test_signed_visual_line_rechecks_token_and_requires_page(tmp_path):
    texts = [old.HEADER, "סך הכנסות\n15,310 -\nאושר"]
    with closing(evidence.Source("b",*old.synthetic_catalogue(tmp_path,texts))) as doc:
        ev = evidence.Evidence(doc,[1,2])
        f = amount("-15310","t2:2",form="visual",basis="t2:1")
        a = action(at="t2:3",money=dict(amounts=[f],calculations=[]))
        value, sites = F.project(a,ev)
        assert value["facts"][0]["number"] == "-15310" and "p2.image" in sites
        pick = judgment(reply([a]))["rulings"][0]
        sides = dict.fromkeys(pick["members"], dict(error=None, sites=sites,raw=a,section="items"))
        with pytest.raises(ValueError,match="visual"):
            F.verify(pick,sides,ev)
        assert F.verify(dict(pick,refs=["p2.image"]),sides,ev)
        f["number"] = "15310"
        with pytest.raises(ValueError,match="signed amount"):
            F.project(a,ev)
