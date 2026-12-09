"""Read-only presentation of the source-reviewed municipal decision collection.

This adapter selects existing records. It does not classify topics, infer links,
rewrite claims, or initialize the original Municipality database or an inference service.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from itertools import combinations
from pathlib import Path
from typing import Any
from municipal_assets import registered_asset


def collection_root() -> Path:
    default = Path(__file__).resolve().parents[3] / "codex_semantic_decisions_poc_v1"
    return Path(os.environ.get("MUNICIPAL_DECISIONS_POC", str(default))).expanduser().resolve()


def load_decision_collection() -> dict[str, Any]:
    """Serve the separate SQL store when configured; never migrate it on read."""
    from .ask_store import default_database, read_collection
    database = default_database()
    # Explicit alternate source roots remain useful for isolated validation.
    use_database = "MUNICIPAL_ASK_DB" in os.environ or "MUNICIPAL_DECISIONS_POC" not in os.environ
    if use_database and (database.exists() or "MUNICIPAL_ASK_DB" in os.environ):
        try:
            return read_collection(database)
        except sqlite3.Error as exc:
            raise ValueError("The separate /ask database is unavailable.") from exc
    return load_reviewed_json_collection()


def load_reviewed_json_collection(root: Path | None = None) -> dict[str, Any]:
    """Load the admitted export; missing or unreviewed material never becomes demo data."""
    root = root or collection_root()
    path = root / "exports/municipal-decisions.json"
    raw = path.read_bytes()
    data = json.loads(raw)
    if data.get("schema_version") != "1.0.0" or not data.get("topic_graph"):
        raise ValueError("The reviewed decision collection or topic graph is unavailable.")
    graph = data["topic_graph"]
    for rows in (data["episodes"], data["claims"], graph["nodes"], graph["assignments"], graph["scenarios"]):
        if any(row.get("review_status") != "codex_source_reviewed" for row in rows):
            raise ValueError("The collection contains material without completed source review.")
    # Municipality boundaries also apply to saved histories, not only UI filters.
    episodes = {e["id"]: e for e in data["episodes"]}
    for story in graph["scenarios"]:
        if any(episodes[event["source_episode_id"]]["municipality_id"] != story["municipality_id"]
               for event in story["events"]):
            raise ValueError("A decision history crosses municipality boundaries.")
    connection_path = root / "data/DECISION_CONNECTIONS.json"
    connections = None
    if connection_path.exists():
        connections = json.loads(connection_path.read_text(encoding="utf-8"))
        validate_connections(connections, data, hashlib.sha256(raw).hexdigest())
    entity_path = root / "data/CROSS_DOCUMENT_ENTITIES.json"
    entities = None
    if entity_path.exists():
        entities = json.loads(entity_path.read_text(encoding="utf-8"))
        validate_entities(entities, data, hashlib.sha256(raw).hexdigest())
    # The page needs the reviewed collection, not the much larger pending inventory.
    result = {key: data[key] for key in (
        "schema_version", "municipalities", "meetings", "episodes", "claims",
        "evidence", "uncertainties", "topic_graph",
    )}
    result["decision_connections"] = connections
    result["cross_document_entities"] = entities
    presentation_path = root / "hebrew_ui/PRESENTATION.json"
    presentation_raw = presentation_path.read_bytes()
    presentation = json.loads(presentation_raw)
    validation = json.loads((presentation_path.parent / "FINAL_VALIDATION.json").read_text(encoding="utf-8"))
    source_hashes = {
        "exports/municipal-decisions.json": hashlib.sha256(raw).hexdigest(),
        "data/DECISION_CONNECTIONS.json": hashlib.sha256(connection_path.read_bytes()).hexdigest(),
        "data/CROSS_DOCUMENT_ENTITIES.json": hashlib.sha256(entity_path.read_bytes()).hexdigest(),
    }
    validate_hebrew_presentation(presentation, result, source_hashes, validation,
                                hashlib.sha256(presentation_raw).hexdigest())
    result["hebrew_presentation"] = presentation
    # New reviewed context can be admitted without rewriting earlier semantic
    # exports or their Hebrew audit. The separate receipt binds these exact pairs.
    extra_path = root / "data/ADDITIONAL_CONNECTIONS.json"
    result["additional_connections"] = None
    if extra_path.exists():
        extra_raw = extra_path.read_bytes()
        extra = json.loads(extra_raw)
        receipt = json.loads(extra_path.with_name("ADDITIONAL_CONNECTIONS_REVIEW.json").read_text(encoding="utf-8"))
        validate_additional_connections(extra, receipt, result, hashlib.sha256(raw).hexdigest(),
                                        hashlib.sha256(extra_raw).hexdigest())
        result["additional_connections"] = extra
    highlights_path = root / "data/SOURCE_HIGHLIGHTS.json"
    if highlights_path.exists():
        highlights_raw = highlights_path.read_bytes()
        highlights = json.loads(highlights_raw)
        receipt = json.loads(highlights_path.with_name("SOURCE_HIGHLIGHTS_REVIEW.json").read_text(encoding="utf-8"))
        validate_source_highlights(highlights, receipt, result, hashlib.sha256(raw).hexdigest(),
                                   hashlib.sha256(highlights_raw).hexdigest())
        result["source_highlights"] = highlights
    passages_path = root / "data/ITEM_SOURCE_PASSAGES.json"
    if passages_path.exists():
        passages_raw = passages_path.read_bytes()
        passages = json.loads(passages_raw)
        receipt = json.loads(passages_path.with_name("ITEM_SOURCE_PASSAGES_REVIEW.json").read_text(encoding="utf-8"))
        validate_item_source_passages(passages, receipt, result, hashlib.sha256(raw).hexdigest(),
                                      hashlib.sha256(presentation_raw).hexdigest(),
                                      hashlib.sha256(passages_raw).hexdigest())
        result["item_source_passages"] = passages
    return result


def validate_item_source_passages(passages: dict, receipt: dict, collection: dict,
                                  collection_digest: str, presentation_digest: str,
                                  artifact_digest: str) -> None:
    """Bind each evidence viewport to its exact displayed Hebrew text.

    Review, not rectangle geometry, establishes support. These checks prevent a
    later summary, another item, or a changed image inheriting that judgment.
    """
    he = collection["hebrew_presentation"]
    episodes = {e["id"]: e for e in collection["episodes"]}
    evidence = {e["id"]: e for e in collection["evidence"]}
    expected = {"record:" + e["id"]: (e["id"], "record", he["records"][e["id"]]["summary"])
                for e in collection["episodes"]}
    for story in collection["topic_graph"]["scenarios"]:
        for event in story["events"]:
            if event["record_kind"] == "reported_prior_event":
                expected["event:" + event["id"]] = (event["source_episode_id"], "reported_prior_event",
                                                    he["prior_events"][event["id"]]["text"])
    views = passages.get("views", {})
    corrections = passages.get("presentation_corrections", {})
    if (passages.get("review_status") != "codex_source_reviewed"
            or passages.get("collection_sha256") != collection_digest
            or passages.get("presentation_sha256") != presentation_digest
            or receipt.get("status") != "complete"
            or receipt.get("independent_source_review") is not True
            or receipt.get("artifact_sha256") != artifact_digest
            or receipt.get("collection_sha256") != collection_digest
            or receipt.get("presentation_sha256") != presentation_digest
            or set(views) != set(expected)
            or set(receipt.get("view_ids", [])) != set(expected)
            or corrections != receipt.get("presentation_corrections", {})):
        raise ValueError("Item source passages lack their exact independent source review.")
    original_copy = {key: value[2] for key, value in expected.items()}
    original_copy.update({"story:" + key: value["description"] for key, value in he["stories"].items()})
    for key, correction in corrections.items():
        if (key not in original_copy or correction.get("original_text_he") != original_copy[key]
                or correction.get("decision") != "corrected" or not correction.get("final_text_he")
                or not correction.get("reason_he") or not receipt.get("adjudication_sha256")):
            raise ValueError("A display correction lacks its source adjudication binding.")
    for key, view in views.items():
        eid, kind, text = expected[key]
        text = corrections.get(key, {}).get("final_text_he", text)
        if (view.get("id") != key or view.get("episode_id") != eid or view.get("kind") != kind
                or view.get("text_he") != text
                or view.get("text_sha256") != hashlib.sha256(text.encode()).hexdigest()
                or view.get("coverage") not in ("supported", "partial")
                or not view.get("passages")
                or (view["coverage"] == "partial" and not view.get("missing_fragments_he"))):
            raise ValueError("A source view differs from its reviewed item text or has unresolved support.")
        for part in view["passages"]:
            ev = evidence.get(part.get("evidence_id"), {})
            page = next((p for p in ev.get("page_locators", []) if p["page"] == part.get("page")), {})
            if (ev.get("document_id") != episodes[eid]["document_id"]
                    or not page or part.get("image_sha256") != page["image_sha256"]
                    or not part.get("quote_he") or not part.get("regions")
                    or not isinstance(part.get("image_width"), int) or part["image_width"] <= 0
                    or not isinstance(part.get("image_height"), int) or part["image_height"] <= 0):
                raise ValueError("An item source passage points to an unrelated or changed source page.")
            for rect in part["regions"]:
                if (len(rect) != 4 or not all(isinstance(x, (float, int)) and math.isfinite(x) for x in rect)
                        or not (0 <= rect[0] < rect[2] <= 1 and 0 <= rect[1] < rect[3] <= 1)):
                    raise ValueError("Item passage coordinates are outside the original page.")


def validate_source_highlights(highlights: dict, receipt: dict, collection: dict,
                               collection_digest: str, artifact_digest: str) -> None:
    """Check the source-image review binding, then its usable page geometry."""
    evidence = {row["id"]: row for row in collection["evidence"]}
    if (highlights.get("review_status") != "codex_source_reviewed"
            or highlights.get("collection_sha256") != collection_digest
            or receipt.get("status") != "complete"
            or receipt.get("independent_source_review") is not True
            or receipt.get("artifact_sha256") != artifact_digest
            or receipt.get("collection_sha256") != collection_digest
            or set(receipt.get("evidence_ids", [])) != set(evidence)
            or set(highlights.get("items", {})) != set(evidence)):
        raise ValueError("Source highlights lack their completed independent image review.")
    for eid, pages in highlights["items"].items():
        expected = {str(p["page"]): p for p in evidence[eid]["page_locators"]}
        if set(pages) != set(expected):
            raise ValueError("Source highlights reference unrelated or missing pages.")
        for page, entry in pages.items():
            if (entry.get("status") != "located" or not entry.get("regions")
                    or entry.get("image_sha256") != expected[page]["image_sha256"]
                    or not isinstance(entry.get("image_width"), int) or entry["image_width"] <= 0
                    or not isinstance(entry.get("image_height"), int) or entry["image_height"] <= 0):
                raise ValueError("A source highlight has no reviewed image geometry.")
            for rect in entry["regions"]:
                if (len(rect) != 4 or not all(isinstance(x, (float, int)) and math.isfinite(x) for x in rect)
                        or not (0 <= rect[0] < rect[2] <= 1 and 0 <= rect[1] < rect[3] <= 1)):
                    raise ValueError("Source highlight coordinates are outside the original page.")


def validate_additional_connections(extra: dict[str, Any], receipt: dict[str, Any],
                                    collection: dict[str, Any], collection_digest: str,
                                    artifact_digest: str) -> None:
    """Require a completed source-review receipt for every additional pair."""
    validate_connections(extra, collection, collection_digest)
    if (extra.get("language") != "he" or receipt.get("language") != "he"
            or receipt.get("status") != "complete"
            or receipt.get("artifact_sha256") != artifact_digest
            or receipt.get("collection_sha256") != collection_digest):
        raise ValueError("Additional connections lack their complete Hebrew source review.")
    accepted = {row["connection_id"]: row for row in receipt.get("admitted", [])}
    if len(accepted) != len(extra["connections"]):
        raise ValueError("Additional connections do not match the admitted review scope.")
    for link in extra["connections"]:
        row = accepted.get(link["id"], {})
        if (row.get("decision") != "supported" or row.get("episode_ids") != link["episode_ids"]
                or row.get("relations") != link["relations"]):
            raise ValueError("An additional pair differs from its supported source judgment.")


def validate_hebrew_presentation(presentation: dict[str, Any], collection: dict[str, Any],
                                 source_hashes: dict[str, str], validation: dict[str, Any],
                                 presentation_digest: str) -> None:
    """Require the independently reviewed Hebrew copy for these exact sources.

    This checks admission and coverage, not linguistic correctness. That judgment
    is recorded separately against the original Hebrew page images.
    """
    if (presentation.get("language") != "he"
            or presentation.get("review_status") != "codex_source_reviewed"
            or presentation.get("source_hashes") != source_hashes):
        raise ValueError("Hebrew presentation is unreviewed or stale.")
    if (validation.get("validation_status") != "complete"
            or validation.get("unresolved_count") != 0
            or validation.get("presentation_sha256") != presentation_digest):
        raise ValueError("Hebrew presentation does not match its completed source review.")
    graph = collection["topic_graph"]
    connections = collection["decision_connections"]
    entities = collection["cross_document_entities"]
    expected = {
        "records": {e["id"] for e in collection["episodes"]},
        "municipalities": {e["municipality_id"] for e in collection["episodes"]},
        "statuses": {e["procedural_status"] for e in collection["episodes"]},
        "stories": {s["id"] for s in graph["scenarios"]},
        "prior_events": {e["id"] for s in graph["scenarios"] for e in s["events"]
                         if e["record_kind"] == "reported_prior_event"},
        "groups": {g["id"] for g in connections["groups"]},
        "relations": {json.dumps([r["reason"], r["limits"]], ensure_ascii=False, separators=(",", ":"))
                      for c in connections["connections"] for r in c["relations"]},
        "profiles": {p["id"] for p in entities["profiles"]},
        "roles": {o["role"] for p in entities["profiles"] for o in p["occurrences"]},
        "qualifiers": {q for c in collection["claims"] for q in c["qualifications"]},
    }
    for section, keys in expected.items():
        if set(presentation.get(section, {})) != keys:
            raise ValueError(f"Hebrew presentation coverage is incomplete: {section}.")
    if any(not record.get("subject") or not record.get("summary")
           for record in presentation["records"].values()):
        raise ValueError("A Hebrew decision summary is empty.")


def validate_entities(entity_data: dict[str, Any], collection: dict[str, Any], digest: str) -> None:
    """Validate presentation boundaries without inventing entity identity.

    Each occurrence is separately source-reviewed. A profile collects mentions
    of one anchor; it does not turn their decisions into a single project.
    """
    if (entity_data.get("review_status") != "codex_source_reviewed"
            or entity_data.get("collection_sha256") != digest):
        raise ValueError("Entity profiles are unreviewed or belong to another collection.")
    episodes = {e["id"]: e for e in collection["episodes"]}
    evidence = {e["id"]: e for e in collection["evidence"]}
    seen = set()
    for profile in entity_data["profiles"]:
        if profile["id"] in seen or profile.get("review_status") != "codex_source_reviewed":
            raise ValueError("An entity profile is duplicated or unreviewed.")
        seen.add(profile["id"])
        if profile["kind"] not in {"person", "place", "organization", "funding_body", "project", "programme", "theme"}:
            raise ValueError("An entity profile has an unknown kind.")
        occurrences = profile["occurrences"]
        ids = [o["episode_id"] for o in occurrences]
        if (len(ids) != len(set(ids)) or set(ids) != set(profile["episode_ids"])
                or any(e not in episodes for e in ids)):
            raise ValueError("An entity profile has invalid occurrences.")
        if any(episodes[e]["municipality_id"] != profile["municipality_id"] for e in ids):
            raise ValueError("An entity profile crosses municipality boundaries.")
        if len({episodes[e]["document_id"] for e in ids}) < 2:
            raise ValueError("A cross-document profile needs at least two documents.")
        for occurrence in occurrences:
            ep = episodes[occurrence["episode_id"]]
            if (occurrence.get("review_status") != "codex_source_reviewed"
                    or not occurrence.get("role") or not occurrence.get("source_refs")):
                raise ValueError("An entity occurrence lacks reviewed role evidence.")
            refs = occurrence["evidence_ids"]
            if not refs or not set(ep["evidence_ids"]) & set(refs):
                raise ValueError("An entity occurrence lacks its own source evidence.")
            if any(r not in evidence or evidence[r]["document_id"] != ep["document_id"] for r in refs):
                raise ValueError("An entity occurrence cites another document.")
            for ref in occurrence["source_refs"]:
                if (ref["evidence_id"] not in refs
                        or ref["physical_page"] not in evidence[ref["evidence_id"]]["physical_pages"]):
                    raise ValueError("An entity occurrence cites an unrelated page.")


def validate_connections(connection_data: dict[str, Any], collection: dict[str, Any], digest: str) -> None:
    """Fail closed on stale, provisional, mixed-city, or unsupported group membership.

    This is a presentation integrity check. The separate source judgments, not
    this function, establish the semantic support for a connection.
    """
    if (connection_data.get("review_status") != "codex_source_reviewed"
            or connection_data.get("collection_sha256") != digest):
        raise ValueError("Decision connections are unreviewed or belong to another collection.")
    episodes = {e["id"]: e for e in collection["episodes"]}
    evidence = {e["id"]: e for e in collection.get("evidence", [])}
    edges = set()
    for link in connection_data["connections"]:
        ids = link["episode_ids"]
        if len(ids) != 2 or len(set(ids)) != 2 or any(e not in episodes for e in ids):
            raise ValueError("A decision connection has invalid endpoints.")
        if any(episodes[e]["municipality_id"] != link["municipality_id"] for e in ids):
            raise ValueError("A decision connection crosses municipality boundaries.")
        if link.get("review_status") != "codex_source_reviewed" or not link.get("relations"):
            raise ValueError("A decision connection has no completed source review.")
        supporting = {ref for eid in ids for ref in episodes[eid]["evidence_ids"]}
        documents = {episodes[eid].get("document_id") for eid in ids}
        # A shared committee heading may be on the preceding page. Its reviewed
        # context citation is allowed only inside an endpoint's source document.
        contextual = {ref for ref, ev in evidence.items()
                      if ev.get("source_document_id", ev.get("document_id")) in documents
                      and ev.get("source_document_id", ev.get("document_id")) is not None}
        if not set(link["evidence_ids"]).issubset(supporting | contextual) or not link["evidence_ids"]:
            raise ValueError("A decision connection cites unrelated evidence.")
        if any(not set(episodes[eid]["evidence_ids"]) & set(link["evidence_ids"]) for eid in ids):
            raise ValueError("A decision connection lacks evidence for one endpoint.")
        for relation in link["relations"]:
            if relation["level"] not in {"identity", "dependency", "context", "bundle"}:
                raise ValueError("A decision connection has an unknown meaning.")
            edges.add((frozenset(ids), relation["relation"]))
    for group in connection_data.get("groups", []):
        ids = group["episode_ids"]
        if len(ids) < 2 or len(ids) != len(set(ids)):
            raise ValueError("A connection group has invalid members.")
        if group.get("review_status") != "codex_source_reviewed" or any(
                e not in episodes or episodes[e]["municipality_id"] != group["municipality_id"] for e in ids):
            raise ValueError("A connection group is unreviewed or crosses municipality boundaries.")
        # Context is not transitive: every grouped pair needs this exact reviewed relation.
        if any((frozenset(pair), group["relation"]) not in edges for pair in combinations(ids, 2)):
            raise ValueError("A connection group assumes an unsupported transitive connection.")


def source_file(evidence_id: str, page: int | None = None) -> tuple[Path, str]:
    """Resolve only recorded evidence and verify its bytes before serving it."""
    evidence = next((e for e in load_decision_collection()["evidence"] if e["id"] == evidence_id), None)
    if evidence is None:
        raise FileNotFoundError("Source evidence was not found in the reviewed collection.")
    if page is None:
        path = registered_asset(evidence["original_path"]).resolve()
        expected = evidence["document_sha256"]
        media_type = "application/pdf"
    else:
        locator = next((p for p in evidence["page_locators"] if p["page"] == page), None)
        if locator is None:
            raise FileNotFoundError("The requested page is not supporting evidence for this record.")
        root = collection_root()
        evidence_root = (root / "evidence").resolve()
        path = (root / locator["image_path"]).resolve()
        if not path.is_relative_to(evidence_root):
            raise ValueError("The evidence image is outside the collection.")
        expected = locator["image_sha256"]
        media_type = "image/png"
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("The source file has changed since its review.")
    return path, media_type


def render_narratives_page(original_html: str, collection: dict[str, Any] | None) -> str:
    """Use the original /ask design system, with its narrative workspace active.

    The old GIS and query workspace remains available at /ask?view=map. Its
    JavaScript is not run in narrative mode, so mock answers cannot overwrite
    the reviewed account and loading this page cannot start model inference.
    """
    assets = Path(__file__).parent
    head = original_html.split("</head>", 1)[0]
    head = head.replace("<title>לוח מחוונים עירוני</title>", "<title>החלטות ברשות · הסיפור והמקור</title>")
    css = (assets / "rag_dashboard_narratives.css").read_text(encoding="utf-8")
    markup = (assets / "rag_dashboard_narratives.html").read_text(encoding="utf-8")
    javascript = (assets / "rag_dashboard_narratives.js").read_text(encoding="utf-8")
    # JSON stays data even when a source passage contains HTML or a script terminator.
    payload = json.dumps(collection, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("<", "\\u003c").replace("&", "\\u0026")
    return (head + "<style>" + css + "</style></head><body class=\"narrativeMode\">"
            + markup + '<script type="application/json" id="decision-collection">' + payload
            + "</script><script>" + javascript + "</script></body></html>")
