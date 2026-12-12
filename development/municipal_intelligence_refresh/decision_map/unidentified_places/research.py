"""Collect unresolved decision places in a separate SQLite research queue."""
import argparse
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from collections import Counter
from contextlib import closing
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

import pymupdf

HERE = Path(__file__).resolve().parent
DEV = HERE.parents[2]
sys.path.insert(0, str(DEV))
from municipal_intelligence_refresh.progress_expansion.preview import PILOT, release_features
from municipal_intelligence_refresh.decision_map.unidentified_places import case_store

REGISTRY = HERE / "reviewed.json"
RESULTS = HERE / "follow-up-results.json"
QUEUE = HERE / "place-research.sqlite3"
WORD = re.compile(r"[^\W_](?:[^\W_]|[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7])*")


def tokens(text):
    for match in WORD.finditer(text):
        word = unicodedata.normalize("NFKD", match.group().casefold())
        yield "".join(c for c in word if not unicodedata.combining(c)), match.start(), match.end()


def occurrences(index, name):
    words = [t[0] for t in tokens(name)]
    if not words:
        return
    first = {words[0]}
    if re.fullmatch("[א-ת]{2,}", words[0]):
        first.update(prefix + words[0] for prefix in "ובכלמשה")
    for i, (word, start, _) in enumerate(index):
        if word in first:
            tail = index[i + 1:i + len(words)]
            if [t[0] for t in tail] == words[1:]:
                yield start, index[i + len(words) - 1][2]


def name_key(name):
    return tuple(t[0] for t in tokens(name))


def records(db, *, record=None, city=None):
    sql = """SELECT r.id record_id,i.city,c.label city_name,r.milestone,m.heading title,
        m.observed decision_date,m.sha sha256,m.pages,m.selector,m.body summary,i.place issue_place_hint,
        s.path source_path,s.original_url source_url,s.format
        FROM records r JOIN issues i ON i.id=r.issue JOIN cities c ON c.id=i.city
        JOIN milestones m ON m.id=r.milestone JOIN sources s ON s.sha=m.sha
        WHERE r.is_decision=1"""
    args = []
    if record:
        sql += " AND r.id=?"
        args.append(record)
    if city:
        sql += " AND i.city=?"
        args.append(city)
    for row in db.execute(sql + " ORDER BY i.city,r.id", args):
        data = dict(row)
        data["pages"] = sorted(set(json.loads(data["pages"])))
        yield data


def table_exists(db, name):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type='table'", (name,)).fetchone())


def city_offices(db, city):
    offices = []
    if table_exists(db, "published_preview_overviews"):
        row = db.execute("SELECT overview_json FROM published_preview_overviews WHERE city=?", (city,)).fetchone()
        if row and (office := json.loads(row[0]).get("municipal_office")):
            offices.append(office)
    if table_exists(db, "preview_office_references"):
        # Other decisions may supply the known office identity. Their relationship
        # to that address cannot be transferred to this decision.
        for raw, in db.execute("""SELECT DISTINCT o.office_json FROM preview_office_references o
                JOIN published_preview_decisions d ON d.id=o.record_id WHERE d.city=?""", (city,)):
            offices.append(json.loads(raw))
    return offices


def office_match(feature, office, city_name):
    points = office.get("points", [])
    ids = set(office.get("map_source_ids", [])) | {p.get("id") for p in points}
    if feature.get("id") and feature["id"] in ids:
        return "same_provider_feature"
    names = {name_key(office.get(k) or "") for k in ("name_he", "address_he")} - {(), name_key(city_name)}
    if any(name_key(feature.get(k) or "") in names for k in ("name_he", "address_he")):
        return "same_office_name_or_address"
    geometry = feature.get("geometry") or {}
    bounds = geometry.get("bounds", [])
    if geometry.get("type") == "point" and len(bounds) == 4 and bounds[:2] == bounds[2:]:
        # Allow only rounding of essentially the same point. A nearby building
        # or a point inside an area does not identify the municipal office.
        crs = str(geometry.get("crs"))
        tolerance = {"2039": 0.5, "4326": 0.000005}.get(crs)
        for p in points:
            if tolerance and str(p.get("crs")) == crs and all(
                    isinstance(p.get(k), (int, float)) and abs(p[k] - value) <= tolerance
                    for k, value in zip(("x", "y"), bounds[:2])):
                return "same_office_point"
    return None


