"""Extraction candidates only. A missing text layer is never a classification."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from xml.etree import ElementTree
from zipfile import ZipFile

if __name__ == '__main__':
    # Reserve the parent's result stream before importing document libraries.
    # Redirect fd 1 too, so native diagnostics and child processes cannot
    # interleave bytes with the result, including during interpreter shutdown.
    result_stream = os.fdopen(os.dup(sys.stdout.fileno()), 'wb')
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())

import ledger as L
from acquire import detect_format
from document_investigation import pdf_text, rtl_lines
from formats_2020 import identify_extra, pptx_pages, xlsx_pages

def capture(db, item, *, check_catalogue=False):
    proof = db.execute('SELECT proof FROM links WHERE item=? AND city=? AND url=?',
                       (item['id'],item['city'],item['url'])).fetchone()
    L.require(proof,'Missing publisher pointer')
    link = json.loads(proof[0])
    receipt = link.get('capture')
    requested=item['url']
    rechecked=False
    if not receipt:
        L.require(link.get('transfer_receipt'),'Missing publisher transfer receipt')
        saved = L.read(link['transfer_receipt'])
        if (item.get('origin')=='checkpoint' and isinstance(saved,dict)
                and 'capture' not in saved and saved.get('visible_catalogue_receipt')):
            import checkpoint_publication
            if (check_catalogue and item['step']=='process' and not db.execute(
                    "SELECT 1 FROM events WHERE entity='item' AND ref=? AND action='catalogue_rechecked'",
                    (item['id'],)).fetchone()):
                import catalogue_download
                # No database write lock during the public check. Only insert
                # a receipt for the exact unmodified pointer and original.
                verified=catalogue_download.verify(db,item,link)
                with L.worker_write(db):
                    db.execute('BEGIN IMMEDIATE')
                    current=L.get(db,'items',item['id'])
                    L.require(all(current[k]==item[k] for k in ('city','step','revision','url','sha','path'))
                              and db.execute('SELECT proof FROM links WHERE item=? AND city=? AND url=?',
                                  (item['id'],item['city'],requested)).fetchone()[0]==proof[0],
                              'Changed catalogue item')
                    L.event(db,'item',item['id'],'catalogue_rechecked',verified)
                    receipt=checkpoint_publication.catalogue_capture(db,item,link)
            else:
                receipt=checkpoint_publication.catalogue_capture(db,item,link)
            rechecked=True
        else:
            L.require(isinstance(saved,dict) and isinstance(saved.get('capture'),dict) and saved.get('observed_at'),
                      'Missing public capture evidence in transfer receipt. Verify the original download before classification.')
            receipt = dict(saved['capture'],observed_at=saved['observed_at'])
        if receipt.get('request_url')!=requested and not requested.isascii():
            import checkpoint_publication
            try:
                if checkpoint_publication.literal_request(item,link,saved):
                    requested=receipt['request_url']
            except (KeyError,TypeError,ValueError,AttributeError,OSError):
                pass  # The strict URL comparison below still applies.
    L.require(isinstance(receipt,dict) and receipt.get('authentication')=='none',
              'Download receipt does not establish public access without authentication.')
    L.require(rechecked==('catalogue_sha256' in receipt),'Unverified catalogue capture')
    L.require(receipt.get('http_status')==200 and receipt.get('sha256')==item['sha']
              and receipt.get('request_url')==requested and receipt.get('observed_at')
              and isinstance(receipt.get('path'),str) and Path(receipt['path']).resolve()==Path(item['path']).resolve(),
              'Public receipt, URL or original differs from the saved pointer')
    stamp=db.execute("""SELECT info FROM events WHERE entity='item' AND ref=?
                        AND action='storage_capture'""",(item['id'],)).fetchone()
    if stamp or 'listing' in receipt or any('authorization' in hop for hop in receipt.get('redirects',())):
        import delegated_storage
        L.require(stamp and json.loads(stamp[0])==dict(link_sha256=delegated_storage.digest(link)),
                  'Delegated capture changed')
        delegated_storage.verify_capture(db,item,link,receipt)
    return receipt

def pdf_pages(path, ocr):
    import pymupdf
    pages = []
    with pymupdf.open(path,filetype='pdf') as doc:
        L.require(not doc.needs_pass and 0<len(doc)<=1500,'Locked or very large PDF needs scoped reading')
        if ocr=='auto':
            # Automatic OCR is for scan-only PDFs. Leave mixed originals
            # and explicitly chosen page ranges under their existing workflow.
            ocr=[] if any(p.get_text('text').strip() for p in doc) else list(range(1,len(doc)+1))
        L.require(set(ocr)<=set(range(1,len(doc)+1)), 'Requested OCR page is outside the document')
        for i,p in enumerate(doc,1):
            text = p.get_text('text')
            if i in ocr:
                engine = shutil.which('tesseract') or '/opt/homebrew/bin/tesseract'
                scale = min(3.25,3200/max(p.rect.width,p.rect.height))
                pix = p.get_pixmap(matrix=pymupdf.Matrix(scale,scale),colorspace=pymupdf.csGRAY)
                out = subprocess.run([engine,'stdin','stdout','-l','heb+ara+eng'],
                    input=pix.tobytes('png'),capture_output=True,timeout=60,check=True,
                    env=dict(os.environ,OMP_THREAD_LIMIT='1'))
                text = out.stdout.decode()
            else:
                text=pdf_text(p,text)
            pages.append((i,text))
    return pages,ocr

def extract(path, media, ocr):
    L.require(path.stat().st_size<=L.PDF_BYTES,'Original needs a larger-file review')
    info = {}
    try:
        mime,ext = detect_format(path)
    except ValueError:
        if media in ('text/html','text/plain','text/csv'):
            mime,ext = media,{'text/html':'.html','text/plain':'.txt','text/csv':'.csv'}[media]
        else:
            mime,ext = identify_extra(path)
    L.require(ext=='.pdf' or path.stat().st_size<=L.NORMAL_BYTES,'Oversized non-PDF')
    L.require(not ocr or ext=='.pdf','OCR is for selected PDF pages only')
    if ext=='.pdf':
        pages,ocr = pdf_pages(path,ocr)
    elif ext=='.xlsx':
        pages,info = xlsx_pages(path)
    elif ext=='.pptx':
        pages,info = pptx_pages(path)
    elif ext=='.docx':
        with ZipFile(path) as z:
            L.require(z.getinfo('word/document.xml').file_size<=25_000_000,'Overlarge Word XML')
            doc = ElementTree.fromstring(z.read('word/document.xml'))
            # Include visible paragraph text, preserving paragraph addresses in the packet.
            pages = [(i,"".join(t.text or "" for t in p.findall(".//{*}t")))
                     for i,p in enumerate(doc.findall('.//{*}p'),1)]
            info = {'unit':'paragraph'}
    elif ext=='.xls':
        import xlrd
        from openpyxl.utils import get_column_letter
        book = xlrd.open_workbook(str(path),on_demand=True,ragged_rows=True)
        pages = []
        try:
            for i,name in enumerate(book.sheet_names(),1):
                sheet = book.sheet_by_index(i-1)
                L.require(sheet.nrows*sheet.ncols<=2_000_000,'Large XLS needs scoped ranges')
                lines = ['\t'.join(f'{get_column_letter(c+1)}{r+1}: {v}' for c,v in enumerate(sheet.row_values(r)) if v!='')
                         for r in range(sheet.nrows)] if not sheet.visibility else []
                pages.append((i,'\n'.join(lines)))
            info = {'sheets':book.sheet_names()}
        finally:
            book.release_resources()
    elif ext=='.html':
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(path.read_bytes(),'html.parser')
        for t in soup.select('script,style,template,nav,footer,form,noscript'):
            t.decompose()
        main = soup.select_one('article,main,[role=main]')
        L.require(main is not None,'No distinct article body. Check for a register or an error page.')
        pages = [(1,main.get_text('\n',strip=True))]
    elif ext in ('.csv','.txt'):
        text = path.read_text('utf-8-sig')
        L.require('\x00' not in text and not re.search(r'<(?:!doctype|html)\b',text[:800],re.I),
                  'Unexpected text response')
        pages = [(1,text)]
    elif ext in ('.doc','.rtf'):
        text = subprocess.run(['/usr/bin/textutil','-convert','txt','-stdout',str(path)],
                              capture_output=True,timeout=40,check=True).stdout.decode('utf8')
        pages = [(1,text)]
    else:
        raise ValueError('Unsupported format or separate image. Check the publisher original.')
    L.require(pages and sum(len(s) for _,s in pages)<=20_000_000,'Empty or overlarge extraction')
    return dict(sha256=L.digest(path),media=mime,extension=ext,ocr=ocr,locators=info,
                sections={str(i):s for i,s in pages},empty=[i for i,s in pages if not s.strip()])

def candidate(item):
    path = Path(item['extraction'])
    L.require(L.digest(path)==path.stem,'Extraction changed')
    doc = L.read(path)
    L.require(doc['sha256']==item['sha'],'Wrong extraction original')
    return doc

def process(db,item,ocr=(),*,check_catalogue=False):
    L.running()
    L.require(item['step'] in ('process','text_check','initial','repair') and not item['doc'],
              'Item cannot be processed in its current state')
    L.require(not item['owner'] or (item['expires'] or 0)<time.time(),'Review in progress')
    path = L.original(item)
    receipt = capture(db,item,check_catalogue=check_catalogue)
    # The opt-in reader can inspect scans directly. Keep any existing extraction unmodified.
    if ocr=='original' and item['extraction']:
        saved,doc=Path(item['extraction']),candidate(item)
    else:
        pages = [] if ocr in ('auto','original') else sorted(set(ocr))
        if item['extraction']:
            pages = sorted(set(candidate(item)['ocr'])|set(pages))
        L.require(len(pages)<=12,'Choose up to twelve source-checked scan pages per file')
        saved,doc=extract_candidate(item,path,'auto' if ocr=='auto' else pages)
    pages=doc['ocr']
    nonempty = len(doc['sections'])-len(doc['empty'])
    ready = nonempty or (ocr=='original' and doc['extension']=='.pdf')
    detail = f'{nonempty} of {len(doc["sections"])} sections have candidate text. Original review required.'
    with L.worker_write(db):
        L.change(db,item['id'],'processed','initial' if ready else 'text_check',detail,
                 extraction=str(saved),media=doc['media'])
        L.event(db,'item',item['id'],'extracted',dict(receipt=receipt,packet=str(saved),ocr=pages))
        if ready and item['years']=='[]':
            import meetings
            meetings.refresh(db,L.get(db,'items',item['id']))
        if not ready:
            L.problem(db,item['city'],'item',item['id'],'Text check',
                      'Inspect the original. OCR only genuine scanned text or table pages. Hold visual-only material.')
    return {'id':item['id'],'result':detail,'candidate':str(saved),'needs_text':not ready}

def extraction_result(raw, expected_sha, pages):
    L.require(raw.strip(), 'Extraction worker returned no result')
    L.require(raw.strip().startswith(b'{') and raw.strip().endswith(b'}'),
              'Extraction worker returned an incomplete or non-object response')
    try:
        doc = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError) as exc:
        raise ValueError('Extraction worker returned invalid JSON') from exc
    L.require(doc.get('sha256') == expected_sha, 'Original changed during reading')
    validate_extraction(doc, pages)
    return doc


def validate_extraction(doc, pages):
    sections = doc.get('sections')
    L.require(isinstance(sections, dict) and sections
              and all(isinstance(sections.get(str(i)), str) for i in range(1, len(sections)+1))
              and sum(map(len, sections.values())) <= 20_000_000,
              'Extraction worker returned invalid or missing sections')
    empty = doc.get('empty')
    ocr = doc.get('ocr')
    L.require(isinstance(empty, list) and all(type(n) is int for n in empty)
              and empty == [i for i in range(1, len(sections)+1) if not sections[str(i)].strip()]
              and isinstance(ocr, list) and all(type(n) is int and str(n) in sections for n in ocr)
              and (ocr in ([], list(range(1,len(sections)+1))) if pages == 'auto' else ocr == list(pages))
              and (not ocr or doc.get('extension') == '.pdf')
              and isinstance(doc.get('locators'), dict)
              and isinstance(doc.get('media'), str) and doc['media']
              and isinstance(doc.get('extension'), str) and doc['extension'].startswith('.'),
              'Extraction worker returned inconsistent page or format metadata')


def extract_candidate(item,path,pages):
    # An individual corrupt file or slow renderer must not take down the queue.
    command = [sys.executable,str(Path(__file__).resolve()),str(path),item['media'],L.encode(pages)]
    deadline = time.monotonic()+120+65*(1500 if pages=='auto' else len(pages))
    with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as child:
        try:
            while True:
                L.running()
                L.require(time.monotonic()<deadline,'Text extraction timed out')
                try:
                    stdout,stderr = child.communicate(timeout=.5)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            # A desk stop must not kill any other job or leave its reader behind.
            if child.poll() is None:
                child.kill()
                child.communicate()
        L.require(not child.returncode,'Extraction failed: '+stderr.decode(errors='replace')[-520:])
    doc = extraction_result(stdout,item['sha'],pages)
    return L.save_bytes(L.encode(doc).encode(),'.json'),doc

if __name__=='__main__':
    with result_stream:
        requested = json.loads(sys.argv[3])
        result = extract(Path(sys.argv[1]), sys.argv[2], requested)
        validate_extraction(result, requested)
        result_stream.write(L.encode(result).encode())

