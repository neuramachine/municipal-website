"""Only synthetic originals, mocked Responses requests and a disposable archive."""
from contextlib import closing
import json
from pathlib import Path
import unittest
from zipfile import ZipFile
from unittest.mock import patch

import dashboard
import ledger as L
import process
import reader
import review
import review_model
import review_source
import runs
import scope
import sections
import test_collection as fixture
import verification

class AdvancedReview(unittest.TestCase):
    def setUp(self):
        f=fixture.Workflow()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.f=f
        self.db=f.db
        self.ident=f.poll(f.route('file',fixture.URL),fixture.fixture())['item']
        process.process(f.db,L.get(f.db,'items',self.ident))
        self.item=L.get(f.db,'items',self.ident)
        self.manager=runs.Manager()
        self.addCleanup(self.manager.shutdown)
        self.args=dict(action='verify',items=[dict(id=self.ident,revision=self.item['revision'])],
                       apiKey='sk-'+'test'*6,grantUntil='2099-01-01',limitCents=240,availableCents=240,
                       shareOriginals=True,allowStore=True,allowAPI=True,model='gpt-5.4',effort='high')
        self.requests={}
        self.overrides={}
        self.stop=False
        mock=patch('review_model.HTTPSConnection')
        self.http=mock.start().return_value
        self.addCleanup(mock.stop)
        self.response=self.http.getresponse.return_value
        self.response.status=200
        self.response.read.side_effect=self.answer

    def answer(self,size):
        body=json.loads(self.http.request.call_args.kwargs['body'])
        step=body['text']['format']['name'].removeprefix('review_')
        self.requests[step]=body
        if self.stop:
            self.manager.command(self.db,dict(action='stopVerification'))
        answer=dict(reason='Printed decision',evidence='Page 1, vote 7 to 1',all_pages_inspected=True,
                    page_checks=[dict(page=1,observation='Quorum and vote'),dict(page=2,observation='Library hours')])
        if step in ('initial','independent'):
            answer.update(decision='retain',uncertainty='',municipality=fixture.CITY,publisher=fixture.CITY,
                          relationship='municipal',title=fixture.TITLE,role='minutes',topics=['library'],
                          dates=[dict(field='meeting',value='2025-06-12')],year_field='meeting',
                          coverage=[dict(kind='council',date_field='meeting',evidence='p1, quorum confirmed')])
            if step=='initial':
                answer.update(excerpts=[dict(section='1',first_line=1,last_line=3)])
            else:
                answer.update(source_only=True)
        elif step=='adjudicate':
            answer.update(choose='independent')
        else:
            answer.update(accept=True,observations=[dict(section='1',observation='Vote and quorum on p1')])
        answer.update(self.overrides.get(step,{}))
        return L.encode(dict(model=body['model']+'-'+review_model.SNAPSHOTS[body['model']],status='completed',id='fixture-'+step,
               output=[dict(type='message',content=[dict(type='output_text',text=L.encode(answer))])],
               usage=dict(input_tokens=50,output_tokens=10))).encode()

    def finish(self,state):
        self.manager.command(self.db,self.args)
        self.manager.verifier.thread.join(20)
        self.assertFalse(self.manager.verifier.busy())
        with closing(runs.database()) as control:
            job=verification.status(control)['jobs'][0]
        self.assertEqual(job['status'],state,job)
        self.assertIsNone(L.get(self.db,'items',self.ident)['owner'])
        if state!='stored':
            self.assertEqual(self.f.arc.execute('SELECT count(*) FROM documents').fetchone()[0],0)
        return job

    def sectional_run(self,budget=240,*,capped_fixture=False,**options):
        spec=dict(city=fixture.CITY,workflow='complete',lanes=['classify'],undated=True,sectional=True,
                  classModel='gpt-5.4-mini',classEffort='medium',grantUntil='2099-01-01',budgetCents=budget)
        spec.update(options)
        args=dict(action='start',spec=spec,allowAPI=True,availableCents=budget,apiKey=self.args['apiKey'])
        ident=self.manager.command(self.db,dict(args,shareOriginals=True,allowStore=not spec.get('reviewBeforeMerge')))['id']
        with closing(runs.database()) as db:
            if capped_fixture:
                with db:
                    db.execute("DELETE FROM desk_settings WHERE name=?",(f'unlimited-classification-{ident}',))
            for _ in range(2):
                self.manager.tick(db)
            return runs.activity(db,ident=ident)['runs'][0]

    def legacy(self):
        self.finish('stored')
        meta=self.metadata()
        del meta['source_topics']
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(meta),))
        self.http.reset_mock()
        return meta

    def metadata(self):
        return json.loads(self.f.arc.execute('SELECT metadata_json FROM documents').fetchone()[0])

    def topic_response(self,body,key,usage):
        content=body['input'][0]['content']
        name=body['text']['format']['name']
        if name=='topics_independent':
            self.assertTrue(content[0]['text'].startswith('Original page'))
        n=int(content[-2]['text'].split()[-1])
        quote='Library hours' if n==2 else 'open the library'
        answer=dict(page_checks=[dict(page=n,observation=quote)],all_pages_inspected=True,
                    evidence=quote,reason='Printed on page')
        if name=='topics_adjudicate':
            answer['choose']='independent'
        else:
            label='opening times' if n==2 and name=='topics_initial' else 'library'
            answer.update(certain=True,topics=[dict(label=label,page=n,quote=quote)])
        usage(50,10)
        return answer,dict(rendered_pages=1)

    def archived_scan(self):
        meta=self.legacy()
        for field in ('document_type','original_document_role','verified_source_dates','publisher_title'):
            meta.pop(field,None)
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET pages=0,text_pages=0,characters=0,metadata_json=?',(L.encode(meta),))
            self.f.arc.execute('DELETE FROM pages')
            self.f.arc.execute('DELETE FROM page_search')
        with self.db:
            L.change(self.db,self.ident,'stored','recover','Existing archive hash',extraction=None)
        return meta

    def archive_answer(self,body,key,usage):
        name=body['text']['format']['name']
        content=body['input'][0]['content']
        answer=dict(page_checks=[dict(page=n,observation='Library') for n in (1,2)],
                    all_pages_inspected=True,reason='Printed heading and vote',evidence='Library hours, p2')
        if name=='archive_proof':
            answer.update(accept=True,observations=[dict(section=str(n),observation='Library') for n in (1,2)])
        else:
            self.assertTrue(content[0]['text'].startswith('Original page'))
            answer.update(certain=True,topics=[dict(label='library',page=2,quote='Library hours')],
                role=dict(value='municipal_council_minutes',page=1,quote='Ordinary council minutes'),
                date=dict(value='2025-06-12',page=1,quote='12 June 2025'),
                title=dict(value='Ordinary council minutes',page=1,quote='Ordinary council minutes'),
                transcriptions=[dict(page=1,text='Council voted to open the library. Adopted 7 to 1.'),
                                dict(page=2,text='Library hours')])
            shape=body['text']['format']['schema']['properties'].get('transcriptions')
            if not shape:
                del answer['transcriptions']
            elif shape['type']=='object':
                answer['transcriptions']={'page_'+str(t['page']):t['text'] for t in answer['transcriptions']}
        usage(50,10)
        return answer,dict(rendered_pages=2)

    def test_recover_and_enrich(self):
        old=self.archived_scan()
        with patch.object(review_model,'call',side_effect=self.archive_answer) as api:
            job=self.sectional_run(completeArchive=True)
        self.assertEqual(job.get('completion'),'Fully classified',job)
        self.assertEqual(api.call_count,3)
        meta=self.metadata()
        self.assertEqual(meta['collection_review'],old['collection_review'])
        self.assertEqual(meta['catalog_date'],'2025-06-12')
        self.assertEqual(meta['document_type'],'municipal_council_minutes')
        self.assertEqual(meta['source_topics'],['library'])
        self.assertEqual(tuple(self.f.arc.execute('SELECT pages,text_pages FROM documents').fetchone()),(2,2))
        self.assertEqual(self.f.arc.execute("SELECT count(*) FROM page_search WHERE page_search MATCH 'library'").fetchone()[0],2)
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'done')
        self.assertEqual(sections.units(L.get(self.db,'items',self.ident),True),0)

    def test_rejected_recovery(self):
        old=self.archived_scan()
        def deny(*args):
            answer,receipt=self.archive_answer(*args)
            if 'accept' in answer:
                answer['accept']=False
            return answer,receipt
        with patch.object(review_model,'call',side_effect=deny):
            job=self.sectional_run(completeArchive=True)
        self.assertEqual((job['status'],job['completion'],job['heldReviews']),('finished','Finished with gaps',1))
        self.assertIn('Scan text disputed',runs.merge_queue.queue(self.db,job['id'],status='held')[0]['detail'])
        self.assertEqual(old,self.metadata())
        self.assertEqual(self.f.arc.execute('SELECT count(*) FROM pages').fetchone()[0],0)
        self.assertEqual(self.f.arc.execute('SELECT count(*) FROM page_search').fetchone()[0],0)
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'recover')

    def test_automatic_recheck_does_not_override_a_valid_scan_refusal(self):
        old=self.archived_scan()
        proofs=[]
        def conflicting_proof(*args):
            answer,receipt=self.archive_answer(*args)
            if 'accept' in answer:
                answer['accept']=bool(proofs)
                answer['reason']='Looks correct' if proofs else 'Missing row in table'
                proofs.append(answer['accept'])
            return answer,receipt
        with patch.object(review_model,'call',side_effect=conflicting_proof):
            job=self.full_collection(autoReview=True)
        self.assertEqual(proofs,[False,True])
        self.assertEqual((job['heldReviews'],job['waitingMerge'],job['failures']),(1,0,0))
        self.assertIn('Missing row in table',runs.merge_queue.queue(self.db,job['id'],status='held')[0]['detail'])
        self.assertEqual(self.metadata(),old)
        self.assertFalse(self.f.arc.execute('SELECT * FROM pages').fetchone())

    def test_blank_scan_holds_before_any_merge(self):
        old=self.archived_scan()
        def blank(*args):
            answer,receipt=self.archive_answer(*args)
            if 'accept' in answer:
                answer['observations']=[]
            else:
                answer['transcriptions']=dict.fromkeys(answer['transcriptions'],'')
            return answer,receipt
        with patch.object(review_model,'call',side_effect=blank):
            job=self.sectional_run(completeArchive=True,reviewBeforeMerge=True)
        self.assertEqual((job['completion'],job['heldReviews']),('Finished with gaps',1))
        self.assertIn('No substantial text',runs.merge_queue.queue(self.db,job['id'],status='held')[0]['detail'])
        self.assertFalse(runs.merge_queue.queue(self.db,job['id']))
        self.assertEqual(self.metadata(),old)

    def test_history_selection(self):
        with closing(runs.database()) as control,control:
            control.execute("INSERT INTO runs(id,city,spec,status) VALUES(88,?,?,'finished')",
                            (fixture.CITY,L.encode(dict(scope.DEFAULT,city=fixture.CITY))))
            control.execute("INSERT INTO batches VALUES(88,44)")
            for key in ('item','same_bytes'):
                runs.log(control,{'id':88,'pass':1},'file',777,'local','ok',{key:self.ident})
            runs.log(control,{'id':88,'pass':1},'file',778,'404','error',{})
            self.assertEqual(runs.activity(control,ident=88)['runs'][0]['completion'],'Finished with gaps')
        other=self.f.poll(self.f.route('file',fixture.URL+'?another'),fixture.fixture())['item']
        self.assertNotEqual(other,self.ident)
        for history in ('run:88','batch:44'):
            spec=dict(city=fixture.CITY,workflow='complete',lanes=['process','classify','store'],history=history,
                      sectional=True,completeArchive=True,undated=True,classModel='gpt-5.4-mini',classEffort='medium',
                      grantUntil='2099-01-01',budgetCents=240)
            result=self.manager.command(self.db,dict(action='preview',spec=spec))
            self.assertEqual(result['counts'],dict(process=0,classify=1,store=0))
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(action='preview',spec=dict(spec,lanes=['file','process','classify'])))
        job=self.sectional_run(completeArchive=True,lanes=spec['lanes'],history='run:88')
        self.assertEqual(job['completion'],'Fully classified',job)
        self.assertEqual(L.get(self.db,'items',other)['step'],'process')

    def file_selection(self):
        other=self.f.poll(self.f.route('file',fixture.URL+'?another'),fixture.fixture())['item']
        process.process(self.db,L.get(self.db,'items',other))
        with closing(runs.database()) as control,control:
            control.execute("INSERT INTO runs(id,city,spec,status) VALUES(88,?,?,'paused')",
                            (fixture.CITY,L.encode(dict(scope.DEFAULT,city=fixture.CITY))))
            for ident in (other,self.ident):
                runs.log(control,{'id':88,'pass':1},'file',777,'local','ok',dict(item=ident))
            row=next(x for x in dashboard.history_files(self.db,control,dict(run=88))['files'] if x['id']==self.ident)
        selection=dict(id=self.ident,run=88,revision=row['revision'])
        plan=self.manager.command(self.db,dict(action='filePreview',file=selection))
        self.assertEqual(plan['fields'],row['reviewFields'])
        spec=dict(reviewFile=dict(selection,signature=plan['signature']),reviewBeforeMerge=True,
                  budgetCents=72*plan['units'],classModel='gpt-5.4-mini',classEffort='medium',grantUntil='2099-01-01')
        args=dict(action='start',spec=spec,allowAPI=True,availableCents=spec['budgetCents'],
                  shareOriginals=True,allowStore=False,apiKey=self.args['apiKey'])
        return other,plan,args

    @patch.object(sections,'WIDTH',1)
    def test_review_one_archived_file(self):
        old=self.legacy()
        other,plan,args=self.file_selection()
        self.assertEqual((plan['fields'],plan['units']),(['topics'],2))
        self.assertEqual(args['spec']['budgetCents'],144)
        self.assertFalse(self.http.request.called)
        with patch.object(review_model,'call',side_effect=self.topic_response):
            ident=self.manager.command(self.db,args)['id']
            with closing(runs.database()) as control:
                for _ in range(2):
                    self.manager.tick(control)
                job=runs.activity(control,ident=ident)['runs'][0]
                self.assertEqual(job['completion'],'Awaiting review',job)
                self.assertEqual(job['spec']['_items'],[self.ident])
                self.assertEqual(job['counts'],dict(classify=1))
                self.assertEqual(control.execute('SELECT status FROM runs WHERE id=88').fetchone()[0],'paused')
        self.assertEqual(self.metadata(),old)
        self.assertEqual(L.get(self.db,'items',other)['step'],'initial')
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(self.db,ident)],[self.ident])
        self.assertEqual(set(runs.merge_queue.detail(self.db,self.ident)['proposal']['topics']),{'library'})

    def retry_args(self,run=0):
        item=L.get(self.db,'items',self.ident)
        request=dict(id=self.ident,run=run,revision=item['revision'],reclassify=True)
        plan=self.manager.command(self.db,dict(action='filePreview',file=request))
        spec=dict(reviewFile=dict(request,signature=plan['signature'],focus='Inspect table headings'),
                  classModel='gpt-5.4',classEffort='high',reviewBeforeMerge=True,
                  budgetCents=240*plan['units'],grantUntil='2099-01-01')
        return dict(action='start',spec=spec,allowAPI=True,availableCents=spec['budgetCents'],
                    shareOriginals=True,allowStore=False,apiKey=self.args['apiKey'])

    def retry_one(self,args):
        run=self.manager.command(self.db,args)['id']
        with closing(runs.database()) as control:
            for _ in range(2):
                self.manager.tick(control)
            row=runs.activity(control,ident=run)['runs'][0]
            self.assertEqual(row['status'],'finished',row)
            self.assertEqual(row['counts'],dict(classify=1))
        return row

    def test_held_retry_official_source(self):
        other,_,_=self.file_selection()
        self.overrides={k:dict(decision='unable_to_judge',reason='No printed municipality') for k in ('initial','independent')}
        self.finish('held')
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(self.db,88,status='held')],[self.ident])
        before=review.record(self.db,self.ident)
        self.assertTrue(dashboard.detail(self.db,'item',self.ident)['reclassifiable'])
        with closing(runs.database()) as control:
            with self.assertRaises(ValueError):
                dashboard.history_files(self.db,control,dict(run=88,item=self.ident))
        args=self.retry_args(88)
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(args,allowStore=True))
        self.overrides={}
        self.retry_one(args)
        self.assertEqual(L.get(self.db,'items',other)['step'],'initial')
        self.assertIn('Inspect table headings',L.encode(self.requests['initial']))
        blind=L.encode(self.requests['independent'])
        self.assertNotIn('Inspect table headings',blind)
        self.assertNotIn('No printed municipality',blind)
        for step in ('initial','independent'):
            source=json.loads(self.requests[step]['input'][1]['content'][0]['text'])['verified_publication']
            self.assertEqual((source['municipality'],source['file']),(fixture.CITY,fixture.URL))
        detail=runs.merge_queue.detail(self.db,self.ident)
        self.assertEqual(detail['previous']['reason'],'No printed municipality')
        self.assertEqual(detail['proposal']['role'],'minutes')
        self.assertEqual(before['initial']['body'],json.loads(self.db.execute(
            "SELECT body FROM reviews WHERE step='initial'").fetchone()[0]))
        self.assertFalse(self.f.arc.execute('SELECT * FROM documents').fetchone())
        self.manager.command(self.db,self.pending())
        self.assertEqual(self.metadata()['collection_review']['judgments']['initial']['body']['decision'],'retain')

    def refresh_credit(self,cents):
        # Raising a run limit cannot replenish the separate organization balance.
        self.manager.command(self.db,dict(action='updateCredit',availableCents=cents,confirmed=True,
                                          grantUntil='2099-01-01',creditRevision=1))

    def test_retry_pending_rejected_and_failed(self):
        self.sectional_run(reviewBeforeMerge=True)
        first=self.pending()
        self.refresh_credit(500)
        args=self.retry_args()
        self.overrides={k:dict(decision='unable_to_judge') for k in ('initial','independent')}
        self.retry_one(args)
        self.assertEqual(first,self.pending())
        self.manager.command(self.db,dict(first,decision='reject',reason='Check the role'))
        with self.assertRaises(ValueError):
            self.manager.command(self.db,args)
        self.overrides={k:dict(role='council_minutes') for k in ('initial','independent')}
        self.retry_one(self.retry_args())
        detail=runs.merge_queue.detail(self.db,self.ident)
        self.assertEqual((detail['previous']['role'],detail['proposal']['role']),('minutes','council_minutes'))
        with self.assertRaises(ValueError):
            self.manager.command(self.db,first)
        self.assertFalse(self.f.arc.execute('SELECT * FROM documents').fetchone())

    def test_documents_selection_continues_after_valid_abstention(self):
        other,_,_=self.file_selection()
        entries=self.args['items']+[dict(id=other,revision=L.get(self.db,'items',other)['revision'])]
        def decline_first(size):
            self.overrides={k:dict(decision='unable_to_judge',uncertainty='Conflicting dates')
                            for k in ('initial','independent')} if self.http.request.call_count<=2 else {}
            return self.answer(size)
        self.response.read.side_effect=decline_first
        args=dict(self.args,items=entries,autoReview=True,limitCents=480,availableCents=480,
                  reviewBeforeMerge=True,allowStore=False)
        self.manager.command(self.db,args)
        self.manager.verifier.thread.join(20)
        self.assertFalse(self.manager.verifier.busy())
        with closing(runs.database()) as c:
            self.assertEqual([(j['item'],j['status'],j['calls']) for j in verification.status(c)['jobs']],
                             [(self.ident,'held',2),(other,'staged',3)])
        self.assertEqual([x['item'] for x in runs.merge_queue.queue(self.db,status='held')],[self.ident])
        self.assertEqual([x['item'] for x in runs.merge_queue.queue(self.db)],[other])
        self.assertFalse(self.f.arc.execute('SELECT * FROM documents').fetchone())

    def test_documents_archive_retry(self):
        self.finish('stored')
        old=self.metadata()
        other=self.f.poll(self.f.route('file',fixture.URL+'?second'),fixture.fixture()+b'\n')['item']
        process.process(self.db,L.get(self.db,'items',other))
        self.args['items']=[dict(id=other,revision=L.get(self.db,'items',other)['revision'])]
        self.finish('stored')
        items=[dict(id=i,revision=L.get(self.db,'items',i)['revision']) for i in (self.ident,other)]
        preview=self.manager.command(self.db,dict(action='archivePreview',items=items))
        self.assertEqual(preview['items'],items,preview)
        args=dict(self.args,**preview,reviewBeforeMerge=True,allowStore=False,limitCents=480,availableCents=480)
        for invalid in (dict(reviewBeforeMerge=False,allowStore=True),dict(archiveSignature='stale'),
                        dict(items=items*2),dict(reviewUnits=[0])):
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(args,**invalid))
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            self.manager.command(self.db,args)
            self.manager.verifier.thread.join(20)
        with closing(runs.database()) as control:
            jobs=[j for j in verification.status(control)['jobs'] if j['retry']]
            self.assertEqual([j['status'] for j in jobs],['staged','staged'],jobs)
        self.assertEqual(self.metadata(),old)
        self.assertTrue(runs.merge_queue.detail(self.db,self.ident)['previous'])
        self.manager.command(self.db,self.pending())
        self.assertEqual(self.metadata()['document_type'],'municipal_council_minutes')

    def test_held_retry_of_complete_record_keeps_original_and_surfaces_reason(self):
        self.finish('stored')
        old=self.metadata()
        def uncertain(*args):
            answer,receipt=self.archive_answer(*args)
            return dict(answer,certain=False,reason='Conflicting dates'),receipt
        with patch.object(review_model,'call',side_effect=uncertain):
            row=self.retry_one(self.retry_args())
        self.assertEqual((row['completion'],row['heldReviews']),('Previous result kept',1))
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(self.db,row['id'],status='held')],[self.ident])
        self.assertEqual(runs.merge_queue.queue(self.db),[])
        self.assertEqual(self.metadata(),old)
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'done')

    def test_retry_archived(self):
        self.finish('stored')
        old=self.metadata()
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            self.retry_one(self.retry_args())
        self.assertEqual(self.metadata(),old)
        self.manager.command(self.db,self.pending())
        self.assertEqual(self.metadata()['document_type'],'municipal_council_minutes')
        self.assertEqual(self.metadata()['collection_review'],old['collection_review'])
        with self.f.arc:
            self.f.arc.execute("UPDATE documents SET retrieval_status='sealed_not_opened'")
        with self.assertRaises(ValueError):
            self.retry_args()

    def test_no_attribution_for_shared_or_changed_sources(self):
        proof=verification.attribution.publisher
        self.assertIsNotNone(proof(self.db,self.item))
        with self.db:
            self.db.execute("INSERT INTO links VALUES(?,?,?,?)",(self.ident,'Other',fixture.URL,'{}'))
        self.assertIsNone(proof(self.db,self.item))
        with self.db:
            self.db.execute("DELETE FROM links WHERE city='Other'")
            self.db.execute("UPDATE links SET proof=json_set(proof,'$.capture.final_url','https://other.test/file')")
        self.assertIsNone(proof(self.db,self.item))

    def test_structured_registers_require_exact_saved_pointer(self):
        for kind,field,raw in (
                ('register',None,b'<urlset><url><loc>https://example.test/auto.pdf</loc></url></urlset>'),
                ('sitemap',None,b'<urlset><url><loc>https://example.test/map.pdf</loc></url></urlset>'),
                ('table',None,b'{"items":[{"Attachments":["/list.pdf"]}]}'),
                ('json','files.*.url',b'{"files":[{"url":"/report.pdf"}]}')):
            with self.subTest(kind=kind):
                parent=self.f.route(kind,'https://example.test/'+kind,dict(field=field,request_sha256=L.sha(b'listing')))
                self.f.poll(parent,raw,'text/xml' if kind in ('register','sitemap') else 'application/json')
                target=self.db.execute("SELECT id FROM sources WHERE json_extract(proof,'$.parent')=?",(parent,)).fetchone()[0]
                i=self.f.poll(target,kind.encode()+b' public file')['item']
                item=L.get(self.db,'items',i)
                publisher=verification.attribution.publisher
                self.assertEqual(publisher(self.db,item)['registerKind'],'sitemap' if kind=='register' else kind)
                original=self.db.execute('SELECT proof FROM sources WHERE id=?',(target,)).fetchone()[0]
                if kind=='table':
                    with self.db:
                        self.db.execute("UPDATE sources SET proof=json_set(proof,'$.receipt.request_sha256','other') WHERE id=?",(target,))
                    self.assertIsNone(publisher(self.db,item))
                for path,value in [('pointer.literal_value','/different.pdf'),('pointer.record',99),
                                   ('receipt.sha256','bad'),('receipt.final_url','https://elsewhere.test/')]:
                    with self.db:
                        self.db.execute("UPDATE sources SET proof=json_set(?,?,?) WHERE id=?",
                                        (original,'$.'+path,value,target))
                    self.assertIsNone(publisher(self.db,item))

    def test_register_link_bound_to_saved_attachment(self):
        url='https://example.test/statistics'
        page=self.f.route('register',url)
        self.f.poll(page,b'<html><a href="/tables/2025/summary.xlsx">Statistics</a></html>','text/html')
        target=self.db.execute("SELECT id FROM sources WHERE url LIKE '%summary.xlsx'").fetchone()[0]
        ident=self.f.poll(target,b'Synthetic attachment for receipt checks only')['item']
        item=L.get(self.db,'items',ident)
        source=verification.attribution.publisher(self.db,item)
        self.assertEqual((source['listing'],source['offset']),(url,6))
        with self.db:
            self.db.execute("UPDATE sources SET proof=json_set(proof,'$.pointer.source_byte_offset',7) WHERE id=?",(target,))
        self.assertIsNone(verification.attribution.publisher(self.db,item))

    def test_review_one_new_file(self):
        other,plan,args=self.file_selection()
        self.assertEqual(plan['fields'],['classification'])
        ident=self.manager.command(self.db,args)['id']
        with closing(runs.database()) as control:
            for _ in range(2):
                self.manager.tick(control)
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(self.db,ident)],[self.ident])
        self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())
        self.assertEqual(L.get(self.db,'items',other)['step'],'initial')

    def pause_classification(self,when='initial',lost=False):
        _,_,args=self.file_selection()
        run=self.manager.command(self.db,args)['id']
        def delayed(size):
            response=self.answer(size)
            if when in self.requests:
                self.manager.command(self.db,dict(action='pause',batch=run))
                if lost:
                    raise TimeoutError('No reply')
            return response
        with closing(runs.database()) as control:
            self.response.read.side_effect=delayed
            self.manager.tick(control)
            self.response.read.side_effect=self.answer
            job=runs.activity(control,ident=run)['runs'][0]
            self.assertEqual(job['status'],'paused')
            view=dashboard.history_files(self.db,control,dict(run=run))
            self.assertEqual(view['localTotal'],job['localFiles'])
            self.assertEqual(view['files'][0]['stages'],[])
            self.assertEqual(view['files'][0]['classificationJob']['status'],'interrupted')
            return run,job['classificationRecovery']

    def test_review_service_unavailable(self):
        _,_,args=self.file_selection()
        args['spec'].update(budgetCents=72)
        run=self.manager.command(self.db,args)['id']
        self.response.status=503
        with closing(runs.database()) as control:
            self.manager.tick(control)
            job=runs.activity(control,ident=run)['runs'][0]
            self.assertEqual(job['status'],'paused')
            self.assertIn('503',job['message'])
            pending=job['classificationRecovery']
            self.assertTrue(pending['unavailable'])
            self.assertEqual((pending['failedStep'],pending['retryCents']),('initial',18))
            with self.assertRaisesRegex(ValueError,'paid retry'):
                self.manager.command(self.db,dict(action='resume',batch=run))
            self.manager.command(self.db,dict(action='budget',batch=run,previous=72,cents=120))
            resume=dict(action='resume',batch=run,retryJobs=[pending['retry']])
            self.manager.command(self.db,resume)
            self.manager.tick(control)
            with self.assertRaisesRegex(ValueError,'paid retry'):
                self.manager.command(self.db,resume)
            self.assertEqual(self.http.request.call_count,2)
            self.response.status=200
            self.manager.command(self.db,dict(resume,retryJobs=[runs.recovery(control,run)['retry']]))
            self.manager.tick(control)
            self.assertEqual(self.http.request.call_count,5)
            self.assertEqual(runs.batch_budget(control,run)['held'],360000000)
            self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')

    @patch.object(sections,'WIDTH',1)
    def test_legacy_503_archived_section(self):
        old=self.legacy()
        _,_,args=self.file_selection()
        run=self.manager.command(self.db,args)['id']
        def send(body,key,usage):
            if calls.call_count==2:
                raise ValueError('Review API returned HTTP 503. Check access and usage before retrying.')
            answer,receipt=self.topic_response(body,key,usage)
            receipt.update(model=body['model'],effort=body['reasoning']['effort'],response_id='fixture',
                           request_sha256=L.sha(L.encode(body).encode()),input_tokens=50,output_tokens=10)
            return answer,receipt
        with closing(runs.database()) as control,patch.object(review_model,'call',side_effect=send) as calls:
            self.manager.tick(control)
            pending=runs.recovery(control,run)
            self.assertEqual((pending['saved'],pending['failedStep']),(1,'topics 1-1 independent'))
            self.assertEqual(dashboard.classification_job(control,L.get(self.db,'items',self.ident),run)['status'],'interrupted')
            self.manager.command(self.db,dict(action='budget',batch=run,previous=144,cents=200))
            self.manager.command(self.db,dict(action='resume',batch=run,retryJobs=[pending['retry']]))
            self.manager.tick(control)
            self.assertEqual(calls.call_count,6)
            self.assertEqual(control.execute('SELECT count(*) FROM verification_jobs WHERE run=?',(run,)).fetchone()[0],1)
        self.assertEqual(self.metadata(),old)
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')

    def test_resume_paid_reply_after_restart(self):
        run,info=self.pause_classification()
        self.assertEqual((info['saved'],info['retry']),(1,''))
        manager=runs.Manager()
        self.addCleanup(manager.shutdown)
        with closing(runs.database()) as control:
            raw=control.execute('SELECT * FROM section_reviews').fetchone()
            manager.command(self.db,dict(action='resume',batch=run,allowAPI=True,availableCents=72,apiKey=self.args['apiKey']))
            for _ in range(2):
                manager.tick(control)
            self.assertEqual(self.http.request.call_count,3)
            self.assertEqual(control.execute("SELECT * FROM section_reviews WHERE step='initial'").fetchone(),raw)
            self.assertEqual(control.execute('SELECT count(*) FROM verification_jobs').fetchone()[0],1)
            self.assertEqual(control.execute('SELECT count(*) FROM verification_calls').fetchone()[0],3)
            self.assertEqual(runs.batch_budget(control,run)['spent'],247500)
            self.assertEqual(runs.batch_budget(control,run)['held'],0)
            for ident in (88,run):
                self.assertEqual(runs.activity(control,ident=ident)['runs'][0]['waitingMerge'],1)
                self.assertEqual([r['item'] for r in runs.merge_queue.queue(self.db,ident,control=control)],[self.ident])
            self.assertFalse(runs.merge_queue.queue(self.db,99,control=control))
            self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())

    def test_resume_after_committed_judgment(self):
        run,info=self.pause_classification('independent')
        self.assertEqual(info['saved'],2)
        history=review.record(self.db,self.ident)
        self.assertEqual(list(history),['initial'])
        self.manager.command(self.db,dict(action='resume',batch=run))
        with closing(runs.database()) as control:
            self.manager.tick(control)
        self.assertEqual(self.http.request.call_count,3)
        self.assertEqual(review.record(self.db,self.ident)['initial'],history['initial'])
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')

    def test_resume_changed_request(self):
        run,_=self.pause_classification()
        self.manager.command(self.db,dict(action='resume',batch=run))
        with closing(runs.database()) as control,patch.object(review_model,'RULES','Changed instructions'):
            self.manager.tick(control)
            job=runs.activity(control,ident=run)['runs'][0]
            self.assertEqual(job['status'],'paused')
            self.assertIn('does not match',job['message'])
        self.assertEqual(self.http.request.call_count,1)
        self.assertFalse(review.record(self.db,self.ident))

    def test_resume_changed_revision(self):
        run,_=self.pause_classification()
        with self.db:
            L.change(self.db,self.ident,'processed','initial','Edited independently')
        self.manager.command(self.db,dict(action='resume',batch=run))
        with closing(runs.database()) as control:
            self.manager.tick(control)
            job=runs.activity(control,ident=run)['runs'][0]
            self.assertIn('revision changed',job['message'])
        self.assertEqual(self.http.request.call_count,1)
        self.assertFalse(review.record(self.db,self.ident))

    def test_resume_orphaned_receipt(self):
        run,_=self.pause_classification()
        with closing(runs.database()) as control:
            with control:
                control.execute("DELETE FROM verification_calls WHERE step='initial'")
            self.manager.command(self.db,dict(action='resume',batch=run))
            self.manager.tick(control)
            job=runs.activity(control,ident=run)['runs'][0]
            self.assertIn('Incomplete review journal',job['message'])
        self.assertEqual(self.http.request.call_count,1)
        self.assertFalse(review.record(self.db,self.ident))

    def test_missing_response_needs_consent_and_budget(self):
        run,info=self.pause_classification(lost=True)
        self.assertEqual((info['saved'],info['retryCents']),(0,18))
        with self.assertRaisesRegex(ValueError,'paid retry'):
            self.manager.command(self.db,dict(action='resume',batch=run))
        resume=dict(action='resume',batch=run,retryJobs=[info['retry']])
        with closing(runs.database()) as control:
            self.manager.command(self.db,resume)
            self.manager.tick(control)
            self.assertIn('Insufficient',runs.activity(control,ident=run)['runs'][0]['message'])
            self.assertEqual(self.http.request.call_count,1)
            self.manager.command(self.db,dict(action='budget',batch=run,previous=72,cents=90))
            self.manager.command(self.db,resume)
            self.manager.tick(control)
            self.assertEqual(self.http.request.call_count,4)
            self.assertEqual(runs.batch_budget(control,run)['held'],180000000)
            self.assertEqual(control.execute("SELECT count(*) FROM verification_calls WHERE inputs IS NULL").fetchone()[0],1)
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')

    @patch.object(sections,'WIDTH',1)
    def test_resume_archive_section(self):
        old=self.legacy()
        _,_,args=self.file_selection()
        run=self.manager.command(self.db,args)['id']
        def send(body,key,usage):
            answer,receipt=self.topic_response(body,key,usage)
            receipt.update(model=body['model'],effort=body['reasoning']['effort'],response_id='fixture',
                           request_sha256=L.sha(L.encode(body).encode()),input_tokens=50,output_tokens=10)
            if calls.call_count==3:
                self.manager.command(self.db,dict(action='pause',batch=run))
            return answer,receipt
        with closing(runs.database()) as control,patch.object(review_model,'call',side_effect=send) as calls:
            self.manager.tick(control)
            self.assertEqual(verification.interrupted(control,run)['saved'],3)
            self.manager.command(self.db,dict(action='resume',batch=run))
            self.manager.tick(control)
            self.assertEqual(calls.call_count,5)
        self.assertEqual(self.metadata(),old)
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')

    def test_review_one_paused_and_changed_before_dispatch(self):
        old=self.legacy()
        _,plan,args=self.file_selection()
        ident=self.manager.command(self.db,args)['id']
        self.manager.command(self.db,dict(action='pause',batch=ident))
        with self.assertRaisesRegex(ValueError,'paused task'):
            self.manager.command(self.db,args)
        self.manager.command(self.db,dict(action='resume',batch=ident))
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(dict(old,title='Changed')),))
        with closing(runs.database()) as control:
            self.manager.tick(control)
            row=control.execute('SELECT status,message FROM runs WHERE id=?',(ident,)).fetchone()
            self.assertEqual(row['status'],'failed')
            self.assertIn('changed',row['message'])
        self.assertFalse(self.http.request.called)
        self.assertFalse(runs.merge_queue.queue(self.db))

    def test_review_one_guards(self):
        old=self.legacy()
        other,plan,args=self.file_selection()
        spec=args['spec']
        for overrides in [dict(allowStore=True),dict(cities=[fixture.CITY]),dict(availableCents=1),
                          dict(spec=dict(spec,reviewBeforeMerge=False)),dict(spec=dict(spec,budgetCents=71)),
                          dict(spec=dict(spec,reviewFile=dict(spec['reviewFile'],id=other))),
                          dict(spec=dict(spec,reviewFile=dict(spec['reviewFile'],run=999)))]:
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(args,**overrides))
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(dict(old,title='Changed')),))
        with self.assertRaisesRegex(ValueError,'changed'):
            self.manager.command(self.db,args)
        with self.f.arc:
            self.f.arc.execute("UPDATE documents SET retrieval_status='sealed_not_opened'")
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(action='filePreview',file=spec['reviewFile']))
        self.assertFalse(self.http.request.called)
        with closing(runs.database()) as control:
            self.assertEqual(control.execute('SELECT count(*) FROM runs').fetchone()[0],1)

    def test_incomplete_archive_abstains(self):
        old=self.archived_scan()
        def uncertain(*args):
            answer,receipt=self.archive_answer(*args)
            answer['certain']=False
            return answer,receipt
        with patch.object(review_model,'call',side_effect=uncertain):
            job=self.sectional_run(completeArchive=True)
        self.assertEqual(job['completion'],'Finished with gaps',job)
        self.assertEqual(old,self.metadata())
        self.assertEqual(job['incomplete'],1)

    def test_existing_fields_stay_intact(self):
        meta=self.legacy()
        meta['source_topics']=['existing topic']
        for k in ('document_type','original_document_role'):
            meta.pop(k,None)
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(meta),))
        def only_role(body,key,usage):
            shape=body['text']['format']['schema']['properties']
            self.assertIn('role',shape)
            self.assertFalse({'date','title','transcriptions'} & shape.keys())
            answer,receipt=self.archive_answer(body,key,usage)
            return {k:v for k,v in answer.items() if k in shape},receipt
        with patch.object(review_model,'call',side_effect=only_role):
            job=self.sectional_run(completeArchive=True)
        self.assertEqual(job['completion'],'Fully classified',job)
        new=self.metadata()
        self.assertEqual(new['document_type'],'municipal_council_minutes')
        self.assertTrue(all(new[k]==v for k,v in meta.items()))

    def test_unchanged_source_identity(self):
        row=dict(self.db.execute('SELECT * FROM sources WHERE url=?',(fixture.URL,)).fetchone())
        self.assertEqual(runs.unchanged_item(self.db,row),self.ident)
        for field in ('city','url','sha'):
            self.assertIsNone(runs.unchanged_item(self.db,{**row,field:'changed'}))

    def test_automatic_scan_candidate(self):
        import pymupdf
        with pymupdf.open(stream=fixture.fixture(),filetype='pdf') as pdf:
            pdf.delete_page(0)
            item=self.f.poll(self.f.route('file',fixture.URL+'?scan'),pdf.tobytes())['item']
        process.process(self.db,L.get(self.db,'items',item),'auto')
        candidate=process.candidate(L.get(self.db,'items',item))
        print('Scan-only candidate',candidate['sections'])
        self.assertEqual(candidate['ocr'],[1])
        self.assertIn('Library',candidate['sections']['1'])
        self.assertIsNone(L.get(self.db,'items',item)['doc'])

    def pending(self):
        data=runs.merge_queue.detail(self.db,self.ident)
        return dict(action='mergeDecision',item=self.ident,signature=data['signature'],revision=data['revision'],
                    decision='merge',allowStore=True)

    def test_saved_file_limit(self):
        other,_,args=self.file_selection()
        args['spec'].update(history='run:88',workflow='quick',documents=1,sectional=True,completeArchive=True,
                           lanes=['process','classify','store'],undated=True,city=fixture.CITY)
        del args['spec']['reviewFile']
        args['cities']=[fixture.CITY]
        preview=self.manager.command(self.db,dict(args,action='preview'))
        self.assertEqual((preview['counts']['classify'],preview['rows'][0]['deferred']),(1,1))
        run=self.manager.command(self.db,args)['id']
        with closing(runs.database()) as control:
            for _ in range(2):
                self.manager.tick(control)
            self.assertEqual(len(runs.history_ids(control,run)),1)
            self.assertEqual(runs.activity(control,ident=run)['runs'][0]['status'],'finished')
        self.assertEqual(self.http.request.call_count,3)
        self.assertEqual(sorted(L.get(self.db,'items',i)['step'] for i in (self.ident,other)),['initial','merge'])

    def test_merge_checkpoint(self):
        job=self.sectional_run(reviewBeforeMerge=True,lanes=['classify','store'])
        self.assertIsNone(runs.merge_queue.detail(self.db,self.ident)['archiveComparison'])
        self.assertEqual(job.get('completion'),'Awaiting review',job)
        self.assertEqual(len(runs.merge_queue.queue(self.db,job['id'])),1)
        self.assertFalse(self.f.arc.execute('SELECT * FROM documents').fetchone())
        item=L.get(self.db,'items',self.ident)
        with self.assertRaises(ValueError):
            review.store(self.db,dict(item,step='store'))
        proposal=self.pending()
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(proposal,allowStore=False))
        self.manager.command(self.db,dict(proposal,decision='reject',reason='Review title'))
        self.assertEqual(len(runs.merge_queue.queue(self.db,status='rejected')),1)
        self.assertFalse(runs.merge_queue.queue(self.db,status='approved'))
        self.assertFalse(runs.merge_queue.queue(self.db))
        with self.assertRaises(ValueError):
            self.manager.command(self.db,proposal)
        self.manager.command(self.db,dict(self.pending(),decision='reopen'))
        with self.assertRaises(ValueError):
            self.manager.command(self.db,proposal)
        self.assertFalse(self.f.arc.execute('SELECT * FROM documents').fetchone())
        self.manager.command(self.db,self.pending())
        self.assertEqual(self.metadata()['source_topics'],['library'])
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(self.db,status='approved')],[self.ident])
        self.assertFalse(runs.merge_queue.queue(self.db))
        with self.assertRaises(ValueError):
            self.manager.command(self.db,proposal)

    def test_scan_checkpoint(self):
        old=self.archived_scan()
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            job=self.sectional_run(completeArchive=True,reviewBeforeMerge=True)
        self.assertEqual(job.get('completion'),'Awaiting review',job)
        self.assertEqual(self.metadata(),old)
        self.assertFalse(self.f.arc.execute('SELECT * FROM pages').fetchone())
        self.assertEqual(runs.merge_queue.detail(self.db,self.ident)['proposal']['text']['2'],'Library hours')
        self.manager.command(self.db,self.pending())
        self.assertEqual(self.metadata()['source_topics'],['library'])
        self.assertEqual(self.f.arc.execute('SELECT count(*) FROM page_search').fetchone()[0],2)

    def test_scan_approval_survives_both_commit_boundaries(self):
        old=self.archived_scan()
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            self.sectional_run(completeArchive=True,reviewBeforeMerge=True)
        proposal=self.pending()
        with patch.object(sections,'publish',side_effect=OSError('before archive commit')):
            result=self.manager.command(self.db,proposal)
        self.assertTrue(result['awaitingStorage'])
        self.assertEqual(self.metadata(),old)
        storage=dashboard.detail(self.db,'item',self.ident)['storage']
        self.assertEqual(storage['revision'],proposal['revision']+1)
        retry=dict(action='retryStorage',item=self.ident,signature=storage['signature'],revision=storage['revision'])
        with self.assertRaisesRegex(ValueError,'Stale storage'):
            self.manager.command(self.db,dict(retry,revision=proposal['revision']))

        # Abort only the collection ledger after the separate archive commit.
        self.db.execute("""CREATE TEMP TRIGGER interrupted BEFORE INSERT ON events
            WHEN new.action='operator_merge' BEGIN SELECT raise(abort,'after archive commit'); END""")
        with self.assertRaisesRegex(ValueError,'after archive commit'):
            self.manager.command(self.db,retry)
        self.db.execute('DROP TRIGGER interrupted')
        self.assertEqual(self.metadata()['source_topics'],['library'])
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'approved_storage')
        self.assertEqual(self.f.arc.execute('SELECT count(*) FROM page_search').fetchone()[0],2)

        restarted=runs.Manager()
        self.addCleanup(restarted.shutdown)
        with patch.object(sections,'publish',side_effect=AssertionError('duplicate archive write')):
            restarted.check_worker(startup=True)
            self.assertTrue(restarted.storage_outcomes[self.ident]['ok'])
            self.assertTrue(restarted.command(self.db,proposal)['already_complete'])
        self.assertEqual(L.get(self.db,'items',self.ident)['revision'],proposal['revision']+2)
        for kind in ('storage_approved','archive_completed','operator_merge'):
            self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE ref=? AND action=?",
                                             (self.ident,kind)).fetchone()[0],1)

    def test_scan_storage_does_not_certify_changed_text_or_search_rows(self):
        self.archived_scan()
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            self.sectional_run(completeArchive=True,reviewBeforeMerge=True)
        publish=sections.publish
        def interrupt(*args,**kwargs):
            publish(*args,**kwargs)
            raise OSError('interrupted after commit')
        with patch.object(sections,'publish',side_effect=interrupt):
            self.assertTrue(self.manager.command(self.db,self.pending())['awaitingStorage'])
        arc=self.f.arc
        for table,column in [('pages','raw_text'),('page_search','text')]:
            with self.subTest(table=table),arc:
                before=arc.execute(f'SELECT rowid,{column} FROM {table} LIMIT 1').fetchone()
                arc.execute(f"UPDATE {table} SET {column}='different' WHERE rowid=?",(before[0],))
            self.manager.check_worker(startup=True)
            self.assertIn('readback failed',self.manager.storage_outcomes[self.ident]['problem'])
            self.assertEqual(L.get(self.db,'items',self.ident)['step'],'approved_storage')
            with arc:
                self.assertEqual(arc.execute(f'SELECT {column} FROM {table} WHERE rowid=?',(before[0],)).fetchone()[0],'different')
                arc.execute(f'UPDATE {table} SET {column}=? WHERE rowid=?',(before[1],before[0]))
        self.manager.check_worker(startup=True)
        self.assertTrue(self.manager.storage_outcomes[self.ident]['ok'])

    def test_reclassification_distinguishes_prior_and_conflicting_approvals(self):
        self.sectional_run(budget=500,reviewBeforeMerge=True,lanes=['classify','store'])
        first=self.pending()
        self.manager.command(self.db,first)
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            self.retry_one(self.retry_args())
        second=self.pending()
        self.assertNotEqual(first['signature'],second['signature'])
        self.manager.command(self.db,second)
        self.assertTrue(self.manager.command(self.db,second)['already_complete'])
        with self.db:
            L.event(self.db,'item',self.ident,'storage_approved',dict(signature=first['signature']))
        with self.assertRaisesRegex(ValueError,'conflicting approval history'):
            self.manager.command(self.db,second)

    def test_reclassification_recovery_keeps_conflicting_archive(self):
        self.finish('stored')
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            self.retry_one(self.retry_args())
        proposal=self.pending()
        with patch.object(sections,'publish',side_effect=OSError('interrupted')):
            self.assertTrue(self.manager.command(self.db,proposal)['awaitingStorage'])
        saved=self.metadata()
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(dict(saved,other='edit')),))
        self.manager.check_worker(startup=True)
        self.assertIn('Archive changed',self.manager.storage_outcomes[self.ident]['problem'])
        self.assertEqual(self.metadata()['other'],'edit')
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(saved),))
        self.manager.check_worker(startup=True)
        self.assertTrue(self.manager.storage_outcomes[self.ident]['ok'])
        self.assertEqual(self.metadata()['document_type'],'municipal_council_minutes')
        self.assertTrue(self.manager.command(self.db,proposal)['already_complete'])

    def test_archive_checkpoint_stale(self):
        old=self.legacy()
        with patch.object(sections,'WIDTH',1),patch.object(review_model,'call',side_effect=self.topic_response):
            job=self.sectional_run(reviewBeforeMerge=True)
        self.assertEqual(job.get('completion'),'Awaiting review',job)
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(dict(old,title='Changed')),))
        with self.assertRaisesRegex(ValueError,'Archive changed'):
            self.manager.command(self.db,self.pending())
        self.assertEqual(self.metadata()['title'],'Changed')
        self.assertEqual(len(runs.merge_queue.queue(self.db)),1)

    def test_individual_checkpoint(self):
        self.args.update(reviewBeforeMerge=True,allowStore=False)
        self.finish('staged')
        self.assertEqual(len(runs.merge_queue.queue(self.db)),1)

    def compare_pending(self):
        entry=self.pending()
        items=[dict(id=self.ident,revision=entry['revision'],signature=entry['signature'])]
        preview=self.manager.command(self.db,dict(action='comparisonPreview',items=items))
        self.assertEqual(preview['calls'],1)
        args=dict(self.args,items=items,compare=True,reviewBeforeMerge=True,allowStore=False,limitCents=60)
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(args,limitCents=59))
        self.manager.command(self.db,args)
        self.manager.verifier.thread.join(10)
        self.assertFalse(self.manager.verifier.busy())
        with closing(runs.database()) as control:
            row=runs.merge_queue.detail(self.db,self.ident)
            verification.second_read.attach(control,[row],True)
            return row['comparison']

    def test_independent_comparison(self):
        self.sectional_run(reviewBeforeMerge=True)
        proposal=self.pending()
        self.requests.clear()
        self.overrides['independent']=dict(topics=['education'])
        result=self.compare_pending()
        self.assertEqual(list(self.requests),['independent'])
        body=self.requests['independent']
        self.assertEqual(body['model'],'gpt-5.4')
        self.assertEqual(set(json.loads(body['input'][0]['content'][0]['text'])),
                         {'authority','format','coverage_rules','page_count','source_text'})
        self.assertEqual(result['status'],'differences',result)
        self.assertEqual(result['changes'],[dict(field='topics',original=['library'],reviewer=['education'])])
        self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())
        with self.assertRaises(ValueError):
            self.manager.command(self.db,proposal)
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(proposal,comparison=result['id']))
        self.manager.command(self.db,dict(proposal,comparison=result['id'],acknowledge=True))
        self.assertEqual(self.metadata()['source_topics'],['library'])

    def test_operator_selects_saved_opinion(self):
        self.sectional_run(reviewBeforeMerge=True)
        self.overrides['independent']=dict(topics=['education'],title='Reviewed title',role='budget')
        c=self.compare_pending()
        args=dict(self.pending(),comparison=c['id'],acknowledge=True,checkedOriginal=True,
                  choice='additional',opinionDigest=c['digest'])
        for change in [dict(opinionFields=['dates']),dict(checkedOriginal=False),
                       dict(opinionDigest='stale'),dict(comparison=c['id']-1)]:
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(args,**change))
        self.manager.command(self.db,args)
        meta=self.metadata()
        self.assertEqual(meta['source_topics'],['education'])
        self.assertEqual(meta['publisher_title'],'Reviewed title')
        self.assertEqual(meta['document_type'],'budget')
        self.assertEqual(meta['operator_opinion']['original']['topics'],['library'])

    def test_operator_selects_archive_topics_only(self):
        old=self.legacy()
        with patch.object(sections,'WIDTH',1),patch.object(review_model,'call',side_effect=self.topic_response):
            self.sectional_run(reviewBeforeMerge=True)
        self.assertEqual(runs.merge_queue.queue(self.db)[0]['changes'],['topics'])
        listing=dashboard.listing(self.db,dict(view='documents',filter='pending'))
        pending=listing['items'][0]['pending']
        self.assertEqual(pending['changes'],['topics'])
        self.assertEqual(dashboard.detail(self.db,'archive',pending['doc'],stored=True)['pending'],pending)
        diff=runs.merge_queue.detail(self.db,self.ident)['archiveComparison']
        self.assertEqual(diff,dict(current=dict(topics=None),proposed=dict(topics=['library'])))
        self.overrides['independent']=dict(topics=['education'],role='budget')
        c=self.compare_pending()
        self.assertEqual(c['scope'],'topics')
        args=dict(self.pending(),comparison=c['id'],acknowledge=True,checkedOriginal=True,
                  choice='additional',opinionDigest=c['digest'])
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(args,opinionFields=['role']))
        self.manager.command(self.db,args)
        self.assertEqual(self.metadata()['source_topics'],['education'])
        self.assertEqual(self.metadata()['document_type'],old['document_type'])

    def test_comparison_archive_scan(self):
        old=self.archived_scan()
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            self.sectional_run(completeArchive=True,reviewBeforeMerge=True)
        detail=runs.merge_queue.detail(self.db,self.ident)
        diff=detail['archiveComparison']
        self.assertEqual(set(diff['proposed']),set(detail['proposal']['changes']))
        self.assertEqual(diff['current']['text'],0)
        self.assertEqual(diff['proposed']['text'],2)
        result=self.compare_pending()
        self.assertEqual(result['status'],'differences',result)
        self.assertIn('role',{c['field'] for c in result['changes']})
        self.assertEqual(self.metadata(),old)
        self.assertFalse(self.f.arc.execute('SELECT * FROM page_search').fetchone())
        with self.f.arc:
            self.f.arc.execute("UPDATE documents SET metadata_json=?",(L.encode(dict(old,source_topics=['newer'])),))
        self.assertEqual(runs.merge_queue.detail(self.db,self.ident)['archiveComparison'],dict(stale=True))

    def test_comparison_date_roles_and_coverage(self):
        compare=verification.second_read.compare
        day='2024-02-29'
        source=dict(dates=dict(meeting=day),year_field='meeting',coverage={'council':dict(date_field='meeting')})
        same=dict(decision='retain',dates=dict(meeting_date=day),year_field='meeting_date',
                  coverage={'council':dict(date_field='meeting_date')})
        another=dict(same,dates=dict(meeting=day,scheduled_meeting_date='2024-03-03'),year_field='meeting',
                     coverage=source['coverage'])
        context={}
        self.assertEqual(compare(source,[same,another],context),[])
        self.assertEqual(context,dict(matched=source['dates'],additional=dict(scheduled_meeting_date='2024-03-03')))
        for dates in [dict(meeting_date='2024-02-28'),dict(meeting_date='2024'),dict(meeting_date=''),
                      dict(meeting_date='2024-02-30'),{},dict(meeting_date=day,meeting='2024-03-01'),
                      dict(issued=day),dict(prior_meeting_date=day),dict(scheduled_meeting_date=day)]:
            with self.subTest(dates=dates):
                self.assertIn('dates',[d['field'] for d in compare(source,[same,dict(same,dates=dates)])])
        conflict=dict(another,dates=dict(meeting=day,scheduled_meeting_date='2024-03-04'))
        self.assertEqual([d['field'] for d in compare(source,[another,conflict])],['dates'])
        self.assertEqual([d['field'] for d in compare(source,[dict(same,coverage={})])],['coverage'])
        self.assertTrue(compare(dict(dates={}),[same]))
        self.assertTrue(compare(dict(dates=dict(meeting='2025-02-29')),
                                [dict(same,dates=dict(meeting_date='2025-02-29'))]))

    def test_comparison_year_basis_is_distinct(self):
        compare=verification.second_read.compare
        old=dict(dates=dict(fiscal_year=2023,separately_reviewed_source_dates=dict(date_evidence='Cover')))
        fiscal=dict(decision='retain',year_field='fiscal_year',dates=dict(fiscal_year='2023'))
        self.assertEqual(compare(old,[fiscal]),[])
        self.assertTrue(compare(old,[dict(fiscal,dates=dict(fiscal_year='2024'))]))
        self.assertTrue(compare(old,[dict(fiscal,dates=dict(reporting='2023'))]))
        self.assertEqual(compare(dict(dates=dict(issued='2025-05-08')),
            [dict(decision='retain',dates=dict(document_date='2025-05-08'),year_field='document_date')]),[])
        source=dict(dates=dict(issued='2025-05-08',reporting='2024'),year_field='issued')
        answer=dict(decision='retain',dates=dict(reporting_year='2024',issue_date='2025-05-08'),year_field='issue_date')
        self.assertEqual(compare(source,[answer]),[])
        other=dict(answer,year_field='reporting_year')
        self.assertEqual([d['field'] for d in compare(source,[other])],['year_field'])
        changes=compare(dict(dates=dict(issued='2025-05-08'),year_field='issued'),[other])
        self.assertEqual([d['field'] for d in changes],['dates','year_field'])

    def test_opinion_matching_dates_replay(self):
        self.sectional_run(reviewBeforeMerge=True)
        self.overrides['independent']=dict(dates=[dict(field='meeting_date',value='2025-06-12'),
            dict(field='document_date',value='2025-06-15')],year_field='meeting_date',
            coverage=[dict(kind='council',date_field='meeting_date',evidence='p1, quorum')])
        c=self.compare_pending()
        self.assertIn(verification.second_read.DATE_RULES,self.requests['independent']['instructions'])
        self.assertEqual(c['status'],'agreement',c)
        self.assertEqual(c['dateContext'],dict(matched=dict(meeting='2025-06-12'),additional=dict(document_date='2025-06-15')))
        self.assertEqual(c['initialChanges'],[])
        args=dict(self.pending(),comparison=c['id'],checkedOriginal=True,choice='additional',opinionDigest=c['digest'])
        self.manager.command(self.db,args)
        self.assertEqual(self.metadata()['operator_opinion']['readings'][0]['dates']['document_date'],'2025-06-15')

    def test_opinion_legacy_dates_keep_signed_reading(self):
        self.sectional_run(reviewBeforeMerge=True)
        self.overrides['independent']=dict(dates=[dict(field='meeting_date',value='2025-06-12')],
            year_field='meeting_date',coverage=[dict(kind='council',date_field='meeting_date',evidence='p1, quorum')])
        c=self.compare_pending()
        with closing(runs.database()) as control:
            row=runs.merge_queue.detail(self.db,self.ident)
            result={k:c[k] for k in ('changes','initialChanges','evidence')}
            result['changes']=[dict(field='dates',original=dict(meeting='2025-06-12'),reviewer=dict(meeting_date='2025-06-12')),
                               dict(field='coverage',original=dict(council='meeting'),reviewer=dict(council='meeting_date'))]
            saved=L.encode(result)
            with control:
                control.execute("UPDATE verification_jobs SET comparison_result=?,status='differences',message='2 differing field(s).' WHERE id=?",(saved,c['id']))
            verification.second_read.attach(control,[row],True)
            projected=row['comparison']
            self.assertEqual(projected['changes'],[])
            self.assertEqual(projected['status'],'agreement')
            self.assertEqual(projected['digest'],L.sha(saved.encode()))
            self.assertEqual(verification.status(control)['jobs'][0]['message'],'Compared fields agree.')
            self.assertEqual(control.execute('SELECT comparison_result FROM verification_jobs WHERE id=?',(c['id'],)).fetchone()[0],saved)
        self.manager.command(self.db,dict(self.pending(),comparison=c['id'],checkedOriginal=True,
                                        choice='additional',opinionDigest=projected['digest']))

    def test_comparison_structured_sections(self):
        original=dict(dates={'meeting':'2025-06-12'},coverage={})
        first=dict(original,decision='retain')
        other=dict(first,dates={'issued':'2025-06-30','year':'2025'},
                   coverage={'council':{'date_field':'issued'}})
        changes=verification.second_read.compare(original,[first,other,first])
        self.assertEqual(changes,[dict(field='dates',original=original['dates'],
            reviewer=[first['dates'],other['dates'],first['dates']]),
            dict(field='coverage',original={},reviewer=[{},dict(council='issued'),{}])])

    def pending_group(self,count):
        ids=[self.ident]
        for n in range(1,count):
            other=self.f.poll(self.f.route('file',fixture.URL+'?other='+str(n)),fixture.fixture()+str(n).encode())['item']
            process.process(self.db,L.get(self.db,'items',other))
            ids.append(other)
        for start in range(0,count,20):
            items=[dict(id=i,revision=L.get(self.db,'items',i)['revision']) for i in ids[start:start+20]]
            amount=240*len(items)
            self.manager.command(self.db,dict(self.args,items=items,reviewBeforeMerge=True,allowStore=False,
                                             availableCents=amount,limitCents=amount))
            self.manager.verifier.thread.join(30)
        self.assertEqual(len(runs.merge_queue.queue(self.db)),count)
        return [dict(id=i,revision=p['revision'],signature=p['signature']) for i in ids
                for p in [runs.merge_queue.detail(self.db,i)]]

    def test_large_comparison_queue(self):
        items=self.pending_group(27)
        preview=dict(action='comparisonPreview',items=items)
        self.assertEqual(self.manager.command(self.db,preview)['calls'],27)
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(preview,items=items*2))
        args=dict(self.args,items=items,compare=True,reviewBeforeMerge=True,allowStore=False,
                  limitCents=1620,availableCents=1620)
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(args,allowStore=True,reviewBeforeMerge=False))
        batch=self.manager.command(self.db,args)['batch']
        self.manager.verifier.thread.join(45)
        with closing(runs.database()) as db:
            jobs=db.execute('SELECT item,status,hold FROM verification_jobs WHERE batch=? ORDER BY id',(batch,))
            self.assertEqual([tuple(x) for x in jobs],[(i['id'],'agreement',1) for i in items])
        self.assertEqual(len(runs.merge_queue.queue(self.db)),27)

    def comparison_pair(self):
        other=self.f.poll(self.f.route('file',fixture.URL+'?other'),fixture.fixture()+b'\n')['item']
        process.process(self.db,L.get(self.db,'items',other))
        items=[dict(id=i,revision=L.get(self.db,'items',i)['revision']) for i in (self.ident,other)]
        self.manager.command(self.db,dict(self.args,items=items,reviewBeforeMerge=True,allowStore=False,
                                         availableCents=480,limitCents=480))
        self.manager.verifier.thread.join(20)
        for entry in items:
            p=runs.merge_queue.detail(self.db,entry['id'])
            entry.update(revision=p['revision'],signature=p['signature'])
        return dict(self.args,items=items,compare=True,reviewBeforeMerge=True,allowStore=False,limitCents=120)

    def test_opinion_local_failure_continues_and_recovers_saved_reply(self):
        args=self.comparison_pair()
        compare=verification.second_read.compare
        fail=[True]
        def once(*a):
            if fail:
                fail.pop()
                raise RuntimeError('unexpected local comparison error')
            return compare(*a)
        with patch.object(verification.second_read,'compare',side_effect=once):
            self.manager.command(self.db,args)
            self.manager.verifier.thread.join(20)
        with closing(runs.database()) as control:
            jobs=[j for j in verification.status(control)['jobs'] if j['comparison']]
            self.assertEqual([(j['status'],j['calls']) for j in jobs],[('needs review',1),('agreement',1)])
            jid=jobs[0]['id']
            with patch.object(review_model,'call',side_effect=AssertionError('Duplicate call')):
                self.assertEqual(verification.recover_comparison(self.db,control,jid)[0],'agreement')
                with self.assertRaisesRegex(ValueError,'unfinished'):
                    verification.recover_comparison(self.db,control,jid)
        self.assertEqual(len(runs.merge_queue.queue(self.db)),2)
        self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())

    def test_timeout_protects_uncertain_request_but_continues_next_document(self):
        args=self.comparison_pair()
        call=review_model.call
        seen=[]
        def once(*a):
            seen.append(1)
            if len(seen)==1:
                raise TimeoutError('Codex timed out')
            return call(*a)
        with patch.object(review_model,'call',side_effect=once):
            self.manager.command(self.db,args)
            self.manager.verifier.thread.join(20)
        with closing(runs.database()) as control:
            jobs=[j for j in verification.status(control)['jobs'] if j['comparison']]
            self.assertEqual([(j['status'],j['calls']) for j in jobs],[('needs review',1),('agreement',1)])
            self.assertIsNone(control.execute('SELECT inputs FROM verification_calls WHERE job=?',(jobs[0]['id'],)).fetchone()[0])
        self.assertEqual(len(seen),2)
        self.assertEqual(len(runs.merge_queue.queue(self.db)),2)

    def test_opinion_unconfirmed_request_stops_and_cannot_replay(self):
        args=self.comparison_pair()
        self.response.status=403
        self.manager.command(self.db,args)
        self.manager.verifier.thread.join(20)
        with closing(runs.database()) as control:
            jobs=[j for j in verification.status(control)['jobs'] if j['comparison']]
            self.assertEqual([(j['status'],j['calls']) for j in jobs],[('needs review',1),('interrupted',0)])
            with patch.object(review_model,'call',side_effect=AssertionError('Duplicate call')):
                with self.assertRaisesRegex(ValueError,'Missing saved opinion'):
                    verification.recover_comparison(self.db,control,jobs[0]['id'])

    def test_multiple_adoptions_recovered_from_receipts(self):
        self.sectional_run(reviewBeforeMerge=True)
        claims=[dict(kind='adoption',date_field=k,evidence='Vote '+k) for k in ('annual','revision')]
        self.overrides['independent']=dict(coverage=claims,year_field='annual',
            dates=[dict(field='annual',value='2026'),dict(field='revision',value='2025')])
        submission=review_model.submission
        def old_rule(*args):
            submission(*args)
            raise ValueError('Invalid or duplicate evidence reference.')
        with patch.object(review_model,'submission',side_effect=old_rule):
            result=self.compare_pending()
        self.assertEqual(result['status'],'uncertain')
        with closing(runs.database()) as control,patch.object(review_model,'call',side_effect=AssertionError('Paid retry')):
            self.assertEqual(verification.repair_comparisons(self.db,control),{})
            row=runs.merge_queue.detail(self.db,self.ident)
            verification.second_read.attach(control,[row],True)
            c=row['comparison']
            self.assertEqual(c['status'],'differences')
            self.assertEqual(c['priorIssues'][0]['section'],1)
            self.assertTrue(c['scope'])
            self.assertEqual(verification.repair_comparisons(self.db,control),{})
        self.assertEqual(review.coverage_fields({'adoption':claims}),{'adoption':['annual','revision']})

    def test_opinion_incomplete_section_cannot_agree(self):
        self.sectional_run(reviewBeforeMerge=True)
        self.overrides['independent']=dict(all_pages_inspected=False)
        result=self.compare_pending()
        self.assertEqual(result['status'],'uncertain')
        self.assertEqual(result['issues'][0]['section'],1)
        self.assertEqual(result['evidence'],[])

    def test_incomplete_section_leaves_next_section_visible(self):
        self.sectional_run(reviewBeforeMerge=True)
        original=verification.second_read.model.submission
        seen=[]
        def partial(*args):
            seen.append(1)
            if len(seen)==1:
                raise ValueError('Incomplete section')
            return original(*args)
        entry=self.pending()
        items=[dict(id=self.ident,revision=entry['revision'],signature=entry['signature'])]
        args=dict(self.args,items=items,compare=True,reviewBeforeMerge=True,allowStore=False,limitCents=120)
        with patch.object(verification.second_read,'WIDTH',1),patch.object(review_model,'submission',side_effect=partial):
            self.manager.command(self.db,args)
            self.manager.verifier.thread.join(15)
        with closing(runs.database()) as control:
            row=runs.merge_queue.detail(self.db,self.ident)
            verification.second_read.attach(control,[row],True)
        result=row['comparison']
        self.assertEqual(result['status'],'uncertain')
        self.assertEqual(result['calls'],2)
        self.assertEqual([r['section'] for r in result['issues']],[1])
        self.assertEqual(result['issues'][0]['reason'],'Printed decision')
        self.assertEqual([r['section'] for r in result['evidence']],[2])

    def test_comparison_multiple_sections(self):
        self.sectional_run(reviewBeforeMerge=True)
        entry=self.pending()
        items=[dict(id=self.ident,revision=entry['revision'],signature=entry['signature'])]
        seen=[]
        def read_section(body,key,usage):
            self.assertIn(verification.second_read.SECTION_SCOPE,body['instructions'])
            content=body['input'][0]['content']
            count=sum(v['type']=='input_image' for v in content)
            seen.append(count)
            self.http.request(body=L.encode(body))
            answer=json.loads(json.loads(self.answer(0))['output'][0]['content'][0]['text'])
            answer['page_checks']=answer['page_checks'][:count]
            usage(50,10)
            return answer,dict(rendered_pages=count,response_id='comparison',model=body['model'])
        with patch.object(verification.second_read,'WIDTH',1),patch.object(review_model,'call',side_effect=read_section):
            preview=self.manager.command(self.db,dict(action='comparisonPreview',items=items))
            self.assertEqual(preview['calls'],2)
            args=dict(self.args,items=items,compare=True,reviewBeforeMerge=True,allowStore=False,limitCents=120)
            self.manager.command(self.db,args)
            self.manager.verifier.thread.join(15)
        self.assertEqual(seen,[1,2])
        with closing(runs.database()) as control:
            row=runs.merge_queue.detail(self.db,self.ident)
            verification.second_read.attach(control,[row],True)
            self.assertEqual(row['comparison']['status'],'agreement',row['comparison'])
            self.assertEqual(len(row['comparison']['evidence']),2)
        self.assertFalse(self.f.arc.execute('SELECT * FROM documents').fetchone())

    def test_store_lane_checkpoint(self):
        with patch.object(review,'store',side_effect=ValueError('Cannot import')):
            self.manager.command(self.db,self.args)
            self.manager.verifier.thread.join(15)
        with self.db:
            self.db.execute("UPDATE issues SET resolved=1 WHERE category='Storage'")
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'store')
        spec=dict(city=fixture.CITY,workflow='complete',lanes=['store'],undated=True,reviewBeforeMerge=True)
        self.manager.command(self.db,dict(action='start',spec=spec,allowStore=False))
        with closing(runs.database()) as control:
            self.manager.tick(control)
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')
        self.assertFalse(self.f.arc.execute('SELECT * FROM documents').fetchone())

    def test_comparison_agreement(self):
        self.sectional_run(reviewBeforeMerge=True)
        result=self.compare_pending()
        self.assertEqual(result['status'],'agreement',result)
        self.assertEqual(result['changes'],[])
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')

    def test_comparison_uncertain(self):
        self.sectional_run(reviewBeforeMerge=True)
        self.overrides['independent']=dict(decision='unable_to_judge',uncertainty='Ambiguous source')
        result=self.compare_pending()
        self.assertEqual(result['status'],'uncertain',result)
        self.assertEqual(result['changes'][0]['field'],'decision')
        self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())

    def test_exclusion_visible_in_queue_and_stale_after_reopening(self):
        self.sectional_run(reviewBeforeMerge=True)
        self.overrides['independent']=dict(decision='exclude')
        result=self.compare_pending()
        self.assertTrue(result['excludes'])
        self.assertNotIn('scope',result)
        with closing(runs.database()) as control:
            rows=runs.merge_queue.queue(self.db)
            verification.second_read.attach(control,rows)
            self.assertTrue(rows[0]['comparison']['excludes'])
            self.assertNotIn('evidence',rows[0]['comparison'])
            for decision in ('reject','reopen'):
                self.manager.command(self.db,dict(self.pending(),decision=decision,comparison=result['id'],reason='Review'))
            detail=runs.merge_queue.detail(self.db,self.ident)
            verification.second_read.attach(control,[detail],True)
            self.assertTrue(detail['comparison']['previousRevision'])
            self.assertNotIn('scope',detail['comparison'])

    def test_archive_route(self):
        self.legacy()
        spec=dict(city=fixture.CITY,classModel='gpt-5.4',lanes=['file','process','classify'])
        job=dict(id=123,**{'pass':1},spec=spec)
        with closing(runs.database()) as control:
            for key in ('same_bytes','item'):
                runs.log(control,job,'file',1,'fixture','ok',{key:self.ident})
                spec['sectional']=False
                self.assertIsNone(runs.pipeline_next(control,self.db,job))
                spec['sectional']=True
                self.assertEqual(runs.pipeline_next(control,self.db,job),('classify',self.ident))
            with self.f.arc:
                self.f.arc.execute("UPDATE documents SET retrieval_status='sealed_not_opened'")
            self.assertIsNone(runs.pipeline_next(control,self.db,job))

    @patch.object(sections,'WIDTH',1)
    def test_concurrent_archive_edit(self):
        old=self.legacy()
        def edit(*args):
            if not old.get('source_topics'):
                old['source_topics']=['existing']
                with self.f.arc:
                    self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(old),))
            return self.topic_response(*args)
        with patch.object(review_model,'call',side_effect=edit):
            job=self.sectional_run()
        self.assertEqual(job['status'],'paused')
        self.assertEqual(self.metadata(),old)

    @patch.object(sections,'WIDTH',1)
    def test_legacy(self):
        old=self.legacy()
        before=list(self.f.arc.execute('SELECT * FROM pages'))
        with patch.object(review_model,'call',side_effect=self.topic_response) as api:
            job=self.sectional_run()
            self.assertEqual(job['status'],'finished',job)
            self.assertEqual(api.call_count,5)
        new=self.metadata()
        self.assertEqual(new.pop('source_topics'),['library'])
        self.assertEqual(new.pop('collection_topic_review')['sections'][1]['selected'],'independent')
        self.assertEqual(old,new)
        self.assertEqual(before,list(self.f.arc.execute('SELECT * FROM pages')))
        self.assertEqual(sections.units(L.get(self.db,'items',self.ident)),0)
        self.assertEqual(job['results']['imports'],0)

    @patch.object(sections,'WIDTH',1)
    def test_legacy_budget(self):
        old=self.legacy()
        job=self.sectional_run(72,capped_fixture=True)
        self.assertEqual(job['status'],'paused',job)
        self.assertIn('$1.44',job['message'])
        self.assertFalse(self.http.request.called)
        self.assertEqual(self.metadata(),old)

    @patch.object(sections,'WIDTH',1)
    def test_new_collection_classification_at_zero_estimated_credit(self):
        self.legacy()
        with patch.object(review_model,'call',side_effect=self.topic_response) as api:
            job=self.sectional_run(0)
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual(api.call_count,5)
        with closing(runs.database()) as control:
            self.assertEqual(runs.api_credit(control)['available'],0)
            self.assertGreater(runs.batch_budget(control,job['id'])['spent'],0)

    def economy_response(self,body,key,usage):
        content=body['input'][0]['content']
        images=sum(c['type']=='input_image' for c in content)
        phase=body['text']['format']['name']
        if not images:
            self.assertEqual(phase,'topics_initial')
            data=json.loads(content[0]['text'])
            self.assertEqual(data['page'],1)
            self.assertIn('open the library',data['extracted_text'])
            quote='open the library'
            answer=dict(page_checks=[dict(page=1,observation=quote)],all_pages_inspected=True,
                        reason='Vote on page 1',evidence=quote,certain=True,
                        topics=[dict(label='library',page=1,quote=quote)])
            usage(50,10)
        else:
            # Independent requests contain only the original, never the draft.
            answer,_=self.topic_response(body,key,usage)
        return answer,dict(rendered_pages=images,model=body['model'],effort=body['reasoning']['effort'],
                           response_id='fixture',input_tokens=50,output_tokens=10,
                           request_sha256=L.sha(L.encode(body).encode()))

    @patch.object(sections,'WIDTH',1)
    def test_economy_budget_and_exact_resume(self):
        old=self.legacy()
        with patch.object(review_model,'call',side_effect=self.economy_response) as calls,closing(runs.database()) as c:
            job=self.sectional_run(96,capped_fixture=True,classModel='gpt-5.4',completeArchive=True,economy=True,reviewBeforeMerge=True)
            run=job['id']
            self.assertEqual(job['status'],'paused',job['message'])
            self.assertIn('topics 2-2 initial',job['message'])
            self.assertEqual((calls.call_count,job['failures']),(2,0))
            self.assertEqual(self.metadata(),old)
            self.assertEqual(runs.recovery(c,run)['saved'],2)
            self.assertEqual(runs.batch_budget(c,run)['held'],0)
            self.refresh_credit(120)
            self.manager.command(self.db,dict(action='budget',batch=run,previous=96,cents=120))
            self.manager.command(self.db,dict(action='resume',batch=run))
            self.manager.tick(c)
            self.manager.tick(c)
            self.assertEqual([call.args[0]['model'] for call in calls.call_args_list],['gpt-5.4-mini']*4+['gpt-5.4'])
            self.assertEqual(runs.class_usage(c,run=run),(605000,0,250,50))
            usage=verification.status(c)['jobs'][0]
            self.assertAlmostEqual(usage['cost'],.000605)
            self.assertEqual(set(usage['models']),{'gpt-5.4-mini','gpt-5.4'})
            self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')
            self.assertEqual(self.metadata(),old)

    @patch.object(sections,'WIDTH',1)
    def test_economy_opt_in_existing_pause_and_503(self):
        old=self.legacy()
        job=self.sectional_run(240,capped_fixture=True,classModel='gpt-5.4',completeArchive=True,reviewBeforeMerge=True)
        self.assertEqual(job['status'],'paused')
        self.assertFalse(self.http.request.called)
        run=job['id']
        self.manager.command(self.db,dict(action='resume',batch=run,economy=True))
        with closing(runs.database()) as c:
            def outage(body,key,usage):
                self.assertEqual(body['model'],'gpt-5.4-mini')
                self.assertEqual(runs.batch_budget(c,run)['held'],960000000)
                raise review_model.ServiceUnavailable('Review API returned HTTP 503. No response.')
            with patch.object(review_model,'call',side_effect=outage):
                self.manager.tick(c)
            pending=runs.recovery(c,run)
            self.assertEqual(pending['retryCents'],18)
            self.assertEqual(runs.batch_budget(c,run)['held'],180000000)
            with self.assertRaisesRegex(ValueError,'paid retry'):
                self.manager.command(self.db,dict(action='resume',batch=run))
            self.manager.command(self.db,dict(action='resume',batch=run,retryJobs=[pending['retry']]))
            with patch.object(review_model,'call',side_effect=self.economy_response):
                self.manager.tick(c)
            self.assertEqual(runs.class_usage(c,run=run),(605000,180000000,250,50))
            self.assertEqual(self.metadata(),old)
            self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')

    @patch.object(sections,'WIDTH',1)
    def test_economy_defer_and_continue(self):
        self.legacy()
        newer=self.f.poll(self.f.route('file','https://example.test/files/new.pdf'),fixture.fixture()+b'\n')['item']
        process.process(self.db,L.get(self.db,'items',newer))
        with self.db:
            self.db.execute('UPDATE items SET priority=-1 WHERE id=?',(newer,))
        with patch.object(review_model,'call',side_effect=self.economy_response) as calls,closing(runs.database()) as c:
            job=self.sectional_run(120,capped_fixture=True,classModel='gpt-5.4',completeArchive=True,economy=True,reviewBeforeMerge=True)
            self.assertEqual((job['budgetDeferred'],calls.call_count),(1,5),job['message'])
            self.assertEqual(L.get(self.db,'items',self.ident)['step'],'merge')
            self.assertEqual(L.get(self.db,'items',newer)['step'],'initial')
            self.manager.tick(c)
            self.assertEqual(runs.activity(c,ident=job['id'])['runs'][0]['status'],'paused')
            self.refresh_credit(300)
            self.manager.command(self.db,dict(action='budget',batch=job['id'],previous=120,cents=300))
            self.manager.command(self.db,dict(action='resume',batch=job['id']))
        with closing(runs.database()) as c:
            self.manager.tick(c)
            self.manager.tick(c)
            finished=runs.activity(c,ident=job['id'])['runs'][0]
            self.assertEqual((finished['status'],finished['budgetDeferred']),('finished',0),finished['message'])
            self.assertEqual(L.get(self.db,'items',newer)['step'],'merge')

    @patch.object(sections,'WIDTH',1)
    def test_economy_ambiguous_draft_cannot_win(self):
        old=self.legacy()
        def uncertain(body,key,usage):
            answer,receipt=self.economy_response(body,key,usage)
            name=body['text']['format']['name']
            if name=='topics_initial':
                answer['certain']=False
            if name=='topics_adjudicate':
                answer['choose']='initial'
            return answer,receipt
        with patch.object(review_model,'call',side_effect=uncertain) as calls:
            job=self.sectional_run(120,classModel='gpt-5.4',completeArchive=True,economy=True)
            self.assertEqual(calls.call_count,3)
            self.assertEqual(calls.call_args.args[0]['model'],'gpt-5.4')
            self.assertEqual(self.metadata(),old)
            self.assertEqual(job['incomplete'],1)

    @patch.object(sections,'WIDTH',1)
    def test_legacy_missing_evidence(self):
        old=self.legacy()
        def incomplete(*args):
            answer,receipt=self.topic_response(*args)
            if answer['page_checks'][0]['page']==2:
                answer['page_checks']=[]
            return answer,receipt
        with patch.object(review_model,'call',side_effect=incomplete):
            job=self.sectional_run()
        self.assertEqual(job['status'],'paused')
        self.assertIn('Missing page evidence',job['message'])
        self.assertEqual(old,self.metadata())

    def test_new_sections(self):
        self.check_new_sections(manual=False)

    def test_documents_section_preview_and_start(self):
        self.check_new_sections(manual=True)

    def test_later_section_refusal_blocks_whole_document(self):
        self.check_new_sections(False,refusal=True)

    def test_conflicting_dates_across_sections_hold_only_that_pdf(self):
        self.check_new_sections(False,conflict=True)

    def test_section_abstention_keeps_the_original_out_of_import(self):
        self.check_new_sections(False,decline=True)

    def check_new_sections(self,manual,refusal=False,conflict=False,decline=False):
        import pymupdf
        with pymupdf.open(stream=fixture.fixture(),filetype='pdf') as pdf:
            for _ in range(23):
                pdf.fullcopy_page(0)
            item=self.f.poll(self.f.route('file',fixture.URL+'?extended'),pdf.tobytes())['item']
        process.process(self.db,L.get(self.db,'items',item))
        with self.db:
            L.change(self.db,self.ident,'held','closed','Only run the long fixture')
        def send(body,key,usage):
            content=body['input'][0]['content']
            count=len(content)//2
            data=json.loads(content[0]['text'])
            self.http.request(body=L.encode(body))
            result=json.loads(self.answer(0))
            answer=json.loads(result['output'][0]['content'][0]['text'])
            answer['page_checks']=[dict(page=n,observation='Library') for n in range(1,count+1)]
            if 'dates' in answer and 'pages 13 through 24' in body['instructions']:
                if conflict:
                    answer['dates'][0]['value']='2025-06-13'
                if decline:
                    answer.update(decision='unable_to_judge',uncertainty='Missing date',topics=[],dates=[])
            if 'candidate' in data:
                answer['excerpts'][0]['section']=min(data['candidate'],key=int)
            if 'excerpts' in data:
                answer['observations'][0]['section']=next(iter(data['excerpts']))
                if refusal and '13' in data['excerpts']:
                    answer['accept']=False
            usage(50,10)
            return answer,dict(rendered_pages=count,response_id='fixture',model=body['model'],effort='medium')
        with patch.object(review_model,'call',side_effect=send) as api:
            if manual:
                entries=[dict(id=item,revision=L.get(self.db,'items',item)['revision'])]
                units=verification.selection_units(self.db,entries)
                self.assertEqual(units,[3])
                self.args.update(items=entries,model='gpt-5.4-mini',effort='medium',reviewUnits=[1],limitCents=72)
                with self.assertRaisesRegex(ValueError,'Section count changed'):
                    self.manager.command(self.db,self.args)
                self.args.update(reviewUnits=units)
                with self.assertRaisesRegex(ValueError,'reservation changed'):
                    self.manager.command(self.db,self.args)
                api.assert_not_called()
                self.args.update(limitCents=216)
                self.finish('stored')
            else:
                job=self.sectional_run()
                self.assertEqual(job['status'],'finished',job)
            self.assertEqual(api.call_count,6 if conflict or decline else 9)
        if conflict or decline:
            self.assertEqual((job['heldReviews'],job['completion']),(1,'Finished with gaps'))
            history=review.record(self.db,item)
            self.assertEqual(set(history),{'initial','independent'})
            for entry in history.values():
                self.assertEqual(entry['body']['decision'],'unable_to_judge')
                self.assertEqual(len(entry['body']['sections']),3)
                self.assertIn('could not be retained' if decline else 'Conflicting document identity',entry['body']['reason'])
                self.assertFalse(entry['body']['topics'])
            self.assertFalse(self.f.arc.execute('SELECT * FROM documents').fetchone())
            return
        if refusal:
            self.assertEqual(L.get(self.db,'items',item)['stage'],'held')
            self.assertFalse(review.record(self.db,item)['proof']['body']['accept'])
            self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())
            return
        self.assertEqual(self.metadata()['source_topics'],['library'])
        proof=review.record(self.db,item)['proof']['body']
        self.assertEqual(set(proof['observations']),{'1','13','25'})
        self.assertEqual(len(proof['sections']),3)

    def test_pipeline(self):
        spec=dict(city=fixture.CITY,workflow='complete',lanes=['process','classify'],undated=True,
                  classModel='gpt-5.4-mini',classEffort='medium',grantUntil='2099-01-01',budgetCents=72)
        with self.db:
            L.change(self.db,self.ident,'downloaded','process','Reprocess fixture')
        args=dict(action='start',spec=spec,allowAPI=True,availableCents=72,apiKey=self.args['apiKey'])
        with self.assertRaisesRegex(ValueError,'sending'):
            self.manager.command(self.db,args)
        ident=self.manager.command(self.db,dict(args,shareOriginals=True,allowStore=True))['id']
        with closing(runs.database()) as db:
            for _ in range(3):
                self.manager.tick(db)
            job=runs.activity(db,ident=ident)['runs'][0]
            self.assertEqual(job['status'],'finished',job)
            self.assertEqual(job['counts'],dict(process=1,classify=1))
            self.assertEqual(job['input_tokens'],150)
            self.assertEqual(job['budget']['spent'],247500)
            self.assertEqual(job['budget']['held'],0)
            self.assertIn('classify',dashboard.history_files(self.db,db,dict(run=ident))['files'][0]['stages'])
        self.assertEqual(list(self.requests),['initial','independent','proof'])
        self.assertEqual(L.get(self.db,'items',self.ident)['stage'],'stored')
        self.assertEqual(job['results']['imports'],1)
        self.assertEqual(self.f.arc.execute('SELECT count(*) FROM documents').fetchone()[0],1)

    def full_collection(self,autoReview=False,allowCodex=False,**options):
        spec=dict(city=fixture.CITY,workflow='complete',lanes=['register','file','process','classify'],
                  undated=True,classModel='gpt-5.4-mini',classEffort='medium',finishSaved=True,
                  sectional=True,completeArchive=True,reviewBeforeMerge=True,
                  grantUntil='2099-01-01',budgetCents=240)
        spec.update(options)
        args=dict(self.args,action='start',spec=spec,allowStore=not spec['reviewBeforeMerge'],
                  autoReview=autoReview,allowCodex=allowCodex)
        ident=self.manager.command(self.db,args)['id']
        with closing(runs.database()) as control:
            for _ in range(8):
                self.manager.tick(control)
                job=runs.activity(control,ident=ident)['runs'][0]
                if job['status']!='queued':
                    break
            self.assertEqual(job['status'],'finished',job)
            return job

    def test_full_register_explanation_and_saved_retry(self):
        # Replay an older run that deferred a URL known only to the ledger.
        with self.db:
            self.db.execute('DELETE FROM sources')
            self.db.execute("UPDATE items SET years=?", (L.encode(['2025']),))
        self.f.route('register','https://example.test/index')
        data=b'<a href="/files/a.pdf">Meeting 2025</a><a href="/old.pdf">2021</a><a href="/x.pdf">Minutes</a>'
        def register(row,hosts):
            self.assertEqual(row['kind'],'register')
            return data,dict(final_url=row['url'],request_url=row['url'],http_status=200,
                             media='text/html',authentication='none')
        with patch('intake.fetch',side_effect=register):
            prior=self.full_collection(finishSaved=False,undated=False,mode='due')
            self.assertEqual(prior['localFiles'],0)
            self.assertEqual(prior['completion'],'Finished with gaps')
            self.assertEqual(prior['linksReport']['counts'],dict(deferred=1,year=1,undated=1))
            job=self.full_collection(undated=False)
        self.assertEqual(job['localFiles'],1)
        self.assertEqual(job['waitingMerge'],1)
        self.assertEqual(job['results']['deliveries'],0)
        with closing(runs.database()) as control:
            links=dashboard.history_files(self.db,control,dict(run=prior['id']))
            self.assertEqual(links['linksReport'],prior['linksReport'])
            self.assertCountEqual([link['reason'] for link in links['links']],['year','undated','deferred'])
        self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())

    def test_full_saved_first_and_quick_cap(self):
        other=self.f.poll(self.f.route('file',fixture.URL+'?other'),fixture.fixture()+b'\n')['item']
        with patch('intake.fetch',side_effect=AssertionError('Unexpected fetch')):
            job=self.full_collection(workflow='quick',documents=1)
        self.assertEqual(job['localFiles'],1)
        self.assertEqual(job['waitingMerge'],1)
        self.assertEqual(job['results']['deliveries'],0)
        self.assertEqual(job['counts'],dict(process=1,classify=1))
        self.assertEqual(L.get(self.db,'items',other)['step'],'merge')
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'initial')
        self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())

    def test_full_date_gate(self):
        job=self.full_collection(end=2024,reviewBeforeMerge=False)
        self.assertEqual(job['outside'],1,job)
        self.assertFalse(job['incomplete'])
        self.assertFalse(self.f.arc.execute('SELECT 1 FROM documents').fetchone())
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'store')

    def test_full_scan_date_gate(self):
        old=self.archived_scan()
        # Without a link year the classifier must find the date on the scan.
        with self.db:
            self.db.execute("UPDATE items SET years='[]' WHERE id=?",(self.ident,))
        with patch.object(review_model,'call',side_effect=self.archive_answer):
            job=self.full_collection(end=2024)
        self.assertEqual(job['outside'],1,job)
        self.assertEqual(self.metadata(),old)
        self.assertEqual(job['waitingMerge'],0)

    def test_full_resumes_discovered_archive_gap(self):
        # Original already in the archive, no Collection Desk delivery for
        # this URL. Only the archive's missing fields warrant a new fetch.
        self.finish('stored')
        original=L.get(self.db,'items',self.ident)
        raw=Path(original['path']).read_bytes()
        with self.db:
            for table in ('reviews','links','items','sources'):
                self.db.execute('DELETE FROM '+table)
        ref=self.f.route('file',fixture.URL)
        with self.db:
            self.db.execute("UPDATE sources SET origin='register',due=9999999999 WHERE id=?",(ref,))
        spec=dict(scope.DEFAULT,city=fixture.CITY,finishSaved=True,completeArchive=True,sectional=True,
                  undated=True,lanes=['file','process','classify'])
        self.assertEqual(scope.preview(self.db,spec)['counts']['file'],0)
        meta=self.metadata()
        del meta['source_topics']
        with self.f.arc:
            self.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(meta),))
        self.assertEqual(scope.preview(self.db,spec)['counts']['file'],1)
        self.assertEqual(scope.preview(self.db,dict(spec,finishSaved=False))['counts']['file'],0)
        with self.db:
            self.db.execute('UPDATE sources SET attempts=1')
        self.assertEqual(scope.preview(self.db,spec)['counts']['file'],0)
        with self.db:
            self.db.execute('UPDATE sources SET attempts=0')
        receipt=dict(final_url=fixture.URL,request_url=fixture.URL,http_status=200,
                     media='application/pdf',authentication='none')
        with patch('intake.fetch',return_value=(raw,receipt)) as fetch,patch.object(
                review_model,'call',side_effect=self.archive_answer):
            job=self.full_collection(mode='due')
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(job['waitingMerge'],1,job)
        self.assertEqual(job['results']['deliveries'],1)
        self.assertEqual(self.metadata(),meta)

    def test_download_to_classification_with_pause_and_budget(self):
        # An earlier unclassified file is outside a new full cycle.
        url='https://example.test/files/new.pdf'
        self.f.route('file',url)
        spec=dict(city=fixture.CITY,workflow='quick',documents=1,lanes=['register','file','process','classify'],
                  undated=True,classModel='gpt-5.4-mini',classEffort='medium',
                  grantUntil='2099-01-01',budgetCents=100)
        args=dict(action='start',spec=spec,allowAPI=True,availableCents=100,apiKey=self.args['apiKey'],
                  shareOriginals=True,allowStore=True)
        ident=self.manager.command(self.db,args)['id']
        raw=fixture.fixture()+b'\n'
        receipt=dict(final_url=url,request_url=url,http_status=200,media='application/pdf',authentication='none')
        cmd=lambda action,**kw:self.manager.command(self.db,dict(action=action,batch=ident,**kw))
        with closing(runs.database()) as db, patch('intake.fetch',return_value=(raw,receipt)) as fetch:
            with db:
                db.execute("DELETE FROM desk_settings WHERE name=?",(f'unlimited-classification-{ident}',))
            self.manager.tick(db)
            cmd('pause')
            cmd('resume')
            self.manager.tick(db)
            cmd('budget',previous=100,cents=71)
            self.manager.tick(db)
            self.assertEqual(runs.activity(db,ident=ident)['runs'][0]['status'],'paused')
            self.assertFalse(self.http.request.called)
            cmd('budget',previous=71,cents=100)
            cmd('resume')
            self.manager.tick(db)
            self.manager.tick(db)
            job=runs.activity(db,ident=ident)['runs'][0]
            self.assertEqual(job['status'],'finished',job)
            self.assertEqual(job['counts'],dict(file=1,process=1,classify=1))
            self.assertEqual(job['results']['imports'],1)
            self.assertEqual(fetch.call_count,1)
            result=dashboard.history_files(self.db,db,dict(run=ident))['files'][0]
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'initial')
        item=dashboard.detail(self.db,'item',result['id'])
        self.assertEqual(item['stage'],'stored')
        self.assertEqual(item['reviewed']['role'],'minutes')
        self.assertIn('7 to 1',item['checkedText']['1'])
        self.assertEqual(item['classificationModel']['effort'],'medium')
        self.assertEqual(item['classificationSource'],'initial')

    def test_classification_separate_from_planning(self):
        spec=dict(city=fixture.CITY,workflow='complete',lanes=['classify'],undated=True,
                  provider='responses',model='gpt-5.4-nano',effort='low',topics=['library'],
                  classModel='gpt-5.4-mini',classEffort='high',grantUntil='2099-01-01',budgetCents=100)
        args=dict(action='start',spec=spec,allowAPI=True,shareOriginals=True,allowStore=True,
                  availableCents=100,apiKey=self.args['apiKey'])
        with self.db:
            self.db.execute("UPDATE items SET title='Library report' WHERE id=?",(self.ident,))
        ident=self.manager.command(self.db,args)['id']
        def planner(spec,packet,key,record_usage):
            self.assertEqual(spec['model'],'gpt-5.4-nano')
            record_usage(10,4)
            return dict(aliases=[],routes=[],provider='responses')
        with closing(runs.database()) as db,patch('api_plan.plan',side_effect=planner) as call:
            for _ in range(3):
                self.manager.tick(db)
            job=runs.activity(db,ident=ident)['runs'][0]
            self.assertEqual(job['status'],'finished',job)
            self.assertEqual(call.call_count,1)
            self.assertEqual(job['results']['imports'],1)
            self.assertEqual(job['input_tokens'],160)
            self.assertEqual(job['budget']['spent'],254500)
            self.assertEqual(job['budget']['held'],0)
        self.assertEqual(self.requests['proof']['model'],'gpt-5.4-mini')
        self.assertEqual(self.requests['proof']['reasoning']['effort'],'high')

    def test_source_review_and_import(self):
        query={'item':self.ident}
        doc=reader.load(self.db,query)
        self.assertEqual(doc['kind'],'candidate')
        self.assertIn('7 to 1',doc['packet']['sections']['1'])
        self.assertTrue(reader.original_bytes(self.db,query).startswith(b'%PDF'))
        self.assertEqual(reader.tables(self.db,dict(query,section=1)),[])
        self.assertEqual(self.finish('stored')['calls'],3)
        self.assertEqual(list(self.requests),['initial','independent','proof'])
        for step,body in self.requests.items():
            self.assertEqual((body['model'],body['reasoning']['effort'],body['store']),('gpt-5.4','high',False))
            content=body['input'][0]['content']
            self.assertEqual(len([c for c in content if c['type']=='input_image']),2)
            self.assertNotIn('previous_response_id',body)
            evidence=json.loads(content[0]['text'])
            self.assertEqual('candidate' in evidence,step=='initial')
            self.assertEqual('excerpts' in evidence,step=='proof')
            self.assertNotIn('competing',evidence)
        item=L.get(self.db,'items',self.ident)
        self.assertEqual(item['stage'],'stored')
        archived=reader.load(self.db,dict(doc=item['doc']))
        self.assertEqual(archived['kind'],'archive')
        self.assertEqual(archived['packet']['sections']['1'],doc['packet']['sections']['1'])
        self.assertEqual(archived['packet']['sections']['2'],'')
        self.assertEqual(self.f.arc.execute('SELECT count(*) FROM page_search').fetchone()[0],1)
        self.assertFalse(dashboard.detail(self.db,'item',self.ident)['verifiable'])
        with closing(runs.database()) as control:
            self.assertEqual(runs.activity(control)['usage'],dict(calls=3,inputs=150,outputs=30))
            spec=scope.validate(self.db,dict(city=fixture.CITY,lanes=['process','store'],topics=['library']))
            job=dict(id=1,spec=spec,plan={},**{'pass':1})
            self.assertFalse(runs.successful_work(control,job,self.db))
            runs.log(control,job,'process',self.ident,'example','ok',dict(candidate=True))
            self.assertTrue(runs.successful_work(control,job,self.db))
            spec['topics']=['bicycle']
            self.assertFalse(runs.successful_work(control,job,self.db))
        self.assertEqual(dashboard.detail(self.db,'item',self.ident)['reviewed']['role'],'minutes')

    def check_option(self,model,effort,cents):
        self.args.update(model=model,effort=effort,limitCents=cents,availableCents=cents)
        job=self.finish('stored')
        self.assertEqual((job['model'],job['effort']),(model,effort))
        for step,body in self.requests.items():
            self.assertEqual((body['model'],body['reasoning']['effort']),(model,effort))
            receipt=review.record(self.db,self.ident)[step]['body']['receipt']
            self.assertEqual(receipt['effort'],effort)
            self.assertTrue(receipt['model'].startswith(model+'-'))

    def test_mini(self):
        self.check_option('gpt-5.4-mini','medium',72)

    def test_nano(self):
        self.check_option('gpt-5.4-nano','low',20)

    def test_disagreement(self):
        self.overrides['initial']=dict(role='agenda')
        self.assertEqual(self.finish('stored')['calls'],4)
        self.assertEqual(list(self.requests),['initial','independent','adjudicate','proof'])
        h=review.record(self.db,self.ident)
        self.assertEqual(h['initial']['body']['role'],'agenda')
        self.assertEqual(h[review.winner(h)]['body']['role'],'minutes')
        self.assertEqual(len(set(v['agent'] for v in h.values())),3)
        self.assertEqual(json.loads(self.f.arc.execute('SELECT metadata_json FROM documents').fetchone()[0])['document_type'],'minutes')

    def test_proof_rejected(self):
        self.overrides['proof']=dict(accept=False)
        self.finish('held')
        self.assertFalse(review.record(self.db,self.ident)['proof']['body']['accept'])
        with self.assertRaisesRegex(ValueError,'on hold'):
            reader.load(self.db,dict(item=self.ident))

    def test_approval_guards(self):
        for change in [dict(shareOriginals=False),dict(allowStore=False),dict(allowAPI=False),
                       dict(effort='invalid'),dict(model='unknown'),dict(model='gpt-5.4-mini'),dict(availableCents=239),
                       dict(items=self.args['items']*2),dict(items=[dict(id=self.ident,revision=-2)])]:
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(self.args,**change))
        self.assertFalse(self.http.request.called)
        self.assertFalse(self.manager.verifier.busy())

    def test_stop(self):
        self.stop=True
        self.assertEqual(self.finish('interrupted')['calls'],1)
        self.assertFalse(review.record(self.db,self.ident))

    @patch('api_retry.time.sleep',lambda _:None)
    def test_temporary_403_finishes_the_same_three_review_steps(self):
        from unittest.mock import Mock
        refusal=Mock(status=403)
        refusal.read.return_value=b'Forbidden'
        self.http.getresponse.side_effect=[refusal,self.response,self.response,self.response]
        self.assertEqual(self.finish('stored')['calls'],3)
        self.assertEqual(list(self.requests),['initial','independent','proof'])
        self.assertEqual(self.http.request.call_count,4)
        self.assertEqual(*self.http.request.call_args_list[:2])

    def test_unavailable(self):
        # The fixture still returns a response ID and usage. Do not repeat it.
        self.response.status=403
        self.assertEqual(self.finish('needs review')['pending'],1)
        self.assertEqual(self.http.request.call_count,1)

    def test_changed_extraction(self):
        Path(self.item['extraction']).write_text('{}')
        with self.assertRaisesRegex(ValueError,'Extraction changed'):
            reader.load(self.db,dict(item=self.ident))
        self.finish('needs review')
        self.assertFalse(self.http.request.called)

    def test_incomplete_inspection(self):
        self.overrides['independent']=dict(all_pages_inspected=False)
        self.finish('needs review')
        self.assertEqual(list(review.record(self.db,self.ident)),['initial'])

    def test_missing_page_evidence(self):
        self.overrides['proof']=dict(page_checks=[dict(page=1,observation='Vote')])
        self.finish('needs review')
        self.assertNotIn('proof',review.record(self.db,self.ident))

    def test_uncertain_retention(self):
        self.overrides['initial']=dict(uncertainty='Missing date')
        self.finish('needs review')
        self.assertEqual(len(self.requests),1)

    def test_rtl_grid_keeps_numbers(self):
        # Visual left-to-right glyph positions in a right-to-left cell.
        from unittest.mock import Mock
        page=Mock()
        chars=[dict(c=letter,bbox=(i,0,i+1,2),origin=(i,2)) for i,letter in enumerate('1,234 בא')]
        page.get_text.return_value=dict(blocks=[dict(lines=[dict(dir=(1,0),spans=[dict(chars=chars,size=2)])])])
        rect=(0,0,12,2)
        self.assertEqual(reader.rtl_cell(page,rect,'1,234 בא'),'אב 1,234')
        self.assertEqual(reader.rtl_cell(page,rect,'12.8'),'12.8')
        self.assertEqual(reader.rtl_cell(page,rect,'1,234 גבא'),'1,234 גבא')

    def test_rtl_prose_uses_physical_positions_only_within_a_block(self):
        from unittest.mock import Mock
        page=Mock()
        # Period is leftmost on paper. Date digits run left to right.
        def block(chars,positions):
            glyphs=[dict(c=c,origin=(x,2),bbox=(x,0,x+1,2)) for c,x in zip(chars,positions,strict=True)]
            return dict(lines=[dict(dir=(1,0),spans=[dict(chars=glyphs,size=2)])])
        prose=block('אב.ג 27.3',[8,7,0,6,5,1,2,3,4])
        columns=block('אב.ג',[18,17,0,16])
        mixed=block('ABC אב',[0,1,2,3,4,5])
        page.get_text.return_value=dict(blocks=[prose,columns,mixed])
        original='אב.ג 27.3\nאב.ג\nABC אב\n'
        self.assertEqual(process.pdf_text(page,original),'אבג 27.3.\nאב.ג\nABC אב\n')
        self.assertEqual(process.pdf_text(page,original+'ד'),original+'ד')

    def test_workbook_cache(self):
        path=self.f.root/'book.xlsx'
        for value in ['72.749921200000003','']:
            with ZipFile(path,'w') as z:
                z.writestr('xl/workbook.xml','<workbook xmlns:r="urn:test"><sheet name="Total" r:id="r1"/></workbook>')
                z.writestr('xl/_rels/workbook.xml.rels','<rels><rel Id="r1" Target="worksheets/sheet1.xml"/></rels>')
                z.writestr('xl/worksheets/sheet1.xml',
                           '<sheet><row><c r="B7"><f>1+1</f><v>'+value+'</v></c></row></sheet>')
            dest=self.f.root/('print'+value+'.xlsx')
            cells={}
            if value:
                review_source.static_workbook(path,dest,cells)
                self.assertEqual(cells,{'Total':{'B7':value}})
                with ZipFile(dest) as z:
                    raw=z.read('xl/worksheets/sheet1.xml')
                    self.assertNotIn(b'1+1',raw)
                    self.assertIn(value.encode(),raw)
            else:
                with self.assertRaisesRegex(ValueError,'saved formula result'):
                    review_source.static_workbook(path,dest,cells)

    def test_source_limits(self):
        with patch.object(review_source,'MAX_PAGES',1):
            with self.assertRaisesRegex(ValueError,'24 rendered pages'):
                review_source.render(L.original(self.item),'.pdf',self.item['sha'])
        with patch.object(review_source,'MAX_TEXT',2):
            self.finish('needs review')
        self.assertFalse(self.http.request.called)

    def test_import_failure(self):
        with patch.object(review,'store',side_effect=ValueError('Storage unavailable')):
            self.finish('needs review')
        self.assertEqual(L.get(self.db,'items',self.ident)['step'],'store')
        self.assertTrue(self.db.execute("SELECT 1 FROM issues WHERE category='Storage'").fetchone())

if __name__=='__main__':
    unittest.main()
