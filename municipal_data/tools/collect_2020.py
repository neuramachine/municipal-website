"""Resumable, source-preserving municipal acquisition from 2020 onward.

The frontier has no per-municipality depth or page ceiling. Each invocation does
one bounded batch and commits every response. Catalog/date clues stay unvalidated.
Only this task's sidecar is used for crawl state; corpus writes are serialized.
"""
import argparse,collections,csv,fcntl,hashlib,json,os,re,shutil,sqlite3,subprocess,sys,time,ssl
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urljoin,urlsplit,urlunsplit,parse_qsl,urlencode,unquote
from urllib.request import Request,urlopen
from bs4 import BeautifulSoup
from corpus import ROOT,DB,connect,dump,now,slug,digest,index_document,store_file
from acquire import normalize_url,detect_format,document_base
from expand_2023 import CITIES,years,date_evidence
from formats_2020 import identify_extra
from embedded_urls_2020 import embedded_urls

OUT=ROOT/'expansion_2020'
STATE=OUT/'crawl.sqlite3'
DOWNLOAD_DISK_RESERVE=25*1024**3
UA='MunicipalCorpus/2.0 (public-document research; bounded requests)'
FILE=re.compile(r'\.(pdf|docx?|xlsx?|rtf|csv|txt|odt|ods|pptx?|zip)(?:$|[?#])',re.I)
IMAGE=re.compile(r'\.(png|jpe?g|webp|tiff?|gif)(?:$|[?#])',re.I)
ASSET=re.compile(r'\.(css|js|woff2?|ttf|ico|svg|mp[34]|avi|mov|webm|mpg|wav)(?:$|[?#])',re.I)
TRACKING={'fbclid','gclid','utm_source','utm_medium','utm_campaign','utm_content','utm_term'}
KNOWN_URLS=None

