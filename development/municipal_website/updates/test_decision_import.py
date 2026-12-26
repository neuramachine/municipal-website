"""Read-only Desk contract checks and disposable Website Updates failure tests."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import json
import sqlite3

import decision_import as di
import decision_edition as builder
from inputs import WORK, FILES, read, ro, sha, digest
import workflow
from verify_decisions import EXPORT as FILE, REF, FIXTURES, same_example

PARENT=WORK/'candidates/31-bdbddb098e97'


class DecisionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=dict(path=str(PARENT),manifest=sha(PARENT/'release.json'))
        cls.history=di.History(cls.base)
        cls.data=read(FILE)
        cls.ref=REF

    def setUp(self):
        self.tmp=Path(self.enterContext(TemporaryDirectory()))
        self.row=self.data['decisions'][0]
        self.key=self.row['register_id']

    def test_current_receipt_and_synthetic_isolation(self):
        data=di.validate_export(self.ref)
        di.contract(data,self.ref)
        same_example(data)
        self.assertTrue(data['synthetic'])
        with self.assertRaisesRegex(ValueError,'Synthetic'):
            di.Register().load(self.ref)
        self.assertTrue(all(data['permissions'][p] is False for p in di.DENIED))

    def test_current_investigations(self):
        import desk_fixtures as desk
        for name,count in [('current',2),('table',52)]:
            ref=desk.reference(desk.fixtures()[name])
            data=di.validate_export(ref)
            di.contract(data,ref)
            self.assertEqual((data['verification']['evidence_review'],len(data['decisions'])),(3,count))
            with self.assertRaisesRegex(ValueError,'Synthetic'):
                di.Register().load(ref)

    def test_superseded_synthetic_dependencies(self):
        old=WORK.parent/'decision-5c3-qualification'
        for path in ['ordinary/work','recovery/successor']:
            file,=(old/path/'exports').glob('*.json')
            with self.assertRaisesRegex(ValueError,'Desk validation'):
                di.validate_export(dict(self.ref,file=str(file)))

    def test_wrong_format_or_issuer(self):
        for values in (dict(format='unknown'),dict(municipality=dict(code=9999)),dict(private=False)):
            with self.assertRaises(ValueError):
                di.contract(dict(self.data,**values),self.ref)

    def test_wrong_source(self):
        with self.assertRaises(ValueError):
            di.contract(self.data,dict(self.ref,sha='1'*64))

    def test_missing_workspace(self):
        with self.assertRaises((ValueError,OSError)):
            di.validate_export(dict(self.ref,file=str(self.tmp/'missing/exports'/FILE.name)))

    def test_corrupted_or_replaced_after_validation(self):
        raw=FILE.read_bytes()
        for damaged in ([raw+b'x',raw+b'x'],[raw,raw+b'x']):
            with patch.object(Path,'read_bytes',side_effect=damaged),self.assertRaisesRegex(ValueError,'changed'):
                di.validate_export(self.ref)

    def test_stale_contract_and_revoked_authorization(self):
        for reason in ('stale processing contract','revoked processing authorization','bad admission seal'):
            failure=SimpleNamespace(returncode=1,stderr=reason)
            with patch.object(di.subprocess,'run',return_value=failure),self.assertRaisesRegex(ValueError,'Desk validation'):
                di.validate_export(self.ref)

    def test_failed_audit_or_missing_review(self):
        v=self.data['verification']
        for changed in (dict(checks=[]),dict(version='0'),dict(audit={}),dict(blocking_issues=['open']),
                        dict(checks=[dict(x,independent=x['initial']) for x in v['checks']])):
            with self.assertRaises(ValueError):
                di.contract(dict(self.data,verification=dict(v,**changed)),self.ref)

    def test_missing_physical_page_or_revision(self):
        for changed in (dict(revision=''),dict(proof=[dict(page=3,english_quote='unknown')])):
            with self.assertRaises(ValueError):
                di.contract(dict(self.data,decisions=[dict(self.row,**changed),self.data['decisions'][1]]),self.ref)

    def test_publisher_replacement_and_historical_coverage(self):
        records=self.history.records
        with ro(FILES[0]) as db:
            known={x for x, in db.execute('select sha256 from documents where municipality=?',(di.NAME,))}
        originals={v['original'] for v in records.values()}
        self.assertEqual((len(records),len(originals),len(originals&known),sum(
            v['original'] not in known for v in records.values())),(331,120,65,160))
        r=records['intake-kz-industrial-714-existing']
        self.assertEqual(r['doc'],'doc-a856c3d2acab8fd6855e')
        self.assertTrue(r['original'].startswith('5ae66519694d'))
        data=deepcopy(self.data)
        data['source']['sha256']=r['original']
        m=self.history.match(data,self.row)
        self.assertIn('intake-kz-industrial-714-existing',m['matches'])
        self.assertIn('Derivative',m['hold'])

    def test_limited_citation_and_additional_urls(self):
        key='intake-kz-scholarship-awards-2024'
        r=self.history.records[key]
        self.assertEqual((r['scope'],r['doc']),([1],'doc-574e8000610649e0cf2e'))
        self.assertTrue(r['original'].startswith('60f7f646cfba'))
        data=deepcopy(self.data)
        data['source']['sha256']=r['original']
        data['source']['publisher']['urls'].append('https://another.invalid/alias')
        m=self.history.match(data,self.row)
        self.assertIn(key,m['matches'])
        self.assertEqual((m['citation']['doc'],m['citation']['pages']),(r['doc'],[1]))
        m=self.history.match(data,dict(self.row,proof=[dict(page=2)]))
        self.assertIsNone(m['citation'])
        self.assertIn('Outside',m['hold'])

    def test_competing_version_and_ambiguous_correction(self):
        data=deepcopy(self.data)
        data['source']['sha256']=self.history.records['intake-kz-gamla-gates']['original']
        for kind in ('corrects','supersedes','withdraws','supports'):
            m=self.history.match(data,dict(self.row,relationships=[dict(relation=kind)]))
            self.assertIn('predecessor',m['hold'])
        data['source']['publisher']['urls']+=self.history.publishers['doc-574e8000610649e0cf2e']['urls']
        self.assertTrue(self.history.match(data,self.row)['competing'])

    def test_multiple_actions_same_page(self):
        a,b=self.data['decisions']
        self.assertEqual(a['proof'][0]['page'],b['proof'][0]['page'])
        self.assertEqual([q['page'] for q in a['proof']],[1])
        self.assertEqual([q['page'] for q in b['proof']],[1,2])
        condition,=b['facts']
        self.assertEqual((condition['kind'],condition['proof'],condition['value']),('condition',1,'subject to funding'))
        self.assertIn(condition['value'],b['proof'][1]['english_quote'])
        self.assertNotEqual(a['evidence_locator'],b['evidence_locator'])
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            di.contract(dict(self.data,decisions=[a,dict(b,evidence_locator=a['evidence_locator'])]),self.ref)

    def test_website_authorization_and_permission_scope(self):
        packet=dict(identity={'register':self.key},copy={'issue':'test'})
        grant=dict(id=self.key,action='approve',binding=digest(packet),checked=True,rights=di.RIGHTS)
        include=dict(id=self.key,action='include',binding=digest(packet))
        log=[dict(action='prepare',id=self.key,packet=packet)]
        with self.assertRaisesRegex(ValueError,'No active'):
            di.authorization(log+[include],self.key)
        with self.assertRaisesRegex(ValueError,'Invalid'):
            di.authorization(log+[dict(grant,rights=di.RIGHTS+['body search'])],self.key)
        log+=[grant,include]
        self.assertIsNotNone(di.authorization(log,self.key)[2])
        withdrawn=log+[dict(id=self.key,action='withdraw')]
        self.assertIsNone(di.authorization(withdrawn,self.key)[2])
        self.assertIsNotNone(di.authorization(withdrawn+[include],self.key)[2])
        with self.assertRaisesRegex(ValueError,'No active'):
            di.authorization(log+[dict(id=self.key,action='revoke'),include],self.key)

    def test_unapproved_evidence(self):
        with patch.object(di,'events',return_value=[dict(ref=self.ref,transfer=FILE.stem)]),patch.object(
                di.Register,'load',return_value=self.data),self.assertRaisesRegex(ValueError,'Unapproved'):
            di.Register().evidence(self.key,2)

    def test_placement_review_and_qualification(self):
        issue='katzrin/tenders-committee'
        row=dict(identity={'register':self.key},item=self.data['decisions'][1],
                 match=dict(matches={},exact=[],hold=''))
        copy=dict(title='דוגמה',summary='אישור בכפוף למימון',conditions=['בכפוף למימון'],qualifications=[],
                  uncertainty=[],authority='ועדה',role='ועדה',outcome='אישור',date_role='ישיבה',
                  source_title='דוגמה',issue=issue,issue_revision=di.placement(self.history,issue),
                  new_issue=None,relationship=None,identity_resolution='distinct')
        def prepare(c,**changes):
            review=dict(author='a',independent='b',method='synthetic_ai',source_checked=True,result='confirmed',
                        evidence_sha256='a'*64,binding=digest([row['identity'],c]))
            packet=dict(identity=row['identity'],copy=c,review=dict(review,**changes))
            return di.validate_copy(row,packet,self.history,True)
        self.assertIsNone(prepare(copy))
        for bad in (dict(conditions=[]),dict(summary='אישור'),dict(issue_revision='1'*64),dict(relationship='possible')):
            with self.assertRaises(ValueError):
                prepare(dict(copy,**bad))
        for bad in (dict(independent='a'),dict(result='pending'),dict(source_checked=False)):
            with self.assertRaises(ValueError):
                prepare(copy,**bad)
        row['match'].update(matches={'existing':{}},exact=['existing'])
        with self.assertRaises(ValueError):
            prepare(copy)
        self.assertEqual(prepare(dict(copy,identity_resolution='existing')),'existing')

    def test_no_duplicate_resident(self):
        with self.assertRaisesRegex(ValueError,'Duplicate resident'):
            builder.project(self.history,self.history.root,[dict(resident='intake-kz-gamla-gates',active={})])

    def test_concurrent_selection(self):
        with patch.object(workflow,'WORK',self.tmp),workflow.exclusive():
            with self.assertRaises(BlockingIOError),workflow.exclusive():
                self.fail('Concurrent writer')

    def test_interruption_keeps_verified_parent(self):
        folder=self.tmp/'failed'
        with patch.object(builder.subprocess,'run',side_effect=InterruptedError),self.assertRaises(InterruptedError):
            builder.build(self.history,[],folder,None,lambda:None)
        self.assertFalse(folder.exists())
        self.assertFalse(list(self.tmp.iterdir()))
        self.assertEqual(sha(PARENT/'release.json'),self.base['manifest'])

    def test_matching_bytes_required_on_restart(self):
        for resource in ('research.sqlite3','content.json','timeline.json'):
            folder=self.tmp/resource
            (folder/'site/resident').mkdir(parents=True)
            damaged=deepcopy(self.history.manifest)
            damaged['files']={'resident/'+resource:damaged['files']['resident/'+resource]}
            (folder/'release.json').write_text(di.encode(damaged))
            (folder/'site/resident'/resource).write_bytes(b'corrupt')
            with self.assertRaises((ValueError,RuntimeError)):
                builder.edition.compare.inspect(folder)

    def test_archive_permission_and_grant_are_independent(self):
        for override in (dict(archive='restricted'),dict(authorization_digest='0'*64),
                         *({key:True} for key in di.DENIED)):
            with self.assertRaisesRegex(ValueError,'permission scope'):
                di.contract(dict(self.data,permissions=dict(self.data['permissions'],**override)),self.ref)

    def test_approval_bound_to_exact_editorial_revision(self):
        p=dict(identity={'register':self.key},copy={'title':'first'})
        second=dict(p,copy={'title':'correction'})
        log=[dict(action='prepare',id=self.key,packet=p),
             dict(action='approve',id=self.key,checked=True,rights=di.RIGHTS,binding=digest(p)),
             dict(action='include',id=self.key,binding=digest(p)),
             dict(action='prepare',id=self.key,packet=second)]
        packet,grants,active,_=di.authorization(log,self.key)
        self.assertEqual(packet,second)
        self.assertEqual(active[0],p)
        self.assertNotIn(digest(second),grants)
        with self.assertRaisesRegex(ValueError,'No active'):
            di.authorization(log+[dict(action='include',id=self.key,binding=digest(second))],self.key)

    def test_source_unavailable_revokes_approval_on_recovery(self):
        p=dict(identity={'register':self.key},copy={'title':'first'})
        with patch.object(workflow,'WORK',self.tmp),patch.object(di,'WORK',self.tmp):
            with closing(workflow.database()) as db,db:
                for e in [dict(action='inspect',ref=self.ref,transfer=FILE.stem),
                          dict(action='prepare',id=self.key,packet=p),
                          dict(action='approve',id=self.key,checked=True,rights=di.RIGHTS,binding=digest(p)),
                          dict(action='include',id=self.key,binding=digest(p))]:
                    di.append(db,e)
            reg=di.Register()
            with patch.object(reg,'source_current',side_effect=FileNotFoundError):
                result=reg.update(dict(candidate=self.base))
            self.assertIn('decision_problem',result)
            self.assertEqual(result['candidate'],self.base)
            with ro(self.tmp/'updates.sqlite3') as recovered:
                self.assertEqual(di.authorization(di.events(recovered),self.key)[1:],({},None,'revoke'))

    def test_same_control_cannot_be_submitted_after_selection_changes(self):
        row=dict(id=self.key,actions=['include'],token='updated',editorial='current')
        with self.assertRaisesRegex(ValueError,'Stale'):
            di.Register().action([row],dict(id=self.key,action='include',token='old'))

    def test_recovery_requires_live_proof_and_preserves_every_other_hold(self):
        # The same bytes parsed directly must never function as a history receipt.
        root=FIXTURES/'recovery'
        file,=(root/'successor/exports').glob('*.json')
        ref=dict(self.ref,file=str(file))
        with self.assertRaisesRegex(ValueError,'Synthetic'):
            di.Register().load(ref)
        recovered=di.validate_export(ref)
        di.contract(recovered,ref)
        same_example(recovered)
        self.assertEqual(recovered.recovery['binding'],recovered['prior_processing']['binding'])
        h=di.History(self.base)
        h.publishers[ref['doc']]=dict(sha256=ref['sha'],mime='application/pdf',urls=['https://example.invalid/committee.pdf'])
        h.citations[ref['doc']]=ref['sha']
        plain=read(file)
        plain['recovery']=recovered.recovery
        self.assertIn('reconciliation',h.match(plain,self.row)['hold'])
        self.assertFalse(h.match(recovered,self.row)['hold'])
        for kind in ('corrects','withdraws','supersedes','supports'):
            self.assertTrue(h.match(recovered,dict(self.row,relationships=[dict(relation=kind)]))['hold'])
        conflict=deepcopy(recovered)
        conflict['source']['review']['other_editions']=['competing']
        self.assertTrue(h.match(conflict,self.row)['hold'])
        h.records['prior']=dict(h.records['intake-kz-gamla-gates'],doc=ref['doc'],
                                original=ref['sha'],action=self.row['evidence_locator'])
        self.assertEqual(h.match(recovered,self.row)['exact'],['prior'])

    def test_unauthorized_predecessor_change_blocks_existing_packet(self):
        root=FIXTURES/'recovery'
        file,=(root/'successor/exports').glob('*.json')
        ref=dict(self.ref,file=str(file))
        data=di.validate_export(ref)
        first=dict(ref=ref,action='inspect',revision=data['processing_revision'],transfer=file.stem,
                   recovery=dict(data.recovery,proof='0'*64))
        reg=di.Register()
        with patch.object(reg,'load',return_value=data):
            with self.assertRaisesRegex(ValueError,'Predecessor'):
                reg.rows([first],self.history)
            with self.assertRaisesRegex(ValueError,'Predecessor'):
                reg.source_current([first])
