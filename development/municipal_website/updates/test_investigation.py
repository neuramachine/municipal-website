"""Offline only. One non-Cedar exercise, plus bounded negative controls on disposable copies."""
import json
import shutil
from pathlib import Path
import tempfile
import unittest
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.request import urlopen
from urllib.error import HTTPError
from threading import Thread
from http.server import ThreadingHTTPServer

import verify_investigation as demo
from verify_investigation import ledger,contracts,transit,coordinator,ed,evidence,read,encode,digest
from municipal_research import worker,review

class General(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.folder=Path(cls.temp.name)
        cls.full=cls.folder/'complete'
        cls.result=demo.run(cls.full)
        cls.a,cls.b=[read(cls.full/(mode+'.json')) for mode in 'AB']
        cls.old,cls.new=[cls.result[m]['edition'] for m in 'AB']

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.root=self.folder/self._testMethodName

    def fresh(self,**limits):
        s,b=transit.seed(self.root,demo.FOLDER)
        ledger.initialize(self.root)
        ledger.observe(self.root,s)
        return s,b,ledger.plan(self.root,transit.OBJECTIVE,limits=limits)

    def test_replay_blind_and_followup(self):
        self.assertEqual(self.a['status']['scope']['decisions'],{})
        self.assertEqual(self.result['A']['question'],self.result['B']['question'])
        self.assertTrue(all(x['replay_turns']==0 for x in self.result.values()))
        large=next(v for v in self.a['coverage'].values() if v['total']==33)
        self.assertEqual(large['inspected'],list(range(1,34)))
        self.assertEqual(large['translated'],[16,17])
        self.assertEqual(large['searchable'],[1,17])
        self.assertTrue(any(v['uninspected']==[2] for v in self.a['coverage'].values()))
        self.assertFalse(self.a['exhaustive'])
        self.assertTrue(any(r.get('request',{}).get('kind')=='follow' for r in self.a['requests']))
        self.assertTrue(any(r.get('request',{}).get('kind')=='earlier' for r in self.b['requests']))
        self.assertTrue(any(x['effect']=='confirmation' for x in self.b['changes']))
        self.assertTrue(any(x['effect']=='revision' for x in self.b['changes']))
        self.assertFalse(self.b['manifest']['settings']['held'])
        self.assertTrue(self.b['manifest']['settings']['unchanged_inputs'])
        with ledger.db(self.full) as c:
            packets=[json.loads(t[0])['packet'] for t in c.execute('select packet from turns')]
            self.assertTrue(all(len(p['pages'])<=8 for p in packets))
            self.assertNotIn(transit.META,encode(packets))
            self.assertFalse(any('affected' in p or 'verified' in p for p in packets if p['role']=='blind'))
            self.assertTrue(any(p.get('affected') for p in packets))
            self.assertEqual(sum(p['task']=='screen' for p in packets),5)
            self.assertEqual(sum(p['task']=='translate' for p in packets),6)
            self.assertEqual(c.execute('select count(*) from revisions').fetchone()[0],2)

    def test_dynamic_knowledge_and_rival(self):
        packet=ed.lookup(self.full,self.new,'047/23',kind='money',stage='payment',period='2024')
        hit,=packet['hits']
        money,=hit['item']['money']
        self.assertEqual((money['column'],money['label'],money['printed'],money['amount']),(4,'תשלומים','12.5','12500.0'))
        self.assertEqual({u['physical'] for u in hit['originals']},{16,17})
        self.assertNotIn('english',encode(hit))
        self.assertFalse(ed.lookup(self.full,self.new,'048/23',kind='money')['hits'])
        self.assertFalse(ed.lookup(self.full,self.new,'047/23',selection='048/23')['hits'])
        self.assertFalse(ed.lookup(self.full,self.new,'047/23',period='2025')['hits'])
        self.assertTrue(ed.lookup(self.full,self.new,'הסעה למרפאה',kind='gap')['hits'])
        self.assertEqual({h['result'] for h in self.a['holds']},{'rejected','unable_to_judge'})
        self.assertFalse(any(x['target']=='048/23' for x in self.a['objects'].values()))
        self.assertFalse(any(x['kind']=='decision' for x in self.a['objects'].values()))
        for job in (self.a,self.b):
            for j in job['judgments'].values():
                self.assertFalse(j['human'])
        self.assertTrue(any(j['result']=='corrected' for j in self.a['judgments'].values()))
        for phase in ('translate','compose'):
            self.assertTrue(any(j['phase']==phase and (j['adjudication'] or {}).get('action')=='equivalent'
                                for j in self.a['judgments'].values()))

    def test_exact_bindings_and_equivalence(self):
        x=next(v for v in self.a['objects'].values() if v['kind']=='money')
        other=deepcopy(x)
        other['money'][0]['column']=5
        self.assertNotEqual(review.objective(x),review.objective(other))
        other=deepcopy(x)
        other['money'][0]['scale']='1'
        self.assertNotEqual(review.objective(x),review.objective(other))
        with self.assertRaises(ValueError):
            contracts.validate_item(dict(x,support=['unknown']),'extract',{})
        with self.assertRaises(ValueError):
            contracts.validate_item(dict(x,kind='decision'),'extract',{})
        with self.assertRaises(ValueError):
            contracts.parse('{"assignment":"1","assignment":"2"}',contracts.SCHEMAS['discover'])

    def test_neutral_inventory_and_permissions(self):
        s,b,job=self.fresh()
        before=evidence.Inventory(self.root,s).inventory()
        s['objects']['copy']=dict(b,derived=True,metadata=dict(answers=transit.META))
        s['objects']['hidden']=dict(b,excluded=True)
        s['objects']['statement']['metadata']['rank']='give away an answer'
        ledger.observe(self.root,s)
        self.assertEqual(job,ledger.plan(self.root,transit.OBJECTIVE))
        i=evidence.Inventory(self.root,dict(s,objects=ledger.source_slice(s)))
        self.assertEqual(before,i.inventory())
        self.assertNotIn(transit.META,encode(i.inventory()))
        self.assertFalse(i.search('search',transit.META)['matches'])
        x=s['objects']['statement']
        g=read(self.root/'permissions.json')
        g[x['sha']]['pages']={'model':[1]}
        (self.root/'permissions.json').write_text(encode(g))
        x['grant']=digest(g[x['sha']])
        with self.assertRaises(ValueError):
            evidence.render(self.root,x,17,*evidence.PROCESS)
        self.assertFalse(evidence.Inventory(self.root,s).search('search','900')['matches'])

    def test_operator_target_and_decision_counts(self):
        s,b,job=self.fresh()
        for i in range(2):
            s['objects']['d'+str(i)]=dict(kind='decision',reviewed=True,revision=str(i),
                uses=['statement'],rights=dict(model=True,research=True))
        s['objects']['relationship']=dict(kind='relation',uses=['d0','d1'])
        s['objects']['question']=dict(kind='question',uses=['relationship'])
        s['objects']['event']=dict(kind='event',uses=['schedule'])
        ledger.observe(self.root,s)
        for target,count in [('question',2),('relationship',2),('event',0),('statement',2)]:
            j=ledger.plan(self.root,transit.OBJECTIVE,'target',targets=[target])
            scope=ledger.status(self.root,j)['scope']
            self.assertEqual(len(scope['decisions']),count)
        old=deepcopy(s)
        s['objects']['d0']['revision']='correction'
        s['objects']['statement']['role']='updated role'
        s['objects']['event']['title']='revised'
        s['objects']['question']['terms']=['dated']
        s['objects']['relationship']['direction']='reversed'
        s['objects']['new']=b
        changes=ledger.changes(old['objects'],s['objects'])
        self.assertTrue({'revised decision','reclassification','enriched discovery',
                         'new historical original','changed reviewed content'}<={x['cause'] for x in changes})
        self.assertIn('question',next(x['confirmed'] for x in changes if x['id']=='d0'))
        self.assertEqual(ledger.status(self.root,job)['turns'],0)

    def test_no_change_pause_resume_concurrency(self):
        s,b,j=self.fresh()
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual({j},{*pool.map(lambda _:ledger.plan(self.root,transit.OBJECTIVE),range(8))})
        seen=[]
        def empty(p,*args):
            seen.append(p['assignment'])
            ledger.control(self.root,j,'pause')
            return encode(dict(assignment=p['assignment'],reason='No relevant permitted evidence',requests=[])),dict(totalTokens=19)
        coordinator.run(self.root,j,simulation=empty)
        self.assertEqual(ledger.status(self.root,j)['state'],'paused')
        ledger.control(self.root,j,'resume')
        rev=coordinator.run(self.root,j,simulation=empty)
        with ledger.db(self.root) as c:
            self.assertEqual(ledger.seal(c,rev)['disposition'],'no supported change')
        self.assertEqual(len(seen),1)
        self.assertEqual(ledger.status(self.root,j)['tokens'],19)

    def test_crash_is_never_retried(self):
        s,b,j=self.fresh()
        with patch.object(transit.Provider,'__call__',side_effect=KeyboardInterrupt()) as fake:
            client=transit.Provider(demo.FOLDER)
            with self.assertRaises(KeyboardInterrupt):
                coordinator.run(self.root,j,simulation=client)
            coordinator.run(self.root,j,simulation=client)
            coordinator.run(self.root,j,simulation=client)
            self.assertEqual(fake.call_count,1)
        self.assertEqual(ledger.status(self.root,j)['state'],'submission_unknown')

    def test_cancel_stop_budget_and_no_fallback(self):
        s,b,j=self.fresh(tokens=30)
        coordinator.run(self.root,j,simulation=transit.Provider(demo.FOLDER))
        self.assertEqual(ledger.status(self.root,j)['state'],'partial')
        self.assertEqual(ledger.status(self.root,j)['turns'],0)
        j=ledger.plan(self.root,'receipt overrun')
        coordinator.run(self.root,j,simulation=lambda *args:('{}',dict(totalTokens=240001)))
        self.assertEqual(ledger.status(self.root,j)['reason'],'Token budget exceeded at receipt')
        self.assertEqual(ledger.status(self.root,j)['turns'],1)
        j=ledger.plan(self.root,'inspect',limits=dict(pages=3))
        coordinator.run(self.root,j,simulation=transit.Provider(demo.FOLDER))
        self.assertEqual(ledger.status(self.root,j)['reason'],'Page limit')
        j=ledger.plan(self.root,'cancel')
        ledger.control(self.root,j,'cancel')
        self.assertIsNone(coordinator.run(self.root,j,simulation=transit.Provider(demo.FOLDER)))
        self.assertEqual(ledger.status(self.root,j)['turns'],0)
        with self.assertRaises(ValueError):
            ledger.plan(self.root,'raise',limits=dict(documents=999))
        ledger.observe(self.root,dict(s,synthetic=False))
        real=ledger.plan(self.root,transit.OBJECTIVE)
        with patch.object(worker,'clean_session',side_effect=AssertionError('Real client requested')):
            for sim in [None,transit.Provider(demo.FOLDER)]:
                with self.assertRaises(PermissionError):
                    coordinator.run(self.root,real,simulation=sim)
            self.assertEqual(ledger.status(self.root,real)['turns'],0)

    def test_signed_in_packet_without_client_execution(self):
        self.root.mkdir()
        seen=[]
        class Offline:
            def call(self,method,args):
                return dict(model='test',modelProvider='openai',turn={'id':'t'})
            def turn(self,cwd,spec,request,**kw):
                self.call('thread/start',{})
                kw['before_turn']('abc')
                self.call('turn/start',{})
                seen.extend(request)
                return '{}',dict(totalTokens=12)
        events=[]
        worker.invoke(Offline(),self.root,dict(model='test',effort='test'),{'role':'blind','assignment':'offline'},
            {'h01':b'pixels'},'isolated',contracts.SCHEMAS['translate'],lambda k,v:events.append((k,v)))
        self.assertEqual(events,[('thread','abc'),('dispatch','offline'),('turn','t')])
        self.assertEqual((self.root/'h01.png').read_bytes(),b'pixels')
        self.assertEqual(seen[-1]['type'],'localImage')
        with self.assertRaises(ValueError):
            worker.invoke(Offline(),self.root,{}, {},{'../hidden':b''},'rules',{},lambda *_:None)

    def test_withdrawal_and_valid_rollback(self):
        shutil.copytree(self.full,self.root)
        ext=next(k for k,v in self.b['coverage'].items() if v['total']==1)
        grants=read(self.root/'permissions.json')
        handler=demo.research_preview.handler(self.root,self.new,resolve=ed.resolve,original=evidence.original,page=evidence.page)
        with ThreadingHTTPServer(('127.0.0.1',0),handler) as http:
            thread=Thread(target=http.serve_forever,daemon=True)
            thread.start()
            url='http://127.0.0.1:'+str(http.server_port)+'/progress-timeline/reviewed.json'
            try:
                with urlopen(url) as response:
                    self.assertEqual(response.headers['X-Municipal-Edition'],self.new)
                grants[ext]['uses']['display']=False
                (self.root/'permissions.json').write_text(encode(grants))
                with self.assertRaises(HTTPError) as bad:
                    urlopen(url)
                bad.exception.close()
                self.assertEqual(bad.exception.code,409)
                with self.assertRaises(ValueError):
                    ed.lookup(self.root,'active','047/23')
                ed.rollback(self.root,self.old)
                self.assertEqual(ed.lookup(self.root,'active','047/23')['edition'],self.old)
                with self.assertRaises(ValueError):
                    ed.rollback(self.root,self.new)
                h=next(k for k,v in self.a['coverage'].items() if v['total']==2)
                (self.root/(h+'.pdf')).write_bytes(b'stale')
                with self.assertRaises(ValueError):
                    ed.rollback(self.root,self.old)
            finally:
                http.shutdown()
                thread.join()

    def test_inherited_withdrawal_and_missing_usage(self):
        shutil.copytree(self.full,self.root)
        with ledger.db(self.root) as c:
            snap=ledger.current(c)
        snap['objects']['extension']['withdrawn']=True
        ledger.observe(self.root,snap)
        j=ledger.plan(self.root,transit.OBJECTIVE,'B',self.result['B']['revision'])
        def empty(p,*args):
            return encode(dict(assignment=p['assignment'],requests=[],reason='No further records')),dict(totalTokens=7)
        revision=coordinator.run(self.root,j,simulation=empty)
        with ledger.db(self.root) as c:
            proposal=ledger.seal(c,revision)
        self.assertTrue(any(change['effect']=='withdrawal' for change in proposal['changes']))
        self.assertFalse(any(x['kind']=='answer' for x in proposal['objects'].values()))
        self.assertTrue(any(x['kind']=='money' for x in proposal['objects'].values()))
        j=ledger.plan(self.root,'Unknown usage')
        coordinator.run(self.root,j,simulation=lambda *a:(empty(*a)[0],None))
        status=ledger.status(self.root,j)
        self.assertEqual((status['turns'],status['unknown_usage'],status['state']),(1,1,'partial'))
        self.assertIsNone(coordinator.run(self.root,j,simulation=empty))

    def test_review_or_contract_drift_blocks_access(self):
        shutil.copytree(self.full,self.root)
        with ledger.db(self.root,True) as c:
            c.execute("update findings set data='{}' where job=?",(self.a['job'],))
        with self.assertRaisesRegex(ValueError,'Stale review'):
            ed.lookup(self.root,self.new,'047/23')
        with ledger.db(self.root,True) as c:
            c.execute("update contracts set body='{}'")
        with self.assertRaisesRegex(ValueError,'rules'):
            ed.rollback(self.root,self.old)

    def test_duplicate_bytes_and_changed_role(self):
        shutil.copytree(self.full,self.root)
        with ledger.db(self.root) as c:
            snap=ledger.current(c)
        x=snap['objects']['extension']
        x['role']='correction'
        ledger.observe(self.root,snap)
        with self.assertRaisesRegex(ValueError,'binding'):
            ed.lookup(self.root,self.new,'047/23')
        snap['objects']['other']=dict(x,excluded=True,family='second name')
        self.assertNotIn(x['sha'],ledger.source_slice(snap))
        ledger.observe(self.root,snap)
        with self.assertRaisesRegex(ValueError,'unavailable'):
            ed.rollback(self.root,self.new)
        ed.rollback(self.root,self.old)

    def test_atomic_build_and_index_integrity(self):
        shutil.copytree(self.full,self.root)
        ed.rollback(self.root,self.old)
        with patch.object(ed.knowledge,'prepare',side_effect=ValueError('failed staging')):
            with self.assertRaises(ValueError):
                ed.build(self.root,self.result['B']['revision'])
        self.assertEqual(ed.lookup(self.root,'active','047/23')['edition'],self.old)
        with self.assertRaises(ValueError):
            ed.approve(self.root,self.result['B']['revision'],self.old,'include')
        (self.root/self.old/'knowledge.sqlite3').write_bytes(b'bad')
        with self.assertRaises(ValueError):
            ed.lookup(self.root,self.old,'047/23')

if __name__=='__main__':
    unittest.main()
