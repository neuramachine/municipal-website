"""Private, source-scoped transfer from the existing English register. No inference."""
import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from urllib.parse import urlsplit

import desk_scope as scope
from desk_scope import fingerprint
import pipeline
import store
from store import dump, require, sha

FORMAT = "decision-desk.verified-source.v1"
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, sqlite3.Error)
FACT_FIELDS = ("kind role value proof component unit owner subject link yes no abstain total unanimous "
               "number currency scale period vat stage group part column header_proof basis basis_column").split()


def admission(db, key):
    d = store.get(db, key)
    fields = ("city", "doc", "sha", "rules", "kind", "physical", "manifest", "meeting", "summary")
    result = {k: d[k] for k in fields}
    for table, order in (("jobs", "stage,first"), ("readings", "page"), ("verdicts", "phase,unit"),
                         ("records", "position")):
        condition = " and state='accepted'" if table == "jobs" else ""
        result[table] = [dict(r) for r in db.execute(
            f"select * from {table} where key=?{condition} order by {order}", (key,))]
    return fingerprint(result)


def seal(db, key):
    """Bind the accepted evidence inside the original submit transaction, never on export."""
    record = store.single_source(db)
    require(record["key"] == key, "Different selection")
    evidence = dict(admitted=store.now(), digest=admission(db, key), grant=fingerprint(record["grant"]),
                    prior=fingerprint(record["previous"]))
    db.execute("insert into meta values('register_seal',?)", (dump(evidence),))


def verify_packets(db, work, record, d, *, translations_only=False):
    if record["paths"].get("research"):
        import agent_desk
        return agent_desk.verify(db, work, d)[0]
    en = pipeline.english(db, d)
    jobs = {}
    for j in db.execute("select * from jobs where state='accepted'"):
        if translations_only and not j["stage"].endswith("read"):
            continue
        packet = json.loads(j["packet"])
        folder = work / "packets" / j["token"]
        require(packet == json.loads((folder / "request.json").read_bytes())
                and packet["task"] == j["stage"], "Changed assignment")
        if "publication" in packet:
            require(pipeline.publisher.evidence(db, d) == packet["publication"], "Changed publisher evidence")
        if j["stage"].endswith("read") and db.execute(
                "select 1 from batch_steps where token=?", (j["token"],)).fetchone():
            from batches import parse_saved
            raw = (folder / "provider.txt").read_bytes().decode()
            require(parse_saved(db, d, packet, raw) == j["response"] == (folder / "reply.json").read_text(),
                    "Translation submission changed")
        if j["stage"].endswith("extract"):
            require(all((folder / f"{n}.txt").read_text() == text for n, text in en.items()),
                    "Changed translation evidence")
            require(record["synthetic"] or "passages" in packet, "Missing passage contract")
            if "passages" in packet:
                submitted, = db.execute("select raw from attempts where token=? and error is null",
                                        (j["token"],)).fetchall()
                raw = json.loads(submitted[0])["assembly"].get("manual_submission", submitted[0])
                require(pipeline.assemble_submission(db, d, packet, raw, folder) == j["response"] == submitted[0],
                        "Passage assembly changed")
            elif "citation_normalizations" in json.loads(j["response"]):
                from batches import parse_saved
                raw = (folder / "provider.txt").read_bytes().decode()
                require(parse_saved(db, d, packet, raw) == j["response"] == (folder / "reply.json").read_text(),
                        "Citation normalization no longer matches the submitted response")
        jobs[j["token"]] = fingerprint([packet, j["response"]])
    return jobs


def verify_register(db, work, record, d):
    require(d["stage"] == "done" and d["kind"] == "original" and d["rules"] == store.RULES == pipeline.RULES,
            "Current English register verification incomplete")
    require(not db.execute("select 1 from issues where blocking and closed is null").fetchone(),
            "Unresolved blocking issue")
    require(not scope.busy(db), "Open work or unresolved reservation")
    saved = db.execute("select value from meta where name='register_seal'").fetchone()
    require(saved, "Missing admission evidence")
    evidence = json.loads(saved[0])
    require(evidence["digest"] == admission(db, d["key"]) and evidence["grant"] == fingerprint(record["grant"])
            and evidence["prior"] == fingerprint(record["previous"]),
            "Register revision, review or authorization changed")
    report = pipeline.audit(db, work)
    require(not report["errors"] and report["checked_files"] == 1
            and not report["earlier_contract_sources_excluded_from_export"],
            "Register integrity audit failed " + dump(report["errors"]))
    jobs = verify_packets(db, work, record, d)
    checks = []
    for v in pipeline.resolution_log(db):
        require(v["result"] in ("confirmed", "corrected") and v["final"] and v["reason"],
                "Unresolved review or adjudication")
        require(v["initial_token"] != v["independent_token"], "Missing independent check")
        if v["phase"] in ("source", "meeting"):
            require(v["final"] == ("original" if v["phase"] == "source" else json.loads(d["meeting"])),
                    "Source or meeting verdict mismatch")
        adjudication = v["adjudication"]
        checks.append(dict(phase=v["phase"], unit=v["unit"], result=v["result"],
                           initial=jobs[v["initial_token"]], independent=jobs[v["independent_token"]],
                           adjudication=jobs[v["token"]] if adjudication else None,
                           uncertainty=adjudication["uncertainty"] if adjudication else None,
                           verdict=fingerprint(v["final"])))
    require({r["phase"] for r in checks} >= {"source", "page", "meeting", "item"},
            "Required review missing")
    return evidence, checks, report


