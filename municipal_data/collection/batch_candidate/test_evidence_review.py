"""Source-bound calendar checks, type disagreements and finite PDF turns."""
from copy import deepcopy
from unittest import TestCase

import ledger as L
from . import agent, agent_review as review, agent_source, approval, information_dates, test_compact_review
from .test_agent import packet, row, run, submit
from .test_catalogue import payload
from .test_document_investigation import current


class EvidenceReview(TestCase):
    def test_government_citation_spacing_does_not_change_name_or_prove_jurisdiction(self):
        match=agent_source.authority_named
        for sep in (' ', '‑', ' ־ ', '–', '-'):
            self.assertTrue(match('כפר-חדש', 'בתחום כפר'+sep+'חדש.', separators=True))
        self.assertFalse(match('כפר-חדש','כפר חדש'))
        for other in ('כפרחדש','כפר חדשני','כפר החדיש','כפר א חדש','בכפר חדש','כפר, חדש'):
            self.assertFalse(match('כפר-חדש',other,separators=True))
        p=dict(self.p,compact_review=4)
        url='https://example.gov.il/file.pdf'
        b=p['bound']
        b.update(published=None,url=url,external_publication=dict(registered_name='East-Bay',candidate=b['city'],
                 file=url,sha256=b['sha'],publisher_host='example.gov.il'))
        p['excerpts']['1']='Meeting 2025-06-12\nContact address East Bay'
        self.assertEqual(payload(run(p)[0])['source']['publication']['possible_mentions'],[1])
        reads={k:dict(rows={}) for k in agent.C.READS}
        self.assertNotIn('municipality',review.provenance(p,reads))
        evidence={'t1':{'text':'The East Bay project jurisdiction'}}
        for k in reads:
            reads[k]['rows']=dict(relationship=dict(value='external_context',status='supported',
                refs=['t1'],evidence=evidence,reason='The project is in this jurisdiction'),
                decision=dict(value='retain',status='supported',evidence=evidence))
        self.assertEqual(review.provenance(p,reads)['municipality']['verified_by'],list(agent.C.READS))
        self.assertNotIn('municipality',review.provenance(dict(p,compact_review=3),reads))
        self.assertEqual(payload(run(dict(p,compact_review=3))[0])['source']['publication']['possible_mentions'],[])

    def setUp(self):
        case=test_compact_review.CompactReview()
        case.setUp()
        self.p=dict(case.p,compact_review=3)
        self.a=case.answer

    def test_finite_review_can_submit_but_cannot_request_another_page(self):
        turns=[submit(inspect=[f'p{n}.image'],notes=['Unclear identifier']) for n in (1,2,3)]
        for version in (2,3,4):
            packet=dict(self.p,compact_review=version)
            step,_=run(packet,*turns)
            data=payload(step)
            self.assertEqual(data['turns_left'],1)
            for mode in ('standard','codex'):
                body=agent.for_transport(packet,step[2],mode)
                schema=agent.wire_schema(body)
                self.assertEqual(schema['properties']['inspect'].get('maxItems'),0 if version>=3 else None)
                if version>=3:
                    self.assertEqual(data['command_limit'],0)
                    self.assertIn('Final submission',body['instructions'])
                    self.assertIn('invalid',agent.decode(L.encode(turns[0]),wire=schema))
                    self.assertNotIn('invalid',agent.decode(L.encode(self.a),wire=schema))
            step,_=run(packet,*turns,self.a)
            self.assertEqual(step[1],'independent')

    def register(self):
        caption='Council sitting 12.6.25'
        self.p.update(register_date=dict(caption=caption,cells=[caption,'12-06-25','2025',caption],
                                         document=self.p['bound']['sha']))
        self.p['excerpts']['1']='Council meeting 12/06/25\nSession also printed in full 12.06.2025'
        obs=self.a['date_observations'][0]
        obs.update(century=True,printed='12/06/25')
        self.a['date_observations'].append(dict(obs,century=False,printed='2025',
                            function='register',refs=['register_date']))
        next(q for q in self.a['findings'] if q['field']=='date')['printed']='12/06/25'

    def test_a_calendar_year_on_its_own_does_not_prove_a_normalized_day(self):
        p=dict(self.p,compact_review=4)
        for printed in ('12 June 2025','12 . 06 . 2025','12יוני 2025','12 VI 2025'):
            with self.subTest(printed=printed):
                self.assertTrue(review.printed_day('2025-06-12',printed))
        for printed in ('edition 2025','2025','June 2025','12 July 2025','2025-02-30','Meeting 11.06.2025'):
            with self.subTest(printed=printed):
                self.assertFalse(review.printed_day('2025-06-12',printed))
        a=deepcopy(self.a)
        a['date_observations'][0].update(printed='Meeting 2025')
        next(q for q in a['findings'] if q['field']=='date').update(printed='Meeting 2025')
        self.assertEqual(payload(run(p,a)[0])['required'],['date'])

    def test_year_cell_normalizes_format_only_on_an_authenticated_link(self):
        self.register()
        reg=self.p['register_date']
        self.assertFalse(review.register_year(reg,'12/06/25','2025-06-12'))
        with self.assertRaisesRegex(ValueError,'Register caption'):
            run(dict(self.p,register_date=dict(reg,document='different')),self.a)
        for bad in (dict(cells=['12/06/25','2025']),
                    dict(cells=reg['cells']+['2024']),dict(cells=reg['cells']+['2025']),
                    dict(cells=reg['cells']+['06/12/25']),dict(cells=reg['cells']+['13-06-25'])):
            step,_=run(dict(self.p,register_date=dict(reg,**bad)),self.a)
            self.assertEqual(payload(step)['required'],['date'])
        step,result=run(self.p,self.a,self.a)
        self.assertIsNone(step)
        self.assertEqual(result['label']['dates'],dict(meeting='2025-06-12'))
        self.assertEqual(approval.eligible(self.p,result),[])

    def test_same_day_from_distinct_valid_sources_preserves_both_receipts(self):
        self.register()
        direct=deepcopy(self.a)
        direct['date_observations']=direct['date_observations'][:1]
        direct['date_observations'][0].update(century=False,printed='12.06.2025')
        next(q for q in direct['findings'] if q['field']=='date')['printed']='12.06.2025'
        for a,b in ((direct,self.a),(self.a,direct)):
            step,result=run(self.p,a,b)
            self.assertIsNone(step)
            self.assertTrue(approval._meeting_in_scope(result,[2025]))
            self.assertEqual(approval.eligible(self.p,result),[])
        wrong=deepcopy(direct)
        wrong['date_observations'][0]['normalized']='2025-06-13'
        next(q for q in wrong['findings'] if q['field']=='date')['value']='meeting:2025-06-13'
        self.assertEqual(payload(run(self.p,wrong)[0])['required'],['date'])
        wrong=deepcopy(direct)
        wrong['date_observations'][0]['weekday']='Monday'
        _,r=run(self.p,self.a,wrong)
        self.assertFalse(r['date_gate_passed'])

    def test_agreed_sitting_stays_closed_during_notice_dispute(self):
        other=deepcopy(self.a)
        next(q for q in other['findings'] if q['field']=='use')['value']='description_only'
        step,_=run(self.p,self.a,other)
        self.assertNotIn('date',payload(step)['required'])
        self.assertIn('use',payload(step)['required'])
        step,_=run(dict(self.p,compact_review=2),self.a,other)
        self.assertIn('date',payload(step)['required'])

    def test_only_known_calendar_damage_requests_an_opening_comparison(self):
        for version,warnings,expected in [(3,[2],[]),(4,[],[]),(4,[2],['p2.image']),
                                         (4,[3,2,1],[]),(4,[2,3],['p2.image','p3.image'])]:
            p=dict(self.p,compact_review=version)
            if warnings:
                p['date_warnings']=warnings
            for answers in ((),(self.a,)):
                with self.subTest(version=version,warnings=warnings,independent=bool(answers)):
                    step,_=run(p,*answers)
                    delivered=payload(step)['delivered']
                    self.assertEqual(sorted(k for k in delivered if k.endswith('.image')),expected)
                    self.assertEqual(sorted(k for k in delivered if k.startswith('t')),['t1','t2','t3'])

    def test_textless_pages_fit_three_inspections_without_automatic_image_delivery(self):
        p=deepcopy(self.p)
        p['coverage'].update(pages=10,units=10)
        keys=[f'p{i}.image' for i in range(4,11)]
        p['excerpts'].update({str(i):'' for i in range(4,11)})
        def request(k):
            return submit(inspect=k,notes=['Missing text could change the year exclusion'])
        p['compact_review']=4
        first=run(p)[0]
        self.assertIn('three textless',first[2]['instructions'])
        self.assertFalse(set(keys).intersection(payload(first)['delivered']))
        for packet,req,n in [(p,request(keys),3),(dict(p,compact_review=3),request(keys),2),
                              (p,request([*keys,'p1.image']),2),(p,submit(inspect=keys),0)]:
            data=payload(run(packet,req)[0])
            self.assertEqual(set(keys).intersection(data['delivered']),set(keys[:n]))
        last=run(p,request(keys[:3]),request(keys[3:6]),request(keys[6:]))[0]
        data=payload(last)
        original=agent_source.Source(p)
        self.assertFalse(original.incomplete_original([original.address(k) for k in data['delivered']]))
        self.assertEqual(data['command_limit'],0)
        self.assertTrue(set(keys).issubset(data['delivered']))

    def test_source_warning_exclusion_needs_matching_originals_and_complete_readings(self):
        p=dict(self.p,compact_review=4,date_warnings=[1],scope_years=[2026],require_year=True)
        s=agent_source.Source(p)
        a=deepcopy(self.a)
        a['date_observations'][0]['refs']=['p1.image']
        next(f for f in a['findings'] if f['field']=='date')['refs']=['p1.image']
        a['information_dates']=[dict(kind='event',subject='Committee session',scope='fact',
            refs=['p1.image'],dates=[dict(value='2025-06-12',printed='2025-06-12')])]
        seen=['t1:1-2','t2:1-2','t3:1-2','p1.image']
        first=review.reading(s,a,seen)
        def exclusion(other,**change):
            return agent.outside_after_readings(agent_source.Source(dict(p,**change)),
                dict(initial=first,independent=other))
        self.assertEqual(exclusion(first),dict(date='meeting:2025-06-12'))
        for change in (dict(compact_review=3),dict(date_warnings=[1,2]),dict(scope_years=[2025])):
            self.assertIsNone(exclusion(first,**change))
        for change in (dict(conditional_period=True),dict(seen=seen[:-1]),dict(information_dates=[]),
                       dict(possible_overlap=True),dict(seen=seen[:1]+seen[2:])):
            with self.subTest(change=change):
                self.assertIsNone(exclusion(dict(first,**change)))
        for change in (dict(weekday='Wednesday'),dict(printed='2025-06-13'),dict(refs=['t1:1-2']),
                       dict(normalized='2025-06-13'),dict(function='unknown'),dict(century=True)):
            other=deepcopy(first)
            other['rows']['date']['observations'][0].update(change)
            self.assertIsNone(exclusion(other))

    def test_both_readers_confirm_a_use_limit_on_a_verified_historical_work(self):
        p=dict(self.p,compact_review=4,scope_years=[2026],require_year=True)
        a=deepcopy(self.a)
        next(f for f in a['findings'] if f['field']=='use')['value']='description_only'
        b=deepcopy(a)
        next(f for f in b['findings'] if f['field']=='decision')['value']='retain_context'
        def both(packet,left):
            defer=dict(screen_vote='review',role_type='',basis='',stamp='',printed='',heading='',
                       ref='1',reason='Check the full original',inspect=[])
            opening=[defer] if information_dates.brief(agent_source.Source(packet)) else []
            return run(packet,*opening,left,b)
        step,result=both(p,a)
        self.assertIsNone(step)
        self.assertEqual(result['state'],'skipped')
        self.assertEqual(result['scope']['date'],'meeting:2025-06-12')
        self.assertFalse(result['merge_authorized'])
        source=agent_source.Source(p)
        seen=['t1:1-2','t2:1-2','t3:1-2']
        pair=dict(initial=review.reading(source,a,seen),independent=review.reading(source,b,seen))
        self.assertEqual(agent.outside_after_readings(source,dict(pair,adjudicate={'rows':{}})),
                         dict(date='meeting:2025-06-12'))
        for packet,left in ((dict(p,scope_years=[2025]),a),(dict(p,compact_review=3),a),(p,self.a)):
            self.assertEqual(both(packet,left)[0][1],'adjudicate')

    def test_minutes_use_one_consistent_classification_rule(self):
        p=dict(self.p,compact_review=4)
        for stage in ((),(self.a,)):
            body=run(p,*stage)[0][2]
            self.assertIn('tender panel conducting a tender',body['instructions'])
            self.assertIn('planning_decision_minutes for a land-use planning body',body['instructions'])
            self.assertIn('convening body separately from the subject',body['instructions'])
            self.assertIn('THIS sitting',body['instructions'])
            self.assertNotIn('for procurement panels',body['instructions'])
            self.assertEqual(body['instructions'].count('procurement_minutes'),1)
            self.assertIn('Never splice around a date',body['instructions'])
            self.assertNotIn('Ignore optional dates',body['instructions'])

    def test_year_screen_can_request_once_then_must_submit_or_defer(self):
        follow=dict(screen_vote='review',role_type='',basis='',stamp='',printed='',heading='',
                    ref='2',reason='Check whether this is a later amendment',inspect=['t2'])
        for version in (2,3,4):
            p=dict(self.p,compact_review=version,scope_investigation=2,require_year=True,
                   excerpts={'1':'Meeting 2018-06-11','2':'Proposed amendment','3':'Conclusions'})
            first,_=run(p)
            final,_=run(p,follow)
            self.assertTrue(payload(final)['final_inspection'])
            for mode in ('standard','codex'):
                for step,limit in ((first,None),(final,0 if version==4 else None)):
                    wire=agent.wire_schema(agent.for_transport(p,step[2],mode))
                    self.assertEqual(wire['properties']['inspect'].get('maxItems'),limit)
            again,_=run(p,follow,dict(follow,inspect=[]))
            self.assertIn('required',payload(again))

    def test_no_duplicate_screen_when_both_full_readings_receive_the_same_text(self):
        for heading,screen in [('Fiscal 2019',True),('Fiscal 2019 and 2025',False),
                               ('Fiscal 2019\n'+'Details\n'*1000,False)]:
            p=dict(self.p,scope_investigation=2,require_year=True,
                   excerpts={'1':heading,'2':'Continuation','3':'Conclusions'})
            self.assertTrue(information_dates.brief(agent_source.Source(p)))
            p['compact_review']=4
            self.assertEqual(bool(information_dates.brief(agent_source.Source(p))),screen)
            if not screen:
                for stage in ('initial','independent'):
                    s=agent_source.Source(p,role=stage)
                    step,_=agent.read_role(s,stage,None,{},[],False)
                    data=payload(step)
                    self.assertEqual(set(data['results']['text']),{'t1','t2','t3'})
                    self.assertEqual(data['selected_information_years'],[2025])
                    self.assertIn('date',data['required'])
                    self.assertIn('All extracted pages are present',step[2]['instructions'])

    def test_meeting_links_can_only_name_verified_parent_options_or_search_results(self):
        p=dict(self.p,compact_review=4,meeting_index=[dict(parent='hidden',title='Session')])
        step,_=run(p)
        data=payload(step)
        self.assertIn('THIS work is an annex',step[2]['instructions'])
        def choices(d):
            schema=agent.catalogue_schema(p,'initial',d)
            return [a['properties']['value']['enum'] for a in
                    schema['properties']['findings']['items']['anyOf']
                    if 'attachment' in a['properties']['field']['enum']
                    and 'supported' in a['properties']['status']['enum']]
        self.assertEqual(choices(data),[])
        data['delivered'].append('meeting/parent-A')
        data['meeting_candidates']=[dict(parent='parent-B')]
        self.assertEqual(choices(data),[['parent-A','parent-B']])

    def test_date_recheck_recognizes_delivered_alias_only_for_failed_claim(self):
        s=agent_source.Source(self.p)
        claim=dict(kind='deadline',subject='Due',scope='fact',refs=['t1'],
                   dates=[dict(value='2025-06-12',printed='12.06.2025')])
        seen=['t1:1-2']
        self.assertEqual(review.date_repairs(s,[claim],[],seen),seen)
        self.assertEqual(review.date_repairs(s,[claim],[dict(claim,refs=seen)],seen),[])
        self.assertEqual(review.date_repairs(s,[claim],[],['t1:1-1']),[])
        self.assertEqual(review.date_repairs(s,[dict(claim,refs=['t1:2'])],[],seen),['t1:2-2'])

    def test_literal_ranges_still_need_two_anchored_endpoints_and_a_matching_reading(self):
        for text,values in [('2021–2025',('2021','2025')),('2025-2021',('2021','2025')),
                            ('8-13/4/2025',('2025-04-08','2025-04-13')),
                            ('28 – 29.2.2024',('2024-02-28','2024-02-29')),
                            ('June-July 2023',('2023-06','2023-07'))]:
            p=dict(self.p,compact_review=4)
            p['excerpts']['1']='Contract term '+text+'\nReference only'
            s=agent_source.Source(p)
            refs=['t1:1-2']
            group=dict(kind='period',subject='Contract term',scope='fact',refs=refs,
                       dates=[dict(value=v,printed=text) for v in values])
            self.assertEqual(information_dates.checked(s,[group],refs),[group])
            self.assertFalse(information_dates.checked(agent_source.Source(self.p),[group],refs))
            left=dict(information_dates=[group])
            reads=dict(initial=left,independent=dict(information_dates=[]))
            self.assertFalse(information_dates.confirmed(s,reads))
            reads['independent']=deepcopy(left)
            self.assertEqual(information_dates.confirmed(s,reads),[dict(group,independent_refs=refs)])
            for key,value in [('printed','2020-2024'),('value','2024')]:
                wrong=deepcopy(group)
                wrong['dates'][1][key]=value
                self.assertFalse(information_dates.checked(s,[wrong],refs))
            self.assertFalse(information_dates.checked(s,[dict(group,refs=['t1:2-2'])],refs))
            self.assertFalse(information_dates.checked(s,[dict(group,kind='measurement',scope='section')],refs))

    def test_shared_month_requires_full_year_and_valid_calendar(self):
        for text,a,b in [('20-23/6/19','2019-06-20','2019-06-23'),
                         ('28-29/2/2025','2025-02-28','2025-02-29'),
                         ('1-2/4/2025','2025-04-01','2025-05-02')]:
            pair=[dict(printed=text,value=d) for d in (a,b)]
            self.assertFalse(information_dates.printed_day_span(pair,[text],[]))
            self.assertFalse(information_dates.printed_day_span(pair,[],['p1.image']))

    def test_single_endpoint_needs_supported_kind_and_explicit_original_judgment(self):
        p=dict(self.p,compact_review=4)
        p['excerpts']['1']='The permit expires in 2025\nUnrelated contract from 2023'
        source=agent_source.Source(p)
        refs=['t1:1-2']
        point=dict(kind='effective',subject='permit expires',scope='fact',refs=refs,
                   dates=[dict(value='2025',printed='2025')])
        partial=dict(point,kind='period',subject='permit expires in 2025')
        candidates=[]
        self.assertEqual(information_dates.checked(source,[partial],refs,rejected=candidates),[])
        self.assertEqual(candidates,[dict(partial,kind='boundary')])
        self.assertEqual(information_dates.checked(source,[point],refs),[point])
        left=dict(information_dates=[point])
        right=dict(information_dates=[],date_candidates=candidates)
        for stages,side in [((left,right),'left'),((right,left),'right')]:
            reads=dict(zip(('initial','independent'),stages))
            pair,=information_dates.disputed(source,reads).items()
            self.assertTrue(pair[1]['single_bound'])
            self.assertFalse(information_dates.confirmed(source,reads))
            ruling=dict(pair=pair[0],heading=side,reason='The permit expiry is stated, start unknown.')
            reads['adjudicate']=dict(seen=refs,measurement_rulings=[ruling])
            self.assertEqual(information_dates.confirmed(source,reads),[dict(point,independent_refs=refs)])
            for bad in (dict(heading='right' if side=='left' else 'left'),dict(heading='unresolved'),dict(reason='')):
                reads['adjudicate']['measurement_rulings']=[dict(ruling,**bad)]
                self.assertFalse(information_dates.confirmed(source,reads))
            reads['adjudicate']=dict(seen=[],measurement_rulings=[ruling])
            self.assertFalse(information_dates.confirmed(source,reads))
        for change in (dict(kind='event'),dict(refs=['t1:1-1']),dict(dates=[dict(value='2023',printed='2023')])):
            self.assertFalse(information_dates.disputed(source,dict(
                initial=dict(information_dates=[dict(point,**change)]), independent=right)))
        for packet,g in [(self.p,partial),(p,dict(partial,subject='not in the document')),
                         (p,dict(partial,dates=point['dates']+[dict(value='2026',printed='2026')]))]:
            candidates=[]
            self.assertFalse(information_dates.checked(agent_source.Source(packet),[g],refs,rejected=candidates))
            self.assertFalse(candidates)

    def test_minutes_instructions_distinguish_current_sitting_and_mandate(self):
        for version in (3,4):
            packet=dict(self.p,compact_review=version)
            step,_=run(packet)
            for mode in ('standard','codex'):
                body=agent.for_transport(packet,step[2],mode)
                self.assertEqual('THIS sitting' in body['instructions'],version==4)
                self.assertEqual("panel's mandate" in body['instructions'],version==4)
                self.assertEqual('TWO linked endpoints' in body['instructions'],version==4)

    def test_final_ruling_restores_earlier_citations_inside_the_opening_budget(self):
        original=packet(*[(f'Section {n} evidence\n'*340) for n in range(1,12)])
        p=dict(current(original),delivery_version=2,workspace_version=2,critical_review=4,
               scope_investigation=2,date_review=2,focused_review=1)
        pending={'topic/employment':[dict(value='employment',option='subject',status='supported',
                                          refs=['t1:1-340','t2:1-340','t3:1-340'])]}
        groups={f'agent.{n+1:03}':{'adjudicate':submit(inspect=[f't{7+n}'],notes=['Check context'])}
                for n in range(3)}
        for version in (3,4):
            s=agent_source.Source(dict(p,compact_review=version))
            step,_=agent.read_role(s,'adjudicate',pending,groups,[],False)
            data=payload(step)
            self.assertEqual(data['turns_left'],1)
            kept=data['results']['text']
            self.assertIn('t9',kept)
            self.assertNotIn('t10',kept)
            self.assertLessEqual(sum(map(len,kept.values())),agent_source.MAX_CHARS*3//2)
            for page in ('1','2','3'):
                if version==4:
                    self.assertEqual(kept['t'+page],p['excerpts'][page])
                else:
                    self.assertNotIn('t'+page,kept)

    def test_automatic_type_resolution_checks_both_quoted_passages(self):
        p=dict(self.p,compact_review=4)
        p['excerpts']=dict(p['excerpts'],**{'1':'Meeting 2025-06-12\nThe committee voted to approve the proposal.'})
        ruling=submit(row('role','decision_minutes','t1',reason='Records a vote only',
                          printed='voted to approve the proposal'))
        for quote in ('','Unrelated passage','The committee voted'):
            alt=deepcopy(self.a)
            next(q for q in alt['findings'] if q['field']=='role').update(
                value='decision_minutes',printed=quote)
            step,r=run(p,self.a,alt,ruling)
            self.assertIsNone(step)
            self.assertEqual(approval.needs_type_review(r),quote!='The committee voted')
            self.assertEqual(approval.eligible(p,r),[])
            if not approval.needs_type_review(r):
                proof=r['catalogue_review']['role_resolution']
                self.assertEqual(proof['reader_printed'],quote)
                proof['reader_printed']='altered'
                self.assertTrue(approval.needs_type_review(r))
                with self.assertRaisesRegex(ValueError,'type adjudication'):
                    review.authorize(p,r)

    def test_automatic_type_resolution_requires_two_matching_original_citations(self):
        alt=deepcopy(self.a)
        next(q for q in alt['findings'] if q['field']=='role')['value']='decision_minutes'
        step,_=run(self.p,self.a,alt)
        self.assertEqual(payload(step)['required'],['role'])
        self.assertIn('role.printed',step[2]['instructions'])
        for quote,held in [('Invented excerpt',True),('',True),('Public committee record.',False)]:
            ruling=submit(row('role','decision_minutes','t1',reason='Records a result only',printed=quote))
            step,r=run(self.p,self.a,alt,ruling)
            self.assertIsNone(step)
            self.assertEqual(approval.needs_type_review(r),held)
            self.assertEqual(approval.eligible(self.p,r),[])
            if not held:
                r['catalogue_review']['role_resolution']['printed']='Altered'
                self.assertTrue(approval.needs_type_review(r))
                with self.assertRaisesRegex(ValueError,'type adjudication'):
                    approval.eligible(self.p,r)

    def test_no_third_vote_without_a_supported_use_offer(self):
        a=deepcopy(self.a)
        use=next(v for v in a['findings'] if v['field']=='use')
        use.update(status='ambiguous',value='',reason='Unclear scope of a reservation.')
        p=dict(self.p,compact_review=4)
        self.assertEqual(run(p,a)[0][1],'independent')
        self.assertEqual(run(p,a,self.a)[0][1],'adjudicate')
        self.assertEqual(run(self.p,a,a)[0][1],'adjudicate')
        step,r=run(p,a,a)
        self.assertIsNone(step)
        self.assertEqual(r['state'],'held')
        self.assertTrue(r['issues'][0].startswith('Neither reader established use'))
        self.assertFalse(r['merge_authorized'])
        self.assertFalse(r['gates']['archive']['eligible'])
        self.assertEqual(len(r['inspections']),2)

    def test_unresolved_date_stays_held_but_absence_needs_no_title_vote(self):
        a=deepcopy(self.a)
        a['date_observations']=[]
        day=next(v for v in a['findings'] if v['field']=='date')
        day.update(status='absent',value='',printed='',reason='No day found.')
        next(v for v in a['findings'] if v['field']=='use')['value']='description_only'
        p=dict(self.p,compact_review=4,meeting_index=[dict(id=1)])
        self.assertEqual(run(dict(p,compact_review=3),a,a)[0][1],'adjudicate')
        self.assertEqual(run(p,a)[0][1],'independent')
        step,r=run(p,a,a)
        self.assertIsNone(step)
        self.assertTrue(r['scope']['insufficient_dates'])
        self.assertFalse(r['scope']['date'])
        self.assertFalse(r['merge_authorized'])
        self.assertEqual(run(p,a,self.a)[0][1],'adjudicate')
        day.update(status='ambiguous',reason='Century unresolved')
        step,r=run(p,a,a)
        self.assertIsNone(step)
        self.assertEqual(r['state'],'held')
        self.assertIn('unresolved date',r['issues'][0])
        self.assertFalse(r['gates']['archive']['eligible'])
        s=agent_source.Source(p)
        self.assertIsNone(review.missing_offer(s,r['readings'],{'a-b':{}},date_gap='Check time'))
        self.assertIsNone(review.missing_offer(s,r['readings'],{}))
        for key in ('meeting_candidates','register_date','date_warnings'):
            protected=agent_source.Source(p)
            protected.p=dict(p,**{key:[1]})
            self.assertIsNone(review.missing_offer(protected,r['readings'],{},date_gap='Check time'))
