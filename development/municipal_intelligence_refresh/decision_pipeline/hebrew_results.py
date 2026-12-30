"""Read-only candidate projections. Never serve prompts, blind packets, keys or provider traces."""
from contextlib import closing
from functools import lru_cache
import json
import time
from pathlib import Path

from hebrew_runs import (OPEN, Source, direct, evidence, fingerprint, load, read_db, runner,
                         require, responses, source_lock, source_options)
from development.municipal_intelligence_refresh.decision_comparison import RUN, PILOT, scoring, history as archive
from development.municipal_intelligence_refresh.decision_hebrew import money, validation
from development.municipal_intelligence_refresh.decision_hebrew.review import bound_readings, relationships

HISTORY = "pilot"


def metrics(rows):
    # API receipts are nanodollars. Codex usage stays in plan credits.
    def total(key):
        return sum((r.get(key) or (r.get("partial_usage") or {}).get(key) or 0) for r in rows)
    return dict(input=total("input"), output=total("output"), cached=total("cached"),
                elapsed=total("elapsed"), receipts=total("receipt_nanousd"),
                reserved=total("reserved_nanousd"), standard=total("standard_nanousd"),
                credits=total("estimated_credits"), calls=len(rows),
                unknown=sum(r["state"] != "completed" and r.get("receipt_nanousd") is None for r in rows))


@lru_cache(maxsize=1)
def history():
    report, manifest = archive.audit("report"), load(PILOT)
    require(report["plan"] == fingerprint(manifest), "Saved pilot source list changed.")
    attempted = report["attempted"]
    costs = {arm: v["details"] for arm, v in report["consumption"].items()}
    documents = [dict(source=c["source"], doc=c["source"]["document"],
                      title=Path(c["source"]["source"]).stem) for c in manifest["documents"]]
    job = dict(id=HISTORY, manifest=dict(documents=documents, spec=dict(mode="hebrew_pair",
               budget=manifest["offline_preview"]["api_ceiling_usd"] * 1_000_000)),
               state="finished" if report["status"] == "complete" else "incomplete",
               stage="Saved pilot", note=(report.get("failure") or {}).get("detail", ""),
               finished=[dict(doc=v["document"]) for v in report["results"]],
               current=attempted[-1] if attempted else None, started=None,
               elapsed=sum(metrics(v)["elapsed"] for v in costs.values()))
    return job, costs, report


def live_rows(root):
    rows = {}
    for arm in ("direct", "evaluation", "api"):
        with closing(read_db(root / arm / "ledger.sqlite3")) as db:
            if arm != "api":
                rows[arm] = direct.rows(db)
                continue
            # Read only settled or reserved requests, including failed attempts.
            rows[arm] = runner.api_details(db)
    return rows


def summary(job, costs):
    spec = job["manifest"]["spec"]
    docs = job["manifest"]["documents"]
    elapsed = job["elapsed"] + (time.time() - job["since"] if job["state"] in OPEN else 0)
    here = next((d for d in docs if d["doc"] == job.get("current")), {})
    counts = {}
    for item in job["finished"]:
        for arm, v in item.get("arms", {}).items():
            counts[arm] = counts.get(arm, 0) + v["count"]
    seen = {row["document"] for rows in costs.values() for row in rows}
    if here:
        seen.add(here["doc"])
    return dict(id=job["id"], automatic=bool(job.get("automatic")), state=job["state"], stage=job["stage"], note=job["note"],
                mode=spec["mode"], budget=spec["budget"], started=job["started"], elapsed=elapsed,
                total=len(docs), done=len(job["finished"]), counts=counts, attempted=len(seen),
                current=here.get("title"), cities=list(dict.fromkeys(d["source"]["municipality"] for d in docs)),
                costs={k: metrics(v) for k, v in costs.items()})


def summaries(manager):
    with manager.lock:
        groups = [summary(j, live_rows(manager.home / j["id"])) for j in
                  sorted(manager.jobs.values(), key=lambda x: -x["started"])]
    if (RUN / "report.json").is_file() and PILOT.is_file():
        groups.append(summary(*history()[:2]))
    return groups


def locate(manager, key):
    if key == HISTORY:
        return RUN, history()[0]
    with manager.lock:
        require(key in manager.jobs, "Candidate batch not found.")
        return manager.home / key, manager.jobs[key]


