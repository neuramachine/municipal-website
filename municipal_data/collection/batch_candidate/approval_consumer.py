"""Disposable Decision Desk consumer. Never submit a reading or modify the history."""
from contextlib import closing
import json
import os
from pathlib import Path
import sys
from decision_check import refused  # installs the Decision Desk import path


def check(root,inputs):
    os.environ['DECISION_WORK']=str(root/'decision')
    import store as S, pipeline as P, render, contract, batches
    assert S.WORK.parent==root and not S.WORK.exists()
    archive=root/'corpus.sqlite3'
    ledger=root/'collection.sqlite3'
    docs=inputs['merged']
    with closing(S.read_db(S.BASE)) as history:
        cities=dict(history.execute('select city,id from cities'))
        assert len(cities)==29
    with S.connect() as db:
        first=S.sync(db,archive,S.BASE,collection=ledger)
        active=lambda:dict(db.execute('select doc,stage from docs where active'))
        before=active()
        assert before=={inputs['control']:'inbox'}
        assert batches.known_cities(db)=={v:k for k,v in cities.items()}
        second=S.sync(db,archive,S.BASE,collection=ledger,collection_authorities=True)
        assert second['added']==len(docs) and set(active())==set(before)|set(docs)
        scope=batches.city_info(db)
        assert len(scope)==224 and all(scope[key]['name']==name for name,key in cities.items())
        for city,code,he,home,source in inputs['authorities']:
            added=scope['authority-'+str(code)]
            assert (added['name'],added['code'],added['he'])==(city,code,he)
        again=S.sync(db,archive,S.BASE,collection=ledger)
        assert again['added']==again['changed']==again['retired']==0
        assert batches.city_info(db)==scope
        assigned={}
        refusals={}
        for did,expected in docs.items():
            d=S.get(db,did)
            alias=json.loads(db.execute('select details from aliases where doc=?',(did,)).fetchone()[0])
            assert d['stage']=='inbox' and d['sha']==expected['sha'] and d['url']==expected['url']
            assert alias['source_topics']==expected['topics'] and d['text_pages']==expected['text_pages']
            if expected['new']:
                assert alias['archive_role']==expected['role'] and not alias.get('coverage')
            assert Path(d['path']).resolve().is_relative_to(root)
            P.prepare(db,d['key'])
            d=S.get(db,did)
            info=render.manifest(d,verify=True)
            assert [x['page'] for x in info['pages']]==list(range(1,expected['pages']+1))
            job=P.claim(db,'isolated-source-check',doc=did,stage='read')
            request=json.loads(Path(job['request']).read_bytes())
            nums=P.page_range(d,info)
            assert nums and request['pages']==nums and request['evidence']==info['pages'][:len(nums)]
            assert (request['task'],request['sha256'],request['source_url'],request['source_id'],
                    request['original'],request['municipality'])==('read',d['sha'],d['url'],did,d['path'],d['city'])
            P.release(db,job['token'],'Simulated assignment. No translation or decision submitted.')
            assert not P.available(db,stage='extract',key=d['key'])
            refusals[did]=refused(lambda:P.reviewed_date(db,d,{1:''}),'Incomplete source review')
            refusals[did+'/english']=refused(lambda:P.english(db,d),'Translation gate incomplete')
            assigned[did]=dict(city=expected['city'],sha=d['sha'],role=alias.get('archive_role'),
                topics=alias['source_topics'],pages=len(info['pages']),manifest_sha256=d['manifest'],
                first_pages=nums,task=request['task'],
                released=True,decision_eligible=False)
        for role,day in [('meeting','2026-02-30'),('publication','2026-02-01'),
                         ('deadline','2026-02-01'),('reporting','2026-02-01')]:
            page=dict(page=1,english=day,source_date=dict(role=role,value=day,quote=day))
            refusals[role]=refused(lambda:contract.source_date([page]),'Invalid date')
        refusals['issue_for_meeting']=refused(lambda:P.check_meeting_date({'date':'2026-02-01'},
            dict(role='document',page=1,value='2026-02-01')),'does not match')
        assert contract.decision_day(dict(date_role='signature',action_date=None),dict(date='2026-02-01')) is None
        assert not db.execute("select 1 from jobs where state='open'").fetchone()
        assert not db.execute('select 1 from records').fetchone()
        return dict(base=str(S.BASE),cities=sorted(cities),current=first,current_queue=before,
                    municipalities={k:v['name'] for k,v in scope.items()},expanded=second,repeat=again,
                    source_review=assigned,refusals=refusals,open_jobs=0,decisions=0)


