"""One new, explicitly authorized investigation of a pinned failed case. Never a Desk selection.

This path owns no register database, grant, release, sync, seal, recovery, export or knowledge writer.
"""
import argparse
from contextlib import closing
import fcntl
import json
from pathlib import Path

import agent_desk as desk
import desk_scope as scope
import render
import store
from desk_scope import fingerprint
from store import digest, dump, require

# Eligibility is a closed list of owner-named histories, not a document classification rule.
# Expected decisions, prior translations and evaluator files are never research inputs.
BASE = store.ROOT / "runs"
PRIOR4 = "8a367b5b77b315e8a7c04d10dd1f7d769da1f95d10c67f3eab5b44720fac74aa"
PRIOR6 = "24e72be5c1797fd6e5a0ffd639c069ad86b373ff648da71e6b2ee5e60ba60904"
PRIOR8 = "661008e1c1eadce3c5715998b0d77642e95ca033ad301b35434cb5eaa5b46000"
PRIOR91 = "074b6b3e1648f06b78e93fa44327af4eb4330086f51c169b05878410aabc5791"
PRIOR11 = "20744175af7fb7daa1a2b5ab7ebe8972c888be5b8f8ad1b3de37b06197a3a022"
PRIOR12 = "6a1ce533b9a9aab1a7cae91fe4660becb9f0a11179a0142d1564212a7db3a75c"
PRIOR14 = "a55a8826ff8dbef73390d9036567f0546408a1b4b98925680f3b0f36dd030e87"
PRIOR16 = "cee0ae12e4ba35ef2516ff7618479a59d7491f513d6c41a6ab30c6bd2f0c2dc6"
ALLOWED = {
    "D3": ("decision-5c4-qualification/D3",33696,
           "60f7f646cfba4ec29f5bf78b39fdb3863532066060475c212e680bfbbe7c316d",
           "7643748072ebcf32731813e66522b40b312413a0ba0e247f00b6ba4e9dcf418f",PRIOR4),
    "D5": ("decision-5c4-qualification/D5",33666,
           "a9f2fc6ce568cc09369fd1c49923df645c1813e0ca35f1063d9c47f674cfb159",
           "4d1fb7530423c843578d34094404bd66c67570aece36e5d8f5c4e83332503f6e",PRIOR4),
    "33663": ("decision-5c6-qualification/proceeding",33663,
           "1aa10b03e4e2dfef9e400d9d99dcc297647f846a8b8391d3a36498ff538f6fdb",
           "c675c9408b2a5c71eeeeb649d89e33abc1323be2aa3dcfb6c2d22b84925b3a1f",PRIOR6),
}


