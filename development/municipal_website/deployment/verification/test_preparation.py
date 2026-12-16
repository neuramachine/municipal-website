"""Offline administrative boundaries. No real keys, installs or launch jobs."""
from contextlib import closing
import os
from pathlib import Path
import plistlib
import socket
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/'macos')]
import accounts
import g1
import manage
import migrate
import release_pair
from test_g1 import qa_fixture, put


class Preparation(unittest.TestCase):
    def setUp(self):
        root = self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.trust = root/'trust'
        self.trust.mkdir(mode=0o700)
        self.enterContext(patch.multiple(g1, ROOT=root, TRUST=self.trust, TRUST_UID=os.getuid()))
        self.enterContext(patch.multiple(manage, ROOT=root, PLIST=root/'job.plist'))
        self.raw = g1.canonical(dict(commit='a'*40, resident_scope_approved=True, reader_only=True,
                                     snapshot='b'*64, files={'app.js':'c'*64}))
        self.pin = qa_fixture(root/'handoff', self.raw)
        self.entries, self.pair, _ = release_pair.records(root/'handoff')
        self.sha = release_pair.fingerprint(self.entries)

    def test_provision_idempotent_and_no_overwrite(self):
        with self.assertRaises(ValueError):
            release_pair.publish(self.entries, '0'*64)
        self.assertFalse(list(self.trust.iterdir()))
        for _ in range(2):
            release_pair.publish(self.entries, self.sha)
            for pin in self.pair.values():
                self.assertEqual(g1.mandatory_qa(pin), self.pair)
        collision = next(self.trust.iterdir())
        collision.write_bytes(b'previous')
        with self.assertRaises(ValueError):
            release_pair.publish(self.entries, self.sha)
        self.assertEqual(collision.read_bytes(), b'previous')

    def test_unrelated_or_incomplete_handoff(self):
        with self.assertRaisesRegex(ValueError,'Different qualification'):
            put(self.root/'qualification.json', b'{}')
            release_pair.verify(self.root, {}, 'c'*64)
        (self.root/'handoff'/(self.pin+'.checks.json')).unlink()
        with self.assertRaises(ValueError):
            release_pair.records(self.root/'handoff')

    def test_other_running_release_stops_switch(self):
        release_pair.publish(self.entries, self.sha)
        active = self.root/'releases/other'
        put(active/'release.json', b'not the tested rollback')
        (self.root/'current').symlink_to(active)
        dest = self.root/'releases/next'
        put(dest/'release.json', self.raw)
        put(dest/'site'/manage.SUPPORT/'handoff.py', b'fixture')
        put(dest/'igor.sig', b'fixture')
        put(self.trust/'igor.pem', b'fixture')
        (self.root/'run').mkdir()
        sock = self.enterContext(socket.socket(socket.AF_UNIX))
        sock.bind(str(self.root/'run/switch.sock'))
        def inspect(action, name, pin):
            self.assertEqual(action, 'installed')
            g1.installed(name, pin)
        manifest = dict(release='next', reader_only=True, files={str(manage.SUPPORT/'handoff.py'):''})
        with (patch.object(manage,'source_package',return_value=(dest,manifest)),
              patch.object(g1,'protected_tree'), patch.object(g1,'verify'),
              patch.object(manage,'independent_check',inspect),
              patch.object(manage,'request_switch') as switch):
            with self.assertRaisesRegex(ValueError,'outside the qualified'):
                manage.switch(dest)
            switch.assert_not_called()
            (self.trust/(self.pair['rollback']+'.checks.json')).unlink()
            with self.assertRaises(FileNotFoundError):
                manage.switch(dest)
            switch.assert_not_called()

    def test_installer_cannot_copy_on_missing_qa(self):
        source = self.root/'source'
        put(source/'release.json', self.raw)
        put(source/'igor.sig', b'invalid')
        def inspect(action, pin, signature):
            self.assertEqual(action,'permit')
            g1.permit(pin,signature)
        with (patch.object(manage,'independent_check',inspect),
              patch.object(manage,'verify_candidate') as preflight,
              patch.object(manage,'switch') as switch,
              patch.object(manage.grp,'getgrnam',return_value=Mock(gr_gid=os.getgid())),
              self.assertRaises(FileNotFoundError) as blocked):
            manage.update_release(source,g1.load(self.raw),Mock())
        self.assertEqual(Path(blocked.exception.filename), self.trust/(self.pin+'.pending.json'))
        preflight.assert_not_called()
        switch.assert_not_called()

    def test_stable_receipt_both_hosts_and_google_gate(self):
        dest = self.root/'releases/baseline'
        put(dest/'release.json', self.raw)
        (self.root/'current').symlink_to(dest)
        uid = os.getuid()
        receipt = dict(ready=True, service_uid=uid, release=dest.name, email_accounts=True,
                       google_accounts=True, reader_only=True, verification_only=False,
                       backend='Metal', models=g1.MODELS, snapshot='b'*64, commit='a'*40,
                       manifest_sha256=self.pin)
        path = self.root/'run/ready.json'
        put(path, g1.canonical(receipt))
        sock = self.enterContext(socket.socket(socket.AF_UNIX))
        sock.bind(str(self.root/'run/switch.sock'))
        with (patch.object(manage,'listener',return_value=True),
              patch.object(migrate.pwd,'getpwnam',return_value=Mock(pw_uid=uid)),
              patch.object(g1,'observe') as observe):
            migrate.ready(dest, True)
            self.assertEqual([c.args[0] for c in observe.call_args_list], list(g1.HOSTS))
            for changed in (dict(google_accounts=False),dict(manifest_sha256='0'*64)):
                put(path,g1.canonical(dict(receipt,**changed)))
                with self.assertRaises(ValueError):
                    migrate.ready(dest, True)
            self.assertEqual(observe.call_count,2)

    def test_protected_settings(self):
        root = self.root
        primary, secondary = g1.HOSTS
        put(root/'config/gateway.json', g1.canonical(dict(anonymous=True,hostname=primary)))
        put(root/'config/cloudflared.json',g1.canonical(dict(ingress=[
            dict(hostname=primary,service='http://127.0.0.1:29070'),dict(service='http_status:404')])))
        put(manage.PLIST,plistlib.dumps(dict(Label=manage.LABEL, UserName=manage.ACCOUNT,
            GroupName=manage.ACCOUNT,ProgramArguments=[str(root/'current/venv/bin/python'),'-B','-u',
            str(root/'current/site'/manage.SUPPORT/'service.py'),str(root)])))
        google = root/'config/google.json'
        web = dict(client_id='fixture.apps.googleusercontent.com',client_secret='fixture',
                   redirect_uris=['https://'+h+'/_account/google/callback' for h in g1.HOSTS])
        put(google, g1.canonical(dict(web=web)))
        google.chmod(0o640)
        migrate.configuration(root)
        web['redirect_uris'].pop()
        put(google, g1.canonical(dict(web=web)))
        with self.assertRaisesRegex(ValueError, 'Google configuration'):
            migrate.configuration(root)

    def test_wrong_role_prevents_staging(self):
        release_pair.publish(self.entries, self.sha)
        with (patch.object(manage,'source_package',side_effect=lambda path:(path,{})),
              patch.object(manage,'approved_bytes',return_value=(self.raw,b'')),
              patch.object(manage,'install_release') as install,
              self.assertRaisesRegex(ValueError,'Wrong signed pair')):
            migrate.stage('fixture','other',0)
        install.assert_not_called()

    def test_switch_and_failure_recovery(self):
        account = accounts.Accounts(self.root/'state/accounts',email_only=True)
        db = self.enterContext(closing(account.db()))
        db.execute("INSERT INTO users(identity) VALUES ('fixture')")
        db.commit()
        old, baseline, candidate = [self.root/'releases'/n for n in ('old','baseline','new')]
        for folder in (old, baseline, candidate):
            folder.mkdir(parents=True)
        for fault in ('backup','startup','reject','route',None):
            with self.subTest(fault=fault):
                for name in ('current','previous'):
                    (self.root/name).unlink(missing_ok=True)
                (self.root/'current').symlink_to(old)
                backup = self.root/str(fault)
                backup.mkdir(mode=0o700)
                if fault == 'backup':
                    put(backup/'drained.sqlite3', b'existing')
                def switch(dest):
                    if fault == 'reject':
                        raise RuntimeError('rejected')
                    manage.set_link('previous', manage.current())
                    manage.set_link('current',dest)
                def observe(release, stable):
                    if fault == 'route' and release == candidate:
                        raise RuntimeError('route')
                    self.assertEqual(release, manage.current())
                stop = Mock()
                wait = Mock(side_effect=RuntimeError('startup') if fault=='startup' else None)
                with (patch.multiple(manage, allow_service_link=Mock(), publish_controller=Mock(),
                       stop=stop, start=Mock(), wait_ready=wait, switch=switch),
                      patch.object(manage.grp,'getgrnam',return_value=Mock(gr_gid=os.getgid())),
                      patch.object(migrate.pwd,'getpwnam',return_value=Mock(pw_uid=os.getuid())),
                      patch.object(migrate,'ready',observe)):
                    if fault:
                        with self.assertRaises((RuntimeError, FileExistsError)):
                            migrate.transition(old,baseline,candidate,0,backup)
                    else:
                        migrate.transition(old,baseline,candidate,0,backup)
                self.assertEqual(stop.call_count, 2 if fault=='startup' else 1)
                expected = old if fault in ('startup','backup') else baseline if fault else candidate
                self.assertEqual(manage.current(), expected)
                self.assertEqual(db.execute('SELECT identity FROM users').fetchone()[0], 'fixture')
                if fault != 'backup':
                    restored = backup/'restore.sqlite3'
                    migrate.account_copy.checked_copy(backup/'drained.sqlite3', restored)
                    with closing(sqlite3.connect(restored)) as copy:
                        self.assertEqual(list(db.iterdump()), list(copy.iterdump()))


if __name__ == '__main__':
    unittest.main()
