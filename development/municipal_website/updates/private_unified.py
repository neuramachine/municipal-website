"""Run the resident Unified handler in the same process as its private Reader."""
from http.server import ThreadingHTTPServer
import re
from threading import Thread
from urllib.parse import urlsplit
import sys

from inputs import SITE

PORTS={'retained':32245,'candidate':32246}


def local_policy(key,value):
    if key.lower()=='content-security-policy':
        return re.sub(r' https://www\.govmap\.gov\.il(?:/[^;\s]*)?(?=[;\s]|$)','',value)
    return value


def start(stack,host,port,reader_port,snapshot,allowed,*,offline=False,answer=None,questions=False):
    # Each Reader is an isolated process. No managed handler or notification storage is opened.
    sys.path.insert(0,str(SITE.parent/'municipal_unified'))
    import serve as unified
    unified.PORT,unified.READER=port,reader_port
    if questions and offline:
        for suffix,mime in [('js','text/javascript'),('css','text/css')]:
            name='resident-guide.'+suffix
            unified.ASSETS['/'+name]=(SITE/'updates'/name,mime)
    origin=f'http://{host}:{port}'

    class Private(unified.Handler):
        def send_header(self,key,value):
            super().send_header(key,local_policy(key,value) if offline else value)

        def do_POST(self):
            import json
            if (not answer or self.path!='/context-api/ask' or not self.local()
                    or self.headers.get('Origin')!=origin or self.headers.get_content_type()!='application/json'):
                return self.send_error(403)
            if self.headers.get('X-Municipal-Edition',snapshot)!=snapshot or not allowed():
                return self.send_error(409)
            try:
                size=int(self.headers.get('Content-Length',0))
                if not 0<size<=24000:
                    return self.send_error(400)
                payload=json.loads(self.rfile.read(size))
                if not isinstance(payload,dict):
                    return self.send_error(400)
                data=answer(payload)
                if not allowed():
                    return self.send_error(409)
                return self.reply(200,json.dumps(data,ensure_ascii=False).encode(),'application/json')
            except BlockingIOError:
                return self.send_error(429)
            except (ValueError,TypeError,KeyError):
                return self.send_error(400)
            except Exception:
                return self.send_error(503)

        def do_GET(self):
            if not self.local() or self.headers.get('Origin',origin)!=origin:
                return self.send_error(403)
            if self.headers.get('X-Municipal-Edition',snapshot)!=snapshot or not allowed():
                return self.send_error(409)
            path=urlsplit(self.path).path
            if path=='/_account/session':
                return self.reply(200,b'{}','application/json')
            if path.startswith('/_account/'):
                return self.send_error(403)
            if path=='/cities.json':
                return self.reply(200,b'{"reviewed":{},"documents":{}}','application/json')
            del self.headers['Cookie']
            super().do_GET()

        def relay(self,body=None):
            self.upstream=True
            super().relay(body)

        def reply(self,code,body,kind,extra=()):
            if getattr(self,'upstream',False):
                editions=[v for k,v in extra if k.lower()=='x-municipal-edition']
                if editions!=[snapshot] or not allowed():
                    return self.send_error(409)
            headers=[(k,v) for k,v in extra if k.lower() not in ('set-cookie','x-municipal-edition')]
            super().reply(code,body,kind,[*headers,('X-Municipal-Edition',snapshot)])

    http=stack.enter_context(ThreadingHTTPServer((host,port),Private))
    Thread(target=http.serve_forever,daemon=True).start()
