import unittest
from copy import deepcopy

import date_search as search
import pending_review as pending
import ledger as L
import dashboard
import exploration
from batch_candidate import test_catalogue


class Years(unittest.TestCase):
    def test_search_years_do_not_change_approval_or_bridge_measurements(self):
        meta=dict(verified_source_dates={'reporting':'2025'},catalog_year_strings=['2020','2023'],
                  information_dates=[dict(kind='measurement',dates=[dict(value='2020'),dict(value='2023')]),
                    dict(kind='document',scope='document',dates=[dict(value='2026-01')])])
        before=deepcopy(meta)
        years,roles=search.projection(meta,{})
        self.assertEqual(years,['2020','2023','2025','2026'])
        self.assertEqual(roles['reporting'],['2025'])
        self.assertEqual(roles['document'],['2026-01'])
        self.assertEqual(meta,before)

    def test_separate_publication_requires_both_readings_and_same_document(self):
        title='Annual edition 2026'
        observation=dict(function='publication',normalized='2026-03-12',printed='12 במרץ 2026',refs=['p1.image'])
        row=dict(date=dict(observations=[observation]),
                 title=dict(value=title,status='supported',evidence={'p1.image':{}}))
        r=dict(label=dict(title=title,dates={}),readings={k:dict(rows=deepcopy(row)) for k in ('initial','independent')})
        m=dict(catalog_year_strings=['2025'],verified_source_dates={})
        self.assertEqual(search.projection(m,r),(['2025','2026'],{'publication':['2026-03-12']}))
        r['label']['dates']={'meeting':'2027-01-02'}
        self.assertIsNone(search.publication(r))
        r['label']['dates']={}
        independent=r['readings']['independent']['rows']
        for obs in ([],[observation,observation],[dict(observation,printed='12 במרץ 2023')],
                    [dict(observation,refs=['p3.image'])],[dict(observation,error='invalid')]):
            independent['date']['observations']=obs
            self.assertIsNone(search.publication(r))
        independent['date']['observations']=[dict(observation,printed='2026 במרץ12')]
        self.assertEqual(search.publication(r),'2026-03-12')
        independent['title']['evidence']={'p2.image':{}}
        self.assertIsNone(search.publication(r))

    def test_short_meeting_date_needs_two_original_anchors(self):
        day='meeting:2025-07-02'
        anchor=dict(function='document_dateline',printed='10.07.2025',normalized='2025-07-10',
                    century=True,refs=['t1'])
        obs=dict(function='meeting',normalized='2025-07-02',printed='02.07.25',century=False,refs=['t1'])
        row=dict(status='supported',printed='02.07.25',value=day,observations=[obs,anchor],
                 evidence={'t1':dict(page=1,text='10.07.2025 meeting 02.07.25')})
        rows=[row,deepcopy(row)]
        self.assertTrue(pending.valid_date(day,'meeting 02.07.25',1,rows))
        self.assertFalse(pending.valid_date(day,'meeting 02.07.25',2,rows))
        self.assertFalse(pending.valid_date(day,'meeting 02.07.25'))
        self.assertFalse(pending.valid_date(day,'meeting 03.07.25',1,rows))
        rows[1]['observations'].pop()
        self.assertFalse(pending.valid_date(day,'meeting 02.07.25',1,rows))

    def test_audit_retains_date_role_disagreement(self):
        from types import SimpleNamespace
        expected=dict(title='Title',issuer='Council',role='other',date='')
        proof=dict(names=['Town'],expected=expected,related={'publication':['2026-01-06']})
        answer={k:dict(value=v,quote=v+' printed evidence',page=1)
                for k,v in dict(expected,municipality='Town').items()}
        answer.update(verdict='confirmed',reason='Original seen',date=dict(value='',quote='',page=0))
        source=SimpleNamespace(opened={1})
        self.assertEqual(pending.audit_issues(answer,proof,source),[])
        answer['date']=dict(value='issued:2026-01-06',quote='06.01.2026',page=1)
        self.assertIn('date role',pending.audit_issues(answer,proof,source)[0])
        self.assertEqual(expected['date'],'')

    def test_storage_filter_coverage_and_backfill(self):
        case=test_catalogue.CatalogueTests()
        self.addCleanup(case.doCleanups)
        _,item=case.run_scholarship()
        db=case.db
        self.assertTrue(search.available(db))
        self.assertEqual(item['step'],'done')
        row=db.execute('SELECT * FROM document_date_search WHERE item=?',(item['id'],)).fetchone()
        self.assertEqual(row['sha'],item['sha'])
        # A supplementary publication is a search hit only. It cannot fill a coverage gap.
        with db:
            search.save(db,item,row['signature'],['2029'],{'publication':['2029-01-01']})
        q=dict(view='documents',city=item['city'],year='2029')
        results=dashboard.listing(db,q)['items']
        self.assertIn(item['id'],[x['id'] for x in results])
        packet=exploration.coverage(case.control,db,dict(id=1,spec=dict(
            city=item['city'],start=2029,end=2029,gap='')),[])
        self.assertEqual(packet['archive'][0]['types'],{})
        self.assertEqual(sum(packet['relatedYears'][0]['types'].values()),1)
        with db:
            db.execute("UPDATE document_date_search SET signature='stale'")
        self.assertNotIn(item['id'],[x['id'] for x in dashboard.listing(db,q)['items']])
        self.assertEqual(search.rebuild(db,apply=True)['checked'],1)
        self.assertEqual(dict(db.execute('SELECT * FROM document_date_search WHERE item=?',
                                         (item['id'],)).fetchone()),dict(row))
        self.assertEqual(item,L.get(db,'items',item['id']))

class CoverageRelevance(unittest.TestCase):
    def test_only_authenticated_relevance_restores_secondary_years(self):
        import sqlite3
        from unittest.mock import patch
        from batch_candidate import approval,contract
        entry=(17,['2021','2023','2024'],{'publication':['2024-01-03'],'effective':['2023-06-23']})
        for packet,tamper,expected in [
                ({},False,({2024},{2023})),
                ({'date_relevance':1},False,({2023,2024},set())),
                ({'date_relevance':1},True,({2024},{2023}))]:
            worker=sqlite3.connect(':memory:')
            worker.execute('create table docs(id,seal,packet)')
            seal=contract.digest(packet)
            worker.execute('insert into docs values(17,?,?)',(seal,L.encode(dict(packet,changed=True) if tamper else packet)))
            with patch.object(approval,'open_managed',return_value=worker):
                self.assertEqual(search.coverage_leads(entry,seal,{2023,2024},{2021}),expected)
        with patch.object(approval,'open_managed',side_effect=ValueError):
            self.assertEqual(search.coverage_leads(entry,'missing',{2023},{2021}), (set(),{2023}))
