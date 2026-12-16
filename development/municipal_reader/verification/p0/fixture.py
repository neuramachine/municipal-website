"""Private test adapters. No control port, installed directory or account credentials."""
import json
import os
from pathlib import Path
import signal
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

HOSTS = ('reader-stage.test', 'app.reader-stage.test')
ASSETS = {'/api/presentation':'presentation.json','/progress-timeline/reviewed.json':'timeline.json'}


def load(root):
    if not root.is_absolute() or root.is_symlink() or not (root/'private-test').is_file():
        raise RuntimeError('Private run marker missing')
    package = root/'releases/candidate'
    support = package/'site/development/municipal_website/deployment/macos'
    sys.path[:0] = [str(support), str(support.parent), str(support.parents[1])]
    import accounts, membership, gateway
    # Advance only the private process's two clocks. No changes to browser or OS time.
    clock = root.parent.parent/'clock'
    accounts.time = membership.time = lambda: int(clock.read_text())
    gateway.monotonic = lambda: time.monotonic() + int(clock.read_text())
    return accounts, membership, gateway


def serve(root, port):
    accounts, _, gateway = load(root)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'regression'))
    import serve as harness
    real_accounts = accounts.Accounts
    # A shared disposable account database models persistence across two editions.
    accounts.Accounts = lambda directory, **kw: real_accounts(root.parent.parent/'accounts', **kw)
    class VirtualHosts(gateway.Gateway):
        def __init__(self, address, origin_port, settings, *a, **kw):
            super().__init__(address, origin_port, dict(settings, hostname=HOSTS[0],
                                                       reader_hostname=HOSTS[1]), *a, **kw)
        def serve_forever(self, *args, **kw):
            # Simulate a candidate that never reaches readiness during G3.
            if (root/'reject').exists():
                self.ready = False
            return super().serve_forever(*args, **kw)
    gateway.Gateway = VirtualHosts
    # Break one response on the wire after headers and a real prefix. Leave
    # the browser, its cache, the underlying resource and all later replies alone.
    original = gateway.Proxy.reply
    lock = threading.Lock()
    fault = root/'cut'
    def reply(self, code, body=b'', headers=()):
        path = urlsplit(self.path).path
        if path in ASSETS and self.command == 'GET' and code == 200:
            with lock:
                if fault.exists() and fault.read_text()==path:
                    fault.rename(root/'cut-used')
                    self.send_response_only(code)
                    self.send_header('Content-Length',str(len(body)))
                    for k,v in headers:
                        self.send_header(k,v)
                    self.end_headers()
                    self.wfile.write(body[:1024])
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_WR)
                    return
        return original(self,code,body,headers)
    gateway.Proxy.reply = reply
    def stop(*_):
        raise SystemExit
    signal.signal(signal.SIGTERM,stop)
    harness.main(root,port)


def prepare(root, command):
    """Set up edge conditions using the candidate's own membership operations."""
    accounts, membership, _ = load(root)
    store = accounts.Accounts(root.parent.parent/'accounts',email_only=True)
    if command['op']=='plan':
        from contextlib import closing
        with closing(store.db()) as db:
            uid, = db.execute('select id from users where email=?',(command['email'],)).fetchone()
            accounts.Accounts.member_action(db,'membership',dict(user=uid,plan=command['plan']),None,True,True)
    elif command['op']=='consume':
        for _ in range(command['count']):
            reservation = membership.reserve(store.db,'ai_search',command['ticket'],False)
            if reservation.denial or reservation.row is None:
                raise RuntimeError('Could not prepare test allowance')
            reservation.finish(True)
    else:
        raise ValueError('Unknown private operation')


if __name__=='__main__':
    os.umask(0o077)
    folder=Path(sys.argv[1])
    if sys.argv[2]=='prepare':
        prepare(folder,json.load(sys.stdin))
    else:
        serve(folder,int(sys.argv[2]))
