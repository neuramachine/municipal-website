"""Local read-only client for the existing municipal SQLite entity graph."""
import argparse,hashlib,json,mimetypes,pathlib,sqlite3,sys,urllib.parse
from urllib.request import urlopen
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from explanations import explain,label as relation_label
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

ROOT=pathlib.Path(__file__).resolve().parents[1]
GRAPH=ROOT.parent/'municipal_corpus_research/data/research.sqlite3'
sys.path.insert(0,str(ROOT.parent))
from municipal_assets import registered_asset
from municipal_intelligence_refresh import corpus_api
from municipal_intelligence_refresh.resident_overview.website import read_release as read_question_release

def connection():
    c=sqlite3.connect(f'file:{GRAPH}?mode=ro',uri=True,timeout=10);c.row_factory=sqlite3.Row
    c.execute('PRAGMA query_only=ON');return c

def parsed(value):
    try:return json.loads(value) if isinstance(value,str) else value
    except (ValueError,TypeError):return value

def edges(c,candidates=False):
    out=[]
    # All relations are small; do not scan the millions of raw source rows.
    table='edges' if candidates else 'accepted_edges'
    query='SELECT * FROM '+table
    if c.execute("SELECT 1 FROM sqlite_schema WHERE name='superseded_question_edges'").fetchone():
        query+=' WHERE id NOT IN (SELECT edge_id FROM superseded_question_edges)'
    for r in c.execute(query):
        d=dict(r);out.append({'id':d['id'],'source':d['subject_id'],'target':d['object_id'],'relation':d['predicate'],
            'reviewed':d['final_label']=='source_supported','status':d['final_label'] or 'unreviewed','family':'legacy',
            'valid_from':d['valid_from'],'valid_to':d['valid_to'],'evidence_id':d['evidence_id'],
            'relation_label':(parsed(d.get('properties_json')) or {}).get('label_he')})
    for r in c.execute('SELECT * FROM '+('integration_links' if candidates else 'accepted_integration_links')):
        d=dict(r);out.append({'id':d['id'],'source':d['subject_id'],'target':d['object_id'],'relation':d['predicate'],
            'reviewed':d['status']=='confirmed' and d['final_json'] is not None and d['independent_json'] is not None,
            'status':d['status'],'family':'integration','source_id':d['source_id'],'locator':d['locator']})
    for edge in out:edge['relation_label']=edge.get('relation_label') or relation_label(edge['relation'])
    return out

def node(c,ident):
    row=c.execute('SELECT * FROM '+corpus_api.GRAPH_ENTITIES+' WHERE id=?',(ident,)).fetchone()
    return dict(row) if row else {'id':ident,'label':ident,'kind':'reference','municipality':None,'identity_status':'missing_entity_record'}

def metadata(c):
    reviewed=edges(c);ids={v for e in reviewed for v in [e['source'],e['target']]}
    return {'database':str(GRAPH),'mode':'read_only','entities':c.execute('SELECT count(*) FROM entities').fetchone()[0],
        'documents':c.execute('SELECT count(*) FROM documents').fetchone()[0],
        'source_corpus':corpus_api.stats(),
        'candidate_mentions':c.execute('SELECT count(*) FROM mentions').fetchone()[0],
        'reviewed_connections':len(reviewed),'reviewed_entities':len(ids),'candidate_connections':len(edges(c,True))-len(reviewed),
        'kinds':[dict(r) for r in c.execute('SELECT kind,count(*) AS count FROM entities GROUP BY kind ORDER BY kind')],
        'municipalities':[r[0] for r in c.execute('SELECT DISTINCT municipality FROM '+corpus_api.GRAPH_ENTITIES+" WHERE municipality IS NOT NULL AND municipality<>'' ORDER BY municipality")],
        'raw_records':c.execute('SELECT count(*) FROM integration_records').fetchone()[0],
        'limits':'Reviewed means independent Codex source review, not human ground truth. Raw records and candidates are not accepted findings.'}

