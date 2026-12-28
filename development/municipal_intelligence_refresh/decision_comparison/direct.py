"""Only the authorized runner opens ephemeral signed-in threads."""
import json
import sys
import time

from . import (MODEL, EFFORT, COLLECTION, contract, encode, fingerprint, pipeline, require,
               responses)
from development.municipal_intelligence_refresh.decision_hebrew import drafts, findings
from .usage import codex_usage, evidence_counts


def viewer(source, args, delivered=frozenset()):
    require(isinstance(args,dict) and args.keys() == contract.TOOL["parameters"]["properties"].keys(),
            "Invalid tool arguments")
    try:
        result, pages = source.read(**args, delivered=delivered)
    except (TypeError, ValueError):
        result, pages = "בקשה לא תקינה. בדוק טווח עמודים, חיתוך ופרמטרים.", []
    content = result if isinstance(result,list) else [dict(type="input_text",text=result)]
    items = [dict(type="inputText",text=p["text"]) if p["type"]=="input_text"
             else dict(type="inputImage",imageUrl=p["image_url"]) for p in content]
    return items, dict(arguments=args, result=fingerprint(result), pages=pages,
                       images=sum(p["type"]=="inputImage" for p in items))


def signed_in(source, instructions, packet, schema, log, remaining):
    sys.path.insert(0, str(COLLECTION))
    try:
        import codex_plan
    finally:
        sys.path.remove(str(COLLECTION))
    require((COLLECTION/"codex_plan.py").samefile(codex_plan.__file__), "Unexpected Codex adapter")
    with codex_plan.session(lambda: None, review=True) as (client, cwd):
        codex_plan.signed_in(client)
        return interact(client, cwd, source, instructions, packet, schema, log, remaining)


