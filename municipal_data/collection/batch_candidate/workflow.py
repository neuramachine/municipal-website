"""Bounded asynchronous pilot. Commit intent before every irreversible call."""
from collections import defaultdict
import json
import secrets
import time
import ledger as L
import scope
from . import contract as C, evidence as E, store as S, monitor, responses, pricing, document as D, text_recovery
from .transport import ident, RemoteError
from . import passage_proof as P, resolution as R, investigation as I
from . import agent, agent_source

from .pricing import DOLLAR, RATES, cost, reserve, receipt
MAX_BYTES=190_000_000
END=('completed','cancelled','expired','failed')


def models(model='gpt-6.2-sol',effort='low',reviewer=None,review_effort=None,**overrides):
    result={s:([model,effort] if s=='initial' else [reviewer or model,review_effort or effort])
            for s in C.LIMIT}
    for stage in ('adjudicate','proof'):
        for j,suffix in enumerate(('_model','_effort')):
            if overrides.get(stage+suffix):
                result[stage][j]=overrides[stage+suffix]
    for m,e in result.values():
        L.require(m in RATES and e in ('low','medium','high'),'Unpriced model or unsupported effort')
    return result


def estimate(body):
    # For offline planning only. Actual requests require the API count.
    fields={k:v for k,v in body.items() if k!='input'}
    size=len(L.encode(fields).encode())
    images=0
    # Optional cached source and reader-specific schema precede the message.
    for item in body['input'][:-1]:
        size+=len(L.encode(item).encode())
    for part in body['input'][-1]['content']:
        if part['type']=='input_image':
            images+=1
        else:
            size+=len(part['text'].encode())
    return 100+size//2+3000*images


def mode(db):
    return S.setting(db,'mode') or 'batch'


def catalogue_models(*, text_first=False, first=pricing.LUNA):
    config = models(pricing.LUNA,adjudicate_model=pricing.TERRA)
    if text_first:
        config['initial'] = [first, 'low' if first==pricing.TERRA else 'medium']
        config['independent'][1] = 'medium'
    return config


def sol_models():
    return dict(models(), conflict=[pricing.ASTRA,'low'])


def catalogue_config(config):
    return config in (sol_models(), catalogue_models(), catalogue_models(text_first=True),
                      catalogue_models(text_first=True, first=pricing.TERRA))


def review_models(p):
    """The sealed per-document configuration, independent of the funding route."""
    if selected:=p.get('selected_review'):
        return {stage:[selected['model'],selected.get('effort','high')] for stage in C.LIMIT}
    first = p.get('catalogue_model')
    if agent_source.catalogue(p) and first==pricing.SOL:
        # Only pre-change scan receipts retain the original Terra/Luna contract.
        if 'sol_all_pdfs' not in p and not agent_source.sol_text(p):
            return catalogue_models(text_first=True, first=pricing.TERRA)
        return sol_models()
    if agent_source.catalogue(p) and first in (pricing.LUNA, pricing.TERRA):
        return catalogue_models(text_first=p['review_format'] >= 8, first=first)
    return models()


def request_models(p, transport):
    # A format 8 or earlier receipt always used Sol after switching to Codex.
    if transport == 'codex' and not p.get('selected_review') and not agent_source.matched(p):
        return models()
    return review_models(p)


def request_choice(p, transport, stage, body):
    """Recompute the route from the sealed blind readings, including during receipt replay."""
    if selected:=p.get('selected_review'):
        L.require(transport=='codex','Selected review requires signed-in Codex')
        return selected['model'],selected.get('effort','high')
    config=request_models(p,transport)
    if stage=='adjudicate' and 'conflict' in config:
        data=json.loads(body['input'][0]['content'][0]['text'])
        if agent.review.critical_conflict(data['disputes']):
            # If either proposal cites a page, let Sol ask for it. Never attach
            # an image automatically or pay Astra just to request the evidence.
            cited={ref for k in ('date','role','title','issuer') for row in data['disputes'].get(k,())
                   if row['status']=='supported' for ref in row['refs'] if ref.startswith('p') and '.' in ref}
            turn=agent.CATALOGUE_TURNS-data['turns_left']
            if (not cited and turn==0) or (turn==1 and cited.intersection(data['delivered'])):
                return config['conflict']
    return config[stage]


def prices(db):
    config = S.setting(db,'config')
    model = pricing.ASTRA if config==sol_models() else pricing.LUNA if catalogue_config(config) else None
    return json.loads(L.encode(pricing.tariff(mode(db), model)))


def request_mode(db,sid):
    """A managed original can cross from API to Codex at one unsent turn."""
    start=S.setting(db,'codex_from')
    if start is not None:
        L.require(mode(db) in ('standard','8h') and sid.startswith('agent.') and type(start) is int
                  and start>0, 'Invalid provider transition')
        if int(sid.split('.')[1])>=start:
            return 'codex'
    return mode(db)


def plan(db,config,transport='batch'):
    signed=transport=='codex'
    docs=db.execute('SELECT id FROM docs').fetchall() if signed else []
    selected=len(docs)==1 and (packet:=S.packet(db,docs[0][0])).get('selected_review') and config==review_models(packet)
    L.require((signed or transport in pricing.MODES) and (transport=='batch' or selected or config==models() or
              transport in ('standard','8h','codex') and catalogue_config(config) or
              transport=='standard' and config==models(effort='medium')),
              'Individual requests require Sol Low, catalogue review or uniform Standard Sol Medium')
    if transport!='batch' and catalogue_config(config):
        docs=db.execute('SELECT id FROM docs').fetchall()
        L.require(len(docs)==1 and request_models(S.packet(db,docs[0][0]),transport)==config,
                  'Catalogue models require a sealed PDF review')
    if signed:
        L.require(all(S.packet(db,i).get('agent_policy') in agent_source.SUBJECT_CHECKS for i, in
                      db.execute("SELECT id FROM docs WHERE state IN ('ready','waiting')")),
                  'Codex requires the current supervised Source Agent')
    with db:
        saved=S.setting(db,'config')
        if saved and S.setting(db,'contract')=='claims-2':
            L.require(not S.setting(db,'limit') and not db.execute('SELECT 1 FROM jobs').fetchone(),
                      'Cannot migrate a submitted sample')
            # Only regenerated, unsent intents can share the same section/stage key.
            db.execute("DELETE FROM requests WHERE state='queued' AND job IS NULL AND answer IS NULL AND response IS NULL")
            saved=None
        if saved is None:
            S.setting(db,'config',config)
            S.setting(db,'mode',transport)
            if not signed:
                S.setting(db,'prices',prices(db))
            S.setting(db,'pilot',secrets.token_hex(12))
            S.setting(db,'contract',C.REVISION)
        else:
            L.require(saved==config and mode(db)==transport and S.setting(db,'contract')==C.REVISION,'Model configuration frozen for this pilot')
    # Offline preparation may expose a new proof blocker before dispatch.
    with db:
        for i, in db.execute("SELECT id FROM docs WHERE state IN ('ready','waiting')").fetchall():
            p=S.packet(db,i)
            if p.get('classification_mode'):
                catalogue = p.get('catalogue_model')
                L.require(config==review_models(p) and (not catalogue
                          or catalogue in (pricing.LUNA, pricing.TERRA, pricing.SOL)
                          and (transport in ('standard','8h') or signed and agent_source.matched(p))
                          or catalogue==scope.AGENT_CODEX_MODEL and signed or selected),
                          'Model differs from the sealed classification contract')
            elif p['proof_needed'] and p['defects']:
                db.execute("UPDATE docs SET state='deferred',detail=? WHERE id=?",(' | '.join(p['defects']),i))
                db.execute("UPDATE requests SET state='deferred' WHERE doc=? AND state='queued'",(i,))
    advance(db)


