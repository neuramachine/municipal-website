"""One operator-started, finite investigation. Resume replays immutable receipts in order."""
import fcntl
import json
import time
from . import worker,review
from .contracts import RULES,TASKS,SCHEMAS,CONTRACT,VERSION,encode,digest,require,parse
from .ledger import db,history,current,binding,source_slice,seal,status
from .evidence import Inventory,PROCESS,original,render,verify

class Stop(Exception):
    pass

class FinishDiscovery(Stop):
    """An exploration limit can still leave enough budget to compose checked claims."""

class InvalidReturn(ValueError):
    """Only a completed, metered response with an invalid output shape."""

def packet_problem(packet,images,rules,limits):
    size=len(encode(packet))+len(rules)
    if size>limits['characters'] or len(images)>limits['images']:
        return f"Packet limit: {size}/{limits['characters']} characters, {len(images)}/{limits['images']} images"
    return ''

class Case:
    def __init__(self,root,job,simulator,grant=None):
        self.grant=grant
        self.root,self.job,self.simulator=root,job,simulator
        with db(root) as c:
            j=c.execute('select * from jobs where id=?',(job,)).fetchone()
            self.scope=s=json.loads(j['scope'])
            contract=c.execute('select body from contracts where id=?',(CONTRACT,)).fetchone()
            require(contract and digest(json.loads(contract[0]))==CONTRACT and job==digest([4100,s]),
                    'Invalid assignment binding')
            self.snapshot=json.loads(c.execute('select data from snapshots where id=?',(j['snapshot'],)).fetchone()[0])
            require(digest(self.snapshot)==j['snapshot'],'Snapshot drift')
            self.parent=seal(c,s['parent']) if s['parent'] else {}
            self.prior_snapshot=json.loads(c.execute('select data from snapshots where id=?',
                (self.parent['snapshot'],)).fetchone()[0]) if self.parent else {}
            self.start=json.loads(c.execute("select detail from history where job=? and stage='started' order by rowid limit 1",
                                            (job,)).fetchone()[0])['time']
        self.provider='synthetic simulation' if s['synthetic'] else 'signed-in Codex'
        self.limits=s['limits']
        locators={}
        if s.get('checked_sources'):
            from . import shared
            locators={h:shared.live(root,self.snapshot,s,h,locator=True) for h in s['checked_sources']}
        self.inv=Inventory(root,dict(self.snapshot,objects=source_slice(self.snapshot)),locators=locators)
        self.pages,self.units,self.reviews,self.graph={},{},{},{}
        self.receipts,self.holds,self.deltas=[],[],[]
        self.cursors={}
        self.seq=self.tokens=self.views=self.searches=self.depth=0
        self.opened=set()
        self.stale=set()
        if self.parent:
            old=self.prior_snapshot['objects']
            for change in s['changes']:
                prev=old.get(change['id'])
                if prev and prev.get('kind')=='source' and change['cause'] not in ('enriched discovery',) and not (
                        s.get('workflow')=='investigation' and change['cause']=='reclassification'):
                    self.stale.add(prev['sha'])
        for k,x in self.parent.get('objects',{}).items():
            if any(s['decisions'].get(d)!=rev for d,rev in x.get('decisions',{}).items()) or any(p['sha'] in self.stale or p['sha'] not in self.inv.handles or
                   p['grant']!=self.inv.docs[self.inv.handles[p['sha']]]['grant'] for p in x['evidence']):
                self.deltas.append(dict(id=k,effect='withdrawal',reason='Original or permission no longer valid'))
            else:
                self.graph[k]=x
        self.initial=dict(self.graph)
        self.seen=set()
        self.tried=set()
        self.read_order=[]
        self.stop_reason=''

    def check(self):
        if self.grant:
            worker.check_current(self.grant)
            require(worker.file_sha(self.root/'permissions.json')==self.grant['binding']['permissions'],
                    'Permission inventory changed')
        with db(self.root) as c:
            state=c.execute('select state from jobs where id=?',(self.job,)).fetchone()[0]
            if state!='running':
                raise Stop(state)
            snap=current(c)
            require(snap.get('catalogue')==self.scope['catalogue'] and CONTRACT==self.scope['contract'] and digest(source_slice(snap))==self.scope['inventory']
                    and binding(snap,self.scope['bindings'])==self.scope['bindings'],'Changed inputs')
        if time.time()-self.start>self.limits['seconds']:
            raise Stop('Case deadline')
        if time.time()>getattr(self,'deadline',float('inf')):
            raise Stop('Turn deadline')

    def live(self):
        grants=json.loads((self.root/'permissions.json').read_bytes())
        for d,item in self.inv.docs.items():
            require(digest(grants.get(item['sha']))==item['grant'],'Changed live grant')
            if d in self.opened:
                original(self.root,item,*PROCESS,pages=[])
    def log(self,stage,value):
        with db(self.root,True) as c:
            history(c,self.job,stage,value)

    def checkpoint(self):
        self.log('coverage',dict(pages=self.inv.coverage(),requests=self.receipts,views=self.views,
                                 depth=self.depth,searches=self.searches,tokens=self.tokens,turns=self.seq))

    def dispatch(self,packet,images,rules,schema):
        self.check()
        self.live()
        if self.seq>self.limits['turns'] or self.tokens>=self.limits['tokens']:
            raise Stop('Turn or token limit')
        problem=packet_problem(packet,images,rules,self.limits)
        if problem:
            raise Stop(problem)
        self.views+=len(images)
        if self.views>self.limits['image_views']:
            raise Stop('Repeated image limit')
        record=encode(dict(packet=packet,rules=rules,schema=digest(schema),contract=CONTRACT))
        args=self.job,self.seq
        with db(self.root,True) as c:
            prior=c.execute('select * from turns where job=? and seq=?',args).fetchone()
            if prior:
                require(prior['packet']==record and prior['state']=='returned','Ambiguous replay')
                raw,usage=prior['result'],json.loads(prior['usage'])
                saved=c.execute("select detail from history where job=? and stage='received' and json_extract(detail,'$.seq')=?",
                                args).fetchone()
                require(saved and json.loads(saved[0])['hash']==digest(raw),'Changed worker response')
            else:
                projected=worker.reserve(packet,images,rules,schema)
                if projected+self.tokens>self.limits['tokens']:
                    raise Stop('Insufficient prospective token reserve')
                require(c.execute('select state from jobs where id=?',(self.job,)).fetchone()[0]=='running',
                        'Stopped before dispatch')
                c.execute("insert into turns values(?,?,?,'submitted',null,null)",(*args,record))
                history(c,self.job,'intent',dict(seq=self.seq,assignment=packet['assignment'],provider=self.provider,
                                                 images=len(images),reserve=projected,time=time.time()))
        if not prior:
            self.deadline=time.time()+self.limits['turn_seconds']
            def receipt(kind,key):
                if kind=='dispatch':
                    self.check()
                    self.live()
                self.log(kind,dict(seq=self.seq,id=key))
                if kind=='usage':
                    require(type(key.get('totalTokens')) is int and key['totalTokens']>=0,'Invalid usage')
                    with db(self.root,True) as c:
                        c.execute("update turns set usage=? where job=? and seq=? and state='submitted'",
                                  (encode(dict(key,provisional=True)),*args))
                    if self.tokens+key['totalTokens']>self.limits['tokens']:
                        raise Stop('In-flight consumption exceeded')
            if hasattr(self,'preflight'):
                raw,usage=self.preflight.research(self,packet,images,rules,schema,self.check,receipt)
            elif self.simulator:
                raw,usage=self.simulator(packet,images,rules,schema,self.check,receipt)
            else:
                raw,usage=worker.signed_in(self.root,self.job,self.scope,self.grant,packet,images,rules,schema,
                                           self.check,receipt)
            with db(self.root,True) as c:
                c.execute("update turns set state='returned',result=?,usage=? where job=? and seq=?",
                          (raw,encode(usage),*args))
                history(c,self.job,'received',dict(seq=self.seq,hash=digest(raw),time=time.time()))
            self.check()
            self.live()
            del self.deadline
        if not isinstance(usage,dict) or type(usage.get('totalTokens'))!=int or usage['totalTokens']<0:
            raise Stop('Unknown consumption')
        self.tokens+=usage['totalTokens']
        if self.tokens>self.limits['tokens']:
            raise Stop('Token budget exceeded at receipt')
        try:
            response=parse(raw,schema,legacy=bool(self.simulator))
        except ValueError as exc:
            raise InvalidReturn(str(exc)) from exc
        if 'assignment' in schema['properties']:
            require(response['assignment']==packet['assignment'],'Incorrect assignment')
        return response

    def assignment(self,phase,selected=(),units=None,*,blind=False,disputes=None,task=None,context=None):
        self.seq+=1
        task=task or phase
        who='blind' if blind else 'adjudicator' if disputes else 'author'
        token=digest([self.job,phase,who,self.seq])
        handles={}
        def handle(k):
            label='h'+digest([token,k])[:14]
            handles[label]=k
            return label
        packet=dict(version=VERSION,assignment=token,authority=4100,through=self.scope['horizon'],
                    role=who,task=phase,objective=self.scope['objective'],pages={},passages={})
        images={}
        if not blind and not disputes:
            packet.update(context or {})
            packet['remaining']=dict(turns=self.limits['turns']-self.seq,tokens=self.limits['tokens']-self.tokens,
                depth=self.limits['depth']-self.depth,searches=self.limits['searches']-self.searches,
                pages=self.limits['pages']-len(self.pages),documents=self.limits['documents']-len(self.opened))
        mapping={}
        for key in sorted(selected):
            doc,n=key
            image,actual=render(self.root,self.inv.docs[doc],n,*PROCESS)
            require(self.pages[key]==actual,'Rendering changed')
            h=mapping[key]=handle(key)
            packet['pages'][h]=dict(physical=n,document=digest([token,doc])[:10],image=actual['image'])
            if phase=='translate':
                from .regions import lines
                packet['pages'][h]['lines']=lines(image)
            if phase in ('screen','translate','resolve','connect') or blind:
                images[h]=image
        for uid,u in sorted((units or {}).items()):
            h=mapping[uid]=handle(uid)
            packet['passages'][h]=dict(page=mapping[self.inv.handles[u['sha']],u['physical']],
                                       english=u['english'],ordinal=u['ordinal'],box=u['box'],cells=u['cells'])
        if phase=='compose' and not blind:
            packet['verified']=[dict(kind=x['kind'],key=x['key'],subject=x['subject'],value=x['value'],
                limits=x['limits'],support=[mapping[v] for v in x['support']]) for x in self.batch.values()
                if x['kind'] not in ('alias','referral','contradiction') and set(x['support'])<=set(mapping)]
        if disputes:
            # Only here, after both answers were frozen, expose unlabeled alternatives.
            def replace(x):
                if isinstance(x,dict):
                    return {k:replace(v) for k,v in x.items() if k not in ('image','renderer')}
                if isinstance(x,list):
                    return [replace(v) for v in x]
                if isinstance(x,str) and x in self.inv.handles:
                    return digest([token,self.inv.handles[x]])[:10]
                return mapping.get(x,x)
            packet.update(disputes=replace(disputes),comparison=task)
        rules=RULES+'\n'+TASKS[task]+('\n'+TASKS['resolve'] if disputes else '')
        if blind:
            rules+='\nIndependently reconstruct all supportable items. Report alternatives and uncertainty.'
        result=self.dispatch(packet,images,rules,SCHEMAS[phase])
        return result,handles,images

    def inspect(self,doc,numbers,screen=False):
        require(doc in self.inv.docs and numbers and len(set(numbers))==len(numbers)
                and set(numbers)<=set(self.inv.state[doc]['allowed']),'Outside original scope')
        self.opened.add(doc)
        if len(self.opened)>self.limits['documents']:
            raise FinishDiscovery('Document limit')
        nums=sorted(numbers)
        for start in range(0,len(nums),self.limits['images']):
            group=nums[start:start+self.limits['images']]
            if len(set(self.pages)|{(doc,n) for n in group})>self.limits['pages']:
                raise FinishDiscovery('Page limit')
            self.reserve(2 if not screen else 1)
            chosen=[]
            for n in group:
                key=(doc,n)
                _,self.pages[key]=render(self.root,self.inv.docs[doc],n,*PROCESS)
                chosen.append(key)
            if screen:
                result,_,_=self.assignment('screen',chosen)
                require(set(result['read'])<=set(group),'Screening outside evidence')
                self.inv.mark(doc,group,'screened')
                self.receipts.append(dict(doc=doc,screen=group,suggested=result['read'],reason=result['reason']))
            else:
                fresh=[]
                for key in chosen:
                    binding=self.pages[key]
                    prior=[u for u in self.parent.get('units',{}).values()
                           if all(u[k]==v for k,v in binding.items()) and u['grant']==self.inv.docs[doc]['grant']]
                    if prior and self.parent['contract']==CONTRACT and binding['sha'] not in self.stale:
                        for u in prior:
                            verify(self.root,self.inv.docs[doc],u,*PROCESS)
                            self.units[u['id']]=u
                    else:
                        fresh.append(key)
                if fresh:
                    readings=review.review(self,'translate',fresh,{})
                    for row in readings.values():
                        unit=dict(row,grant=self.inv.docs[doc]['grant'])
                        unit['id']=digest(unit)
                        self.units[unit['id']]=unit
                for n in group:
                    ok=any(x['physical']==n and x['sha']==self.inv.docs[doc]['sha'] for x in self.units.values())
                    self.inv.mark(doc,[n],'translated' if ok else 'unreadable')
                    if ok:
                        self.read_order.append((doc,n))
            self.inv.mark(doc,group,'inspected')
            self.checkpoint()

    def reserve(self,cost):
        batches=max(1,(len(self.read_order)+self.limits['images']-1)//self.limits['images'])
        if self.seq+cost+6*batches>self.limits['turns']:
            raise Stop('Review capacity reserved')

    def discovery_context(self,offset):
        context=dict(inventory=self.inv.inventory(offset),inventory_size=len(self.inv.docs),offset=offset,
            previous=self.receipts,checked=[dict(doc=self.inv.handles[u['sha']],page=u['physical'],
            english=u['english']) for u in self.units.values()],request_limit=self.limits['requests'])
        if self.scope['mode']!='A':
            context.update(self.incremental())
        return context

    def discover(self):
        self.offset=0
        self.asked=set()
        while True:
            self.reserve(1)
            result,_,_=self.assignment('discover',context=self.discovery_context(self.offset))
            if not result['requests']:
                self.stop_reason=result['reason']
                return
            if self.depth>=self.limits['depth']:
                if getattr(self,'notebook',None):
                    self.stop_reason='Follow-up depth reached. Compose from verified evidence.'
                    self.log('unserved requests',dict(reason=self.stop_reason,requests=result['requests']))
                    self.holds.append(dict(phase='discovery',reason=self.stop_reason))
                    return
                raise Stop('Follow-up depth limit')
            self.depth+=1
            self.process_requests(result['requests'])

    def search(self,kind,q):
        if self.searches>=self.limits['searches']:
            raise FinishDiscovery('Search limit')
        self.searches+=1
        offset=0
        if kind=='more':
            require(q in self.cursors,'Unknown or spent search cursor')
            kind,q,offset=self.cursors.pop(q)
        result=self.inv.search(kind,q,offset)
        result.update(search_kind=kind,literal=q)
        if result['truncated']:
            target=(kind,q,result.pop('next_offset'))
            cursor='s'+digest([self.job,target])[:12]
            self.cursors[cursor]=target
            result['next']=cursor
        return result

    def expand(self,kind,q,receipt):
        require(kind=='follow' and q,'Missing follow-up objective')
        receipt.update(self.search('search',q))
        receipt['outcome']='inspection needed' if receipt['matches'] else 'no literal match'

    def process_requests(self,requests):
        require(0<len(requests)<=self.limits['requests'],'Empty or excessive requests')
        for r in requests:
            kind,q,doc,nums=r['kind'],r['query'].strip(),r['doc'],r['pages']
            require(r['reason'].strip(),'Unexplained expansion')
            sig=(kind,' '.join(q.casefold().split()),doc,tuple(sorted(nums)))
            if sig in self.asked and kind not in ('view','zoom','notes','limitations','recall','metadata','study','join'):
                if hasattr(self,'notebook'):
                    self.receipts.append(dict(request=r,diagnostic='Already requested. Use recall, view or a new lead'))
                    continue
                raise Stop('Repeated request')
            self.asked.add(sig)
            receipt=dict(request=r)
            if kind in ('read','open','screen','recall'):
                require(not q and doc in self.inv.docs,'Unsupported action')
                numbers=nums or self.inv.state[doc]['allowed']
                require(set(numbers)<=set(self.inv.state[doc]['allowed']),'Outside page scope')
                if kind in ('read','open'):
                    numbers=sorted(n for n in set(numbers) if (doc,n) not in self.tried)
                    if not numbers:
                        if hasattr(self,'notebook'):
                            self.receipts.append(dict(request=r,diagnostic='Already read. Use recall or study'))
                            continue
                        raise Stop('Repeated page request. Use verified recall')
                    self.tried.update((doc,n) for n in numbers)
                    if kind=='open':
                        self.deferred.update((doc,n) for n in numbers)
                elif kind=='screen':
                    numbers=sorted(set(numbers)-set(self.inv.state[doc]['screened']))
                    if not numbers:
                        if getattr(self,'notebook',None):
                            self.receipts.append(dict(request=r,diagnostic='Already screened. Open the original for review'))
                            continue
                        raise Stop('Repeated screening request')
                if kind=='recall':
                    if getattr(self,'notebook',None):
                        state=self.inv.state[doc]
                        missing=set(numbers)-set(state['translated'])-set(state.get('incomplete',[]))
                        if missing:
                            receipt.update(diagnostic='Open unreviewed pages first',unreviewed=sorted(missing))
                            numbers=sorted(set(numbers)-missing)
                    receipt['checked']=self.recall(doc,numbers)
                elif numbers:
                    self.inspect(doc,numbers,kind=='screen')
            else:
                require(not doc and not nums and q,'Wrong query scope')
                if kind in ('search','earlier','later','more','listed_before','listed_after'):
                    receipt.update(self.search(kind,q))
                elif kind=='inventory':
                    self.offset=int(q)
                    receipt['inventory']=self.inv.inventory(self.offset)
                else:
                    self.expand(kind,q,receipt)
            self.receipts.append(receipt)
            self.checkpoint()
        self.finish_requests()

    def finish_requests(self):
        # Most cases read each document immediately. A bounded batch may flush once per request list.
        pass

    def incremental(self):
        changed={r['id'] for r in self.scope['changes']}|set(self.scope['targets'])
        obj=self.snapshot['objects']
        changed.update(self.scope['bindings'])
        docs=[d for d,x in self.inv.docs.items() if any(obj.get(k,{}).get('sha')==x['sha'] for k in changed)]
        terms={t for k in changed for t in obj.get(k,{}).get('terms',[])}
        for u in self.units.values():
            terms.update(t for t in u['english'].split() if len(t)>2)
        touched={k for k,x in self.initial.items() if x['subject'] in terms or
                 any(x['subject'] in u['english'] for u in self.units.values())}
        previous=[]
        for k in sorted(touched):
            x=self.initial[k]
            for ref in x['evidence']:
                verify(self.root,self.inv.docs[self.inv.handles[ref['sha']]],ref,*PROCESS)
            previous.append(dict({f:x[f] for f in ('subject','key','kind','value','limits','stage')},
                originals=[dict(doc=self.inv.handles[u['sha']],physical=u['physical']) for u in x['evidence']]))
        # Only foreign references with explicit model rights. Never include a Desk export.
        anchors=[]
        for k,rev in self.scope['decisions'].items():
            document_handles=[self.inv.handles[obj[j]['sha']] for j in obj[k].get('uses',[])
                              if j in obj and obj[j].get('sha') in self.inv.handles]
            if document_handles:
                anchors.append(dict(handle='a'+digest([self.job,k,rev])[:14],documents=document_handles,
                                    pages=obj[k].get('pages',[])))
        return dict(changed=docs,trigger=sorted({r['cause'] for r in self.scope['changes']}),
                    target_types=sorted({obj[k]['kind'] for k in self.scope['targets']}),
                    affected=previous,reviewed_decisions=anchors)

    def admit(self,rows):
        for key,x in rows.items():
            if key not in self.initial:
                prior=[k for k,v in self.initial.items() if review.anchor(v)==review.anchor(x)]
                if prior:
                    if len(prior)==1 and all(v==self.initial[prior[0]][f] for f,v in x.items()
                                               if f not in ('key','reason')):
                        self.deltas.append(dict(id=prior[0],effect='confirmation',reason=x['reason']))
                    else:
                        self.unresolved('Ambiguous prior assertion with a different worker key',[key,*prior])
                    continue
            if key in self.seen:
                raise Stop('Conflicting observation across evidence batches')
            self.seen.add(key)
            proof=[self.units[k] for k in x['support']]
            item=dict(x,evidence=proof,id=key,review=digest([self.job,key,self.reviews]))
            old=self.initial.get(key)
            if x['kind'] in ('relation','dependency'):
                item['claims']={k:self.graph[k]['revision'] for k,v in self.batch.items()
                    if k in self.graph and v['kind'] not in ('alias','referral','relation','dependency')
                    and (v['key']==x['target'] or v['subject']==x['target'])
                    and set(v['support']).intersection(x['support'])}
            if x['kind'] in ('answer','event_copy'):
                supported=[v for v in self.batch.values() if v['kind'] not in ('alias','referral','contradiction')
                    and v['subject']==x['subject'] and set(v['support'])<=set(x['support'])]
                require(supported and set(x['support'])=={p for v in supported for p in v['support']},
                        'Editorial text lacks admitted claims')
                item['claims']={review.identity(v):self.graph[review.identity(v)]['revision'] for v in supported}
            if (old and review.material({k:old[k] for k in x})==review.material(x)
                    and item.get('claims')==old.get('claims')):
                self.deltas.append(dict(id=key,effect='confirmation',reason=x['reason']))
                continue
            item['revision']=digest(item)
            self.graph[key]=item
            summary=('stage','date','date_role','title','value','limits','support','money')
            diff={f:dict(before=old[f],after=x[f]) for f in summary if old and old[f]!=x[f]}
            self.deltas.append(dict(id=key,kind=x['kind'],subject=x['subject'],effect='revision' if old else 'addition',
                                    previous=old and old['revision'],difference=diff,reason=x['reason']))

    def unresolved(self,reason,keys):
        entry=dict(phase='bridge',key=digest(sorted(keys)),findings=sorted(keys),
                   result='unable_to_judge',reason=reason)
        self.holds.append(entry)
        self.log('unresolved',entry)

    def combine(self,groups):
        # Author requests evidence by opaque handle. Reviewers see neither this menu nor the requests.
        all_rows={k:x for batch in groups for k,x in batch.items()}
        handles={'f'+digest([self.job,k])[:16]:k for k in all_rows}
        menu={h:dict({name:x[name] for name in ('kind','subject','value','date','stage','limits')},
                     sources=sorted({self.inv.handles[self.units[u]['sha']] for u in x['support']}))
              for h,k in handles.items() for x in [all_rows[k]]}
        response,_,_=self.assignment('bridge',context=dict(findings=menu,maximum=self.limits['joins']))
        require(len(response['groups'])<=self.limits['joins'],'Join limit')
        used=set()
        for group in response['groups']:
            names=group['findings']
            require(names and set(names)<=handles.keys() and len(names)==len(set(names)) and
                    group['reason'].strip(),'Invalid supporting evidence request')
            keys={handles[h] for h in names}
            require(not used.intersection(keys),'Repeated evidence bundle')
            used.update(keys)
            self.receipts.append(dict(bridge=sorted(keys),reason=group['reason']))
            yield {k:all_rows[k] for k in sorted(keys)}
        for batch in groups:
            if batch.keys()-used:
                yield {k:v for k,v in batch.items() if k not in used}

    def synthesize(self,batch):
        if not batch:
            return
        pages=sorted({(self.inv.handles[self.units[u]['sha']],self.units[u]['physical'])
                      for x in batch.values() for u in x['support']})
        units={k:u for k,u in self.units.items() if (self.inv.handles[u['sha']],u['physical']) in pages}
        if len(pages)>self.limits['images']:
            self.unresolved('Complete endpoint evidence exceeds image limit',batch)
            return
        # Reopen every selected page, including adjacent conditions on those pages.
        self.batch=dict(batch)
        if len(units)>1:
            relationships=review.review(self,'connect',pages,units)
            self.admit(relationships)
            self.batch.update({k:x for k,x in relationships.items() if k in self.graph})
        self.admit(review.review(self,'compose',pages,units))

    def execute(self):
        if self.grant and self.scope['mode']=='B':
            h=self.snapshot['objects'][self.scope['changes'][0]['id']]['sha']
            d=self.inv.handles[h]
            self.inspect(d,self.inv.state[d]['allowed'],screen=True)
        self.discover()
        keys=self.read_order
        size=min(self.limits['images'],self.limits['group_pages'])
        groups=[]
        for i in range(0,len(keys),size):
            pages=keys[i:i+size]
            units={k:u for k,u in self.units.items() if (self.inv.handles[u['sha']],u['physical']) in pages}
            batch=review.review(self,'extract',pages,units)
            self.admit(batch)
            batch={k:v for k,v in batch.items() if k in self.graph}
            if batch:
                groups.append(batch)
        try:
            for batch in self.combine(groups) if len(groups)>1 else groups:
                self.synthesize(batch)
        except Stop as e:
            self.unresolved(str(e),[k for g in groups for k in g])
            raise
        # A challenged finding can no longer authorize an unchanged answer in a successor.
        for hold in self.holds:
            k=hold['key']
            if k in self.initial and k not in self.seen and self.graph.pop(k,None):
                self.deltas.append(dict(id=k,effect='withdrawal',reason=hold['reason']))
        while True:
            obsolete=[k for k,x in self.graph.items() if any(
                self.graph.get(a,{}).get('revision')!=v for a,v in x.get('claims',{}).items())]
            if not obsolete:
                break
            for k in obsolete:
                del self.graph[k]
                self.deltas.append(dict(id=k,effect='withdrawal',reason='Dependent claim changed'))
        self.checkpoint()
        return dict(job=self.job,contract=CONTRACT,objective=self.scope['objective'],parent=self.scope['parent'],
                    snapshot=digest(self.snapshot),synthetic=self.scope['synthetic'],provider=self.provider,
                    units={**{u['id']:u for x in self.graph.values() for u in x['evidence']},**self.units},
                    objects=self.graph,changes=self.deltas,holds=self.holds,requests=self.receipts,
                    coverage=self.inv.coverage(),reviews=self.reviews,stop=self.stop_reason,exhaustive=False,
                    disposition='change' if self.deltas else 'no supported change')

def run(root,job,*,simulation=None,preflight=None):
    """Never claim more than one turn. An unacknowledged intent is quarantined even on resume."""
    with (root/'run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with db(root,True) as c:
            j=c.execute('select * from jobs where id=?',(job,)).fetchone()
            if j['state']=='proposed':
                revision=c.execute('select id from revisions where job=?',(job,)).fetchone()[0]
                previous=seal(c,revision)
                if previous.get('workflow')=='investigation':
                    from .ledger import validate_revision
                    validate_revision(c,revision,CONTRACT)
                    snap=current(c)
                    for x in previous['objects'].values():
                        for d,v in x.get('decisions',{}).items():
                            ref=snap['objects'].get(d,{})
                            require(ref.get('reviewed') and not ref.get('withdrawn') and ref.get('revision')==v
                                    and all(ref.get('rights',{}).get(right) for right in ('model','research')),'Stale decision')
                active=source_slice(current(c))
                require(previous['contract']==CONTRACT,'Changed rules')
                for item in previous['objects'].values():
                    for u in item['evidence']:
                        require(u['sha'] in active and active[u['sha']]['grant']==u['grant'],'Stale evidence')
                        verify(root,active[u['sha']],u,*PROCESS)
                return revision
            if j['state'] not in ('queued','running'):
                return
            s=json.loads(j['scope'])
            if c.execute("select 1 from turns where job=? and state='submitted'",(job,)).fetchone():
                c.execute("update jobs set state='submission_unknown',reason='Reconcile intent' where id=?",(job,))
                history(c,job,'submission_unknown','validation_incomplete')
                return
            if preflight is not None:
                from .preflight.live import Run
                require(type(preflight) is Run and s['synthetic'] and simulation is None,'Preflight scope')
                preflight.bind(root,job,s)
            grant=None if s['synthetic'] or simulation else worker.authorization(root,job,s)
            if not s['synthetic'] and not grant:
                raise PermissionError('Signed-in research disabled')
            if grant:
                if s.get('checked_sources'):
                    from .shared import guard
                else:
                    from .qualification import guard
                guard(c,root,job,s,grant)
                old=c.execute("select detail from history where job=? and stage='authorized'",(job,)).fetchone()
                require(not old or json.loads(old[0])==digest(grant),'Changed execution grant')
                if not old:
                    history(c,job,'authorized',digest(grant))
            require((bool(simulation) or preflight is not None)==s['synthetic'],'Provider mismatch')
            if not c.execute("select 1 from history where job=? and stage='started'",(job,)).fetchone():
                history(c,job,'started',dict(time=time.time()))
            c.execute("update jobs set state='running' where id=?",(job,))
        try:
            if s.get('workflow')=='investigation':
                from .investigation import Investigation
                case=Investigation(root,job,simulation,grant,preflight)
            else:
                require(preflight is None,'Wrong research workflow')
                case=Case(root,job,simulation,grant)
            data=case.execute()
            if data.get('workflow')=='investigation':
                from .ledger import validate_evidence
                from . import shared
                validate_evidence(data)
                with db(root) as c:
                    shared.validate(c,s,data)
            case.check()
            case.live()
            rev=digest(data)
            with db(root,True) as c:
                require(c.execute('select state from jobs where id=?',(job,)).fetchone()[0]=='running','Stale case')
                c.execute('insert into revisions values(?,?,?)',(rev,job,encode(data)))
                c.execute("update jobs set state='proposed',reason=? where id=?",(case.stop_reason,job))
                history(c,job,'proposed',rev)
            return rev
        except Exception as e:
            with db(root,True) as c:
                unknown=c.execute("select 1 from turns where job=? and state='submitted'",(job,)).fetchone()
                state='submission_unknown' if unknown else 'partial' if isinstance(e,Stop) else 'failed'
                c.execute("update jobs set state=?,reason=? where id=? and state='running'",(state,str(e),job))
                history(c,job,state,dict(reason=str(e),review='validation_incomplete'))
            if not isinstance(e,Stop):
                raise
