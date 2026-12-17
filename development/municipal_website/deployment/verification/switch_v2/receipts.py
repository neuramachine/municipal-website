from pathlib import Path
from collections import Counter
import os,json,hashlib
z=Path(os.environ['Z'])
def load(p):return json.loads(p.read_bytes())
def read(p):return [json.loads(l) for l in p.read_bytes().splitlines()]
identity=load(z/'identity.json')
controls=load(Path(os.environ['J'])/'controls.json')
def receipts(negative=False):
 root=z/('negative' if negative else 'switch')
 versions={identity[k]['pin']:identity[k]['snapshot'] for k in ('candidate','previous')}
 assert len(versions)==2
 assets={'/api/presentation':'presentation.json','/progress-timeline/reviewed.json':'timeline.json'}
 files={identity[k]['pin']:load(Path(os.environ['F' if k=='candidate' else 'H'])/'release.json')['files'] for k in ('candidate','previous')}
 urls=set(assets)|{'/_account/session','/progress-timeline/','/context-api/ask'}
 hosts={'reader-stage.test':'switch0@example.invalid','app.reader-stage.test':'switch1@example.invalid'}
 balances=dict.fromkeys(hosts,20)
 assert controls['limits']['free']==20
 staged=load(root/'staged.json')
 assert set(staged)=={'candidate','previous'}
 for key,r in staged.items():
  assert not r['development'] and r['manifest_sha256']==identity[key]['pin'] and r['snapshot']==identity[key]['snapshot']
 clean=load(root/'cleanup.json')
 assert all(clean[k] for k in ('removed','gone','closed'))
 http=read(root/'http-live.jsonl')
 browser=read(root/'browser-live.jsonl')
 if not negative:
  assert Counter(json.dumps(r,sort_keys=True) for r in http)==Counter(json.dumps(r,sort_keys=True) for r in read(root/'probes.jsonl'))
  scored=read(root/'events.jsonl')
  assert [r['id'] for r in scored]==['G3.promote','G3.rollback','G3.failed-start']
  assert not (root/'exception.jsonl').exists()
 else:
  assert read(root/'exception.jsonl')==[dict(transition='promote',error='RuntimeError')]
  assert 'QA injected rejection after verified citation' in (root/'worker-2.log').read_text()
  assert not (root/'events.jsonl').exists()
 summary={}
 for idx,key in enumerate(['promote'] if negative else ['promote','rollback','failed-start']):
  before=identity['candidate' if key=='rollback' else 'previous']['pin']
  after=identity['candidate' if key=='promote' and not negative else 'previous']['pin']
  probes=[r for r in http if r['transition']==key]
  visits=[r for r in browser if r['transition']==key]
  samples=[r['observation'] for r in visits if r['stage']=='sample']
  if negative:
   event=load(root/'promote-failure.json')
   assert not event['after']['ok']
  else:
   row=scored[idx];o=row['observed'];event=o['browser']
   assert row['status']=='PASS' and row['attempt']==1 and not o['failed'] and len(probes)==o['probes']
   assert o['restored_or_promoted'] and o['readiness_rejected']==(key=='failed-start')
  assert [v['stage'] for v in visits]==['prior','during']+['sample']*len(samples)+['after']
  assert samples==event['samples'] and len(samples)>0 and not event['errors'] and not event['network']
  for v in visits:
   assert not v['errors'] and not v['network']
   x=v['observation'];stage=v['stage']
   assert x['pin'] in {before,after} and x['edition']==versions[x['pin']]
   if stage!='sample':
    assert x==event[stage] and x['sameUser'] and x['http']==200
   if stage=='prior':assert x['pin']==before
   if stage=='after':assert x['pin']==after
   assert x['ok']==(not negative or stage!='after')
  for host,email in hosts.items():
   group=[r for r in probes if r['host']==host]
   for phase in ('before','during','after'):
    g=[r for r in group if r['phase']==phase]
    assert {r['path'] for r in g}==urls and sum(r['path']=='/context-api/ask' for r in g)==1
    for r in g:
     assert r['pin'] in {before,after} and r['edition']==versions[r['pin']] and r['status']==200 and not r.get('error')
     if phase=='before':assert r['pin']==before
     if phase=='after':assert r['pin']==after
     path=r['path']
     if path in assets:assert r['digest']==files[r['pin']]['resident/'+assets[path]]
     elif path=='/context-api/ask':
      assert r['state']=='answered' and r['answers']==controls['queries']['R17']['answers']
      balances[host]-=1
     elif path=='/_account/session':
      assert r['email']==email and r['remaining']==balances[host]==r['expected_remaining']
     else:assert r['reader']
     assert r['ok']==(not negative or phase!='after')
  summary[key]=dict(status='EXPECTED REJECTION (diagnostic only)' if negative else 'PASS',elapsed_ms=None if negative else o['elapsed_ms'],
   http=len(probes),http_errors=0,http_max_ms=max(r['ms'] for r in probes),phases=Counter(r['phase'] for r in probes),
   browser_samples=len(samples),browser_max_ms=max(r['ms'] for r in samples),edition=event['after']['edition'],pin=event['after']['pin'],same_user=True,
   answered=6,remaining=dict(balances),held_previous=negative or key=='failed-start',destination_mismatches=sum(not r['ok'] for r in probes))
 if not negative:
  assert 'QA injected rejection after verified citation' in (root/'worker-4.log').read_text()
  ready=[(r['ready'],r['edition']) for r in load(root/'supervisor.json') if 'ready' in r]
  assert ready==[(identity[k]['pin'],identity[k]['snapshot']) for k in ('previous','candidate','previous')]
 return summary
if __name__=='__main__':
 import sys
 print(json.dumps(receipts('negative' in sys.argv),indent=2))
