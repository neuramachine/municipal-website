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
                a['information_dates']=[dict(group('effective','Eligibility','2025',ref='p1.image',scope='fact'),
                                             relevance='substantive')]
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

    def test_oversized_literal_review_retains_all_visible_columns_without_bridging_gaps(self):
        import openpyxl
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from . import formats
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'wide.xlsx'
            book=openpyxl.Workbook()
            s=book.active
            header=[f'Field{i}' for i in range(1,16385)]
            header[15]='field\t"quoted"'
            s.append(header)
            s.append(['start',None,'end',None,'=1+1','#N/A'])
            s.column_dimensions['D'].hidden=True
            s['E1']='=A1'
            book.save(path)
            self.assertIsNone(formats.original_cells(path,complete=True))
            lines=formats.original_cells(path)['1'].splitlines()
            self.assertEqual(lines[0],'A1: Field1\tB1: Field2\tC1: Field3')
            self.assertEqual(lines[-2:],['A2: start','C2: end'])
            col=6
            for line in lines[1:-2]:
                addr,values=line.split(' (column order) ')
                block=json.loads(values)
                end=col+len(block)-1
                self.assertEqual(addr,s.cell(1,col).coordinate+':'+s.cell(1,end).coordinate)
                self.assertEqual(block,header[col-1:end])
                col=end+1
            self.assertEqual(col,len(header)+1)
            for i in range(4):
                s.append(['x'*30000])
            book.save(path)
            with self.assertRaisesRegex(ValueError,'bounded visible cell'):
                formats.original_cells(path)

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
            self.assertIsNone(formats.original_cells(path,complete=True))

    def test_direct_workbook_preserves_addresses_and_reverts_to_print_if_incomplete(self):
        import openpyxl
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from . import formats
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'sheets.xlsx'
            book=openpyxl.Workbook()
            book.active.sheet_state='hidden'
            book.active.append(['Private'])
            s=book.create_sheet('Activity')
            s.append(['Permits',2024,'Internal'])
            s.column_dimensions['C'].hidden=True
            s.row_dimensions[2].hidden=True
            s.append(['Unpublished'])
            book.save(path)
            self.assertEqual(formats.original_cells(path,complete=True),
                             {'2':'Sheet: Activity\nA1: Permits\tB1: 2024'})
            # The older literal-only receipts keep their exact original text.
            self.assertEqual(formats.original_cells(path),{'2':'A1: Permits\tB1: 2024'})
            for value in ('=B1+1','#N/A'):
                s['A3']=value
                book.save(path)
                self.assertIsNone(formats.original_cells(path,complete=True))
            s['A3']=None
            s['B1'].number_format='[Red]0.0'
            book.save(path)
            self.assertIsNone(formats.original_cells(path,complete=True))
            s['B1'].number_format='General'
            s.oddHeader.center.text='Signed 2025'
            book.save(path)
            self.assertIsNone(formats.original_cells(path,complete=True))
            s.oddHeader.center.text=None
            s['A1'].hyperlink='https://example.org/'
            book.save(path)
            self.assertIsNone(formats.original_cells(path,complete=True))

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

    def test_complete_workbook_replays_its_own_mode_and_checks_original_hash(self):
        import openpyxl
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from .test_agent import packet
        S=agent_source
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'original.xlsx'
            book=openpyxl.Workbook()
            book.active.append(['Permits',2024])
            book.save(path)
            item=dict(city='Ashdod',sha=S.L.digest(path))
            bound=packet()['bound']
            bound['sha']=bound['published']['sha256']=item['sha']
            doc=dict(extension='.xlsx',sections={'1':'extraction'},ocr=[])
            with (patch.object(S.L,'original',return_value=path),
                  patch.object(S.E,'original_extraction',return_value=doc),
                  patch.object(S.office_pages,'prepare',return_value={'p1.image':'printed'}) as printed):
                current=S.build(item,bound,prefer_cells=True)
                self.assertTrue(current['literal_cells'] and current['direct_cells']==1)
                self.assertEqual(S.rebuild(item,current),current)
                printed.assert_not_called()
                prior=S.build(item,bound)
                self.assertEqual(S.rebuild(item,prior),prior)
                self.assertEqual(prior['images'],{'p1.image':'printed'})
                book.active['B1']=2025
                book.save(path)
                with self.assertRaisesRegex(ValueError,'Changed original'):
                    S.rebuild(item,current)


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


