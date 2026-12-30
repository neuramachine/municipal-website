"""One comparison on two originals. No automatic reruns or extension."""
from contextlib import closing
from itertools import islice
import json
import sqlite3
import ledger as L
from . import comparison as X, comparison_run as J, contract as C, direct_agent as A, document as D, store as S, workflow as W

ROOT=S.ROOT/'sol-trial'
IDS=X.IDS[:2]
ARMS=('low','medium')
ROLES=('direct','check','judge','source-review','source-judge','evaluator')
PROTOCOL='d00ac43217b5d1897e632046bf239bffe70bc512318022f49a8fb4d02da2504a'


def prepare(api,approval):
    L.require(approval==X.CAP==3_500_000_000 and L.digest(X.RULES)==PROTOCOL and
              W.pricing.INDIVIDUAL['standard']==(2000,10000,100),'Unapproved scope or prices')
    ROOT.mkdir(mode=0o700,exist_ok=False)
    packets=list(islice(X.packets(),2))
    L.require(tuple(p['bound']['id'] for p in packets)==IDS,'Sample changed')
    budgets={}
    for p in packets:
        (ROOT/str(p['bound']['id'])).mkdir(mode=0o700)
    for effort in ARMS:
        cfg=W.models(effort=effort)
        path=ROOT/(effort+'.sqlite3')
        path.touch(mode=0o600,exist_ok=False)
        total=0
        with closing(S.init(sqlite3.connect(path))) as db:
            for p in packets:
                L.require(p['profile']==D.PROFILE,'Stale profile')
                W.recheck(p)
                i=p['bound']['id']
                plan=W.preflight(p,cfg,api,'standard')
                total+=plan['ceiling']
                print(i,effort,plan['inputs'],plan['ceiling']/1e9,flush=True)
                with db:
                    db.execute("INSERT INTO docs VALUES(?,?,?,'locked',NULL,NULL)",(i,C.digest(p),L.encode(p)))
                    db.execute('INSERT INTO allocations VALUES(?,?,?)',(i,plan['ceiling'],L.encode(plan['limits'])))
            with db:
                S.setting(db,'protocol',PROTOCOL)
            W.plan(db,cfg,'standard')
        budgets[effort]=total
    L.require(sum(budgets.values())<=approval,'Aggregate reservation too high')
    for effort,amount in budgets.items():
        with closing(connect(effort)) as db:
            W.authorize(db,amount,272000)
    X.save(ROOT/'budget.json',dict(maximum=approval,reserved=budgets,profile=D.PROFILE,
           documents=list(IDS),protocol=PROTOCOL,pricing=W.pricing.tariff('standard')))
    return budgets


def connect(effort,mode='rw'):
    L.require(effort in ARMS,'Unsupported arm')
    return L.connect(ROOT/(effort+'.sqlite3'),mode)


def validate(db,i,effort):
    b=L.read(ROOT/'budget.json')
    L.require(i in IDS and effort in ARMS and b['documents']==list(IDS) and
              b['maximum']==X.CAP and sum(b['reserved'].values())<=X.CAP and
              b['protocol']==PROTOCOL==S.setting(db,'protocol')==L.digest(X.RULES) and
              b['profile'] in D.DETAILED and W.mode(db)=='standard' and
              S.setting(db,'config')==W.models(effort=effort) and
              S.setting(db,'limit')==b['reserved'][effort] and
              set(r[0] for r in db.execute('SELECT id FROM docs'))==set(IDS),'Trial binding changed')
    L.require(S.packet(db,i)['profile']==b['profile'],'Changed document profile')


