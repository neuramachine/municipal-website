"""Local, read-only source explorer. No migrations, extraction, or live-site hooks."""
from __future__ import annotations
import argparse
import hashlib
import json
import mimetypes
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter
from contextlib import closing
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT.parent / 'development'))
from municipal_assets import RECORDED_PROJECT, registered_asset

DATABASE = ROOT / 'database/corpus.sqlite3'
SOURCES = ROOT / 'sources'
IN_SCOPE = {'catalog_date_in_range', 'catalog_year_in_range', 'observed_recent_relative_date'}
STATIC = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}
# Display the existing acquisition fields, not inferred document classifications.
GROUPS = {'protocols':'Protocol catalogs', 'protocol_archive_candidates':'Protocol archive',
    'budget_finance':'Budget & finance catalogs', 'secondary_budget':'Budget discovery',
    'budget_context_candidates':'Budget collection', 'tenders':'Tender catalogs',
    'planning_environment':'Planning & environment catalogs', 'audit_information':'Audit & information catalogs',
    'workplans_policy':'Work plans & policy catalogs', 'support_allocations':'Support & allocation catalogs',
    'notices_services':'Notices & services', 'homepage':'Municipal homepages', 'official_catalog':'Official catalogs',
    'official_web_notice':'Official web notices', 'facebook_public_update':'Public Facebook captions',
    'official_context_candidates':'Official context collection', 'expansion_2023':'Other expansion sources',
    'local_sources':'Local archive', 'official_link_retry':'Recovered official links',
    'local_catalog_context_candidates':'Local context catalogs', 'official_search_context_candidates':'Official search discoveries'}


def search_terms(query):
    return re.findall(r'\w+', fold(query))[:12]


def expression(query, match='all'):
    words = search_terms(query)
    if not words: return ''
    if match == 'phrase':
        phrase = ' '.join(words)
        return '("' + phrase + '" OR "' + phrase[::-1] + '")'
    return (' OR ' if match == 'any' else ' AND ').join('("'+w+'" OR "'+w[::-1]+'")' for w in words)


def excerpt(text, words):
    # Always quote original stored text; never show the reversed FTS alternatives.
    positions = [fold(text).find(w) for w in words]
    position = min((p for p in positions if p >= 0), default=0)
    start = max(0, position-90)
    return ('…' if start else '') + text[start:start+330].strip() + ('…' if len(text)>start+330 else '')


def connection(path=DATABASE):
    c = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA query_only=ON')
    limit_query(c)
    return c


def limit_query(c):
    deadline = time.monotonic() + 8
    c.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)


def fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


def format_name(media):
    if media == 'application/pdf': return 'PDF'
    if 'spreadsheet' in media or 'excel' in media: return 'Excel'
    if 'word' in media or media == 'application/rtf': return 'Word'
    return 'Web page' if media == 'text/html' else 'Text'


def text_state(row):
    if row['retrieval_status'] == 'index_failed': return 'Read error'
    if not row['text_pages']: return 'Needs text'
    if row['text_pages'] < row['pages'] or row['retrieval_status'] in ('partial_native_text', 'fallback_text_needs_review'): return 'Some text'
    return 'Text available'


def catalog_rows(c, sources, municipality):
    sql = '''SELECT d.*, f.media_type, e.catalog_years_json, e.scope_status
      FROM documents d JOIN document_formats f ON f.document_id=d.id
      LEFT JOIN expansion_scope e ON e.document_id=d.id
      WHERE (d.source_path LIKE ? OR d.source_path LIKE ?)'''
    original = RECORDED_PROJECT / 'municipal_data/sources'
    params = [str(sources) + '/%', str(original) + '/%']
    if municipality is not None:
        sql += ' AND d.municipality=?'
        params.append(municipality)
        yield from c.execute(sql, params)
        return
    # Bound each read independently of Python's title and path processing.
    # One read transaction keeps the catalogue on a consistent snapshot.
    c.execute('BEGIN')
    low,high=c.execute('SELECT min(rowid),max(rowid) FROM documents').fetchone()
    if low is None:
        return
    for start in range(low,high+1,1000):
        limit_query(c)
        rows=c.execute(sql+' AND d.rowid BETWEEN ? AND ?', (*params,start,start+999)).fetchall()
        yield from rows