def outcomes(db, record, d, revision):
    decisions, seen = [], set()
    for r in db.execute("select * from records order by position"):
        it = json.loads(r["data"])
        require(r["id"] == f"{d['key']}-{r['position']}" and r["key"] == d["key"],
                "Unexpected decision identity")
        proof = [dict(page=x["page"], english_quote=x["quote"]) for x in it["proof"]]
        facts = [{k: f[k] for k in (*FACT_FIELDS, "function", "subject_column") if k in f} for f in it["facts"]]
        locator = fingerprint([it["authority"], it["ref"], it["type"], it.get("anchor") or sorted(
            (p["page"], " ".join(p["english_quote"].split())) for p in proof)])
        require(locator not in seen, "Possible duplicate outcomes require reconciliation")
        seen.add(locator)
        links = [l for l in record["links"] if l["id"] == r["id"]]
        item = dict(register_id=r["id"], sequence=r["position"], revision=fingerprint([revision, r["data"], links]),
                    resident_id=None, relationships=links, evidence_locator=locator,
                    date_role=it["date_role"], action_date=it["action_date"], decision_day=r["day"],
                    authority=it["authority"], reference=it["ref"], subject=it["title"],
                    topics=it["topics"], outcome=it["type"], content=it["summary"],
                    facts=facts, limitations=it["gaps"], proof=proof)
        if "operative" in it:
            item.update(scope=it["scope"], operative=it["operative"])
        if "anchor" in it:
            item.update({k: it[k] for k in ("anchor", "evidence_ids", "evidence_roles", "table",
                                            "depends", "reference_proofs")})
        if "regions" in it:
            item["regions"] = it["regions"]
            item["recorded_by"] = it.get("recorded_by")
        decisions.append(item)
    return decisions


