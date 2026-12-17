"""Local-only watcher contracts. No network, accounts, models or release data."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'dev'))
import sources
import watch


class ReloadTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.local = SimpleNamespace(weekly=self.root/'weekly', gateway=SimpleNamespace(CITY='city'),
            state=self.root/'state', verification=self.root/'verification', workspace=self.root/'desk')
        self.scanner = sources.Scanner(self.local,self.root)

    def put(self,path,content='x = 1'):
        file = self.root/path
        file.parent.mkdir(exist_ok=True,parents=True)
        file.write_text(content)
        return file

    def test_quiet_batch_failed_retry_and_saves_during_loading(self):
        changes = watch.Changes()
        self.assertTrue(changes.observe('startup',0))
        self.assertFalse(changes.observe('changed while loading',8))
        self.assertFalse(changes.observe('second save',9))
        self.assertFalse(changes.observe('broken',10))
        self.assertFalse(changes.observe('broken',12.99))
        self.assertTrue(changes.observe('broken',13))
        self.assertFalse(changes.observe('broken',80))
        self.assertFalse(changes.observe('fixed',81))
        self.assertTrue(changes.observe('fixed',84))
        self.assertFalse(changes.observe('fixed',85))

    def test_uncommitted_atomic_replacement_addition_and_removal(self):
        first = self.scanner.scan()
        path = self.put(sources.WEB/'new.py')
        second = self.scanner.scan()
        stat = path.stat()
        new = self.put(sources.WEB/'.temp','x = 2')
        os.utime(new,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        new.replace(path)
        third = self.scanner.scan()
        self.assertNotEqual(first, second)
        self.assertNotEqual(sources.fingerprint(second[0]),sources.fingerprint(third[0]))
        path.unlink()
        self.assertEqual(first,self.scanner.scan())

    def test_runtime_inputs_and_exclusions(self):
        wanted = [sources.WEB/'factual_answers.py', sources.WEB/'evidence_selection.py',
                  sources.WEB/'data/questions.json',sources.MAC/'resident_server.py',
                  sources.READER/'site/progress-timeline/index.html',sources.WEB/'site/layout.css',
                  sources.READER/'site/progress-timeline/added.js',Path('municipal_data/explorer/server.py')]
        for path in wanted:
            self.put(path)
        for name in ('site/generated/test.js','site/.hold.js','verification/demo.py','test_demo.py',
                     'reports/summary.json','data/db.sqlite3','log.log','queue.sqlite3-wal',
                     'site/__pycache__/ignored.js','site/next.tmp.js','weekly/package.py'):
            self.put(sources.WEB/name)
        self.assertEqual(set(self.scanner.scan()[0]),set(wanted))

    def test_config_and_approved_pointers_only(self):
        self.put('weekly/config.json',json.dumps(dict(package=str(self.root/'approved'))))
        self.put('approved/release.json','A')
        first = self.scanner.scan()
        self.put('candidate/release.json','B')
        self.put('weekly/state/city/queue.json')
        self.assertEqual(first,self.scanner.scan())
        self.put('weekly/state/city/current.json')
        second = self.scanner.scan()
        self.assertNotEqual(first[1],second[1])
        self.put('approved/release.json','B')
        self.assertNotEqual(second[1],self.scanner.scan()[1])
        self.put('weekly/config.json','{')
        self.assertIn(self.local.weekly/'config.json',self.scanner.scan()[1])

    def test_changed_or_broken_source_cannot_be_activated(self):
        path = self.put('bad.py','if !!')
        with patch.object(sources,'ROOT',self.root):
            with self.assertRaises(SyntaxError):
                sources.checked_bytes(Path('bad.py'),sha256(path.read_bytes()).hexdigest())
            with self.assertRaises(ValueError):
                sources.checked_bytes(Path('bad.py'),'earlier version')

    def test_failed_asset_probe_rolls_back(self):
        worker = watch.Worker(self.root)
        name = Path('layout.css')
        (worker.root/name).write_bytes(b'old')
        (worker.root/'version').write_text('1')
        worker.endpoints[1] = SimpleNamespace(channel=None)
        with patch.object(watch,'checked_bytes',return_value=b'new'), \
                patch.object(watch,'probe',side_effect=RuntimeError('unready')), self.assertRaises(RuntimeError):
            worker.assets([name],{name:'new'},1,SimpleNamespace(lock=Lock()),'2')
        self.assertEqual((worker.root/name).read_bytes(),b'old')
        self.assertEqual((worker.root/'version').read_text(),'1')
        worker.endpoints.clear()
        worker.close()


if __name__=='__main__':
    main()
