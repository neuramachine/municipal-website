"""Isolated, bounded preparation of public originals for a source review."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile
from xml.dom import minidom
from xml.etree import ElementTree

import ledger as L

MAX_PAGES=24
MAX_TEXT=80000
MAX_IMAGES=22000000
OFFICE=('.docx','.xlsx','.pptx','.doc','.ppt','.xls','.rtf')

def static_workbook(path,copy,values):
    """Strip calculations only in a throwaway print copy, retaining the publisher's caches."""
    with zipfile.ZipFile(path) as book, zipfile.ZipFile(copy,'x',zipfile.ZIP_DEFLATED) as dest:
        names=book.namelist()
        L.require(len(names)==len(set(names))<=10000 and sum(p.file_size for p in book.infolist())<=100000000,
                  'Complex workbook needs scoped review.')
        L.require(not any(n.startswith(('xl/externalLinks/','xl/connections.xml','xl/vbaProject')) for n in names),
                  'Linked or active workbook needs separate review.')
        # Print layouts may round decimals. Give the reviewer original numeric
        # literals by cell as additional evidence, never as evidence of visibility.
        rels=ElementTree.fromstring(book.read('xl/_rels/workbook.xml.rels'))
        targets={r.attrib['Id']:r.attrib['Target'] for r in rels}
        visible={}
        for t in ElementTree.fromstring(book.read('xl/workbook.xml')).findall('.//{*}sheet'):
            if t.get('state','visible')=='visible':
                target=targets[next(v for k,v in t.items() if k.endswith('}id'))]
                visible[target.lstrip('/') if target.startswith('/') else 'xl/'+target]=t.get('name')
        for name in names:
            raw=book.read(name)
            if name.startswith('xl/worksheets/') and name.endswith('.xml'):
                L.require(len(raw)<=5000000 and b'<!DOCTYPE' not in raw,'Large or nonstandard sheet needs scoped review.')
                with minidom.parseString(raw) as sheet:
                    if name in visible:
                        cells={}
                        for cell in sheet.getElementsByTagNameNS('*','c'):
                            if cell.getAttribute('t') not in ('','n') or cell.parentNode.getAttribute('hidden') in ('1','true'):
                                continue
                            literals=cell.getElementsByTagNameNS('*','v')
                            if literals and literals[0].firstChild:
                                cells[cell.getAttribute('r')]=literals[0].firstChild.nodeValue
                        values[visible[name]]=cells
                    formulas=list(sheet.getElementsByTagNameNS('*','f'))
                    for f in formulas:
                        cell=f.parentNode
                        cached=cell.getElementsByTagNameNS('*','v')
                        L.require(cell.localName=='c' and cell.getAttribute('t')!='e' and len(cached)==1
                                  and cached[0].firstChild and cached[0].firstChild.nodeValue.strip(),
                                  'Missing or invalid saved formula result. Inspect the original workbook.')
                        cell.removeChild(f)
                    if formulas:
                        raw=sheet.toxml(encoding='UTF-8')
            dest.writestr(name,raw)

