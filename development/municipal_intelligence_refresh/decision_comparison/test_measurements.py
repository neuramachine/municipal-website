"""Scripted checks of evidence boundaries and denominators. No municipal labels."""
from copy import deepcopy
import json

import pytest

from development.municipal_intelligence_refresh.decision_hebrew import test_pipeline as fake
from development.municipal_intelligence_refresh.decision_hebrew.test_pipeline import catalogue, src
from . import assessment as A, responses, review, runner, scoring, test_comparison as pair


def context(dated=True):
    a = fake.answer()
    a.update(items=[],agenda=[])
    a["meeting"].update(kind="context",authority=None,meeting_type=None,number=None,
                        dates=a["meeting"]["dates"][:int(dated)])
    return a


def reference(dated=True):
    doc = dict(pair.reference()["document"],kind="context",issue_date=None,role="document" if dated else "none",
               governing_date="2025-05-12" if dated else None,
               proof=[fake.proof(fake.HEADER),fake.proof(fake.ISSUED)])
    return dict(document=doc,actions={},excluded={})


@pytest.mark.parametrize("dated",[False,True])
def test_context_date_and_reference(src,dated):
    a = context(dated)
    r = fake.result(a,src)
    m = r["meeting"]
    ref = reference(dated)["document"]
    assert r["status"] == "context" and not r["records"] and m["date"] is None
    assert m["issuer"] == ref["issuer"] and m["dates"] == a["meeting"]["dates"]
    assert bool(m["date_context"]) == dated
    A.validate_vote(ref,src,set(src.text))
    for final in (None,r):
        doc = A.neutral(fake.project(a),final)["document"]
        assert all(doc[k]==ref[k] for k in ("issuer","role","governing_date","kind"))
    with pytest.raises(ValueError):
        A.validate_vote(dict(ref,role="meeting"),src,set(src.text))
    with pytest.raises(ValueError):
        A.reference_view(dict(units={"doc":dict(final=ref,result="confirmed"),
                                     "r1":dict(final=None,initial=None,independent=None)}))


def test_parallel_dates_and_deadline(src):
    a = context()
    title = 'י"ג אדר תשפ"ו\n02  מרץ2026'
    deadline = "מועד הגשה 19.03.2026"
    src.text[1] += "\n"+title+"\n"+deadline
    a["meeting"]["dates"] = [dict(role="document",printed=t,value="2026-03-02",proof=fake.proof(title))
                             for t in title.splitlines()]
    result = fake.result(a,src)
    assert result["meeting"]["dates"] == a["meeting"]["dates"]
    assert not result["meeting"]["date"]
    a["meeting"]["dates"].append(dict(role="document",printed="19.03.2026",value="2026-03-19",
                                      proof=fake.proof(deadline)))
    assert fake.result(a,src)["meeting"] is None
    a["meeting"]["dates"][-1]["value"] = None
    assert fake.result(a,src)["meeting"] is None


@pytest.mark.parametrize("bad",["meeting","signature","separate_action","deadline","wrong_day","missing","issuer"])
def test_context_rejects_bad_metadata(src,bad):
    a = context()
    m = a["meeting"]
    d = m["dates"][0]
    if bad == "issuer":
        m["issuer"] = "מועצה אחרת"
    elif bad == "wrong_day":
        d["value"] = "2025-05-13"
    elif bad == "missing":
        d["proof"] = fake.proof(fake.HEADER)
    else:
        d["role"] = bad
    assert fake.result(a,src)["meeting"] is None


def test_context_visual_dates_need_page_and_claim(src):
    a = context()
    a["meeting"]["dates"][0]["proof"]["source"] = "visual"
    pick = dict(fake.ruling("meeting"),proof=[fake.proof(fake.HEADER)])
    assert fake.result(a,src)["meeting"] is None
    assert fake.result(a,src,picks=[pick])["meeting"] is None
    pick["proof"].append(fake.proof(fake.ISSUED))
    assert fake.result(a,src,picks=[pick],seen=[2])["meeting"] is None
    assert fake.result(a,src,picks=[pick])["status"] == "context"
    assert fake.result(a,src,picks=[dict(pick, a=[])])["meeting"] is None


def test_context_never_admits_an_action(src):
    a = fake.answer()
    a["meeting"] = context()["meeting"]
    final = fake.result(a,src)
    assert final["status"]=="needs_review" and not final["records"]
    assert final["meeting"]["kind"]=="context" and "items:1" in final["blocked"]
    assert all(d["day"] is None for d in A.neutral(fake.project(a))["decisions"])
    seen = scoring.measurements(src,reference(),fake.project(a),final)
    assert seen["initial"]["context_false_positives"] == 2
    assert seen["final"]["context_false_positives"] == 0 and seen["final"]["held"]
    assert seen["final"]["blocked"] and seen["initial"]["classification_agreement"]


