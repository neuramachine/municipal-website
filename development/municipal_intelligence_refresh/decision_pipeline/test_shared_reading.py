"""Two real local coordinators on invented records. No real permits, model calls or labels."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest
from test_agent_desk import Fake,desk,pages,setup,offline
import agent_review as ar
import desk_scope
import store

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
try:
    from municipal_research import (coordinator,contracts as c,evidence,investigation,ledger,
                                    passages,shared,worker,assignments)
finally:
    sys.path.pop(0)


OBJECTIVE='Trace the conditions for a fictional procurement.'


@pytest.fixture(autouse=True)
def local_only(monkeypatch):
    monkeypatch.setattr(worker,'signed_in',lambda *args:pytest.fail('Unexpected dispatch'))


def source(root,rows=None):
    rows=rows or pages()
    rows[1][1]['impact']=dict(kind='requires',links=[dict(page=1,unit=2)])
    f=setup(root,rows)
    author=Fake(rows)
    checkpoint=desk.run(f.work,simulate=author,reading_only=True)
    assert checkpoint['turns']==2 and not checkpoint['registered']
    assert not (f.work/'research/findings.json').exists()
    assert checkpoint['seal']==desk.checked_input(f.work)['binding']
    return f,author


def enroll(root,f,*,use=True,pages=None):
    root.mkdir(mode=0o700)
    ledger.initialize(root)
    (root/(f.sha+'.pdf')).write_bytes(f.pdf.read_bytes())
    rights=dict(inspect=True,research=True,model=True,checked_reading=use)
    grant=dict(uses=rights,city=4100,pages=pages or {})
    (root/'permissions.json').write_text(c.encode({f.sha:grant}))
    src=dict(sha=f.sha,kind='source',publisher='Invented',rights=rights,grant=c.digest(grant))
    snap=dict(city=4100,horizon='2025-07-01',synthetic=True,objects=dict(record=src))
    ledger.observe(root,snap)
    return snap


def consent(root,f,**kw):
    preview=shared.preview(root,'record',OBJECTIVE,f.work)
    file=Path(preview['consent_path'])
    grant=dict(request=preview['request'],issued=time.time()-50,expires=time.time()+600,
               owner_reference='synthetic test only',allow_reading=True)
    file.write_text(c.encode({**grant,**kw}))
    file.chmod(0o600)
    return file


def plan(root,f,**kw):
    return ledger.plan(root,OBJECTIVE,**dict(dict(mode='target',targets=['record'],investigation=True,
                                                 checked_sources={'record':f.work}),**kw))


class Research:
    def __init__(self,requests=None):
        self.calls=[]
        self.requests=requests
        self.packets=[]

    def __call__(self,p,images,rules,schema,check,receipt):
        task=p['task']
        self.calls.append((task,p['role']))
        self.packets.append(p)
        assert not any(key in c.encode(p) for key in (
            'private first note','source_pages','/research/','source-use','share-','checked.seal.json',
            'proposal','check_extract','grant','method','owner_reference','operative clause'))
        if task=='discover':
            doc=p['inventory'][0]['doc']
            q=self.requests if self.requests is not None else [dict(kind='read',source_or_query=doc,pages=[],reason='Read original')]
            out=dict(requests=q if len(self.calls)==1 else [])
        elif task=='research':
            assert not images and 'checked_sources' not in p
            assert ('notebook' in p)==(p['role']=='author')
            passage=next(k for k,u in p['passages'].items() if 'disqualified' in u['english'])
            prior,=p['passages'][passage]['requires']
            assert p['passages'][prior]['physical']==1
            out=dict(findings=[dict(kind='fact',subject='Vendor Y',statement='Vendor Y was disqualified.',
                                    dates=[],cites=[passage],reason='Recorded outcome')],links=[],tables=[])
        elif task=='editorial':
            assert len(p['passages'])==2 and not images
            out=dict(answers=[dict(question='מה נרשם?',answer='ההצעה נפסלה.',claims=list(p['knowledge']),
                                   reason='Only the checked claim')])
        else:
            raise AssertionError('Unexpected request '+task)
        return c.encode(dict(out,reason='Synthetic evidence check')),dict(totalTokens=32)


def test_one_original_separate_search_and_review_permissions(tmp_path):
    """No answers or citation rights travel with a search hit."""
    rows=pages()
    f=setup(tmp_path,rows)
    search=[]

    def inspect(stage,answer,req,views):
        if stage in ('read','check_read'):
            assert views.history==[] and views.document.original==f.sha
            before=views.located()
            found,=views.read(dict(query='guarantee'))
            hits=json.loads(found['text'])['navigation_only']
            assert [x['page'] for x in hits]==[1,2]
            excerpt,=views.read(dict(page=2,first=1,last=1))
            assert 'Roads Committee' in excerpt['text']
            assert views.located()==before
            assert all(v['source']==views.document.binding() and 'view' not in v for v in views.history)
            search.append(views.document.binding())
        else:
            with pytest.raises(ValueError,match='Invalid evidence request'):
                views.read(dict(query='guarantee'))

    script=Fake(rows,change=inspect)
    assert desk.run(f.work,simulate=script,reading_only=True)['turns']==2
    texts={n:(f.work/'pages'/f.sha/f'page-{n}.txt').read_text() for n in (1,2)}
    assert search==[c.navigation.Document(f.sha,2,texts).binding()]*2
    assert desk.evidence.investigation is c.navigation
    assert desk.checked_input(f.work)['binding']
    assert desk.run(f.work,simulate=script)['complete']

    root=tmp_path/'case'
    snapshot=enroll(root,f,use=False,pages={'research':[2]})
    inventory=evidence.Inventory(root,snapshot)
    match,=inventory.search('search','guarantee')['matches']
    assert match['pages']==[2]
    assert inventory.coverage()[f.sha]['uninspected']==[1,2]
    with pytest.raises(ValueError,match='locator permissions'):
        evidence.Inventory(root,snapshot,locators={f.sha:c.navigation.Document(f.sha,2,texts)})
    with pytest.raises(ValueError,match='Outside page scope'):
        inventory.mark(match['doc'],[1],'inspected')


def test_navigation_requires_original_and_raw_render_hashes(tmp_path):
    f=setup(tmp_path,pages())
    desk.run(f.work,simulate=Fake(pages()),reading_only=True)
    doc=dict(path=f.pdf,sha=f.sha)
    info=desk.read(f.work/'pages'/f.sha/'manifest.json')
    with pytest.raises(ValueError,match='navigation original'):
        desk.navigation_document(dict(doc,sha='other'),info)
    with pytest.raises(ValueError,match='navigation renderer'):
        desk.navigation_document(doc,dict(info,renderer='other'))
    info['pages'][1]['text_sha']=info['pages'][0]['text_sha']
    with pytest.raises(ValueError,match='native discovery text on page 2'):
        desk.navigation_document(doc,info)


def collection_index(pdf):
    """Use Collection's actual PDF reader and packet adapter in its own runtime."""
    root=store.ROOT/'municipal_data/collection'
    return json.loads(subprocess.check_output(
        [root.parent/'expansion_2020/.runtime/bin/python','-B','-c','''
import json, sys
from pathlib import Path
import process
from batch_candidate.test_document_investigation import current, packet, source, investigation
pdf=Path(sys.argv[1])
pages,ocr=process.pdf_pages(pdf,[])
p=current(packet(*(text for n,text in pages),ocr=ocr))
p['bound']['sha']=process.L.digest(pdf)
doc=source.Source(p).document
print(json.dumps(dict(investigation=investigation.VERSION,source_index=doc.binding())))
''',pdf],cwd=root,timeout=30))


