"""Classification for collection runs and individually selected originals."""
from contextlib import closing
import json
import threading
import time

import api_plan
import attribution
import reclassify
import collect
import ledger as L
import process
import reader
import review
import review_model as model
import review_source
import sections
import second_read

SCHEMA="""
CREATE TABLE IF NOT EXISTS section_reviews(
 job INTEGER,step TEXT,digest TEXT,answer TEXT,receipt TEXT,PRIMARY KEY(job,step));
CREATE TABLE IF NOT EXISTS verification_jobs(
 id INTEGER PRIMARY KEY,batch INTEGER,item INTEGER,revision INTEGER,city TEXT,
 status TEXT,message TEXT,updated REAL);
CREATE TABLE IF NOT EXISTS verification_calls(
 job INTEGER,step TEXT,at REAL,inputs INTEGER,outputs INTEGER,PRIMARY KEY(job,step));
"""

def status(db):
    jobs=[dict(r) for r in db.execute("""SELECT j.id,j.batch,j.item,j.revision,j.city,j.status,j.message,j.updated,j.model,j.effort,j.run,j.comparison,count(c.step) calls,coalesce(sum(inputs),0) inputs,
        coalesce(sum(outputs),0) outputs,count(c.step)-count(inputs) pending FROM verification_jobs j
        LEFT JOIN verification_calls c ON j.id=c.job WHERE batch IN
        (SELECT DISTINCT batch FROM verification_jobs ORDER BY batch DESC LIMIT 5)
        GROUP BY j.id ORDER BY j.batch DESC,j.id""")]
    return dict(jobs=jobs,model=model.MODEL,effort=model.EFFORT,options=model.OPTIONS,efforts=model.EFFORTS)

def set_status(db,j,state,message):
    with db:
        db.execute('UPDATE verification_jobs SET status=?,message=?,updated=? WHERE id=?',
                   (state,message[:400],time.time(),j))