def payload(db, work):
    record, d = scope.selected(db)
    current = scope.check_active(db, d)
    source = current["source"]
    evidence, checks, audit = verify_register(db, work, record, d)
    meeting = json.loads(d["meeting"])
    require(meeting["date"] and meeting["date_context"]["role"] == "meeting",
            "No verified actual meeting date")
    date = source["review"]["dates"].get("meeting")
    require(not date or date == meeting["date"], "Meeting date conflicts with source review")
    revision = fingerprint([record["binding"], evidence["digest"]])
    items = outcomes(db, record, d, revision)
    require(len(items) == audit["checked_outcomes"], "Unverified decisions")
    translations = dict(db.execute("select page,digest from readings"))
    pages = [dict(page=p["page"], image_sha256=p["image_sha"], text_sha256=p["text_sha"],
                  reviewed_english_sha256=translations[p["page"]])
             for p in pipeline.manifest(d, work, True)["pages"]]
    address = scope.public_url(current["url"])
    publisher = dict(name=source["review"]["publisher"], host=urlsplit(address).hostname,
                     url=address, url_digest=fingerprint(current["url"]),
                     identity_digest=source["publisher"], urls=sorted({scope.public_url(u) for u in current["urls"]}))
    origin = dict(doc=d["doc"], sha256=d["sha"], publisher=publisher, archive=source["archive"],
                  review=source["review"], aliases=current["aliases"], citations=source["citations"],
                  provenance=fingerprint([current["aliases"], current["urls"]]), input_binding=record["binding"],
                  evidence_digest=source["evidence"], manifest=d["manifest"], physical_pages=pages)
    ai = all(db.execute("select 1 from batch_steps where provider='codex' and token=? and input is not null",
                        (r[0],)).fetchone() for r in db.execute("select token from jobs where state='accepted'"))
    verification = dict(**source["contract"], version="1.1", status="verified",
                        method="synthetic" if record["synthetic"] else "independent AI (Codex)" if ai
                        else "independent register review, reviewer type unverified",
                        human_review="not_documented", checks=checks, blocking_issues=[],
                        audit=dict(status="passed", files=1, pages=audit["rendered_pages"], decisions=len(items)))
    verification["evidence_review"] = json.loads(db.execute(
        "select packet from jobs where stage='extract' and state='accepted'").fetchone()[0])["evidence_review"]
    if record["paths"].get("research"):
        verification["method"] = "synthetic" if record["synthetic"] else "independent AI (Codex)"
    rights = dict(archive=source["access"], source_review=True, semantic_processing=True,
                  authorization_digest=evidence["grant"], restrictions="private_register_only",
                  evidence_available=True, website_use=False, resident_display=False, search=False,
                  generated_answers=False, publication=False, deployment=False)
    result = dict(format=FORMAT, private=True, synthetic=record["synthetic"], municipality=source["municipality"],
                  source=origin, processing_revision=revision, prior_processing=record["previous"], created_from=evidence,
                  meeting={k: meeting.get(k) for k in ("authority", "number", "meeting_type", "date", "date_context")},
                  coverage=d["summary"], decisions=items, verification=verification, permissions=rights)
    if "authority_proof" in meeting:
        result["meeting"]["authority_proof"] = meeting["authority_proof"]
    raw = dump(result)
    require(not any(str(p) in raw for p in (work, store.ROOT, d["path"]))
            and not re.search(r"(?i)(?:file://|/(?:Users|home|private|tmp|var)/|sk-[\w-]{12,}|"
                              r"bearer\s+\S+|(?:password|api[_-]?key|access_token|signature)=)", raw),
            "Sensitive content in transfer. Review evidence.")
    return result


def canonical(db, work):
    data = payload(db, work)
    require(data["decisions"], "Verified source has no register decisions")
    return (dump(data) + "\n").encode()


@contextmanager
def workspace(work, *, write=False):
    path = work / "desk.sqlite3"
    marker = work / ".single-source"
    require(work.is_absolute() and marker.is_file() and path.is_file() and not path.is_symlink(),
            "Expected complete isolated selection")
    with (store.connect(work) if write else closing(store.read_db(path))) as db:
        if not write:
            db.execute("begin")
        record, _ = scope.selected(db)
        require(marker.read_text() == record["binding"], "Selection changed")
        yield db


def verify_file(file, work, raw):
    digest = sha(raw)
    require(file == work / "exports" / (digest + ".json") and not file.is_symlink()
            and not file.parent.is_symlink() and file.read_bytes() == raw,
            "Wrong, stale or corrupted decision export")
    return dict(valid=True, format=FORMAT, sha256=digest, file=str(file),
                synthetic=json.loads(raw)["synthetic"])


def validate(work, file):
    """A read-only validity check for this import. Never trust a historical file in isolation."""
    with workspace(work) as db:
        version = db.execute("pragma data_version").fetchone()[0]
        raw = canonical(db, work)
        result = verify_file(file, work, raw)
        require(raw == canonical(db, work), "Inputs changed during validation")
        db.rollback()
        require(db.execute("pragma data_version").fetchone()[0] == version, "Desk changed during validation")
        return result


def export(work):
    with workspace(work, write=True) as db, db:
        db.execute("begin immediate")
        raw = canonical(db, work)
        folder = work / "exports"
        folder.mkdir(mode=0o700, exist_ok=True)
        require(not folder.is_symlink(), "Invalid export directory")
        target = folder / (sha(raw) + ".json")
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".pending-") as temp:
            temp.write(raw)
            temp.flush()
            os.fsync(temp.fileno())
            os.fchmod(temp.fileno(), 0o400)
            require(raw == canonical(db, work), "Inputs changed during export")
            created = False
            try:
                try:
                    os.link(temp.name, target)
                    created = True
                except FileExistsError:
                    pass
                result = verify_file(target, work, raw)
                require(raw == canonical(db, work), "Inputs changed during export")
                return result
            except BaseException:
                if created:
                    target.unlink(missing_ok=True)
                raise


