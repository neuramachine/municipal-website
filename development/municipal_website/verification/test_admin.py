"""Local gateway and enrichment contract tests. Credentials and provider responses are synthetic."""
from contextlib import closing, nullcontext
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

SITE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SITE), str(SITE.parent), str(SITE/'deployment/macos')]
import accounts
import enrich_batch
import enrichment as e
import enrichment_desk
import enrichment_review
import gateway
import membership
import site_activity
import test_enrichment as fixtures


class AccountTests(unittest.TestCase):
    credentials = {'email':'Test@example.org', 'password':'A private testing password'}

    @classmethod
    def setUpClass(cls):
        cls.site = gateway.Gateway(('127.0.0.1',0), 1, {'anonymous':True,'hostname':'city.example'}, {}, {})
        cls.site.ready = True
        cls.origin = 'http://127.0.0.1:' + str(cls.site.server_port)
        cls.thread = Thread(target=cls.site.serve_forever)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.site.shutdown()
        cls.thread.join()
        cls.site.server_close()

    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.desk = Mock()
        self.desk.action.return_value = {'checked':True}
        self.site.accounts = self.accounts = accounts.Accounts(Path(directory)/'accounts', self.desk)
        self.accounts.client = self.accounts.secret = None

    def request(self, route, data=None, cookie='', *, public=False, origin=None):
        headers = {'Cookie':cookie}
        if public:
            headers.update({'Host':('city.example' if public is True else public), 'X-Forwarded-Proto':'https'})
        if data is not None:
            headers.update({'Origin': origin or ('https://city.example' if public else self.origin),
                            'Content-Type':'application/json'})
        with closing(HTTPConnection('127.0.0.1', self.site.server_port, timeout=5)) as conn:
            conn.request('POST' if data is not None else 'GET', route if route.startswith('/') else accounts.ROOT+route,
                         json.dumps(data) if data is not None else None, headers)
            # Finishing an answer records quota and activity after the response
            # is sent. Wait for the test server to close its end before removing
            # the temporary SQLite directory or starting another request.
            with (closing(conn.sock.dup()) if route == '/context-api/ask' else nullcontext()) as socket:
                response = conn.getresponse()
                raw = response.read()
                if socket is not None:
                    self.assertEqual(socket.recv(1), b'')
            return response.status, response.headers, json.loads(raw) if raw else {}

    def session(self, path, payload, **kwargs):
        status, headers, _ = self.request(path, payload, **kwargs)
        self.assertEqual(status, 200)
        cookie = headers['Set-Cookie']
        for attr in ('HttpOnly','Path=/_account/','SameSite=Lax'):
            self.assertIn(attr,cookie)
        self.assertEqual('Secure' in cookie, kwargs.get('public', False))
        return cookie.split(';')[0]

    @patch('accounts.google_request')
    def test_public_google_both_hosts(self, provider):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.site.accounts = public = accounts.Accounts(folder, email_only=True)
        origins = {'https://city.example', 'https://new.city.example'}
        path = folder / 'production.json'
        web = dict(client_id='test.apps.googleusercontent.com', client_secret='fixture',
                   redirect_uris=[o + accounts.CALLBACK for o in origins])
        path.write_text(json.dumps(dict(web=web)))
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            public.configure_public_google(path, origins)
        path.chmod(0o600)
        with self.assertRaises(ValueError):
            public.configure_public_google(path, {'https://wrong.example', 'https://city.example'})
        public.configure_public_google(path, origins)
        self.assertFalse(self.request('session')[2]['google'])
        self.assertEqual(self.request('google', {})[0], 503)
        for origin in sorted(origins):
            host = urlsplit(origin).netloc
            with patch.dict(self.site.hosts, {host:origin}):
                def call(route, payload=None, cookie=''):
                    return self.request(route, payload, cookie, public=host, origin=origin)
                self.assertTrue(call('session')[2]['google'])
                status, headers, data = call('google', {})
                self.assertEqual(status, 200)
                self.assertIn('Secure', headers['Set-Cookie'])
                cookie = headers['Set-Cookie'].split(';')[0]
                params = parse_qs(urlsplit(data['url']).query)
                self.assertEqual(params['redirect_uri'], [origin + accounts.CALLBACK])
                callback = 'google/callback?code=fixture&state=' + params['state'][0]
                provider.side_effect = [{'access_token':'example'}, dict(
                    sub='42', email_verified=True, email=self.credentials['email'])]
                status, headers, _ = call(callback, cookie=cookie)
                self.assertEqual(status, 303)
                self.assertEqual(headers['Location'], accounts.ROOT+'#signed-in')
                session = call('session', cookie=headers.get_all('Set-Cookie')[-1].split(';')[0])[2]
                self.assertEqual(session['email'], 'test@example.org')
                self.assertFalse(session['admin'] or session['links'])
                self.assertEqual(call('desk/')[0], 404)

    def test_public_email_only_ignores_google_and_has_no_desk(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        (folder/'google.json').write_text('{}')
        with patch.dict('os.environ', MUNICIPAL_GOOGLE_CLIENT_ID='dummy', MUNICIPAL_GOOGLE_CLIENT_SECRET='dummy'):
            self.site.accounts = accounts.Accounts(folder, email_only=True)
        session = self.request('session', public=True)[2]
        self.assertFalse(session['google'] or session['admin'] or session['links'])
        for path in ('desk/', 'launcher', 'members'):
            self.assertEqual(self.request(path, public=True)[0], 404)
        self.assertEqual(self.request('register', self.credentials, public=True)[0], 200)

    def test_guest_and_email_accounts(self):
        self.assertEqual(self.request('desk/status')[0],401)
        self.assertEqual(self.request('desk/',None)[0],303)
        self.assertEqual(self.request('register',dict(self.credentials,password='too short'))[0],400)
        cookie = self.session('register',dict(self.credentials, admin=True, role='admin'))
        status = self.request('session', cookie=cookie)[2]
        self.assertEqual(status, dict(email='test@example.org', admin=False, links=[], google=False,
                              tier='free', requested=False, search=dict(limit=20,remaining=20),
                              limits=dict(guest=10,free=20,paid=100,admin=None)))
        self.assertEqual(self.request('desk/status', cookie=cookie)[0],403)
        self.assertEqual(self.request('desk/submit',{'paid':True},cookie)[0],403)
        self.desk.action.assert_not_called()
        self.assertEqual(self.request('login',dict(self.credentials,password='wrong'))[0],401)
        self.assertEqual(self.request('register',self.credentials)[0],409)
        second = self.session('login',self.credentials,cookie=cookie)
        self.assertNotEqual(second,cookie)
        self.assertIsNone(self.request('session',cookie=cookie)[2]['email'])
        self.assertEqual(self.request('logout',{},second)[0],200)
        self.assertIsNone(self.request('session',cookie=second)[2]['email'])
        saved = self.accounts.path.read_bytes()
        self.assertNotIn(self.credentials['password'].encode(),saved)
        self.assertNotIn(second.split('=')[1].encode(),saved)

    def test_local_edition_is_admin_only(self):
        invitation=self.accounts.setup_link(self.origin).split('#setup=')[1]
        cookie=self.session('register',dict(self.credentials,setup=invitation))
        payload=dict(side='current',view='',search='')
        with patch('accounts.LOCAL_GOOGLE',self.origin), patch('accounts.katzrin',return_value=({'ok':True},200)) as proxy:
            for route,data in [('katzrin-status',None),('katzrin-reader',payload),
                               ('katzrin-review',dict(action='approve',case='b'*64,edition='e'*64))]:
                self.assertEqual(self.request(route,data)[0],403)
                self.assertNotEqual(self.request(route,data,cookie,public=True)[0],200)
                if data is not None:
                    self.assertEqual(self.request(route,data,cookie,origin='https://example.org')[0],403)
                proxy.assert_not_called()
                self.assertEqual(self.request(route,data,cookie)[2],{'ok':True})
                proxy.assert_called_once()
                proxy.reset_mock()
        with patch('accounts.LOCAL_GOOGLE',self.origin):
            self.assertEqual(self.request('katzrin-reader',dict(payload,search='query'),cookie)[0],400)
            self.assertEqual(self.request('katzrin-review',dict(action='process',case='a'*64,edition='e'*64),cookie)[0],400)

    def test_local_manual_update(self):
        with patch('http.client.HTTPConnection') as connect:
            self.assertEqual(self.request('update-katzrin',{})[0],403)
            invitation=self.accounts.setup_link(self.origin).split('#setup=')[1]
            cookie=self.session('register',dict(self.credentials,setup=invitation))
            self.assertEqual(self.request('update-katzrin',dict(target='other'),cookie)[0],400)
            self.assertEqual(self.request('update-katzrin',{},cookie,origin='http://example.org')[0],403)
            self.assertNotEqual(self.request('update-katzrin',{},cookie,public=True)[0],202)
            connect.assert_not_called()
            with patch('accounts.Path.home',return_value=self.accounts.path.parent):
                key=self.accounts.path.parent/'Desktop/projects/DocSegmantation/runs/website-updates/owner.key'
                key.parent.mkdir(parents=True)
                key.write_text('disposable')
                key.chmod(0o600)
                conn=connect.return_value
                conn.getresponse.return_value.status=202
                response=self.request('update-katzrin',{},cookie)
                self.assertEqual((response[0],response[2]),(202,dict(started=True)))
                connect.assert_called_once_with('127.0.0.1',32240,timeout=4)
                self.assertEqual(conn.request.call_args.args,('POST','/update-katzrin'))
                conn.getresponse.return_value.status=409
                self.assertEqual(self.request('update-katzrin',{},cookie)[0],409)

    def test_one_time_admin_setup_logout_and_expiry(self):
        setup = self.accounts.setup_link(self.origin).split('#setup=')[1]
        bad = self.request('register',dict(self.credentials, setup='wrong'))
        self.assertEqual(bad[0],403)
        cookie = self.session('register',dict(self.credentials,setup=setup))
        session = self.request('session',cookie=cookie)[2]
        self.assertTrue(session['admin'])
        self.assertEqual(len(session['links']),6)
        self.assertIn(['Logs', '/_account/logs/'],session['links'])
        self.assertIn(['Analytics', '/_account/analytics/'],session['links'])
        self.assertNotIn('#',self.accounts.setup_link(self.origin))
        self.assertEqual(self.request('login',dict(self.credentials,setup=setup))[0],403)
        self.assertEqual(self.request('desk/status',cookie=cookie)[2],{'checked':True})
        self.assertEqual(self.request('desk/build',{},cookie,origin='http://127.0.0.1:8786')[0],403)
        self.assertEqual(self.request('desk/build',cookie=cookie)[0],404)
        self.desk.action.assert_called_once_with('status',{})
        self.assertEqual(self.request('logout',{},cookie)[0],200)
        self.assertEqual(self.request('desk/status',cookie=cookie)[0],401)
        new = self.session('login',self.credentials)
        with closing(self.accounts.db()) as db, db:
            db.execute('UPDATE sessions SET expires=0')
        self.assertEqual(self.request('desk/status',cookie=new)[0],401)

    def test_public_domain_and_origin(self):
        self.assertEqual(self.request('register', self.credentials,origin='https://another.example')[0],403)
        self.assertEqual(self.request('google',{})[0],503)
        linkage = self.accounts.setup_link(self.origin).split('#setup=')[1]
        self.assertEqual(self.request('register',dict(self.credentials,setup=linkage),public=True)[0],403)
        self.session('register',dict(self.credentials,setup=linkage))
        cookie = self.session('login',self.credentials,public=True)
        self.assertFalse(self.request('session',cookie=cookie,public=True)[2]['admin'])
        self.assertEqual(self.request('desk/status',cookie=cookie,public=True)[0],404)
        self.assertEqual(self.request('desk/activate',{},cookie,public=True)[0],404)

    def cookies(self, route, data=None, prior='', *, public=False):
        code, headers, _ = self.request(route,data,prior,public=public)
        self.assertEqual(code,200)
        return '; '.join(row.split(';')[0] for row in headers.get_all('Set-Cookie'))

    def test_membership_requests_roles_and_revocation(self):
        link = self.accounts.setup_link(self.origin).split('#setup=')[1]
        admin = self.cookies('register',dict(self.credentials,setup=link,email='admin@city.test'))
        user = self.cookies('register',dict(self.credentials,admin=True,paid=True,plan='paid'))
        self.assertEqual(self.request('request-upgrade',{})[0],401)
        self.assertEqual(self.request('members',cookie=user)[0],403)
        self.assertEqual(self.request('members',cookie=admin,public=True)[0],404)
        for _ in range(2):
            self.assertEqual(self.request('request-upgrade',{'plan':'paid'},user)[0],200)
        session = self.request('session',cookie=user)[2]
        self.assertTrue(session['requested'])
        self.assertEqual(session['tier'],'free')
        rows = self.request('members',cookie=admin)[2]['members']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0],dict(id=2,email='test@example.org',google=0,state='requested'))
        plan = dict(user=2,plan='paid')
        self.assertEqual(self.request('membership',plan,user)[0],403)
        self.assertEqual(self.request('membership',plan,admin,public=True)[0],404)
        self.assertEqual(self.request('membership',plan,admin,origin='http://127.0.0.1:8817')[0],403)
        for bad in [dict(user=1),dict(user=True),dict(plan='admin')]:
            self.assertEqual(self.request('membership',dict(plan,**bad),admin)[0],400)
        self.assertEqual(self.request('membership',plan,admin)[0],200)
        session = self.request('session',cookie=user)[2]
        self.assertEqual((session['tier'],session['requested'],session['search']['remaining']),('paid',False,100))
        self.assertFalse(session['admin'])
        self.assertEqual(self.request('desk/status',cookie=user)[0],403)
        self.assertEqual(self.request('membership',dict(plan,plan='free'),admin)[0],200)
        self.assertEqual(self.request('session',cookie=user)[2]['tier'],'free')

    @patch('gateway.HTTPConnection')
    def test_guest_trials_and_failed_searches(self, origin):
        self.site._answers.clear()
        headers = self.request('session')[1].get_all('Set-Cookie')
        self.assertTrue(any('Path=/context-api/' in h and 'HttpOnly' in h for h in headers))
        guest = '; '.join(h.split(';')[0] for h in headers)
        path = '/context-api/ask'
        question = dict(query='How was the budget set?')
        self.assertEqual(self.request(path,question)[0],401)
        self.assertEqual(self.request(path,dict(question,paid='true'),guest)[0],400)
        origin.assert_not_called()
        upstream = origin.return_value.getresponse.return_value
        upstream.status = 200
        for status in ['busy','timed_out','model_unavailable','address']:
            upstream.read.return_value = json.dumps(dict(status=status,results=[])).encode()
            self.assertEqual(self.request(path,question,guest)[0],200)
        upstream.status = 503
        self.assertEqual(self.request(path,question,guest)[0],503)
        upstream.status = 200
        upstream.read.return_value = b'{"results":[],"status":"insufficient_evidence"}'
        self.assertEqual(self.request('/context-api/search-suggestions',question,guest)[0],200)
        with patch.object(self.site,'allow_answer',return_value=False):
            self.assertEqual(self.request(path,question,guest)[0],429)
        self.assertEqual(self.request('session',cookie=guest)[2]['search']['remaining'],10)
        self.site._answers.clear()
        for i in range(10):
            if i == 6:  # Simulate the next minute without resetting the browser quota.
                self.assertEqual(self.request(path,question,guest)[0],429)
                self.site._answers.clear()
            self.assertEqual(self.request(path,question,guest)[0],200)
        # A refresh must preserve the count. A denied search never reaches the model.
        guest = self.cookies('session',prior=guest)
        origin.reset_mock()
        status,_,value = self.request(path,question,guest)
        self.assertEqual((status,value),(401,dict(access='sign_in')))
        origin.assert_not_called()
        self.assertEqual(self.request('session',cookie=guest)[2]['search']['remaining'],0)
        self.assertNotIn(question['query'].encode(), self.accounts.path.read_bytes())
        self.assertEqual(self.request('/context-api/search-suggestions',question,guest)[0],200)

    @patch('gateway.HTTPConnection')
    def test_only_local_admin_skips_minute_and_account_limits(self, origin):
        setup = self.accounts.setup_link(self.origin).split('#setup=')[1]
        admin = self.cookies('register',dict(self.credentials,setup=setup))
        public = self.cookies('login',self.credentials,public=True)
        self.assertEqual(self.request('session',cookie=admin)[2]['search'],dict(limit=None,remaining=None))
        upstream = origin.return_value.getresponse.return_value
        upstream.status = 200
        upstream.read.return_value = b'{"results":[],"status":"insufficient_evidence"}'
        path, question = '/context-api/ask', dict(query='Budget?')
        self.site._answers.clear()
        self.addCleanup(self.site._answers.clear)
        for _ in range(6):
            self.assertTrue(self.site.allow_answer())
        for _ in range(21):
            self.assertEqual(self.request(path,question,admin)[0],200)
        self.assertEqual(self.request(path,question,public,public=True)[0],429)
        self.assertEqual(self.request('session',cookie=public,public=True)[2]['search']['remaining'],20)
        self.assertEqual(self.request('logout',{},admin)[0],200)
        self.assertEqual(self.request(path,question,admin)[0],401)

    def test_account_limits_concurrency_logout_and_new_day(self):
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime
        user = self.cookies('register',self.credentials)
        second = self.cookies('login',self.credentials)
        reserve = lambda cookie: self.accounts.reserve('ai_search',{'Cookie':cookie},self.origin)
        # Two browsers share the final slot. A failed request gives it back.
        for _ in range(19):
            reserve(user).finish(True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            active = list(pool.map(reserve, (user,second)))
        self.assertEqual([r.denial for r in active].count((403,'upgrade')),1)
        for res in active:
            res.finish(False)
        reserve(second).finish(True)
        self.assertEqual(reserve(user).denial,(403,'upgrade'))
        with closing(self.accounts.db()) as db, db:
            db.execute("INSERT INTO memberships VALUES (1,'paid')")
        self.assertEqual(self.request('session',cookie=second)[2]['search']['remaining'],80)
        with patch.dict(membership.LIMITS, ai_search=dict(membership.LIMITS['ai_search'],paid=20)):
            self.assertEqual(reserve(second).denial,(429,'daily_limit'))
        with closing(self.accounts.db()) as db, db:
            db.execute('DELETE FROM memberships')
        self.assertEqual(reserve(second).denial,(403,'upgrade'))
        self.assertEqual(self.request('logout',{},user)[0],200)
        self.assertEqual(reserve(user).denial,(401,'sign_in'))
        # Simulate midnight, with session expiry moved beyond it for this check.
        midnight = datetime.now(membership.LOCAL_TIME).replace(hour=0,minute=0,second=0,microsecond=0)
        tomorrow = (midnight + membership.timedelta(days=1)).timestamp()
        with closing(self.accounts.db()) as db, db:
            db.execute('UPDATE sessions SET expires=?',(tomorrow+600,))
            db.execute('UPDATE search_keys SET expires=?',(tomorrow+600,))
        with patch('membership.time',return_value=tomorrow):
            self.assertIsNone(reserve(second).denial)

    def test_analytics_requires_a_current_local_admin_session(self):
        setup = self.accounts.setup_link(self.origin).split('#setup=')[1]
        admin = self.cookies('register',dict(self.credentials,setup=setup))
        viewer = self.cookies('register',dict(self.credentials,email='resident@example.test'))
        filters = dict(days=7,site='all')
        path = 'analytics/summary'
        for route, data in [('analytics/',None), ('analytics/analytics.js',None),
                            ('analytics/analytics.css',None), (path,filters)]:
            self.assertEqual(self.request(route,data)[0],401)
            self.assertEqual(self.request(route,data,viewer)[0],403)
            self.assertEqual(self.request(route,data,admin,public=True)[0],404)
        self.assertEqual(self.request(path,filters,admin,origin='https://elsewhere.example')[0],403)
        self.assertEqual(self.request(path,dict(filters,days=True),admin)[0],400)
        self.assertEqual(self.request(path,dict(filters,site='elsewhere'),admin)[0],400)
        self.assertEqual(self.request('activity',{'event':'visit'},admin)[0],200)
        report = self.request(path,filters,admin)[2]
        self.assertEqual(report['source'],'local')
        with patch('production_activity.public_summary',side_effect=OSError) as remote:
            public_filters = dict(filters,source='public')
            self.assertEqual(self.request(path,public_filters,viewer)[0],403)
            self.assertEqual(self.request(path,public_filters,admin,public=True)[0],404)
            remote.assert_not_called()
            self.assertEqual(self.request(path,public_filters,admin)[0],503)
            remote.assert_called_once_with(7,'all')
        self.assertEqual(report['totals'],{})
        self.assertEqual(report['accounts'],dict(free=1,members=0,pending=0))
        self.assertIsNone(report['average_ms'])
        self.request('request-upgrade',{},viewer)
        self.assertEqual(self.request(path,filters,admin)[2]['accounts'],dict(free=1,members=0,pending=1))
        self.request('membership',dict(user=2,plan='paid'),admin)
        self.assertEqual(self.request(path,filters,admin)[2]['accounts'],dict(free=0,members=1,pending=0))
        self.request('logout',{},admin)
        self.assertEqual(self.request(path,filters,admin)[0],401)

    def test_analytics_browser_actions_and_rankings(self):
        setup = self.accounts.setup_link(self.origin).split('#setup=')[1]
        admin = self.cookies('register',dict(self.credentials,setup=setup))
        self.desk.catalog.rows = {'doc':dict(title='Official minutes')}
        presentation = dict(episodes=[dict(id='r',subject='School funding')],
            topic_graph=dict(nodes=[dict(id='edu',label='Education',parent_id=None),
                                    dict(id='school',label='School',parent_id='edu'),
                                    dict(id='money',label='Finance',parent_id=None)],
                assignments=[dict(episode_id='r',topic_ids=['school','edu','money'])]))
        with patch.multiple(self.site, records={'r'}, citations={'doc':'hash'}, evidence={'ref':'doc'},
                            resources={'/api/presentation':json.dumps(presentation).encode()}):
            for invalid in [dict(event='answered'),dict(event='visit',query='private question'),
                            dict(event='record',item='private question'),dict(event='source',item='foreign')]:
                self.assertEqual(self.request('activity',invalid)[0],400)
            self.assertEqual(self.request('activity',dict(event='visit'),origin='https://other.test')[0],403)
            for action in [dict(event='visit'),dict(event='reload'),dict(event='source',item='ref'),
                           dict(event='source',item='doc'),dict(event='record',item='r')]:
                self.assertEqual(self.request('activity',action)[0],200)
            with patch.object(self.site,'reader_origins',{self.origin}):
                self.request('activity',dict(event='visit'))
            data = self.request('analytics/summary',dict(days=7,site='all'),admin)[2]
            self.assertEqual(data['totals'],dict(loads=3,visit=2,reload=1,source=2,record=1))
            self.assertEqual(data['sources'],[dict(id='doc',title='Official minutes',count=2)])
            self.assertEqual(data['records'],[dict(id='r',title='School funding',count=1)])
            self.assertEqual([(r['title'],r['count']) for r in data['topics']],[('Education',1),('Finance',1)])
            self.assertEqual(self.request('analytics/summary',dict(days=1,site='reader'),admin)[2]['totals'],
                             dict(visit=1,loads=1))
            self.assertNotIn('example.org',json.dumps(data))
            self.assertNotIn(b'private question',self.accounts.activity.path.read_bytes())

    def test_analytics_daily_windows_and_retention(self):
        from datetime import date, timedelta
        end = date(2026,12,14)
        with patch('site_activity.today',return_value=date(2024,12,31)) as clock:
            activity = site_activity.Activity(self.accounts.path.parent.parent)
            activity.count('classic','visit')
            clock.return_value = date(2025,1,1)
            activity.count('classic','visit')
            for age,ms in [(29,3000),(6,1000),(0,2000)]:
                clock.return_value = end-timedelta(days=age)
                activity.count('classic','answered',elapsed_ms=ms)
            activity.count('reader','insufficient_evidence',elapsed_ms=5000)
            activity.count('classic','timed_out',elapsed_ms=60000)
            with closing(self.accounts.db()) as db:
                for days,n,avg in [(1,3,3500),(7,4,2667),(30,5,2750)]:
                    data = activity.summary(days,'all',db,self.site,self.desk.catalog)
                    self.assertEqual(len(data['daily']),days)
                    self.assertEqual(data['totals']['requests'],n)
                    self.assertEqual(data['average_ms'],avg)
                months = activity.summary('24m','all',db,self.site,self.desk.catalog)['monthly']
                self.assertEqual((len(months),min(months),max(months)),(24,'2025-01','2026-12'))
                self.assertEqual(months['2025-01']['visit'],1)
                self.assertEqual(months['2026-12']['requests'],4)
            with closing(activity.connect()) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM counts').fetchone()[0],6)

    @patch('gateway.HTTPConnection')
    def test_analytics_counts_only_final_search_outcomes(self, origin):
        self.site._answers.clear()
        log = self.enterContext(gateway.operation_log.Operations(self.accounts.path.parent))
        self.enterContext(patch.object(self.site,'operations',log))
        admin = self.cookies('register',dict(self.credentials,setup=self.accounts.setup_link(self.origin).split('#setup=')[1]))
        guest = self.cookies('session')
        upstream = origin.return_value.getresponse.return_value
        upstream.status = 200
        question = dict(query='How was the budget set?')
        ask = '/context-api/ask'
        with patch.object(self.site,'allow_answer',return_value=True):
            upstream.read.return_value = b'{"status":"busy","results":[]}'
            self.request(ask,question,admin)
            self.request('/context-api/search-suggestions',question,guest)
            for status in ('busy','address','timed_out','model_unavailable'):
                upstream.read.return_value = json.dumps(dict(status=status,results=[])).encode()
                self.request(ask,question,guest)
            row = dict(source='/context-api/corpus-source/doc-'+'a'*20)
            upstream.read.return_value = json.dumps(dict(status='answered',results=[row],
                                                         statements=[dict(reference=1,text='A cited statement')])).encode()
            self.assertEqual(self.request(ask,question,guest)[2]['status'],'insufficient_evidence')
            with patch.object(self.site,'citations',{'doc-'+'a'*20:'ok'}):
                self.assertEqual(self.request(ask,question,guest)[2]['status'],'answered')
        with patch.object(self.site,'allow_answer',return_value=False):
            self.assertEqual(self.request(ask,question,guest)[0],429)
        self.assertEqual(self.request('session',cookie=guest)[2]['search']['remaining'],8)
        report = self.request('analytics/summary',dict(days=1,site='all'),admin)[2]
        self.assertEqual(report['totals'],dict(busy=2,timed_out=1,failed=1,answered=1,
                                              insufficient_evidence=1,requests=6))
        self.assertNotIn(question['query'].encode(),self.accounts.activity.path.read_bytes())
        log.queue.join()
        rows = log.query({})['rows']
        # One registration plus eight searches including admin and address. No suggestions.
        self.assertCountEqual([r['route'] for r in rows],['/_account/register']+[ask]*8)
        self.assertEqual([r['level'] for r in rows if r['event']=='model_unavailable'],['error'])
        self.assertNotIn(question['query'].encode(),log.path.read_bytes())

    def test_throttle(self):
        with closing(self.accounts.db()) as db:
            for _ in range(8):
                self.accounts.throttle(db,'email:test@example.org')
        self.assertEqual(self.request('login',self.credentials)[0],429)

    def test_reopening_setup_requires_local_store_and_replaces_old_link(self):
        import local_rag
        old = self.accounts.setup_link(self.origin).split('#setup=')[1]
        with patch.object(local_rag, 'state', self.accounts.path.parent.parent), \
             patch.object(local_rag, 'admin_origin', self.origin), \
             patch.object(local_rag.webbrowser, 'open') as opened:
            self.assertTrue(local_rag.reopen())
        fresh = opened.call_args.args[0].split('#setup=')[1]
        self.assertNotEqual(old,fresh)
        self.assertEqual(self.request('register',dict(self.credentials,setup=old))[0],403)
        self.session('register',dict(self.credentials,setup=fresh))
        self.assertEqual(self.request('launcher',public=True)[0],404)

    def begin_google(self):
        self.accounts.client, self.accounts.secret = 'test-client','test-private'
        status, headers, result = self.request('google',{})
        self.assertEqual(status,200)
        params = parse_qs(urlsplit(result['url']).query)
        self.assertEqual(params['redirect_uri'],[self.origin+accounts.CALLBACK])
        self.assertEqual(params['code_challenge_method'],['S256'])
        self.assertNotIn('test-private', result['url'])
        return 'google/callback?code=example&state='+params['state'][0],headers['Set-Cookie'].split(';')[0]

    @patch('accounts.google_request')
    def test_reader_google_callback_returns_to_starting_port(self, provider):
        self.accounts.client, self.accounts.secret = 'test-client','test-private'
        with patch.object(accounts, 'LOCAL_READER', self.origin), \
             patch.dict(self.site.hosts, {'callback.test':accounts.LOCAL_GOOGLE}):
            def start():
                status, headers, data = self.request('google', {})
                self.assertEqual(status, 200)
                params = parse_qs(urlsplit(data['url']).query)
                self.assertEqual(params['redirect_uri'], [accounts.LOCAL_GOOGLE+accounts.CALLBACK])
                return 'google/callback?state='+params['state'][0], headers['Set-Cookie'].split(';')[0]

            route, cookie = start()
            callback = route+'&code=example'
            self.assertIn('failed', self.request(callback, cookie=cookie)[1]['Location'])
            self.assertIn('failed', self.request(callback, public='callback.test')[1]['Location'])
            provider.assert_not_called()
            provider.side_effect = [{'access_token':'example'}, dict(
                sub='42', email_verified=True, email=self.credentials['email'])]
            status, headers, _ = self.request(callback, cookie=cookie, public='callback.test')
            self.assertEqual(status, 303)
            self.assertEqual(headers['Location'], self.origin+accounts.ROOT+'#signed-in')
            self.assertEqual(provider.call_args_list[0].kwargs['fields']['redirect_uri'],
                             accounts.LOCAL_GOOGLE+accounts.CALLBACK)
            sid = headers.get_all('Set-Cookie')[-1].split(';')[0]
            self.assertEqual(self.request('session', cookie=sid)[2]['email'], 'test@example.org')
            self.assertIn('failed', self.request(callback, cookie=cookie, public='callback.test')[1]['Location'])
            route, cookie = start()
            failed = self.request(route+'&error=access_denied', cookie=cookie, public='callback.test')
            self.assertEqual(failed[1]['Location'], self.origin+accounts.ROOT+'#google_failed')
            self.assertEqual(provider.call_count, 2)

    @patch('accounts.google_request')
    def test_google_session_and_separate_identities(self, provider):
        setup = self.accounts.setup_link(self.origin).split('#setup=')[1]
        self.session('register',dict(self.credentials,setup=setup))
        callback, cookie = self.begin_google()
        self.assertIn('failed', self.request(callback)[1]['Location'])
        provider.assert_not_called()
        provider.side_effect = [{'access_token':'example'},dict(sub='42', email_verified=True,
                                                               email=self.credentials['email'])]
        status, headers, _ = self.request(callback,cookie=cookie)
        self.assertEqual(status,303)
        self.assertEqual(headers['Location'], accounts.ROOT+'#signed-in')
        self.assertTrue(provider.call_args_list[0].kwargs['fields']['code_verifier'])
        session_cookie = headers.get_all('Set-Cookie')[-1].split(';')[0]
        session = self.request('session',cookie=session_cookie)[2]
        self.assertEqual(session['email'],'test@example.org')
        self.assertFalse(session['admin'])
        self.assertIn('failed',self.request(callback,cookie=cookie)[1]['Location'])
        self.assertEqual(provider.call_count,2)

    @patch('accounts.google_request')
    def test_google_rejects_unverified_emails(self, provider):
        callback,cookie = self.begin_google()
        provider.side_effect = [{'access_token':'example'},dict(sub='42', email_verified=False,
                                                               email=self.credentials['email'])]
        self.assertIn('failed',self.request(callback,cookie=cookie)[1]['Location'])
        with closing(self.accounts.db()) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM users').fetchone()[0],0)


class DeskTests(unittest.TestCase):
    opts = dict(stage='wording', expand=False, limit=4, budget='20')

    def setUp(self):
        fixture = fixtures.Workflow()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fx = fixture
        parity = fixture.path/'packing-parity.json'
        parity.write_text('{"approved_citation_versions":{}}')
        fixture.settings['signature'][parity.name] = enrichment_desk.fingerprint(parity)
        with closing(sqlite3.connect(fixture.src)) as db, db:
            db.execute('UPDATE settings SET data=?',(e.encode(fixture.settings),))
        for file,data in [('decisions',[]),('resolutions',[]),('issues',[]),('audit',dict(errors=[]))]:
            (fixture.path/(file+'.json')).write_text(e.encode(data))
        (fixture.path/'checkpoint').symlink_to(fixture.path, target_is_directory=True)
        (fixture.path/'official-sources.zip').hardlink_to(fixture.archive)
        enrichment_review.build(fixture.db,fixture.output)
        base = SimpleNamespace(uri=fixture.src.as_uri()+'?mode=ro', settings=fixture.settings,
                               enrichment=fixture.runtime(),city='c')
        self.catalog = SimpleNamespace(research=base)
        self.api = fixture.api
        self.open()

    def open(self):
        self.desk = enrichment_desk.EnrichmentDesk(self.catalog,self.fx.src,self.fx.path,
                     self.fx.path,self.fx.path,self.fx.output,None)
        self.desk.api = lambda key: self.api
        self.addCleanup(self.desk.close)

    def action(self,action,**data):
        return self.desk.action(action,data)

    def submit(self):
        plan = self.action('plan',**self.opts)
        return self.action('submit',**self.opts,plan=plan['plan'],paid=True)['job']

    def test_plan_guards_and_detail(self):
        self.assertEqual(self.action('status')['records'][0]['state'],'Waiting')
        self.assertEqual(self.action('detail',id=self.fx.key)['passages'][0]['text'],'confidential raw')
        preview = self.action('plan',**self.opts)
        self.assertNotIn('confidential',str(preview))
        with self.assertRaises(ValueError):
            self.action('submit',**self.opts,plan=preview['plan'])
        with self.assertRaises(ValueError):
            self.action('submit',**dict(self.opts,limit=20),plan=preview['plan'],paid=True)
        for extras in (dict(expand=True),dict(budget='21'),dict(budget='NaN'),dict(limit=-1)):
            with self.assertRaises(ValueError):
                self.action('plan',**dict(self.opts,**extras))
        self.assertEqual(self.api.sent,[])
        self.assertEqual(self.action('status')['ledger']['estimated'],0)

    def test_cancellation_and_retry_reservation(self):
        job = self.submit()
        self.api.status = 'in_progress'
        self.api.cancel = Mock(return_value=dict(id='batch_1',input_file_id='file-input',status='cancelling'))
        with self.assertRaises(ValueError):
            self.action('cancel',job=job)
        result = self.action('cancel',job=job,confirm=True)
        self.assertEqual(result['status'],'cancelling')
        self.api.cancel.assert_called_once_with('batch_1')
        held = self.action('status')['ledger']['reserved']
        self.assertGreater(held,0)
        self.api.status = 'cancelled'
        self.assertEqual(self.action('collect', job=job)['received'],0)
        self.assertEqual(self.action('status')['ledger']['unknown'],held)
        self.assertEqual(self.action('retry',job=job)['requeued'],1)
        self.assertEqual(self.action('status')['ledger']['unknown'],held)

    def test_review_and_search_switch(self):
        job = self.submit()
        self.api.respond(fixtures.WORDING)
        self.action('collect',job=job)
        detail = self.action('detail',id=self.fx.key)
        self.assertEqual(detail['attempts'][0]['wording'],fixtures.WORDING)
        self.assertIsNone(detail['review'])
        self.assertEqual(self.action('status')['ledger']['estimated'],0.00002)
        before = self.action('build')['version']
        self.assertEqual(self.action('status')['versions'][-1]['approved'],0)
        packet = json.loads(self.action('packet')['text'])
        review = dict(k=packet['k'],packet_hash=packet['packet_hash'],reviewer='synthetic fixture',
                      reason='test',reference='fixture',uncertainty='none',independent_codex=True,
                      source_checked=True,visual_checked=True,approved=True)
        with self.assertRaises(ValueError):
            self.action('review',text=json.dumps(dict(review,visual_checked=False)))
        self.action('review',text=json.dumps(review))
        self.assertTrue(self.action('status')['expanded'])
        after = self.action('build')['version']
        self.assertNotEqual(before,after)
        self.assertEqual(self.action('status')['versions'][2]['approved'],1)
        old = self.catalog.research
        self.action('activate',current=1,version=after,confirm=True)
        self.assertIsNot(self.catalog.research,old)
        self.assertIsNotNone(old.enrichment)
        with self.assertRaises(ValueError):
            self.action('activate',current=1,version=0,confirm=True)
        self.desk.close()
        self.open()
        self.assertEqual(self.action('status')['selection'],dict(current=after,previous=1))
        self.action('revert',current=after,version=1,confirm=True)
        self.action('activate',current=1,version=0,confirm=True)
        self.assertIsNone(self.catalog.research.enrichment)
        self.action('revert',current=0,version=1,confirm=True)
        self.assertIsNotNone(self.catalog.research.enrichment)

    def test_tampered_build_preserves_active_index(self):
        version = self.action('build')['version']
        (self.fx.path/'build-1.sqlite3').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.action('activate',version=version,current=1,confirm=True)
        self.assertEqual(self.action('status')['selection']['current'],1)

    def test_reopen_with_missing_build_restores_reviewed_search(self):
        version = self.action('build')['version']
        original = self.catalog.research
        self.action('activate',version=version,current=1,confirm=True)
        self.desk.close()
        self.catalog.research = original
        (self.fx.path/'build-1.sqlite3').unlink()
        self.open()
        self.assertEqual(self.action('status')['selection']['current'],1)
        self.assertTrue(self.action('status')['warning'])
        self.assertIs(self.catalog.research,original)
        self.assertGreater(self.action('build')['version'],version)

    @patch.object(enrich_batch.API,'send')
    def test_provider_cancel_route(self,send):
        send.return_value=b'{"status":"cancelling"}'
        self.assertEqual(enrich_batch.API('fixture').cancel('batch_1')['status'],'cancelling')
        send.assert_called_once_with('batches/batch_1/cancel', b'')
