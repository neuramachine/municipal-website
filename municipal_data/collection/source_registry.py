"""Read archive references on demand. Only operator-reviewed URLs enter monitoring."""
from contextlib import closing
import json
from pathlib import PurePosixPath
import re
import time
from urllib.parse import unquote, urlsplit

import ledger as L
from document_links_2020 import DOCUMENT_SUFFIXES

INDEXES=('register','table','sitemap','json')
RELATIONS=('municipality','committee','municipal_company','government','context')
FAMILIES=('protocols','finance','planning','audit','procurement','work_plans','other')


def public_host(url):
    try:
        host=L.domain(url)
        if (not host or not L.allowed(url,[host]) or '#' in url or '@' in urlsplit(url).netloc or
                re.search(r'\s',url) or not re.fullmatch(r'(?:[a-z0-9-]+\.)+[a-z]{2,}',host) or
                host.endswith(('.localhost','.local','.internal'))):
            return ''
        return host
    except (ValueError,TypeError,AttributeError):
        return ''


def summary(db):
    return [dict(r) for r in db.execute("""SELECT a.city,a.he,a.home,
      count(*) FILTER (WHERE s.status='ready' AND s.kind IN ('register','table','sitemap','json')) AS indexes,
      count(*) FILTER (WHERE s.status='ready' AND s.kind IN ('article','file')) AS files,
      count(*) FILTER (WHERE s.status IN ('check','failed')) AS attention,
      max(s.last) AS last FROM authorities a LEFT JOIN sources s ON s.city=a.city
      GROUP BY a.city ORDER BY indexes=0 DESC,a.city COLLATE NOCASE""")]


def publishers(db,city):
    authority=db.execute('SELECT home FROM authorities WHERE city=?',(city,)).fetchone()
    L.require(authority,'Choose a municipality.')
    home=L.domain(authority['home'] or '')
    groups={}
    def group(host):
        if host not in groups:
            groups[host]=dict(host=host,primary=host==home,indexes=0,files=0,attention=0,
                              paused=0,last=0,archive=0,examples=[],managed=0)
        return groups[host]
    if home:
        group(home)['home']=authority['home'] if public_host(authority['home']) else ''
    for row in db.execute("""SELECT url,kind,status,last,json_extract(proof,'$.registry') AS managed
                           FROM sources WHERE city=?""",(city,)):
        host=L.domain(row['url'])
        if not host:
            continue
        g=group(host)
        if row['status']=='ready':
            g['indexes' if row['kind'] in INDEXES else 'files']+=1
        else:
            g['paused' if row['status']=='paused' else 'attention']+=1
        g['last']=max(g['last'],row['last'] or 0)
        g['managed']+=bool(row['managed'])
    # Use the municipality index instead of reading every document in the corpus.
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        for url,doc in arc.execute("""SELECT u.url,d.id FROM documents d JOIN source_urls u
            ON u.document_id=d.id WHERE d.municipality=? AND d.retrieval_status!='sealed_not_opened'""",(city,)):
            host=public_host(url)
            if not host:
                continue
            g=group(host)
            g['archive']+=1
            if len(g['examples'])<3:
                kind='file' if PurePosixPath(unquote(urlsplit(url).path)).suffix.lower() in DOCUMENT_SUFFIXES else 'register'
                g['examples'].append(dict(url=url,doc=doc,kind=kind))
    return sorted(groups.values(),key=lambda g:(not g['primary'],not g['managed'],-g['archive'],g['host']))


def addresses(db,q):
    db.create_function('publisher_host',1,L.domain)
    params=(q['city'],q['host'],q.get('search','')[:160])
    offset=max(0,int(q.get('offset',0)))
    clause=""" FROM sources WHERE city=? AND publisher_host(url)=?
               AND instr(lower(url||' '||title),lower(?))"""
    total=db.execute('SELECT count(*)'+clause,params).fetchone()[0]
    rows=db.execute("""SELECT id,url,kind,title,status,last,hints,origin,
                      json_extract(proof,'$.registry') AS approval"""+clause+"""
                      ORDER BY approval IS NOT NULL DESC,status='paused' DESC,
                      status='check' DESC,kind='register' DESC,id DESC LIMIT 20 OFFSET ?""",(*params,offset))
    return dict(total=total,items=[dict(r,approval=json.loads(r['approval'] or 'null')) for r in rows])


