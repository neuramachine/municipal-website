"""Source-bound decision findings and common independent account reconciliation."""
from pathlib import Path

import agent_desk as desk
import agent_review as ar
import record_review as rr
from agent_review import TEXT, IDS, array, obj, options
from desk_scope import fingerprint as fp
from store import require

KINDS=tuple(k for k in ar.passages.OUTCOMES if k not in ("context","unresolved"))
ACTION=obj(subject=TEXT,authority=TEXT,act=TEXT,kind=options(*KINDS,"unclassified"),
           stage=options(*(k for k in ar.passages.SCOPES if k not in ("context","unresolved"))),
           evidence=IDS,reason=TEXT,limits=array(TEXT))
ACCOUNT=obj(actions=array(ACTION),unresolved=array(TEXT),coverage=TEXT)
MATCH=obj(first=IDS,second=IDS,**ar.RULING)
RULINGS=obj(groups=array(MATCH))

ANALYSE="""Reconstruct the proceedings independently. What, if anything, did this body actually decide
at this meeting? Review all pages, outcomes, adverse determinations and continuations. Base every
assertion only on supplied, checked English. The original images can verify names and challenge your
reading but cannot fill a gap. Inspect them yourself. Include a supported act even if consequences,
a later step or unrelated details are unknown. State the bounds. Never assume unanimity, signature,
implementation or authority. Report proposals, reports, other acts and unresolved matters separately.
Use the body's actual designation where available. Describe an unnamed body by function.
Give each independently identifiable disposition a clear subject and one narrow English act.
Keep joint decisions together if dividing them would misstate the vote. Preserve each distinct result
including any conditions, exceptions and individual reasons. In reason explain the strongest competing
reading. An act is not defined by its closest category. Use unclassified whenever the precise recorded
act has no fitting definition. Do not force a classification. Stage is the actual step reached.
In evidence list passage at numbers for the outcome and its full basis, including applicable headings,
scope and reasons. The common meeting date and required dependencies are linked automatically.
Do not cite observations or gaps. If a missing passage could change the outcome, record that matter in
unresolved. Record remaining qualifications in limits. No invented spellings, private details or dates.
Check coverage against the whole record. Use English and concise explanations."""
COMPARE="""Adjudicate only the substantive or representational differences between two anonymous accounts.
Review the original pages and the checked English. Only checked passages may substantiate a claim.
Group the actions by real-world effect. Use 1-based action indices in first and second, not passage
numbers. Account for every action once, including unmatched actions. A group may align a composite
with multiple parts only when each outcome and subject is independently supported. Mere overlap in
citations does not establish agreement. Assess parties, decision, scope, phase, governing conditions,
material reasons and contrary evidence. Choose one intact supported formulation, preserving all
essential parts. Never supply a missing conclusion. If one account is missing, a relevant gap remains,
or the evidence cannot settle a material conflict, choose withhold. Give a concise source-based reason
and uncertainty, empty string if none. Keep any remaining qualifications explicit. Do not assume
that unsupported later events qualify or negate a recorded decision."""


class DecisionReview(rr.Review):
    prompts=dict(rr.Review.prompts,decide=ANALYSE,independent=ANALYSE,compare=COMPARE)


def ordered(book,*,context=False):
    table,missing=ar.checked_inventory({p["page"]:p["english"] for p in book["pages"]})
    provisional=(context and book["kind"]=="uncertain" and book.get("issuer_review"))
    require(table==book["passages"] and missing==book["missing"] and
            (book["can_extract"] or provisional) and book["meeting"] and not book["discrepancy"],
            "Missing, changed or unverified English or meeting date")
    return dict(book,passages=table)


def closure(book,ids):
    keys=list(book["passages"])
    require(ids and len(ids)==len(set(ids)) and all(type(n) is int and 1<=n<=len(keys) for n in ids),
            "Use distinct, existing passage numbers")
    dates=[k for k,v in book["evidence"].items() if v["date_role"]=="meeting"
           and v["iso"]==book["meeting"] and not v.get("observation_only")]
    require(dates,"Missing meeting evidence")
    seen=set()
    def visit(k,ancestors):
        require(k in book["passages"] and k not in ancestors,"Missing or cyclic evidence")
        if k in seen:
            return
        info=book["evidence"][k]
        require(not info.get("observation_only"),"Observation only. Find checked evidence or withhold")
        for child in info.get("requires",[]):
            visit(child,ancestors|{k})
        seen.add(k)
    for k in [keys[i-1] for i in ids]+dates:
        visit(k,set())
    return [k for k in keys if k in seen]