def interrupted(control,run):
    """Only the most recent unfinished classification may resume, in its own run."""
    job=control.execute('SELECT * FROM verification_jobs WHERE run=? ORDER BY id DESC LIMIT 1',(run,)).fetchone()
    if not job or job['status']!='interrupted':
        return None
    calls=control.execute('SELECT step FROM verification_calls WHERE job=? ORDER BY rowid',(job['id'],)).fetchall()
    saved={r[0] for r in control.execute('SELECT step FROM section_reviews WHERE job=?',(job['id'],))}
    # Retry attempts have separate usage rows. Only the original logical step
    # gets a response, and only when no previous response was received.
    missing={r[0].split(' / retry ')[0] for r in calls}-saved
    retry=f"{job['id']}/{len(calls)}" if missing else ''
    return dict(id=job['id'],item=job['item'],saved=len(saved),retry=retry,
                retryCents=model.OPTIONS[job['model']]['cents']//4 if missing else 0)

def resume_job(db,control,job,item,spec):
    """Bind progress to the same original and the judgments committed by this job."""
    history=review.record(db,item['id']) if not item['doc'] and not spec.get('reviewFile',{}).get('reclassify') else {}
    L.require(job['status']=='interrupted' and job['item']==item['id'] and job['city']==item['city']
              and job['model']==spec['classModel'] and job['effort']==spec['classEffort']
              and job['revision']+len(history)==item['revision'],
              'Review or document revision changed. Inspect this file before starting a new review.')
    replies=control.execute('SELECT step,digest,receipt FROM section_reviews WHERE job=? ORDER BY rowid',
                            (job['id'],)).fetchall()
    L.require(all(r['digest']==item['sha'] for r in replies),'Original changed since the saved response.')
    calls=[r[0] for r in control.execute("""SELECT step FROM verification_calls
             WHERE job=? AND instr(step,' / retry ')=0 ORDER BY rowid""",(job['id'],))]
    # Calls are sequential. At most the final call can lack a reply. Do not
    # dispatch a new step when a receipt is orphaned or the section order changed.
    L.require([r['step'] for r in replies]==calls[:len(replies)] and len(replies)<=len(calls)<=len(replies)+1
              and len(calls)<=4*job['units'],'Incomplete review journal. Check the saved calls before retrying.')
    for step,entry in history.items():
        receipts=[json.loads(r['receipt']) for r in replies if r['step'].split()[0]==step]
        committed=entry['body']
        L.require(receipts and committed['sha256']==item['sha'] and entry['agent']==actor(item['id'],step,job)
                  and receipts==[p['receipt'] for p in committed.get('sections',[committed])],
                  'Another review changed this document. Inspect its history before continuing.')
    # The original job owns both its paid calls and its reservation. Do not
    # create a second job or count a restored response as a new API call.
    control.execute("UPDATE verification_jobs SET status='working',message='Checking saved responses',updated=? WHERE id=?",
                    (time.time(),job['id']))
    return dict(job,revision=item['revision'],pendingSteps=[s for s in calls if s.split()[0] not in history])

def restored_response(control,job,item,step,body):
    row=control.execute("""SELECT s.*,c.inputs,c.outputs FROM section_reviews s JOIN verification_calls c
        ON c.job=s.job AND (c.step=s.step OR instr(c.step,s.step||' / retry ')=1)
        WHERE s.job=? AND s.step=? ORDER BY c.rowid DESC LIMIT 1""",(job['id'],step)).fetchone()
    if not row:
        return None
    receipt=json.loads(row['receipt'])
    name=body['model']
    L.require(row['digest']==item['sha'] and receipt.get('request_sha256')==L.sha(L.encode(body).encode())
              and receipt.get('model') in (name,name+'-'+model.SNAPSHOTS[name])
              and receipt.get('effort')==body['reasoning']['effort'] and receipt.get('response_id')
              and (receipt.get('input_tokens'),receipt.get('output_tokens'))==(row['inputs'],row['outputs'])
              and row['inputs'] is not None and row['outputs'] is not None
              and receipt.get('rendered_pages')==sum(c['type']=='input_image' for c in body['input'][0]['content']),
              'Saved response does not match this request. No paid retry. Inspect the source and start a new review if needed.')
    return json.loads(row['answer']),receipt

def actor(i,step,settings):
    role='independent' if step=='proof' else step
    return f"responses-{settings['model']}-{settings['effort']}-{i}-{role}"

def check_item(db,arc,ident,revision,settings):
    item=L.get(db,'items',ident)
    L.require(item['revision']==revision and item['step'] in review.STEPS and item['extraction']
              and not item['doc'] and reader.visible(arc,item) and
              (not item['owner'] or item['expires']<time.time()),'Document changed, protected or already claimed. Refresh Documents.')
    history=review.record(db,ident)
    if history:
        prior=next(iter(history.values()))['body'].get('receipt',{})
        L.require(all(x['agent']==actor(ident,s,settings) and x['body'].get('receipt',{}).get('model')
                  for s,x in history.items()),
                  f"Document #{ident} needs its original reviewer settings: {prior.get('model','manual')} {prior.get('effort','')}.")
    return item

def run_file(db,control,job,key,until):
    ident=job['item']
    spec=json.loads(control.execute('SELECT spec FROM runs WHERE id=?',(job['run'],)).fetchone()[0]) if job['run'] else {}
    hold=spec.get('reviewBeforeMerge',False) if job['run'] else bool(job['hold'])
    recovering='pendingSteps' in job.keys()
    item=L.get(db,'items',ident)
    pinned=spec.get('reviewFile',{})
    evidence=attribution.publisher(db,item)
    # Keep the original request contract for jobs interrupted before the
    # publisher evidence change. Saved replies must pass the same hash check.
    legacy=recovering and control.execute("""SELECT 1 FROM section_reviews WHERE job=?
        AND json_extract(receipt,'$.sourceContract') IS NULL""",(job['id'],)).fetchone()
    if legacy:
        evidence=None
    def ask(step,body):
        L.running()
        api_plan.check_expiry(until)
        body=attribution.attach(body,step,evidence,pinned.get('focus'))
        saved=None
        if recovering and job['pendingSteps']:
            L.require(job['pendingSteps'].pop(0)==step,'Review step changed. No paid retry. Inspect the saved review.')
            saved=restored_response(control,job,item,step,body)
        message=('Checking saved response · ' if saved else '')+step
        set_status(control,job['id'],'working',message)
        with control:
            if job['run']:
                control.execute("UPDATE runs SET message=?,updated=? WHERE id=? AND status='running'",
                                (f"Classification #{ident} · {message}",time.time(),job['run']))
            if saved:
                control.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                                (job['run'],time.time(),'Reused saved response',f'#{ident} · {step}'))
                return saved
            # Never exceed the amount reserved before dispatch, even on malformed inputs.
            calls=[r[0] for r in control.execute('SELECT step FROM verification_calls WHERE job=?',(job['id'],))]
            attempt=step
            if step in calls:
                L.require(recovering and job.get('retry')==f"{job['id']}/{len(calls)}",
                          'No usable response. Confirm a paid retry before continuing.')
                attempt=f'{step} / retry {len(calls)}'
            else:
                L.require(sum(' / retry ' not in s for s in calls)<(1 if job['comparison'] else 4)*job['units'],
                          'Classification reservation exhausted.')
            control.execute('INSERT INTO verification_calls VALUES(?,?,?,NULL,NULL)',(job['id'],attempt,time.time()))
        def usage(inputs,outputs):
            with control:
                control.execute('UPDATE verification_calls SET inputs=?,outputs=? WHERE job=? AND step=?',
                                (inputs,outputs,job['id'],attempt))
        response,receipt=model.call(body,key,usage)
        receipt=dict(receipt,sourceContract=2,attribution=evidence)
        with control:
            control.execute('INSERT INTO section_reviews VALUES(?,?,?,?,?)',
                            (job['id'],step,item['sha'],L.encode(response),L.encode(receipt)))
        L.running()
        return response,receipt

    if job['comparison']:
        return second_read.run(db,control,job,ask)
    if pinned.get('reclassify'):
        L.require(hold and reclassify.plan(db,item,pinned)==pinned,'Reclassification selection changed.')
        return reclassify.run(db,item,job,pinned,lambda trial:
                              classify_original(trial,control,job,ask,spec,True,until))
    return classify_original(db,control,job,ask,spec,hold,until)

