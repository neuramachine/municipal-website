"""Read-only admission check for an isolated, finished Desk run.

No dispatch, budget, state transition, worker mutation or assessment input. A
reproducible template does not authenticate previously submitted image bytes.
"""
from contextlib import closing
import json
from pathlib import Path

import ledger as L
import process
from . import contract as C, evidence as E, store as S, workflow as W, worker_result as V


def transition(ledger,control,p,saved):
    b=p['bound']
    i=b['id']
    item,current=E.origin(i)
    work=control.execute('select * from field_work where item=?',(i,)).fetchone()
    L.require(work and work['status']=='held' and not work['held'] and work['sha']==b['sha']
              and work['revision']==b['revision'] and b['stage']=='processed' and b['step']=='initial'
              and current==dict(b,revision=b['revision']+1,stage='held',step='review_failed')
              and not item['owner'] and not item['doc'] and not item['receipt'] and b['published'],
              'Not the original classification hold transition')
    run=control.execute('select * from runs where id=?',(work['run'],)).fetchone()
    spec=json.loads(run['spec'])
    L.require(run['status']=='finished' and run['city']==b['city'] and spec['fieldReview']
              and spec['reviewBeforeMerge'] and [spec['classModel'],spec['classEffort']]==W.models()['initial'],
              'Not a finished Verified fields run')
    events=[(action,json.loads(info)) for action,info in ledger.execute(
        "select action,info from events where entity='item' and ref=? order by id",(i,))]
    detail=item['detail']
    steps=[json.loads(v) for v, in control.execute(
        "select detail from steps where run=? and lane='classify' and status='ok'",(work['run'],))]
    L.require([a for a,_ in events[-3:]]==['processed','extracted','held']
              and events[-3][1]['step']=='initial' and events[-2][1]['packet']==item['extraction']
              and events[-2][1]['receipt']==process.capture(ledger,item)
              and events[-1][1]==dict(step='review_failed',detail=detail)
              and work['message']==detail==saved['label']['uncertainty'][:500]
              and [step for step in steps if step.get('id')==i]==[
                  dict(id=i,stage='held',detail=detail,classified=False)]
              and ledger.execute("""select count(*) from issues where entity='item' and ref=? and
                 category='Field review' and message=? and resolved is null""",(i,detail)).fetchone()[0]==1
              and not ledger.execute("select 1 from merge_proposals where item=?",(i,)).fetchone(),
              'Changed or incomplete hold evidence')
    path=L.original(item)
    extracted=process.candidate(item)
    L.require(C.digest(extracted)==p['extraction']==b['saved'],'Extraction receipt changed')
    original=E.build(path,current,process.extract(path,item['media'],[]),extracted,selective=True,item=item)
    fresh=S.organize(original,path,'verify',selective=True,policy=S.resolution.POLICY)
    L.require(fresh==S.resolution.prepare(dict(p,bound=current,topic_policy=S.topics.POLICY)),
              'Changed assignment, rendering or extraction')
    return current,work


