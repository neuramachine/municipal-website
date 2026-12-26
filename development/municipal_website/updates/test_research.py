"""Offline integration and failure cases. No test can select a genuine worker or owner ledger."""
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import research_local as local
from cedar import research_editions as editions
from cedar import research_knowledge as knowledge
from inputs import read,encode,digest
from municipal_research.cedar import ledger, coordinator, contracts, scenario, scripted, evidence

class Exercise(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.base=Path(cls.temp.name)
        cls.parent=cls.base/'parent'
        local.setup(cls.parent)
        cls.full=cls.base/'full'
        shutil.copytree(cls.parent,cls.full)
        cls.trigger,=local.action(cls.full,'arrival')
        cls.job=cls.trigger['job']
        cls.rev=local.action(cls.full,'run')
        for action in ('editorial','include','build'):
            local.action(cls.full,action,cls.rev)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.root=self.base/self._testMethodName
        shutil.copytree(self.full,self.root)

    def snapshot(self):
        with ledger.db(self.root) as c:
            return ledger.current(c)

    def fetch(self,q='0314-22',side='active',**filters):
        return editions.lookup(self.root,side,q,**filters)['hits']

    def copy(self):
        clone=self.root/'copy'
        shutil.copytree(self.parent,clone)
        return clone

    def test_roles_receipts_and_blinding(self):
        with ledger.db(self.root) as c:
            rows=list(c.execute('select * from turns order by seq'))
            raw=[r['packet'] for r in rows]
            self.assertNotIn(scenario.SENTINEL,encode(raw))
            self.assertIn('AUTHOR_ONLY_428',encode([r['result'] for r in rows]))
            packets=[json.loads(p) for p in raw]
            self.assertEqual({p['role'] for p in packets},set(contracts.ROLES))
            self.assertEqual(len({p['assignment'] for p in packets}),len(rows))
            self.assertEqual({json.loads(row['result'])['action'] for row in rows},
                             set(contracts.REQUESTS)|{'submit'})
            self.assertEqual(sum(p['role']=='independent' for p in packets),4)
            for row,p in zip(rows,packets):
                if p['role']=='independent':
                    self.assertNotIn('AUTHOR_ONLY',row['packet'])
                    self.assertFalse(set(p)&{'disputes','prior_objects','trigger','accepted','previous_searches'})
                    self.assertNotIn(scenario.OLD,row['packet'])
                    self.assertFalse(json.loads(row['usage'])['user_files'])
                    self.assertTrue(all(set(x)=={'physical','image'} for x in p['evidence'].values()))
                self.assertNotIn('register_id',row['packet'])
            disputes,=[p['disputes'] for p in packets if p['role']=='adjudicate']
            self.assertEqual(set(disputes),{'expenditure','other_project','completion'})
            findings={f:json.loads(v) for f,v in c.execute('select field,data from findings')}
            self.assertEqual({f:v['result'] for f,v in findings.items() if not f.startswith('reading')},
                dict(expenditure='corrected',account_link='confirmed',other_project='rejected',
                     completion='unable_to_judge',event='confirmed',answer='confirmed'))
            self.assertEqual(findings['expenditure']['initial']['value'],'Budget')
            self.assertEqual(findings['expenditure']['independent']['value'],'Period expenditure')
            self.assertEqual(contracts.CONTRACT,read(self.root/'contract.json')['id'])

    def test_no_real_turn_or_untrusted_claims(self):
        with self.assertRaises(PermissionError):
            contracts.signed_in_turn({},None,{},None,None)
        with self.assertRaises(ValueError):
            contracts.prompt({},'independent','answer',{},0,prior_objects=[scenario.SENTINEL])
        with self.assertRaises(ValueError):
            scripted.turn(dict(phase='answer',role='independent',marker='AUTHOR_ONLY_428'),{})
        for action in ('create_decision','web','write','submit'):
            with self.assertRaises(ValueError):
                contracts.validate(dict(action=action,reason='unverified',query='test',findings=[]),
                                   dict(capabilities=contracts.REQUESTS,phase='relationship'))

    def test_scan_and_replay(self):
        clone=self.copy()
        s=self.snapshot()
        with ThreadPoolExecutor(max_workers=5) as pool:
            outcomes=list(pool.map(lambda _:ledger.scan(clone,s),range(10)))
        self.assertEqual(sum(map(len,outcomes)),1)
        with ledger.db(clone) as c:
            self.assertEqual(c.execute('select count(*) from jobs').fetchone()[0],1)
            self.assertEqual(c.execute('select count(*) from turns').fetchone()[0],0)
        self.assertFalse(local.action(self.root,'check'))
        with patch.object(scripted,'turn',side_effect=AssertionError('Unexpected redispatch')):
            self.assertIsNone(coordinator.run(self.root,self.job,knowledge.bind))
        with ledger.db(self.root) as c:
            self.assertEqual(c.execute('select count(*) from revisions').fetchone()[0],1)
            self.assertEqual(c.execute('select count(*) from jobs').fetchone()[0],1)
        self.assertEqual(set(self.trigger['potential']),{'approval','association','library','minutes','question','vote'})

    def test_interruption(self):
        path=self.copy()
        local.action(path,'arrival')
        with patch.object(scripted,'turn',wraps=scripted.turn) as spy:
            coordinator.run(path,self.job,knowledge.bind,pause_after=14)
            with ledger.db(path) as c:
                self.assertEqual(c.execute('select state from jobs').fetchone()[0],'paused')
            result=coordinator.run(path,self.job,knowledge.bind)
            self.assertEqual(result,self.rev)
            with ledger.db(path) as c:
                self.assertEqual(spy.call_count,c.execute('select count(*) from turns').fetchone()[0])

    def test_submission_unknown(self):
        path=self.copy()
        local.action(path,'arrival')
        with patch.object(scripted,'turn',side_effect=KeyboardInterrupt()) as spy:
            with self.assertRaises(KeyboardInterrupt):
                coordinator.run(path,self.job,knowledge.bind)
            for _ in range(2):
                coordinator.run(path,self.job,knowledge.bind)
            self.assertEqual(spy.call_count,1)
        with ledger.db(path) as c:
            self.assertEqual(c.execute('select state from jobs').fetchone()[0],'submission_unknown')

    def test_malformed_result_saved_and_held(self):
        path=self.copy()
        local.action(path,'arrival')
        with patch.object(scripted,'turn',return_value=({'action':'publish'},{})):
            with self.assertRaises(ValueError):
                coordinator.run(path,self.job,knowledge.bind)
        with ledger.db(path) as c:
            self.assertEqual(c.execute('select state from jobs').fetchone()[0],'failed')
            self.assertEqual(json.loads(c.execute('select result from turns').fetchone()[0]),dict(action='publish'))
            self.assertEqual(c.execute('select count(*) from revisions').fetchone()[0],0)

    def test_proof_and_twin_cell(self):
        packet,=self.fetch()
        self.assertFalse(packet['generation'])
        self.assertEqual(packet['verified']['relationship']['predicate'],'reported against')
        self.assertEqual(packet['verified']['assertion']['amount'],'480000')
        self.assertEqual(packet['verified']['assertion']['period'],'2023-01-01 to 2023-12-31')
        ref=packet['evidence'][1]
        self.assertEqual((ref['physical'],ref['column'],ref['header_path'][-1]),(2,5,'Period expenditure'))
        self.assertEqual(ref['quote'].count('480000'),2)
        cat=knowledge.Catalog(self.root,self.snapshot()['objects'])
        with self.assertRaises(ValueError):
            cat.reopen(dict(ref,column=4))
        with self.assertRaises(ValueError):
            cat.reopen(dict(ref,row=4))
        self.assertIn('relationship',self.fetch('מה מספר החשבון?')[0]['verified'])
        self.assertEqual(self.fetch('Library extension'),[packet])
        for q in ['Cedar School','Science lab','0315-22','314-22','480000','0314-22 Science lab','']:
            self.assertEqual(self.fetch(q),[],q)
        for args in [dict(subject='other'),dict(selection='other'),dict(field='Budget')]:
            self.assertFalse(self.fetch(**args))

    def test_metadata_and_change_classes(self):
        s=self.snapshot()
        s['objects']['audit']['metadata']['catalog_title']='descriptive edit'
        self.assertEqual(ledger.scan(self.root,s)[0]['state'],'no semantic work')
        self.assertTrue(self.fetch())
        for k,v,want in [('audit',dict(role='restated'),'reclassification'),
                         ('audit',dict(evidence='new proof'),'changed evidence'),
                         ('approval',dict(revision='new'),'revised decision'),
                         ('vote',dict(title='reconsider'),'changed reviewed content'),
                         ('audit',dict(terms=['Cedar School']),'enriched discovery')]:
            s['objects'][k].update(v)
            result,=ledger.scan(self.root,s)
            self.assertEqual(result['trigger'],want)
            self.assertEqual(result['state'],'queued')
            if want=='reclassification':
                self.assertTrue(result['revalidate'])
        with self.assertRaises(ValueError):
            self.fetch()
        with self.assertRaises(ValueError):
            editions.build(self.root,self.rev)

    def test_unknown_and_new_decision(self):
        s=self.snapshot()
        s['objects']['new']=dict(s['objects']['minutes'],terms=['Unseen'],historical=False)
        delta,=ledger.scan(self.root,s)
        self.assertEqual(delta['trigger'],'new original')
        self.assertEqual(delta['subject'],'unknown subject')
        coordinator.run(self.root,delta['job'],knowledge.bind)
        with ledger.db(self.root) as c:
            self.assertEqual(c.execute('select state from jobs where id=?',(delta['job'],)).fetchone()[0],'held')
        s['objects']['new_record']=dict(s['objects']['approval'],revision='other')
        self.assertEqual(ledger.scan(self.root,s)[0]['trigger'],'new verified decision')
        del s['objects']['new']
        self.assertEqual(ledger.scan(self.root,s)[0]['state'],'missing evidence')

    def test_rights_and_grant_binding(self):
        clone=self.copy()
        snap=self.snapshot()
        del snap['objects']['audit']
        rows=read(self.root/'arrival.json')
        self.assertEqual(local.observe_archive(clone,snap,rows,{})[0]['state'],'permission hold')
        for use in contracts.POLICY['rights']:
            item=self.snapshot()['objects']['audit']
            item['rights'][use]=False
            with self.assertRaises(ValueError):
                evidence.original(self.root,item,use)
            if use!='inspect':
                self.assertTrue(evidence.original(self.root,item,'inspect'))
        s=self.snapshot()
        s['objects']['audit']['rights']['index']=False
        self.assertEqual(ledger.scan(self.root,s)[0]['trigger'],'permission change')
        with self.assertRaises(ValueError):
            self.fetch()
        with self.assertRaises(ValueError):
            editions.grant(self.root,self.rev,'include')
        self.assertTrue(self.fetch(side='retained'))

    def test_live_grant_before_next_scan(self):
        grant=read(self.root/'permissions.json')
        grant['uses']['index']=False
        (self.root/'permissions.json').write_text(encode(grant))
        with self.assertRaises(ValueError):
            self.fetch()
        self.assertTrue(self.fetch(side='retained'))

    def test_stale_files_and_rollback(self):
        before=self.fetch(side='retained')
        with ledger.db(self.root) as c:
            key,objects=editions.resolve(c,self.root,'candidate','index')
        (self.root/key/'knowledge.sqlite3').write_bytes(b'drift')
        with self.assertRaises(ValueError):
            self.fetch()
        editions.rollback(self.root)
        self.assertEqual(self.fetch(),before)
        (self.root/(objects['minutes']['sha']+'.pdf')).write_bytes(b'drift')
        with self.assertRaises(ValueError):
            editions.rollback(self.root)
        with self.assertRaises(ValueError):
            self.fetch(side='retained')

    def test_private_decisions_fail_closed(self):
        import decision_knowledge as desk
        with ledger.db(self.root) as c:
            sources={k:json.loads(v) for k,v in c.execute('select source,bindings from desk')}
        self.assertEqual([len(v) for v in sources.values()],[2,2])
        for rows in sources.values():
            self.assertTrue(all(set(x)=={'revision','dependency'} for x in rows.values()))
        source=next(iter(sources))
        with patch.object(desk,'live',side_effect=ValueError('withdrawn')):
            delta=ledger.watch_decisions(self.root,source,self.root/'unavailable',desk)
        self.assertEqual(delta['invalidate'],sources[source])
        for private in sources.values():
            for k in private:
                self.assertNotIn(k,encode(self.fetch()))

    def test_failed_build_without_prior_grants(self):
        clone=self.copy()
        local.action(clone,'arrival')
        proposed=local.action(clone,'run')
        with self.assertRaises(ValueError):
            editions.grant(clone,proposed,'include')
        with self.assertRaises(ValueError):
            editions.build(clone,proposed)
        for a in ('editorial','include'):
            editions.grant(clone,proposed,a)
        with self.assertRaises(ValueError):
            editions.grant(clone,'another revision','include')
        before=editions.lookup(clone,'active','0314-22')
        with patch.object(knowledge,'retrieve',side_effect=ValueError('simulated staging failure')):
            with self.assertRaises(ValueError):
                editions.build(clone,proposed)
        self.assertEqual(editions.lookup(clone,'active','0314-22'),before)

    def test_withdrawal(self):
        baseline=self.fetch(side='retained')
        with ledger.db(self.root) as c:
            old,_=editions.resolve(c,self.root,'retained','display')
            new,_=editions.resolve(c,self.root,'candidate','display')
        def t(key):return read(self.root/key/'timeline.json')
        self.assertEqual(t(old)['issues'],t(new)['issues'])
        self.assertEqual(t(old)['records'],t(new)['records'])
        self.assertEqual(t(old)['events']['vote'],t(new)['events']['vote'])
        local.action(self.root,'withdraw')
        for side in ('candidate','active'):
            with self.assertRaises(ValueError):
                self.fetch(side=side)
        self.assertEqual(editions.rollback(self.root),old)
        self.assertEqual(self.fetch(),baseline)

if __name__=='__main__':
    unittest.main()
