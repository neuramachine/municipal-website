"""One immutable Python application. Only the local launcher can dispatch to it."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import json
import os
import re
from pathlib import Path
import socket
import sys
from threading import Thread
import traceback
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from sources import ROOT, MAC
sys.path.insert(0, str(ROOT/MAC))
try:
    import gateway
    import handoff
    from release_assets import assets, script_hash, TAG
    import local_rag as local
except Exception as error:
    (ROOT/'error').write_text(f'{type(error).__name__}: {error}')
    raise


class ReaderEntry(gateway.Proxy):
    """The managed account listener serves data, not a second resident app."""
    def reply(self, code, body=b'', headers=()):
        parsed = urlsplit(self.path)
        if self.command == 'GET' and code in (200,302) and self.server.ready:
            page = parsed.path
            old = page in ('/', '/_account/guide/current/') or (
                page == '/_account/reader/' and self.headers.get('X-Reader-Shell') != '1')
            # Retain archive and operations routes, as well as the launcher's
            # non-document metadata probe on /progress-timeline/.
            query = parse_qs(parsed.query)
            if (page in (gateway.PAGE, gateway.PAGE+'index.html')
                    and self.headers.get('Sec-Fetch-Dest') in ('document','iframe','frame')
                    and query.get('municipality', [gateway.CITY])[0] == gateway.CITY
                    and not (self.server.katzrin_admin and query.get('research') == ['updates'])):
                old = True
            if old:
                target = 'http://127.0.0.1:31990/'
                if query.get('archive') == ['1'] and len(query) == 1:
                    target += '?browse=discover&classic=1'
                elif parsed.query:
                    target += '?' + parsed.query
                return super().reply(302, headers=[('Location',target)])
        return super().reply(code,body,headers)


class DevelopmentProxy(gateway.Proxy):
    last_tab = 0

    def forward(self):
        # WebKit may reuse modulepreloads across reloads even with no-store.
        # Version the full same-origin import graph using the existing asset parser.
        self.asset_version = None
        tag = TAG.search(self.path.encode())
        if tag and self.path.split('?')[0].endswith(('.css','.js')):
            self.asset_version = tag[2].decode()
            self.path = self.path[:tag.start()]
            if '?' not in self.path and self.path in gateway.ASSETS | gateway.READER_ASSETS:
                self.path += '?v=1'
        if self.path in ('/_dev/reader', '/_dev/reader.js'):
            if (self.command != 'GET' or not self.request_origin() or
                    self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none') or
                    self.headers.get('Origin', self.request_origin()) != self.request_origin()):
                return self.reply(403)
            if self.path.endswith('.js'):
                data, mime = Path(__file__).with_name('reader.js').read_bytes(), 'text/javascript'
            else:
                if self.headers.get('X-Reader-Tab') == '1':
                    DevelopmentProxy.last_tab = monotonic()
                status = json.loads((local.state/'reader-status.json').read_bytes())
                status['open_tab'] = monotonic()-self.last_tab < 10
                data, mime = json.dumps(status).encode(), 'application/json'
            return self.reply(200, data, [('Content-Type', mime), ('Cross-Origin-Resource-Policy','same-origin')])
        super().forward()

    def send_asset(self, content, etag, content_type):
        if self.asset_version:
            return self.reply(200, assets(content,self.asset_version), [('Content-Type',content_type)])
        return super().send_asset(content,etag,content_type)

    def reply(self, code, body=b'', headers=()):
        path = getattr(self,'path','').split('?')[0]
        if code == 200 and path in (gateway.PAGE,gateway.PAGE+'index.html','/municipalities/ask'):
            # Only browser visits use the canonical account-enabled Reader. The
            # own metadata request, the launcher probe and test ports need HTML.
            if (path != '/municipalities/ask' and self.command == 'GET'
                    and self.request_origin() == f'http://{gateway.LOCAL}:{local.reader_port}'
                    and self.headers.get('Sec-Fetch-Dest') in ('document','iframe','frame')):
                target = f'http://{gateway.LOCAL}:{local.admin_port+1}{gateway.PAGE}'
                query = urlsplit(self.path).query
                if query:
                    target += '?' + query
                return super().reply(302, headers=[('Location', target)])
            version = (ROOT/'version').read_text()
            if path != '/municipalities/ask':
                tag = f'<script defer src="/_dev/reader.js" data-version="{version}"></script>'
                body = body.replace(b'</head>', tag.encode()+b'</head>', 1)
            # Update only hashes already trusted by the original CSP.
            headers = dict(headers)
            policy = headers['Content-Security-Policy']
            for script in re.findall(rb'<script>(.*?)</script>', body, re.S):
                policy = policy.replace(script_hash(script), script_hash(assets(script,version)))
            headers['Content-Security-Policy'] = policy
            headers = headers.items()
            body = assets(body, version)
        return super().reply(code, body, headers)

    def end_headers(self):
        self.static_asset = False
        super().end_headers()


def serve(options):
    local.state = Path(options['state'])
    # Pin both selectors for the life of this worker. WebIndex still checks
    # the original edition receipts and source objects on first load.
    weekly = Path(options['weekly'])
    local.weekly = ROOT/'weekly'
    web = Path('state')/gateway.CITY
    (local.weekly/web).mkdir(parents=True)
    for item in (Path('config.json'),web/'current.json'):
        if (weekly/item).is_file():
            (local.weekly/item).write_bytes((weekly/item).read_bytes())
    for item in ('editions','objects'):
        (local.weekly/web/item).symlink_to(weekly/web/item, target_is_directory=True)
    local.workspace = Path(options['workspace'])
    channels = {int(port):socket.socket(fileno=fd) for port, fd in options['channels'].items()}
    main = options['port']
    edition, manifest = local.development_data()
    ports = [port for port in channels if port != main+1]
    with local.application(edition, manifest, options['cities'], ports, 0, main+2,
                           dispatched=True) as (backend, sites), ExitStack() as stack:
        local.check_models(os.environ['MUNICIPAL_OLLAMA_API'], options['model'])
        # Internal requests stay with their originating worker until its last POST finishes.
        Thread(target=backend.serve_forever, daemon=True).start()
        stack.callback(backend.shutdown)
        private = stack.enter_context(ThreadingHTTPServer((gateway.LOCAL,main+1),
                                      backend.RequestHandlerClass, bind_and_activate=False))
        private.server_port, private.edition = main+1, backend.edition
        if main == local.reader_port:
            for site in sites:
                if site.server_port in (local.admin_port,local.admin_port+1):
                    site.RequestHandlerClass = ReaderEntry
        if options['reload']:
            sites[0].RequestHandlerClass = DevelopmentProxy
            if main == local.reader_port:
                # Only the managed loopback development gateway can opt in.
                import reader_rag
                sites[0].resident_selector = reader_rag.Reader(
                    local.state, sites[0], backend.edition, manifest['snapshot'])
        threads = []
        for site in [*sites, private]:
            site.ready = True
            thread = Thread(target=handoff.receive, args=(channels[site.server_port],site,lambda:True,lambda:None))
            thread.start()
            threads.append(thread)
        web = getattr(backend.edition.catalog, 'web', None)
        receipt = dict(release=manifest['release'], snapshot=manifest['snapshot'],
                       content_edition=sites[0].resource_edition, web=getattr(web,'key',None))
        (ROOT/'ready.tmp').write_text(json.dumps(receipt))
        (ROOT/'ready.tmp').replace(ROOT/'ready')
        for thread in threads:
            thread.join()


if __name__ == '__main__':
    try:
        serve(json.load(sys.stdin))
    except Exception as error:
        traceback.print_exc()
        (ROOT/'error').write_text(f'{type(error).__name__}: {error}')
        sys.exit(1)
