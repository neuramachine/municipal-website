"""Two disposable hostnames, a real local socket, and release changes in a temporary root."""
from contextlib import closing
from datetime import timedelta
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent/'macos'))
import accounts
import gateway
import manage
import production_activity as public
import site_activity


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.site = self.enterContext(gateway.Gateway(('127.0.0.1',0),1,
            dict(hostname='city.example',reader_hostname='new.city.example',anonymous=True),
            {'doc':'approved'},{}))
        self.site.ready = True
        self.site.public_activity = public.PublicActivity(self.root)

    def listen(self):
        thread = Thread(target=self.site.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.site.shutdown)

    def request(self, path, data=None, host='city.example', origin=None):
        headers = {}
        if host:
            headers.update({'Host':host,'X-Forwarded-Proto':'https'})
        if data is not None:
            headers.update({'Content-Type':'application/json','Origin':origin or 'https://'+host})
        with closing(HTTPConnection('127.0.0.1',self.site.server_port,timeout=5)) as conn:
            conn.request('POST' if data is not None else 'GET',path,
                         json.dumps(data) if data is not None else None,headers)
            result = conn.getresponse()
            return result.status,result.read()

    @patch('gateway.HTTPConnection')
    def test_public_collection_without_signin(self, client):
        self.listen()
        response = client.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'<html><head></head><body></body></html>'
        response.getheader.return_value = "default-src 'self'"
        response.headers.get_content_type.return_value = 'text/html'
        status,html = self.request('/municipalities/ask')
        self.assertEqual(status,200)
        self.assertEqual(html.count(b'/_account/activity.js'),1)
        self.assertNotIn(b'account.js',html)
        self.assertEqual(self.request('/_account/activity.js')[0],200)
        path = '/_account/activity'
        self.assertEqual(self.request(path,dict(event='visit'),origin='https://other.example')[0],403)
        for bad in (dict(event='answered'),dict(event='visit',query='secret'),dict(event='source',item='unlisted')):
            self.assertEqual(self.request(path,bad)[0],400)
        self.assertEqual(self.request(path,dict(event='visit'))[0],204)
        self.assertEqual(self.request(path,dict(event='source',item='doc'),'new.city.example')[0],204)
        response.read.return_value = b'{"status":"insufficient_evidence","results":[]}'
        self.assertEqual(self.request('/context-api/ask',dict(query='private question'))[0],200)
        self.assertEqual(self.request('/_account/analytics/')[0],404)
        self.assertEqual(self.request('/_account/analytics/summary',dict(days=7,site='all'))[0],404)
        self.assertEqual(self.request('/_account/activity.js',host=None)[0],404)
        # Turning accounts on neither enables a public admin nor duplicates a counter.
        self.site.accounts = accounts.Accounts(self.root/'state/accounts')
        self.assertEqual(self.request(path,dict(event='visit'))[0],204)
        self.assertEqual(self.request('/_account/analytics/summary',dict(days=7,site='all'))[0],404)
        dbpath = self.site.public_activity.path
        with closing(sqlite3.connect(dbpath)) as db:
            self.assertEqual(sorted(db.execute('SELECT site,event,n FROM counts')),
                [('classic','insufficient_evidence',1),('classic','visit',2),('reader','source',1)])
        self.assertNotIn(b'private question',dbpath.read_bytes())

    def test_release_switch_rollback_and_recovery(self):
        a,b,c = [self.root/'releases'/name for name in ('one','two','three')]
        for folder in (a,b,c):
            folder.mkdir(parents=True)
        (self.root/'current').symlink_to(a)
        (self.root/'run').mkdir()
        def start():
            self.site.public_activity = public.PublicActivity(self.root)
        self.enterContext(patch.multiple(manage,ROOT=self.root,start=start,stop=lambda **kw:None,
            allow_service_link=lambda *args:None,wait_ready=lambda dest:None))
        self.enterContext(patch.object(manage.grp,'getgrnam',return_value=SimpleNamespace(gr_gid=os.getgid())))
        self.site.public_activity.count('classic','visit')
        self.site.public_activity.edition = {('record','old'):('Former decision',['Education']),
                                             ('source','old-doc'):('Former minutes',[])}
        self.site.public_activity.count('classic','record','old')
        self.site.public_activity.count('classic','source','old-doc')
        manage.switch(b)
        self.site.public_activity.count('reader','visit')
        manage.switch(c)
        self.site.public_activity.count('reader','visit')
        manage.switch(manage.current('previous'))
        self.assertEqual(manage.current(),b)
        activity = self.site.public_activity
        self.assertEqual(activity.path,self.root/'state/accounts/activity.sqlite3')
        self.assertFalse(list((self.root/'releases').rglob('*.sqlite3')))
        with patch('site_activity.today',return_value=site_activity.today()+timedelta(days=1)):
            activity.maintain()
            activity.maintain()
        backups = activity.path.parent/'activity-backups'
        self.assertEqual(len(list(backups.glob('startup-*.sqlite3'))),3)
        snapshot, = backups.glob('daily-*.sqlite3')
        with self.assertRaises(FileExistsError):
            public.copy_database(snapshot,activity.path)
        activity.path.rename(self.root/'preserved.sqlite3')
        with self.assertRaises(RuntimeError):
            public.PublicActivity(self.root)
        subprocess.run([sys.executable,'-B',public.__file__,'--restore',str(snapshot)],
                       check=True,capture_output=True,timeout=10)
        with closing(sqlite3.connect(activity.path)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchall(),[('ok',)])
            self.assertEqual(dict(db.execute("SELECT site,n FROM counts WHERE event='visit'")),{'classic':1,'reader':2})
        summary = activity.summary('24m','all',None,self.site,None)
        self.assertEqual(summary['records'][0]['title'],'Former decision')
        self.assertEqual(summary['sources'][0]['title'],'Former minutes')
        self.assertEqual(summary['topics'][0]['title'],'Education')

    @unittest.skipUnless(sys.platform=='darwin','Uses macOS peer credentials')
    def test_private_summary(self):
        address = self.root/'counts.sock'
        with closing(sqlite3.connect(self.root/'corpus.sqlite3')) as db,db:
            db.execute('CREATE TABLE documents(id,metadata_json)')
            db.execute('INSERT INTO documents VALUES(?,?)',('doc','{"catalog_title":"Official minutes"}'))
        self.site.public_activity.count('reader','source','doc')
        with public.serve(self.site,self.root,address):
            with patch.object(public.pwd,'getpwnam',return_value=SimpleNamespace(pw_uid=os.getuid()+1)):
                with self.assertRaises(OSError):
                    public.public_summary(7,'all',address)
            with patch.object(public.pwd,'getpwnam',return_value=SimpleNamespace(pw_uid=os.getuid())):
                with patch.object(public,'mac_admin',return_value=False):
                    with self.assertRaises(OSError):
                        public.public_summary(7,'all',address)
                with patch.object(public,'mac_admin',return_value=True):
                    result = public.public_summary('24m','reader',address)
                    self.assertEqual(result['totals'],{'source':1})
                    self.assertEqual(result['sources'][0]['title'],'Official minutes')
                    self.assertIsNone(result['accounts'])
        self.assertFalse(address.exists())
