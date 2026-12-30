"""Group official attachment deliveries by exact original and archive readback."""

from argparse import ArgumentParser
from collections import Counter
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sqlite3

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[3]
DB = DATA / "database/corpus.sqlite3"
STOP = HERE.parents[1] / "thin-business-directories" / "STOP"


def read(path):
    return json.loads(path.read_bytes())


def add_source(originals, hit, sources):
    fingerprint = hit["sha256"]
    candidate = originals.setdefault(fingerprint, {"sha256": fingerprint, "physical_path": hit["path"],
                                                    "media": hit["media"], "bytes": hit["bytes"],
                                                    "official_links": []})
    for source in sources:
        if source not in candidate["official_links"]:
            candidate["official_links"].append(source)


def add_direct_publisher_sources(delta, originals, document_hashes, delivered_urls):
    for manifest in sorted(delta.glob("*/source-only.json")):
        for item in read(manifest)["items"].values():
            if item.get("direct_government_original"):
                relationship = "direct_government_original"
            elif item.get("direct_municipal_original"):
                relationship = "direct_municipal_original"
            else:
                continue
            if STOP.exists():
                raise SystemExit(42)
            receipt = Path(item["receipt"])
            delivery = read(receipt)
            if item.get("official_download_forms_proof"):
                # Catalogue forms identify downloads by a record ID and a request body.
                # The archive locator can also identify a later delivery under that same ID.
                ledger = read(Path(item["official_download_forms_proof"]))
                record_id = item["original_publisher_catalogue_id"]
                record = ledger["items"][str(record_id)]
                assert record["receipt"] == str(receipt)
                assert sha256(receipt.read_bytes()).hexdigest() == record["receipt_sha256"]
                assert delivery["http_status"] == 200 and delivery["city"] == item["municipality"]
                assert delivery["publisher_row"] == item["catalogue_row"]
                assert delivery["request_form"]["id"] == record_id
                assert delivery["official_catalogue_locator"] == item["official_catalogue_locator"]
                assert item["url"] in {
                    delivery["official_catalogue_locator"],
                    f'{delivery["official_catalogue_locator"]}:revision:{delivery["publisher_row"]["documentDate"][:10]}',
                }
                hit = {**delivery["original"], "media": item["media"]}
            else:
                hit = delivery["capture"]
                assert hit["http_status"] == 200 and hit["authentication"] == "none"
                assert hit["request_url"] == item["url"]
            assert all(hit[key] == item[key] for key in ("path", "sha256", "media"))
            if hit["sha256"] not in originals:
                with Path(hit["path"]).open("rb") as stream:
                    assert file_digest(stream, "sha256").hexdigest() == hit["sha256"]
            source = {"municipality": item["municipality"], "url": item["url"], "title_hint": "",
                      "family_cues": [], "year_cues": [], "intake": str(manifest),
                      "transfer_receipt": str(receipt), "relationship": relationship}
            if item.get("public_discovery_receipt"):
                source["brave_receipt"] = item["public_discovery_receipt"]
            add_source(originals, hit, [source])
            document_hashes.add(hit["sha256"])
            delivered_urls.add(item["url"])


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    target = args.output.resolve()
    assert target.is_relative_to(HERE) and not target.exists()
    if STOP.exists():
        raise SystemExit(42)
    originals, unreachable = {}, []
    document_hashes, delivered_urls = set(), set()
    prepared = set()
    verified_authorities = {}
    delta = HERE / "register-delta"
    for path in delta.glob("*/source-only.json"):
        prepared.update(item["sha256"] for item in read(path)["items"].values())
    for path in delta.glob("*/verified-import/verification.json"):
        packet = read(path)
        assert packet["passed"]
        for row in packet["items"]:
            verified_authorities.setdefault(row["sha256"], set()).add(row["municipality"])
    for path in sorted(delta.glob("*/intake.json")):
        for row in read(path)["items"]:
            c = row["candidate"]
            hit = row.get("capture") or {}
            source = {"municipality": c["city"], "url": c["url"], "title_hint": c["title_hint"],
                      "family_cues": c["families"], "year_cues": c["year_cues"],
                      "literal_parent_receipt": c["publisher_capture_receipt"],
                      "transfer_receipt": row["capture_receipt"], "intake": str(path)}
            if not hit.get("sha256"):
                unreachable.append({**source, "reason": row["failure"] or "Source did not deliver a saved body."})
                continue
            if row["state"] != "format_review_required":
                document_hashes.add(hit["sha256"])
                delivered_urls.add(c["url"])
            add_source(originals, {**hit, "media": row.get("detected_media") or hit["media"]}, [source])
    for manifest in sorted(delta.glob("*/source-intake-manifest.json")):
        ledger = manifest.with_name("direct-source-intake-readback.json")
        for row in read(ledger)["items"]:
            receipt = Path(row["receipt"])
            capture = read(receipt)
            source = {"municipality": row["municipality"], "url": row["url"], "title_hint": row["title_hint"],
                      "family_cues": [], "year_cues": [], "intake": str(ledger),
                      "brave_receipt": capture["lead"].get("direct_official_publisher_receipt"),
                      "transfer_receipt": str(receipt)}
            hit = capture.get("capture") or {}
            if row.get("sha256") and hit.get("http_status") == 200 and hit.get("media") == "application/pdf":
                assert hit["sha256"] == row["sha256"] and Path(hit["path"]).is_file()
                add_source(originals, hit, [source])
                document_hashes.add(row["sha256"])
                delivered_urls.add(row["url"])
            else:
                unreachable.append({**source, "reason": row["error"] or row["state"]})
    for ledger in sorted(HERE.glob("*-council-html-deliveries.json")):
        for row in read(ledger)["items"]:
            receipt = Path(row["capture_receipt"])
            capture = read(receipt)
            locator = row["official_register_binding"]
            authority = capture["lead"]["city"]
            source = {"municipality": authority, "url": row["url"], "title_hint": locator["publisher_row"],
                      "family_cues": ["protocols"], "year_cues": locator["year_hints"], "intake": str(ledger),
                      "literal_parent_receipt": locator["official_register_receipt"], "transfer_receipt": str(receipt)}
            if row["state"] == "received_html_original":
                hit = capture["capture"]
                assert hit["http_status"] == 200 and hit["sha256"] == row["sha256"] and Path(hit["path"]).is_file()
                add_source(originals, hit, [source])
                document_hashes.add(row["sha256"])
                delivered_urls.add(row["url"])
            else:
                unreachable.append({**source, "reason": row["failure"] or row["state"]})
    for path in sorted((HERE / "national-planning-deliveries").glob("round-*.json")):
        if path.stem.endswith("-native-intake"):
            continue
        for row in read(path)["items"]:
            if row["state"] != "original_needs_scope_review":
                unreachable.append({"url": row["url"], "transfer_receipt": row["capture_receipt"],
                                    "intake": str(path), "reason": row["failure"] or row["state"]})
                continue
            document_hashes.add(row["sha256"])
            delivered_urls.add(row["url"])
            add_source(originals, {**row, "media": "application/pdf"}, (
                {"municipality": lead["municipality"], "url": row["url"], "title_hint": lead["title"],
                 "family_cues": ["planning"], "year_cues": [], "intake": str(path),
                 "brave_receipt": lead["brave_receipt"], "transfer_receipt": row["capture_receipt"],
                 "relationship": "national_original_candidate_municipality_requires_source_review"}
                for lead in row["leads"]
            ))
    residual = HERE / "remaining-literal-publisher-attachments-readback.json"
    if residual.is_file():
        for row in read(residual)["items"]:
            locator = row["register_locator"]
            source = {"municipality": row["municipality"], "url": row["url"],
                      "title_hint": locator["literal_link"]["publisher_link_text"], "family_cues": [], "year_cues": [],
                      "intake": str(residual), "literal_parent_receipt": locator["publisher_receipt"],
                      "transfer_receipt": row["capture_receipt"], "relationship": row["relation"]}
            if row["status"] == "original_needs_scope_review":
                hit = read(Path(row["capture_receipt"]))["capture"]
                assert hit["sha256"] == row["sha256"]
                add_source(originals, hit, [source])
                document_hashes.add(hit["sha256"])
                delivered_urls.add(row["url"])
            else:
                unreachable.append({**source, "reason": row["failure"] or row["status"]})
    add_direct_publisher_sources(delta, originals, document_hashes, delivered_urls)
    counts = Counter()
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        for key, item in originals.items():
            rows = db.execute(
                "SELECT id,municipality,text_pages,retrieval_status FROM documents WHERE sha256=?", (key,)
            ).fetchall()
            candidate_authorities = ({source["municipality"] for source in item["official_links"]}
                                     | verified_authorities.get(key, set()))
            actual = [row for row in rows if row[1] in candidate_authorities and row[3] != "sealed_not_opened"]
            item["archive_bindings"] = actual
            if any(row[2] for row in actual):
                state = "has_searchable_matching_original"
            elif actual:
                state = "needs_searchable_text"
            elif rows:
                state = "existing_bytes_with_unresolved_authority_or_access"
            elif key in prepared:
                state = "staged_for_independent_source_review"
            elif key not in document_hashes:
                state = "delivered_body_format_needs_confirmation"
            else:
                state = "needs_source_review"
            item["status"] = state
            counts[state] += 1
    if STOP.exists():
        raise SystemExit(42)
    historical = [row for row in unreachable if row["url"] in delivered_urls]
    unresolved = [row for row in unreachable if row["url"] not in delivered_urls]
    unresolved_urls = {row["url"] for row in unresolved}
    with target.open("x") as stream:
        json.dump({"distinct_delivered_originals": len(originals), "status_counts": dict(counts),
                   "items": list(originals.values()), "failed_or_incomplete_url_deliveries": unresolved,
                   "distinct_unresolved_delivery_urls": len(unresolved_urls),
                   "prior_failures_with_later_saved_original": historical},
                  stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(target, len(originals), "distinct delivered files", dict(counts),
          len(unresolved_urls), "unresolved delivery URLs,", len(historical), "historical failed attempts with a saved original", flush=True)


if __name__ == "__main__":
    main()
