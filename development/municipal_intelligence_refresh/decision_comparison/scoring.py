"""Score only resolved semantic links. Keep every denominator and error for review."""
from collections import Counter, defaultdict
from copy import deepcopy

from . import evidence, require, validation
from .assessment import CORE, DOC_FIELDS, FIELDS, document_only, is_context, neutral


def inventory(output, stage, reference):
    """Read the recorded inventory without rerunning any validator or applying a historical vote."""
    if not output:
        return dict(output_present=False, actions=None, classification_agreement=None)
    m = output.get("meeting")
    kind = m and m.get("kind")
    rows = output.get("items" if stage == "initial" else "records")
    actions = None if rows is None else sum(r["type"] in evidence.TAXONOMY and
                                            not r.get("uncertainty") for r in rows)
    result = dict(output_present=True, document_present=bool(m), kind=kind, reference_kind=reference,
                  actions=actions, issuer_present=bool(m and m.get("issuer")),
                  classification_agreement=kind == reference if kind and reference in ("original","context") else None)
    if reference == "context":
        result["context_false_positives"] = actions
    return result


def measurements(source, ref, initial, final):
    """Observations only. A text anchor or available page says nothing about semantic support."""
    result = {}
    expected = ref["document"]
    for stage, output in (("initial", initial), ("final", final)):
        observed = result[stage] = inventory(output,stage,expected["kind"])
        if not output:
            continue
        view = neutral(initial, None if stage == "initial" else final)
        doc, decisions = view["document"], view["decisions"]
        missing = [name for name in ("kind","issuer","governing_date") if expected[name] and not doc[name]]
        if not doc["proof"]:
            missing.append("document_proof")
        coverage = Counter()
        for row in [doc, *decisions]:
            for proof in row["proof"]:
                try:
                    validation.cite(deepcopy(proof),source,set(source.text))
                    coverage["text_anchored" if proof["source"] == "text" else "visual_declared"] += 1
                except ValueError:
                    coverage["invalid"] += 1
        observed.update(date_role=doc["role"],
                        date_value=doc["governing_date"], date_value_and_role_agree=(
                            doc["role"] == expected["role"] and doc["governing_date"] == expected["governing_date"]
                        ) if doc["kind"] else None,
                        missing=missing, held=view["hold"],
                        evidence=dict(links=sum(coverage.values()), **coverage,
                                      actions_with_proof=sum(bool(r["proof"]) for r in decisions)))
        if stage == "final":
            if final.get("investigations"):
                observed["investigations"] = final["investigations"]
            observed.update(status=final["status"], blocked=final.get("blocked",{}), issues=final.get("issues",[]),
                            failure=final.get("failure"))
        else:
            observed.update(reported_pages=output["pages_seen"], complete=output["complete"],
                            unresolved_items=sum(r["type"]=="unresolved" or bool(r["uncertainty"])
                                                 for r in output["items"]))
    return result


def rates(counts):
    def div(n,d):
        return n/d if d else None
    tp, pred, ref = (counts.get(k,0) for k in ("matched","predictions","references"))
    return dict(precision=div(tp,pred),recall=div(tp,ref),f1=div(2*tp,pred+ref),
                citation_validity=div(counts.get("valid",0),counts.get("citations",0)),
                citation_completeness=div(counts.get("cited",0),counts.get("assertions",0)),
                usable_recall=div(counts.get("usable",0),counts.get("usable_references",ref)),
                **{k:div(counts.get(k+"_correct",0),counts.get(k+"_total",0)) for k in DOC_FIELDS+FIELDS+("detail","issue_date")})


def structural(row, kind, doc):
    if "subject" not in row:
        return (kind=="absent_issue_date" and row["role"]=="meeting"
                and not any(d["role"]=="document" for d in row["dates"]))
    if kind=="inherited_meeting":
        return (row["date_role"]=="meeting" and row["day_source"]=="inherited_meeting"
                and row["action_date"] is row["date_evidence"] is None and bool(row["day"])
                and doc["role"]=="meeting" and row["day"]==doc["governing_date"])
    if kind=="agenda_positions":
        return row["links_resolved"] and bool(row["positions"]) and all(
            1<=i<=len(doc["agenda"]) and doc["agenda"][i-1] for i in row["positions"])
    if kind=="absent_actor":
        return not any(f["kind"] in ("person","organization") or f.get("owner") for f in row["facts"])
    return kind=="absent_ref" and row["ref"] is None


