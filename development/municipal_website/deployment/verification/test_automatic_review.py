"""Offline qualification and handoff controls. No approval, signing or installation."""
import json
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
import automatic_review as qa
from automatic_review import g1


class Qualification(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.items={}
        self.folders={}
        for role in qa.ROLES:
            folder=self.root/role
            self.folders[role]=folder
            resident=folder/'site/resident'
            resident.mkdir(parents=True)
            for name in ('presentation.json','timeline.json','corpus.sqlite3',
                         'official-sources.zip','source-text-cache.zip'):
                (resident/name).write_text(role)
            files=g1.inventory(folder/'site')
            snapshot=g1.digest(g1.canonical(files))
            data=dict(files=files,snapshot=snapshot,release=role,commit='c'*40,reader_only=True,
                      resident_scope_approved=False,google_accounts=True,email_accounts=True)
            raw=g1.canonical(data)
            (folder/'release.json').write_bytes(raw)
            expected=dict(pin=g1.digest(raw),commit=data['commit'],snapshot=snapshot)
            self.items[role]=qa.package(folder,expected)
        self.report=self.root/'qualification.json'
        qa.save(self.report,dict(decision='GO',packages=self.items,errors=[],
            policy=g1.QA_POLICY,production_authorized=False,status=dict.fromkeys(g1.REQUIRED_QA,'PASS')))
        self.pin=self.items['candidate']['projected']

    def issue(self):
        qa.issue(self.root,self.folders,self.items,self.report,{})
        self.delivery=self.root/'handoff'
        self.fetch=lambda name:(self.delivery/name).read_bytes()

    def test_trusted_pair_contract(self):
        self.issue()
        for item in self.items.values():
            g1.check_pair(item['projected'],self.fetch)
        (self.delivery/(self.items['rollback']['projected']+'.checks.json')).unlink()
        with self.assertRaises(FileNotFoundError):
            g1.check_pair(self.pin,self.fetch)

    def test_no_conversion(self):
        self.issue()
        path=self.delivery/(self.pin+'.checks.json')
        original=qa.load(path)
        for key in g1.REQUIRED_QA:
            for value in ('BLOCKED','INCOMPLETE','FAIL','REVIEW',True,None):
                states=original['status'].copy()
                if value is None:
                    del states[key]
                else:
                    states[key]=value
                path.write_bytes(g1.canonical(dict(original,status=states)))
                with self.assertRaises(ValueError):
                    g1.check_pair(self.pin,self.fetch)

    def test_unauthorized_reuse(self):
        baseline=dict(candidate=self.items['candidate'],previous=self.items['rollback'])
        self.assertTrue(qa.reviewed_pair(self.items,baseline))
        for key in ('pin','snapshot','inventory','commit'):
            changed=dict(self.items,candidate=dict(self.items['candidate'],**{key:'0'*64}))
            self.assertFalse(qa.reviewed_pair(changed,baseline))
        self.issue()
        path=self.delivery/(self.pin+'.checks.json')
        original=qa.load(path)
        for change in (dict(policy='legacy'),dict(manifest_sha256='0'*64),
                       dict(qualification_sha256='f'*64),dict(acceptance_sha256='a'*64)):
            path.write_bytes(g1.canonical(dict(original,**change)))
            with self.assertRaises(ValueError):
                g1.check_pair(self.pin,self.fetch)

    def test_changed_files(self):
        package=self.folders['candidate']
        with self.assertRaisesRegex(ValueError,'Manifest mismatch'):
            qa.package(package,self.items['rollback'])
        (package/'site/resident/timeline.json').write_text('changed')
        with self.assertRaisesRegex(ValueError,'inventory differs'):
            qa.package(package,self.items['candidate'])

    def test_changed_pair_routes_and_stops_before_handoff(self):
        # Exercise orchestration with isolated doubles, never live identities.
        receipt=self.root/'build.json'
        qa.save(receipt,dict(candidate=self.items['candidate'],previous=self.items['rollback']))
        (self.root/'specialist-preview').mkdir()
        qa.save(self.root/'specialist-preview/config.json',dict(models=str(self.root)))
        (self.root/'reader-rollback-acceptance').mkdir()
        qa.save(self.root/'reader-rollback-acceptance/identity.json',
                dict(candidate=dict(self.items['candidate'],inventory='0'*64),previous=self.items['rollback']))
        args=SimpleNamespace(**self.folders,workspace=self.root,identity=receipt,output=self.root/'run')
        def simulated(log,*unused):
            log.write_text('PASS browser and HTTP simulated\n'*2)
        with patch.object(qa,'locked',return_value='test'),patch.object(qa,'private_environment'), \
             patch.object(qa.g1,'model_inventory',return_value={}),patch.object(qa,'launch',simulated), \
             patch.object(qa,'fresh') as fresh,patch.object(qa,'history') as history, \
             patch.object(qa,'switch',side_effect=ValueError('Missing rehearsal')):
            with self.assertRaisesRegex(ValueError,'Missing rehearsal'):
                qa.qualify(args)
            history.assert_not_called()
            self.assertEqual([c.args[1] for c in fresh.call_args_list],list(self.folders.values()))
            self.assertEqual(qa.load(args.output/'qualification.json')['decision'],'NO-GO')
            self.assertFalse((args.output/'handoff').exists())

    def test_unapproved_archive(self):
        fake=self.root/'old.json'
        fake.write_text('{"decision":"GO"}')
        with patch.object(qa,'load',return_value={'old':dict(paths=['old.json'],sha256='0'*64)}):
            with self.assertRaisesRegex(ValueError,'Changed independent QA'):
                qa.locked(self.root,'old')

    def test_overflow_preserves_other_profile(self):
        rows=[dict(engine=e,width=w,scale=s) for e,w,s in qa.LAYOUTS if e=='chromium' or w==390]
        failure=qa.LayoutFailure([('webkit',390,2,['HTML'])],self.root/'log',rows)
        self.assertEqual(failure.mobile,dict(mobile_webkit='FAIL',mobile_chromium='PASS'))

    def test_reflow_requires_current_complete_matrix(self):
        log=self.root/'reflow.log'
        rows=[dict(engine=e,width=w,scale=s,details=dict(overflow=[])) for e,w,s in qa.LAYOUTS]
        def write(entries):
            log.write_bytes(b''.join(json.dumps(x).encode()+b'\n' for x in entries))
        write(rows)
        qa.layouts(log)
        for partial in (rows[:-1],rows[:-1]+rows[:1]):
            write(partial)
            with self.assertRaisesRegex(ValueError,'Responsive layouts'):
                qa.layouts(log)
        for row in rows:
            if row['engine']=='webkit' and row['width']==390:
                row['details']['overflow']=['HTML']
        write(rows)
        with self.assertRaises(qa.LayoutFailure):
            qa.layouts(log)

    def test_incomplete_browser(self):
        with self.assertRaisesRegex(ValueError,'Keyboard matrix'):
            qa.keyboard([], 'test')
        with self.assertRaisesRegex(ValueError,'Missing profile'):
            qa.browser([],None,None,None,None,None,None)

    def test_contrast(self):
        self.assertAlmostEqual(qa.luminance([255]*3),1)
        self.assertAlmostEqual(qa.luminance([0]*3),0)
        with self.assertRaises(FileNotFoundError):
            qa.contrast(self.root,dict(file='missing-qa-sample'))

    def test_missing_reference(self):
        tests=[dict(id=str(i),attempt=1,status='pass',control=i<24) for i in range(51)]
        report=dict(tests=tests,status='pass',execution='complete',errors=[])
        with self.assertRaisesRegex(ValueError,'Factual'):
            qa.regression(report,{})
        tests[0]['status']='incomplete'
        with self.assertRaisesRegex(ValueError,'Regression'):
            qa.regression(report,{})
