"""Bounded storage and source-index checks; these do not validate semantics."""
import json
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import fitz
import acquire
import corpus
import pdf_text
from bs4 import BeautifulSoup


class IngestionTests(unittest.TestCase):
    def test_one_difficult_page_does_not_discard_later_pages(self):
        class Page:
            def __init__(self, text):
                self.text = text
            def extract_text(self):
                if self.text is None:
                    raise ValueError('Deliberately unreadable fixture page')
                return self.text
        stream = io.StringIO()
        pdf_text.write_pages([Page('first'), Page(None), Page('third')], stream)
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual(records[0]['total_pages'], 3)
        self.assertEqual(records[2]['page_error'], 2)
        self.assertEqual(records[3], {'page': 3, 'text': 'third'})

    def test_source_unicode_separators_cannot_drop_page_records(self):
        original = {'page': 50, 'text': 'תאריך 01.03.25\u2028חשבון\u2029מקור\x85סוף'}
        stream = io.StringIO()
        pdf_text.write_record(stream, original)
        pdf_text.write_record(stream, {'page': 51, 'text': 'Next page'})
        lines = stream.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0]), original)
        self.assertEqual(json.loads(lines[1])['page'], 51)

    def test_joined_hebrew_and_latin_identifiers_remain_searchable(self):
        raw = 'תיק2021-01764 של142,800\n1328200920השת ABC123Z'
        c = sqlite3.connect(':memory:')
        c.execute('CREATE VIRTUAL TABLE search USING fts5(text)')
        c.execute('INSERT INTO search VALUES(?)', (corpus.search_text(raw),))
        for query in ['2021 AND 01764 AND 142 AND 800', '1328200920', 'ABC AND 123 AND Z', 'ABC123Z']:
            self.assertEqual(c.execute('SELECT count(*) FROM search WHERE search MATCH ?', (query,)).fetchone()[0], 1)
        self.assertTrue(c.execute('SELECT text FROM search').fetchone()[0].startswith(raw))

    def test_relative_file_uses_publisher_base_element(self):
        soup = BeautifulSoup('<base href="https://example.org/"><a href="./uploads/a.pdf">File</a>', 'html.parser')
        base = acquire.document_base(soup, 'https://example.org/category/')
        self.assertEqual(acquire.urljoin(base, soup.a['href']), 'https://example.org/uploads/a.pdf')

    def test_office_format_uses_archive_structure_not_filename(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'misleading.pdf'
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr('xl/workbook.xml', '<workbook/>')
            self.assertEqual(acquire.detect_format(path)[1], '.xlsx')
            path.write_text('<html>Access denied</html>')
            with self.assertRaises(ValueError):
                acquire.detect_format(path)

    def test_url_encodings_deduplicate_without_losing_query(self):
        self.assertEqual(acquire.normalize_url('https://www.haifa.muni.il/תקציב 2025.pdf?q=2'),
                         acquire.normalize_url('https://www.haifa.muni.il/%D7%AA%D7%A7%D7%A6%D7%99%D7%91%202025.pdf?q=2'))
        self.assertNotEqual(acquire.normalize_url('https://example.org/a.pdf?q=2'),
                            acquire.normalize_url('https://example.org/a.pdf?q=3'))

    def test_source_host_boundary(self):
        self.assertTrue(acquire.allowed('https://api.petah-tikva.muni.il/media/a.pdf', ['petah-tikva.muni.il']))
        self.assertFalse(acquire.allowed('https://petah-tikva.muni.il.example.com/a.pdf', ['petah-tikva.muni.il']))
        self.assertFalse(acquire.allowed('file:///tmp/a.pdf', ['petah-tikva.muni.il']))

    def test_stored_extension_matches_actual_format(self):
        self.assertEqual(corpus.source_name('archive-item', {}, '.pdf'), 'archive-item.pdf')
        self.assertEqual(corpus.source_name('misleading.pdf', {}, '.xlsx'), 'misleading.xlsx')
        self.assertEqual(corpus.source_name('meeting-1.07.26', {}, '.pdf'), 'meeting-1.07.26.pdf')

    def test_same_name_cannot_overwrite_different_original(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            one = base / 'one' / 'budget.pdf'
            two = base / 'two' / 'budget.pdf'
            one.parent.mkdir(); two.parent.mkdir()
            one.write_bytes(b'first source'); two.write_bytes(b'second source')
            with patch.object(corpus, 'ROOT', base / 'collection'):
                a = corpus.store_file(one, 'Example City', {}, corpus.digest(one), '.pdf')
                b = corpus.store_file(two, 'Example City', {}, corpus.digest(two), '.pdf')
                replay = corpus.store_file(one, 'Example City', {}, corpus.digest(one), '.pdf')
            self.assertEqual(a, replay)
            self.assertNotEqual(a, b)
            self.assertEqual(a.read_bytes(), b'first source')
            self.assertEqual(b.read_bytes(), b'second source')

    def test_page_boundaries_blank_pages_and_idempotent_import(self):
        with tempfile.TemporaryDirectory() as temporary:
            p = Path(temporary) / 'sample.pdf'
            pdf = fitz.open(); page = pdf.new_page(); page.insert_text((40,40), 'First page source')
            pdf.new_page(); pdf.save(p); pdf.close()
            c = sqlite3.connect(':memory:'); c.row_factory=sqlite3.Row
            c.executescript('''CREATE TABLE documents(id TEXT PRIMARY KEY,municipality TEXT,source_path TEXT,
              sha256 TEXT,pages INTEGER,text_pages INTEGER,characters INTEGER,retrieval_status TEXT,
              semantic_status TEXT,metadata_status TEXT,metadata_json TEXT);
              CREATE TABLE document_formats(document_id TEXT,media_type TEXT,extension TEXT);
              CREATE TABLE pages(document_id TEXT,page INTEGER,raw_text TEXT,PRIMARY KEY(document_id,page));
              CREATE VIRTUAL TABLE page_search USING fts5(document_id UNINDEXED,page UNINDEXED,text);''')
            with patch.object(corpus, 'log'):
                first=corpus.index_document(c,'item',p,'Example City',corpus.digest(p),{})
                second=corpus.index_document(c,'different-id',p,'Example City',corpus.digest(p),{})
            self.assertEqual(first, ('item',True)); self.assertEqual(second,('item',False))
            self.assertEqual(c.execute('SELECT count(*) FROM pages').fetchone()[0],2)
            self.assertEqual(c.execute('SELECT raw_text FROM pages WHERE page=2').fetchone()[0],'')
            row=c.execute('SELECT * FROM documents').fetchone()
            self.assertEqual(row['retrieval_status'],'partial_native_text')
            self.assertEqual(row['semantic_status'],'validation_not_run')
            self.assertEqual(c.execute("SELECT page FROM page_search WHERE page_search MATCH 'First'").fetchone()[0],1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
