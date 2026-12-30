"""Invented accounting ledgers. No measured pipeline accuracy."""
from copy import deepcopy

import pytest
from qualification import FIELDS, fingerprint, score, references, reviewed


def pair(labels, binding, view="original_only"):
    def row(actor):
        return dict(binding=binding, actor=view+actor, method="AI", visibility=view,
                    pages=[1, 2], reason="Complete inventory", uncertainty="", labels=deepcopy(labels))
    return dict(initial=row("a"), independent=row("b"), adjudication=None)


def label(result, **values):
    return dict(result=result, pages=[1], reason="Fixture", uncertainty="", **values)


def fixture():
    keys = [str(n)*64 for n in range(1, 5)]
    inputs = dict(code="4100", cases=[dict(doc="doc-"+key[:20], sha256=key, pages=2) for key in keys])
    refs, predictions = {}, {}
    for key, result, status in zip(keys, ["decisions", "zero", "abstain", "decisions"],
                                   ["admitted", "zero", "held", "held"]):
        labels = dict(document=label(result))
        if result == "decisions":
            for unit in ["a", "b", "c"]:
                labels[unit] = label("decision", subject=unit, **{k:k for k in FIELDS})
        refs[key] = pair(labels, fingerprint([inputs, key]))
        predictions[key] = dict(status=status, receipt="example", items={})
    truth, _ = references(inputs, refs)
    first = keys[0]
    marks = {str(i):label(kind, matches=matches, unsupported_relations=int(i==1),
                          **{k: not (i==1 and k=="vote") for k in FIELDS})
             for i,(kind,matches) in enumerate([("whole", ["a"]), ("whole", ["a"]), ("fragment", ["b"]),
              ("fragment", ["b"]), ("merge", ["b","c"]), ("spurious", [])])}
    predictions[first]["items"] = {k:dict(example=k) for k in marks}
    assessments = {first:pair(marks, fingerprint([inputs,first,truth[first],predictions[first]]),
                              "original_reference_prediction")}
    return inputs, refs, predictions, assessments


def test_full_accounting():
    result = score(*fixture())
    n = result["counts"]
    assert (n["true_positive"], n["false_positive"], n["false_negative"]) == (1,5,5)
    assert n["splits"] == n["merges"] == n["duplicates"] == n["spurious"] == 1
    assert n["unsupported_relations"] == n["correct_zeros"] == 1
    assert n["correct_abstentions"] == n["unnecessary_holds"] == 1
    assert result["accuracy"]["vote"]["numerator"] == 1
    assert result["accuracy"]["finance"]["denominator"] == 2


@pytest.mark.parametrize("issue", ["missing","omitted run","reused","partial","prediction","skip","unknown","no zero",
                                   "changed input","leak","adjudicator","missing field"])
def test_cannot_score(issue):
    inputs, refs, predictions, assessments = fixture()
    key = next(iter(refs))
    row = refs[key]["independent"]
    if issue=="missing":
        refs.pop(key)
    elif issue=="omitted run":
        predictions.pop(key)
    elif issue=="reused":
        row["actor"] = refs[key]["initial"]["actor"]
    elif issue=="partial":
        row["pages"].pop()
    elif issue=="prediction":
        predictions[key]["items"].pop("0")
    elif issue=="skip":
        assessments[key]["independent"]["labels"].pop("0")
    elif issue=="unknown":
        row["labels"]["a"]["result"] = "unable_to_judge"
    elif issue=="no zero":
        for role in ["initial","independent"]:
            refs["2"*64][role]["labels"]["document"]["result"] = "abstain"
    elif issue=="changed input":
        inputs["cases"][0]["pages"] = 1
    elif issue=="leak":
        row["visibility"] = "historical_answers"
    elif issue=="adjudicator":
        refs[key]["adjudication"] = row
    elif issue=="missing field":
        for role in ["initial","independent"]:
            refs[key][role]["labels"]["a"]["finance"] = ""
    with pytest.raises(ValueError):
        score(inputs,refs,predictions,assessments)


def test_disputed_inventory():
    inputs, refs, _, _ = fixture()
    key = next(iter(refs))
    case = inputs["cases"][0]
    sample = refs[key]
    sample["independent"]["labels"].pop("b")
    bind = fingerprint([inputs,key])
    sample["adjudication"] = dict(sample["independent"], actor="third", visibility="disputes_and_source",
        accounts=fingerprint([sample[n]["labels"] for n in ("initial","independent")]),
        labels={"b":dict(choose="initial",reason="Distinct motion on page 1")})
    assert "b" in reviewed(sample,bind,case,"original_only")[0]
    sample["adjudication"]["labels"]["a"] = sample["adjudication"]["labels"]["b"]
    with pytest.raises(ValueError):
        reviewed(sample,bind,case,"original_only")


def test_cli_capture_rejects_synthetic_even_when_verified(tmp_path):
    import qualification
    from test_decision_transfer import Example
    from test_passages import finish, scripted
    f = Example(tmp_path)
    assert finish(f,scripted(f.reading)) == "done"
    case = dict(doc=f.doc, sha256=f.sha, pages=1)
    with pytest.raises(ValueError, match="Invalid run identity"):
        qualification.capture(dict(code="4100",cases=[case]),{f.sha:str(f.work)},f.edition)

