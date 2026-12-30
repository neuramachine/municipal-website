"""No network or inference. Real run manager, immutable ledgers and explicit fake replies."""
from contextlib import ExitStack
import json
import time
import unittest
from unittest.mock import patch

import codex_plan
import intake
import ledger as L
import process
import publisher_network as pn
import scope
import test_runs as helpers
import web_discovery

HOME='https://example.test/'
BODY='https://planning.example.org/'
INDEX=BODY+'meetings'
FILE=BODY+'attachments/letters-2025.pdf'
OFFICE=BODY+'accounts.xlsx'
ANOTHER=BODY+'another-town.pdf'
NAME='Intermunicipal Planning Committee'
CITY=helpers.CITY
ISSUE='Serves Example Borough and Another Borough'
PAGES={
    HOME:'<a href="'+BODY+'">Area planning</a>',
    BODY:'<title>'+NAME+'</title><p>'+ISSUE+'</p><a href="meetings">Board register</a>',
    INDEX:'<title>'+NAME+'</title><p>'+ISSUE+'</p><table><thead><tr><th>Town</th><th>Files</th></tr></thead>'
      '<tbody><tr><td>Example Borough</td><td><a href="'+FILE+'">Notices 2025</a></td></tr>'
      '<tr><td>Another Borough</td><td><a href="'+ANOTHER+'">2025 permit</a></td></tr>'
      '<tr><td>Example Borough</td><td><a href="'+OFFICE+'">2025 budget</a></td></tr>'
      '<tr><td>Example Borough</td><td><a href="archive.pdf">2018</a></td></tr></tbody></table>'
      '<a href="missing.pdf" aria-disabled="true">2025 minutes</a>'
      '<a href="https://cdn.example.org/other.pdf">2025</a>'}
SPEC=dict(helpers.MODEL,city=CITY,workflow='complete',lanes=['register','file'],mode='new',
          start=2025,end=2025,undated=True,publisherNetwork=True)
USAGE=dict(totalTokens=27,inputTokens=25,outputTokens=2)


def assessment(i):
    return dict(id=i,publisher=NAME,scope='shared',evidence=ISSUE,jurisdiction=ISSUE,period='current',
                responsibility='Planning',repository=i==2,interactive=False,
                related=[1,3,4] if i==2 else [],expected='Minutes and accounts',available='2025',
                missing='Missing attachments',nextCheck='Investigate prior repository')


