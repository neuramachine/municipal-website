"""Run the same question reader with an isolated authority and page allowlist."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from inputs import CODE,SITE,check,encode,read,sha
from municipal_research import permit
import resident_state as state
import resident_updates


def pages(root,data):
    result={}
    for q in resident_updates.follow.all_questions(data).values():
        for v in q['versions']:
            for proof in v['proof']:
                image=permit.private(root/'originals'/(proof['sha'][:12]+'-'+str(proof['page'])+'.png'))
                check(sha(image)==proof['image'],'Different reviewed physical image')
                link='/evidence/'+proof['doc']+'/'+str(proof['page'])+'.png'
                result[link]=(image,'image/png')
    return result


def serve(root,code,port):
    check(code!=CODE and type(port) is int and 1024<=port<=65535,'Expected local study port')
    site,folder,_,guard=resident_updates.build(root,code)
    data=site['resident_questions']
    check(data['continuing']['standalone'],'Not an isolated transfer')
    content=encode(data).encode()
    base=Path(__file__).parent
    files={
        '/':(base/'resident-transfer.html','text/html; charset=utf-8'),
        '/resident-transfer.js':(base/'resident-transfer.js','text/javascript'),
        '/resident-guide.js':(base/'resident-guide.js','text/javascript'),
        '/mark.svg':(SITE.parent/'municipal_reader/site/mark.svg','image/svg+xml'),
        '/resident-guide.css':(base/'resident-guide.css','text/css'),
        '/resident.css':(SITE.parent/'municipal_resident/resident.css','text/css'),
        '/unified.css':(SITE.parent/'municipal_unified/unified.css','text/css'),
        **pages(root,data)}
    for name in ('assistant-hebrew.woff2','assistant-latin.woff2'):
        files['/fonts/'+name]=(SITE/'site/fonts'/name,'font/woff2')
    host='127.0.0.1'
    target=f'{host}:{port}'
    origin='http://'+target
    mime='application/json; charset=utf-8'
    lock=Lock()

    class Study(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def valid(self):
            if self.headers.get('Host')!=target or self.headers.get('Origin',origin)!=origin:
                self.send_error(403)
                return False
            if self.headers.get('X-Municipal-Edition',folder.name)!=folder.name:
                self.send_error(409)
                return False
            try:
                with lock:
                    guard()
                return True
            except (ValueError,OSError,KeyError):
                self.send_error(409)
                return False

        def reply(self,raw,kind):
            if not self.valid():
                return
            self.send_response(200)
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Type',kind)
            self.send_header('Content-Length',str(len(raw)))
            self.send_header('X-Municipal-Edition',folder.name)
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; "
                             "base-uri 'none'; object-src 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if not self.valid():
                return
            key=urlsplit(self.path).path
            if key=='/questions.json':
                return self.reply(content,mime)
            if key not in files:
                return self.send_error(404)
            path,kind=files[key]
            self.reply(path.read_bytes(),kind)

        def do_POST(self):
            if not self.valid():
                return
            if (self.path!='/context-api/ask' or self.headers.get('Origin')!=origin
                    or self.headers.get_content_type()!='application/json'):
                return self.send_error(403)
            try:
                n=int(self.headers.get('Content-Length','0'))
                check(0<n<=2000,'Too long')
                request=json.loads(self.rfile.read(n))
                check(isinstance(request,dict) and set(request)=={'resident_search'},'Unsupported request')
                with lock:
                    answer=state.lookup(folder,code,request['resident_search'],guard=guard)
                self.reply(encode(answer).encode(),mime)
            except (ValueError,KeyError,TypeError):
                self.send_error(400)

    with ThreadingHTTPServer((host,port),Study) as server:
        print('Ready',code,folder.name,port,flush=True)
        server.serve_forever()