def browser_check(root,phase='decision'):
    """Serve only the isolated queue. No startup sync, schedulers or model jobs."""
    import subprocess
    import threading
    os.environ['DECISION_WORK']=str(root/'decision')
    import server
    assert server.WORK==root/'decision' and (server.WORK/'desk.sqlite3').is_file()
    script=Path(__file__).with_name('desk_check.cjs')
    version=server.sha((server.HERE/'web/app.js').read_bytes())
    with server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http:
        thread=threading.Thread(target=http.serve_forever)
        thread.start()
        try:
            url='http://127.0.0.1:'+str(http.server_port)
            return [json.loads(subprocess.check_output(['node',script,url,width,phase,version],timeout=40))
                    for width in ('1366','390')]
        finally:
            http.shutdown()
            thread.join(5)
            assert not thread.is_alive()


def synthetic(root,data):
    """Run both simulated source passes on a synthetic PDF, stopping before extraction."""
    os.environ['DECISION_WORK']=str(root/'decision')
    import store as S, pipeline as P, batches, server
    did=data['doc']
    assert S.WORK.parent==root and not S.WORK.exists() and data['simulated'] is True
    with S.connect() as db:
        sync=lambda:S.sync(db,root/'corpus.sqlite3',S.BASE,collection=root/'collection.sqlite3',
                           collection_authorities=True)
        sync()
        assert sync()['added']==0
        d=S.get(db,did)
        assert d['stage']=='inbox' and d['sha']==data['sha']==S.digest(Path(d['path']))
        assert not server.detail(db,d['key']).get('collectionObservations')
        alias=json.loads(db.execute('select details from aliases where doc=?',(did,)).fetchone()[0])
        assert alias['source_topics']==data['topics'] and alias.get('collection_observations',[])==data['observations']
        assert alias['collection_topic_coverage']=='partial'
        if 'context' in data:
            assert 'collection_withheld_topics' not in alias
        else:
            assert alias['collection_withheld_topics']==data['withheld']
        assert alias['collection_evidence']==data['evidence']
        assert alias['collection_evidence']['original_sha256']==d['sha']
        assert alias['collection_evidence']['classification']=='verified'
        assert alias['collection_evidence']['source_review']=='required'
        assert alias['collection_evidence']['decision_extraction'] is False
        assert alias['archive_role']==data['role'] and not alias.get('coverage')
        scope=dict(cities=[d['city']],mode='full',band='all',format='pdf',limit=0,maxPages=0,
                   start=2025,end=2025,undated=False,archiveRole=data['role'],exclude='')
        if 'context' in data:
            import hebrew_runs
            ctx=S.get(db,data['context'])
            assert ctx['stage']=='context' and ctx['kind']=='archive_context'
            assert ctx['doc'] in {r['document_id'] for r in P.search(db,'scholarship',d['city'])}
            assert not P.search(db,'Fragmentonly',d['city'])
            all_files=dict(scope,archiveRole='',undated=True,topics='')
            assert ctx['doc'] not in {r['doc'] for r in batches.selection(db,all_files)[0][d['city']]}
            candidates=batches.selection(db,all_files,candidates=True)[0][d['city']]
            assert {r['doc'] for r in candidates if r['excluded']} >= {ctx['doc'],did}
            refused(lambda:P.prepare(db,ctx['key']),'Source already')
            refused(lambda:P.current(db,dict(ctx,kind='original',stage='extract')),'Archive restriction')
            for doc in (ctx['doc'],did):
                refused(lambda:hebrew_runs.evidence.Source(doc,root/'corpus.sqlite3',root/'sources'),'restricted')
            with S.connect() as reopened:
                assert S.get(reopened,ctx['key'])['kind']=='archive_context'
                for stage in ('read','extract','check_extract','resolve_extract'):
                    assert not P.claim(reopened,'refusal-check',doc=ctx['doc'],stage=stage)['task']
        def selected(topic):
            rows=batches.selection(db,dict(scope,topics=topic))[0][d['city']]
            return did in {r['doc'] for r in rows}
        assert all(selected(t) for t in data['topics']) and not selected(data['proposal'])
        assert all(not selected(t) for t in data['withheld'])
        P.prepare(db,d['key'])
        read=dict(kind='original',basis='Synthetic council meeting',pages=[dict(
            page=1,english=data['text'],blocked=False,reason='Complete fixture',
            source_date=dict(role='meeting',value='2025-06-12',quote=data['date_line']))])
        for stage,next_stage in [('read','check_read'),('check_read','extract')]:
            assert not P.available(db,stage='extract',key=d['key'])
            job=P.claim(db,'fixture-'+stage,doc=did,stage=stage)
            assert job['task']==stage,job
            raw=Path(job['request']).read_text()
            req=json.loads(raw)
            assert req['sha256']==d['sha'] and req['pages']==[1] and req['task']==stage
            assert 'collection_observations' not in raw and 'source_topics' not in raw and 'collection_evidence' not in raw
            assert 'collection_withheld_topics' not in raw and 'Bus services' not in raw
            if stage=='check_read':
                assert 'Synthetic council meeting' not in raw
            outcome=P.submit(db,job['token'],S.dump(dict(token=job['token'],inspected=True,data=read)))
            assert outcome['next']==next_stage
        d=S.get(db,did)
        date=P.reviewed_date(db,d,P.english(db,d))
        assert server.detail(db,d['key'])['collectionObservations']==[
            dict(reason=v['warning']['reason'],sources=v['sources']) for v in data['observations']]
        assert date['value']=='2025-06-12' and date['role']=='meeting'
        complete=data['complete']
        original=S.get(db,complete['doc'])
        assert original['sha']==complete['sha'] and original['stage']=='inbox'
        extra=json.loads(db.execute('select details from aliases where doc=?',(original['doc'],)).fetchone()[0])
        assert extra['collection_evidence']['searchable']=='original_only'
        assert not extra['collection_evidence']['indexed_passages']
        P.prepare(db,original['key'])
        job=P.claim(db,'full-source-check',doc=original['doc'],stage='read')
        request=json.loads(Path(job['request']).read_bytes())
        assert request['sha256']==complete['sha'] and request['pages'][0]==1
        assert 'source_topics' not in request and not P.available(db,stage='extract',key=original['key'])
        P.release(db,job['token'],'Simulated source assignment')
        opening=None
        if data.get('procurement'):
            expected=data['procurement']
            tender=S.get(db,expected['doc'])
            assert tender['stage']=='inbox' and tender['sha']==expected['sha']==S.digest(Path(tender['path']))
            P.prepare(db,tender['key'])
            tender=S.get(db,expected['doc'])
            task=P.claim(db,'procurement-source-check',doc=tender['doc'],stage='read')
            req=json.loads(Path(task['request']).read_bytes())
            assert req['sha256']==tender['sha'] and req['pages']==[1] and req['task']=='read'
            assert not P.available(db,stage='extract',key=tender['key'])
            opening=dict(task=req['task'],pages=req['pages'],sha=tender['sha'],
                         english=refused(lambda:P.english(db,tender),'Translation gate incomplete'),
                         date=refused(lambda:P.reviewed_date(db,tender,{1:''}),'Incomplete source review'))
            P.release(db,task['token'],'Simulated source assignment')
        assert not db.execute('select 1 from records').fetchone()
        assert not db.execute("select 1 from jobs where state='open'").fetchone()
        return dict(role=alias['archive_role'],topics=alias['source_topics'],observations=len(data['observations']),
                    proposal_excluded=True,withheld_excluded=True,withheld_metadata=alias.get('collection_withheld_topics',[]),
                    full_assignment=request['pages'],procurement_assignment=opening,evidence=alias['collection_evidence'],
                    original_only=extra['collection_evidence'],
                    read='simulated',check_read='simulated',date=date,stage=d['stage'],decisions=0)


if __name__=='__main__':
    root=Path.cwd().resolve()
    if not __debug__ or root.parent!=Path(__file__).resolve().parent/'work' or not root.name.startswith('approval-'):
        raise RuntimeError('Run inside a disposable approval check')
    if sys.argv[1:]==['--synthetic']:
        data=json.load(sys.stdin)
        result=synthetic(root,data)
        if data.get('browser'):
            result['browser']=browser_check(root,'sourceNotes')
    else:
        result=browser_check(root) if sys.argv[1:]==['--browser'] else check(root,json.load(sys.stdin))
    print(json.dumps(result,ensure_ascii=False))
