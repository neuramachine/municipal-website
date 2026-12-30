"""Run worker cases inside story_evidence_auto.prepare. Synthetic PDF, no signing or inference."""
from copy import deepcopy
from pathlib import Path
from contextlib import closing, nullcontext
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
import shutil, sqlite3, sys

from municipal_research.stories import continuing, reading, reusable
from municipal_research import contracts
from inputs import digest, encode, read, sha
import resident_actions as owner
import resident_dispatch as dispatch
import resident_revision as revision
import research_evidence_auto as auto
import resident_intake as intake
import research_evidence as ev
import test_resident_revision as fixtures
from test_research_evidence_v3 import clause
from test_resident_dispatch import Fixture
import knowledge_updates


def script(c, *, copy=True, stop=False, conflict=False):
    c.unchanged=not copy
    c.brief['evidence_version']='private-v1'
    ask=c.ask
    def answer(role, prompt, body, schema, images=None):
        props=deepcopy(schema['properties'])
        extra={}
        a=dict(clause(),related=['b'],relation='The same illustrative specification')
        b=dict(clause(),key='b',related=[],statement='The document is illustrative.',gaps=[])
        d=dict(clause(),key='d',requires=['b'],related=[],relation='Scope supplied by b')
        p=dict(clause('requires_answer'),key='p',related=[])
        if props.pop('private_findings',None):
            extra['private_findings']=[dict(a,reason=role),b,d,p]
        if props.pop('private_checks',None):
            extra['private_checks']=[dict(compared=['A0','B0'],reason='review',pages=['P1'],
                                         findings=[] if conflict else [a])]
            if 'judgments' not in props:
                return contracts.parse(encode(dict(reason='review',**extra)),schema,legacy=False)
        if role=='original':
            self_read=sum(x[0]=='original' for x in c.turns)
            response=ask(role,prompt,body,schema,images)
            response['passages'][0].update(original='Illustrative municipal specification. No award.',
                 english='Illustrative municipal specification. No award.' if self_read else 'Illustrative specification. No award.')
            return response
        if role=='translation review':
            row=dict(body['readings']['B1'],compared=['A1','B1'],basis='Original includes municipal')
            return contracts.parse(encode(dict(passages=[row],unresolved=[],reason='checked')),schema,legacy=False)
        if role=='independent final copy check':
            if stop:
                raise InterruptedError()
            form=props['checks']['items']
            del form['properties']['links']
            form['required'].remove('links')
        result=ask(role,prompt,body,contracts.obj(**props),images)
        if 'clauses_to_check' in body:
            for r in result['checks']:
                r['links']=[dict(key=k,field='answer',span=next(iter(body['proposed'].values()))['answer'],
                        occurrence=1,parent='complete' if k=='p' else 'optional')
                        for k in ('a','p') if k in body['clauses_to_check']]
        return contracts.parse(encode(result|extra),schema,legacy=False)
    c.ask=answer


