"""Resolve a user's collection scope against local evidence. No network or model in preview."""
from contextlib import closing, nullcontext
from datetime import date
from functools import lru_cache
import sections
import archive_review
import codex_review
import json
import mimetypes
from pathlib import Path
import time
from bs4 import BeautifulSoup
from urllib.parse import unquote, urlsplit, urldefrag

import ledger as L
import intake
import publisher_context
from bootstrap import survey_tools
from document_links_2020 import extract
import review

GAPS = {'council':['protocols'],'signed_audit':['finance','audit'],'budget_book':['finance'],
        'adoption':['protocols','finance'],'ministry':['finance'],'planning':['planning'],'programme':['work_plans']}
FAMILIES = {'protocols','finance','planning','audit','procurement','work_plans','other'}
LANES = ('process','classify','register','file','store')
AGENT_CODEX_MODEL='codex:gpt-6.2-sol'
EXPLORE_ROUNDS=4
DEFAULT = dict(archiveMode='manual',archiveOnly=False,finishSaved=False,webProvider='',webQuery='',reviewBeforeMerge=False,completeArchive=False,history="",sectional=False,classModel='',classEffort='',workflow='advanced',documents=10,interval=60,budgetCents=0,investigator='',excerpt=False,
               fieldReview=False,agentReview=False,codexFallback=False,backgroundReview=False,scanOcr=False,paidOcr=False,ocrMode="after",economy=False,families=[],types=[],topics=[],exclude=[],lanes=['process','register','file'],
               start=2023,end=date.today().year,undated=False,requireYear=False,gap='',mode='due',seed='',webCacheDays=7,
               limit=10,passes=1,minutes=1440,provider='',grantUntil='',model='',effort='',articles=False,broad=False,fresh=False,onlySeed=False)

