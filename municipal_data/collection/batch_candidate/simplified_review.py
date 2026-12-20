"""One local comparison. Frozen provider responses are the only inputs to resolution."""
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path

import ledger as L
from . import contract as C, context_review as V, document as D, passage_proof as P
from . import pricing, replay, store as S, workflow as W
from .__main__ import HOLDOUT

ROOT=S.ROOT/'retest'
BASELINE=ROOT/'result.json'
BASELINE_HASH='4ad8ff317c4dd87124d9be88bc8375e22a387e14fc06dddc28a6cafef2e1f78a'
OUTPUT=S.ROOT/'simplified'/'comparison.json'
FIELDS=('decision','municipality','relationship','role','date','reporting')


def historical():
    frozen=replay.run(HOLDOUT)
    context=V.replay()
    for name,result in [('replay',frozen),('context',context)]:
        L.require(L.encode(result)==L.encode(L.read(S.ROOT/(name+'.json'))),'Changed '+name)
    return dict(exact_replay=True,contracts=['claims-2','saved Low profiles and context preview'],
                sources=[str(S.ROOT/(x+'.json')) for x in ('replay','context')],
                before_equals_after=[dict(id=d['id'],city=d['city'],state=frozen['documents'][d['id']]['state'],
                    context=d['gates']['context_search']['state']) for d in context['documents']],
                deferred=context['deferred'],known_nanousd=frozen['usage_nanousd']['cost'],
                outstanding_usd=frozen['current_unknown_reservations_usd']+frozen['prior_unknown_reservations_usd'])


def read_receipt(db,p,row):
    i,sid,stage=row['doc'],row['section'],row['stage']
    body=W.message(db,i,stage,sid)
    line=json.loads(row['response'])
    raw=line['response']['body']
    parts=[c for m in raw['output'] if m['type']=='message' for c in m['content']]
    fmt=body['text']['format']
    L.require(row['seal']==C.digest(p) and row['retries']==0 and row['job_state']=='received'
              and W.identity(db,i,stage,body,sid)==row['id']==line['custom_id']
              and raw['id']==row['remote'] and raw['metadata']==dict(desk_candidate=row['job'],request=row['id'])
              and not W.monitor.problem(line) and raw['status']=='completed' and raw['service_tier']=='default'
              and not raw['background'] and raw['reasoning']['effort']=='low'
              and raw['model']==row['model']==body['model'] and raw['instructions']==body['instructions']
              and all(raw['text']['format'][k]==v for k,v in fmt.items())
              and raw['max_output_tokens']==row['output_limit']==body['max_output_tokens']
              and W.usage(row['model'],raw,'standard')==row['cost'] is not None
              and row['cost']<=W.reserve(row['model'],row['counted'],row['output_limit'],'standard')
              and len(parts)==1 and parts[0]['type']=='output_text','Unbound or incomplete receipt '+sid)
    text=parts[0]['text']
    if row['state']=='done':
        L.require(C.decode(text,fmt['schema'],stage,isolated=bool(p.get('classification_mode')))
                  ==json.loads(row['answer']),'Stored answer changed')
    else:
        L.require(stage=='proof' and row['state']=='error' and not row['answer']
                  and row['error']=='Missing or unexpected field value','Unexplained original failure')
    return body,C.decode(text,fmt['schema'],stage,isolated=True)


def fold(db,i):
    old=S.packet(db,i)
    W.recheck(old)
    p=dict(old,classification_mode='verify')
    rows=db.execute("""SELECT r.*,j.remote,j.state job_state FROM requests r JOIN jobs j ON j.id=r.job
                       WHERE doc=? ORDER BY r.rowid""",(i,)).fetchall()
    groups=defaultdict(dict)
    proofs={}
    for row in rows:
        sid,stage=row['section'],row['stage']
        body,answer=read_receipt(db,old,row)
        if stage=='proof':
            proposed=C.body(P.scope(p,sid,proofs),stage,{},W.models())
            proofs[sid]=answer
        else:
            a=groups[sid]
            if stage=='adjudicate' and p['sections'][sid]['metadata']:
                a=dict(a,_signals=D.signals(p,groups))
            proposed=C.body(p,stage,a,W.models(),sid)
        if stage=='adjudicate' and body!=proposed:
            # A changed evidence set invalidates the entire ordered judgment, even
            # if a subset of the choice IDs happens to have the same spelling.
            continue
        L.require(body==proposed,'Cannot transfer receipt to changed question '+sid)
        groups[sid][stage]=answer
    primary=dict(p,classification_mode='primary')
    first=C.resolve(primary,{s:{k:v for k,v in a.items() if k in ('initial','proof')}
                             for s,a in groups.items()},preview=True)
    result=C.resolve(p,groups,preview=True)
    L.require(first['validation']=='validation_not_run' and first['proof']==result['proof']
              and not first['date_gate_passed'] and first['state']=='held' and not V.passages(primary,first),
              'Unsafe first read')
    pending={sid:P.scope(p,sid,proofs)['proof_scope']['keys'] for sid in result['proof'].get('pending',[])}
    for sid,section in p['sections'].items():
        if 'adjudicate' in groups[sid]:
            continue
        notes=[]
        _,conflicts,_=C.compare(p,groups[sid],section,audit=notes)
        unresolved=list(conflicts)+[n['id'] for n in notes if n.get('state')=='for adjudication']
        if unresolved:
            pending[sid+'/adjudicate']=unresolved
    meta=next(groups[sid]['initial'] for sid,s in p['sections'].items() if s['metadata'])
    initial={v['field']:v['value'] for v in meta['claims'] if v['field'] in FIELDS}
    return p,first,result,rows,pending,{k:initial.get(k) for k in FIELDS}


