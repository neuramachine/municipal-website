"""Offline routing and evidence continuity. No provider requests or archive writes."""
import json
from copy import deepcopy
from unittest import TestCase

import ledger as L
from . import agent, agent_source as S, approval, information_dates as dates
from .test_agent import packet, reading, submit, judge, run
from .test_information_dates import group


def units(*texts):
    p=packet(*texts)
    p.update(format='.xlsx',literal_cells=True,workspace_version=S.WORKSPACE_VERSION,
             information_dates=6,review_format=2,date_review=2,scope_years=[2024],
             require_year=True,meeting_index=[])
    p['coverage']['pages']=0
    return p


def payload(step):
    return json.loads(step[2]['input'][0]['content'][0]['text'])


def submission(*facts,final=False):
    result=judge() if final else reading(role='budget',day='reporting:2023',title='Annual budget')
    for r in result['findings']+result['date_observations']:
        r['refs']=['t1:1-2']
    if not final:
        result['date_observations'][0]['printed']='2023'
        result['information_dates']=[group('document','Annual budget','2023',ref='t1:1-2',scope='document'),*facts]
    return result


class Workspace(TestCase):
    def test_paragraphs_are_addresses_and_print_coverage_stays_mandatory(self):
        p=units('',*[f'paragraph {n}' for n in range(100)])
        p.update(format='.docx',focused_review=1)
        del p['literal_cells']
        p['coverage']['pages']=8
        p['images']={f'p{i}.image':dict(page=i) for i in range(1,9)}
        self.assertEqual(agent.opening(S.Source(p),None),['p1.image'])
        p.update(unit_delivery=1)
        s=S.Source(p)
        for role in agent.C.READS:
            first,_=agent.read_role(s,role,None,{},[],False)
            data=payload(first)
            self.assertFalse(data.get('all_units_supplied'))
            self.assertFalse(data['results']['text'])
            self.assertNotIn('t1:1-0',data['delivered'])
            self.assertEqual(data['missing_coverage'],['p7.image','p8.image'])
            answer=submit(inspect=['coverage.next','t2:1-100','t2'])
            second,_=agent.read_role(s,role,None,{'agent.001':{role:answer}},[],False)
            data=payload(second)
            self.assertEqual(data['missing_coverage'],[])
            self.assertTrue(data['all_units_supplied'])
            self.assertEqual(data['results']['text']['t101:1-1'],[['t101:1','paragraph 99']])
            self.assertFalse(data['results']['errors'])
            self.assertEqual(len(data['results']['text']),100)
            self.assertNotIn('t2:1-100',data['delivered'])
            with self.assertRaises(ValueError):
                s.evidence(['p1.image','t2:1-100'],set(data['delivered']))
            with self.assertRaises(ValueError):
                s.evidence(['p9.image','t2:1-1'],set(data['delivered']))
        self.assertEqual(s.open(['t1'])[0]['text'],{})
        self.assertTrue(s.open(['t1'])[0]['errors'])
        cited=agent.opening(s,{'title':[dict(refs=['p8.image','t7:1-1'])]})
        self.assertEqual(cited,['p8.image','t7:1-1'])

    def test_large_static_text_fits_only_inside_the_document_allowance(self):
        p=units(*['One line of figures\n'*400]*4)
        self.assertFalse(S.Source(p).compact_units())
        p.update(unit_delivery=1)
        s=S.Source(p)
        output,views=s.open(agent.opening(s,None))
        self.assertEqual(len(output['text']),4)
        self.assertFalse(s.required(output['text']))
        self.assertFalse(views)
        self.assertNotIn('remaining',output)
        large=S.Source(dict(units('a'*S.DOCUMENT_CHARS+'b'),unit_delivery=1))
        self.assertFalse(large.compact_units())
        self.assertTrue(large.open(agent.opening(large,None))[0]['remaining'])
        with self.assertRaisesRegex(ValueError,'Unknown text unit'):
            S.Source(dict(p,unit_delivery=2))

    def test_mixed_coverage_and_range(self):
        p=units(*['Title\nDate\n']*13)
        p.update(focused_review=1)
        p['coverage']['pages']=13
        p['images']={f'p{i}.image':dict(page=i) for i in range(1,14)}
        for role in ('initial','independent'):
            first=submit(inspect=['coverage.next','t1:1-2'])
            step,_=agent.read_role(S.Source(p),role,None,{'agent.001':{role:first}},[],False)
            results=payload(step)['results']
            self.assertFalse(results['errors'])
            self.assertIn('t1:1-2',results['text'])
            self.assertIn('p7.image',payload(step)['delivered'])

    def setUp(self):
        self.p=units('Annual budget 2023\nCouncil employment allocations','Multi-year funding\n2023 2024',
                     'Hiring plan\n2023\t2024\nTown staff\t3\t4\n')
        self.fact=group('measurement','Hiring plan','2023','2024',ref='t3:1-2')
        self.a=submission(self.fact)
        self.a['notes']=['private first assessment']

    def test_compact_three_readings_without_shared_votes(self):
        for turns,role in [((), 'initial'),((self.a,), 'independent'),((self.a,self.a),'adjudicate')]:
            step,_=run(self.p,*turns)
            self.assertEqual(step[1],role)
            d=payload(step)
            self.assertNotIn('private first assessment',L.encode(d))
            self.assertEqual(d['missing_coverage'],[])
            self.assertTrue(d['all_units_supplied'])
            self.assertEqual(d['delivered'],['t1:1-2','t2:1-2','t3:1-3'])
            self.assertEqual(len(step[2]['input'][0]['content']),1)
            self.assertNotIn('Each call is stateless',step[2]['instructions'])
            for mode in ('standard','codex'):
                self.assertEqual(agent.for_transport(self.p,step[2],mode)['input'],step[2]['input'])
        step,r=run(self.p,self.a,self.a,submission(final=True))
        self.assertIsNone(step)
        self.assertEqual(r['state'],'pending_approval',r['issues'])
        approval.check_years(r,{2024})
        self.assertEqual(len(r['inspections']),3)

    def test_legacy_packet_unchanged(self):
        old=dict(self.p)
        del old['workspace_version']
        step,_=run(old)
        self.assertEqual(payload(step)['delivered'],['t1:1-2'])
        self.assertNotIn('all_units_supplied',payload(step))
        for invalid in (True,0,S.WORKSPACE_VERSION+1,'1'):
            with self.assertRaisesRegex(ValueError,'workspace'):
                run(dict(old,workspace_version=invalid))

    def test_nested_date_requires_a_single_checked_token_in_a_single_field_span(self):
        def accepted(*,finding=('t1:1-2',),observation=('t1:1-1',),version=S.WORKSPACE_VERSION,**updates):
            a=deepcopy(self.a)
            next(x for x in a['findings'] if x['field']=='date')['refs']=list(finding)
            a['date_observations'][0].update(refs=list(observation),**updates)
            s=S.Source(dict(self.p,workspace_version=version))
            result=agent.review.reading(s,a,s.compact_units())
            return 'date' in result['rows']
        self.assertTrue(accepted())
        self.assertFalse(accepted(version=1))
        self.assertFalse(accepted(observation=('t1:2-2',))) # Missing literal
        self.assertFalse(accepted(observation=('t2:2-2',))) # Same year, another unit
        self.assertFalse(accepted(observation=('t1:1-2',),finding=('t1:1-1',)))
        self.assertFalse(accepted(observation=('t1:1-2',),finding=('t1:1-1','t1:2-2')))
        self.assertFalse(accepted(observation=('t1:1-1','t2:1-1')))
        self.assertFalse(accepted(function='issued'))
        self.assertFalse(accepted(normalized='2024'))
        self.assertFalse(accepted(century=True))

    def test_codex_blind_followup_allowance_preserves_sealed_plan(self):
        from . import agent_codex
        step,_=run(self.p,self.a,submission())
        plan=step[2]
        before=deepcopy(plan)
        self.assertEqual(agent_codex.output_limit(plan),8192)
        self.assertEqual(plan,before)
        self.assertEqual(plan['max_output_tokens'],1536)
        for change in (dict(required=['date']),dict(correction=False),dict(role='adjudicate')):
            other=deepcopy(plan)
            other['input'][0]['content'][0]['text']=L.encode(dict(payload(step),**change))
            self.assertEqual(agent_codex.output_limit(other),1536)

    def test_one_blind_recheck_no_borrowed_dates(self):
        step,_=run(self.p,self.a,submission())
        d=payload(step)
        self.assertEqual(step[1],'independent')
        self.assertEqual(d['delivered'],['t3:1-2'])
        self.assertNotIn('private first assessment',L.encode(d))
        self.assertFalse({'measurement_pairs','draft','disputes'} & d.keys())
        self.assertEqual(d['required'],[])
        self.assertEqual(step[2]['max_output_tokens'],1536)
        for response in ([],[dict(self.fact,kind='document')],[dict(self.fact,refs=['t2:1-2'])]):
            step,r=run(self.p,self.a,submission(),dict(submit(),information_dates=response))
            self.assertIsNone(step)
            self.assertEqual(r['state'],'held')
            self.assertIn('measurement years',str(r['issues']))
            self.assertFalse(r['gates']['archive']['eligible'])
            self.assertFalse(any(g['kind']=='measurement' for g in r['information_dates']))
            self.assertEqual(len(r['inspections']),3)
        step,r=run(self.p,self.a,submission(),dict(submit(),information_dates=[self.fact]),submission(final=True))
        self.assertIsNone(step)
        self.assertEqual(r['state'],'pending_approval',r['issues'])
        approval.check_years(r,{2024})
        self.assertEqual(len(r['inspections']),4)

    def test_final_ruling_needs_both_anchored_dates_and_a_delivered_overlap(self):
        wide=dict(self.fact,refs=['t3:1-2','t2:1-2'])
        first=submission(wide)
        step,_=run(self.p,first,self.a)
        self.assertEqual(step[1],'adjudicate')
        d=payload(step)
        pair,=d['measurement_pairs']
        self.assertTrue(d['all_units_supplied'])
        final=submission(final=True)
        decision=dict(pair=pair,heading='left',reason='Both headers date the same allocations.')
        verdict=dict(final,measurement_rulings=[decision])
        step,r=run(self.p,first,self.a,verdict)
        self.assertIsNone(step)
        self.assertEqual(r['state'],'pending_approval',r['issues'])
        approval.check_years(r,{2024})
        self.assertEqual(len(r['inspections']),3)
        s=S.Source(self.p)
        for rulings,seen in (([],['t3:1-3','t2:1-2']),([decision,decision],['t3:1-3','t2:1-2']),
                             ([decision],['t3:1-1','t2:1-2']),([decision],['t3:1-3']),
                             ([dict(decision,heading='unresolved')],['t3:1-3','t2:1-2'])):
            reads=deepcopy(r['readings'])
            reads['adjudicate'].update(measurement_rulings=rulings,seen=seen)
            self.assertFalse(any(g['kind']=='measurement' for g in dates.confirmed(s,reads)))
        self.assertFalse(dates.shared_table(s,wide,dict(self.fact,refs=['t3:3-3']),self.fact['dates']))
        self.assertFalse(dates.shared_table(s,wide,dict(self.fact,subject='Unrelated series'),self.fact['dates']))
        step,_=run(self.p,first,self.a,dict(final,measurement_rulings=[]))
        self.assertIn('one decision',payload(step)['correction']['instructions'])
        step,r=run(self.p,first,self.a,dict(final,measurement_rulings=[]),
                   dict(submit(),measurement_rulings=[dict(decision,heading='unresolved')]))
        self.assertIsNone(step)
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(r,{2024})

    def test_repeated_subranges_and_equivalent_addresses(self):
        request=submit(inspect=['t2','t3:1-2'])
        step,_=run(self.p,request)
        d=payload(step)
        self.assertTrue(d['all_units_supplied'])
        self.assertIn('without new evidence',d['correction']['instructions'])
        step,r=run(self.p,request,submit(inspect=['t1:1','t3:1-3']))
        self.assertIsNone(step)
        self.assertEqual(r['state'],'held')
        self.assertEqual(len(r['inspections']),2)
        self.assertEqual(r['readings']['initial']['stopped'],'Repeated inspection without progress')

    def test_large_text_keeps_previous_units_within_budget_and_unseen_gaps_closed(self):
        p=units('one\n'*3000,'two\n'*3000,'three\n'*3000,'four\n'*3000)
        p.update(format='.csv')
        del p['literal_cells']
        first=payload(run(p)[0])
        self.assertEqual(first['delivered'],['t1:1-3000','t2:1-3000'])
        self.assertIn('t4',first['missing_coverage'])
        step,_=run(p,submit(inspect=['t3']))
        d=payload(step)
        self.assertEqual(set(d['results']['text']),{'t1:1-3000','t2:1-3000','t3:1-3000'})
        self.assertLessEqual(sum(len(v) for rows in d['results']['text'].values() for _,v in rows),2*S.MAX_CHARS)
        with self.assertRaisesRegex(ValueError,'No delivered text'):
            S.Source(p).evidence(['t4:1-1'],d['delivered'])
        step,_=run(p,submit(inspect=['t3']),submit(inspect=['t4']))
        self.assertEqual(payload(step)['missing_coverage'],[])
        self.assertIn('t4:1-3000',payload(step)['results']['text'])

    def test_big_pdf_window_keeps_only_the_readers_own_cited_lines(self):
        from .test_document_investigation import current, row
        p=dict(current(packet('Title\nDate\nEnd\n'+'prior context\n'*900,'new evidence\n'*1200)),
               workspace_version=S.WORKSPACE_VERSION,date_review=2,delivery_version=S.DELIVERY_VERSION)
        s=S.Source(p)
        first=submit(row('title','Date','t1:2'),inspect=['t2'])
        step,_=agent.read_role(s,'initial',None,{'agent.001':{'initial':first}},[],False)
        text=payload(step)['results']['text']
        self.assertEqual(set(text),{'t1:2-2','t2:1-1200'})
        self.assertEqual(text['t1:2-2'],'Date\n')
        output={'text':{}}
        s.restore(output,{'t1:1-1','t1:3-3'},['t1:1-3','t1:2-2'])
        self.assertEqual(set(output['text']),{'t1:1-1','t1:3-3'})
        output={'text':{}}
        s.restore(output,{'t1:1-3'},['t1:2-2'])
        self.assertEqual(set(output['text']),{'t1:1-3'})

    def test_omitted_columns_do_not_inherit_a_reporting_year(self):
        bad=deepcopy(self.fact)
        bad['dates']=[dict(printed='2028',value='2028')]
        s=S.Source(self.p)
        self.assertEqual(dates.checked(s,[bad],['t3:1-3']),[])
        self.assertEqual(dates.checked(s,[dict(self.fact,scope='document')],['t3:1-3']),[])
        self.assertEqual(dates.checked(s,[dict(self.fact,kind='document')],['t3:1-3']),[])
