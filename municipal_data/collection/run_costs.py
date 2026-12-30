"""Read-only run accounting. Native units stay separate from the API budget."""
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache
import json
import sqlite3

import api_plan
import ledger as L
from batch_candidate import approval, pricing, workflow

# Plus/Pro Standard, 2026-12-20. Microcredits/token x 100, input / cached / output.
# https://help.openai.com/en/articles/12642688
CREDIT_RATES = {'gpt-6.2-sol': (5000,250,25000), 'gpt-6.3-astra': (20000,1000,100000),
                'gpt-6.2-astra': (20000,1000,100000), 'gpt-6.1-terra': (2500,125,12500),
                'gpt-6-luna': (250,25,1250), 'gpt-6.1-sol': (5000,250,25000),
                'gpt-6-astra': (25000,2500,125000), 'gpt-6-sol': (5000,500,25000),
                'gpt-5.6-sol': (12500,1250,75000), 'gpt-5.6-terra': (5000,500,30000),
                'gpt-5.6-luna': (500,50,3000)}
TARIFF = '2026-12-20'


def codex(model, tokens):
    if not isinstance(tokens,dict):
        return Counter(unknown=1)
    i,c,o=(tokens.get(k) for k in ('inputTokens','cachedInputTokens','outputTokens'))
    if model not in CREDIT_RATES or not all(type(v) is int and v>=0 for v in (i,c,o)) or c>i:
        n=tokens.get('totalTokens')
        return Counter(unpriced=n if type(n) is int and n>=0 else sum(v for v in (i,o) if type(v) is int and v>0),unknown=1)
    a,b,d=CREDIT_RATES[model]
    usage=Counter(creditUnits=(i-c)*a+c*b+o*d, cached=c, inputs=i, outputs=o)
    if model=='gpt-6.2-sol':
        usage['equivalent']=pricing.cost(model,i,o,c,mode='standard')
    return usage


def opinion_progress(db):
    """One additional-opinion batch, independent of the pending archive queue."""
    import review_model
    jobs=db.execute("""SELECT batch,item,status,message,model,units,updated FROM verification_jobs
        WHERE batch=(SELECT max(batch) FROM verification_jobs WHERE comparison IS NOT NULL)
        AND comparison IS NOT NULL ORDER BY id""").fetchall()
    if not jobs:
        return None
    batch=jobs[0]['batch']
    regular=bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='selected_review_jobs'").fetchone()
                 and db.execute('SELECT 1 FROM selected_review_jobs s JOIN verification_jobs j ON s.job=j.id WHERE j.batch=? LIMIT 1',(batch,)).fetchone())
    working=[j for j in jobs if j['status']=='working']
    active=working[0] if working else None
    queued=sum(j['status']=='queued' for j in jobs)
    finished=[j for j in jobs if j['status'] not in ('queued','working')]
    returned=sum(j['status'] in ('agreement','differences','uncertain') for j in finished)
    calls=db.execute("""SELECT c.job,c.at,c.inputs,c.outputs,j.model,j.status,
            CASE WHEN json_valid(s.receipt) THEN s.receipt END receipt
        FROM verification_jobs j JOIN verification_calls c ON c.job=j.id
        LEFT JOIN section_reviews s ON s.job=c.job AND s.step=c.step
        WHERE j.batch=? AND j.comparison IS NOT NULL ORDER BY c.at,c.rowid""",(batch,)).fetchall()
    cost=Counter()
    latest={c['job']:c for c in calls}
    awaiting_count=sum(c['status']=='working' and c['inputs'] is None for c in latest.values())
    awaiting=bool(awaiting_count)
    for call in calls:
        i,o,name=call['inputs'],call['outputs'],call['model']
        if i is None or o is None:
            cost['unknown']+=1
        elif name.startswith('codex:'):
            receipt=json.loads(call['receipt'] or '{}')
            if (not isinstance(receipt,dict) or receipt.get('model')!=name
                    or (receipt.get('input_tokens'),receipt.get('output_tokens'))!=(i,o)):
                cost['unknown']+=1
                continue
            cost.update(codex(name[6:],dict(inputTokens=i,outputTokens=o,
                                           cachedInputTokens=receipt.get('cachedInputTokens'))))
        elif name in review_model.OPTIONS:
            rate=review_model.OPTIONS[name]
            cost['usd']+=i*round(rate['input']*1000)+o*round(rate['output']*1000)
        else:
            cost['unknown']+=1
    # Regular reviews use observed batch throughput, including concurrent jobs.
    # Legacy comparisons still run serially, one request per section.
    estimate=None
    last=max((j['updated'] for j in finished),default=None)
    if calls and (active or queued):
        start=calls[0]['at']
        current=sum(c['status']=='working' for c in calls)
        completed=len(calls)-int(bool(current))
        boundary=calls[-1]['at'] if current else last
        remaining=sum(j['units'] or 1 for j in jobs if j['status'] in ('queued','working'))-max(0,current-1)
        if regular and returned and last and last>start:
            estimate=last+(last-start)*(len(jobs)-len(finished))/len(finished)
        elif not regular and completed and boundary and boundary>start:
            estimate=boundary+(boundary-start)*remaining/completed
    return dict(batch=batch,regular=regular,total=len(jobs),returned=returned,queued=queued,failed=len(finished)-returned,
                archived=sum(j['status']=='agreement' and j['message']=='Automatically archived' for j in finished),
                item=active['item'] if active else None,step=active['message'] if active else '',
                activeCount=len(working),awaitingCount=awaiting_count,
                stepStarted=active['updated'] if active else None,
                sections=sum(j['units'] or 1 for j in jobs),
                sectionsSaved=sum(c['receipt'] is not None for c in calls),
                model=jobs[0]['model'],estimatedFinish=estimate,finishedAt=None if active or queued else last,
                creditUnits=cost.get('creditUnits'),usd=cost.get('usd'),unknown=cost['unknown'],awaiting=awaiting)


