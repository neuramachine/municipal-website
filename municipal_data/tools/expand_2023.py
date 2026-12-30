"""Resumable 2023+ discovery. Search categories are leads, never final labels.

Official originals alone enter documents. Facebook access receipts and third-party
discovery pages remain separate from searchable source evidence.
"""
import argparse, collections, hashlib, json, re, sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlsplit, unquote
from bs4 import BeautifulSoup
import acquire
from corpus import ROOT, connect, dump, now, slug

OUT = ROOT / 'expansion_2023'
EXTRA = '''Afula|afula|afula.muni.il
Akko|akko|akko.muni.il
Alfe Menashe|alfe-menashe|alfe-menashe.muni.il
Arara BaNegev|arara-banegev|arara-banegev.muni.il
Basma|basma|basma.muni.il
Bustan Al-Marj|bustan-al-marj|bustanelmarg.muni.il
Eilat|eilat|eilat.muni.il
Hadera|hadera|hadera.muni.il
Harish|harish|harish.muni.il
Herzliya|herzliya|herzliya.muni.il
Hod Hasharon|hod-hasharon|hod-hasharon.muni.il
Hof Hasharon|hof-hasharon|hof-hasharon.co.il
Isfiya|isfiya|isifya.muni.il
Kadima-Zoran|kadima-zoran|kadima-zoran.muni.il
Karmiel|karmiel|karmiel.muni.il
Kefar Tavor|kfar-tavor|kefar-tavor.muni.il
Kfar Saba|kfar-saba|kfar-saba.muni.il
Kiryat Bialik|qbialik|qbialik.org.il
Kiryat Yearim|kiryat-yearim|kiryatyearim.muni.il
Maale Efraim|maale-efraim|maaleefraim.co.il
Mazkeret Batya|mazkeret-batya|mazkeret-batya.muni.il
Merhavim|merhavim|merchavim.org.il
Migdal HaEmek|migdal-haemek|migdal-haemeq.muni.il
Mitzpe Ramon|mitzpe-ramon|mitzpe-ramon.muni.il
Nahariya|nahariya|nahariya.muni.il
Nesher|nesher|nesher.muni.il
Or Yehuda|or-yehuda|oryehuda.muni.il
Raanana|raanana|raanana.muni.il
Rahat|rahat|rahat-muni.com
Ramat Hasharon|ramat-hasharon|ramat-hasharon.muni.il
Rehovot|rehovot|rehovot.muni.il
Shoham|shoham|shoham.muni.il
Tiberias|tiberias|tiberias.muni.il
Yehud-Monosson|yehud-monosson|yehud-monosson.muni.il
Yokneam Illit|yokneam-illit|yoqneam.org.il
Holon|holon|holon.muni.il
Ramat Gan|ramat-gan|ramat-gan.muni.il
Bat Yam|bat-yam|bat-yam.muni.il
Ashkelon|ashkelon|ashkelon.muni.gov.il
Modiin-Maccabim-Reut|modiin|modiin.muni.il
Lod|lod|lod.muni.il
Ramla|ramle|ramle.org.il
Rosh HaAyin|rosh-haayin|rosh-haayin.muni.il
Givatayim|givatayim|givatayim.muni.il
Kiryat Gat|kiryat-gat|qiryat-gat.muni.il
Kiryat Ata|kiryat-ata|kiryat-ata.org.il
Kiryat Motzkin|kiryat-motzkin|kiryat-motzkin.muni.il
Kiryat Yam|kiryat-yam|kiryat-yam.muni.il
Ofakim|ofakim|ofaqim.muni.il
Netivot|netivot|netivot.muni.il
Sderot|sderot|sderot.muni.gov.il
Dimona|dimona|dimona.muni.il
Arad|arad|arad.muni.il
Safed|zefat|zefat.muni.il
Nof HaGalil|nof-hagalil|nof-hagalil.muni.il
Yavne|yavne|yavne.muni.il
Maale Adumim|maale-adumim|maale-adummim.muni.il
Ariel|ariel|ariel.muni.il
Givat Shmuel|givat-shmuel|givat-shmuel.muni.il'''
CITIES = list(acquire.CITIES) + [(s, n, '', [h]) for n,s,h in (line.split('|') for line in EXTRA.splitlines())]
acquire.SEEDS['modiin'] = ['https://www.modiin.muni.il/modiinwebsite/ChannelArticle.aspx?PageID=807_1172',
    'https://www.modiin.muni.il/modiinwebsite/SiteMap.aspx?PageID=1208_3093']
acquire.SEEDS['rahat'] = ['https://rahat-muni.com/?lang=he']
# Words only select links to visit. They never label a document or establish facts.
CATEGORIES = {
 'budget_finance':r'תקציב|כספי|budget|finance',
 'audit_information':r'ביקורת|מבקר|חופש.?המידע|audit|transparency',
 'workplans_policy':r'תכני[תו].?עבודה|תוכני[תו].?עבודה|מדיניות|אסטרטג|workplan|policy',
 'tenders':r'מכרז|קול.?קורא|tender',
 'planning_environment':r'תכנון|תב.ע|סביבה|אקלים|שיתוף.?ציבור|planning',
 'support_allocations':r'תמיכ|הקצא|support',
 'notices_services':r'חדשות|הודעות|חירום|חינוך|נגישות|news|notice',
 'protocols':r'פרוטוקול|ישיבות.?מועצ|protocol|council'}