def preview(current, paths=None):
    s = current["source"]
    result = dict(discovered=True, selected=False, municipality=s["municipality"], doc=s["doc"], sha256=s["sha256"],
                binding=current["binding"], archive=s["access"], source_review=s["review"], pages=s["pages"],
                arrival=current["arrival"], relevance=s["relevance"], eligible_for_selection=not s["reason"],
                prior_website_evidence=any(c["evidence_aliases"] for c in s["citations"]),
                source_qualification_permitted=not s["reason"] and s["access"] == "review",
                semantic_processing_authorized=False, original_bytes_checked=False, editions=s["editions"],
                citations=s["citations"], reason=s["reason"] or "Additional owner permission required")
    if s.get("edition_review"):
        result["edition_review"] = s["edition_review"]
    if paths:
        key = fingerprint([s["municipality"]["desk"], s["sha256"]])[:24]
        log = scope.selection_log(paths, key)
        if log.exists() and log.stat().st_size:
            prior, binding = json.loads(log.read_text().splitlines()[-1])
            result.update(selected=True, prior_workspace=prior, selected_binding=binding,
                          eligible_for_selection=False, semantic_processing_authorized=None,
                          reason=s["reason"] or "Already selected. Use status for live authorization and reuse.")
    return result


def status(work):
    with workspace(work) as db:
        record, d = scope.selected(db)
        selected = record["selected"]
        result = dict(preview(selected), selected=True, stage=d["stage"], processing_started=d["stage"] != "inbox",
                      processing_completed=d["stage"] in ("done", "context"), register_admitted=False,
                      export_eligible=False, source_qualification_permitted=False, change="unknown",
                      action="block_processing", reason=record["invalid"])
        try:
            current = scope.live(record)
            change = scope.changes(selected, current)
            result.update(change=change, relevance=current["source"]["relevance"], archive=current["source"]["access"],
                          current_binding=current["binding"], eligible_for_selection=not current["source"]["reason"],
                          original_bytes_checked=not current["source"]["reason"])
            if record["invalid"]:
                return result
            if current["binding"] != record["binding"]:
                action = {"reclassified": "reconsider_eligibility", "edition_review": "review_editions",
                          "permission_changed": "block_processing"}.get(change, "authorized_reprocessing")
                if current["source"]["reason"] and action == "authorized_reprocessing":
                    action = "block_processing"
                result.update(action=action,
                              reason=current["source"]["reason"] or change)
                return result
            result["source_qualification_permitted"] = current["source"]["access"] == "review"
            if not record["grant"]:
                return dict(result, action="await_permission", reason="Additional owner permission required")
            pipeline.current(db, d)
            result.update(source_qualification_permitted=True, semantic_processing_authorized=True)
            if d["stage"] == "context":
                return dict(result, action="context_only", reason="Reviewed as supporting evidence")
            if d["stage"] != "done":
                if record["paths"].get("research") and d["stage"]=="read":
                    directory = work/"research"
                    pending = [p.parent.name for p in directory.glob("*/intent.json")
                               if not (p.parent/"seal.json").exists()]
                    if pending:
                        return dict(result, action="review_interruption", pending_roles=pending,
                                    reason="Unsealed investigation turn. Check its receipt. No redispatch.")
                failed = db.execute("select 1 from batch_steps where state in ('interrupted','failed') "
                                    "or (charge>0 and input is null)").fetchone()
                if d["stage"] == "hold" and d["meeting"] and d["summary"] and db.execute(
                        "select 1 from issues where category='Incomplete coverage' and blocking and closed is null"
                ).fetchone():
                    pipeline.manifest(d, work, True)
                    saved = db.execute("select value from meta where name='partial_review_digest'").fetchone()
                    require(saved and admission(db, d["key"]) == saved[0], "Changed partial evidence")
                    if record["paths"].get("research"):
                        import agent_desk
                        _, review = agent_desk.verify(db, work, d)
                        return dict(result, action="partial_review", coverage="partial",
                                    verified_anchors=list(review["verified"]),
                                    verified_decisions=len(review["verified"]),
                                    unresolved_passages=review["book"]["missing"],
                                    unresolved_items=review["failures"], concerns=review["concerns"],
                                    discrepancy=review["book"]["discrepancy"],
                                    reason="Incomplete coverage. No register admission.")
                    verify_packets(db, work, record, d)
                    en = pipeline.english(db, d)
                    pipeline.reviewed_date(db, d, en)
                    partial = pipeline.investigation_review(db, d, en)
                    require(not partial["complete"], "Inconsistent coverage")
                    verified = [pid for pid,(row,_,_) in partial["rows"].items()
                                if pid not in partial["failures"] and row["type"] in store.TYPES["types"]]
                    return dict(result, action="partial_review", coverage="partial",
                                verified_anchors=verified, verified_decisions=len(verified),
                                unresolved_passages=partial["missing"], unresolved_items=partial["failures"],
                                concerns=partial["notes"], reason="Incomplete coverage. No register admission.")
                blocked = failed or d["stage"] == "hold" or db.execute(
                    "select 1 from issues where blocking and closed is null").fetchone()
                return dict(result, action="review_interruption" if blocked else
                            "ready_for_manual_start" if d["stage"] == "inbox" else "verification_incomplete",
                            reason="Check failures and reservations" if blocked else "Register verification incomplete")
            result["action"] = "review_incomplete_or_changed_evidence"
            data = payload(db, work)
            n = len(data["decisions"])
            return dict(result, coverage="complete", register_admitted=True, verified_decisions=n, export_eligible=bool(n),
                        action="refresh_provenance" if change in ("provenance_only", "metadata_only") else "reuse",
                        reason="Already processed" if n else "Verified no decisions")
        except ERRORS as exc:
            return dict(result, reason=str(exc))


