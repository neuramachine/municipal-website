"""One ordinary Desk classification step. The run controller owns scheduling and credit."""
from contextlib import closing, nullcontext
import json
import os
import sqlite3

import api_plan
import classification_keys
import codex_plan
import ledger as L
import office_pages
import scope
from . import reader_flow, agent_codex, agent_ocr, approval as A, precision as X, store as S, transport, workflow as W

SCHEMA="""
CREATE TABLE IF NOT EXISTS field_work(
 item INTEGER PRIMARY KEY,run INTEGER NOT NULL,revision INTEGER NOT NULL,sha TEXT NOT NULL,
 status TEXT NOT NULL,message TEXT,spent INTEGER DEFAULT 0,held INTEGER DEFAULT 0,
 inputs INTEGER DEFAULT 0,outputs INTEGER DEFAULT 0,calls INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS field_run ON field_work(run,status);
"""


class Pause(Exception):
    """Leave the exact item in place until an explicit resume."""


class CodexUnavailable(Pause):
    """Hold new signed reviews without cancelling collection workers."""


class SharedFailure(Pause):
    """Further calls in this batch must wait for an operator."""


class CredentialFailure(SharedFailure):
    """This credential was rejected. Do not restore it on restart."""


class NoFunds(Pause):
    """Funding refused before a new request was sent."""


class AwaitingResponse(Pause):
    """The submitted background request has a durable handle."""


def provider_mode(spec):
    if spec['classModel']==scope.AGENT_CODEX_MODEL:
        return 'codex'
    return '8h' if spec.get('backgroundReview') else 'standard'


def signed_pilot(job, api, signed, fallback, mode):
    """Match the dispatcher's existing refusal list without probing or changing credentials."""
    if signed:
        return True
    if not fallback or mode != 'standard':
        return False
    if api is None:
        return bool(job.get('fundingUnavailable') and job.get('fundingReason'))
    return classification_keys.available(classification_keys.keys(api._key)) is None


class OutsideScope(ValueError):
    pass


class DocumentHold(ValueError):
    """A completed source or evidence check blocks preservation."""


CREDIT_EXHAUSTED = str(transport.RemoteError(429, 'credit_balance_exhausted'))
CREDIT_MESSAGE = (CREDIT_EXHAUSTED + '. Check the paying project and organization in OpenAI Billing. '
                  'The Desk balance is an estimate. Completed replies are saved.')


class Provider(transport.API):
    def __init__(self,key,until):
        api_plan.check_key(key)
        super().__init__(key)
        self.until=until
        self.remaining=None

    def rotate(self):
        if not self.remaining:
            return False
        classification_keys.exhausted(self._key)
        self.remaining.remove(self._key)
        self._key=classification_keys.available(self.remaining)
        return bool(self._key)

    def check(self):
        L.running()
        try:
            api_plan.check_expiry(self.until)
        except ValueError as exc:
            raise NoFunds(str(exc)) from exc

    def count(self,body):
        while True:
            self.check()
            try:
                return super().count(body)
            except transport.RemoteError as exc:
                if exc.status in (401,403) and self.remaining is not None:
                    if self.rotate():
                        continue
                    raise NoFunds(f'API access rejected at token count. {exc}') from exc
                if not api_plan.exhausted(exc.status,exc.code):
                    raise
                if not self.rotate():
                    raise NoFunds(f'API funding declined at token count. {exc}. Check OpenAI Billing.') from exc


RETRY='Focused recovery requested'


def recovery_available(worker,i):
    """UI hint only. Queue and dispatch still authenticate every receipt and original."""
    row=worker.execute("SELECT result FROM docs WHERE id=? AND state='held'",(i,)).fetchone()
    if not row or not row[0] or S.setting(worker,'loop_recovery'):
        return False
    packet=S.packet(worker,i)
    original=json.loads(row[0])
    role=A.agent.continuation_role(packet,original)
    if not role:
        return False
    history={r['section']:{r['stage']:json.loads(r['answer'])} for r in worker.execute(
             "SELECT * FROM requests WHERE doc=? AND state='done'",(i,))}
    step,_=A.agent.replay(packet,history,retry=True)
    return bool(step and step[1]==role and step[0] not in history)


def recovery_step(ledger,item,worker):
    """Continue a supported terminal reading from complete authenticated history."""
    i=item['id']
    A.authorize_desk(ledger,worker,i)
    p,original,sources=A.proposal(ledger,item,worker,index=False,reassess=True,inspect_hold=True)
    role=A.agent.continuation_role(p,original)
    L.require(role and original['state']=='held' and not S.setting(worker,'loop_recovery')
              and not any(r.get('rows',{}).get('use',{}).get('value')=='restricted'
                          for r in original['readings'].values()),'No safe continuation available')
    history={row['section']:{row['stage']:json.loads(row['answer'])} for row in worker.execute(
             "SELECT * FROM requests WHERE state='done'")}
    step,_=A.agent.replay(p,history,retry=True)
    L.require(step and step[1]==role and step[0] not in history and len(history)==len(sources),'No distinct continuation')
    return p,original,step


def request_recovery(control,ledger,body):
    i=body.get('item')
    L.require(type(i) is int and body.get('confirm') is True and type(body.get('revision')) is int,
              'Select and confirm a held document')
    item=L.get(ledger,'items',i)
    row=control.execute("""SELECT f.*,r.spec FROM field_work f JOIN runs r ON f.run=r.id
         WHERE f.item=? AND f.status='held' AND f.held=0 AND r.status='paused'""",(i,)).fetchone()
    L.require(row and row['revision']+1==body['revision']==item['revision'] and item['sha']==row['sha']
              and row['run']==body.get('run'),'Pause the source run and refresh the document')
    spec=json.loads(row['spec'])
    L.require(spec.get('agentReview') and spec.get('reviewBeforeMerge') and not spec.get('reviewFile')
              and spec['city']==item['city'],'Incompatible source run')
    with closing(A.open_managed(i)) as worker:
        L.require(W.mode(worker)==provider_mode(spec)
                  and row['calls']==worker.execute('SELECT count(*) FROM requests').fetchone()[0],
                  'Provider or usage changed')
        recovery_step(ledger,item,worker)
    with control:
        change=control.execute("""UPDATE field_work SET status='active',message=? WHERE item=? AND status='held'
                 AND run=? AND revision=? AND held=0 AND EXISTS (SELECT 1 FROM runs WHERE id=? AND status='paused')""",
                 (RETRY,i,row['run'],row['revision'],row['run']))
        L.require(change.rowcount==1,'Review changed')
    return dict(ok=True,run=row['run'])


