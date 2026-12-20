"""Controlled Collection Desk intake and Decision Desk readback. No provider access."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from unittest.mock import patch

import dashboard
import intake
import ledger as L
import runs
from . import approval as A, approval_check as H, collection_run as F, contract as C, run_check as U

DATE='Ashdod Council meeting 2025-06-12.'
FULL=['Ashdod Council meeting 2026-03-10. Library programme.']+[
    f'Library programme. Branch {n} reading activities.' for n in range(2,8)]
TEXT=DATE+' Public safety and hiring. Audit of payroll. Elections staffing. Drill planning. Contact unnamed.'
CONTROL='Payment is prohibited pending'
FOLLOW='Debt settlement by instalments.'
PRIVATE='Culture festival. Uncertainword boundary.'
UNSUPPORTED='Culture festival. Unsupportedword boundary.'
PROPOSAL='new.drill_planning'
MATTERS=('new.local_ballot','new.electoral_process')
TOPICS=dict(employment='hiring',public_safety='Public safety',audit='Audit of payroll',elections='Elections staffing',
            **{'finance.debt':FOLLOW,PROPOSAL:'Drill planning'})


def fetch(row,hosts):
    import pymupdf
    assert row['city']=='Ashdod'
    index=row['kind']=='register'
    if index:
        raw=(b'<a href="a.pdf">Meeting A 2025</a><a href="b.pdf">Meeting B 2025</a>'
             b'<a href="c.pdf">Meeting C 2026</a>')
    else:
        text=TEXT.replace(' 2025-06-12','') if row['url'].endswith('a.pdf') else TEXT
        with pymupdf.open() as pdf:
            for line in FULL if row['url'].endswith('c.pdf') else [text]:
                page=pdf.new_page()
                page.insert_text((35,80),line,fontsize=8)
                if line==TEXT:
                    for n,part in enumerate((CONTROL,FOLLOW,PRIVATE)):
                        page.insert_text((35,100+20*n),part,fontsize=8)
            raw=pdf.tobytes()
    return raw,dict(final_url=row['url'],request_url=row['url'],http_status=200,
                    media='text/html' if index else 'application/pdf',authentication='none')


def visual_reading(data):
    a=dict(claims=[],coverage=[],visuals=[],reason='Branch reading activities',essential_topics=['culture'],
           uncertain=[])
    for u,atom in data['assigned']:
        page=atom['unit']
        src=f'p{page}.image'
        a['visuals'].append(dict(source=src,legible=True,observation=FULL[page-1]))
        a['coverage'].append(dict(unit=u,source=src,locator='',status='topic',topics=['culture'],
                                  reason='Library programme'))
        a['claims'].append(dict(field='topic',value='culture',source=src,quote='Library programme',
                                reason='Library programme',detail=''))
    if 'target' in data:
        a.update(meeting_status='dated',date_notes=[])
        fields=dict(decision='retain',municipality='Ashdod',issuer='Ashdod Council',publisher='Ashdod',
                    relationship='municipal',role='council_minutes',subtype='council_session',
                    purpose='Library programme',title='Ashdod Council meeting',date='meeting:2026-03-10')
        a['claims'].extend(dict(field=k,value=v,source='p1.image',quote=FULL[0],
                           reason='Printed meeting heading',detail='') for k,v in fields.items())
        a['uncertain']=[dict(field='topic',kind='missing',source='p1.image',
                        reason='Another assigned section covers these pages',scope='outside_section',
                        subjects=['culture'],pages=[str(n) for n in range(1,8) if
                        n not in {atom['unit'] for u,atom in data['assigned']}],literal='Library programme')]
    else:
        a.update(signals=[])
    return a


def reading(data,blind):
    if not data['passages']:
        return visual_reading(data)
    unit,atom=data['assigned'][0]
    ref,text=data['passages'][0]
    dated=DATE in text
    fields=dict(decision='retain',municipality='Ashdod',publisher='Ashdod',issuer='Ashdod Council',
                relationship='municipal',role='council_minutes',title='Ashdod Council meeting',
                purpose='Discussion of hiring and safety' if blind else 'Review hiring and public safety',
                subtype='council_session')
    if dated:
        fields['date']='meeting:2025-06-12'
    claims=[dict(field=k,value=v,source=ref,quote=DATE if dated else 'Ashdod Council meeting',detail='',
                 reason='Simulated original heading and discussion') for k,v in fields.items()]
    topics=[]
    # A separately supported registered category and two proposals about it.
    for t,q in [*TOPICS.items(),(MATTERS[blind],'Elections')]:
        if not dated and q==FOLLOW:
            continue
        topics.append(t)
        site=next(k for k,t in data['passages'] if q in t)
        claims.append(dict(field='topic',value=t,source=site,quote=q,detail=q,reason='Fixture agenda matter'))
    if dated:
        site=next(k for k,t in data['passages'] if 'Culture festival' in t)
        claims.append(dict(claims[-1],value='culture',source=site,quote='Culture festival',detail=''))
        topics.append('culture')
    if not blind:
        claims.append(dict(claims[-1],value='transport',quote='Bus services'))
        topics.append('transport')
    return dict(claims=claims,coverage=[dict(unit=unit,source=ref,status='topic',topics=topics,
                locator='',reason='All substantive fixture matters')],visuals=[dict(source=r,legible=True,observation=text)
                for r in atom['refs'] if r.endswith('.image')],reason='Synthetic proceedings',
                essential_topics=[MATTERS[blind]]+(['finance.debt'] if dated else []),
                uncertain=[dict(field='topic',source=ref,kind='caution',scope='detail',
                    subjects=['employment'],pages=[],literal='Contact unnamed',reason='Contact identity not given')],
                meeting_status='dated' if dated else 'undated',date_notes=[])


def judgment(q,assigned):
    """Test transport only. Findings describe the generated fixture above."""
    unit=q['units'][0]
    evidence=dict(choice='supported',unit=unit,source='',quote='',value='',exact=True,
                  owned=True,supports=True,context='Synthetic council proceedings',
                  page='',region='',query='',reason='Fixture original and heading checked')
    if q['kind']=='locate':
        # An undated original. Propose distinct, unusable anchors until the
        # finite allowance is spent. No date may be inferred from the index.
        turn=q.get('feedback',{}).get('turn',0)
        return dict(evidence,source=assigned[unit]['refs'][0],value='meeting:2025-06-12',
                    quote=['Meeting A 2025','Ashdod Council meeting','Public safety and hiring'][turn],
                    reason='Synthetic attempt at an absent date')
    if q['kind']=='scope':
        w=q['warning']
        return dict(evidence,choice='observation',quote=w['literal'],source=w['source'],
                    reason='Missing contact name does not constrain classification or source review')
    c=q['readings'][0]
    if q['kind']=='dependency':
        return dict(evidence,choice='immaterial',source=c['source'],quote=c['quote'],
                    reason='Omitting the proposal leaves the separately cited election subject and identity intact.')
    if q['kind']=='field':
        return dict(evidence,value=c['value'],source=c['source'],quote='Public safety and hiring')
    assert q['kind']=='topic'
    if c['value']=='culture' and q['section']=='s0002' and 'inspection' not in q:
        return dict(evidence,choice='inspect',page=c['source'][1:-6],region='1',
                    reason='Need a close view of the heading before deciding')
    assert c['value'] in C.VOCAB and not q['registration']
    if c['value']=='audit':
        if 'feedback' not in q:
            return dict(evidence,value=c['value'],source=c['source'],quote='Audit plan')
        assert q['feedback']['code']=='citation_location'
        if 'inspection' not in q:
            return dict(evidence,choice='inspect',page='1',region='1',
                        reason='Check the exact heading on the enlarged original')
        assert q['inspection']['region']==1
    return dict(evidence,value=c['value'],source=c['source'],quote=c['quote'])


class Simulated:
    def __init__(self):
        self.calls=[]
        self.interrupted=None
        self.focused=None
        self.limited=[]

    def count(self,body):
        content=body['input'][0]['content']
        if 'ranges' in json.loads(content[0]['text']):
            assert sum(v['type']=='input_image' for v in content)==5
            if self.focused is None:
                self.focused=C.digest(body)
                raise F.Pause('Fixture stops before focused proof')
            assert self.focused==C.digest(body)
        questions=json.loads(content[0]['text']).get('investigation',{})
        if any(q['kind']=='topic' and 'feedback' in q and 'inspection' not in q for q in questions.values()):
            self.limited.append(C.digest(body))
            return 210000  # Controlled reservation above the first simulated allowance.
        if (any('feedback' in q for q in questions.values()) and
                any('.region1' in v.get('text','') for v in content[1:])):
            assert any(v.get('image_url','').startswith('data:image/jpeg') for v in content)
            if self.interrupted is None:
                self.interrupted=C.digest(body)
                raise F.Pause('Fixture stops before submitting a close-up')
            assert self.interrupted==C.digest(body)
        return 1000

    def reply(self,job,rid,body,mode):
        assert mode=='standard' and rid not in {r['id'] for r in self.calls}
        fmt=body['text']['format']
        data=json.loads(body['input'][0]['content'][0]['text'])
        props=fmt['schema']['properties']
        kind=fmt['name']
        if 'claims' in props:
            assert body['max_output_tokens']>=8192 and 'new.core_subject' not in body['instructions']
            answer=reading(data,kind=='source_independent')
        elif 'investigation' in data:
            assert kind=='source_investigation'
            answer={k:judgment(q,data['assigned']) for k,q in data['investigation'].items()}
            for k,d in answer.items():
                if 'basis' in props[k]['properties']:
                    direct=d['choice']=='supported'
                    d.update(basis='direct' if direct else 'uncertain',substance=d['quote'] if direct else '')
        elif 'ranges' in data:
            assert kind=='source_proof' and len(data['ranges'])==1
            k,v=next(iter(data['ranges'].items()))
            assert v['literal'].strip()==CONTROL and FOLLOW in v['context']
            answer={k:dict(finding='verified',site=v['site'],literal=v['literal'],owned=True,
                           context_complete=True,observation='Prohibition governs the following debt clause.')}
        elif 'questions' in data:
            kind='materiality'
            answer={}
            for key,q in data['questions'].items():
                if 'proposals' in q:
                    assert [c['value'] for c in q['proposals']]==list(MATTERS)
                    answer[key]=dict(choice='elections',source=q['sources'][0],quote='Elections',
                                     reason='Simulated category check against printed agenda')
                    continue
                answer[key]=dict(choice='substantive',source=q['sources'][0],quote=q['candidate']['quote'],
                                 reason='Simulated material subject')
        elif 'choices' in data:
            answer={k:dict(choice='A',reason='Simulated purpose matches') for k in data['choices']}
            for w in data.get('warnings',[]):
                answer[w['id']]=dict(choice='observation',reason=w['source']+
                    ' [[Contact unnamed]] is outside classification and creates no downstream restriction.')
        else:
            assert kind=='source_proof'
            answer={k:dict(finding='faithful',layout='prose',replacement=[],observation='Original checked')
                    for k in props}
            for k,v in props.items():
                part=data['assigned'][k]['text']
                answer[k].update(standalone=FOLLOW not in part,context_complete=True)
                if CONTROL in part:
                    answer[k].update(finding='format_only')
                if PRIVATE in data['assigned'][k]['text']:
                    answer[k].update(finding='corrected',replacement=[UNSUPPORTED])
                if 'checks' in v['properties']:
                    answer[k]['checks']={c:'verified' for c in v['properties']['checks']['properties']}
        self.calls.append(dict(id=rid,stage=kind,limit=body['max_output_tokens']))
        result={k:body[k] for k in ('model','instructions','text','reasoning','max_output_tokens',
                                    'store','prompt_cache_options')}
        result.update(id='resp_synthetic_'+str(len(self.calls)),status='completed',
                      metadata=dict(desk_candidate=job,request=rid),background=False,service_tier='default',
                      output=[dict(type='message',content=[dict(type='output_text',text=L.encode(answer))])],
                      usage=dict(input_tokens=1000,output_tokens=300,
                          input_tokens_details=dict(cached_tokens=0,cache_write_tokens=0)))
        return result,'req_synthetic_'+str(len(self.calls))


def run(*,browser=False):
    sim=Simulated()
    with (U.fixture() as (db,arc,root,_),closing(runs.database()) as control,
          patch.object(intake,'fetch',fetch),patch.object(F.Provider,'count',side_effect=sim.count),
          patch.object(F.Provider,'create_response',side_effect=sim.reply),
          patch.object(F.transport.API,'call',side_effect=AssertionError('Network disabled'))):
        m=runs.Manager(field_runs=True)
        spec=dict(city='Ashdod',lanes=['process','classify','register','file','store'],
                  fieldReview=True,reviewBeforeMerge=True,completeArchive=True,sectional=True,
                  classModel='gpt-6.2-sol',classEffort='low',budgetCents=100,workflow='complete',
                  grantUntil='2099-01-01',start=2020,end=2027,undated=True)
        try:
            m.command(db,dict(action='start',spec=spec,shareOriginals=True,allowStore=False,
                              apiKey='sk-'+'offline'*4,allowAPI=True,availableCents=1000))
            resumed=focused=False
            for _ in range(35):
                more=m.tick(control)
                current=control.execute('select status,message from runs').fetchone()
                if current[0]=='paused' and 'Insufficient' in current[1]:
                    assert len(sim.limited)==1 and not sim.interrupted,(current,sim.limited,sim.interrupted)
                    limited=runs.batch_budget(control,1)
                    assert limited['spent']>0 and limited['held']==0
                    with control:
                        runs.adjust_budget(control,dict(batch=1,cents=200,previous=100))
                    m.command(db,dict(action='resume',id=1,city='Ashdod',
                                      apiKey='sk-'+'offline'*4,allowAPI=True,availableCents=1000))
                elif current[0]=='paused' and not resumed:
                    assert sim.interrupted and 'close-up' in current[1],tuple(current)
                    before=runs.batch_budget(control,1)
                    assert before['spent']>0 and before['held']==0
                    m.shutdown()
                    m=runs.Manager(field_runs=True)
                    m.command(db,dict(action='resume',id=1,city='Ashdod',
                                      apiKey='sk-'+'offline'*4,allowAPI=True,availableCents=1000))
                    resumed=True
                elif current[0]=='paused' and sim.focused and not focused:
                    assert 'focused proof' in current[1],tuple(current)
                    assert runs.batch_budget(control,1)['held']==0
                    m.shutdown()
                    m=runs.Manager(field_runs=True)
                    m.command(db,dict(action='resume',id=1,city='Ashdod',
                                      apiKey='sk-'+'offline'*4,allowAPI=True,availableCents=1000))
                    focused=True
                elif not more:
                    break
        finally:
            m.shutdown()
        run=tuple(control.execute('select status,message from runs').fetchone())
        assert run[0]=='finished',run
        assert resumed and focused and len(sim.limited)==2 and sim.limited[0]==sim.limited[1]
        bad,good,full=[dict(r) for r in db.execute("select * from items where city='Ashdod' order by url")]
        assert bad['step']=='review_failed' and good['step']=='merge',(bad['detail'],good['detail'])
        assert full['step']=='merge',full['detail']
        assert 'document/missing_date' in bad['detail']
        assert 'document/missing_issuer' not in bad['detail'] and 'document/proof/' not in bad['detail']
        with closing(L.connect(A.managed_path(bad['id']),'ro')) as worker:
            _,bound=A.E.origin(bad['id'])
            packet,answers,receipts,held=A.worker_result.completed(worker,bad['id'],verified_bound=bound)
            assert C.resolve(packet,answers)==held and held['state']=='held'
            assert held['gates']['investigation']['insufficient_essential_evidence']
            assert not held['proof']['accepted'] and not held['date_gate_passed']
            assert held['investigation']['skipped'] and len(receipts)==5
            exhausted=held['investigation']['history']['s0001/field/date']
            assert len(exhausted)==3 and not exhausted[-1]['failure']['actions']
            assert not db.execute('select 1 from merge_proposals where item=?',(bad['id'],)).fetchone()
            assert not arc.execute('select 1 from documents where sha256=?',(bad['sha'],)).fetchone()
            retained=dict(gate=held['gates']['investigation'],receipts=len(receipts),
                          private_proof=held['proof']['accepted'],topics=held['label']['topics'],
                          queued=False,stored=False,exhausted=exhausted)
        i=good['id']
        assert sorted(v['stage'] for v in sim.calls)==sorted(['source_initial','source_independent']*4+
            ['source_investigation']*8+['source_proof']*3),sim.calls
        assert not arc.execute('select 1 from documents where sha256=?',(good['sha'],)).fetchone()
        ui=[]
        if browser:
            with U.D.serve(db,None,field_runs=True) as (_,url):
                script=Path(__file__).with_name('desk_check.cjs')
                version=L.digest(L.HERE/'verification.js')
                ui=[json.loads(subprocess.check_output(['node',script,url,width,'fieldNotes',version,str(i)],
                                                       timeout=40)) for width in ('1366','390')]
        with closing(L.connect(A.managed_path(i),'ro')) as worker:
            selection=H.selection(db,i)
            failures={}
            row,data=U.T.Q.load(db,i)[1:]
            failures['changed_ledger_revision']=U.T.must_block(lambda:A._validate(
                db,dict(good,revision=good['revision']+1),row,data,worker,approved=False),'Unexpected approval revision')
            _,bound=A.E.origin(i)
            with closing(sqlite3.connect(':memory:')) as copy:
                copy.row_factory=sqlite3.Row
                worker.backup(copy)
                with copy:
                    copy.execute("""update jobs set detail=json_set(detail,'$.rendered_sha256','incorrect')
                                where id in (select job from requests where stage='adjudicate')""")
                failures['stale_rendering']=U.T.must_block(lambda:A.worker_result.completed(
                    copy,i,verified_bound=bound),'Rendered request changed')
                worker.backup(copy)
                with copy:
                    assert copy.execute("""update jobs set detail=json_set(detail,'$.rendered_sha256','incorrect')
                                where id in (select job from requests where section like 'range.%')""").rowcount==1
                failures['stale_range']=U.T.must_block(lambda:A.worker_result.completed(
                    copy,i,verified_bound=bound),'Rendered request changed')
                worker.backup(copy)
                with copy:
                    copy.execute("""update requests set response=json_set(response,'$.response.body.instructions',
                                 'different question') where stage='independent'""")
                failures['stale_response']=U.T.must_block(lambda:A.worker_result.completed(
                    copy,i,verified_bound=bound),'Invalid worker response')
            for change in [dict(revision=selection['revision']+1),dict(signature='changed'),dict(allowStore=False)]:
                try:
                    A.decide(db,dict(selection,**change),worker)
                except ValueError:
                    pass
                else:
                    raise AssertionError('Stale or unconfirmed approval accepted')
            assert not db.execute("select 1 from events where ref=? and action='storage_approved'",(i,)).fetchone()
            with patch.object(A,'_finish',side_effect=InterruptedError('Stopped after approval')):
                try:
                    A.decide(db,selection,worker)
                except InterruptedError:
                    assert L.get(db,'items',i)['step']==A.STORING
                else:
                    raise AssertionError('Missing interruption at the approval boundary')
        with closing(L.connect(A.managed_path(i),'ro')) as worker:
            with A.open_desk(worker) as (_,outcomes):
                assert set(outcomes)=={i} and outcomes[i]['ok'],outcomes
                outcome=outcomes[i]
            assert A.decide(db,selection,worker)['already_complete']
            assert L.get(db,'items',full['id'])['step']=='merge'
        did=outcome['document']
        saved=H.archive_row(arc,did)
        meta=json.loads(saved['metadata_json'])
        proof=meta['collection_review']
        r=proof['resolution']
        assert meta['source_topics']==sorted(set(C.VOCAB)-set(C.LEGACY_TOPICS))
        assert r['excluded_proposals']==sorted([PROPOSAL,*MATTERS])
        assert r['claims']['topic/elections']['reading_stages']==sorted(C.READS)
        assert r['label']['purpose']=='Record the proceedings of a municipal council meeting.'
        assert meta['verified_source_dates']=={'meeting':'2025-06-12'}
        assert meta['catalogue_year_basis']=='meeting' and meta['actual_issuer']=='Ashdod Council'
        assert meta['collection_topic_coverage']=='partial'
        assert meta['collection_withheld_topics']==r['withheld_topics']==['culture','transport']
        assert 'Bus services' not in L.encode(r['claims'])+L.encode(proof['passages'])
        groups=list(r['questions'].values())
        assert sorted(map(len,groups))==[1,1,8] and len({q['id'] for batch in groups for q in batch})==8
        assert r['gates']['investigation']['eligible']
        assert len(r['investigation']['history'])==8
        corrected=r['investigation']['history']['s0001/topic/audit']
        assert len(corrected)==3 and corrected[0]['failure']['attempted']['quote']=='Audit plan'
        assert corrected[1]['inspection']['region']==1 and corrected[2]['answer']['quote']=='Audit of payroll'
        assert len(meta['collection_observations'])==2 and r['observations']==meta['collection_observations']
        assert proof['passages'][0]['text'].strip()==TEXT and len(proof['passages'])==1
        assert meta['collection_evidence']['searchable']=='partial'
        assert meta['collection_evidence']['unverified_parts']==2
        focused_record,=r['proof']['recovery'].values()
        assert focused_record['states']=={'r0':'verified'} and 'finance.debt' in r['label']['topics']
        assert [v.strip() for v in r['proof']['context_only'].values()]==[FOLLOW]
        rejected,=[row for row in r['proof']['history'].values() if row['status']=='rejected']
        assert rejected['withheld']==UNSUPPORTED and set(rejected['readings'])=={'proof','review'}
        page,=arc.execute('select raw_text from pages where document_id=?',(did,))
        assert page[0].strip()==TEXT
        hits={term:arc.execute('select count(*) from page_search where document_id=? and page_search match ?',
                              (did,term)).fetchone()[0] for term in ('hiring','Uncertainword','Unsupportedword','festival',
                                                                    'prohibited','instalments')}
        assert hits==dict(hiring=1,Uncertainword=0,Unsupportedword=0,festival=0,prohibited=0,instalments=0)
        assert arc.execute("select count(*) from page_search where document_id=?",(did,)).fetchone()[0]==1
        assert dashboard.archive_detail(did)['topics']==meta['source_topics']
        with db:
            filtered=dashboard.listing(db,dict(view='documents',city='Ashdod',breakdown=True,
                                               filter='classified',docType='council_minutes',year='2025'))
            assert [x['id'] for x in filtered['items']]==[i]
        assert all(U.T.count(db,i,action)==1 for action in ('storage_approved','operator_merge'))
        with closing(L.connect(A.managed_path(full['id']),'ro')) as worker:
            selected=H.selection(db,full['id'])
            second=A.decide(db,selected,worker)['document']
            assert A.decide(db,selected,worker)['already_complete']
        assert all(U.T.count(db,full['id'],action)==1 for action in ('storage_approved','operator_merge'))
        for item in (good,full):
            assert arc.execute('select count(*) from documents where sha256=?',(item['sha'],)).fetchone()[0]==1
        billing=[dict(v) for v in control.execute('select item,status,calls,held,spent from field_work order by item')]
        assert sum(v['calls'] for v in billing)==len(sim.calls)==len({v['id'] for v in sim.calls})
        assert len(billing)==3 and not any(v['held'] for v in billing)
        fullmeta=json.loads(H.archive_row(arc,second)['metadata_json'])
        fullproof=fullmeta['collection_review']
        resolved=fullproof['resolution']
        assert fullmeta['source_topics']==['culture'] and fullmeta['collection_topic_coverage']=='reviewed'
        assert not fullproof['passages'] and len(resolved['coverage'])==2
        boundaries=[v for v in resolved['resolution_issues'] if v['outcome']=='resolved']
        assert len(boundaries)==2 and all(v['checked'] for v in boundaries)
        assert len(resolved['investigation']['history'])==2
        assert fullmeta['collection_evidence']['searchable']=='original_only'
        assert len(resolved['investigation']['history']['s0002/topic/culture'])==2
        complete=dict(doc=second,sha=full['sha'],pages=7,sections=2,issues=resolved['resolution_issues'],
                      history=resolved['investigation']['history'],gate=resolved['gates']['investigation'])
        inputs=dict(doc=did,sha=good['sha'],topics=meta['source_topics'],proposal=PROPOSAL,
                    text='\n'.join((TEXT,CONTROL,FOLLOW,PRIVATE)),date_line=DATE,evidence=meta['collection_evidence'],
                    role=meta['original_document_role'],observations=r['observations'],withheld=r['withheld_topics'],
                    simulated=True,browser=browser,complete=complete)
        child=subprocess.run([L.HERE.parents[1]/'.venv/bin/python','-B',Path(__file__).with_name('approval_consumer.py'),
                              '--synthetic'],cwd=root,input=L.encode(inputs),text=True,stdout=subprocess.PIPE,
                              check=True,timeout=120)
        return dict(simulated=True,provider_calls=0,disposable=True,browser=ui,stages=[v['stage'] for v in sim.calls],
                    output_limits=[v['limit'] for v in sim.calls],evidence=meta['collection_evidence'],
                    proposals=r['excluded_proposals'],purpose=r['label']['purpose'],
                    held=bad['detail'],stored=did,year_role_filter=filtered['total'],duplicate_approval='idempotent',
                    unique_imports=2,
                    rejected=['revision','signature','unconfirmed'],tampering=failures,proof=r['proof']['accepted'],
                    search_hits=hits,withheld_passage=rejected,simulated_billing=billing,held_work=retained,
                    focused_proof=focused_record,focused_restart=sim.focused,context_only=r['proof']['context_only'],
                    recovery='Reopened after durable approval, before insertion',
                    feedback=corrected,budget_pause=dict(before=limited,identical_recount=sim.limited),
                    investigation_restart=dict(rendered_sha256=sim.interrupted,duplicate_submissions=0,
                                                status='Resumed before close-up with identical input'),
                    complete=complete,withheld=r['withheld_topics'],topics=meta['source_topics'],
                    issues=r['resolution_issues'],downstream=json.loads(child.stdout))


if __name__=='__main__':
    print(L.encode(run(browser=True)))