def classify_original(db,control,job,ask,spec,hold,until):
    ident=job['item']
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        item=L.get(db,'items',ident)
        if item['doc'] and job['run']:
            try:
                return sections.enrich(db,arc,item,job,ask,spec.get('completeArchive',False),hold,
                                       spec.get('reviewFile',{}).get('reclassify',False))
            except sections.archive.Unresolved as exc:
                with L.worker_write(db):
                    L.problem(db,item['city'],'item',ident,'Classification',str(exc))
                return 'held',str(exc)
        item=check_item(db,arc,ident,job['revision'],job)
    process.capture(db,item)
    doc=process.candidate(item)
    parts=sections.split(doc) if job['run'] and job['units']>1 else []
    L.require(len(parts)<=job['units'],'Source size changed. Preview again.')
    original=None if parts else review_source.prepare(item,doc)
    ask.settings=job
    revision=item['revision']
    for _ in range(4):
        L.running()
        api_plan.check_expiry(until)
        current=L.get(db,'items',ident)
        step=current['step']
        agent=actor(ident,step,job)
        L.require(current['revision']==revision and current['extraction']==item['extraction']
                  and current['sha']==item['sha'] and step in review.STEPS,'Review changed. Refresh Documents.')
        set_status(control,job['id'],'working',step)
        if job['run']:
            with control:
                control.execute("UPDATE runs SET message=?,updated=? WHERE id=? AND status='running'",
                                (f"Classification #{ident} · {step}",time.time(),job['run']))
        with L.worker_write(db):
            latest=L.get(db,'items',ident)
            L.require(latest['revision']==revision and (not latest['owner'] or latest['expires']<time.time()),
                      'Another reviewer already claimed or changed the document.')
            packet=review.take(db,agent,step,ident)
        try:
            L.require(packet['sha256']==item['sha'] and L.get(db,'items',ident)['revision']==revision,
                      'Source changed before review.')
            if parts:
                answer=sections.full(item,doc,parts,packet,ask)
            else:
                body=model.request_body(packet,item['city'],doc,original,job['model'],job['effort'])
                response,receipt=ask(step,body)
                answer=model.submission(packet,response,doc,receipt)
            checkpoint=dict(run=job['run'],job=job['id']) if hold else None
            result=collect.submit_review(db,agent,answer,checkpoint=checkpoint)
        finally:
            with db:
                db.execute('UPDATE items SET owner=NULL,expires=NULL WHERE id=? AND owner=? AND revision=?',
                           (ident,agent,revision))
        if result['stage'] in ('held','stored','staged'):
            return result['stage'],result['detail']
        revision+=1
    raise ValueError('Review unresolved. Inspect the frozen judgments.')

