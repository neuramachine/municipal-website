"""A single, explicitly selected original in a dedicated Decision Desk workspace."""
from contextlib import closing, contextmanager, ExitStack
from datetime import date, datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from urllib.parse import urlsplit

import store
import editions as version_links
from store import dump, sha, require, single_source

sys.path.append(str(store.ROOT / "municipal_data/collection"))
from batch_candidate import date_index

COLLECTION = store.ROOT / "municipal_data/collection/state/collection.sqlite3"
PILOT = store.HERE.parent / "progress_pilot/pilot.sqlite3"
# Exact codes from the reviewed Collection schema. Never classify from free text.
MINUTES = {"council_minutes", "committee_minutes", "procurement_minutes",
           "planning_minutes", "decision_minutes", "planning_decision_minutes"}
CONTEXT = {"agenda", "public_notice", "tender", "budget", "budget_summary", "audited_statements", "financial_report"}


def fingerprint(value):
    return sha(dump(value).encode())


def contract():
    files = ("contract.py", "passages.py", "investigation.py", "pipeline.py", "decision_models.py", "render.py",
             "publisher.py", "taxonomy.json", "store.py", "editions.py", "batches.py", "desk_scope.py", "decision_transfer.py")
    hashes = {f: store.digest(store.HERE / f) for f in files}
    hashes["date_index.py"] = store.digest(Path(date_index.__file__))
    return dict(workflow="english-register", rules=store.RULES, evidence_review=3,
                processor=fingerprint(hashes))


def readonly(path):
    """Immutable historical ledgers only. Their callers verify the checkpoint and digest."""
    db = sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("pragma query_only=on")
    return db


def stamp(path):
    for suffix in ("-wal", "-journal"):
        side = Path(str(path)+suffix)
        require(not side.exists() or not side.stat().st_size, "Uncheckpointed source ledger. Retry after commit.")
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


class SourceCommit(ValueError):
    """Another connection committed during a live inspection."""


def file_id(path):
    require(path.resolve(strict=True)==path, "Unexpected source ledger path")
    stat = path.stat()
    return stat.st_dev, stat.st_ino


@contextmanager
def snapshot(paths):
    """Read committed SQLite state, including WAL frames. Never checkpoint a shared writer."""
    files = [Path(paths[k]) for k in ("corpus", "history", "collection", "pilot")]
    identities = [file_id(p) for p in files]
    with ExitStack() as stack:
        dbs = []
        for path in files:
            db = stack.enter_context(closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)))
            db.row_factory = sqlite3.Row
            db.execute("pragma query_only=on")
            dbs.append(db)
        # data_version is comparable only on the same connection and outside
        # the pinned read transaction. Check all four ledgers across the read.
        def versions():
            return [db.execute("pragma data_version").fetchone()[0] for db in dbs]
        before = versions()
        for db in dbs:
            db.execute("begin")
        yield dbs
        for db in dbs:
            db.rollback()
        after = versions()
        require(identities == [file_id(p) for p in files], "Source ledger replaced during inspection")
        if before != after:
            raise SourceCommit("Archive changed while inspecting selection")


def inputs(edition, *, corpus=store.CORPUS, history=store.BASE, collection=COLLECTION, pilot=PILOT):
    return {k: str(p.resolve(strict=True)) for k, p in
            dict(edition=edition, corpus=corpus, history=history, collection=collection, pilot=pilot).items()}


def identity(arc, history, collection, pilot, paths, code, residents):
    key = f"authority-{code}"
    # additional_authorities closes its reader. Give it a cursor in the same snapshot.
    extra = store.additional_authorities(arc, history, Path(paths["collection"]), reader=lambda _: collection.cursor())
    require(key in extra, "Authority missing, conflicting or already in historical scope")
    name, he = extra[key]["name"], extra[key]["he"]
    for db, sql, expected in (
        (collection, "select city,he from authorities where code=? or city=?", (name, he)),
        (arc, "select municipality,registry_name_he from municipal_authority_catalog "
              "where authority_code=? or municipality=?", (name, he)),
        (arc, "select municipality,collection_decision from municipal_collection_scope "
              "where authority_code=? or municipality=?", (name, "collect")),
    ):
        require([tuple(r) for r in db.execute(sql, (code, name))] == [expected], "Conflicting authority binding")
    matches = [k for k, v in residents.items() if v["authority_code"] == code or v["name_he"] == he]
    require(len(matches) == 1, "Ambiguous or missing resident identity")
    resident = matches[0]
    require(residents[resident]["authority_code"] == code and residents[resident]["name_he"] == he
            and [r[0] for r in pilot.execute("select label from cities where id=?", (resident,))] == [he],
            "Resident authority mismatch")
    return dict(name=name, he=he, code=code, desk=key, resident=resident)


