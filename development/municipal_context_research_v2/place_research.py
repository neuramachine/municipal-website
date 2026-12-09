"""Source-reviewed places and question plans. Retrieval never creates identity."""
from __future__ import annotations
import argparse
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote
from research_store import DB, ROOT, ro, norm, now, digest, read_json, write_json, verify_inputs

PLACE_COLUMNS=['id','municipality_id','name_he','kind','precision','street_he','house_number',
 'neighborhood_he','block_number','parcel_number','parcel_scope','latitude','longitude','crs',
 'geometry_json','geometry_source_id','geometry_observed_at','location_limit_he','review_id','payload']

def initialize():
    with sqlite3.connect(DB) as c:
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='places'").fetchone():
            raise ValueError('Place schema already exists; do not overwrite research')
        c.executescript((ROOT/'data/place_schema.sql').read_text())

def promote():
    """Only project explicit, reviewed judgments; no semantic inference in this step."""
    verify_inputs()
    final=read_json(ROOT/'validation/FINAL_DECISIONS.json')
    if final['status']!='review_complete':raise ValueError('Independent validation incomplete')
    if digest(ROOT/'validation/INDEPENDENT_REVIEW.json')!=final['independent_review_sha256']:
        raise ValueError('Review changed since comparison')
    units={u['id']:u for u in final['units']}
    c=sqlite3.connect(DB);c.execute('PRAGMA foreign_keys=ON')
    if c.execute('SELECT count(*) FROM place_reviews').fetchone()[0]:raise ValueError('Preserve admitted version')
    try:
        with c:
            for u in units.values():
                if u['review'] is None or u['result'] not in ('confirmed','corrected','unable_to_judge'):
                    raise ValueError('Unreviewed unit '+u['id'])
                c.execute('INSERT INTO place_reviews VALUES(?,?,?,?,?,?,?,?,?)',
                  (u['id'],u['unit_type'],json.dumps(u.get('initial_record',u['initial']),ensure_ascii=False),
                   json.dumps(u['review'],ensure_ascii=False),json.dumps(u.get('adjudication'),ensure_ascii=False) if u.get('adjudication') else None,
                   u['result'],json.dumps(u['final'],ensure_ascii=False),json.dumps(u['source_refs'],ensure_ascii=False),u.get('uncertainty','')))
            for p in final['places']:
                review=units[p['review_id']]
                if review['result']=='unable_to_judge':raise ValueError('Unresolved place cannot be admitted')
                row={**p,'payload':json.dumps(p,ensure_ascii=False)}
                c.execute('INSERT INTO places VALUES('+','.join('?' for _ in PLACE_COLUMNS)+')',[row.get(k) for k in PLACE_COLUMNS])
            for u in units.values():
                f=u['final'];typ=u['unit_type'];refs=json.dumps(u['source_refs'],ensure_ascii=False)
                if typ=='item':
                    place_id=(f.get('place') or {}).get('id')
                    if u['result']=='unable_to_judge':place_id=None
                    record=c.execute('SELECT municipality_id FROM records WHERE id=?',(u['record_id'],)).fetchone()
                    if place_id:
                        city=c.execute('SELECT municipality_id FROM places WHERE id=?',(place_id,)).fetchone()
                        if not city or record[0]!=city[0]:raise ValueError('Municipality mismatch')
                    c.execute('INSERT INTO place_mentions VALUES(?,?,?,?,?,?,?)',(u['record_id'],place_id,f['role_he'],
                      'source_identified' if place_id else 'unable_to_locate',refs,u['id'],f.get('unknown_he')))
                elif typ=='relation':
                    cities=[c.execute('SELECT municipality_id FROM records WHERE id=?',(f[k],)).fetchone()[0] for k in ('from_record','to_record')]
                    if f['admitted'] and (cities[0]!=cities[1] or u['result']=='unable_to_judge'):
                        raise ValueError('Unresolved or cross-city relation cannot be admitted')
                    c.execute('INSERT INTO place_relations VALUES(?,?,?,?,?,?,?,?,?)',(u['id'],f['from_record'],f['to_record'],f['relation'],int(f['admitted']),f['explanation_he'],f['limit_he'],u['id'],refs))
                elif typ=='context' and u['result']!='unable_to_judge':
                    c.execute('INSERT INTO place_context VALUES(?,?,?,?,?,?,?,?,?)',(u['id'],f['case_id'],f.get('place_id'),f['title_he'],f['body_he'],f['limit_he'],refs,f['date_role'],u['id']))
                    if f.get('alias_he') and f.get('place_id'):
                        c.execute('INSERT INTO place_aliases VALUES(?,?,?,?)',(f['place_id'],f['alias_he'],refs,u['id']))
                elif typ=='correction' and u['result']!='unable_to_judge':
                    row=json.loads(c.execute('SELECT payload FROM cases WHERE id=?',(f['case_id'],)).fetchone()[0])
                    row['summary_he']=f['summary_he'];row['correction_review_id']=u['id']
                    c.execute('UPDATE cases SET payload=? WHERE id=?',(json.dumps(row,ensure_ascii=False),f['case_id']))
                elif typ=='question' and u['result']!='unable_to_judge':
                    c.execute('INSERT INTO resident_questions VALUES(?,?,?,?,?,?,?,?,?)',(u['id'],f['case_id'],f['municipality_id'],f['question_he'],f['rationale_he'],json.dumps(f['evidence_needs'],ensure_ascii=False),json.dumps(f['source_record_ids']),f['status'],json.dumps(f,ensure_ascii=False)))
            for p in (ROOT/'sources').glob('*/source.json'):
                s=read_json(p)
                if digest(s['path'])!=s['sha256']:raise ValueError('Changed source snapshot')
                # Capture metadata is preserved; adjudicated date roles live in this projection.
                s.update(final.get('source_metadata_corrections',{}).get(s['id'],{}))
                c.execute('INSERT INTO sources VALUES(?,?)',(s['id'],json.dumps(s,ensure_ascii=False)))
            for file in ['LOCAL_SEARCHES.json','WEB_SEARCHES.json']:
                for r in read_json(ROOT/'data'/file)['receipts']:
                    # Preserve the raw receipt; expose later source corrections separately.
                    r.update(final.get('search_receipt_corrections',{}).get(r['id'],{}))
                    c.execute('INSERT INTO research_searches VALUES(?,?,?,?,?,?,?,?,?)',(r['id'],r['question_id'],r['provider'],r['query'],r['searched_at'],json.dumps(r.get('filters',{}),ensure_ascii=False),json.dumps(r['results'],ensure_ascii=False),r.get('source_version'),r['disposition_he']))
            for s in read_json(ROOT/'data/SOURCE_POLICIES.json'):
                c.execute('INSERT INTO source_policies VALUES(?,?,?,?,?,?,?)',(s['id'],s['provider'],s['role'],s['source_url'],s['reuse_status'],s['geometry_status'],json.dumps(s,ensure_ascii=False)))
            c.execute('INSERT OR REPLACE INTO metadata VALUES(?,?)',('question_place_version',json.dumps({'version':'2','created_at':now(),'human_review':'not_performed','semantic_review':'independent_codex','map':'empty'})))
    finally:c.close()
    apply_projection_corrections()

