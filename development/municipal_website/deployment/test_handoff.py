"""Exercise actual listener, controller transaction and Gateway on private sockets.

Release QA adapter for verification/p0/switches.py
-------------------------------------------------
The former lab.start/stop/wait_ready mocks alone cannot exercise this protocol.
Keep switches.transitions, its byte pins, continuous probes, signed-in browser
and reject marker intact. Start a single Listener on lab.port in lab.start and
serve Supervisor.request on lab.root/run/switch.sock through all three cases.
Use two free five-port blocks instead of the system slots. Call manage.switch
under the original temporary root and link permission replacements. In a
preview-only lab replace installed_pin with the independently checked private
pin, never manufacture scope approval. Use the normal controller for installed QA.

For the private process adapter, override Worker.launch to pass the inherited
descriptor to service.run(verification=True, candidate=..., slot=..., channel=...).
Use check_receipt(verification=True), both fixture Host values, one disposable
accounts directory and no public tunnel or OAuth credentials. On the reject
marker, raise a distinct error after the real verify_citation call and check for
that exact failure in the worker log. A failed external dependency alone does
not prove fault injection. Never manufacture a Ready response.

The answer budget is shared across hosts and workers. Each case submits six
searches. Allow a full minute between scenarios that would otherwise exceed
that budget, outside the timed probes. Never reset the quota or discard a 429.
Rehash preview overlays and disclose changes separately. Require every existing
G3 assertion and check that all workers and listeners are gone.
"""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent/'macos'))
import gateway
import handoff
import manage
from manage import installed_pin
import release_assets


class LocalWorker:
    """Only process creation and the expensive warm-up are substituted."""
    def __init__(self, dest, slot, port, check):
        self.release, self.slot = dest, slot
        self.pin = manage.filehash(dest/'release.json')
        self.check = check
        self.channel, peer = socket.socketpair()
        self.gateway = gateway.Gateway(('127.0.0.1',port), 1, {
            'reader_only':True, 'anonymous':True, 'hostname':'reader.test',
            'reader_hostname':'app.reader.test'}, {},
            {'/api/presentation':json.dumps({'episodes':[], 'id':dest.name}).encode()},
            snapshot=dest.name, dispatched=True)
        self.gateway.release_pin = self.pin
        self.gateway.ready = True
        self.proc = self
        def serve():
            with peer, self.gateway:
                handoff.receive(peer, self.gateway, lambda:True, lambda:None)
        self.thread = threading.Thread(target=serve,daemon=True)
        self.thread.start()

    def ready(self):
        self.check(self.release)
        return {'ready':True, 'manifest_sha256':self.pin, 'snapshot':self.release.name}

    def poll(self):
        return None if self.thread.is_alive() else 0

    def wait(self, timeout):
        self.thread.join(min(timeout,5))
        if self.thread.is_alive():
            raise RuntimeError('Private worker did not drain')

    def stop(self):
        self.channel.close()
        self.wait(5)