def enqueue(control,run,item,spec,units=1):
    # The scheduler holds its lock through creation of this durable reservation.
    ident=control.execute("""INSERT INTO verification_jobs(batch,item,revision,city,status,message,updated,model,effort,run)
        VALUES(NULL,?,?,?,'working','Preparing original',?,?,?,?)""",
        (item['id'],item['revision'],item['city'],time.time(),spec['classModel'],spec['classEffort'],run)).lastrowid
    control.execute("UPDATE verification_jobs SET units=?,batch=(SELECT min(id) FROM verification_jobs WHERE run=?) WHERE id=?",
                    (units,run,ident))
    return control.execute('SELECT * FROM verification_jobs WHERE id=?',(ident,)).fetchone()

def classify(db,control,job,key,until):
    try:
        stage,msg=run_file(db,control,job,key,until)
        set_status(control,job['id'],stage,msg)
        result=dict(classified=stage in ('stored','enriched','staged'),stage=stage,detail=msg,model=job['model'],effort=job['effort'])
        if stage=='stored':
            result.update(readback=True,document_id=L.get(db,'items',job['item'])['doc'])
        return result
    except Exception as exc:
        flag=L.cancelled.get()
        stopped=L.paused() or (flag and flag.is_set())
        set_status(control,job['id'],'interrupted' if stopped else 'needs review',str(exc))
        if not stopped:
            with db:
                L.problem(db,job['city'],'item',job['item'],'Classification',str(exc))
        raise