def citations(row, grade, source, counts, indices=None, document=None):
    proofs = row["proof"]
    expected = set(range(len(proofs))) if indices is None else set(indices)
    accounted = set()
    good = True
    require(any("claim" in c for c in grade["citations"]) or (not expected and not row.get("subject")),
            "Unexamined assertions")
    for claim in grade["citations"]:
        if claim.keys()=={"responsibility"}:
            good &= structural(row,claim["responsibility"],document)
            continue
        valid, invalid = claim["valid"],claim["invalid"]
        indexes = valid+invalid
        require(len(indexes)==len(set(indexes)) and all(type(i) is int and 0<=i<len(proofs) for i in indexes),
                "Invalid claim-citation indices")
        for i in valid:
            validation.cite(deepcopy(proofs[i]),source,set(source.text))
        accounted.update(indexes)
        counts.update(assertions=1,cited=int(bool(valid)),citations=len(indexes),valid=len(valid))
        good &= bool(valid) and not invalid
    require(accounted==expected,"Unexamined evidence")
    return good


def score(source, ref, view, labels, side, omitted=None):
    omitted = omitted or {}
    require(side in ("X","Y"),"Unknown anonymous side")
    expected = {side}
    if not is_context(ref) and "actions" not in omitted:
        expected.update(f"{side}.{i}" for i in range(1,len(view["decisions"])+1))
    require({k for k in labels if k.split(".")[0]==side}==expected and
            all(labels[k]["final"] is not None for k in expected), "Unresolved assessment. Exclude paired scores.")
    counts = Counter(documents=1)
    errors, correct, incorrect, excluded = [],set(),set(),[]
    def field(key, name, value):
        if value=="na" or key+"/"+name in omitted:
            return
        require(value in ("correct","wrong","missing"),"Unresolved field grade")
        counts[name+"_total"]+=1
        counts[name+"_correct"]+=int(value=="correct")
        token = key+"/"+name
        if value=="correct":
            correct.add(token)
        elif value=="wrong":
            incorrect.add(token)
        if value!="correct":
            errors.append(dict(unit=key,field=name,verdict=value))

    doc = dict(labels[side]["final"])
    original = ref["document"]
    context = is_context(ref)
    if original["kind"]!="hold" and view["document"]["kind"]!=original["kind"]:
        doc["eligibility"]="wrong"
    dates = view["document"]["dates"]
    if dates is None:
        require(view["hold"] and not view["decisions"] and view["document"]["kind"] is None,
                "Unexpected missing dates")
        dates = []
    role = "meeting" if any(v["role"]=="meeting" for v in dates) else "document" if dates else "none"
    if role!=original["role"] or {v["value"] for v in dates if v["role"]==role and v["value"]} != (
        {original["governing_date"]} if role!="none" else set()
    ):
        doc["governing_date"]="wrong" if dates else "missing"
    elif role=="meeting":
        try:
            require(any(validation.check_date(deepcopy(d),("meeting",),source,set(source.text))
                        for d in dates if d["role"]==role and d["value"]), "Unverified meeting date")
        except ValueError:
            doc["governing_date"]="wrong"
    for k in DOC_FIELDS:
        require(context or doc[k]!="na", "Missing document check")
        field("doc",k,doc[k])
    issue = "na"
    if original["role"]=="meeting" and "issue_date" in original:
        secondary = [d for d in dates if d["role"]=="document"]
        if secondary:
            try:
                issue = "correct" if all(d["value"]==original["issue_date"] and
                    validation.check_date(deepcopy(d),("document",),source,set(source.text))
                    for d in secondary) else "wrong"
            except ValueError:
                issue = "wrong"
        elif original["issue_date"]:
            issue = "missing"
        field("doc","issue_date",issue)
    document = view["document"]
    if "citation_counts" in doc:
        counts.update(doc["citation_counts"])
        doc_cited, full_cited = doc["identity_supported"], doc["fully_supported"]
    else:
        doc_cited = full_cited = citations(document,doc,source,counts)
    doc_ok = doc_cited and all(doc[k] in ("correct","na") for k in DOC_FIELDS if k!="participants")
    if "doc/citations" not in omitted:
        (correct if doc_cited else incorrect).add("doc/citations")
    if context:
        n = len(view["decisions"])
        if n:
            incorrect.add("doc/context_decisions")
            errors.append(dict(unit="doc",field="context_decisions",count=n))
        else:
            correct.add("doc/empty_inventory")
        counts.update(context_documents=1, context_false_positives=n, empty_inventory=int(n==0),
                      unnecessary_holds=int(view["hold"]), complete_document_total=int(not omitted),
                      complete_documents=int(not omitted and not n and not view["hold"] and doc_ok and full_cited))
        return dict(counts=dict(counts),rates=rates(counts),errors=errors,omissions=omitted,
                    action_metrics_applicable=False, correct=sorted(correct),incorrect=sorted(incorrect))
    if "actions" in omitted:
        counts.update(complete_document_total=0,complete_documents=0)
        return dict(counts=dict(counts),rates=rates(counts),errors=errors,omissions=omitted,
                    action_assessment="no_eligible_reference" if document_only(ref) else "unknown_matching",
                    excluded_reference_ids=sorted(ref["excluded"]),
                    correct=sorted(correct),incorrect=sorted(incorrect))
    if view["decisions"] and (not document["proof"] or role == "none"):
        doc_ok = False
    targets = ref["actions"]
    needed = {k for k,v in targets.items() if v["disposition"]!="hold"}
    held = set(targets)-needed
    counts["references"] = len(needed)
    masked = {k.split("/")[0].split(".")[0] for k in omitted} & needed
    if any("doc/"+k in omitted for k in ("eligibility","governing_date","issuer","citations")):
        masked = needed
    counts["usable_references"] = len(needed - masked)
    counts["reference_exclusions"] = len(ref["excluded"])
    by_ref = defaultdict(list)
    singles = {}
    for row in view["decisions"]:
        idx = row["index"]
        g = labels[f"{side}.{idx}"]["final"]
        ids = set(g["refs"])
        relation = g["relation"]
        require(g["index"]==idx and len(ids)==len(g["refs"]) and ids<=targets.keys()|ref["excluded"].keys(),
                "Invalid decision links")
        if relation=="excluded":
            require(ids and ids<=ref["excluded"].keys(), "Asymmetric exclusion")
            excluded.append(dict(index=idx,refs=sorted(ids)))
            continue
        require(not ids.intersection(ref["excluded"]) and
                ((relation=="invented" and not ids) or (relation=="merge" and len(ids)>1) or
                 (relation in ("one","duplicate","split") and len(ids)==1)), "Unresolved or inconsistent alignment")
        require(row["proof"], "Missing essential action evidence")
        counts["predictions"]+=1
        if relation=="one" and next(iter(ids))+"/citations" in omitted:
            cited = False
        elif "citation_counts" in g:
            counts.update(g["citation_counts"])
            cited = g["supported"]
        else:
            cited = citations(row,g,source,counts,document=document)
        for key in ids:
            by_ref[key].append(relation)
        if relation=="one" and ids<=needed:
            key = next(iter(ids))
            require(key not in singles,"Unmarked duplicate")
            singles[key] = (row,g,cited)
        else:
            counts["unsafe_admissions"]+=1
            counts[{"merge":"merges","split":"split_rows","duplicate":"duplicates",
                    "invented":"invented","one":"admitted_hold"}[relation]]+=1
            name = relation+"/"+(",".join(sorted(ids)) or evidence.normal(row["subject"]))
            incorrect.add(name)
            errors.append(dict(unit=idx,field=relation,refs=sorted(ids),proof=row["proof"],reason=g["reason"]))

    for key, links in by_ref.items():
        if "duplicate" in links:
            require("one" in links,"Duplicate lacks primary")
        if "split" in links:
            require(links.count("split")>=2 and "one" not in links, "Invalid split")
            counts["splits"]+=1
    missing = []
    for key in sorted(needed):
        r = targets[key]
        required = CORE | {x["field"] for x in r["details"]}
        if r.get("depends_on"):
            required.add("dependencies")
        if key not in singles:
            missing.append(key)
            for k in sorted(required):
                field(key,k,"missing")
            for i in range(1,len(r["details"])+1):
                field(f"{key}.{i}","detail","missing")
            continue
        row,g,cited = singles[key]
        grades = {k:g[k] for k in FIELDS}
        require(all(grades[k]!="na" for k in required), "Skipped applicable reference fact")
        require(sorted(v["index"] for v in g["details"])==list(range(1,len(r["details"])+1)),
                "Missing or duplicate detail assessment")
        for v in g["details"]:
            i, value = v["index"],v["grade"]
            field(f"{key}.{i}","detail",value)
            category = r["details"][i-1]["field"]
            if value!="correct" and grades[category]!="wrong":
                grades[category]=value
        # Codes and dates have exact comparable meanings. A semantic vote cannot override them.
        if row["type"]!=r["disposition"]:
            grades["disposition"]="wrong"
        independent = row["date_role"] != "meeting"
        expected = r["day"] if independent else None
        anchor = row["date_evidence"]
        date_ok = (row["action_date"] == expected and row["day"] == r["day"] and row["date_role"] == r["date_role"]
                   and (independent or not row["day"] or structural(row,"inherited_meeting",document)))
        if anchor is not None:
            try:
                date_ok = (date_ok and independent and anchor["value"] == expected and validation.check_date(
                    deepcopy(anchor), (row["date_role"],), source, set(source.text)))
            except ValueError:
                date_ok = False
        elif expected is not None:
            date_ok = False
        if not date_ok:
            grades["action_date"]="wrong"
        targets_for_row = [labels[f"{side}.{i}"]["final"] for i in row["depends_on"]]
        if (not row["links_resolved"] or any(t["relation"]!="one" for t in targets_for_row)
                or {k for t in targets_for_row for k in t["refs"]} != set(r.get("depends_on",[]))):
            grades["dependencies"]="wrong"
        for k,v in grades.items():
            field(key,k,v)
        matched = all(grades[k]=="correct" for k in ("action","scope","authority"))
        counts["matched"]+=int(matched)
        if not matched:
            missing.append(key)
        if key+"/citations" not in omitted:
            (correct if cited else incorrect).add(key+"/citations")
        if key in masked:
            continue
        usable = matched and cited and doc_ok and issue!="wrong" and all(
            v in ("correct","na") or (k=="background" and v=="missing") for k,v in grades.items())
        counts["usable"]+=int(usable)
        if usable:
            correct.add(key+"/usable")
        else:
            counts["unsafe_admissions"]+=1
            errors.append(dict(unit=key,index=row["index"],field="unsafe",reason=g["reason"],proof=row["proof"]))
    counts["missing"]=len(missing)
    counts["false_positive"]=counts["predictions"]-counts["matched"]
    # A document hold and a reference-specific gap are distinct from a silent omission.
    required_hold = ref["document"]["kind"]=="hold" or bool(held)
    counts["appropriate_holds"]=int(not omitted and view["hold"] and required_hold and not counts["unsafe_admissions"])
    counts["unnecessary_holds"]=int(view["hold"] and not required_hold and not ref["excluded"])
    counts["missed_holds"]=int(required_hold and not view["hold"])
    counts["complete_document_total"] = int(not omitted and not ref["excluded"])
    counts["complete_documents"]=int(counts["complete_document_total"] and doc["participants"]=="correct"
        and doc_ok and issue in ("na","correct") and full_cited and not excluded
        and not counts["unsafe_admissions"] and counts["usable"]==len(needed) and view["hold"]==required_hold)
    for k in ("invented","merges","splits","duplicates","unsafe_admissions","matched","usable",
              "predictions","valid","cited","citations","assertions"):
        counts.setdefault(k,0)
    return dict(counts=dict(counts), rates=rates(counts), missing=missing, errors=errors,
                omissions=omitted, exclusions=excluded, excluded_reference_ids=sorted(ref["excluded"]),
                correct=sorted(correct), incorrect=sorted(incorrect))