def current_map(db, record, site, offices=None):
    rid = record["record_id"]
    features = release_features(db, rid)
    named_gaps = []
    office = None
    offices = list(city_offices(db, record["city"]) if offices is None else offices)
    if features is not None:
        origin = "published decision locations"
        named_gaps = [f["name_he"] for f in features if f.get("name_he") and not f.get("geometry")]
        if not features and table_exists(db, "preview_office_references"):
            row = db.execute("SELECT office_json FROM preview_office_references WHERE record_id=?", (rid,)).fetchone()
            if row:
                office = json.loads(row[0])["name_he"]
        if not features and not office:
            names = {item["name_he"] for item in offices if item.get("points") and item.get("name_he")}
            if len(names) == 1:
                office = names.pop()
    elif site:
        params = dict(research=1, progress_preview=1, municipality=record["city"], view="records",
                      record=rid, scope="record:" + rid, event="record-" + rid)
        with urlopen(site.rstrip("/") + "/context-api/context?" + urlencode(params), timeout=20) as response:
            ctx = json.load(response)
        if ctx.get("municipality_id") != record["city"] or ctx.get("record_ids") != [rid]:
            raise ValueError("Map response is for a different selection: " + rid)
        origin = "selected decision map"
        features = []
        for place in ctx["places"]:
            if place.get("features"):
                features.extend(place["features"])
            elif (place.get("name_he") and place.get("kind") not in {"municipality", "settlement", "city"}
                  and name_key(place["name_he"]) != name_key(record["city_name"])):
                named_gaps.append(place["name_he"])
        dm = ctx.get("decision_map", {})
        premises = dm.get("municipal_office") or {}
        if premises:
            offices.append(premises)
        # The single-decision map displays the office as orientation even
        # when the API has no explicit office_as_reference flag.
        civic_scope = any(dm.get(k) for k in ("office_as_reference", "administrative_scope", "reviewed_no_site"))
        if premises.get("points") and not named_gaps and (civic_scope or not ctx["places"]):
            office = premises.get("name_he") or True
    else:
        return {"state": "map_unchecked", "origin": "no stored edition for record", "sites": [],
                "office_reference": None, "office_feature_matches": [], "unlocated_names": []}
    sites = [{k: f[k] for k in ("id", "name_he", "kind", "orientation_only") if k in f}
             for f in features if f.get("geometry")]
    matches = []
    for feature in features:
        for premises in offices:
            basis = office_match(feature, premises, record["city_name"])
            if basis:
                matches.append(dict(feature_id=feature.get("id"), basis=basis, name=premises.get("name_he"),
                                    address=premises.get("address_he")))
                break
    if matches:
        state = "office_feature_needs_review"
    elif sites:
        orientation = all(s.get("orientation_only") or s.get("kind") in {"municipality", "settlement", "city"}
                          for s in sites)
        state = "orientation_only" if orientation else "site_on_map"
    else:
        state = "office_reference_only" if office else "no_record_site"
    return dict(state=state, origin=origin, sites=sites, office_reference=office, office_feature_matches=matches,
                unlocated_names=named_gaps)


def map_inventory(db, city):
    if not table_exists(db, "resident_local_maps"):
        return {}
    row = db.execute("SELECT json_extract(edition,'$.atlas.objects') FROM resident_local_maps WHERE city=?",
                     (city,)).fetchone()
    return json.loads(row[0]) if row and row[0] else {}


