"""Fixed-order execution. No provider action from preview, tests or report reading."""
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
import json
import time

from . import (RUN, PILOT, Source, digest, encode, fingerprint, require, pipeline, responses,
               direct, assessment, scoring, usage, plan)


class MeasuredLedger(responses.Ledger):
    """Instrument the engine without changing its requests, cost controls or replay rules."""
    def send(self, doc, role, turn, body):
        db = self.db
        slot = (doc,role,turn)
        saved = db.execute("SELECT * FROM requests WHERE doc=? AND role=? AND turn=?",slot).fetchone()
        started = time.monotonic()
        try:
            return super().send(doc,role,turn,body)
        finally:
            q = db.execute("SELECT * FROM requests WHERE doc=? AND role=? AND turn=?",slot).fetchone()
            if q and not (saved and saved["held"]):
                responses.event(db,q["rid"],"elapsed",encode(time.monotonic()-started))


def api_details(db):
    rows = usage.api_rows(db)
    for row in rows:
        req = row["request"]
        times = db.execute("SELECT raw FROM events WHERE rid=? AND kind='elapsed'",(req,)).fetchall()
        row["elapsed"] = sum(json.loads(x[0]) for x in times) if times else None
        tools = [json.loads(x[0]) for x in db.execute(
            "SELECT raw FROM events WHERE rid=? AND kind='viewer' ORDER BY seq",(req,))]
        row.update(usage.evidence_counts(tools))
    return rows


def candidate(src,db,api,folder):
    ledger = MeasuredLedger(db,api,plan.PER_REQUEST*responses.USD,plan.BUDGET*responses.USD)
    final = pipeline.run_document(src,ledger,folder)
    stage = json.loads((folder/"initial.json").read_text())
    initial = stage["answer"]
    require(not responses.spending(db)["unknown"],"Open API reservation")
    return initial,final


def observe(src, ref, outputs, folder):
    observations = {arm:scoring.measurements(src,ref,*outputs.get(arm,(None,None)))
                    for arm in ("direct","api")}
    if folder:
        pipeline.save(folder,"measurements",observations)
    return observations


def evaluate(src, sessions, ref, outputs, folder=None):
    db = sessions.db
    doc = src.info["document"]
    audits, pairs = {}, {}
    observations = observe(src,ref,outputs,folder)
    require(all(stage["output_present"] for arm in observations.values() for stage in arm.values()),
            "Missing candidate output")
    # Recording both blinded judgments precedes decoding either key.
    for stage in ("initial","final"):
        views = {arm:assessment.neutral(initial, None if stage=="initial" else final)
                 for arm,(initial,final) in outputs.items()}
        pair = assessment.blind(db,doc,stage,views)
        pairs[stage] = pair
        if stage == "final" and (pair == pairs["initial"] or (assessment.is_context(ref)
                and assessment.context_task(pair) == assessment.context_task(pairs["initial"])) or
                (assessment.document_only(ref) and
                 assessment.document_pair(pair)==assessment.document_pair(pairs["initial"]))):
            audits[stage] = dict(audits["initial"], reused_from="initial")
        else:
            audits[stage] = assessment.assess(sessions,src,stage,dict(reference=ref,pair=pair))
        audit = audits[stage]
        try:
            require(not audit.get("issues"), "Invalid adjudication inventory")
            grades = scoring.paired(src,ref,pair,audit["units"])
        except ValueError as error:
            grades = {side:dict(withheld=str(error)) for side in pair}
        audit["anonymous_scores"] = grades
        if folder:
            pipeline.save(folder,stage+"-assessment",audit)
        require(not audit.get("issues"), "Invalid adjudication inventory")
    scores = {"api":{},"direct":{}}
    incomplete = bool(ref["excluded"]) or any(
        not u["final"] for audit in audits.values() for u in audit["units"].values())
    for stage in pairs:
        order = json.loads(db.execute("SELECT private FROM pairs WHERE doc=? AND stage=?",
                                      (doc,stage)).fetchone()[0])
        for side, grade in audits[stage]["anonymous_scores"].items():
            incomplete |= bool(grade.get("withheld") or grade.get("omissions"))
            scores[order[side]][stage] = grade
    for arm in scores.values():
        arm["verification"] = None if incomplete else scoring.transition(arm["initial"],arm["final"])
    if folder:
        pipeline.save(folder,"scores",scores)
    return dict(scores=scores, measurements=observations, assessments=audits, blinded=pairs, incomplete=incomplete)


def execute_case(source, case, dbs, api, folder, call=direct.signed_in):
    require(source.info==case["source"] and
            [digest(source.render(i,[])) for i in source.text]==case["images"], "Source or image changed")
    doc = source.info["document"]
    sessions = {k: direct.Sessions(dbs[k],v,call) for k,v in plan.CREDIT_STOPS.items()}
    # Source labels are sealed before either competitor. Neither receives any part of this material.
    audit = assessment.assess(sessions["evaluation"],source,"reference",{})
    reference = assessment.reference_view(audit)
    outputs = {}
    for arm in case["arms"]:
        if arm=="api":
            outputs[arm] = candidate(source,dbs["api"],api,folder)
        else:
            outputs[arm] = direct.baseline(source,sessions["direct"])
    judged = evaluate(source,sessions["evaluation"],reference,outputs)
    return dict(document=doc,reference=audit, **judged,
                bindings={arm:fingerprint(value) for arm,value in outputs.items()},
                statuses={arm:final["status"] for arm,(_,final) in outputs.items()})