def period_example(tmp_path,rtl):
    import pymupdf
    from test_decision_transfer import Example
    rows=pages()
    english='Vendor Y was disqualified for 2023 to 2026'
    original='הצעת ספק י נפסלה לשנים 2023 עד 2026' if rtl else english
    rows[1][1].update(original=original,english=[english],
                      impact=dict(kind='requires',links=[dict(page=1,unit=2)]))
    def draw_page(page,row):
        for i,line in enumerate(row['english'].splitlines()):
            y=40+i*16
            if rtl and line==original:
                page.insert_htmlbox(pymupdf.Rect(20,y-13,440,y+6),f'<div dir="rtl">{line}</div>')
            else:
                page.insert_text((20,y),line)
    f=Example(tmp_path,dict(pages=[dict(page=n,english='\n'.join(u['original'] for u in row))
                                  for n,row in enumerate(rows,1)]),draw_page=draw_page)
    index=collection_index(f.pdf)
    with pymupdf.open(f.pdf) as pdf:
        doc=c.navigation.Document(f.sha,2,{n:p.get_text() for n,p in enumerate(pdf,1)})
    assert (index['source_index']!=doc.binding()) is rtl
    approved=dict(kind='period',subject='ספק י' if rtl else 'Vendor Y',scope='fact',refs=['t2:1-6'],
                  independent_refs=['t2:2-2'],dates=[dict(value=v,printed=v) for v in ('2023','2026')])
    f.review(catalogue_review=index,information_dates=[approved])
    f.paths['research']=True
    f.select()
    return f,rows,index,original


@pytest.mark.parametrize('rtl',[False,True])
def test_approved_collection_period_survives_only_on_its_checked_passage(tmp_path,rtl,monkeypatch):
    f,rows,index,original=period_example(tmp_path,rtl)
    marker=[dict(kind='period',values=['2023','2026'])]
    def check(stage,answer,req,views):
        if stage in ('read','check_read'):
            assert views.document.binding()==index['source_index']
            assert views.document.locate(2,2,2)['text'].strip()==original
            assert 'source_dates' not in req['input'] and 'source_dates' not in store.dump(req['input'])
        else:
            assert [r['source_dates'] for r in req['input']['passages'] if 'source_dates' in r]==[marker]
    script=Fake(rows,change=check)
    report=desk.run(f.work,simulate=script,reading_only=True)['collection_dates']
    assert report==dict(status='matched',attached=[1],skipped={})
    packet=desk.checked_input(f.work)
    assert packet['collection_dates']==report and 'collection_dates' not in packet['input']
    assert [r['source_dates'] for r in packet['input']['passages'] if 'source_dates' in r]==[marker]
    root=tmp_path/'case'
    snapshot=enroll(root,f)
    inventory=evidence.Inventory(root,snapshot)
    assert inventory.search('search',original)['matches'][0]['pages']==[2]
    consent(root,f)
    if rtl:
        with monkeypatch.context() as isolated:
            isolated.setattr(c.navigation.Document,'binding',lambda self:'changed')
            with pytest.raises(ValueError,match='Source index differs'):
                plan(root,f)
    job=plan(root,f)
    research=Research()
    # The receiver may run a different version of MuPDF. It must not
    # regenerate the approved text with its local extractor.
    with monkeypatch.context() as isolated:
        isolated.setattr(c.navigation.Document,'from_pdf',lambda *a,**kw:pytest.fail('Repeated extraction'))
        assert coordinator.run(root,job,simulation=research)
    assert 'locator_text' not in c.encode(research.packets)
    checks=[p for p in research.packets if p['task']=='research']
    assert len(checks)==2
    for p in checks:
        hit,=[r for r in p['passages'].values() if 'source_dates' in r]
        assert hit['source_dates']==marker and hit['physical']==2 and hit['requires']
        assert 'refs' not in hit and 'independent_refs' not in hit
    assert desk.run(f.work,simulate=script)['complete']
    f.review()
    with pytest.raises(ValueError):
        desk.checked_input(f.work)


