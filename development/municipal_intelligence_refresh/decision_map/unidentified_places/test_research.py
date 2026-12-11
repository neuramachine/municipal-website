"""Regression checks for source scope, fallback handling and external observations."""
import copy
import json
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import research
from research import case_store


def empty_registry():
    return {"places": [], "decisions": [], "validation": {"items": {}}, "sources": {}}


def record(city="municipality-example"):
    return dict(city=city, city_name="River City", record_id="agreement", milestone="meeting#4",
                title="Planning agreement with North College", sha256="a" * 64, pages=[4],
                issue_place_hint="North College campus")


def map_state(state="no_record_site", sites=()):
    return dict(state=state, sites=list(sites), unlocated_names=[], office_reference=None)


def feature(name, layer="facilities"):
    return dict(name=name, layer=layer, source="Local directory", url="https://example.org/directory",
                geometry={"type": "point"})


def sample_case():
    return research.collect(record(), map_state(), "text_available", {4: "At the North College campus."},
                            {}, empty_registry())


class PlaceResearchTests(unittest.TestCase):
    def test_unknown_names_are_found_without_catalogue_or_saved_answer(self):
        case = sample_case()
        lead = case["leads"][0]
        self.assertEqual(case["status"], "review_needed")
        self.assertIsNone(case["reviewed_location"])
        self.assertIn("North College", [m["matched_text"] for m in lead["mentions"]])
        self.assertEqual(lead["mentions"][0]["page"], 4)
        for q in lead["queries"]:
            self.assertIn("River City", q["text"])
            self.assertEqual(parse_qs(urlsplit(q["google_maps"]).query)["query"], [q["text"]])
            self.assertEqual(parse_qs(urlsplit(q["brave"]).query)["q"], [q["text"]])

    def test_city_fallback_and_neighbouring_agenda_items_are_not_sites(self):
        r = dict(record(), issue_place_hint="", title="Budget authorization")
        g = {"office": feature("River City"), "inn": feature("Harbor Inn")}
        info = dict(map_state("office_reference_only"), office_reference="Council office")
        case = research.collect(r, info, "text_available", {4: "Item 5. Harbor Inn, River City."}, g, empty_registry())
        self.assertEqual([l["id"] for l in case["leads"]], ["inventory:Harbor Inn", "decision"])
        self.assertEqual(case["leads"][0]["local_candidates"][0]["status"], "unreviewed")
        self.assertIsNone(case["reviewed_location"])
        self.assertFalse(any("Council office" in q["text"] for l in case["leads"] for q in l["queries"]))

    def test_existing_site_can_coexist_with_an_unlocated_mention(self):
        g = [dict(id="one", name_he="West Building")]
        case = research.collect(record(), map_state("site_on_map", g), "text_available",
                                {4: "North College is also mentioned."}, {}, empty_registry())
        self.assertEqual(case["status"], "review_needed")
        plain = research.collect(dict(record(), issue_place_hint=""), map_state("site_on_map", g),
                                 "text_available", {4: "West Building"}, {}, empty_registry())
        self.assertEqual(plain["status"], "site_on_map")

    def test_office_feature_or_shared_address_needs_source_review(self):
        office = dict(name_he="Municipal Offices", address_he="1 River Road", map_source_ids=["building-1"],
                      points=[dict(id="building-1", x=200000.2, y=600000.2, crs=2039)])
        candidate = dict(id="other-provider", name_he="Unnamed point", kind="poi",
                         geometry=dict(type="point", bounds=[200000, 600000, 200000, 600000], crs=2039))
        with closing(sqlite3.connect(":memory:")) as db, patch.object(research, "release_features", return_value=[candidate]):
            info = research.current_map(db, record(), site=None, offices=[office])
        self.assertEqual(info["state"], "office_feature_needs_review")
        self.assertEqual(info["office_feature_matches"][0]["basis"], "same_office_point")
        self.assertEqual(research.office_match(dict(candidate, id="building-1"), office, "River City"), "same_provider_feature")
        self.assertEqual(research.office_match(dict(candidate, name_he="1 River Road"), office, "River City"), "same_office_name_or_address")
        self.assertIsNone(research.office_match(dict(candidate, geometry=dict(type="point", crs=2039, bounds=[10, 20, 10, 20])),
                                                office, "River City"))
        case = research.collect(record(), info, "text_available", {4: "Meeting held at 1 River Road."}, {}, empty_registry())
        self.assertEqual(case["status"], "review_needed")
        self.assertIsNone(case["reviewed_location"])

    def test_only_evidence_about_the_subject_can_confirm_municipal_premises(self):
        r = record()
        reg = empty_registry()
        reg["sources"] = {"item": {"page": 4}}
        judgment = dict(initial_label="meeting_venue", independent_label="meeting_venue", final_label="meeting_venue",
                        result="confirmed", evidence=["item"])
        reg["validation"]["items"]["office-role"] = judgment
        excerpt = "Repair the roof of the municipal offices at 1 River Road"
        entry = dict(record_id=r["record_id"], city=r["city"], revision=case_store.revision(r),
                     status="municipal_site_confirmed", project_address="1 River Road",
                     anchor={"page": 4, "quote_he": excerpt}, validation_items=["office-role"])
        reg["decisions"].append(entry)
        info = map_state("office_reference_only")
        def assess(text):
            return research.collect(r, info, "text_available", {4: text}, {}, reg)
        self.assertEqual(assess(excerpt)["status"], "review_needed")
        for key in ("initial_label", "independent_label", "final_label"):
            judgment[key] = "subject_at_municipal_premises"
        self.assertEqual(assess("Meeting held at 1 River Road")["status"], "review_needed")
        self.assertEqual(assess(excerpt)["status"], "municipal_site_confirmed")
        entry["anchor"].update(method="visual_page", locator="item 4, boxed resolution in lower half")
        self.assertEqual(assess("")["status"], "municipal_site_confirmed")
        entry["project_address"] = None
        self.assertEqual(assess(excerpt)["status"], "review_needed")

    def test_case_version_and_provider_retries(self):
        case = sample_case()
        hit = dict(revision=case["revision"], lead_id="decision", provider="example", query="North College River City",
                   provider_id="poi-1", name="North College", address="5 Test Road", latitude=32.0,
                   longitude=35.0, url="https://example.org/poi/1", feature_type="campus")
        with TemporaryDirectory() as folder, case_store.connect(Path(folder) / "work.sqlite3", create=True) as queue:
            case_store.save(queue, case)
            self.assertEqual(case_store.add_hit(queue, hit), 1)
            self.assertEqual(case_store.add_hit(queue, hit), 0)
            case_store.save(queue, case)
            got = case_store.show(queue, "agreement")
            self.assertEqual(len(got["provider_hits"]), 1)
            self.assertEqual(got["provider_hits"][0]["status"], "unreviewed")
            self.assertIsNone(got["reviewed_location"])
            for bad in (dict(hit, revision="missing"), dict(hit, lead_id="other"), dict(hit, status="approved"),
                        dict(hit, latitude=92), dict(hit, url="not a URL")):
                with self.assertRaises(ValueError):
                    case_store.add_hit(queue, bad)
            other = copy.deepcopy(case)
            other["decision"]["sha256"] = "b" * 64
            other["revision"] = case_store.revision(other["decision"])
            case_store.save(queue, other)
            self.assertEqual(case_store.show(queue, "agreement")["provider_hits"], [])
            self.assertEqual(len(case_store.show(queue, "agreement", case["revision"])["provider_hits"]), 1)
            self.assertEqual(queue.execute("SELECT count(*) FROM cases WHERE current=1").fetchone()[0], 1)
            self.assertFalse(queue.execute("PRAGMA foreign_key_check").fetchall())

    def test_verified_original_is_required(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "document.pdf"
            r = dict(record(), source_path=str(path), format="pdf")
            self.assertEqual(research.cited_pages(r), ("missing_original", {}))
            path.write_bytes(b"different original")
            with self.assertRaisesRegex(ValueError, "differs"):
                research.cited_pages(r)

    def test_batch_import_preserves_review_provenance_and_location_precision(self):
        r = record()
        revision = case_store.revision(r)
        item = dict(record_id=r["record_id"], city=r["city"], revision=revision, source={"url": "https://example.org/file"},
                    anchor={"page": 4, "quote_he": "North College campus"}, site="North College campus",
                    initial_label="evidence_gap", independent_label="named_site_context", final_label="named_site_context",
                    result="corrected", reason="Campus identified in the minutes", uncertainty="No parcel",
                    adjudication={"file": "adjudication.json", "id": "test"}, search_terms=["North College"])
        with TemporaryDirectory() as folder:
            reg = Path(folder) / "registry.json"
            reg.write_text(json.dumps(empty_registry()))
            results = Path(folder) / "results.json"
            results.write_text(json.dumps({"items": [item]}))
            registry = research.load_registry(reg, results)
        case = research.collect(r, map_state(), "text_available", {4: "North College campus."}, {}, registry)
        self.assertEqual(case["status"], "context_identified")
        self.assertEqual(next(iter(case["source_review"].values()))["initial_label"], "evidence_gap")
        self.assertIsNone(case["reviewed_location"]["project_geometry"])
        self.assertIn("reviewed-location", {lead["id"] for lead in case["leads"]})
        revised = research.collect(dict(r, sha256="b" * 64), map_state(), "text_available",
                                   {4: "North College campus."}, {}, registry)
        self.assertIsNone(revised["reviewed_location"])

    def test_refuses_unrelated_database(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "other.sqlite3"
            with closing(sqlite3.connect(path)) as other:
                other.execute("CREATE TABLE published(value)")
            with self.assertRaisesRegex(ValueError, "separate"):
                with case_store.connect(path, create=True):
                    pass
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as other:
                self.assertEqual(other.execute("SELECT name FROM sqlite_master").fetchall(), [("published",)])

    def test_real_decision_cold_start_then_alias_and_original_review(self):
        registry = json.loads(research.REGISTRY.read_bytes())
        verified = registry["decisions"][0]
        rid = verified["record_id"]
        with closing(sqlite3.connect(research.PILOT.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            r = next(research.records(db, record=rid))
            info = research.current_map(db, r, site=None)
            atlas = research.map_inventory(db, r["city"])
        self.assertEqual(info["state"], "office_reference_only")
        status, texts = research.cited_pages(r)
        def run(reg, row=r, original=texts):
            return research.collect(row, info, status, original, atlas, reg)
        cold = run(empty_registry())
        terms = [m for l in cold["leads"] for m in l["mentions"]]
        self.assertTrue(any(m["page"] == 17 and "החניה" in m["excerpt"] for m in terms))
        self.assertIsNone(cold["reviewed_location"])
        unreviewed = run(dict(registry, decisions=[]))
        lead = next(l for l in unreviewed["leads"] if l["id"] == verified["place_id"])
        self.assertEqual({c["layer"] for c in lead["local_candidates"]}, {"transport", "neighborhoods", "sport_sites"})
        self.assertIsNone(unreviewed["reviewed_location"])
        result = run(registry)
        self.assertEqual(result["reviewed_location"]["supported_precision"], "campus")
        self.assertIsNone(result["reviewed_location"]["project_geometry"])
        self.assertIsNone(result["reviewed_location"]["project_address"])
        self.assertIsNone(run(registry, original={})["reviewed_location"])
        self.assertIsNone(run(registry, row=dict(r, pages=[18]))["reviewed_location"])
        outside = run(registry, row=dict(r, city="municipality-other"))
        self.assertNotIn(verified["place_id"], [l["id"] for l in outside["leads"]])
        self.assertIsNone(outside["reviewed_location"])
        pending = copy.deepcopy(registry)
        pending["validation"]["items"]["site-scope"]["result"] = "unable_to_judge"
        self.assertIsNone(run(pending)["reviewed_location"])


if __name__ == "__main__":
    unittest.main()
