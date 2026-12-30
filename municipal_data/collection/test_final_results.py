"""Disposable ledger and archive. No external searches, downloads or inference."""
from contextlib import closing
import threading
import time
import unittest
from unittest.mock import patch

import dashboard
import final_results
import intake
import ledger as L
import merge_queue
import runs
import scope
import test_collection as fixtures
import test_runs
import web_discovery as web

CITY=fixtures.CITY
BASE='https://example.test/'
KNOWN=fixtures.URL
ALIAS=BASE+'mirror-2025.pdf'
NEW=BASE+'minutes-2025.pdf?v=2'
SPEC=dict(city=CITY,webProvider='brave',lanes=['file'],workflow='complete',mode='new',
          start=2023,end=2025,undated=True)


def prepare(case):
    """Exercise actual processing, archive storage and readback with fixture readings."""
    f=case.fixture
    raw=fixtures.fixture()
    f.poll(f.route('file',KNOWN),raw)
    with f.db:
        fixtures.process.process(f.db,L.get(f.db,'items',1))
    review_fixture(f)
    first=case.start(lanes=['store'])
    case.tick()
    case.tick()
    return first,raw


def review_fixture(f):
    f.submit_label('first','initial')
    f.submit_label('second','independent')
    packet=fixtures.review.take(f.db,'second','proof',1)
    fixtures.review.submit(f.db,'second',dict(id=1,step='proof',sha256=packet['sha256'],accept=True,
        observations={'1':'Vote 7 to 1'},evidence='Page 1',reason='Fixture input',text_sha256=packet['text_sha256']))


def hits(provider,query):
    return [{'url' if provider=='brave' else 'link':url,'title':'Minutes 2025'} for url in
            (KNOWN,NEW,NEW+'#page=2',ALIAS,'https://other.test/wrong.pdf',BASE+'index.html')]


def response(row,raw):
    return raw,dict(final_url=row['url'],request_url=row['url'],http_status=200,
                    media='application/pdf',authentication='none',etag='fixture')


SHARED='https://ministry.test/budget-2025.pdf'


def external_capture(db,city,run,url,request):
    with db:
        ref=L.add_source(db,city,'file',url,'Report',[],[],'external_shortlist',
                         dict(run=run,hit=1,provider='serper',discovery_only=True),[],status='check')
    token=L.run_id.set(run)
    try:
        return ref,intake.poll(db,dict(L.get(db,'sources',ref),shortlisted=True),request)
    finally:
        L.run_id.reset(token)


