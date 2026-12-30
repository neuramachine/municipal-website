"""Local, persistent run controls. Bounded parallel work with one active run per municipality."""
from contextlib import closing, nullcontext
import json
from datetime import date, datetime
import shutil
import sqlite3
import threading
import time

import api_plan
import run_costs
import web_discovery
import archive_review
import merge_queue
import codex_plan
import codex_batch
import codex_review
import collect
import console_log
import exploration
import public_navigation
import pending_review
import intake
import ledger as L
import local_ocr
import mac_key
import meetings
import ocr_review
import scope
import verification
import review
import reader
import reclassify
from batch_candidate import approval, collection_run as fields, pricing, workflow as field_workflow

MAX_WORKERS = 50
DEFAULT_WORKERS = 4

SCHEMA = fields.SCHEMA + pending_review.QUEUE_SCHEMA + ocr_review.SCHEMA + """
CREATE TABLE IF NOT EXISTS desk_settings(name TEXT PRIMARY KEY,value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
 id INTEGER PRIMARY KEY,city TEXT NOT NULL,spec TEXT NOT NULL,status TEXT NOT NULL,
 created REAL,updated REAL,due REAL,pass INTEGER DEFAULT 1,plan TEXT,message TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON runs(city)
 WHERE status IN ('queued','running','waiting','pausing','stopping');
CREATE TABLE IF NOT EXISTS classification_routes(
 run INTEGER,item INTEGER,model TEXT,fallback INTEGER,PRIMARY KEY(run,item));
CREATE TABLE IF NOT EXISTS batches(run INTEGER PRIMARY KEY,batch INTEGER);
CREATE TABLE IF NOT EXISTS run_keychain(run INTEGER PRIMARY KEY,ref TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS batch_group ON batches(batch);
CREATE TABLE IF NOT EXISTS api_usage(run INTEGER PRIMARY KEY,input_tokens INTEGER,output_tokens INTEGER);
INSERT OR IGNORE INTO api_usage SELECT id,json_extract(plan,'$.input_tokens'),json_extract(plan,'$.output_tokens')
    FROM runs WHERE json_extract(plan,'$.provider')='responses' AND json_extract(plan,'$.input_tokens') IS NOT NULL;
CREATE TABLE IF NOT EXISTS extra_usage(run INTEGER PRIMARY KEY,input_tokens INTEGER,output_tokens INTEGER);
CREATE TABLE IF NOT EXISTS exploration_usage(step INTEGER PRIMARY KEY,run INTEGER,input_tokens INTEGER,output_tokens INTEGER);
CREATE INDEX IF NOT EXISTS exploration_run ON exploration_usage(run);
CREATE VIEW IF NOT EXISTS planner_totals AS
 SELECT run,input_tokens,output_tokens,1 calls FROM api_usage
 UNION ALL SELECT run,sum(input_tokens),sum(output_tokens),count(*) FROM exploration_usage GROUP BY run;
CREATE VIEW IF NOT EXISTS search_totals AS
 SELECT run,sum(input_tokens) input_tokens,sum(output_tokens) output_tokens,sum(calls) calls
 FROM (SELECT * FROM planner_totals UNION ALL SELECT *,1 FROM extra_usage) GROUP BY run;
CREATE VIEW IF NOT EXISTS usage_totals AS
 SELECT run,sum(input_tokens) input_tokens,sum(output_tokens) output_tokens,count(*) calls
 FROM (SELECT * FROM api_usage UNION ALL SELECT * FROM extra_usage) GROUP BY run;
CREATE TABLE IF NOT EXISTS steps(
 id INTEGER PRIMARY KEY,run INTEGER,pass INTEGER,at REAL,lane TEXT,ref INTEGER,
 label TEXT,status TEXT,detail TEXT);
CREATE INDEX IF NOT EXISTS by_run ON steps(run,pass);
CREATE TABLE IF NOT EXISTS link_outcomes(run INTEGER PRIMARY KEY,summary TEXT,reasons TEXT);
CREATE TABLE IF NOT EXISTS skipped_urls(run INTEGER,source INTEGER,PRIMARY KEY(run,source));
"""

def database():
    db=L.connect(L.STATE/'runs.sqlite3','rwc')
    db.execute('PRAGMA synchronous=FULL')
    return db

def prepare_control(db):
    # Work and History keep a consistent read snapshot while assembling results.
    # Budget reservations still serialize on BEGIN IMMEDIATE.
    mode=db.execute('PRAGMA journal_mode=WAL').fetchone()[0]
    L.require(mode=='wal','Collection run ledger requires SQLite WAL on local storage.')

def completed_reviews(db,run):
    # One durable row per original. An interrupted review still consumes a place
    # when it finishes, and reassessing a hold never counts the original twice.
    return db.execute("SELECT count(*) FROM field_work WHERE run=? AND (status!='active' OR message=?)",(run,fields.RETRY)).fetchone()[0]

def review_remaining(db,job):
    stop=job['spec'].get('_agentStop')
    return None if stop is None else max(0,stop-completed_reviews(db,job['id']))

def increase_limit(db,body):
    """Extend the authorized total without restarting a running classification."""
    ident,stop,extra=body.get('id'),body.get('previousLimit'),body.get('additional')
    L.require(all(type(n) is int and n>0 for n in (ident,stop,extra)) and stop+extra<=2**53-1,
              'Enter a positive whole number of additional classifications.')
    change=db.execute("""UPDATE runs SET spec=json_set(spec,'$._agentStop',?),updated=?
        WHERE id=? AND city=? AND status IN ('running','waiting','queued')
        AND json_extract(spec,'$.agentReview')=1 AND json_extract(spec,'$._agentStop')=?""",
        (stop+extra,time.time(),ident,body.get('city'),stop))
    L.require(change.rowcount==1,'Work or limit changed. Refresh Current work. If paused, choose Continue.')
    db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
               (ident,time.time(),'Classification limit increased',f'+{extra} · {stop+extra} total'))

def log(db,job,lane,ref,label,status,detail):
    return db.execute("""INSERT INTO steps(run,pass,at,lane,ref,label,status,detail)
            VALUES(?,?,?,?,?,?,?,?)""",(job['id'],job['pass'],time.time(),lane,ref,label,status,L.encode(detail))).lastrowid

def set_state(db,ident,status,message,due=0):
    if status=='paused':
        # A restored failed task must never be hidden while it can run again.
        db.execute("DELETE FROM desk_settings WHERE name=?",('deleted-result:'+str(ident),))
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
    if spec.get('paidOcr'):
        # Even signed-in classification needs an explicit shared API allowance for scans.
        return 1
    if 'classify' not in spec.get('lanes',[]) or codex_review.agent(spec['classModel']):
        return 0
    if spec.get('fieldReview'):
        return 1  # Minimum positive limit in cents. Exact document ceiling precedes inference.
    return verification.model.OPTIONS[spec['classModel']]['cents']

def initial_reserve(spec):
    if spec.get('economy'):
        return verification.sections.topic_cost(spec['classModel'])
    return class_reserve(spec)

def claimed_reviews(control,ledger,city=None):
    # Mirror fields.claim before selection. The claim still rechecks under lock.
    if city is None:
        claims=control.execute('SELECT item FROM field_work')
    else:
        # Workers only consider items in this city. Use the item's current
        # municipality, even if an older claim was made under a different one.
        ids=ledger.execute('SELECT json_group_array(id) FROM items WHERE city=?',(city,)).fetchone()[0]
        claims=control.execute('SELECT item FROM field_work WHERE item IN (SELECT value FROM json_each(?))',(ids,))
    seen={('classify',r[0]) for r in claims}
    paid={}
    for item,revision,busy in control.execute('''SELECT item,revision,status IN ('working','queued')
            FROM verification_jobs j WHERE status IN ('working','queued') OR EXISTS
            (SELECT 1 FROM verification_calls c WHERE c.job=j.id)'''):
        if busy:
            seen.add(('classify',item))
        else:
            paid.setdefault(item,set()).add(revision)
    if paid:
        for item,revision in ledger.execute('SELECT id,revision FROM items WHERE id IN (SELECT value FROM json_each(?))',
                                            (L.encode(list(paid)),)):
            if revision in paid[item]:
                seen.add(('classify',item))
    return seen


def pipeline_next(db,ledger,job):
    # Durable continuation across worker rotation, reloads and pauses. Already
    # attempted paid reviews are never replayed, including after a lost response.
    spec=job['spec']
    if 'classify' not in spec.get('lanes',[]):
        return None
    # No other source is started while this municipality has a continuation.
    # A completed classification (including a hold) ends the chain.
    row=db.execute("""SELECT lane,status,ref,json_extract(detail,'$.item') item,json_extract(detail,'$.same_bytes') duplicate FROM steps
        WHERE run=? AND lane IN ('file','process','classify') AND status!='interrupted'
        ORDER BY id DESC LIMIT 1""",(job['id'],)).fetchone()
    if not row or row['status']!='ok' or row['lane']=='classify':
        return None
    ref=row['item'] if row['lane']=='file' else row['ref']
    if not ref and spec.get('sectional') and row['lane']=='file' and not spec.get('outsideWeb'):
        ref=row['duplicate']
    if not ref or db.execute("""SELECT 1 FROM verification_jobs j
             WHERE run=? AND item=? AND EXISTS(SELECT 1 FROM verification_calls c WHERE c.job=j.id)""",
             (job['id'],ref)).fetchone():
        return None
    item=L.get(ledger,'items',ref)
    if item['city']!=spec['city'] or item['owner'] and item['expires']>time.time():
        return None
    if not scope.selected_original(spec, item):
        return None
    if spec.get('_archiveScope')=='new':
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            if scope.archived_hash(arc,item):
                return None
    if spec.get('fieldReview') and ('classify',ref) in claimed_reviews(db,ledger,spec['city']):
        return None
    if item['step'] in ('done','recover') and scope.archive_work(spec):
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            years=scope.years(ledger,spec) if spec.get('finishSaved') or spec.get('fieldReview') else None
            if not scope.archive_candidate(ledger,arc,item,spec,years):
                return None
        if spec.get('fieldReview') and db.execute('SELECT 1 FROM field_work WHERE item=?',(ref,)).fetchone():
            return None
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
    where="b.batch=?" if batch else "j.run=?" if run else "1"
    params=(batch or run,) if batch or run else ()
    # Rolling jobs have one shared hold, even when two different models
    # contributed usage. Historical jobs retain their original reservation.
    held=db.execute("""SELECT coalesce(sum(w.remaining),0) FROM review_windows w
        JOIN verification_jobs j ON j.id=w.job LEFT JOIN batches b ON b.run=j.run
        WHERE j.status='working' AND """+where,params).fetchone()[0]*10_000_000
    # Missing usage keeps both the normal reservation and the larger
    # output allowance, even after a timeout or server restart.
    held+=db.execute("""SELECT coalesce(sum(e.extra_cents),0) FROM extended_review_calls e
        JOIN verification_calls c ON c.job=e.job AND c.step=e.step
        JOIN verification_jobs j ON j.id=e.job LEFT JOIN batches b ON b.run=j.run
        WHERE c.inputs IS NULL AND """+where,params).fetchone()[0]*10_000_000
    for j in db.execute("""SELECT coalesce(m.model,j.model) model,w.job rolling,j.status,j.units,j.comparison,count(c.step)-count(c.inputs) missing,
         count(c.step) FILTER(WHERE instr(c.step,' / retry ')=0) started,
         coalesce(sum(c.inputs),0) i,coalesce(sum(c.outputs),0) o FROM verification_jobs j
         LEFT JOIN batches b ON b.run=j.run LEFT JOIN verification_calls c ON c.job=j.id
         LEFT JOIN review_windows w ON w.job=j.id LEFT JOIN review_rates m ON m.job=j.id AND m.step=c.step
         WHERE """+where+" GROUP BY j.id,coalesce(m.model,j.model)",params):
        if codex_review.agent(j['model']):
            continue
        rate=verification.model.OPTIONS[j['model']]
        cost=j['i']*round(rate['input']*1000)+j['o']*round(rate['output']*1000)
        inputs+=j['i']
        outputs+=j['o']
        spent+=cost
        # Count every unreported attempt, even after a retry. Reported calls
        # are already in spend. Only unstarted steps need another reservation.
        remaining=(1 if j['comparison'] else 4)*j['units']-j['started'] if j['status'] in ('working','queued') and not j['rolling'] else 0
        held+=(j['missing']+max(0,remaining))*rate['cents']*10_000_000//4
    f=db.execute("""SELECT coalesce(sum(j.spent),0),coalesce(sum(j.held),0),
           coalesce(sum(j.inputs),0),coalesce(sum(j.outputs),0) FROM field_work j
           LEFT JOIN batches b ON b.run=j.run WHERE """+where,params).fetchone()
    return spent+f[0],held+f[1],inputs+f[2],outputs+f[3]

def batch_budget(db,batch,*,editing=False):
    """Account for all members, even outside the history page. Use integer nanodollars."""
    # A desk-wide read includes manual reviews and scans, and hidden/paused runs.
    all_runs=batch is None
    spent=held=0
    limit=None
    editable=False
    for r in db.execute("""SELECT r.status,r.spec,a.input_tokens ai,a.output_tokens ao,
        e.input_tokens ei,e.output_tokens eo,
        (SELECT count(*) FROM steps WHERE run=r.id AND lane='codex' AND status!='auth_rejected' AND coalesce(label,'') NOT LIKE 'codex:%') planning,
        coalesce(a.calls,0) reported,
        EXISTS(SELECT 1 FROM steps WHERE run=r.id AND lane='investigate' AND status!='auth_rejected') investigating
        FROM batches b JOIN runs r ON r.id=b.run LEFT JOIN planner_totals a ON a.run=r.id
        LEFT JOIN extra_usage e ON e.run=r.id WHERE """+
        ("json_extract(r.spec,'$.provider')='responses'" if all_runs else "b.batch=?"),
        () if all_runs else (batch,)):
        spec=json.loads(r['spec'])
        if spec.get('provider')!='responses' and not class_reserve(spec) and not (spec.get('agentReview') and (editing or spec.get('budgetCents'))):
            return None
        limit=spec.get('budgetCents',0)
        editable |= r['status'] in ('queued','running','waiting','paused','pausing')
        if spec.get('provider')!='responses':
            continue
        for name,i,o,started in [('model','ai','ao','planning'),('investigator','ei','eo','investigating')]:
            if not spec.get(name):
                continue
            price_in,price_out,reserve=api_plan.RATES[spec[name]]
            if r[i] is not None:
                spent+=r[i]*round(price_in*1000)+r[o]*round(price_out*1000)
            if spec.get('explore'):
                held+=max(0,r[started]-r['reported'])*reserve*10_000_000
            elif r[i] is None and r[started]:
                # An unreported or in-flight call may still incur the full cost.
                held+=reserve*10_000_000
    if not all_runs and limit is None:
        return None
    cost=inflight=0
    if all_runs or class_reserve(spec) or spec.get('agentReview'):
        cost,inflight,_,_=class_usage(db,batch=batch)
        held+=inflight
        spent+=cost
    scan=db.execute("""SELECT coalesce(sum(spent),0),coalesce(sum(held),0)
        FROM scan_calls"""+("" if all_runs else " JOIN batches USING(run) WHERE batch=?"),
        () if all_runs else (batch,)).fetchone()
    spent+=scan[0]
    held+=scan[1]
    if all_runs:
        return dict(spent=spent,held=held)
    unlimited = db.execute('SELECT 1 FROM desk_settings WHERE name=?',
                           (f'unlimited-classification-{batch}',)).fetchone()
    limited_spend=spent+held-(cost+inflight if unlimited else 0)
    return dict(unlimitedClassification=bool(unlimited),limit=limit,until=spec.get('grantUntil',''),
                source=source_choice(spec),spent=spent,held=held,left=max(0,limit*10_000_000-limited_spend),
                limitedSpend=limited_spend,editable=editable)


def api_credit(db):
    """One API organization per Desk. The operator's balance already reflects earlier spend."""
    settings=dict(db.execute("SELECT name,value FROM desk_settings WHERE name LIKE 'credit-%'"))
    totals=batch_budget(db,None)
    if not settings:
        return dict(revision=0,**totals)
    until=date.fromordinal(settings['credit-until']).isoformat() if settings['credit-until'] else ''
    if until and settings.get('credit-minute'):
        hour,minute=divmod(settings['credit-minute'],60)
        until+=f'T{hour:02}:{minute:02}'
    expired=api_plan.cutoff_reached(until)
    used=max(0,totals['spent']-settings['credit-spent'])
    remaining=max(0,settings['credit-cents']*10_000_000-used)
    return dict(revision=settings['credit-revision'],checked=settings['credit-at'],
                cents=settings['credit-cents'],until=until,expired=expired,
                used=used,remaining=remaining,available=0 if expired else max(0,remaining-totals['held']),**totals)


def confirm_credit(db,body,until):
    """Refresh explicitly. An old preview must never reset spend in a newer estimate."""
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    previous=api_credit(db)
    cents=body.get('availableCents')
    L.require(type(cents) is int and 0<=cents<=900_000_000,'Enter the current API credit in USD.')
    L.require(type(body.get('creditRevision')) is int and body['creditRevision']==previous['revision'],
              'The API balance changed. Refresh and check the new estimate.')
    api_plan.check_expiry(until)
    stop=datetime.fromisoformat(until) if until else None
    settings={'credit-cents':cents,'credit-until':stop.toordinal() if stop else 0,
              'credit-minute':stop.hour*60+stop.minute if stop else 0,
              'credit-at':int(time.time()),'credit-spent':previous['spent'],
              'credit-revision':previous['revision']+1}
    db.executemany('INSERT OR REPLACE INTO desk_settings VALUES(?,?)',settings.items())


def credit_left(db):
    """Call inside the same write transaction as each new reservation."""
    if not db.execute("SELECT 1 FROM desk_settings WHERE name='credit-revision'").fetchone():
        return None
    credit=api_credit(db)
    return -1-credit['held'] if credit['expired'] else credit['remaining']-credit['held']


CREDIT_PAUSE='Insufficient estimated API credit or expired cutoff. Check OpenAI Billing, update the Desk balance and resume.'


def funded_budget(db,batch):
    budget=batch_budget(db,batch)
    if budget:
        budget['creditLeft']=credit_left(db)
        if budget.get('unlimitedClassification') and (
                api_credit(db).get('expired') or api_plan.cutoff_reached(budget['until'])):
            raise fields.NoFunds('API cutoff reached')
    return budget


def priced_documents(db,batch):
    return db.execute("""SELECT count(DISTINCT item) FROM (
        SELECT run,item FROM field_work WHERE spent>0
        UNION ALL SELECT run,item FROM verification_jobs WHERE model NOT LIKE 'codex%' AND EXISTS
            (SELECT 1 FROM verification_calls WHERE job=verification_jobs.id AND inputs IS NOT NULL)
        UNION ALL SELECT run,item FROM scan_calls WHERE inputs IS NOT NULL
        ) JOIN batches USING(run) WHERE batch=?""",(batch,)).fetchone()[0]


def source_choice(spec):
    if not spec.get('agentReview'):
        return ''
    if codex_review.agent(spec['classModel']):
        return 'codex'
    return 'apiFirst' if spec.get('codexFallback') else 'api'


def bind_access(db,ids,body):
    """An explicit temporary replacement also revokes any old restart binding."""
    if not ids:
        return
    db.executemany('DELETE FROM run_keychain WHERE run=?',((i,) for i in ids))
    if body.get('_macRef'):
        db.executemany('INSERT INTO run_keychain VALUES(?,?)',((i,body['_macRef']) for i in ids))


def collection_classification(spec):
    """Normal collection jobs use classification without a Desk spending cap."""
    return 'classify' in spec.get('lanes',[]) and not spec.get('reviewFile')


def classification_budget(db,batch):
    budget=batch_budget(db,batch)
    if budget['unlimitedClassification']:
        if api_credit(db).get('expired') or api_plan.cutoff_reached(budget['until']):
            raise verification.BudgetPause('API cutoff reached. Check the stop time in Funding.')
        return None
    return budget


def funding_reason(credit,budget,*,connected=True,minimum=1,classification=False):
    """Why a new API request cannot start. Exact reservations still apply at dispatch."""
    reasons=[]
    uncapped=classification and budget.get('unlimitedClassification')
    if credit.get('expired'):
        reasons.append('Desk cutoff reached')
    elif not uncapped and credit['revision'] and credit['available']<minimum*10_000_000:
        reasons.append('Insufficient Desk balance after reservations')
    if api_plan.cutoff_reached(budget['until']):
        reasons.append('Batch cutoff reached')
    if not uncapped and budget['left']<minimum*10_000_000:
        reasons.append('Batch limit too low for the next request')
    if not connected:
        reasons.append('API key disconnected')
    return ' · '.join(reasons)


