"""Private page demand prediction. No label, date, publisher, filename or document ID as input."""
import math
import re
import unicodedata
from collections import Counter

def describe(text):
    lines=[s.strip() for s in text.splitlines() if s.strip()]
    words=text.split()
    n=max(len(words),1)
    chars=max(1,len(text))
    numbers=re.findall(r'\d+',text)
    return [
        math.log1p(len(text)),len(lines)/n,
        sum(len(l)<=4 for l in lines)/max(1,len(lines)),
        sum(w.isdigit() for w in words)/n,
        sum(len(w)<2 for w in words)/n,
        sum(len(w)>=9 for w in words)/n,
        len(set(words))/n,
        sum(c.isalpha() for c in text)/chars,
        sum(c.isdigit() for c in text)/chars,
        sum(unicodedata.category(c).startswith('S') for c in text)/chars,
        len(re.findall(r'\d\s+[.,:/–-]|[.,:/–-]\s+\d|\d\s+\d',text))/n,
        sum(len(w)==1 for w in numbers)/max(1,len(numbers)),
        sum(len(w)==4 for w in numbers)/max(1,len(numbers)),
        len(re.findall(r'\d+[./-]\d+[./-]\d+',text))/n,
    ]

def features(p):
    pages=p['coverage']['pages']
    ocr=set(p['coverage']['ocr'])
    for n in range(1,pages+1):
        text=p['excerpts'].get(str(n),'')
        flags=p['coverage'].get('flags',{}).get(str(n),[])
        yield [int(n==1),int(n==pages),math.log(n),math.log(1+pages-n),math.log(pages),
               int(n in ocr),len(ocr)/pages,len(flags),int('image' in flags),int('table' in flags),
               len(p.get('number_rows',{}).get(str(n),[])),int(bool(p.get('register_date'))),
               *describe(text[:650]),*describe(text)]

def score(row, model):
    z=model['bias']
    if 'coef' in model:
        z+=sum(a*b for a,b in zip(row,model['coef'],strict=True))
    else:
        for tree in model['trees']:
            k=0
            while len(tree[k])>1:
                i,t,l,r=tree[k]
                k=l if row[i]<=t else r
            z+=tree[k][0]
    return 1/(1+math.exp(-max(-50,min(z,50))))

def choose(values,threshold):
    # No probability, prediction, or explanation is shown to either reader.
    return sorted(n for n in sorted(range(1,len(values)+1),key=lambda n:-values[n-1])[:2]
                  if values[n-1]>=threshold)

def select(p,model):
    if p.get('compact_review')!=4 or p.get('date_warnings') or p.get('graphic_page') or p.get('scan',{}).get('mode','local')!='local':
        return []
    return choose([score(x,model)for x in features(p)],model['threshold'])
