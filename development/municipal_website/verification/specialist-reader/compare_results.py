"""Post-run comparison only. Reviewed answers are never supplied to the website."""
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from statistics import median
import json,hashlib,math,re,sys
here=Path(__file__).resolve().parent
prior=here.parent/'specialists'
def read(p):return json.loads(p.read_bytes())
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def indexed(file):
    all_rows=list(map(json.loads,file.read_text().splitlines()))
    result={r['id']:r for r in all_rows}
    assert len(result)==len(all_rows)
    return result
def timings(values):
    ordered=sorted(values)
    return dict(n=len(values),median_ms=round(median(values),1),p95_ms=round(ordered[math.ceil(.95*len(values))-1],1),max_ms=round(max(values),1))
def key(c):
    return c['doc'],c['page'],c['hash'],c.get('original')
def record(url):return parse_qs(urlsplit(url).query).get('record',[''])[0]
v=read(prior/'validation.json')
before=indexed(prior/'after.jsonl')
run=indexed(here/'browser.jsonl')
runtime=read(here/'runtime.json')
questions={**read(here.parent/'weekly/questions.json'),**read(prior/'questions.json')}
full=run.keys()==before.keys()==questions.keys()
if '--progress' not in sys.argv:assert full and len(run)==30
cases={}
for i,r in run.items():
    b=before[i]
    group='fresh_after' if i.startswith('F') else 'walkthrough'
    final=v['results'][group]['labels'][i]
    if i in v['reviews']:
        source=v['reviews'][i]['A']
        assert source['final']==final and source['result']=='confirmed'
        reason=source['independent']['reason']
        evidence=source['independent']['evidence']
        validation_file=str(prior/'validation.json')
    else:
        ref=v['reused'][i]
        validation_file=ref['reference']
        assert digest(validation_file)==ref['record_sha256'] and final==ref['final']
        source=read(Path(validation_file))[ref['section']][ref['key']]
        reason=source.get('reason') or source['prior']['reason']
        evidence=source.get('evidence') or source['prior']['evidence']
    links=r['citations']
    expected=[item['text'] for item in b['statements']]
    guards={
      'same_question':questions[i]==r['q']==r['query']==b['q'],
      'same_edition':r['snapshot']==v['snapshot'] and r['release']==runtime['release'] and r['http']==200,
      'same_status':r['status']==b['status'],
      'same_claims_and_quotes':r['statements']==b['statements'],
      'same_displayed_answer':r['answers']==expected,
      'same_sources':{key(c) for c in links}=={key(c) for c in b['sources']},
      'sources_verified':all(c['targetMatches'] and c['http']==200 and c['registered'] and c['edition']==v['snapshot'] and c['title'] and c['reference'] for c in links),
      'all_claims_cited':sorted(x['reference'] for x in b['statements'])==sorted(a for c in links for a in c['reference']),
      'no_technical_headers':all(not re.search(r'(?:doc-[a-f0-9]{18,}|[a-f0-9]{64}|מובאה מתוך העותק השמור|\[עמוד |context-api|municipality-)',s) for s in r['answers']),
      'answer_policy':(bool(r['answers']) and bool(links)) if final=='supported' else (not r['answers'] and not links and bool(r['notice']))
    }
    failed=[name for name,ok in guards.items() if not ok]
    nav={record(k['href']) for k in b['nav'] if k.get('kind')=='decision'}
    shown={record(pair[1]) for pair in r['nav']}
    cases[i]=dict(question=r['q'],device='mobile emulation' if r['mobile'] else 'desktop',backend=final,
       browser=final if not failed else 'validation_incomplete',failed=failed,review=validation_file,
       support=reason,evidence=evidence,answers=r['answers'],notice=r['notice'],links=[item['href'] for item in links],
       same_decision_destinations=nav==shown,request_ms=round(r['apiMs'],1),visible_ms=r['visibleMs'])
    print(i,cases[i]['browser'],failed,'navigation',nav==shown,'links',len(links),str(r['answers'])[:100])
if not full:sys.exit(0)
assert all(x['apiMs']>0 for x in run.values())
walk=indexed(Path(v['inputs']['walkthrough']))
assert digest(v['inputs']['walkthrough'])==v['inputs']['sha256']
report={'scope':'One serial Playwright pass. Reuse independent Codex judgments only for identical questions, source hashes, pages, claims, quotes and displayed answers. No human adjudication.', 'snapshot':runtime['snapshot'],'release':runtime['release'],
 'prior_judgments':str(prior/'validation.json'),'input_sha256':digest(prior/'validation.json'),
 'groups':{},'timing_method':'Playwright network response end, and submit to rendered search state measured separately. Nearest rank p95. No pacing, screenshots or citation opening included. The prior walkthrough has network times only.',
 'deliberate_wait_seconds':round(sum(x['pacingMs'] for x in run.values())/1000,3),
 'prior_browser_18':timings([r['ms'] for r in walk.values()]),
 'checks':{'unique_cases':len(run),'citations':sum(len(r['citations']) for r in run.values()),'claims':sum(len(r['statements']) for r in run.values()),'clicked':sum(c['open']=='clicked' for r in run.values() for c in r['citations']),'navigation':[r['decision'] for r in run.values() if 'decision' in r]},'cases':cases}
for name,ids in [('all',run),('walkthrough',walk),('fresh',read(prior/'questions.json'))]:
    report['groups'][name]=dict(supported=sum(cases[i]['browser']=='supported' for i in ids),appropriate_abstention=sum(cases[i]['browser']=='appropriate_abstention' for i in ids),incomplete=[i for i in ids if cases[i]['failed']],network=timings([run[i]['apiMs'] for i in ids]),visible=timings([run[i]['visibleMs'] for i in ids]))
print(report['groups'],report['checks'],'deliberate waiting',report['deliberate_wait_seconds'])
(here/'comparison.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
