"""Disposable local OCR search hints. No writes to the archive or to an existing review."""
from contextlib import closing, contextmanager, nullcontext
import json
from pathlib import Path
import re
import select
import sqlite3
import subprocess
import tempfile
import time

import ledger as L
import ocr_worker as worker
import ocr_review


def database():
    return L.STATE / 'scan-search.sqlite3'


def open_index(path=None):
    db=L.connect(database() if path is None else path,'rwc')
    try:
        db.execute('''CREATE TABLE IF NOT EXISTS scan_pages(sha TEXT,version TEXT,page INTEGER,
            payload TEXT,digest TEXT,draft TEXT,PRIMARY KEY(sha,version,page))''')
        db.execute('''CREATE TABLE IF NOT EXISTS scan_jobs(sha TEXT,version TEXT,origin TEXT,
            state TEXT,total INTEGER,note TEXT,created REAL,PRIMARY KEY(sha,version))''')
        return db
    except Exception:
        db.close()
        raise


def installed():
    return worker.PYTHON.is_file() and all(p.is_file() for p in worker.MODELS)


def usable(page):
    assist=page.get('assist',{})
    extra=assist.get('regions',[])
    replaced={r['id'] for r in extra} | set(assist.get('hidden',[]))
    return [line for i,line in enumerate(page['lines'],1)
            if i not in replaced and line['status'] in worker.USABLE and line['text'].strip()]+extra


def search_text(page):
    # Searches cannot join fragments across columns, lines or pages.
    return '\n'.join(' '.join(line['text'].split()) for line in usable(page))


def fingerprint(sha, number, payload):
    return L.sha(L.encode([sha, worker.VERSION, number, payload]).encode())


def result(row):
    L.require(row['version']==worker.VERSION and
              row['digest']==fingerprint(row['sha'],row['page'],row['payload']),
              'Local OCR page changed. Read the original again.')
    page=json.loads(row['payload'])
    L.require(page['version']==worker.VERSION and row['draft']==search_text(page),
              'Local OCR search index changed. Read the original again.')
    return page


def save(db, sha, number, page):
    L.require(page['version']==worker.VERSION, 'Unexpected local OCR recognizer')
    payload=L.encode(page)
    with db:
        db.execute('INSERT OR REPLACE INTO scan_pages VALUES(?,?,?,?,?,?)',
                   (sha,worker.VERSION,number,payload,fingerprint(sha,number,payload),search_text(page)))


def scans(pdf, pages=None):
    """Test each page, including scans beneath a small native header or page number."""
    import pymupdf
    if pages is not None:
        L.require(all(type(n) is int and 1<=n<=len(pdf) for n in pages),'Unknown PDF page')
    for p in pdf:
        n=p.number+1
        if pages is not None and n not in pages:
            continue
        text=p.get_text('text').strip()
        if not text:
            yield n
        elif len(text)<160:
            # Some copiers encode a page as multiple image strips.
            box=p.rect * p.derotation_matrix
            area=sum((pymupdf.Rect(i['bbox']) & box).get_area() for i in p.get_image_info())
            if area >= .4*box.get_area():
                yield n


def scan_pixels(p):
    """Use identical geometry for recognition and checking cached locations."""
    import pymupdf
    scale=3000/max(p.rect.width,p.rect.height)
    return p.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)