def issues(account,book):
    found={}
    for i,act in enumerate(account["actions"],1):
        try:
            require(all(act[k].strip() for k in ("authority","subject","act","reason")),
                    "Missing body, subject, act or explanation")
            closure(book,act["evidence"])
        except ValueError as exc:
            found[i]=f"Action {i}: {exc}"
    return found


def reconcile(accounts,judgment,book):
    failures=[issues(r,book) for r in accounts]
    groups=judgment["groups"]
    private={}
    conflicts=[]
    used=[set(),set()]
    for number,g in enumerate(groups,1):
        positions=[g["first"],g["second"]]
        problems=[]
        require(any(positions) and g["reason"].strip(),"Missing decision comparison")
        for side,indices in enumerate(positions):
            for i in indices:
                require(1<=i<=len(accounts[side]["actions"]) and i not in used[side],
                        "Use each existing action index once, separately for each account")
                used[side].add(i)
                if i in failures[side]:
                    problems.append(f"Account {side+1} "+failures[side][i])
        if not all(positions):
            problems.append("Missing an independent account")
        corrected=g.get("corrections",[])
        if g["choose"]=="revise":
            require(book.get("language")=="he" and corrected,"Missing supported revision")
            problems.extend(issues(dict(actions=corrected),book).values())
        else:
            require(not corrected,"Supply a revision only with revise")
        if g["choose"]=="withhold" or problems:
            conflicts.append(dict(group=number,review=g,problems=problems))
            continue
        alternatives=[[r["actions"][i-1] for i in ids] for ids,r in zip(positions,accounts)]
        selected=corrected or alternatives[ar.choose(g,allow_limits=True)]
        limits=[s for group in alternatives for a in group for s in a["limits"] if s.strip()]
        if g["uncertainty"].strip():
            limits.append(g["uncertainty"])
        for act in selected:
            citations=closure(book,act["evidence"])
            key=fp([book["meeting"],act,citations])
            require(key not in private,"Duplicate reviewed claim")
            private[key]=dict(title=act["subject"],summary=act["act"],authority=act["authority"],
                type=None if act["kind"]=="unclassified" else act["kind"],scope=act["stage"],
                reason=act["reason"],meeting=book["meeting"],evidence_ids=citations,
                proof=[book["passages"][k] for k in citations],limits=list(dict.fromkeys(
                    limits+([s for s in act["limits"] if s.strip()] if corrected else []))),
                private_limits={k:book["limited"][k] for k in citations if k in book["limited"]},
                adjudication=g)
    for side,r in enumerate(accounts):
        require(len(used[side])==len(r["actions"]),f"Unaccounted actions for account {side+1}")
    return dict(private=private,accounts=accounts,review=judgment,held=conflicts,admitted=False)


def decide(review,book,*,context=False):
    book=ordered(book,context=context)
    packet=ar.neutral(book)
    if context:
        require(book.get("issuer_review") and not book["can_extract"],"Expected unresolved issuer")
        packet["scope"]=("Private contextual research only. The institutional issuer is unresolved. "
                         "Identify only what the recorded body did on its own terms. Do not attribute "
                         "it to the municipality or infer institutional authority.")
    results=[]
    for stage in ("decide","independent"):
        answer,_=review.dispatch(stage,packet,ACCOUNT,lambda a,v:list(issues(a,book).values()))
        require(answer["coverage"].strip(),"Missing coverage review")
        results.append(answer)
    if results[0]==results[1]:
        judgment=dict(groups=[dict(first=[i],second=[i],choose="first",reason="Identical independent accounts",
                                   uncertainty="") for i in range(1,len(results[0]["actions"])+1)])
    else:
        def validate(a,v):
            r=reconcile(results,a,book)
            return [m for x in r["held"] if x["review"]["choose"]!="withhold" for m in x["problems"]]
        judgment,_=review.dispatch("compare",dict(packet,first=results[0],second=results[1]),
                                   RULINGS,validate)
    result=reconcile(results,judgment,book)
    if context:
        result.update(contextual=result["private"],private={},issuer_status="unresolved",
                      eligible_for_registration=False)
    return result


