"""Index reviewed PDF originals and written official publisher pages."""

from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
from io import StringIO
from pathlib import Path

from bs4 import BeautifulSoup
from pypdf import PdfReader
import json
import logging
import sqlite3
import sys
from urllib.parse import urljoin
from xml.etree import ElementTree
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[2]
sys.path.insert(0, str(DATA / "tools"))
import collect_2020 as collection
from corpus import connect, digest, index_document, now, pdf_pages, search_text, store_file
from formats_2020 import DOC, PPTX, XLS, pptx_pages, reviewed_xls_pages, xlsx_pages

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EXTENSIONS = {"text/html": ".html", "application/pdf": ".pdf", XLSX: ".xlsx", XLS: ".xls",
              PPTX: ".pptx", DOCX: ".docx", DOC: ".doc"}


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    with path.open("x") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def reference(path):
    return {"path": str(path), "sha256": digest(path)}


def pdf_page_count(path):
    """Read the page tree and retain a concise parser warning receipt."""
    logger = logging.getLogger("pypdf")
    messages = StringIO()
    handler = logging.StreamHandler(messages)
    handlers, propagate, level = logger.handlers, logger.propagate, logger.level
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.WARNING)
    try:
        with path.open("rb") as original:
            count = len(PdfReader(original).pages)
    finally:
        logger.handlers, logger.propagate = handlers, propagate
        logger.setLevel(level)
        handler.close()
    notices = messages.getvalue().splitlines()
    if not notices:
        return count, {}
    print(path, len(notices), "PDF page-count reader warnings", notices[0], flush=True)
    return count, {"pdf_page_count_reader_warnings": {"count": len(notices), "first": notices[0]}}


def image_document_pages(source, scope):
    """Bind checked excerpts to the individual originals of a public document viewer."""
    for proof in scope["visual_review_receipts"]:
        proof_path = Path(proof["path"])
        assert proof_path.is_relative_to(DATA) and digest(proof_path) == proof["sha256"]
    map_path = Path(scope["publisher_page_map"])
    assert map_path.is_relative_to(DATA) and digest(map_path) == scope["publisher_page_map_sha256"]
    page_map = read(map_path)
    physical = range(1, source["physical_pages"] + 1)
    assert page_map["publisher_route"] == source["url"]
    assert page_map["physical_page_count"] == len(physical)
    assert [page["physical_page"] for page in page_map["pages"]] == list(physical)
    excerpts = {}
    checked = {int(page): item for page, item in scope["independently_checked_pages"].items()}
    assert checked.keys() <= set(physical)
    for number, item in checked.items():
        receipt_path = Path(item["capture_receipt"])
        receipt = read(receipt_path)
        assert digest(receipt_path) == item["capture_receipt_sha256"]
        assert receipt["page_map_sha256"] == scope["publisher_page_map_sha256"]
        assert receipt["page"] == number and receipt["final_state"] == "exact_publisher_document_page"
        attempt = receipt["attempts"][-1]
        capture = attempt["capture"]
        mapped_page = page_map["pages"][number - 1]
        assert attempt["source_literal"] == capture["request_url"]
        assert capture["request_url"] in {
            mapped_page["municipal_viewer_asset_url"],
            urljoin(source["url"], mapped_page["second_viewer_asset_literal"]),
        }
        image = Path(capture["path"])
        assert image.is_relative_to(DATA) and digest(image) == capture["sha256"] == item["original_sha256"]
        assert capture["final_url"] == item["original_url"]
        if not capture["media"].startswith("image/"):
            # Some municipal viewers serve WebP originals as text/plain.
            assert receipt.get("verified_media") == "image/webp"
            with image.open("rb") as original:
                signature = original.read(12)
            assert signature[:4] == b"RIFF" and signature[8:12] == b"WEBP"
        assert item["decision"] in {"searchable_excerpt", "hold"}
        if item["decision"] == "searchable_excerpt":
            excerpts[number] = item["text"]
            assert excerpts[number].strip()
    assert excerpts
    return [(number, excerpts.get(number, "")) for number in physical]


