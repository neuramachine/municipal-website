"""Loopback-only coordinator for local_rag.py. No release entry point imports this."""
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime
import fcntl
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.request import urlopen
import webbrowser

from sources import MAC, READER, ROOT, Scanner, checked_bytes
sys.path.insert(0, str(ROOT/MAC))
import handoff

HOST = '127.0.0.1'
PAGE = '/progress-timeline/'
CHECKOUT = sha256(os.fsencode(ROOT)).hexdigest()
DELAY = 3


def write(path, data):
    temp = path.with_name('.'+path.name+'.tmp')
    temp.write_bytes(data)
    temp.replace(path)


def guard(port):
    # The pipe closes even if the watcher crashes or is killed. Own exactly one child.
    import local_rag
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with local_rag.model_service(port) as proc:
        print(proc.pid, flush=True)
        while proc.poll() is None:
            if select.select([sys.stdin], [], [], .5)[0]:
                return


@contextmanager
def models(port):
    with subprocess.Popen([sys.executable,'-B',__file__,str(port)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, start_new_session=True) as owner:
        try:
            pid = owner.stdout.readline()
            if not pid:
                raise RuntimeError('Could not start dedicated Ollama')
            yield owner, int(pid)
        finally:
            owner.stdin.close()


def probe(channel, port, path=PAGE):
    client, server = socket.socketpair()
    with client, server, closing(HTTPConnection(HOST,port)) as http:
        client.settimeout(12)
        handoff.dispatch(channel, server)
        server.close()
        http.sock = client
        http.request('GET',path)
        with http.getresponse() as response:
            data = response.read()
            if response.status != 200 or (path == PAGE and b'reader-welcome' not in data):
                raise RuntimeError(f'Reader readiness failed on {port} ({response.status})')
            return data


class Worker:
    def __init__(self, state):
        self.tmp = tempfile.TemporaryDirectory(dir=state, prefix='reader-')
        self.root = Path(self.tmp.name)
        self.endpoints = {}
        self.proc = None

    def start(self, options, ports, code, version, previous):
        for path, digest in code.items():
            target = self.root/path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(checked_bytes(path,digest,validate=previous.get(path)!=digest))
        (self.root/'version').write_text(version)
        with ExitStack() as stack:
            channels = {}
            for port in ports:
                parent, child = socket.socketpair()
                parent.settimeout(6)
                self.endpoints[port] = SimpleNamespace(channel=parent)
                channels[port] = stack.enter_context(child).fileno()
            self.proc = subprocess.Popen([sys.executable,'-B','-u',self.root/READER/'dev/worker.py'],
                cwd=self.root/MAC, stdin=subprocess.PIPE, pass_fds=tuple(channels.values()),
                start_new_session=True)
            with self.proc.stdin:
                self.proc.stdin.write(json.dumps(dict(options,channels=channels)).encode())
        deadline = time.monotonic()+320
        while not (self.root/'ready').exists():
            if self.proc.poll() is not None:
                error = self.root/'error'
                raise RuntimeError(error.read_text() if error.exists() else 'Worker exited during startup')
            if time.monotonic() >= deadline:
                raise TimeoutError('Reader startup timed out')
            time.sleep(.1)
        self.edition = json.loads((self.root/'ready').read_bytes())
        for port, endpoint in self.endpoints.items():
            if port == options['port']+1:
                continue
            page = probe(endpoint.channel,port)
            if port == options['port'] and options['reload']:
                if f'data-version="{version}"'.encode() not in page:
                    raise RuntimeError('Reader version was missing from the loaded page')
                for path in ('/_dev/reader.js', PAGE+'shell.js', '/welcome.css'):
                    if not probe(endpoint.channel,port,path):
                        raise RuntimeError('Empty Reader asset '+path)

    def assets(self, changed, code, port, listener, version):
        # A browser-only edit needs neither an index rebuild nor a new Python process.
        updates = {p:checked_bytes(p,code[p]) for p in changed}
        with listener.lock:
            old = {p:(self.root/p).read_bytes() for p in changed}
            try:
                for name, data in updates.items():
                    write(self.root/name,data)
                probe(self.endpoints[port].channel,port)
                write(self.root/'version',version.encode())
            except BaseException:
                for name, data in old.items():
                    write(self.root/name,data)
                raise

    def retire(self):
        for endpoint in self.endpoints.values():
            endpoint.channel.close()  # handoff.receive drains outstanding requests on EOF

    def close(self):
        self.retire()
        if self.proc:
            try:
                self.proc.wait(timeout=150)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=10)
        self.tmp.cleanup()


