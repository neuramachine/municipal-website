"""Decision-specific review of material limitations, separate from whole-file certification."""
from pathlib import Path
import agent_desk as desk
import agent_review as ar
import record_decisions as dc
import record_review as rr
from agent_review import INT, IDS, TEXT, array, obj, options
from desk_scope import fingerprint as fp
from store import digest, require
import action_citations as citations

VERDICT=obj(item=INT,decision=options("register","hold"),basis=IDS,reason=TEXT,limits=array(TEXT))
RULINGS=obj(items=array(VERDICT))
ASSESS="""Independently test the exact proposed facts for a private register of actions recorded
at a meeting. The question is whether the identified body, date, subject, recorded act and its
material scope survive the evidence limitations. The proposal is a hypothesis. Assess it against
all original page images and the checked English. Use only checked passages to establish facts.
Inspect unresolved regions in their physical context. Can any change the proposed proposition?
Separate what was done, requested, decided, intended or promised from any later accomplishment.
Do not demand proof of an additional event that the claim does not assert. Conversely, hold an
overstatement even when a narrower claim would be true. Inspect the date roles, conditions,
exceptions, negation, authority and scope. Consider missing context, contrary evidence and whether
the claimed outcome depends on it. Only register when supported as written with all material terms
preserved in the wording or its attached evidence. Hold if evidence is missing or inconclusive.
An unrelated uncertainty can remain visible without withholding an independently supported action.
You decide what is material. No specific form of words, vote or signature is a universal prerequisite.
Return one verdict per supplied item using its integer item number. In basis give decisive checked
passage numbers (at), including the disposition and any needed context. Give a concise reason for
the materiality decision and record residual qualifications in limits. Never infer a missing fact.
The register does not assert a taxonomy code, a publication date or completion of later acts."""
ARBITRATE="""Resolve only the listed disagreements between two equally weighted independent reviewers.
Test each competing explanation against the original. Determine what, if anything, the uncertainty
can change. Explain the decisive source evidence. Hold if the issue cannot be resolved. """+ASSESS


class Materiality(rr.Review):
    prompts=dict(assess=ASSESS,independent=ASSESS,resolve=ARBITRATE)

    def make_request(self,stage,payload,schema,pages):
        if payload.get('citation_review'):
            task=citations.GUIDE+(citations.RESOLVE if stage=='resolve' else citations.WRITE)
            return dict(stage=stage,profile=desk.SOL_MEDIUM,instructions=ar.COMMON+'\n'+task,
                        input=payload,schema=schema,pages=pages)
        if payload.get("language")=="he":
            task=self.prompts[stage].replace("checked English","numbered Hebrew evidence")
            rules=ar.COMMON+"\n"+task+"""
Read the full original images directly. Check the numbered Hebrew lines visually, including
material continuations. Use Hebrew for substantive text. Do not translate. Submit one complete
response, including when holding. No draft or patch step."""
            return dict(stage=stage,profile=desk.SOL_MEDIUM,instructions=rules,input=payload,
                        schema=schema,pages=pages)
        return super().make_request(stage,payload,schema,pages)


def load_source(inputs):
    """Reconstruct independent private findings without changing the earlier grant or register."""
    if "decisions" in inputs:
        folder=Path(inputs["decisions"])
        spec=desk.read(folder/"plan.json")
        require(Path(spec["destination"])==folder,"Different decision folder")
        if spec["task"]=="private_hebrew_review":
            from native_actions import verified
            reader,book,output=verified(folder)
            require({"read","check_read"}<=reader.jobs.keys() and book["language"]=="he"
                    and len(reader.receipts)==2*len(reader.jobs) and book["order"]==list(book["passages"])
                    and not book["discrepancy"],"Missing independent Hebrew evidence")
        elif spec["task"]=="private_direct_review":
            from efficient_review import verified
            output=verified(folder)
        else:
            output=dc.execute(spec,folder/"permit.json",replay=True)
        if spec["task"]!="private_hebrew_review":
            book=dc.ordered(desk.read(folder/"research/checked.json"))
        require(output["checked"]==fp(book),"Different evidence")
        previous=set()
        if "fresh" not in spec["inputs"]["source"]:
            previous=dc.evidence(spec["inputs"]["source"])[0].receipts.copy()
        for f in (folder/"research").glob("*/thread.json"):
            previous.update([desk.read(f),desk.read(f.with_name("turn.json"))])
        work=Path(spec["work"])
    else:
        work=Path(inputs["work"])
        reader,output=rr.prior(work,Path(inputs["prior"]),Path(inputs["prior_permit"]),complete=True)
        previous=reader.receipts
        book=dc.ordered(output["book"])
    selection,doc,source=rr.current(work)
    require(output["method"]=="independent AI" and len(output["accounts"])==2
            and book["kind"]=="original" and source["review"]["dates"]["meeting"]==book["meeting"]
            and not source["editions"] and (previous==reader.receipts if book.get("language")=="he"
                                             else len(previous)>=8),
            "Independent original, date or edition review missing")
    return work,source,doc,book,output,previous