@contextmanager
def task_lock():
    OUT.mkdir(exist_ok=True)
    with (OUT/'.writer.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('Another collector batch owns the writer lock; wait for that batch to finish.')
        yield

def state_db():
    OUT.mkdir(exist_ok=True)
    c=sqlite3.connect(STATE,timeout=30);c.row_factory=sqlite3.Row
    c.executescript('''CREATE TABLE IF NOT EXISTS authorities(city TEXT PRIMARY KEY,site TEXT,hosts TEXT,evidence TEXT,catalog_slug TEXT);
    CREATE TABLE IF NOT EXISTS frontier(city TEXT,url TEXT,kind TEXT,depth INTEGER,priority INTEGER,meta TEXT,
    state TEXT DEFAULT 'pending',attempts INTEGER DEFAULT 0,path TEXT,sha256 TEXT,media TEXT,final_url TEXT,
    error TEXT,checked_at TEXT,document_id TEXT,PRIMARY KEY(city,url));
    CREATE INDEX IF NOT EXISTS frontier_state ON frontier(state,priority,city);
    CREATE TABLE IF NOT EXISTS discoveries(city TEXT,url TEXT,parent TEXT,label TEXT,kind TEXT,meta TEXT,PRIMARY KEY(city,url,parent));
    CREATE TABLE IF NOT EXISTS receipts(id INTEGER PRIMARY KEY,city TEXT,url TEXT,status TEXT,at TEXT,payload TEXT);
    CREATE TABLE IF NOT EXISTS social(city TEXT,url TEXT,parent TEXT,status TEXT DEFAULT 'pending',path TEXT,error TEXT,PRIMARY KEY(city,url));
    CREATE TABLE IF NOT EXISTS local_inventory(path TEXT PRIMARY KEY,bytes INTEGER,mtime REAL,known_document TEXT,sha256 TEXT,status TEXT,metadata TEXT);
    CREATE TABLE IF NOT EXISTS publisher_bindings(city TEXT,host TEXT,review_item_id TEXT,source_url TEXT,role_json TEXT,PRIMARY KEY(city,host,review_item_id));
    ''')
    return c

def canonical(url):
    p=urlsplit(normalize_url(url))
    q=urlencode([(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if k.lower() not in TRACKING])
    return urlunsplit((p.scheme,p.netloc,p.path or '/',q,''))

def unresolved_template_reference(url):
    """Keep unfilled HTML template expressions as pointers awaiting resolution."""
    return bool(re.search(r'\{\{[^{}]+\}\}', unquote(url)))

def add(c,city,url,kind='page',depth=0,priority=20,meta=None):
    global KNOWN_URLS
    try:url=canonical(url)
    except ValueError:return
    p=urlsplit(url)
    if p.scheme not in ('http','https') or p.username or p.password:return
    if len(url)>2200:return
    state='template_reference_needs_resolution' if unresolved_template_reference(url) else 'pending'
    c.execute('INSERT OR IGNORE INTO frontier(city,url,kind,depth,priority,meta,state) VALUES(?,?,?,?,?,?,?)',(city,url,kind,depth,priority,json.dumps(meta or {},ensure_ascii=False),state))
    if kind in ('file','image','attachment_external'):
        if KNOWN_URLS is None:
            with sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True) as db:
                KNOWN_URLS={canonical(r[0]):r[1] for r in db.execute('SELECT url,document_id FROM source_urls') if r[0].startswith(('https://','http://'))}
        if url in KNOWN_URLS:
            c.execute("UPDATE frontier SET state='already_local',document_id=? WHERE city=? AND url=? AND state='pending'",(KNOWN_URLS[url],city,url))

def seed(city,site,evidence,catalog_slug=None,hosts=None):
    c=state_db();site=canonical(site);hosts=hosts or [(urlsplit(site).hostname or '').removeprefix('www.')]
    c.execute('INSERT OR IGNORE INTO authorities VALUES(?,?,?,?,?)',(city,site,json.dumps(hosts),evidence,catalog_slug))
    add(c,city,site,priority=0,meta={'seed_evidence':evidence})
    for p in ['robots.txt','sitemap.xml','sitemap_index.xml']:
        add(c,city,urljoin(site,p),'robots' if p=='robots.txt' else 'sitemap',priority=2)
    if catalog_slug:add(c,city,'https://goinfo.co.il/pro/protocols/ai/'+catalog_slug+'.json','catalog',priority=3)
    c.commit();c.close()

def init():
    # Existing site identities remain unchanged; national registry is a coverage
    # checklist, not permission to guess domains or silently merge name variants.
    for ident,city,he,hosts in CITIES:
        seed(city,'https://www.'+hosts[0]+'/',str(ROOT/'tools/expand_2023.py'),ident,hosts)
    seed('Katzrin','https://katsrin.com/','https://katsrin.com/ — page title: מועצה מקומית קצרין','katzrin')
    c=state_db()
    for p in sorted((ROOT/'expansion_2023/discovery').glob('*.json')):
        data=json.loads(p.read_text());city=data['municipality']
        for r in data.get('pages',[]):
            if 'goinfo.co.il' not in r['url']:add(c,city,r['url'],priority=10,meta={'local_discovery_input':str(p)})
        for url in data.get('remaining_pages',[]):
            if 'goinfo.co.il' not in url:add(c,city,url,priority=11,meta={'local_discovery_input':str(p)})
        for url,r in data.get('facebook',{}).items():c.execute('INSERT OR IGNORE INTO social(city,url,parent) VALUES(?,?,?)',(city,url,r.get('official_link_page','')))
    c.commit();print(json.dumps({'authorities_seeded':c.execute('select count(*) from authorities').fetchone()[0],'frontier':dict(c.execute('select kind,count(*) from frontier group by kind'))}));c.close()

def inventory():
    c=state_db();db=sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)
    known={r[0]:r[1] for r in db.execute("select locator,document_id from provenance where source_kind='local_file'")}
    protected=set()
    inv=ROOT.parent/'development/codex_semantic_decisions_poc_v1/data/SOURCE_INVENTORY.jsonl'
    if inv.exists():
        for line in inv.open():
            r=json.loads(line)
            if r.get('sealed') or r.get('processing_status')=='blocked' or r.get('processing_status','').startswith('excluded'):
                protected.update(r.get('paths',[]));protected.add(r.get('original_path',''))
    roots=['/Users/igor/Downloads','/Users/igor/Documents','/Users/igor/Desktop/projects/Municipality',str(ROOT.parent)]
    counts=collections.Counter()
    for base in roots:
        cmd=['rg','--files','-uuu',base]
        for glob in ['*.pdf','*.PDF','*.doc','*.docx','*.xls','*.xlsx','*.rtf','!municipal_data','!.git','!node_modules','!.venv','!.runtime','!.detector_envs','!worktrees','!runtime_source*']:
            cmd+=['-g',glob]
        # Stream paths rather than loading large research/cache file lists.
        found=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        for line in found.stdout:
            name=line.rstrip('\n')
            p=Path(name)
            if str(ROOT)+'/' in name:continue
            if name in protected:counts['protected_not_opened']+=1;continue
            if not p.is_file():continue
            s=p.stat();status='known_registered_path' if name in known else 'unreviewed_local_candidate'
            c.execute('INSERT OR IGNORE INTO local_inventory VALUES(?,?,?,?,?,?,?)',(name,s.st_size,s.st_mtime,known.get(name),None,status,'{}'));counts[status]+=1
            if sum(counts.values())%500==0:c.commit()
        found.wait()
        c.commit()
    dump(OUT/'local-inventory-summary.json',{'at':now(),'roots':roots,'counts':dict(counts),'katzrin_named_candidates':[r[0] for r in c.execute("select path from local_inventory where lower(path) like '%katzrin%' or lower(path) like '%katsrin%' or path like '%קצרין%'")], 'policy':'Filename inventory only. Unassigned candidates are not imported or labeled; protected paths were not opened.'})
    print(json.dumps(dict(counts)));db.close();c.close()

def retain_response(temporary,destination):
    """Keep earlier response evidence when a previously seen URL changes.

    The complete temporary file and final path are in the same directory. An
    atomic hard link publishes without replacing any existing source. Repeated
    identical bytes reuse their existing version and preserve its timestamps.
    """
    sha=digest(temporary);candidate=destination;number=2
    while True:
        if candidate.exists():
            if digest(candidate)==sha:
                temporary.unlink();return candidate,sha
            candidate=destination.with_name(destination.stem+'-'+str(number)+destination.suffix);number+=1
            continue
        try:os.link(temporary,candidate)
        except FileExistsError:continue
        temporary.unlink();return candidate,sha