class Changes:
    """One attempt per quiet batch, including a new batch after a failed attempt."""
    def __init__(self):
        self.seen = None
        self.due = None

    def observe(self, inputs, now):
        if self.seen != inputs:
            self.due = now if self.seen is None else now+DELAY
            self.seen = inputs
        if self.due is None or now < self.due:
            return False
        self.due = None
        return True


def activate(listeners, worker):
    with ExitStack() as stack:
        for listener in listeners.values():
            stack.enter_context(listener.lock)
        for port, listener in listeners.items():
            listener.active = worker.endpoints[port] if worker else None


def timestamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def monitor(local, options, listeners, owner, open_browser):
    scanner = Scanner(local)
    port = options['port']
    url = f'http://{HOST}:{port}{PAGE}'
    status = dict(checkout=CHECKOUT, port=port, supervisor=os.getpid(), model=options['model'],
                  reload=options['reload'], loaded=None, error=None, generation=0)
    changes = Changes()
    current = loaded = None
    retired = []
    last_git = 0

    def publish(phase):
        status['status'] = phase
        write(local.state/'reader-status.json',json.dumps(status).encode())

    try:
        while owner.poll() is None:
            for old in retired[:]:
                if old.proc.poll() is not None:
                    old.close()
                    retired.remove(old)
            if current and current.proc.poll() is not None:
                activate(listeners,None)
                current.close()
                current = loaded = None
                status['loaded'] = None
                status['error'] = dict(time=timestamp(),message='Worker exited. Waiting for a source change.')
                publish('failed')
                if not options['reload']:
                    raise RuntimeError('Fixed development worker exited')
            if current and not options['reload']:
                time.sleep(1)
                continue
            now = time.monotonic()
            inputs = scanner.scan()
            changed = changes.seen != inputs
            due = changes.observe(inputs,now)
            if changed or now-last_git >= 8:
                disk = scanner.describe(*inputs)
                last_git = now
                if changed or status.get('disk') != disk:
                    status['disk'] = disk
                    publish('pending' if changes.due is not None else status.get('status','starting'))
            if not due:
                time.sleep(.6)
                continue
            publish('loading')
            candidate = None
            try:
                code, settings = inputs
                disk = scanner.describe(*inputs)
                status['disk'] = disk
                assets = (loaded and settings == loaded[1] and code.keys() == loaded[0].keys()
                          and all(p.suffix in ('.js','.css') for p in code if code[p] != loaded[0][p]))
                if assets:
                    edits = [p for p in code if code[p] != loaded[0][p]]
                    current.assets(edits, code, port, listeners[port], disk['version'])
                else:
                    candidate = Worker(local.state)
                    candidate.start(options,listeners,code,disk['version'],loaded[0] if loaded else {})
                    latest = scanner.scan()
                    if latest != inputs:
                        changes.observe(latest,time.monotonic())
                        status['disk'] = scanner.describe(*latest)
                        publish('pending')
                        print('Inputs changed during startup. Waiting for the next quiet batch.', flush=True)
                        continue
                    activate(listeners,candidate)
                    if current:
                        current.retire()
                        retired.append(current)
                    current, candidate = candidate, None
                loaded = inputs
                status['generation'] += 1
                status['loaded'] = dict(disk, **current.edition, worker=current.proc.pid,
                    time=timestamp(), seconds=round(time.monotonic()-now,3))
                publish('ready')
                print(url, status['loaded'], flush=True)
                if open_browser:
                    open_browser = False
                    webbrowser.open(url)
            except Exception as error:
                # Full details stay in the terminal. Don't send paths or configuration to the page.
                print('Reload rejected:',error, file=sys.stderr, flush=True)
                message = str(error) or type(error).__name__
                detail = re.sub(r'/[^\s\x27"]+', '[path]', message.splitlines()[0])[:240]
                status['error'] = dict(time=timestamp(), message=detail)
                publish('failed')
                if not options['reload']:
                    raise
            finally:
                if candidate:
                    candidate.close()
        raise RuntimeError('Dedicated model service stopped')
    finally:
        activate(listeners,None)
        for worker in [current,*retired]:
            if worker:
                worker.close()