@pytest.mark.parametrize('mismatch',['layout','version','ocr','missing'])
def test_incompatible_collection_locator_is_visible_and_never_cited(tmp_path,mismatch):
    from test_decision_transfer import Example
    rows=pages()
    text='Budget covers 2024 to 2028'
    rows[1][1].update(original=text,english=[text])
    f=Example(tmp_path,dict(pages=[dict(page=n,english='\n'.join(u['original'] for u in row))
                                  for n,row in enumerate(rows,1)]))
    index=collection_index(f.pdf)
    if mismatch=='version':
        index['investigation']-=1
    elif mismatch=='missing':
        del index['source_index']
    else:
        import pymupdf
        with pymupdf.open(f.pdf) as pdf:
            original={n:p.get_text() for n,p in enumerate(pdf,1)}
        if mismatch=='layout':
            original[1]+='\n'
        index['source_index']=c.navigation.Document(f.sha,2,original,ocr=[2] if mismatch=='ocr' else []).binding()
    group=dict(kind='period',subject='Budget',refs=['t2:1-6'],independent_refs=['t2:2-2'],
               dates=[dict(printed=v,value=v) for v in ('2024','2028')])
    f.review(catalogue_review=index,information_dates=[group])
    f.paths['research']=True
    f.select()
    outcome=desk.run(f.work,simulate=Fake(rows),reading_only=True)
    packet=desk.checked_input(f.work)
    expected='incompatible_version' if mismatch=='version' else 'source_index_mismatch'
    assert outcome['collection_dates']==packet['collection_dates']==dict(status=expected,groups=1)
    assert 'source_dates' not in c.encode(packet['input'])


def test_source_locator_cannot_be_reordered_replaced_or_truncated():
    lines=['א\nב\n','2000-2024\n','']
    doc=c.navigation.Document('bound',3,dict(enumerate(lines,1)))
    checked=shared.checked_locator('bound',3,lines,doc.binding())
    assert checked.locate(1,2,2)['text']=='ב\n'
    for data in (lines[:-1],lines[::-1],[lines[0],lines[1]+' ',lines[2]]):
        with pytest.raises(ValueError):
            shared.checked_locator('bound',3,data,doc.binding())
    with pytest.raises(ValueError):
        shared.checked_locator('other',3,lines,doc.binding())


def test_historical_catalogue_can_replay_but_cannot_supply_new_coordinates(tmp_path):
    from municipal_research import qualification
    f=setup(tmp_path,pages())
    root=tmp_path/'case'
    snap=enroll(root,f)
    old=dict(renderer=evidence.RENDER,inventory=c.digest(ledger.source_slice(snap)),
             entries={f.sha:dict(grant=snap['objects']['record']['grant'],pages=2,words={'1':'archived','2':''})})
    key=c.digest(old)
    (root/(key+'.locators')).write_text(c.encode(old))
    snapshot=dict(snap,catalogue=key,objects=ledger.source_slice(snap))
    assert evidence.Inventory(root,snapshot).search('search','archived')['matches'][0]['pages']==[1]
    with pytest.raises(ValueError,match='locator version'):
        qualification.load_catalogue(root,snapshot)
    with pytest.raises(ValueError,match='qualification catalogue'):
        evidence.Inventory(root,snapshot,locators={f.sha:object()})


def test_date_diagnostics_do_not_admit_context_or_resolve_meeting():
    text='Budget covers 2024 to 2028'
    doc=c.navigation.Document('source',1,{1:text})
    group=dict(kind='period',subject='Budget',refs=['t1:1-1'],independent_refs=['t1:1-1'],
               dates=[dict(printed=v,value=v) for v in ('2024','2028')])
    result=dict(classification='verified',date_gate_passed=True,
                catalogue_review=dict(investigation=c.navigation.VERSION,source_index=doc.binding()),
                information_dates=[group,dict(group,kind='meeting'),dict(group,subject='Other')])
    book=dict(can_extract=True,evidence={'a':dict(original=text)},passages={'a':dict(page=1,quote=text)})
    for fields,review in [({'classification':'context_only'},{}),({'date_gate_passed':False},{}),
                          ({},{'can_extract':False}),({},{'discrepancy':{'status':'requires_owner_review'}})]:
        assert desk.match_dates(dict(result,**fields),doc,dict(book,**review))['status']=='source_or_reading_withheld'
        assert 'source_dates' not in book['evidence']['a']
    assert desk.match_dates(result,doc,book)==dict(status='partial',attached=[1],
        skipped=dict(ineligible_date_group=[2],no_matching_passage=[3]))
    assert book['evidence']['a']['source_dates']==[dict(kind='period',values=['2024','2028'])]


def test_collection_dates_do_not_cross_partial_or_different_passages():
    text='Budget covers 2024 to 2028'
    doc=c.navigation.Document('source',2,{1:'Header\n'+text,2:text})
    group=dict(kind='period',subject='Budget',scope='fact',refs=['t1:1-2'],
               independent_refs=['t1:2-2'],dates=[dict(printed=v,value=v) for v in ('2024','2028')])
    for fields,second,quote,subject in [({},'t1:1-1',text,'Budget'),({},'t2:1-1',text,'Budget'),
            ({},'t1:2-2',text,'Loan'),({},'t1:2-2','Budget covers 2024','Budget'),
            (dict(observation_only=True),'t1:2-2',text,'Budget'),
            (dict(limitations=['unclear']),'t1:2-2',text,'Budget')]:
        book=dict(evidence={'a':dict(original=text,**fields)},passages={'a':dict(page=1,quote=quote)})
        ar.attach_dates(book,doc,dict(group,independent_refs=[second],subject=subject))
        assert 'source_dates' not in book['evidence']['a']
    changed=deepcopy(group)
    changed['dates'][0]['value']='2023'
    book=dict(evidence={'a':dict(original=text)},passages={'a':dict(page=1,quote=text)})
    ar.attach_dates(book,doc,changed)
    assert 'source_dates' not in book['evidence']['a']


