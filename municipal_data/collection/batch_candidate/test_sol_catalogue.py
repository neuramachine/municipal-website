"""Sol text review and the one-call conflict route, without provider traffic."""
from copy import deepcopy
from unittest import TestCase

from . import agent, agent_source as source, pricing, workflow
from .test_agent import run, submit
from . import test_catalogue as catalogue


class SolCatalogueTests(TestCase):
    def test_external_context_requires_both_readers_and_printed_municipal_evidence(self):
        from . import approval
        p=deepcopy(self.p)
        p['pdf_review']=1
        p['excerpts']['1']='Meeting 2025-06-12\nAshdod district improvement plan'
        b=p['bound']
        url='https://example.gov.il/file.pdf'
        b.update(published=None,url=url,external_publication=dict(registered_name='Ashdod',candidate=b['city'],
            file=url,sha256=b['sha'],publisher_host='example.gov.il'))
        a=deepcopy(self.left)
        for row in a['findings']:
            if row['field']=='relationship':
                row.update(value='external_context',reason='The project concerns Ashdod')
            elif row['field']=='issuer':
                row.update(value='District commission')
        first,_=run(p)
        self.assertEqual(catalogue.payload(first)['source']['publication']['candidate_municipality'],'Ashdod')
        step,result=run(p,a,a)
        self.assertIsNone(step)
        self.assertEqual(result['state'],'pending_approval',result['issues'])
        self.assertEqual(result['label']['publisher'],'example.gov.il')
        self.assertEqual(result['claims']['municipality']['verified_by'],list(agent.C.READS))
        self.assertEqual(approval.eligible(p,result),[])
        self.assertFalse(agent.review.source_review_allowed(result))
        excluded=deepcopy(a)
        for row in excluded['findings']:
            if row['field']=='decision':
                row.update(value='exclude',reason='The project governs a different authority')
            elif row['field']=='relationship':
                row.update(value='',status='absent',reason='Only the contractor address is local')
        step,negative=run(p,excluded,excluded)
        self.assertIsNone(step)
        self.assertEqual(negative['state'],'skipped')
        self.assertFalse(negative['merge_authorized'])
        self.assertEqual(set(negative['scope']['external_exclusion']),set(agent.C.READS))
        step,split=run(p,excluded,a)
        self.assertFalse(split and split['state']=='skipped')
        unclear=deepcopy(excluded)
        next(row for row in unclear['findings'] if row['field']=='use').update(status='ambiguous')
        step,uncertain=run(p,excluded,unclear)
        self.assertFalse(uncertain and uncertain['state']=='skipped')
        disputed=deepcopy(result['readings'])
        disputed['independent']['rows']['decision']['status']='ambiguous'
        self.assertNotIn('municipality',agent.review.provenance(p,disputed))
        for kind in ['municipal','absent','conflict']:
            changed=deepcopy(result)
            changed['readings']['independent']['rows']['relationship'].update(value=kind)
            with self.assertRaises(ValueError):
                approval.eligible(p,changed)
        p['excerpts']['1']='Meeting 2025-06-12\nAshdodon district improvement plan'
        row=next(r for r in a['findings'] if r['field']=='relationship')
        with self.assertRaisesRegex(ValueError,'jurisdiction'):
            agent.review.validate(source.Source(p),row,['t1:1-2'],judging=False)

    def setUp(self):
        self.p,self.left=catalogue.CatalogueTests().sample()
        self.p.update(review_format=source.SOL_FORMAT,catalogue_model=pricing.SOL)

    def test_two_readers_must_independently_support_all_critical_fields(self):
        from . import approval
        p=dict(self.p,pdf_review=1)
        step,result=run(p,self.left,self.left)
        self.assertIsNone(step)
        self.assertEqual(result['state'],'pending_approval')
        self.assertEqual(set(result['readings']),{'initial','independent'})
        self.assertEqual(approval.eligible(p,result),[])
        changed=deepcopy(result)
        changed['readings']['independent']['rows']['title']['value']='Another title'
        with self.assertRaises(ValueError):
            approval.eligible(p,changed)
        for field in ('issuer','role','title','topic','date'):
            other=deepcopy(self.left)
            row=next(r for r in other['findings'] if r['field']==field)
            if field=='topic':
                other['findings'].remove(row)
            elif field=='date':
                row['value']='meeting:2025-06-13'
                row['refs']=['p1.image']
                other['date_observations'][0].update(normalized='2025-06-13',printed='2025-06-13',refs=['p1.image'])
            elif field=='role':
                row['value']='committee_minutes'
            else:
                row['value']+=' changed'
            extra=[submit(inspect=['p1.image'],notes=['Verify day'])] if field=='date' else []
            task,_=run(p,self.left,*extra,other)
            self.assertEqual(task[1],'adjudicate',field)

    def test_share_requested_page_without_reason_or_vote(self):
        p=dict(self.p,pdf_review=1)
        open_page=submit(inspect=['p1.image'],notes=['Private ambiguous date reason'])
        for prior in ((open_page,self.left),(open_page,self.left,dict(self.left,findings=self.left['findings'][:-1]))):
            task,_=run(p,*prior)
            for mode in ('standard','codex'):
                body=agent.for_transport(p,task[2],mode)
                self.assertNotIn('Private ambiguous date reason',str(body))
                self.assertIn('p1.image',catalogue.payload(task)['delivered'])
                self.assertEqual(sum(c['type']=='input_image' for c in body['input'][0]['content']),1)
        no_reason=submit(inspect=['p1.image'])
        task,_=run(p,no_reason,self.left)
        self.assertNotIn('p1.image',catalogue.payload(task)['delivered'])

    def test_reviews_keep_legacy_and_ocr_separate(self):
        self.assertTrue(source.current_catalogue(self.p))
        self.assertTrue(source.sol_text(self.p))
        self.assertFalse(source.current_catalogue(dict(self.p,review_format=9)))
        self.assertFalse(source.current_catalogue(dict(self.p,catalogue_model=pricing.TERRA)))
        normal=workflow.catalogue_models(text_first=True,first=pricing.TERRA)
        for p in (dict(self.p,local_ocr_sha='scan'),
                  dict(self.p,coverage=dict(self.p['coverage'],ocr=[1])),
                  dict(self.p,review_format=9,catalogue_model=pricing.TERRA)):
            self.assertFalse(source.sol_text(p))
            self.assertEqual(workflow.review_models(p),normal)
        step,_=run(self.p)
        body=agent.for_transport(self.p,step[2],'standard')
        self.assertEqual(body['model'],pricing.SOL)
        self.assertEqual(body['reasoning']['effort'],'low')
        self.assertIn(agent.SOL_READING,body['instructions'])
        self.assertNotIn(agent.FIELD_CHECKS,body['instructions'])
        self.assertEqual([x['type'] for x in body['input'][0]['content']],['input_text'])
        self.assertEqual(catalogue.payload(step)['source']['publication'],{'municipality':'Ashdod'})

    def test_new_scans_use_sol_without_losing_ocr_evidence(self):
        right=deepcopy(self.left)
        for row in right['findings']:
            if row['field']=='role':
                row['value']='committee_minutes'
        for pages in ([1],[1,2,3]):
            p=dict(self.p,sol_all_pdfs=True,local_ocr_sha='scan',
                   coverage=dict(self.p['coverage'],ocr=pages))
            self.assertFalse(source.sol_text(p))
            self.assertEqual(workflow.review_models(p),workflow.sol_models())
            for mode in ('standard','8h','codex'):
                for prior,expected in [((),pricing.SOL),((self.left,),pricing.SOL),
                                       ((self.left,self.left),pricing.SOL),((self.left,right),pricing.ASTRA)]:
                    step,_=run(p,*prior)
                    body=agent.for_transport(p,step[2],mode)
                    self.assertEqual([body['model'],body['reasoning']['effort']],[expected,'low'])
                    self.assertEqual(catalogue.payload(step)['source']['ocr_pages'],pages)

    def test_conflicts_only_once_across_both_providers(self):
        right=deepcopy(self.left)
        for row in right['findings']:
            if row['field']=='role':
                row['value']='committee_minutes'
        for modes in ('standard','8h','codex'):
            for prior,model in [((),pricing.SOL), ((self.left,),pricing.SOL),
                                ((self.left,self.left),pricing.SOL), ((self.left,right),pricing.ASTRA),
                                ((self.left,right,submit(inspect=['p1.image'],notes=['Unreadable date'])),pricing.SOL)]:
                step,_=run(self.p,*prior)
                body=agent.for_transport(self.p,step[2],modes)
                self.assertEqual([body['model'],body['reasoning']['effort']],[model,'low'])
                self.assertEqual(workflow.request_choice(self.p,modes,step[1],body),[model,'low'])
                self.assertEqual(body,agent.for_transport(self.p,step[2],'standard'))

    def test_positive_disagreements_only(self):
        for key,left,right,hard in [
                ('date','meeting:2025-06-23','meeting:2025-06-24',True),
                ('date','reporting:2025','reporting:2025',False),
                ('title','Notice 6/32','Notice 32/6',True),
                ('title','Notice 6/32','Notice 6/32 2025',False),
                ('title','Notice','Notice to residents',False),
                ('issuer','Office','Council',False)]:
            alternatives=[dict(status='supported',value=v) for v in (left,right)]
            self.assertEqual(agent.review.critical_conflict({key:alternatives}),hard)
            alternatives[1]['status']='absent'
            self.assertFalse(agent.review.critical_conflict({key:alternatives}))

    def test_astra_prices_preserve_prior_tariffs(self):
        for mode in ('8h','standard'):
            self.assertNotIn(pricing.ASTRA,pricing.tariff(mode,pricing.SOL)['rates'])
            self.assertEqual(pricing.cost(pricing.ASTRA,3000,800,1500,700,200,mode=mode),
                             4*pricing.cost(pricing.SOL,3000,800,1500,700,200,mode=mode))
            self.assertGreater(pricing.reserve(pricing.ASTRA,3000,8192,mode),
                               pricing.cost(pricing.ASTRA,3000,800,mode=mode))
        self.assertEqual(pricing.cost(pricing.ASTRA,1000000//10,0,mode='standard'),800000000)

    def test_signed_in_replays_sol_without_api_spend(self):
        catalogue.CatalogueTests.check_standalone(self,pricing.SOL,workflow.sol_models())

    def test_reject_missing_signed_conflict_reader(self):
        from unittest.mock import patch
        import runs
        access=[dict(name=m,efforts=[e]) for m,e in
                [(pricing.SOL,'low'),(pricing.LUNA,'medium'),(pricing.TERRA,'low')]]
        with patch.object(runs.codex_plan,'models',return_value=access):
            with self.assertRaisesRegex(ValueError,'gpt-6.3-astra at low'):
                runs.signed_readers(pricing.SOL,True)
            access.append(dict(name=pricing.ASTRA,efforts=['low']))
            self.assertEqual(runs.signed_readers(pricing.SOL,True),'codex:gpt-6.2-sol')

    def test_conflict_review_prices_and_does_not_bypass_hold(self):
        from contextlib import closing
        from . import approval, store
        work,item=catalogue.CatalogueTests.run_scholarship(self,first=pricing.SOL,disagreement=True)
        self.assertEqual(work['status'],'staged',work['message'])
        self.assertEqual(item['step'],'merge')
        self.assertFalse(item['doc'])
        with closing(approval.L.connect(approval.managed_path(work['item']))) as w:
            _,_,_,r=approval.worker_result.completed(w,work['item'])
            self.assertEqual(r['catalogue_review']['role_options'],['notice','other'])
            models=[v[0] for v in w.execute('select model from requests order by section')]
            self.assertEqual(models,[pricing.SOL,pricing.SOL,pricing.ASTRA])
            self.assertEqual(work['spent'],sum(pricing.cost(m,1000,300,100,mode='standard') for m in models))
            self.assertEqual(work['held'],0)
            self.assertEqual(set(store.setting(w,'prices')['rates']),{pricing.SOL,pricing.ASTRA})
            with w:
                w.execute("update requests set model=? where stage='adjudicate'",(pricing.SOL,))
            with self.assertRaises(ValueError):
                approval.worker_result.completed(w,work['item'])

    def test_conflict_waits_for_requested_visual_evidence(self):
        ask=submit(inspect=['p1.image'],notes=['The heading is broken.'])
        left=deepcopy(self.left)
        next(r for r in left['findings'] if r['field']=='role')['refs']=['p1.image']
        right=deepcopy(left)
        next(r for r in right['findings'] if r['field']=='role')['value']='committee_minutes'
        history=(ask,left,ask,right)
        for replies,model in [((),pricing.SOL),((ask,),pricing.ASTRA),
                              ((submit(inspect=['p1.image']),),pricing.SOL),
                              ((submit(inspect=['p2.image'],notes=['Other page']),),pricing.SOL)]:
            step,_=run(self.p,*history,*replies)
            for mode in ('standard','codex','8h'):
                body=agent.for_transport(self.p,step[2],mode)
                self.assertEqual(model,body['model'])
                if model==pricing.ASTRA:
                    self.assertEqual(body['input'][0]['content'][1]['text'],'p1.image')
                elif not replies:
                    self.assertEqual(len(body['input'][0]['content']),1)

    def test_specificity_check_only_at_adjudication(self):
        other=deepcopy(self.left)
        next(r for r in other['findings'] if r['field']=='title')['value']='Minutes'
        for prior in [(),(other,)]:
            step,_=run(self.p,*prior)
            self.assertNotIn(agent.SOL_TITLE_CHECK,step[2]['instructions'])
            self.assertNotIn(agent.SOL_TOPIC_CHECK,step[2]['instructions'])
        step,_=run(self.p,self.left,self.left)
        self.assertIn(agent.SOL_TITLE_CHECK,step[2]['instructions'])
        step,_=run(self.p,self.left,other)
        self.assertIn(agent.SOL_TITLE_CHECK,step[2]['instructions'])
        self.assertIn(agent.SOL_TOPIC_CHECK,step[2]['instructions'])
        self.assertNotIn(agent.SOL_CONFLICT_CHECK,step[2]['instructions'])
        self.assertEqual(agent.for_transport(self.p,step[2],'standard')['model'],pricing.SOL)

    def test_exhaustion_before_astra_switches_only_the_unsent_check(self):
        from contextlib import closing
        from unittest.mock import patch
        import json
        from . import approval, collection_run as desk, store, test_agent_codex as signed
        signed.SignedAgent.setUp(self)
        args=signed.SignedAgent.hybrid(self,500)
        args.update(authorizeArchive='eligible')
        args['spec'].update(catalogueModel=pricing.SOL,topics=['Scholarship'],broad=True,archiveMode='eligible')
        self.manager.command(self.db,args)

        def reply(job,rid,body,mode):
            self.assertEqual(body['model'],pricing.SOL)
            response,request=self.client.script.reply(job,rid,body,mode)
            if len(self.client.script.sent)==2:
                text=response['output'][0]['content'][0]
                answer=json.loads(text['text'])
                next(v for v in answer['findings'] if v['field']=='role')['value']='notice'
                text['text']=signed.L.encode(answer)
            return response,request

        with (patch.object(desk.Provider,'count',side_effect=[1000,1000,desk.NoFunds('Out of credit')]),
              patch.object(desk.Provider,'create_response',side_effect=reply) as sent):
            for _ in range(20):
                if not self.manager.tick(self.control):
                    break
        work=self.control.execute('select * from field_work').fetchone()
        self.assertEqual(work['status'],'staged',work['message'])
        self.assertEqual((sent.call_count,self.client.calls,work['held']),(2,1,0))
        self.assertEqual(work['spent'],2*pricing.cost(pricing.SOL,1000,300,100,mode='standard'))
        with closing(approval.open_managed(work['item'])) as worker:
            self.assertEqual(store.setting(worker,'codex_from'),3)
            _,_,sources,review=approval.worker_result.completed(worker,work['item'])
            self.assertEqual(review['catalogue_review']['role_options'],['notice','other'])
            last=sources['agent.003/adjudicate']
            self.assertEqual((last['model'],last['effort'],last['mode'],last['cost']),
                             (pricing.ASTRA,'low','codex',None))


class FocusedPDF(TestCase):
    def setUp(self):
        self.p,self.a=catalogue.CatalogueTests().sample()
        self.p.update(pdf_review=1,information_dates=3,review_format=source.SOL_FORMAT,
                      catalogue_model=pricing.SOL)
        self.a['information_dates']=[]

    @staticmethod
    def field(answer,name):
        return next(r for r in answer['findings'] if r['field']==name)

    def test_hosting_alone_does_not_assert_issuer_or_enable_decisions(self):
        from . import approval
        for name in ('issuer','relationship'):
            self.field(self.a,name).update(value='',status='absent',refs=[])
        other=deepcopy(self.a)
        self.field(other,'purpose')['value']='Different wording'
        step,r=run(self.p,self.a,other)
        self.assertIsNone(step)
        self.assertEqual(r['classification'],'context_only')
        self.assertFalse(agent.review.source_review_allowed(r))
        self.assertNotIn('issuer',r['claims'])
        self.assertNotIn('purpose',r['claims'])
        self.assertEqual(r['label']['relationship'],'hosted_only')
        self.assertEqual(approval.eligible(self.p,r),[])
        self.field(other,'issuer').update(status='supported',value='Other office',refs=['t1:1-2'])
        task,_=run(self.p,self.a,other)
        self.assertIn('issuer',catalogue.payload(task)['required'])

    def test_review_only_disputed_title_and_validate_both_sources(self):
        from . import approval
        other=deepcopy(self.a)
        self.field(other,'title')['value']='Different heading'
        step,_=run(self.p,self.a,other)
        data=catalogue.payload(step)
        self.assertEqual(data['required'],['title'])
        self.assertEqual(data['delivered'],['t1:1-2'])
        self.assertFalse(data['subjects'])
        self.assertFalse(data['subject_checks'])
        step,r=run(self.p,self.a,other,submit(self.field(self.a,'title')))
        self.assertIsNone(step)
        self.assertIn('adjudicate',r['claims']['title']['verified_by'])
        self.assertEqual(r['claims']['role']['verified_by'],list(agent.C.READS))
        self.assertEqual(approval.eligible(self.p,r),[])
        tampered=deepcopy(r)
        tampered['readings']['independent']['rows']['role']['value']='other'
        with self.assertRaises(ValueError):
            approval.eligible(self.p,tampered)

    def test_disputed_subject_stays_with_judge(self):
        from . import approval
        other=deepcopy(self.a)
        other['findings'].remove(self.field(other,'topic'))
        step,_=run(self.p,self.a,other)
        self.assertEqual(catalogue.payload(step)['required'],['topic/employment'])
        step,r=run(self.p,self.a,other,submit(self.field(self.a,'topic')))
        self.assertIsNone(step)
        self.assertEqual(approval.eligible(self.p,r),[])
        self.assertIn('adjudicate',r['claims']['topic/employment']['verified_by'])

    def test_no_routine_imprint_check_and_conflict_route_preserved(self):
        step,_=run(self.p)
        self.assertIn('Do not open a page just to search',step[2]['instructions'])
        other=deepcopy(self.a)
        self.field(other,'role')['value']='committee_minutes'
        step,_=run(self.p,self.a,other)
        for mode in ('standard','codex'):
            body=agent.for_transport(self.p,step[2],mode)
            self.assertEqual(body['model'],pricing.ASTRA)
