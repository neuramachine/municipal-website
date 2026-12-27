"""Offline regression for evidence, role boundaries and billing in the compact PDF contract."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

import codex_plan
import ledger as L
from . import (agent, agent_codex, agent_source as source, pricing, test_catalogue,
               test_scope_investigation, worker_result, workflow)
from .test_agent import packet, row, run, submit
from .test_document_investigation import current


class CompactReview(TestCase):
    def setUp(self):
        p, self.answer = test_catalogue.CatalogueTests().sample()
        self.prior = dict(current(p), delivery_version=2, pdf_review=1, scope_years=[2025],
                          workspace_version=2, critical_review=4, date_review=2, focused_review=1)
        self.p = dict(self.prior, compact_review=1)
        self.answer['information_dates'] = []

    def test_old_contract_and_unknown_versions(self):
        self.assertTrue(source.current(self.prior))
        self.assertTrue(source.current(self.p))
        self.assertTrue(source.current(dict(self.p, compact_review=2)))
        self.assertTrue(source.current(dict(self.p, compact_review=3, cache_opening=1)))
        self.assertTrue(source.current(dict(self.p, compact_review=4, cache_opening=1)))
        self.assertTrue(source.current(dict(self.p, compact_review=5, cache_opening=1)))
        for changed in (dict(compact_review=True), dict(compact_review=8), dict(compact_review=None),
                        dict(critical_review=3), dict(catalogue_model=pricing.TERRA), dict(graphic_page=1),
                        dict(format='.docx'), dict(information_dates=5), dict(workspace_version=1)):
            p = dict(self.p, **changed)
            self.assertFalse(source.current(p))
            with self.assertRaises(ValueError):
                source.Source(p)

    def test_whole_page_shorthand_preserves_the_complete_evidence_and_receipt(self):
        p = dict(self.p, compact_review=2)
        short = deepcopy(self.answer)
        for v in short['findings'] + short['date_observations']:
            self.assertEqual(v['refs'], ['t1:1-2'])
            v['refs'] = ['t1']
        self.assertEqual(run(p, short, short), run(self.p, self.answer, self.answer))
        s = source.Source(p)
        for turns in ((), (short,)):
            before = run(self.p, *turns)[0]
            after = run(p, *turns)[0]
            data = test_catalogue.payload(after)
            self.assertEqual(data['delivered'], ['t1','t2','t3'])
            self.assertEqual({s.address(k):v for k,v in data['results']['text'].items()},
                             test_catalogue.payload(before)['results']['text'])
            self.assertEqual(data['subjects'],agent.C.VOCAB)
            old, new = before[2]['instructions'], after[2]['instructions']
            self.assertLess(len(new),len(old))
            for required in ('one compact JSON line','identifying number','Never assume century',
                             'Check continuations','restrictions','essential','original page',
                             'image alone','estimated duration','one observation'):
                self.assertIn(required,new)
            api = agent.for_transport(p,after[2],'standard')
            self.assertEqual(api,agent.for_transport(p,after[2],'codex'))
            self.assertEqual(api['text']['format']['schema']['$defs']['address']['enum'],data['delivered'])
            if turns:
                self.assertNotIn('Printed fixture heading',L.encode(api))
        with self.assertRaisesRegex(ValueError,'No delivered text'):
            s.evidence(s.select(['t1'],['t1:1-1']),['t1:1-1'])

    def test_partial_and_image_citations_are_not_promoted_to_whole_pages(self):
        keys = ['t1:1-2','t2:2-3','t3:1-2','p3.image']
        sample = dict(delivered=keys,results=dict(text={k:k for k in keys[:3]}),
                      subject_checks={'example':keys},disputes={'title':[dict(refs=keys)]})
        saved = deepcopy(sample)
        sizes = {'1':2,'2':3,'3':4}
        out = agent.catalogue_prompt.page_keys(sample,sizes)
        self.assertEqual(sample,saved)
        self.assertEqual(out['delivered'],['t1',*keys[1:]])
        self.assertEqual(out['subject_checks']['example'],out['delivered'])
        self.assertEqual(out['disputes']['title'][0]['refs'],out['delivered'])
        self.assertEqual(out['results']['text']['t1'],keys[0])
        sample['results']['text']['t1'] = 'other'
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            agent.catalogue_prompt.page_keys(sample,sizes)

    def test_api_cache_has_identical_public_prefix_and_private_strict_schemas(self):
        text = {k:v+'Public record. '*290 for k,v in self.p['excerpts'].items()}
        p = dict(self.p, compact_review=2, cache_opening=1, excerpts=text)
        self.assertTrue(source.current(p))
        first = None
        for turns in ((), (self.answer,)):
            original = run(p,*turns)[0][2]
            normal = agent.for_transport(p, original, 'codex')
            cached = agent.for_transport(p, original, 'standard')
            prefix, update, private = cached['input']
            if not turns:
                first = prefix
            self.assertEqual(first,prefix)
            self.assertEqual(cached['text'],dict(format=dict(type='text')))
            self.assertEqual(update,dict(type='configuration_update',text=normal['text']))
            self.assertEqual(agent.wire_schema(cached),agent.wire_schema(normal))
            self.assertEqual('topic_findings' in agent.wire_schema(cached)['properties'],bool(turns))
            self.assertEqual(cached['instructions'],normal['instructions'])
            self.assertNotIn('Printed fixture heading',L.encode(cached))
            self.assertTrue(pricing.explicit_short_write(cached))
            self.assertEqual(L.encode(cached).count('prompt_cache_breakpoint'),1)
            public = json.loads(prefix['content'][0]['text'])
            self.assertEqual(set(public),{'results'})
            suffix = json.loads(private['content'][0]['text'])
            self.assertEqual(suffix['role'],'independent' if turns else 'initial')
            self.assertEqual(dict(public,**suffix),test_catalogue.payload((None,None,normal)))
            self.assertGreater(workflow.estimate(cached),sum(map(len,text.values()))//2)
            self.assertEqual(normal,agent.for_transport(p,original,'8h'))
            off = dict(self.p, compact_review=2, excerpts=text)
            self.assertEqual(normal,agent.for_transport(off,original,'standard'))

    def test_date_evidence_survives_a_different_inspection_without_new_permissions(self):
        text = {str(n):'Meeting 2025-06-12\n'+'Report text. '*240 for n in range(1,12)}
        def inspect(version, commands):
            p = dict(self.p, compact_review=version, scope_investigation=2, excerpts=text,
                     coverage=dict(self.p['coverage'],pages=11,units=11))
            s = source.Source(p)
            stamp = dict(kind='event',scope='fact',dates=[dict(value='2025-06-12',printed='2025-06-12')],
                         left='Meeting',right='Session')
            refs = ['p1.image',s.address('t6'),'p8.image']
            pairs = {str(n):dict(stamp,refs=[k],left_refs=[k],right_refs=[k]) for n,k in enumerate(refs)}
            pending = {'title':[dict(row('title','Meeting','t1:1-2'),option='initial')]}
            trace = [dict(stage='initial',views=['p1.image'])]
            draft = dict(submit(row('title','initial','t1:1-2'),inspect=commands,
                                notes=['Check closing paragraph']),measurement_rulings=[])
            groups = {'agent.001':{'initial':self.answer},'agent.002':{'adjudicate':draft}}
            step = agent.read_role(s,'adjudicate',pending,groups,trace,False,pairs=pairs)[0]
            parts = step[2]['input'][0]['content'][1:]
            return [v['text'] for v in parts if v['type']=='input_text'],test_catalogue.payload(step)
        self.assertEqual(inspect(1,['t11'])[0],[])
        views, data = inspect(2,['t11'])
        self.assertIn('t11',data['results']['text'])
        self.assertEqual(views,['p1.image'])
        self.assertNotIn('p8.image',data['delivered'])
        views, data = inspect(2,['p10.image','p11.image'])
        self.assertEqual(views,['p10.image','p11.image'])
        self.assertEqual(data['results']['text']['t6'],text['6'])
        for k in ('refs','left_refs','right_refs'):
            self.assertEqual(data['measurement_pairs']['1'][k],['t6'])
        self.assertEqual(data['draft']['measurement_rulings'],[])

    def test_no_cache_for_short_or_partial_sources_rechecks_or_old_receipts(self):
        for change in (dict(compact_review=1),dict(cache_opening=True),dict(cache_opening=2)):
            invalid = dict(self.p,compact_review=2,cache_opening=1)
            invalid.update(change)
            self.assertFalse(source.current(invalid))
        p = dict(self.p,compact_review=2,cache_opening=1)
        text = {k:v+'Public record. '*290 for k,v in p['excerpts'].items()}
        long = dict(p,excerpts=text)
        original = run(long)[0][2]
        def uncached(packet, body):
            api = agent.for_transport(packet,body,'standard')
            self.assertEqual(len(api['input']),1)
            self.assertNotIn('prompt_cache_breakpoint',L.encode(api))
        uncached(p,run(p)[0][2])
        uncached(dict(long,coverage=dict(long['coverage'],ocr=[1])),original)
        uncached(dict(long,excerpts=dict(text,**{'4':'additional page'})),original)
        extra = deepcopy(original)
        block = extra['input'][0]['content'][0]
        payload = json.loads(block['text'])
        payload['results']['additional'] = 'Private'
        block['text'] = L.encode(payload)
        uncached(long,extra)
        uncached(long,run(long,submit(inspect=['p1.image']))[0][2])
        right = deepcopy(self.answer)
        next(row for row in right['findings'] if row['field']=='title')['value']='Other title'
        judge = run(long,self.answer,right)[0]
        self.assertEqual(judge[1],'adjudicate')
        uncached(long,judge[2])
        for change in (dict(draft=self.answer),dict(correction=True),dict(date_only=True),dict(use_check=True)):
            body = deepcopy(original)
            block = body['input'][0]['content'][0]
            block['text']=L.encode(dict(json.loads(block['text']),**change))
            uncached(long,body)

    def test_shared_source_never_hides_private_views_from_receipt_reconstruction(self):
        text = {k:v+'Public record. '*290 for k,v in self.p['excerpts'].items()}
        p = dict(self.p,compact_review=2,cache_opening=1,excerpts=text)
        raw = run(p,self.answer)[0][2]
        raw['input'][0]['content'].extend([dict(type='input_text',text='p1.image'),
                    dict(type='input_image',image_url='offline:{"page":1}',detail='high')])
        sent = agent.for_transport(p,raw,'standard')
        with patch.object(agent.E,'materialize',return_value={'p1.image':'original'}) as render:
            actual = worker_result.rendered(p,sent)
        render.assert_called_once_with(p,{'p1.image':{'page':1}},receipt=True)
        self.assertEqual(sent['input'][:2],actual['input'][:2])
        self.assertNotIn('image_url',L.encode(actual['input'][0]))
        self.assertEqual(actual['input'][-1]['content'][-1]['image_url'],'data:image/jpeg;base64,original')
        self.assertTrue(sent['input'][-1]['content'][-1]['image_url'].startswith('offline:'))

    def test_same_evidence_and_exact_same_structured_constraints(self):
        for turns in [(), (self.answer,)]:
            old = run(self.prior, *turns)[0][2]
            new = run(self.p, *turns)[0][2]
            self.assertEqual(old['input'], new['input'])
            prior = agent.for_transport(self.prior, old, 'standard')
            wire = agent.for_transport(self.p, new, 'standard')
            self.assertEqual(wire, agent.for_transport(self.p, new, 'codex'))
            self.assertLess(len(wire['instructions']), len(prior['instructions']))
            schema = wire['text']['format']['schema']
            full = prior['text']['format']['schema']
            self.assertNotIn('$defs', full)
            self.assertEqual(full, agent.expanded_schema(schema))
            self.assertEqual(new['text']['format']['schema'], full)
            if turns:
                self.assertLess(len(L.encode(schema)), 0.6*len(L.encode(full)))
                self.assertEqual(set(schema['properties']['topic_findings']['required']), set(agent.C.VOCAB))
                self.assertNotIn('Printed fixture heading', L.encode(wire))
        self.assertEqual(run(self.prior, self.answer, self.answer), run(self.p, self.answer, self.answer))

    def test_duplicate_indexes_keep_text_and_all_citation_and_role_choices(self):
        for turns in [(), (self.answer,)]:
            raw = run(self.p,*turns)[0][2]
            untouched = deepcopy(raw)
            original = test_catalogue.payload((None,None,raw))
            for mode in ('standard','8h','codex'):
                wire = agent.for_transport(self.p,raw,mode)
                compact = test_catalogue.payload((None,None,wire))
                self.assertEqual(raw,untouched)
                self.assertEqual(compact['results'], original['results'])
                self.assertEqual(compact['delivered'],[])
                self.assertEqual(compact['source']['line_counts'],{})
                self.assertNotIn('roles',compact)
                schema = agent.expanded_schema(wire['text']['format']['schema'])
                variants = schema['properties']['findings']['items']['anyOf']
                role, = [v['properties'] for v in variants if v['properties']['field']['enum']==['role']]
                self.assertEqual(role['value']['enum'],['',*original['roles']])
                self.assertEqual(role['refs']['items']['enum'],original['delivered'])
                self.assertEqual(sorted(compact['results']['text']),original['delivered'])
                self.assertLess(len(L.encode(compact)),len(L.encode(original)))

    def test_partial_ranges_prior_locations_and_image_keys_keep_navigation(self):
        raw = run(self.p)[0][2]
        schema = raw['text']['format']['schema']
        data = test_catalogue.payload((None,None,raw))
        data['source']['line_counts']['2'] = 5
        del data['results']['text']['t3:1-2']
        data['delivered'].append('p1.image')
        data['roles'] = ['other']
        original = deepcopy(data)
        compact = agent.compact_catalogue_input(data,schema)
        self.assertEqual(data,original)
        self.assertEqual(compact['source']['line_counts'],{'2':5,'3':2})
        self.assertEqual(compact['delivered'],['t3:1-2','p1.image'])
        self.assertEqual(compact['roles'],['other'])
        self.assertEqual(compact['results'],data['results'])
        for skip in (dict(date_only=True),dict(use_check=True),dict(results={})):
            packet = dict(data,**skip)
            self.assertEqual(agent.compact_catalogue_input(packet,schema),packet)

    def test_topic_slots_still_required_unique_and_validated(self):
        raw = run(self.p, self.answer)[0][2]
        schema = agent.for_transport(self.p,raw,'standard')['text']['format']['schema']
        answer = deepcopy(self.answer)
        topic = next(v for v in answer['findings'] if v['field']=='topic')
        answer['findings'].remove(topic)
        slots = answer['topic_findings'] = {k:[] for k in agent.C.VOCAB}
        slot = slots[topic['value']]
        slot.append({k:v for k,v in topic.items() if k not in ('field','value','printed')})
        def decode():
            return agent.decode(L.encode(answer),source.V5,wire=schema)
        self.assertEqual(decode(),self.answer)
        slot.append(slot[0])
        self.assertIn('invalid',decode())
        slot.pop()
        slot[0]['status'] = 'invented'
        self.assertIn('invalid',decode())
        del slots[topic['value']]
        self.assertIn('invalid',decode())

    def test_title_judge_and_independent_date_correction_remain_scoped(self):
        right = deepcopy(self.answer)
        next(r for r in right['findings'] if r['field']=='title')['value']='Other title'
        judge = run(self.p,self.answer,right)[0]
        self.assertEqual(judge[1],'adjudicate')
        self.assertEqual(test_catalogue.payload(judge)['required'], ['title'])
        self.assertNotIn('meeting:YYYY',judge[2]['instructions'])
        self.assertNotIn('information_dates',judge[2]['instructions'])
        self.assertNotIn('budget execution',judge[2]['instructions'])
        self.assertIn('verbatim',judge[2]['instructions'])
        fmt = judge[2]['text']['format']['schema']['properties']
        self.assertEqual(fmt['date_observations']['maxItems'],0)
        self.assertEqual(fmt['searchable']['maxItems'],0)
        # Assigning a date again must bring the complete evidence channel back.
        data = dict(test_catalogue.payload(judge), required=['date'])
        wire = agent.catalogue_schema(self.p,'adjudicate',data)['properties']
        self.assertIn('anyOf',wire['date_observations']['items'])
        self.assertNotIn('maxItems',wire['date_observations'])
        self.assertEqual(wire['searchable']['maxItems'],0)
        right['findings'] = [v for v in right['findings'] if v['field']!='date']
        repair = run(self.p,self.answer,right)[0]
        self.assertTrue(test_catalogue.payload(repair)['date_only'])
        self.assertEqual(repair[1],'independent')
        self.assertIn('EXACTLY match the prefix',repair[2]['instructions'])

    def test_both_readers_receive_the_full_topic_registry(self):
        for turns in ((), (self.answer,)):
            step = run(self.p,*turns)[0]
            self.assertEqual(test_catalogue.payload(step)['subjects'],agent.C.VOCAB)
            self.assertIn('budget execution',step[2]['instructions'])
            self.assertIn('distinct evidence',step[2]['instructions'])

    def test_government_review_never_offers_a_structurally_invalid_positive(self):
        p = deepcopy(self.p)
        b = p['bound']
        url = 'https://example.gov.il/original.pdf'
        b.update(published=None,url=url,external_publication=dict(registered_name=b['city'],
                 candidate=b['city'],file=url,sha256=b['sha'],publisher_host='example.gov.il'))
        for item,options in [(p,['external_context']),(self.p,['municipal','external_context'])]:
            step = run(item)[0]
            self.assertEqual('identifying number' in step[2]['instructions'], item is p)
            wire = agent.for_transport(item,step[2],'standard')['text']['format']['schema']
            variants = agent.expanded_schema(wire)['properties']['findings']['items']['anyOf']
            choices = [x['properties'] for x in variants if 'relationship' in
                       x['properties']['field']['enum']]
            supported, = [x for x in choices if 'supported' in x['status']['enum']]
            self.assertEqual(supported['value']['enum'],options)
            self.assertTrue(any('absent' in x['status']['enum'] and x['value']['enum']==['']
                                for x in choices))
        with self.assertRaisesRegex(ValueError,'jurisdiction'):
            agent.review.validate(source.Source(p),row('relationship','municipal','t1:1-2'),
                                  ['t1:1-2'],judging=False)

    def test_notice_conflict_preserves_abstention_and_cannot_grant_clearance(self):
        second = deepcopy(self.answer)
        next(r for r in second['findings'] if r['field']=='use').update(value='description_only')
        for p in (self.prior, self.p, dict(self.p,compact_review=2)):
            step = run(p, self.answer, second)[0]
            self.assertEqual(step[1], 'adjudicate')
            if p.get('compact_review')==2:
                self.assertIn('even on just one part',step[2]['instructions'])
                self.assertIn('rules out clearance',step[2]['instructions'])
            wire = step[2]['text']['format']['schema']
            choices = [v['properties'] for v in wire['properties']['findings']['items']['anyOf']
                       if 'use' in v['properties']['field']['enum']]
            self.assertEqual([v['value']['enum'] for v in choices if 'supported' in v['status']['enum']],
                             [['description_only']] if p.get('compact_review') else [['clear','description_only','restricted']])
            self.assertTrue(any('ambiguous' in v['status']['enum'] for v in choices))
            # The same boundary applies to offline answers that bypass the wire schema.
            repair = run(p, self.answer, second, submit(row('use', 'clear', 't1:1-2')))[0]
            self.assertIn('A reported limit', L.encode(test_catalogue.payload(repair)['correction']))

    def test_parallel_calendar_keeps_literal_dateline_and_rejects_conversion(self):
        p = deepcopy(self.p)
        p['excerpts']['1'] = 'Other calendar\n14 March 2025'
        key = 't1:1-2'
        src = source.Source(p)
        group = dict(kind='document', scope='document', subject='14 March 2025', refs=[key],
                     dates=[dict(printed='14 March 2025', value='2025-03-14')])
        self.assertIn('same Gregorian token', run(p)[0][2]['instructions'])
        self.assertEqual(agent.information_dates.checked(src,[group],[key]), [group])
        group['dates'][0]['printed'] = 'Other calendar'
        self.assertFalse(agent.information_dates.checked(src,[group],[key]))

    def test_blind_date_check_omits_only_forbidden_outputs(self):
        from .test_information_dates import group
        action = group('event','Approved','2025-04-11',scope='fact',ref='p1.image')
        def reader(*claims):
            return dict(information_dates=list(claims),coverage=[],missing=[],seen=[],rows={})
        reads = dict(initial=reader(), independent=reader(action))
        old, new = [agent.blind_followup(source.Source(p), reads, {}, [], False)
                    for p in (self.prior, self.p)]
        self.assertEqual(old[2]['input'], new[2]['input'])
        self.assertNotIn('2025-04-11', L.encode(new))
        prior = old[2]['text']['format']['schema']
        answer = dict(submit(), information_dates=[action])
        for mode in ('standard','codex'):
            wire = agent.for_transport(self.p, new[2], mode)['text']['format']['schema']
            self.assertLess(len(L.encode(wire)),len(L.encode(prior))//3)
            self.assertEqual(set(prior['required']),set(wire['required']))
            for field in ('inspect','searchable','findings','date_observations'):
                self.assertEqual(wire['properties'][field]['maxItems'],0)
            for field in ('notes','information_dates'):
                self.assertEqual(wire['properties'][field],prior['properties'][field])
            self.assertEqual(agent.decode(L.encode(answer), source.V5, wire=wire),answer)
        wrong = dict(answer, findings=[row('issuer','Wrong assignment')])
        evidence = deepcopy(reads)
        agent.blind_followup(source.Source(self.p), evidence, {new[0]:{'initial':wrong}}, [], False)
        self.assertEqual(evidence,reads)

    def test_only_current_inspection_can_authorize_pages_and_only_submission_counts(self):
        first = submit(row('issuer','Draft issuer'),row('title','Old title'),
                       inspect=['p1.image'],notes=['Read title'])
        second = submit(row('title','','p1.image',status='ambiguous'),
                        inspect=['p2.image'],notes=['Check closing line'])
        draft = agent.inspection_draft(first,second)
        self.assertEqual([r['value'] for r in draft['findings']], ['Draft issuer',''])
        self.assertEqual(draft['inspect'],second['inspect'])
        self.assertEqual(draft['notes'],second['notes'])
        self.assertEqual(len(second['findings']),1)
        other = run(self.p, first, second, self.answer)[0]
        self.assertEqual(other[1],'independent')
        self.assertNotIn('Draft issuer',L.encode(other))
        self.assertIsNone(test_catalogue.payload(other)['draft'])
        self.assertNotIn('Draft issuer',L.encode(run(self.p,first,second,self.answer,self.answer)[1]))

    def test_requested_image_keeps_short_original_and_bounds_long_reminder(self):
        for pages in (8,18):
            original = packet(*[(str(n)+' sample ')*204 for n in range(pages)])
            p = dict(current(original),delivery_version=2,workspace_version=2,critical_review=4,
                     compact_review=1,scope_investigation=2,date_review=2,focused_review=1)
            ask = dict(submit(inspect=['p1.image'],notes=['Check damaged heading']),information_dates=[])
            first = test_catalogue.payload(run(p)[0])['results']['text']
            follow = run(p,ask)[0]
            data = test_catalogue.payload(follow)
            kept = data['results']['text']
            self.assertEqual(kept,{k:first[k] for k in kept})
            self.assertIn('Do not restart',follow[2]['instructions'])
            self.assertEqual([k for k in data['delivered'] if k.startswith('p')],['p1.image'])
            if pages==8:
                self.assertEqual(first,kept)
            else:
                self.assertLessEqual(sum(map(len,kept.values())),source.MAX_CHARS//4)

    def test_historical_screen_keeps_its_prefix_but_new_screen_avoids_writes(self):
        old = dict(test_scope_investigation.ScopeInvestigation().mixed(),delivery_version=2,
                   workspace_version=2,critical_review=4)
        p = dict(old,compact_review=1)
        for original in (old,p):
            q = run(original)[0][2]
            api = agent.for_transport(original,q,'standard')
            self.assertTrue(pricing.explicit_short_write(api))
            first = api['input'][0]['content'][0]
            self.assertEqual('prompt_cache_breakpoint' in first,original is old)
            self.assertNotIn('prompt_cache_options',agent.for_transport(original,q,'codex'))

    def test_signed_receipt_binds_isolation_in_intent_and_reply(self):
        for packet in (self.prior, self.p):
            _, stage, body = run(packet)[0]
            body = agent.for_transport(packet, body, 'codex')
            job = dict(id='codex_s1', remote='turn')
            row = dict(id='s1', seal=agent.C.digest(packet), stage=stage, model=body['model'],
                       counted=100, output_limit=body['max_output_tokens'], cost=None)
            detail = dict(thread='one', rendered_sha256=agent.C.digest(body))
            if packet.get('compact_review'):
                detail['isolated_review'] = True
            reply = dict(detail, request='s1', provider='codex', turn='turn', model=body['model'],
                         effort='low', serviceTier='default', tokens=dict(inputTokens=100, outputTokens=20),
                         text=L.encode(self.answer))

            def receipt(intent, response):
                job['detail'] = L.encode(dict(intent, response_sha256=agent.C.digest(response)))
                row['response'] = L.encode(response)
                return agent_codex.receipt(packet, row, job, body, body)

            self.assertEqual(receipt(detail, reply)[1]['usage'], dict(input=100, output=20))
            for intent, response in [(dict(detail, isolated_review=False), reply),
                                     (detail, dict(reply, isolated_review=False))]:
                with self.assertRaisesRegex(ValueError, 'isolation'):
                    receipt(intent, response)

    def test_isolated_app_server_receives_rules_without_tools(self):
        client = codex_plan.Client(None,lambda:None)
        spec = dict(model=pricing.SOL,effort='low',serviceTier='default')
        schema = agent.OPTIONAL_SIGNATURE_SCHEMA
        def call(method,params):
            if method=='thread/start':
                self.assertTrue(params['isolatedDynamicTools'] and params['ephemeral'])
                self.assertEqual(params['environments'],[])
                self.assertNotIn('dynamicTools',params)
                self.assertEqual(params['baseInstructions'],'private rules')
                self.assertTrue(params['developerInstructions'])
                self.assertEqual(params['sandbox'],'read-only')
                self.assertEqual(params['approvalPolicy'],'never')
                self.assertFalse(params['allowProviderModelFallback'])
                return dict(model=pricing.SOL,thread=dict(id='isolated'))
            self.assertEqual(method,'turn/start')
            self.assertEqual(params['outputSchema'],schema)
            self.assertEqual(params['input'],['evidence'])
            turn = dict(id='trial',status='completed')
            client.pending.append(dict(method='turn/completed',params=dict(threadId='isolated',turn=turn)))
            return dict(turn=turn)
        client.call=call
        client.turn('/tmp',spec,['evidence'],rules='private rules',schema=schema,isolated=True,raw=True)
