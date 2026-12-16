"""Stable loopback listener. A worker receives accepted sockets, never the listener.

A connected socket is handed off exactly once. HTTP parsing, admission, quotas and
TLS-origin checks remain exclusively in the release's Gateway. No POST retries.
"""
from contextlib import ExitStack
from hashlib import sha256
from http.client import HTTPConnection
import json
import logging
import os
import re
import selectors
import socket
import subprocess
import threading
import time

import manage

LOCAL = '127.0.0.1'
CAPACITY = 24 * 1024**3
SLOTS = (29067, 29087)


def capacity():
    """Budget a whole extra model pair, KV caches, index and browser processes."""
    vm = subprocess.check_output(['/usr/bin/vm_stat'], text=True, timeout=8)
    size = int(re.search(r'page size of (\d+)', vm)[1])
    pages = dict(re.findall(r'^Pages (free|inactive|speculative):\s+(\d+)', vm, re.M))
    available = size * sum(int(pages[k]) for k in ('free', 'inactive', 'speculative'))
    pressure = subprocess.check_output(['/usr/bin/memory_pressure', '-Q'], text=True, timeout=8)
    if available < CAPACITY or int(re.search(r'(\d+)%', pressure)[1]) < 20:
        raise RuntimeError('Insufficient memory for a second Metal runtime')
    return available


def dispatch(channel, conn):
    # One byte accompanies each descriptor on the private Unix stream.
    # Keep a reference in the supervisor until the receiver owns its copy.
    # Never queue a run of unacknowledged descriptors or re-send a request.
    if socket.send_fds(channel, [b'R'], [conn.fileno()]) != 1 or channel.recv(1) != b'A':
        raise OSError('Failed socket handoff')


def receive(channel, gateway, healthy, maintain):
    # EOF means no more assignments. Finish HTTP handlers (including account
    # reservations and streaming PDFs) before releasing the origin and models.
    gateway.daemon_threads = False
    channel.settimeout(1)
    while healthy():
        maintain()
        try:
            data, fds, _, _ = socket.recv_fds(channel, 1, 1)
        except TimeoutError:
            continue
        if not data:
            gateway.server_close()
            return
        if data != b'R' or len(fds) != 1:
            raise RuntimeError('Invalid private handoff')
        client = socket.socket(fileno=fds[0])
        client.set_inheritable(False)
        channel.sendall(b'A')
        gateway.process_request(client, (LOCAL, 0))
    raise RuntimeError('A deployment worker exited')


class Listener:
    def __init__(self, address):
        if address[0] != LOCAL:
            raise ValueError('Loopback only')
        self.sock = socket.create_server(address, backlog=64)
        self.sock.setblocking(False)
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        self.active = None
        self.thread = threading.Thread(target=self.accept, daemon=True)
        self.thread.start()

    def accept(self):
        # Chromium and tunnel clients can speculatively open idle connections.
        # They must not consume worker slots or stick to a retiring edition.
        with selectors.DefaultSelector() as poll:
            poll.register(self.sock, selectors.EVENT_READ)
            try:
                while not self.stopping.is_set():
                    for key, _ in poll.select(.25):
                        if key.fileobj is self.sock:
                            try:
                                conn, _ = self.sock.accept()
                            except BlockingIOError:
                                continue
                            if len(poll.get_map()) > 128:
                                conn.close()
                                continue
                            poll.register(conn, selectors.EVENT_READ, time.monotonic()+60)
                        else:
                            poll.unregister(key.fileobj)
                            with key.fileobj as conn:
                                self.route(conn)
                    now = time.monotonic()
                    for key in list(poll.get_map().values()):
                        if key.data and key.data < now:
                            poll.unregister(key.fileobj)
                            key.fileobj.close()
            finally:
                for key in list(poll.get_map().values()):
                    key.fileobj.close()

    def route(self, conn):
        try:
            conn.settimeout(1)
            if not conn.recv(1, socket.MSG_PEEK):
                return
            with self.lock:
                if self.active:
                    dispatch(self.active.channel, conn)
                    return
            conn.sendall(b'HTTP/1.0 503 Starting\r\nRetry-After: 10\r\nCache-Control: no-store\r\n\r\nStarting\n')
        except OSError:
            logging.error('Could not hand off a connection')

    def close(self):
        self.stopping.set()
        self.thread.join(6)