@contextmanager
def recognizer(check, *, render_lock=nullcontext()):
    """One local CPU worker per document. Never inherit credentials or a model override."""
    L.require(installed(),'The local Hebrew OCR project or its weights are missing.')
    import os
    env={k:os.environ[k] for k in ('HOME','TMPDIR','PATH','LANG') if k in os.environ}
    for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS',
                'VECLIB_MAXIMUM_THREADS','FLAGS_paddle_num_threads'):
        env[key]='4'
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as log:
        def read(p):
            with render_lock:
                path=Path(tmp)/f'{p.number}.png'
                pixels=scan_pixels(p)
                size=pixels.width,pixels.height
                pixels.save(path)
                del pixels
            child.stdin.write((str(path)+'\n').encode())
            child.stdin.flush()
            deadline=time.monotonic()+300
            while not select.select([child.stdout],[],[],.4)[0]:
                check()
                if time.monotonic()>=deadline:
                    raise TimeoutError('Local OCR page timed out')
            if child.stdout.readline()!=b'done\n':
                log.seek(0)
                raise RuntimeError('Local OCR stopped. '+log.read().decode(errors='replace')[-260:])
            data=path.with_suffix('.json')
            page=L.read(data)
            L.require('error' not in page,page.get('error'))
            L.require((page['width'],page['height'])==size,'Wrong OCR page dimensions')
            page['render_sha256']=L.digest(path)
            path.unlink()
            data.unlink()
            return page
        with subprocess.Popen([worker.PYTHON,'-IB',worker.__file__],env=env,stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=log) as child:
            try:
                yield read
            finally:
                child.stdin.close()
                try:
                    child.wait(2)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def cached(db, sha, n, pdf, render_lock=nullcontext()):
    """A locator is reusable only against the same physical rendering."""
    row=db.execute('SELECT * FROM scan_pages WHERE sha=? AND version=? AND page=?',
                   (sha,worker.VERSION,n)).fetchone()
    if not row:
        return None
    page=result(row)
    with render_lock:
        pix=scan_pixels(pdf[n-1])
        L.require((pix.width,pix.height)==(page['width'],page['height']) and
                  L.sha(pix.tobytes('png'))==page['render_sha256'],'Different scan rendering')
        for line in usable(page):
            x,y,r,b=line['box']
            L.require(0<=x<r<=pix.width and 0<=y<b<=pix.height,'Invalid scan location')
    return page


def lookup(db, sha, n, pdf, render_lock):
    try:
        return cached(db,sha,n,pdf,render_lock)
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,OverflowError):
        return None


# Only the two former application defaults are eligible for local-only reuse.
# Never search arbitrary runs, qualification workspaces or copied paid results.
DEFAULT_INDEX=L.HERE/'state/scan-search.sqlite3'
LEGACY_INDEXES=tuple(L.HERE.parents[1]/'runs'/name/'scan-search.sqlite3'
                     for name in ('municipal_decisions','decision-hebrew'))


def legacy_page(sha, n, pdf, render_lock):
    for path in LEGACY_INDEXES:
        if not path.is_file() or path.resolve()!=path:
            continue
        try:
            with closing(L.connect(path,'ro')) as db:
                page=lookup(db,sha,n,pdf,render_lock)
                if page and 'assist' not in page and 'local_error' not in page:
                    return page
        except (OSError,sqlite3.Error):
            continue


def read_scans(pdf, sha, wanted, *, original, check, progress=None, receive=None,
               render_lock=nullcontext(), index=None):
    """Local only. Readers keep their own snapshots. Each new page commits separately."""
    from contextlib import ExitStack
    index=database() if index is None else index
    with render_lock:
        info=dict(version=worker.VERSION,sha=sha,pages=len(pdf),scans=wanted,processed=[],
                  cached=[],empty=[],errors={})

    def record(n,page,via):
        if receive:
            receive(n,page,via)
        if via!='local':
            info['cached'].append(n)
        info['processed'].append(n)
        if not usable(page):
            info['empty'].append(n)
        if progress:
            progress(info)

    if progress:
        progress(info)
    if not wanted:
        return info
    check()
    # Serve existing hints even on a read-only volume or without a local model.
    if index.is_file():
        with closing(L.connect(index,'ro')) as db:
            ready=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scan_pages'").fetchone()
            for n in wanted if ready else ():
                check()
                page=lookup(db,sha,n,pdf,render_lock)
                if page is not None:
                    record(n,page,'collection')
    missing=sorted(set(wanted)-set(info['processed']))
    if not missing or original is None:
        return info
    path=Path(original).resolve()
    L.require((index!=DEFAULT_INDEX or path.is_relative_to(L.DATA.resolve())) and
              path.stat().st_size<=L.PDF_BYTES and info['pages']<=1500 and L.digest(path)==sha,
              'Original missing, changed or too large for local OCR')
    with L.exclusive(index.resolve().with_name('.scan-ocr.lock'),wait_check=check), \
            closing(open_index(index)) as db, ExitStack() as stack:
        read=None
        for n in missing:
            check()
            # A competing job may have finished while this one was waiting.
            page=lookup(db,sha,n,pdf,render_lock)
            if page is not None:
                record(n,page,'collection')
                continue
            via='desk'
            if index==DEFAULT_INDEX:
                page=legacy_page(sha,n,pdf,render_lock)
            if page is None:
                if not read:
                    if receive and not installed():
                        info['errors'][n]='Local OCR unavailable'
                        continue  # Other pages may still have valid legacy locations.
                    context=recognizer(check,render_lock=render_lock) if receive else recognizer(check)
                    read=stack.enter_context(context)
                try:
                    with render_lock:
                        source=pdf[n-1]
                    page=read(source)
                except ValueError as error:
                    info['errors'][n]=str(error)
                    continue
                via='local'
            check()
            L.require(L.digest(path)==sha,'Original changed during OCR')
            # Paid corrections may arrive outside the local worker lock.
            with db:
                db.execute('BEGIN IMMEDIATE')
                newer=lookup(db,sha,n,pdf,render_lock)
                if newer is not None:
                    page,via=newer,'collection'
                else:
                    save(db,sha,n,page)
            record(n,page,via)
    for key in ('cached','processed','empty'):
        info[key].sort()
    return info