def search(c,q,city,kind,candidates=False):
    clauses=[];args=[]
    if q:clauses.append('(instr(label,?)>0 OR instr(id,?)>0)');args.extend([q,q])
    if city:
        alias=c.execute('SELECT catalog_name FROM municipal_identity_aliases WHERE alias=?',(city,)).fetchone()
        clauses.append('municipality=?');args.append(alias[0] if alias else city)
    if kind:clauses.append('kind=?');args.append(kind)
    if not candidates:
        ids=sorted({v for e in edges(c) for v in [e['source'],e['target']]})
        clauses.append('id IN ('+','.join('?' for _ in ids)+')');args.extend(ids)
    sql='SELECT * FROM '+corpus_api.GRAPH_ENTITIES+(' WHERE '+' AND '.join(clauses) if clauses else '')+' ORDER BY label,id LIMIT 101'
    rows=[dict(r) for r in c.execute(sql,args)]
    return {'items':rows[:100],'truncated':len(rows)>100,'limit':100}

def current_decisions(c, query, city):
    """List the website's admitted decisions independently of graph links."""
    cities = dict(c.execute('SELECT alias,catalog_name FROM municipal_identity_aliases'))
    city = cities.get(city, city)
    base = 'http://127.0.0.1:8769/municipalities/'
    with urlopen(base + 'api/presentation?research=1', timeout=30) as response:
        data = json.load(response)
    names = {m['id']: m.get('corpus_municipality', m['name']) for m in data['municipalities']}
    city = names.get(city, city)
    items_by_id = {r['id']:r for r in data['episodes'] if not city or names[r['municipality_id']] == city}
    # The main dashboard and research preview have different admission lists.
    # Only include live decision records for authorities in the published release.
    pilot = ROOT.parent/'municipal_intelligence_refresh/progress_pilot/pilot.sqlite3'
    preview_ids = set()
    if pilot.is_file():
        with sqlite3.connect(pilot.as_uri()+'?mode=ro',uri=True) as progress:
            published = set()
            if progress.execute("SELECT 1 FROM sqlite_master WHERE name='tel_aviv_reviewed_decisions'").fetchone():
                published.update(r[0] for r in progress.execute(
                    "SELECT DISTINCT json_extract(card_json,'$.municipality_id') FROM tel_aviv_reviewed_decisions"))
            if progress.execute("SELECT 1 FROM sqlite_master WHERE name='published_preview_cities'").fetchone():
                published.update(r[0] for r in progress.execute('SELECT city FROM published_preview_cities'))
            if published:
                rows = progress.execute("""SELECT r.id,i.city,m.heading,m.observed FROM records r
                    JOIN issues i ON i.id=r.issue JOIN milestones m ON m.id=r.milestone
                    WHERE r.is_decision=1 AND r.original_live=1 AND i.city IN ("""
                    +','.join('?' for _ in published)+')',sorted(published))
                for rid, city_id, title, date in rows:
                    if not city or names.get(city_id)==city:
                        preview_ids.add(rid)
                        items_by_id.setdefault(rid,dict(id=rid,municipality_id=city_id,subject=title,date=date))
    items = list(items_by_id.values())
    words = query.casefold().split()
    matches = [r for r in items if all(word in (r['subject'] + ' ' + r['id']).casefold() for word in words)]
    matches.sort(key=lambda r: (r.get('date') or '', r['id']), reverse=True)
    linked = {identifier for edge in edges(c) for identifier in (edge['source'], edge['target'])}
    start = base + 'ask?'
    result = []
    for record in matches[:100]:
        city_id = record['municipality_id']
        identifier = 'record:' + record['id']
        entity = node(c, identifier)
        # Use an exact existing record ID and municipality. A site-only
        # decision can still be opened without creating a graph node.
        matched = entity['municipality'] == names[city_id]
        params = {'municipality':city_id,'record':record['id'],'view':'records','research':'1'}
        if record['id'] in preview_ids:
            params.update(scope='record:'+record['id'],event='record-'+record['id'])
            href='http://127.0.0.1:8769/progress-timeline/?'
        else:
            href=start
        result.append({'id': record['id'], 'label': record['subject'], 'municipality': names[city_id],
                       'date': record.get('date'), 'graph_id': identifier if matched else None,
                       'reviewed_connections': matched and identifier in linked,
                       'decision_href': href + urllib.parse.urlencode(params)})
    return {'items': result, 'total': len(matches), 'municipality_decisions': len(items)}