def local_supervisor(case, root, check):
    listener = handoff.Listener(('127.0.0.1',0))
    port = listener.sock.getsockname()[1]
    box = handoff.Supervisor(root, listener, lambda d,s: LocalWorker(d,s,port,check))
    case.addCleanup(box.close)
    server = case.enterContext(socket.socket(socket.AF_UNIX))
    server.bind(str(root/'run/switch.sock'))
    server.listen()
    server.settimeout(.1)
    done = threading.Event()
    def accept():
        while not done.is_set():
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            with conn:
                try:
                    box.request(conn)
                except RuntimeError as exc:
                    if str(exc) != 'Rejected by test':
                        raise
    thread = threading.Thread(target=accept,daemon=True)
    thread.start()
    case.addCleanup(thread.join, 2)
    case.addCleanup(done.set)
    case.enterContext(patch.multiple(manage,ROOT=root,allow_service_link=lambda *a:None,
        installed_pin=lambda d:manage.filehash(d/'release.json')))
    case.enterContext(patch.object(manage.grp,'getgrnam',return_value=SimpleNamespace(gr_gid=os.getgid())))
    return box,port


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp'))).resolve()
        (self.root/'run').mkdir()
        self.a, self.b = [self.root/'releases'/n for n in ('first','next')]
        for dest in (self.a,self.b):
            dest.mkdir(parents=True)
            (dest/'release.json').write_text(json.dumps({'release':dest.name}))
        (self.root/'current').symlink_to(self.a)
        self.check = lambda d:None
        self.box,self.port = local_supervisor(self,self.root,lambda dest:self.check(dest))
        self.box.activate(self.a,manage.filehash(self.a/'release.json'))

    def request(self, host='reader.test', **extra):
        conn = HTTPConnection('127.0.0.1',self.port,timeout=4)
        try:
            conn.request('GET','/api/presentation',headers={'Host':host,'X-Forwarded-Proto':'https',**extra})
            res = conn.getresponse()
            return res.status,res.getheader('X-Municipal-Edition'),res.read()
        finally:
            conn.close()

    def test_drain_without_replay_and_reject_mixed_data(self):
        before = self.box.listener.active
        started = threading.Event()
        original = before.gateway.process_request_thread
        def observe(*args):
            started.set()
            original(*args)
        before.gateway.process_request_thread = observe
        conn = self.enterContext(socket.create_connection(('127.0.0.1',self.port),timeout=5))
        conn.sendall(b'GET /api/presentation HTTP/1.0\r\nHost: reader.test\r\n')
        self.assertTrue(started.wait(2))
        manage.switch(self.b)
        self.assertIsNone(before.proc.poll())
        self.assertEqual(self.request('app.reader.test')[:2], (200,'next'))
        self.assertEqual(self.request(**{'X-Reader-Release':before.pin})[0],409)
        self.assertEqual(self.request('wrong.test')[0],421)
        conn.sendall(b'X-Forwarded-Proto: https\r\n\r\n')
        with conn.makefile('rb') as f:
            wire=f.read()
        self.assertIn(b'X-Municipal-Edition: first',wire)
        self.assertIn(b'"id": "first"',wire)
        self.box.reap()
        self.assertEqual(before.proc.poll(),0)
        manage.switch(manage.current('previous'))
        self.assertEqual(self.request()[:2],(200,'first'))
        self.assertEqual(manage.current('previous'),self.b)

    def test_rejection_keeps_same_worker_links_and_receipt(self):
        before = self.box.listener.active
        def reject(dest):
            self.assertEqual(self.request()[:2], (200,'first'))
            raise RuntimeError('Rejected by test')
        self.check = reject
        with self.assertRaisesRegex(RuntimeError,'Readiness rejected'):
            manage.switch(self.b, before_commit=lambda: self.fail("Spent a rejected transition"))
        self.assertIs(self.box.listener.active,before)
        self.assertEqual(manage.current(),self.a)
        self.assertIsNone(manage.current('previous'))
        self.assertEqual(json.loads(self.box.receipt.read_bytes())['snapshot'],'first')
        self.assertEqual(self.request()[:2],(200,'first'))

    def test_commit_guard_runs_only_after_preparation_and_can_cancel(self):
        events = []
        self.check = lambda dest: events.append(('prepared', dest))
        def guard():
            events.append(('guard', manage.current()))
            raise ValueError('Refused commit')
        with self.assertRaisesRegex(ValueError, 'Refused commit'):
            manage.switch(self.b, before_commit=guard)
        self.assertEqual(events, [('prepared', self.b), ('guard', self.a)])
        self.assertIsNone(manage.current('previous'))
        self.assertEqual(manage.current(), self.a)
        self.assertEqual(self.request()[:2], (200, 'first'))

    def test_throttle_survives_handoff(self):
        state = self.root/'rate.sqlite3'
        self.box.listener.active.gateway.throttle = state
        for _ in range(6):
            self.assertTrue(self.box.listener.active.gateway.allow_answer())
        manage.switch(self.b)
        self.box.listener.active.gateway.throttle = state
        self.assertFalse(self.box.listener.active.gateway.allow_answer())

    def test_pins_imports_assets_and_csp(self):
        pin='a'*64
        code=b"import('./shell.js?v=4')"
        policy="script-src 'self' "+release_assets.script_hash(code)+"; object-src 'none'"
        page,policy=release_assets.page(b'<head><script>'+code+b'</script></head>',policy,pin)
        self.assertIn(b'v=4&__release='+pin.encode(),page)
        self.assertIn(release_assets.script_hash(release_assets.assets(code,pin)),policy)
        self.assertNotIn('unsafe-inline',policy)
        self.assertEqual(release_assets.assets(b'"https://other.test/app.js"',pin),b'"https://other.test/app.js"')

    def test_capacity_refuses_low_memory(self):
        vm='Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 1.\nPages inactive: 1.\nPages speculative: 0.'
        with patch.object(handoff.subprocess,'check_output',side_effect=[vm,'System-wide memory free percentage: 1%']):
            with self.assertRaisesRegex(RuntimeError,'Insufficient'):
                handoff.capacity()


    def test_verified_static_bytes_and_stale_requests(self):
        instance = self.box.listener.active.gateway
        pin = instance.release_pin
        path = '/progress-timeline/shell.js'
        raw = b"import './menu-search.js?v=1'"
        instance.pinned_assets[path] = ('text/javascript', raw, release_assets.assets(raw,pin))
        def get(path, host='reader.test', method='GET'):
            client = HTTPConnection('127.0.0.1', self.port, timeout=3)
            try:
                client.request(method, path, headers={'Host':host,'X-Forwarded-Proto':'https'})
                response = client.getresponse()
                return response.status, response.read()
            finally:
                client.close()
        self.assertEqual(get(path),(200,raw))
        version = path+'?v=4&__release='+pin
        self.assertEqual(get(version),(200,release_assets.assets(raw,pin)))
        self.assertEqual(get(version,host='wrong.test')[0],421)
        self.assertEqual(get(version,method='POST')[0],404)
        self.assertEqual(get('/__resident_reader'+version)[0],404)
        manage.switch(self.b)
        self.assertEqual(get(version)[0],409)

    def test_foreign_manifest_and_unlisted_files_fail_closed(self):
        before = self.box.listener.active
        with self.assertRaisesRegex(RuntimeError,'changed while preparing'):
            self.box.activate(self.b,'0'*64)
        self.assertIs(self.box.listener.active,before)
        # Exercise the installed permit check outside the private transport mock.
        site = self.b/'site'
        site.mkdir()
        (site/'extra.py').write_bytes(b'')
        data = dict(release=self.b.name,reader_only=True,
                    files={str(manage.SUPPORT/'handoff.py'):'digest'})
        with patch.object(manage,'source_package',return_value=(self.b,data)):
            with self.assertRaisesRegex(RuntimeError,'inventory'):
                installed_pin(self.b)
        self.assertEqual(self.request()[:2],(200,'first'))

    def test_listener_refuses_external_bind(self):
        with self.assertRaisesRegex(ValueError,'Loopback'):
            handoff.Listener(('0.0.0.0',0))

    def test_idle_preconnect_uses_release_at_first_request(self):
        idle = self.enterContext(socket.create_connection(('127.0.0.1',self.port),timeout=4))
        self.assertEqual(self.request()[:2],(200,'first'))
        manage.switch(self.b)
        self.box.reap()
        idle.sendall(b'GET /api/presentation HTTP/1.0\r\nHost: reader.test\r\nX-Forwarded-Proto: https\r\n\r\n')
        with idle.makefile('rb') as f:
            self.assertIn(b'X-Municipal-Edition: next', f.read())
