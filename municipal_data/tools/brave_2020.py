"""Brave discovery receipts. Credentials stay outside the project and outputs."""
import argparse,hashlib,json,re,stat,time,sqlite3
from pathlib import Path
from urllib.parse import urlencode,urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
from corpus import ROOT,now,dump

OUT=ROOT/'expansion_2020/brave'
KEY=Path('/Users/igor/.config/municipal-research/brave.key')
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def search(query,name,offset=0):
    OUT.mkdir(exist_ok=True);path=OUT/(name+'.json');receipt=OUT/(name+'.receipt.json')
    if receipt.exists() and json.loads(receipt.read_text()).get('status')=='success':return json.loads(path.read_text())
    info=KEY.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077:raise ValueError('Brave key is not a private regular file')
    key=KEY.read_text().strip();parameters={'q':query,'count':20,'country':'ALL','spellcheck':'false','offset':offset}
    record={'query':query,'provider':'brave_search_api','at':now(),'evidence_role':'discovery_only','parameters':parameters,'status':'request_failed'}
    try:
        req=Request('https://api.search.brave.com/res/v1/web/search?'+urlencode(parameters),headers={'Accept':'application/json','X-Subscription-Token':key})
        with build_opener(NoRedirect).open(req,timeout=30) as r:raw=r.read(5_000_001)
        if len(raw)>5_000_000:raise ValueError('Search response size guard')
        body=json.loads(raw);path.write_bytes(raw);record.update(status='success',results=len(body.get('web',{}).get('results',[])),sha256=hashlib.sha256(raw).hexdigest())
        dump(receipt,record);print(json.dumps({'query':query,'status':'success','results':record['results'],'receipt':str(receipt)},ensure_ascii=False),flush=True);return body
    except HTTPError as e:
        record.update(status='http_error',http_status=e.code);dump(receipt,record)
        if e.code in (401,402,403,429):raise RuntimeError('Brave account, billing, access, or rate limit rejected the request; subsequent queries not sent (HTTP '+str(e.code)+')') from None
        raise
    finally:key=None

def authorities(limit,start):
    register=json.loads((ROOT/'expansion_2020/authority-register-source.json').read_text())['result']['records']
    for row in register[start:start+limit]:
        name=row['LocalAuthorityName'];code=row['LocalAuthorityCode']
        search('"'+name+'" רשות מקומית אתר רשמי','authority-'+str(code));time.sleep(1.2)

def facebook(city,account):
    for year in range(2020,2027):
        search('site:facebook.com/'+account+'/ '+str(year),'facebook-'+city+'-'+str(year));time.sleep(1.2)

def site(city,host):
    for year in range(2020,2027):
        search('site:'+host+' '+str(year),'site-'+city+'-'+str(year));time.sleep(1.2)

def social_accounts(limit):
    # Only accounts linked by municipal source pages enter this discovery pass.
    # Search results and their captions remain pointers, never source text.
    c=sqlite3.connect((ROOT/'expansion_2020/crawl.sqlite3').as_uri()+'?mode=ro',uri=True)
    accounts={}
    for city,url,parent in c.execute('SELECT city,url,parent FROM social ORDER BY city,url'):
        p=urlsplit(url);parts=[v for v in p.path.split('/') if v]
        if not parent.startswith(('http://','https://')) or 'facebook.com' in parent:continue
        if len(parts)!=1 or not re.fullmatch(r'[A-Za-z0-9_.-]{4,}',parts[0]):continue
        if parts[0].lower() in ('groups','pages','login','watch','reels','profile.php','photo.php','sharer.php'):continue
        accounts.setdefault((city,parts[0]),{'city':city,'account':parts[0],'account_url':url,'official_link_page':parent})
    c.close();done=0
    for (city,account),binding in accounts.items():
        name='social-account-'+hashlib.sha256((city+'|'+account).encode()).hexdigest()[:16]
        if (OUT/(name+'.binding.json')).exists():continue
        search('site:facebook.com/'+account+'/',name)
        dump(OUT/(name+'.binding.json'),{**binding,'query_result':str(OUT/(name+'.json')),'identity_validation':'validation_not_run'})
        done+=1
        if done>=limit:break
        time.sleep(1.2)

def websites(limit):
    c=sqlite3.connect((ROOT/'expansion_2020/crawl.sqlite3').as_uri()+'?mode=ro',uri=True)
    authorities=[(city,json.loads(hosts)) for city,hosts in c.execute('select city,hosts from authorities order by rowid')];c.close();done=0
    for year in ['']+[str(y) for y in range(2020,2027)]:
        for city,hosts in authorities:
            for host in hosts:
                name='web-'+hashlib.sha256((city+'|'+host+'|'+year).encode()).hexdigest()[:16]
                if (OUT/(name+'.binding.json')).exists():continue
                search('site:'+host+(' '+year if year else ''),name)
                dump(OUT/(name+'.binding.json'),{'city':city,'host':host,'year_query':year or None,'query_result':str(OUT/(name+'.json')),'date_role':'query_only_not_publication_date','identity_validation':'validation_not_run'})
                done+=1
                if done>=limit:return
                time.sleep(1.2)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['authorities','facebook','site','query','social','websites']);p.add_argument('--city');p.add_argument('--account');p.add_argument('--host');p.add_argument('--limit',type=int,default=20);p.add_argument('--start',type=int,default=0);p.add_argument('--query');p.add_argument('--name');a=p.parse_args()
    if a.action=='authorities':authorities(a.limit,a.start)
    elif a.action=='facebook':facebook(a.city,a.account)
    elif a.action=='site':site(a.city,a.host)
    elif a.action=='social':social_accounts(a.limit)
    elif a.action=='websites':websites(a.limit)
    else:search(a.query,a.name)