def edition_refs(folder, original):
    """Read only manifest-bound registries, never the resident decisions."""
    manifest = json.loads((folder / "release.json").read_bytes())

    def read(name):
        raw = (folder / "site" / name).read_bytes()
        require(sha(raw) == manifest["files"][name], "Resident registry changed")
        return json.loads(raw)

    cities = read("resident/municipalities.json")["municipalities"]
    publishers = read("resident/publishers.json")
    aliases = read("resident/evidence-aliases.json")
    versions = read("resident/packing-parity.json").get("approved_citation_versions", {})
    approved = versions.get(original)
    copies = []
    for doc, row in publishers.items():
        version = row.get("source_version", {})
        if original not in (row["sha256"], version.get("publisher_sha256"), version.get("replaces_sha256")):
            continue
        digest = row["sha256"]
        require(manifest["citations"].get(doc) == digest and doc == "doc-" + digest[:20]
                and re.fullmatch("[0-9a-f]{64}", digest), "Unbound citation copy")
        pages = version.get("publisher_pages")
        require(pages is None or (isinstance(pages, list) and pages and len(set(pages)) == len(pages)
                                  and all(type(n) is int and n > 0 for n in pages)),
                "Invalid publisher page restriction")
        copies.append(dict(doc=doc, sha256=digest, publisher_pages=pages,
                           evidence_aliases=sorted(k for k, v in aliases.items() if v == doc),
                           publisher_sha256=version.get("publisher_sha256", digest),
                           replaces_sha256=version.get("replaces_sha256"),
                           approved_replacement=bool(approved and approved["document_id"] == doc),
                           kind=version.get("kind") or ("exact" if digest == original else "derivative"),
                           provenance=fingerprint(version)))
    if approved:
        row = publishers[approved["document_id"]]
        require(row["sha256"] == approved["sha256"] and approved["publisher_url"] in row["urls"]
                and row["source_version"] == approved["provenance"]
                and approved["provenance"]["replaces_sha256"] == original
                and approved["sha256"] not in versions, "Mismatched approved replacement")
    return cities, sorted(copies, key=lambda c: c["doc"])


def verify_publisher_alias(archive, row, meta, data, url):
    """Bind a reviewed alternate URL to the very same signed, archived PDF."""
    require(archive is not None and meta.get("collection_field_completion"),
            "Publisher aliases require signed field completion and archive verification")
    primary=meta["source_url"]
    signed=json.loads(data["update"]["encoded"])
    pair={primary,url}
    require(signed["source_url"]==primary and signed["source_urls"]==meta["source_urls"]
            and pair==set(signed["source_urls"]) and len(signed["source_urls"])==2
            and urlsplit(primary).netloc==urlsplit(url).netloc
            and all(public_url(u)==u and u.startswith("https://") for u in pair),
            "Publisher aliases absent from signed review or different hosts")
    rows=archive.execute("select url,document_id,metadata_json from source_urls where url in (?,?)",
                         (primary,url)).fetchall()
    require(len(rows)==2 and {u for u,_,_ in rows}==pair and all(doc==row["id"] for _,doc,_ in rows),
            "Competing or missing publisher alias")
    entry=json.loads(next(raw for u,_,raw in rows if u==url))
    link=entry["literal_link"]
    require(entry["method"]=="literal_official_register_link_and_exact_source_bytes"
            and entry["original_sha256"]==row["sha256"] and link["resolved_url"]==url,
            "Unverified publisher alias")
    base=(store.ROOT/"municipal_data/expansion_2020").resolve()
    def checked(name):
        p=Path(name)
        require(p.is_relative_to(base) and p.resolve(strict=True)==p and p.is_file(),"Invalid capture path")
        return p
    register,delivery=[json.loads(checked(entry[k]).read_bytes()) for k in ("register_capture","delivery")]
    for receipt in (register,delivery):
        capture=receipt["capture"]
        require(not receipt["failure"] and capture["http_status"]==200
                and store.digest(checked(capture["path"]))==capture["sha256"],"Stale publisher receipt")
    listing=register["capture"]
    tag=link["raw_start_tag"].encode()
    start=link["source_byte_offset"]
    require(link in register["public_attachment_links"] and tag and start>=0
            and len(tag)==link["source_tag_bytes"] and urlsplit(listing["final_url"]).scheme=="https"
            and urlsplit(listing["final_url"]).netloc==urlsplit(url).netloc,
            "Unbound publisher listing")
    with checked(listing["path"]).open("rb") as stream:
        stream.seek(start)
        require(stream.read(len(tag))==tag,"Publisher listing differs from receipt")
    pdf=delivery["capture"]
    require(pdf["request_url"]==pdf["final_url"]==url and pdf["sha256"]==row["sha256"]
            and dict(pdf,observed_at=delivery["observed_at"])==data["field_review"]["capture"],
            "Publisher delivery differs from reviewed original")


