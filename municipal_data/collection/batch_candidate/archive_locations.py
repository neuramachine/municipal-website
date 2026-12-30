"""Recover navigation on already authenticated native PDF reviews.

Keep this separate from the historical projection used by sealed model requests.
The caller replays the signed review or the live archive approval first.
"""
import re
import document_investigation as navigation
from . import review_evidence


def single_lines(view, document):
    # Match Source.address's one-line shorthand. A locator does not change a
    # provisional statement or add a range to the verified quotations.
    for ref,location in view["anchors"].items():
        pos=re.fullmatch(r"t([1-9]\d*):([1-9]\d*)",ref)
        if pos and location["status"]=="unbound":
            n,line=map(int,pos.groups())
            try:
                point=document.locate(n,line,line)
            except ValueError:
                continue
            location.update(point,status="ocr_locator" if n in document.ocr else "native_locator")
    return view


def project(result, document):
    saved=review_evidence.project(result,document)
    if saved["index"]!="legacy":
        return single_lines(saved,document) if saved["index"]=="current" else saved
    proof=result.get("proof",{})
    text={str(n):v for n,v in document.text.items()}
    # Archive readers used a wider wrap than the current native index.
    # If a real line could cross the narrower boundary, require a new receipt.
    if (result.get("validation")!="independently_reviewed" or document.ocr
            or len(text)!=document.count or result.get("sha256")!=document.original
            or proof.get("source_sha256")!=document.original
            or proof.get("original_sha256")!=navigation.digest(text)
            or any(len(line)>navigation.LINE_WIDTH for t in text.values() for line in t.splitlines(True))):
        return dict(saved,reason="Unconfirmed historical text or line layout")
    address=dict(investigation=navigation.VERSION,source_index=document.binding())
    view=single_lines(review_evidence.project(dict(result,catalogue_review=address),document),document)
    for ref,loc in view["anchors"].items():
        old=proof.get("coordinates",{}).get(ref)
        if old and loc["status"]=="native_locator" and any(
                loc.get(k)!=v for k,v in old.items() if k in ("source","page","start","end")):
            return dict(saved,reason="Different historical coordinates")
    return dict(view,index_origin="reconstructed",index_proof=proof["original_sha256"])


def source_lines(result, document):
    """Blind, compact navigation for a reviewed, searchable original.

    Only line numbers and the actual original text go to a new researcher.
    Keep reviewed classifications, normalized dates and explanations private.
    An incompatible catalogue cannot silently become an evidence source.
    """
    view=project(result, document)
    if view['index']!='current' or document.ocr or len(document.text)!=document.count:
        raise ValueError('Need a complete authenticated native source index')
    packet={}
    locations={}
    for page,offsets in document.offsets.items():
        lines=[]
        for line in range(1,len(offsets)):
            point=document.locate(page,line,line)
            text=point['text'].strip()
            if text:
                number=len(locations)+1
                locations[number]=dict(point,line=line)
                lines.append(f'{number} {text}')
        if not lines:
            raise ValueError(f'Page {page} needs visual-only investigation')
        packet[str(page)]='\n'.join(lines)
    return packet,locations
