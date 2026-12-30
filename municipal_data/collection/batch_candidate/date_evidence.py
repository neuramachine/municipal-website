"""Mechanical cross-checks only. Readers establish ownership and applicability."""
from datetime import date
from functools import lru_cache
import re
import shutil
import subprocess

import ledger as L
from . import contract as C

NUMERIC = re.compile(r'(?<!\d)(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})(?!\d)')


def graphic_page(item):
    """Locate a possible untranscribed date, never use the OCR digits as evidence.

    Searchable PDFs can contain separate raster stamps. Inspect at most two
    uncovered blocks on the boundary pages locally, without opening any URL.
    Return at most one physical page for independent visual verification.
    """
    import pymupdf
    engine=shutil.which('tesseract')
    if not engine:
        return
    remaining=2
    try:
        with pymupdf.open(L.original(item),filetype='pdf') as doc:
            for n in dict.fromkeys([1,len(doc)]):
                page=doc[n-1]
                if not page.get_text('text').strip():
                    continue
                candidates=[]
                for img in page.get_image_info():
                    box=page.rect & pymupdf.Rect(img['bbox'])
                    if (box.width>=64 and box.height>=22 and box.get_area()<.4*page.rect.get_area()
                            and not page.get_text('text',clip=box).strip()):
                        candidates.append(box)
                for box in sorted(candidates,key=lambda x:-x.get_area())[:remaining]:
                    L.running()
                    remaining-=1
                    scale=min(4,1400/max(box.width,box.height))
                    pixels=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=box,alpha=False)
                    # A stamp can mix signatures, names and a few isolated
                    # digits. Search just for numeric shapes in sparse text.
                    # No OCR value leaves this function or establishes a date.
                    result=subprocess.run([engine,'stdin','stdout','-l','eng','--psm','11',
                                           '-c','tessedit_char_whitelist=0123456789./-'],
                        input=pixels.tobytes('png'),capture_output=True,env={'OMP_THREAD_LIMIT':'1'},
                        timeout=5,check=True)
                    if NUMERIC.search(result.stdout.decode()):
                        return n
                if not remaining:
                    break
    except (OSError,RuntimeError,subprocess.SubprocessError,UnicodeError):
        # This is optional navigation. Do not replace the native text or
        # silently accept a changed original on a recognition failure.
        L.running()
        L.original(item)


def suspect_pages(excerpts):
    """Impossible calendar tokens route to inspection. Never correct digits here."""
    scores = {}
    for key, text in excerpts.items():
        tokens = NUMERIC.findall(text)
        errors = 0
        for d, _, m, y in tokens:
            try:
                # Allow leap days when the century is unspecified.
                date(int(y) if len(y)==4 else 2000+int(y),int(m),int(d))
            except ValueError:
                errors += len(y)
        if errors:
            scores[int(key)] = (sum(len(y)==4 for _,_,_,y in tokens), errors, len(tokens))
    return sorted(scores, key=lambda n: (*(-v for v in scores[n]), n))


def supplement(item, packet, *, replay=False, saved=None):
    """Bound CPU work to a single highest-risk page. Keep OCR as navigation,
    separate from citable native text and checked image evidence."""
    if packet.get('information_dates')!=6 or packet['format']!='.pdf':
        return
    pages = suspect_pages(packet['excerpts'])
    if not pages:
        return
    packet['date_warnings']=pages
    page=pages[0]
    if not replay:
        import local_ocr
        import pymupdf
        original=L.original(item)
        captured={}
        with pymupdf.open(original,filetype='pdf') as pdf:
            try:
                local_ocr.read_scans(pdf,item['sha'],[page],original=original,check=L.running,
                    receive=lambda n,data,via: captured.update({n:local_ocr.search_text(data)}))
            except (TimeoutError, BrokenPipeError, RuntimeError):
                # Optional navigation failed. Keep the warning and the original.
                L.running()
                L.require(L.digest(original)==item['sha'], 'Original changed during date OCR')
                return
        if captured.get(page):
            hint=dict(sha=item['sha'],page=page,text=captured[page][:6000])
            saved=L.save_bytes(L.encode(hint).encode(),'.json').stem
    if saved:
        L.require(re.fullmatch('[a-f0-9]{64}',saved),'Invalid date OCR receipt')
        path=L.STATE/'objects'/saved[:2]/(saved+'.json')
        L.require(path.resolve().is_relative_to(L.STATE.resolve()) and L.digest(path)==saved,
                  'Changed date OCR receipt')
        hint=L.read(path)
        L.require(hint['sha']==item['sha'] and hint['page']==page,'Different date OCR source')
        packet.update(date_ocr_sha=saved,date_ocr=hint)


def normalized(text):
    return C.norm(text).translate(str.maketrans("ךםןףץ","כמנפצ","״׳\"'’“”"))


@lru_cache(maxsize=512)
def parallel_date(iso):
    """Convert an agent-nominated day with ICU. Never infer the century from today."""
    node=shutil.which('node') or '/opt/homebrew/bin/node'
    js="""const f=new Intl.DateTimeFormat('he-IL-u-ca-hebrew',{dateStyle:'long',timeZone:'UTC'});
    if(f.resolvedOptions().calendar!=='hebrew')process.exit(1);
    console.log(f.format(new Date(process.argv[1]+'T12:00:00Z')))"""
    try:
        return normalized(subprocess.check_output([node,'-e',js,iso],timeout=4,text=True,
                          env={'PATH':'/usr/bin:/bin'},stderr=subprocess.DEVNULL))
    except (OSError,subprocess.SubprocessError):
        return ''


def calendar_match(iso, printed, text):
    """Only a contiguous printed dual-calendar pair can verify an abbreviated year."""
    m=NUMERIC.fullmatch(printed)
    if not m or len(m[4])!=2:
        return False
    try:
        day=date.fromisoformat(iso)
    except ValueError:
        return False
    if not 1000<=day.year<=2999 or (day.day,day.month,day.year%100)!=tuple(map(int,m.group(1,3,4))):
        return False
    other=parallel_date(iso)
    if not other:
        return False
    token=re.escape(printed)
    for spelling in (other,other.replace(' ב',' ',1)):
        heb=re.escape(spelling)
        if re.search(r'(?<!\w)(?:'+heb+r'[, –-]{1,4}'+token+'|'+token+r'[, –-]{1,4}'+heb+r')(?!\w)',normalized(text)):
            return True
    return False
