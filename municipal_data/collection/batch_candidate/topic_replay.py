"""Read-only, exact-request replay. No provider or approval operations."""
from contextlib import closing,ExitStack
from collections import Counter
from copy import deepcopy
import json
from unittest.mock import patch

import ledger as L
from . import contract as C, store as S, workflow as W, worker_result, selective_check as checks
from . import passage_proof as P, document as D, evidence as E, topics as T

ROOT=S.ROOT/'approval-storage-69-15'
ORIGINAL=S.ROOT/'approval-live-69-15/original.pdf'
FILES=[ROOT/s for s in ('live-result.json','result.json','assessment.json','blind/review.json','blind/rulings.json',
                         'field-reviews/1.sqlite3','collection.sqlite3','corpus.sqlite3')]+[ORIGINAL]


def snapshots():
    return {str(f):L.digest(f) for f in FILES}


def cost(body):
    n=W.estimate(body)
    cap=body['max_output_tokens']
    return dict(input_estimate=n,output_limit=cap,
                input_usd=W.cost(body['model'],n,0,mode='standard')/W.DOLLAR,
                reservation_estimate_usd=W.reserve(body['model'],n,cap,'standard')/W.DOLLAR)


def proof_cost(p,claims):
    refs=P.citation_parts(p,claims)
    keys={k for row in refs.values() for k in row}
    groups={}
    for group,parts in p['passage_plan']['groups'].items():
        if keys.intersection(parts):
            sid='proof.'+group
            groups[sid]=cost(C.body(P.scope(p,sid,{}),'proof',{},W.models()))
    return dict(scenario='Conditional first proof only if the cited set survives all holds. No retries or follow-up rounds.',
                unanchored=[k for k,v in refs.items() if not v],groups=groups,
                input_usd=sum(g['input_usd'] for g in groups.values()),
                sum_reservation_estimates_usd=sum(g['reservation_estimate_usd'] for g in groups.values()))


def measure(r):
    issues=r['gates']['classification']['issues']
    counts=Counter(x['kind'] for notes in r['audit'].values() for x in notes)
    return dict(classification=r['classification'],blocking=len(issues),blockers=issues,
                invalid=counts['invalid citation or value'],duplicates=counts['duplicate or invalid claim'],
                coverage=[u for rows in r['coverage'].values() for u,v in rows.items() if v['status']=='unresolved'],
                anchors={k:v['source'] for k,v in r['claims'].items() if k.startswith('topic/')},
                missing=len(r['gates']['classification_evidence']['missing']),
                archive=r['gates']['archive']['state'],decision=r['gates']['decision_extraction']['state'],
                warnings=Counter(w.get('consequence',w.get('impact','open')) for notes in r['audit'].values()
                                 for w in notes if w.get('state')=='open' and 'id' in w))