def test_private_medium_shares_only_checked_reading_without_admission(tmp_path):
    rows=pages()
    f=setup(tmp_path,rows)
    fake=Fake(rows)
    def medium(req,*args):
        assert req['profile']==dict(desk.evidence.BASE,effort='medium')
        return fake(dict(req,profile=desk.evidence.BASE),*args)
    result=desk.run(f.work,simulate=medium,private_sol_medium=True)
    assert result['mode']=='private_sol_medium' and result['complete']
    assert fake.calls==['read','check_read','extract','check_extract']
    with desk.transfer.workspace(f.work) as db:
        assert desk.scope.selected(db)[1]['stage']=='read'
        assert not db.execute('select 1 from jobs').fetchone()
        with pytest.raises(ValueError,match='Diagnostics cannot'):
            desk.commit(db,type('Reader',(),dict(doc=desk.scope.selected(db)[1])),result)
    root=tmp_path/'case'
    enroll(root,f)
    with pytest.raises(ValueError,match='consent'):
        plan(root,f)
    consent(root,f)
    assert plan(root,f)
    with pytest.raises(ValueError,match='Changed evidence'):
        desk.run(f.work,simulate=medium)
    assert len(fake.calls)==4


def test_same_source_two_independent_pipelines(tmp_path):
    f,desk_script=source(tmp_path)
    root=tmp_path/'case'
    enroll(root,f)
    file=consent(root,f)
    job=plan(root,f)
    research=Research()
    rev=coordinator.run(root,job,simulation=research)
    assert rev,ledger.status(root,job)
    assert research.calls==[('discover','author'),('research','author'),('research','blind'),
                           ('discover','author'),('editorial','author'),('editorial','blind')]
    with ledger.db(root) as db:
        data=ledger.validate_revision(db,rev,c.CONTRACT)
        assert data['verification']=='verified' and not data['publication_eligible']
        assert data['checked_sources']=={f.sha:[1,2]}
        assert sorted(x['kind'] for x in data['objects'].values())==['answer','fact']
        assert set(map(lambda x:len(x['support']),data['objects'].values()))=={2}
        assert len({u['shared']['locator'] for u in data['units'].values()})==8
        for u in data['units'].values():
            assert u['shared']['image']==desk.digest(f.work/'pages'/f.sha/('page-%d.png'%u['physical']))
            assert u['shared']['image']!=u['image']
            assert len(u['shared']['views'])==2
        price=next(u for u in data['units'].values() if '8240' in u['original'])
        assert price['shared']['numbers'][0]['printed']=='8240'
        with pytest.raises(ValueError,match='private research'):
            evidence.verify(root,ledger.source_slice(ledger.current(db))[f.sha],price,'inspect','include')
    assert desk_script.calls==['read','check_read']
    result=desk.run(f.work,simulate=desk_script)
    assert result['complete'] and desk_script.calls==['read','check_read','extract','check_extract']
    assert 'מה נרשם' not in store.dump(result)
    assert coordinator.run(root,job,simulation=lambda *a:pytest.fail('Redispatch'))==rev
    assert shared.current_objects(root,rev)['objects']==data['objects']
    with pytest.raises(ValueError,match='cannot be inherited'):
        ledger.plan(root,OBJECTIVE,'B',rev,investigation=True)
    file.unlink()
    with pytest.raises(ValueError,match='consent'):
        coordinator.run(root,job,simulation=lambda *a:pytest.fail('Redispatch'))
    live=shared.current_objects(root,rev)
    assert not live['objects'] and set(live['withdrawn'])==set(data['objects'])


def test_no_implicit_or_foreign_access(tmp_path):
    f,_=source(tmp_path)
    root=tmp_path/'case'
    snap=enroll(root,f)
    with pytest.raises(ValueError,match='consent'):
        plan(root,f)
    file=consent(root,f,expires=time.time()-1)
    with pytest.raises(ValueError,match='consent'):
        plan(root,f)
    consent(root,f)
    with pytest.raises(ValueError,match='target'):
        plan(root,f,mode='A')
    with pytest.raises(ValueError,match='target'):
        plan(root,f,investigation=False)
    with pytest.raises(ValueError,match='consent'):
        ledger.plan(root,'Different use','target',targets=['record'],investigation=True,
                    checked_sources={'record':f.work})
    other=tmp_path/'other'
    enroll(other,f)
    with pytest.raises(ValueError,match='consent'):
        plan(other,f)
    file.chmod(0o644)
    with pytest.raises(ValueError,match='consent'):
        plan(root,f)
    file.chmod(0o600)
    ledger.observe(root,dict(snap,synthetic=False))
    consent(root,f)
    with pytest.raises(ValueError,match='consent'):
        plan(root,f)
    ledger.observe(root,dict(snap,catalogue='blind'))
    with pytest.raises(ValueError,match='qualification'):
        plan(root,f)
    for i,kw in enumerate([dict(use=False),dict(pages=dict(checked_reading=[2])),dict(pages=dict(model=[1]))]):
        case=tmp_path/str(i)
        enroll(case,f,**kw)
        with pytest.raises(ValueError,match='rights|Denied page'):
            plan(case,f)