def search_checks(p,result):
    proof=result['proof']
    page=V.page_preview(p,proof)
    context=dict(id=page['id'],original=page['original'],sha=page['sha'],gates=result['gates'],
                 passages=V.passages(p,result))
    locations=lambda parts:{(v['source'],v['start'],v['end']) for v in parts}
    checks=Counter()
    for key,v in p['passage_plan']['parts'].items():
        loc=(v['unit'],v['start'],v['end'])
        accepted=key in proof['accepted']
        examples={proof['accepted'][key]} if accepted else {P.original(p,key)}
        if not accepted:
            examples.update(filter(None,(P.proposal(p,key,row) for row in proof['history'][key]['readings'].values())))
        for term in examples:
            if not term.strip():
                continue
            page_hits=V.page_preview(p,proof,term)['passages']
            context_hits=V.search([context],term)
            L.require((loc in locations(page_hits))==accepted and
                      (loc in locations(context_hits))==(accepted and loc in locations(context['passages'])),
                      'Search boundary changed '+key)
            checks['positive' if accepted else 'excluded']+=1
    return page,len(context['passages']),dict(checks)


def support(p,key,text,record):
    # Evaluation only. Reuse the exact independent reading or its recorded adjudication.
    quality=record['quality']
    if quality['result']=='confirmed':
        if record['preview']==text:
            return 'previous release'
        dispute=quality['disagreement']
        alternatives=L.read(ROOT/'conflicts.json')['questions'][dispute]['alternatives']
        verdict=L.read(ROOT/'adjudication.json')['decisions'][dispute]
        if any(alternatives[k]==text for k in verdict['supported']):
            return 'previous adjudication'
    if quality['result']=='not_scored' and record['reference']==text:
        group=str(p['bound']['id'])+'-'+record['page']
        for file in ROOT.glob('*-blind.json'):
            blind=L.read(file)['passages'].get(group,{})
            if key in blind and P.proposal(p,key,blind[key])==text:
                return file.name
        prev=L.read(S.ROOT/'passage-check/result.json')
        if prev['sha']==p['bound']['sha'] and prev['group']=='proof.'+record['page']:
            check=prev['checks'][key]
            if check['usable'] and check['final_text']==text:
                return 'passage-check/result.json'
    return 'validation_incomplete'


