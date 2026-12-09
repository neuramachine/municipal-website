"""Loopback-only research website, separate from the unchanged /ask baseline."""
import argparse, mimetypes, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse
from research_store import *
from municipal_assets import registered_asset
import place_research
import reference_view

def payload():
    c=ro(DB)
    rows=[dict(r) for r in c.execute("SELECT id,source_key,municipality_id,date,title_he,body_he,status,origin FROM records WHERE origin!='legacy' ORDER BY rowid")]
    cases=[json.loads(r[0]) for r in c.execute('SELECT payload FROM cases ORDER BY rowid')]
    cities=[dict(r) for r in c.execute('SELECT m.*,count(r.id) records FROM municipalities m JOIN records r ON m.id=r.municipality_id GROUP BY m.id ORDER BY m.name_he')]
    topics=[dict(r) for r in c.execute('SELECT * FROM topics')]
    assignments=[dict(r) for r in c.execute("SELECT f.* FROM facets f JOIN records r ON r.id=f.record_id WHERE r.origin!='legacy'")]
    counts=dict(c.execute('SELECT origin,count(*) FROM records GROUP BY origin'))
    c.close()
    for case in cases:
        case['question_research']=place_research.case_research(case['id'])
    return dict(records=rows,cases=cases,municipalities=cities,topics=topics,facets=assignments,counts=counts,
                questions=place_research.list_questions(),places=place_research.list_places(),research_version=2,
                research_ready=bool(cases),baseline_url='http://127.0.0.1:8767/ask')

def baseline_passages(item_id,view_id=None):
    a=ro(ASK_DB);out=[]
    vid=view_id or 'record:'+item_id
    for r in a.execute('SELECT * FROM item_source_passages WHERE view_id=? ORDER BY position',(vid,)):
        r=dict(r);e=json.loads(a.execute('SELECT payload FROM evidence WHERE id=?',(r['evidence_id'],)).fetchone()[0])
        out.append(dict(source_id='base:'+r['evidence_id'],page=r['page'],regions=json.loads(r['regions_json']),
                        quote_he=r['quote_he'],source_url=(e.get('source_urls') or [None])[0],title_he='הפרוטוקול המקורי'))
    a.close();return out

def item_detail(id):
    c=ro(DB);r=c.execute('SELECT * FROM records WHERE id=?',(id,)).fetchone()
    if not r:raise KeyError(id)
    row=dict(r);p=json.loads(row.pop('payload'));row['passages']=[]
    if row['origin']=='baseline':row['passages']=baseline_passages(id)
    elif row['origin']=='baseline_prior':
        row['passages']=baseline_passages(p['item_id'],p['view_id'])
        row['limit_he']=p['limit_he']
        row['date_role']='reported_prior_date'
    elif row['origin']=='research':
        row.update({k:p.get(k) for k in ['reason_he','limit_he','action','date_role']})
        for ref in p['source_refs']:
            s=c.execute('SELECT payload FROM sources WHERE id=?',(ref['source_id'],)).fetchone()
            if s:
                s=json.loads(s[0]);row['passages'].append({**ref,'source_url':s['url'],'title_he':s['title_he']})
    elif row['origin']=='legacy':
        row['limit_he']='קטע ממאגר קודם שלא עבר בדיקת מקור במסגרת המחקר. הוא מוצג לאיתור מידע ואינו מצורף לציר הזמן.'
        row['legacy_pages']=[p.get('start_page'),p.get('end_page')]
    row['facets']=[dict(r) for r in c.execute('SELECT kind,value,label_he FROM facets WHERE record_id=?',(id,))]
    c.close();row['place_research']=place_research.item_places(id);return row

