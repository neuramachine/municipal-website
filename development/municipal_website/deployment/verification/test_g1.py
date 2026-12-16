"""Offline G1 integration with disposable keys and a private two-name TLS origin."""
from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import http.client
import io
import json
import os
from pathlib import Path
import pwd
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
P0 = HERE.parents[2]/'municipal_reader/verification/p0'
sys.path[:0] = [str(HERE), str(HERE.parent/'macos'), str(P0)]
import account_copy
import accounts
import g1
import identity
import manage


def put(path, raw):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(raw)


def openssl(*args):
    subprocess.run([g1.OPENSSL,*args], check=True, capture_output=True, timeout=15)


def qa_fixture(directory, raw):
    partner = g1.canonical(dict(json.loads(raw), release='rollback-fixture',snapshot='d'*64))
    pair = dict(candidate=g1.digest(raw),rollback=g1.digest(partner))
    for data in (raw,partner):
        pin = g1.digest(data)
        pending = data.replace(
            b'"resident_scope_approved":true', b'"resident_scope_approved":false').replace(
            b'"resident_scope_approved": true', b'"resident_scope_approved": false')
        record = dict(application='GO', production_authorized=False, commit=json.loads(raw)['commit'],
                      manifest_sha256=g1.digest(pending), historical_evidence_sha256={'result':'a'*64})
        checks = dict(decision='GO', errors=[], status=dict.fromkeys(g1.REQUIRED_QA, 'PASS'),
                      policy=g1.QA_POLICY, pair=pair, qualification_sha256='c'*64,
                      acceptance_sha256=g1.digest(g1.canonical(record)), manifest_sha256=g1.digest(pending))
        put(directory/(pin+'.pending.json'), pending)
        put(directory/(pin+'.acceptance.json'), g1.canonical(record))
        put(directory/(pin+'.checks.json'), g1.canonical(checks))
    return pair['candidate']


