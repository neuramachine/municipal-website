"""Resolve a user's collection scope against local evidence. No network or model in preview."""
from contextlib import closing, nullcontext
from datetime import date
import sections
import codex_review
import json
from pathlib import Path
import time
from urllib.parse import unquote, urlsplit, urldefrag

import ledger as L
from bootstrap import survey_tools
from document_links_2020 import extract
import review

GAPS = {'council':['protocols'],'signed_audit':['finance','audit'],'budget_book':['finance'],
        'adoption':['protocols','finance'],'ministry':['finance'],'planning':['planning'],'programme':['work_plans']}
FAMILIES = {'protocols','finance','planning','audit','procurement','work_plans','other'}
LANES = ('process','classify','register','file','store')
DEFAULT = dict(reviewBeforeMerge=False,completeArchive=False,history="",sectional=False,classModel='',classEffort='',workflow='advanced',documents=10,interval=60,budgetCents=0,investigator='',excerpt=False,
               economy=False,families=[],types=[],topics=[],exclude=[],lanes=['process','register','file'],
               start=2023,end=date.today().year,undated=False,gap='',mode='due',seed='',
               limit=10,passes=1,minutes=1440,provider='',grantUntil='',model='',effort='',articles=False,broad=False,fresh=False,onlySeed=False)

def validate(db, args):
    L.require(isinstance(args,dict) and args.keys()<=DEFAULT.keys()|{'city'},'Unknown collection setting')
    s = {**DEFAULT,**args}
    L.require(type(s['reviewBeforeMerge']) is bool and (not s['reviewBeforeMerge'] or
              'classify' in s['lanes'] or 'store' in s['lanes']),'Select classification or pending imports for review.')
    L.require(type(s['completeArchive']) is bool and isinstance(s['history'],str),'Invalid archive options')
    L.require(not s['completeArchive'] or (s['sectional'] and 'classify' in s['lanes']),'Enable classification first.')
    if s['history']:
        L.require(s['completeArchive'] and set(s['lanes'])=={'classify','process','store'}
                  and s['workflow'] in ('complete','quick') and not s['seed'] and not s['model'] and not s['provider'],
                  'History reprocessing only uses local files. Clear the history selection for other work.')
    L.require(type(s['sectional']) is bool,'Invalid sectional review setting')
    L.require(type(s['economy']) is bool and (not s['economy'] or s['completeArchive']),
              'Economy mode requires automatic classification with archive checks.')
    L.require(s['workflow'] in ('complete','quick','scheduled','persistent','continuous','advanced'),'Invalid mode')
    L.require(type(s['excerpt']) is bool and isinstance(s['investigator'],str),'Invalid investigation settings')
    L.require(not s['excerpt'] or s['investigator'],'Select an investigation model before sharing text')
    L.require(not s['investigator'] or s['provider']=='responses','Investigation requires API planning')
    L.require(type(s['budgetCents']) is int and 0<=s['budgetCents']<=10000000,'Invalid API budget')
    city = s.get('city')
    L.require(isinstance(city,str) and city,'Choose one municipality')
    a = db.execute('SELECT * FROM authorities WHERE city=?',(city,)).fetchone()
    L.require(a,'Choose a municipality in the archive scope')
    for key,lo,hi in (('start',2020,date.today().year+1),('end',2020,date.today().year+1),
                      ('documents',1,10000),('interval',5,43200),('limit',1,500),('passes',1,90),('minutes',5,43200)):
        L.require(type(s[key]) is int and lo<=s[key]<=hi,f'Choose {lo}–{hi} for {key}')
    L.require(s['start']<=s['end'],'Choose years in chronological order')
    for key in ('topics','types','exclude','lanes','families'):
        v = s[key]
        L.require(isinstance(v,list) and len(v)<=16 and all(isinstance(t,str) and 1<=len(t.strip())<=80
                  for t in v),'Use up to 16 short entries for '+key)
        s[key] = list(dict.fromkeys(t.strip() for t in v))
    for key in ('model','effort','seed','gap','mode'):
        L.require(isinstance(s[key],str) and len(s[key])<=2200,'Invalid '+key)
    L.require(all(type(s[k]) is bool for k in ('articles','undated','fresh','broad','onlySeed')),'Invalid option')
    L.require(s['lanes'] and set(s['lanes'])<=set(LANES),'Select at least one collection stage')
    L.require(set(s['families'])<=FAMILIES and s['mode'] in ('due','untried','refresh'),'Invalid family or source mode')
    L.require(not s['fresh'] or 'register' in s['lanes'],'New links only requires register checks')
    L.require(not (s['workflow']=='advanced' and s['model'] and s['seed'] and s['limit']==1),'Allow at least two steps to use planning with a starting index')
    if s['workflow']=='quick':
        L.require(set(s['lanes'])-{'register'},'Quick mode needs at least one document stage.')
    if s['workflow']=='scheduled':
        L.require(s['interval'] in (1440,10080,43200),'Select daily, weekly or every 30 days')
    if s['gap']:
        L.require(s['gap'] in GAPS,'Unknown coverage target')
        s['families'] = GAPS[s['gap']]
    L.require(not s['onlySeed'] or s['seed'],'Specify the single starting index')
    if s['seed']:
        from source_registry import approved
        route=db.execute("SELECT * FROM sources WHERE city=? AND kind='register' AND url=?",
                         (city,s['seed'])).fetchone()
        allowed=L.allowed(s['seed'],json.loads(a['hosts'])) or (route and approved(route))
        L.require('register' in s['lanes'] and not urlsplit(s['seed']).fragment and allowed,
                  'Use an approved index URL from the source registry and enable registers')
        conflict = db.execute("""SELECT 1 FROM sources WHERE city=? AND url=? AND
                               (kind!='register' OR status!='ready')""",(city,s['seed'])).fetchone()
        L.require(not conflict,'Use a ready HTML register. Check other or held routes in Sources.')
    L.require(bool(s['model'])==bool(s['effort']),'Choose both a model and effort')
    if 'classify' in s['lanes']:
        import review_model,api_plan
        L.require(isinstance(s['classModel'],str) and (s['classModel'] in review_model.OPTIONS or codex_review.agent(s['classModel']))
                  and s['classEffort'] in review_model.EFFORTS,'Select the classification model and reasoning.')
        L.require('file' not in s['lanes'] or 'process' in s['lanes'],'Classification after download requires text extraction.')
        if codex_review.agent(s['classModel']):
            L.require(not s['economy'],'Codex uses the signed-in allowance. Turn off API reservations.')
        else:
            api_plan.check_expiry(s['grantUntil'])
    else:
        L.require(not (s['classModel'] or s['classEffort']),'Enable classification first.')
    if s['provider']=='responses':
        import api_plan
        L.require(s['model'] in api_plan.RATES and (not s['investigator'] or s['investigator'] in api_plan.RATES) and s['effort'] in ('none','low','medium','high','xhigh'),'Invalid API planner')
        api_plan.check_expiry(s['grantUntil'])
    else:
        L.require(s['provider'] in ('','codex') and (not s['grantUntil'] or 'classify' in s['lanes']),'Invalid planner configuration')
    return s

