"""Offline comparison only. No researcher imports or original-document labels."""
from collections import defaultdict

import qualification as q
from desk_scope import fingerprint
from store import require


def inventories(candidate):
    """Keep role-local identifiers distinct, including rejected proposals."""
    require(candidate["mode"]=="diagnostic" and not candidate["admission_credit"] and not candidate["export"]
            and not (candidate["private"].keys() & candidate["items"].keys()), "Invalid diagnostic partition")
    rows = {f"{role}:{i}":a for role,account in candidate["research"].items()
            for i,a in enumerate(account["actions"],1)}
    for stage,key in (("private","private"),("verified","items")):
        rows.update({stage+":"+k:v for k,v in candidate[key].items()})
    return rows


def score(case,reference,candidate,pair):
    """Require independent original-based judgments before counting unique reference acts."""
    require(candidate["source"]==case["sha256"], "Wrong diagnostic source")
    labels,actors = q.reviewed(pair,fingerprint([case,reference,candidate]),case,"original_reference_prediction")
    require(labels.keys()==inventories(candidate).keys(), "Incomplete grading coverage")
    refs = reference["items"]
    discovered = {k:set() for k in candidate["research"]}
    supported = set()
    whole = defaultdict(list)
    strict = set()
    failures = {}
    for key,label in labels.items():
        role,_ = key.split(":",1)
        kind,targets = label["result"],label["matches"]
        require(isinstance(targets,list) and len(targets)==len(set(targets)) and set(targets)<=refs.keys()
                and ((kind=="spurious" and not targets) or (kind=="merge" and len(targets)>1)
                     or (kind in ("whole","fragment") and len(targets)==1)), "Invalid reference match")
        if kind!="whole":
            if role=="verified":
                failures[key]=[kind]
            continue
        target, = targets
        if role in discovered:
            discovered[role].add(target)
        elif role=="private":
            require(type(label["supported"]) is bool, "Missing scoped support assessment")
            if label["supported"]:
                supported.add(target)
        else:
            whole[target].append(key)
    # Phase 5C.4 strict whole-decision rules apply exclusively to verified candidates.
    for target,ids in whole.items():
        for key in ids:
            label = labels[key]
            reasons = ["duplicate"] if len(ids)>1 else []
            for field in (*q.FIELDS,"identity","complete","no_invention"):
                check = label[field]
                require(type(check) is bool or check is None and field in q.OPTIONAL
                        and refs[target][field] is None, "Missing strict assessment")
                if check is False:
                    reasons.append(field)
            unsupported = label["unsupported_relations"]
            require(type(unsupported) is int and unsupported>=0, "Unreviewed attribution")
            if unsupported:
                reasons.append("unsupported_relationship")
            if reasons:
                failures[key]=reasons
            else:
                strict.add(target)
    def coverage(keys):
        return dict(matched=sorted(keys),missed=sorted(refs.keys()-keys),recall=q.rate(len(keys),len(refs)))
    count = len(candidate["items"])
    passed = candidate["complete"] and not candidate.get("discrepancy") and not candidate["private"]
    return dict(discovery=dict(**coverage(set().union(*discovered.values())),
                               by_role={k:coverage(v) for k,v in discovered.items()}),
                private=coverage(supported),verified=dict(**coverage(whole),precision=q.rate(len(whole),count)),
                strict=dict(**coverage(strict),precision=q.rate(len(strict),count),failures=failures),
                document_complete=candidate["complete"],verified_passing_document_checks=coverage(whole if passed else ()),
                admission_credit=False,
                register_eligible=False,graders=sorted(actors))
