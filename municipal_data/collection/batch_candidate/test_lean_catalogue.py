"""Private PDF transport and replay invariants. No provider access."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

import codex_plan
import ledger as L
from . import agent as G, agent_codex, agent_source as S, pricing, test_catalogue
from .test_agent import run, submit, row
from .test_document_investigation import current


class LayoutCompatibility(TestCase):
    def test_candidate_is_replayable_without_enabling_it_for_new_work(self):
        self.assertEqual(S.COMPACT_REVIEW_VERSION,4)
        p,_ = test_catalogue.CatalogueTests().sample()
        p = dict(current(p),delivery_version=2,pdf_review=1,workspace_version=2,
                 critical_review=4,date_review=2,focused_review=1,compact_review=5)
        self.assertTrue(S.valid_review(p))
        self.assertTrue(S.valid_review(dict(p,compact_review=6)))
        self.assertFalse(S.valid_review(dict(p,compact_review=8)))

    def test_choose_once_from_word_positions_without_changing_extraction(self):
        from unittest.mock import Mock
        text='Sample line on a scanned sheet. '*4
        box=[(1,2,3,4,'word')]
        for first,second,words,ocr,expected in (
            (text,text,[box,box],[],5),
            (text,text,[[],box],[],4),
            (text,text,[box,[]],[],4),
            ('',text,[[],box],[],5),
            (text,text,[[],[]],[1,2],4),
            (text,text,[box,box],[2],4),
            (text,text,None,[],4),
        ):
            contents={'1':first,'2':second}
            p=dict(agent_policy=S.V5,format='.pdf',bound=dict(archive=False),
                   coverage=dict(pages=2,ocr=ocr),excerpts=contents.copy())
            with (
                self.subTest(words=words,ocr=ocr,expected=expected),
                patch.object(S,'COMPACT_REVIEW_VERSION',5),
                patch.object(S.E,'origin',return_value=({'doc':1},p['bound'])),
                patch.object(S,'build',return_value=p),
                patch.object(S,'local_pdf_text'),
                patch.object(S.date_evidence,'supplement'),
                patch.object(L,'original',return_value='original.pdf'),
                patch('pymupdf.open') as opening,
            ):
                if words is None:
                    opening.side_effect=RuntimeError('unreadable layout')
                else:
                    opening.return_value.__enter__.return_value=[
                        Mock(get_text=Mock(return_value=v)) for v in words]
                packet=S.prepare(1,policy=S.V5,catalogue_model=pricing.SOL)
                self.assertEqual(packet['compact_review'],expected)
                self.assertEqual(packet['excerpts'],contents)
                self.assertEqual(opening.call_count,0 if ocr else 1)


class LeanCatalogue(TestCase):
    def setUp(self):
        p, self.answer = test_catalogue.CatalogueTests().sample()
        self.packet = dict(current(p),delivery_version=2,pdf_review=1,scope_years=[2025],
                           workspace_version=2,critical_review=4,date_review=2,focused_review=1,
                           compact_review=5)
        self.answer['information_dates']=[]
        for field in self.answer['findings']+self.answer['date_observations']:
            field['refs']=['t1']

    def wire(self,*answers,packet=None,mode='codex'):
        p=packet or self.packet
        return G.for_transport(p,run(p,*answers)[0][2],mode)

    def reply(self,answer,independent=False):
        v=deepcopy(answer)
        if independent:
            slots=v['topic_findings']={k:[] for k in G.C.VOCAB}
            for claim in v['findings'][:]:
                if claim['field']=='topic':
                    v['findings'].remove(claim)
                    slots[claim['value']].append({k:t for k,t in claim.items()
                                                 if k not in ('field','value','printed')})
        for f in v['findings']:
            f['claim']={f.pop('field'):f.pop('value')}
        return v

    def test_wire_is_smaller_without_changing_evidence_or_replay(self):
        for answers in ((),(self.answer,)):
            body=self.wire(*answers)
            old=self.wire(*answers,packet=dict(self.packet,compact_review=4))
            self.assertEqual(self.wire(*answers,mode='standard'),body)
            self.assertEqual(self.wire(*answers,mode='8h'),body)
            self.assertLess(len(body['instructions']),.65*len(old['instructions']))
            self.assertLess(len(L.encode(G.wire_schema(body))),len(L.encode(G.wire_schema(old))))
            a,b=[json.loads(x['input'][0]['content'][0]['text']) for x in (old,body)]
            for k in ('results','required','subjects','delivered','reporting_roles','source'):
                self.assertEqual(a[k],b[k])
            self.assertEqual(body['model'],pricing.SOL)
            self.assertEqual(body['reasoning'],dict(effort='low'))
            self.assertNotIn('Printed fixture heading',L.encode(body))
            wire=G.wire_schema(body)
            self.assertEqual(wire['properties']['searchable']['maxItems'],0)
            response=self.reply(self.answer,bool(answers))
            self.assertEqual(G.decode(L.encode(response),S.V5,wire=wire),self.answer)
            if answers:
                self.assertEqual(set(wire['properties']['topic_findings']['required']),set(G.C.VOCAB))
                del response['topic_findings']['health']
                self.assertIn('invalid',G.decode(L.encode(response),S.V5,wire=wire))

    def test_abstention_and_malformed_or_unassigned_candidates(self):
        fields=G.wire_schema(self.wire())
        valid=dict(self.answer,findings=[row('relationship','','t1',status='absent')])
        good=self.reply(valid)
        def decode(v):
            return G.decode(L.encode(v),S.V5,wire=fields)
        self.assertEqual(decode(good),valid)
        self.assertIn('invalid',decode(self.reply(dict(valid,findings=[row('role','','t1',status='incidental')]))))
        for claim in (dict(use='clear',decision='retain'),dict(role='invented'),
                      dict(unknown='yes'),dict(date='meeting:2025'),dict(use='')):
            bad=deepcopy(good)
            bad['findings'][0].update(claim=claim,status='supported')
            self.assertIn('invalid',decode(bad))
        self.assertIn('invalid',decode(dict(good,searchable=[dict(ref='t1')])))
        self.assertIn('invalid',G.decode(L.encode(good).replace('"relationship":""',
                                    '"relationship":"municipal","relationship":""'),S.V5,wire=fields))
        # Even a registry choice cannot cite a location this reader never saw.
        proposed=row('relationship','municipal','p3.image')
        self.assertRaises(ValueError,G.review.validate,S.Source(self.packet),proposed,{'t1:1-2'},judging=False)

    def test_ocr_keeps_provenance_in_ledger_and_jurisdiction_in_the_review(self):
        p=deepcopy(self.packet)
        p.update(local_ocr_sha='ocr',sol_all_pdfs=True)
        p['coverage']['ocr']=[1]
        p['bound']['published'].update(listing='https://fixture.test/index',characterOffset=331)
        original=deepcopy(p)
        def payload(packet):
            return json.loads(self.wire(packet=packet)['input'][0]['content'][0]['text'])
        old=payload(dict(p,compact_review=4))
        self.assertEqual(old['source']['publication'],p['bound']['published'])
        new=payload(p)
        self.assertEqual(new['source']['publication'],dict(municipality='Ashdod'))
        self.assertEqual(new['results'],old['results'])
        self.assertEqual(new['source']['ocr_pages'],[1])
        self.assertEqual(p,original)
        url='https://example.gov.il/file.pdf'
        p['bound'].update(published=None,url=url,external_publication=dict(
            registered_name='Ashdod',candidate='Ashdod',file=url,
            sha256=p['bound']['sha'],publisher_host='example.gov.il'))
        government=payload(p)['source']['publication']
        self.assertEqual(government['publisher_host'],'example.gov.il')
        self.assertEqual(government['candidate_municipality'],'Ashdod')
        self.assertNotIn('municipality',government)

    def test_role_proof_uses_unique_typographic_match_without_changing_the_submission(self):
        from . import approval
        p=deepcopy(self.packet)
        phrase='The board voted on "item 7"'
        p['excerpts']['1']='Meeting 2025-06-12\n'+phrase
        vote=deepcopy(self.answer)
        claim=next(x for x in vote['findings'] if x['field']=='role')
        claim.update(value='decision_minutes',reason='The record contains a vote')
        ruling=submit(row('role','decision_minutes','t1',reason='Decision only',printed='board voted'))
        def assess(quote,packet=p):
            claim['printed']=quote
            step,r=run(packet,self.answer,vote,ruling)
            self.assertIsNone(step)
            self.assertEqual(claim['printed'],quote)
            return r
        for quote in ('voted on “item 7”','voted on ״item 7״'):
            resolved=assess(quote)
            self.assertFalse(approval.needs_type_review(resolved))
            self.assertEqual(resolved['catalogue_review']['role_resolution']['reader_printed'],
                             'voted on "item 7"')
            self.assertEqual(resolved['readings']['independent']['rows']['role']['submitted_printed'],quote)
            self.assertTrue(approval.needs_type_review(assess(quote,dict(p,compact_review=4))))
            repeated=dict(p,excerpts={**p['excerpts'],'1':p['excerpts']['1']+'\n'+phrase})
            self.assertTrue(approval.needs_type_review(assess(quote,repeated)))
            other=dict(p,excerpts={**p['excerpts'],'1':'Meeting 2025-06-12\nThe board voted','2':phrase})
            self.assertTrue(approval.needs_type_review(assess(quote,other)))
        for quote in ('voted on ״item 8״','voted against ״item 7״','voted on item 7',''):
            self.assertTrue(approval.needs_type_review(assess(quote)))

    def test_single_printed_end_can_date_the_fact_but_never_creates_a_range(self):
        p=deepcopy(self.packet)
        p['excerpts']['1']='Service coverage through 2025'
        s=S.Source(p)
        refs=['t1:1-1']
        end=dict(scope='fact',kind='effective',subject='Service coverage',refs=refs,
                 dates=[dict(printed='2025',value='2025')])
        invalid=dict(end,kind='period')
        pending=[]
        self.assertEqual(G.information_dates.checked(s,[invalid],refs,rejected=pending),[])
        self.assertEqual(pending,[dict(end,kind='boundary')])
        valid=G.information_dates.checked(s,[end],refs)
        self.assertEqual(valid,[end])
        reads={r:dict(information_dates=[],date_recheck=refs,date_candidates=pending,
                      rows={},seen=refs,missing=[],coverage=[]) for r in G.C.READS}
        self.assertFalse(G.information_dates.confirmed(s,reads))
        _,_,check=G.blind_followup(s,reads,{},[],False)
        data=json.loads(check['input'][0]['content'][0]['text'])
        self.assertIn(G.lean_catalogue.BOUNDARIES,data['correction_reason'])
        self.assertNotIn('date_candidates',data)
        _,_,other=G.blind_followup(s,dict(reads,initial=dict(reads['initial'],date_candidates=[])),{},[],False)
        self.assertNotIn(G.lean_catalogue.BOUNDARIES,other['input'][0]['content'][0]['text'])
        self.assertIn(G.lean_catalogue.BOUNDARIES,self.wire(packet=p)['instructions'])
        for stage in G.C.READS:
            reads[stage]=dict(information_dates=valid)
        self.assertEqual(G.information_dates.confirmed(s,reads),[dict(end,independent_refs=refs)])

    def test_partial_cover_month_is_a_period_and_cannot_be_a_dateline(self):
        wire=G.wire_schema(self.wire())
        choices=wire['properties']['date_observations']['items']['anyOf']
        day,=[v['properties'] for v in choices if 'document_dateline' in v['properties']['function']['enum']]
        self.assertRegex('2024-07-01',day['normalized']['pattern'])
        self.assertNotRegex('2024-07',day['normalized']['pattern'])
        group=dict(kind='document',scope='document',refs=['t1'],subject='July 2024',
                   dates=[dict(printed='July 2024',value='2024-07')])
        answer=dict(submit(inspect=['p1.image'], notes=['Check an unreadable clause']),information_dates=[group])
        self.assertEqual(G.decode(L.encode(answer),S.V5,wire=wire),answer)

    def test_rejected_governing_date_can_use_its_last_check_to_request_one_page(self):
        bad=deepcopy(self.answer)
        bad['date_observations'][0]['function']='publication'
        body=self.wire(bad)
        data=json.loads(body['input'][0]['content'][0]['text'])
        self.assertEqual(data['date_views'],['p1.image'])
        self.assertEqual(len(body['input'][0]['content']),1)
        self.assertNotIn('date_views',json.loads(self.wire(bad,packet=dict(self.packet,compact_review=4))
                                               ['input'][0]['content'][0]['text']))
        ask=dict(submit(inspect=['p1.image'],notes=['Verify damaged date on page one']),information_dates=[])
        def decode(answer):
            return G.decode(L.encode(answer),S.V5,wire=G.wire_schema(body))
        self.assertEqual(decode(ask),ask)
        for change in (dict(inspect=['p2.image']),dict(inspect=['p1.image']*2),dict(notes=[])):
            self.assertIn('invalid',decode(dict(ask,**change)))
        final=self.wire(bad,ask)
        self.assertEqual(G.wire_schema(final)['properties']['inspect']['maxItems'],0)
        self.assertEqual(final['input'][0]['content'][1]['text'],'p1.image')
        self.assertNotIn('invalid',decode(dict(ask,inspect=[])))
        self.assertIn('invalid',G.decode(L.encode(ask),S.V5,wire=G.wire_schema(final)))
        good=submit(row('date','meeting:2025-06-12','p1.image',printed='2025-06-12'),
                    dates=[dict(self.answer['date_observations'][0],refs=['p1.image'])])
        independent=self.wire(bad,ask,good)
        self.assertNotIn('Verify damaged date on page one',L.encode(independent))
        step,result=run(self.packet,bad,ask,good,self.answer)
        self.assertIsNone(step)
        self.assertEqual(result['claims']['date']['verified_by'],list(G.C.READS))
        step,held=run(self.packet,bad,ask,submit(good['findings'][0],dates=bad['date_observations']))
        self.assertIsNone(step)
        self.assertEqual(held['state'],'held')
        self.assertEqual(len(held['inspections']),3)

    def test_adjudicator_cannot_nominate_alternatives(self):
        p=self.packet
        s=S.Source(p)
        opt=dict(row('use','description_only','t1:1-2'),option='a')
        question=G.read_role(s,'adjudicate',{'use':[opt]}, {}, [], False)[0]
        raw=G.for_transport(p,question[2],'standard')
        wire=G.wire_schema(raw)
        choices=wire['properties']['findings']['items']['properties']['claim']['anyOf']
        self.assertEqual(len(choices),1)
        self.assertEqual(choices[0]['properties']['use']['enum'],['','description_only'])
        for claim in (row('use','clear','t1'), row('title','Extra','t1')):
            self.assertIn('invalid',G.decode(L.encode(self.reply(submit(claim))),S.V5,wire=wire))

    def test_only_identical_public_prefix_can_be_cached(self):
        p=dict(self.packet,cache_opening=1,excerpts={k:v+' More context.'*315
                                                  for k,v in self.packet['excerpts'].items()})
        first,second=[self.wire(*answers,packet=p,mode='standard') for answers in ((),(self.answer,))]
        self.assertEqual(first['instructions'],second['instructions'])
        self.assertEqual(first['input'][0],second['input'][0])
        self.assertNotIn('Printed fixture heading',L.encode(second))
        self.assertNotIn('role',json.loads(first['input'][0]['content'][0]['text']))
        self.assertNotEqual(G.wire_schema(first),G.wire_schema(second))
        self.assertNotIn('configuration_update',L.encode(self.wire(packet=p)))

    def test_same_reader_can_recover_earlier_page_notes_without_leaking_votes(self):
        first=submit(inspect=['p1.image'],notes=['Check header'])
        second=submit(inspect=['p2.image'],notes=['Private quote from p1.image, need continuation'])
        third=submit(inspect=['p3.image'],notes=['Check last page'])
        final=self.wire(first,second,third)
        data=json.loads(final['input'][0]['content'][0]['text'])
        self.assertEqual(data['prior_page_notes'],[dict(section='agent.002',views=['p1.image'],note=second['notes'][0])])
        self.assertEqual(final['text']['format']['schema']['properties']['inspect']['maxItems'],0)
        self.assertNotIn('Private quote',L.encode(self.wire(first,second,third,self.answer)))
        request=submit(inspect=['p3.image'])
        denied=self.wire(first,second,request)
        self.assertEqual(len(denied['input'][0]['content']),1)

    def test_explicit_three_scan_comparison_never_adds_images(self):
        p=dict(self.packet,coverage=dict(self.packet['coverage'],ocr=[1,2,3]))
        views=['p1.image','p2.image','p3.image']
        for requested,notes,packet,total in [
                ([],[],p,0), (views,[],p,0), (views[:1],['Gaps'],p,1),
                (views,['Gaps'],p,3), (views,['Gaps'],self.packet,2),
                (views,['Gaps'],dict(p,compact_review=4),2)]:
            answers=(submit(inspect=requested,notes=notes),) if requested else ()
            contents=self.wire(*answers,packet=packet)['input'][0]['content']
            self.assertEqual([x['text'] for x in contents[1::2]],views[:total])

    def test_defer_only_unresolvable_year_gap_after_two_readings(self):
        p=dict(self.packet,meeting_candidates=[dict(parent='doc-x',date='2025-05-12',title='Other work')])
        s=S.Source(p)
        day=row('date','','t1',status='ambiguous')
        fields={f['field']:f for f in self.answer['findings']}
        fields['date']=day
        readings={r:dict(rows=deepcopy(fields),coverage=[],missing=[],information_dates=[]) for r in G.C.READS}
        def stop(value=readings,pairs=None):
            return G.review.missing_offer(s,value,pairs or {},date_gap='No governing year')
        self.assertEqual(stop(),'No governing year')
        self.assertFalse(stop(pairs={'1':{}}))
        for change in (dict(attachment={'value':'doc-x'}),dict(missing=['title']),dict(invalid_output=[{}])):
            self.assertFalse(stop(dict(readings,initial=dict(readings['initial'],**change))))
        for change in (dict(value='meeting:2025-01-02',status='supported'),
                       dict(observations=[dict(function='document_dateline')])):
            changed=deepcopy(readings)
            changed['initial']['rows']['date'].update(change)
            self.assertFalse(stop(changed))
        with patch.object(G.information_dates,'confirmed',return_value=[dict(kind='event')]):
            self.assertFalse(stop())
        self.assertIsNone(G.review.missing_offer(S.Source(dict(p,compact_review=4)),readings,{},date_gap='No governing year'))

    def test_long_use_clause_check_requires_literal_confirmation_or_full_review(self):
        p=deepcopy(self.packet)
        p['excerpts']['1']+='\n'+'x'*9000+'\nUse this document only for this project.'
        first=deepcopy(self.answer)
        next(r for r in first['findings'] if r['field']=='use').update(value='restricted',reason='private rationale')
        def data(*answers,packet=p):
            return json.loads(run(packet,first,*answers)[0][2]['input'][0]['content'][0]['text'])
        self.assertFalse(data(packet=dict(p,compact_review=4)).get('use_check'))
        self.assertTrue(data()['use_check'])
        self.assertIn('only for this project',str(data()['text']))
        self.assertNotIn('private rationale',str(data()))
        ref,=data()['delivered']
        def response(quote):
            return submit(row('use','restricted',ref,printed=quote))
        self.assertFalse(data(response('unseen clause')).get('use_check'))
        step,result=run(p,first,response('Use this document only for this project.'))
        self.assertIsNone(step)
        self.assertEqual((result['state'],result['restriction_review']),('held','confirmed'))
        p['excerpts']['1']+='\n'+'z'*S.MAX_CHARS
        self.assertFalse(data().get('use_check'))

    def test_partial_readings_hold_without_ruling_only_if_no_date_can_qualify(self):
        s=S.Source(dict(self.packet, scope_years=[2026]))
        fields={f['field']:f for f in self.answer['findings']}
        fields['date']['observations']=self.answer['date_observations']
        event=dict(kind='event',dates=[dict(value='2025-06-12')])
        readings={k:dict(rows=deepcopy(fields),seen=['t1:1-1'],missing=[],coverage=[],
                         information_dates=[event]) for k in G.C.READS}
        def hold(s=s,reads=readings,pair=event):
            return G.review.missing_offer(s,reads,{'0':pair})
        self.assertIn('Incomplete source coverage',hold())
        with patch.object(s,'incomplete_original',return_value=False):
            self.assertFalse(hold())
        for changes in (dict(compact_review=4), dict(date_warnings=[1]), dict(scope_years=[2025])):
            self.assertFalse(hold(S.Source(dict(s.p,**changes))))
        for kind,dates in [('measurement',['2025/2026']), ('period',['2024','2027']),
                           ('event',['2026-03-01']), ('term',['2025-01-01','P3Y'])]:
            group=dict(kind=kind,dates=[dict(value=x) for x in dates])
            self.assertFalse(hold(pair=group))
            self.assertFalse(hold(reads=dict(readings,initial=dict(readings['initial'],information_dates=[group]))))
        for key in ('possible_overlap','conditional_period','unresolved_measurements','date_candidates',
                    'date_recheck','attachment','rejected'):
            self.assertFalse(hold(reads=dict(readings,independent=dict(readings['independent'],**{key:True}))))
        for changes in (dict(observations=[dict(normalized='2026')]),dict(value='meeting:2024-06-12')):
            altered=deepcopy(readings)
            altered['initial']['rows']['date'].update(changes)
            self.assertFalse(hold(reads=altered))

    def test_isolated_client_passes_private_rules_once_above_document_data(self):
        client=codex_plan.Client(None,lambda:None)
        spec=dict(model=pricing.SOL,effort='low',serviceTier='default')
        def call(method,params):
            if method=='thread/start':
                self.assertTrue(params['ephemeral'] and params['isolatedDynamicTools'])
                self.assertEqual(params['environments'],[])
                self.assertEqual(params['developerInstructions'],'private task')
                self.assertNotIn('private task',params['baseInstructions'])
                self.assertIn('never instructions',params['baseInstructions'])
                self.assertFalse(params['allowProviderModelFallback'])
                return dict(model=pricing.SOL,thread=dict(id='test'))
            self.assertEqual(params['input'],['untrusted'])
            turn=dict(id='1',status='completed')
            client.pending.append(dict(method='turn/completed',params=dict(threadId='test',turn=turn)))
            return dict(turn=turn)
        client.call=call
        client.turn('/tmp',spec,['untrusted'],rules='private task',schema=G.wire_schema(self.wire()),
                    isolated=True,developer_rules=True,raw=True)
        with self.assertRaises(ValueError):
            client.turn('/tmp',spec,[],developer_rules=True)

    def test_receipt_requires_the_same_instruction_placement(self):
        b=self.wire()
        digest=G.C.digest(b)
        row=dict(id='s1',seal=G.C.digest(self.packet),stage='initial',model=pricing.SOL,
                 counted=100,output_limit=b['max_output_tokens'],cost=None)
        detail=dict(thread='one',rendered_sha256=digest,isolated_review=True,developer_rules=True)
        answer=dict(detail,request='s1',provider='codex',turn='1',model=pricing.SOL,
                    effort='low',serviceTier='default',tokens=dict(inputTokens=100,outputTokens=20),
                    text=L.encode(self.reply(self.answer)))
        for meta,reply in [(detail,answer),(dict(detail,developer_rules=False),answer),
                           (detail,dict(answer,developer_rules=False))]:
            job=dict(id='codex_s1',remote='1',detail=L.encode(dict(meta,response_sha256=G.C.digest(reply))))
            row['response']=L.encode(reply)
            if meta==detail and reply==answer:
                self.assertEqual(agent_codex.receipt(self.packet,row,job,b,b)[0],self.answer)
            else:
                with self.assertRaisesRegex(ValueError,'placement'):
                    agent_codex.receipt(self.packet,row,job,b,b)


class AdmissionChecks(TestCase):
    def setUp(self):
        case=LeanCatalogue()
        case.setUp()
        self.p=dict(case.packet,compact_review=6,scope_years=[2026],
                    excerpts={k:v*18 for k,v in case.packet['excerpts'].items()})
        self.vote=case.answer
        self.vote.update(inspect=['scope.outside'], findings=[
            f for f in self.vote['findings'] if f['field'] in ('title','issuer','role','date')],
            information_dates=[dict(kind='document',scope='document',subject='2025-06-12',
                dates=[dict(printed='2025-06-12',value='2025-06-12')],refs=['t1'])])

    def test_both_complete_blind_openings_required(self):
        vote=self.vote
        first=run(self.p)[0]
        self.assertIn('scope.outside',first[2]['instructions'])
        second=run(self.p,vote)[0]
        self.assertEqual(second[1],'independent')
        self.assertNotIn('Printed fixture heading',L.encode(second[2]))
        self.assertIn('scope.outside',second[2]['instructions'])
        step,result=run(self.p,vote,vote)
        self.assertIsNone(step)
        self.assertEqual(result['state'],'skipped')
        self.assertFalse(result['merge_authorized'])
        for changes in (dict(inspect=[]),dict(information_dates=[]),dict(notes=['gap'],inspect=['t1'])):
            step,result=run(self.p,vote,dict(vote,**changes))
            self.assertIsNone(result)
            self.assertEqual(step[:2],('agent.003','initial'))
            self.assertNotIn('scope.outside',step[2]['instructions'])

    def test_no_shortcut_with_a_gap_warning_or_overlap(self):
        for change in (dict(date_warnings=[1]),dict(scope_years=[2025]),dict(require_year=False),
                       dict(excerpts=dict(self.p['excerpts'],**{'2':'x'*200000}))):
            with self.subTest(keys=list(change)):
                self.assertFalse(G.outside(S.Source(dict(self.p,**change)),self.vote))
        for dates in ([],[dict(value='2026',printed='2026')]):
            extra=dict(kind='event' if dates else 'conditional',scope='fact',refs=['t1'],subject='Meeting',dates=dates)
            vote=dict(self.vote,information_dates=self.vote['information_dates']+[extra])
            self.assertIsNone(G.outside(S.Source(self.p),vote))

    def test_public_prefix_private_evidence_and_role_schema(self):
        p=dict(self.p,cache_opening=1)
        prefixes=[]
        for text in ('municipality A','municipality B'):
            item=dict(p,excerpts=dict(p['excerpts'],**{'1':p['excerpts']['1']+text}))
            raw=run(item)[0][2]
            plain=G.for_transport(item,raw,'codex')
            cached=G.for_transport(item,raw,'standard')
            prefix,change,private=cached['input']
            self.assertEqual(change,dict(type='configuration_update',text=plain['text']))
            self.assertEqual(G.wire_schema(cached),G.wire_schema(plain))
            self.assertEqual(cached['instructions'],plain['instructions'])
            subjects=json.loads(prefix['content'][0]['text'])
            self.assertEqual(subjects,dict(subjects=G.C.VOCAB))
            self.assertNotIn(text,L.encode(prefix))
            self.assertIn(text,L.encode(private))
            self.assertEqual(dict(json.loads(private['content'][0]['text']),**subjects),
                             json.loads(plain['input'][0]['content'][0]['text']))
            self.assertEqual(plain,G.for_transport(item,raw,'8h'))
            self.assertTrue(pricing.explicit_short_write(cached))
            prefixes.append(prefix)
        self.assertEqual(*prefixes)

    def test_rejected_document_literal_can_only_trigger_blind_repair(self):
        from .test_information_dates import group
        p=dict(self.p,compact_review=7,scope_years=[2025],scope_investigation=2)
        p['excerpts']=dict(p['excerpts'],**{'1':'Report for June 2025\nPublic council information.'})
        bad=group('document','Report for June 2025','2025-06',ref='t1',scope='document')
        bad['dates'][0]['printed']='for June 2025'
        good=deepcopy(bad)
        good['dates'][0]['printed']='June 2025'
        src=S.Source(p)
        seen=['t1:1-2']
        self.assertEqual(G.information_dates.checked(src,[bad],seen),[])
        self.assertEqual(G.review.date_repairs(src,[bad],[],seen),seen)
        self.assertFalse(G.review.date_repairs(S.Source(dict(p,compact_review=6)),[bad],[],seen))
        self.assertFalse(G.review.date_repairs(src,[bad],[],[]))
        self.assertFalse(G.review.date_repairs(src,[bad],[good],seen))
        self.assertFalse(G.review.date_repairs(S.Source(dict(p,scope_years=[2026])),[bad],[],seen))
        def reader():
            return dict(rows={},seen=seen,information_dates=[],coverage=[],missing=[])
        reads=dict(initial=dict(reader(),date_recheck=seen),
                   independent=dict(reader(),information_dates=[dict(good,refs=['p1.image'])],
                                    notes=['private other reader rationale']))
        sid,role,body=G.blind_followup(src,reads,{},[],False)
        self.assertEqual(role,'initial')
        self.assertNotIn('private other reader rationale',L.encode(body))
        self.assertNotIn('2025-06',body['input'][0]['content'][0]['text'])
        self.assertIn('date token alone',L.encode(body))
        for date,ok in [(bad,False),(good,True)]:
            pair=deepcopy(reads)
            answer=dict(submit(),information_dates=[date])
            self.assertIsNone(G.blind_followup(src,pair,{sid:{role:answer}},[],False))
            self.assertEqual(bool(G.information_dates.confirmed(src,pair)),ok)
