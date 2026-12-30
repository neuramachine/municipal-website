"""Four bounded source readers, one SQLite writer, durable per-file receipts."""
import argparse,collections,json,re,tempfile
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from pathlib import Path
from urllib.parse import unquote,urlsplit
from acquire import download_one
from corpus import connect,now,store_file,index_document,pdf_pages,log,ROOT

def prepare(row, known):
    row,result,error=download_one(row)
    if not error and result['sha256'] not in known and result['media']=='application/pdf':
        try:result['extraction']=pdf_pages(Path(result['temp']))
        except Exception as exc:result['extraction_error']=str(exc)
    return row,result,error

def main(workers=4):
    c=connect();known={r[0] for r in c.execute('select sha256 from documents')}
    groups=collections.defaultdict(collections.deque)
    for r in c.execute("select * from download_queue where collection='expansion_2023' and status='pending' order by municipality,url"):
        groups[r['municipality']].append(dict(r))
    # Spread requests across municipalities instead of bursting at one publisher.
    balanced=[]
    while groups:
        for city in list(groups):
            balanced.append(groups[city].popleft())
            if not groups[city]:del groups[city]
    rows=iter(balanced)
    counts=collections.Counter();done=0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs={}
        def submit():
            try:r=next(rows)
            except StopIteration:return
            jobs[pool.submit(prepare,r,known)]=r['url']
        for _ in range(workers):submit()
        while jobs:
            ready,_=wait(jobs,return_when=FIRST_COMPLETED)
            for job in ready:
                jobs.pop(job)
                row,result,error=job.result();did=None;temp=Path(result['temp']) if 'temp' in result else None
                if error:status='download_failed'
                else:
                    meta={**json.loads(row['catalog_json']),'source_url':row['url'],'source_urls':[row['url']],
                        'final_url':result['final_url'],'retrieved_at':now(),'acquisition_collection':'expansion_2023',
                        'response_headers':result['response_headers'],'download_bytes':result['download_bytes'],
                        'download_transport':result.get('transport_identity')}
                    found=c.execute('select id from documents where sha256=?',(result['sha256'],)).fetchone()
                    if found:did=found[0];status='duplicate_bytes'
                    else:
                        name=Path(unquote(urlsplit(row['url']).path)).name or 'source'+result['extension']
                        name=re.sub(r'[\x00-\x1f/\\:*?"<>|]','-',name).strip('. ')
                        while len(name.encode())>210:name=Path(name).stem[:-1]+result['extension']
                        with tempfile.TemporaryDirectory(prefix='municipal-expansion-file-') as folder:
                            named=Path(folder)/name;temp.rename(named)
                            target=store_file(named,row['municipality'],meta,result['sha256'],result['extension'])
                        did,_=index_document(c,'doc-'+result['sha256'][:20],target,row['municipality'],result['sha256'],meta,
                            result['media'],pdf_extraction=result.get('extraction'))
                        status='downloaded'
                    c.execute('insert or ignore into source_urls values(?,?,?)',(row['url'],did,json.dumps(meta,ensure_ascii=False)))
                    c.execute('insert or ignore into provenance values(?,?,?,?)',(did,'official_download',row['url'],json.dumps(meta,ensure_ascii=False)))
                if temp:temp.unlink(missing_ok=True)
                c.execute('update download_queue set status=?,document_id=?,attempts=attempts+?,error=?,checked_at=? where url=?',
                    (status,did,result['attempts'],error,now(),row['url']));c.commit()
                log('expansion-downloads',{'url':row['url'],'municipality':row['municipality'],'document_id':did,'status':status,'error':error})
                counts[status]+=1;done+=1
                if done%25==0 or error:print(json.dumps({'processed':done,'city':row['municipality'],'counts':counts,'error':error}),flush=True)
                submit()
    c.close();print(json.dumps({'finished':True,'processed':done,'counts':counts}),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--workers',type=int,choices=[4,8,12],default=4)
    main(p.parse_args().workers)