def test_late_context_never_leaks_and_desk_revocation(tmp_path):
    f,_=source(tmp_path)
    root=tmp_path/'case'
    enroll(root,f)
    consent(root,f)
    job=plan(root,f)
    class Deferred(Research):
        def __call__(self,p,*args):
            if p['task']=='discover':
                self.calls.append(('discover','author'))
                doc=p['inventory'][0]['doc']
                def req(kind,text,nums):
                    return dict(kind=kind,source_or_query=text,pages=nums,reason='Inspect in reverse order')
                steps=len(self.calls)
                if steps==1:
                    todo=[req('open',doc,[2])]
                elif steps==2:
                    assert 'disqualified' not in c.encode(p['checked']) and '8240' not in c.encode(p)
                    assert p['required_pages']=={doc+':2':[1]}
                    todo=[req('open',doc,p['required_pages'][doc+':2'])]
                elif steps==3:
                    assert 'disqualified' in c.encode(p['checked'])
                    assert 'required_pages' not in p
                    todo=[req('join',doc+':1 '+doc+':2',[])]
                else:
                    todo=[]
                return c.encode(dict(requests=todo,reason='Synthetic')),dict(totalTokens=25)
            if p['task']=='research':
                assert p['joint_review'] and len(args[0])==2
                raw,usage=super().__call__(p,{},*args[1:])
                return raw,usage
            return super().__call__(p,*args)
    rev=coordinator.run(root,job,simulation=Deferred())
    assert rev,ledger.status(root,job)
    with store.connect(f.work) as db:
        desk_scope.revoke(db,'Invented withdrawal')
    with ledger.db(root) as db,pytest.raises(ValueError,match='consent'):
        ledger.validate_revision(db,rev,c.CONTRACT)
    assert shared.current_objects(root,rev)['unavailable']==[f.sha]


def test_consent_cannot_authorize_execution_or_replace_visible_evidence(tmp_path,monkeypatch):
    f,_=source(tmp_path)
    root=tmp_path/'case'
    enroll(root,f)
    consent(root,f)
    render=evidence.page
    with monkeypatch.context() as altered:
        # The same PDF hash cannot excuse different visible marks in the two views.
        altered.setattr(evidence,'page',lambda raw,n:render(raw,3-n))
        with pytest.raises(ValueError,match='visible research evidence'):
            plan(root,f)
    job=plan(root,f)
    with pytest.raises(ValueError,match='Provider mismatch'):
        coordinator.run(root,job)
    assert ledger.status(root,job)['turns']==0
    with ledger.db(root) as db:
        scope=ledger.status(root,job)['scope']
        with pytest.raises(ValueError,match='private research scope'):
            shared.guard(db,root,job,scope,{})


@pytest.mark.parametrize('change',['revoke','tamper','permission','issuer','pause'])
def test_change_before_another_worker(tmp_path,change):
    f,_=source(tmp_path)
    root=tmp_path/'case'
    enroll(root,f)
    grant=consent(root,f)
    job=plan(root,f)
    class Interrupted(Research):
        def __call__(self,p,*args):
            raw,usage=super().__call__(p,*args)
            if p['task']=='research':
                if change=='revoke':
                    grant.unlink()
                elif change=='tamper':
                    path=f.work/'research/check_read/response.json'
                    path.write_text(c.encode(dict(desk.read(path),raw='{}')))
                elif change=='permission':
                    (root/'permissions.json').write_text('{}')
                elif change=='issuer':
                    f.patch(restrictions=['closed'])
                else:
                    ledger.control(root,job,'pause')
            return raw,usage
    script=Interrupted()
    if change=='pause':
        assert coordinator.run(root,job,simulation=script) is None
        ledger.control(root,job,'resume')
        grant.unlink()
    with pytest.raises(ValueError,match='consent|grant'):
        coordinator.run(root,job,simulation=script)
    assert script.calls==[('discover','author'),('research','author')]
    with ledger.db(root) as db:
        assert not db.execute('select * from revisions').fetchone()
        assert not db.execute("select * from turns where state='submitted'").fetchone()


def test_exact_dependency_repair():
    rows=[dict(page='p1',lines=[1],original='First',requires=[]),
          dict(page='p1',lines=[1],original='Second',requires=[]),
          dict(page='p2',lines=[3],original='Payment',requires=['p1:1 F','p1:5']),
          dict(page='p3',lines=[1],original='Foreign',requires=[])]
    table={h:dict(document=d) for h,d in [('p1','X'),('p2','X'),('p3','Y')]}
    for refs,valid in [(['p1:1 F','u2'],True),(['u1','u2'],True),(['u2','u1'],False),
                       (['u2'],False),(['p1:1 F','u2','u4'],False),(['p1:1 F','u1'],False),
                       (['p1:1 F','u3'],False),(['p1:1 F','u4'],False),(['p1:1','u2'],False)]:
        groups,errors=passages.references(dict(units=rows),table)
        assert groups[0]['requires']==[1,0] and set(errors)=={'u3'}
        reply=dict(corrections=[dict(id='u3',requires=refs,reason='Checked the heading')])
        passages.correct(groups,errors,reply,rows,table)
        assert (not errors)==valid
        assert groups[0]['requires']==([1,2] if valid else [1,0])


def test_explicit_joins_need_agreement_in_both_readings():
    from test_agent_desk import unit,vote
    def read(original,english,joins):
        state=dict(kind='readable',word_joins=joins) if joins is not None else 'readable'
        u=unit(original,english=[english],state=state,reason='Punctuation attaches the conjunction')
        raw=dict(source=dict(issuer='District',purpose='Report',eligibility='original',reason='Header'),
                 coverage='All',pages=[dict(page=1,observation='Two groups',units=[u])])
        return ar.submission(c.encode(raw),ar.READING)
    for literal,english,token in [('2 ו-2','2 and 2','ו-2'),('ligne-03','line 03','ligne-03'),
                                  ('列-05','column 05','列-05')]:
        left=read(literal,english,[token])
        right=read(literal,literal,None)
        views=[dict(P1=dict(page=1))]*2
        book=ar.translated(left,left,{},views,None)
        assert next(iter(book['evidence'].values()))['word_joins']==[token]
        dispute=dict(groups=[vote(page=1,first=[1],second=[1])])
        bad=ar.translated(left,right,dispute,views,None)
        assert bad['missing'] and not bad['passages']
    for literal,token in [('Balance -2','-2'),('Balance −2','Balance −2'),('3-2','3-2'),('a-2 a-2','a-2'),
                          ('A-2 USD','A-2'),('x-3','x-2')]:
        u=read(literal,'Two 2',[token])['pages'][0]['units'][0]
        assert not ar.readable(u)
    assert ar.readable(unit('Allocated −2'))
    assert not ar.readable(unit('Allocated −2',english=['Allocated 2']))


