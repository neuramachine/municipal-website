"""A single bounded investigation. Rebuild progress deterministically from the immutable turn receipts."""
import fcntl
import json
from .contracts import POLICY, prompt, validate, digest, encode, require
from .ledger import db, history, current, valid
from .evidence import Inventory, original
from . import scripted

class Hold(Exception):
    pass

def compare(row):
    return row['value'],row['status'],sorted(row['cites'])

def check_current(c,root,job,scope):
    state=c.execute('select state from jobs where id=?',(job,)).fetchone()[0]
    s=current(c)
    require(state not in ('invalidated','submission_unknown') and valid(s,scope),'Stale assignment')
    for k in scope['bindings']:
        item=s['objects'][k]
        if item['kind']=='source':
            original(root,item,'inspect','research','model')

class Case:
    def __init__(self,root,job):
        self.root,self.job=root,job
        with db(root) as c:
            row=c.execute('select * from jobs where id=?',(job,)).fetchone()
            require(row and row['state'] in ('queued','paused','running'),'Assignment unavailable')
            self.scope=json.loads(row['scope'])
            check_current(c,root,job,self.scope)
            self.snapshot=json.loads(c.execute('select data from snapshots where id=?',(row['snapshot'],)).fetchone()[0])
        self.objects={k:self.snapshot['objects'][k] for k in self.scope['bindings']}
        self.inventory=Inventory(root,self.objects)
        self.seq=0
        self.checked={}
        self.accepted={}
        self.findings={}

    def submit(self,role,phase,**context):
        self.seq+=1
        require(self.seq<=POLICY['max_turns'],'Turn limit')
        token=digest([self.job,role,self.seq,phase])
        inv=self.inventory
        handles=inv.packet(token)
        reverse={v:k for k,v in handles.items()}
        evidence=inv.evidence(handles)
        if self.checked:
            context['checked_english']={h:self.checked[k] for h,k in handles.items()}
        if role=='adjudicate':
            for values in context['disputes'].values():
                for v in values:
                    v['cites']=[reverse[tuple(k)]+(':'+line if line else '') for k,line in v['cites']]
                values.sort(key=encode)
        remaining=dict(turns=POLICY['max_turns']-self.seq,requests=POLICY['max_requests']-len(inv.receipts),
                       pages=POLICY['max_pages']-len(inv.pages))
        p=prompt(dict(token=token,horizon=self.snapshot['horizon']),role,phase,evidence,remaining,**context)
        require(len(encode(p).encode())<=POLICY['max_bytes'],'Packet too large')
        args=(self.job,self.seq)
        with db(self.root,True) as c:
            check_current(c,self.root,self.job,self.scope)
            row=c.execute('select * from turns where job=? and seq=?',args).fetchone()
            if row:
                require(row['packet']==encode(p) and row['state']=='returned','Mismatched or ambiguous replay')
                result=json.loads(row['result'])
            else:
                c.execute("insert into turns values(?,?,?,'submitted',null,null)",(*args,encode(p)))
                history(c,self.job,'submitted',dict(role=role,seq=self.seq,id=token))
        if not row:
            # The intent is durable before any worker call. Unknown completion is never retried.
            result,usage=scripted.turn(p,{h:inv.pages[key]['pixels'] for h,key in handles.items()})
            with db(self.root,True) as c:
                c.execute("update turns set state='returned',result=?,usage=? where job=? and seq=?",
                          (encode(result),encode(usage),*args))
                history(c,self.job,'returned',dict(seq=self.seq,digest=digest(result)))
                if self.pause_after==self.seq:
                    c.execute("update jobs set state='paused' where id=? and state='running'",(self.job,))
                    raise_after=True
                else:
                    raise_after=False
            if raise_after:
                raise InterruptedError('Paused after durable receipt')
        validate(result,p)
        if result['action']=='hold':
            raise Hold(result['reason'])
        if phase=='search':
            return result
        rows={}
        for r in result['findings']:
            cites=[]
            for ref in r['cites']:
                h,_,line=ref.partition(':')
                cites.append((handles[h],line))
            field=handles[r['field']] if phase=='reading' else r['field']
            rows[field]=dict(r,field=field,cites=cites)
        return rows

    def discover(self):
        s=self.scope
        if s['subject']=='unknown subject':
            raise Hold('Unknown subject needs identity review')
        prior={k:{f:v[f] for f in ('title','answer','subject','date','account','revision') if f in v}
               for k,v in self.objects.items() if v['kind']!='source'}
        if len(s['decisions'])!=1 or not all(self.objects[k]['reviewed'] for k in s['decisions']):
            raise Hold('A single reviewed anchor is required')
        while True:
            r=self.submit('discover' if self.inventory.receipts else 'incremental','search',
                          trigger=s['trigger'],dependencies=sorted(s['bindings']),prior_objects=prior,
                          previous_searches=self.inventory.receipts)
            if r['action']=='submit':
                break
            self.inventory.request(r['action'],r['query'])
        self.inventory.coverage()

    def review(self,phase):
        context={} if phase=='reading' else dict(accepted=self.accepted.copy())
        initial=self.submit('investigate' if phase=='reading' else phase,phase,**context)
        blind=self.submit('independent',phase)
        disagreements={k for k,r in initial.items() if compare(r)!=compare(blind[k]) or r['status']=='unresolved'}
        if phase=='reading' and disagreements:
            raise Hold('Reading mismatch requires original-language adjudication outside this path')
        verdict={}
        if disagreements:
            choices={k:[{f:r[k][f] for f in ('value','status','cites')} for r in (initial,blind)] for k in disagreements}
            verdict=self.submit('adjudicate',phase,disputes=choices)
        for k,r in initial.items():
            final=verdict.get(k,blind[k])
            if k in verdict:
                require(compare(final) in (compare(r),compare(blind[k])) or final['status']=='unresolved',
                        'Adjudication introduced an unreviewed assertion')
            status={'unsupported':'rejected','unresolved':'unable_to_judge'}.get(final['status'],
                    'confirmed' if compare(r)==compare(final) else 'corrected')
            if phase=='reading':
                require(status=='confirmed' and final['value']==self.inventory.pages[k]['text'],'Unverified reading')
                self.checked[k]=final['value']
                field='reading/'+k[0]+'/'+str(k[1])
            else:
                field=k
                if status in ('confirmed','corrected'):
                    self.accepted[k]=final['value']
            proof=[]
            for ref,line in final['cites']:
                pg=self.inventory.pages[ref]
                proof.append(dict(source=ref[0],physical=ref[1],sha=pg['sha'],image=pg['image'],
                                  passage=pg['passage'],line=int(line) if line else None))
            data=dict(initial=r,independent=blind[k],adjudication=verdict.get(k),final=final,
                      result=status,proof=proof,method='scripted synthetic',human_review=False)
            self.findings[field]=data
            with db(self.root,True) as c:
                check_current(c,self.root,self.job,self.scope)
                c.execute('insert or ignore into findings values(?,?,?,?)',(self.job,field,digest(data),encode(data)))
                require(c.execute('select revision from findings where job=? and field=?',
                                  (self.job,field)).fetchone()[0]==digest(data),'Conflicting prior judgment')

    def execute(self,pause_after):
        self.pause_after=pause_after
        self.discover()
        for phase in ('reading','relationship','chronology','answer'):
            self.review(phase)
            if phase=='relationship':
                require(set(self.accepted)=={'account_link','expenditure'} and
                        self.findings['other_project']['result']=='rejected' and
                        self.findings['completion']['result']=='unable_to_judge','Outside qualified scope')
        require({'answer','event'}<=self.accepted.keys(),'Incomplete website review')
        return dict(job=self.job,scope=self.scope,accepted=self.accepted,
                    findings={k:digest(v) for k,v in self.findings.items()},
                    gap=self.findings['completion']['final']['value'],prior=digest(self.objects['question']),
                    receipts=self.inventory.receipts)