def years(db,s):
    ys = set(range(s['start'],s['end']+1))
    if s['gap']:
        gaps = {r[0] for r in db.execute('SELECT year FROM gaps WHERE city=? AND kind=? AND closed_by IS NULL',
                                        (s['city'],s['gap']))}
        if 0 in gaps:
            return {y for y in ys if y>=2023}
        return ys & gaps
    return ys

def phrase(s):
    return ' '.join(s.casefold().split())

def eligible(row,s,ys,plan,lane,ignore_topics=False):
    if not ys:
        return False
    hints = set(json.loads(row['hints'])) or {'other'}
    dates = {int(y) for y in json.loads(row['years']) if str(y).isdigit()}
    if (dates and not dates & ys) or (not dates and lane!='register' and not s['undated']):
        return False
    title = phrase(row['title']+' '+unquote(row['url']))
    # Custom types are discovery clues, never new evidence labels. Old saved jobs omit types.
    types = s.get('types',[])
    if (s['families'] or types) and not hints.intersection(s['families']):
        if not any(phrase(t) in title for t in types) and not (types and lane=='register' and s['broad']):
            return False
    text = phrase(title+' '+row.get('reviewed_topics',''))
    if any(phrase(k) in text for k in s['exclude']):
        return False
    return (ignore_topics or (lane=='register' and s['broad']) or not s['topics'] or
            any(phrase(k) in text for k in s['topics']+plan.get('aliases',[])))