def native_case(root,limits,objective=OBJECTIVE):
    from municipal_research.fixtures.progressive import original
    raw=original([[('2 ו-2','2 and 2')],[('3','3')]],False)
    h=store.sha(raw)
    root.mkdir(mode=0o700)
    (root/(h+'.pdf')).write_bytes(raw)
    rights=dict(inspect=True,research=True,model=True)
    grant=dict(uses=rights,city=4100)
    (root/'permissions.json').write_text(c.encode({h:grant}))
    record=dict(sha=h,kind='source',publisher='Invented',rights=rights,grant=c.digest(grant))
    ledger.initialize(root)
    ledger.observe(root,dict(city=4100,horizon='2025-07-01',synthetic=True,objects=dict(source=record)))
    return ledger.plan(root,objective,investigation=True,limits=limits)


class Native:
    def __init__(self,*,conflict=False,more=False):
        self.calls=[]
        self.conflict=conflict
        self.more=more
        self.steps=0

    def __call__(self,p,images,rules,schema,check,receipt):
        stage=p['task']
        self.calls.append((stage,p['role']))
        if stage=='discover':
            self.steps+=1
            n=self.steps
            request=dict(kind='read',source_or_query=p['inventory'][0]['doc'],pages=[n],reason='Inspect')
            out=dict(requests=[request] if n==1 or self.more and n==2 else [])
        elif stage=='reading':
            h,=p['pages']
            assert p['pages'][h]['physical']==1
            status=dict(word_joins=['ו-2'],reason='Printed conjunction attaches the second group')
            row=dict(page=h,lines=[1],original='2 ו-2',english='2 and 2',status=status,cells=[],requires=[])
            if self.conflict and p['role']=='blind':
                row.update(status='clear',english='2 and -2')
            out=dict(units=[row],limitations=[])
        elif stage=='research':
            assert not self.conflict and p['passages']['u1']['english']=='2 and 2'
            out=dict(findings=[dict(kind='fact',subject='Groups',statement='2 and 2',reason='Both counts',
                                    cites=['u1'],dates=[])],links=[],tables=[])
        elif stage=='editorial':
            out=dict(answers=[dict(question='מה נרשם?',answer='2 ועוד 2',claims=['k1'],reason='Checked counts')])
        else:
            raise AssertionError('Unexpected assignment '+stage)
        raw=c.encode(dict(out,reason='Scripted',**(dict(unaffected=[]) if 'unaffected' in schema['properties'] else {})))
        c.parse(raw,schema,legacy=False)
        return raw,dict(totalTokens=32)


@pytest.mark.parametrize('limits,reason',[(dict(depth=1),'depth'),(dict(turns=10),'capacity'),
                                         (dict(searches=1),'Search limit')])
def test_discovery_limits_finish_with_independent_editorial(tmp_path,limits,reason):
    root=tmp_path/'case'
    job=native_case(root,limits)
    class More(Native):
        def __call__(self,p,*args):
            raw,usage=super().__call__(p,*args)
            if 'searches' in limits and p['task']=='discover' and self.steps==2:
                raw=c.encode(dict(reason='Search',requests=[
                    dict(kind='search',source_or_query=q,pages=[],reason='Check another source') for q in ['abc','def']]))
            return raw,usage
    script=More(more=True)
    rev=coordinator.run(root,job,simulation=script)
    assert rev,ledger.status(root,job)
    with ledger.db(root) as db:
        layer=ledger.validate_revision(db,rev,c.CONTRACT)
    assert reason in layer['stop']
    assert layer['verification']=='partial' and not layer['publication_eligible']
    assert len(layer['objects'])==2 and script.calls[-2:]==[('editorial','author'),('editorial','blind')]
    assert script.calls.count(('reading','author'))==1
    count,=layer['units'].values()
    assert count['word_joins']==['ו-2'] and count['original']=='2 ו-2'
    with pytest.raises(ValueError,match='outside cited'):
        investigation.check_values('-2',[count])


def test_reserve_before_paired_reading(tmp_path):
    root=tmp_path/'case'
    job=native_case(root,dict(tokens=60000))
    script=Native()
    assert coordinator.run(root,job,simulation=script) is None
    state=ledger.status(root,job)
    assert state['state']=='partial' and 'reserve' in state['reason']
    assert script.calls==[('discover','author')]


def test_conflicting_signs_cannot_be_adjudicated_as_wording(tmp_path):
    root=tmp_path/'case'
    job=native_case(root,{})
    script=Native(conflict=True)
    assert not coordinator.run(root,job,simulation=script)
    assert not any(task in ('reading_review','research','editorial') for task,_ in script.calls)
    with ledger.db(root) as db:
        row,=db.execute('select data from findings').fetchall()
        item=json.loads(row[0])
        assert item['result']=='unable_to_judge' and 'sign' in item['reason']

