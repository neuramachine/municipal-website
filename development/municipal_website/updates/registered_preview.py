"""Local Website Updates proposal from live, privately reviewed Katzrin actions."""
import argparse
from collections import defaultdict
from functools import partial
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from inputs import CITY, REFRESH, check, digest, encode, read, ro, sha, live_epoch, read_attempts
import research_knowledge as knowledge
from municipal_research import registered_actions as actions, ledger
from municipal_research.permit import private

PORTS={"actions-before":(32286,32288),"actions-after":(32287,32289),
       "sources-before":(32290,32292),"sources-after":(32291,32293)}
FILES=("timeline.json","presentation.json","knowledge.sqlite3")


def placement(base,graph):
    """New, explicitly scoped topics only. Require editorial review of any existing match."""
    import copy
    patched=copy.deepcopy(base)
    grouped=defaultdict(list)
    for x in graph.values():
        grouped[x.get("issue_group",x["subject"])].append(x)
    placements={}
    titles={x["title"] for x in patched["issues"] if x["city"]==CITY}
    questions={q["title"] for q in patched["questions"]+patched["menu_questions"] if q.get("city")==CITY}
    for group,items in sorted(grouped.items()):
        issue="katzrin/research-"+group[:22]
        events=sorted((x for x in items if x["kind"]=="event_copy"),key=lambda x:(x["date"],x["id"]))
        members={x["subject"] for x in items}
        check(len(events)==len(members) and {e["subject"] for e in events}==members,"Missing event")
        for subject in members:
            question,=[x for x in items if x["kind"]=="answer" and x["subject"]==subject]
            check(question["title"] not in questions,"Repeated question")
            questions.add(question["title"])
            placements[subject]=issue
        topic,={x["title"] for x in items if x["kind"]=="alias" and x["subject"]==events[0]["subject"]}
        check(not any(x["title"] in titles for x in items if x["kind"]=="alias")
              and not any(x["id"]==issue
                      for x in patched["issues"]),"Existing topic requires an editorial target")
        titles.update(x["title"] for x in items if x["kind"]=="alias")
        stages=["research-"+event["id"][:22] for event in events]
        event=events[-1]
        patched["issues"].append(dict(id=issue,city=CITY,title=topic,seed=None,latest=stages[-1],
            status="תיעוד מהישיבה" if event["date_role"]=="meeting" else "תיעוד מהמסמך",
            place="",affected="",gap=event["limits"],why="",
            council_questions=[],history_stages=stages))
    return patched,placements


def case_ledger(root,write):
    file=private(root)/"research.sqlite3"
    if write and not file.exists():
        file.touch(mode=0o600,exist_ok=False)
    return private(file)


def citation(base,manifest,item):
    """A catalogue admission only supplies a PDF. The separate, source-bound
    research grant covers the reviewed passages in this private overlay."""
    h,doc=item["sha"],item["doc"]
    check(manifest["citations"].get(doc)==h and doc==knowledge.doc(h),"Different website citation")
    record=manifest.get("preview_admissions",{}).get(doc)
    if record:
        import admission
        admission.verify_selection(doc,record)
        check(record["sha"]==h and record["review"]==item["collection"]
              and record["permissions"]==admission.CAPABILITIES and item["rights"].get("publication") is False
              and ledger.permitted(item,"inspect","research","include","display","saved","index")
              and sum(item["rights"].get(k) is True for k in ("registered_actions","reviewed_document"))==1,
              "Independent private research grant required")
        admission.original(doc,h,record["url"])
        base["source_copies"].setdefault(h,doc)
        base["source_formats"].setdefault(doc,"application/pdf")
    check(base["source_copies"].get(h)==doc and base["source_formats"].get(doc)=="application/pdf",
          "Different website citation")


def load(root,parent,identity,briefs,*,write=False,expected_revision=None):
    check(parent.resolve()==parent and sha(parent/"release.json")==identity,"Parent changed")
    manifest=read(parent/"release.json")
    check(manifest.get("preview_only") and not manifest.get("synthetic") and
          not manifest.get("replay") and manifest["resident_scope_approved"] is False,
          "Expected an isolated parent")
    source=actions.review_base(root)
    paths=[source/name for name in briefs]
    check(all(path.parent==source for path in paths),"Invalid review name")
    case_ledger(root,write)
    snap,layer=actions.ingest(root,paths,identity,write=write,expected_revision=expected_revision)
    bank=snap["objects"]
    original=parent/"site/resident"
    for file in FILES[:2]:
        check(sha(original/file)==manifest["files"]["resident/"+file],"Changed resident data")
    base=read(original/"timeline.json")
    for item in bank.values():
        if item["kind"]=="source":
            citation(base,manifest,item)
    patched,placements=placement(base,layer["objects"])
    return patched,read(original/"presentation.json"),bank,layer,placements