def spent(db):
    # Any missing usage keeps the entire original reservation. Never recycle
    # headroom based on projected discounts or a missing output line.
    prior=db.execute('SELECT coalesce(sum(cost),0) FROM retries').fetchone()[0]
    mixed=S.setting(db,'codex_from') is not None
    for r in db.execute('SELECT * FROM requests WHERE job IS NOT NULL'):
        if mixed and request_mode(db,r['section'])=='codex':
            L.require(r['job']=='codex_'+r['id'] and r['cost'] is None,'Invalid signed-in turn')
            continue
        prior+=r['cost'] if r['cost'] is not None else pricing.committed(db,r,mode(db))
    return prior


def authorize(db,budget,queue_limit=100000,stall_minutes=monitor.DEFAULT_MINUTES):
    L.require(S.setting(db,'contract')==C.REVISION and S.setting(db,'config') and S.setting(db,'prices')==prices(db),
              'Prepare a plan and verify pricing first')
    L.require(type(budget) is int and budget>0,'Explicit positive budget required')
    if S.setting(db,'recovery'):
        from . import recovery
        recovery.validate(db)
        L.require(budget<=recovery.CAP,'Recovery maximum is $0.03')
    with db:
        prior=S.setting(db,'limit')
        L.require(prior is None or budget==prior,'Pilot budget frozen')
        L.require(type(queue_limit) is int and queue_limit>0,'Set the available per-model token allowance')
        S.setting(db,'queue_limit',queue_limit)
        L.require(type(stall_minutes) is int and 1<=stall_minutes<=1440,'Set inactivity warning to 1–1440 minutes')
        S.setting(db,'stall_minutes',stall_minutes)
        S.setting(db,'limit',budget)


def recheck(p):
    item,bound=E.origin(p['bound']['id'])
    L.require(S.delta(p['bound'],bound) in ('unchanged','additional URL') and p['revision']==E.REVISION,
              'Stale or restricted source')
    if item['extraction']:
        from process import candidate
        candidate(item)  # validates the saved extraction digest in bound


def send(db,api,chunk,verify=recheck):
    L.require(mode(db)=='batch' and not S.setting(db,'recovery'),'Batch dispatch disabled')
    L.running()
    for i in {db.execute('SELECT doc FROM requests WHERE id=?',(rid,)).fetchone()[0] for rid,_ in chunk}:
        verify(S.packet(db,i))
    job='pilot_'+E.digest([S.setting(db,'pilot'),[r[0] for r in chunk],db.execute('SELECT count(*) FROM jobs').fetchone()[0]])[:40]
    with db:
        L.require(db.execute("SELECT count(*) FROM events WHERE kind='upload intent' AND at>=datetime('now','-1 hour')").fetchone()[0]<2000,'Hourly batch limit')
        S.event(db,'upload intent',job)
        timeout=S.setting(db,'stall_minutes') or monitor.DEFAULT_MINUTES
        db.execute("INSERT INTO jobs(id,state,detail) VALUES(?,'uploading',?)",
                   (job,L.encode(dict(timeout_s=timeout*60))))
        for rid,_ in chunk:
            changed=db.execute("UPDATE requests SET job=?,state='submitted' WHERE id=? AND state='queued'",
                               (job,rid)).rowcount
            L.require(changed==1,'Duplicate submission')
        L.require(planned_spend(db)<=S.setting(db,'limit'),'Reservation exceeds budget')
    try:
        file=api.upload(job,b''.join(row[1] for row in chunk))
    except RemoteError as ex:
        rejected(db,job,ex)
        raise
    uploaded(db,job,file)
    validate_upload(db,job)
    submit(db,api,job,file)


def uploaded(db,job,file):
    with db:
        db.execute("INSERT INTO files(id,job,kind) VALUES(?,?,'input')",(ident(file),job))
        db.execute("UPDATE jobs SET state='uploaded',file=? WHERE id=?",(file,job))


THROTTLES = ('rate_limit_exceeded', 'slow_down')
REJECTED_BEFORE_ACCEPTANCE = (400,401,402,403,404,413,422,429)


def rejected(db,job,error):
    # Explicit rejection before batch creation means there was no model work.
    # A timeout or 5xx is ambiguous and must instead go through reconciliation.
    if error.status not in REJECTED_BEFORE_ACCEPTANCE:
        return
    with db:
        db.execute("UPDATE requests SET state='error',error=?,cost=0 WHERE job=?",(str(error),job))
        db.execute("UPDATE jobs SET state='received' WHERE id=?",(job,))
        if mode(db)=='batch':
            db.execute("UPDATE jobs SET detail=? WHERE id=?",(str(error),job))
        if error.status==429 and error.code in THROTTLES:
            db.execute("UPDATE requests SET error='rate limited before acceptance' WHERE job=?",(job,))
        if error.status in (401,402,403,429) or error.status==404 and mode(db)=='standard':
            S.setting(db,'paused',True)
        S.event(db,'remote rejection',[job,str(error)])


def submit(db,api,job,file):
    L.running()
    with db:
        changed=db.execute("UPDATE jobs SET state='submitting' WHERE id=? AND state='uploaded'",(job,))
        L.require(changed.rowcount==1,'Duplicate submission')
    try:
        response=api.submit(job,file)
    except RemoteError as ex:
        rejected(db,job,ex)
        raise
    with db:
        db.execute("UPDATE jobs SET state='active',remote=? WHERE id=?",(ident(response['id']),job))
        monitor.log(db,'batch accepted',response['id'])