def reviewed_years(database):
    # The collection ledger owns this optional index. Match the exact archive approval.
    ledger=database.parent.parent/'collection/state/collection.sqlite3'
    if database.resolve()!=DATABASE.resolve() or not ledger.is_file():
        return {}
    with closing(connection(ledger)) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='document_date_search'").fetchone():
            return {}
        return {(doc,sha,sig):json.loads(years) for doc,sha,sig,years in c.execute("""
            SELECT d.doc,d.sha,d.signature,d.years FROM document_date_search d JOIN items i ON i.id=d.item
            WHERE i.step='done' AND i.doc=d.doc AND i.sha=d.sha
            AND json_extract(i.receipt,'$.approval.signature')=d.signature""")}


class Catalog:
    def __init__(self, database=DATABASE, sources=SOURCES, *, municipality=None):
        self.database, self.sources = database, sources.resolve()
        self.rows = {}
        reviewed = reviewed_years(database) if municipality is None else {}
        with closing(connection(database)) as c:
            for row in catalog_rows(c,self.sources,municipality):
                d = dict(row); m = json.loads(d.pop('metadata_json'))
                # Excluded/sealed rows never enter this catalog or the source route.
                p = registered_asset(d['source_path'])
                if p.parent.name != 'originals' or not p.resolve().is_relative_to(self.sources): continue
                if (d['retrieval_status'] or '').startswith(('sealed', 'excluded')): continue
                d['municipality']=d['municipality'] or 'Shared archive'
                years = json.loads(d.pop('catalog_years_json') or 'null')
                if years is None:
                    years = m.get('catalog_year_strings') or ([str(m['catalog_date'])[:4]] if m.get('catalog_date') else [])
                key=d['id'],d['sha256'],(m.get('collection_approval') or {}).get('signature')
                years=reviewed.get(key,years)
                d.update(title=m.get('catalog_title') or m.get('publisher_title') or m.get('publisher_link_text') or p.name,
                    filename=p.name, years=sorted(set(str(y) for y in years if re.fullmatch(r'20\d{2}',str(y)))),
                    catalog_date=m.get('catalog_date'), format=format_name(d['media_type']), text_state=text_state(d),
                    added=d['scope_status'] is not None, recent=d['scope_status'] in IN_SCOPE,
                    route=m.get('discovery_category') or ('protocol_catalog' if m.get('catalog_date') else ''),
                    social=m.get('source_capture_type') == 'public_browser_visible_post_body')
                group = m.get('discovery_category') or m.get('acquisition_collection') or 'local_sources'
                if d['social']: group = 'facebook_public_update'
                d.update(group=group, group_label=GROUPS.get(group,group.replace('_',' ')),
                         publisher_page_title=m.get('publisher_page_title') or '',
                         description=m.get('publisher_context') or m.get('catalog_context') or '')
                d['_search'] = fold(' '.join(str(m.get(key) or '') for key in
                    ['catalog_title','publisher_title','publisher_link_text','publisher_context','catalog_context']) + ' ' + p.name)
                self.rows[d['id']] = d
        self.ordered = sorted(self.rows, key=lambda i: (self.rows[i]['municipality'], self.rows[i]['title'], i))

    def stats(self):
        rows = self.rows.values()
        with closing(connection(self.database)) as c:
            gaps = c.execute("SELECT count(*) FROM download_queue WHERE status IN ('download_failed','resolve_failed')").fetchone()[0]
        return {'service':'municipal-corpus-explorer','database':str(self.database),'read_only':True,
            'documents':len(self.rows),'authorities':len({d['municipality'] for d in rows} - {'National context','Shared archive'}),
            'pages':sum(d['pages'] for d in rows),'text_pages':sum(d['text_pages'] for d in rows),
            'municipalities':sorted(Counter(d['municipality'] for d in rows).items()),
            'groups':[{'key':k,'label':GROUPS.get(k,k.replace('_',' ')),'count':v} for k,v in Counter(d['group'] for d in rows).most_common()],
            'years':sorted({y for d in rows for y in d['years']}, reverse=True),
            'formats':sorted({d['format'] for d in rows}),'text_states':dict(Counter(d['text_state'] for d in rows)),
            'acquisition_gaps':gaps,'new_sources':sum(d['added'] for d in rows),
            'new_2023_sources':sum(d['recent'] for d in rows),'facebook_captions':sum(d['social'] for d in rows)}

    @lru_cache(maxsize=24)
    def text_matches(self, query, match):
        result = {}
        expr = expression(query,match)
        if expr:
            with closing(connection(self.database)) as c:
                for r in c.execute('SELECT document_id,min(CAST(page AS INTEGER)),count(*) FROM page_search WHERE page_search MATCH ? GROUP BY document_id',(expr,)):
                    if r[0] in self.rows: result[r[0]] = (r[1],r[2])
        return result

    def overview(self):
        places = {}
        for d in self.rows.values():
            p = places.setdefault(d['municipality'],{'municipality':d['municipality'],'documents':0,'pages':0,'text_pages':0,'without_text':0,'years':Counter(),'groups':Counter(),'formats':Counter()})
            for key in ('pages','text_pages'): p[key] += d[key]
            p['documents'] += 1; p['without_text'] += not bool(d['text_pages'])
            p['years'].update(d['years'] or ['Unknown']);p['groups'].update([d['group']]);p['formats'].update([d['format']])
        return {'municipalities':sorted(places.values(),key=lambda x:(-x['documents'],x['municipality']))}

    def search(self, params):
        query = params.get('q','').strip()[:240]
        words = search_terms(query)
        if query and not words: return {'total':0,'results':[],'page':1,'page_size':20,'pages':0}
        def allowed(d):
            return (not params.get('municipality') or d['municipality'] == params['municipality']) and \
                (not params.get('year') or params['year'] in d['years']) and \
                (not params.get('format') or d['format'] == params['format']) and \
                (not params.get('group') or d['group'] == params['group']) and \
                ('ids' not in params or d['id'] in params['ids'].split(',')) and \
                (not params.get('text_state') or d['text_state'] == params['text_state']) and \
                (params.get('scope') != 'recent' or d['recent']) and \
                (params.get('scope') != 'new' or d['added']) and \
                (params.get('scope') != 'facebook' or d['social'])
        candidates = {i for i,d in self.rows.items() if allowed(d)}
        matches = {}
        if words and candidates and params.get('mode') != 'titles':
            matches = self.text_matches(query,params.get('match','all'))
        def metadata_match(d):
            if params.get('match') == 'phrase': return ' '.join(words) in d['_search']
            return (any if params.get('match') == 'any' else all)(w in d['_search'] for w in words)
        ids = [i for i in self.ordered if i in candidates and (not words or i in matches or metadata_match(self.rows[i]))]
        sort=params.get('sort','best')
        if sort=='newest': ids.sort(key=lambda i:(max(self.rows[i]['years'],default='0000'),self.rows[i]['catalog_date'] or ''),reverse=True)
        elif sort=='pages': ids.sort(key=lambda i:self.rows[i]['pages'],reverse=True)
        elif sort=='title': ids.sort(key=lambda i:self.rows[i]['title'])
        elif words and sort=='best': ids.sort(key=lambda i:(sum(w in fold(self.rows[i]['title']) for w in words),matches.get(i,(0,0))[1]),reverse=True)
        page = max(1, min(int(params.get('page','1')), max(1, (len(ids)+19)//20)))
        result = []
        with closing(connection(self.database)) as c:
            for i in ids[(page-1)*20:page*20]:
                d = self.rows[i]; match_page,match_count=matches.get(i,(None,0))
                r=c.execute('SELECT raw_text FROM pages WHERE document_id=? AND page=?',(i,match_page or 1)).fetchone()
                snippet=excerpt(r[0],words) if r and r[0].strip() else excerpt(d['description'],words)
                result.append({**{k:d[k] for k in ['id','title','filename','municipality','years','format','pages','text_pages','text_state','added','social','group','group_label','publisher_page_title']},
                    'snippet':snippet, 'match_page':match_page,'match_count':match_count,
                    'match_kind':'Page text' if match_page else ('Title / publisher description' if words else None)})
        facets={key:dict(Counter(self.rows[i][key] for i in ids)) for key in ['municipality','group','format','text_state']}
        return {'total':len(ids),'results':result,'page':page,'page_size':20,'pages':(len(ids)+19)//20,'facets':facets}

    def matches(self, identifier, query, match, page):
        if identifier not in self.rows: raise KeyError('Source not found')
        expr=expression(query,match);page=max(1,int(page));words=search_terms(query)
        if not expr: return {'total':0,'results':[],'page':1,'pages':0}
        with closing(connection(self.database)) as c:
            found=[r[0] for r in c.execute('SELECT CAST(page AS INTEGER) FROM page_search WHERE page_search MATCH ? AND document_id=? ORDER BY CAST(page AS INTEGER)',(expr,identifier))]
            page=min(page,max(1,(len(found)+19)//20));items=[]
            for number in found[(page-1)*20:page*20]:
                raw=c.execute('SELECT raw_text FROM pages WHERE document_id=? AND page=?',(identifier,number)).fetchone()
                items.append({'page':number,'snippet':excerpt(raw[0],words) if raw else ''})
        return {'total':len(found),'results':items,'page':page,'pages':(len(found)+19)//20}

    def detail(self, identifier, page):
        if identifier not in self.rows: raise KeyError('Source not found')
        d = self.rows[identifier]
        page = max(1,min(int(page),max(1,d['pages'])))
        with closing(connection(self.database)) as c:
            r = c.execute('SELECT raw_text FROM pages WHERE document_id=? AND page=?',(identifier,page)).fetchone()
            m = json.loads(c.execute('SELECT metadata_json FROM documents WHERE id=?',(identifier,)).fetchone()[0])
            urls = [r[0] for r in c.execute('SELECT url FROM source_urls WHERE document_id=?',(identifier,)) if urlsplit(r[0]).scheme in ('https','http')]
        return {**{k:v for k,v in d.items() if k != '_search'},'page':page,'raw_text':r[0] if r else '',
                'source_urls':urls,'publisher_description':m.get('publisher_context') or m.get('catalog_context') or '',
                'observed_date_label':m.get('observed_date_label'), 'retrieved_at':m.get('retrieved_at') or m.get('captured_at'),
                'processing_reason':m.get('processing_reason') or '',
                'original_url':'/source/'+quote(identifier), 'locator':'Page' if d['format']=='PDF' else 'Section / sheet'}

    def source(self, identifier):
        if identifier not in self.rows: raise KeyError('Source not found')
        d = self.rows[identifier]; path = registered_asset(d['source_path']).resolve()
        if not path.is_relative_to(self.sources) or path.parent.name != 'originals': raise KeyError('Source not available')
        if not path.is_file(): raise KeyError('Saved file is missing')
        s = path.stat()
        if not verified_file(str(path),s.st_size,s.st_mtime_ns,d['sha256']): raise ValueError('The saved original has changed. Its fingerprint does not match the database.')
        return path,d['media_type'],d['sha256']


@lru_cache(maxsize=128)
def verified_file(path,size,mtime,expected):
    # Cache by file identity; a changed file must be rechecked before serving.
    h=hashlib.sha256()
    with open(path,'rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''): h.update(block)
    return h.hexdigest()==expected


def handler_for(catalog):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,format,*args):
            if args and str(args[1]) not in ('200','206','304'): super().log_message(format,*args)

        def send_bytes(self,body,media,status=200):
            self.send_response(status);self.send_header('Content-Type',media)
            self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers();self.wfile.write(body)

        def json(self,value,status=200): self.send_bytes(json.dumps(value,ensure_ascii=False).encode(),'application/json; charset=utf-8',status)

        def do_GET(self):
            port=self.server.server_address[1];hosts={f'127.0.0.1:{port}',f'localhost:{port}'}
            if self.headers.get('Host') not in hosts or (self.headers.get('Origin') and self.headers['Origin'] not in {'http://'+h for h in hosts}):
                return self.json({'error':'This client is available on this computer only.'},403)
            parsed=urlsplit(self.path);params={k:v[0] for k,v in parse_qs(parsed.query).items()}
            try:
                if parsed.path in STATIC:
                    p=HERE/STATIC[parsed.path]
                    return self.send_bytes(p.read_bytes(),(mimetypes.guess_type(p)[0] or 'text/plain')+'; charset=utf-8')
                if parsed.path=='/api/stats': return self.json(catalog.stats())
                if parsed.path=='/api/overview': return self.json(catalog.overview())
                if parsed.path=='/api/documents': return self.json(catalog.search(params))
                if parsed.path=='/api/document': return self.json(catalog.detail(params.get('id'),params.get('page','1')))
                if parsed.path=='/api/matches': return self.json(catalog.matches(params.get('id'),params.get('q',''),params.get('match','all'),params.get('page','1')))
                if parsed.path=='/favicon.ico': return self.send_bytes(b'','image/x-icon',204)
                if parsed.path.startswith('/source/'): return self.serve_source(parsed.path.split('/')[-1])
                return self.json({'error':'Not found'},404)
            except (KeyError,FileNotFoundError): return self.json({'error':'Source not found or not available.'},404)
            except ValueError as exc: return self.json({'error':str(exc)},400)
            except sqlite3.OperationalError as exc:
                message='Search took too long. Try a municipality or more specific words.' if 'interrupt' in str(exc) else 'The database is temporarily unavailable. Try again.'
                return self.json({'error':message},503)
            except (BrokenPipeError,ConnectionResetError): pass

        def serve_source(self,identifier):
            path,media,sha=catalog.source(identifier);size=path.stat().st_size;start,end=0,size-1;status=200
            if self.headers.get('Range'):
                match=re.fullmatch(r'bytes=(\d*)-(\d*)',self.headers['Range'])
                if not match or not any(match.groups()): return self.json({'error':'Invalid byte range'},416)
                if match[1]: start=int(match[1]);end=min(int(match[2]) if match[2] else end,end)
                else: start=max(0,size-int(match[2]))
                if start>=size or end<start: return self.json({'error':'Invalid byte range'},416)
                status=206
            self.send_response(status);self.send_header('Content-Type',media)
            self.send_header('Content-Length',str(end-start+1));self.send_header('Accept-Ranges','bytes')
            self.send_header('ETag','"'+sha+'"');self.send_header('X-Content-Type-Options','nosniff')
            disposition='inline' if media in ('application/pdf','text/plain') else 'attachment'
            self.send_header('Content-Disposition',disposition+"; filename*=UTF-8''"+quote(path.name))
            # Sandboxing PDF responses disables the browser's built-in viewer.
            # HTML/Office originals are downloads; PDFs stay in the isolated
            # browser PDF viewer and may only be framed by this local client.
            self.send_header('Content-Security-Policy',"frame-ancestors 'self'" if media=='application/pdf' else 'sandbox')
            if status==206:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.end_headers()
            with path.open('rb') as stream:
                stream.seek(start);left=end-start+1
                while left:
                    block=stream.read(min(left,1024*1024))
                    if not block:break
                    self.wfile.write(block);left-=len(block)
    return Handler


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8770);args=parser.parse_args()
    catalog=Catalog();server=ThreadingHTTPServer(('127.0.0.1',args.port),handler_for(catalog))
    print(f'Municipal source explorer: http://127.0.0.1:{args.port}/ ({len(catalog.rows):,} sources, read only)',flush=True)
    server.serve_forever()