def recover(path, sha, *, pages=None, check=L.running, progress=None):
    """Read an authenticated PDF, preserving each completed page across interruptions."""
    import pymupdf
    path=Path(path).resolve()
    L.require(path.is_relative_to(L.DATA.resolve()) and path.stat().st_size<=L.PDF_BYTES
              and L.digest(path)==sha,'Original missing, changed or too large for local OCR')
    check()
    with pymupdf.open(path,filetype='pdf') as pdf:
        L.require(not pdf.needs_pass and 0<len(pdf)<=1500,'Locked or oversized PDF')
        return read_scans(pdf,sha,list(scans(pdf,pages)),original=path,check=check,progress=progress)


def comparison_views(db,pdf,sha,scans,n,problems,check):
    """Find a few similar printed lines for visual comparison, never as answers."""
    import pymupdf
    # A first-page roster or neighboring signature block often repeats a spelling.
    nearby=sorted((set(scans) & {1,n-1,n+1}) - {n})
    def words(text):
        return set(re.findall(r'[^\W\d_]{2,}',text.casefold()))
    queries={k:[words(s) for s in v['alternatives']] for k,v in problems.items()
             if len(v['alternatives'])>1 and max(map(len,v['alternatives']))<=90}
    if not queries:
        return {}
    matches={}
    for other in nearby:
        row=db.execute('SELECT * FROM scan_pages WHERE sha=? AND version=? AND page=?',
                       (sha,worker.VERSION,other)).fetchone()
        if not row:
            continue
        try:
            page=result(row)
        except ValueError:
            continue
        for line in page['lines']:
            if not line['text'] or len(line['text'])>90:
                continue
            tokens=words(line['text'])
            for k,options in queries.items():
                shared=max((tokens & q for q in options),key=len)
                if len(shared)<2:
                    continue
                score=sum(map(len,shared))/len(tokens)
                if k not in matches or score>matches[k][0]:
                    matches[k]=score,other,line['box'],page['render_sha256']
    images={}
    best=sorted(matches.items(),key=lambda v:-v[1][0])[:4]
    for other in nearby:
        source=None
        for k,(_,num,box,digest) in best:
            if other!=num:
                continue
            if source is None:
                check()
                p=pdf[num-1]
                scale=3000/max(p.rect.width,p.rect.height)
                source=p.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
                if L.sha(source.tobytes('png'))!=digest:
                    break
            rect=pymupdf.IRect(box) & source.irect
            if not rect.is_empty:
                crop=pymupdf.Pixmap(source.colorspace,rect,False)
                crop.copy(source,rect)
                images[k]=crop.tobytes('png')
    return images