def usage(model,response,transport='batch'):
    info=receipt(model,response,transport)
    return info['cost'] if info else None


def structured_text(result):
    """Read one final answer. Progress messages are never classification evidence."""
    messages = [m for m in result['output'] if m['type'] == 'message']
    L.require(not any(c.get('type') == 'refusal' for m in messages for c in m['content']),
              'Provider refusal')
    L.require(messages and all(m.get('role', 'assistant') == 'assistant'
                               and m.get('status', 'completed') == 'completed' for m in messages),
              'Missing structured response')
    last = messages[-1]
    if len(messages) > 1:
        L.require(last.get('phase') == 'final_answer'
                  and all(m.get('phase') == 'commentary' and m['content']
                          and all(c.get('type') == 'output_text' for c in m['content']) for m in messages[:-1]),
                  'Ambiguous structured response')
    parts = last['content']
    L.require(last.get('phase') in (None, 'final_answer')
              and len(parts) == 1 and parts[0]['type'] == 'output_text',
              'Missing structured response')
    return parts[0]['text']


def receive(db,job,line,verify=recheck):
    rid=line['custom_id']
    row=db.execute('SELECT * FROM requests WHERE id=? AND job=?',(rid,job)).fetchone()
    L.require(row,'Unexpected custom_id')
    raw=L.encode(line)
    if row['response'] is not None:
        L.require(row['response']==raw,'Conflicting duplicate output')
        if row['state']!='submitted':
            return
    response=line.get('response') or {}
    if not isinstance(response,dict): response={}
    result=response.get('body') or {}
    if not isinstance(result,dict): result={}
    amount=usage(row['model'],result,mode(db))
    answer=err=None
    issue=None
    try:
        issue=monitor.problem(line)
        if issue:
            raise ValueError('Failed request: HTTP {} ({})'.format(
                issue['http'] or 'unknown',issue['code'] or 'no error code'))
        L.require(result.get('status')=='completed','Response '+str(result.get('status'))+': '+str(result.get('incomplete_details'))[:120])
        L.require(result.get('model')==row['model'] or str(result.get('model')).startswith(row['model']+'-'),
                  'Model mismatch')
        text=structured_text(result)
        packet=S.packet(db,row['doc'])
        verify(packet)
        body=message(db,row['doc'],row['stage'],row['section'])
        L.require(identity(db,row['doc'],row['stage'],body,row['section'])==rid,'Stale response contract')
        if agent_source.active(packet) or I.active(packet) or C.X.new_reads(packet) and row['stage'] in C.READS:
            L.require(result.get('max_output_tokens')==row['output_limit']==body['max_output_tokens']
                      and result['usage']['output_tokens']<=row['output_limit'],'Response output limit changed')
        if packet.get('classification_mode'):
            model, effort = request_choice(packet,mode(db),row['stage'],body)
            L.require(result.get('reasoning',{}).get('effort')==body['reasoning']['effort']==effort
                      and row['model']==body['model']==model,
                      'Unexpected classification model or effort')
        if agent_source.active(packet):
            parsed=agent.decode(text,packet['agent_policy'],wire=agent.wire_schema(body))
        else:
            parsed=C.decode(text,body['text']['format']['schema'],row['stage'],
                            isolated=bool(packet.get('classification_mode')))
            if row['stage']=='adjudicate':
                parsed=C.bind_judge(packet,row['section'],body,parsed)
        answer=L.encode(parsed)
    except (KeyError,ValueError,IndexError,TypeError,OSError,AttributeError) as e:
        err=str(e)[:240]
    with db:
        db.execute("UPDATE requests SET state=?,response=?,answer=?,error=?,cost=? WHERE id=?",
                   ('error' if err else 'done',raw,answer,err,amount,rid))
        if err:
            monitor.log(db,'request error',dict(job=job,doc=row['doc'],section=row['section'],
                        stage=row['stage'],reason=err,**(issue or {})))
        if amount is not None and amount>pricing.committed(db,row,mode(db)):
            S.setting(db,'paused',True)
            S.event(db,'reservation exceeded',rid)


def collect(db,api,row,verify=recheck):
    job=row['id']
    result=api.lookup(row['remote'])
    L.require(result['id']==row['remote'] and result['input_file_id']==row['file']
              and (result.get('metadata') or {}).get('desk_candidate')==job,'Remote batch mismatch')
    monitor.observe(db,api,row,result)
    if result['status'] not in END:
        return
    for kind in ('output','error'):
        file=result.get(kind+'_file_id')
        if not file:
            continue
        with db:
            db.execute('INSERT OR IGNORE INTO files(id,job,kind) VALUES(?,?,?)',(ident(file),job,kind))
            L.require(db.execute("SELECT 1 FROM files WHERE id=? AND job=? AND kind=?",
                                 (file,job,kind)).fetchone(),'File identity mismatch')
        for line in api.download(file).splitlines():
            try:
                receive(db,job,json.loads(line),verify)
            except (KeyError,TypeError,ValueError,AttributeError) as e:
                with db:
                    db.execute('INSERT OR IGNORE INTO invalid VALUES(?,?)',(job,line))
                    S.event(db,'invalid output',dict(job=job,reason=str(e)[:200],sha256=L.sha(line)))
                # Fail closed for conflicting receipts. Keep the first result for inspection.
                with db:
                    db.execute("UPDATE requests SET state='error',error='Ambiguous batch output',cost=NULL "
                               "WHERE job=? AND id=?",(job,_line_id(line)))
    with db:
        missing=db.execute("SELECT doc,section,stage FROM requests WHERE job=? AND state='submitted'",(job,)).fetchall()
        if missing:
            monitor.log(db,'missing results',[job,[tuple(r) for r in missing]])
        db.execute("UPDATE requests SET state='error',error=? WHERE job=? AND state='submitted'",
                   ('Missing result ('+result['status']+')',job))
        db.execute("UPDATE jobs SET state='received',detail=? WHERE id=?",(L.encode(result),job))


def _line_id(line):
    try:
        return str(json.loads(line)['custom_id'])
    except (KeyError,TypeError,ValueError):
        return ''