def printable(path,ext,tmp,values):
    if ext=='.pdf':
        return path
    L.require(ext in OFFICE,'This format needs separate source review.')
    L.require(ext!='.xls','Legacy workbooks need an independent check of cached values.')
    exe=shutil.which('soffice') or str(Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override/soffice')
    profile=tmp/'profile'
    (profile/'user').mkdir(parents=True)
    (profile/'user/registrymodifications.xcu').write_text(
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item></oor:items>')
    copy=tmp/('source'+ext)
    if ext=='.xlsx':
        static_workbook(path,copy,values)
    else:
        shutil.copyfile(path,copy)
    subprocess.run([exe,'-env:UserInstallation='+profile.as_uri(),'--headless','--norestore',
                    '--convert-to','pdf','--outdir',str(tmp),str(copy)],timeout=70,capture_output=True,check=True)
    L.require((tmp/'source.pdf').exists(),'Print conversion failed. Review the original.')
    return tmp/'source.pdf'

def render(path,ext,digest,total=0,*pages,region=0):
    import pymupdf
    L.require(path.stat().st_size<=80000000 and L.digest(path)==digest,'Source too large or changed.')
    if ext in ('.csv','.txt'):
        L.require(path.stat().st_size<=MAX_TEXT,'Long text needs scoped review.')
        return dict(text=path.read_text(encoding='utf-8-sig'),images=[])
    with tempfile.TemporaryDirectory() as folder:
        values={}
        pdf=printable(path,ext,Path(folder),values)
        with pymupdf.open(pdf,filetype='pdf') as doc:
            if total==-1:
                L.require(ext=='.pdf' and not doc.needs_pass and 0<len(doc)<=1500,'Unreadable or oversized PDF.')
                return dict(pages=len(doc))
            if total:
                L.require(ext=='.pdf' and len(doc)==total<=1500 and not doc.needs_pass and
                          0<len(pages)<=MAX_PAGES and all(1<=n<=total for n in pages),
                          'Source page count changed or invalid section.')
            else:
                pages=range(1,len(doc)+1)
                L.require(not doc.needs_pass and 0<len(doc)<=MAX_PAGES,
                      'Locked or over 24 rendered pages. Assign a full source review separately.')
            images=[]
            native={}
            scanned=[]
            for number in pages:
                page=doc[number-1]
                if total and ext=='.pdf':
                    # Use only text from the exact page rendered below.
                    try:
                        text=page.get_text()
                        native[str(number)]=text if len(text.encode())<=MAX_TEXT else ''
                        # A selectable heading can sit above a full scanned
                        # table. Do not let the heading stand in for the body.
                        if len(text.strip())<500 and any(
                                (pymupdf.Rect(image['bbox'])&page.rect).get_area()>=.35*page.rect.get_area()
                                for image in page.get_image_info()):
                            scanned.append(number)
                    except (RuntimeError,ValueError):
                        native[str(number)]=''
                w,h=page.rect.width,page.rect.height
                L.require(0<min(w,h)<=max(w,h)<40000,'Unusable page dimensions.')
                clip=page.rect
                if region:
                    # Nine overlapping half-page views, rendered from the PDF
                    # itself. Keep the pixel bound of a normal full-page view.
                    L.require(total and len(pages)==1 and 1<=region<=9,'Invalid PDF region.')
                    y,x=divmod(region-1,3)
                    clip=pymupdf.Rect(w*x/4,h*y/4,w*(x+2)/4,h*(y+2)/4)
                scale=min(6 if region else 3,1900/max(clip.width,clip.height))
                pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=clip if region else None,alpha=False,annots=True)
                images.append(base64.b64encode(pix.tobytes('jpeg',jpg_quality=90)).decode())
                L.require(sum(map(len,images))<=MAX_IMAGES,'Large rendered original needs scoped review.')
            L.require(L.digest(path)==digest,'Original changed during rendering.')
            return dict(images=images,text='',workbook=values,native=native,scanned=scanned)

def prepare(item,doc,total=0,pages=(),*,region=0):
    path=L.original(item)
    L.require(len(L.encode(doc['sections']).encode())<=MAX_TEXT,'Over 80 KB of text. Use scoped source review.')
    command=[sys.executable,'-B',str(Path(__file__).resolve()),str(path),doc['extension'],item['sha'],str(total),*map(str,pages)]
    if region:
        L.require(type(region) is int and 1<=region<=9 and total>0 and len(pages)==1,'Invalid PDF region.')
        command.append('--region='+str(region))
    proc=subprocess.run(command,capture_output=True,timeout=95)
    if proc.returncode:
        lines=proc.stderr.decode(errors='replace').splitlines()
        raise ValueError('Source preparation failed. '+(lines[-1][:300] if lines else 'Inspect original.'))
    return json.loads(proc.stdout)

if __name__=='__main__':
    # Keep library notices (including native PDF diagnostics) out of the JSON pipe.
    import os
    output=os.fdopen(os.dup(sys.stdout.fileno()),'wb')
    os.dup2(sys.stderr.fileno(),sys.stdout.fileno())
    region=int(sys.argv.pop().split('=')[1]) if sys.argv[-1].startswith('--region=') else 0
    output.write(L.encode(render(Path(sys.argv[1]),sys.argv[2],sys.argv[3],*map(int,sys.argv[4:]),region=region)).encode())