@skipUnless(getattr(continuing,'AUTOMATIC_EVIDENCE',False),'Use isolated automatic processor')
class Managed(TestCase):
    def setup_job(self,copy,**options):
        def mock(obj,attr,**kwargs):
            return self.enterContext(patch.object(obj,attr,**kwargs))
        more=hasattr(self,'fixture')
        if more:
            f=self.fixture
        else:
            f=self.fixture=fixtures.Revisions()
            f.setUp()
            self.addCleanup(f.doCleanups)
            self.scopes={}
            self.files={}
        home=self.home=f.home
        case_path=ev.state.private_folder(home/('second' if more else 'source'))
        c=self.worker=Fixture(case_path)
        h=c.h
        f.site['source_copies'][h]='doc-'+h[:20]
        rows=f.observed['archive']['rows']
        rows[h]=row=deepcopy(next(iter(rows.values()))) if more else rows.pop(f.h)
        owner_file=dict(path=str(c.root/(h+'.pdf')))
        self.files[h]=owner_file
        row['owner']=digest(owner_file)
        row['reader']=True
        grant=dict(read(c.root/'permissions.json')[h],owner=row['owner'])
        c.inv.docs['file']['grant']=digest(grant)
        intake.put(c.root,'permissions.json',{h:grant},replace=True)
        snap=dict(objects={h:c.inv.docs['file']})
        intake.put(c.root,'snapshot.json',snap)
        archive=f.observed['archive']
        archive['version']=digest([archive['parent'],archive['rows']])
        if more:
            self.key,base=intake.current(home)
        else:
            self.key=intake.save(home,'editions',f.base)
            intake.put(home,'current.json',dict(edition=self.key))
        key=self.key
        self.enterContext(patch.dict(owner.control.resident,{'resident-test':(home,0)}))
        mock(intake,'observe',return_value=(f.observed,4,f.reader))
        mock(intake.updates,'publisher_hint',return_value='test')
        mock(dispatch.story_inbox,'baseline',return_value=(f.parent,f.site,{}))
        mock(revision.preview,'eligible_originals',return_value=[h])
        self.case=case=intake.scan(home)['case']
        job=self.job=dispatch.folder(home,case)
        mock(dispatch,'selected_profile',return_value='test')
        mock(dispatch.jobs,'check_account')
        mock(dispatch.story_approval,'policy',return_value='test')
        mock(dispatch.jobs,'progress',return_value=dict(state='review'))
        mock(dispatch,'eligible',return_value=[dict(sha=h,kind='first_seen',required=[],hold='')])
        mock(dispatch.qualification,'load_catalogue',return_value={})
        mock(knowledge_updates,'reference_candidates',return_value={})
        mock(dispatch.jobs,'screen_originals',return_value=({},{}))
        mock(dispatch.collection_bridge,'study_sources',return_value=nullcontext((case_path,{})))
        mock(dispatch,'bank',return_value=dict(registration='test',bank=str(case_path)))
        def synthetic(path,setup,report,old,now,context,groups,edition,*,resident,**kwargs):
            self.assertEqual(resident['evidence_version'],'private-v1')
            self.assertEqual(resident['case'],case)
            self.assertEqual(groups,[[h]])
            job.mkdir(mode=0o700)
            c.brief=resident
            shutil.copytree(c.root,job/'case')
            c.root=job/'case'
            if more:
                prior=home/'source'
                intake.put(case_path,'permissions.json',read(prior/'permissions.json')|{h:grant},replace=True)
                intake.put(case_path,'snapshot.json',dict(objects=read(prior/'snapshot.json')['objects']|snap['objects']),replace=True)
            req=dict(mode='simulation',edition=edition,resident_case=case,parent=report['parent'],
                     observations={h:row},references={})
            intake.put(job,'intake.json',req)
            c.desk.update(intake=digest(req),parent=f.parent,prior_edition=key,resident_updates=resident,
                          subjects=resident['projects'])
            c.scope["edition"]=f.parent
            script(c,copy=copy,**options)
            receipt=c.run()
            c.scope.update(snapshot=digest(snap),synthetic=True)
            self.scopes[str(c.root/'research.sqlite3')]=(c.job,c.scope,'review')
            dbpath=c.root/'research.sqlite3'
            with closing(sqlite3.connect(dbpath)) as db:
                db.executescript('create table turns(state); create table findings(job,field,data,revision);')
                db.executemany('insert into findings values (?,?,?,?)',
                    [(c.job,k,encode(v),digest(v)) for k,v in c.history.items()])
                db.executemany('insert into turns values (?)',[('returned',)]*c.seq)
                db.commit()
            dbpath.chmod(0o600)
            self.receipt=dict(receipt,ledger=sha(dbpath),fields={k:digest(v) for k,v in c.history.items()},
                 threads=receipt['assignments'],sources=1,originals_checked=True)
            intake.put(ev.state.private_folder(job/'review'),'replay.json',self.receipt)
            return job
        self.sent=mock(dispatch.jobs,'prepare_job',side_effect=synthetic)
        mock(ev.story_review,'job_info',side_effect=lambda db:self.scopes[db.execute('pragma database_list').fetchone()[2]])
        self.audit=mock(ev.story_worker_copy,'audit_closed',side_effect=lambda _:deepcopy(self.receipt))
        self.action=lambda:owner.act('resident-test',dict(action='process',case=case,edition=key),True)
        self.root=home/'evidence'
        self.head=self.root/'evidence-head.json'
        self.history=SimpleNamespace(guard=lambda:None,rows={'website':'unchanged'},
                export=SimpleNamespace(manifest=dict(parent=f.parent)))
        self.level=2
        def grants(history,locations,observations,allowed):
            return ({k:dict(admitted_pages=[('doc-'+k[:20],1)] if self.level==2 else [],
                            reviewed_pages=[('doc-'+k[:20],1)] if self.level else []) for k in allowed},{})
        self.enterContext(patch.dict(sys.modules,{'continuing_evidence':SimpleNamespace(page_grants=grants)}))
        for module in (ev,auto):
            mock(module,'WORK',new=home)
        mock(ev.jobs,'latest',return_value=(4,f.reader))
        mock(ev.jobs,'text_holds',return_value=set())
        mock(ev.jobs,'folder',return_value=home)
        intake.put(home,'setup.json',{})
        mock(ev,'live_epoch',return_value=0)
        mock(ev.sources,'check')
        mock(ev.sources,'available',return_value=self.files)
        return c

    def view(self,**kw):
        return auto.View(self.root,read(self.head)['pin'],self.history,**kw)

    def test_private_only(self):
        c=self.setup_job(False)
        self.assertEqual(self.action()['views']['after']['questions'],0)
        self.assertIn('delivery1.read.1.checked',c.history)
        self.assertEqual(c.history['delivery1.read.1.checked']['decision']['reason'],'checked')
        v=self.view()
        self.assertEqual(len(v.inventory()),5)
        self.assertFalse(any(k.startswith('research-answer:') for k in v.inventory()))
        self.assertEqual(v.historical(),self.history.rows)
        for key,size in [('a',2),('d',3)]:
            root='assertion:'+digest([self.case,1,key])
            records=v.bundle(root)['records']
            self.assertEqual(len(records),size)
            b='assertion:'+digest([self.case,1,'b'])
            self.assertEqual(records[root]['payload']['related' if key=='a' else 'requires'],[b])
            self.assertEqual(key=='d',b in records)
            p=records[root]['payload']['direct'][0]
            self.assertEqual(records[p]['payload']['pages'][0]['sha'],c.h)
            self.assertEqual(records[p]['payload']['pages'][0]['physical'],1)
            self.assertNotIn('original',records[p]['payload'])
            self.assertEqual(records[root]['payload']['gaps'][0]['examined'],[p])

    def test_with_copy_and_restart(self):
        self.setup_job(True)
        write=intake.put
        def fail(root,name,*a,**kw):
            if name==self.head.name:
                raise InterruptedError()
            return write(root,name,*a,**kw)
        with patch.object(intake,'put',side_effect=fail),self.assertRaises(InterruptedError):
            self.action()
        self.assertFalse(self.head.exists())
        self.assertEqual(self.action()['views']['after']['questions'],1)
        v=self.view()
        self.assertEqual(len(v.inventory()),7)
        key='assertion:'+digest([self.case,1,'p'])
        self.assertTrue(any(k.startswith('research-answer:') for k in v.bundle(key)['records']))
        self.action()
        self.assertEqual(self.sent.call_count,1)
        self.assertTrue(all(x[0]=='unchanged' for x in self.view().delta(v.inventory()).values()))
        revision.change(self.home,self.case,self.key)
        with self.assertRaises(ValueError):
            v.inventory()
        self.assertEqual(self.view().inventory(),auto.ev.export.revisions(self.view()._rows))
        target=intake.current(self.home)[0]
        revision.change(self.home,self.case,target,rollback=True)
        with self.assertRaises(ValueError):
            self.view()

    def test_visible_sets_and_withdrawal(self):
        c=self.setup_job(False)
        self.action()
        v=self.view()
        full=v.inventory()
        self.level=1
        self.assertFalse(self.view().inventory())
        self.assertEqual(self.view(lookup=True).inventory(),full)
        self.level=0
        self.assertFalse(self.view(lookup=True).inventory())
        self.level=2
        row=self.fixture.observed['archive']['rows'][c.h]
        with patch.dict(row,classification={'different':True}):
            self.assertFalse(self.view().inventory())
        with patch.dict(row,reader=False):
            self.assertFalse(self.view().inventory())
        with patch.dict(self.fixture.observed['denied'],{c.h:'withdrawn'}):
            self.assertFalse(self.view(lookup=True).inventory())
        with patch.object(ev.jobs,'text_holds',return_value={c.h}):
            self.assertFalse(self.view().inventory())
            with self.assertRaises(ValueError):
                v.inventory()
        bank=self.home/'source'
        original=read(bank/'permissions.json')
        intake.put(bank,'permissions.json',{c.h:dict(original[c.h],withdrawn=True)},replace=True)
        with self.assertRaises(ValueError):
            v.bundle(next(iter(full)))
        self.assertFalse(self.view(lookup=True).inventory())
        intake.put(bank,'permissions.json',original,replace=True)
        old=self.view()
        (bank/(c.h+'.pdf')).write_bytes(b'changed')
        with self.assertRaises(ValueError):
            old.inventory()
        with self.assertRaisesRegex(ValueError,'owner file'):
            self.view()

    def test_disagreement_isolated(self):
        self.setup_job(True,conflict=True)
        self.action()
        v=self.view()
        self.assertNotIn('assertion:'+digest([self.case,1,'a']),v.inventory())
        self.assertIn('assertion:'+digest([self.case,1,'b']),v.inventory())
        self.assertTrue(any(k.startswith('research-answer:') for k in v.inventory()))

    def test_incomplete_or_interrupted_review(self):
        self.setup_job(True,stop=True)
        with self.assertRaises(InterruptedError):
            self.action()
        self.assertFalse(self.head.exists())
        self.assertNotIn('delivery1.assertions',self.worker.history)
        self.assertFalse(self.audit.called)

    def test_closed_audit_failure(self):
        self.setup_job(False)
        self.audit.side_effect=ValueError('Incomplete signed study')
        with self.assertRaisesRegex(ValueError,'Incomplete signed study'):
            self.action()
        self.assertFalse(self.head.exists())

    def test_changed_ledger(self):
        self.setup_job(False)
        self.action()
        v=self.view()
        with closing(sqlite3.connect(self.job/'case/research.sqlite3')) as db:
            db.execute("update turns set state='interrupted'")
            db.commit()
        with self.assertRaises(ValueError):
            v.inventory()
        with self.assertRaises(ValueError):
            self.view()

    def test_anchor_replacement_and_strict_closure(self):
        self.setup_job(True)
        self.action()
        v=self.view()
        b=auto._study(self.home,self.case)
        levels={digest(p):2 for g in b['groups'] for t in g['checked'].values() for p in t['pages']}
        g=b['groups'][0]
        answer,=g['answers'].values()
        def project():
            live=auto.active([b],{answer['question_id']:('new wording','new revision')},{self.case:[]})
            return auto.project(live,levels)[0]
        keys={k:'assertion:'+digest([self.case,1,k]) for k in 'abdp'}
        rows=project()
        self.assertTrue(set(keys[x] for x in 'abd')<=rows.keys())
        self.assertFalse(rows[keys['a']]['payload']['anchors'])
        self.assertNotIn(keys['p'],rows)
        self.assertEqual(ev.export.compare(v.inventory(),ev.export.revisions(rows),set())[keys['p']][0],'withdrawn')
        g['assertions']['b']['review']=''
        now=project()
        self.assertNotIn(keys['b'],now)
        self.assertNotIn(keys['d'],now)
        self.assertNotIn('related',now[keys['a']]['payload'])
        del g['assertions']['b']
        self.assertNotIn(keys['d'],project())
        g['assertions']['a']['finding']['gaps'][0]['state']='restricted'
        self.assertNotIn(keys['a'],project())

    def test_prior_and_new_studies(self):
        c=self.setup_job(False)
        self.action()
        v=self.view()
        earlier=auto._study(self.home,self.case)
        newer=deepcopy(earlier)
        newer['binding'].update(case='later',key='new')
        g=newer['groups'][0]
        x,=g['checked'].values()
        x.update(english='Different interpretation',review='new reviewed source')
        def projected(source):
            x['pages'][0]['sha']=source
            active=auto.active([earlier,newer],{},{self.case:[c.h],'later':[source]})
            levels={digest(p):2 for s in active for gr in s['groups'] for r in gr['checked'].values() for p in r['pages']}
            return auto.project(active,levels)[0]
        expanded=projected(digest('another file'))
        prior=v.inventory()
        self.assertEqual(len(expanded),2*len(prior))
        self.assertTrue(all(expanded[key]['revision']==prior[key][0] for key in prior))
        revised=projected(c.h)
        changes=ev.export.compare(prior,ev.export.revisions(revised),set())
        self.assertTrue(all(changes[k][0]=='withdrawn' for k in prior))
        self.assertEqual(len(revised),len(prior))
        newer['unassigned']=[c.h]
        self.assertFalse(projected(c.h))

    def test_ambiguous_reference_cannot_cross_originals(self):
        record=dict(original='unit',english='literal unit',limits='meaning unresolved',compared=['A1','B1'],
                    pages=['one'],basis='inspected')
        inputs={'A1':dict(pages=['one']),'B1':dict(pages=['two'])}
        refs={'one':dict(sha='x'),'two':dict(sha='y')}
        rows,holds=reading.accepted(dict(passages=[record]),inputs,refs,None,'r')
        self.assertFalse(rows)
        self.assertTrue(holds)
        inputs['B1']['pages']=['one']
        rows,holds=reading.accepted(dict(passages=[record]),inputs,refs,None,'r')
        self.assertFalse(holds)
        self.assertEqual(next(iter(rows.values()))['limits'],'meaning unresolved')

    def test_source_agent_can_choose_cache_or_fresh_review(self):
        c=self.setup_job(False)
        self.action()
        c.brief['reuse']=deepcopy(c.history['delivery1.passages']['checked'])
        original=c.ask
        for fresh in (False,True):
            c.seq=0
            c.turns=[]
            def ask(role,prompt,body,schema,images=None):
                if role!='choose original pages':
                    return original(role,prompt,body,schema,images)
                self.assertEqual(body['prior_excerpt_page_counts'],{c.handle:1})
                self.assertIn('reread',schema['properties'])
                c.seq+=1
                return dict(open=[dict(doc=c.handle,pages=[1])],searches=[],reason='review coverage',
                            reread=[c.handle] if fresh else [])
            c.ask=ask
            r=continuing.execute(c,c.desk)
            self.assertEqual(r['deliveries'][0]['reused'],int(not fresh))
            self.assertEqual(sum(role=='original' for role,_,_ in c.turns),2 if fresh else 0)

    def test_two_completed_batches_then_one_source_withdrawn(self):
        first=self.setup_job(False)
        self.action()
        before=self.view().inventory()
        old=read(self.head)['pin']
        revision.change(self.home,self.case,self.key)
        self.setup_job(True)
        self.action()
        with self.assertRaisesRegex(ValueError,'Superseded'):
            auto.View(self.root,old,self.history)
        view=self.view()
        delta=view.delta(before)
        self.assertEqual(len(view.inventory()),12)
        self.assertEqual({k for k,v in delta.items() if v[0]=='unchanged'},set(before))
        self.fixture.observed['denied'][first.h]='withdrawn'
        retained=self.view()
        self.assertEqual(len(retained.inventory()),7)
        changes=retained.delta(view.inventory())
        self.assertEqual({k for k,v in changes.items() if v[0]=='withdrawn'},set(before))
        self.assertFalse(any(v[3] for k,v in changes.items() if k not in before))

    def test_changed_reader_revalidates_original_without_carrying_old_copy(self):
        self.setup_job(True)
        self.action()
        old=self.view().inventory()
        revision.change(self.home,self.case,self.key)
        f=self.fixture
        f.reader=self.home/'next-reader'
        shutil.copytree(self.home/'reader',f.reader)
        f.parent=sha(intake.put(f.reader,'release.json',dict(city=4100,version=2),replace=True))
        f.observed['archive']['parent']=f.parent
        self.setup_job(False)
        self.action()
        live=self.view()
        ids=lambda k:'assertion:'+digest([read(self.home/'current.json')['case'],1,k])
        self.assertTrue(all(ids(x) in live.inventory() for x in 'abd'))
        self.assertNotIn(ids('p'),live.inventory())
        self.assertEqual(live.delta(old)[ids('p')][0],'withdrawn')
        self.history.export.manifest['parent']='unknown'
        with self.assertRaises(ValueError):
            self.view()

    def test_loss_of_unrelated_answer_support_detaches_only_optional_anchor(self):
        self.setup_job(True)
        self.action()
        b=auto._study(self.home,self.case)
        group=b['groups'][0]
        p,=group['checked'].values()
        private=deepcopy(p)
        private['pages'][0]['sha']=digest('held')
        group['checked']['held']=private
        answer,=group['answers'].values()
        answer['passages'].append('held')
        levels={digest(p['pages'][0]):2}
        rows,_=auto.project([b],levels)
        key='assertion:'+digest([self.case,1,'a'])
        self.assertEqual(rows[key]['payload']['anchors'],[])
        self.assertNotIn('assertion:'+digest([self.case,1,'p']),rows)
        self.assertNotIn('research-answer:'+answer['question_id'],rows)
        self.assertNotIn(digest('held'),encode(rows))
