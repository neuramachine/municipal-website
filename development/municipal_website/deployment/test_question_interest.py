"""Reader popularity uses current published IDs and isolated aggregate state only."""
from contextlib import closing
from datetime import date, timedelta
from http.client import HTTPConnection
from threading import Thread
from time import time
from html import escape
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent/'macos'))
import accounts
import gateway
import membership
import site_activity as activity


CITY = gateway.CITY
NAME = 'service-question:pool'
TITLE = 'When does the pool open?'


def menu(*others, city=CITY, title=TITLE):
    q = dict(id='pool', kind='service-question', audience='resident', city=city,
             title=title, aliases=['Opening hours for the pool?'])
    return {'/progress-timeline/reviewed.json':
            json.dumps(dict(menu_questions=[q, *(dict(q,**item) for item in others)])).encode()}


class InterestTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        self.site = self.enterContext(gateway.Gateway(('127.0.0.1',0),1,
            {'anonymous':True}, {}, menu(), local_reader=True))
        self.origin = next(iter(self.site.reader_origins))
        self.site.accounts = accounts.Accounts(home/'accounts',SimpleNamespace())
        self.activity = self.site.accounts.activity
        self.catalog = self.site.questions
        self.key = self.catalog.by_id[NAME]

    def guest(self):
        with closing(self.site.accounts.db()) as db, db:
            token, ticket, _ = membership.key_for(db, '', False, int(time()))
        return ({'Cookie':'municipal_local_sid_trial='+token},
                {'Cookie':'municipal_local_sid_meter='+ticket})

    def vote(self, headers, **kwargs):
        self.activity.question(self.site,self.origin,headers,self.key,**kwargs)

    def test_exact_only_and_current_edition(self):
        catalog = activity.QuestionCatalog(CITY,menu(
            dict(id='other',title='Other question?'),
            dict(id='foreign',city='another',title='Foreign?'),
            dict(id='pending',detail={'awaiting_source_review':True}, title='Pending?')))
        self.assertEqual(catalog.exact[activity.wording(' When  does the pool open ')],self.key)
        self.assertIsNone(catalog.exact['Opening hours for the pool'])
        self.assertEqual(self.catalog.exact['Opening hours for the pool'],self.key)
        for q in ['pool','Foreign?','Pending?','When does the pool open in 2033?']:
            self.assertNotIn(activity.wording(q),catalog.exact)
        for item in ['service-question:foreign','service-question:pending','unknown','my private text']:
            with self.assertRaises(ValueError):
                activity.browser_event(dict(event='question',item=item),self.site)
        self.assertEqual(activity.browser_event(dict(event='question',item=NAME),self.site),
                         ('question',self.key))

    def test_dedupe_alias_click_and_submission_and_do_not_store_query(self):
        click, ask = self.guest()
        self.vote({})
        self.vote({'Cookie':'municipal_local_sid_trial=not-valid'})
        self.vote(click)
        self.vote(ask)
        self.vote(ask,gap=True)
        self.vote(ask,gap=True)
        report = self.activity.summary(7,'reader',None,self.site,None)
        for event in activity.QUESTIONS:
            self.assertEqual(report[event],[dict(title=TITLE,count=1)])
        self.assertEqual(report['totals'],{})
        self.assertEqual(self.activity.summary(7,'classic',None,self.site,None)['question'],[])
        raw=self.activity.path.read_bytes()
        for value in [TITLE,'Opening hours for the pool',*(h['Cookie'].split('=')[1] for h in (click,ask))]:
            self.assertNotIn(value.encode(),raw)
        with closing(self.site.accounts.db()) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM usage').fetchone()[0],0)

    def test_threshold_recency_gap_and_ttl(self):
        start=date(2026,11,1)
        levels=lambda: self.activity.question_levels(self.catalog)
        with patch('site_activity.today',return_value=start) as clock:
            for _ in range(4):
                self.vote(self.guest()[1],gap=True)
            for _ in range(2):
                self.vote(self.guest()[1])
            self.assertEqual(levels(),{})
            self.vote(self.guest()[1])
            self.assertEqual(levels(),{NAME:2})
            for changed in [menu(title='New title'), menu(city='other')]:
                self.assertEqual(self.activity.question_levels(activity.QuestionCatalog(CITY,changed)),{})
            clock.return_value=start+timedelta(days=7)
            self.assertEqual(levels(),{NAME:1})
            clock.return_value=start+timedelta(days=30)
            self.assertEqual(levels(),{})

    def test_reviewed_wordings_share_one_key_and_fail_open_on_missing_analytics(self):
        payload = dict(city=CITY,version='v1',rows=[dict(id='bus',questions=['Bus?','Which bus?'])])
        html = ('<meta name="reviewed-questions" content="'+escape(json.dumps(payload))+'"></head>').encode()
        self.assertEqual(self.site.question_menu(html,None),html)
        self.assertIn(b'reader-question-interest',self.site.question_menu(html,self.activity))
        lookup=self.site.questions.exact
        self.assertEqual(lookup['Bus'],lookup['Which bus'])
        with patch.object(self.activity,'question_levels',side_effect=activity.sqlite3.OperationalError):
            self.assertEqual(self.site.question_menu(html,self.activity),html)

    def test_only_explicit_completed_asks_count_and_citation_order_stays_intact(self):
        self.site.ready = True
        worker = Thread(target=self.site.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.site.shutdown)
        doc = 'doc-'+'a'*20
        self.site.citations[doc] = 'approved'
        source = '/context-api/corpus-source/'+doc
        answer = dict(status='answered', results=[dict(source=source+'#page=1'),dict(source=source+'#page=2')],
                      statements=[dict(reference=2, text='Example', quote='Example')])
        def send(path, query, guest):
            with closing(HTTPConnection('127.0.0.1', self.site.server_port, timeout=5)) as http:
                http.request('POST','/context-api/'+path,json.dumps(dict(query=query)),
                             {**guest,'Content-Type':'application/json','Origin':self.origin})
                with closing(http.sock.dup()) as sock:
                    response = http.getresponse()
                    data = json.loads(response.read())
                    self.assertEqual(sock.recv(1),b'')
                    return data

        with patch('gateway.HTTPConnection') as upstream:
            response = upstream.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(answer).encode()
            send('search-suggestions',TITLE,self.guest()[1])
            send('ask',TITLE+' 123 private',self.guest()[1])
            send('ask',TITLE,{'Cookie':''})
            self.assertFalse(self.activity.summary(1,'reader',None,self.site,None)['question'])
            for text in [TITLE, ' Opening  hours for the pool ', TITLE]:
                data = send('ask',text,self.guest()[1])
                self.assertEqual(data['statements'],answer['statements'])
                self.assertEqual([r['source'] for r in data['results']],[source+'#page=1',source+'#page=2'])
            self.assertEqual(self.activity.question_levels(self.catalog),{NAME:2})
            self.assertNotIn(b'123 private',self.activity.path.read_bytes())