class MandatoryTests(unittest.TestCase):
    """No signing, installation, personal keys or network."""
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(g1, TRUST=self.folder, TRUST_UID=os.getuid()))
        self.raw = g1.canonical(dict(commit='a'*40, resident_scope_approved=True, reader_only=True,
                                     snapshot='b'*64, files={'app.js':'c'*64}))
        self.pin = qa_fixture(self.folder, self.raw)
        self.pending, self.record, self.checks = [
            self.folder/(self.pin+'.'+name+'.json') for name in ('pending','acceptance','checks')]

    def test_complete_still_requires_signature(self):
        g1.mandatory_qa(self.pin)
        with self.assertRaises(FileNotFoundError):
            g1.permit(self.pin, b'')
        put(self.folder/'igor.pem', b'invalid fixture')
        with self.assertRaisesRegex(ValueError,'Signature'):
            g1.permit(self.pin,b'invalid')

    def test_missing_or_untrusted(self):
        for path in (self.record, self.pending, self.checks):
            raw = path.read_bytes()
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                g1.permit(self.pin, b'')
            put(path,raw)
            path.chmod(0o666)
            with self.assertRaisesRegex(ValueError,'Untrusted'):
                g1.mandatory_qa(self.pin)
            path.chmod(0o600)

    def test_incomplete_or_failed(self):
        original = json.loads(self.checks.read_bytes())
        for name in g1.REQUIRED_QA:
            for status in (None,'FAIL','BLOCKED','REVIEW','SKIP',True):
                checks = dict(original, status=dict(original['status']))
                if status is None:
                    del checks['status'][name]
                else:
                    checks['status'][name] = status
                put(self.checks,g1.canonical(checks))
                with self.subTest(name=name,status=status), self.assertRaisesRegex(ValueError,'incomplete'):
                    g1.permit(self.pin,b'')
        for update in (dict(errors=['unresolved']), dict(tests={'ignored':'FAIL'}), dict(decision='NO-GO'), dict(manifest_sha256='f'*64),
                       dict(acceptance_sha256='0'*64), dict(status=dict(original['status'],extra='FAIL'))):
            put(self.checks,g1.canonical(dict(original,**update)))
            with self.assertRaises(ValueError):
                g1.mandatory_qa(self.pin)

    def test_missing_or_unrelated_rollback(self):
        peer = json.loads(self.checks.read_bytes())['pair']['rollback']
        path = self.folder/(peer+'.checks.json')
        original = json.loads(path.read_bytes())
        for update in (dict(policy='legacy'),dict(qualification_sha256='0'*64),
                       dict(status=dict(original['status'],rollback='FAIL')),
                       dict(pair=dict(original['pair'],candidate='0'*64))):
            put(path,g1.canonical(dict(original,**update)))
            with self.assertRaises(ValueError):
                g1.mandatory_qa(self.pin)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            g1.mandatory_qa(self.pin)

    def test_wrong_application(self):
        record = json.loads(self.record.read_bytes())
        for update in (dict(application='NO-GO'), dict(production_authorized=True),
                       dict(commit='1'*40), dict(manifest_sha256='2'*64), dict(historical_evidence_sha256={})):
            with self.assertRaises(ValueError):
                g1.acceptance(self.pending.read_bytes(),g1.canonical(dict(record,**update)))
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            g1.acceptance(self.pending.read_bytes(),b'{"application":"GO",'+self.record.read_bytes()[1:])

    def test_only_approval_metadata(self):
        self.assertEqual(g1.projected_manifest(self.pending.read_bytes()), self.raw)
        with self.assertRaises(ValueError):
            g1.projected_manifest(self.raw)
        for changed in (self.raw+b' ', self.raw.replace(b'c'*64,b'd'*64),
                        self.raw.replace(b'b'*64,b'e'*64), self.raw.replace(b'a'*40,b'1'*40)):
            foreign = g1.digest(changed)
            for path in (self.pending,self.record,self.checks):
                put(self.folder/path.name.replace(self.pin,foreign),path.read_bytes())
            with self.assertRaisesRegex(ValueError,'beyond approval'):
                g1.mandatory_qa(foreign)

    def test_blocks_before_key_or_installer(self):
        self.checks.unlink()
        with (patch.object(g1,'check_package',return_value=(self.raw,dict(
                 json.loads(self.raw),release='fixture'),'x')), patch.object(g1.pwd,'getpwuid') as user,
              redirect_stdout(io.StringIO()),self.assertRaises(FileNotFoundError)):
            g1.review(self.folder,approve=True)
        user.assert_not_called()
        put(self.folder/'release.json',self.raw)
        put(self.folder/'igor.sig',b'invalid')
        def inspector(action, pin, signature):
            self.assertEqual(action,'permit')
            g1.permit(pin,signature)
        with patch.object(manage,'independent_check',inspector),self.assertRaises(FileNotFoundError):
            manage.approved_bytes(self.folder,json.loads(self.raw))


