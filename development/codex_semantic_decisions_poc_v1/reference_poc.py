"""Run the actual Municipality /ask UI without database startup or models.

The original API runs database migrations on startup. This small adapter calls
the UI renderer and read-only decision collection. The resident workspace is
Hebrew and uses an intentionally empty central map without external services.
"""
import argparse
import errno
import json
import sys
import threading
import webbrowser
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

DASHBOARD = Path(__file__).resolve().parents[1] / 'municipal_dashboard'
sys.dont_write_bytecode = True
sys.path.insert(0, str(DASHBOARD / 'src'))
from municipality.rag_dashboard_ui import render_rag_dashboard_page
from municipality.rag_dashboard_narratives import load_decision_collection, source_file
from municipality.rag_dashboard_mock import (get_mock_rag_dashboard_payload,
    get_mock_rag_dashboard_evidence, apply_mock_rag_dashboard_interaction,
    build_mock_rag_dashboard_payload)
from matter_context.projection import project, bind_automatic_context
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from municipal_context_map.semantic_projection import extend, source_file as context_source_file


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, value, status=200, html=False, media_type=None):
        body=value if isinstance(value,bytes) else (value if html else json.dumps(value, ensure_ascii=False)).encode()
        self.send_response(status)
        self.send_header('Content-Type', media_type or ('text/html; charset=utf-8' if html else 'application/json; charset=utf-8'))
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        # No external maps, inference, or publication occurs in this preview.
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'none'; connect-src 'self'")
        self.end_headers(); self.wfile.write(body)

    def local(self):
        return self.headers.get('Host') in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}

    def do_GET(self):
        if not self.local():return self.send({'error':'Local preview only'},403)
        parsed=urlparse(self.path);path=unquote(parsed.path);query=parse_qs(parsed.query)
        if path=='/api/local-preview/health':
            return self.send({'app':'municipal-decisions-preview','version':2,'language':'he'})
        if path in ['/','/ask','/ui/ask']:
            collection=None
            try:collection=extend(project(load_decision_collection()))
            except (OSError,ValueError,KeyError) as exc:
                print(f'Reviewed Hebrew collection unavailable: {exc}',file=sys.stderr,flush=True)
            # Older ?view=map bookmarks also open the resident workspace. The
            # requested central map is intentionally empty and never loads GIS.
            html=render_rag_dashboard_page(narrative_mode=True,decision_collection=collection)
            html=bind_automatic_context(html)
            return self.send(html,html=True)
        if path.startswith('/api/ui/rag-dashboard/narratives/source/'):
            try:
                page=int(query['page'][0]) if 'page' in query else None
                evidence_id=path.rsplit('/',1)[-1]
                try:file,kind=context_source_file(evidence_id,page)
                except KeyError:file,kind=source_file(evidence_id,page)
                return self.send(file.read_bytes(),media_type=kind)
            except (OSError,ValueError,KeyError):return self.send({'error':'Reviewed source unavailable or changed'},404)
        if path=='/api/ui/rag-dashboard/mock':return self.send(get_mock_rag_dashboard_payload())
        if path.startswith('/api/ui/rag-dashboard/evidence/'):
            value=get_mock_rag_dashboard_evidence(path.rsplit('/',1)[-1])
            return self.send(value or {'error':'Source unavailable'},200 if value else 404)
        return self.send({'error':'This optional service is not connected in the local design preview.'},503)

    def do_POST(self):
        if not self.local():return self.send({'error':'Local preview only'},403)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if size>1000000:return self.send({'error':'Request too large'},413)
            request=json.loads(self.rfile.read(size))
            if self.path=='/api/ui/rag-dashboard/interaction':
                value=apply_mock_rag_dashboard_interaction(state=request.get('state'),interaction=request.get('interaction'))
                return self.send(value or {'error':'Unknown demonstration interaction'},200 if value else 404)
            if self.path=='/api/ui/rag-dashboard/query':
                return self.send(build_mock_rag_dashboard_payload(question=request.get('question')))
            return self.send({'error':'Not available'},404)
        except (ValueError,KeyError,TypeError) as exc:
            return self.send({'error':str(exc)},400)


def existing_preview(port):
    """Recognize this preview before reusing a port; never disturb another job."""
    connection=HTTPConnection('127.0.0.1',port,timeout=2)
    try:
        connection.request('GET','/api/local-preview/health')
        response=connection.getresponse()
        return response.status==200 and json.loads(response.read())=={
            'app':'municipal-decisions-preview','version':2,'language':'he'}
    except (OSError,ValueError):
        return False
    finally:
        connection.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8767)
    parser.add_argument('--open-browser',action='store_true')
    args=parser.parse_args()
    try:
        server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    except OSError as exc:
        if exc.errno==errno.EADDRINUSE and args.open_browser and existing_preview(args.port):
            webbrowser.open(f'http://127.0.0.1:{args.port}/ask')
            print(f'Opened the existing municipal preview on port {args.port}.',flush=True)
            sys.exit(0)
        raise
    if args.open_browser:threading.Timer(.5,lambda:webbrowser.open(f'http://127.0.0.1:{args.port}/ask')).start()
    print(f'Municipal decision narratives: http://127.0.0.1:{args.port}/ask',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
