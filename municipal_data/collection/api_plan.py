"""Optional direct Responses API planning. No tools, stored keys, retries or Codex fallback."""
from datetime import datetime
from http.client import HTTPSConnection, HTTPException
import json
import re
from contextvars import ContextVar
from zoneinfo import ZoneInfo

import codex_plan
import ledger as L

MODEL = 'gpt-5.4-mini'
# Standard USD per million tokens and conservative cents reserved per call.
# 24 kB inputs, no tools, at most 2,400 output tokens. Never guess prices for unfamiliar models.
RATES = {'gpt-5.4-nano':(.20,1.25,1), MODEL:(.75,4.5,3), 'gpt-5.4':(2.5,15,10)}

def allowance(s):
    if s.get('provider')!='responses':
        return 0
    if s.get('explore'):
        import scope
        return scope.EXPLORE_ROUNDS*RATES[s['model']][2]
    return sum(RATES[m][2] for m in (s['model'],s.get('investigator')) if m)

def project_models(key):
    check_key(key)
    connection=HTTPSConnection('api.openai.com',timeout=20)
    try:
        connection.request('GET','/v1/models',headers={'Authorization':'Bearer '+key})
        reply=connection.getresponse()
        L.require(reply.status==200,f'Could not list project models (HTTP {reply.status}). Check key permissions.')
        names={m['id'] for m in json.loads(reply.read(2000000))['data']}
        return [name for name in RATES if name in names]
    except (HTTPException,OSError,KeyError,TypeError,json.JSONDecodeError):
        raise ValueError('Could not read the project model list.') from None
    finally:
        connection.close()

OUTPUT_LIMIT = 1200

# A worker may span many API calls while its operator edits the batch.
live_cutoff=ContextVar('live_cutoff',default=None)

def cutoff_reached(until):
    """An operator stop time in Israel. Legacy date-only stops still mean 00:00."""
    if until=='':
        return False
    L.require(isinstance(until,str) and re.fullmatch(r'\d{4}-\d\d-\d\d(?:T\d\d:\d\d)?',until),
              'Enter a valid API stop date and time in Israel.')
    zone=ZoneInfo('Asia/Jerusalem')
    stop=datetime.fromisoformat(until).replace(tzinfo=zone)
    now=datetime.now(zone)
    if stop.date()<now.date():
        return True
    L.require(datetime.fromtimestamp(stop.timestamp(),zone)==stop,'That time does not exist in Israel.')
    return now.timestamp()>=stop.timestamp()

def check_expiry(until):
    current=live_cutoff.get()
    if current:
        until=current()
    L.require(not cutoff_reached(until),'The API cutoff has passed. Check the stop time in funding settings.')

def check_key(key):
    L.require(isinstance(key,str) and re.fullmatch(r'sk-[a-zA-Z0-9_-]{15,500}',key),
              'Enter a project key for the linked API organization.')

def authorize(body,total):
    key=body.get('apiKey')
    check_key(key)
    balance = body.get('availableCents')
    L.require(body.get('allowAPI') is True and type(balance) is int and balance>=total,
              'Confirm enough unused promotional credit for the planning allowance.')
    return key

class BatchError(ValueError):
    """The provider rejected access or capacity for the shared project."""

class AuthenticationError(BatchError):
    """A definitive rejection before planning started."""

class AccessRejected(BatchError):
    """The provider declined this planning request before generation."""

class CreditExhausted(AccessRejected):
    """An explicit funding rejection, distinct from throttling and authentication."""

CREDIT_CODES=('insufficient_quota','credit_balance_exhausted','billing_hard_limit_reached')

def exhausted(status,code):
    return status in (402,429) and code in CREDIT_CODES

AUTH_PAUSE = 'OpenAI HTTP 401. Search assistance paused. Choose Continue and enter a valid project key.'
LEGACY_AUTH = 'OpenAI API returned HTTP 401. Check access, limits and service status.'

