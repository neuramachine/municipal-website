"""Local, persistent run controls. Bounded parallel work with one active run per municipality."""
from contextlib import closing
import json
from datetime import date
import shutil
import sqlite3
import threading
import time

import api_plan
import archive_review
import merge_queue
import codex_plan
import collect
import console_log
import intake
import ledger as L
import scope
import verification
import review
import reader
import reclassify

MAX_WORKERS = 8
DEFAULT_WORKERS = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS desk_settings(name TEXT PRIMARY KEY,value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
 id INTEGER PRIMARY KEY,city TEXT NOT NULL,spec TEXT NOT NULL,status TEXT NOT NULL,
 created REAL,updated REAL,due REAL,pass INTEGER DEFAULT 1,plan TEXT,message TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON runs(city)
 WHERE status IN ('queued','running','waiting','pausing','stopping');
CREATE TABLE IF NOT EXISTS batches(run INTEGER PRIMARY KEY,batch INTEGER);
CREATE INDEX IF NOT EXISTS batch_group ON batches(batch);
CREATE TABLE IF NOT EXISTS api_usage(run INTEGER PRIMARY KEY,input_tokens INTEGER,output_tokens INTEGER);
INSERT OR IGNORE INTO api_usage SELECT id,json_extract(plan,'$.input_tokens'),json_extract(plan,'$.output_tokens')
    FROM runs WHERE json_extract(plan,'$.provider')='responses' AND json_extract(plan,'$.input_tokens') IS NOT NULL;
CREATE TABLE IF NOT EXISTS extra_usage(run INTEGER PRIMARY KEY,input_tokens INTEGER,output_tokens INTEGER);
CREATE VIEW IF NOT EXISTS usage_totals AS
 SELECT run,sum(input_tokens) input_tokens,sum(output_tokens) output_tokens,count(*) calls
 FROM (SELECT * FROM api_usage UNION ALL SELECT * FROM extra_usage) GROUP BY run;
CREATE TABLE IF NOT EXISTS steps(
 id INTEGER PRIMARY KEY,run INTEGER,pass INTEGER,at REAL,lane TEXT,ref INTEGER,
 label TEXT,status TEXT,detail TEXT);
CREATE INDEX IF NOT EXISTS by_run ON steps(run,pass);
"""

def database():
    return L.connect(L.STATE/'runs.sqlite3','rwc')

def log(db,job,lane,ref,label,status,detail):
    return db.execute("""INSERT INTO steps(run,pass,at,lane,ref,label,status,detail)
            VALUES(?,?,?,?,?,?,?,?)""",(job['id'],job['pass'],time.time(),lane,ref,label,status,L.encode(detail))).lastrowid

def set_state(db,ident,status,message,due=0):
    db.execute('UPDATE runs SET status=?,message=?,updated=?,due=? WHERE id=?',
               (status,message,time.time(),due,ident))

def pause_key():
    return L.sha(L.encode([(p.name,p.stat().st_mtime_ns,L.digest(p)) for p in L.STOPS if p.is_file()]).encode())

def enable(key,ledger):
    # Only an explicit, fresh confirmation can retire an archive checkpoint stop.
    L.require(L.paused() and key==pause_key(),'Pause state changed. Refresh the desk.')
    checkpoint = ledger.execute("SELECT value FROM meta WHERE key='checkpoint'").fetchone()[0]
    paths = [p for p in L.STOPS if p.exists()]
    for p in paths:
        L.require(p.is_file() and not p.is_symlink() and (
            (p.name=='PAUSE' and p.stat().st_size==0) or
            (p.name=='STOP' and p.read_text().strip()==f'Paused by user after checkpoint {checkpoint}.')),
            'Unrecognized stop marker. Keep collection paused and check the archive operator notes.')
    dest = L.STATE/'past-pauses'
    dest.mkdir(exist_ok=True)
    L.require(key==pause_key(),'Pause state changed. Refresh the desk.')
    for p in paths:
        p.rename(dest/(p.name+'-'+str(time.time_ns())))

def class_reserve(spec):
    if 'classify' not in spec.get('lanes',[]):
        return 0
    return verification.model.OPTIONS[spec['classModel']]['cents']

def pipeline_next(db,ledger,job):
    # Durable continuation across worker rotation, reloads and pauses. Already
    # attempted paid reviews are never replayed, including after a lost response.
    spec=job['spec']
    if not class_reserve(spec):
        return None
    # No other source is started while this municipality has a continuation.
    # A completed classification (including a hold) ends the chain.
    row=db.execute("""SELECT lane,status,ref,json_extract(detail,'$.item') item,json_extract(detail,'$.same_bytes') duplicate FROM steps
        WHERE run=? AND lane IN ('file','process','classify') AND status!='interrupted'
        ORDER BY id DESC LIMIT 1""",(job['id'],)).fetchone()
    if not row or row['status']!='ok' or row['lane']=='classify':
        return None
    ref=row['item'] if row['lane']=='file' else row['ref']
    if not ref and spec.get('sectional') and row['lane']=='file':
        ref=row['duplicate']
    if not ref or db.execute("""SELECT 1 FROM verification_jobs j
             WHERE run=? AND item=? AND EXISTS(SELECT 1 FROM verification_calls c WHERE c.job=j.id)""",
             (job['id'],ref)).fetchone():
        return None
    item=L.get(ledger,'items',ref)
    if item['city']!=spec['city'] or item['owner'] and item['expires']>time.time():
        return None
    if item['step'] in ('done','recover') and spec.get('sectional') and verification.sections.units(item,spec.get('completeArchive')):
        return 'classify',ref
    if row['duplicate'] and not spec.get('completeArchive'):
        return None
    if item['step']=='initial':
        return 'classify',ref
    if (item['step']=='process' or item['step']=='text_check' and row['lane']=='file' and spec.get('completeArchive')) and 'process' in spec['lanes']:
        return 'process',ref
    return None

def class_usage(db,*,batch=None,run=None):
    spent=held=inputs=outputs=0
    for j in db.execute("""SELECT j.model,j.status,j.units,count(c.step)-count(c.inputs) missing,
         count(c.step) FILTER(WHERE instr(c.step,' / retry ')=0) started,
         coalesce(sum(c.inputs),0) i,coalesce(sum(c.outputs),0) o FROM verification_jobs j
         JOIN batches b ON b.run=j.run LEFT JOIN verification_calls c ON c.job=j.id
         WHERE """+("b.batch=?" if batch else "j.run=?")+" GROUP BY j.id",(batch or run,)):
        rate=verification.model.OPTIONS[j['model']]
        cost=j['i']*round(rate['input']*1000)+j['o']*round(rate['output']*1000)
        inputs+=j['i']
        outputs+=j['o']
        spent+=cost
        # Count every unreported attempt, even after a retry. Reported calls
        # are already in spend. Only unstarted steps need another reservation.
        remaining=4*j['units']-j['started'] if j['status']=='working' else 0
        held+=(j['missing']+max(0,remaining))*rate['cents']*10_000_000//4
    return spent,held,inputs,outputs

def batch_budget(db,batch):
    """Account for all members, even outside the history page. Use integer nanodollars."""
    spent=held=0
    limit=None
    editable=False
    for r in db.execute("""SELECT r.status,r.spec,a.input_tokens ai,a.output_tokens ao,
        e.input_tokens ei,e.output_tokens eo,
        EXISTS(SELECT 1 FROM steps WHERE run=r.id AND lane='codex') planning,
        EXISTS(SELECT 1 FROM steps WHERE run=r.id AND lane='investigate') investigating
        FROM batches b JOIN runs r ON r.id=b.run LEFT JOIN api_usage a ON a.run=r.id
        LEFT JOIN extra_usage e ON e.run=r.id WHERE b.batch=?""",(batch,)):
        spec=json.loads(r['spec'])
        if spec.get('provider')!='responses' and not class_reserve(spec):
            return None
        limit=spec.get('budgetCents')
        editable |= r['status'] in ('queued','running','waiting','paused','pausing')
        if spec.get('provider')!='responses':
            continue
        for name,i,o,started in [('model','ai','ao','planning'),('investigator','ei','eo','investigating')]:
            if not spec.get(name):
                continue
            price_in,price_out,reserve=api_plan.RATES[spec[name]]
            if r[i] is not None:
                spent+=r[i]*round(price_in*1000)+r[o]*round(price_out*1000)
            elif r[started]:
                # An unreported or in-flight call may still incur the full cost.
                held+=reserve*10_000_000
    if limit is None:
        return None
    if class_reserve(spec):
        cost,inflight,_,_=class_usage(db,batch=batch)
        held+=inflight
        spent+=cost
    return dict(limit=limit,spent=spent,held=held,left=max(0,limit*10_000_000-spent-held),editable=editable)

def adjust_budget(db,body):
    batch,amount=body.get('batch'),body.get('cents')
    L.require(type(batch) is int and type(amount) is int and 1<=amount<=10000000,'Enter a valid batch limit.')
    current=batch_budget(db,batch)
    L.require(current and current['editable'],'No editable API batch found.')
    L.require(body.get('previous')==current['limit'],'Budget changed. Refresh before editing.')
    L.require(amount*10_000_000>=current['spent']+current['held'],'Limit below spent or reserved amount.')
    db.execute("""UPDATE runs SET spec=json_set(spec,'$.budgetCents',?)
                 WHERE id IN (SELECT run FROM batches WHERE batch=?)""",(amount,batch))
    db.execute("""INSERT INTO transcript(run,at,event,body)
        SELECT run,?,'Batch limit changed',? FROM batches WHERE batch=?""",
        (time.time(),L.encode(dict(previousCents=current['limit'],budgetCents=amount)),batch))

def worker_limit(db):
    row=db.execute("SELECT value FROM desk_settings WHERE name='workers'").fetchone()
    return min(MAX_WORKERS,max(1,row[0])) if row else DEFAULT_WORKERS

def combined_plan(previous,plan):
    if not previous:
        return plan
    return dict(previous,followup=plan,investigate_now=False,
                aliases=list(dict.fromkeys(previous['aliases']+plan['aliases'])),
                routes=plan['routes']+previous['routes'])

def completed_response(db,ident,spec,lane):
    """Read-only recovery of a paid response that arrived while a pause was taking effect."""
    rows=db.execute("""SELECT event,body FROM transcript WHERE run=? AND event IN
        ('codex input','investigate input','API input','API output') ORDER BY id DESC LIMIT 3""",
        (ident,)).fetchall()
    if [r['event'] for r in rows]!=['API output','API input',lane+' input']:
        return None
    try:
        result,request,step=(json.loads(r['body']) for r in rows)
        model=spec['model'] if lane=='codex' else spec['investigator']
        packet=step['packet']
        if (packet['city']!=spec['city'] or step['model']!=model or step['effort']!=spec['effort']
                or ('investigate' in packet)!=(lane=='investigate')):
            return None
        # Rebuild the exact schema used at send time, including pre-enum requests.
        routes=request['text']['format']['schema']['properties']['routes']
        raw,sent=api_plan.payload(packet,spec['effort'],model,legacy='maxItems' not in routes)
        if raw!=L.encode(request).encode():
            return None
        table='api_usage' if lane=='codex' else 'extra_usage'
        usage=db.execute(f'SELECT input_tokens,output_tokens FROM {table} WHERE run=?',(ident,)).fetchone()
        if not usage or tuple(usage)!=(result['usage']['input_tokens'],result['usage']['output_tokens']):
            return None
        # Old transcripts recorded the request model only. Do not infer the returned version.
        result.setdefault('model',None)
        plan=api_plan.parse_plan(dict(spec,model=model),sent,result)
        # Only an identical navigation list can resolve temporary IDs on resume.
        if any(route<=0 for route in plan['routes']):
            if lane!='investigate':
                return None
            plan['navigation_hash']=L.sha(L.encode(packet['registers']).encode())
            plan['pending_routes']=plan['routes']
            plan['routes']=[]
        return dict(plan,recovered=True,requested_model=model)
    except (KeyError,ValueError,TypeError,AttributeError,IndexError):
        return None

def resume_check(db,ident,spec,plan):
    """Use the same eligibility rules in history and in the locked Resume command."""
    if db.execute("""SELECT 1 FROM runs WHERE city=? AND status IN
            ('running','queued','waiting','pausing','stopping')""",(spec['city'],)).fetchone():
        return 'Another run for this municipality is active.',None
    recovered=None
    lane='investigate' if plan else 'codex'
    if not plan or spec.get('investigator') and 'followup' not in plan:
        steps=list(db.execute("SELECT status,detail FROM steps WHERE run=? AND lane=?",(ident,lane)))
        if steps:
            if spec.get('provider')=='responses' and len(steps)==1 and (
                    steps[0][0]=='interrupted' or (steps[0][0]=='error' and
                    json.loads(steps[0][1]).get('error')=='Unknown Codex register')):
                receipt=completed_response(db,ident,spec,lane)
                if receipt:
                    recovered=combined_plan(plan,receipt)
            if not recovered:
                return 'Planning was interrupted. Review usage and use settings to authorize a new run.',None
    if needs_key(spec,recovered or plan):
        try:
            api_plan.check_expiry(spec['grantUntil'])
        except ValueError as exc:
            return str(exc),None
    return '',recovered

def restorable(job):
    # The previous controller marked innocent peers failed on a local validation error.
    # Never revive a user stop, an unrelated failure, or an unverified planning request.
    if job['status']!='failed' or job['spec'].get('provider')!='responses':
        return False
    return job['message'] in ('Unknown Codex register',
            'Batch halted after API error. Review usage and start a fresh run.',
            'Batch halted after API error. Review usage before a fresh run.')

def batch_progress(db,batch):
    """Count real work started since the last resume, even after a reload or pause."""
    # Resume writes all queue transitions under the scheduler lock before any
    # worker can start. A running peer's older step belongs to the prior interval.
    resumed=db.execute("""SELECT max(t.at) FROM batches b JOIN transcript t ON t.run=b.run
        WHERE b.batch=? AND t.event='queued' AND t.body='Resuming saved settings'""",(batch,)).fetchone()[0]
    stats=dict(db.execute("""SELECT count(*) FILTER(WHERE status='ok') completed,
        count(*) FILTER(WHERE status='error') errors,
        count(*) FILTER(WHERE status='interrupted') interrupted,
        count(*) FILTER(WHERE status='ok' AND lane='register') registers,
        coalesce(sum(CASE WHEN status='ok' AND lane='register' THEN json_extract(detail,'$.added') END),0) links,
        count(*) FILTER(WHERE status='ok' AND lane='file' AND json_extract(detail,'$.item') IS NOT NULL) files,
        count(*) FILTER(WHERE status='ok' AND lane='file' AND json_extract(detail,'$.step') IN ('done','recover')) matched,
        count(*) FILTER(WHERE status='ok' AND lane='file' AND json_extract(detail,'$.same_bytes') IS NOT NULL) duplicates,
        count(*) FILTER(WHERE status='ok' AND lane='process') processed,
        count(*) FILTER(WHERE status='ok' AND lane='classify' AND json_extract(detail,'$.classified')=1) classified,
        count(*) FILTER(WHERE status='ok' AND lane IN ('classify','store') AND json_extract(detail,'$.readback') IS NOT NULL) stored,
        max(at) latest
        FROM batches b JOIN steps s ON b.run=s.run WHERE b.batch=? AND s.at>=?""",
        (batch,resumed or 0)).fetchone())
    # A worker can be selecting a task or cooling down between downloads.
    # Only active step receipts represent in-flight work.
    stats['live']=[dict(r) for r in db.execute("""SELECT city,s.run,s.lane,s.at,s.ref
        FROM batches b JOIN steps s ON b.run=s.run JOIN runs r ON r.id=b.run
        WHERE b.batch=? AND s.status='active' AND r.status='running' ORDER BY s.at""",(batch,))]
    stats['resumed']=resumed
    return stats

def unchanged_item(ledger,row):
    # An unchanged response has no new bytes. Bind only the exact previously
    # captured URL, municipality and source digest, never a newer URL edition.
    prior=ledger.execute("""SELECT i.id FROM items i JOIN links l ON l.item=i.id
        WHERE i.sha=? AND i.city=? AND l.city=i.city AND l.url=?""",
        (row['sha'],row['city'],row['url'])).fetchone()
    return prior[0] if prior else None

def history_files(db,run):
    # File refs identify publisher URLs. Only the response links identify the actual bytes.
    files={}
    for row in db.execute("""SELECT lane,status,ref,json_extract(detail,'$.item') delivery,
            json_extract(detail,'$.same_bytes') duplicate FROM steps WHERE run=?
            AND ((lane='file' AND status='ok') OR lane IN ('process','store','classify')) ORDER BY id DESC""",(run,)):
        ref=row['ref'] if row['lane']!='file' else row['delivery'] or row['duplicate']
        if ref:
            # A file stays visible during and after an interruption. Only
            # completed operations should appear as successful milestones.
            stages=files.setdefault(ref,set())
            if row['status']=='ok':
                stages.add('duplicate' if row['duplicate'] else row['lane'])
    return files

def history_ids(db,run):
    return set(history_files(db,run))

def recovery(db,run):
    pending=verification.interrupted(db,run)
    if pending:
        with closing(L.ledger('ro')) as ledger:
            item=L.get(ledger,'items',pending['item'])
        # A separate job can finish the same original while this one is paused.
        pinned=json.loads(db.execute('SELECT spec FROM runs WHERE id=?',(run,)).fetchone()[0]).get('reviewFile',{})
        if pinned.get('reclassify'):
            return pending if pinned['revision']==item['revision'] else None
        if item['step'] in ('merge','rejected','closed','store'):
            return None
        if item['doc']:
            with closing(L.connect(L.ARCHIVE,'ro')) as arc:
                if not verification.sections.missing(arc,item,True):
                    return None
    return pending

def review_fields(ledger,arc,item):
    """Cheap eligibility for run rows. Size and check the original only on demand."""
    if (item['stage']=='held' or item['owner'] and (item['expires'] or 0)>time.time()
            or ledger.execute("SELECT 1 FROM issues WHERE entity='item' AND ref=? AND category='Storage' AND resolved IS NULL",
                              (item['id'],)).fetchone()):
        return []
    if not item['doc']:
        return ['classification'] if item['step']=='initial' and item['extraction'] and reader.visible(arc,item) else []
    row=verification.sections.missing(arc,item,True)
    if not row:
        return []
    fields=archive_review.gaps(json.loads(row['metadata_json'] or '{}'))
    return fields+([] if row['text_pages'] else ['text'])

def ensure_no_reclassification(control,ident):
    L.require(not control.execute("""SELECT 1 FROM runs WHERE status IN ('queued','running','waiting','pausing','stopping')
              AND json_extract(spec,'$.reviewFile.reclassify')=1 AND json_extract(spec,'$.reviewFile.id')=?""",
              (ident,)).fetchone(),'Reclassification in progress. Wait for the new result.')

def file_blocker(control,plan):
    if L.paused():
        return 'Enable collection in Work first.'
    if control.execute("SELECT 1 FROM verification_jobs WHERE item=? AND status IN ('working','queued')",(plan['id'],)).fetchone():
        return 'Wait for the current review to finish.'
    if control.execute("SELECT 1 FROM runs WHERE city=? AND status IN ('queued','running','waiting','pausing','stopping')",
                       (plan['city'],)).fetchone():
        return 'Pause the active task for this municipality before starting.'
    prior=control.execute("""SELECT id FROM runs WHERE status='paused' AND city=?
        AND json_extract(spec,'$.reviewFile.id')=?""",(plan['city'],plan['id'])).fetchone()
    if prior:
        return f"Document already has a paused task. Open Work to continue #{prior[0]}."
    return ''

def file_preview(ledger,control,selection,restoring=False):
    """Bind one saved file to its source run, original bytes and current catalogue."""
    L.require(isinstance(selection,dict) and all(type(selection.get(k)) is int for k in ('run','id','revision')),
              'Select one saved file from a run.')
    run,ident=selection['run'],selection['id']
    source=control.execute('SELECT city FROM runs WHERE id=?',(run,)).fetchone()
    item=L.get(ledger,'items',ident)
    repeat=selection.get('reclassify') is True
    L.require((repeat and run==0) or (source and source['city']==item['city'] and ident in history_ids(control,run)),
              'This file is outside the selected run.')
    if repeat:
        L.require(item['revision']==selection['revision'],'Document changed. Reopen the classification.')
        return reclassify.plan(ledger,item,selection)
    if restoring and not item['doc'] and item['step'] in review.STEPS:
        # Compare the pinned signature at dispatch revision. resume_job checks
        # that every intervening revision belongs to this very same review.
        item=dict(item,step='initial',revision=selection['revision'])
    L.require(item['revision']==selection['revision'],'Document changed. Reopen the run documents.')
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        fields=review_fields(ledger,arc,item)
        L.require(fields,'Nothing eligible for classification. Refresh the document status.')
        record=verification.sections.missing(arc,item,True) if item['doc'] else None
        snapshot=list(record) if record else item['extraction']
    L.original(item)
    units=verification.sections.units(item,True)
    L.require(units>0,'Document changed. Preview again.')
    signature=L.sha(L.encode([run,ident,item['revision'],item['sha'],item['doc'],snapshot,fields,units]).encode())
    return dict(run=run,id=ident,revision=item['revision'],city=item['city'],fields=fields,units=units,signature=signature)

def completion(db,job):
    ids=history_ids(db,job['id'])
    pending=waiting=rejected=0
    if ids:
        with closing(L.ledger('ro')) as ledger,closing(L.connect(L.ARCHIVE,'ro')) as arc:
            for ident in ids:
                item=ledger.execute("SELECT doc,sha,step,stage FROM items WHERE id=? AND city=?",
                                    (ident,job['city'])).fetchone()
                if item and item['step']=='merge':
                    waiting+=1
                    continue
                if item and item['step']=='rejected':
                    rejected+=1
                    continue
                if item and (item['step']!='done' or item['stage']!='stored'):
                    item=None
                row=item and arc.execute("""SELECT metadata_json FROM documents WHERE id=? AND sha256=?
                        AND municipality=? AND text_pages>0 AND retrieval_status!='sealed_not_opened'""",
                        (item['doc'],item['sha'],job['city'])).fetchone()
                if not row or archive_review.gaps(json.loads(row[0] or '{}')):
                    pending+=1
    job.update(waitingMerge=waiting,rejected=rejected)
    job['localFiles']=len(ids)
    job['incomplete']=pending
    if job['status']=='finished':
        job['completion']='Awaiting review' if waiting else 'Finished with gaps' if pending or rejected or job['failures'] else 'Fully classified' if ids else 'Finished'
        if job['spec'].get('reviewFile',{}).get('reclassify') and db.execute(
                "SELECT 1 FROM verification_jobs WHERE run=? AND status='held'",(job['id'],)).fetchone():
            job['completion']='Previous result kept'

def activity(db,city='',ident=0):
    # Do not lose paused cities when more recent runs fill the history.
    cond = 'id=?' if ident else 'city=?' if city else """(status NOT IN ('finished','failed','stopped')
             OR id IN (SELECT id FROM runs WHERE status IN ('finished','failed','stopped')
                       ORDER BY updated DESC,id DESC LIMIT 500))"""
    param = (ident,) if ident else (city,) if city else ()
    output = []
    budgets={}
    for r in db.execute(f"""SELECT runs.*,batches.batch,u.input_tokens,u.output_tokens FROM runs
             LEFT JOIN batches ON batches.run=runs.id LEFT JOIN usage_totals u ON u.run=runs.id WHERE {cond} ORDER BY
             status IN ('running','pausing','stopping') DESC,status IN ('queued','waiting') DESC,
             updated DESC,id DESC""",param):
        job = dict(r)
        for key in ('spec','plan'):
            job[key] = json.loads(r[key]) if r[key] else None
        job['counts'] = dict(db.execute("SELECT lane,count(*) FROM steps WHERE run=? AND status='ok' GROUP BY lane",
                                        (r['id'],)))
        job['failures'] = db.execute("SELECT count(*) FROM steps WHERE run=? AND status='error'",(r['id'],)).fetchone()[0]
        job['used'] = db.execute("SELECT count(*) FROM steps WHERE run=? AND pass=? AND lane NOT IN ('codex','investigate') AND status!='interrupted'",
                                 (r['id'],r['pass'])).fetchone()[0]
        job['results'] = dict(db.execute("""SELECT
            coalesce(sum(json_extract(detail,'$.added')),0) links,
            count(json_extract(detail,'$.item')) deliveries,
            count(json_extract(detail,'$.same_bytes')) duplicates,
            count(json_extract(detail,'$.unchanged')) unchanged,
            count(*) FILTER(WHERE json_extract(detail,'$.stage')='enriched') enriched,
            count(json_extract(detail,'$.readback')) imports
            FROM steps WHERE run=? AND status='ok'""",(r['id'],)).fetchone())
        if job['status'] in ('finished','stopped','paused','failed'):
            completion(db,job)
        candidate=restorable(job)
        issue,recovered=resume_check(db,r['id'],job['spec'],job['plan']) if r['status']=='paused' or candidate else ('',None)
        job['restorable']=candidate and not issue
        if r['status']!='paused':
            issue,recovered='',None
        job['resumeBlocked']=issue
        job['recoverable']=bool(recovered)
        if r['status']=='paused' and class_reserve(job['spec']):
            job['classificationRecovery']=recovery(db,r['id'])
        job['needsKey']=not issue and needs_key(job['spec'],recovered or job['plan'])
        plan=job['plan'] or {}
        job['estimate']=sum(p.get('estimated_usd',0) for p in (plan,plan.get('followup',{})))
        if class_reserve(job['spec']):
            cost,_,i,o=class_usage(db,run=job['id'])
            job['estimate']+=cost/1e9
            job['input_tokens']=(job['input_tokens'] or 0)+i
            job['output_tokens']=(job['output_tokens'] or 0)+o
        if job['batch'] and (job['spec'].get('provider')=='responses' or class_reserve(job['spec'])):
            if job['batch'] not in budgets:
                budgets[job['batch']]=batch_budget(db,job['batch'])
            if ident:  # Retain the single-run API's batch reference for older clients.
                job['budget']=budgets[job['batch']]
        if ident:
            job['steps'] = [dict(t) for t in db.execute('SELECT * FROM steps WHERE run=? ORDER BY id DESC LIMIT 150',(ident,))]
        output.append(job)
    paused = L.paused()
    groups = [dict(x) for x in db.execute("""SELECT batch,count(*) total,
        sum(status IN ('queued','waiting','running','pausing')) active,sum(status='paused') paused,
        sum(status='queued') queued,sum(status='running') running,sum(status='waiting') waiting,
        sum(status IN ('stopping','pausing')) settling,sum(status='stopped') stopped,
        sum(status='finished') finished,sum(status='failed') failed FROM batches JOIN runs ON id=run
        GROUP BY batch ORDER BY batch DESC""")]
    restores={}
    for job in output:
        if job['restorable']:
            restores.setdefault(job['batch'],[]).append(job['id'])
    for g in groups:
        g['restoreIds']=restores.get(g['batch'],[])
    groups=[g for g in groups if g['restoreIds'] or
            (g['total']>1 and g['active']+g['paused']+g['settling'])]
    for group in groups:
        group['progress']=batch_progress(db,group['batch'])
    usage = dict(db.execute("""SELECT coalesce(sum(calls),0) calls,coalesce(sum(input_tokens),0) inputs,
                         coalesce(sum(output_tokens),0) outputs FROM usage_totals""").fetchone())
    extra=db.execute('SELECT count(inputs),coalesce(sum(inputs),0),coalesce(sum(outputs),0) FROM verification_calls').fetchone()
    for field,count in zip(('calls','inputs','outputs'),extra):
        usage[field]+=count
    return dict(usage=usage,budgets=budgets,runs=output,groups=groups,workers=worker_limit(db),maxWorkers=MAX_WORKERS,paused=bool(paused),markers=[L.Path(p).name for p in paused],
                key=pause_key() if paused else '',free=shutil.disk_usage(L.STATE).free//2**30,
                reserve=intake.DOWNLOAD_DISK_RESERVE//2**30,
                active=db.execute("SELECT count(*) FROM runs WHERE status IN ('queued','waiting','running','pausing','stopping')").fetchone()[0])

def investigation(db,ledger,job):
    """Revisit links omitted by normal attachment discovery. Never accept a generated address."""
    from urllib.parse import urlsplit,unquote
    import process
    s=job['spec']
    packet,_=scope.plan_inputs(ledger,dict(s,seed=''),set())
    info={'failures':[r[0][:200] for r in db.execute(
        "SELECT label FROM steps WHERE run=? AND status='error' ORDER BY id DESC LIMIT 8",(job['id'],))]}
    if s.get('excerpt'):
        for row in db.execute("SELECT ref FROM steps WHERE run=? AND lane='process' AND status='ok' ORDER BY id DESC LIMIT 5",(job['id'],)):
            item=L.get(ledger,'items',row[0])
            if item['city']==s['city'] and item['extraction']:
                doc=process.candidate(item)
                text=' '.join(v[:1800] for v in list(doc['sections'].values())[:3])[:1800].strip()
                if text:
                    info['public_excerpt']=dict(item=item['id'],sha=item['sha'],text=text)
                    break
    pool={}
    ys=scope.years(ledger,s)
    if 'register' in s['lanes'] and not s['onlySeed']:
        home=ledger.execute('SELECT home FROM authorities WHERE city=?',(s['city'],)).fetchone()[0]
        pages=[s['seed'],home]
        for row in db.execute("SELECT ref FROM steps WHERE run=? AND lane='register' AND status='ok' ORDER BY id DESC LIMIT 6",(job['id'],)):
            pages.append(L.get(ledger,'sources',row[0])['url'])
        urls=set()
        for page in dict.fromkeys(filter(None,pages)):
            L.running()
            for r in scope.navigation(ledger,dict(s,seed=page)):
                if r['url'] in urls or not scope.eligible(r,s,ys,job['plan'],'register'):
                    continue
                urls.add(r['url'])
                r['id']=-len(pool)-1
                pool[r['id']]=r
                if len(pool)>=80:
                    break
            if len(pool)>=80:
                break
    packet.update(investigate=info,registers=[dict(id=r['id'],title=r['title'][:100],
                    path=unquote(urlsplit(r['url']).path)[:110]) for r in pool.values()])
    return packet,pool

def successful_work(db,job,ledger):
    lanes=job['spec']['lanes']
    # The deepest selected stage defines success. A download alone cannot satisfy a processing goal.
    lane=next(k for k in ('classify','store','process','file','register') if k in lanes)
    if job['spec'].get('reviewBeforeMerge') and db.execute(
            "SELECT 1 FROM steps WHERE run=? AND status='ok' AND json_extract(detail,'$.stage')='staged' LIMIT 1",
            (job['id'],)).fetchone():
        return True
    key={'classify':'classified','store':'readback','file':'item','process':'candidate','register':'added'}[lane]
    if db.execute("""SELECT 1 FROM steps WHERE run=? AND status='ok' AND lane=?
        AND json_extract(detail,?) IS NOT NULL AND json_extract(detail,?)!=0
        AND coalesce(json_extract(detail,'$.step'),'')!='inspect' AND coalesce(json_extract(detail,'$.needs_text'),0)=0 LIMIT 1""",
        (job['id'],lane,'$.'+key,'$.'+key)).fetchone():
        return True
    if lane!='store' or 'process' not in lanes:
        return False
    # A separately authorized proof may already have imported a file this run
    # extracted. Recognize that receipt without inventing a run operation.
    spec=job['spec']
    ys=scope.years(ledger,spec)
    for ref, in db.execute("SELECT DISTINCT ref FROM steps WHERE run=? AND lane='process' AND status='ok'",(job['id'],)):
        item=L.get(ledger,'items',ref)
        if item['city']!=spec['city'] or item['stage']!='stored' or not item['doc']:
            continue
        receipt=json.loads(item['receipt'] or '{}')
        if receipt.get('verification')!='collection_review' or receipt.get('document_id')!=item['doc']:
            continue
        history=review.record(ledger,ref)
        item['reviewed_topics']=' '.join(history[review.winner(history)]['body']['topics'])
        if scope.eligible(item,spec,ys,job['plan'] or {},'store'):
            return True
    return False

def drained(db,ledger,job):
    s=job['spec']
    workflow=s['workflow']
    if workflow in REPEAT:
        due=time.time()+s['interval']*60
        if workflow!='persistent':
            return 'waiting','Monitoring for new eligible work.',due
        if s['gap']:
            return 'waiting','Waiting for verified evidence to close the selected gap.',due
        # Keep checking until a useful result exists and recoverable failures have been retried.
        if not successful_work(db,job,ledger):
            return 'waiting','No matching result yet. Checking again after the interval.',due
        for r in db.execute("SELECT DISTINCT ref FROM steps WHERE run=? AND lane IN ('register','file') AND status='error'",(job['id'],)):
            source=L.get(ledger,'sources',r[0])
            if source['status']=='ready' and source['attempts'] and s['mode']!='untried':
                return 'waiting','Publisher retry pending.',max(time.time()+60,min(due,source['due']))
    errors=db.execute("SELECT count(*) FROM steps WHERE run=? AND status='error'",(job['id'],)).fetchone()[0]
    return 'finished','Available work exhausted.'+(' Inspect recorded errors and Issues.' if errors else ''),0

def needs_key(s,plan):
    return 'classify' in s.get('lanes',[]) or s.get('provider')=='responses' and (not plan or bool(s.get('investigator') and 'followup' not in plan))

REPEAT=('persistent','continuous','scheduled')

class Manager:
    """Commands and state transitions are serialized. Network and file work never hold the control lock."""
    def __init__(self):
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.closed = False
        self.cancels = {}
        self.halted = set()
        self.slots = {}
        self.deferred = {}
        self.threads = []
        self.models = []
        self.keys = {}
        self.retries = {}
        self.verifier=verification.Verifier(database)
        with closing(database()) as db, db:
            db.executescript(SCHEMA+console_log.SCHEMA)
            # Restore durable schedules only at a safe boundary. A stale running step could
            # have committed to the archive before the control database saw its receipt.
            for row in db.execute("SELECT * FROM runs WHERE status IN ('running','queued','waiting','pausing','stopping')").fetchall():
                spec,plan=json.loads(row['spec']),json.loads(row['plan'] or '{}')
                safe=row['status'] in ('queued','waiting') and not L.paused()
                if safe and spec.get('workflow') in REPEAT and not needs_key(spec,plan):
                    continue
                reason='Desk restarted. Inspect the last step before resuming.'
                if needs_key(spec,plan):
                    reason='Desk restarted. Confirm API access on resume.'
                set_state(db,row['id'],'stopped' if row['status']=='stopping' else 'paused',reason)
            db.execute("UPDATE steps SET status='interrupted' WHERE status='active'")

    def start(self):
        # Idle threads wait on the condition. Lowering the cap lets active steps finish.
        for n in range(MAX_WORKERS):
            thread=threading.Thread(target=self.loop,name=f'municipal-run-{n+1}',daemon=True)
            self.threads.append(thread)
            thread.start()

    def shutdown(self):
        with self.changed:
            self.closed = True
            self.verifier.cancel.set()
            for cancel in self.cancels.values():
                cancel.set()
            self.changed.notify_all()
        deadline=time.monotonic()+6
        for thread in self.threads+([self.verifier.thread] if self.verifier.thread else []):
            thread.join(max(0,deadline-time.monotonic()))

    def specs(self,ledger,body):
        base = body.get('spec')
        L.require(isinstance(base,dict),'Missing collection settings')
        if 'reviewFile' in base:
            # Build the scope here. A single-file approval never authorizes a
            # city-wide search, more downloads, or an automatic archive write.
            L.require(body.get('action')=='start' and base.get('reviewBeforeMerge') is True
                      and set(base)=={'reviewFile','classModel','classEffort','grantUntil','budgetCents','reviewBeforeMerge'}
                      and 'cities' not in body and not body.get('homepages'),'Single-file classification must wait in Review.')
            selection=base['reviewFile']
            with closing(database()) as control:
                plan=file_preview(ledger,control,selection)
            L.require(selection.get('signature')==plan['signature'],'Document changed. Preview again.')
            settings=scope.validate(ledger,dict({k:v for k,v in base.items() if k!='reviewFile'},city=plan['city'],
                lanes=['classify'],workflow='complete',sectional=True,completeArchive=True,undated=True,articles=True,
                start=2020,end=date.today().year+1))
            L.require(settings['budgetCents']==plan['units']*class_reserve(settings),'Reservation changed. Preview again.')
            settings.update(history='run:'+str(plan['run']),_items=[plan['id']],reviewFile=plan)
            if not plan.get('reclassify'):
                L.require(any(scope.candidates(ledger,settings,{},set())),'This file is not eligible for classification.')
            return [settings]
        cities = body.get('cities',[base.get('city')])
        L.require(isinstance(cities,list) and 1<=len(cities)<=500 and all(isinstance(c,str) and c for c in cities)
                  and len(set(cities))==len(cities),'Choose distinct municipalities')
        L.require(not base.get('seed') or len(cities)==1,'A starting URL belongs to one municipality only')
        L.require(type(body.get('homepages',False)) is bool and not (body.get('homepages') and base.get('seed')),
                  'Use either municipal homepages or one starting URL')
        members={}
        if base.get('history'):
            origin=base['history']
            L.require(isinstance(origin,str) and origin.startswith(('run:','batch:')) and origin.split(':',1)[1].isdigit(),
                      'Invalid history selection.')
            with closing(database()) as control:
                column='r.id' if origin.startswith('run:') else 'b.batch'
                for row in control.execute(f"""SELECT r.id,r.city,r.status FROM runs r LEFT JOIN batches b
                        ON b.run=r.id WHERE {column}=?""",(int(origin.split(':')[1]),)):
                    L.require(row['status'] in ('paused','finished','failed','stopped') or row['city'] not in cities,
                              'Wait for the selected source run to finish or pause it.')
                    members.setdefault(row['city'],set()).update(history_ids(control,row['id']))
        result = []
        for city in cities:
            params = dict(base,city=city)
            if body.get('homepages'):
                home = ledger.execute('SELECT home FROM authorities WHERE city=?',(city,)).fetchone()
                L.require(home and home[0],f'No municipal homepage for {city}')
                params['seed'] = home[0]
            try:
                checked=scope.validate(ledger,params)
                if checked['history']:
                    L.require(city in members,'Municipality outside selected history.')
                    checked['_items']=sorted(members[city])
                    # Pin distinct originals before dispatch. A failed step or a
                    # restart must never grow the paid selection beyond the cap.
                    if checked['workflow']=='quick':
                        eligible=dict.fromkeys(r['id'] for _,r in scope.candidates(ledger,checked,{},set()))
                        checked['_items']=list(eligible)[:checked['documents']]
                        checked['_deferred']=len(eligible)-len(checked['_items'])
                result.append(checked)
            except ValueError as exc:
                raise ValueError(f'{city} · {exc}') from None
        return result

    def preview(self,ledger,specs):
        with closing(database()) as db:
            busy = {r[0] for r in db.execute("SELECT city FROM runs WHERE status IN ('queued','running','waiting','stopping','pausing')")}
        rows = []
        counts = {lane:0 for lane in specs[0]['lanes']}
        sample = []
        turns = maximum = 0
        for s in specs:
            r = scope.preview(ledger,s)
            reason = 'Already active' if s['city'] in busy else 'No open years' if not r['years'] else ''
            if not reason and not sum(r['counts'].values()) and s.get('workflow') not in REPEAT and s['passes']==1 and not (s['model'] and (s['topics'] or s.get('investigator'))):
                reason = 'No matching work'
            if not reason:
                for k,v in r['counts'].items():
                    counts[k]+=v
                maximum+=r['maximum']
                turns+=r['turns']
                if len(sample)<6:
                    sample.extend(dict(t,city=s['city']) for t in r['sample'][:6-len(sample)])
            rows.append(dict(city=s['city'],years=r['years'],counts=r['counts'],skip=reason,
                             deferred=s.get('_deferred',0),
                             largest=r.get('largest',0)*class_reserve(s),unreadable=r.get('unreadable',0)))
        count=sum(not x['skip'] for x in rows)
        reserve=count*api_plan.allowance(specs[0])+(class_reserve(specs[0]) if count else 0)
        if count and class_reserve(specs[0]):
            reserve=max(reserve,specs[0]['budgetCents'])
        if specs[0]['workflow']!='advanced':
            maximum=None
        return dict(rows=rows,counts=counts,turns=turns,maximum=maximum,sample=sample,reserve=reserve)

    def change_jobs(self,db,body):
        action = body['action']
        if 'batch' in body:
            L.require(type(body['batch']) is int,'Select a batch')
            jobs = list(db.execute('SELECT * FROM runs JOIN batches ON runs.id=batches.run WHERE batch=?',(body['batch'],)))
            L.require(jobs,'Unknown batch')
        else:
            ident = body.get('id')
            L.require(type(ident) is int,'Choose a run')
            jobs = list(db.execute('SELECT * FROM runs WHERE id=? AND city=?',(ident,body.get('city'))))
            L.require(jobs,'Run and municipality must match')
        if action=='resume':
            L.running()
        changed = 0
        restored={}
        retries={}
        renewed=set()
        skipped=[]
        pending=self.pending(db) if action=='resume' else 0
        for job in jobs:
            state,ident = job['status'],job['id']
            if action=='restore' and state=='failed':
                L.require('batch' in body and isinstance(body.get('ids'),list),'Select the failed batch.')
                spec=json.loads(job['spec'])
                if ident not in body['ids'] or not restorable(dict(job,spec=spec)):
                    continue
                issue,_=resume_check(db,ident,spec,json.loads(job['plan'] or '{}'))
                if issue:
                    skipped.append(dict(id=ident,city=job['city'],reason=issue))
                    continue
                set_state(db,ident,'paused','Restored to paused. Resume to continue. Previous failure saved in Terminal.')
            elif action=='resume' and state=='paused':
                spec,plan=json.loads(job['spec']),json.loads(job['plan'] or '{}')
                issue,recovered=resume_check(db,ident,spec,plan)
                if issue:
                    L.require('batch' in body,issue)
                    skipped.append(dict(id=ident,city=job['city'],reason=issue))
                    continue
                pending_review=recovery(db,ident) if class_reserve(spec) else None
                if pending_review and pending_review['retry']:
                    approved=body.get('retryJobs')
                    L.require(isinstance(approved,list) and pending_review['retry'] in approved,
                              'A prior request has no saved reply. Confirm the paid retry before continuing.')
                    retries[ident]=pending_review['retry']
                    db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                               (ident,time.time(),'Paid retry authorized',L.encode(pending_review)))
                if recovered:
                    db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(recovered),ident))
                    db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                               (ident,time.time(),'Plan restored','Reused completed API response. No repeat call.'))
                if needs_key(spec,recovered or plan) and ident not in self.keys:
                    L.require(body.get('apiKey'),'The temporary API key was cleared. Confirm API access to resume.')
                    if not class_reserve(spec):
                        pending+=api_plan.allowance(spec)
                    if class_reserve(spec):
                        batch=db.execute('SELECT batch FROM batches WHERE run=?',(ident,)).fetchone()[0]
                        if batch not in renewed and not any(r[0] in self.keys for r in db.execute('SELECT run FROM batches WHERE batch=?',(batch,))):
                            pending+=(batch_budget(db,batch)['left']+9_999_999)//10_000_000
                            renewed.add(batch)
                    restored[ident]=api_plan.authorize(body,pending)
                try:
                    # A paused waiting job starts a fresh pass on explicit resume.
                    if job['due']<0:
                        db.execute('UPDATE runs SET pass=pass+1 WHERE id=?',(ident,))
                    set_state(db,ident,'queued','Resuming saved settings')
                except sqlite3.IntegrityError:
                    raise ValueError('Another run for this municipality is active') from None
            elif action in ('pause','stop') and (state in ('queued','waiting','running','pausing') or
                                                 (action=='stop' and state=='paused')):
                self.retries.pop(ident,None)
                self.deferred.pop(ident,None)
                busy = state in ('running','pausing')
                if busy:
                    self.cancels[ident].set()
                if action=='stop':
                    self.keys.pop(ident,None)
                status = ('pausing' if busy else 'paused') if action=='pause' else ('stopping' if busy else 'stopped')
                message='Interrupt requested' if busy else ('Paused. Resume to continue.' if action=='pause'
                                                           else 'Stopped. Completed work is preserved.')
                set_state(db,ident,status,message,-1 if state=='waiting' else 0)
            else:
                continue
            changed+=1
        L.require(changed,skipped[0]['reason'] if skipped else 'No runs available for this action. Refresh the history.')
        self.keys.update(restored)
        self.retries.update(retries)
        return dict(changed=changed,skipped=skipped)

    def pending(self,db):
        pending=self.verifier.reserve
        batches=set()
        for row in db.execute("""SELECT id,spec,batch FROM runs JOIN batches ON run=id
            WHERE status IN ('queued','paused','waiting','running','pausing')"""):
            if row['id'] not in self.keys:
                continue
            spec=json.loads(row['spec'])
            if not class_reserve(spec):
                pending+=api_plan.allowance(spec)
            elif row['batch'] not in batches:
                pending+=(batch_budget(db,row['batch'])['left']+9_999_999)//10_000_000
                batches.add(row['batch'])
        return pending

    def command(self,ledger,body):
        action = body.get('action')
        if action=='mergeDecision':
            with self.lock,closing(database()) as control:
                ensure_no_reclassification(control,body.get('item'))
                verification.second_read.guard(control,body)
                return merge_queue.decide(ledger,body)
        if action=='filePreview':
            with closing(database()) as control:
                preview=file_preview(ledger,control,body.get('file'))
                preview['blocked']=file_blocker(control,preview)
                return preview
        if action=='comparisonPreview':
            items=body.get('items')
            L.require(isinstance(items,list) and 1<=len(items)<=25,'Select 1–25 proposals.')
            return dict(calls=sum(verification.second_read.cost(ledger,items)))
        if action=='projectModels':
            return {'models':api_plan.project_models(body.get('apiKey'))}
        if action=='terminal':
            import subprocess
            subprocess.run(['/usr/bin/open','-a','Terminal',str(L.HERE/'Collection Terminal.command')],check=True,timeout=8)
            return {'ok':True}
        if action=='models':
            self.models = codex_plan.models()
            return {'models':self.models}
        key = None
        if action in ('preview','start'):
            specs = self.specs(ledger,body)
            spec = specs[0]
            if action=='preview':
                if 'cities' in body:
                    return self.preview(ledger,specs)
                result=scope.preview(ledger,spec)
                if class_reserve(spec):
                    result['reserve']=max(spec['budgetCents'],api_plan.allowance(spec)+class_reserve(spec))
                return result
            if spec['provider']=='responses' or class_reserve(spec):
                L.require(not class_reserve(spec) or (body.get('shareOriginals') is True and body.get('allowStore') is (not spec['reviewBeforeMerge'])),
                          'Confirm sending original documents for classification and the selected merge mode.')
                reserve=len(specs)*api_plan.allowance(spec)+class_reserve(spec)
                # Legacy clients omitted the limit. They only authorized the exact initial reservation.
                budget=spec['budgetCents'] if 'budgetCents' in body['spec'] else reserve
                for settings in specs:
                    settings['budgetCents']=budget
                L.require(reserve<=budget,'Batch exceeds the API spending limit. Reduce its scope or change the limit.')
                if class_reserve(spec):
                    reserve=budget
                L.require(not spec.get('excerpt') or body.get('allowExcerpt') is True,'Confirm sending a document excerpt')
                key = api_plan.authorize(body,reserve)
            if spec['model'] and spec['provider']!='responses':
                L.require(body.get('allowCodex') is True and any(
                    spec['model']==m['name'] and spec['effort'] in m['efforts'] for m in self.models),
                    'Check Codex access and confirm the selected model first.')
            if 'store' in spec['lanes']:
                L.require(body.get('allowStore') is (not spec['reviewBeforeMerge']),'Confirm the selected merge mode')
        with self.lock, closing(database()) as db, db:
            L.require(not self.closed,'Desk is shutting down')
            now = time.time()
            result = {'ok':True}
            if action=='start':
                L.running()
                if spec.get('reviewFile'):
                    blocked=file_blocker(db,spec['reviewFile'])
                    L.require(not blocked,blocked)
                L.require(shutil.disk_usage(L.STATE).free>=intake.DOWNLOAD_DISK_RESERVE,'Disk reserve reached')
                if key:
                    L.require(self.pending(db)+reserve<=body['availableCents'],
                              'Include credit for other pending API runs or reduce the selection.')
                ids = []
                # All inserts use the same transaction. A race with another start rolls back the whole selection.
                for s in specs:
                    try:
                        ids.append(db.execute("""INSERT INTO runs(city,spec,status,created,updated,due,message)
                            VALUES(?,?,'queued',?,?,0,'Waiting for worker')""",
                            (s['city'],L.encode(s),now,now)).lastrowid)
                    except sqlite3.IntegrityError:
                        raise ValueError(s['city']+' is active. Preview again before starting.') from None
                db.executemany('INSERT INTO batches(run,batch) VALUES(?,?)',[(i,ids[0]) for i in ids])
                db.commit()
                if key:
                    self.keys.update(dict.fromkeys(ids,key))
                result.update(id=ids[0],ids=ids,batch=ids[0])
            elif action=='verify':
                if body.get('compare') and isinstance(body.get('items'),list):
                    for entry in body['items']:
                        if isinstance(entry,dict):
                            ensure_no_reclassification(db,entry.get('id'))
                return self.verifier.start(ledger,db,body,self.pending(db))
            elif action=='stopVerification':
                self.verifier.cancel.set()
            elif action=='workers':
                limit=body.get('workers')
                L.require(type(limit) is int and 1<=limit<=MAX_WORKERS,f'Choose 1 to {MAX_WORKERS} workers.')
                db.execute("INSERT OR REPLACE INTO desk_settings VALUES('workers',?)",(limit,))
                result['workers']=limit
            elif action=='budget':
                adjust_budget(db,body)
            elif action=='pauseAll':
                (L.STATE/'PAUSE').touch()
                self.pause_all(db)
            elif action=='enable':
                L.require(not self.cancels,'Wait for the active operation to finish stopping.')
                self.pause_all(db)
                enable(body.get('key'),ledger)
            else:
                result.update(self.change_jobs(db,body))
            self.changed.notify_all()
            return result

    def pause_all(self,db):
        self.verifier.cancel.set()
        self.deferred.clear()
        for cancel in self.cancels.values():
            cancel.set()
        db.execute("""UPDATE runs SET status=CASE WHEN status='running' THEN 'pausing' ELSE 'paused' END,
            message='Collection paused',due=CASE WHEN status='waiting' THEN -1 ELSE 0 END,updated=? WHERE status IN ('queued','running','waiting')""",(time.time(),))

    def full(self,slot):
        # Called only under the same lock as job claims. Give the worker back to
        # the queue while a reader or a shared publisher is occupied.
        return list(self.slots.values()).count(slot)>=(2 if slot=='process' else 1)

    def claim(self,db):
        with self.lock, db:
            if self.closed:
                return
            if L.paused():
                if db.execute("SELECT 1 FROM runs WHERE status IN ('queued','waiting')").fetchone():
                    self.pause_all(db)
                return
            if len(self.cancels)>=worker_limit(db):
                return
            candidates=db.execute("""SELECT id FROM runs WHERE status IN ('queued','waiting')
                AND due<=? ORDER BY updated,id""",(time.time(),))
            try:
                ident=next((r[0] for r in candidates if r[0] not in self.deferred
                            or not self.full(self.deferred[r[0]])),None)
            finally:
                candidates.close()
            if ident is None:
                return
            self.deferred.pop(ident,None)
            row=db.execute('SELECT * FROM runs WHERE id=?',(ident,)).fetchone()
            job = dict(row)
            if job['status']=='waiting':
                job['pass']+=1
                db.execute('UPDATE runs SET pass=? WHERE id=?',(job['pass'],job['id']))
            set_state(db,job['id'],'running','Finding eligible work')
            self.cancels[job['id']] = threading.Event()
            job['spec'] = json.loads(row['spec'])
            job['plan'] = json.loads(row['plan'] or '{}')
            job['spec'].setdefault('workflow','advanced')
            return job

    def loop(self):
        with closing(database()) as db:
            while not self.closed:
                delay=1
                try:
                    if self.tick(db):
                        continue
                except Exception as exc:
                    print('Run controller error:',str(exc)[:250],flush=True)
                    delay=3
                with self.changed:
                    if not self.closed:
                        self.changed.wait(delay)

    def tick(self,db):
        job = self.claim(db)
        if not job:
            return False
        ident=job['id']
        cancel=self.cancels[ident]
        token = L.cancelled.set(cancel)
        run_token = L.run_id.set(job['id'])
        status,reason,due = 'failed','Unexpected interruption',0
        try:
            with closing(L.ledger()) as ledger:
                status,reason,due = self.unit(db,ledger,job)
        except (Exception,SystemExit) as exc:
            reason = str(exc)[:400] or 'Operation failed'
        finally:
            L.cancelled.reset(token)
            L.run_id.reset(run_token)
            with self.lock, db:
                current = db.execute('SELECT status FROM runs WHERE id=?',(job['id'],)).fetchone()[0]
                if current=='stopping':
                    status,reason = 'stopped','Stopped. Completed work is preserved.'
                elif ident in self.halted:
                    status,reason='failed','Batch halted after API error. Review usage before a fresh run.'
                elif cancel.is_set() or L.paused():
                    status,reason = 'paused','Paused. Resume to continue from the last saved operation.'
                if status in ('finished','stopped','failed'):
                    self.keys.pop(job['id'],None)
                self.halted.discard(ident)
                self.cancels.pop(ident)
                self.slots.pop(ident,None)
                if status!='queued':
                    self.deferred.pop(ident,None)
                    self.retries.pop(ident,None)
                set_state(db,ident,status,reason,due)
        return True

    def unit(self,db,ledger,job):
        L.running()
        s = job['spec']
        if not scope.years(ledger,s):
            return 'finished','No open target years in this range.',0
        followup=job['plan'].get('followup',{})
        if 'pending_routes' in followup:
            # Delayed until an explicit Resume. Recovery never downloads, calls a
            # model, or converts an ID into a URL without the original source list.
            packet,pool=investigation(db,ledger,job)
            pending=followup.pop('pending_routes')
            same=L.sha(L.encode(packet['registers']).encode())==followup.pop('navigation_hash')
            with L.desk_slot(),L.worker_write(ledger):
                if same:
                    followup=scope.record_routes(ledger,s,dict(followup,routes=pending),pool)
                else:
                    followup['ignored_routes']=followup.get('ignored_routes',[])+pending
            plan=combined_plan(job['plan'],followup)
            with db:
                db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(plan),job['id']))
            return 'queued','Rechecked saved navigation against the source list.',0
        used = list(db.execute("""SELECT lane,ref,status FROM steps WHERE run=? AND pass=?
                 AND status!='interrupted' AND lane NOT IN ('codex','investigate') ORDER BY id""",(job['id'],job['pass'])))
        seen = {(x['lane'],x['ref']) for x in used}
        flow=s['workflow']
        if flow=='advanced' and sum(x['status']=='error' for x in used)>=3:
            return 'failed','Three errors in this pass. Inspect the activity and Issues.',0
        recover=recovery(db,job['id']) if class_reserve(s) else None
        repeat=s.get('reviewFile',{}).get('reclassify')
        if repeat:
            prior=db.execute('SELECT status,message FROM verification_jobs WHERE run=?',(job['id'],)).fetchone()
            if prior and not recover:
                return 'finished',prior['message'],0
            follow_item=('classify',s['reviewFile']['id'])
        else:
            follow_item=('classify',recover['item']) if recover else pipeline_next(db,ledger,job)
        if not follow_item and flow=='advanced' and len(used)>=s['limit']:
            return self.complete(job,'Operation limit reached.')
        limited=False
        picked=set()
        if flow=='quick':
            for row in db.execute("SELECT lane,ref,detail FROM steps WHERE run=? AND status='ok' AND lane IN ('file','store','process','classify')",(job['id'],)):
                doc=json.loads(row['detail']).get('item') if row['lane']=='file' else row['ref']
                if doc:
                    picked.add(doc)
            limited=len(picked)>=s['documents']
        seed = None if limited or follow_item else scope.seed_row(ledger,s,seen)
        follow=bool(s.get('investigator') and job['plan'] and 'followup' not in job['plan'] and job['plan'].get('investigate_now'))
        if not seed and not follow_item and s['model'] and (not job['plan'] or follow):
            task='investigate' if follow else 'codex'
            if db.execute("SELECT 1 FROM steps WHERE run=? AND lane=?",(job['id'],task)).fetchone():
                return 'failed','Planning was interrupted. Start a new run to authorize another turn.',0
            if follow:
                s=dict(s,model=s['investigator'])
                packet,new=investigation(db,ledger,job)
            else:
                packet,new = scope.plan_inputs(ledger,s,seen)
            is_api = s.get('provider')=='responses'
            if not packet['registers'] and not packet['topics'] and not follow:
                if not s.get('investigator') and not class_reserve(s):
                    with self.lock:
                        self.keys.pop(job['id'],None)
                with db:
                    db.execute('UPDATE runs SET plan=? WHERE id=?',
                               (L.encode(dict(aliases=[],routes=[],skipped='No topics or eligible registers. No model turn used.')),job['id']))
                return 'queued','No planner call needed',0
            with self.lock,db:
                L.running()
                if is_api:
                    # Serialize authorization and the step reservation with live limit edits.
                    batch=db.execute('SELECT batch FROM batches WHERE run=?',(job['id'],)).fetchone()[0]
                    budget=batch_budget(db,batch)
                    needed=api_plan.RATES[s['model']][2]
                    if not budget or budget['left']<needed*10_000_000:
                        return 'paused',f'API budget too low for the next ${needed/100:.2f} reservation. Edit budget and resume.',0
                step = log(db,job,task,None,s['model'],'active',dict(model=s['model'],effort=s['effort'],packet=packet))
                set_state(db,job['id'],'running','API planning in progress' if is_api else 'Codex is planning the search')
            try:
                if is_api:
                    with self.lock:
                        L.running()
                        key = self.keys[job['id']]
                    def record_usage(inputs,outputs):
                        with db:
                            table='extra_usage' if follow else 'api_usage'
                            db.execute(f'INSERT INTO {table} VALUES(?,?,?)',(job['id'],inputs,outputs))
                    record_usage.trace=lambda event,data: console_log.record(db,job['id'],event,data)
                    plan = api_plan.plan(s,packet,key,record_usage)
                    if (follow or not s.get('investigator')) and not class_reserve(s):
                        with self.lock:
                            self.keys.pop(job['id'],None)
                else:
                    plan = codex_plan.plan(s,packet)
                L.running()
                with L.desk_slot(),L.worker_write(ledger):
                    plan = scope.record_routes(ledger,s,plan,new)
                with db:
                    combined=combined_plan(job['plan'],plan)
                    db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(combined),job['id']))
                    db.execute("UPDATE steps SET status='ok',detail=? WHERE id=?",(L.encode(plan),step))
            except (Exception,SystemExit) as exc:
                self.failed_step(db,step,exc)
                with self.lock,db:
                    self.keys.pop(job['id'],None)
                    if is_api and isinstance(exc,api_plan.BatchError) and not L.cancelled.get().is_set() and not L.paused():
                        # Only a shared provider failure can halt the other pending calls.
                        for row in db.execute('''SELECT run,status FROM batches JOIN runs ON runs.id=batches.run
                                WHERE batch=(SELECT batch FROM batches WHERE run=?)''',(job['id'],)):
                            if row[0] in self.keys:
                                self.keys.pop(row[0])
                                # Respect a user pause even if another city's pending call fails.
                                # A future resume will require explicit API authorization again.
                                if row['status'] in ('paused','pausing'):
                                    continue
                                self.deferred.pop(row[0],None)
                                # Running peers own their city until their own finalizer exits.
                                if row[0] in self.cancels:
                                    self.halted.add(row[0])
                                    self.cancels[row[0]].set()
                                else:
                                    set_state(db,row[0],'failed','Batch halted after API error. Review usage and start a fresh run.')
                raise
            return 'queued','Search plan saved',0
        with L.desk_slot():
            L.running()
            if class_reserve(s):
                batch=db.execute('SELECT batch FROM batches WHERE run=?',(job['id'],)).fetchone()[0]
            if follow_item:
                lane,ref=follow_item
            elif seed:
                lane = 'register'
                if not seed['id']:
                    hosts = json.loads(ledger.execute('SELECT hosts FROM authorities WHERE city=?',(s['city'],)).fetchone()[0])
                    with L.worker_write(ledger):
                        seed['id'] = L.add_source(ledger,s['city'],'register',s['seed'],'Starting index',[],[],
                            'desk',{'run':job['id'],'operator_selected':True},hosts)
                ref = seed['id']
            else:
                lanes = [k for k in scope.LANES if k in s['lanes']]
                offset = (lanes.index(used[-1]['lane'])+1)%len(lanes) if used else 0
                order = lanes[offset:]+lanes[:offset]
                best = {}
                rank = job['plan'].get('routes',[])
                if class_reserve(s) and 'file' not in s['lanes']:
                    # Only the explicit recovery path may revisit a paid attempt.
                    seen.update(('classify',x[0]) for x in db.execute(
                        'SELECT item FROM verification_jobs WHERE run=?',(job['id'],)))
                for k,r in scope.candidates(ledger,s,job['plan'],seen):
                    if limited and (k in ('file','register') or r['id'] not in picked):
                        continue
                    if k not in best or (k=='register' and r['id'] in rank and
                         (best[k] not in rank or rank.index(r['id'])<rank.index(best[k]))):
                        best[k] = r['id']
                    if order[0] in best and (order[0]!='register' or not rank or best[order[0]]==rank[0]):
                        break
                if not best:
                    if (s.get('investigator') and 'followup' not in job['plan'] and
                        (s.get('excerpt') or s['gap'] or not successful_work(db,job,ledger))):
                        with db:
                            db.execute('UPDATE runs SET plan=? WHERE id=?',
                                (L.encode(dict(job['plan'],investigate_now=True)),job['id']))
                        return 'queued','Investigating missing sources',0
                    if limited:
                        return 'finished','Quick document limit reached.',0
                    if flow=='advanced':
                        return self.complete(job,'No more eligible work for these filters.')
                    return drained(db,ledger,job)
                lane = next(k for k in order if k in best)
                ref = best[lane]
            row = L.get(ledger,'sources' if lane in ('file','register') else 'items',ref)
            L.require(row['city']==s['city'],'Work belongs to a different municipality')
            if s.get('reviewFile'):
                # Recheck on dispatch too. The job may have waited in the queue.
                pinned=s['reviewFile']
                L.require(lane=='classify' and ref==pinned['id'] and s['reviewBeforeMerge']
                          and file_preview(ledger,db,pinned,restoring=bool(recover))==pinned,'Selected file changed. Preview it again.')
            label = row['title'] or row['url'][:240]
            with self.lock,db:
                L.running()
                slot='host:'+L.domain(row['url']) if lane in ('file','register') else lane
                if self.full(slot):
                    self.deferred[job['id']]=slot
                    return 'queued','Waiting for a reader, publisher or archive slot.',0
                if lane=='classify':
                    opts=verification.model.OPTIONS[s['classModel']]
                    units=verification.sections.units(row,s.get('completeArchive'),repeat) if s.get('sectional') else 1
                    if not units:
                        return 'queued','Archive record already complete.',0
                    amount=units*opts['cents']
                    if recover:
                        prior=db.execute('SELECT * FROM verification_jobs WHERE id=? AND run=?',
                                         (recover['id'],job['id'])).fetchone()
                        L.require(prior and prior['units']==units,'Document size changed. Preview again.')
                        amount-=recover['saved']*opts['cents']//4
                    if batch_budget(db,batch)['left']<amount*10_000_000:
                        return 'paused',f'Insufficient remaining batch budget for classification #{ref}. Need ${amount/100:.2f} for {units} review unit(s). Edit budget and resume.',0
                    api_plan.check_expiry(s['grantUntil'])
                    key=self.keys[job['id']]
                    if recover:
                        classification=verification.resume_job(ledger,db,prior,row,s)
                        classification['retry']=self.retries.pop(job['id'],None)
                    else:
                        classification=verification.enqueue(db,job['id'],row,s,units)
                self.slots[job['id']]=slot
                step = log(db,job,lane,ref,label,'active',dict(id=ref,title=label,url=row['url'],
                             sha=row.get('sha'),pass_number=job['pass']))
                set_state(db,job['id'],'running',f'{lane.capitalize()} #{ref} · {label}')
            try:
                if lane=='classify':
                    outcome=verification.classify(ledger,db,classification,key,s['grantUntil'])
                else:
                    if lane=='store' and s.get('reviewBeforeMerge'):
                        with L.worker_write(ledger):
                            ledger.execute('BEGIN IMMEDIATE')
                            outcome=merge_queue.stage(ledger,row,job['id'])
                    elif lane=='process' and s.get('completeArchive') and (row['media'] or '').startswith('application/pdf'):
                        outcome=collect.do_work(ledger,lane,row,'auto')
                    else:
                        outcome = collect.do_work(ledger,lane,row)
                if lane=='file' and s.get('completeArchive') and outcome.get('unchanged'):
                    prior=unchanged_item(ledger,row)
                    if prior:
                        outcome['same_bytes']=prior
                if lane=='process':
                    outcome['needs_text']=L.get(ledger,'items',ref)['step']=='text_check'
                with db:
                    db.execute("UPDATE steps SET status='ok',detail=? WHERE id=?",(L.encode(outcome),step))
            except (Exception,SystemExit) as exc:
                self.failed_step(db,step,exc)
                L.running()
                if isinstance(exc,SystemExit) or shutil.disk_usage(L.STATE).free<intake.DOWNLOAD_DISK_RESERVE:
                    raise
                if lane=='classify' and db.execute('SELECT 1 FROM verification_calls WHERE job=?',(classification['id'],)).fetchone():
                    return 'paused','Classification stopped. Check usage and document before resuming. '+str(exc)[:200],0
                if flow=='advanced' and (seed or sum(x['status']=='error' for x in used)>=2):
                    return 'failed',str(exc)[:350],0
            finally:
                if lane in ('register','file'):
                    L.cancelled.get().wait(1.25)
        return 'queued','Checking the next eligible step',0

    def failed_step(self,db,step,exc):
        with db:
            status = 'interrupted' if L.cancelled.get().is_set() or L.paused() else 'error'
            db.execute('UPDATE steps SET status=?,detail=? WHERE id=?',(status,L.encode({'error':str(exc)[:500]}),step))

    def complete(self,job,reason):
        s = job['spec']
        if job['pass']<s['passes']:
            return 'waiting',reason+' Waiting for next pass.',time.time()+s['minutes']*60
        return 'finished',reason,0
