"""Single failed attempt allowlist. The frozen sample is never opened for writing."""
from contextlib import closing
import json
import secrets

import ledger as L
from . import contract as C, pricing, replay, store as S, workflow as W

TARGET=(32453,'s0003','adjudicate')
FAILED='cd_aa2c5773a0dac2773dc7605249456282b380eb2ff3df785c'
FROZEN='6684d4f7aedac78366d7e8a8e29ad94e80110e8e59f280f4f944fb00a3938c7d'
CAP=30_000_000


def original():
    path=S.ROOT/'holdout.sqlite3'
    L.require(L.digest(path)==FROZEN,'Frozen holdout changed')
    with closing(L.connect(path,'ro')) as src:
        i,sid,stage=TARGET
        L.require(S.setting(src,'contract')=='claims-2' and S.setting(src,'config')==W.models(),
                  'Unexpected source contract')
        p=S.packet(src,i)
        rows=src.execute('SELECT * FROM requests WHERE doc=? AND job IS NOT NULL',(i,)).fetchall()
        answers,errors=replay.saved(src,p,rows)
        L.require(len(errors)==1 and errors[0]['section']==sid and errors[0]['stage']==stage
                  and errors[0]['prior_retries']==0 and set(answers[sid])==set(C.READS)
                  and any(r['id']==FAILED and r['section']==sid and r['stage']==stage for r in rows)
                  and not src.execute('SELECT 1 FROM retries WHERE id=?',(FAILED,)).fetchone(),
                  'No eligible failed adjudication')
        return p,answers[sid]


def body(p,answers,render=False):
    return C.body(p,'adjudicate',answers,W.models(),TARGET[1],render=render,historical_reads=True)


def prepare(db):
    p,answers=original()
    W.recheck(p)
    i,sid,stage=TARGET
    request=body(p,answers)
    rendered=body(p,answers,True)
    estimate=W.estimate(request)
    audit=[]
    _,_,issues=C.compare(p,answers,p['sections'][sid],replay=True,audit=audit)
    plan=dict(failed=FAILED,holdout_sha256=FROZEN,readings_sha256=C.digest(answers),
              rendered_sha256=C.digest(rendered),target=list(TARGET),cap_nanousd=CAP,
              estimated_input=estimate,estimated_reserve_nanousd=pricing.reserve(
                  request['model'],estimate,request['max_output_tokens'],'8h'),
              issues=issues,audit=audit,merge_authorized=False)
    if S.setting(db,'recovery'):
        L.require(S.setting(db,'recovery')==plan,'Recovery binding changed')
        validate(db)
        return
    with db:
        for table in ('config','docs','requests','jobs','allocations','retries','files'):
            L.require(not db.execute('SELECT 1 FROM '+table).fetchone(),'Recovery requires empty workspace')
        for key,value in dict(config=W.models(),mode='8h',contract=C.REVISION,prices=pricing.tariff('8h'),
                              pilot=secrets.token_hex(12),recovery=plan).items():
            S.setting(db,key,value)
        db.execute("INSERT INTO docs VALUES(?,?,?,'held','Isolated adjudication only',NULL)",
                   (i,C.digest(p),L.encode(p)))
        rid=W.identity(db,i,stage,request,sid)
        db.execute("""INSERT INTO requests(id,doc,section,stage,seal,model,output_limit,estimate,state)
                      VALUES(?,?,?,?,?,?,?,?,'queued')""",
                   (rid,i,sid,stage,C.digest(p),request['model'],request['max_output_tokens'],estimate))
        S.event(db,'recovery prepared',[FAILED,rid])


def validate(db):
    rows=db.execute('SELECT * FROM requests').fetchall()
    plan=S.setting(db,'recovery')
    L.require(len(rows)==1 and plan and plan['failed']==FAILED and W.mode(db)=='8h'
              and S.setting(db,'config')==W.models() and S.setting(db,'contract')==C.REVISION
              and S.setting(db,'prices')==json.loads(L.encode(pricing.tariff('8h')))
              and [tuple(r) for r in db.execute('SELECT id,state,result FROM docs')]==[(TARGET[0],'held',None)],
              'Invalid recovery scope')
    r=rows[0]
    L.require((r['doc'],r['section'],r['stage'])==TARGET and r['model']=='gpt-6.2-sol'
              and r['output_limit']==C.LIMIT['adjudicate'] and r['retries']==0,
              'Unexpected recovery request')
    return r


def message(db,i,stage,sid,render):
    L.require((i,sid,stage)==TARGET,'Outside recovery scope')
    p,answers=original()
    plan=S.setting(db,'recovery')
    L.require(S.packet(db,i)==p and C.digest(answers)==plan['readings_sha256'],'Changed evidence')
    request=body(p,answers,render)
    if render:
        L.require(C.digest(request)==plan['rendered_sha256'],'Changed rendered input')
    return request


def dispatch(db,api,verify):
    r=validate(db)
    if r['state']!='queued' or S.setting(db,'paused'):
        return
    i,sid,stage=TARGET
    request=message(db,i,stage,sid,False)
    L.require(r['id']==W.identity(db,i,stage,request,sid) and r['seal']==C.digest(S.packet(db,i))
              and not r['job'] and r['answer'] is None and r['response'] is None
              and not db.execute('SELECT 1 FROM jobs').fetchone()
              and 0<(S.setting(db,'limit') or 0)<=CAP,'Recovery already attempted or unauthorized')
    verify(S.packet(db,i))
    actual=message(db,i,stage,sid,True)
    W.responses.send(db,api,r['id'],actual,verify)


def fresh_count(db,api,rid,actual):
    # Gate at the last shared send boundary, including after a restart.
    r=validate(db)
    plan=S.setting(db,'recovery')
    L.require(rid==r['id'] and r['state']=='queued' and not r['job']
              and not db.execute('SELECT 1 FROM jobs').fetchone()
              and not S.setting(db,'paused') and 0<(S.setting(db,'limit') or 0)<=CAP
              and C.digest(actual)==plan['rendered_sha256'],'Invalid recovery submission')
    n=api.count(actual)
    L.require(C.digest(actual)==plan['rendered_sha256'],'Input changed during count')
    L.require(type(n) is int and 0<n<=min(272000,S.setting(db,'queue_limit')),'Invalid fresh count')
    charge=pricing.reserve(r['model'],n,r['output_limit'],'8h')
    with db:
        S.event(db,'fresh recovery count',[r['id'],n,charge,C.digest(actual)])
    L.require(charge<=S.setting(db,'limit'),'Fresh count exceeds recovery budget')
    with db:
        db.execute('UPDATE requests SET counted=? WHERE id=?',(n,r['id']))
