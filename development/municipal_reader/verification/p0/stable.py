"""Loopback supervisor rehearsal. No launchd, tunnels, privileged checks or operator keys."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading

FAULT='QA injected rejection after verified citation'
SUPPORT='site/development/municipal_website/deployment/macos'


def require(ok,msg):
    if not ok:
        raise RuntimeError(msg)


def worker(root,release,slot,port,fd):
    sys.path.insert(0,str(release/SUPPORT))
    import service
    from fixture import HOSTS
    service.BASELINE,service.RESEARCH,service.WEBSITE,_,service.OLLAMA=range(slot,slot+5)
    service.GATEWAY=port
    service.OLLAMA_EXE='/Applications/Ollama.app/Contents/Resources/ollama'
    logging.basicConfig(level=logging.INFO)
    # Only the externally dispatched gateway needs the two virtual hosts.
    class TestGateway(service.Gateway):
        def __init__(self,address,origin,settings,*a,**kw):
            if kw.get('dispatched'):
                settings=dict(settings,hostname=HOSTS[0],reader_hostname=HOSTS[1])
            super().__init__(address,origin,settings,*a,**kw)
    service.Gateway=TestGateway
    citation=service.verify_citation
    def verified(*args):
        result=citation(*args)
        if (release.parents[1]/'reject').exists():
            raise RuntimeError(FAULT)
        return result
    service.verify_citation=verified
    def stop(*_):
        raise SystemExit
    signal.signal(signal.SIGTERM,stop)
    with socket.socket(fileno=fd) as channel:
        service.run(root,verification=True,candidate=release,slot=slot,channel=channel)


def slots(first):
    result=[]
    with ExitStack() as stack:
        for n in range(first,35000,5):
            try:
                for port in range(n,n+5):
                    stack.enter_context(socket.socket()).bind(('127.0.0.1',port))
            except OSError:
                continue
            result.append(n)
            if len(result)==2:
                return result
    raise RuntimeError('Two private slot blocks unavailable')


@contextmanager
def supervise(lab,manage,roots):
    import handoff
    from fixture import HOSTS
    root=lab.root
    for name in ('config','state','logs','home'):
        (root/name).mkdir()
    (root/'config/gateway.json').write_text('{"anonymous":true}')
    shutil.copyfile(lab.cfg['key'],root/'config/govmap-key')
    (root/'models').symlink_to(roots['candidate']/'models')
    # The detached lab signature authenticates a preview pin only. It is
    # domain separated and cannot be used for installation or G1 approval.
    def openssl(*args,data=None):
        return subprocess.run(['/usr/bin/openssl',*args],input=data,capture_output=True,check=True).stdout
    key,pub=root/'lab.key',root/'lab.pem'
    openssl('genrsa','-out',key,'2048')
    openssl('rsa','-in',key,'-pubout','-out',pub)
    def message(pin):
        return ('reader-qa-rehearsal-only '+pin).encode()
    for label,dest in roots.items():
        pkg=lab.packages[label]
        shutil.copyfile(dest/'releases/candidate/release.json',dest/'release.json')
        (dest/'lab.sig').write_bytes(openssl('dgst','-sha256','-sign',key,
                                           data=message(pkg['identity']['manifest_sha256'])))
    key.unlink()
    def private_pin(dest):
        require(dest in roots.values(),'Unknown destination')
        pin=manage.filehash(dest/'release.json')
        require(pin==manage.filehash(dest/'releases/candidate/release.json'),'Release drift')
        openssl('dgst','-sha256','-verify',pub,'-signature',dest/'lab.sig',data=message(pin))
        return pin
    require(all(lab.packages[k]['manifest'][f] for f in ('reader_only','email_accounts') for k in roots),
            'Incompatible Reader account modes')
    require(len({lab.packages[k]['manifest'].get('google_accounts') for k in roots})==1,'OAuth modes differ')
    children=[]
    events=[]
    class PrivateWorker(handoff.Worker):
        def launch(self,work,release,slot,child):
            self.log=lab.out/f'worker-{len(children)+1}.log'
            with self.log.open('xb') as stream:
                proc=subprocess.Popen([sys.executable,'-B','-u',Path(__file__).resolve(),root,
                    release/'releases/candidate',str(slot),str(lab.port),str(child.fileno())],
                    pass_fds=(child.fileno(),),stdout=stream,stderr=stream,cwd=root)
            children.append(proc)
            lab.workers.append(proc.pid)
            return proc
        def ready(self):
            receipt=self.check_receipt(verification=True)
            require(receipt['models']==lab.receipt['models'],'Model mismatch')
            events.append(dict(ready=self.pin,slot=self.slot,worker=self.proc.pid,
                               edition=receipt['snapshot'],citation=receipt['warmup']))
            return receipt
    def make_worker(dest,slot):
        if children:
            handoff.capacity()
        return PrivateWorker(root,dest,slot,HOSTS)
    blocks=slots(31000)
    lab.extra_ports=list(range(lab.first,lab.first+5))+[i for n in blocks for i in range(n,n+5)]
    box=handoff.Supervisor(root,handoff.Listener(('127.0.0.1',lab.port)),make_worker)
    done=threading.Event()
    with ExitStack() as stack:
        stack.enter_context(patch.object(handoff,'SLOTS',tuple(blocks)))
        stack.enter_context(patch.multiple(manage,ROOT=root,installed_pin=private_pin,
            grp=SimpleNamespace(getgrnam=lambda _:SimpleNamespace(gr_gid=os.getgid())),
            allow_service_link=lambda *_:None))
        stack.callback(box.close)
        control=stack.enter_context(socket.socket(socket.AF_UNIX))
        control.bind(str(root/'run/switch.sock'))
        control.listen(1)
        control.settimeout(.25)
        def listen():
            while not done.is_set():
                try:
                    conn,_=control.accept()
                except TimeoutError:
                    continue
                with conn:
                    try:
                        box.request(conn)
                    except Exception as e:
                        events.append({'rejection':str(e)})
        manage.set_link('current',roots['previous'])
        print('G3 verifying previous release',flush=True)
        box.activate(roots['previous'],private_pin(roots['previous']))
        thread=threading.Thread(target=listen,daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join(10)
            (lab.out/'supervisor.json').write_text(json.dumps(events,indent=2))
            require(not thread.is_alive(),'Controller still running')
    require(all(c.poll() is not None for c in children),'Worker did not stop')


if __name__=='__main__':
    worker(Path(sys.argv[1]),Path(sys.argv[2]),*map(int,sys.argv[3:]))