def evidence(inputs):
    if "direct" in inputs:
        from efficient_review import checked_source
        require(set(inputs)=={"direct"},"Expected only a sealed source review")
        return checked_source(Path(inputs["direct"]))
    if "journal" in inputs:
        reader,output=rr.completed_source(Path(inputs["journal"]),inputs["digest"])
    elif "review" in inputs:
        folder=Path(inputs["review"])
        source=desk.read(folder/"plan.json")
        require(Path(source["destination"])==folder,"Wrong checked input location")
        reader,output=rr.resolve_source(source,folder/"permit.json",replay=True)
    else:
        reader,output=rr.prior(Path(inputs["work"]),Path(inputs["prior"]),
                               Path(inputs["prior_permit"]),complete=True)
    return reader,ordered(output["book"])


def plan(inputs,destination):
    if "fresh" in inputs:
        require(inputs==dict(fresh=str(destination)),"Use the selected private workspace for a new source")
        rec,doc,source=rr.current(destination)
        require(rec["binding"]==fp(source) and doc["rules"]==desk.store.RULES,"Different processor or rules")
        return rr.prepare(destination,destination,"private_document_decisions",
            dict(source=inputs,verifier=desk.digest(Path(rr.__file__))),
            implementation=[Path(__file__).resolve()],turns=6)
    reader,book=evidence(inputs)
    return rr.prepare(reader.work,destination,"private_document_decisions",
        dict(source=inputs,checked=fp(book),chain=reader.chain,verifier=desk.digest(Path(rr.__file__))),
        implementation=[Path(__file__).resolve()],turns=3)


def execute(spec,permit,*,replay=False):
    sources=spec["inputs"]["source"]
    current=plan(sources,Path(spec["destination"]))
    if replay:
        require(current["code"].keys()==spec["code"].keys(),"Different replay implementation")
        # The original request must still reproduce exactly. Replaying a
        # completed proof does not renew the authorization to send anything.
        comparable=dict(rr.replay_plan(spec,current),code=spec["code"],
                        inputs=dict(current["inputs"],verifier=spec["inputs"]["verifier"]))
    else:
        comparable=current
    require(comparable==spec,"Changed approved research plan")
    review=rr.open_review(DecisionReview,spec,permit,replay=replay)
    if "fresh" in sources:
        book=rr.align_source(review,*rr.pair(review))
        source_chain=review.chain
    else:
        reader,book=evidence(sources)
        source_chain=reader.chain
        review.receipts.update(reader.receipts)
    desk.freeze(review.folder/"checked.json",book,replay)
    findings=decide(review,book)
    require(plan(sources,Path(spec["destination"]))==current,"Changed source during research")
    return rr.finish(review,permit,dict(findings,source=spec["original"],checked=fp(book),
                     meeting=book["meeting"],reference=source_chain))


if __name__=="__main__":
    import argparse
    import json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["prepare","preview","run","verify"])
    parser.add_argument("destination",type=Path)
    parser.add_argument("--source",type=json.loads,help="JSON specifying review, or work/prior/prior_permit")
    parser.add_argument("--translation",action="store_true",help="Resolve an interrupted source alignment only")
    args=parser.parse_args()
    out=args.destination.resolve()
    if args.action=="prepare":
        with desk.transfer.workspace(out,write=True) as db:
            rec,doc=desk.scope.selected(db)
            desk.scope.check_active(db,doc)
            require(rec["paths"].get("research") and not rec["synthetic"] and not rec["previous"]
                    and doc["stage"]=="inbox" and not desk.scope.busy(db),"New private selection required")
            desk.pipeline.prepare(db,doc["key"],out)
        print(out)
    elif args.action=="preview":
        require(args.source and (not out.exists() or args.source==dict(fresh=str(out))
                and not (out/"research").exists() and not args.translation),"Supply a new destination or fresh selection")
        src=args.source
        proposal=(rr.source_plan(Path(src["work"]),Path(src["prior"]),Path(src["prior_permit"]),out)
                  if args.translation else plan(src,out))
        if not out.exists():
            out.mkdir(mode=0o700)
        desk.save(out/"plan.json",proposal)
        print(desk.dump(proposal))
    else:
        spec=desk.read(out/"plan.json")
        require(spec["destination"]==str(out),"Changed workspace")
        run=rr.resolve_source if args.translation else execute
        result=run(spec,out/"permit.json",replay=args.action=="verify")
        print(out/"research/findings.json")
