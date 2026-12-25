"""Source Agent catalogue checks with synthetic sources. No provider calls."""
from copy import deepcopy
from contextlib import closing
import json
from unittest import TestCase
from unittest.mock import patch

from . import agent, agent_source as source, approval, pricing, workflow
from .test_agent import packet, reading, submit, run, row


def pdf(pages=35):
    text = 'Meeting 2025-06-12\n' + 'Public committee record. ' * 6
    return dict(packet(*[text] * pages), review_format=5, catalogue_model=pricing.LUNA, scope_years=[2025], require_year=True)


def payload(step):
    return json.loads(step[2]['input'][0]['content'][0]['text'])


class CatalogueTests(TestCase):
    def test_use_check_requires_independent_literal_confirmation(self):
        p,a=self.sample()
        p.update(review_format=source.SOL_FORMAT,catalogue_model=pricing.SOL,sol_all_pdfs=True,
                 investigation_version=source.investigation.VERSION,delivery_version=source.DELIVERY_VERSION)
        first=deepcopy(a)
        next(q for q in first['findings'] if q['field']=='use').update(value='restricted',reason='private rationale')
        self.assertFalse(payload(run(p,first)[0]).get('use_check'))
        p['focused_review']=1
        data=payload(run(p,first)[0])
        self.assertTrue(data['use_check'])
        self.assertNotIn('private rationale',str(data))
        quote='Meeting 2025-06-12'
        confirmed=submit(row('use','restricted','t1:1-2',printed=quote))
        step,result=run(p,first,confirmed)
        self.assertIsNone(step)
        self.assertEqual((result['state'],result['restriction_review']),('held','confirmed'))
        self.assertIn('Both readers confirmed',result['resolution_issues'][0]['reason'])
        self.assertNotIn('Incomplete final catalogue check',result['label']['uncertainty'])
        oversized=deepcopy(p)
        oversized['excerpts']['1']+='\n'+'x'*6500
        self.assertFalse(payload(run(oversized,first)[0]).get('use_check'))
        with self.assertRaises(ValueError):
            approval.eligible(p,result)
        for value,printed in [('restricted','made up'),('restricted',''),('clear',quote)]:
            unsure=submit(row('use',value,'t1:1-2',printed=printed))
            step,_=run(p,first,unsure)
            self.assertEqual(step[1],'independent')
            self.assertFalse(payload(step).get('use_check'))
            conflict=run(p,first,unsure,a)[1]
            self.assertEqual((conflict['state'],conflict['restriction_review']),('held','unresolved'))

    def check_displayed_models(self, work, names):
        import dashboard
        item = dict(id=work['item'], sha=work['sha'], step='initial', revision=work['revision'])
        with self.control:
            self.control.execute("update field_work set status='active' where item=?", (item['id'],))
            displayed = dashboard.classification_job(self.control, item)
            self.control.execute("update field_work set status=? where item=?", (work['status'], item['id']))
        self.assertEqual(displayed['model'], ' + '.join(names))
        self.assertEqual(displayed['cost'], work['spent'])


    def sample(self):
        p=dict(pdf(3),review_format=8)  # Preserve replay coverage for pre-matched receipts.
        a=reading()
        for q in a['findings']+a['date_observations']:
            q['refs']=['t1:1-2']
        return p,a
    def test_pending_title_order_warning_changes_no_claims_or_decisions(self):
        p,a=self.sample()
        _,r=run(p,a,a,a)
        item=dict(id=7,step='merge',doc=None,revision=3)
        data=dict(model=pricing.TERRA,effort='low',topics=r['label']['topics'],
                  field_review=dict(resolution=r,index=False,passages=[]))
        titles=[r['readings'][stage]['rows']['title'] for stage in ('initial','independent')]
        def warned():
            before=deepcopy(r)
            view=approval.evidence_view(item,data,'signature',None)
            self.assertEqual(before,r)
            self.assertEqual(view['classification'],r['label'])
            return any('different orders' in v for v in view['remaining']['optional'])
        titles[0]['value']='Agenda 13/06'
        for value in ('Agenda 13.06','Agenda 13/06 2026','Agenda','Agenda 14/06'):
            titles[1]['value']=value
            self.assertFalse(warned())
        titles[1]['value']='Agenda 06/13'
        self.assertTrue(warned())
        titles[1]['status']='ambiguous'
        self.assertFalse(warned())
        titles[1]['status']='supported'
        item['step']='rejected'
        self.assertFalse(warned())

    def test_signed_preflight_checks_each_model_and_effort(self):
        import runs
        access=[dict(name='gpt-6.2-sol',efforts=['low']),dict(name=pricing.LUNA,efforts=['low']),
                dict(name=pricing.TERRA,efforts=['low'])]
        with patch.object(runs.codex_plan,'models',return_value=access) as listing:
            with self.assertRaisesRegex(ValueError,'allowance'):
                runs.signed_readers(pricing.TERRA, False)
            listing.assert_not_called()
            with self.assertRaisesRegex(ValueError,'gpt-6-luna at medium'):
                runs.signed_readers(pricing.TERRA,True)
            access[1]['efforts'].append('medium')
            self.assertEqual(runs.signed_readers(pricing.TERRA,True),'codex:gpt-6.2-sol')
            access.pop()
            with self.assertRaisesRegex(ValueError,'gpt-6.1-terra'):
                runs.signed_readers(pricing.LUNA,True)

    def test_repeated_dateline_only_supports_a_filing_year(self):
        p,a=self.sample()
        p['review_format']=source.CATALOGUE_FORMAT
        a['findings']=[dict(r, status='absent',value='',printed='') if r['field']=='date' else r
                       for r in a['findings']]
        obs=dict(a['date_observations'][0],function='document_dateline')
        a['date_observations']=[obs]
        b=dict(a,date_observations=[dict(obs,refs=['t2:1-2'])])
        def resolve(packet, second):
            return run(packet,a,second,submit(*(q for q in a['findings'] if q['field']!='date')))[1]
        r=resolve(p,b)
        self.assertEqual(r['context_year'],2025)
        self.assertEqual(r['classification'],'context_only')
        self.assertFalse(r['date_gate_passed'])
        self.assertFalse(r['label']['dates'])
        self.assertFalse(agent.review.source_review_allowed(r))
        self.assertEqual(approval.eligible(p,r),[])
        self.assertNotIn('context_year',resolve(dict(p,review_format=8),b))
        for change in (dict(weekday='Friday'),dict(function='deadline'),dict(normalized='2025-06-11'),
                       dict(printed='12/6/25'),dict(printed='12/6/2025'),dict(century=True)):
            bad=dict(b,date_observations=[dict(b['date_observations'][0],**change)])
            self.assertNotIn('context_year',resolve(p,bad),change)
        wrong=deepcopy(r)
        for stage in ('initial','independent'):
            wrong['readings'][stage]['rows']['date']['observations'][0]['normalized']='2025-06-11'
        self.assertIsNone(agent.review.context_year(wrong,matched=True))
        wrong=deepcopy(r)
        wrong['readings']['independent']['rows']['date']['observations'][0]['refs']=['p2.image']
        self.assertIsNone(agent.review.context_year(wrong,matched=True))

    def test_matched_readers_change_funding_only(self):
        p,a=self.sample()
        for first in (pricing.LUNA,pricing.TERRA):
            p.update(review_format=source.CATALOGUE_FORMAT,catalogue_model=first)
            for group in [(),(a,),(a,a)]:
                step,_=run(p,*group)
                body=agent.for_transport(p,step[2],'standard')
                self.assertEqual(body,agent.for_transport(p,step[2],'8h'))
                self.assertEqual(body,agent.for_transport(p,step[2],'codex'))
                self.assertIn('separate explicit Gregorian year',body['instructions'])
                self.assertEqual([body['model'],body['reasoning']['effort']],workflow.review_models(p)[step[1]])
                self.assertEqual('topic_findings' in body['text']['format']['schema']['properties'],step[1]=='independent')

    def test_text_inputs_and_audit(self):
        p,a=self.sample()
        for group in [(),(a,),(a,a)]:
            step,_=run(p,*group)
            self.assertEqual(set(payload(step)['delivered']), {'t1:1-2','t2:1-2','t3:1-2'})
            for mode in ['standard','codex','8h']:
                b=agent.for_transport(p,step[2],mode)
                self.assertEqual(len(b['input'][0]['content']),1)
                self.assertEqual(b['input'][0]['content'][0]['type'],'input_text')
                self.assertEqual('specificity check' in b['instructions'],mode=='codex' and step[1]=='adjudicate')
                self.assertIn('results.text',b['instructions'])
                expected = 'low' if mode=='codex' or step[1]=='adjudicate' else 'medium'
                self.assertEqual(b['reasoning']['effort'],expected)
        _,r=run(p,a,a,a)
        self.assertEqual(r['classification'],'verified')
        self.assertEqual(approval.eligible(p,r),[])
        self.assertTrue(r['catalogue_review']['text_first'])
        self.assertEqual(r['catalogue_review']['image_pages'],{'initial':0,'independent':0})
        self.assertEqual(r['gates']['searchable_text']['state'],'original_only')
    def test_no_unseen_evidence(self):
        p,a=self.sample()
        s=source.Source(p)
        for k in ['p1.image','t2:1-1','t1:1-2']:
            with self.assertRaises(ValueError):
                s.evidence([k],{'t1:1-1'})
        self.assertEqual(s.evidence(['t1:1-1'],{'t1:1-2'})['t1:1-1']['page'],1)
        self.assertFalse(source.Source(dict(p,review_format=7)).text_first)
        with self.assertRaises(ValueError):source.Source(dict(p,review_format=7)).evidence(['t1:1-1'],{'t1:1-1'})
        a['searchable']=[dict(ref='t1:1-2',exact=True,standalone=True,reason='test')]
        r=agent.review.reading(s,a,['t1:1-2','t2:1-2','t3:1-2'])
        self.assertIn('selection_error',r['searchable'][0])
    def test_targeted(self):
        p,a=self.sample()
        step,_=run(p,submit(inspect=['p2.image'],notes=['date split']))
        self.assertEqual([x['text'] for x in step[2]['input'][0]['content'][1::2]],['p2.image'])
        self.assertNotIn('p3.image',payload(step)['delivered'])
        self.assertEqual(len(payload(step)['results']['text']),3)
        next_step,_=run(p,submit(inspect=['p2.image'],notes=['date split']),a)
        self.assertNotIn('date split',str(next_step))
        self.assertEqual(len(next_step[2]['input'][0]['content']),1)
    def test_a_page_requires_a_request_and_a_reason(self):
        p,a=self.sample()
        for request in (submit(inspect=['p2.image']), submit(inspect=['p2.region3'], notes=[' ']),
                        submit(inspect=['coverage.next'], notes=['more'])):
            step,_=run(p,agent.decode(json.dumps(request),p['agent_policy']))
            self.assertTrue(payload(step)['results']['errors'])
            self.assertEqual(len(step[2]['input'][0]['content']),1)
            self.assertTrue(all(k.startswith('t') for k in payload(step)['delivered']))
        # A plausible location in a rejected finding cannot trigger an image upload.
        next(q for q in a['findings'] if q['field']=='title')['refs']=['p3.image']
        step,_=run(p,a)
        self.assertIn('title',payload(step)['required'])
        self.assertNotIn('p3.image',payload(step)['delivered'])
        self.assertEqual(len(step[2]['input'][0]['content']),1)
        step,_=run(p,a,submit(inspect=['p3.image'],notes=['broken heading']))
        self.assertIn('p3.image',payload(step)['delivered'])
        self.assertEqual(len(step[2]['input'][0]['content']),3)

    def test_correction_can_reopen_only_an_image_already_requested_by_this_reader(self):
        p,a=self.sample()
        p['review_format']=source.CATALOGUE_FORMAT
        p['excerpts']['1']='Meeting 5 202 /6 /12\nProceedings'
        request=submit(inspect=['p1.image'],notes=['The year is split in the heading.'])
        date=next(v for v in a['findings'] if v['field']=='date')
        date.update(printed='2025-06-12',refs=['p1.image','t1:1-2'])
        a['date_observations'][0]['refs']=date['refs']
        for version,expected in ((8,False),(source.CATALOGUE_FORMAT,True)):
            step,_=run(dict(p,review_format=version),request,a)
            self.assertIn('date',payload(step)['required'])
            self.assertEqual(len(step[2]['input'][0]['content']),3 if expected else 1)
        # A different page mentioned in a rejected claim was never requested.
        other=deepcopy(a)
        next(v for v in other['findings'] if v['field']=='date')['refs'].append('p2.image')
        step,_=run(p,request,other)
        self.assertNotIn('p2.image',payload(step)['delivered'])
        photo=dict(date,refs=['p1.image'])
        observation=dict(a['date_observations'][0],refs=photo['refs'])
        step,_=run(p,request,a,submit(photo,dates=[observation]))
        self.assertEqual(step[1],'independent')
        self.assertNotIn('p1.image',payload(step)['delivered'])

    def test_meeting_century_requires_cited_contemporary_year_weekday_and_two_readers(self):
        p,a=self.sample()
        p['review_format']=9
        p['excerpts']['1']='Meeting Thursday 12.6.25\nProceedings'
        p['excerpts']['2']='Current appropriations 2025\nMotion'
        date=next(r for r in a['findings'] if r['field']=='date')
        date.update(printed='12.6.25')
        heading=a['date_observations'][0]
        heading.update(printed='12.6.25',weekday='Thursday')
        anchor=dict(heading,function='administrative',refs=['t2:1-2'],printed='2025',normalized='2025',
                    weekday='none',century=True,reason='Current budget')
        a['date_observations'].append(anchor)
        _,r=run(p,a,a,a)
        self.assertTrue(r['date_gate_passed'])
        self.assertEqual(r['label']['dates'],{'meeting':'2025-06-12'})
        self.assertEqual(approval.eligible(p,r),[])
        absent=deepcopy(a)
        next(v for v in absent['findings'] if v['field']=='date').update(value='',printed='',status='absent')
        absent['date_observations']=[]
        _,held=run(p,a,absent,a)
        self.assertFalse(held['date_gate_passed'])
        self.assertNotIn('date',held['claims'])
        def accepted(packet,obs,year):
            answer=dict(a,date_observations=[obs,year])
            result=agent.review.reading(source.Source(packet),answer,['t1:1-2','t2:1-2','t3:1-2'])
            return result['rows'].get('date',{}).get('status')=='supported'
        self.assertTrue(accepted(p,heading,anchor))
        same=deepcopy(p)
        same['excerpts']['1']='Meeting Thursday 12.6.25\nCurrent business 2025'
        # Narrowing a citation inside the original interval does not make it separate.
        self.assertFalse(accepted(same,heading,dict(anchor,refs=['t1:2-2'])))
        self.assertFalse(accepted(dict(p,review_format=8),heading,anchor))
        for diff in [dict(weekday='none'),dict(weekday='Friday'),dict(printed='7.6.25'),
                     dict(printed='12.6.24'),dict(printed='25')]:
            self.assertFalse(accepted(p,dict(heading,**diff),anchor))
        for diff in [dict(function='deadline'),dict(function='referenced_event'),dict(century=False),
                     dict(printed='2024'),dict(normalized='2024'),dict(reason=''),dict(refs=['t1:1-2']),
                     dict(refs=['t3:2-2']),dict(refs=['p2.image']),dict(refs=['publisher'])]:
            self.assertFalse(accepted(p,heading,dict(anchor,**diff)))

    def test_dateline(self):
        p,a=self.sample()
        d=reading(day='')
        for q in d['findings']:q['refs']=['t1:1-2']
        d['date_observations']=[dict(a['date_observations'][0],function='document_dateline')]
        _,r=run(p,d,d,submit(*(q for q in d['findings'] if q['field']!='date')))
        self.assertEqual(r['context_year'],2025)
        self.assertEqual(approval.eligible(p,r),[])
        self.assertFalse(r['label']['dates'])
        d['date_observations'][0]['printed']='2025-09-10'
        invalid=agent.review.reading(source.Source(p),d,['t1:1-2'])
        self.assertNotIn('date',invalid['rows'])
        self.assertEqual([q['key'] for q in invalid['rejected']],['date'])
        retry,_=run(p,d)
        self.assertEqual(payload(retry)['required'],['date'])
        only_date=submit(next(q for q in d['findings'] if q['field']=='date'),
                         dates=[dict(a['date_observations'][0], function='document_dateline')])
        independent,_=run(p,d,only_date)
        self.assertEqual(independent[1],'independent')
        self.assertFalse(payload(independent)['correction'])

    def test_wire_separates_registry_values_and_register_references(self):
        p,a=self.sample()
        p['register_date']=dict(cells=['12.06.2025'],document=p['bound']['sha'])
        step,_=run(p)
        form=agent.for_transport(p,step[2],'standard')['text']['format']['schema']['properties']
        choices=form['findings']['items']['anyOf']
        for name,values in dict(use=['clear','restricted','description_only'],
                               decision=['retain','exclude','retain_context'],
                               relationship=['municipal','external_context']).items():
            supported=[q['properties']['value']['enum'] for q in choices if
                       name in q['properties']['field']['enum'] and
                       'supported' in q['properties']['status']['enum']]
            self.assertEqual(len(supported),1)
            self.assertCountEqual(supported[0],values)
        original,dateline,register=form['date_observations']['items']['anyOf']
        self.assertEqual(dateline['properties']['function']['enum'],['document_dateline'])
        self.assertNotIn('document_dateline',original['properties']['function']['enum'])
        import re
        pattern=dateline['properties']['normalized']['pattern']
        self.assertIsNone(re.fullmatch(pattern,'2026'))
        self.assertTrue(re.fullmatch(pattern,'2026-02-21'))
        self.assertTrue(re.fullmatch(pattern,''))
        for branch,expected in [(original,payload(step)['delivered']),(register,['register_date'])]:
            self.assertEqual(branch['properties']['refs']['items']['enum'],expected)
        self.assertNotIn('register',original['properties']['function']['enum'])
        self.assertEqual(register['properties']['function']['enum'],['register'])
    def test_api_inventory_cannot_create_or_duplicate_topic_claims(self):
        p,a=self.sample()
        step,_=run(p,a)
        api=agent.for_transport(p,step[2],'standard')
        signed=agent.for_transport(p,step[2],'codex')
        self.assertNotIn('topic_findings',signed['text']['format']['schema']['properties'])
        self.assertNotIn('topic_findings',signed['instructions'])
        self.assertIn('topic_findings',api['instructions'])
        wire=api['text']['format']['schema']
        follow,_=run(p,a,submit(inspect=['p2.image'],notes=['Unclear footnote']))
        wire2=agent.for_transport(p,follow[2],'standard')
        self.assertIn('topic_findings',wire2['instructions'])
        self.assertEqual(wire['properties']['topic_findings'],
                         wire2['text']['format']['schema']['properties']['topic_findings'])
        self.assertNotIn('topic_findings',agent.for_transport(p,follow[2],'codex')['instructions'])
        fields=wire['properties']['topic_findings']['properties']
        self.assertEqual(set(fields),set(agent.C.VOCAB))
        self.assertTrue(all(v['maxItems']==1 for v in fields.values()))
        inventory={k:[] for k in fields}
        plain=submit(*(q for q in a['findings'] if q['field']!='topic'),
                     dates=a['date_observations'],notes=['education is a note only'])
        def parse(obj):
            return agent.decode(json.dumps(obj),wire=wire)
        raw=dict(plain,topic_findings=inventory)
        self.assertEqual(parse(raw),plain)
        self.assertIn('invalid',parse(plain))
        self.assertIn('invalid',parse(dict(raw,topic_findings={})))
        inventory['health'].append(dict(status='supported',refs=['t1:1-2'],
                                        essential=False,reason='Individual care visits'))
        decoded=parse(raw)
        self.assertEqual([r['value'] for r in decoded['findings'] if r['field']=='topic'],['health'])
        check,_=run(p,a,decoded)
        self.assertIn('topic/health',payload(check)['required'])
        self.assertNotIn('topic/education',payload(check)['required'])
        self.assertIn('invalid',parse(dict(raw,findings=[row('topic','employment')])))
        inventory['health']*=2
        self.assertIn('invalid',parse(raw))

    def test_ocr(self):
        p,a=self.sample()
        p['coverage']['ocr']=[1,2,3]
        self.assertTrue(source.current(p))
        step,_=run(p)
        self.assertEqual(payload(step)['source']['ocr_pages'],[1,2,3])
        for provider in ('standard','codex'):
            self.assertIn('attributed report',agent.for_transport(p,step[2],provider)['instructions'])
        self.assertEqual(len(step[2]['input'][0]['content']),1)

    def test_standalone_codex_uses_text_without_an_api_budget(self):
        import scope
        self.check_standalone(scope.AGENT_CODEX_MODEL,workflow.models())

    def test_standalone_codex_uses_matched_readers_without_an_api_budget(self):
        self.check_standalone(pricing.TERRA,workflow.catalogue_models(text_first=True,first=pricing.TERRA))

    def check_standalone(self, first, expected):
        from . import test_agent_codex as signed
        from . import store
        signed.SignedAgent.setUp(self)
        args = signed.start()
        args['spec'].update(topics=['Scholarship'], broad=True, catalogueModel='unavailable')
        with self.assertRaisesRegex(ValueError, 'catalogue'):
            self.manager.command(self.db, args)
        args['spec']['catalogueModel'] = first
        self.manager.command(self.db, args)
        for _ in range(15):
            self.manager.tick(self.control)
            work = self.control.execute('select * from field_work').fetchone()
            if work:
                break
        self.assertIsNotNone(work)
        self.assertEqual(work['status'], 'staged', work['message'])
        self.assertEqual(work['spent'] + work['held'], 0)
        self.assertGreater(self.client.calls, 0)
        with closing(approval.open_managed(work['item'])) as w:
            p = store.packet(w, work['item'])
            self.assertTrue(source.current(p))
            self.assertTrue(source.Source(p).text_first)
            self.assertEqual(workflow.mode(w), 'codex')
            self.assertEqual(p['catalogue_model'], first)
            self.assertEqual(workflow.review_models(p), expected)
            self.assertEqual(len(run(p)[0][2]['input'][0]['content']), 1)
            approval.worker_result.completed(w, work['item'])

    def test_spacing_is_not_a_new_date(self):
        compact = agent.review.date_spacing
        self.assertEqual(compact('03 דצמבר2026'), compact('03 דצמבר 2026'))
        self.assertEqual(compact('03.\n12. 2026'), compact('03.12.2026'))
        self.assertNotEqual(compact('1 2.1.2024'), compact('12.1.2024'))

    def test_unbroken_text_and_partial_coverage(self):
        p,a = self.sample()
        p['excerpts'] = {str(n):'a'*source.MAX_CHARS for n in range(1,4)}
        step,_ = run(p)
        text = payload(step)['results']['text']
        self.assertEqual(len(text), 3)
        self.assertLessEqual(sum(map(len,text.values())), source.MAX_CHARS)
        self.assertNotIn('p1.image', payload(step)['delivered'])

    def test_adjudication_schema_excludes_unassigned_date(self):
        p,a = self.sample()
        p['require_year'] = False
        a['date_observations'] = []
        d = next(row for row in a['findings'] if row['field']=='date')
        d.update(status='absent', value='', printed='', reason='Undated')
        step,_ = run(p,a,a)
        self.assertNotIn('date', payload(step)['required'])
        for mode in ('standard','codex','8h'):
            wire = agent.for_transport(p,step[2],mode)
            schema = wire['text']['format']['schema']['properties']['findings']['items']
            fields = {k for row in schema.get('anyOf',[schema]) for k in row['properties']['field']['enum']}
            self.assertEqual(fields,{k.split('/')[0] for k in payload(step)['required']})

    def test_native_text_survives_a_supplementary_ocr_reading(self):
        p,_ = self.sample()
        p['excerpts']['1'] = 'Header 2025'
        p['excerpts']['2'] = ''
        p['scan'] = dict(mode='local', pages=[1,2,3])
        native = p['excerpts']['3']
        doc = dict(extension='.pdf', sha256=p['bound']['sha'], ocr=[1,2],
                   sections={'1':'scanned body', '2':'other page', '3':native})
        from pathlib import Path
        with (patch.object(source.L,'original',return_value=Path('private.pdf')),
              patch.object(source.process,'extract_candidate',return_value=(Path('a'*64+'.json'),doc)) as read):
            source.local_pdf_text({},p)
            read.assert_called_once_with({},Path('private.pdf'),[1,2])
        self.assertEqual(p['excerpts'], {'1':'Header 2025\nscanned body','2':'other page','3':native})
        self.assertEqual(p['coverage']['ocr'], [1,2])
        self.assertEqual(p['local_ocr_sha'], 'a'*64)
        self.assertFalse(source.text_pdf(dict(p,excerpts={'1':' \n\u200e...'})))

    def test_controller_charges_both_models_and_rejects_changed_price_or_receipt(self):
        self.check_controller(pricing.LUNA)

    def test_terra_first_uses_its_own_prices_and_effort(self):
        self.check_controller(pricing.TERRA)

    def check_controller(self, first):
        from . import test_agent_codex as signed
        from . import collection_run as desk, store
        signed.SignedAgent.setUp(self)
        args = signed.SignedAgent.hybrid(self, 500)
        args['spec'].update(catalogueModel=first, topics=['Scholarship'], broad=True,
                            codexFallback=False)
        self.manager.command(self.db, args)
        with (patch.object(desk.Provider, 'count', return_value=1000),
              patch.object(desk.Provider, 'create_response', side_effect=self.client.script.reply)):
            for _ in range(15):
                self.manager.tick(self.control)
                work = self.control.execute('select * from field_work').fetchone()
                if work:
                    break
        self.assertIsNotNone(work)
        self.assertEqual(work['status'], 'staged', work['message'])
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(work['held'], 0)
        self.check_displayed_models(work, [first, pricing.LUNA if first==pricing.TERRA else pricing.TERRA])
        with closing(signed.L.connect(approval.managed_path(work['item']))) as w:
            models = [r[0] for r in w.execute('select model from requests order by section')]
            self.assertEqual(models, [first, pricing.LUNA, pricing.TERRA])
            self.assertEqual(work['spent'], sum(pricing.cost(m,1000,300,100,mode='standard') for m in models))
            self.assertEqual(workflow.spent(w), work['spent'])
            self.assertEqual(store.setting(w,'prices'), workflow.prices(w))
            approval.worker_result.completed(w, work['item'])
            raw = w.execute("select response from requests where stage='initial'").fetchone()[0]
            changed = json.loads(raw)
            reasoning = changed['response']['body']['reasoning']
            self.assertEqual(reasoning['effort'], 'low' if first==pricing.TERRA else 'medium')
            reasoning['effort'] = 'medium' if first==pricing.TERRA else 'low'
            with w:
                w.execute("update requests set response=? where stage='initial'",(json.dumps(changed),))
            with self.assertRaises(ValueError):
                approval.worker_result.completed(w, work['item'])
            with w:
                w.execute("update requests set response=? where stage='initial'",(raw,))
            approval.worker_result.completed(w, work['item'])
            with w:
                store.setting(w,'prices',pricing.tariff('standard'))
            with self.assertRaises(ValueError):
                workflow.authorize(w, 5*pricing.DOLLAR)
            with w:
                store.setting(w,'prices',workflow.prices(w))
                w.execute("update requests set model=? where stage='adjudicate'",(pricing.LUNA,))
            with self.assertRaises(ValueError):
                approval.worker_result.completed(w, work['item'])

    def test_final_original_check_required_even_when_both_readers_agree(self):
        p = pdf(189)
        a = reading()
        a['notes'] = ['reader notes must stay private']
        independent, _ = run(p, a)
        self.assertEqual(agent.for_transport(p, independent[2], 'standard')['model'], pricing.LUNA)
        step, _ = run(p, a, reading())
        self.assertEqual(step[1], 'adjudicate')
        data = payload(step)
        self.assertIn('p95.image', data['delivered'])
        self.assertIn('date', data['required'])
        self.assertIn('role', data['required'])
        self.assertIn('use', data['required'])
        self.assertIn('topic/employment', data['required'])
        self.assertEqual(len(data['disputes']['role']), 1)
        self.assertNotIn('reader notes', str(step))
        self.assertNotIn('Printed fixture heading', str(data))
        for mode in ('standard', '8h'):
            self.assertEqual(agent.for_transport(p, step[2], mode)['model'], pricing.TERRA)
        self.assertEqual(agent.for_transport(p, step[2], 'codex')['model'], 'gpt-6.2-sol')
        _, result = run(p, a, reading(), reading())
        self.assertEqual(approval.eligible(p, result), [])
        self.assertIn('adjudicate', result['claims']['role']['verified_by'])
        bad = deepcopy(result)
        bad['claims']['role']['verified_by'].remove('adjudicate')
        with self.assertRaisesRegex(ValueError, 'final catalogue check'):
            approval.eligible(p, bad)
        refusal = reading()
        refusal['findings'][0] = row('decision', '', status='ambiguous', reason='Unclear identity')
        _, stopped = run(p, a, reading(), refusal)
        self.assertEqual(stopped['state'], 'held')

    def test_api_first_rebinds_only_the_unsent_turn_to_sol(self):
        with patch.object(source,'CATALOGUE_FORMAT',8):
            self.check_handoff(pricing.LUNA)

    def test_terra_first_rebinds_only_the_unsent_turn_to_sol(self):
        with patch.object(source,'CATALOGUE_FORMAT',8):
            self.check_handoff(pricing.TERRA)

    def test_matched_handoff_keeps_the_planned_readers(self):
        self.check_handoff(pricing.TERRA)

    def test_automatic_archive_after_matched_handoff(self):
        self.check_handoff(pricing.TERRA, automatic=True)

    def check_handoff(self, first, automatic=False):
        from . import test_agent_codex as signed
        from . import collection_run as desk, store
        signed.SignedAgent.setUp(self)
        args = signed.SignedAgent.hybrid(self, 500)
        args['spec'].update(catalogueModel=first, topics=['Scholarship'], broad=True)
        if automatic:
            args.update(authorizeArchive='eligible')
            args['spec']['archiveMode']='eligible'
        for model in (None, 'unknown'):
            with self.assertRaisesRegex(ValueError, 'catalogue'):
                self.manager.command(self.db, dict(args, spec=dict(args['spec'], catalogueModel=model)))
        self.manager.command(self.db, args)
        with (patch.object(desk.Provider, 'count', side_effect=[1000, desk.NoFunds('No credit')]),
              patch.object(desk.Provider, 'create_response', side_effect=self.client.script.reply) as send):
            for _ in range(15):
                self.manager.tick(self.control)
                work = self.control.execute('select * from field_work').fetchone()
                if work:
                    break
        self.assertIsNotNone(work)
        self.assertEqual(work['status'], 'staged', work['message'])
        self.assertEqual(send.call_count, 1)
        self.assertGreater(self.client.calls, 0)
        self.assertEqual(work['spent'], pricing.cost(first,1000,300,100,mode='standard'))
        self.assertEqual(work['held'], 0)
        if automatic:
            item=signed.L.get(self.db,'items',work['item'])
            self.assertEqual(item['stage'],'stored',work['message'])
            self.assertTrue(item['doc'])
            grant=json.loads(item['receipt'])['approval']
            self.assertEqual((grant['method'],grant['policy']),('automatic','eligible'))
        matched=source.CATALOGUE_FORMAT>=9
        self.check_displayed_models(work, [first, 'codex:'+pricing.LUNA, 'codex:'+pricing.TERRA] if matched
                                    else [first, 'codex:gpt-6.2-sol'])
        with closing(approval.open_managed(work['item'])) as w:
            self.assertEqual(store.setting(w,'codex_from'), 2)
            models = [r[0] for r in w.execute('select model from requests order by section')]
            if matched:
                expected=workflow.review_models(store.packet(w,work['item']))
                self.assertEqual(models,[expected[r[0]][0] for r in w.execute('select stage from requests order by section')])
            else:
                self.assertEqual(models, [first]+['gpt-6.2-sol']*self.client.calls)
            self.assertEqual(workflow.spent(w), work['spent'])
            *_, sources, _ = approval.worker_result.completed(w, work['item'])
            self.assertEqual({v['mode'] for v in sources.values()}, {'standard','codex'})

    def test_lost_final_response_keeps_reservation_and_never_spends_again(self):
        from . import test_agent_codex as signed
        from . import collection_run as desk
        signed.SignedAgent.setUp(self)
        args = signed.SignedAgent.hybrid(self, 500)
        args['spec'].update(catalogueModel=pricing.LUNA, topics=['Scholarship'], broad=True)
        self.manager.command(self.db, args)
        models = []

        def reply(job, rid, body, mode):
            models.append(body['model'])
            if body['model'] == pricing.TERRA:
                raise TimeoutError('Unconfirmed final review')
            return self.client.script.reply(job, rid, body, mode)

        with (patch.object(desk.Provider, 'count', return_value=1000),
              patch.object(desk.Provider, 'create_response', side_effect=reply)):
            for _ in range(15):
                self.manager.tick(self.control)
                work = self.control.execute('select * from field_work').fetchone()
                if work:
                    break
        self.assertEqual(work['status'], 'uncertain', work['message'])
        self.assertEqual(models, [pricing.LUNA, pricing.LUNA, pricing.TERRA])
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(work['spent'], 2 * pricing.cost(pricing.LUNA,1000,300,100,mode='standard'))
        self.assertEqual(work['held'], pricing.reserve(pricing.TERRA,1000,8192,'standard',short_write=True))
        with closing(signed.L.connect(approval.managed_path(work['item']))) as worker:
            with self.assertRaises(desk.SharedFailure):
                desk.continue_signed(worker, self.control, work['item'], 'No credit')

    def test_api_model_and_costs_follow_the_sealed_source(self):
        p = pdf(3)
        self.assertFalse(source.current(dict(pdf(4), catalogue_model=pricing.TERRA)))
        self.assertTrue(source.current(pdf(400)))
        self.assertTrue(source.current(p))
        self.assertFalse(source.current(dict(p, review_format=2)))
        self.assertFalse(source.current(dict(p, catalogue_model='unpriced')))
        self.assertEqual(workflow.review_models(p), workflow.models(pricing.LUNA,adjudicate_model=pricing.TERRA))
        step, _ = run(p)
        body = step[2]
        signed = agent.for_transport(p, body, 'codex')
        self.assertEqual(signed['model'], 'gpt-6.2-sol')
        for mode in ('standard','8h'):
            api = agent.for_transport(p, body, mode)
            self.assertEqual(api['model'], pricing.LUNA)
            self.assertEqual(api['reasoning'], signed['reasoning'])
            self.assertEqual(api['instructions'], signed['instructions'])
            self.assertEqual(pricing.cost(pricing.TERRA,1000,600,100,500,mode=mode)*2,
                             pricing.cost('gpt-6.2-sol',1000,600,100,500,mode=mode))
            self.assertEqual(pricing.cost(pricing.LUNA,1000,600,100,500,mode=mode),
                             403500 if mode=='standard' else 242100)
            self.assertLessEqual(sum('prompt_cache_breakpoint' in v for v in
                                     api['input'][0]['content']), 4)
        self.assertEqual(pricing.reserve(pricing.TERRA,5000,1000,'standard',short_write=True),11250000)
        self.assertNotIn(pricing.TERRA, pricing.tariff('standard')['rates'])
        self.assertEqual(workflow.review_models(packet()), workflow.models())

    def test_previews_do_not_grant_unseen_lines_or_private_data(self):
        p = pdf()
        p['excerpts']['1'] += 'x' * 5000
        step, _ = run(p)
        data = payload(step)
        self.assertEqual(data['delivered'], ['p1.image','p18.image','p2.image','p35.image'])
        self.assertFalse(data['results']['text'])
        with self.assertRaises(ValueError):
            source.Source(p).evidence(['p1.image','t1:1-1'], data['delivered'])
        step, _ = run(p, submit(inspect=['t1:1-1','p1.region3'], notes=['my private note']))
        self.assertIn('t1:1-1',payload(step)['delivered'])
        self.assertIn('p1.region3',payload(step)['delivered'])
        self.assertFalse(any('prompt_cache_breakpoint' in part for part in
                             agent.for_transport(p,step[2],'standard')['input'][0]['content']
                             if 'my private note' in part.get('text','')))

    def test_terra_first_is_explicit_and_limited_to_the_api(self):
        p, reading = self.sample()
        p['catalogue_model'] = pricing.TERRA
        self.assertTrue(source.current(p))
        self.assertFalse(source.current(dict(p,review_format=7)))
        for turns,model,effort in [((),pricing.TERRA,'low'),((reading,),pricing.LUNA,'medium'),
                                   ((reading,reading),pricing.TERRA,'low')]:
            step,_ = run(p,*turns)
            for mode in ('standard','8h','codex'):
                body = agent.for_transport(p,step[2],mode)
                expected = ('gpt-6.2-sol','low') if mode=='codex' else (model,effort)
                self.assertEqual((body['model'],body['reasoning']['effort']),expected)

    def test_route_by_text_availability_before_sealing(self):
        p = pdf()
        self.assertTrue(source.searchable(p))
        self.assertTrue(source.searchable(packet('עברית ' * 24)))
        self.assertFalse(source.searchable(packet('   ' * 800, '42', 'text ' * 200)))
        self.assertFalse(source.searchable(dict(p, format='.txt')))
        self.assertFalse(source.searchable(dict(p, bound=dict(p['bound'], archive='already'))))
        self.assertFalse(source.searchable(dict(p, scan=dict(mode='full', pages=[2]))))
        self.assertFalse(source.searchable(dict(p, coverage=dict(p['coverage'], ocr=[1]))))
        self.assertFalse(source.current(dict(p, format='.txt')))
        with patch.object(source, 'build', return_value=packet(*p['excerpts'].values())):
            original = dict(p, review_format=2)
            original.pop('catalogue_model')
            self.assertEqual(source.rebuild({}, original)['review_format'], 2)
            for version in (3,4,5,6,7):
                self.assertEqual(source.rebuild({}, dict(p, review_format=version))['review_format'], version)

    def test_opening_body_view_uses_text_density_without_inferring_a_role(self):
        p = pdf(19)
        p['excerpts']['10'] = '123456 ' * 800
        p['excerpts']['6'] = 'מילים ' * 80
        step, _ = run(p)
        self.assertEqual(source.Source(p).catalogue_pages(), [1, 2, 6, 19])
        self.assertIn('p6.image', payload(step)['delivered'])
        self.assertNotIn('p10.image', payload(step)['delivered'])
        self.assertEqual(payload(step)['role'], 'initial')
        self.assertIsNone(payload(step)['draft'])
        for n in range(1,5):
            self.assertEqual(source.Source(pdf(n)).catalogue_pages(), list(range(1,n+1)))

    def test_old_receipts_keep_page_coverage_and_screen(self):
        p = dict(pdf(), review_format=2)
        p.pop('catalogue_model')
        self.assertTrue(source.current(p))
        self.assertFalse(source.current(dict(p, review_format=3)))
        self.assertTrue(agent.screen(source.Source(p)))
        self.assertFalse(agent.screen(source.Source(pdf())))
        s = source.Source(p)
        self.assertEqual(s.required(['p1.image']), s.missing(['p1.image']))
        self.assertTrue(s.required(['p1.image']))

    def test_year_filter_stops_only_when_final_review_cannot_supply_a_year(self):
        p = pdf(480)
        a = reading(day='')
        for status in ('absent', 'ambiguous'):
            a['findings'][-2]['status'] = status
            step, result = run(p, a, a)
            self.assertIsNone(step)
            self.assertEqual(result['state'], 'skipped')
            self.assertTrue(result['scope']['unverified_year'])
            self.assertFalse(result['merge_authorized'])
        for other in (reading(day='', title='Translated title', issuer='Translated council'),
                      reading(day='', role='agenda')):
            step, result = run(p, a, other)
            self.assertIsNone(step)
            self.assertEqual(result['scope'], {'date':'', 'unverified_year':True})
            self.assertFalse(result['merge_authorized'])
        for other in (reading(), reading(day='', use='description_only')):
            self.assertEqual(run(p, a, other)[0][1], 'adjudicate')
        for change in (dict(require_year=False), dict(review_format=4), dict(review_format=3),
                       dict(meeting_index=[{'parent':'parent'}]), dict(scan=dict(mode='local',pages=[3]))):
            self.assertEqual(run(dict(p, **change), a, a)[0][1], 'adjudicate')
        dated = deepcopy(a)
        dated['date_observations'] = [dict(reading()['date_observations'][0],function='document_dateline')]
        self.assertEqual(run(p, dated, dated)[0][1], 'adjudicate')
        _, result = run(p, dated, dated, reading(day=''))
        self.assertEqual(result['context_year'], 2025)
        _, result = run(p, a, reading(day='', use='restricted'))
        self.assertEqual(result['state'], 'held')

    def run_scholarship(self, *, first=pricing.LUNA, strict=False, disagreement=False, historical=False, swapped=False):
        from . import test_agent_codex as signed
        from . import collection_run as desk
        signed.SignedAgent.setUp(self)
        args = signed.SignedAgent.hybrid(self, 500)
        args.update(authorizeArchive='eligible')
        args['spec'].update(catalogueModel=first, topics=['Scholarship'], broad=True,
                            requireYear=strict, archiveMode='eligible')
        self.manager.command(self.db, args)
        def reply(job, rid, body, mode):
            response, request = self.client.script.reply(job, rid, body, mode)
            if historical:
                text = response['output'][0]['content'][0]
                answer = json.loads(text['text'])
                date = row('date', 'reporting:2018', printed='2018')
                answer['findings'] = [v for v in answer['findings'] if v['field']!='date'] + [date]
                for v in answer['findings']:
                    if v['field']=='role':
                        v['value']='statistics'
                    if v['field']=='issuer':
                        v.update(value='',status='absent')
                answer['date_observations'] = [dict(function='reporting', printed='2018', normalized='2018',
                    refs=['p1.image'], reason='Printed period', century=False, weekday='none')]
                text['text'] = signed.L.encode(answer)
            if swapped:
                text = response['output'][0]['content'][0]
                answer = json.loads(text['text'])
                for v in answer['findings']:
                    if v['field']=='title':
                        v['value']='Application '+('06/13' if len(self.client.script.sent)==2 else '13/06')
                text['text'] = signed.L.encode(answer)
            if disagreement and len(self.client.script.sent)==2:
                text = response['output'][0]['content'][0]
                answer = json.loads(text['text'])
                next(v for v in answer['findings'] if v['field']=='role')['value'] = 'notice'
                text['text'] = signed.L.encode(answer)
            return response, request
        with (patch.object(desk.Provider, 'count', return_value=1000),
              patch.object(desk.Provider, 'create_response', side_effect=reply)):
            for _ in range(20):
                if not self.manager.tick(self.control):
                    break
        work = self.control.execute('select * from field_work').fetchone()
        self.assertIsNotNone(work)
        self.assertFalse(work['held'])
        self.assertFalse(self.client.calls)
        return work, signed.L.get(self.db,'items',work['item'])

    def test_historical_context_is_outside_the_run_not_a_failed_classification(self):
        # Use the original image-based answers for this historical replay.
        with (patch.object(source, 'CATALOGUE_FORMAT', 7),
              patch.object(source, 'INFORMATION_DATE_VERSION', 1)):
            work, item = self.run_scholarship(strict=True, historical=True)
        self.assertEqual(work['status'], 'outside', work['message'])
        self.assertIn('Verified year outside selected scope', work['message'])
        self.assertEqual(work['calls'], 3)
        self.assertFalse(item['doc'])

    def test_verified_historical_agreement_saves_final_review(self):
        with patch.object(source, 'CATALOGUE_FORMAT', 7):
            work, item = self.run_scholarship(strict=True, historical=True)
        self.assertEqual(work['status'], 'outside', work['message'])
        self.assertIn('Verified year outside selected scope', work['message'])
        self.assertEqual(work['calls'], 2)
        self.assertEqual(work['spent'], 2*pricing.cost(pricing.LUNA,1000,300,100,mode='standard'))
        self.assertFalse(item['doc'])

    def test_no_charge_for_unusable_final_review_and_no_preview_unlock(self):
        work, item = self.run_scholarship(strict=True)
        self.assertEqual(work['status'], 'outside', work['message'])
        self.assertIn('No verified document year', work['message'])
        self.assertEqual(work['calls'], 2)
        self.assertEqual(work['spent'], 2*pricing.cost(pricing.LUNA,1000,300,100,mode='standard'))
        self.assertFalse(item['doc'])
        with self.assertRaisesRegex(ValueError, 'before use was verified'):
            approval.inspect_original(self.db, item)
        displayed = approval.queue.queue(self.db,1,status='skipped',control=self.control)
        self.assertIn('No verified year', displayed[0]['reason'])

    def test_disputed_document_types_wait_for_manual_approval(self):
        from . import agent_check as check
        work, item = self.run_scholarship(disagreement=True)
        self.assertEqual(work['status'], 'staged', work['message'])
        self.assertIn('different document types', work['message'])
        self.assertEqual(item['step'], 'merge')
        self.assertFalse(item['doc'])
        with closing(approval.open_managed(item['id'])) as worker:
            _,_,_,r=approval.worker_result.completed(worker,item['id'])
            self.assertEqual(r['catalogue_review']['role_options'], ['notice','other'])
            self.assertIn('notice and other', ' '.join(r['gates']['optional_metadata']['issues']))
            selection = check.H.selection(self.db, item['id'])
            self.assertTrue(approval.decide(self.db, selection, worker)['document'])
            self.assertTrue(approval.decide(self.db, selection, worker)['already_complete'])

    def test_swapped_title_numbers_require_original_support_for_automatic_storage(self):
        work, item = self.run_scholarship(swapped=True)
        self.assertEqual(item['step'],'merge',work['message'])
        self.assertFalse(item['doc'])
        self.assertIn('title number order',work['message'])

    def test_agreed_document_type_keeps_automatic_storage(self):
        work, item = self.run_scholarship()
        self.assertEqual(item['stage'], 'stored', work['message'])
        self.assertTrue(item['doc'])

    def test_blind_original_only_and_bounded_input(self):
        p = pdf(469)
        p['excerpts']['213'] = 'private middle evidence'
        p['coverage']['headings']['213'] = 'private middle heading'
        initial, _ = run(p)
        a = reading()
        a['notes'] = ['secret first reading']
        independent, _ = run(p, a)
        self.assertEqual(independent[1], 'independent')
        self.assertEqual(payload(initial)['results'], payload(independent)['results'])
        for step in (initial, independent):
            self.assertNotIn('private middle', str(step))
            self.assertNotIn('secret first reading', str(step))
            self.assertLess(len(str(step)), 15000)
            self.assertEqual(payload(step)['missing_coverage'], [])
            self.assertIn('p1.image', payload(step)['delivered'])
            self.assertNotIn('p213.image', payload(step)['delivered'])
        self.assertEqual(payload(initial)['role'], 'initial')
        self.assertEqual(payload(independent)['role'], 'independent')

    def test_original_evidence_required_and_no_full_coverage_claim(self):
        p = pdf(469)
        _, result = run(p, reading(), reading(), reading())
        self.assertEqual(result['validation'], 'independently_reviewed')
        self.assertEqual(result['topic_coverage'], 'partial')
        self.assertFalse(result['gates']['decision_extraction']['authorized'])
        self.assertEqual(approval.eligible(p, result), [])
        self.assertFalse(result['proof']['accepted'])
        self.assertLess(result['catalogue_review']['inspected_pages']['initial'], 469)
        bad = deepcopy(result)
        bad['readings']['independent']['seen'].remove('p1.image')
        with self.assertRaises(ValueError):
            approval.eligible(p, bad)
        with self.assertRaises(ValueError):
            approval.eligible(dict(p, review_format=2), result)

    def test_agent_can_search_and_inspect_a_distant_page(self):
        p = pdf()
        p['excerpts']['23'] = 'another event\n'
        first = submit(inspect=['find:another'])
        step, _ = run(p, first)
        self.assertEqual(payload(step)['results']['matches']['find:another'], ['t23:1-1'])
        self.assertNotIn('p23.image', payload(step)['delivered'])
        step, _ = run(p, first, submit(inspect=['p23.image']))
        self.assertIn('p23.image', payload(step)['delivered'])
        self.assertEqual(step[1], 'initial')
        a = reading()
        a['findings'][0]['refs'] = ['p23.image']
        step, _ = run(p, a)
        self.assertIn('decision', payload(step)['correction']['keys'])

    def test_follow_up_keeps_the_cover_without_evicting_requested_views(self):
        p = pdf(189)
        def views(commands):
            step, _ = run(p, submit(inspect=commands))
            return [v['text'] for v in step[2]['input'][0]['content'][1::2]]
        more = ['p3.image','p4.image','p100.image']
        self.assertEqual(views(more), ['p1.image','p2.image','p189.image'] + more)
        six = [f'p{n}.region1' for n in range(3,9)]
        self.assertEqual(views(six), six)
        self.assertEqual(views(['p1.image']), ['p1.image','p2.image','p95.image','p189.image'])
        p['scan'] = dict(mode='targeted', pages=[1,2])
        self.assertEqual(views(['ocr:2']), ['p2.image'])

    def test_final_reviewer_can_compare_a_new_page_with_the_original_heading(self):
        p = pdf(5)
        p['excerpts']['4'] += 'Substantial schedule'
        def images(requested):
            step, _ = run(p, reading(), reading(), submit(inspect=requested))
            self.assertEqual(step[1], 'adjudicate')
            return [v['text'] for v in step[2]['input'][0]['content'][1::2]]
        self.assertEqual(images(['p3.image']), ['p1.image','p2.image','p4.image','p5.image','p3.image'])
        zooms = [f'p3.region{n}' for n in range(1, 7)]
        self.assertEqual(images(zooms), zooms)
        self.assertEqual(images(['find:Substantial']), [])
        p['review_format'] = 3
        self.assertEqual(images(['p3.image']), ['p3.image'])

    def test_restriction_or_incomplete_review_blocks_admission(self):
        p = pdf()
        restriction = submit(row('use','restricted'), inspect=['hold.restricted'])
        _, result = run(p, restriction, reading())
        self.assertEqual(result['state'], 'held')
        with self.assertRaises(ValueError):
            approval.eligible(p, result)
        _, stopped = run(p, *[submit(inspect=[f'p{n}.image']) for n in range(4,8)])
        self.assertEqual(stopped['validation'], 'validation_incomplete')
        self.assertEqual(stopped['state'], 'held')
        self.assertEqual(stopped['readings']['independent']['validation'], 'validation_not_run')

    def test_full_original_still_requires_two_passage_checks(self):
        p = pdf(1)
        a = reading(search=['t1:1-1'])
        _, result = run(p, a, reading(), reading())
        self.assertEqual(approval.eligible(p, result), [])
        self.assertEqual(result['proof']['history']['t1:1-1']['status'], 'withheld')
        _, result = run(p, a, a, reading())
        self.assertEqual(len(approval.eligible(p, result)), 1)

    def test_one_off_cache_writes_do_not_change_reader_inputs(self):
        for n in (1, 6):
            old = dict(pdf(n), review_format=6)
            p = dict(old, review_format=7)
            for answers in [(), (reading(),), (reading(), reading())]:
                prior, _ = run(old, *answers)
                step, _ = run(p, *answers)
                self.assertEqual(step, prior)
                for mode in ('standard', '8h', 'codex'):
                    expected = agent.for_transport(old, prior[2], mode)
                    actual = agent.for_transport(p, step[2], mode)
                    once = step[1]=='independent' or (step[1]=='adjudicate' and n==1)
                    if mode!='codex' and once:
                        content = expected['input'][0]['content']
                        self.assertTrue(any('prompt_cache_breakpoint' in c for c in content))
                        for c in content:
                            c.pop('prompt_cache_breakpoint', None)
                    self.assertEqual(actual, expected)
                    self.assertEqual(actual['prompt_cache_options']['mode'], 'explicit')

    def test_private_topic_notes_do_not_supply_or_reveal_a_finding(self):
        p = dict(pdf(1), review_format=6)
        first, _ = run(p)
        second, _ = run(p,reading())
        count = len(payload(second)['subjects'])
        def notes(step):
            return step[2]['text']['format']['schema']['properties']['notes']
        self.assertEqual(notes(second), dict(notes(first), minItems=count, maxItems=count))
        other = reading()
        other['notes'] = ['private locator for '+key for key in payload(second)['subjects']]
        judge, _ = run(p,reading(),other)
        self.assertNotIn('private locator',str(judge))
        self.assertEqual(list(payload(judge)['subjects']),['employment'])
        self.assertEqual(notes(judge),notes(first))
        _, r = run(p,reading(),other,reading())
        self.assertEqual(r['label']['topics'],['employment'])
        self.assertEqual(r['readings']['independent']['notes'],other['notes'])
        absent = submit(row('title','Annex'),row('issuer','Council'),row('role','council_minutes'),
                        row('date','',status='absent',reason='No date on the complete page'),
                        inspect=['scope.undated'])
        scope, _ = run(p,absent)
        self.assertEqual(scope[1],'independent')
        self.assertEqual(notes(scope),notes(first))
        self.assertFalse(run(p,absent,absent)[1]['merge_authorized'])

    def test_catalogue_topic_ids_bounded_to_assigned_questions(self):
        p = dict(pdf(2), review_format=6)
        for turns in [(), (reading(),), (reading(),reading())]:
            step, _ = run(p, *turns)
            data = payload(step)
            output = step[2]['text']['format']['schema']
            fact, date, kind, subject = output['properties']['findings']['items']['anyOf']
            self.assertFalse({'topic','date','role'}.intersection(fact['properties']['field']['enum']))
            self.assertEqual(kind['properties']['field']['enum'], ['role'])
            self.assertEqual(set(kind['properties']['value']['enum']), {'',*data['roles']})
            self.assertEqual(date['properties']['field']['enum'], ['date'])
            self.assertNotIn('incidental', date['properties']['status']['enum'])
            pattern = date['properties']['value']['pattern']
            for ok in ('','meeting:2026-03-05','issued:2026-03-05','reporting:2026'):
                self.assertRegex(ok, pattern)
            for bad in ('issued:2026','meeting:26','reporting:2026-01-01','deadline:2026-03-05'):
                self.assertNotRegex(bad, pattern)
            for variant in (fact,date,kind,subject):
                self.assertEqual(variant['properties']['refs']['items']['enum'], data['delivered'])
            self.assertEqual(subject['properties']['field']['enum'], ['topic'])
            self.assertEqual(set(subject['properties']['value']['enum']), set(data['subjects']))
            self.assertEqual('immaterial' in subject['properties']['status']['enum'], len(turns)==2)
            if len(turns)==2:
                self.assertEqual(list(data['subjects']), ['employment'])
            else:
                self.assertGreater(len(data['subjects']), 1)
        old = dict(p, review_format=5)
        step, _ = run(old)
        self.assertEqual(step[2]['text']['format']['schema'], agent.packet_schema(old))
        _, result = run(p, reading(), reading(), reading())
        self.assertEqual(approval.eligible(p, result), [])

    def test_navigation_is_bounded_and_grants_no_evidence(self):
        p = dict(pdf(469), review_format=6)
        step, _ = run(p)
        data = payload(step)
        guide = data['source']['page_guide']
        self.assertLessEqual(len(guide), 48)
        self.assertLessEqual(sum(map(len,guide.values())), 16000)
        page = next(iter(guide))
        ref = f'p{page}.image'
        self.assertNotIn(ref, data['delivered'])
        with self.assertRaises(ValueError):
            source.Source(p).evidence([ref], data['delivered'])
        step, _ = run(p, reading(), reading())
        self.assertNotIn('page_guide', payload(step)['source'])
        step, _ = run(dict(p, review_format=5))
        self.assertNotIn('page_guide', payload(step)['source'])
        p = dict(pdf(6), review_format=6)
        self.assertEqual(source.Source(p).catalogue_pages(), list(range(1,7)))
        self.assertEqual(len(source.Source(dict(p, review_format=5)).catalogue_pages()), 4)

    def test_unanswered_final_question_prevents_a_catalogue_write(self):
        p = dict(pdf(2), review_format=6)
        for field in ('topic', 'issuer', 'purpose'):
            judge = reading()
            judge['findings'] = [r for r in judge['findings'] if r['field']!=field]
            step, _ = run(p, reading(), reading(), judge)
            self.assertEqual(payload(step)['required'], ['topic/employment' if field=='topic' else field])
            _, result = run(p, reading(), reading(), judge, submit())
            self.assertIn('Incomplete final catalogue check', result['issues'])
            self.assertEqual(result['state'], 'held')
            self.assertFalse(result['gates']['archive']['eligible'])

    def test_issuer_image_hint_is_specific_to_the_citation_and_never_blocks(self):
        p = dict(pdf(2), review_format=7)
        p['excerpts']['2'] += ' ASHDOD Council'
        a = reading()
        _, prior = run(dict(p, review_format=6), a, a, a)
        _, now = run(p, a, a, a)
        note, = now['gates']['optional_metadata']['issues']
        self.assertIn('Check the issuer', note)
        self.assertIn('page 1', note)
        self.assertEqual(prior['gates']['optional_metadata']['issues'], [])
        self.assertEqual(now['classification'], 'verified')
        self.assertEqual(approval.eligible(p, now), [])
        self.assertEqual(now['label'], prior['label'])
        self.assertEqual(now['claims'], prior['claims'])
        for name, text in [('Ashdod Council','ASHDOD-\nCouncil'),
                           ('המועצה המקומית','המועצה  המקומית'),('Cidade Nova','Cidade\nNova')]:
            p['excerpts']['1'] += '\n'+text
            b = reading(issuer=name)
            _, checked = run(p, b, b, b)
            self.assertEqual(checked['gates']['optional_metadata']['issues'], [])
            self.assertEqual(checked['label']['issuer'], name)

    def test_final_preservation_limit_never_upgrades_or_creates_retention(self):
        p = dict(pdf(2), review_format=7)
        limited = reading(decision='retain_context')
        for a, b, check in [(limited, limited, limited), (limited, limited, reading()),
                            (reading(), reading(), limited)]:
            step, result = run(p, a, b, check)
            self.assertIsNone(step)
            self.assertEqual(result['classification'], 'context_only')
            self.assertEqual(result['validation'], 'independently_reviewed')
            self.assertEqual(result['claims']['decision']['verified_by'],
                             ['initial', 'independent', 'adjudicate'])
            self.assertEqual(result['gates']['source_review']['state'], 'ineligible')
            self.assertFalse(result['gates']['decision_extraction']['authorized'])
        missing_reason = deepcopy(limited)
        next(v for v in missing_reason['findings'] if v['field']=='decision')['reason']=''
        with self.assertRaisesRegex(ValueError, 'reason'):
            run(p, reading(), reading(), missing_reason)
        excluded = reading(decision='exclude')
        for a, b, check in [(excluded, excluded, limited), (excluded, limited, limited)]:
            retry, _ = run(p, a, b, check)
            self.assertEqual(payload(retry)['required'], ['decision'])
            _, result = run(p, a, b, check, submit())
            self.assertEqual(result['classification'], 'held')
            self.assertNotIn('decision', result['claims'])
        # Do not change old requests, including the original correction turn.
        old, _ = run(dict(p, review_format=6), limited, limited, limited)
        self.assertEqual(payload(old)['required'], ['decision'])

    def test_distinct_support_for_one_topic_still_requires_one_final_check(self):
        p = dict(pdf(2), review_format=6)
        extra = row('topic','employment','p2.image', essential=True, reason='Second staffing decision')
        a = reading(extra)
        step, _ = run(p,a)
        self.assertEqual(step[1],'independent')
        step, _ = run(p,a,reading())
        self.assertEqual(step[1],'adjudicate')
        data = payload(step)
        self.assertEqual(data['required'].count('topic/employment'),1)
        self.assertEqual(data['subject_checks']['topic/employment'],['p1.image','p2.image'])
        self.assertNotIn('Second staffing decision', str(data))
        _, r = run(p,a,reading(),reading())
        merged = r['readings']['initial']['rows']['topic/employment']
        self.assertTrue(merged['essential'])
        self.assertIn('Substantive hiring discussion', merged['reason'])
        self.assertIn('Second staffing decision', merged['reason'])
        self.assertEqual(r['label']['topics'], ['employment'])
        self.assertIn('adjudicate', r['claims']['topic/employment']['verified_by'])
        self.assertEqual(approval.eligible(p,r),[])
        for bad in (dict(extra,status='ambiguous'),dict(extra,refs=['p7.image']),row('role','agenda')):
            retry, _ = run(p,reading(bad))
            self.assertEqual(retry[1],'initial')
        retry, _ = run(p,reading(),reading(),a)
        self.assertEqual(retry[1],'adjudicate')
        retry, _ = run(dict(p,review_format=5),a)
        self.assertEqual(retry[1],'initial')

    def test_an_unclaimed_observation_cannot_supply_the_required_year(self):
        p = dict(pdf(2),review_format=6)
        absent = reading(day='')
        observed = dict(absent, date_observations=reading()['date_observations'])
        for a,b in [(observed,absent),(absent,observed)]:
            step,result = run(p,a,b)
            self.assertIsNone(step)
            self.assertTrue(result['scope']['unverified_year'])
            self.assertFalse(result['merge_authorized'])
            self.assertNotIn('dates',result['label'])
            self.assertEqual(run(dict(p,review_format=5),a,b)[0][1],'adjudicate')
        dateline = dict(observed, date_observations=[dict(observed['date_observations'][0],
                                                         function='document_dateline')])
        for a,b in [(dateline,absent),(observed,observed),(observed,reading()),
                    (absent,reading(day='',use='description_only'))]:
            self.assertEqual(run(p,a,b)[0][1],'adjudicate')
        self.assertEqual(run(dict(p,require_year=False),observed,absent)[0][1],'adjudicate')

    def test_undated_unsigned_original_cannot_gain_a_year_from_a_third_reader(self):
        p = dict(pdf(2),review_format=6)
        a = reading(day='')
        for v in a['findings']:
            if v['field'] in ('relationship','issuer'):
                v.update(status='absent',value='')
        step, result = run(p,a,a)
        self.assertIsNone(step)
        self.assertTrue(result['scope']['unverified_year'])
        self.assertFalse(result['merge_authorized'])
        self.assertEqual(run(dict(p,review_format=5),a,a)[0][1],'adjudicate')
        for other in (reading(),reading(day='',use='description_only')):
            self.assertEqual(run(p,a,other)[0][1], 'adjudicate')
        for field in ('issuer','relationship'):
            b = reading(day='')
            next(r for r in b['findings'] if r['field']==field).update(status='conflict',value='')
            self.assertEqual(run(p,a,b)[0][1],'adjudicate')

    def test_short_originals_fit_one_catalogue_turn_per_reader(self):
        for size in (1, 6, 10, 16):
            p = dict(pdf(size),review_format=6)
            pages = {f'p{n}.image' for n in range(1,size+1)}
            replies = []
            for stage in ('initial','independent','adjudicate'):
                step, _ = run(p,*replies)
                self.assertEqual(step[1],stage)
                data = payload(step)
                self.assertEqual({r for r in data['delivered'] if r.endswith('.image')},pages)
                self.assertFalse(data['results'].get('remaining'))
                self.assertNotIn('page_guide',data['source'])
                self.assertEqual(data['images_per_turn'],16)
                api = agent.for_transport(p,step[2],'standard')
                signed = agent.for_transport(p,step[2],'codex')
                self.assertEqual(signed['text']['format']['schema'],agent.packet_schema(p))
                self.assertEqual(sum(bool(x.get('prompt_cache_breakpoint')) for x in
                                     api['input'][0]['content']),min(size,3)+(stage!='adjudicate'))
                self.assertEqual(sum(x['type']=='input_image' for x in
                                     api['input'][0]['content']),size)
                replies.append(reading())
            _, record = run(p,*replies)
            self.assertEqual(approval.eligible(p,record),[])
            self.assertEqual(record['catalogue_review']['inspected_pages'],
                             {'initial':size,'independent':size})
        p = dict(pdf(17),review_format=6)
        self.assertEqual(len(source.Source(p).catalogue_pages()),4)
        for version, limit in [(5,6),(6,16)]:
            s = source.Source(dict(p,review_format=version))
            commands = [f'p{n}.image' for n in range(1,18)]
            results, views = s.open(commands)
            self.assertEqual(list(views),commands[:limit])
            self.assertEqual(results['remaining'],commands[limit:])
            with self.assertRaises(ValueError):
                s.evidence([commands[limit]],set(views))
