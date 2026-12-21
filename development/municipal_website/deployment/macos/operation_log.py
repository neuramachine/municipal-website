"""One terminal event per operation. No HTTP targets, messages, payloads or account data."""
from collections import deque
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from queue import Queue, Full, Empty
import re
import sqlite3
from threading import Lock, Thread
from time import time, monotonic
from uuid import uuid4

REPORT = '/_diagnostics/event'
SCRIPT = '/_diagnostics/browser.js'
BROWSER = {
    'javascript': ('Browser','error'), 'promise': ('Browser','error'),
    'resource': ('Browser','error'), 'download': ('Browser','error'),
    'directory_failed': ('GovMap','warning'), 'background_failed': ('GovMap','warning'),
    'provider_timeout': ('GovMap','warning'), 'drawing_failed': ('GovMap','warning'),
    'startup_failed': ('GovMap','warning'),
    'layers_partial': ('GovMap','warning'), 'autocomplete_failed': ('GovMap','warning'),
    'local_fallback': ('GovMap','info'), 'unavailable': ('GovMap','error'),
    'recovered': ('GovMap','info'), 'local_unavailable': ('Map','error'),
}
STEPS = {'retrieval','catalog_lookup','source_selection','verification','verifier_chat',
         'ollama_chat','final_answer','recovery','ollama_embedding','GovMap','Planning','Land',
         'Archive','Census','Metadata','Google','OpenAI'}
OUTCOMES = {'answered','insufficient_evidence','busy','timed_out','address','needs_context',
            'sign_in','daily_limit','upgrade','failed','unavailable','model_unavailable','rate_limited','ok'}
LIMIT = 50000
PAGE = 50


def filters(data):
    if not isinstance(data,dict) or set(data) - {'days','service','level','search','view','offset'}:
        raise ValueError('Unknown filter')
    days, offset = data.get('days',1), data.get('offset',0)
    level, view = data.get('level',''), data.get('view','events')
    service, search = data.get('service',''), data.get('search','')
    if (type(days) is not int or days not in (1,7,14,30,90) or
        type(offset) is not int or not 0 <= offset <= LIMIT or
        view not in ('events','incidents','services') or level not in ('','error','warning','info') or
        not isinstance(service,str) or not re.fullmatch(r'[A-Za-z ]{0,32}',service) or
        not isinstance(search,str) or len(search)>100 or any(ord(c)<32 for c in search)):
        raise ValueError('Invalid filter')
    return days,offset,level,view,service,search.strip()


def steps(raw):
    # The private backend supplies only named phases, durations and error classes.
    if not isinstance(raw,str) or len(raw)>4096:
        return []
    try:
        rows = json.loads(raw)
        return [r for r in rows[:24] if type(r) is dict and set(r)<={'phase','ms','error','http','model',
               'input','output','request'} and r.get('phase') in STEPS and
               all(type(r.get(k,0)) is int and 0 <= r.get(k,0) <= 10**9
                   for k in ('ms','http','input','output')) and
               re.fullmatch(r'[a-zA-Z_]{0,48}',r.get('error','')) and
               re.fullmatch(r'[\w.:-]{0,96}',r.get('model','')) and
               re.fullmatch(r'[a-zA-Z0-9_-]{0,96}',r.get('request','')) and
               not any(r.get(k,'').lower().startswith('sk-') for k in ('request','model'))]
    except (ValueError,TypeError,KeyError,RecursionError):
        return []


