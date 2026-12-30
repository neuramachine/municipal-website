"""Capture public Facebook response metadata and linked poster originals.

No authentication, hidden endpoint, access-gate workaround, or search-snippet
substitution. An OpenGraph preview is explicitly not a complete Facebook post.
The download stage uses separate receipts; registration waits for the corpus
collector's writer lock and never mutates another session's website.
"""
import argparse,hashlib,json,re,time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request,urlopen
from bs4 import BeautifulSoup
import collect_2020 as k

OUT=k.OUT/'facebook'

def retrieve(url,path):
    with urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0 (public source research)'}),timeout=25) as r:
        raw=r.read(25_000_001)
        if len(raw)>25_000_000:raise ValueError('Public response size guard; source remains pending')
        result={'final_url':r.url,'media':r.headers.get_content_type(),'http_status':r.status,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'path':str(path)}
    path.write_bytes(raw)
    return raw,result

def capture(city,limit,source_rows=None):
    OUT.mkdir(exist_ok=True)
    if source_rows is None:
        c=k.state_db()
        if city:rows=[dict(r) for r in c.execute('SELECT * FROM social WHERE city=? ORDER BY url',(city,))]
        else:rows=[dict(r) for r in c.execute('WITH ranked AS (SELECT *,row_number() OVER(PARTITION BY city ORDER BY url) AS turn FROM social) SELECT * FROM ranked ORDER BY turn,city')]
        c.close()
    else:
        # Candidate discovery can save public originals in a separate OUT folder
        # before its municipality association has been independently reviewed.
        rows=source_rows
    done=0
    for row in rows:
        city=row['city'];url=row['url'];p=urlsplit(url)
        if not (p.hostname=='facebook.com' or (p.hostname or '').endswith('.facebook.com')):continue
        if not re.search(r'/(posts|photos|videos|reel)/|/(story|photo)\.php',p.path):continue
        name=k.slug(city)+'-'+hashlib.sha256(url.encode()).hexdigest()[:16];receipt=OUT/(name+'.receipt.json')
        if receipt.exists():continue
        record={'city':city,'source_url':url,'discovery_source':row['parent'],'at':k.now(),'status':'pending','text_extent':'public_metadata_excerpt_only','complete_post':False}
        try:
            raw,result=retrieve(url,OUT/(name+'.html'));soup=BeautifulSoup(raw,'html.parser')
            metadata={t.get('property'):t.get('content','') for t in soup.select('meta[property]')}
            caption=metadata.get('og:description','');title=metadata.get('og:title','')
            record.update(result=result,public_caption=caption,publisher_title=title,opengraph=metadata)
            # Login/profile landing responses cannot stand in for a post.
            canonical_post=urlsplit(metadata.get('og:url','')).path
            if not caption or not title or '/login' in result['final_url'] or not re.search(r'/(posts|photos|videos|reel|photo)/|/(story|photo)\.php',canonical_post):
                record.update(status='no_public_post_metadata',reason='Original response did not expose a usable post preview')
            else:
                record['status']='public_metadata_saved_unvalidated'
                image_url=metadata.get('og:image');image_host=urlsplit(image_url or '').hostname or ''
                if image_url and (image_host.endswith('.fbcdn.net') or image_host.endswith('.facebook.com')):
                    try:
                        image_raw,im=retrieve(image_url,OUT/(name+'.image'))
                        if not im['media'].startswith('image/'):raise ValueError('Linked poster response is not an image')
                        record['poster']={**im,'source_url':image_url,'image_text_status':'needs_visual_text_check',
                                          'capture_extent':'OpenGraph preview image; full-resolution media availability unknown'}
                    except Exception as exc:record['poster_error']=type(exc).__name__+': '+str(exc)
        except Exception as exc:record.update(status='access_failed',error=type(exc).__name__+': '+str(exc))
        k.dump(receipt,record);done+=1
        print(json.dumps({'city':city,'status':record['status'],'caption_chars':len(record.get('public_caption','')),'poster_saved':bool(record.get('poster')),'receipt':str(receipt)},ensure_ascii=False),flush=True)
        if done>=limit:break
        time.sleep(1)

