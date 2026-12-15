"""Read-only PDF gap inventory and page preparation for independent visual review.

Run with resident directory, municipal corpus database, and selection.json.
Inventory reads indexes only. Extraction opens only selected approved members.
"""
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import time
from zipfile import ZipFile

import pymupdf
folder = Path(__file__).resolve().parent
site = folder.parents[1]
sys.path.insert(0,str(site))
from enrichment import check


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open('x') as f:
        json.dump(data,f,indent=2,ensure_ascii=False)


def connection(path):
    return closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True))


def inventory(root, library):
    with connection(root/'research.sqlite3') as idx:
        counts = Counter(row[0] for row in idx.execute(
            "select json_extract(details,'$.doc') from items where kind='source' and length(trim(body))>0"))
    with ZipFile(root/'source-text-cache.zip') as cache:
        keys = set(cache.namelist())
    docs = {}
    with connection(root/'corpus.sqlite3') as db, connection(library) as prior:
        for doc,member,sha,status,metadata,n,nonempty in db.execute("""
            select d.id,d.source_path,d.sha256,d.retrieval_status,d.metadata_json,count(p.page),
                   coalesce(sum(length(trim(p.raw_text,char(10)||char(9)||char(13)||' '))>0),0)
            from documents d left join pages p on p.document_id=d.id
            where d.media_type='application/pdf' and d.retrieval_status in
            ('metadata_only','image_only_needs_text','index_failed') group by d.id order by d.id"""):
            match = [dict(id=k, status=s,pages=p,text_pages=t,reason=reason or '')
                     for k,s,p,t,reason in prior.execute("""select id,retrieval_status,pages,text_pages,
                     json_extract(metadata_json,'$.processing_reason') from documents where sha256=?""",(sha,))]
            docs[doc]=dict(member=member,sha=sha,title=json.loads(metadata)['catalog_title'],status=status,
                           resident_pages=n,resident_nonblank=nonempty,cache=sha+'.json' in keys,
                           research_passages=counts[doc],same_hash=match)
    return docs


def prepare(root, library, docs, selected):
    """A candidate is never a published excerpt, including when text already exists."""
    pages = {}
    publishers = read(root/'publishers.json')
    with ZipFile(root/'official-sources.zip') as archive, connection(library) as prior:
        for key, selection in selected.items():
            meta = docs[key]
            sha = meta['sha']
            check(selection['sha']==sha==publishers[key]['sha256'] and
                  meta['member']==key+'.pdf' and publishers[key]['mime']=='application/pdf',key)
            raw = archive.read(meta['member'])
            check(sha256(raw).hexdigest()==sha,'Changed original')
            with pymupdf.open(stream=raw,filetype='pdf') as doc:
                for number in selection['pages']:
                    check(1<=number<=len(doc),'Invalid physical page')
                    candidates = []
                    for src in meta['same_hash']:
                        if src['status']!='reviewed_ocr_excerpt_indexed':
                            continue
                        for text, in prior.execute('select raw_text from pages where document_id=? and page=?',
                                                   (src['id'],number)):
                            if text.strip():
                                candidates.append(text)
                    page = doc[number-1]
                    native = page.get_text().strip()
                    pages[f'{key}/{number}']=dict(member=meta['member'],sha=sha,page=number,total=len(doc),
                        reviewed=candidates,native=native,images=len(page.get_images()),needs_visual_check=True)
    return pages


if __name__=='__main__':
    root,library,selection=map(Path,sys.argv[1:])
    start=time.monotonic()
    docs=inventory(root,library)
    elapsed=time.monotonic()-start
    save(folder/'inventory.json',docs)
    for status in sorted({d['status'] for d in docs.values()}):
        group=[d for d in docs.values() if d['status']==status]
        print(status,len(group),'research indexed',sum(bool(r['research_passages']) for r in group),
              'cache',sum(r['cache'] for r in group),'nonblank',sum(r['resident_nonblank'] for r in group),
              'prior',Counter(s['status'] for r in group for s in r['same_hash']))
    start=time.monotonic()
    pages=prepare(root,library,docs,read(selection))
    seconds=time.monotonic()-start
    print(f'Inventory {elapsed:.3f}s, selected page preparation {seconds:.3f}s')
    save(folder/'candidates.json',pages)
    for k,v in pages.items():
        print(k,'native chars',len(v['native']),'reviewed',v['reviewed'])
