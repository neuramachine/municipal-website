"""Bounded private executions. Keep all live state read-only and every submitted turn durable."""
from pathlib import Path
from contextlib import nullcontext,contextmanager,closing
import os,sys,importlib,hashlib,time,json,sqlite3,fcntl
import batch_candidate
D0=Path(__file__).resolve().parent
batch_candidate.__path__.insert(0,str(D0/'tools'))
import variant as V
import placement_run as pr
from placement_run import R,P,RR,S,AS,AC,E,F,L,G,W,B,ids,panel,read,write,bindings,basis,frozen,control,init,pricing,codex_plan,run_costs,evidence
assert not sys.flags.optimize and Path(G.__file__)==D0/'tools/agent.py'
assert Path(AC.__file__)==R/'tools/agent_codex.py'
assert pr.digest()==pr.read(pr.SPEC)['source']
os.umask(0o077)
policy=read(D0/'policy.json')
rows={a['id']:a for x in [R,P]for a in read(x/'control.json')['items']}
order=list(dict.fromkeys([*policy['priority'],*rows]))
assert len(rows)==len(order)==len(set(a['sha']for a in rows.values()))==82
assert list(rows)==[*panel,*ids]
def fingerprint():
    files=[D0/'policy.json',D0/'tools/agent.py',D0/'locate.py',D0/'navigation.json',D0/'loop.py',Path(module.__file__),*getattr(module,'OTHERS',[])]
    return pr.digest()|{str(x):L.digest(x)for x in files}
def select(p):
    return dict(name=name,revision=1,**module.select(p))
def tag(p):
    assert not p.keys()&{'local_pages','navigation_trial'}
    a=select(p)
    q=dict(p,navigation_trial=a)
    if a['opening']:q['local_pages']=dict(pages=a['opening'])
    return q
def valid(p):
    if not V.original_valid(p):return False
    if 'navigation_trial'not in p:return 'local_pages'not in p
    try:
        a=select(p)
        return L.encode(a)==L.encode(p['navigation_trial']) and p.get('local_pages')==(dict(pages=a['opening'])if a['opening']else None)
    except (KeyError,TypeError,ValueError,AssertionError,IndexError):return False
def transport(p,body,mode):
    normal=V.original_transport(p,body,mode)
    if mode!='codex' or not p.get('navigation_trial'):return normal
    assert valid(p)
    return module.modify(p,normal)
def bind(n):
    global name,folder,module
    name=n;assert name.isalpha()and name.isascii()
    folder=D0/name
    module=importlib.import_module(name)
    assert Path(module.__file__)==D0/(name+'.py')
    V.tag=tag;AS.valid_review=valid;G.for_transport=transport
    if hasattr(module,'configure'):module.configure()
@contextmanager
def basis_for(i):
    with (bindings()if i in ids else nullcontext()),(basis(i)if i in ids else frozen(i,4))as p:
        m=rows[i];path=Path(m['receipt'])
        assert L.digest(path)==m['receipt_hash'] and L.digest(Path(m['result']))==m['result_hash']
        with closing(L.connect(path,'ro'))as w:
            assert p==S.packet(w,i) and B.prices(w)['turns']==m['turns']
        assert p['bound']['sha']==m['sha'] and (not p.get('scan') or p['scan']['mode']=='local')
        yield p
@contextmanager
def source(i):
    with basis_for(i)as p:
        q=tag(p)
        assert S.current_contract(q) and q==AS.rebuild(E.origin(i)[0],q)
        assert not S.current_contract(dict(q,navigation_trial=dict(q['navigation_trial'],revision=999)))
        assert not S.current_contract(dict(q,local_pages=dict(pages=[9999])))
        W.recheck(q)
        yield q
def preflight(i):
    with source(i)as p,closing(S.init(sqlite3.connect(':memory:')))as w,closing(control(p))as d:
        RR.scans(w,p);init(w,p,d)
        row=w.execute("select * from requests where state='queued'").fetchone()
        assert row['section']=='agent.001'and row['stage']=='initial'
        msg=RR.check_wire(w,p,row)
        assert msg['model']==pricing.SOL
        out=dict(id=i,seal=E.digest(p),source=p['bound']['sha'],opening=p['navigation_trial']['opening'],first=msg)
        if out['opening']:assert msg['images']>=len(out['opening'])
        return out
