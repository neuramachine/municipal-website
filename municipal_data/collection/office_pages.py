"""Isolated Office printing with bounded PDF rendering and per-page receipts."""
import base64
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import ledger as L
import review_source as source


def print_original(path,ext,digest,folder):
    """Called in a child process. Never execute macros or change the publisher file."""
    L.require(ext in source.OFFICE and path.stat().st_size<=80000000 and L.digest(path)==digest,
              'Office original too large or changed.')
    pdf=source.printable(path,ext,folder,{})
    printed=L.digest(pdf)
    count=source.render(pdf,'.pdf',printed,-1)['pages']
    # Each output page has an absolute number, independent of the text extractor's units.
    manifest={}
    width=min(6,source.MAX_PAGES)
    for first in range(1,count+1,width):
        pages=range(first,min(first+width,count+1))
        group=source.render(pdf,'.pdf',printed,count,*pages)
        for n,image in zip(pages,group['images'],strict=True):
            data=base64.b64decode(image,validate=True)
            (folder/f'{n}.jpg').write_bytes(data)
            manifest[f'p{n}.image']=dict(page=n,office_sha256=L.sha(data))
    L.require(L.digest(path)==digest,'Office original changed during rendering.')
    return manifest


_active=ContextVar('office_print',default=None)


@contextmanager
def session():
    """Share a single temporary print across the two readers, replay and approval."""
    if _active.get() is not None:
        yield
        return
    with ExitStack() as stack:
        token=_active.set((stack,{}))
        try:
            yield
        finally:
            _active.reset(token)


@contextmanager
def printed(item,ext):
    path=L.original(item)
    key=(item['sha'],ext)
    with ExitStack() as local:
        stack,cache=_active.get() or (local,{})
        if key not in cache:
            folder=Path(stack.enter_context(tempfile.TemporaryDirectory()))
            command=[sys.executable,'-B',str(Path(__file__).resolve()),str(path),ext,item['sha'],str(folder)]
            proc=subprocess.run(command,capture_output=True,timeout=300)
            if proc.returncode:
                lines=proc.stderr.decode(errors='replace').splitlines()
                raise ValueError('Source preparation failed. '+(lines[-1][:300] if lines else 'Office print unavailable.'))
            cache[key]=(folder,json.loads(proc.stdout))
        yield cache[key]


def read(folder,manifest,views):
    images={}
    for key,view in views.items():
        L.require(key in manifest and isinstance(view,dict) and type(view.get('page')) is int
                  and view==manifest[key],'Office page or rendering changed.')
        data=(folder/f"{manifest[key]['page']}.jpg").read_bytes()
        L.require(L.sha(data)==view['office_sha256'],'Office page changed during inspection.')
        images[key]=base64.b64encode(data).decode()
    L.require(sum(map(len,images.values()))<=source.MAX_IMAGES,'Large rendered original needs scoped review.')
    return images


def prepare(item,ext):
    with printed(item,ext) as (folder,manifest):
        # Retain the original compact packet format for existing short reviews.
        if len(manifest)<=source.MAX_PAGES and sum(
                4*(((folder/f'{n}.jpg').stat().st_size+2)//3) for n in range(1,len(manifest)+1))<=source.MAX_IMAGES:
            return read(folder,manifest,manifest)
        return {key:dict(view) for key,view in manifest.items()}


def materialize(item,packet,views):
    L.require(0<len(views)<=source.MAX_PAGES,'Invalid Office page group.')
    with printed(item,packet['format']) as (folder,manifest):
        L.require(len(manifest)==packet['coverage']['pages'] and manifest==packet['images'],
                  'Office pagination or content changed. Recheck the original.')
        return read(folder,manifest,views)


def preview(item,ext,page):
    with printed(item,ext) as (folder,manifest):
        L.require(type(page) is int and 1<=page<=len(manifest),'Invalid page number.')
        key=f'p{page}.image'
        return len(manifest),read(folder,manifest,{key:manifest[key]})[key]


if __name__=='__main__':
    import os
    output=os.fdopen(os.dup(sys.stdout.fileno()),'wb')
    os.dup2(sys.stderr.fileno(),sys.stdout.fileno())
    output.write(L.encode(print_original(Path(sys.argv[1]),sys.argv[2],sys.argv[3],Path(sys.argv[4]))).encode())
