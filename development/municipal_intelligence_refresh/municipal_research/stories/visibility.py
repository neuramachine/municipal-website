"""Stop searchable originals with concealed words before they reach a research prompt."""
from hashlib import sha256
import re

from ..contracts import require


def concealed(page):
    """Inspect the painted result, including overlays and reversed or rotated pages.

    Text can be drawn *after* an opaque background in the same colour. A drawing
    order check cannot detect this. A uniform word box has no visible evidence for
    those extracted letters. Treat that as a hold, never try to recover the word.
    """
    import pymupdf as pdf
    if any(page.annots(types=[pdf.PDF_ANNOT_REDACT])):
        return True
    words=page.get_text('words')
    if not words:
        return False
    scale=min(1.5,4096/max(page.rect.width,page.rect.height))
    zoom=pdf.Matrix(scale,scale)
    surface=page.get_pixmap(matrix=zoom,colorspace=pdf.csGRAY,alpha=False,annots=True)
    for left,top,right,bottom,word,*_ in words:
        if not any(ch.isalnum() for ch in word):
            continue
        box=pdf.Rect(left,top,right,bottom)*page.rotation_matrix*zoom
        # Exclude the line leading. A rule or border is not ink in the word.
        box+=(0,box.height*.12,0,-box.height*.12)
        clip=box.irect & surface.irect
        if clip.is_empty or surface.color_topusage(clip=clip)[0]==1:
            return True
    return False


def holds(path,original):
    """Return page numbers only. No hidden characters in logs, errors or prompts."""
    import pymupdf as pdf
    require(isinstance(original,str) and re.fullmatch('[0-9a-f]{64}',original)
            and path.resolve(strict=True)==path,'Invalid original for visibility check')
    data=path.read_bytes()
    require(sha256(data).hexdigest()==original,'Changed original for visibility check')
    with pdf.open(stream=data,filetype='pdf') as doc:
        require(doc.is_pdf and not doc.needs_pass and len(doc),'Unreadable source')
        return [p.number+1 for p in doc if concealed(p)]


def require_visible(path,original):
    pages=holds(path,original)
    require(not pages,f'Possible masked text in {original[:12]} on pages {pages}. '
            'Hold this original for visual review. No research request sent.')


def check_set(folder,originals):
    for h in originals:
        require_visible(folder/(h+'.pdf'),h)