def prepare(folder, selected_items=None):
    manifest = folder / "source-only.json"
    reviewed = folder / "final.json"
    result = read(reviewed)
    sources = read(manifest)["items"]
    assert result["source_sha256"] == digest(manifest)
    assert result["items"].keys() == sources.keys()
    assert all(digest(Path(proof["path"])) == proof["sha256"] for proof in result["review_receipts"])
    jobs, deferred = [], {}
    for item, decision in result["items"].items():
        if selected_items is not None and item not in selected_items:
            continue
        if decision["decision"] != "retain":
            deferred[item] = {"reason": decision["reason"], "state": decision["decision"]}
            continue
        source = sources[item]
        path = Path(source["path"])
        assert path.is_relative_to(DATA) and digest(path) == source["sha256"]
        assert decision["municipality"] == source["municipality"], item
        ocr_excerpt = decision.get("reviewed_ocr_excerpts")
        pdf_scope = decision.get("pdf_scope") or {}
        declared_excerpts = pdf_scope.get("boundary_excerpts", {})
        # Full native leaves can accompany a reviewed scan without their own boundary excerpts.
        native_pages = {str(page) for page in pdf_scope.get("native_text_physical_pages", ())}
        mixed_ocr = bool(ocr_excerpt and ((declared_excerpts.keys() | native_pages) - ocr_excerpt.keys()))
        if mixed_ocr:
            assert all(declared_excerpts.get(page) == text for page, text in ocr_excerpt.items())
        media = source.get("media", "application/pdf")
        if media == "text/html" and (scope := decision.get("image_document_scope")):
            pages = image_document_pages(source, scope)
            diagnostics = {"reviewed_image_document_scope": scope}
        elif media == "text/html":
            soup = BeautifulSoup(path.read_bytes(), "html.parser")
            for node in soup(["script", "style", "noscript", "nav", "footer", "header"]):
                node.decompose()
            selector = decision.get("html_content_selector")
            selectors = decision.get("html_content_selectors")
            if selectors:
                assert not selector
                bodies = []
                for section in selectors:
                    body, = soup.select(section)
                    bodies.append(body)
                body_ids = {id(body) for body in bodies}
                assert len(body_ids) == len(bodies)
                assert all(not body_ids.intersection(id(parent) for parent in body.parents) for body in bodies)
                diagnostics = {"html_content_selectors": selectors}
            else:
                if selector:
                    body, = soup.select(selector)
                else:
                    body = soup.find("main") or soup.find("article") or soup.body or soup
                bodies = [body]
                diagnostics = {"html_content_selector": selector} if selector else {}
            if exclusions := decision.get("html_content_exclude_selectors"):
                observed = {row["selector"]: row["observed_text"]
                            for row in decision["html_selector_validation"]["scoped_exclusions"]}
                assert set(exclusions) == observed.keys()
                for exclusion in exclusions:
                    node, = [match for body in bodies for match in body.select(exclusion)]
                    assert all(node is not body for body in bodies)
                    assert node.get_text(" ", strip=True) == observed[exclusion]
                    node.decompose()
                diagnostics["html_content_exclude_selectors"] = exclusions
            pages = [(1, "\n\n".join(body.get_text("\n", strip=True) for body in bodies))]
        elif media in {XLSX, XLS}:
            workbook_scope = decision.get("xlsx_scope")
            membership = decision.get("authority_membership", {})
            witnesses = workbook_scope["witnesses"] if workbook_scope else []
            coordinates = {}
            for witness in witnesses:
                coordinates.setdefault(witness["sheet"], set()).add(witness["coordinate"])
            for member in membership.values():
                for sheet, records in member["sheets"].items():
                    for record in records:
                        coordinates.setdefault(sheet, set()).add(record["name_cell"])
                        if "code_cell" in record:
                            coordinates[sheet].add(record["code_cell"])
            if media == XLS:
                assert workbook_scope and not membership
                pages, diagnostics = reviewed_xls_pages(path, workbook_scope["sheet_ranges"], coordinates)
            else:
                pages, diagnostics = xlsx_pages(path, reviewed_sheet_ranges=workbook_scope["sheet_ranges"] if workbook_scope else None,
                                                witnessed_cells=coordinates)
            assert any(sheet["nonempty_cached_value_cells"] for sheet in diagnostics["source_section_locators"])
            if workbook_scope or membership:
                # Exact cell coordinates remain distinct even when a value contains line breaks or tabs.
                indexed_cells = diagnostics["indexed_cell_witness_values"]
                if workbook_scope:
                    assert witnesses
                    for row in witnesses:
                        calendar_date = row.get("source_calendar_date") or row.get("calendar_value")
                        if calendar_date:
                            value = calendar_date + " 00:00:00"
                        elif "stored_value" in row:
                            # Both workbook readers index the exact stored cell text.
                            value = row["stored_value"]
                        elif "displayed_value" in row:
                            value = row["displayed_value"]
                        else:
                            stored = row["raw_ooxml"]
                            assert stored["t"] == "n" and not stored["formula_present"]
                            value = stored["v"]
                        assert indexed_cells.get(row["sheet"], {}).get(row["coordinate"]) == str(value), row
                    diagnostics["reviewed_workbook_scope"] = workbook_scope
                for code, member in membership.items():
                    for sheet, records in member["sheets"].items():
                        for record in records:
                            if "code_cell" in record:
                                assert int(record["code_raw"]) == int(code)
                                assert indexed_cells[sheet][record["code_cell"]] == str(record["code_raw"])
                            else:
                                assert member.get("identity_basis")
                            assert indexed_cells[sheet][record["name_cell"]] == record["name_as_published"]
        elif media in {DOCX, DOC}:
            scope = decision["docx_scope"]
            render = scope["rendered_source"]
            render_path = Path(render["path"])
            assert render_path.is_relative_to(DATA) and digest(render_path) == render["sha256"]
            physical, _ = pdf_page_count(render_path)
            reviewed_pages = set(scope["visually_reviewed_pages"])
            assert physical == scope["rendered_page_count"]
            assert reviewed_pages <= set(range(1, physical + 1))
            namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            text_path = path
            if media == DOC:
                conversion = scope["legacy_word_conversion"]
                text_path = Path(conversion["converted_word_path"])
                assert text_path.is_relative_to(DATA) and digest(text_path) == conversion["converted_word_sha256"]
                assert conversion["source_sha256"] == source["sha256"] and conversion["sha256"] == render["sha256"]
            with ZipFile(text_path) as archive:
                part = archive.getinfo("word/document.xml")
                assert part.file_size <= 50_000_000
                root = ElementTree.fromstring(archive.read(part))
            body = root.find("w:body", namespace)
            assert body is not None
            paragraphs = body.findall(".//w:p", namespace)
            checked = scope["paragraphs"]
            positions = [row["body_paragraph"] for row in checked]
            assert positions and positions == sorted(set(positions))
            assert 1 <= positions[0] <= positions[-1] <= len(paragraphs)
            excerpts = []
            for row in checked:
                assert row["rendered_page"] in reviewed_pages
                paragraph = paragraphs[row["body_paragraph"] - 1]
                text = "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace))
                excerpt = " ".join(row["text"].split())
                assert excerpt and excerpt in " ".join(text.split()), row["body_paragraph"]
                excerpts.append(excerpt)
            # Word pagination varies by renderer. Record only checked body excerpts as one searchable section.
            pages = [(1, "\n".join(excerpts))]
            diagnostics = {"text_extent": "source_checked_word_body_excerpts", "reviewed_word_scope": scope}
        elif media == PPTX:
            scope = decision["presentation_scope"]
            if render := scope.get("rendered_source"):
                visible_pdf = Path(render["path"])
                assert visible_pdf.is_relative_to(DATA) and digest(visible_pdf) == render["sha256"]
                rendered_count, _ = pdf_page_count(visible_pdf)
                assert rendered_count == scope["physical_slides"]
            sections, diagnostics = pptx_pages(path)
            # Notes and hidden data have no place in a visually checked slide scope.
            slide_numbers = {row["page"] for row in diagnostics["source_section_locators"]
                             if row["kind"] == "slide"}
            retained = set(scope["include_slides"])
            witnesses = {int(page): phrases for page, phrases in scope["witnesses"].items()}
            assert len(slide_numbers) == source["physical_pages"] == scope["physical_slides"]
            assert retained and retained == witnesses.keys() and retained <= slide_numbers
            pages = []
            for slide, text in sections:
                if slide not in slide_numbers:
                    continue
                if slide in retained:
                    normalized = " ".join(text.split())
                    assert witnesses[slide] and all(" ".join(phrase.split()) in normalized and phrase.strip()
                                                    for phrase in witnesses[slide]), slide
                pages.append((slide, text if slide in retained else ""))
            diagnostics = {**diagnostics, "source_section_locators": [
                row for row in diagnostics["source_section_locators"] if row["page"] in slide_numbers],
                "text_extent": "visually_reviewed_native_slide_text",
                "reviewed_presentation_scope": scope}
        elif ocr_excerpt and not mixed_ocr:
            physical = decision["physical_pages"]
            pages = [(number, ocr_excerpt.get(str(number), "")) for number in range(1, physical + 1)]
            diagnostics = {"reviewed_ocr_excerpt_source": decision["ocr_review"]}
        else:
            scope = pdf_scope
            provided = (scope.get("include_pages") or scope.get("written_and_table_pages")) if scope else None
            boundaries = {int(page): text for page, text in scope.get("boundary_excerpts", {}).items()} if scope else {}
            if boundaries and provided and set(provided) == boundaries.keys() and (
                mixed_ocr or not decision.get("text_recovery_needed")
            ):
                # An excerpt-only review has no use for native text from other pages.
                page_count, notices = pdf_page_count(path)
                assert page_count == source.get("physical_pages", page_count)
                pages = [(number, "") for number in range(1, page_count + 1)]
                diagnostics = {"extraction_complete": True, "text_extent": "source_checked_page_excerpts",
                               **notices}
            else:
                pages, diagnostics = pdf_pages(path)
            if scope:
                # A government gazette may publish several authorities in the same PDF.
                physical = {page for page, _ in pages}
                if provided is not None:
                    included = set(provided)
                else:
                    excluded = set(scope.get("map_or_diagram_without_substantive_prose", ()))
                    excluded.update(scope.get("blank_signature_only_pages", ()))
                    excluded.update(scope.get("unfilled_template_pages", ()))
                    assert excluded and excluded < physical
                    included = physical - excluded
                assert included and boundaries.keys() <= included <= physical
                assert all(text.strip() for text in boundaries.values())
                pages = [(page, boundaries.get(page, text) if page in included else "")
                         for page, text in pages]
                diagnostics = {**diagnostics, "reviewed_municipality_pdf_scope": scope}
            folios = {page: text for page, text in pages if text.strip().isdecimal()}
            if folios:
                pages = [(page, "" if page in folios else text) for page, text in pages]
                diagnostics = {**diagnostics, "native_folio_only_raw_text": folios}
            if mixed_ocr:
                diagnostics["reviewed_ocr_excerpt_source"] = decision["ocr_review"]
                diagnostics["reviewed_mixed_native_and_scanned_excerpts"] = True
            elif decision.get("text_recovery_needed"):
                suspect = set(decision["native_text_probe"]["suspect_pages"])
                assert suspect <= {page for page, _ in pages}
                diagnostics["native_pages_pending_source_checked_recovery"] = {
                    str(page): text for page, text in pages if page in suspect}
                pages = [(page, "" if page in suspect else text) for page, text in pages]
        if not any(text.strip() for _, text in pages):
            deferred[item] = {"state": "ocr_needed", "reason": "Native reader returned no searchable text.",
                              "reader_evidence": diagnostics, "source": source}
            continue
        jobs.append((item, source, decision, pages, diagnostics))
        image_document = bool(decision.get("image_document_scope"))
        text_source = "reviewed OCR excerpts" if ocr_excerpt or image_document else "native digital text"
        print(item, source["municipality"], text_source,
              sum(bool(t.strip()) for _, t in pages), "text-bearing pages or sections", flush=True)
    return jobs, deferred, reference(reviewed)