def fetch_curl(row,first_error,reject_media_prefixes=()):
    """One ordinary verified-TLS fallback for transport incompatibility only."""
    folder=OUT/'responses'/slug(row['city']);folder.mkdir(parents=True,exist_ok=True)
    dest=folder/(hashlib.sha256(row['url'].encode()).hexdigest()[:24]+'.response');tmp=dest.with_suffix('.partial')
    try:
        # No insecure TLS, proxy workaround, cookies, or credentials. HTTP access
        # rejections do not trigger this fallback; both failures are retained.
        command=['/usr/bin/curl','--silent','--show-error','--fail','--location','--max-redirs','5',
                 '--proto','=http,https','--proto-redir','=http,https','--user-agent',UA]
        preflight=None
        if reject_media_prefixes:
            head=subprocess.run(command+['--head','--max-time','25','--output','/dev/null',
                '--write-out','%{json}',row['url']],capture_output=True,text=True,timeout=30)
            details=json.loads(head.stdout or '{}')
            if head.returncode or details.get('ssl_verify_result',0)!=0:
                raise RuntimeError('Verified-TLS media preflight failed: '+head.stderr[:280])
            declared=(details.get('content_type') or '').partition(';')[0].lower()
            if not declared:
                raise ValueError('Media preflight supplied no content type; delivery remains pending')
            preflight={'declared_media':declared,'http_status':details['http_code'],'final_url':details['url_effective']}
            if any(declared.startswith(prefix.lower()) for prefix in reject_media_prefixes):
                return row,{'body_skipped':True,'media':declared,'bytes_saved':0,
                    'request_url':row['url'],'request_method':'HEAD','http_status':details['http_code'],
                    'final_url':details['url_effective'],'media_preflight':preflight},None
        run=subprocess.run(command+[
            '--connect-timeout','25','--max-time','120','--max-filesize',str(500*1024**2),
            '--output',str(tmp),'--write-out','%{json}',row['url']],capture_output=True,text=True,timeout=125)
        info=json.loads(run.stdout or '{}')
        if run.returncode:raise RuntimeError('curl exit '+str(run.returncode)+': '+run.stderr[:400])
        if info.get('ssl_verify_result',0)!=0:raise RuntimeError('TLS verification was not successful')
        media=(info.get('content_type') or '').partition(';')[0].lower()
        if preflight and (info['url_effective']!=preflight['final_url'] or
                          any(media.startswith(prefix.lower()) for prefix in reject_media_prefixes)):
            raise ValueError('Delivery changed redirect destination or declared excluded media after preflight')
        dest,sha=retain_response(tmp,dest)
        return row,{'path':str(dest),'sha256':sha,'media':media,
            'final_url':info['url_effective'],'headers':{},'bytes':dest.stat().st_size,'seconds':info.get('time_total'),
            'request_url':row['url'],'request_method':'GET','authentication':'none','http_status':info['http_code'],
            'transport':'system_curl_default_tls_verification','first_transport_error':first_error,
            **({'media_preflight':preflight} if preflight else {})},None
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        return row,{},first_error+'; fallback: '+type(exc).__name__+': '+str(exc)

def fetch(row,reject_media_prefixes=()):
    start=time.monotonic();url=row['url'];dest=None
    try:
        # A literal {{expression}} is not a resolved source address. Retain its
        # discovery evidence rather than requesting an invented encoded path.
        if unresolved_template_reference(url):raise ValueError('Unresolved template reference; requires a concrete observed public URL')
        if shutil.disk_usage(OUT).free<DOWNLOAD_DISK_RESERVE:raise RuntimeError('Disk reserve below 25 GB; resume after capacity is available')
        req=Request(url,headers={'User-Agent':UA,'Accept':'*/*'})
        with urlopen(req,timeout=25) as r:
            media=r.headers.get_content_type();headers={k:r.headers.get(k) for k in ['Content-Length','ETag','Last-Modified','Content-Range']}
            # Navigation discovery may decline media outside document scope
            # before saving the body. Headers are declarations, not a verified
            # file format; preserve that distinction in the receipt.
            if any(media.lower().startswith(prefix.lower()) for prefix in reject_media_prefixes):
                return row,{'body_skipped':True,'media':media,'final_url':r.url,'headers':headers,'bytes_saved':0,
                    'seconds':round(time.monotonic()-start,2),'request_url':url,'request_method':req.get_method(),
                    'authentication':'none','http_status':r.status,
                    'reason':'Declared Content-Type is outside this document-navigation collection scope; body was not saved.'},None
            length=r.headers.get('Content-Length')
            if length and int(length)>500*1024**2:raise ValueError('Source exceeds 500 MB transfer guard; retained for a dedicated large-file pass')
            folder=OUT/'responses'/slug(row['city']);folder.mkdir(parents=True,exist_ok=True)
            dest=folder/(hashlib.sha256(url.encode()).hexdigest()[:24]+'.response')
            tmp=dest.with_suffix('.partial');size=0
            with tmp.open('wb') as f:
                while True:
                    chunk=r.read(1024*1024)
                    if not chunk:break
                    size+=len(chunk)
                    if size>500*1024**2 or time.monotonic()-start>120:raise ValueError('Transfer guard reached; original not registered')
                    f.write(chunk)
            if length and size!=int(length):raise ValueError('Incomplete source bytes')
            dest,sha=retain_response(tmp,dest)
            # Retain observed transport evidence with the bytes; a later source
            # review must not have to infer HTTP success from a file extension.
            return row,{'path':str(dest),'sha256':sha,'media':media,'final_url':r.url,'headers':headers,'bytes':size,'seconds':round(time.monotonic()-start,2),
                'request_url':url,'request_method':req.get_method(),'authentication':'none','http_status':r.status},None
    except Exception as e:
        if dest:dest.with_suffix('.partial').unlink(missing_ok=True)
        error=type(e).__name__+': '+str(e)
        if isinstance(e,HTTPError):
            # An HTTP rejection owns a response stream even when its body is
            # not admitted. Close it instead of waiting for garbage collection.
            e.close()
        underlying=getattr(e,'reason',e)
        handshake=isinstance(underlying,ssl.SSLError) and getattr(underlying,'reason','') in ('SSLV3_ALERT_HANDSHAKE_FAILURE','TLSV1_ALERT_PROTOCOL_VERSION')
        if handshake or isinstance(underlying,ConnectionResetError):
            return fetch_curl(row,error,reject_media_prefixes)
        return row,{},error

