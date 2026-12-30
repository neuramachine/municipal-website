"""Bind proof and citation hints to originals. No classification or reference labels."""
import base64
from collections import Counter
from pathlib import Path
import re
import tempfile
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import ledger as L
import process
import review_source


def word_literals(path):
    """Read only simple body paragraphs, retaining the extractor's paragraph numbering."""
    with ZipFile(path) as z:
        L.require(z.getinfo('word/document.xml').file_size<=25_000_000,'Overlarge Word XML')
        tree=ET.fromstring(z.read('word/document.xml'))
    ns='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    plain=set(tree.findall(ns+'body/'+ns+'p'))
    result={}
    for n,p in enumerate(tree.findall('.//{*}p'),1):
        if p not in plain or any(e.tag not in (ns+'pPr',ns+'r') for e in p):
            continue
        if any(e.tag not in (ns+'rPr',ns+'t') for r in p.findall(ns+'r') for e in r):
            continue
        if any(e.tag in (ns+'vanish',ns+'webHidden',ns+'specVanish') for e in p.iter()):
            continue
        text=''.join(e.text or '' for e in p.findall(ns+'r/'+ns+'t')).strip()
        if text:
            result[str(n)]=text
    return result


def printed_lines(literals,pages):
    """Find the complete paragraph as contiguous full print lines, exactly once."""
    lines=[[' '.join(s.split()) for s in page.splitlines() if s.strip()] for page in pages]
    found={}
    for key,text in literals.items():
        if sum(c.isalnum() for c in text)<3:
            continue
        needle=' '.join(text.split())
        hits=[]
        for page,rows in enumerate(lines,1):
            for j,row in enumerate(rows):
                if not needle.startswith(row):
                    continue
                value=row
                end=j
                while len(value)<len(needle) and end+1<len(rows):
                    end+=1
                    value+=' '+rows[end]
                if value==needle:
                    hits.append(dict(page=page,first_line=j+1,last_line=end+1))
        if len(hits)==1:
            found[key]=hits[0]
    return found


def word_evidence(path,p):
    """Check the actual print raster before associating a paragraph with a page."""
    import pymupdf
    literals=word_literals(path)
    pages=[]
    with tempfile.TemporaryDirectory() as folder:
        pdf=review_source.printable(path,'.docx',Path(folder),{})
        with pymupdf.open(pdf,filetype='pdf') as doc:
            L.require(len(doc)==len(p['images'])<=review_source.MAX_PAGES,'Print pagination changed')
            for n,page in enumerate(doc,1):
                scale=min(3,1900/max(page.rect.width,page.rect.height))
                pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=page.rect,alpha=False,annots=True)
                image=base64.b64encode(pix.tobytes('jpeg',jpg_quality=90)).decode()
                L.require(p['images'].get(f'p{n}.image')==image,'DOCX print evidence changed')
                pages.append(process.pdf_text(page,page.get_text()))
    # Long, split or complex paragraphs still need the original visual review.
    full={str(a['unit']):a['refs'][0] for a in p['atoms'].values()
          if a.get('kind')=='paragraph' and len(a['refs'])==1
          and literals.get(str(a['unit']))==p['spans'].get(a['refs'][0])}
    counts=Counter(' '.join(text.split()) for text in literals.values())
    located=printed_lines({k:literals[k] for k in full if counts[' '.join(literals[k].split())]==1},pages)
    locators={full[k]:v['page'] for k,v in located.items()}
    evidence={}
    for k in p['excerpts']:
        if k in literals and len(literals[k])<=1600:
            evidence[k]=dict(xml=literals[k],printed=located.get(k))
    return dict(print_locators=locators,word_evidence=evidence)


def layout_risk(text,spatial):
    """Only prioritize local glyph-order changes. Column order is often ambiguous."""
    compact=lambda s:''.join(c for c in s if c.isalnum())
    x,y=compact(text),compact(spatial)
    if x==y or sorted(x)!=sorted(y):
        return None
    if re.findall(r'\d+',text)!=re.findall(r'\d+',spatial):
        return 'number order'
    i=next(j for j in range(len(x)) if x[j]!=y[j])
    j=next(j for j in reversed(range(len(x))) if x[j]!=y[j])
    if j-i<6:
        return 'character order'


def pdf_focus(page,text,ocr):
    """Send small, source-localized leads for visual checking. Never substitute reconstructed text."""
    import pymupdf
    if ocr:
        return [dict(check='OCR numbers, units and row alignment',page_view='full')]
    if not any(unicodedata.bidirectional(c) in ('R','AL') for c in text):
        return []
    hits=[]
    for block in page.get_text('rawdict',flags=pymupdf.TEXTFLAGS_TEXT)['blocks']:
        s='\n'.join(''.join(c['c'] for span in line['spans'] for c in span['chars'])
                    for line in block['lines']).strip()
        if not s or len(s)>220 or text.count(s)!=1:
            continue
        risk=layout_risk(s,process.rtl_lines([block],s))
        if risk:
            hits.append(dict(check=risk,excerpt=s))
    return sorted(hits,key=lambda h:h['check']!='number order')[:3]


def enrich(p,path):
    """Run once before sealing a new plan, never at response resolution."""
    if p['format'] not in ('.pdf','.docx') or p['format']=='.pdf' and not p['excerpts']:
        return p
    L.require(L.digest(path)==p['bound']['sha'],'Wrong fidelity original')
    if p['format']=='.docx':
        extra=word_evidence(path,p)
    else:
        import pymupdf
        focus={}
        with pymupdf.open(path,filetype='pdf') as doc:
            L.require(len(doc)==p['coverage']['units'],'Changed PDF pagination')
            for key,text in p['excerpts'].items():
                n=int(key)
                L.require(1<=n<=len(doc) and p['proof_images'].get(f'p{n}.image')==dict(page=n),
                          'Wrong proof page')
                items=pdf_focus(doc[n-1],text,key in set(map(str,p['coverage']['ocr'])))
                if items:
                    focus[key]=items
        extra=dict(proof_focus=focus)
    L.require(L.digest(path)==p['bound']['sha'],'Changed fidelity original')
    return dict(p,**extra)
