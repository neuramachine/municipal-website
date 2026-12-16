"""One paced pass per public destination. No shared cookies, retries or submissions."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from ipaddress import ip_address
import json
from pathlib import Path
import re
import socket
import time
from urllib.parse import urldefrag, urljoin, urlsplit, unquote, quote
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from urllib.error import HTTPError


def inventory(site):
    placements = defaultdict(list)
    expected = defaultdict(list)
    allowed = set()
    def add(url, path, role, pin=None):
        base, fragment = urldefrag(url.strip())
        placements[base].append([path, role, fragment])
        if pin:
            expected[base].append(pin)
        if role in ('publisher','action','service'):
            allowed.add(urlsplit(url).hostname)

    def walk(obj, path, role):
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, path+'.'+k, 'service' if k=='service_link' else role)
        elif isinstance(obj, list):
            for i,v in enumerate(obj):
                walk(v, f'{path}[{i}]',role)
        elif isinstance(obj,str):
            if re.fullmatch(r'(?:https?://|mailto:|tel:)\S+',obj):
                add(obj,path,role)
            else:
                for m in re.finditer(r'https?://[^\s<>"\']+|[\w.+-]+@[\w.-]+\.\w+',obj):
                    v=m.group().rstrip('.,;)')
                    add(v if '://' in v else 'mailto:'+v,path,'text')
    for path in sorted((site/'resident').glob('*.json')):
        value=json.loads(path.read_bytes())
        if path.stem=='publishers':
            for doc,entry in value.items():
                for url in entry['urls']:
                    add(url,doc,'publisher',dict(sha256=entry['sha256'],mime=entry['mime']))
        else:
            walk(value,path.stem,'published')
    pins=site/'development/municipal_website/deployment/macos/action-destinations.json'
    for url,pin in json.loads(pins.read_bytes()).items():
        add(url,'action-destinations','action',pin)
    return placements,expected,allowed


class Manual(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def safe(url, hosts):
    p=urlsplit(url)
    return (p.scheme=='https' and p.hostname in hosts and p.port in (None,443)
            and not p.username and not p.password
            and not re.search(r'localhost|municipalityguide|municipalguide|\.local$|\.test$',p.hostname,re.I)
            and not re.search(r'admin|login|signout|logout|unsubscribe|delete|token=|password|api[_-]?key=|/submit',unquote(url),re.I))


def inspect(url, expected, folder, pace):
    opener=build_opener(ProxyHandler({}),Manual)
    dest=url
    row=dict(chain=[])
    for _ in range(4):
        if not safe(dest,{urlsplit(url).hostname}):
            return dict(row,status='BLOCKED',reason='unsafe or different origin')
        pace()
        start=time.monotonic()
        try:
            response=opener.open(quote(dest,safe="/%:?=+&;,$@!~*'()-._"),timeout=9)
        except HTTPError as e:
            response=e
        with response:
            code=response.getcode()
            row['chain'].append(dict(url=dest,http=code))
            if code in (301,302,303,307,308) and response.headers.get('Location'):
                dest=urldefrag(urljoin(dest,response.headers['Location']))[0]
                continue
            if code!=200:
                return dict(row,status='BLOCKED' if code in (401,403,429) else 'FAIL',reason='HTTP '+str(code))
            raw=response.read(32_000_001)
            if len(raw)>32_000_000:
                return dict(row,status='BLOCKED',reason='size budget')
            mime=response.headers.get_content_type()
            digest=sha256(raw).hexdigest()
            row.update(size=len(raw),sha256=digest,mime=mime,ms=round((time.monotonic()-start)*1000))
            if folder and mime in ('text/html','application/pdf'):
                (folder/digest).write_bytes(raw)
            if not raw or (mime=='application/pdf' and not raw.startswith(b'%PDF-')):
                return dict(row,status='FAIL',reason='invalid body')
            ok=expected and all(i['sha256']==digest and i['mime']==mime and
                ('redirects' not in i or i['redirects']==[s['url'] for s in row['chain'][1:]]) for i in expected)
            return dict(row,status='PASS' if ok else 'BLOCKED',
                        reason='exact copy' if ok else 'independent destination review required')
    return dict(row,status='BLOCKED',reason='redirect limit')


def run(site,out,cache,seconds):
    links,pins,hosts=inventory(site)
    (out/'placements.json').write_text(json.dumps(links,ensure_ascii=False))
    by_host=defaultdict(list)
    def priority(u):
        return min({'service':0,'action':1,'published':2,'publisher':3}.get(v[1],4) for v in links[u])
    for url in sorted(links,key=priority):
        by_host[urlsplit(url).hostname].append(url)
    end=time.monotonic()+seconds
    def check(pair):
        host,urls=pair
        stop=None
        last=0
        def pace():
            nonlocal last
            time.sleep(max(0,last+.75-time.monotonic()))
            last=time.monotonic()
        for url in urls:
            row=dict(url=url,status='BLOCKED',attempt=0)
            if url.startswith(('mailto:','tel:')):
                row.update(reason='contact syntax only, ownership unverified',
                           valid=bool(re.fullmatch(r'mailto:[^@\s]+@[^@\s]+\.\w+|tel:\+?[\d ()-]{5,}',url)))
            elif time.monotonic()>=end or stop:
                row.update(reason=stop or 'time budget')
            else:
                try:
                    if not safe(url,hosts) or not all(ip_address(a[4][0]).is_global for a in socket.getaddrinfo(host,443)):
                        row.update(reason='outside permitted public HTTPS scope')
                    else:
                        row['attempt']=1
                        row.update(inspect(url,pins[url],cache if priority(url)<2 else None,pace))
                        if row['reason'] in ('HTTP 403','HTTP 429','HTTP 503','HTTP 401'):
                            stop='host suspended after '+row['reason']
                except Exception as e:
                    stop='host suspended after '+type(e).__name__
                    row['reason']=type(e).__name__
            yield row
    import threading
    lock=threading.Lock()
    with (out/'external.jsonl').open('x') as stream:
        def process(pair):
            for row in check(pair):
                with lock:
                    print(json.dumps(row,ensure_ascii=False),file=stream,flush=True)
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(process,by_host.items()))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('site','output','cache'):
        parser.add_argument('--'+name,required=True,type=Path)
    parser.add_argument('--seconds',type=int,default=0)
    args=parser.parse_args()
    args.output.mkdir()
    args.cache.mkdir(mode=0o700)
    run(args.site,args.output,args.cache,min(1800,args.seconds))
