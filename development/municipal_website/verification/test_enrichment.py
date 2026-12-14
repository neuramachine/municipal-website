"""Offline synthetic contract tests. No API key, live labels or running model required."""
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import enrich_batch as batch
import enrichment as e
import enrichment_review as review
import official_pages
from reviewed_search import ReviewedSearch

WORDING = dict(questions=['מה הוחלט בעניין הגשר?', 'מה תוכנן במעבר?'],aliases=['שיפוץ הגשר'],ambiguous=False)
LIMIT = Decimal(20)


class FakeAPI:
    def __init__(self):
        self.sent = []
        self.lines_out = []
        self.status = 'completed'
        self.number = 0

    def upload(self, data):
        self.sent = [json.loads(line) for line in data.splitlines()]
        return 'file-input'

    def create(self, upload):
        self.number += 1
        return 'batch_'+str(self.number)

    def get(self, remote):
        return dict(status=self.status,input_file_id='file-input',id=remote,output_file_id='file-output')

    def respond(self, data):
        self.lines_out = []
        for req in reversed(self.sent):
            body = dict(status='completed',model=req['body']['model'],
                        usage=dict(input_tokens=100,output_tokens=60),
                        output=[dict(type='message',content=[dict(type='output_text',text=e.encode(data))])])
            self.lines_out.append(dict(custom_id=req['custom_id'],response=dict(status_code=200,body=body)))

    def lines(self, name):
        return self.lines_out


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.src = self.path/'base'
        self.archive = self.path/'original.zip'
        self.output = self.path/'enriched'
        self.settings = dict(city='c',signature={'city':'c'},counts={'source':1})
        self.api = FakeAPI()
        raw = b'synthetic test bytes'
        with ZipFile(self.archive,'w') as z:
            z.writestr('doc.pdf',raw)
        self.sha = sha256(raw).hexdigest()
        with closing(sqlite3.connect(self.src)) as db:
            db.executescript("""CREATE TABLE settings(data);
                CREATE TABLE items(kind,id,title,body,details); CREATE TABLE documents(id,sha,metadata);""")
            db.execute('INSERT INTO settings VALUES(?)',(e.encode(self.settings),))
            db.execute("INSERT INTO documents VALUES(?,?,?)",('doc',self.sha,'{}'))
            meta = dict(doc='doc',pages=[1],unit='text',sha=self.sha,web=False)
            db.execute("INSERT INTO items VALUES('source','s','title','confidential raw',?)",(e.encode(meta),))
            m = dict(id='d',municipality_id='c',review_status='independently_reviewed_codex',
                     subject='Bridge',document_id='citizen-document:'+self.sha,summary='private answer')
            data = dict(links=[['doc',[1]]],metadata=m)
            db.execute("INSERT INTO items VALUES('decision','d','Bridge','private',?)",(e.encode(data),))
            db.commit()
        self.open()

    def open(self,folder=None,web=None):
        self.db = e.connect(self.src,self.path/'state',folder=folder,web_records=web)
        self.addCleanup(self.db.close)
        self.key = next(iter(self.db.execute('SELECT k FROM active')),[None])[0]

    def submit(self,stage='wording'):
        return batch.submit(self.db,self.api,stage,False,10,LIMIT)['job']

    def run_stage(self,stage,data):
        job = self.submit(stage)
        self.api.respond(data)
        return batch.collect(self.db,self.api,job)

    def packet(self):
        path = self.path/'packet'
        review.packet(self.db,self.archive,path,1)
        item = json.loads(path.read_text())
        return dict(k=self.key,packet_hash=item['packet_hash'],reviewer='fixture',approved=True,
                    source_checked=True,independent_codex=True,visual_checked=True,
                    reason='test fixture',reference='p1',uncertainty='none')

    def runtime(self):
        with closing(sqlite3.connect(self.src)) as base:
            return ReviewedSearch(self.output,base,self.settings)

    def test_plan_and_gates(self):
        data,items = batch.plan(self.db,'wording',False,100,LIMIT)
        self.assertEqual(list(items),[self.key])
        req = json.loads(data)
        self.assertEqual(req['url'],'/v1/responses')
        self.assertTrue(req['body']['text']['format']['strict'])
        self.assertEqual(json.loads(req['body']['input']),dict(subject='Bridge',question=''))
        self.assertFalse(batch.plan(self.db,'wording',False,1,Decimal('0.00001'))[1])
        self.assertFalse(batch.plan(self.db,'resolve',False,1,LIMIT)[1])
        with self.assertRaises(ValueError):
            batch.plan(self.db,'wording',True,1,LIMIT)
        self.assertEqual(e.exposure(self.db),0)

    def test_no_duplicate_questions(self):
        self.db.close()
        with closing(sqlite3.connect(self.src)) as base:
            for kind,key,meta in [('event','e',dict(record='d')),('question','q',{}),
                                  ('part','p',dict(parent='q',refs=['e']))]:
                base.execute("INSERT INTO items VALUES(?,?,?,'',?)",
                             (kind,key,'Which bridge?',e.encode(dict(metadata=meta))))
            base.commit()
        self.open()
        self.assertFalse(batch.plan(self.db,'wording',False,1,LIMIT)[1])
        self.assertEqual(e.inventory(self.db)['existing_direct_questions'],1)

    def test_reviewed_integration_and_reuse(self):
        self.run_stage('wording',WORDING)
        before = review.build(self.db,self.path/'before')
        self.assertEqual(before['approved_new_wording'],0)
        record = self.packet()
        for changes in [dict(visual_checked=False),dict(independent_codex=False),dict(packet_hash='other')]:
            with self.assertRaises(ValueError):
                review.record(self.db,[dict(record,**changes)])
        review.record(self.db,[record])
        self.assertEqual(review.build(self.db,self.output)['approved_new_wording'],1)
        self.db.close()
        self.open()
        for stage in e.STAGES:
            self.assertFalse(batch.plan(self.db,stage,True,100,LIMIT)[1])
        scores = [0.,0.]
        self.runtime().boost('שיפוץ הגשר',[],scores)
        self.assertEqual(scores,[.18,.18])
        with self.assertRaises(ValueError):
            review.build(self.db,self.output)

    def test_desk(self):
        self.db.close()
        with closing(sqlite3.connect(self.src)) as base:
            base.execute("DELETE FROM items WHERE kind='decision'")
            base.commit()
        key = e.digest(['c',self.sha])[:24]
        item = dict(title='Bridge',type='approved',question='Which supplier?',topics=['funding'],
                    proof=[dict(page=1,quote='Original 001')],gaps=['unknown delivery'],
                    facts=[dict(proof=0,kind='identifier',value='001')])
        doc = dict(document='doc',sha256=self.sha,municipality='c',
                   records=[dict(id=key+'-1',sequence=1,**item)])
        for name,data in [('issues',[]),('decisions',[doc,dict(doc,municipality='other')]),
                          ('audit',dict(errors=[])),('resolutions',[dict(key=key,unit=1,phase='item',
                                                                   result='corrected',initial_token='a',independent_token='b',final=item)])]:
            (self.path/(name+'.json')).write_text(e.encode(data))
        self.open(self.path)
        self.assertEqual(e.inventory(self.db)['excluded'],dict(other_city=1))
        self.assertEqual(review.build(self.db,self.output)['upstream_sightings'],1)
        self.db.close()
        (self.path/'issues.json').write_text(e.encode([dict(key=key,blocking=True,closed=None)]))
        self.open(self.path)
        self.assertEqual(e.inventory(self.db)['excluded']['unverified'],1)

    def test_official_web(self):
        self.db.close()
        with closing(sqlite3.connect(self.src)) as base:
            base.execute("DELETE FROM items WHERE kind='decision'")
            base.execute('UPDATE documents SET metadata=?',(e.encode(dict(source_capture_type='official_web_page')),))
            base.execute("""UPDATE items SET details=json_set(details,'$.web',1), body='Jane Doe Director'""")
            base.commit()
        self.open()
        self.assertEqual(e.inventory(self.db)['records_by_origin'],{'official_web':1})
        self.db.close()
        web = self.path/'web'
        item = dict(quote='Jane Doe Director',queries=['Who is the director?'],doc='doc',page=1,
                    sha=self.sha,status='confirmed',checked='2026-01-01',independent='fixture',
                    reference='p1',reason='synthetic')
        web.write_text(e.encode(dict(city='c',records=[item])))
        self.open(web=web)
        self.assertFalse(batch.plan(self.db,'wording',False,10,LIMIT)[1])
        review.build(self.db,self.output)
        pointers = self.runtime().pointers
        source = self.path/'doc'
        source.write_bytes(b'synthetic test bytes')
        catalog = SimpleNamespace(source=lambda doc:(source,None,self.sha),rows={'doc':{'title':'Directory'}})
        def lookup(q):
            return official_pages.lookup(pointers,q,{'town'},catalog)
        self.assertEqual(lookup('Who is the director town?')[0]['body'],item['quote'])
        for query in ['Who is the director in 2019?', 'Who is the director elsewhere?', 'Who is the deputy director?']:
            self.assertIsNone(lookup(query))
        source.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            lookup('Who is the director?')
        pointers['who is the director'].append(('doc',self.sha,1,'Other Director'))
        self.assertEqual(lookup('Who is the director?'),[])

    def test_related_web_excerpt_is_not_an_automatic_answer(self):
        row = ('doc',self.sha,1,'Jane Doe Director')
        pointers = {'who is the city director':[row]}
        self.assertIsNone(official_pages.lookup(pointers,'Who serves as city director?',[],None))
        self.assertEqual(list(official_pages.related(pointers,{'serves','city','director'})),[row])
        self.assertFalse(list(official_pages.related(pointers,{'city','engineer'})))
        pointers['who is the city director'].append(('doc',self.sha,1,'Alex Director'))
        self.assertFalse(list(official_pages.related(pointers,{'serves','city','director'})))

    def test_ambiguity(self):
        unclear = dict(questions=[],aliases=[],ambiguous=True)
        self.run_stage('wording',unclear)
        self.run_stage('resolve',unclear)
        self.assertEqual(self.api.sent[0]['body']['model'],e.TERRA)
        self.assertFalse(e.selected(self.db,self.key))
        self.assertFalse(batch.plan(self.db,'resolve',False,1,LIMIT)[1])

    def test_stale_source(self):
        review.build(self.db,self.output)
        self.db.close()
        with closing(sqlite3.connect(self.src)) as base:
            base.execute("UPDATE items SET details=json_set(details,'$.pages[0]',2) WHERE kind='source'")
            base.commit()
        with self.assertRaises(ValueError):
            self.runtime()

    def test_recovery(self):
        with patch.object(self.api,'create',side_effect=TimeoutError),self.assertRaises(TimeoutError):
            self.submit()
        self.db.close()
        self.open()
        with self.assertRaises(ValueError):
            self.submit()
        batch.reconcile(self.db,1,self.api,'batch_found')
        self.api.respond(WORDING)
        self.api.status = 'in_progress'
        self.assertEqual(batch.collect(self.db,self.api,1)['status'],'in_progress')
        self.api.status = 'completed'
        batch.collect(self.db,self.api,1)
        self.assertEqual(e.exposure(self.db),20000)
        with self.assertRaises(ValueError):
            batch.collect(self.db,self.api,1)

    def test_batch_identity_and_expiry(self):
        job = self.submit()
        self.api.respond(WORDING)
        self.api.lines_out *= 2
        with self.assertRaises(ValueError):
            batch.collect(self.db,self.api,job)
        self.api.lines_out = [dict(custom_id='foreign')]
        with self.assertRaises(ValueError):
            batch.collect(self.db,self.api,job)
        self.api.lines_out = []
        self.api.status='expired'
        self.assertEqual(batch.collect(self.db,self.api,job)['outcomes'],{'missing result':1})
        first = e.exposure(self.db)
        batch.retry(self.db,job)
        second = self.submit()
        batch.collect(self.db,self.api,second)
        self.assertEqual(e.exposure(self.db),first*2)
        with self.assertRaises(ValueError):
            batch.retry(self.db,second)

    def test_incomplete_and_refusal(self):
        self.api.sent = [e.request(self.key,'wording',{})[0]]
        for reason in ('incomplete','refusal','wrong_model'):
            self.api.respond(WORDING)
            raw = self.api.lines_out[0]
            body = raw['response']['body']
            if reason=='incomplete':
                body['status']='incomplete'
            elif reason=='refusal':
                body['output'][0]['content']=[dict(type='refusal')]
            else:
                body['model']='unknown'
            self.assertIsNone(batch.decode(self.db,self.key,'wording',raw,200000)[0])

    def test_invalid_wording(self):
        self.run_stage('wording',dict(WORDING,aliases=['סכום 555']))
        self.assertTrue(batch.plan(self.db,'resolve',False,1,LIMIT)[1])


if __name__=='__main__':
    unittest.main()
