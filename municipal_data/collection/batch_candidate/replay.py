"""One offline pass. No worker, network, queue writes, or regenerated judgments."""
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from statistics import median
import json
import ledger as L
from . import contract as C, store as S, workflow as W, report, quality, pricing, monitor


def saved(db,p,rows):
    """Rebuild the historical ordered disputes before interpreting c0, c1, ..."""
    answers=defaultdict(dict)
    errors=[]
    for row in sorted(rows,key=lambda r:r['stage']=='adjudicate'):
        i,sid,stage=row['doc'],row['section'],row['stage']
        body=C.body(p,stage,answers[sid],S.setting(db,'config'),sid,legacy=True)
        rid='cd_'+C.digest([i,row['seal'],sid,stage,'claims-2',body])[:48]
        line=json.loads(row['response'])
        L.require(rid==row['id']==line['custom_id'] and row['seal']==C.digest(p),'Changed request')
        if monitor.problem(line):
            L.require(W.overload_receipt(line,rid) and row['state']=='error' and not row['answer']
                      and row['cost'] is None,'Unexpected holdout failure')
            errors.append(dict(section=sid,stage=stage,prior_retries=row['retries'],
                               counted=row['counted'],output_limit=row['output_limit'],**monitor.problem(line)))
            continue
        result=line['response']['body']
        parts=[c for m in result['output'] if m['type']=='message' for c in m['content']]
        L.require(row['state']=='done' and result['status']=='completed'
                  and result['model']==row['model']==body['model'] and result['reasoning']['effort']=='low'
                  and result['instructions']==body['instructions']
                  and len(parts)==1 and parts[0]['type']=='output_text'
                  and W.usage(row['model'],result)==row['cost'] is not None,'Receipt mismatch')
        parsed=json.loads(parts[0]['text'])
        C.check(parsed,body['text']['format']['schema'])
        L.require(parsed==json.loads(row['answer']),'Saved answer differs from receipt')
        answers[sid][stage]=parsed
    L.require(all(set(C.READS)<=answers[s].keys() for s in p['sections']),'Missing reading')
    return answers,errors


def references():
    initial=L.read(S.ROOT/'holdout-initial.json')
    blind={}
    for name in ('blind-texts','blind-other','blind-plan'):
        for i,v in L.read(S.ROOT/(name+'.json')).items():
            L.require(i not in blind,'Duplicate blind reference')
            blind[i]=v
    decisions=L.read(S.ROOT/'holdout-adjudication.json')
    L.require(set(initial)==set(blind) and set(decisions)<=set(initial),'Reference inventory mismatch')
    out={}
    for i,a in initial.items():
        b=blind[i]
        src=b['source']
        sha=src.get('sha256') or src.get('sha256_verified') or src.get('verified_original_sha256')
        d=decisions.get(i,{})
        L.require(sha==a['sha256']==d.get('sha256',sha)==L.digest(Path(src['path']))
                  and int(i)==a['id'],'Source review identity mismatch')
        fields=b.get('metadata') or b['fields']
        checks=d.get('questions',{})
        topics=set(a['topics'])
        for t in topics.symmetric_difference(b['topics']):
            verdict=checks[t]['decision']
            L.require(verdict in checks[t]['alternatives'] and 'retain' in checks[t]['alternatives']
                      and len(checks[t]['alternatives'])==2 and checks[t]['reason'].strip(),'Unresolved topic disagreement')
            if verdict=='retain':
                topics.add(t)
            else:
                topics.discard(t)
        meta={}
        for k in ('municipality','role','date'):
            other=(fields[k] or {}).get('value')
            if k in checks:
                meta[k]=checks[k]['decision']
                L.require(meta[k] in (a[k],other),'Unknown adjudication')
            else:
                L.require(a[k]==other,'Unresolved metadata disagreement')
                meta[k]=other
        out[int(i)]=dict(sha=sha,metadata=meta,topics=sorted(topics),
                         independent_excerpts=dict(Counter(x['status'] for x in b.get('excerpts',{}).values())))
    return out


