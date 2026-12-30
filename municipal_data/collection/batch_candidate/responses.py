"""Individual Responses attempts use the same jobs, requests and receipt ledger as Batch."""
import json
import time
import agent_inputs
import ledger as L
from . import evidence as E, monitor, store as S
from .transport import ident, RemoteError


def failure(db,job,ex):
    with db:
        row=db.execute('SELECT detail,state FROM jobs WHERE id=?',(job,)).fetchone()
        detail=json.loads(row['detail'])
        error=dict(at=int(time.time()),http=getattr(ex,'status',None),
                   request_id=getattr(ex,'request_id',None),error=str(ex)[:200] or type(ex).__name__)
        if isinstance(ex,RemoteError):
            error['code']=ex.code
        detail['last_error']=error
        # A create timeout or 5xx is not proof that inference never started.
        state='uncertain' if row['state']=='submitting' else row['state']
        db.execute('UPDATE jobs SET state=?,detail=? WHERE id=?',(state,L.encode(detail),job))
        monitor.log(db,'response error',dict(job=job,**error))
        if error['http'] in (401,402,403,429):
            S.setting(db,'paused',True)


def accept(db,job,reply,verify,expected=None):
    result,request_id=reply
    row=db.execute("""SELECT j.*,r.id rid,r.model FROM jobs j JOIN requests r ON r.job=j.id
                      WHERE j.id=? AND j.state IN ('active','submitting','uncertain')""",(job,)).fetchone()
    L.require(row and isinstance(result,dict),'Unknown response attempt')
    remote=ident(result['id'])
    metadata=result.get('metadata')
    L.require((not expected or remote==expected) and row['remote'] in (None,remote)
              and metadata==dict(desk_candidate=job,request=row['rid'])
              and not db.execute('SELECT 1 FROM jobs WHERE remote=? AND id!=?',(remote,job)).fetchone(),
              'Response identity mismatch')
    detail=json.loads(row['detail'])
    now=int(time.time())
    status=result.get('status')
    if 'progress_at' not in detail or status!=detail.get('status'):
        detail['progress_at']=now
    detail.update(status=status,checked_at=now,created_at=result.get('created_at'),
                  completed_at=result.get('completed_at'),last_request_id=request_id)
    if row['state']=='submitting':
        detail['create_request_id']=request_id
    # Persist the handle even if the output is malformed or verification is interrupted.
    with db:
        db.execute("UPDATE jobs SET state='active',remote=?,detail=? WHERE id=?",(remote,L.encode(detail),job))
        if row['state']!='active':
            monitor.log(db,'response linked',[job,remote,request_id])
    L.require(status in ('queued','in_progress','completed','failed','incomplete','cancelled','canceled'),
              'Unknown response status')
    L.require(result.get('service_tier') in (None,'default')
              and result.get('background',detail['mode']=='8h')==(detail['mode']=='8h')
              and (result.get('background_options') or {}).get('completion_window') in (
                  (None,'8h') if detail['mode']=='8h' else (None,'soonest')),
              'Unexpected response billing mode')
    if detail.get('completion_window') and status not in ('queued','in_progress'):
        L.require((result.get('background_options') or {}).get('completion_window')==detail['completion_window'],
                  'Unconfirmed discounted completion window. Preserve the reservation.')
    if status in ('queued','in_progress'):
        idle=max(0,now-detail['progress_at'])
        with db:
            monitor.log(db,'no response progress' if idle>=detail['timeout_s'] else 'response progress',
                        [remote,status,idle,request_id])
        return
    line=dict(custom_id=row['rid'],response=dict(status_code=200,request_id=request_id,body=result))
    # Commit the raw terminal result before source rechecks. Recovery consumes the
    # saved envelope, even if temporary storage at the provider has since expired.
    with db:
        detail['received_at']=now
        db.execute("UPDATE jobs SET state='ingesting',detail=? WHERE id=?",(L.encode(detail),job))
        db.execute('UPDATE requests SET response=? WHERE job=?',(L.encode(line),job))
    ingest(db,job,verify)


def ingest(db,job,verify):
    from .workflow import receive
    raw=db.execute('SELECT response FROM requests WHERE job=?',(job,)).fetchone()[0]
    receive(db,job,json.loads(raw),verify)
    with db:
        db.execute("UPDATE jobs SET state='received' WHERE id=?",(job,))


def reconcile(db,api,job,remote,verify):
    L.require(S.setting(db,'mode') in ('8h','standard') and db.execute(
        "SELECT 1 FROM jobs WHERE id=? AND state IN ('uncertain','submitting') AND remote IS NULL",
        (job,)).fetchone(),'No unmatched Responses intent')
    try:
        accept(db,job,api.retrieve_response(ident(remote)),verify,expected=remote)
    except (ValueError,RemoteError,OSError,KeyError,TypeError,AttributeError) as ex:
        failure(db,job,ex)
        raise


def send(db,api,rid,body,verify):
    from .workflow import planned_spend, rejected
    L.running()
    if S.setting(db,'recovery'):
        from . import recovery
        recovery.fresh_count(db,api,rid,body)
        L.running()
    row=db.execute('SELECT * FROM requests WHERE id=?',(rid,)).fetchone()
    packet=S.packet(db,row['doc'])
    verify(packet)
    mode=S.setting(db,'mode')
    job='individual_'+E.digest([S.setting(db,'pilot'),rid,row['retries'],mode])[:40]
    detail=dict(mode=mode,submitted_at=int(time.time()),timeout_s=S.setting(db,'stall_minutes')*60,
                rendered_sha256=E.digest(body))
    if mode in ('standard','8h') and S.agent_source.ordered(packet):
        from . import pricing
        if mode=='8h':
            detail['completion_window']=mode
        if pricing.explicit_short_write(body):
            detail['cache_write_ttl']='30m'
    L.running()
    with db:
        L.require(not S.setting(db,'paused') and row['counted'],'Paused or uncounted')
        changed=db.execute("""UPDATE requests SET job=?,state='submitted'
                              WHERE id=? AND state='queued' AND job IS NULL""",(job,rid))
        L.require(changed.rowcount==1,'Duplicate submission')
        db.execute("INSERT INTO jobs(id,state,detail) VALUES(?,'submitting',?)",(job,L.encode(detail)))
        L.require(planned_spend(db)<=S.setting(db,'limit'),'Reservation exceeds budget')
        S.event(db,'response intent',[job,rid,mode])
    try:
        agent_inputs.capture(db,job,body)
        reply=api.create_response(job,rid,body,mode)
    except (RemoteError,OSError,ValueError,TypeError,KeyError) as ex:
        failure(db,job,ex)
        if isinstance(ex,RemoteError):
            rejected(db,job,ex)
        return
    try:
        accept(db,job,reply,verify)
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as ex:
        failure(db,job,ex)
