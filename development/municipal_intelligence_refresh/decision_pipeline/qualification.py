"""Read-only qualification. No model access or label creation. Never imported by Desk workers."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

import decision_transfer as transfer
import decision_history as history
import desk_scope as scope
from desk_scope import fingerprint
from store import require, dump, sha

FIELDS = ("procedure", "authority", "date", "vote", "finance", "conditions", "evidence")
OPTIONAL = {"vote", "finance", "conditions"}


def cohort(inputs):
    rows = inputs["cases"]
    result = {r["sha256"]: r for r in rows}
    require(set(inputs) == {"code", "cases"} and rows and len(rows) == len(result) and all(
        set(r) == {"doc", "sha256", "pages"} and r["doc"] == "doc-" + key[:20] and
        len(key) == 64 and type(r["pages"]) is int and r["pages"] > 0 for key, r in result.items()),
        "Use a complete, unique, answer-free cohort")
    return result


def capture(inputs, runs, edition):
    """Reconstruct all predictions from their owner evidence. No arbitrary prediction JSON."""
    cases = cohort(inputs)
    require(set(cases) == set(runs), "Missing or extra run")
    results = {}
    for key, case in cases.items():
        if runs[key] is None:
            observed = scope.observe(scope.inputs(edition), inputs["code"], case["doc"], key, verify_bytes=True)
            source = observed["source"]
            require(source["reason"] == "Context only" and source["pages"] == case["pages"],
                    "Only pre-screened context may omit a run")
            results[key] = dict(status="screened_context", receipt=observed["binding"], items={})
            continue
        work = Path(runs[key])
        with transfer.workspace(work) as db:
            record, d = scope.selected(db)
            require(not record["synthetic"] and d["doc"] == case["doc"] and d["sha"] == key
                    and str(record["selected"]["source"]["municipality"]["code"]) == inputs["code"]
                    and record["selected"]["source"]["pages"] == case["pages"]
                    and not scope.busy(db) and record["grant"] and not record["invalid"], "Invalid run identity")
            scope.check_active(db, d)
            require(scope.live(record)["binding"] == record["binding"], "Changed original")
            items = {}
            receipt = transfer.admission(db, d["key"])
            if d["stage"] == "done":
                data = transfer.payload(db, work)
                items = {r["register_id"]: r for r in data["decisions"]}
                state = "admitted" if items else "zero"
                if items:
                    receipt = sha((dump(data) + "\n").encode())
                    file = work / "exports" / (receipt + ".json")
                    check = history.validate(work, file)
                    require(check["valid"] and (not record["previous"] or check.get("recovery")),
                            "Incomplete history")
            elif d["stage"] == "context":
                state = "context"
            elif db.execute("select 1 from batch_steps where state in ('failed','interrupted')").fetchone() or db.execute(
                "select 1 from issues where blocking and closed is null and category in ('Rendering','Source integrity')"
            ).fetchone():
                state = "failed"
            else:
                require(d["stage"] == "hold", "Unfinished case cannot be scored")
                state = "held"
            results[key] = dict(status=state, receipt=receipt, items=items)
    return results


def reviewed(pair, binding, case, visibility):
    """Compare sealed independent judgments by stable unit. No scorer votes on meaning."""
    require(set(pair) == {"initial", "independent", "adjudication"}, "validation_incomplete")
    actors = set()
    def check(row, view):
        require(row and row["actor"].strip() and row["actor"] not in actors
                and row["method"] in ("AI", "human") and row["visibility"] == view
                and row["binding"] == binding and row["pages"] == list(range(1, case["pages"]+1))
                and row["reason"].strip() and isinstance(row["uncertainty"], str)
                and isinstance(row["labels"], dict), "validation_incomplete or evidence changed")
        actors.add(row["actor"])
        return row["labels"]
    a, b = (check(pair[k], visibility) for k in ("initial", "independent"))
    require(all("document" in r for r in (a,b)) if visibility == "original_only" else set(a)==set(b),
            "Incomplete independent inventory")
    for source in (a, b):
        for value in source.values():
            require(value["reason"].strip() and isinstance(value["uncertainty"], str)
                    and value["pages"] and all(type(n) is int and 0 < n <= case["pages"] for n in value["pages"]),
                    "Missing judgment or locator")
    def claims(labels, k):
        return {f: v for f, v in labels.get(k, {}).items() if f != "reason"}
    disputed = {k for k in a.keys() | b.keys() if k not in a or k not in b or claims(a, k) != claims(b, k) or
                any(side.get(k, {}).get("result") == "unable_to_judge" for side in (a, b))}
    verdict = pair["adjudication"]
    final = dict(a)
    if disputed:
        changes = check(verdict, "disputes_and_source")
        require(set(changes) == disputed and verdict["accounts"] == fingerprint([a, b]),
                "Adjudicate only actual disagreements")
        for k, decision in changes.items():
            require(decision["reason"].strip() and decision["choose"] in ("initial", "independent"),
                    "Unresolved source judgment")
            source = a if decision["choose"] == "initial" else b
            if k in source:
                final[k] = source[k]
            else:
                final.pop(k, None)
    else:
        require(verdict is None, "Unexpected adjudication")
    require(all(value["result"] != "unable_to_judge" for value in final.values()), "Unresolved reference")
    return final, actors


def references(inputs, pairs):
    cases = cohort(inputs)
    require(set(pairs) == set(cases), "Incomplete reference coverage")
    truth, actors = {}, set()
    for key, case in cases.items():
        labels, readers = reviewed(pairs[key], fingerprint([inputs, key]), case, "original_only")
        actors.update(readers)
        status = labels["document"]["result"]
        units = {k: v for k, v in labels.items() if k != "document"}
        require(status in ("decisions", "zero", "abstain") and bool(units) == (status == "decisions"),
                "Explicit complete inventory required, including zero and abstentions")
        for label in units.values():
            require(label["result"] == "decision" and
                    all(isinstance(label[k], str) and label[k].strip() or k in OPTIONAL and label[k] is None
                        for k in (*FIELDS, "subject")), "Incomplete decision reference")
        truth[key] = dict(status=status, items=units)
    require(any(len(t["items"]) > 1 for t in truth.values()) and any(
        t["status"] == "zero" for t in truth.values()), "Need a verified multi-decision document and a verified zero")
    return truth, actors


def rate(n, d):
    return dict(numerator=n, denominator=d, rate=n/d if d else None)


def score(inputs, pairs, predictions, assessments):
    truth, readers = references(inputs, pairs)
    require(set(truth) == set(predictions) and set(assessments) ==
            {k for k, v in predictions.items() if v["items"]}, "Incomplete run or prediction review")
    counts, statuses, correct, applicable = Counter(duplicates=0, fragments=0, splits=0, merges=0,
        unsupported_relations=0, affected_predictions=0, spurious=0), Counter(), Counter(), Counter()
    cases = {}
    for key, case in cohort(inputs).items():
        reference, prediction = truth[key], predictions[key]
        refs, produced = reference["items"], prediction["items"]
        expected, state = reference["status"], prediction["status"]
        statuses[state] += 1
        require(state in ("admitted", "zero", "held", "failed", "screened_context", "context")
                and bool(produced) == (state == "admitted"), "Invalid prediction state")
        counts["reference_decisions"] += len(refs)
        counts["predictions"] += len(produced)
        counts["abstain_expected"] += expected == "abstain"
        counts["correct_abstentions"] += expected == "abstain" and state == "held"
        counts["unnecessary_holds"] += state == "held" and expected != "abstain"
        counts["zero_expected"] += expected == "zero"
        counts["correct_zeros"] += expected == "zero" and state in ("context", "screened_context", "zero")
        marks = {}
        if produced:
            marks, judges = reviewed(assessments[key], fingerprint([inputs, key, reference, prediction]),
                                     case, "original_reference_prediction")
            require(not readers.intersection(judges) and set(marks) == set(produced),
                    "Missing or non-independent prediction review")
        whole, parts, merged = defaultdict(list), defaultdict(list), []
        for pid, mark in marks.items():
            targets = mark["matches"]
            require(isinstance(targets, list) and len(targets) == len(set(targets))
                    and set(targets) <= refs.keys() and type(mark["unsupported_relations"]) is int
                    and mark["unsupported_relations"] >= 0, "Unreviewed match or attribution")
            counts["unsupported_relations"] += mark["unsupported_relations"]
            counts["affected_predictions"] += bool(mark["unsupported_relations"])
            kind = mark["result"]
            if not targets:
                require(kind == "spurious", "Unexpected match")
                counts["spurious"] += 1
            elif len(targets) > 1:
                require(kind == "merge", "Unmarked merge")
                merged.append(pid)
            else:
                unit, = targets
                require(kind in ("whole", "fragment"), "Unknown boundary")
                if kind == "fragment":
                    parts[unit].append(pid)
                    continue
                whole[unit].append(pid)
                for field in FIELDS:
                    value = mark[field]
                    if value is None:
                        require(field in OPTIONAL and refs[unit][field] is None, "Skipped material fact")
                    else:
                        require(type(value) is bool, "Unresolved field")
                        applicable[field] += 1
                        correct[field] += value
        counts["true_positive"] += len(whole)
        counts["duplicates"] += sum(len(ids)-1 for ids in whole.values())
        counts["splits"] += sum(len(ids) > 1 for ids in parts.values())
        counts["fragments"] += sum(map(len, parts.values()))
        counts["merges"] += len(merged)
        cases[key] = dict(status=state, expected=expected, matched=dict(whole), fragments=dict(parts),
                          merges=merged, missed=sorted(refs.keys()-whole.keys()))
    tp, p, r = counts["true_positive"], counts["predictions"], counts["reference_decisions"]
    counts.update(false_positive=p-tp, false_negative=r-tp)
    return dict(inputs=fingerprint(inputs), reference=fingerprint(pairs), assessed=fingerprint(assessments),
                predictions=fingerprint(predictions), cases=cases, status_counts=statuses, counts=counts,
                detection=dict(precision=rate(tp, p), recall=rate(tp, r)),
                accuracy={field: rate(correct[field], applicable[field]) for field in FIELDS},
                unsupported=rate(counts["affected_predictions"], p),
                correct_abstention=rate(counts["correct_abstentions"], counts["abstain_expected"]),
                unnecessary_hold=rate(counts["unnecessary_holds"], len(cases)-counts["abstain_expected"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "references", "runs", "edition", "assessments"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    def read(path):
        def unique(pairs):
            require(len(pairs) == len(dict(pairs)), "Duplicate key")
            return dict(pairs)
        return json.loads(path.read_bytes(), object_pairs_hook=unique)
    inputs, pairs = read(args.inputs), read(args.references)
    references(inputs, pairs)
    predictions = capture(inputs, read(args.runs), args.edition)
    print(dump(score(inputs, pairs, predictions, read(args.assessments))))
