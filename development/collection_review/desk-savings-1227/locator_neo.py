"""Supervise article navigation by prior AI-cited positions only. Never classify the work."""
import os,sys,sqlite3,json,time,hashlib,random,math
from pathlib import Path
from contextlib import closing
from collections import Counter
R=Path(__file__).resolve().parent
S=R.parent/'desk-evidence-routing'
ABC=R.parents[1]/'experiments/municipal_abc'
sys.path.insert(0,str(ABC))
from neo import original,encode
from train_utils import pressure,tok,init,sha,WEIGHTS,BF,FP,G,mx,np,AdamW,pad,emit
K=('title','date','role','support')
SEED=271227
def read(f):return json.loads(f.read_bytes())
def rows(f):return [json.loads(line)for line in f.open()]
def save(f,d):
    with f.open('x')as out:json.dump(d,out,ensure_ascii=False,indent=1,allow_nan=False)
def digest(t):return hashlib.sha256(t.encode()).hexdigest()
def pages(r):
    with closing(sqlite3.connect('file:'+r['worker']+'?mode=ro',uri=True))as db:
        p=json.loads(db.execute('select packet from docs where id=?',(r['id'],)).fetchone()[0])
    result=[p['excerpts'][str(i+1)]for i in range(len(p['excerpts']))]
    assert p['bound']['sha']==r['sha'] and digest('\n'.join(result))==r['signature']
    return result
def tokenizer():
    pin=read(WEIGHTS/'A/pin.json')
    assert pin['repo']=='dicta-il/neodictabert-bilingual' and pin['revision']=='3367cca9df69104101175b563696463c6524f03d'
    assert sha(WEIGHTS/'A/tokenizer.json')=='0f1371484100c16e17b1378036dd0e596ba19083416b9ce19ef510e830269ed8'
    return tok('A')
def windows(t,text):
    e=t.encode(text,add_special_tokens=False)
    ids=e.ids; offsets=e.offsets
    for k in range(0,len(ids),352):
        lo=max(0,k-16);hi=min(k+368,len(ids))
        yield [1]+ids[lo:hi]+[2],[(0,0)]+offsets[lo:hi]+[(0,0)]
        if hi==len(ids):break
def build(t):
    index=rows(S/'text/fit-anchors.jsonl')
    assert sha(S/'text/fit-anchors.jsonl')=='b22a33145a6c6e4b2b228f0a8739c6d984a9fd82f81a8a42af5c51797cac043b'
    ready={r['id']:r for r in rows(R/'fit-evidence.jsonl')if r['anchored']}
    assert len(index)==len(ready)==908
    data=[];skipped=[];rng=random.Random(SEED);cover=Counter()
    for n,r in enumerate(index):
        i=r['id'];assert ready[i]['signature']==r['signature']
        if n%50==0:pressure()
        if not any(a['hits']for a in r['anchors']):skipped.append(i);continue
        text='\n'.join(pages(r))
        y=np.zeros((len(text)+1,len(K)),np.int8)
        for a in r['anchors']:
            for _,lo,hi in a['hits']:
                assert 0<=lo<hi<=len(text)
                y[lo:hi,K.index(a['kind'])]=1
        # A missing quotation is not a negative example for a task.
        active=y.max(0)
        cumulative=np.cumsum(y,axis=0,dtype=np.int32)
        prefix=np.concatenate([np.zeros((1,len(K)),np.int32),cumulative])
        pos=[];neg=[]
        for ids,offsets in windows(t,text):
            a,b=np.array(offsets).T
            labels=(prefix[b]>prefix[a]).astype(np.int8)
            weights=(b>a)[:,None]*active[None,:]
            rec=(i,ids,labels,weights)
            (pos if np.any(labels)else neg).append(rec)
        assert pos
        for c,k in enumerate(K):cover[k]+=int(active[c])
        data.extend(pos)
        if neg:data.append(rng.choice(neg))
    return data,skipped,cover
def logits(p,ids,n,training=False):
    x=encode(p,ids,n).astype(FP)
    if training:x=x*mx.random.bernoulli(.9,x.shape)/.9
    return x@p['head.weight'].T+p['head.bias']
