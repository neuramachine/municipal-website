"""Private Municipal Research intake of decision-level evidence and supervised resident briefs.

The authority for every import is the live register plus the original signed-in research
receipts. This is a separate input to research, with no authority to run a qualification
worker, approve a whole source or publish. Scope is a single local, opt-in case.
"""
import json
from pathlib import Path

import registered_brief as brief
import document_brief as document
from . import contracts, evidence, ledger
from .contracts import digest, encode, require
from .permit import private

WORKFLOW="registered_actions.v1"
RIGHTS=("inspect","research","registered_actions","include","display","saved","index")


def document_inputs(folder):
    """Keep non-decision readings distinct, including their date role and empty register."""
    src,book,verification,p=document.live(folder)
    reused=brief.desk.read(folder/"plan.json")["inputs"].get("checked_case")
    require(p["status"]=="supported" and p["document"]==brief.fp(verification)
            and not p["actions"] and p["knowledge"] and p["turns"]>=(2 if reused else 4)
            and p["method"]=="independent AI"
            and src["review"]["dates"]["issued"]==p["issued"],"Unverified document evidence")
    valid={k:u for k,u in book["evidence"].items() if not u.get("observation_only")}
    proof=[dict(page=book["passages"][k]["page"],id=k,original=u["original"],
                english_quote=book["passages"][k]["quote"]) for k,u in valid.items()]
    record=dict(proof=proof,regions={k:u["evidence"] for k,u in valid.items()},
                requirements={k:u.get("requires",[]) for k,u in valid.items()},
                limitations_by_passage=book["limited"])
    coverage=dict(missing=[*book["missing"],*sorted(book["evidence"].keys()-valid.keys())],
                  limited=book["limited"],whole_document=False)
    return dict(source=src,issued=p["issued"],record=record,verification=verification,
                coverage=coverage,decisions=[]),p


def review_base(root):
    """An opt-in child edition can use sealed reviews in its enclosing private case."""
    private(root)
    marker=root/"review-case.json"
    if not marker.exists():
        return root
    case=private(root.parent)
    permissions=json.loads(private(case/"permissions.json").read_bytes())
    require(json.loads(private(marker).read_bytes())==dict(case=str(case),permissions=digest(permissions))
            and not (case/"review-case.json").exists(),"Changed or nested prior case")
    return case


def inputs(root,folder,parent):
    case=review_base(root)
    require(folder.parent==case and folder.resolve(strict=True)==folder,"Different research case")
    standalone=brief.desk.read(folder/"plan.json")["task"]==document.TASK
    read=document_inputs if standalone else brief.live
    try:
        data,proposal=read(folder)
    except brief.desk.scope.SourceCommit:
        # Only replay a sealed input. Never issue a new turn or repeat a write.
        data,proposal=read(folder)
    src=data["source"]
    h=src["sha256"]
    require(src["municipality"]["code"]==4100 and proposal["status"]=="supported"
            and proposal["original"]==h and (standalone or proposal["register"]==brief.fp(data))
            and proposal["turns"]>=2 and proposal["method"]=="independent AI","Unreviewed brief")
    grant=json.loads(private(root/"permissions.json").read_bytes())[h]
    if case!=root:
        prior=json.loads(private(case/"permissions.json").read_bytes())[h]
        require(prior["case"]==str(case) and prior["parent"]==parent and prior["city"]==4100
                and not prior.get("withdrawn") and prior.get("owner_reference")
                and grant["uses"]==prior["uses"] and grant.get("prior")==digest(prior),
                "Changed prior grant or uses")
    require(grant["city"]==4100 and grant["case"]==str(root) and grant.get("owner_reference")
            and grant["parent"]==parent and grant.get("register")==proposal.get("register")
            and grant.get("document")==proposal.get("document")
            and grant["brief"]==digest(proposal) and not grant.get("withdrawn")
            and grant["uses"].get("publication") is False,"Missing or changed private permission")
    source=dict(kind="source",sha=h,grant=digest(grant),rights=grant["uses"],doc=src["doc"],
                role=src["role"],collection=src["review"]["review_sha256"])
    if "topic_review" in grant:
        source["topic_review"]=grant["topic_review"]
    evidence.original(root,source,*(document.RIGHTS if standalone else RIGHTS))
    if standalone:
        require(not grant["uses"].get("registered_actions"),"A document cannot grant decision rights")
        return source,data,proposal,{}
    acts={a["register_id"]:a for a in data["decisions"] if a["register_id"] in proposal["actions"]}
    require(acts and {key:a["revision"] for key,a in acts.items()}==proposal["actions"],
            "Changed decision reference")
    return source,data,proposal,acts


