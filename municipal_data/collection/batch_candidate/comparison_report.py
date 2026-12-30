"""Read-only measurement and decoding after blind assessments have been recorded."""
from collections import Counter, defaultdict
import json
import ledger as L
from . import direct_agent as A, comparison as X, contract as C, store as S


def event_usage(path):
    events=[json.loads(line) for line in path.read_text().splitlines()]
    L.require(events[-1]['kind']=='completed','Unfinished Codex session')
    result=A.measured(events)
    for k in ('inputTokens','cachedInputTokens','outputTokens','reasoningOutputTokens'):
        L.require(sum(e['data']['last'][k] for e in events if e['kind']=='usage')==result['usage'][k],
                  'Cumulative and individual usage events disagree')
    totals=[e['data']['total'] for e in events if e['kind']=='usage']
    result['context_proxy']=sum(min(a['totalTokens'],b['inputTokens']-a['inputTokens'])
        for a,b in zip(totals,totals[1:]))
    result['tools']=[e['data']['arguments'] for e in events if e['kind']=='tool']
    result['model']=next(e['data']['model'] for e in events if e['kind']=='thread')
    result['effort']=next(e['data']['effort'] for e in events if e['kind']=='thread')
    return result


def score(view,assessment,ref):
    claims=view['claims']
    counts=Counter()
    answered=defaultdict(list)
    unique=set()
    topics=defaultdict(set)
    unknown=[]
    invalid=[]
    required=set(ref['topics'])
    for r in assessment['claims']:
        c=claims[r['index']]
        key=(c['field'],C.norm(c['value']))
        if r['verdict']=='unresolved':
            unknown.append(r['index'])
            continue
        if c['field']=='topic':
            t=r['topic']
            if t:
                topics[t].add(c['value'])
        if r['citation'] in ('valid','invalid'):
            citation=(key,str(c['page']),C.norm(c['quote']))
            if citation not in unique:
                unique.add(citation)
                counts['citations']+=1
                counts['valid']+=r['citation']=='valid'
                if r['citation']=='invalid':
                    invalid.append(r['index'])
        if r['citation']!='unresolved':
            answered[key].append(r['citation']=='valid')
    counts['unsupported_claims']=sum(row['verdict']=='unsupported' for row in assessment['claims'])
    counts['assertions']=len(answered)
    counts['cited']=sum(any(v) for v in answered.values())
    counts['covered']=len(required & topics.keys())
    counts['missed']=len(required-topics.keys())
    counts['unsupported']=sum(k.startswith('unsupported.') for k in topics)
    counts['supported_extra']=sum(k.startswith('extra.') for k in topics)
    counts['duplicates']=sum(len(v)-1 for v in topics.values())
    counts['defects']=len(ref['defects'])
    counts['detected']=len(set(assessment['defects_detected']) & ref['defects'].keys())
    counts['evaluator_flags_unvalidated']=len(assessment['false_alarms'])
    for field,value in assessment['metadata'].items():
        if field in ref['confirmed'] and value in ('hit','miss'):
            counts['metadata_total']+=1
            counts['metadata_correct']+=value=='hit'
    return dict(counts=counts,rates=X.rates(counts),metadata=assessment['metadata'],
                subjects={k:sorted(v) for k,v in topics.items()},missing=sorted(required-topics.keys()),
                invalid=invalid,unresolved=unknown,defects=assessment['defects_detected'],
                other_unsupported=assessment['other_unsupported'],omissions=assessment['omissions'],date=assessment['date_explanation'],
                summary=assessment['explanation'])