def tick(db,api,run=False,verify=recheck,*,skip=(),retry=True):
    # Polls and cleanup do not request new model work. A stopped worker can
    # finish ingesting a job already paid for, including expired partial batches.
    errors=[]
    individual=mode(db)!='batch'
    if run:
        L.require(S.setting(db,'limit') and S.setting(db,'contract')==C.REVISION
                  and S.setting(db,'prices')==prices(db),
                  'Missing approval or stale contract')
    for row in db.execute("SELECT * FROM jobs WHERE state NOT IN ('received','uncertain') ORDER BY state='active' DESC").fetchall():
        job=row['id']
        try:
            state=row['state']
            if job in skip:
                continue
            if individual:
                if state=='active':
                    responses.accept(db,job,api.retrieve_response(row['remote']),verify,expected=row['remote'])
                elif state=='ingesting':
                    responses.ingest(db,job,verify)
                else:
                    responses.failure(db,job,ValueError('Interrupted create. Reconcile by response ID.'))
            elif state=='uploading':
                uploaded(db,job,api.recover(job,None))
            elif state=='submitting':
                remote=api.recover(job,row['file'])
                with db:
                    db.execute("UPDATE jobs SET state='active',remote=? WHERE id=?",(ident(remote),job))
            elif state=='uploaded' and run and not S.setting(db,'paused'):
                for (i,) in db.execute('SELECT doc FROM requests WHERE job=?',(job,)):
                    verify(S.packet(db,i))
                validate_upload(db,job)
                submit(db,api,job,row['file'])
            elif state=='active':
                collect(db,api,row,verify)
        except (OSError,ValueError,RemoteError,KeyError,TypeError,AttributeError) as ex:
            if individual:
                responses.failure(db,job,ex)
                errors.append(job)
                continue
            with db:
                if getattr(ex,'status',None) in (401,402,403,429):
                    S.setting(db,'paused',True)
                monitor.log(db,'poll error',[job,str(ex)[:200] or type(ex).__name__])
            errors.append(job)
    for (file,) in db.execute("SELECT files.id FROM files JOIN jobs ON files.job=jobs.id "
                              "WHERE jobs.state='received' AND deleted=0").fetchall():
        try:
            api.delete(file)
            with db:
                db.execute('UPDATE files SET deleted=1 WHERE id=?',(file,))
        except (OSError,RemoteError,ValueError) as e:
            with db:
                S.event(db,'cleanup pending',[file,str(e)[:200]])
            print('Cleanup pending',file,str(e)[:200])
    if S.setting(db,'recovery'):
        if run and not errors and not S.setting(db,'paused'):
            dispatch(db,api,verify)
        return errors
    if run and retry and (individual or not errors) and not S.setting(db,'paused'):
        retry_unexecuted(db)
    advance(db)
    if run and (individual or not errors) and not S.setting(db,'paused'):
        dispatch(db,api,verify)
    return errors


def follow(sample,api,verify=recheck,*,run=False):
    """Only an authorized individual run can advance to new stages while polling."""
    failures={}
    skipped=set()
    while True:
        with S.open_pilot(sample) as db:
            individual=mode(db)!='batch'
            dispatch_ready=individual and run and not S.setting(db,'paused')
            def pending():
                return any(job not in skipped for job, in db.execute(
                    "SELECT id FROM jobs WHERE state IN ('active','submitting','ingesting')"))
            if not pending() and not dispatch_ready:
                break
            previous=db.execute('SELECT coalesce(max(rowid),0) FROM jobs').fetchone()[0]
            errors=(tick(db,api,run=dispatch_ready,verify=verify,skip=skipped,retry=False)
                    if individual else tick(db,api,run=False,verify=verify))
            failures={job:failures.get(job,0)+1 for job in errors}
            for job,n in failures.items():
                if n>=3:
                    skipped.add(job)
                    with db:
                        monitor.log(db,'monitor interrupted',job)
                        if not individual:
                            S.setting(db,'paused',True)
            if skipped and not individual:
                break
            if not pending():
                # A synchronous Standard reply can immediately unlock a later stage.
                if dispatch_ready and db.execute(
                        "SELECT 1 FROM jobs WHERE state='received' AND rowid>?",(previous,)).fetchone():
                    continue
                break
        time.sleep(monitor.POLL_SECONDS)
    if skipped:
        raise RuntimeError('Cannot verify remote work. Use poll to recover receipts.')


def classified(db,p,*,after_proof=False):
    grouped=defaultdict(dict)
    for sid,stage,answer in db.execute("""SELECT section,stage,answer FROM requests
             WHERE doc=? AND seal=? AND state='done'""",(p['bound']['id'],C.digest(p))):
        if not after_proof and (stage=='proof' or C.X.feedback(p) and I.after_proof(sid)):
            continue
        grouped[sid][stage]=json.loads(answer)
    return C.resolve(p,grouped,preview=True)


def message(db,i,stage,sid='s0001',*,render=False):
    p=S.packet(db,i)
    if agent_source.active(p):
        return agent.for_transport(p,agent.message(db,p,sid,stage,render),request_mode(db,sid))
    if I.active(p) and stage=='adjudicate':
        result=classified(db,p,after_proof=C.X.feedback(p) and I.after_proof(sid))
        return I.body(p,result['questions'][sid],S.setting(db,'config'),render)
    if R.active(p) and sid.startswith(R.PREFIX):
        L.require(stage=='adjudicate','Unexpected resolution stage')
        batch=classified(db,p)['questions'][sid]
        return R.question_body(p,batch,S.setting(db,'config'),render)
    if stage=='impact':
        return C.body(p,'adjudicate',S.setting(db,'impact_inputs'),S.setting(db,'config'),sid,
                      render=render,impact_only=True)
    if S.setting(db,'recovery'):
        from . import recovery
        return recovery.message(db,i,stage,sid,render)
    if stage=='proof' and 'passage_plan' in p:
        if R.active(p):
            if C.X.recovery(p) and sid.startswith('range.'):
                record=classified(db,p,after_proof=True)['proof']['recovery'][sid]
                return C.body(P.range_scope(p,record['ranges']),stage,{},S.setting(db,'config'),render=render)
            plan=classified(db,p)
            p=dict(p,proof_keys=plan['required_parts'])
            if C.X.recovery(p):
                p['proof_locations']=plan['source_ranges']
        phase,group=sid.split('.')
        answers={k:json.loads(v) for k,v in db.execute("""SELECT section,answer FROM requests
                 WHERE doc=? AND seal=(SELECT seal FROM docs WHERE id=?) AND stage='proof'
                 AND section IN (?,?) AND state='done'""",(i,i,'proof.'+group,'review.'+group))}
        return C.body(P.scope(p,sid,answers),stage,{},S.setting(db,'config'),render=render)
    if sid=='verification':
        prior=db.execute("""SELECT answer FROM requests WHERE doc=? AND seal=(SELECT seal FROM docs WHERE id=?)
                         AND section='document' AND stage='proof' AND state='done'""",(i,i)).fetchone()
        L.require(stage=='proof' and prior,'Missing original proof')
        p=text_recovery.verify_scope(p,json.loads(prior[0]))
        L.require(p,'Empty verification scope')
        return C.body(p,stage,{},S.setting(db,'config'),render=render)
    answers={r[0]:json.loads(r[1]) for r in db.execute(
             """SELECT stage,answer FROM requests r JOIN docs d ON d.id=r.doc AND d.seal=r.seal
                WHERE doc=? AND section=? AND r.state='done'""",(i,sid))}
    if stage=='adjudicate' and p.get('profile') and (p['sections'][sid]['metadata'] or R.X.active(p)):
        grouped=defaultdict(dict)
        for sec,op,raw in db.execute('''SELECT section,stage,answer FROM requests WHERE doc=?
                AND seal=(SELECT seal FROM docs WHERE id=?) AND state='done' ''',(i,i)):
            grouped[sec][op]=json.loads(raw)
        if p['sections'][sid]['metadata']:
            answers['_signals']=D.signals(p,grouped)
        if R.X.active(p):
            answers['_other_anchor']=R.X.other_anchor(p,grouped,sid)
    return C.body(p,stage,answers,S.setting(db,'config'),sid if sid!='document' else 's0001',render=render)