def classification_waits_for_codex(spec, hold, api_unavailable=False):
    return bool(hold and spec.get('agentReview') and (
        spec['classModel']==scope.AGENT_CODEX_MODEL or
        spec.get('codexFallback') and api_unavailable
    ))


def signed_readers(first,consent):
    """Check the actual PDF readers and the full-document reader before starting."""
    if first not in (pricing.SOL, pricing.LUNA, pricing.TERRA):
        return codex_review.resolve(scope.AGENT_CODEX_MODEL,'low',consent)
    L.require(consent is True,'Confirm use of your signed-in Codex allowance.')
    available={(v['name'],e) for v in codex_plan.models() for e in v['efforts']}
    # A Sol run can contain both native and locally recognized PDFs.
    config=field_workflow.catalogue_models(text_first=True,first=pricing.TERRA if first==pricing.SOL else first)
    readers=[config['initial'],config['independent'],config['adjudicate'],field_workflow.models()['initial']]
    if first==pricing.SOL:
        readers.append(field_workflow.sol_models()['conflict'])
    for model,effort in readers:
        L.require((model,effort) in available,
                  f'Codex does not offer {model} at {effort} effort. Check the classification provider.')
    return scope.AGENT_CODEX_MODEL


def adjust_budget(db,body):
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    batch,amount=body.get('batch'),body.get('cents')
    L.require(type(batch) is int and type(amount) is int and 0<=amount<=10000000,'Enter a valid batch limit.')
    current=batch_budget(db,batch,editing=True)
    L.require(current and current['editable'],'No editable API batch found.')
    L.require(body.get('previous')==current['limit'],'Budget changed. Refresh before editing.')
    until=body.get('grantUntil',current['until'])
    choice=body.get('source',current['source'])
    L.require(amount or current['unlimitedClassification'] or choice=='codex' and not current['limit'],
              'Enter a positive API limit.')
    if 'grantUntil' in body or 'source' in body:
        L.require(body.get('previousUntil')==current['until'] and body.get('previousSource')==current['source'],
                  'Settings changed. Refresh before editing.')
    if until!=current['until']:
        api_plan.check_expiry(until)
    unlimited=current['unlimitedClassification']
    L.require(amount*10_000_000>=current['limitedSpend'] or unlimited and amount==current['limit'],
              'Limit below spent or reserved amount.')
    changed=choice!=current['source']
    connect=body.get('connectAPI') is True
    if changed:
        L.require(current['source'] and choice in ('api','apiFirst','codex') and body.get('shareOriginals') is True,
                  'Confirm the classification source.')
        if choice!='api':
            for first, in db.execute('''SELECT DISTINCT json_extract(r.spec,'$.catalogueModel')
                      FROM batches b JOIN runs r ON r.id=b.run WHERE b.batch=?''',(batch,)):
                signed_readers(first,body.get('allowCodex'))
    if connect or changed and choice!='codex':
        L.require(choice in ('api','apiFirst') and current['source'] and body.get('shareOriginals') is True,
                  'Confirm API access for this batch.')
        api_plan.check_expiry(until)
        api_plan.authorize(body,0 if unlimited else 1)
        if body.get('refreshCredit') is True:
            L.require(body.get('confirmed') is True,'Confirm the updated Desk balance and cutoff.')
            confirm_credit(db,body,body.get('deskUntil'))
            body=dict(body,creditRevision=body['creditRevision']+1)
        check_balance(db,body,until,0 if unlimited else 1)
    ids=[]
    for ident,raw in db.execute('SELECT id,spec FROM runs JOIN batches ON run=id WHERE batch=?',(batch,)).fetchall():
        spec=json.loads(raw)
        L.require(source_choice(spec)==current['source'] and spec.get('grantUntil','')==current['until'],
                  'Batch settings differ. Refresh before editing.')
        if changed or connect:
            spec.pop("_resumeSigned",None)
        if changed:
            # Keep the original contract for interrupted and recoverable files.
            db.execute("""INSERT OR IGNORE INTO classification_routes
                SELECT run,item,?,? FROM field_work WHERE run=?""",
                (spec['classModel'],int(spec.get('codexFallback',False)),ident))
            spec.update(classModel=scope.AGENT_CODEX_MODEL if choice=='codex' else 'gpt-6.2-sol',
                        codexFallback=choice=='apiFirst')
        if (changed or connect) and choice!='codex' and db.execute("SELECT 1 FROM runs WHERE id=? AND status IN ('running','queued','waiting','paused','pausing')",(ident,)).fetchone():
            ids.append(ident)
        spec.update(budgetCents=amount,grantUntil=until)
        db.execute('UPDATE runs SET spec=? WHERE id=?',(L.encode(spec),ident))
    db.execute("""INSERT INTO transcript(run,at,event,body)
        SELECT run,?,'Batch limit changed',? FROM batches WHERE batch=?""",
        (time.time(),L.encode(dict(previousCents=current['limit'],budgetCents=amount,previousUntil=current['until'],grantUntil=until,
                                  previousSource=current['source'],source=choice,unlimitedClassification=unlimited)),batch))
    return ids

def start_reserve(spec,count=1):
    # One-off reclassification is quoted as a fixed job. Collections reserve as they go.
    if collection_classification(spec):
        # API-first can use signed-in Codex. Search and paid OCR apply their
        # own limits when dispatching a paid request.
        if spec.get('codexFallback'):
            return 0
        return count*api_plan.allowance(spec)+int(bool(count and spec.get('paidOcr')))
    if spec.get('reviewFile') and class_reserve(spec):
        return spec['budgetCents'] if count else 0
    return count*api_plan.allowance(spec)+(initial_reserve(spec) if count else 0)


def check_balance(db,body,until,minimum):
    """Only the first confirmation sets the balance. Later launches cannot replenish it."""
    balance=api_credit(db)
    revision=body.get('creditRevision',balance['revision'])
    L.require(type(revision) is int and revision==balance['revision'],
              'API balance changed. Reopen the preview before starting.')
    if not revision:
        confirm_credit(db,dict(body,creditRevision=0),'')
        balance=api_credit(db)
    L.require(not balance['expired'] and balance['available']>=minimum*10_000_000,CREDIT_PAUSE)


def worker_limit(db, name="workers"):
    row=db.execute("SELECT value FROM desk_settings WHERE name=?",(name,)).fetchone()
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

def publisher_backoff(ledger,used,seen):
    """One pass per municipality. A TCP probe cannot prove TLS or HTTP recovery."""
    if not any(r['access_failure'] for r in used):
        return {}
    sources=[r for r in used if r['lane'] in ('file','register') and r['status'] in ('ok','error')]
    hosts={ref:intake.urlsplit(url).hostname for ref,url in ledger.execute(
        "SELECT id,url FROM sources WHERE id IN (SELECT value FROM json_each(?))",
        (L.encode([r['ref'] for r in sources]),))}
    streaks={}
    tls_failures=('TLS certificate','TLS handshake')
    # Reconsider each failed TLS source once when due. Scope filters, source
    # status and per-link due times still apply. Never repeat a 403.
    tried=set()
    for row in sources:
        ref=row['ref']
        host=hosts.get(ref)
        reason=row['access_failure']
        if reason in tls_failures and ref not in tried and row['at']+1800<=time.time():
            seen.discard((row['lane'],ref))
        elif ref in tried:
            seen.add((row['lane'],ref))
        tried.add(ref)
        if not reason:
            streaks.pop(host,None)
            continue
        previous,count,_=streaks.get(host,(None,0,0))
        streaks[host]=(reason,count+1 if reason==previous else 1,row['at'])
    blocked={}
    for host,(reason,count,at) in streaks.items():
        threshold=2 if reason in tls_failures else 3
        # After the wait, the next normal eligible request tests recovery.
        # Never reissue a forbidden request or spend attempts on skipped URLs.
        if count>threshold:
            blocked[host]=(reason,None)
        elif count==threshold and at+1800>time.time():
            blocked[host]=(reason,at+1800)
    return blocked


def temporary_source_error(detail):
    if 'temporarySourceError' in detail:
        return detail['temporarySourceError'] is True
    # Earlier saved steps only retained the exception text.
    message=detail.get('error','')
    if message.startswith('HTTP Error '):
        return message.split(':',1)[0] in {f'HTTP Error {code}' for code in intake.TRANSIENT_HTTP}
    return any(reason in message.lower() for reason in (
        'timed out','connection reset by peer','connection refused','network is unreachable',
        'remote end closed connection without response','temporary failure in name resolution'))


def retry_timeouts(control,ledger,job,seen,*,outages=None,exhausted=None):
    """Recover temporary publisher failures from durable source and step records."""
    now=time.time()
    pending=[]
    cooling={}
    groups={}
    for lane,ref,at,detail in control.execute("""
        SELECT lane,ref,at,detail FROM steps WHERE id IN (
            SELECT max(id) FROM steps WHERE run=? AND pass=? AND lane IN ('file','register')
            AND status!='interrupted' GROUP BY lane,ref) AND status='error'""",
        (job['id'],job['pass'])):
        detail=json.loads(detail)
        if not temporary_source_error(detail):
            continue
        source=ledger.execute("SELECT url,status,attempts,due,kind FROM sources WHERE id=? AND city=?",
                              (ref,job['city'])).fetchone()
        if not source or not source['attempts']:
            continue
        member=source['status']=='check' and job.get('spec',{}).get('publisherNetwork') and ledger.execute(
            """SELECT 1 FROM events WHERE entity='source' AND ref=? AND action='publisher_permission'
               AND json_extract(info,'$.run')=?""",(ref,job['id'])).fetchone()
        if source['status']!='ready' and not member:
            if exhausted is not None and source['status']=='failed':
                exhausted.add(ref)
            continue
        if source['due']<=now:
            seen.discard((lane,ref))
        else:
            pending.append(source['due'])
        url=source['url']
        parts=intake.urlsplit(url)
        if parts.scheme=='https' and parts.netloc==parts.hostname:
            # Respect a publisher's explicit throttle across its other links.
            if source['due']>now and (detail.get('publisherThrottle')
                    or detail.get('error','').startswith('HTTP Error 429:')):
                cooling[parts.hostname]=max(cooling.get(parts.hostname,0),source['due'])
            groups.setdefault(parts.hostname,[]).append((at,lane,ref,source['due'],url))
    for host,rows in groups.items():
        # A successful read on the same origin ends a previous outage.
        since=min(r[0] for r in rows)
        last_ok=ledger.execute("""SELECT max(last) FROM sources WHERE city=? AND attempts=0
            AND sha IS NOT NULL AND last>? AND url LIKE ?""",(job['city'],since,'https://'+host+'/%')).fetchone()[0] or 0
        checks=list(control.execute("""SELECT at,body FROM transcript WHERE run=? AND event='Connection check'
              AND at>=? ORDER BY at DESC""",(job['id'],since)))
        checks=[(at,data) for at,body in checks if (data:=json.loads(body))['host']==host]
        recovered=max((at for at,data in checks if data['ok']),default=0)
        last_ok=max(last_ok,recovered)
        failed=[r for r in rows if r[0]>last_ok]
        if len(failed)<2:
            continue
        latest,_,_,_,url=max(failed)
        resume=control.execute("""SELECT max(at) FROM transcript WHERE run=? AND event='queued'
                             AND body='Resuming saved settings'""",(job['id'],)).fetchone()[0] or 0
        misses=[at for at,data in checks if at>max(latest,resume) and not data['ok']]
        due=max(latest+1800,max(r[3] for r in failed))
        if misses:
            due=max(due,misses[0]+(1800 if len(misses)==1 else 7200))
        if len(misses)>=3:
            due=0
        cooling[host]=due
        if outages is not None:
            outages[host]=(url,due,len(misses))
    return pending,cooling


def interrupted_discovery(db,ident,spec,plan):
    """Only a paused signed-in navigation turn can be explicitly repeated."""
    if not scope.discover(spec) or (plan and not plan.get('discovery',{}).get('nextRound')):
        return None
    row=db.execute("""SELECT id,status FROM steps WHERE run=? AND lane='codex'
                      ORDER BY id DESC LIMIT 1""",(ident,)).fetchone()
    return row[0] if row and row[1]=='interrupted' else None


def resume_check(db,ident,spec,plan,*,legacy_auth=False,credit=None,retry_step=None):
    """Use the same eligibility rules in history and in the locked Resume command."""
    if db.execute("""SELECT 1 FROM runs WHERE city=? AND status IN
            ('running','queued','waiting','pausing','stopping')""",(spec['city'],)).fetchone():
        return 'Another run for this municipality is active.',None
    recovered=None
    discovery=(plan or {}).get('discovery',{})
    # A failed ranking turn may have been sealed while ordinary downloads
    # continued. Resumption can drain that work, never repeat the planner.
    held=discovery.get('heldStep') if discovery.get('stop') and not discovery.get('nextRound') else None
    if (spec.get('explore') or discovery) and db.execute("""SELECT 1 FROM steps WHERE run=? AND lane='codex'
            AND status NOT IN ('ok','auth_rejected','retry_authorized') AND id!=?
            AND NOT (id=? AND status='error')""",(ident,retry_step or -1,held or -1)).fetchone():
        return 'Exploration was interrupted. Review usage before authorizing a new search.',None
    lane='investigate' if plan else 'codex'
    if not plan or spec.get('investigator') and 'followup' not in plan:
        steps=list(db.execute("SELECT status,detail FROM steps WHERE run=? AND lane=? AND status NOT IN ('auth_rejected','retry_authorized') AND id!=?",(ident,lane,retry_step or -1)))
        if legacy_auth:
            table='extra_usage' if plan else 'api_usage'
            if (len(steps)!=1 or steps[0][0]!='error' or
                    json.loads(steps[0][1]).get('error')!=api_plan.LEGACY_AUTH or
                    db.execute(f'SELECT 1 FROM {table} WHERE run=?',(ident,)).fetchone()):
                return 'Cannot confirm the rejected search request.',None
        elif steps:
            if spec.get('provider')=='responses' and len(steps)==1 and (
                    steps[0][0]=='interrupted' or (steps[0][0]=='error' and
                    json.loads(steps[0][1]).get('error')=='Unknown Codex register')):
                receipt=completed_response(db,ident,spec,lane)
                if receipt:
                    recovered=combined_plan(plan,receipt)
            if not recovered:
                return 'Planning was interrupted. Review usage and use settings to authorize a new run.',None
    if (needs_key(spec,recovered or plan) or pinned_api(db,ident)) and not can_run_signed(db,ident,spec,recovered or plan,credit=credit):
        try:
            api_plan.check_expiry(spec['grantUntil'])
        except ValueError as exc:
            return str(exc),None
    return '',recovered

def editable_models(spec,plan,pending):
    # A completed plan has already spent its allowance. Repricing it would also
    # change historical batch costs. Only offer stages that can still run.
    fields={}
    if spec.get('classModel') and not spec.get('fieldReview') and not (spec.get('reviewFile') and pending):
        fields['classModel']='codex' if codex_review.agent(spec['classModel']) else 'api'
    if not plan and not spec.get('outsideWeb') and (spec.get('model') or ('register' in spec['lanes'] and not spec.get('history')
                     and not (spec.get('seed') and spec.get('workflow')=='advanced' and spec['limit']==1))):
        fields['model']='api' if spec.get('provider')=='responses' else 'codex'
    if spec.get('investigator') and 'followup' not in (plan or {}):
        fields['investigator']='api'
    return fields

def change_models(db,job,spec,plan,pending,body,models):
    changes=body['modelChanges']
    allowed=editable_models(spec,plan,pending)
    L.require(isinstance(changes,dict) and changes and changes.keys()<=allowed.keys()
              and not body.get('diagnoseJob'),'Choose a model for an unfinished stage.')
    old=spec.copy()
    for field,choice in changes.items():
        L.require(isinstance(choice,dict) and set(choice)=={'name','effort'}
                  and all(isinstance(v,str) for v in choice.values()),'Invalid model selection.')
        name,effort=choice['name'],choice['effort']
        classifier=field=='classModel'
        if allowed[field]=='codex':
            L.require(body.get('allowCodex') is True and any(
                m['name']==name and effort in m['efforts'] for m in models),
                'Load available Codex models and choose a supported effort.')
            if classifier:
                name='codex:'+name
            else:
                spec['provider']='codex'
        else:
            rates=verification.model.OPTIONS if classifier else api_plan.RATES
            L.require(body.get('allowAPI') is True and name in rates and effort in verification.model.EFFORTS,
                      'Confirm an available API model and reasoning level.')
        spec[field]=name
        spec['classEffort' if classifier else 'effort']=effort
    if 'investigator' in changes and 'model' in changes:
        L.require(changes['investigator']['effort']==changes['model']['effort'],'Search stages share one effort.')
    # A search-only API run reserves the planner allowance at authorization.
    # Its stored key must not silently authorize a larger reservation.
    if api_plan.allowance(spec)>api_plan.allowance(old) and not class_reserve(spec):
        L.require(body.get('availableCents') is not None,'Confirm remaining API credit for the increased search allowance.')
    diff={k:[old.get(k),v] for k,v in spec.items() if old.get(k)!=v}
    if diff:
        db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                   (job['id'],time.time(),'Models changed',L.encode(diff)))

def restorable(db,job):
    # The previous controller marked innocent peers failed on a local validation error.
    # Never revive a user stop, an unrelated failure, or an unverified planning request.
    if job['status']!='failed':
        return False
    if job['message']=='database is locked' and job['spec'].get('fieldReview'):
        # Earlier controllers could also fail to log a lock after saving the
        # response. Only offer Restore after reconciliation, never auto-resume.
        return bool(db.execute("""SELECT 1 FROM field_work f JOIN steps s
            ON s.run=f.run AND s.ref=f.item WHERE f.run=? AND f.status='active'
            AND f.held=0 AND coalesce(f.message,'')!='Check saved review and billing'
            AND s.lane='classify' AND s.status='interrupted'""",(job['id'],)).fetchone())
    if job['spec'].get('provider')!='responses':
        return False
    return job['message'] in (api_plan.LEGACY_AUTH,'Unknown Codex register',
            'Batch halted after API error. Review usage and start a fresh run.',
            'Batch halted after API error. Review usage before a fresh run.')

