"""Supervised Hebrew source and action review with inert originals and model receipts."""
import json
import pytest
import agent_review as ar
import native_actions as he
import record_decisions as dc
from batch_candidate import archive_locations as locations

DATE='2024-09-23'
SOURCE=dict(kind='original',meeting=DATE,date_lines=[1],pages=[1,2],
            unreliable_lines=[],reason='תאריך הישיבה בכותרת',limits=[])
ACTION=dict(subject='הסעה לגן',authority='ועדת התחבורה',act='הוחלט לשנות את התחנה',
            stage='authorization',kind='approved',evidence=[2,3],reason='החלטה והסתייגות',limits=[])
ACCOUNT=dict(source=SOURCE,actions=[ACTION],coverage='שני העמודים',unresolved=[])
VIEWS={'P1':dict(page=1,render='a'),'P2':dict(page=2,render='b')}
TEXT={'1':'1 ועדת התחבורה 23.9.24\n2 הוחלט לשנות את התחנה','2':'3 בכפוף למימון'}
LOC={i:dict(page=p,line=n,start=i-1,end=i,text=s)for i,p,n,s in [
    (1,1,1,'ועדת התחבורה 23.9.24'),(2,1,2,'הוחלט לשנות את התחנה'),(3,2,1,'בכפוף למימון')]}

def rule(**kw):
    row=dict(first=[1],second=[1],choose='first',uncertainty='שנת הביצוע אינה ידועה',corrections=[],reason='פרוטוקול')
    return dict(source=SOURCE,groups=[row|kw])

class Reader:
    def __init__(self,*responses):
        self.calls=[]
        self.responses=iter(responses)
        self.source=dict(review=dict(dates=dict(meeting=DATE)))
    def dispatch(self,stage,payload,schema,check):
        assert check is None  # No null response or patch-only shortcut.
        self.calls.append((stage,payload))
        answer=ar.submission(json.dumps(next(self.responses),ensure_ascii=False),schema)
        return answer,VIEWS

def test_no_repeated_translation_or_resolution_for_identical_readings():
    reader=Reader(ACCOUNT,ACCOUNT)
    book,rows=he.investigate(reader,TEXT,LOC)
    assert len(reader.calls)==2 and reader.calls[0][1]==reader.calls[1][1]
    assert reader.calls[0][1]==dict(numbered_lines_by_physical_page=TEXT)
    assert len(rows['private'])==1 and not rows['admitted']
    act,=rows['private'].values()
    assert act['evidence_ids']==['1.1','1.2','2.1']
    assert book['language']=='he'
    assert all('english' not in p for p in act['proof'])
    assert act['proof'][-1]['quote']=='בכפוף למימון'

def test_native_handoff_binds_lines_even_when_an_ocr_or_stale_file_is_supplied(monkeypatch):
    d=locations.navigation.Document('a',2,{1:'\n דף\n',2:'החלטה\n'})
    monkeypatch.setattr(locations,'project',lambda r,d:dict(index=r))
    text,keys=locations.source_lines('current',d)
    assert text=={'1':'1 דף','2':'2 החלטה'} and keys[1]['line']==2 and keys[2]['page']==2
    with pytest.raises(ValueError):
        locations.source_lines('legacy',d)
    d.ocr=frozenset([2])
    with pytest.raises(ValueError):
        locations.source_lines('current',d)

def test_independent_revising_ruling_can_preserve_a_narrower_finding():
    corrected=dict(ACTION,act='שינוי התחנה אושר בכפוף למימון',limits=['אין אישור תקציבי'])
    reader=Reader(ACCOUNT,dict(ACCOUNT,actions=[corrected]),rule(choose='revise',corrections=[corrected]))
    book,rows=he.investigate(reader,TEXT,LOC)
    assert len(reader.calls)==3
    act,=rows['private'].values()
    assert act['summary']==corrected['act'] and set(act['limits'])=={'שנת הביצוע אינה ידועה','אין אישור תקציבי'}
    assert rows['accounts'][0]==ACCOUNT and not rows['held']
    assert dc.closure(book,[3])==['1.1','2.1']

def test_reviewer_cannot_supply_missing_independence():
    reader=Reader(ACCOUNT,dict(ACCOUNT,actions=[]),rule(choose='revise',second=[],corrections=[ACTION]))
    book,result=he.investigate(reader,TEXT,LOC)
    assert result['held'] and not result['private']

def test_bad_reference_is_local_and_cannot_damage_an_unrelated_finding():
    a=dict(ACCOUNT,actions=[dict(ACTION,evidence=[90]),ACTION])
    book,result=he.investigate(Reader(a,a),TEXT,LOC)
    assert len(result['private'])==1 and len(result['held'])==1

def test_different_image_is_not_an_independent_confirmation():
    class Swapped(Reader):
        def dispatch(self,*args):
            a,v=super().dispatch(*args)
            return a,(v if len(self.calls)==1 else dict(v,P1=dict(page=1,render='changed')))
    with pytest.raises(ValueError):
        he.investigate(Swapped(ACCOUNT,ACCOUNT),TEXT,LOC)

@pytest.mark.parametrize('field,value',[('kind','other'),('meeting','2024-09-22'),
                                         ('unreliable_lines',[2])])
def test_source_caveats_keep_affected_findings_private_and_held(field,value):
    a=dict(ACCOUNT,source=SOURCE|{field:value})
    book,result=he.investigate(Reader(a,a),TEXT,LOC)
    assert result['held'] and not result['private']

def test_unchanged_date_roles_do_not_admit_an_unread_original():
    with pytest.raises(ValueError):
        he.check_source(dict(SOURCE,pages=[1]),LOC,2)
    with pytest.raises(ValueError):
        he.check_source(dict(SOURCE,date_lines=[7]),LOC,2)

def test_request_keeps_literal_hebrew_and_omits_review_hints():
    packet=he.Native.make_request(None,'read',TEXT,he.READING,VIEWS)
    assert packet['input']==TEXT and packet['pages']==VIEWS
    assert 'English' not in packet['instructions'] and 'without translation' in packet['instructions']


def test_independent_materiality_has_original_hebrew_only():
    import materiality as m
    book,result=he.investigate(Reader(ACCOUNT,ACCOUNT),TEXT,LOC)
    rows=m.candidates(book,result)
    packet=m.packet(book,rows)
    assert [p['text']for p in packet['passages']]==[v['text']for v in LOC.values()]
    class Audit:
        def dispatch(self,role,payload,schema,check):
            assert payload==packet and check is None
            return dict(items=[dict(item=1,decision='register',basis=[2,3],reason='בדיקה',limits=[])]),None
    accepted,=m.assess(Audit(),book,rows)
    assert accepted['status']=='register' and accepted['evidence']==['1.1','1.2','2.1']


def test_brief_does_not_require_translating_a_native_decision():
    from test_registered_brief import Script,example
    import registered_brief as briefs
    data=example()
    data['verification']=dict(hebrew='proof')
    data['decisions'][0]['proof']=[dict(page=2,id='p',original='אושר סקר',hebrew_quote='אושר סקר')]
    reader=Script()
    output=briefs.investigate(reader,data,'מה הוחלט?')
    assert output['status']=='supported' and reader.calls[1][1]['language']=='he'
    assert reader.calls[1][1]['checked'][0]['text']=='אושר סקר'
    data['decisions'][0]['proof'][0]['english_quote']='mixed'
    with pytest.raises(ValueError):
        briefs.investigate(reader,data,'בדיקה')