def identity(db,i,stage,body,sid='s0001'):
    seal=db.execute('SELECT seal FROM docs WHERE id=?',(i,)).fetchone()[0]
    return request_id(i,seal,sid,stage,body,request_mode(db,sid))


def request_id(i,seal,sid,stage,body,transport):
    binding=[i,seal,sid,stage,C.REVISION,body]
    if transport!='batch':
        binding.append(transport)
    return 'cd_'+E.digest(binding)[:48]


def queue(db,p,sid,stage,answers):
    i=p['bound']['id']
    if agent_source.active(p):
        if 'scan' in p:
            from . import agent_ocr
            agent_ocr.attach(db,p,answers,prepare=True)
        body=agent.for_transport(p,answers,request_mode(db,sid))
    elif I.active(p) and stage=='adjudicate':
        # This group has already been derived from the authenticated answers.
        # Rebuild it independently at dispatch, receipt and approval.
        body=I.body(p,answers,S.setting(db,'config'))
    else:
        body=(message(db,i,stage,sid) if R.active(p) else
              C.body(p,stage,answers,S.setting(db,'config'),'s0001' if stage=='proof' else sid))
    rid=identity(db,i,stage,body,sid)
    db.execute("""INSERT INTO requests(id,doc,stage,model,estimate,output_limit,state,section,seal)
                  SELECT ?,id,?,?,?,?,'queued',?,seal FROM docs WHERE id=?""",
               (rid,stage,body['model'],estimate(body),body['max_output_tokens'],sid,i))
    db.execute("UPDATE docs SET state='waiting',detail=? WHERE id=?",(stage,i))


def preview_proof(db,p):
    """Show completed passages while other groups or classification are still waiting."""
    if 'passage_plan' not in p:
        return None
    i=p['bound']['id']
    answers={}
    failed=set()
    for r in db.execute("""SELECT r.* FROM requests r LEFT JOIN jobs j ON j.id=r.job
        WHERE r.doc=? AND r.seal=? AND r.stage='proof' AND (r.job IS NULL OR j.state='received')""",
        (i,C.digest(p))):
        sid=r['section']
        if r['state']=='done':
            body=message(db,i,'proof',sid)
            L.require(identity(db,i,'proof',body,sid)==r['id'],'Changed proof request')
            answers[sid]=json.loads(r['answer'])
        elif r['state']=='error':
            failed.add(sid)
    if I.active(p) and not answers and not failed:
        # An operator can open the original while readers are still working.
        # There is no verified passage to expose before the first proof receipt.
        return P.assess(p,{},set(),preview=True,required=set())
    if C.X.recovery(p):
        return classified(db,p,after_proof=True)['proof']
    required=set(classified(db,p)['required_parts']) if R.active(p) else None
    return P.assess(p,answers,failed,preview=True,required=required)


def advance_fields(db,p,grouped,busy,errors):
    """Investigation and proof use the same one-request admission as the source reads."""
    i=p['bound']['id']
    if busy:
        return
    if errors:
        db.execute("UPDATE docs SET state='held',detail=? WHERE id=?",(str(errors[0]),i))
        return
    following=next(((sid,stage) for sid in p['sections'] for stage in C.READS
                    if stage not in grouped.get(sid,{})),None)
    if I.active(p):
        I.check_source(p,grouped)
    if following and C.X.document_only(p):
        # Later subject-only assignments can never establish retention.
        for sid,sec in p['sections'].items():
            pair=grouped.get(sid,{})
            if sec['metadata'] and all(stage in pair for stage in C.READS):
                decisions=[[c for c in pair[t]['claims'] if c['field']=='decision'] for t in C.READS]
                if all(len(rows)==1 and rows[0]['value']=='exclude'
                       and I.cited(p,sec,t,pair[t],rows[0],{})[1] for t,rows in zip(C.READS,decisions)):
                    db.execute("UPDATE docs SET state='held',detail=? WHERE id=?",
                               ('Both readers excluded retention. Further work skipped.',i))
                    return
    gap=R.permanent_gap(p,grouped) if following and not I.active(p) else None
    if following and not gap:
        queue(db,p,*following,{})
        return
    result=C.resolve(p,grouped,preview=True)
    if I.active(p):
        if result['pending_resolution']:
            sid=result['pending_resolution'][0]
            queue(db,p,sid,'adjudicate',result['questions'][sid])
            return
        if result['proof'].get('pending'):
            queue(db,p,result['proof']['pending'][0],'proof',{})
            return
    elif not result.get('blocked',True):
        for v in result['resolution_issues']:
            if v['outcome']=='requires_adjudication' and not v.get('options'):
                L.require('adjudicate' not in grouped[v['section']],'Already answered classification question')
                queue(db,p,v['section'],'adjudicate',{})
                return
        if result['pending_resolution']:
            queue(db,p,result['pending_resolution'][0],'adjudicate',{})
            return
        pending=(result['proof'] or {}).get('pending',[])
        if pending:
            queue(db,p,pending[0],'proof',{})
            return
    result=C.resolve(p,grouped)
    L.require(result,'Incomplete classification')
    db.execute("UPDATE docs SET state=?,detail=?,result=? WHERE id=?",
               (result['state'],result['label']['uncertainty'],L.encode(result),i))


