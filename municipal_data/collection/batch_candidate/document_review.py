"""Read-only comparison of historical receipts and deterministic document plans."""
from collections import Counter
from contextlib import closing
import json

import ledger as L
from . import contract as C, document as D, pricing, recovery, replay, store as S, workflow as W


def recovered():
    lod=L.read(S.ROOT/'lod-standard.json')
    p,answers=recovery.original()
    body=recovery.body(p,answers,True)
    response=lod['response']
    L.require(C.digest(body)==lod['body_sha256'] and lod['target']==list(recovery.TARGET)
              and response['status']=='completed' and response['background'] is False
              and response['metadata']==dict(desk_candidate=lod['client'],request=lod['request'])
              and pricing.receipt(body['model'],response,'standard')==lod['usage_nanousd']
              and lod['document_status']=='held' and not lod['merge_authorized'],'Unexpected Standard recovery')
    parts=[c for m in response['output'] if m['type']=='message' for c in m['content']]
    L.require(len(parts)==1 and parts[0]['type']=='output_text','Missing recovery judgment')
    choices=json.loads(parts[0]['text'])
    C.check(choices,body['text']['format']['schema'])
    fields=json.loads(body['input'][0]['content'][0]['text'])['choices']
    L.require({fields[k]['field']:v for k,v in choices.items()}==lod['adjudication'],'Changed judgment')
    with closing(L.connect(S.ROOT/'recovery.sqlite3','ro')) as db:
        row=db.execute('SELECT * FROM jobs JOIN requests ON requests.job=jobs.id WHERE remote=?',
                       (lod['replaces'],)).fetchone()
        old=json.loads(row['detail'])
        L.require(old['status']=='cancelled' and row['cost'] is None and old['mode']=='8h'
                  and old['completed_at']<=lod['submitted_at']
                  and pricing.reserve(row['model'],row['counted'],row['output_limit'],'8h')==
                  lod['prior_reserved_nanousd'],'Unverified earlier reservation')
    return dict(separate_from_holdout=True,applied_to_new_plan=False,judgments=lod['adjudication'],
                standard_seconds=lod['received_at']-lod['submitted_at'],usage_nanousd=lod['usage_nanousd'],
                cancelled_seconds=old['completed_at']-old['created_at'],
                unreported_reservation_nanousd=lod['prior_reserved_nanousd'])


def estimate(p,legacy):
    pf=W.preflight(p,W.models(),transport='standard',legacy=legacy)
    counts=Counter()
    for sid,section in p['sections'].items():
        for stage in C.READS:
            body=C.body(p,stage,{},W.models(),sid,legacy=legacy)
            n,reserve,_=pf['limits'][sid+'/'+stage]
            counts.update(reads=1,read_inputs=n,read_output_limit=body['max_output_tokens'],
                          image_occurrences=sum(c['type']=='input_image' for c in body['input'][0]['content']),
                          read_reservation=reserve)
    counts.update(inputs_with_proof=pf['inputs'],maximum_calls=len(pf['limits']),
                  illustrative_with_proof=pf['illustrative_without_disputes'],reservation=pf['ceiling'])
    return counts


def verify_sources(p,q):
    assigned=[k for s in q['sections'].values() for k in s['keys']]
    L.require(sorted(assigned)==sorted(p['atoms']) and p['spans']==q['spans']
              and all(set(a['refs'])<=set(q['atoms'][k]['refs']) for k,a in p['atoms'].items())
              and sum(s['metadata'] for s in q['sections'].values())==1,'Changed source coverage')
    for sid,s in q['sections'].items():
        inputs=C.body(q,'independent',{},W.models(),sid,render=True)['input']
        parts=inputs[0]['content']
        ids=[parts[j-1]['text'] for j,c in enumerate(parts) if c['type']=='input_image'
             and c['image_url'].startswith('data:image/jpeg;base64,')]
        L.require(set(ids)==set(C.refs(q,s)) & q['images'].keys(),'Missing rendered view')
        data=json.loads(parts[0]['text'])
        L.require(data['passages']==[[r,p['spans'][r]] for r in C.refs(q,s) if r in p['spans']]
                  and ('target' in data)==s['metadata'],'Changed reading scope')