def claim(db,run,item,*,complete=False,spec=None):
    i=item['id']
    prior=db.execute('SELECT * FROM field_work WHERE item=?',(i,)).fetchone()
    if prior:
        L.require(prior['run']==run and prior['status']=='active' and
                  prior['revision']+int(prior['message']==RETRY)==item['revision'] and prior['sha']==item['sha'],
                  'This original has an existing or changed review. Check its source run.')
        return
    L.require(scope.selected_original(spec or {},item),'Original outside this run’s archive selection')
    if (spec or {}).get('_archiveScope')=='new':
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            L.require(not scope.archived_hash(arc,item),'Identical original already in the archive')
    if item['doc']:
        L.require(complete and not item['owner'],'Archive completion was not selected')
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            L.require(A.sections.missing(arc,item,True),'Archive record changed or already complete')
            A._original(arc,item,item['doc'])
    L.require((item['doc'] or item['step']=='initial') and not item['owner']
              and not db.execute("""SELECT 1 FROM verification_jobs WHERE item=? AND
                   (status in ('working','queued') OR (revision=? AND EXISTS
                   (SELECT 1 FROM verification_calls c WHERE c.job=verification_jobs.id)))""",
                   (i,item['revision'])).fetchone(),'Original already claimed or previously reviewed')
    db.execute("INSERT INTO field_work(item,run,revision,sha,status) VALUES(?,?,?,?,'active')",
               (i,run,item['revision'],item['sha']))


def reserve(db,batch,i,ceiling,budget):
    # The controller serializes this transaction with planning and limit changes.
    with db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute("""SELECT spent,held FROM field_work f JOIN batches b ON b.run=f.run
                          WHERE f.item=? AND b.batch=? AND f.status='active'""",(i,batch)).fetchone()
        L.require(row,'Review is outside this batch')
        balance=budget(db,batch)
        available=balance['limit']*10_000_000-balance['spent']-balance['held']+row['spent']+row['held']
        credit=balance.get('creditLeft')
        capped=not balance.get('unlimitedClassification')
        if capped and credit is not None and ceiling-row['spent']-row['held']>credit:
            raise NoFunds(f'Insufficient estimated API credit or expired cutoff for #{i}. Next step needs ${(ceiling-row["spent"])/1e9:.4f}. Check OpenAI Billing, update the Desk balance and resume.')
        if capped and ceiling>available:
            raise NoFunds(f'Insufficient remaining batch budget for #{i}. Next step needs ${(ceiling-row["spent"])/1e9:.4f}. Edit the limit and resume.')
        L.require(ceiling>=row['spent'],'Reservation changed')
        db.execute('UPDATE field_work SET held=? WHERE item=?',(ceiling-row['spent'],i))


def account(control,worker,i,terminal=False):
    if W.mode(worker)=='codex':
        stats=agent_codex.totals(worker)
        total=0
    elif S.setting(worker,'codex_from') is not None:
        # The API prefix is settled and immutable. Keep its token columns
        # API-only. The Desk reads signed usage separately from the receipts.
        stats=W.pricing.totals(worker.execute(
            "SELECT * FROM requests WHERE substr(job,1,6)!='codex_'"),W.mode(worker),worker=worker)
        L.require(stats['requests']==S.setting(worker,'codex_from')-1 and not stats['unknown']
                  and stats['cost']==W.spent(worker),'Incomplete API history before provider switch')
        signed=agent_codex.totals(worker)
        stats['requests']+=signed['requests']
        stats['unknown']+=signed['unknown']
        total=stats['cost']
    else:
        stats=W.pricing.totals(worker.execute('SELECT * FROM requests'),W.mode(worker),worker=worker)
        total=W.spent(worker) if terminal else W.planned_spend(worker)
    prior=control.execute('SELECT spent,held,calls FROM field_work WHERE item=?',(i,)).fetchone()
    L.require(prior and stats['requests']>=prior['calls'] and stats['cost']>=prior['spent'],
              'Incomplete usage history. Preserve the existing reservation.')
    if stats['unknown']:
        total=max(total,prior['spent']+prior['held'])
    control.execute("""UPDATE field_work SET spent=?,held=?,inputs=?,outputs=?,calls=?
                           WHERE item=?""",(stats['cost'],max(0,total-stats['cost']),stats['input'],
                           stats['output'],stats['requests'],i))
    return stats


def locked(exc):
    return (isinstance(exc,sqlite3.OperationalError) and
            (getattr(exc,'sqlite_errorcode',0) & 255) in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED))


def record_usage(control,worker,i,outcome=None):
    """Retry only the rolled-back ledger write. No model or archive work here."""
    for attempt in range(2):
        try:
            with control:
                if outcome is None:
                    return account(control,worker,i)
                detail=outcome['detail']
                try:
                    account(control,worker,i,terminal=outcome['stage']!='uncertain')
                except (ValueError,TypeError,KeyError,AttributeError):
                    if outcome['stage']!='failed':
                        raise
                    # Never release a reservation on unreadable usage.
                    detail+=' Check the saved billing record.'
                control.execute('UPDATE field_work SET status=?,message=? WHERE item=?',
                                (outcome['stage'],detail,i))
            outcome['detail']=detail
            return
        except sqlite3.OperationalError as exc:
            if attempt or not locked(exc):
                raise


def verify_replies(worker,packet,*,render):
    for saved in worker.execute("SELECT * FROM requests WHERE state='done'"):
        answer,_=A.worker_result.receipt(worker,packet,saved,verified_bound=packet['bound'] if render else None)
        L.require(answer==json.loads(saved['answer']),'Changed saved reply')


def recover_followup(worker,packet):
    """On authorized continuation, reuse a complete overrun after verifying prior readings."""
    i=packet['bound']['id']
    rows=worker.execute("SELECT * FROM requests WHERE doc=? AND state!='done'",(i,)).fetchall()
    if len(rows)!=1:
        return
    row=rows[0]
    if (row['state']!='error' or row['error']!=agent_codex.OUTPUT_ERROR
            or W.request_mode(worker,row['section'])!='codex'):
        return
    answer,source=A.worker_result.receipt(worker,packet,row,verified_bound=packet['bound'])
    L.require(answer==json.loads(row['answer']) and 'invalid' not in answer
              and source['usage']['output']>row['output_limit'],'Invalid saved follow-up')
    with worker:
        changed=worker.execute("""UPDATE docs SET state='waiting',detail=NULL WHERE id=?
            AND result IS NULL AND (state='waiting' OR (state='held' AND detail=?))""",(i,row['error']))
        L.require(changed.rowcount==1,'Changed follow-up hold')
        worker.execute("UPDATE requests SET state='done',error=NULL WHERE id=?",(row['id'],))
        S.event(worker,'recovered_codex_followup',dict(request=row['id'],error=row['error'],usage=source['usage']))


