
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

import inputs
import workflow as w


class Updates(unittest.TestCase):
    def test_single_operator_archive_requires_both_events_and_real_receipt(self):
        a=dict(method='operator',run=None,simulated=False,signature='s',revision=3,source_revision=2)
        saved=dict(verification='collection-fields-1',document_id='d',approval=a)
        events=[('storage_approved',a),('operator_merge',a)]
        def valid(receipt=saved,history=events,revision=5):
            return inputs.operator_receipt('d','s',revision,json.dumps(receipt),history,
                    json.dumps(dict(item=dict(revision=2))))
        self.assertTrue(valid())
        for bad in (events[:1],events[::-1],events+events,events[1:]):
            self.assertFalse(valid(history=bad))
        self.assertFalse(valid(revision=4))
        self.assertFalse(valid(dict(saved,document_id='other')))
        for change in (dict(run=888),dict(simulated=True),dict(signature='x'),dict(source_revision=3),
                       dict(opinion={'yes':True}),dict(method='batch')):
            old=dict(a,**change)
            self.assertFalse(valid(dict(saved,approval=old),[(k,old) for k,_ in events]))

    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=w.database(Path(self.tmp.name))
        self.addCleanup(self.db.close)
        self.web=dict(sha='a',status='native_text_indexed',meta={'catalog_title':'old.pdf'})
        self.row=dict(sha='a',actual='a',error='',restricted=False,access='legacy',completion=True,
                      meta=dict(publisher_title='new',catalog_date='2001-01-02',source_topics=['planning']),
                      proof=dict(fields=['title','date','topics'],before={'publisher_link_text':'old.pdf'},date_role='issued'))
        self.base=dict(identity='test',manifest={},catalogue={'A':self.web},hidden=[],versions={},additions=[])

    def test_observation_semantics(self):
        x=self.row
        self.assertEqual(w.change(None,x),'addition')  # historical date is not a cursor
        self.assertIsNone(w.change(x,x.copy()))
        self.assertEqual(w.change(x,dict(x,pages='other')),'enriched information')
        self.assertEqual(w.change(x,dict(x,proof=dict(x["proof"],receipt="other"))),'enriched information')
        self.assertEqual(w.change(x,dict(x,restricted=True)),'restriction')
        self.assertEqual(w.change(x,dict(x,actual=None)),'missing original')
        self.assertEqual(w.change(x,dict(x,actual='b',sha='b')),'changed original')
        self.assertEqual(w.change(x,None),'missing source')

    def test_normalization(self):
        self.assertEqual(inputs.normalize(dict(source_topics=['a','b'],retrieved_at=1)),
                         inputs.normalize(dict(source_topics=['b','a','b'],retrieved_at=2)))
        for key in ('catalog_date_role','collection_review','source_permissions','verified_source_dates'):
            self.assertNotEqual(inputs.normalize({key:'a'}),inputs.normalize({key:'b'}))

    def test_only_metadata(self):
        state,_,update=w.metadata_processor('A',self.row,self.web,self.base)
        self.assertEqual(state,'eligible')
        self.assertEqual(update['catalog_date_role'],'issued')
        self.assertEqual(update['source_topics'],['planning'])
        self.assertEqual(self.web['meta'],{'catalog_title':'old.pdf'})
        for meta in ({'catalog_title':'written by editor'},dict(self.web['meta'],catalog_date='2000-01-01')):
            self.assertEqual(w.metadata_processor('A',self.row,dict(self.web,meta=meta),self.base)[0],'pending')

    def test_ineligible_inputs(self):
        for data,state in [({'restricted':True},'restricted'),({'error':'no proof'},'unavailable'),
                           ({'actual':None},'unavailable'),({'proof':{}},'unavailable'),
                           ({'sha':'b','actual':'b'},'pending')]:
            actual,_,update=w.metadata_processor('A',dict(self.row,**data),self.web,self.base)
            self.assertEqual((actual,update),(state,{}))
        self.base['hidden']=['A']
        self.assertEqual(w.metadata_processor('A',self.row,self.web,self.base)[0],'restricted')

    def test_version_is_not_a_correction(self):
        self.base['versions']['a']=dict(document_id='A',sha256='b')
        state,_,patches=w.metadata_processor('A',self.row,dict(self.web,sha='b'),self.base)
        self.assertEqual((state,patches),('preserved',{}))

    @patch('workflow.impact.relationships',return_value=({}, {}, {'a':'A'}))
    def test_duplicates_and_missing_no_delete(self,_):
        rows={'A':self.row,'B':dict(self.row)}
        items,patches,_=w.plan(self.base,rows,{},rows,[])
        self.assertFalse(patches)
        self.assertTrue(all('Duplicate' in x['reason'] for x in items))
        self.base['additions']=['A']
        items,patches,totals=w.plan(self.base,{}, {},{},[])
        self.assertFalse(items or patches)
        self.assertEqual(totals['website only'],1)
        items,patches,_=w.plan(self.base,{}, {},{'A':self.row},[])
        self.assertEqual(items[0]['kind'],'missing source')
        self.assertFalse(patches)

    def test_register_never_authorizes_publication(self):
        self.assertEqual(w.decision_processor(self.row,'eligible',[]),('unavailable',[]))
        row=dict(self.row,access='review')
        self.assertEqual(w.decision_processor(row,'pending',[]),('eligible',[]))
        for h in ('a','b'):
            stage,ids=w.decision_processor(row,'pending',[dict(sha=h,id='r')])
            self.assertEqual(ids,['r'] if h=='a' else [])
            self.assertNotEqual(stage,'published')
        self.assertEqual(w.decision_processor(row,'restricted',[]),('restricted',[]))

    def test_stale_baseline(self):
        w.pin(self.db,self.base)
        with self.assertRaisesRegex(ValueError,'Stale baseline'):
            w.pin(self.db,dict(self.base,identity='other'))
        self.assertEqual(self.db.execute('select id from baseline').fetchall(),[('test',)])

    def test_crash_and_repeated_check(self):
        db=self.db
        w.pin(db,self.base)
        old={'A':dict(self.row,completion=False)}
        rows={'A':self.row}
        for n,observed in enumerate((old,rows,rows),1):
            db.execute("insert into scans(id,status) values(?,'observing')",(n,))
            prev={k:json.loads(v) for k,v in db.execute('select * from observed')}
            w.save_observation(db,n,observed,w.observe_delta(prev,observed),'test')
            w.recover(db)
        self.assertEqual(db.execute("select count(*) from scans where status='interrupted'").fetchone(),(3,))
        self.assertEqual(db.execute('select delta from scans where id=3').fetchone(),('{}',))
        self.assertFalse(json.loads(db.execute('select value from initial').fetchone()[0])['completion'])
        self.assertTrue(json.loads(db.execute('select value from observed').fetchone()[0])['completion'])
        self.assertEqual(db.execute('select count(*) from processing').fetchone(),(0,))

    @patch('workflow.scan')
    def test_merge_hook(self,scan):
        w.after_merge(33708)
        scan.assert_called_once()
        with self.assertRaisesRegex(ValueError,'No successful Katzrin merge'):
            w.after_merge(-1)
        scan.assert_called_once()