def apply_projection_corrections():
    """Carry reviewed corrections into inherited display fields without changing inputs."""
    corrections=read_json(ROOT/'validation/PROJECTION_CORRECTIONS.json')
    with sqlite3.connect(DB) as c:
        for change in corrections['changes']:
            row=json.loads(c.execute('SELECT payload FROM cases WHERE id=?',(change['case_id'],)).fetchone()[0])
            for field,value in change['after'].items():
                if row[field] not in (change['before'][field],value):
                    raise ValueError('Unexpected display version: '+field)
                row[field]=value
            c.execute('UPDATE cases SET payload=? WHERE id=?',(json.dumps(row,ensure_ascii=False),change['case_id']))
        c.execute('INSERT OR REPLACE INTO metadata VALUES(?,?)',('source_media',json.dumps(read_json(ROOT/'validation/SOURCE_MEDIA.json'),ensure_ascii=False)))
    export_database()

def list_questions():
    with ro(DB) as c:return [json.loads(r[0]) for r in c.execute('SELECT payload FROM resident_questions ORDER BY rowid')]

def list_places(city=''):
    with ro(DB) as c:
        return [dict(r) for r in c.execute('SELECT p.*,count(m.record_id) AS record_count FROM places p LEFT JOIN place_mentions m ON m.place_id=p.id'+(' WHERE p.municipality_id=?' if city else '')+' GROUP BY p.id ORDER BY p.name_he',([city] if city else []))]

def token_match(query,text):
    """Whole numbers prevent 8/18 confusion. Hebrew prefix matching is retrieval only."""
    wanted=norm(query).split();have=norm(text).split()
    return all(any(a==b if a.isdigit() else (a==b or (len(a)>=3 and (b.startswith(a) or b.endswith(a)))) for b in have) for a in wanted)

def find_places(query,city='',include_external=True):
    if not query.strip():return []
    with ro(DB) as c:
        hits=[]
        for p in list_places(city):
            # Address components are source fields, not generated geocoding candidates.
            base=' '.join(str(p[k] or '') for k in ['name_he','street_he','house_number','neighborhood_he','block_number','parcel_number'])
            aliases=[r[0] for r in c.execute('SELECT alias_he FROM place_aliases WHERE place_id=?',(p['id'],))] if include_external else []
            if token_match(query,base) or any(token_match(query,base+' '+a) for a in aliases):hits.append(p)
        return hits

