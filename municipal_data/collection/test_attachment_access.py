"""Offline tests for attachment responses and later recovery."""
import json
import time
import unittest
from contextlib import closing
from urllib.parse import urlencode
from unittest.mock import patch

import dashboard
import intake
import ledger as L
import runs
import scope
import test_collection
from test_collection import CITY, HOST, URL, fixture


FORM=b'''<!DOCTYPE html><html><title>Request the document</title>
<form method="post"><input type="hidden" name="form[original]">
<input name="contact" type="email" required><button>Request</button></form></html>'''
VIEWER=b'''<html><iframe src="/public/view"></iframe>
<form method="post"><input name="contact" type="email" required></form></html>'''


class AttachmentAccess(unittest.TestCase):
    def setUp(self):
        self.fixture=test_collection.Workflow()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.db=self.fixture.db
        self.arc=self.fixture.arc
        self.source=self.fixture.route('file',URL)
        self.final='https://example.test/request?'+urlencode({'original':URL})

    def response(self,row,raw,final=None,media='text/html'):
        return raw,dict(final_url=final or row['url'],request_url=row['url'],http_status=200,
                        media=media,authentication='none',etag='sample')

    def poll(self,raw,final=None,media='text/html'):
        return intake.poll(self.db,L.get(self.db,'sources',self.source),
                           lambda row,hosts:self.response(row,raw,final,media))

    def test_request_form_is_not_an_original_and_recovers_later(self):
        result=self.poll(FORM,self.final)
        self.assertIn('unavailable',result)
        self.assertFalse(self.db.execute('SELECT 1 FROM items').fetchone())
        row=L.get(self.db,'sources',self.source)
        self.assertEqual((row['status'],row['attempts'],row['sha'],row['etag']),('ready',1,None,None))
        self.assertGreater(row['due'],time.time()+29*intake.DAY)
        saved=json.loads(self.db.execute("SELECT info FROM events WHERE action='checked'").fetchone()[0])
        self.assertEqual(L.Path(saved['receipt']['path']).read_bytes(),FORM)
        self.assertEqual(saved['receipt']['sha256'],L.sha(FORM))
        spec=dict(city=CITY,mode='refresh',undated=True,articles=False,families=[],types=[],
                  exclude=[],topics=[],lanes=['file'])
        self.assertEqual(scope.file_decision(self.db,self.arc,row,spec,{2025},{},time.time()),'retry')
        self.assertTrue(intake.unavailable_source(self.db,self.source))
        # A later public delivery is an initial document, not an updated form.
        outcome=self.poll(fixture(),media='application/pdf')
        self.assertEqual(outcome['step'],'process')
        self.assertFalse(outcome.get('updated'))
        self.assertFalse(intake.unavailable_source(self.db,self.source))
        self.assertIsNotNone(self.db.execute("SELECT resolved FROM issues WHERE entity='source'").fetchone()[0])
        self.assertTrue(scope.known_url(self.db,self.arc,CITY,URL))

    def test_viewer_and_unrelated_contact_forms_remain_inspectable(self):
        for raw,final in [(VIEWER,self.final),(FORM,'https://example.test/contact'),
                          (FORM,self.final.replace('a.pdf','other.pdf'))]:
            row=L.get(self.db,'sources',self.source)
            self.assertFalse(intake.request_form(row,*self.response(row,raw,final)))
        result=self.poll(VIEWER,self.final)
        self.assertEqual(result['step'],'inspect')
        self.assertTrue(result['attachment_page'])
        self.assertFalse(scope.known_url(self.db,self.arc,CITY,URL))
        self.assertEqual(self.db.execute("SELECT count(*) FROM items WHERE "+dashboard.STAGES['downloaded']).fetchone()[0],0)
        self.assertEqual(self.poll(fixture(),media='application/pdf')['step'],'process')

    def test_form_after_document_keeps_original_digest_and_validator(self):
        first=self.poll(fixture(),media='application/pdf')
        before=L.get(self.db,'sources',self.source)
        result=self.poll(FORM,self.final)
        self.assertIn('unavailable',result)
        after=L.get(self.db,'sources',self.source)
        self.assertEqual((after['sha'],after['etag']),(before['sha'],before['etag']))
        self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],1)
        self.assertEqual(L.get(self.db,'items',first['item'])['step'],'process')

    def test_mislabelled_pdf_remains_a_document(self):
        result=self.poll(fixture(),media='text/html')
        self.assertEqual(result['step'],'process')
        self.assertEqual(L.get(self.db,'items',result['item'])['media'],'application/pdf')

    def test_prior_unavailable_link_prevents_sufficient_coverage(self):
        self.poll(FORM,self.final)
        runs.Manager()
        spec=scope.validate(self.db,dict(city=CITY,mode='new',start=2025,end=2025,undated=True))
        with closing(runs.database()) as control:
            evidence=runs.exploration.coverage(control,self.db,dict(id=99,spec=spec),[])
        self.assertEqual(evidence['unavailableLinks'],1)
        # Even if the archive contains some material for every year, the known
        # missing source remains a coverage issue.
        evidence['archive']=[dict(year=2025,types={'minutes':1})]
        evidence.update(limited=False,pages=[dict(id=10)])
        outcome=runs.exploration.assessment(dict(coverage=evidence,coverage_gaps=[]),
            dict(sufficient=True,reason='Checked the index',routes=[],evidence_ids=[10]))
        self.assertFalse(outcome['sufficient'])
        self.assertTrue(any('publisher request' in i for i in outcome['issues']))

    def test_collection_records_unavailable_and_continues_other_files(self):
        second=self.fixture.route('file','https://example.test/good.pdf')
        manager=runs.Manager()
        with closing(runs.database()) as control:
            run=manager.command(self.db,dict(action='start',allowStore=True,
                spec=dict(city=CITY,lanes=['file'],workflow='complete',undated=True)))['id']
            def receive(row,hosts):
                return (self.response(row,FORM,self.final) if row['id']==self.source
                        else self.response(row,fixture(),media='application/pdf'))
            with patch.object(intake,'fetch',side_effect=receive) as fetch:
                for _ in range(8):
                    if not manager.tick(control):
                        break
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(control.execute("SELECT status FROM steps WHERE ref=? AND lane='file'",(self.source,)).fetchone()[0],'error')
            self.assertEqual(control.execute("SELECT status FROM steps WHERE ref=? AND lane='file'",(second,)).fetchone()[0],'ok')
            stats=runs.batch_progress(control,run)
            self.assertEqual((stats['files'],stats['errors']),(1,1))
            job=runs.activity(control,ident=run)['runs'][0]
            self.assertEqual(job['results']['deliveries'],1)
            self.assertEqual(job['completion'],'Finished with gaps')

    def test_legacy_capture_reconciled_once_and_history_counts_real_documents(self):
        row=L.get(self.db,'sources',self.source)
        # Reproduce the earlier collector, which recorded the form as an item.
        raw,receipt=self.response(row,FORM,self.final)
        with L.worker_write(self.db):
            old=intake.record_response(self.db,row,(raw,receipt),[HOST],False,30*intake.DAY,form=False)
        self.assertEqual(old['step'],'inspect')
        runs.Manager()
        with closing(runs.database()) as control:
            control.execute("INSERT INTO batches VALUES(1,1)")
            runs.log(control,{'id':1,'pass':1},'file',self.source,'Old response','ok',
                     dict(item=old['item'],step='inspect'))
            self.assertEqual(runs.history_files(control,1),{})
            stats=runs.batch_progress(control,1)
            self.assertEqual((stats['files'],stats['errors']),(0,1))
        self.assertEqual(intake.reconcile_request_forms(self.db),1)
        self.assertEqual(intake.reconcile_request_forms(self.db),0)
        self.assertTrue(intake.unavailable_source(self.db,self.source))
        self.assertFalse(scope.known_url(self.db,self.arc,CITY,URL))
        self.assertEqual(L.original(L.get(self.db,'items',old['item'])).read_bytes(),FORM)
        self.assertEqual(self.poll(fixture(),media='application/pdf')['step'],'process')
