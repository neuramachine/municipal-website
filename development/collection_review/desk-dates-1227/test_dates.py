"""Synthetic verifier responses, no live inference and no qualification scoring."""
from date_review import *
from copy import deepcopy
from contextlib import closing
configure()
def load(i):
    with closing(L.connect(OUT/f'{i}.sqlite3','ro'))as w:
        p=lp.S.packet(w,i)
        s=AS.Source(p)
        v=read(OUT/f'{i}.json')['result'];rs=v['readings']
        gs={sid:{k:json.loads(ans)}for sid,k,ans in w.execute('select section,stage,answer from requests where state="done" order by rowid')}
        facts(s,rs,gs,v['inspections'])
        return s,rs
def ruling(k,why):return dict(pair=k,heading='left',reason=why)
def simulate(s,rs,rulings,seen=None):
    out=deepcopy(rs);j=out['adjudicate']
    j['measurement_rulings']=rulings
    if seen is not None:j['seen']=seen
    return {(g['kind'],d['value'])for g in verified(s,out)for d in g['dates']}
s,rs=load(16071)
c=pairs(s,rs)
dates=[k for k in c if k.startswith('local-')]
assert len(dates)==2
anchor=rs['adjudicate']['measurement_rulings']
reasons=[ruling(k,'p2.image '+c[k]['dates'][0]['printed']+' 2026')for k in dates]
truth={('measurement',c[k]['dates'][0]['value'])for k in dates}
assert truth<=simulate(s,rs,anchor+reasons)
for bad in [[],reasons,anchor,anchor+reasons*2,anchor+[ruling(k,'p2.image 2026') for k in dates],anchor+[ruling(k,'p2.image '+c[k]['dates'][0]['printed'])for k in dates],anchor+[dict(j,heading='unresolved')for j in reasons]]:
    assert not truth&simulate(s,rs,bad)
assert not truth&simulate(s,rs,anchor+reasons,['p1.image'])
for change in ['seen','date','page','printed']:
    r=deepcopy(rs);x=r['independent'];g=x['date_candidates'][0]
    if change=='seen':x['seen']=[]
    if change=='date':g['dates']=[]
    if change=='page':g['refs']=['p9.image']
    if change=='printed':
        for d in g['dates']:d['printed']='??'
    assert not any(k.startswith('local-')for k in pairs(s,r))
s,rs=load(10740)
k,=[k for k in pairs(s,rs)if k.startswith('condition')]
for choices in [[],[ruling(k,'')],[ruling(k,'«no such clause»')],[ruling(k,'no quotation')]]:
    assert ('effective','2025-06-30')not in simulate(s,rs,choices) and ('event','2024-11-05')in simulate(s,rs,choices)
for r in rs.values():r.pop('conditional_period',None)
assert ('effective','2025-06-30')in simulate(s,rs,[])
s,rs=load(30779)
k,=[k for k in pairs(s,rs)if k.startswith('local-event')]
assert ('event','2025-02-16')in simulate(s,rs,[ruling(k,'p1.image 16.2.25 2025')])
rs['initial'].pop('event_questions')
assert not any(k.startswith('local-event')for k in pairs(s,rs))
s,rs=load(16455)
assert verified(s,rs)==old_verified(s,rs)
print('PASS: separate date and period checks, invalid testimony, lost original, anchor dependency, event and unrelated effective-date control')
