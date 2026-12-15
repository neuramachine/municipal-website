"""No publisher requests, shared workers, account operations or installed changes."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'weekly'))
from prepare import remaining, save, read
from weekly import Desk, ZONE
from compare import delta
from official_web import digest, encoded, WebIndex
import manage


class Scheduling(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        save(self.work/'config.json',{})
        self.desk = Desk(self.work)
        self.when = (datetime.now(ZONE)+timedelta(days=7)).replace(second=0,microsecond=0)
        self.action = dict(action='schedule',at=self.when.strftime('%Y-%m-%dT%H:%M'),limit=8)

    def test_single_use_persists_and_fires_once(self):
        self.desk.command(self.action)
        reopened = Desk(self.work)
        with patch.object(reopened,'launch') as launch:
            reopened.tick(self.when-timedelta(seconds=1))
            launch.assert_not_called()
            reopened.tick(self.when)
            reopened.tick(self.when+timedelta(seconds=1))
            launch.assert_called_once_with('prepare',8)
            self.assertEqual(read(reopened.timer),{})

    def test_cancel_missed_and_cap(self):
        self.desk.command(self.action)
        self.desk.command(dict(action='cancel'))
        with patch.object(self.desk,'launch') as launch:
            self.desk.tick(self.when)
            self.desk.command(self.action)
            self.desk.tick(self.when+timedelta(hours=2))
            launch.assert_not_called()
        for limit in (0,31,True):
            with self.assertRaises(ValueError):
                self.desk.command(dict(self.action,limit=limit))

    def test_same_week_is_locked_even_after_restart(self):
        self.desk.command(self.action)
        save(self.work/self.when.strftime('%G-W%V')/'plan.json',dict(urls=[]))
        with self.assertRaises(ValueError):
            self.desk.command(self.action)
        with patch.object(self.desk,'launch') as launch:
            self.desk.tick(self.when)
            launch.assert_not_called()

    def test_resume_only_receives_unfinished_work(self):
        plan=dict(start=1,urls=['a','b','c'])
        batches=[dict(items=[dict(url='c',status='new')]),
                 dict(items=[dict(url='a',status='new'),dict(url='b',status='deferred')])]
        self.assertEqual(remaining(plan,batches),['b','c'])
        batches.append(dict(items=[dict(url='c',status='unchanged'),dict(url='b',status='restricted')]))
        self.assertEqual(remaining(plan,batches),[])

    def test_logical_diff_ignores_order(self):
        self.assertEqual(delta(dict(a=1,b=2,c=3),dict(b=2,a=0,d=3)),
                         dict(added=['d'],changed=['a'],removed=['c']))


class PackagedEvidence(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = Path(temp.name).resolve()
        self.root = self.site/'resident'
        text = b'Public source data'
        sha = digest(text)
        self.doc = 'doc-'+sha[:20]
        self.copy = self.root/'web-copies'/(sha+'.txt')
        save(self.copy,text)
        self.index = self.root/'official-web.json'
        self.page = dict(city='example',title='Announcement',doc=self.doc,sha=sha,blocks=[text.decode()],
                         terms=['source'],original_sha='e'*64,receipt='a'*64)
        self.data = dict(format=1,signature=digest(encoded({})),city='example',pages=[self.page],hidden=[])
        self.manifest = dict(files={'resident/research.sqlite3':'b'*64,'resident/reviewed-search.sqlite3':'c'*64,
                             str(self.copy.relative_to(self.site)):sha},citations={})
        self.write()

    def write(self):
        save(self.index,self.data)
        self.key = digest(self.index.read_bytes())
        self.manifest['files']['resident/official-web.json'] = self.key

    def test_packaged_reader_uses_fixed_files(self):
        catalog = SimpleNamespace(rows={},city_name='Example')
        research = SimpleNamespace(settings={'signature':{}},city='example',catalog=catalog)
        web = WebIndex(self.root,research,{},package=self.key)
        save(self.root/'current.json',dict(active='other'))
        web.reload()
        self.assertEqual(web.source(self.doc),(self.copy,'text/plain',self.page['sha']))
        save(self.copy,b'other')
        with self.assertRaises(ValueError):
            web.source(self.doc)

    def test_unregistered_edited_and_missing_copies_fail(self):
        self.assertEqual(manage.web_sources(self.site,self.manifest),{self.doc:self.page['sha']})
        with self.assertRaises(ValueError):
            manage.web_sources(self.site,dict(files={}))
        self.copy.write_bytes(b'altered')
        with self.assertRaises(ValueError):
            manage.web_sources(self.site,self.manifest)
        self.copy.unlink()
        with self.assertRaises(FileNotFoundError):
            manage.web_sources(self.site,self.manifest)

    def test_unbound_block_duplicate_and_collision_fail(self):
        self.manifest['citations'][self.doc]=self.page['sha']
        with self.assertRaises(ValueError):
            manage.web_sources(self.site,self.manifest)
        self.manifest['citations'].clear()
        self.data['pages'].append(self.page)
        self.write()
        with self.assertRaises(ValueError):
            manage.web_sources(self.site,self.manifest)
        self.data['pages'].pop()
        self.page['blocks']=['not in the source']
        self.write()
        with self.assertRaises(ValueError):
            manage.web_sources(self.site,self.manifest)

    def test_preview_cannot_be_installed_even_with_approval_flag(self):
        save(self.site/'release.json',dict(release='preview',commit='a'*40,
             preview_only=True,resident_scope_approved=True))
        with self.assertRaisesRegex(RuntimeError,'cannot be installed'):
            manage.source_package(self.site)

    def test_rollback_isolated_pointer(self):
        # Same atomic switch as the installer, without root account operations.
        current = self.site/'releases/first'
        next_release = self.site/'releases/second'
        current.mkdir(parents=True)
        next_release.mkdir()
        with patch.object(manage,'ROOT',self.site), patch.object(manage,'allow_service_link'), \
             patch.object(manage.grp,'getgrnam',return_value=SimpleNamespace(gr_gid=1)):
            manage.set_link('current',current)
            manage.set_link('previous',manage.current())
            manage.set_link('current',next_release)
            self.assertEqual(manage.current(),next_release)
            manage.set_link('current',manage.current('previous'))
            self.assertEqual(manage.current(),current)


if __name__=='__main__':
    main()
