from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path[:0] = [str(Path(__file__).resolve().parent / 'macos'), str(Path(__file__).resolve().parents[1])]
import prepare_search
from resident_catalog import ResidentCatalog
import source_passages


class SearchPreparationTests(unittest.TestCase):
    def test_research_index_rejects_wrong_encoder_and_stale_edition(self):
        import json
        import build_resident
        import research_index
        import cloud_preview
        root = Path(self.enterContext(TemporaryDirectory()))
        for name in ('presentation.json', 'timeline.json', 'geography.json', 'corpus.sqlite3',
                     'source-text-cache.zip', 'official-sources.zip', 'packing-parity.json'):
            (root / name).write_bytes(b'fixture')
        signature = research_index.signature(root, build_resident.CITY)
        encoder = cloud_preview.DIGESTS[cloud_preview.ENCODER]
        source = root / 'fixture.sqlite3'
        with closing(sqlite3.connect(source)) as db:
            db.execute('CREATE TABLE settings(data TEXT)')
            for digest in ('wrong', encoder):
                db.execute('DELETE FROM settings')
                db.execute('INSERT INTO settings VALUES(?)', (json.dumps(dict(signature=signature, encoder=digest)),))
                db.commit()
                if digest == encoder:
                    build_resident.attach_research_index(source, root)
                    (root / 'timeline.json').write_bytes(b'updated')
                with self.assertRaisesRegex(ValueError, 'Research index'):
                    build_resident.attach_research_index(source, root)

    def test_minutes_bind_document_number_to_cover_and_vote_to_subject(self):
        import evidence_selection as selection
        import pymupdf
        path = Path(self.enterContext(TemporaryDirectory())) / 'minutes.pdf'
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((50, 70), 'Meeting 876 summary')
            page = pdf.new_page()
            # PDF storage order need not be reading order.
            page.insert_text((50, 480), 'Chair: bridge repairs 24,000')
            page.insert_text((50, 260), 'Decision: park funding approved')
            pdf.new_page().insert_text((50, 140), 'Decision: bridge repairs approved')
            pdf.save(path)
        def retrieve(number, title):
            return list(selection.minutes(path, [2, 3], {'bridge', 'repairs'},
                                          {number}, set(), set(), title))
        rows = retrieve('876', 'Meeting 876')
        self.assertEqual(rows[0][0], [2, 1, 3])
        self.assertIn('24,000', rows[0][1])
        self.assertNotIn('park', rows[0][1])
        self.assertFalse(retrieve('877', 'Meeting 877'))
        self.assertFalse(retrieve('876', 'Meeting 877'))

    def test_source_spans_omit_pages_without_searchable_text(self):
        pages = [(0, 0, 1), (1, 5, 2), (6, 6, 3), (7, 9, 4), (10, 10, 5)]
        self.assertEqual(source_passages.span_page_numbers(pages, 0, 11), [2, 4])
        self.assertEqual(source_passages.span_page_numbers(pages, 5, 7), [])

    def test_reviewed_excerpt_takes_precedence_over_pdf_page_number(self):
        from types import SimpleNamespace
        import pymupdf
        root = Path(self.enterContext(TemporaryDirectory()))
        path = root / 'report.pdf'
        with pymupdf.open() as doc:
            doc.new_page().insert_text((72, 72), '1')
            doc.save(path)
        catalog = SimpleNamespace(rows={'record': {'retrieval_status': 'reviewed_ocr_excerpt_indexed'}},
                                  source=lambda ident: (path, 'application/pdf', sha256(path.read_bytes()).hexdigest()))
        with patch.object(source_passages, 'CACHE', root / 'cache'):
            pages = source_passages.document_text(catalog, 'record', {1: 'Reviewed excerpt'})
            self.assertEqual(pages[0]['text'], 'Reviewed excerpt')

    def test_scoped_extraction_ignores_private_cache_and_checks_archived_bytes(self):
        raw = b'municipal record'
        digest = sha256(raw).hexdigest()
        ident = 'doc-' + digest[:20]
        with TemporaryDirectory() as tmp, patch.object(source_passages, 'CACHE', Path(tmp)):
            root = Path(tmp)
            (root / (digest + '.json')).write_text('private')
            with closing(sqlite3.connect(root / 'corpus.sqlite3')) as db:
                db.executescript("""
                    CREATE TABLE documents(id,municipality,source_path,sha256,media_type,retrieval_status,metadata_json);
                    CREATE TABLE pages(document_id,page,raw_text);
                """)
                db.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,?)",
                           (ident, 'Katzrin', ident + '.txt', digest, 'text/plain', 'indexed',
                            json.dumps({'catalog_title': 'record'})))
                db.execute("INSERT INTO pages VALUES (?,1,?)", (ident, raw.decode()))
                db.commit()
            archive = root / 'official-sources.zip'
            with ZipFile(archive, 'w') as out:
                out.writestr(ident + '.txt', raw)
            prepare_search.build(root, ResidentCatalog, source_passages)
            cache = root / 'source-text-cache.zip'
            with ZipFile(cache) as out:
                self.assertEqual(out.namelist(), [digest + '.json'])
                self.assertEqual(json.loads(out.read(digest + '.json'))[0]['text'], raw.decode())
            saved = cache.read_bytes()
            with ZipFile(archive, 'w') as out:
                out.writestr(ident + '.txt', b'changed')
            with self.assertRaisesRegex(ValueError, 'fingerprint'):
                prepare_search.build(root, ResidentCatalog, source_passages)
            self.assertEqual(cache.read_bytes(), saved)
