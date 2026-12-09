"""Public-source acquisition and Brave search. No website writes or model calls.

Fetched records are source observations, not accepted municipal findings. Source
bytes, publisher and discovery provider remain separate throughout ingestion.
"""
import argparse
import csv
import datetime as dt
import getpass
import hashlib
import io
import json
import os
import pathlib
import sqlite3
import stat
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
GRAPH = ROOT.parent / 'municipal_corpus_research/data/research.sqlite3'
KEY = pathlib.Path.home() / '.config/municipal-research/brave.key'
CKAN = 'https://data.gov.il/api/3/action/'

def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str)+'\n')

def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def now(): return dt.datetime.now(dt.timezone.utc).isoformat()

def db(path=GRAPH):
    c=sqlite3.connect(path,timeout=120); c.row_factory=sqlite3.Row
    c.executescript('''
    CREATE TABLE IF NOT EXISTS integration_sources(
      id TEXT PRIMARY KEY, category TEXT NOT NULL, publisher TEXT NOT NULL,
      source_url TEXT NOT NULL, discovery_provider TEXT NOT NULL,
      retrieved_at TEXT NOT NULL, source_date TEXT, path TEXT, sha256 TEXT,
      status TEXT NOT NULL, details_json TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS integration_records(
      source_id TEXT NOT NULL, member TEXT NOT NULL, row_number INTEGER NOT NULL,
      payload_json TEXT NOT NULL, PRIMARY KEY(source_id,member,row_number));
    CREATE TABLE IF NOT EXISTS integration_links(
      id TEXT PRIMARY KEY, subject_id TEXT NOT NULL, predicate TEXT NOT NULL,
      object_id TEXT NOT NULL, source_id TEXT NOT NULL, locator TEXT NOT NULL,
      initial_json TEXT NOT NULL, independent_json TEXT, final_json TEXT,
      status TEXT NOT NULL DEFAULT 'validation_not_run');
    CREATE VIEW IF NOT EXISTS accepted_integration_links AS
      SELECT * FROM integration_links WHERE status='confirmed'
      AND independent_json IS NOT NULL AND final_json IS NOT NULL;
    CREATE TABLE IF NOT EXISTS integration_searches(
      id TEXT PRIMARY KEY, provider TEXT NOT NULL, query TEXT NOT NULL,
      observed_at TEXT NOT NULL, status TEXT NOT NULL, receipt_path TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS integration_record_source ON integration_records(source_id);
    CREATE TABLE IF NOT EXISTS integration_keys(
      namespace TEXT, value TEXT, source_id TEXT, member TEXT, row_number INTEGER,
      PRIMARY KEY(namespace,value,source_id,member,row_number));
    ''')
    return c

def fetch(url, name, category, publisher, discovery='official_api', max_bytes=200_000_000):
    """One bounded attempt; immutable successful receipts permit safe resumption."""
    if not name.replace('-','').replace('_','').isalnum(): raise ValueError('Unsafe source name')
    rp=ROOT/'receipts'/f'{name}.json'
    if rp.exists():
        old=json.loads(rp.read_text())
        if old['source_url'] != url: raise ValueError('Source name already bound to another URL')
        if old['status']=='downloaded':
            if digest(old['path']) != old['sha256']: raise ValueError('Saved source changed')
            register_source(old)
            return old
        # Preserve unsuccessful attempts and require a new explicit name to retry.
        return old
    suffix=pathlib.Path(urllib.parse.urlparse(url).path).suffix
    if suffix not in ['.csv','.xlsx','.zip','.pdf','.html']: suffix='.raw'
    path=ROOT/'sources'/f'{name}{suffix}';path.parent.mkdir(parents=True,exist_ok=True)
    part=path.with_suffix(path.suffix+'.part')
    receipt={'id':name,'source_url':url,'category':category,'publisher':publisher,
             'discovery_provider':discovery,'retrieved_at':now(),'status':'failed',
             'path':None,'sha256':None,'source_date':None}
    try:
        request=urllib.request.Request(url,headers={'User-Agent':'MunicipalResearch/1.0 (public evidence collection)'})
        with urllib.request.urlopen(request,timeout=45) as response, part.open('wb') as out:
            receipt.update(final_url=response.url,content_type=response.headers.get('Content-Type'),
                           source_date=response.headers.get('Last-Modified'))
            size=0
            while chunk:=response.read(1024*1024):
                size+=len(chunk)
                if size>max_bytes: raise ValueError('Download exceeds configured byte limit')
                out.write(chunk)
        part.rename(path)
        with path.open('rb') as inp: head=inp.read(512).lstrip().lower()
        if suffix in ['.csv','.xlsx','.zip','.pdf'] and (head.startswith(b'<!doctype html') or head.startswith(b'<html')):
            receipt['status']='unexpected_html'
        elif suffix in ['.xlsx','.zip'] and not zipfile.is_zipfile(path): receipt['status']='invalid_archive'
        elif suffix=='.pdf' and not head.startswith(b'%pdf'): receipt['status']='invalid_pdf'
        else: receipt['status']='downloaded'
        receipt.update(path=str(path),sha256=digest(path),bytes=size)
    except (OSError,ValueError,urllib.error.URLError) as e:
        receipt.update(error_type=type(e).__name__,http_status=getattr(e,'code',None))
        if part.exists(): part.unlink()
    dump(rp,receipt)
    register_source(receipt)
    print(json.dumps({'source':name,'status':receipt['status'],'bytes':receipt.get('bytes'),'receipt':str(rp)}),flush=True)
    return receipt