def review(collection, row, meta, *, archive=None):
    """Verify the signed review and actual merge. Neither one grants model use."""
    completion = meta.get("collection_field_completion")
    receipt = completion or meta.get("collection_review") or {}
    approval = receipt.get("approval") or meta.get("collection_approval") or {}
    signature = approval.get("signature")
    matches = collection.execute("""select i.id, i.url, p.run, p.payload from items i
        join merge_proposals p on p.item=i.id where i.doc=? and i.city=? and i.sha=?
        and i.step='done' and i.stage='stored' and p.signature=?""",
        (row["id"], row["municipality"], row["sha256"], signature)).fetchall()
    require(len(matches) == 1, "Missing or ambiguous Collection receipt")
    item, url, run, raw = matches[0]
    data = json.loads(raw)
    proof = data["field_review"]
    resolution = proof["resolution"]
    label = resolution["label"]
    capture = proof["capture"]
    approvals = [r[0] for r in collection.execute(
        "select at,info from events where entity='item' and action='operator_merge' and ref=?", (item,))
        if json.loads(r[1]) == approval]
    require(approval.get("simulated") is False and not approval.get("opinion") and approval["run"] == run
            and len(approvals) == 1 and capture["http_status"] == 200 and capture["request_url"] == url
            and capture["sha256"] == row["sha256"] and label["municipality"] == row["municipality"]
            and fingerprint(data) == signature and fingerprint(proof) == receipt["review_sha256"]
            and proof["packet_sha256"] == receipt["packet_sha256"]
            and proof["city"] == row["municipality"] and proof["url"] == url
            and data["item"]["id"] == proof["binding"]["id"] == item
            and proof["original_sha256"] == row["sha256"] == resolution["sha256"] == data["item"]["sha"]
            and (not completion or (completion["sha256"] == row["sha256"]
                 and data["item"]["doc"] == row["id"] == proof["binding"]["archive"]))
            and resolution["validation"] == "independently_reviewed", "Invalid or stale Collection evidence")
    if url!=meta["source_url"]:
        try:
            verify_publisher_alias(archive,row,meta,data,url)
        except (OSError, OverflowError, sqlite3.OperationalError) as exc:
            raise ValueError("Publisher alias evidence unavailable") from exc
    judgments = resolution["judgments"]
    require(resolution["classification"] == "verified" and label["relationship"] == "municipal"
            and label["decision"] == "retain" and not proof["binding"].get("other_archive")
            and not resolution.get("resolution_issues") and resolution["date_gate_passed"] is True
            and all(judgments[k]["result"] in ("confirmed", "corrected") and judgments[k]["final"] == v
                    for k, v in (("role", label["role"]), ("use", "clear"))), "Source qualification withheld")
    if not completion or "role" in completion.get("fields", []):
        require(meta.get("document_type") == label["role"], "Conflicting reviewed source role")
    elif "update" in data:
        approved = json.loads(data["update"]["encoded"])
        require(all(approved.get(k) == meta.get(k) for k in (
            "document_type", "original_document_role", "actual_issuer", "actual_publisher", "verified_source_dates")),
            "Reconsider changed issuer, role or dates")
    if meta.get("catalogue_year_basis") == "information_dates":
        # A meeting can discuss an earlier period. Authenticate both against
        # the same receipt without deriving the governing date from the index.
        basis = label["year_field"]
        stamp = label["dates"].get(basis)
        check = judgments.get("date") or {}
        groups = resolution.get("information_dates")
        evidence = meta["collection_evidence"]
        require(basis in ("meeting", "issued") and isinstance(stamp, str)
                and date.fromisoformat(stamp).isoformat() == stamp
                and (basis, stamp) == (evidence["date_basis"], evidence["date_value"])
                and label["dates"] == meta.get("verified_source_dates") == {basis: stamp}
                and check.get("result") in ("confirmed", "corrected") and check.get("final") == f"{basis}:{stamp}"
                and resolution.get("information_date_version") == 6
                and isinstance(groups, list) and groups and groups == meta.get("information_dates")
                and all(g.get("refs") and g.get("independent_refs") for g in groups),
                "Unverified Collection date or information periods")
        years = date_index.catalogue_years(resolution)
        require(years and years == evidence["information_years"]
                and list(map(str, years)) == meta.get("catalog_year_strings"), "Conflicting information index")
    return dict(item=item, run=run, signature=signature, review_sha256=receipt["review_sha256"],
                merged_at=approvals[0], observed_at=capture["observed_at"], publisher=label["publisher"],
                issuer=label["issuer"],
                role=label["role"], date_role=label.get("year_field"), dates=label.get("dates", {}),
                other_editions=bool(proof["binding"].get("other_editions")))