def topic_groups(packs):
    """Only a source-reviewed link may join independent accounts for discovery.

    Both readings must cover the same complete set of current briefs. A missing
    link, pending disagreement or replaced member cannot authorize a join.
    """
    documents={s["sha"]:(s,digest(p),data["record"]["proof"] if "record" in data else
                           [u for a in acts.values() for u in a["proof"]]) for s,data,p,acts in packs}
    groups={}
    for h,(src,_,proof) in documents.items():
        if "topic_review" not in src:
            continue
        link=src["topic_review"]
        members=link["members"]
        require(h in members and len(members)>1 and all(
            k in documents and documents[k][0].get("topic_review")==link and documents[k][1]==ref
            for k,ref in members.items()),"Changed topic membership")
        readings=link["readings"]
        require(len(readings)==2 and len({r["reviewer"].strip() for r in readings})==2
                and all(r["reviewer"].strip() and r["reason"].strip() and r["assessment"]=="same_issue"
                and r["support"].keys()==members.keys() and r["support"][h]
                and set(r["support"][h])<={u["id"] for u in proof} for r in readings),
                "Unverified topic link")
        groups[h]=digest(link)
    return groups


def project(root,packs,parent,*,contract=None):
    groups=topic_groups(packs)
    bank={}
    for src,_,proposal,acts in packs:
        h=src["sha"]
        require(h not in bank and not (acts.keys() & bank.keys()),"Repeated action or source")
        bank[h]=src
        for key,a in acts.items():
            bank[key]=dict(kind="decision",revision=a["revision"],uses=[h],
                           register=proposal["register"],evidence=a["evidence_ids"])
            if proposal.get("knowledge"):
                # Keep reviewed context together for a joint brief. Assigning a
                # condition from one of several votes to all of them is unsafe.
                entry=bank[key]
                entry.update(subject=a["subject"],content=a["content"],topics=[proposal["copy"]["topic"]],
                             reviewed_together=proposal["actions"],brief=digest(proposal))
                if len(acts)==1:
                    entry["facts"]=proposal["knowledge"]["points"]
                    entry["limits"]=proposal["copy"]["limits"]
    snap=dict(city=4100,synthetic=False,horizon=parent,objects=bank)
    scope=dict(workflow=WORKFLOW,contract=contract or contracts.CONTRACT,snapshot=digest(snap),
               bindings=ledger.binding(snap,bank),briefs=[digest(p) for _,_,p,_ in packs])
    job=digest([4100,scope])
    units,requires,coverage,graph,records={},{},{},{},{}
    for src,data,proposal,acts in packs:
        h=src["sha"]
        by_pid,dependencies={},{}
        images={}
        standalone="record" in data
        require(bool(acts)!=standalone,"Ambiguous evidence owner")
        for a in ([data["record"]] if standalone else acts.values()):
            for p in a["proof"]:
                n,pid=p["page"],p["id"]
                if n not in images:
                    images[n]=evidence.render(root,src,n,*(document.RIGHTS if standalone else RIGHTS))[1]
                unit=dict(images[n],grant=src["grant"],passage=pid,original=p["original"],
                          english=p["english_quote"],regions=a["regions"][pid],
                          limits=a["limitations_by_passage"].get(pid,[]))
                uid=digest(unit)
                require(by_pid.setdefault(pid,uid)==uid and
                        dependencies.setdefault(pid,a["requirements"][pid])==a["requirements"][pid],
                        "Different evidence for a shared passage")
                units[uid]=dict(unit,id=uid)
        for pid,needed in dependencies.items():
            requires[by_pid[pid]]=[by_pid[k] for k in needed]
        require(set(proposal["evidence"])<=by_pid.keys(),"Unregistered citation")
        document_id="d"+digest(["document",h])[:16]
        pages=range(1,data["source"]["pages"]+1)
        warnings={document_id:[]}
        state=coverage[h]=dict(passages={},translated=[],incomplete=list(pages))
        for n in pages:
            limitation=dict(scope="page",reason="Reviewed document passages only" if standalone
                            else "Individual actions only",coverage=data["coverage"],
                            qualifications=proposal["copy"]["limits"])
            warnings[document_id].append(dict(limitation,physical=n))
            state["passages"][str(n)]=dict(complete=False,limitations=[limitation],
                eligible=sorted(uid for uid in by_pid.values() if units[uid]["physical"]==n),
                withheld=[k for k in data["coverage"]["missing"] if k.split(".")[0]==str(n)])
        subject=digest([4100,src["doc"],proposal["question"]])
        copy=proposal["copy"]
        records[subject+"/review"]=proposal
        def support(ids):
            require(ids and set(ids)<=by_pid.keys(),"Unregistered knowledge citation")
            pending=[by_pid[k] for k in ids]
            refs=set()
            while pending:
                uid=pending.pop()
                if uid not in refs:
                    refs.add(uid)
                    pending.extend(requires[uid])
            return sorted(refs)
        def add(kind,title,value,selected,claims=None,*,point=None,ids=None):
            tag=point if point else value if kind=="alias" else ""
            key=digest([subject,kind,list(selected),tag])
            if point:
                ids=point["passages"]
            if ids is not None:
                refs=support(ids)
            elif claims:
                refs=sorted({uid for k in claims for uid in graph[k]["support"]})
            else:
                refs=sorted({by_pid[k] for a in selected.values() for k in a["evidence_ids"]})
            item=dict(kind=kind,key=key,subject=subject,target="",title=title,value=value,actor="",
                      date=data["issued"] if standalone else data["meeting"],
                      date_role="issued" if standalone else "meeting",stage="",status="supported",
                      basis="discovery" if kind=="alias" else "direct",support=refs,money=[],
                      limits=copy["limits"],reason=copy["reason"])
            if point:
                item.update(actor=point["actor"],target=point["target"],stage=point["stage"],limits=point["limits"],
                            outcome=point["outcome"])
                if point["actor"] and point["target"] and point["actor"]!=point["target"] and kind!="gap":
                    item["entity"]=point["actor"]
                require(item["stage"] in contracts.STAGES,"Unsupported stage")
                if kind=="gap":
                    item["basis"]="uncertainty"
                if kind=="relation":
                    require(point["actor"] and point["actor"]!=point["target"],"Missing relationship endpoints")
                    item.update(entity=point["actor"],target=point["target"])
            phase="connect" if kind=="relation" else "compose" if kind in ("answer","event_copy") else "extract"
            contracts.validate_item(item,phase,units)
            if h in groups:
                item["issue_group"]=groups[h]
            item.update(id=key,evidence=[units[k] for k in refs],review_job=job,
                        decisions={k:v["revision"] for k,v in selected.items()},claims=claims or {},
                        decisive=[by_pid[k] for k in (ids or proposal["evidence"]) if by_pid[k] in refs])
            item["restrictions"]=ledger.restriction_bindings(item["evidence"],warnings)
            item["qualification_reviews"]={}
            for tag,binding in item["restrictions"].items():
                field=subject+"/"+tag
                records[field]=dict(binding=binding,register=proposal.get("register"),
                                    brief=proposal["chain"],source_review=data["verification"],
                                    qualifications=copy["limits"],resolution=copy["reason"])
                if standalone:
                    records[field]["document"]=proposal["document"]
                item["qualification_reviews"][tag]=dict(field=field,revision=digest(records[field]))
            graph[key]=dict(item,revision=digest(item))
            return key
        knowledge=proposal.get("knowledge")
        if knowledge:
            facts=[add("subject",copy["topic"],copy["topic"],acts,ids=proposal["evidence"])]
            require(any(p["kind"]=="fact" for p in knowledge["points"]),"Missing reviewed outcome")
            for p in knowledge["points"]:
                require(p["kind"] in ("fact","condition","entity","gap","relation"),"Unknown knowledge kind")
                facts.append(add(p["kind"],p["title"],p["value"],acts,point=p))
        else:
            facts=[add("fact",a["subject"],a["content"],{k:a}) for k,a in acts.items()]
        claims={k:graph[k]["revision"] for k in facts}
        add("event_copy",copy["headline"],copy["event"],acts,claims)
        add("answer",proposal["question"],copy["answer"],acts,claims)
        for alias in dict.fromkeys([proposal["question"],copy["topic"],*(knowledge or {}).get("aliases",[])]):
            add("alias",copy["topic"],alias,acts,claims)
    layer=dict(job=job,workflow=WORKFLOW,snapshot=digest(snap),verification="partial",coverage=coverage,
               units=units,requires=requires,objects=graph,reviews={k:digest(v) for k,v in records.items()})
    ledger.validate_evidence(layer)
    return snap,scope,layer,records

