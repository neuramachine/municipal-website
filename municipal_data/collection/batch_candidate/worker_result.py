"""Read terminal worker output without scheduling, transmitting or grading anything."""
from collections import defaultdict
import json

import ledger as L
from . import contract as C, store as S, workflow as W, resolution as R


def rendered(p,body):
    """Rebuild the submitted bytes from a currently authenticated physical source."""
    # A shared source prefix has no images. Views stay in the private message.
    content=list(body['input'][-1]['content'])
    images={content[j-1]['text']:json.loads(part['image_url'][8:]) for j,part in
            enumerate(content) if part['type']=='input_image' and part['image_url'].startswith('offline:')}
    if not images:
        return body
    views=C.E.materialize(p,images,receipt=True)
    for j,part in enumerate(content):
        if part['type']=='input_image' and part['image_url'].startswith('offline:'):
            content[j]=dict(part,image_url='data:image/jpeg;base64,'+views[content[j-1]['text']])
    return dict(body,input=[*body['input'][:-1],dict(body['input'][-1],content=content)])


def receipt(db,p,row,*,verified_bound=None):
    """Verify the original provider response against the exact question used today."""
    i,sid,stage=row['doc'],row['section'],row['stage']
    rid,model=row['id'],row['model']
    mode=W.request_mode(db,sid)
    job=db.execute('select * from jobs where id=?',(row['job'],)).fetchone()
    L.require(job and job['state']=='received' and job['remote'] and row['response']
              and i==p['bound']['id']
              and (mode in W.pricing.MODES or mode=='codex'),'Missing completed worker receipt')
    body=W.message(db,i,stage,sid)
    expected,effort=W.request_choice(p,mode,stage,body)
    L.require(model==expected,'Unexpected worker model')
    origin=C.digest(p)
    agent=S.agent_source.active(p)
    if W.request_id(i,origin,sid,stage,body,mode)!=rid:
        L.require(not agent,'Agent request or source seal changed')
        # Reused receipts retain their actual ID and evidence seal. Only a local
        # policy addition may differ. Every byte of the question must still match.
        for seal,raw in db.execute('select seal,packet from revisions where doc=?',(i,)):
            if W.request_id(i,seal,sid,stage,body,mode)==rid and raw and L.sha(raw.encode())==seal:
                previous=json.loads(raw)
                compatible=dict(previous,classification_mode='verify',source_review=True)
                if p.get('selective') and stage!='proof':
                    compatible['selective']=True
                if S.topics.active(p) and stage!='proof':
                    compatible['topic_policy']=p['topic_policy']
                if previous.get('classification_mode','verify')=='verify' and compatible==p:
                    origin=seal
                    break
        else:
            raise ValueError('Worker request or evidence seal changed')
    if mode=='codex':
        from . import agent_codex
        actual=rendered(dict(p,bound=verified_bound),body) if verified_bound is not None else None
        return agent_codex.receipt(p,row,job,body,actual,db=db)
    line=json.loads(row['response'])
    result=line['response']['body']
    detail=json.loads(job['detail'])
    if detail.get('cache_write_ttl')=='30m':
        L.require(S.agent_source.ordered(p) and W.pricing.explicit_short_write(body)
                  and not (W.receipt(model,result,mode) or {}).get('write12'),'Cache write setting changed')
    if R.active(p) or agent:
        L.require(origin==C.digest(p) and row['seal']==origin and
                  (mode=='standard' or mode=='8h' and agent and S.agent_source.ordered(p)
                   and (result.get('background_options') or {}).get('completion_window')=='8h') and
                  detail.get('rendered_sha256') and result.get('store') is False and
                  # Compact year checks use the provider default. Bind its absence
                  # just as strictly as the explicit policy of a full reading.
                  result.get('prompt_cache_options')==body.get('prompt_cache_options') and
                  not result.get('previous_response_id') and not result.get('tools') and
                  line['response']['request_id']==detail['last_request_id'],
                  'Incomplete or changed source response binding')
        if verified_bound is not None:
            # Approval has already authenticated the signed item and its later revision.
            actual=rendered(dict(p,bound=verified_bound),body)
            L.require(detail['rendered_sha256']==C.digest(actual),'Rendered request changed')
    if mode=='batch':
        L.require(detail['id']==job['remote'] and detail['input_file_id']==job['file']
                  and detail['metadata']['desk_candidate']==job['id'],'Batch binding changed')
    else:
        L.require(result['id']==job['remote'] and result['metadata']==dict(desk_candidate=job['id'],request=rid)
                  and detail['mode']==mode and result['background']==(mode=='8h')
                  and result['service_tier']=='default','Response binding changed')
    fmt=body['text']['format']
    text=W.structured_text(result)
    L.require(line['custom_id']==rid and not W.monitor.problem(line) and result['status']=='completed'
              and result['id'] and result['model']==model==body['model']
              and result['reasoning']['effort']==body['reasoning']['effort']==effort
              and result['instructions']==body['instructions'] and all(result['text']['format'][k]==v for k,v in fmt.items())
              and result['max_output_tokens']==row['output_limit']==body['max_output_tokens']
              and (not (C.X.new_reads(p) and stage in C.READS or W.I.active(p) or agent) or
                   result['usage']['output_tokens']<=row['output_limit'])
              and W.usage(model,result,mode)==row['cost'] is not None
              and row['cost']<=W.pricing.committed(db,row,mode),'Invalid worker response')
    if agent:
        answer=W.agent.decode(text,p['agent_policy'],wire=W.agent.wire_schema(body))
    else:
        answer=C.decode(text,fmt['schema'],stage,isolated=True)
        if stage=='adjudicate':
            answer=C.bind_judge(p,sid,body,answer)
    source=dict(request=rid,response=result['id'],model=model,effort=body['reasoning']['effort'],seal=origin,
                job=job['id'],mode=mode,cost=row['cost'],response_sha256=L.sha(row['response'].encode()))
    if R.active(p) or agent:
        source['rendered_sha256']=detail['rendered_sha256']
    if agent:
        source.update(usage=W.receipt(model,result,mode),stage=stage,
                      images=sum(c['type']=='input_image' for c in body['input'][-1]['content']),
                      counted=row['counted'],reserved=W.pricing.committed(db,row,mode))
    return answer,source


def completed(db,i,*,verified_bound=None,inspect_skip=False):
    """Use one read snapshot. A held overall result may have verified fields and partial text."""
    L.require(not db.in_transaction,'Finish the worker transaction first')
    with db:
        db.execute('begin')
        p=S.packet(db,i)
        state,result=db.execute('select state,result from docs where id=?',(i,)).fetchone()
        L.require(S.current_contract(p) and p['classification_mode']=='verify'
                  and S.setting(db,'config')==W.review_models(p) and S.setting(db,'contract')==C.REVISION
                  and (state in ('held','pending_approval') or inspect_skip and state=='skipped') and result,'Incomplete or provisional worker result')
        groups=defaultdict(dict)
        sources={}
        for row in db.execute('select * from requests where doc=? and seal=? order by rowid',(i,C.digest(p))):
            L.require(row['state']=='done' and row['answer'] and not row['error'],'Incomplete worker request')
            answer,source=receipt(db,p,row,verified_bound=verified_bound)
            L.require(answer==json.loads(row['answer']),'Worker answer changed')
            sid,stage=row['section'],row['stage']
            groups[sid][stage]=answer
            sources[sid+'/'+stage]=source
        saved=json.loads(result)
        L.require(state==saved['state'],'Worker state changed')
        return p,groups,sources,saved