def advance_document(db,i,seal):
    p=S.packet(db,i)
    grouped=defaultdict(dict)
    errors=[]
    busy=set()
    for r in db.execute("""SELECT r.*,j.state job_state FROM requests r LEFT JOIN jobs j ON r.job=j.id
                          WHERE doc=? AND seal=?""",(i,seal)):
        sid=r['section']
        if (r['job'] and r['job_state']!='received') or r['state'] in ('queued','submitted'):
            busy.add(sid)
        elif r['state']=='done':
            grouped[sid][r['stage']]=json.loads(r['answer'])
        else:
            errors.append((sid,r['stage'],r['error']))
    if R.active(p) or agent_source.active(p):
        if not busy and not errors:
            from . import worker_result
            for r in db.execute("SELECT * FROM requests WHERE doc=? AND seal=? AND state='done'",(i,seal)):
                parsed,_=worker_result.receipt(db,p,r)
                L.require(parsed==grouped[r['section']][r['stage']],'Worker answer changed')
        if agent_source.active(p):
            if errors:
                db.execute("UPDATE docs SET state='held',detail=? WHERE id=?",(errors[0][2],i))
            elif not busy:
                progress={}
                step,result=agent.replay(p,grouped,progress=progress,extend=True)
                if step:
                    queue(db,p,*step)
                    if progress:
                        db.execute("UPDATE docs SET detail=? WHERE id=?",(L.encode(progress),i))
                else:
                    db.execute("UPDATE docs SET state=?,detail=?,result=? WHERE id=?",
                               (result['state'],result['label']['uncertainty'],L.encode(result),i))
            return
        return advance_fields(db,p,grouped,busy,errors)
    separate=p.get('profile') in D.ROUTING
    failed_read=any(not separate or stage!='proof' for _,stage,_ in errors)
    if 'passage_plan' in p and not C.defer_text(p) and not p.get('selective'):
        answers={k:v['proof'] for k,v in grouped.items() if 'proof' in v}
        failed={sid for sid,stage,_ in errors if stage=='proof'}
        for group in p['passage_plan']['groups']:
            for phase in P.ROUNDS:
                sid=phase+'.'+group
                if sid in busy or sid in failed or sid in answers:
                    continue
                if P.targets(p,group,phase,answers):
                    queue(db,P.scope(p,sid,answers),sid,'proof',{})
                    busy.add(sid)
                    break
    first=grouped.get('document',{}).get('proof')
    if (first and 'verification' not in busy and 'verification' not in grouped
            and not any(sid=='verification' for sid,_,_ in errors)):
        scope=text_recovery.verify_scope(p,first)
        if scope:
            queue(db,scope,'verification','proof',{})
            busy.add('verification')
    if not failed_read:
        # A required proof depends only on the sealed excerpt map and original.
        # Queue it once, independently of metadata, topics and their eventual holds.
        if (not errors and not C.defer_text(p) and 'passage_plan' not in p and p.get('profile') in D.REVISED and p['proof_needed'] and 'document' not in busy
                and 'proof' not in grouped.get('document',{}) and not p['defects']
                and p['excerpts'] and (p['proof_images'] or p['original_text'])):
            queue(db,p,'document','proof',{})
            busy.add('document')
        for sid,section in p['sections'].items():
            if sid in busy:
                continue
            answers=grouped[sid]
            stages=('initial',) if p.get('classification_mode')=='primary' else C.READS
            stage=next((s for s in stages if s not in answers),None)
            if not stage and stages==C.READS and 'adjudicate' not in answers:
                if p.get('classification_mode') and any(
                        a.get('_rejected') or C.coverage(a,section,partial=True).keys()!=set(section['keys'])
                        for a in answers.values()):
                    continue
                if p.get('profile') and section['metadata']:
                    # Fold cross-section evidence once, after every blind read is durable.
                    if not all(set(C.READS)<=grouped[k].keys() for k in p['sections']):
                        continue
                    invalid=[]
                    signals=D.signals(p,grouped,invalid=invalid if p.get('classification_mode') else None)
                    if invalid:
                        continue
                    answers=dict(answers,_signals=signals)
                audit=[]
                if C.compare(p,answers,section,audit=audit)[1] or any(
                        w.get('state')=='for adjudication' for w in audit):
                    stage='adjudicate'
            if stage:
                queue(db,p,sid,stage,answers)
                busy.add(sid)
    if failed_read:
        db.execute("UPDATE requests SET state='error',error='Sibling failed before dispatch' "
                   "WHERE doc=? AND seal=? AND state='queued' AND (?=0 OR stage!='proof')",(i,seal,separate))
        if separate and busy.difference(p['sections']):
            return
        if db.execute("SELECT 1 FROM requests r JOIN jobs j ON j.id=r.job WHERE r.doc=? AND j.state!='received'",(i,)).fetchone():
            return
    elif busy:
        return
    if p.get('selective') and not errors:
        # Resolve the blind readings first. Only source passages needed by
        # retained claims can start text review or a later correction round.
        preview=C.resolve(p,grouped,preview=True)
        pending=(preview.get('proof') or {}).get('pending',[])
        if pending:
            answers={k:v['proof'] for k,v in grouped.items() if 'proof' in v}
            for sid in pending:
                queue(db,P.scope(p,sid,answers),sid,'proof',{})
            return
    result=C.resolve(p,grouped,failures=errors)
    if not result and not errors and 'passage_plan' not in p:
        queue(db,p,'document','proof',{})
        return
    L.require(result,'Missing resolution')
    db.execute("UPDATE docs SET state=?,detail=?,result=? WHERE id=?",
               (result['state'],result['label']['uncertainty'],L.encode(result),i))


def advance(db):
    for i,seal in db.execute("SELECT id,seal FROM docs WHERE state IN ('ready','waiting') ORDER BY id").fetchall():
        try:
            with db:
                advance_document(db,i,seal)
        except (ValueError,TypeError,KeyError,IndexError) as ex:
            with db:
                db.execute("UPDATE docs SET state='held',detail=? WHERE id=?",(str(ex)[:300],i))


def overload_receipt(raw,request_id):
    # A cancelled batch can return HTTP 503 per request while the outer
    # error is null. Never infer overload from the batch or a log message.
    response=raw.get('response')
    if not isinstance(response,dict) or response.get('status_code')!=503:
        return False
    body=response.get('body')
    return (raw.get('custom_id')==request_id and raw.get('error') is None
            and isinstance(body,dict) and set(body)=={'error'}
            and isinstance(body['error'],dict) and body['error'].get('code')=='server_is_overloaded')


def throttled(db, row):
    # Older jobs recorded some funding errors as rate limits. Require the
    # original rejection before placing any such job back in the queue.
    if row['error']!='rate limited before acceptance' or row['cost']!=0:
        return False
    detail=db.execute('SELECT detail FROM jobs WHERE id=?',(row['job'],)).fetchone()[0]
    if mode(db)!='batch':
        detail=json.loads(detail or '{}').get('last_error',{}).get('error')
    return any(detail==str(RemoteError(429,code)) for code in THROTTLES)


