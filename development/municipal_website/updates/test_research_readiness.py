"""Synthetic-only checks for the transition from a historical website to reviewed editions."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import verify_readiness as app
from verify_readiness import ledger,ed,transit,evidence,read,encode,digest,row,QUESTION,PAYMENT
from municipal_research import qualification,review,worker,permit,contracts
from municipal_research.evaluator import reference

class Ready(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=TemporaryDirectory()
        cls.folder=Path(cls.temp.name).resolve()
        cls.full=cls.folder/'full'
        cls.pending=cls.folder/'pending'
        def capture(root,rev,mode,edits):
            if mode=='C':
                shutil.copytree(root,cls.pending)
                cls.edits=edits
                cls.revision=rev
        cls.results=app.run(cls.full,capture)
        cls.a,cls.b,cls.c=[read(Path(x['report'])) for x in cls.results.values()]
        cls.sites=[read(Path(x['website'])) for x in cls.results.values()]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.root=self.folder/self._testMethodName

    def test_originals_across_groups_and_replay(self):
        with ledger.db(self.full) as db:
            tasks=[json.loads(x[0])['packet'] for x in db.execute(
                'select packet from turns where job=? order by seq',(self.a['job'],))]
            self.assertTrue(all(x['replay_turns']==0 for x in self.results.values()))
            self.assertEqual(sum(x['task']=='bridge' for x in tasks),1)
            self.assertEqual([len(x['pages']) for x in tasks if x['task']=='extract'],[2,2,1,1])
            for p in tasks:
                if p['task']=='connect':
                    self.assertEqual(len(p['pages']),3)
                    self.assertEqual(len({x['document'] for x in p['pages'].values()}),2)
                if p['role']=='blind':
                    self.assertFalse({'previous','findings','affected','verified','disputes'} & p.keys())
        held=[x for x in self.a['holds'] if x['phase']=='connect']
        self.assertEqual(held[0]['result'],'unable_to_judge')
        self.assertTrue(any(x['kind']=='relation' and len(x['evidence'])==4 for x in self.a['objects'].values()))
        self.assertTrue(any((x['initial'] or {}).get('key')=='registration' and
            x['independent']['key']=='booking-rule' and x['adjudication']['action']=='equivalent'
            for x in self.a['judgments'].values()))

    def test_stable_existing_rows_and_index(self):
        a,b,c=self.sites
        parent=read(self.full/'website.json')
        self.assertIn('Prior',parent['history'][0]['review'])
        self.assertNotEqual(row(parent['timeline'],PAYMENT)['body'],row(a,PAYMENT)['body'])
        self.assertEqual(row(a,PAYMENT),row(b,PAYMENT))
        self.assertIn('31.12.2024',row(a,QUESTION)['answer'])
        self.assertIn('31.03.2025',row(b,QUESTION)['answer'])
        self.assertEqual(c,b)
        self.assertLess(ed.targets.source_set(row(a,QUESTION)),ed.targets.source_set(row(b,QUESTION)))
        self.assertEqual([r['id'] for r in a['menu_questions']],[r['id'] for r in c['menu_questions']])
        money=[]
        for mode in 'ABC':
            info=self.results[mode]
            hits=read(Path(info['packet']))['hits']
            self.assertTrue(any(h['item']['kind']=='relation' and h['item']['key']=='cost' for h in hits))
            dates=[h['item']['date'] for h in hits if h['item']['kind']=='event']
            self.assertEqual(dates,['2024-12-31' if mode=='A' else '2025-03-31'])
            hit,=[h for h in hits if h['item']['kind']=='money']
            m=hit['item']['money'][0]
            self.assertEqual((m['amount'],m['scale'],m['currency'],m['column']),('12500.0','1000','ILS',4))
            money.append(hit)
            with ed.knowledge.ro(Path(info['knowledge'])) as db:
                linked=json.loads(db.execute("select details from items where kind='question' and id=?",(QUESTION,)).fetchone()[0])
                self.assertEqual(len(linked['links']),1 if mode=='A' else 2)
                self.assertTrue(linked['route_only'])
        self.assertEqual(money,[money[0]]*3)
        self.assertEqual(self.c['manifest']['settings']['changed_inputs'],[])
        self.assertIn(['question',QUESTION],self.b['manifest']['settings']['unchanged_inputs'])

    def test_reviewed_withdraw_and_rollback(self):
        shutil.copytree(self.pending,self.root)
        edits=deepcopy(self.edits)
        old=self.results['B']['edition']
        answer=next(v for v in edits.values() if v['id']==QUESTION)
        deadline=next(k for k,v in self.c['objects'].items() if v['kind']=='event')
        answer.update(action='withdraw',retire_claims=[deadline],reason='Simulated withdrawal of timetable claim')
        # The dated notice shares the retired claim. Both destinations must be reviewed.
        notice=next(k for k,v in self.c['objects'].items() if v['kind']=='event_copy' and v['key']=='notice')
        ident=next(i for i,k in self.b['manifest']['settings']['projected'].items() if k==notice)
        edits[notice]=dict(action='withdraw',id=ident,before=digest(row(self.sites[1],ident)),
                         revision=self.c['objects'][notice]['revision'],reason='Same retired deadline')
        base=digest(read(self.root/'website.json'))
        ed.propose(self.root,self.revision,base,edits)
        key=app.demo.project(self.root,self.revision)
        site=read(self.root/key/'timeline.json')
        self.assertFalse(any(q['id']==QUESTION for name in ('questions','menu_questions') for q in site[name]))
        self.assertFalse(ed.lookup(self.root,'active','047/23',kind='event')['hits'])
        with ed.knowledge.ro(self.root/key/'knowledge.sqlite3') as db:
            self.assertEqual(db.execute('select count(*) from vector_inputs where id=?',(QUESTION,)).fetchone()[0],0)
        ed.rollback(self.root,old)
        self.assertTrue(ed.lookup(self.root,'active','047/23',kind='event')['hits'])
        self.assertTrue(row(read(self.root/old/'timeline.json'),QUESTION))

    def test_stale_or_ambiguous_parent_cannot_replace_pair(self):
        shutil.copytree(self.pending,self.root)
        base=digest(read(self.root/'website.json'))
        edits=deepcopy(self.edits)
        first=next(iter(edits))
        edits[first]['before']='wrong'
        with self.assertRaises(ValueError):
            ed.propose(self.root,self.revision,base,edits)
        edits=deepcopy(self.edits)
        edits[first]['action']='hold'
        ed.propose(self.root,self.revision,base,edits)
        with self.assertRaisesRegex(ValueError,'Hold'):
            app.demo.project(self.root,self.revision)
        self.assertEqual(ed.lookup(self.root,'active','047/23')['edition'],self.results['B']['edition'])

    def test_neutral_catalogue_and_one_arrival(self):
        snap,new=transit.seed(self.root,app.demo.FOLDER)
        h=new['sha']
        second=self.root/(h+'.pdf')
        content=second.read_bytes()
        second.unlink()
        allgrants=read(self.root/'permissions.json')
        grants=self.root/'permissions.json'
        grants.write_text(encode({k:v for k,v in allgrants.items() if k!=h}))
        rows=[dict(city=4100,sha=k,family=k,publisher='municipality',publisher_date='2024-12-01',
                   original=True,paid=False,snippet=transit.META,rank='answer') for k in allgrants]
        a=qualification.inventory(self.root,rows,snap['horizon'],exclude=[h],synthetic=True)
        self.assertNotIn(h,encode(a))
        self.assertNotIn(transit.META,encode(a))
        second.write_bytes(content)
        grants.write_text(encode(allgrants))
        with patch.object(qualification,'Inventory',wraps=evidence.Inventory) as build:
            b=qualification.inventory(self.root,rows,snap['horizon'],previous=a,synthetic=True)
            self.assertEqual(list(build.call_args.args[1]['objects']),[h])
        bank=evidence.Inventory(self.root,b)
        self.assertEqual(len(bank.docs),3)
        self.assertFalse(bank.search('search',transit.META)['matches'])
        with self.assertRaises(ValueError):
            qualification.inventory(self.root,rows,snap['horizon'],previous=b,synthetic=True)
        (self.root/(b['catalogue']+'.locators')).write_text('{}')
        with self.assertRaises(ValueError):
            evidence.Inventory(self.root,b)

    def test_safe_reconciliation_and_unverifiable_bundle(self):
        money=next(r for r in self.a['objects'].values() if r['kind']=='money')
        second=deepcopy(money)
        second['key']='other-key'
        second['value']='Transfers'
        self.assertEqual(set(review.reconcile({'a':money},{'b':second})),{'a'})
        second['money'][0]['period']='2000'
        self.assertNotIn('a',review.reconcile({'a':money},{'a':second}))
        self.assertFalse(review.reconcile({'a':money},{}))
        snap,_=transit.seed(self.root,app.demo.FOLDER)
        ledger.initialize(self.root)
        ledger.observe(self.root,snap)
        job=ledger.plan(self.root,transit.OBJECTIVE,limits=dict(images=2,group_pages=2))
        rev=app.coordinator.run(self.root,job,simulation=transit.Provider(app.demo.FOLDER))
        with ledger.db(self.root) as db:
            item=ledger.seal(db,rev)
            self.assertTrue(any(x['phase']=='bridge' and 'image limit' in x['reason'] for x in item['holds']))
            self.assertFalse(any(x['kind']=='relation' for x in item['objects'].values()))


    def test_real_profile_sandbox_with_inert_programs(self):
        self.root.mkdir()
        src=self.root/'page'
        src.write_text('permitted simulation')
        hidden=self.folder/'evaluator-marker'
        hidden.write_text(transit.META)
        def probe(exe,*args):
            return subprocess.run(['/usr/bin/sandbox-exec','-p',worker.sandbox(exe,self.root,39998),exe,*args],
                                  cwd=self.root,capture_output=True,timeout=5)
        self.assertEqual(probe('/bin/cat',src).stdout,src.read_bytes())
        for result in [probe('/bin/cat',hidden),probe('/usr/bin/nc','-w','1','-vz','127.0.0.1','32260')]:
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b'Operation not permitted',result.stderr)
            self.assertNotIn(transit.META.encode(),result.stdout)

    def test_offline_grant_preflight_and_receipts(self):
        # Pure validation with non-runnable placeholders. No private key, credential or execution grant.
        h=sha256(b'simulation.invalid').hexdigest()
        p=dict(account_sha256=h,binary='/no-such-client',binary_sha256=h,model='offline',effort='test',proxy_port=39998)
        expected=dict(city=4100,mode='A',job='synthetic-test')
        permit_data=dict(binding=expected,profile=p,issued=1,expires=5,pair='0'*64,
                preflight=dict(account=True,images=True,isolated=True,usage=True,tools_disabled=True,restricted_egress=True))
        permit.validate(permit_data,expected,3,False)
        for expected_binding,now,revoked in [(expected,5,False),(dict(expected,mode='B'),3,False),(expected,3,True)]:
            with self.assertRaises(ValueError):
                permit.validate(permit_data,expected_binding,now,revoked)
        class Fake:
            def call(self,method,args):
                if method=='account/read':
                    return dict(account=dict(type='chatgpt',email='simulation.invalid'))
                if method=='model/list':
                    return dict(data=[dict(model='offline',inputModalities=['text','image'],
                                           supportedReasoningEfforts=[dict(reasoningEffort='test')])])
                return dict(modelProvider='openai',model='offline',turn={'id':'offline-turn'})
            def turn(self,cwd,spec,request,**args):
                self.call('thread/start',{})
                args['before_turn']('offline-thread')
                self.call('turn/start',{})
                packet=json.loads(request[0]['text'])
                return encode(dict(assignment=packet['assignment'],requests=[],reason='No further evidence')),dict(totalTokens=25)
        worker.preflight(Fake(),p)
        for key in ['model','account_sha256','effort']:
            with self.assertRaises(ValueError):
                worker.preflight(Fake(),dict(p,**{key:'wrong'}))
        snap,_=transit.seed(self.root,app.demo.FOLDER)
        ledger.initialize(self.root)
        ledger.observe(self.root,snap)
        j=ledger.plan(self.root,transit.OBJECTIVE)
        def simulated(packet,images,rules,schema,check,receipt):
            return worker.invoke(Fake(),self.root,p,packet,images,rules,schema,receipt)
        with patch.object(worker,'clean_session',side_effect=AssertionError('real dispatch')):
            self.assertTrue(app.coordinator.run(self.root,j,simulation=simulated))
        with ledger.db(self.root) as db:
            items=[r[0] for r in db.execute("select stage from history where job=? order by rowid",(j,))]
            self.assertEqual([x for x in items if x in ('intent','thread','turn','dispatch','received')],
                             ['intent','thread','dispatch','turn','received'])
            self.assertEqual(ledger.status(self.root,j)['tokens'],25)

    def test_reference_workflow_is_outside_runtime(self):
        h='a'*64
        spec=dict(objective='Check the invented notice',originals=[h])
        digest_id=reference.prepare(self.root,self.full,'A',{'x1':spec},{},'Synthetic control')
        initial=dict(reviewer='a',method='simulation',context='one',label='a',reason=transit.META,
            proof=[dict(sha=h,page=1,locator='simulated')],uncertainty='')
        reference.record(self.root,'x1','initial',initial)
        self.assertNotIn(transit.META,encode(reference.packet(self.root,'x1','independent')))
        with self.assertRaises(ValueError):
            reference.record(self.root,'x1','independent',initial)
        reference.record(self.root,'x1','independent',dict(initial,reviewer='b',context='two',label='b'))
        with self.assertRaises(FileNotFoundError):
            reference.freeze(self.root,digest_id)
        reference.record(self.root,'x1','adjudication',dict(initial,reviewer='c',context='three',label='unable_to_judge',
                                                       uncertainty='No additional control'))
        seal=reference.freeze(self.root,digest_id)
        case=dict(outcome='met',review='simulated',reason='Missing evidence',revision='test')
        with self.assertRaises(ValueError):
            reference.coverage(self.root,seal,dict(x1=case),'test')
        result=reference.coverage(self.root,seal,dict(x1=dict(case,outcome='unqualified')),'test')
        self.assertEqual(result['eligible'],0)