def report(dbs, manifest, results, attempts, failure):
    raw = {k:direct.rows(dbs[k]) for k in ("direct","evaluation")}
    raw["api"] = api_details(dbs["api"])
    quality = {arm:scoring.aggregate(results,arm) for arm in ("direct","api")}
    costs = {}
    for arm,rows in raw.items():
        docs = {r["document"] for r in rows}
        pages = sum(c["source"]["pages"] for c in manifest["documents"] if c["source"]["document"] in docs)
        usable = quality[arm]["final"]["counts"].get("usable") if arm in quality else None
        summary = usage.summarize(rows,len(docs),pages,usable)
        if failure:
            affected = [r for r in rows if r["document"]==failure["document"]]
            summary["stopped_document_costs"] = {k:usage.totals(affected,k) for k in
                ("standard_nanousd","receipt_nanousd","estimated_credits")}
        tools = defaultdict(list)
        for event in dbs[arm].execute("""SELECT rid,raw FROM events WHERE kind IN ('tool','viewer') ORDER BY seq"""):
            tools[event["rid"]].append(json.loads(event["raw"]))
        def evidence_totals(items):
            counts = Counter()
            for doc in docs:
                counts.update(usage.evidence_counts([t for r in items if r["document"]==doc
                                                     for t in tools[r["request"]]]))
            if arm == "direct" and not counts["images"]:
                counts["images"] = sum(r.get("images",0) for r in items)
            return dict(counts)

        for role,stage in summary["stages"].items():
            items = [r for r in rows if r["role"]==role]
            stage.update(evidence_totals(items),elapsed=usage.totals(items,"elapsed"))
        summary.update(evidence_totals(rows))
        summary.update(elapsed=usage.totals(rows,"elapsed"),attempted_documents=len(docs),pages=pages,
                       details=rows)
        costs[arm] = summary
    scored = [r["document"] for r in results if not r.get("incomplete")]
    incomplete = failure or len(scored) < len(manifest["documents"])
    return dict(plan=fingerprint(manifest),status="validation_incomplete" if incomplete else "complete",failure=failure,
                sample=len(manifest["documents"]), attempted=attempts,scored=len(scored),
                unscored=[c["source"]["document"] for c in manifest["documents"] if c["source"]["document"] not in scored],
                quality=quality,consumption=costs,api_ledger=responses.spending(dbs["api"]),
                reliability=dict(attempts=len(attempts),completed=len(scored),failed=int(bool(failure))),
                judgments="AI only",results=results,
                caveat="Diagnostic mix only. Scale projections assume unchanged per-attempt mix and rates. "
                       "Unknown costs are not zero. No subscription dollars or invoice claims.")


def checked_plan(sha):
    data = PILOT.read_bytes()
    require(digest(data)==sha,"Wrong proposal digest")
    plan.preview()  # recompute all bindings, local source checks and prices
    return json.loads(data)


def open_ledgers(stack, root, sha, start):
    if start:
        root.mkdir(mode=0o700,exist_ok=False)
    else:
        require(all((root/a/"ledger.sqlite3").is_file() for a in ("direct","api","evaluation")),
                "Incomplete ledger set. No reconstruction or new submissions.")
    dbs = {}
    for arm in ("direct","api","evaluation"):
        db = stack.enter_context(responses.workspace(root/arm))
        if start:
            responses.event(db,None,"pilot",encode([arm,sha]))
        require(db.execute("SELECT raw FROM events WHERE kind='pilot'").fetchone()[0]==encode([arm,sha]),
                "Wrong ledger or pilot")
        if arm!="api":
            direct.initialize(db)
        dbs[arm]=db
    return dbs


def run(sha,start):
    manifest = checked_plan(sha)
    api = responses.API()
    with ExitStack() as stack:
        dbs = open_ledgers(stack,RUN,sha,start)
        results, attempts, failure = [],[],None
        try:
            for case in manifest["documents"]:
                doc = case["source"]["document"]
                attempts.append(doc)
                require(plan.version()==manifest["version"],"Code or adapter changed during comparison")
                with closing(Source(doc)) as src:
                    result = execute_case(src,case,dbs,api,RUN/"api"/doc)
                results.append(result)
                if result["incomplete"]:
                    raise ValueError("Unresolved assessment. Only eligible paired units were scored.")
                pipeline.save(RUN,"progress",dict(completed=attempts[:],latest=fingerprint(result)))
                print(encode(dict(document=doc,completed=len(results))),flush=True)
        except BaseException as exc:
            failure = dict(document=attempts[-1],error=type(exc).__name__,detail=str(exc)[:300])
            responses.event(dbs["evaluation"],None,"stop",encode(failure))
            raise
        finally:
            pipeline.save(RUN,"report",report(dbs,manifest,results,attempts,failure))
    return RUN/"report.json"


def reconcile(sha,rid,remote):
    checked_plan(sha)
    with ExitStack() as stack:
        dbs = open_ledgers(stack,RUN,sha,False)
        responses.reconcile(dbs["api"],responses.API(),rid,remote)
        return responses.spending(dbs["api"])
