"""Read-only protocol locations and full-inventory retrieval for the map UI."""
import hashlib,json,re,sqlite3,unicodedata
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode
ROOT=Path(__file__).resolve().parent
DB=ROOT/'data/context.sqlite3'
ARCHIVE=ROOT/'data/inventory.sqlite3'

@contextmanager
def connect(path=DB):
    con=sqlite3.connect(f'file:{path}?mode=ro',uri=True);con.row_factory=sqlite3.Row
    try:yield con
    finally:con.close()

def norm(value):
    text=unicodedata.normalize('NFKC',value or '')
    text=''.join(c for c in text if not '\u0591'<=c<='\u05c7')
    return re.sub(r'[^\w]+',' ',text).strip().lower()

def row_place(con,row):
    p=dict(row);p.pop('payload_json',None)
    p['aliases']=[x[0] for x in con.execute('SELECT label_he FROM aliases WHERE place_id=?',(p['id'],))]
    p['features']=[dict(x) for x in con.execute('SELECT f.id,f.name_he,f.kind,f.map_url,pf.relation,pf.limit_he FROM place_features pf JOIN features f ON f.id=pf.feature_id WHERE pf.place_id=?',(p['id'],))]
    p['record_count']=con.execute('SELECT count(DISTINCT record_id) FROM mentions WHERE place_id=?',(p['id'],)).fetchone()[0]
    p['municipality_he']=con.execute('SELECT name_he FROM municipalities WHERE id=?',(p['municipality_id'],)).fetchone()[0]
    return p

def search_places(query='',city=''):
    terms=norm(query).split()
    with connect() as con:
        result=[]
        rows=con.execute('SELECT * FROM places'+(' WHERE municipality_id=?' if city else '')+' ORDER BY name_he',([city] if city else []))
        for row in rows:
            p=row_place(con,row)
            tokens=norm(' '.join([p['name_he'],p['municipality_he']]+p['aliases'])).split()
            # Number equality prevents house 8 from matching house 18. This is
            # search matching, never evidence that two places are identical.
            if all(any(t==v if t.isdigit() else t in v for v in tokens) for t in terms):result.append(p)
    return {'places':result,'count':len(result)}

def place_detail(id,section='contextual-research'):
    with connect() as con:
        row=con.execute('SELECT * FROM places WHERE id=?',(id,)).fetchone()
        if not row:raise KeyError(id)
        p=row_place(con,row);p['mentions']=[]
        for row in con.execute('SELECT r.*,m.role_he,m.source_refs_json,m.validation_id FROM mentions m JOIN records r ON r.id=m.record_id WHERE m.place_id=? ORDER BY r.date,r.id',(id,)):
            item=dict(row);item['source_refs']=json.loads(item.pop('source_refs_json'))
            target=section
            if item['section']=='research_only':target='contextual-research'
            elif item['section']=='municipalities_only':target='municipalities'
            item['href']='/'+target+'/ask?'+urlencode({'municipality':item['municipality_id'],'view':'records','record':item['id']})
            p['mentions'].append(item)
        return p

