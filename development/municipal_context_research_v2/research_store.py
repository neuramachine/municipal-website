"""Isolated, read-only-source research index. Retrieval never admits a semantic link."""
from __future__ import annotations
import argparse, hashlib, json, re, sqlite3, unicodedata
from datetime import datetime, timezone
from os import environ
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from municipal_assets import registered_asset

BASE = ROOT.parent / 'codex_semantic_decisions_poc_v1'
DASHBOARD = ROOT.parent / 'municipal_dashboard'
ASK_DB = Path(environ.get('MUNICIPAL_ASK_DB', DASHBOARD / 'data/ask/ask.sqlite3')).expanduser().resolve()
DB = ROOT / 'data/research.sqlite3'

def now(): return datetime.now(timezone.utc).isoformat()
def digest(p): return hashlib.sha256(registered_asset(p).read_bytes()).hexdigest()
def write_json(p, value):
    p=Path(p); p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def read_json(p): return json.loads(Path(p).read_text())

def verify_inputs():
    # Preserve the recorded provenance and verify the same bytes at their new location.
    migrated = {
        '/Users/igor/Desktop/projects/Municipality/data/ask/ask.sqlite3': ASK_DB,
        '/Users/igor/Desktop/projects/Municipality/municipality.db': DASHBOARD / 'data/legacy.sqlite3',
    }
    for item in read_json(ROOT / 'data/INPUT_SNAPSHOT.json')['inputs']:
        path = migrated.get(item['path'], Path(item['path']))
        if digest(path) != item['sha256']:
            raise ValueError(f'Input changed: {path}')

def ro(p):
    c=sqlite3.connect(f'file:{p}?mode=ro',uri=True); c.row_factory=sqlite3.Row
    return c
def norm(text):
    # Orthographic normalization only; no guessed Hebrew entity identities.
    text=unicodedata.normalize('NFKC',text or '')
    text=''.join(c for c in text if not '\u0591'<=c<='\u05c7')
    # Search equivalence only; displayed Hebrew and source quotations stay intact.
    text=text.translate(str.maketrans('ךםןףץ','כמנפצ'))
    return re.sub(r'[^\w/]+',' ',text).strip().lower()

SCHEMA='''
PRAGMA foreign_keys=ON;
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE municipalities(id TEXT PRIMARY KEY,name_he TEXT NOT NULL);
CREATE TABLE topics(id TEXT PRIMARY KEY,parent_id TEXT,label_he TEXT NOT NULL);
CREATE TABLE records(id TEXT PRIMARY KEY,source_key TEXT,municipality_id TEXT NOT NULL,
 date TEXT,title_he TEXT NOT NULL,body_he TEXT NOT NULL,status TEXT NOT NULL,
 origin TEXT NOT NULL,source_sha256 TEXT NOT NULL,source_ref TEXT NOT NULL,payload TEXT NOT NULL);
CREATE TABLE facets(record_id TEXT REFERENCES records(id),kind TEXT,value TEXT,label_he TEXT,
 PRIMARY KEY(record_id,kind,value));
CREATE INDEX city_date ON records(municipality_id,date);
CREATE INDEX facet_lookup ON facets(kind,value,record_id);
CREATE VIRTUAL TABLE search USING fts5(record_id UNINDEXED,title,body,topic,person,place,
 decision,event,project,organization,theme,tokenize='unicode61');
CREATE TABLE search_receipts(id INTEGER PRIMARY KEY,created_at TEXT,case_id TEXT,query TEXT,
 filters_json TEXT,results_json TEXT);
CREATE TABLE sources(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
CREATE TABLE cases(id TEXT PRIMARY KEY,payload TEXT NOT NULL);
CREATE TABLE judgments(id TEXT PRIMARY KEY,initial_json TEXT NOT NULL,review_json TEXT,
 final_json TEXT,validation_status TEXT);
CREATE TABLE facet_judgments(record_id TEXT PRIMARY KEY REFERENCES records(id),
 initial_json TEXT NOT NULL,review_json TEXT NOT NULL,adjudication_json TEXT,
 final_json TEXT NOT NULL,validation_status TEXT NOT NULL);
CREATE TABLE links(id TEXT PRIMARY KEY,from_id TEXT,to_id TEXT,municipality_id TEXT,
 relation TEXT,evidence_json TEXT,judgment_id TEXT REFERENCES judgments(id));
'''

