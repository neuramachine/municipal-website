"""Exercise automatic reviews with isolated originals, fake HTTP and real journals."""
import json
import unittest
from unittest.mock import patch

import automatic_review
import dashboard
import ledger as L
import review_model
import runs
import sections
import test_verification
import topic_sources as citations


class AutomaticReview(unittest.TestCase):
    def setUp(self):
        self.t=t=test_verification.AdvancedReview()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.c=runs.database()
        self.addCleanup(self.c.close)

    def single(self):
        _,_,args=self.t.file_selection()
        return self.t.manager.command(self.t.db,dict(args,autoReview=True))['id']

    def tick(self,run):
        self.t.manager.tick(self.c)
        return runs.activity(self.c,ident=run)['runs'][0]

    def test_legacy_missing_page_replacement_is_blind(self):
        t=self.t
        old=t.legacy()
        spec=dict(city=t.item['city'],workflow='complete',lanes=['classify'],completeArchive=True,
                  sectional=True,undated=True,classModel='gpt-5.4',classEffort='low',economy=True,
                  grantUntil='2099-01-01',budgetCents=240,reviewBeforeMerge=True)
        run=t.manager.command(t.db,dict(action='start',spec=spec,allowAPI=True,shareOriginals=True,
                             allowStore=False,availableCents=240,apiKey=t.args['apiKey']))['id']
        def respond(body,key,usage):
            n=calls.call_count
            content=body['input'][0]['content']
            if n==3:
                self.assertEqual(body['model'],'gpt-5.4')
                self.assertEqual(body['text']['format']['schema']['properties']['page_checks']['required'],
                                 ['page_1','page_2'])
                self.assertEqual([c['text'] for c in content if c['type']=='input_text'],
                                 ['Original page 1','Original page 2'])
                self.assertNotIn('private draft reason',L.encode(body))
            checks=[dict(page=i,observation='Vote' if i==1 else 'Hours') for i in [1,2]]
            answer=dict(reason='private draft reason' if n==1 else 'Original item',evidence='p1',
                        all_pages_inspected=True,page_checks=checks[:1] if n==2 else checks,certain=True,
                        topics=[dict(label='library',quote='open the library',page=1)])
            usage(50,10)
            return answer,dict(model=body['model'],request_sha256=L.sha(L.encode(body).encode()),
                               effort='low',response_id='fixture',input_tokens=50,output_tokens=10,
                               rendered_pages=sum(c['type']=='input_image' for c in content))
        with patch.object(review_model,'call',side_effect=respond) as calls:
            job=self.tick(run)
            self.assertEqual(job['status'],'paused')
            self.assertIn('Missing page evidence for 2',job['classificationRecovery']['problem'])
            before=list(self.c.execute('SELECT * FROM section_reviews ORDER BY rowid'))
            t.manager.command(t.db,dict(action='resume',id=run,city=spec['city'],autoReview=True))
            self.tick(run)
            job=self.tick(run)
            self.assertEqual((calls.call_count,job['status']),(3,'finished'),job['message'])
            self.assertEqual(list(self.c.execute('SELECT * FROM section_reviews ORDER BY rowid LIMIT ?',(len(before),))),before)
        self.assertEqual(old,t.metadata())
        self.assertEqual(runs.class_usage(self.c,run=run),(440000,0,150,30))
        row=dashboard.history_files(t.db,self.c,dict(run=run))['files'][0]
        self.assertEqual(row['classificationJob']['automatic'],1)
        history=[r for r in automatic_review.history(self.c,t.ident) if r['run']==run]
        self.assertEqual(len(history),3)
        self.assertEqual(history[-1]['result'],'Evidence checks passed')
        self.assertEqual(history[-1]['cause'],'Missing page evidence for 2')
        self.assertEqual(L.get(t.db,'items',t.ident)['step'],'merge')

    def test_transient_failure_counted_once_and_preserved(self):
        t=self.t
        run=self.single()
        def delayed(size):
            if t.http.request.call_count==1:
                raise review_model.ServiceUnavailable('Review API returned HTTP 503.')
            data=t.answer(size)
            if t.http.request.call_count==3:
                t.manager.command(t.db,dict(action='pause',batch=run))
            return data
        t.response.read.side_effect=delayed
        job=self.tick(run)
        self.assertEqual(job['status'],'paused')
        self.assertFalse(job['classificationRecovery']['retry'])
        t.manager.command(t.db,dict(action='resume',batch=run,autoReview=True))
        self.tick(run)
        job=self.tick(run)
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual(t.http.request.call_count,4)
        self.assertEqual(runs.class_usage(self.c,run=run),(247500,180000000,150,30))
        self.assertEqual(L.get(t.db,'items',t.ident)['step'],'merge')

    def test_paused_reviewer_with_invalid_citation(self):
        t=self.t
        old=t.legacy()
        spec=dict(city=t.item['city'],workflow='complete',lanes=['classify'],completeArchive=True,
                  sectional=True,undated=True,classModel='gpt-5.4',classEffort='low',economy=True,
                  grantUntil='2099-01-01',budgetCents=240,reviewBeforeMerge=True)
        run=t.manager.command(t.db,dict(action='start',spec=spec,allowAPI=True,shareOriginals=True,
                             autoReview=True,allowStore=False,availableCents=240,apiKey=t.args['apiKey']))['id']
        def respond(body,key,usage):
            n=calls.call_count
            props=body['text']['format']['schema']['properties']
            content=body['input'][0]['content']
            checks={'page_1':'Vote','page_2':'Hours'}
            answer=dict(reason='The council vote',evidence='p1',all_pages_inspected=True,page_checks=checks)
            if n==4:
                self.assertEqual(props['choose']['enum'],['initial','unable_to_judge'])
                self.assertEqual(json.loads(content[0]['text'])['independent'],dict(excluded=True,certain=False))
                self.assertNotIn('invalid topic',L.encode(body))
                answer.update(choose='initial')
            else:
                self.assertEqual(props['topics']['items']['properties']['page']['enum'],[1,2])
                self.assertNotIn('page 0',body['instructions'])
                answer.update(certain=True,topics=[dict(page=1,label='library',quote='open the library')])
                if n==2:
                    del checks['page_2']
                if n==3:
                    answer['topics'].append(dict(page=0,label='invalid topic',quote=''))
                    t.manager.command(t.db,dict(action='pause',batch=run))
            usage(50,10)
            return answer,dict(model=body['model'],request_sha256=L.sha(L.encode(body).encode()),
                               effort='low',response_id='fixture',input_tokens=50,output_tokens=10,
                               rendered_pages=sum(c['type']=='input_image' for c in content))
        with patch.object(review_model,'call',side_effect=respond) as calls:
            # Reproduce a paused pre-index request, then resume on the new desk.
            with patch.object(sections.citations,'passages',return_value={}):
                job=self.tick(run)
            pending=job['classificationRecovery']
            self.assertEqual(pending['savedReviewer'],'topics 1-2 independent')
            def history():
                return [r for r in automatic_review.history(self.c,t.ident) if r['run']==run]
            self.assertEqual(history()[-1]['result'],'Reply saved · validation pending')
            args=dict(action='resume',id=run,city=spec['city'],autoReview=True)
            with self.assertRaisesRegex(ValueError,'Selected review changed'):
                t.manager.command(t.db,dict(args,pauseAfterReview=pending['id']+1))
            t.manager.command(t.db,dict(args,pauseAfterReview=pending['id']))
            job=self.tick(run)
            self.assertEqual((calls.call_count,job['status']),(4,'paused'),job['message'])
            self.assertIn('Waiting in Review',job['message'])
            self.assertEqual(history()[-2]['result'],'Proposal excluded')
            self.assertIn('invalid topic',self.c.execute("SELECT answer FROM section_reviews WHERE step LIKE '% / reviewer'").fetchone()[0])
            self.assertEqual(old,t.metadata())
            self.assertEqual(job['waitingMerge'],1)
            t.manager.command(t.db,args)
            self.assertEqual(self.tick(run)['status'],'finished')
            self.assertEqual(calls.call_count,4)

    def test_received_malformed_proof_survives_pause(self):
        t=self.t
        run=self.single()
        def delayed(size):
            n=t.http.request.call_count
            if n==3:
                t.overrides['proof']=dict(observations=[])
            else:
                t.overrides.clear()
            data=t.answer(size)
            if n==4:
                t.manager.command(t.db,dict(action='pause',batch=run))
            return data
        t.response.read.side_effect=delayed
        job=self.tick(run)
        self.assertEqual(job['status'],'paused',job['message'])
        t.manager.command(t.db,dict(action='resume',batch=run,autoReview=True))
        self.tick(run)
        job=self.tick(run)
        self.assertEqual((job['status'],t.http.request.call_count),('finished',4),job['message'])
        self.assertEqual(L.get(t.db,'items',t.ident)['step'],'merge')

    def test_proof_disagreement_after_resume_never_imports(self):
        t=self.t
        run=self.single()
        def delayed(size):
            if t.http.request.call_count==3:
                t.overrides['proof']=dict(accept=False,reason='Vote total corrupted')
            else:
                t.overrides.clear()
            data=t.answer(size)
            if t.http.request.call_count==4:
                t.manager.command(t.db,dict(action='pause',batch=run))
            return data
        t.response.read.side_effect=delayed
        self.assertEqual(self.tick(run)['status'],'paused')
        t.manager.command(t.db,dict(action='resume',batch=run,autoReview=True))
        self.tick(run)
        self.assertEqual(self.tick(run)['completion'],'Finished with gaps')
        self.assertEqual(t.http.request.call_count,4)
        self.assertEqual(dashboard.detail(t.db,'item',t.ident)['holdReasons']['proof'],'Vote total corrupted')
        self.assertFalse(runs.merge_queue.queue(t.db,run))
        self.assertFalse(t.f.arc.execute('SELECT 1 FROM documents').fetchone())

    def test_incomplete_refusal_is_a_review_failure(self):
        t=self.t
        run=self.single()
        t.overrides['proof']=dict(accept=False,observations=[])
        job=self.tick(run)
        self.assertEqual((job['status'],job['heldReviews'],t.http.request.call_count),('queued',1,4))
        held=runs.merge_queue.queue(t.db,run,status='held')
        self.assertIn('Incomplete text observations',held[0]['detail'])
        self.assertEqual(L.get(t.db,'items',t.ident)['step'],'review_failed')
        self.assertEqual(self.tick(run)['completion'],'Finished with gaps')
        self.assertFalse(runs.merge_queue.queue(t.db,run))

    def test_invalid_document_fields_get_one_review(self):
        t=self.t
        run=self.single()
        t.overrides['initial']=dict(municipality='Wrong municipality')
        job=self.tick(run)
        self.assertEqual((job['status'],job['heldReviews'],t.http.request.call_count),('queued',1,2))
        self.assertIn('wrong municipality',runs.merge_queue.queue(t.db,run,status='held')[0]['detail'])
        self.assertEqual(L.get(t.db,'items',t.ident)['step'],'review_failed')
        self.assertEqual(self.tick(run)['completion'],'Finished with gaps')
        self.assertFalse(t.f.arc.execute('SELECT 1 FROM documents').fetchone())
        self.assertEqual(automatic_review.history(self.c,t.ident)[-1]['result'],'Failed')

        self.assertFalse(runs.review.record(t.db,t.ident))
        self.assertTrue(dashboard.detail(t.db,'item',t.ident)['reclassifiable'])
        t.overrides.clear()
        self.assertEqual(t.retry_one(t.retry_args(run))['waitingMerge'],1)
        self.assertFalse(runs.merge_queue.queue(t.db,run,status='held'))
        self.assertFalse(t.f.arc.execute('SELECT 1 FROM documents').fetchone())

    def test_service_failure_after_replacement_still_pauses(self):
        t=self.t
        run=self.single()
        t.response.status=503
        job=self.tick(run)
        self.assertEqual((job['status'],t.http.request.call_count),('paused',2))
        self.assertIn('503',job['message'])
        self.assertFalse(runs.merge_queue.queue(t.db,run,status='held'))
        self.assertEqual(L.get(t.db,'items',t.ident)['step'],'initial')

    def test_insufficient_budget_blocks_reviewer(self):
        t=self.t
        run=self.single()
        def response(size):
            n=t.http.request.call_count
            t.overrides.clear()
            if n in (1,3,5):
                t.overrides[{1:'initial',3:'independent',5:'proof'}[n]]=dict(page_checks=[])
            raw=t.answer(size)
            if n==5:
                t.manager.command(t.db,dict(action='budget',batch=run,previous=72,cents=19))
                data=json.loads(raw)
                data['usage']['input_tokens']=50000
                raw=L.encode(data).encode()
            return raw
        t.response.read.side_effect=response
        job=self.tick(run)
        self.assertEqual(job['status'],'paused',job['message'])
        self.assertIn('Insufficient remaining batch budget',job['message'])
        self.assertEqual(t.http.request.call_count,5)
        self.assertEqual(job['waitingMerge'],0)
        t.manager.command(t.db,dict(action='budget',batch=run,previous=19,cents=72))
        t.manager.command(t.db,dict(action='resume',batch=run,autoReview=True))
        self.tick(run)
        job=self.tick(run)
        self.assertEqual(job['waitingMerge'],1,job['message'])
        self.assertEqual(t.http.request.call_count,6)

    def test_topics_only_cannot_choose_uncertain_reading(self):
        calls=[]
        def ask(step,body,*,pages,validate,visual):
            calls.append(step)
            if step.endswith('adjudicate'):
                return validate(dict(choose='initial',reason='Preferred first answer'),{})
            return validate(dict(certain=step.endswith('independent'),topics=[]),{})
        ask.automatic=True
        ask.settings=dict(model='gpt-5.4',effort='low')
        with self.assertRaisesRegex(sections.archive.Unresolved,'pages 14-14'):
            sections.topics(dict(images=['fixture']),[14],ask)
        self.assertEqual(len(calls),3)

    def test_scan_contract_matches_physical_pages_and_preserves_old_replies(self):
        fields,_=sections.archive.contract(['text'],'Example')
        fmt=dict(name='topics_initial',schema=review_model.obj(**review_model.COMMON,**fields))
        body=dict(instructions='Read the original.',text={'format':fmt})
        pages=[13,14]
        old=review_model.page_contract(body,pages,9)
        new=review_model.page_contract(body,pages,10)
        self.assertEqual(old['text']['format']['schema']['properties']['transcriptions']['type'],'array')
        self.assertEqual(new['text']['format']['schema']['properties']['transcriptions']['required'],
                         ['page_13','page_14'])
        text={'page_14':'','page_13':'Table A'}
        answer=dict(reason='Original',evidence='p13',all_pages_inspected=True,transcriptions=text,
                    page_checks=dict(page_13='Table',page_14='Blank'))
        receipt=dict(rendered_pages=2,sourceContract=10)
        self.assertEqual(review_model.checked_pages(answer,receipt,pages,2)['transcriptions'],
                         [dict(page=13,text='Table A'),dict(page=14,text='')])
        self.assertIs(answer['transcriptions'],text)
        for bad in ([],{'page_13':'A'},dict(text,page_1='A'),dict(text,page_14=None)):
            with self.subTest(bad=bad),self.assertRaisesRegex(ValueError,'transcription'):
                review_model.checked_pages(dict(answer,transcriptions=bad),receipt,pages,2)

    def test_page_evidence_contract(self):
        for checks in ([dict(page=1,observation='a')]*2,
                       [dict(page=2,observation='b'),dict(page=1,observation='a')],
                       {'page_1':'a','page_2':' '},{'page_1':'a','page_2':'b','page_3':'c'},
                       [dict(page=True,observation='a'),dict(page=2,observation='b')]):
            with self.subTest(checks=checks):
                self.assertTrue(review_model.page_issue(dict(page_checks=checks,all_pages_inspected=True),[1,2]))
        self.assertEqual(review_model.page_issue(dict(all_pages_inspected=True,
                         page_checks={'page_14':'b','page_13':'a'}),[13,14]),'')

    def test_terminal_distinguishes_request_from_held_result(self):
        run=self.single()
        with self.c:
            self.c.execute("INSERT INTO transcript(run,at,event,body) VALUES(?,1,'Automatic review','Missing evidence')",(run,))
        runs.console_log.record(self.c,run,'classify ok',dict(stage='held',classified=False))
        lines=runs.console_log.page(self.c,run)
        self.assertIn('Automatic review requested · Reason for review',lines[-2]['text'])
        self.assertIn('Classification held',lines[-1]['text'])
        self.assertEqual(self.c.execute('SELECT event FROM transcript WHERE id=?',(lines[-1]['id'],)).fetchone()[0],'classify ok')

    def test_hold_only_links_complete_numbered_observations(self):
        check=automatic_review.page_notes
        step='topics 27-28 visual adjudicate'
        answer=dict(all_pages_inspected=True,page_checks={'page_28':'Table','page_27':'Header'})
        self.assertEqual(check(step,answer),[dict(page=27,observation='Header'),dict(page=28,observation='Table')])
        self.assertEqual(check(step,dict(answer,page_checks={'page_28':'Table'})),[])
        self.assertEqual(check(step,dict(answer,all_pages_inspected=False)),[])
        self.assertEqual(check('topics 1-2 adjudicate',answer),[])

    def test_image_instruction_keeps_old_requests_replayable(self):
        schema=citations.schema({'p1.001':(1,'text'),'p2.image':(2,None)})
        body=dict(instructions=citations.RULES,text={'format':dict(name='cited_independent',schema=schema)})
        old=review_model.page_contract(body,[1,2],6)
        new=review_model.page_contract(body,[1,2],7)
        self.assertIn('Do not type a quote.',old['instructions'])
        self.assertNotIn('Do not type a quote.',new['instructions'])
        self.assertIn('image_quote MUST contain',new['instructions'])
        self.assertEqual(old['text'],new['text'])
        self.assertEqual(old,review_model.page_contract(body,[1,2],6))

    def test_physical_pdf_citations(self):
        pages=[27,28]
        text='\n'.join('Table row 42-0016 annual estimate and revised totals '+str(i) for i in range(110))
        blocks=citations.passages(dict(native={'27':text,'28':''}),pages)
        refs=citations.choices(blocks,pages)
        self.assertEqual(list(blocks[27]),sorted(blocks[27]))
        for ref,part in blocks[27].items():
            self.assertIn(part,text)
            self.assertEqual(refs[ref],(27,part))
        raw=dict(topics=[dict(source='p27.001',label='Annual estimates',image_quote=''),
                         dict(source='p28.image',label='Time table',image_quote='Open at 8')])
        result=citations.bind(raw,refs)
        self.assertNotIn('quote',raw['topics'][0])
        self.assertEqual(result['topics'][0]['page'],27)
        self.assertIn('42-0016',result['topics'][0]['quote'])
        self.assertEqual(result['topics'][1]['quote'],'Open at 8')
        mixed=dict(native={'27':text,'28':text[:160]},scanned=[28])
        self.assertNotIn(28,citations.passages(mixed,pages))
        self.assertIn(28,citations.passages(mixed,pages,legacy=True))
        mixed['images']=['A','B']
        draft=citations.content(mixed,pages,citations.passages(mixed,pages),images=False)
        self.assertEqual([v['image_url'] for v in draft if v['type']=='input_image'],['data:image/jpeg;base64,B'])
        header=text[:160].strip()
        repeated=dict(native={'27':header,'28':header},scanned=[27,28])
        self.assertTrue(citations.repeated_heading(dict(topics=[dict(page=27,quote=header)]),repeated))
        self.assertFalse(citations.repeated_heading(dict(topics=[dict(page=27,quote='Unique visual support')]),repeated))
        for ref,quote in [('p27.999',''),('p28.image',''),('p27.001','43-0016'),('p0.001','')]:
            with self.assertRaises(ValueError):
                citations.bind(dict(topics=[dict(source=ref,label='Estimate',image_quote=quote)]),refs)

    def test_cited_reading_resume_and_visual_adjudication(self):
        t=self.t
        old=t.legacy()
        spec=dict(city=t.item['city'],workflow='complete',lanes=['classify'],completeArchive=True,
                  sectional=True,undated=True,classModel='gpt-5.4',classEffort='low',economy=True,
                  grantUntil='2099-01-01',budgetCents=240,reviewBeforeMerge=True)
        run=t.manager.command(t.db,dict(action='start',spec=spec,allowAPI=True,shareOriginals=True,
                             autoReview=True,allowStore=False,availableCents=240,apiKey=t.args['apiKey']))['id']
        def respond(body,key,usage):
            content=body['input'][0]['content']
            images=sum(c['type']=='input_image' for c in content)
            name=body['text']['format']['name']
            a=dict(reason='Printed vote',evidence='Vote on first page',all_pages_inspected=True,
                   page_checks={'page_1':'Vote','page_2':'Hours'})
            if name=='cited_adjudicate':
                self.assertEqual(images,2)
                self.assertIn('Council voted to open the library',json.loads(content[0]['text'])['initial']['topics'][0]['quote'])
                a['choose']='initial'
            else:
                self.assertEqual(json.loads(content[0]['text'])['physical_page'],1)
                different=name=='cited_independent'
                if different:
                    self.assertEqual(images,2)
                    self.assertNotIn('library vote',L.encode(body))
                    t.manager.command(t.db,dict(action='pause',batch=run))
                a.update(certain=True,topics=[dict(source='p1.001',label='library' if different else 'library vote',image_quote='')])
            usage(50,10)
            return a,dict(model=body['model'],request_sha256=L.sha(L.encode(body).encode()),
                          effort='low',response_id='fixture',input_tokens=50,output_tokens=10,rendered_pages=images)
        with patch.object(review_model,'call',side_effect=respond) as calls:
            job=self.tick(run)
            self.assertEqual(job['status'],'paused',job['message'])
            self.assertEqual(job['classificationRecovery']['saved'],2)
            t.manager.command(t.db,dict(action='resume',batch=run,autoReview=True))
            job=self.tick(run)
            self.assertEqual(calls.call_count,3,job['message'])
            if job['status']=='queued':
                job=self.tick(run)
            self.assertEqual(job['waitingMerge'],1,job['message'])
        part=runs.merge_queue.detail(t.db,t.ident)['proposal']['evidence'][0]
        self.assertEqual(part['citationSource'],'original_pdf')
        self.assertEqual(part['topics'][0]['page'],1)
        self.assertEqual(old,t.metadata())

    def test_one_legacy_citation_recovery_then_hold(self):
        t=self.t
        old=t.legacy()
        spec=dict(city=t.item['city'],workflow='complete',lanes=['classify'],completeArchive=True,
                  sectional=True,undated=True,classModel='gpt-5.4',classEffort='low',economy=True,
                  grantUntil='2099-01-01',budgetCents=240,reviewBeforeMerge=True)
        run=t.manager.command(t.db,dict(action='start',spec=spec,allowAPI=True,shareOriginals=True,
                             autoReview=True,allowStore=False,availableCents=240,apiKey=t.args['apiKey']))['id']
        def respond(body,key,usage):
            name=body['text']['format']['name']
            a=dict(reason='Different claims',evidence='No supported set',all_pages_inspected=True,
                   page_checks={'page_1':'Vote','page_2':'Hours'})
            if name.endswith('adjudicate'):
                a.update(choose='unable_to_judge')
            else:
                topic=dict(label='Library vote' if name.endswith('initial') else 'Open library')
                if name.startswith('cited'):
                    topic.update(source='p1.001',image_quote='')
                else:
                    topic.update(page=1,quote='Vote')
                a.update(certain=True,topics=[topic])
            usage(50,10)
            return a,dict(model=body['model'],request_sha256=L.sha(L.encode(body).encode()),
                          effort='low',response_id='fixture',input_tokens=50,output_tokens=10,
                          rendered_pages=sum(c['type']=='input_image' for c in body['input'][0]['content']))
        with patch.object(review_model,'call',side_effect=respond) as calls:
            # Construct the archived pre-index journal with its version marker.
            # The original request digests, responses and token counts remain as recorded.
            with patch.object(citations,'passages',return_value={}):
                self.assertEqual(self.tick(run)['status'],'queued')
            # Older desks paused here. Recreate that state for recovery.
            t.manager.command(t.db,dict(action='pause',batch=run))
            with self.c:
                self.c.execute("""UPDATE section_reviews SET receipt=json_set(receipt,'$.sourceContract',4)
                    WHERE job IN (SELECT id FROM verification_jobs WHERE run=?)""",(run,))
            pending=runs.recovery(self.c,run)
            self.assertEqual(pending['citation'],'1-2')
            args=dict(action='resume',id=run,city=spec['city'],autoReview=True)
            with self.assertRaisesRegex(ValueError,'Confirm the new review'):
                t.manager.command(t.db,args)
            t.manager.command(t.db,dict(args,confirmCitations=[pending['id']]))
            job=self.tick(run)
            self.assertEqual(job['status'],'queued',job['message'])
            self.assertIsNone(runs.recovery(self.c,run))
            self.assertEqual(self.tick(run)['completion'],'Finished with gaps')
            self.assertEqual(calls.call_count,6)
            self.assertEqual([r['item'] for r in runs.merge_queue.queue(t.db,run,control=self.c,status='held')],[t.ident])
            self.assertFalse(runs.merge_queue.queue(t.db,run,control=self.c,status='pending'))
            self.assertEqual(old,t.metadata())
