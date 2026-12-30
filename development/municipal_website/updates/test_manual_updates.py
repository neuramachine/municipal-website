"""No real operator account, research, activation or model calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import resident_actions as actions
import resident_dispatch as dispatch
import resident_intake as intake
import resident_delivery as delivery
import story_inbox


class Manual(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.report=dict(edition='e',case='b'*64,selected=[],documents={})
        self.enterContext(patch.object(intake,'scan',return_value=self.report))
        self.select_batch=dispatch.selection
        self.enterContext(patch.object(dispatch,'selection'))
        self.original_process=dispatch.process
        self.process=self.enterContext(patch.object(dispatch,'process'))
        self.enterContext(patch.object(actions.preview,'prepare',return_value={}))
        self.stage=self.enterContext(patch.object(delivery,'stage',return_value={'properties':3}))
        self.propose=self.enterContext(patch.object(actions.revision,'propose'))

    def test_active_reader_rechecks_approval_and_index(self):
        import json
        (self.home/'open.json').write_text(json.dumps({'before':{'edition':'e','view':'original'}}))
        (self.home/'current.json').write_text(json.dumps({'edition':'e','knowledge':'old'}))
        with patch.object(actions.state,'pointer',return_value='e'), patch.object(intake,'load',return_value={}), patch.object(actions.preview,'open_pair') as load:
            with self.assertRaisesRegex(ValueError,'Edition changed'):
                actions.reader_data(self.home,'current','query','obsolete')
            with patch.object(intake,'load',return_value={'research':[{}]}), patch.object(delivery,'verify',return_value='new'):
                with self.assertRaisesRegex(ValueError,'knowledge approval'):
                    actions.reader_data(self.home,'current','','')
            load.assert_not_called()

    def test_interrupted_processing_keeps_approved_view(self):
        self.report['selected']=['a']
        self.process.side_effect=ValueError('interrupted')
        with self.assertRaisesRegex(ValueError,'interrupted'):
            actions.update(self.home)
        actions.preview.prepare.assert_called_once_with(self.home,self.report['case'],'e')
        self.stage.assert_not_called()

    def test_unknown_submission_isolates_only_started_deliveries(self):
        import json,sqlite3
        groups=[['a'*64,'b'*64],['c'*64]]
        request=dict(deliveries=groups,observations={h:{} for group in groups for h in group},
                     references={'d'*64:{}})
        desk=dict(deliveries=groups,intake=intake.digest(request))
        plan=dict(job='job',scope=dict(deliveries=groups,desk=intake.digest(desk)))
        folder=self.home/'jobs'/'1'
        for name,data in [('intake.json',request),('case/desk.json',desk),('operator/plan.json',plan)]:
            path=folder/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(data))
            path.chmod(0o600)
        dbpath=folder/'case/research.sqlite3'
        db=sqlite3.connect(dbpath)
        self.addCleanup(db.close)
        dbpath.chmod(0o600)
        db.executescript("""CREATE TABLE jobs(id,state); INSERT INTO jobs VALUES('job','submission_unknown');
                            CREATE TABLE turns(job,seq,packet);""")
        def log(seq,group):
            row=dict(packet=dict(role='choose original pages',incoming={'d'+h[:7]:{} for h in group}))
            db.execute("INSERT INTO turns VALUES('job',?,?)",(seq,json.dumps(row)))
            db.commit()
        log(1,groups[0])
        self.assertEqual(intake.interrupted_sources(self.home),groups[0]+['d'*64])
        log(2,groups[1])
        self.assertEqual(intake.interrupted_sources(self.home),groups[0]+groups[1]+['d'*64])
        db.execute('delete from turns where seq=1')
        db.commit()
        self.assertEqual(intake.interrupted_sources(self.home),groups[0]+groups[1]+['d'*64])
        request['observations']={}
        (folder/'intake.json').write_text(json.dumps(request))
        with self.assertRaisesRegex(ValueError,'inconsistent source'):
            intake.interrupted_sources(self.home)

    def test_small_local_batch_preserves_queue_and_excludes_holds(self):
        report=dict(self.report,documents={h:{} for h in 'abcde'},paused=['a'])
        base=dict(mode='local',archive=dict(rows={}))
        seen=dict(archive=dict(rows={h:dict(classification={}) for h in report['documents']}))
        rows=[dict(sha=h,hold='',required=[]) for h in 'edcba']
        with patch.object(intake,'context',return_value=(base,seen,{})), patch.object(dispatch,'bank'), patch.object(dispatch,'eligible',return_value=rows):
            self.select_batch(self.home,report)
            self.assertEqual(report['selected'],['b','c'])
            self.assertEqual(report['waiting'],2)
            self.assertTrue(report['items'][0]['hold'])

    def test_guest_and_test_cannot_dispatch(self):
        for mode,owner in [('resident',False),('resident-test',True)]:
            with self.assertRaises(ValueError):
                actions.act(mode,dict(action='update'),owner)
        self.process.assert_not_called()

    def test_empty_or_withdrawn_no_job(self):
        for docs in ({},{'a':{'kind':'reader_withdrawn'}}):
            self.report['documents']=docs
            self.assertIn('message',actions.update(self.home))
        self.process.assert_not_called()
        self.stage.assert_not_called()

    def test_eligible_and_interrupted_delivery(self):
        self.report['selected']=['a']
        actions.update(self.home)
        item=self.home/'proposals'/(self.report['case']+'.json')
        item.parent.mkdir()
        item.touch()
        actions.update(self.home)
        self.process.assert_called_once()
        self.propose.assert_called_once()
        self.assertEqual(self.stage.call_count,2)

    def test_scan_discards_inventory_from_a_moving_ledger(self):
        import story_changes as changes
        with patch.object(changes,'read_attempts',return_value=range(2)), \
             patch.object(changes,'live_epoch',side_effect=[1,2,2,2,3,4,4,5]), \
             patch.object(changes,'_inventory',side_effect=[{'stale':1},{},{},{}]):
            self.assertEqual(changes.inventory({}),{})
            with self.assertRaisesRegex(ValueError,'database changed'):
                changes.inventory({})

    def test_pending_without_any_results_cannot_advance(self):
        item=dict(changed=[],pending=['source'])
        self.assertIn('incomplete',actions.revision.approval_hold(item,0))
        for proposal,count in [(item,1),(dict(item,changed=['answer']),0),(dict(item,pending=[]),0)]:
            self.assertFalse(actions.revision.approval_hold(proposal,count))

    def test_reading_changed_with_identical_file(self):
        old=story_inbox.observation('p',{'h':dict(owner='o',file=[0])},{'h'},{})
        row=dict(old['rows']['h'])
        intake.reading_changes({'h':row},{'h':'old'},{'h':'new'})
        rows={'h':row}
        new=dict(parent='p',rows=rows,version=intake.digest(['p',rows]))
        self.assertEqual(story_inbox.changes(old,new)['h']['kind'],'record_changed')
        self.assertFalse(story_inbox.changes(new,new))
        self.assertEqual(dispatch.reusable_sources(dict(documents={'h':dict(fields=['reading'])}),
                         dict(denied={'blocked':1}),{'h','unchanged','blocked'}),{'unchanged'})

    def test_renewal_is_eligible_only_with_current_receipt(self):
        before=dict(owner='o',file=[1],classification={},reader=True)
        row=dict(before,owner='new',classification={'role':'new'})
        grant=dict(city=4100,owner='o',file=[1],uses=dict(model=True,research=True,
                   inspect=True,publication=False))
        base=dict(archive=dict(rows={'h':before}),bindings={'h':dict(file=[1],owner='o')})
        report=dict(documents={'h':dict(kind='reclassified',permitted=True,required=[])},
                    parent='parent',scan=11)
        seen=dict(archive=dict(rows={'h':row}),denied={'h':'Source file or owner grant has changed'})
        self.enterContext(patch.object(dispatch.permit,'private',side_effect=lambda p:p))
        self.enterContext(patch.object(dispatch,'read',side_effect=lambda p:
             {'h':grant} if p.name=='permissions.json' else {}))
        self.enterContext(patch.object(dispatch.qualification,'load_catalogue',return_value={}))
        receipt=self.enterContext(patch.object(dispatch.collection_bridge,'receipts',return_value={}))
        def attempt():
            list(dispatch.eligible(base,seen,report,dict(bank=str(self.home))))
        attempt()
        receipt.assert_called_once()
        self.assertFalse(report['fresh'])
        grant['withdrawn']=True
        attempt()
        grant.pop('withdrawn')
        row['file']=[2]
        attempt()
        receipt.assert_called_once()

    def test_only_included_catalogue_edits_preserve_old_reading(self):
        from resident_rag import remains_current
        old=dict(owner='o',file=[0],reader=True,classification={})
        new=dict(old,classification={'role':'updated'})
        self.assertFalse(remains_current(old,old,new))
        self.assertTrue(remains_current(old,new,new))
        for change in (dict(file=[1]),dict(owner='new'),dict(reader=False),dict(reading='new')):
            now=new|change
            self.assertFalse(remains_current(old,now,now))

    def test_live_rag_rechecks_grants_after_collection_commits(self):
        from unittest.mock import Mock
        import resident_rag as rag
        release=(1,self.home)
        original={'fact':{'source':'approved'}}
        project=Mock(return_value=original)
        def verify():
            return rag._revalidate([],0,release,project,original)
        with patch.object(dispatch.jobs,'latest',return_value=release) as latest, \
             patch.object(rag,'live_epoch',side_effect=[0,1,2,2,2,3,3,4]):
            self.assertEqual(verify(),0)
            project.assert_not_called()
            self.assertEqual(verify(),2)
            self.assertEqual(project.call_count,2)
            project.return_value={}
            with self.assertRaisesRegex(ValueError,'access or evidence'):
                verify()
            latest.return_value=(2,self.home)
            with self.assertRaisesRegex(ValueError,'scan changed'):
                verify()

    def test_rollback_cannot_restart_research(self):
        self.report['selected']=['h']
        intake.put(self.home,'current.json',dict(case=self.report['case'],rollback=True))
        result=actions.update(self.home)
        self.assertIn('rolled back',result['message'])
        self.process.assert_not_called()

    def test_replacement_and_withdrawal_never_reuse_identity(self):
        common=dict(file=[2],owner='o')
        first=story_inbox.observation('p',{'old':common,'same':common},{'old','same'},{})
        later=story_inbox.observation('p',{'new':common,'same':common},{'new'},{})
        change=story_inbox.changes(first,later)
        self.assertEqual({h:r['kind'] for h,r in change.items()},
                         dict(old='withdrawn',same='reader_withdrawn',new='first_seen'))
        self.assertEqual(set(intake.denied_sources(dict(bindings={'old':common,'same':common}),later)),
                         {'old','same'})

    def test_parent_knowledge_receipt_cannot_be_replaced(self):
        from inputs import digest
        target='f'*64
        base='e'*64
        rows={target:dict(research=[dict(case='c')],prior=base),base:dict(research=[])}
        self.enterContext(patch.object(intake,'load',side_effect=lambda h,kind,key:rows[key]))
        self.enterContext(patch.object(delivery,'receipt',return_value=({'approved':1},{})))
        directory=self.home/'deliveries'
        directory.mkdir(mode=0o700)
        with self.assertRaises((OSError,ValueError)):
            delivery.verify(self.home,target)
        intake.put(directory,target+'.json',{'approved':1})
        self.assertEqual(delivery.verify(self.home,target),digest([digest({'approved':1})]))
        intake.put(directory,target+'.json',{'approved':2},replace=True)
        with self.assertRaises(ValueError):
            delivery.verify(self.home,target)

    def test_renewed_source_appears_only_with_an_updated_binding(self):
        seen=dict(denied={'h':'Source file or owner grant has changed','gone':'Source withdrawn'},
                  archive={'rows':{'h':dict(file=[0],reader=True,owner='new')}},geography='geo')
        base=dict(bindings={'h':dict(file=[0],owner='old')},geography='geo',data={},
                  research=[{'documents':['h','gone']}])
        with patch.object(intake,'retained',side_effect=lambda data,denied,geo:denied):
            self.assertIn('h',actions.revision.visible_data(base,seen,updated=True))
            base['bindings']['h']['owner']='new'
            self.assertIn('h',actions.revision.visible_data(base,seen))
            self.assertEqual(set(actions.revision.visible_data(base,seen,updated=True)),{'gone'})

    def test_closed_replay_runs_on_host_once(self):
        with patch.object(dispatch,'_execute') as launch, patch.object(dispatch,'reviewed') as verify:
            case=self.report['case']
            dispatch.folder(self.home,case).mkdir(parents=True)
            self.assertIs(self.original_process(self.home,case),verify.return_value)
            launch.assert_called_once()
            verify.assert_called_once_with(self.home,case)

    def test_large_finding_review_preserves_rows_and_gates(self):
        # Use the exact private processor without importing it into the live application.
        import subprocess,sys
        import story_evidence_atomic as worker
        tree=self.home/'processor'
        worker.prepare(tree)
        script="""
