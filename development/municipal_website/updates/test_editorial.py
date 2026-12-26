"""Integration checks against the pinned, verified private baseline. All mutations are isolated."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile
import json
import shutil
import unittest

from inputs import WORK, PACKAGE, read, sha, ro, digest, encode
import editorial
import edition
import reader
import workflow


class PrivateContent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with ro(WORK/'updates.sqlite3') as db:
            result=json.loads(db.execute('select value from comparison_baseline').fetchone()[0])
        cls.baseline=Path(result['path'])
        cls.manifest=read(cls.baseline/'release.json')
        cls.current=editorial.validate(cls.baseline,cls.manifest)
        cls.lot='intake-kz-licensing-6199-2-2026'

    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.site=self.root/'site'
        self.resident=self.site/'resident'
        self.resident.mkdir(parents=True)
        self.book=deepcopy(self.current)
        self.file=self.site/editorial.content.FILE
        self.cases=self.site/editorial.COMPARISON
        for name in editorial.COMPONENTS:
            (self.site/name).parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(self.baseline/'site'/name,self.site/name)

    def test_corrupt_missing_mixed(self):
        broken=deepcopy(self.manifest)
        broken['snapshot']='0'*64
        with self.assertRaises(ValueError):
            editorial.validate(self.root,broken)
        for name in editorial.COMPONENTS:
            file=self.site/name
            original=file.read_bytes()
            file.write_bytes(original+b'x')
            with self.assertRaises(ValueError):
                editorial.validate(self.root,self.manifest)
            file.unlink()
            with self.assertRaises((OSError,ValueError)):
                editorial.validate(self.root,self.manifest)
            file.write_bytes(original)
        broken=deepcopy(self.manifest)
        del broken['files'][editorial.content.FILE]
        broken['snapshot']=edition.manage.snapshot_id(broken['files'])
        with self.assertRaises(ValueError):
            editorial.validate(self.root,broken)
        with self.assertRaises(RuntimeError):
            edition.manage.source_package(self.baseline)

    def test_no_checkout_fallback(self):
        with patch.object(editorial,'capture',side_effect=AssertionError),patch.object(
                editorial,'AUTHOR',self.root/'absent'):
            resources=reader.preview_resources(self.baseline/'site/resident',self.manifest)
            self.assertEqual(json.loads(resources[editorial.content.ROUTE]),self.current)
            with self.assertRaises(ValueError):
                reader.preview_resources(PACKAGE/'site/resident',read(PACKAGE/'release.json'))

    def prepare(self):
        return editorial.content.prepare(self.book,self.resident,self.manifest['citations'])

    def originals(self,corrupt=None):
        for file in editorial.content.INPUTS:
            shutil.copyfile(self.baseline/'site/resident'/file,self.resident/file)
        with ZipFile(self.baseline/'site/resident/official-sources.zip') as z,ZipFile(
                self.resident/'official-sources.zip','w') as dest:
            for doc in {v['doc'] for v in self.book['decision_briefs'].values()}:
                name=doc+'.pdf'
                dest.writestr(name,z.read(name) if doc!=corrupt else b'wrong bytes')

    def test_conflicting_pdf_only_withholds_dependent_briefs(self):
        doc=self.book['decision_briefs'][self.lot]['doc']
        self.originals(doc)
        self.assertEqual(set(self.prepare()['decision_briefs']),
                         {k for k,v in self.book['decision_briefs'].items() if v['doc']!=doc})

    def test_unreviewed_warning_edit_rejected(self):
        book=read(editorial.AUTHOR)
        book['comparisons']['conflicts'].popitem()
        path=self.root/'changed.json'
        path.write_text(encode(book))
        with patch.object(editorial,'AUTHOR',path),self.assertRaisesRegex(ValueError,'warnings'):
            editorial.capture()

    def test_stale_decision(self):
        self.originals()
        timeline=self.resident/'timeline.json'
        data=read(timeline)
        record=next(x for x in data['records'] if x['id']==self.lot)
        data['events'][record['milestone']]['body']+=' (test)'
        timeline.write_text(encode(data))
        changes=editorial.differences(self.current,self.prepare(),self.book)
        self.assertEqual([(x['id'],x['kind']) for x in changes],[(self.lot,'withheld')])
        self.assertIn(self.lot,{x['id'] for x in read(timeline)['records']})

    def test_warning_and_revision(self):
        self.originals()
        self.book['comparisons']['conflicts'][self.lot]='0'*64
        self.assertNotIn(self.lot,self.prepare()['decision_briefs'])
        self.cases.write_bytes(self.cases.read_bytes()+b'\n')
        with self.assertRaises(ValueError):
            editorial.validate(self.root,self.manifest)

    def test_delta_classification_and_no_churn(self):
        self.originals()
        data=self.prepare()
        self.assertEqual(editorial.differences(self.current,data,self.book),[])
        brief=self.book['decision_briefs'].pop(self.lot)
        removed=self.prepare()
        self.assertEqual(editorial.differences(self.current,removed,self.book)[0]['kind'],'withdrawn')
        self.book['decision_briefs'][self.lot]=brief
        self.assertEqual(editorial.differences(removed,data,self.book)[0]['kind'],'new')
        brief['what']=brief['title']
        self.assertEqual(editorial.differences(self.current,self.prepare(),self.book)[0]['kind'],'modified')

    def test_interrupted_construction_keeps_prior_manifest(self):
        dest=self.root/'candidates'/'new'
        prior=sha(self.baseline/'release.json')
        with patch.object(edition,'check_retained'),patch.object(edition.subprocess,'run',side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                edition.build({}, {},dest)
        self.assertEqual(list(dest.parent.iterdir()),[])
        self.assertEqual(sha(self.baseline/'release.json'),prior)


if __name__=='__main__':
    unittest.main()
