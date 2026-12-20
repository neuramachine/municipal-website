"""Frozen scripted protocol for historical correction tests only. Never imported by the worker."""
import json
import time

from . import contract, drafts, review, validation
from .evidence import digest, encode, require
from .pipeline import bind, save, version, MAX_CALLS, MAX_CALLS_PER_TURN, MAX_TURNS, MAX_SECONDS
from .responses import API, event


def investigate(source, role, ledger, disputes=None):
    assert not isinstance(ledger.api, API)
    prompt = dict(source=source.overview(), limits=dict(turns=MAX_TURNS, calls=MAX_CALLS,
                                                       calls_per_turn=MAX_CALLS_PER_TURN))
    if role == "adjudication":
        require(disputes, "Empty adjudication")
        prompt["disputes"] = disputes
    else:
        require(disputes is None, "Blind read cannot see alternatives")
    schema = contract.RULING if disputes else contract.READING
    draft = drafts.Draft(source,schema,prompt,role)
    inputs = [dict(role="user", content=encode(prompt))]
    previous = None
    seen = set()
    receipts = []
    called = set()
    trace = []
    deadline = time.monotonic() + MAX_SECONDS
    for turn in range(MAX_TURNS):
        require(time.monotonic() < deadline, "Role deadline reached")
        body = contract.legacy_request(role, inputs, previous)
        if draft.required and len(draft.history) < drafts.MAX_CHECKS and len(called) < MAX_CALLS and turn + 1 < MAX_TURNS:
            body["tool_choice"] = "required"
        reply = ledger.send(source.info["document"], role, turn, body)
        require(reply.get("previous_response_id") == previous and reply.get("status") == "completed"
                and not reply.get("error"), "Incomplete or unrelated response")
        # Only an acknowledged continuation establishes delivery. Replay the same
        # tool outputs from the same role, including calls batched in one turn.
        if receipts:
            ledger.record_views(reply["metadata"]["decision_request"], receipts)
            seen.update(page for receipt in receipts for page in receipt["pages"])
            receipts = []
        previous = reply["id"]
        output = reply["output"]
        require(all(o["type"] in ("message", "reasoning", "function_call") for o in output),
                "Unexpected tool or output")
        messages = [p for o in output if o["type"] == "message" for p in o["content"]]
        require(not any(p["type"] == "refusal" for p in messages), "Model refusal")
        calls = [o for o in output if o["type"] == "function_call"]
        trace.append(dict(response=previous, turn=turn, tools=[]))
        if not calls:
            texts = [p["text"] for p in messages if p["type"] == "output_text"]
            require(len(texts) == 1, "Missing or ambiguous structured answer")
            answer = json.loads(texts[0], object_pairs_hook=drafts.unique_fields)
            require(isinstance(answer, dict), "Invalid structured answer")
            at_limit = turn + 1 == MAX_TURNS or len(called) == MAX_CALLS
            if not at_limit and (prompt := draft.continuation(answer)) is not None:
                inputs = [dict(role="user", content=encode(prompt))]
                continue
            stage = dict(draft.finish(answer, seen, limit_reached=at_limit), trace=trace)
            ledger.seal(reply["metadata"]["decision_request"],stage)
            return stage
        require(len(called) + len(calls) <= MAX_CALLS and len(calls) <= MAX_CALLS_PER_TURN,
                "Role tool limit reached")
        require(sum(c["name"] in ("check_draft", "revise_draft") for c in calls) <= 1, "Ambiguous simultaneous drafts")
        inputs = []
        available = seen.copy()
        for call in calls:
            require(time.monotonic() < deadline and call["name"] in {t["name"] for t in body["tools"]}
                    and call["call_id"] and call["call_id"] not in called, "Invalid or duplicate tool call")
            called.add(call["call_id"])
            args = json.loads(call["arguments"],object_pairs_hook=drafts.unique_fields)
            name = call["name"]
            audit = {}
            if name == "inspect_original":
                try:
                    require(isinstance(args,dict) and args.keys()==contract.TOOL["parameters"]["properties"].keys(),
                            "Invalid tool arguments")
                    value, pages = source.read(**args, delivered=available)
                except (ValueError, TypeError):
                    value, pages = "בקשה לא תקינה. בדוק טווח עמודים, חיתוך ופרמטרים.", []
            else:
                # A sibling call in this response cannot have seen a newly requested page.
                value,audit = draft.tool_result(name,args,seen)
                pages = []
            available.update(pages)
            sha = digest(encode(value).encode())
            images = sum(x["type"] == "input_image" for x in value) if isinstance(value, list) else 0
            receipts.append(dict(call_id=call["call_id"], tool=name, arguments=args if isinstance(args, dict) else {},
                                 pages=pages, images=images, result=sha,
                                 feedback=None if name=="inspect_original" else value,**audit))
            trace[-1]["tools"].append(dict(name=name, call_id=call["call_id"], arguments=call["arguments"],
                                           full_pages=pages, images=images, sha256=sha))
            inputs.append(dict(type="function_call_output", call_id=call["call_id"], output=value))
    raise ValueError("Role turn limit reached")


