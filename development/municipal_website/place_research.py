"""Prepare location research ahead of municipal map publication. Runs outside the web server."""

import argparse
import fcntl
import hashlib
import json
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from municipal_context_map import store
from municipal_intelligence_refresh import corpus_api
from municipal_intelligence_refresh.decision_map.web_locations.discover import (
    investigate,
    page_plan_numbers,
)
from municipal_intelligence_refresh.decision_map.item_locations.source_scan import (
    SourceScan,
    resolve_addresses,
)
import citizen_semantics
import context_mode
import decision_geography
import geo_cache
import research_identity

DB = ROOT / "data/place-research.sqlite3"


def prepare(report=None):
    data = research_identity.project(context_mode.collection())
    evidence_by_id = {e["id"]: e for e in data["evidence"]}
    with decision_geography.connect() as graph:
        scanner = SourceScan(graph)
        cities = {
            city: decision_geography.overview(city)
            for (city,) in graph.execute("SELECT city FROM decision_map_overviews")
        }
    rows = []
    address_queries = defaultdict(set)
    with closing(sqlite3.connect(DB, timeout=30)) as cache:
        cache.execute("""CREATE TABLE IF NOT EXISTS place_research
            (source_key TEXT PRIMARY KEY, municipality TEXT NOT NULL, record_id TEXT NOT NULL,
             status TEXT NOT NULL, checked_at REAL NOT NULL, payload TEXT NOT NULL)""")
        cache.execute("""CREATE TABLE IF NOT EXISTS source_page_place_leads
            (municipality TEXT, record_id TEXT, directory_hash TEXT, pages_json TEXT,
             PRIMARY KEY(municipality,record_id))""")
        for record in data["episodes"]:
            rid, city = record["id"], record["municipality_id"]
            if city not in cities:
                continue
            params = dict(
                view="records",
                section="municipalities",
                record=rid,
                scope="record:" + rid,
                municipality=city,
            )
            context = citizen_semantics.map_context(
                store.context(params), params, data, store
            )
            context = geo_cache.decorate_context(
                decision_geography.context(context, params, data, cities[city])
            )
            if context["record_ids"] != [rid]:
                raise ValueError("Incorrect record selection: " + rid)
            row = dict(record=rid, city=city)
            rows.append(row)
            evidence = [
                evidence_by_id[k]
                for k in record["evidence_ids"]
                if evidence_by_id[k].get("document_sha256")
                and evidence_by_id[k].get("original_path")
            ]
            pages = scanner.inspect(city, evidence)
            address_queries[city].update(
                hit["query"]
                for page in pages
                for hit in page["candidates"]
                if hit["kind"] == "numbered_address"
            )
            with cache:
                cache.execute(
                    "INSERT OR REPLACE INTO source_page_place_leads VALUES(?,?,?,?)",
                    (
                        city,
                        rid,
                        scanner.directory_hash,
                        json.dumps(pages, ensure_ascii=False),
                    ),
                )
            row["source_pages_scanned"] = len(pages)
            row["page_candidates"] = sum(len(p["candidates"]) for p in pages)
            mapped = any(p["features"] for p in context["places"])
            unresolved = [p for p in context["places"] if not p["features"]]
            if mapped and not unresolved:
                row["status"] = "mapped"
                continue
            if not unresolved and (
                context["decision_map"].get("reviewed_no_site")
                or context["decision_map"].get("administrative_scope")
            ):
                row["status"] = "municipal_scope"
                continue
            if not evidence:
                row["status"] = "missing_source"
                continue
            city_name = cities[city]["name_he"]
            title = data["hebrew_presentation"]["records"][rid]["subject"]
            names = sorted(
                {
                    p["name_he"]
                    for p in unresolved
                    if p.get("name_he")
                    and p["name_he"] != city_name
                    and p.get("kind") not in {"municipality", "city", "settlement"}
                }
            )
            # Keep the original cache identity so earlier completed searches survive.
            identity = [
                city,
                rid,
                title,
                names,
                [
                    (
                        e["id"],
                        e["document_sha256"],
                        e["physical_pages"],
                        e.get("primary_page"),
                    )
                    for e in evidence
                ],
            ]
            if len(names) > 1:
                identity.append("per-place-search-v1")
            key = hashlib.sha256(
                json.dumps(identity, sort_keys=True).encode()
            ).hexdigest()
            prior = cache.execute(
                "SELECT status,payload FROM place_research WHERE source_key=?", (key,)
            ).fetchone()
            if prior and prior[0] == "ready_for_review":
                saved_leads = json.loads(prior[1]).get("page_number_leads")
                if saved_leads:
                    current_leads = page_plan_numbers(evidence)
                    if current_leads != saved_leads:
                        # Retain the old search for audit. Only refresh records
                        # whose search inputs actually changed.
                        key = hashlib.sha256(
                            json.dumps([key, current_leads], sort_keys=True).encode()
                        ).hexdigest()
                        prior = cache.execute(
                            "SELECT status,payload FROM place_research WHERE source_key=?",
                            (key,),
                        ).fetchone()
            row["source_key"] = key
            if prior and prior[0] == "ready_for_review":
                row["status"] = "cached"
                continue
            try:
                result = investigate(
                    rid,
                    city,
                    city_name,
                    title,
                    evidence,
                    names,
                    archive_search=corpus_api.archive,
                )
                status = (
                    "ready_for_review"
                    if result["web_results"]["status"] == "success"
                    and all(
                        w["status"] == "success"
                        for w in result["place_web_results"].values()
                    )
                    and not result["errors"]
                    else "retry"
                )
            except Exception as exc:
                status, result = "retry", {"error": str(exc)}
            with cache:
                cache.execute(
                    "INSERT OR REPLACE INTO place_research VALUES(?,?,?,?,?,?)",
                    (
                        key,
                        city,
                        rid,
                        status,
                        time.time(),
                        json.dumps(result, ensure_ascii=False),
                    ),
                )
            row["status"] = status
            print(rid, status, flush=True)
        resolve_addresses(cache, address_queries, cities)
    counts = dict(Counter(row["status"] for row in rows))
    if report:
        report.write_text(
            json.dumps(
                dict(
                    municipalities=len(cities),
                    decisions_in_collection=len(data["episodes"]),
                    outside_reviewed_map_scope=len(data["episodes"]) - len(rows),
                    counts=counts,
                    records=rows,
                ),
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
    print(counts, flush=True)
    return not (counts.get("retry") or counts.get("missing_source"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    # Serialize simultaneous preparation jobs without locking the live database.
    with DB.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        sys.exit(0 if prepare(args.report) else 1)
