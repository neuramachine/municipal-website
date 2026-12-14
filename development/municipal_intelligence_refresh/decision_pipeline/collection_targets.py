"""Read Collection Desk's recorded coverage. Never classify a title, role or discovery hint."""

import hashlib
import json
from datetime import date
from pathlib import Path

# Same IDs as collection/review.py COVERAGE, in the display order of collection/app.js.
TARGETS = {
    "council": "Council minutes",
    "signed_audit": "Signed FY2025 statements",
    "planning": "Planning instructions",
    "programme": "Annual work programmes",
    "budget_book": "Budget proposal or schedule",
    "adoption": "Council budget adoption",
    "ministry": "Ministry budget approval",
}


def reviewed(meta, city, digest):
    """Read the stored winner, never an earlier proposal or a pending review."""
    receipt = meta["collection_review"]
    history = receipt["judgments"]
    choice = receipt["selection"]
    selected = history[choice]["body"]
    claims = meta["verified_coverage"]
    dates = meta["verified_source_dates"]
    if not (
        receipt["city"] == city
        and receipt["original_sha256"] == digest
        and choice in ("initial", "independent")
        and receipt["validation"] == ("confirmed" if choice == "initial" else "corrected")
        and history.get("adjudicate", {}).get("body", {}).get("choose", "initial") == choice
        and history["initial"]["body"]["sha256"] == history["independent"]["body"]["sha256"] == digest
        and history["independent"]["body"]["source_only"] is True
        and history["proof"]["body"]["accept"] is True
        and selected["decision"] == "retain"
        and selected["municipality"] == city
        and selected["coverage"] == claims
        and selected["dates"] == dates
    ):
        return {}
    if "adjudicate" not in history:
        # Collection Desk compares the target and its date field. Supporting
        # observations can differ in wording between the two source readings.
        other = history["independent"]["body"]
        if (
            other["decision"] != "retain"
            or other["municipality"] != city
            or other["dates"] != dates
            or {k: v["date_field"] for k, v in other["coverage"].items()}
            != {k: v["date_field"] for k, v in claims.items()}
        ):
            return {}
    result = {}
    for kind in TARGETS.keys() & claims.keys():
        claim = claims[kind]
        when = dates[claim["date_field"]]
        year = int(when) if len(when) == 4 and when.isdigit() else date.fromisoformat(when).year
        if kind == "signed_audit" and year != 2025:
            continue
        if kind in ("planning", "programme") and year < 2023:
            continue
        if claim["evidence"].strip():
            result[kind] = dict(
                years=[year], source="Collection Desk review", evidence=claim["evidence"]
            )
    return result


def inventory(desk):
    """Use the same checked inventory behind Collection Desk's historical gap matrix."""
    if not desk.execute("select 1 from sqlite_master where type='table' and name='meta'").fetchone():
        return {}, None
    settings = dict(desk.execute("select * from meta where key in ('checkpoint','matrix')"))
    if not settings:
        return {}, None
    try:
        number = int(settings["checkpoint"])
        matrix = Path(json.loads(settings["matrix"]))
        root = matrix.parent
        checkpoint = json.loads((root / f"checkpoint-{number}-readback.json").read_text())
        proof = json.loads(
            (root / Path(checkpoint["municipality_gap_table_source_proof"]).name).read_text()
        )
        source = root / Path(proof["planning_and_programme_coverage"]).name
        raw = source.read_bytes()
        if (
            Path(checkpoint["municipality_gap_table"]).name != matrix.name
            or hashlib.sha256(matrix.read_bytes()).hexdigest() != proof["matrix_sha256"]
            or proof["matrix_sha256"] != checkpoint["municipality_gap_table_sha256"]
            or hashlib.sha256(raw).hexdigest() != proof["planning_and_programme_coverage_sha256"]
        ):
            raise ValueError("Inventory checksum mismatch")
        result = {}
        for item in json.loads(raw)["items"]:
            for kind, field in (
                ("planning", "planning_instruction_documents"),
                ("programme", "annual_work_programme_documents"),
            ):
                for entry in item[field]:
                    years = sorted({int(y) for y in entry["years"] if int(y) >= 2023})
                    if years:
                        result.setdefault((item["municipality"], entry["document_id"]), {})[kind] = (
                            entry.get("original_sha256"),
                            dict(
                                years=years,
                                source=f"Collection Desk inventory {number}",
                                evidence=source.name,
                            ),
                        )
        return result, None
    except (OSError, KeyError, ValueError, TypeError):
        return (
            {},
            "Collection Desk's historical inventory could not be verified. Check the checkpoint files and sync again.",
        )


def coverage(meta, city, doc, digest, previous, root):
    # Explicitly empty coverage supersedes historical classifications too.
    result = {}
    try:
        if len(digest) != 64:
            return {}
        if "collection_review" in meta or "verified_coverage" in meta:
            return reviewed(meta, city, digest)
        if doc == "doc-" + digest[:20]:
            for kind, (original, claim) in previous.get((city, doc), {}).items():
                if original is None or original == digest:
                    result[kind] = claim
        # Earlier archive imports recorded reviewed held council meetings directly.
        # Require their bound source and review receipt, never a meeting date alone.
        if "source_reviewed_held_council_record_fields" in meta:
            row = meta["source_reviewed_held_council_record_fields"]
            verified = row["verified_fields"]
            fields = row["original_date_and_role_fields"]
            when = fields["actual_held_meeting_date_iso"]
            if (
                row["document_id"] != doc
                or row["source_sha256"] != digest
                or verified["catalog_date_role"] != "original_printed_held_meeting_date"
                or verified["catalog_date"] != when
            ):
                return result
            ref = row["independent_source_review"]
        elif "independently_verified_held_council_meeting" in meta:
            row = meta["independently_verified_held_council_meeting"]
            if row["original_sha256"] != digest:
                return result
            fields = row["fields"]
            when = fields["held_meeting_date_iso"]
            ref = row["source"]
        else:
            return result
        receipt = Path(ref["path"]).resolve()
        if not receipt.is_relative_to(root):
            return result
        raw = receipt.read_bytes()
        if hashlib.sha256(raw).hexdigest() == ref["sha256"] and any(
            item.get("document_id", doc) == doc
            and item["source_sha256"] == digest
            and item["hashes_verified"] is True
            and item["fields"] == fields
            for item in json.loads(raw)["items"]
        ):
            result["council"] = dict(
                years=[date.fromisoformat(when).year],
                source="Reviewed council record",
                evidence=receipt.name,
            )
        return result
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        # A missing or malformed receipt cannot enroll a document in a targeted batch.
        return result
