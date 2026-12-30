"""Child process with Decision Desk's actual interpreter and import path. No inference."""
import json
import os
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parents[3]/'development/municipal_intelligence_refresh/decision_pipeline'
sys.path.insert(0,str(HERE))


def refused(call,reason):
    try:
        call()
    except ValueError as exc:
        if reason in str(exc):
            return str(exc)
        raise
    raise AssertionError('Expected refusal: '+reason)


def check(folder,controls):
    os.environ['DECISION_WORK']=str(folder/'decision')
    import pipeline as P, store as S, render, collection_targets as targets, contract
    archive=folder/'corpus.sqlite3'
    assert S.WORK.parent==folder and archive.is_file() and not S.WORK.exists()
    with S.connect() as db:
        # Use the real historical city/byte membership and the isolated collection ledger.
        sync=lambda:S.sync(db,archive,S.BASE,collection=folder/'collection.sqlite3')
        counts=sync()
        assert sync()['added']==0 and counts['sources']==len(controls)
        cities=json.loads(db.execute("select value from meta where name='cities'").fetchone()[0])
        out={}
        for did,expected in controls.items():
            d=S.get(db,did)
            assert (cities[d['city']],d['sha'],d['url'],d['stage'])==(
                expected['city'],expected['sha'],expected['url'],'inbox')
            alias=json.loads(db.execute('select details from aliases where doc=?',(did,)).fetchone()[0])
            claim=alias['coverage']['council']
            assert claim['years']==[int(expected['date'][:4])] and claim['evidence']==Path(expected['review']).name
            assert d['text_pages']==expected['text_pages']
            P.prepare(db,d['key'])
            d=S.get(db,did)
            info=render.manifest(d,verify=True)
            job=P.claim(db,'offline-source-check',doc=did,stage='read')
            request=json.loads(Path(job['request']).read_bytes())
            assert [v['page'] for v in info['pages']]==list(range(1,expected['pages']+1))
            assigned=P.page_range(d,info)
            assert assigned and request['pages']==assigned and request['evidence']==info['pages'][:len(assigned)]
            assert request['task']=='read' and request['sha256']==d['sha'] and request['source_url']==d['url']
            assert request['source_id']==did and request['original']==d['path'] and request['municipality']==d['city']
            P.release(db,job['token'],'Offline readback only')
            assert not P.available(db,stage='extract',key=d['key'])
            out[did]=dict(stage=d['stage'],coverage=claim,pages=info['pages'],manifest=d['manifest'],
                role_filter=alias.get('archive_role'),topics=alias.get('source_topics'),
                task=request['task'],first_assignment=assigned,decision_eligible=False)
        assert not db.execute("select 1 from jobs where state='open'").fetchone()
        # Mutate only disposable copies. No verdicts, approvals or translations are submitted.
        failures={}
        copy=Path(d['path'])
        assert copy.resolve().is_relative_to(folder) and copy.stat().st_nlink==1
        raw=copy.read_bytes()
        try:
            copy.write_bytes(raw+b'changed')
            failures['changed_original']=refused(lambda:P.current(db,d),'hash mismatch')
        finally:
            copy.write_bytes(raw)
        P.current(db,d)
        img=S.WORK/'pages'/d['sha']/'page-1.png'
        raw=img.read_bytes()
        try:
            img.write_bytes(b'')
            failures['changed_page']=refused(lambda:render.manifest(d,verify=True),'Evidence changed')
        finally:
            img.write_bytes(raw)
        render.manifest(d,verify=True)
        failures['no_review']=refused(lambda:P.reviewed_date(db,d,{1:''}),'Incomplete source review')
        for name,when in [('absent',None),('calendar','2025-02-30'),('conflict','2025-01-02')]:
            # Adversarial contract inputs only. Never inserted in a database.
            values=[] if not when else ['2025-01-01',when]
            pages=[dict(page=n,english=x,source_date=dict(role='meeting',value=x,quote=x))
                   for n,x in enumerate(values,1)]
            failures[name]=refused(lambda:contract.source_date(pages),
                {'calendar':'Invalid date','conflict':'Conflicting','absent':'No verified'}[name])
        failures['role']=refused(lambda:P.check_meeting_date({'date':expected['date']},
            dict(role='document',page=1,value=expected['date'])),'does not match')
        assert contract.decision_day(dict(date_role='signature',action_date=None),{'date':expected['date']}) is None
        assert not targets.coverage({},expected['city'],did,d['sha'],{},S.ROOT)
        assert not targets.coverage({'verified_coverage':{'council':{}}},expected['city'],did,d['sha'],{},S.ROOT)
        return dict(rules=S.RULES,history=str(S.BASE),cities=sorted(cities.values()),sync=counts,
                    controls=out,refusals=failures,open_jobs=0,decisions=db.execute('select count(*) from records').fetchone()[0])


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Run checks with assertions enabled')
    root=Path.cwd().resolve()
    assert root.parent==Path(__file__).resolve().parent/'work' and root.name.startswith('handoff-')
    print(json.dumps(check(root,json.load(sys.stdin)),ensure_ascii=False))
