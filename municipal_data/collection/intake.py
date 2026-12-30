"""Bounded public downloads. Each observation is retained even when the URL is reused."""
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
import errno
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
import ipaddress
import mmap
import tempfile
import json
from pathlib import Path
import re
import shutil
import socket
import ssl
import sys
from urllib.error import URLError
import time
from urllib.parse import parse_qsl, unquote, urljoin, urldefrag, urlsplit
from urllib.request import build_opener, Request, HTTPRedirectHandler, HTTPSHandler
from urllib.error import HTTPError

import ledger as L
import delegated_storage as storage
from bs4 import BeautifulSoup
from collect_2020 import DOWNLOAD_DISK_RESERVE, UA
from document_links_2020 import extract, public_pointer
from bootstrap import survey_tools

MAX_BODY = L.NORMAL_BYTES
DAY = 86400
XML_MEDIA = ('text/xml','application/xml')
INDEX_MEDIA = ('text/html','application/xhtml+xml',*XML_MEDIA)

def check_public(url, hosts):
    L.require(L.allowed(url,hosts),'URL requires a checked official host and a public GET route')
    target = urlsplit(url)
    infos = socket.getaddrinfo(target.hostname,target.port or 443, type=socket.SOCK_STREAM)
    L.require(infos and all(ipaddress.ip_address(a[4][0]).is_global for a in infos),
              'Destination is not a public Internet address')
    return list(dict.fromkeys(a[4][0] for a in infos))

def reachable(url,hosts):
    """A short TCP check only. No HTTP request, redirects, cookies or credentials."""
    target=urlsplit(url)
    if target.scheme!='https' or target.netloc!=target.hostname:
        return False
    try:
        addresses=check_public(url,hosts)
    except (OSError,ValueError):
        return False
    for ip in addresses[:4]:
        L.running()
        try:
            with socket.create_connection((ip,443),timeout=3):
                return True
        except OSError:
            continue
    return False


def read_body(response,kind,size):
    # No large in-memory copies per parallel download. Verify the actual PDF
    # signature before allowing any attachment to exceed the ordinary cap.
    cap=L.PDF_BYTES if kind=='file' else MAX_BODY
    L.require(0<=size<=cap,f'Response exceeds {cap:,} byte limit')
    started=time.monotonic()
    count=0
    with tempfile.SpooledTemporaryFile(max_size=8_000_000,dir=L.STATE) as spool:
        checked=False
        while part:=response.read(256*1024):
            L.running()
            count+=len(part)
            L.require(count<=cap and (not size or count<=size),'Response exceeds advertised size or download limit')
            spool.write(part)
            if not checked and max(size,count)>MAX_BODY and count>=5:
                spool.seek(0)
                L.require(spool.read(5)==b'%PDF-','Only PDF attachments can exceed the normal size limit')
                spool.seek(count)
                L.require(shutil.disk_usage(L.STATE).free>=DOWNLOAD_DISK_RESERVE+2*(size or cap),'Archive disk reserve reached')
                checked=True
            L.require(time.monotonic()-started<(360 if kind=='file' else 100),'Response time limit')
        L.require(count and (not size or count==size),'Empty or truncated response')
        if count>MAX_BODY:
            spool.rollover()
            spool.flush()
            return mmap.mmap(spool.fileno(),0,access=mmap.ACCESS_READ)
        spool.seek(0)
        return spool.read()


def publisher_open(request, guard, row, hosts, hops):
    """Retry only a missing issuer on a direct municipal GET, with OS verification."""
    try:
        return build_opener(guard).open(request,timeout=22),False
    except URLError as exc:
        if (sys.platform!='darwin' or not isinstance(exc.reason,ssl.SSLCertVerificationError)
                or getattr(exc.reason,'verify_code',None)!=20 or hops or request.type!='https'
                or request.get_method()!='GET' or row['kind'] not in ('file','register')
                or row.get('direct_storage') or 'shortlisted' in row):
            raise
        try:
            import truststore
        except ImportError:
            raise exc from None
        # The first handshake failed before any HTTP request was sent. macOS
        # can build a missing intermediate chain to a trusted system root.
        L.running()
        check_public(request.full_url,hosts)
        context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        return build_opener(guard,HTTPSHandler(context=context)).open(request,timeout=22),True


