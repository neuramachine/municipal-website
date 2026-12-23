"""Keep inspection of public PDF evidence bounded without bypassing visibility checks."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import numpy as np
import pymupdf

import evidence_selection
from deployment.macos.resident_catalog import visible_page


class PageInspection(TestCase):
    def test_skip_irrelevant_identifiers_before_inspecting_a_vote_page(self):
        inspected = set()

        class Catalog:
            def eligible(self, doc, pages):
                inspected.add(doc)
                return False

        index = SimpleNamespace(
            catalog=Catalog(), split=0, numbers={'847/6': {1}},
            rows=[dict(doc=d, pages=[1], unit='text') for d in ('other', 'matching')])
        # A page with a better similarity score belongs to a different file.
        scores = np.array([1.0, .5])
        db = Mock()
        result = evidence_selection.select(
            index, db, 'תיק 847/6', set(), (scores, scores, scores, {}), None)
        self.assertEqual(result, [])
        self.assertEqual(inspected, {'matching'})
        db.execute.assert_not_called()

    def test_redaction_at_end_of_annotation_list_blocks_page(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            for offset in range(75):
                page.add_rect_annot((25, offset + 30, 32, offset + 37))
            self.assertTrue(visible_page(page))
            page.add_redact_annot((200, 200, 245, 230))
            self.assertFalse(visible_page(page))

    def test_hidden_text_and_overpainting_stay_blocked(self):
        for mark in ('clear', 'white', 'dark', 'outline', 'background', 'hidden', 'beside'):
            with self.subTest(mark=mark), pymupdf.open() as pdf:
                page = pdf.new_page()
                box = pymupdf.Rect(60, 60, 230, 93)
                if mark == 'background':
                    page.draw_rect(box, fill=(1, 1, 1))
                page.insert_text((72, 82), 'A public annual report',
                                 render_mode=3 if mark == 'hidden' else 0)
                if mark in ('white', 'dark', 'outline'):
                    page.draw_rect(box, fill={'white': (1, 1, 1), 'dark': (0, 0, 0)}.get(mark))
                elif mark == 'beside':
                    page.draw_rect((240, 60, 310, 93), fill=(1, 1, 1))
                self.assertEqual(visible_page(page), mark in ('clear', 'outline', 'background', 'beside'))
