"""Regression checks for concurrent navigation through the same PDF pages."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'macos'))
import reader_views as views


class PageCacheTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'source.pdf'
        with views.pymupdf.open() as pdf:
            for label in ('first', 'second'):
                page = pdf.new_page()
                page.insert_text((55, 80), label)
            pdf.save(self.path)
        self.digest = sha256(self.path.read_bytes()).hexdigest()
        self.enterContext(patch.multiple(views, _pages=OrderedDict(), _page_bytes=0))

    def test_parallel_misses_and_page_identity(self):
        expected = views.pdf_preview(self.path, 1, 1800, max_scale=1.3)

        def inline(number):
            return views.pdf_preview(self.path, number, 1800, max_scale=1.3, digest=self.digest)

        with patch.object(views, '_render', wraps=views._render) as render:
            with ThreadPoolExecutor(12) as pool:
                self.assertEqual(list(pool.map(inline, [1]*36)), [expected]*36)
            self.assertEqual(render.call_count, 1)
            self.assertNotEqual(inline(2), expected)
            self.assertNotEqual(views.pdf_preview(self.path, 1, 2400, digest=self.digest), expected)
            self.assertNotEqual(views.pdf_preview(self.path, 1, 1800, digest=self.digest), expected)
            self.assertEqual(inline(0), 2)
            with self.assertRaises(IndexError):
                inline(3)
            self.assertEqual(len(views._pages), 4)
            self.assertEqual(inline(1), expected)

    def test_eviction_and_unverified_reads(self):
        with patch.object(views, '_PAGE_LIMIT', 6), patch.object(views, '_render', return_value=b'abc') as render:
            def read(key):
                return views.pdf_preview(self.path, 1, 1800, digest=key)

            for key in ('a','b','a','c','a','b',None,None):
                self.assertEqual(read(key), b'abc')
            self.assertEqual(render.call_count, 6)
            self.assertEqual(views._page_bytes, 6)
            render.return_value = b'too big'
            self.assertEqual(read('d'), b'too big')
            self.assertEqual(views._page_bytes, 6)
            self.assertEqual(read('a'), b'abc')