def reuse(local, args):
    url = f'http://{HOST}:{args.port}'
    deadline = time.monotonic()+320
    scanner = Scanner(local)
    while time.monotonic() < deadline:
        try:
            with urlopen(url+'/_dev/reader',timeout=3) as response:
                status = json.load(response)
        except OSError:
            if local.existing_preview(url):
                if not (local.state/'reader-status.json').is_file():
                    raise RuntimeError('Unmanaged local preview')
                status = json.loads((local.state/'reader-status.json').read_bytes())
                if status['reload']:
                    raise RuntimeError('Managed Reader status endpoint unavailable')
            elif args.check:
                raise RuntimeError('No ready managed Reader on this port')
            else:
                time.sleep(.5)
                continue
        if (status['checkout'] != CHECKOUT or status['port'] != args.port or
                status['reload'] == args.no_reload or not local.existing_preview(url)):
            raise RuntimeError('Existing Reader checkout, account store or reload mode differs')
        disk = scanner.describe(*scanner.scan())
        if status['status'] == 'failed' and disk['version'] == status['disk']['version']:
            raise RuntimeError('Reader reload failed: '+status['error']['message'])
        if status['status']=='ready' and status['loaded']['version']==disk['version']:
            print(f'Verified {ROOT} at {url}',status['loaded'],flush=True)
            if args.open and not args.check and not status.get('open_tab'):
                webbrowser.open(url+PAGE)
            return
        if args.no_reload or args.check:
            raise RuntimeError('Reader is not ready with the current files: '+status['status'])
        time.sleep(.5)
    raise TimeoutError('Managed Reader did not reach the requested version')


def main(args, local):
    port = args.port
    isolated = port != local.reader_port
    if isolated:
        if not 1024 <= port <= 65533 or set(range(port,port+3)) & set(range(31981,31989)):
            raise ValueError('Choose three unused test ports outside 31981–31988')
        local.state = local.home/f'reader-test-{port}'
        original = local.workspace
        local.workspace = local.state/'desk'
    if args.check:
        return reuse(local,args)
    local.state.mkdir(mode=0o700,exist_ok=True)
    with ExitStack() as stack:
        lock = stack.enter_context((local.state/'reader.lock').open('a'))
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return reuse(local,args)
        if local.existing_preview(f'http://{HOST}:{port}'):
            raise RuntimeError('Existing preview has no managed launcher lock. Leave it running until ownership is verified.')
        ports = [port,port+1]
        if isolated:
            local.workspace.mkdir(exist_ok=True)
            if not (local.workspace/'web.json').exists():
                shutil.copyfile(original/'web.json',local.workspace/'web.json')
        elif not local.existing_preview(local.admin_origin):
            ports += [local.admin_port,local.admin_port+1]
        listeners = {}
        for number in ports:
            listener = listeners[number] = handoff.Listener((HOST,number))
            stack.callback(listener.sock.close)
            stack.callback(listener.close)
        cities = stack.enter_context(local.archive_reader())
        owner, pid = stack.enter_context(models(port+2))
        options = dict(port=port, state=str(local.state), weekly=str(local.weekly),
                       workspace=str(local.workspace), cities=cities, model=pid, reload=not args.no_reload)
        monitor(local, options, listeners, owner, args.open)


if __name__ == '__main__':
    guard(int(sys.argv[1]))