def assist(db,path,sha,info,grant,check):
    """Release the local model before remote work. Keep a usable local index on every failure."""
    import pymupdf
    import runs
    with closing(runs.database()) as control, pymupdf.open(path,filetype='pdf') as pdf:
        for n in info['scans']:
            check()
            page=None if n in info['errors'] else result(db.execute(
                'SELECT * FROM scan_pages WHERE sha=? AND version=? AND page=?',
                (sha,worker.VERSION,n)).fetchone())
            if page and 'assist' in page and not page['assist'].get('pending'):
                continue
            original=pdf[n-1]
            scale=3000/max(original.rect.width,original.rect.height)
            pixels=original.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
            png=pixels.tobytes('png')
            if page is None:
                # A page-level local error is equivalent to an empty detector result.
                # The inspector must locate any new regions on the original itself.
                page=dict(version=worker.VERSION,width=pixels.width,height=pixels.height,
                          render_sha256=L.sha(png),lines=[],local_error=True)
            def comparisons(problems):
                return comparison_views(db,pdf,sha,info['scans'],n,problems,check)
            page['assist']=grant.enhance(control,sha,n,png,page,check,comparisons=comparisons)
            check()
            save(db,sha,n,page)
            if page['assist'].get('pending'):
                info['errors'][n]=page['assist']['pending']
                continue
            if n in info['errors']:
                info['errors'].pop(n)
                if not usable(page):
                    info['empty'].append(n)
            elif n in info['empty'] and usable(page):
                info['empty'].remove(n)


def source(ledger, query):
    """Re-resolve every request through the ordinary local original access checks."""
    import reader
    import merge_queue
    L.require(('doc' in query)!=('item' in query),'Choose one document.')
    item=None
    if 'item' in query:
        i=int(query['item'])
        item=L.get(ledger,'items',i)
        L.require(item['step'] in ('merge','done') and
                  ('revision' not in query or item['revision']==int(query['revision'])),
                  'Review changed or unavailable. Reopen the document.')
        if item['step']=='merge':
            _,_,proposal=merge_queue.load(ledger,i)
            L.require(proposal['item']['sha']==item['sha'],'Review original changed.')
        elif item['doc']:
            query={'doc':item['doc']}
        else:
            raise ValueError('Missing approved original.')
    path,sha=reader.load(ledger,query,original=True)
    if item:
        L.require(sha==item['sha'],'Original identity changed.')
    with path.open('rb') as stream:
        L.require(stream.read(5)==b'%PDF-','Local OCR is for PDF scans.')
    return path,sha


def whole_number(term):
    """Allow thousands commas without joining cells, splitting a larger value or rounding a decimal."""
    if not re.fullmatch(r'[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+',term):
        return None
    digits=term.replace(',','')
    grouped=re.sub(r'(?<=\d)(?=(?:\d{3})+$)',',',digits)
    return re.compile(r'(?<!\d)(?<!\d[,.])(?:'+digits+'|'+grouped+r')(?!\d|[,.]\d)')


def scan_pattern(term):
    """Equivalent printed forms for navigation only. Keep order, spelling and year length."""
    number=whole_number(term)
    if number:
        return number,term.replace(',','')
    date=re.fullmatch(r'([0-9]{1,2}) *[./-] *([0-9]{1,2}) *[./-] *([0-9]{2}|[0-9]{4})',term)
    if date:
        day,month,year=date.groups()
        def component(d):
            return '0?'+str(int(d)) if int(d)<10 else d
        sep=r' *[./-] *'
        return re.compile(r'(?<!\d)(?<!\d[./-])'+component(day)+sep+component(month)+sep+year+r'(?!\d|[./-]\d)'),year
    marks=("'׳’‘ʼ",'"״“”','-־–—‐‑−')
    if any(c in term for group in marks for c in group):
        forms={c:'['+re.escape(group)+']' for group in marks for c in group}
        term=re.sub(' *['+re.escape(marks[-1])+'] *','-',term)
        forms['-']=' *'+forms['-']+' *'
        anchor=max(re.findall(r'\w+',term),key=len,default='')
        return re.compile(''.join(forms.get(c,re.escape(c)) for c in term),re.IGNORECASE),anchor
    return None,term


def scan_filter(db, term):
    pattern,anchor=scan_pattern(term)
    if not pattern:
        return 'instr(lower(draft),lower(?))',term
    db.create_function('scan_match',1,lambda text:int(bool(pattern.search(text))),deterministic=True)
    return "instr(lower(replace(draft,',','')),lower(?)) AND scan_match(draft)",anchor