def run(i,effort,api):
    with closing(connect(effort)) as db:
        validate(db,i,effort)
        class Guard:
            def clean(self):
                L.require(not db.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone()
                          and not db.execute("SELECT 1 FROM requests WHERE state='error' OR "
                          "(job IS NOT NULL AND (cost IS NULL OR state!='done'))").fetchone(),
                          'Incomplete receipt, no further submission')
            def count(self,body):
                self.clean()
                return api.count(body)
            def create_response(self,job,rid,body,mode):
                L.require(mode=='standard' and body['model']=='gpt-6.2-sol' and
                          body['reasoning']['effort']==effort and
                          db.execute("SELECT 1 FROM requests WHERE id=? AND doc=? AND job=? AND retries=0",
                                     (rid,i,job)).fetchone(),'Unexpected request')
                L.require(not db.execute("SELECT 1 FROM jobs WHERE id!=? AND state!='received'",(job,)).fetchone()
                          and not db.execute("SELECT 1 FROM requests WHERE state='error' OR "
                            "(state='done' AND cost IS NULL)").fetchone(),'Previous submission unresolved')
                return api.create_response(job,rid,body,mode)
        guard=Guard()
        guard.clean()
        with db:
            L.require(not db.execute("SELECT 1 FROM docs WHERE state IN ('ready','waiting')").fetchone(),
                      'Another case is open')
            if i==IDS[1]:
                L.require(db.execute('SELECT result FROM docs WHERE id=?',(IDS[0],)).fetchone()[0],
                          'Opening case incomplete')
            L.require(db.execute("UPDATE docs SET state='ready' WHERE id=? AND state='locked'",(i,)).rowcount==1,
                      'Already started')
        W.advance(db)
        result=X.execute(db,i,guard)
        records=[]
        for row in db.execute("SELECT * FROM requests WHERE doc=? ORDER BY rowid",(i,)):
            body=json.loads(row['response'])['response']['body']
            L.require(body['reasoning']['effort']==effort and body['background'] is False and
                      body['status']=='completed' and row['cost']==W.pricing.receipt(row['model'],body,'standard')['cost'],
                      'Receipt mismatch')
            records.append(dict(stage=row['stage'],section=row['section'],id=body['id'],
                                usage=body['usage'],answer=json.loads(row['answer'])))
        X.save(ROOT/str(i)/(effort+'.json'),dict(result=result,readings=records))
        print(i,effort,result['state'],len(records),X.usage(db,i)['standard']['cost']/1e9,flush=True)


def read_session(i,role):
    lines=(ROOT/str(i)/(role+'.jsonl')).read_text().splitlines()
    end=json.loads(lines[-1])
    L.require(end['kind']=='completed' and end['data']['usage'],'Incomplete signed-in turn')
    return end['data']['answer']


def prepare_scores(i):
    """Store bindings before creating randomized views. Never pass the key to a reader."""
    root=ROOT/str(i)
    records=[{'direct':read_session(i,'direct')},{'direct':L.read(root/'direct-final.json')}]
    for effort in ARMS:
        with closing(connect(effort)) as db:
            validate(db,i,effort)
            saved=L.read(root/(effort+'.json'))
            r=db.execute('SELECT result FROM docs WHERE id=?',(i,)).fetchone()[0]
            L.require(json.loads(r)==saved['result'],'Saved classification changed')
            for stage,view in enumerate(X.pipeline_views(db,i)):
                records[stage][effort]=view
    X.save(root/'bindings.json',{p.name:L.digest(p) for p in root.iterdir() if p.is_file()})
    for name,views in zip(('initial','final'),records):
        X.blind(root,name,views)


def evaluate(i,ref):
    with closing(connect('low')) as db:
        validate(db,i,'low')
        L.require(ref['sha']==S.packet(db,i)['bound']['sha'],'Reference hash mismatch')
        J.assess(db,i,ref,trial=ROOT/str(i))


def comparable_fields(ref,check):
    """Keep the same validated opportunities for every submission in both phases."""
    return [k for k in ref['confirmed'] if all(check[phase][v]['metadata'][k] in ('hit','miss')
            for phase in ('initial','final') for v in 'XYZ')]