def candidates(book,result):
    order={k:i for i,k in enumerate(book["passages"],1)}
    rows=[]
    for name,r in result["private"].items():
        require(r.get("date_role","meeting")=="meeting" and not r.get("action_date"),
                "Separate act requires its own date review")
        ids=dc.closure(book,[order[k] for k in r["evidence_ids"]])
        rows.append(dict(key=name,subject=r["title"],body=r["authority"],claim=r["summary"],
                         evidence=[order[k] for k in ids],limits=list(r.get("limits",r.get("gaps",[])))))
    rows.sort(key=lambda r:(r["evidence"],r["key"]))
    require(rows,"No independently supported private findings")
    return [dict(r,item=i) for i,r in enumerate(rows,1)]


def packet(book,rows):
    if book.get("language")=="he":
        # Keep the source numbering stable. Only disclose the evidence for these proposals.
        required={n for v in rows for n in v["evidence"]}
        lines=[dict(at=n,page=p["page"],text=p["quote"])for n,p in enumerate(book["passages"].values(),1)
               if n in required]
        return dict(language="he",meeting=book["meeting"],passages=lines,
                    items=[{k:v for k,v in item.items() if k!="key"} for item in rows])
    return dict(ar.neutral(book),meeting=book["meeting"],
                items=[{k:v for k,v in item.items() if k!="key"} for item in rows])


def readable(verdicts,rows,book):
    items={r["item"]:r for r in verdicts["items"]}
    require(len(items)==len(verdicts["items"]) and set(items)=={r["item"] for r in rows},
            "Use every supplied item number exactly once")
    for n,x in items.items():
        require(x["reason"].strip(),"Provide a source-based reason")
        if x["decision"]=="register" or x["basis"]:
            dc.closure(book,x["basis"])
    return items


def assess(review,book,rows):
    def turn(role,group,payload):
        def check(answer,views):
            readable(answer,group,book)
            return []
        answer,_=review.dispatch(role,payload,RULINGS,None if book.get("language")=="he" else check)
        if book.get("language")=="he":
            shown={r["at"]for r in payload["passages"]}
            require(all(set(v["basis"])<=shown for v in answer["items"]),"Unverified line in materiality review")
        return readable(answer,group,book)
    task=packet(book,rows)
    a,b=(turn(role,rows,task) for role in ("assess","independent"))
    disputed=[r for r in rows if a[r["item"]]["decision"]!=b[r["item"]]["decision"]]
    rulings={}
    if disputed:
        request=packet(book,disputed)
        request["alternatives"]=[[a[r["item"]],b[r["item"]]] for r in disputed]
        rulings=turn("resolve",disputed,request)
    decisions=[]
    for r in rows:
        n=r["item"]
        verdict=rulings.get(n,a[n])["decision"]
        accounts=[a[n],b[n]]+([rulings[n]] if n in rulings else [])
        ids=dc.closure(book,list(dict.fromkeys(r["evidence"]+[k for x in accounts for k in x["basis"]])))
        limits=list(dict.fromkeys(r["limits"]+[v for x in accounts for v in x["limits"] if v.strip()]))
        decisions.append(dict(item=n,key=r["key"],status=verdict,initial=a[n],independent=b[n],
                        adjudication=rulings.get(n),evidence=ids,limits=limits,
                        result=("unable_to_judge" if verdict=="hold" else
                                "corrected" if n in rulings and verdict!=a[n]["decision"] else "confirmed")))
    return decisions