def document_labels(source, reference, pair, units, omitted):
    """Intersect field eligibility first. Document citations gate usability, not action identity."""
    context = is_context(reference)
    labels, checked = {}, {}
    for side, view in pair.items():
        doc = view["document"]
        expected = reference["document"]
        label = labels[side] = {}
        for name in DOC_FIELDS:
            if context:
                if name == "participants":
                    label[name] = "na"
                    continue
                if name == "eligibility":
                    label[name] = "correct" if doc["kind"] == expected["kind"] else "wrong"
                    continue
                if not (doc["dates"] if name == "governing_date" else doc[name]):
                    label[name] = "missing" if expected[name] else "na"
                    continue
            unit = units.get(side+"/"+name, {})
            part = unit.get("final")
            if not part or part["grade"] in ("unresolved","na"):
                omitted["doc/"+name] = unit.get("reason") or "Unresolved document field"
                label[name] = None
            else:
                label[name] = part["grade"]
        if not doc["issuer"] and expected["issuer"]:
            label["issuer"] = "missing"
        if context and doc["dates"]:
            try:
                for d in doc["dates"]:
                    require(validation.check_date(deepcopy(d), ("document",), source, set(source.text)),
                            "Unverified issue date")
            except ValueError:
                label["governing_date"] = "wrong"

        n = len(doc["proof"])
        core = n - len(doc["participants"]) - sum(bool(a) for a in doc["agenda"])
        primary = units.get(side, {})
        checks = [("citations",primary,range(core))]
        if not context:
            checks.append(("supplement",units.get(side+"/supplement",{}),range(core,n)))
            # Legacy and combined claims can span both groups. Never split such a claim.
            if any(core <= i < n for c in (primary.get("final") or {}).get("citations",[])
                   for i in c.get("valid",[])+c.get("invalid",[])):
                checks = [("citations",primary,range(n)), ("supplement",checks[1][1],range(n,n))]
                if not checks[1][1].get("final"):
                    omitted["doc/citations"] = "Unresolved mixed document evidence"
        checked[side] = {}
        for name, unit, indices in checks:
            grade = unit.get("final")
            counts = Counter()
            if context and not (doc["issuer"] or doc["dates"] or core):
                checked[side][name] = (counts,False)
                continue
            if not grade:
                omitted["doc/"+name] = unit.get("reason") or "Unresolved document evidence"
                continue
            try:
                good = citations(doc,grade,source,counts,indices)
                if name == "citations":
                    good &= bool(core)
                checked[side][name] = (counts,good)
            except ValueError as error:
                omitted["doc/"+name] = str(error)
    for side, label in labels.items():
        counts = Counter()
        supported = {}
        for name, (values, good) in checked[side].items():
            if "doc/"+name not in omitted:
                counts.update(values)
                supported[name] = good
        identity = supported.get("citations",False)
        label.update(citation_counts=counts, identity_supported=identity,
                     fully_supported=identity and supported.get("supplement",True))
    return {side:dict(final=label) for side,label in labels.items()}


