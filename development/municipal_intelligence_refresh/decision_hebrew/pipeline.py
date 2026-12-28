"""The comparison entry point. API objects are injected so offline tests cannot spend."""
from contextlib import closing
import json
import os
import re

from . import contract, findings as F, scan_search, validation
from .evidence import ADDRESS, Evidence, address, batches, HERE, TAXONOMY, WORK, Source, digest, encode, require, unique_fields
from .responses import event

MAX_TURNS = 32
MAX_CALLS = 96
MAX_CALLS_PER_TURN = 8
MAX_SECONDS = 1800


def version():
    files = sorted(HERE.glob("*.py"))
    files.extend(scan_search.COLLECTION / f for f in ("local_ocr.py", "ocr_worker.py", "api_retry.py")
                 if (scan_search.COLLECTION / f).is_file())
    return digest(encode([TAXONOMY, [(p.name, digest(p.read_bytes())) for p in files
                                     if not p.name.startswith("test_")]]).encode())


def save(folder, name, value):
    temp = folder / ("." + name + ".tmp")
    with temp.open("w", encoding="utf8") as out:
        json.dump(value, out, ensure_ascii=False, allow_nan=False, indent=2)
        out.flush()
        os.fsync(out.fileno())
    temp.replace(folder / (name + ".json"))