def test_punctuation_never_licenses_changes():
    text = 'דנה אישרה 1,200 ש״ח ביום 5/5/25 בכפוף להיתר.'
    def vote(s):
        return dict(pair.basis(),grade="correct",proof=[fake.proof(s,1,"visual")])
    other = text[:-1].replace("״",'"').replace(" ", "  \u200e")
    assert A.dispute_reason(vote(text),vote(other)) == "visual_check"
    assert not A.adjudication_failures(vote(text),vote(other))
    for before,after in (("1,200","1,201"),("דנה","דינה"),("ש״ח","דולר"),("5/5/25","5/6/25"),
                         ("אישרה","לא אישרה"), ("בכפוף להיתר","ללא היתר"),(".","?"),(".","...")):
        changed = vote(text.replace(before,after))
        assert A.dispute_reason(vote(text),changed) == "different_evidence"
        assert "visual_unconfirmed" in A.adjudication_failures(vote(text),changed)
    assert not review.corroborated(fake.proof("סך 100"),[fake.proof("סך 100.25")])
    assert A.dispute_reason(vote(text),dict(vote(text),grade="wrong")) == "conflicting_readings"
    assert A.dispute_reason(vote(text),None)=="invalid_or_uncertain"


class ContextReader:
    def __init__(self,db,visual=False,disagree=False):
        self.db,self.visual,self.disagree = db,visual,disagree
        self.calls = []

    def ask(self,src,role,instructions,packet,schema):
        self.calls.append(role)
        assert set(packet["documents"]) == {"X"}
        assert "decisions" not in packet and "pair" not in packet
        assert "participants" not in schema["properties"]
        if schema == A.PICKS:
            requests = packet["disputes"]
            assert set(requests) == {"X/issuer"}
            if self.disagree:
                assert requests["X/issuer"]["dispute"] == "conflicting_readings"
                choice = "a"
            else:
                assert set(requests["X/issuer"]) == {"shared"}
                choice = "confirm"
            data = dict(resolutions=[dict(id="X/issuer",choose=choice,**pair.basis())])
        else:
            doc = packet["documents"]["X"]
            grade = pair.checks(doc)
            grade["proof"].append(fake.proof(fake.ISSUED))
            if self.visual:
                grade["proof"].append(fake.proof(fake.HEADER,1,"visual"))
            grade.update(issuer="wrong" if self.disagree and role.endswith("independent") else "correct",
                         support=dict(citations=[0,1],issuer=[2 if self.visual else 0]))
            if doc["dates"]:
                grade["governing_date"]="correct"
                grade["support"]["governing_date"]=[1]
            data = {"X":grade}
        return dict(images=list(src.text),answer=data)


@pytest.mark.parametrize("dated,visual,conflict",[(True,False,False),(False,True,False),(True,False,True)])
def test_focused_pair_and_exact_reuse(src,tmp_path,dated,visual,conflict):
    a = context(dated)
    final = fake.result(a,src)
    with responses.workspace(tmp_path) as db:
        reader = ContextReader(db,visual,conflict)
        output = runner.evaluate(src,reader,reference(dated),dict(api=(fake.project(a),final),direct=(fake.project(a),final)),tmp_path)
        assert not output["incomplete"]
        assert len(reader.calls) == (3 if visual or conflict else 2)
        assert output["assessments"]["final"]["reused_from"]=="initial"
        for arm in output["scores"].values():
            for stage in ("initial","final"):
                score = arm[stage]
                assert score["counts"]["complete_documents"] == 1 and score["counts"]["empty_inventory"] == 1
                assert score["rates"]["citation_validity"] == 1
                assert all(score["rates"][k] is None for k in ("precision","recall","f1","usable_recall","participants"))
        assert not responses.spending(db)["unknown"]
        assert not db.execute("select * from requests").fetchall()