def register_source(r):
    with db() as c:
        c.execute('INSERT OR IGNORE INTO integration_sources VALUES(?,?,?,?,?,?,?,?,?,?,?)',
            (r['id'],r['category'],r['publisher'],r['source_url'],r['discovery_provider'],r['retrieved_at'],r['source_date'],
             r['path'],r['sha256'],r['status'],json.dumps(r,ensure_ascii=False)))

def catalog(package, category, resource_ids):
    meta=fetch(CKAN+'package_show?'+urllib.parse.urlencode({'id':package}),package+'-metadata',category,'data.gov.il')
    if meta['status']!='downloaded': return []
    package_data=json.loads(pathlib.Path(meta['path']).read_text())
    if not package_data.get('success'): raise ValueError('CKAN did not return success')
    data=package_data['result'];resources={r['id']:r for r in data['resources']}
    receipts=[]
    for rid in resource_ids:
        r=resources[rid]
        name=package+'-'+str(list(resources).index(rid)+1)
        receipts.append(fetch(r['url'],name,category,data.get('organization',{}).get('title','data.gov.il')))
    return receipts

def csv_rows(path):
    """Strict decoding; never silently replace Hebrew or alter identifier zeros."""
    for encoding in ['utf-8-sig','cp1255']:
        try:
            with open(path,encoding=encoding,newline='') as f:
                for line in f: pass
            break
        except UnicodeDecodeError: continue
    else: raise ValueError('Unknown CSV encoding')
    with open(path,encoding=encoding,newline='') as f:
        sample=f.read(8192);f.seek(0)
        try: dialect=csv.Sniffer().sniff(sample,delimiters=',;\t')
        except csv.Error: dialect=csv.excel
        yield from enumerate(csv.reader(f,dialect),1)

def import_table(receipt):
    if receipt['status']!='downloaded': return {'status':receipt['status']}
    path=pathlib.Path(receipt['path']); sid=receipt['id'];count=0; sample=[]
    with db() as c:
        if c.execute('SELECT 1 FROM integration_records WHERE source_id=? LIMIT 1',(sid,)).fetchone():
            return {'source':sid,'status':'already_imported'}
        if path.suffix=='.csv': streams=[('',csv_rows(path))]
        elif path.suffix=='.xlsx':
            import openpyxl
            workbook=openpyxl.load_workbook(path,read_only=True,data_only=False)
            streams=[(sheet.title,enumerate(sheet.values,1)) for sheet in workbook]
        else: return {'source':sid,'status':'not_tabular'}
        for member, rows in streams:
            for number,row in rows:
                payload=json.dumps(list(row),ensure_ascii=False,default=str)
                c.execute('INSERT INTO integration_records VALUES(?,?,?,?)',(sid,member,number,payload))
                if len(sample)<4: sample.append({'member':member,'row':number,'values':list(row)})
                count+=1
        if path.suffix=='.xlsx': workbook.close()
    result={'source':sid,'rows':count,'status':'raw_source_records_only','sample':sample,
            'semantic_validation':'not_run','source_sha256':receipt['sha256']}
    dump(ROOT/'checks'/f'{sid}-import.json',result)
    print(json.dumps({'source':sid,'imported_rows':count,'first_rows':sample[:2]},ensure_ascii=False,default=str)[:1800],flush=True)
    return result