def candidates(db,s,plan,seen,planning=False):
    """Rotate stages after each unit so new register links and originals enter this pass."""
    ys = years(db,s)
    selected=set(s['_items']) if s.get('history') else None
    city = s['city']
    if not ys:
        return
    now = time.time()
    if {'register','file'}.intersection(s['lanes']):
        for found in db.execute("""SELECT id,kind,title,url,hints,years,last,due,attempts FROM sources
            WHERE city=? AND status='ready' ORDER BY priority,due,id""",(city,)):
            r = dict(found)
            lane = 'file' if r['kind'] in ('file','article') else 'register'
            if lane=='register' and s['onlySeed']:
                continue  # The one explicit index is scheduled separately by seed_row.
            if lane not in s['lanes'] or (lane,r['id']) in seen:
                continue
            if lane=='file' and s['fresh'] and (not L.run_id.get() or not db.execute(
                    "SELECT 1 FROM sources WHERE id=? AND json_extract(proof,'$.run')=?",
                    (r['id'],L.run_id.get())).fetchone()):
                continue
            if r['kind']=='article' and not s['articles']:
                continue
            if s['mode']=='untried' and r['last'] is not None:
                continue
            if r['due']>now and (s['mode']!='refresh' or r['attempts']):
                continue
            if eligible(r,s,ys,plan,lane):
                yield lane,r
            elif planning and lane=='register' and eligible(r,s,ys,plan,lane,True):
                yield lane,r
    if planning:
        return
    for lane in ('process','classify','store'):
        if lane not in s['lanes']:
            continue
        if 'classify' in s['lanes'] and 'file' in s['lanes'] and lane in ('classify','process'):
            # The scheduler follows this run's new downloads directly. Do not
            # spend its classification budget on unrelated older material.
            continue
        step='initial' if lane=='classify' else lane
        backfill=lane=='classify' and s.get('sectional')
        with closing(L.connect(L.ARCHIVE,'ro')) if backfill else nullcontext() as arc:
            for found in db.execute("""SELECT id,url,title,hints,years,media,step,stage,doc,sha,city FROM items WHERE city=? AND step IN (?,?,?)
                AND (owner IS NULL OR expires<=?) AND NOT EXISTS (SELECT 1 FROM issues
                WHERE entity='item' AND ref=items.id AND category='Storage' AND resolved IS NULL)
                ORDER BY priority,id""",(city,step,'done' if backfill else step,
                        'recover' if backfill and s.get('completeArchive') else
                        'text_check' if lane=='process' and s.get('completeArchive') else step,now)):
                r = dict(found)
                if selected is not None and r['id'] not in selected:
                    continue
                if r['step']=='text_check' and not (r['media'] or '').startswith('application/pdf'):
                    continue
                if not s['articles'] and (r['media'] or '').split(';')[0] in ('text/html','application/xhtml+xml'):
                    continue
                if (lane,r['id']) in seen:
                    continue
                if s['fresh'] and (not L.run_id.get() or not db.execute(
                        "SELECT 1 FROM links WHERE item=? AND city=? AND url=? AND json_extract(proof,'$.run')=?",
                        (r['id'],city,r['url'],L.run_id.get())).fetchone()):
                    continue
                if lane=='store':
                    h = review.record(db,r['id'])
                    label = h[review.winner(h)]['body']
                    r.update(title=label['title'],reviewed_topics=' '.join(label['topics']),
                             years=L.encode([label['dates'][label['year_field']][:4]]))
                if eligible(r,s,ys,plan,lane):
                    if r['step'] in ('done','recover') and not sections.missing(arc,r,s.get('completeArchive')):
                        continue
                    yield lane,r

def seed_row(db,s,seen):
    if not s['seed'] or not years(db,s):
        return None
    route = db.execute("SELECT * FROM sources WHERE city=? AND kind='register' AND url=?",(s['city'],s['seed'])).fetchone()
    if not route:
        return {'id':0,'kind':'register','url':s['seed'],'title':'Starting index'}
    if route['status']!='ready' or ('register',route['id']) in seen:
        return None
    if s['mode']=='untried' and route['last'] is not None:
        return None
    if route['due']>time.time() and (s['mode']!='refresh' or route['attempts']):
        return None
    return dict(route)