def neighborhood(c,ident,depth,candidates=False):
    if not 1<=depth<=3:raise ValueError('Depth must be1 to3')
    all_edges=edges(c,candidates);seen={ident};front={ident};selected={};truncated=False
    for _ in range(depth):
        nxt=set()
        local=list(all_edges)
        if candidates:
            # Mentions are queried only around visible nodes; never load the
            # million-row discovery layer into browser memory or accept it.
            for fid in sorted(front):
                for row in c.execute('SELECT * FROM mentions WHERE entity_id=? OR document_id=? ORDER BY id LIMIT 181',(fid,fid)):
                    r=dict(row);local.append({'id':r['id'],'source':r['document_id'],'target':r['entity_id'],
                        'relation':'unreviewed_text_mention','reviewed':False,'status':'unreviewed_search_lead','family':'mention','page':r['page']})
        for e in local:
            if e['source'] in front or e['target'] in front:
                if e['id'] not in selected and len(selected)>=180:truncated=True;continue
                selected[e['id']]=e;nxt.update([e['source'],e['target']])
        front=nxt-seen;seen.update(nxt)
    return {'focus':ident,'nodes':[node(c,x) for x in sorted(seen)],'edges':list(selected.values()),'truncated':truncated,
        'limits':'A path only connects the stated source-backed relationships. It does not establish causation, ownership, payment or wrongdoing.'}

def evidence(c,ident):
    mention=c.execute('SELECT * FROM mentions WHERE id=?',(ident,)).fetchone()
    if mention:
        item=dict(mention);doc=corpus_api.detail(item['document_id'],item['page'])
        return {'id':ident,'locator':f"Stored source page{item['page']}, offsets{item['start_offset']}–{item['end_offset']}",
            'initial_label':item,'validation_label':None,
            'properties_json':{'limits':'Text match only. No accepted entity identity or decision connection.'},
            'source':{'id':item['document_id'],'publisher':doc['municipality'],
                'source_url':next(iter(doc['source_urls']),''),'discovery_provider':'consolidated_source_corpus',
                'retrieved_at':doc.get('retrieved_at'),'source_date':None,'details_json':{'semantic_status':doc['semantic_status'],'catalog_date':doc.get('catalog_date')}}}
    row=c.execute('SELECT * FROM integration_links WHERE id=?',(ident,)).fetchone()
    if row:
        item=dict(row);source=c.execute('SELECT * FROM integration_sources WHERE id=?',(item['source_id'],)).fetchone()
        item['source']=dict(source) if source else None
        for key in ['initial_json','independent_json','final_json']:item[key]=parsed(item[key])
        if item['source']:item['source']['details_json']=parsed(item['source']['details_json'])
        item['explanation']=explain(c,item,'integration')
        return item
    row=c.execute('SELECT * FROM edges WHERE id=?',(ident,)).fetchone()
    if not row:raise KeyError('Unknown relationship')
    item=dict(row);ev=c.execute('SELECT * FROM evidence WHERE id=?',(item['evidence_id'],)).fetchone()
    item['evidence']=dict(ev) if ev else None
    if item['evidence']:item['evidence']['payload_json']=parsed(item['evidence']['payload_json'])
    for k in ['initial_label','validation_label','properties_json']:item[k]=parsed(item[k])
    item['explanation']=explain(c,item,'legacy')
    return item

def source_path(c,ident):
    # Only DB-registered source IDs can expose local files; no caller paths or SQL.
    row=c.execute('SELECT path,sha256 FROM integration_sources WHERE id=?',(ident,)).fetchone()
    if not row:
        rows=c.execute('SELECT DISTINCT source_path,sha256 FROM reviewed_answer_sources WHERE source_id=?',(ident,)).fetchall()
        if len(rows)>1:raise ValueError('Conflicting reviewed source identity')
        row=rows[0] if rows else None
    if not row:
        # Consolidated originals must pass the owner's protection and SHA gate.
        if not c.execute('SELECT 1 FROM documents WHERE id=?',(ident,)).fetchone():
            raise KeyError('No registered original')
        return corpus_api.source(ident)[0]
    if not row or not row[0]:raise KeyError('No registered original')
    path = registered_asset(row[0]).resolve()
    project = ROOT.parents[1]
    # A clean checkout may use the configured source archive from its original location.
    archive = corpus_api.library.SOURCES.resolve().parents[1]
    if not path.is_file() or not any(root in path.parents for root in (project, archive)):
        raise ValueError('Source outside the project and its source archive')
    if path.suffix.lower() not in ['.pdf','.json','.raw','.csv','.xlsx','.txt','.zip','.html']:raise ValueError('Unsupported source type')
    if row[1]:
        state=path.stat()
        if not corpus_api.library.verified_file(str(path),state.st_size,state.st_mtime_ns,row[1]):
            raise ValueError('Reviewed original fingerprint changed')
    return path

