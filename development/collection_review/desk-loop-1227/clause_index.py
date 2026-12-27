"""Source retrieval only. Index matching text, never answers or candidate labels."""
from collections import defaultdict
from pathlib import Path
import hashlib,json
D=Path(__file__).resolve().parent
index=D/'clause-index.json'
WIDTH=14
def normalize(s):
    return ''.join(c for c in s.casefold() if c.isalpha())
def spans(s):
    txt=normalize(s)
    for n in range(len(txt)-WIDTH+1):
        yield n,txt[n:n+WIDTH]
def digest(x):return hashlib.sha256(x.encode()).hexdigest()
def build():
    import loop as lp
    banned={v['sha']for v in lp.rows.values()}
    training=lp.R/'fit-evidence.jsonl'
    texts=set()
    refs={}
    for rec in map(json.loads,training.open()):
        assert rec['sha']not in banned
        if rec['size']<=lp.AS.MAX_CHARS:continue
        with lp.closing(lp.L.connect(Path(rec['worker']),'ro'))as w:
            row=w.execute('select packet,result from docs where id=?',(rec['id'],)).fetchone()
            if not row or not row['result']:continue
            v=json.loads(row['result'])
            c=(v.get('claims')or{}).get('use')or{}
            if c.get('value')!='restricted' or not {'initial','independent'}<=set(c.get('verified_by',[])):continue
            p=json.loads(row['packet'])
            assert v['sha256']==p['bound']['sha']==rec['sha'] and p['bound']['id']==rec['id']
            quotes=set()
            for role in ('initial','independent'):
                use=v['readings'][role]['rows']['use']
                assert use['value']=='restricted' and use['status']=='supported'
                for k in ('printed','reason'):
                    quotes.update(s for _,s in spans(use.get(k)or''))
            # Only actual text from delivered originals in both a citation and the source.
            confirmed=set()
            for obj in c.get('evidence',{}).values():
                if not obj.get('text'):continue
                page=p['excerpts'].get(str(obj['source']))
                if not page or normalize(obj['text']) not in normalize(page):continue
                confirmed.update(s for _,s in spans(obj['text']) if s in quotes)
            if confirmed:
                texts.update(confirmed)
                refs[rec['sha']]=dict(original=rec['worker'],receipt=digest(row['result']),n=len(confirmed))
    assert texts and refs
    lp.write(index,dict(training=lp.L.digest(training),width=WIDTH,receipts=refs,keys=sorted(set(map(digest,texts)))))
    print(len(refs),len(texts))
def hits(s,keys):
    # Propose a location only if at least two window lengths of text are shared.
    count=end=0
    for n,k in spans(s):
        if digest(k)in keys:
            count+=n+WIDTH-max(end,n);end=n+WIDTH
    return count
if __name__=='__main__':
    assert not index.exists()
    build()