@pytest.mark.parametrize('scope,count',[('page',1),('document',2)])
def test_only_changed_evidence_can_reopen_study(tmp_path,scope,count):
    root=tmp_path/'case'
    job=native_case(root,{})
    class NewEvidence(Native):
        def __call__(self,p,*args):
            task=p['task']
            if task=='discover':
                self.steps+=1
                d=p['inventory'][0]['doc']
                if self.steps==1:
                    kind,ref,nums='read',d,[1]
                elif self.steps==2:
                    assert len(p['findings'])==1
                    kind,ref,nums='open',d,[2]
                else:
                    if self.steps==3:
                        assert bool(p.get('changed_evidence'))==(scope=='document')
                        assert len(p['findings'])==int(scope=='page')
                    kind,ref,nums='study',d+':1',[]
                requests=[dict(kind=kind,source_or_query=ref,pages=nums,reason='Check updated support')]
                return c.encode(dict(requests=requests if self.steps<=4 else [],reason='Review')),dict(totalTokens=25)
            if task=='reading' and next(iter(p['pages'].values()))['physical']==2:
                h,=p['pages']
                unit=dict(page=h,lines=[1],original='3',english='3',status='clear',cells=[],requires=[])
                flag=dict(page=h,lines=[1],scope=scope,aspect='status',reason='Status requires clarification')
                return c.encode(dict(units=[unit],limitations=[flag],reason='Qualified')),dict(totalTokens=25)
            raw,usage=super().__call__(p,*args)
            if 'restrictions' in p:
                raw=c.encode(dict(json.loads(raw),unaffected=list(p['restrictions']),reason='Only the printed counts'))
            return raw,usage
    script=NewEvidence()
    rev=coordinator.run(root,job,simulation=script)
    assert rev,ledger.status(root,job)
    with ledger.db(root) as db:
        layer=ledger.validate_revision(db,rev,c.CONTRACT)
        assert len(layer['objects'])==2
        assert sum(x['effect']=='withdrawal' for x in layer['changes'])==count-1
        assert script.calls.count(('research','author'))==script.calls.count(('research','blind'))==count
        assert any('already studied' in r.get('diagnostic','') for r in layer['requests'])
        assert all(bool(v.get('qualification_reviews'))==(scope=='document') for v in layer['objects'].values())


def test_stop_before_extra_discovery_includes_both_writers(tmp_path):
    root=tmp_path/'case'
    job=native_case(root,{})
    class Limit(Native):
        def __call__(self,p,*args):
            raw,usage=super().__call__(p,*args)
            if self.calls[-1]==('research','blind'):
                state=ledger.status(root,job)
                usage['totalTokens']=state['scope']['limits']['tokens']-state['tokens']-45000
            return raw,usage
    script=Limit(more=True)
    rev=coordinator.run(root,job,simulation=script)
    assert rev,ledger.status(root,job)
    with ledger.db(root) as db:
        layer=ledger.validate_revision(db,rev,c.CONTRACT)
    assert 'reserve' in layer['stop'] and layer['verification']=='partial'
    assert script.steps==1 and script.calls[-2:]==[('editorial','author'),('editorial','blind')]
    assert any(x['kind']=='answer' for x in layer['objects'].values())


def test_resource_limits_do_not_mint_incomplete_reviews(tmp_path):
    for i,settings in enumerate([dict(image_views=1),dict(seconds=2100),dict(turns=5)]):
        root=tmp_path/str(i)
        job=native_case(root,settings)
        script=Native()
        assert coordinator.run(root,job,simulation=script) is None
        assert script.calls==[('discover','author')]
        with ledger.db(root) as db:
            assert not db.execute('select * from findings').fetchone()
            assert not db.execute('select * from revisions').fetchone()


class Fresh(Research):
    """The same fictional pages through the research coordinator's ordinary readers."""
    def __call__(self,p,images,*args):
        if p['task']!='reading':
            return super().__call__(p,images,*args)
        self.calls.append(('reading',p['role']))
        assert len(images)==2 and 'notebook' not in p
        rows=[]
        for index,group in enumerate(pages(),1):
            key=f'p{index}'
            assert len(group)==len(p['pages'][key]['lines'])
            for i,u in enumerate(group,1):
                rows.append(dict(page=key,lines=[i],original=u['original'],english=u['english'][0],
                                 requires=['p1:2'] if (index,i)==(2,2) else [],cells=[],status='clear'))
        return c.encode(dict(units=rows,limitations=[],reason='All visible lines')),dict(totalTokens=32)


def matched_paths(root,f):
    fresh=Fresh()
    baseline=ledger.plan(root,OBJECTIVE,'target',targets=['record'],investigation=True)
    revision=coordinator.run(root,baseline,simulation=fresh)
    reused=Research()
    job=plan(root,f)
    shared_rev=coordinator.run(root,job,simulation=reused)
    assert revision and shared_rev
    with ledger.db(root) as db:
        a,b=[ledger.validate_revision(db,r,c.CONTRACT) for r in (revision,shared_rev)]
    def assertions(layer):
        return sorted((x['kind'],x['subject'],x['value'],x['title'],
            sorted((u['physical'],u['english'],u['original']) for u in x['evidence']))
            for x in layer['objects'].values())
    assert assertions(a)==assertions(b) and len(b['objects'])==2
    assert a['verification']==b['verification']=='verified'
    assert [c for c in fresh.calls if c[0]!='reading']==reused.calls
    assert len(fresh.calls)==8 and len(reused.calls)==6
    return dict(fresh=fresh.calls,reused=reused.calls,same_claims_and_source_passages=True)


def test_same_facts_and_citations_without_repeat_reading(tmp_path):
    f,_=source(tmp_path)
    root=tmp_path/'case'
    enroll(root,f)
    consent(root,f)
    matched_paths(root,f)