def scope(meta,url):
    if meta.get('catalog_date'):clue=meta['catalog_date']
    else:clue=date_evidence(meta.get('publisher_link_text',''),meta.get('date_context',''),url)
    ys=years(clue)
    # A company name, referenced law, navigation item or subject period can
    # contain an old year. This remains a clue, never an exclusion decision.
    status='catalog_year_in_range_2020' if any(int(y)>=2020 for y in ys) else 'older_year_hint_needs_review' if ys and max(ys)<'2020' else 'date_unknown_needs_review'
    return ys,status,clue

def process(c,row,result):
    city,url,kind=row['city'],row['url'],row['kind'];raw=Path(result['path']).read_bytes();meta=json.loads(row['meta'])
    if not raw:
        meta['source_response_reason']='The saved HTTP body is empty; no source document was delivered.'
        return 'empty_response',meta
    hosts=json.loads(c.execute('select hosts from authorities where city=?',(city,)).fetchone()[0])
    final=result['final_url'];host=urlsplit(final).hostname or ''
    binding=c.execute('SELECT review_item_id,source_url,role_json FROM publisher_bindings WHERE city=? AND host=?',
                      (city,host.removeprefix('www.'))).fetchone()
    if binding:
        reviewed=json.loads(binding['role_json'])
        meta['publisher_binding']={'review_item_id':binding['review_item_id'],'reviewed_source':binding['source_url'],
            'actual_publisher':reviewed['actual_publisher_as_presented_by_source'],
            'limit':'Source context binding only. This document, its dates and its semantics remain unvalidated.'}
    official=any(host==h or host.endswith('.'+h) for h in hosts)
    if kind in ('catalog','catalog_year'):
        data=json.loads(raw)
        for y in data.get('years',[]):
            year=str(y.get('year',''))
            if not year.isdigit() or int(year)>=2020:add(c,city,y['url'],'catalog_year',priority=4,meta={'catalog_year_hint':year})
        for r in data.get('records',[]):
            date=str(r.get('date') or '')
            # A published agenda can describe a future meeting. Its catalog
            # date must not make an already public source disappear.
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',date) or date>='2020-01-01':
                page=urljoin('https://goinfo.co.il/pro/protocols/'+c.execute('select catalog_slug from authorities where city=?',(city,)).fetchone()[0]+'/',r['url'])
                add(c,city,page,'pointer',priority=6,meta={'catalog_title':r.get('title'),'catalog_date':date,'catalog_provenance':'third_party_unvalidated_pointer','document_type':None})
        return 'discovery_saved',meta
    if kind=='robots':
        for match in re.finditer(r'(?im)^sitemap:\s*(\S+)',raw.decode(errors='replace')):add(c,city,match[1],'sitemap',priority=2)
        return 'discovery_saved',meta
    if kind=='sitemap' and (b'<urlset' in raw or b'<sitemapindex' in raw):
        tree=ET.fromstring(raw)
        for entry in tree:
            loc=entry.find('{*}loc');mod=entry.find('{*}lastmod')
            if loc is None or not loc.text:continue
            u=urljoin(final,loc.text);h=urlsplit(u).hostname or ''
            if any(h==x or h.endswith('.'+x) for x in hosts):
                # A sitemap can list attachments directly. Keep the queue route
                # separate from document-type/date judgments, which stay unset.
                route='sitemap' if entry.tag.endswith('sitemap') else 'file' if FILE.search(u) else 'page'
                add(c,city,u,route,row['depth']+1,8,{'sitemap_lastmod':mod.text if mod is not None else None,'discovery_page':url})
        return 'discovery_saved',meta
    if result['media'] not in ('text/html','application/xhtml+xml') and b'<html' not in raw[:2000].lower() and b'<!doctype html' not in raw[:2000].lower():
        if kind=='pointer':return 'pointer_unresolved',meta
        if not official and kind!='attachment_external':
            origin=urlsplit(url).hostname or ''
            if kind in ('file','image') and any(origin==h or origin.endswith('.'+h) for h in hosts):
                meta['official_attachment_redirect']={'requested_official_url':url,'delivered_url':final,'identity_validation':'validation_not_run'}
            else:return 'redirect_needs_review',meta
        try:media,ext=detect_format(Path(result['path']))
        except ValueError:
            try:media,ext=identify_extra(Path(result['path']))
            except ValueError:media=result['media'];ext=Path(unquote(urlsplit(final).path)).suffix.lower()
            if media.startswith('image/') and ext in ['.jpg','.jpeg','.png','.tif','.tiff','.webp','.gif']:meta['image_text_status']='needs_visual_text_check'
            elif media.endswith('presentationml.presentation'):pass
            elif ext in ('.csv','.txt') and '\x00' not in raw[:2000].decode('utf-8',errors='replace'):media='text/plain'
            else:return 'unsupported_retained',meta
        meta.update(actual_media=media,actual_extension=ext)
        ys,status,clue=scope(meta,final);meta.update(catalog_year_strings=ys,scope_status=status,date_evidence=clue)
        if media.startswith('image/'):
            # Preserve downloaded pixels, but a photograph or decorative icon
            # is not yet evidence of a text-bearing municipal document.
            return 'image_candidate_saved',meta
        return 'ready',meta
    soup=BeautifulSoup(raw,'html.parser');base=document_base(soup,final)
    title=soup.title.get_text(' ',strip=True) if soup.title else ''
    if kind=='pointer':
        count=0
        for a in soup.select('a[href]'):
            target=urljoin(base,a['href']);h=urlsplit(target).hostname or ''
            if not ASSET.search(target) and any(h==x or h.endswith('.'+x) for x in hosts):
                file_link=bool(FILE.search(target))
                add(c,city,target,'file' if file_link else 'page',row['depth'],5 if file_link else 7,{**meta,'discovery_page':url,'publisher_link_text':a.get_text(' ',strip=True)});count+=1
        return ('discovery_saved' if count else 'pointer_unresolved'),meta
    if not official:return 'redirect_needs_review',meta
    # Content-independent access checks. Gated responses are never source text.
    title_lower=title.casefold()
    if title_lower=='account suspended' or any(t in title_lower for t in ['just a moment','access denied','attention required','403 forbidden','404 not found']):
        meta['source_response_reason']='The saved original is a hosting/access/error page: '+title
        return 'access_gate',meta
    main=soup.find('main') or soup.find('article') or soup.find(id='content') or soup.body or soup
    links=list(soup.select('a[href],iframe[src],embed[src],object[data],[data-href],[data-url]'))
    embedded,scan=embedded_urls(soup);meta['serialized_url_discovery']=scan
    for reference,evidence in embedded.items():
        candidate=soup.new_tag('a',href=reference)
        candidate['data-discovery-evidence']=json.dumps(evidence)
        links.append(candidate)
    for a in links:
        reference=a.get('href') or a.get('src') or a.get('data') or a.get('data-href') or a.get('data-url')
        if not reference:continue
        target=urljoin(base,reference);p=urlsplit(target)
        if p.scheme not in ('http','https'):continue
        h=p.hostname or '';label=a.get_text(' ',strip=True)
        if h=='facebook.com' or h.endswith('.facebook.com'):
            if not any(x in target for x in ['sharer','dialog/','plugins/']):c.execute('INSERT OR IGNORE INTO social(city,url,parent) VALUES(?,?,?)',(city,canonical(target),url))
            continue
        declared_type=a.get('type','').split(';')[0].casefold()
        download_name=a.get('download','')
        isfile=bool(FILE.search(target) or FILE.search(download_name) or declared_type in ('application/pdf','application/msword','application/vnd.ms-excel'))
        isimage=bool(IMAGE.search(target));internal=any(h==x or h.endswith('.'+x) for x in hosts)
        if ASSET.search(target):continue
        if isimage and a.find_parent(['nav','header','footer']):continue
        if any(k.casefold() in {'logout','delete','remove','unsubscribe','action'} for k,v in parse_qsl(p.query)):continue
        context=a.find_parent('tr') or a.find_parent('li') or a.parent
        context=context.get_text(' ',strip=True)[:1400] if context else label
        linkmeta={'discovery_page':url,'publisher_link_text':label,'publisher_page_title':title,'publisher_context':context,
            'date_context':context,'catalog_provenance':'official_link_unvalidated','source_element':a.name,'declared_media_type':declared_type or None,'document_type':None,'date_validation':'validation_not_run'}
        if a.get('data-discovery-evidence'):
            linkmeta['embedded_url_evidence']=json.loads(a['data-discovery-evidence'])
            linkmeta['source_element']='serialized_page_data'
            linkmeta['catalog_provenance']='serialized_page_data_unvalidated_pointer'
        target=canonical(target)
        c.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?)',(city,target,url,label,'attachment' if isfile or isimage else 'page' if internal else 'external_page',json.dumps(linkmeta,ensure_ascii=False)))
        # Retain external portal pointers for source-identity review. A council
        # may link its planning committee on another domain, but such a link
        # does not authorize attributing that entire external site to this city.
        if not internal and not isfile:continue
        ys,status,_=scope(linkmeta,target)
        # A year in link wording can be a legal/reference year rather than the
        # attachment's publication date. Retain that clue, but do not permanently
        # suppress the download. Prioritize recent/undated leads first.
        if (isfile or isimage) and status=='older_year_hint_needs_review':
            linkmeta['older_year_hint_requires_source_review']=True
            add(c,city,target,('file' if internal else 'attachment_external') if isfile else 'image',row['depth']+1,70,linkmeta)
            continue
        add(c,city,target,('file' if internal else 'attachment_external') if isfile else 'image' if isimage else 'page',row['depth']+1,12 if isfile else 24 if isimage else 18,linkmeta)
    # Posters and scanned notices may be inline images rather than attachments.
    # Save candidates without guessing whether their pixels contain text. Menus,
    # headers and footers are outside the content region; no subject keywords
    # determine inclusion. Image text remains unavailable until source review.
    for img in main.find_all('img'):
        if img.find_parent(['nav','header','footer']):continue
        candidates=[img.get(k,'') for k in ['src','data-src','data-lazy-src']]
        for srcset in [img.get('srcset',''),img.get('data-srcset','')]:
            candidates.extend(part.strip().split()[0] for part in srcset.split(',') if part.strip())
        for candidate in candidates:
            if not candidate or candidate.startswith('data:'):continue
            target=urljoin(base,candidate);h=urlsplit(target).hostname or ''
            if not IMAGE.search(target) or not any(h==x or h.endswith('.'+x) for x in hosts):continue
            context=img.parent.get_text(' ',strip=True)[:1400] if img.parent else ''
            linkmeta={'discovery_page':url,'publisher_link_text':img.get('alt',''),'publisher_page_title':title,
                'date_context':context,'catalog_provenance':'official_inline_image_unvalidated','date_validation':'validation_not_run',
                'image_text_status':'needs_visual_text_check','document_type':None}
            target=canonical(target)
            c.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?)',(city,target,url,img.get('alt',''),'inline_image',json.dumps(linkmeta,ensure_ascii=False)))
            add(c,city,target,'image',row['depth']+1,24,linkmeta)
    # An HTML page is an original too. Native HTML extraction is kept unvalidated.
    dates=[t.get('content','') for t in soup.select('meta[property="article:published_time"],meta[name="date"],meta[name="DC.date.issued"]')]
    dates.extend(t.get('datetime') or t.get_text(' ',strip=True) for t in main.find_all('time'))
    meta.update(publisher_title=title,actual_media='text/html',actual_extension='.html',source_capture_type='official_web_page',publication_date_candidates=dates,
                source_html_encoding=soup.original_encoding,html_decoding_used_replacement_characters=bool(soup.contains_replacement_characters))
    if dates:meta['date_context']=' '.join(dates)
    ys,status,clue=scope(meta,final);meta.update(catalog_year_strings=ys,scope_status=status,date_evidence=clue)
    return 'ready',meta

