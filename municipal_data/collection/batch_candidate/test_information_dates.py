"""Offline date ownership and source checks. No external calls."""
import json
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import agent, agent_check, agent_source, approval, information_dates as dates, pricing, test_catalogue
from .test_agent import run, submit


def group(kind, subject, *values, ref='t1:1-2', scope='section'):
    return dict(kind=kind, subject=subject, refs=[ref], scope=scope,
                dates=[dict(value=v, printed=v) for v in values])


class InformationDates(TestCase):
    def setUp(self):
        p,a=test_catalogue.CatalogueTests().sample()
        p.update(review_format=agent_source.SOL_FORMAT, catalogue_model=pricing.SOL,
                 information_dates=1,scope_years=[2024],require_year=True)
        p['excerpts']['1']='Yearbook January 2026\nPermits 2022 2024* 2025'
        a['findings']=[dict(r,status='absent',value='',printed='') if r['field']=='date' else r
                       for r in a['findings']]
        a['date_observations']=[]
        cover=group('document','Yearbook','2026-01',scope='document')
        cover['dates'][0]['printed']='January 2026'
        a['information_dates']=[cover,group('measurement','Permits','2022','2024','2025')]
        self.p,self.a=p,a

    def resolve(self,other):
        judge=submit(*(q for q in self.a['findings'] if q['field']!='date'))
        return run(self.p,self.a,other,judge)[1]

    def test_context_does_not_establish_governing_date(self):
        r=self.resolve(self.a)
        self.assertEqual(dates.years(r['information_dates']),[2022,2024,2025])
        self.assertEqual(r['information_dates'][0]['dates'][0]['value'],'2026-01')
        self.assertFalse(r['date_gate_passed'])
        self.assertFalse(r['label']['dates'])
        self.assertFalse(agent.review.source_review_allowed(r))
        self.assertEqual(approval.eligible(self.p,r),[])
        r['information_dates']=[]
        with self.assertRaisesRegex(ValueError,'Changed information dates'):
            approval.eligible(self.p,r)

    def test_withhold_unseen_mismatched_or_unprinted(self):
        b=deepcopy(self.a)
        b['information_dates'][1]['dates'].pop()
        self.assertEqual(dates.years(self.resolve(b)['information_dates']),[2022,2024])
        for change in [dict(refs=['publisher']),dict(refs=['t1:1']),dict(refs=['t9:1']),
                       dict(subject='Yearbook'),dict(kind='deadline'),dict(refs=['p1.image'])]:
            bad=deepcopy(self.a)
            bad['information_dates'][1].update(change)
            self.assertEqual(len(self.resolve(bad)['information_dates']),1,change)
        self.a['information_dates'][1]['dates'].append(dict(value='2023',printed='2023'))
        self.assertNotIn(2023,dates.years(self.resolve(self.a)['information_dates']))

    def test_day_precision_period_and_invalid_calendar(self):
        self.assertTrue(dates.literal('2026-01','ינואר 2026'))
        self.assertTrue(dates.literal('2026-12-03','03 דצמבר2026'))
        self.assertFalse(dates.literal('2026-01-01','January 2026'))
        self.assertFalse(dates.literal('2025-02-29','29.02.2025'))
        self.assertFalse(dates.literal('2025','2024'))
        self.assertEqual(dates.years([group('period','Program','2022','2024')]),[2022,2023,2024])
        self.assertEqual(dates.years([group('measurement','Program','2022','2024')]),[2022,2024])

    def test_automatic_storage_with_no_issue_date(self):
        reply=agent_check.Script.reply
        def with_dates(script,job,rid,body,mode):
            response,request=reply(script,job,rid,body,mode)
            out=response['output'][0]['content'][0]
            a=json.loads(out['text'])
            if 'information_dates' in a:
                a['information_dates']=[group('effective','Eligibility','2025',ref='p1.image',scope='fact')]
                out['text']=json.dumps(a)
            return response,request
        with patch.object(agent_check.Script,'reply',with_dates),patch.object(agent_source,'CATALOGUE_FORMAT',7):
            work,item=test_catalogue.CatalogueTests.run_scholarship(self,strict=True)
        self.assertEqual(work['status'],'staged',work['message'])
        self.assertEqual(item['step'],'done')
        meta=json.loads(self.arc.execute('select metadata_json from documents where id=?',(item['doc'],)).fetchone()[0])
        self.assertEqual(meta['catalog_year_strings'],['2025'])
        self.assertEqual(meta['catalogue_year_basis'],'information_dates')
        self.assertFalse(meta['verified_source_dates'])
        self.assertFalse(meta['collection_evidence']['source_review_eligible'])

    def test_only_actual_measurements_admit_a_table(self):
        r=self.resolve(self.a)
        r['label'].update(year_field='reporting',dates={'reporting':'2026'})
        approval.check_years(r,[2024])
        for year in (2023,2026):
            with self.assertRaisesRegex(approval.ScopeHold,'outside selected scope'):
                approval.check_years(r,[year])
        other=deepcopy(self.a)
        other['information_dates'].pop()
        with self.assertRaisesRegex(approval.ScopeHold,'measurement years'):
            approval.check_years(self.resolve(other),[2026])

    def test_bilingual_heading_requires_one_series_and_shared_title(self):
        def reading(subject):
            series=group('measurement',subject,'2019','2021',ref='p1.image')
            return dict(rows=dict(title=dict(status='supported',value='Enrollment')),
                        information_dates=[series])
        pair=dict(initial=reading('Inscription'),independent=reading('Enrollment'))
        lines={'1':'Inscription\tEnrollment'}
        self.assertTrue(dates.literal('2021','2021**'))
        self.assertFalse(dates.literal('2021','2021-2024'))
        self.assertEqual(dates.years(dates.matched(pair,lines)),[2019,2021])
        self.assertFalse(dates.matched(pair,{'1':'Inscription\nEnrollment'}))
        pair['initial']['information_dates'].append(group('measurement','Teachers','2019',ref='p1.image'))
        self.assertFalse(dates.matched(pair,lines))

    def test_original_page_checks_and_source_ownership(self):
        s=agent_source.Source(self.p)
        g=group('deadline','Apply by','2025-08-11',scope='fact',ref='p1.image')
        g['refs'].append('t1:1-2')
        self.assertFalse(dates.checked(s,[g],{'t1:1-2'}))
        seen={'t1:1-2','p1.image'}
        valid=dates.checked(s,[g],seen)
        self.assertEqual(valid[0]['refs'],['p1.image'])
        pair=dict(initial=dict(information_dates=valid),independent=dict(information_dates=deepcopy(valid)))
        self.assertEqual(dates.years(dates.matched(pair,{})),[2025])
        pair['independent']['information_dates'][0]['refs']=['p2.image']
        self.assertFalse(dates.matched(pair,{}))

    def test_text_and_view_must_share_the_same_pdf_evidence(self):
        a=group('measurement','Permits','2024',ref='t1:1-2')
        b=dict(a,refs=['p1.image'])
        pair=dict(initial=dict(information_dates=[a]), independent=dict(information_dates=[b]))
        excerpts={'1':'Permits\n2024','2':'Permits\n2024'}
        self.assertEqual(dates.years(dates.matched(pair,excerpts,pdf=True)),[2024])
        self.assertFalse(dates.matched(pair,excerpts))  # Print pages are not workbook units.
        a['refs'].append('t2:1-2')
        self.assertTrue(dates.matched(pair,excerpts,pdf=True))
        self.assertFalse(dates.matched(pair,dict(excerpts,**{'1':'Permits\n2023'}),pdf=True))
        b['refs']=['p3.image']
        self.assertFalse(dates.matched(pair,excerpts,pdf=True))

    def test_early_exclusion_requires_consensus_and_no_in_scope_evidence(self):
        p,a=test_catalogue.CatalogueTests().sample()
        p.update(review_format=agent_source.SOL_FORMAT,catalogue_model=pricing.SOL,
                 information_dates=2,scope_years=[2024],require_year=True)
        a['information_dates']=[]
        step,r=run(p,a,a)
        self.assertIsNone(step)
        self.assertEqual(r['state'],'skipped')
        self.assertFalse(r['merge_authorized'])
        self.assertEqual(len(r['inspections']),2)
        self.assertIsNotNone(run(dict(p,information_dates=1),a,a)[0])
        p['excerpts']['1']+=' Permits 2024'
        b=dict(a,information_dates=[group('measurement','Permits','2024')])
        for pair in [(a,b),(b,a),(b,b)]:
            self.assertIsNotNone(run(p,*pair)[0])
        self.assertIsNotNone(run(dict(p,scope_years=[2025]),a,a)[0])

    def test_independent_in_scope_event_survives_a_disputed_measurement(self):
        self.p['information_dates']=2
        self.a['information_dates'].append(group('event','Permits','2024',scope='fact'))
        b=deepcopy(self.a)
        del b['information_dates'][1]
        r=self.resolve(b)
        approval.check_years(r,[2024])
        self.assertEqual([g['kind'] for g in r['information_dates']],['document','event'])
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(r,[2026])

    def test_workbook_context_omits_formulas_hidden_cells_and_errors(self):
        import openpyxl
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from . import formats
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'book.xlsx'
            book=openpyxl.Workbook()
            s=book.active
            s.append(['Permits',2024,'=1+1','#N/A','Private'])
            s.append(['secret'])
            s.column_dimensions['E'].hidden=True
            s.row_dimensions[2].hidden=True
            hidden=book.create_sheet()
            hidden.sheet_state='hidden'
            hidden.append(['private'])
            book.save(path)
            self.assertEqual(formats.original_cells(path),{'1':'A1: Permits\tB1: 2024'})

    def test_literal_cell_review_never_becomes_decision_evidence(self):
        from .test_agent import packet, reading
        p=dict(packet('Meeting 2025-06-12'),format='.xlsx',review_format=2,
               information_dates=2,literal_cells=True,meeting_index=[])
        p['coverage']['pages']=0
        a=reading()
        for row in a['findings']+a['date_observations']:
            row['refs']=['t1:1']
        a['information_dates']=[]
        step,r=run(p,a,a)
        if step and step[1]=='adjudicate':
            step,r=run(p,a,a,submit(*a['findings'],dates=a['date_observations']))
        self.assertIsNone(step)
        self.assertEqual(r['classification'],'context_only')
        self.assertFalse(agent.review.source_review_allowed(r))
        self.assertEqual(approval.eligible(p,r),[])


