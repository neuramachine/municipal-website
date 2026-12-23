"""Native, printed tables with a shaded heading and separate column fills."""
from collections import Counter, defaultdict
import re

import pymupdf

from paper_records import logical, printed_words, SENSITIVE

NUMBER = r'\d+(?:[,.]\d+)*'
CELL = re.compile(rf'(?:[-+]?{NUMBER}%?|\({NUMBER}%?\)|-)')


def baselines(chars):
    """Use the same tolerance as physical text lines. Do not join wrapped labels."""
    group = []
    for y,row in sorted(chars.items()):
        if group and y-base > 1.7:
            yield base,group
            group = []
        if not group:
            base = y
        group.extend(row)
    if group:
        yield base,group


def heading_ink(page, band, sequence):
    """White native lettering is usable only on its own opaque dark panel.

    This does not admit light text into the normal page stream. Require a
    visible foreground, an earlier solid rectangle and no intervening image,
    overlay or other background. No text is recovered from pixels.
    """
    inner = band + (1,1,-1,-1)
    chars=defaultdict(list)
    ink=[]
    for span in page.get_texttrace():
        if not inner.intersects(span['bbox']):
            continue
        if (span['seqno']<=sequence or span['type']!=0 or span['opacity']!=1
                or span['dir']!=(1,0) or not span['color'] or min(span['color'])<.94):
            return
        ink.append(pymupdf.Rect(span['bbox']))
        for code,gid,(x,y),box in span['chars']:
            if not 0<=code<=0x10ffff:
                return
            if not chr(code).isspace():
                if (not gid or not chr(code).isprintable() or code==65533 or
                        not band.contains(pymupdf.Point(x,y)) or box[2]>band.x1 or
                        box[1]<band.y0-1 or box[3]>band.y1+1):
                    return
            chars[round(y,1)].append((x,box[2],chr(code),span['size']))
    # A decorative element alongside the caption cannot supply any word.
    # Reject an image or a covering shape anywhere over its actual text.
    for kind,box in page.get_bboxlog()[sequence+1:]:
        if kind=='fill-text' or not inner.intersects(box):
            continue
        for bounds in ink:
            if bounds.intersects(box):
                overlap=bounds & pymupdf.Rect(box)
                if kind!='fill-path' or min(overlap.width,overlap.height)>1:
                    return
    return chars


def headings(ink,columns):
    """Bind a centered caption only inside a unique contiguous set of cells.

    A spanning caption can qualify its children. Crossing spans, orphan
    captions and repeated terminal headings without a qualifier fail closed.
    """
    if not ink:
        return
    labels=[[] for _ in columns]
    paths=[None]*len(columns)
    for _,chars in baselines(ink):
        groups=[]
        for g in sorted(chars):
            if g[2].isspace():
                continue
            if not groups or g[0]-groups[-1][-1][1]>.8*g[3]:
                groups.append([])
            groups[-1].append(g)
        assigned=set()
        for group in groups:
            left=group[0][0]
            right=max(g[1] for g in group)
            if right<columns[0][0] or left>columns[-1][1]:
                continue
            choices=[]
            for i,(a,_) in enumerate(columns):
                for j,(_,b) in enumerate(columns[i:],i):
                    if a-1<=left and right<=b+1 and abs(left+right-a-b)<=group[0][3]:
                        choices.append((j-i,i,j))
            if not choices:
                return
            length,start,end=min(choices)
            if sum(size==length for size,_,_ in choices)!=1:
                return
            span=set(range(start,end+1))
            if assigned & span:
                return
            assigned.update(span)
            for i in span:
                if paths[i] and not span<=paths[i]:
                    return
                paths[i]=span
                labels[i].append(logical([g for g in chars if left<=g[0]<right]))
    names=[' '.join(v) for v in labels]
    if (any(p!={i} for i,p in enumerate(paths)) or len(set(names))!=len(names)
            or any(not printed_words(s) or len(s)>76 or SENSITIVE.search(s) or re.search('[|=@_]',s) for s in names)):
        return
    return names


