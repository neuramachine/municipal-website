"""One local timer for one explicit release. No login item or deployment command."""
from datetime import datetime,timedelta,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from threading import Lock,Thread
from zoneinfo import ZoneInfo

from prepare import check,read,save,week
from check_reader import HERE,PORTS,online,stop,test_pair
from package_week import stage
from compare import compare

ZONE = ZoneInfo('Asia/Jerusalem')
HOST = '127.0.0.1:32139'


def optional(path):
    return read(path) if path.is_file() else {}


def schedule(local,limit,now,work):
    check(type(limit)==int and 1<=limit<=30,'Choose 1–30 pages.')
    value = datetime.strptime(local,'%Y-%m-%dT%H:%M').replace(tzinfo=ZONE)
    check(value.astimezone(timezone.utc).astimezone(ZONE)==value and
          value.utcoffset()==value.replace(fold=1).utcoffset(),'Pick a time outside the clock change.')
    check(value>now,'Choose a future time in Israel.')
    key = value.strftime('%G-W%V')
    check(not (work/key/'plan.json').exists(),'This week already has a collection. Choose a later week.')
    return dict(at=value.isoformat(),week=key,limit=limit)


class Desk:
    def __init__(self,work):
        self.work = work
        self.config = read(work/'config.json')
        self.timer = work/'schedule.json'
        self.lock = Lock()
        self.busy = False
        self.token = secrets.token_urlsafe()
        self.message = 'Ready'
        if not self.timer.exists():
            save(self.timer,{})

    def state(self):
        run = self.work/week()
        record = optional(run/'collection.json')
        build = optional(run/'build.json')
        diff = optional(run/'diff.json')
        tests = {}
        if build and build['state']==record.get('latest') and diff.get('after',{}).get('release')==build['release']:
            tests = optional(run/build['release']/'reader-diff.json')
            review = optional(run/build['release']/'validation.json')
            if review and review['snapshot']==tests.get('snapshot'):
                tests['status']='Source review complete'
                for row in tests['questions']:
                    result = review['items'].get(row['id'])
                    if result and result['final']!='supported':
                        row['attention']=result['reason']
                        tests['status']='Needs review · '+row['id']+' is '+result['final']
        else:
            diff = {}
        plan = optional(run/'plan.json')
        pending = optional(run/'pending.json')
        visits = [item for batch in record.get('runs',[]) for item in batch['items']]
        ready = {}
        if diff:
            for name,port in PORTS.items():
                root = self.work/name
                path = Path(build['base' if name=='baseline' else 'package'])
                ready[name] = online(root,port,read(path/'release.json'))
        return dict(token=self.token,timer=read(self.timer),busy=self.busy,message=self.message,week=week(),
                    next=(datetime.now(ZONE)+timedelta(days=7)).strftime('%Y-%m-%dT%H:%M'),
                    started=bool(plan),collected=bool(record),release=plan.get('release'),limit=plan.get('limit'),
                    checked=len(set(i['url'] for i in visits)),pending=[p['final'] for p in pending.values()],
                    review_path=str(run/'approvals.json'),visits=[dict(url=i['url'],status=i['status']) for i in visits],
                    diff=diff,tests=tests,ready=ready,preview=bool(build.get('overlay')))

    def update(self,message):
        self.message=message

    def execute(self,action,limit,key):
        try:
            check(week()==key,'A new release week has started. Choose a new release.')
            run=self.work/key
            if action=='stop':
                stop(self.work)
                self.update('Stopped the weekly previews.')
                return
            if action in ('prepare','compare'):
                self.update('Checking the installed release and collecting due pages…')
                with (self.work/'prepare.log').open('ab') as output:
                    job=subprocess.run([self.config['python'],'-B',HERE/'prepare.py',self.work,'--limit',str(limit),
                                        '--week',key],stdout=output,stderr=subprocess.STDOUT)
                check(job.returncode==0,'Preparation stopped. See '+str(self.work/'prepare.log'))
                check(key==week(),'Week changed. Review the saved batch before continuing.')
                if action=='prepare' and read(run/'pending.json'):
                    self.update('Waiting for source review. Unapproved pages stay out of the preview.')
                    return
                self.update('Comparing approved evidence with the public release…')
                stage(self.work)
                diff=compare(self.work)
                self.update('Review the changes before testing.' if diff['review'] else 'Comparison ready. Test both Readers below.')
            elif action=='test':
                test_pair(self.work,self.update)
                self.update('Reader checks complete. Review the answer changes below.')
        except Exception as exc:
            self.update('Stopped. '+str(exc)[:450])
        finally:
            with self.lock:
                self.busy=False

    def launch(self,action,limit):
        check(not self.busy,'A task is already running.')
        self.busy=True
        self.update('Starting…')
        Thread(target=self.execute,args=(action,limit,week()),daemon=False).start()

    def command(self,data):
        with self.lock:
            action=data['action']
            timer=read(self.timer)
            if action=='cancel':
                save(self.timer,{})
                return
            check(not self.busy,'A task is already running.')
            limit=data.get('limit',10)
            check(type(limit)==int and 1<=limit<=30,'Choose 1–30 pages.')
            run=self.work/week()
            if action=='schedule':
                save(self.timer,schedule(data['at'],limit,datetime.now(ZONE),self.work))
                return
            check(action in ('prepare','compare','test','stop'),'Unknown action.')
            if action=='prepare':
                check(not (run/'collection.json').exists(),'Collection already finished this week.')
                if timer.get('week')==week():
                    save(self.timer,{})
            if action in ('compare','test'):
                check((run/'collection.json').exists(),'Collect pages first.')
            self.launch(action,limit)

    def tick(self,now):
        with self.lock:
            item=read(self.timer)
            if not item or self.busy:
                return
            due=datetime.fromisoformat(item['at'])
            if due>now:
                return
            # Consume the one-shot before starting. Never re-fire on restart or wake
            # into a later week. A partial batch has a separate, explicit Resume.
            save(self.timer,{})
            if (item['week']!=now.strftime('%G-W%V') or now-due>timedelta(hours=1)
                    or (self.work/item['week']/'plan.json').exists()):
                self.update('Missed or already collected. No catch-up run.')
                return
            self.launch('prepare',item['limit'])