class RetainedCase(unittest.TestCase):
    def test_archive_receipts_and_impact(self):
        base=w.edition.verify()
        rows,mapping,_,_=inputs.observe(inputs.PACKAGE/'site/resident')
        self.assertEqual(mapping['desk'],'authority-4100')
        run={k:v for k,v in rows.items() if v['run']==270}
        self.assertEqual(len(run),62)
        self.assertEqual(sum(r['completion'] for r in run.values()),35)
        items,patches,totals=w.plan(base,rows,{},rows,mapping['register'])
        self.assertEqual(totals['website only'],734)
        self.assertEqual(totals['versions'],69)
        relevant=[x for x in items if x['run']==270 and x['exact']]
        self.assertEqual(len(relevant),29)
        self.assertTrue(all(x['doc'] in patches for x in relevant))
        def union(kind):
            return {v['id'] for i in relevant for v in i['impact'].get(kind,())}
        self.assertEqual([len(union(k)) for k in ('decision','event','issue','question')],[10,15,12,90])
        self.assertTrue(union('map object') and union('related question') and union('passage'))
        graph,_,_=w.impact.relationships(base)
        expected={q['id'] for q in base['timeline']['questions'] if not q['issue']}
        self.assertTrue(expected)
        self.assertEqual(set.union(*(x.get('unassigned question',set()) for x in graph.values())),expected)
        doc='doc-d337a16213c9e6a9b245'
        self.assertEqual(patches[doc]['catalog_date'],'2023-02-05')
        self.assertEqual(patches[doc]['catalog_title'],'נוהל להגשת תוכנית שינויים בסמכות מהנדס')
        row=rows[doc]
        with inputs.ro(inputs.FILES[1]) as c,inputs.ro(inputs.FILES[2]) as runs:
            signed=inputs.receipts(c,runs)
        proof=row['proof']
        key=(doc,row['sha'],proof['receipt'])
        item,n,known,merges,raw=signed[key]
        signed[key]=(item,n,known,merges,raw.replace('2023-02-05','2025-02-05'))
        with self.assertRaisesRegex(ValueError,'binding'):
            inputs.review({'id':doc,'sha256':row['sha']},row['meta'],signed)

if __name__=='__main__':
    unittest.main()
