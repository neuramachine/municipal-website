"""Loopback operations UI. Notes and bounded collection controls require a local token."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit

import api_plan
import mac_key
import threading
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context
import ledger as L
import local_ocr
import date_search
import runs
import final_results
import reader
import source_registry
import review

PORT = 8817
TOKEN = secrets.token_urlsafe()
FILES = {'/runs.js':('runs.js','text/javascript'),'/runs.css':('runs.css','text/css'),'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),'/style.css':('style.css','text/css')}
FILES['/registry.js']=('registry.js','text/javascript')
FILES.update({'/verification.js':('verification.js','text/javascript'),'/reader':('reader.html','text/html'),'/reader.js':('reader.js','text/javascript'),
              '/reader.css':('reader.css','text/css')})
STAGES = {
    'classified':"step='done' AND json_extract(receipt,'$.verification') in ('collection_review','collection-fields-1')",
    'advanced':"extraction IS NOT NULL AND doc IS NULL AND step IN ('initial','independent','adjudicate','proof')",
    'candidate':"extraction IS NOT NULL AND stage!='held' AND step NOT IN ('inspect','prior_review')",
    'downloaded':f'NOT {L.attachment_page()}',
    'processed':"(extraction IS NOT NULL OR step='done')",
    'verified':"(receipt IS NOT NULL OR stage='verified')",
    'stored':"stage='stored'",
    'ready':"step='store'",
    'pending':"step='merge'",
    'review':"step IN ('initial','independent','adjudicate','proof','prior_review')",
    'recover':"step='recover'",
    'inspect':"step IN ('inspect','repair','text_check')",
    'process':"step='process'",
    'held':"stage='held'",
}
NO_ROUTE = """NOT EXISTS (SELECT 1 FROM sources s WHERE s.city=a.city AND
            s.kind IN ('register','json','table','sitemap') AND s.status='ready')"""

def rows(db,sql,params=()):
    return [dict(x) for x in db.execute(sql,params)]

def overview(db,city):
    meta = {k:json.loads(v) for k,v in db.execute('SELECT key,value FROM meta')}
    params = (city,) if city else ()
    where = 'city=?' if city else '1'
    count = lambda sql:db.execute(sql,params).fetchone()[0]
    fields = ','.join(f'count(*) FILTER (WHERE {sql}) AS {key}' for key,sql in STAGES.items())
    stats = dict(db.execute(f'SELECT {fields} FROM items WHERE {where}',params).fetchone())
    stats['untried'] = count(f"SELECT count(*) FROM sources WHERE {where} AND kind='file' AND last IS NULL AND status!='failed'")
    stats['errors'] = count(f'SELECT count(*) FROM issues WHERE {where} AND resolved IS NULL')
    stats['routes'] = count(f"SELECT count(*) FROM sources WHERE {where} AND kind IN ('register','json','table','sitemap') AND status='ready'")
    stats['missing'] = count(f'SELECT count(*) FROM authorities a WHERE {where} AND {NO_ROUTE}')
    stats['check'] = count(f"SELECT count(*) FROM sources WHERE {where} AND status='check'")
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        stats['archive'] = arc.execute(f"SELECT count(*) FROM documents WHERE {where.replace('city=', 'municipality=')}",params).fetchone()[0]
    stats['gaps'] = dict(db.execute(f"SELECT kind,count(*) FROM gaps WHERE {where} AND closed_by IS NULL GROUP BY kind",params))
    stats['recent'] = count(f"SELECT count(*) FROM gaps WHERE {where} AND kind='council' AND year>=2023 AND closed_by IS NULL")
    cities = rows(db,'SELECT city,he,code FROM authorities ORDER BY city COLLATE NOCASE')
    baseline = json.loads(db.execute('SELECT baseline FROM authorities WHERE city=?',params).fetchone()[0]) if city else None
    from batch_candidate import pilot
    return dict(service='municipal-collection',searchablePilot=pilot.status(),checkpoint=meta['checkpoint'],paused=bool(L.paused()),
                cities=cities,stats=stats,baseline=baseline,token=TOKEN,updated=time.time(),finalResults=True,collectionFilters=True,
                scanSearch=local_ocr.installed() or local_ocr.database().is_file())

def archive_list(q):
    args,where = [],['1']
    if q.get('city'):
        where.append('municipality=?')
        args.append(q['city'])
    scans=q.get('filter')=='ocr'
    if scans:
        # Local candidates must never appear in the verified archive query or its counts.
        term=' '.join(q.get('q','').split())
        L.require(len(term)<=180,'Shorten the search term.')
    elif text:=q.get('q','').strip():
        where.append("""(instr(lower(id),lower(?)) OR instr(sha256,lower(?)) OR
          (retrieval_status!='sealed_not_opened' AND (instr(lower(source_path),lower(?))
           OR CASE WHEN retrieval_status IN ('archive_verified_passages','archive_original_only') THEN
             instr(lower(json_extract(metadata_json,'$.publisher_title','$.source_topics',
                              '$.document_subtype','$.actual_issuer','$.document_purpose')),lower(?)) END
           OR id IN (SELECT document_id FROM page_search WHERE page_search MATCH ?))))""")
        args.extend([text]*4)
        args.append('"'+' '.join(re.findall(r'[^\W_]+',text,re.UNICODE))+'"')
    if q.get('filter')=='searchable':
        where.append("text_pages>0 AND retrieval_status!='sealed_not_opened'")
    elif q.get('filter')=='empty':
        where.append("text_pages=0 AND retrieval_status!='sealed_not_opened'")
    offset = max(0,int(q.get('offset',0)))
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        if scans:
            if not local_ocr.database().is_file():
                return dict(items=[],offset=offset,total=0)
            arc.execute('ATTACH DATABASE ? AS hints',(local_ocr.database().resolve().as_uri()+'?mode=ro',))
            match,arg=local_ocr.scan_filter(arc,term)
            where.append(f"""retrieval_status!='sealed_not_opened' AND sha256 IN
                (SELECT sha FROM hints.scan_pages WHERE version=? AND draft!='' AND {match})""")
            args.extend([local_ocr.worker.VERSION,arg])
        suffix = ' FROM documents WHERE '+' AND '.join(where)
        total = arc.execute('SELECT count(*)'+suffix,args).fetchone()[0]
        selected = rows(arc,"""SELECT id,municipality city,source_path,pages,text_pages,retrieval_status,sha256,
                     CASE WHEN retrieval_status IN ('archive_verified_passages','archive_original_only')
                     THEN json_extract(metadata_json,'$.collection_evidence.archive_class') END archiveClass"""+suffix+
                        ' ORDER BY rowid DESC LIMIT 25 OFFSET ?',(*args,offset))
        for x in selected:
            sha=x.pop('sha256')
            if scans:
                x['scanHits']=arc.execute(f"""SELECT count(*) FROM hints.scan_pages WHERE sha=?
                    AND version=? AND draft!='' AND {match}""",
                    (sha,local_ocr.worker.VERSION,arg)).fetchone()[0]
    for x in selected:
        path = x.pop('source_path')
        x['title'] = 'Sealed original' if x['retrieval_status']=='sealed_not_opened' else L.Path(path or '').name
    return dict(items=selected,offset=offset,total=total)

def archive_detail(ident,*,stored=False):
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        row=arc.execute('SELECT * FROM documents WHERE id=?',(ident,)).fetchone()
        L.require(row is not None,'Archive record not found.')
        if row['retrieval_status']=='sealed_not_opened':
            return dict(id=ident,city=row['municipality'],sealed=True)
        x={k:row[k] for k in ('id','source_path','pages','text_pages','sha256','metadata_status','retrieval_status')}
        x['city']=row['municipality']
        if stored:
            x['stored']=dict(row)
        m = json.loads(row['metadata_json'] or '{}')
        x['title'] = m.get('publisher_title') or m.get('catalog_title') or L.Path(x['source_path'] or '').name
        # Historical imports can carry a source-reviewed role alongside a
        # null catalogue type. Keep the original evidence and date status separate.
        verified=m.get('verified_document_type')
        x['role']=(verified.get('role') if isinstance(verified,dict) else None) or m.get('original_document_role') or m.get('document_type')
        x['roleEvidence']=verified if isinstance(verified,dict) else None
        x['catalogDate']=m.get('catalog_date')
        x['dateStatus']=m.get('date_validation')
        x['roleStatus']=m.get('document_type_validation')
        x['years'] = m.get('catalog_year_strings')
        x['informationDates'] = m.get('information_dates',[])
        x['topics'] = m.get('source_topics')
        x['archiveReview'] = m.get('collection_archive_review')
        x['topicReview'] = m.get('collection_topic_review')
        x['archiveEligibility'] = m.get('collection_evidence')
        x['urls'] = [r[0] for r in arc.execute('SELECT url FROM source_urls WHERE document_id=? LIMIT ?',(ident,-1 if stored else 10))]
        return x

def verifiable(item):
    return bool(item['extraction'] and not item['doc'] and item['step'] in ('initial','independent','adjudicate','proof')
                and (not item['owner'] or (item['expires'] or 0)<time.time()))

# Archive metadata is large. Retain only roles, invalidating on archive or WAL changes.
_role_cache={}
_role_lock=threading.Lock()


def document_groups(db,suffix,args,sort,role_filter):
    """Count each matching ledger item once. Never promote discovery hints to types."""
    groups={}
    eligible=[]
    archived=[]
    roles={}
    proposals={}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='merge_proposals'").fetchone():
        proposals=dict(db.execute('SELECT item,role FROM merge_proposals'))
    query="""SELECT id,city,doc,sha,step,stage,revision,owner,expires,
             length(extraction)>0 AS extraction"""+suffix+' ORDER BY '+sort
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        wal=L.ARCHIVE.with_name(L.ARCHIVE.name+'-wal')
        try:
            version=(L.ARCHIVE,L.ARCHIVE.stat().st_mtime_ns,wal.stat().st_mtime_ns if wal.exists() else None)
        except FileNotFoundError:
            version=object()
        with _role_lock:
            if version not in _role_cache:
                _role_cache.clear()
                _role_cache[version]={}
            cache=_role_cache[version]
        arc.execute('BEGIN')
        for row in db.execute(query,args):
            ident=row['id']
            role=None
            if row['doc']:
                key=(row['doc'],row['sha'])
                if key not in cache:
                    record=arc.execute("""SELECT coalesce(json_extract(metadata_json,'$.verified_document_type.role'),
                        json_extract(metadata_json,'$.original_document_role'),json_extract(metadata_json,'$.document_type'))
                        FROM documents WHERE id=? AND sha256=? AND retrieval_status!='sealed_not_opened'""",key).fetchone()
                    cache[key]=record[0] if record else None
                role=cache[key]
            if row['step'] in ('merge','approved_storage') and proposals.get(ident) and reader.visible(arc,row):
                role=('Awaiting storage · ' if row['step']=='approved_storage' else 'Pending · ')+proposals[ident]
            elif row['step']=='store' and row['stage']=='verified' and reader.visible(arc,row):
                history=review.record(db,ident)
                if history.get('proof',{}).get('body',{}).get('accept'):
                    role=history[review.winner(history)]['body']['role']
            if not isinstance(role,str) or role.strip().lower() in ('','unknown','unreviewed','unclassified'):
                role='Unclassified'
            if role_filter and role_filter!=role:
                continue
            roles[ident]=role
            groups.setdefault((row['city'],role),[]).append(ident)
            if verifiable(row) and reader.visible(arc,row):
                eligible.append(dict(id=ident,revision=row['revision']))
            elif row['doc'] and row['stage']=='stored' and row['step'] in ('done','recover'):
                archived.append(dict(id=ident,revision=row['revision']))
    return dict(groups=[dict(city=c,role=r,ids=ids) for (c,r),ids in groups.items()],
                eligible=eligible,archived=archived),roles


def pending_info(db,item):
    """Show the scope of a pending proposal without sending its evidence to list views."""
    if item['step']!='merge':
        return None
    row=db.execute("""SELECT json_extract(payload,'$.changes'),
                      json_extract(payload,'$.field_review.resolution.classification')
                      FROM merge_proposals WHERE item=?""",(item['id'],)).fetchone()
    if row:
        return dict(id=item['id'],step='merge',doc=item['doc'],
                    changes=json.loads(row[0]) if row[0] else None,archiveClass=row[1])

def listing(db,q):
    view = q['view']
    if view=='archive':
        return archive_list(q)
    filt = q.get('filter','')
    city = q.get('city','')
    args = []
    conditions = ['1']
    sort = 'id'
    if view=='documents':
        table = 'items'
        fields = 'id,city,title,url,stage,step,years,hints,detail,doc,media,receipt,owner,expires,origin,extraction,revision'
        if date_search.available(db):
            projected='''coalesce((SELECT d.years FROM document_date_search d
                 WHERE d.item=items.id AND items.step='done' AND items.doc=d.doc AND items.sha=d.sha
                 AND json_extract(items.receipt,'$.approval.signature')=d.signature),items.years)'''
            fields=fields.replace(',years,',','+projected+' AS years,')
        else:
            projected='years'
        conditions.append(STAGES.get(filt,'1'))
        search = ['title','city','sha','url','doc','detail','hints']
        sort = "CASE step WHEN 'store' THEN 0 WHEN 'proof' THEN 1 WHEN 'independent' THEN 2 WHEN 'initial' THEN 3 ELSE 4 END,priority,id"
    elif view=='sources':
        table = 'sources'
        fields = 'id,city,kind,title,url,status,years,hints,last,origin,due,attempts'
        conditions.append({'register':"kind IN ('register','json','table','sitemap') AND status='ready'",
            'untried':"kind='file' AND last IS NULL AND status!='failed'",'check':"status='check'",
            'failed':"status='failed'",'seen':'last IS NOT NULL'}.get(filt,'1'))
        search = ['title','city','url','hints']
        sort = 'last DESC,priority,id'
    elif view=='issues':
        table = 'issues'
        fields = '*'
        if filt!='all':
            conditions.append('resolved IS NOT NULL' if filt=='resolved' else 'resolved IS NULL')
        search = ['city','message','category','resolution']
        sort = 'id DESC'
    elif view in ('gaps','missing'):
        table = 'authorities a'
        fields = 'city,code AS id,he,home,archive_count,searchable'
        search = ['city','he','code']
        if view=='missing':
            conditions.append(NO_ROUTE)
        else:
            if filt:
                conditions.append('EXISTS (SELECT 1 FROM gaps g WHERE g.city=a.city AND closed_by IS NULL AND kind=?)')
                args.append(filt)
            if q.get('year'):
                conditions.append("""EXISTS (SELECT 1 FROM gaps g WHERE g.city=a.city AND closed_by IS NULL
                    AND year=? AND (?='' OR kind=?))""")
                args.extend([int(q['year']),filt,filt])
        sort = 'city COLLATE NOCASE'
    else:
        raise ValueError('Unknown view')
    if city:
        conditions.append('city=?')
        args.append(city)
    if view=='documents' and q.get('cities'):
        cities=json.loads(q['cities'])
        L.require(isinstance(cities,list) and all(isinstance(c,str) and c for c in cities),
                  'Choose municipalities from the list.')
        if cities:
            conditions.append('city IN (SELECT value FROM json_each(?))')
            args.append(json.dumps(cities))
    if view in ('documents','sources'):
        for key,field in (('year','years'),('family','hints')):
            if val:=q.get(key):
                if view=='documents' and key=='year':
                    field=projected
                conditions.append(f'EXISTS(SELECT 1 FROM json_each({field}) WHERE CAST(value AS TEXT)=?)')
                args.append(val)
    if q.get('q','').strip():
        conditions.append('('+' OR '.join(f'instr(lower(coalesce({field},"")),lower(?))>0' for field in search)+')')
        args.extend([q['q'].strip()]*len(search))
    suffix = ' FROM '+table+' WHERE '+' AND '.join(conditions)
    extra={}
    if view=='documents' and q.get('breakdown'):
        if not db.in_transaction:
            db.execute('BEGIN')
        extra,roles=document_groups(db,suffix,args,sort,q.get('docType'))
        if q.get('docType'):
            suffix+=' AND id IN (SELECT value FROM json_each(?))'
            args.append(json.dumps(list(roles)))
    total = len(roles) if extra else db.execute('SELECT count(*)'+suffix,args).fetchone()[0]
    offset = min(max(0,int(q.get('offset',0))),max(0,(total-1)//25*25))
    items = rows(db,'SELECT '+fields+suffix+' ORDER BY '+sort+' LIMIT 25 OFFSET ?',(*args,offset))
    if view=='documents':
        ready={x['id'] for x in extra['eligible']} if extra else set()
        for x in items:
            if extra:
                x['documentType']=roles[x['id']]
            if x['step']=='merge':
                x['pending']=pending_info(db,x)
            x['reading']=reader.availability(x)
            x['verifiable']=x['id'] in ready if extra else verifiable(x)
            x.pop('extraction')
    if view in ('gaps','missing'):
        for x in items:
            x['baseline'] = json.loads(db.execute('SELECT baseline FROM authorities WHERE code=?',(x['id'],)).fetchone()[0])
            x['open'] = gaps(db,x['city'])
    return {'items':items,'total':total,'offset':offset,**extra}

def gaps(db,city):
    result = {}
    for k,y in db.execute('SELECT kind,year FROM gaps WHERE city=? AND closed_by IS NULL ORDER BY year',(city,)):
        result.setdefault(k,[]).append(y)
    return result

def detail(db,entity,ident,outcomes=None,*,stored=False):
    if entity=='archive':
        record=archive_detail(ident,stored=stored)
        if not record.get('sealed'):
            link=db.execute('SELECT * FROM items WHERE doc=? AND city=? AND sha=?',
                            (ident,record['city'],record['sha256'])).fetchone()
            if link and link['step']=='done' and date_search.available(db):
                index=db.execute('''SELECT years,roles FROM document_date_search WHERE item=? AND doc=?
                    AND sha=? AND signature=?''',(link['id'],ident,link['sha'],
                    json.loads(link['receipt'] or '{}').get('approval',{}).get('signature'))).fetchone()
                if index:
                    record.update(years=json.loads(index[0]),searchDates=json.loads(index[1]))
            if stored:
                # Older imports can predate the collection ledger. Match the downstream
                # queue by archive ID and hash in exactly the same way as Final results.
                source=link or dict(doc=ident,sha=record['sha256'],step='done')
                record['eligibility'],record['reason']=final_results.decision(
                    source,record,json.loads(record['stored']['metadata_json'] or '{}'),
                    final_results.item_reason(link) if link else '')
            if link:
                if stored and link['step']=='merge':
                    record['pending']=pending_info(db,link)
                if (link['step']=='done' and json.loads(link['receipt'] or '{}').get('verification')==runs.approval.FORMAT
                        and not (record.get('archiveReview') or {}).get('reclassified')):
                    record['fields']=runs.approval.status(db,link['id'],outcomes=outcomes)
                with closing(L.connect(L.ARCHIVE,'ro')) as arc:
                    if runs.reclassify.eligible(db,arc,dict(link)):
                        record.update(reclassifiable=True,reviewItem=link['id'],revision=link['revision'])
        return record
    ident = int(ident)
    if entity=='authority':
        a = dict(db.execute('SELECT * FROM authorities WHERE code=?',(ident,)).fetchone())
        a['open'] = gaps(db,a['city'])
        a['baseline'] = json.loads(a['baseline'])
        a['closed'] = rows(db,'SELECT kind,year,closed_by FROM gaps WHERE city=? AND closed_by IS NOT NULL',(a['city'],))
        return a
    x = L.get(db,{'item':'items','source':'sources','issue':'issues'}[entity],ident)
    if entity=='item':
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            x['reclassifiable']=runs.reclassify.eligible(db,arc,x)
        if x['reclassifiable'] and x['stage']=='held':
            history=review.record(db,ident)
            x['holdReasons']={s:h['body']['reason'] for s,h in history.items()}
            x['textRecheck']=runs.reclassify.reextract(x,history)
            if x['textRecheck']:
                x['textEvidence']=history['proof']['body'].get('observations',{})
        if x['step']=='review_failed' and runs.approval.managed_path(ident).exists():
            x['reclassifiable']=False
            if x['stage']=='held':
                try:
                    x['fields']=runs.approval.held_review(db,L.get(db,'items',ident))
                except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
                    x['accessProblem']=str(exc)[:300]
        x['reading']=reader.availability(x)
        x['locations'] = rows(db,'SELECT city,url FROM links WHERE item=?',(ident,))
        x['reviews'] = rows(db,'SELECT step,agent,at FROM reviews WHERE item=?',(ident,))
        x['verifiable']=verifiable(x)
        if x['step']==runs.approval.STORING:
            with closing(L.connect(L.ARCHIVE,'ro')) as arc:
                L.require(reader.visible(arc,x),'Document on hold.')
            row=db.execute('select signature,payload from merge_proposals where item=?',(ident,)).fetchone()
            x['storage']=dict(signature=row['signature'] if row else None,revision=x['revision'],item=ident,
                              problem=(outcomes or {}).get(ident,{}).get('problem'))
            try:
                L.require(row,'Missing approved proposal')
                if 'field_review' in json.loads(row['payload']):
                    x['fields']=runs.approval.status(db,ident,outcomes=outcomes)
            except (ValueError,KeyError,TypeError) as exc:
                x['storage'].update(signature=None,problem=str(exc))
        if x['reviews'] and x['stage'] in ('verified','stored'):
            history=review.record(db,ident)
            if history.get('proof',{}).get('body',{}).get('accept'):
                label=history[review.winner(history)]['body']
                x['reviewed']={k:v for k,v in label.items() if k not in ('excerpts','receipt')}
                x['classificationModel']=label.get('receipt',{})
                x['classificationSource']=review.winner(history)
                x['checkedText']=history['initial']['body'].get('excerpts',{})
                x['textEvidence']=history['proof']['body'].get('observations',{})
        if x['doc']:
            with closing(L.connect(L.ARCHIVE,'ro')) as arc:
                rec = arc.execute("""SELECT pages,text_pages,retrieval_status,
                    json_extract(metadata_json,'$.collection_archive_review.reclassified') reclassified,
                    coalesce(json_extract(metadata_json,'$.verified_document_type.role'),
                                json_extract(metadata_json,'$.original_document_role'),
                                json_extract(metadata_json,'$.document_type')) role FROM documents WHERE id=? AND sha256=?""",
                    (x['doc'],x['sha'])).fetchone()
                x['archive'] = dict(rec) if rec else None
                if rec and rec['reclassified']:
                    x.pop('reviewed',None)
                elif rec and x['step']=='done' and rec['retrieval_status']!='sealed_not_opened' and json.loads(x['receipt'] or '{}').get('verification')==runs.approval.FORMAT:
                    x['fields']=runs.approval.status(db,ident,outcomes=outcomes)
    x['events'] = rows(db,'SELECT action,at,info FROM events WHERE entity=? AND ref=? ORDER BY id DESC LIMIT 24',(entity,ident))
    return x

def note(db,body):
    text = body.get('message','').strip()
    L.require(3<=len(text)<=1600,'Enter 3 to 1600 characters')
    with db:
        if body.get('resolve'):
            ident = int(body['resolve'])
            L.require(db.execute('UPDATE issues SET resolution=?,resolved=? WHERE id=? AND resolved IS NULL',
                                 (text,time.time(),ident)).rowcount,'Already resolved')
            L.event(db,'issue',ident,'resolved',{'note':text})
        else:
            city = body['city']
            L.require(db.execute('SELECT 1 FROM authorities WHERE city=?',(city,)).fetchone(),'Choose a municipality')
            entity,ref = body.get('entity'),body.get('ref')
            if entity:
                x = L.get(db,{'item':'items','source':'sources'}[entity],int(ref))
                L.require(x['city']==city,'Wrong municipality')
            L.problem(db,city,entity,ref,'Note',text)
    return {'ok':True}

# A tab holds only a random reference. Never return the key to the browser.
_sessions={}
_session_lock=threading.Lock()

def tab_key(body):
    with _session_lock:
        # Only a successful Keychain lookup may supply a durable run binding.
        body.pop('_macRef',None)
        now=time.monotonic()
        for ref,(_,until) in list(_sessions.items()):
            if until<=now:
                del _sessions[ref]
        ref=body.pop('tabRef','')
        action=body.get('action')
        persistent=isinstance(ref,str) and ref.startswith('mac-')
        if action in ('rememberKey','saveMacKey'):
            key=body.get('apiKey')
            api_plan.check_key(key)
            if action=='saveMacKey':
                if persistent and body.get('replaceSaved') is True:
                    L.require(mac_key.lookup(ref,replacement=key),'Saved key no longer exists. Refresh and try again.')
                else:
                    ref='mac-'+secrets.token_urlsafe(32)
                    mac_key.save(ref,key)
            else:
                _sessions.pop(ref,None)
                ref=secrets.token_urlsafe(32)
                _sessions[ref]=(key,now+12*3600)
            return dict(tabRef=ref)
        if action=='forgetKey':
            if persistent:
                mac_key.lookup(ref,remove=True)
                # Running jobs keep their in-memory permission. No later restart
                # may reuse a forgotten binding or advertise it as recoverable.
                with closing(runs.database()) as db,db:
                    db.execute('DELETE FROM run_keychain WHERE ref=?',(ref,))
            else:
                _sessions.pop(ref,None)
            return dict(ok=True)
        if action=='hasKey' or (action in ('start','resume','projectModels','verify','budget') and ref and not body.get('apiKey')):
            key=mac_key.lookup(ref) if persistent else _sessions.get(ref,(None,))[0]
            if action=='hasKey':
                return dict(present=bool(key))
            L.require(key,'Key expired. Enter the project key again.')
            body['apiKey']=key
            if persistent and body.get('restoreKey') is True:
                body['_macRef']=ref

def classification_job(control,item,run=0):
    if item['step'] in ('initial','review_failed'):
        field=control.execute("""SELECT f.run,f.status,f.message,f.calls,f.spent,f.held,r.status runStatus,r.message progress,
            json_extract(r.spec,'$.classModel') model,json_extract(r.spec,'$.catalogueModel') catalogue
            FROM field_work f JOIN runs r ON r.id=f.run WHERE f.item=? AND f.sha=?
            AND ((f.status IN ('active','uncertain') AND f.revision=?) OR (f.status in ('held','failed','outside','active') AND f.revision+1=?))""",
            (item['id'],item['sha'],item['revision'],item['revision'])).fetchone()
        if field:
            state=field['runStatus']
            status='outside' if item['id'] in runs.fields.skipped_ids(control,field['run']) else field['status'] if field['status'] in ('held','failed','uncertain') else 'interrupted' if state=='paused' else 'working'
            model=field['model']
            if field['catalogue']:
                # The run's default does not identify the models actually called
                # for a searchable PDF. Only report the turns already submitted.
                model=None
                try:
                    with closing(runs.approval.open_managed(item['id'])) as worker:
                        actual=worker.execute("""SELECT model,job FROM requests WHERE doc=?
                            AND job IS NOT NULL ORDER BY section""",(item['id'],))
                        model=' + '.join(dict.fromkeys(('codex:' if job.startswith('codex_') else '')+name
                                                       for name,job in actual)) or None
                except (ValueError,OSError,sqlite3.Error):
                    pass  # Keep showing recorded spend while the worker is unavailable.
            return dict(run=field['run'],runStatus=state,status=status,model=model,effort='low',
                        message=field['message'] or field['progress'],attempts=field['calls'],
                        cost=None if runs.codex_review.agent(field['model']) else field['spent'],reserved=field['held'])
    # The same original can belong to a collection and several follow-ups.
    # A running job takes precedence over a newer but paused attempt.
    row=control.execute("""SELECT j.id,j.run,j.status,j.message,j.item,j.units,j.revision,
            coalesce((SELECT group_concat(DISTINCT model) FROM review_rates WHERE job=j.id),j.model) model,
            j.effort,r.status runStatus,
            (SELECT count(*) FROM section_reviews WHERE job=j.id) saved
            FROM verification_jobs j LEFT JOIN runs r ON r.id=j.run
            WHERE j.item=? AND j.comparison IS NULL
            ORDER BY j.status IN ('working','queued') DESC,
            j.run=? AND r.status='paused' AND j.status='interrupted' DESC,
            j.updated DESC,j.id DESC LIMIT 1""",(item['id'],run)).fetchone()
    if item['step'] in ('process','text_check'):
        active=control.execute("""SELECT run FROM steps WHERE ref=? AND lane='process' AND status='active'
                                  ORDER BY id DESC LIMIT 1""",(item['id'],)).fetchone()
        if active:
            return dict(run=active[0],status='working',message='Extracting text and tables')
    if not row:
        return None
    trail=dict(control.execute("""SELECT count(*) FILTER (WHERE instr(step,' / reviewer')>0) automatic,
            count(*) FILTER (WHERE instr(step,'independent')>0 OR instr(step,'proof')>0 OR instr(step,'adjudicate')>0) checks
            FROM verification_calls WHERE job=?""",(row['id'],)).fetchone())
    row=dict(row,**trail)
    limited=runs.verification.diagnosis.limit_message(control,row)
    if limited and not runs.verification.diagnosis.truncated(control,row):
        return dict(row,message=limited,model=runs.verification.model.MODEL,
                    effort=runs.verification.diagnosis.effort(row),outputLimit=True)
    if row['status']=='working' and runs.verification.diagnosis.STEPS.fullmatch(row['message'].rsplit(' · ',1)[-1]):
        row.update(model=runs.verification.model.MODEL,effort=runs.verification.diagnosis.effort(row))
    if (row['runStatus']=='paused' and row['status']=='held' and item.get('doc')
            and row['revision']==item.get('revision') and item.get('step') in ('done','recover')):
        row['diagnoseTarget']=runs.verification.diagnosis.candidate(control,row)
    if row['runStatus']=='paused' and (row['status']=='interrupted' or runs.verification.unavailable(row)
                                        or runs.verification.diagnosis.truncated(control,row)
                                        or runs.verification.citation_recovery(control,row)
                                        or runs.verification.auto.legacy_issue(control,row)):
        pending=runs.recovery(control,row['run'])
        if not pending or pending['id']!=row['id']:
            return None
        if pending['unavailable']:
            return dict(row,status='interrupted',message='Review service temporarily unavailable (HTTP 503). Confirm a retry to continue.')
        if pending.get('cutoff'):
            return dict(row,status='interrupted',message='Response limit reached. Confirm one larger request to finish the check.')
        if pending['savedReviewer']:
            return dict(row,message='Reviewer reply saved during pause. Continue to validate the saved reply without repeating the call.')
        if pending.get('citation'):
            return dict(row,status='interrupted',message='Citation mismatch. Continue to recheck pages '+pending['citation']+' using passages from the original PDF.')
        if pending['problem']:
            return dict(row,status='interrupted',message='Automatic review on continue · '+pending['problem'])
    return dict(row)

def history_files(db,control,q):
    ident=int(q['run'])
    job=control.execute('SELECT city,spec,plan,updated,status FROM runs WHERE id=?',(ident,)).fetchone()
    L.require(job,'Unknown run')
    city=job[0]
    offset=max(0,int(q.get('offset',0)))
    # Use the complete operation journal, not the last 150 activity rows.
    refs=runs.history_files(control,ident)
    files=[]
    requested=int(q['item']) if 'item' in q else None
    if requested is not None:
        L.require(requested in refs,'File does not belong to this run')
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        for ref in ([requested] if requested is not None else list(refs)[offset:offset+20]):
            item=L.get(db,'items',ref)
            protected=item['city']!=city or not reader.visible(arc,item)
            path=L.Path(item['path'] or '').resolve()
            available=not protected and path.is_relative_to(L.DATA) and path.is_file()
            if requested is not None:
                L.require(available,'Document on hold or missing')
                raw=L.original(item).read_bytes()
                L.require(L.sha(raw)==item['sha'],'Document changed')
                return raw
            managed=item['step']=='review_failed' and runs.approval.managed_path(ref).exists()
            repeat=not managed and item['city']==city and runs.reclassify.eligible(db,arc,item)
            proposal=None
            if (item['step'] in ('merge','rejected',runs.approval.STORING,'done')
                    and db.execute("SELECT 1 FROM sqlite_master WHERE name='merge_proposals'").fetchone()):
                proposal=db.execute("""SELECT json_extract(payload,'$.field_review.resolution.classification')
                                       FROM merge_proposals WHERE item=?""",(ref,)).fetchone()
            files.append(dict(id=ref,title=item['title'] if not protected or repeat or managed else 'On hold',
                         archiveClass=proposal[0] if proposal else None,reclassifiable=repeat,
                         path=str(path) if available else '',url=item['url'] if not protected else '',
                         reading=reader.availability(item) if not protected else '',step=item['step'],revision=item['revision'],
                         doc=item['doc'] if not protected else None,
                         classificationJob=classification_job(control,item,ident) if available or repeat or managed else None,
                         reviewFields=runs.review_fields(db,arc,item) if available else [],
                         verifiable=not protected and verifiable(item),stages=sorted(refs[ref])))
    where="""FROM sources WHERE city=? AND kind IN ('file','article') AND json_extract(proof,'$.run')=?"""
    args=(city,ident)
    count=db.execute('SELECT count(*) '+where,args).fetchone()[0]
    links=rows(db,'SELECT id,title,url,status '+where+' ORDER BY id DESC LIMIT 20 OFFSET ?',(*args,offset))
    report=None
    if links and job['status'] in ('finished','incomplete'):
        saved=control.execute('SELECT summary,reasons FROM link_outcomes WHERE run=?',(ident,)).fetchone()
        if saved:
            report,reasons=map(json.loads,saved)
        else:
            original=dict(id=ident,spec=json.loads(job['spec']),plan=json.loads(job['plan'] or '{}'))
            report,reasons=runs.link_outcomes(control,db,original,job['updated'])
            report['reconstructed']=True
        for link in links:
            link['reason']=reasons.get(str(link['id']))
    return dict(files=files,links=links,localTotal=len(refs),linkTotal=count,linksReport=report)

_poll_lock = threading.Lock()
_polls = {}


def _reader_paths(state,archive,stops):
    # Spawn starts a fresh interpreter. Keep disposable Desks on their own
    # ledgers, including when the parent has overridden the default paths.
    L.STATE,L.ARCHIVE,L.STOPS=state,archive,stops


def status_reader():
    return ProcessPoolExecutor(1,mp_context=get_context('spawn'),initializer=_reader_paths,
                               initargs=(L.STATE,L.ARCHIVE,L.STOPS))


def read_status(city,ident,quick):
    with closing(L.connect(L.STATE/'runs.sqlite3','ro')) as control:
        control.execute('BEGIN')
        snapshot = runs.activity(control,city,ident,costs=False) if quick else runs.activity(control,city,ident)
        snapshot['opinionBatch'] = runs.run_costs.opinion_progress(control)
    return snapshot


def status_snapshot(city, ident, quick=False, *, reader=None):
    """Share only overlapping read requests. Never cache a completed poll or a command."""
    key = (L.STATE, city, ident, quick)
    with _poll_lock:
        pending = _polls.get(key)
        if pending is None:
            _polls[key] = pending = Future()
            owner = True
        else:
            owner = False
    if owner:
        try:
            if quick and reader is not None:
                # A full history read can make tens of thousands of SQLite calls.
                # Keep that work off the collection threads. Only the parent
                # knows about live slots, credentials and the current Desk token.
                try:
                    snapshot=reader.submit(read_status,city,ident,quick).result()
                except BrokenProcessPool:
                    snapshot=read_status(city,ident,quick)
            else:
                snapshot=read_status(city,ident,quick)
            pending.set_result(snapshot)
        except BaseException as exc:
            pending.set_exception(exc)
        finally:
            with _poll_lock:
                del _polls[key]
    snapshot = pending.result()
    # Queue and funding annotations are per request.
    return dict(snapshot,runs=[dict(job) for job in snapshot['runs']])


class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args):
        # Do not log query text or create unbounded access logs for auto-refresh.
        if getattr(self,'command','') not in ('GET','POST'):
            super().log_message(fmt,*args)

    def reply(self,code,result,mime='application/json'):
        data = result if isinstance(result,bytes) else L.encode(result).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_api(self,post):
        host = f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host')!=host:
            return self.reply(403,{'error':'Use the local 127.0.0.1 address'})
        url = urlsplit(self.path)
        if not post and url.path in FILES:
            path,mime = FILES[url.path]
            return self.reply(200,(L.HERE/path).read_bytes(),mime)
        q = {k:v[0] for k,v in parse_qs(url.query).items()}
        with closing(L.ledger('rw' if post else 'ro')) as db:
            if post:
                n = int(self.headers.get('Content-Length',0))
                if (url.path not in ('/api/note','/api/runs','/api/registry','/api/scan') or self.headers.get_all('Origin')!=['http://'+host] or
                    self.headers.get_content_type()!='application/json' or
                    self.headers.get('X-Desk-Token')!=TOKEN or not 0<n<=(4194304 if url.path=='/api/runs' else 12000)):
                    return self.reply(403,{'error':'Local request rejected'})
                body = json.loads(self.rfile.read(n))
                if n>64000 and not (body.get('action')=='comparisonPreview' or
                                    body.get('action')=='verify' and body.get('compare') is True):
                    return self.reply(403,{'error':'Local request rejected'})
                if url.path=='/api/note':
                    data=note(db,body)
                elif url.path=='/api/scan':
                    if body.get('paidOcr') is True:
                        body['action']='start'
                        tab_key(body)
                    data=self.server.manager.scan(db,body)
                elif url.path=='/api/registry':
                    with self.server.manager.lock, closing(runs.database()) as control:
                        busy=control.execute("""SELECT 1 FROM runs WHERE city=? AND status IN
                            ('running','queued','waiting','pausing','stopping')""",(body.get('city'),)).fetchone()
                        L.require(not busy,'Pause collection for this municipality before editing its sources.')
                        data=source_registry.change(db,body)
                else:
                    data=tab_key(body)
                    if data is None:
                        data=self.server.manager.command(db,body)
            elif url.path=='/api/scan':
                if self.headers.get('X-Desk-Token')!=TOKEN:
                    return self.reply(403,{'error':'Open scan search from Collection Desk.'})
                data=local_ocr.status(db,q)
            elif url.path=='/api/merge':
                with closing(runs.database()) as control:
                    progress='item' not in q and q.get('status')=='pending' and q.get('progress')=='1'
                    if progress:
                        # A completed count must never precede the last selectable opinion.
                        control.execute('BEGIN')
                    if 'item' in q:
                        data=runs.merge_queue.detail(db,int(q['item']))
                        data['scanPdf']=L.get(db,'items',data['item'])['media']=='application/pdf'
                        if 'field_review' in data['proposal']:
                            data['fields']=runs.approval.status(db,data['item'])
                            data['proposal'].pop('field_review')
                            data['workerLinked']=bool(self.server.manager.worker_for(control,data['item']))
                        data['reviewHistory']=runs.verification.auto.history(control,data['item'])
                    else:
                        run=int(q.get('run',0))
                        data=runs.merge_queue.queue(db,run,q.get('rejected')=='1',control=control,status=q.get('status',''))
                    if 'item' in q or q.get('status') not in ('held','skipped','approved','storage'):
                        runs.verification.second_read.attach(control,[data] if 'item' in q else data,'item' in q)
                    if progress:
                        checks={(i,s):(status,reason,at,opinion) for i,s,status,reason,at,opinion in control.execute(
                            """SELECT q.item,q.signature,q.status,q.reason,q.authorized,o.opinion
                               FROM pending_pdf_checks q LEFT JOIN pending_pdf_opinions o USING(item,signature)
                               WHERE q.policy!='audit' AND q.status!='stored'""")}
                        active=getattr(self.server.manager,'active_pdf',None)
                        for entry in data:
                            key=entry['item'],entry['signature']
                            if key in checks:
                                status,reason,at,opinion=checks[key]
                                if opinion:
                                    entry['reviewedOpinion']=opinion
                                entry.update(pdfCheck='reviewing' if active==key else status,checkReason=reason,queuedAt=at)
                            event=db.execute('''SELECT action,at,json_extract(info,'$.effort') FROM events
                                WHERE entity='item' AND ref=? AND action IN ('pending_check','pending_result')
                                AND json_extract(info,'$.signature')=? ORDER BY id DESC LIMIT 1''',key).fetchone()
                            if event:
                                entry.update(checkEvent=event[0],checkAt=event[1],checkEffort=event[2] or 'low')
                                if active!=key:
                                    entry['pdfCheck']='attempted'
                        data=dict(rows=data,opinionBatch=runs.run_costs.opinion_progress(control))
            elif url.path=='/api/verification':
                with closing(runs.database()) as control:
                    control.execute('BEGIN')
                    data=runs.verification.status(control)
                    data['opinionBatch']=runs.run_costs.opinion_progress(control)
                    if 'selection' in q:
                        data['reviewUnits']=runs.verification.selection_units(db,json.loads(q['selection']))
                    for job in data['jobs']:
                        if job['status']=='staged':
                            current=L.get(db,'items',job['item'])
                            if current['step'] in ('done','rejected'):
                                job.update(status='stored' if current['step']=='done' else 'rejected',message=current['detail'])
            elif url.path=='/api/reading':
                data=reader.load(db,q)
            elif url.path=='/api/reading-tables':
                data=reader.tables(db,q)
            elif url.path=='/api/review-page':
                if self.headers.get('X-Desk-Token')!=TOKEN:
                    return self.reply(403,{'error':'Open the original from Collection Desk.'})
                data=reader.review_page(db,q)
            elif url.path in ('/api/reading-json','/api/reading-original'):
                export=url.path.endswith('-json')
                raw=L.encode(reader.load(db,q)['packet']).encode() if export else reader.original_bytes(db,q)
                pdf=not export and raw.startswith(b'%PDF-')
                suffix='.bin'
                if not export and not pdf:
                    # A held original is an attachment, never a route to the private extraction.
                    if 'item' in q and (item:=L.get(db,'items',int(q['item'])))['extraction']:
                        ext=reader.process.candidate(item)['extension']
                    else:
                        ext=reader.load(db,q,original=True)[0].suffix.lower()
                    if ext in ('.doc','.docx','.xls','.xlsx','.csv','.txt','.odt','.ods','.ppt','.pptx','.rtf'):
                        suffix=ext
                self.send_response(200)
                self.send_header('Content-Type','application/json' if export else 'application/pdf' if pdf else 'application/octet-stream')
                self.send_header('Content-Disposition','attachment; filename="extraction.json"' if export else
                                 'inline' if pdf else f'attachment; filename="original{suffix}"')
                self.send_header('Cache-Control','no-store')
                self.send_header('X-Content-Type-Options','nosniff')
                self.send_header('Content-Length',str(len(raw)))
                self.end_headers()
                return self.wfile.write(raw)
            elif url.path=='/api/final-results':
                with closing(L.connect(L.STATE/'runs.sqlite3','ro')) as control:
                    control.execute('BEGIN')
                    db.execute('BEGIN')
                    data=final_results.results(db,control,q)
            elif url.path in ('/api/run-files','/api/original'):
                with closing(runs.database()) as control:
                    L.require(('item' in q)==(url.path=='/api/original'),'Invalid document request')
                    data=history_files(db,control,q)
                if isinstance(data,bytes):
                    # Only show PDF inline. Never execute publisher HTML on the desk origin.
                    pdf=data.startswith(b'%PDF-')
                    extension='pdf' if pdf else 'bin'
                    if not pdf:
                        # Only suggest known document formats. Unknown content stays a download.
                        item=L.get(db,'items',int(q['item']))
                        suffix=L.Path(urlsplit(item['url']).path).suffix.lower().lstrip('.')
                        if suffix in ('doc','docx','xls','xlsx','csv','txt','odt','ods','ppt','pptx','rtf'):
                            extension=suffix
                    self.send_response(200)
                    self.send_header('Content-Type','application/pdf' if pdf else 'application/octet-stream')
                    self.send_header('Content-Disposition',('inline' if pdf else 'attachment')+
                        f'; filename="document-{int(q["item"])}.{extension}"')
                    self.send_header('Cache-Control','no-store')
                    self.send_header('X-Content-Type-Options','nosniff')
                    self.send_header('Content-Length',str(len(data)))
                    self.end_headers()
                    return self.wfile.write(data)
            elif url.path=='/api/console':
                with closing(runs.database()) as control:
                    data=runs.console_log.page(control,int(q.get('run',0)),int(q.get('after',0)),
                                               int(q.get('before',0)),batch=int(q.get('batch',0)))
            elif url.path=='/api/run-costs':
                batch,ident=int(q.get('batch',0)),int(q.get('id',0))
                L.require((batch>0 and ident==0) or (ident>0 and batch==0),'Select one batch or run.')
                with closing(L.connect(L.STATE/'runs.sqlite3','ro')) as control:
                    control.execute('BEGIN')
                    data=[]
                    for row in control.execute('''SELECT id,city,status,spec,plan FROM runs
                            LEFT JOIN batches ON run=id WHERE id=? OR batch=?''',(ident or -1,batch or -1)):
                        spec=json.loads(row['spec'])
                        usage=runs.class_usage(control,run=row['id']) if spec.get('agentReview') or runs.class_reserve(spec) else (0,0,0,0)
                        charges=runs.run_costs.breakdown(control,row['id'],spec,json.loads(row['plan'] or '{}'),usage)
                        data.append(dict(id=row['id'],city=row['city'],status=row['status'],charges=charges))
            elif url.path=='/api/runs' and 'batch' in q:
                batch=int(q['batch'])
                L.require(batch>0 and not ('city' in q or 'id' in q),'Select one batch.')
                with closing(L.connect(L.STATE/'runs.sqlite3','ro')) as control:
                    control.execute('BEGIN')
                    data=runs.batch_activity(control,batch)
                data['workerErrors']=self.server.manager.worker_errors
            elif url.path=='/api/runs':
                quick=q.get('quick')=='1' and not ('id' in q or 'city' in q)
                data = status_snapshot(q.get('city',''),int(q.get('id',0)),quick,
                                       reader=getattr(self.server,'status_reader',None))
                # Open tabs outlive the server. Refresh the same local token as
                # /overview on a live poll, without replaying a control request.
                with closing(runs.database()) as control:
                    self.server.manager.queue_messages(control,data['runs'])
                    self.server.manager.funding_status(control,data)
                data['token']=TOKEN
                data['mergeCount']=db.execute("SELECT count(*) FROM items WHERE step='merge'").fetchone()[0]
                data['storageCount']=db.execute("SELECT count(*) FROM items WHERE step='approved_storage'").fetchone()[0]
                data['workerLinked']=bool(self.server.manager.field_worker)
                data['workerErrors']=self.server.manager.worker_errors
                data['fieldRuns']=self.server.manager.field_runs
                data['supervisedAgent']=self.server.manager.supervised_agent
                data['localOcr']=local_ocr.installed()
                data['paidScan']=data['localOcr']
                data['agentOcr']=data['localOcr']
                data['sourceAgentPolicy']=runs.approval.agent_source.POLICY if data['supervisedAgent'] else None
                if data['supervisedAgent']:
                    data['catalogueModel']=runs.approval.agent_source.pricing.SOL
                    data['informationDates']=True
                    data['informationDateVersion']=runs.approval.agent_source.INFORMATION_DATE_VERSION
                    data['dateReviewVersion']=runs.approval.agent_source.DATE_REVIEW_VERSION
                    data['deliveryVersion']=runs.approval.agent_source.DELIVERY_VERSION
                    data['workspaceVersion']=runs.approval.agent_source.WORKSPACE_VERSION
                    data['criticalReviewVersion']=runs.approval.agent_source.CRITICAL_REVIEW_VERSION
                    data['compactReviewVersion']=runs.approval.agent_source.COMPACT_REVIEW_VERSION
                    data['nonBidderReview']=True
                    data['scopeInvestigationVersion']=runs.approval.agent_source.SCOPE_INVESTIGATION
                    data['scopeTextVersion']=runs.approval.agent_source.SCOPE_TEXT_VERSION
                    data['solAllPdfs']=True
                    data['documentInvestigationVersion']=runs.approval.agent_source.investigation.VERSION
                    data['relevanceReviewVersion']=runs.approval.agent_source.RELEVANCE_VERSION
                    data['pdfReviewVersion']=runs.approval.agent_source.PDF_REVIEW_VERSION
                    data['catalogueReviewFormat']=runs.approval.agent_source.SOL_FORMAT
                data['agentCodex']=self.server.manager.supervised_agent
                data['codexFallback']=self.server.manager.supervised_agent
                if q.get('catalog'):
                    data['classOptions']=runs.verification.model.OPTIONS
                    data['classEfforts']=runs.verification.model.EFFORTS
                    data['catalog']={r['city']:dict(home=r['home'],registers=r['routes'],gaps=gaps(db,r['city']))
                        for r in db.execute("""SELECT a.city,a.home,count(s.id) routes FROM authorities a
                        LEFT JOIN sources s ON a.city=s.city AND s.kind IN ('register','json','sitemap','table')
                        AND s.status='ready' GROUP BY a.city""")}
                if city:=q.get('city'):
                    a = db.execute('SELECT home FROM authorities WHERE city=?',(city,)).fetchone()
                    L.require(a,'Unknown city')
                    data.update(home=a['home'],gaps=gaps(db,city))
            elif url.path=='/api/publishers':
                import publisher_network
                with closing(L.connect(L.STATE/'runs.sqlite3','ro')) as control:
                    data=publisher_network.report(control,db,int(q['run']))
            elif url.path=='/api/registry':
                if q.get('host'):
                    data=source_registry.addresses(db,q)
                elif q.get('city'):
                    data=source_registry.publishers(db,q['city'])
                else:
                    data=source_registry.summary(db)
            elif url.path=='/api/overview':
                data = overview(db,q.get('city',''))
            elif url.path=='/api/list':
                data = listing(db,q)
            elif url.path=='/api/detail':
                stored=q['entity']=='archive' and q.get('stored')=='1'
                if stored and self.headers.get('X-Desk-Token')!=TOKEN:
                    return self.reply(403,{'error':'Open stored fields from Collection Desk.'})
                data = detail(db,q['entity'],q['id'],self.server.manager.storage_outcomes,stored=stored)
                if data.get('fields',{}).get('can_reassess') and not self.server.manager.supervised_agent:
                    data['fields']['can_reassess']=False
                if data.get('storage'):
                    with closing(runs.database()) as control:
                        ident=int(q['id'])
                        data['storage']['linked']=(runs.approval.legacy_update(db,ident)
                                                   or bool(self.server.manager.worker_for(control,ident)))
                if q['entity']=='item':
                    with closing(runs.database()) as control:
                        data['classificationJob']=classification_job(control,data,int(q.get('run',0)))
                        job=data['classificationJob'] or {}
                        if job.get('status')=='outside':
                            data.pop('fields',None)
                            if data.get('accessProblem') in ('Incomplete or provisional worker result',
                                                           'The permitted use of this original is restricted or unresolved.'):
                                data.pop('accessProblem')
                        if (self.server.manager.supervised_agent and job.get('status')=='held'
                                and job.get('runStatus')=='paused' and not job.get('reserved')
                                and any(reason in (job.get('message') or '') for reason in
                                        ('Repeated inspection without progress',runs.approval.agent.LIMIT_STOP))):
                            try:
                                with closing(runs.approval.open_managed(data['id'])) as worker:
                                    data['canRecover']=runs.fields.recovery_available(worker,data['id'])
                            except (ValueError,TypeError,KeyError,OSError,sqlite3.Error):
                                pass
                        if data.get('reading') or data.get('reclassifiable') or data.get('verifiable'):
                            data['reviewHistory']=runs.verification.auto.history(control,data['id'])
                if q['entity']=='archive' and data.get('reviewItem'):
                    with closing(runs.database()) as control:
                        data['reviewHistory']=runs.verification.auto.history(control,data['reviewItem'])
            else:
                return self.reply(404,{'error':'Unknown route'})
            self.reply(200,data)

    def dispatch(self,post):
        try:
            self.handle_api(post)
        except (BrokenPipeError,ConnectionResetError):
            pass
        except Exception as exc:
            self.reply(400,{'error':str(exc)})

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

def configured_manager(worker=None):
    return runs.Manager(worker,field_runs=os.environ.get('COLLECTION_VERIFIED_FIELDS')=='1',
                        supervised_agent=os.environ.get('COLLECTION_SUPERVISED_AGENT')=='1')


def serve(worker=None):
    if worker:
        worker=worker.resolve(strict=True)
        with closing(L.connect(worker,'ro')) as source:
            source.execute('select id,packet,seal,result from docs limit 0')
        runs.approval.LINKED_WORKER=worker
    with ThreadingHTTPServer(('127.0.0.1',PORT),Handler) as http:
        print(f'Collection desk at http://127.0.0.1:{PORT}/',flush=True)
        with L.exclusive('.desk.lock'), status_reader() as reader:
            http.status_reader=reader
            http.manager = configured_manager(worker)
            http.manager.start()
            try:
                http.serve_forever()
            finally:
                http.manager.shutdown()

