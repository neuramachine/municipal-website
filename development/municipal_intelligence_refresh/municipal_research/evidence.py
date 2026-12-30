"""Read-only original evidence. Native text is a locator, never a reading."""
from hashlib import sha256
import json
import re
import pymupdf
from .contracts import digest,require,encode,navigation
from .ledger import permitted

RENDER='full-page-rgb-1.5/'+pymupdf.__version__
PROCESS=('inspect','research','model')

def original(root,item,*uses,pages=None):
    h=item['sha']
    require(re.fullmatch('[a-f0-9]{64}',h) and permitted(item,*uses),'Unavailable original')
    grant=json.loads((root/'permissions.json').read_bytes()).get(h)
    require(grant and digest(grant)==item['grant'] and grant['city']==4100 and
            all(grant['uses'].get(u) is True for u in uses),'Live permission changed')
    file=root/(h+'.pdf')
    require(file.is_file() and not file.is_symlink(),'Missing original')
    raw=file.read_bytes()
    require(sha256(raw).hexdigest()==h,'Stale original')
    with pymupdf.open(stream=raw,filetype='pdf') as pdf:
        allowed=set(range(1,len(pdf)+1))
        for use in uses:
            allowed.intersection_update(grant.get('pages',{}).get(use,allowed))
        require(set(range(1,len(pdf)+1) if pages is None else pages)<=allowed,'Denied page')
    return raw

def page(raw,n):
    with pymupdf.open(stream=raw,filetype='pdf') as pdf:
        require(type(n) is int and 1<=n<=len(pdf),'Physical page out of range')
        p=pdf[n-1]
        require(p.rect.width*p.rect.height<14_000_000,'Oversized page')
        return '',p.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False,annots=False).tobytes('png')

def render(root,item,n,*rights):
    raw=original(root,item,*rights,pages=[n])
    image=page(raw,n)[1]
    return image,dict(sha=item['sha'],physical=n,image=sha256(image).hexdigest(),renderer=RENDER)

def inspect_region(root,item,n,box):
    """Render a locator directly from the authorized PDF, never from a supplied path."""
    raw=original(root,item,*PROCESS,pages=[n])
    full=page(raw,n)[1]
    source=sha256(full).hexdigest()
    image=full
    if box:
        require(len(box)==4,'Specify four region coordinates')
        l,t,r,b=box
        require(0<=l<r<=1000 and 0<=t<b<=1000,'Invalid page region')
        with pymupdf.open(stream=raw,filetype='pdf') as pdf:
            p=pdf[n-1]
            w,h=p.rect.width/1000,p.rect.height/1000
            clip=pymupdf.Rect(l*w,t*h,r*w,b*h)
            scale=min(5,2000/max(clip.width,clip.height))
            image=p.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=clip,alpha=False,annots=False).tobytes('png')
    return image,dict(sha=item['sha'],physical=n,image=source,renderer=RENDER,
                      box=box,view=sha256(image).hexdigest())

def verify(root,item,unit,*rights):
    if 'shared' in unit:
        require(set(rights)==set(PROCESS),'Shared reading is for private research only')
    _,binding=render(root,item,unit['physical'],*rights)
    require(all(unit[k]==v for k,v in binding.items()) and
            digest({k:v for k,v in unit.items() if k!='id'})==unit['id'],'Changed original or locator')

searchable = navigation.normalize

