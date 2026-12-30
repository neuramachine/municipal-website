"""Regression checks for concurrent navigation through the same PDF pages."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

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

    def test_cached_archive_does_not_queue_behind_unrelated_render(self):
        with patch.object(views, '_archives', OrderedDict()), \
             patch.object(views, '_archive_page', return_value=b'image') as render:
            self.assertEqual(views.archive_page(self.path, self.digest), b'image')
            with patch.object(views, 'HTML_RENDER_LOCK') as busy:
                busy.acquire.return_value = False
                self.assertEqual(views.archive_page(self.path, self.digest), b'image')
                busy.acquire.assert_not_called()
                for digest, copy in [(self.digest, True), ('other', False)]:
                    with self.assertRaisesRegex(ValueError, 'renderer busy'):
                        views.archive_page(self.path, digest, print_copy=copy)
            render.assert_called_once()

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

    def test_copy_header_and_markup_are_not_publisher_html(self):
        parent = 'd' * 64
        raw = f'כותרת\nהמפרסם\nתיאור\nמובאה · {parent}\n\n<iframe>בדיקה</iframe>'.encode()
        digest = sha256(raw).hexdigest()
        html = views.copy_document(raw, digest).decode()
        self.assertNotIn(parent, html)
        self.assertIn('<h1>כותרת</h1>', html)
        self.assertIn('&lt;iframe&gt;בדיקה&lt;/iframe&gt;', html)
        with self.assertRaises(ValueError):
            views.copy_document(raw + b'!', digest)

    def test_copy_pages_are_images_bound_to_the_checked_source(self):
        catalog = Mock(spec_set=["source"])
        catalog.source.return_value = self.path, 'text/plain', self.digest
        publication = dict(sha256=self.digest, urls=[])
        previews = views.ReaderPreviews(self.path.parent, catalog, {'item': publication})
        with patch.object(views, 'archive_page', return_value=self.path.read_bytes()) as render:
            metadata = json.loads(previews.get('item', 0)[0])
            self.assertTrue(metadata['snapshot'])
            self.assertEqual(metadata['pages'], 2)
            image, mime, digest = previews.get('item', 2)
            self.assertEqual((mime, digest), ('image/png', self.digest))
            self.assertEqual(image, views.pdf_preview(self.path, 2, 2400))
            render.assert_called_with(self.path, self.digest, print_copy=True)
            with self.assertRaises(IndexError):
                previews.get('item', 3)
            render.reset_mock()
            publication['source_version'] = dict(kind='publisher_structured_data')
            self.assertFalse(json.loads(previews.get('item', 0)[0])['snapshot'])
            publication['sha256'] = '0' * 64
            with self.assertRaises(ValueError):
                previews.get('item', 1)
            render.assert_not_called()


    def test_private_viewer_cannot_fall_back_to_research(self):
        catalog = Mock(spec_set=['source', 'view_source'])
        publication = dict(sha256=self.digest, urls=[])
        previews = views.ReaderPreviews(self.path.parent, catalog, {'item': publication})
        catalog.view_source.return_value = self.path, 'application/pdf', self.digest
        self.assertEqual(previews.get('item', 1)[0], views.pdf_preview(self.path, 1, 2400))
        catalog.view_source.side_effect = KeyError('revoked')
        with self.assertRaises(KeyError):
            previews.get('item', 1)
        catalog.source.assert_not_called()