def context(params):
    city=params.get('municipality','');record=params.get('record','');history=params.get('history','')
    if params.get('scope','').startswith('history:'):history=params['scope'][8:]
    section=params.get('section','contextual-research')
    with connect() as con:
        if params.get('event'):
            r=con.execute('SELECT record_id FROM event_records WHERE event_id=?',(params['event'],)).fetchone()
            if r:record=r[0]
        case=con.execute('SELECT case_id FROM history_records WHERE history_id=? AND case_id IS NOT NULL LIMIT 1',(history,)).fetchone()
        question=con.execute('SELECT * FROM questions WHERE case_id=? AND municipality_id=?',(case[0],city)).fetchone() if case else None
        if record:
            selected=[record] if con.execute('SELECT 1 FROM records WHERE id=? AND municipality_id=?',(record,city)).fetchone() else []
        elif question:
            selected=json.loads(question['payload_json'])['source_record_ids']
        else:
            selected=[x[0] for x in con.execute('SELECT h.record_id FROM history_records h JOIN records r ON r.id=h.record_id WHERE history_id=? AND municipality_id=?',(history,city))]
        place_ids=set()
        for rid in selected:
            place_ids.update(x[0] for x in con.execute('SELECT place_id FROM mentions WHERE record_id=?',(rid,)))
        places=[row_place(con,row) for row in con.execute('SELECT * FROM places WHERE municipality_id=? ORDER BY name_he',(city,)) if row['id'] in place_ids]
        primary={x[0] for x in con.execute('SELECT record_id FROM history_records WHERE history_id=?',(history,))}
        order={rid:index for index,rid in enumerate(selected)}
        def place_order(place):
            ids=[x[0] for x in con.execute('SELECT record_id FROM mentions WHERE place_id=?',(place['id'],))]
            return (not any(rid in primary for rid in ids),min((order.get(rid,len(order)) for rid in ids),default=len(order)),place['name_he'])
        places.sort(key=place_order)
        layers=[]
        if question:
            layers=[dict(x) for x in con.execute('SELECT l.*,q.reason_he,q.limit_he FROM question_layers q JOIN layers l ON l.id=q.layer_id WHERE q.question_id=?',(question['id'],))]
            for layer in layers:layer['aliases']=json.loads(layer.pop('aliases_json'))
        count=con.execute('SELECT count(*) FROM places WHERE municipality_id=?',(city,)).fetchone()[0]
        coverage=json.loads(con.execute("SELECT value_json FROM metadata WHERE key='coverage'").fetchone()[0])
    from .citizen_experience.content import decorate_context
    return decorate_context({'municipality_id':city,'record_ids':selected,'question':dict(question) if question else None,'places':places,'layers':layers,'indexed_place_count':count,'coverage':coverage,'section':section},params)

def presentation_corrections():
    with connect() as con:return [{'record_id':r['record_id'],'fields':json.loads(r['fields_json']),'source_ref':r['source_ref']} for r in con.execute('SELECT * FROM presentation_corrections')]

def archive_search(query,city='',limit=20,offset=0):
    # A native-text hit is explicitly unreviewed navigation. It cannot insert a
    # decision, geography label or timeline link into the reviewed catalog.
    terms=norm(query).split()[:12]
    if not terms:return {'results':[],'count':0,'retrieval_only':True}
    with connect() as con:
        row=con.execute('SELECT catalog_name FROM municipalities WHERE id=?',(city,)).fetchone()
        names={r['catalog_name']:r['name_he'] for r in con.execute('SELECT * FROM municipalities')}
    catalog_city=row[0] if row else None
    predicates=[];values=[]
    for term in terms:
        if len(term)>1:predicates.append('("'+term+'"* OR "'+term[::-1]+'"*)')
    if not predicates:return {'results':[],'count':0,'retrieval_only':True}
    expression=' AND '.join(predicates)
    where='page_search MATCH ?';values=[expression]
    if catalog_city:where+=' AND d.municipality=?';values.append(catalog_city)
    join='page_search s JOIN documents d ON d.id=s.document_id'
    with connect(ARCHIVE) as con:
        count=con.execute('SELECT count(*) FROM '+join+' WHERE '+where,values).fetchone()[0]
        partial=False
        if not count and len(predicates)>1:
            values[0]=' OR '.join(predicates);partial=True
            count=con.execute('SELECT count(*) FROM '+join+' WHERE '+where,values).fetchone()[0]
        rows=[dict(r) for r in con.execute('SELECT d.id,s.page,d.municipality,d.retrieval_status,d.semantic_status FROM '+join+' WHERE '+where+' ORDER BY rank,d.id,s.page LIMIT ? OFFSET ?',values+[max(1,min(limit,50)),max(0,offset)])]
    for r in rows:
        r['municipality_he']=names.get(r.pop('municipality'),'רשות מהארכיון המקומי')
        r['source_href']='/context-api/archive-source/'+r['id']+'#page='+str(r['page'])
    return {'results':rows,'count':count,'offset':offset,'partial_query_match':partial,'retrieval_only':True,'coverage':json.loads((ROOT/'validation/INVENTORY_SUMMARY.json').read_text())}

def archive_source(id):
    with connect(ARCHIVE) as con:r=con.execute('SELECT * FROM documents WHERE id=?',(id,)).fetchone()
    if not r or r['retrieval_status'] not in {'native_text_indexed','partial_native_text','image_only_needs_text'}:raise KeyError(id)
    path=Path(r['source_path'])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=r['sha256']:raise ValueError('Source file changed')
    return path