def crawl(city=None,limit=100,workers=4,files_only=False):
    c=state_db();condition="state IN ('pending','delta_pending')";args=[]
    if city:condition+=' AND city=?';args.append(city)
    # A focused attachment pass uses already discovered file pointers. It does
    # not change source eligibility, discard page leads, or classify contents.
    if files_only:condition+=" AND kind IN ('file','attachment_external')"
    # Rotate both cities and source lanes. A huge protocol directory must not
    # starve official pages, their attachments, or text-bearing poster images.
    # These lanes schedule requests; they never classify document contents.
    # Sitemap entries get their own rotating lane: even entries at the same
    # depth must not postpone directly linked homepage sections indefinitely.
    lane="CASE WHEN priority<=4 THEN 0 WHEN kind IN ('file','attachment_external') THEN 1 WHEN kind='pointer' THEN 2 WHEN kind='image' THEN 4 WHEN kind='page' AND json_type(meta,'$.sitemap_lastmod') IS NOT NULL THEN 5 ELSE 3 END"
    # Visit nearer directly linked pages first. Both page lanes keep a turn;
    # this is structural ordering, not a topic/date filter. Attachment
    # priorities, city rotation and all pending leads are retained.
    page_order='CASE WHEN lane=3 THEN depth ELSE 0 END,priority,depth,url'
    query='WITH lanes AS (SELECT *,'+lane+' AS lane FROM frontier WHERE '+condition+'), ranked AS (SELECT *,row_number() OVER (PARTITION BY city,lane ORDER BY '+page_order+') AS turn FROM lanes) SELECT * FROM ranked ORDER BY turn,lane,priority,city'
    rows=[];scheduled_hosts=collections.Counter();host_share=limit if city else max(1,limit//(workers*4))
    for r in c.execute(query,args):
        h=(urlsplit(r['url']).hostname or '').removeprefix('www.')
        # A shared discovery directory must not occupy the entire tail of a
        # batch while other publishers wait. This share resets every batch;
        # skipped candidates remain pending, with no total site/page ceiling.
        if scheduled_hosts[h]>=host_share:continue
        rows.append(dict(r));scheduled_hosts[h]+=1
        if len(rows)>=limit:break
    print(json.dumps({'scheduled_requests':len(rows),'publisher_hosts':len(scheduled_hosts),'maximum_requests_per_host_this_batch':host_share,'files_only':files_only}),flush=True)
    counts=collections.Counter()
    # Keep at most one request active per publisher host, with a cooldown. A slow
    # publisher must not leave every other worker waiting at a wave barrier.
    remaining=collections.deque(rows)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        active={};hosts=set();cooldown={}
        while remaining or active:
            for _ in range(len(remaining)):
                if len(active)>=workers:break
                r=remaining.popleft();h=(urlsplit(r['url']).hostname or '').removeprefix('www.')
                if h in hosts or cooldown.get(h,0)>time.monotonic():remaining.append(r)
                else:hosts.add(h);active[pool.submit(fetch,r)]=h
            if not active:
                time.sleep(.1);continue
            completed,_=wait(active,timeout=.25,return_when=FIRST_COMPLETED)
            for f in completed:
                h=active.pop(f);hosts.remove(h);cooldown[h]=time.monotonic()+.75
                row,result,error=f.result();meta=json.loads(row['meta']);status='fetch_failed'
                if not error:
                    try:status,meta=process(c,row,result)
                    except Exception as exc:status='processing_failed';error=type(exc).__name__+': '+str(exc)
                c.execute('UPDATE frontier SET state=?,attempts=attempts+1,path=?,sha256=?,media=?,final_url=?,error=?,checked_at=?,meta=? WHERE city=? AND url=?',
                    (status,result.get('path'),result.get('sha256'),result.get('media'),result.get('final_url'),error,now(),json.dumps(meta,ensure_ascii=False),row['city'],row['url']))
                c.execute('INSERT INTO receipts(city,url,status,at,payload) VALUES(?,?,?,?,?)',(row['city'],row['url'],status,now(),json.dumps({'result':result,'error':error},ensure_ascii=False)))
                c.commit();counts[status]+=1
                print(json.dumps({'city':row['city'],'url':row['url'],'status':status,'error':error,'batch_done':sum(counts.values())},ensure_ascii=False),flush=True)
    print(json.dumps({'batch_complete':True,'counts':counts,'pending':c.execute("select count(*) from frontier where state IN ('pending','delta_pending')").fetchone()[0]}),flush=True);c.close()

def ingest(city=None,limit=50,source_keys=None):
    # A reviewed small cohort can be ingested while the broader ready queue
    # remains large. Bind both municipality and URL; the same URL can occur
    # under more than one municipality's publication context.
    if source_keys is not None:
        source_keys=list(dict.fromkeys(tuple(key) for key in source_keys))
        if not source_keys or len(source_keys)>400 or any(len(key)!=2 or not all(isinstance(v,str) and v for v in key) for key in source_keys):
            raise ValueError('Expected 1 to 400 explicit municipality/URL pairs')
    c=state_db();db=connect();condition="state='ready'";args=[]
    if city:condition+=' AND city=?';args.append(city)
    if source_keys is not None:
        condition+=' AND ('+' OR '.join('(city=? AND url=?)' for _ in source_keys)+')'
        args.extend(value for key in source_keys for value in key)
    rows=list(c.execute('SELECT * FROM frontier WHERE '+condition+' ORDER BY CASE kind WHEN \'file\' THEN 0 ELSE 1 END,url LIMIT ?',(*args,limit)))
    counts=collections.Counter()
    db.execute('''CREATE TABLE IF NOT EXISTS collection_2020_sources(document_id TEXT,municipality TEXT,url TEXT,scope_status TEXT,catalog_years_json TEXT,evidence_json TEXT,PRIMARY KEY(document_id,municipality,url))''');db.commit()
    for r in rows:
        m=json.loads(r['meta']);path=Path(r['path']);sha=digest(path)
        if sha!=r['sha256']:raise ValueError('Saved response changed: '+str(path))
        invalid='empty_response' if path.stat().st_size==0 else 'access_gate' if m.get('source_capture_type')=='official_web_page' and m.get('publisher_title','').strip().casefold()=='account suspended' else None
        if invalid:
            c.execute('UPDATE frontier SET state=? WHERE city=? AND url=?',(invalid,r['city'],r['url']));c.commit();counts[invalid]+=1
            print(json.dumps({'city':r['city'],'status':invalid,'source_path':str(path),'reason':'No municipal content delivered; original response retained.'}),flush=True)
            continue
        media=m['actual_media'];ext=m['actual_extension'];existing=db.execute('select id,retrieval_status from documents where sha256=?',(sha,)).fetchone()
        if existing and existing['retrieval_status'] in ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli'):
            c.execute("update frontier set state='protected_not_imported' where city=? and url=?",(r['city'],r['url']));c.commit();continue
        m.update(source_url=r['url'],source_urls=[r['url']],final_url=r['final_url'],retrieved_at=r['checked_at'],acquisition_collection='expansion_2020',text_validation='validation_not_run')
        if existing:did=existing['id'];added=False
        else:
            title=m.get('publisher_title') or m.get('catalog_title') or m.get('publisher_link_text') or Path(unquote(urlsplit(r['url']).path)).stem or 'source'
            title=re.sub(r'[\x00-\x1f/\\:*?"<>|]','-',title).strip('. ')[:65] or 'source'
            original=store_file(path,r['city'],m,sha,ext,name_hint=title+ext);did='doc-'+sha[:20]
            # Plain-text documents use the ordinary strict reader below. A
            # lossy decode would silently invent replacement characters and
            # present unreadable bytes as indexed source text.
            if media.startswith('image/') or m.get('source_capture_type')=='facebook_public_metadata':
                text='\n'.join(dict.fromkeys(v for v in [m.get('publisher_title',''),m.get('public_caption','')] if v)) if m.get('source_capture_type')=='facebook_public_metadata' else ''
                retrieval='public_metadata_excerpt' if m.get('source_capture_type')=='facebook_public_metadata' else 'native_text_indexed' if text.strip() else 'image_only_needs_text'
                db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?)',(did,r['city'],str(original),sha,1,int(bool(text.strip())),len(text),retrieval,'validation_not_run','catalog_only_not_source_validated',json.dumps(m,ensure_ascii=False)))
                db.execute('INSERT INTO document_formats VALUES(?,?,?)',(did,media,ext));db.execute('INSERT INTO pages VALUES(?,?,?)',(did,1,text))
                if text.strip():
                    from corpus import search_text
                    db.execute('INSERT INTO page_search VALUES(?,?,?)',(did,1,search_text(text)))
                added=True
            else:did,added=index_document(db,did,original,r['city'],sha,m,media)
        db.execute('INSERT OR IGNORE INTO source_urls VALUES(?,?,?)',(r['url'],did,json.dumps(m,ensure_ascii=False)))
        provenance_kind='public_facebook_capture_2020' if m.get('source_capture_type','').startswith('facebook_') else 'official_download_2020'
        db.execute('INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)',(did,provenance_kind,r['url'],json.dumps(m,ensure_ascii=False)))
        if m.get('local_source_path'):
            db.execute('INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)',(did,'local_file',m['local_source_path'],json.dumps(m,ensure_ascii=False)))
        db.execute('INSERT OR IGNORE INTO collection_2020_sources VALUES(?,?,?,?,?,?)',(did,r['city'],r['url'],m['scope_status'],json.dumps(m.get('catalog_year_strings',[])),json.dumps({'date_evidence':m.get('date_evidence'),'discovery_page':m.get('discovery_page'),'validation':'not_run'},ensure_ascii=False)))
        db.commit()
        c.execute("UPDATE frontier SET state=?,document_id=? WHERE city=? AND url=?",('imported_new' if added else 'duplicate_bytes',did,r['city'],r['url']));c.commit();counts['new' if added else 'duplicate']+=1
        r2=db.execute('select pages,text_pages,retrieval_status from documents where id=?',(did,)).fetchone();sample=db.execute('select raw_text from pages where document_id=? order by page limit 1',(did,)).fetchone()
        print(json.dumps({'document':did,'city':r['city'],'added':added,'status':r2['retrieval_status'],'pages':r2['pages'],'text_pages':r2['text_pages'],'raw_excerpt':sample[0][:140] if sample else '', 'scope_status':m['scope_status']},ensure_ascii=False),flush=True)
    db.close();c.close();print(json.dumps({'ingest_complete':True,'counts':counts}),flush=True)