def confirmed_outside(packet,result,years):
    """A completed negative is a skip only with independently verified, out-of-range dates."""
    if (not packet.get('require_year') or not years or set(packet.get('scope_years',()))!=set(years)
            or packet.get('information_dates')!=6 or packet.get('date_warnings')
            or result.get('validation')!='independently_reviewed' or result.get('state')!='held'):
        return False
    source=S.agent_source.Source(packet)
    # Unknown authorship cannot change an independently established exclusion.
    if result.get('issues') not in (['Retention not established'],['Outside collection period']):
        attribution={'Independent original readings did not verify the municipal relationship',
                     A.agent.review.GOVERNMENT_ATTRIBUTION,
                     'Government original requires a verified municipal relationship',
                     'Unverified relationship','Unverified issuer'}
        if (not S.agent_source.external_pdf(packet) or not result.get('issues')
                or not set(result['issues'])<=attribution
                or not A.agent.outside_after_readings(source,result['readings'],complete_text=True)):
            return False
    decision=result['claims'].get('decision',{})
    if result['issues']==['Retention not established'] and (
            decision.get('value')!='exclude' or len(set(decision.get('verified_by',())))<2):
        return False
    for stage in A.C.READS:
        reading=result['readings'][stage]
        if (any(reading.get(k) for k in ('possible_overlap','conditional_period','unresolved_measurements',
                'restriction','attachment','invalid_output','rejected','date_candidates','date_recheck',
                'stopped','missing','coverage')) or source.required(reading['seen'],role=stage)
                or source.text_first and source.pdf and source.incomplete_original(reading['seen'])):
            return False
        rows=reading['rows']
        if (rows['use']['value'] not in ('clear','description_only') or rows['decision'].get('context_only')
                or rows['date']['status'] not in ('supported','absent')
                or any(o.get('error') or str(o.get('normalized',''))[:4] in {str(y) for y in years}
                       for o in rows['date']['observations'])):
            return False
        if any(set(years).intersection(A.information_dates.years([g])) for g in reading.get('information_dates',())):
            return False
    confirmed=A.information_dates.confirmed(source,result['readings'])
    if confirmed!=result.get('information_dates') or not confirmed or not A.information_dates.years(confirmed):
        return False
    return set(years).isdisjoint(A.information_dates.years(confirmed))


def review_failure(packet,result):
    """An exhausted validation error is not an independent judgment about the source."""
    if result.get('validation')!='validation_incomplete':
        return
    if any('invalid_output' in x for x in result['inspections']):
        return 'Incomplete provider reply.'
    if (not packet.get('critical_review') or result.get('restriction_review')
            or A.agent.continuation_role(packet,result)):
        return
    stage=result['inspections'][-1]['stage']
    reading=result['readings'][stage]
    if not reading.get('stopped'):
        return
    if result['readings']['independent'].get('validation')=='validation_not_run':
        return 'First reading failed validation. Independent review did not start.'
    rejected={x['key'] for x in reading.get('rejected',[])}
    missing=rejected.intersection(reading.get('missing',[]))
    if missing:
        return 'Review failed validation after correction ('+stage+', '+', '.join(sorted(missing))+').'


def hold(ledger,item,reason,*,failed=False):
    reason=str(reason)[:500] or 'Insufficient independent evidence'
    stage='failed' if failed else 'held'
    with L.worker_write(ledger):
        ledger.execute('BEGIN IMMEDIATE')
        current=L.get(ledger,'items',item['id'])
        if current==item:
            if not item['doc']:
                L.change(ledger,item['id'],stage,'review_failed',reason)
            L.problem(ledger,item['city'],'item',item['id'],'Review execution' if failed else 'Field review',reason)
    return dict(id=item['id'],stage=stage,detail=reason,classified=False)


def settle_decline(worker,control,i):
    """A definitive pre-acceptance refusal has no model receipt. Retain the failed attempt."""
    if not S.setting(worker,'paused'):
        return
    row=worker.execute("""SELECT r.*,j.detail FROM requests r JOIN jobs j ON r.job=j.id
        WHERE r.doc=? AND r.state='error' AND r.cost=0 AND r.response IS NULL AND r.answer IS NULL
        AND j.state='received' AND j.remote IS NULL""",(i,)).fetchone()
    if not row:
        return
    detail=json.loads(row['detail'])
    error=detail.get('last_error',{})
    status=error.get('http')
    if status not in (401,402,403,429):
        return
    reason=error.get('error','')
    if reason!=row['error'] and not W.throttled(worker,row):
        return
    with worker:
        # The queued request may acquire a new id when funding changes. Preserve
        # the refused attempt on the immutable provider job for cost reporting.
        detail['refused_stage']=row['stage']
        worker.execute('UPDATE jobs SET detail=? WHERE id=?',(L.encode(detail),row['job']))
        worker.execute('INSERT INTO retries VALUES(?,?,0,NULL,?)',(row['id'],row['job'],reason))
        worker.execute("""UPDATE requests SET state='queued',job=NULL,cost=NULL,counted=NULL,
                          retries=retries+1,error=NULL WHERE id=?""",(row['id'],))
        S.setting(worker,'paused',False)
    with control:
        account(control,worker,i)
    if api_plan.exhausted(status,error.get('code')):
        raise NoFunds(reason+'. The API project reported exhausted credit.')
    if status in (401,403):
        raise NoFunds(reason+'. API access rejected before acceptance.')
    raise SharedFailure(reason+'. API paused before acceptance. Check access or limits, then continue. Completed replies are saved.')


def refresh_intent(worker,r):
    body=W.message(worker,r['doc'],r['stage'],r['section'])
    rid=W.identity(worker,r['doc'],r['stage'],body,r['section'])
    worker.execute('UPDATE requests SET id=?,model=?,counted=NULL,estimate=? WHERE id=?',
                   (rid,body['model'],W.estimate(body),r['id']))