def run(ids):
    base=replay.run(ids)
    L.require(json.loads(L.encode(base))==L.read(S.ROOT/'replay.json'),'Historical replay differs')
    reviewed={r['id']:r for r in L.read(S.ROOT/'holdout-assessments.json')}
    docs={}
    old,previous,new,reads=Counter(),Counter(),Counter(),Counter()
    with closing(L.connect(S.ROOT/'holdout.sqlite3','ro')) as db:
        for i,d in base['documents'].items():
            if d['state']=='deferred':
                docs[i]=d
                continue
            p=S.packet(db,i)
            q=D.organize(p,profile=D.PREVIOUS)
            L.require(C.digest(p)==db.execute('SELECT seal FROM docs WHERE id=?',(i,)).fetchone()[0],
                      'Source packet mutated')
            verify_sources(p,q)
            before,after=estimate(p,True),estimate(q,False)
            old.update(before)
            previous.update(estimate(p,False))
            new.update(after)
            rows=db.execute('SELECT * FROM requests WHERE doc=? AND job IS NOT NULL',(i,)).fetchall()
            usage=pricing.totals([r for r in rows if r['stage'] in C.READS])
            reads.update(usage)
            answers,_=replay.saved(db,p,rows)
            warnings=Counter()
            possible=[]
            for sid,s in p['sections'].items():
                if not s['metadata']:
                    warnings.update(w['field'] for stage in C.READS for w in answers[sid][stage]['uncertain']
                                    if w['field']!='topic')
                # Diagnostic only. Never index a historical cN against this changed map.
                conflicts=C.compare(p,answers[sid],s,replay=True)[1]
                D.group_topics(conflicts)
                possible.extend(dict(section=sid,source=pair['A']['source'],
                                     values=[c['value'] for c in pair.values()])
                                for pair in conflicts.values() if D.alternatives(pair))
            docs[i]=dict(city=d['city'],historical_state=d['state'],reference=d['reference'],
                         historical_claims=d['claims'],historical_issues=d['issues'],
                         historical_exact_metadata=d['exact_metadata'],missing_literal_ids=d['missing_literal_ids'],
                         other_literal_ids=d['other_literal_ids'],assessment=reviewed.get(i,{}).get('candidate'),
                         assessment_reason=reviewed.get(i,{}).get('reason'),historical_usage=d['usage_nanousd'],
                         read_usage=usage,attempts=len(rows)+sum(r['retries'] for r in rows),
                         historical_nonmetadata_warnings=warnings,possible_comparisons_only=possible,
                         units=len(q['atoms']),sections=q['sections'],new_views=sorted(q['images'].keys()-p['images'].keys()),
                         verified_source_routing=True,old_estimate=before,new_estimate=after,
                         revised_prediction=None,validation='validation_not_run')
    return dict(profile=D.PREVIOUS,human_review=False,merge_authorized=False,decision_extraction_authorized=False,
                reason='No revised model responses. Only original predictions have saved independent AI assessments.',
                sources=base['sources']+[str(S.ROOT/f) for f in ('lod-standard.json','recovery.sqlite3','replay.json')],
                separate_recovery=recovered(),documents=docs,historical_scores=base['frozen_ai_assessments'],
                historical_literal_topics=[base['reference_id_matches'],base['reference_ids']],
                historical_batch=base['usage_nanousd'],historical_reads=reads,
                historical_attempts=base['usage_nanousd']['requests']+len(base['prior_503']),
                historical_reserved_including_known_usd=base['reserved_including_usage_usd'],
                historical_same_usage=base['same_usage_estimates'],
                estimates=dict(units='Tokens and nanodollars, Standard Sol Low. Offline size proxy for both plans. '
                               'Illustrative cost assumes 600 output per read and 200 per applicable proof, '
                               'no disputes or cache. Reservations include worst-case writes, maximum outputs '
                               'and up to one bounded adjudication per section. Require fresh counts before use.',
                               original=old,previous_claims_3=previous,revised=new))