class SourceRecoveryTests(TestCase):
    def test_separate_pages_need_identical_document_and_date(self):
        a=group('document','City plan','2025',ref='t1:1-1',scope='document')
        b=dict(a,refs=['t480:1-2'])
        def match(b,**opts):
            pair=dict(initial=dict(information_dates=[a]),independent=dict(information_dates=[b]))
            return dates.matched(pair,{},**opts)
        self.assertTrue(match(b,pdf=True,repeated=True))
        self.assertFalse(match(b,pdf=True))
        self.assertFalse(match(b,repeated=True))
        for change in (dict(subject='Another plan'),dict(refs=['p2.image']),
                       dict(dates=[dict(value='2024',printed='2024')]),dict(scope='fact')):
            self.assertFalse(match(dict(b,**change),pdf=True,repeated=True))

    def test_number_glued_to_heading_and_literal_fiscal_year(self):
        p,_=test_catalogue.CatalogueTests().sample()
        p.update(information_dates=5)
        p['excerpts']['1']='42Population2022 XII/2022\nRates 2025 onward'
        s=agent_source.Source(p)
        a=group('measurement','Population','2022-12')
        a['dates'][0]['printed']='XII/2022'
        b=group('effective','Rates','2025',scope='fact')
        b['dates'][0]['printed']='2025 onward'
        self.assertEqual(dates.checked(s,[a,b],{'t1:1-2'}),[a,b])
        self.assertFalse(dates.subject_anchor('2Population','42Population'))
        self.assertFalse(dates.subject_anchor('Population2','Population2022'))
        self.assertFalse(dates.anchored('2025','12025'))
        b['dates'][0]['printed']='2025 to 2027'
        self.assertFalse(dates.checked(s,[b],{'t1:1-2'}))
        p['information_dates']=4
        self.assertFalse(dates.checked(agent_source.Source(p),[a],{'t1:1-2'}))

    def test_report_date_cannot_override_a_table(self):
        a=group('document','Study','2026-01',ref='t1:1-4',scope='document')
        a['independent_refs']=a['refs']
        data=group('measurement','Annual counts','2024',ref='t4:1-4')
        reads=dict(initial=dict(information_dates=[a]),independent=dict(information_dates=[a,data]))
        result=dict(label=dict(title='Study',year_field=''),information_dates=[a],
                    readings=reads,information_date_version=5)
        approval.check_years(result,[2024,2026])
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(result,[2026])
        data['refs']=['t1:1-4']
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(result,[2024,2026])
        reads['independent']=dict(information_dates=[a],unresolved_measurements=True)
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(result,[2026])
        result['information_dates'].append(group('measurement','Counts','2022-12'))
        with self.assertRaisesRegex(approval.ScopeHold,'outside'):
            approval.check_years(result,[2026])

    def test_revision_is_limited_to_bound_catalogue_fields(self):
        meta=dict(collection_approval=dict(signature='a'),collection_evidence=dict(original_sha256='s'),
                  publisher_title='Yearbook',catalog_year_strings=['2025'])
        rev=dict(approval='a',sha='s',review='independent_ai',evidence='Table header',
                 previous=dict(publisher_title='Yearbook'),changes=dict(publisher_title='Temperature'))
        self.assertEqual(approval.revised_catalogue(meta,rev)['publisher_title'],'Temperature')
        self.assertEqual(meta['publisher_title'],'Yearbook')
        for change in (dict(sha='other'),dict(approval='b'),dict(previous={}),
                       dict(previous=dict(decision=None),changes=dict(decision='retain'))):
            with self.assertRaises(ValueError):
                approval.revised_catalogue(meta,dict(rev,**change))

    def test_shared_table_year_is_not_a_vote_on_subseries(self):
        ref='p1.image'
        first,second=[group('measurement',x,'2024',ref=ref) for x in ('Starts','Completions')]
        whole=group('measurement','All construction','2024',ref=ref)
        row=dict(date=dict(evidence={ref:{}}))
        reads=dict(initial=dict(information_dates=[first,second],rows=row),
                   independent=dict(information_dates=[whole],rows=row))
        claim=dict(value='reporting:2024',verified_by=['initial','independent'],sources=[ref])
        result=dict(label=dict(year_field='reporting',dates=dict(reporting='2024')),
                    claims=dict(date=claim),information_dates=[],readings=reads,
                    date_gate_passed=True,information_date_version=5)
        approval.check_years(result,[2024])
        self.assertEqual(result['information_dates'],[])
        with self.assertRaisesRegex(approval.ScopeHold,'outside'):
            approval.check_years(result,[2025])
        result['information_date_version']=3
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(result,[2024])
        approval.check_years(result,[2024],recover=True)
        for change in (dict(refs=['p2.image']),dict(dates=[dict(value='2023',printed='2023')])):
            reads['independent']['information_dates']=[dict(whole,**change)]
            with self.assertRaises(approval.ScopeHold):
                approval.check_years(result,[2024],recover=True)


