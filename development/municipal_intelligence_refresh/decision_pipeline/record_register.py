"""Register supported actions privately without certifying complete minutes.

The queue and full-document register are never modified. This register uses the
Desk records schema and outcome serializer. Source access and both evidence
chains are live requirements on every read.
"""
from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import tempfile

import agent_desk as desk
import materiality
from desk_scope import fingerprint as fp
from store import dump, require, digest

FORMAT="decision-desk.reviewed-actions.v1"
DATABASE="actions.sqlite3"


def projection(review,book,findings):
    require(review.grant["plan"]["mode"]=="private_actions" and review.grant["plan"]["register"]
            and not review.grant["synthetic"] and not review.grant["plan"]["whole_document"]
            and review.source["sha256"]==findings["source"] and findings["checked"]==fp(book)
            and findings["chain"]==review.chain and book["kind"]=="original" and not book["discrepancy"]
            and findings["meeting"]==book["meeting"]==review.source["review"]["dates"]["meeting"],
            "Not an independently authorized action review")
    rows=[]
    for p,decision in zip(findings["proposals"],findings["actions"],strict=True):
        seq=p["item"]
        require(seq==decision["item"] and decision["key"]==p["key"],"Different decision")
        if decision["status"]!="register":
            continue
        a,b,arb=(decision[k] for k in ("initial","independent","adjudication"))
        require(all(v["item"]==seq and v["reason"].strip() for v in (a,b))
                and materiality.citations.different(a,b)==(arb is not None)
                and (arb or a)["decision"]=="register" and (arb or a)["item"]==seq,
                "Missing independent materiality decision")
        if 'wording' in a or 'wording' in b:
            chosen=arb or a
            require({k:p[k] for k in ('body','subject','claim')}==chosen['wording']
                    and (not arb or (arb['select'] in ('first','second') and
                            (a if arb['select']=='first' else b)['wording']==chosen['wording'])),
                    'Different reviewed action wording')
        ids=decision["evidence"]
        proof=[book["passages"][k] for k in ids]
        regions={k:book["evidence"][k]["evidence"] for k in ids}
        require(ids and all(not book["evidence"][k].get("observation_only") and regions[k] for k in ids)
                and len(set(ids))==len(ids),"Unbound register evidence")
        key=review.doc["key"]
        # Normalization is independent of factual admission. Retain suggestions only in the review.
        item=dict(title=p["subject"],summary=p["claim"],authority=p["body"],date_role="meeting",
                  action_date=None,type=None,scope=None,gaps=decision["limits"],ref=None,facts=[],topics=[],
                  proof=proof,regions=regions,source_claim=p["key"],evidence_ids=ids,
                  requirements={k:book["evidence"][k].get("requires",[]) for k in ids},
                  limitations={k:book["limited"][k] for k in ids if k in book["limited"]},
                  independent_review=decision)
        rows.append((f"{key}-{seq}",key,seq,None,item["title"],book["meeting"],item["authority"],
                     dump(item)," ".join([item["title"],item["summary"],item["authority"]]).casefold()))
    return rows


def populate(db,review,book,findings):
    rows=projection(review,book,findings)
    summary=dict(format=FORMAT,scope="individual actions",whole_document=False,
                 accepted=len(rows),held=len(findings["actions"])-len(rows),
                 missing=book["missing"],limited=book["limited"],dates=book["dates"],
                 source_limits=book["source"].get("limitation"),chain=review.chain)
    meeting=dict(date=book["meeting"],number=None)
    doc=dict(review.doc,stage="hold",kind="original",meeting=dump(meeting),summary=dump(summary))
    db.executescript(desk.store.SCHEMA)
    with db:
        fields=[r[1] for r in db.execute("pragma table_info(docs)")]
        db.execute("insert into docs values("+",".join("?" for _ in fields)+")",[doc[k] for k in fields])
        for stage,job in review.jobs.items():
            record=job["record"]
            db.execute("insert into jobs values(?,?,?,?,?,?,?,?,?,?)",
                (job["token"],doc["key"],stage,1,job["actor"],int(record["started"]),int(record["ended"]),
                 dump(dict(authorization=fp(review.grant),parent=review.grant["plan"]["inputs"],
                           chain=job["chain"])),"accepted",dump(job["answer"])))
        for v in findings["actions"]:
            token=review.jobs["resolve" if v["adjudication"] else "independent"]["token"]
            db.execute("insert into verdicts values(?,?,?,?,?,?,?)",
                       (doc["key"],"action",v["item"],token,v["result"],dump(v),
                        (v["adjudication"] or v["initial"])["reason"]))
        db.executemany("insert into records values(?,?,?,?,?,?,?,?,?)",rows)
        seal=desk.transfer.admission(db,doc["key"])
        db.execute("insert into meta values(?,?)",(FORMAT,dump(dict(seal=seal,consent=review.grant["consent"]))))
        desk.store.event(db,doc["key"],"Independent action registration",seal)
    return seal


