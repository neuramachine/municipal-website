"""Isolated lifecycle tests with synthetic pages, synthetic receipts and mocked HTTP only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
from urllib.error import HTTPError
import time
import ledger as L
import intake
import official_web as web
from refresh_official import Desk, Public, publish, route, save

URL='https://example.test/notice/'
ALT='https://example.test/also/'
BODY='''<html><head><title>Library schedule</title><meta itemprop="dateModified" content="clock"></head>
<body><main><nav>clock</nav><div class="current-time">clock</div><h1>Library schedule</h1>
<p>Library schedule for visitors on weekdays only.</p><h2>Weekdays</h2>
<table><tr><th>Desk</th><th>Opening</th></tr><tr><td>Library</td><td>09:00</td></tr></table>
<ul><li>Except holidays</li><li><a href="/help/">Assistance</a></li></ul>
<footer>clock</footer></main></body></html>'''.encode()

class Lifecycle(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d=self.d=Desk.__new__(Desk)
        d.city='test-city'
        d.signature=web.digest(web.encoded({}))
        d.root=Path(tmp.name)/d.city
        d.file=d.root/'queue.json'
        d.routes={URL:dict(origin='desk',kind='page',due=0)}
        d.queue=dict(history=[],routes=d.routes,reviews={},runs=[])
        d.hosts=['example.test']
        d.held=set()
        d.known,d.seeds,d.archive,d.aliases,d.base_hashes={},{},{},set(),set()
        d.args=SimpleNamespace(saved=False,delay=2,limit=1,url=[],retry=False,page_hours=12,
                  index_hours=6,intervals={},action='publish',reviews=None,base=False)
        self.reader=SimpleNamespace(city=d.city,settings={'signature':{}},directory=SimpleNamespace(municipality='Test'),
                                    catalog=SimpleNamespace(rows={},city_name='Test'))
        self.gateway={}
        self.web=web.WebIndex(d.root,self.reader,self.gateway)

    def store(self,body=BODY,url=URL,final=None):
        self.d.routes.setdefault(url,dict(origin='desk',kind='page',due=0))
        return self.d.store(url,body,dict(media='text/html',retrieved='2025-10-05',mode='live',final_url=final or url))

    def approve(self,year=2021):
        r=self.d.queue['history'][-1]
        label=dict(decision='retain',owner=self.d.city,published=str(year)+'-01-01',effective=None,expires=None)
        def receipt(who):
            return dict(label=label,reviewer=who,sha=r['sha'],reason='Synthetic only',evidence='fixture')
        self.d.queue['reviews'][r['key']]=dict(key=r['key'],sha=r['sha'],result='confirmed',
                           initial=receipt('A'),independent=receipt('B'),final=label)

    def update(self):
        publish(self.d)
        self.web.reload()
        return self.web.pages

    def fetch(self,response):
        self.d.routes[URL]['due']=0
        with patch.object(Public,'allow'),patch.object(intake,'fetch',side_effect=[response]) as req:
            self.d.run()
            return req.call_args[0][0]

    def test_body_and_exact_only(self):
        data=web.content(BODY,URL)
        self.assertIn('Desk = Library | Opening = 09:00',data['text'])
        self.assertIn('Weekdays',data['text'])
        self.assertIn('Except holidays',data['text'])
        self.assertIn('https://example.test/help/',data['text'])
        self.assertNotIn('clock',data['text'])
        self.assertEqual('new',self.store())
        self.assertEqual((),self.update())
        self.approve()
        page,=self.update()
        doc=page['doc']
        self.assertEqual(self.gateway[doc],web.digest(BODY))
        key=self.web.key
        with patch('official_web.version',side_effect=AssertionError):
            self.assertEqual('unchanged',self.store())
            self.assertEqual('decoration',self.store(BODY.replace(b'clock',b'noon')))
            self.update()
            self.assertEqual(key,self.web.key)
            self.assertEqual(self.web.source(doc)[0].read_bytes(),BODY)

    def test_history_changed_pending_and_revert(self):
        self.store()
        self.approve()
        prior,=self.update()
        self.assertEqual('changed',self.store(BODY.replace(b'09:00',b'13:00')))
        self.assertFalse(self.update()[0]['active'])
        self.assertFalse(list(self.web.candidates('library schedule')))
        self.assertFalse(list(self.web.candidates('library schedule 2025')))
        old,=self.web.candidates('library schedule 2021')
        self.assertIn('09:00',old['body'])
        self.approve(2022)
        self.assertEqual(2,len(self.update()))
        current,=self.web.candidates('library schedule')
        self.assertIn('13:00',current['body'])
        self.assertIn(prior['doc'],self.gateway)
        self.d.args.action='rollback'
        self.d.args.base=True
        self.assertEqual((),self.update())
        self.assertEqual({},self.gateway)
        self.d.args.base=False
        self.assertEqual(2,len(self.update()))

    def test_conditional_retry_removed_and_restart(self):
        r=self.d.routes[URL]
        self.d.args.intervals={URL:3}
        self.fetch((BODY,dict(media='text/html',final_url=URL,etag='"v1"',modified='Mon')))
        self.assertAlmostEqual(r['due']-time.time(),10800,delta=5)
        self.approve()
        self.update()
        self.assertNotIn(URL,self.d.schedule())
        req=self.fetch(None)
        self.assertEqual((req['etag'],req['modified'],req['sha']),('"v1"','Mon',web.digest(BODY)))
        self.assertEqual(1,len(L.read(self.d.file)['history']))
        self.fetch(HTTPError(URL,503,'unavailable',{},None))
        self.assertTrue(self.update()[0]['active'])
        self.assertGreater(r['due'],time.time())
        self.fetch(HTTPError(URL,410,'gone',{},None))
        self.assertFalse(self.update()[0]['active'])
        r['due']=0
        self.assertNotIn(URL,self.d.schedule())
        self.d.args.url=[URL]
        self.d.args.retry=True
        self.fetch((BODY,dict(media='text/html',final_url=URL)))
        self.assertTrue(self.update()[0]['active'])
        self.fetch(HTTPError(URL,403,'denied',{},None))
        self.assertFalse(self.update())
        self.assertFalse(self.gateway)

    def test_weekly_discovery_and_refresh(self):
        d=self.d
        d.args.limit=10
        d.args.index_hours=d.args.page_hours=168
        d.routes={f'https://example.test/section/{i}/':
                  dict(origin='desk',kind='page',due=0,last='previous' if i<12 else None)
                  for i in range(50)}
        checked={u for u,r in d.routes.items() if r['last']}
        refreshed=set()
        discovered=set()
        for week in range(6):
            tick=1700000000+week*604800
            with patch('refresh_official.time.time',return_value=tick):
                batch=d.schedule()
                self.assertEqual(batch,d.schedule())
            self.assertEqual(len(batch),10)
            self.assertEqual(len(set(batch)),10)
            fresh=set(batch)-checked
            self.assertEqual(len(fresh),5)
            discovered.update(fresh)
            refreshed.update(checked.intersection(batch))
            checked.update(fresh)
            for u in batch:
                d.routes[u].update(last=str(tick),due=tick+604800)
        self.assertEqual(len(discovered),30)
        self.assertTrue(refreshed & discovered)  # New pages rejoin the refresh pool.

    def test_spare_slots_and_priority(self):
        d=self.d
        for old,new,limit,want_old in [(1,12,10,1),(12,1,10,9),(0,11,10,0),
                                        (11,0,10,10),(8,8,5,3),(2,1,10,2),(5,5,2,1)]:
            with self.subTest(old=old,new=new,limit=limit):
                d.args.limit=limit
                d.routes={f'https://example.test/items/{i}/':
                          dict(origin='desk',kind='page',due=0,last='previous' if i<old else None)
                          for i in range(old+new)}
                batch=d.schedule()
                self.assertEqual(len(set(batch)),min(old+new,limit))
                self.assertEqual(sum(bool(d.routes[u]['last']) for u in batch),want_old)
        home='https://example.test/'
        sitemap=home+'site.xml'
        d.routes[home]=dict(origin='authority',kind='register',last='previous',due=1)
        d.routes[sitemap]=dict(origin='frontier',kind='sitemap',due=1)
        d.routes[URL]=dict(origin='desk',kind='page',last='previous',due=1)
        d.args.intervals={URL:2}
        d.args.limit=4
        self.assertTrue({home,sitemap,URL}.issubset(d.schedule()))
        d.args.limit=1
        self.assertIn(d.schedule()[0],(home,sitemap))

    def test_schedule_respects_gates_and_frozen_urls(self):
        d=self.d
        d.args.limit=3
        d.routes[URL]['last']='previous'
        d.routes[ALT]=dict(origin='desk',kind='page',due=0,saved=True)
        for suffix in ('blocked','held','future','login'):
            u='https://example.test/'+suffix+'/'
            d.routes[u]=dict(origin='desk',kind='page',due=9999999999 if suffix=='future' else 0)
            if suffix=='blocked':
                d.routes[u]['blocked']='restricted'
            if suffix=='held':
                d.held.add(u)
        d.routes['https://outside.test/']=dict(origin='desk',kind='page',due=0)
        self.assertEqual(d.schedule(),[URL,ALT])
        d.args.url=[ALT]
        self.assertEqual(d.schedule(),[ALT])
        d.args.url=[URL]
        self.assertEqual(d.schedule(),[URL])

    def test_cited_rule_includes_its_own_definition(self):
        definition='"Guests" – visitors other than registered members.'
        rule='Guests must leave before closing.'
        def select(articles,ids):
            records={}
            hits=[]
            passages=[]
            for i,blocks in enumerate(articles,1):
                text=' '.join(blocks)
                records[i]={'sha256':str(i)}
                hits.append(dict(ident=i,body=text,title='Notice',
                            focus=dict(blocks=blocks,dates={'published':None},history=False)))
                passages.append(dict(reference=i,text=text))
            catalog=SimpleNamespace(rows=records,source=lambda key:(None,'text/plain',str(key)))
            return web.answer(lambda *args,**kwargs:dict(blocks=ids,conflict=False),
                              'When must guests leave?',None,hits,passages,catalog)
        other=['"Guests" – everybody.']
        article=[definition,'Opening hours',rule]
        result=select([other,article],[4])
        self.assertEqual((result['reference'],result['quote']),(2,definition))
        self.assertEqual(result['additional'],[dict(reference=2,text=rule,quote=rule)])
        self.assertEqual(result,select([other,article],[2,4]))
        self.assertEqual(select([other,[rule]],[2])['quote'],rule)
        same=select([[rule],[rule]],[1,2])
        self.assertEqual((same['reference'],same['additional']),(1,[]))
        self.assertEqual(len(select([[rule],[rule+' Exceptions apply.']],[1,2])['additional']),1)
        self.assertEqual(select([article],[2,3])['reference'],0)
        self.assertFalse(web.definition_links([definition,'GuestsOnly'])[1])

    def test_discovery_and_host_boundary(self):
        self.d.routes[URL]['kind']='sitemap'
        raw=b'<urlset><url><loc>/also/</loc></url><url><loc>https://wrong.test/</loc></url><url><loc>/form.pdf</loc></url></urlset>'
        self.assertEqual('sitemap',self.store(raw))
        self.assertEqual([ALT],list(self.d.seeds))
        self.d.routes[URL]['kind']='page'
        self.store()
        self.assertIn('https://example.test/help/',self.d.seeds)
        for u in ('https://wrong.test/','https://example.test/login/','https://example.test/cart/',
                  'https://user@example.test/','https://example.test/submit/','https://example.test/a?token=1'):
            self.assertFalse(route(u,self.d.hosts))
        self.d.held.add(ALT)
        self.assertRaises(ValueError,self.store,BODY,URL,ALT)
        self.assertRaises(ValueError,Public(self.d).allow,ALT)

    def test_robots_denied_and_unavailable(self):
        policy=b'User-agent: *\nDisallow: /notice/\nSitemap: https://example.test/site.xml\n'
        with patch.object(Public,'pace'),patch.object(intake,'fetch',return_value=(policy,dict(media='text/plain'))):
            session=Public(self.d)
            self.assertRaises(PermissionError,session.allow,URL)
            self.assertIn('https://example.test/site.xml',self.d.seeds)
        with patch.object(Public,'pace'),patch.object(intake,'fetch',side_effect=HTTPError(URL,503,'again',{},None)) as call:
            session=Public(self.d)
            self.assertRaises(PermissionError,session.allow,URL)
            self.assertRaises(PermissionError,session.allow,ALT)
            self.assertEqual(call.call_count,1)

    def test_duplicate_and_conflict(self):
        self.store()
        self.approve()
        self.store(BODY,ALT,URL)
        self.approve()
        self.assertEqual(1,len(self.update()))
        self.store(BODY.replace(b'09:00',b'08:00'),ALT,URL)
        self.approve()
        self.assertTrue(all(p['conflict'] for p in self.update()))
        self.assertFalse(list(self.web.candidates('library schedule')))

    def test_tamper_and_staging(self):
        self.store()
        self.approve()
        proof=next(iter(self.d.queue['reviews'].values()))
        proof['independent']['reviewer']='A'
        self.assertRaises(ValueError,publish,self.d)
        # Publishing replaces the intake receipt with its compact copy.
        self.approve()
        proof=next(iter(self.d.queue['reviews'].values()))
        valid,=self.update()
        pointer=self.d.root/'current.json'
        save(pointer,dict(active='0'*64))
        with self.assertLogs('official_web',level='WARNING'):
            self.web.reload()
        self.assertIn(valid['doc'],self.gateway)
        path=self.web.source(valid['doc'])[0]
        path.write_bytes(b'changed')
        self.assertRaises(ValueError,self.web.source,valid['doc'])
        self.assertRaises(ValueError,web.version,self.d.root,valid,proof)

    def test_saved_and_paused(self):
        offline=self.d.root.parent/'local.html'
        offline.write_bytes(BODY)
        self.d.archive[URL]=(str(offline),web.digest(BODY),'2024-03-10',URL)
        self.d.args.saved=True
        with patch.object(L,'DATA',offline.parent.resolve()),patch.object(intake,'fetch',side_effect=AssertionError):
            self.d.run()
            self.assertNotIn(URL,self.d.schedule())
            self.assertEqual(self.d.queue['history'][0]['retrieved'],'2024-03-10')
            with patch.object(L,'STOPS',(offline,)):
                self.assertRaises(ValueError,self.d.run)

if __name__=='__main__':
    main()