def probe(channel, host, edition, pin):
    for path in ('/progress-timeline/', '/_account/session'):
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(12)
            dispatch(channel, server)
            server.close()
            http = HTTPConnection(LOCAL)
            http.sock = client
            http.request('GET', path, headers={'Host':host, 'X-Forwarded-Proto':'https'})
            with http.getresponse() as response:
                raw = response.read()
                if (response.status != 200 or response.getheader('X-Municipal-Edition') != edition
                        or response.getheader('X-Reader-Release') != pin
                        or (b'reader-welcome' not in raw if path.startswith('/progress') else
                            'email' not in json.loads(raw))):
                    raise RuntimeError('Readiness rejected')


class Worker:
    def __init__(self, root, release, slot, hosts):
        self.slot = slot
        self.release = release
        self.pin = manage.filehash(release/'release.json')
        self.hosts = hosts
        self.channel, child = socket.socketpair()
        self.channel.settimeout(5)
        self.receipt = root/'run'/f'worker-{slot}.json'
        self.receipt.unlink(missing_ok=True)
        with child:
            self.proc = self.launch(root, release, slot, child)

    def launch(self, root, release, slot, child):
        return subprocess.Popen([
                str(release/'venv/bin/python'), '-B', '-u', str(release/'site'/manage.SUPPORT/'service.py'),
                str(root), '--worker', str(slot), str(child.fileno())],
                pass_fds=(child.fileno(),), cwd=root)

    def ready(self):
        return self.check_receipt(verification=False)

    def check_receipt(self, *, verification):
        deadline = time.monotonic()+780
        while not self.receipt.is_file():
            if self.proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError('Worker exited or failed to reach readiness')
            time.sleep(.2)
        result = json.loads(self.receipt.read_bytes())
        data = json.loads((self.release/'release.json').read_bytes())
        if (not result['ready'] or result['verification_only'] is not verification or result['pid'] != self.proc.pid
                or result['manifest_sha256'] != self.pin or result['service_uid'] != os.geteuid()
                or not result['reader_only'] or not result['email_accounts']
                or result['google_accounts'] != bool(data.get('google_accounts') and not verification)
                or result['backend'] != 'Metal' or result['release_checks']['awaiting_source_review']
                or any(data[k] != result[k] for k in ('commit','snapshot','interfaces'))):
            raise RuntimeError('Invalid serving receipt')
        for host in self.hosts:
            probe(self.channel, host, result['snapshot'], self.pin)
        return result

    def stop(self):
        self.channel.close()
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(35)


class Supervisor:
    def __init__(self, root, listener, factory):
        self.root = root
        self.listener = listener
        self.factory = factory
        self.draining = None
        self.receipt = root/'run/ready.json'

    def reap(self):
        if self.draining:
            # Never kill slow requests to make room for a third runtime.
            self.draining.proc.wait(210)
            self.draining = None

    def close(self):
        self.listener.close()
        for worker in (self.listener.active, self.draining):
            if worker:
                worker.stop()
        self.receipt.unlink(missing_ok=True)

    def activate(self, dest, pin, control=None):
        old = self.listener.active
        self.reap()
        slot = SLOTS[1] if old and old.slot == SLOTS[0] else SLOTS[0]
        worker = self.factory(dest, slot)
        try:
            if worker.pin != pin:
                raise RuntimeError('Release changed while preparing')
            result = worker.ready()
            if worker.proc.poll() is not None:
                raise RuntimeError('Worker stopped before handoff')
            pending = self.receipt.with_suffix('.next')
            pending.write_text(json.dumps(result, ensure_ascii=False)+'\n')
            if control:
                control.sendall(b'prepared\n')
                # current is a root-owned, durable commit decision. A controller
                # disconnect before the rename cancels the prepared worker.
                control.settimeout(20)
                try:
                    control.recv(1)
                except OSError:
                    pass
            if (self.root/'current').resolve(strict=True) != dest or worker.proc.poll() is not None:
                raise RuntimeError('Release switch cancelled')
            with self.listener.lock:
                if result.get('public_analytics'):
                    from production_activity import SOCKET
                    (self.root/'run'/f'analytics-{slot}.sock').replace(SOCKET)
                pending.replace(self.receipt)
                self.listener.active = worker
        except BaseException:
            worker.stop()
            raise
        if old:
            self.draining = old
            old.channel.close()
        if control:
            control.sendall(b'active\n')

    def request(self, control):
        control.settimeout(10)
        line = control.makefile('rb').readline(180)
        match = re.fullmatch(rb'([a-z0-9][a-z0-9-]{0,39}) ([a-f0-9]{64})\n', line)
        if not match:
            raise ValueError('Invalid switch request')
        dest = self.root/'releases'/match[1].decode()
        if dest.resolve(strict=True) != dest or dest == self.listener.active.release:
            raise ValueError('Invalid destination')
        self.activate(dest, match[2].decode(), control)