class Network(unittest.TestCase):
    setUpFixture=helpers.Controls.setUp
    command=helpers.Controls.command
    job=helpers.Controls.job
    tick=helpers.Controls.tick

    def setUp(self):
        self.setUpFixture()
        with self.db:
            self.db.execute("UPDATE authorities SET home=?,he='Ex' WHERE city=?",(HOME,CITY))
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(pn,'HISTORY',L.STATE/'older'))
        self.fetched=[]
        self.reviews=[]
        self.stack.enter_context(patch.object(intake,'fetch',self.fetch))
        self.stack.enter_context(patch.object(pn,'ask',self.ask))
        session=self.stack.enter_context(patch.object(codex_plan,'session'))
        self.stack.enter_context(patch.object(codex_plan,'signed_in'))
        client=unittest.mock.Mock()
        client.turn.side_effect=self.planner
        session.return_value.__enter__.return_value=(client,None)
        self.pages=dict(PAGES)

    def start(self,**changes):
        return self.command('start',spec=dict(SPEC,**changes),allowCodex=True,allowPublishers=True)['id']

    def fetch(self,row,hosts):
        url=row['url']
        self.assertIn(L.domain(url),hosts)
        self.fetched.append(url)
        if url in self.pages:
            text=self.pages[url]
            if isinstance(text,Exception):
                raise text
            raw,media=text.encode(),'text/html'
        elif url==OFFICE:
            raw,media=b'PK.fake','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        elif url==FILE:
            raw,media=b'%PDF-fixture','application/pdf'
        else:
            self.fail('Unexpected transfer '+url)
        return raw,dict(final_url=url,media=media,http_status=200,authentication='none',request_url=url)

    def planner(self,cwd,s,inputs,**kwargs):
        packet=json.loads(inputs[0]['text']) if isinstance(inputs,list) else inputs
        return dict(aliases=[],routes=[],sufficient=False,reason='Follow up',evidence_ids=[]),USAGE

    def ask(self,s,packet,rules,schema):
        if schema==pn.PICK:
            return dict(routes=[1],gap='Check archives'),USAGE
        self.reviews.append(packet)
        return dict(pages=[assessment(p['id']) for p in packet['pages']],planning='Regional coverage missing'),USAGE

    def drain(self,ident):
        for _ in range(32):
            if not self.manager.tick(self.control):
                break
        job=self.job(ident)
        self.assertEqual(job['status'],'incomplete',job['message'])
        return pn.report(self.control,self.db,ident)

    def test_manager_honors_permissions_independent_review_and_saved_progress(self):
        preview=self.command('preview',spec=SPEC)
        self.assertEqual(preview['turns'],14)
        self.assertEqual(self.fetched,[])
        with self.assertRaisesRegex(ValueError,'Confirm public'):
            self.command('start',spec=SPEC,allowCodex=True)
        ident=self.start()
        for _ in range(15):
            self.tick()
            if len(self.reviews)==1:
                break
        self.assertEqual(self.fetched,[HOME,BODY,INDEX])
        self.assertEqual(len(self.reviews),1)
        self.command('pause',id=ident,city=CITY)
        self.assertFalse(self.manager.tick(self.control))
        self.command('resume',id=ident,city=CITY,allowCodex=True)
        report=self.drain(ident)
        self.assertEqual(len(self.reviews),2)
        self.assertEqual(self.reviews[0],self.reviews[1])
        self.assertNotIn('opinions',self.reviews[1])
        self.assertCountEqual(self.fetched,[HOME,BODY,INDEX,FILE,OFFICE])
        self.assertEqual(report['pages'][1]['counts']['unconfirmed locality'],1)
        self.assertEqual(report['pages'][1]['counts']['year'],1)
        self.assertEqual(report['pages'][1]['counts']['new'],2)
        self.assertEqual(report['pages'][1]['disabled'],1)
        self.assertEqual(report['pages'][1]['assessment']['review'],'confirmed')
        self.assertEqual(self.db.execute("SELECT count(*) FROM sources WHERE origin='publisher_network' AND status='ready'").fetchone()[0],0)
        self.assertNotIn(BODY,self.db.execute('SELECT hosts FROM authorities WHERE city=?',(CITY,)).fetchone()[0])
        self.assertGreaterEqual(self.job(ident)['charges']['total']['unpriced'],108)
        item=L.get(self.db,'items',self.db.execute('SELECT id FROM items WHERE url=?',(FILE,)).fetchone()[0])
        pub=web_discovery.publication(self.db,item,process.capture(self.db,item))
        self.assertTrue(pub['review_only'])
        self.assertEqual(pub['candidate'],CITY)
        self.assertEqual(pub['publisher_host'],L.domain(FILE))
        self.assertIsNotNone(intake.shared_capture(self.db,FILE))
        self.assertFalse(list(pn.candidates(self.db,SPEC,set())))

    def test_empty_discovery_never_becomes_success(self):
        self.pages[HOME]='<h1>Town</h1>'
        report=self.drain(self.start())
        self.assertFalse(self.reviews)
        self.assertIn('No external',report['gap'])
        self.assertEqual(self.fetched,[HOME])

    def test_disabled_column_is_a_gap_even_when_other_families_are_available(self):
        raw=b"""<table><thead><tr><th>Agenda</th><th>Minutes</th></tr></thead>
        <tbody><tr><td><a href="agenda.pdf">2025</a></td>
        <td><a aria-disabled="true" href="placeholder.pdf">Unavailable</a></td></tr></tbody></table>"""
        page=pn.parse(raw,INDEX,inventory=True)
        self.assertEqual(page['disabledColumns'],{'Minutes':1})
        self.assertEqual([f['column'] for f in page['files']],['Agenda'])
        page.update(id=2,url=INDEX)
        pins,gaps=pn.prepare(self.db,dict(id=3,spec=scope.validate(self.db,SPEC)),
                             [page],{2:dict(assessment(2),missing='',review='confirmed')})
        self.assertEqual(gaps,[2])
        self.assertEqual(list(pins.values()),[BODY+'agenda.pdf'])

    def test_links_cannot_establish_archive_coverage(self):
        self.pages[INDEX]=self.pages[INDEX].replace('Another Borough','Example Borough')
        def respond(s,packet,rules,schema):
            answer,usage=self.ask(s,packet,rules,schema)
            for p in answer.get('pages',[]):
                p.update(missing='',scope='local',related=[])
            return answer,usage
        self.pages[ANOTHER]='only a landing page'
        with patch.object(pn,'ask',respond):
            report=self.drain(self.start())
        self.assertIn('verification',report['gap'])
        self.assertEqual(report['pages'][1]['unverified'],['2025'])
        self.assertEqual(report['pages'][1]['archived'],{})

    def test_no_automatic_replay_or_unconfirmed_download_after_lost_turn(self):
        with patch.object(pn,'ask',side_effect=codex_plan.IncompleteTurn('lost')) as call:
            report=self.drain(self.start())
        self.assertEqual(call.call_count,1)
        self.assertIn('No automatic replay',report['gap'])
        self.assertEqual(self.fetched,[HOME])

    def test_missing_site_is_an_observed_gap(self):
        self.pages[BODY]=OSError('unreachable')
        report=self.drain(self.start())
        self.assertIn('Could not verify',report['pages'][0]['error'])
        self.assertFalse(self.reviews)

    def test_new_only_reuses_exact_evidence_and_refresh_keeps_revised_edition(self):
        self.drain(self.start())
        reviews=len(self.reviews)
        self.fetched.clear()
        report=self.drain(self.start())
        self.assertNotIn(FILE,self.fetched)
        self.assertNotIn(OFFICE,self.fetched)
        self.assertEqual(report['pages'][1]['counts']['known'],2)
        self.assertEqual(len(self.reviews),reviews)
        self.pages[FILE]='%PDF-revised'
        def changed(row,hosts):
            if row['url']==FILE:
                return b'%PDF-revised',dict(final_url=FILE,media='application/pdf',http_status=200,
                                           authentication='none',request_url=FILE)
            return self.fetch(row,hosts)
        with patch.object(intake,'fetch',changed):
            report=self.drain(self.start(mode='refresh'))
        self.assertEqual(report['pages'][1]['counts']['revised'],1)
        originals=list(self.db.execute('SELECT sha,step FROM items WHERE url=? ORDER BY id',(FILE,)))
        self.assertEqual(len(originals),2)
        self.assertNotEqual(originals[0][0],originals[1][0])
        self.assertEqual(originals[1][1],'inspect')

    def test_new_regional_rows_need_an_independent_check(self):
        self.pages[INDEX]='<title>'+NAME+'</title>'+ISSUE
        def respond(s,packet,rules,schema):
            answer,usage=self.ask(s,packet,rules,schema)
            if 'pages' in answer:
                p=answer['pages'][1] if len(answer['pages'])>1 else answer['pages'][0]
                p['interactive']=True
                p['related']=[1] if packet['pages'][-1]['browser'] else []
            return answer,usage
        def render(p):
            p['files']=[dict(f,origin='browser') for f in pn.parse(PAGES[INDEX].encode(),INDEX,inventory=True)['files']]
            return dict(p,browser=dict(sha=L.sha(b'rendered'),rows=4))
        with patch.object(pn,'render_page',render),patch.object(pn,'ask',respond):
            report=self.drain(self.start())
        self.assertEqual(len(self.reviews),4)
        self.assertEqual(self.reviews[-2],self.reviews[-1])
        self.assertEqual(report['pages'][1]['browserRows'],4)
        self.assertCountEqual(self.fetched,[HOME,BODY,INDEX,FILE])

    def test_shared_file_has_two_separate_permissions_one_transfer(self):
        self.drain(self.start())
        with self.db:
            self.db.execute('UPDATE authorities SET home=? WHERE city=?',(HOME,helpers.OTHER))
        self.fetched.clear()
        report=self.drain(self.start(city=helpers.OTHER))
        self.assertNotIn(FILE,self.fetched)
        self.assertEqual(report['pages'][1]['counts']['shared reuse'],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM items WHERE url=?',(FILE,)).fetchone()[0],1)
        self.assertEqual(self.db.execute('SELECT count(DISTINCT city) FROM sources WHERE url=?',(FILE,)).fetchone()[0],2)

    def test_web_lead_requires_separate_permission_and_cannot_supply_credentials(self):
        with patch.object(web_discovery,'key',return_value='fixture'),patch.object(
                web_discovery,'search',return_value=[dict(link=BODY,title='planning register')]) as search:
            spec=dict(SPEC,webProvider='serper')
            with self.assertRaisesRegex(ValueError,'Confirm the external'):
                self.command('start',spec=spec,allowCodex=True,allowPublishers=True)
            self.pages[HOME]='<h1>Town</h1>'
            ident=self.command('start',spec=spec,allowCodex=True,allowPublishers=True,allowSearch='serper')['id']
            self.drain(ident)
        self.assertEqual(search.call_count,1)
        self.assertNotIn('filetype',search.call_args.args[1])
        self.assertIn('-site:',search.call_args.args[1])
        self.assertIn(FILE,self.fetched)

    def test_render_nonces_never_hide_explicit_editions(self):
        old=dict(origin='history',url=FILE,row='17/03/2025')
        page=dict(browser=dict(at=1700000001),files=[old,dict(old,origin='browser',url=FILE+'?edition=2')])
        pn.mark_alternates(page)
        self.assertNotIn('alternative',old)
        page['files'].append(dict(old,origin='browser',url=FILE+'?1700000001000'))
        pn.mark_alternates(page)
        self.assertEqual(old['alternative'],FILE+'?1700000001000')

    def test_rendered_link_is_skipped_only_after_actual_delivery(self):
        def listing(t,row='Example Borough 2025'):
            file=dict(origin='browser',url=FILE+'?'+str(t*1000),column='Files',title='Agenda',row=row)
            return dict(id=2,url=INDEX,browser=dict(at=t),files=[file])
        def selection(page,run,mode='new'):
            spec=scope.validate(self.db,dict(SPEC,mode=mode))
            pins,_=pn.prepare(self.db,dict(spec=spec,id=run),[page],{2:dict(assessment(2),review='confirmed')})
            return pins
        first=listing(1700000000)
        pins=selection(first,1)
        self.assertEqual(len(pins),1)
        self.assertEqual(len(selection(listing(1700003600),2)),1)
        ref=int(next(iter(pins)))
        with self.db:
            row=dict(L.get(self.db,'sources',ref))
            body,receipt=self.fetch(dict(url=FILE),[L.domain(FILE)])
            receipt.update(request_url=row['url'],final_url=row['url'])
            intake.record_response(self.db,row,(body,receipt),[L.domain(FILE)],False,intake.DAY)
        same=listing(1700007200)
        self.assertEqual(selection(same,3),{})
        self.assertEqual(same['files'][0]['state'],'possible duplicate')
        self.assertEqual(len(selection(listing(1700007200,'Updated agenda 2025'),4)),1)
        self.assertEqual(len(selection(listing(1700010800),5,'refresh')),1)

    def test_public_download_attribute_allows_an_extensionless_attachment(self):
        body=b'<a download href="/original?id=19">Budget 2025</a>'
        page=pn.parse(body,INDEX,inventory=True)
        self.assertEqual([f['url'] for f in page['files']],[BODY+'original?id=19'])
        self.assertFalse(page['links'])

    def test_disagreement_goes_only_to_isolated_adjudication(self):
        def respond(s,packet,rules,schema):
            answer,usage=self.ask(s,packet,rules,schema)
            if len(self.reviews)==2:
                answer['pages'][1]['related']=[2]
            if 'opinions' in packet:
                self.assertEqual([p['id'] for p in packet['pages']],[2])
                answer['pages'][0]['scope']='unknown'
            return answer,usage
        with patch.object(pn,'ask',respond):
            report=self.drain(self.start())
        self.assertEqual(len(self.reviews),3)
        self.assertEqual(report['pages'][1]['assessment']['review'],'unable_to_judge')
        self.assertEqual(self.fetched,[HOME,BODY,INDEX])

    def test_history_exact_register_only_and_disabled_links(self):
        target=pn.HISTORY/'earlier'
        target.mkdir(parents=True)
        prior=[dict(fields=['14/02/2025'],files=[dict(url=FILE,title='Minutes'),dict(url='https://elsewhere.test/a.pdf'),
                                                  dict(url=BODY+'null')])]
        (target/'board-index.json').write_text(L.encode(dict(index=dict(url=INDEX,items=prior,retrieved='2025-02-14'))))
        p=dict(url=BODY,files=[])
        pn.add_history(p)
        self.assertFalse(p['files'])
        p['url']=INDEX
        pn.add_history(p)
        self.assertEqual([f['url'] for f in p['files']],[FILE])
        self.assertFalse(pn.public('https://localhost/'))
        self.assertFalse(pn.public('https://unsafe.test/get?token=secret'))
        self.assertFalse(pn.public('http://other.example.org/'))
        self.assertFalse(pn.public('https://someone@other.example.org/'))

    def test_unsupported_jurisdiction_blocked(self):
        with self.assertRaisesRegex(ValueError,'Missing exact'):
            pn.validate(dict(pages=[assessment(1)],planning='Open'),dict(pages=[dict(id=1,title=NAME,text='Welcome',files=[])]))
        self.assertFalse(pn.authorized({},dict(scope='unknown',review='adjudicated')))

if __name__=='__main__':
    unittest.main()

