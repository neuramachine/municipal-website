"""Offline annual workbook selection and independent coverage checks."""
from copy import deepcopy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import openpyxl

from . import agent, agent_source as source, sheet_screen
from .test_workspace import units, payload
import pymupdf


class AnnualTables(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder/'source.xlsx'
        self.book = openpyxl.Workbook()
        self.book.remove(self.book.active)
        for title in ('2020','2024','2022','Notes'):
            sheet = self.book.create_sheet(title)
            sheet.append(['Period', 'Reading'])
            sheet.append(['01/'+title, 2024])
            sheet.append(['02/'+title, 17.2])
        self.book['2022']['A3'] = date(2024,1,1)
        self.p = units(*[s.title+'\nData' for s in self.book])
        self.p.update(unit_delivery=1, focused_review=1, direct_cells=1)

    def seal(self, **options):
        self.book.save(self.path)
        with patch.object(source.L,'original',return_value=self.path):
            source.seal_scope(self.p,1,item={'id':1},**options)

    def test_mixed_and_unknown_kept_and_other_cells_available(self):
        self.seal()
        self.assertEqual(self.p['sheet_screen']['skipped'],['1'])
        for role in agent.C.READS:
            s = source.Source(self.p,role=role)
            step,_ = agent.read_role(s,role,None,{},[],False)
            data = payload(step)
            self.assertEqual(set(data['results']['text']),{'t2:1-2','t3:1-2','t4:1-2'})
            self.assertNotIn('all_units_supplied',data)
            self.assertFalse(s.required(data['results']['text']))
            self.assertIn('t1:1-2',s.open(['t1'])[0]['text'])
            self.assertTrue(s.required(['t2:1-2']))

    def test_print_mapping_and_replay(self):
        del self.p['literal_cells'], self.p['direct_cells']
        self.p['coverage']['pages']=28
        images=self.p['images']={f'p{i}.image':dict(page=i) for i in range(1,29)}
        with pymupdf.open() as pdf:
            for _ in range(28):
                pdf.new_page()
            pdf.set_toc([[1,s.title,1+n*7] for n,s in enumerate(self.book)])
            pdf.save(self.folder/'source.pdf')
        with patch.object(source.office_pages,'printed') as printed:
            printed.return_value.__enter__.return_value=(self.folder,images)
            self.seal()
            original=deepcopy(self.p)
            del self.p['sheet_screen']
            self.seal(previous=original)
            self.assertEqual(self.p,original)
            s=source.Source(self.p)
            self.assertEqual(s.next_coverage(()),[f'p{i}.image' for i in range(8,14)])
            self.assertEqual(len(s.required(())),21)
            self.assertEqual(s.open(['p3.image'])[1],{'p3.image':images['p3.image']})
            self.p['sheet_screen']['sheets'][0]['last']=12
            with self.assertRaises(ValueError):
                source.Source(self.p)
            del self.p['sheet_screen']
            self.book['2020'].title='2019'
            self.seal()
            self.assertNotIn('sheet_screen',self.p)

    def test_no_scope_change_on_replay_or_unrestricted_collection(self):
        with patch.object(sheet_screen,'screen',side_effect=AssertionError):
            self.seal(previous=deepcopy(self.p))
            self.p['require_year']=False
            self.seal()
        self.assertNotIn('sheet_screen',self.p)

    def test_no_positive_year_keeps_full_workbook(self):
        self.p['scope_years']=[2025]
        self.seal()
        self.assertNotIn('sheet_screen',self.p)

    def test_uncertain_rows_and_secondary_dates(self):
        for value in ('03/2024', 'reported in 2024', '=Other!A1', date(2024,1,1), None):
            with self.subTest(value=value):
                self.book['2020']['B3']=value
                self.seal()
                self.assertNotIn('sheet_screen',self.p)
        self.book['2020']['B3']=17.2
        self.book['2020']['B3'].number_format='General'
        self.book['2020'].append(['Total','=SUM(B2:B3)'])
        self.seal()
        self.assertEqual(self.p['sheet_screen']['skipped'],['1'])

    def test_scoped_approval_still_needs_independent_date_evidence(self):
        from .test_workspace import group, run, submission, approval
        self.p=units('Annual budget 2023\nCouncil employment allocations','Multi-year funding\n2023 2024',
                     'Hiring plan\n2023\t2024\nTown staff\t3\t4\n', '2020\n01/2020\n02/2020')
        self.p.update(unit_delivery=1, focused_review=1, direct_cells=1)
        self.book.move_sheet('2020',offset=3)
        self.seal()
        self.assertEqual(self.p['sheet_screen']['skipped'],['4'])
        answer=submission(group('measurement','Hiring plan','2023','2024',ref='t3:1-2'))
        for fact in answer['information_dates']:
            fact['relevance']='substantive'
        step,result=run(self.p,answer,answer,submission(final=True))
        self.assertIsNone(step)
        self.assertEqual(result['state'],'pending_approval')
        self.assertEqual(result['topic_coverage'],'partial')
        self.assertEqual(result['classification'],'context_only')
        approval.check_years(result,{2024})
        for role in agent.C.READS:
            self.assertNotIn('t4:1-3',result['readings'][role]['seen'])
