"""No model or permit. Use the real application coordinator with deterministic packet replies."""
import json
import sys
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from inputs import WORK,check,sha,read,encode,ro
# Reopen the retained pair under the exact original contract. Fixtures and tests
# continue exercising current code. Validate every archived module before import.
if __name__=='__main__' and sys.argv[1:]==['serve']:
    from hashlib import sha256
    from inputs import REFRESH,digest
    original='868f837dd2570307e0db630a9ae2c03fc1d72c74661e9f1bf83b99f5f5befb34'
    package=WORK/'phase6c4/previous/municipal_research'
    with ro(WORK/'phase6c3/case/research.sqlite3') as connection:
        definition=json.loads(connection.execute('select body from contracts where id=?',(original,)).fetchone()[0])
    check(digest(definition)==original and definition['implementation']=={
        p.name:sha256(p.read_bytes()).hexdigest() for p in package.glob('*.py')},'Archived modules changed')
    sys.path.insert(0,str(package.parent))
    import municipal_research
    municipal_research.__path__=[str(package),str(REFRESH/'municipal_research')]
    from municipal_research import contracts
    check(contracts.CONTRACT==original,'Preview contract drift')
import verify_agent_research as web
from municipal_research import ledger,coordinator,evidence,contracts as c
from municipal_research.fixtures import progressive as fixture

BASE=WORK/'phase6c3'
PORTS={'A':32284,'B':32285}