class EvidenceDatesV3(TestCase):
    def setUp(self):
        self.p,self.a=test_catalogue.CatalogueTests().sample()
        self.p.update(information_dates=3, pdf_review=1,review_format=agent_source.SOL_FORMAT,
                      catalogue_model=pricing.SOL,scope_years=[2025],require_year=True)
        self.a['information_dates']=[]

    def test_printed_seasons_preserve_actual_years_and_precision(self):
        p=self.p
        p['excerpts']['1']='Rainfall\n2020/21 2024/25 XII.2024'
        s=agent_source.Source(p)
        seasons=group('measurement','Rainfall','2020/2021','2024/2025','2024-12')
        for d,token in zip(seasons['dates'],['2020/21','2024/25','XII.2024']):
            d['printed']=token
        series=dates.checked(s,[seasons],['t1:1-2'])
        self.assertEqual(len(series[0]['dates']),3)
        self.assertEqual(dates.years(series),[2020,2021,2024,2025])
        self.assertTrue(dates.possible_overlap(series,[2025],series=True))
        for value,token in [('2024/2026','2024/26'),('2024/2025','2024/26'),
                            ('2024-11','XII.2024'),('2024-12','XIII.2024')]:
            self.assertFalse(dates.literal(value,token,series=True))
        self.assertFalse(dates.literal('2024-12','XII.2024'))
        self.assertFalse(dates.literal('2024/2025','2024/25'))

    def test_matching_table_panels_only_support_shared_observations(self):
        left=[group('measurement','Sales — '+u,'2023','2025',ref='p1.image') for u in ('Units','Share')]
        right=group('measurement','Sales','2023','2025')
        readings={k:dict(information_dates=groups,rows={}) for k,groups in
                  zip(agent.C.READS,[left,[right]])}
        lines={'1':'Sales\nUnits\nShare\n2023 2025'}
        groups=dates.matched(readings,lines,pdf=True,series=True)
        self.assertEqual([v['subject'] for v in groups],['Sales'])
        self.assertEqual(dates.years(groups),[2023,2025])
        self.assertFalse(dates.matched(readings,lines,pdf=True))
        right['refs']=['t2:1-2']
        self.assertFalse(dates.matched(readings,lines,pdf=True,series=True))
        right.update(refs=['t1:1-2'],subject='Rent')
        self.assertFalse(dates.matched(readings,lines,pdf=True,series=True))
        right.update(subject='Sales',scope='fact')
        left[0].update(subject='Sales')
        common=dates.matched(readings,lines,pdf=True,series=True)
        self.assertEqual(common[0]['scope'],'fact')
        self.assertFalse(dates.matched(readings,lines,pdf=True))

    def test_literal_before_spacing_repair_and_numeric_boundary(self):
        self.p['excerpts']['1']='2013\nPrinted date'
        s=agent_source.Source(self.p)
        obs=dict(self.a['date_observations'][0],printed='Printed date',function='document_dateline')
        def checked(token):
            return agent.review.date_observations(s,dict(date_observations=[dict(obs,printed=token)]),
                                                  ['t1:1-2'])[0]
        self.assertNotIn('error',checked('Printed date'))
        self.assertIn('error',checked('013'))

    def test_blind_early_exclusion_cannot_store_or_hide_a_season(self):
        self.p['scope_years']=[2024]
        self.p['excerpts']['1']='Meeting 2025-06-12\nRain 2023/24'
        stamp=group('document','Meeting','2025-06-12',scope='document')
        short=dict(self.a,inspect=['scope.outside'],information_dates=[stamp],
                   findings=[q for q in self.a['findings'] if q['field'] in ('title','issuer','date','role')])
        task,_=run(self.p,short)
        self.assertEqual(task[1],'independent')
        self.assertNotIn('draft',test_catalogue.payload(task).get('source',{}))
        self.assertIsNone(test_catalogue.payload(task)['draft'])
        self.assertEqual(test_catalogue.payload(task)['collection_years'],[2024])
        step,r=run(self.p,short,short)
        self.assertIsNone(step)
        self.assertEqual(r['state'],'skipped')
        self.assertFalse(r['merge_authorized'])
        season=group('measurement','Rain','2023/2024')
        season['dates'][0]['printed']='2023/24'
        for groups in ([],[stamp,season],[stamp,dict(season,refs=['t99:1-2'])]):
            step,r=run(self.p,short,dict(short,information_dates=groups))
            self.assertIsNone(r)
            self.assertNotIn('collection_years',test_catalogue.payload(step))
            self.assertTrue(test_catalogue.payload(step)['correction'])


