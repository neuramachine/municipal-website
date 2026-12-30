"""Backend-only inventory and original page broker for native English synthetic PDF evidence."""
from hashlib import sha256
import re
import json
import pymupdf as pdf
from .contracts import digest, require, POLICY
from .ledger import permitted

def original(root,item,*uses):
    require(permitted(item,*uses) and re.fullmatch('[0-9a-f]{64}',item['sha']),'Permission or binding missing')
    if 'grant_binding' in item:
        grant=json.loads((root/'permissions.json').read_bytes())
        require(digest(grant)==item['grant_binding'] and grant['sha']==item['sha'] and
                grant['revision']==item['grant'] and all(grant['uses'].get(use) is True for use in uses),
                'Live grant changed')
    file=root/(item['sha']+'.pdf')
    require(not file.is_symlink(),'Invalid original')
    raw=file.read_bytes()
    require(sha256(raw).hexdigest()==item['sha'],'Changed original')
    return raw

def page(raw,n):
    with pdf.open(stream=raw,filetype='pdf') as doc:
        require(type(n) is int and 1<=n<=len(doc),'Unknown physical page')
        p=doc[n-1]
        # The exercise uses native text with running furniture outside the evidence region.
        text=p.get_text(clip=(0,60,p.rect.width,p.rect.height-62)).strip()
        return text,p.get_pixmap(matrix=pdf.Matrix(1.5,1.5)).tobytes('png')

class Inventory:
    def __init__(self,root,objects):
        self.docs={}
        for key,src in sorted(objects.items()):
            if src['kind']!='source' or not permitted(src,'inspect','research','model'):
                continue
            raw=original(root,src,'inspect','research','model')
            with pdf.open(stream=raw,filetype='pdf') as doc:
                self.docs['D'+str(len(self.docs)+1)]=(key,src,len(doc),raw)
        self.opened=set()
        self.pages={}
        self.receipts=[]

    def request(self,action,query):
        require(len(self.receipts)<POLICY['max_requests'] and not any(
            r['action']==action and r['query']==query for r in self.receipts),'Repeated request or limit')
        if action in ('inventory','earlier','later','related','identifier'):
            found=[]
            for handle,(key,x,total,raw) in self.docs.items():
                with pdf.open(stream=raw,filetype='pdf') as doc:
                    body='\n'.join(p.get_text() for p in doc)
                if action in ('earlier','later'):
                    from datetime import date
                    date.fromisoformat(query)
                    ok=x['date']<query if action=='earlier' else x['date']>query
                elif action=='identifier':
                    ok=query in re.findall(r'(?<![\w/-])\d+(?:[-/]\d+)+(?![\w/-])',body)
                else:
                    ok=query.casefold() in body.casefold()
                if ok:
                    found.append(dict(handle=handle,date=x['date'],pages=total))
            result=found
        elif action=='document':
            key,x,total,_=self.docs[query]
            self.opened.add(query)
            result=dict(handle=query,pages=total,format='PDF',date=x['date'])
        elif action=='page':
            handle,physical=query.split('/')
            require(handle in self.opened and len(self.pages)<POLICY['max_pages'],'Open original first or page cap')
            key,x,total,raw=self.docs[handle]
            n=int(physical)
            text,pixels=page(raw,n)
            self.pages[key,n]=dict(text=text,pixels=pixels,physical=n,sha=x['sha'],
                                   image=sha256(pixels).hexdigest(),passage=digest(text))
            result=dict(physical=n,image=self.pages[key,n]['image'])
        elif action=='refer':
            require(any(query in p['text'] for p in self.pages.values()),'No referral source')
            result=dict(status='private referral pending',destination='Decision Desk',sent=False)
        else:
            raise ValueError('Unsupported request')
        self.receipts.append(dict(action=action,query=query,result=result))

    def packet(self,token):
        keys=sorted(self.pages,key=lambda k:digest([token,k]))
        return {'p'+digest([token,k])[:10]:k for k in keys}

    def evidence(self,mapping):
        return {h:dict(physical=self.pages[k]['physical'],image=self.pages[k]['image']) for h,k in mapping.items()}

    def coverage(self):
        require(self.pages and set(self.pages)=={(k,p) for k,_,n,_ in self.docs.values() for p in range(1,n+1)},
                'Incomplete page coverage')
