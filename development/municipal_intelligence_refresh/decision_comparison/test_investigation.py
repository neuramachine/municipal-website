"""Scripted transports only. Nothing contacts either provider."""
import json

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import test_legacy as legacy
from development.municipal_intelligence_refresh.decision_hebrew import test_pipeline as f
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import contract, encode, responses, runner, test_comparison as pair


def inspect(mode="image",page=1,count=3,query="",box=None):
    return "inspect_original",dict(mode=mode,page=page,count=count,query=query,offset=0,box=box or [])


class Agent:
    """Same scenario over Responses function calls and app-server dynamic tool calls."""
    def __init__(self,script=None):
        self.script = script
        self.traces = {}
        self.gen = None

    def step(self,packet=None,value=None):
        if packet is not None and "feedback" in packet:
            value = packet
            self.log[-1]["continuation"] = packet
        elif packet is not None:
            role = ("initial","independent","adjudication")[len(self.traces)]
            self.log = self.traces[role] = []
            self.gen = self.script(role,packet)
        elif self.log[-1]["tool"]!="inspect_original":
            value = json.loads(value)
            self.log[-1]["feedback"] = value
        try:
            name,args = self.gen.send(value)
        except StopIteration as done:
            return None,done.value
        self.log.append(dict(tool=name,arguments=args))
        return (None if name == "submit" else name),args


class ScriptedAPI(f.Script):
    refuse_continuations = False
    def __init__(self,lose=None,script=None):
        self.agent=Agent(script)
        super().__init__(iter(self.respond,None),lose=lose)

    def respond(self):
        entry, = self.creates[-1]["input"]
        if entry.get("role")=="user":
            name,args = self.agent.step(json.loads(entry["content"]))
        else:
            name,args = self.agent.step(value=entry["output"])
        if name:
            return dict(type="function_call",name=name,arguments=encode(args),call_id="tool"+str(len(self.creates)))
        return dict(type="message",content=[dict(type="output_text",text=encode(args))])


class ScriptedClient(pair.Client):
    def __init__(self,agent):
        super().__init__()
        self.agent=agent
        self.n=0
        self.thread = "t" + str(len(agent.traces))

    def call(self,method,params):
        reply = super().call(method,params)
        if method=="thread/start":
            reply["thread"]["id"] = self.thread
            expected = ["inspect_original", "check_draft"]
            if params["dynamicTools"][1]["inputSchema"] in (contract.READING, contract.RULING):
                expected.append("revise_draft")
            assert [t["name"] for t in params["dynamicTools"]] == expected
            assert params["sandbox"]=="read-only" and params["serviceTier"]=="default"
        if method=="turn/start":
            assert params["outputSchema"]==contract.SEAL
            self.turn = reply["turn"]["id"] = "u" + str(self.n)
            self.advance(json.loads(params["input"][0]["text"]))
        return reply

    def advance(self,packet=None,value=None):
        name,args = self.agent.step(packet,value)
        self.n += 1
        def send(method,**data):
            self.pending.append(dict(id=self.n,method=method,params=dict(threadId=self.thread,turnId=self.turn,**data)))
        delta = pair.counters(1000,20,500)
        send("thread/tokenUsage/updated",tokenUsage=dict(total={k:v*self.n for k,v in delta.items()},last=delta))
        if name:
            send("item/tool/call",tool=name,arguments=args)
        else:
            send("item/completed",item=dict(type="agentMessage",text=encode(args)))
            send("turn/completed",turn=dict(id=self.turn,status="completed"))

    def write(self,msg):
        self.advance(value=msg["result"]["contentItems"][0].get("text"))


def test_token_count_without_receipt_is_not_repeated(src,tmp_path):
    class Lost(f.Script):
        def call(self,path,key,body=None):
            assert path=="/input_tokens"
            self.counts.append(body)
            raise TimeoutError
    api=Lost([])
    with responses.workspace(tmp_path) as db:
        ledger=responses.Ledger(db,api,responses.USD,responses.USD)
        with pytest.raises(TimeoutError):
            legacy.investigate(src,"initial",ledger)
        with pytest.raises(ValueError,match="Uncertain token count"):
            legacy.investigate(src,"initial",ledger)
    assert len(api.counts)==1 and not api.creates


def test_lost_submission_after_replacement_reuses_the_checked_work(src, tmp_path):
    def script(role, packet):
        yield inspect()
        if role == "initial":
            damaged = f.answer()
            damaged["items"][0]["proof"][0]["quote"] = "שיבוש בציטוט"
            feedback = yield "check_draft", damaged
            assert feedback["blocked"] and not feedback.get("invalid")
        feedback = yield "check_draft", f.answer()
        assert not feedback["blocked"]
        return f.seal(feedback)

    api = ScriptedAPI(lose=4, script=script)
    with responses.workspace(tmp_path) as db:
        ledger = responses.Ledger(db, api, responses.USD, responses.USD)
        with pytest.raises(TimeoutError):
            legacy.run_document(src, ledger, tmp_path / "a")
        rid = responses.spending(db)["unknown"][0]["rid"]
        with pytest.raises(ValueError, match="Uncertain"):
            legacy.run_document(src, ledger, tmp_path / "a")
        assert len(api.creates) == 4
    with responses.workspace(tmp_path) as db:
        responses.reconcile(db, api, rid, "resp_4")
        result = legacy.run_document(src, responses.Ledger(db, api, responses.USD, responses.USD),
                                       tmp_path / "a")
        assert result["status"] == "complete" and len(result["records"]) == 2
        assert len(api.creates) == len(api.counts) == 7
        assert sum(r["revisions"] for r in runner.api_details(db)) == 1
        assert not responses.spending(db)["unknown"]