def retry_unexecuted(db):
    # Only explicit failures, once. Polling or a local timeout cannot authorize a replay.
    rows=db.execute("""SELECT r.* FROM requests r JOIN jobs j ON r.job=j.id
         JOIN docs d ON d.id=r.doc AND d.seal=r.seal WHERE j.state='received' AND r.state='error'
         AND retries=0 AND r.answer IS NULL AND d.state IN ('waiting','held')""").fetchall()
    for r in rows:
        raw=json.loads(r['response'] or '{}')
        error=raw.get('error')
        expired=isinstance(error,dict) and error.get('code')=='batch_expired' and not raw.get('response')
        overloaded=overload_receipt(raw,r['id'])
        if not (overloaded or expired or throttled(db,r)) or r['error']=='Ambiguous batch output':
            continue
        with db:
            prior=pricing.committed(db,r,mode(db)) if r['cost'] is None else r['cost']
            reason='HTTP 503 server_is_overloaded' if overloaded else r['error']
            db.execute("INSERT INTO retries VALUES(?,?,?,?,?)",(r['id'],r['job'],prior,r['response'],reason))
            monitor.log(db,'retry queued',[r['doc'],r['section'],r['stage'],reason])
            db.execute("""UPDATE requests SET state='queued',job=NULL,response=NULL,cost=NULL,
                          retries=1,error=NULL WHERE id=?""",(r['id'],))
            # A sibling may have been queued but never sent when the error arrived.
            db.execute("""UPDATE requests SET state='queued',error=NULL WHERE doc=? AND seal=?
                          AND job IS NULL AND state='error' AND error='Sibling failed before dispatch'""",
                       (r['doc'],r['seal']))
            db.execute("UPDATE docs SET state='waiting',detail='Transport retry',result=NULL WHERE id=?",(r['doc'],))


def preflight(p,config,api=None,transport='batch',*,legacy=False):
    """Count planned source readings and proof before any approved inference."""
    L.require(not p.get('selective'),'Selective reviews count only the next required request')
    limits={}
    total=inputs=planned=typical=0
    def add(sid,stage,packet=p):
        nonlocal total,inputs,planned,typical
        body=C.body(packet,stage,{},config,'s0001' if stage=='proof' else sid,render=api is not None,legacy=legacy)
        n=api.count(body) if api else estimate(body)
        L.require(type(n) is int and 0<n<=272000,'Input count unavailable or too large')
        model=body['model']
        out=body['max_output_tokens']
        charge=reserve(model,n,out,transport)
        limits[sid+'/'+stage]=[n,charge,E.digest(body)]
        total+=charge
        inputs+=n
        planned+=cost(model,n,out,mode=transport)
        typical+=cost(model,n,600 if stage in C.READS else 200,mode=transport)
        return n
    if p.get('classification_mode'):
        L.require(config==models(),'New candidates require Sol Low')
    else:
        L.require(not (p['proof_needed'] and p['defects']),'No bounded route to text proof')
    L.require(not p['coverage']['sampled'] and not p['coverage'].get('missing_visual') and
              not p['coverage'].get('omitted_passages'),'Incomplete evidence')
    assigned=[k for s in p['sections'].values() for k in s['keys']]
    L.require(sorted(assigned)==sorted(p['atoms']),'Missing or repeated structural unit')
    for sid in p['sections']:
        if p.get('classification_mode')=='primary':
            add(sid,'initial')
            continue
        n=max(add(sid,s) for s in C.READS)
        # Actual targeted disputes must fit this bound. Never spend past it.
        cap=n+10000
        charge=reserve(config['adjudicate'][0],cap,C.output_limit(p,'adjudicate'),transport)
        limits[sid+'/adjudicate']=[cap,charge,None]
        total+=charge
    if 'passage_plan' in p and not C.defer_text(p):
        for group in p['passage_plan']['groups']:
            sid='proof.'+group
            scope=P.scope(p,sid,{})
            n=add(sid,'proof',scope)
            for phase in P.ROUNDS[1:]:
                # The last bounded check can carry both disputed transcriptions.
                extra=2*C.output_limit(scope,'proof') if p.get('classification_mode') and phase=='confirm' else 0
                cap=min(n+256+extra,272000)
                charge=reserve(config['proof'][0],cap,C.output_limit(scope,'proof'),transport)
                limits[phase+'.'+group+'/proof']=[cap,charge,None]
                total+=charge
    elif p['proof_needed'] and not p['defects'] and not C.defer_text(p):
        n=add('document','proof')
        if 'text_recovery' in p and p['format']=='.pdf' and p['excerpts'].keys()-p['text_recovery']['local'].keys():
            # Only one further blind reading of failed pages. Count its actual inputs
            # after the first proof and before dispatch, inside this reservation.
            cap=min(n+256,272000)
            charge=reserve(config['proof'][0],cap,C.output_limit(p,'proof'),transport)
            limits['verification/proof']=[cap,charge,None]
            total+=charge
    return dict(ceiling=total,limits=limits,inputs=inputs,maximum_without_disputes=planned,
                illustrative_without_disputes=typical)


def planned_spend(db):
    """Outstanding stage caps are reserved only for admitted, unfinished documents."""
    total=spent(db)
    for i,raw in db.execute("""SELECT doc,limits FROM allocations JOIN docs ON id=doc
                               WHERE state IN ('ready','waiting')"""):
        pending=json.loads(raw)
        for sid,stage in db.execute('SELECT section,stage FROM requests WHERE doc=? AND job IS NOT NULL',(i,)):
            pending.pop(sid+'/'+stage,None)
        total+=sum(x[1] for x in pending.values())
    return total


def validate_upload(db,job):
    L.require(S.setting(db,'contract')==C.REVISION and S.setting(db,'prices')==prices(db)
              and planned_spend(db)<=S.setting(db,'limit'),'Upload no longer authorized')
    for r in db.execute('SELECT * FROM requests WHERE job=?',(job,)):
        body=message(db,r['doc'],r['stage'],r['section'])
        L.require(identity(db,r['doc'],r['stage'],body,r['section'])==r['id'],'Request identity changed')


