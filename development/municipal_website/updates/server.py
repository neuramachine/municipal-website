"""Private control surface for the two immutable Reader editions."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from hashlib import sha256
import json
import re
import os
from pathlib import Path
import signal
import secrets
import subprocess
import sys
from threading import Lock, Thread
import time
from urllib.request import Request, urlopen

from inputs import HERE, SITE, COLLECTION, PACKAGE, WORK, encode, ro
from reader import PORTS, HOST, fingerprint
import admission
import workflow
import decision_import
import private_unified
import content_control

ADDRESS = (HOST,32240)
ORIGIN = 'http://%s:%s'%ADDRESS
STATIC = {'/':HERE/'index.html','/updates.js':HERE/'updates.js','/updates.css':HERE/'updates.css',
          '/content.js':HERE/'content.js','/resident-operator.js':HERE/'resident-operator.js',
          '/weekly.css':SITE/'weekly/weekly.css','/style.css':COLLECTION.parent/'style.css'}
MIME = {'.js':'application/javascript','.css':'text/css','.html':'text/html'}
ENV = {k:v for k,v in os.environ.items() if k in ('HOME','PATH','LANG','TMPDIR','LC_ALL')}
gate = Lock()
OWNER_KEY = secrets.token_urlsafe(32)
children = {}
register = decision_import.Register()
reader_command = [sys.executable,'-B','-u',str(HERE/'reader.py')]
def scan(request):
    return workflow.scan(request)


def parent():
    return decision_import.latest()

status = dict(message='',busy=False,error='',readers={})


def stop(name):
    entry = children.pop(name,None)
    if entry and entry[0].poll() is None:
        entry[0].terminate()
        entry[0].wait(timeout=15)
    status['readers'].pop(name,None)


def ready(name,snapshot):
    try:
        req = Request(f'http://{HOST}:{PORTS[name]}/progress-timeline/',method='HEAD')
        with urlopen(req,timeout=2) as r:
            if r.status!=200 or r.headers.get('X-Municipal-Edition')!=snapshot:
                return False
        if name in private_unified.PORTS:
            with urlopen(f'http://{HOST}:{private_unified.PORTS[name]}/api/resident-content',timeout=3) as r:
                return r.status==200 and r.headers.get('X-Municipal-Edition')==snapshot
        return True
    except OSError:
        return False


def launch(name,folder,identity,snapshot):
    origin = f'http://{HOST}:{PORTS[name]}'
    source = fingerprint()
    if name in children:
        p,loaded = children[name]
        if p.poll() is None and loaded==(identity,source) and ready(name,snapshot):
            return
        stop(name)
    log = WORK/(name+'.log')
    offset = log.stat().st_size if log.exists() else 0
    with log.open('ab') as out:
        p = subprocess.Popen([*reader_command,str(folder),name,identity],
                             stdout=out,stderr=out,env=ENV)
    children[name] = (p,(identity,source))
    for _ in range(150):
        if p.poll() is not None:
            break
        if ready(name,snapshot) and f'Ready {name} {snapshot} {source}'.encode() in log.read_bytes()[offset:]:
            status['readers'][name] = dict(origin=origin,snapshot=snapshot,source=source)
            if name in private_unified.PORTS:
                status['readers'][name]['unified']=f'http://{HOST}:{private_unified.PORTS[name]}'
            return
        time.sleep(.2)
    stop(name)
    raise RuntimeError(f'Could not start {name} Reader. See {log}')


def refresh(request):
    try:
        decision = request and request.get('decision')
        if request and not decision and request.get('action') in ('revoke','exclude','hold'):
            stop('candidate')
        manual = request == {'manual_katzrin': True}
        if not decision and request!={'resume':True} and status.get('result'):
            content_control.invoke('resident','write',{'action':'baseline'})
        result = parent() if decision or request=={'resume':True} else scan(None if manual else request)
        resume = request=={'resume':True}
        if resume:
            with ro(WORK/'updates.sqlite3') as db:
                selected = bool(decision_import.events(db))
        if not resume or selected:
            result = register.update(result,decision)
        if resume and result['candidate']:
            workflow.candidate_ok(result['candidate'])
        if manual:
            # The managed Reader resolves its approved edition through the owner bridge.
            # A stale diagnostic preview must never block or masquerade as this update.
            if result['candidate']:
                workflow.candidate_ok(result['candidate'])
            for name in ('retained','candidate'):
                existing=status['readers'].get(name)
                current=result['retained'] if name=='retained' else result['candidate'] or result['retained']
                if existing and children.get(name,(None,None))[1]!=(current['manifest'],fingerprint()):
                    stop(name)
        else:
            status['message'] = 'Loading verified Reader editions…'
            pinned=result['retained']
            candidate=result['candidate'] or pinned
            launch('retained',Path(pinned['path']),pinned['manifest'],result['baseline']['snapshot'])
            launch('candidate',Path(candidate['path']),candidate['manifest'],candidate['summary']['snapshot'])
            if len({v['source'] for v in status['readers'].values()})!=1:
                raise RuntimeError('Reader code changed during startup. Check again.')
        status['result'] = result
        status['message'] = 'Check complete'
        if manual:
            mode = 'resident'
            status['message'] = 'Checking changed sources and preparing private content…'
            content_control.errors.pop(mode,None)
            content_control.operation[mode] = 'update'
            try:
                outcome = content_control.invoke(mode,'write',{'action':'update'})
                content_control.summary[mode] = outcome['message']
                if 'views' in outcome:
                    content_control.open_resident(mode,outcome['views'])
            except Exception as exc:
                content_control.errors[mode] = str(exc)
                status['message'] = 'Private update stopped. See Resident updates.'
            else:
                status['message'] = 'Check complete'
            finally:
                content_control.operation.pop(mode,None)
        else:
            content_control.resume()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        status.update(error=str(exc),message='Check failed')
        prior=status.get('result',{}).get('candidate')
        if not prior or not ready('candidate',prior['summary']['snapshot']):
            stop('candidate')
    finally:
        status['busy'] = False
        gate.release()


def start(request=None):
    if not gate.acquire(blocking=False):
        return False
    status.update(message='Checking originals, reviews and indexes…',busy=True,error='')
    Thread(target=refresh,args=(request,),daemon=True).start()
    return True


class Control(BaseHTTPRequestHandler):
    def scoped(self):
        return self.headers.get('Host')==ORIGIN[7:]

    def send(self,body,kind='application/json',code=200):
        self.send_response(code)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def owner(self):
        return secrets.compare_digest(self.headers.get('X-Owner-Key','').encode(),OWNER_KEY.encode())

    def do_GET(self):
        if not self.scoped():
            return self.send_error(421)
        if self.path=='/content/katzrin-status':
            if not self.owner():
                return self.send_error(403)
            result=content_control.status('resident',True)
            if status['busy']:
                result.update(busy=True,stage=status['message'],stale='')
            if status['error']:
                result['problem']=status['error']
            return self.send(encode(result).encode())
        if match:=re.fullmatch('/content/verified/(web|register)',self.path):
            if not self.owner():
                return self.send_error(403)
            try:
                result=content_control.invoke('simulation','write',dict(action='inspect',source=match[1]))
                return self.send(encode(result).encode())
            except (ValueError,RuntimeError,subprocess.TimeoutExpired):
                return self.send_error(409)
        if match:=re.fullmatch('/content/(live|simulation|resident|resident-test)',self.path):
            return self.send(encode(content_control.status(match[1],self.owner())).encode())
        if match:=re.fullmatch(r'/decision-evidence/([a-f0-9]+-\d+)/(\d+)',self.path):
            if not self.owner():
                return self.send_error(403)
            try:
                return self.send(register.evidence(match[1],int(match[2])),'image/png')
            except Exception:
                return self.send_error(409)
        if self.path in STATIC:
            path = STATIC[self.path]
            return self.send(path.read_bytes(),MIME[path.suffix])
        if match:=re.fullmatch(r'/original/(doc-[a-f0-9]{20})/([a-f0-9]{64})',self.path):
            doc,h=match.groups()
            entry=next((x for x in status.get('result',{}).get('items',[]) if x['doc']==doc),None)
            if (not entry or entry['sha']!=h or not entry['original'] or not entry.get('receipt')
                    or not (entry.get('review') or {}).get('inspection') or status['busy'] or status['error']):
                return self.send_error(404)
            try:
                epoch=workflow.checkpoint()
                path=admission.original(doc,h,entry['review']['publisher'])
                body=path.read_bytes()
                if workflow.checkpoint()!=epoch or sha256(body).hexdigest()!=h:
                    return self.send_error(409)
            except (ValueError,OSError):
                return self.send_error(404)
            return self.send(body,'application/pdf')
        if self.path=='/state':
            with (ro(WORK/'updates.sqlite3') if (WORK/'updates.sqlite3').exists() else closing(workflow.database())) as db:
                history = db.execute('select id,at,status,error from scans order by id desc limit 10').fetchall()
            view = dict(status,history=history)
            result=view.get('result',{})
            if result.get('decisions'):
                if not self.owner() or view['busy'] or view['error']:
                    view['result']=dict(result,decisions=[])
                else:
                    try:
                        with ro(WORK/'updates.sqlite3') as db:
                            register.source_current(decision_import.events(db))
                    except Exception:
                        view['result']=dict(result,decisions=[],decision_problem='Source unavailable. Check for updates.')
            view['readers'] = {k:v for k,v in list(status['readers'].items())
                               if k in children and children[k][0].poll() is None}
            return self.send(encode(view).encode())
        self.send_error(404)

    def do_POST(self):
        if not self.scoped() or self.headers.get('Origin')!=ORIGIN or self.headers.get('X-Updates')!='local':
            return self.send_error(403)
        if self.path=='/content/katzrin-reader':
            if not self.owner():
                return self.send_error(403)
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=8192:
                    return self.send_error(400)
                value=json.loads(self.rfile.read(n))
                if not isinstance(value,dict) or set(value)!={'side','search','view'}:
                    return self.send_error(400)
                result=content_control.invoke('resident','write',dict(value,action='reader'))
                return self.send(encode(result).encode())
            except (RuntimeError,ValueError,subprocess.TimeoutExpired):
                return self.send_error(409)
        if match:=re.fullmatch('/content/(live|simulation|resident|resident-test)',self.path):
            if not self.owner():
                return self.send_error(403)
            try:
                size=int(self.headers.get('Content-Length','0'))
                if self.headers.get_content_type()!='application/json' or not 0<size<=131072:
                    return self.send_error(400)
                req=json.loads(self.rfile.read(size))
                actions=(('scan','process','open','approve','rollback') if match[1] in content_control.resident
                         else ('prepare','process','open','build','restore'))
                if not isinstance(req,dict) or req.get('action') not in actions:
                    return self.send_error(400)
                if match[1] in content_control.resident and (set(req)!={'action','case','edition'} or
                        any(not isinstance(req[k],str) or not re.fullmatch('[0-9a-f]{64}',req[k])
                            for k in ('case','edition'))):
                    return self.send_error(400)
            except ValueError:
                return self.send_error(400)
            if status['busy'] or status['error'] or not content_control.start(match[1],req,gate):
                return self.send_error(409)
            return self.send(b'{}',code=202)
        if self.path=='/update-katzrin':
            if not self.owner():
                return self.send_error(403)
            if self.headers.get('Content-Length','0')!='0' or self.headers.get('Transfer-Encoding'):
                return self.send_error(400)
            return self.send(b'{}',code=202 if start({'manual_katzrin':True}) else 409)
        if self.path in ('/review','/decision'):
            try:
                size=int(self.headers.get('Content-Length','0'))
                if self.headers.get_content_type()!='application/json' or not 0<size<=8192:
                    return self.send_error(400)
                req=json.loads(self.rfile.read(size))
                if self.path=='/decision':
                    if not self.owner():
                        return self.send_error(403)
                    if not isinstance(req,dict) or status['busy'] or status['error']:
                        return self.send_error(409)
                    try:
                        register.action(status.get('result',{}).get('decisions',[]),req)
                    except (KeyError,AttributeError,TypeError,ValueError):
                        return self.send_error(409)
                    return self.send(b'{}',code=202 if start({'decision':req}) else 409)
                if not isinstance(req,dict) or not {'doc','binding','scan','action'}<=req.keys():
                    return self.send_error(400)
            except ValueError:
                return self.send_error(400)
            result=status.get('result',{})
            entry=next((x for x in result.get('items',[]) if x['doc']==req['doc']),None)
            review=entry and entry.get('review')
            if (status['busy'] or status['error'] or result.get('scan')!=req['scan'] or not review
                    or review['binding']!=req['binding'] or req['action'] not in review['actions']):
                return self.send_error(409)
            if not secrets.compare_digest(self.headers.get('X-Owner-Key','').encode(),OWNER_KEY.encode()):
                return self.send_error(403)
            try:
                workflow.validate_request(req)
            except ValueError:
                return self.send_error(400)
            return self.send(b'{}',code=202 if start(req) else 409)
        if self.path!='/check':
            return self.send_error(404)
        self.send(b'{}',code=202 if start() else 409)


def serve(*,resume=False):
    os.umask(0o077)
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(0))
    with ThreadingHTTPServer(ADDRESS,Control) as server:
        WORK.mkdir(mode=0o700,parents=True,exist_ok=True)
        key=WORK/'owner.key'
        key.unlink(missing_ok=True)
        with key.open('x') as f:
            f.write(OWNER_KEY)
        print('Website Updates',ORIGIN,flush=True)
        start({'resume':True} if resume else None)
        try:
            server.serve_forever()
        finally:
            key.unlink(missing_ok=True)
            with gate:
                content_control.stop()
                for name in list(children):
                    stop(name)


if __name__=='__main__':
    serve(resume=(WORK/'updates.sqlite3').exists())