def cited_pages(record):
    path = Path(record["source_path"])
    if not path.is_file():
        return "missing_original", {}
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != record["sha256"]:
        raise ValueError("Original differs from timeline digest: " + str(path.resolve()))
    if record["format"].lower() != "pdf":
        return "needs_source_reading", {}
    with pymupdf.open(path) as doc:
        if any(type(p) is not int or not 1 <= p <= len(doc) for p in record["pages"]):
            raise ValueError("Cited page outside original: " + str(path.resolve()))
        # Native order keeps words split at a Hebrew hyphen adjacent. Every hit
        # is a page-level lead until the agenda item is checked on the image.
        texts = {p: doc[p - 1].get_text() for p in record["pages"]}
    status = "text_available" if texts and all(t.strip() for t in texts.values()) else "needs_source_reading"
    return status, texts


def page_mentions(names, pages):
    hits = []
    for page, (text, index) in pages.items():
        for name in dict.fromkeys(names):
            for start, end in occurrences(index, name):
                hits.append(dict(page=page, term=name, span=[start, end], matched_text=text[start:end],
                                 excerpt=text[max(0, start - 65):end + 100].strip()))
    return hits


def local_candidates(names, inventory):
    matches = []
    for key, obj in inventory.items():
        words = list(tokens(obj["name"]))
        matched = [n for n in names if next(occurrences(words, n), None) is not None]
        if matched:
            matches.append(dict(feature_id=key, name=obj["name"], layer=obj["layer"], geometry_type=obj["geometry"]["type"],
                                source_url=obj["url"], source=obj["source"], matched_names=matched, status="unreviewed"))
    return sorted(matches, key=lambda entry: entry["feature_id"])


def queries(names, city):
    result = []
    for name in dict.fromkeys(n.strip() for n in names if n.strip()):
        term = name if next(occurrences(list(tokens(name)), city), None) else f"{name} {city}"
        result.append(dict(text=term, brave="https://search.brave.com/search?" + urlencode({"q": term}),
                           google_maps="https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": term})))
    return result


def shared_terms(title, hint):
    """Find wording shared by the decision and its broader place hint, including uncatalogued names."""
    heading = list(tokens(title))
    matcher = SequenceMatcher(None, [t[0] for t in heading], [t[0] for t in tokens(hint)], autojunk=False)
    return [title[heading[i][1]:heading[i + size - 1][2]] for i, _, size in matcher.get_matching_blocks()
            if size and (size > 1 or len(heading[i][0]) > 3) and any(c.isalpha() for c in heading[i][0])]


def reviewed(entry, registry):
    judgments = registry.get("validation", {}).get("items", {})
    keys = entry.get("validation_items", [])
    for key in keys:
        item = judgments.get(key, {})
        final = item.get("final_label")
        if not final or final == "unable_to_judge" or not item.get("evidence") or not item.get("independent_label"):
            return False
        if item.get("result") == "confirmed" and item.get("initial_label") == item["independent_label"] == final:
            continue
        if item.get("result") != "corrected" or not item.get("adjudication"):
            return False
    return bool(keys)


def location_assessment(record, pages, registry):
    for entry in registry["decisions"]:
        if (entry["record_id"], entry["city"], entry["revision"]) != (
                record["record_id"], record["city"], case_store.revision(record)):
            continue
        if entry.get("decision_date") and entry["decision_date"] != record.get("decision_date"):
            continue
        if not reviewed(entry, registry):
            continue
        if entry["status"] == "municipal_site_confirmed":
            judgments = registry["validation"]["items"]
            if not entry.get("project_address") or not any(
                    judgments[k]["final_label"] in {"municipal_site_confirmed", "subject_at_municipal_premises"}
                    for k in entry["validation_items"]):
                continue
        elif entry["status"] not in {"context_identified", "site_identified", "no_specific_site", "evidence_gap"}:
            continue
        anchor = entry["anchor"]
        if anchor["page"] not in pages or not anchor["quote_he"].strip():
            continue
        if next(occurrences(pages[anchor["page"]][1], anchor["quote_he"]), None):
            return entry
        # The original digest and the page exist even for image-only minutes.
        # A committed visual review may identify the region independently of OCR.
        if anchor.get("method") == "visual_page" and anchor.get("locator"):
            return entry
    return None