def original(manager, q):
    _, job = locate(manager, q["id"])
    doc = next((d for d in job["manifest"]["documents"] if d["doc"] == q["doc"]), None)
    require(doc, "Document outside this batch.")
    with source_lock, closing(Source(doc["doc"], **source_options(doc))) as src:
        require(src.info["sha256"] == doc["source"]["sha256"], "Original changed.")
        if "archive_review" in doc["source"]:
            require(src.info == doc["source"], "Collection approval or evidence changed.")
        if q.get("page"):
            n = int(q["page"])
            require(1 <= n <= src.pages, "Page outside source.")
            if "box" in q or "view" in q:
                box = [int(x) for x in q.get("box", "").split(",")]
                require(len(box) == 4 and 0 <= box[0] < box[2] <= 1000
                        and 0 <= box[1] < box[3] <= 1000, "Invalid source region.")
                # Evidence always renders the full page before its crops.
                # MuPDF can sample a clipped scan differently on a cold page.
                src.render(n, [])
                data = src.render(n, box)
                require(evidence.digest(data) == q.get("view"), "Source view changed.")
                return data, "image/jpeg"
            return src.render(n, []), "image/jpeg"
        path = Path(src.info["source"])
        data = path.read_bytes()
        require(evidence.digest(data) == src.info["sha256"], "Original changed.")
        return data, "application/pdf" if src.pdf.is_pdf else "image/" + path.suffix[1:].replace("jpg","jpeg")


@lru_cache(maxsize=8)
def saved_direct(doc):
    with source_lock, closing(Source(doc)) as src:
        record, _ = archive.saved(src)
        return dict(initial=record["initial"], final=record["final"])


def unresolved(audits):
    # Even an excluded judgment must not disclose X/Y or an ordering.
    issues = []
    for phase, audit in audits.items():
        for key, item in audit.get("units", {}).items():
            if (item.get("final") is None and item.get("result") != "superseded"
                    and item.get("dispute_id", key) == key):
                pick = item.get("adjudication") or {}
                field = key.split("/")[1] if "/" in key else None
                issues.append(dict(phase=phase, field=field, reason=item.get("reason"), proof=pick.get("proof", [])))
    return issues


def display_review(review):
    """Older grouped rulings repeated member zero. Resolve known slots for display only."""
    result = {}
    for key, row in (review or {}).items():
        group = row.get("adjudication") or {}
        members = row.get("members")
        section, _, position = key.partition(":")
        if members and position.isdigit() and "a" in group and "b" in group:
            # Assembly uses the initial slots in ruling order, then allocates extra
            # slots consecutively for additional outputs (including reader B only).
            slots = group["a"]
            if int(position) not in slots:
                slots = slots + sorted(int(n) for k, v in review.items()
                                       if v.get("adjudication") == group and k.startswith(section + ":")
                                       and (n := k.partition(":")[2]).isdigit() and int(n) not in slots)
            offset = slots.index(int(position))
            row = dict(row, **bound_readings(group, members, offset))
        result[key] = row
    # Older saved results have only the generic link error. Trace the original
    # reader positions for display without altering stored decisions or outcomes.
    result = {key: dict(row) for key, row in result.items()}
    affected = {}
    for slot, refs in relationships(result).items():
        for ref in refs:
            affected.setdefault(ref, []).append(slot)
    for ref, slots in affected.items():
        result[ref]["affects"] = sorted(slots)
    return result


def scan_details(final):
    # Show only retrieved pixels. Searches can contain unverified personal
    # names and reader drafts, neither of which belongs in the Desk.
    scan = final["scan_search"]
    views = {}
    for query in scan["searches"]:
        for key, original in query["originals"].items():
            if original["box"]:
                views[key] = original
    pages = scan["pages"]
    usage = dict(reused=sum(p["via"] in ("collection", "desk", "catalogue") for p in pages),
                 processed=sum(p["via"] == "local" for p in pages),
                 unavailable=sum(p["via"] == "unavailable" for p in pages),
                 incremental_api_cost=0)  # Only Collection can authorize paid OCR.
    return dict(pages=pages, usage=usage, searches=len(scan["searches"]),
                requested=sum(q["requested"] for q in scan["searches"]),
                misses=sum(not q["matches"] for q in scan["searches"]), views=views)