class AccountCopyTests(unittest.TestCase):
    def test_consistent_copy_with_wal_and_no_overwrite(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        account = accounts.Accounts(directory/'state', email_only=True)
        db = account.db()
        self.addCleanup(db.close)
        self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        with db:
            db.execute("INSERT INTO users(identity) VALUES ('fixture')")
            db.execute("INSERT INTO memberships VALUES (1,'paid')")
            db.execute("INSERT INTO usage(subject,feature,expires) VALUES ('user:1','ai_search',1)")
            db.execute('CREATE TABLE saved(id TEXT)')
            db.execute("INSERT INTO saved VALUES ('fixture')")
        self.assertTrue(Path(str(account.path)+'-wal').stat().st_size)
        output = directory/'backup'
        self.assertEqual(account_copy.checked_copy(account.path,output),g1.digest(output.read_bytes()))
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        copy = sqlite3.connect(output)
        self.addCleanup(copy.close)
        self.assertEqual(list(db.iterdump()),list(copy.iterdump()))
        with self.assertRaises(FileExistsError):
            account_copy.checked_copy(account.path,output)
        put(directory/'restore-wal',b'old')
        with self.assertRaises(FileExistsError):
            account_copy.checked_copy(output,directory/'restore')
        put(directory/'bad',b'corrupt')
        with self.assertRaises(sqlite3.DatabaseError):
            account_copy.checked_copy(directory/'bad',directory/'new')
        self.assertFalse((directory/'new').exists())


class ProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.trust = Path(cls.temp.name).resolve()
        for stem in ('igor','inspector'):
            key = cls.trust/(stem+'.key')
            openssl('genrsa','-out',key,'2048')
            key.chmod(0o600)
            openssl('rsa','-in',key,'-pubout','-out',cls.trust/(stem+'.pem'))
        cls.hosts = ('qa.example.test','app.qa.example.test')
        config = cls.trust/'test.cnf'
        config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\n[dn]\n[ext]\n'
                          'subjectAltName=DNS:qa.example.test,DNS:app.qa.example.test\n')
        cert = cls.trust/'test.crt'
        openssl('req','-new','-x509','-newkey','rsa:2048','-nodes','-days','1','-config',config,
                '-subj','/CN=qa.example.test','-keyout',cls.trust/'tls.key','-out',cert)
        class Origin(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_GET(self):
                host = self.headers['Host']
                cls.visits.append((host,self.path))
                self.send_response(200)
                self.send_header('X-Municipal-Edition', cls.editions[host])
                self.send_header('X-Reader-Release', cls.pin)
                self.end_headers()
                self.wfile.write(cls.resources[self.path])
        cls.server = ThreadingHTTPServer(('127.0.0.1',0),Origin)
        cls.addClassCleanup(cls.server.server_close)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert,cls.trust/'tls.key')
        cls.server.socket = context.wrap_socket(cls.server.socket,server_side=True)
        thread = threading.Thread(target=cls.server.serve_forever)
        thread.start()
        cls.addClassCleanup(thread.join,5)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = root
        folder = self.folder = root/'releases/test-only'
        self.site = folder/'site'
        content = {'resident/'+k:k.encode() for k in ('timeline.json','presentation.json','corpus.sqlite3',
                                                      'official-sources.zip','source-text-cache.zip')}
        for name,raw in content.items():
            put(self.site/name,raw)
        self.files = {k:g1.digest(v) for k,v in content.items()}
        self.snapshot = manage.snapshot_id(self.files)
        store = root/'models'
        self.blob = store/'blobs'/('sha256-'+g1.digest(b'test'))
        put(self.blob,b'test')
        marker = g1.canonical(dict(config={'size':4,'digest':'sha256:'+g1.digest(b'test')},layers=[]))
        put(store/'manifests/registry.ollama.ai/library/test/model',marker)
        self.models = {'test:model':g1.digest(marker)}
        self.user = pwd.getpwuid(os.getuid())
        self.enterContext(patch.multiple(g1, ROOT=root, TRUST=self.trust, TRUST_UID=os.getuid(),
                         HOSTS=self.hosts, SERVICE=self.user.pw_name, OWNER='fixture-owner', MODELS=self.models))
        data = dict(release=folder.name,commit='1'*40,snapshot=self.snapshot,files=self.files,
                    resident_scope_approved=True,reader_only=True)
        self.manifest = folder/'release.json'
        self.manifest.write_bytes(g1.canonical(data))
        type(self).pin = qa_fixture(self.trust, self.manifest.read_bytes())
        self.signature = folder/'igor.sig'
        self.signature.write_bytes(g1.sign(self.trust/'igor.key',g1.statement(self.pin)))
        (root/'current').symlink_to(folder)
        self.ready = root/'run/ready.json'
        self.receipt = dict(ready=True,release=folder.name,reader_only=True,verification_only=False,
                            service_uid=os.getuid(),backend='Metal',release_checks={'awaiting_source_review':0},
                            snapshot=self.snapshot,models=self.models,commit=data['commit'],manifest_sha256=self.pin)
        put(self.ready,g1.canonical(self.receipt))
        type(self).editions = dict.fromkeys(self.hosts,self.snapshot)
        type(self).resources = {'/progress-timeline/':b'reader-welcome',
            '/api/presentation':content['resident/presentation.json'],
            '/progress-timeline/reviewed.json':content['resident/timeline.json']}
        type(self).visits = []
        client = http.client.HTTPSConnection
        def connect(host, timeout):
            self.assertIn(host,self.hosts)
            ctx = ssl.create_default_context(cafile=str(self.trust/'test.crt'))
            conn = client(host, timeout=timeout, context=ctx)
            conn._create_connection = lambda *a,**kw:socket.create_connection(self.server.server_address, 5)
            return conn
        self.enterContext(patch.object(g1,'HTTPSConnection',connect))

    def test_unmodified_p0_consumer_and_two_tls_hosts(self):
        expected = {k:self.receipt[k] for k in ('commit','manifest_sha256','snapshot','models')}
        expected.update(inventory_sha256=identity.inventory_hash(self.files),hosts=self.editions)
        envelope = g1.attest(self.pin)
        self.assertEqual(set(self.visits), {(h,r) for h in self.hosts for r in self.resources})
        key = self.trust/'inspector.pem'
        self.assertEqual(len(identity.verify_attestation(envelope,key,expected)),64)
        with self.assertRaises(ValueError):
            identity.verify_attestation(envelope,self.trust/'igor.pem',expected)
        with self.assertRaises(ValueError):
            identity.verify_attestation(envelope,key,expected,now=time.time()+902)

    def test_owner_signature_required_before_install(self):
        data = json.loads(self.manifest.read_bytes())
        def inspector(action, pin, signature):
            self.assertEqual(action,'permit')
            g1.permit(pin,signature)
        with patch.object(manage,'independent_check',inspector):
            raw, _ = manage.approved_bytes(self.folder,data)
            self.assertEqual(g1.digest(raw),self.pin)
            self.signature.write_bytes(g1.sign(self.trust/'inspector.key',g1.statement(self.pin)))
            with self.assertRaisesRegex(ValueError,'Signature'):
                manage.install_release(self.folder,data,os.getgid())
            self.signature.unlink()
            with self.assertRaises(FileNotFoundError):
                manage.install_release(self.folder,data,os.getgid())

    def test_install_preserves_exact_manifest_and_proof(self):
        data = json.loads(self.manifest.read_bytes())
        requirements = manage.SUPPORT.parents[1]/'requirements.txt'
        put(self.site/requirements,b'example==1.0.0\n')
        data['files'][str(requirements)] = g1.digest((self.site/requirements).read_bytes())
        raw = json.dumps(data,indent=4).encode()
        pin = qa_fixture(self.trust,raw)
        self.manifest.write_bytes(raw)
        self.signature.write_bytes(g1.sign(self.trust/'igor.key',g1.statement(pin)))
        target = self.root/'install'
        (target/'releases').mkdir(parents=True)
        def inspector(action, requested, signature):
            self.assertEqual(action,'permit')
            g1.permit(requested, signature)
        with (patch.object(manage,'ROOT',target),patch.object(manage,'independent_check',inspector),
              patch.object(manage,'run') as run,patch.object(manage,'mkdir'),patch.object(os,'chown')):
            dest = manage.install_release(self.folder,data,os.getgid())
            self.assertEqual(run.call_count,3)  # venv/pip are outside this test
        self.assertEqual((dest/'release.json').read_bytes(),raw)
        self.assertEqual((dest/'igor.sig').read_bytes(),self.signature.read_bytes())
        self.assertEqual(g1.check_package(dest)[0],raw)

    def test_no_switch_if_separate_inspector_rejects(self):
        data = json.loads(self.manifest.read_bytes())
        support = manage.SUPPORT/'handoff.py'
        put(self.site/support,b'test')
        data['files'][str(support)] = g1.digest(b'test')
        with (patch.object(manage,'ROOT',self.root),
              patch.object(manage,'source_package',return_value=(self.folder,data)),
              patch.object(manage,'current',return_value=self.root/'releases/old'),
              patch.object(Path,'is_socket',return_value=True),
              patch.object(manage,'independent_check',side_effect=RuntimeError('G1 rejected')) as verify,
              patch.object(manage,'request_switch') as send):
            with self.assertRaisesRegex(RuntimeError,'G1 rejected'):
                manage.switch(self.folder)
            verify.assert_called_once_with('installed',self.folder.name,self.pin)
            send.assert_not_called()

    def test_unlisted_model_and_unsafe_trust(self):
        put(self.root/'models/blobs/unlisted',b'extra')
        with self.assertRaisesRegex(ValueError,'model blobs'):
            g1.attest(self.pin)
        with patch.object(g1,'TRUST_UID',-1),self.assertRaisesRegex(ValueError,'Untrusted'):
            g1.attest(self.pin)

    def test_review_never_signs_on_noninteractive_input(self):
        self.signature.unlink()
        with (patch.object(g1,'OWNER',self.user.pw_name),patch.object(sys.stdin,'isatty',return_value=False),
              redirect_stdout(io.StringIO()),self.assertRaisesRegex(ValueError,'Terminal')):
            g1.review(self.folder,approve=True)
        self.assertFalse(self.signature.exists())

    def test_changed_manifest_whitespace_invalidates_signature(self):
        self.manifest.write_bytes(self.manifest.read_bytes()+b'\n')
        with self.assertRaises(ValueError):
            g1.attest(self.pin)
        with self.assertRaises(ValueError):
            g1.attest(g1.digest(self.manifest.read_bytes()))

    def test_review_does_not_approve_and_preview_blocked(self):
        data = json.loads(self.manifest.read_bytes())
        data['resident_scope_approved'] = False
        self.signature.unlink()
        self.manifest.write_bytes(g1.canonical(data))
        with redirect_stdout(io.StringIO()):
            g1.review(self.folder)
        self.assertFalse(self.signature.exists())
        self.assertEqual(json.loads(self.manifest.read_bytes()),data)
        for extra in ({'preview_only':True},{'development_overlay':{}}):
            self.manifest.write_bytes(g1.canonical(dict(data,**extra)))
            with self.assertRaises(ValueError):
                g1.review(self.folder)

    def test_unexpected_file_and_symlink(self):
        extra = self.site/'extra'
        extra.write_bytes(b'unlisted')
        with self.assertRaises(ValueError):
            g1.attest(self.pin)
        extra.unlink()
        extra.symlink_to(self.blob)
        with self.assertRaises(ValueError):
            g1.attest(self.pin)

    def test_database_source_and_same_size_model_corruption(self):
        for path in (self.site/'resident/corpus.sqlite3',self.site/'resident/official-sources.zip',self.blob):
            with self.subTest(file=path.name):
                old = path.read_bytes()
                path.write_bytes(b'X'*len(old))
                with self.assertRaises(ValueError):
                    g1.attest(self.pin)
                path.write_bytes(old)

    def test_forged_or_stale_service_receipt(self):
        for update in ({'verification_only':True},{'commit':'2'*40},{'ready':False},
                       {'release_checks':{'awaiting_source_review':1}},{'models':{}}):
            put(self.ready,g1.canonical(dict(self.receipt,**update)))
            with self.assertRaises(ValueError):
                g1.attest(self.pin)
        put(self.ready,g1.canonical(self.receipt))
        for delta in (-920,100):
            t = time.time()+delta
            os.utime(self.ready,(t,t))
            with self.assertRaises(ValueError):
                g1.attest(self.pin)

    def test_writable_approval_rejected(self):
        self.signature.chmod(0o660)
        with self.assertRaisesRegex(ValueError,'Untrusted installed'):
            g1.attest(self.pin)

    def test_bad_second_route_or_corrupt_data(self):
        self.editions[self.hosts[1]] = 'wrong'
        with self.assertRaisesRegex(ValueError,'Wrong serving identity'):
            g1.attest(self.pin)
        self.editions[self.hosts[1]] = self.snapshot
        self.resources['/api/presentation'] = b'wrong'
        with self.assertRaisesRegex(ValueError,'Wrong served data'):
            g1.attest(self.pin)

    def test_switch_mid_observation(self):
        def rotate(*args):
            (self.root/'current').unlink()
            (self.root/'current').symlink_to(self.site)
            return self.snapshot
        with patch.object(g1,'observe',rotate), self.assertRaisesRegex(ValueError,'changed'):
            g1.attest(self.pin)


if __name__ == '__main__':
    unittest.main()
