"""Offline admission, permission and review tests. No writes to owner data."""
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import unittest
from hashlib import sha256
from types import SimpleNamespace
import sqlite3
from zipfile import ZipFile

import inputs
import admission
import workflow
import edition


class Guards(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.web=dict(sha='a',status='metadata_only',meta={'catalog_title':'Original'})
        self.base=dict(identity='test',manifest={},catalogue={'A':self.web},hidden=[],versions={},additions=[],
                       publishers={'A':dict(sha256='a',urls=['https://example.org/old'])})
        self.row=dict(sha='b',actual='b',error='',restricted=False,completion=False,
                      meta=dict(source_urls=['https://example.org/new']),proof={})

    def test_approval_file(self):
        file=self.root/'missing'
        self.assertEqual(admission.approvals(file),({},None))
        for raw in ['{"A":"b"}','{"a":1,"a":2}','[]']:
            file.write_text(raw)
            with self.assertRaises(ValueError):
                admission.approvals(file)

    def test_publisher(self):
        for url in ('https://invalid.example/','http://katsrin.com/','https://katsrin.com/x?token=secret',
                    'https://name@katsrin.com/x','https://katsrin.com/x#secret'):
            with self.assertRaises(ValueError):
                admission.public_url(url)

    @patch('workflow.impact.relationships',return_value=({}, {}, {'a':'A'}))
    def test_url_conflict_and_duplicate(self,_):
        for changes,key in [
            (dict(meta=dict(source_urls=['https://example.org/old'])),'revisions'),
            (dict(sha='a',actual='a'),'duplicates')]:
            row=dict(self.row,**changes)
            items,patches,_=workflow.plan(self.base,{'B':row},{'B':'addition'},{},[])
            item=next(x for x in items if x['doc']=='B')
            self.assertEqual((item[key],item['state'],item['review']),(['A'],'pending',None))
            self.assertFalse(patches)
        self.base['versions']['b']=dict(document_id='A',sha256='a')
        items,_,_=workflow.plan(self.base,{'A':self.row},{},{},[])
        self.assertEqual(items[0]['state'],'preserved')
        self.assertEqual(items[0]['replacement']['sha256'],'a')

    def test_unsupported_or_unverified(self):
        for proof,reason in [({},'independent'),({'format':'.xlsx'},'Unsupported'),
                             ({'admission_error':'date conflict'},'date conflict')]:
            r=admission.evaluate('B',dict(self.row,proof=proof),self.base,[])
            self.assertIn(reason,r['reason'])
            self.assertFalse(r['proposal'] or r['actions'] or any(r['permissions'].values()))
        with self.assertRaises(ValueError):
            admission.evaluate('B',dict(self.row,restricted=True),self.base,[])

    def test_metadata_only_even_with_machine_readable_pdf(self):
        import archive_pages
        from resident_catalog import ResidentCatalog
        import public_records
        import pymupdf
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((50,50),'UNAPPROVEDPASSAGE')
            body=pdf.tobytes()
        h=sha256(body).hexdigest()
        doc='doc-'+h[:20]
        with ZipFile(self.root/'official-sources.zip','x') as z:
            z.writestr(doc+'.pdf',body)
        with closing(sqlite3.connect(self.root/'corpus.sqlite3')) as db:
            db.executescript("""
              create table documents(id,municipality,source_path,sha256,media_type,retrieval_status,metadata_json);
              create table pages(document_id,page,raw_text);
            """)
            db.execute('insert into documents values(?,?,?,?,?,?,?)',
                       (doc,'Test',doc+'.pdf',h,'application/pdf',admission.STATUS,
                        inputs.encode(dict(catalog_title='בדיקה',catalog_date='1991-02-01'))))
            db.execute("insert into pages values(?,1,'')",(doc,))
            db.commit()
        cat=ResidentCatalog(self.root,self.root,'Test')
        self.assertEqual(cat.browse({})['total'],0)
        with self.assertRaises(KeyError):
            cat.view_source(doc)
        cat.preview={doc:h}
        with pymupdf.open(cat.view_source(doc)[0]) as pdf:
            self.assertIn('UNAPPROVEDPASSAGE',pdf[0].get_text())
        self.assertFalse(cat.eligible(doc,[1]))
        with self.assertRaises(KeyError):
            cat.source(doc)
        signature={k:inputs.sha(self.root/k) for k in ('corpus.sqlite3','official-sources.zip')}
        index=cat.research=SimpleNamespace(settings={'signature':signature},catalog=cat,versions={},
                        city='test',directory=SimpleNamespace(municipality='Test'))
        self.assertFalse(list(public_records.indexed_files(self.root,index,catalog_fields=True)))
        self.assertEqual(archive_pages.build(cat,signature,{doc:dict(mime='application/pdf',sha256=h)}),{})
        self.assertEqual(cat.browse(dict(q='UNAPPROVEDPASSAGE'))['total'],0)
        hit,=cat.browse(dict(q='בדיקה',date_from='1991-02-01',date_to='1991-02-01'))['results']
        self.assertEqual(hit['text_pages'],0)
        self.assertNotIn('snippet',hit)
        cat.preview={doc:'changed'}
        self.assertFalse(cat.browse({})['total'])
        with self.assertRaises(KeyError):
            cat.view_source(doc)

    def test_private_review_stale_and_prohibited_actions(self):
        data=dict(items=[dict(doc='B',review=dict(binding='k',actions=['request review','hold']))])
        with closing(workflow.database(self.root)) as db:
            db.execute("insert into scans(id,status,result) values(1,'complete',?)",(inputs.encode(data),))
            req=dict(doc='B',binding='k',scan=1,action='request review')
            for bad in [dict(binding='other'),dict(action='include'),dict(doc='C'),dict(scan=0)]:
                with self.assertRaises(ValueError):
                    workflow.record(db,dict(req,**bad))
            workflow.record(db,req)
            db.execute("insert into scans(id,status) values(2,'processing')")
            workflow.recover(db)
            with self.assertRaises(ValueError):
                workflow.record(db,req)
            self.assertEqual([x['action'] for x in workflow.history(db)['B']],['request review'])

    @patch('admission.inspect_pdf')
    @patch('admission.original')
    def test_independent_gates_and_revocation(self,*_):
        # Abstract unit-test identities only. No approval or decision is written.
        info=dict(url='test',pages=[1],meta=dict(catalog_title='title',catalog_date='1980-01-01'),review='test')
        row=dict(self.row,proof=dict(admission=info,receipt='test'))
        def assess(events):
            return admission.evaluate('B',row,self.base,events)
        self.assertNotIn('include',assess([])['actions'])
        self.base.update(approved={'B':'a'},approval_id='test')
        self.assertEqual(assess([])['approval'],'conflict')
        self.base['approved']['B']='b'
        eligible=assess([])
        self.assertEqual(eligible['stage'],'eligible')
        history=[dict(binding=eligible['binding'],action='include')]
        allowed=assess(history)
        self.assertEqual(allowed['stage'],'proposed')
        self.assertEqual({k for k,v in allowed['permissions'].items() if v},{'listing','original','metadata'})
        self.assertFalse(assess(history+[dict(history[0],action='hold')])['proposal'])
        row['reviews']=['changed']
        self.assertFalse(assess(history)['proposal'])
        del row['reviews']
        self.base['identity']='changed'
        self.assertFalse(assess(history)['proposal'])
        self.base['identity']='test'
        self.base['approved'].clear()
        self.assertFalse(assess(history)['proposal'])


class Run270(unittest.TestCase):
    def test_dispositions_and_evidence(self):
        base=edition.verify()
        rows,mapping,holds,_=inputs.observe(inputs.PACKAGE/'site/resident')
        items,patches,totals=workflow.plan(base,rows,{},rows,mapping['register'])
        selected=[x for x in items if x['run']==270]
        self.assertEqual(Counter((x['completion'],x['state']) for x in selected),{
            (False,'pending'):9,(False,'restricted'):18,(True,'pending'):5,
            (True,'restricted'):1,(True,'eligible'):29})
        self.assertEqual((len(patches),totals['versions'],totals['duplicate']),(29,69,25))
        self.assertEqual(sum(bool(x['replacement']) and x['state']=='preserved' for x in items),69)
        self.assertFalse(any(x['duplicates'] or x['revisions'] for x in selected))
        self.assertEqual(next(x for x in selected if x['item']==33696)['copies'],
                         ['doc-574e8000610649e0cf2e'])
        for x in selected:
            if x['state']=='pending':
                r=x['review']
                self.assertEqual(r['approval'],'missing')
                self.assertTrue(r['evidence']['title']['pages'] and r['evidence']['date']['pages'])
                self.assertEqual(set(r['actions']),{'request review','hold','approve','reject'})
                self.assertFalse(r['proposal'] or any(r['permissions'].values()))
                self.assertNotIn(x['doc'],base['catalogue'])
                if x['completion']:
                    self.assertEqual(x['fields'],['topics'])
                if r['metadata'].get('catalog_year_role')=='reporting':
                    self.assertNotIn('catalog_date',r['metadata'])
            if x['state']=='restricted':
                self.assertFalse(x['review'] or x['original'] or x['after'])
                self.assertNotIn(x['doc'],base['catalogue'])
        self.assertEqual(sum(x['run']==270 for x in holds),72)

    def test_conflicting_claim_and_missing_page(self):
        with inputs.ro(inputs.FILES[1]) as c,inputs.ro(inputs.FILES[2]) as runs:
            (doc,h,_),value=next((k,v) for k,v in inputs.receipts(c,runs).items() if v[0]==25432)
        with inputs.ro(inputs.FILES[0]) as db:
            meta=json.loads(db.execute('select metadata_json from documents where id=?',(doc,)).fetchone()[0])
        for mutation in ('value','evidence','sha'):
            proof=json.loads(value[4])['field_review']
            claim=proof['resolution']['claims']['title']
            if mutation=='sha':
                proof['capture']['sha256']='different'
            else:
                claim[mutation]='different' if mutation=='value' else {}
            with self.assertRaises(ValueError):
                admission.verified_fields(doc,h,meta,proof)


if __name__=='__main__':
    unittest.main()
