"""Smaller authenticated evidence packets. Full-resolution originals stay in the source ledger."""
import numpy as np
import pymupdf

def margins(raw):
    """Omit only exterior white pixels. Keep coordinates and prove a lossless round trip."""
    image=pymupdf.Pixmap(raw)
    if image.n!=3 or image.alpha:
        return raw,None
    pixels=np.frombuffer(image.samples_mv,np.uint8).reshape(image.height,image.width,3)
    marked=np.any(pixels!=255,axis=2)
    ys=np.flatnonzero(marked.any(axis=1))
    xs=np.flatnonzero(marked.any(axis=0))
    if not xs.size:
        return raw,None
    # Leave breathing room even around isolated marginal marks.
    x,y=max(0,int(xs[0])-8),max(0,int(ys[0])-8)
    end_x,end_y=min(image.width,int(xs[-1])+9),min(image.height,int(ys[-1])+9)
    if (x,y,end_x,end_y)==(0,0,image.width,image.height):
        return raw,None
    area=pixels[y:end_y,x:end_x]
    small=pymupdf.Pixmap(pymupdf.csRGB,end_x-x,end_y-y,area.tobytes(),False).tobytes('png')
    view=pymupdf.Pixmap(small)
    restored=np.full_like(pixels,255)
    restored[y:end_y,x:end_x]=np.frombuffer(view.samples_mv,np.uint8).reshape(area.shape)
    if not np.array_equal(pixels,restored):
        raise ValueError('Changed source pixels')
    return small,[image.width,image.height,x,y]



def proposals(cards):
    """Compact the adjudicator's input only. Keep exact, local page/quote pairs."""
    out={}
    for key,card in cards.items():
        display={k:v for k,v in card.items() if k!='support' and
                 (v or k not in ('date','role','opening'))}
        display['support']=[[v['page'],v['quote']] for v in card['support']]
        out[key]=display
    return out