YEARS = re.compile(r'(?<!\d)(20\d{2})(?!\d)')

def years(text):
    found=set(YEARS.findall(text))
    # Common day/month/two-digit-year dates are discovery clues, not final dates.
    for day,month,year in re.findall(r'(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{2})(?!\d)',text):
        if 1<=int(day)<=31 and 1<=int(month)<=12:found.add('20'+year)
    return sorted(found)

def relevant(text):
    return any(2023 <= int(y) <= 2027 for y in years(text))

def date_evidence(label, context, url):
    # Publisher wording takes precedence over an upload path. Numeric filenames
    # such as 1614846592.2025.pdf contain storage IDs, not a document year.
    wording=label+' '+context
    name=Path(unquote(urlsplit(url).path)).name
    if not re.fullmatch(r'[\d._-]+\.[A-Za-z]+',name):wording+=' '+name
    if years(wording):return wording
    # An upload directory provides a weaker publication-year clue, retained as
    # unvalidated catalog metadata rather than an asserted document date.
    return wording+' '+str(Path(unquote(urlsplit(url).path)).parent)

def save_input(city, url, raw, kind):
    folder=ROOT/'sources'/slug(city)/'discovery'/'expansion-2023'
    folder.mkdir(parents=True, exist_ok=True)
    name=kind+'-'+hashlib.sha256(url.encode()).hexdigest()[:16]+'.html'
    path=folder/name
    if not path.exists(): path.write_bytes(raw)
    return path

def discover_city(item):
    ident, city, _, hosts = item
    result={'municipality':city,'hosts':hosts,'pages':[],'candidates':{},'facebook':{},'gaps':[]}
    # Original URLs already registered locally are not downloaded again.
    c=connect()
    known={r[0] for r in c.execute('SELECT url FROM source_urls')}
    c.close()
    def candidate(url, meta):
        if not acquire.allowed(url,hosts) or not acquire.FILE.search(url):return
        url=acquire.normalize_url(url)
        if url in known:return
        result['candidates'].setdefault(url,meta)
    seeds=[('https://www.'+hosts[0]+'/',0,'homepage')]
    seeds += [(u,0,'official_catalog') for u in acquire.SEEDS.get(ident,[])]
    seeds += [('https://goinfo.co.il/budget/'+ident+'/',0,'secondary_budget')]
    seen=set(); enqueued={acquire.normalize_url(u) for u,_,_ in seeds}; category_pages=collections.Counter()
    while seeds and len(seen)<32:
        url,depth,category=seeds.pop(0)
        url=acquire.normalize_url(url)
        if url in seen:continue
        seen.add(url)
        try:
            raw,final,media=acquire.get(url,timeout=12)
            if media not in ('text/html','application/xhtml+xml'):continue
            path=save_input(city,url,raw,'page')
            soup=BeautifulSoup(raw,'html.parser'); base=acquire.document_base(soup,final)
            title=soup.title.get_text(' ',strip=True) if soup.title else ''
            result['pages'].append({'url':url,'path':str(path),'title':title,'category':category})
            links=[]
            for a in soup.find_all('a',href=True):
                target=acquire.normalize_url(urljoin(base,a['href']))
                label=a.get_text(' ',strip=True)
                host=urlsplit(target).hostname or ''
                if (host=='facebook.com' or host.endswith('.facebook.com')) and acquire.allowed(url,hosts) and not any(x in target for x in ['sharer','dialog/','plugins/']):
                    result['facebook'][target]={'municipality':city,'official_link_page':url,'link_text':label}
                if not acquire.allowed(target,hosts):continue
                context=a.find_parent('tr')
                context=context.get_text(' ',strip=True) if context else acquire.nearest_context(a)
                evidence=date_evidence(label,context,target)
                if acquire.FILE.search(target):
                    # Unknown-year sources stay as discovery evidence, not admitted to this delta.
                    if relevant(evidence):
                        candidate(target,{'publisher_link_text':label,'publisher_context':context[:1800],
                            'discovery_page':url,'publisher_page_title':title,'catalog_year_strings':years(evidence),
                            'discovery_category':category,'document_type':None,'date_validation':'validation_not_run',
                            'catalog_provenance':'discovery_only_not_semantic_validation'})
                elif depth<2 and target not in seen:
                    for cat,pattern in CATEGORIES.items():
                        if re.search(pattern,label+' '+unquote(target),re.I):
                            links.append((target,depth+1,cat));break
            # Round-robin categories prevents one archive consuming the complete visit budget.
            groups=collections.defaultdict(list)
            for link in links:groups[link[2]].append(link)
            for i in range(3):
                for cat,items in groups.items():
                    if i<len(items) and category_pages[cat]<5 and items[i][0] not in enqueued:
                        seeds.append(items[i]);enqueued.add(items[i][0]);category_pages[cat]+=1
        except Exception as exc:result['gaps'].append({'url':url,'reason':str(exc)})
    result['remaining_pages']=[u for u,_,_ in seeds if u not in seen]
    # Missing protocols: secondary index is only a pointer to the official original.
    catalog='https://goinfo.co.il/pro/protocols/ai/'+ident+'.json'
    try:
        raw,_,_=acquire.get(catalog,12); obj=json.loads(raw)
        save_input(city,catalog,raw,'protocol-index')
        records=list(obj.get('records',[]))
        for y in obj.get('years',[]):
            if str(y['year']) not in {'2023','2024','2025','2026'}:continue
            data,_,_=acquire.get(y['url'],12); save_input(city,y['url'],data,'protocol-index')
            records.extend(json.loads(data).get('records',[]))
        seen_records=set()
        for r in records:
            date=str(r.get('date') or '')
            if not '2023-01-01'<=date<='2026-11-22' or r['url'] in seen_records:continue
            seen_records.add(r['url'])
            page=urljoin('https://goinfo.co.il/pro/protocols/'+ident+'/',r['url'])
            # Check previous resolved pointers before network work.
            c=connect();old=c.execute('select status from download_queue where url=?',(acquire.normalize_url(page),)).fetchone();c.close()
            if old and old[0]=='resolved':continue
            result.setdefault('protocol_pointers',[]).append({'url':page,'municipality':city,
                'catalog_title':r.get('title'),'catalog_date':date,'document_type':None,
                'date_validation':'validation_not_run','catalog_provenance':'third_party_unvalidated_pointer'})
    except Exception as exc:result['gaps'].append({'url':catalog,'reason':str(exc)})
    dump(OUT/'discovery'/(slug(city)+'.json'),result)
    print(json.dumps({'city':city,'pages':len(result['pages']),'file_candidates':len(result['candidates']),
        'protocol_pointers':len(result.get('protocol_pointers',[])),'facebook_pages':len(result['facebook']),'gaps':len(result['gaps'])}),flush=True)
    return result