def run(root,job,bind,*,pause_after=None):
    with (root/'run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with db(root,True) as c:
            row=c.execute('select state from jobs where id=?',(job,)).fetchone()
            if not row or row[0] not in ('queued','paused','running'):
                return
            if c.execute("select 1 from turns where job=? and state='submitted'",(job,)).fetchone():
                c.execute("update jobs set state='submission_unknown',reason='Manual reconciliation required' where id=?",(job,))
                history(c,job,'submission_unknown','validation_incomplete')
                return
            c.execute("update jobs set state='running' where id=?",(job,))
        try:
            case=Case(root,job)
            data=case.execute(pause_after)
            data['knowledge']=bind(case)
            revision=digest(data)
            with db(root,True) as c:
                check_current(c,root,job,case.scope)
                c.execute('insert into revisions values(?,?,?)',(revision,job,encode(data)))
                c.execute("update jobs set state='proposed' where id=?",(job,))
                history(c,job,'proposed',revision)
            return revision
        except InterruptedError:
            return
        except Exception as e:
            with db(root,True) as c:
                unknown=c.execute("select 1 from turns where job=? and state='submitted'",(job,)).fetchone()
                state='submission_unknown' if unknown else 'held' if isinstance(e,Hold) else 'failed'
                c.execute("update jobs set state=?,reason=? where id=? and state='running'",(state,str(e),job))
                history(c,job,state,dict(reason=str(e),review='validation_incomplete'))
            if not isinstance(e,Hold):
                raise