def panels(page,paths):
    """Locate opaque headings above separated, colored column rectangles."""
    if page.rotation or not 4<=len(paths)<=1800:
        return
    rects=[(pymupdf.Rect(p['rect']),p['seqno'],p['fill']) for p in paths
           if p.get('fill') and p.get('fill_opacity')==1 and len(p['items'])==1
           and p['items'][0][0]=='re' and min(p['fill'])<.94]
    bands=sorted((r.y0,seq,r) for r,seq,c in rects
                 if max(c)<.75 and r.width>=page.rect.width*.28 and 8<=r.height<=100)
    if not 1<=len(bands)<=8:
        return
    for i,(_,seq,band) in enumerate(bands):
        bound=bands[i+1][0] if i+1<len(bands) else page.rect.height
        cells=[r for r,_,c in rects if r.y0>=band.y1-.5 and r.y1<=bound+.5 and max(c)>.45
               and band.x0-1<=r.x0<r.x1<=band.x1+1 and 10<=r.width<band.width/3 and r.height>=6]
        if len(cells)>=3:
            yield band,seq,bound,cells


def caption(page,paths,band,by_y):
    """Keep a printed page-wide caption, including its units, on each row.

    A separate panel, unreadable caption or intervening paragraph makes a
    shared unit ambiguous. Never borrow a unit from a different page.
    """
    above=[(pymupdf.Rect(p['rect']),p['seqno']) for p in paths if p.get('fill')
           and max(p['fill'])<.75 and len(p['items'])==1 and p['items'][0][0]=='re'
           and p['rect'][0]<=band.x0 and p['rect'][2]>=band.x1 and p['rect'][3]-p['rect'][1]>=8
           and 0<=band.y0-p['rect'][3]<=48 and p.get('fill_opacity')==1]
    if not above:
        return ''
    if len(above)!=1 or any(above[0][0].y1<y<band.y0 and any(not g[2].isspace() for g in row)
                            for y,row in by_y.items()):
        return
    ink=heading_ink(page,*above[0])
    if not ink:
        return
    lines=[logical(row)for _,row in baselines(ink)]
    text=' / '.join(lines)
    if (len(text)<=125 and all(printed_words(t) for t in lines)
            and not re.search('[·|=@_]',text) and not SENSITIVE.search(text)):
        return text


def shaded_rows(page,by_y,paths):
    """Read only complete rows with a separate label on the same baseline.

    The caller already verified original bytes and page masks. A bounding
    frame alone does not establish a table. Unknown or incomplete layouts
    leave the existing text paths unchanged.
    """
    if not by_y or len(by_y)>500:
        return
    for band,seq,bound,cells in panels(page,paths):
        rows=defaultdict(list)
        for y,chars in baselines(by_y):
            if not band.y1<y<bound:
                continue
            boxes=sorted((r.x0,r.x1)for r in cells if r.y0<y<r.y1)
            if not 3<=len(boxes)<=12 or any(b>c for (_,b),(c,_) in zip(boxes,boxes[1:])):
                continue
            outside=[g for g in chars if not g[2].isspace() and not boxes[0][0]<=(g[0]+g[1])/2<=boxes[-1][1]]
            if not outside or not (all(g[1]<=boxes[0][0] for g in outside)
                                   or all(g[0]>=boxes[-1][1] for g in outside)):
                continue
            label=logical([g for g in chars if g[1]<=boxes[0][0] or g[0]>=boxes[-1][1]])
            if (not printed_words(label) or len(label)>120 or SENSITIVE.search(label)
                    or re.search(r'[|=@_]|https?://',label)):
                continue
            values=[]
            for left,right in boxes:
                group=[g for g in chars if left<=(g[0]+g[1])/2<=right]
                value=logical(group)
                if not CELL.fullmatch(value):
                    break
                values.append(value)
            if (len(values)!=len(boxes) or all(v=='-' for v in values)
                    or any(not g[2].isspace() and g not in outside and
                           not any(a-.5<=g[0] and g[1]<=b+.5 for a,b in boxes) for g in chars)):
                continue
            rows[tuple((round(a,1),round(b,1))for a,b in boxes)].append((label,values))
        valid=[(cols,items)for cols,items in rows.items() if len(items)>=3]
        if len(valid)!=1:
            continue
        cols,items=valid[0]
        names=headings(heading_ink(page,band,seq),cols)
        if not names:
            continue
        context=caption(page,paths,band,by_y)
        if context is None:
            continue
        labels=Counter(label for label,_ in items)
        for label,values in items:
            pairs=list(zip(names,values))
            if re.search('[א-ת]',label):
                pairs.reverse()
            text=' | '.join([label]+[h+' = '+v for h,v in pairs])
            if context:
                text=context+' | '+text
            if labels[label]==1 and len(text)<=410 and not SENSITIVE.search(text):
                yield text