def fetch(row, hosts, *, before_redirect=None):
    hops=[]
    binding=None
    class Guard(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            nonlocal binding
            L.running()
            L.require(not ('shortlisted' in row or row.get('publisher_member')) or
                      urlsplit(newurl).netloc==urlsplit(row['url']).netloc,
                      'External document redirected to a different host.')
            L.require(row['kind']!='table','Review the changed table endpoint')
            L.require(code in (301,302,303,307,308) and len(hops)<self.max_redirections
                      and not (req.type=='https' and urlsplit(newurl).scheme!='https')
                      and '@' not in urlsplit(newurl).netloc,'Unsafe redirect')
            hop=dict(status=code,target=storage.public(newurl),target_sha256=storage.digest(newurl))
            if row['kind']=='file' and (binding or 'direct_storage' in row or L.domain(newurl)!=L.domain(row['url'])):
                # Never grant the storage host to the crawler or use an ordinary host
                # permission as proof that it serves this publisher's documents.
                with closing(L.ledger('ro')) as ledger:
                    binding,hop['authorization']=storage.authorize(ledger,row,newurl,code,first=not hops)
                check_public(newurl,[L.domain(newurl)])
            else:
                check_public(newurl,hosts)
            hops.append(hop)
            if before_redirect:
                before_redirect(newurl)
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    check_public(row['url'],hosts)
    headers = {'User-Agent':UA,'Accept-Encoding':'identity'}
    if row['etag']:
        headers['If-None-Match'] = row['etag']
    if row['modified']:
        headers['If-Modified-Since'] = row['modified']
    url = L.request_url(row['url'])
    body = None
    if row['kind']=='table':
        from registers import request_data
        proof = json.loads(row['proof'])
        url = proof['endpoint']
        check_public(url,hosts)
        L.require(urlsplit(url).scheme=='https' and urlsplit(url).netloc==urlsplit(row['url']).netloc
                  and urlsplit(url).path.endswith('/GetTables'),'Unknown table reader')
        body = request_data(proof)
        headers['Content-Type']='application/json;charset=UTF-8'
        headers['Referer']=urldefrag(row['url']).url
    request = Request(url,headers=headers,data=body)
    try:
        response,system_trust = publisher_open(request,Guard,row,hosts,hops)
    except HTTPError as exc:
        # Keep the status and headers, release the rejected response immediately.
        exc.close()
        if exc.code==304 and row['sha']:
            return None
        if exc.code==403 and not hops:
            exc.publisher_failure='HTTP 403'
        raise
    except URLError as exc:
        if not hops and isinstance(exc.reason,ssl.SSLCertVerificationError):
            exc.publisher_failure='TLS certificate'
        # Only retry a protocol handshake failure, never an invalid certificate,
        # redirect, delegated storage request, API call or external shortlist.
        if (row.get('direct_storage') or 'shortlisted' in row or binding
                or not isinstance(exc.reason,ssl.SSLError) or isinstance(exc.reason,ssl.SSLCertVerificationError)
                or getattr(exc.reason,'reason',None)!='SSLV3_ALERT_HANDSHAKE_FAILURE'):
            raise
        # Throttle repeated failures of the original publisher route, without
        # assigning a redirect target's failure to an unrelated host.
        if all(urlsplit(h['target']).hostname==urlsplit(row['url']).hostname for h in hops):
            exc.publisher_failure='TLS handshake'
        if not row.get('municipal_discovery') or hops:
            raise
        import public_navigation
        try:
            return public_navigation.exact_get(row['url'],hosts,row['kind'],navigation=row['kind']=='register')
        except public_navigation.TransportFailure as failed:
            failed.publisher_failure='TLS handshake'
            raise
    with response:
        L.require(response.status==200,'Expected a complete HTTP 200 response')
        if row.get('exploring') or row['kind']=='register' and row.get('municipal_discovery'):
            # Even an ordinary-looking page can resolve to a download. Inspect
            # headers before reading the body, including after redirects.
            L.require(response.headers.get_content_type() in INDEX_MEDIA
                      and response.headers.get_content_disposition()!='attachment',
                      'Skipped a non-index response during links-only exploration or discovery.')
        size = int(response.headers.get('Content-Length',0))
        final=response.geturl()
        extra={}
        if binding:
            L.require(hops[-1]['target_sha256']==storage.digest(final),'Redirect target changed')
            final=storage.public(final)
            extra=dict(redirects=hops,listing=binding)
        elif hops:
            extra=dict(redirects=hops)
        if system_trust:
            extra['tls_verification']='macOS system trust'
        return read_body(response,row['kind'],size),dict(final_url=final,media=response.headers.get_content_type(),**extra,
                  etag=response.headers.get('ETag'),modified=response.headers.get('Last-Modified'),
                  http_status=200,request_url=row['url'],authentication='none')

def calendar_cell(text):
    """A bare number may be a row ID. Free text may refer to a different period."""
    value=text.strip().replace('/','-').replace('.','-')
    if not re.fullmatch(r'(?:[0-9]{1,2}-[0-9]{1,2}-[0-9]{4}|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2})',value):
        return False
    for fmt in ('%Y-%m-%d','%d-%m-%Y','%m-%d-%Y'):
        try:
            datetime.strptime(value,fmt)
            return True
        except ValueError:
            pass
    return False

def row_context(container):
    # A sibling attachment's caption can refer to another edition.
    cells=[] if container.find('table') else [
        t.strip() for t in container.strings if t.strip() and not t.find_parent('a')]
    return (' '.join(t for t in cells if calendar_cell(t)),
            cells[0] if len(cells)==1 else '')

@lru_cache(maxsize=32)
def listing_years(path,digest,base,modified):
    """Index a checked HTML capture once, keeping only unambiguous row years."""
    raw=path.read_bytes()
    if L.sha(raw)!=digest:
        return {}
    soup=BeautifulSoup(raw,'html.parser')
    root=soup.find('base',href=True)
    if root:
        base=urljoin(base,root['href'])
    years={}
    contexts={}
    tools=survey_tools()
    for anchor in soup.find_all('a',href=True):
        href=anchor['href'].strip()
        if not href or href.startswith('#'):
            continue
        url=L.request_url(urldefrag(urljoin(base,href)).url)
        row=anchor.find_parent('tr')
        if row is None:
            years[url]=None
            continue
        if id(row) not in contexts:
            contexts[id(row)]=set(tools.YEARS.findall(row_context(row)[0]))
        dates=contexts[id(row)]
        labels=[anchor.get_text(' ',strip=True),anchor.get('aria-label',''),anchor.get('title','')]
        for icon in anchor.find_all('img'):
            labels.extend([icon.get('alt',''),icon.get('aria-label','')])
        if len(dates)!=1 or not dates.issuperset(tools.YEARS.findall(' '.join(labels))):
            years[url]=None
            continue
        year=next(iter(dates))
        years[url]=year if years.get(url,year)==year else None
    return years

def saved_listing_year(db,city,url):
    """An older undated queue entry can appear in several current listings."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='publication_members'").fetchone():
        return None
    years=set()
    for spelling in L.url_spellings(url):
        for digest,base,kind in db.execute("""SELECT DISTINCT m.capture,m.base,s.kind
                FROM publication_members m JOIN sources s ON s.id=m.register
                AND s.city=m.city AND s.sha=m.capture WHERE m.city=? AND m.url=?""",(city,spelling)):
            if kind!='register' or not re.fullmatch('[0-9a-f]{64}',digest or ''):
                return None
            path=L.STATE/'objects'/digest[:2]/(digest+'.response')
            try:
                indexed=listing_years(path,digest,base,path.stat().st_mtime_ns)
                year=indexed.get(L.request_url(url))
            except (OSError,ValueError,RecursionError):
                return None
            if not year:
                return None
            years.add(int(year))
    return years.pop() if len(years)==1 else None

def register_kind(row,receipt):
    if row['kind']=='register' and receipt.get('media') in XML_MEDIA:
        return 'sitemap'
    return row['kind']


def sitemap_entries(raw,include_pages):
    """Accept only direct locations from a sitemap, never embedded image or video URLs."""
    from xml.etree import ElementTree
    from document_links_2020 import DOCUMENT_SUFFIXES
    L.require(len(raw)<=8_000_000 and b'\0' not in raw and b'<!DOCTYPE' not in raw.upper(),
              'Oversize or unsafe XML sitemap.')
    try:
        root=ElementTree.fromstring(raw.decode('utf-8-sig'))
    except (UnicodeError,ElementTree.ParseError) as exc:
        raise ValueError('Invalid XML sitemap.') from exc
    ns='{http://www.sitemaps.org/schemas/sitemap/0.9}' if root.tag.startswith('{') else ''
    index=root.tag==ns+'sitemapindex'
    L.require((index or root.tag==ns+'urlset') and len(root)<=50000,'Expected a bounded XML sitemap.')
    for entry in root.iterfind(ns+('sitemap' if index else 'url')):
        loc=entry.findall(ns+'loc')
        if len(loc)!=1 or len(loc[0]):
            continue
        url=(loc[0].text or '').strip()
        if not public_pointer(url):
            continue
        if not index and (Path(unquote(urlsplit(url).path)).suffix.lower() in DOCUMENT_SUFFIXES
                          or L.document_link(dict(route_kind='page',resolved_url=url))):
            yield 'file',url,'',{'literal_value':url}
        elif include_pages:
            yield 'sitemap' if index else 'page',url,'',{'literal_value':url}


def entries(raw, row, final_url, hosts, *, include_pages=False, publication_rows=None):
    """API field paths are configured per register. Never guess hidden requests or follow scripts."""
    if row['kind']=='sitemap':
        yield from sitemap_entries(raw,include_pages)
        return
    if row['kind']=='table':
        from registers import table_entries
        yield from table_entries(json.loads(raw),urldefrag(row['url']).url)
        return
    if row['kind']=='json':
        field = json.loads(row['proof'])['field']
        def follow(value, parts):
            if not parts:
                if isinstance(value,str) and value.strip():
                    yield value
            elif parts[0]=='*' and isinstance(value,list):
                for child in value:
                    yield from follow(child,parts[1:])
            elif isinstance(value,dict) and parts[0] in value:
                yield from follow(value[parts[0]],parts[1:])
        for value in follow(json.loads(raw),field.split('.')):
            yield 'file',urljoin(final_url,value),'',{'field':field,'literal_value':value}
        return
    parsed = extract(raw,final_url,hosts)
    soup = BeautifulSoup(raw,'html.parser')
    labels = {}
    containers = {}
    for anchor in soup.find_all('a',href=True):
        key=anchor['href']
        icon=anchor.find('img')
        label=anchor.get('aria-label') or (icon and (icon.get('alt') or icon.get('aria-label'))) or ''
        labels[key]=label if labels.get(key,label)==label else ''
        if publication_rows is not None:
            # Use only the exact physical row. A shared URL in different rows
            # cannot borrow the first date, even when the anchor text is identical.
            container=anchor.find_parent('tr')
            containers[key]=container if containers.get(key,container) is container else None
    if publication_rows is not None:
        context={}
        for key,container in containers.items():
            if container is None:
                continue
            if id(container) not in context:
                context[id(container)]=row_context(container)
            publication_rows[key]=context[id(container)]
    for link in parsed['items']:
        if L.document_link(link):
            # A date on an accessible icon is a discovery clue, never a verified date.
            label=link['publisher_link_text'] or labels.get(link['decoded_value'],'')
            yield 'file',link['resolved_url'],label,link
    # Keep bounded pagination and embedded viewers as candidates for a checked source.
    for tag in soup.select('a[rel~=next][href],iframe[src]'):
        value = tag.get('href') or tag.get('src')
        target = urljoin(parsed['base_url'],value)
        if public_pointer(target) and not re.search(r'\.pdf($|\?)',target,re.I):
            yield 'register',target,tag.get_text(' ',strip=True),{'tag':tag.name,'literal_value':value}

def register(db, row, raw, receipt, hosts):
    import meetings
    meetings.init(db)
    tools = survey_tools()
    new = seen = 0
    rows={}
    source_kind=register_kind(row,receipt)
    with closing(L.connect(L.ARCHIVE,'ro')) as archive:
        for kind,url,label,proof in entries(raw,dict(row,kind=source_kind),receipt['final_url'],hosts,publication_rows=rows):
            url = urldefrag(url).url
            if not public_pointer(url):
                continue
            if source_kind=='sitemap' and (not L.allowed(url,hosts) or L.domain(url)!=L.domain(receipt['final_url'])):
                continue
            if seen % 100 == 0:
                L.running()
            seen += 1
            if seen>60000:
                raise ValueError('Large register. Split the publisher year filters before retrying.')
            hints = tools.register_types(label,url) or json.loads(row['hints'])
            # Keep the survey's year clues separate from verified document metadata.
            years = tools.YEARS.findall(label) or tools.url_year_cues(url)
            if not years and proof.get('attribute')=='href':
                dates,cell=rows.get(proof['decoded_value'],('',''))
                years=tools.YEARS.findall(dates)
                # A lone numeric row could be an ID. Use it only when the
                # actual attachment name independently repeats that year.
                if tools.YEARS.fullmatch(cell) and cell in Path(unquote(urlsplit(url).path)).stem:
                    years=[cell]
            if kind=='file' and receipt.get('sha256'):
                db.execute('INSERT OR IGNORE INTO publication_members VALUES(?,?,?,?,?,?)',
                           (row['city'],url,row['id'],receipt['sha256'],receipt['final_url'],label[:480]))
            # Recheck known attachments later. A changed response at one URL is a new edition.
            prior = archive.execute('SELECT document_id FROM source_urls WHERE url=?',(url,)).fetchone()
            local = db.execute('SELECT 1 FROM links WHERE city=? AND url=?',(row['city'],url)).fetchone()
            ident = L.add_source(db,row['city'],kind,url,label,hints,years,'register',
                   {'parent':row['id'],'receipt':receipt,'pointer':proof,'run':L.run_id.get()},hosts,
                   'check' if kind=='register' else None)
            if ident:
                new += 1
                if prior or local:
                    db.execute('UPDATE sources SET due=? WHERE id=?',(time.time()+14*DAY,ident))
    if source_kind=='sitemap':
        L.event(db,'source',row['id'],'sitemap_indexed',dict(sha256=receipt['sha256'],found=seen,added=new))
    if not seen and not row.get('exploring') and source_kind!='sitemap':
        L.problem(db,row['city'],'source',row['id'],'Register',
                  'No file links found. Check row pagination, frame, language, public API or a changed publisher layout.')
    return {'found':seen,'added':new}

def html_attachment(row, raw, receipt):
    if row['kind']!='file':
        return False
    if re.search(br'<(?:!doctype\s+html|html)\b',raw[:700],re.I):
        return True
    # A server can mislabel a real PDF's content type.
    return receipt['media'] in ('text/html','application/xhtml+xml') and b'%PDF-' not in raw[:1024]


def request_form(row, raw, receipt):
    """Identify a document-specific request form from the redirect and DOM.

    A generic contact form, error-page title, or URL keyword is insufficient.
    """
    if not html_attachment(row,raw,receipt) or len(raw)>5_000_000:
        return False
    requested=L.request_url(row['url'])
    final=receipt['final_url']
    if L.request_url(final)==requested:
        return False
    fields={name for name,value in parse_qsl(urlsplit(final).query)
            if L.request_url(value)==requested}
    if not fields:
        return False
    soup=BeautifulSoup(raw,'html.parser')
    for form in soup.find_all('form'):
        if form.get('method','get').lower()!='post':
            continue
        hidden=form.find_all('input',attrs={'type':'hidden'})
        # Names can be nested in a form library's field container.
        binds=any(L.request_url(h.get('value',''))==requested or
                  fields.intersection(re.findall(r'[^\[\]]+',h.get('name','')))
                  for h in hidden)
        requires_contact=any(t.get('type','').lower() in ('email','tel')
                             and t.has_attr('required') for t in form.find_all('input'))
        if binds and requires_contact:
            return True
    return False


def record_unavailable(db,row,receipt,now,*,historical=False):
    reason='Attachment redirected to a document request form requiring contact details.'
    # Retain evidence separately. Retry the publisher at the normal document
    # interval. Refresh mode must respect the backoff for unavailable files.
    status='failed' if row.get('shortlisted') else 'check' if row.get('publisher_member') else 'ready'
    db.execute("""UPDATE sources SET status=?,last=?,due=?,attempts=max(1,attempts)
                  WHERE id=?""",(status,now,now+30*DAY,row['id']))
    outcome=dict(unavailable=reason)
    L.event(db,'source',row['id'],'checked',dict(receipt=receipt,outcome=outcome,
                                               historical=historical))
    if not db.execute("""SELECT 1 FROM issues WHERE entity='source' AND ref=?
                         AND category='Delivery' AND message=? AND resolved IS NULL""",(row['id'],reason)).fetchone():
        L.problem(db,row['city'],'source',row['id'],'Delivery',reason)
    return outcome


def legacy_request_forms(db):
    """Find old attachment captures that are provably request forms.

    Only the current, hash-bound source capture is eligible for reconciliation.
    """
    rows=db.execute(f"""SELECT s.*,i.id AS item_id,i.path AS item_path,l.proof AS link_proof
        FROM sources s JOIN links l ON l.city=s.city AND l.url=s.url
        JOIN items i ON i.id=l.item AND i.sha=s.sha
        WHERE s.kind='file' AND s.status='ready' AND s.last IS NOT NULL
        AND {L.attachment_page('i')} ORDER BY s.id""").fetchall()
    for found in rows:
        row=dict(found)
        try:
            receipt=json.loads(row['link_proof'])['capture']
            if (receipt['sha256']!=row['sha'] or receipt['request_url']!=row['url']
                    or receipt['http_status']!=200 or receipt['authentication']!='none'
                    or Path(receipt['path']).resolve()!=Path(row['item_path']).resolve()):
                continue
            raw=L.original(dict(path=row['item_path'],sha=row['sha'])).read_bytes()
            if request_form(row,raw,receipt):
                yield row,receipt
        except (OSError,ValueError,TypeError,KeyError):
            continue


def reconcile_request_forms(db, *, only_deferred=False):
    """Keep legacy receipts and repair the source's current download state."""
    candidates=[(row,receipt) for row,receipt in legacy_request_forms(db)
                if not only_deferred or row['due']>time.time()]
    total=0
    with L.worker_write(db):
        for row,receipt in candidates:
            # Do not overwrite newer publisher responses or operator changes.
            changed=db.execute("""UPDATE sources SET sha=NULL,etag=NULL,modified=NULL
                WHERE id=? AND sha=? AND last=? AND due=? AND status='ready'""",
                (row['id'],row['sha'],row['last'],row['due'])).rowcount
            if changed:
                record_unavailable(db,row,receipt,row['last'],historical=True)
                total+=1
    return total


def unavailable_source(db,ident):
    row=db.execute("""SELECT json_extract(info,'$.outcome.unavailable') FROM events
        WHERE entity='source' AND ref=? AND action IN ('checked','unchanged') ORDER BY id DESC LIMIT 1""",(ident,)).fetchone()
    return row and row[0]


def delivery(db,row,raw,receipt):
    h = receipt['sha256']
    city = row['city']
    source = dict(municipality=city,url=row['url'],title_hint=row['title'],family_cues=json.loads(row['hints']),
                  year_cues=json.loads(row['years']),capture=receipt,source=row['id'],run=L.run_id.get())
    existing = db.execute('SELECT id,city FROM items WHERE sha=?',(h,)).fetchone()
    if existing:
        if row.get('shortlisted') or row.get('publisher_member'):
            # A second search hit is not evidence of a second publisher. Attaching
            # it to links would also invalidate an already sealed review packet.
            # record_response retains this URL's own transfer and source proof.
            return dict(same_bytes=existing[0])
        db.execute('INSERT OR IGNORE INTO links VALUES(?,?,?,?)',(existing[0],city,row['url'],L.encode(source)))
        L.event(db,'item',existing[0],'same_bytes',source)
        if city!=existing['city']:
            L.problem(db,city,'source',row['id'],'Attribution','Identical bytes already linked to a different authority')
        return {'same_bytes':existing[0]}
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        hit = arc.execute('SELECT * FROM documents WHERE sha256=?',(h,)).fetchone()
        prior = arc.execute('SELECT document_id FROM source_urls WHERE url=?',(row['url'],)).fetchone()
    stage,step,detail,doc = 'downloaded','process','Retained original',None
    if hit and hit['municipality']==city and hit['retrieval_status']!='sealed_not_opened':
        stage,step,detail,doc = 'stored','done' if hit['text_pages'] or hit['retrieval_status']=='archive_original_only' else 'recover','Existing archive hash',hit['id']
    elif hit or prior or (row['sha'] and row['sha']!=h) or db.execute(
              f'''SELECT 1 FROM links l WHERE l.city=? AND l.url=?
                  AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id=l.item AND {L.attachment_page('i')})''',
              (city,row['url'])).fetchone():
        step,detail = 'inspect','Changed URL edition or existing protected / cross-authority hash. Preserve both bindings.'
    elif html_attachment(row,raw,receipt):
        step,detail = 'inspect','HTML response at an attachment URL. Check for a soft error or viewer.'
    ident = L.insert_item(db,h,receipt['path'],receipt['media'],len(raw),[source],stage,step,'monitor',detail,doc)
    if 'listing' in receipt:
        L.event(db,'item',ident,'storage_capture',dict(link_sha256=storage.digest(source)))
    L.event(db,'item',ident,'attachment_page' if html_attachment(row,raw,receipt) else stage,receipt)
    if step=='inspect':
        L.problem(db,city,'item',ident,'Delivery check',detail)
    return {'item':ident,'step':step}

def shared_capture(db,url):
    """Find the latest actual public PDF transfer, never a chain of cache hits."""
    urls=list(L.url_spellings(url))
    prior=db.execute("""SELECT s.id,s.url,s.sha,s.due,i.id AS item,i.path,i.size,e.info
        FROM sources s LEFT JOIN items i ON i.sha=s.sha AND i.media='application/pdf'
        LEFT JOIN events e ON e.id=(SELECT max(id) FROM events
            WHERE entity='source' AND ref=s.id AND action IN ('checked','failure','unchanged'))
        WHERE s.kind='file' AND s.origin IN ('external_shortlist','publisher_network') AND s.status IN ('check','failed')
          AND s.url IN (SELECT value FROM json_each(?)) AND s.last IS NOT NULL
        ORDER BY s.last DESC,s.id DESC LIMIT 1""",(L.encode(urls),)).fetchone()
    if not prior or not prior['item'] or (prior['due'] or 0)<=time.time() or not prior['info']:
        return
    try:
        saved=json.loads(prior['info'])
        receipt=saved['receipt']
        outcome=saved['outcome']
        host=urlsplit(url).hostname
        if ((outcome.get('item') or outcome.get('same_bytes'))!=prior['item']
                or receipt['request_url']!=prior['url'] or receipt['http_status']!=200
                or receipt['authentication']!='none' or receipt['media']!='application/pdf'
                or receipt['sha256']!=prior['sha'] or receipt['bytes']!=prior['size']
                or not receipt['observed_at'] or not receipt['path'] or 'listing' in receipt):
            return
        for target in [receipt['final_url'],*(hop['target'] for hop in receipt.get('redirects',[]))]:
            parts=urlsplit(target)
            if parts.scheme!='https' or parts.hostname!=host:
                return
        # Verify the actual bytes outside the writer lock. Never expose another
        # municipality's original or its classification through the reference.
        path=L.original(prior)
        if path.stat().st_size!=prior['size'] or Path(receipt['path']).resolve()!=path:
            return
        return dict(reused_source=prior['id'],shared_item=prior['item'],sha256=prior['sha'])
    except (ValueError,TypeError,KeyError,OSError,AttributeError):
        return


def poll(db,row,request=None):
    L.running()
    external='shortlisted' in row and row['shortlisted']
    member=row.get('publisher_member')
    if member:
        import publisher_network
        publisher_network.check_pin(db,row,L.run_id.get())
    if external:
        from web_discovery import public_host
        L.require(row['origin']=='external_shortlist' and row['kind']=='file' and row['status']=='check'
                  and L.run_id.get() and json.loads(row['proof'])['run']==L.run_id.get()
                  and public_host(row['url']) and not row['last'],'Invalid external document selection.')
    if external or member:
        # The scheduler holds the publisher slot through commit. Check here,
        # after acquiring that slot, even when both cities shortlisted at once.
        if not row['last'] and (shared:=shared_capture(db,row['url'])):
            with L.worker_write(db):
                L.event(db,'source',row['id'],'shared_original',dict(shared,run=L.run_id.get()))
            return shared
    else:
        L.require(row['status']=='ready','Source is on hold')
    L.require(shutil.disk_usage(L.STATE).free>=DOWNLOAD_DISK_RESERVE,'Archive disk reserve reached')
    hosts = json.loads(db.execute('SELECT hosts FROM authorities WHERE city=?',(row['city'],)).fetchone()[0])
    from source_registry import request_hosts
    hosts = [L.domain(row['url'])] if external or member else request_hosts(db,row,hosts)
    direct=None
    if row['kind']=='file' and L.domain(row['url']) not in hosts:
        direct=storage.listing(db,row)
        hosts=[L.domain(row['url'])]
        row=dict(row,direct_storage=True)
    archive_page = row['kind'] in ('register','json','table','sitemap')
    # Historic HTML observations supplied validators but never a document.
    # Fetch the original again without a conditional request against that page.
    if row['kind']=='file' and row['sha'] and db.execute(
            f"SELECT 1 FROM items WHERE sha=? AND {L.attachment_page()}",(row['sha'],)).fetchone():
        row=dict(row,sha=None,etag=None,modified=None)
    interval = (2 if archive_page else 30)*DAY
    try:
        response = (request or fetch)(row,hosts)
    except storage.Pending as pending:
        with L.worker_write(db):
            db.execute("UPDATE sources SET status='check' WHERE id=? AND status='ready'",(row['id'],))
            L.event(db,'source',row['id'],'storage_pending',pending.details)
            message='Verify storage for ' if pending.details['listing'] else 'Missing municipal register evidence for '
            L.problem(db,row['city'],'source',row['id'],'Storage destination',message+pending.details['target'])
        return dict(storage_pending=pending.details['target'])
    if (response and row.get('municipal_discovery') and row['kind']=='register'
            and response[1].get('media')=='text/html' and response[1].get('authentication')=='none'):
        import public_navigation
        raw,receipt=response
        try:
            menu=public_navigation.rendered_links(receipt['final_url'],hosts,raw,receipt['media'],receipt.get('address'))
            if menu:
                receipt['rendered_navigation']=menu
        except (OSError,ValueError):
            L.running()
            receipt['navigation_incomplete']=True
    if direct and response is not None:
        receipt=response[1]
        if 'listing' not in receipt:
            receipt.update(listing=direct)
            receipt.setdefault('redirects',[])
    # Fetch outside the writer. A simultaneous identical delivery must see the
    # first committed hash and attach its provenance instead of inserting twice.
    try:
        # Parse the HTML outside the SQLite writer lock.
        form=bool(response and request_form(row,*response))
        if member and response:
            L.require(response[1]['authentication']=='none' and response[1]['http_status']==200
                      and response[1]['request_url']==row['url']
                      and urlsplit(response[1]['final_url']).netloc==urlsplit(row['url']).netloc,
                      'Publisher file did not match the reviewed source.')
        if external:
            L.require(response and response[1]['http_status']==200 and response[1]['authentication']=='none'
                      and response[1]['request_url']==row['url']
                      and urlsplit(response[1]['final_url']).hostname==urlsplit(row['url']).hostname,
                      'Shortlisted link did not deliver a public PDF.')
            if not form:
                L.require(response[1]['media'] not in ('text/html','application/xhtml+xml')
                          and b'%PDF-' in response[0][:1024]
                          and not re.search(br'<(?:!doctype\s+html|html)\b',response[0][:700],re.I),
                          'Shortlisted link did not deliver a public PDF.')
                response[1]['media']='application/pdf'
        with L.worker_write(db):
            result=record_response(db,row,response,hosts,archive_page,interval,form=form)
        if row['kind']=='register' and result.get('added'):
            storage.recover(db,row['city'])
        return result
    finally:
        if response and isinstance(response[0],mmap.mmap):
            response[0].close()

def unindexed_sitemap(db,row,hosts):
    """Reparse a legacy XML register once, including after a conditional HTTP 304."""
    if row['kind']!='register' or not row['sha']:
        return {}
    event=db.execute("""SELECT info FROM events WHERE entity='source' AND ref=?
        AND action='checked' ORDER BY id DESC LIMIT 1""",(row['id'],)).fetchone()
    if not event:
        return {}
    receipt=json.loads(event[0])['receipt']
    if register_kind(row,receipt)!='sitemap' or db.execute("""SELECT 1 FROM events
            WHERE entity='source' AND ref=? AND action='sitemap_indexed'
            AND json_extract(info,'$.sha256')=?""",(row['id'],row['sha'])).fetchone():
        return {}
    path=Path(receipt['path']).resolve()
    L.require(path.is_relative_to(L.STATE.resolve()) and receipt['request_url']==row['url']
              and receipt.get('http_status')==200 and receipt.get('authentication')=='none'
              and L.allowed(receipt['final_url'],hosts) and path.stat().st_size<=8_000_000,
              'Recheck saved sitemap receipt.')
    raw=path.read_bytes()
    L.require(L.sha(raw)==row['sha']==receipt['sha256'],'Recheck saved sitemap bytes.')
    return register(db,row,raw,receipt,hosts)


def record_response(db,row,response,hosts,archive_page,interval,*,form=None):
    now = time.time()
    if response is None:
        recovered=unindexed_sitemap(db,row,hosts)
        db.execute('UPDATE sources SET last=?,due=?,attempts=0 WHERE id=?',(now,now+interval,row['id']))
        L.event(db,'source',row['id'],'unchanged',{'http_status':304})
        if row['sha']:
            db.execute("""UPDATE issues SET resolved=?,resolution='Previous document confirmed unchanged'
                WHERE entity='source' AND ref=? AND category='Delivery' AND resolved IS NULL""",
                (now,row['id']))
        return {'unchanged':True,**recovered}
    raw, receipt = response
    if form is None:
        form=request_form(row,raw,receipt)
    if 'listing' in receipt:
        storage.validate(db,L.get(db,'sources',row['id']),receipt)
    path = L.save_bytes(raw,'.response')
    receipt.update(sha256=path.stem,bytes=len(raw),path=str(path),observed_at=datetime.now(timezone.utc).isoformat())
    if form:
        # On older captures poll cleared the in-memory validators.
        if row['sha'] is None:
            db.execute('UPDATE sources SET sha=NULL,etag=NULL,modified=NULL WHERE id=?',(row['id'],))
        return record_unavailable(db,row,receipt,now)
    attachment=bool(html_attachment(row,raw,receipt))
    if attachment:
        # Keep ambiguous HTML viewers available for inspection. Their response
        # bytes are neither successful downloads nor evidence of a changed PDF.
        receipt['media']='text/html'
        outcome=delivery(db,row,raw,receipt)
        outcome['attachment_page']=True
    else:
        if row['kind']=='file' and receipt['media'] in ('text/html','application/xhtml+xml') and b'%PDF-' in raw[:1024]:
            receipt['media']='application/pdf'
        outcome = {'unchanged':True,'downloaded':True}
    if archive_page and path.stem==row['sha'] and register_kind(row,receipt)=='sitemap':
        outcome.update(unindexed_sitemap(db,row,hosts))
    if not attachment and path.stem!=row['sha']:
        if archive_page:
            if row['kind']=='table':
                receipt['request_sha256']=json.loads(row['proof'])['request_sha256']
            outcome = register(db,row,raw,receipt,hosts)
        else:
            # Only a different digest at this exact publisher URL proves an update.
            prior=row['sha']
            if not prior:
                old=db.execute(f"""SELECT i.sha FROM items i JOIN links l ON l.item=i.id
                    WHERE l.url=? AND l.city=? AND i.city=l.city AND NOT {L.attachment_page('i')}
                    ORDER BY i.id DESC LIMIT 1""",
                    (row['url'],row['city'])).fetchone()
                prior=old and old[0]
            if not prior:
                with closing(L.connect(L.ARCHIVE,'ro')) as arc:
                    old=arc.execute("""SELECT d.sha256 FROM documents d JOIN source_urls u ON u.document_id=d.id
                        WHERE u.url=? AND d.municipality=?""",(row['url'],row['city'])).fetchone()
                prior=old and old[0]
            outcome = delivery(db,row,raw,receipt)
            if prior and prior!=path.stem:
                outcome['updated']=True
            elif prior:
                outcome['known']=True
    if receipt.get('navigation_incomplete'):
        outcome['navigation_incomplete']=True
    db.execute('UPDATE sources SET last=?,due=?,attempts=0,etag=?,modified=?,sha=? WHERE id=?',
               (now,now+interval,receipt.get('etag'),receipt.get('modified'),path.stem,row['id']))
    L.event(db,'source',row['id'],'checked',dict(receipt=receipt,outcome=outcome))
    if not attachment:
        db.execute("""UPDATE issues SET resolved=?,resolution='Publisher delivered a response on retry'
            WHERE entity='source' AND ref=? AND category IN ('Delivery','Storage destination') AND resolved IS NULL""",(now,row['id']))
    L.running()
    return outcome

TRANSIENT_HTTP = {408, 425, 429, 500, 502, 503, 504}


def temporary_failure(exc):
    """Only public reads can use this retry policy."""
    if isinstance(exc,HTTPError):
        return exc.code in TRANSIENT_HTTP
    if isinstance(exc,URLError):
        exc=exc.reason
    if isinstance(exc,ssl.SSLError):
        return False
    return (isinstance(exc,(TimeoutError,ConnectionError,IncompleteRead))
            or isinstance(exc,socket.gaierror) and exc.errno==socket.EAI_AGAIN
            or isinstance(exc,OSError) and exc.errno in
                (errno.ETIMEDOUT,errno.EHOSTUNREACH,errno.ENETUNREACH,errno.ENETDOWN))


def retry_after(exc,now):
    if not isinstance(exc,HTTPError) or exc.code not in TRANSIENT_HTTP:
        return 0
    value=(exc.headers or {}).get('Retry-After','').strip()
    if not value:
        return 0
    try:
        if value.isdecimal():
            return now+float(value) if len(value)<=10 else 0
        return parsedate_to_datetime(value).timestamp()
    except (TypeError,ValueError,OverflowError,OSError):
        return 0


def failure(db,row,exc):
    tries = row['attempts']+1
    code=getattr(exc,'code',None)
    # Official indexes can temporarily serve 404 even for valid downloads.
    # Keep the normal backoff and per-pass deduplication. Never guess a new URL.
    transient=(code==404 and tries==1 and row['kind']=='file' and row['origin']=='register'
               and not row['sha'])
    status = 'failed' if tries>=3 or code in (401,403,404,410) and not transient else 'ready'
    if row.get('publisher_member') and status=='ready':
        status='check'
    if 'shortlisted' in row and row['shortlisted']:
        status='failed'
    now=time.time()
    due=max(now+min(7*DAY,1800*4**(tries-1)),retry_after(exc,now))
    db.execute('UPDATE sources SET status=?,attempts=?,last=?,due=? WHERE id=?',
               (status,tries,now,due,row['id']))
    L.event(db,'source',row['id'],'failure',{'error':str(exc),'attempt':tries,
                                           'http_status':code})
    if not db.execute("SELECT 1 FROM issues WHERE entity='source' AND ref=? AND category='Delivery' AND resolved IS NULL",
                      (row['id'],)).fetchone():
        L.problem(db,row['city'],'source',row['id'],'Delivery',exc)