def place_search(query,city='',topic='',date_from='',date_to='',include_external=True,limit=100):
    places=find_places(query,city,include_external);out=[]
    with ro(DB) as c:
        for p in places:
            for row in c.execute('SELECT r.id,r.source_key,r.municipality_id,r.date,r.title_he,r.body_he,r.status,r.origin,r.source_ref FROM records r JOIN place_mentions m ON m.record_id=r.id WHERE m.place_id=? AND r.municipality_id=? ORDER BY r.date,r.id',(p['id'],p['municipality_id'])):
                r=dict(row)
                if date_from and (not r['date'] or r['date']<date_from):continue
                if date_to and (not r['date'] or r['date']>date_to):continue
                if topic and not c.execute("SELECT 1 FROM facets WHERE record_id=? AND kind='topic' AND value=?",(r['id'],topic)).fetchone():continue
                r.update(place_id=p['id'],place_name_he=p['name_he'],match_reason_he='קישור לפי כתובת או שם מתקן; לא כל פריט מציין חלקה, ואין בכך הוכחת ביצוע')
                out.append(r)
    return {'places':places,'results':out[:limit],'count':len(out),'include_external_aliases':include_external}

def detail(place_id,city=''):
    with ro(DB) as c:
        row=c.execute('SELECT * FROM places WHERE id=?',(place_id,)).fetchone()
        if not row or (city and row['municipality_id']!=city):raise KeyError(place_id)
        p=dict(row);p.pop('payload',None)
        p['mentions']=[];p['source_refs']=[]
        for row in c.execute('SELECT r.id,r.title_he,r.date,m.role_he,m.source_refs_json FROM place_mentions m JOIN records r ON r.id=m.record_id WHERE m.place_id=? ORDER BY r.date,r.id',(place_id,)):
            x=dict(row);x['source_refs']=json.loads(x.pop('source_refs_json'));p['mentions'].append(x)
        canonical=json.loads(c.execute('SELECT evidence_json FROM place_reviews WHERE id=?',(p['review_id'],)).fetchone()[0]);p['source_refs']=canonical
        p['aliases']=[r[0] for r in c.execute('SELECT alias_he FROM place_aliases WHERE place_id=?',(place_id,))]
        return p

def item_places(record_id):
    with ro(DB) as c:
        row=c.execute('SELECT * FROM place_mentions WHERE record_id=?',(record_id,)).fetchone()
        if not row:return None
        r=dict(row);r['source_refs']=json.loads(r.pop('source_refs_json'))
        r['place']=detail(r['place_id']) if r['place_id'] else None
        return r

def case_research(case_id):
    with ro(DB) as c:
        question=c.execute('SELECT payload FROM resident_questions WHERE case_id=?',(case_id,)).fetchone()
        contexts=[]
        for row in c.execute('SELECT * FROM place_context WHERE case_id=? ORDER BY id',(case_id,)):
            x=dict(row);x['source_refs']=json.loads(x.pop('source_refs_json'));contexts.append(x)
        receipts=[]
        if question:
            q=json.loads(question[0])
            for row in c.execute('SELECT * FROM research_searches WHERE question_id=? ORDER BY searched_at,id',(q['id'],)):
                x=dict(row);x['results']=json.loads(x.pop('results_json'));x['filters']=json.loads(x.pop('filters_json'))
                if x['provider'].startswith('Google'):x['search_url']='https://www.google.com/search?q='+quote(x['query'])
                receipts.append(x)
        relations=[]
        if question:
            ids=set(q['source_record_ids'])
            for row in c.execute('SELECT * FROM place_relations ORDER BY id'):
                if row['from_record'] in ids and row['to_record'] in ids:
                    x=dict(row);x['source_refs']=json.loads(x.pop('source_refs_json'));relations.append(x)
        return {'question':json.loads(question[0]) if question else None,'contexts':contexts,'searches':receipts,'relations':relations}

def export_database():
    with ro(DB) as c:
        tables=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'search_%' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        data={t:[dict(r) for r in c.execute('SELECT * FROM "'+t+'" ORDER BY rowid')] for t in tables}
    write_json(ROOT/'data/research-export.json',{'schema_version':2,'exported_at':now(),'source_database':str(DB),'source_sha256':digest(DB),'tables':data})

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['initialize','promote','export','apply-projection-corrections']);args=p.parse_args()
    {'initialize':initialize,'promote':promote,'export':export_database,'apply-projection-corrections':apply_projection_corrections}[args.action]()