def relate(db, work, decision, kind, prior, revision, page, review_digest):
    """Record an already independently reviewed relationship. No automatic identity resolution."""
    with db:
        db.execute("begin immediate")
        record, d = scope.selected(db)
        data = payload(db, work)
        item = next((i for i in data["decisions"] if i["register_id"] == decision), None)
        require(item and page in {p["page"] for p in item["proof"]} and prior.strip()
                and re.fullmatch(r"[\w.-]{1,128}", prior)
                and all(re.fullmatch("[0-9a-f]{64}", v) for v in (revision, review_digest))
                and revision != item["revision"], "Missing reviewed relationship evidence")
        require(not any(l["id"] == decision and l["prior"] == prior for l in record["links"]),
                "Competing relationship. Review required")
        link = dict(id=decision, relation=kind, prior=prior, prior_revision=revision, page=page,
                    review_sha256=review_digest, basis="operator_attestation_of_external_review")
        record["links"].append(link)
        scope.save(db, record, "Reviewed decision relationship", link)
        return link


def command(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("preview", "select", "authorize", "revoke", "status", "sync", "export", "validate", "relate"):
        sub = commands.add_parser(name)
        if name != "preview":
            sub.add_argument("--work", type=lambda p: Path(p).absolute(), required=True)
        if name in ("preview", "select"):
            sub.add_argument("--edition", type=Path, required=True)
            sub.add_argument("--research",action="store_true",help="Isolated whole-document investigation")
            for field in ("authority", "doc", "sha"):
                sub.add_argument("--" + field, required=True)
        if name in ("select", "authorize"):
            sub.add_argument("--binding", required=True)
        if name == "select":
            sub.add_argument("--previous", type=Path)
        if name == "authorize":
            sub.add_argument("--approval-ref", required=True)
            sub.add_argument("--confirm-owner-approval", action="store_true", required=True)
        if name == "revoke":
            sub.add_argument("--reason", required=True)
        if name == "validate":
            sub.add_argument("--file", type=lambda p: Path(p).absolute(), required=True)
        if name == "relate":
            for flag in ("decision", "prior", "revision", "review-sha256"):
                sub.add_argument("--" + flag, required=True)
            sub.add_argument("--page", type=int, required=True)
            sub.add_argument("--kind", choices=("corrects", "withdraws", "supersedes", "supports"), required=True)
            sub.add_argument("--confirm-reviewed", action="store_true", required=True)
    a = parser.parse_args(argv)
    if a.action in ("preview", "select"):
        args = (scope.inputs(a.edition), a.authority, a.doc, a.sha)
        if a.research:
            require(a.authority=="4100" and not getattr(a,"previous",None),
                    "Research requires a fresh Katzrin selection")
            args[0]["research"] = True
        if a.action == "preview":
            return preview(scope.observe(*args), args[0])
        return scope.select(a.work, *args, a.binding, previous=a.previous)
    if a.action == "status":
        return status(a.work)
    if a.action == "validate":
        return validate(a.work, a.file)
    if a.action == "export":
        return export(a.work)
    with workspace(a.work, write=True) as db:
        if a.action == "authorize":
            return scope.authorize(db, a.binding, a.approval_ref)
        if a.action == "revoke":
            return scope.revoke(db, a.reason)
        if a.action == "sync":
            return store.sync(db)
        return relate(db, a.work, a.decision, a.kind, a.prior, a.revision, a.page, a.review_sha256)


if __name__ == "__main__":
    try:
        print(dump(command()))
    except ERRORS as error:
        print(dump(dict(valid=False, reason=str(error))), file=sys.stderr)
        sys.exit(1)