def restore_unsent_api(worker,control,i,prior):
    """Reconsider a fallback selected before the first request ever left the Desk."""
    if (prior['calls'] or prior['spent'] or prior['held'] or S.setting(worker,'codex_from')!=1
            or control.execute('SELECT 1 FROM classification_routes WHERE item=?',(i,)).fetchone()):
        return False
    with worker:
        worker.execute('BEGIN IMMEDIATE')
        if (S.setting(worker,'paused') or W.mode(worker) not in ('standard','8h')
                or any(worker.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone()
                       for table in ('jobs','retries','allocations'))):
            return False
        rows=worker.execute('SELECT * FROM requests').fetchall()
        if len(rows)!=1:
            return False
        r=rows[0]
        if (r['doc']!=i or r['section']!='agent.001' or r['state']!='queued'
                or any(r[key] is not None for key in ('job','cost','response','answer','error'))):
            return False
        body=W.message(worker,i,r['stage'],r['section'])
        if (W.identity(worker,i,r['stage'],body,r['section'])!=r['id'] or r['model']!=body['model']
                or r['output_limit']!=body['max_output_tokens'] or r['seal']!=W.C.digest(S.packet(worker,i))):
            raise SharedFailure('Changed first request. No provider change.')
        worker.execute("DELETE FROM config WHERE name='codex_from'")
        refresh_intent(worker,r)
        S.event(worker,'API restored before first submission',dict(section=r['section']))
        return True


def continue_signed(worker,control,i,reason):
    """Rebind only an unsent intent. An ambiguous API submission always pauses."""
    row=control.execute('SELECT calls,spent,held FROM field_work WHERE item=?',(i,)).fetchone()
    with worker:
        worker.execute('BEGIN IMMEDIATE')
        queued=worker.execute("SELECT * FROM requests WHERE state='queued' AND job IS NULL").fetchall()
        if (len(queued)!=1 or row['held'] or row['spent']!=W.spent(worker)
                or row['calls']!=worker.execute('SELECT count(*) FROM requests WHERE job IS NOT NULL').fetchone()[0]
                or worker.execute("""SELECT 1 FROM jobs j WHERE NOT EXISTS (SELECT 1 FROM requests WHERE job=j.id)
                    AND NOT EXISTS (SELECT 1 FROM retries WHERE job=j.id AND cost=0 AND response IS NULL
                        AND j.remote IS NULL AND json_extract(j.detail,'$.last_error.http') IN (401,402,403,429)
                        AND json_extract(j.detail,'$.refused_stage') IS NOT NULL)""").fetchone()
                or worker.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone()
                or worker.execute("SELECT 1 FROM requests WHERE job IS NOT NULL AND (state!='done' OR cost IS NULL)").fetchone()
                or S.setting(worker,'codex_from') is not None or W.mode(worker) not in ('standard','8h')):
            raise SharedFailure('Unresolved API history. No provider change.')
        r=queued[0]
        sid,stage=r['section'],r['stage']
        if (r['doc']!=i or sid!=f"agent.{row['calls']+1:03}" or r['response'] is not None
                or W.identity(worker,i,stage,W.message(worker,i,stage,sid),sid)!=r['id']):
            raise SharedFailure('Changed API intent. No provider change.')
        S.setting(worker,'codex_from',row['calls']+1)
        refresh_intent(worker,r)
        S.event(worker,'Continuing with Codex',dict(section=sid,spent=row['spent'],reason=reason))


def isolated_submission(worker,control,run,api):
    """Only an unacknowledged create can leave the queue with its full reserve."""
    row=worker.execute("""SELECT j.detail,r.model FROM jobs j JOIN requests r ON r.job=j.id
                          WHERE j.state='uncertain' AND j.remote IS NULL AND r.state='submitted'
                          AND r.response IS NULL AND r.cost IS NULL""").fetchone()
    if not row:
        return False
    error=json.loads(row[0]).get('last_error') or {}
    if 'http' in error and error['http'] is None:
        return True
    # A gateway may lose a reply after the provider starts work. Keep that
    # request blocked. Confirm service access without sending document data.
    model=row[1]
    if (not api or error.get('http') not in (502,504,520) or error.get('request_id')
            or model not in W.pricing.RATES or control.execute(
                "SELECT 1 FROM field_work WHERE run=? AND status='uncertain'",(run,)).fetchone()):
        return False
    try:
        api.check()
        info=api.call('GET','models/'+model)
    except (OSError,transport.RemoteError,ValueError,TypeError,NoFunds):
        return False
    return isinstance(info,dict) and info.get('id')==model


def unanswered_codex(worker,packet,stats):
    if stats['unknown']==1 and agent_codex.interrupted(worker,packet):
        i=packet['bound']['id']
        return dict(id=i,stage='uncertain',classified=False,
                    detail=f'#{i} signed-in Codex reply unconfirmed. Original and previous replies saved. No automatic retry.')


