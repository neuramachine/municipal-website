"""Signed-in App Server turns for Source Agent. Keep Codex receipts separate from API billing."""
from collections import Counter
import json

import agent_inputs
import codex_plan
import codex_review
import ledger as L
from . import agent, agent_source, contract as C, store as S, workflow as W


def usage(tokens):
    if isinstance(tokens,dict):
        a,b=tokens.get('inputTokens'),tokens.get('outputTokens')
        if type(a) is int and type(b) is int and a>0 and b>0:
            return dict(input=a,output=b)


def totals(db):
    stats=Counter()
    for row in db.execute("SELECT response,section,job,id FROM requests WHERE job IS NOT NULL"):
        if W.request_mode(db,row['section'])!='codex':
            L.require(not row['job'].startswith('codex_'),'Unexpected signed-in turn')
            continue
        L.require(row['job']=='codex_'+row['id'],'Invalid signed-in turn identity')
        stats['requests']+=1
        counts=usage(json.loads(row[0]).get('tokens')) if row[0] else None
        if counts:
            stats.update(counts)
        else:
            stats['unknown']+=1
    return stats


def receipt(p,row,job,body,actual):
    """Replay the exact role, original views, thread, answer and usage recorded for this request."""
    reply=json.loads(row['response'])
    detail=json.loads(job['detail'])
    counts=usage(reply['tokens'])
    rid=row['id']
    seal=C.digest(p)
    model,effort=W.request_choice(p,'codex',row['stage'],body)
    isolated = True if p.get('compact_review') else None
    L.require(detail.get('isolated_review') is isolated and reply.get('isolated_review') is isolated,
              'Changed signed-in review isolation')
    developer = True if p.get('compact_review',0)>=5 else None
    L.require(detail.get('developer_rules') is developer and reply.get('developer_rules') is developer,
              'Changed signed-in review instruction placement')
    L.require(p.get('agent_policy') in agent_source.SUBJECT_CHECKS and row['seal']==seal
              and job['id']=='codex_'+rid and reply['request']==rid and reply['provider']=='codex'
              and reply['thread']==detail['thread'] and reply['thread'] and reply['turn']==job['remote']
              and detail['response_sha256']==C.digest(reply)
              and detail['rendered_sha256']==reply['rendered_sha256']
              and (actual is None or C.digest(actual)==detail['rendered_sha256'])
              and reply['model']==body['model']==row['model']==model
              and reply['effort']==body['reasoning']['effort']==effort and reply['serviceTier']=='default'
              and counts and counts['input']==row['counted'] and row['cost'] is None
              and counts['output']<=row['output_limit']==body['max_output_tokens'],
              'Incomplete or changed signed-in Codex receipt')
    source=dict(request=rid,response=job['remote'],thread=reply['thread'],model=model,effort=effort,
                seal=seal,job=job['id'],mode='codex',cost=None,usage=counts,stage=row['stage'],
                response_sha256=L.sha(row['response'].encode()),rendered_sha256=detail['rendered_sha256'],
                images=sum(c['type']=='input_image' for c in body['input'][0]['content']))
    return agent.decode(reply['text'],p['agent_policy'],wire=body['text']['format']['schema']),source


def interrupted(db,p):
    """Recognize one sealed, unanswered turn after its private client has exited."""
    jobs=db.execute("SELECT * FROM jobs WHERE state!='received'").fetchall()
    if len(jobs)!=1 or jobs[0]['state']!='submitting' or jobs[0]['remote'] is not None:
        return False
    job=jobs[0]
    rows=db.execute("SELECT * FROM requests WHERE state!='done'").fetchall()
    if len(rows)!=1 or S.setting(db,'paused'):
        return False
    row=rows[0]
    i,sid,stage=p['bound']['id'],row['section'],row['stage']
    if (row['doc']!=i or row['state']!='submitted' or row['job']!=job['id']
            or job['id']!='codex_'+row['id'] or W.request_mode(db,sid)!='codex'
            or any(row[k] is not None for k in ('response','answer','error','cost','counted'))
            or row['seal']!=C.digest(p) or S.setting(db,'contract')!=C.REVISION
            or S.setting(db,'config')!=W.review_models(p)):
        return False
    detail=json.loads(job['detail'])
    if not isinstance(detail,dict) or not detail.get('thread'):
        return False
    plan=W.message(db,i,stage,sid)
    if row['id']!=W.identity(db,i,stage,plan,sid) or row['model']!=plan['model']:
        return False
    body=W.message(db,i,stage,sid,render=True)
    expected=dict(thread=detail['thread'],rendered_sha256=C.digest(body))
    if p.get('compact_review'):
        expected['isolated_review']=True
    if p.get('compact_review',0)>=5:
        expected['developer_rules']=True
    return detail==expected