def public_url(url):
    parts = urlsplit(url)
    require(parts.scheme in ("https", "http") and parts.hostname and not parts.username
            and not parts.password and not parts.fragment, "Unsafe publisher address")
    return parts._replace(query="").geturl()


def urls(meta):
    return {x for x in [meta.get("source_url"), meta.get("final_url"), *(meta.get("source_urls") or [])] if x}


def restricted(arc, row, meta, *, reviewed_metadata=None):
    access = store.archive_access(meta, row["metadata_status"], row["sha256"], row["retrieval_status"],
                                  reviewed_metadata=reviewed_metadata)
    blocked = (access == "context" or (row["retrieval_status"] or "").startswith(("sealed", "excluded"))
               or (meta.get("collection_evidence") or {}).get("source_review_eligible") is False
               or meta.get("municipal_context_source") or meta.get("restrictions")
               or meta.get("source_permissions") is not None
               or meta.get("issuer_relationship") not in (None, "municipal")
               or arc.execute("select 1 from context_document_exclusions where document_id=? and source_sha256=?",
                              (row["id"], row["sha256"])).fetchone())
    return "restricted" if blocked else access or "legacy"


def observe(paths, code, doc, original, *, verify_bytes=False):
    # Only repeat a read whose snapshot raced a commit. No model or write occurs here.
    for attempt in range(3):
        try:
            return _observe(paths, code, doc, original, verify_bytes)
        except SourceCommit:
            if attempt == 2:
                raise