class Verifier:
    """One bounded queue. Only the launching request supplies a credential."""
    def __init__(self,database):
        self.database=database
        self.cancel=threading.Event()
        self.thread=None
        self.reserve=0
        with closing(database()) as db,db:
            db.executescript(SCHEMA)
            # Jobs created before model selection always ran on GPT-5.4 high.
            columns={r[1] for r in db.execute('PRAGMA table_info(verification_jobs)')}
            for column,default in [('model','gpt-5.4'),('effort','high')]:
                if column not in columns:
                    db.execute(f"ALTER TABLE verification_jobs ADD COLUMN {column} TEXT NOT NULL DEFAULT '{default}'")
            for field in ('comparison','comparison_result'):
                if field not in columns:
                    db.execute(f'ALTER TABLE verification_jobs ADD COLUMN {field} TEXT')
            db.execute('CREATE INDEX IF NOT EXISTS compare_item ON verification_jobs(item,comparison)')
            if 'hold' not in columns:
                db.execute('ALTER TABLE verification_jobs ADD COLUMN hold INTEGER NOT NULL DEFAULT 0')
            if 'units' not in columns:
                db.execute('ALTER TABLE verification_jobs ADD COLUMN units INTEGER NOT NULL DEFAULT 1')
            if 'run' not in columns:
                db.execute('ALTER TABLE verification_jobs ADD COLUMN run INTEGER')
            db.execute('CREATE INDEX IF NOT EXISTS classified_run ON verification_jobs(run,item)')
            db.execute("""UPDATE verification_jobs SET status='interrupted',message='Desk restarted. Check item and usage before another review.'
                          WHERE status IN ('queued','working')""")

    def busy(self):
        return self.thread and self.thread.is_alive()

    def start(self,db,control,body,pending):
        L.running()
        L.require(not self.busy(),'Wait for the current verification batch to finish.')
        items=body.get('items')
        L.require(isinstance(items,list) and 1<=len(items)<=25 and all(
            isinstance(x,dict) and type(x.get('id')) is int and type(x.get('revision')) is int for x in items)
            and len({x['id'] for x in items})==len(items),'Choose 1–25 distinct unclaimed documents.')
        compare=body.get('compare',False)
        L.require(type(compare) is bool,'Invalid comparison mode.')
        hold=body.get('reviewBeforeMerge',False)
        L.require(not compare or hold is True,'Comparisons must never merge records.')
        L.require(type(hold) is bool and body.get('shareOriginals') is True and body.get('allowStore') is (not hold) and
                  isinstance(body.get('model'),str) and body['model'] in model.OPTIONS and body.get('effort') in model.EFFORTS,
                  'Confirm the model, sharing public originals and importing verified records.')
        until=body.get('grantUntil')
        api_plan.check_expiry(until)
        units=second_read.cost(db,items) if compare else [1]*len(items)
        amount=sum(units)*model.OPTIONS[body['model']]['cents']//(4 if compare else 1)
        L.require(body.get('limitCents')==amount,'Review reservation changed. Confirm again.')
        L.require(type(body.get('availableCents')) is int and body['availableCents']>=pending+amount,
                  'Include enough for pending API work and the selected verification batch.')
        key=api_plan.authorize(body,pending+amount)
        batch=None
        with closing(L.connect(L.ARCHIVE,'ro')) as arc, control:
            for entry,count in zip(items,units,strict=True):
                item=L.get(db,'items',entry['id']) if compare else check_item(db,arc,entry['id'],entry['revision'],body)
                j=control.execute("""INSERT INTO verification_jobs(batch,item,revision,city,status,message,updated,model,effort)
                      VALUES(?,?,?,?,'queued','Waiting for source review',?,?,?)""",
                      (batch,item['id'],item['revision'],item['city'],time.time(),body['model'],body['effort'])).lastrowid
                control.execute('UPDATE verification_jobs SET hold=?,comparison=?,units=? WHERE id=?',
                                (int(hold),entry['signature'] if compare else None,count,j))
                if batch is None:
                    batch=j
                    control.execute('UPDATE verification_jobs SET batch=? WHERE id=?',(batch,j))
        self.reserve=amount
        self.cancel.clear()
        self.thread=threading.Thread(target=self.work,args=(batch,key,until),daemon=True,name='document-verification')
        self.thread.start()
        return dict(batch=batch,reserve=amount)

    def work(self,batch,key,until):
        token=L.cancelled.set(self.cancel)
        try:
            with closing(self.database()) as control,closing(L.ledger()) as db:
                jobs=control.execute('SELECT * FROM verification_jobs WHERE batch=? ORDER BY id',(batch,)).fetchall()
                for job in jobs:
                    if self.cancel.is_set() or L.paused():
                        break
                    set_status(control,job['id'],'working','Preparing original')
                    try:
                        with L.desk_slot():
                            stage,msg=run_file(db,control,job,key,until)
                        set_status(control,job['id'],stage,msg)
                    except Exception as exc:
                        cancelled=self.cancel.is_set() or L.paused()
                        set_status(control,job['id'],'interrupted' if cancelled else 'needs review',str(exc) or 'Review failed')
                        # Stop on a request failure rather than spending more across the selection.
                        if cancelled or control.execute('SELECT 1 FROM verification_calls WHERE job=?',(job['id'],)).fetchone():
                            break
                with control:
                    control.execute("""UPDATE verification_jobs SET status='interrupted',
                        message='Batch stopped before this document. No call made.' WHERE batch=? AND status='queued'""",(batch,))
        finally:
            self.reserve=0
            L.cancelled.reset(token)