def usage():
    n=0;units=0;turns=set()
    for file in sorted(D0.glob('*/*.sqlite3')):
        with closing(L.connect(file,'ro'))as db:
            assert not db.execute("select 1 from jobs where state!='received'").fetchone(),file
            for j in db.execute("select response from requests where job is not null"):
                r=json.loads(j[0]);assert r['provider']=='codex' and r['turn'] and r['turn']not in turns
                turns.add(r['turn']);n+=1
                v=run_costs.codex(r['model'],r['tokens'])
                assert not v['unknown']and v['creditUnits']>0
                units+=v['creditUnits']
    return n,units/1e8
def one(i,flight):
    f=folder/f'{i}.sqlite3';out=f.with_suffix('.json')
    assert not out.exists() and not f.exists() and f.resolve().parent==folder
    n,spent=usage()
    with source(i)as p,closing(control(p))as d:
        assert p['bound']['sha']==flight['source'] and E.digest(p)==flight['seal']
        f.touch(mode=0o600,exist_ok=False);start=time.monotonic()
        with closing(S.init(sqlite3.connect(f)))as w:
            RR.scans(w,p);init(w,p,d);turns=[]
            while w.execute('select state from docs').fetchone()[0]=='waiting':
                pending=w.execute("select * from requests where state='queued'").fetchall()
                assert len(pending)==1 and pending[0]['job']is None
                assert not w.execute("select 1 from jobs where state!='received'").fetchone()
                stats=F.record_usage(d,w,i)
                assert not stats['unknown'] and stats['requests']==len(turns)<20 and not S.setting(w,'paused')and not W.spent(w)
                row=pending[0];info=RR.check_wire(w,p,row)
                if not turns:assert info==flight['first']
                info['before']=time.time()
                assert not (D0/'STOP').exists() and n<1000 and 600-spent>=(17 if info['model']==pricing.SOL else 66)
                print('send',i,row['section'],row['stage'],info['model'],'used',n,round(spent,4),flush=True)
                AC.dispatch(w,d,p)
                rec=w.execute('select * from requests where id=?',(row['id'],)).fetchone()
                r=json.loads(rec['response'])
                assert rec['state']=='done'and r['rendered_sha256']==info['render']and r['developer_rules'] and r['isolated_review']
                assert r['serviceTier']=='default' and r['effort']=='low' and r['model']==info['model'] and r['turn']
                cost=run_costs.codex(r['model'],r['tokens'])
                assert not cost['unknown']and cost['creditUnits']>0
                credits=cost['creditUnits']/1e8;n+=1;spent+=credits
                info.update(credits=credits,elapsed=time.time()-info['before'],turn=r['turn'])
                turns.append(info)
                print('received',i,row['section'],round(credits,5),round(info['elapsed'],1),'s',flush=True)
                W.advance(w)
            count=F.record_usage(d,w,i)
            assert not count['unknown'] and count['requests']==len(turns)and not W.spent(w)
            assert not w.execute("select 1 from jobs where state!='received'").fetchone()
            F.verify_replies(w,p,render=True)
            v=evidence(w,i,f)
            v.update(elapsed=time.monotonic()-start,steps=turns,cost=B.prices(w))
            assert len(v['requests'])==v['cost']['calls']==len(turns)
            write(out,v)
            print('finished',i,v['scope'],len(turns),round(v['cost']['credits'],5),'vs',round(rows[i]['credits'],5),flush=True)
def main():
    bind(sys.argv[1])
    action=sys.argv[2];work=[int(x)for x in sys.argv[3:]] or order
    assert len(set(work))==len(work) and set(work)<=rows.keys()
    folder.mkdir(exist_ok=True)
    with (D0/'run.lock').open('a')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        spec=folder/'design.json'
        if action=='prepare':
            assert not spec.exists()and any(m['name']==pricing.SOL and 'low'in m['efforts']for m in codex_plan.models())
            write(spec,dict(method=module.__doc__,source=fingerprint(),order=order))
        assert read(spec)['source']==fingerprint()
        if action=='usage':
            print(usage());return
        for i in work:
            assert read(spec)['source']==fingerprint()
            if (D0/'STOP').exists():break
            path=folder/'preflight'/f'{i}.json';path.parent.mkdir(exist_ok=True)
            if (folder/f'{i}.json').exists():
                assert (folder/f'{i}.sqlite3').exists();continue
            if not path.exists():
                info=preflight(i);write(path,info)
                print('ready',i,info['opening'],flush=True)
            if action=='run':
                one(i,read(path))
                from evaluate import check_one
                if not check_one(name,i):
                    print('stop for regression',i,flush=True);break
            else:assert action in ('prepare','check')
        print('accounting',usage(),flush=True)
if __name__=='__main__':main()