def change(db,body):
    city=body.get('city')
    L.require(db.execute('SELECT 1 FROM authorities WHERE city=?',(city,)).fetchone(),'Choose a municipality.')
    action=body.get('action')
    with L.desk_slot(),db:
        db.execute('BEGIN IMMEDIATE')
        if action in ('pause','resume'):
            row=L.get(db,'sources',body['id'])
            before,after=('ready','paused') if action=='pause' else ('paused','ready')
            L.require(row['city']==city and row['status']==before,'Source changed. Refresh the registry.')
            db.execute('UPDATE sources SET status=? WHERE id=?',(after,row['id']))
            L.event(db,'source',row['id'],'registry_'+action,dict(city=city,url=row['url']))
            return dict(id=row['id'],status=after)
        L.require(action=='approve' and body.get('confirmed') is True,'Confirm this public source.')
        url=body['url'].strip()
        kind=body['kind']
        family=body.get('family','')
        relation=body['relation']
        title=body['title'].strip()
        evidence=body['evidence'].strip()
        L.require(public_host(url) and url.startswith('https://'),'Use a public HTTPS address with no fragment or credentials.')
        L.require(kind in ('register','file','sitemap') and relation in RELATIONS and
                  (not family or family in FAMILIES),'Choose a valid source type, relationship and category.')
        if PurePosixPath(unquote(urlsplit(url).path)).suffix.lower() in DOCUMENT_SUFFIXES:
            L.require(kind=='file','Choose Document for this file address.')
        L.require(0<len(title)<=240 and 0<len(evidence)<=1000,'Enter a publisher or page name and verification evidence.')
        rows=db.execute('SELECT * FROM sources WHERE city=? AND url=?',(city,url)).fetchall()
        meta=dict(relation=relation,evidence=evidence,at=time.time(),city=city,url=url)
        hints=[family] if family else []
        # Apply the same year clues as discovered attachments, so the date filter
        # can pick up manually added documents without turning on undated files.
        years=[]
        if kind=='file':
            from bootstrap import survey_tools
            tools=survey_tools()
            years=tools.YEARS.findall(title) or tools.url_year_cues(url)
        if rows:
            L.require(len(rows)==1 and rows[0]['kind']==kind and rows[0]['status'] in ('check','failed'),
                      'Already registered or different type. Check the existing address.')
            row=rows[0]
            ident=row['id']
            proof=json.loads(row['proof'])
            L.require(isinstance(proof,dict),'Existing evidence needs inspection.')
            proof['registry']=meta
            hints=hints or json.loads(row['hints'])
            years=json.loads(row['years']) or years
            db.execute("""UPDATE sources SET status='ready',attempts=0,due=0,title=?,proof=?,hints=?,
                          years=?,priority=? WHERE id=?""",(title,L.encode(proof),L.encode(hints),
                          L.encode(years),L.score(hints,years),ident))
        else:
            ident=L.add_source(db,city,kind,url,title,hints,years,'registry',dict(registry=meta),[L.domain(url)])
        L.event(db,'source',ident,'registered',dict(**meta,kind=kind,title=title,family=family))
        return dict(id=ident,status='ready')


def approved(row):
    """Permission for this address only. No change to the authority's publisher identity."""
    proof=json.loads(row['proof'])
    entry=proof.get('registry') if isinstance(proof,dict) else None
    return isinstance(entry,dict) and entry.get('city')==row['city'] and entry.get('url')==row['url']


def request_hosts(db,row,hosts):
    host=L.domain(row['url'])
    if host in hosts:
        return hosts
    if approved(row):
        return [host]
    # An approved external index can supply its own attachments. Other hosts stay on hold.
    if row['kind']=='file':
        proof=json.loads(row['proof'])
        if isinstance(proof,dict) and proof.get('parent'):
            parent=L.get(db,'sources',proof['parent'])
            if (parent['city']==row['city'] and L.domain(parent['url'])==host
                    and parent['kind'] in INDEXES and approved(parent)):
                return [host]
    return hosts