def validate(db, args):
    L.require(isinstance(args,dict) and args.keys()<=DEFAULT.keys()|{'city','startAt','catalogueModel','explore','outsideWeb','publisherNetwork'},'Unknown collection setting')
    s = {**DEFAULT,**args}
    if (s['webProvider'] or s['workflow'] in ('complete','quick')) and 'mode' not in args:
        s['mode']='new'
    L.require(type(s['fieldReview']) is bool,'Unknown classification workflow')
    L.require(type(s['agentReview']) is bool and (not s['agentReview'] or s['fieldReview']),
              'Source agent requires verified fields and operator approval')
    L.require('catalogueModel' not in s or s['agentReview'] and
              (s['classModel'], s['catalogueModel']) in (('gpt-6.2-sol','gpt-6.2-sol'),
                                                         (AGENT_CODEX_MODEL,'gpt-6.2-sol'),
                                                         ('gpt-6.2-sol','gpt-6-luna'),
                                                         ('gpt-6.2-sol','gpt-6.1-terra'),
                                                         (AGENT_CODEX_MODEL,'gpt-6-luna'),
                                                         (AGENT_CODEX_MODEL,'gpt-6.1-terra'),
                                                         (AGENT_CODEX_MODEL,AGENT_CODEX_MODEL)),
              'The PDF catalogue model must match the Source Agent provider.')
    L.require(type(s['codexFallback']) is bool and (not s['codexFallback'] or
              s['agentReview'] and s['classModel']=='gpt-6.2-sol'),
              'API first requires Source Agent with API classification.')
    L.require(type(s['backgroundReview']) is bool and (not s['backgroundReview'] or
              s['agentReview'] and s['classModel']=='gpt-6.2-sol'),
              'Discounted background review requires API classification with Source Agent.')
    L.require(type(s['scanOcr']) is bool and (not s['scanOcr'] or s['agentReview']),
              'Automatic local scan search requires Source Agent.')
    L.require(type(s['paidOcr']) is bool and (not s['paidOcr'] or s['scanOcr']
              and type(s['budgetCents']) is int and s['budgetCents']>0),
              'Paid OCR requires local scan search and a positive API spending limit.')
    # Earlier runs authorized scan checks only after classification.
    L.require(s['ocrMode']=='after' or s['scanOcr'] and
              (s['ocrMode']=='local' and not s['paidOcr'] or
               s['ocrMode'] in ('targeted','full') and s['paidOcr']),
              'Choose local OCR or authorize paid scan checks.')
    L.require(not s['agentReview'] or s['workflow'] in ('complete','quick','advanced','calendar'),
              'Supervised Source Agent requires a finite run. Turn off repeating collection.')
    L.require(s['archiveMode'] in ('manual','verified','eligible') and
              (s['archiveMode']=='manual' or s['agentReview']), 'Unknown automatic archive policy')
    if s['fieldReview']:
        signed = s['agentReview'] and s['classModel']==AGENT_CODEX_MODEL
        L.require('classify' in s['lanes'] and s['reviewBeforeMerge'] and not s['economy']
                  and (signed or s['classModel']=='gpt-6.2-sol') and s['classEffort']=='low'
                  and s['completeArchive'],
                  'Choose Sol Low and the review-before-import workflow.')
    L.require(type(s['reviewBeforeMerge']) is bool and (not s['reviewBeforeMerge'] or
              'classify' in s['lanes'] or 'store' in s['lanes']),'Select classification or pending imports for review.')
    L.require(type(s['completeArchive']) is bool and isinstance(s['history'],str),'Invalid archive options')
    L.require(not s['completeArchive'] or (s['sectional'] and 'classify' in s['lanes']),'Enable classification first.')
    # Older saved runs never gain permission to spend on the local backlog.
    L.require(type(s['finishSaved']) is bool and (not s['finishSaved'] or
              s['completeArchive'] and not (s['onlySeed'] or s['fresh']) and s['mode']!='untried'
              and ('file' in s['lanes'] or s['agentReview'] and set(s['lanes'])=={'process','classify'}
                   and not any(s[k] for k in ('seed','provider','model','webProvider','history')))),
              'Use full collection or saved-only Source Agent processing to finish matching documents.')
    if s['history']:
        L.require(s['completeArchive'] and set(s['lanes'])=={'classify','process','store'}
                  and s['workflow'] in ('complete','quick') and not s['seed'] and not s['model'] and not s['provider'],
                  'History reprocessing only uses local files. Clear the history selection for other work.')
    L.require(type(s['sectional']) is bool,'Invalid sectional review setting')
    L.require(type(s['economy']) is bool and (not s['economy'] or s['completeArchive']),
              'Economy mode requires automatic classification with archive checks.')
    L.require(s['workflow'] in ('complete','quick','scheduled','persistent','continuous','advanced','calendar'),'Invalid mode')
    if s['workflow']=='calendar':
        L.require(type(s.get('startAt')) is int and time.time()<s['startAt']<253000000000,
                  'Choose a future date and time, then preview again.')
    else:
        L.require('startAt' not in args,'Select a future start to use this date.')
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
    L.require(type(s.get('outsideWeb',False)) is bool,'Invalid web search mode.')
    if s.get('outsideWeb'):
        L.require(s['webProvider'] and s['workflow']=='complete' and s['mode']=='new'
                  and s['provider']=='codex' and s['model'] and s['effort']=='low'
                  and (not s['lanes'] or set(s['lanes'])=={'file','process','classify'} and s['agentReview']
                       and s.get('catalogueModel')=='gpt-6.2-sol')
                  and not (s['finishSaved'] or s['seed'] or s['onlySeed'] or s['history'] or s.get('explore')
                           or s['investigator'] or s['articles'] or s['fresh']),
                  'Outside search requires low-effort Codex screening and Source Agent for shortlisted documents.')
    L.require((s['lanes'] or s.get('outsideWeb')) and set(s['lanes'])<=set(LANES),'Select at least one collection stage')
    # Pin the expenditure purpose once. Older saved runs have no such field and
    # retain their original selection, including in-progress paid continuations.
    L.require(type(s['archiveOnly']) is bool and (not s['archiveOnly'] or
              s['agentReview'] and s['history']), 'Archive-only selection requires a saved-file Source Agent run.')
    if s['agentReview']:
        historical = s['archiveOnly'] or s['finishSaved'] and 'file' not in s['lanes']
        s['_archiveScope'] = 'enrich' if historical else 'new'
    if 'requireYear' not in args and s['agentReview'] and 'file' in s['lanes']:
        s['requireYear']=True
    L.require(type(s['requireYear']) is bool and (not s['requireYear'] or s['agentReview']),
              'Verified year filtering requires Source Agent.')
    L.require(set(s['families'])<=FAMILIES and s['mode'] in ('new','due','untried','refresh'),'Invalid family or source mode')
    L.require(type(s['webCacheDays']) is int and 0<=s['webCacheDays']<=365,
              'Choose 0–365 days between identical paid searches.')
    L.require(not s['fresh'] or 'register' in s['lanes'],'New links only requires register checks')
    L.require(not (s['workflow']=='advanced' and s['model'] and s['seed'] and s['limit']==1),'Allow at least two steps to use planning with a starting index')
    if s['workflow']=='quick':
        L.require(set(s['lanes'])-{'register'},'Quick mode needs at least one document stage.')
    if s['workflow']=='scheduled':
        L.require(s['interval'] in (1440,10080,43200),'Select daily, weekly or every 30 days')
    if s['gap']:
        L.require(s['gap'] in GAPS,'Unknown coverage target')
        s['families'] = GAPS[s['gap']]
    L.require(s['webProvider'] in ('','serper','brave') and isinstance(s['webQuery'],str)
              and len(s['webQuery'])<=200,'Choose a search provider and up to 200 characters.')
    if s['webProvider']:
        L.require(s.get('outsideWeb') or 'file' in s['lanes'] and not s['onlySeed'] and not s['history'],
                  'Web search requires downloads and cannot be combined with a single index.')
        import web_discovery
        web_discovery.query(db,s)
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
    L.require(type(s.get('explore',False)) is bool,'Invalid exploration setting')
    if s.get('explore'):
        L.require(s['lanes']==['register'] and s['workflow']=='complete' and s['mode']=='new'
                  and s['seed'] and not (s['onlySeed'] or s['history'] or s['investigator'] or s['webProvider'])
                  and s['model'] and s['provider'] in ('responses','codex'),
                  'Explore official sources needs a starting index, search assistance and a single links-only run.')
    if 'classify' in s['lanes']:
        import review_model,api_plan
        L.require(s['fieldReview'] or isinstance(s['classModel'],str) and (s['classModel'] in review_model.OPTIONS or codex_review.agent(s['classModel']))
                  and s['classEffort'] in review_model.EFFORTS,'Select the classification model and reasoning.')
        L.require('file' not in s['lanes'] or 'process' in s['lanes'],'Classification after download requires text extraction.')
        if codex_review.agent(s['classModel']):
            L.require(not s['economy'],'Codex uses the signed-in allowance. Turn off API reservations.')
        if s['codexFallback']:
            api_plan.cutoff_reached(s['grantUntil'])  # Validate even when starting on Codex.
        elif s['paidOcr'] or not codex_review.agent(s['classModel']):
            api_plan.check_expiry(s['grantUntil'])
    else:
        L.require(not (s['classModel'] or s['classEffort']),'Enable classification first.')
    if s['provider']=='responses':
        import api_plan
        L.require(s['model'] in api_plan.RATES and (not s['investigator'] or s['investigator'] in api_plan.RATES) and s['effort'] in ('none','low','medium','high','xhigh'),'Invalid API planner')
        if not s['codexFallback']:
            api_plan.check_expiry(s['grantUntil'])
    else:
        L.require(s['provider'] in ('','codex') and (not s['grantUntil'] or 'classify' in s['lanes']),'Invalid planner configuration')
    L.require(type(s.get('publisherNetwork',False)) is bool and (not s.get('publisherNetwork')
              or discover(s) and not (s.get('investigator') or s['fresh'] or s['seed'] or s.get('outsideWeb'))
              and s['mode'] in ('new','due','refresh') and s['passes']==1),
              'Publisher research needs a complete signed-in discovery run from the municipal homepage.')
    if s.get('publisherNetwork') and 'classify' in s['lanes']:
        L.require(s['agentReview'] and s.get('catalogueModel')=='gpt-6.2-sol',
                  'Choose Source Agent with Sol Low for all PDFs to review other publishers.')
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

