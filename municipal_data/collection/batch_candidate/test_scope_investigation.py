"""Source-bound eligibility, queue ordering and replay without provider traffic."""
from contextlib import closing
import json
import sqlite3
from unittest import TestCase

import ledger as L
import publisher_context as pc
from . import agent, agent_source as source, information_dates as dates
from .test_agent import packet, run, submit
from .test_document_investigation import current


def document(*pages, **options):
    return dict(current(packet(*pages,**options)), delivery_version=1,
                scope_investigation=1, date_review=2)


def payload(step):
    return json.loads(step[2]['input'][0]['content'][0]['text'])


class ScopeInvestigation(TestCase):
    def test_literal_spacing_requires_the_original_and_the_correct_calendar(self):
        p=document('Lease will expire on 2024 . 8 . 31\nA separate obligation')
        s=source.Source(p)
        ref='t1:1-2'
        def fact(subject):
            return dict(subject=subject,kind='event',scope='fact',refs=[ref],
                        dates=[dict(value='2024-08-31',printed='2024 . 8 . 31')])
        a,b=fact('Lease will expire'),fact('Lease will expire on')
        self.assertEqual(dates.checked(s,[a],[ref]),[a])
        old=source.Source(dict(p,scope_investigation=None))
        self.assertFalse(dates.checked(old,[a],[ref]))
        for invalid in (fact('other subject'),dict(a,dates=[dict(value='2024-08-30',printed='2024 . 8 . 31')]),
                        dict(a,dates=[dict(value='2024-08-31',printed='31.8.2024')])):
            self.assertFalse(dates.checked(s,[invalid],[ref]))
        reads=dict(initial=dict(information_dates=[a]),independent=dict(information_dates=[b]))
        self.assertFalse(dates.confirmed(s,reads))
        question,=dates.disputed(s,reads)
        reads['adjudicate']=dict(seen=[],measurement_rulings=[
            dict(pair=question,heading='left',reason='Same explicit expiry in the same clause')])
        self.assertFalse(dates.confirmed(s,reads))
        reads['adjudicate']['seen']=[ref]
        self.assertEqual(dates.years(dates.confirmed(s,reads)),[2024])

    def test_two_original_votes_required_and_no_leakage(self):
        p=dict(document('Building permits 2018\nEdition 2024'),listing_context='2018 inventory',
               listing_group={'32':'some later work','33':'other work'})
        step,_=run(p)
        order=dict(prioritize=['32'],later=['33'])
        vote=dict(screen_vote='outside',role_type='statistics',basis='measurement',
                  stamp='2018',printed='2018',heading='Building permits 2018',ref='1',reason='One observation')
        first=agent.decode(L.encode(dict(vote,listing_order=order)),p['agent_policy'],
                           wire=step[2]['text']['format']['schema'])
        self.assertEqual(first['listing_order'],order)
        self.assertIn('nearby_links',payload(step))
        second,_=run(p,first)
        self.assertNotIn('nearby_links',payload(second))
        self.assertNotIn('One observation',L.encode(second))
        self.assertEqual(payload(second)['public_listing'],'2018 inventory')
        _,result=run(p,first,vote)
        self.assertEqual(result['state'],'skipped')
        self.assertFalse(result['merge_authorized'])
        for change in [dict(heading='2018 inventory'),dict(heading='Building permits 2017'),
                       dict(screen_vote='review'),dict(printed='2024'),dict(role_type='council_minutes')]:
            task,r=run(p,first,dict(vote,**change))
            self.assertIsNone(r)
            self.assertNotIn('screen_vote',task[2]['text']['format']['schema']['properties'])
        p['meeting_candidates']=[{'date':'2024-01-10'}]
        self.assertIsNone(dates.outside_vote(dates.brief(source.Source(p)),vote))

    def test_listing_alone_and_partial_text_cannot_exclude(self):
        for p in [document('Original undated'),document('Minutes 2018',''),
                  document('Minutes 2018',ocr=[1]),document('Meeting 2018'*6500),
                  dict(document('Meeting 2018'),date_warnings=[1])]:
            p['listing_context']='Meeting 2018'
            self.assertIsNone(dates.brief(source.Source(p)))

    def test_large_continuation_keeps_new_evidence(self):
        p=document(*['Item %d\n'%n+'Line with text\n'*140 for n in range(90)])
        s=source.Source(p)
        self.assertTrue(s.compact)
        turns=run(p,dict(submit(inspect=['t52']),information_dates=[]))[0]
        text=payload(turns)['results']['text']
        self.assertTrue(any(k.startswith('t52:') for k in text))
        self.assertLess(sum(len(v) for v in text.values()),source.MAX_CHARS//2)

    def test_structured_and_html_context_follow_the_specific_link(self):
        raw=L.encode(dict(items=[dict(Attachments=['/a.pdf'],Fields=[dict(Caption='Period',Value='2013')]),
                                 dict(Attachments=['/b.pdf'],Fields=[dict(Caption='Period',Value='2024')])])).encode()
        rows=pc.listing_rows(raw,'table','https://example.org')
        self.assertEqual([v[1] for v in rows.values()],['Period 2013','Period 2024'])
        rows=pc.listing_rows(b'<nav><h2>2012</h2><a href="x">Old</a></nav>'
                             b'<table><tr><td>2021</td><td><a href="y">Entry</a></td></tr></table>'
                             b'<a href="x">New</a>',None,'')
        self.assertIsNone(rows['x'])
        self.assertEqual(rows['y'][1]['row'],'2021 Entry')
        self.assertNotIn('2012',rows['y'][1]['row'])

    def test_ranking_is_scoped_and_never_removes_links(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(L.SCHEMA)
            spec=dict(city='A',agentReview=True,requireYear=True)
            db.execute("INSERT INTO sources(id,city,sha) VALUES(10,'A','digest')")
            for i in range(3):
                db.execute("INSERT INTO sources(id,city,url,proof) VALUES(?,?,?,?)",
                           (i,'A',str(i),L.encode(dict(parent=10,receipt=dict(sha256='digest')))))
            p=dict(listing_group={'1':'a','2':'b'},listing_key=pc.prefix('A',[2024])+'digest/0')
            for ids in (['3'],['1']):
                pc.remember(db,p,dict(listing_order=dict(prioritize=['1'],later=ids)))
                self.assertFalse(pc.ranks(db,spec,[2024]))
            pc.remember(db,p,dict(listing_order=dict(prioritize=['1'],later=['2'])))
            order=pc.ranks(db,spec,[2024])
            self.assertEqual(sorted('012',key=lambda url:order.get(url,0)),['1','0','2'])
            self.assertFalse(pc.ranks(db,spec,[2022]))
            self.assertFalse(pc.ranks(db,dict(spec,city='B'),[2024]))
            db.execute("UPDATE sources SET sha='changed' WHERE id=10")
            self.assertFalse(pc.ranks(db,spec,[2024]))
            db.execute("UPDATE sources SET sha='digest' WHERE id=10")
            db.execute("UPDATE sources SET proof='{}'")
            self.assertFalse(pc.ranks(db,spec,[2024]))

    def test_correct_only_this_readers_rejected_anchor(self):
        p=dict(document('Original meeting 2018 . 06 . 11','Meeting 11.6.18'),scope_investigation=2)
        vote=dict(screen_vote='outside',role_type='committee_minutes',basis='meeting',stamp='2018-06-11',
                  printed='2018 . 06 . 11',heading='',ref='1',reason='Original governing date',inspect=[])
        second=dict(vote,ref='2',printed='11.6.18',reason='Repeated dateline')
        step,r=run(p,vote,second)
        self.assertIsNone(r)
        self.assertEqual(step[1],'independent')
        self.assertEqual(payload(step)['prior'],second)
        self.assertNotIn('Original governing date',L.encode(payload(step)))
        self.assertTrue(payload(step)['original'])
        _,r=run(p,vote,second,vote)
        self.assertEqual(r['state'],'skipped')
        self.assertTrue(r['inspections'][-1]['structural_correction'])
        task,r=run(p,vote,second,second)
        self.assertIsNone(r)
        self.assertNotIn('screen_vote',task[2]['text']['format']['schema']['properties'])

    def test_focused_original_inspection_never_silently_supplies_a_view(self):
        p=dict(document('Meeting 2018-06-11','Budget appropriation'),scope_investigation=2)
        question=dict(screen_vote='review',role_type='',basis='',stamp='',printed='',heading='',
                      ref='2',reason='Is there a later period?',inspect=['context:appropriation'])
        step,_=run(p,question)
        self.assertTrue(payload(step)['final_inspection'])
        self.assertEqual(len(step[2]['input'][0]['content']),1)
        self.assertIn('Budget appropriation',L.encode(payload(step)['original']))
        step,_=run(p,dict(question,inspect=['p2.image']))
        self.assertEqual(step[2]['input'][0]['content'][-1]['type'],'input_image')
        step,_=run(p,dict(question,inspect=['p2.image'],reason=''))
        self.assertFalse(payload(step).get('final_inspection'))
        # One request only. Unresolved evidence returns to normal investigation.
        step,_=run(p,question,question)
        self.assertEqual(payload(step)['source']['suggested_pages'],[2])
        self.assertNotIn('Is there a later period?',L.encode(payload(step)))

    def test_shared_table_links_and_controls_are_only_navigation(self):
        html=b"""<title>Public</title><select><option>2024</option></select>
        <table><thead><tr><th>Period</th></tr></thead>
        <tr><td>2019</td><td><a href="x">doc</a><a href="x">file</a></td></tr>
        <tr><td>2024</td><td><a href="y">doc</a></td></tr>
        <tr><td>2021</td><td><a href="y">doc</a></td></tr></table>"""
        rows=pc.listing_rows(html,None,'',True)
        self.assertEqual(rows[None]['controls'],['2024'])
        self.assertEqual(rows['x'][1]['columns'],'Period')
        self.assertIn('2019',rows['x'][1]['row'])
        self.assertIsNone(rows['y'])

    def test_moderate_opening_is_complete_and_views_do_not_repeat_the_document(self):
        p=dict(document(*['Page %d\n'%n+'Text 2024\n'*160 for n in range(41)]),scope_investigation=2)
        step,_=run(p)
        full=payload(step)['results']['text']
        self.assertEqual(len(full),41)
        step,_=run(p,dict(submit(inspect=['p2.image'],notes=['Check the blurred day']),information_dates=[]))
        self.assertLess(sum(len(v) for v in payload(step)['results']['text'].values()),source.MAX_CHARS//2)
        self.assertEqual(step[2]['input'][0]['content'][-1]['type'],'input_image')

    def test_ocr_reader_receives_only_a_previously_requested_original(self):
        from . import test_catalogue
        p,answer=test_catalogue.CatalogueTests().sample()
        p=dict(current(p),date_review=2,scope_investigation=2,delivery_version=1,
               coverage=dict(p['coverage'],ocr=[2]))
        opening,_=run(p)
        self.assertFalse(any(x['type']=='input_image' for x in opening[2]['input'][0]['content']))
        request=dict(submit(inspect=['p1.image'],notes=['private order concern']),information_dates=[])
        answer=dict(answer,information_dates=[])
        for stage in ('standard','codex'):
            next_step,_=run(p,request,answer)
            self.assertEqual(next_step[1],'independent')
            body=agent.for_transport(p,next_step[2],stage)
            self.assertNotIn('private order concern',L.encode(body))
            self.assertIn('p1.image',payload(next_step)['delivered'])
            self.assertEqual(sum(x['type']=='input_image' for x in body['input'][0]['content']),1)

    def test_one_verified_period_does_not_hide_a_second_extension(self):
        p=dict(document('First right from 2010 to 2024. Second right signed 2020, extended to 2040.'),
               scope_investigation=2)
        s=source.Source(p)
        def fact(kind,subject,*years):
            return dict(kind=kind,scope='fact',refs=['t1:1-1'],subject=subject,
                        dates=[dict(value=y,printed=y) for y in years])
        earlier=fact('period','First right','2010','2024')
        extension=fact('period','Second right','2020','2040')
        end=fact('deadline','Second right','2040')
        def reader(row):
            return dict(coverage=[],missing=[],seen=['t1:1-1'],information_dates=[earlier,row])
        reads=dict(initial=reader(end),independent=reader(extension))
        step=agent.blind_followup(s,reads,{},[],False)
        self.assertEqual(step[1],'initial')
        self.assertNotIn('independent',payload(step))
        self.assertNotIn('information_dates',payload(step))
        self.assertEqual(dates.years(dates.confirmed(s,reads))[-1],2024)
        for new,expected in [([],2024),([extension],2040)]:
            answer=dict(submit(),information_dates=new)
            local=dict(initial=reader(end),independent=reader(extension))
            agent.blind_followup(s,local,{'agent.001':{'initial':answer}},[],False)
            self.assertEqual(dates.years(dates.confirmed(s,local))[-1],expected)
        self.assertIsNone(agent.blind_followup(s,dict(initial=reader(extension),
                               independent=reader(extension)),{},[],False))

    def test_split_later_endpoint_guides_search_without_proving_a_date(self):
        pages=['Opening 2012\n'+('uncertain text\n'*125) for _ in range(88)]
        pages[13]+='Lease start unclear. End 2051\n/\n5\n/\n13.'
        pages[48]+='Grant end 16 . 2 . 2044'
        p=dict(document(*pages),scope_investigation=2)
        for stage in ('initial','independent'):
            s=source.Source(p,role=stage)
            text=s.open(s.text_opening())[0]['text']
            for prefix,token in [('t14:','2051\n/\n5\n/\n13'),('t49:','16 . 2 . 2044')]:
                self.assertTrue(any(k.startswith(prefix) and token in ''.join(t for _,t in v)
                                    for k,v in text.items()))
            self.assertFalse(dates.brief(s))
            self.assertTrue(s.incomplete_original(text))

    def mixed(self):
        return dict(document('Minutes 2018-06-11\n'+'Original text. '*900,
                             'Second page. '*80, 'Routine closing. '*30,ocr=[3]),
                    scope_investigation=2,scope_text_version=1,scan=dict(mode='local',pages=[3]))

    def test_mixed_scope_preserves_full_text_and_independent_requests(self):
        p=self.mixed()
        vote=dict(screen_vote='outside',role_type='committee_minutes',basis='meeting',
                  stamp='2018-06-11',printed='2018-06-11',ref='1',heading='',inspect=[],
                  reason='Only this historical meeting')
        bodies=[]
        for turns,role in [((), 'initial'),((vote,), 'independent')]:
            step,_=run(p,*turns)
            self.assertEqual(payload(step)['excerpts'],p['excerpts'])
            self.assertEqual(payload(step)['ocr_pages'],[3])
            content=agent.for_transport(p,step[2],'standard')['input'][0]['content']
            self.assertEqual(json.loads(content[1]['text']),dict(role=role))
            self.assertEqual(json.loads(content[0]['text'])['excerpts'],p['excerpts'])
            self.assertNotIn(vote['reason'],L.encode(content))
            self.assertNotIn('prompt_cache_options',agent.for_transport(p,step[2],'codex'))
            bodies.append(content[0])
        self.assertEqual(*bodies)
        self.assertEqual(run(p,vote,vote)[1]['state'],'skipped')
        task,r=run(p,vote,dict(vote,screen_vote='review'))
        self.assertIsNone(r)
        self.assertNotIn('screen_vote',task[2]['text']['format']['schema']['properties'])
        p['excerpts']['3']+=' 2018-06-11'
        self.assertIsNone(dates.outside_vote(dates.brief(source.Source(p)),dict(vote,ref='3')))

    def test_mixed_ocr_uncertainty_and_previous_receipts_stay_on_full_path(self):
        for options in (dict(scope_text_version=None),dict(date_warnings=[1]),
                        dict(scan=dict(mode='local',pages=[2,3]))):
            self.assertIsNone(dates.brief(source.Source(dict(self.mixed(),**options))))
        for suffix in ('','few', 'Term 2024 '*30):
            p=self.mixed()
            p['excerpts']['3']=suffix
            self.assertIsNone(dates.brief(source.Source(p)))
        p=self.mixed()
        p['coverage']['ocr']=[2,3]
        self.assertIsNone(dates.brief(source.Source(p)))

    def test_mixed_revisit_only_own_question_and_require_both_votes(self):
        p=dict(self.mixed(),scope_text_version=2)
        p['excerpts']['1']='Minutes 2018-06-11\n'+'Opening text. '*20
        first=dict(screen_vote='outside',role_type='committee_minutes',basis='meeting',
                   stamp='2018-06-11',printed='2018-06-11',ref='1',heading='',inspect=[],
                   reason='Private first assessment')
        doubt=dict(first,screen_vote='review',ref='2',reason='When did the term end?')
        step,_=run(p,first,doubt)
        self.assertEqual(step[1],'independent')
        self.assertEqual(payload(step)['prior'],doubt)
        self.assertNotIn(first['reason'],L.encode(step))
        self.assertEqual(set(payload(step)['original'].values()),{p['excerpts']['1'],p['excerpts']['2']})
        self.assertEqual(run(p,first,doubt,dict(first,reason='Already elapsed'))[1]['state'],'skipped')
        for final in (doubt,dict(first,ref='3'),dict(first,stamp='2016-06-11'),dict(first,inspect=['t2'])):
            step,result=run(p,first,doubt,final)
            self.assertIsNone(result)
            self.assertEqual(payload(step)['source']['suggested_pages'],[2])
            self.assertNotIn('screen_vote',step[2]['text']['format']['schema']['properties'])
        self.assertIsNone(dates.brief(source.Source(dict(p,scan=dict(mode='targeted',pages=[3])))))

    def test_long_mixed_uncertainty_retains_original_access_without_rebilling_all_pages(self):
        pages=[('Content on page %s. '%n)*130 for n in range(1,34)]
        pages[0]='Minutes 2018-06-11\n'+pages[0]
        pages[18]='Term begins on approval.\n'+pages[18]
        p=dict(document(*pages,ocr=[33]),scope_investigation=2,scope_text_version=2,
               scan=dict(mode='local',pages=[33]))
        concern=dict(screen_vote='review',role_type='committee_minutes',basis='meeting',
                     stamp='2018-06-11',printed='2018-06-11',ref='19',heading='',inspect=[],
                     reason='Private concern about start')
        self.assertEqual(payload(run(p)[0])['excerpts'],p['excerpts'])
        step,result=run(p,concern)
        self.assertIsNone(result)
        self.assertNotIn(concern['reason'],L.encode(step))
        self.assertEqual(payload(step)['source']['suggested_pages'],[19])
        for role in ('initial','independent'):
            s=source.Source(p,role=role)
            self.assertTrue(s.whole_date_review())
            s.scope_pages={19}
            refs=s.text_opening()
            self.assertIn(s.address('t19'),refs)
            self.assertFalse(s.required(refs))
            self.assertTrue(s.required([k for k in refs if not k.startswith('t19:')]))
            self.assertTrue(s.incomplete_original(refs))
            self.assertLessEqual(sum(len(s.location(k)['text']) for k in refs),source.MAX_CHARS)
            self.assertIn(s.address('t17'),s.open(['t17'])[0]['text'])

    def test_flagged_period_cannot_disappear_and_confirmed_overlap_still_qualifies(self):
        from . import test_catalogue, approval
        _,answer=test_catalogue.CatalogueTests().sample()
        pages=['Public committee record. '*110 for _ in range(33)]
        pages[0]='Meeting 2025-06-12\n'+'Public committee record. '*6
        pages[18]='Term from 2022 to 2026.\n'+pages[18]
        p=dict(document(*pages,ocr=[33]),scope_investigation=2,scope_text_version=2,
               scan=dict(mode='local',pages=[33]))
        concern=dict(screen_vote='review',role_type='committee_minutes',basis='meeting',
                     stamp='2025-06-12',printed='2025-06-12',ref='19',heading='',inspect=[],
                     reason='Check whether this term spans the selection')
        partial=dict(answer,information_dates=[])
        _,held=run(p,concern,partial,partial,answer)
        self.assertEqual(held['state'],'held')
        self.assertIn('Possible overlap',held['issues'][0])
        fact=dict(kind='period',scope='fact',subject='Term',refs=[source.Source(p).address('t19')],
                  dates=[dict(printed=v,value=v) for v in ['2022','2026']])
        complete=dict(answer,information_dates=[fact])
        _,verified=run(p,concern,complete,complete,answer)
        self.assertEqual(verified['state'],'pending_approval')
        approval.check_years(verified,p['scope_years'])
        self.assertEqual(approval.eligible(p,verified),[])
        agent.review.authorize(p,verified)
