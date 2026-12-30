"""Private action register. All decisions and provider receipts are fictitious."""
from pathlib import Path
import sqlite3

import pytest

import agent_desk as d
import materiality as m
import record_register as registry
from test_record_review import example, record
import record_decisions as dc


def test_updated_verifier_is_for_one_unchanged_register_only(tmp_path):
    out=tmp_path.resolve()
    permit=out/"permit.json"
    data=out/"actions.sqlite3"
    data.write_bytes(b"original register")
    name=str(Path(m.__file__).resolve())
    old=dict(destination=str(out),code={name:"old","another":"unchanged"},inputs={"claim":5})
    d.save(permit,dict(plan=old))
    current=dict(old,code={**old["code"],name:"new"})
    m.check_plan(old,old,permit,False)
    with pytest.raises(ValueError):
        m.check_plan(old,current,permit,True)
    binding=m.verification_binding(old,current,permit)
    path=out/("verify-"+binding["current"]+".json")
    d.save(path,dict(owner_reference="test",binding=binding))
    m.check_plan(old,current,permit,True)
    with pytest.raises(ValueError):
        m.check_plan(old,current,permit,False)
    for changed in (dict(current,inputs={"claim":6}),dict(current,code={name:"new","another":"changed"})):
        with pytest.raises(ValueError):
            m.verification_binding(old,changed,permit)
    path.chmod(0o644)
    with pytest.raises(ValueError):
        m.check_plan(old,current,permit,True)
    path.chmod(0o600)
    data.write_bytes(b"changed register")
    with pytest.raises(ValueError):
        m.check_plan(old,current,permit,True)


def test_direct_source_requires_verified_replay(tmp_path,monkeypatch):
    import efficient_review
    out=tmp_path.resolve()
    d.save(out/"plan.json",dict(task="private_direct_review",destination=str(out)))
    def failed(path):
        assert path==out
        raise ValueError("Changed sealed evidence")
    monkeypatch.setattr(efficient_review,"verified",failed)
    with pytest.raises(ValueError,match="Changed sealed evidence"):
        m.load_source(dict(decisions=str(out)))


def rows(b):
    return [dict(item=n,key="test"+str(n),body="Board",subject="Project "+str(n),claim="Scope "+str(n),
                 evidence=[n+2],limits=["No completion observed"]) for n in (1,2)]

class Review:
    def __init__(self,b,fault=""):
        self.fault=fault
        self.jobs={}
        self.chain="test"
        self.source={"sha256":"original","review":{"dates":{"meeting":b["meeting"]}}}
        self.grant=dict(synthetic=True,consent="consent",
                        plan=dict(mode="private_actions",register=True,whole_document=False,inputs={}))
        self.doc=dict.fromkeys([x.split()[0] for x in d.store.SCHEMA.split("docs(")[1].split("UNIQUE")[0]
                               .strip().strip(",").split(",") if x.strip()])
        self.doc.update(key="test",city="example",doc="example",title="example",path="/example",
                        sha="original",manifest="report",stage="read",active=1)
    def dispatch(self,name,task,schema,check):
        assert name not in self.jobs
        values=[]
        for p in task["items"]:
            n=p["item"]
            if name=="resolve":
                assert n==2 and len(task["alternatives"])==1
                ok=self.fault=="resolve"
            else:
                assert "alternatives" not in task
                ok=n==1 or name=="assess"
            values.append(dict(item=n,decision="register" if ok else "hold",reason="Act established" if ok
                   else "Competing record can change the scope",limits=["No tally"],basis=[n+2]))
        a=dict(items=values)
        assert check(a,None)==[]
        self.jobs[name]=dict(answer=a,token=name,actor=name,chain=self.chain,record=dict(started=10,ended=12))
        return a,None

def reviewed(fault=""):
    b=example()
    r=Review(b,fault)
    proposals=rows(b)
    a=m.assess(r,b,proposals)
    return r,b,dict(meeting=b["meeting"],actions=a,source="original",checked=d.fingerprint(b),
                    proposals=proposals,chain=r.chain)

def test_resolution_by_materiality_only():
    r,b,result=reviewed()
    assert list(r.jobs)==["assess","independent","resolve"]
    a,c=result["actions"]
    assert a["status"]=="register" and a["adjudication"] is None
    assert c["status"]=="hold" and c["adjudication"]["decision"]=="hold"
    with pytest.raises(ValueError):
        registry.projection(r,b,result)
    assert reviewed("resolve")[2]["actions"][1]["status"]=="register"

def test_schema_projection_preserves_qualifications_and_withholds_whole_document():
    # Exercise serialization in memory only. The live entry point rejects fabricated selections.
    r,b,result=reviewed()
    r.grant["synthetic"]=False
    db=sqlite3.connect(":memory:")
    db.row_factory=sqlite3.Row
    try:
        revision=registry.populate(db,r,b,result)
        assert db.execute("select count(*) from records").fetchone()[0]==1
        assert db.execute("select stage from docs").fetchone()[0]=="hold"
        row,=d.transfer.outcomes(db,{"links":[]},r.doc,revision)
        assert row["outcome"] is None and "No tally" in row["limitations"]
        assert row["decision_day"]==b["meeting"] and len(row["proof"])==3
        db.execute("update records set body='Another actor'")
        assert d.transfer.admission(db,"test")!=revision
    finally:
        db.close()

@pytest.mark.parametrize("error",["grant","date","evidence","account","role","timestamp"])
def test_withdraw_on_material_change(error):
    r,b,result=reviewed()
    r.grant["synthetic"]=False
    first=result["actions"][0]
    if error=="grant":r.grant["plan"]["register"]=False
    if error=="date":b["meeting"]="2022-01-02"
    if error=="evidence":b["evidence"][first["evidence"][0]]["observation_only"]=True
    if error=="account":first["independent"]["decision"]="hold"
    if error=="role":first["independent"]["reason"]=""
    if error=="timestamp":r.source["review"]["dates"]["meeting"]="2020-04-05"
    with pytest.raises(ValueError):
        registry.projection(r,b,result)