def preview(db,s):
    largest=unreadable=topicCount=0
    topicEstimate=0
    counts = {k:0 for k in s['lanes']}
    sample = []
    seed = seed_row(db,s,set())
    if seed:
        counts['register']+=1
        sample.append(dict(lane='register',title='Starting index',url=seed['url'],id=seed['id']))
    for lane,r in candidates(db,s,{},set()):
        if lane=='register' and seed and r['id']==seed['id']:
            continue
        counts[lane]+=1
        if s.get('history') and lane=='classify':
            try:
                item=L.get(db,'items',r['id'])
                units=sections.units(item,True)
                plan=sections.economy_plan(item,s) if s.get('economy') else None
                if plan:
                    topicCount+=1
                    topicEstimate+=plan['estimate']
                else:
                    largest=max(largest,min(1,units) if s.get('economy') else units)
            except (ValueError,OSError):
                unreadable+=1
        if len(sample)<6:
            sample.append(dict(lane=lane,title=r['title'],url=r['url'],id=r['id']))
    return dict(counts=counts,sample=sample,largest=largest,unreadable=unreadable,topicCount=topicCount,
                topicEstimate=topicEstimate,years=sorted(years(db,s)),turns=int(bool(s['model']))+int(bool(s.get('investigator'))),
                maximum=s['limit']*s['passes'])

def navigation(db,s):
    """Only literal official links from the saved starting page can become new routes."""
    if not s['seed'] or s['onlySeed']:
        return []
    row = db.execute("""SELECT id,sha FROM sources WHERE city=? AND kind='register' AND url=?
                        AND status='ready'""",(s['city'],s['seed'])).fetchone()
    if not row or not row['sha']:
        return []
    event = db.execute("""SELECT info FROM events WHERE entity='source' AND ref=? AND action='checked'
                        ORDER BY id DESC LIMIT 1""",(row['id'],)).fetchone()
    if not event:
        return []
    receipt = json.loads(event[0])['receipt']
    path = Path(receipt['path']).resolve()
    L.require(path.is_relative_to(L.STATE.resolve()) and L.digest(path)==row['sha']==receipt['sha256'],
              'Recheck starting page snapshot')
    hosts = json.loads(db.execute('SELECT hosts FROM authorities WHERE city=?',(s['city'],)).fetchone()[0])
    known = {r[0] for r in db.execute("SELECT url FROM sources WHERE city=?",(s['city'],))}
    tools = survey_tools()
    out = []
    for link in extract(path.read_bytes(),receipt['final_url'],hosts)['items']:
        u = urldefrag(link['resolved_url']).url
        if link['route_kind']!='page' or u in known or not L.allowed(u,hosts) or L.domain(u)!=L.domain(s['seed']):
            continue
        known.add(u)
        title = link['publisher_link_text'][:240]
        hints = tools.register_types(title,u)
        dates = tools.YEARS.findall(title) or tools.url_year_cues(u)
        item = dict(id=-len(out)-1,url=u,title=title,hints=L.encode(hints),years=L.encode(dates),
                    proof={'parent':row['id'],'receipt':receipt,'pointer':link})
        out.append(item)
        if len(out)>=120:
            break
    return out

def plan_inputs(db,s,seen):
    ys = years(db,s)
    new = {r['id']:r for r in navigation(db,s) if eligible(r,s,ys,{},'register',True)}
    pool = list(new.values())
    for lane,r in candidates(db,s,{},seen,True):
        if lane=='register':
            pool.append(r)
        if len(pool)>=200:
            break
    pool.sort(key=lambda r:not eligible(r,s,ys,{},'register'))
    regs = [dict(id=r['id'],title=r['title'][:120],path=unquote(urlsplit(r['url']).path)[:130])
            for r in pool[:100]]
    return dict(city=s['city'],topics=s['topics'],document_types=s.get('types',[]),exclude=s['exclude'],families=s['families'],
                years=sorted(ys),target=s['gap'],registers=regs),new

def record_routes(db,s,plan,new):
    # A plan may rank known IDs. It cannot supply an arbitrary URL, host or evidence.
    hosts = json.loads(db.execute('SELECT hosts FROM authorities WHERE city=?',(s['city'],)).fetchone()[0])
    ys = years(db,s)
    ranked = []
    for key in plan['routes']:
        if key>0:
            ranked.append(key)
            continue
        r = new[key]
        if eligible(r,s,ys,plan,'register'):
            ident = L.add_source(db,s['city'],'register',r['url'],r['title'],json.loads(r['hints']),
                          json.loads(r['years']),'publisher_navigation',r['proof'],hosts)
            if ident:
                ranked.append(ident)
    return {**plan,'routes':ranked}