def datastore(resource_id, name, category, publisher, filters=None, max_rows=500000):
    """Page the official datastore, preserving exact typed fields and source _id.

    A changing upstream snapshot is detected by total changes and duplicate IDs;
    this still is not a transactional snapshot of the government's live database.
    """
    offset=0; expected=None; seen=set(); pages=[]; state='complete';fields=[]
    while offset<max_rows:
        params={'resource_id':resource_id,'limit':min(10000,max_rows-offset),'offset':offset,'sort':'_id asc'}
        if filters:params['filters']=json.dumps(filters,ensure_ascii=False)
        r=fetch(CKAN+'datastore_search?'+urllib.parse.urlencode(params),name+'-page-'+str(offset),category,publisher)
        if r['status']!='downloaded':state='retrieval_failed';break
        raw=json.loads(pathlib.Path(r['path']).read_text())
        if not raw.get('success'):state='api_error';break
        result=raw['result']; rows=result['records']; fields=result['fields'];total=result.get('total')
        if expected is None:expected=total
        elif total!=expected:state='upstream_changed';break
        with db() as c:
            for row in rows:
                identity=row['_id']
                if identity in seen:state='duplicate_upstream_id';break
                seen.add(identity)
                c.execute('INSERT OR IGNORE INTO integration_records VALUES(?,?,?,?)',
                          (r['id'],resource_id,identity,json.dumps(row,ensure_ascii=False)))
                for field,namespace in [('מספר חברה','company_registration'),('מספר עמותה','nonprofit_registration'),('LocalityCode','cbs_locality')]:
                    if row.get(field) is not None:
                        c.execute('INSERT OR IGNORE INTO integration_keys VALUES(?,?,?,?,?)',
                                  (namespace,str(row[field]),r['id'],resource_id,identity))
        pages.append(r['id']);offset+=len(rows)
        if state!='complete' or not rows or (expected is not None and offset>=expected):break
    if expected is not None and offset<expected and state=='complete':state='row_limit_reached'
    summary={'name':name,'resource_id':resource_id,'status':state,'rows':offset,'reported_total':expected,
             'fields':fields,'pages':pages,'filters':filters,'semantic_validation':'not_run',
             'snapshot':'sequential live pages; no transactional snapshot guarantee'}
    dump(ROOT/'data'/f'{name}.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ['fields','pages']},ensure_ascii=False),flush=True)
    return summary

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def load_key():
    value=os.environ.get('BRAVE_SEARCH_API_KEY','').strip()
    if value:return value
    if KEY.exists():
        info=KEY.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077: raise ValueError('Key must be a private regular file (0600)')
        return KEY.read_text().strip()
    return None

def configure():
    KEY.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    value=getpass.getpass('Paste Brave API key (hidden): ').strip()
    if not value or '\n' in value: raise ValueError('Expected one nonempty key')
    # Exclusive creation prevents silently replacing credentials or following symlinks.
    fd=os.open(KEY,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:f.write(value+'\n')
    print('Key saved privately outside the repository. Run search to check activation.')

def search(query, count=5, refresh=False, country=None, search_lang=None, spellcheck=None):
    if not 1<=count<=20 or len(query)>600 or len(query.split())>75: raise ValueError('Invalid query/count')
    options={k:v for k,v in {'country':country,'search_lang':search_lang,'spellcheck':spellcheck}.items() if v is not None}
    if country and (not country.isalpha() or country!=country.upper() or len(country) not in [2,3]):raise ValueError('Invalid country')
    if search_lang and (not search_lang.replace('-','').isalpha() or len(search_lang)>12):raise ValueError('Invalid search language')
    if spellcheck is not None and not isinstance(spellcheck,bool):raise ValueError('spellcheck must be boolean')
    # Preserve legacy cache keys, while preventing a different locale from
    # accidentally reusing an earlier English/US search result.
    identity=[query,count,options] if options else [query,count]
    ident='brave-'+hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:16]
    rp=ROOT/'receipts'/f'{ident}.json'
    if not refresh:
        # A successful activation may be receipt -2 after an earlier missing key.
        candidates=[p for p in (ROOT/'receipts').glob(ident+'*.json')
                    if p.stem==ident or p.stem.removeprefix(ident+'-').isdigit()]
        for candidate in sorted(candidates,key=lambda p:p.stat().st_mtime,reverse=True):
            old=json.loads(candidate.read_text())
            if old['status']=='success':return old
    key=load_key()
    result={'id':ident,'provider':'brave_search_api','query':query,'count':count,'observed_at':now(),
            'status':'configuration_required','results':[],'evidence_role':'discovery_only','request_options':options}
    if key:
        parameters={'q':query,'count':count,**{k:str(v).lower() if isinstance(v,bool) else v for k,v in options.items()}}
        req=urllib.request.Request('https://api.search.brave.com/res/v1/web/search?'+urllib.parse.urlencode(parameters),
            headers={'Accept':'application/json','X-Subscription-Token':key})
        try:
            with urllib.request.build_opener(NoRedirect).open(req,timeout=30) as response:
                raw=response.read(5_000_001)
            if len(raw)>5_000_000: raise ValueError('Search response too large')
            body=json.loads(raw)
            if not isinstance(body,dict) or 'error' in body: raise ValueError('Invalid search response')
            # Keep provider query corrections visible; never silently treat an
            # altered identifier query as exact matching of the user's request.
            metadata=body.get('query') or {}
            if isinstance(metadata,dict):result['provider_query']={k:metadata[k] for k in ['original','altered','cleaned','language','country','bad_results','spellcheck_off'] if k in metadata}
            web=body.get('web') or {}
            if not isinstance(web,dict) or not isinstance(web.get('results',[]),list): raise ValueError('Invalid web results')
            result['results']=[{'url':x['url'],'title':x.get('title'),'description':x.get('description'),
                                'publisher_domain':urllib.parse.urlparse(x['url']).hostname,
                                'discovery_provider':'brave_search_api'} for x in web.get('results',[])[:count]]
            result['status']='success'
        except urllib.error.HTTPError as e:
            result.update(status={401:'invalid_key',403:'access_denied',429:'rate_limited'}.get(e.code,'http_error'),http_status=e.code)
        except (OSError,ValueError,KeyError,TypeError,urllib.error.URLError): result['status']='request_failed'
    # Preserve each activation/retry receipt; response bodies/headers never enter logs.
    if rp.exists():
        i=2
        while rp.with_stem(ident+'-'+str(i)).exists():i+=1
        rp=rp.with_stem(ident+'-'+str(i))
    dump(rp,result)
    with db() as c:
        c.execute('INSERT INTO integration_searches VALUES(?,?,?,?,?,?)',
                  (rp.stem,'brave_search_api',query,result['observed_at'],result['status'],str(rp)))
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('configure-brave')
    s=sub.add_parser('search');s.add_argument('query');s.add_argument('--count',type=int,default=5);s.add_argument('--refresh',action='store_true')
    s.add_argument('--country',default='ALL');s.add_argument('--search-lang',default='he');s.add_argument('--spellcheck',action='store_true')
    f=sub.add_parser('fetch');f.add_argument('url');f.add_argument('name');f.add_argument('--category',required=True);f.add_argument('--publisher',required=True)
    i=sub.add_parser('import-table');i.add_argument('receipt',type=pathlib.Path)
    d=sub.add_parser('datastore');d.add_argument('resource_id');d.add_argument('name');d.add_argument('--category',required=True);d.add_argument('--publisher',required=True);d.add_argument('--max-rows',type=int,default=10000);d.add_argument('--filters',type=json.loads)
    a=p.parse_args()
    if a.command=='configure-brave':configure()
    elif a.command=='search':print(json.dumps(search(a.query,a.count,a.refresh,a.country,a.search_lang,a.spellcheck),ensure_ascii=False,indent=2))
    elif a.command=='fetch':fetch(a.url,a.name,a.category,a.publisher)
    elif a.command=='datastore':datastore(a.resource_id,a.name,a.category,a.publisher,a.filters,a.max_rows)
    else:import_table(json.loads(a.receipt.read_text()))

if __name__=='__main__':main()