def run(root, port):
    from production_activity import peer_uid
    from service import start_worker
    if os.geteuid() == 0 or os.geteuid() != (root/'home').stat().st_uid:
        raise RuntimeError('Dedicated account required')
    current = (root/'current').resolve(strict=True)
    settings = json.loads((root/'config/gateway.json').read_bytes())
    tunnel = root/'config/cloudflared.json'
    hosts = [f'{LOCAL}:{port}']
    reader = current/'reader-hostname'
    if settings.get('hostname'):
        settings, combined = manage.reader_routing(settings, json.loads(tunnel.read_bytes()), reader.read_text().strip())
        hosts = [settings['hostname'], settings['reader_hostname']]
    elif tunnel.exists():
        raise RuntimeError('Unexpected tunnel configuration')

    def factory(dest, slot):
        if dest.parent != root/'releases' or dest.resolve(strict=True) != dest:
            raise RuntimeError('Invalid installed release')
        if settings.get('hostname') and (dest/'reader-hostname').read_text().strip() != hosts[1]:
            raise RuntimeError('Route changes require separate maintenance')
        if supervisor.listener.active:
            active = supervisor.listener.active.release
            before, after = (json.loads((p/'release.json').read_bytes()) for p in (active,dest))
            for key in ('google_accounts','email_accounts','reader_only'):
                if bool(before.get(key)) != bool(after.get(key)):
                    raise RuntimeError('Account or interface changes require separate maintenance')
            capacity()
        return Worker(root, dest, slot, hosts)

    with ExitStack() as stack:
        supervisor = Supervisor(root, Listener((LOCAL, port)), factory)
        stack.callback(supervisor.close)
        supervisor.receipt.unlink(missing_ok=True)
        connector = None
        if settings.get('hostname'):
            config = root/'run/cloudflared-active.json'
            config.write_text(json.dumps(combined))
            env = dict(PATH='/usr/bin:/bin:/usr/sbin:/sbin', HOME=str(root/'home'), TMPDIR=str(root/'run'))
            connector = start_worker(stack, [str(root/'bin/cloudflared'),'tunnel','--no-autoupdate',
                                      '--config',str(config),'run'], 'cloudflared', root, env, root, False)
        supervisor.activate(current, manage.filehash(current/'release.json'))
        address = root/'run/switch.sock'
        address.unlink(missing_ok=True)
        server = stack.enter_context(socket.socket(socket.AF_UNIX))
        server.bind(str(address))
        stack.callback(address.unlink, missing_ok=True)
        server.listen(1)
        server.settimeout(1)
        while supervisor.listener.thread.is_alive() and supervisor.listener.active.proc.poll() is None:
            if connector and connector.poll() is not None:
                raise RuntimeError('Tunnel connector exited')
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            with conn:
                try:
                    if peer_uid(conn) == 0:
                        supervisor.request(conn)
                except Exception:
                    logging.exception('Release handoff failed')
        raise RuntimeError('A supervised service exited')
