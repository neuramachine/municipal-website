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
import g1
import identity
import manage


def put(path, raw):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(raw)


def openssl(*args):
    subprocess.run([g1.OPENSSL,*args], check=True, capture_output=True, timeout=15)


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
        type(self).pin = g1.digest(self.manifest.read_bytes())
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
        pin = g1.digest(raw)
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