@lru_cache(maxsize=65536)
def _receipts(path, timestamp, size, inode, changed):
    """Cache only sums. An active worker may change between two polls."""
    by_stage=defaultdict(Counter)
    with closing(L.connect(path,'ro')) as worker:
        # A pre-acceptance refusal can precede a replacement or a signed-in turn.
        # Its job no longer owns a request. Count it separately from model calls.
        for detail, in worker.execute("""SELECT j.detail FROM jobs j
                WHERE j.remote IS NULL AND j.state='received'
                AND json_extract(j.detail,'$.refused_stage') IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM requests r WHERE r.job=j.id)"""):
            info=json.loads(detail)
            if info['last_error']['http'] in workflow.REJECTED_BEFORE_ACCEPTANCE:
                by_stage[info['refused_stage']]['rejected_before_inference']+=1
        for row in worker.execute("""SELECT r.stage,r.response,r.job,r.state,r.id,r.cost,r.model,
                j.detail job_detail,j.state job_state,j.remote FROM requests r
                JOIN jobs j ON j.id=r.job WHERE r.job IS NOT NULL"""):
            counts=by_stage[row['stage']]
            counts['calls']+=1
            if not row['response']:
                # A refused create has no response ID. Missing usage on an
                # accepted or unconfirmed submission must stay unknown.
                if (row['job'].startswith('individual_') and row['state']=='error'
                        and row['job_state']=='received' and row['remote'] is None and row['cost']==0
                        and json.loads(row['job_detail'] or '{}').get('last_error',{}).get('http')
                        in workflow.REJECTED_BEFORE_ACCEPTANCE):
                    counts['rejected_before_inference']+=1
                    continue
                counts['unknown']+=1
            elif row['job'].startswith('codex_'):
                reply=json.loads(row['response'])
                if (reply['request']!=row['id'] or reply['model']!=row['model'] or reply['serviceTier']!='default'
                        or approval.C.digest(reply)!=json.loads(row['job_detail'])['response_sha256']):
                    counts['unknown']+=1
                else:
                    counts.update(codex(reply['model'],reply['tokens']))
            elif row['cost'] is None:
                counts['unknown']+=1
            else:
                counts['usd']+=row['cost']
    return dict(by_stage)