@pytest.mark.parametrize('change',['withdraw_consent','withdraw_source','withdraw_native'])
def test_two_sources_withdraw_only_dependents(tmp_path,change):
    from municipal_research.fixtures.progressive import original
    f,_=source(tmp_path)
    root=tmp_path/'case'
    snap=enroll(root,f)
    raw=original([[('4','4')]],False)
    other=store.sha(raw)
    (root/(other+'.pdf')).write_bytes(raw)
    rights=dict(inspect=True,research=True,model=True)
    grant=dict(city=4100,uses=rights)
    path=root/'permissions.json'
    path.write_text(c.encode({**json.loads(path.read_bytes()),other:grant}))
    snap['objects']['other']=dict(kind='source',sha=other,rights=rights,grant=c.digest(grant))
    ledger.observe(root,snap)
    file=consent(root,f)
    job=plan(root,f)
    class Mixed(Research):
        def __call__(self,p,*args):
            if p['task']=='discover' and not self.calls:
                self.calls.append(('discover','author'))
                return c.encode(dict(requests=[dict(kind='read',source_or_query=x['doc'],pages=[],
                                                     reason='Check both') for x in p['inventory']],
                                     reason='Different claims')),dict(totalTokens=21)
            if p['task']=='reading':
                assert len(args[0])==1 and len(p['pages'])==1
                return c.encode(dict(units=[dict(page='p1',lines=[1],original='4',english='4',
                                             status='clear',requires=[],cells=[])],limitations=[],
                                     reason='Independent second original')),dict(totalTokens=24)
            if p['task']=='research':
                raw,usage=super().__call__(p,*args)
                out=json.loads(raw)
                k,=[h for h,u in p['passages'].items() if u['english']=='4']
                out['findings'].append(dict(kind='fact',subject='Count',statement='4',cites=[k],dates=[],
                                            reason='Separate original'))
                return c.encode(out),usage
            if p['task']=='editorial':
                answers=[dict(question='מה נרשם?',answer='ההצעה נפסלה.' if x['subject']=='Vendor Y' else 'נרשמו 4',
                              claims=[k],reason='One claim') for k,x in p['knowledge'].items()]
                return c.encode(dict(answers=answers,reason='Two answers')),dict(totalTokens=32)
            return super().__call__(p,*args)
    rev=coordinator.run(root,job,simulation=Mixed())
    assert rev,ledger.status(root,job)
    assert len(shared.current_objects(root,rev)['objects'])==4
    if change=='withdraw_consent':
        file.unlink()
    else:
        snap['objects']['record' if change=='withdraw_source' else 'other']['withdrawn']=True
        ledger.observe(root,snap)
        if change=='withdraw_source':
            assert ledger.status(root,job)['state']=='invalidated'
            assert coordinator.run(root,job,simulation=lambda *a:pytest.fail('Redispatch')) is None
    with ledger.db(root) as db,pytest.raises(ValueError):
        ledger.validate_revision(db,rev,c.CONTRACT)
    view=shared.current_objects(root,rev)
    assert len(view['withdrawn'])==len(view['objects'])==2
    native=change=='withdraw_native'
    assert view['unavailable']==[other if native else f.sha]
    assert {x['subject'] for x in view['objects'].values()}=={'Vendor Y' if native else 'Count'}
    assert ('Count' if native else 'disqualified') not in c.encode(view)


def test_table_scope_and_unresolved_gaps(tmp_path):
    from test_agent_desk import unit
    rows=pages()
    rows[0]+=[unit('Code | Cost',form='header',english=['Code','Cost'],finance='table'),
              unit('V | -27',form='row',english=['V','-27'],finance='table')]
    rows[1].append(unit('Unknown',n=2,english=[],state='unreadable',reason='Independent margin',
                        impact=dict(kind='detached',links=[])))
    f,_=source(tmp_path,rows)
    root=tmp_path/'case'
    enroll(root,f)
    consent(root,f)
    status=ledger.status(root,plan(root,f))
    with ledger.db(root) as db:
        snap=ledger.current(db)
    packet=shared.live(root,snap,status['scope'],f.sha)
    projection=shared.project(packet,snap['objects']['record']['grant'],{1,2})
    units,needs,detail=projection[1]
    line,=[u for u in units.values() if u['cells']==['V','-27']]
    heading,=needs[line['id']]
    assert units[heading]['cells']==['Code','Cost'] and detail['complete']
    table=dict(scale=1,currency='Test',columns=['owner','paid'],rows=['r'],header='h',
               units='h',period='d',reason='Bound heading',basis='Recorded')
    bank=dict(r=line,h=units[heading],d=next(x for x in units.values() if x['shared']['iso']))
    assert next(investigation.table_rows(table,bank,needs))['money']['amount']=='-27'
    with pytest.raises(ValueError,match='checked table header'):
        list(investigation.table_rows(table,dict(bank,h=dict(bank['h'],shared=dict(passage='other'))),needs))
    assert not projection[2][2]['complete'] and projection[2][2]['held']
    assert [r['kind'] for r in projection[2][2]['uncertainty'].values()]==['detached']
    assert 'Unknown' not in c.encode(projection)
    row=next(u for u in packet['passages'] if u['form']=='ROW')
    row['original']='V | 27'
    withheld=shared.project(packet,snap['objects']['record']['grant'],{1,2})[1]
    assert withheld[2]['withheld'] and not any(u['cells']==['V','27'] for u in withheld[0].values())


@pytest.mark.parametrize('original,token,english',[
    ('A-2025-01-02','A-2025','A 2025-01-02'),
    ('A-25.12.2025','A-25.12.2025','A 25.12.2025'),
    ('A-2 ₪','A-2','A 2 NIS'),('A-2 GBP','A-2','A 2 GBP'),('A-2 ₹','A-2','A 2 ₹'),
    ('A-2','A-2','A 2 USD'),('A-2 and -8','A-2','A 2 and 8'),
    ('A-2/3','A-2','A 2/3'),('A-2.03','A-2','A 2.03')])
def test_joins_cannot_reinterpret_money_dates_or_signs(original,token,english):
    from test_agent_desk import unit
    assert not ar.readable(unit(original,english=[english],word_joins=[token]))
    row=dict(page='p1',lines=[1],original=original,english=english,cells=[],
             status=dict(word_joins=[token],reason='Candidate join'))
    with pytest.raises(ValueError):
        investigation.reading(row,{'p1':dict(lines=[[0,0,50,60]])})

