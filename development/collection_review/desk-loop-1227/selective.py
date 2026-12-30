"""Choose review tools from original layout and validated navigation positions only."""
import re,guide,clause_index as ci
from batch_candidate import agent_source as source
from functools import lru_cache
from variant import L
keys=frozenset(L.read(ci.index)['keys'])
@lru_cache(maxsize=512)
def match(t):return ci.hits(t,keys)
def broken(t):
    v=[s.strip()for s in t.splitlines()if s.strip()]
    return sum(len(s)<=4 for s in v)/max(1,len(v))
def damage(p):
    pages=p['excerpts']
    return [n for n in p.get('scan',{}).get('pages',())if not source.native_page(pages[str(n)]) or broken(pages[str(n)])>=1/3]
def candidates(p):
    es=p['excerpts']
    if sum(map(len,es.values()))<=source.MAX_CHARS:return []
    return [n for v,n in sorted(((match(t),int(k))for k,t in es.items()),reverse=True) if v>=ci.WIDTH*2][:3]
def selective(p):
    """Private routing using only authenticated, ungraded original inputs. Short guided lane: within two views and 2400 characters, adjacent learned heading/date, narrative rather than fragmented lines, no mixed historical years. Require original layout check with independent register, or native numeric row positions and a single visible year with support markers on the heading page. For works over one text or scan window, investigate potential historical scope, strong passages shared with previously reviewed notices, or multiple damaged scan pages that fit together. Leave multi-period and low-confidence openings on v4. No digit pattern or local match determines scope, use, evidence or admission."""
    pages=p['excerpts']
    body='\n'.join(pages.values())
    scans=p.get('scan',{}).get('pages',())
    size=sum(map(len,pages.values()))
    scope=set(map(str,p.get('scope_years',())))
    if len(pages)<=2 and size<=2400 and broken(body)<.25:
        ys=set(re.findall(r'(?:19|20)\d\d',body))
        idx=guide.select(p)
        a=guide.idx['docs'][p['bound']['sha']]['addresses']
        if ys and ys<=scope:
            for n,j in a.get('title',()):
                if not any(n==m and abs(j-k)<=1 for m,k in a.get('date',())):continue
                if n in idx['opening'] and p.get('register_date'):return 'guide'
                if (not scans and len(ys)==1 and p.get('number_rows',{}).get(str(n))
                    and {x for x,_ in a.get('support',())}=={n}):return 'guide'
    if size>source.MAX_CHARS or len(scans)>2:
        if candidates(p) or scope and not any(x in body for x in scope):return 'triage'
        if size<=source.MAX_CHARS and 2<=len(damage(p))<=source.MAX_VIEWS:return 'triage'
    return 'control'