def build(root,parent,briefs):
    import reader
    from compare import inspect
    inspect(parent)
    identity=sha(parent/"release.json")
    check(reader.access_guard(read(parent/"release.json"))(),"Withdrawn parent")
    record=root/"preview.json"
    if record.exists():
        check(read(private(record))["briefs"]==briefs,"Use a new case for another proposal")
        return verify(root,parent,identity)[0]
    base,presentation,bank,layer,placements=load(root,parent,identity,briefs,write=True)
    parity=read(parent/"site/resident/packing-parity.json")["approved_citation_versions"]
    versions={knowledge.doc(h):(r["document_id"],r["sha256"]) for h,r in parity.items()}
    revision=digest(layer)
    with TemporaryDirectory(dir=root) as tmp:
        folder=Path(tmp)
        settings=knowledge.prepare(folder,base,presentation,layer["objects"],placements,bank,versions=versions,
                                   include_limits=True)
        check(not settings["held"] and len(settings["projected"])==2*len(briefs),"Incomplete proposal")
        hashes={f:sha(folder/f) for f in FILES}
        edition=digest([identity,revision,hashes])
        info=dict(edition=edition,parent=identity,release=str(parent),briefs=briefs,
                  revision=revision,files=hashes,private=True,publication=False,include_limits=True)
        if (root/edition).exists():
            check(all(sha(root/edition/f)==h for f,h in hashes.items()),"Existing edition mismatch")
        else:
            folder.rename(root/edition)
        with ledger.db(root,True) as c:
            c.execute("insert or ignore into editions values(?,?,?)",(edition,revision,encode(info)))
            check(c.execute("select files from editions where id=?",(edition,)).fetchone()[0]==encode(info),
                  "Conflicting edition")
    actions.brief.desk.save(record,info)
    return info


def verify(root,parent,identity):
    info=read(private(root/"preview.json"))
    check(info["private"] and info["publication"] is False and info["parent"]==identity
          and info["release"]==str(parent),"Wrong private proposal")
    base,presentation,bank,layer,placements=load(root,parent,identity,info["briefs"],
                                                expected_revision=info["revision"])
    edition=info["edition"]
    check(digest(layer)==info["revision"] and edition==digest([identity,info["revision"],info["files"]])
          and set(info["files"])==set(FILES),"Different research evidence")
    with ledger.db(root) as c:
        row=c.execute("select revision,files from editions where id=?",(edition,)).fetchone()
        check(row and tuple(row)==(info["revision"],encode(info)),"Unbound edition")
    folder=private(root/edition)
    for name,h in info["files"].items():
        check(sha(private(folder/name))==h,"Changed edition file")
    # Retain the exact rendering of earlier, sealed previews on readback.
    check("include_limits" not in info or info["include_limits"] is True,"Unknown answer format")
    timeline,projected,holds=knowledge.website(base,layer["objects"],placements,bank,
                                                include_limits=info.get("include_limits",False))
    check(not holds and timeline==read(folder/"timeline.json") and presentation==read(folder/"presentation.json"),
          "Proposal differs from reviewed changes")
    with ro(folder/"knowledge.sqlite3") as db:
        settings=json.loads(db.execute("select data from settings").fetchone()[0])
        check(db.execute("pragma quick_check").fetchone()[0]=="ok" and settings["projected"]==projected
              and settings["objects"]=={k:x["revision"] for k,x in layer["objects"].items()
                                        if x["kind"] not in ("answer","event_copy","referral")},
              "Different research index")
    return info,bank,layer

