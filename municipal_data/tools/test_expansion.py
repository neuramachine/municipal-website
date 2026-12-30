"""Scope safeguards and identical registration with pre-extracted PDF pages."""
import hashlib,io,json,sqlite3,tempfile,threading,unittest
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from unittest.mock import patch
from pypdf import PdfWriter
import corpus
from acquire import download_one
from expand_2023 import date_evidence,relevant,years

class ExpansionChecks(unittest.TestCase):
    def test_modern_http_transport_preserves_original_bytes(self):
        data=io.BytesIO();writer=PdfWriter();writer.add_blank_page(width=100,height=100);writer.write(data)
        payload=data.getvalue()
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
            def log_message(self,*args):pass
        server=HTTPServer(('127.0.0.1',0),Handler);worker=threading.Thread(target=server.serve_forever);worker.start()
        try:
            row={'url':'http://127.0.0.1:'+str(server.server_port)+'/source.pdf',
                'catalog_json':json.dumps({'transport_python':'/opt/homebrew/bin/python3','retry_attempt_limit':1})}
            _,result,error=download_one(row)
            self.assertIsNone(error)
            try:
                self.assertEqual(Path(result['temp']).read_bytes(),payload)
                self.assertEqual(result['sha256'],hashlib.sha256(payload).hexdigest())
                self.assertEqual(result['media'],'application/pdf')
                self.assertIn('OpenSSL 3.',result['transport_identity']['ssl'])
            finally:Path(result['temp']).unlink(missing_ok=True)
        finally:server.shutdown();worker.join();server.server_close()

    def test_numeric_upload_name_is_not_a_document_year(self):
        self.assertFalse(relevant(date_evidence('קובץ','24/05/2017','https://example.org/1614846592.2025.pdf')))
        self.assertFalse(relevant(date_evidence('קובץ','','https://example.org/1614846592.2025.pdf')))

    def test_short_dates_and_lower_boundary(self):
        self.assertIn('2023',years('5.9.23'))
        self.assertTrue(relevant(date_evidence('פרוטוקול 5.9.23','','https://example.org/123.pdf')))
        self.assertFalse(relevant('תקציב 2022'))
        self.assertTrue(relevant('תקציב 2023'))

    def test_publisher_title_overrides_new_upload_folder(self):
        self.assertFalse(relevant(date_evidence('דוח 2021','','https://example.org/uploads/2025/123.pdf')))

    def test_preextracted_registration_preserves_page_accounting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'blank.pdf';writer=PdfWriter();writer.add_blank_page(width=100,height=100);writer.write(path)
            extraction=corpus.pdf_pages(path)
            c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
            c.executescript('''create table documents(id text primary key,municipality text,source_path text,sha256 text,
              pages integer,text_pages integer,characters integer,retrieval_status text,semantic_status text,metadata_status text,metadata_json text);
              create table document_formats(document_id text,media_type text,extension text);
              create table pages(document_id text,page integer,raw_text text,primary key(document_id,page));
              create virtual table page_search using fts5(document_id unindexed,page unindexed,text);''')
            with patch.object(corpus,'log'),patch.object(corpus,'pdf_pages',side_effect=AssertionError('must reuse bounded extraction')):
                did,added=corpus.index_document(c,'fixture',path,'Fixture',corpus.digest(path),{},pdf_extraction=extraction)
                self.assertTrue(added)
                self.assertEqual(tuple(c.execute('select pages,text_pages,semantic_status from documents').fetchone()),(1,0,'validation_not_run'))
                self.assertEqual(c.execute('select raw_text from pages').fetchone()[0],'')
                self.assertEqual(corpus.index_document(c,'duplicate',path,'Fixture',corpus.digest(path),{}),('fixture',False))
            c.close()

    def test_reviewed_html_and_workbook_extraction_is_used_for_search(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as db:
            db.executescript("""
                CREATE TABLE documents(id TEXT PRIMARY KEY, municipality TEXT, source_path TEXT, sha256 TEXT,
                    pages INTEGER, text_pages INTEGER, characters INTEGER, retrieval_status TEXT,
                    semantic_status TEXT, metadata_status TEXT, metadata_json TEXT);
                CREATE TABLE document_formats(document_id TEXT, media_type TEXT, extension TEXT);
                CREATE TABLE pages(document_id TEXT, page INTEGER, raw_text TEXT, PRIMARY KEY(document_id,page));
                CREATE VIRTUAL TABLE page_search USING fts5(document_id UNINDEXED,page UNINDEXED,text);
            """)
            html = Path(tmp) / "publication.html"
            html.write_text("<main><p>Reviewed article</p><div>Interface label</div></main>")
            book_file = Path(tmp) / "book.xlsx"
            workbook = Workbook()
            workbook.active.append(["Reviewed value", "Outside reviewed range"])
            workbook.create_sheet("Second section").append(["Outside reviewed sheet"])
            workbook.save(book_file)
            fixtures = [
                ("html", html, "text/html", [(1, "Reviewed article")]),
                ("workbook", book_file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                 [(1, "Reviewed value"), (2, "")]),
            ]
            with patch.object(corpus, "log"):
                for ident, path, media, expected in fixtures:
                    with self.subTest(media=media):
                        self.assertEqual(corpus.index_document(
                            db, ident, path, "Fixture", corpus.digest(path), {}, media,
                            reviewed_extraction=(expected, {"scope_proof": "example"}),
                        ), (ident, True))
                        self.assertEqual(db.execute(
                            "SELECT page,raw_text FROM pages WHERE document_id=? ORDER BY page", (ident,)
                        ).fetchall(), expected)
                        self.assertEqual(db.execute(
                            "SELECT page,text FROM page_search WHERE document_id=?", (ident,)
                        ).fetchall(), [(1, corpus.search_text(expected[0][1]))])
                        self.assertEqual(json.loads(db.execute(
                            "SELECT metadata_json FROM documents WHERE id=?", (ident,)
                        ).fetchone()[0])["scope_proof"], "example")

    def test_workbook_witnesses_keep_multiline_values_and_source_dates(self):
        from datetime import date
        from formats_2020 import xlsx_pages
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet["A1"] = "Permit description\n\nAs printed\tcontinued"
            sheet["B1"] = date(2025, 1, 30)
            sheet["A2"] = "Hidden"
            sheet.row_dimensions[2].hidden = True
            workbook.save(path)
            pages, metadata = xlsx_pages(
                path, {"Sheet": ["A1:B2"]}, witnessed_cells={"Sheet": {"A1", "B1", "A2"}},
            )
            self.assertEqual(metadata["indexed_cell_witness_values"]["Sheet"], {
                "A1": "Permit description\n\nAs printed\tcontinued", "B1": "2025-01-30 00:00:00",
            })
            self.assertNotIn("Hidden", pages[0][1])

if __name__=='__main__':unittest.main()