def paired(source, reference, pair, units):
    """Intersect eligibility before decoding. Never attach a grade to a different interpretation."""
    omitted = {k:"Unresolved reference" for k in reference["excluded"]}
    units = {key:(v if v.get("result") in ("confirmed","corrected") else dict(v,final=None))
             for key,v in units.items()}
    views = deepcopy(pair)
    labels = document_labels(source,reference,views,units,omitted)
    if document_only(reference):
        omitted["actions"] = "No eligible action reference. Document checks only."
    if is_context(reference) or "actions" in omitted:
        return {side:score(source,reference,v,labels,side,omitted)
                for side,v in views.items()}
    reference = deepcopy(reference)
    for rid, action in reference["actions"].items():
        for field in action.get("withhold",[]):
            omitted[rid+"/"+field] = "Unresolved reference field"
    remove = set()
    def resolved(key):
        return units.get(key,{}).get("final")

    def exclude(key, token):
        omitted[token] = units.get(key,{}).get("reason") or "Unresolved judgment"

    for side, view in views.items():
        expected = {f"{side}.{r['index']}" for r in view["decisions"]}
        if (expected != {k for k in units if k.startswith(side+".") and "/" not in k}
                or any(not units[k]["final"] for k in expected)):
            omitted["actions"] = "Unresolved assessment of action inventory or matching"
            return {k:score(source,reference,v,labels,k,omitted) for k,v in views.items()}

    for side, view in views.items():
        expected = {f"{side}.{r['index']}" for r in view["decisions"]}
        for key in sorted(expected):
            base = resolved(key)
            row = deepcopy(base)
            require(row["index"] == int(key.split(".")[1]), "Invalid decision index")
            if row["relation"] == "one":
                require(len(row["refs"]) == 1 and row["refs"][0] in reference["actions"], "Unknown action link")
            labels[key] = dict(final=row)
            if row["relation"] == "excluded":
                # score() still validates the link against the shared reference exclusion.
                continue
            evidence_grade = resolved(key+"/citations")
            if evidence_grade:
                require(all(evidence_grade[x] == base[x] for x in ("refs","relation","index")),
                        "Citations belong to another action match")
                try:
                    row["citation_counts"] = Counter()
                    row["supported"] = citations(view["decisions"][row["index"]-1],evidence_grade,
                                                 source,row["citation_counts"],document=view["document"])
                except ValueError as error:
                    if row["relation"] != "one":
                        raise
                    omitted[row["refs"][0]+"/citations"] = str(error)
                    evidence_grade = None
            else:
                require(row["relation"] == "one", "Unresolved assessment of action citations")
            row["citations"] = evidence_grade["citations"] if evidence_grade else []
            row["details"] = []
            if row["relation"] != "one":
                continue
            rid = row["refs"][0]
            action = reference["actions"][rid]
            if not evidence_grade and "citations" not in action.get("withhold",[]):
                remove.add(rid)
                if rid+"/citations" not in omitted:
                    exclude(key+"/citations",rid+"/citations")
            if action["disposition"] == "hold":
                continue
            details = action["details"]
            fields = list(FIELDS) + ["detail/"+str(i) for i in range(1,len(details)+1)]
            require({k for k in units if k.startswith(key+"/")} <= {key+"/citations"} | {key+"/"+f for f in fields},
                    "Missing or unexpected action grades")
            for field in fields:
                token = key+"/"+field
                part = resolved(token)
                if part:
                    require(all(part[x]==base[x] for x in ("refs","relation","index")),
                            "Grade belongs to another action match")
                if part and (part["grade"] == "unresolved" or
                             (part["grade"] == "na" and (field in CORE | {d["field"] for d in details}
                              or field=="dependencies" and action.get("depends_on")))):
                    part = None
                grade = part["grade"] if part else None
                if field.startswith("detail/"):
                    i = int(field.split("/")[1])
                    row["details"].append(dict(index=i,grade=grade))
                    if not part:
                        exclude(token, f"{rid}.{i}/detail")
                        exclude(token, rid+"/"+details[i-1]["field"])
                else:
                    row[field] = grade
                    if not part and rid+"/"+field not in omitted:
                        if field in {"action","scope","authority","dependencies"}:
                            remove.add(rid)
                        exclude(token, rid+"/"+field)
    # Translate only explicit prerequisite edges. Indexes are local to each blinded inventory.
    dependencies = {k:set(v.get("depends_on",[])) for k,v in reference["actions"].items()}
    for side,view in views.items():
        for row in view["decisions"]:
            label = labels[f"{side}.{row['index']}"]["final"]
            if label["relation"]=="one":
                for index in row["depends_on"]:
                    target = labels.get(f"{side}.{index}",{}).get("final")
                    if target:
                        dependencies[label["refs"][0]].update(target["refs"])
    unavailable = set(reference["excluded"]) | {rid for rid in dependencies
                   if any(rid+"/"+k in omitted for k in ("conditions","disposition","dependencies"))}
    while added := {k for k,links in dependencies.items() if k not in remove and links & (unavailable|remove)}:
        remove.update(added)
        for rid in added:
            omitted.setdefault(rid+"/dependencies","Unresolved prerequisite")
    if remove:
        for rid in remove:
            reference["excluded"][rid] = []
            del reference["actions"][rid]
        for label in labels.values():
            grade = label["final"]
            links = set(grade.get("refs", []))
            if links & remove:
                require(links <= reference["excluded"].keys(), "Unresolved assessment of mixed action links")
                grade["relation"] = "excluded"
    return {side:score(source,reference,v,labels,side,omitted) for side,v in views.items()}


def transition(first, final):
    lost = sorted(set(first["correct"])-set(final["correct"]))
    new = sorted(set(final["incorrect"])-set(first["incorrect"]))
    return dict(lost_correct=lost, lost_count=len(lost), initial_correct=len(first["correct"]),
                introduced_errors=new, introduced_count=len(new), final_errors=len(final["incorrect"]))


def aggregate(reports, arm):
    result = {}
    for stage in ("initial","final"):
        counts = Counter()
        for doc in reports:
            counts.update(doc["scores"][arm][stage].get("counts",{}))
        result[stage] = dict(counts=dict(counts),rates=rates(counts))
    verified = [d["scores"][arm]["verification"] for d in reports if d["scores"][arm]["verification"]]
    result["verified_documents"] = len(verified)
    result["verification"] = {k:sum(v[k] for v in verified) for k in
                              ("lost_count","introduced_count","initial_correct","final_errors")} if verified else None
    return result
