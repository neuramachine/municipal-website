"""Read-only replay of the two Low ledgers and one isolated warning-impact receipt."""
from collections import Counter
from contextlib import closing
import json
import sqlite3

import ledger as L
from . import comparison as X, contract as C, document as D, store as S, workflow as W

ROOT=S.ROOT/'hold-routing'
DB=ROOT/'impact.sqlite3'
CAP=40_000_000
OPENING=S.ROOT/'sol-trial/low.sqlite3'
REMAINING=X.REMAINING_ROOT/'standard.sqlite3'
HASHES={OPENING:'5ba5c3360884337a35a3ece1aa538bac7014da104aedd2999ef6880dc4e4a8f7',
        REMAINING:'a18e38cf86278d3d912a1cd527f3553784a7d15d575689a75e4a9d52e9b1765a'}


def cases():
    """No assessment, expected answer or reference labels in the inference path."""
    for path,digest in HASHES.items():
        L.require(L.digest(path)==digest,'Changed Low ledger')
    for fresh in X.packets(profile=D.ROUTED):
        i=fresh['bound']['id']
        path=REMAINING if i in X.REMAINING else OPENING
        with closing(L.connect(path,'ro')) as db:
            p=S.packet(db,i)
            L.require(W.mode(db)=='standard' and S.setting(db,'config')==W.models()
                      and p['bound']==fresh['bound'] and L.digest(L.original(W.E.origin(i)[0]))==p['bound']['sha'],
                      'Source or reader changed')
            saved=json.loads(db.execute('SELECT result FROM docs WHERE id=?',(i,)).fetchone()[0])
            answers={}
            for r in db.execute('SELECT * FROM requests WHERE doc=?',(i,)):
                L.require(r['state']=='done' and r['answer'] and r['cost'] is not None,'Missing receipt')
                answers.setdefault(r['section'],{})[r['stage']]=json.loads(r['answer'])
            old=C.resolve(p,answers)
            L.require(all(old[k]==saved[k] for k in ('state','issues','disputed','audit','coverage','proof'))
                      and {k:{f:v for f,v in c.items() if f!='supporting_rows'} for k,c in old['claims'].items()}
                      ==saved['claims'],'Historical replay differs')
            if p['profile']==D.VERIFIED:
                L.require(dict(p,profile=D.ROUTED,sections={k:dict(s,scope=D.ROUTED)
                          for k,s in p['sections'].items()})==fresh,'Assignments changed')
                for sid in p['sections']:
                    for stage in C.READS:
                        L.require(C.body(p,stage,{},W.models(),sid)==C.body(fresh,stage,{},W.models(),sid),
                                  'Reader input changed')
                p=fresh
            yield p,answers,old,path


def target():
    # This one-time bridge is limited to the approved saved warning set. It is
    # separate from the rules for deciding warning impact on any future document.
    p,g,old,_=next(row for row in cases() if row[0]['bound']['id']==32334)
    sid='s0001'
    L.require(list(p['sections'])==[sid] and p['profile']==D.ROUTED and not p['images']
              and old['state']=='held' and not p['proof_needed'],'Unexpected supplemental scope')
    body=C.body(p,'adjudicate',g[sid],W.models(),sid,impact_only=True)
    keys=body['text']['format']['schema']['properties'].keys()
    L.require(keys=={'initial_0','initial_1','independent_0'} and
              not json.loads(body['input'][0]['content'][0]['text'])['choices'],'Unexpected question')
    return p,sid,g[sid],body


def submit(api):
    """One freshly counted request. Never reopen an intent for resubmission."""
    L.running()
    p,sid,answers,body=target()
    i=p['bound']['id']
    L.require(W.pricing.INDIVIDUAL['standard']==(2000,10000,100) and
              (body['model'],body['reasoning']['effort'])==('gpt-6.2-sol','low'),'Review tariff or model')
    ROOT.mkdir(mode=0o700,exist_ok=False)
    DB.touch(mode=0o600,exist_ok=False)
    with closing(S.init(sqlite3.connect(DB))) as db:
        with db:
            db.execute("INSERT INTO docs VALUES(?,?,?,'locked',NULL,NULL)",(i,C.digest(p),L.encode(p)))
            S.setting(db,'impact_inputs',answers)
        W.plan(db,W.models(),'standard')
        W.authorize(db,CAP)
        L.require(W.message(db,i,'impact',sid,render=True)==body,'Changed input')
        count=api.count(body)
        limit=body['max_output_tokens']
        L.require(type(count) is int and 0<count<=272000 and
                  W.reserve(body['model'],count,limit,'standard')<=CAP,'Impact count exceeds ceiling')
        rid=W.identity(db,i,'impact',body,sid)
        with db:
            db.execute("""INSERT INTO requests(id,doc,stage,model,estimate,output_limit,counted,state,section,seal)
                       VALUES(?,?,'impact',?,?,?,?,'queued',?,?)""",
                       (rid,i,body['model'],W.estimate(body),limit,count,sid,C.digest(p)))
        W.responses.send(db,api,rid,body,W.recheck)