def match_pages(db, sha, term):
    match,arg=scan_filter(db,term)
    return [r[0] for r in db.execute(f"""SELECT page FROM scan_pages
        WHERE sha=? AND version=? AND draft!='' AND {match} ORDER BY page""",
        (sha, worker.VERSION, arg))]


def status(ledger, query):
    path,sha=source(ledger,query)
    term=' '.join(query.get('q','').split())
    L.require(len(term)<=180,'Shorten the search term.')
    out=dict(available=installed(),state='idle',processed=0,total=0,hits=[],note='',sha=sha,
             fieldSearch=True)
    control=L.STATE/'runs.sqlite3'
    if control.is_file():
        with closing(L.connect(control,'ro')) as runs:
            if runs.execute("SELECT 1 FROM sqlite_master WHERE name='scan_calls'").fetchone():
                out['api']=ocr_review.totals(runs,sha)
                out['manual']=ocr_review.totals(runs,sha,manual=True)
    if not database().is_file():
        return out
    with closing(L.connect(database(),'ro')) as db:
        job=db.execute('SELECT * FROM scan_jobs WHERE sha=? AND version=?',(sha,worker.VERSION)).fetchone()
        if job:
            out.update(state=job['state'],note=job['note'],total=job['total'])
        out.update(dict(db.execute("""SELECT count(*) processed,
            count(json_extract(payload,'$.assist'))-count(json_extract(payload,'$.assist.pending')) assisted,
            count(json_extract(payload,'$.local_error')) localErrors,
            coalesce(sum(json_array_length(payload,'$.assist.regions')),0) additions,
            coalesce(sum(json_array_length(payload,'$.assist.hidden')),0) suppressed,
            coalesce(sum(json_extract(payload,'$.assist.withheld')),0) withheld,
            coalesce(sum(json_extract(payload,'$.assist.incomplete')),0) incomplete
            FROM scan_pages WHERE sha=? AND version=? AND json_valid(payload)""",
            (sha,worker.VERSION)).fetchone()))
        hits=out['hits']=match_pages(db,sha,term)
        if not hits or 'page' not in query:
            return out
        n=int(query['page']) or hits[0]
        L.require(n in hits,'No scan match on that page.')
        page=result(db.execute('SELECT * FROM scan_pages WHERE sha=? AND version=? AND page=?',
                               (sha,worker.VERSION,n)).fetchone())
    import large_pdf as review_source
    # Always display the original pixels, never a rebuilt document or inferred table.
    item=dict(path=str(path),sha=sha)
    doc=dict(extension='.pdf',sections={})
    total=review_source.prepare(item,doc,total=-1)['pages']
    view=review_source.prepare(item,doc,total,[n])['images'][0]
    pattern,_=scan_pattern(term)
    boxes=[]
    for v in usable(page):
        text=' '.join(v['text'].split())
        if term and (pattern.search(text) if pattern else term.lower() in text.lower()) and v['box'] not in boxes:
            boxes.append(v['box'])
    L.require(not term or boxes,'Local index changed. Check the original.')
    L.require(source(ledger,query)==(path,sha),'Review changed during inspection.')
    return dict(out,page=n,image=view,width=page['width'],height=page['height'],boxes=boxes)