def interact(client, cwd, source, instructions, packet, schema, log, remaining):
    listing = client.call("model/list", {"includeHidden":False})["data"]
    require(any(m["model"]==MODEL and any(x["reasoningEffort"]==EFFORT
                for x in m["supportedReasoningEfforts"]) for m in listing), "Sol Low unavailable")
    from . import assessment
    candidate = schema in (contract.READING,contract.RULING)
    reading = schema in findings.READING_SCHEMAS
    dynamic = [] if reading else [dict(name=t["name"],type="function",description=t["description"],inputSchema=t["parameters"])
               for t in contract.tools(schema)]
    start = client.call("thread/start", dict(ephemeral=True, cwd=cwd, model=MODEL,
        modelProvider="openai", sandbox="read-only", approvalPolicy="never",
        developerInstructions=instructions, dynamicTools=dynamic, serviceTier="default", environments=[],
        selectedCapabilityRoots=[], allowProviderModelFallback=False, useSearchMcp=False,
        config={"service_tier":"default","web_search":"disabled","project_doc_max_bytes":0,"model_reasoning_effort":EFFORT,
                "features":{"memories":False,"shell_tool":False,"unified_exec":False,
                            "skip_host_skill_discovery":True},
                "memories":{"use_memories":False,"generate_memories":False},
                "request_max_retries":2,"stream_max_retries":5}))
    require(start["model"]==MODEL and start["modelProvider"]=="openai"
            and start.get("reasoningEffort") in (None,EFFORT) and start.get("serviceTier") in (None,"default","standard"),
            "Codex model, tier or effort mismatch")
    thread = start["thread"]["id"]
    log("thread", dict(thread=thread, model=MODEL, effort=EFFORT, tier=start.get("serviceTier")))
    client.deadline = time.monotonic()+pipeline.MAX_SECONDS
    turns = []
    def start_turn(data):
        require(len(turns) < pipeline.MAX_TURNS and time.monotonic() < client.deadline,
                "Signed-in turn or time limit")
        inputs = [dict(type="text", text=c["text"]) if c["type"]=="input_text" else
                  dict(type="image", url=c["image_url"], detail=c["detail"])
                  for c in findings.user_content(data)] if reading else [dict(type="text",text=encode(data))]
        turn = client.call("turn/start",dict(threadId=thread, model=MODEL, effort=EFFORT,
            input=inputs, outputSchema=schema if reading else contract.SEAL))["turn"]["id"]
        require(turn and turn not in turns, "Reused signed-in turn")
        turns.append(turn)
        log("turn", turn)
        return turn

    turn = start_turn(packet)
    # Blind reference roles may have identical instructions and packets. Receipts are turn-local.
    draft = None if reading else drafts.Draft(source,schema,packet,[thread,turn,instructions],
                         None if candidate else assessment.draft_feedback)
    answer = None
    usage, tools, seen, calls = [], [], set(), set()
    reconnects = 0
    usage_start = 0
    while True:
        msg = client.pending.pop(0) if client.pending else client.read()
        method, p = msg.get("method"), msg.get("params",{})
        if (method == "error" and len(usage) == usage_start and answer is None
                and responses.api_retry.reconnect(p, thread, turn, reconnects)):
            reconnects += 1
            log("reconnect", reconnects)
            continue
        require(method not in ("model/rerouted","error"), "Signed-in error or model change")
        if method == "item/tool/call":
            require(p["threadId"]==thread and p["turnId"]==turn and p["tool"] in {t["name"] for t in dynamic}
                    and not p.get("namespace") and msg["id"] not in calls
                    and len(calls)<pipeline.MAX_CALLS, "Unexpected tool, repeated call ID or tool limit")
            calls.add(msg["id"])
            answer = None  # Only a final message after the last tool result can submit.
            if p["tool"]=="inspect_original":
                items, trace = viewer(source, p["arguments"], seen)
            else:
                feedback,audit = draft.tool_result(p["tool"],p["arguments"],seen)
                items = [dict(type="inputText",text=feedback)]
                trace = dict(arguments=p["arguments"],result=fingerprint(feedback),feedback=feedback,
                             pages=[],images=0,**audit)
            trace["tool"] = p["tool"]
            log("tool",trace)
            client.write(dict(id=msg["id"],result=dict(success=True,contentItems=items)))
            seen.update(trace["pages"])
            tools.append(trace)
            continue
        if p.get("threadId")!=thread or p.get("turnId",turn)!=turn:
            continue
        if method=="thread/tokenUsage/updated":
            usage.append(p["tokenUsage"])
            log("usage", usage[-1])
            require(codex_usage(usage)["estimated_credits"] <= remaining, "Observed credit stop")
        if method in ("item/started","item/completed"):
            item = p.get("item")
            kind = item.get("type") if isinstance(item, dict) else None
            if (kind not in ("userMessage","agentMessage","reasoning","dynamicToolCall","plan")
                    or reading and kind=="dynamicToolCall"):
                # Copy only protocol discriminators, never the item, arguments, text or command.
                known = ("commandExecution", "fileChange", "mcpToolCall", "webSearch", "imageView",
                         "imageGeneration", "collabAgentToolCall", "enteredReviewMode", "exitedReviewMode",
                         "contextCompaction", "toolSearch", "hookPrompt", "agentToolCall")
                log("rejected_operation", dict(operation=kind if kind in known else "unknown",
                    stage=method, reason="operation_not_allowed", accounting="incomplete",
                    usage_updates=len(usage)))
                raise ValueError("Unrelated Codex operation")
            if item["type"]=="agentMessage" and method=="item/completed":
                require(not reading or not answer, "Ambiguous Codex answer")
                answer = item["text"]
                log("message", answer)
        if method=="turn/completed" and p["turn"]["id"]==turn:
            require(p["turn"]["status"]=="completed" and answer, "Incomplete signed-in turn")
            seal = json.loads(answer, object_pairs_hook=pipeline.unique_fields)
            if reading:
                counts = codex_usage(usage)
                require(counts["output"] <= packet["max_output_tokens"], "Codex response exceeded output limit")
                return dict(answer=seal, usage=counts, thread=thread, turn=turn,
                            evidence=dict(evidence_counts([]), images=sum(c["type"]=="input_image"
                                for c in findings.user_content(packet))))
            at_limit = len(turns) == pipeline.MAX_TURNS or len(calls) == pipeline.MAX_CALLS
            if not at_limit and (prompt := draft.continuation(seal)) is not None:
                require(codex_usage(usage)["estimated_credits"] < remaining, "Observed credit stop")
                log("continuation", prompt)
                turn = start_turn(prompt)
                reconnects, usage_start = 0, len(usage)
                answer = None
                continue
            return dict(draft.finish(seal, seen, limit_reached=at_limit), usage=codex_usage(usage),
                        evidence=evidence_counts(tools), thread=thread, turn=turn, turns=turns)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS turns(
        rid TEXT PRIMARY KEY, doc TEXT, role TEXT, binding TEXT, state TEXT, output TEXT, elapsed REAL,
        UNIQUE(doc,role))""")


class Sessions:
    def __init__(self, db, limit, call=signed_in):
        self.db, self.limit, self.call = db, limit, call
        initialize(db)

    def ask(self, source, role, instructions, packet, schema):
        db, doc = self.db, source.info["document"]
        reading = schema in findings.READING_SCHEMAS
        if not reading and not instructions.endswith((contract.WORK, contract.CANDIDATE_WORK)):
            instructions += (contract.CANDIDATE_WORK if schema in (contract.READING, contract.RULING)
                             else contract.WORK)
        binding = fingerprint([source.info, fingerprint(packet)]) if reading else fingerprint(
            [source.info, MODEL, EFFORT, instructions, packet, schema, contract.SEAL, contract.tools(schema)])
        rid = fingerprint([doc,role])
        saved = db.execute("SELECT * FROM turns WHERE rid=?",(rid,)).fetchone()
        if saved:
            require(saved["binding"]==binding and saved["state"]=="completed" and
                    fingerprint(json.loads(saved["output"]))==db.execute(
                        "SELECT raw FROM events WHERE rid=? AND kind='sealed'",(rid,)).fetchone()[0],
                    "Changed or interrupted signed-in turn. No repeat.")
            return json.loads(saved["output"])
        require(not db.execute("SELECT 1 FROM turns WHERE state!='completed'").fetchone(),
                "Unreconciled signed-in turn")
        used = sum(json.loads(t[0])["usage"]["estimated_credits"] for t in db.execute("SELECT output FROM turns"))
        require(used < self.limit, "Plan credit stop")
        def log(kind, data):
            if kind == "rejected_operation":
                data = dict(data, role=role)
            if kind == "thread":
                require(data["thread"] and not db.execute(
                    "SELECT 1 FROM events WHERE kind='thread' AND json_extract(raw,'$.thread')=?",
                    (data["thread"],)).fetchone(), "Reused signed-in thread")
            responses.event(db,rid,kind,encode(data))
        with db:
            db.execute("INSERT INTO turns VALUES(?,?,?,?,'started',NULL,NULL)", (rid,doc,role,binding))
        start = time.monotonic()
        log("input", dict(request=fingerprint(packet)) if reading else
            dict(instructions=instructions, packet=packet, schema=schema))
        try:
            result = self.call(source, instructions, packet, schema, log, self.limit-used)
            if reading:
                require(result.get("thread") and result.get("turn"), "Missing signed-in receipt")
                require(not db.execute("SELECT 1 FROM turns WHERE json_extract(output,'$.thread')=?",
                                       (result["thread"],)).fetchone(), "Reused signed-in thread")
            require(result["usage"]["estimated_credits"] <= self.limit-used, "Credit stop")
            with db:
                db.execute("INSERT INTO events(rid,kind,raw) VALUES(?,?,?)",(rid,"sealed",fingerprint(result)))
                db.execute("UPDATE turns SET state='completed',output=?,elapsed=? WHERE rid=?",
                           (encode(result),time.monotonic()-start,rid))
            return result
        except BaseException as exc:
            log("failure", type(exc).__name__)
            with db:
                db.execute("UPDATE turns SET state='failed',elapsed=? WHERE rid=?", (time.monotonic()-start,rid))
            raise


def baseline(source, sessions, folder=None):
    """One tool-disabled ephemeral Codex thread per self-contained extraction request."""
    def send(role, turn, body, evidence):
        name = role if not turn else f"{role}:{turn}"
        # A signed-in turn has one developer message and one effective schema.
        rules = body["input"][0]["content"][0]["text"]
        fmt = next((item["text"]["format"] for item in body["input"]
                    if item.get("type") == "configuration_update"), body["text"]["format"])
        result = sessions.ask(source, name, rules + body["instructions"], body, fmt["schema"])
        return dict(response=encode([result["thread"],result["turn"]]), answer=result["answer"],
                    views=evidence.views, request=fingerprint(body))

    initial = {}
    def persist(name, data):
        nonlocal initial
        if name == "initial" and "answer" in data:
            initial = data["answer"]
        if folder is not None and name == "result":
            pipeline.save(folder, "direct", dict(initial=initial, final=data))

    progress = dict(source=source.info, version=pipeline.bind(source, sessions.db),
                    method="independent_direct_source_review")
    return pipeline.extract(source, send, progress, persist)


def rows(db):
    records = []
    for t in db.execute("SELECT * FROM turns ORDER BY rowid"):
        entry = dict(document=t["doc"], role=t["role"].split(":")[0], state=t["state"],
                     request=t["rid"], elapsed=t["elapsed"])
        if t["output"]:
            data = json.loads(t["output"])
            entry.update(data["usage"], **data["evidence"])
        else:
            events = list(db.execute("SELECT kind,raw FROM events WHERE rid=? ORDER BY seq",(t["rid"],)))
            entry.update(evidence_counts([json.loads(x[1]) for x in events if x[0]=="tool"]))
            for kind, raw in events:
                if kind == "rejected_operation":
                    entry["rejection"] = json.loads(raw)
            try:
                entry["partial_usage"] = codex_usage([json.loads(x[1]) for x in events if x[0]=="usage"])
            except (KeyError,TypeError,ValueError):
                entry["partial_usage"] = None
        records.append(entry)
    return records
