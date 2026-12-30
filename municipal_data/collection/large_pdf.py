"""Bounded original-page views for large PDFs. Keep existing renderer receipts intact."""
import base64
import json
from pathlib import Path
import subprocess
import sys

import ledger as L
import review_source


def prepare(item,doc,total=0,pages=(),*,region=0):
    if Path(item['path']).stat().st_size<=L.NORMAL_BYTES:
        return review_source.prepare(item,doc,total,pages,region=region)
    L.require(doc['extension']=='.pdf','Large originals must be PDFs')
    args=[sys.executable,'-B',str(Path(__file__).resolve()),str(L.original(item)),item['sha'],
          str(total),str(region),*map(str,pages)]
    proc=subprocess.run(args,capture_output=True,timeout=95)
    L.require(proc.returncode==0,'Large PDF inspection failed. Check page range and original.')
    return json.loads(proc.stdout)


def render(path,sha,total,region,*pages):
    import pymupdf
    L.require(path.stat().st_size<=L.PDF_BYTES and L.digest(path)==sha,'Large PDF missing or changed')
    with pymupdf.open(path,filetype='pdf') as pdf:
        L.require(not pdf.needs_pass and 0<len(pdf)<=1500,'Locked or oversized PDF')
        if total==-1:
            return dict(pages=len(pdf))
        L.require(total==len(pdf) and 0<len(pages)<=review_source.MAX_PAGES
                  and all(1<=n<=total for n in pages)
                  and (not region or len(pages)==1 and 1<=region<=9),'Invalid PDF view')
        images=[]
        for n in pages:
            page=pdf[n-1]
            w,h=page.rect.width,page.rect.height
            L.require(0<min(w,h)<=max(w,h)<40000,'Unusable page dimensions')
            clip=page.rect
            if region:
                y,x=divmod(region-1,3)
                clip=pymupdf.Rect(w*x/4,h*y/4,w*(x+2)/4,h*(y+2)/4)
            scale=min(6 if region else 3,1900/max(clip.width,clip.height))
            pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=clip if region else None,alpha=False,annots=True)
            images.append(base64.b64encode(pix.tobytes('jpeg',jpg_quality=90)).decode())
            L.require(sum(map(len,images))<=review_source.MAX_IMAGES,'Rendered pages exceed view limit')
    L.require(L.digest(path)==sha,'Original changed during inspection')
    return dict(images=images)


if __name__=='__main__':
    import os
    output=os.fdopen(os.dup(1),'wb')
    os.dup2(2,1)
    output.write(L.encode(render(Path(sys.argv[1]),sys.argv[2],*map(int,sys.argv[3:]))).encode())