class Indexer:
    """A single optional local worker. Staged/approved jobs survive a Desk restart."""
    def __init__(self):
        import threading
        self.wake=threading.Event()
        self.stop=threading.Event()
        self.guard=threading.Lock()
        self.serial=threading.Lock()
        self.grants={}
        self.active_limit=0
        self.thread=threading.Thread(target=self.loop,name='desk-ocr',daemon=True)

    def start(self):
        if database().exists():
            self.wake.set()
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join(4)
        with self.guard:
            self.grants.clear()

    def reserved(self):
        with self.guard:
            return self.active_limit+sum(g.cents for g in self.grants.values())

    def submit(self, ledger, query, grant=None):
        L.running()
        L.require(installed(),'Install the local Hebrew OCR project and weights first.')
        _,sha=source(ledger,query)
        # An approved copy may replace a pending item. Recheck its hash and
        # visibility on dispatch instead of persisting a filesystem address.
        origin={key:query[key] for key in ('item','doc') if key in query}
        if grant:
            L.require(query.get('sha')==sha,'Original changed. Reopen the document.')
            origin['paidOcr']=True
        with self.guard,closing(open_index()) as db, db:
            change=db.execute("""INSERT INTO scan_jobs VALUES(?,?,?,'queued',0,'',?)
                ON CONFLICT(sha,version) DO UPDATE SET origin=excluded.origin,
                state='queued',note='',created=excluded.created
                WHERE state IN ('failed','partial') OR (state='finished' AND ?)""",
                (sha,worker.VERSION,L.encode(origin),time.time(),bool(grant)))
            if grant:
                L.require(change.rowcount,'An OCR request for this document is already in progress.')
                db.commit()
                self.grants[sha]=grant
        self.wake.set()
        return dict(ok=True)

    def loop(self):
        while not self.stop.is_set():
            self.wake.wait()
            self.wake.clear()
            if self.stop.is_set():
                return
            try:
                with closing(open_index()) as db:
                    while not self.stop.is_set():
                        with self.serial:
                            job=db.execute("""SELECT * FROM scan_jobs WHERE version=?
                                AND state IN ('queued','running') ORDER BY created LIMIT 1""",(worker.VERSION,)).fetchone()
                            if not job:
                                break
                            try:
                                self.execute(db,job)
                            finally:
                                with self.guard:
                                    self.active_limit=0
            except (OSError,sqlite3.Error) as error:
                print('Local scan index unavailable',error,flush=True)

    def collection(self,ledger,item,sha,grant):
        # Serialize with manual work. The run owns its key, cancellation flag and
        # budget until this step finishes. No detached spending after a stop.
        while not self.serial.acquire(timeout=.5):
            L.running()
        try:
            L.running()
            origin=dict(item=item,paidOcr=True)
            L.require(source(ledger,origin)[1]==sha,'Original changed before OCR.')
            with closing(open_index()) as db:
                with self.guard,db:
                    L.require(sha not in self.grants,'Manual OCR already queued.')
                    db.execute("INSERT OR REPLACE INTO scan_jobs VALUES(?,?,?,'running',0,'',?)",
                               (sha,worker.VERSION,L.encode(origin),time.time()))
                job=db.execute("SELECT * FROM scan_jobs WHERE sha=? AND version=?",(sha,worker.VERSION)).fetchone()
                return self.execute(db,job,grant)
        finally:
            self.serial.release()

    def execute(self,db,job,grant=None):
        sha=job['sha']
        origin=json.loads(job['origin'])
        if not grant:
            with self.guard:
                grant=self.grants.pop(sha,None)
                self.active_limit=grant.cents if grant else 0
        def update(state,note='',total=0):
            with db:
                db.execute('UPDATE scan_jobs SET state=?,note=?,total=? WHERE sha=? AND version=?',
                           (state,note[:330],total,sha,worker.VERSION))
        def check():
            L.require(not self.stop.is_set(),'Local reading interrupted.')
            L.running()
        def progress(info):
            update('running',total=len(info['scans']))
        def check_source():
            check()
            with closing(L.ledger('ro')) as ledger:
                L.require(source(ledger,origin)==(path,sha) and L.digest(path)==sha,
                          'Review or scan changed. Reopen the original.')
        total=0
        try:
            with closing(L.ledger('ro')) as ledger:
                path,current=source(ledger,origin)
            L.require(current==sha,'Original changed before local OCR.')
            info=recover(path,sha,check=check,progress=progress)
            total=len(info['scans'])
            if origin.get('paidOcr') and total:
                L.require(grant,'Paid OCR was interrupted. Reauthorize to continue from saved readings.')
                update('running','Checking scans with Terra Low.',total)
                assist(db,path,sha,info,grant,check_source)
            errors=info['errors']
            note='No scanned pages detected.' if not info['scans'] else ''
            if errors:
                note=f'{len(errors)} pages failed. '+next(iter(errors.values()))
            elif info['empty']:
                note=f"{len(info['empty'])} pages had no readable lines."
            state='partial' if errors else 'finished'
        except Exception as error:
            state='queued' if self.stop.is_set() else 'partial' if total else 'failed'
            note=str(error)
        update(state,note,total)
        return dict(state=state,note=note,pages=total)