def proposals_for(inputs,book,result):
    if 'citation_review' not in inputs:
        return candidates(book,result)
    require(set(inputs)=={'decisions','citation_review'} and inputs['citation_review'] in ('include','pending'),
            'Different citation review authority')
    held=citations.pending(book,result)
    require(held,'No paired action with disputed citations')
    if inputs['citation_review']=='include' and result['private']:
        return candidates(book,result)+held
    return held


def plan(inputs,out):
    work,_,_,book,result,_=load_source(inputs)
    rows=proposals_for(inputs,book,result)
    binding=dict(source=inputs,candidates=fp(rows),predecessor=fp(result),checked=fp(book))
    files=[Path(__file__).resolve(),Path(dc.__file__).resolve(),Path(__file__).resolve().with_name("record_register.py")]
    native=rr.current(work)[0]["grant"].get("private_actions")
    if 'citation_review' in inputs:
        require(native,"Private action authority required")
        files.append(Path(citations.__file__).resolve())
    spec=rr.prepare(work,out,"assess_recorded_actions",binding,
        implementation=files,turns=3)
    if native:
        require(book.get("language")=="he" and result["turns"]<=3,"Expected independent Hebrew readings")
        if inputs.get('citation_review')=='pending':
            # A separate, non-overlapping assessment only after an earlier
            # register closed. It never resets a partly used automatic run.
            import record_register
            first=Path(inputs['decisions']).parent/'register'
            require(out==first.with_name('pending') and desk.read(first/'plan.json')['inputs']['source']
                    ==dict(decisions=inputs['decisions']),"Pending scope overlaps a previous assessment")
            prior=record_register.live(first)
            require(prior['coverage']['accepted']+prior['coverage']['held']==len(result['private'])
                    and all(v['item']>len(result['private']) for v in rows),'Unsettled prior review')
            spec['previous_register']=prior['revision']
        else:
            spec["prior_tokens"]=result["tokens"]
    return dict(spec,mode="private_actions",register=True,whole_document=False,sharing=False)


def verification_binding(spec,current,permit):
    """Bind a read-only verifier update to one already completed private register."""
    files={str(Path(__file__).resolve().with_name(n)) for n in
           ("materiality.py","record_review.py","record_decisions.py","record_register.py")}
    require(dict(spec,code=current["code"])==rr.replay_plan(spec,current)
            and str(Path(__file__).resolve()) in current["code"]
            and rr.replay_files(spec["code"],current["code"])
            and all(k in files or spec["code"].get(k)==v for k,v in current["code"].items()),
            "Changed admission request")
    out=Path(spec["destination"])
    return dict(purpose="offline register verification only",previous=fp(spec),current=fp(current),
                permit=digest(permit),register=digest(out/"actions.sqlite3"))


def check_plan(spec,current,permit,replay):
    if spec==current:
        return
    require(replay,"Changed admission request")
    expected=verification_binding(spec,current,permit)
    path=permit.parent/("verify-"+expected["current"]+".json")
    require(path.is_file() and not path.stat().st_mode & 0o077,"Missing private verification binding")
    approval=desk.read(path)
    require(approval["owner_reference"].strip() and approval["binding"]==expected,
            "Changed verification binding")


def execute(spec,permit,*,replay=False):
    inputs=spec["inputs"]["source"]
    out=Path(spec["destination"])
    current=plan(inputs,out)
    check_plan(spec,current,permit,replay)
    work,source,doc,book,result,previous=load_source(inputs)
    review=rr.open_review(Materiality,spec,permit,replay=replay)
    review.receipts.update(previous)
    proposals=proposals_for(inputs,book,result)
    if 'citation_review' in inputs:
        if spec.get('previous_register'):
            for path in (out.parent/'register/research').glob('*/thread.json'):
                review.receipts.update([desk.read(path),desk.read(path.with_name('turn.json'))])
        proposals,actions=citations.assess(review,book,proposals)
    else:
        actions=assess(review,book,proposals)
    require(plan(inputs,out)==current,"Changed admission basis")
    check_plan(spec,current,permit,replay)
    findings=rr.finish(review,permit,dict(source=source["sha256"],checked=fp(book),
                       meeting=book["meeting"],proposals=proposals,actions=actions))
    return review,book,findings