def validate(c,snap,scope,layer,records):
    job=layer["job"]
    row=c.execute("select state,snapshot,scope from jobs where id=?",(job,)).fetchone()
    require(row and tuple(row)==("reviewed_actions",digest(snap),encode(scope))
            and ledger.current(c)==snap and
            c.execute("select id from current").fetchone()[0]==digest(snap),
            "Different research input or status")
    require(ledger.seal(c,digest(layer))==layer and
            c.execute("select job from revisions where id=?",(digest(layer),)).fetchone()[0]==job,
            "Different research revision")
    history={k:(rev,json.loads(v)) for k,rev,v in
             c.execute("select field,revision,data from findings where job=?",(job,))}
    require(history=={k:(digest(v),v) for k,v in records.items()},"Changed research evidence")
    ledger.validate_evidence(layer)


def ingest(root,folders,parent,*,write=False,expected_revision=None):
    """Rebuild the reviewed projection from its live inputs even for a read-only check."""
    require(folders and len(set(folders))==len(folders),"Missing or repeated brief")
    packs=[inputs(root,p,parent) for p in sorted(folders)]
    contract=None
    if expected_revision is not None:
        # A verifier upgrade must reproduce the entire existing ledger, including
        # its original job identity. New submissions always use current code.
        require(not write,"Historical contract cannot authorize new work")
        with ledger.db(root) as c:
            before=ledger.seal(c,expected_revision)
            row=c.execute("select scope from jobs where id=?",(before["job"],)).fetchone()
            require(row and before["workflow"]==WORKFLOW,"Missing reviewed input")
            contract=json.loads(row[0])["contract"]
    snap,scope,layer,records=project(root,packs,parent,contract=contract)
    require(expected_revision is None or digest(layer)==expected_revision,"Changed research projection")
    job=layer["job"]
    if write:
        ledger.initialize(root)
        ledger.observe(root,snap)
    private(root/"research.sqlite3")
    with ledger.db(root,write) as c:
        if write and not c.execute("select 1 from jobs where id=?",(job,)).fetchone():
            c.execute("insert into jobs values(?,?,?,?,?)",
                      (job,digest(snap),encode(scope),"reviewed_actions","private intake"))
            c.executemany("insert into findings values(?,?,?,?)",
                          [(job,k,digest(v),encode(v)) for k,v in records.items()])
            c.execute("insert into revisions values(?,?,?)",(digest(layer),job,encode(layer)))
            ledger.history(c,job,WORKFLOW,dict(revision=digest(layer),scope="individual actions"))
        validate(c,snap,scope,layer,records)
    return snap,layer
