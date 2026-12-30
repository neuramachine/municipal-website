"""Build a private, source-only index with the previously trained Hebrew locator. No judgments."""
from pathlib import Path
import time,json,sqlite3,hashlib,os
from contextlib import closing
from pointer_test import R,sha,digest,read,rows,pages,tokenizer,locate,pressure,init,SEED,mx,G
import selection_policy as geo
D=Path(__file__).resolve().parent
dest=D/'navigation.json'
assert not dest.exists() and __debug__
assert read(R/'fit.json')['weights']==sha(R/'neo.safetensors')
old={v['sha']:v for v in rows(R/'local-predictions.jsonl')}
trained={v['sha']for v in rows(R/'fit-evidence.jsonl')}
seq=read(R/'control.json')['items'] + read(R/'placement/control.json')['items']
assert len(seq)==len(set(a['sha'] for a in seq))==82
assert not trained.intersection(a['sha']for a in seq)
init(SEED);t=tokenizer()
p=mx.load(str(R/'neo.safetensors'));mx.eval(p)
data={};fresh=0
for a in seq:
    pressure()
    with closing(sqlite3.connect('file:'+a['receipt']+'?mode=ro&immutable=1',uri=True))as db:
        packet=json.loads(db.execute('select packet from docs').fetchone()[0])
    assert a['sha']==packet['bound']['sha'] and packet['bound']['id']==a['id']
    source=[packet['excerpts'][str(n+1)]for n in range(len(packet['excerpts']))]
    sig=digest('\n'.join(source));v=old.get(a['sha'])
    if v:
        assert v['signature']==sig
        loc=v['loc'];elapsed=0
    else:
        st=time.monotonic();_,loc=locate(t,p,source);elapsed=time.monotonic()-st
        fresh+=1
    positions={}
    for head,hits in loc.items():
        for z in hits:
            page=z['page'];txt=source[page-1];at=z['at'];line=z['line']
            assert 0<=at<len(txt) and txt[at].strip()and line==txt.count('\n',0,at)+1
            positions.setdefault(head,[]).append([page,line])
    geos=(geo.opening(packet)or{}).get('pages',[])
    data[a['sha']]=dict(text=sig,addresses=positions,layout=geos,elapsed=elapsed)
    print(a['id'],geos,positions.get('title',[]),round(elapsed,3),flush=True)
pressure()
meta=dict(neo=read(R/'fit.json')['weights'],geometry=geo.digest,docs=data,peak=mx.get_peak_memory()/G,new=fresh)
with dest.open('x')as f:json.dump(meta,f,sort_keys=True,indent=1)
print('complete',len(data),fresh,meta['peak'])
