"""Loopback preview for the isolated, read-only municipal progress pilot."""
import argparse
import hashlib
import json
import mimetypes
import os
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sqlite3
import sys
from urllib.parse import parse_qs, quote, urlsplit
from build import HERE, ROLES, RELATIONS, published_decision_types, published_decision_subjects
sys.path.insert(0, str(HERE.parents[1]))
from municipal_assets import registered_asset

DB=HERE/'pilot.sqlite3'
ASSETS={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),
        '/style.css':('style.css','text/css; charset=utf-8')}

def connect():
    db=sqlite3.connect(DB.as_uri()+'?mode=ro&immutable=1',uri=True)
    db.row_factory=sqlite3.Row
    return db

def snapshot(db):
    def all_rows(table):
        return [dict(r) for r in db.execute('SELECT * FROM '+table)]
    sources={row['sha']:row for row in (dict(r) for r in db.execute('SELECT sha,format,original_url,viewer_url FROM sources'))}
    events={}
    for e in all_rows('milestones'):
        e['pages']=json.loads(e['pages'])
        e['source']=sources[e.pop('sha')]
        e['role']=ROLES[e['kind']]
        events[e['id']]=e
    questions=all_rows('questions')
    for q in questions:
        for k in ('records','citations','parts'):q[k]=json.loads(q[k])
    links=all_rows('links')
    for link in links:link['label']=RELATIONS[link['relation']]
    receipt=db.execute("SELECT payload_json FROM research_results WHERE name='public-search.json'").fetchone()
    search={k:{field:v[field] for field in ('checked_utc','provider','status')} for k,v in json.loads(receipt[0]).items()}
    refreshed=db.execute("SELECT payload_json FROM research_results WHERE name='expansion/web-search.json'").fetchone()
    if refreshed:
        search.update({k:{field:v[field] for field in ('checked_utc','provider','status')} for k,v in json.loads(refreshed[0]).items()})
    previous=db.execute("SELECT payload_json FROM research_results WHERE name='evaluation.json'").fetchone()
    evaluation=json.loads(previous[0])['per_city'] if previous else {}
    issues=all_rows('issues')
    records=all_rows('records')
    types = published_decision_types(db)
    subjects = published_decision_subjects(db)
    for record in records:
        if record['id'] in types:
            record['decision_type'] = types[record['id']]
        if record['id'] in subjects:
            record['decision_subject'] = subjects[record['id']]
    council=db.execute("SELECT payload_json FROM research_results WHERE name='council-questions.json'").fetchone()
    if council:
        by_issue={issue['id']:issue for issue in issues}
        published={r['id']:r['issue'] for r in records if r['is_decision'] and r['original_live']}
        for key,question in json.loads(council[0]).items():
            issue=by_issue.get(question['issue'])
            if issue and question['records'] and all(published.get(record)==issue['id'] for record in question['records']):
                issue.setdefault('council_questions',[]).append(dict(question,id=key))
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='published_preview_histories'").fetchone():
        histories={row[0]:json.loads(row[1]) for row in db.execute('SELECT issue,stages_json FROM published_preview_histories')}
        for issue in issues:
            if issue['id'] in histories:
                issue['history_stages']=histories[issue['id']]
    menu = []
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='menu_questions'").fetchone():
        years = {}
        edition = db.execute("SELECT payload_json FROM research_results WHERE name='question-menu/priority/reading-order.json'").fetchone()
        impact_menus = {(city, audience) for city, menus in json.loads(edition[0])['cities'].items()
                        for audience in menus} if edition else set()
        decision_edition = db.execute("SELECT payload_json FROM research_results WHERE name='question-menu/priority/decision-balance/edition.json'").fetchone()
        if decision_edition:
            impact_menus.update((city, 'decision') for city in json.loads(decision_edition[0])['cities'])
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='menu_question_years'").fetchone():
            years = {(city,kind,key):(year,json.loads(basis) if basis else None)
                     for city,kind,key,year,basis in db.execute('SELECT * FROM menu_question_years')}
        menu = [dict(row) for row in db.execute('SELECT * FROM menu_questions ORDER BY city,audience,rank,id')]
        for row in menu:
            if (row['city'], row['audience']) in impact_menus:
                row['priority_order'] = 'impact'
            if row['audience'] == 'decision':
                row['relevance_year'], row['year_basis'] = years.get((row['city'],row['kind'],row['id']), (None,None))
            row['records'] = json.loads(row['records'])
            row['detail'] = json.loads(row['detail'])
        menu.sort(key=lambda q:(q['city'], q['audience'],
                                0 if q.get('priority_order') else -(q.get('relevance_year') or 0),
                                q['rank'], q['id']))
    return dict(menu_questions=menu,search=search,evaluation=evaluation,cities=all_rows('cities'),issues=issues,events=events,records=records,sources=sources,
                web=[json.loads(r[0]) for r in db.execute('SELECT body_json FROM web_checks')],questions=questions,links=links,nodes=all_rows('nodes'),edges=all_rows('edges'))