def discover():
    with k.task_lock():
        c=k.state_db();added=0;seen=0
        for binding_path in sorted((k.OUT/'brave').glob('social-account-*.binding.json')):
            binding=json.loads(binding_path.read_text());body=json.loads(Path(binding['query_result']).read_text())
            for result in body.get('web',{}).get('results',[]):
                seen+=1;u=result.get('url','');p=urlsplit(u)
                if not (p.hostname=='facebook.com' or (p.hostname or '').endswith('.facebook.com')):continue
                if not p.path.casefold().startswith('/'+binding['account'].casefold()+'/'):continue
                c.execute('INSERT OR IGNORE INTO social(city,url,parent) VALUES(?,?,?)',(binding['city'],k.canonical(u),str(binding_path)));added+=c.execute('select changes()').fetchone()[0]
        c.commit();c.close();print(json.dumps({'search_results_inspected':seen,'new_social_pointers':added}))

def register():
    with k.task_lock():
        c=k.state_db();count=0
        for receipt in sorted(OUT.glob('*.receipt.json')):
            record=json.loads(receipt.read_text())
            if record.get('status')!='public_metadata_saved_unvalidated' or not record.get('city'):continue
            association=record.get('source_association_review')
            if association:
                review_path=Path(association['path'])
                if k.digest(review_path)!=association['sha256']:raise ValueError('Social source review changed')
                judgment=next(x for x in json.loads(review_path.read_text())['items'] if x['item_id']==association['item_id'])
                source=judgment['source']
                if judgment['final_label']!='candidate_link_supported' or k.canonical(source['candidate_url'])!=k.canonical(record['source_url']):
                    raise ValueError('Social source association is not accepted for this candidate')
                if not any(x.get('response',{}).get('sha256')==record['result']['sha256'] for x in source['facebook_captures'] if x.get('response')):
                    raise ValueError('Social original differs from independently reviewed source')
            entries=[(record['source_url'],record['result'],{'source_capture_type':'facebook_public_metadata','actual_media':'text/html','actual_extension':'.html','public_caption':record['public_caption'],'publisher_title':record.get('publisher_title'),'publisher_canonical_url':record.get('opengraph',{}).get('og:url'),'text_extent':'public_metadata_excerpt_only','complete_post':False})]
            if record.get('poster'):
                im=record['poster'];ext={'image/jpeg':'.jpg','image/png':'.png','image/webp':'.webp','image/gif':'.gif'}.get(im['media'])
                if ext:entries.append((im['source_url'],im,{'source_capture_type':'facebook_public_preview_image','actual_media':im['media'],'actual_extension':ext,'parent_post_url':record['source_url'],'image_text_status':'needs_visual_text_check','capture_extent':'OpenGraph preview image; full-resolution media availability unknown'}))
            for url,result,meta in entries:
                meta.update(discovery_page=str(receipt),catalog_provenance='public_facebook_original_response',date_validation='validation_not_run',catalog_year_strings=[],scope_status='date_unknown_needs_review',date_evidence='',document_type=None)
                if association:meta.update(source_association_review=association,source_relation='municipal_site_linked_account_candidate',account_ownership='not_authenticated')
                u=k.canonical(url);k.add(c,record['city'],u,'social_capture',priority=13,meta=meta)
                status='image_candidate_saved' if result['media'].startswith('image/') else 'ready'
                c.execute("UPDATE frontier SET state=?,path=?,sha256=?,media=?,final_url=?,checked_at=?,meta=? WHERE city=? AND url=? AND state='pending'",(status,result['path'],result['sha256'],result['media'],result['final_url'],record['at'],json.dumps(meta,ensure_ascii=False),record['city'],u));count+=c.execute('select changes()').fetchone()[0]
            c.execute('UPDATE social SET status=?,path=? WHERE city=? AND url=?',(record['status'],str(receipt),record['city'],record['source_url']))
        c.commit();c.close();print(json.dumps({'registered_ready':count}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['capture','register','discover']);p.add_argument('--city');p.add_argument('--limit',type=int,default=10);a=p.parse_args()
    if a.action=='capture':capture(a.city,a.limit)
    elif a.action=='discover':discover()
    else:register()