def resident_answers(c,ident):
    """Reuse admitted answer rows; no model or new inference in the viewer."""
    if ident.startswith('resident-geo:') and ':question:' in ident:
        item=node(c,ident)
        props=parsed(item.get('properties_json')) or {}
        if not props.get('preview_url'):return []
        return [dict(question=item['label'],answer=props['answer'],answerability=props.get('answerability') or 'source_reviewed',
                     sources=props['sources'],research_url=props['preview_url'],missing=props.get('limit'))]
    if ident.startswith(('ta-research:question:','kz-research:question:')):
        item=node(c,ident)
        props=parsed(item.get('properties_json')) or {}
        if not props.get('answer') or not props.get('preview_record'):
            return []
        sources={}
        update=None
        if c.execute("SELECT 1 FROM sqlite_schema WHERE name='reviewed_question_updates'").fetchone():
            update=c.execute('SELECT * FROM reviewed_question_updates WHERE question_id=?',(ident,)).fetchone()
        if update:
            proof=json.loads(update['sources_json'])
        else:
            rows=c.execute('SELECT ev.payload_json FROM accepted_edges e JOIN evidence ev ON ev.id=e.evidence_id WHERE e.subject_id=? ORDER BY e.id',(ident,))
            proof=[s for row in rows for s in json.loads(row[0]).get('sources',[])]
        for source in proof:
            sid=source['source_id']
            entry=sources.setdefault(sid,{'title':source.get('title') or node(c,sid)['label'],'pages':[],
                'url':'/api/source?'+urllib.parse.urlencode({'id':sid})})
            entry['pages']=list(dict.fromkeys(entry['pages']+source.get('pages',[])))
        for entry in sources.values():
            if entry['pages']:entry['url']+='#page='+str(entry['pages'][0])
        rid=update['preview_record'] if update else props['preview_record']
        href='http://127.0.0.1:8769/progress-timeline/?'+urllib.parse.urlencode(
            {'research':1,'municipality':props.get('municipality_id','municipality-tel-aviv'),'view':'records','scope':'record:'+rid,'record':rid,'event':'record-'+rid})
        source_links=list(sources.values())
        if update:
            source_links.extend({'title':'לבירור · '+s['title'],'url':s['url'],'pages':[]} for s in json.loads(update['leads_json']))
        return [{'question':item['label'],'answerability':'Answer from the reviewed sources',
                 'answer':update['answer'] if update else props['answer'],'sources':source_links,'decision_url':href}]
    if ident.startswith('city-question:'):
        if not c.execute("SELECT 1 FROM sqlite_schema WHERE name='city_question_release'").fetchone():
            return []
        active=c.execute('SELECT revision FROM city_question_release WHERE id=1').fetchone()
        if not active:
            return []
        release=read_question_release(active[0],'city_questions')
        item=next((item for item in release['questions'] if item['id']==ident),None)
        if not item:
            return []
        answer=item['answer']
        sources=[]
        for ref in answer['sources']:
            src=release['sources'][ref['source_id']]
            pages=ref['pages']
            address='/api/source?'+urllib.parse.urlencode({'id':'doc-'+src['sha256'][:20]})
            sources.append({'title':src['title_he'],'pages':pages,'url':address+('#page='+str(pages[0]) if pages else '')})
        return [{'question':item['question_he'],'answerability':answer['answerability'],
                 'answer':answer['answer_he'],'missing':answer['missing_he'],'sources':sources,
                 'hypothesis':answer.get('hypothesis_he'),'hypothesis_test':answer.get('hypothesis_test_he'),
                 'review':'Independent Codex source review; human review not performed'}]
    out=[]
    for row in c.execute("SELECT * FROM resident_answer_updates WHERE review_status='independently_reviewed_codex' ORDER BY stored_at,question_id"):
        review=parsed(row['review_json'])
        if not isinstance(review,dict):continue
        story=review.get('story_id','').removeprefix('research:citizen:ARCHIVE-')
        records=review.get('record_ids',[])
        if not ((ident.startswith('record:') and ident[7:] in records) or (ident.startswith('finding:') and ident[8:]==story)):continue
        answer=parsed(row['answer_json']);sources=[]
        for ref in answer.get('sources',[]):
            source=c.execute('SELECT source_json FROM reviewed_answer_sources WHERE run_id=? AND source_id=?',(row['run_id'],ref['source_id'])).fetchone()
            if not source:continue
            src=parsed(source[0]);pages=ref.get('pages',[])
            sources.append({'title':src.get('title_he',src['id']),'pages':pages,
                'url':'/api/source?'+urllib.parse.urlencode({'id':src['id']})+('#page='+str(pages[0]) if pages else '')})
        # Match the existing reader's wording for the saved unresolved state.
        out.append({'question':row['question_he'],'answerability':'unknown' if row['answerability']=='open' else row['answerability'],'answer':answer['answer_he'],
            'missing':answer.get('missing_he',''),'sources':sources,'review':'Independent Codex source review; human review not performed'})
    return out

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,body,content_type='application/json',status=200):
        if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'")
        self.end_headers();self.wfile.write(body)
    def do_GET(self):
        u=urllib.parse.urlsplit(self.path);q={k:v[-1] for k,v in urllib.parse.parse_qs(u.query).items()}
        if self.headers.get('Host','').split(':')[0] not in ['127.0.0.1','localhost']:
            return self.send({'error':'Local host only'},status=403)
        try:
            if u.path in ['/','/app.js','/style.css']:
                f=ROOT/'client'/({'/':'index.html'}.get(u.path,u.path[1:]));return self.send(f.read_bytes(),mimetypes.guess_type(f)[0] or 'text/plain')
            with connection() as c:
                if u.path=='/api/meta':result=metadata(c)
                elif u.path=='/api/corpus/search':result=corpus_api.search(q)
                elif u.path=='/api/corpus/document':result=corpus_api.detail(q['id'],q.get('page',1))
                elif u.path=='/api/intelligence':result={'cards':corpus_api.cards(),'connections':corpus_api.accepted_connections()}
                elif u.path=='/api/search':result=search(c,q.get('q','')[:200],q.get('city',''),q.get('kind',''),q.get('candidates')=='1')
                elif u.path=='/api/decisions':result=current_decisions(c,q.get('q','')[:200],q.get('city',''))
                elif u.path=='/api/graph':result=neighborhood(c,q.get('id','plan:304-0540534'),int(q.get('depth','2')),q.get('candidates')=='1')
                elif u.path=='/api/entity':
                    ident=q['id'];result=node(c,ident);result['properties_json']=parsed(result.get('properties_json'))
                    result['mentions']=[dict(r) for r in c.execute('SELECT document_id,page,raw_text,context,extraction_status FROM mentions WHERE entity_id=? LIMIT 12',(ident,))]
                    result['research_cards']=[card for card in corpus_api.cards() if card['entity_id']==ident]
                    result['resident_answers']=resident_answers(c,ident)
                elif u.path=='/api/evidence':result=evidence(c,q['id'])
                elif u.path=='/api/source':
                    path=source_path(c,q['id'])
                    kind=mimetypes.guess_type(path)[0] or 'text/plain; charset=utf-8'
                    if kind=='text/html':kind='text/plain; charset=utf-8'
                    self.send_response(200);self.send_header('Content-Type',kind)
                    self.send_header('Content-Length',str(path.stat().st_size));self.send_header('X-Content-Type-Options','nosniff')
                    self.send_header('Cache-Control','no-store');self.end_headers()
                    with path.open('rb') as f:
                        for chunk in iter(lambda:f.read(1024*1024),b''):self.wfile.write(chunk)
                    return
                elif u.path=='/api/gaps':
                    path=ROOT/'data/gaps-final.json';result=json.loads(path.read_text()) if path.exists() else {'status':'investigation_in_progress','connections':[]}
                else:return self.send({'error':'Not found'},status=404)
                return self.send(result)
        except (ValueError,KeyError) as e:return self.send({'error':str(e)},status=400)
        except (OSError,sqlite3.Error):return self.send({'error':'Source unavailable; database remains read only'},status=503)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8785);args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    print(f'Read-only municipal graph: http://127.0.0.1:{args.port}',flush=True)
    server.serve_forever()