def test_context_missing_and_false_positives(src):
    a = context()
    b = deepcopy(a)
    b.update(items=fake.answer()["items"],agenda=fake.answer()["agenda"])
    views = {"X":A.neutral(fake.project(a)),"Y":A.neutral(fake.project(b))}
    audit = A.assess(ContextReader(None),src,"initial",dict(reference=reference(),pair=views))
    grades = scoring.paired(src,reference(),views,audit["units"])
    assert grades["Y"]["counts"]["context_false_positives"] == 2
    assert grades["Y"]["counts"]["complete_documents"] == 0
    assert grades["Y"]["rates"]["f1"] is None
    audit["units"]["X"]["final"] = None
    for score in scoring.paired(src,reference(),views,audit["units"]).values():
        assert score["rates"]["eligibility"] == score["rates"]["issuer"] == 1
        assert score["rates"]["citation_validity"] is None
        assert score["counts"]["complete_document_total"] == 0
    held = dict(meeting=None,status="needs_review",records=[],review={},agenda={})
    views = {k:A.neutral(a,held) for k in ("X","Y")}
    reader = ContextReader(None)
    audit = A.assess(reader,src,"final",dict(reference=reference(),pair=views))
    assert not reader.calls and not audit["units"]
    for score in scoring.paired(src,reference(),views,{}).values():
        assert score["rates"]["issuer"] == score["rates"]["governing_date"] == 0
        assert score["counts"]["empty_inventory"] == 1 and not score["counts"]["complete_documents"]
    assert scoring.measurements(src,reference(),None,None)["initial"]["actions"] is None


def test_same_visual_claim_only_once(src):
    views, _ = pair.granular()
    class Reader:
        def ask(self,source,role,instructions,packet,schema):
            if schema==A.PICKS:
                assert set(packet["disputes"]) == {"X/issuer","X/governing_date","Y/governing_date"}
                data = dict(resolutions=[dict(id=k,choose="confirm",**pair.basis()) for k in packet["disputes"]])
            else:
                data = {k:pair.good(v) for k,v in views.items()}
                for k, row in data.items():
                    doc = row["document"]
                    doc["proof"] += [fake.proof(fake.HEADER,1,"visual"),fake.proof(fake.ISSUED,1,"visual")]
                    doc["support"].update(issuer=[1],governing_date=[1 if k=="X" else 2])
            return dict(answer=data,images=[1,2,3])
    audit = A.assess(Reader(),src,"initial",dict(pair=views,reference=pair.ref()))
    assert audit["units"]["Y/issuer"]["verified_with"] == "X/issuer"
    assert audit["units"]["Y/issuer"]["final"]
    assert not audit["units"]["Y/governing_date"]["final"]


def test_invalid_citations_and_omitted_detail_are_local(src):
    views, units = pair.granular()
    units["X"]["final"]["citations"][0]["valid"] = [99]
    del units["Y.1/detail/1"]
    for score in scoring.paired(src,pair.ref(),views,units).values():
        assert score["counts"]["matched"] == 2
        assert not score["counts"]["usable_references"]
        assert set(score["omissions"])=={"doc/citations","r1.1/detail","r1/ownership"}
        assert score["rates"]["ownership"] == 1
        assert score["counts"]["ownership_total"] == 1
        assert score["rates"]["detail"] is None


def test_failure_preserves_observations_without_retry(src,tmp_path):
    a = fake.answer()
    final = fake.result(a,src)
    with responses.workspace(tmp_path) as db:
        class Reader:
            def ask(self,src,role,instructions,packet,schema):
                if role == "final.initial":
                    raise TimeoutError()
                assert role.startswith("initial.")
                return dict(images=list(src.text),answer={k:pair.good(v) for k,v in packet["pair"].items()})
        reader = Reader()
        reader.db = db
        with pytest.raises(TimeoutError):
            runner.evaluate(src,reader,pair.ref(),dict(api=(fake.project(a),final),direct=(fake.project(a),final)),tmp_path)
        assert not (tmp_path/"scores.json").exists()
        prior = json.loads((tmp_path/"initial-assessment.json").read_text())
        assert prior["anonymous_scores"]["X"]["counts"]["matched"] == 2
        data = json.loads((tmp_path/"measurements.json").read_text())
        assert data["api"]["final"]["actions"] == 2
        assert data["direct"]["initial"]["evidence"]["actions_with_proof"]==2


def test_provisional_votes_are_not_denominators(src):
    views, units = pair.granular()
    units["X/participants"]["result"] = "validation_not_run"
    units["Y.1/action_date"]["result"] = "validation_incomplete"
    for grade in scoring.paired(src,pair.ref(),views,units).values():
        assert grade["counts"]["action_date_total"] == 1
        assert grade["counts"]["usable_references"] == 1
        assert grade["rates"]["participants"] is None
        assert grade["counts"]["matched"] == 2 and not grade["counts"]["complete_document_total"]
    with pytest.raises(ValueError,match="Unvalidated"):
        A.reference_view(dict(units={"doc":dict(final=reference()["document"],result="pending")}))