def replay():
    with (patch.object(L,'STATE',ROOT),patch.object(L,'ARCHIVE',ROOT/'corpus.sqlite3'),
          closing(L.connect(ROOT/'field-reviews/1.sqlite3','ro')) as db):
        p,groups,sources,before=worker_result.completed(db,1)
        assert p['bound']['sha']==L.digest(ORIGINAL) and p['bound']['published']
        item,bound=E.origin(1)
        assert bound==dict(p['bound'],revision=p['bound']['revision']+1,stage='held',step='review_failed')
        # Render with current status after verifying only the normal hold transition.
        render_packet=dict(p,bound=bound)
        hashes={r['section']:r['rendered_sha256'] for r in L.read(ROOT/'result.json')['queued']}
        assert C.resolve(p,groups)==before==L.read(ROOT/'live-result.json')['document']['result']
        revised=dict(p,topic_policy=T.POLICY)
        current={}
        questions={}
        for sid,section in p['sections'].items():
            rows=groups[sid]
            pair=current[sid]={k:rows[k] for k in C.READS}
            for stage in C.READS:
                assert W.message(db,1,stage,sid)==C.body(revised,stage,{},W.models(),sid)
                rendered=C.body(render_packet,stage,{},W.models(),sid,render=True)
                assert rendered==C.body(dict(revised,bound=bound),stage,{},W.models(),sid,render=True)
                if stage=='initial':
                    assert C.digest(rendered)==hashes[sid]
            inputs=dict(pair,_signals=D.signals(p,groups)) if section['metadata'] else pair
            audit=[]
            same,conflicts,issues=C.compare(revised,inputs,section,audit=audit)
            warnings=[w['id'] for w in audit if w.get('state')=='for adjudication']
            if not conflicts and not warnings:
                if 'adjudicate' in rows:
                    questions[sid]=dict(status='obsolete')
                continue
            body=C.body(revised,'adjudicate',inputs,W.models(),sid)
            old=W.message(db,1,'adjudicate',sid) if 'adjudicate' in rows else None
            record=questions[sid]=dict(previous=C.digest(old) if old else None,question=C.digest(body),
                                       claims=list(conflicts),warnings=warnings)
            if old==body:
                assert C.body(render_packet,'adjudicate',inputs,W.models(),sid,render=True)==C.body(
                    dict(revised,bound=bound),'adjudicate',inputs,W.models(),sid,render=True)
                pair['adjudicate']=C.bind_judge(revised,sid,body,rows['adjudicate'])
                record.update(status='exact match')
            else:
                record.update(status='requires fresh judgment',estimate=cost(body))
        after=C.resolve(revised,current,preview=True)
        reverse=deepcopy(current)
        for group in reverse.values():
            for stage in C.READS:
                group[stage]['claims'].reverse()
        ordered=C.resolve(revised,reverse,preview=True)
        assert all(after[k]==ordered[k] for k in ['claims','label','gates','coverage','disputed'])
        locations={ref:a['unit'] for a in p['atoms'].values() for ref in a['refs']}
        pages={name:{k:locations[c['source']] for k,c in r['claims'].items() if k.startswith('topic/')}
               for name,r in [('original',before),('revised',after)]}
        return dict(sources=sources,questions=questions,original=measure(before),revised=measure(after),pages=pages,
                    original_proof=proof_cost(p,before['claims']),revised_proof=proof_cost(revised,after['claims']),
                    reversed_claims_identical=True,held_result=after)


def controls():
    with ExitStack() as stack:
        ledgers=[]
        for path,sha in checks.T.INPUTS.items():
            assert L.digest(path)==sha
            ledgers.append(stack.enter_context(closing(L.connect(path,'ro'))))
        assert L.digest(checks.X.BASELINE)==checks.X.BASELINE_HASH
        output={}
        for i in [2312,32510,85,32481]:
            p=S.source_packet(i,'verify',selective=True)
            prior=dict(p)
            del prior['topic_policy']
            output[p['bound']['city']]={name:checks.replay(packet,ledgers) for name,packet in
                                        [('before',prior),('after',p)]}
        return output


def main():
    before=snapshots()
    result=replay()
    result['controls']=controls()
    # No evaluation material is read by consolidation or the historical replay.
    assessment=L.read(ROOT/'assessment.json')
    review=L.read(ROOT/'blind/review.json')
    rulings=L.read(ROOT/'blind/rulings.json')
    assert assessment['sha']==review['sha256']==L.digest(ORIGINAL)
    # A reviewed page is a cross-reference, never a new judgment of quote fidelity.
    result['same_topic_page_references']={
        name:{k:[row['id'] for rows in review['sections'].values() for row in rows
                 if page in row['pages'] and k.split('/',1)[1] in row['topics']]
              for k,page in pages.items()} for name,pages in result['pages'].items()}
    result.update(inputs=before,independent_ai_only=True,requests_sent=0,spent=0,
                  prior_topic_checks={x['id']:x['primary_citation'] for x in assessment['topic_checks']},
                  prior_rulings={x['id']:x['ruling'] for x in rulings['rulings']},
                  reviewed_pages=review['inspected_pages'])
    assert snapshots()==before
    out=S.ROOT/'topic-replay'
    out.mkdir(mode=0o700,exist_ok=True)
    path=out/'comparison.json'
    with path.open('x') as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(path)


if __name__=='__main__':
    main()
