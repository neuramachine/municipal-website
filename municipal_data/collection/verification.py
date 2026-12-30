"""Classification for collection runs and individually selected originals."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import groupby
import json
import re
import sqlite3
import threading
import time

import api_plan
import api_retry
import agent_inputs
import codex_review
import codex_plan
import attribution
import automatic_review as auto
import reclassify
import merge_queue
import collect
import ledger as L
import process
import reader
import review
import review_model as model
import review_source
import section_diagnosis as diagnosis
import sections
import second_read
import selected_review

SCHEMA=auto.SCHEMA+"""
CREATE TABLE IF NOT EXISTS archive_retries(job INTEGER PRIMARY KEY,plan TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS section_reviews(
 job INTEGER,step TEXT,digest TEXT,answer TEXT,receipt TEXT,PRIMARY KEY(job,step));
CREATE TABLE IF NOT EXISTS verification_jobs(
 id INTEGER PRIMARY KEY,batch INTEGER,item INTEGER,revision INTEGER,city TEXT,
 status TEXT,message TEXT,updated REAL);
CREATE TABLE IF NOT EXISTS verification_calls(
 job INTEGER,step TEXT,at REAL,inputs INTEGER,outputs INTEGER,PRIMARY KEY(job,step));
CREATE TABLE IF NOT EXISTS review_windows(
 job INTEGER PRIMARY KEY,remaining INTEGER NOT NULL,topics INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS review_rates(
 job INTEGER,step TEXT,model TEXT NOT NULL,PRIMARY KEY(job,step));
CREATE TABLE IF NOT EXISTS extended_review_calls(
 job INTEGER,step TEXT,span TEXT,extra_cents INTEGER,PRIMARY KEY(job,step));
"""

class ReviewPause(ValueError):
    """No request was sent. The existing response journal can be resumed."""

class BudgetPause(ReviewPause):
    """A new request would exceed the authorized limit."""

def reserve_call(control,job,step,attempt,name,extended=False):
    # The caller already owns the control DB write transaction. Transfer the
    # current call's hold to its durable usage row in that same transaction.
    import runs
    selected=job['model']
    charge=model.OPTIONS[name]['cents']//4
    ceiling=model.OPTIONS[selected]['cents']//4
    if extended:
        charge+=diagnosis.EXTRA_CENTS
    needed=charge
    if step.startswith('topics ') and not step.endswith(auto.SUFFIX) and not diagnosis.STEPS.fullmatch(step):
        phase=step.split()[-1]
        if job['adaptive']:
            needed=ceiling+charge*{'initial':2,'independent':1,'adjudicate':0}[phase]
        else:
            needed=ceiling*{'initial':4,'independent':3,'adjudicate':2}[phase]
    batch=control.execute('SELECT batch FROM batches WHERE run=?',(job['run'],)).fetchone()[0]
    control.execute('UPDATE review_windows SET remaining=0 WHERE job=?',(job['id'],))
    budget=runs.classification_budget(control,batch)
    if budget and budget['left']<needed*10_000_000:
        raise BudgetPause(f"Insufficient remaining batch budget for #{job['item']} at {step}. "
                          f"Next reservation ${needed/100:.2f}. Saved replies will be reused on continue.")
    funds=runs.credit_left(control)
    if budget and funds is not None and funds<needed*10_000_000:
        raise BudgetPause(runs.CREDIT_PAUSE)
    control.execute('UPDATE review_windows SET remaining=? WHERE job=?',(needed-charge,job['id']))
    control.execute('INSERT INTO review_rates VALUES(?,?,?)',(job['id'],attempt,name))
    if extended:
        control.execute('INSERT INTO extended_review_calls VALUES(?,?,?,?)',
                        (job['id'],attempt,diagnosis.STEPS.fullmatch(step)[1],diagnosis.EXTRA_CENTS))

def status(db):
    jobs=[dict(r) for r in db.execute("""SELECT j.id,j.batch,j.item,j.revision,j.city,j.status,j.message,j.updated,j.model,j.effort,j.run,j.comparison,
        j.units,j.comparison_result,EXISTS(SELECT 1 FROM archive_retries WHERE job=j.id) AS retry,count(c.step) calls,coalesce(sum(inputs),0) inputs,
        coalesce(sum(outputs),0) outputs,count(c.step)-count(inputs) pending FROM verification_jobs j
        LEFT JOIN verification_calls c ON j.id=c.job WHERE batch IN
        (SELECT DISTINCT batch FROM verification_jobs ORDER BY batch DESC LIMIT 5)
        GROUP BY j.id ORDER BY j.batch DESC,j.id""")]
    for job in jobs:
        if job['comparison_result']:
            job['status'],job['message'],_=second_read.displayed(db,job)
        del job['comparison_result'],job['units']
        # Rate each actual request, including failed calls with reported tokens.
        # A fixed-price job can acquire per-request pricing at its first
        # diagnosis. Keep all its earlier calls in the same cost breakdown.
        usage=db.execute("""SELECT coalesce(r.model,?),coalesce(sum(c.inputs),0),coalesce(sum(c.outputs),0)
            FROM verification_calls c LEFT JOIN review_rates r ON c.job=r.job AND c.step=r.step
            WHERE c.job=? AND EXISTS(SELECT 1 FROM review_rates WHERE job=c.job)
            GROUP BY 1""",(job['model'],job['id'])).fetchall()
        if usage:
            job['models']=[name for name,_,_ in usage]
            job['cost']=sum(i*model.OPTIONS[name]['input']+o*model.OPTIONS[name]['output']
                            for name,i,o in usage)/1e6
    return dict(jobs=jobs,model=model.MODEL,effort=model.EFFORT,options=model.OPTIONS,efforts=model.EFFORTS)

def set_status(db,j,state,message):
    with db:
        db.execute('UPDATE verification_jobs SET status=?,message=?,updated=? WHERE id=?',
                   (state,message[:400],time.time(),j))

def unavailable(job):
    # Older desks saved a 503 as "needs review", so recognize those paused
    # runs too. Do not treat authentication or failed source checks as outages.
    return job['status'] in ('needs review','interrupted') and (job['message'] or '').startswith('Review API returned HTTP 503.')

def citation_recovery(control,job):
    """Permit recovery with new evidence only. Never repeat a current adjudication."""
    if job['status']!='held' or not job['message'].startswith('Unresolved source evidence on pages '):
        return ''
    row=control.execute("""SELECT s.step,json_extract(s.answer,'$.choose') choice,
            json_extract(s.receipt,'$.sourceContract') version
        FROM section_reviews s JOIN review_windows w ON s.job=w.job
        WHERE s.job=? AND w.topics=1 ORDER BY s.rowid DESC LIMIT 1""",(job['id'],)).fetchone()
    if not row or row['choice']!='unable_to_judge' or row['version'] not in (4,5):
        return ''
    tail=' cited' if row['version']==5 else ''
    match=re.fullmatch(r'topics (\d+-\d+)'+tail+' adjudicate',row['step'])
    return match[1] if match else ''

def interrupted(control,run,selected=None):
    """Resume the unfinished classification or a specifically pinned held file."""
    if selected is None:
        selected=control.execute("SELECT json_extract(spec,'$._sectionJob') FROM runs WHERE id=?",(run,)).fetchone()
        selected=selected[0] if selected else None
    job=control.execute("""SELECT * FROM verification_jobs WHERE run=? AND (? IS NULL OR id=?)
                           ORDER BY id DESC LIMIT 1""",(run,selected,selected)).fetchone()
    target=diagnosis.candidate(control,job) if selected else None
    cutoff=diagnosis.truncated(control,job)
    problem=auto.legacy_issue(control,job) if job else ''
    citation=citation_recovery(control,job) if job and not target else ''
    if not job or (job['status']!='interrupted' and not unavailable(job) and not problem and not citation and not target and not cutoff):
        return None
    calls=control.execute('SELECT step FROM verification_calls WHERE job=? ORDER BY rowid',(job['id'],)).fetchall()
    saved={r[0] for r in control.execute('SELECT step FROM section_reviews WHERE job=?',(job['id'],))}
    # Retry attempts have separate usage rows. Only the original logical step
    # gets a response, and only when no previous response was received.
    replaced={r[0] for r in control.execute('SELECT step FROM review_interventions WHERE job=?',(job['id'],))}
    pending=control.execute("""SELECT a.step FROM review_interventions a
        JOIN section_reviews s ON s.job=a.job AND s.step=a.step||' / reviewer'
        WHERE a.job=? AND a.status='pending' ORDER BY s.rowid DESC LIMIT 1""",(job['id'],)).fetchone()
    missing={r[0].split(' / retry ')[0] for r in calls}-saved-replaced
    retry=f"{job['id']}/{len(calls)}" if missing else ''
    if (unavailable(job) or cutoff) and not missing:
        return None
    rate=control.execute('SELECT model FROM review_rates WHERE job=? AND step=?',
                         (job['id'],calls[-1][0])).fetchone() if missing else None
    match=diagnosis.STEPS.fullmatch(calls[-1][0].split(' / retry ')[0]) if calls else None
    larger=bool(cutoff and cutoff['limit']==diagnosis.EXTENDED_LIMIT or
                match and diagnosis.extended(control,job['id'],match[1]))
    signed=codex_review.agent(job['model'])
    cents=model.OPTIONS[rate[0] if rate else job['model']]['cents']//4 if missing and not signed else 0
    return dict(id=job['id'],item=job['item'],saved=len(saved),retry=retry,problem=problem,
                savedReviewer=pending[0] if pending else '',citation=citation,diagnosis=target,
                unavailable=unavailable(job),cutoff=cutoff,failedStep=next(iter(missing),''),
                extended=larger,retryCents=cents+(diagnosis.EXTRA_CENTS if larger and missing else 0))

def resume_job(db,control,job,item,spec):
    """Bind progress to the same original and the judgments committed by this job."""
    history=review.record(db,item['id']) if not item['doc'] and not spec.get('reviewFile',{}).get('reclassify') else {}
    selected=spec.get('_sectionJob')==job['id'] and diagnosis.candidate(control,job)
    L.require((selected or diagnosis.truncated(control,job) or job['status']=='interrupted' or unavailable(job) or auto.legacy_issue(control,job)
               or citation_recovery(control,job)) and job['item']==item['id'] and job['city']==item['city']
              and job['model']==spec['classModel'] and job['effort']==spec['classEffort']
              and job['revision']+len(history)==item['revision'],
              'Review or document revision changed. Inspect this file before starting a new review.')
    replies=control.execute('SELECT step,digest,receipt FROM section_reviews WHERE job=? ORDER BY rowid',
                            (job['id'],)).fetchall()
    L.require(all(r['digest']==item['sha'] for r in replies),'Original changed since the saved response.')
    replaced={r['step']:r['lost'] for r in control.execute('SELECT step,lost FROM review_interventions WHERE job=?',(job['id'],))}
    calls=[r[0] for r in control.execute("""SELECT step FROM verification_calls
             WHERE job=? AND instr(step,' / retry ')=0 ORDER BY rowid""",(job['id'],)) if not replaced.get(r[0])]
    # Calls are sequential. At most the final call can lack a reply. Do not
    # dispatch a new step when a receipt is orphaned or the section order changed.
    L.require([r['step'] for r in replies]==calls[:len(replies)] and len(replies)<=len(calls)<=len(replies)+1
              and sum(not diagnosis.STEPS.fullmatch(s) for s in calls)<=4*job['units']+len(replaced)+migration_calls(control,job['id'])
              and sum(bool(diagnosis.STEPS.fullmatch(s)) for s in calls)<=5*job['units'],
              'Incomplete review journal. Check the saved calls before retrying.')
    for step,entry in history.items():
        receipts=[json.loads(r['receipt']) for r in replies if r['step'].split()[0]==step and r['step'] not in replaced]
        committed=entry['body']
        L.require(receipts and committed['sha256']==item['sha'] and entry['agent']==actor(item['id'],step,job)
                  and receipts==[p['receipt'] for p in committed.get('sections',[committed])],
                  'Another review changed this document. Inspect its history before continuing.')
    # The original job owns both its paid calls and its reservation. Do not
    # create a second job or count a restored response as a new API call.
    cutoff=diagnosis.truncated(control,job)
    larger=cutoff['span'] if cutoff and cutoff['limit']==diagnosis.EXTENDED_LIMIT else None
    control.execute("UPDATE verification_jobs SET status='working',message='Checking saved responses',updated=? WHERE id=?",
                    (time.time(),job['id']))
    control.execute('UPDATE review_windows SET remaining=0 WHERE job=?',(job['id'],))
    return dict(job,revision=item['revision'],extendedSpan=larger,pendingSteps=[s for s in calls if s.split()[0] not in history])

def migration_calls(control,ident):
    # Every additional reading also checks the rolling batch limit.
    return 3*control.execute("""SELECT count(*) FROM section_reviews s JOIN review_windows w ON s.job=w.job
        WHERE s.job=? AND w.topics=1 AND s.step LIKE 'topics % adjudicate'
        AND ((json_extract(s.answer,'$.choose')='unable_to_judge' AND json_extract(s.receipt,'$.sourceContract')=4)
            OR (s.step LIKE 'topics % cited adjudicate' AND json_extract(s.receipt,'$.sourceContract')=5))
        """,(ident,)).fetchone()[0]

def restored_response(control,job,item,step,body):
    row=control.execute("""SELECT s.*,c.inputs,c.outputs FROM section_reviews s JOIN verification_calls c
        ON c.job=s.job AND (c.step=s.step OR instr(c.step,s.step||' / retry ')=1)
        WHERE s.job=? AND s.step=? ORDER BY c.rowid DESC LIMIT 1""",(job['id'],step)).fetchone()
    if not row:
        return None
    receipt=json.loads(row['receipt'])
    name=body['model']
    L.require(row['digest']==item['sha'] and receipt.get('request_sha256')==L.sha(L.encode(body).encode())
              and (receipt.get('model')==name or name in model.SNAPSHOTS and receipt.get('model')==name+'-'+model.SNAPSHOTS[name])
              and receipt.get('effort')==body['reasoning']['effort'] and receipt.get('response_id')
              and (receipt.get('input_tokens'),receipt.get('output_tokens'))==(row['inputs'],row['outputs'])
              and (codex_review.agent(name) and receipt.get('provider')=='codex' or row['inputs'] is not None and row['outputs'] is not None)
              and receipt.get('rendered_pages')==sum(c['type']=='input_image' for c in body['input'][0]['content']),
              'Saved response does not match this request. No paid retry. Inspect the source and start a new review if needed.')
    return json.loads(row['answer']),receipt

def actor(i,step,settings):
    role='independent' if step=='proof' else step
    prefix='agent' if codex_review.agent(settings['model']) else 'responses'
    return f"{prefix}-{settings['model']}-{settings['effort']}-{i}-{role}"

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

def selection_units(db,items):
    """Preview manual classification against pinned extractions, without calling a model."""
    L.require(isinstance(items,list) and 1<=len(items)<=25 and all(
        isinstance(x,dict) and type(x.get('id')) is int and type(x.get('revision')) is int for x in items)
        and len({x['id'] for x in items})==len(items),'Choose 1–25 distinct documents.')
    counts=[]
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        for entry in items:
            item=L.get(db,'items',entry['id'])
            L.require(item['revision']==entry['revision'] and not item['doc'] and item['extraction']
                      and item['step'] in review.STEPS and reader.visible(arc,item)
                      and (not item['owner'] or (item['expires'] or 0)<time.time()),
                      f"Document #{item['id']} changed or is unavailable. Refresh Documents.")
            try:
                counts.append(sections.units(item))
            except (OSError,ValueError) as exc:
                raise ValueError(f"Document #{item['id']} needs a new extraction. Deselect it to continue.") from exc
    return counts


def archive_preview(db,control,items,blocker,*,starting=False):
    """Bind approval to exact originals and archive snapshots across filtered pages."""
    L.require(isinstance(items,list) and 1<=len(items)<=500 and all(
        isinstance(x,dict) and type(x.get('id')) is int and type(x.get('revision')) is int for x in items)
        and len({x['id'] for x in items})==len(items),'Choose 1–500 distinct archive records.')
    plans=[]
    skipped=[]
    for entry in items:
        item=L.get(db,'items',entry['id'])
        try:
            L.require(item['revision']==entry['revision'] and item['doc'] and item['step'] in ('done','recover'),
                      'Archive record changed. Refresh Documents.')
            reason=blocker(control,item)
            L.require(not reason,reason)
            plans.append(reclassify.plan(db,item,dict(run=None)))
        except (OSError,ValueError,KeyError) as exc:
            if starting:
                raise ValueError(f"Document #{item['id']} unavailable. Preview again. {exc}") from exc
            skipped.append(dict(id=item['id'],reason=str(exc)))
    if starting:
        return plans
    return dict(items=[dict(id=p['id'],revision=p['revision']) for p in plans],
                reviewUnits=[p['units'] for p in plans],archiveSignature=merge_queue.digest(plans),skipped=skipped)


def repair_comparisons(db,control):
    """Recheck rejected reference lists using only receipt-bound saved calls."""
    failures={}
    for job in control.execute("""SELECT * FROM verification_jobs j WHERE comparison IS NOT NULL
            AND status='uncertain' AND run IS NULL AND hold=1 AND comparison_result LIKE '%Invalid or duplicate evidence reference.%'
            AND NOT EXISTS (SELECT 1 FROM verification_jobs WHERE item=j.item AND id>j.id)""").fetchall():
        try:
            if not json.loads(job['comparison_result']).get('issues'):
                continue
            item=L.get(db,'items',job['item'])
            if item['step']!='merge' or item['revision']!=job['revision']:
                continue
            steps=[f'comparison {n+1}/{job["units"]}' for n in range(job['units'])]
            run_file(db,control,dict(job,pendingSteps=steps,repairComparison=True),None,None)
        except Exception as exc:
            failures[job['item']]=str(exc)[:240]
    return failures

def recover_comparison(db,control,ident):
    """Finish an interrupted opinion locally, with no authorization for new calls."""
    job=control.execute('SELECT * FROM verification_jobs WHERE id=?',(ident,)).fetchone()
    L.require(job and job['comparison'] and job['hold'] and not job['run']
              and job['status'] in ('needs review','interrupted') and not job['comparison_result'],
              'No unfinished opinion to recover.')
    L.require(not control.execute('SELECT 1 FROM verification_jobs WHERE item=? AND id>?',
                                 (job['item'],ident)).fetchone(),'A newer review exists.')
    steps=[f'comparison {n+1}/{job["units"]}' for n in range(job['units'])]
    state,message=run_file(db,control,dict(job,pendingSteps=steps),None,None)
    set_status(control,ident,state,message)
    return state,message

def run_file(db,control,job,key,until):
    ident=job['item']
    window=control.execute('SELECT topics FROM review_windows WHERE job=?',(job['id'],)).fetchone()
    job=dict(job,adaptive=bool(window and window['topics']))
    spec=json.loads(control.execute('SELECT spec FROM runs WHERE id=?',(job['run'],)).fetchone()[0]) if job['run'] else {}
    if not job['run']:
        retry=control.execute('SELECT plan FROM archive_retries WHERE job=?',(job['id'],)).fetchone()
        if retry:
            spec=dict(completeArchive=True,reviewFile=json.loads(retry[0]))
    # Discovery year clues only choose candidates. A verified document date
    # controls both the automatic import and the staged proposal.
    if spec.get('completeArchive') and 'file' in spec.get('lanes',[]):
        job['yearRange']=(spec['start'],spec['end'])
    targeted=spec.get('_sectionJob')==job['id']
    hold=(targeted or spec.get('reviewBeforeMerge',False)) if job['run'] else bool(job['hold'])
    recovering='pendingSteps' in job.keys()
    item=L.get(db,'items',ident)
    pinned=spec.get('reviewFile',{})
    # Keep the original request contract for jobs interrupted before the
    # publisher evidence change. Saved replies must pass the same hash check.
    legacy=recovering and control.execute("""SELECT 1 FROM section_reviews WHERE job=?
        AND json_extract(receipt,'$.sourceContract') IS NULL""",(job['id'],)).fetchone()
    automatic=bool(spec.get('autoReview') or ('automatic' in job.keys() and job['automatic']))
    signed=codex_review.agent(job['model'])
    # A document interrupted between readings must finish under its original rules.
    field_review=signed and (not recovering or bool(control.execute(
        "SELECT 1 FROM section_reviews WHERE job=? AND json_extract(receipt,'$.fieldReview')=1",
        (job['id'],)).fetchone()))
    compact=field_review and (not recovering or bool(control.execute(
        "SELECT 1 FROM section_reviews WHERE job=? AND json_extract(receipt,'$.compactPDF')=1",
        (job['id'],)).fetchone()))
    evidence=None if legacy else attribution.publisher(db,item,resolve_base=field_review)
    legacy_catalogue=bool(signed and recovering and control.execute(
        """SELECT 1 FROM section_reviews WHERE job=?
           AND json_extract(receipt,'$.catalogueRules') IS NULL LIMIT 1""",(job['id'],)).fetchone())
    # Keep older jobs on the instructions their receipts were signed against,
    # including an automatic replacement bound to the same request digest.
    scoped=not recovering or bool(control.execute(
        "SELECT 1 FROM section_reviews WHERE job=? AND json_extract(receipt,'$.scopedReview')=1",
        (job['id'],)).fetchone())
    def send(step,body,pages,source=None):
        nonlocal window
        L.running()
        replay_only=recovering and job['comparison']
        if not replay_only and not codex_review.agent(job['model']):
            api_plan.check_expiry(until)
        old=control.execute("""SELECT coalesce(json_extract(receipt,'$.sourceContract'),1),
                json_extract(receipt,'$.outputLimit'),json_extract(receipt,'$.comparisonScope'),
                json_extract(receipt,'$.comparisonDates')
                FROM section_reviews WHERE job=? AND step=?""",(job['id'],step)).fetchone() if recovering else None
        section_scope=job['comparison'] and job['units']>1 and (not old or old[2])
        if section_scope:
            body=dict(body,instructions=body['instructions']+second_read.SECTION_SCOPE)
        date_scope=job['comparison'] and (not old or old[3])
        if date_scope:
            body=dict(body,instructions=body['instructions']+second_read.DATE_RULES)
        scan='transcriptions' in body['text']['format']['schema']['properties']
        version=old[0] if old else (10 if scan else 9 if automatic else 2)
        special=diagnosis.STEPS.fullmatch(step)
        if version>=8 and special:
            # Reasoning and the final structured answer share this allowance.
            # Do not mutate the inputs of any already completed request.
            larger=(not old and special[2].startswith('recovery ') and
                    (job.get('extendedSpan')==special[1] or diagnosis.extended(control,job['id'],special[1])))
            limit=(old[1] or diagnosis.OUTPUT_LIMIT) if old else diagnosis.EXTENDED_LIMIT if larger else diagnosis.OUTPUT_LIMIT
            body=dict(body,max_output_tokens=limit)
        if version>=3:
            body=model.page_contract(body,pages,version)
        saved=None
        if recovering and job['pendingSteps']:
            L.require(job['pendingSteps'].pop(0)==step,'Review step changed. No paid retry. Inspect the saved review.')
            saved=restored_response(control,job,item,step,body)
        if replay_only:
            L.require(saved,'Missing saved opinion. No new request authorized.')
            return saved
        # An earlier, billed attempt without a usable reply is not a replay.
        ask.replayed=bool(saved)
        if targeted and spec.get('_sectionSpan') and not saved:
            special=diagnosis.STEPS.fullmatch(step)
            if not special or special[1]!=spec['_sectionSpan']:
                raise ReviewPause(f"Section checked for #{ident}. Continue to process the unread sections of this document.")
        message=getattr(ask,'position','')+('Checking saved response · ' if saved else '')+(
            'Automatic reviewer · '+step.removesuffix(auto.SUFFIX) if step.endswith(auto.SUFFIX) else step)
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
                L.require(recovering and (signed or job.get('retry')==f"{job['id']}/{len(calls)}"),
                          'No usable response. Confirm a paid retry before continuing.')
                attempt=f'{step} / retry {len(calls)}'
            elif step.endswith(auto.SUFFIX):
                L.require(automatic and control.execute('SELECT 1 FROM review_interventions WHERE job=? AND step=?',
                          (job['id'],step.removesuffix(auto.SUFFIX))).fetchone(),'No automatic review requested.')
            elif diagnosis.STEPS.fullmatch(step):
                L.require(ask.diagnose and body['model']==model.MODEL and job['run'],'Section diagnosis not authorized.')
                # A historical fixed-price job may have used a cheaper model.
                # Charge the actual model and reserve each new request separately.
                if not window:
                    control.execute('INSERT INTO review_windows VALUES(?,?,?)',(job['id'],0,0))
                    window=True
            else:
                allowance=(1 if job['comparison'] else 4)*job['units']+migration_calls(control,job['id'])
                L.require(sum(' / retry ' not in s and not s.endswith(auto.SUFFIX)
                              and not diagnosis.STEPS.fullmatch(s) for s in calls)<allowance,
                          'Classification reservation exhausted.')
            if signed:
                L.require(body['model']==job['model'],'Codex model changed during review.')
            elif window:
                reserve_call(control,job,step,attempt,body['model'],body['max_output_tokens']==diagnosis.EXTENDED_LIMIT)
            elif automatic and job['run'] and ' / retry ' not in attempt and sum(
                    ' / retry ' not in s for s in calls)>=4*job['units']:
                import runs
                batch=control.execute('SELECT batch FROM batches WHERE run=?',(job['run'],)).fetchone()[0]
                cents=model.OPTIONS[body['model']]['cents']//4
                budget=runs.classification_budget(control,batch)
                funds=runs.credit_left(control)
                if budget and funds is not None and funds<cents*10_000_000:
                    raise BudgetPause(runs.CREDIT_PAUSE)
                if budget and budget['left']<cents*10_000_000:
                    raise BudgetPause(f"Insufficient remaining batch budget for reviewer on #{ident}. Reserve ${cents/100:.2f} more and continue.")
            elif automatic and not job['run']:
                L.require(len(calls)<4*job['units'],'Review limit reached. No additional request sent.')
            control.execute('INSERT INTO verification_calls VALUES(?,?,?,NULL,NULL)',(job['id'],attempt,time.time()))
            if automatic:
                event='Automatic reviewer started' if step.endswith(auto.SUFFIX) else 'Classification request sent'
                if diagnosis.STEPS.fullmatch(step):
                    event='Checking source of disagreement' if step.endswith(' diagnosis') else 'Stronger section review'
                auto.report(control,job,event,step.removesuffix(auto.SUFFIX),
                            body['model']+' · '+body['reasoning']['effort']+' · Waiting for reply')
        if not job['comparison']:
            agent_inputs.capture(control,(job['id'],attempt),body)
        def usage(inputs,outputs):
            with control:
                control.execute('UPDATE verification_calls SET inputs=?,outputs=? WHERE job=? AND step=?',
                                (inputs,outputs,job['id'],attempt))
        if signed:
            if source is None and getattr(ask,'scan_total',0) and pages:
                source=codex_review.Source(item,ask.scan_total,{},zoom=True,allowed=pages,
                                           attached=pages if compact else ())
            elif source is None and getattr(ask,'pdf_pages',None):
                total,numbers=ask.pdf_pages
                source=codex_review.Source(item,total,{},zoom=True,allowed=numbers,
                                           attached=numbers if compact else ())
            response,receipt=codex_review.call(body,usage,source)
        else:
            with api_retry.guard(lambda: api_plan.check_expiry(until)):
                response,receipt=model.call(body,key,usage)
        receipt=dict(receipt,sourceContract=version,attribution=evidence)
        if section_scope:
            receipt['comparisonScope']=1
        if date_scope:
            receipt['comparisonDates']=1
        if scoped:
            receipt['scopedReview']=True
        if signed and not legacy_catalogue:
            receipt['catalogueRules']=2
        if field_review:
            receipt['fieldReview']=1
        if compact:
            receipt['compactPDF']=1
        if special:
            receipt['outputLimit']=body['max_output_tokens']
        if step.endswith(auto.SUFFIX):
            receipt['automaticReviewer']=True
        with control:
            control.execute('INSERT INTO section_reviews VALUES(?,?,?,?,?)',
                            (job['id'],step,item['sha'],L.encode(response),L.encode(receipt)))
            if automatic:
                auto.report(control,job,'Reviewer reply saved' if step.endswith(auto.SUFFIX) else 'Classification reply saved',
                            step.removesuffix(auto.SUFFIX),'Validation pending')
        L.running()
        return response,receipt

    def ask(step,body,*,pages=None,validate=None,visual=None,source=None):
        if getattr(ask,'pdf_pages',None) or (getattr(ask,'scan_total',0) and body['text']['format']['name']=='archive_proof'):
            body=dict(body,instructions=body['instructions']+'\n'+codex_review.ZOOM)
        if signed and not source and getattr(ask,'topics_requested',True) and ('topics' in body['text']['format']['schema']['properties']
                                    or (field_review and step.split()[0]=='adjudicate')):
            body=codex_review.topic_rules(body,legacy_catalogue)
        if scoped and {'initial','independent','adjudicate'}.intersection(step.split()):
            body=dict(body,instructions=body['instructions']+model.CATALOGUE_SCOPE)
        body=attribution.attach(body,step,evidence,pinned.get('focus'))
        if source:
            L.require(signed,'Unexpected document tool.')
            # Every reading (including a replacement) starts with no opened pages.
            return auto.check(control,job,lambda name,request,p:send(name,request,p,source()),
                              step,body,[],validate,None,document=True)
        special=diagnosis.STEPS.fullmatch(step)
        if special:
            # Never recursively review the diagnostic or its one correction.
            answer,receipt=send(step,body,pages)
            answer=model.checked_pages(answer,receipt,pages,len(pages))
            result=validate(answer,receipt)
            if special[2]=='diagnosis' and not ask.replayed:
                with control:
                    auto.report(control,job,'Section diagnosis',step,result['cause']+
                                (' · Checking this section again' if result['retry'] else ' · Kept out of import'))
            return result
        if not automatic:
            # Older manual scan requests used version 2 without page_contract.
            scan='transcriptions' in body['text']['format']['schema']['properties']
            result=send(step,body,pages if scan else [])
            return validate(*result) if validate else result
        if pages is None:
            images=sum(c['type']=='input_image' for c in body['input'][0]['content'])
            pages=list(range(1,images+1))
        result=auto.check(control,job,send,step,body,pages,validate,visual,
                          scan_fields=bool(getattr(ask,'scan_total',0)))
        if step.startswith('topics ') and step.endswith(' adjudicate') and step not in ask.prior:
            choice=result[0]['choose']
            with control:
                auto.report(control,job,'Adjudication returned',step,choice)
        return result
    ask.automatic=automatic
    ask.field_review=field_review
    ask.compact=compact
    ask.publication=evidence if field_review else None
    ask.legacy_catalogue=legacy_catalogue
    ask.diagnose=automatic and (targeted or spec.get('diagnoseSections',False))
    ask.remaining=job['pendingSteps'] if recovering else []
    ask.prior=set(job['pendingSteps']) if recovering else set()
    if recovering:
        # Keep the inputs of any paid passage-based call exactly reproducible.
        ask.v5={r[0] for r in control.execute("""SELECT step FROM section_reviews
            WHERE job=? AND json_extract(receipt,'$.sourceContract')=5""",(job['id'],))}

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
        if item['doc'] and (job['run'] or spec.get('reviewFile',{}).get('reclassify')):
            try:
                return sections.enrich(db,arc,item,job,ask,spec.get('completeArchive',False),hold,
                                       spec.get('reviewFile',{}).get('reclassify',False))
            except (sections.archive.Unresolved,auto.UnusableEvidence) as exc:
                with L.worker_write(db):
                    L.problem(db,item['city'],'item',ident,'Classification',str(exc))
                return 'held',str(exc)
        item=check_item(db,arc,ident,job['revision'],job)
    process.capture(db,item)
    doc=process.candidate(item)
    parts=sections.split(doc) if job['units']>1 else []
    L.require(len(parts)<=job['units'],'Source size changed. Preview again.')
    original=None if parts else review_source.prepare(item,doc)
    ask.settings=job
    if ask.field_review and not parts and doc['extension']=='.pdf':
        total=len(original['images'])
        ask.pdf_pages=total,range(1,total+1)
    revision=item['revision']
    for _ in range(4):
        L.running()
        if not codex_review.agent(job['model']):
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
                if ask.automatic:
                    answer=ask(step,body,validate=lambda response,receipt:
                               model.validated(packet,response,doc,receipt,item))
                else:
                    response,receipt=ask(step,body)
                    answer=model.submission(packet,response,doc,receipt)
            outside=False
            if step=='proof' and job.get('yearRange'):
                history=review.record(db,ident)
                label=history[review.winner(history)]['body']
                year=int(label['dates'][label['year_field']][:4])
                first,last=job['yearRange']
                outside=not first<=year<=last
            checkpoint=dict(run=job['run'],job=job['id']) if hold and not outside else None
            result=collect.submit_review(db,agent,answer,auto_store=not outside,checkpoint=checkpoint)
            if outside and result['stage']=='verified':
                return 'outside',f'Confirmed year {year} outside selected range. Kept locally.'
        except auto.UnusableEvidence as exc:
            # No synthetic judgment. Freeze the failed attempt separately from
            # a valid abstention and from protected or quarantined downloads.
            with L.worker_write(db):
                db.execute('BEGIN IMMEDIATE')
                current=L.get(db,'items',ident)
                L.require(current['owner']==agent and current['expires']>=time.time()
                          and current['revision']==revision and current['sha']==item['sha'],
                          'Original or review claim changed. Check the saved review.')
                L.change(db,ident,'held','review_failed',str(exc))
                L.problem(db,item['city'],'item',ident,'Classification',str(exc))
            return 'held',str(exc)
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
        transient=isinstance(exc,(model.ServiceUnavailable,ReviewPause)) or (codex_review.agent(job['model']) and not isinstance(exc,auto.Failed))
        set_status(control,job['id'],'interrupted' if stopped or transient else 'needs review',str(exc))
        if not stopped and not isinstance(exc,ReviewPause):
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
        self.review_lock=threading.Lock()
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

    def start(self,db,control,body,pending,blocker=None):
        L.running()
        L.require(not self.busy(),'Wait for the current verification batch to finish.')
        items=body.get('items')
        retry='archiveSignature' in body
        compare=body.get('compare',False)
        limit=500 if retry else 25
        L.require(isinstance(items,list) and items and (compare is True or len(items)<=limit) and all(
            isinstance(x,dict) and type(x.get('id')) is int and type(x.get('revision')) is int for x in items)
            and len({x['id'] for x in items})==len(items),
                  'Select distinct pending documents.' if compare else f'Choose 1–{limit} distinct unclaimed documents.')
        L.require(type(compare) is bool,'Invalid comparison mode.')
        hold=body.get('reviewBeforeMerge',False)
        full=body.get('regularReview',False)
        low=full and body.get('model')=='codex:gpt-6.3-astra' and body.get('effort')=='low'
        L.require(type(full) is bool and (not full or compare and codex_review.agent(body.get('model'))
                  and (low or body.get('effort')=='high')), 'Select signed-in Astra Low or a high reasoning reviewer')
        archive=body.get('archiveConfirmed',False)
        L.require(not compare or hold is True,'Comparisons require an independent review.')
        L.require(type(hold) is bool and body.get('shareOriginals') is True and body.get('allowStore') is (archive or not hold) and
                  isinstance(body.get('model'),str) and (body['model'] in model.OPTIONS or codex_review.agent(body['model'])) and body.get('effort') in model.EFFORTS,
                  'Confirm the model, sharing public originals and importing verified records.')
        L.require(type(archive) is bool and (not archive or compare and (low or body['effort']=='high')),
                  'Automatic approval requires a high reasoning review.')
        until=body.get('grantUntil')
        units=second_read.cost(db,items) if compare else [1]*len(items)
        if retry:
            L.require(hold and not compare and blocker,'Archive replacements require approval.')
            plans=archive_preview(db,control,items,blocker,starting=True)
            units=[p['units'] for p in plans]
            L.require(body['archiveSignature']==merge_queue.digest(plans) and body.get('reviewUnits')==units,
                      'Archive selection changed. Preview again.')
        elif not compare and 'reviewUnits' in body:
            # Legacy clients approved one unit each. Never expand a request silently.
            units=selection_units(db,items)
            L.require(body['reviewUnits']==units,'Section count changed. Preview again.')
        if codex_review.agent(body['model']):
            body=dict(body,model=codex_review.resolve(body['model'],body['effort'],body.get('allowCodex')))
            amount,key=0,None
        else:
            api_plan.check_expiry(until)
            amount=sum(units)*model.OPTIONS[body['model']]['cents']//(4 if compare else 1)
            L.require(body.get('limitCents')==amount,'Review reservation changed. Confirm again.')
            L.require(type(body.get('availableCents')) is int and body['availableCents']>=pending+amount,
                      'Include enough for pending API work and the selected verification batch.')
            key=api_plan.authorize(body,pending+amount)
        regular_ids={e['id'] for e in items if selected_review.eligible(merge_queue.load(db,e['id'])[2])} if full else set()
        L.require(not low or len(regular_ids)==len(items),'Astra Low requires full processing for every selected original')
        L.require(not full or regular_ids,'No selected collection documents support full processing')
        batch=None
        with closing(L.connect(L.ARCHIVE,'ro')) as arc, control:
            if key:
                import runs
                if not control.in_transaction:
                    control.execute('BEGIN IMMEDIATE')
                funds=runs.credit_left(control)
                L.require(funds is None or funds>=amount*10_000_000,runs.CREDIT_PAUSE)
            if regular_ids:
                control.execute('CREATE TABLE IF NOT EXISTS selected_review_jobs(job INTEGER PRIMARY KEY,authorized REAL,archive INTEGER)')
            for index,(entry,count) in enumerate(zip(items,units,strict=True)):
                item=L.get(db,'items',entry['id']) if compare or retry else check_item(db,arc,entry['id'],entry['revision'],body)
                j=control.execute("""INSERT INTO verification_jobs(batch,item,revision,city,status,message,updated,model,effort)
                      VALUES(?,?,?,?,'queued','Waiting for source review',?,?,?)""",
                      (batch,item['id'],item['revision'],item['city'],time.time(),body['model'],body['effort'])).lastrowid
                control.execute('UPDATE verification_jobs SET hold=?,comparison=?,units=? WHERE id=?',
                                (int(hold),entry['signature'] if compare else None,count,j))
                if entry['id'] in regular_ids:
                    control.execute('INSERT INTO selected_review_jobs VALUES(?,?,?)',(j,time.time(),int(archive)))
                if retry:
                    control.execute('INSERT INTO archive_retries VALUES(?,?)',(j,L.encode(plans[index])))
                if batch is None:
                    batch=j
                    control.execute('UPDATE verification_jobs SET batch=? WHERE id=?',(batch,j))
        self.reserve=amount
        self.cancel.clear()
        self.thread=threading.Thread(target=self.work,args=(batch,key,until,body.get('autoReview') is True and not compare,archive),
                                     daemon=True,name='document-verification')
        self.thread.start()
        return dict(batch=batch,reserve=amount)

    def work_job(self,db,control,job,key,until,automatic,archive,grant=None):
        if self.cancel.is_set() or L.paused():
            return False
        set_status(control,job['id'],'working','Preparing original')
        try:
            with L.desk_slot():
                if archive:
                    job=dict(job,archiveConfirmed=True)
                if automatic:
                    job=dict(job,automatic=True)
                if grant:
                    stage,msg=selected_review.run(db,control,dict(job,archiveConfirmed=bool(grant['archive']),
                                                                authorized=grant['authorized']))
                else:
                    stage,msg=run_file(db,control,job,key,until)
            if archive and not grant and stage=='agreement':
                import pending_review
                try:
                    with self.review_lock:
                        L.running()
                        stored=pending_review.archive_comparison(db,control,job)
                    msg='Automatically archived' if stored else 'Agreed. Archive evidence incomplete.'
                except Exception as exc:
                    msg='Agreed. Check archive status. '+str(exc)[:170]
            set_status(control,job['id'],stage,msg)
            return True
        except Exception as exc:
            cancelled=self.cancel.is_set() or L.paused()
            set_status(control,job['id'],'interrupted' if cancelled else 'needs review',str(exc) or 'Review failed')
            if cancelled or isinstance(exc,codex_plan.AccessUnavailable):
                return False
            # A timeout can leave usage unknown. Never resubmit that turn.
            if job['comparison'] and (isinstance(exc,(TimeoutError,model.InvalidResponse,
                                                      json.JSONDecodeError,codex_plan.IncompleteTurn))
                    or isinstance(exc,model.ServiceUnavailable) and isinstance(exc.__cause__,TimeoutError)):
                return True
            if job['comparison'] and not isinstance(exc,(OSError,sqlite3.Error,MemoryError,ReviewPause)):
                pending=control.execute("""SELECT 1 FROM verification_calls c LEFT JOIN section_reviews s
                    ON s.job=c.job AND s.step=c.step WHERE c.job=? AND
                    (s.job IS NULL OR c.inputs IS NULL OR c.outputs IS NULL) LIMIT 1""",(job['id'],)).fetchone()
                if not pending:
                    return True
            return not control.execute('SELECT 1 FROM verification_calls WHERE job=?',(job['id'],)).fetchone()

    def selected_worker(self,job,grant):
        # Each thread has independent SQLite connections and reader sessions.
        # A batch cancellation prevents another turn, but a submitted turn is
        # allowed to return and save its receipt.
        token=L.cancelled.set(self.cancel)
        try:
            with closing(self.database()) as control,closing(L.ledger()) as db:
                if not self.work_job(db,control,job,None,None,False,False,grant):
                    self.cancel.set()
        except Exception:
            self.cancel.set()
            raise
        finally:
            L.cancelled.reset(token)

    def work(self,batch,key,until,automatic=False,archive=False):
        token=L.cancelled.set(self.cancel)
        try:
            with closing(self.database()) as control,closing(L.ledger()) as db:
                jobs=control.execute('SELECT * FROM verification_jobs WHERE batch=? ORDER BY id',(batch,)).fetchall()
                full={r['job']:dict(r) for r in control.execute('SELECT * FROM selected_review_jobs WHERE job IN (SELECT id FROM verification_jobs WHERE batch=?)',(batch,))} if control.execute("SELECT 1 FROM sqlite_master WHERE name='selected_review_jobs'").fetchone() else {}
                try:
                    for regular,group in groupby(jobs,key=lambda job:job['id'] in full):
                        if self.cancel.is_set() or L.paused():
                            break
                        if regular:
                            with ThreadPoolExecutor(max_workers=5,thread_name_prefix='selected-review') as pool:
                                futures=[pool.submit(self.selected_worker,job,full[job['id']]) for job in group]
                                for future in futures:
                                    future.result()
                        else:
                            for job in group:
                                if not self.work_job(db,control,job,key,until,automatic,archive):
                                    self.cancel.set()
                                    break
                finally:
                    with control:
                        control.execute("""UPDATE verification_jobs SET status='interrupted',
                            message='Batch stopped before this document. No call made.' WHERE batch=? AND status='queued'""",(batch,))
        finally:
            self.reserve=0
            L.cancelled.reset(token)