@reader_flow.session()
@office_pages.session()
def execute(worker,control,ledger,job,item,api,admit):
    i=item['id']
    signed=job['spec']['classModel']==scope.AGENT_CODEX_MODEL
    L.require(not signed or job['spec'].get('agentReview'),'Codex requires supervised Source Agent')
    mode=provider_mode(job['spec'])
    fallback=job['spec'].get('codexFallback') is True and job['spec'].get('agentReview') and not signed
    switched=S.setting(worker,'codex_from') is not None
    if switched and not fallback:
        raise Pause('The saved review requires its original API and Codex authorization.')
    if S.setting(worker,'config') and W.mode(worker)!=mode:
        raise Pause('Saved classification provider differs from the run. No new submission.')
    prior=control.execute('SELECT calls,spent,held FROM field_work WHERE item=?',(i,)).fetchone()
    if (prior['calls']>worker.execute("SELECT count(*) FROM requests WHERE job IS NOT NULL").fetchone()[0]
            or signed and (prior['spent'] or prior['held'])
            or not signed and not switched and prior['spent']>W.spent(worker)
            or (prior['spent'] or prior['held']) and not worker.execute('SELECT 1 FROM docs WHERE id=?',(i,)).fetchone()):
        raise Pause('Incomplete saved worker history. Check billing before reconciliation.')
    retrying=S.continuation.get()==i
    if retrying:
        L.require(item['stage']=='held' and item['step']=='review_failed' and not item['owner'] and not item['doc'],
                  'Held original changed')
        if not S.setting(worker,'loop_recovery'):
            packet,original,step=recovery_step(ledger,item,worker)
            with worker:
                S.event(worker,'held_before_continuation',original)
                S.setting(worker,'loop_recovery',dict(revision=item['revision'],section=step[0],result=A.C.digest(original)))
                W.queue(worker,packet,*step)
                worker.execute('UPDATE docs SET result=NULL WHERE id=?',(i,))
    if not worker.execute('SELECT 1 FROM docs WHERE id=?',(i,)).fetchone():
        live = worker.execute('PRAGMA database_list').fetchone()[2]==str(L.STATE/'field-reviews'/f'{i}.sqlite3')
        S.prepare(worker,[i],mode='verify',selective=True,agent=job['spec'].get('agentReview',False),
                  agent_policy=job['spec'].get('agentPolicy',S.agent_source.V3),
                  ocr_mode=job['spec'].get('ocrMode','after'),
                  catalogue_model=job['spec'].get('catalogueModel',''),
                  signed_pilot=live and signed_pilot(job,api,signed,fallback,mode),
                  desk_pilot=live,
                  nonbidder_run=job['id'] if job['spec'].get('_nonBidder') is True else None,
                  scope_years=scope.years(ledger,job['spec']),require_year=job['spec'].get('requireYear',False))
    L.running()
    row=worker.execute('SELECT state,detail FROM docs WHERE id=?',(i,)).fetchone()
    if row['state']=='blocked':
        # With no source to read, there is no classification to adjudicate.
        # Keep the failed check and all provenance in Results. Never imply
        # that readers disagreed or authorize another submission on failure.
        if (job['spec'].get('agentReview') and not item['doc'] and not any(prior)
                and not worker.execute('SELECT 1 FROM requests').fetchone()
                and not worker.execute('SELECT 1 FROM jobs').fetchone()):
            raise ValueError('Source check failed before review. '+(row['detail'] or 'Original unavailable'))
        raise DocumentHold(row['detail'] or 'Source checks failed')
    packet=S.packet(worker,i)
    if 'nonbidder_run' in packet:
        L.require(job['spec'].get('_nonBidder') is True and packet['nonbidder_run']==job['id'],
                  'The non-bidder declaration belongs to a different collection')
    if packet.get('catalogue_model'):
        L.require(packet['catalogue_model']==job['spec'].get('catalogueModel')
                  and ((packet['catalogue_model']==scope.AGENT_CODEX_MODEL)==signed
                       or signed and S.agent_source.matched(packet)),
                  'Saved catalogue model differs from the run')
    if not S.setting(worker,'config'):
        W.plan(worker,W.review_models(packet),mode)
    L.require(S.agent_source.active(packet)==job['spec'].get('agentReview',False),
              'Saved classification workflow differs from the run')
    L.require(packet['bound']['published'] or S.agent_source.external_pdf(packet)
              and S.agent_source.authenticated(packet['bound'],external=True),'Missing verified publisher chain')
    L.require(S.current_contract(packet) and packet['bound']['revision']==item['revision']-int(retrying)
              and packet['bound']['sha']==item['sha'],'Original or classification contract changed')
    if S.resolution.active(packet) or S.agent_source.active(packet):
        W.recheck(packet)
        if S.agent_source.active(packet):
            L.require(packet==S.agent_source.rebuild(item,packet),
                      'Changed agent source packet')
        verify_replies(worker,packet,render=True)
        if signed or switched:
            recover_followup(worker,packet)
    # Reconcile saved handles and terminal envelopes without authorizing retries.
    if switched and api is not None and not retrying and restore_unsent_api(worker,control,i,prior):
        switched=False
    signed=signed or switched
    if signed:
        W.advance(worker)
    elif api is None and worker.execute("SELECT 1 FROM jobs WHERE state NOT IN ('received','uncertain')").fetchone():
        raise Pause('Reconcile the outstanding API request before continuing.')
    elif W.tick(worker,api,retry=False):
        raise SharedFailure('Unable to reconcile an existing response. Check service access.')
    # Preserve any whole-document allocation sealed by the previous Desk.
    legacy=worker.execute('SELECT 1 FROM allocations WHERE doc=?',(i,)).fetchone()
    if fallback and not legacy and not signed and api and mode=='standard':
        api.remaining=classification_keys.keys(api._key)
    if legacy:
        L.require(not signed,'Cannot switch an existing API allocation to Codex')
        admit(W.planned_spend(worker))
        if not S.setting(worker,'limit'):
            W.authorize(worker,W.planned_spend(worker),queue_limit=272000)
    while True:
        stats=record_usage(control,worker,i)
        if (mode=='8h' and not signed and not S.setting(worker,'paused') and worker.execute(
                """SELECT 1 FROM jobs WHERE state='active' AND remote IS NOT NULL
                   AND json_extract(detail,'$.status') IN ('queued','in_progress')
                   AND json_extract(detail,'$.last_error') IS NULL""").fetchone()):
            raise AwaitingResponse(f'Waiting for background review of #{i}. The next check reuses its response ID.')
        if worker.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone() or stats['unknown']:
            if signed:
                isolated=unanswered_codex(worker,packet,stats)
                if isolated:
                    return isolated
                raise Pause('Unconfirmed Codex turn or usage. Check account activity. No automatic retry.')
            # Only isolate a single outstanding create with no acknowledgement.
            # Provider rejections and missing usage still require a shared pause.
            if (stats['unknown']==1 and stats['reserved']>0 and not S.setting(worker,'paused')
                    and worker.execute("""SELECT count(*) FROM jobs WHERE state!='received'""").fetchone()[0]==1
                    and isolated_submission(worker,control,job['id'],api)):
                return dict(id=i,stage='uncertain',classified=False,
                            detail=f'#{i} API submission unconfirmed. Budget reserved. Check provider activity before retrying. No automatic retry.')
            raise SharedFailure('Unconfirmed submission or missing usage. Reservation retained. No automatic retry.')
        if S.setting(worker,'paused'):
            # A definite rejection is terminal for this document. On explicit resume
            # record its execution failure, without creating another provider request.
            rejection=worker.execute("""SELECT r.error,json_extract(j.detail,'$.last_error.http')
                FROM requests r JOIN jobs j ON j.id=r.job WHERE r.state='error' AND r.cost=0""").fetchone()
            if rejection:
                with worker:
                    S.setting(worker,'paused',False)
                if rejection[1] in (401,403):
                    raise CredentialFailure(f'OpenAI HTTP {rejection[1]}. Check project access and reconnect in Funding.')
                if rejection[0]==CREDIT_EXHAUSTED:
                    raise SharedFailure(CREDIT_MESSAGE)
            raise SharedFailure('Provider rejected the request or exceeded its reservation. Check access and usage.')
        L.running()
        if worker.execute("SELECT 1 FROM requests WHERE state='error'").fetchone():
            raise ValueError(worker.execute("SELECT error FROM requests WHERE state='error' LIMIT 1").fetchone()[0])
        row=worker.execute('SELECT * FROM docs WHERE id=?',(i,)).fetchone()
        if row['state']!='waiting':
            result=json.loads(row['result'] or '{}')
            if S.agent_source.active(packet) and not result:
                raise ValueError(row['detail'] or 'No authenticated classification result')
            if packet.get('listing_group'):
                import publisher_context
                answer=worker.execute("SELECT answer FROM requests WHERE section='agent.001' AND state='done'").fetchone()
                if answer:
                    publisher_context.remember(ledger,packet,json.loads(answer[0]))
            if row['state']=='skipped':
                # Replay both signed readings before recording an exclusion.
                groups={r['section']:{r['stage']:json.loads(r['answer'])} for r in worker.execute(
                    "SELECT * FROM requests WHERE state='done'")}
                step,checked=A.agent.replay(packet,groups)
                L.require(not step and checked==result and checked['classification']=='outside'
                          and set(packet['scope_years'])==scope.years(ledger,job['spec']),
                          'Scope or evidence changed during early verification')
                if result['scope'].get('external_exclusion'):
                    L.require(S.agent_source.external_pdf(packet),'Changed government publication')
                    raise OutsideScope(result['label']['uncertainty'])
                if not result['scope']['date']:
                    L.require(packet.get('require_year') and job['spec'].get('requireYear'),'Year requirement changed')
                    raise OutsideScope(result['label']['uncertainty'])
                raise OutsideScope('Verified year outside selected scope · '+result['scope']['date'])
            if (packet['bound'].get('external_publication') or {}).get('review_only'):
                raise DocumentHold('External classification saved. Publisher verification required before archiving.')
            blocked=[v for v in result.get('resolution_issues',[]) if v['outcome']=='blocked']
            if blocked:
                if (S.agent_source.active(packet) and job['spec'].get('requireYear')
                        and confirmed_outside(packet,result,scope.years(ledger,job['spec']))):
                    history={r['section']:{r['stage']:json.loads(r['answer'])} for r in worker.execute(
                        "SELECT * FROM requests WHERE state='done'")}
                    step,checked=A.agent.replay(packet,history)
                    L.require(not step and checked==result,'Changed independent scope assessment')
                    raise OutsideScope('Verified year outside selected scope')
                if S.agent_source.active(packet):
                    reason=row['detail'] or 'Unresolved source evidence'
                    if packet['agent_policy'] != S.agent_source.LEGACY:
                        count=len(result['claims'])
                        reason=f'{count} supported fields kept privately. No archive or search release. {reason}'
                    if failure:=review_failure(packet,result):
                        raise ValueError(failure+' '+reason)
                    if packet.get('critical_review')==4 and not result.get('restriction_review'):
                        issues=' | '.join(dict.fromkeys(v['reason'] for v in blocked))
                        reason=f'{A.agent.INVESTIGATE}{issues}. {len(result["claims"])} supported fields kept privately.'
                    raise DocumentHold(reason)
                # The Desk stores a short explanation. Keep skipped and optional
                # work in the authenticated result, outside the list of blockers.
                detail=(' | '.join(dict.fromkeys(v['reason'] for v in blocked))
                        if X.document_only(packet) else row['detail'] or '')
                raise DocumentHold('Blocked by '+', '.join(v['id'] for v in blocked)+' | '+detail)
            if (result.get('classification') not in ('verified','context_only') or
                    (result.get('label') or {}).get('decision')!='retain' or
                    packet.get('selective') and row['state']!='pending_approval'):
                raise DocumentHold(row['detail'] or 'Independent checks did not establish a retained classification')
            with closing(L.connect(A.managed_path(i),'ro')) as source:
                try:
                    return A.stage(ledger,i,source,run=job['id'],years=scope.years(ledger,job['spec']),
                                   undated=allow_undated(job['spec']),reconsider=item['revision'] if retrying else None,
                                   consent=job['spec'].get('_archiveConsent'))
                except A.ScopeHold as exc:
                    if job['spec'].get('requireYear') and str(exc)=='Undated documents excluded by run settings':
                        if packet.get('critical_review')==4 and packet['format']=='.pdf':
                            reason=A.agent.date_followup(S.agent_source.Source(packet),result['readings'])
                            if reason:
                                raise DocumentHold(A.agent.INVESTIGATE+reason) from exc
                            raise OutsideScope(A.agent.INSUFFICIENT_DATES) from exc
                        raise OutsideScope('No verified document year. Excluded from this collection.') from exc
                    if str(exc) in ('Verified year outside selected scope','Undated documents excluded by run settings'):
                        raise OutsideScope(str(exc)) from exc
                    if packet.get('critical_review')==4 and str(exc) not in UNCHANGED:
                        raise DocumentHold(A.agent.INVESTIGATE+str(exc)) from exc
                    raise DocumentHold(str(exc)) from exc
        if signed:
            try:
                # The Desk holds one shared classification slot per isolated worker.
                L.running()
                if job.get('codexGate'):
                    job['codexGate']()
                agent_codex.dispatch(worker,control,packet)
            except (ValueError,OSError,KeyError,TypeError) as exc:
                L.running()
                # After the private client exits, only a sealed unanswered
                # request can be set aside without retrying or losing usage.
                isolated=unanswered_codex(worker,packet,record_usage(control,worker,i))
                if isinstance(exc,codex_plan.AccessUnavailable):
                    if not isolated:
                        raise CodexUnavailable(str(exc)) from exc
                    isolated['codexUnavailable']=str(exc)
                if isolated:
                    return isolated
                raise Pause('Codex stopped for this review. No API fallback. '+str(exc)[:160]) from exc
            W.advance(worker)
        else:
            try:
                if api is None:
                    if not job.get('fundingUnavailable') or not job.get('fundingReason'):
                        raise SharedFailure('API key disconnected. Reconnect it in Funding, then continue.')
                    raise NoFunds(job['fundingReason'])
                api.check()
                if api.remaining is not None:
                    api._key=classification_keys.available(api.remaining)
                    if not api._key:
                        raise NoFunds('No classification key available after API access or credit refusals.')
                W.dispatch(worker,api,one=True,admit=None if legacy else admit)
                if fallback and not legacy:
                    try:
                        settle_decline(worker,control,i)
                    except NoFunds:
                        if api.rotate():
                            continue
                        raise
            except NoFunds as exc:
                if not fallback or legacy:
                    raise
                if job.get('codexGate'):
                    job['codexGate']()
                continue_signed(worker,control,i,str(exc))
                signed=True
                continue
        if worker.execute('SELECT count(*) FROM jobs').fetchone()[0]<=stats['requests']:
            raise Pause('No eligible submission. Check the saved worker evidence and budget.')


