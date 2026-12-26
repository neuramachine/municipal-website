"""Offline contracts. No models or network calls."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import sqlite3

import content_export as export
import content_inventory as inv
import content_actions as actions
import knowledge_updates as updates
from inputs import CITY, digest, read
from municipal_research.stories import sources


class InventoryTests(TestCase):
    def test_hidden_source_is_inaccessible_in_historical_export_and_handles_go_stale(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            rows={}
            with closing(sqlite3.connect(root/'research.sqlite3')) as db,db:
                db.execute('create table items(kind,id,title,body,details)')
                for key in ('a','b'):
                    loc=dict(sha=key*64,pages=[1,2])
                    inv.add(rows,'source',key,'original_index',dict(locator=loc),inv.rights(evidence=True))
                    db.execute("insert into items values('source',?,'',?,'{}')",(key,key))
            export.write_index(root/export.DB,rows,{})
            with patch.object(export.ed.jobs,'text_holds',return_value={'a'*64:[2]}) as held, \
                 patch.object(export,'live_epoch',return_value='v'), \
                 patch.object(export.reader,'access_guard',return_value=lambda:True),export.ro(root/export.DB) as db:
                export.connect(db,root)
                self.assertEqual(db.execute('select key from entries').fetchall(),[('source:b',)])
                self.assertEqual(db.execute('select body from items').fetchall(),[('b',)])
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute('select body from retained.items')
                guard=export.guard_for(set(),{},dict(roots={},text_holds=held()))
                held.return_value={'a'*64:[2],'b'*64:[1]}
                with self.assertRaisesRegex(ValueError,'Source text access changed'):
                    guard()
            with export.ro(root/export.DB) as db:
                self.assertEqual(db.execute('select count(*) from entries').fetchone()[0],2)

    def test_dependency_closure_and_distinct_states(self):
        before = {'doc':('v1',[]),'txt':('old',['doc']),'panel':('same',['txt']),
                  'part':('body',['panel']),'other':('same',[]),'drop':('rev',[])}
        after = dict(before,doc=('v2',[]),txt=('replacement',['doc']),later=('new',[]))
        del after['drop']
        diff = export.compare(before,after,{'txt':'x'})
        self.assertEqual({k:v[0] for k,v in diff.items()},dict(doc='changed',txt='superseded',
            panel='unchanged',part='unchanged',other='unchanged',drop='withdrawn',later='new'))
        self.assertEqual({k for k,v in diff.items() if v[3]},{'txt','panel','part'})

    def test_rank_is_not_research_but_qualifications_are(self):
        def version(rank, caveat):
            return inv.entry('question','1','historical_unlinked',
                    dict(metadata=dict(menu=dict(rank=rank),limit=caveat)),inv.rights(attributed=True))[1]
        a = version(1,'proposed')
        self.assertEqual(a['revision'], version(2,'proposed')['revision'])
        self.assertNotEqual(a['revision'], version(1,'adopted')['revision'])
        self.assertTrue(a['uses']['attributed'])
        self.assertFalse(a['uses']['evidence'])

    def test_unrelated_change_keeps_panel_but_changed_source_and_withdrawal_hold_it(self):
        panel = dict(title='History',records=['x'],fields=[dict(heading='Past',text='First',
                     sources=[dict(sha='h',pages=[1])])])
        key = 'official:actor'
        t = dict(source_copies=dict(h='d'))
        rows = {'document:d':dict(revision='1',dependencies=[]),'decision:x':dict(revision='2',dependencies=[])}
        original = inv.panel_record(key,panel,t,rows)
        rows['decision:y'] = dict(revision='different',dependencies=[])
        self.assertEqual(original,inv.panel_record(key,panel,t,rows))
        changed = deepcopy(panel)
        changed['fields'][0]['sources'][0]['pages'] = [2]
        self.assertNotEqual(original,inv.panel_record(key,changed,t,rows))
        rows['decision:x']['revision']='changed'
        self.assertNotEqual(original,inv.panel_record(key,panel,t,rows))
        del rows['decision:x']
        self.assertIsNone(inv.panel_record(key,panel,t,rows))
        with patch.object(inv,'read',return_value=dict(city=CITY,cards={key:inv.panel_card(panel)})):
            a = dict(files={},panels={key:panel})
            b = dict(files={},panels={})
            pins,held=inv.panels(t,t,{}, {},a,b, {key:'old'})
            self.assertEqual(pins,{})
            self.assertIn(key,held)
            rows['decision:x']=dict(revision='2',dependencies=[])
            self.assertFalse(inv.panels(t,t,dict(rows),dict(rows),a,a,pins)[0])

    def test_reviewed_context_cannot_borrow_a_missing_passage(self):
        src = dict(sha='h',physical=1,access='a',grant='g',anchors={},passages=['heading and rows'],
                   context=[dict(passages=[0],population='all',unit='people')])
        state = dict(site={'source_copies':{'h':'doc'}},bank={'h':{}},model_access={'h':'a'},
                     permissions={'h':dict(source='g',uses=dict(inspect=True,index=True,include=True,research=True))},
                     superseded=[],retirements=[])
        def admit(label='supported', retired=()):
            verdict = dict(label=label,reason='checked')
            bundle = {digest(src):dict(source=src,initial=verdict,independent=verdict,adjudication=None,
                        result='confirmed',final=label,human=False)}
            rows = {}
            inv.independent_pages(rows,None,state,bundle,admitting=True,retired=retired)
            return rows
        with patch('offline_search.search.verify_page'):
            self.assertEqual(len(admit()),1)
            self.assertFalse(admit('unsupported'))
            self.assertFalse(admit(retired=[digest(src)]))
            original = digest({k:v for k,v in src.items() if k!='context'})
            self.assertFalse(admit(retired=[original]))
            src['context'][0]['passages'] = [1]
            with self.assertRaises(ValueError):
                admit()
            state['model_access'].clear()
            self.assertFalse(admit())

    def test_withdrawing_review_survives_new_annotations(self):
        src = dict(sha='a',physical=1,passages=['text'])
        annotated = dict(src,context=[dict(passages=[0],unit='people')])
        bundle = {digest(annotated):dict(source=annotated)}
        retired = inv.retired_reviews(bundle,[],[digest(annotated)])
        self.assertEqual(set(retired),{digest(annotated),digest(src)})
        self.assertEqual(inv.retired_reviews(bundle,[],[digest(src)]),[digest(src)])
        self.assertEqual(inv.retired_reviews({},retired,[]),retired)
        with self.assertRaisesRegex(ValueError,'Unknown withdrawal'):
            inv.retired_reviews(bundle,[],[digest(dict(src,physical=2))])

    def test_broken_export_leaves_previous_pair(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pointer = root/'current.json'
            before = dict(edition='old',export='prev',receipt='old-pin')
            sources.save(pointer,before)
            sources.save(root/'edition.json',{})
            sources.save(root/'release.json',{})
            ed=export.ed
            with patch.object(ed,'verify',return_value=(dict(edition='new',parent=ed.sha(root/'release.json')),{})), \
                    patch.object(ed,'current',return_value=before),patch.object(ed.jobs,'latest',return_value=(1,root)), \
                    patch.object(export,'prepare',side_effect=ValueError('invalid index')):
                with self.assertRaisesRegex(ValueError,'invalid index'):
                    ed.swap(root,root,'old')
            self.assertEqual(read(pointer),before)

    def test_read_only_join_cannot_fall_back_to_superseded_answers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with closing(sqlite3.connect(root/'research.sqlite3')) as base, base:
                base.execute("create table items(kind,id,title,body,details)")
                base.execute("insert into items values('question','old','','retired','{}')")
            rows = {}
            inv.add(rows,'part','k','historical_unlinked',dict(title='now',text='present',links=[],
                    metadata={}),inv.rights(attributed=True))
            export.write_index(root/export.DB,rows,{})
            with export.ro(root/export.DB) as db:
                export.connect(db,root)
                self.assertEqual(db.execute('select body from items').fetchall(),[('present',)])
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute('select body from retained.items')
                with self.assertRaises(sqlite3.DatabaseError):
                    db.execute('delete from entries')

    def test_closing_permissions_invalidates_prepared_handles(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'permissions'
            path.write_text('live')
            with patch.object(export,'live_epoch',return_value=('stable',)), \
                    patch.object(export.reader,'access_guard',return_value=lambda:True):
                guard = export.guard_for({path},{},dict(roots={}))
                handle = export.screens.PrivateReadings(CITY,object(),guard)
                self.assertIs(export.screens.published(handle,CITY),handle.index)
                path.write_text('withdrawn')
                with self.assertRaisesRegex(ValueError,'Stale'):
                    export.screens.published(handle,CITY)

    def test_same_id_replacement_and_old_sections_have_an_explicit_successor(self):
        state = dict(retirements=[dict(target='y',card='new')],superseded=['old'])
        prior = {'question:y':('a',[]),'part:y#3':('b',[]),'question:unrelated':('c',[])}
        current = {'question:y':('later',[]),'question:unrelated':('c',[])}
        replaced=export.supersessions(state,prior)
        self.assertEqual(replaced['question:y'],'card:new')
        self.assertEqual(replaced['part:y#3'],'question:y')
        changes=export.compare(prior,current,replaced)
        self.assertEqual(changes['question:y'][:3],['superseded','a','later'])
        self.assertEqual(changes['part:y#3'][:3],['superseded','b',None])
        self.assertEqual(changes['question:unrelated'][0],'unchanged')


class StudyHandoffTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.home=self.root/'simulation'
        self.home.mkdir(mode=0o700)
        self.pointer=dict(edition='current',export='active',receipt='registered')
        sources.save(self.home/'current.json',self.pointer)
        self.active=dict(edition='current',receipt='registered',review=None,withdrawn_reviews=[])
        self.job=self.review('21')
        for p in (patch.object(updates,'WORK',self.root),
                  patch.object(actions.jobs,'folder',return_value=self.home)):
            p.start()
            self.addCleanup(p.stop)

    def review(self,name,*,done=True,knowledge=1,mode='simulation',parent=None):
        job=(parent or self.home)/'jobs'/name
        (job/'review').mkdir(parents=True,mode=0o700)
        job.chmod(0o700)
        sources.save(job/'intake.json',dict(edition='current',mode=mode,knowledge=knowledge))
        if done:
            sources.save(job/'review/replay.json',dict(job=name))
        return job

    def test_collect_only_managed_reviews_and_do_not_infer_source_grants(self):
        incomplete=self.review('22',done=False)
        self.review('23',knowledge=0)
        outside=self.review('24',parent=self.root)
        self.review('25')
        requests=updates.study_requests(self.home,[])
        self.assertEqual([Path(r['path']).name for r in requests],['21','25'])
        self.assertFalse(any('index_only' in r for r in requests))
        self.assertEqual(requests,updates.study_requests(self.home,requests,job=self.job))
        self.assertEqual(requests,updates.study_requests(self.home,[],job=self.job))
        self.assertEqual(len(updates.study_requests(self.home,requests,job=outside)),3)
        with self.assertRaisesRegex(ValueError,'completed'):
            updates.study_requests(self.home,requests,job=incomplete)
        with self.assertRaisesRegex(ValueError,'simulation'):
            updates.study_requests(self.home,[],job=self.review('26',mode='live'))

    def test_explicit_inclusion_preserves_withdrawals_and_rejects_rebinding(self):
        (self.job/'case').mkdir(mode=0o700)
        snap=self.job/'case/snapshot.json'
        sources.save(snap,dict(objects={'a':dict(grant='first'),'b':dict(grant='second')}))
        with patch.object(sources,'check'):
            initial=updates.study_requests(self.home,[],job=self.job,index_only=['a'],exclude=['x'])
            more=updates.study_requests(self.home,initial,job=self.job,index_only=['b'],exclude=['y'])
            self.assertEqual(more[0]['index_only'],{'a':'first','b':'second'})
            self.assertEqual(more[0]['exclude'],['x','y'])
            self.assertEqual(more,updates.study_requests(self.home,more,job=self.job))
            for change in (dict(receipt='other'),dict(index_only={'a':'other'})):
                with self.assertRaisesRegex(ValueError,'Changed private study'):
                    updates.study_requests(self.home,[dict(initial[0],**change)],job=self.job)
            with self.assertRaisesRegex(ValueError,'Name the study'):
                updates.study_requests(self.home,more,index_only=['a'])

    def test_candidate_must_follow_the_same_active_pointer_and_review_policy(self):
        pin,=updates.study_requests(self.home,[],job=self.job,exclude=['retired'])
        active=dict(self.active,studies=[pin])
        proposed=dict(active,previous='active')
        with patch.object(export,'pinned') as pinned,patch.object(export,'stage') as stage:
            for change in (dict(previous='wrong'),dict(edition='other'),dict(receipt='mismatch'),
                           dict(withdrawn_reviews=['other']),dict(review={'new':True}),
                           dict(studies=[]),dict(studies=[dict(pin,exclude=[])])):
                pinned.side_effect=[(active,None),(dict(proposed,**change),None)]
                with self.assertRaisesRegex(ValueError,'Candidate'):
                    export.stage_updates(self.pointer,base='proposal')
            stage.assert_not_called()
            with self.assertRaisesRegex(ValueError,'Stale active'):
                export.stage_updates(dict(self.pointer,export='stale'))
            pinned.side_effect=[(active,None),(proposed,None)]
            export.stage_updates(self.pointer,job=self.job,base='proposal')
            stage.assert_called_once_with(self.pointer,studies=[pin])

    def test_process_hands_off_after_unlock_and_ignores_web_permissions(self):
        import fcntl
        import io
        from contextlib import redirect_stdout,redirect_stderr
        seen=[]
        def locked(home,root,info,state,pointer,**options):
            with (home/'write.lock').open('a') as f:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            print('offline replay')
            seen.extend(options['studies'])
            return 'fresh',lambda:None
        meta=dict(self.active,counts=dict(finding=2,finding_link=1),held_findings={'f':'held'})
        with patch.object(actions.jobs,'start',return_value=self.job) as start, \
             patch.object(export.ed,'current',return_value=dict(path=str(self.root))), \
             patch.object(export.ed,'verify',return_value=({},{})), \
             patch.object(export,'pinned',side_effect=[(self.active,None),(meta,None)]), \
             patch.object(export,'prepare',side_effect=locked), \
             redirect_stdout(io.StringIO()) as output,redirect_stderr(io.StringIO()):
            actions.act('simulation',dict(action='process',job='signed',index_only=['a'],base='untrusted'))
            start.assert_called_once_with(self.home,'signed')
        self.assertFalse(output.getvalue())
        self.assertEqual(seen,updates.study_requests(self.home,[]))
        self.assertEqual(read(self.job/'handoff.json'),dict(edition='current',previous='active',
                      candidate='fresh',findings=2,relations=1,held=1,publication=False))
        self.assertEqual(read(self.home/'current.json'),self.pointer)

    def test_export_failure_preserves_the_completed_review_and_never_dispatches_again(self):
        with patch.object(actions.jobs,'start',return_value=self.job) as start, \
             patch.object(export,'stage_updates',side_effect=ValueError('stale')) as stage:
            with self.assertRaisesRegex(ValueError,'Research completed.*without repeating research'):
                actions.act('simulation',dict(action='process',job='signed'))
            stage.assert_called_once_with(self.pointer,job=self.job)
            start.assert_called_once()
        self.assertEqual(read(self.job/'review/replay.json'),dict(job='21'))
        self.assertFalse((self.job/'failure.json').exists() or (self.job/'handoff.json').exists())
        self.assertEqual(read(self.home/'current.json'),self.pointer)

    def test_no_transfer_from_live_or_failed_job(self):
        with patch.object(actions.jobs,'start',return_value=self.job) as start, \
             patch.object(export.ed,'current',return_value={}),patch.object(actions,'handoff') as send:
            actions.act('live',dict(action='process',job='signed'))
            start.side_effect=ValueError('uncertain submission')
            with self.assertRaisesRegex(ValueError,'uncertain submission'):
                actions.act('simulation',dict(action='process',job='failed'))
            send.assert_not_called()