def apply(folder):
    output = folder / "application.json"
    if output.exists():
        raise SystemExit(f"Archived receipt already exists in {folder}")
    jobs, deferred, plan = prepare(folder)
    imported = []
    pause_marker = HERE.parent / "thin-business-directories" / "STOP"
    with collection.task_lock(), closing(connect()) as db:
        assert not pause_marker.exists(), "Archive updates are paused"
        db.execute("BEGIN IMMEDIATE")
        for ident, source, decision, pages, diagnostics in jobs:
            city, url, fingerprint = source["municipality"], source["url"], source["sha256"]
            if db.execute("SELECT 1 FROM documents WHERE sha256=?", (fingerprint,)).fetchone():
                deferred[ident] = {"state": "already_archived", "reason": "An exact original was archived before commit."}
                continue
            if db.execute("SELECT 1 FROM source_urls WHERE url=?", (url,)).fetchone():
                deferred[ident] = {"state": "url_revision_requires_binding",
                                   "reason": "The same publisher URL already maps to another original."}
                continue
            is_shared = source.get("shared_national", False)
            if is_shared:
                if city == "National":
                    assert decision["shared_national"] is True
                    city = "Shared national"
                assert city == "Shared national"
            else:
                authority = db.execute("SELECT collection_decision FROM municipal_collection_scope WHERE municipality=?", (city,)).fetchone()
                assert authority and authority[0] == "collect", city
            title = decision["title_as_published"]
            proof = {"source": source, "source_review": decision, "review_plan": plan}
            years = decision["catalog_years"]
            metadata = {"publisher_title": title, "source_url": url, "source_urls": [url],
                        "retrieved_at": source["observed_at"], "original_document_role": decision["document_role"],
                        "document_type": decision["document_role"], "document_type_evidence": plan,
                        "actual_publisher": decision["publisher"], "verified_source_dates": decision["dates"],
                        "catalog_year_strings": years, "date_validation": "source_reviewed" if years else "source_reviewed_undated",
                        "verified_written_source_review": plan, "source_publication_binding": proof,
                        "scope_status": decision.get("temporal_scope", "source_reviewed_year_in_range_2020"),
                        "acquisition_collection": "expansion_2020",
                        "native_text_review_extent": decision.get("page_evidence", [])}
            if source.get("direct_government_original"):
                metadata["publication_source_level"] = "national_government"
                metadata["municipal_context_source"] = True
            if relationship := decision.get("municipal_context_issuer_relationship"):
                metadata["municipal_context_source"] = True
                metadata["municipal_context_issuer_relationship"] = relationship
            if original_issuer := decision.get("issuer_as_printed"):
                metadata["document_issuer_as_printed"] = original_issuer
            if year_basis := decision.get("catalogue_year_basis"):
                metadata["catalogue_year_basis"] = year_basis
            if decision.get("published_as_part_of"):
                part = decision["published_as_part_of"]
                parent_hash_prefix = part["parent_item_id"].removeprefix("written:")
                metadata["published_as_part_of"] = {**part, "parent_document_id": "doc-" + parent_hash_prefix[:20]}
            members = decision.get("authority_membership", {})
            if members:
                assert is_shared and source["media"] == XLSX
                metadata["verified_authority_sheet_rows"] = members
            did = "doc-" + fingerprint[:20]
            media = source.get("media", "application/pdf")
            extension = EXTENSIONS[media]
            path = store_file(Path(source["path"]), city, metadata, fingerprint, extension,
                              name_hint=title + extension)
            assert digest(path) == fingerprint
            assert index_document(db, did, path, None if is_shared else city, fingerprint, metadata, media,
                                  reviewed_extraction=(pages, diagnostics)) == (did, True)
            ocr_only = bool(decision.get("reviewed_ocr_excerpts") or decision.get("image_document_scope"))
            document_status = ("reviewed_ocr_excerpt_indexed" if ocr_only else None)
            saved_metadata, = db.execute("SELECT metadata_json FROM documents WHERE id=?", (did,)).fetchone()
            indexed_metadata = json.loads(saved_metadata)
            validation = "native_table_source_checked_samples" if media in {XLSX, XLS} else "native_text_visually_checked_samples"
            if diagnostics.get("reviewed_mixed_native_and_scanned_excerpts"):
                validation = "reviewed_native_and_ocr_excerpts"
            elif ocr_only:
                validation = "reviewed_ocr_excerpts"
            indexed_metadata["text_validation"] = validation
            db.execute("""UPDATE documents SET metadata_json=?,metadata_status='primary_source_role_and_date_reviewed',
                         retrieval_status=coalesce(?,retrieval_status) WHERE id=?""",
                       (json.dumps(indexed_metadata, ensure_ascii=False), document_status, did))
            record = db.execute("SELECT pages,text_pages,retrieval_status FROM documents WHERE id=?", (did,)).fetchone()
            assert record and record[1] and record[0] == len(pages), (did, tuple(record or ()))
            proof_json = json.dumps(proof, ensure_ascii=False)
            db.execute("INSERT INTO source_urls VALUES(?,?,?)", (url, did, proof_json))
            db.execute("INSERT INTO provenance VALUES(?,?,?,?)", (did, "official_reviewed_resident_document", url, proof_json))
            db.execute("INSERT INTO collection_2020_sources VALUES(?,?,?,?,?,?)", (did, city, url,
                       metadata["scope_status"], json.dumps(years), proof_json))
            for code, member in members.items():
                authority = db.execute("SELECT municipality FROM municipal_collection_scope "
                                       "WHERE authority_code=? AND collection_decision='collect'", (int(code),)).fetchone()
                assert authority and authority[0] == member["municipality"], code
                membership = {"review_plan": plan, "exact_workbook_rows": member,
                              "relation": "official_national_dataset_municipal_rows"}
                db.execute("INSERT INTO collection_2020_sources VALUES(?,?,?,?,?,?)",
                           (did, member["municipality"], url, metadata["scope_status"], json.dumps(years),
                            json.dumps(membership, ensure_ascii=False)))
            if not years:
                coverage_status = "source_reviewed_date_unknown"
            elif any(year >= "2023" for year in years):
                coverage_status = "catalog_year_in_range"
            else:
                coverage_status = "catalog_year_in_range_2020"
            db.execute("INSERT INTO expansion_scope VALUES(?,?,?,?)",
                       (did, json.dumps(years), coverage_status, proof_json))
            source_scope = {}
            if any(key in diagnostics for key in (
                "html_content_selector", "html_content_selectors", "reviewed_workbook_scope",
                "reviewed_municipality_pdf_scope", "reviewed_ocr_excerpt_source", "reviewed_presentation_scope",
                "reviewed_image_document_scope", "reviewed_word_scope",
            )):
                source_scope["reviewed_section_sha256"] = {str(section): sha256(text.encode()).hexdigest()
                                                           for section, text in pages}
                assert dict(db.execute("SELECT page,raw_text FROM pages WHERE document_id=?", (did,))) == dict(pages)
            imported.append({"item": ident, "document_id": did, "municipality": city, "source_url": url,
                             "archive_path": str(path), "sha256": fingerprint, "title": title, "source_years": years,
                             "role": decision["document_role"], "physical_pages": record[0], "text_pages": record[1],
                             "retrieval_status": record[2], "coverage_status": coverage_status,
                             "shared_national": is_shared, "authority_row_count": len(members), **source_scope})
        assert not pause_marker.exists(), "Archive updates are paused"
        db.commit()
    save(output, {"committed": True, "review_plan": plan, "items": imported, "remaining": deferred})
    print(str(output), len(imported), "originals added", len(deferred), "remaining or already archived")