def _observe(paths, code, doc, original, verify_bytes):
    require(str(code).isascii() and str(code).isdigit() and str(int(code)) == str(code), "Invalid authority code")
    code = int(code)
    require(re.fullmatch("[0-9a-f]{64}", original) and doc == "doc-" + original[:20],
            "Conflicting source identity. Supply the catalogue ID and full lowercase SHA-256.")
    cities, copies = edition_refs(Path(paths["edition"]), original)
    with snapshot(paths) as (arc, hist, col, pilot):
        city = identity(arc, hist, col, pilot, paths, code, cities)
        row = arc.execute("select * from documents where id=?", (doc,)).fetchone()
        require(row and row["municipality"] == city["name"] and row["sha256"] == original,
                "Missing original or conflicting municipal source identity")
        meta = json.loads(row["metadata_json"])
        path = Path(row["source_path"])
        proof, reason = {}, None
        try:
            proof = review(col, row, meta, archive=arc if paths.get("research") else None)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
            reason = "Missing or conflicting review evidence. " + str(exc)
        access = restricted(arc, row, meta, reviewed_metadata=fingerprint(meta) if proof else None)
        links = urls(meta)
        links.update(r[0] for r in arc.execute("select url from source_urls where document_id=?", (doc,)))
        aliases, editions = [], set()
        for alias in arc.execute("select * from documents where sha256=? and id<>?", (original, doc)):
            other = json.loads(alias["metadata_json"])
            if (alias["municipality"] != city["name"] or restricted(arc, alias, other) == "restricted"
                    or store.archive_access(other, alias["metadata_status"], original, alias["retrieval_status"])
                    and other.get("collection_evidence") != meta.get("collection_evidence")):
                access = "restricted"
            aliases.append(alias["id"])
            links.update(urls(other))
            links.update(r[0] for r in arc.execute("select url from source_urls where document_id=?", (alias["id"],)))
        for url in links:
            editions.update(r[0] for r in arc.execute(
                "select d.sha256 from source_urls s join documents d on d.id=s.document_id "
                "where s.url=? and d.sha256<>?", (url, original)))
        role = proof.get("role")
        relevance = "potential" if role in MINUTES else "context_only" if role in CONTEXT else "unconfirmed"
        meeting = proof.get("dates", {}).get("meeting")
        # Review leads only. Neither a date nor a number establishes identity.
        for other in arc.execute("""select sha256,metadata_json from documents
                where municipality=? and sha256<>?""", (city["name"], original)):
            m = json.loads(other["metadata_json"] or "{}")
            dates = m.get("verified_source_dates") or {}
            if (links & urls(m) or meeting and meeting in (dates.get("meeting"), dates.get("meeting_date"))
                    or meta.get("meeting_id") and meta["meeting_id"] == m.get("meeting_id")
                    or (m.get("source_version") or {}).get("replaces_sha256") == original):
                editions.add(other["sha256"])
        reviewed = version_links.links().get((city["name"], original))
        unresolved = editions.copy()
        if reviewed and not reviewed["alternate"] and reviewed["meeting"] == meeting:
            unresolved.difference_update(reviewed["equivalents"])
        if access == "restricted":
            reason = "Restricted original or alias"
        elif reviewed and reviewed["alternate"]:
            reason = "Equivalent original. Select the reviewed edition " + reviewed["equivalents"][0]
        elif access == "legacy" and not meta.get("collection_field_completion"):
            reason = "Missing legacy completion or managed archive permission"
        elif path.suffix.lower() != ".pdf":
            reason = "Unsupported document type for single-source register"
        elif (not path.is_file() or path.is_symlink() or not row["pages"]
              or not path.resolve().is_relative_to(Path(paths["corpus"]).parents[1] / "sources")):
            reason = "Missing original or evidence pages"
        elif verify_bytes and not reason and store.digest(path) != original:
            reason = "Original bytes changed"
        elif (unresolved or proof.get("other_editions") or meta.get("source_version")
              or any(c["sha256"] == original and c["publisher_sha256"] != original for c in copies)):
            reason = "Possible competing edition or derivative requires review"
        elif any(n > row["pages"] for c in copies for n in (c["publisher_pages"] or [])):
            reason = "Invalid publisher page mapping"
        elif relevance != "potential" and not reason:
            reason = "Context only" if relevance == "context_only" else "Reviewed decision-source role missing"
        elif proof.get("date_role") == "scheduled" or (proof.get("dates", {}).get("scheduled") and not meeting):
            reason = "Scheduled proceedings are context only"
        elif meeting and any(v and v != meeting for k, v in (meta.get("verified_source_dates") or {}).items()
                             if k in ("meeting", "meeting_date")):
            reason = "Conflicting meeting identity"
        if not reason:
            public_url(meta["source_url"])
        evidence = None if access == "restricted" else fingerprint([tuple(r) for r in arc.execute(
            "select page,raw_text from pages where document_id=? order by page", (doc,))])
        arrival = "unverified"
        if meta.get("collection_field_completion"):
            arrival = "existing_original_enriched"
        elif proof:
            year = datetime.fromtimestamp(proof["merged_at"], timezone.utc).year
            arrival = ("historical_arrival" if meeting and int(meeting[:4]) < year
                       else "current_year_arrival" if meeting and int(meeting[:4]) == year
                       else "archive_arrival")
        source = dict(doc=doc, sha256=original, municipality=city, pages=row["pages"],
                      archive=fingerprint([paths["corpus"], file_id(Path(paths["corpus"]))]),
                      path_sha256=fingerprint(str(path)), access=access, review=proof, role=role,
                      relevance=relevance, evidence=evidence, citations=copies, editions=sorted(unresolved),
                      contract=research_contract() if paths.get("research") else contract(),
                      reason=reason, publisher=fingerprint(
                          [meta.get(k) for k in ("actual_publisher", "publisher_record_id",
                           "source_catalog_sha256", "download_capture_receipt_sha256")]),
                      classification=fingerprint([row["metadata_status"], row["retrieval_status"],
                          {k: meta.get(k) for k in ("verified_document_type", "document_type", "original_document_role",
                             "issuer_relationship", "verified_source_dates", "source_version", "source_url",
                             "source_publication_binding", "collection_evidence", "collection_review",
                             "verified_written_source_review", "text_validation", "source_review",
                             "source_permissions", "restrictions")}]))
        if reviewed and access != "restricted":
            source["edition_review"] = reviewed
        return dict(source=source, binding=fingerprint(source), aliases=sorted(aliases), urls=sorted(links),
                    metadata=fingerprint(meta), path=str(path), url=meta.get("source_url"),
                    text_pages=row["text_pages"], title=meta.get("catalog_title") or doc,
                    collection_evidence=meta.get("collection_evidence"),
                    arrival=arrival)