class Handler(BaseHTTPRequestHandler):
    def send_content(self,body,content_type='application/json; charset=utf-8',code=200,policy=None,filename=None):
        self.send_response(code)
        self.send_header('Content-Type',content_type)
        if filename:
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(filename, safe=''))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Content-Security-Policy',policy or "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'")
        self.end_headers()
        if self.command!='HEAD':
            try:self.wfile.write(body)
            except (ConnectionResetError,BrokenPipeError):pass

    def do_HEAD(self):self.do_GET()

    def do_GET(self):
        parsed=urlsplit(self.path)
        if parsed.path in ASSETS:
            name,mime=ASSETS[parsed.path]
            return self.send_content((HERE/name).read_bytes(),mime)
        if parsed.path=='/api/pilot':
            with connect() as db:data=snapshot(db)
            return self.send_content(json.dumps(data,ensure_ascii=False).encode())
        if parsed.path=='/api/health':
            with connect() as db:
                counts={t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ('cities','issues','milestones','records','questions','nodes','edges')}
            return self.send_content(json.dumps(counts).encode())
        if parsed.path=='/source':
            sha=parse_qs(parsed.query).get('id',[''])[0]
            with connect() as db:
                r=db.execute('SELECT path,format FROM sources WHERE sha=?',(sha,)).fetchone()
                if not r and db.execute("SELECT 1 FROM sqlite_master WHERE name='menu_source_files'").fetchone():
                    r=db.execute('SELECT path,format FROM menu_source_files WHERE sha=?',(sha,)).fetchone()
            if r:
                path=registered_asset(r['path'])
                try:raw=path.read_bytes()
                except OSError:return self.send_content('המקור חסר'.encode(),'text/plain; charset=utf-8',404)
                if hashlib.sha256(raw).hexdigest()!=sha:
                    return self.send_content('עותק המקור השתנה'.encode(),'text/plain; charset=utf-8',409)
                if r['format']=='pdf':
                    return self.send_content(raw,'application/pdf',policy="default-src 'none'; frame-ancestors 'self'")
                if r['format']=='xlsx':
                    return self.send_content(raw,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',filename=path.name)
                if r['format']=='json':
                    return self.send_content(raw,'application/json; charset=utf-8')
                # Vendor HTML is source evidence, never an executable page on the preview origin.
                return self.send_content(raw,'text/plain; charset=utf-8')
        return self.send_content(b'Not found','text/plain; charset=utf-8',404)

if __name__=='__main__':
    opts=argparse.ArgumentParser(description=__doc__)
    opts.add_argument('--port',type=int,default=8794);port=opts.parse_args().port
    if not DB.exists():raise SystemExit('Run build.py after source review.')
    with ThreadingHTTPServer(('127.0.0.1',port),Handler) as server:
        print(f'Research preview at http://127.0.0.1:{port}',flush=True)
        server.serve_forever()
