"""Test signed Reader links independently of catalogue-wide retrieval status."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

import pymupdf
from inputs import digest,sha
from resident_rag import indexed_original


class LinkedOriginal(TestCase):
    def setUp(self):
        self.source=Path(self.enterContext(TemporaryDirectory()))/'example.pdf'
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((50,50),'posted decision')
            pdf.new_page().insert_text((50,50),'separate')
            pdf.save(self.source)
        h=sha(self.source)
        doc='doc-'+h[:20]
        self.ref=dict(doc=doc,sha=h,page=1)
        self.loc=dict(doc=doc,sha=h,pages=[1],unit='original',web=False)
        self.row=dict(media_type='application/pdf',sha256=h,retrieval_status='metadata_only')
        cat=SimpleNamespace(rows={doc:self.row})
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('create table entries(kind,id,payload,uses);create table items(kind,id,title,body);')
        self.history=SimpleNamespace(index=SimpleNamespace(catalog=cat),export=SimpleNamespace(db=self.db))

    def evidence(self,body='posted decision',**change):
        self.db.executescript('delete from entries;delete from items;')
        uses=dict(index=True,evidence=True)
        uses.update(change)
        packet=dict(locator=self.loc,content=digest(['a',body]))
        self.db.execute("insert into entries values('source',1,?,?)",(json.dumps(packet),json.dumps(uses)))
        self.db.execute("insert into items values('source',1,'a',?)",(body,))

    def accepted(self):
        return indexed_original(self.history,self.ref,self.source)

    def test_match_requires_current_indexed_body_and_export(self):
        self.assertFalse(self.accepted())
        self.evidence()
        self.assertTrue(self.accepted())
        self.db.execute("update items set body='posted'")
        self.assertFalse(self.accepted())
        for uses in (dict(index=False),dict(evidence=False)):
            self.evidence(**uses)
            self.assertFalse(self.accepted())
        for body in ('','separate','different text'):
            self.evidence(body)
            self.assertFalse(self.accepted())

    def test_original_page_only(self):
        for change in (dict(unit='ocr'),dict(sha='other'),dict(web=True),dict(pages=[2]),dict(pages=[1,2])):
            with self.subTest(change=change):
                saved=self.loc
                self.loc=dict(saved,**change)
                self.evidence()
                self.assertFalse(self.accepted())
                self.loc=saved
        self.evidence()
        for status in ('excluded_preview_metadata','reviewed_ocr','image_only_needs_text','sealed'):
            self.row['retrieval_status']=status
            self.assertFalse(self.accepted())