def verify(folder):
    receipt = read(folder / "application.json")
    assert receipt["committed"]
    assert digest(Path(receipt["review_plan"]["path"])) == receipt["review_plan"]["sha256"]
    checked = []
    with closing(sqlite3.connect(collection.DB.as_uri() + "?mode=ro", uri=True)) as db:
        dids = [row["document_id"] for row in receipt["items"]]
        scoped_dids = {row["document_id"] for row in receipt["items"] if row.get("reviewed_section_sha256")}
        marks = ",".join("?" for _ in dids)
        cells = {}
        scoped_index = {did: {} for did in scoped_dids}
        if dids:
            for did, page, text in db.execute(f"SELECT c0,c1,c2 FROM page_search_content WHERE c0 IN ({marks})", dids):
                cells.setdefault(did, (page, text))
                if did in scoped_dids:
                    assert int(page) not in scoped_index[did]
                    scoped_index[did][int(page)] = text
        for row in receipt["items"]:
            did = row["document_id"]
            found = db.execute("SELECT municipality,source_path,sha256,pages,text_pages,metadata_json FROM documents WHERE id=?",
                               (did,)).fetchone()
            stored_city = None if row.get("shared_national") else row["municipality"]
            assert found[:5] == (stored_city, row["archive_path"], row["sha256"],
                                 row["physical_pages"], row["text_pages"])
            metadata = json.loads(found[5])
            current_role = row["role"]
            if normalization := metadata.get("verified_document_role_normalization"):
                assert normalization["document_id"] == did and normalization["original_sha256"] == row["sha256"]
                assert normalization["independent_review_label"] == row["role"]
                assert digest(Path(normalization["independent_source_review"])) == normalization["review_sha256"]
                current_role = normalization["catalogue_role"]
            assert metadata["document_type"] == metadata["original_document_role"] == current_role
            published_review = metadata.get("source_publication_binding", {}).get("source_review", {})
            if relationship := published_review.get("municipal_context_issuer_relationship"):
                assert metadata["municipal_context_source"] and metadata["municipal_context_issuer_relationship"] == relationship
            if original_issuer := published_review.get("issuer_as_printed"):
                assert metadata["document_issuer_as_printed"] == original_issuer
            for edition in published_review.get("equivalent_publisher_deliveries", ()):
                assert digest(Path(edition["path"])) == edition["sha256"]
            if "coverage_status" in row:
                years, status = db.execute(
                    "SELECT catalog_years_json,scope_status FROM expansion_scope WHERE document_id=?", (did,)).fetchone()
                assert json.loads(years) == row["source_years"] and status == row["coverage_status"]
            if metadata.get("published_as_part_of"):
                part = metadata["published_as_part_of"]
                parent, = db.execute("SELECT sha256 FROM documents WHERE id=? AND municipality=?",
                                     (part["parent_document_id"], row["municipality"])).fetchone()
                assert part["parent_item_id"] == "written:" + parent[:24]
            if row.get("authority_row_count"):
                actual_members = {city: json.loads(data)["exact_workbook_rows"] for city, data in db.execute(
                    "SELECT municipality,evidence_json FROM collection_2020_sources "
                    "WHERE document_id=? AND url=? AND municipality<>?", (did, row["source_url"], row["municipality"]))}
                expected_members = {value["municipality"]: value for value in metadata["verified_authority_sheet_rows"].values()}
                assert len(actual_members) == row["authority_row_count"] and actual_members == expected_members
            assert digest(Path(found[1])) == row["sha256"]
            assert db.execute("SELECT document_id FROM source_urls WHERE url=?", (row["source_url"],)).fetchone() == (did,)
            page, indexed = cells[did]
            raw, = db.execute("SELECT raw_text FROM pages WHERE document_id=? AND page=?", (did, page)).fetchone()
            assert raw.strip() and search_text(raw) == indexed
            if scope := row.get("reviewed_section_sha256"):
                actual = dict(db.execute("SELECT page,raw_text FROM pages WHERE document_id=?", (did,)))
                assert {str(number): sha256(text.encode()).hexdigest() for number, text in actual.items()} == scope
                assert scoped_index[did] == {number: search_text(text) for number, text in actual.items() if text.strip()}
                if book_scope := metadata.get("reviewed_image_document_scope"):
                    assert actual == dict(image_document_pages(
                        {"url": row["source_url"], "physical_pages": row["physical_pages"]}, book_scope))
            checked.append({**row, "role": current_role, "checked_search_page": page,
                            "text_sha256": sha256(raw.encode()).hexdigest()})
    crawl_updates = []
    with collection.task_lock(), closing(collection.state_db()) as crawl, crawl:
        for row in checked:
            args = (row["document_id"], row["municipality"], row["source_url"], row["sha256"])
            updated = crawl.execute(
                "UPDATE frontier SET state='imported_new',document_id=? "
                "WHERE city=? AND url=? AND sha256=? AND state='ready'", args)
            if updated.rowcount:
                crawl_updates.append({"city": row["municipality"], "url": row["source_url"],
                                      "document_id": row["document_id"], "state": "imported_new"})
    save(folder / "verification.json", {"passed": True, "items": checked, "reconciled_saved_downloads": crawl_updates,
         "application_receipt": reference(folder / "application.json"),
         "remaining": receipt["remaining"]})
    print(len(checked), "original hashes, source bindings and search pages verified")


def main():
    parser = ArgumentParser()
    parser.add_argument("operation", choices=("apply", "verify"))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    (apply if args.operation == "apply" else verify)(args.folder.resolve())


if __name__ == "__main__":
    main()