def status():
    c=state_db();r={'at':now(),'frontier':dict(c.execute('select state,count(*) from frontier group by state')),'cities':[{**dict(row),'states':dict(c.execute('select state,count(*) from frontier where city=? group by state',(row['city'],)))} for row in c.execute('select city,site from authorities')],'social':dict(c.execute('select status,count(*) from social group by status')),'coverage_complete':False}
    dump(OUT/'status.json',r);print(json.dumps({'frontier':r['frontier'],'cities':len(r['cities']),'social':r['social']}));c.close()

def recheck_known():
    # A URL may be reused for a revised document. Revisit baseline originals
    # once in this expansion; byte identity, not the URL, decides the delta.
    baseline=json.loads((OUT/'before.json').read_text())['documents']
    c=state_db();db=connect();queued=0;linked=0
    for row in list(c.execute("SELECT * FROM frontier WHERE state='already_local'")):
        document=db.execute('SELECT retrieval_status FROM documents WHERE id=?',(row['document_id'],)).fetchone()
        if not document or document['retrieval_status'] in ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli'):continue
        m=json.loads(row['meta']);ys,status,clue=scope(m,row['url'])
        db.execute('INSERT OR IGNORE INTO collection_2020_sources VALUES(?,?,?,?,?,?)',(row['document_id'],row['city'],row['url'],status,json.dumps(ys),json.dumps({'date_evidence':clue,'discovery_page':m.get('discovery_page'),'validation':'not_run','reuse':'known_source_url'},ensure_ascii=False)));linked+=1
        if row['document_id'] in baseline and not m.get('delta_check_2020'):
            m.update(delta_check_2020=True,previous_document_id=row['document_id'],previous_sha256=baseline[row['document_id']])
            c.execute("UPDATE frontier SET state='delta_pending',meta=? WHERE city=? AND url=?",(json.dumps(m,ensure_ascii=False),row['city'],row['url']));queued+=1
    db.commit();c.commit();db.close();c.close();print(json.dumps({'baseline_urls_queued_for_delta_check':queued,'known_source_relations_registered':linked}))