def dispatch(db,control,p):
    """One fresh, tool-disabled thread per question. Never repeat an uncertain submission."""
    i=p['bound']['id']
    row=db.execute("SELECT * FROM requests WHERE doc=? AND state='queued' AND job IS NULL",(i,)).fetchone()
    L.require(row and W.request_mode(db,row['section'])=='codex' and S.setting(db,'config')==W.review_models(p)
              and S.setting(db,'contract')==C.REVISION and p.get('agent_policy') in agent_source.SUBJECT_CHECKS
              and not db.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone(),
              'Missing or incompatible Codex review')
    rid,stage,sid=row['id'],row['stage'],row['section']
    job='codex_'+rid
    plan=W.message(db,i,stage,sid)
    model,effort=W.request_choice(p,'codex',stage,plan)
    L.require(rid==W.identity(db,i,stage,plan,sid) and row['seal']==C.digest(p)
              and row['model']==plan['model']==model and plan['reasoning']['effort']==effort
              and row['output_limit']==plan['max_output_tokens'],'Changed Codex request')
    body=W.message(db,i,stage,sid,render=True)
    L.require(body['model']==model and body['reasoning']['effort']==effort,'Changed rendered Codex request')
    spec=dict(model=model,effort=effort,serviceTier='default')
    detail=dict(rendered_sha256=C.digest(body))
    if p.get('compact_review'):
        detail['isolated_review']=True
    if p.get('compact_review',0)>=5:
        detail['developer_rules']=True

    def record_intent(thread):
        L.running()
        W.recheck(p)
        detail['thread']=thread
        # Acquire the shared writer before marking the private request submitted.
        # A busy controller must leave a queued, provably unsent request. Commit
        # both records before turn/start, never hold either lock during inference.
        timeout=db.execute('PRAGMA busy_timeout').fetchone()[0]
        try:
            # Never queue other municipalities behind a locked private file.
            db.execute('PRAGMA busy_timeout=0')
            with control:
                L.require(control.execute("""UPDATE field_work SET calls=calls+1
                          WHERE item=? AND status='active'""",(i,)).rowcount==1,'Inactive Codex review')
                with db:
                    db.execute("INSERT INTO jobs(id,state,detail) VALUES(?,'submitting',?)",(job,L.encode(detail)))
                    L.require(db.execute("""UPDATE requests SET job=?,state='submitted'
                              WHERE id=? AND state='queued' AND job IS NULL""",(job,rid)).rowcount==1,
                              'Codex request already started')
        finally:
            db.execute(f'PRAGMA busy_timeout={timeout}')
        agent_inputs.capture(db,job,body)

    def check_running():
        # Finish a submitted turn even if Pause is clicked. The controller checks
        # for cancellation before dispatching the next question.
        if 'thread' not in detail:
            L.running()

    with codex_plan.session(check_running,review=True) as (client,cwd):
        codex_plan.signed_in(client)
        text,tokens=client.turn(cwd,spec,codex_review.turn_inputs(body,keep_detail=True),
                                rules=body['instructions'],schema=body['text']['format']['schema'],
                                before_turn=record_intent,raw=True,isolated=bool(p.get('compact_review')),
                                developer_rules=bool(detail.get('developer_rules')))
        turn=client.review_turn
    reply=dict(provider='codex',request=rid,turn=turn,tokens=tokens,text=text,**spec,**detail)
    detail['response_sha256']=C.digest(reply)
    counts=usage(tokens)
    parsed=agent.decode(text,p['agent_policy'],wire=body['text']['format']['schema'])
    error=None
    if not counts or not turn:
        error='Missing Codex turn or token usage. Check account activity before reconciliation.'
    elif counts['output']>row['output_limit']:
        error='Codex response exceeded the Source Agent output limit.'
    with db:
        db.execute("UPDATE jobs SET remote=?,detail=?,state='received' WHERE id=?",
                   (turn,L.encode(detail),job))
        db.execute("""UPDATE requests SET response=?,answer=?,counted=?,state=?,error=? WHERE id=?""",
                   (L.encode(reply),L.encode(parsed),(counts or {}).get('input'),
                    'error' if error else 'done',error,rid))