def payload(packet,effort,model=MODEL,*,legacy=False):
    packet = dict(packet, registers=list(packet['registers']))
    params = dict(model=model,store=False,service_tier='default',reasoning=dict(effort=effort),
        instructions=codex_plan.RULES,max_output_tokens=2400 if effort in ('medium','high','xhigh') else OUTPUT_LIMIT,
        text={'format':dict(type='json_schema',name='municipal_plan',strict=True,schema=codex_plan.SHAPE)})
    if 'explore' in packet:
        import exploration
        params['instructions']=exploration.RULES
    if 'investigate' in packet:
        params['instructions']+=' Examine missing evidence, recent failures and any supplied excerpt. Suggest next official indexes only from the supplied IDs. Return a short search lead grounded in this input. No factual verdict or labels.'
        shape=codex_plan.SHAPE
        params['text']['format']['schema']=dict(shape,properties=dict(shape['properties'],lead={'type':'string'}),
                                               required=[*shape['required'],'lead'])
    # Bound input independently of the script or language in publisher labels.
    shape=params['text']['format']['schema']
    while True:
        if not legacy:
            # Rebuild after each size trim. Never mutate the schema shared by concurrent calls.
            ids=[r['id'] for r in packet['registers']]
            items=dict(type='integer',enum=ids) if ids else dict(type='integer')
            routes=dict(type='array',items=items,maxItems=min(12,len(ids)))
            params['text']['format']['schema']=dict(shape,properties=dict(shape['properties'],routes=routes))
        raw = L.encode(dict(params,input=L.encode(packet))).encode()
        if len(raw)<=24000:
            return raw,packet
        L.require(packet['registers'],'Shorten the topic or exclusion list.')
        packet['registers'].pop()

def plan(spec, packet, key, record_usage):
    check_expiry(spec['grantUntil'])
    raw,sent = payload(packet,spec['effort'],spec['model'])
    if hasattr(record_usage,'trace'):
        record_usage.trace('API input',json.loads(raw))
    conn = HTTPSConnection('api.openai.com',timeout=45)
    try:
        L.running()
        conn.request('POST','/v1/responses',body=raw,headers={
            'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        response = conn.getresponse()
        if response.status==401:
            raise AuthenticationError(AUTH_PAUSE)
        if response.status in (402,403,429):
            if not spec.get('_searchFallback'):
                raise BatchError(f'OpenAI API returned HTTP {response.status}. Check access, limits and service status.')
            if response.status==403:
                raise AuthenticationError('OpenAI HTTP 403. Search assistance paused. Check project access and reconnect in Funding.')
            try:
                code=json.loads(response.read(65536))['error']['code']
            except (ValueError,KeyError,TypeError):
                code=None
            if exhausted(response.status,code):
                raise CreditExhausted('The API project reported exhausted credit.')
            raise AccessRejected(f'OpenAI API returned HTTP {response.status}. Check access, limits and service status.')
        if 500<=response.status<600:
            raise BatchError(f'OpenAI API returned HTTP {response.status}. Check access, limits and service status.')
        L.require(response.status==200,f'OpenAI API returned HTTP {response.status}. Check the project key, limits and credit grant.')
        result = json.loads(response.read(512000))
        # An incomplete response can still be billed. Save the counters before validating the plan.
        usage = result['usage']
        n,m = int(usage['input_tokens']),int(usage['output_tokens'])
        record_usage(n,m)
        if hasattr(record_usage,'trace'):
            record_usage.trace('API output',dict(status=result.get('status'),model=result.get('model'),usage=usage,output=[
                x for x in result.get('output',[]) if x.get('type')=='message']))
        L.running()
        return parse_plan(spec,sent,result)
    except (HTTPException,OSError,KeyError,TypeError,json.JSONDecodeError):
        raise ValueError('API planning interrupted or response invalid. Check usage before retrying.') from None
    finally:
        conn.close()


def parse_plan(spec,sent,result):
    # Both a live response and a saved receipt must pass the same plan checks.
    n,m=int(result['usage']['input_tokens']),int(result['usage']['output_tokens'])
    L.require(result.get('status')=='completed','API planning incomplete. No automatic retry.')
    texts = [part['text'] for msg in result['output'] if msg['type']=='message'
             for part in msg['content'] if part['type']=='output_text']
    L.require(len(texts)==1,'No usable API search plan.')
    answer=json.loads(texts[0])
    if 'investigate' in sent:
        lead=answer.pop('lead',None)
        L.require(isinstance(lead,str) and len(lead)<=1600,'Invalid investigation result')
    # Historical replies may contain IDs from outside the request. Never infer
    # their sign or look them up in another city's sources. Keep the raw receipt.
    routes=answer.get('routes') if isinstance(answer,dict) else None
    ignored=[]
    if isinstance(routes,list) and len(routes)<=12 and all(type(n) is int for n in routes):
        allowed={r['id'] for r in sent['registers']}
        ignored=[n for n in routes if n not in allowed]
        answer['routes']=[n for n in routes if n in allowed]
    out = codex_plan.validate(answer,sent,n+m)
    if ignored:
        out['ignored_routes']=ignored
    if 'investigate' in sent:
        out['lead']=lead
    a,b,_=RATES[spec['model']]
    return dict(out,provider='responses',model=result['model'],input_tokens=n,output_tokens=m,
                estimated_usd=round((n*a+m*b)/1_000_000,7))