def old_attachment_steps(db,condition,args):
    """Identify old HTTP-200 file successes that captured HTML inspection pages."""
    rows=db.execute(f"""SELECT s.id,s.ref,json_extract(s.detail,'$.item') AS delivery,
        json_extract(s.detail,'$.same_bytes') AS duplicate
        FROM steps s WHERE s.lane='file' AND s.status='ok' AND ({condition})
        AND (json_extract(s.detail,'$.step')='inspect' OR json_extract(s.detail,'$.same_bytes') IS NOT NULL)""",
        args).fetchall()
    if not rows:
        return []
    refs=list({r['delivery'] or r['duplicate'] for r in rows if r['delivery'] or r['duplicate']})
    pages=set()
    with closing(L.ledger('ro')) as ledger:
        for start in range(0,len(refs),500):
            chunk=refs[start:start+500]
            placeholders=','.join('?' for _ in chunk)
            pages.update(r[0] for r in ledger.execute(f"""SELECT id FROM items
                WHERE id IN ({placeholders}) AND {L.attachment_page()}""",chunk))
    return [r for r in rows if (r['delivery'] or r['duplicate']) in pages]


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
        count(*) FILTER(WHERE status='ok' AND lane='file' AND json_extract(detail,'$.reused_source') IS NOT NULL) reused,
        count(*) FILTER(WHERE status='ok' AND lane='process') processed,
        count(*) FILTER(WHERE status='ok' AND lane='classify' AND json_extract(detail,'$.classified')=1) classified,
        count(*) FILTER(WHERE status='ok' AND lane IN ('classify','store') AND json_extract(detail,'$.readback') IS NOT NULL) stored,
        max(at) latest
        FROM batches b JOIN steps s ON b.run=s.run WHERE b.batch=? AND s.at>=?""",
        (batch,resumed or 0)).fetchone())
    old=old_attachment_steps(db,"s.run IN (SELECT run FROM batches WHERE batch=?) AND s.at>=?",
                             (batch,resumed or 0))
    stats['files']-=sum(r['delivery'] is not None for r in old)
    stats['duplicates']-=sum(r['duplicate'] is not None for r in old)
    stats['completed']-=len(old)
    stats['errors']+=len(old)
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
    excluded={r['id'] for r in old_attachment_steps(db,'s.run=?',(run,))}
    for row in db.execute("""SELECT id,lane,status,ref,json_extract(detail,'$.item') delivery,
            json_extract(detail,'$.same_bytes') duplicate FROM steps WHERE run=?
            AND ((lane='file' AND status='ok') OR lane IN ('process','store','classify')) ORDER BY id DESC""",(run,)):
        if row['id'] in excluded:
            continue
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

def recovery(db,run,selected=None):
    pending=verification.interrupted(db,run,selected)
    if pending:
        with closing(L.ledger('ro')) as ledger:
            item=L.get(ledger,'items',pending['item'])
        # A separate job can finish the same original while this one is paused.
        pinned=json.loads(db.execute('SELECT spec FROM runs WHERE id=?',(run,)).fetchone()[0]).get('reviewFile',{})
        if pinned.get('reclassify'):
            return pending if pinned['revision']==item['revision'] else None
        if item['step'] in ('merge','rejected','closed','store',approval.STORING):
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
    if item['step'] in ('initial','review_failed','merge','rejected',approval.STORING):
        L.require(not control.execute("SELECT 1 FROM field_work WHERE item=?",(ident,)).fetchone(),
                  'This file already has a managed review. Open its source run or held evidence.')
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

def link_outcomes(db,ledger,job,at):
    """Reconcile each discovered file link once. Register pages are not documents."""
    s=job['spec']
    ys=scope.years(ledger,s)
    attempted={r['ref']:r for r in db.execute(
        "SELECT ref,status,detail FROM steps WHERE run=? AND lane='file' ORDER BY id",(job['id'],))}
    touched=history_ids(db,job['id'])
    reasons={}
    counts={}
    candidates=set()
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        for row in ledger.execute("""SELECT id,title,url,years,hints,status,kind,origin,due,last,attempts FROM sources
                WHERE city=? AND kind IN ('file','article') AND json_extract(proof,'$.run')=?""",
                (s['city'],job['id'])):
            if row['id'] in attempted:
                attempt=attempted[row['id']]
                detail=json.loads(attempt['detail'] or '{}')
                if detail.get('reused_source'):
                    reason='reused'
                elif detail.get('unavailable') or intake.unavailable_source(ledger,row['id']):
                    reason='unavailable'
                elif detail.get('attachment_page') or (ref:=detail.get('item') or detail.get('same_bytes')) and ledger.execute(
                        f"SELECT 1 FROM items WHERE id=? AND {L.attachment_page()}",(ref,)).fetchone():
                    reason='review'
                else:
                    reason='checked' if attempt['status']=='ok' else 'failed'
            elif 'file' not in s['lanes'] and not s.get('explore'):
                reason='discovery'
            elif row['status']!='ready':
                reason='blocked'
            else:
                reason=scope.file_decision(ledger,arc,dict(row),s,ys,job.get('plan') or {},at)
                if reason in ('retry','tried','scheduled','fetch') and intake.unavailable_source(ledger,row['id']):
                    reason='unavailable'
                if s.get('explore') and reason=='fetch':
                    address=L.request_url(row['url'])
                    reason='repeated' if address in candidates else 'candidate'
                    candidates.add(address)
                if reason in ('review','local','complete','deferred') and touched and any(
                        r[0] in touched for r in ledger.execute('SELECT item FROM links WHERE city=? AND url=?',
                                                               (s['city'],row['url']))):
                    reason='reused'
            reasons[str(row['id'])]=reason
            counts[reason]=counts.get(reason,0)+1
    unresolved=sum(counts.get(key,0) for key in ('blocked','failed','unavailable','retry','fetch','local','deferred','review','protected'))
    return dict(counts=counts,unresolved=unresolved),reasons


def completion(db,job):
    with closing(L.ledger('ro')) as ledger, closing(L.connect(L.ARCHIVE,'ro')) as arc:
        return _completion(db,job,ledger,arc)


def _completion(db,job,ledger,arc):
    ids=history_ids(db,job['id'])
    pending=waiting=rejected=held_reviews=storing=field_imports=0
    outside={r[0] for r in db.execute('''SELECT ref FROM steps WHERE run=? AND lane='classify'
              AND json_extract(detail,'$.stage')='outside' ''',(job['id'],))}
    if job['spec'].get('fieldReview'):
        outside.update(fields.skipped_ids(db,job['id']))
    job['outside']=len(outside)
    if ids:
        held={r['item'] for r in merge_queue.held_rows(ledger,db,arc,job['city'],ids)}
        held_reviews=len(held)
        for ident in ids-outside:
            if ident in held:
                pending+=1
                continue
            item=ledger.execute("SELECT doc,sha,step,stage,receipt FROM items WHERE id=? AND city=?",
                                (ident,job['city'])).fetchone()
            if item and item['step']=='meeting_skip':
                job['outside']+=1
                continue
            if item and item['step']==approval.STORING:
                storing+=1
                continue
            if item and item['step']=='merge':
                waiting+=1
                continue
            if item and item['step']=='rejected':
                rejected+=1
                continue
            if item and (item['step']!='done' or item['stage']!='stored'):
                item=None
            row=item and arc.execute("""SELECT metadata_json,text_pages FROM documents WHERE id=? AND sha256=?
                    AND municipality=? AND retrieval_status!='sealed_not_opened'""",
                    (item['doc'],item['sha'],job['city'])).fetchone()
            receipt=json.loads(item['receipt'] or '{}') if item else {}
            field=bool(row and receipt.get('verification')==approval.FORMAT and receipt.get('document_id')==item['doc'])
            if field:
                field_imports+=1
            metadata=json.loads(row[0] or '{}') if row else {}
            general=(metadata.get('collection_evidence') or {}).get('policy')==approval.agent.review.ARCHIVE_POLICY
            if not row or not general and ((not row['text_pages'] and not field) or archive_review.gaps(metadata)):
                pending+=1
    job.update(waitingMerge=waiting,awaitingStorage=storing,fieldImports=field_imports,rejected=rejected,heldReviews=held_reviews)
    job['localFiles']=len(ids)
    job['incomplete']=pending
    if job['status'] in ('finished','incomplete'):
        report=db.execute('SELECT summary FROM link_outcomes WHERE run=?',(job['id'],)).fetchone()
        if report:
            job['linksReport']=json.loads(report[0])
        elif not ids and job['results']['links'] and 'file' in job['spec']['lanes']:
            # Earlier versions did not record per-link decisions. Do not
            # manufacture deliveries or modify those historical receipts.
            with closing(L.ledger('ro')) as ledger:
                summary,_=link_outcomes(db,ledger,job,job['updated'])
            job['linksReport']=dict(summary,reconstructed=True)
        # Preserve the full error count in Activity. A later successful retry
        # of the same operation should not turn a pending approval into a gap.
        unresolved=job['failures'] and db.execute('''SELECT 1 FROM steps e WHERE e.run=? AND e.status='error'
            AND NOT EXISTS (SELECT 1 FROM steps ok WHERE ok.run=e.run AND ok.lane=e.lane
                AND ok.ref IS e.ref AND ok.id>e.id AND ok.status='ok') LIMIT 1''',(job['id'],)).fetchone()
        if job['failures'] and not unresolved:
            old=old_attachment_steps(db,'s.run=?',(job['id'],))
            if old:
                excluded={r['id'] for r in old}
                refs={r['ref'] for r in old}
                latest={r['ref']:r for r in db.execute("""SELECT id,ref,status,detail FROM steps
                    WHERE run=? AND lane='file' ORDER BY id""",(job['id'],)) if r['ref'] in refs}
                unresolved=any(r['id'] in excluded or r['status']!='ok' or not (
                    (data:=json.loads(r['detail'] or '{}')).get('item') or data.get('same_bytes'))
                    for r in latest.values())
        gaps=pending or rejected or unresolved or job.get('linksReport',{}).get('unresolved')
        job['completion']='Coverage incomplete' if job['status']=='incomplete' else 'Finished with gaps' if gaps else 'Awaiting storage' if storing else 'Awaiting review' if waiting else 'Fully classified' if ids-outside else 'Finished'
        if job['spec'].get('reviewFile',{}).get('reclassify') and db.execute(
                "SELECT 1 FROM verification_jobs WHERE run=? AND status='held'",(job['id'],)).fetchone():
            job['completion']='Previous result kept'

def change_results(db,body):
    """Delete from Results only. Run IDs are also source, review and billing references."""
    ids=body.get('ids')
    L.require(isinstance(ids,list) and 1<=len(ids)<=500 and
              all(type(i) is int and i>0 for i in ids) and len(set(ids))==len(ids),'Select distinct results.')
    deleting=body['action']=='deleteResults'
    db.execute('BEGIN IMMEDIATE')
    for ident in ids:
        row=db.execute('SELECT status FROM runs WHERE id=?',(ident,)).fetchone()
        L.require(row and row[0] in ('finished','failed','stopped','incomplete'),
                  'Only ended runs can be deleted. Stop active or paused work first.')
        key='deleted-result:'+str(ident)
        if deleting:
            change=db.execute('INSERT OR IGNORE INTO desk_settings VALUES(?,?)',(key,int(time.time())))
        else:
            change=db.execute('DELETE FROM desk_settings WHERE name=?',(key,))
        L.require(change.rowcount==1,'Results changed. Refresh before trying again.')
    return dict(ok=True,changed=len(ids))

def step_totals(db,job):
    job['counts'] = dict(db.execute("SELECT lane,count(*) FROM steps WHERE run=? AND status='ok' GROUP BY lane",
                                    (job['id'],)))
    job['failures'] = db.execute("SELECT count(*) FROM steps WHERE run=? AND status='error'",(job['id'],)).fetchone()[0]
    job['used'] = db.execute("SELECT count(*) FROM steps WHERE run=? AND pass=? AND lane NOT IN ('codex','investigate','web') AND status!='interrupted'",
                             (job['id'],job['pass'])).fetchone()[0]
    job['results'] = dict(db.execute("""SELECT
        coalesce(sum(json_extract(detail,'$.added')),0) links,
        count(json_extract(detail,'$.item')) deliveries,
        count(json_extract(detail,'$.same_bytes')) duplicates,
        count(json_extract(detail,'$.unchanged')) unchanged,
        count(*) FILTER(WHERE json_extract(detail,'$.stage')='enriched') enriched,
        count(json_extract(detail,'$.readback')) imports
        FROM steps WHERE run=? AND status='ok'""",(job['id'],)).fetchone())
    old=old_attachment_steps(db,'s.run=?',(job['id'],))
    job['results']['deliveries']-=sum(r['delivery'] is not None for r in old)
    job['results']['duplicates']-=sum(r['duplicate'] is not None for r in old)
    if old:
        job['counts']['file']-=len(old)
        job['failures']+=len(old)


def batch_activity(db,batch):
    """A status poll needs only this batch's steps, without global receipt accounting."""
    jobs=[dict(row) for row in db.execute("""SELECT id,city,batch,status,pass,updated,due,message
        FROM runs JOIN batches ON runs.id=batches.run WHERE batch=? ORDER BY id""",(batch,))]
    for job in jobs:
        step_totals(db,job)
    return dict(runs=jobs,progress=batch_progress(db,batch))


def activity(db,city='',ident=0,*,costs=True):
    # Reuse read-only handles for this poll. Autocommit releases readers
    # between queries, including while the Desk verifies cost receipts.
    with closing(L.ledger('ro')) as items,closing(L.connect(L.ARCHIVE,'ro')) as archive:
        return _activity(db,city,ident,items,archive,costs)


