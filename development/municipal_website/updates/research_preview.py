"""Serve the unchanged Unified resident app with an isolated synthetic data provider."""
import sys
from urllib.parse import urlsplit,parse_qs
from inputs import SITE,CITY,read,encode,check
sys.path.insert(0,str(SITE.parent/'municipal_unified'))
import serve as unified
from cedar.research_editions import resolve
from municipal_research.ledger import db
from municipal_research.cedar.evidence import original,page

def handler(root,side,*,resolve=resolve,original=original,page=page):
    class Reader(unified.Handler):
        def local(self):
            return (self.headers.get_all('Host')==[f'127.0.0.1:{self.server.server_port}']
                    and self.headers.get('Sec-Fetch-Site')!='cross-site'
                    and self.headers.get('Origin',self.origin)==self.origin)

        def reply(self,code,body,kind,extra=()):
            # No third-party requests in this isolated exercise.
            extra=[(k,v.replace(' https://www.govmap.gov.il/api/search-service/autocomplete','')) for k,v in extra]
            super().reply(code,body,kind,[*extra,('X-Municipal-Edition',self.edition)])

        def do_POST(self):
            self.send_error(403)

        def do_GET(self):
            self.origin='http://127.0.0.1:'+str(self.server.server_port)
            if not self.local():
                return self.send_error(403)
            try:
                with db(root) as c:
                    self.edition,self.objects=resolve(c,root,side,'inspect','display')
                    check(self.headers.get('X-Municipal-Edition',self.edition)==self.edition,'Mixed edition')
                    path=urlsplit(self.path).path
                    if path=='/_account/session':
                        return self.json({})
                    if path=='/cities.json':
                        return self.json(dict(reviewed={},documents={}))
                    if path.startswith('/_'):
                        return self.send_error(403)
                    if path in unified.ASSETS:
                        return super().do_GET()
                    if unified.READ.fullmatch(path) or unified.DASHBOARD.fullmatch(path):
                        return self.relay()
                    self.send_error(404)
            except (ValueError,KeyError,OSError,IndexError):
                self.send_error(409)

        def json(self,obj):
            self.reply(200,encode(obj).encode(),'application/json; charset=utf-8')

        def relay(self):
            url=urlsplit(self.path)
            path=url.path
            folder=root/self.edition
            if path=='/progress-timeline/reviewed.json':
                return self.json(read(folder/'timeline.json'))
            if path=='/api/presentation':
                return self.json(read(folder/'presentation.json'))
            if path=='/api/resident-content':
                return self.json(dict(decision_briefs={},comparisons={}))
            if path=='/context-api/resident-geography':
                return self.json(dict(city=CITY,questions=[],renters=[],zones=[],sources={}))
            if path in ('/question-answers.json','/citizen-guidance.json','/municipality-menu.json'):
                return self.json({})
            if path.startswith(('/context-api/reader-source/','/context-api/corpus-source/')):
                doc=path.rsplit('/',1)[-1]
                matches=[v for v in self.objects.values() if v['kind']=='source' and 'doc-'+v['sha'][:20]==doc]
                check(len(matches)==1,'Unknown source')
                raw=original(root,matches[0],'inspect','display')
                if 'corpus-source' in path:
                    return self.reply(200,raw,'application/pdf')
                import pymupdf
                if not url.query:
                    with pymupdf.open(stream=raw,filetype='pdf') as pdf:
                        return self.json(dict(kind='pdf',pages=len(pdf)))
                return self.reply(200,page(raw,int(parse_qs(url.query)['page'][0]))[1],'image/png')
            for base in (SITE.parent/'municipal_reader/site',SITE/'site'):
                file=base/path[1:]
                if file.is_file() and file.suffix in ('.css','.js','.woff2','.svg'):
                    return self.reply(200,file.read_bytes(),{'.css':'text/css','.js':'application/javascript',
                        '.woff2':'font/woff2','.svg':'image/svg+xml'}[file.suffix])
            self.send_error(404)
    return Reader
