"""Offline replay of frozen pilot receipts only. Never feeds the queue."""
from collections import Counter,defaultdict
from contextlib import closing
from statistics import median
import json
import ledger as L
from . import store as S, pricing, report, quality, contract as C


def replay():
    with closing(L.connect(S.ROOT/'pilot.sqlite3','ro')) as db:
        rows=db.execute('SELECT * FROM requests').fetchall()
        usage=pricing.totals(rows)
        stages={s:dict(pricing.totals(r for r in rows if r['stage']==s)) for s in C.LIMIT}
        old=sum(r['cost'] or 0 for r in rows)
        baseline=report.baseline()
        pairs=report.pairs(db)
        scores=quality.summarize(pairs,L.read(S.ROOT/'assessments.json'))
        documents={}
        disputes=defaultdict(list)
        states=Counter()
        groups=defaultdict(list)
        for row in db.execute('select * from docs order by id'):
            i=row['id']
            states[row['state']]+=1
            entry=documents[i]=dict(state=row['state'],reason=row['detail'])
            if not row['packet']:
                continue
            p=S.packet(db,i)
            if i in baseline:
                L.require(p['bound']['sha']==baseline[i]['sha'],'Baseline source mismatch')
            subset=[r for r in rows if r['doc']==i]
            t=pricing.totals(subset)
            answers={r['stage']:json.loads(r['answer']) for r in subset if r['answer']}
            result=json.loads(row['result'])
            size='sampled' if p['coverage']['sampled'] else 'ordinary'
            role=result['label']['role']
            groups[str(role)+'/'+size].append(t['cost'])
            entry.update(city=p['bound']['city'],sha=p['bound']['sha'],role=role,size=size,
                         proof_needed=p['proof_needed'],proof=answers.get('proof'),tokens=dict(t),
                         gaps=p['coverage']['missing_visual'],omitted=p['coverage']['omitted_passages'])
            # Reproduce the old, literal citation test. This is NOT a semantic validation.
            reads=[{C.key(c):c for c in answers[s]['claims']} for s in C.READS]
            for j,k in enumerate(result['disputed']):
                a,b=[ix.get(k) for ix in reads]
                if not a or not b:
                    kind='one_sided'
                elif C.norm(a['value'])!=C.norm(b['value']):
                    kind='different_value'
                elif all(C.valid(p,v) for v in (a,b)):
                    kind='same_value_different_citation'
                else:
                    kind='same_value_invalid_citation'
                disputes[kind].append([i,k])
                if answers['adjudicate']['c'+str(j)]['choice'] in ('A','B') and not (
                        a if answers['adjudicate']['c'+str(j)]['choice']=='A' else b):
                    disputes['absent_selection'].append([i,k])
        codex=sum(baseline[i]['tokens'] for i in pairs)
        batch=sum(documents[i]['tokens'][k] for i in pairs for k in ('input','output'))
        return dict(states=dict(states),usage_nanousd=dict(usage),stages=stages,
                    billed_by_organization=None,previous_usd=old/pricing.DOLLAR,
                    receipt_usd=usage['cost']/pricing.DOLLAR,
                    per_attempt_usd=usage['cost']/pricing.DOLLAR/len(documents),
                    per_submitted_usd=usage['cost']/pricing.DOLLAR/sum('tokens' in v for v in documents.values()),
                    per_pending_usd=usage['cost']/pricing.DOLLAR/states['pending_approval'],
                    ordinary_median_usd=median(v['tokens']['cost'] for v in documents.values()
                                              if v.get('size')=='ordinary')/pricing.DOLLAR,
                    groups={k:dict(count=len(v),usd=sum(v)/pricing.DOLLAR) for k,v in groups.items()},
                    disputes=dict(disputes),matched=dict(codex=codex,batch=batch,reduction=1-batch/codex,
                    historical_ai_checks=scores),documents=documents)
