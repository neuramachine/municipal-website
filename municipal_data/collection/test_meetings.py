"""Real discovery, extraction, archive lookup and scheduler on temporary databases."""
import unittest
from unittest.mock import patch
import pymupdf

import final_results
import ledger as L
import meetings
import merge_queue
import process
import test_runs

CITY=test_runs.CITY
TEXT='Members discussed the separate funding request to replace all broken street lights along the main road.'
REGISTER=b'<a href="/annex.pdf">Council attachment 48</a><a href="/record.pdf">Council meeting 48</a>'


def pdf(text):
    with pymupdf.open() as d:
        d.new_page().insert_textbox((20,20,500,500),text)
        return d.tobytes()


class Related(unittest.TestCase):
    def setUp(self):
        self.case=test_runs.Controls()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.f=self.case.fixture
        self.db=self.case.db
        self.arc=self.f.arc
        with self.db:
            self.db.execute("UPDATE authorities SET home='https://other.test/' WHERE city<>?",(CITY,))
        self.f.poll(self.f.route('register',test_runs.INDEX),REGISTER,'text/html')
        self.source=self.db.execute("SELECT id FROM sources WHERE url LIKE '%/annex.pdf'").fetchone()[0]

    def child(self,text=TEXT):
        i=self.f.poll(self.source,pdf(text))['item']
        process.process(self.db,L.get(self.db,'items',i))
        self.item=L.get(self.db,'items',i)
        return meetings.related(self.db,self.item)

    def parent(self,doc='parent',city=CITY,year=2021,printed=True,shared=True,text=TEXT):
        stamp=f'{year}-05-12'
        title='Council minutes 48'
        body=title+'\n'+(stamp if printed else '')+'\n'+text
        meta=dict(verified_source_dates=dict(meeting=stamp),publisher_title=title)
        path=self.f.root/(doc+'.pdf')
        path.write_bytes(pdf(body))
        with self.arc:
            self.arc.execute('INSERT INTO documents VALUES(?,?,?,?,1,1,?,?,?,?,?)',
                (doc,city,str(path),L.digest(path),len(body),'native_text_indexed','', 'municipal_archive_verified',L.encode(meta)))
            self.arc.execute('INSERT INTO pages VALUES(?,1,?)',(doc,body))
            url='https://example.test/'+('record.pdf' if shared else doc+'-moved.pdf')
            self.arc.execute("INSERT INTO source_urls VALUES(?,?,'{}')",(url,doc))
        with self.db:
            meetings.parent_arrived(self.db,city,doc)

    def test_late_parent_moved_and_repeated_number(self):
        self.assertIsNone(self.child())
        self.parent(city='Another Borough',doc='foreign',shared=False)
        self.assertIsNone(meetings.related(self.db,self.item))
        self.parent(shared=False)
        self.assertEqual(meetings.related(self.db,self.item)['date'],'2021-05-12')
        self.parent(doc='other',year=2022)
        self.assertIsNone(meetings.related(self.db,self.item))
        self.assertEqual(L.get(self.db,'items',self.item['id']),self.item)

    def test_number_and_folder_alone_do_not_link(self):
        self.parent(text='A different project')
        self.assertIsNone(self.child())

    def test_shared_host_cannot_supply_attribution(self):
        with self.db:
            self.db.execute("UPDATE authorities SET home='https://example.test/'")
        self.parent()
        self.assertIsNone(self.child())

    def test_missing_date_does_not_link(self):
        self.parent(printed=False)
        self.assertIsNone(self.child())

    def test_repeat_listing_preserved_and_skip_is_run_local(self):
        self.f.poll(self.f.route('register',test_runs.INDEX+'?second'),REGISTER,'text/html')
        self.assertEqual(self.db.execute("SELECT count(*) FROM publication_members WHERE url LIKE '%/annex.pdf'").fetchone()[0],2)
        self.parent()
        self.assertTrue(self.child()['capture'])
        spec=dict(city=CITY,workflow='complete',lanes=['classify'],undated=True,sectional=True,
                  classModel='gpt-5.4-mini',classEffort='medium',grantUntil='2099-01-01',budgetCents=240,
                  start=2023,end=2025,reviewBeforeMerge=True)
        run=self.case.command('start',spec=spec,allowAPI=True,availableCents=240,apiKey='sk-'+'test'*6,
                              shareOriginals=True,allowStore=False)['id']
        with patch('review_model.HTTPSConnection',side_effect=AssertionError('Unexpected inference')):
            self.case.tick()
            self.case.tick()
        self.assertEqual(self.case.job(run)['status'],'finished')
        self.assertEqual(self.case.job(run)['outside'],1)
        skipped=merge_queue.queue(self.db,run,control=self.case.control,status='skipped')
        self.assertEqual(skipped[0]['item'],self.item['id'])
        self.assertEqual(self.case.control.execute('SELECT count(*) FROM verification_jobs').fetchone()[0],0)
        row=final_results.results(self.db,self.case.control,dict(run=run))['files'][0]
        self.assertEqual(row['meeting']['parent'],'parent')
        self.assertIn('Classification skipped',row['reason'])
        self.assertFalse(row['dates'])
        self.assertEqual(L.get(self.db,'items',self.item['id']),self.item)
        # Changing years must reach ordinary classification without resetting the original.
        self.case.command('start',spec=dict(spec,start=2021),allowAPI=True,availableCents=240,
                          apiKey='sk-'+'test'*6,shareOriginals=True,allowStore=False)
        with patch('verification.classify',return_value=dict(stage='staged',classified=True)) as dispatch:
            self.case.tick()
            dispatch.assert_called_once()

    def test_existing_pending_meeting_is_reversible_without_losing_opinion(self):
        self.parent()
        self.child()
        i=self.item['id']
        run=self.case.start(start=2023,end=2025)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            merge_queue.stage(self.db,self.item,run=run,update=dict(title='Attachment',role='other',
                dates={},field_review=dict(resolution=dict(classification='context_only'))))
        before=merge_queue.detail(self.db,i)
        def refresh():
            with self.db:
                meetings.refresh(self.db,L.get(self.db,'items',i))
        refresh()
        refresh()
        self.assertEqual(merge_queue.queue(self.db),[])
        skipped=merge_queue.queue(self.db,control=self.case.control,status='skipped')
        self.assertEqual([r['item'] for r in skipped],[i])
        self.assertEqual(skipped[0]['meeting']['date'],'2021-05-12')
        with self.assertRaises(ValueError):
            self.case.command('returnMeeting',item=i,signature='stale')
        self.case.command('returnMeeting',item=i,signature=before['signature'])
        refresh()
        self.assertEqual(merge_queue.detail(self.db,i),before)

    def test_independent_agent_choices_preserve_context_only(self):
        from batch_candidate import test_agent as fixture, agent, agent_source
        self.child('Agenda motion attached to session 48')
        self.parent(shared=False)
        with self.arc:
            self.arc.execute("""UPDATE documents SET metadata_json=json_set(metadata_json,
                '$.collection_evidence.archive_class','verified') WHERE id='parent'""")
        choices=meetings.candidates(self.item)
        self.assertEqual(len(choices),1)
        p=dict(fixture.packet(),agent_policy=agent_source.V464,meeting_candidates=choices,require_year=True,scope_years=[2021])
        self.assertFalse(agent.can_check_absence(agent_source.Source(p)))
        response=dict(fixture.reading(day='',title='Attachment to session 48'),notes=['attachment/parent'])
        step,_=fixture.run(p)
        self.assertIn('meeting_candidates',L.encode(step))
        step,result=fixture.run(p,response,response,fixture.judge())
        self.assertIsNone(step)
        link=meetings.reader_link(self.item,p,result)
        self.assertEqual(link['date'],'2021-05-12')
        current=dict(p,agent_policy=agent_source.V5,meeting_index=meetings.catalogue(self.item),
                     meeting_candidates=[])
        association=fixture.row('attachment','parent',fixture.IMAGE,reason='Session stated on the original')
        final=fixture.reading(association,day='')
        search=fixture.submit(inspect=['meeting:minutes'])
        step,_=fixture.run(current,search)
        self.assertIn('Council minutes 48',L.encode(step))
        _,verified=fixture.run(current,search,final,search,final,fixture.judge())
        self.assertEqual(meetings.reader_link(self.item,current,verified),link)
        self.assertFalse(verified['label']['dates'])
        self.assertFalse(agent.review.source_review_allowed(verified))
        _,unseen=fixture.run(current,search,final,final,fixture.judge())
        self.assertIsNone(meetings.reader_link(self.item,current,unseen))
        _,unseen=fixture.run(current,search,final,search,
                              fixture.reading(dict(association,refs=['p2.image']),day=''),fixture.judge())
        self.assertIsNone(meetings.reader_link(self.item,current,unseen))
        with self.db:
            meetings.remember(self.db,self.item,link)
        self.assertEqual(meetings.related(self.db,dict(self.item,doc='stored-child')),link)
        self.assertFalse(result['label']['dates'])
        self.assertFalse(agent.review.source_review_allowed(result))
        self.assertTrue(meetings.outside(link,{2024}))
        self.assertFalse(meetings.outside(link,{2021}))
        result['readings']['independent']['notes']=[]
        self.assertIsNone(meetings.reader_link(self.item,p,result))
        with self.arc:
            self.arc.execute("UPDATE documents SET metadata_json='{}' WHERE id='parent'")
        self.assertIsNone(meetings.confirmed(self.item,choices,'parent'))

    def test_reviewed_relationship_cannot_override_conflicting_year_or_changed_bytes(self):
        self.child('Supporting attachment to meeting 48')
        self.parent(doc='a',shared=False)
        self.parent(doc='b',year=2024,shared=False)
        with self.arc:
            self.arc.execute("""UPDATE documents SET metadata_json=json_set(metadata_json,
                '$.collection_evidence.archive_class','verified')""")
        choices=meetings.candidates(self.item)
        self.assertEqual(len(choices),2)
        self.assertIsNone(meetings.confirmed(self.item,choices,'a'))
        with self.arc:
            self.arc.execute("UPDATE documents SET retrieval_status='sealed_not_opened' WHERE id='b'")
        self.assertEqual(meetings.confirmed(self.item,choices,'a')['number'],'48')
        (self.f.root/'a.pdf').write_bytes(b'new edition')
        self.assertIsNone(meetings.confirmed(self.item,choices,'a'))