class Operations:
    def __init__(self, directory, edition=''):
        self.path = directory/'operations.sqlite3'
        self.edition = str(edition or '')[:80]
        self.queue = Queue(maxsize=1024)
        self.dropped = 0
        self.error = ''
        self.closed = False
        self.lock = Lock()
        self.window = deque()
        self.thread = Thread(target=self._worker, daemon=True, name='operations-log')
        try:
            self.thread.start()
        except (OSError,RuntimeError) as exc:
            self.closed = True
            self.error = type(exc).__name__

    def __enter__(self):
        return self

    def __exit__(self,*args):
        self.closed = True
        if self.thread.is_alive():
            self.thread.join(timeout=2)

    def emit(self, service, event, level='info', *, trace=None, key=None, ms=0,
             status=0, route='', detail=None):
        if self.closed:
            self.dropped += 1
            return
        trace = trace or uuid4().hex
        try:
            self.queue.put_nowait((key or trace, time(), trace, service, event, level,
                ms, status, route, self.edition, json.dumps(detail or [],separators=(',',':'))))
        except (Full, ValueError, TypeError, RecursionError):
            self.dropped += 1

    def _worker(self):
        db = None
        maintain = 0
        headroom = 0
        try:
            while not self.closed or not self.queue.empty():
                rows = []
                try:
                    if db is None:
                        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                        if self.path.is_symlink():
                            raise OSError('Unsafe log file')
                        db = sqlite3.connect(self.path,timeout=.35)
                        self.path.chmod(0o600)
                        db.executescript("""
                            CREATE TABLE IF NOT EXISTS events (
                              key TEXT PRIMARY KEY, at REAL, trace TEXT, service TEXT,
                              event TEXT, level TEXT, ms INTEGER, status INTEGER,
                              route TEXT, edition TEXT, detail TEXT);
                            CREATE INDEX IF NOT EXISTS recent ON events(at);
                        """)
                    try:
                        rows.append(self.queue.get(timeout=.25))
                        while len(rows)<64:
                            rows.append(self.queue.get_nowait())
                    except Empty:
                        pass
                    with db:
                        if rows:
                            db.executemany("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?)",rows)
                        if time()>=maintain:
                            db.execute("DELETE FROM events WHERE at<? OR (level='info' AND at<?)",
                                       (time()-90*86400,time()-14*86400))
                            maintain = time()+3600
                            headroom = 0
                        headroom -= len(rows)
                        if headroom<=0:
                            # Trim in batches so the size check stays off the hot path.
                            count = db.execute("SELECT count(*) FROM events").fetchone()[0]
                            if count>=LIMIT:
                                n = count-LIMIT+min(250,LIMIT//10)
                                db.execute("""DELETE FROM events WHERE rowid IN
                                    (SELECT rowid FROM events ORDER BY rowid LIMIT ?)""",(n,))
                                count -= n
                            headroom = LIMIT-count
                    self.error = ''
                except (OSError,sqlite3.Error,OverflowError) as exc:
                    self.error = type(exc).__name__
                    self.dropped += len(rows)
                    if db is not None:
                        db.close()
                        db = None
                    if not rows:
                        try:
                            rows.append(self.queue.get(timeout=.5))
                            self.dropped += 1
                        except Empty:
                            pass
                finally:
                    for _ in rows:
                        self.queue.task_done()
        finally:
            if db is not None:
                db.close()

    def browser(self, handler, origin):
        if handler.path==SCRIPT and handler.command in ('GET','HEAD'):
            return handler.reply(200,Path(__file__).with_name('browser-log.js').read_bytes(),
                                 [('Content-Type','text/javascript; charset=utf-8')])
        if handler.path!=REPORT or handler.command!='POST':
            return handler.reply(404)
        h = handler.headers
        if h.get_all('Origin')!=[origin] or h.get_content_type()!='application/json':
            return handler.reply(403)
        sizes = h.get_all('Content-Length',[])
        if len(sizes)!=1 or not re.fullmatch('[1-9][0-9]{0,2}',sizes[0]) or int(sizes[0])>512:
            return handler.reply(413)
        with self.lock:
            now = monotonic()
            while self.window and self.window[0] <= now-60:
                self.window.popleft()
            if len(self.window)>=240:
                return handler.reply(429)
            self.window.append(now)
        try:
            data = json.loads(handler.rfile.read(int(sizes[0])))
            if (type(data) is not dict or set(data)!={'id','event','page','ms'} or
                not re.fullmatch(r'[0-9a-f]{32}',data['id']) or
                data['page'] not in ('reader','dashboard','map') or type(data['ms']) is not int or
                not 0<=data['ms']<=3600000):
                raise ValueError
            event = data['event']
            service,level = BROWSER[event]
        except (ValueError,KeyError,TypeError,RecursionError):
            return handler.reply(400)
        # Domain-separate anonymous IDs from trusted server and agent records.
        trace = sha256(('browser:'+data['id']).encode()).hexdigest()[:32]
        self.emit(service,event,level,trace=trace,key='browser:'+trace+':'+event,
                  route=data['page'],ms=data['ms'])
        return handler.reply(204)

    def audit(self,user,trace):
        # Audited reads fail closed. Only the numeric local operator and stable
        # record handle are kept. No agent content enters the event store.
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=.35)) as db,db:
            db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (uuid4().hex,time(),trace,'Admin','content_inspected','info',0,200,
                        'operator '+str(user),self.edition,'[]'))

    def query(self,data):
        days,offset,level,view,service,search = filters(data)
        cond = ['at>=?']
        args = [time()-days*86400]
        if level:
            cond.append('level=?')
            args.append(level)
        if service:
            cond.append('service=?')
            args.append(service)
        if view=='incidents':
            cond.append("level!='info'")
        if search:
            cond.append("instr(lower(trace||' '||service||' '||event||' '||route||' '||edition||' '||detail),lower(?))")
            args.append(search)
        where = ' WHERE '+' AND '.join(cond)
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=.35)) as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            counts = dict(db.execute('SELECT level,count(*) FROM events'+where+' GROUP BY level',args))
            if view=='services':
                sql = """SELECT service,count(*) n,max(at) at,sum(level='error') errors,
                    sum(level='warning') warnings,round(avg(ms)) ms FROM events"""+where+' GROUP BY service'
            elif view=='incidents':
                # SQLite takes bare columns from the row with max(at), the latest example.
                sql = """SELECT count(*) n,max(at) at,trace,level,service,event,route,ms,status,edition,detail
                         FROM events"""+where+' GROUP BY service,event,level,route,status'
            else:
                sql = 'SELECT at,trace,level,service,event,route,ms,status,edition,detail FROM events'+where
            rows = [dict(r) for r in db.execute(sql+' ORDER BY at DESC LIMIT ? OFFSET ?',(*args,PAGE+1,offset))]
            for row in rows:
                if 'detail' in row:
                    row['detail'] = steps(row['detail'])
            return dict(rows=rows[:PAGE],more=len(rows)>PAGE,counts=counts,dropped=self.dropped,
                        error=self.error or ('' if self.thread.is_alive() else 'Writer stopped'),
                        pending=self.queue.qsize())