def requeue_older_hints():
    """Do not let an unvalidated year mention permanently hide an attachment."""
    c=state_db();count=0
    for row in list(c.execute("SELECT * FROM frontier WHERE state='before_2020_pointer'")):
        metadata=json.loads(row['meta'])
        metadata.update(initial_scope_action='before_2020_pointer',older_year_hint_requires_source_review=True)
        c.execute("UPDATE frontier SET state='pending',priority=70,meta=? WHERE city=? AND url=?",
                  (json.dumps(metadata,ensure_ascii=False),row['city'],row['url']))
        count+=1
    c.commit();c.close();print(json.dumps({'older_clue_links_restored_to_download_queue':count,
        'limit':'Publication dates remain unvalidated. Earlier-than-2020 clues do not establish eligibility.'}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['init','inventory','crawl','ingest','status','seed','recheck-known','requeue-older-hints']);p.add_argument('--city');p.add_argument('--site');p.add_argument('--evidence');p.add_argument('--catalog');p.add_argument('--limit',type=int,default=100);p.add_argument('--workers',type=int,default=4);p.add_argument('--files-only',action='store_true',help='Crawl only queued file attachments, leaving page and image leads pending');a=p.parse_args()
    if a.files_only and a.action!='crawl':p.error('--files-only applies only to crawl')
    with task_lock():
        if a.action=='init':init()
        elif a.action=='inventory':inventory()
        elif a.action=='crawl':crawl(a.city,a.limit,a.workers,a.files_only)
        elif a.action=='ingest':ingest(a.city,a.limit)
        elif a.action=='seed':seed(a.city,a.site,a.evidence,a.catalog)
        elif a.action=='recheck-known':recheck_known()
        elif a.action=='requeue-older-hints':requeue_older_hints()
        else:status()
