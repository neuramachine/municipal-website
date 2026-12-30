"""Queue explicitly inspected discovery candidates, preserving review status.

The selected search result is a lead. Its downloaded original must still support
the authority identity. A secondary protocol directory only supplies pointers.
"""
import argparse,json,re
from pathlib import Path
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
import collect_2020 as k

def apply(path):
    records=json.loads(path.read_text())
    with k.task_lock():
        # Seed opens and closes its own transaction. Never hold a write on the
        # sidecar while asking a second connection to seed another authority.
        for row in records:k.seed(row['city'],row['site_candidate'],row['search_source'])
        c=k.state_db();receipt=json.loads((k.OUT/'protocol-directory-receipt.json').read_text())
        soup=BeautifulSoup(Path(receipt['path']).read_bytes(),'html.parser')
        def norm(text):return re.sub(r'[\s\-\"\'׳״’־]+','',text)
        links={norm(a.get_text(' ',strip=True)):a['href'].strip('/') for a in soup.select('a[href]') if re.fullmatch(r'[a-z0-9-]+/',a['href'])}
        for row in records:
            k.add(c,row['city'],row.get('entry_url') or row['site_candidate'],priority=1,meta={'authority_candidate_record':str(path),'identity_validation':'validation_not_run','authority_code':row['authority_code']})
            ident=links.get(norm(row['name_he']))
            if ident:
                c.execute('UPDATE authorities SET catalog_slug=? WHERE city=? AND catalog_slug IS NULL',(ident,row['city']))
                k.add(c,row['city'],'https://goinfo.co.il/pro/protocols/ai/'+ident+'.json','catalog',priority=3,meta={'pointer_directory':receipt['path'],'catalog_identity_validation':'validation_not_run'})
        c.commit();print(json.dumps({'authorities':c.execute('select count(*) from authorities').fetchone()[0],'candidate_rows_applied':len(records)}));c.close()

def web_results():
    with k.task_lock():
        c=k.state_db();before=c.execute('select count(*) from frontier').fetchone()[0];seen=0
        for binding_path in sorted((k.OUT/'brave').glob('web-*.binding.json')):
            binding=json.loads(binding_path.read_text());body=json.loads(Path(binding['query_result']).read_text())
            for result in body.get('web',{}).get('results',[]):
                seen+=1;url=result.get('url','');host=urlsplit(url).hostname or ''
                if not (host==binding['host'] or host.endswith('.'+binding['host'])):continue
                if k.ASSET.search(url):continue
                meta={'discovery_page':str(binding_path),'brave_result_file':binding['query_result'],'search_result_title':result.get('title'),'search_query_year':binding.get('year_query'),'catalog_provenance':'brave_search_pointer_unvalidated','date_validation':'validation_not_run','document_type':None}
                k.add(c,binding['city'],url,'file' if k.FILE.search(url) else 'image' if k.IMAGE.search(url) else 'page',priority=9,meta=meta)
        after=c.execute('select count(*) from frontier').fetchone()[0];c.commit();c.close();print(json.dumps({'web_search_results_inspected':seen,'new_frontier_entries':after-before}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('path',type=Path,nargs='?');p.add_argument('--web',action='store_true');a=p.parse_args()
    if a.web:web_results()
    elif a.path:apply(a.path)
    else:p.error('Provide a candidate file or --web')