def train():
    assert not (R/'fit-trace.jsonl').exists() and not (R/'neo.safetensors').exists()
    init(SEED);t=tokenizer();start=time.monotonic()
    data,skipped,cover=build(t)
    pos=sum(v[2].sum(0)for v in data);count=sum(v[3].sum(0)for v in data)
    assert np.all(pos>0) and np.all(count>pos)
    weights=mx.array(np.sqrt((count-pos)/pos).clip(1,12).astype(np.float32))
    batch=6;epochs=2;steps=math.ceil(len(data)/batch)*epochs
    print('fit',len(data),'windows',len(set(r[0] for r in data)),'sources',cover,'tokens',sum(len(r[1])for r in data),'steps',steps,'balance',weights.tolist(),flush=True)
    p=original()
    p.update({'head.weight':.005*mx.random.normal((len(K),768)),'head.bias':mx.zeros((len(K),))})
    mx.eval(p)
    def loss(p,x,n,y,mask):
        logits_=logits(p,x,n,True)
        v=(1-y)*mx.logaddexp(0,logits_)+weights*y*mx.logaddexp(0,-logits_)
        return (v*mask).sum()/mask.sum()
    gradient=mx.value_and_grad(loss)
    opt=AdamW(p,1.5e-5,3e-4,steps)
    rng=random.Random(SEED+1);hist=[];all_ids=set()
    with (R/'fit-trace.jsonl').open('x')as out:
        for epoch in range(epochs):
            # Length grouping limits padding and peak allocation.
            order=sorted(range(len(data)),key=lambda n:len(data[n][1])+rng.random()*25)
            batches=[order[k:k+batch]for k in range(0,len(order),batch)]
            rng.shuffle(batches);avg=[]
            for nn in batches:
                if opt.t%4==0:pressure()
                items=[data[n]for n in nn];x,n=pad([a[1]for a in items],3)
                def padded(j):
                    z=np.zeros((*x.shape,len(K)),np.float32)
                    for ix,item in enumerate(items):z[ix,:len(item[1])]=item[j]
                    return mx.array(z)
                obj,g=gradient(p,x,n,padded(2),padded(3));mx.eval(obj,g)
                value=obj.item();assert math.isfinite(value)
                if opt.t==0:
                    for name in ('head.weight','model.encoder.weight','model.transformer_encoder.27.qkv.weight'):
                        assert mx.linalg.norm(g[name]).item()>0
                norm=opt.update(p,g);del g,obj
                avg.append(value);ts=time.monotonic()-start
                all_ids.update(r[0]for r in items)
                emit(out,step=opt.t,epoch=epoch+1,ids=[r[0]for r in items],loss=value,elapsed=ts,norm=norm,peak_gib=mx.get_peak_memory()/G)
                if opt.t==1 or opt.t%40==0 or opt.t==steps:
                    print('step',opt.t,steps,round(ts,2),round(value,4),'peak',round(mx.get_peak_memory()/G,2),flush=True)
                if mx.get_peak_memory()>15*G:raise ValueError('device memory limit')
                time.sleep(.018)
            hist.append(float(np.mean(avg)))
    assert opt.t==steps and len(all_ids)+len(skipped)==908
    pressure()
    mx.save_safetensors(str(R/'neo.safetensors'),p)
    save(R/'fit.json',dict(base=read(WEIGHTS/'A/pin.json'),seed=SEED,supervision='mechanically aligned positions of independently reviewed citations, not semantic truth',tasks=list(K),train_ids=sorted(all_ids),excluded_no_matches=skipped,doc_counts=cover,positive_tokens=pos.tolist(),windows=len(data),n_updates=steps,epochs=epochs,batch=batch,weights=sha(R/'neo.safetensors'),trainable=sum(x.size for x in p.values()),train_source=sha(R/'fit-evidence.jsonl'),training_code=sha(R/'locator_neo.py'),trace=sha(R/'fit-trace.jsonl'),elapsed=time.monotonic()-start,peak_gib=mx.get_peak_memory()/G,loss=hist))
if __name__=='__main__':train()