def score_document(i):
    from . import comparison_report as M
    root=ROOT/str(i)
    check=L.read(root/'assessment.json')
    ref=L.read(root/'validated-reference.json')
    L.require(check['reference_ids']==[C.digest(ref)] and check['sha']==ref['sha']
              and check['visual_pages']==list(range(1,ref['pages']+1)),'Changed reference or missing pages')
    fields=comparable_fields(ref,check)
    for file,digest in L.read(root/'bindings.json').items():
        L.require(L.digest(root/file)==digest,'Changed raw prediction')
    results={}
    for phase in ('initial','final'):
        data=L.read(root/(phase+'-pair.json'))
        key=L.read(root/(phase+'-key.json'))
        L.require(C.digest(data)==key['digest']==check[phase]['digest'] and
                  set(key['order'].values())=={'direct',*ARMS},'Assessment mismatch')
        results[phase]={}
        for letter,view in data.items():
            assessment=check[phase][letter]
            L.require([v['index'] for v in assessment['claims']]==list(range(len(view['claims']))),'Incomplete assessment')
            results[phase][key['order'][letter]]=M.score(view,assessment,dict(ref,confirmed=fields))
    sessions={f.stem:M.event_usage(f) for f in root.glob('*.jsonl')}
    L.require({'direct','check','evaluator'}<=sessions.keys()<=set(ROLES) and all(
        s['model']==A.MODEL and s['effort']==A.EFFORT and not s['usage'].get('cacheWriteInputTokens')
        for s in sessions.values()),'Missing session, wrong model or unpriced cache write')
    direct=M.operational({k:v for k,v in sessions.items() if k in ('direct','check','judge')})
    evaluation=M.operational({k:v for k,v in sessions.items() if k not in ('direct','check','judge')})
    direct['initial_cost']=sessions['direct']['standard_equivalent_nanousd']
    direct['initial_tokens']=sessions['direct']['usage']['totalTokens']
    direct['disposition']=L.read(root/'direct-final.json')['disposition']
    api={}
    for effort in ARMS:
        with closing(connect(effort,'ro')) as db:
            validate(db,i,effort)
            p=S.packet(db,i)
            L.require(p['bound']['sha']==ref['sha'],'Different source')
            if effort=='low':
                W.recheck(p)
                packet=C.digest(p)
                original=str(L.original(W.E.origin(i)[0]))
            L.require(packet==C.digest(p),'Different evidence between efforts')
            api[effort]=M.api_usage(db,i)
            saved=L.read(root/(effort+'.json'))
            result=saved['result']
            L.require(json.loads(db.execute('SELECT result FROM docs WHERE id=?',(i,)).fetchone()[0])==result,
                      'Stored result differs from ledger')
            rows=db.execute('SELECT * FROM requests WHERE doc=? ORDER BY rowid',(i,)).fetchall()
            L.require(len(rows)==len(saved['readings']),'Missing response')
            for row,r in zip(rows,saved['readings']):
                body=json.loads(row['response'])['response']['body']
                sent=W.message(db,i,row['stage'],row['section'])
                answers=[json.loads(c['text']) for m in body['output'] if m['type']=='message'
                         for c in m['content'] if c['type']=='output_text']
                C.check(r['answer'],sent['text']['format']['schema'])
                L.require(body['reasoning']['effort']==effort and body['background'] is False
                          and answers==[r['answer']] and body['instructions']==sent['instructions']
                          and row['output_limit']==sent['max_output_tokens']==body['max_output_tokens']
                          and body['status']=='completed' and body['id']==r['id'] and body['usage']==r['usage']
                          and json.loads(row['answer'])==r['answer'] and row['stage']==r['stage']
                          and row['section']==r['section'] and row['model']==A.MODEL
                          and row['cost']==W.pricing.receipt(A.MODEL,body,'standard')['cost'],'Changed receipt')
            api[effort]['response_ids']=[r['id'] for r in saved['readings']]
            api[effort].update(state=result['state'],proof=result['proof'],date_gate=result['date_gate_passed'],
                    disposition=result['label']['decision'],issues=result['issues'],topics=result['label']['topics'],
                    proposals=result['proposals'])
            L.require(not result['merge_authorized'] and not result['decision_extraction_authorized'],'Release forbidden')
            api[effort]['reasoning_by_stage']={stage:sum(r['usage']['output_tokens_details']['reasoning_tokens']
                for r in saved['readings'] if r['stage']==stage) for stage in C.LIMIT}
    return dict(id=i,pages=ref['pages'],sha=ref['sha'],original=original,scored_fields=fields,
                scores=results,sessions=sessions,
                direct=direct,api=api,evaluation=evaluation,files=sorted(str(v) for v in root.iterdir()))


