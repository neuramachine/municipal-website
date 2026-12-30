"""Private, on-demand view of a live Desk transfer. Never a resident search input."""
from pathlib import Path
import json

import decision_history
from desk_scope import fingerprint
from store import require, sha

FORMAT = "decision-desk.private-knowledge.v1"


def live(work, file):
    """No cached exports as authority. Validate again immediately before reuse."""
    receipt = decision_history.validate(work, file)
    raw = Path(file).read_bytes()
    require(receipt["valid"] and sha(raw) == receipt["sha256"], "Changed transfer")
    data = json.loads(raw)
    rights, verification = data["permissions"], data["verification"]
    require(data["private"] and rights["restrictions"] == "private_register_only"
            and all(rights[k] is False for k in ("website_use", "resident_display", "search",
                                                 "generated_answers", "publication", "deployment"))
            and verification["status"] == "verified" and verification["evidence_review"] in (2, 3, 4)
            and (not data["prior_processing"] or receipt.get("recovery")), "Unqualified transfer")
    src = data["source"]
    source = dict(doc=src["doc"], sha256=src["sha256"], publisher=src["publisher"],
                  pages=src["physical_pages"], evidence_manifest=src["manifest"],
                  input_binding=src["input_binding"], provenance=src["provenance"])
    # Revalidate a whole source on evidence, processor, review, permission or provenance changes.
    base = fingerprint([FORMAT, source, data["municipality"], data["processing_revision"], verification,
                        rights, receipt.get("recovery", {}).get("proof"), data["synthetic"]])
    records = {}
    for item in data["decisions"]:
        key = item["register_id"]
        evidence = [dict(p, id=pid) for pid, p in zip(item.get("evidence_ids", item["operative"]),
                                                       item["proof"], strict=True)]
        if verification["evidence_review"] >= 3:
            for p in evidence:
                p["role"] = item["evidence_roles"][p["id"]]
                if verification["evidence_review"] == 4:
                    p["regions"] = item["regions"][p["id"]]
        kinds = {f["kind"] for f in item["facts"]}
        unknown = [k for k in ("vote", "amount", "condition") if k not in kinds]
        if item["decision_day"] is None:
            unknown.append("decision_day")
        # The authoritative text lives once per passage. Fact.proof is local to this decision.
        records[key] = dict(
            revision=item["revision"], dependency=fingerprint([base, key, item["revision"]]),
            locator=item["evidence_locator"], reviewed_english=evidence,
            facts=item["facts"], interpretation={k: item[k] for k in (
                "authority", "subject", "reference", "outcome", "scope", "date_role", "decision_day")},
            limitations=item["limitations"], no_verified_value=unknown, reviewed_links=item["relationships"],
            discovery=dict(topics=item["topics"], identifier_facts=[
                i for i, f in enumerate(item["facts"]) if f["kind"] in ("identifier", "reference")]))
        if verification["evidence_review"] == 4:
            records[key]["interpretation"]["recorded_by"] = item["recorded_by"]
        if verification["evidence_review"] >= 3:
            records[key].update(anchor=item["anchor"], table=item["table"], depends=item["depends"],
                                reference_proofs=item["reference_proofs"])
    return dict(format=FORMAT, private=True, synthetic=data["synthetic"], transfer_sha256=receipt["sha256"],
                municipality=data["municipality"], source=source, processing_revision=data["processing_revision"],
                previous=data["prior_processing"], verification=verification, permissions=rights,
                meeting=data["meeting"], decisions=records)


def dependencies(view):
    """The only prior state a consumer needs. No quotations or personal fields."""
    return {key: dict(revision=item["revision"], dependency=item["dependency"])
            for key, item in view["decisions"].items()}


def changes(previous, current):
    """Compare one source at a time. Pass None on withdrawal, failed validation or loss of access."""
    now = dependencies(current) if current else {}
    invalidate = {k: row for k, row in previous.items() if now.get(k) != row}
    refresh = {k: row for k, row in now.items() if previous.get(k) != row}
    # An external link is a reviewed attestation directed at exactly one earlier revision.
    prior = [dict(id=link["prior"], revision=link["prior_revision"], relation=link["relation"],
                  review_sha256=link["review_sha256"])
             for item in (current["decisions"].values() if current else ())
             for link in item["reviewed_links"] if link["relation"] in ("corrects", "withdraws", "supersedes")]
    return dict(invalidate=invalidate, refresh=refresh, invalidate_prior=prior)