def research_contract():
    """A separately selected, whole-document workflow. No implicit upgrade of earlier selections."""
    base = contract()
    client = store.ROOT / "municipal_data/collection"
    files = [store.HERE / n for n in ("agent_desk.py", "agent_evidence.py", "agent_review.py",
                                      "agent_diagnostic.py", "decision_knowledge.py")]
    files.extend(client / n for n in ("codex_plan.py", "ledger.py"))
    return dict(base, evidence_review=4, processor=fingerprint([base, {f.name:store.digest(f) for f in files}]))


def changes(previous, current):
    if previous is None:
        return current["arrival"] if current["arrival"] in ("existing_original_enriched", "historical_arrival") else "new_original"
    a, b = previous["source"], current["source"]
    if a["sha256"] != b["sha256"]:
        return "revised_original" if set(previous["urls"]) & set(current["urls"]) else "new_original"
    if b["access"] != a["access"] or b["access"] == "restricted":
        return "permission_changed"
    if b["role"] != a["role"]:
        return "reclassified"
    if (a["editions"] != b["editions"] or a["citations"] != b["citations"]
            or a.get("edition_review") != b.get("edition_review")):
        return "edition_review"
    if a["contract"] != b["contract"]:
        return "rules_changed"
    if a != b:
        return "evidence_changed"
    if current["aliases"] != previous["aliases"] or current["urls"] != previous["urls"]:
        return "provenance_only"
    if current["metadata"] != previous["metadata"]:
        return "metadata_only"
    return "unchanged"


def selection_log(paths, key):
    # One history per authority and original, even across different --work destinations.
    corpus = Path(paths["corpus"])
    base = store.ROOT / "runs" if corpus == store.CORPUS else corpus.parents[1]
    return base / "decision-selections" / key


def owns_selection(db, scope):
    work = Path(db.execute("pragma database_list").fetchone()[2]).parent
    path = selection_log(scope["paths"], scope["key"])
    require(json.loads(path.read_text().splitlines()[-1]) == [str(work), scope["binding"]],
            "Incomplete or superseded workspace")