def classify(control,ledger,job,item,key,admit):
    i=item['id']
    path=A.managed_path(i)
    path.parent.mkdir(mode=0o700,exist_ok=True)
    if path.resolve()!=path or (path.exists() and path.stat().st_nlink!=1):
        raise Pause('Unsafe worker location')
    if not path.exists() and control.execute('SELECT held OR spent OR calls FROM field_work WHERE item=?',(i,)).fetchone()[0]:
        raise Pause('Missing worker history. Do not repeat potentially billed requests.')
    api=None
    if job['spec']['classModel']!=scope.AGENT_CODEX_MODEL:
        if key:
            api=Provider(key,job['spec']['grantUntil'])
            api.fallback=bool(job['spec'].get('codexFallback'))
        elif not job['spec'].get('codexFallback') or not job['spec'].get('agentReview'):
            raise Pause('Confirm API access before continuing.')
    with closing(L.connect(path,'rwc')) as worker:
        os.chmod(path,0o600)
        S.init(worker)
        try:
            retrying=control.execute('SELECT message FROM field_work WHERE item=?',(i,)).fetchone()[0]==RETRY
            token=S.continuation.set(i if retrying else None)
            try:
                with agent_ocr.session(job,item,key):
                    outcome=execute(worker,control,ledger,job,item,api,admit)
            finally:
                S.continuation.reset(token)
        except (OSError,transport.RemoteError) as exc:
            if isinstance(exc,transport.RemoteError) and exc.status in (401,403):
                raise CredentialFailure(f'OpenAI HTTP {exc.status} ({exc.code}) on #{i}. Enter a valid project key to continue. Completed replies are saved.') from exc
            if getattr(exc,'status',None) not in (400,413,422):
                raise SharedFailure('Provider or storage unavailable. '+str(exc)[:160]) from exc
            outcome=hold(ledger,item,exc,failed=True)
        except OutsideScope as exc:
            # Keep the original locally. Never publish an exclusion as a classification.
            with L.worker_write(ledger):
                ledger.execute('BEGIN IMMEDIATE')
                L.require(item==L.get(ledger,'items',i),'Document changed during scope check')
                if not item['doc']:
                    L.change(ledger,i,'held','review_failed',str(exc))
            outcome=dict(id=i,stage='outside',detail=str(exc),classified=False)
        except DocumentHold as exc:
            if item['doc'] and str(exc) in UNCHANGED:
                outcome=dict(id=i,stage='unchanged',detail=str(exc),classified=False)
            else:
                outcome=hold(ledger,item,exc)
        except (ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
            L.running()
            if worker.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone():
                raise SharedFailure('Unconfirmed request. No new submission.') from exc
            outcome=hold(ledger,item,exc,failed=True)
        record_usage(control,worker,i,outcome)
        return outcome

def exclude_active(control,i):
    L.require(not control.execute("SELECT 1 FROM field_work WHERE item=? AND status IN ('active','stopped','held','failed','outside','unchanged','uncertain')",(i,)).fetchone(),
              'This original belongs to a managed review. Check its source run.')


def settle(control,ledger,run,stopped=False):
    """Reconcile a crash between staging and controller readback, or a permanent stop."""
    for i, in control.execute("SELECT item FROM field_work WHERE run=? AND status='held'",(run,)).fetchall():
        if control_proposal(ledger,run,i):
            control.execute("UPDATE field_work SET status='staged',message='Reassessed for review' WHERE item=?",(i,))
    for i,message,held,sha in control.execute("SELECT item,message,held,sha FROM field_work WHERE run=? AND status='active'",(run,)).fetchall():
        item=L.get(ledger,'items',i)
        status='stopped' if stopped else 'active'
        if item['step'] in ('merge','rejected',A.STORING,'done') and control_proposal(ledger,run,i):
            status='staged'
        elif item['step']=='review_failed' and message!=RETRY:
            status='outside' if item['detail'].startswith('Verified year outside selected scope') else 'failed' if item['stage']=='failed' else 'held'
        path=A.managed_path(i)
        if path.is_file():
            try:
                with closing(A.open_managed(i)) as worker:
                    if worker.execute('select 1 from requests where job is not null').fetchone():
                        if held and W.mode(worker) in ('standard','8h'):
                            # A pause can land after the reply but before its cost reaches
                            # the shared ledger. Authenticate saved answers before release.
                            packet=S.packet(worker,i)
                            L.require(packet['bound']['sha']==sha==item['sha'],'Changed original')
                            if S.agent_source.active(packet) or S.resolution.active(packet):
                                verify_replies(worker,packet,render=False)
                        stats=account(control,worker,i,terminal=status!='active')
                        if (status=='active' and stats['unknown']==1 and
                                (W.mode(worker)=='codex' or S.setting(worker,'codex_from') is not None)):
                            packet=S.packet(worker,i)
                            if packet['bound']['sha']==sha==item['sha'] and S.current_contract(packet):
                                isolated=unanswered_codex(worker,packet,stats)
                                if isolated:
                                    verify_replies(worker,packet,render=True)
                                    control.execute("UPDATE field_work SET message=? WHERE item=?",
                                                    (isolated['detail'],i))
                                    status='uncertain'
                    elif stopped and not worker.execute('SELECT 1 FROM jobs').fetchone():
                        control.execute('UPDATE field_work SET held=0 WHERE item=? AND calls=0 AND spent=0',(i,))
            except (sqlite3.Error,OSError,ValueError,TypeError,KeyError,AttributeError):
                # Keep the last reservation intact if the receipt store is unavailable.
                control.execute("UPDATE field_work SET message='Check saved review and billing' WHERE item=?",(i,))
        if status=='stopped' and not control.execute(
                'SELECT calls OR spent OR held FROM field_work WHERE item=?',(i,)).fetchone()[0]:
            control.execute('DELETE FROM field_work WHERE item=?',(i,))
        else:
            control.execute('UPDATE field_work SET status=? WHERE item=?',(status,i))


def control_proposal(ledger,run,i):
    return ledger.execute("""SELECT 1 FROM merge_proposals WHERE item=? AND run=?
                             AND json_extract(payload,'$.field_review.format')=?""",(i,run,A.FORMAT)).fetchone()


def reassess(control,ledger,body):
    """An operator may stage an eligible historical result. No dispatch, no approval."""
    i=body.get('item')
    L.require(type(i) is int and type(body.get('revision')) is int and body.get('confirm') is True,
              'Select and confirm one held original')
    item=L.get(ledger,'items',i)
    record=control.execute("""select f.*,r.spec,r.status run_status from field_work f join runs r on r.id=f.run
        where item=? and f.status in ('held','outside') and f.sha=? and f.revision+1=? and f.held=0""",
        (i,item['sha'],item['revision'])).fetchone()
    L.require(record and record['run_status'] in ('paused','finished','stopped','failed')
              and item['revision']==body['revision'],'Pause the original run or refresh the held item')
    spec=json.loads(record['spec'])
    if record['status']=='outside':
        L.require(A.meetings.reviewed_link(ledger,item),'Missing independently verified meeting link')
    L.require(spec.get('agentReview') and spec['reviewBeforeMerge'] and spec['city']==item['city'],
              'Not an operator-reviewed Source Agent document')
    with closing(A.open_managed(i)) as source:
        L.require(W.mode(source)==provider_mode(spec)
                  and record['calls']==source.execute("select count(*) from requests where job is not null").fetchone()[0],
                  'Review provider or request count changed')
        result=A.stage(ledger,i,source,run=record['run'],years=scope.years(ledger,spec),
                       undated=allow_undated(spec),reconsider=item['revision'])
    with control:
        control.execute("update field_work set status='staged',message=? where item=?",(result['detail'],i))
    return result


def allow_undated(spec):
    # Looking inside a link without a year is separate from archiving an undated document.
    return spec['undated'] and not spec.get('requireYear')


UNCHANGED = ('Context only. Existing archive permissions and evidence preserved.',
             'No missing fields independently confirmed. Existing archive preserved.')


def unchanged_ids(db,run=None,*,members=None):
    # Also recognize receipts from versions which reported these outcomes as holds.
    sql="""SELECT item FROM field_work WHERE
            (status='unchanged' OR (status='held' AND message IN (?,?)))"""
    return _field_ids(db,sql,UNCHANGED,run,members)


def _field_ids(db,sql,args,run,members):
    if run is not None:
        sql+=' AND run=?'
        args=(*args,run)
    if members is not None:
        sql+=' AND item IN (SELECT value FROM json_each(?))'
        args=(*args,members)
    return {r[0] for r in db.execute(sql,tuple(args))}


def skipped_ids(db,run=None,*,members=None):
    # Historical runs stored the same scope disposition as a hold.
    skipped=_field_ids(db,"""SELECT item FROM field_work WHERE
          (status='outside' OR (status='held' AND message IN
            ('Verified year outside selected scope','Undated documents excluded by run settings')))""",(),run,members)
    if run is not None:
        skipped.update(r[0] for r in db.execute("""SELECT ref FROM steps WHERE run=? AND lane='classify'
            AND status='skipped' AND json_extract(detail,'$.stage')='outside'""",(run,)))
    return skipped


def progress(db,job,*,ledger=None):
    from runs import history_ids
    ids=history_ids(db,job['id'])
    counts=dict(discovered=job['results']['links'],downloaded=job['results']['deliveries'],
                processed=0,waiting=0,working=0,recovering=0,skipped=0,unchanged=0,uncertain=0,interrupted=0,failed=0,verified=0,context=0,held=0,approval=0,storage=0,stored=0)
    work={}
    reserved=set()
    for i,status,held in db.execute('SELECT item,status,held FROM field_work WHERE run=?',(job['id'],)):
        work[i]=status
        if held:
            reserved.add(i)
    skipped=skipped_ids(db,job['id'])
    unchanged=unchanged_ids(db,job['id'])
    retrying={r[0] for r in db.execute("SELECT item FROM field_work WHERE run=? AND status='active' AND message=?",
                                       (job['id'],RETRY))}
    with (closing(L.ledger('ro')) if ledger is None else nullcontext(ledger)) as ledger:
        for i,step,stage,extraction in ledger.execute("""select id,step,stage,extraction
                from items where city=? and id in (select value from json_each(?))""",
                (job['city'],L.encode(list(ids)))):
            counts['processed']+=bool(extraction)
            if step=='meeting_skip':
                counts['skipped']+=1
                continue
            if i in skipped:
                counts['skipped']+=1
            elif work.get(i)=='uncertain':
                counts['uncertain']+=1
                counts.setdefault('unconfirmedItems',[]).append(i)
                if i in reserved:
                    counts['unconfirmedReserved']=counts.get('unconfirmedReserved',0)+1
            elif work.get(i)=='active' and (step in ('initial','done','recover') or i in retrying):
                recovering=i in retrying
                if not recovering and A.managed_path(i).is_file():
                    try:
                        with closing(A.open_managed(i)) as worker:
                            row=worker.execute('SELECT detail FROM docs WHERE id=?',(i,)).fetchone()
                            recovering=row and str(row[0]).startswith('{') and json.loads(row[0]).get('recovering')
                    except (ValueError,OSError,sqlite3.Error):
                        pass
                counts['recovering' if recovering else 'working' if job['status']=='running' else 'interrupted' if job['status']=='paused' else 'waiting']+=1
            elif i in unchanged:
                counts['unchanged']+=1
            elif work.get(i)=='failed':
                counts['failed']+=1
            elif work.get(i)=='held' or stage=='held' or step in ('repair','inspect','text_check','rejected'):
                counts['held']+=1
            elif step=='initial':
                counts['waiting']+=1
            if work.get(i)=='staged':
                # A staged proposal, an interrupted approval or an older archive
                # row is not a write for this run. Count the completed readback once.
                row=ledger.execute("""SELECT json_extract(p.payload,'$.field_review.resolution.classification'),
                    EXISTS(SELECT 1 FROM events e WHERE e.entity='item' AND e.ref=p.item
                           AND e.action='operator_merge' AND json_extract(e.info,'$.run')=p.run
                           AND json_extract(e.info,'$.signature')=p.signature)
                    FROM merge_proposals p WHERE p.item=? AND p.run=?
                    AND json_extract(p.payload,'$.field_review.format')=?""",(i,job['id'],A.FORMAT)).fetchone()
                if not row:
                    continue
                counts['context' if row[0]=='context_only' else 'verified']+=1
                counts['approval']+=step=='merge'
                counts['storage']+=step==A.STORING
                counts['stored']+=step=='done' and stage=='stored' and row[1]
    return counts