def prior_state(db, case, history, document):
    key = document["key"]
    require(history["key"]==key and history["invalid"] is None and history["previous"] is None
            and history["grant"] and history["grant"]["binding"]==history["binding"]
            and history["grant"]["approval"].strip() and not history["links"] and document["active"]
            and not document["meeting"] and not document["summary"] and not scope.busy(db)
            and not db.execute("select 1 from records").fetchone()
            and not db.execute("select 1 from meta where name='register_seal'").fetchone()
            and not db.execute("select 1 from verdicts where phase not in ('source','page')").fetchone(),
            "Prior admission, competing history, incomplete identity or pending work")
    jobs = list(db.execute("select * from jobs order by rowid"))
    attempts = list(db.execute("select * from attempts order by seq"))
    steps = list(db.execute("select * from batch_steps where token is not null order by id"))
    kinds = ["read","check_read","resolve_read"]+(["extract"] if case=="D3" else [])
    failed = case!="D5"
    state = "failed" if failed else "done"
    require([j["stage"] for j in jobs]==kinds and [j["stage"] for j in steps]==kinds
            and [s["state"] for s in steps]==["done"]*(len(kinds)-1)+[state]
            and [r[0] for r in db.execute("select state from batch_runs")]==["failed" if failed else "review"]
            and [tuple(r) for r in db.execute("select key,state,outcomes from batch_files")]==[
                (key,"failed" if failed else "attention",0)]
            and len(attempts)==len(jobs)-(case=="D3"), "Different prior attempt sequence")
    receipts = set()
    for i,(j,s) in enumerate(zip(jobs,steps)):
        rid = json.loads(s["receipt"])["id"]
        require(s["provider"]=="codex" and rid and rid not in receipts and s["ended"] and not s["charge"]
                and s["input"] and s["output"] and j["key"]==key and s["token"]==j["token"],
                "Ambiguous prior provider receipt")
        receipts.add(rid)
        if failed and j==jobs[-1]:
            require(j["state"]=="released" and j["response"] is None, "Previous claim still open")
        else:
            require(j["state"]=="accepted" and j["response"]==attempts[i]["raw"] and not attempts[i]["error"],
                    "Incomplete prior review")
        if i<len(attempts):
            require(attempts[i]["token"]==j["token"], "Wrong prior response")
    events = [r[0] for r in db.execute("select event from events order by seq")]
    pages = [r[0] for r in db.execute("select page from readings order by page")]
    blocks = [tuple(r) for r in db.execute("select category,page from issues where blocking and closed is null order by page")]
    if case=="D3":
        require(document["stage"]=="extract" and pages==[1,2] and document["kind"]=="original"
                and not blocks and events[-1]=="Released" and "Submission rejected" not in events
                and "Fact outside selected operative evidence" in steps[-1]["note"], "Wrong assembly failure")
    elif case=="D5":
        require(document["stage"]=="hold" and document["kind"] is None and pages==[3,4] and
                blocks==[("Translation",1),("Translation",2)] and events[-1]=="On hold","Wrong translation hold")
    else:
        require(case=="33663" and document["stage"]=="resolve_read" and not pages
                and events[-2:]==["Submission rejected","Released"] and
                attempts[-1]["error"]=="Provide the full source and independently checked English pages when eligibility differs",
                "Wrong eligibility rejection")
    return jobs


def inspect(case, *, fixture=None):
    """Check only a pinned predecessor with immutable reads. No recovery or authorization side effects."""
    require(case in ALLOWED,"Diagnostic case not permitted")
    relative,item,source,ledger,index = ALLOWED[case]
    parent = BASE/relative
    if fixture is not None:
        parent,item,source,ledger,index = fixture
        require(not parent.is_relative_to(store.ROOT) and source not in {x[2] for x in ALLOWED.values()},
                "Synthetic test root required")
    path = parent/"desk.sqlite3"
    require(path.resolve(strict=True)==path and not (parent/"exports").exists() and digest(path)==ledger,
            "Changed prior ledger")
    before = scope.stamp(path)
    with closing(scope.readonly(path)) as db:
        require(db.execute("pragma quick_check").fetchone()[0]=="ok"
                and not db.execute("pragma foreign_key_check").fetchone(), "Broken prior history")
        old,d = scope.selected(db)
        selected = old["selected"]["source"]
        require(old["synthetic"] is (fixture is not None) and d["sha"]==source
                and selected["review"]["item"]==item and d["city"]=="authority-4100"
                and (parent/".single-source").read_text()==old["binding"], "Wrong historical selection")
        log = scope.selection_log(old["paths"],old["key"])
        require(not log.is_symlink() and [json.loads(s) for s in log.read_text().splitlines()]==[
            [str(parent),old["binding"]]], "Different selection history")
        jobs = prior_state(db,case,old,d)
        results = parent.parent/"results.json"
        require(digest(results)==index,"Changed qualification index")
        manifest = desk.read(results)["files"]
        for job in jobs:
            folder = parent/"packets"/job["token"]
            for name in ("request.json","provider.txt","reply.json"):
                f = folder/name
                if case=="D3" and job==jobs[-1] and name=="reply.json":
                    require(not f.exists(),"Unexpected D3 submission")
                    continue
                require(f.resolve(strict=True)==f and digest(f)==manifest[str(f.relative_to(parent.parent))]["sha256"],
                        "Damaged parent evidence")
        paths = dict(old["paths"],research=True)
        live = scope.observe(paths,"4100",d["doc"],source,verify_bytes=True)
        require(live["source"]==dict(selected,contract=scope.research_contract()) and
                not live["source"]["reason"] and live["path"]==d["path"] and
                live["aliases"]==old["selected"]["aliases"] and live["urls"]==old["selected"]["urls"],
                "Source or permissions changed since predecessor")
        require(scope.stamp(path)==before,"Parent changed during inspection")
    doc = dict(path=live["path"],format="pdf",sha=source,manifest=None)
    proof = dict(case=case,ledger=ledger,selection=digest(log),binding=old["binding"],index=index)
    diagnostics = (parent.parent.parent if fixture else BASE)/"decision-diagnostics"
    root = diagnostics/source
    if case=="33663":
        # One fixed follow-up slot. No automatic numbering or retries on code changes.
        if fixture is None:
            history=(("5c8",PRIOR8,"failed"),("5c9-1",PRIOR91,"failed"),("5c11",PRIOR11,"failed"),
                     ("5c12",PRIOR12,"held"),("5c14",PRIOR14,"held"),("5c16",PRIOR16,"held"))
            for phase,expected,status in history:
                slot={"5c8":"","5c16":"after-5c15"}.get(phase,phase)
                previous = diagnostics/slot/source
                seal = BASE/f"decision-{phase}-genuine"/"freeze.json"
                require(digest(seal)==expected,"Changed prior diagnostic seal")
                frozen = desk.read(seal)
                require(frozen["diagnostic_root"]==str(previous) and frozen["candidate"]["source"]==source
                        and frozen["status"]==status and previous.resolve(strict=True)==previous and
                        {str(p.relative_to(previous)):digest(p) for p in previous.rglob("*") if p.is_file()}
                        ==frozen["files"],"Changed prior diagnostic evidence")
            proof["previous_diagnostics"] = [seal for _,seal,_ in history]
        root = diagnostics/"after-5c17"/source
    require(root.resolve()==root, "Unexpected diagnostic destination")
    return desk.plan(live["source"],root,"diagnostic",proof),doc,live["source"]