def collect(record, map_info, source_status, texts, inventory, registry, extra_names=()):
    pages = {p: (s, list(tokens(s))) for p, s in texts.items()}
    heading = list(tokens(record["title"]))
    city_key = name_key(record["city_name"])
    leads = []
    for place in registry["places"]:
        if place["city"] != record["city"] or not reviewed(place, registry):
            continue
        # A parent organization is a discovery clue. The organization may have
        # several branches, even in one municipality.
        site_names = [place["name"], *place["site_names"], *place.get("former_names", [])]
        since = place.get("effective_from_month")
        date = record.get("decision_date") or ""
        organization_names = place["organization_names"] if not since or not date or date[:7] >= since else []
        terms = [*site_names, *organization_names]
        mentions = page_mentions(terms, pages)
        title_terms = [n for n in terms if next(occurrences(heading, n), None)]
        if not (mentions or title_terms):
            continue
        leads.append(dict(id=place["id"], origin="local name catalogue", identity=place, title_terms=title_terms,
                          mentions=mentions, local_candidates=local_candidates(site_names, inventory),
                          queries=queries(terms, record["city_name"])))
    for name in dict.fromkeys([*map_info["unlocated_names"], *extra_names]):
        if name.strip() and name_key(name) != city_key:
            leads.append(dict(id="mention:" + name, origin="unlocated map mention" if name in map_info["unlocated_names"]
                              else "submitted mention", term=name, mentions=page_mentions([name], pages),
                              local_candidates=local_candidates([name], inventory), queries=queries([name], record["city_name"])))
    # Also find names that occur only in the original, outside the curated alias
    # catalogue. A cited page can contain another agenda item. Its hits stay open.
    mapped_names = {name_key(s["name_he"]) for s in map_info["sites"] if s.get("name_he")}
    matched_ids = {c["feature_id"] for lead in leads for c in lead["local_candidates"]}
    inventory_names = {obj["name"] for key, obj in inventory.items()
                       if key not in matched_ids and name_key(obj["name"]) not in mapped_names | {city_key}}
    for name in sorted(inventory_names):
        hits = page_mentions([name], pages)
        if hits:
            same_name = {key: obj for key, obj in inventory.items() if obj["name"] == name}
            leads.append(dict(id="inventory:" + name, origin="place name on a cited page", term=name, mentions=hits,
                              local_candidates=local_candidates([name], same_name), queries=queries([name], record["city_name"])))
    # New names need a way into the queue even when the name catalogue is empty.
    # The issue hint can cover several decisions; its provenance stays visible.
    hint = record["issue_place_hint"] or ""
    hits = page_mentions([hint, *shared_terms(record["title"], hint)], pages)
    source_terms = list(dict.fromkeys(hit["term"] for hit in hits if name_key(hit["term"]) != city_key))
    mapped_titles = [list(tokens(s["name_he"])) for s in map_info["sites"] if s.get("name_he")]
    other_terms = [term for term in source_terms if not any(next(occurrences(t, term), None) for t in mapped_titles)]
    if map_info["state"] != "site_on_map" or leads or other_terms:
        leads.append(dict(id="decision", origin="decision title and broader timeline hint", term=hint,
                          mentions=hits, local_candidates=local_candidates(source_terms, inventory),
                          queries=queries([*source_terms, hint, record["title"]], record["city_name"])))
    version = case_store.revision(record)
    review = location_assessment(record, pages, registry)
    status = "review_needed" if leads else "site_on_map"
    if review:
        status = review["status"]
        if source_status == "needs_source_reading" and review["anchor"].get("method") == "visual_page":
            source_status = "visual_review_available"
        search_terms = review.get("search_terms", [])
        if search_terms:
            leads.append(dict(id="reviewed-location", origin="names supported by the source review",
                              mentions=page_mentions(search_terms, pages),
                              local_candidates=local_candidates(search_terms, inventory),
                              queries=queries(search_terms, record["city_name"])))
    review_ids = {k for lead in leads for k in lead.get("identity", {}).get("validation_items", [])}
    review_ids.update(review["validation_items"] if review else [])
    judgments = {k: registry["validation"]["items"][k] for k in sorted(review_ids)}
    sources = {k: registry["sources"][k] for k in sorted({s for j in judgments.values() for s in j["evidence"]})}
    return dict(schema_version=1, revision=version, decision=record, current_map=map_info, status=status,
                source_check=source_status, pages_without_text=[p for p in record["pages"] if not texts.get(p, "").strip()],
                leads=leads, reviewed_location=review, source_review=judgments, evidence_sources=sources)


