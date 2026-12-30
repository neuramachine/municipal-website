"""Private source projections. Real coordinators, fictional documents and scripted workers."""
from pathlib import Path
import sys
import pytest

import shared_evidence as views
from batch_candidate import review_evidence as review
from passage_request import select
import document_investigation as nav


def test_native_source_slice_keeps_cross_page_terms_and_excludes_unrelated_lines():
    passages={k:dict(page=n)for k,n in [('m',1),('terms',2),('vote',1),('other',2)]}
    book=dict(passages=passages,evidence={k:dict(observation_only=False)for k in passages})
    ruling=dict(first=[1],second=[1,2],choose='second')
    actions={'a':dict(evidence_ids=['m','vote'],limits=['ללא מועד'],adjudication=ruling),
             'b':dict(evidence_ids=['m','terms'],limits=['ללא מועד'],adjudication=ruling)}
    keys,groups,requests=views.native_selection(book,actions,requested_pages=[1])
    assert not keys and not groups and requests==[dict(action='request_checked_pages',pages=[2])]
    keys,groups,requests=views.native_selection(book,actions,passages=['vote'])
    assert set(keys)=={'m','terms','vote'} and not requests
    assert groups[0]['limits']==['ללא מועד']
    keys,_,requests=views.native_selection(book,actions,passages=['other'])
    assert not keys and requests[0]['action']=='independent_source_review'
    book['evidence']['terms']['observation_only']=True
    with pytest.raises(ValueError):
        views.native_selection(book,actions,passages=['vote'])

sys.path.insert(0, str(Path(__file__).resolve().parent / 'decision_pipeline'))
try:
    from test_shared_reading import source, consent, enroll, plan, coordinator, Research, local_only
    from test_agent_desk import setup, pages, offline, unit
finally:
    sys.path.pop(0)


def test_dependency_chain_or_gap():
    p = dict(row=3, title=1, header=2, extra=2)
    deps = dict(row=['header'], title=[], header=['title'], extra=[])
    assert select(p, deps, [], {}, requested_pages=[3]) == (
        [], [dict(page=3, action='request_checked_pages', pages=[1,2])])
    assert select(p, deps, [], {}, passages=['row']) == (['row','title','header'], [])
    for graph, held in [(deps,['title']), (dict(deps, title=['row']), []), (dict(deps, title=['lost']), [])]:
        result, gaps = select(p,graph,held,{},passages=['row'])
        assert not result and gaps == [dict(page=3, action='independent_source_review', regions=['row'])]
    with pytest.raises(ValueError):
        select(p,deps,[],{},passages=['missing'])


def test_private_reading_and_research_replay(tmp_path):
    f, script = source(tmp_path)
    info = views.collection(f.work)
    assert info['original'] == f.sha and not info['semantic_input']
    page = views.decision(f.work, requested_pages=[2])
    assert page['requests'][0]['pages'] == [1]
    assert 'disqualified' not in str(page)
    full = views.decision(f.work, requested_pages=[1,2])
    key = next(h['passage'] for h in full['handles'] if h['at'] == 4)
    section = views.decision(f.work, passages=[key])
    assert [p['at'] for p in section['checked_english']] == [2,4]
    assert not section['requests'] and not section['whole_document']
    assert 'private first note' not in str(section)
    assert script.calls == ['read','check_read']
    root = tmp_path/'case'
    enroll(root,f)
    release = consent(root,f)
    worker = Research()
    rev = coordinator.run(root, plan(root,f), simulation=worker)
    assert rev and not any(task == 'translate' for task,role in worker.calls)
    data = views.research(root,rev,f.sha,requested_pages=[1,2])
    k = next(x['id'] for x in data['checked_english'] if 'disqualified' in x['text'])
    fragment = views.research(root,rev,f.sha,passages=[k])
    assert len(fragment['checked_english']) == 2 and not fragment['publication']
    release.unlink()
    with pytest.raises(ValueError):
        views.research(root,rev,f.sha,passages=[k])
    f.patch(verified_document_type='reclassified')
    with pytest.raises(ValueError):
        views.collection(f.work)
    with pytest.raises(ValueError):
        views.decision(f.work,passages=[key])


def test_detached_gap_and_original_change(tmp_path):
    rows = pages()
    rows[1].append(unit('Unknown',n=2,english=[],state='unreadable',reason='Independent margin',
                        impact=dict(kind='detached',links=[])))
    f,_ = source(tmp_path,rows)
    page = views.decision(f.work,requested_pages=[1,2])
    assert page['checked_english'] and 'Unknown' not in str(page)
    assert page['requests'][0]['page'] == 2 and page['requests'][0]['regions']
    f.pdf.write_bytes(f.pdf.read_bytes()+b'changed')
    with pytest.raises(ValueError):
        views.collection(f.work)