class YearScreenV4(TestCase):
    def setUp(self):
        self.p,_=test_catalogue.CatalogueTests().sample()
        self.p.update(information_dates=4,review_format=agent_source.SOL_FORMAT,
                      catalogue_model=pricing.SOL,scope_years=[2024],require_year=True)
        self.p['excerpts']={k:'Meeting 2016-07-27' for k in self.p['excerpts']}
        self.vote=dict(screen_vote='outside',role_type='council_minutes',basis='meeting',
                       stamp='2016-07-27',printed='2016-07-27',ref='t1:1-1',reason='Meeting date')

    def test_exclusion_only_agreement(self):
        import json
        initial=run(self.p)[0]
        schema=initial[2]['text']['format']['schema']
        self.assertIn('screen_vote',schema['properties'])
        self.assertEqual(agent.decode(json.dumps(self.vote),wire=schema),self.vote)
        second=run(self.p,self.vote)[0]
        self.assertEqual(second[1],'independent')
        self.assertNotIn(self.vote['reason'],second[2]['input'][0]['content'][0]['text'])
        _,result=run(self.p,self.vote,self.vote)
        self.assertEqual(result['state'],'skipped')
        self.assertFalse(result['merge_authorized'])
        for change in [dict(ref='t9:1-8'),dict(role_type='agenda'),dict(basis='issued'),
                       dict(stamp='2017-07-27'),dict(printed='2016'),dict(screen_vote='review')]:
            step,result=run(self.p,self.vote,dict(self.vote,**change))
            self.assertIsNone(result)
            self.assertEqual(step[1],'initial')
            self.assertNotIn('screen_vote',step[2]['text']['format']['schema']['properties'])
        self.p['excerpts']['1']+='\n'+'x'*1800+'\n2024'
        self.assertFalse(dates.brief(agent_source.Source(self.p)))

    def test_judge_needs_both_readers_common_date_and_inspection(self):
        s=agent_source.Source(self.p)
        a=group('measurement','A','2023','2024',ref='p1.image')
        b=group('measurement','B','2024','2025',ref='p1.image')
        reads={k:dict(information_dates=[g],rows={}) for k,g in zip(agent.C.READS,(a,b))}
        self.assertFalse(dates.confirmed(s,reads))
        ruling=dict(pair='0-0',heading='left',reason='Same source series')
        reads['adjudicate']=dict(seen=[],measurement_rulings=[ruling])
        self.assertFalse(dates.confirmed(s,reads))
        reads['adjudicate']['seen']=['p1.image']
        self.assertEqual(dates.years(dates.confirmed(s,reads)),[2024])
        b['refs']=['p2.image']
        self.assertFalse(dates.confirmed(s,reads))
        b['refs']=['p1.image']
        b['dates']=b['dates'][1:]
        self.assertFalse(dates.confirmed(s,reads))
