"""Compare local navigation with existing 2400-character controls. No evidence is removed from actual Desk readers."""
from locator_neo import *
def locate(t,p,source):
    s='\n'.join(source)
    if not s:return [],{}
    blocks=math.ceil(len(s)/200)
    scores=np.zeros((blocks,len(K)),np.float32)
    top=np.full((blocks,len(K)),-1,np.int32)
    stream=iter(windows(t,s));import itertools
    while pack:=list(itertools.islice(stream,6)):
        pressure()
        x,n=pad([v[0]for v in pack],3)
        batch=np.asarray(mx.sigmoid(logits(p,x,n)))
        assert np.isfinite(batch).all()
        for (ids,offsets),z in zip(pack,batch):
            # Each score is the mean of the strongest few tokens near a location.
            spans=np.array(offsets);indices=np.flatnonzero(spans[:,1]>spans[:,0])
            col=spans[indices,0]//200
            for k in np.unique(col):
                inside=indices[col==k]
                values=z[inside]
                conf=np.sort(values,axis=0)[-4:].mean(axis=0)
                peaks=spans[inside[values.argmax(axis=0)],0]
                best=conf>scores[k]
                scores[k,best]=conf[best];top[k,best]=peaks[best]
        time.sleep(.008)
    # Fixed budget comparison as in the prior lexical study.
    if len(s)<=2400:ranges=[[0,len(s)]]
    else:
        seen=set(range(6));m=len(scores)
        for _ in range(3):
            free=[i for i in range(m-1)if i not in seen and i+1 not in seen]
            weight=1-.85*scores[sorted(seen),:].max(0)
            if not free:
                seen.update(sorted(set(range(m))-seen,key=lambda i:-scores[i]@weight)[:2]);continue
            rank=(scores[1:]+scores[:-1]-.5*scores[1:]*scores[:-1])@weight
            best=max(free,key=lambda i:rank[i])
            seen.update((best,best+1))
        ranges=[]
        for i in sorted(seen):
            a,b=i*200,min(i*200+200,len(s))
            if ranges and a==ranges[-1][1]:ranges[-1][1]=b
            else:ranges.append([a,b])
        gap=2400-sum(b-a for a,b in ranges)
        if gap:
            assert ranges[-1][1]==len(s)and ranges[-1][0]-gap>=ranges[-2][1]
            ranges[-1][0]-=gap
    assert sum(b-a for a,b in ranges)==min(2400,len(s))
    # Pointers never carry dates, normalized values, proposed topics or text.
    offsets=np.cumsum([0]+[len(a)+1 for a in source])
    addresses={}
    for j,name in enumerate(K):
        v=[]
        for b in np.argsort(-scores[:,j],kind='stable'):
            pos=int(top[b,j])
            if pos<0:continue
            n=int(np.searchsorted(offsets,pos,side='right')-1)
            local=pos-int(offsets[n]);u=source[n]
            if local>=len(u)or not u[local].strip():continue
            line=u.count('\n',0,local)+1
            if any(a['page']==n+1 and abs(a['line']-line)<6 for a in v):continue
            v.append(dict(page=n+1,line=line,at=local,score=float(scores[b,j])))
            if len(v)>=(3 if name=='support'else 1):break
        addresses[name]=v
    return ranges,addresses
def cases():
    later=rows(R/'later-evidence.jsonl')
    blind=sorted([v for v in later if v['anchored'] and v['size']>2400],key=lambda v:digest('desk-savings-locator/'+v['sha']))[:200]
    assert len(blind)==200
    prior=rows(R/'earlier-evidence.jsonl')
    return blind,prior
def predict():
    init(SEED)
    assert read(R/'fit.json')['weights']==sha(R/'neo.safetensors')
    p=mx.load(str(R/'neo.safetensors'));mx.eval(p);t=tokenizer()
    blind,prior=cases()
    fp=R/'local-predictions.jsonl'
    prev={a['id'] for a in rows(fp)} if fp.exists()else set()
    with fp.open('a')as out:
        for ix,r in enumerate(blind+prior):
            if r['id']in prev:continue
            if ix%20==0:print('navigation',ix,'peak GiB',round(mx.get_peak_memory()/G,2),flush=True)
            source=pages(r);pressure()
            start=time.monotonic()
            ranges,loc=locate(t,p,source)
            emit(out,id=r['id'],signature=r['signature'],sha=r['sha'],ranges=ranges,loc=loc,seconds=time.monotonic()-start,peak=mx.get_peak_memory()/G)
def score():
    blind,prior=cases()
    forecasts={x['id']:x for x in rows(R/'local-predictions.jsonl')}
    assert len(forecasts)==len(blind)+len(prior)
    controls={x['id']:x for x in read(S/'text/comparison.json')['later']['items']}
    anchors={x['id']:x for x in rows(S/'text/later-anchors.jsonl')}
    result=[];not_found=Counter()
    for r in blind:
        i=r['id'];guess=forecasts[i];truth=anchors[i];old=controls[i]
        assert truth['signature']==r['signature']==guess['signature'] and truth['size']==r['size']
        original={v['index']:v for v in old['hits']};hits=[]
        for j,item in enumerate(truth['anchors']):
            if not item['hits']:
                not_found[item['kind']]+=1
                assert j not in original
                continue
            rec=original[j];assert rec['kind']==item['kind']
            covered=any(a<=lo and hi<=b for _,lo,hi in item['hits']for a,b in guess['ranges'])
            hits.append(dict(rec,neo=covered))
        result.append(dict(id=i,ocr=r['ocr'],city=r['city'],hits=hits,narrated=truth['narrated'],sha=r['sha']))
    summary={};permitted=[]
    for tag in ['all','native','ocr']:
        sel=[r for r in result if tag=='all'or r['ocr']==(tag=='ocr')]
        section=dict(n=len(sel),cities=len(set(r['city']for r in sel)),metrics={})
        for k in (*K,'proceedings'):
            v=[(r['id'],a)for r in sel for a in r['hits'] if a['kind']==k or (k=='proceedings' and r['narrated']and a['kind']=='role')]
            n=len(v);counts={metric:sum(a[metric]for _,a in v)for metric in ['neo','learned','front','ends','real_open']}
            best=max(counts[key]for key in ['learned','front','ends'])
            row=dict(n=n,counts=counts,margin=(counts['neo']-best)/n if n else None,permitted=n>=30 and counts['neo']>best)
            if tag=='all' and k in K and row['permitted']:permitted.append(k)
            section['metrics'][k]=row
            print(tag,k,n,counts,flush=True)
        summary[tag]=section
    save(R/'navigation.json',dict(model=sha(R/'neo.safetensors'),source=str(S/'text/later-anchors.jsonl'),baseline=str(S/'text/comparison.json'),meaning='Historical citation coverage, not field accuracy. learned is the previous lexical selector. real_open is the actual usually much longer input. Unaligned citations excluded.',unmapped=not_found,allowed=permitted,metrics=summary,seconds=sum(f['seconds']for f in forecasts.values()),max_peak=max(f['peak']for f in forecasts.values()),cases=result))
if __name__=='__main__':predict();score()
