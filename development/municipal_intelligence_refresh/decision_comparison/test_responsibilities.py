"""Contract first. Synthetic independent judgments only, never archived scores."""
from . import assessment as A, scoring as S, test_comparison as pair, validation
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src, answer, project


def test_only_assertions_need_citations(src):
    views, units = pair.granular()
    grade = units["X.2/citations"]["final"]
    before = S.paired(src,pair.ref(),views,units)["X"]
    for responsibility in ("inherited_meeting","agenda_positions","absent_actor"):
        grade["citations"].append(dict(responsibility=responsibility))
    assert S.paired(src,pair.ref(),views,units)["X"] == before
    grade["citations"].append(dict(field="ref",claim="מספר סעיף מודפס", valid=[], invalid=[]))
    after = S.paired(src,pair.ref(),views,units)["X"]
    assert after["counts"]["usable"] == 1 and after["rates"]["citation_completeness"]<1
    grade["citations"].pop()
    views["X"]["decisions"][1]["day"]="2025-06-09"
    bad = S.paired(src,pair.ref(),views,units)["X"]
    assert bad["counts"]["usable"] == 1 and "r2/action_date" in bad["incorrect"]


def test_issue_date_is_separate_from_verified_meeting(src):
    initial = answer()
    issue = initial["meeting"]["dates"].pop(0)
    reference = pair.ref()
    reference["document"].update(issue_date=issue["value"])
    A.validate_vote(reference["document"],src,set(src.text))
    view = A.neutral(project(initial))
    report = pair.grade(src,view,pair.good(view),reference)
    assert report["rates"]["issue_date"]==0 and report["rates"]["governing_date"]==1
    assert report["counts"]["usable"]==2 and not report["counts"]["complete_documents"]
    initial["meeting"]["dates"].append(issue)
    view = A.neutral(project(initial))
    assert pair.grade(src,view,pair.good(view),reference)["rates"]["issue_date"]==1
    view["document"]["dates"][1]["value"]="2025-05-14"
    assert "doc/issue_date" in pair.grade(src,view,pair.good(view),reference)["incorrect"]


def test_background_does_not_create_a_condition(src):
    initial = answer()
    reference = pair.ref()
    reference["actions"]["r1"]["details"][0]["field"]="background"
    view = A.neutral(project(initial))
    grades = pair.good(view)
    grades["decisions"][0]["details"][0]["grade"]="missing"
    result = pair.grade(src,view,grades,reference)
    assert result["rates"]["conditions"]==1 and result["rates"]["background"]<1
    assert result["counts"]["usable"]==2
    grades["decisions"][0]["conditions"]="missing"
    assert pair.grade(src,view,grades,reference)["counts"]["usable"]==1


def test_judges_must_correct_mixed_responsibilities_before_grading(src):
    data=answer()
    data["meeting"]["dates"].pop(0)
    data["items"][1]["ref"]=None
    views={s:A.neutral(project(data)) for s in ("X","Y")}
    votes={s:pair.good(v) for s,v in views.items()}
    doc=votes["X"]["document"]
    item=votes["X"]["decisions"][1]
    doc["governing_date"]="missing"
    doc["citations"].append(dict(field="issue_date",claim="ביטוי כלשהו",valid=[],invalid=[]))
    item["citations"].append(dict(field="action_date",claim="נוסח שרירותי",valid=[],invalid=[]))
    validation.structure(votes,A.JUDGMENTS)
    def check():
        return A.draft_feedback(votes,src,set(src.text),A.JUDGMENTS,dict(pair=views))["blocked"]
    assert set(check())=={"X","X/governing_date","X.2/citations"}
    doc["citations"][-1]=dict(responsibility="absent_issue_date")
    doc["governing_date"]="correct"
    item["citations"][-1]=dict(responsibility="inherited_meeting")
    item["citations"].extend(dict(responsibility=r) for r in ("absent_ref","absent_actor","agenda_positions"))
    validation.structure(votes,A.JUDGMENTS)
    assert check()=={}
    units={k:dict(final=v,result="confirmed") for k,v in A.judgment_units(votes,views).items()}
    results=S.paired(src,pair.ref(),views,units)
    assert results["X"]==results["Y"] and results["X"]["counts"]["usable"]==2
    assert results["X"]["rates"]["issue_date"]==0
    views["X"]["decisions"][1]["ref"]="14"
    assert S.paired(src,pair.ref(),views,units)["X"]["counts"]["usable"]==1
    views["X"]["document"]["dates"][0]["printed"]="1/5/25"
    assert S.paired(src,pair.ref(),views,units)["X"]["counts"]["usable"]==0