class ScopeEvidenceTests(TestCase):
    def setUp(self):
        self.p,_=test_catalogue.CatalogueTests().sample()
        self.p.update(information_dates=6,review_format=agent_source.SOL_FORMAT,
                      catalogue_model=pricing.SOL,scope_years=[2024],require_year=True)
        self.p['excerpts']={k:'Council 2019' for k in self.p['excerpts']}
        self.heading='Council כ״ד כסלו תש״פ, 22.12.19'
        self.p['excerpts']['1']=self.heading
        self.vote=dict(screen_vote='outside',role_type='council_minutes',basis='meeting',
                       stamp='2019-12-22',printed='22.12.19',ref='1',reason='Meeting year')

    def test_date_relevance_is_sealed_only_for_new_requests(self):
        old=deepcopy(self.p)
        agent_source.seal_scope(self.p,1)
        self.assertIn('relevance', dates.schema(self.p)['items']['required'])
        replay=deepcopy(old)
        agent_source.seal_scope(replay,1,previous=old)
        self.assertNotIn('relevance', dates.schema(replay)['items']['properties'])
        agent_source.seal_scope(replay,1,previous=self.p)
        self.assertEqual(replay,self.p)

    def test_expiry_depends_on_what_the_document_covers(self):
        p=dict(self.p,date_relevance=1)
        p['excerpts']['1']='Inspection 2022\nPermit 2024'
        s=agent_source.Source(p)
        def read(relevance):
            groups=[dict(group('measurement','Inspection','2022'),relevance='substantive'),
                    dict(group('effective','Permit','2024',scope='fact'),relevance=relevance)]
            return agent.review.reading(s,dict(submit(),information_dates=groups),['t1:1-2'])
        def result(left,right):
            reads=dict(initial=read(left),independent=read(right))
            return dict(label=dict(year_field=None),information_date_version=6,readings=reads,
                        information_dates=dates.confirmed(s,reads))
        historical=result('incidental','incidental')
        self.assertEqual(dates.catalogue_years(historical),[2022])
        with self.assertRaisesRegex(approval.ScopeHold,'outside selected scope'):
            approval.check_years(historical,[2024])
        for vote in ('substantive','uncertain'):
            mixed=result(vote,'incidental')
            self.assertEqual(dates.catalogue_years(mixed),[2022])
            with self.assertRaisesRegex(approval.ScopeHold,'Possible in-scope'):
                approval.check_years(mixed,[2024])
        permit=result('substantive','substantive')
        approval.check_years(permit,[2024])
        self.assertEqual(dates.catalogue_years(permit),[2022,2024])

    def test_substantive_multi_year_term_survives_background_dates(self):
        p=dict(self.p,date_relevance=1)
        facts=[dict(group('period','Service','2022','2025'),relevance='substantive'),
               dict(group('deadline','Certificate','2026'),relevance='incidental')]
        self.assertEqual(dates.years(dates.substantive(p,facts,{})),[2022,2023,2024,2025])
        self.assertEqual(dates.substantive(p,[group('event','Unknown','2024')],{}),[])

    def test_dual_calendar_requires_adjacent_original_and_matching_century(self):
        from .date_evidence import calendar_match
        self.assertTrue(calendar_match('2019-12-22','22.12.19',self.heading))
        for stamp in ('1919-12-22','2019-12-21','2020-01-01','2019-02-30'):
            self.assertFalse(calendar_match(stamp,'22.12.19',self.heading))
        for text in ('22.12.19',self.heading.replace('כסלו','תמוז'),
                     self.heading.replace('22.', '122.'),self.heading.replace(',',' meeting ')):
            self.assertFalse(calendar_match(self.vote['stamp'],self.vote['printed'],text))
        with patch.object(dates.date_evidence,'parallel_date',return_value=''):
            self.assertFalse(calendar_match(self.vote['stamp'],self.vote['printed'],self.heading))

    def test_early_screen_only_on_complete_clean_text(self):
        s=agent_source.Source(self.p)
        data=dates.brief(s)
        self.assertTrue(data['complete'])
        self.assertEqual(data['excerpts'],self.p['excerpts'])
        self.assertEqual(dates.outside_vote(data,self.vote)['date'],'information:2019')
        self.assertIsNone(dates.outside_vote(dict(data,selected=[2019]),self.vote))
        self.assertIsNone(dates.outside_vote(data,dict(self.vote,ref='888')))
        self.assertIsNone(dates.outside_vote(dict(data,complete=False),self.vote))
        self.assertIsNone(dates.brief(agent_source.Source(dict(self.p,date_warnings=[1]))))
        self.p['excerpts']['1']+='x'*18000
        self.assertIsNone(dates.brief(agent_source.Source(self.p)))

    def test_year_only_context_not_a_governing_day(self):
        s=agent_source.Source(self.p)
        a=group('document','Council','2019-12-22',scope='document',ref='t1:1-1')
        a['dates'][0]['printed']='22.12.19'
        self.assertEqual(dates.checked(s,[a],{'t1:1-1'})[0]['dates'][0]['value'],'2019')
        self.p['information_dates']=5
        self.assertEqual(dates.checked(agent_source.Source(self.p),[a],{'t1:1-1'}),[])

    def test_bad_dates_do_not_replace_native_text(self):
        from .date_evidence import suspect_pages
        pages={'1':'30/02/2015','2':'29/02/2024','3':'01.01.21','4':'32.01.18'}
        self.assertEqual(suspect_pages(pages),[1,4])
        self.assertEqual(pages['1'],'30/02/2015')

    def test_optional_ocr_timeout_preserves_warning_and_authentication(self):
        from . import date_evidence as evidence
        self.p['excerpts']={'1':'30/02/2024'}
        with (patch.object(evidence.L,'original',return_value='original.pdf'),
              patch('pymupdf.open'), patch('local_ocr.read_scans',side_effect=TimeoutError),
              patch.object(evidence.L,'running'), patch.object(evidence.L,'digest',return_value='a')):
            evidence.supplement({'sha':'a'},self.p)
            self.assertEqual(self.p['date_warnings'],[1])
            self.assertNotIn('date_ocr',self.p)
            with self.assertRaisesRegex(ValueError,'Original changed'):
                evidence.supplement({'sha':'b'},self.p)

    def test_merged_pair_needs_inspection_of_both_sources(self):
        s=agent_source.Source(self.p)
        a=group('measurement','Housing starts','2023','2024',ref='t1:1-1')
        b=group('measurement','Residential construction','2024',ref='p1.image')
        reads={k:dict(information_dates=[g],rows={}) for k,g in zip(agent.C.READS,(a,b))}
        self.assertIn('0-0',dates.disputed(s,reads))
        self.assertEqual(dates.confirmed(s,reads),[])
        reads['adjudicate']=dict(seen=['p1.image'],measurement_rulings=[dict(
            pair='0-0',heading='right',reason='Same printed table')])
        self.assertEqual(dates.confirmed(s,reads),[])
        reads['adjudicate']['seen'].append('t1:1-1')
        g,=dates.confirmed(s,reads)
        self.assertEqual((g['refs'],g['independent_refs'],dates.years([g])),
                         (['t1:1-1'],['p1.image'],[2024]))
        b['refs']=['p2.image']
        self.assertFalse(dates.disputed(s,reads))
        self.assertFalse(dates.confirmed(s,reads))

    def test_period_is_continuous_but_different_endpoints_do_not_match(self):
        s=agent_source.Source(self.p)
        a=group('period','Existing tenancy','2018','2030',ref='t1:1-1',scope='fact')
        b=group('period','Leasehold rights','2018','2030',ref='t1:1-1',scope='fact')
        reads={k:dict(information_dates=[g],rows={}) for k,g in zip(agent.C.READS,(a,b))}
        reads['adjudicate']=dict(seen=['t1:1-1'],measurement_rulings=[dict(
            pair='0-0',heading='left',reason='Same signed lease')])
        self.assertIn(2024,dates.years(dates.confirmed(s,reads)))
        b['dates'][1]['value']='2021'
        self.assertEqual(dates.confirmed(s,reads),[])

    def test_conditional_start_blocks_negative_scope_inference(self):
        result=dict(label=dict(year_field=None),information_date_version=6,
                    information_dates=[group('event','Conference','2018')],
                    readings=dict(initial=dict(conditional_period=True),independent={}))
        with self.assertRaisesRegex(approval.ScopeHold,'Possible in-scope'):
            approval.check_years(result,[2024])
        result['information_dates']=[group('document','Edition','2024',scope='document')]
        with self.assertRaisesRegex(approval.ScopeHold,'Possible in-scope'):
            approval.check_years(result,[2024])
        result['information_dates'].append(group('measurement','Rent','2024'))
        approval.check_years(result,[2024])

    def test_only_verified_meeting_survives_uncertain_incidental_period(self):
        r=dict(label=dict(year_field='meeting',dates={'meeting':'2026-10-28'}),
               state='pending_approval',validation='independently_reviewed',
               information_dates=[],information_date_version=6,date_gate_passed=True,
               gates=dict(governing_date=dict(state='supported')),
               claims=dict(date=dict(value='meeting:2026-10-28',verified_by=list(agent.C.READS))),
               date_context=dict(date='2026-10-28',role='meeting',page=1,source='t1:1-2'),
               readings=dict(initial=dict(conditional_period=True,unresolved_measurements=True),
                             independent=dict(information_dates=[group('measurement','Rent','2021')])))
        p=dict(agent_policy=agent_source.V5,information_dates=6,scope_years=[2026],date_warnings=[2])
        for groups in ([],[group('document','Minutes','2026',scope='document')]):
            r['information_dates']=groups
            approval.check_years(r,[2026])
            self.assertEqual(dates.catalogue_years(r),[2026])
            self.assertTrue(approval._scope_reassessment(p,r))
            self.assertFalse(approval._scope_reassessment(dict(p,date_warnings=[1]),r))
            self.assertFalse(approval._scope_reassessment(dict(p,scope_years=[2025]),r))
            with self.assertRaises(approval.ScopeHold):
                approval.check_years(r,[2025])
            for change in (dict(date_gate_passed=False),dict(information_date_version=5),
                           dict(date_context=dict(r['date_context'],role='document')),
                           dict(claims=dict(date=dict(r['claims']['date'],verified_by=['initial']))),
                           dict(claims=dict(date=dict(r['claims']['date'],value='meeting:2026-10-29')))):
                with self.assertRaises(approval.ScopeHold):
                    approval.check_years(dict(r,**change),[2026])

    def test_measurement_only_correction_has_a_valid_empty_findings_array(self):
        p=dict(self.p,information_dates=6)
        data=dict(delivered=['t1:1-2'],subjects=[],roles=['budget'],required=[],measurement_pairs={'m1':{}},correction={})
        schema=agent.catalogue_schema(p,'adjudicate',data)
        field=schema['properties']['findings']
        self.assertEqual(field['maxItems'],0)
        self.assertEqual(field['items']['type'],'object')
        body=dict(instructions='',text=dict(format=dict(name='agent_adjudicate',schema=schema)),
                  input=[dict(content=[dict(text=json.dumps(data))])])
        old=agent.for_transport(dict(p,review_format=8),body,'codex')
        self.assertEqual(old['text']['format']['schema']['properties']['findings']['maxItems'],0)
        regular=agent.catalogue_schema(p,'adjudicate',dict(data,required=['date']))
        self.assertTrue(regular['properties']['findings']['items']['anyOf'])

    def test_meeting_is_an_event_but_edition_is_not(self):
        r=dict(label=dict(year_field='meeting',dates={'meeting':'2026-10-28'}),
               information_dates=[group('event','Earlier matter','2023')],
               readings={k:{} for k in agent.C.READS},information_date_version=6)
        self.assertEqual(dates.catalogue_years(r),[2023,2026])
        approval.check_years(r,[2026])
        r['information_date_version']=5
        self.assertEqual(dates.catalogue_years(r),[2023])
        r.update(information_date_version=6,label=dict(year_field='reporting',dates={'reporting':'2026'}))
        r['information_dates']=[group('document','Edition','2026'),group('measurement','Population','2022')]
        self.assertEqual(dates.catalogue_years(r),[2022])
        with self.assertRaisesRegex(approval.ScopeHold,'Verified year outside'):
            approval.check_years(r,[2026])

    def test_large_review_keeps_real_addresses_within_bounded_opening(self):
        self.p['excerpts']={str(i):'A document from 2019 '*68 for i in range(1,28)}
        self.p['coverage']['pages']=27
        s=agent_source.Source(self.p)
        opening=s.text_opening()
        output,_=s.open(opening)
        self.assertEqual(len(output['text']),27)
        self.assertFalse(output['errors'])
        self.assertFalse(s.required(output['text']))
        self.assertTrue(s.required(opening[:-1]))
        judge=agent.opening(s,{'title':[dict(refs=[opening[0]])]})
        self.assertEqual(judge,opening)
        with patch.object(s,'view',return_value={'page':1}):
            more,views=s.open(['p1.image',*judge])
        self.assertIn('p1.image',views)
        self.assertEqual(more['text'],output['text'])
        self.assertFalse(more.get('remaining'))
        self.p['information_dates']=5
        self.assertLess(len(agent_source.Source(self.p).text_opening()),27)

    def test_long_scope_exclusion_requires_matching_blind_votes(self):
        self.p['relevance_review']=1
        self.p['excerpts']['1']+='\n'+'Agenda 2019\n'*1800
        initial,_=run(self.p)
        self.assertIn('screen_vote',initial[2]['text']['format']['schema']['properties'])
        other,_=run(self.p,self.vote)
        content=lambda step: json.loads(step[2]['input'][0]['content'][0]['text'])
        self.assertEqual(content(initial)['excerpts'],self.p['excerpts'])
        self.assertEqual(content(other),dict(content(initial),role='independent'))
        self.assertEqual(run(self.p,self.vote,self.vote)[1]['state'],'skipped')
        for vote in (dict(self.vote,screen_vote='review'),dict(self.vote,stamp='2018-12-22')):
            step,r=run(self.p,self.vote,vote)
            self.assertIsNone(r)
            self.assertNotIn('screen_vote',step[2]['text']['format']['schema']['properties'])
        for change in (dict(date_warnings=[1]),dict(require_year=False),dict(register_date='2021')):
            self.assertIsNone(dates.brief(agent_source.Source(dict(self.p,**change))))
        self.p['excerpts']['1']+='\nFunding 2024'
        self.assertIsNone(dates.brief(agent_source.Source(self.p)))

    def test_long_sample_locates_year_in_middle_and_stays_bounded(self):
        self.p['relevance_review']=1
        self.p['coverage']['pages']=100
        self.p['excerpts']={str(i):'Earlier proceedings\n'*100 for i in range(1,101)}
        self.p['excerpts']['52']+='\nFuture allocations in 2024\n'
        s=agent_source.Source(self.p)
        self.assertIsNone(dates.brief(s))
        opening=s.text_opening()
        output,_=s.open(opening)
        self.assertTrue(s.incomplete_original(opening))
        self.assertLessEqual(len(opening),agent_source.MAX_TOOLS)
        self.assertFalse(output.get('remaining'))
        self.assertIn('Future allocations in 2024',str(output['text']))
        self.assertLessEqual(sum(len(s.location(k)['text']) for k in opening),agent_source.MAX_CHARS)

    def test_duration_needs_start_unit_two_readers_and_source_ruling(self):
        self.p['relevance_review']=1
        self.p['excerpts']['1']='Lease starts on 15.11.2017 for 9 years'
        s=agent_source.Source(self.p)
        a=group('term','Lease','2017-11-15','P9Y',ref='t1:1-1',scope='fact')
        a['dates'][0]['printed']='15.11.2017'
        a['dates'][1]['printed']='9 years'
        seen=['t1:1-1']
        self.assertEqual(dates.checked(s,[a],seen),[a])
        self.assertEqual(dates.years([a]),list(range(2017,2027)))
        b=deepcopy(a)
        b['dates'][0]['value']='2017-01-01'
        self.assertEqual(dates.years([b]),list(range(2017,2026)))
        for k,v in (('printed','9 months'),('value','P8Y'),('printed','9')):
            bad=deepcopy(a)
            bad['dates'][1][k]=v
            self.assertFalse(dates.checked(s,[bad],seen))
        reads={k:dict(information_dates=[a],rows={}) for k in agent.C.READS}
        self.assertFalse(dates.confirmed(s,reads))
        reads['adjudicate']=dict(seen=seen,measurement_rulings=[
            dict(pair='0-0',heading='left',reason='Executed term begins on printed date')])
        self.assertEqual(dates.years(dates.confirmed(s,reads)),dates.years([a]))
        reads['independent']['information_dates']=[b]
        self.assertFalse(dates.confirmed(s,reads))

    def test_split_dates_require_explicit_period_and_link_review(self):
        self.p['relevance_review']=1
        s=agent_source.Source(self.p)
        def fact(kind,subject,*values):
            return group(kind,subject,*values,ref='t1:1-1',scope='fact')
        start=fact('event','Agreement','2017-06-01')
        end=fact('deadline','End','2027-05-31')
        term=fact('period','Agreement','2017-06-01','2027-05-31')
        for side,other in [agent.C.READS,agent.C.READS[::-1]]:
            facts=[start,end]
            reads={side:dict(information_dates=[term],rows={}),
                   other:dict(information_dates=facts,rows={})}
            pair,=dates.disputed(s,reads)
            self.assertFalse(dates.confirmed(s,reads))
            reads['adjudicate']=dict(seen=['t1:1-1'],measurement_rulings=[
                dict(pair=pair,heading='left',reason='Text links the operative agreement to its expiry')])
            self.assertEqual(dates.years(dates.confirmed(s,reads)),list(range(2017,2028)))
            for invalid in ([start],[start,dict(end,refs=['t2:1-1'])],[start,start,end],
                            [start,dict(end,kind='event')]):
                reads[other]['information_dates']=invalid
                self.assertFalse(dates.disputed(s,reads))
            reads[side]['information_dates']=facts
            self.assertFalse(dates.disputed(s,reads))