def summarize(folded,before):
    p,first,r,rows,pending,predictions=folded
    page,n_context,checks=search_checks(p,r)
    proof=r['proof']
    records=before['passages']
    L.require(r['sha256']==before['sha']==page['sha'] and set(records)==proof['history'].keys()
              and not r['decision_extraction_authorized'] and not r['merge_authorized']
              and not r['gates']['searchable_text']['publication_authorized'],'Unsafe or mismatched result')
    labels=defaultdict(list)
    held=defaultdict(list)
    for k,x in records.items():
        part=p['passage_plan']['parts'][k]
        L.require((x['page'],x['start'],x['end'],x['input'])==
                  (part['unit'],part['start'],part['end'],P.original(p,k)),'Different source interval')
        if k in proof['accepted']:
            labels[support(p,k,proof['accepted'][k],x)].append(k)
        else:
            held[proof['history'][k]['reason']].append(k)
    def metrics(prediction,keys):
        return dict(passages=len(keys),positions=sum(records[k]['end']-records[k]['start'] for k in keys),
                    matched=sum(prediction[k]==before['reference'][k]['value'] for k in FIELDS))
    bound={k:first['claims'].get(k,{}).get('value') for k in FIELDS}
    L.require(all(before['reference'][k]['result'] in ('confirmed','corrected') for k in FIELDS)
              and all(predictions[k]==before['classification_predictions']['initial'][k] for k in FIELDS),
              'Cannot transfer initial metadata assessment')
    old=metrics(predictions,[k for k,v in records.items() if v['preview']])
    old.update(context=before['context_search_count'],consolidated=int(before['gates'] is not None),
               verified=int((before['gates'] or {}).get('classification',{}).get('state')=='verified'))
    new=metrics(predictions,proof['accepted'])
    new.update(consolidated=int(bool(r['gates'])),verified=int(r['classification']=='verified'),
               bound_matched=metrics(bound,[])['matched'],supported=new['passages']-len(labels.get('validation_incomplete',[])),context=n_context)
    data=dict(city=before['city'],source=page['original'],sha256=page['sha'],pages=page['pages'],
              positions=sum(len(v) for v in p['excerpts'].values()),total=len(records),
              before=old,after=new,assessment=dict(labels),withheld=dict(held),search_queries_per_path=checks,
              primary_context=len(V.passages(dict(p,classification_mode='primary'),first)),
              initial=predictions,unbound=[k for k in FIELDS if predictions[k]!=bound[k]],
              primary=first['classification'],with_saved_reviews=r['classification'],
              gates={k:v['state'] for k,v in r['gates'].items() if isinstance(v,dict)},
              issues=list(dict.fromkeys(r['issues'])),topics=r['label']['topics'],proposals=r['proposals'],
              needs_fresh_validation=pending,
              incompatible_receipts=[v['id'] for v in rows if v['stage']=='adjudicate'
                                     and v['section']+'/adjudicate' in pending],
              verified_date=r['date_context'] if r['date_gate_passed'] else None,
              date_gate=r['date_gate_passed'],initial_metadata_errors=[
                  k for k in FIELDS if predictions[k]!=before['reference'][k]['value']],
              rejected_warnings=[v for notes in r['audit'].values() for v in notes if v.get('rejection')],
              historical_nanousd=sum(row['cost'] for row in rows),
              deferred_classification_nanousd=sum(row['cost'] for row in rows if row['stage'] in ('independent','adjudicate')))
    return data


def compare():
    L.require(L.digest(BASELINE)==BASELINE_HASH,'Reference changed')
    saved=L.read(BASELINE)
    seals=saved['review']['inputs_sha256']
    L.require(all(L.digest(Path(f))==sha for f,sha in seals.items()),'Changed source, ledger or review')
    with closing(L.connect(ROOT/'sol.sqlite3','ro')) as db:
        L.require(W.mode(db)=='standard' and S.setting(db,'config')==W.models()
                  and S.setting(db,'contract')==C.REVISION,'Different provider contract')
        folded={str(i):fold(db,i) for i, in db.execute('SELECT id FROM docs')}
        charges=pricing.totals(db.execute('SELECT * FROM requests'),'standard')
        L.require(charges['cost']==W.spent(db)==saved['finance']['receipt_usage_nanousd']['cost']
                  and not charges['unknown'] and folded.keys()==saved['documents'].keys(),'Ledger mismatch')
    # The worker has finished. Only the comparison below can see the answer keys.
    docs={i:summarize(row,saved['documents'][i]) for i,row in folded.items()}
    totals={name:{key:sum(d[name][key] for d in docs.values()) for key in next(iter(docs.values()))[name]}
            for name in ('before','after')}
    totals.update(source_positions=sum(d['positions'] for d in docs.values()),
                  passages=sum(d['total'] for d in docs.values()),metadata_items=len(FIELDS)*len(docs),
                  page_count=sum(len(d['pages']) for d in docs.values()),
                  primary_verified=sum(d['primary']=='verified' for d in docs.values()),
                  primary_context=sum(d['primary_context'] for d in docs.values()),approval_eligible=sum(d['gates']['archive']=='pending_approval' for d in docs.values()),
                  formatting_failures=sum(bool(r['proof'].get('rejected')) for _,_,r,_,_,_ in folded.values()))
    return dict(scope='Frozen offline replay. AI assessments only. No human ground truth or new inference.',
                source=str(BASELINE),source_hash=BASELINE_HASH,ledger=str(ROOT/'sol.sqlite3'),
                assessment_files=sorted(x for x in seals if x.endswith('.json')),
                historical=historical(),documents=docs,totals=totals,metadata_fields=FIELDS,
                quality_scope='Unchanged six initial fields including absence. No new score for adjudicated metadata or topics.',
                historical_standard=dict(charges),new_calls=0,new_nanousd=0,new_reservations=0,
                estimate=dict(basis='Gross deferral for provisional intake only. Missing proof requests unpriced.',
                              requests=sum(row['stage'] in ('independent','adjudicate') for _,_,_,rows,_,_ in folded.values() for row in rows),
                              nanousd=sum(v['deferred_classification_nanousd'] for v in docs.values())))


if __name__=='__main__':
    comparison=compare()
    OUTPUT.parent.mkdir(mode=0o700,exist_ok=True)
    with OUTPUT.open('x') as stream:
        OUTPUT.chmod(0o600)
        json.dump(comparison,stream,ensure_ascii=False,indent=2)
        stream.write('\n')
    print(OUTPUT,comparison['totals'])