def run_document(source, ledger, folder):
    """One pass per role, reconstructed only from durable responses on resume."""
    doc = source.info["document"]
    db = ledger.db
    engine = bind(source, db)
    folder.mkdir(exist_ok=True, mode=0o700)
    progress = dict(source=source.info, version=engine, method="independent_api_source_review")

    def persist(name, data):
        save(folder, name, data)
        if name in ("initial", "independent", "adjudication"):
            progress[name] = str(folder / (name + ".json"))

    def ask(role, packet=None):
        return investigate(source, role, ledger, packet)

    try:
        _, result = extract(source, ask, progress, persist)
        return result
    except (KeyboardInterrupt, Exception) as exc:
        event(db, None, "interruption", encode([doc, progress.get("stopped_at"), type(exc).__name__]))
        raise


def extract(source, ask, progress, persist):
    """Shared candidate workflow. Each transport durably seals a role before returning."""
    progress.update(status="validation_not_run", investigations={}, human_review=False, records=[],
                    visibility=dict(initial="source", independent="source", adjudication="source_and_disputes"))
    readings = []
    receipts = set()

    def record(role, stage):
        require(stage.get("receipt") and stage["receipt"] not in receipts and stage.get("checks"),
                "Missing or reused checked investigation")
        validation.structure(stage["seal"], contract.SEAL)
        check = stage["checks"][-1]
        require(not check["feedback"].get("invalid") and check["seen"] == stage["images"]
                and check["sha256"] == drafts.fingerprint([stage["answer"], stage["images"]]),
                "Changed or unchecked investigation")
        receipts.add(stage["receipt"])
        persist(role, stage)
        progress["investigations"][role] = drafts.summary(stage)

    role = "initial"
    try:
        for role in ("initial", "independent"):
            stage = ask(role)
            record(role, stage)
            progress["status"] = "validation_incomplete"
            if role == "initial":
                initial = drafts.initial_reading(stage)
            readings.append(validation.units(stage["answer"], source, set(stage["images"]), stage.get("first_checked")))
        agreed, pending = review.compare(*readings)
        ruling = None
        if pending:
            role = "adjudication"
            persist("disputes", pending)
            progress.update(review.assemble(source, *readings, agreed, pending))
            progress["status"] = "validation_incomplete"
            persist("result", progress)
            ruling = ask(role, pending)
            record(role, ruling)
        progress.update(review.assemble(source, *readings, agreed, pending, ruling))
    except (KeyboardInterrupt, Exception) as exc:
        progress.update(stopped_at=role, failure=type(exc).__name__ + " " + str(exc)[:300])
        persist("result", progress)
        raise
    persist("result", progress)
    return initial, progress


def baseline(source, sessions, folder=None):
    assert getattr(getattr(sessions,"call",None),"__module__","").split(".")[-1] != "direct"
    def investigate(role, disputes=None):
        body = contract.legacy_request(role, [])
        packet = dict(source=source.overview(), limits=dict(calls=MAX_CALLS))
        if role=="adjudication":
            require(disputes, "No dispute")
            packet["disputes"] = disputes
        return sessions.ask(source,role,body["instructions"],packet,
                            contract.RULING if disputes else contract.READING)

    # The Direct ledger already persists full investigations, including interrupted turns.
    initial = {}

    def persist(name, data):
        nonlocal initial
        if folder is not None:
            if name == "initial":
                initial = drafts.initial_reading(data)
            elif name == "result":
                save(folder, "direct", dict(initial=initial, final=data))

    progress = dict(source=source.info, version=version(), method="independent_direct_source_review")
    return extract(source, investigate, progress, persist)
