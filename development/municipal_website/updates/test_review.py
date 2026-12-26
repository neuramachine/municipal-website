"""Private review lifecycle on isolated synthetic originals and a disposable ledger."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

import inputs
import admission
import workflow as w


class Reviews(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.base=dict(identity='test',manifest={'snapshot':'test'},catalogue={},hidden=[],versions={},additions=[],
                       publishers={},approved={},approval_id=None,
                       weekly=[dict(snapshot='test',release='test')])
        retained=dict(summary=self.base['weekly'][0],manifest='test',path=str(self.root))
        self.enterContext(patch('workflow.editorial.baseline',return_value=retained))
        self.enterContext(patch('workflow.editorial.resource',return_value=(
            dict(decision_briefs={},inputs={}),'test')))
        self.enterContext(patch('workflow.editorial.capture',return_value=dict(
            book=dict(decision_briefs={},comparisons=dict(sha256='test')),
            cases='test',validator='test',authoring='test')))
        self.enterContext(patch('workflow.editorial.validate'))
        self.rows={}
        self.docs=[]
        for n in (1,2):
            h=sha256(f'Synthetic fixture {n}'.encode()).hexdigest()
            doc='doc-'+h[:20]
            self.docs.append(doc)
            url=f'https://katsrin.com/test-fixture-{n}.pdf'
            source=dict(url=url,pages=[1],meta=dict(catalog_title='Synthetic fixture',catalog_date='1991-01-01'),
                        review='test',version={'http_status':200,'bytes':200},use='clear',purpose='UI test only')
            self.rows[doc]=dict(sha=h,actual=h,error='',restricted=False,completion=False,run=1,
                                meta=dict(source_urls=[url],catalog_title='Synthetic fixture'),
                                proof=dict(item=n,admission=source,receipt='test'))
        for owner,name,value in [(w,'WORK',self.root),(admission,'WORK',self.root)]:
            self.enterContext(patch.object(owner,name,value))
        for name,value in [('workflow.edition.verify',self.base),('workflow.edition.check_retained',None),
                           ('workflow.checkpoint',[]),('admission.approvals',({},None)),
                           ('admission.original',None),('admission.inspect_pdf',None),
                           ('workflow.impact.relationships',({},{},{})),
                           ('workflow.observe',(self.rows,dict(register=[]),[],[]))]:
            self.enterContext(patch(name,return_value=value))
        # Exercise the real register check without copying a release for each transition.
        self.build=self.enterContext(patch('workflow.edition.build',side_effect=self.build_fixture))
        self.enterContext(patch('workflow.edition.compare.inspect'))
        self.result=w.scan()

    def build_fixture(self,base,patches,path,additions,*,editorial_inputs):
        for doc,r in additions.items():
            admission.verify_selection(doc,r)
        path.mkdir(parents=True)
        manifest=path/'release.json'
        manifest.write_text(inputs.encode(dict(snapshot='test',preview_only=True,resident_scope_approved=False,
                                               preview_admissions=additions)))
        return dict(summary=dict(snapshot='test'),manifest=inputs.sha(manifest),path=str(path),titles=[])

    def item(self,n=0):
        return next(x for x in self.result['items'] if x['doc']==self.docs[n])

    def request(self,action,n=0):
        x=self.item(n)
        req=dict(doc=x['doc'],action=action,scan=self.result['scan'],binding=x['review']['binding'])
        if action!='request review':
            req.update(reviewer='Synthetic operator',reason='Test')
        if action=='approve':
            req.update(permissions=admission.CAPABILITIES,checked=True)
        return req

    def step(self,action,n=0):
        self.result=w.scan(self.request(action,n),method='Synthetic test')
        return self.item(n)

    def test_explicit_permissions(self):
        req=self.request('approve')
        for bad in [dict(checked=False),dict(reviewer=' '),dict(reason=''),dict(extra='field')]+[
                dict(permissions=dict(admission.CAPABILITIES,**{k:not v})) for k,v in admission.CAPABILITIES.items()]:
            with self.assertRaises(ValueError):
                w.validate_request(dict(req,**bad))
        self.assertFalse(self.item()['review']['proposal'])
        self.assertNotIn('include',self.item()['review']['actions'])

    def test_new_and_older_sources(self):
        first=self.step('approve')
        self.assertEqual(first['state'],'eligible')
        self.assertFalse(self.result['admissions'])
        x=self.step('include')
        self.assertEqual(x['after']['catalog_date'],'1991-01-01')
        old=x['review']['proposal']
        self.step('approve',1)
        self.step('include',1)
        self.assertEqual(len(self.result['admissions']),2)
        self.assertEqual(old,self.item()['review']['proposal'])
        changed=dict(self.base,approval_id='another document')
        self.assertEqual(old,admission.evaluate(x['doc'],self.rows[x['doc']],changed,x['history'])['proposal'])
        self.assertEqual(self.step('exclude')['state'],'eligible')
        self.assertEqual(self.step('include')['state'],'proposed')
        self.assertTrue(self.result['reused'])
        self.assertEqual(self.step('revoke')['state'],'revoked')
        self.assertEqual(list(self.result['admissions']),[self.docs[1]])
        with self.assertRaises(ValueError):
            admission.verify_selection(x['doc'],old)
        self.assertNotIn('include',self.step('reopen')['review']['actions'])
        self.assertEqual(len(self.item()['history']),6)

    def test_reject_hold_queue_repeat(self):
        req=self.request('request review')
        self.step('request review')
        self.assertNotIn('request review',self.item()['review']['actions'])
        with self.assertRaises(ValueError):
            w.scan(req)
        self.result=w.scan()
        for action,state in [('reject','rejected'),('hold','held')]:
            x=self.step(action)
            self.assertEqual((x['state'],x['review']['actions']),(state,['reopen']))
            self.step('reopen')
        self.assertFalse(self.result['admissions'])

    def test_provenance_changed_during_approval(self):
        req=self.request('approve')
        self.rows[self.docs[0]]['proof']['admission']['url']='https://katsrin.com/other.pdf'
        with self.assertRaises(ValueError):
            w.scan(req)
        self.result=w.scan()
        self.assertFalse(self.item()['history'])

    def test_changed_receipt_never_reactivates(self):
        self.step('approve')
        self.step('include')
        proof=self.rows[self.docs[0]]['proof']
        proof['receipt']='corrected'
        self.result=w.scan()
        self.assertEqual(self.item()['history'][-1]['action'],'invalidate')
        proof['receipt']='test'
        self.result=w.scan()
        self.assertFalse(self.result['admissions'])
        self.assertNotIn('include',self.item()['review']['actions'])

    def test_fresh_decision_immediately_after_invalidation(self):
        self.step('approve')
        self.rows[self.docs[0]]['proof']['receipt']='updated'
        self.result=w.scan()
        event=self.item()['history'][-1]
        self.assertEqual((event['action'],event['scan']),('invalidate',self.result['scan']))
        self.assertEqual(self.step('approve')['state'],'eligible')

    def test_duplicate_when_already_selected(self):
        self.step('approve')
        self.step('include')
        self.rows[self.docs[1]]['meta']=self.rows[self.docs[0]]['meta']
        self.result=w.scan()
        self.assertTrue(self.item()['revisions'])
        self.assertFalse(self.result['admissions'])
        self.assertEqual(self.item()['history'][-1]['action'],'invalidate')

    def test_changed_hash_or_missing_source(self):
        self.step('approve')
        row=self.rows[self.docs[0]]
        row['actual']='wrong'
        self.result=w.scan()
        self.assertEqual(self.item()['state'],'unavailable')
        row['actual']=row['sha']
        self.result=w.scan()
        self.step('approve')
        del self.rows[self.docs[0]]
        self.result=w.scan()
        self.assertEqual(self.item()['history'][-1]['action'],'invalidate')
        self.assertFalse(self.item()['review'])

    def test_visible_hold_inspection_only(self):
        doc=self.docs[0]
        with closing(w.database()) as db,db:
            db.execute('insert into exposure values(?,?,?)',(doc,self.rows[doc]['sha'],
                        inputs.encode(dict(final='hold',reason='Synthetic sensitivity hold'))))
        self.result=w.scan()
        r=self.item()['review']
        self.assertTrue(r['inspection'])
        self.assertFalse(r['actions'] or r['proposal'])
        self.assertEqual(r['stage'],'held')

    def test_editorial_only_and_concurrent_edit(self):
        original=w.editorial.capture.return_value
        proposal=dict(original,authoring='revised')
        def loaded(record):
            return dict(decision_briefs={},inputs={}),('test' if record['manifest']=='test' else 'revised')
        with patch('workflow.editorial.resource',side_effect=loaded):
            with patch('workflow.editorial.capture',side_effect=[proposal,original]):
                with self.assertRaisesRegex(ValueError,'Editorial inputs changed'):
                    w.scan()
            with closing(w.database()) as db:
                self.assertEqual(db.execute('select count(*) from processing').fetchone()[0],0)
            with patch('workflow.editorial.capture',return_value=proposal):
                new=w.scan()
                self.assertFalse(new['delta'] or new['admissions'] or new['changes'])
                self.assertTrue(new['candidate'])
                self.assertTrue(w.scan()['reused'])
            self.assertIsNone(w.scan()['candidate'])

    def test_interrupted_selection_resume(self):
        self.step('approve')
        self.build.side_effect=RuntimeError('interrupted')
        with self.assertRaises(RuntimeError):
            self.step('include')
        self.build.side_effect=self.build_fixture
        self.result=w.scan()
        self.assertEqual(self.item()['state'],'proposed')
        self.assertEqual(len(self.item()['history']),2)
        self.result=w.scan()
        self.assertTrue(self.result['reused'])
        self.assertEqual(self.build.call_count,2)
        record=self.item()['review']['proposal']
        for bad in [dict(url='other'),dict(sha='wrong'),dict(meta={}),dict(permissions=admission.DENIED)]:
            with self.assertRaises(ValueError):
                admission.verify_selection(self.docs[0],dict(record,**bad))

    def test_write_lock_and_interrupted_transaction(self):
        with w.exclusive(),self.assertRaises(BlockingIOError):
            self.step('approve')
        with self.assertRaises(ValueError):
            w.scan([self.request('approve'),self.request('include',1)])
        self.result=w.scan()
        self.assertFalse(self.item()['history'] or self.item(1)['history'])


if __name__=='__main__':
    unittest.main()