def summarize():
    from collections import Counter
    from .comparison_report import projections
    docs=[score_document(i) for i in IDS]
    ids=[rid for d in docs for a in ARMS for rid in d['api'][a]['response_ids']]
    L.require(len(set(ids))==len(ids),'Reused response')
    pages=sum(d['pages'] for d in docs)
    results={}
    for arm in ('direct',*ARMS):
        phases={}
        for phase in ('initial','final'):
            rows=[d['scores'][phase][arm] for d in docs]
            counts=Counter()
            for row in rows:
                counts.update(row['counts'])
            fields={k:Counter(row['metadata'][k] if k in d['scored_fields'] else 'excluded'
                    for row,d in zip(rows,docs)) for k in rows[0]['metadata']}
            phases[phase]=dict(counts=counts,rates=X.rates(counts),fields=fields)
        if arm=='direct':
            sessions=[v for d in docs for k,v in d['sessions'].items() if k in ('direct','check','judge')]
            usage={key:sum(v['usage'][name] for v in sessions) for key,name in
                [('input','inputTokens'),('cached','cachedInputTokens'),('output','outputTokens'),
                 ('reasoning','reasoningOutputTokens')]}
            usage.update(usage_updates=sum(s['usage_updates'] for s in sessions),
                elapsed_seconds=sum(s['elapsed'] for s in sessions),images=sum(s['images'] for s in sessions),
                tool_calls=sum(s['tool_calls'] for s in sessions),
                repeated_tool_results=sum(s['repeated_tool_results'] for s in sessions),
                repeat_input_proxy=sum(s['context_proxy'] for s in sessions)/usage['input'])
            cost=sum(d['direct']['standard_equivalent_nanousd'] for d in docs)
            initial=sum(d['direct']['initial_cost'] for d in docs)
            tokens=sum(d['direct']['usage']['totalTokens'] for d in docs)
            first_tokens=sum(d['direct']['initial_tokens'] for d in docs)
            discounted=None
        else:
            rows=[d['api'][arm] for d in docs]
            usage={k:sum(r['standard'][k] for r in rows) for k in ('input','cached','output','requests')}
            usage.update(reasoning=sum(r['reasoning'] for r in rows),
                elapsed_seconds=sum(r['elapsed'] for r in rows),images=sum(r['image_occurrences'] for r in rows),
                repeated_images=sum(r['repeated_images'] for r in rows),
                repeat_input_proxy=sum(r['repeated_read_input_proxy'] for r in rows)/usage['input'])
            cost=sum(r['standard']['cost'] for r in rows)
            initial=sum(r['stages']['initial']['cost'] for r in rows)
            tokens=sum(r['standard']['input']+r['standard']['output'] for r in rows)
            first_tokens=sum(r['stages']['initial']['input']+r['stages']['initial']['output'] for r in rows)
            discounted=sum(r['discounted_estimate'] for r in rows)
            with closing(connect(arm,'ro')) as db:
                L.require(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and
                          cost==W.spent(db)<=S.setting(db,'limit') and
                          not db.execute('SELECT 1 FROM retries').fetchone() and
                          not db.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone() and
                          not db.execute("SELECT 1 FROM requests WHERE state!='done' OR cost IS NULL OR retries>0").fetchone(),
                          'Missing or uncertain receipt')
        covered=phases['final']['counts']['covered']
        results[arm]=dict(scores=phases,usage=usage,tokens=tokens,tokens_per_document=tokens/len(docs),
                initial_tokens=first_tokens,standard_nanousd=cost,
                initial_nanousd=initial,verification_share=1-initial/cost,usd_per_page=cost/1e9/pages,
                usd_per_document=cost/1e9/len(docs),usd_per_covered_topic=cost/1e9/covered if covered else None,
                standard_projection_usd=projections(cost,len(docs)),discounted_nanousd=discounted,
                discounted_projection_usd=projections(discounted,len(docs)) if discounted else None)
    return dict(documents=docs,aggregate=results,budget=L.read(ROOT/'budget.json'),budget_path=str(ROOT/'budget.json'),
        source_pages=pages,unique_api_responses=len(ids),deferred=[27125],unrun=list(X.IDS[2:]),
        unknown_reservations=0,retries=0,api_failures=0,pricing_url='https://developers.openai.com/api/docs/pricing',
        evaluation_tokens=sum(d['evaluation']['usage']['totalTokens'] for d in docs),
        evaluation_equivalent_nanousd=sum(d['evaluation']['standard_equivalent_nanousd'] for d in docs),
        api_nanousd=sum(results[k]['standard_nanousd'] for k in ARMS),subscription_dollars=None,invoice=None,
        human_review=False,protocol=str(X.RULES),ledgers=[str(ROOT/(a+'.sqlite3')) for a in ARMS],
        caveats=['Two difficult documents. No estimate of population accuracy.',
                 'Metadata totals use only scored_fields shared across both phases and all three methods.',
                 'Direct usage updates approximate model calls. Direct repeated input estimates carried conversation. API repeat proxy counts one input per duplicated section read. Neither is a direct token attribution.',
                 'Session tools record delivered images, including repeated requests. Elapsed times are summed per method and exclude experimental evaluation.',
                 'Codex API equivalents use observed cumulative usage and Standard cache read rates.',
                 'Discounted rates are estimates. No additional requests were made for projections.',
                 'A review hold is not a usable release. No merge or extraction authorized.'])