class Results(unittest.TestCase):
    def setUp(self):
        self.case=test_runs.Controls()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db
        self.control=self.case.control
        key=patch.object(web,'key',return_value='fixture')
        key.start()
        self.addCleanup(key.stop)

    def results(self,run,**kwargs):
        return final_results.results(self.db,self.control,dict(run=run,**kwargs))

    def run_web(self,**options):
        spec={**SPEC,**options}
        run=self.case.command('start',spec=spec,allowSearch=spec['webProvider'])['id']
        for _ in range(12):
            self.case.tick()
            if self.case.job(run)['status'] not in ('queued','running'):
                break
        self.assertEqual(self.case.job(run)['status'],'finished',self.case.job(run)['message'])
        return run

    def outside(self,**changes):
        spec=dict(dict(SPEC,lanes=[],outsideWeb=True,provider='codex',model='fixture',effort='low'),**changes)
        return self.case.command('start',spec=spec,allowSearch=spec['webProvider'],allowCodex=True)['id']

    def test_shared_pdf_does_not_change_publisher_or_start_second_review(self):
        raw=fixtures.fixture()
        fetch=unittest.mock.Mock(side_effect=lambda row,hosts:response(row,raw))
        first,original=external_capture(self.db,CITY,10,SHARED,fetch)
        item=original['item']
        before=L.get(self.db,'items',item)
        for run in range(11,18):
            city='Town '+str(run)
            with self.db:
                self.db.execute("INSERT INTO authorities VALUES(?,?,?,?,'[]','{}',0,0)",(city,run,city,BASE))
            with closing(L.ledger()) as reopened:
                ref,shared=external_capture(reopened,city,run,SHARED,fetch)
            self.assertEqual(shared,dict(shared_item=item,reused_source=first,sha256=before['sha']))
            self.assertIsNone(L.get(self.db,'sources',ref)['last'])
            self.assertEqual(self.db.execute("""SELECT json_extract(info,'$.run') FROM events
                WHERE entity='source' AND ref=? AND action='shared_original'""",(ref,)).fetchone()[0],run)
        fetch.assert_called_once()
        self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM links').fetchone()[0],1)
        self.assertEqual(L.get(self.db,'items',item),before)
        # A distinct URL must still be fetched, even if the bytes turn out identical.
        _,copy=external_capture(self.db,test_runs.OTHER,20,SHARED+'?v=2',fetch)
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(copy,dict(same_bytes=item))
        self.assertEqual(self.db.execute('SELECT count(*) FROM links').fetchone()[0],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM issues').fetchone()[0],0)

    def test_simultaneous_shortlists_share_transfer_and_keep_separate_results(self):
        self.case.manager.supervised_agent=True
        with self.db:
            self.db.execute('UPDATE authorities SET he=city')
        spec=dict(lanes=['file','process','classify'],outsideWeb=True,webProvider='brave',
                  provider='codex',model='fixture',effort='low',mode='new',workflow='complete',
                  start=2023,end=2026,undated=True,fieldReview=True,agentReview=True,
                  reviewBeforeMerge=True,completeArchive=True,sectional=True,
                  catalogueModel='gpt-6.2-sol',classModel=scope.AGENT_CODEX_MODEL,classEffort='low')
        release=threading.Event()
        raw=fixtures.fixture()
        def delayed(row,hosts):
            self.assertTrue(release.wait(8))
            return response(row,raw)
        def stop_before_review(db,row,*args,**kw):
            L.change(db,row['id'],'held','review_failed','Offline fixture')
            return dict(stage='held')
        self.enterContext(patch.object(runs,'signed_readers',return_value=scope.AGENT_CODEX_MODEL))
        self.enterContext(patch.object(web,'search',return_value=[dict(url=SHARED,title='Report')]))
        self.enterContext(patch.object(web,'screen',side_effect=lambda *_:dict(added=1,choices=[dict(id=1,reason='Report')])))
        fetch=self.enterContext(patch.object(intake,'fetch',side_effect=delayed))
        process=self.enterContext(patch.object(fixtures.process,'process',side_effect=stop_before_review))
        self.case.command('workers',workers=2)
        batch=self.case.command('start',cities=[CITY,test_runs.OTHER],spec=spec,allowSearch='brave',
                                allowCodex=True,shareOriginals=True,allowStore=False)
        self.case.start_workers()
        try:
            self.case.wait_for(lambda:fetch.called and self.control.execute(
                "SELECT count(*) FROM runs WHERE json_extract(plan,'$.externalFiles') IS NOT NULL").fetchone()[0]==2)
        finally:
            release.set()
        self.case.wait_for(lambda:all(self.case.job(i)['status']=='finished' for i in batch['ids']))
        fetch.assert_called_once()
        process.assert_called_once()
        progress=runs.batch_progress(self.control,batch['batch'])
        self.assertEqual((progress['files'],progress['reused'],progress['duplicates']),(1,1,0))
        results=[self.results(i) for i in batch['ids']]
        shared,=[r for r in results if r['downloads'].get('reused')]
        self.assertEqual(shared['files'],[])
        self.assertEqual(shared['web']['shortlist'][0]['shared'],'reused')
        self.assertEqual(sum(r['downloads']['new'] for r in results),1)

    def test_shared_pdf_rechecks_stale_missing_or_invalid_receipts(self):
        raw=fixtures.fixture()
        first,original=external_capture(self.db,CITY,10,SHARED,lambda row,_:response(row,raw))
        self.assertEqual(intake.shared_capture(self.db,SHARED)['reused_source'],first)
        self.assertIsNone(intake.shared_capture(self.db,SHARED+'?edition=2'))
        for field,value in [('http_status',403),('authentication','private'),('media','text/html'),
                            ('final_url','https://other.test/report.pdf'),('sha256','invalid')]:
            with self.subTest(field=field):
                self.db.execute("""UPDATE events SET info=json_set(info,?,?) WHERE entity='source'
                    AND ref=? AND action='checked'""",('$.receipt.'+field,value,first))
                self.assertIsNone(intake.shared_capture(self.db,SHARED))
                self.db.rollback()
        self.db.execute('UPDATE sources SET due=0 WHERE id=?',(first,))
        self.assertIsNone(intake.shared_capture(self.db,SHARED))
        self.db.rollback()
        path=L.original(L.get(self.db,'items',original['item']))
        path.write_bytes(b'changed')
        self.assertIsNone(intake.shared_capture(self.db,SHARED))
        path.unlink()
        self.assertIsNone(intake.shared_capture(self.db,SHARED))

    def test_shared_pdf_preserves_request_spelling_and_ordinary_source_checks(self):
        url='https://ministry.test/דוח.pdf'
        raw=fixtures.fixture()
        first,_=external_capture(self.db,CITY,10,url,lambda row,_:response(row,raw))
        self.assertEqual(intake.shared_capture(self.db,L.request_url(url))['reused_source'],first)
        with self.db:
            ref=L.add_source(self.db,test_runs.OTHER,'file',url,'Report',[],[],'register',{},['ministry.test'])
        fetch=unittest.mock.Mock(side_effect=lambda row,hosts:response(row,raw))
        with patch('source_registry.request_hosts',return_value=['ministry.test']):
            intake.poll(self.db,L.get(self.db,'sources',ref),fetch)
        fetch.assert_called_once()
        self.assertEqual(self.db.execute('SELECT count(*) FROM links').fetchone()[0],2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM issues WHERE category='Attribution'").fetchone()[0],1)

    def test_outside_shortlist_uses_one_screen_and_never_enters_collection(self):
        external='https://ministry.test/a.pdf'
        old='https://agency.test/known.pdf'
        with self.db:
            L.add_source(self.db,CITY,'file',old,'',[],[],'fixture',{},[])
            self.db.execute("UPDATE authorities SET he='עיר לדוגמה' WHERE city=?",(CITY,))
        rows=[dict(url=u,title='Report',description='Municipal report 2025') for u in (
            BASE+'a.pdf','https://files.example.test/b.pdf',external,external+'#p=1',old,
            'javascript:alert(1)','https://127.0.0.1/x.pdf','https://x.test/p?token=x',
            'https://press.test/story')]
        spec=dict(SPEC,lanes=[],outsideWeb=True,provider='codex',model='fixture',effort='low')
        with patch.object(web,'search',return_value=rows) as provider,patch.object(intake,'fetch') as fetch, \
                patch.object(web.codex_plan,'session') as session,patch.object(web.codex_plan,'signed_in'):
            client=unittest.mock.Mock()
            session.return_value.__enter__.return_value=(client,None)
            client.turn.return_value=(dict(choices=[dict(id=1,reason='Council report on a ministry site.')]),
                                      dict(totalTokens=33,inputTokens=25,outputTokens=8))
            preview=self.case.command('preview',spec=spec,cities=[CITY])
            self.assertEqual(preview['counts'],{})
            self.assertEqual(preview['turns'],1)
            query=preview['rows'][0]['search']['query']
            self.assertIn('"עיר לדוגמה"',query)
            self.assertIn('-site:example.test',query)
            provider.assert_not_called()
            with self.assertRaisesRegex(ValueError,'confirm the selected model'):
                self.case.command('start',spec=spec,allowSearch='brave')
            run=self.outside()
            self.case.tick()
            self.assertEqual(self.case.job(run)['status'],'queued')
            client.turn.assert_not_called()
            self.case.command('pause',id=run,city=CITY)
            self.case.command('resume',id=run,city=CITY)
            self.case.tick()
            job=self.case.job(run)
            self.assertEqual(job['status'],'finished',job['message'])
            self.assertEqual(job['counts'],dict(web=1,codex=1))
            self.assertEqual(job['results']['links'],1)
            self.assertEqual(job['charges']['total']['unpriced'],33)
            self.assertEqual(job['charges']['total']['webUSD'],5000000)
            result=self.results(run)
            self.assertIsNone(result['downloads'])
            got=result['web']
            self.assertEqual(got['excluded'],dict(municipal=2,invalid=3,duplicate=1,known=1))
            self.assertEqual(got['candidates'],2)
            self.assertEqual([r['url'] for r in got['shortlist']],[external])
            self.assertEqual(got['shortlist'][0]['reason'],'Council report on a ministry site.')
            self.assertEqual(self.db.execute('SELECT count(*) FROM sources').fetchone()[0],1)
            self.assertFalse(self.db.execute('SELECT 1 FROM items').fetchone())
            self.assertFalse(self.case.fixture.arc.execute('SELECT 1 FROM documents').fetchone())
            repeat=self.outside()
            self.case.tick()
            self.case.tick()
            self.assertEqual(self.results(repeat)['web']['previous']['run'],run)
            provider.assert_called_once_with('brave',query)
            client.turn.assert_called_once()
            self.assertTrue(client.turn.call_args.kwargs['isolated'])
            fetch.assert_not_called()
            provider.return_value=rows[2:3]
            another=self.outside(webQuery='another query')
            self.case.tick()
            self.case.tick()
            self.assertEqual(self.results(another)['web']['excluded']['known'],1)
            client.turn.assert_called_once()

    def test_outside_rejects_collection_and_skips_empty_screen(self):
        for changes in (dict(lanes=['register']),dict(lanes=['file']),dict(lanes=['classify']),
                        dict(provider='responses'),dict(effort='high'),dict(workflow='quick'),
                        dict(webProvider=''),dict(seed=BASE),dict(model='')):
            with self.assertRaises(ValueError):
                self.outside(**changes)
        with patch.object(web,'search',return_value=[dict(link=KNOWN)]) as provider,patch.object(web,'screen') as screen:
            run=self.outside(webProvider='serper',webQuery='2025 reports')
            self.case.tick()
            self.case.tick()
            self.assertEqual(self.case.job(run)['status'],'finished')
            self.assertEqual(self.results(run)['web']['shortlist'],[])
            self.assertIn('2025 reports -site:example.test',provider.call_args.args[1])
            screen.assert_not_called()

    def test_outside_unknown_id_fails_closed(self):
        with patch.object(web,'search',return_value=[dict(url='https://agency.test/a.pdf')]), \
                patch.object(web.codex_plan,'session') as session,patch.object(web.codex_plan,'signed_in'):
            client=unittest.mock.Mock()
            session.return_value.__enter__.return_value=(client,None)
            client.turn.return_value=(dict(choices=[dict(id=44,reason='Invalid')]),None)
            run=self.outside()
            self.case.tick()
            self.case.tick()
            self.assertEqual(self.case.job(run)['status'],'failed')
            self.assertFalse(self.results(run)['web']['screened'])
            self.assertFalse(self.db.execute('SELECT 1 FROM sources').fetchone())

    def test_search_to_approval_updates_the_original_run(self):
        spec=dict(SPEC,lanes=['file','process','store'],reviewBeforeMerge=True)
        raw=fixtures.fixture()
        with patch.object(web,'search',return_value=[dict(url=KNOWN,title='Minutes 2025')]) as provider, \
             patch.object(intake,'fetch',side_effect=lambda row,hosts:response(row,raw)) as fetch:
            run=self.case.command('start',spec=spec,allowSearch='brave',allowStore=False)['id']
            for _ in range(3):  # search, download, extract
                self.case.tick()
            self.assertEqual(L.get(self.db,'items',1)['step'],'initial')
            review_fixture(self.case.fixture)
            self.case.tick()
            self.case.tick()
            provider.assert_called_once()
            fetch.assert_called_once()
        self.assertEqual(self.case.job(run)['status'],'finished')
        result=self.results(run)
        self.assertEqual(result['web']['counts']['new'],1)
        pending,=result['files']
        self.assertEqual(result['pending'],1)
        self.assertEqual((pending['group'],pending['step'],pending['doc']),('local','merge',None))
        self.assertEqual(pending['eligibility'],'Not ready')
        item,row,_=merge_queue.load(self.db,pending['id'])
        approved=merge_queue.decide(self.db,dict(item=item['id'],decision='merge',revision=item['revision'],
                                                signature=row['signature'],allowStore=True))
        result=self.results(run)
        self.assertEqual(result['pending'],0)
        archived,=result['files']
        self.assertEqual((archived['group'],archived['doc']),('archived',approved['document']))
        self.assertEqual(archived['dates'],{'meeting':'2025-06-12'})
        self.assertEqual(archived['subjects'],['library'])
        self.assertTrue(archived['archiveText'])
        self.assertEqual(archived['eligibility'],'Unconfirmed')

    def test_resume_changes_future_downloads_only(self):
        prepare(self.case)
        run=self.case.start(lanes=['file'],workflow='complete',mode='refresh',undated=True)
        self.case.command('pause',id=run,city=CITY)
        edit={'mode':'new','updated':self.case.job(run)['updated']}
        for invalid in [dict(edit,mode='invalid'),dict(edit,updated=0),dict(edit,requireYear=True)]:
            with self.assertRaises(ValueError):
                self.case.command('resume',id=run,city=CITY,collectionFilters={str(run):invalid})
            self.assertEqual(self.case.job(run)['status'],'paused')
        self.case.command('resume',id=run,city=CITY,collectionFilters={str(run):edit})
        self.assertEqual(self.case.job(run)['spec']['mode'],'new')
        with patch.object(intake,'fetch') as fetch:
            self.case.tick()
            fetch.assert_not_called()
        self.assertEqual(self.results(run)['downloads'],dict(new=0,unchanged=0,updated=0,skipped=1))

    def test_new_duplicate_and_replacement(self):
        first,raw=prepare(self.case)
        archived=self.results(first)
        self.assertEqual(archived['counts']['archived'],1)
        stored=archived['files'][0]
        self.assertEqual(stored['subjects'],['library'])
        self.assertEqual(stored['dates'],{'meeting':'2025-06-12'})
        self.assertEqual(stored['role'],'minutes')
        self.assertEqual(stored['eligibility'],'Unconfirmed')
        self.assertTrue(stored['candidate'] and stored['archiveText'] and stored['scan'])
        requested=[]
        def fetch(row,hosts):
            requested.append(row['url'])
            return response(row,raw if row['url']==ALIAS else row['url'].encode())
        with patch.object(web,'search',side_effect=hits) as provider,patch.object(intake,'fetch',fetch):
            run=self.run_web()
            self.assertCountEqual(requested,[NEW,ALIAS])
            result=self.results(run)
            self.assertEqual(result['web']['counts'],{'new':1,'known':1,'updated':0,'duplicate':2,'filtered':2})
            self.assertEqual(result['downloads'],dict(new=1,unchanged=1,updated=0,skipped=1))
            self.assertEqual(result['counts']['archived'],0)
            self.assertEqual(result['counts']['local'],1)
            self.assertEqual(self.results(run,group='duplicates')['files'][0]['doc'],stored['doc'])
            self.assertEqual(self.results(first)['counts']['archived'],1)
            self.case.manager=runs.Manager()
            again=self.run_web()
            self.assertEqual(self.results(again)['web']['previous']['run'],run)
            self.assertEqual(provider.call_count,1)
            self.assertNotIn('webUSD',self.case.job(again)['charges']['total'])
            updated=self.results(self.run_web(mode='refresh',webCacheDays=0))
            self.assertIn(KNOWN,requested)
            self.assertEqual(updated['web']['counts']['updated'],1)
            self.assertEqual(updated['counts']['protected'],1)
            self.assertEqual(self.case.fixture.arc.execute('select count(*) from documents').fetchone()[0],1)
            self.assertEqual(provider.call_count,2)

    def test_measurements_show_alongside_edition_with_partial_warning(self):
        import json
        run,_=prepare(self.case)
        doc=self.results(run)['files'][0]['doc']
        arc=self.case.fixture.arc
        meta=json.loads(arc.execute('SELECT metadata_json FROM documents WHERE id=?',(doc,)).fetchone()[0])
        meta.update(verified_source_dates={'reporting':'2025'},information_dates=[
            dict(kind='measurement'),dict(kind='document',dates=[dict(value='2025')])])
        meta.setdefault('collection_evidence',{}).update(information_years=[2019,2023,2024],partial_measurements=True)
        with arc:
            arc.execute('UPDATE documents SET metadata_json=? WHERE id=?',(json.dumps(meta),doc))
        row=self.results(run)['files'][0]
        self.assertEqual(row['dates'],dict(information_years='2019, 2023–2024',document_year='2025',
                                           measurement_coverage='Partial'))
        self.assertTrue(any('withheld' in reason for reason in row['dateNotes']))

    def test_stored_fields_match_sqlite_and_exclude_collection_only_values(self):
        run,_=prepare(self.case)
        doc=self.results(run)['files'][0]['doc']
        arc=self.case.fixture.arc
        saved=dict(arc.execute('SELECT * FROM documents WHERE id=?',(doc,)).fetchone())
        with self.db:
            self.db.execute("UPDATE items SET title='Changed local title' WHERE doc=?",(doc,))
        self.assertNotIn('stored',dashboard.detail(self.db,'archive',doc))
        record=dashboard.detail(self.db,'archive',doc,stored=True)
        self.assertEqual(record['stored'],saved)
        self.assertEqual(record['title'],'Ordinary council minutes')
        self.assertEqual(record['eligibility'],self.results(run)['files'][0]['eligibility'])
        self.assertNotIn('eligibility',record['stored'])
        with self.db:
            self.db.execute("UPDATE items SET step='recover',detail='Existing archive hash' WHERE doc=?",(doc,))
        recovery=dashboard.detail(self.db,'archive',doc,stored=True)
        self.assertEqual(recovery['reason'],'Archive match requires text recovery.')
        self.assertEqual(recovery['reason'],self.results(run)['files'][0]['reason'])
        with self.assertRaisesRegex(ValueError,'not found'):
            dashboard.detail(self.db,'archive','missing',stored=True)

    def test_gap_priority_and_search_window(self):
        with self.db:
            self.db.execute('INSERT INTO gaps VALUES(?,?,?,NULL)',(CITY,'planning',0))
            self.db.execute('INSERT INTO gaps VALUES(?,?,?,NULL)',(CITY,'signed_audit',2024))
            self.db.execute("UPDATE gaps SET closed_by='old' WHERE kind='council'")
            for year,family in [(2024,'audit'),(2025,'protocols'),(2025,'planning')]:
                L.add_source(self.db,CITY,'file',BASE+family+'.pdf',family,[family],[year],'fixture',{},[fixtures.HOST])
        s=scope.validate(self.db,SPEC)
        self.assertIn('תכנון ובניה 2025',web.query(self.db,s)[0])
        self.assertEqual([x['title'] for x in scope.preview(self.db,s)['sample']],['planning','protocols','audit'])
        self.assertIn('מבוקר 2024',web.query(self.db,dict(s,families=['audit']))[0])
        self.assertEqual(web.query(self.db,dict(s,webQuery='old notices'))[0],'site:example.test old notices')
        for invalid in (-1,True,1.5,366):
            with self.assertRaises(ValueError):
                scope.validate(self.db,dict(SPEC,webCacheDays=invalid))
        with self.db:
            self.db.execute("UPDATE sources SET status='check'")
        with patch.object(web,'search',return_value=[]) as send:
            run=self.run_web()
            self.run_web(webProvider='serper')
            self.run_web(webQuery='different')
            with self.control:
                self.control.execute('update steps set at=? where run=? and lane=?',(time.time()-2*86400,run,'web'))
            self.run_web(webCacheDays=3)
            self.run_web(webCacheDays=1)
            self.assertEqual(send.call_count,4)

    def test_archive_url_without_local_copy_and_versioned_link(self):
        arc=self.case.fixture.arc
        with arc:
            arc.execute("INSERT INTO documents(id,municipality,sha256) VALUES('old',?,'digest')",(CITY,))
            arc.execute("INSERT INTO source_urls VALUES(?,'old','{}')",(KNOWN,))
        with self.db:
            for url in (KNOWN,KNOWN+'?v=2'):
                L.add_source(self.db,CITY,'file',url,'Minutes',[],[2025],'fixture',{},[fixtures.HOST])
        spec=scope.validate(self.db,SPEC)
        self.assertEqual([r['url'] for r in scope.preview(self.db,spec)['sample']],[KNOWN+'?v=2'])
        self.assertEqual(scope.preview(self.db,dict(spec,mode='refresh'))['counts']['file'],2)

    def test_uncertain_send_suppresses_repeat_without_extending_window(self):
        run=self.case.start()
        with self.control:
            runs.log(self.control,{'id':run,'pass':1},'web',0,'brave','running',
                     dict(query='site:example.test council minutes'))
        self.case.command('stop',id=run,city=CITY)
        with patch.object(web,'search',return_value=[]) as provider:
            repeated=self.run_web(webQuery='  council   minutes ')
            provider.assert_not_called()
            self.assertEqual(self.results(repeated)['web']['previous']['status'],'running')
            with self.control:
                self.control.execute("UPDATE steps SET at=0 WHERE run=?",(run,))
            self.run_web(webQuery='council minutes')
            provider.assert_called_once()

    def test_exclusion_and_queue_identity(self):
        first,_=prepare(self.case)
        item=L.get(self.db,'items',1)
        path=L.STATE/'decision'
        path.mkdir()
        with closing(L.connect(path/'desk.sqlite3','rwc')) as q:
            q.executescript("""create table docs(key,sha,stage,active); create table aliases(doc,key);
                create table issues(id,key,note,closed,blocking);
                insert into docs values(1,'wrong','extract',1);
                insert into issues values(1,1,'Translation needs review',NULL,1);""")
            with q:
                q.execute('insert into aliases values(?,1)',(item['doc'],))
            self.assertEqual(self.results(first)['files'][0]['eligibility'],'Unconfirmed')
            with q:
                q.execute('update docs set sha=?',(item['sha'],))
            self.assertEqual(self.results(first)['files'][0]['eligibility'],'Ready')
            with q:
                q.execute("update docs set stage='hold'")
            self.assertEqual(self.results(first)['files'][0]['reason'],'Translation needs review')
            detail=dashboard.detail(self.db,'archive',item['doc'],stored=True)
            self.assertEqual(detail['reason'],'Translation needs review')
            self.assertEqual(detail['eligibility'],'Excluded')
        arc=self.case.fixture.arc
        with arc:
            meta=dict(collection_evidence=dict(archive_class='context_only',limitations=['No governing date']),
                      catalog_date='2025-04-09')
            arc.execute('update documents set metadata_json=?',(L.encode(meta),))
        row=self.results(first)['files'][0]
        self.assertIn('No governing date',row['reason'])
        self.assertEqual(row['dates'],{'catalogue_only':'2025-04-09'})
        detail=dashboard.detail(self.db,'archive',item['doc'],stored=True)
        self.assertEqual(detail['reason'],row['reason'])
        self.assertEqual(detail['eligibility'],'Excluded')
        with arc:
            arc.execute("update documents set retrieval_status='sealed_not_opened'")
        protected=self.results(first)['files'][0]
        self.assertNotIn('doc',protected)
        self.assertNotIn('original',protected)
        sealed=dashboard.detail(self.db,'archive',item['doc'],stored=True)
        self.assertEqual(sealed,dict(id=item['doc'],city=CITY,sealed=True))
        with self.assertRaises(ValueError):
            self.results(999)

class EnrichmentHistory(unittest.TestCase):
    def test_snapshot_requires_matching_receipt(self):
        item=dict(doc='a',sha='hash')
        meta=dict(collection_field_completion=dict(approval=dict(signature='s',run=4),
                  fields=['role'],sha256='hash',model='test',effort='low'))
        payload=dict(item=item,update=dict(snapshot=['{"catalog_date":"2024-02-03"}'],
                     encoded='{"catalog_date":"2024-02-03","document_type":"minutes"}'),
                     field_review=dict(resolution=dict(claims=dict(role=dict(value='minutes',
                     reason='Heading',evidence=dict(ref=dict(page=2)))))))
        compare=lambda run: final_results.enrichment(payload,meta,'s',run,item)
        self.assertIsNone(compare(3))
        role,date=compare(4)['rows']
        self.assertTrue(role['changed'])
        self.assertEqual(role['evidence'][0]['pages'],[2])
        self.assertFalse(date['changed'])
        self.assertEqual(final_results.stage_status('extract','')[0],'Ready')
        self.assertEqual(final_results.stage_status(None,'')[0],'Unconfirmed')
