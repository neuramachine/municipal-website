"""Check source bytes and literal URLs independently of the route extractor."""
from pathlib import Path
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import collections,hashlib,json,sqlite3,subprocess,sys
ROOT=Path('/Users/igor/Desktop/projects/DocSegmantation/municipal_data');sys.path.insert(0,str(ROOT/'tools'))
import collect_2020 as k
import authority_scope_2020 as authority_scope
import argparse, re
parser = argparse.ArgumentParser()
parser.add_argument('--batch', required=True)
parser.add_argument('--driver', type=Path, required=True)
parser.add_argument('--output', type=Path)

args = parser.parse_args()
assert re.fullmatch(r'document_page_discovery_\d+', args.batch), 'Unexpected capture batch name'
folder = k.OUT / args.batch
driver = args.driver.resolve()
log_path = k.OUT / (folder.name.replace('_', '-') + '.log')
output = args.output.resolve() if args.output else folder / 'checks.json'
assert output.is_relative_to(k.OUT.resolve()) and not output.exists(), 'Preserve prior evidence'
assert folder.is_dir() and driver.is_file() and log_path.is_file()

selection=json.loads((folder/'selection.json').read_text());capture=json.loads((folder/'captures.json').read_text())
selected={r['item_id']:r for r in selection['items']};results={r['source']['item_id']:r for r in capture['items']}
assert len(selected)==len(selection['items'])==len(results)==len(capture['items'])==sum(selection['actual_budgets'].values())
assert set(selected)==set(results)=={p.stem for p in folder.glob('DP*.json')}
db=sqlite3.connect(k.DB.as_uri()+'?mode=ro',uri=True)
clause="retrieval_status IN ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli')"
protected_ids={r[0] for r in db.execute('SELECT id FROM documents WHERE '+clause)}
protected_hashes={r[0] for r in db.execute('SELECT sha256 FROM documents WHERE '+clause)}
protected_urls={k.canonical(r[0]) for r in db.execute('SELECT url FROM source_urls WHERE document_id IN (SELECT id FROM documents WHERE '+clause+')') if r[0].startswith(('http://','https://'))};db.close()
failures=[];checked=[];counts=collections.Counter();link_count=0;protected_not_opened=[]
def check(ok,description):
 if not ok:failures.append(description)
for city,proof in selection['population_scope_proofs'].items():check(proof==authority_scope.require_collection(city),'Population proof changed: '+city)
for item_id,r in results.items():
 row=r['source']['row'];response=r.get('response') or {};check(r['source']==selected[item_id],item_id+': selection differs');check(json.loads((folder/(item_id+'.json')).read_text())==r,item_id+': receipt differs')
 protected=row['document_id'] in protected_ids or json.loads(row['meta']).get('previous_document_id') in protected_ids or row['sha256'] in protected_hashes or k.canonical(row['url']) in protected_urls
 check(not protected,item_id+': protected source selected')
 partial=k.OUT/'responses'/k.slug(row['city'])/(hashlib.sha256(row['url'].encode()).hexdigest()[:24]+'.partial');check(not partial.exists(),item_id+': partial transfer remains')
 state=r.get('route_status') or ('fetch_failed' if r.get('error') else 'not_attempted');counts[state]+=1
 if r.get('error'):check(not response,item_id+': failed request has a response');continue
 if r.get('not_attempted_reason'):check(not response,item_id+': unattempted item has a response');continue
 check(response.get('request_url')==row['url'],item_id+': request URL differs')
 check(response.get('request_method')=='GET' and response.get('authentication')=='none',item_id+': request method/authentication differs')
 if response.get('body_skipped'):
  check(not response.get('path') and not response.get('sha256') and response['bytes_saved']==0,item_id+': header skip has saved body');continue
 if protected or response.get('sha256') in protected_hashes:protected_not_opened.append(item_id);continue
 p=Path(response['path']);check(p.resolve().is_relative_to((k.OUT/'responses').resolve()),item_id+': response outside source folder')
 check(p.stat().st_size==response['bytes'] and k.digest(p)==response['sha256'],item_id+': response bytes differ')
 verified_links=0
 if state=='navigation_saved':
  raw=p.read_bytes();encoding=r['links']['encoding'];soup=BeautifulSoup(raw.decode(encoding),'html.parser')
  for ignored in soup(['script','style','template']):ignored.decompose()
  base_tag=soup.find('base',href=True);base=urljoin(response['final_url'],base_tag['href']) if base_tag else response['final_url']
  check(base==r['links']['base_url'],item_id+': HTML base URL differs')
  for link in r['links']['items']:
   start=link['source_byte_offset'];tag_bytes=raw[start:start+link['source_tag_bytes']];tag_text=tag_bytes.decode(encoding)
   check(tag_text==link['raw_start_tag'],item_id+': source tag differs')
   tag=BeautifulSoup(tag_text,'html.parser').find()
   check(tag is not None and tag.name==link['tag'],item_id+': source tag name differs')
   value=tag.get(link['attribute']) if tag else None
   check(value==link['decoded_value'],item_id+': original literal attribute differs')
   if isinstance(value,str):check(urljoin(base,value.strip())==link['resolved_url'],item_id+': resolved literal target differs')
   check(k.canonical(link['resolved_url'])==link['canonical_url'],item_id+': canonical locator differs')
   verified_links+=1
  link_count+=verified_links
 checked.append({'item_id':item_id,'response_sha256':response['sha256'],'bytes':response['bytes'],'original_attribute_targets_checked':verified_links})
check((folder/'capture.py').read_bytes()==driver.read_bytes(),'Saved capture script differs')
proc=subprocess.run(['pgrep','-f',r'(^|[[:space:]])(' + '|'.join(re.escape(path) for path in sorted({str(args.driver.absolute()), str(driver)})) + ')$'],capture_output=True,text=True);check(proc.returncode==1 and not proc.stdout.strip(),'Capture process still present or absence check failed')
log=[json.loads(line) for line in log_path.open()];check({r['id'] for r in log if 'id' in r}==set(selected),'Log coverage differs');check(log[-1].get('terminal') is True,'Terminal log summary missing')
report={'at':k.now(),'passed':not failures and not protected_not_opened,'original_selected':len(selected),'terminal_receipts':len(results),'states':dict(counts),'source_bodies_checked':len(checked),'literal_attribute_targets_checked':link_count,'failures':failures,'protected_not_opened':protected_not_opened,'capture_process_absent':proc.returncode==1 and not proc.stdout.strip(),'items':checked,'scope':'Original byte identity, exact stored HTML attribute targets via separate BeautifulSoup parsing, source/base URL reconstruction, receipt membership and population-gate transport. No semantic labels, dates, publisher-authorship or text accuracy validation. HTML is navigation evidence only.'}
report['checker_binding']={'batch':args.batch,'driver':str(driver),'log':str(log_path),'checker':str(Path(__file__).resolve()),'checker_sha256':k.digest(__file__)}
k.dump(output,report);print(json.dumps({k:v for k,v in report.items() if k!='items'}))
assert report['passed']
