"""Read the research relationships first. Open only the authorized approved pages."""
from collections import defaultdict,Counter
import json,sys
from pathlib import Path
from zipfile import ZipFile
from hashlib import sha256
import pymupdf
folder=Path(__file__).resolve().parent
site=folder.parents[1]
sys.path.insert(0,str(folder.parent/'pdf-recovery'))
from recover import save,read,connection,check


def select(root,stats=None):
    old=folder.parent/'pdf-recovery'
    missing={k:v for k,v in read(old/'inventory.json').items() if not v['research_passages']
             and k not in read(old/'selection.json')}
    refs=defaultdict(dict)
    with connection(root/'research.sqlite3') as db:
        for kind,key,details in db.execute("select kind,id,details from items where kind!='source'"):
            for d,pp in json.loads(details).get('links',[]):
                if d in missing:
                    refs[d][kind+'/'+key]=pp
    pub=read(root/'publishers.json')
    group={}
    for d in sorted(refs):
        meta=missing[d]
        if set(p for nums in refs[d].values() for p in nums)!={1}:
            continue
        if not meta['title'].startswith(('היתר ','אישור תחילת עבודות')):
            continue
        check(pub[d]['sha256']==meta['sha'] and meta['member']==d+'.pdf' and pub[d]['mime']=='application/pdf',d)
        group[d]=dict(member=meta['member'],sha=meta['sha'],page=1,title=meta['title'],
                      publisher=pub[d]['source_version']['publisher_sha256'],links=refs[d])
    if stats is not None:
        stats.update(missing_before=len(missing),linked_before=len(refs))
    check(len(group)<=86,'Scope changed')
    print(len(missing),len(refs),len(group),Counter(r['title'].split()[0] for r in group.values()))
    return group


def inspect(root,group):
    with ZipFile(root/'official-sources.zip') as archive:
        for d,r in group.items():
            raw=archive.read(r['member'])
            check(sha256(raw).hexdigest()==r['sha'],d)
            with pymupdf.open(stream=raw,filetype='pdf') as pdf:
                r.update(page_count=len(pdf),native_chars=len(pdf[0].get_text().strip()))
    return group


if __name__=='__main__':
    root=Path(sys.argv[1])
    docs=inspect(root,select(root))
    print(Counter((r['native_chars'],r['page_count']) for r in docs.values()))
    save(folder/'sources.json',docs)