def admit(out,review,book,findings):
    """Single local insert transaction followed by create-if-absent. No network or web publication."""
    review.guard()
    require(not review.replay,"Offline verification cannot admit")
    fd,name=tempfile.mkstemp(dir=out,prefix=".register-")
    os.close(fd)
    path=Path(name)
    try:
        with closing(sqlite3.connect(path)) as db:
            db.row_factory=sqlite3.Row
            db.execute("pragma foreign_keys=on")
            populate(db,review,book,findings)
            require(db.execute("pragma integrity_check").fetchone()[0]=="ok"
                    and not db.execute("pragma foreign_key_check").fetchone(),"Broken register")
        review.guard()
        os.link(path,out/DATABASE)
    finally:
        path.unlink(missing_ok=True)


def live(out):
    """Reconstruct every decision. A cached JSON export has no independent authority."""
    spec=desk.read(out/"plan.json")
    require(out==Path(spec["destination"]) and out.resolve()==out,"Different private register")
    review,book,findings=materiality.execute(spec,out/"permit.json",replay=True)
    file=out/DATABASE
    require(file.resolve(strict=True)==file and not file.stat().st_mode & 0o077,"Non-private register")
    with closing(sqlite3.connect(":memory:")) as truth,closing(desk.store.read_db(file)) as db:
        truth.row_factory=sqlite3.Row
        expected=populate(truth,review,book,findings)
        doc=review.doc
        db.execute("begin")
        require(db.execute("pragma quick_check").fetchone()[0]=="ok"
                and not db.execute("pragma foreign_key_check").fetchone()
                and db.execute("select count(*) from docs").fetchone()[0]==1
                and not db.execute("select 1 from jobs where state!='accepted'").fetchone()
                and db.execute("select value from meta where name=?",(FORMAT,)).fetchone()[0]
                ==dump(dict(seal=expected,consent=review.grant["consent"]))
                and desk.transfer.admission(db,doc["key"])==expected,"Different private register")
        for table in ("docs","records","jobs","verdicts","meta"):
            sql=f"select * from {table} order by rowid"
            require(db.execute(sql).fetchall()==truth.execute(sql).fetchall(),"Changed "+table)
        decisions=desk.transfer.outcomes(db,{"links":[]},doc,expected)
        for row in decisions:
            details=json.loads(db.execute("select data from records where id=?",(row["register_id"],)).fetchone()[0])
            row.update(evidence_ids=details["evidence_ids"],requirements=details["requirements"],
                       limitations_by_passage=details["limitations"],source_claim=details["source_claim"])
            for pid,quote in zip(row["evidence_ids"],row["proof"],strict=True):
                evidence=book["evidence"][pid]
                if book.get("language")=="he":
                    # The common legacy serializer names its single quotation field in English.
                    # Convert it at this private boundary before returning a register to any caller.
                    quote["hebrew_quote"]=quote.pop("english_quote")
                    require(quote["hebrew_quote"]==evidence["original"],"Different Hebrew quotation")
                quote.update(id=pid,original=evidence["original"])
        summary=json.loads(db.execute("select summary from docs").fetchone()[0])
    review.guard()
    return dict(format=FORMAT,private=True,synthetic=False,status="reviewed_actions",
                source=review.source,meeting=book["meeting"],coverage=summary,revision=expected,
                verification=dict(method="independent AI",human_review="not documented",
                                  materiality=review.chain,inputs=spec["inputs"],
                                  **({"hebrew":fp(book)} if book.get("language")=="he" else {"english":fp(book)})),
                permissions=dict(whole_document=False,publication=False,register=True),
                decisions=decisions)


def run(out):
    spec=desk.read(out/"plan.json")
    require(Path(spec["destination"])==out and not (out/DATABASE).exists(),"Repeated or moved register")
    review,book,findings=materiality.execute(spec,out/"permit.json")
    admit(out,review,book,findings)
    data=live(out)
    desk.save(out/"reviewed.json",data)
    return data


if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=["preview","run","verify"])
    cli.add_argument("destination",type=Path)
    cli.add_argument("--source",type=json.loads)
    args=cli.parse_args()
    path=args.destination.resolve()
    if args.action=="preview":
        spec=materiality.plan(args.source,path)
        path.mkdir(mode=0o700)
        desk.save(path/"plan.json",spec)
        print(dump(spec))
    else:
        result=run(path) if args.action=="run" else live(path)
        print(dump(dict(revision=result["revision"],meeting=result["meeting"],actions=len(result["decisions"]))))
