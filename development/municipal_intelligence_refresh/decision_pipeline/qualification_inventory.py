"""Offline operator inventory. Never import this module from the processor or a worker."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path

import pymupdf
import desk_scope as scope
import store
from store import require, digest


def historical(edition, city, municipality):
    """Audit links and bytes. No rendering, translation, semantic decisions or remote reads."""
    site = edition / "site/resident"
    files = json.loads((edition / "release.json").read_bytes())["files"]
    def read(name):
        require(digest(site/name) == files["resident/"+name], "Changed resident evidence")
        return json.loads((site / name).read_bytes())
    timeline = read("timeline.json")
    publishers = read("publishers.json")
    versions = read("packing-parity.json")["approved_citation_versions"]
    current = {r["id"]: r for r in timeline["records"]}
    docs, review_files = {}, set()
    with closing(scope.readonly(store.CORPUS)) as archive, closing(scope.readonly(scope.PILOT)) as pilot:
        archived = {r["sha256"]: r for r in archive.execute(
            "select id,sha256,source_path,pages from documents where municipality=?", (municipality,))}
        rows = pilot.execute("""
            select d.id,d.card_json,r.milestone,m.record,m.sha,m.pages,s.path,s.original_url,
                   t.code,t.source_sha,t.pages decision_pages
              from published_preview_decisions d left join records r on r.id=d.id
              left join milestones m on m.id=r.milestone left join sources s on s.sha=m.sha
              left join protocol_decision_types t on t.record_id=r.id where d.city=? order by m.sha,d.id
            """, (city,))
        for row in rows:
            item = current[row["id"]]
            event = timeline["events"][item["milestone"]]
            website = event["source"]["sha"]
            publisher = publishers[timeline["source_copies"][website]]
            version = publisher.get("source_version", {})
            sha = version.get("publisher_sha256", website)
            require(publisher["sha256"] == website and row["sha"] in (sha, website), "Unmapped version")
            if replacement := version.get("replaces_sha256"):
                require(versions[replacement]["sha256"] == website and replacement == sha, "Wrong replacement")
            if sha not in docs:
                arc = archived.get(sha)
                file = Path(row["path"] if row["sha"] == sha else arc["source_path"])
                with pymupdf.open(file) as source:
                    pages = source.page_count
                docs[sha] = dict(path=str(file), publisher=row["original_url"], pages=pages,
                                 digest_ok=digest(file) == sha, archive_id=arc["id"] if arc else None,
                                 archive_ok=(digest(arc["source_path"]) == sha and pages == arc["pages"])
                                 if arc and Path(arc["source_path"]).is_file() else None, entries=[])
            doc = docs[sha]
            card = json.loads(row["card_json"])
            review = Path(card["review_ref"].split("#")[0])
            review_files.add(review)
            mapping = version.get("publisher_pages")
            citations = [mapping[n-1] for n in card["pages"]] if mapping else card["pages"]
            aligned = (item["milestone"] == row["milestone"] and row["record"] == row["id"] == event["record"]
                       and row["source_sha"] == row["sha"]
                       and item["decision_type"]["code"] == row["code"]
                       and card["pages"] == json.loads(row["pages"]) == json.loads(row["decision_pages"]) == event["pages"])
            doc["entries"].append(dict(id=row["id"], pages=citations, outcome=row["code"], card_action=card["action"],
                pilot_sha=row["sha"], website_sha=website, version=version,
                review=card["review_status"], review_ref=card["review_ref"], aligned=aligned,
                pages_ok=bool(citations) and all(type(n) is int and 0 < n <= doc["pages"] for n in citations)))
    entries = [r for d in docs.values() for r in d["entries"]]
    require(len(entries) == len({r["id"] for r in entries}) == len(current), "Incomplete or ambiguous pilot entry")
    summary = dict(records=len(entries), originals=len(docs), digest_matches=sum(d["digest_ok"] for d in docs.values()),
        aligned=sum(r["aligned"] for r in entries), pages_in_range=sum(r["pages_ok"] for r in entries),
        review_files=len(review_files), review_files_present=sum(f.is_file() for f in review_files),
        multiple_records=sum(len(d["entries"]) > 1 for d in docs.values()),
        multi_page_records=sum(len(r["pages"]) > 1 for r in entries),
        archive_hashes=sum(bool(d["archive_id"]) for d in docs.values()),
        archive_bytes_and_pages=sum(d["archive_ok"] is True for d in docs.values()),
        archive_records=sum(len(d["entries"]) for d in docs.values() if d["archive_id"]),
        mapped_versions=sum(bool(r["version"]) for r in entries),
        card_differences=[r["id"] for r in entries if r["card_action"] != r["outcome"]],
        outcomes=Counter(r["outcome"] for r in entries), review_status=Counter(r["review"] for r in entries))
    return dict(summary=summary, originals=docs)


def cohort(edition, code, prefixes):
    """Deliberate sampling by the operator. No labels, expected outcomes or history in inputs."""
    paths = scope.inputs(edition)
    cases, checks = [], {}
    with closing(scope.readonly(store.CORPUS)) as archive:
        for prefix in prefixes:
            row, = archive.execute("select id,sha256,pages from documents where sha256 like ?", (prefix+"%",))
            key = row["sha256"]
            value = scope.observe(paths, code, row["id"], key, verify_bytes=True)
            info = value["source"]
            path = Path(value["path"])
            require(info["access"] != "restricted" and not path.is_symlink() and digest(path) == key, "Original unavailable")
            with pymupdf.open(path) as pdf:
                require(pdf.page_count == row["pages"], "Physical page count changed")
            original_id = scope.fingerprint([info["municipality"]["desk"], key])[:24]
            require(not scope.selection_log(paths, original_id).exists(), "Prior processing history")
            cases.append(dict(doc=row["id"], sha256=key, pages=row["pages"]))
            checks[key] = dict(path=str(path), role=info["role"], reason=info["reason"], access=info["access"])
    return dict(code=str(code), cases=sorted(cases, key=lambda x: x["sha256"])), checks


def diagnostics(*folders):
    """Verify immutable saved artifacts only. Never pass historical answers into submission code."""
    reports = []
    for folder in folders:
        record = json.loads((folder / "validation.json").read_bytes())
        steps = record["history"]
        count = 0
        for step in steps:
            for field in ("request", "provider_response", "submitted"):
                evidence = step[field]
                path = Path(evidence["path"])
                require(path.is_relative_to(folder) and digest(path) == evidence["sha256"], "Changed historical evidence")
                count += 1
        final = steps[-1]
        summary = dict(file=str(folder / "validation.json"), verified_artifacts=count,
                       stages=[s["stage"] for s in steps], failure=final["note"],
                       admitted=record["decisions_admitted"], export=record["export_eligible"])
        if final["stage"] == "extract":
            raw = json.loads(Path(final["provider_response"]["path"]).read_bytes())
            reply = json.loads(Path(final["submitted"]["path"]).read_bytes())
            item = reply["data"]["items"][0]
            proofs = item["proof"]
            facts = item["facts"]
            root = Path(final["request"]["path"]).parent
            summary.update(facts=len(facts), missing_question=item.get("question") is None,
                corrections=len(reply["citation_normalizations"]["changes"]),
                missing_subjects=sum(not f.get("subject") for f in raw["data"]["items"][0]["facts"]),
                invalid_values=[i for i,f in enumerate(facts) if f["value"] not in proofs[f["proof"]]["quote"]],
                exact_quotes=sum(p["quote"] in (root / f"{p['page']}.txt").read_text() for p in proofs),
                failed_relationship_checks=sum(bool(f.get("relationship_check_error"))
                                               for f in record["extraction"]["facts"]),
                separator=record["extraction"]["summary_separator"])
        else:
            summary["mismatch"] = record["zero_based_citation_mismatch"]
        reports.append(summary)
    return reports