def reported(db,usage=None,*,documents=None):
    """Price the same reported calls as Usage & settings, including hidden runs."""
    import review_model
    total=Counter()
    # A signed-in exploration has a separate receipt for each turn. Include
    # those in Desk-wide usage without adding them to the API budget.
    for model,receipt in db.execute("""SELECT json_extract(detail,'$.usageModel'),json_extract(detail,'$.codexUsage')
            FROM steps WHERE lane IN ('codex','authority') AND json_type(detail,'$.codexUsage')='object'
            AND (status='ok' OR lane='authority')"""):
        tokens=json.loads(receipt)
        total.update(codex(model,tokens))
        if usage is not None:
            usage['calls']+=1
            usage['inputs']+=tokens.get('inputTokens') or 0
            usage['outputs']+=tokens.get('outputTokens') or 0
    for table,key in (('planner_totals','model'),('extra_usage','investigator')):
        for model,i,o in db.execute(f"""SELECT json_extract(r.spec,'$.{key}'),sum(input_tokens),sum(output_tokens)
                FROM {table} a LEFT JOIN runs r ON a.run=r.id GROUP BY 1"""):
            if model in api_plan.RATES and None not in (i,o):
                a,b,_=api_plan.RATES[model]
                total['usd']+=i*round(a*1000)+o*round(b*1000)
            else:
                total['unknown']+=1
    for model,i,o in db.execute("""SELECT coalesce(m.model,j.model),sum(c.inputs),sum(c.outputs)
            FROM verification_calls c JOIN verification_jobs j ON j.id=c.job
            LEFT JOIN review_rates m ON m.job=c.job AND m.step=c.step
            WHERE c.inputs IS NOT NULL GROUP BY 1"""):
        rate=review_model.OPTIONS.get(model)
        if rate and o is not None and not model.startswith('codex'):
            total['usd']+=i*round(rate['input']*1000)+o*round(rate['output']*1000)
        else:
            total.update(unknown=1,unpriced=i+(o or 0))
    # Reuse this request's verified sums. Hidden and off-screen runs still count.
    for run, in db.execute('SELECT DISTINCT run FROM field_work'):
        rows=documents.get(run) if documents is not None else None
        if rows is None:
            rows=breakdown(db,run,{'fieldReview':True},{},(0,0,0,0))['documents']
        for doc in rows:
            for key in ('usd','equivalent','creditUnits','unpriced','unknown'):
                total[key]+=doc.get(key,0)
    total['usd']+=db.execute('SELECT coalesce(sum(spent),0) FROM scan_calls WHERE run IS NULL').fetchone()[0]
    return dict(total)


