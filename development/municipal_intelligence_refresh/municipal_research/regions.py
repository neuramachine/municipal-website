"""Locate printed lines and distinguish exact agreement from candidates for visual review."""
from collections import Counter,defaultdict
import unicodedata
import numpy as np
import pymupdf
from .contracts import digest

def lines(png):
    pix=pymupdf.Pixmap(png)
    data=np.frombuffer(pix.samples_mv,np.uint8).reshape(pix.height,pix.width,pix.n)
    ink=np.min(data[:,:,:3],axis=2)<165
    rows=np.flatnonzero(ink.any(axis=1))
    bands=np.split(rows,np.flatnonzero(np.diff(rows)>max(2,pix.height//250))+1)
    def q(n,size):
        return max(0,min(1000,round(int(n)*1000/size)))
    result=[]
    for span in bands:
        if len(span)<2:
            continue
        cols=np.flatnonzero(ink[span].any(axis=0))
        result.append([q(cols[0]-2,pix.width),q(span[0]-2,pix.height),
                       q(cols[-1]+3,pix.width),q(span[-1]+3,pix.height)])
    return result

def text(value):
    return ' '.join(unicodedata.normalize('NFC',value).split())

def source(unit):
    return tuple(unit[k] for k in ('sha','physical','image','renderer'))

def words(unit):
    # Cosmetic separators between transcribed cells have no bearing on column ownership.
    body=text(unit['original'])
    if unit['cells']:
        if '|' in body:
            if [text(x) for x in body.split('|')]==[text(x) for x in unit['cells']]:
                body=''
        elif body==text(' '.join(unit['cells'])):
            body=''
    return (body,tuple(text(x) for x in unit['cells']))

def overlap(a,b):
    l,t,r,d=a['box']
    x,y,z,w=b['box']
    return max(l,x)<min(r,z) and max(t,y)<min(d,w)

def joined(rows):
    if len(rows)==1:
        return rows[0]
    # A continued heading may be split into parallel cell arrays. Never flatten or reorder columns.
    if len({len(r['cells']) for r in rows})!=1 or any(r['status']!='supported' or r.get('word_joins') for r in rows):
        return None
    cells=[text(' '.join(c)) for c in zip(*(r['cells'] for r in rows))]
    l,t,r,d=zip(*(x['box'] for x in rows))
    original=' '.join(x['original'] for x in rows)
    if cells and all(not words(x)[0] for x in rows):
        original=' | '.join(cells)
    result=dict(rows[0],box=[min(l),min(t),max(r),max(d)],cells=cells,
                original=original,
                fragments=[{k:x[k] for k in ('box','original','cells','ordinal')} for x in rows],
                english=' '.join(x['english'] for x in rows),
                reason=' '.join(x['reason'] for x in rows))
    if 'lines' in rows[0]:
        result['lines']=sorted({n for x in rows for n in x['lines']})
        if 'sequence' in rows[0]:
            result['sequences']=[x['sequence'] for x in rows]
    return result

def spans(items):
    pages=defaultdict(list)
    for k,v in items.items():
        pages[source(v)].append((k,v))
    result=defaultdict(list)
    for page,items in pages.items():
        # Distinct fragments can share one region. Reopening a JSON object
        # must not substitute hash or alphabetical order for submitted order.
        items.sort(key=lambda kv:(kv[1]['box'][1],kv[1]['box'][0],
                                  kv[1].get('sequence',kv[1].get('ordinal',0))))
        for i in range(len(items)):
            for size in range(1,min(len(items)-i,4)+1):
                keys,rows=zip(*items[i:i+size])
                v=joined(rows)
                if v:
                    result[page,words(v)].append((keys,v))
    return result

def align(first,second):
    """Allow 1:N or N:1 only with unique, exact evidence. Ties stay unpaired."""
    a,b=spans(first),spans(second)
    pairs=[]
    for sig in a.keys() & b.keys():
        for left,x in a[sig]:
            for right,y in b[sig]:
                if min(len(left),len(right))==1 and overlap(x,y):
                    pairs.append((left,right,x,y))
    matched_a,matched_b={},{}
    used_a,used_b=set(),set()
    left_count=Counter(k for left,_,_,_ in pairs for k in left)
    right_count=Counter(k for _,right,_,_ in pairs for k in right)
    for left,right,x,y in sorted(pairs,key=lambda p:(len(p[0])+len(p[1]),p[0])):
        if any(left_count[k]!=1 for k in left) or any(right_count[k]!=1 for k in right):
            continue
        key=left[0] if len(left)==1 else digest(list(left))
        matched_a[key]=x
        matched_b[key]=y
        used_a.update(left)
        used_b.update(right)
    for k,v in first.items():
        if k not in used_a:
            matched_a[k]=v
    for k,v in second.items():
        if k not in used_b:
            matched_b[digest(['unmatched',k])]=v
    return matched_a,matched_b

def reading_pairs(first,second):
    """Only nominate a disagreement at one unique, identical physical extent.

    Keep ambiguous repeats and one-sided readings out of adjudication. In particular,
    two rows in the same table box cannot be paired by position alone.
    """
    a,b=align(first,second)
    def unmatched(rows,other):
        result=defaultdict(list)
        for k,u in rows.items():
            if k not in other:
                result[source(u),tuple(u['lines']),bool(u['cells'])].append(k)
        return result
    left,right=unmatched(a,b),unmatched(b,a)
    conflicts=set()
    for slot,keys in left.items():
        if len(keys)!=1 or len(right[slot])!=1:
            continue
        k,j=keys[0],right[slot][0]
        x,y=a[k],b[j]
        if words(x)==words(y):
            continue  # rejected by exact alignment, e.g. repeated text
        if x['cells'] and (len(x['cells'])!=len(y['cells']) or not any(
                v.strip() and v==w for v,w in zip(x['cells'],y['cells']))):
            continue
        # Letterspacing on a single alphabetic heading. Never erase word
        # boundaries, punctuation or digits in a sentence, identifier or cell.
        def spaced(s,t):
            letters=s.split()
            return len(letters)>=3 and all(len(v)==1 and v.isalpha() for v in letters) and ''.join(letters)==t.strip()
        if x['cells'] or not (spaced(x['original'],y['original']) or spaced(y['original'],x['original'])):
            conflicts.add(k)
        b[k]=b.pop(j)
    return a,b,conflicts

def comparable(row):
    # Called only after exact, unique, source-bound pairing. Preserve original coordinates in history.
    if 'original' not in row:
        return row
    return {**{k:v for k,v in row.items() if k not in ('box','ordinal','fragments')},
            'original':words(row)[0],'cells':words(row)[1]}

