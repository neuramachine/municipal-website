"""Real queue and receipts with isolated originals and a scripted model."""
import json
import unittest
from unittest.mock import patch

import automatic_review
import dashboard
import ledger as L
import review_model
import runs
import section_diagnosis
import sections
import test_verification


class DisputedPDF(unittest.TestCase):
    def setUp(self):
        self.t=t=test_verification.AdvancedReview()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.metadata=t.legacy()
        self.c=runs.database()
        self.addCleanup(self.c.close)
        self.calls=[]
        self.disputed=2
        self.cause='reading_error'
        self.stop=False
        self.second_conflict=False
        self.weak=False
        self.legacy_limit=False
        self.final_limit=False
        self.extended=False
        self.enterContext(patch.object(sections,'WIDTH',1))
        self.enterContext(patch.object(review_model,'call',side_effect=self.provider))

    def start(self,auto=True,model='gpt-5.4',rolling=True):
        t=self.t
        spec=dict(city=t.item['city'],workflow='complete',lanes=['classify'],completeArchive=True,
                  sectional=True,undated=True,classModel=model,classEffort='low',economy=rolling,
                  grantUntil='2099-01-01',budgetCents=480,reviewBeforeMerge=True)
        self.runid=t.manager.command(t.db,dict(action='start',spec=spec,allowAPI=True,shareOriginals=True,
               autoReview=True,diagnoseSections=auto,allowStore=False,availableCents=480,apiKey=t.args['apiKey']))['id']
        job=self.tick()
        if not auto:
            # Targeted diagnosis is available when the operator pauses.
            self.assertEqual((job['status'],job['heldReviews']),('queued',1))
            t.manager.command(t.db,dict(action='pause',batch=self.runid))
            return runs.activity(self.c,ident=self.runid)['runs'][0]
        return job

    def tick(self):
        self.t.manager.tick(self.c)
        self.assertEqual(self.metadata,self.t.metadata())
        return runs.activity(self.c,ident=self.runid)['runs'][0]

    def provider(self,body,key,usage):
        fmt=body['text']['format']
        phase=fmt['name'].split('_')[-1]
        page=int(fmt['schema']['properties']['page_checks']['required'][0].split('_')[1])
        high=body['reasoning']['effort']=='high'
        self.calls.append((phase,page,high))
        images=sum(c['type']=='input_image' for c in body['input'][0]['content'])
        if high:
            self.assertEqual(body['model'],'gpt-5.4')
            self.assertEqual(body['max_output_tokens'],64000 if self.extended else 16000)
            if self.extended:
                self.assertEqual(runs.class_usage(self.c,run=self.runid)[1],1320000000)
            if self.final_limit and phase=='initial':
                usage(50,body['max_output_tokens'])
                raise review_model.InvalidResponse('Incomplete review response')
            self.assertEqual(images,1)
            live=dashboard.classification_job(self.c,L.get(self.t.db,'items',self.t.ident))
            self.assertEqual((live['model'],live['effort']),('gpt-5.4','high'))
            pending=[x for x in automatic_review.history(self.c,self.t.ident) if x['run']==self.runid][-1]
            self.assertEqual((pending['effort'],pending['result']),('high','In progress'))
        obs='Opening hours' if page==2 else 'Council voted'
        a=dict(reason='Original claim' if not high else 'Verified page',evidence=obs,
               all_pages_inspected=True,page_checks={f'page_{page}':obs})
        if phase=='diagnosis':
            self.assertIn('body of the table',body['instructions'])
            if self.legacy_limit:
                # Simulate the usage receipt returned by the old provider call.
                usage(50,6000)
                raise review_model.InvalidResponse('Incomplete review response')
            self.assertIn('Original claim',L.encode(body))
            self.assertIn('stored_sample',L.encode(body))
            a.update(cause=self.cause,sufficient_original=self.cause!='damaged_source',
                     faulty_reading='independent',affected_pages=[page],reason='Specific diagnostic evidence')
            if self.weak:
                a['affected_pages']=[page+1]
            if self.stop:
                self.t.manager.command(self.t.db,dict(action='pause',batch=self.runid))
        elif phase=='adjudicate':
            a['choose']='unable_to_judge' if not high or self.second_conflict else 'independent'
        else:
            if high:
                self.assertNotIn('Original claim',L.encode(body))
                self.assertNotIn('Specific diagnostic evidence',L.encode(body))
                if phase=='independent':
                    self.assertNotIn('Strong first reading',L.encode(body))
                if self.cause=='extraction_error':
                    self.assertNotIn('passages',L.encode(body['input']))
                a['reason']='Strong first reading' if phase=='initial' else 'Independent observation'
            topic=dict(label=obs+(' trial' if page==self.disputed and phase=='initial' else ''))
            if fmt['name'].startswith('cited'):
                if page==2:
                    topic.update(source='p2.image',image_quote='Monday')
                else:
                    topic.update(source='p1.001')
            else:
                topic.update(page=page,quote='Monday' if page==2 else 'Council voted')
            a.update(certain=True,topics=[topic])
        usage(50,10)
        return a,dict(model=body['model'],request_sha256=L.sha(L.encode(body).encode()),
                      effort=body['reasoning']['effort'],response_id='fixture',input_tokens=50,
                      output_tokens=10,rendered_pages=images)

    def target(self):
        row=dashboard.history_files(self.t.db,self.c,dict(run=self.runid))['files'][0]
        return row['classificationJob'].get('diagnoseTarget')

    def resume(self,selection=None):
        args=dict(action='resume',autoReview=True,id=self.runid,city=self.t.item['city'])
        if selection:
            args.update(diagnoseJob=selection['id'],diagnoseTarget=selection)
        self.t.manager.command(self.t.db,args)
        return self.tick()

    def test_manual_reuses_first_section_and_refuses_stale_selection(self):
        self.assertEqual(self.start(False)['status'],'paused')
        target=self.target()
        self.assertEqual(target['span'],'2-2')
        with self.assertRaisesRegex(ValueError,'held section changed'):
            self.resume(dict(target,span='1-1'))
        def originals():
            return list(self.c.execute('SELECT * FROM section_reviews WHERE job=? ORDER BY rowid LIMIT 5',(target['id'],)))
        prior=originals()
        self.assertEqual(len(prior),5)
        result=self.resume(target)
        self.assertEqual(result['waitingMerge'],1,result['message'])
        self.assertEqual(result['status'],'paused')
        self.assertEqual(self.calls[5:],[(p,2,True) for p in ['diagnosis','initial','independent','adjudicate']])
        self.assertEqual(prior,originals())
        evidence=runs.merge_queue.detail(self.t.db,self.t.ident)['proposal']['evidence']
        self.assertNotIn('diagnosis',evidence[0])
        self.assertEqual(evidence[1]['diagnosis']['pages'],[2])
        self.assertEqual(evidence[1]['recoveryEffort'],'high')

    def test_source_defect_no_retry(self):
        self.cause='damaged_source'
        job=self.start()
        self.assertEqual((job['status'],job['heldReviews']),('queued',1))
        self.assertIn('damaged original',runs.merge_queue.queue(
            self.t.db,self.runid,control=self.c,status='held')[0]['detail'])
        self.assertEqual(self.tick()['completion'],'Finished with gaps')
        self.assertEqual(self.calls[5:],[('diagnosis',2,True)])
        self.assertIsNone(self.target())
        self.assertFalse(runs.merge_queue.queue(self.t.db,self.runid,control=self.c,status='pending'))
        history=[e for e in automatic_review.history(self.c,self.t.ident) if e['run']==self.runid]
        self.assertFalse(history[-1]['diagnosis']['retry'])
        self.assertEqual(history[-1]['effort'],'high')

    def test_prior_diagnostic_receipts_keep_their_instructions(self):
        body=section_diagnosis.request(dict(images=['image']),[2],{}, {}, {},dict(effort='low'))
        old=review_model.page_contract(body,[2],8)
        current=review_model.page_contract(body,[2],9)
        self.assertNotIn('body of the table',old['instructions'])
        self.assertIn('body of the table',current['instructions'])
        self.assertEqual(old,dict(current,instructions=old['instructions']))

    def test_sufficient_evidence_required(self):
        a=dict(cause='reading_error',sufficient_original=True,affected_pages=[2],faulty_reading='both',
               reason='Check',evidence='Physical page 2')
        for cause in ('missing_content','insufficient_context','uncertain','conflicting_source'):
            self.assertFalse(section_diagnosis.decision(dict(a,cause=cause),[2])['retry'])
        self.assertFalse(section_diagnosis.decision(dict(a,sufficient_original=False),[2])['retry'])
        self.assertFalse(section_diagnosis.decision(dict(a,faulty_reading='none'),[2])['retry'])

    def test_invalid_diagnosis_cannot_trigger_paid_retry(self):
        self.weak=True
        job=self.start()
        self.assertIn('Invalid section diagnosis',job['message'])
        self.assertEqual(len(self.calls),6)
        self.assertIsNone(runs.recovery(self.c,self.runid))

    def test_unresolved_after_one_retry_stays_held(self):
        self.second_conflict=True
        job=self.start()
        self.assertEqual((job['status'],job['heldReviews']),('queued',1))
        self.assertIn('Stronger review unresolved',runs.merge_queue.queue(
            self.t.db,self.runid,control=self.c,status='held')[0]['detail'])
        self.assertEqual(self.tick()['completion'],'Finished with gaps')
        self.assertEqual(len(self.calls),9)
        self.assertIsNone(self.target())
        self.assertIsNone(runs.recovery(self.c,self.runid))

    def test_recovery_from_diagnostic_pause_uses_original_images(self):
        self.stop=True
        self.cause='extraction_error'
        job=self.start()
        self.assertEqual(job['status'],'paused',job['message'])
        self.assertEqual(job['classificationRecovery']['saved'],6)
        self.stop=False
        job=self.resume()
        if job['status']=='queued':
            job=self.tick()
        self.assertEqual(job['waitingMerge'],1,job['message'])
        self.assertEqual([s for s in self.calls if s[0]=='diagnosis'],[('diagnosis',2,True)])

    def test_nonrolling_job_charged_at_actual_model_rates(self):
        self.disputed=1
        job=self.start(model='gpt-5.4-mini',rolling=False)
        if job['status']=='queued':
            job=self.tick()
        self.assertEqual(job['waitingMerge'],1,job['message'])
        self.assertEqual(runs.class_usage(self.c,run=self.runid),(5*82500+4*275000,0,450,90))
        usage=runs.verification.status(self.c)['jobs'][0]
        self.assertAlmostEqual(usage['cost'],.0015125)

    def test_diagnostic_budget_pause_and_resume_without_repeating_reads(self):
        self.start(False)
        args=dict(action='budget',batch=self.runid,previous=480,cents=60)
        self.t.manager.command(self.t.db,args)
        job=self.resume(self.target())
        self.assertIn('Insufficient remaining',job['message'])
        self.assertEqual(len(self.calls),5)
        self.t.manager.command(self.t.db,dict(args,previous=60,cents=480))
        job=self.resume()
        self.assertEqual(job['waitingMerge'],1,job['message'])
        self.assertEqual(len(self.calls),9)

    def test_incomplete_paid_diagnosis_requires_confirmation(self):
        self.start(False)
        self.legacy_limit=True
        job=self.resume(self.target())
        retry=job['classificationRecovery']
        self.assertEqual(retry['cutoff'],dict(previous=6000,limit=16000,span='2-2'))
        with self.assertRaisesRegex(ValueError,'paid retry'):
            self.resume()
        self.assertEqual(len(self.calls),6)
        self.legacy_limit=False
        self.t.manager.command(self.t.db,dict(action='resume',autoReview=True,id=self.runid,
                              city=self.t.item['city'],retryJobs=[retry['retry']]))
        job=self.tick()
        self.assertEqual(job['waitingMerge'],1,job['message'])
        self.assertEqual(len(self.calls),10)
        self.assertEqual(runs.class_usage(self.c,run=self.runid)[2:],(500,6090))
        attempts=[x for x in automatic_review.history(self.c,self.t.ident) if x['phase']=='diagnosis']
        self.assertEqual(attempts[0]['result'],'Response limit reached')
        self.assertTrue(attempts[1]['diagnosis']['retry'])
        self.assertEqual(self.c.execute("SELECT count(*) FROM transcript WHERE run=? AND event='Section diagnosis'",
                                       (self.runid,)).fetchone()[0],1)

    def extend(self,fail=False):
        self.final_limit=True
        job=self.start()
        self.assertEqual(job['status'],'paused')
        self.assertIn('16,000 output tokens',job['message'])
        self.assertIn('Pages 2-2',job['message'])
        retry=job['classificationRecovery']
        self.assertEqual(retry['cutoff'],dict(previous=16000,limit=64000,span='2-2'))
        self.assertEqual(retry['retryCents'],132)
        with self.assertRaisesRegex(ValueError,'paid retry'):
            self.resume()
        self.assertEqual(len(self.calls),7)
        self.extended=True
        self.final_limit=fail
        self.t.manager.command(self.t.db,dict(action='resume',autoReview=True,id=self.runid,
                              city=self.t.item['city'],retryJobs=[retry['retry']]))
        return self.tick()

    def test_extend_only_failed_section_and_charge_actual_usage(self):
        job=self.extend()
        if job['status']=='queued':
            job=self.tick()
        self.assertEqual(job['waitingMerge'],1,job['message'])
        self.assertEqual(self.calls[7:],[(k,2,True) for k in ('initial','independent','adjudicate')])
        self.assertEqual(runs.class_usage(self.c,run=self.runid)[1:],(0,500,16090))

    def test_limited_read_is_technical_failure_not_a_second_disagreement(self):
        job=self.extend(True)
        self.assertIn('64,000 output tokens',job['message'])
        self.assertIsNone(job['classificationRecovery'])
        info=dashboard.classification_job(self.c,L.get(self.t.db,'items',self.t.ident))
        self.assertTrue(info['outputLimit'])
        self.assertEqual(info['effort'],'high')
        self.assertEqual(len(self.calls),8)
        self.assertEqual(info['message'],job['message'])
        self.assertEqual(job['waitingMerge'],0)

    def test_only_selected_section_runs_before_next_unread_section(self):
        self.disputed=1
        self.start(False)
        result=self.resume(self.target())
        self.assertIn('Section checked',result['message'])
        self.assertTrue(all(n==1 for _,n,_ in self.calls))
        result=self.resume()
        self.assertEqual(result['waitingMerge'],1,result['message'])
        self.assertEqual(self.calls[7:],[('initial',2,False),('independent',2,False)])
