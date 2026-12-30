"""Guarded redirect fixtures use the real request handler, SQLite and register parser."""
from contextlib import closing
from email.message import Message
from io import BytesIO
import json
from unittest import TestCase
from unittest.mock import patch

import attribution
import collect
import delegated_storage as storage
import intake
import ledger as L
import process
import test_collection as T
from batch_candidate import approval, evidence, workflow

ROOT='https://files.example.net/tenant/'
TARGET=ROOT+'one.pdf'
REGISTER=b'<a href="/files/a.pdf?v=2">a</a><a href="/files/b.pdf">b</a>'
EVIDENCE='Registry of public storage objects, independently verified tenant directory'


class StorageTest(TestCase):
    def setUp(self):
        case=T.Workflow()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.case=case
        self.db=case.db
        self.register=case.route('register','https://example.test/index')
        case.poll(self.register,REGISTER,'text/html')
        self.a,self.b=[r[0] for r in self.db.execute("select id from sources where kind='file' order by id")]
        self.raw=T.fixture()
        self.address='8.8.8.8'

    def poll(self,i,*urls,data=None):
        self.followed=[]
        class Reply(BytesIO):
            headers=Message()
            status=200
            def geturl(inner):
                return inner.url
        def opener(guard):
            class Opener:
                def open(inner,req,timeout):
                    for target in urls:
                        req=guard().redirect_request(req,None,302,'Found',{},target)
                        self.followed.append(req.full_url)
                    out=Reply(self.raw if data is None else data)
                    out.headers['Content-Type']='application/pdf'
                    out.url=req.full_url
                    return out
            return Opener()
        def lookup(host,*args,**kwargs):
            return [(None,None,None,None,(self.address if host=='files.example.net' else '8.8.8.8',443))]
        with patch.object(intake,'build_opener',opener),patch.object(intake.socket,'getaddrinfo',lookup):
            return collect.do_work(self.db,'poll',L.get(self.db,'sources',i))

    def approve(self,scope=ROOT,target=TARGET):
        self.assertIn('storage_pending',self.poll(self.a,target))
        self.assertEqual(self.followed,[])
        storage.approve(self.db,self.a,scope,EVIDENCE)

    def test_hold_is_local_and_exact(self):
        self.assertIn('storage_pending',self.poll(self.a,TARGET))
        self.assertEqual(collect.schedule(self.db,'file',T.CITY)['id'],self.b)
        self.assertEqual(self.poll(self.b)['step'],'process')
        self.assertIsNotNone(attribution.publisher(self.db,L.get(self.db,'items',1)))
        for invalid in ['https://files.example.net/',ROOT+'other.pdf','https://other.test/tenant/']:
            with self.assertRaises(ValueError):
                storage.approve(self.db,self.a,invalid,EVIDENCE)
        storage.approve(self.db,self.a,TARGET,EVIDENCE)
        self.assertIn('storage_pending',self.poll(self.a,ROOT+'other.pdf'))
        self.assertFalse(self.followed)

    def test_reuse_duplicate_edition_and_restart(self):
        self.approve()
        self.assertEqual(self.poll(self.a,'https://example.test/file',TARGET,ROOT+'two.pdf')['item'],1)
        self.assertEqual(self.poll(self.b,ROOT+'three.pdf')['same_bytes'],1)
        self.assertTrue(self.poll(self.a,TARGET)['unchanged'])
        item=L.get(self.db,'items',1)
        with closing(L.ledger('ro')) as db:
            r=process.capture(db,item)
            self.assertEqual(r['request_url'],T.URL+'?v=2')
            self.assertEqual(len(r['redirects']),3)
            self.assertEqual(attribution.publisher(db,item)['file'],T.URL)
        self.assertEqual(self.poll(self.a,TARGET,data=self.raw+b' ')['step'],'inspect')
        self.assertEqual(L.digest(item['path']),item['sha'])
        self.assertEqual(self.db.execute('select count(*) from items').fetchone()[0],2)

    def test_hop_checks_and_interruption(self):
        self.approve()
        for target in ['http://files.example.net/tenant/a','https://x@files.example.net/tenant/a',
                       ROOT+'../x',ROOT+'%2e%2e/x',ROOT+'%252fsecret',ROOT+'a;b',
                       'https://files.example.net:9999/tenant/a']:
            with self.assertRaises(ValueError):
                self.poll(self.a,TARGET,target)
            self.assertEqual(self.followed,[TARGET])
            with self.db:
                self.db.execute("update sources set status='ready',attempts=0 where id=?",(self.a,))
        self.address='127.0.0.1'
        with self.assertRaisesRegex(ValueError,'public Internet'):
            self.poll(self.a,TARGET)
        self.assertFalse(self.followed)
        self.address='8.8.8.8'
        with patch.object(intake,'delivery',side_effect=OSError('interrupted')),self.assertRaises(OSError):
            self.poll(self.a,TARGET)
        self.assertFalse(self.db.execute('select 1 from items').fetchone())
        self.assertEqual(self.poll(self.a,TARGET)['item'],1)

    def test_unapproved_second_hop(self):
        self.approve()
        for url in ('https://files.example.net/tenant-other/file.pdf','https://files.example.net.evil.test/tenant/a'):
            i=self.a if url.endswith('pdf') else self.b
            self.assertIn('storage_pending',self.poll(i,TARGET,url))
            self.assertEqual(self.followed,[TARGET])

    def test_missing_register_or_open_redirect(self):
        self.approve()
        i=self.case.route('file','https://example.test/go?target=external')
        self.assertIn('storage_pending',self.poll(i,TARGET))
        self.assertEqual(self.followed,[])
        with self.assertRaisesRegex(ValueError,'register link'):
            storage.approve(self.db,i,TARGET,EVIDENCE)

    def test_altered_grant_blocks_before_following(self):
        self.approve()
        with self.db:
            self.db.execute("update events set info=json_set(info,'$.scope','https://files.example.net/') where entity='storage'")
        with self.assertRaisesRegex(ValueError,'permission changed'):
            self.poll(self.a,'https://files.example.net/unrelated.pdf')
        self.assertFalse(self.followed)

    def test_another_city_cannot_inherit_or_approve_overlap(self):
        self.approve()
        with self.db:
            self.db.execute("insert into authorities values('Other',2,'','https://other.test',?,'{}',0,0)",
                            (L.encode(['other.test']),))
            n=L.add_source(self.db,'Other','register','https://other.test/meetings','',[],[],'fixture',{},['other.test'])
        self.case.poll(n,REGISTER,'text/html')
        self.assertIn('storage_pending',self.poll(n+1,TARGET))
        with self.assertRaisesRegex(ValueError,'another municipality'):
            storage.approve(self.db,n+1,TARGET,EVIDENCE)

    def test_query_redaction_and_changed_query(self):
        target=TARGET+'?signature=secret'
        self.approve(TARGET,target)
        self.poll(self.a,target)
        item=L.get(self.db,'items',1)
        self.assertNotIn('secret',L.encode(process.capture(self.db,item)))
        self.assertNotIn('secret',L.encode(evidence.origin(1)[1]))
        self.assertIn('storage_pending',self.poll(self.b,TARGET+'?signature=changed'))
        self.assertNotIn('secret',str(self.db.execute('select group_concat(info) from events').fetchone()[0]))

    def test_revalidate_before_work_and_recovery(self):
        self.approve()
        self.poll(self.a,TARGET)
        item=L.get(self.db,'items',1)
        process.process(self.db,item)
        item=L.get(self.db,'items',1)
        packet=dict(bound=evidence.origin(1)[1],revision=evidence.REVISION)
        workflow.recheck(packet)
        import sqlite3
        self.saved=sqlite3.connect(":memory:")
        self.addCleanup(self.saved.close)
        self.db.backup(self.saved)
        for update in [
            "update links set proof=json_set(proof,'$.capture.redirects[0].status',307)",
            "update links set proof=json_set(json_remove(proof,'$.capture.listing','$.capture.redirects'),'$.capture.final_url',url)",
            "update sources set proof=json_set(proof,'$.pointer.source_byte_offset',33) where kind='file'",
            "delete from events where entity='storage'",
            "delete from events where action='checked' and ref=1",
            "update links set proof=json_set(proof,'$.capture.observed_at','old')"]:
            self.db.execute(update)
            self.db.commit()
            self.assertIsNone(attribution.publisher(self.db,item))
            with self.assertRaises(ValueError):
                workflow.recheck(packet)
            # Both a new proposal and approval recovery must fail before even
            # consulting a worker for classification judgments.
            for retry in (False,True):
                with self.assertRaises(ValueError):
                    approval.proposal(self.db,item,None,index=True,approved=retry)
            # Restore the disposable ledger snapshot before the next independent mutation.
            self.restore()

    def restore(self):
        self.saved.backup(self.db)

    def test_register_subdomain_and_recovery(self):
        url='https://api.example.test//media/meeting.pdf'
        self.case.poll(self.register,('<a href="'+url+'">Meeting</a>'
            '<a href="https://api.example.test.evil.test/x.pdf">Other</a>'
            '<a href="https://api.example.test/%2e%2e/x.pdf">Traversal</a>'
            '<a href="http://api.example.test/x.pdf">Plain HTTP</a>').encode(),'text/html')
        i=self.db.execute('SELECT id FROM sources WHERE url=?',(url,)).fetchone()[0]
        self.assertEqual(L.get(self.db,'sources',i)['status'],'ready')
        self.assertEqual(self.db.execute("SELECT count(*) FROM sources WHERE status='check'").fetchone()[0],3)
        with self.db:
            self.db.execute("UPDATE sources SET status='check' WHERE id=?",(i,))
        self.assertEqual(storage.recover(self.db),1)
        self.assertEqual(storage.recover(self.db),0)
        self.assertEqual(self.poll(i)['step'],'process')
        item=L.get(self.db,'items',1)
        self.assertEqual(attribution.publisher(self.db,item)['file'],url)
        self.assertEqual(evidence.origin(1)[1]['url'],url)
        with self.db:
            self.db.execute("UPDATE sources SET proof=json_set(proof,'$.pointer.ordinal',999) WHERE id=?",(i,))
        self.assertIsNone(attribution.publisher(self.db,item))
        with self.assertRaises(ValueError):
            self.poll(i)

    def test_object_storage_exact_link_and_private_destination(self):
        url='https://bucket.s3.eu-west-1.amazonaws.com/files/council.pdf'
        self.case.poll(self.register,('<a href="'+url+'">Council</a>').encode(),'text/html')
        i=self.db.execute('SELECT id FROM sources WHERE url=?',(url,)).fetchone()[0]
        with patch.object(intake.socket,'getaddrinfo',return_value=[(None,None,None,None,('127.0.0.1',443))]):
            with self.assertRaisesRegex(ValueError,'public Internet'):
                intake.poll(self.db,L.get(self.db,'sources',i))
        self.assertEqual(self.poll(i)['step'],'process')
        self.assertEqual(self.poll(self.a,url+'?signature=secret',data=self.raw+b' ')['step'],'process')
        capture=process.capture(self.db,L.get(self.db,'items',2))
        self.assertNotIn('secret',L.encode(capture))
        self.assertTrue(attribution.publisher(self.db,L.get(self.db,'items',2)))

    def test_existing_directory_recovers_only_covered_pending_links(self):
        for i,name in [(self.a,'one'),(self.b,'two')]:
            self.assertIn('storage_pending',self.poll(i,ROOT+name+'.pdf'))
        storage.approve(self.db,self.a,ROOT,EVIDENCE)
        self.assertEqual(L.get(self.db,'sources',self.b)['status'],'ready')
        self.assertEqual(self.poll(self.b,ROOT+'two.pdf')['step'],'process')

    def test_no_automatic_redirect_through_unknown_or_conflicting_sources(self):
        url='https://bucket.s3.amazonaws.com/council.pdf'
        self.case.poll(self.register,b'<a href="/file.pdf?target=other">Other</a>','text/html')
        i=self.db.execute("SELECT id FROM sources WHERE url LIKE '%?target=other'").fetchone()[0]
        self.assertIn('storage_pending',self.poll(i,url))
        self.assertEqual(self.followed,[])
        with self.db:
            self.db.execute("insert into authorities values('Other',2,'','https://api.example.test',?,'{}',0,0)",
                            (L.encode(['api.example.test']),))
        self.assertIn('storage_pending',self.poll(self.a,'https://api.example.test/council.pdf'))
        self.assertEqual(self.followed,[])
        self.assertEqual(storage.recover(self.db),0)