def run(case, permit, *, simulate=None, fixture=None):
    require((fixture is None)==(simulate is None), "Simulation is confined to test sources")
    plan,doc,source = inspect(case,fixture=fixture)
    work = Path(plan["destination"])
    consent = desk.approval(permit,plan)
    grant = dict(plan=plan,consent=consent,synthetic=fixture is not None)
    def guard():
        require(desk.approval(permit,plan)==consent and inspect(case,fixture=fixture)==(plan,doc,source),
                "Diagnostic authority or source changed")
        require(not any((work/p).exists() for p in (".single-source","desk.sqlite3","exports")),
                "No Desk workspace allowed in diagnostics")
    require(work.resolve()==work, "Unexpected diagnostic destination")
    if not work.exists():
        work.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        work.mkdir(mode=0o700)
        desk.save(work/"diagnostic.json",grant)
    require(desk.read(work/"diagnostic.json")==grant, "Different diagnostic attempt")
    with (work/"diagnostic.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_NB|fcntl.LOCK_EX)
        guard()
        render.render(doc,work)
        (work/"research").mkdir(mode=0o700,exist_ok=True)
        worker = desk.Desk(work,doc,source,grant,guard,simulate)
        result = worker.investigate()
        guard()
        # Reviewers receive these private candidates only after the research context is closed.
        # Preserve both proposed inventories, including rejected proposals. Only
        # the original items field participates in strict whole-decision scoring.
        research = {stage:worker.jobs[stage]["answer"] for stage in ("extract","check_extract")
                    if stage in worker.jobs}
        grading = dict(case=case,source=doc["sha"],chain=result["chain"],mode="diagnostic",
                       admission_credit=False,export=False,meeting=result["meeting"],items=result["verified"],
                       research=research, private=result["private"],complete=result["complete"],
                       checked_input=desk.review.neutral(result["book"]) if research else None,
                       discrepancy=result["book"]["discrepancy"],
                       evidence=digest(work/"research"/"findings.json"))
        desk.freeze(work/"grading.json",grading,False)
        return grading


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case",choices=ALLOWED)
    cli.add_argument("--permit",type=Path)
    args = cli.parse_args()
    print(dump(run(args.case,args.permit) if args.permit else inspect(args.case)[0]))