def source_file(id,page,raw=False):
    """Only allow registered, hash-matching evidence; never accept a user path."""
    if id.startswith('base:'):
        a=ro(ASK_DB);eid=id[5:]
        r=a.execute('SELECT payload FROM evidence WHERE id=?',(eid,)).fetchone()
        if not r:raise KeyError(id)
        e=json.loads(r[0]);original=registered_asset(e['original_path'])
        if digest(original)!=e['document_sha256']:raise ValueError('Source changed')
        if page:
            row=a.execute('SELECT image_path,sha256 FROM evidence_pages WHERE evidence_id=? AND page=?',(eid,page)).fetchone()
            if not row:raise KeyError(page)
            path=BASE/row['image_path'];expected=row['sha256']
        else:path=original;expected=e['document_sha256']
        a.close()
        if digest(path)!=expected:raise ValueError('Source image changed')
        return path
    c=ro(DB);r=c.execute('SELECT payload FROM sources WHERE id=?',(id,)).fetchone();c.close()
    if not r:raise KeyError(id)
    source=json.loads(r[0]);original=registered_asset(source['path'])
    if digest(original)!=source['sha256']:raise ValueError('Source changed')
    if page:
        if not 1<=page<=source.get('pages',0):raise KeyError(page)
        path=original.parent/f'page-{page}.png'
        if not path.exists():
            # Serving saved research must not mutate prior-version evidence.
            raise FileNotFoundError('Registered page image unavailable')
        with ro(DB) as c:
            media=json.loads(c.execute("SELECT value FROM metadata WHERE key='source_media'").fetchone()[0])
        expected=next((m['sha256'] for m in media['images'] if m['source_id']==id and m['page']==page),None)
        if not expected or digest(path)!=expected:raise ValueError('Source image changed or unregistered')
        return path
    if raw:return original
    # Never execute downloaded HTML. Return its separately extracted plain text.
    if original.suffix!='.html':return original
    text=registered_asset(source.get('text_path',original.parent/'source_text.txt'))
    with ro(DB) as c:media=json.loads(c.execute("SELECT value FROM metadata WHERE key='source_media'").fetchone()[0])
    expected=source.get('text_sha256') or next((m['sha256'] for m in media.get('texts',[]) if m['source_id']==id),None)
    if not expected or digest(text)!=expected:raise ValueError('Saved source text changed or unregistered')
    return text

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,value,status=200,kind='application/json; charset=utf-8'):
        body=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        # The canonical /ask renderer owns its inline script and styles. Saved
        # external HTML remains plain text and is never executed in this page.
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-src 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        if self.headers.get('Host') not in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}:
            return self.send({'error':'גישה מקומית בלבד'},403)
        parsed=urlparse(self.path);path=unquote(parsed.path);q={k:v[0] for k,v in parse_qs(parsed.query).items()}
        try:
            if path in ['/','/ask','/research']:
                redirect=reference_view.compatible_query(q)
                if redirect:
                    self.send_response(302);self.send_header('Location',redirect);self.send_header('Content-Length','0');self.end_headers();return
                return self.send(reference_view.page().encode(),kind='text/html; charset=utf-8')
            if path=='/api/health':return self.send(dict(app='municipal-context-research',version=2,port=self.server.server_port,language='he',baseline_port=8767,presentation='canonical-ask'))
            if path=='/api/presentation':return self.send(reference_view.collection())
            if path.startswith('/api/ui/rag-dashboard/narratives/source/'):
                eid=path.rsplit('/',1)[-1]
                sid=reference_view.collection()['context_research']['source_routes'].get(eid,'base:'+eid)
                p=source_file(sid,int(q['page']) if 'page' in q else None)
                return self.send(p.read_bytes(),kind=mimetypes.guess_type(str(p))[0] or 'application/octet-stream')
            if path=='/api/bootstrap':return self.send(payload())
            if path=='/api/places':return self.send(dict(places=place_research.list_places(q.get('city',''))))
            if path=='/api/place':return self.send(place_research.detail(q['id'],q.get('city','')))
            if path=='/api/questions':return self.send(dict(questions=place_research.list_questions()))
            if path=='/api/search':
                args={k:q[k] for k in ['query','city','kind','topic','date_from','date_to','limit'] if k in q}
                value=search(**args)
                if args.get('query') and args.get('kind','') in ('','place'):
                    geo=place_research.place_search(args['query'],**{k:args[k] for k in ['city','topic','date_from','date_to'] if k in args})
                    value['place_results']=geo['results'];value['place_count']=geo['count']
                    value['places']=geo['places']
                # Typed metadata is incomplete. A separate, visibly named text
                # fallback aids discovery without pretending to extract entities.
                if args.get('kind') and not value['count'] and args.get('query'):
                    fallback=search(**dict(args,kind=''));value['text_fallback']=fallback['results'];value['fallback_count']=fallback['count']
                return self.send(value)
            if path=='/api/item':return self.send(item_detail(q['id']))
            if path=='/api/source-info':
                with ro(DB) as c:r=c.execute('SELECT payload FROM sources WHERE id=?',(q['id'],)).fetchone()
                if not r:raise KeyError(q['id'])
                s=json.loads(r[0]);return self.send({k:s.get(k) for k in ['id','title_he','publisher_he','retrieved_at','publication_metadata_timestamp','modification_metadata_timestamp','date_limit_he']})
            if path=='/api/research':
                c=ro(DB);r=c.execute('SELECT payload FROM cases WHERE id=?',(q['case'],)).fetchone();c.close()
                if not r:raise KeyError(q['case'])
                return self.send(json.loads(r[0]))
            if path=='/api/source':
                p=source_file(q['id'],int(q['page']) if 'page' in q else None,raw=q.get('raw')=='1')
                kind='text/plain; charset=utf-8' if p.suffix=='.html' else mimetypes.guess_type(str(p))[0] or 'application/octet-stream'
                return self.send(p.read_bytes(),kind=kind)
            return self.send({'error':'העמוד לא נמצא'},404)
        except (ValueError,KeyError,FileNotFoundError) as exc:
            print(f'Unavailable request: {path}: {type(exc).__name__}',flush=True)
            return self.send({'error':'המקור או הפריט אינם זמינים כעת. אפשר לחזור לחיפוש.'},404)
        except Exception as exc:
            print(f'Request failed: {path}: {type(exc).__name__}: {exc}',file=sys.stderr,flush=True)
            return self.send({'error':'הבקשה לא הושלמה. אפשר לנסות שוב.'},500)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8768);args=p.parse_args()
    # Refuse a changed baseline instead of silently mixing editions.
    try:
        verify_inputs()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    print(f'Research page: http://127.0.0.1:{args.port}/ask',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