def select(work, paths, code, doc, original, binding, *, synthetic=False, previous=None):
    """Install a complete inactive selection atomically. Never adopt an existing Desk."""
    work = work.absolute()
    require(not work.exists() and not work.is_symlink()
            and work.resolve() != (store.ROOT / "runs/municipal_decisions").resolve(),
            "Use a new, dedicated workspace")
    work = work.resolve()
    current = observe(paths, code, doc, original, verify_bytes=True)
    source = current["source"]
    require(current["binding"] == binding, "Selection changed since preview")
    require(not source["reason"], source["reason"])
    city = source["municipality"]
    key = fingerprint([city["desk"], original])[:24]
    require(synthetic == (Path(paths["corpus"]) != store.CORPUS), "Fixture identity mismatch")
    record = dict(key=key, paths=paths, binding=binding, selected=current, grant=None, invalid=None,
                  synthetic=synthetic, links=[], previous=None)
    log = selection_log(paths, key)
    log.parent.mkdir(mode=0o700, exist_ok=True)
    with log.open("a+") as index, tempfile.TemporaryDirectory(dir=work.parent, prefix=".select-") as tmp:
        fcntl.flock(index, fcntl.LOCK_EX)
        index.seek(0)
        entries = index.read().splitlines()
        if entries:
            prior, old_binding = json.loads(entries[-1])
            require(previous and previous.resolve() == Path(prior),
                    "Original already selected. Check status in " + prior)
            with closing(store.read_db(Path(prior) / "desk.sqlite3")) as db:
                old, doc_row = selected(db)
                require(old["binding"] == old_binding and old["key"] == key and old["invalid"]
                        and not doc_row["active"] and not busy(db),
                        "Retire the prior selection and resolve outstanding work first")
                seal = db.execute("select value from meta where name='register_seal'").fetchone()
                record["previous"] = dict(binding=old_binding, processing_revision=(
                    fingerprint([old_binding, json.loads(seal[0])["digest"]]) if seal else None))
        else:
            require(not previous, "No prior selection for this original")
        staging = Path(tmp)
        with store.connect(staging) as db, db:
            db.execute("begin immediate")
            values = dict(single_source=dump(record), corpus=paths["corpus"], history=paths["history"],
                          cities=dump({city["desk"]: city["name"]}),
                          collection_authorities=dump({city["desk"]: {k: city[k] for k in ("name", "he", "code")}}))
            db.executemany("insert into meta values(?,?)", values.items())
            when = store.now()
            db.execute("""insert into docs(key,city,sha,doc,title,path,url,format,indexed,text_pages,band,
                origin,stage,active,added,updated) values(?,?,?,?,?,?,?,'pdf',?,?,'new','live','inbox',0,?,?)""",
                (key, city["desk"], original, doc, current["title"], current["path"], current["url"],
                 source["pages"], current["text_pages"], when, when))
            details = dict(archive_role=source["role"], collection_evidence=current["collection_evidence"],
                           archive_access=None if source["access"] == "legacy" else source["access"])
            db.execute("insert into aliases values(?,?,?,?,?)",
                       (doc, key, current["path"], current["url"], dump(details)))
            db.execute("insert into syncs(at,summary,fingerprint) values(?,?,?)",
                       (when, dump(dict(selected=1, sources=0)), store.fingerprint(Path(paths["corpus"]))))
            store.event(db, key, "Isolated source selected", binding)
        (staging / ".single-source").write_text(binding)
        require(live(record)["binding"] == binding, "Source changed during selection")
        require(not work.exists(), "Workspace was selected concurrently")
        staging.rename(work)
        index.write(dump([str(work), binding]) + "\n")
        index.flush()
        os.fsync(index.fileno())
    return dict(selected=doc, binding=binding, active=False, processing_authorized=False)


def selected(db):
    scope = single_source(db)
    require(scope, "Not an isolated register workspace")
    d = store.get(db, scope["key"], active=False)
    source = scope["selected"]["source"]
    require(scope["binding"] == fingerprint(source) == scope["selected"]["binding"]
            and d["city"] == source["municipality"]["desk"] and d["sha"] == source["sha256"]
            and d["doc"] == source["doc"] and d["path"] == scope["selected"]["path"]
            and d["url"] == scope["selected"]["url"]
            and scope["key"] == fingerprint([d["city"], d["sha"]])[:24]
            and json.loads(db.execute("select value from meta where name='cities'").fetchone()[0])
                == {d["city"]: source["municipality"]["name"]}
            and db.execute("select count(*) from docs").fetchone()[0] == 1
            and db.execute("select value from meta where name='corpus'").fetchone()[0] == scope["paths"]["corpus"],
            "Isolated selection integrity failure")
    return scope, d