def insert_record(c,r,facets):
    c.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?)',tuple(r[k] for k in
        ['id','source_key','municipality_id','date','title_he','body_he','status','origin',
         'source_sha256','source_ref','payload']))
    grouped={k:[] for k in ['topic','person','place','decision','event','project','organization','theme']}
    for kind,value,label in set(facets):
        c.execute('INSERT OR IGNORE INTO facets VALUES(?,?,?,?)',(r['id'],kind,value,label))
        if kind in grouped: grouped[kind].append(label)
    c.execute('INSERT INTO search VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        [r['id'],norm(r['title_he']),norm(r['body_he'])]+[norm(' '.join(grouped[k])) for k in grouped])

def build():
    if DB.exists(): raise SystemExit('Index already exists; preserve its research receipts.')
    DB.parent.mkdir(parents=True,exist_ok=True)
    coverage=read_json(BASE/'data/PROCESSING_COVERAGE.json')
    blocked={d['sha256'] for d in coverage['documents'] if d['processing_status']=='blocked'}
    c=sqlite3.connect(DB); c.executescript(SCHEMA)
    source_paths=[ASK_DB,DASHBOARD/'data/legacy.sqlite3',BASE/'data/PROCESSING_COVERAGE.json']
    snapshots=[{'path':str(p),'sha256':digest(p),'size_bytes':p.stat().st_size} for p in source_paths]
    a=ro(source_paths[0]); legacy=ro(source_paths[1])
    for row in a.execute('SELECT id,name_he FROM municipalities'):
        if re.search('[\u05d0-\u05ea]',row['name_he'] or ''): c.execute('INSERT INTO municipalities VALUES(?,?)',tuple(row))
    topics={r['id']:dict(r) for r in a.execute('SELECT * FROM topics')}
    for r in topics.values(): c.execute('INSERT INTO topics VALUES(?,?,?)',(r['id'],r['parent_id'],r['label_he']))
    entities={r['id']:dict(r) for r in a.execute('SELECT * FROM entities')}
    docs={r['id']:dict(r) for r in a.execute('SELECT * FROM documents')}
    skipped=[]
    for row in a.execute('SELECT * FROM items ORDER BY source_order'):
        r=dict(row); p=json.loads(r['payload']); doc=docs[r['document_id']]
        if doc['sha256'] in blocked: skipped.append(r['id']);continue
        facets=[]
        for t, in a.execute('SELECT topic_id FROM item_topics WHERE item_id=?',(r['id'],)):
            seen=set()
            while t and t not in seen:
                seen.add(t);node=topics[t];facets.append(('topic',t,node['label_he']))
                node_payload=json.loads(node['payload'])
                if node_payload.get('kind')=='project': facets.append(('project',t,node['label_he']))
                t=node['parent_id']
        for eid,role in a.execute('SELECT entity_id,role_he FROM entity_occurrences WHERE item_id=?',(r['id'],)):
            e=entities[eid];kind='organization' if e['kind']=='funding_body' else e['kind']
            facets.append((kind,eid,e['name_he']))
        # Decision/event fields are source identifiers, dates and reviewed status,
        # not new named-event extraction or inferred project assignments.
        facets.extend([('decision',p['initial_record_id'],r['title_he']),('event',r['meeting_id'],r['date'] or '')])
        insert_record(c,dict(id=r['id'],source_key=p['initial_record_id'],municipality_id=r['municipality_id'],
            date=r['date'],title_he=r['title_he'],body_he=r['summary_he'],status='reused_source_reviewed',
            origin='baseline',source_sha256=doc['sha256'],source_ref=doc['original_path'],payload=r['payload']),facets)
    legacy_sites={}
    for row in legacy.execute('SELECT * FROM source_site'):
        s=dict(row);mid='municipality-'+s['municipality_slug'].replace('_','-');legacy_sites[s['id']]=mid
        # Labels come from source_site, with source-language aliases for slugs.
        names={'ashdod':'אשדוד','hod_hasharon':'הוד השרון','tel_aviv':'תל אביב'}
        c.execute('INSERT OR IGNORE INTO municipalities VALUES(?,?)',(mid,names.get(s['municipality_slug'],s['name'])))
    query='''SELECT r.*,v.sha256,d.source_site_id,d.canonical_url FROM retrieval_artifact r
      JOIN document_version v ON v.id=r.document_version_id JOIN document d ON d.id=r.document_id ORDER BY r.id'''
    for row in legacy.execute(query):
        r=dict(row)
        if r['sha256'] in blocked:skipped.append('legacy:'+r['artifact_id']);continue
        m=json.loads(r['metadata_json']);facets=[]
        for key in ['root','child']:
            label=m.get(key+'_label_he');tid=m.get(key+'_topic_id')
            if label and tid:facets.append(('topic','legacy:'+str(tid),label))
        # Legacy topic annotations remain unreviewed. They can retrieve a passage,
        # never justify a link or supply validated person/place/event identities.
        payload={'artifact_id':r['artifact_id'],'document_version_id':r['document_version_id'],
                 'start_page':r['start_page'],'end_page':r['end_page'],'metadata':m,
                 'canonical_url':r['canonical_url'],'review_status':'validation_not_run'}
        insert_record(c,dict(id='legacy:'+r['artifact_id'],source_key=r['artifact_id'],
            municipality_id=legacy_sites[r['source_site_id']],date=r['meeting_date'],
            title_he=r['title_he'] or '',body_he=r['body_text'] or '',status='validation_not_run',
            origin='legacy',source_sha256=r['sha256'],source_ref=r['canonical_url'],
            payload=json.dumps(payload,ensure_ascii=False)),facets)
    receipt={'created_at':now(),'inputs':snapshots,'blocked_source_hashes':sorted(blocked),
             'skipped_records':skipped,'records_by_origin':dict(c.execute('SELECT origin,count(*) FROM records GROUP BY origin')),
             'facets_by_kind':dict(c.execute('SELECT kind,count(*) FROM facets GROUP BY kind')),
             'coverage_note':'Legacy topic metadata is unreviewed. Missing typed entities are not invented.',
             'production':'off','sealed':'closed','automation':'paused'}
    c.execute('INSERT INTO metadata VALUES(?,?)',('input_snapshot',json.dumps(receipt,ensure_ascii=False)))
    c.commit();c.close();a.close();legacy.close();write_json(ROOT/'data/INPUT_SNAPSHOT.json',receipt)
    print(json.dumps(receipt,ensure_ascii=False,indent=2))

def search(query='',city='',kind='',topic='',date_from='',date_to='',limit=40,case_id=None,record_receipt=False):
    c=sqlite3.connect(DB) if record_receipt else ro(DB);c.row_factory=sqlite3.Row
    filters={k:v for k,v in dict(city=city,kind=kind,topic=topic,date_from=date_from,date_to=date_to,limit=limit).items() if v}
    conditions=[];params=[];fts=norm(query)
    allowed={'topic','person','place','decision','event','project','organization','theme'}
    if kind and kind not in allowed: raise ValueError('Unknown search field')
    if fts:
        terms=re.findall(r'[\w/]+',fts)[:24]
        expression=' AND '.join('"'+t+'"*' for t in terms)
        if kind:expression=f'{kind} : ({expression})'
        table='records r JOIN search s ON s.record_id=r.id';conditions.append('search MATCH ?');params.append(expression)
        order='bm25(search,0,5,1,3,3,3,2,2,3,3,2),r.date DESC,r.id'
    else:table='records r';order='r.date DESC,r.id'
    if city: conditions.append('r.municipality_id=?');params.append(city)
    if kind and not fts:conditions.append('EXISTS (SELECT 1 FROM facets f WHERE f.record_id=r.id AND f.kind=?)');params.append(kind)
    if topic:conditions.append("EXISTS (SELECT 1 FROM facets f WHERE f.record_id=r.id AND f.kind='topic' AND f.value=?)");params.append(topic)
    if date_from:conditions.append('r.date>=?');params.append(date_from)
    if date_to:conditions.append('r.date<=?');params.append(date_to)
    where=' WHERE '+' AND '.join(conditions) if conditions else ''
    sql='SELECT r.id,r.source_key,r.municipality_id,r.date,r.title_he,r.body_he,r.status,r.origin,r.source_ref FROM '+table+where
    count=c.execute('SELECT count(*) FROM '+table+where,params).fetchone()[0]
    match_mode='token_prefix' if fts else 'filters'
    if not count and fts and all(len(t)>=3 for t in terms):
        # Hebrew particles often attach to a word (e.g. a name after a
        # preposition). Bounded substring retrieval improves discovery without
        # asserting a grammatical analysis or a semantic entity identity.
        columns=[kind] if kind else ['title','body','topic','person','place','decision','event','project','organization','theme']
        joined=" || ' ' || ".join('s.'+k for k in columns)
        conditions[0]=' AND '.join(f'instr({joined},?)>0' for _ in terms)
        params=terms+params[1:];where=' WHERE '+' AND '.join(conditions)
        order='r.date DESC,r.id';match_mode='text_contains'
        sql='SELECT r.id,r.source_key,r.municipality_id,r.date,r.title_he,r.body_he,r.status,r.origin,r.source_ref FROM '+table+where
        count=c.execute('SELECT count(*) FROM '+table+where,params).fetchone()[0]
    rows=[dict(r) for r in c.execute(sql+' ORDER BY '+order+' LIMIT ?',params+[min(max(int(limit),1),100)])]
    receipt_id=None
    if record_receipt:
        cur=c.execute('INSERT INTO search_receipts(created_at,case_id,query,filters_json,results_json) VALUES(?,?,?,?,?)',
            (now(),case_id,query,json.dumps(filters),json.dumps([r['id'] for r in rows])))
        receipt_id=cur.lastrowid;c.commit()
    c.close();return {'query':query,'filters':filters,'count':count,'results':rows,'receipt_id':receipt_id,'match_mode':match_mode}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['build','search']);p.add_argument('--query',default='');p.add_argument('--city',default='');p.add_argument('--kind',default='');p.add_argument('--case');args=p.parse_args()
    if args.action=='build':build()
    else:print(json.dumps(search(args.query,args.city,args.kind,case_id=args.case,record_receipt=bool(args.case)),ensure_ascii=False,indent=2))
