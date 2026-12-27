from date_review import *
import sys,fcntl
from contextlib import closing
def documents():
    return [int(i) for i,v in read(q.SPEC)['items'].items() if v['branch'] in ('layout','nearby')]
def signatures():
    assert q.files()==read(q.SPEC)['source']
    h={str(k):L.digest(k)for k in [Path(__file__),HERE/'date_review.py',LAB/'paired.json',LAB/'labels.json',q.SPEC]}
    for i in documents():
        for f,v in read(OUT/'checks'/f'{i}.json')['hashes'].items():
            assert L.digest(Path(f))==v;h[f]=v
    return h
def reuse(w,prior,r):
    old=prior.execute('select * from requests where id=?',(r['id'],)).fetchone()
    assert old and old['state']=='done'
    for k in ('id','doc','section','model','stage','output_limit','seal','estimate'):
        assert old[k]==r[k],k
    job=prior.execute('select * from jobs where id=?',(old['job'],)).fetchone()
    assert job['state']=='received'
    with w:
        w.execute('insert into jobs values('+','.join('?'*len(job))+')',tuple(job))
        w.execute("update requests set job=?,response=?,answer=?,counted=?,state='done' where id=?",
            (old['job'],old['response'],old['answer'],old['counted'],r['id']))
    return json.loads(old['response'])['turn']
def replay(i):
    path=OUT/f'{i}.sqlite3'
    with lp.source(i)as p,closing(lp.S.init(lp.sqlite3.connect(':memory:')))as w,closing(lp.control(p))as d,closing(L.connect(path,'ro'))as old:
        assert p==lp.S.packet(old,i)
        lp.RR.scans(w,p);lp.init(w,p,d)
        ids={};changed=None
        while w.execute('select state from docs').fetchone()[0]=='waiting':
            r,=w.execute("select * from requests where state='queued'").fetchall()
            request=lp.RR.check_wire(w,p,r)
            prev=old.execute('select * from requests where id=?',(r['id'],)).fetchone()
            if not prev:
                assert r['stage']=='adjudicate'
                changed=request;break
            assert request['render']==json.loads(prev['response'])['rendered_sha256']
            ids[r['id']]=reuse(w,old,r)
            lp.F.verify_replies(w,p,render=True)
            lp.W.advance(w)
        if not changed:
            result=lp.evidence(w,i,path)
            saved=read(OUT/f'{i}.json')
            assert all(v==saved[k]for k,v in result.items())
        return dict(retained=ids,first_changed=changed)
def dispatch(w,d,p):
    i=p['bound']['id']
    row,=w.execute("select * from requests where state='queued'").fetchall()
    item=plan['items'][str(i)]
    with closing(L.connect(OUT/f'{i}.sqlite3','ro')) as old:
        if row['id']in item['retained']:
            assert reuse(w,old,row)==item['retained'][row['id']]
            print('exact receipt',i,row['section'],flush=True)
            return
        assert not old.execute('select 1 from requests where id=?',(row['id'],)).fetchone()
    assert row['stage']=='adjudicate' and row['model']==lp.pricing.SOL
    info=lp.RR.check_wire(w,p,row)
    if info['section']==item['first_changed']['section']:assert info==item['first_changed']
    assert not (HERE/'STOP').exists()
    print('new final review',i,row['section'],flush=True)
    send(w,d,p)
if __name__=='__main__':
    configure();lp.D0=HERE;lp.folder=NEW
    NEW.mkdir(exist_ok=True);spec=HERE/'plan.json'
    with (HERE/'lock').open('a')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if sys.argv[1]=='prepare':
            assert not spec.exists() and not list(NEW.glob('*.sqlite3'))
            items={}
            for i in documents():
                item=items[i]=replay(i)
                print(i,len(item['retained']),item['first_changed']and item['first_changed']['section'],flush=True)
            write(spec,dict(files=signatures(),items=items,method='Same private 82-PDF workflow. Only change enhanced date disputes and planning review. Full price on all reused readings. No API. One history per changed case. No paid reruns. Existing safeguards and cap. 10% total, 15% per correct, critical P99/R90 per field, secondary dates P99/R80, topics P95, supported-field preservation and source review before unseen qualification.'))
        else:
            assert sys.argv[1]=='run'
            plan=read(spec);send=lp.AC.dispatch;lp.AC.dispatch=dispatch
            for key,item in plan['items'].items():
                if not item['first_changed']:continue
                i=int(key);assert signatures()==plan['files']
                if (NEW/f'{i}.json').exists():continue
                assert item==replay(i)
                lp.one(i,read(OUT/'preflight'/f'{i}.json'))
            print('including retained prefix',lp.usage())