class Handler(BaseHTTPRequestHandler):
    def reply(self,data,mime='application/json',status=200):
        raw=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get('Host')!=HOST:
            return self.send_error(403)
        desk=self.server.desk
        files={'/':(HERE/'index.html','text/html'),'/weekly.js':(HERE/'weekly.js','text/javascript'),
               '/weekly.css':(HERE/'weekly.css','text/css'),'/style.css':(Path(desk.config['desk'])/'style.css','text/css')}
        if self.path=='/state':
            return self.reply(desk.state())
        if self.path not in files:
            return self.send_error(404)
        path,mime=files[self.path]
        self.reply(path.read_bytes(),mime)

    def do_POST(self):
        desk=self.server.desk
        if (self.path!='/action' or self.headers.get('Host')!=HOST or self.headers.get('Origin')!='http://'+HOST
                or self.headers.get_content_type()!='application/json'
                or not secrets.compare_digest(self.headers.get('X-Desk-Token',''),desk.token)):
            return self.send_error(403)
        try:
            size=int(self.headers.get('Content-Length',0))
            check(0<size<=1024,'Invalid request.')
            desk.command(json.loads(self.rfile.read(size)))
            self.reply(dict(ok=True))
        except (KeyError,TypeError,ValueError) as error:
            self.reply(dict(error=str(error)),status=400)

    def log_message(self,*args):
        pass


if __name__=='__main__':
    os.umask(0o077)
    work=Path(sys.argv[1]).resolve()
    with ThreadingHTTPServer(('127.0.0.1',32139),Handler) as server:
        server.desk=Desk(work)
        server.timeout=1
        print('Weekly release • http://'+HOST+'/',flush=True)
        while True:
            server.handle_request()
            server.desk.tick(datetime.now(ZONE))