def breakdown(db, run, spec, plan, class_cost):
    stages=defaultdict(Counter)
    documents=[]
    # Sum once per worker. Its aggregate API spend is already included in class_cost.
    field_usd=0
    if spec.get('fieldReview'):
        from batch_candidate.collection_run import RETRY, skipped_ids
        skipped=skipped_ids(db,run)
        scans={i:(usd,reserved,calls,inputs,outputs) for i,usd,reserved,calls,inputs,outputs in db.execute(
            """SELECT item,sum(spent),sum(held),count(inputs),coalesce(sum(inputs),0),coalesce(sum(outputs),0)
            FROM scan_calls WHERE run=? GROUP BY item""",(run,))}
        for r in db.execute('SELECT * FROM field_work WHERE run=? ORDER BY item',(run,)):
            i=r['item']
            amount=Counter()
            try:
                path=approval.managed_path(i)
                stat=path.stat()
                if path.resolve()!=path or stat.st_nlink!=1:
                    raise ValueError('Unsafe receipt path')
                parts=_receipts(path,stat.st_mtime_ns,stat.st_size,stat.st_ino,stat.st_ctime_ns)
                for k,v in parts.items():
                    amount.update(v)
                    stages[k].update(v)
                if amount['calls']<r['calls']:
                    raise ValueError('Incomplete history')
            except (OSError,sqlite3.Error,TypeError,ValueError,KeyError,AttributeError):
                if r['calls'] or r['held'] or r['spent']:
                    amount['unknown']+=1
                    stages['classification']['unknown']+=1
            # Missing receipts must never erase the durable recorded spend.
            difference=max(0,r['spent']-amount['usd'])
            amount['usd']+=difference
            stages['classification']['usd']+=difference
            field_usd+=r['spent']
            status='skipped' if i in skipped else r['status']
            if status=='active' and r['message']==RETRY:
                status='recovering'
            reserved=r['held']
            if i in scans:
                usd,pending,calls,inputs,outputs=scans[i]
                scan=Counter(usd=usd,calls=calls,apiInputs=inputs,apiOutputs=outputs,unknown=int(bool(pending)))
                stages['ocr'].update(scan)
                amount.update(scan)
                reserved+=pending
            documents.append(dict(item=i,state=status,reserved=reserved,**amount))
    if class_cost[0]>field_usd:
        stages['classification']['usd']+=class_cost[0]-field_usd
    if not spec.get('fieldReview') and spec.get('classModel'):
        for r in db.execute("""SELECT j.item,j.model,c.step,c.inputs,c.outputs FROM verification_jobs j
                JOIN verification_calls c ON j.id=c.job WHERE j.run=?""",(run,)):
            if r['model'].startswith('codex'):
                stages['classification'].update(unknown=1,unpriced=(r['inputs'] or 0)+(r['outputs'] or 0))
    held=class_cost[1]+(sum(s[1] for s in scans.values()) if spec.get('fieldReview') else 0)
    for detail, in db.execute("SELECT detail FROM steps WHERE run=? AND lane='authority'",(run,)):
        reply=json.loads(detail)
        if not reply.get('reused'):
            stages['discovery'].update(codex(reply.get('usageModel',spec.get('model')),reply.get('codexUsage')))
    for lane,field,table,saved in [('codex','model','planner_totals',plan),('investigate','investigator','extra_usage',plan.get('followup',{}))]:
        model=spec.get(field)
        if not model:
            continue
        if spec.get('explore') or lane=='codex' and plan.get('discovery'):
            for detail,i,o in db.execute("""SELECT s.detail,u.input_tokens,u.output_tokens
                    FROM steps s LEFT JOIN exploration_usage u ON u.step=s.id
                    WHERE s.run=? AND s.lane='codex' AND s.status!='auth_rejected'""",(run,)):
                if spec.get('provider')!='responses':
                    stages['discovery'].update(codex(model,json.loads(detail).get('codexUsage')))
                else:
                    a,b,reserve=api_plan.RATES[model]
                    if i is None or o is None:
                        held+=reserve*10_000_000
                        stages['discovery']['unknown']+=1
                    else:
                        stages['discovery']['usd']+=i*round(a*1000)+o*round(b*1000)
            continue
        started=db.execute("SELECT label FROM steps WHERE run=? AND lane=? AND status!='auth_rejected' LIMIT 1",(run,lane)).fetchone()
        signed=started and (started[0] or '').startswith('codex:')
        if spec.get('provider')=='responses' and not signed:
            used=db.execute(f'SELECT input_tokens,output_tokens FROM {table} WHERE run=?',(run,)).fetchone()
            if model in api_plan.RATES:
                a,b,reserve=api_plan.RATES[model]
                if used and None not in used:
                    stages['discovery']['usd']+=used[0]*round(a*1000)+used[1]*round(b*1000)
                elif started:
                    held+=reserve*10_000_000
                    stages['discovery']['unknown']+=1
            elif started or used:
                stages['discovery']['unknown']+=1
        elif saved.get('codexUsage'):
            stages['discovery'].update(codex(saved.get('usageModel',started[0][6:] if signed else model),saved['codexUsage']))
        elif saved.get('tokens') or started and not saved.get('skipped'):
            stages['discovery'].update(unknown=1,unpriced=saved.get('tokens') or 0)
    if spec.get('webProvider'):
        for status,detail in db.execute("SELECT status,detail FROM steps WHERE run=? AND lane='web' AND label=? AND status!='skipped'",
                                        (run,spec['webProvider'])):
            data=json.loads(detail or '{}')
            if status!='ok':
                stages['search']['unknown']+=1
            elif spec['webProvider']=='brave':
                stages['search']['webUSD']+=data.get('estimatedNanoUSD',5000000)
            elif type(data.get('searchCredits')) is int:
                stages['search']['serper']+=data['searchCredits']
            else:
                stages['search']['unknown']+=1
    total=Counter()
    for v in stages.values():
        total.update(v)
    return dict(total=total,reserved=held,stages={k:v for k,v in stages.items() if any(v.values())},
                documents=documents,tariff=spec.get('_costTariff',TARIFF))