def api_call(source, ledger, role, turn, body, evidence):
    reply = ledger.send(source.info["document"], role, turn, body)
    require(not reply.get("previous_response_id") and not reply.get("store"), "Unexpected stored conversation")
    if reply["status"] != "completed" or reply.get("error"):
        detail = reply.get("incomplete_details") or reply.get("error") or {}
        reason = detail.get("reason") or detail.get("code") or reply["status"]
        raise ValueError("Responses API did not complete the request · " +
                         (reason if re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", str(reason)) else "provider error"))
    rid = reply["metadata"]["decision_request"]
    require(reply["usage"]["output_tokens"] <= body["max_output_tokens"] and not ledger.db.execute(
        "SELECT 1 FROM requests WHERE cost>held").fetchone(), "Provider usage exceeded the reservation")
    output = reply["output"]
    require(all(o["type"] in ("message", "reasoning") for o in output), "Unexpected provider operation")
    messages = [p for o in output if o["type"] == "message" for p in o["content"]]
    require(not any(p["type"] == "refusal" for p in messages), "Provider refused this reading")
    require(len(messages) == 1 and messages[0]["type"] == "output_text", "Missing or ambiguous structured answer")
    answer = json.loads(messages[0]["text"], object_pairs_hook=unique_fields)
    ledger.record_views(rid, [dict(tool="delivery", arguments=dict(pages=evidence.pages),
                                   pages=evidence.pages, images=len(evidence.views), result=hash_value(evidence.views))])
    stage = dict(response=reply["id"], answer=answer, request=hash_value(body), views=evidence.views)
    ledger.seal(rid, stage)
    return stage


def hash_value(obj):
    return digest(encode(obj).encode())


def context(source, assigned):
    return set(assigned) | {1, max(1, assigned[0]-1), min(source.pages, assigned[-1]+1)}


def supported_views(rows):
    return {ref for row in rows.values() for ref in row["sites"] if ".region" in ref or ".zoom" in ref}


def referenced_sites(value):
    if isinstance(value, dict):
        for k,v in value.items():
            if k == "refs" and isinstance(v,list):
                yield from (r for r in v if isinstance(r,str) and ADDRESS.fullmatch(r))
            elif k in ("at","basis") and isinstance(v,str) and ADDRESS.fullmatch(v):
                yield v
            else:
                yield from referenced_sites(v)
    elif isinstance(value, list):
        for item in value:
            yield from referenced_sites(item)


def followup(source, refs, pages, issues):
    regions = set()
    for ref in refs:
        try:
            page, match = address(ref)
            require(1 <= page <= source.pages, "Page outside original")
            if match[2] and match[2].startswith("zoom"):
                scan_search.box(source, page, int(match[2][4:]))
            pages.add(page)
            if match[2]:
                regions.add(ref)
        except ValueError:
            issues.append("Invalid requested view")
    require(len(pages) <= 16 and len(regions) <= 9, "Focused evidence exceeds the view limit")
    return regions


def collect(rows, answer, evidence, batch, targets, issues):
    failed = {}
    for raw in answer:
        key = raw.get("id") if isinstance(raw, dict) else None
        section = F.SECTIONS.get(raw.get("kind")) if isinstance(raw, dict) and isinstance(raw.get("kind"), str) else None
        if not section or not isinstance(key, str) or not key.strip():
            issues.append("Unidentified finding")
            continue
        if key in rows and (key not in targets or key in failed or "previous" in rows[key]):
            if targets and rows[key]["raw"] == raw:
                continue
            rows[key]["error"] = "Conflicting or duplicated finding ID"
            continue
        if key in rows and rows[key]["section"] != section:
            rows[key]["error"] = "Correction changed finding identity"
            continue
        previous = rows.get(key)
        entry = rows[key] = dict(raw=raw, value=None, sites={}, error=None, section=section, batch=batch)
        if previous:
            entry["previous"] = previous["raw"]
        try:
            entry["value"], entry["sites"] = F.project(raw, evidence)
        except ValueError as exc:
            entry["error"] = str(exc)
            failed[key] = str(exc)
    return failed


def resolve(rows, answer, evidence, rulings, issues):
    pending = dict.fromkeys(rows, "Missing adjudication")
    seen = set()
    for raw in answer:
        try:
            ruling = F.verify(raw, rows, evidence)
            require(not seen.intersection(ruling["members"]), "Repeated adjudication")
        except ValueError as exc:
            members = raw.get("members") if isinstance(raw, dict) else None
            if not isinstance(members, list) or not members or not all(isinstance(k, str) and k in rows for k in members):
                issues.append("Unidentified source ruling")
                continue
            for k in members:
                if k in seen:
                    rows[k]["error"] = "Conflicting adjudication"
                    issues.append("Conflicting adjudication")
                else:
                    pending[k] = str(exc)
            continue
        rulings.append(ruling)
        seen.update(ruling["members"])
        for key in ruling["members"]:
            pending.pop(key)
    return pending


def coverage(review, evidence, questions):
    """The source reviewer decides whether a limitation changes the recorded decisions."""
    validation.structure(review, F.COVERAGE)
    validation.hebrew(review["reason"])
    require(review["refs"], "coverage.refs · נדרשות ראיות לקביעת הכיסוי")
    sites = [evidence.resolve(ref) for ref in review["refs"]]
    return dict(review, questions=questions, proof=[F.proof(s) for s in sites], locations=sites)


def public_source(source):
    if getattr(source, "archive_review", None):
        return {k:source.info[k] for k in ("document", "municipality", "sha256", "pages")}
    return {k:v for k,v in source.info.items() if k != "source"}


def read_once(source, send, receipts, role, turn, packet, evidence):
    body = F.request(role, packet, evidence)
    require(sum(len(c["text"]) for c in F.user_content(body) if c["type"]=="input_text") <= 300000,
            "Evidence exceeds the safe request size. No pages omitted.")
    if getattr(source, "archive_review", None):
        source.recheck_archive()
    result = send(role, turn, body, evidence)
    require(result["response"] and result["response"] not in receipts and result["views"] == evidence.views
            and result["request"] == hash_value(body), "Reused or mismatched source receipt")
    receipts.add(result["response"])
    return result


def review_original(source, send, progress, persist, receipts):
    """Verify the Collection grant blind, before either reader can extract decisions."""
    grant = source.archive_review
    role = "source_review"
    progress["visibility"][role] = "source"
    state = progress["stages"][role] = dict(requests=0, pages=0, findings=0, complete=False)
    pages = set(grant["pages"])
    if source.pages <= 3:
        pages.update(source.text)
    regions, trace = set(), []
    for turn in range(2):
        evidence = Evidence(source, pages, regions)
        packet = dict(source=public_source(source), assigned=sorted(pages), final_view=bool(turn))
        result = read_once(source, send, receipts, role, turn, packet, evidence)
        trace.append(result)
        state.update(requests=len(trace), pages=len(pages))
        answer = result["answer"]
        validation.structure(answer, F.SOURCE_REVIEW)
        if turn or not answer["inspect"]:
            break
        regions = followup(source, answer["inspect"], pages, progress["issues"])
    check = progress[role] = dict(confirmed=False, issuer=answer["issuer"], reason=answer["reason"])
    try:
        require(not answer["inspect"] and answer["matches_target"] and (answer["issuer"] or "").strip()
                and answer["reason"].strip() and answer["date"], "Issuer or governing date unconfirmed.")
        date = F.day(answer["date"], evidence.resolve)
        check.update(date=date, at=answer["date"]["at"])
        # Compare using Collection's date vocabulary, retaining the more specific
        # finding for final admission. A planned date is never an actual meeting.
        basis = "meeting" if date["role"] == "scheduled" else date["role"]
        require(basis == grant["role"] and date["value"] == grant["value"],
                "Date or its role differs from Collection review. Check the original.")
        check["confirmed"] = True
        state.update(complete=True, findings=1)
    except ValueError as exc:
        progress["issues"].append(str(exc))
    persist(role, dict(trace=trace, answer=check))
    progress["status"] = "validation_incomplete" if check["confirmed"] else "needs_review"
    persist("result", progress)
    return check["confirmed"]


def run_role(source, role, send, persist, progress, receipts, proposals=None):
    """A primary and at most one focused response per window, replayed from local receipts."""
    judge = role == "adjudication"
    rows, rulings, trace, covered, issues = {}, [], [], set(), []
    schedule = batches(source)
    assigned_rows = {}
    stage = dict(trace=trace, issues=issues)
    state = progress["stages"][role] = dict(requests=0, pages=0, findings=0, complete=False)
    for batch, assigned in enumerate(schedule):
        if judge:
            assigned_rows = {k:e for k,e in proposals.items() if e["batch"] == batch}
        pages = context(source, assigned)
        regions = supported_views(assigned_rows)
        for entry in assigned_rows.values():
            pages.update(site["page"] for site in entry["sites"].values())
        scan = progress.get("scan_search")
        searchable = [r["page"] for r in scan["pages"] if r["lines"]] if scan else []
        lookups = []
        if judge and searchable:
            lookups = scan_search.search(source, scan_search.corroborate(assigned_rows), pages, regions, limit=3)
        targets, scope_error, missing = {}, None, []
        for attempt in range(2):
            evidence = Evidence(source, pages, regions)
            packet = dict(source=public_source(source), assigned=assigned)
            if searchable:
                packet["scan_search"] = dict(pages=searchable, results=lookups)
            if len(schedule) > 1:
                # Earlier titles preserve link targets without sharing the other reader's work.
                known = proposals if judge else rows
                packet["continuity"] = {k:e["raw"].get("title") or e["raw"].get("subject") or e["section"]
                                        for k,e in known.items() if e["batch"] < batch}
            if judge:
                packet["proposals"] = {}
                packet["reader_questions"] = [q["text"] for q in progress["reader_questions"] if q["batch"] == batch]
                for key, entry in assigned_rows.items():
                    claim = dict(finding=entry["raw"], problem=entry["error"] or (entry["value"] or {}).get("gaps") or None)
                    # A text citation can require an independent image check (RTL
                    # signs and repeated amounts). The reviewer needs that address.
                    visual = [ref for ref, site in entry["sites"].items() if site["source"] == "visual"
                              and ref not in entry["raw"]["refs"]]
                    if visual:
                        claim["verify_images"] = visual
                    if "previous" in entry:
                        claim["previous"] = entry["previous"]
                    packet["proposals"][key] = claim
            if attempt:
                packet["assigned"] = sorted(pages)
                packet["focus"] = dict(questions=questions, problems=targets)
                if judge:
                    packet["focus"]["coverage"] = reply.get("coverage")
                    packet["focus"]["rulings"] = [r for r in reply["rulings"]
                                                   if any(k in targets for k in r["members"])]
                else:
                    packet["focus"]["findings"] = [rows[k]["raw"] for k in targets]
                    if missing:
                        packet["focus"]["missing"] = missing
                        packet["focus"]["agenda"] = [e["raw"] for e in rows.values() if e["section"] == "agenda"]
            result = read_once(source, send, receipts, role, len(trace), packet, evidence)
            if searchable:
                for lookup in lookups:
                    scan["searches"].append(dict(lookup, role=role, turn=len(trace),
                        requested=bool(attempt and "term" in lookup),
                        originals={k:evidence.views[k] for k in lookup["views"]}))
            trace.append(result)
            reply = result["answer"]
            require(isinstance(reply, dict), "Missing structured findings")
            payload = {"rulings", "coverage"} if judge else F.GROUPS
            extras = F.FOLLOWUP if judge else dict(F.FOLLOWUP, questions=F.REFS)
            validation.structure({k:v for k,v in reply.items() if k not in payload}, contract.obj(**extras))
            covered.update(assigned)
            if judge:
                require(isinstance(reply.get("rulings"),list), "Missing source rulings")
                failed = resolve(assigned_rows, reply["rulings"], evidence, rulings, issues)
                if not attempt and reply["inspect"]:
                    for ruling in rulings[:]:
                        if ruling["keep"] == "unresolved" and set(ruling["members"]) <= assigned_rows.keys():
                            rulings.remove(ruling)
                            failed.update(dict.fromkeys(ruling["members"], ruling["reason"]))
                try:
                    scope = coverage(reply.get("coverage"), evidence, packet["reader_questions"])
                    scope_error = None
                except ValueError as exc:
                    scope_error = "coverage · " + str(exc)
                questions = [scope_error] if scope_error else []
            else:
                questions = reply["questions"]
                failed = collect(rows, F.findings(reply), evidence, batch, targets, issues)
                if not attempt:
                    for key, problem in F.agenda_feedback(rows, batch).items():
                        failed.setdefault(key, problem)
                    if batch == 0 and not any(e["section"] == "meeting" for e in rows.values()):
                        missing.append("meetings · בדוק את זהות המסמך ומועדו ורשום ממצא מסמך.")
                    if len(schedule) == 1 and not any(e["section"] == "items" for e in rows.values()) and any(
                            e["raw"].get("outcome") == "action" for e in rows.values()):
                        missing.append("decisions · נרשמו נושאים עם הכרעה בלי החלטות. חזור למקור ורשום כל החלטה שנתמכת.")
                if reply["inspect"]:
                    for key, entry in rows.items():
                        if entry["batch"] == batch and entry["raw"].get("uncertainty"):
                            failed.setdefault(key, entry["raw"]["uncertainty"])
                    if not failed and searchable:
                        failed = {k:"בדוק שוב בהגדלות. החזר רק תיקון נחוץ."
                                  for k,e in rows.items() if e["batch"] == batch and
                                  e["section"] in ("meeting","items")}
                for key in targets:
                    if rows[key]["error"]:
                        failed[key] = rows[key]["error"]
            for key in reply["withdraw"]:
                known = proposals if judge else rows
                if key in known:
                    known[key]["error"] = "Withdrawn after contradictory evidence"
                else:
                    issues.append("Unknown withdrawal")
            state.update(requests=len(trace), pages=len(covered), findings=len(rulings) if judge else len(rows))
            persist(role, stage)
            persist("result", progress)
            if attempt or not (failed or reply["inspect"] or scope_error or missing):
                if judge:
                    if scope_error:
                        issues.extend([scope_error, *packet["reader_questions"]])
                    else:
                        progress["source_coverage"].append(dict(scope, assigned=assigned))
                        if scope["status"] == "incomplete":
                            issues.append(scope["reason"])
                else:
                    for question in questions:
                        progress["reader_questions"].append(dict(text=question, role=role, batch=batch))
                        stage.setdefault("questions", []).append(question)
                if reply["inspect"]:
                    issues.append("Additional evidence still required")
                if judge:
                    issues.extend(key + " · " + error for key,error in failed.items())
                break
            targets = failed
            if judge:
                assigned_rows = {k:assigned_rows[k] for k in targets}
            # Requests are stateless. Narrow the work, not the original evidence.
            # A rejected finding can have no projected sites at all.
            pages = set(evidence.pages)
            refs = [r for r in reply["inspect"] if not r.startswith("find:")]
            for key in targets:
                refs.extend(referenced_sites((assigned_rows if judge else rows)[key]["raw"]))
            # The settled rulings keep their own immutable views. Carrying
            # unrelated crops forward can exhaust the next search's budget.
            if judge and searchable:
                refs.extend(supported_views(assigned_rows))
            else:
                refs.extend(regions)
            regions = followup(source, refs, pages, issues)
            if searchable:
                terms = [r[5:] for r in reply["inspect"] if r.startswith("find:")]
                lookups = scan_search.search(source, terms, pages, regions)
                lookups.extend(scan_search.row_context(source, reply["inspect"], regions))
    require(covered == set(source.text), "Incomplete original coverage")
    state["complete"] = True
    if judge:
        stage["answer"] = rulings
    else:
        F.positions(rows)
        stage["answer"] = F.reading(rows, sorted(covered))
        stage["answer"]["complete"] &= not (issues or stage.get("questions"))
    persist(role, stage)
    progress["issues"].extend(issues)
    return rows, stage["answer"]


def extract(source, send, progress, persist):
    progress.update(status="validation_not_run", stages={}, human_review=False, records=[], issues=[],
                    reader_questions=[], source_coverage=[],
                    visibility=dict(initial="source", independent="source", adjudication="source_and_proposals"))
    if scan := scan_search.summary(source):
        progress["scan_search"] = scan
    receipts, proposals = set(), {}
    role = "initial"
    try:
        if getattr(source, "archive_review", None):
            role = "source_review"
            if not review_original(source, send, progress, persist, receipts):
                return {}, progress
        for prefix, role in (("A", "initial"), ("B", "independent")):
            rows, answer = run_role(source, role, send, persist, progress, receipts)
            if role == "initial":
                initial = answer
            proposals.update({prefix+"."+key:e for key,e in rows.items()})
            progress["status"] = "validation_incomplete"
            persist("result", progress)
        role = "adjudication"
        _, rulings = run_role(source, role, send, persist, progress, receipts, proposals)
        if getattr(source, "archive_review", None):
            source.recheck_archive()
        progress.update(F.finish(source, proposals, rulings, progress["issues"],
                                 source_review=progress.get("source_review")))
    except (KeyboardInterrupt, Exception) as exc:
        message = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else type(exc).__name__
        if isinstance(exc, (TimeoutError, ConnectionError)):
            message = "Provider connection interrupted. Check the ledger before resuming."
        if "sk-" in message:
            message = "Provider request failed. Check access and the usage ledger."
        progress.update(stopped_at=role, failure=message[:300])
        persist("result", progress)
        raise
    persist("result", progress)
    return initial, progress


def bind(source, db):
    """Both providers pin their own source, version and original identity."""
    doc = source.info["document"]
    binding = (doc, encode(source.info), version())
    with db:
        duplicate = db.execute("""SELECT doc FROM documents WHERE doc<>? AND
            json_extract(provenance,'$.municipality')=? AND json_extract(provenance,'$.sha256')=?""",
            (doc, source.info["municipality"], source.info["sha256"])).fetchone()
        if duplicate:
            raise ValueError("Identical original already assigned to " + duplicate["doc"])
        db.execute("INSERT OR IGNORE INTO documents VALUES(?,?,?)", binding)
        row = db.execute("SELECT * FROM documents WHERE doc=?", (doc,)).fetchone()
        require(tuple(row) == binding, "Changed source, catalogue text, renderer or workflow")
    scan_search.pin(source, db)
    return binding[2]


def run_document(source, ledger, folder):
    """One pass per role, reconstructed only from durable responses on resume."""
    doc, db = source.info["document"], ledger.db
    engine = bind(source, db)
    folder.mkdir(exist_ok=True, mode=0o700)
    progress = dict(source=source.info, version=engine, method="independent_api_source_review")

    def persist(name, data):
        save(folder, name, data)
        if name in ("initial", "independent", "adjudication"):
            progress[name] = str(folder / (name + ".json"))

    def ask(role, turn, body, evidence):
        return api_call(source, ledger, role, turn, body, evidence)

    try:
        _, result = extract(source, ask, progress, persist)
        return result
    except (KeyboardInterrupt, Exception) as exc:
        event(db, None, "interruption", encode([doc, progress.get("stopped_at"), type(exc).__name__]))
        raise


def run(documents, ledger, workspace=WORK, load=Source):
    for doc in dict.fromkeys(documents):
        folder = workspace / digest(doc.encode())[:32]
        try:
            with closing(load(doc)) as source:
                source.scan_work = workspace
                result = run_document(source, ledger, folder)
            yield dict(document=doc, status=result["status"], decisions=len(result["records"]),
                       result=str(folder / "result.json"))
        except Exception as exc:
            failure = dict(document=doc, status="failed", error=type(exc).__name__ + " " + str(exc)[:300])
            if (folder / "result.json").exists():
                failure["saved_result"] = str(folder / "result.json")
            event(ledger.db, None, "failure", encode(failure))
            yield failure