def document(db,i):
    remaining=bool(S.setting(db,'opening'))
    folder=(X.REMAINING_ROOT if remaining else X.ROOT)/str(i)
    partial=(folder/'partial-assessment.json').exists()
    audit=L.read(folder/('partial-assessment.json' if partial else 'assessment.json'))
    ref=L.read(folder/'validated-reference.json')
    L.require(audit['reference_ids']==[C.digest(ref)] and ref['sha']==S.packet(db,i)['bound']['sha'],'Review mismatch')
    if remaining:
        X.check_scope(db,i)
        L.require(not partial and S.setting(db,'checked/'+str(i))==C.digest(audit)
                  and audit['visual_pages']==list(range(1,ref['pages']+1)),'Missing visual assessment')
        fields=[k for k in ref['confirmed'] if all(audit[phase][v]['metadata'][k] in ('hit','miss')
                for phase in ('initial','final') for v in 'XY')]
        ref=dict(ref,confirmed=fields)
    for k,v in L.read(folder/'bindings.json').items():
        L.require(L.digest(folder/k)==v,'Prediction changed')
    scores={}
    for phase in ('initial','final'):
        if phase=='final' and partial:
            pairs={'Z':X.neutral(L.read(folder/'direct-final.json'))}
            order={'Z':'direct'}
        else:
            pairs=L.read(folder/(phase+'-pair.json'))
            key=L.read(folder/(phase+'-key.json'))
            L.require(key['digest']==C.digest(pairs),'Key changed')
            order=key['order']
        L.require(C.digest(pairs)==audit[phase]['digest'],'Assessment mismatch')
        scores[phase]={order[k]:score(v,audit[phase][k],ref) for k,v in pairs.items()}
    return dict(pages=ref['pages'],status='partial' if partial else 'complete',
                **(dict(scored_fields=fields) if remaining else {}),
                usage=api_usage(db,i),codex={path.stem:event_usage(path) for path in folder.glob('*.jsonl')},
                scores=scores,files=sorted(str(p) for p in folder.iterdir() if p.is_file()))


def api_usage(db,i):
    rows=db.execute('SELECT stage,section,model,cost,response FROM requests WHERE doc=?',(i,)).fetchall()
    times=[json.loads(r[0]) for r in db.execute('SELECT detail FROM jobs WHERE id IN (SELECT job FROM requests WHERE doc=?)',(i,))]
    usage=X.usage(db,i)
    usage['elapsed']=max(t['received_at'] for t in times)-min(t['submitted_at'] for t in times)
    usage['response_seconds']=[t['received_at']-t['submitted_at'] for t in times]
    usage['repeated_read_input_proxy']=sum(json.loads(r['response'])['response']['body']['usage']['input_tokens']
                                for r in rows if r['stage']=='initial')
    return usage


def attempts(db,i):
    from . import document as D
    packet=S.packet(db,i)
    invalid=[]
    claims=0
    for row in db.execute("SELECT * FROM requests WHERE doc=? AND stage IN ('initial','independent')",(i,)):
        answer=json.loads(row['answer'])
        C.check(answer,C.read_schema(packet['sections'][row['section']]))
        for claim in answer['claims']:
            if claim['field']=='topic':
                claims+=1
                try:
                    D.topic_core(claim['value'])
                except ValueError as ex:
                    invalid.append(dict(stage=row['stage'],section=row['section'],value=claim['value'],
                                        source=claim['source'],error=str(ex)))
    return dict(topic_occurrences=claims,rejected_details=invalid)


def projections(nanousd,denom):
    return {str(n):round(nanousd*n/denom/1e9,4) for n in (100,1000,10000,100000)}


def operational(events):
    total=sum(v['standard_equivalent_nanousd'] for v in events.values())
    t=sum((Counter(v['usage']) for v in events.values()),Counter())
    return dict(usage=t,standard_equivalent_nanousd=total,subscription_dollars=None,
                usage_updates=sum(v['usage_updates'] for v in events.values()),
                elapsed=sum(v['elapsed'] for v in events.values()),
                tool_calls=sum(v['tool_calls'] for v in events.values()),
                images=sum(v['images'] for v in events.values()),
                repeated_context_proxy=sum(v['context_proxy'] for v in events.values())/t['inputTokens'])


