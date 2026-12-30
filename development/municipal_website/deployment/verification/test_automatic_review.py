"""Offline qualification and handoff controls. No approval, signing or installation."""
import json
import hashlib
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
import automatic_review as qa
from automatic_review import g1


class HistoryMapRead(unittest.TestCase):
    def setUp(self):
        self.edition = 'approved'
        self.host = 'http://127.0.0.1:39000'
        self.map = self.host+'/govmap-focus.html'
        self.events = [
            [1, 0, 1, 0, 'commit', 2, 20, 21, 1, self.host+'/municipalities/ask', 10],
            [2, 0, 1, 0, 'commit', 3, 30, 31, 21, self.map+'?mode=local', 11],
            [7, 0, 2, 0, 'action', 'goForward'],
            [8, 0, 2, 0, 'start', 13, 3, 31, 'GET', self.map, 'document'],
            [9, 0, 2, 0, 'response', 13, 200, 10, 'text/html', self.edition],
            [10, 0, 2, 0, 'commit', 3, 31, 32, 21, self.map, 13],
            [11, 0, 2, 0, 'finished', 13],
        ]
        self.read = dict(own=31, document_end=10, parent_end=20, start=4, fail=9,
                         url=self.host+'/local-osm.json', typ='fetch', http=200,
                         edition=self.edition, error='net::ERR_ABORTED')

    def replacements(self, events):
        with tempfile.TemporaryDirectory() as work:
            log = Path(work)/'network.jsonl'
            log.write_text(''.join(json.dumps(event)+'\n' for event in events))
            return qa.history_map_replacements(log, self.edition)

    def test_outgoing_map_read(self):
        replacements = self.replacements(self.events)
        for path in ('/local-osm.json', '/context-api/resident-geography'):
            self.assertTrue(qa.replaced_map_read(dict(self.read, url=self.host+path),
                                                replacements, self.edition))

    def test_browser_can_abort_before_headers(self):
        read = dict(self.read, start=8)
        del read['http'], read['edition']
        self.assertTrue(qa.replaced_map_read(read, self.replacements(self.events), self.edition))

    def test_preserve_all_other_failures(self):
        replacements = self.replacements(self.events)
        for change in (dict(fail=6), dict(start=10), dict(error='net::ERR_FAILED'), dict(http=503),
                       dict(edition='different'), dict(parent_end=10), dict(document_end=12),
                       dict(url=self.host+'/_account/session'), dict(url='https://outside/local-osm.json')):
            with self.subTest(change=change):
                self.assertFalse(qa.replaced_map_read(dict(self.read, **change), replacements, self.edition))

    def test_requires_matching_completed_map_in_history(self):
        for index, field, value in ((2, 5, 'click'), (3, 7, 99), (3, 8, 'POST'),
                                    (4, 6, 500), (4, 9, 'different'), (5, 8, 99),
                                    (5, 9, self.host+'/progress-timeline/'), (6, 4, 'failed')):
            with self.subTest(index=index, field=field, value=value):
                events = [row.copy() for row in self.events]
                events[index][field] = value
                self.assertFalse(self.replacements(events))


    def test_replacement_must_finish_before_departure(self):
        for ending in ([11, 0, 2, 0, 'detach', 3, 32],
                       [11, 0, 2, 0, 'detach', 2, 21],
                       [11, 0, 2, 0, 'commit', 3, 32, 33, 21, self.map+'?new', 14],
                       [11, 0, 2, 0, 'teardown']):
            with self.subTest(ending=ending):
                slow = [12, *self.events[-1][1:]]
                self.assertFalse(self.replacements([*self.events[:-1], ending, slow]))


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
        log=self.root/'reader-regression.log'
        log.write_text('fixture')
        proof=dict(candidate=self.items['candidate']['pin'],status='PASS',sha256=qa.digest(log))
        qa.save(self.report,dict(decision='GO',packages=self.items,errors=[],
            reader_regression=proof,files={log.name:qa.digest(log)},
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

    def test_missing_stale_or_wrong_regression_blocks_issue(self):
        report=qa.load(self.report)
        proof=report['reader_regression']
        for change in ({},dict(proof,candidate=self.items['rollback']['pin']),dict(proof,status='FAIL'),
                       dict(proof,sha256='0'*64)):
            self.report.write_bytes(g1.canonical(dict(report,reader_regression=change)))
            with self.assertRaisesRegex(ValueError,'Reader regression evidence'):
                self.issue()
        self.report.write_bytes(g1.canonical(report))
        (self.root/'reader-regression.log').write_text('changed')
        with self.assertRaisesRegex(ValueError,'Reader regression evidence'):
            self.issue()
        self.assertFalse((self.root/'handoff').exists())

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

    def same_edition(self, code=True, different_citations=False):
        candidate=self.folders['candidate']/'site'
        for source in (self.folders['rollback']/'site/resident').iterdir():
            (candidate/'resident'/source.name).write_bytes(source.read_bytes())
        if code:
            (candidate/'app.js').write_text('updated')
        for role,folder in self.folders.items():
            path=folder/'release.json'
            data=qa.load(path)
            data.update(files=g1.inventory(folder/'site'),snapshot=self.items['rollback']['snapshot'],
                        citations={'doc':('b' if different_citations and role=='candidate' else 'a')*64})
            path.write_bytes(g1.canonical(data))
            self.items[role]=qa.package(folder,dict(pin=qa.digest(path),commit=data['commit'],
                                                   snapshot=data['snapshot']))

    def test_same_edition_requires_real_change(self):
        self.same_edition(code=False)
        with self.assertRaisesRegex(ValueError,'distinct releases'):
            qa.switch_pair(self.items,self.folders)
        self.same_edition()
        qa.switch_pair(self.items,self.folders)
        for key in ('pin','projected','inventory'):
            same=dict(self.items['candidate'],**{key:self.items['rollback'][key]})
            with self.subTest(key=key), self.assertRaisesRegex(ValueError,'distinct releases'):
                qa.switch_pair(dict(self.items,candidate=same),self.folders)

    def test_same_edition_requires_same_citations(self):
        self.same_edition(different_citations=True)
        with self.assertRaisesRegex(ValueError,'citation register'):
            qa.switch_pair(self.items,self.folders)

    def test_fresh_switch_requires_exact_destinations(self):
        self.same_edition()
        data={}
        for step in ('promote','rollback','failed-start'):
            item=self.items['candidate' if step=='promote' else 'rollback']
            data[step]=dict(pin=item['pin'],edition=item['snapshot'],same_user=True,status='PASS',
                            held_previous=step=='failed-start',answered=6,http_errors=0,
                            destination_mismatches=0,browser_samples=1,phases=dict(before=1,during=1,after=1))
        qa.transitions(data,self.items)
        with self.assertRaisesRegex(ValueError,'Ambiguous archive'):
            qa.transitions(data,self.items,archived=True)
        for step,row in data.items():
            wrong=self.items['rollback' if step=='promote' else 'candidate']['pin']
            no_pin={k:v for k,v in row.items() if k!='pin'}
            for bad in (no_pin,dict(row,pin=wrong),dict(row,edition='0'*64),dict(row,same_user=False)):
                with self.subTest(step=step,bad=bad), self.assertRaisesRegex(ValueError,'transition evidence'):
                    qa.transitions(dict(data,**{step:bad}),self.items)
        data['failed-start']['held_previous']=False
        with self.assertRaisesRegex(ValueError,'transition evidence'):
            qa.transitions(data,self.items)

    def test_only_enrolled_candidate_evidence_can_save_a_rollback_run(self):
        baseline=self.root/'reader-rollback-acceptance/identity.json'
        baseline.parent.mkdir()
        qa.save(baseline,dict(candidate=self.items['candidate'],previous=self.items['rollback']))
        saved=self.root/'prior'/'candidate'
        saved.mkdir(parents=True)
        self.report=self.root/'prior'/'qualification.json'
        for name in ('regression/results.json','facts.json'):
            (saved/name).parent.mkdir(exist_ok=True)
            qa.save(saved/name,{})
        item=self.items['candidate']
        qa.save(saved/'recovery.json',dict(restored_candidate=dict(manifest_sha256=item['pin']),
                                             verified_restored_models=g1.MODELS,clean=True))
        result=qa.load(self.root/'qualification.json')
        (saved.parent/'reader-regression.log').write_bytes((self.root/'reader-regression.log').read_bytes())
        result.update(models=g1.MODELS,references='ref',files=g1.inventory(saved.parent))
        qa.save(self.report,result)
        self.issue()
        with patch.object(g1,'TRUST',self.delivery),patch.object(g1,'TRUST_UID',self.delivery.stat().st_uid), \
             patch.object(qa.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as diff:
            for action in ('regression','account_results','network','evaluate_browser','fresh_maps'):
                stub=patch.object(qa,action)
                stub.start()
                self.addCleanup(stub.stop)
            self.assertIsNone(qa.verified_rollback(self.root,self.items['rollback'],result))
            for key in ('inventory','pin','snapshot','commit','projected'):
                self.assertIsNone(qa.verified_rollback(self.root,dict(item,**{key:'0'*64}),result))
            for key in ('models','references','policy'):
                self.assertIsNone(qa.verified_rollback(self.root,item,dict(result,**{key:'changed'})))
            diff.return_value.returncode=1
            self.assertIsNone(qa.verified_rollback(self.root,item,result))
            diff.return_value.returncode=0
            original=baseline.read_bytes()
            baseline.write_bytes(g1.canonical(dict(candidate=self.items['rollback'],previous=self.items['rollback'])))
            self.assertIsNone(qa.verified_rollback(self.root,item,result))
            baseline.write_bytes(original)
            self.assertEqual(qa.verified_rollback(self.root,item,result),qa.digest(self.report))
            qa.evaluate_browser.assert_called_once_with(saved,item,unified=False)
            qa.fresh_maps.assert_called_once_with(saved,item)
            (saved/'facts.json').write_text('changed')
            with self.assertRaisesRegex(ValueError,'Changed rollback evidence'):
                qa.verified_rollback(self.root,item,result)
            self.report.write_text('changed')
            with self.assertRaisesRegex(ValueError,'Changed prior qualification'):
                qa.verified_rollback(self.root,item,result)

    def test_reuse_still_requires_fresh_candidate_and_complete_rehearsal(self):
        self.check_new_pair(reuse=True)

    def test_code_only_pair_still_requires_full_rehearsal(self):
        self.same_edition()
        self.check_new_pair()

    def test_changed_pair_routes_and_stops_before_handoff(self):
        self.check_new_pair()

    def test_failed_switch_stops_before_both_suites(self):
        self.check_new_pair(switch_fails=True)

    def test_preview_must_match_release_and_complete_full_suite(self):
        checkout=qa.HERE.parents[3]
        files={p:qa.digest(checkout/p) for p in [
            'development/municipal_reader/site/reader.js',
            'development/municipal_reader/site/reader.css',
            'development/municipal_reader/site/ask-layout.js',
            'development/municipal_website/site/map-focus.js',
            'development/municipal_website/site/govmap-focus.js',
            'development/municipal_website/site/govmap-focus.html']}
        candidate=self.root/'preview'
        candidate.mkdir()
        fixture=self.root/'questions.json'
        manifest=candidate/'release.json'
        def check(unified=False):
            manifest.write_bytes(g1.canonical(dict(files=files,unified_reader=unified)))
            return qa.reader_regression(self.root,self.root,candidate,dict(pin=qa.digest(manifest)))

        comparison='28 matched approved references\n'
        done='Full Reader regression passed '+' '.join(c*64 for c in 'abc')+'\n'
        def simulate(log,command,env):
            self.assertEqual(command,['node',checkout/'development/municipal_unified/check-regression.cjs','--full'])
            self.assertEqual(env['NODE_OPTIONS'],'')
            log.write_text(output)

        with patch.dict(qa.os.environ,MUNICIPAL_READER_QUESTIONS_FIXTURE=str(fixture)), \
             patch.object(qa.subprocess,'check_output',return_value='/modules'), \
             patch.object(qa,'launch',side_effect=simulate) as runner:
            with self.assertRaisesRegex(ValueError,'differs from candidate'):
                check(unified=True)
            for value in (None,False):
                if value is not None:
                    fixture.write_bytes(g1.canonical(dict(approved=value)))
                with self.assertRaisesRegex(ValueError,'approved Reader response'):
                    check()
            runner.assert_not_called()
            fixture.write_bytes(g1.canonical(dict(approved=True)))
            for output in (comparison,done,'',comparison+done+'aborted'):
                with self.assertRaisesRegex(ValueError,'Incomplete Reader'):
                    check()
            output=comparison+done
            self.assertFalse(check()['unified_reader'])
            for folder in ('municipal_unified','municipal_resident'):
                for path in (checkout/'development'/folder).iterdir():
                    if path.suffix in ('.css','.html','.js'):
                        files[str(path.relative_to(checkout))]=qa.digest(path)
            proof=check(unified=True)
            self.assertEqual(proof['preview_edition'],'c'*64)
            self.assertEqual(proof['questions_fixture_sha256'],qa.digest(fixture))
            self.assertEqual(proof['sha256'],qa.digest(self.root/'reader-regression.log'))
            files['development/municipal_unified/layers.js']='0'*64
            with self.assertRaisesRegex(ValueError,'layers.js'):
                check(unified=True)
            for name in ('reader.css', 'ask-layout.js'):
                with patch.dict(files, {'development/municipal_reader/site/'+name:'0'*64}), \
                     self.assertRaisesRegex(ValueError,name):
                    check()
            files['development/municipal_website/site/map-focus.js']='0'*64
            with self.assertRaisesRegex(ValueError,'map-focus.js'):
                check()

    def test_failed_reader_regression_stops_even_an_archived_pair(self):
        receipt=self.root/'build.json'
        qa.save(receipt,dict(candidate=self.items['candidate'],previous=self.items['rollback']))
        (self.root/'specialist-preview').mkdir()
        qa.save(self.root/'specialist-preview/config.json',dict(models=str(self.root)))
        (self.root/'reader-rollback-acceptance').mkdir()
        qa.save(self.root/'reader-rollback-acceptance/identity.json',qa.load(receipt))
        args=SimpleNamespace(**self.folders,workspace=self.root,identity=receipt,output=self.root/'run')
        with patch.object(qa,'locked',return_value='test'),patch.object(qa.g1,'model_inventory',return_value={}), \
             patch.object(qa,'launch'),patch.object(qa,'reader_regression',side_effect=ValueError('failed reader')), \
             patch.object(qa,'history') as history,patch.object(qa,'issue') as issue:
            with self.assertRaisesRegex(ValueError,'failed reader'):
                qa.qualify(args)
            history.assert_not_called()
            issue.assert_not_called()
        self.assertEqual(qa.load(args.output/'qualification.json')['decision'],'NO-GO')

    def check_new_pair(self,reuse=False,switch_fails=False):
        # Exercise orchestration with isolated doubles, never live identities.
        receipt=self.root/'build.json'
        qa.save(receipt,dict(candidate=self.items['candidate'],previous=self.items['rollback']))
        (self.root/'specialist-preview').mkdir()
        qa.save(self.root/'specialist-preview/config.json',dict(models=str(self.root)))
        (self.root/'reader-rollback-acceptance').mkdir()
        qa.save(self.root/'reader-rollback-acceptance/identity.json',
                dict(candidate=dict(self.items['candidate'],inventory='0'*64),previous=self.items['rollback']))
        args=SimpleNamespace(**self.folders,workspace=self.root,identity=receipt,output=self.root/'run')
        started=[]
        def simulated(log,command,env,*unused,**kwargs):
            started.append(log.name)
            if log.name.endswith('-packaged-tests.log'):
                role=log.name.split('-')[0]
                self.assertEqual(kwargs,dict(cwd=self.folders[role]/'site',timeout=60))
                self.assertEqual(command[2:5],['-m','unittest','discover'])
                self.assertNotIn('PYTHONPATH',env)
            log.write_text('PASS browser and HTTP simulated\n'*2)
        with patch.object(qa,'locked',return_value='test'),patch.object(qa,'private_environment'), \
             patch.object(qa,'reader_regression',return_value={}) as reader, \
             patch.object(qa.g1,'model_inventory',return_value={}),patch.object(qa,'launch',simulated), \
             patch.object(qa,'fresh') as fresh,patch.object(qa,'history') as history, \
             patch('browser_lab.unified_topics',return_value=False),patch.object(qa,'verified_rollback',return_value='f'*64 if reuse else None), \
             patch.object(qa,'switch') as rehearsal,patch.object(qa,'issue',side_effect=ValueError('No handoff')):
            if switch_fails:
                rehearsal.side_effect=ValueError('Missing rehearsal')
            with self.assertRaisesRegex(ValueError,'Missing rehearsal' if switch_fails else 'No handoff'):
                qa.qualify(args)
            history.assert_not_called()
            reader.assert_called_once_with(self.root,args.output,self.folders['candidate'],self.items['candidate'])
            rehearsal.assert_called_once()
            expected=[self.folders['candidate']] if reuse else list(self.folders.values())
            if switch_fails:
                expected=[]
            self.assertEqual([c.args[1] for c in fresh.call_args_list],expected)
            self.assertEqual(started[:2],['candidate-packaged-tests.log','rollback-packaged-tests.log'])
            self.assertEqual(qa.load(args.output/'qualification.json')['decision'],'NO-GO')
            self.assertFalse((args.output/'handoff').exists())

    def test_switch_version_is_locked_separately(self):
        names={'switches.py','transition.cjs','receipts.py'}
        self.assertEqual(set(qa.load(qa.HERE/'qa_inputs.json')['switch_v2']['paths']),
                         {'switch_v2/'+name for name in names})
        folder=self.root/'switch_v2'
        folder.mkdir()
        for name in names:
            (folder/name).write_bytes((qa.HERE/'switch_v2'/name).read_bytes())
        qa.locked(self.root,'switch_v2')
        for name in names:
            path=folder/name
            original=path.read_bytes()
            path.write_bytes(original+b' ')
            with self.subTest(file=name), self.assertRaisesRegex(ValueError,'Changed independent QA switch_v2'):
                qa.locked(self.root,'switch_v2')
            path.write_bytes(original)

    def test_disclosure_observer_is_pinned_separately(self):
        import browser_lab
        original = 'reader-rollback-acceptance/qa/keys.cjs'
        self.assertIn(original, qa.load(qa.HERE/'qa_inputs.json')['fixtures']['paths'])
        checked = browser_lab.disclosure_observer()
        self.assertEqual(checked.name, 'keys.cjs')
        with patch.object(browser_lab, '__file__', str(self.root/'browser_lab.py')):
            path = self.root/'disclosure_v2/keys.cjs'
            path.parent.mkdir()
            with self.assertRaises(FileNotFoundError):
                browser_lab.disclosure_observer()
            path.write_bytes(checked.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'Changed independent QA disclosure'):
                browser_lab.disclosure_observer()

    def test_navigation_witness_follows_the_packaged_interface(self):
        import browser_lab
        observers = qa.HERE/'journeys_v2'
        legacy = self.root/'legacy-witness.cjs'
        package = self.root/'navigation-package'
        package.mkdir()
        manifest = package/'release.json'
        manifest.write_text('{"unified_reader":true}')
        self.assertEqual(browser_lab.navigation_witness(package,observers,legacy),
                         observers/'witness.cjs')
        manifest.write_text('{"reader_only":true}')
        self.assertEqual(browser_lab.navigation_witness(package,observers,legacy),legacy)

    def test_journey_sources_are_frozen(self):
        import browser_lab
        sources = qa.load(qa.HERE/'qa_inputs.json')['fixtures']['paths']
        for old in ('reader-navigation/search-delivery.cjs','reader-step3-final/qa/nearby.cjs',
                    'reader-step3-final/qa/layers.cjs'):
            self.assertIn(old, sources)
        self.assertEqual(browser_lab.journey_observers(),qa.HERE/'journeys_v2')
        for name in browser_lab.JOURNEY_SHA256:
            with self.subTest(name=name), patch.dict(browser_lab.JOURNEY_SHA256,{name:'0'*64}):
                with self.assertRaisesRegex(ValueError,'Changed independent QA journey'):
                    browser_lab.journey_observers()

    def test_nearby_replay_and_diagnostics(self):
        item=self.items['candidate']
        proof=dict(public='cancelled',authenticated=200,background='street',provider='govmap',
                   selected=0,drawn=1)
        public=dict(kind='public',failure='cancelled',cancellation=0)
        diagnostic=dict(kind='connectivity probe',status=401)
        attempt=dict(attempt=1,errors=[],errorsDetail=[['CanceledError','canceled']],
                     injected=True,controls=9999,replaced=True,cache=0,unresolved=[],
                     requests=[public,diagnostic],proofs=[proof],streetBeforeReopen=1,street=2)
        def verify(*attempts):
            qa.nearby_evidence(dict(identity=item['pin'],edition=item['snapshot'],status='PASS',
                workflow=True,injected=True,attempts=attempts,unresolved=[]),item)
        verify(attempt)
        failed=dict(kind='native image',failure='cancelled',failureOrder=2,pathHash='a')
        later=dict(kind='native image',status=200,responseOrder=3,complete=12,pathHash='a')
        verify(dict(attempt,requests=[public,failed,later]))
        for invalid in (dict(responseOrder=1),dict(status=401),dict(pathHash='b'),
                        dict(kind='connectivity probe'),dict(complete=None)):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                verify(dict(attempt,requests=[public,failed,dict(later,**invalid)]))
        first=dict(attempt,proofs=[None])
        second=dict(attempt,attempt=2)
        verify(first,second)
        for change in (dict(controls=10001),dict(injected=False),dict(street=1),
                       dict(errorsDetail=[['TypeError','failed']]),dict(proofs=[None]),
                       dict(proofs=[dict(proof,authenticated=502)]),dict(requests=[]),
                       dict(requests=[dict(public,status=200)]),
                       dict(requests=[public,dict(kind='native image',status=401)]),
                       dict(requests=[public,dict(kind='provider account',status=502)])):
            with self.subTest(change=change),self.assertRaises(ValueError):
                verify(first,dict(second,**change))
        with self.assertRaises(ValueError):
            verify(attempt,second)
        with self.assertRaises(ValueError):
            verify(first,second,second)

    def test_discarded_success_requires_one_full_clean_replay(self):
        item=self.items['candidate']
        proof=dict(phase='area',completed=[200,200],background='street',geometry=True,layers=True,provider='govmap',activeSelection=True)
        common=dict(identity=item['pin'],edition=item['snapshot'],mode='normal',profile='desktop',mapSha='app',
                    pin=dict(center='x'),end=dict(center='x',provider='govmap',layers=['michrazim'],
                    status='rendered',sdk=True),selected='true',same=True,navigation=1,
                    events=[['www.govmap.gov.il','path',200,'other provider']])
        first=dict(common,exceptions=['CanceledError'],discarded=proof)
        row=dict(common,exceptions=[],rechecked=proof,first=first,publicFailures=0,proofs=[],**{'pass':True})
        qa.national_journey(row,item)
        for change in [dict(first={}),dict(rechecked=dict(proof,completed=[200,502])),dict(selected='false'),
                       dict(exceptions=['CanceledError']),dict(events=[['127.0.0.1','path',502,'Reader']]),
                       dict(first=dict(first,first=first)),dict(first=dict(first,profile='mobile')),
                       dict(first=dict(first,exceptions=['Error'])),dict(first=dict(first,identity='different')),
                       dict(first=dict(first,same=False)),dict(first=dict(first,events=[
                           ['www.govmap.gov.il','path','net::ERR_ABORTED','unresolved']]))]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                qa.national_journey(dict(row,**change),item)

    def test_provider_warning_requires_the_actual_map_and_all_interactions(self):
        item=self.items['candidate']
        warning=dict(host='www.govmap.gov.il',kind='authenticated',status=502,
                     provider='govmap',background=0,geometry=True,image=True,layers=True,
                     catalogue=[200,502],rejection=True)
        event=['www.govmap.gov.il','path',502,'authenticated']
        row=dict(identity=item['pin'],edition=item['snapshot'],mode='normal',
                 pin=dict(center='location'),end=dict(center='location',provider='govmap',layers=['michrazim']),
                 selected='true',same=True,proofs=[],publicFailures=0,exceptions=['catalogue HTTP 502'],
                 events=[event],blocked=[],warnings=[warning],**{'pass':True})
        qa.national_journey(row,item)
        for change in [dict(warnings=[]),dict(events=[]),dict(exceptions=['Unhandled Promise Rejection']),
                       dict(events=[event,['127.0.0.1','path',502,'other provider']]),
                       dict(events=[event,['www.govmap.gov.il','path','timeout','unresolved']]),
                       dict(events=[event,['www.govmap.gov.il','path',502,'other provider']]),
                       dict(end=dict(row['end'],layers=[])),dict(end=dict(row['end'],center='other')),
                       dict(same=False),dict(selected='false'),{'pass':False}]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                qa.national_journey(dict(row,**change),item)
        directory=['www.govmap.gov.il',hashlib.sha256(b'/api/layers-catalog/catalog').hexdigest(),
                   'cancelled','directory replacement']
        qa.national_journey(dict(row,events=[event,directory+[1,2]]),item)
        with self.assertRaises(ValueError):
            qa.national_journey(dict(row,events=[event,directory+[2,1]]),item)

        failure=[*directory[:2],502,'other provider']
        restored=[*directory[:3],'directory recovery',1,2,3]
        recovered=dict(row,events=[restored,failure],exceptions=[],warnings=[
            dict(warning,kind='other provider',rejection=False,catalogue=[200,200])])
        qa.national_journey(recovered,item)
        for events in ([restored], [restored,restored,failure], [restored[:-1]+[2],failure],
                       [restored,[failure[0],'other',502,'other provider']]):
            with self.assertRaises(ValueError):
                qa.national_journey(dict(recovered,events=events),item)

        hit=dict(kind='authenticated',status=502,complete=123,warning=warning)
        first=dict(attempt=1,injected=True,controls=2000,errors=[],errorsDetail=[['AxiosError','HTTP 502']],
                   replaced=True,unresolved=[],requests=[hit],proofs=[],streetBeforeReopen=4,street=8)
        nearby=dict(identity=item['pin'],edition=item['snapshot'],status='PASS',injected=True,
                    workflow=True,unresolved=[],attempts=[first])
        qa.nearby_evidence(nearby,item)
        twice=dict(first,requests=[hit,dict(hit,complete=234)],errorsDetail=first['errorsDetail']*2)
        qa.nearby_evidence(dict(nearby,attempts=[twice]),item)
        with self.assertRaises(ValueError):
            qa.nearby_evidence(dict(nearby,attempts=[dict(twice,errorsDetail=first['errorsDetail'])]),item)
        with self.assertRaises(ValueError):
            qa.nearby_evidence(dict(nearby,attempts=[dict(first,errorsDetail=twice['errorsDetail'])]),item)
        for change in [dict(workflow=False),dict(attempts=[dict(first,errorsDetail=[])]),
                       dict(attempts=[dict(first,requests=[dict(hit,kind='Reader')])]),
                       dict(attempts=[dict(first,requests=[dict(hit,complete=None)])]),
                       dict(attempts=[dict(first,requests=[hit,dict(kind='Reader',status=502)])]),
                       dict(attempts=[dict(first,street=4)])]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                qa.nearby_evidence(dict(nearby,**change),item)
        for kind in ('national layer','provider account','other provider'):
            qa.govmap_warning(dict(warning,kind=kind,rejection=False,catalogue=[200,200]))
        for change in [dict(kind='Reader'),dict(host='127.0.0.1'),dict(status=401),
                       dict(layers=False),dict(image=False),dict(geometry='false'),dict(provider='local'),
                       dict(catalogue=[502,502]),dict(catalogue=[200,200]),dict(rejection=False)]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                qa.govmap_warning(dict(warning,**change))

    def test_layer_catalogue_evidence(self):
        item=self.items['candidate']
        row=dict(identity=item['pin'],edition=item['snapshot'],end=dict(provider='govmap'),
                 pin=dict(center='camera'),proofs=[],exceptions=[],publicFailures=0)
        qa.layer_evidence(row,item)
        proof=dict(public='cancelled',authenticated=200,background='street',provider='govmap')
        warning=dict(row,proofs=[proof],exceptions=['CanceledError'],publicFailures=1)
        qa.layer_evidence(warning,item)
        for change in (dict(publicFailures=0),dict(exceptions=['TypeError']),dict(proofs=[]),
                       dict(proofs=[dict(proof,authenticated=502)]),dict(identity='wrong'),
                       dict(end=dict(provider='local')),dict(pin=dict(center=None))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                qa.layer_evidence(dict(warning,**change),item)

    def test_navigation_samples_are_complete_and_distinct(self):
        item=self.items['candidate']
        rows=[]
        for profile,engine in qa.PROFILES.items():
            targets=[dict(tab=tab,sel='#reader-home .rh-tabs button[data-tab="'+tab+'"]',
                          file=profile+'-tab-'+tab,text='label',scale=1,duplicate=False)
                     for tab in ['area','topics','projects']]
            rows.append(dict(id='G5.tabs',profile=profile,engine=engine,identity=item['pin'],
                             edition=item['snapshot'],attempt=1,status='PASS',network=[],
                             errors=[],targets=targets))
        rows[0]['targets'][0]['duplicate']=True
        with patch.object(qa,'lines',return_value=rows),patch.object(qa,'contrast',return_value=5) as measure:
            self.assertEqual(len(qa.navigation_contrast(self.root,item)),8)
            self.assertEqual(measure.call_count,9)
            rows[-1]['targets'].pop()
            with self.assertRaisesRegex(ValueError,'Missing navigation action'):
                qa.navigation_contrast(self.root,item)

    def test_follow_observer_changes_only_the_two_directory_clicks(self):
        from fresh_suite import account_journeys
        current=(qa.READER/'p0/journeys.cjs').read_bytes()
        old=b"locator('[data-tab=projects]')"
        new=b"locator('[data-tab=topics]')"
        self.assertEqual(current.count(new),2)
        original=current.replace(new,old)
        self.assertEqual(account_journeys(original,current),current)
        for locked,edited in ((original,current.replace(new,old,1)), (original,current+b' '),
                              (original+b' ',current+b' ')):
            with self.assertRaises(ValueError):
                account_journeys(locked,edited)

    def test_navigation_layout_and_directory_contrast(self):
        from browser_lab import unified_topics
        shell=self.root/'site/development/municipal_reader/site/progress-timeline/shell.js'
        shell.parent.mkdir(parents=True)
        for separate,link in ((True,False),(False,True),(True,True),(False,False)):
            shell.write_text('<button data-tab="topics">'+separate*'<button data-tab="projects">'+link*'rh-directory-link')
            if link==separate:
                with self.assertRaises(ValueError):
                    unified_topics(self.root)
            else:
                self.assertEqual(unified_topics(self.root),link)
        actions=['area','topics','finance','insights','officials','projects']
        rows=[]
        for profile,engine in qa.PROFILES.items():
            targets=[dict(tab=tab,sel='#reader-home .rh-tabs button[data-tab="'+tab+'"]',
                          file=profile+'-tab-'+tab,text='label',scale=1,duplicate=False) for tab in actions]
            targets[-1]['sel']='#reader-home #rh-content button.rh-directory-link'
            rows.append(dict(id='G5.tabs',profile=profile,engine=engine,identity=self.items['candidate']['pin'],
                             edition=self.items['candidate']['snapshot'],attempt=1,status='PASS',network=[],
                             errors=[],targets=targets,quiet=[dict(started=3,ended=3,idle=510,elapsed=525) for _ in range(2)]))
        with patch.object(qa,'lines',return_value=rows),patch.object(qa,'contrast',return_value=5):
            def read():
                return qa.navigation_contrast(self.root,self.items['candidate'],unified=True)
            self.assertEqual(len(read()),18)
            for defect in (dict(started=4),dict(idle=499),dict(elapsed=5501),dict(started=0,ended=0)):
                with patch.dict(rows[1]['quiet'][1],defect), self.assertRaisesRegex(ValueError,'quiet interval'):
                    read()
            rows[1]['targets'][-1]['sel']=rows[1]['targets'][1]['sel']
            with self.assertRaisesRegex(ValueError,'Invalid navigation sample'):
                read()
            rows[1]['targets'].pop()
            with self.assertRaisesRegex(ValueError,'Missing navigation action'):
                read()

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
