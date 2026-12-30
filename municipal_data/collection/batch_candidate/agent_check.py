"""Offline acceptance. Authenticate history separately. Only scripted fixture responses can run."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from threading import Barrier
import sqlite3
import subprocess
from unittest.mock import patch

import dashboard
import intake
import ledger as L
import runs
from . import approval as A, approval_check as H, collection_run as F, run_check as U
from . import store as S, agent as G, test_agent as T, workflow as W, worker_result as V

HERE = Path(__file__).resolve().parent


def fetch(row, hosts):
    raw, receipt = T.fixture.fetch(row, hosts)
    if row['kind']=='register':
        raw += b'<a href="d.pdf">Budget 2025</a><a href="e.pdf">Tender 2025</a><a href="f.pdf">Scholarship rules</a>'
    elif row['url'].endswith('f.pdf'):
        import pymupdf
        with pymupdf.open() as pdf:
            page=pdf.new_page()
            page.insert_text((40,80),'Ashdod scholarship rules allow applications from residents.')
            page.insert_text((40,110),'Fragmentonly subject to')
            raw=pdf.tobytes()
    elif row['url'].endswith('a.pdf'):
        import pymupdf
        with pymupdf.open(stream=raw,filetype='pdf') as pdf:
            pdf[0].insert_text((40,120),'Conflicting edition marks. Check identity before retention.')
            raw=pdf.tobytes()
    elif row['url'].endswith('e.pdf'):
        import pymupdf
        with pymupdf.open() as pdf:
            page=pdf.new_page()
            page.insert_text((40,80),'Ashdod Procurement Committee bid-opening minutes 2025-06-12.')
            page.insert_text((40,110),'Financial bids opened for road repairs. No award.')
            raw=pdf.tobytes()
    elif row['url'].endswith('d.pdf'):
        import pymupdf
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            for y, line in enumerate(('Ashdod Council annual budget 2025','Amounts in thousands of shekels',
                                      'Department                                      Allocation',
                                      'Libraries                                             31'),1):
                page.insert_text((48,50+30*y),line,fontsize=12)
            for y in (120,150,180):
                page.draw_line((40,y),(350,y))
            for x in (40,216,350):
                page.draw_line((x,120),(x,180))
            raw = pdf.tobytes()
    elif row['url'].endswith(('b.pdf','c.pdf')):
        import pymupdf
        with pymupdf.open(stream=raw, filetype='pdf') as native, pymupdf.open() as scan:
            native[0].insert_text((35,200),'Regular municipal council meeting minutes.')
            if row['url'].endswith('b.pdf'):
                return native.tobytes(),receipt
            for page in native:
                scan.new_page().insert_image(page.rect, pixmap=page.get_pixmap())
            raw = scan.tobytes(deflate=True)
    return raw, receipt


def request_data(body):
    # The API can place the shared source before the private question.
    data = {}
    for part in body['input'][0]['content']:
        if part['type']=='input_text' and part['text'].startswith('{'):
            data.update(json.loads(part['text']))
    return data


def fixture_file(publication):
    if 'file' in publication:
        return publication['file']
    # Sol omits addressing metadata. Identify the only active offline fixture
    # from its local controller without adding the URL to the actual request.
    with closing(runs.database()) as ctrl, closing(L.ledger('ro')) as db:
        A.isolated(db)
        (item,),=ctrl.execute("select item from field_work where status='active'").fetchall()
        return L.get(db,'items',item)['url']


def wire_answer(answer, properties):
    """Emit the format assigned to this specific simulated turn."""
    if 'claim' in properties['findings']['items'].get('properties',{}):
        answer=dict(answer,findings=[
            dict(claim={r['field']:r['value']},**{k:v for k,v in r.items() if k not in ('field','value')})
            for r in answer['findings']])
    return L.encode(answer)


def change_role(answer,role):
    for row in answer['findings']:
        if 'role' in row.get('claim',{}):
            row['claim']['role']=role
            return
        if row.get('field')=='role':
            row['value']=role
            return
    raise AssertionError('Missing role in fixture')


class Script:
    def __init__(self):
        self.sent = []
        self.interrupted = []
        self.limited = []

    def count(self, body):
        # Local simulated count only. Stop once at each boundary, then require exact replay.
        data = request_data(body)
        if data.get('correction'):
            assert data['required']==['date'] and 'p1.region2' in data['delivered']
            if 'p1.region3' in data['delivered']:
                self.interrupted.append(G.C.digest(body))
                if len(self.interrupted)==1:
                    raise F.Pause('Offline interruption before recovery close-up')
            else:
                self.limited.append(G.C.digest(body))
                return 210000  # A full short-cache write plus 8,192 output tokens exceeds $0.60.
        return 1000

    def reply(self, job, rid, body, mode):
        assert mode in ('standard','8h') and rid not in self.sent
        self.sent.append(rid)
        data = request_data(body)
        assert all(v['image_url'].startswith('data:image/jpeg;base64,') for v in
                   body['input'][0]['content'] if v['type']=='input_image')
        blind = data['role']=='independent'
        if blind:
            assert 'PRIVATE INITIAL' not in L.encode(body) and 'disputes' not in data
        url = fixture_file(data['source']['publication'])
        if data.get('scope_check'):
            answer = T.submit()  # Inconclusive cover. Full source review must still run.
        elif data.get('correction'):
            assert data['role']=='initial' and url.endswith('b.pdf')
            issue,=data['correction']['rejected']
            assert 'not received p1.region2' in issue['reason'] and 'title' in data['correction']['locked']
            if 'p1.region3' not in data['delivered']:
                assert body['input'][0]['content'][1]['text']=='p1.region2'
                answer=T.submit(inspect=['p1.image','p1.region3','find:Public safety'])
            else:
                assert data['results']['matches']['find:Public safety']==[T.LINE]
                answer=T.submit(T.row('date','meeting:2025-06-12','t1:1'), dates=T.reading()['date_observations'])
        elif url.endswith('f.pdf'):
            topic=T.row('topic','education',reason='Scholarship application rules')
            if data['role']=='adjudicate':
                checked=[T.row(k,v[0]['value']) for k,v in data.get('disputes',{}).items()]
                answer=T.submit(topic,*checked)
            else:
                answer=T.reading(day='',role='other',title='Ashdod scholarship rules',
                                 purpose='Describe eligibility',subtype='Scholarship regulations',search=[T.LINE])
                answer['findings'][-1]=topic
                answer['findings'][-2]['reason']='No issue date printed'
                answer['searchable'].append(dict(ref='t1:2',exact=True,standalone=False,reason='Incomplete condition'))
            if 'line_counts' in data['source']:
                # Text-first receipts cannot cite a view or certify a transcription.
                answer['searchable']=[]
                ref,=data['results']['text']
                for finding in answer['findings']:
                    finding['refs']=[ref]
        elif url.endswith('e.pdf'):
            topic=T.row('topic','procurement',reason='Opening of financial bids only. No award.')
            if data['role']=='adjudicate':
                answer=T.submit(topic)
            else:
                answer=T.reading(role='procurement_minutes',issuer='Ashdod Procurement Committee',
                    title='Ashdod Procurement Committee bid-opening minutes',
                    subtype='Procurement committee financial bid-opening minutes',
                    purpose='Record the opening of financial bids')
                answer['findings'][-1]=topic
        elif url.endswith('a.pdf') and data['role']=='adjudicate':
            assert list(data['disputes'])==['purpose']
            answer=T.judge(T.row('purpose','Review hiring and safety'))
        elif url.endswith('c.pdf') and data['role']=='adjudicate':
            assert data['subject_checks']=={'topic/culture':['p7.image']}
            answer=T.submit(T.row('topic','culture','p7.image',reason='Library reading activities'))
        elif url.endswith('d.pdf') and data['role']=='adjudicate':
            answer=T.submit(T.row('topic','finance.budget',T.IMAGE,'t1:2-2','t1:3-4',
                                   reason='Budget allocation with units and heading'))
        elif data['role']=='adjudicate':
            assert set(data['disputes'])=={'purpose'}
            assert set(data['subject_checks'])=={'topic/'+k for k in
                ('employment','finance.debt','public_safety','transport')}
            assert 'PRIVATE INITIAL' not in L.encode(body) and 'Assumed transport' not in L.encode(body)
            if 'p1.region1' not in data['delivered']:
                answer = T.submit(inspect=['p1.region1','find:Public safety'])
            else:
                assert data['results']['matches']['find:Public safety']==[T.LINE]
                answer = T.judge(T.row('topic','transport',status='incidental',reason='No substantive transport issue'),
                    T.row('topic','public_safety',reason='Public safety discussion'),
                    T.row('topic','finance.debt',T.IMAGE,'t1:2-3',reason='Settlement subject to payment restriction'),
                    T.row('purpose','Review hiring and safety','p1.region1',reason='The two descriptions agree.'))
        elif url.endswith('a.pdf'):
            answer = T.reading(day='',purpose='Consider staffing and safety' if blind else 'Review hiring and safety')
            answer['findings'][0]=T.row('decision','',status='conflict',reason='Conflicting edition marks')
        elif url.endswith('d.pdf'):
            answer = T.reading(day='reporting:2025',role='budget',title='Ashdod Council annual budget 2025',
                               purpose='Present the annual budget',subtype='annual_budget')
            answer['findings'][-1] = T.row('topic','finance.budget',T.IMAGE,'t1:2-2','t1:3-4',
                reason='The allocation is in the budget table under the thousands heading.')
            answer['searchable']=[dict(ref='t1:4-4',exact=True,standalone=False,reason='Heading needed')]
        elif url.endswith('c.pdf'):
            assert not any(data['source']['lines'].values()) and not data['source']['ocr']
            if data['missing_coverage']:
                answer = T.submit(inspect=data['missing_coverage'])
            else:
                answer = T.reading(day='meeting:2026-03-10',purpose='Library programmes',
                                   subtype='Regular municipal council meeting minutes')
                answer['findings'][-2] = T.row('date','meeting:2026-03-10',printed='2026-03-10')
                answer['findings'][-1] = T.row('topic','culture','p7.image',reason='Library reading activities')
        else:
            answer = T.reading(T.row('topic','public_safety'), T.row('topic',T.fixture.PROPOSAL),
                    T.row('topic','finance.debt',T.IMAGE,'t1:2-3',reason='Conditional debt settlement'),
                    search=[T.LINE] if blind else [T.LINE,'t1:3-3'],
                    subtype='Regular municipal council meeting minutes',
                    purpose='Consider public safety and staffing' if blind else 'Review hiring and safety')
            if not blind:
                answer['notes']=['PRIVATE INITIAL']
                next(v for v in answer['findings'] if v['field']=='date')['refs']=['p1.region2']
            answer['findings'].append(T.row('topic','transport',reason='Assumed transport'))
        wire = body['text']['format']['schema']
        if 'information_dates' in wire['properties']:
            answer['information_dates']=[]
        if 'topic_findings' in wire['properties']:
            inventory = {k:[] for k in wire['properties']['topic_findings']['properties']}
            for r in answer['findings']:
                if r['field']=='topic':
                    inventory[r['value']].append({k:r[k] for k in ('status','essential','reason','refs')})
            answer = dict(answer, topic_findings=inventory,
                          findings=[r for r in answer['findings'] if r['field']!='topic'])
        raw=wire_answer(answer,wire['properties'])
        if 'topic_findings' in wire['properties']:
            assert 'invalid' not in G.decode(raw,wire=wire)
        else:
            assert G.decode(raw,wire=wire)==answer
        result = {k:body[k] for k in ('model','instructions','text','reasoning','max_output_tokens',
                                      'store','prompt_cache_options')}
        result.update(id='resp_simulated_'+str(len(self.sent)),status='completed',
                      metadata=dict(desk_candidate=job,request=rid),background=mode=='8h',service_tier='default',
                      output=[dict(type='message',content=[dict(type='output_text',text=raw)])],
                      usage=dict(input_tokens=1000,output_tokens=300,
                      input_tokens_details=dict(cached_tokens=100,cache_write_tokens=0)))
        if mode=='8h':
            result['background_options']=dict(completion_window=mode)
        return result,'req_simulated_'+str(len(self.sent))


def drive(db, control, script, ui):
    spec=dict(city='Ashdod',lanes=['process','classify','register','file','store'],
              fieldReview=True,agentReview=True,reviewBeforeMerge=True,completeArchive=True,sectional=True,
              classModel='gpt-6.2-sol',classEffort='low',budgetCents=60,workflow='complete',
              grantUntil='2099-01-01',start=2020,end=2027,undated=True,requireYear=False)
    auth=dict(apiKey='sk-'+'offline'*4,allowAPI=True,availableCents=1000)
    stops=[]
    launches=[]
    if ui:
        for width,phase in ((1366,'supervised'),(390,'supervised-resume')):
            with U.D.serve(db,None,supervised_agent=True) as (_,url):
                result=U.browser(url,width,phase)
                launches.append(result)
                stops.append(result['runs'][0]['message'])
        assert 'Insufficient' in stops[0] and 'close-up' in stops[1]
    manager=runs.Manager(supervised_agent=True)
    try:
        if ui:
            manager.command(db,dict(action='resume',id=1,city='Ashdod',**auth))
        else:
            manager.command(db,dict(action='start',spec=spec,shareOriginals=True,allowStore=False,**auth))
        for _ in range(30):
            more=manager.tick(control)
            status,message=control.execute('select status,message from runs').fetchone()
            if status=='paused':
                stops.append(message)
                budget=runs.batch_budget(control,1)
                assert budget['spent']>0 and not budget['held'], (message,budget)
                if len(stops)==1:
                    assert 'Insufficient' in message, message
                    with control:
                        runs.adjust_budget(control,dict(batch=1,cents=200,previous=60))
                else:
                    assert len(stops)==2 and 'close-up' in message, message
                    manager.shutdown()
                    manager=runs.Manager(supervised_agent=True)
                manager.command(db,dict(action='resume',id=1,city='Ashdod',**auth))
            elif not more:
                break
        assert status=='finished', (status,message)
    finally:
        manager.shutdown()
    items=[dict(r) for r in db.execute("SELECT * FROM items WHERE city='Ashdod' ORDER BY url")]
    assert [v['step'] for v in items]==['review_failed','merge','merge','merge','merge','merge'],[v['detail'] for v in items]
    assert 'Retention not established' in items[0]['detail']
    assert 'date' in items[0]['detail']
    assert len(stops)==2 and all(len(v)==2 and v[0]==v[1] for v in (script.limited,script.interrupted))
    return items,stops,launches


def browser(db,i,held,budget,opening,scan,context):
    output=[]
    with U.D.serve(db,None,supervised_agent=True) as (_,url):
        for width,target in (('1366',opening),('390',scan)):
            r=json.loads(subprocess.check_output(['node',HERE/'agent_check.cjs',url,width,str(i),str(held),
                                                  str(budget),str(target),str(context)],timeout=55))
            assert r['version']=={k:L.digest(L.HERE/k) for k in ('runs.js','verification.js')}
            output.append(r)
    return output


def alternate_paths(db,arc,item):
    """Seed adversarial queue states after the normal disposable workflow has finished."""
    A.isolated(db)
    i=item['id']
    reason='Unverified classification'
    with closing(L.connect(A.managed_path(i),'ro')) as worker:
        # Restore the synthetic item's pre-hold revision, keeping its real worker and original.
        assert item['step']=='review_failed' and 'Retention not established' in item['detail']
        with db:
            db.execute("update items set stage='processed',step='initial',revision=revision-1 where id=?",(i,))
        results={'linked_stage':H.blocked(lambda:A.stage(db,i,worker,index=False),reason)}
        # A signed queue row claiming a supported class cannot replace the worker's evidence.
        with db:
            db.execute('begin immediate')
            A.queue.stage(db,L.get(db,'items',i),run=1,update=dict(title='Regular council minutes',
                role='council_minutes',field_review=dict(index=False,resolution=dict(resolution_issues=[]))))
        selection=H.selection(db,i)
        results['generic_merge']=H.blocked(lambda:A.queue.decide(db,selection),'Reconnect')
        results['worker_merge']=H.blocked(lambda:A.decide(db,selection,worker),reason)
        assert not U.T.count(db,i,'storage_approved')
        with db:
            L.event(db,'item',i,'storage_approved',dict(run=1,simulated=True,
                    revision=selection['revision'],signature=selection['signature']))
            L.change(db,i,'processed',A.STORING,'Synthetic recovery control')
        results['retry']=H.blocked(lambda:A._finish(db,i,worker),reason)
        with A.open_desk(worker) as (_,outcomes):
            assert not outcomes[i]['ok'] and reason in outcomes[i]['problem']
            results['startup']=outcomes[i]['problem']
        assert not U.T.count(db,i,'operator_merge')
        assert not arc.execute('SELECT 1 FROM documents WHERE sha256=?',(item['sha'],)).fetchone()
        return results


def recover_storage(db, arc, selection):
    """Interrupt after the independent archive commit and race two identical retries."""
    i=selection['item']
    change=L.change
    def interrupted(conn, ident, stage, step, *args, **fields):
        if ident==i and step=='done':
            raise InterruptedError('After physical storage')
        return change(conn,ident,stage,step,*args,**fields)
    with closing(A.open_managed(i)) as worker:
        with patch.object(L,'change',interrupted),A.open_desk(worker) as (_,outcomes):
            assert outcomes[i]==dict(ok=False,problem='After physical storage')
            assert L.get(db,'items',i)['step']==A.STORING
    assert arc.execute("SELECT count(*) FROM documents where sha256=?",(L.get(db,'items',i)['sha'],)).fetchone()[0]==1
    barrier=Barrier(2)
    def confirm(_):
        with closing(L.ledger()) as ledger,closing(A.open_managed(i)) as worker:
            barrier.wait(timeout=10)
            return A.decide(ledger,selection,worker)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(confirm,range(2)))
    assert sorted(r['already_complete'] for r in responses)==[False,True]
    assert len({r['document'] for r in responses})==1
    return responses[0]['document']


def integration(*,ui=False,drive_run=drive):
    script=Script()
    with (U.fixture() as (db,arc,root,_),closing(runs.database()) as control,
          patch.object(intake,'fetch',fetch),patch.object(F.Provider,'count',side_effect=script.count),
          patch.object(F.Provider,'create_response',side_effect=script.reply),
          patch.object(F.transport.API,'call',side_effect=AssertionError('Offline only')),
          patch.object(G.C,'resolve',side_effect=AssertionError('Legacy semantic resolution'))):
        (bad,good,full,budget,opening,context),stops,launches=drive_run(db,control,script,ui)
        i=good['id']
        assert not db.execute('SELECT 1 FROM merge_proposals WHERE item=?',(bad['id'],)).fetchone()
        with closing(L.connect(A.managed_path(bad['id']),'ro')) as worker:
            _,observed=G.E.origin(bad['id'])
            packet,history,_,held=V.completed(worker,bad['id'],verified_bound=observed)
            assert G.replay(packet,history)==(None,held)
            assert held['state']=='held' and not held['date_gate_passed']
            assert held['claims']['purpose']['verified_by']==['initial','adjudicate']
            assert not held['gates']['archive']['eligible'] and not held['gates']['decision_extraction']['eligible']
        for item in (bad,good,full,budget,opening,context):
            assert L.digest(L.original(item))==item['sha']
            assert not arc.execute('SELECT 1 FROM documents WHERE sha256=?',(item['sha'],)).fetchone()
        assert A.status(db,budget['id'])['archive_class']=='verified'
        assert A.status(db,context['id'])['archive_class']=='context_only'
        counts=next(j for j in runs.activity(control)['runs'] if j['spec'].get('agentReview'))['fieldCounts']
        assert (counts['verified'],counts['context'],counts['held'],counts['approval'],counts['stored'])==(4,1,1,5,0),counts
        with closing(L.connect(A.managed_path(budget['id']),'ro')) as worker:
            _,observed=G.E.origin(budget['id'])
            _,_,_,private=V.completed(worker,budget['id'],verified_bound=observed)
            assert private['label']['role']=='budget' and private['label']['dates']=={'reporting':'2025'}
            linked=private['claims']['topic/finance.budget']['evidence']
            assert 'thousands' in linked['t1:2-2']['text'] and '31' in linked['t1:3-4']['text']
        browsers=browser(db,i,bad['id'],budget['id'],opening['id'],full['id'],context['id']) if ui else []
        with closing(L.connect(A.managed_path(i),'ro')) as worker:
            sel=H.selection(db,i)
            A.decide(db,dict(sel,decision='reject',reason='Simulated rejection'),worker)
            assert L.get(db,'items',i)['step']=='rejected'
            assert not arc.execute('SELECT 1 FROM documents WHERE sha256=?',(good['sha'],)).fetchone()
            A.decide(db,dict(H.selection(db,i),decision='reopen'),worker)
            sel=H.selection(db,i)
            refusals=[]
            for change in [dict(allowStore=False),dict(signature='wrong'),dict(revision=sel['revision']+1)]:
                try:
                    A.decide(db,dict(sel,**change),worker)
                except ValueError as exc:
                    refusals.append(str(exc))
            assert len(refusals)==3
            _,bound=G.E.origin(i)
            with closing(sqlite3.connect(':memory:')) as copy:
                copy.row_factory=sqlite3.Row
                for table,changes in [('jobs', "detail=json_set(detail,'$.rendered_sha256','wrong')"),
                                      ('requests', "answer='{}'"),
                                      ('requests', "response=json_set(response,'$.response.body.model','wrong')")]:
                    worker.backup(copy)
                    with copy:
                        copy.execute('UPDATE '+table+' SET '+changes+' WHERE rowid=(SELECT max(rowid) FROM '+table+')')
                    try:
                        V.completed(copy,i,verified_bound=bound)
                    except ValueError as exc:
                        refusals.append(str(exc))
            assert len(refusals)==6
            with patch.object(A,'_finish',side_effect=InterruptedError('After durable approval')):
                try:
                    A.decide(db,sel,worker)
                except InterruptedError:
                    assert L.get(db,'items',i)['step']==A.STORING
        def stored():
            return next(j for j in runs.activity(control)['runs'] if j['spec'].get('agentReview'))['fieldCounts']['stored']
        assert stored()==(3 if ui else 0)  # Approval alone does not finish storage.
        did=recover_storage(db,arc,sel)
        with closing(A.open_managed(i)) as worker:
            with A.open_desk(worker) as (_,outcomes):
                assert not outcomes,outcomes
            assert A.decide(db,sel,worker)['already_complete']
        if not ui:
            for item in (full,opening,context):
                with closing(L.connect(A.managed_path(item['id']),'ro')) as worker:
                    A.decide(db,H.selection(db,item['id']),worker)
        second,third=(L.get(db,'items',v['id'])['doc'] for v in (full,opening))
        financial=json.loads(H.archive_row(arc,third)['metadata_json'])
        assert financial['verified_source_dates']=={'meeting':'2025-06-12'}
        assert financial['catalogue_year_basis']=='meeting' and financial['source_topics']==['procurement']
        assert financial['original_document_role']=='procurement_minutes'
        assert not arc.execute('SELECT 1 FROM page_search WHERE document_id=?',(third,)).fetchone()
        assert dashboard.archive_detail(third)['topics']==['procurement']
        meta=json.loads(H.archive_row(arc,did)['metadata_json'])
        proof=json.loads(db.execute('select payload from merge_proposals where item=?',(i,)).fetchone()[0])['field_review']
        assert meta['collection_review']['review_sha256']==G.C.digest(proof)
        assert 'Uncertainword' not in L.encode(meta) and 'transport' not in L.encode(meta)
        r=proof['resolution']
        assert meta['source_topics']==['employment','finance.debt','public_safety']
        assert meta['collection_evidence']['archive']=='approved_and_stored'
        assert meta['collection_evidence']['source_review_eligible'] and not meta['collection_evidence']['decision_extraction']
        assert 'collection_withheld_topics' not in meta and r['withheld_topics']==['transport']
        assert all('topic/transport' in r['readings'][stage]['rows'] for stage in G.C.READS)
        assert r['judgments']['topic/transport']['reason']=='No substantive transport issue'
        assert r['excluded_proposals']==[T.fixture.PROPOSAL] and len(proof['passages'])==1
        assert r['agent_policy']==G.source.POLICY and r['date_gate_passed']
        assert len(r['inspections'])==6 and r['inspections'][-1]['views']==['p1.region1']
        assert r['inspections'][1]['views']==['p1.region2']
        assert r['inspections'][2]['views']==['p1.image','p1.region3']
        assert r['claims']['publisher']==G.review.provenance(dict(bound=proof['binding']))['publisher']
        assert [t for t, in arc.execute('SELECT raw_text FROM pages WHERE document_id=?',(did,))][0].strip()==T.fixture.TEXT
        hits={term:arc.execute('SELECT count(*) FROM page_search WHERE document_id=? AND page_search MATCH ?',
                              (did,term)).fetchone()[0] for term in ('hiring','Uncertainword','festival','prohibited','instalments')}
        assert hits==dict(hiring=1,Uncertainword=0,festival=0,prohibited=0,instalments=0)
        assert not arc.execute('SELECT 1 FROM page_search WHERE document_id=?',(second,)).fetchone()
        assert dashboard.archive_detail(did)['topics']==meta['source_topics']
        for item in (good,full,opening,context):
            assert all(U.T.count(db,item['id'],action)==1 for action in ('storage_approved','operator_merge'))
            assert arc.execute('SELECT count(*) FROM documents WHERE sha256=?',(item['sha'],)).fetchone()[0]==1
            assert L.digest(L.original(L.get(db,'items',item['id'])))==item['sha']
        assert not arc.execute('SELECT 1 FROM documents WHERE sha256=?',(bad['sha'],)).fetchone()
        assert not arc.execute('SELECT 1 FROM documents WHERE sha256=?',(budget['sha'],)).fetchone()
        assert stored()==4  # Repeated acknowledgement did not create another result.
        event=db.execute("SELECT id,info FROM events WHERE entity='item' AND ref=? AND action='operator_merge'",(i,)).fetchone()
        with db:
            db.execute("UPDATE events SET info=json_set(info,'$.run',-1) WHERE id=?",(event['id'],))
        assert stored()==3
        with db:
            db.execute('UPDATE events SET info=? WHERE id=?',(event['info'],event['id']))
        assert stored()==4
        billing=[dict(v) for v in control.execute('SELECT item,status,calls,held,spent FROM field_work ORDER BY item')]
        assert sum(v['calls'] for v in billing)==len(script.sent) and not any(v['held'] for v in billing)
        fourth=L.get(db,'items',context['id'])['doc']
        ctx=json.loads(H.archive_row(arc,fourth)['metadata_json'])
        assert ctx['catalog_year_strings']==[] and ctx['verified_source_dates']=={}
        assert not ctx['collection_evidence']['source_review_eligible']
        assert ctx['collection_evidence']['archive_class']=='context_only'
        assert len(ctx['collection_review']['passages'])==1
        assert 'Fragmentonly' not in L.encode(ctx)
        assert dashboard.archive_detail(fourth)['topics']==['education']
        assert fourth in {x['id'] for x in dashboard.archive_list(dict(q='scholarship'))['items']}
        assert fourth in {x['id'] for x in dashboard.archive_list(dict(q='education'))['items']}
        assert not dashboard.archive_list(dict(q='transport'))['total']
        assert not dashboard.archive_list(dict(q='Fragmentonly'))['total']
        inputs=dict(doc=did,sha=good['sha'],topics=meta['source_topics'],proposal=T.fixture.PROPOSAL,
                    text='\n'.join((T.fixture.TEXT,T.fixture.CONTROL,T.fixture.FOLLOW,T.fixture.PRIVATE)),
                    date_line=T.fixture.DATE,evidence=meta['collection_evidence'],role=meta['original_document_role'],
                    observations=[],withheld=r['withheld_topics'],context=fourth,simulated=True,complete=dict(doc=second,sha=full['sha']),
                    procurement=dict(doc=third,sha=opening['sha']))
        child=subprocess.run([L.HERE.parents[1]/'.venv/bin/python','-B',HERE/'approval_consumer.py','--synthetic'],
                             cwd=root,input=L.encode(inputs),text=True,stdout=subprocess.PIPE,check=True,timeout=120)
        sync={v['id']:A.status(db,v['id'])['decision_status'] for v in (good,full,opening)}
        assert all(v.startswith('Synced') for v in sync.values()),sync
        rollback=None
        if ui:
            with U.D.serve(db,None) as (_,url):
                rollback=json.loads(subprocess.check_output(['node',HERE/'agent_check.cjs',url,'390',
                                    'rollback',str(opening['id'])],timeout=45))
                assert rollback['version']==browsers[0]['version']
        return dict(simulated=True,disposable=True,held=bad['detail'],staged=5,stored=[did,second,third,fourth],
                    rollback=rollback,
                    context=ctx['collection_evidence'],decision_status=sync,alternate_refusals=alternate_paths(db,arc,bad),
                    held_private=held['gates'],held_adjudication=held['judgments']['purpose'],
                    originals_rechecked=True,unique_submissions=len(script.sent),
                    resumed_request_digests=dict(budget=script.limited,interrupted=script.interrupted),
                    private_table=dict(source=linked,dates=private['label']['dates'],detached_rows_indexed=0),
                    rejection_reopen=True,approval_restart=True,duplicate_approval='idempotent',
                    simulated_billing=billing,pauses=stops,duplicate_submissions=0,refusals=refusals,
                    evidence=meta['collection_evidence'],search=hits,inspection=r['inspections'],
                    receipts=proof['requests'],launches=launches,browser=browsers,downstream=json.loads(child.stdout))


def projection(p, receipts):
    # Sizing only. No classifications, historical responses or evaluation labels in the new inputs.
    history, sizes = {}, []
    for commands in (['p2.image','p13.image',*[f't{n}' for n in range(3,13)]],
                     [f'p{n}.image' for n in (3,5,7,9,11,12)], []):
        (sid,role,body),_=G.replay(p,history)
        sizes.append(W.estimate(body))
        if commands:
            history[sid]={role:T.submit(inspect=commands,policy=p["agent_policy"])}
    # Approximate one extra dispute turn from the same source with two original views.
    s=G.source.Source(p)
    out,views=s.open(['p1.image','p2.image'])
    judge=W.estimate(G.request(s,'adjudicate',0,dict(views=views,input=dict(results=out)),{},False))
    readers=[v for k,v in receipts.items() if k.split('/')[-1] in G.C.READS]
    actual=sum(W.pricing.from_line(v,'standard')['input'] for v in readers)
    ratio=actual/sum(v['estimate'] for v in readers)
    outputs=sum(W.pricing.from_line(v,'standard')['output'] for v in readers)
    # Four intermediate notes/drafts, plus disputed alternatives and ruling, are allowances.
    inputs=2*sum(sizes)+judge
    def price(n,m):
        return round(W.cost(W.models()['initial'][0],n,m,mode='standard')/W.DOLLAR,4)
    return dict(document=p['bound']['id'],tariff=W.pricing.tariff('standard')['rates'],
        scenario='Two independent three-turn reads, nine images each, one two-image adjudication. No cache credits or writes.',
        local_input_per_reader=sizes,local_dispute_base=judge,historical_input_ratio=round(ratio,4),
        historical_reader_output=outputs,assumed_draft_output=4000,assumed_dispute_output=2000,
        extra_context_allowance=8000,projected_input=round(inputs*ratio)+8000,
        projected_output=outputs+6000,estimated_usd=price(round(inputs*ratio)+8000,outputs+6000),
        unscaled_local_usd=price(inputs+8000,outputs+6000),
        limits='Illustration only. Tool choices, drafts, output lengths and cache usage are unknown. No measured savings.')


def source_agent_case(p,old,groups,saved):
    """An in-memory diagnostic. The old envelopes never become v2 receipts."""
    assert old['agent_policy']==G.source.LEGACY and G.replay(old,groups)==(None,saved)
    assert len(groups)==8 and G.C.digest(saved)=='67ead29d1ed81031b86f463c79207e93539f8d9ec78cddec3ba7b9a8b2a2530d'
    assert p['bound']['sha']==L.digest(S.ROOT/'approval-5-832'/'832.pdf')
    assert saved['readings']['independent']['missing']==['municipality','publisher']
    assert 'adjudicate' not in saved['readings']
    s=G.source.Source(p)
    # Test the same addresses against this reader's own delivered ranges and full images.
    # These text selections are not used to infer who hosted the file.
    seen=saved['readings']['independent']['seen']
    resolved={}
    for issue in saved['readings']['independent']['rejected']:
        refs=issue['submitted']['refs']
        resolved[issue['key']]=list(s.evidence(s.select(refs,seen),seen))
    assert resolved=={'municipality':['t1:1-53','t8:17-27','p1.image','p8.image'],
                      'publisher':['t13:15-15','p13.image']}
    history,reads={},{}
    delivered={t:set() for t in G.C.READS}
    for event in saved['inspections']:
        if event['structural_correction']:
            continue
        (sid,role,body),_=G.replay(p,history)
        data=json.loads(body['input'][0]['content'][0]['text'])
        delivered[role].update(event['views']+event['ranges'])
        assert role==event['stage'] and sorted(delivered[role])==data['delivered']
        assert not data['correction'] and not set(G.review.BOUND).intersection(data['required'])
        a=groups[event['section']][role]
        answer=dict(a,findings=[v for v in a['findings'] if v['field'] not in G.review.BOUND])
        history[sid]={role:answer}
        if not answer['inspect']:
            reads[role]=G.review.reading(s,answer,delivered[role])
            assert not any(reads[role][k] for k in ('coverage','missing','rejected'))
    (sid,role,body),_=G.replay(p,history)
    data=json.loads(body['input'][0]['content'][0]['text'])
    keys=['purpose','subtype','title','use']
    assert role=='adjudicate' and data['required']==keys and len(history)==6
    partial=G.review.finish(s,reads,data['disputes'],[])
    assert partial['state']=='held' and partial['gates']['classification_evidence']['unresolved']==keys
    assert partial['label']['dates']==saved['label']['dates']=={'meeting':'2022-05-16'}
    topics=saved['label']['topics']
    assert len(topics)==5 and topics==partial['label']['topics']
    for k in ['date',*('topic/'+t for t in topics)]:
        assert partial['claims'][k]==saved['claims'][k]
        for t in G.C.READS:
            assert reads[t]['rows'][k]==saved['readings'][t]['rows'][k]
    for k in G.review.BOUND:
        assert partial['claims'][k]==G.review.provenance(p)[k]
    # Exercise the absent branch only with an explicit fixture selecting offered alternatives.
    choices=[reads['initial']['rows'][k] for k in keys]
    views=sorted({ref for row in choices for ref in row['refs'] if ref.startswith('p')}-set(data['delivered']))
    if views:
        history[sid]={role:T.submit(inspect=views,policy=p['agent_policy'])}
        (sid,role,_),_=G.replay(p,history)
    history[sid]={role:T.submit(*(T.row(v['field'],v['value'],*v['refs'],
                                      reason='Scripted option selection only') for v in choices),policy=p['agent_policy'])}
    _,simulated=G.replay(p,history)
    assert simulated['state']=='pending_approval' and A.eligible(p,simulated)==[]
    assert simulated['label']['topics']==topics and simulated['date_context']==partial['date_context']
    return dict(document=p['bound']['id'],sha256=p['bound']['sha'],
                historical=dict(policy=old['agent_policy'],digest=G.C.digest(saved),state=saved['state'],
                    issues=saved['issues'],rejections={v['section']:v['rejected'] for v in saved['inspections']
                                                      if v.get('rejected')},adjudicated=[]),
                diagnostic=dict(policy=p['agent_policy'],projected_reader_turns=6,
                    excluded_old_corrections=['agent.004','agent.008'],same_delivery=True,
                    resolved_selections=resolved,host=p['bound']['published'],topics=topics,
                    governing_date=partial['date_context'],both_reader_evidence_unchanged=True,
                    pending_judgments=keys,without_judgments=partial['gates']),
                simulated_only=dict(scripted_keys=keys,eligibility=simulated['state'],
                                    searchable_passages=len(simulated['proof']['passages'])),
                new_receipts=0,archive_writes=0,qualified=False)


def historical(i, folder, sample=None):
    h=S.ROOT/folder
    worker=h/f'field-reviews/{i}.sqlite3'
    files=[worker,h/'collection.sqlite3',h/'corpus.sqlite3',h/'receipts.json',h/'result.json']
    hashes=[L.digest(f) for f in files]
    with (patch.object(L,'STATE',h),patch.object(L,'ARCHIVE',h/'corpus.sqlite3'),
          closing(L.connect(worker,'ro')) as db):
        item,b=G.E.origin(i)
        old,groups,sources,saved=V.completed(db,i,verified_bound=b)
        index=L.read(h/'receipts.json')['documents'][str(i)]
        assert saved==index['classification'] and saved['state']=='held'
        if not G.source.active(old):
            assert saved==G.C.resolve(old,groups)
        assert b['sha']==index['doc']['sha256']==L.digest(L.original(item))
        assert G.C.digest(old)==index['doc']['packet'] and len(sources)==len(index['requests'])
        for receipt in index['requests']:
            v=sources[receipt['section']+'/'+receipt['stage']]
            assert (v['request'],v['response'])==(receipt['request'],receipt['response_id'])
            assert all(v[k]==receipt[k] for k in ('response_sha256','rendered_sha256'))
            assert groups[receipt['section']][receipt['stage']]==receipt['answer']
        rows={r['section']+'/'+r['stage']:r for r in db.execute('SELECT * FROM requests')}
        usage=dict(W.pricing.totals(rows.values(),'standard'))
        assert usage==index['usage']
        # This older diagnostic specifically compares the original contracts to version 2.
        p=G.source.build(item,b,policy=G.source.V2)
        assert G.C.digest(old)!=G.C.digest(p)
        if G.source.active(old):
            result=source_agent_case(p,old,groups,saved)
            assert hashes==[L.digest(f) for f in files]
            return dict(result,historical_worker=str(worker),receipt_index=str(h/'receipts.json'),
                        receipts_checked=len(sources),historical_usage=usage)
        s=G.source.Source(p)
        (sid,stage,body),_=G.replay(p,{},render=True)
        assert stage=='initial' and body['input'][0]['content'][-1]['image_url'].startswith('data:image/jpeg')
        data=json.loads(body['input'][0]['content'][0]['text'])
        assert not data['draft'] and not data.get('disputes')
        # Test original location selection only. These are never model judgments.
        loc=s.location(sample)
        assert s.evidence(['p1.image',sample],data['delivered'])[sample]==loc
        assert loc['text']==p['excerpts']['1'][loc['start']:loc['end']]
        inspect=[sample,'p1.region2','find:'+loc['text'].splitlines()[0].strip()[:15]]
        if i==832:
            inspect += ['p12.image','p12.region8','t12:64-72','find:חלקה']
        (_,_,follow),_=G.replay(p,{sid:{stage:T.submit(inspect=inspect,policy=G.source.V2)}},render=True)
        packet=json.loads(follow['input'][0]['content'][0]['text'])
        assert not packet['results']['errors'] and all(packet['results']['matches'].values())
        result=dict(document=i,city=b['city'],original=str(L.original(item)),sha256=b['sha'],
                    pages=s.pages,ocr=p['coverage']['ocr'],saved_extraction=str(item['extraction']),
                    historical_worker=str(worker),receipt_index=str(h/'receipts.json'),old_policy=old.get('investigation_policy'),
                    prior_state=saved['state'],receipts_checked=len(sources),historical_usage=usage,
                    prior_packet=G.C.digest(old),new_packet=G.C.digest(p),sample=loc,selected=packet['delivered'],
                    opening_sha256=G.C.digest(body),inspection_sha256=G.C.digest(follow),reuse=0)
        if i==832:
            result['estimate']=projection(p,rows)
            exact=s.location('t12:64-72')['text']
            assert 'חלקה31' in exact and 'להגביל' in exact
            result['locator_check']=dict(damaged_word_boundary='חלקה31',source_range='t12:64-72',
                    original_view='p12.region8',repeated_hits=packet['results']['matches']['find:חלקה'],
                    searchable=False)
        if i==1942:
            # Historical interpretations are negative test inputs to the date guard only.
            rejected=0
            for t in G.C.READS:
                c,=[x for x in groups['s0001'][t]['claims'] if x['field']=='date']
                for evidence in ({sample:loc},{'p1.image':dict(page=1)}):
                    try:
                        G.review.check_date(c['value'],evidence,c['quote'])
                    except ValueError:
                        rejected+=1
            assert rejected==4
            # Isolate the date gate with identical scripted answers on all the other fields.
            # Only the two historical date observations are under test.
            other=[T.row(c['field'],c['value']) for c in groups['s0001']['initial']['claims']
                   if c['field'] not in (*G.review.BOUND,'date')]
            turns=[]
            for t in G.C.READS:
                c,=[x for x in groups['s0001'][t]['claims'] if x['field']=='date']
                turns.extend([T.submit(*other,T.row('use','clear'),T.row('date',c['value'],printed=c['quote'])),
                              T.submit(T.row('date','',status='absent',reason='No full Gregorian year'))])
            _,held=T.run(p,*turns)
            assert held['state']=='held' and not held['date_gate_passed'] and not held['label']['dates']
            assert held['gates']['classification_evidence']['unresolved']==['date']
            assert not held['gates']['archive']['eligible'] and not held['gates']['decision_extraction']['eligible']
            result['negative_control']=dict(rejected=rejected,normalized_date=None,
                     scripted_except_date=True,gates=held['gates'],
                     reason='Both prior short-year observations rejected with text and image references.')
    assert hashes==[L.digest(f) for f in files]
    return result


def run():
    from . import agent_subject_check
    with patch.object(F.transport.API,'call',side_effect=AssertionError('No provider access')):
        subjects=agent_subject_check.cases()
        agent_case=historical(832,'approval-agent-832')
        cases=[historical(*case) for case in [(832,'approval-5-832','t1:16-18'),
            (12972,'approval-final-1218','t1:5-7'),(801,'approval-final-1218','t1:13-15'),
            (1942,'approval-qual-1218','t1:8-8')]]
        fixture=integration(ui=True)
        assert all(L.digest(path)==digest for case in subjects.values()
                   for path,digest in case['historical_files'].items())
        return dict(policy=G.source.POLICY,model=W.models()['initial'],mode='Offline only',
                    subjects=subjects, history_unchanged=True,
                    method='Authenticated v2 receipts and frozen v3 subject checks. Scripted v4 workflow. '
                           'Positive fixtures use the prior selected findings. One controlled rejection tests '
                           'optional withholding. Independent assessments are compared after resolution only.',
                    estimate_method='Local input estimate scaled by measured v2 judge usage per document. '
                                    'Same inspection output and average final tokens per ruling. No cache '
                                    'credits or additional recovery assumed. Standard rates. No external counts.',
                    additional_usd=round(sum(v['estimate']['additional_usd'] for v in subjects.values()),6),
                    source_agent=agent_case,historical=cases,fixture=fixture,live_submissions=0,external_counts=0,
                    spend_usd=0,model_quality='unmeasured',human_review=False)


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Checks require assertions')
    # The previous supervision and subject review results remain historical evidence.
    path=S.ROOT/'agent-archive'/'offline.json'
    path.parent.mkdir(mode=0o700,exist_ok=True)
    result=run()
    path.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print(path)
