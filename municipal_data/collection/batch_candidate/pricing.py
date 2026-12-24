"""Estimated USD from Responses receipts. Totals are rounded up to whole nanodollars."""
from collections import Counter
import json

DOLLAR=10**9
# Input, output, read. Writes are billed INSTEAD of ordinary input.
RATES={'gpt-6.2-sol':(1000,5000,50),'gpt-6.3-astra':(4000,20000,200),
       'gpt-6.1-terra':(500,2500,25),'gpt-6-luna':(50,250,5)}
TARIFF=dict(rates=RATES,short=272000,long=list(RATES),
            writes=['5/4','5/2'],long_factors=[2,1.5],as_of='2026-12-16')


MODES=('batch','8h','standard')
# Sol Standard and Standard with the 40% background discount, 2026-12-17.
INDIVIDUAL={'standard':(2000,10000,100),'8h':(1200,6000,60)}
# Distinct from the sealed classification tariffs. Standard Responses, 2026-12-20.
SCAN_RATES={'gpt-6-luna':(100,500,10),'gpt-6.1-terra':(1000,5000,50),
            'gpt-6.2-sol':INDIVIDUAL['standard']}
SOL='gpt-6.2-sol'
ASTRA='gpt-6.3-astra'
TERRA='gpt-6.1-terra'
LUNA='gpt-6-luna'


def tariff(mode,model=None):
    if mode=='scan':
        return dict(TARIFF,mode=mode,rates=SCAN_RATES,as_of='2026-12-20')
    if mode=='batch':
        return TARIFF
    if model==ASTRA:
        # Standard and 8h. Seal both possible charges for a Sol conflict review.
        astra={'standard':(8000,40000,400), '8h':(4800,24000,240)}
        return dict(TARIFF, mode=mode, rates={SOL:INDIVIDUAL[mode], ASTRA:astra[mode]}, as_of='2026-12-24')
    if model in (LUNA,TERRA):
        # https://developers.openai.com/api/docs/pricing (Standard, 8h).
        # Leave the exact historical Sol tariff unchanged for receipt replay.
        rates={'standard':{LUNA:SCAN_RATES[LUNA], TERRA:SCAN_RATES[TERRA]},
               '8h':{LUNA:(60,300,6), TERRA:(600,3000,30)}}
        return dict(TARIFF,mode=mode,rates=rates[mode],as_of='2026-12-23')
    return dict(TARIFF,mode=mode,rates={'gpt-6.2-sol':INDIVIDUAL[mode]},as_of='2026-12-17')


def cost(model,inputs,outputs,cached=0,write30=0,write12=0,*,mode='batch'):
    if (not all(type(n) is int and n>=0 for n in (inputs,outputs,cached,write30,write12))
            or cached+write30+write12>inputs):
        raise ValueError('Inconsistent usage')
    a,b,c=tariff(mode,model)['rates'][model]
    if inputs>TARIFF['short']:
        if model not in TARIFF['long']:
            raise ValueError('Unverified long tariff')
        a,b,c=a*2,b*3//2,c*2
    return (4*(a*(inputs-cached)+b*outputs+c*cached)+a*(write30+6*write12)+3)//4


def reserve(model,n,limit,mode='batch',*,short_write=False):
    # Always cover a complete cache miss, all writes and maximum completion.
    if short_write and mode in ('standard','8h'):
        return cost(model,n,limit,write30=n,mode=mode)
    return cost(model,n,limit,write12=n,mode=mode)


def explicit_short_write(body):
    # A breakpoint can override the request's TTL. Never assume a cache hit.
    def compatible(node):
        if isinstance(node,list):
            return all(compatible(x) for x in node)
        if isinstance(node,dict):
            point=node.get('prompt_cache_breakpoint',{})
            return (isinstance(point,dict) and point.get('ttl','30m')=='30m'
                    and all(compatible(x) for x in node.values()))
        return True
    return body.get('prompt_cache_options')==dict(mode='explicit',ttl='30m') and compatible(body)


def committed(db,row,mode):
    # Job detail is frozen at submission. Previous and unmarked intents retain
    # the original 12-hour maximum through interruptions and recovery.
    attempt=db.execute('SELECT detail FROM jobs WHERE id=?',(row['job'],)).fetchone() if mode in ('standard','8h') else None
    short=bool(attempt and json.loads(attempt[0] or '{}').get('cache_write_ttl')=='30m')
    return reserve(row['model'],row['counted'],row['output_limit'],mode,short_write=short)


def receipt(model,body,mode='batch'):
    try:
        if not isinstance(body,dict) or not (body['model']==model or body['model'].startswith(model+'-')):
            return
        u=body['usage']
        a,b=u['input_tokens'],u['output_tokens']
        d=u['input_tokens_details']
        c,w=d['cached_tokens'],d['cache_write_tokens']
        t=d.get('cache_write_tokens_details')
        if not w and t is None:
            t=dict(ttl_30m_tokens=0,ttl_12h_tokens=0)
        x,y=t['ttl_30m_tokens'],t['ttl_12h_tokens']
        amount=cost(model,a,b,c,x,y,mode=mode)
        if not a or type(w) is not int or w!=x+y or u.get('total_tokens',a+b)!=a+b:
            return
        return dict(input=a,ordinary=a-c-w,cached=c,write30=x,write12=y,output=b,cost=amount,
                    net_cache_savings=cost(model,a,b,mode=mode)-amount,long_requests=int(a>TARIFF['short']))
    except (KeyError,TypeError,AttributeError,ValueError):
        return


def from_line(row,mode='batch'):
    try:
        response=json.loads(row['response'])['response']
        return receipt(row['model'],response['body'],mode)
    except (KeyError,TypeError,ValueError):
        return


def totals(rows,mode='batch',*,worker=None):
    counts=Counter()
    for r in rows:
        if not r['job']:
            continue
        counts['requests']+=1
        counts[r['state']+'_requests']+=1
        info=from_line(r,mode)
        if info and r['cost'] is not None:
            counts.update(info)
        elif r['cost']==0:
            counts['rejected_before_inference']+=1
        else:
            counts['unknown']+=1
            counts['reserved']+=(committed(worker,r,mode) if worker is not None else
                                 reserve(r['model'],r['counted'],r['output_limit'],mode))
    return counts