def coverage_targets(db,s,ys):
    """Newest open coverage cells in scope. Zero denotes a cross-year gap."""
    targets=[]
    for kind,year in db.execute('SELECT kind,year FROM gaps WHERE city=? AND closed_by IS NULL',(s['city'],)):
        if kind not in GAPS or (s['gap'] and kind!=s['gap']):
            continue
        if s['families'] and not set(s['families']).intersection(GAPS[kind]):
            continue
        for y in ys:
            if year==y or (year==0 and y>=2023):
                targets.append((y,kind))
    return sorted(targets,key=lambda pair:(-pair[0],pair[1]))

def known_listing(db,arc,city,url,source):
    """New-only scheduling hint. Never merge hosts, files or publisher evidence."""
    address=urlsplit(url)
    if not source or not address.hostname or address.netloc!=address.hostname:
        return False
    domain=L.domain(url)
    host=domain if address.hostname.startswith('www.') else 'www.'+domain
    other=address._replace(netloc=host).geturl()
    archived=arc.execute("""SELECT u.metadata_json,d.sha256,d.retrieval_status FROM source_urls u
        JOIN documents d ON d.id=u.document_id WHERE u.url=? AND d.municipality=?""",(other,city)).fetchone()
    if archived and archived[2]=='sealed_not_opened':
        return False
    hashes={r[0] for r in db.execute(f"""SELECT i.sha FROM links l JOIN items i ON i.id=l.item
        WHERE l.city=? AND l.url=? AND i.city=l.city AND NOT {L.attachment_page('i')}""",(city,other))}
    if archived:
        hashes.add(archived[1])
    if len(hashes)!=1 or not all(hashes):
        return False  # No original or a path reused for multiple editions.
    row=db.execute("""SELECT s.proof,a.home FROM sources s JOIN authorities a USING(city)
        WHERE s.id=? AND s.city=? AND s.url=? AND s.kind='file' AND s.origin='register'""",
        (source,city,url)).fetchone()
    if not row or L.domain(row['home'])!=domain:
        return False
    try:
        proof=json.loads(row['proof'])
        pointer=proof['pointer']
        title=pointer['publisher_link_text']
        page=urlsplit(L.request_url(proof['receipt']['final_url']))
        if (page.netloc!=address.hostname or not title.strip()
                or urldefrag(pointer['resolved_url']).url!=url):
            return False
        alternate=page._replace(netloc=host).geturl()
        if archived:
            saved=json.loads(archived[0] or '{}')
            if (saved.get('source_url')==other and saved.get('publisher_link_text')==title
                    and L.request_url(saved.get('discovery_page') or '')==alternate):
                return True
        # An archive may cite a different discovery route. Use the actual
        # municipal listings on both hosts, bound to their current captures.
        if (address.scheme!='https' or page.scheme!='https' or
                not db.execute("SELECT 1 FROM sqlite_master WHERE name='publication_members'").fetchone()):
            return False
        def captions(target,base):
            return {caption for caption, in db.execute("""
                SELECT m.title FROM publication_members m JOIN sources s ON s.id=m.register
                AND s.city=m.city AND s.sha=m.capture AND s.kind='register' AND s.status='ready'
                WHERE m.city=? AND m.url=? AND m.base=?""",(city,target,base))}
        return captions(url,page.geturl())==captions(other,alternate)=={title}
    except (TypeError,AttributeError,KeyError,ValueError):
        return False


def known_url(db,arc,city,url,source=None):
    # Preserve query parameters including publisher version numbers. An untried
    # lead alone is never proof of a capture, nor is a URL proof of identical bytes.
    return any(db.execute(f'''SELECT 1 FROM links l WHERE l.city=? AND l.url=?
                               AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id=l.item
                                               AND {L.attachment_page('i')}) LIMIT 1''',
                          (city,u)).fetchone()
               or arc.execute('SELECT 1 FROM source_urls WHERE url=?',(u,)).fetchone()
               for u in L.url_spellings(url)) or known_listing(db,arc,city,url,source)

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