def _activity(db,city,ident,items,archive,costs):
    # Do not lose paused cities when more recent runs fill the history.
    cond = 'id=?' if ident else 'city=?' if city else """(status NOT IN ('finished','failed','stopped','incomplete')
             OR id IN (SELECT id FROM runs WHERE status IN ('finished','failed','stopped','incomplete')
                       AND NOT EXISTS (SELECT 1 FROM desk_settings WHERE name='deleted-result:'||runs.id)
                       ORDER BY updated DESC,id DESC LIMIT 500))"""
    param = (ident,) if ident else (city,) if city else ()
    output = []
    credit=api_credit(db)
    budgets={}
    for r in db.execute(f"""SELECT runs.*,batches.batch,u.input_tokens,u.output_tokens FROM runs
             LEFT JOIN batches ON batches.run=runs.id LEFT JOIN search_totals u ON u.run=runs.id WHERE {cond} ORDER BY
             status IN ('running','pausing','stopping') DESC,status IN ('queued','waiting') DESC,
             updated DESC,id DESC""",param):
        job = dict(r)
        for key in ('spec','plan'):
            job[key] = json.loads(r[key]) if r[key] else None
        step_totals(db,job)
        if job['status'] in ('finished','stopped','paused','failed','incomplete'):
            _completion(db,job,items,archive)
        elif db.execute("SELECT 1 FROM verification_jobs WHERE run=? AND status='held' LIMIT 1",
                        (job['id'],)).fetchone():
            # A live run can already have unresolved originals. Keep the
            # full archive completeness check off the polling path.
            with closing(L.ledger('ro')) as ledger:
                job['heldReviews']=len(merge_queue.queue(ledger,job['id'],control=db,status='held'))
        retry=interrupted_discovery(db,r['id'],job['spec'],job['plan']) if r['status']=='paused' else None
        if retry:
            job['retryDiscovery']=retry
        candidate=restorable(db,job)
        issue,recovered=resume_check(db,r['id'],job['spec'],job['plan'],legacy_auth=candidate and job['message']==api_plan.LEGACY_AUTH,credit=credit,retry_step=retry) if r['status']=='paused' or candidate else ('',None)
        job['restorable']=candidate and not issue
        if r['status']!='paused':
            issue,recovered='',None
        job['resumeBlocked']=issue
        job['recoverable']=bool(recovered)
        if r['status']=='paused' and class_reserve(job['spec']):
            job['classificationRecovery']=recovery(db,r['id'])
            # Older releases used the same generic message for every incomplete reply.
            if job['message'].endswith('Incomplete review response'):
                previous=db.execute('SELECT * FROM verification_jobs WHERE run=? ORDER BY id DESC LIMIT 1',
                                    (r['id'],)).fetchone()
                job['message']=verification.diagnosis.limit_message(db,previous) or job['message']
            if job['spec'].get('completeArchive') and not job['spec'].get('fieldReview') and not job['spec'].get('reviewFile') and not job['classificationRecovery']:
                with closing(L.ledger('ro')) as ledger:
                    try:
                        follow=pipeline_next(db,ledger,job)
                        if follow and follow[0]=='classify':
                            job['topicPlan']=verification.sections.economy_plan(L.get(ledger,'items',follow[1]),job['spec'])
                    except (ValueError,OSError):
                        pass  # An unavailable original must not hide the run controls.
        if r['status']=='paused' and not issue:
            interrupted=job.get('classificationRecovery')
            if codex_review.agent(job['spec'].get('classModel')):
                interrupted=recovery(db,r['id'])
            job['editableModels']=editable_models(job['spec'],recovered or job['plan'],interrupted)
            if interrupted:
                job['pinnedModel']=dict(db.execute('SELECT item,model,effort FROM verification_jobs WHERE id=?',
                                                   (interrupted['id'],)).fetchone())
        job['budgetDeferred']=db.execute("SELECT count(*) FROM steps WHERE run=? AND status IN ('deferred','budget_retry')",
                                         (r['id'],)).fetchone()[0]
        job['needsKey']=(r['status'] in ('running','paused','queued','waiting','pausing') and not issue and
                         (needs_key(job['spec'],recovered or job['plan']) or pinned_api(db,r['id'])))
        if job['needsKey'] and can_run_signed(db,r['id'],job['spec'],recovered or job['plan'],credit=credit):
            job['needsKey']=False
            job['codexAfterCutoff']=bool(credit.get('expired') or api_plan.cutoff_reached(job['spec'].get('grantUntil','')))
        plan=job['plan'] or {}
        job['estimate']=sum(p.get('estimated_usd',0) for p in (plan,plan.get('followup',{})))
        if not job['spec'].get('agentReview') and codex_review.agent(job['spec'].get('classModel')):
            job['agentTokens']=dict(db.execute("""SELECT sum(c.inputs) inputs,sum(c.outputs) outputs,
                count(c.step)-count(c.inputs) pending FROM verification_jobs j
                JOIN verification_calls c ON c.job=j.id WHERE j.run=?""",(job['id'],)).fetchone())
        if costs:
            charges=class_usage(db,run=job['id']) if job['spec'].get('agentReview') or class_reserve(job['spec']) else (0,0,0,0)
            job['charges']=run_costs.breakdown(db,job['id'],job['spec'],plan,charges)
            if job['spec'].get('agentReview') and codex_review.agent(job['spec']['classModel']):
                total=job['charges']['total']
                job['agentTokens']=dict(inputs=total.get('inputs',0),outputs=total.get('outputs',0))
            if class_reserve(job['spec']) or job['spec'].get('agentReview'):
                cost,_,i,o=charges
                if codex_review.agent(job['spec'].get('classModel')):
                    i=o=0  # Signed-in classification is accounted for separately.
                scan=job['charges']['stages'].get('ocr',{})
                cost+=scan.get('usd',0)
                i+=scan.get('apiInputs',0)
                o+=scan.get('apiOutputs',0)
                job['estimate']+=cost/1e9
                job['input_tokens']=(job['input_tokens'] or 0)+i
                job['output_tokens']=(job['output_tokens'] or 0)+o
        if job['batch'] and (job['spec'].get('agentReview') or job['spec'].get('provider')=='responses' or class_reserve(job['spec'])):
            if job['batch'] not in budgets:
                budget=batch_budget(db,job['batch'],editing=True)
                if budget:
                    budget['documents']=priced_documents(db,job['batch'])
                budgets[job['batch']]=budget
            if ident:  # Retain the single-run API's batch reference for older clients.
                job['budget']=budgets[job['batch']]
        if ident:
            job['steps'] = [dict(t) for t in db.execute('SELECT * FROM steps WHERE run=? ORDER BY id DESC LIMIT 150',(ident,))]
        if job['spec'].get('fieldReview'):
            job['fieldCounts']=fields.progress(db,job,ledger=items)
            job['reviewRemaining']=review_remaining(db,job)
        output.append(job)
    paused = L.paused()
    groups = [dict(x) for x in db.execute("""SELECT batch,count(*) total,
        sum(status IN ('queued','waiting','running','pausing')) active,sum(status='paused') paused,
        sum(status='queued') queued,sum(status='running') running,sum(status='waiting') waiting,
        sum(status IN ('stopping','pausing')) settling,sum(status='stopped') stopped,
        sum(status='finished') finished,sum(status='incomplete') incomplete,sum(status='failed') failed FROM batches JOIN runs ON id=run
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
        visible={j['id'] for j in output if j['batch']==group['batch']}
        if costs and not ident and not city and len(visible)<group['total']:
            # The 500-row history cutoff and hidden results must not discount a live batch.
            group['extraCosts']=[]
            for row in db.execute('SELECT id,city,status,spec,plan FROM runs JOIN batches ON run=id WHERE batch=?',(group['batch'],)):
                if row['id'] not in visible:
                    spec=json.loads(row['spec'])
                    cost=class_usage(db,run=row['id']) if class_reserve(spec) else (0,0,0,0)
                    charges=run_costs.breakdown(db,row['id'],spec,json.loads(row['plan'] or '{}'),cost)
                    group['extraCosts'].append(dict(id=row['id'],city=row['city'],status=row['status'],charges=charges))
    usage = dict(db.execute("""SELECT coalesce(sum(calls),0) calls,coalesce(sum(input_tokens),0) inputs,
                         coalesce(sum(output_tokens),0) outputs FROM search_totals""").fetchone())
    extra=db.execute('SELECT count(inputs),coalesce(sum(inputs),0),coalesce(sum(outputs),0) FROM verification_calls').fetchone()
    for field,count in zip(('calls','inputs','outputs'),extra):
        usage[field]+=count
    for field,count in zip(('calls','inputs','outputs'),db.execute(
            'SELECT sum(calls),sum(inputs),sum(outputs) FROM field_work').fetchone()):
        usage[field]+=count or 0
    for field,count in zip(('calls','inputs','outputs'),db.execute(
            'SELECT count(inputs),sum(inputs),sum(outputs) FROM scan_calls').fetchone()):
        usage[field]+=count or 0
    # Deleted entries stay searchable without recalculating their document
    # counts or taking places in the 500 recent results.
    deleted=[dict(row) for row in db.execute("""SELECT r.id,r.city,r.status,r.updated,b.batch
        FROM desk_settings s JOIN runs r ON s.name='deleted-result:'||r.id
        LEFT JOIN batches b ON b.run=r.id WHERE r.status IN ('stopped','finished','failed','incomplete')
        AND (?='' OR r.city=?) AND (?=0 OR r.id=?)
        ORDER BY s.value DESC,r.id DESC""",(city,city,ident,ident))]
    documents={job['id']:job['charges']['documents'] for job in output if costs and job['spec'].get('fieldReview')}
    costs=run_costs.reported(db,usage,documents=documents) if costs else None
    return dict(usage=usage,usageCosts=costs,credit=credit,budgets=budgets,runs=output,deletedResults=deleted,groups=groups,workers=worker_limit(db),classificationLimit=worker_limit(db,"classificationLimit"),maxWorkers=MAX_WORKERS,paused=bool(paused),markers=[L.Path(p).name for p in paused],
                explorationRounds=scope.EXPLORE_ROUNDS,outsideWeb=True,publisherNetwork=True,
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
        if receipt.get('verification') not in ('collection_review',approval.FORMAT) or receipt.get('document_id')!=item['doc']:
            continue
        if receipt['verification']==approval.FORMAT:
            item['reviewed_topics']=' '.join(approval.status(ledger,ref)['verified_topics'])
        else:
            history=review.record(ledger,ref)
            item['reviewed_topics']=' '.join(history[review.winner(history)]['body']['topics'])
        if scope.eligible(item,spec,ys,job['plan'] or {},'store'):
            return True
    return False

def calendar_time(spec,number):
    return spec['startAt']+(number-1)*spec['minutes']*60


def drained(db,ledger,job):
    s=job['spec']
    workflow=s['workflow']
    if workflow=='calendar' and job['pass']<s['passes']:
        due=calendar_time(s,job['pass']+1)
        if due<=time.time():
            return 'paused','Next scheduled time passed while busy. Review before continuing.',-1
        return 'waiting','Waiting for the next scheduled collection.',due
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
                if scope.awaiting_relisting(ledger,s,source):
                    continue
                return 'waiting','Publisher retry pending.',max(time.time()+60,min(due,source['due']))
    errors=db.execute("SELECT count(*) FROM steps WHERE run=? AND status='error'",(job['id'],)).fetchone()[0]
    return 'finished','Available work exhausted.'+(' Inspect recorded errors and Issues.' if errors else ''),0

def reconnect_first(db,ident,spec):
    """Only an explicit stop time permits starting API-first work with no key."""
    if source_choice(spec)!='apiFirst':
        return False
    return not (api_plan.cutoff_reached(spec.get('grantUntil','')) or api_credit(db).get('expired'))


def can_run_signed(db,ident,spec,plan,*,credit=None):
    """Resume authorized classification without reopening API access."""
    if not spec.get('agentReview') or not (spec.get('codexFallback') or codex_review.agent(spec['classModel'])):
        return False
    if spec.get('provider')=='responses' and not spec.get('_searchFallback') and (not plan or spec.get('investigator') and 'followup' not in plan):
        return False
    # A background response may still need an API key to retrieve its receipt.
    if db.execute("SELECT 1 FROM field_work WHERE run=? AND status='active' AND held>0",(ident,)).fetchone():
        return False
    if db.execute("""SELECT 1 FROM classification_routes r JOIN field_work f USING(run,item)
            WHERE r.run=? AND f.status='active' AND r.model='gpt-6.2-sol' AND NOT r.fallback""",(ident,)).fetchone():
        return False
    return bool(spec.get("_resumeSigned") or api_plan.cutoff_reached(spec.get('grantUntil','')) or
                (credit if credit is not None else api_credit(db)).get('expired'))


def signed_resume_available(db,ident,spec,plan):
    return bool(spec.get('codexFallback') and spec.get('agentReview')
                and spec.get('provider')!='responses' and not spec.get('paidOcr')
                and not spec.get('backgroundReview') and not spec.get('reviewFile')
                and can_run_signed(db,ident,dict(spec,_resumeSigned=True),plan))


def pinned_api(db,ident):
    return db.execute("""SELECT 1 FROM classification_routes r JOIN field_work f USING(run,item)
        WHERE r.run=? AND f.status='active' AND r.model='gpt-6.2-sol'""",(ident,)).fetchone() is not None


def needs_key(s,plan):
    if s.get('explore'):
        return s['provider']=='responses' and not (plan or {}).get('stop')
    return bool(class_reserve(s)) or s.get('provider')=='responses' and (not plan or bool(s.get('investigator') and 'followup' not in plan))

REPEAT=('persistent','continuous','scheduled')

class Manager:
    """Commands and state transitions are serialized. Network and file work never hold the control lock."""
    def __init__(self,worker=None,*,field_runs=False,supervised_agent=False):
        self.field_runs=field_runs
        self.supervised_agent=supervised_agent
        self.field_worker=worker
        self.storage_outcomes={}
        self.worker_errors={}
        self.recovery_needed=True
        self.next_worker_check=0
        # Serialize operator approvals with conflicting review commands, never
        # hold the scheduler lock across archive validation, copying or commit.
        self.review_lock = threading.Lock()
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.closed = False
        self.cancels = {}
        self.halted = set()
        self.slots = {}
        self.deferred = {}
        self.codex_hold = ''
        self.blocked_reviews = set()
        self.threads = []
        self.models = []
        self.keys = {}
        self.retries = {}
        self.verifier=verification.Verifier(database)
        self.verifier.review_lock=self.review_lock
        self.scans=local_ocr.Indexer()
        self.codex_batch=codex_batch.Batch()
        with closing(database()) as db, db:
            prepare_control(db)
            db.executescript(SCHEMA+console_log.SCHEMA)
            # Only restore explicitly bound runs. Never scan for a default project key.
            for ref, in db.execute("""SELECT DISTINCT ref FROM run_keychain JOIN runs ON id=run
                    WHERE status IN ('paused','running','queued','waiting','pausing')""").fetchall():
                try:
                    key=mac_key.lookup(ref)
                    api_plan.check_key(key)
                except (OSError,ValueError):
                    continue
                self.keys.update((i,key) for i, in db.execute("""SELECT run FROM run_keychain JOIN runs ON id=run
                    WHERE ref=? AND status IN ('paused','running','queued','waiting','pausing')""",(ref,)))
            # Restore durable schedules only at a safe boundary. A stale running step could
            # have committed to the archive before the control database saw its receipt.
            for row in db.execute("SELECT * FROM runs WHERE status IN ('running','queued','waiting','pausing','stopping')").fetchall():
                spec,plan=json.loads(row['spec']),json.loads(row['plan'] or '{}')
                safe=row['status'] in ('queued','waiting') and not L.paused()
                if (safe and spec.get('workflow')=='calendar' and row['due']>time.time()
                        and row['due']==calendar_time(spec,row['pass']+int(row['status']=='waiting'))
                        and not needs_key(spec,plan)):
                    continue
                if safe and spec.get('workflow') in REPEAT and not needs_key(spec,plan):
                    continue
                reason='Desk restarted. Inspect the last step before resuming.'
                if needs_key(spec,plan) and row['id'] not in self.keys:
                    reason=('Desk restarted. Reconnect API first on Continue.' if reconnect_first(db,row['id'],spec) else
                            'Desk restarted. Resume with Codex or reconnect the API in Funding.'
                            if can_run_signed(db,row['id'],spec,plan) else 'Desk restarted. Confirm API access on resume.')
                set_state(db,row['id'],'stopped' if row['status']=='stopping' else 'paused',reason,
                          -1 if spec.get('workflow')=='calendar' and row['status']=='waiting' else 0)
            db.execute("UPDATE steps SET status='interrupted' WHERE status='active'")
        with closing(database()) as db,db:
            for run,state in db.execute("""SELECT DISTINCT f.run,r.status FROM field_work f
                    JOIN runs r ON r.id=f.run WHERE f.status IN ('active','held')""").fetchall():
                try:
                    with closing(L.ledger('ro')) as ledger:
                        fields.settle(db,ledger,run,state=='stopped')
                except (ValueError,sqlite3.Error,OSError) as exc:
                    self.worker_errors[run]=str(exc)[:300]

    def worker_for(self,control,i):
        if control.execute("SELECT 1 FROM field_work WHERE item=?",(i,)).fetchone():
            return approval.proposal_path(i)
        return self.field_worker

    def storage_worker(self,control,ledger,i):
        if approval.legacy_update(ledger,i):
            return nullcontext()
        path=self.worker_for(control,i)
        return closing(L.connect(path,'ro')) if path else None

    def check_worker(self,startup=False):
        """Consume completed verification only. No model calls or spending authority."""
        if L.paused():
            return
        self.next_worker_check=time.monotonic()+10
        with self.review_lock,closing(database()) as control,closing(L.ledger()) as ledger:
            if startup or self.recovery_needed:
                # Clear before reading so a concurrent storage failure schedules another scan.
                self.recovery_needed=False
                try:
                    pending=ledger.execute('SELECT id FROM items WHERE step=?',(approval.STORING,)).fetchall()
                except sqlite3.Error:
                    self.recovery_needed=True
                    raise
                for i, in pending:
                    try:
                        storage=self.storage_worker(control,ledger,i)
                        if storage:
                            with storage as source:
                                self.storage_outcomes[i]=approval._finish(ledger,i,source)
                    except (Exception,SystemExit) as exc:
                        self.storage_outcomes[i]=dict(ok=False,problem=str(exc)[:300])
            if not self.field_worker:
                return
            with self.lock,closing(L.connect(self.field_worker,'ro')) as worker:
                ready=worker.execute("""select id,case
                    when not json_valid(packet) or not json_valid(result) then 'invalid'
                    when json_extract(packet,'$.source_review')=1
                     and json_extract(packet,'$.classification_mode')='verify'
                     and json_extract(result,'$.classification') in ('verified','context_only')
                     and json_extract(result,'$.label.decision')='retain' then 'ready' end
                    from docs where state in ('held','pending_approval') and result is not null""").fetchall()
                errors={}
                for i,state in ready:
                    if self.closed or L.paused():
                        break
                    if not state:
                        continue
                    try:
                        L.require(state=='ready','Unreadable worker evidence')
                        if control.execute("SELECT 1 FROM field_work WHERE item=?",(i,)).fetchone():
                            continue
                        item=L.get(ledger,'items',i)
                        if item['step']!='initial' or item['doc'] or item['owner']:
                            continue
                        ensure_no_reclassification(control,i)
                        if control.execute("""select 1 from verification_jobs where item=?
                              and status in ('working','queued')""",(i,)).fetchone():
                            continue
                        approval.stage(ledger,i,worker)
                    except (Exception,SystemExit) as exc:
                        errors[i]=str(exc)[:300]
                self.worker_errors=errors

    def start(self):
        # Enable WAL before starting workers. A reader inspecting the collection
        # can then hold a consistent snapshot while downloads commit.
        with closing(L.ledger()) as ledger:
            mode=ledger.execute('PRAGMA journal_mode=WAL').fetchone()[0]
            L.require(mode=='wal','Collection ledger requires SQLite WAL on local storage.')
        if self.field_worker or self.field_runs or self.supervised_agent:
            self.check_worker(startup=True)
        with closing(L.ledger()) as ledger,closing(database()) as control:
            if not L.paused():
                intake.reconcile_request_forms(ledger)
                intake.storage.recover(ledger)
                self.worker_errors.update(verification.repair_comparisons(ledger,control))
                with L.worker_write(ledger):
                    meetings.init(ledger)
                    for item in ledger.execute("SELECT * FROM items WHERE step IN ('merge','meeting_skip') AND years='[]'").fetchall():
                        meetings.refresh(ledger,item)
        self.scans.start()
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
        self.scans.close()
        self.codex_batch.release(shutdown=True)

    def check_workflow(self,spec):
        if spec.get('agentReview'):
            L.require(self.supervised_agent,'Supervised Source Agent is disabled on this Desk.')
        elif spec.get('fieldReview'):
            L.require(self.field_runs,'Verified fields is disabled on this Desk.')

    def specs(self,ledger,body):
        base = body.get('spec')
        L.require(isinstance(base,dict),'Missing collection settings')
        self.check_workflow(base)
        subset=body.get('historyItems')
        if 'historyItems' in body:
            L.require(base.get('history') and base.get('agentReview') is True and 'reviewFile' not in base
                      and isinstance(subset,list) and subset and all(type(i) is int and i>0 for i in subset)
                      and len(set(subset))==len(subset),'Select distinct saved originals from one collection.')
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
                    L.require(row['status'] in ('paused','finished','failed','stopped','incomplete') or row['city'] not in cities,
                              'Wait for the selected source run to finish or pause it.')
                    members.setdefault(row['city'],set()).update(history_ids(control,row['id']))
            if subset:
                # Narrow the authenticated source history before applying the
                # normal duplicate, prior-work and eligibility checks.
                L.require(set(subset)<=set().union(*(members.get(city,set()) for city in cities)),
                          'Saved original outside selected collection.')
                for ids in members.values():
                    ids.intersection_update(subset)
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
                    # A saved-file catch-up must not silently pay to repeat a
                    # completed hold. Reclassification is an explicit selection.
                    with closing(database()) as control,closing(L.connect(L.ARCHIVE,'ro')) as arc:
                        held=merge_queue.held_rows(ledger,control,arc,city,members[city])
                        prior={r[0] for r in control.execute("SELECT item FROM field_work WHERE status='failed' OR ?",
                                                             (checked['fieldReview'],))}
                    checked['_items']=sorted(members[city]-{r['item'] for r in held}-prior)
                    if subset:
                        L.require(checked['_items'] and len(checked['_items'])==len(members[city]),
                                  'Selected original already reviewed or held. Preview again.')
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
        searches={}
        with closing(database()) as db:
            claimed=claimed_reviews(db,ledger)
            busy = {r[0] for r in db.execute("SELECT city FROM runs WHERE status IN ('queued','running','waiting','stopping','pausing')")}
            for spec in specs:
                if spec.get('webProvider'):
                    query,_=web_discovery.query(ledger,spec)
                    searches[spec['city']]=dict(query=query,previous=web_discovery.recent(db,spec,query))
        rows = []
        counts = {lane:0 for lane in specs[0]['lanes']}
        sample = []
        turns = maximum = 0
        for s in specs:
            r = scope.preview(ledger,s,seen=claimed if s.get('fieldReview') else None)
            reason = 'Already active' if s['city'] in busy else 'No open years' if not r['years'] else ''
            if not reason and not scope.discover(s) and not s.get('webProvider') and not s.get('explore') and not sum(r['counts'].values()) and s.get('workflow') not in (*REPEAT,'calendar') and s['passes']==1 and not (s['model'] and (s['topics'] or s.get('investigator'))):
                reason = 'No matching work'
            if not reason:
                for k,v in r['counts'].items():
                    counts[k]+=v
                maximum+=r['maximum']
                turns+=r['turns']
                if len(sample)<6:
                    sample.extend(dict(t,city=s['city']) for t in r['sample'][:6-len(sample)])
            rows.append(dict(city=s['city'],years=r['years'],counts=r['counts'],skip=reason,archiveUpdates=r['archiveUpdates'],
                             exclusions=r['exclusions'] if reason=='No matching work' or s['workflow']=='calendar' and not sum(r['counts'].values()) else None,
                             search=searches.get(s['city']),
                             deferred=s.get('_deferred',0),
                             topicCount=r.get('topicCount',0),topicEstimate=r.get('topicEstimate',0),
                             largest=max(r.get('largest',0)*class_reserve(s),initial_reserve(s) if r.get('topicCount') else 0),
                             unreadable=r.get('unreadable',0)))
        count=sum(not x['skip'] for x in rows)
        reserve=start_reserve(specs[0],count)
        reason=''
        if specs[0].get('codexFallback') and count:
            with closing(database()) as db:
                credit=api_credit(db)
                if credit.get('expired') or api_plan.cutoff_reached(specs[0]['grantUntil']):
                    reason=funding_reason(credit,dict(left=specs[0]['budgetCents']*10_000_000,until=specs[0]['grantUntil'],
                                                      unlimitedClassification=collection_classification(specs[0])),classification=True)
        if specs[0]['workflow']!='advanced':
            maximum=None
        return dict(rows=rows,counts=counts,discoveryRounds=scope.EXPLORE_ROUNDS if scope.discover(specs[0]) else 0,archiveScope=specs[0].get('_archiveScope'),archiveUpdates=sum(r['archiveUpdates'] for r in rows if not r['skip']),turns=turns,maximum=maximum,sample=sample,reserve=reserve,fundingReason=reason)

    def change_jobs(self,db,body):
        action = body['action']
        deleting=action=='deleteWork'
        if deleting or action=='resume':
            db.execute('BEGIN IMMEDIATE')
        if 'batch' in body:
            L.require(type(body['batch']) is int,'Select a batch')
            jobs = list(db.execute('SELECT * FROM runs JOIN batches ON runs.id=batches.run WHERE batch=?',(body['batch'],)))
            L.require(jobs,'Unknown batch')
        else:
            ident = body.get('id')
            L.require(type(ident) is int,'Choose a run')
            jobs = list(db.execute('SELECT * FROM runs WHERE id=? AND city=?',(ident,body.get('city'))))
            L.require(jobs,'Run and municipality must match')
        if deleting:
            # Reuse Stop so cancellation and review accounting also run on deletion.
            # Keep a busy run visible until its worker has acknowledged the stop.
            targets=body.get('targets')
            L.require(body.get('confirm') is True and isinstance(targets,dict) and targets,
                      'Confirm the work to delete.')
            selected=[]
            for row in jobs:
                key=str(row['id'])
                state=row['status']
                if state in ('queued','running','waiting'):
                    state='active'
                elif state!='paused' and not (state=='failed' and key in targets and
                                              restorable(db,dict(row,spec=json.loads(row['spec'])))):
                    continue
                L.require(targets.get(key)==state,'Current work changed. Refresh and check the selected runs.')
                selected.append(row)
            L.require(len(selected)==len(targets),'Current work changed. Refresh and check the selected runs.')
            for row in selected:
                marked=db.execute('INSERT OR IGNORE INTO desk_settings VALUES(?,?)',
                                  ('deleted-result:'+str(row['id']),int(time.time())))
                L.require(marked.rowcount==1,'Work already deleted. Refresh Current work.')
            jobs=selected
            action='stop'
        limits={}
        filters={}
        if action=='resume':
            L.running()
            filters=body.get('collectionFilters',{})
            L.require(isinstance(filters,dict),'Invalid collection filters.')
            filters=filters.copy()
            requested=body.get('reviewLimits',{})
            L.require(isinstance(requested,dict),'Invalid classification limits.')
            limits=requested.copy()
            if 'reviewLimit' in body:
                L.require(len(jobs)==1 and not limits,'Choose a classification limit for each run.')
                limits[str(jobs[0]['id'])]=body
        changed = 0
        restored={}
        retries={}
        renewed=set()
        skipped=[]
        pending=self.pending(db) if action=='resume' else 0
        editing=action=='resume' and 'modelChanges' in body
        edited=[]
        if editing:
            L.require(isinstance(body.get('modelSnapshot'),dict),'Reopen the paused jobs before changing models.')
        for job in jobs:
            state,ident = job['status'],job['id']
            if deleting and state=='failed':
                changed+=1
                continue
            if action=='restore' and state=='failed':
                L.require('batch' in body and isinstance(body.get('ids'),list),'Select the failed batch.')
                spec=json.loads(job['spec'])
                if ident not in body['ids'] or not restorable(db,dict(job,spec=spec)):
                    continue
                legacy_auth=job['message']==api_plan.LEGACY_AUTH
                plan=json.loads(job['plan'] or '{}')
                issue,_=resume_check(db,ident,spec,plan,legacy_auth=legacy_auth)
                if issue:
                    skipped.append(dict(id=ident,city=job['city'],reason=issue))
                    continue
                if legacy_auth:
                    db.execute("UPDATE steps SET status='auth_rejected' WHERE run=? AND lane=? AND status='error'",
                               (ident,'investigate' if plan else 'codex'))
                    self.keys.pop(ident,None)
                set_state(db,ident,'paused',api_plan.AUTH_PAUSE if legacy_auth else
                          'Restored to paused. Resume to continue. Previous failure saved in Terminal.')
            elif action=='resume' and state=='paused':
                spec,plan=json.loads(job['spec']),json.loads(job['plan'] or '{}')
                self.check_workflow(spec)
                retry=interrupted_discovery(db,ident,spec,plan)
                if retry:
                    approvals=body.get('retryDiscovery',{})
                    L.require(isinstance(approvals,dict) and approvals.get(str(ident))==retry,
                              'Reopen Continue to confirm the interrupted Codex search.')
                issue,recovered=resume_check(db,ident,spec,plan,retry_step=retry)
                if issue:
                    L.require('batch' in body,issue)
                    skipped.append(dict(id=ident,city=job['city'],reason=issue))
                    continue
                if retry:
                    db.execute("UPDATE steps SET status='retry_authorized' WHERE id=?",(retry,))
                    db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                               (ident,time.time(),'Signed discovery retry authorized',str(retry)))
                if str(ident) in filters:
                    change=filters.pop(str(ident))
                    L.require(isinstance(change,dict) and change.get('updated')==job['updated']
                              and 'file' in spec['lanes'] and not spec.get('history'),
                              'Run changed. Open Continue again.')
                    mode=change.get('mode')
                    L.require(mode in ('new','due','refresh') or mode=='untried' and not spec.get('finishSaved'),
                              'Invalid source check.')
                    spec['mode']=mode
                    if 'requireYear' in change:
                        L.require(spec.get('agentReview') and type(change['requireYear']) is bool
                                  and (change['requireYear'] or not spec.get('requireYear')),
                                  'Cannot relax verified year requirements on a saved run.')
                        spec['requireYear']=change['requireYear']
                    db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                               (ident,time.time(),'Collection filters',L.encode(dict(mode=mode,requireYear=spec.get('requireYear',False)))))
                if (body.get('upgradeAgent') is True and spec.get('agentReview')
                        and spec.get('agentPolicy') in (None, *approval.agent_source.UPGRADABLE)):
                    # Only unstarted work changes. An existing worker seals its own policy.
                    spec['agentPolicy']=approval.agent_source.POLICY
                    db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                               (ident,time.time(),'Policy for new originals',spec['agentPolicy']))
                if str(ident) in limits:
                    edit=limits.pop(str(ident))
                    L.require(isinstance(edit,dict) and spec.get('agentReview'),'Choose a Source Agent run.')
                    limit=edit.get('reviewLimit')
                    completed=completed_reviews(db,ident)
                    L.require(type(limit) is int and 0<=limit<=2**53-1-completed,
                              'Choose a whole number of documents for one Source Agent run.')
                    L.require(edit.get('reviewSnapshot')==job['updated'],'Run changed. Open Continue again.')
                    if limit:
                        spec['_agentStop']=completed+limit
                    else:
                        spec.pop('_agentStop',None)
                    db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                               (ident,time.time(),'Classification limit',str(limit) if limit else 'Removed'))
                elif '_agentStop' in spec:
                    L.require(completed_reviews(db,ident)<spec['_agentStop'],
                              f'Run #{ident} reached its classification limit. Reload the page and choose Increase limit & continue.')
                pending_review=recovery(db,ident) if class_reserve(spec) else None
                if editing:
                    stamp=str(ident)
                    L.require(body['modelSnapshot'].get(stamp)==job['updated'],'Paused jobs changed. Open Continue again.')
                    edited.append(stamp)
                    pinned=pending_review or (recovery(db,ident) if spec.get('classModel') else None)
                    before=api_plan.allowance(spec)
                    change_models(db,job,spec,recovered or plan,pinned,body,self.models)
                    if ident in self.keys and not class_reserve(spec):
                        pending+=api_plan.allowance(spec)-before
                        if api_plan.allowance(spec)>before:
                            L.require(type(body.get('availableCents')) is int and body['availableCents']>=pending,
                                      'Check the credit available for all active searches.')
                if 'diagnoseJob' in body:
                    chosen=body['diagnoseJob']
                    L.require('batch' not in body and type(chosen) is int and class_reserve(spec)
                              and spec.get('sectional') and body.get('autoReview') is True
                              and (not pending_review or pending_review['id']==chosen),
                              'Finish the interrupted review before diagnosing another file.')
                    pending_review=recovery(db,ident,chosen)
                    L.require(pending_review and pending_review['diagnosis']
                              and pending_review['diagnosis']==body.get('diagnoseTarget'),
                              'The held section changed. Reopen this document.')
                    spec['_sectionJob']=chosen
                    spec['_sectionSpan']=pending_review['diagnosis']['span']
                elif not pending_review:
                    spec.pop('_sectionJob',None)
                    spec.pop('_sectionSpan',None)
                elif job['message'].startswith('Section checked for #'):
                    spec.pop('_sectionSpan',None)
                if body.get('diagnoseSections') is True and class_reserve(spec) and spec.get('sectional'):
                    spec['diagnoseSections']=True
                # This optional stop applies to one specific interrupted review.
                # A stale selection must never dispatch a different document.
                if spec.get('_sectionJob'):
                    spec['_pauseAfterReview']=spec['_sectionJob']
                elif 'pauseAfterReview' in body:
                    L.require(len(jobs)==1 and pending_review and not spec.get('reviewFile')
                              and spec.get('reviewBeforeMerge') and type(body['pauseAfterReview']) is int
                              and body['pauseAfterReview']==pending_review['id'],
                              'Selected review changed. Check the paused document before continuing.')
                    spec['_pauseAfterReview']=pending_review['id']
                else:
                    spec.pop('_pauseAfterReview',None)
                if pending_review and pending_review.get('citation'):
                    L.require(isinstance(body.get('confirmCitations'),list) and pending_review['id'] in body['confirmCitations'],
                              'Confirm the new review using PDF passages before continuing.')
                if class_reserve(spec) and (body.get('autoReview') is True or pending_review and pending_review.get('problem')):
                    spec['autoReview']=True
                if class_reserve(spec) and body.get('economy') is True and spec.get('completeArchive') and not spec.get('reviewFile') and not spec.get('fieldReview'):
                    # A previously started job keeps its own strategy and hashes.
                    spec['economy']=True
                if body.get('resumeSigned') is True:
                    L.require(ident not in self.keys and not body.get('allowAPI') and not editing
                              and signed_resume_available(db,ident,spec,recovered or plan),
                              'Signed-in resume unavailable. Refresh Work and check Funding.')
                    spec['_resumeSigned']=True
                else:
                    spec.pop('_resumeSigned',None)
                if spec!=json.loads(job['spec']):
                    db.execute('UPDATE runs SET spec=? WHERE id=?',(L.encode(spec),ident))
                db.execute("UPDATE steps SET status='budget_retry' WHERE run=? AND status='deferred'",(ident,))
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
                if ((needs_key(spec,recovered or plan) or pinned_api(db,ident)) and ident not in self.keys
                        and (not can_run_signed(db,ident,spec,recovered or plan)
                             or spec.get('codexFallback') and body.get('allowAPI') is True and body.get('apiKey'))):
                    L.require(body.get('apiKey'),'The temporary API key was cleared. Confirm API access to resume.')
                    uncapped=False
                    if not class_reserve(spec):
                        pending+=api_plan.allowance(spec)
                    if class_reserve(spec):
                        batch=db.execute('SELECT batch FROM batches WHERE run=?',(ident,)).fetchone()[0]
                        uncapped=batch_budget(db,batch).get('unlimitedClassification')
                        if not uncapped and batch not in renewed and not any(r[0] in self.keys for r in db.execute('SELECT run FROM batches WHERE batch=?',(batch,))):
                            # Existing reservations already cover work in progress.
                            pending+=1
                            renewed.add(batch)
                    restored[ident]=api_plan.authorize(body,pending)
                    if len(restored)==1 and ('creditRevision' in body or class_reserve(spec) and not spec.get('reviewFile')):
                        check_balance(db,body,spec['grantUntil'],0 if uncapped else 1)
                try:
                    # A paused waiting job starts a fresh pass on explicit resume.
                    if job['due']<0:
                        db.execute('UPDATE runs SET pass=pass+1 WHERE id=?',(ident,))
                    due=0
                    if spec.get('workflow')=='calendar':
                        due=calendar_time(spec,job['pass']+int(job['due']<0))
                    set_state(db,ident,'queued','Scheduled' if due>time.time() else 'Resuming saved settings',due)
                    if spec.get('agentReview') and (spec.get('codexFallback') or spec['classModel']==scope.AGENT_CODEX_MODEL):
                        self.codex_hold=''
                        self.blocked_reviews.clear()
                except sqlite3.IntegrityError:
                    raise ValueError('Another run for this municipality is active') from None
            elif action in ('pause','stop') and (state in ('queued','waiting','running','pausing') or
                                                 (action=='stop' and state=='paused')):
                self.retries.pop(ident,None)
                self.deferred.pop(ident,None)
                busy = state in ('running','pausing')
                if busy:
                    self.cancels[ident].set()
                else:
                    self.codex_batch.release(ident)
                if action=='stop':
                    self.keys.pop(ident,None)
                    bind_access(db,[ident],{})
                    if not busy and json.loads(job['spec']).get('fieldReview'):
                        with closing(L.ledger('ro')) as ledger:
                            fields.settle(db,ledger,ident,True)
                status = ('pausing' if busy else 'paused') if action=='pause' else ('stopping' if busy else 'stopped')
                message='Interrupt requested' if busy else ('Paused. Resume to continue.' if action=='pause'
                                                           else 'Stopped. Completed work is preserved.')
                set_state(db,ident,status,message,-1 if state=='waiting' else 0)
            else:
                continue
            changed+=1
        L.require(changed,skipped[0]['reason'] if skipped else 'No runs available for this action. Refresh the history.')
        L.require(not limits and not filters,'Paused jobs changed. Open Continue again.')
        if editing:
            L.require(set(edited)==body['modelSnapshot'].keys(),'Paused jobs changed. Open Continue again.')
        bind_access(db,restored,body)
        self.keys.update(restored)
        self.retries.update(retries)
        return dict(changed=changed,skipped=skipped)

    def pending(self,db):
        pending=self.verifier.reserve+self.scans.reserved()
        # Keep the fixed search allowance. Classification uses actual holds under
        # the shared credit check, never the unused portion of another batch cap.
        for row in db.execute("""SELECT id,spec FROM runs
            WHERE status IN ('queued','paused','waiting','running','pausing')"""):
            if row['id'] in self.keys:
                spec=json.loads(row['spec'])
                if not class_reserve(spec):
                    pending+=api_plan.allowance(spec)
        return pending

    def scan(self,ledger,body):
        if 'paidOcr' not in body:
            return self.scans.submit(ledger,body)
        L.require(body['paidOcr'] is True and body.get('shareOriginals') is True,
                  'Confirm public scan sharing and paid OCR.')
        cents=body.get('budgetCents')
        L.require(type(cents) is int and 1<=cents<=100000,'Enter an OCR limit from $0.01 to $1,000.')
        with self.lock,closing(database()) as db:
            L.require(not self.closed,'Desk is shutting down')
            key=api_plan.authorize(body,cents+self.pending(db))
            grant=ocr_review.Grant(key,body.get('grantUntil'),cents=cents)
            return self.scans.submit(ledger,body,grant)

    def command(self,ledger,body):
        action = body.get('action')
        if action=='returnMeeting':
            return meetings.restore(ledger,body)
        if action=='searchKey':
            return web_discovery.configure(body)
        if action=='searchBalance':
            with closing(database()) as control:
                return web_discovery.balance(control,body)
        if action in ('deleteResults','restoreResults'):
            with self.lock,closing(database()) as control,control:
                return change_results(control,body)
        if action in ('reassessAgent','recoverAgent'):
            L.require(self.supervised_agent,'Supervised Source Agent is disabled on this Desk.')
            # Authenticating hundreds of original views can take minutes.
            # Resume shares review_lock. The final UPDATE rechecks paused state.
            guard=nullcontext() if action=='recoverAgent' else self.lock
            with self.review_lock,guard,closing(database()) as control:
                ensure_no_reclassification(control,body.get('item'))
                if action=='recoverAgent':
                    return fields.request_recovery(control,ledger,body)
                return fields.reassess(control,ledger,body)
        if action=='auditBatch':
            batch=body.get('batch')
            L.require(self.supervised_agent and type(batch) is int and body.get('allowCodex') is True,
                      'Confirm signed-in archive sampling for this batch.')
            with closing(database()) as control:
                L.require(control.execute('''SELECT 1 FROM batches JOIN runs ON id=run WHERE batch=?
                            AND json_extract(spec,'$._checkPending')=1''',(batch,)).fetchone(),
                          'Batch does not allow signed-in PDF checks.')
                with control:
                    control.execute('INSERT OR IGNORE INTO desk_settings VALUES(?,1)',('audit-batch:'+str(batch),))
                return dict(queued=pending_review.schedule_audits(ledger,control))
        if action=='queuePending':
            targets=body.get('targets')
            L.require(self.supervised_agent and body.get('allowCodex') is True and body.get('allowStore') is True
                      and isinstance(targets,list) and targets and all(isinstance(t,dict) for t in targets),
                      'Confirm independent checks and archive storage.')
            with closing(database()) as control:
                result=pending_review.enqueue(ledger,control,targets)
            with self.changed:
                self.changed.notify_all()
            return result
        if action=='checkPending':
            L.require(self.supervised_agent and body.get('allowCodex') is True and body.get('allowStore') is True
                      and type(body.get('item')) is int and type(body.get('revision')) is int
                      and isinstance(body.get('signature'),str),'Confirm independent review and archive storage.')
            with closing(database()) as control:
                return pending_review.check(self,ledger,control,body,'eligible')
        if action=='mergeDecision':
            with self.review_lock,closing(database()) as control:
                ensure_no_reclassification(control,body.get('item'))
                verification.second_read.guard(control,body)
                opinion=verification.second_read.selection(ledger,control,body)
                i=body.get('item')
                storage=self.storage_worker(control,ledger,i)
                if storage:
                    try:
                        with storage as worker:
                            result=approval.decide(ledger,body,worker,opinion=opinion)
                        self.storage_outcomes.pop(i,None)
                        return result
                    except (Exception,SystemExit) as exc:
                        if type(i) is int and L.get(ledger,'items',i)['step']==approval.STORING:
                            self.storage_outcomes[i]=dict(ok=False,problem=str(exc)[:300])
                            return dict(ok=False,awaitingStorage=True,problem=str(exc)[:300])
                        raise ValueError(str(exc)) from exc
                return merge_queue.decide(ledger,body,opinion=opinion)
        if action=='retryStorage':
            with self.review_lock,closing(database()) as control:
                i=body.get('item')
                L.require(type(i) is int,'Choose one proposal.')
                ensure_no_reclassification(control,i)
                item,row,_,_,done=approval._operation(ledger,i)
                L.require(not done and body.get('revision')==item['revision'] and body.get('signature')==row['signature'],
                          'Stale storage selection. Reopen the record.')
                try:
                    storage=self.storage_worker(control,ledger,i)
                    L.require(storage,'Reconnect the classification worker.')
                    with storage as worker:
                        outcome=approval._finish(ledger,i,worker)
                except (Exception,SystemExit) as exc:
                    self.storage_outcomes[i]=dict(ok=False,problem=str(exc)[:300])
                    raise ValueError(str(exc)) from exc
                self.storage_outcomes.pop(i,None)
                return outcome
        if action=='filePreview':
            with closing(database()) as control:
                preview=file_preview(ledger,control,body.get('file'))
                preview['blocked']=file_blocker(control,preview)
                return preview
        if action=='archivePreview':
            with closing(database()) as control:
                return verification.archive_preview(ledger,control,body.get('items'),file_blocker)
        if action=='comparisonPreview':
            items=body.get('items')
            L.require(isinstance(items,list) and items and all(isinstance(x,dict) and type(x.get('id')) is int for x in items)
                      and len({x['id'] for x in items})==len(items),'Select distinct proposals.')
            calls=sum(verification.second_read.cost(ledger,items))
            regular=sum(verification.selected_review.eligible(merge_queue.load(ledger,e['id'])[2]) for e in items)
            return dict(calls=calls,regular=regular,astraLow=regular==len(items))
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
            if body.get('autoReview') is True:
                for selection in specs:
                    if class_reserve(selection) and not selection.get('fieldReview'):
                        selection['autoReview']=True
                        if body.get('diagnoseSections') is True and selection.get('sectional'):
                            selection['diagnoseSections']=True
            spec = specs[0]
            if action=='preview':
                if 'cities' in body:
                    return self.preview(ledger,specs)
                with closing(database()) as control:
                    claimed=claimed_reviews(control,ledger) if spec.get('fieldReview') else None
                result=scope.preview(ledger,spec,seen=claimed)
                if class_reserve(spec) or spec['provider']=='responses':
                    result['reserve']=start_reserve(spec)
                return result
            nonbidder = body.get('confirmNonBidder', False)
            L.require(type(nonbidder) is bool and (not nonbidder or all(
                s.get('agentReview') and s.get('catalogueModel') == 'gpt-6.2-sol'
                and s.get('_archiveScope') == 'new' for s in specs)),
                'A non-bidder declaration applies only to new Sol PDF reviews.')
            if spec.get('archiveMode','manual')!='manual':
                L.require(body.get('authorizeArchive')==spec['archiveMode'] and spec.get('agentReview'),
                          'Confirm automatic archiving for this collection.')
            if spec.get('paidOcr'):
                L.require(body.get('allowPaidOcr') is True and local_ocr.installed(),
                          'Confirm paid scan checks and verify the local OCR installation.')
            if spec.get('publisherNetwork'):
                L.require(body.get('allowPublishers') is True and body.get('allowCodex') is True,
                          'Confirm public publisher research and the additional signed-in reviews.')
                for selection in specs:
                    selection['_publisherConsent']=True
            if spec.get('webProvider'):
                L.require(body.get('allowSearch')==spec['webProvider'],'Confirm the external search provider.')
                web_discovery.key(spec['webProvider'])
            fallback_start=body.get('startOnCodex') is True
            if fallback_start:
                with closing(database()) as control:
                    L.require(api_credit(control).get('expired') or api_plan.cutoff_reached(spec['grantUntil']),
                              'API first requires a connected project key. Choose signed-in Codex only to skip the API.')
            L.require(not fallback_start or spec.get('codexFallback') and not body.get('allowAPI'),
                      'Starting without API access requires API first and signed-in Codex.')
            if spec.get('codexFallback'):
                signed_readers(spec.get('catalogueModel'),body.get('allowCodex'))
                if spec.get('provider')=='responses' and body.get('allowSearchFallback') is True:
                    for selection in specs:
                        selection['_searchFallback']=True
                L.require(not fallback_start or spec.get('provider')!='responses' or spec.get('_searchFallback'),
                          'Confirm signed-in search fallback.')
            if codex_review.agent(spec['classModel']):
                L.require(body.get('shareOriginals') is True and body.get('allowStore') is (not spec['reviewBeforeMerge']),
                          'Confirm sending originals to Codex and the selected merge mode.')
                chosen=(signed_readers(spec['catalogueModel'],body.get('allowCodex')) if spec.get('catalogueModel')
                        else codex_review.resolve(spec['classModel'],spec['classEffort'],body.get('allowCodex')))
                for selection in specs:
                    selection.update(classModel=chosen,autoReview=True)
            if spec['provider']=='responses' or class_reserve(spec):
                L.require(not class_reserve(spec) or (body.get('shareOriginals') is True and body.get('allowStore') is (not spec['reviewBeforeMerge'])),
                          'Confirm sending original documents for classification and the selected merge mode.')
                reserve=start_reserve(spec,len(specs))
                # Legacy clients omitted the limit. They only authorized the exact initial reservation.
                budget=spec['budgetCents'] if 'budgetCents' in body['spec'] else reserve
                for settings in specs:
                    settings['budgetCents']=budget
                L.require(reserve<=budget,'Batch exceeds the API spending limit. Reduce its scope or change the limit.')
                L.require(not spec.get('excerpt') or body.get('allowExcerpt') is True,'Confirm sending a document excerpt')
                if not fallback_start:
                    api_plan.check_expiry(spec['grantUntil'])
                    key = api_plan.authorize(body,reserve)
            if spec['model'] and spec['provider']!='responses':
                L.require(body.get('allowCodex') is True and any(
                    spec['model']==m['name'] and spec['effort'] in m['efforts'] for m in self.models),
                    'Check Codex access and confirm the selected model first.')
            if 'store' in spec['lanes']:
                L.require(body.get('allowStore') is (not spec['reviewBeforeMerge']),'Confirm the selected merge mode')
        guard=self.review_lock if action in ('start','resume','verify') else nullcontext()
        with guard,self.lock,closing(database()) as db,db:
            L.require(not self.closed,'Desk is shutting down')
            now = time.time()
            result = {'ok':True}
            if action=='start':
                L.running()
                if spec['workflow']=='calendar':
                    L.require(spec['startAt']>now,'The scheduled time passed. Preview a new start time.')
                if spec.get('reviewFile'):
                    blocked=file_blocker(db,spec['reviewFile'])
                    L.require(not blocked,blocked)
                L.require(shutil.disk_usage(L.STATE).free>=intake.DOWNLOAD_DISK_RESERVE,'Disk reserve reached')
                if key:
                    db.execute('BEGIN IMMEDIATE')
                    if 'creditRevision' in body or class_reserve(spec) and not spec.get('reviewFile'):
                        check_balance(db,body,spec['grantUntil'],reserve)
                    L.require(not reserve or spec.get('codexFallback') or self.pending(db)+reserve<=body['availableCents'],
                              'Include credit for other pending API runs or reduce the selection.')
                ids = []
                # All inserts use the same transaction. A race with another start rolls back the whole selection.
                for s in specs:
                    try:
                        if s.get('archiveMode','manual')!='manual':
                            s['_archiveConsent']=dict(policy=s['archiveMode'],at=now)
                            if (s.get('agentReview') and body.get('allowCodex') is True and body.get('checkPending') is True):
                                s['_checkPending']=True
                        if scope.discover(s):
                            # Newly registered attachments go first, without dropping older uncollected files.
                            s['_sourceStart']=ledger.execute('SELECT coalesce(max(id),0) FROM sources').fetchone()[0]
                        s['_costTariff']=run_costs.TARIFF
                        if s.get('agentReview'):
                            s['agentPolicy']=approval.agent_source.POLICY
                        if nonbidder:
                            s['_nonBidder'] = True
                        ids.append(db.execute("""INSERT INTO runs(city,spec,status,created,updated,due,message)
                            VALUES(?,?,'queued',?,?,?,?)""",
                            (s['city'],L.encode(s),now,now,s.get('startAt',0),
                             'Scheduled' if s.get('startAt') else 'Waiting for worker')).lastrowid)
                    except sqlite3.IntegrityError:
                        raise ValueError(s['city']+' is active. Preview again before starting.') from None
                db.executemany('INSERT INTO batches(run,batch) VALUES(?,?)',[(i,ids[0]) for i in ids])
                if body.get('sampleArchive') is True and any(s.get('_checkPending') for s in specs):
                    db.execute('INSERT INTO desk_settings VALUES(?,1)',('audit-batch:'+str(ids[0]),))
                if key:
                    bind_access(db,ids,body)
                if collection_classification(spec):
                    db.execute('INSERT INTO desk_settings VALUES(?,1)',(f'unlimited-classification-{ids[0]}',))
                db.commit()
                if key:
                    self.keys.update(dict.fromkeys(ids,key))
                result.update(id=ids[0],ids=ids,batch=ids[0])
            elif action=='verify':
                for entry in body.get('items') or []:
                    if isinstance(entry,dict):
                        fields.exclude_active(db,entry.get('id'))
                if body.get('compare') and isinstance(body.get('items'),list):
                    for entry in body['items']:
                        if isinstance(entry,dict):
                            ensure_no_reclassification(db,entry.get('id'))
                return self.verifier.start(ledger,db,body,self.pending(db),file_blocker)
            elif action=='stopVerification':
                self.verifier.cancel.set()
            elif action in ('workers','classificationLimit'):
                limit=body.get(action)
                L.require(type(limit) is int and 1<=limit<=MAX_WORKERS,f'Choose 1 to {MAX_WORKERS} workers.')
                db.execute("INSERT OR REPLACE INTO desk_settings VALUES(?,?)",(action,limit))
                result[action]=limit
            elif action=='updateCredit':
                L.require(body.get('confirmed') is True,'Confirm the API balance and cutoff.')
                confirm_credit(db,body,body.get('grantUntil'))
                result['credit']=api_credit(db)
            elif action=='budget':
                renewed=adjust_budget(db,body)
                bind_access(db,renewed,body)
                for ident, in db.execute('SELECT run FROM batches WHERE batch=?',(body['batch'],)):
                    self.deferred.pop(ident,None)
                for ident in renewed:
                    self.keys[ident]=body['apiKey']
            elif action=='increaseLimit':
                increase_limit(db,body)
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
        self.codex_batch.release(shutdown=True)
        self.deferred.clear()
        for cancel in self.cancels.values():
            cancel.set()
        db.execute("""UPDATE runs SET status=CASE WHEN status='running' THEN 'pausing' ELSE 'paused' END,
            message='Collection paused',due=CASE WHEN status='waiting' THEN -1 ELSE 0 END,updated=? WHERE status IN ('queued','running','waiting')""",(time.time(),))

    @staticmethod
    def slot_for(lane,s,row):
        if lane in ('file','register'):
            return 'host:'+L.domain(row['url'])
        if lane=='classify' and s.get('fieldReview'):
            return 'field-classify'
        return lane

    def waiting_for(self,db,slot):
        # Check and claim under the manager lock. Lower limits drain existing work.
        busy=list(self.slots.values()).count(slot)
        if not busy:
            return ''
        limit=worker_limit(db,'classificationLimit') if slot=='field-classify' else (2 if slot=='process' else 1)
        if busy<limit:
            return ''
        label={'field-classify':'classification (API and Codex)','classify':'legacy classification',
               'process':'text extraction','store':'archive storage','web':'paid web search'}.get(slot,slot.removeprefix('host:'))
        return f'Waiting for {label} · {busy}/{limit} slots in use.'

    def queue_messages(self,db,jobs):
        # A deferred run's saved message can become stale when a slot is
        # released or an operator changes the limit.
        with self.lock:
            for job in jobs:
                if job['status']!='queued' or job.get('due',0)>time.time():
                    continue
                slot=self.deferred.get(job['id'])
                wait=self.waiting_for(db,slot) if slot else ''
                if not wait and len(self.cancels)>=worker_limit(db):
                    wait=f'Waiting for a municipality worker · {len(self.cancels)}/{worker_limit(db)} slots in use.'
                if wait or slot or job['message'].startswith('Waiting for '):
                    job['message']=wait or 'Ready for the next worker.'

    def funding_status(self,db,data):
        """Show the current document separately from the policy for the next one."""
        with self.lock:
            connected=set(self.keys)
        saved={i for i, in db.execute('SELECT run FROM run_keychain')}
        paused={}
        for run,item in db.execute("""SELECT f.run,f.item FROM field_work f JOIN runs r ON r.id=f.run
                                      WHERE f.status='active' AND r.status='paused'"""):
            paused.setdefault(run,[]).append(item)
        for job in data['runs']:
            ident=job['id']
            job['keyMissing']=job['needsKey'] and ident not in connected
            budget=data['budgets'].get(job['batch'])
            if not budget or not budget['source'] or job['status'] not in ('running','paused','queued','waiting','pausing'):
                continue
            job['apiConnected']=ident in connected
            job['keyRestorable']=ident in saved and ident in connected
            if ident in paused:
                job['pausedReviews']=[]
                for item in paused[ident]:
                    try:
                        with closing(approval.open_managed(item)) as worker:
                            if worker.execute('SELECT 1 FROM docs WHERE id=? AND result IS NOT NULL',(item,)).fetchone():
                                state='saved'
                            elif not worker.execute('SELECT 1 FROM jobs').fetchone():
                                state='unsent'
                            else:
                                signed=fields.W.mode(worker)=='codex' or fields.S.setting(worker,'codex_from') is not None
                                state='codex' if signed else 'api'
                    except (OSError,sqlite3.Error,ValueError):
                        state='unknown'
                    job['pausedReviews'].append(state)
            if budget['source']!='codex':
                job['fundingReason']=funding_reason(data['credit'],budget,connected=ident in connected,classification=True)
                if (job['status']=='paused' and budget['source']=='apiFirst' and ident not in connected
                        and not data['credit'].get('expired') and not api_plan.cutoff_reached(budget['until'])):
                    job['keyMissing']=job['needsKey']=True
                    job['signedResumeAvailable']=signed_resume_available(db,ident,job['spec'],job['plan'])
            if job['status'] in ('running','pausing'):
                row=db.execute("""SELECT ref FROM steps WHERE run=? AND lane='classify'
                    AND status='active' ORDER BY id DESC LIMIT 1""",(ident,)).fetchone()
                if row:
                    try:
                        with closing(approval.open_managed(row[0])) as worker:
                            mode=fields.W.mode(worker)
                            if mode in ('codex','standard','8h'):
                                signed=mode=='codex' or fields.S.setting(worker,'codex_from') is not None
                                job['activeFunding']='codex' if signed else 'api'
                                if signed and not job.get('fundingReason'):
                                    switch=worker.execute("""SELECT detail FROM events WHERE kind='Continuing with Codex'
                                        ORDER BY rowid DESC LIMIT 1""").fetchone()
                                    if switch:
                                        job['switchReason']=json.loads(switch[0]).get('reason','')
                    except (OSError,sqlite3.Error,ValueError):
                        pass  # A worker may still be creating the document.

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
                            or not self.waiting_for(db,self.deferred[r[0]])),None)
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
                    if (self.field_worker or (self.field_runs or self.supervised_agent) and self.recovery_needed) and threading.current_thread() is self.threads[0] and time.monotonic()>=self.next_worker_check:
                        self.check_worker()
                    if (self.supervised_agent and threading.current_thread() is self.threads[0]
                            and pending_review.process_one(self,db)):
                        continue
                    if self.tick(db):
                        continue
                except Exception as exc:
                    print('Run controller error:',str(exc)[:250],flush=True)
                    delay=3
                with self.changed:
                    if not self.closed:
                        self.changed.wait(delay)

    def finish_scans(self,db,ledger,job):
        """Use the remaining allowance after classification. Scans never change a review result."""
        ident=job['id']
        batch=db.execute('SELECT batch FROM batches WHERE run=?',(ident,)).fetchone()[0]
        rows=db.execute("""SELECT item,sha FROM field_work f WHERE run=? AND status='staged'
            AND NOT EXISTS (SELECT 1 FROM steps WHERE run=f.run AND lane='ocr' AND ref=f.item AND status='ok')
            ORDER BY item""",(ident,)).fetchall()
        partial=0
        for item,sha in rows:
            L.running()
            try:
                source=L.get(ledger,'items',item)
                if not (source['media'] or '').startswith('application/pdf') or source['step'] not in ('merge','done'):
                    continue
                with db:
                    # A pause or stop can arrive between fetching the item and updating progress.
                    active=db.execute("UPDATE runs SET message=?,updated=? WHERE id=? AND status='running'",
                                      (f'Checking scanned pages for #{item}',time.time(),ident))
                    if not active.rowcount:
                        break
                key=self.keys.get(ident)
                if key and not funding_reason(api_credit(db),batch_budget(db,batch)):
                    grant=ocr_review.Grant(key,job['spec']['grantUntil'],run=ident,item=item)
                    result=self.scans.collection(ledger,item,sha,grant)
                else:
                    result=dict(state='partial',note='Paid scan check unavailable. Keeping local scan results.')
            except Exception as exc:
                result=dict(state='failed',note=str(exc)[:240])
            L.running()
            done=result['state']=='finished'
            partial+=int(not done)
            with db:
                log(db,job,'ocr',item,'Scan search','ok' if done else 'partial',result)
        return partial

    def tick(self,db):
        self.codex_batch.release()
        job = self.claim(db)
        if not job:
            return False
        ident=job['id']
        cancel=self.cancels[ident]
        token = L.cancelled.set(cancel)
        run_token = L.run_id.set(job['id'])
        cutoff_token=api_plan.live_cutoff.set(lambda: db.execute(
            "SELECT json_extract(spec,'$.grantUntil') FROM runs WHERE id=?",(ident,)).fetchone()[0])
        status,reason,due = 'failed','Unexpected interruption',0
        busy=False
        try:
            with closing(L.ledger()) as ledger:
                status,reason,due = self.unit(db,ledger,job)
                partial=0
                if job['spec'].get('paidOcr') and job['spec'].get('ocrMode')!='targeted' and (status in ('finished','incomplete','limit') or
                        status=='paused' and job['spec'].get('_pauseAfterReview') and not cancel.is_set()):
                    partial=self.finish_scans(db,ledger,job)
                if status in ('finished','incomplete') and ('file' in job['spec']['lanes'] or job['spec'].get('explore')):
                    summary,reasons=link_outcomes(db,ledger,job,time.time())
                    with db:
                        db.execute('INSERT OR REPLACE INTO link_outcomes VALUES(?,?,?)',
                                   (ident,L.encode(summary),L.encode(reasons)))
                    if job['spec'].get('explore'):
                        reason+=f" {summary['counts'].get('candidate',0)} new candidate file links. No documents downloaded."
                    elif summary['unresolved'] and scope.discover(job['spec']):
                        status='incomplete'
                        reason=f"{summary['unresolved']} unresolved links. "+reason
                    elif summary['unresolved']:
                        reason=f"{summary['unresolved']} links need attention. See Discovered links for reasons."
                if partial:
                    reason+=f' Scan search incomplete on {partial} document(s). See Search scanned pages.'
        except (Exception,SystemExit) as exc:
            busy=fields.locked(exc) and job['spec'].get('fieldReview')
            if busy:
                status,reason,due='paused','Database busy. Paused to preserve the saved review and billing.',0
            else:
                reason = str(exc)[:400] or 'Operation failed'
        finally:
            L.cancelled.reset(token)
            api_plan.live_cutoff.reset(cutoff_token)
            L.run_id.reset(run_token)
            # A second busy writer must not strand a running job or discard its
            # key. Only retry the final local transaction, never the work unit.
            while True:
                try:
                    status=self.finish_tick(db,job,status,reason,due,cancel,busy)
                    break
                except sqlite3.OperationalError as exc:
                    if self.closed or not fields.locked(exc):
                        raise
                    time.sleep(.1)
            if status!='queued' or self.closed:
                self.codex_batch.release(ident)
        return True

    def finish_tick(self,db,job,status,reason,due,cancel,busy):
        ident=job['id']
        with self.lock:
            with db:
                # Never spend SQLite's busy timeout holding the scheduler lock.
                # If another writer won, the caller waits outside this lock.
                timeout=db.execute('PRAGMA busy_timeout').fetchone()[0]
                try:
                    db.execute('PRAGMA busy_timeout=0')
                    db.execute('BEGIN IMMEDIATE')
                finally:
                    db.execute(f'PRAGMA busy_timeout={timeout}')
                current = db.execute('SELECT status FROM runs WHERE id=?',(job['id'],)).fetchone()[0]
                if current=='stopping':
                    status,reason = 'stopped','Stopped. Completed work is preserved.'
                    if job['spec'].get('fieldReview'):
                        with closing(L.ledger('ro')) as ledger:
                            fields.settle(db,ledger,ident,True)
                elif ident in self.halted:
                    status,reason='failed','Batch halted after API error. Review usage before a fresh run.'
                elif cancel.is_set() or L.paused():
                    status,reason = 'paused','Paused. Resume to continue from the last saved operation.'
                elif current=='pausing' and status=='queued':
                    status,reason = 'paused','API access paused. Completed search saved. Check Funding before continuing.'
                elif status=='limit':
                    # An operator can extend the limit while the final document is in flight.
                    stop=db.execute("SELECT json_extract(spec,'$._agentStop') FROM runs WHERE id=?",(ident,)).fetchone()[0]
                    if stop is not None and completed_reviews(db,ident)<stop:
                        status,reason='queued','Continuing with the increased classification limit.'
                    else:
                        status='paused'
                if busy:
                    db.execute("""UPDATE steps SET status='interrupted',detail=?
                        WHERE run=? AND lane='classify' AND status='active'""",
                        (L.encode(dict(reason='Database busy')),ident))
                if status=='paused' and job['spec'].get('fieldReview') and (busy or cancel.is_set()):
                    with closing(L.ledger('ro')) as ledger:
                        fields.settle(db,ledger,ident)
                if status in ('finished','stopped','failed','incomplete'):
                    bind_access(db,[ident],{})
                set_state(db,ident,status,reason,due)
            if status in ('finished','stopped','failed','incomplete'):
                self.keys.pop(ident,None)
            self.halted.discard(ident)
            self.cancels.pop(ident)
            self.slots.pop(ident,None)
            if status!='queued':
                self.deferred.pop(ident,None)
                self.retries.pop(ident,None)
        return status

    def web_search(self,db,ledger,job):
        # Reserve the one request durably before dispatch. A restart cannot bill it twice.
        with web_discovery.LOCK:
            L.running()
            provider=job['spec']['webProvider']
            if db.execute('''SELECT 1 FROM steps s JOIN batches b ON b.run=s.run
                WHERE b.batch=(SELECT batch FROM batches WHERE run=?) AND s.lane='web'
                AND s.status NOT IN ('ok','skipped') LIMIT 1''',(job['id'],)).fetchone():
                with db:
                    log(db,job,'web',0,provider,'skipped',dict(reason='Earlier batch search failed'))
                if job['spec'].get('outsideWeb'):
                    return 'failed','Skipped because a previous provider request failed in this batch.',0
                return 'paused','Batch web search interrupted. Continue without further external queries.',0
            q,hosts=web_discovery.query(ledger,job['spec'])
            with db:
                db.execute('BEGIN IMMEDIATE')
                previous=web_discovery.recent(db,job['spec'],q)
                if previous:
                    log(db,job,'web',0,provider,'skipped',dict(query=q,previous=previous,
                        reason='Identical query within the repeat window. Using saved links.'))
                    if job['spec'].get('outsideWeb'):
                        return 'finished',f"Skipped a recent query. See run #{previous['run']}.",0
                    return 'queued','Recent web search skipped. Checking saved links.',0
                step=log(db,job,'web',0,provider,'running',dict(query=q))
            try:
                result=web_discovery.discover(ledger,job,q,hosts)
                if job['spec'].get('outsideWeb'):
                    web_discovery.omit_shortlisted(db,job['spec']['city'],result)
            except Exception as exc:
                message=str(exc) if isinstance(exc,ValueError) else 'Web search interrupted.'
                with db:
                    db.execute("UPDATE steps SET status='error',detail=? WHERE id=?",(L.encode(dict(query=q,error=message)),step))
                if job['spec'].get('outsideWeb'):
                    return 'failed',message,0
                return 'paused',message+' Continue to skip web search.',0
            with db:
                db.execute("UPDATE steps SET status='ok',detail=? WHERE id=?",(L.encode(result),step))
            if job['spec'].get('outsideWeb') or job['spec'].get('publisherNetwork'):
                return 'queued',f"{provider} returned {result['results']} hits. Checking outside links.",0
            return 'queued',f"{provider} added {result['added']} new official document links.",0

    def screen_web(self,db,ledger,job):
        """Save the isolated screening result before queuing any downloads."""
        ident,s=job['id'],job['spec']
        row=db.execute("SELECT status,detail FROM steps WHERE run=? AND lane='web'",(ident,)).fetchone()
        info=json.loads(row['detail'])
        if row['status']=='skipped' and info.get('previous'):
            return 'finished',f"Skipped a recent query. See run #{info['previous']['run']}.",0
        if row['status']!='ok':
            return 'failed','No completed search to screen. Check the provider before starting a new search.',0
        if not job['plan']:
            if db.execute("SELECT 1 FROM steps WHERE run=? AND lane='codex'",(ident,)).fetchone():
                return 'failed','Screening interrupted. No automatic retry.',0
            candidates=info['candidates']
            plan=dict(choices=[],added=0,skipped='No new outside links.')
            if candidates:
                with db:
                    L.running()
                    step=log(db,job,'codex',None,'codex:'+s['model'],'active',dict(count=len(candidates)))
                    set_state(db,ident,'running','Screening search titles and snippets')
                try:
                    plan=web_discovery.screen(s,candidates,scope.years(ledger,s))
                except (Exception,SystemExit) as exc:
                    self.failed_step(db,step,exc)
                    raise
            with db:
                if candidates:
                    db.execute("UPDATE steps SET status='ok',detail=? WHERE id=?",(L.encode(plan),step))
                db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(plan),ident))
        else:
            plan=job['plan']
        if s['lanes'] and plan['choices']:
            if 'externalFiles' not in plan:
                with L.desk_slot(),L.worker_write(ledger):
                    plan['externalFiles']=web_discovery.pin_files(ledger,job,info,plan)
                with db:
                    db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(plan),ident))
            return 'queued','Shortlist saved. Downloading selected documents.',0
        return 'finished',f"{plan['added']} shortlisted from {info['results']} web results. No downloads.",0

    def save_progress(self,db,sql,params):
        """Keep the worker's result until its separate history transaction commits."""
        # A pause can arrive after collection committed. Finish the receipt before
        # acknowledging it. As in finish_tick, wait outside the manager lock.
        while True:
            try:
                with db:
                    db.execute(sql,params)
                return
            except sqlite3.OperationalError as exc:
                if self.closed or not fields.locked(exc) or db.in_transaction:
                    raise
                time.sleep(.1)

    def check_codex(self):
        if self.codex_hold:
            raise fields.CodexUnavailable(self.codex_hold)

    def unit(self,db,ledger,job):
        L.running()
        s = job['spec']
        # Also catches a restart between committing a result and pausing the run.
        if review_remaining(db,job)==0:
            return 'limit','Classification limit reached. Choose how many more documents to classify.',0
        if not scope.years(ledger,s):
            return 'finished','No open target years in this range.',0
        if s.get('webProvider') and not db.execute("SELECT 1 FROM steps WHERE run=? AND lane='web'",(job['id'],)).fetchone():
            # A second paid search must not occupy a worker waiting on the provider lock.
            with self.lock:
                wait=self.waiting_for(db,'web')
                if wait:
                    self.deferred[job['id']]='web'
                    return 'queued',wait,0
                self.slots[job['id']]='web'
            return self.web_search(db,ledger,job)
        if s.get('outsideWeb') and 'externalFiles' not in job['plan']:
            return self.screen_web(db,ledger,job)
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
        used = list(db.execute("""SELECT lane,ref,status,at,
                 CASE WHEN lane IN ('file','register') AND status='error' THEN json_extract(detail,'$.accessFailure') END AS access_failure
                 FROM steps WHERE run=? AND pass=?
                 AND status!='interrupted' AND lane NOT IN ('codex','investigate','web','publishers','repository','authority','network') ORDER BY id""",(job['id'],job['pass'])))
        seen = {(x['lane'],x['ref']) for x in used}
        deferred=[x['ref'] for x in used if x['status']=='deferred']
        retry=db.execute("""SELECT id,ref,detail FROM steps WHERE run=? AND status='budget_retry'
                         ORDER BY id LIMIT 1""",(job['id'],)).fetchone()
        flow=s['workflow']
        if flow=='advanced' and sum(x['status']=='error' for x in used)>=3:
            return 'failed','Three errors in this pass. Inspect the activity and Issues.',0
        recover=recovery(db,job['id']) if s.get('classModel') else None
        if recover:
            # Finish the interrupted document with its exact request hashes and
            # prices. The next unit reads the newly selected model from runs.
            pinned=db.execute('SELECT model,effort FROM verification_jobs WHERE id=? AND run=?',
                              (recover['id'],job['id'])).fetchone()
            s=dict(s,classModel=pinned['model'],classEffort=pinned['effort'])
        if s.get('_pauseAfterReview') and (not recover or recover['id']!=s['_pauseAfterReview']):
            return 'paused','Selected document changed. No other work started.',0
        repeat=s.get('reviewFile',{}).get('reclassify')
        if repeat:
            prior=db.execute('SELECT status,message FROM verification_jobs WHERE run=?',(job['id'],)).fetchone()
            if prior and not recover:
                return 'finished',prior['message'],0
            follow_item=('classify',s['reviewFile']['id'])
        else:
            follow_item=('classify',recover['item']) if recover else pipeline_next(db,ledger,job)
        # Keep processing newly downloaded files while signed reviews wait.
        # Their ordinary field_work claims preserve the exact revision on resume.
        with self.lock:
            hold=self.codex_hold if s.get('agentReview') else ''
            connected=job['id'] in self.keys
            blocked_reviews=frozenset(self.blocked_reviews) if hold else ()
        funding_blocked=False
        if hold and s.get('codexFallback') and s['classModel']!=scope.AGENT_CODEX_MODEL:
            batch=db.execute('SELECT batch FROM batches WHERE run=?',(job['id'],)).fetchone()[0]
            funding_blocked=funding_reason(api_credit(db),batch_budget(db,batch),classification=True,
                                           connected=connected or not s.get('_resumeSigned'))
        signed_hold=classification_waits_for_codex(s,hold,funding_blocked)
        waiting_review=bool(follow_item and follow_item[0]=='classify' and
                            (signed_hold or follow_item[1] in blocked_reviews))
        if waiting_review:
            follow_item=None
        if s.get('fieldReview'):
            self.check_workflow(s)
            for item, in db.execute("SELECT item FROM field_work WHERE run=? AND status='active' ORDER BY message IS ? DESC,item",
                                    (job['id'],fields.RETRY)):
                if signed_hold or item in blocked_reviews:
                    waiting_review=True
                    continue
                follow_item=('classify',item)
                break
        if retry and (signed_hold or retry['ref'] in blocked_reviews):
            waiting_review=True
            retry=None
        if not follow_item and retry:
            # This document was previously selected in this exact run, before
            # any API calls. Never substitute changed bytes or another revision.
            current=L.get(ledger,'items',retry['ref'])
            pin=json.loads(retry['detail'])
            if (current['sha']!=pin['sha'] or current['revision']!=pin['revision'] or
                    current['owner'] and current['expires']>time.time() or
                    not verification.sections.units(current,True)):
                with db:
                    db.execute("UPDATE steps SET status='changed' WHERE id=?",(retry['id'],))
                return 'queued','Deferred file changed or claimed. Check its current status in Documents.',0
            follow_item=('classify',retry['ref'])
        else:
            retry=None
        if deferred and not follow_item:
            message=f'Insufficient remaining batch budget. {len(deferred)} deferred, starting with #{deferred[0]}. Edit budget and continue.'
            batch=db.execute('SELECT batch FROM batches WHERE run=?',(job['id'],)).fetchone()[0]
            minimum=verification.sections.topic_cost(s['classModel'])
            if batch_budget(db,batch)['left']<minimum*10_000_000 or (flow=='advanced' and len(used)>=s['limit']):
                return 'paused',message,0
        if not follow_item and flow=='advanced' and len(used)>=s['limit']:
            if waiting_review:
                return 'paused',hold,0
            return self.complete(job,'Operation limit reached.')
        limited=False
        picked=set()
        if flow=='quick':
            picked.update(deferred)
            for row in db.execute("SELECT lane,ref,detail FROM steps WHERE run=? AND status='ok' AND lane IN ('file','store','process','classify')",(job['id'],)):
                doc=json.loads(row['detail']).get('item') if row['lane']=='file' else row['ref']
                if doc:
                    picked.add(doc)
            limited=len(picked)>=s['documents']
        discover=scope.discover(s)
        delayed,cooling,outages=[],{},{}
        access={} if s.get('outsideWeb') else publisher_backoff(ledger,used,seen)
        exhausted=set()
        if (not s.get('outsideWeb') and s['mode']!='untried' and
                any(r['status']=='error' and r['lane'] in ('file','register') for r in used)):
            delayed,cooling=retry_timeouts(db,ledger,job,seen,outages=outages,exhausted=exhausted)
        if discover:
            if (not follow_item and not s.get('seed') and any(r['lane']=='register' and r['status']=='error' for r in used)
                    and not public_navigation.replacement(ledger,s['city'])
                    and not db.execute("SELECT 1 FROM transcript WHERE run=? AND event='Homepage check'",(job['id'],)).fetchone()
                    and db.execute('''SELECT 1 FROM steps WHERE run=? AND lane='register' AND status='error'
                                 AND json_extract(detail,'$.error') IN
                                 ('URL requires a checked official host and a public GET route','Unsafe redirect',
                                  'Public site HTTP 301. Redirects require separate verification.',
                                  'Public site HTTP 308. Redirects require separate verification.')''',
                                 (job['id'],)).fetchone()):
                try:
                    target=public_navigation.confirm_move(ledger,s['city'])
                    result=target or 'No confirmed homepage move.'
                except (ValueError,OSError):
                    L.running()
                    result='Could not verify a replacement homepage. Original host restrictions retained.'
                with db:
                    db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                               (job['id'],time.time(),'Homepage check',result))
            s=scope.discovery_seed(ledger,s)
        cooling.update(access)
        seed = None if limited or follow_item else scope.seed_row(ledger,s,seen)
        if seed and intake.urlsplit(seed['url']).hostname in cooling:
            seed=None
        publishers=None
        if s.get('publisherNetwork'):
            import publisher_network
            publishers=publisher_network.saved(db,job['id'])
            if publishers:
                s=dict(s,_publisherRefs=publishers['files'])
            elif not seed and not follow_item:
                if hold:
                    return 'paused',hold,0
                return publisher_network.advance(self,db,ledger,job)
        follow=bool(s.get('investigator') and job['plan'] and 'followup' not in job['plan'] and job['plan'].get('investigate_now'))
        explore=s.get('explore')
        discovery=job['plan'].get('discovery',{})
        assessing=discover and discovery.get('nextRound')
        # A resumed run may predate support for embedded listings.
        if assessing and not follow_item and any(
                scope.eligible(row,s,scope.years(ledger,s),job['plan'],'register')
                for row in scope.embedded_indexes(ledger,s,seen)):
            assessing=False
        next_round=assessing or explore and job['plan'].get('nextRound')
        planner_held=hold and s['model'] and s['provider'] in ('','codex') and (not job['plan'] or follow or next_round)
        if not planner_held and not seed and not follow_item and not cooling and not (delayed and next_round) and s['model'] and (not job['plan'] or follow or next_round):
            task='investigate' if follow else 'codex'
            expected=job['plan'].get('rounds',0) if explore else 0
            if assessing:
                expected=discovery.get('rounds',0)+int(not job['plan'].get('skipped'))
            if db.execute("SELECT count(*) FROM steps WHERE run=? AND lane=? AND status NOT IN ('auth_rejected','retry_authorized')",(job['id'],task)).fetchone()[0]!=expected:
                return 'failed','Planning was interrupted. Start a new run to authorize another turn.',0
            if assessing:
                L.require(discovery.get('rounds',0)<scope.EXPLORE_ROUNDS,'Discovery limit reached.')
                packet,new=exploration.inputs(db,ledger,dict(job,spec=s,plan=discovery))
                if not new and not packet['coverage']['checked']:
                    return 'incomplete','No checked official indexes or new navigation links available.',0
            elif explore:
                L.require(expected<scope.EXPLORE_ROUNDS and not job['plan'].get('stop'),'Exploration limit reached.')
                packet,new=exploration.inputs(db,ledger,job)
                if not new:
                    reason='No new navigation links on the checked pages.'
                    with db:
                        db.execute('UPDATE runs SET plan=? WHERE id=?',
                                   (L.encode(dict(job['plan'],nextRound=False,stop=reason)),job['id']))
                    return 'finished',reason,0
                if s['provider']=='responses':
                    # Only mark the menu actually sent as seen, including byte-limit trims.
                    _,packet=api_plan.payload(packet,s['effort'],s['model'])
                    L.require(packet['registers'],'Reduce the number or length of filters.')
            elif follow:
                s=dict(s,model=s['investigator'])
                packet,new=investigation(db,ledger,job)
            else:
                packet,new = scope.plan_inputs(ledger,dict(s,seed='') if discover else s,seen)
            is_api = s.get('provider')=='responses'
            if not packet['registers'] and not packet['topics'] and not follow and not assessing:
                if not s.get('investigator') and not class_reserve(s):
                    with self.lock:
                        self.keys.pop(job['id'],None)
                with db:
                    db.execute('UPDATE runs SET plan=? WHERE id=?',
                               (L.encode(dict(aliases=[],routes=[],skipped='No topics or eligible registers. No model turn used.')),job['id']))
                return 'queued','No planner call needed',0
            with self.lock,db:
                L.running()
                route=s['model']
                if is_api:
                    # Serialize authorization and the step reservation with live limit edits.
                    db.execute('BEGIN IMMEDIATE')
                    batch=db.execute('SELECT batch FROM batches WHERE run=?',(job['id'],)).fetchone()[0]
                    budget=batch_budget(db,batch)
                    needed=api_plan.RATES[s['model']][2]
                    credit=api_credit(db)
                    connected=job['id'] in self.keys
                    if not connected and not (credit.get('expired') or api_plan.cutoff_reached(budget['until'])):
                        return 'paused','API key disconnected. Reconnect in Funding, then continue.',0
                    reason=funding_reason(credit,budget,connected=connected,minimum=needed)
                    if reason:
                        if not s.get('_searchFallback'):
                            return 'paused',reason+'. Edit funding and resume.',0
                        if follow:
                            # Optional investigation may include an excerpt authorized for API use only.
                            plan=combined_plan(job['plan'],dict(aliases=[],routes=[],skipped=reason))
                            db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(plan),job['id']))
                            return 'queued','Skipped API follow-up. '+reason,0
                        is_api=False
                        route=scope.AGENT_CODEX_MODEL
                        s=dict(s,provider='codex',model=route.removeprefix('codex:'),effort='low')
                step = log(db,job,task,None,route,'active',dict(model=s['model'],effort=s['effort'],packet=packet))
                set_state(db,job['id'],'running','Checking official sources and coverage' if assessing else
                          'API planning in progress' if is_api else 'Codex is planning the search')
            try:
                if is_api:
                    with self.lock:
                        L.running()
                        key=self.keys.get(job['id'])
                        if not key or db.execute("SELECT 1 FROM runs WHERE id=? AND status='pausing'",(job['id'],)).fetchone():
                            # A peer's credential was refused between reserving and sending.
                            # This intent never left the Desk, so it is safe to reconnect.
                            reason='API access paused before sending. Check Funding before continuing.'
                            with db:
                                db.execute("UPDATE steps SET status='auth_rejected',detail=? WHERE id=?",
                                           (L.encode(dict(error=reason)),step))
                            return 'paused',reason,0
                    def record_usage(inputs,outputs):
                        with db:
                            if explore:
                                db.execute('INSERT INTO exploration_usage VALUES(?,?,?,?)',(step,job['id'],inputs,outputs))
                                return
                            table='extra_usage' if follow else 'api_usage'
                            db.execute(f'INSERT INTO {table} VALUES(?,?,?)',(job['id'],inputs,outputs))
                    record_usage.trace=lambda event,data: console_log.record(db,job['id'],event,data)
                    try:
                        plan = api_plan.plan(s,packet,key,record_usage)
                    except (api_plan.CreditExhausted,api_plan.AuthenticationError) as exc:
                        if not s.get('_searchFallback'):
                            raise
                        with self.lock,db:
                            db.execute("UPDATE steps SET status='auth_rejected',detail=? WHERE id=?",
                                       (L.encode(dict(error=str(exc))),step))
                            if follow:
                                plan=combined_plan(job['plan'],dict(aliases=[],routes=[],skipped=str(exc)))
                                db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(plan),job['id']))
                                return 'queued','Skipped API follow-up. '+str(exc),0
                            s=dict(s,provider='codex',model=scope.AGENT_CODEX_MODEL.removeprefix('codex:'),effort='low')
                            is_api=False
                            step=log(db,job,task,None,scope.AGENT_CODEX_MODEL,'active',dict(model=s['model'],effort='low',packet=packet))
                        plan=codex_plan.plan(s,packet)
                    if not explore and (follow or not s.get('investigator')) and not class_reserve(s):
                        with self.lock:
                            self.keys.pop(job['id'],None)
                elif explore or assessing:
                    plan=exploration.signed_plan(s,packet)
                else:
                    plan = codex_plan.plan(s,packet)
                L.running()
                with L.desk_slot(),L.worker_write(ledger):
                    selection=dict(s,explore=True,topics=[],families=[],types=[]) if assessing else s
                    plan = scope.record_routes(ledger,selection,plan,new)
                with db:
                    if explore or assessing:
                        plan['offered']=[L.sha(new[r['id']]['url'].encode()) for r in packet['registers']]
                        if assessing:
                            state=exploration.advance(discovery,plan)
                            state['assessment']=plan['assessment']
                            combined=dict(job['plan'],discovery=state,
                                          routes=job['plan']['routes']+plan['routes'])
                        else:
                            combined=exploration.advance(job['plan'],plan)
                    else:
                        combined=combined_plan(job['plan'],plan)
                    db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(combined),job['id']))
                    db.execute("UPDATE steps SET status='ok',detail=? WHERE id=?",(L.encode(plan),step))
            except (api_plan.AuthenticationError,api_plan.AccessRejected) as exc:
                # Only a definite pre-generation rejection may be resumed without a receipt.
                reason=str(exc)
                with self.lock,db:
                    db.execute("UPDATE steps SET status='auth_rejected',detail=? WHERE id=?",
                               (L.encode(dict(error=reason)),step))
                    self.pause_access(db,batch,job['id'],key,reason,invalid=isinstance(exc,api_plan.AuthenticationError))
                return 'paused',reason,0
            except (Exception,SystemExit) as exc:
                self.failed_step(db,step,exc)
                if (discover and not is_api and not follow and not s.get('investigator')
                        and isinstance(exc,(codex_plan.IncompleteTurn,TimeoutError))
                        and not L.cancelled.get().is_set() and not L.paused()):
                    # The planner only ranks eligible indexes and proposes navigation.
                    # Preserve its error and any prior selections. Never guess a route,
                    # retry an uncertain submission or declare coverage sufficient.
                    state=dict(discovery,nextRound=False,heldStep=step,
                               stop='Codex search interrupted. Coverage incomplete. Usage unconfirmed.')
                    plan=dict(job['plan'] or dict(aliases=[],routes=[]),discovery=state)
                    with db:
                        db.execute('UPDATE runs SET plan=? WHERE id=?',(L.encode(plan),job['id']))
                    return 'queued','Search interrupted. Continuing eligible work without repeating the search.',0
                with self.lock,db:
                    if is_api or not (L.cancelled.get().is_set() or L.paused()):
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
            if class_reserve(s) or s.get('fieldReview'):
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
                if s.get('classModel') and ('file' not in s['lanes'] or s.get('finishSaved')):
                    # Only the explicit recovery path may revisit a paid attempt.
                    seen.update(('classify',x[0]) for x in db.execute(
                        'SELECT item FROM verification_jobs WHERE run=?',(job['id'],)))
                if s.get('fieldReview'):
                    seen.update(claimed_reviews(db,ledger,s['city']))
                skipped=set()
                if s['mode']=='new' and 'file' in lanes:
                    seen.update(('file',row[0]) for row in db.execute(
                        'SELECT source FROM skipped_urls WHERE run=?',(job['id'],)))
                # Snapshot before opening candidate cursors. Never wait for the
                # manager lock while a SQLite reader could be delaying a writer.
                with self.lock:
                    busy={slot for slot in set(self.slots.values()) if self.waiting_for(db,slot)}
                available=set()
                embedded_limit=False
                missing={}
                if discover and sum(r['lane']=='file' and r['status']=='error' for r in used)>=4:
                    missing=exploration.missing_directories(db,ledger,job)
                selection=dict(s,_missingDirectories=missing,_coolingHosts=set(cooling))
                deferred_files={}
                for k,r in scope.candidates(ledger,selection,job['plan'],seen,dispatch=not limited and not cooling,
                                            skipped=skipped if not limited else None):
                    if k=='classify' and (signed_hold or r['id'] in blocked_reviews):
                        waiting_review=True
                        continue
                    if k=='register' and r.get('verified_parent'):
                        # Stop unbounded publisher pagination, but drain eligible files first.
                        embedded_limit=ledger.execute('''SELECT count(*) FROM sources s JOIN events e
                            ON e.entity='source' AND e.ref=s.id WHERE s.city=? AND s.kind='register'
                            AND e.action='verified_embed' AND json_extract(e.info,'$.run')=?''',
                            (s['city'],job['id'])).fetchone()[0]>=12*scope.EXPLORE_ROUNDS
                        if embedded_limit:
                            continue
                    if k in ('register','file') and intake.urlsplit(r['url']).hostname in cooling:
                        continue
                    if limited and (k in ('file','register') or r['id'] not in picked):
                        continue
                    if missing and k=='file' and r['kind']=='file':
                        directory=scope.file_directory(r['url'])
                        if directory in missing:
                            deferred_files.setdefault(directory,[]).append(r['id'])
                            continue
                    if k not in best or (k=='register' and r['id'] in rank and
                         (best[k] not in rank or rank.index(r['id'])<rank.index(best[k]))):
                        best[k] = r['id']
                        if self.slot_for(k,s,r) in busy:
                            available.discard(k)
                        else:
                            available.add(k)
                    if order[0] in available and (order[0]!='register' or not rank or best[order[0]]==rank[0]):
                        break
                if skipped:
                    # Build the list before taking the single run-history writer.
                    self.save_progress(db, """INSERT OR IGNORE INTO skipped_urls(run,source)
                                      SELECT ?,value FROM json_each(?)""",
                                  (job['id'],L.encode(sorted(skipped))))
                if not best and deferred_files:
                    # Probe distant eligible files only after healthy paths drain.
                    # A success reopens the folder. No guessed URLs or permanent exclusions.
                    for directory,ids in deferred_files.items():
                        n=missing[directory]
                        if n<6:
                            best['file']=ids[len(ids)//2 if n==4 else -1]
                            break
                if not best:
                    # Check one public address set only after draining other eligible work.
                    for host,(url,due,misses) in outages.items():
                        if misses>=3 or due>time.time():
                            continue
                        slot='host:'+L.domain(url)
                        with self.lock:
                            wait=self.waiting_for(db,slot)
                            if wait:
                                self.deferred[job['id']]=slot
                                return 'queued',wait,0
                            self.slots[job['id']]=slot
                        hosts=json.loads(ledger.execute('SELECT hosts FROM authorities WHERE city=?',
                                                        (job['city'],)).fetchone()[0])
                        if publishers and url in publishers['files'].values():
                            hosts=[L.domain(url)]
                        ok=intake.reachable(url,hosts)
                        with db:
                            db.execute("INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)",
                                       (job['id'],time.time(),'Connection check',L.encode(dict(host=host,ok=ok))))
                        return 'queued',host+(' responded. Rechecking eligible sources.' if ok else
                                              ' is unreachable. Document retries preserved.'),0
                    if outages:
                        waiting=[due for _,due,n in outages.values() if n<3]
                        names=', '.join(outages)
                        if not waiting and not delayed:
                            return 'paused','Connection still unavailable for '+names+'. Resume to check again.',0
                        return 'queued','Waiting to check connection to '+names,min(waiting+delayed)
                    # Recurring jobs have their own next pass. A single delayed URL
                    # must not postpone discovery on healthy pages until it is due.
                    # Keep host-wide backoff in this pass so a new pass cannot bypass it.
                    if delayed and (flow not in REPEAT or cooling):
                        return 'queued','Waiting to retry temporary publisher failures',min(delayed)
                    if access:
                        names=', '.join(f'{host} ({reason})' for host,(reason,_) in access.items())
                        checks=[due for _,due in access.values() if due]
                        if checks:
                            return 'queued','Publisher backoff for '+names,min(checks)
                        return 'incomplete','Repeated access failures on '+names+'. Remaining links preserved for a later collection.',0
                    if deferred:
                        return 'paused',message,0
                    if waiting_review or planner_held:
                        return 'paused',hold,0
                    if exhausted:
                        return 'incomplete',f'{len(exhausted)} public sources exhausted their delivery attempts. Check Issues.',0
                    if embedded_limit:
                        return 'incomplete','Embedded navigation limit reached. Coverage remains unverified.',0
                    if explore:
                        if job['plan'].get('stop'):
                            return 'finished',job['plan']['stop']+'.',0
                        with db:
                            db.execute('UPDATE runs SET plan=? WHERE id=?',
                                       (L.encode(dict(job['plan'],nextRound=True)),job['id']))
                        return 'queued','Checking for deeper navigation links',0
                    if (s.get('investigator') and 'followup' not in job['plan'] and
                        (s.get('excerpt') or s['gap'] or not successful_work(db,job,ledger))):
                        with db:
                            db.execute('UPDATE runs SET plan=? WHERE id=?',
                                (L.encode(dict(job['plan'],investigate_now=True)),job['id']))
                        return 'queued','Investigating missing sources',0
                    if discover:
                        if discovery.get('stop'):
                            if discovery.get('heldStep'):
                                return 'incomplete',discovery['stop'],0
                            if deferred_files:
                                count=sum(map(len,deferred_files.values()))
                                return 'incomplete',f'{count} eligible links deferred after repeated HTTP 404/410 responses. Coverage remains incomplete. Retry in a later collection.',0
                            check=discovery['assessment']
                            if publishers:
                                gap=publishers['gap'] or publisher_network.report(db,ledger,job['id'])['gap']
                                if gap:
                                    return 'incomplete',gap+' See Publishing bodies.',0
                            if discovery['stop']=='Planning limit reached':
                                return 'incomplete','Discovery limit reached. Coverage remains unverified.',0
                            if not check['sufficient']:
                                return 'incomplete','. '.join(check['issues']+[check['reason']]),0
                            return 'finished',check['reason'],0
                        with db:
                            db.execute('UPDATE runs SET plan=? WHERE id=?',
                                (L.encode(dict(job['plan'],discovery=dict(discovery,nextRound=True))),job['id']))
                        return 'queued','Checking additional official sources',0
                    if limited:
                        return 'finished','Quick document limit reached.',0
                    if flow=='advanced':
                        return self.complete(job,'No more eligible work for these filters.')
                    return drained(db,ledger,job)
                lane = next(k for k in order if k in (available or best))
                ref = best[lane]
            row = L.get(ledger,'sources' if lane in ('file','register') else 'items',ref)
            L.require(row['city']==s['city'],'Work belongs to a different municipality')
            if s.get('reviewFile'):
                # Recheck on dispatch too. The job may have waited in the queue.
                pinned=s['reviewFile']
                L.require(lane=='classify' and ref==pinned['id'] and s['reviewBeforeMerge']
                          and file_preview(ledger,db,pinned,restoring=bool(recover))==pinned,'Selected file changed. Preview it again.')
            label = row['title'] or row['url'][:240]
            # Run-specific scope decision, before any claim, token count or model call.
            # Leave the original available to other years. Never interrupt paid recovery.
            if (lane=='classify' and row['step']=='initial' and not recover and not s.get('reviewFile')
                    and not db.execute("SELECT 1 FROM field_work WHERE item=?",(ref,)).fetchone()):
                with L.worker_write(ledger):
                    related=meetings.refresh(ledger,row)
                if (s.get('agentPolicy') == approval.agent_source.V5
                        and (related or {}).get('relationship') != 'attachment'):
                    related = None  # Only an independently supported link can exclude a new original.
                if meetings.outside(related,scope.years(ledger,s)):
                    reason=f"Related meeting {related['number']} on {related['date']} outside selected years. Classification skipped."
                    with db:
                        log(db,job,lane,ref,label,'skipped',dict(stage='outside',detail=reason,meeting=related))
                    return 'queued',reason,0
            with self.lock,db:
                L.running()
                if lane=='classify' and s.get('agentReview'):
                    # Read under the same lock as claim, including edits during discovery.
                    live=json.loads(db.execute('SELECT spec FROM runs WHERE id=?',(job['id'],)).fetchone()[0])
                    pinned=db.execute('SELECT model,fallback FROM classification_routes WHERE run=? AND item=?',
                                      (job['id'],ref)).fetchone()
                    if pinned:
                        live.update(classModel=pinned[0],codexFallback=bool(pinned[1]))
                    if (class_reserve(live) and job['id'] not in self.keys
                            and not can_run_signed(db,job['id'],live,job['plan'])):
                        return 'paused','Saved classification needs API access. Confirm the key before continuing.',0
                    s=live
                    job=dict(job,spec=s)
                slot=self.slot_for(lane,s,row)
                wait=self.waiting_for(db,slot)
                if wait:
                    self.deferred[job['id']]=slot
                    return 'queued',wait,0
                if lane=='classify':
                    try:
                        if s.get('fieldReview'):
                            key=self.keys.get(job['id']) if class_reserve(s) else None
                            if s.get('codexFallback'):
                                # Calculate the routing hint before claim opens a write
                                # transaction. reserve() checks actual funds at dispatch.
                                job['fundingReason']=funding_reason(api_credit(db),batch_budget(db,batch),classification=True,
                                    connected=key is not None or not s.get('_resumeSigned'))
                            if self.codex_hold and (ref in self.blocked_reviews or
                                    classification_waits_for_codex(s,self.codex_hold,job.get('fundingReason'))):
                                return 'queued',self.codex_hold,0
                            fields.claim(db,job['id'],row,complete=scope.archive_work(s),spec=s)
                            if s.get('codexFallback') and job['fundingReason']:
                                # Preserve the key for receipt reconciliation on an existing review.
                                held=db.execute("SELECT held FROM field_work WHERE item=?",(ref,)).fetchone()[0]
                                if not held:
                                    job['fundingUnavailable']=True
                                    key=None
                        else:
                            fields.exclude_active(db,ref)
                    except ValueError as exc:
                        log(db,job,lane,ref,label,'error',dict(error=str(exc)))
                        if db.execute("SELECT 1 FROM field_work WHERE run=? AND item=? AND status='active'",
                                      (job['id'],ref)).fetchone():
                            return 'paused',str(exc),0
                        return 'queued',str(exc),0
                if lane=='classify' and not s.get('fieldReview'):
                    signed=codex_review.agent(s['classModel'])
                    opts={'cents':0} if signed else verification.model.OPTIONS[s['classModel']]
                    units=verification.sections.units(row,s.get('completeArchive'),repeat) if s.get('sectional') else 1
                    if not units:
                        return 'queued','Archive record already complete.',0
                    amount=units*opts['cents']
                    rolling=s.get('economy') and not s.get('reviewFile')
                    plan=None
                    if recover:
                        prior=db.execute('SELECT * FROM verification_jobs WHERE id=? AND run=?',
                                         (recover['id'],job['id'])).fetchone()
                        L.require(prior and prior['units']==units,'Document size changed. Preview again.')
                        amount=max(recover['retryCents'],amount-recover['saved']*opts['cents']//4)
                        # A rolling job checks the next unsaved request only,
                        # after replaying the exact original request hashes.
                        if recover.get('diagnosis') or db.execute('SELECT 1 FROM review_windows WHERE job=?',(prior['id'],)).fetchone():
                            amount=0
                    elif rolling:
                        plan=verification.sections.economy_plan(row,s)
                        amount=plan['reserve'] if plan else opts['cents']
                    if not db.in_transaction:
                        db.execute('BEGIN IMMEDIATE')
                    if retry:
                        db.execute("UPDATE steps SET status='retried' WHERE id=?",(retry['id'],))
                    capped=not signed and not batch_budget(db,batch)['unlimitedClassification']
                    if capped and batch_budget(db,batch)['left']<amount*10_000_000:
                        if rolling and not recover:
                            log(db,job,lane,ref,label,'deferred',dict(sha=row['sha'],revision=row['revision'],reserve=amount))
                            return 'queued',f'Deferred #{ref}. Next section reserves ${amount/100:.2f}. Checking other files.',0
                        return 'paused',f'Insufficient remaining batch budget for classification #{ref}. Need ${amount/100:.2f} for {units} review unit(s). Edit budget and resume.',0
                    if not signed:
                        funds=credit_left(db)
                        if api_credit(db).get('expired') or capped and funds is not None and funds<amount*10_000_000:
                            return 'paused',CREDIT_PAUSE,0
                        api_plan.check_expiry(s['grantUntil'])
                    key=None if signed else self.keys[job['id']]
                    if recover:
                        classification=verification.resume_job(ledger,db,prior,row,s)
                        classification['retry']=self.retries.pop(job['id'],None)
                    else:
                        classification=verification.enqueue(db,job['id'],row,s,units)
                        if rolling:
                            db.execute('INSERT INTO review_windows VALUES(?,?,?)',(classification['id'],amount,int(bool(plan))))
                self.slots[job['id']]=slot
                pending_step = lane=='classify' and s.get('backgroundReview') and db.execute(
                    "SELECT id FROM steps WHERE run=? AND lane='classify' AND ref=? AND status='background'",
                    (job['id'],ref)).fetchone()
                if pending_step:
                    step=pending_step[0]
                    db.execute("UPDATE steps SET status='active' WHERE id=?",(step,))
                else:
                    step = log(db,job,lane,ref,label,'active',dict(id=ref,title=label,url=row['url'],
                                 sha=row.get('sha'),pass_number=job['pass']))
                set_state(db,job['id'],'running',f'{lane.capitalize()} #{ref} · {label}')
            try:
                if lane=='classify' and s.get('fieldReview'):
                    def admit(ceiling):
                        with self.lock:
                            L.running()
                            fields.reserve(db,batch,ref,ceiling,funded_budget)
                    job['codexGate']=self.check_codex
                    outcome=fields.classify(db,ledger,job,row,key,admit)
                    if outcome.get('codexUnavailable'):
                        with self.lock:
                            self.codex_hold=outcome['codexUnavailable']
                    if (s.get('_checkPending') and outcome.get('stage')=='staged'
                            and not outcome.get('stored') and not outcome.get('awaitingStorage')):
                        pending_review.follow_up(self,ledger,db,ref,s,outcome)
                    if (s.get('scanOcr') and not s.get('paidOcr') and s.get('ocrMode','after')=='after'
                            and outcome.get('stage')=='staged'
                            and not outcome.get('awaitingStorage')
                            and (row['media'] or '').startswith('application/pdf')):
                        # A separate search aid must never pause or repeat a paid reading.
                        try:
                            self.scans.submit(ledger,{'item':ref})
                            outcome['scanOcr']='queued'
                        except Exception as exc:
                            outcome['scanOcr']='Unavailable: '+str(exc)[:200]
                    if outcome.get('awaitingStorage'):
                        self.storage_outcomes[ref]=dict(ok=False,problem=outcome['detail'])
                        self.recovery_needed=True
                elif lane=='classify' and codex_review.agent(classification['model']):
                    with self.codex_batch.document(classification):
                        outcome=verification.classify(ledger,db,classification,key,s['grantUntil'])
                elif lane=='classify':
                    outcome=verification.classify(ledger,db,classification,key,s['grantUntil'])
                else:
                    if lane=='store' and s.get('reviewBeforeMerge'):
                        with L.worker_write(ledger):
                            ledger.execute('BEGIN IMMEDIATE')
                            outcome=merge_queue.stage(ledger,row,job['id'])
                    elif lane=='process':
                        pages=()
                        if s.get('completeArchive') and (row['media'] or '').startswith('application/pdf'):
                            pages='original' if s.get('agentReview') else 'auto'
                        online=('file' in s['lanes'] and not s.get('archiveOnly') and row.get('origin')=='checkpoint')
                        outcome=collect.do_work(ledger,lane,row,pages,check_catalogue=online)
                    else:
                        # An intermediate menu without file links is expected during exploration.
                        navigation=explore or (discover and lane=='register' and
                                                (row['url']==s['seed'] or ref in discovery.get('routes',[])))
                        if discover and lane in ('register','file') and row['kind'] in ('register','file'):
                            row=dict(row,municipal_discovery=True)
                        if discover and lane=='register' and row['status']=='check':
                            row=scope.open_embedded(ledger,s,row)
                            navigation=True
                        if lane=='file' and row['origin']=='publisher_network' and row['status']=='check':
                            L.require(publishers and publishers['files'].get(str(ref))==row['url'],
                                      'Unconfirmed publisher file.')
                            row=dict(row,publisher_member=True)
                        if s.get('outsideWeb'):
                            L.require(lane=='file' and job['plan']['externalFiles'].get(str(ref))==row['url'],
                                      'Outside URL does not match the saved shortlist.')
                            row=dict(row,shortlisted=True)
                        outcome = collect.do_work(ledger,lane,dict(row,exploring=True) if navigation else row)
                if lane=='file' and s.get('completeArchive') and outcome.get('unchanged'):
                    prior=unchanged_item(ledger,row)
                    if prior:
                        outcome['same_bytes']=prior
                uncertain=lane=='classify' and outcome.get('stage')=='uncertain'
                if uncertain:
                    self.failed_step(db,step,outcome['detail'])
                else:
                    # A publisher may return HTTP 200 and still withhold the
                    # requested original. Preserve the diagnosis in Activity.
                    if lane=='file' and (outcome.get('unavailable') or outcome.get('attachment_page')):
                        outcome.setdefault('error',outcome.get('unavailable') or 'HTML attachment response needs inspection.')
                        if outcome.get('attachment_page'):
                            # Preserve the viewer's item for local inspection via Issues.
                            outcome['inspection_item']=outcome.pop('item',None) or outcome.pop('same_bytes',None)
                        self.save_progress(db,"UPDATE steps SET status='error',detail=? WHERE id=?",
                                           (L.encode(outcome),step))
                    else:
                        self.save_progress(db,"UPDATE steps SET status='ok',detail=? WHERE id=?",
                                           (L.encode(outcome),step))
                # A completed review, including an abstention, ends this file's
                # chain. Only an explicit stop or an execution failure pauses work.
                if lane=='classify' and review_remaining(db,job)==0:
                    return 'limit',f'Classification limit reached after #{ref}. Choose how many more documents to classify.',0
                if lane=='classify' and s.get('_pauseAfterReview'):
                    result='Waiting in Review.' if outcome.get('stage')=='staged' else str(outcome['detail'])
                    return 'paused',f'Paused after #{ref} as requested. {result} Continue for the next document.',0
                if uncertain:
                    return 'queued',outcome['detail']+' Checking the next eligible document.',0
                if lane=='classify' and outcome['stage']=='failed':
                    return 'queued',f'#{ref} review failed. Checking the next eligible document.',0
                if lane=='classify' and outcome['stage']=='held':
                    return 'queued',f'#{ref} held for review. Checking the next eligible document.',0
            except fields.CodexUnavailable as exc:
                with self.lock,db:
                    self.codex_hold=str(exc)
                    self.blocked_reviews.add(ref)
                    db.execute("UPDATE steps SET status='interrupted',detail=? WHERE id=?",
                               (L.encode(dict(reason=str(exc))),step))
                return 'queued',str(exc),0
            except fields.AwaitingResponse as exc:
                with db:
                    db.execute("UPDATE steps SET status='background' WHERE id=?",(step,))
                return 'queued',str(exc),time.time()+30
            except fields.SharedFailure as exc:
                self.failed_step(db,step,exc)
                with self.lock,db:
                    self.pause_access(db,batch,job['id'],key,str(exc),invalid=isinstance(exc,fields.CredentialFailure))
                return 'paused',str(exc),0
            except (verification.ReviewPause,fields.Pause) as exc:
                with db:
                    db.execute("UPDATE steps SET status='interrupted',detail=? WHERE id=?",(L.encode(dict(reason=str(exc))),step))
                return 'paused',str(exc),0
            except (Exception,SystemExit) as exc:
                if lane=='classify' and s.get('fieldReview') and fields.locked(exc):
                    raise
                self.failed_step(db,step,exc)
                L.running()
                if lane=='classify' and s.get('fieldReview'):
                    return 'paused',f'Check verified fields for #{ref}. '+str(exc)[:240],0
                if isinstance(exc,SystemExit) or shutil.disk_usage(L.STATE).free<intake.DOWNLOAD_DISK_RESERVE:
                    raise
                if lane=='classify' and codex_review.agent(s['classModel']):
                    return 'paused',f'Codex stopped on #{ref}. No API fallback. '+str(exc)[:220],0
                if lane=='classify' and db.execute('SELECT 1 FROM verification_calls WHERE job=?',(classification['id'],)).fetchone():
                    if isinstance(exc,verification.auto.Failed):
                        return 'paused',f'Reviewer could not resolve #{ref}. {str(exc)[:230]} Kept out of import. Continue to move on.',0
                    if isinstance(exc,verification.model.ServiceUnavailable):
                        return 'paused',f'Review service temporarily unavailable (HTTP 503). Continue to retry document #{ref} first.',0
                    if isinstance(exc,verification.model.InvalidResponse):
                        failed=db.execute('SELECT * FROM verification_jobs WHERE id=?',(classification['id'],)).fetchone()
                        limited=verification.diagnosis.limit_message(db,failed)
                        if limited:
                            return 'paused',limited,0
                    return 'paused','Classification stopped. Check usage and document before resuming. '+str(exc)[:200],0
                if flow=='advanced' and (seed or sum(x['status']=='error' for x in used)>=2):
                    return 'failed',str(exc)[:350],0
            finally:
                if lane in ('register','file'):
                    L.cancelled.get().wait(1.25)
        return 'queued','Checking the next eligible step',0

    def pause_access(self,db,batch,ident,key,reason,*,invalid):
        # A replacement connected while the request was in flight must survive its rejection.
        for peer,status in db.execute("""SELECT run,status FROM batches JOIN runs ON runs.id=batches.run
                 WHERE batch=? AND status IN ('running','queued','waiting','paused','pausing')""",(batch,)):
            if self.keys.get(peer)!=key or (status=='paused' and not invalid):
                continue
            if invalid:
                bind_access(db,[peer],{})
            if invalid or not db.execute('SELECT 1 FROM run_keychain WHERE run=?',(peer,)).fetchone():
                self.keys.pop(peer,None)
            if peer!=ident and peer in self.cancels:
                # One planner step issues a single request. Let an accepted
                # response settle, then pause before any subsequent work.
                if key and db.execute("""SELECT 1 FROM steps WHERE run=? AND lane IN ('codex','investigate')
                                AND status='active'""",(peer,)).fetchone():
                    db.execute("UPDATE runs SET status='pausing',message=? WHERE id=? AND status='running'",
                               (reason,peer))
                else:
                    self.cancels[peer].set()
            if status in ('queued','waiting'):
                self.deferred.pop(peer,None)
                set_state(db,peer,'paused',reason)

    def failed_step(self,db,step,exc):
        with db:
            status = 'interrupted' if L.cancelled.get().is_set() or L.paused() else 'error'
            detail={'error':str(exc)[:500]}
            if intake.temporary_failure(exc):
                detail['temporarySourceError']=True
                if isinstance(exc,intake.HTTPError) and (exc.code==429 or intake.retry_after(exc,time.time())):
                    detail['publisherThrottle']=True
            if getattr(exc,'publisher_failure',None):
                detail['accessFailure']=exc.publisher_failure
            db.execute('UPDATE steps SET status=?,detail=? WHERE id=?',(status,L.encode(detail),step))

    def complete(self,job,reason):
        s = job['spec']
        if job['pass']<s['passes']:
            return 'waiting',reason+' Waiting for next pass.',time.time()+s['minutes']*60
        return 'finished',reason,0
