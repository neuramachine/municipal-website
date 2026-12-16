"""Cross-check published references against immutable originals and render physical pages."""
from collections import defaultdict,Counter
import hashlib
import json
from pathlib import Path
import time
import zipfile


def references(root):
    refs=defaultdict(set)
    def walk(item,where):
        if isinstance(item,list):
            for index,v in enumerate(item):
                walk(v,where+'.'+str(index))
        elif isinstance(item,dict):
            where=str(item.get('id') or where)
            source=item.get('source')
            sha=(item.get('document_sha256') or item.get('sha') or item.get('sha256')
                 or (source.get('sha') if isinstance(source,dict) else None))
            if isinstance(sha,str) and len(sha)==64:
                for field in ('physical_pages','pages','primary_page','page','physical_page'):
                    pages=item.get(field) or []
                    for page in pages if isinstance(pages,list) else [pages]:
                        if str(page).isdigit():
                            refs[sha,int(page)].add(where)
                if not any(item.get(k) for k in ('physical_pages','pages','page')):
                    refs[sha,1].add(where)
            for k,v in item.items():
                walk(v,where+'.'+k)
    for path in sorted(root.glob('*.json')):
        walk(json.loads(path.read_bytes()),path.stem)
    return refs


def render(root,out):
    import pymupdf as pdf
    pdf.TOOLS.mupdf_display_warnings(False)
    pdf.TOOLS.mupdf_display_errors(False)
    refs=references(root)
    groups=defaultdict(set)
    for h,p in refs:
        groups[h].add(p)
    counts=Counter()
    with zipfile.ZipFile(root/'official-sources.zip') as z,(out/'pages.jsonl').open('x') as log:
        archive={Path(name).stem:name for name in z.namelist()}
        publishers=json.loads((root/'publishers.json').read_bytes())
        def record(row):
            counts[row['status']]+=1
            print(json.dumps(row,ensure_ascii=False),file=log,flush=True)
        for key,pin in publishers.items():
            h=pin['sha256']
            row=dict(doc=key,sha=h,mime=pin['mime'],attempt=1)
            try:
                data=z.read(archive[key])
                if hashlib.sha256(data).hexdigest()!=h:
                    raise ValueError('archive hash mismatch')
                if pin['mime']!='application/pdf':
                    record(dict(row,status='PASS',check='archive'))
                    continue
                pdf.TOOLS.mupdf_warnings()
                with pdf.open(stream=data,filetype='pdf') as doc:
                    warning=pdf.TOOLS.mupdf_warnings()
                    # Include the first page of every published PDF, even if no
                    # specific page was supplied with its outbound link.
                    for n in sorted(groups[h]|{1}):
                        r=dict(row,page=n,total=len(doc),refs=sorted(refs[h,n]))
                        start=time.monotonic()
                        try:
                            if not 1<=n<=len(doc):
                                raise ValueError('physical page outside file')
                            page=doc[n-1]
                            scale=900/max(page.rect.width,page.rect.height)
                            pix=page.get_pixmap(matrix=pdf.Matrix(scale,scale),colorspace=pdf.csGRAY)
                            warn=pdf.TOOLS.mupdf_warnings()
                            hi=pix.is_unicolor
                            r.update(width=pix.width,height=pix.height,render=hashlib.sha256(pix.samples).hexdigest(),
                                     warnings=[s for s in (warning,warn) if s],blank=bool(hi))
                            r.update(status='BLOCKED' if r['warnings'] or r['blank'] else 'PASS')
                        except Exception as e:
                            r.update(status='FAIL',error=str(e)[:200],warnings=pdf.TOOLS.mupdf_warnings())
                        record(dict(r,ms=round(1000*(time.monotonic()-start))))
            except Exception as e:
                record(dict(row,status='FAIL',error=str(e)[:220]))
        known={p['sha256'] for p in publishers.values()}
        for h in sorted(groups.keys()-known):
            copy=root/'web-copies'/(h+'.txt')
            valid=copy.exists() and hashlib.sha256(copy.read_bytes()).hexdigest()==h
            record(dict(sha=h,check='unregistered or web',status='PASS' if valid else 'BLOCKED',pages=sorted(groups[h])))
    print(counts)


if __name__=='__main__':
    import sys
    render(*map(Path,sys.argv[1:]))