def inspect(root,i,pins):
    """Require externally pinned evidence and an isolated read-only copy."""
    root=Path(root).resolve()
    L.require(root.is_relative_to(S.ROOT) and root==L.STATE and L.ARCHIVE==root/'corpus.sqlite3',
              'Use an isolated evidence copy')
    paths=['runs.sqlite3','collection.sqlite3','corpus.sqlite3',f'field-reviews/{i}.sqlite3',
           'result.json','live-result.json']
    for name in paths:
        path=root/name
        L.require(path.resolve()==path and path.stat().st_nlink==1 and L.digest(path)==pins[name]
                  and not any(Path(str(path)+s).exists() for s in ('-wal','-journal')),'Unsealed input '+name)
    pre=L.read(root/'result.json')
    live=L.read(root/'live-result.json')
    with (closing(L.ledger('ro')) as ledger,closing(L.connect(root/'runs.sqlite3','ro')) as control,
          closing(L.connect(root/paths[3],'ro')) as db):
        p,groups,sources,saved=V.completed(db,i)
        b=p['bound']
        L.require(saved['state']=='held' and C.resolve(p,groups)==saved==live['document']['result']
                  and pre['publisher']==b['published'] and pre['item_id']==i
                  and C.digest(pre['capture'])==b['receipt'] and L.digest(pre['original'])==b['sha']
                  and pre['models']==W.models() and pre['transport']==W.mode(db)=='standard'
                  and S.setting(db,'prices')==json.loads(L.encode(W.pricing.tariff('standard')))
                  and not db.execute('select 1 from retries').fetchone(),'Changed terminal result or settings')
        bound,work=transition(ledger,control,p,saved)
        rows=db.execute('select * from requests order by rowid').fetchall()
        counts=W.pricing.totals(rows,'standard')
        L.require(len(rows)==len(sources)==work['calls']==db.execute('select count(*) from jobs').fetchone()[0]
                  and counts['cost']==work['spent']==W.spent(db)==live['budget']['spent']
                  and counts['input']==work['inputs'] and counts['output']==work['outputs']
                  and not counts['unknown'] and not live['budget']['held'] and not live['queued'],
                  'Unreconciled charges or attempts')
        prior={r['id']:r['rendered_sha256'] for r in pre['queued']}
        events=[(k,json.loads(v)) for k,v in db.execute('select kind,detail from events order by rowid')]
        authenticated={}
        receipts={}
        revised=dict(p,topic_policy=S.topics.POLICY)
        strict=S.resolution.prepare(revised)
        for row,entry in zip(rows,live['requests'],strict=True):
            sid,stage,rid,job=(row[k] for k in ('section','stage','id','job'))
            body=W.message(db,i,stage,sid)
            raw=json.loads(row['response'])['response']
            response=raw['body']
            detail=json.loads(db.execute('select detail from jobs where id=?',(job,)).fetchone()[0])
            L.require(row['seal']==C.digest(p) and W.identity(db,i,stage,body,sid)==rid
                and entry==dict(usage=W.pricing.from_line(row,'standard'),**{k:row[k] for k in
                        ('section','stage','state','id','error','counted','output_limit')})
                and entry['usage']['input']==row['counted'] and row['estimate']==W.estimate(body)
                and not row['retries'] and job=='individual_'+C.digest([S.setting(db,'pilot'),rid,0,'standard'])[:40]
                and response['store'] is False and not response['previous_response_id'] and not response['tools']
                and response['prompt_cache_options']==body['prompt_cache_options']
                and detail['last_request_id']==detail['create_request_id']==raw['request_id']
                and events.count(('response intent',[job,rid,'standard']))==1
                and events.count(('response linked',[job,response['id'],raw['request_id']]))==1,
                'Invalid submission binding '+rid)
            # Origin was independently authenticated at the new revision. This
            # view only renders original pixels, it never becomes a review packet.
            actual=V.rendered(dict(p,bound=bound),body)
            pixels={content['text']:C.digest(pic) for content,pic in zip(
                actual['input'][0]['content'],actual['input'][0]['content'][1:])
                if pic['type']=='input_image'}
            stamp=detail.get('rendered_sha256') or prior.get(rid)
            if stamp:
                L.require(C.digest(actual)==stamp,'Changed original rendering')
                authenticated.update(pixels)
            pair={k:groups[sid][k] for k in C.READS}
            if stage=='adjudicate' and p['sections'][sid]['metadata']:
                pair['_signals']=C.D.signals(p,groups)
            target=C.body(revised,stage,pair,W.models(),sid)
            receipts[sid+'/'+stage]=dict(sources[sid+'/'+stage],template=C.digest(body),
                reconstructed=C.digest(actual),images=pixels,rendered_receipt=stamp,
                revised_template=C.digest(target),exact=target==body,
                current_reader_match=(C.body(strict,stage,{},W.models(),sid)==body if stage in C.READS else None))
        L.require(set(prior)=={r['id'] for r in rows if r['stage']=='initial'},'Unmatched preflight')
        for v in receipts.values():
            v['unsealed_images']=sorted(k for k,d in v['images'].items() if authenticated.get(k)!=d)
            v['disposition']=('obsolete' if not v['exact'] else 'unsealed_images' if v['unsealed_images']
                              else 'historical_replay_only')
        # A finished run has no spending authority. Even an exact old judgment
        # cannot be transferred into a different pair of independent readings.
        return dict(revision=b['revision'],held_revision=bound['revision'],sha=b['sha'],packet=C.digest(p),
                    publisher=b['published'],extraction=p['extraction'],run=work['run'],cost=counts['cost'],
                    requests=receipts,live_authorization=False,admission='stopped',
                    missing_image_receipts=sorted({k for v in receipts.values() if v['exact']
                                                   for k in v['unsealed_images']}),
                    changed_readings=sorted(k for k,v in receipts.items() if v['current_reader_match'] is False))
