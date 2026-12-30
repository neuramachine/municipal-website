"""Offline checks for private selection, paired findings and re-anchoring."""
import pytest
import automatic_actions as aa
import action_citations as citations
import materiality
import native_actions
from test_native_actions import ACCOUNT,ACTION,SOURCE,LOC,DATE,VIEWS,Reader,rule


def broken(**changes):
    discussion=dict(LOC)
    discussion[4]=dict(page=2,line=2,start=5,end=6,text='דובר נוסף')
    answer=dict(ACCOUNT,actions=[dict(ACTION,evidence=[2,3,4])])
    vote=rule(**changes)
    vote['source']=dict(SOURCE,unreliable_lines=[4])
    book,findings=native_actions.compare([answer,answer],vote,discussion,DATE,VIEWS)
    assert not findings['private'] and findings['held']
    return book,dict(findings,chain='seal')


def opinion(text='אישור בכפוף למימון',decision='register',lines=None):
    return dict(items=[dict(item=1,decision=decision,basis=lines or [1,2,3],reason='יש מקור',limits=[],
                            wording=dict(body='ועדה',subject='תחנה',claim=text))])


def resolve(side):
    return dict(items=[dict(item=1,select=side,basis=[1,2,3],reason='שני העמודים',limits=[])])


def test_paired_conflict_gets_independent_review_without_observations():
    book,result=broken()
    rows=citations.pending(book,result)
    assert rows[0]['excluded']==[4] and rows[0]['evidence']==[]
    r=Reader(opinion(),opinion())
    proposals,actions=citations.assess(r,book,rows)
    assert len(r.calls)==2 and r.calls[0][1]==r.calls[1][1]
    assert [s['at'] for s in r.calls[0][1]['passages']]==[1,2,3]
    assert actions[0]['evidence']==['1.1','1.2','2.1'] and actions[0]['status']=='register'
    assert proposals[0]['claim']=='אישור בכפוף למימון' and not result['private']


def test_withhold_or_one_account_is_never_repaired():
    book,result=broken(choose='withhold')
    assert citations.pending(book,result)==[]
    book,result=broken()
    result['held'][0]['review']['second']=[]
    assert citations.pending(book,result)==[]


def test_one_review_for_plain_and_disputed_citations_in_the_same_minutes():
    lines={**LOC,4:dict(page=2,line=2,start=5,end=6,text='אושר לוח הזמנים'),
           5:dict(page=2,line=3,start=7,end=8,text='לא ברור')}
    timetable=dict(ACTION,subject='לוח נסיעות',act='אושר לוח הזמנים',evidence=[4,5])
    answer=dict(ACCOUNT,actions=[ACTION,timetable])
    vote=rule()
    vote['source']=dict(SOURCE,unreliable_lines=[5])
    vote['groups'].extend(rule(first=[2],second=[2])['groups'])
    book,result=native_actions.compare([answer,answer],vote,lines,DATE,VIEWS)
    result['chain']='mixed'
    inputs=dict(decisions='saved',citation_review='include')
    rows=materiality.proposals_for(inputs,book,result)
    assert [v['item'] for v in rows]==[1,2] and rows[1]['excluded']==[5]
    first=opinion()
    second=dict(opinion('אושר לוח הזמנים',lines=[1,4])['items'][0],item=2)
    second['wording']['subject']='לוח נסיעות'
    first['items'].append(second)
    reader=Reader(first,first)
    proposals,actions=citations.assess(reader,book,rows)
    assert len(reader.calls)==2 and reader.calls[0][1]==reader.calls[1][1]
    assert [v['at'] for v in reader.calls[0][1]['passages']]==[1,2,3,4]
    assert [p['evidence'] for p in proposals]==[[1,2,3],[1,4]]
    assert [a['status'] for a in actions]==['register','register']
    assert materiality.proposals_for(dict(inputs,citation_review='pending'),book,result)==rows[1:]


def test_conflicting_wording_needs_original_based_choice():
    book,result=broken()
    rows=citations.pending(book,result)
    r=Reader(opinion('ללא תנאי'),opinion(),resolve('second'))
    proposals,actions=citations.assess(r,book,rows)
    assert proposals[0]['claim']=='אישור בכפוף למימון' and len(r.calls)==3
    assert actions[0]['adjudication']['select']=='second'
    hold=opinion(decision='hold')
    with pytest.raises(ValueError,match='adopt'):
        citations.assess(Reader(hold,opinion(),resolve('first')),book,rows)
    with pytest.raises(ValueError,match='unverified source'):
        citations.assess(Reader(opinion(lines=[4])),book,rows)


def test_action_scope_rejects_unsupported_expansion(tmp_path):
    desk=aa.desk
    s=dict(municipality=dict(code=4100),contract=aa.scope.research_contract(),sha256='a'*64,reason=None,pages=12)
    for mode in ('register','private_sol_medium'):
        with pytest.raises(ValueError,match='supervised'):
            desk.plan(s,tmp_path,mode)
    with pytest.raises(ValueError,match='private only'):
        desk.plan(s,tmp_path,'register',native=True)
    assert desk.plan(s,tmp_path,'private_sol_medium',native=True)['limits']['pages']==12
    assert desk.LIMITS['pages']==6
    with pytest.raises(ValueError,match='supervised'):
        desk.plan(dict(s,pages=17),tmp_path,'private_sol_medium',native=True)
    with pytest.raises(ValueError):
        aa.location('../another')


def test_repeat_never_requests_a_new_dispatch(tmp_path,monkeypatch):
    monkeypatch.setattr(aa,'ROOT',tmp_path.resolve())
    folder=aa.location('e'*64)
    folder.mkdir(mode=0o700)
    with pytest.raises(FileNotFoundError):
        aa.run(tmp_path,'e'*64,'owner')
    assert not list(folder.iterdir())


def test_no_eligibility_for_other_meetings_or_a_new_decision_from_a_hold():
    book,findings=broken()
    assert not citations.pending(dict(book,discrepancy=True),findings)
    assert not citations.pending(dict(book,kind='other'),findings)
    with pytest.raises(ValueError):
        materiality.proposals_for(dict(decisions='stored',citation_review='restart'),book,findings)