def remaining_document(db,i):
    """Verify a paired result, production attempts and independent evaluation separately."""
    row=document(db,i)
    p=S.packet(db,i)
    X.W.recheck(p)
    original=L.original(X.W.E.origin(i)[0])
    root=X.REMAINING_ROOT/str(i)
    saved=L.read(root/'pipeline.json')
    result=saved['result']
    L.require(saved['sha']==p['bound']['sha']==L.digest(original) and
              result==json.loads(db.execute('SELECT result FROM docs WHERE id=?',(i,)).fetchone()[0])
              and not result['merge_authorized'] and not result['decision_extraction_authorized'],'Unsafe result')
    calls=[]
    for r in db.execute('SELECT * FROM requests WHERE doc=? ORDER BY rowid',(i,)):
        body=json.loads(r['response'])['response']['body']
        sent=X.W.message(db,i,r['stage'],r['section'])
        answers=[json.loads(c['text']) for m in body['output'] if m['type']=='message'
                 for c in m['content'] if c['type']=='output_text']
        L.require(answers==[json.loads(r['answer'])] and r['id']==X.W.identity(db,i,r['stage'],sent,r['section'])
                  and body['instructions']==sent['instructions'] and r['output_limit']==body['max_output_tokens']
                  and body['model']==A.MODEL and body['reasoning']['effort']==A.EFFORT and not body['background']
                  and body['status']=='completed' and r['state']=='done' and r['retries']==0
                  and X.W.usage(A.MODEL,body,'standard')==r['cost'] is not None,'Changed response')
        C.check(answers[0],sent['text']['format']['schema'])
        calls.append(dict(stage=r['stage'],response=body['id'],counted=r['counted'],cost=r['cost']))
    L.require([r['stage'] for r in calls].count('proof')==int(p['proof_needed'])
              and bool(result['proof'])==p['proof_needed'],'Missing proof')
    sessions=row['codex']
    L.require({'direct','check','evaluator','source-review'}<=sessions.keys() and all(
        v['model']==A.MODEL and v['effort']==A.EFFORT and not v['usage'].get('cacheWriteInputTokens')
        for v in sessions.values()),'Signed-in session mismatch')
    roles=('direct','check','judge')
    row.update(id=i,original=str(original),sha=p['bound']['sha'],physical_pages=row['pages'],calls=calls,
        direct=operational({k:v for k,v in sessions.items() if k in roles}),
        evaluation=operational({k:v for k,v in sessions.items() if k not in roles}),
        direct_disposition=L.read(root/'direct-final.json')['disposition'],
        pipeline=dict(state=result['state'],issues=result['issues'],classification=result['classification'],
            retention=result['label']['decision'],date_context=result['date_context'],date_gate=result['date_gate_passed'],
            proof=result['proof'],proof_required=p['proof_needed'],disputes=len(result['disputed']),
            proposed_topics=result['proposals'],topics=result['label']['topics']))
    return row


def remaining_report(db):
    """Offline only. No pooled quality across the two different document profiles."""
    docs=[remaining_document(db,i) for i in X.REMAINING]
    ids=[c['response'] for d in docs for c in d['calls']]
    amount=sum(c['cost'] for d in docs for c in d['calls'])
    allocations=dict(db.execute('SELECT doc,ceiling FROM allocations'))
    L.require(len(ids)==len(set(ids))==db.execute('SELECT count(*) FROM jobs').fetchone()[0]
              and db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
              and amount==X.W.spent(db)==X.W.planned_spend(db)<=sum(allocations.values())<=X.REMAINING_CAP
              and not db.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone()
              and not db.execute('SELECT 1 FROM retries').fetchone(),'Incomplete trial')
    pages=sum(d['pages'] for d in docs)
    agg={}
    for arm in ('direct','pipeline'):
        scores={}
        for phase in ('initial','final'):
            counts=Counter()
            fields=defaultdict(Counter)
            for d in docs:
                s=d['scores'][phase][arm]
                counts.update(s['counts'])
                for k,v in s['metadata'].items():
                    fields[k][v if k in d['scored_fields'] else 'excluded']+=1
            scores[phase]=dict(counts=counts,rates=X.rates(counts),fields=fields)
        if arm=='direct':
            raw=[v for d in docs for k,v in d['codex'].items() if k in ('direct','check','judge')]
            units={k:sum(v['usage'][j] for v in raw) for k,j in [('input','inputTokens'),('output','outputTokens'),
                   ('cached','cachedInputTokens'),('reasoning','reasoningOutputTokens')]}
            units.update(images=sum(v['images'] for v in raw),tool_calls=sum(v['tool_calls'] for v in raw),
                repeated_tool_results=sum(v['repeated_tool_results'] for v in raw),
                usage_updates=sum(v['usage_updates'] for v in raw),elapsed_seconds=sum(v['elapsed'] for v in raw),
                repeat_input_proxy=sum(v['context_proxy'] for v in raw)/units['input'])
            cost=sum(v['standard_equivalent_nanousd'] for v in raw)
            first=sum(d['codex']['direct']['standard_equivalent_nanousd'] for d in docs)
            initial_tokens=sum(d['codex']['direct']['usage']['totalTokens'] for d in docs)
            disc=None
        else:
            raw=[d['usage'] for d in docs]
            units={k:sum(r['standard'][k] for r in raw) for k in ('input','cached','output','requests')}
            units.update(images=sum(r['image_occurrences'] for r in raw),reasoning=sum(r['reasoning'] for r in raw),
                repeated_images=sum(r['repeated_images'] for r in raw),elapsed_seconds=sum(r['elapsed'] for r in raw),
                repeat_input_proxy=sum(r['repeated_read_input_proxy'] for r in raw)/units['input'])
            cost=amount
            first=sum(r['stages']['initial']['cost'] for r in raw)
            initial_tokens=sum(r['stages']['initial'][k] for r in raw for k in ('input','output'))
            disc=sum(v['discounted_estimate'] for v in raw)
        hits=scores['final']['counts']['covered']
        tokens=units['input']+units['output']
        agg[arm]=dict(scores=scores,usage=units,tokens=tokens,initial_tokens=initial_tokens,standard_nanousd=cost,
            initial_nanousd=first,verification_share=1-first/cost,verification_nanousd=cost-first,
            tokens_per_document=tokens/len(docs),usd_per_page=cost/1e9/pages,usd_per_document=cost/1e9/len(docs),
            usd_per_covered_topic=cost/1e9/hits if hits else None,discounted_nanousd=disc,
            standard_projection_usd=projections(cost,len(docs)),
            discounted_projection_usd=projections(disc,len(docs)) if disc else None)
    return dict(documents=docs,aggregate=agg,api_nanousd=amount,cap_nanousd=X.REMAINING_CAP,
        reservations_nanousd=allocations,deferred=[27125],source_pages=pages,model=A.MODEL,effort=A.EFFORT,
        api_responses=len(ids),failed=0,retries=0,outstanding=0,invoice=None,subscription_dollars=None,
        evaluation_tokens=sum(d['evaluation']['usage']['totalTokens'] for d in docs),
        evaluation_equivalent_nanousd=sum(d['evaluation']['standard_equivalent_nanousd'] for d in docs),
        ledger=str(X.REMAINING_ROOT/'standard.sqlite3'),historical=str(S.ROOT/'sol-trial/results.json'),
        protocol=str(X.RULES),profile=S.packet(db,X.REMAINING[0])['profile'],human_review=False)


