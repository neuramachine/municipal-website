from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import retained_intake as intake


class Intake(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.base = self.root/'site/resident'
        self.base.mkdir(parents=True)
        self.study = self.root/'prior'
        self.study.mkdir()
        self.owner = self.root/'owner.sqlite3'
        with closing(sqlite3.connect(self.owner)) as db, db:
            db.execute('create table documents(sha256 text, municipality text)')
        self.enterContext(patch.object(intake.decisions, 'CORPUS', self.owner))
        self.original = self.study/'record.pdf'
        self.original.write_bytes(b'%PDF-original')
        self.mark = intake.sha(self.original)
        self.url = 'https://town.example/record.pdf'
        self.register = self.study/'edition.json'
        self.record = dict(sha=self.mark, url=self.url, path=str(self.original), title='private title')
        self.register.write_text(json.dumps(dict(sources=dict(old=self.record), story='private answer')))

    def bundle(self, rendered=False):
        packed = self.root/'copy.pdf'
        packed.write_bytes(b'%PDF-excerpt' if rendered else self.original.read_bytes())
        self.copy = intake.sha(packed)
        with ZipFile(self.base/'official-sources.zip', 'w') as zf:
            zf.write(packed, 'record.pdf')
        meta = dict(source_version=dict(publisher_sha256=self.mark, kind='publisher_page_render')) if rendered else {}
        catalogue = dict(doc=dict(mime='application/pdf', urls=[self.url], sha256=self.copy, **meta))
        (self.base/'publishers.json').write_text(json.dumps(catalogue))
        with closing(sqlite3.connect(self.base/'corpus.sqlite3')) as db, db:
            db.execute('create table documents(id,sha256,source_path,metadata_json,retrieval_status,municipality,media_type)')
            db.execute('insert into documents values(?,?,?,?,?,?,?)', (
                'doc', self.copy, 'record.pdf', json.dumps(meta), 'metadata_only', intake.NAME, 'application/pdf'))
        release = self.root/'release.json'
        release.write_text(json.dumps(dict(citations=dict(doc=self.copy),
            files={'resident/'+p.name: intake.sha(p) for p in self.base.iterdir()})))
        self.seal = intake.sha(release)

    def prepare(self):
        return intake.prepare(self.root, self.seal, {self.copy}, self.study)

    def test_trace_only_and_recheck_after_edit(self):
        self.bundle()
        q = self.prepare()
        self.assertEqual(intake.recheck(self.root, q, self.study)['exact'], 1)
        self.assertFalse(q['research'] or q['publication'] or q['files']['doc']['access_granted'])
        self.assertNotIn('private answer', str(q))
        self.assertNotIn('private title', str(q))
        self.original.write_bytes(b'%PDF-another revision')
        with self.assertRaisesRegex(ValueError, 'review selection changed'):
            intake.recheck(self.root, q, self.study)
        self.assertEqual(self.prepare()['summary']['matched'], 0)

    def test_publisher_copy_never_inherits_reader_identity(self):
        self.bundle(True)
        q = self.prepare()
        self.assertEqual(q['summary']['exact'], 0)
        row = q['files']['doc']
        self.assertEqual((row['publisher_sha'], row['reader_sha']), (self.mark, self.copy))
        self.assertIn('separate Reader version', row['issues'])
        with closing(sqlite3.connect(self.owner)) as db, db:
            db.execute('insert into documents values(?,?)', (self.mark, intake.NAME))
        with self.assertRaisesRegex(ValueError, 'existing publisher'):
            intake.recheck(self.root, q, self.study)

    def test_foreign_owner_and_repeated_urls(self):
        self.bundle()
        with closing(sqlite3.connect(self.owner)) as db, db:
            db.execute('insert into documents values(?,?)', (self.mark, 'Other'))
        row = self.prepare()['files']['doc']
        self.assertTrue(row['other_owner'])
        rows = intake.reconcile({'a':row, 'b':dict(row, reader_sha='4'*64)}, {})
        self.assertTrue(all('same URL for different Reader files' in x['issues'] for x in rows.values()))

    def test_excludes_links_and_paths_outside_provenance_root(self):
        self.bundle()
        for path in (self.root/'copy.pdf', self.study/'link.pdf'):
            if path.parent == self.study:
                path.symlink_to(self.original)
            self.register.write_text(json.dumps(dict(sources=dict(old=dict(self.record, path=str(path))))))
            self.assertFalse(self.prepare()['files']['doc']['evidence'])

    def test_changed_container_or_unknown_digest_is_rejected(self):
        self.bundle()
        with self.assertRaisesRegex(ValueError, 'Missing or ambiguous'):
            intake.prepare(self.root, self.seal, {'4'*64}, self.study)
        (self.base/'official-sources.zip').write_bytes(b'different file')
        with self.assertRaisesRegex(ValueError, 'Changed Reader'):
            self.prepare()

    def test_prior_capture_is_not_an_admission_or_a_whole_document_review(self):
        def saved(name, value):
            path = self.study/name
            path.write_text(json.dumps(value))
            return str(path)
        page = 'https://town.example/list/index.html'
        literal = '<a href="./record.pdf">'
        prefix = '<base href="https://town.example/">דף'
        listing = self.study/'list.html'
        listing.write_text(prefix+literal+'Example</a>')
        link = dict(raw_start_tag=literal, source_tag_bytes=len(literal.encode()),
                    source_byte_offset=len(prefix.encode()), resolved_url=self.url)
        def capture(name, url, media, path):
            receipt = dict(request_method='GET', http_status=200, authentication='none', media=media,
                           request_url=url, final_url=url, path=str(path), sha256=intake.sha(path))
            lead = dict(city=intake.NAME, url=url, literal_publisher_link=link)
            return saved(name, dict(capture=receipt, lead=lead, public_attachment_links=[link]))
        source = dict(municipality=intake.NAME, url=self.url, final_url=self.url,
                      path=str(self.original), sha256=self.mark, literal_publisher_link=link,
                      receipt=capture('source.json', self.url, 'application/pdf', self.original),
                      publisher_index_receipt=capture('index.json', page, 'text/html', listing),
                      publisher_page=page)
        written = dict(municipality=intake.NAME, original_sha256=self.mark,
                       pdf_scope=dict(include_pages=[1], deferred_pages=[2]))
        sealed = Path(saved('source-only.json', dict(items=dict(first=source))))
        receipt = dict(path=str(self.register), sha256=intake.sha(self.register))
        review = Path(saved('review.json', dict(items=dict(first=written), review_receipts=[receipt],
                                               source_sha256=intake.sha(sealed))))
        plan = dict(path=str(review), sha256=intake.sha(review))
        meta = dict(source_url=self.url, verified_written_source_review=plan,
                    source_publication_binding=dict(review_plan=plan, source=source, source_review=written))
        run = lambda: intake.archived_receipts(meta, self.mark, self.study)
        row = run()
        self.assertEqual((row['included'],row['deferred'],row['access_granted']), ([1],[2],False))
        listing.write_text(prefix.replace('town.example','else.example')+literal+'Example</a>')
        capture('index.json', page, 'text/html', listing)
        with self.assertRaisesRegex(ValueError, 'Different listing target'):
            run()
        self.register.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Changed review receipt'):
            run()
