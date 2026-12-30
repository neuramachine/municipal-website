"""Single-use Standard proof of the failed Word paragraph. No classification or retries."""
from contextlib import closing
import json
import sqlite3
import ledger as L
from . import contract as C, fidelity_review as F, store as S, workflow as W

PLAN=F.ROOT/'results.json'
PLAN_HASH='f410ccc736cef18686d0be366b0382374f83c0b382af9a237f8ef7acd7925a91'
DB=F.ROOT/'proof.sqlite3'
CAP=20_000_000
DOC=30445


def target():
    L.require(L.digest(PLAN)==PLAN_HASH,'Changed paragraph plan')
    saved=next(d for d in L.read(PLAN)['documents'] if d['id']==DOC)
    plan=saved['single_proof_plan']
    _,p,_,prior,_=next(v for v in F.cases() if v[1]['bound']['id']==DOC)
    L.require(saved['sha']==p['bound']['sha'] and saved['prior_proof']==prior['proof'],'Changed prior proof')
    scoped=F.failed_paragraph(p,prior)
    body=C.body(scoped,'proof',{},W.models(),render=True)
    L.require(list(scoped['excerpts'])==plan['excerpts']==['1']
              and list(scoped['proof_images'])==plan['images']==['p1.image']
              and C.digest(body)==plan['body_sha256'] and body['model']=='gpt-6.2-sol'
              and body['reasoning']['effort']=='low' and body['max_output_tokens']==160
              and W.pricing.INDIVIDUAL['standard']==(2000,10000,100),'Unexpected scope or tariff')
    return scoped,body,saved


def reservation(body,n):
    L.require(type(n) is int and 0<n<=272000,'Invalid paragraph input count')
    amount=W.reserve(body['model'],n,body['max_output_tokens'],'standard')
    L.require(amount<=CAP,'Paragraph exceeds $0.02 ceiling')
    return amount


def submit(api):
    """A durable exclusive file prevents a second POST even after an interrupted reply."""
    L.running()
    p,body,_=target()
    DB.touch(mode=0o600,exist_ok=False)
    with closing(S.init(sqlite3.connect(DB))) as db:
        W.plan(db,W.models(),'standard')
        W.authorize(db,CAP)
        with db:
            db.execute("INSERT INTO docs VALUES(?,?,?,'locked',NULL,NULL)",(DOC,C.digest(p),L.encode(p)))
            W.queue(db,p,'document','proof',{})
            db.execute("UPDATE docs SET state='locked' WHERE id=?",(DOC,))
        row,=db.execute('SELECT * FROM requests')
        rid=W.identity(db,DOC,'proof',body,'document')
        L.require(row['id']==rid and W.message(db,DOC,'proof','document',render=True)==body,
                  'Wrong paragraph request')
        n=api.count(body)
        amount=reservation(body,n)
        L.require(W.message(db,DOC,'proof','document',render=True)==body,'Counted input changed')
        with db:
            db.execute('UPDATE requests SET counted=? WHERE id=?',(n,rid))
            S.event(db,'paragraph count',dict(request=rid,input=n,reserved=amount))
        W.responses.send(db,api,rid,body,W.recheck)


def receipt():
    p,body,saved=target()
    with closing(L.connect(DB,'ro')) as db:
        r,=db.execute('SELECT * FROM requests')
        j,=db.execute('SELECT * FROM jobs')
        d,=db.execute('SELECT * FROM docs')
        L.require(d['state']=='locked' and d['result'] is None and S.packet(db,DOC)==p
                  and r['doc']==DOC and r['section']=='document' and r['stage']=='proof'
                  and r['seal']==d['seal'] and r['id']==W.identity(db,DOC,'proof',body,'document')
                  and r['job']==j['id'] and r['retries']==0 and W.mode(db)=='standard'
                  and not db.execute('SELECT 1 FROM retries').fetchone()
                  and S.setting(db,'limit')==CAP,'Unexpected paragraph ledger')
        L.require(j['state']=='received' and r['state']=='done' and r['cost'] is not None,
                  'Incomplete proof. Reconcile the original attempt without resubmitting.')
        raw=json.loads(r['response'])['response']['body']
        answer=json.loads(r['answer'])
        C.check(answer,body['text']['format']['schema'])
        amount=reservation(body,r['counted'])
        L.require(raw['status']=='completed' and raw['id']==j['remote'] and raw['background'] is False
                  and raw['model']==r['model']==body['model'] and raw['reasoning']['effort']=='low'
                  and raw['metadata']==dict(desk_candidate=j['id'],request=r['id'])
                  and raw['instructions']==body['instructions'] and raw['max_output_tokens']==body['max_output_tokens']==r['output_limit']
                  and [json.loads(c['text']) for m in raw['output'] if m['type']=='message'
                       for c in m['content'] if c['type']=='output_text']==[answer]
                  and W.usage(r['model'],raw,'standard')==r['cost']==W.spent(db)<=amount,'Changed proof receipt')
        old=saved['prior_proof']['observations']
        return dict(id=DOC,sha=saved['sha'],original=saved['original'],plan=str(PLAN),ledger=str(DB),
                    input_sha256=C.digest(body),paragraph='1',source=p['word_evidence']['1'],
                    previous=old['1'],answer=answer['1'],unchanged_paragraphs=sorted(old.keys()-{'1'},key=int),
                    model=raw['model'],effort='low',mode='standard',request=r['id'],response=j['remote'],
                    status=raw['status'],details=json.loads(j['detail']),usage=raw['usage'],counted=r['counted'],
                    cost_nanousd=r['cost'],reservation_nanousd=amount,cap_nanousd=CAP,retries=0,
                    human_review=False,document_state=saved['previous_state'],merge_authorized=False,
                    publication_authorized=False,decision_extraction_authorized=False)
