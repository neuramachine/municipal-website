"""Read-only views of captured text. Always resolve IDs through the ledger or catalogue."""
from contextlib import closing
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import threading
import unicodedata

import ledger as L
import process

_table_slot = threading.Lock()

def visible(db, item):
    return item['step'] not in ('inspect','prior_review') and item['stage'] not in ('held','failed') and not db.execute(
        "SELECT 1 FROM documents WHERE sha256=? AND retrieval_status='sealed_not_opened'",(item['sha'],)).fetchone()

def availability(item):
    if item['step'] in ('inspect','prior_review') or item['stage'] in ('held','failed'):
        return ''
    if item['extraction']:
        return 'candidate'
    return 'archive' if item['doc'] and item['step']=='done' else ''

def load(db,q,original=False):
    L.require(('item' in q)!=('doc' in q),'Choose one document.')
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        item=None
        if 'item' in q:
            item=L.get(db,'items',int(q['item']))
            if original and item['step']=='review_failed' and item['stage']=='held':
                from batch_candidate import approval
                approval.held_review(db,item)
                return L.original(item),item['sha']
            L.require(visible(arc,item),'Document on hold.')
            if original:
                return L.original(item),item['sha']
            if item['extraction']:
                path=Path(item['extraction']).resolve()
                L.require(path.is_relative_to(L.STATE.resolve()) and path.suffix=='.json','Invalid extraction path.')
                doc=process.candidate(item)
                return dict(city=item['city'],title=item['title'],kind='candidate',step=item['step'],
                            stored=bool(item['doc']),packet=doc)
        row=arc.execute("""SELECT municipality,sha256,source_path,retrieval_status,text_pages,
                      json_extract(metadata_json,'$.publisher_title') title
                      FROM documents WHERE id=?""",(item['doc'] if item else q['doc'],)).fetchone()
        L.require(row and row['retrieval_status']!='sealed_not_opened' and
                  (not item or (item['sha']==row['sha256'] and item['city']==row['municipality'])),
                  'No accessible matching archive document.')
        path=Path(row['source_path']).resolve()
        if original:
            L.require(path.is_relative_to(L.DATA.resolve()) and path.is_file() and L.digest(path)==row['sha256'],
                      'Archive original unavailable or changed.')
            return path,row['sha256']
        L.require(row['text_pages'],'No archived text available yet.')
        sections={str(r[0]):r[1] or '' for r in arc.execute(
            'SELECT page,raw_text FROM pages WHERE document_id=? ORDER BY page',(item['doc'] if item else q['doc'],))}
        return dict(city=row['municipality'],title=row['title'] or path.name,kind='archive',
                    step=row['retrieval_status'],stored=True,
                    packet=dict(sha256=row['sha256'],extension=path.suffix.lower(),sections=sections,
                                empty=[int(k) for k,v in sections.items() if not v.strip()],locators={}))

def review_page(db,q):
    """Render one page of a captured original for local operator inspection."""
    import reclassify, review_source
    from batch_candidate import approval
    item=L.get(db,'items',int(q['item']))
    page=int(q['page'])
    L.require(item['revision']==int(q['revision']),'Review changed. Reopen the review queue.')
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        if item['stage']=='held':
            L.require(reclassify.eligible(db,arc,item),'Original unavailable for inspection.')
            process.capture(db,item)
            if item['step']=='review_failed':
                approval.inspect_original(db,item)
        else:
            L.require(item['step'] in ('merge','meeting_skip','rejected','approved_storage','done','recover')
                      and visible(arc,item),'Original unavailable for inspection.')
    path=L.original(item)
    with path.open('rb') as stream:
        pdf=stream.read(5)==b'%PDF-'
    if pdf:
        import large_pdf
        doc=dict(extension='.pdf',sections={})
        pages=large_pdf.prepare(item,doc,total=-1)['pages']
        L.require(1<=page<=pages,'Invalid page number.')
        image=large_pdf.prepare(item,doc,pages,[page])['images'][0]
    elif item['stage']!='held':
        return dict(attachment=True)
    else:
        ext=process.candidate(item)['extension']
        L.require(ext in review_source.OFFICE,'This held file format has no inline preview.')
        images=review_source.prepare(item,dict(extension=ext,sections={}))['images']
        pages=len(images)
        L.require(1<=page<=pages,'Invalid page number.')
        image=images[page-1]
    L.require(L.get(db,'items',item['id'])==item,'Review changed. Reopen the review queue.')
    return dict(page=page,pages=pages,image=image)


def original_bytes(db,q):
    path,digest=load(db,q,True)
    raw=path.read_bytes()
    L.require(L.sha(raw)==digest,'Original changed.')
    return raw

def tables(db,q):
    section=int(q['section'])
    data=load(db,q)['packet']
    L.require(str(section) in data['sections'],'Unknown section.')
    if data['extension']=='.csv':
        sample=data['sections'][str(section)]
        try:
            dialect=csv.Sniffer().sniff(sample[:8192],delimiters=',;\t|')
        except csv.Error:
            dialect='excel'
        grid=list(csv.reader(io.StringIO(sample),dialect))
        return [grid]
    L.require(data['extension']=='.pdf','Select a PDF or CSV.')
    # PDF tables are an optional view. They never replace source text or verified evidence.
    path,digest=load(db,q,True)
    with _table_slot:
        extraction=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),str(path),digest,str(section)],
                                  capture_output=True,timeout=25)
    L.require(extraction.returncode==0,'Could not read tables on this page. Inspect the original.')
    return json.loads(extraction.stdout)

def rtl_cell(page,rect,default):
    """MuPDF's table grid is in physical x order. Rebuild RTL lines by glyph
    position for display only. Keep embedded numbers and Latin runs left-to-right."""
    if not rect or not default or not any(unicodedata.bidirectional(c) in ('R','AL') for c in default):
        return default
    blocks=page.get_text('rawdict',clip=rect,flags=0)['blocks']
    return process.rtl_lines(blocks,default)

def table_grid(page,table):
    return [[rtl_cell(page,rect,value) for rect,value in zip(row.cells,values,strict=True)]
            for row,values in zip(table.rows,table.extract(),strict=True)]

if __name__=='__main__':
    # Keep library notices (including native PDF diagnostics) out of the JSON pipe.
    import os
    output=os.fdopen(os.dup(sys.stdout.fileno()),'wb')
    os.dup2(sys.stderr.fileno(),sys.stdout.fileno())
    import pymupdf
    raw=Path(sys.argv[1]).read_bytes()
    L.require(L.sha(raw)==sys.argv[2],'Original changed.')
    with pymupdf.open(stream=raw,filetype='pdf') as pdf:
        page=pdf[int(sys.argv[3])-1]
        grids=[table_grid(page,table) for table in page.find_tables().tables]
        output.write(L.encode(grids).encode())
