"""Untrusted readings, explicit opt-in, budget sharing and loss of acknowledgements."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import date, timedelta
from threading import Event
import unittest
from unittest.mock import patch

import pymupdf

import ledger as L
import local_ocr as O
import ocr_review as R
import run_costs
import runs
import scope
import test_collection
import test_local_ocr


KEY='sk-'+'for-testing-only'*2
UNTIL=str(date.today()+timedelta(days=3))


class Provider:
    def __init__(self,*args):
        self.counts=0
        self.requests=[]
        self.lost=False

    def count(self,body):
        self.counts+=1
        return 1000

    def create_response(self,job,rid,body,mode):
        assert job==rid and mode=='standard' and body['model']==R.MODEL
        assert body['store'] is False and body['reasoning']['effort']=='low'
        self.requests.append(body)
        if self.lost:
            raise TimeoutError('timeout')
        if body['instructions']==R.INSPECT:
            self.empty=body['input'][0]['content'][1]['text']=='[]'
            region=(dict(id=0,box=[33,400,370,550],text='Library hours') if self.empty else
                    dict(id=1,box=[],text='5000'))
            data=dict(regions=[region],incomplete=False)
        else:
            data=dict(readings=[dict(crop=1,text='Library hours' if self.empty else '5000')])
        return dict(id='resp_'+rid,metadata=dict(desk_candidate=job,request=rid),
              reasoning=dict(effort='low'),service_tier='default',store=False,
              model=body['model'],max_output_tokens=body['max_output_tokens'],status='completed',
              usage=dict(input_tokens=1000,output_tokens=100,input_tokens_details=dict(
                  cached_tokens=0,cache_write_tokens=0)),
              output=[dict(type='message',content=[dict(type='output_text',text=L.encode(data))])]),'request_'+rid


class PaidScans(unittest.TestCase):
    def setUp(self):
        test_collection.Workflow.setUp(self)
        self.provider=Provider()
        self.enterContext(patch('batch_candidate.transport.API',return_value=self.provider))
        self.enterContext(patch.object(O,'installed',return_value=True))
        self.manager=runs.Manager(supervised_agent=True)
        self.control=self.enterContext(closing(runs.database()))
        self.page=test_local_ocr.output('incorrect')
        self.page['lines'][0]['box']=[50,20,500,140]
        self.sha='a'*64
        self.identity=(self.sha,O.worker.VERSION,1)
        self.payload=R.inspect(R.MODEL,b'png',self.page)
        self.spec=dict(city=test_collection.CITY,classModel='gpt-6.2-sol',classEffort='low',
            workflow='complete',lanes=['file','process','classify','store'],fieldReview=True,
            sectional=True,completeArchive=True,reviewBeforeMerge=True,agentReview=True,
            grantUntil=UNTIL,scanOcr=True,paidOcr=True,budgetCents=3)

    def grant(self,cents=3):
        return R.Grant(KEY,UNTIL,cents=cents)

    def call(self,grant):
        return grant.call(self.control,self.identity,'inspect',self.payload,L.running)

    def test_automatic_requires_explicit_consent_and_api_limit(self):
        args=dict(action='start',spec=self.spec,shareOriginals=True,allowStore=False,
                  apiKey=KEY,allowAPI=True,availableCents=3)
        with self.assertRaisesRegex(ValueError,'Confirm paid scan'):
            self.manager.command(self.db,args)
        for changes in [dict(budgetCents=0),dict(scanOcr=False),dict(paidOcr=1),
                        dict(classModel=scope.AGENT_CODEX_MODEL,grantUntil='2000-01-01')]:
            with self.assertRaises(ValueError):
                scope.validate(self.db,dict(self.spec,**changes))
        self.assertFalse(scope.validate(self.db,dict(self.spec,paidOcr=False))['paidOcr'])
        self.assertFalse(self.provider.counts)

    def test_signed_classification_still_needs_key_for_ocr(self):
        spec=scope.validate(self.db,dict(self.spec,classModel=scope.AGENT_CODEX_MODEL))
        self.assertTrue(runs.needs_key(spec,None))
        self.assertFalse(runs.needs_key(dict(spec,paidOcr=False),None))

    def test_signed_run_reuses_scan_receipt_and_respects_stop(self):
        spec=dict(self.spec,classModel=scope.AGENT_CODEX_MODEL)
        with patch('codex_plan.models',return_value=[dict(name='gpt-6.2-sol',efforts=['low'])]):
            run=self.manager.command(self.db,dict(action='start',spec=spec,shareOriginals=True,
                allowStore=False,apiKey=KEY,allowAPI=True,allowCodex=True,
                allowPaidOcr=True,availableCents=3))['id']
        db=self.control
        job=dict(id=run,spec=spec)
        job['pass']=1
        with db:
            db.execute("UPDATE runs SET status='stopping' WHERE id=?",(run,))
            db.execute("INSERT INTO field_work(item,run,status,sha,revision) values(?,?, 'staged',?,0)",
                       (12,run,self.sha))
        def submit(ledger,item,sha,grant):
            self.assertEqual((item,sha),(12,self.sha))
            self.call(grant)
            return dict(state='finished',pages=1,note='')
        with patch.object(L,'get',return_value=dict(step='merge',media='application/pdf')), \
                patch.object(self.manager.scans,'collection',side_effect=submit) as submit_scan:
            self.manager.finish_scans(db,self.db,job)
            self.assertEqual(db.execute('select status from runs').fetchone()[0],'stopping')
            submit_scan.assert_not_called()
            with db:
                db.execute("UPDATE runs SET status='running' WHERE id=?",(run,))
            self.assertEqual(self.manager.finish_scans(db,self.db,job),0)
            self.assertEqual(self.manager.finish_scans(db,self.db,job),0)
            submit_scan.assert_called_once()
        self.assertEqual(len(self.provider.requests),1)
        self.assertEqual(runs.batch_budget(db,run)['spent'],1_500_000)
        self.assertEqual(runs.class_usage(db,run=run)[0],0)

    def test_unauthorized_manual(self):
        with self.assertRaisesRegex(ValueError,'Confirm public'):
            self.manager.scan(self.db,dict(paidOcr=True))
        with self.assertRaisesRegex(ValueError,'limit'):
            self.manager.scan(self.db,dict(paidOcr=True,shareOriginals=True,budgetCents=-3))
        self.assertFalse(self.provider.counts)

    def test_no_submission_if_limit_too_low(self):
        with self.assertRaisesRegex(ValueError,'available budget'):
            self.call(self.grant(1))
        self.assertEqual(self.provider.requests,[])
        self.assertEqual(R.totals(self.control,self.sha)['held'],0)

    def test_lost_receipt_never_retried(self):
        self.provider.lost=True
        with self.assertRaisesRegex(ValueError,'Reservation kept'):
            self.call(self.grant())
        self.provider.lost=False
        with self.assertRaisesRegex(ValueError,'Unconfirmed'):
            self.call(self.grant(10))
        self.assertEqual(len(self.provider.requests),1)
        self.assertEqual(R.totals(self.control,self.sha)['held'],18_500_000)

    def test_concurrent_reservations_share_one_limit(self):
        # This per-PDF allowance can fund either page but not both in flight.
        dispatch=self.provider.create_response
        started,release=Event(),Event()
        def hold(*args):
            started.set()
            self.assertTrue(release.wait(5))
            return dispatch(*args)
        def inspect():
            with closing(runs.database()) as db:
                return self.grant(2).call(db,self.identity,'inspect',self.payload,L.running)
        self.provider.create_response=hold
        with ThreadPoolExecutor(max_workers=1) as pool:
            first=pool.submit(inspect)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(R.totals(self.control,self.sha)['held'],18_500_000)
                with self.assertRaisesRegex(ValueError,'available budget'):
                    self.grant(2).call(self.control,(self.sha,O.worker.VERSION,2),
                                       'inspect',self.payload,L.running)
            finally:
                release.set()
            self.assertEqual(first.result()['regions'][0]['text'],'5000')
        self.assertEqual(len(self.provider.requests),1)

    def test_interrupted_replay_and_tamper(self):
        first=self.call(self.grant())
        self.assertEqual(self.call(self.grant()),first)
        self.assertEqual(R.totals(self.control,self.sha),dict(spent=1500000,calls=1,held=0))
        with self.control:
            self.control.execute("update scan_calls set response=json_set(response,'$.output[0].content[0].text','{}')")
        with self.assertRaisesRegex(ValueError,'receipt changed'):
            self.call(self.grant())
        self.payload['instructions']+='!'
        with self.assertRaisesRegex(ValueError,'request changed'):
            self.call(self.grant())
        self.assertEqual(self.provider.counts,1)
        self.assertEqual(len(self.provider.requests),1)

    def test_paid_ocr_cannot_spend_credit_reserved_by_other_work(self):
        self.manager.command(self.db,dict(action='updateCredit',availableCents=2,grantUntil=UNTIL,
                                          creditRevision=0,confirmed=True))
        with self.control:
            self.control.execute("""INSERT INTO field_work(item,run,revision,sha,status,held)
                                  VALUES(5,1,1,'other','active',10000000)""")
        with self.assertRaisesRegex(ValueError,'API credit'):
            self.call(self.grant())
        self.assertFalse(self.provider.requests)
        with self.control:
            self.control.execute("UPDATE field_work SET held=0")
        self.call(self.grant())
        self.assertEqual(runs.credit_left(self.control),18_500_000)

    def test_exact_batch_balance_and_pause(self):
        start=self.manager.command(self.db,dict(action='start',spec=self.spec,shareOriginals=True,
             allowStore=False,apiKey=KEY,allowAPI=True,allowPaidOcr=True,availableCents=3))
        i=start['id']
        db=self.control
        with db:
            db.execute("UPDATE runs SET status='running' WHERE id=?",(i,))
            db.execute("INSERT INTO field_work(item,run,status,sha,revision,spent) values(?,?, 'staged',?,0,?)",
                       (12,i,self.sha,12000000))
        g=R.Grant(KEY,UNTIL,run=i,item=12)
        with self.assertRaisesRegex(ValueError,'available budget'):
            self.call(g)
        with db:
            db.execute("UPDATE field_work SET spent=11500000")
        self.call(g)
        self.assertEqual(runs.batch_budget(db,i)['left'],17000000)
        charges=run_costs.breakdown(db,i,self.spec,{},runs.class_usage(db,run=i))
        self.assertEqual(charges['stages']['ocr']['usd'],1_500_000)
        self.assertEqual(charges['total']['usd'],13_000_000)
        self.assertEqual(run_costs.reported(db)['usd'],13_000_000)
        self.identity=(self.sha,O.worker.VERSION,2)
        with db:
            db.execute("UPDATE runs SET status='paused'")
        with self.assertRaisesRegex(ValueError,'authorized'):
            self.call(g)
        self.assertEqual(len(self.provider.requests),1)

    def test_resolver_reopens_geometry_and_challenges_disagreement(self):
        canvas=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,600,400),False)
        canvas.clear_with(255)
        png=canvas.tobytes('png')
        page=dict(self.page,width=600,height=400,render_sha256=L.sha(png))
        page['lines'][0].update(inner=[50,20,497,130],text='5009')
        grant=self.grant(50)
        original=self.provider.create_response
        def answer(job,rid,body,mode):
            data,key=original(job,rid,body,mode)
            if body['instructions']==R.RESOLVE:
                data['output'][0]['content'][0]['text']=L.encode(dict(readings=[
                    dict(crop=1,text='5000',intact=True,reason='All four digits visible above the border')]))
            return data,key
        self.provider.create_response=answer
        def enhance():
            return grant.enhance(self.control,self.sha,1,png,page,L.running)
        result=enhance()
        self.assertEqual(O.search_text(dict(page,assist=result)),'5000')
        self.assertEqual(result,enhance())
        self.assertEqual([b['instructions'] for b in self.provider.requests],[R.INSPECT,R.EXTEND,R.RESOLVE])
        self.assertNotIn('5000',[v.get('text') for v in self.provider.requests[1]['input'][0]['content']])
        self.assertEqual(R.totals(self.control,self.sha),dict(calls=3,spent=4500000,held=0))

    def test_conflicted_line_isolated_even_when_last_call_unavailable(self):
        canvas=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,600,400),False)
        canvas.clear_with(255)
        png=canvas.tobytes('png')
        page=dict(self.page,width=600,height=400,render_sha256=L.sha(png))
        page['lines'].append(dict(page['lines'][0],text='unaffected',box=[50,150,500,250]))
        grant=self.grant()
        proposal=dict(regions=[dict(id=1,text='5000',box=[])],incomplete=False)
        review=dict(readings=[dict(crop=1,text='5008')])
        with patch.object(grant,'call',side_effect=[proposal,review,ValueError('Out of budget')]):
            res=grant.enhance(self.control,self.sha,1,png,page,L.running)
        self.assertEqual(res['hidden'],[1])
        self.assertEqual(res['pending'],'Out of budget')
        self.assertEqual(O.search_text(dict(page,assist=res)),'unaffected')
        selected=R.locations(page,proposal)[0]
        self.assertFalse(R.disputed_lines(page,selected,dict(readings=[dict(crop=1,text='incorrect')]),[]))
        self.assertFalse(R.disputed_lines(page,selected,dict(readings=[dict(crop=1,text='')]),[]))

    def test_only_corroborated_intact_alternative_at_same_location(self):
        area=dict(id=3,box=[5,5,65,65],text='1500')
        confirm=dict(readings=[dict(crop=1,text='1508')])
        questions=R.questions([area],confirm,[])
        good=dict(crop=1,text='1508',intact=True,reason='Legible')
        def resolve(*rows):
            return list(R.resolved([area],questions,dict(readings=rows)))
        self.assertEqual(resolve(good),[dict(area,text='1508')])
        self.assertFalse(resolve(good,good))
        for change in [dict(crop=True),dict(crop=2),dict(text='1058'),dict(intact=False),dict(reason='')]:
            self.assertFalse(resolve(dict(good,**change)))
        blank=dict(area,text='')
        self.assertFalse(R.confirmed([blank],dict(readings=[dict(crop=1,text='')])))
        self.assertEqual(R.questions([blank],confirm,[])[1]['alternatives'],['1508'])

    def test_visual_review_can_choose_local_spelling_and_see_no_vote_counts(self):
        page=self.page
        page['lines'][0]['text']='שדרות התמר'
        region=dict(id=1,text='שדרות התומר',box=page['lines'][0]['box'])
        review=dict(readings=[dict(crop=1,text=region['text'])])
        ruling=dict(readings=[dict(crop=1,text='שדרות התמר',intact=True,fields=[],
                                   reason='No extra vertical stroke in the original')])
        canvas=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,600,400),False)
        canvas.clear_with(255)
        png=canvas.tobytes('png')
        page.update(width=600,height=400,render_sha256=L.sha(png))
        grant=self.grant(50)
        proposal=dict(regions=[dict(region,box=[])],incomplete=False)
        with patch.object(grant,'call',side_effect=[proposal,review,ruling]) as calls:
            assist=grant.enhance(self.control,self.sha,1,png,page,L.running)
        self.assertEqual([c.args[2] for c in calls.call_args_list],['inspect','verify','focus'])
        question=calls.call_args.args[3]['input'][0]['content'][-1]['text']
        self.assertEqual(question.count('שדרות התמר'),1)
        self.assertEqual(question.count('שדרות התומר'),1)
        self.assertEqual(O.search_text(dict(page,assist=assist)),'שדרות התמר')
        self.assertEqual(assist['withheld'],0)
        for text,route in [('שדרות התמר',False),('שדרות–התמר',False),('שדרות התמרי',True),
                           ('שדרות התם',False),('שדרות התמ',True),('שדרות התמד',True)]:
            self.assertEqual(R.changed_spelling(page,dict(region,text=text)),route,text)

    def test_field_rescue_never_builds_a_number_or_name_from_pieces(self):
        area=dict(id=1,text='שם משפחה | 01 - 02 - 2023 | 12345 | נוה-גנים',box=[10,10,100,90])
        problems={1:dict(alternatives=[area['text'],'חלופה אחרת'])}
        row=dict(crop=1,text='',intact=True,reason='The complete name and code are clear.',
                 fields=['שם משפחה','12345','12345','123','גנים','02','01 - 02',
                         '2023','משפחה אחרת','01-02-2023','',True,'|'])
        resolved=list(R.resolved([area],problems,dict(readings=[row])))
        self.assertEqual([v['text'] for v in resolved],['שם משפחה','12345'])
        self.assertTrue(all(v['partial'] and v['box']==area['box'] for v in resolved))
        page=dict(self.page,assist=dict(regions=resolved))
        self.assertEqual(O.search_text(page),'שם משפחה\n12345')
        for change in [dict(intact=False),dict(crop=2),dict(reason=''),dict(text='invented')]:
            self.assertFalse(list(R.resolved([area],problems,dict(readings=[dict(row,**change)]))))
        self.assertFalse(list(R.resolved([area],problems,dict(readings=[row,row]))))

    def test_extension_needs_independent_confirmation_and_stays_on_the_page(self):
        canvas=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,600,400),False)
        canvas.clear_with(255)
        png=canvas.tobytes('png')
        page=dict(self.page,width=600,height=400,render_sha256=L.sha(png),lines=[])
        proposal=dict(regions=[dict(id=0,box=[0,880,230,1000],text='15/04/')],incomplete=False)
        review=dict(readings=[dict(crop=1,text='15/04/2024',extend=True)])
        grant=self.grant(50)
        for answer,expected in [('15/04/2024',True),('15/04/2023',False),('',False)]:
            ruling=dict(readings=[dict(crop=1,text=answer,fields=[],intact=True,reason='Read the entire stamp')])
            with patch.object(grant,'call',side_effect=[proposal,review,ruling]) as calls:
                assist=grant.enhance(self.control,self.sha,1,png,page,L.running)
            self.assertEqual(calls.call_count,3)
            self.assertNotIn('15/04',L.encode(calls.call_args_list[1].args[3]['input'][0]['content'][0]))
            self.assertEqual(bool(assist['regions']),expected)
            if expected:
                result=assist['regions'][0]
                self.assertEqual(result['box'],[0,336,234,400])
                self.assertTrue(result['extended'])

    def test_blank_disagreement_does_not_republish_junk_or_hide_unrelated_text(self):
        page=self.page
        region=dict(id=1,text='',box=page['lines'][0]['box'])
        self.assertEqual(R.disputed_lines(page,[region],dict(readings=[dict(crop=1,text='')]),[]),[1])
        self.assertFalse(R.disputed_lines(page,[region],dict(readings=[]),[]))

    def test_rejected_fragment_cannot_reinstate_noisy_local_text(self):
        proposal=[dict(id=1,text='7',box=self.page['lines'][0]['box'])]
        blank=dict(readings=[dict(crop=1,text='')])
        declined=dict(readings=[dict(crop=1,text='',fields=[],intact=False,reason='Clipped')])
        self.assertEqual(R.disputed_lines(self.page,proposal,blank,[],ruling=declined),[1])
        self.assertEqual(R.disputed_lines(self.page,proposal,blank,[]),[])
        self.assertEqual(R.disputed_lines(self.page,proposal,blank,[],ruling=declined,legacy=True),[])
        supports=dict(readings=[dict(crop=1,text='incorrect')])
        self.assertEqual(R.disputed_lines(self.page,proposal,supports,[],ruling=declined),[])

    def test_legacy_resolution_never_charges_for_new_prompt(self):
        canvas=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,600,400),False)
        canvas.clear_with(255)
        png=canvas.tobytes('png')
        page=dict(self.page,width=600,height=400,render_sha256=L.sha(png))
        page['lines'][0]['inner']=[50,20,497,130]
        g=self.grant(50)
        def pay(phase,body):
            return g.call(self.control,self.identity,phase,body,L.running)
        proposal=pay('inspect',R.inspect(R.MODEL,png,page))
        picks=R.locations(page,proposal)[0]
        check=pay('verify',R.verify(R.MODEL,png,picks))
        pay('resolve',R.verify(R.MODEL,png,picks,disputes=R.questions(picks,check,[]),legacy=True))
        self.provider.lost=True
        result=g.enhance(self.control,self.sha,1,png,page,L.running)
        self.assertNotIn('pending',result)
        self.assertEqual(len(self.provider.requests),3)
        self.assertEqual(self.provider.counts,3)

    def test_geometry_and_corner_abstention(self):
        page=self.page
        a=dict(id=1,box=[],text='42')
        bad=[dict(a,id=0,box=[-1,1,5,6]),dict(a,id=300),dict(a,id=True),dict(a,text='')]
        choices,partial=R.locations(page,dict(regions=bad+[a,a],incomplete=False))
        self.assertTrue(partial)
        self.assertEqual(len(choices),1)
        canvas=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,510,160),False)
        canvas.clear_with(255)
        png=canvas.tobytes('png')
        self.assertTrue(list(R.additions(page,choices,png)))
        page['lines'][0]['inner']=[50,20,497,130]
        self.assertFalse(list(R.additions(page,choices,png)))
        self.assertEqual(list(R.additions(page,[dict(choices[0],text='שם')],png))[0]['text'],'שם')

    def test_internal_ink_and_table_border(self):
        pixels=bytearray([255]*400)
        rect=[4,4,16,16]
        self.assertFalse(R.internal_rule(pixels,20,rect))
        pixels[244:256]=bytes(12)
        self.assertTrue(R.internal_rule(pixels,20,rect))
        pixels[240:260]=bytes(20)
        self.assertFalse(R.internal_rule(pixels,20,rect))

    def test_review_requires_unique_blind_match(self):
        choices=[dict(text='21/3/22',id=1,box=self.page['lines'][0]['box'])]
        hit=dict(crop=1,text='21/3/22')
        for rows in [[],[hit,hit],[dict(hit,text='21/8/22')],[dict(hit,crop=True)]]:
            self.assertFalse(R.confirmed(choices,dict(readings=rows)))
        self.assertEqual(R.confirmed(choices,dict(readings=[hit])),choices)

    def test_empty_detection_recover_by_coordinates(self):
        page=dict(self.page,lines=[])
        missing=dict(id=0,text='ABC',box=[20,30,130,200])
        picks,partial=R.locations(page,dict(regions=[missing],incomplete=False))
        self.assertFalse(partial)
        self.assertEqual(picks[0]['box'],[60,40,390,264])
        self.assertEqual(O.search_text(dict(page,assist=dict(regions=picks))),'ABC')

    def test_local_page_error_still_checks_scan_but_never_native_page(self):
        self.path=self.root/'document.pdf'
        self.path.write_bytes(test_collection.fixture())
        self.sha=L.digest(self.path)
        self.ident='doc-'+self.sha[:20]
        test_local_ocr.LocalScans.archive(self)
        @contextmanager
        def local(check):
            def fail(page):
                self.assertEqual(page.number,1)
                raise ValueError('Local page failure')
            yield fail
        with patch.object(O,'recognizer',local):
            info=O.recover(self.path,self.sha)
        self.assertEqual(info['scans'],[2])
        self.assertEqual(info['errors'],{2:'Local page failure'})
        with closing(O.open_index()) as db:
            O.assist(db,self.path,self.sha,info,self.grant(10),L.running)
        state=O.status(self.db,dict(doc=self.ident,q='Library hours'))
        self.assertEqual(state['hits'],[2])
        self.assertEqual(state['localErrors'],1)
        self.assertEqual(state['assisted'],1)
        self.assertEqual(info['errors'],{})
        self.assertEqual(len(self.provider.requests),2)
        self.assertEqual(self.provider.requests[0]['input'][0]['content'][1]['text'],'[]')
        self.assertNotIn('Library hours',L.encode(self.provider.requests[1]))

    def test_manual_scan_partial_resume_and_independent_reading(self):
        self.path=self.root/'document.pdf'
        self.path.write_bytes(test_collection.fixture())
        self.sha=L.digest(self.path)
        self.ident='doc-'+self.sha[:20]
        test_local_ocr.LocalScans.archive(self)
        q=dict(doc=self.ident,sha=self.sha,paidOcr=True,allowAPI=True,shareOriginals=True,
               grantUntil=UNTIL,apiKey=KEY,availableCents=60,budgetCents=2)
        with pymupdf.open(self.path) as pdf:
            image=pdf[1].get_pixmap(matrix=pymupdf.Matrix(6,6),alpha=False).tobytes('png')
        self.page['render_sha256']=L.sha(image)
        # The first response fits, then a deliberately smaller remaining balance
        # blocks the blind reading without authorizing a duplicate inspection.
        self.provider.count=lambda body:1000 if body['instructions']==R.INSPECT else 2500
        @contextmanager
        def local(check):
            yield lambda p: self.page
        self.enterContext(patch.object(O,'recognizer',local))
        def work():
            self.manager.scan(self.db,q)
            with closing(O.open_index()) as db:
                job=db.execute('SELECT * FROM scan_jobs').fetchone()
                self.assertNotIn(KEY,job['origin'])
                self.manager.scans.execute(db,job)
            return O.status(self.db,dict(doc=self.ident,q='5000'))
        partial=work()
        self.assertEqual(partial['state'],'partial',partial)
        self.assertEqual(len(self.provider.requests),1)
        self.assertEqual(partial['hits'],[])
        self.assertTrue(O.status(self.db,dict(doc=self.ident,q='incorrect'))['hits'])
        q['budgetCents']=5
        self.provider.count=lambda body:1000
        finished=work()
        self.assertEqual(finished['state'],'finished',finished)
        self.assertEqual(finished['assisted'],1)
        self.assertEqual(finished['hits'],[2])
        self.assertEqual(finished['api'],dict(calls=2,spent=3000000,held=0))
        self.assertFalse(O.status(self.db,dict(doc=self.ident,q='incorrect'))['hits'])
        self.assertIn('incorrect',L.encode(self.provider.requests[0]))
        self.assertNotIn('incorrect',L.encode(self.provider.requests[1]))
        self.assertNotIn('5000',L.encode(self.provider.requests[1]['input'][0]['content'][0]))
        self.assertEqual(work()['hits'],[2])
        self.assertEqual(len(self.provider.requests),2)
        self.assertEqual(self.arc.execute('SELECT count(*) FROM page_search').fetchone()[0],1)