import sys
sys.path[:0]=sys.argv[1:]
from municipal_research.stories import reusable as r,reading
packet=dict(images={'I1':'one','I2':'two','I3':'three'},omissions=[['u'],[]],
    pages=[dict(doc='a',image='I1'),dict(doc='a',image='I2'),dict(doc='b',image='I3')],
    readings={'A1':dict(pages=['I1','I2']),'B1':dict(pages=['I2']),
              'A2':dict(pages=['I3']),'B2':dict(pages=['I3'])})
parts=reading.review_packets(packet,lambda p:len(p['images'])<=2)
assert [list(p['images']) for p in parts]==[['I1','I2'],['I3']]
assert all(p['omissions']==packet['omissions'] for p in parts)
assert {k:v for p in parts for k,v in p['readings'].items()}==packet['readings']
packet['readings']['A1']['pages'].append('I3')
assert reading.review_packets(packet,lambda p:False)==[packet]
from municipal_research.contracts import parse,encode
from base64 import b64decode
png=b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
class Case:
    limits={'characters':80000,'turns':9,'tokens':100000}
    tokens=0
    seq=7
    def ask(self,role,rules,packet,schema,media):
        assert {k:dict(zip(packet['columns'],v)) for k,v in packet['rows'].items()}==other
        assert media=={'P1':png}
        result=dict(reason='The cited page supports one interpretation.',
                    checks=[dict(compared=['A1','B1'],keep=['B1'],reason='source',pages=['P1'])])
        return parse(encode(result),schema,legacy=False)
    def keep(self,tag,reply):
        assert tag=='delivery1.private_resolution'
row=dict(key='k',direct=['E1'],qualification=[],context=[],contrary=[],requires=['rule'],related=[])
other={'A1':row,'B1':dict(row,qualification=['E1'])}
case=Case()
args=(case,'delivery1',other,{'E1':{'pages':['P1']}},{'P1':{}},{'P1':png},set())
checks=r.resolve_overflow(*args)
entries=r.settle([],other,checks,args[3])
assert len(entries)==1 and entries[0][0]['requires']==['B:rule']
assert entries[0][0]['qualification']==['E1']
assert r.settle([],other,checks*2,args[3])==[]
assert r.settle([],other,checks,{'E1':{'pages':['P1','P2']}})==[]
case.seq=8
assert r.resolve_overflow(*args)==[]
case.seq=7
case.limits['characters']=12
assert r.resolve_overflow(*args)==[]
"""
        subprocess.run([sys.executable,'-IB','-c',script,str(tree/worker.PROGRAM),str(tree),
                        str(worker.BASE/'decision_pipeline'),str(worker.BASE.parents[1])],check=True)