def explain(final):
    """Project holds without changing the stored verdict, even for earlier Desk runs."""
    review, blocked = final["review"], dict(final.get("blocked") or {})
    no_decision = list(final.get("no_decision") or [])
    # The old assembler discarded valid agenda rows after a downstream hold.
    # Require a successful ruling or two error-free identical readings before
    # treating an older agenda block as coverage rather than failed evidence.
    if final.get("no_decision") is None:
        for key in list(blocked):
            if not key.startswith("agenda:") or key not in review:
                continue
            r = review[key]
            group = r.get("adjudication") or {}
            chosen = {"a":"initial", "b":"independent"}.get(group.get("choose"))
            a, b = r.get("initial"), r.get("independent")
            valid = (chosen and r.get(chosen) and not r[chosen].get("error") and not group.get("error")
                     or not group and a and b and not a.get("error") and not b.get("error")
                     and a.get("value") == b.get("value"))
            if valid and r.get("result") == "validation_incomplete":
                del blocked[key]
                r["coverage_only"] = True
                if not r.get("affects"):
                    no_decision.append(key)
    held = [key for key in blocked if key.startswith("items:") and key in review]
    causes = []
    refs = relationships(review)
    for key, reason in blocked.items():
        row = review.get(key, {})
        group = row.get("adjudication") or {}
        if key in held:
            # A failed ruling still counts locally even with a shared blocker.
            dependencies = row.get("blocked_by", refs.get(key,set()) & blocked.keys())
            if (dependencies and not group.get("error") and not row.get("unsupported")
                    and row.get("result") == "validation_incomplete" and
                    (row.get("candidate") or group.get("choose") in ("a","b") or
                     all(row.get(k) and not row[k].get("error") for k in ("initial","independent")))):
                continue
        affected = [k for k in held if k == key or key in refs.get(k, ())]
        causes.append(dict(unit=key, reason=reason, affected=affected))
    causes.sort(key=lambda c: (c["unit"] != "meeting", -len(c["affected"]),
                               c["unit"].partition(":")[0], int(c["unit"].partition(":")[2] or 0)))
    final.update(blocked=blocked, no_decision=no_decision, causes=causes)


def sign_conflicts(record):
    # A historical numeric field may conflict with the signed quotation. This
    # display warning never reassigns an occurrence or changes the stored value.
    amounts = [f for f in record.get("facts", []) if f.get("kind") == "amount" and f.get("number")]
    if not amounts:
        return []
    stored = {f["number"].lstrip("+") for f in amounts}
    conflicts = []
    for p in record.get("proof", []):
        for line in p["quote"].splitlines():
            for _, token, printed in money.tokens(evidence.normal(line)):
                number = token.replace(",", "").lstrip("+")
                opposite = number[1:] if number.startswith("-") else "-" + number
                if opposite in stored and number not in stored:
                    conflicts.append(dict(page=p["page"], printed=printed, stored=opposite))
    return conflicts


def failed_checks(root, doc):
    """Diagnose stored failed drafts against their own schema. Return no tool payloads."""
    checks = []
    with closing(read_db(root / "direct" / "ledger.sqlite3")) as db:
        for turn in db.execute("SELECT rid,role FROM turns WHERE doc=? AND state='failed'", (doc,)):
            if turn["role"] not in ("initial", "independent", "adjudication"):
                continue
            schema = None
            for kind, raw in db.execute("SELECT kind,raw FROM events WHERE rid=? AND kind IN ('input','tool') "
                                        "ORDER BY seq", (turn["rid"],)):
                event = json.loads(raw)
                if kind == "input":
                    schema = event.get("schema")
                elif schema and event.get("tool") == "check_draft":
                    checks.append(dict(role=turn["role"], issues=validation.diagnostics(event["arguments"], schema)))
    return checks