class DateReviewTests(TestCase):
    """Synthetic receipts. No provider or live archive."""
    def setUp(self):
        from .test_document_investigation import current
        from .test_agent import packet
        self.p=dict(current(packet('Council 2025\nCount 31.12.24 2023',
                                   'Borrowing 17.1.2016 for 15 years')),date_review=1)
        self.s=agent_source.Source(self.p)
        self.ref='t1:1-2'

    def reader(self,*groups):
        r=agent.review.reading(self.s,dict(submit(),information_dates=list(groups)),[self.ref])
        r['missing']=r['coverage']=[]
        return r

    def test_printed_dates_and_matching_components(self):
        for stamp,text in [('2024-12','(xii/2024)'),('2024-12-31','31 xii 2024')]:
            self.assertTrue(dates.calendar_literal(stamp,text))
            self.assertFalse(dates.literal(stamp,text,series=True))
            self.assertFalse(dates.calendar_literal(stamp.replace('2024','2023'),text))
        for text in ('31 xi 2024','29 ii 2023','31 xii 2024 2025','31 xii 24'):
            self.assertFalse(dates.calendar_literal('2024-11-30',text))

    def test_short_year_needs_two_readers_confirmed_anchor_and_original_ruling(self):
        cover=group('document','Council','2025',scope='document')
        measure=group('measurement','Count','2024-12-31','2023')
        measure['dates'][0]['printed']='31.12.24'
        reads={role:self.reader(cover,measure) for role in agent.C.READS}
        self.assertEqual(dates.years(dates.confirmed(self.s,reads)),[2023])
        pair,=dates.disputed(self.s,reads)
        vote=dict(pair=pair,heading='left',reason='unsupported century')
        reads['adjudicate']=dict(seen=[self.ref],measurement_rulings=[vote])
        self.assertEqual(dates.years(dates.confirmed(self.s,reads)),[2023])
        vote['reason']='Same annual count as the adjacent full 2023 observation.'
        self.assertEqual(dates.years(dates.confirmed(self.s,reads)),[2023,2024])
        reads['adjudicate']['seen']=[]
        self.assertEqual(dates.years(dates.confirmed(self.s,reads)),[2023])
        reads['independent']=self.reader(cover)
        self.assertFalse(dates.disputed(self.s,reads))

    def test_reordered_heading_requires_review_and_anchored_year(self):
        reads=dict(initial=self.reader(group('measurement','Count','2023')),
                   independent=self.reader(group('measurement','Count Council','2023')))
        self.assertFalse(dates.confirmed(self.s,reads))
        pair,=dates.disputed(self.s,reads)
        reads['adjudicate']=dict(seen=[self.ref],measurement_rulings=[
            dict(pair=pair,heading='left',reason='Verified the shared table heading')])
        self.assertEqual(dates.years(dates.confirmed(self.s,reads)),[2023])
        reads['independent']=self.reader(group('measurement','Count Council','2022'))
        self.assertFalse(dates.disputed(self.s,reads))

    def test_same_fact_different_role_needs_one_decision(self):
        reads={k:self.reader(group(kind,'Count','2023',scope='fact'))
               for k,kind in zip(agent.C.READS,['deadline','event'])}
        self.assertFalse(dates.confirmed(self.s,reads))
        pair,=dates.disputed(self.s,reads)
        vote=dict(pair=pair,heading='right',reason='Count observed in 2023')
        reads['adjudicate']=dict(seen=[self.ref],measurement_rulings=[vote])
        self.assertEqual(dates.confirmed(self.s,reads)[0]['kind'],'event')
        reads['adjudicate']['measurement_rulings'].append(dict(vote,heading='left'))
        self.assertFalse(dates.confirmed(self.s,reads))

    def test_missed_term_reopens_only_the_missing_original_without_votes(self):
        term=group('term','Borrowing','2016-01-17','P15Y',scope='fact',ref='t2:1-1')
        term['dates'][0]['printed']='17.1.2016'
        term['dates'][1]['printed']='15 years'
        reads={k:self.reader() for k in agent.C.READS}
        reads['independent'].update(information_dates=[term],notes=['private judgment'],seen=['t2:1-1'])
        step=agent.blind_followup(self.s,reads,{},[],False)
        data=test_catalogue.payload(step)
        self.assertEqual(data['delivered'],['t2:1-1'])
        self.assertNotIn('private judgment',str(data))
        self.assertNotIn('P15Y',str(data))
        answer=dict(submit(),information_dates=[deepcopy(term)])
        history={step[0]:{step[1]:answer}}
        self.assertIsNone(agent.blind_followup(self.s,reads,history,[],False))
        self.assertEqual(reads['initial']['seen'],[self.ref])
        self.assertFalse(dates.confirmed(self.s,reads))
        pair,=dates.disputed(self.s,reads)
        reads['adjudicate']=dict(seen=['t2:1-1'],measurement_rulings=[
            dict(pair=pair,heading='left',reason='Term and dated start linked in clause')])
        self.assertIn(2024,dates.years(dates.confirmed(self.s,reads)))

    def test_short_meeting_correction_keeps_context_and_stops_retries(self):
        from .test_document_investigation import current
        p,a=test_catalogue.CatalogueTests().sample()
        p=dict(current(p),date_review=1)
        p['excerpts']['1']='Meeting 12.6.25\nCount 2024'
        row=next(f for f in a['findings'] if f['field']=='date')
        row['printed']=a['date_observations'][0]['printed']='12.6.25'
        a['information_dates']=[group('measurement','Count','2024')]
        step,_=run(p,a)
        data=test_catalogue.payload(step)
        self.assertEqual(data['required'],['date'])
        self.assertIsNone(data['draft'])
        self.assertEqual(list(data['results']['text']),[self.ref])
        self.assertEqual(step[1],'initial')
        self.assertEqual(step[2]['max_output_tokens'],1536)
        _,held=run(p,a,a)
        self.assertEqual(held['state'],'held')
        self.assertIn('targeted correction',held['readings']['initial']['stopped'])
        correction=submit(dict(row,value='',printed='',status='absent',reason='Century unclear'))
        step,_=run(p,a,correction)
        self.assertEqual(step[1],'independent')
        self.assertNotIn('Century unclear',str(step))

    def test_old_meeting_requires_in_scope_information_and_stays_context_only(self):
        from .test_document_investigation import current
        p,a=test_catalogue.CatalogueTests().sample()
        p=dict(current(p),date_review=2,pdf_review=1)
        p['excerpts']['1']='Meeting 2015-06-12\nRights 2015 to 2024'
        f=next(f for f in a['findings'] if f['field']=='date')
        f.update(value='meeting:2015-06-12',printed='2015-06-12')
        a['date_observations'][0].update(normalized='2015-06-12',printed='2015-06-12')
        a['information_dates']=[group('period','Rights','2015','2024',scope='fact')]
        step,r=run(p,a,a)
        self.assertIsNone(step)
        self.assertEqual(r['label']['dates'],{'meeting':'2015-06-12'})
        self.assertEqual(r['classification'],'context_only')
        self.assertFalse(agent.review.source_review_allowed(r))
        approval.check_years(r,[2024])
        self.assertEqual(approval.eligible(p,r),[])
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(r,[2026])
        with self.assertRaisesRegex(ValueError,'Outside collection period'):
            approval.eligible(dict(p,date_review=1),r)
        with self.assertRaisesRegex(ValueError,'Outside collection period'):
            approval.eligible(p,dict(r,information_dates=[group('document','Rights','2024',scope='document')]))