def file_decision(db,arc,r,s,ys,plan,now):
    """One reason per link, shared by previews, dispatch and Results."""
    decision=delivery_decision(db,arc,r,s,ys,plan,now)
    if (decision=='fetch' and r['kind']=='file' and r.get('origin')=='register'
            and not json.loads(r['years'])):
        year=intake.saved_listing_year(db,s['city'],r['url'])
        if year is not None and year not in ys:
            return 'year'
    return decision

def missing_delivery(db,ident):
    event=db.execute("""SELECT json_extract(info,'$.http_status') FROM events
        WHERE entity='source' AND ref=? AND action IN ('failure','checked','unchanged')
        ORDER BY id DESC LIMIT 1""",(ident,)).fetchone()
    return bool(event and event[0] in (404,410))


def relisted(db,city,row):
    """An unchanged listing or a new footer is not evidence of a restored link."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='publication_members'").fetchone():
        return False
    for parent,digest in db.execute("""SELECT DISTINCT m.register,m.capture FROM publication_members m
            JOIN sources p ON p.id=m.register AND p.city=m.city AND p.sha=m.capture
            WHERE m.city=? AND m.url=? AND p.status='ready' AND p.attempts=0 AND p.last>?""",
            (city,row['url'],row['last'])):
        # Walk back from the current edition to the last one before the failure.
        # An intervening removal or a new publisher index is a fresh lead.
        captures=db.execute("""SELECT at,json_extract(info,'$.receipt.sha256') FROM events
                WHERE entity='source' AND ref=? AND action='checked' ORDER BY id DESC""",(parent,))
        latest=captures.fetchone()
        if not latest or latest[0]<=row['last'] or latest[1]!=digest:
            continue
        first_seen=latest[0]
        for at,sha in captures:
            if not sha:
                break
            if not db.execute("""SELECT 1 FROM publication_members WHERE city=? AND url=?
                    AND register=? AND capture=?""",(city,row['url'],parent,sha)).fetchone():
                return True
            if at<=row['last']:
                break
            first_seen=at
        else:
            # A second menu in the same burst often repeats the same dead links.
            if first_seen>=row['due']:
                return True
    return False


def awaiting_relisting(db,s,row):
    return (s['mode']=='new' and row['kind']=='file' and row['origin']=='register' and row['attempts']
            and missing_delivery(db,row['id']) and not relisted(db,s['city'],row))


def delivery_decision(db,arc,r,s,ys,plan,now):
    if r['kind']=='article' and not s['articles']:
        return 'articles'
    if not json.loads(r['years']) and not s['undated']:
        return 'undated'
    if not eligible(r,s,ys,plan,'file'):
        dates={int(y) for y in json.loads(r['years']) if str(y).isdigit()}
        return 'year' if dates and not dates & ys else 'filters'
    if s['mode']=='untried' and r['last'] is not None:
        return 'tried'
    if s['mode']=='new' and known_url(db,arc,s['city'],r['url'],r.get('id')):
        return 'known'
    if awaiting_relisting(db,s,r):
        return 'blocked'
    # Never bypass publisher backoff or shorten an actual HTTP check interval.
    if r['due']>now and r['attempts']:
        return 'retry'
    if s['mode']=='refresh' or r['due']<=now:
        return 'fetch'
    if r['last'] is not None or r['origin']!='register':
        return 'scheduled'
    # A new register link can have a 14-day delay solely because its URL
    # was seen before. Reuse captured bytes, or fetch a missing original to
    # verify its hash before filling gaps. A URL is never evidence of identity.
    local=db.execute("""SELECT i.id,i.city,i.step FROM items i JOIN links l ON l.item=i.id
        WHERE l.city=? AND l.url=? ORDER BY i.id DESC LIMIT 1""",(s['city'],r['url'])).fetchone()
    if local and (local['city']!=s['city'] or local['step'] not in ('done','recover','process','initial','text_check')):
        return 'review'
    row=arc.execute("""SELECT d.municipality,d.retrieval_status,d.metadata_json,d.text_pages,d.sha256
        FROM source_urls u JOIN documents d ON d.id=u.document_id WHERE u.url=?""",(r['url'],)).fetchone()
    if row:
        if row['municipality']!=s['city'] or row['retrieval_status']=='sealed_not_opened':
            return 'protected'
        meta=json.loads(row['metadata_json'] or '{}')
        if s.get('_archiveScope') == 'new' or defer_topics(s,row,meta):
            return 'deferred'
        year=archive_review.document_year(meta)
        if s.get('finishSaved') and year and year not in ys:
            return 'archiveYear'
        if (row['retrieval_status'] in ('archive_original_only','archive_verified_passages')
                or row['text_pages'] and not archive_review.gaps(meta)):
            return 'complete'
    if not s.get('finishSaved'):
        return 'deferred'
    if local or (row and db.execute("SELECT 1 FROM items WHERE sha=?",(row['sha256'],)).fetchone()):
        return 'local'
    return 'fetch'


def excluded(report,group,reason,due=None):
    if report is None:
        return
    counts=report.setdefault(group,{})
    counts[reason]=counts.get(reason,0)+1
    if due:
        report['nextCheck']=min(due,report.get('nextCheck',due))


def candidates(db,s,plan,seen,planning=False,*,dispatch=False,skipped=None,report=None):
    """Rotate stages after each unit so new register links and originals enter this pass."""
    ys = years(db,s)
    selected=set(s['_items']) if s.get('history') else None
    if not ys:
        return
    if s.get('outsideWeb'):
        # Only the pinned search results can start a chain. pipeline_next handles
        # extraction and classification of that delivery without a backlog sweep.
        for key,url in plan.get('externalFiles',{}).items():
            ref=int(key)
            if ('file',ref) in seen:
                continue
            row=dict(L.get(db,'sources',ref))
            proof=json.loads(row['proof'])
            if (row['city']==s['city'] and row['url']==url and row['kind']=='file'
                    and row['origin']=='external_shortlist' and row['status']=='check'
                    and proof['run']==L.run_id.get() and not row['last']):
                yield 'file',row
        return
    now = time.time()
    if s.get('_publisherRefs') and not planning:
        import publisher_network
        yield from publisher_network.candidates(db,s,seen)
    if {'register','file'}.intersection(s['lanes']):
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            yield from source_candidates(db,arc,s,ys,plan,seen,planning,now,dispatch,skipped,report)
    if planning:
        return
    yield from saved_candidates(db,s,ys,plan,seen,selected,now,dispatch,report)


def file_directory(url):
    """Scope a missing-file cluster to one exact non-root publisher directory."""
    u=urlsplit(url)
    folder,_,name=u.path.rpartition('/')
    if not folder or not name or u.query or u.fragment:
        return None
    return (u.scheme,u.netloc,folder)


def local_toggle(link):
    """An unlabeled control targeting an in-page panel is not a menu destination."""
    tag=link.get('raw_start_tag','')
    if link.get('publisher_link_text') or link.get('title_attribute') or 'toggle' not in tag.lower():
        return False
    anchor=BeautifulSoup(tag,'html.parser').find('a')
    if not anchor or anchor.get('aria-label') or anchor.has_attr('download'):
        return False
    return any(name.startswith('data-') and name.endswith('-toggle') for name in anchor.attrs) and any(
        name.startswith('data-') and name.endswith('-target') and value.startswith('#') and len(value)>1
        for name,value in anchor.attrs.items())


def media_resource(url):
    media,_=mimetypes.guess_type(urlsplit(url).path)
    return bool(media and media.startswith(('audio/','video/','image/')))


def saved_toggle(db,row):
    if row['origin']=='publisher_navigation' and media_resource(row['url']):
        return True
    if row['origin']!='publisher_navigation' or row['title']:
        return False
    proof=db.execute("SELECT json_extract(proof,'$.pointer') FROM sources WHERE id=? AND sha IS NULL",(row['id'],)).fetchone()
    return bool(proof and proof[0] and local_toggle(json.loads(proof[0])))


def source_candidates(db,arc,s,ys,plan,seen,planning,now,dispatch,skipped=None,report=None):
    # The scheduler needs one candidate per lane, except ranked registers.
    # Avoid reopening archive metadata for every link after finding a file.
    found_file=False
    city=s['city']
    if s.get('explore'):
        # The seed is handled separately. Do not silently sweep unrelated due indexes.
        for ident in plan.get('routes',[]):
            if ('register',ident) in seen:
                continue
            r=L.get(db,'sources',ident)
            if (r['city']==city and r['kind']=='register' and r['status']=='ready' and
                    r['due']<=now and eligible(r,s,ys,plan,'register') and not saved_toggle(db,r)):
                yield 'register',r
        return
    rows=db.execute("""SELECT id,kind,title,url,hints,years,last,due,attempts,origin FROM sources
        WHERE city=? AND status='ready' ORDER BY priority,due,id""",(city,))
    order=publisher_context.ranks(db,s,ys)
    if s.get('webProvider') or s['mode']=='new':
        gaps={(year,family) for year,kind in coverage_targets(db,s,ys) for family in GAPS[kind]}
        def rank(row):
            dates=ys.intersection(int(y) for y in json.loads(row['years']) if str(y).isdigit())
            families=json.loads(row['hints'])
            # Keep the established priority and due order for ties.
            return (-max(dates,default=0),not any((y,f) in gaps for y in dates for f in families))
        rows=sorted(rows,key=rank)
    if order:
        rows=sorted(rows,key=lambda row:order.get(row['url'],0))
    if dispatch and '_sourceStart' in s:
        rows=sorted(rows,key=lambda r:r['kind']=='file' and r['id']<=s['_sourceStart'])
    for found in rows:
        r = dict(found)
        lane = 'file' if r['kind'] in ('file','article') else 'register'
        if lane=='register' and s['onlySeed']:
            continue  # The one explicit index is scheduled separately by seed_row.
        if lane not in s['lanes'] or (lane,r['id']) in seen:
            continue
        if s.get('_coolingHosts') and intake.urlsplit(r['url']).hostname in s['_coolingHosts']:
            continue
        if lane=='file' and found_file:
            continue
        if lane=='file' and s['fresh'] and (not L.run_id.get() or not db.execute(
                "SELECT 1 FROM sources WHERE id=? AND json_extract(proof,'$.run')=?",
                (r['id'],L.run_id.get())).fetchone()):
            continue
        if lane=='file':
            decision=file_decision(db,arc,r,s,ys,plan,now)
            if decision=='known' and skipped is not None:
                skipped.add(r['id'])
            if decision=='fetch' and (r['due']<=now or s['mode']=='refresh' or s.get('finishSaved')):
                found_file=dispatch and not (s.get('_missingDirectories') and
                    r['kind']=='file' and file_directory(r['url']) in s['_missingDirectories'])
                yield lane,r
            elif report is not None:
                reason='scheduled' if decision=='fetch' else decision
                timed=reason in ('scheduled','retry')
                if timed and s['mode']=='new' and known_url(db,arc,city,r['url'],r['id']):
                    reason,timed='known',False
                excluded(report,'links',reason,r['due'] if timed else None)
            continue
        if s['mode']=='untried' and r['last'] is not None:
            excluded(report,'indexes','tried')
            continue
        if r['due']>now and (s['mode']!='refresh' or r['attempts']):
            if report is not None:
                if eligible(r,s,ys,plan,lane):
                    excluded(report,'indexes','retry' if r['attempts'] else 'scheduled',r['due'])
                else:
                    excluded(report,'indexes','filters')
            continue
        if saved_toggle(db,r):
            excluded(report,'indexes','filters')
            continue
        selected=lane=='register' and r['id'] in plan.get('discovery',{}).get('routes',[])
        # A navigation page may have a generic title. Files keep every requested filter.
        selection=dict(s,topics=[],families=[],types=[]) if selected else s
        if eligible(r,selection,ys,plan,lane):
            yield lane,r
        elif planning and lane=='register' and eligible(r,s,ys,plan,lane,True):
            yield lane,r
        else:
            excluded(report,'indexes','filters')


    if discover(s) and not planning:
        # Verified frames are fetched directly. Do not spend a model turn on them.
        for r in embedded_indexes(db,s,seen):
            if eligible(r,s,ys,plan,'register'):
                yield 'register',r
                if dispatch:
                    break


@lru_cache(maxsize=128)
def _published_indexes(path,digest,final,hosts):
    # Cache only the small set of pointers, never the page or the permission.
    raw=path.read_bytes()
    L.require(L.sha(raw)==digest,'Embedded source changed.')
    return {(urldefrag(url).url,L.encode(pointer))
            for kind,url,_,pointer in intake.entries(raw,dict(kind='register'),final,hosts)
            if kind=='register'}


def embedded_indexes(db,s,seen):
    """Only pending, never attempted publisher embeds. No change during preview."""
    city=s['city']
    hosts=json.loads(db.execute('SELECT hosts FROM authorities WHERE city=?',(city,)).fetchone()[0])
    for row in db.execute("""SELECT * FROM sources WHERE city=? AND status='check' AND kind='register'
                            AND origin='register' AND last IS NULL AND attempts=0 ORDER BY id""",(city,)).fetchall():
        if ('register',row['id']) in seen or not L.allowed(row['url'],hosts):
            continue
        proof=json.loads(row['proof'])
        if (proof.get('pointer',{}).get('tag') not in ('iframe','a') or 'registry' in proof
                or not proof.get('parent') or not proof.get('receipt')):
            continue
        parent=db.execute("SELECT * FROM sources WHERE id=? AND city=? AND kind='register' AND status='ready'",
                          (proof['parent'],city)).fetchone()
        if not parent or not parent['sha'] or not L.allowed(parent['url'],hosts):
            continue
        if s.get('seed') and L.domain(s['seed'])!=L.domain(row['url']):
            continue
        target=urlsplit(row['url'])
        if target.scheme!='https' or target.port not in (None,443):
            continue
        # A later capture may have removed the link. Replay the current bytes,
        # even when an older receipt originally introduced this address.
        event=db.execute("""SELECT info FROM events WHERE entity='source' AND ref=? AND action='checked'
                            ORDER BY id DESC LIMIT 1""",(parent['id'],)).fetchone()
        if not event:
            continue
        receipt=json.loads(event[0])['receipt']
        final=receipt['final_url']
        if (receipt.get('request_url')!=parent['url'] or receipt.get('http_status')!=200
                or receipt.get('authentication')!='none' or not L.allowed(final,hosts)
                or urlsplit(final)[:2]!=target[:2] or L.domain(parent['url'])!=L.domain(final)
                or receipt['sha256']!=parent['sha']):
            continue
        path=Path(receipt['path']).resolve()
        if not path.is_relative_to(L.STATE.resolve()) or not path.is_file():
            continue
        try:
            if (row['url'],L.encode(proof['pointer'])) in _published_indexes(path,parent['sha'],final,tuple(hosts)):
                yield dict(row,verified_parent=parent['sha'],parent_path=str(path))
        except (OSError,ValueError):
            continue


def open_embedded(db,s,row):
    verified=next((r for r in embedded_indexes(db,s,set()) if r['id']==row['id']),None)
    L.require(verified and verified['url']==row['url'] and L.digest(Path(verified['parent_path']))==verified['verified_parent'],
              'Embedded source changed. Recheck its publisher page.')
    with L.worker_write(db):
        L.require(db.execute("""UPDATE sources SET status='ready' WHERE id=? AND status='check' AND proof=? AND city=? AND url=? AND attempts=0 AND last IS NULL
                   AND EXISTS(SELECT 1 FROM sources p WHERE p.id=json_extract(sources.proof,'$.parent')
                              AND p.status='ready' AND p.sha=?)""",
                   (row['id'],row['proof'],s['city'],row['url'],verified['verified_parent'])).rowcount,
                   'Embedded source changed before collection.')
        L.event(db,'source',row['id'],'verified_embed',dict(run=L.run_id.get(),parent_sha=verified['verified_parent']))
    return dict(row,status='ready')


def selected_original(s, item):
    purpose = s.get('_archiveScope')
    return purpose is None or purpose == ('enrich' if item['doc'] else 'new')


def archived_hash(arc,item):
    # A matching original can arrive through a different link before its item is linked.
    return arc.execute('SELECT 1 FROM documents WHERE sha256=? LIMIT 1',(item['sha'],)).fetchone() is not None


def archive_work(s):
    if s.get('_archiveScope') == 'new':
        return False
    # Verified workflows only gain access to historical records on explicit opt-in.
    return s.get('sectional') and (not s.get('fieldReview') or
            s.get('completeArchive') and (s.get('history') or s.get('finishSaved')))


def defer_topics(s,record,meta):
    # Keep explicit history, saved-only and topic-targeted runs available.
    return (s.get('agentReview') and s.get('finishSaved') and 'file' in s.get('lanes',())
            and not s.get('history') and not s.get('topics') and record['text_pages']
            and archive_review.gaps(meta)==['topics'])


def archive_candidate(db,arc,item,s,ys):
    if not selected_original(s,item):
        return False
    record=sections.missing(arc,item,s.get('completeArchive'))
    if not record:
        return False
    if s.get('finishSaved') or s.get('fieldReview'):
        meta=json.loads(record['metadata_json'] or '{}')
        if 'collection_field_completion' in meta or defer_topics(s,record,meta):
            return False
        year=archive_review.document_year(meta)
        if year and year not in ys:
            return False
    # A prior approval owns the signed proposal slot. Never repurchase a reading
    # that cannot be staged, or replace the earlier receipt.
    if s.get('fieldReview') and db.execute("SELECT 1 FROM sqlite_master WHERE name='merge_proposals'").fetchone():
        if db.execute('SELECT 1 FROM merge_proposals WHERE item=?',(item['id'],)).fetchone():
            return False
    return True


def saved_candidates(db,s,ys,plan,seen,selected,now,dispatch,report=None):
    city=s['city']
    order=publisher_context.ranks(db,s,ys)
    for lane in ('process','classify','store'):
        if lane not in s['lanes']:
            continue
        if not s.get('finishSaved') and 'classify' in s['lanes'] and 'file' in s['lanes'] and lane in ('classify','process'):
            # Download-only scope follows its own deliveries in pipeline_next.
            continue
        step='initial' if lane=='classify' else lane
        backfill=lane=='classify' and archive_work(s)
        if lane=='store' and s.get('fieldReview'):
            continue
        new_only=s.get('_archiveScope')=='new'
        with closing(L.connect(L.ARCHIVE,'ro')) if backfill or new_only else nullcontext() as arc:
            rows=db.execute("""SELECT id,url,title,hints,years,media,step,stage,doc,sha,city FROM items WHERE city=? AND step IN (?,?,?)
                AND (owner IS NULL OR expires<=?) AND NOT EXISTS (SELECT 1 FROM issues
                WHERE entity='item' AND ref=items.id AND category='Storage' AND resolved IS NULL)
                ORDER BY priority,id""",(city,step,'done' if backfill else step,
                        'recover' if backfill and s.get('completeArchive') else
                        'text_check' if lane=='process' and s.get('completeArchive') else step,now))
            if order:
                rows=sorted(rows,key=lambda row:order.get(row['url'],0))
            for found in rows:
                r = dict(found)
                if not selected_original(s, r) or selected is not None and r['id'] not in selected:
                    continue
                if r['step']=='text_check' and not (r['media'] or '').startswith('application/pdf'):
                    continue
                if not s['articles'] and (r['media'] or '').split(';')[0] in ('text/html','application/xhtml+xml'):
                    continue
                if (lane,r['id']) in seen:
                    excluded(report,'saved','claimed')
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
                if backfill and r['step']=='recover':
                    # Saved scans can have a catalogue year but no hint in the link text.
                    row=arc.execute("""SELECT metadata_json FROM documents WHERE id=? AND sha256=?
                        AND municipality=? AND retrieval_status='image_only_needs_text'""",
                        (r['doc'],r['sha'],city)).fetchone()
                    if row:
                        meta=json.loads(row[0] or '{}')
                        hints=archive_review.scan_years(meta.get('catalog_date'),meta.get('catalog_year_strings'))
                        if hints:
                            r['years']=L.encode(json.loads(r['years'])+sorted(hints))
                if eligible(r,s,ys,plan,lane):
                    if new_only and archived_hash(arc,r):
                        excluded(report,'saved','archived')
                        continue
                    if r['step'] in ('done','recover') and not archive_candidate(db,arc,r,s,ys):
                        excluded(report,'saved','archiveScope')
                        continue
                    yield lane,r
                    if dispatch:
                        break
                elif report is not None:
                    dates={int(y) for y in json.loads(r['years']) if str(y).isdigit()}
                    excluded(report,'saved','year' if dates and not dates & ys else 'filters')

def discover(s):
    """Full signed-in collections may follow official navigation after ordinary work."""
    return bool(s.get('workflow')=='complete' and s.get('model') and
                s.get('provider') in ('','codex') and {'register','file'}<=set(s['lanes'])
                and not (s.get('onlySeed') or s.get('history') or s.get('explore')))


def discovery_seed(db,s):
    if s['seed'] or not discover(s):
        return s
    home,hosts=db.execute('SELECT home,hosts FROM authorities WHERE city=?',(s['city'],)).fetchone()
    import public_navigation
    home=public_navigation.replacement(db,s['city']) or home
    if not home or not L.allowed(home,json.loads(hosts)) or urlsplit(home).fragment:
        return s
    conflict=db.execute("""SELECT 1 FROM sources WHERE city=? AND url=?
                           AND (kind!='register' OR status!='ready')""",(s['city'],home)).fetchone()
    return s if conflict else dict(s,seed=home)


def seed_row(db,s,seen,report=None):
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
        if s['onlySeed']:
            excluded(report,'indexes','retry' if route['attempts'] else 'scheduled',route['due'])
        return None
    return dict(route)

def preview(db,s,*,seen=None):
    updates=0
    largest=unreadable=topicCount=0
    topicEstimate=0
    counts = {k:0 for k in s['lanes']}
    sample = []
    report={}
    seed = seed_row(db,discovery_seed(db,s),set(),report)
    if seed:
        counts['register']+=1
        sample.append(dict(lane='register',title='Starting index',url=seed['url'],id=seed['id']))
    for lane,r in candidates(db,s,{},seen or set(),report=report):
        if lane=='register' and seed and r['id']==seed['id']:
            continue
        counts[lane]+=1
        if lane=='classify' and r.get('doc'):
            updates+=1
        if s.get('history') and lane=='classify' and not s.get('fieldReview'):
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
    turns=int(bool(s['model']))+int(bool(s.get('investigator')))
    if s.get('explore'):
        turns=EXPLORE_ROUNDS
    elif discover(s):
        turns+=EXPLORE_ROUNDS
        if s.get('publisherNetwork'):
            import publisher_network
            turns+=publisher_network.MAX_TURNS
    return dict(counts=counts,exclusions=report,archiveScope=s.get("_archiveScope"),archiveUpdates=updates,sample=sample,largest=largest,unreadable=unreadable,topicCount=topicCount,
                topicEstimate=topicEstimate,years=sorted(years(db,s)),turns=turns,
                maximum=s['limit']*s['passes'])

def navigation(db,s,*,limit=120):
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
    known = {L.request_url(urldefrag(r[0]).url) for r in db.execute("SELECT url FROM sources WHERE city=?",(s['city'],))}
    tools = survey_tools()
    out = []
    menu=receipt.get('rendered_navigation')
    if menu:
        path=Path(menu['path']).resolve()
        L.require(path.is_relative_to(L.STATE.resolve()) and menu['original']==row['sha']
                  and L.digest(path)==menu['sha256'],'Recheck rendered navigation')
    raw=path.read_bytes()
    if receipt.get('media') in intake.XML_MEDIA:
        links=(dict(pointer,route_kind='page',resolved_url=url,publisher_link_text='')
               for kind,url,_,pointer in intake.sitemap_entries(raw,True) if kind!='file')
    else:
        links=extract(raw,receipt['final_url'],hosts)['items']
    for link in links:
        u = urldefrag(link['resolved_url']).url
        if menu and urlsplit(u)[:2]!=urlsplit(receipt['final_url'])[:2]:
            continue
        if link['route_kind']!='page' or L.document_link(link) or L.request_url(u) in known or not L.allowed(u,hosts) or L.domain(u)!=L.domain(s['seed']):
            continue
        if local_toggle(link) or media_resource(u):
            continue
        known.add(L.request_url(u))
        title = link['publisher_link_text'][:240]
        hints = tools.register_types(title,u)
        dates = tools.YEARS.findall(title) or tools.url_year_cues(u)
        item = dict(id=-len(out)-1,url=u,title=title,hints=L.encode(hints),years=L.encode(dates),
                    proof={'parent':row['id'],'receipt':receipt,'pointer':link})
        out.append(item)
        if len(out)>=limit:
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
    checked = set()
    for key in plan['routes']:
        if key>0:
            L.require(not s.get('explore'),'Exploration can only use the offered links.')
            ranked.append(key)
            continue
        r = new[key]
        if s.get('explore'):
            # The operator may have paused a source while the planner was reading.
            # Recheck the parent and snapshot before committing any of its children.
            proof=r['proof']
            if proof['parent'] not in checked:
                page=L.get(db,'sources',proof['parent'])
                receipt=proof['receipt']
                path=Path(receipt['path']).resolve()
                L.require(page['city']==s['city'] and page['kind']=='register' and page['status']=='ready'
                          and (not s['seed'] or L.domain(page['url'])==L.domain(s['seed']))
                          and path.is_relative_to(L.STATE.resolve())
                          and page['sha']==receipt['sha256']==L.digest(path),'Navigation source changed. Recheck the index.')
                checked.add(page['id'])
            L.require(L.domain(r['url'])==L.domain(proof['receipt']['final_url']) and L.allowed(r['url'],hosts)
                      and proof['pointer']['route_kind']=='page'
                      and urldefrag(proof['pointer']['resolved_url']).url==r['url'],'Unverified navigation link.')
            if db.execute('SELECT 1 FROM sources WHERE city=? AND url=?',(s['city'],r['url'])).fetchone():
                continue
        if eligible(r,s,ys,plan,'register'):
            ident = L.add_source(db,s['city'],'register',r['url'],r['title'],json.loads(r['hints']),
                          json.loads(r['years']),'publisher_navigation',r['proof'],hosts)
            if ident:
                ranked.append(ident)
    return {**plan,'routes':ranked}