def discover():
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs=[pool.submit(discover_city,item) for item in CITIES if not (OUT/'discovery'/(slug(item[1])+'.json')).exists()]
        for job in as_completed(jobs):job.result()

def queue():
    c=connect(); count=0
    for path in sorted((OUT/'discovery').glob('*.json')):
        r=json.loads(path.read_text())
        for url,meta in r['candidates'].items():
            acquire.add_queue(c,url,r['municipality'],'expansion_2023',meta);count+=1
        for p in r.get('protocol_pointers',[]):
            c.execute('INSERT OR IGNORE INTO download_queue(url,municipality,collection,catalog_json,status) VALUES(?,?,?,?,?)',
                (acquire.normalize_url(p['url']),r['municipality'],'expansion_2023',json.dumps(p,ensure_ascii=False),'resolve_source'))
        c.commit()
    c.close();print('Queued document candidates:',count,flush=True)

def facebook():
    c=connect();c.execute('''CREATE TABLE IF NOT EXISTS social_sources(url TEXT,municipality TEXT,official_link_page TEXT,
      access_status TEXT,checked_at TEXT,path TEXT,sha256 TEXT,error TEXT,PRIMARY KEY(url,municipality))''')
    done={(r[0],r[1]) for r in c.execute('select url,municipality from social_sources')}
    for path in sorted((OUT/'discovery').glob('*.json')):
        row=json.loads(path.read_text())
        for url,meta in row['facebook'].items():
            if (url,row['municipality']) in done:continue
            status='needs_review';saved=None;sha=None;error=None
            try:
                raw,final,media=acquire.get(url,12)
                saved=save_input(row['municipality'],url,raw,'facebook');sha=hashlib.sha256(raw).hexdigest()
                text=BeautifulSoup(raw,'html.parser').get_text(' ',strip=True)
                if any(x in text.lower() for x in ['log into facebook','log in to facebook','you must log in','temporarily blocked','not available right now']):
                    status='login_or_access_gate';error='Public post content unavailable; saved response is not evidence.'
                else:error='Response saved for source review; not admitted as dated public post text.'
            except Exception as exc:status='access_failed';error=str(exc)
            c.execute('INSERT OR REPLACE INTO social_sources VALUES(?,?,?,?,?,?,?,?)',
                (url,row['municipality'],meta['official_link_page'],status,now(),str(saved) if saved else None,sha,error));c.commit()
            print(json.dumps({'facebook':row['municipality'],'url':url,'status':status,'reason':error}),flush=True)
    dump(OUT/'facebook.json',{'checked_at':now(),'sources':[dict(r) for r in c.execute('select * from social_sources')],
        'policy':'Official municipal outbound links establish discovery provenance only. No login walls, snippets, comments or private content enter source evidence.'})
    c.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['discover','queue','resolve','download','facebook']);a=p.parse_args()
    acquire.CITIES=CITIES
    if a.action=='resolve':acquire.resolve()
    elif a.action=='download':acquire.download(workers=4)
    else:globals()[a.action]()