def partial_report(db):
    from . import pricing, replay
    first,other=X.IDS[:2]
    a=document(db,first)
    bfolder=X.ROOT/str(other)
    failed=[json.loads(s) for s in (bfolder/'direct.jsonl').read_text().splitlines()]
    L.require(failed[-1]['kind']=='failure' and not any(s['kind']=='completed' for s in failed),
              'Unexpected agent status')
    docs={i:dict(db.execute('SELECT id,state,detail FROM docs WHERE id=?',(i,)).fetchone()) for i in X.IDS}
    L.require(all(docs[i]['state']=='locked' for i in X.IDS[2:]),'Unexpected extension')
    rows=db.execute('SELECT * FROM requests WHERE job IS NOT NULL ORDER BY rowid').fetchall()
    L.require(all(v['doc'] in (first,other) and v['state']=='done' and v['cost'] is not None and
               v['retries']==0 for v in rows) and not db.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone(),
              'Pending usage or execution')
    L.require(len({json.loads(r['response'])['response']['body']['id'] for r in rows})==len(rows),'Duplicate receipt')
    for r in rows:
        body=json.loads(r['response'])['response']['body']
        L.require(body['model'].startswith(A.MODEL) and body['reasoning']['effort']==A.EFFORT and
                  body['background'] is False and body['status']=='completed' and
                  pricing.receipt(A.MODEL,body,'standard')['cost']==r['cost'],'Response changed')
    for i in (first,other):
        docs[i].update(attempts(db,i))
        p=S.packet(db,i)
        docs[i].update(sha=p['bound']['sha'],original=str(L.original(X.W.E.origin(i)[0])),human_review=False)
    docs[first].update(a)
    docs[first]['disposition_review']=dict(direct='held, verified excerpt defects require review',
        pipeline='technical hold before proof',usable=0,authorized_for_decision_extraction=False)
    docs[other]['disposition_review']=dict(direct='no answer',pipeline='technical hold',
        usable=0,authorized_for_decision_extraction=False)
    for i in (first,other):
        docs[i]['api_calls']=[dict(stage=r['stage'],section=r['section'],request=r['id'],
            response=json.loads(r['response'])['response']['body']['id'],input_count=r['counted'],
            cost_nanousd=r['cost']) for r in rows if r['doc']==i]
    docs[first]['source_validation']=dict(method='Saved initial and blind AI evidence with prior adjudication. A separate clean source-only session checked supplemental issuer, publisher, relationship, purpose, subtype and date observations.',
            comparison='Supported meanings agree. The printed date does not prove signing or publication. No further reference adjudication required.',
            result='confirmed',human=False)
    docs[other].update(pages=S.packet(db,other)['coverage']['units'],usage=api_usage(db,other),direct_failure=failed[-1],
                       direct_events=[e['data'] for e in failed if e['kind'] in ('tool','item')],
                       signed_in_usage=None,files=sorted(str(p) for p in bfolder.iterdir()),
                       reference=replay.references()[other],scores=None)
    api=pricing.totals(rows,'standard')
    discounted=pricing.totals(rows,'8h')['cost']
    direct=operational({k:a['codex'][k] for k in ('direct','check','judge')})
    review=operational({k:a['codex'][k] for k in ('source-review','evaluator')})
    direct_cost=direct['standard_equivalent_nanousd']
    direct_initial=a['codex']['direct']['standard_equivalent_nanousd']
    api_initial=a['usage']['stages']['initial']['cost']
    direct.update(verification_share=1-direct_initial/direct_cost,usd_per_page=direct_cost/a["pages"]/1e9,
                  initial_usd_per_covered_topic=direct_initial/a["scores"]["initial"]["direct"]["counts"]["covered"]/1e9,final_usd_per_covered_topic=direct_cost/a["scores"]["final"]["direct"]["counts"]["covered"]/1e9)
    holds=sum(v['state']=='held' for v in docs.values())
    return dict(protocol=str(X.RULES),protocol_sha256=L.digest(X.RULES),ledger=str(X.ROOT/'standard.sqlite3'),
        references=[str(S.ROOT/n) for n in ('holdout.sqlite3','holdout-initial.json','holdout-adjudication.json',
                                     'blind-texts.json','blind-plan.json','holdout-assessments.json')],
        documents=docs,paired_initial=[first],paired_final=[],deferred=[27125],locked=list(X.IDS[2:]),
        scheduling='Local rejection blocked the first case. Only the second assigned opening case could proceed after confirming complete priced receipts. Extension requires both complete results.',
        limits=dict(api_cap=X.CAP,reservations=dict(db.execute('SELECT doc,ceiling FROM allocations')),
                    pricing='https://developers.openai.com/api/docs/pricing',currency='nanodollars except fields marked usd'),
        pipeline=dict(attempts=2,holds=holds,standard=api,invoice=None,unknown_reservations=X.W.spent(db)-api['cost'],
            completed_classifications=sum(r[0] is not None for r in db.execute('SELECT result FROM docs')),
            verification_share=1-pricing.totals([r for r in rows if r['stage']=='initial'],'standard')['cost']/api['cost'],
            discount_estimate=discounted,usd_per_attempt=api['cost']/2e9,usd_per_page=api['cost']/19e9,
            lod_initial_usd_per_covered_topic=api_initial/a["scores"]["initial"]["pipeline"]["counts"]["covered"]/1e9,duplicate_read_input_proxy=sum(
                docs[i]['usage']['repeated_read_input_proxy'] for i in (first,other))/api['input']),
        direct_lod_only=direct,experimental_evaluation_lod_only=review,
        projections_usd=dict(standard_partial_attempts=projections(api['cost'],2),
            eligible_8h_partial_attempts=projections(discounted,2),direct_lod_equivalent=projections(direct_cost,1),
            first_answer_direct_lod=projections(direct_initial,1),first_answer_standard_lod=projections(api_initial,1)),
        caveats=['No completed paired final comparison. Never extrapolate successful processing cost from failed runs.',
          'Standard costs use provider usage and published prices. Codex dollar figures are hypothetical API equivalents.',
          'One failed Codex turn has no usage event. Usage updates are observable request proxies only.',
          'Codex repeated context estimates previous conversation carried between usage events. API proxy uses the corresponding first read size for the independent read.',
          'Lod claims and citations use blind AI judgments. Extraction checks cover two excerpts only. Page and coordinate observations flagged by the evaluator include real source features, not established false alarms.',
          'No cost per correct or verified usable outcome can be estimated. The samples are too few for production inference.'])