def test_transcription_and_incomplete_date():
    doc = nav.Document('source',1,{1:'Heading 3/4'})
    ref = 't1:1-1'
    loc = doc.locate(1,1,1)
    obs = dict(printed='3/4',normalized='',function='meeting',refs=[ref],reason='No year')
    result = dict(label=dict(dates={}),catalogue_review=dict(investigation=nav.VERSION, source_index=doc.binding()),
                  readings={k:dict(rows=dict(date=dict(observations=[obs]))) for k in ('initial','independent')},
                  proof=dict(source_sha256='source',passages=[dict(loc,part=ref,transcription='original')],
                             history={ref:dict(status='verified',standalone=True,readers=['initial','independent'])},
                             accepted={ref:loc['text']}))
    view = review.project(result,doc)
    assert len(view['observations']) == 2 and not view['catalogue'] and not view['semantic_input']
    assert all(x['precision']=='unresolved' and x['status']=='provisional' for x in view['observations'])
    assert view['verified_originals'] == [ref]
    ocr = nav.Document('source',1,doc.text,ocr=[1])
    assert review.project(result,ocr)['index'] == 'incompatible'
    result['catalogue_review']['source_index'] = ocr.binding()
    assert not review.project(result,ocr)['verified_originals']
    result['catalogue_review']['source_index'] = doc.binding()
    result['proof']['history'][ref]['readers'].pop()
    assert not review.project(result,doc)['verified_originals']


def test_incomplete_date_survives_failed_semantic_gate(tmp_path):
    from test_agent_desk import Fake
    rows = pages()
    rows[1][0] = unit('Panel discussion 5/7',2, date_role='meeting',iso=None,state='unreadable',
                      english=[],reason='Only month and day visible')
    f = setup(tmp_path,rows)
    reply = views.desk.run(f.work,simulate=Fake(rows),reading_only=True)
    assert not reply['can_extract']
    gaps = views.desk.reading_gaps(f.work)
    assert not gaps['meeting_verified'] and not gaps['semantic_input']
    assert [(u['role'],u['original']) for u in gaps['observations']] == [
        ('meeting','Panel discussion 5/7'),('signature','Signature date blank')]*2
    assert 'english' not in str(gaps)
    with pytest.raises(ValueError,match='meeting checks'):
        views.decision(f.work,requested_pages=[1])


def test_one_checked_date_with_two_catalogue_roles():
    text = 'Panel minutes 01.02.2023'
    doc = nav.Document('source',1,{1:text})
    group = dict(kind='document',subject='Panel minutes',refs=['t1:1-1'],independent_refs=['t1:1-1'],
                 dates=[dict(printed='01.02.2023',value='2023-02-01')])
    result = dict(classification='verified',date_gate_passed=True,
                  catalogue_review=dict(investigation=nav.VERSION, source_index=doc.binding()),
                  information_dates=[group,dict(group,kind='event',subject='Panel')])
    u = dict(original=text,date_role='meeting',iso='2023-02-01')
    book = dict(can_extract=True,passages={'p':dict(page=1,quote=text)},evidence={'p':u})
    assert views.desk.match_dates(result,doc,book)['attached'] == [1,2]
    assert u['collection_date_roles'] == ['document','event'] and 'source_dates' not in u
    for patch in (dict(iso=None),dict(date_role='signature'),dict(iso='2023-01-02'),
                  dict(observation_only=True),dict(limitations=['uncertain'])):
        changed = dict(original=text, date_role='meeting', iso='2023-02-01')
        changed.update(patch)
        assert not views.desk.match_dates(result,doc,dict(book,evidence={'p':changed}))['attached']
        assert 'collection_date_roles' not in changed


def test_approved_locators_improve_long_preview_without_reviewer_content():
    text = 'a'*100+'\nAccount | Quarter | Amount\n'+'b'*100
    doc = nav.Document('source',1,{1:text})
    index = dict(investigation=nav.VERSION, source_index=doc.binding())
    row = dict(refs=['t1:2-2'], status='supported', reason='private assessment')
    result = dict(catalogue_review=index,readings={role:dict(rows=dict(title=row))
                                                  for role in ('initial','independent')})
    baseline = doc.navigation(chars=96)
    assert 'Quarter' not in baseline['1']
    preview = review.discovery(doc,result,chars=96)['1']
    assert 'Account | Quarter | Amount' in preview and 'private' not in preview and len(preview)<=96
    result['readings'].pop('independent')
    assert review.discovery(doc,result,chars=96) == baseline
    index['source_index']='stale'
    assert review.discovery(doc,result,chars=96) == baseline