def test_conflicting_context_dates_across_readers(src):
    a,b = context(),context()
    src.text[1] += "\nמועד המסמך 13.05.2025"
    b["meeting"]["dates"][0].update(printed="13.05.2025",value="2025-05-13",
                                     proof=fake.proof("מועד המסמך 13.05.2025"))
    pick = dict(fake.ruling("meeting", choice="unable_to_judge"),proof=a["meeting"]["proof"]+[fake.proof(fake.ISSUED)])
    assert not fake.result(a,src,b,[pick])["meeting"]
    doc = reference()["document"]
    audit = dict(units={"doc":dict(result="confirmed",final=doc,initial=doc,
                                    independent=dict(doc,governing_date="2025-05-13"))})
    with pytest.raises(ValueError,match="Conflicting reference dates"):
        A.reference_view(audit)


def test_no_borrowed_issue_date_in_projection(src):
    a = fake.answer()
    a["items"][0].update(action_date=a["meeting"]["dates"][0],date_role="signature")
    row = A.neutral(fake.project(a))["decisions"][0]
    assert row["date_evidence"]["role"] == "document"
    assert row["day"] is row["action_date"] is None
    assert row["day_source"] == "none"
    assert "items:1" in fake.result(a,src)["blocked"]


def test_strict_missing_adjudication_stops_before_final(src,tmp_path):
    a = fake.answer()
    final = fake.result(a,src)
    with responses.workspace(tmp_path) as db:
        class Reader:
            def ask(self,src,role,instructions,packet,schema):
                assert role.startswith("initial.")
                if schema == A.PICKS:
                    answer = dict(resolutions=[])
                else:
                    answer = {k:pair.good(v) for k,v in packet["pair"].items()}
                    answer["X"]["document"]["participants"]="unresolved"
                return dict(images=list(src.text),answer=answer)
        reader = Reader()
        reader.db = db
        with pytest.raises(ValueError,match="Invalid adjudication"):
            runner.evaluate(src,reader,pair.ref(),dict(api=(fake.project(a),final),direct=(fake.project(a),final)),tmp_path)
        prior = json.loads((tmp_path/"initial-assessment.json").read_text())
        assert prior["issues"] and not (tmp_path/"final-assessment.json").exists()
        assert not prior["units"]["X/participants"]["final"]
        assert not (tmp_path/"scores.json").exists()


def test_only_source_slice_survives_normalization():
    actual = 'הוועדה אישרה ש״ח בכפוף להיתר'
    quote = 'הוועדה אישרה ש"ח בכפוף להיתר.'
    assert A.evidence.original_span('כותרת\n'+actual+'\n',quote) == actual
    assert A.evidence.original_span(actual+" נוסף",quote) is None
    assert A.evidence.original_span("לא "+actual,quote) is None


def test_sealed_attempts_are_observations_only():
    from . import diagnostic
    roots = [diagnostic.RUN,*diagnostic.DESK.values()]
    if not all((root/"api/ledger.sqlite3").is_file() for root in roots):
        pytest.skip("Sealed attempts unavailable")
    files = [p for root in roots for p in root.rglob("*") if p.suffix in (".json",".sqlite3")]
    def hashes():
        return {p:A.evidence.digest(p.read_bytes()) for p in files}
    before = hashes()
    result = diagnostic.saved_diagnostic()
    assert hashes()==before
    assert result["historical_complete_pairs"] == 1 and result["revised_semantic_scores"] is None
    assert result["historical_api_receipt_nanousd"] == 567969200
    metula, hevel, or_aqiva, even = result["results"]
    assert metula["api"]["observed"]["final"]["actions"] == 0
    assert hevel["direct"]["observed"]["final"]["actions"] == 4
    assert or_aqiva["api"]["adjudicator_full_pages"] == []
    assert or_aqiva["reference_exclusions"] == ["r1"]
    for arm in ("api","direct"):
        assert even[arm]["requires_resolution"] == ["meeting"]
        assert even[arm]["observed"]["final"]["classification_agreement"] is None
        for reading in even[arm]["readings"].values():
            assert reading["historical_error"] and reading["local_error"] is None
            assert reading["date_role"]=="document" and reading["meeting_date"] is None
            assert reading["day"]=="2026-03-02" and len(reading["date_evidence"])==2
    phases = list(even["assessments"].values())
    assert sum(len(s["shared_unresolved"]) for s in phases)==4
    assert sum(s["proposed_semantic_units_per_reader"] for s in phases)==6