def document(root, job, d, rows):
    doc = d["doc"]
    pilot = job["id"] == HISTORY
    paired = job["manifest"]["spec"]["mode"] == "hebrew_pair"
    done = any(x["doc"] == doc for x in job["finished"])
    here = doc == job.get("current")
    status = "scored" if done and paired else "completed" if done else (
        job["state"] if here else "unrun")
    if done and not paired:
        entry = next(entry for entry in job["finished"] if entry["doc"] == doc)
        if any(v["status"] not in ("complete", "context") for v in entry["arms"].values()):
            status = "review"
    data = dict(doc=doc, title=d["title"], city=d["source"]["municipality"], pages=d["source"]["pages"],
                status=status, scores=None, issues=[], arms={}, costs={k: metrics(v) for k,v in rows.items()})
    if not done and not here:
        return data
    path = root / doc
    complete = not paired
    reference = {}
    if pilot:
        result = next((x for x in history()[2]["results"] if x["document"] == doc), None)
        if result:
            reference = result["reference"]
            data["scores"] = result["scores"]
            data["issues"] = unresolved({"reference": result["reference"], **result["assessments"]})
            complete = True
        elif (RUN / "unresolved.json").is_file():
            audit = archive.audit("unresolved")
            if audit["document"] == doc:
                reference = audit["reference"]
                data["issues"] = unresolved({"reference": reference, **audit["assessments"]})
                complete = all(k in audit["assessments"] for k in ("initial", "final"))
    elif paired:
        audits = {k: load(file) for k, file in (("reference", path / "reference.json"),
                  ("initial", path / "initial-assessment.json"), ("final", path / "final-assessment.json"))
                  if file.is_file()}
        reference = audits.get("reference", {})
        data["issues"] = unresolved(audits)
        complete = all(k in audits and not audits[k].get("issues") for k in ("initial", "final"))
        if complete and (path / "scores.json").is_file():
            data["scores"] = load(path / "scores.json")
            if any(v["verification"] is None for v in data["scores"].values()):
                data["status"] = "incomplete"
    if not complete:
        data["blind"] = True
        data["issues"] = unresolved({"reference": reference})
        return data
    data["reference"] = [dict(id=k, subject=v["final"]["subject"], proof=v["final"]["proof"],
                               operative=v["final"].get("operative"), withhold=v["final"].get("withhold",[]),
                               components=v["final"].get("components",[]), details=v["final"].get("details",[]),
                               disposition=v["final"]["disposition"], reason=v["reason"])
                         for k, v in reference.get("units", {}).items() if k != "doc" and v["final"]]
    if paired and not data["scores"]:
        data["status"] = "excluded" if data["issues"] else status
    direct_file = path / "direct.json"
    if pilot and rows["direct"]:
        try:
            data["arms"]["direct"] = saved_direct(doc)
        except (ValueError, OSError, KeyError, RuntimeError):
            data["warning"] = "The saved Codex answer could not be verified against the original."
    elif direct_file.is_file():
        saved = load(direct_file)
        # Earlier signed-in files predate persisted source metadata.
        if "source" in saved["final"]:
            require(saved["final"]["source"] == d["source"], "Candidate source mismatch.")
        data["arms"]["direct"] = saved
    api = root / "api" / doc
    if (api / "result.json").is_file():
        final = load(api / "result.json")
        stage = load(api / "initial.json") if (api / "initial.json").is_file() else {}
        initial = direct.drafts.initial_reading(stage) if stage.get("answer") else {}
        require(final["source"] == d["source"], "Candidate source mismatch.")
        if pilot and result:
            require(fingerprint([initial, final]) == result["bindings"]["api"], "API binding changed.")
        data["arms"]["api"] = dict(initial=initial, final=final)
    # Omit local paths, raw receipts, and all blind assignment information.
    for name, saved in data["arms"].items():
        final = saved["final"]
        # A historical answer can be cached. Keep its original shape and expose
        # only the fields required by the Desk.
        arm = data["arms"][name] = dict(initial={} if final.get("stages") else saved["initial"])
        arm["final"] = {k: final.get(k) for k in (
            "status", "records", "meeting", "review", "issues", "blocked", "failure", "stages",
            "investigations", "no_decision", "verification_only", "source_review")}
        # Early invitation results used a boolean for the two completed source checks.
        # Keep historical offline replay labels separate from live source review.
        if (final.get("verification_only") is True and final.get("status") == "context"
                and (final.get("stages") or {}).get("background_review", {}).get("complete")):
            arm["final"]["verification_only"] = None
        arm["final"]["source_coverage"] = [
            {k: c[k] for k in ("status", "reason", "questions", "proof")} for c in final.get("source_coverage", [])]
        arm["final"]["review"] = display_review(arm["final"]["review"])
        if final.get("scan_search"):
            arm["final"]["scan_search"] = scan_details(final)
        explain(arm["final"])
        if not final.get("stages") and final.get("records"):
            arm["final"]["records"] = [dict(record) for record in final["records"]]
            for record in arm["final"]["records"]:
                if warnings := sign_conflicts(record):
                    record["sign_warnings"] = warnings
    if not paired and not pilot and data["arms"].get("direct", {}).get("final", {}).get("failure"):
        data["arms"]["direct"]["final"]["failed_checks"] = failed_checks(root, doc)
    if paired:
        doc_unit = reference.get("units",{}).get("doc",{})
        kind = (doc_unit.get("final") or {}).get("kind")
        if (path / "measurements.json").is_file() and not pilot:
            data["measurements"] = load(path / "measurements.json")
        else:
            data["measurements"] = {arm:{stage:scoring.inventory(output,stage,kind)
                                         for stage,output in values.items()}
                                    for arm,values in data["arms"].items()}
    return data


def details(manager, key):
    root, job = locate(manager, key)
    costs = history()[1] if key == HISTORY else live_rows(root)
    result = summary(job, costs)
    result["documents"] = []
    result["activity"] = list(job.get("activity", []))
    if key == HISTORY:
        recovery = history()[2].get("recovery")
        changes = []
        while recovery:
            changes.append(recovery["change"])
            recovery = recovery.get("previous")
        result["recovery"] = changes[::-1]
    for d in job["manifest"]["documents"]:
        rows = {k: [r for r in v if r["document"] == d["doc"]] for k, v in costs.items()}
        result["documents"].append(document(root, job, d, rows))
        for arm, items in rows.items():
            for item in items:
                result["activity"].append(dict(doc=d["doc"], arm=arm, role=item["role"],
                                               state=item["state"], **metrics([item])))
    return result
