"""Offline administrative boundaries. No real keys, installs or launch jobs."""
from contextlib import closing
import fcntl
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
        g1.authorize(self.pair,'c'*64)
        (self.root/'run').mkdir()
        sock = self.enterContext(socket.socket(socket.AF_UNIX))
        sock.bind(str(self.root/'run/switch.sock'))
        def inspect(action, name, pin):
            self.assertEqual(action, 'installed')
            g1.installed(name, pin)
        manifest = dict(release='next', reader_only=True, files={str(manage.SUPPORT/'handoff.py'):''})
        with (patch.object(manage,'source_package',return_value=(dest,manifest)),
              patch.object(g1,'protected_tree'),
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
        def inspect(action, pin):
            self.assertEqual(action,'permit')
            g1.permit(pin)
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

    def test_controller_does_not_revert_to_packaged_signer(self):
        root = self.root/'Katzrin'
        admin = self.root/'KatzrinQA/manage.py'
        release = root/'releases/fixture'
        put(admin,b'enrolled')
        put(release/'site'/manage.SUPPORT/'manage.py',b'legacy')
        put(release/'site'/manage.SUPPORT/'katzrinctl',b'launcher')
        original = Path.stat
        def metadata(path, **kwargs):
            if path in (admin,admin.parent) and not kwargs:
                return Mock(st_uid=0,st_mode=0o644)
            return original(path,**kwargs)
        with (patch.object(manage,'ROOT',root),patch.object(manage,'atomic') as save,
              patch.object(Path,'stat',metadata)):
            manage.publish_controller(release,0)
            self.assertEqual(save.call_args_list[0].args[1],b'enrolled')
            manage.publish_controller(release,0,legacy=True)
            self.assertEqual(save.call_args_list[2].args[1],b'legacy')

    def test_pending_pair_to_installer_without_signatures(self):
        inputs = []
        for name in ('new','old'):
            folder = self.root/name
            for key in ('timeline.json','presentation.json','corpus.sqlite3',
                        'official-sources.zip','source-text-cache.zip'):
                put(folder/'site/resident'/key,name.encode())
            files = g1.inventory(folder/'site')
            raw = g1.canonical(dict(commit='a'*40, release=name, resident_scope_approved=True,
                reader_only=True, email_accounts=True, google_accounts=True, files=files,
                snapshot=manage.snapshot_id(files)))
            inputs.append((folder,raw))
        (candidate,new),(rollback,old) = inputs
        qa_fixture(self.trust,new,old)
        for folder,raw in inputs:
            put(folder/'release.json',g1.read(self.trust/(g1.digest(raw)+'.pending.json')))
        def source(path, *, manifest):
            return path, g1.load(manifest)
        with patch.object(manage,'source_package',source):
            with self.assertRaisesRegex(ValueError,'pair'):
                migrate.prepare(rollback,candidate)
            sources, pins = migrate.prepare(candidate,rollback)
            authority = self.trust/('deployment-'+pins['candidate']+'.json')
            self.assertFalse(authority.exists())
            g1.authorize(pins,'c'*64)
            for role,expected in (('candidate',new),('rollback',old)):
                folder,data,manifest = sources[role]
                with patch.object(manage,'independent_check',lambda action,pin:g1.permit(pin)):
                    self.assertEqual(manage.approved_bytes(folder,data,manifest),expected)
                self.assertFalse(g1.load(g1.read(folder/'release.json'))['resident_scope_approved'])
                self.assertFalse((folder/'igor.sig').exists())
            put(rollback/'site/resident/corpus.sqlite3',b'bad')
            with self.assertRaisesRegex(ValueError,'inventory'):
                migrate.prepare(candidate,rollback)

    def test_reuse_current_as_rollback_preserves_both_qualifications(self):
        release_pair.publish(self.entries,self.sha)
        g1.authorize(self.pair,'c'*64)
        new = self.root/'new'
        qa_fixture(new,self.raw.replace(b'a'*40,b'1'*40),self.raw)
        entries, pair, proof = release_pair.records(new)
        release_pair.publish(entries,release_pair.fingerprint(entries))
        self.assertEqual(g1.permit(self.pin),self.pair)
        with self.assertRaises(FileNotFoundError):
            g1.permit(pair['candidate'])
        g1.authorize(pair,proof)
        self.assertEqual(g1.permit(pair['candidate']),pair)
        self.assertEqual(g1.permit(self.pin),self.pair)

    def test_inspect_recovery_cannot_authorize_or_stage(self):
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        (self.root/'run').mkdir()
        listener.bind(str(self.root/'run/switch.sock'))
        with (patch.object(sys,'argv',['migrate.py','inspect-recovery','next','rollback']),
              patch.object(migrate,'HERE',self.trust), patch.object(migrate.os,'geteuid',return_value=0),
              patch.object(migrate.grp,'getgrnam'), patch.object(g1,'trusted'),
              patch.object(migrate,'prepare',return_value=({},g1.ARCHIVE_PAIR)),
              patch.object(migrate,'configuration') as configuration,
              patch.object(migrate,'check_baseline') as baseline,
              patch.object(migrate,'snapshot') as snapshot, patch.object(g1,'authorize') as authorize,
              patch.object(migrate,'stage') as stage, patch.object(manage,'switch') as switch):
            migrate.main()
            configuration.assert_called_once_with(self.root)
            baseline.assert_called_once_with(None,g1.ARCHIVE_PAIR,True)
            for operation in (snapshot,authorize,stage,switch):
                operation.assert_not_called()
            self.assertFalse(list(self.trust.iterdir()))

    def test_map_rollback_upgrade(self):
        self.exercise_map_refresh(None)

    def test_map_rollback_refuses_failed_startup(self):
        self.exercise_map_refresh('startup')

    def test_map_rollback_restores_original_on_bad_routes(self):
        self.exercise_map_refresh('route')

    def test_map_rollback_stays_active_on_failed_promotion(self):
        self.exercise_map_refresh('candidate')

    def exercise_map_refresh(self, fault):
        # Use the real supervisor, link changes, QA pairing and inspector policy.
        sys.path.insert(0, str(HERE.parent))
        import test_handoff
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp'))).resolve()
        (root/'run').mkdir()
        old, fixed, new = [root/'releases'/name for name in ('old','fixed','new')]
        for dest in (old, fixed, new):
            put(dest/'release.json', g1.canonical(dict(g1.load(self.raw), release=dest.name)))
        (root/'current').symlink_to(old)
        old_pin = qa_fixture(self.trust, g1.read(old/'release.json'))
        new_pin = qa_fixture(self.trust, g1.read(new/'release.json'), g1.read(fixed/'release.json'))
        pair = g1.mandatory_qa(new_pin)
        g1.authorize(g1.mandatory_qa(old_pin),'c'*64)
        backup = self.trust/'backup'
        backup.mkdir(mode=0o700)
        token = self.trust/g1.MAP_REFRESH

        def startup(dest):
            if (fault == 'startup' and dest == fixed) or (fault == 'candidate' and dest == new):
                raise RuntimeError('Rejected by test')
        box, _ = test_handoff.local_supervisor(self, root, startup)
        box.activate(old, old_pin)

        def inspect(dest):
            raw = g1.read(dest/'release.json')
            return raw, g1.load(raw), 'mock-inventory'

        def installed(dest):
            pin = manage.filehash(dest/'release.json')
            g1.installed(dest.name, pin)
            return pin

        def ready(dest, stable):
            self.assertTrue(stable)
            self.assertEqual(dest, manage.current())
            self.assertEqual(dest, box.listener.active.release)
            if fault == 'route' and dest == fixed:
                raise RuntimeError('bad route')

        def stage(source, gid, origin):
            self.assertEqual(origin, migrate.ARCHIVE_ORIGIN)
            self.assertEqual(source, fixed)
            self.assertEqual(installed(fixed), pair['rollback'])
            with self.assertRaises(ValueError):
                installed(new)
            with patch.object(g1.os,'getppid',return_value=-1), self.assertRaises(ValueError):
                installed(fixed)
            return fixed

        def refresh():
            return migrate.refresh_baseline(old, old_pin, {'rollback':fixed}, pair, 1, backup)

        with (patch.multiple(g1, ROOT=root, MAP_ORIGINAL=old_pin, MAP_PAIR=pair,
                             protected_tree=Mock(), check_package=inspect, model_inventory=Mock()),
              patch.object(g1.os,'getppid',return_value=os.getpid()),
              patch.object(manage,'installed_pin',installed),
              patch.multiple(migrate,stage=stage,ready=ready)):
            with self.assertRaises(FileNotFoundError):
                refresh()
            g1.authorize(pair,'c'*64)
            with self.assertRaisesRegex(ValueError,'Wrong map'):
                g1.check_map_refresh(old_pin, dict(pair, candidate='0'*64))
            with self.assertRaisesRegex(ValueError,'Wrong map'):
                g1.check_map_refresh(pair['candidate'], pair)
            with self.assertRaises(ValueError):
                installed(fixed)
            if fault in ('startup','route'):
                with self.assertRaisesRegex(RuntimeError,'Readiness rejected|bad route'):
                    refresh()
                ready(old, True)
                with self.assertRaises(ValueError):
                    installed(fixed)
            else:
                self.assertEqual(refresh(), fixed)
                with self.assertRaisesRegex(ValueError,'Inactive'):
                    installed(old)
                if fault == 'candidate':
                    with self.assertRaisesRegex(RuntimeError,'Readiness rejected'):
                        migrate.promote(fixed, new)
                else:
                    migrate.promote(fixed, new)
                    migrate.promote(new, fixed)
                ready(fixed, True)
            self.assertFalse(token.exists())
            spent = self.trust/g1.MAP_SPENT
            if fault == 'startup':
                self.assertFalse(spent.exists())
                token.write_bytes((backup/g1.MAP_REFRESH).read_bytes())
                token.chmod(0o600)
                with self.assertRaisesRegex(ValueError,'interrupted'):
                    refresh()
                with self.assertRaisesRegex(ValueError,'Inactive'):
                    g1.map_refresh_step(old_pin, pair['rollback'])
            else:
                self.assertEqual(g1.load(spent.read_bytes())['pair'], pair)
                with self.assertRaisesRegex(ValueError,'already consumed'):
                    refresh()
                with self.assertRaisesRegex(ValueError,'Inactive'):
                    g1.map_refresh_step(pair['rollback'], old_pin)

    def test_archive_transition_and_rollback(self):
        self.exercise_archive_transition(None)

    def test_archive_transition_rejection_retains_original(self):
        self.exercise_archive_transition('startup')

    def test_archive_preparation_failure_keeps_switch_available(self):
        self.exercise_archive_transition('staging')

    def test_archive_recovery_requires_exact_stop_and_links(self):
        self.exercise_archive_transition('evidence')

    def test_archive_transition_route_failure_restores_original(self):
        self.exercise_archive_transition('route')

    def exercise_archive_transition(self, fault):
        # Real QA records, stable listener, controller and release links. Only
        # private worker startup, administrator ownership and public hosts are local.
        sys.path.insert(0, str(HERE.parent))
        import test_handoff
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp'))).resolve()
        (root/'run').mkdir()
        old, bridge, new = [root/'releases'/name for name in ('original','bridge','new')]
        def package(dest):
            raw = g1.canonical(dict(g1.load(self.raw),release=dest.name))
            put(dest/'release.json', raw)
            return raw
        original, rollback, candidate = map(package, (old,bridge,new))
        abandoned = root/'releases/abandoned'
        stopped_pin = qa_fixture(self.trust, g1.canonical(dict(g1.load(self.raw),
                                 release='never-installed')), package(abandoned))
        stopped_pair = g1.mandatory_qa(stopped_pin)
        g1.authorize(stopped_pair,'c'*64)
        progress = self.trust/migrate.STOP_PROGRESS
        put(progress,b'stopped')
        prior = self.trust/migrate.STOP_BACKUP
        prior.mkdir(mode=0o700)
        put(prior/'links.json', g1.canonical(dict(current=str(old),previous='None')))
        put(prior/'online.sqlite3', b'prior')
        put(prior/'online.sha256', (g1.digest(b'prior')+'\n').encode())
        backup = self.trust/'fresh'
        backup.mkdir(mode=0o700)
        preparing, spent = (self.trust/key for key in (g1.ARCHIVE_PREPARING,g1.ARCHIVE_RECOVERY))
        first = qa_fixture(self.trust, original)
        failed_record = self.trust/g1.ARCHIVE_STEP
        initial = g1.canonical(dict(pid=123,original=first,pair=stopped_pair))
        put(failed_record,initial)
        for file in [failed_record, *prior.iterdir()]:
            file.chmod(0o600)
        final = qa_fixture(self.trust, candidate, rollback)
        pair = g1.mandatory_qa(final)
        g1.authorize(g1.mandatory_qa(first),'c'*64)
        (root/'current').symlink_to(old)
        def start(dest):
            if dest == bridge and manage.current() == old:
                self.assertFalse(spent.exists())
                self.assertTrue(preparing.exists())
            if fault == 'startup' and dest == bridge:
                raise RuntimeError('Rejected by test')
        box, _ = test_handoff.local_supervisor(self, root, start)
        box.activate(old, first)
        def installed(dest):
            pin = manage.filehash(dest/'release.json')
            g1.installed(dest.name, pin)
            return pin
        def stage(source, gid, origin):
            self.assertEqual(origin, migrate.ARCHIVE_ORIGIN)
            self.assertEqual(source, bridge)
            self.assertEqual(installed(bridge), pair['rollback'])
            with self.assertRaises(ValueError):
                installed(new)
            with patch.object(g1.os,'getppid',return_value=-1), self.assertRaises(ValueError):
                installed(bridge)
            if fault == 'staging':
                raise RuntimeError('Staging failed')
            return bridge
        def ready(dest, stable):
            self.assertTrue(stable)
            self.assertEqual(dest, manage.current())
            self.assertEqual(box.listener.active.release, dest)
            if dest == bridge:
                self.assertTrue(spent.exists())
                self.assertFalse(preparing.exists())
            if fault == 'route' and dest == bridge:
                raise RuntimeError('bad route')
        def inspect(dest):
            raw = g1.read(dest/'release.json')
            return raw,g1.load(raw),'mock-inventory'
        with (patch.multiple(g1, ROOT=root, ARCHIVE_ORIGINAL=first, ARCHIVE_PAIR=pair, STOPPED_PAIR=stopped_pair,
                            protected_tree=Mock(), check_package=inspect, model_inventory=Mock()),
              patch.object(g1.os,'getppid',return_value=os.getpid()),
              patch.object(manage,'installed_pin',installed),
              patch.multiple(migrate,stage=stage,ready=ready,STOP_DIGEST=g1.digest(b'stopped'))):
            with self.assertRaisesRegex(ValueError,'Wrong live'):
                migrate.check_baseline(old, pair, False)
            with self.assertRaisesRegex(ValueError,'Wrong archive'):
                migrate.check_baseline(old, dict(pair, candidate='d'*64), True)
            def activate():
                return migrate.activate_archive_baseline(old, {'rollback':bridge}, pair, 1, backup)
            with self.assertRaises(FileNotFoundError):
                activate()
            g1.authorize(pair,'c'*64)
            with self.assertRaises(ValueError):
                installed(bridge)
            if fault == 'evidence':
                def blocked():
                    with self.assertRaises((ValueError, OSError)):
                        activate()
                    self.assertFalse(spent.exists())
                    self.assertEqual(manage.current(),old)
                with failed_record.open('rb') as lock:
                    fcntl.flock(lock,fcntl.LOCK_EX)
                    blocked()
                for file in (failed_record, prior/'online.sha256', prior/'online.sqlite3',
                             prior/'links.json', progress, abandoned/'release.json'):
                    raw=file.read_bytes()
                    file.write_bytes(b'{}' if file.name!='links.json' else
                                     g1.canonical(dict(current=str(old),previous=str(new))))
                    blocked()
                    file.write_bytes(raw)
                failed_record.unlink()
                blocked()
                put(failed_record, initial)
                failed_record.chmod(0o600)
                (root/'previous').symlink_to(bridge)
                blocked()
                (root/'previous').unlink()
                (root/'releases/never-installed').mkdir()
                blocked()
                (root/'releases/never-installed').rmdir()
                put(preparing,b'interrupted')
                blocked()
                self.assertEqual(preparing.read_bytes(),b'interrupted')
                return
            if fault in ('staging','startup'):
                with self.assertRaisesRegex(RuntimeError,'Readiness rejected|Staging failed'):
                    activate()
                ready(old, True)
                self.assertFalse(preparing.exists())
                self.assertFalse(spent.exists())
                self.assertTrue((backup/g1.ARCHIVE_PREPARING).is_file())
                with self.assertRaises(ValueError):
                    installed(bridge)
                migrate.check_baseline(old, pair, True)
                if fault == 'staging':
                    return
                # A separately authorized invocation with a fresh backup.
                fault = None
                backup = self.trust/'fresh-again'
                backup.mkdir(mode=0o700)
            if fault == 'route':
                with self.assertRaisesRegex(RuntimeError, 'bad route'):
                    activate()
                ready(old, True)
                with self.assertRaisesRegex(ValueError,'already consumed'):
                    migrate.check_baseline(old, pair, True)
            else:
                self.assertEqual(activate(),bridge)
                self.assertEqual(manage.current('previous'),old)
                migrate.promote(bridge,new)
                manage.switch(manage.current('previous'))
                ready(bridge, True)
            self.assertFalse(g1.archive_step(first,pair['rollback']))
            with self.assertRaisesRegex(ValueError,'Inactive'):
                g1.archive_step(pair['rollback'],first)
            self.assertEqual(failed_record.read_bytes(), initial)
            self.assertEqual(g1.load(spent.read_bytes())['stopped'],g1.digest(initial))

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