def run(root):
    snap,late,readings=fixture.seed(root)
    ledger.initialize(root)
    prior=None
    result={}
    for side,port in PORTS.items():
        if prior:
            snap=fixture.arrive(root,snap,late)
        delta=ledger.observe(root,snap)
        job=ledger.plan(root,fixture.OBJECTIVE,side,prior,investigation=True)
        stub=fixture.Script(readings,side=='B')
        rev=coordinator.run(root,job,simulation=stub)
        check(rev,ledger.status(root,job)['reason'])
        with ledger.db(root) as db:
            data=ledger.validate_revision(db,rev,c.CONTRACT)
            check(data['verification']=='verified' and not data['publication_eligible'],'Incomplete fixture')
            if prior:
                active=web.ed.resolve(db,root,'active')[0]
                check(active==result['A']['edition'],'Premature switch')
        projected=web.build(root,rev)
        settings=projected['settings']
        key=projected['edition']
        site=read(root/key/'timeline.json')
        with ro(root/key/'knowledge.sqlite3') as db:
            for _,ident,details in db.execute('select kind,id,details from items'):
                check(json.loads(details)['claims']==projected['questions'][ident]['claims'],'Stale retrieval dependency')
            check(db.execute('pragma integrity_check').fetchone()[0]=='ok','Broken SQLite file')
        check(all(x['images']<=c.LIMITS['images'] for x in stub.calls),'Image cap')
        check({x['relation'] for x in projected['edges']}=={'connection','distinct'},'Collapsed link kinds')
        event,=[v for v in data['objects'].values() if v['stage']=='installation']
        check({v['role']:v['date'] for v in event['dates']}=={'installation':'2025-05-19','report':'2025-05-22'},
              'Conflated action and reporting')
        check(len([v for v in data['objects'].values() if v['kind']=='money'])==6,'Split table')
        check(sorted((x['subject'],x['money'][0]['amount']) for x in data['objects'].values()
                     if x['stage']=='expenditure')==[('816','48000'),('861','31000')],'Swapped financial attribution')
        gap,=[v for v in data['objects'].values() if v['kind']=='gap']
        check(not gap['date'] and gap['coverage_snapshot']==data['snapshot'] and
              (gap['coverage_through'],gap['coverage_scope'])==
              ((snap['horizon'],'inventory') if side=='A' else ('','cited evidence')),'Coverage used as date')
        # Re-open the same job and active edition. No extra receipts or writes.
        before=len(stub.calls)
        def counts():
            with ledger.db(root) as db:
                return [db.execute('select count(*) from '+t).fetchone()[0] for t in
                        ('turns','history','findings','grants','editions','revisions')]
        state=counts()
        path=Path(projected['knowledge'])
        stamp=path.stat().st_mtime_ns,sha(path)
        check(not ledger.observe(root,snap) and job==ledger.plan(root,fixture.OBJECTIVE,side,prior,investigation=True)
              and coordinator.run(root,job,simulation=stub)==rev and web.ed.build(root,rev)==key and
              len(stub.calls)==before and counts()==state and stamp==(path.stat().st_mtime_ns,sha(path)),'Replay writes')
        result[side]=dict(projected,job=job,delta=delta,calls=stub.calls,history_counts=state,proposal=data,
            urls={q:'http://127.0.0.1:'+str(port)+'/?question='+q+'&layer=2' for q in projected['questions']},
            timeline=str(root/key/'timeline.json'),presentation=str(root/key/'presentation.json'),
            reused_previous=prior,verified_prior_until_switch=bool(prior),
            replay=dict(new_assignments=0,new_records=0,index_rewritten=False))
        prior=rev
    left,right=result['A'],result['B']
    first,last=(v['proposal'] for v in (left,right))
    old,new=first['objects'],last['objects']
    preserved=[k for k,v in old.items() if new.get(k)==v]
    check({x['kind'] for k,x in old.items() if k not in preserved}=={'answer','gap'},'Unrelated revision')
    check(left['questions'].keys()==right['questions'].keys(),'Unstable questions')
    revised,=[k for k,x in left['questions'].items() if right['questions'][k]!=x]
    check('30.6.2025' in left['questions'][revised]['answer'] and
          '24.5.2025' in right['questions'][revised]['answer'],'Missing status revision')
    check(left['encoder_inputs']==right['encoder_inputs'] and not right['settings']['changed_inputs']
          and len(right['settings']['refreshed_routes'])==1,'Unexpected re-encoding')
    open_before={k for k,v in old.items() if v['kind']=='gap'}
    check(open_before and not open_before.intersection(new) and any(v['kind']=='gap' for v in new.values())
          and any(v['stage']=='resolution' for v in new.values()),'Unknown silently lost')
    for n in ('issues','records','events','menu_questions'):
        check(read(Path(left['timeline']))[n]==read(Path(right['timeline']))[n],'Changed unrelated content')
    result['summary']=dict(simulation=True,genuine_inference=False,human_approval=False,
        unchanged_objects=preserved,unchanged_readings=sorted(k for k,v in first['units'].items() if last['units'].get(k)==v),
        revised_question=revised,old=left['questions'][revised]['answer'],new=right['questions'][revised]['answer'],
        replay='No additional turns, revisions, grants or index changes.',ledger=str(root/'research.sqlite3'),
        originals=[str(f) for f in sorted(root.glob('*.pdf'))],contract=c.CONTRACT)
    return result

def prepare(folder):
    result=run(folder/'case')
    for side in PORTS:
        (folder/(side+'.json')).write_text(json.dumps(result[side],ensure_ascii=False,indent=2))
    (folder/'comparison.json').write_text(json.dumps(result['summary'],ensure_ascii=False,indent=2))
    print(result['summary']['revised_question'])

def serve(folder):
    root=folder/'case'
    with ExitStack() as stack:
        for side,port in PORTS.items():
            key=read(folder/(side+'.json'))['edition']
            with ledger.db(root) as db:
                web.ed.select(db,root,key)
            h=web.research_preview.handler(root,key,resolve=web.ed.resolve,original=evidence.original,page=evidence.page)
            counts={k:(len(x['searchable']),x['total']) for k,x in read(folder/(side+'.json'))['proposal']['coverage'].items()}
            server=stack.enter_context(ThreadingHTTPServer(('127.0.0.1',port),web.private_dashboard(h,counts)))
            if side=='A':
                Thread(target=server.serve_forever,daemon=True).start()
            else:
                server.serve_forever()

if __name__=='__main__':
    {'prepare':prepare,'serve':serve}[sys.argv[1]](BASE)