def busy(db):
    return any(db.execute("select 1 from " + table + " where " + predicate).fetchone() for table, predicate in (
        ("jobs", "state='open'"), ("batch_runs", "state in ('queued','running','paused','pausing','stopping')"),
        ("batch_steps", "state='running' or (charge>0 and input is null)")))


def live(scope, *, verify_bytes=True):
    source = scope["selected"]["source"]
    return observe(scope["paths"], source["municipality"]["code"], source["doc"],
                   source["sha256"], verify_bytes=verify_bytes)


def check_active(db, doc):
    scope, d = selected(db)
    owns_selection(db, scope)
    require(d == dict(doc) and d["active"] and not scope["invalid"] and scope["grant"]
            and scope["grant"]["binding"] == scope["binding"], "Explicit processing authorization required")
    # The shared queue can render the source, but cannot spend this grant on an
    # English reading, a whole-document certificate or a website transfer.
    require(not scope["grant"].get("private_actions") or d["stage"]=="inbox",
            "Private actions only. Use the native register.")
    current = live(scope, verify_bytes=False)
    require(not current["source"]["reason"] and current["binding"] == scope["binding"],
            "Stale processing authorization. Recheck source, evidence, permissions and rules.")
    return current


def save(db, scope, action, detail):
    db.execute("update meta set value=? where name='single_source'", (dump(scope),))
    store.event(db, scope["key"], action, dump(detail))


def invalidate(db, scope, reason):
    scope["invalid"] = reason
    db.execute("update docs set active=0,updated=? where key=?", (store.now(), scope["key"]))
    db.execute("update jobs set state='retired' where key=? and state='open'", (scope["key"],))
    save(db, scope, "Isolated processing invalidated", reason)


def authorize(db, binding, approval_ref, *, private_actions=False):
    """Local operator action only. The separate batch/service confirmations still apply."""
    require(approval_ref.strip(), "Record an explicit owner approval reference")
    with db:
        db.execute("begin immediate")
        scope, d = selected(db)
        owns_selection(db, scope)
        require(not scope["invalid"] and not scope["grant"] and not d["active"] and d["stage"] == "inbox",
                "Already authorized or invalidated selection")
        current = live(scope)
        require(binding == scope["binding"] == current["binding"] and not current["source"]["reason"],
                "Reconsider source eligibility before authorizing")
        scope["grant"] = dict(binding=binding, approval=approval_ref, at=store.now(),
                              scope="source qualification and English register only")
        if private_actions:
            require(scope["paths"].get("research") and not scope["synthetic"] and not scope["previous"]
                    and d["text_pages"]==d["indexed"] and current["source"]["review"]["dates"].get("meeting")
                    and current["source"]["municipality"]["code"]==4100, "Expected reviewed searchable minutes")
            scope["grant"].update(private_actions=True,scope="private Hebrew action review and registration only")
        db.execute("update docs set active=1,updated=? where key=?", (store.now(), d["key"]))
        save(db, scope, "Owner authorization recorded", scope["grant"])
    return dict(processing_authorized=True, started=False)


def revoke(db, reason):
    require(reason.strip(), "Supply a reason")
    with db:
        db.execute("begin immediate")
        scope, _ = selected(db)
        invalidate(db, scope, "revoked: " + reason)
    return dict(revoked=True)


def refresh(db):
    """A scoped sync can retire this selection. It cannot add, reactivate or retry work."""
    with db:
        db.execute("begin immediate")
        scope, d = selected(db)
        try:
            current = live(scope)
            change = changes(scope["selected"], current)
            stale = current["binding"] != scope["binding"] or current["source"]["reason"]
        except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error) as exc:
            change, stale = "source_unavailable: " + str(exc), True
        retired = bool(stale and not scope["invalid"])
        if retired:
            invalidate(db, scope, change)
        elif not stale and change != "unchanged":
            scope["selected"] = current
            save(db, scope, "Provenance refreshed", change)
        result = dict(sources=int(d["active"] and not stale), added=0, changed=int(change != "unchanged"),
                      retired=int(retired), change=change, at=store.now())
        db.execute("insert into syncs(at,summary,fingerprint) values(?,?,?)", (result["at"], dump(result),
                   store.fingerprint(Path(scope["paths"]["corpus"]))))
    return result