def guard(root,parent,info):
    """Fail closed if the registered source, owner permission, evidence or preview changes."""
    watched={root/name for name in ("preview.json","permissions.json","research.sqlite3")}
    source=actions.review_base(root)
    if source!=root:
        watched.update((root/"review-case.json",source/"permissions.json"))
    watched.add(parent/"release.json")
    watched.update(parent/"site/resident"/name for name in FILES[:2])
    watched.update(Path(actions.__file__).parent.glob("*.py"))
    watched.update(root/info["edition"]/name for name in FILES)
    folders=set()
    databases=set()
    checks=[]
    def bind(inspect):
        for _ in read_attempts():
            try:
                value=inspect()
            except actions.brief.desk.scope.SourceCommit:
                continue
            checks.append((inspect,digest(value)))
            return value
        raise ValueError("Owner data changed during source verification")
    def track(paths):
        databases.update(Path(p) for p in paths.values() if isinstance(p,str) and p.endswith(".sqlite3"))
    def review(folder):
        folders.add(folder)
        plan=read(folder/"plan.json")
        watched.update(Path(file) for file in plan["code"])
        return plan
    for name in info["briefs"]:
        folder=source/name
        plan=review(folder)
        work=Path(plan["work"])
        watched.add(root/(plan["original"]+".pdf"))
        if plan["task"]==actions.document.TASK:
            args=plan["inputs"]
            track(args["paths"])
            record=bind(partial(actions.document.observed,args["paths"],args["doc"],plan["original"],plan))
            watched.add(Path(record["path"]))
            if extra:=args.get("supplement"):
                prior=Path(extra["path"])
                check(prior.parent==source and prior not in folders,"Invalid additional source")
                review(prior)
            while args.get("checked_case") or args.get("correction"):
                prior=Path(args.get("checked_case") or args["correction"]["path"])
                check(prior.parent==source and prior not in folders,"Invalid document dependency")
                args=review(prior)["inputs"]
            continue
        register=Path(plan["inputs"]["register"])
        folders.add(work)
        link=review(register)["inputs"]["source"]
        if "decisions" in link:
            link=review(Path(link["decisions"]))["inputs"]["source"]
        if "direct" in link:
            review(Path(link["direct"]))
        if "journal" in link or "review" in link:
            link=review(Path(link.get("journal") or link["review"]))["inputs"]
        if "prior" in link:
            folders.add(Path(link["prior"]))
            watched.add(Path(link["prior_permit"]))
        rec,doc,_=bind(partial(actions.brief.rr.current,work))
        watched.add(Path(doc["path"]))
        watched.add(actions.brief.rr.selection_journal(rec))
        track(rec["paths"])
    for folder in folders:
        watched.update(p for p in folder.rglob("*") if p.suffix in (".json",".sqlite3",".png"))
    def state(files):
        for p in sorted(files):
            s=p.stat()
            if p.is_symlink() or (p.suffix==".sqlite3" and any(
                    j.exists() and j.stat().st_size for j in (Path(str(p)+"-wal"),Path(str(p)+"-journal")))):
                raise ValueError("Changed evidence")
            yield (s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    from threading import Lock
    lock=Lock()
    original=list(state(watched))
    epoch=None
    def allowed():
        nonlocal epoch
        try:
            with lock:
                if original!=list(state(watched)):
                    return False
                for _ in read_attempts():
                    fresh=live_epoch(sorted(databases))
                    if fresh==epoch:
                        return True
                    # All static inputs to the full replay are pinned above. Re-read
                    # the live sources (including aliases, rights and reviews) only.
                    try:
                        changed=any(digest(inspect())!=bound for inspect,bound in checks)
                    except actions.brief.desk.scope.SourceCommit:
                        continue
                    if changed or original!=list(state(watched)):
                        return False
                    if fresh==live_epoch(sorted(databases)):
                        epoch=fresh
                        return True
                return False
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error):
            return False
    return allowed


def open_pair(root,parent,identity,name):
    if name in ("actions-before","sources-before"):
        return None,lambda:True
    check(name in ("actions-after","sources-after"),"Unknown private Reader")
    info,_,_=verify(root,parent,identity)
    active=guard(root,parent,info)
    timeline=(root/info["edition"]/"timeline.json").read_bytes()
    from hashlib import sha256
    check(sha256(timeline).hexdigest()==info["files"]["timeline.json"] and active(),"Changed timeline")
    return dict(timeline=timeline,edition=info["edition"]),active


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["build","verify",*PORTS])
    parser.add_argument("root",type=Path)
    parser.add_argument("parent",type=Path)
    parser.add_argument("briefs",nargs="*")
    args=parser.parse_args()
    root,parent=args.root.resolve(),args.parent.resolve()
    if args.action=="build":
        print(encode(build(root,parent,args.briefs)))
    elif args.action=="verify":
        print(encode(verify(root,parent,sha(parent/"release.json"))[0]))
    else:
        import reader
        reader.serve(parent,args.action,read(private(root/"preview.json"))["parent"],registered_case=root)