def run(ids):
    with closing(L.connect(S.ROOT/'holdout.sqlite3','ro')) as db:
        docs=db.execute('SELECT * FROM docs ORDER BY id').fetchall()
        L.require(set(ids)=={d['id'] for d in docs} and S.setting(db,'contract')=='claims-2'
                  and S.setting(db,'config')==W.models(),'Unexpected holdout')
        outputs={}
        rows=db.execute('SELECT * FROM requests WHERE job IS NOT NULL').fetchall()
        for doc in docs:
            i=doc['id']
            p=S.packet(db,i)
            subset=[r for r in rows if r['doc']==i]
            if doc['state']=='deferred':
                L.require(p['defects'] and not subset,'Unexpected deferred request')
                outputs[i]=dict(state='deferred',reason=doc['detail'])
                continue
            W.recheck(p)
            answers,errors=saved(db,p,subset)
            result=C.resolve(p,answers,replay=True)
            L.require(result and not result['merge_authorized'],'Incomplete result')
            old=json.loads(doc['result'])
            # Transport errors remain open independently of classification.
            result['issues'].extend(r['section']+' '+r['stage']+' '+r['error']
                                    for r in subset if r['state']=='error')
            outputs[i]=dict(state='held' if errors else result['state'],city=p['bound']['city'],
                sections=len(p['sections']),units=len(p['atoms']),sha=result['sha256'],
                errors=errors,issues=result['issues'],audit=result['audit'],disputes=result['disputed'],
                claims={k:c['value'] for k,c in result['claims'].items()},
                unchanged_claims=result['claims']==old['claims'],
                removed_issues=list((Counter(old['issues'])-Counter(result['issues'])).elements()),
                usage_nanousd=dict(pricing.totals(subset)))
        # Reference checks are downstream of replay. No changes to an assessment binding.
        refs=references()
        L.require(set(refs)=={i for i,d in outputs.items() if d['state']!='deferred'},'Changed sample')
        scores=quality.summarize(report.pairs(db),L.read(S.ROOT/'holdout-assessments.json'))
        matches=total=0
        for i,ref in refs.items():
            d=outputs[i]
            L.require(d['sha']==ref['sha'],'Different original')
            topics={k[6:] for k in d['claims'] if k.startswith('topic/')}
            expected=set(ref['topics'])
            matches+=len(expected & topics)
            total+=len(expected)
            d.update(reference=ref,missing_literal_ids=sorted(expected-topics),
                     other_literal_ids=sorted(topics-expected),
                     exact_metadata={k:d['claims'].get(k)==v for k,v in ref['metadata'].items()})
        retries=db.execute('SELECT * FROM retries').fetchall()
        for r in retries:
            L.require(W.overload_receipt(json.loads(r['response']),r['id']),'Unexpected retry')
        costs=pricing.totals(rows)
        L.require(W.spent(db)==costs['cost']+costs['reserved']+sum(r['cost'] for r in retries),
                  'Cost and reservation ledger mismatch')
        rates={}
        for mode in pricing.MODES:
            totals=pricing.totals(rows,mode)
            ordinary=[pricing.totals([r for r in rows if r['doc']==i],mode)['cost']
                      for i,d in outputs.items() if d.get('sections')==1 and not d['errors']]
            rates[mode]=dict(known_usd=totals['cost']/W.DOLLAR,
                             single_section_known_median_usd=median(ordinary)/W.DOLLAR,
                             single_section_n=len(ordinary))
        delays=[dict(doc=i,stage=stage,section=sid,seconds=seconds) for i,stage,sid,seconds in
                db.execute('''SELECT doc,stage,section,json_extract(response,'$.response.body.completed_at')
                              -json_extract(j.detail,'$.created_at') AS elapsed
                              FROM requests r JOIN jobs j ON r.job=j.id WHERE r.state='done' AND elapsed>900''')]
        return dict(frozen_ai_assessments=scores,reference_id_matches=matches,reference_ids=total,
            completed_over_15min_from_batch_creation=delays,
            removed_issue_count=sum(len(d.get('removed_issues',[])) for d in outputs.values()),
            merge_authorized=False,human_review=False,
            sources=[str(S.ROOT/name) for name in ('holdout.sqlite3','holdout-assessments.json',
                     'holdout-initial.json','blind-texts.json','blind-plan.json','blind-other.json',
                     'holdout-adjudication.json')],
            usage_nanousd=dict(costs),same_usage_estimates=rates,
            current_unknown_reservations_usd=costs['reserved']/W.DOLLAR,
            prior_unknown_reservations_usd=sum(r['cost'] for r in retries)/W.DOLLAR,
            prior_503=[dict(id=r['id'],job=r['job'],reserved=r['cost']) for r in retries],
            reserved_including_usage_usd=W.spent(db)/W.DOLLAR,
            batch_status=dict(Counter(json.loads(r[0])['status'] for r in db.execute('SELECT detail FROM jobs'))),
            documents=outputs)