def receipt():
    p,sid,answers,body=target()
    i=p['bound']['id']
    with closing(L.connect(DB,'ro')) as db:
        r,=db.execute('SELECT * FROM requests')
        j,=db.execute('SELECT * FROM jobs')
        L.require(S.packet(db,i)==p and S.setting(db,'impact_inputs')==answers and W.mode(db)=='standard'
                  and r['doc']==i and r['section']==sid and r['stage']=='impact' and r['retries']==0
                  and r['id']==W.identity(db,i,'impact',body,sid) and r['job']==j['id']
                  and S.setting(db,'limit')==CAP and W.spent(db)<=CAP,'Changed impact receipt')
        L.require(j['state']=='received' and r['state']=='done' and r['cost'] is not None,
                  'Incomplete impact receipt. Retain hold and inspect the original attempt.')
        raw=json.loads(r['response'])['response']['body']
        answer=json.loads(r['answer'])
        C.check(answer,body['text']['format']['schema'])
        reservation=W.reserve(r['model'],r['counted'],r['output_limit'],'standard')
        L.require(raw['status']=='completed' and raw['id']==j['remote'] and raw['reasoning']['effort']=='low'
                  and raw['model']==r['model']==body['model'] and r['output_limit']==body['max_output_tokens']
                  and r['cost']<=reservation<=CAP
                  and raw['metadata']==dict(desk_candidate=j['id'],request=r['id']) and not raw['background']
                  and raw['instructions']==body['instructions'] and raw['max_output_tokens']==r['output_limit']
                  and W.usage(body['model'],raw,'standard')==r['cost']
                  and [json.loads(c['text']) for m in raw['output'] if m['type']=='message'
                       for c in m['content'] if c['type']=='output_text']==[answer],'Unbound impact response')
        return dict(ledger=str(DB),id=i,section=sid,request=r['id'],response=j['remote'],model=raw['model'],
                    mode='standard',effort='low',status=raw['status'],counted=r['counted'],usage=raw['usage'],
                    cost_nanousd=r['cost'],cap_nanousd=CAP,details=json.loads(j['detail']),answer=answer,
                    reservation_nanousd=reservation)


def replay():
    extra=receipt()
    docs=[]
    for p,answers,old,path in cases():
        i=p['bound']['id']
        if i==extra['id']:
            sid=extra['section']
            a=answers[sid]
            prior=a['adjudicate']
            supplement=extra['answer']
            L.require(all(prior[k]['choice']=='unresolved' for k in prior.keys() & supplement.keys()),
                      'Cannot change a completed verdict')
            answers=dict(answers,**{sid:dict(a,adjudicate={**prior,**supplement})})
        result=C.resolve(p,answers)
        L.require(all(result[k]==old[k] for k in ('claims','disputed','coverage','proof','date_context'))
                  and not result['merge_authorized'] and not result['decision_extraction_authorized'],
                  'Changed judgment or approval')
        folder=path.parent/str(i)
        docs.append(dict(id=i,city=p['bound']['city'],profile=p['profile'],ledger=str(path),
                         saved_result=str(folder/('low.json' if path==OPENING else 'pipeline.json')),
                         previous_assessment=str(folder/'assessment.json'),
                         original=str(L.original(W.E.origin(i)[0])),old_state=old['state'],
                         previous_issues=old['issues'],previous_warnings={sid:[w for w in notes if 'id' in w]
                             for sid,notes in old['audit'].items()},result=result))
    return dict(documents=docs,impact=extra,deferred=[27125],human_review=False,
                before=dict(Counter(d['old_state'] for d in docs)),
                after=dict(Counter(d['result']['state'] for d in docs)),
                unchanged=['claims','disputed','coverage','proof','date_context'],
                note='Document-2 results retain their historical reader and proof timing. No new scores.',
                previous_results=[str(path.parent/'results.json') for path in HASHES],
                original_ledger_hashes={str(path):v for path,v in HASHES.items()})
