"""Recover previously observed public list routes that a static HTML survey missed."""
from ast import literal_eval
from contextlib import closing
from io import StringIO
import json
from pathlib import Path
import re
from tokenize import generate_tokens, untokenize, NAME
from urllib.parse import urlsplit, urljoin

from bs4 import BeautifulSoup
import ledger as L

def request_data(proof):
    # Only replay a published read request when the saved page and request both match.
    path = Path(proof['page']['path'])
    L.require(L.digest(path)==proof['page']['sha256'],'Table configuration page changed')
    html = BeautifulSoup(path.read_bytes(),'html.parser')
    values = [e['ng-init'] for e in html.select('[ng-init]') if e['ng-init'].startswith('tab.init(')]
    literal = values[proof['number']-1].removeprefix('tab.init(').removesuffix(');')
    constants = {'true':'True','false':'False','null':'None'}
    tokens = [(t.type,constants.get(t.string,t.string) if t.type==NAME else t.string)
              for t in generate_tokens(StringIO(literal).readline)]
    config,school,_ = literal_eval(untokenize(tokens))
    L.require(school.strip()=='False' and config.get('dataSource',{}).get('ListId'),'Unsupported public table')
    data = json.dumps(config,ensure_ascii=False).encode()
    L.require(L.sha(data)==proof['request_sha256'],'Public table request differs from historical capture')
    return data

def table_entries(body,base):
    """A displayed value can itself be a JSON link, including a relative PDF address."""
    from document_links_2020 import DOCUMENT_SUFFIXES
    for n,row in enumerate(body.get('items') or []):
        for value in row.get('Attachments') or []:
            if isinstance(value,str) and value.strip():
                yield 'file',urljoin(base,value),'',dict(record=n,field='Attachments',literal_value=value)
        for field in row.get('Fields') or []:
            value = field.get('Value')
            if isinstance(value,str) and value.lstrip().startswith('{'):
                try:
                    value = json.loads(value)
                except ValueError:
                    continue
            if not isinstance(value,dict):
                continue
            target = value.get('Url') or value.get('url')
            if not isinstance(target,str) or not target:
                continue
            url = urljoin(base,target)
            if Path(urlsplit(url).path).suffix.lower() in DOCUMENT_SUFFIXES:
                yield 'file',url,str(value.get('Caption') or ''),dict(record=n,field=field.get('InternalName'),literal_value=target)

def classify_routes(db):
    """Do not schedule empty tables or directories with no known document route."""
    for row in db.execute("SELECT * FROM sources WHERE kind='table' AND origin='public table' AND last IS NULL"):
        proof = json.loads(row['proof'])
        receipt = L.read(proof['receipt'])
        entry = next(r for r in receipt.get('registers',[receipt]) if r['page']['body']==proof['page'])
        table = entry['tables'][proof['number']-1]
        src = table['body']
        L.require(L.digest(src['path'])==src['sha256'],'Saved table changed')
        request_data(proof)
        count = sum(1 for _ in table_entries(L.read(src['path']),row['url']))
        proof.update(saved_table=src,observed_document_links=count)
        db.execute('UPDATE sources SET proof=?,status=? WHERE id=?',
                   (L.encode(proof),'ready' if count else 'check',row['id']))

def add_routes(db,tools):
    # Use the archive scope to assign a publisher, never a domain substring or a name guess.
    hosts = {r[0]:json.loads(r[1]) for r in db.execute('SELECT city,hosts FROM authorities')}
    def tables(path,entry):
        page = entry.get('page',{})
        if page.get('status')!=200 or not entry.get('tables'):
            return
        url = page['url']
        cities = [c for c in hosts if L.allowed(url,hosts[c])]
        if len(cities)!=1:
            return
        city = cities[0]
        for i,table in enumerate(entry['tables'],1):
            if table.get('status')!=200 or not L.allowed(table['url'],hosts[city]):
                continue
            proof = dict(receipt=str(path),page=page['body'],endpoint=table['url'],number=table.get('table',i),
                         request_sha256=table.get('config_sha256') or table.get('public_request_sha256'),
                         field='items.*.Attachments.*')
            label = entry.get('title') or path.name.split('-receipt')[0].replace('-',' ')
            address = url+'#table-'+str(proof['number'])
            L.add_source(db,city,'table',address,label,tools.register_types(label,url),[],'public table',proof,hosts[city])
    for path in L.COHORT.glob('*/live-comparison.json'):
        for entry in L.read(path).get('registers',[]):
            tables(path,entry)
    for path in (L.FINAL/'checkpoint_7820').glob('*-receipt.json'):
        tables(path,L.read(path))
    classify_routes(db)
    crawl = L.DATA/'expansion_2020/crawl.sqlite3'
    if not crawl.is_file():
        return
    with closing(L.connect(crawl,'ro')) as old:
        for city in hosts:
            # Use bounded high-yield parents of actual downloads in the older cohort.
            if db.execute("""SELECT 1 FROM sources WHERE city=? AND kind='register' AND status='ready'""",(city,)).fetchone():
                continue
            candidates = old.execute("""SELECT json_extract(meta,'$.discovery_page') page,
                    max(json_extract(meta,'$.publisher_page_title')),count(*) n FROM frontier
                    WHERE city=? AND kind='file' AND json_valid(meta)
                    GROUP BY page HAVING n>=3 ORDER BY n DESC LIMIT 25""",(city,))
            for url,title,n in candidates:
                if not url or not L.allowed(url,hosts[city]) or re.search(r'\.(pdf|docx?|xlsx?|zip)$',urlsplit(url).path,re.I):
                    continue
                title = title or ''
                kind = 'sitemap' if urlsplit(url).path.lower().endswith('.xml') else 'register'
                L.add_source(db,city,kind,url,title,tools.register_types(title,url),[],
                             'saved discovery',{'database':str(crawl),'previous_file_links':n},hosts[city])