class Inventory:
    """Ordering uses original hashes only. No corpus, evaluator, website or historical index access."""
    def __init__(self,root,snapshot,*,locators=None):
        self.root=root
        self.docs={}
        self.state={}
        self.text={}
        self.handles={}
        self.listings={}
        if snapshot.get('catalogue'):
            from .qualification import load_catalogue
            require(not locators,'Checked sources cannot enter a qualification catalogue')
            # A sealed historical search bank can be inspected as recorded.
            # Qualification, updates and new grants still require the current version.
            cache=load_catalogue(root,snapshot,search_only=True)
            for h,x in sorted(snapshot['objects'].items()):
                item=cache[h]
                require(item['grant']==x['grant'] and h==x['sha'],'Locator binding')
                n=item['pages']
                d='d'+digest(['document',h])[:16]
                self.docs[d]=x
                if 'listing' in item:
                    self.listings[d]=item['listing']
                self.handles[h]=d
                self.text[d]={int(k):v for k,v in item['words'].items()}
                self.state[d]=dict(total=n,allowed=list(range(1,n+1)),inspected=[],screened=[],
                    searchable=sorted(k for k,v in self.text[d].items() if v),translated=[],unreadable=[])
            require(self.docs,'Empty inventory')
            return
        self.excluded=set(snapshot.get('excluded_families',()))
        self.excluded.update(x.get('family',x['sha']) for x in snapshot['objects'].values()
                             if x['kind']=='source' and x.get('excluded'))
        for k,x in sorted(snapshot['objects'].items(),key=lambda p:p[1].get('sha','')):
            if x['kind']!='source' or not permitted(x,*PROCESS) or x.get('derived') or x.get('excluded'):
                continue
            h=x['sha']
            if x.get('family',h) in self.excluded or h in self.handles:
                continue
            raw=original(root,x,*PROCESS,pages=[])
            grant=json.loads((root/'permissions.json').read_bytes())[h]
            with pymupdf.open(stream=raw,filetype='pdf') as pdf:
                allowed=set(range(1,len(pdf)+1))
                for u in PROCESS:
                    allowed.intersection_update(grant.get('pages',{}).get(u,allowed))
                if not allowed:
                    continue
                handle='d'+digest(['document',h])[:16]
                self.docs[handle]=x
                self.handles[h]=handle
                # Normalize only the search copy, never the versioned line coordinates.
                if locators and h in locators:
                    document=locators[h]
                    require(document.original==h and document.count==len(pdf) and document.text.keys()==allowed,
                            'Different locator permissions or original')
                else:
                    document=navigation.Document.from_pdf(h,pdf,pages=allowed)
                self.text[handle]={n:searchable(t) for n,t in document.text.items()}
                self.state[handle]=dict(total=len(pdf),allowed=sorted(allowed),inspected=[],screened=[],
                    searchable=[n for n,v in self.text[handle].items() if v],translated=[],unreadable=[])
        require(self.docs,'No permitted original evidence')

    def inventory(self,start=0):
        require(0<=start<len(self.docs),'Inventory offset unavailable')
        rows=[]
        for d,v in list(self.state.items())[start:start+50]:
            row=dict(doc=d,physical=v['total'],searchable=len(v['searchable']),
                     restricted=None if len(v['allowed'])==v['total'] else v['allowed'])
            if d in self.listings:
                row['listing']=self.listings[d]
            rows.append(row)
        return rows

    def search(self,kind,query,offset=0):
        """Page in stable bank order. Only native hits can name physical pages."""
        from datetime import date
        q=searchable(query)
        require(kind in ('search','earlier','later','listed_before','listed_after')
                and 0<len(q)<=100 and type(offset) is int and offset>=0,'Invalid search')
        if kind!='search':
            cutoff=date.fromisoformat(q)
        results=[]
        eligible=0
        for d,pages in self.text.items():
            listing=self.listings.get(d,{})
            hit=dict(doc=d,pages=[])
            if kind=='search':
                positions=list(navigation.matches(pages,q,reverse=True))
                fields=[k for k in ('title','label','row_label') if q in searchable(listing.get(k,''))]
                if not positions and not fields:
                    continue
                if fields:
                    hit['matched_listing']=fields
                if positions:
                    n,pos=positions[0]
                    hit['pages']=[p for p,_ in positions[:64]]
                    if len(positions)>64:
                        hit['truncated']=True
                    # Copy from the normalized native locator, never an extracted claim.
                    hit['snippet']=pages[n][max(0,pos-40):pos+len(q)+40]
                    if not pages[n].startswith(q,pos):
                        hit['reversed_match']=True
                else:
                    hit['physical']=self.state[d]['total']
            else:
                if kind in ('earlier','later'):
                    stamp=self.docs[d].get('publisher_date')
                    stamps=[stamp] if stamp else []
                    hit['publication']=stamp
                else:
                    stamps=[x['date'] for x in listing.get('dates',[])]
                eligible+=bool(stamps)
                if not any((date.fromisoformat(s)<cutoff if kind in ('earlier','listed_before')
                            else date.fromisoformat(s)>cutoff) for s in stamps):
                    continue
                hit['physical']=self.state[d]['total']
            if listing:
                hit['listing']=listing
            results.append(hit)

        require(offset==0 or offset<len(results),'No further matches')
        # Leave space for three simultaneous searches, their cursors and the task.
        hits=[]
        size=0
        for hit in results[offset:offset+20]:
            cost=len(encode(hit))+1
            if hits and size+cost>4900:
                break
            hits.append(hit)
            size+=cost
        stop=offset+len(hits)
        response=dict(matches=hits,total=len(results),offset=offset,truncated=stop<len(results),
                      searchable=sum(len(v['searchable']) for v in self.state.values()))
        if stop<len(results):
            response['next_offset']=stop
        if kind!='search':
            response.update(dated_documents=eligible,undated_documents=len(self.docs)-eligible)
        return response

    def mark(self,doc,pages,field):
        state=self.state[doc]
        require(set(pages)<=set(state['allowed']),'Outside page scope')
        state[field]=sorted(set(state[field])|set(pages))

    def coverage(self):
        result={}
        for d,v in self.state.items():
            # Don't materialize a second search index for the full archive.
            document=navigation.Document(self.docs[d]['sha'],v['total'],{n:'' for n in v['allowed']})
            delivery=document.coverage(images=v['inspected'])
            remainder=sorted(set(range(1,v['total']+1))-set(delivery['complete']))
            result[self.docs[d]['sha']]=dict(v,uninspected=remainder,
                document_coverage='partial' if remainder or v['unreadable'] or v.get('incomplete') else 'all pages viewed')
        return result