def load_registry(registry_path, result_path):
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    if not result_path or not result_path.is_file():
        return registry
    batch = json.loads(result_path.read_text(encoding="utf-8"))
    for row in batch["items"]:
        if row["result"] not in {"confirmed", "corrected"}:
            continue
        key = "location:" + row["record_id"] + ":" + row["revision"]
        source_key = "minutes:" + row["record_id"]
        registry["sources"][source_key] = row["source"]
        judgment = {k: row[k] for k in ("initial_label", "independent_label", "result", "final_label",
                                      "reason", "uncertainty", "adjudication")}
        judgment["evidence"] = [source_key]
        registry["validation"]["items"][key] = judgment
        status = {"named_site_context": "context_identified"}.get(row["final_label"], row["final_label"])
        registry["decisions"].append(dict(record_id=row["record_id"], city=row["city"], revision=row["revision"],
            status=status, anchor=row["anchor"], place_name=row["site"], project_address=row.get("project_address"),
            project_geometry=None, references=row.get("supplementary_sources", []),
            search_terms=row.get("search_terms", []), subject_locations=row.get("subject_locations", []),
            next_evidence=row["uncertainty"], validation_items=[key]))
    return registry


def scan(args, queue):
    registry = load_registry(args.registry, args.reviews)
    worklist = {}
    if args.worklist:
        snapshot = json.loads(args.worklist.read_text(encoding="utf-8"))
        worklist = {r["record_id"]: r for r in snapshot["records"] if r["action"] == "review_original"}
        if not worklist:
            raise ValueError("No queued decisions in that worklist")
    with closing(sqlite3.connect(args.timeline.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        selected = list(records(db, record=args.record, city=args.city))
        if worklist:
            selected = [r for r in selected if r["record_id"] in worklist]
            if {r["record_id"] for r in selected} != worklist.keys() or any(
                    r["sha256"] != worklist[r["record_id"]]["sha256"]
                    or r["pages"] != worklist[r["record_id"]]["pages"] for r in selected):
                raise ValueError("The worklist no longer matches the cited timeline sources")
        count = 0
        inventories = {}
        offices = {}
        for record in selected:
            city = record["city"]
            if city not in inventories:
                inventories[city] = map_inventory(db, city)
                offices[city] = city_offices(db, city)
            map_info = (worklist[record["record_id"]]["map"] if worklist else
                        current_map(db, record, None if args.offline else args.site, offices[city]))
            status, texts = cited_pages(record)
            version = case_store.revision(record)
            # Read and merge submitted terms under the same lock as the upsert.
            with queue:
                queue.execute("BEGIN IMMEDIATE")
                prior = queue.execute("SELECT packet FROM cases WHERE revision=?", (version,)).fetchone()
                names = [lead["term"] for lead in json.loads(prior[0])["leads"]
                         if lead["origin"] == "submitted mention"] if prior else []
                case = collect(record, map_info, status, texts, inventories[city], registry, [*names, *args.term])
                case_store.save(queue, case)
            count += 1
            print(record["record_id"], map_info["state"], case["status"], status, flush=True)
        if not count:
            raise ValueError("No timeline decision matches the requested selection")


def inventory_report(args, queue):
    """Read map metadata to prepare the worklist without assigning a geographic label."""
    rows = []
    offices = {}
    with closing(sqlite3.connect(args.timeline.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for r in records(db, city=args.city):
            city = r["city"]
            if city not in offices:
                offices[city] = city_offices(db, city)
            try:
                info = current_map(db, r, None if args.offline else args.site, offices[city])
            except (OSError, ValueError) as exc:
                info = {"state": "map_unchecked", "error": str(exc)}
            saved = queue.execute("SELECT status FROM cases WHERE revision=? AND current=1",
                                  (case_store.revision(r),)).fetchone()
            status = saved[0] if saved else None
            if status == "municipal_site_confirmed":
                action = "municipal_premises_previously_confirmed"
            elif status in {"context_identified", "site_identified", "no_specific_site"}:
                action = "existing_source_review"
            elif info["state"] == "map_unchecked":
                action = "check_map_coverage"
            elif info["state"] != "site_on_map" or info.get("unlocated_names") or status == "review_needed":
                action = "review_original"
            else:
                action = "has_record_site"
            rows.append(dict(city=city, record_id=r["record_id"], title=r["title"], source_url=r["source_url"],
                             sha256=r["sha256"], pages=r["pages"], map=info, saved_research=status, action=action))
    if not rows:
        raise ValueError("No timeline decisions match the requested selection")
    return dict(decisions=len(rows), action_counts=dict(Counter(r["action"] for r in rows)),
                map_state_counts=dict(Counter(r["map"]["state"] for r in rows)), records=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=QUEUE, help="separate research queue")
    cmd = parser.add_subparsers(dest="command", required=True)
    build = cmd.add_parser("scan", help="inspect cited pages and collect place leads")
    scope = build.add_mutually_exclusive_group(required=True)
    scope.add_argument("--record")
    scope.add_argument("--city")
    scope.add_argument("--worklist", type=Path, help="collect the cases flagged by an inventory snapshot")
    build.add_argument("--term", action="append", default=[], help="extra name to investigate for one decision")
    build.add_argument("--timeline", type=Path, default=PILOT)
    build.add_argument("--registry", type=Path, default=REGISTRY)
    build.add_argument("--reviews", type=Path, default=RESULTS, help="source-validated batch assessments, when present")
    build.add_argument("--offline", action="store_true", help="use only stored map coverage")
    build.add_argument("--site", default="http://127.0.0.1:8769", help="local map service for records outside stored coverage")
    inventory = cmd.add_parser("inventory", help="export the map worklist without reading or labeling other originals")
    inventory.add_argument("--city")
    inventory.add_argument("--timeline", type=Path, default=PILOT)
    inventory.add_argument("--offline", action="store_true")
    inventory.add_argument("--site", default="http://127.0.0.1:8769")
    listing = cmd.add_parser("list", help="list open research cases")
    listing.add_argument("--city")
    item = cmd.add_parser("show", help="export one case as JSON")
    item.add_argument("record")
    item.add_argument("--revision", help="export an earlier source version")
    add = cmd.add_parser("add-hit", help="attach an external observation to a source version and lead")
    add.add_argument("file", type=Path)
    args = parser.parse_args()
    if args.command == "scan" and args.term and not args.record:
        parser.error("--term applies to one --record")
    try:
        with case_store.connect(args.db, create=args.command == "scan", readonly=args.command in {"list", "show", "inventory"}) as queue:
            if args.command == "scan":
                scan(args, queue)
            elif args.command == "inventory":
                print(json.dumps(inventory_report(args, queue), ensure_ascii=False, indent=2))
            elif args.command == "show":
                print(json.dumps(case_store.show(queue, args.record, args.revision), ensure_ascii=False, indent=2))
            elif args.command == "add-hit":
                print("New provider observations:", case_store.add_hit(queue, json.loads(args.file.read_text(encoding="utf-8"))))
            else:
                sql = """SELECT city,record_id,status FROM cases WHERE current=1
                         AND status NOT IN ('site_on_map','site_identified','no_specific_site','municipal_site_confirmed')"""
                args_sql = (args.city,) if args.city else ()
                for row in queue.execute(sql + (" AND city=?" if args.city else "") + " ORDER BY city,record_id", args_sql):
                    print(*row, sep="\t")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