def dispatch(db,api,verify=recheck,*,one=False,admit=None):
    L.require(S.setting(db,'codex_from') is None,'Review continued with signed-in Codex')
    L.running()
    budget=S.setting(db,'limit')
    if admit:
        L.require(one and mode(db) in ('standard','8h') and (S.setting(db,'config')==models()
                  or catalogue_config(S.setting(db,'config')))
                  and not S.setting(db,'recovery') and not db.execute('SELECT 1 FROM allocations').fetchone()
                  and db.execute('SELECT count(*) FROM docs').fetchone()[0]==1
                  and not db.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone()
                  and not db.execute("SELECT 1 FROM requests WHERE job IS NOT NULL AND cost IS NULL").fetchone(),
                  'Unresolved or incompatible Desk work')
    L.require((admit or budget) and S.setting(db,'prices')==prices(db) and
              S.setting(db,'contract')==C.REVISION,'Missing approval or stale contract')
    if S.setting(db,'paused'):
        return
    if S.setting(db,'recovery'):
        from . import recovery
        return recovery.dispatch(db,api,verify)
    groups=defaultdict(list)
    sizes=defaultdict(int)
    remaining=defaultdict(lambda:272000 if admit else S.setting(db,'queue_limit'))
    for m,n in db.execute("""SELECT model,sum(counted) FROM requests JOIN jobs ON jobs.id=job
                             WHERE jobs.state!='received' GROUP BY model"""):
        remaining[m]-=n
    docs=db.execute("""SELECT d.id,sum(r.estimate) est FROM docs d JOIN requests r ON d.id=r.doc AND d.seal=r.seal
                       WHERE d.state='waiting' AND r.state='queued' GROUP BY d.id ORDER BY est,d.id""").fetchall()
    for i,_ in docs:
        if S.setting(db,'paused'):
            break
        L.running()
        try:
            p=S.packet(db,i)
            verify(p)
            L.require(not p.get('selective') or admit,'Missing shared batch reservation')
            config=S.setting(db,'config')
            if admit:
                L.require(config==review_models(p),'Classification model changed')
            saved=db.execute('SELECT limits FROM allocations WHERE doc=?',(i,)).fetchone()
            if admit:
                limits=None
            elif not saved:
                available=budget-planned_spend(db)
                if preflight(p,config,transport=mode(db))['ceiling']>available:
                    with db:
                        db.execute("UPDATE docs SET detail='Budget insufficient for whole document' WHERE id=?",(i,))
                    continue
                plan=preflight(p,config,api,mode(db))
                if plan['ceiling']>available:
                    with db:
                        db.execute("UPDATE docs SET detail='Counted total exceeds budget' WHERE id=?",(i,))
                    continue
                limits=plan['limits']
                L.require(max(v[0] for v in limits.values() if v[2])
                          <=S.setting(db,'queue_limit'),'Request exceeds available queue allowance')
                with db:
                    db.execute("INSERT INTO allocations VALUES(?,?,?)",(i,plan['ceiling'],L.encode(limits)))
            else:
                limits=json.loads(saved[0])
            if not admit and planned_spend(db)>budget:
                with db:
                    db.execute("UPDATE docs SET detail='Budget insufficient for retry' WHERE id=?",(i,))
                continue
            rows=db.execute("""SELECT r.* FROM requests r JOIN docs d ON r.doc=d.id AND d.seal=r.seal
                              WHERE doc=? AND r.state='queued' ORDER BY r.section""",(i,)).fetchall()
            staged=[]
            for r in rows:
                stage,sid,m=r['stage'],r['section'],r['model']
                body=message(db,i,stage,sid)
                L.require(identity(db,i,stage,body,sid)==r['id'],'Request identity changed')
                cap,charge,sha=(272000,None,None) if admit else limits[sid+'/'+stage]
                if remaining[m]<cap and sha:
                    continue
                actual=message(db,i,stage,sid,render=True)
                if sha:
                    L.require(E.digest(actual)==sha,'Counted request changed')
                    n=cap
                else:
                    n=api.count(actual)
                L.require(type(n) is int and 0<n<=min(cap,272000) and
                          m==actual['model'] and r['output_limit']==actual['max_output_tokens'],
                          'Invalid counted request')
                short=agent_source.ordered(p) and pricing.explicit_short_write(actual)
                maximum=reserve(m,n,r['output_limit'],mode(db),short_write=short)
                if not admit:
                    L.require(n<=S.setting(db,'queue_limit') and maximum<=charge,'Dispute exceeds reserved scope')
                if remaining[m]<n:
                    continue
                line=L.encode(dict(custom_id=r['id'],method='POST',url='/v1/responses',body=actual)).encode()+b'\n'
                L.require(len(line)<MAX_BYTES and b'"image_url":"offline:' not in line,'Invalid upload')
                if admit:
                    api.check()
                    budget=spent(db)+maximum
                    admit(budget)
                with db:
                    if admit:
                        S.setting(db,'limit',budget)
                        S.setting(db,'stall_minutes',monitor.DEFAULT_MINUTES)
                    db.execute('UPDATE requests SET counted=? WHERE id=?',(n,r['id']))
                remaining[m]-=n
                staged.append(((m,stage,config[stage][1]),(r['id'],line)))
                if one:
                    break
        except (ValueError,OSError,KeyError,RemoteError) as e:
            if one:
                raise
            if isinstance(e,(RemoteError,OSError)) and getattr(e,'status',None) not in (400,413,422):
                with db:
                    S.event(db,'preflight interrupted',[i,str(e)[:200]])
                    if getattr(e,'status',None) in (401,402,403,429):
                        S.setting(db,'paused',True)
                if S.setting(db,'paused'):
                    raise
                continue
            with db:
                db.execute("UPDATE requests SET state='error',error=? WHERE doc=? AND state='queued'",
                           (str(e)[:300],i))
            continue
        for group,row in staged:
            if mode(db)!='batch':
                if S.setting(db,'paused'):
                    break
                responses.send(db,api,row[0],json.loads(row[1])['body'],verify)
                if one and admit and getattr(api,'fallback',False) and S.setting(db,'paused'):
                    # Let the Desk settle a definite pre-acceptance refusal before
                    # advance() turns a provider problem into a document failure.
                    return
                if S.setting(db,'opening'):
                    saved=db.execute('SELECT state,cost, response FROM requests WHERE id=?',(row[0],)).fetchone()
                    L.require(saved['state']=='done' and saved['cost'] is not None
                              and json.loads(saved['response'])['response']['body']['reasoning']['effort']=='low',
                              'Unresolved comparison receipt or changed effort. Stop without retry.')
                continue
            if sizes[group]+len(row[1])>MAX_BYTES or len(groups[group])>=50000:
                send(db,api,groups[group],verify)
                groups[group]=[]
                sizes[group]=0
            groups[group].append(row)
            sizes[group]+=len(row[1])
    for chunk in groups.values():
        if chunk:
            send(db,api,chunk,verify)
    advance(db)
