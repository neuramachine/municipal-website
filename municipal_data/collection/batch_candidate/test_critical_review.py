"""Mechanical review gates on synthetic originals. No provider or archive writes."""
import json
from copy import deepcopy
from unittest import TestCase

import ledger as L
from . import agent, agent_source as source, approval, collection_run, information_dates as dates, pricing
from .test_agent import run, submit
from . import test_catalogue
from .test_catalogue import payload
from .test_information_dates import group


class CriticalReview(TestCase):
    def setUp(self):
        self.p,self.a=test_catalogue.CatalogueTests().sample()
        self.p.update(pdf_review=1,review_format=source.SOL_FORMAT,catalogue_model=pricing.SOL,
            workspace_version=2,information_dates=6,date_review=2,critical_review=1,focused_review=1)
        self.a['information_dates']=[]

    def field(self,k):
        return next(r for r in self.a['findings'] if r['field']==k)

    def test_old_receipts_keep_old_instructions(self):
        p=dict(self.p)
        del p['critical_review']
        old,_=run(p)
        step,_=run(self.p)
        self.assertIn('Who may not do what',step[2]['instructions'])
        self.assertNotIn('Who may not do what',old[2]['instructions'])
        for version in (True,0,5,None):
            with self.assertRaises(ValueError):
                source.Source(dict(self.p,critical_review=version))

    def test_completed_subject_abstention_is_withheld_without_a_decision_release(self):
        from . import agent_review
        other=deepcopy(self.a)
        other['findings'].remove(self.field('topic'))
        self.field('topic')['essential']=True
        subject=dict(self.field('topic'),status='ambiguous',reason='Unclear purpose of the post')
        step,r=run(self.p,self.a,other,submit(subject))
        self.assertIsNone(step)
        self.assertEqual(r['classification'],'context_only',r['issues'])
        self.assertEqual(r['withheld_topics'],['employment'])
        self.assertNotIn('topic/employment',r['claims'])
        self.assertFalse(agent_review.source_review_allowed(r))
        self.assertEqual(approval.eligible(self.p,r),[])

    def test_government_exclusion_is_not_reported_as_a_missing_year(self):
        import sqlite3
        from contextlib import closing
        from unittest.mock import patch
        import ledger
        import merge_queue
        with closing(sqlite3.connect(':memory:')) as control:
            control.row_factory=sqlite3.Row
            control.executescript("""CREATE TABLE field_work(run,item);
                INSERT INTO field_work VALUES(1,27);
                CREATE TABLE runs(id,spec);
                INSERT INTO runs VALUES(1,'{"requireYear":true,"start":2023,"end":2026}');""")
            worker=sqlite3.connect(':memory:')
            worker.execute('CREATE TABLE docs(id,result)')
            result=agent.skipped(dict(external_exclusion=dict(initial={},independent={}),date=''),[],{})
            worker.execute('INSERT INTO docs VALUES(27,?)',(ledger.encode(result),))
            rows=[dict(item=27)]
            with patch.object(approval,'open_managed',return_value=worker):
                merge_queue.review_reasons(control,rows,True)
            self.assertIn('municipal relationship',rows[0]['reason'])
            self.assertNotIn('year',rows[0]['reason'])

    def test_optional_abstentions_keep_context_without_decision_privileges(self):
        for k in ('subtype','purpose'):
            self.field(k).update(status='absent',value='',refs=[])
        step,r=run(self.p,self.a,self.a)
        self.assertIsNone(step)
        self.assertEqual(r['classification'],'context_only',r['issues'])
        self.assertFalse(agent.review.source_review_allowed(r))
        self.assertEqual(approval.eligible(self.p,r),[])
        self.assertNotIn('subtype',r['claims'])
        self.assertNotIn('purpose',r['claims'])
        self.field('title').update(status='absent',value='',refs=[])
        _,blocked=run(self.p,self.a,self.a)
        self.assertIn('Unverified title',blocked['issues'])
        with self.assertRaises(ValueError):
            approval.eligible(self.p,blocked)

    def test_date_correction_preserves_the_second_reading_and_rejects_wrong_function(self):
        bad=deepcopy(self.a)
        bad['date_observations'][0]['function']='publication'
        task,_=run(self.p,bad)
        self.assertTrue(payload(task)['date_only'])
        self.assertIn('EXACTLY match the prefix',task[2]['instructions'])
        wrong=submit(self.field('date'),dates=bad['date_observations'])
        step,_=run(self.p,bad,wrong)
        self.assertIn('Final date check',payload(step)['correction']['instructions'])
        good=submit(self.field('date'),dates=self.a['date_observations'])
        step,_=run(self.p,bad,wrong,good)
        self.assertEqual(step[1],'independent')
        _,result=run(self.p,bad,wrong,good,self.a)
        self.assertEqual(result['claims']['date']['verified_by'],list(agent.C.READS))
        _,blocked=run(self.p,bad,wrong,wrong)
        self.assertEqual(blocked['state'],'held')
        self.assertNotIn('date',blocked['claims'])
        self.assertIn('Independent review did not start',collection_run.review_failure(self.p,blocked))
        _,second=run(self.p,self.a,bad,wrong,wrong)
        self.assertIn('independent, date',collection_run.review_failure(self.p,second))

    def test_failed_reply_is_distinct_from_an_independent_abstention_or_restriction(self):
        self.field('title').update(status='absent',value='',refs=[])
        _,held=run(self.p,self.a,self.a)
        self.assertIn('Unverified title',held['issues'])
        self.assertIsNone(collection_run.review_failure(self.p,held))
        self.field('use').update(value='restricted')
        _,restricted=run(self.p,self.a,self.a)
        self.assertEqual(restricted['state'],'held')
        self.assertIsNone(collection_run.review_failure(self.p,restricted))

    def test_repeated_dates_require_both_originals_and_a_real_ruling(self):
        a=group('deadline','Application deadline','2025-06-12',scope='fact')
        b=group('deadline','Last submission','2025-06-12',scope='fact',ref='t2:1-2')
        self.p['excerpts'].update({'1':'Application deadline\n2025-06-12','2':'Last submission\n2025-06-12'})
        s=source.Source(self.p)
        reads=dict(initial=dict(information_dates=[a]),independent=dict(information_dates=[b]))
        self.assertFalse(dates.confirmed(s,reads))
        pair=dates.disputed(s,reads)['0-0']
        self.assertTrue(pair['separate_citations'])
        ruling=dict(pair='0-0',heading='left',reason='Both headings describe the same application.')
        reads['adjudicate']=dict(seen=a['refs'],measurement_rulings=[ruling])
        self.assertFalse(dates.confirmed(s,reads))
        reads['adjudicate']['seen']=pair['refs']
        self.assertEqual(dates.confirmed(s,reads)[0]['kind'],'deadline')
        ruling['heading']='unresolved'
        self.assertFalse(dates.confirmed(s,reads))
        for alt in (dict(b,kind='measurement'),dict(b,dates=[dict(value='2025-06-13',printed='2025-06-13')]),
                    dict(b,dates=[dict(value='2025-06-12',printed='12/06/25')])):
            reads['independent']['information_dates']=[alt]
            self.assertFalse(dates.disputed(s,reads))

    def test_ambiguous_measurement_does_not_end_a_supported_sitting_early(self):
        _,r=run(self.p,self.a,self.a)
        s=source.Source(self.p)
        reads=r['readings']
        reads['initial'].update(information_dates=[group('measurement','Fees','2024')],date_check_refs=['t1:1-2'])
        self.assertFalse(dates.measurement_blocked(s,reads))
        reads['independent']['rows']['date']['value']='meeting:2025-06-15'
        self.assertTrue(dates.measurement_blocked(s,reads))

    def test_document_day_must_be_independent_and_cannot_overrule_measurements(self):
        self.field('role')['value']='other'
        self.field('date').update(value='',status='absent',printed='')
        self.a['date_observations'][0].update(function='document_dateline')
        self.a['information_dates']=[group('document','Meeting','2025-06-12',scope='document')]
        _,r=run(self.p,self.a,self.a)
        self.assertEqual(r.get('context_year'),2025)
        r['readings']['initial']['conditional_period']=True
        self.assertTrue(approval._dated_work_in_scope(r,[2025]))
        self.assertTrue(approval._scope_reassessment(self.p,r))
        self.assertFalse(approval._scope_reassessment(dict(self.p,date_warnings=[1]),r))
        approval.check_years(r,[2025])
        self.assertNotIn('date',r['claims'])
        for change in ({'partial_measurements':True},{'context_year':2024},{'context_year':None},
                       {'label':dict(r['label'],role='council_minutes')},{'validation':'validation_incomplete'}):
            with self.assertRaises(approval.ScopeHold):
                approval.check_years(dict(r,**change),[2025])
        r['readings']['independent']['rows']['date']['observations'][0]['normalized']='2025-06-13'
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(r,[2025])

    def test_old_dates_skip_only_after_clean_complete_review(self):
        self.a['information_dates']=[group('event','Meeting','2025-06-12',scope='fact')]
        _,r=run(self.p,self.a,self.a)
        p=dict(self.p,scope_years=[2026])
        r.update(state='held',issues=['Retention not established'])
        r['claims']['decision'].update(value='exclude',verified_by=['initial','adjudicate'])
        for k in agent.C.READS:
            r['readings'][k].pop('possible_overlap',None)
        self.assertTrue(collection_run.confirmed_outside(p,r,[2026]))
        self.assertFalse(collection_run.confirmed_outside(p,r,[2025]))
        for field in ('conditional_period','unresolved_measurements','possible_overlap','restriction'):
            copy=deepcopy(r)
            copy['readings']['independent'][field]=True
            self.assertFalse(collection_run.confirmed_outside(p,copy,[2026]))
        self.assertFalse(collection_run.confirmed_outside(dict(p,date_warnings=[1]),r,[2026]))
        r['claims']['decision']['verified_by']=['initial']
        self.assertFalse(collection_run.confirmed_outside(p,r,[2026]))

    def test_document_season_is_not_an_issue_or_measurement(self):
        self.p['excerpts']['1']='Meeting guide 2024/25\nNo issue date'
        self.field('role')['value']='other'
        self.field('date').update(value='',status='absent',printed='')
        self.a['date_observations']=[]
        season=group('document','Meeting guide','2024/2025',scope='document')
        season['dates'][0]['printed']='2024/25'
        self.a['information_dates']=[season]
        p=dict(self.p,critical_review=2)
        step,r=run(p,self.a,self.a)
        self.assertIsNone(step)
        self.assertEqual(dates.catalogue_years(r),[2024,2025])
        self.assertEqual(r['label']['dates'],{})
        self.assertEqual(r['classification'],'context_only')
        self.assertEqual(approval.eligible(p,r),[])
        approval.check_years(r,[2025])
        for alternative in (dict(season,kind='event',scope='fact'),dict(season,scope='section'),
                dict(season,dates=[dict(value='2024/2026',printed='2024/25')]),
                dict(season,dates=[dict(value='2024/2025',printed='2024/2025')])):
            self.assertFalse(dates.checked(source.Source(p),[alternative],season['refs']))
        # The original version remains reproducible. Only an authenticated
        # reassessment can preserve the two independently submitted literals.
        ruling=submit(*(v for v in self.a['findings'] if v['field'] not in ('date','use')))
        _,old=run(self.p,self.a,self.a,ruling)
        self.assertEqual(old['state'],'pending_approval')
        self.assertEqual(old['information_dates'],[])
        replies={k:{k:self.a} for k in agent.C.READS}
        self.assertEqual(approval._reviewed_edition(self.p,old,replies),r['information_dates'])
        self.assertFalse(approval._reviewed_edition(self.p,old,{'a':replies['initial']}))
        self.assertFalse(approval._reviewed_edition(self.p,old,dict(replies,extra=replies['independent'])))
        self.assertFalse(approval._reviewed_edition(dict(self.p,date_warnings=[1]),old,replies))
        self.assertEqual(old['information_dates'],[])

    def test_verified_negative_needs_complete_original_but_not_a_government_issuer(self):
        self.p.update(scope_years=[2026],require_year=True)
        self.p['excerpts']['1']='Meeting 2025-06-12\nAshdod district plan, parcel number 2026'
        b=self.p['bound']
        url='https://example.gov.il/plan.pdf'
        b.update(published=None,url=url,external_publication=dict(registered_name='Ashdod',
            candidate=b['city'],file=url,sha256=b['sha'],publisher_host='example.gov.il'))
        self.field('role')['value']='plan'
        self.field('issuer').update(status='absent',value='',refs=[])
        self.field('relationship').update(value='external_context',reason='The plan is about Ashdod')
        self.field('date').update(value='',status='absent',printed='')
        self.a['date_observations']=[]
        self.a['information_dates']=[group('document','Meeting','2025-06-12',scope='document')]
        p=dict(self.p,critical_review=2)
        first,_=run(p)
        self.assertIn('Judge jurisdiction independently',first[2]['instructions'])
        step,skipped=run(p,self.a,self.a)
        self.assertIsNone(step)
        self.assertEqual(skipped['state'],'skipped')
        self.assertEqual(skipped['scope']['date'],'information:2025')
        _,r=run(self.p,self.a,self.a)
        self.assertTrue(collection_run.confirmed_outside(self.p,r,[2026]),r['issues'])
        index=[dict(title='Separate meeting',date='2026-05-01')]
        self.assertTrue(collection_run.confirmed_outside(dict(self.p,meeting_index=index),r,[2026]))
        self.assertFalse(collection_run.confirmed_outside(dict(self.p,meeting_candidates=index),r,[2026]))
        self.assertFalse(collection_run.confirmed_outside(dict(self.p,register_date=index[0]),r,[2026]))
        self.assertEqual(r['state'],'held')
        with self.assertRaises(ValueError):
            approval.eligible(self.p,r)
        for change in (dict(conditional_period=True),dict(seen=['t1:1-2']),
                       dict(date_recheck=['t1:1-2']),dict(possible_overlap=True)):
            dirty=deepcopy(r)
            dirty['readings']['independent'].update(change)
            self.assertFalse(collection_run.confirmed_outside(self.p,dirty,[2026]))
        wrong=deepcopy(self.a)
        wrong['information_dates'].append(group('conditional','Potential renewal',scope='fact'))
        _,unresolved=run(p,self.a,wrong)
        self.assertEqual(unresolved['state'],'held')
        self.assertFalse(collection_run.confirmed_outside(p,unresolved,[2026]))
        _,current=run(dict(p,scope_years=[2025]),self.a,self.a)
        self.assertEqual(current['state'],'held')

    def test_month_evidence_needs_matched_print_and_complete_agreement(self):
        def cover(values):
            g=group('document','Work',scope='document')
            g['dates']=[dict(value=v,printed=t)for v,t in values]
            return g
        for original,values in [
                ('Work\nDecember2024',[('2024-12','December2024')]),
                ('Work\nמאי/2026',[('2026-05','מאי/2026')]),
                ('Work\nאפריל- מאי 2024',[('2024-04','אפריל- מאי 2024'),('2024-05','אפריל- מאי 2024')])]:
            self.p['excerpts']['1']=original
            g=cover(values)
            s=source.Source(dict(self.p,critical_review=2))
            self.assertFalse(dates.checked(source.Source(self.p),[g],g['refs']))
            self.assertEqual(dates.checked(s,[g],g['refs']),[g])
            self.assertFalse(dates.checked(s,[dict(g,kind='event',scope='fact')],g['refs']))
            wrong=cover([('2024-11',t)for v,t in values])
            self.assertFalse(dates.checked(s,[wrong],g['refs']))
        self.p['excerpts']['1']='Work October 2024\nUpdate July 2025'
        s=source.Source(dict(self.p,critical_review=2))
        a=('2024-10','October 2024')
        b=('2025-07','July 2025')
        first=cover([a,b])
        self.assertEqual(dates.checked(s,[cover([a]),cover([b])],first['refs']),[first])
        distinct=dates.checked(s,[cover([a]),dict(cover([b]),subject='Update')],first['refs'])
        self.assertEqual(len(distinct),2)
        self.assertFalse(dates.confirmed(s,dict(initial=dict(information_dates=[first]),
                         independent=dict(information_dates=distinct))))

    def test_scanned_opening_prompts_targeted_title_check_without_automatic_images(self):
        self.p['coverage']['ocr']=[1]
        step,_=run(dict(self.p,critical_review=2))
        self.assertIn('OCR can omit the heading',step[2]['instructions'])
        self.assertFalse(any(x['type']=='input_image' for x in step[2]['input'][0]['content']))
        second,_=run(dict(self.p,critical_review=2),self.a)
        self.assertEqual(second[1],'independent')
        self.assertEqual(sum(x['type']=='input_image' for x in second[2]['input'][0]['content']),1)
        self.assertIn('lost digit',second[2]['instructions'])
        self.p['coverage']['ocr']=[2]
        other,_=run(dict(self.p,critical_review=2),self.a)
        self.assertFalse(any(x['type']=='input_image' for x in other[2]['input'][0]['content']))
        self.p['coverage']['ocr']=[1]
        old,_=run(self.p)
        self.assertNotIn('OCR can omit the heading',old[2]['instructions'])
        prior,_=run(self.p,self.a)
        self.assertFalse(any(x['type']=='input_image' for x in prior[2]['input'][0]['content']))

    def government_action(self):
        self.p.update(critical_review=3,scope_years=[2024],require_year=True)
        self.p['excerpts']['1']='Approved 2024-02-08\nAshdod district plan, edition 2025-06-12'
        b=self.p['bound']
        url='https://example.gov.il/plan.pdf'
        b.update(published=None,url=url,external_publication=dict(registered_name='Ashdod',
            candidate=b['city'],file=url,sha256=b['sha'],publisher_host='example.gov.il'))
        self.field('role')['value']='plan'
        self.field('issuer').update(status='absent',value='',refs=[])
        self.field('relationship').update(value='external_context',reason='The plan applies to Ashdod')
        self.field('date').update(value='',status='absent',printed='')
        self.a['date_observations']=[]
        self.a['information_dates']=[group('document','Ashdod district plan','2025-06-12',scope='document'),
                                     group('event','Approved','2024-02-08',scope='fact')]

    def test_government_scope_instructions_never_require_authorship(self):
        self.government_action()
        self.p['critical_review']=4
        for ocr in ([],[1]):
            self.p['coverage']['ocr']=ocr
            for previous in [(),(self.a,)]:
                step,_=run(self.p,*previous)
                for provider in ('standard','codex'):
                    prompt=agent.for_transport(self.p,step[2],provider)['instructions']
                    self.assertIn('Judge two independent questions',prompt)
                    self.assertIn('Require a separate factual link to the municipality',prompt)
                    self.assertIn('Check jurisdiction first',prompt)
                    self.assertIn('Complete the\nsource coverage and use checks',prompt)
                    self.assertNotIn('Pair issuer',prompt)
                    self.assertNotIn('leave issuer and relationship absent',prompt)
                    self.assertNotIn('An issuer requires a supported relationship',prompt)
        self.p['coverage']['ocr']=[]
        _,r=run(self.p,self.a,self.a)
        self.assertEqual(approval.eligible(self.p,r),[])
        self.assertEqual(r['classification'],'context_only')
        self.assertIsNone(r['label']['issuer'])
        self.assertEqual(r['label']['relationship'],'external_context')
        self.assertFalse(agent.review.source_review_allowed(r))
        self.field('relationship').update(status='absent',value='',refs=[])
        _,r=run(self.p,self.a,self.a)
        self.assertNotIn('municipality',r['claims'])
        self.assertNotEqual(r['label']['relationship'],'hosted_only')
        self.assertEqual(r['state'],'held')

    def test_year_cell_requires_exact_link_and_two_matching_readings(self):
        import attribution
        url='https://example.org/a.pdf'
        row=attribution.register_row(
            b'<tr><td><a href="/a.pdf">Hearing 12.06.25</a></td><td>23.09.2025</td><td>2025</td></tr>',
            'https://example.org/list','example.org',url,whole_row=True,include_caption=True)
        self.assertEqual(row['caption'],'Hearing 12.06.25')
        self.p.update(critical_review=4,scope_years=[2025],require_year=True,
                      register_date=dict(row,document=self.p['bound']['sha']))
        self.p['excerpts']['1']='Ashdod Council meeting 12.06.25\nDiscussion about hiring'
        self.field('date')['printed']='12.06.25'
        obs=self.a['date_observations'][0]
        obs.update(printed='12.06.25',century=True)
        self.a['date_observations'].append(dict(obs,function='register',printed='2025',century=False,
            refs=['register_date'],reason='The heading and meeting date match the official year cell.'))
        step,_=run(self.p)
        self.assertIn('A posting',step[2]['instructions'])
        step,r=run(self.p,self.a,self.a)
        self.assertIsNone(step)
        self.assertEqual(r['label']['dates'],{'meeting':'2025-06-12'})
        self.assertTrue(approval._meeting_in_scope(r,{2025}))
        self.assertEqual(approval.eligible(self.p,r),[])
        missing=deepcopy(self.a)
        missing['date_observations']=[]
        next(f for f in missing['findings'] if f['field']=='date').update(value='',printed='',status='absent')
        step,_=run(self.p,self.a,missing)
        self.assertEqual(step[1],'adjudicate')
        _,disputed=run(self.p,self.a,missing,submit(*self.a['findings'],dates=self.a['date_observations']))
        self.assertFalse(disputed['date_gate_passed'])
        self.assertNotIn('date',disputed['claims'])
        for caption,cells in [('Hearing 12.06.25',['23.09.2025']),('Hearing 13.06.25',['2025']),
                ('Two meetings 12.06.25 and 15.06.25',['2025']),('Hearing 12.06.25',['2025','1925']),
                ('Hearing 12.06.25',['1925']),('Hearing',['12.06.25','2025'])]:
            reg=dict(row,document=self.p['bound']['sha'],caption=caption,cells=[caption]+cells)
            with self.subTest(caption=caption,cells=cells):
                task,_=run(dict(self.p,register_date=reg),self.a)
                self.assertEqual(payload(task)['required'],['date'])
        # A posting date is still not the meeting date.
        bad=deepcopy(self.a)
        bad['date_observations'][1]['printed']='23.09.2025'
        task,_=run(self.p,bad)
        self.assertEqual(payload(task)['required'],['date'])
        with self.assertRaises(ValueError):
            source.Source(dict(self.p,critical_review=3))

    def test_missing_year_is_not_a_skip_when_investigation_is_incomplete(self):
        self.government_action()
        self.p.update(critical_review=4)
        self.a['information_dates']=[]
        s=source.Source(self.p)
        reads={role:agent.review.reading(s,self.a,s.text_opening(role)) for role in agent.C.READS}
        self.assertFalse(agent.date_followup(s,reads))
        scope=agent.unavailable_year(s,reads)
        self.assertTrue(scope['insufficient_dates'])
        self.assertIn('Insufficient date evidence',agent.skipped(scope,[],{})['label']['uncertainty'])
        for k,v in (('possible_overlap',True),('unresolved_measurements',True),('seen',[]),
                    ('date_recheck',True),('conditional_period',True)):
            incomplete=deepcopy(reads)
            incomplete['independent'][k]=v
            self.assertTrue(agent.date_followup(s,incomplete))
            self.assertIsNone(agent.unavailable_year(s,incomplete))
        reads['initial']['rows']['date']['status']='ambiguous'
        self.assertIsNone(agent.unavailable_year(s,reads))

    def test_pending_jurisdiction_is_not_a_date_exclusion(self):
        for detail in ('Unverified relationship',agent.review.MUNICIPAL_EVIDENCE,
                       agent.review.GOVERNMENT_ATTRIBUTION,'Possible in-scope information. Verify the period.'):
            self.assertTrue(approval.earlier_hold_reason(detail).startswith(agent.INVESTIGATE))
        for detail in ('Verified year outside selected scope',agent.INSUFFICIENT_DATES,None):
            self.assertIsNone(approval.earlier_hold_reason(detail))

    def test_new_requests_reject_legacy_automatic_graphic_hints(self):
        from .test_document_investigation import current
        p=dict(current(self.p),critical_review=4,delivery_version=2)
        with self.assertRaisesRegex(ValueError,'graphic date page'):
            source.Source(dict(p,graphic_page=1))
        step,_=run(p)
        self.assertFalse(any(c['type']=='input_image' for c in step[2]['input'][0]['content']))

    def test_independent_original_preserves_detail_only_on_opened_pages(self):
        from .test_document_investigation import current
        p=dict(current(self.p),critical_review=4,delivery_version=2)
        for version,role,expected in [(3,'independent',dict(page=1,preview=True)),
                                      (4,'initial',dict(page=1,preview=True)),
                                      (4,'independent',dict(page=1))]:
            s=source.Source(dict(p,critical_review=version),role=role)
            self.assertEqual(s.view('p1.image'),expected)
            self.assertEqual(s.view('p1.region4'),dict(page=1,region=4))
            step,_=agent.read_role(s,role,None,{},[],False)
            self.assertFalse(any(x['type']=='input_image' for x in step[2]['input'][0]['content']))
        for version,expected in [(3,'offline:{"page":1,"preview":true}'),(4,'offline:{"page":1}')]:
            s=source.Source(dict(p,critical_review=version))
            trace=[dict(section='agent.001',stage='initial',views=['p1.image'])]
            step,_=agent.read_role(s,'independent',None,{'agent.001':{'initial':self.a}},trace,False)
            images=[x['image_url'] for x in step[2]['input'][0]['content'] if x['type']=='input_image']
            self.assertEqual(images,[expected])

    def test_archive_verifies_the_actual_image_detail_for_each_reading(self):
        from .test_document_investigation import current
        p=dict(current(self.p),critical_review=4,delivery_version=2,scope_years=[2025])
        self.field('role')['refs']=['p1.image']
        request=submit(inspect=['p1.image'],notes=['The opening layout is unclear in text.'])
        _,r=run(p,request,self.a,self.a)
        self.assertEqual(approval.eligible(p,r),[])
        evidence=r['readings']['independent']['rows']['role']['evidence']['p1.image']
        self.assertEqual(evidence,dict(page=1))
        evidence['preview']=True
        with self.assertRaisesRegex(ValueError,'Changed classification evidence'):
            approval.eligible(p,r)

    def test_independent_government_action_qualifies_without_issuer_or_issue_date(self):
        self.government_action()
        opening,_=run(self.p)
        self.assertIn('Prioritize the dated action',opening[2]['instructions'])
        step,r=run(self.p,self.a,self.a)
        self.assertIsNone(step)
        self.assertEqual(r['classification'],'context_only',r['issues'])
        self.assertEqual(r['label']['publisher'],'example.gov.il')
        self.assertIsNone(r['label']['issuer'])
        self.assertNotIn('issuer',r['claims'])
        self.assertEqual(r['label']['dates'],{})
        self.assertEqual(dates.catalogue_years(r),[2024])
        self.assertFalse(agent.review.source_review_allowed(r))
        self.assertEqual(approval.eligible(self.p,r),[])
        r['readings']['initial']['conditional_period']=True
        approval.check_years(r,[2024])
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(r,[2025])

    def test_saved_government_sources_follow_the_reader_not_sorted_json_keys(self):
        self.government_action()
        refs = ['t1:2-2', 't1:1-2']
        self.field('relationship')['refs'] = refs
        _, live = run(self.p, self.a, self.a)
        saved = json.loads(L.encode(live))
        self.assertEqual(saved['claims']['municipality']['sources'], refs)
        self.assertEqual(approval.eligible(self.p, saved), [])
        for change in ('sources', 'missing', 'altered', 'duplicated'):
            bad = deepcopy(saved)
            row = bad['readings']['initial']['rows']['relationship']
            if change == 'sources':
                bad['claims']['municipality']['sources'].reverse()
            elif change == 'missing':
                del row['evidence'][refs[0]]
            elif change == 'altered':
                row['evidence'][refs[0]]['text'] = 'Other city'
            else:
                row['refs'].append(refs[0])
            with self.assertRaises(ValueError):
                approval.eligible(self.p, bad)

    def test_government_issuer_abstention_never_supplies_missing_provenance(self):
        self.government_action()
        _,r=run(self.p,self.a,self.a)
        for key in ('relationship','decision','issuer'):
            bad=deepcopy(r)
            bad['readings']['independent']['rows'][key]['status']='conflict'
            with self.assertRaises(ValueError):
                approval.eligible(self.p,bad)
        for key,value in [('candidate','Elsewhere'),('sha256','changed'),('publisher_host','other.gov.il')]:
            bad=deepcopy(self.p)
            bad['bound']['external_publication'][key]=value
            with self.assertRaises(ValueError):
                approval.eligible(bad,r)
        for field in ('issuer','title'):
            bad=deepcopy(r)
            bad['label'][field]='Guessed'
            with self.assertRaises(ValueError):
                approval.eligible(self.p,bad)
        self.field('use').update(value='restricted')
        _,restricted=run(self.p,self.a,self.a)
        self.assertEqual(restricted['state'],'held')

    def test_old_government_hold_reassessed_only_with_separate_in_scope_information(self):
        self.government_action()
        old=dict(self.p,critical_review=2)
        first,_=run(old)
        self.assertNotIn('Prioritize the dated action',first[2]['instructions'])
        _,saved=run(old,self.a,self.a)
        original=deepcopy(saved)
        self.assertEqual(saved['state'],'held')
        self.assertTrue(approval._external_reassessment(old,saved))
        new=approval._external_context(old,saved)
        self.assertEqual(new['claims'],saved['claims'])
        self.assertEqual(approval.eligible(old,new),[])
        self.assertFalse(agent.review.source_review_allowed(new))
        self.assertEqual(original,saved)
        self.assertFalse(approval._external_reassessment(dict(old,scope_years=[2025]),saved))
        self.assertFalse(approval._external_reassessment(old,dict(saved,issues=saved['issues']+['Unverified title'])))
        self.assertFalse(approval._external_reassessment(old,dict(saved,information_dates=saved['information_dates'][:1])))

    def test_final_review_keeps_the_context_limit_on_the_offered_decision(self):
        self.government_action()
        self.field('decision').update(value='retain_context',reason='Substantive local content, issuer unknown')
        step,_=run(self.p,self.a,self.a)
        request=payload(step)
        self.assertEqual(request['disputes']['decision'][0]['value'],'retain_context')
        self.assertNotIn('Substantive local content',str(request))
        self.assertEqual(request['required'],['decision'])
        reply=submit(self.field('decision'))
        _,r=run(self.p,self.a,self.a,reply)
        self.assertEqual(r['classification'],'context_only',r['issues'])
        self.assertEqual(approval.eligible(self.p,r),[])
        self.assertFalse(agent.review.source_review_allowed(r))
        step,_=run(dict(self.p,critical_review=2),self.a,self.a)
        self.assertEqual(payload(step)['disputes']['decision'][0]['value'],'retain')

    def test_repeated_action_cannot_create_two_approvals_or_hide_a_separate_action(self):
        p=dict(self.p,critical_review=3,scope_years=[2025],scope_investigation=2)
        s=source.Source(p)
        def action(label):
            return group('event',label,'2025-02-07',scope='fact',ref='p1.image')
        reads=dict(initial=dict(information_dates=[action('Approved'),action('Signed')]),
                   independent=dict(information_dates=[action('Approval'),action('Adopted'),action('Signature')]))
        reads['adjudicate']=dict(seen=['p1.image'],measurement_rulings=[
            dict(pair='0-0',heading='right',reason='Same approval'),
            dict(pair='0-1',heading='left',reason='Another wording of the approval'),
            dict(pair='1-2',heading='right',reason='Separate signature')])
        self.assertEqual([g['subject'] for g in dates.confirmed(s,reads)],['Approval','Signature'])
        self.assertEqual(len(dates.confirmed(source.Source(dict(p,critical_review=2)),reads)),3)

    def test_later_certification_requires_its_own_source_ruling(self):
        self.government_action()
        self.p.update(critical_review=4,scope_investigation=2)
        self.p['excerpts']['1']='Ashdod district plan approved 2022-02-08\nCertified by the chair 2024-03-06'
        self.a['information_dates']=[group('event','approved','2022-02-08',scope='fact'),
                                     group('event','Certified','2024-03-06',scope='fact')]
        other=deepcopy(self.a)
        other['information_dates'][1]['subject']='Certified by the chair'
        turns=(submit(),self.a,other)
        step,_=run(self.p,*turns)
        self.assertEqual(step[1],'adjudicate')
        self.assertIn('Evaluate each action separately',step[2]['instructions'])
        self.assertNotIn('same measured information',step[2]['instructions'])
        old,_=run(dict(self.p,critical_review=3),*turns)
        self.assertIn('same measured information',old[2]['instructions'])
        def decide(heading,reason):
            ruling=dict(pair='1-1',heading=heading,reason=reason)
            judge=dict(submit(self.field('title')),measurement_rulings=[ruling])
            return run(self.p,*turns,judge)[1]
        accepted=decide('right','The chair certified on the later day.')
        self.assertEqual([(g['subject'],g['dates'][0]['value']) for g in accepted['information_dates']],
                         [('approved','2022-02-08'),('Certified by the chair','2024-03-06')])
        self.assertEqual(accepted['label']['dates'],{})
        approval.check_years(accepted,[2024])
        unresolved=decide('unresolved','The second label is unclear.')
        with self.assertRaises(approval.ScopeHold):
            approval.check_years(unresolved,[2024])

    def test_missing_image_action_gets_one_blind_check_without_disclosing_other_vote(self):
        from .test_document_investigation import current
        from .test_agent import packet
        p=dict(current(packet('Seal','Conditions')),critical_review=3,
               date_review=2,workspace_version=2,scope_investigation=2,scope_years=[2025])
        s=source.Source(p)
        action=group('event','Adopted','2025-04-11',scope='fact',ref='p1.image')
        def read(*groups):
            return dict(information_dates=list(groups),coverage=[],missing=[],seen=[],rows={})
        reads=dict(initial=read(),independent=read(action))
        trace=[]
        self.assertIsNone(agent.blind_followup(source.Source(dict(p,critical_review=2)),reads,{},trace,False))
        step=agent.blind_followup(s,reads,{},trace,False)
        self.assertEqual(step[1],'initial')
        self.assertEqual(payload(step)['delivered'],['t1:1-1','p1.image'])
        self.assertNotIn('Adopted',str(payload(step)))
        self.assertNotIn('2025-04-11',str(payload(step)))
        self.assertFalse(dates.confirmed(s,reads))
        answer=dict(submit(),information_dates=[deepcopy(action)])
        agent.blind_followup(s,reads,{step[0]:{step[1]:answer}},trace,False)
        self.assertEqual(dates.confirmed(s,reads)[0]['dates'],action['dates'])
        self.assertIsNone(agent.blind_followup(s,reads,{},[],False))

    def test_term_retains_original_stamp_and_duration_through_blind_review(self):
        from .test_document_investigation import current
        from .test_agent import packet
        p=dict(current(packet('Seal','Borrowing for 15 years')),critical_review=2,
               date_review=2,workspace_version=2,scope_investigation=2)
        s=source.Source(p)
        term=group('term','Borrowing','2016-01-17','P15Y',scope='fact')
        term['refs']=['p1.image','t2:1-1']
        term['dates'][0]['printed']='17.1.2016'
        term['dates'][1]['printed']='15 years'
        refs=term['refs']
        self.assertEqual(dates.checked(s,[term],refs),[term])
        self.assertFalse(dates.checked(s,[term],refs[:1]))
        legacy=source.Source(dict(p,critical_review=1))
        self.assertEqual(dates.checked(legacy,[term],refs)[0]['refs'],refs[:1])
        def read(*groups):
            return dict(information_dates=list(groups),coverage=[],missing=[],seen=refs,
                        notes=['private interpretation'],rows={})
        reads=dict(initial=read(),independent=read(term))
        trace=[]
        step=agent.blind_followup(s,reads,{},trace,False)
        self.assertEqual(step[1],'initial')
        request=payload(step)
        self.assertTrue(set(refs)<=set(request['delivered']))
        self.assertNotIn('private interpretation',str(request))
        self.assertNotIn('P15Y',str(request))
        self.assertEqual(sum(v['type']=='input_image' for v in step[2]['input'][0]['content']),1)
        answer=dict(submit(),information_dates=[deepcopy(term)])
        agent.blind_followup(s,reads,{step[0]:{step[1]:answer}},trace,False)
        self.assertEqual(trace[0]['views'],['p1.image'])
        self.assertIn('t2:1-1',trace[0]['ranges'])
        self.assertFalse(dates.confirmed(s,reads))
        self.assertFalse(agent.blind_followup(s,reads,{},[],False))
        pair,=dates.disputed(s,reads)
        reads['adjudicate']=dict(seen=refs[:1],measurement_rulings=[
            dict(pair=pair,heading='left',reason='Action on the stamp triggers the duration in the clause')])
        self.assertFalse(dates.confirmed(s,reads))
        reads['adjudicate']['seen']=refs
        self.assertIn(2024,dates.years(dates.confirmed(s,reads)))
