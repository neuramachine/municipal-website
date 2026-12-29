"""Exercise editorial eligibility without a live Reader, owner DB or model."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from macos import manage, resident_content as content


class DecisionBriefTests(unittest.TestCase):
    def setUp(self):
        self.site = Path(self.enterContext(TemporaryDirectory()))
        self.resident = self.site/'resident'
        self.resident.mkdir()
        pdf = b'test document'
        self.sha = sha = sha256(pdf).hexdigest()
        self.doc = doc = 'doc-'+sha[:20]
        with ZipFile(self.resident/'official-sources.zip', 'w') as archive:
            archive.writestr(doc+'.pdf', pdf)
        self.citations = {doc:sha}
        self.event = dict(id='m', issue='i', record='k', observed='2026-01-01', pages=[2,3],
                          body='reviewed', source=dict(sha=sha, format='pdf'))
        self.timeline = dict(cities=[dict(id=content.CITY)], issues=[dict(id='i',city=content.CITY)],
                             records=[dict(id='k',issue='i',milestone='m',is_decision=True,original_live=True)],
                             events={'m':self.event}, source_copies={sha:doc})
        self.episode = dict(id='k', municipality_id=content.CITY, date=self.event['observed'],
                            is_protocol_decision=True, claim_ids=['claim'], evidence_ids=['e'],
                            uncertainty_ids=[], document_id='citizen-document:'+sha,
                            review_status='independently_reviewed_codex', human_review='not_performed')
        view = dict(episode_id='k', coverage='supported', evidence_ids=['e'],
                    passages=[dict(page=n,evidence_id='e') for n in [2,3]])
        self.presentation = dict(episodes=[self.episode], claims=[dict(id='claim',episode_id='k')],
                                 evidence=[dict(id='e',document_sha256=sha,physical_pages=[2,3],
                                                document_id=self.episode['document_id'])],
                                 hebrew_presentation=dict(records={'k':dict(summary='reviewed')}),
                                 item_source_passages=dict(views={'record:k':view},presentation_corrections={}))
        self.publishers = {doc:dict(sha256=sha,mime='application/pdf')}
        self.inputs = (self.timeline, self.presentation, self.publishers, {'e':doc})
        self.copy = dict(title='test',what='what',who='who',why='why',page=2,doc=doc,sha256=sha,
                         evidence_id='e',review_revision='review',review_status=self.episode['review_status'],
                         human_review='not_performed')
        self.copy['decision_revision'] = content.Decisions(*self.inputs).dependency('k', self.copy)
        self.book = dict(format=1,municipality=content.CITY,decision_briefs={'k':self.copy},
                         comparisons=dict(warnings=[],sha256='0'*64))

    def prepare(self):
        for name, value in zip(content.INPUTS, self.inputs, strict=True):
            (self.resident/name).write_bytes(content.encoded(value))
        return content.prepare(self.book, self.resident, self.citations)

    def test_changes_require_review(self):
        self.assertIn('k', self.prepare()['decision_briefs'])
        for target, name, value in (
                (self.timeline['records'][0], 'original_live', False),
                (self.event, 'body', 'corrected'), (self.event, 'warning', True),
                (self.episode, 'municipality_id', 'other'), (self.episode, 'subject', 'corrected'),
                (self.episode, 'uncertainty_ids', ['unresolved']),
                (self.episode, 'human_review', 'performed'),
                (self.presentation['claims'][0], 'qualifications', ['conditional']),
                (self.presentation['hebrew_presentation']['records']['k'], 'summary', 'new'),
                (self.publishers[self.doc], 'sha256', '0'*64), (self.copy, 'page', 3),
                (self.copy, 'page', 0), (self.copy, 'doc', 'other'), (self.copy, 'review_revision', 'new'),
                (self.book['comparisons'], 'warnings', ['k']), (self.book, 'decision_briefs', {})):
            with self.subTest(field=name):
                old = deepcopy(target)
                target[name] = value
                self.assertEqual({}, self.prepare()['decision_briefs'])
                target.clear()
                target.update(old)
        self.publishers.clear()
        self.assertEqual({}, self.prepare()['decision_briefs'])

    def test_wrong_original_bytes(self):
        with ZipFile(self.resident/'official-sources.zip','w') as archive:
            archive.writestr(self.doc+'.pdf', b'replaced')
        self.assertEqual({}, self.prepare()['decision_briefs'])

    def test_source_addition_and_edition_binding(self):
        first = self.prepare()
        self.timeline['source_copies']['a'*64] = 'doc-'+'a'*20
        self.timeline['source_formats'] = {self.doc:'application/pdf', 'doc-'+'a'*20:'text/plain'}
        second = self.prepare()
        self.assertEqual(first['decision_briefs'], second['decision_briefs'])
        self.assertNotEqual(first['inputs'], second['inputs'])
        self.assertIsNone(content.packaged(self.site, dict(files={})))
        (self.site/content.FILE).write_bytes(content.encoded(first))
        files = {str(p.relative_to(self.site)):manage.filehash(p) for p in self.site.rglob('*') if p.is_file()}
        manifest = dict(files=files, snapshot=manage.snapshot_id(files), citations=self.citations)
        with self.assertRaisesRegex(ValueError, 'Stale'):
            content.packaged(self.site, manifest)
        (self.site/content.FILE).write_bytes(content.encoded(second))
        files[content.FILE] = manage.filehash(self.site/content.FILE)
        with self.assertRaisesRegex(ValueError, 'edition'):
            content.packaged(self.site, manifest)
        manifest['snapshot'] = manage.snapshot_id(files)
        self.assertEqual(json.loads(content.packaged(self.site, manifest)), second)
        self.copy['title'] = 'test revision'
        revised = self.prepare()
        self.assertNotEqual(revised['decision_briefs']['k']['revision'], second['decision_briefs']['k']['revision'])
        self.copy['title'] = 'test'
        self.assertEqual(self.prepare(), second)

    def test_reviewed_comparison_warnings_match_registers(self):
        root = Path(__file__).resolve().parents[3]
        release = root.parent/'release.json'
        if release.is_file() and root.name == 'site':
            manifest = json.loads(release.read_bytes())
            raw = content.packaged(root, manifest)
            if not manifest.get('unified_reader') and raw is None:
                return
            self.assertIsNotNone(raw, 'The unified release must include its reviewed content')
        else:
            raw = (root/content.EDITORIAL).read_bytes()
        book = json.loads(raw)['comparisons']
        self.assertEqual(set(book['conflicts']), {k for k,v in book['steps'].items() if v.get('warning')})
        self.assertEqual(len(book['conflicts']), 5)
