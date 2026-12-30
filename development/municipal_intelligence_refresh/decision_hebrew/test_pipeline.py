"""No network or labels. Scripted tool turns and synthetic procedural examples."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3

import pymupdf
import pytest

from . import contract, drafts, pipeline, responses, review, validation
from .evidence import CORPUS, HERE, Source, digest, encode
from .responses import Ledger, USD, receipt, reserve, spending, workspace

HEADER = "עיריית דוגמה מועצת העיר ישיבה 07 ביום 5/5/25"
ISSUED = "תאריך המסמך 12.05.2025"
AGENDA = '01 רכש שנתי\n01 דיון בתכנית'
TABLE = 'בקשה 001 בית ספר צפון 1,200 ש״ח לשנה כולל מע״מ'
CONT = "בקשה 002 בית ספר דרום"
OUTCOME = "המועצה אישרה את שתי הבקשות בכפוף להיתר"
VOTE = "בעד 4 נגד 1 נמנעים 0 סך הכל 5"
PRIOR = "אזכור החלטה קודמת 08"
OTHER = "דיון בתכנית הועבר לוועדה"
SIGN = 'חתימה נפרדת ביום 9 במאי 2025'
TEXTS = [HEADER + "\n" + ISSUED + "\n" + AGENDA + "\n" + TABLE,
         CONT + "\n" + OUTCOME + "\n" + VOTE + "\n" + PRIOR, OTHER + "\n" + SIGN]


def proof(quote, page=1, source="text"):
    return dict(quote=quote, page=page, source=source)


def fact(kind, value, index=None, **kw):
    if kind == "vote":
        return dict(kind=kind, **kw)
    return dict(kind=kind, value=value, role="רכיב", **kw)


def amount(value="1,200", **kw):
    args = dict(kind="amount", value=value, owner="בית ספר צפון", number=value.replace(",", ""), currency="ש״ח",
                scale="1", period="לשנה", vat="כולל מע״מ", stage="אישור", group=None, part=None)
    return args | kw


def answer():
    meeting = dict(kind="original", matches_target=True, issuer="עיריית דוגמה", authority="מועצת העיר",
                   number="07", meeting_type="ישיבה", proof=[proof(HEADER)], reason="מזוהה בכותרת",
                   uncertainty=None, dates=[dict(role="document", printed="12.05.2025", value="2025-05-12",
                                                proof=proof(ISSUED)),
                                            dict(role="meeting", printed="5/5/25", value="2025-05-05",
                                                 proof=proof(HEADER))])
    agenda = [dict(ref="01", subject=s[3:], proof=proof(s), reason="סדר הישיבה") for s in AGENDA.splitlines()]
    items = [dict(positions=[i], depends_on=[], ref="01", type="approved",
                  subject=e["subject"], summary=OTHER,
                  authority="מועצת העיר", date_role="meeting", action_date=None,
                  proof=[proof(OTHER, 3), e["proof"]], facts=[], gaps=[], reason="פעולה מפורשת",
                  uncertainty=None) for i, e in enumerate(agenda, 1)]
    items[1]["type"] = "referred"
    items[0].update(summary=OUTCOME,
                    proof=[proof(OUTCOME, 2), proof(TABLE), proof(CONT, 2), proof(VOTE, 2),
                           proof(PRIOR, 2), agenda[0]["proof"]],
                    facts=[fact("component", "001", 1), fact("component", "002", 2), amount(),
                           fact("condition", "בכפוף להיתר", 0),
                           fact("vote", VOTE, 3, yes=4, no=1, abstain=0, total=5, unanimous=False),
                           fact("reference", "08", 4)])
    return dict(meeting=meeting, agenda=agenda, items=items, participants=[])


@pytest.fixture()
def catalogue(tmp_path):
    return synthetic_catalogue(tmp_path, TEXTS)


def synthetic_catalogue(tmp_path, texts):
    folder = tmp_path / "originals"
    folder.mkdir()
    path = folder / "synthetic.pdf"
    with pymupdf.open() as pdf:
        for text in texts:
            page = pdf.new_page(width=350, height=400)
            page.insert_htmlbox(page.rect, '<div dir="rtl">' + text.replace("\n", "<br>") + "</div>")
        pdf.save(path)
    corpus = tmp_path / "corpus.sqlite3"
    with closing(sqlite3.connect(corpus)) as db, db:
        db.execute("""CREATE TABLE documents(id, municipality, source_path, sha256, pages,
                    retrieval_status, metadata_json)""")
        db.execute("CREATE TABLE pages(document_id, page, raw_text)")
        for doc, town in (("a", "Example"), ("b", "Second")):
            db.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?)",
                       (doc, town, str(path), digest(path.read_bytes()), len(texts), "native_text_indexed",
                        '{"source_url":"https://example.invalid","expected_label":"SECRET"}'))
            db.executemany("INSERT INTO pages VALUES(?,?,?)", [(doc, i, t) for i, t in enumerate(texts, 1)])
    return corpus, folder


@pytest.fixture()
def src(catalogue):
    with closing(Source("a", *catalogue)) as source:
        yield source


def checked(source, packet, schema, answer, role):
    draft = drafts.Draft(source, schema, packet, role)
    seen = set(source.text)
    feedback = draft.check("check_draft", answer, seen)
    return draft.finish(seal(feedback), seen)


def project(answer):
    return review.reading(answer, [1, 2, 3], "נבדק המקור")


def units(a, s):
    return validation.units(a, s, set(s.text))


def result(a, s, b=None, picks=None, seen=(1, 2, 3)):
    first, second = units(a, s), units(b or a, s)
    agreed, pending = review.compare(first, second)
    stage = dict(answer=dict(resolutions=picks or []), images=seen)
    return review.assemble(s, first, second, agreed, pending, stage)


def ruling(section="items", a=(1,), b=(1,), choice="b", citations=None, items=()):
    return dict(section=section, a=list(a), b=list(b), choose=choice, reason="הכרעה לפי המקור",
                proof=[proof(OUTCOME, 2)] if citations is None else citations, items=list(items))


def pick(key, choice="b"):
    # Evaluator votes have their own independent contract.
    return dict(id=key, choose=choice, reason="הכרעה לפי המקור", proof=[proof(OUTCOME, 2)], uncertainty=None)


def test_group_and_continuation(src):
    a = answer()
    r = result(a, src)
    assert r["status"] == "complete", r["blocked"]
    assert r["meeting"]["date_context"]["printed"] == "5/5/25"
    one, two = r["records"]
    assert one["day"] == "2025-05-05" and one["ref"] == two["ref"] and one["id"] != two["id"]
    assert one["facts"][2] == dict(amount(), role="אישור") and one["scope"] == "group"
    assert {f["kind"] for f in one["facts"]} >= {"condition", "reference", "vote"}
    assert len(r["records"]) == 2 and two["type"] == "referred"


def test_hebrew_format_and_style(src):
    a, b = answer(), answer()
    it = a["items"][0]
    it.update(summary="ניסוח אחר", reason="יש ראיה")
    it["proof"][1]["quote"] = TABLE.replace("״", '"').replace(" ", "  ")
    it["facts"][2]["number"] = "1200.00"
    it["facts"].reverse()
    assert list(review.compare(units(a, src), units(b, src))[1]) == ["items"]
    assert result(a, src, b, [ruling(choice="a")])["records"][0]["proof"][1]["quote"] == TABLE
    assert it["proof"][1]["quote"] != TABLE


@pytest.mark.parametrize("change", ["missing", "invented", "conflict", "deadline", "issuer", "unreadable",
                                    "mismatch", "meeting_number"])
def test_identity_and_dates_block_all(src, change):
    a = answer()
    m = a["meeting"]
    if change == "missing":
        m["dates"] = []
    if change == "invented":
        m["dates"][1].update(proof=proof("ישיבה 2025-05-05"), printed="2025-05-05")
    if change == "conflict":
        m["dates"][0]["role"] = "meeting"
    if change == "deadline":
        m["dates"][0]["role"] = "deadline"
    if change == "issuer":
        m["matches_target"] = False
    if change == "unreadable":
        m["uncertainty"] = "חסר עמוד"
    if change == "mismatch":
        m["dates"][1]["value"] = "2025-05-06"
    if change == "meeting_number":
        m["number"] = "7"
    r = result(a, src)
    assert not r["records"] and "meeting" in r["blocked"]


def test_issue_is_not_action_and_dates_do_not_leak(src):
    a = answer()
    a["meeting"]["dates"].pop()
    it = a["items"][1]
    it.update(date_role="signature", gaps=["אין תאריך ליד החתימה"])
    assert [r["day"] for r in result(a, src)["records"]] == [None, None]
    it["action_date"] = dict(role="signature", printed="9 במאי 2025", value="2025-05-09", proof=proof(SIGN, 3))
    assert result(a, src)["records"][1]["day"] == "2025-05-09"
    it["action_date"]["proof"] = proof(HEADER)
    assert len(result(a, src)["records"]) == 1


@pytest.mark.parametrize("issue", ["owner", "evidence", "value", "count", "unanimity", "unknown", "wrong_page",
                                   "missing", "bad_type", "bad_amount", "english", "component", "wrong_role"])
def test_broken_unit_preserves_sibling_and_holds_dependency(src, issue):
    a = answer()
    first, second = a["items"]
    facts = first["facts"]
    if issue == "owner":
        facts[2]["owner"] = None
    if issue == "evidence":
        first["proof"].append(proof("היתר התקבל"))
    if issue == "value":
        facts[-1].update(kind="identifier", value="8")
    if issue == "count":
        facts[4]["yes"] = 5
    if issue == "unanimity":
        facts[4]["unanimous"] = True
    if issue == "unknown":
        first["type"] = "unresolved"
    if issue == "wrong_page":
        first["proof"][1]["page"] = 3
    if issue == "missing":
        del first["subject"]
    if issue == "bad_type":
        facts[3]["proof"] = False
    if issue == "bad_amount":
        facts[2]["number"] = "-1200"
    if issue == "english":
        first["summary"] = "approved"
    if issue == "component":
        facts[2]["component"] = "003"
    if issue == "wrong_role":
        first["date_role"] = "signature"
    r = result(a, src)
    assert r["status"] == "partial" and [i["type"] for i in r["records"]] == ["referred"]
    second["depends_on"] = [1]
    assert not result(a, src)["records"]


def test_financial_sum():
    p = [proof("בית ספר צפון לשנה כולל מע״מ 1,200 ש״ח 800 ש״ח 2,000 ש״ח 1,999 ש״ח")]
    rows = [amount(n, group="קבוצה", part=k)
            for n, k in [("1,200", "line"), ("800", "line"), ("2,000", "total")]]
    validation.facts(rows, p)
    rows[-1].update(number="1999", value="1,999")
    with pytest.raises(ValueError, match="סך הכל"):
        validation.facts(rows, p)


def test_dispute_adjudication_and_visual_support(src):
    a, b = answer(), answer()
    a["items"][0]["type"] = "proposed"
    assert set(review.compare(units(a, src), units(b, src))[1]) == {"items"}
    assert result(a, src, b, [ruling()])["review"]["items:1"]["result"] == "corrected"
    assert result(a, src, b, [ruling()], [2])["status"] == "partial"
    assert result(a, src, b, [ruling(), ruling()])["status"] == "partial"
    b["items"][0]["proof"][0]["source"] = "visual"
    assert result(b, src)["status"] == "partial"
    assert result(b, src, picks=[ruling(citations=[proof(TABLE)])])["status"] == "partial"
    assert result(b, src, picks=[ruling()])["status"] == "complete"


def test_agenda_and_context(src):
    a = answer()
    a["items"].pop()
    assert "agenda:2" in result(a, src)["blocked"]
    a.update(agenda=[], items=[])
    a["meeting"].update(kind="context", dates=[], reason="הזמנה לישיבה בלבד")
    assert result(a, src)["status"] == "context"
    a["complete"] = False
    with pytest.raises(ValueError):
        units(a, src)


def test_viewer_bounds_and_isolation(src, catalogue):
    assert "SECRET" not in encode(src.overview()) and "source_path" not in encode(src.overview())
    assert src.read("search", 1, 1, 0, 'מע"מ', [])[0] != "[]"
    rows, pages = src.read("image", 1, 2, 0, "", [])
    assert pages == [1, 2] and rows[3]["image_url"].startswith("data:image/jpeg")
    assert not src.read("image", 1, 1, 0, "", [10, 20, 300, 990], delivered=set(pages))[1]
    for args in [("shell", 1, 1, 0, "", []), ("text", True, 1, 0, "", []),
                 ("image", 2, 1, 0, "", [1, 1, 2, 1001]), ("image", 4, 1, 0, "", [])]:
        with pytest.raises(ValueError):
            src.read(*args)
    corpus, folder = catalogue
    with closing(sqlite3.connect(corpus)) as db, db:
        db.execute("UPDATE documents SET retrieval_status='sealed_not_opened' WHERE id='b'")
    with pytest.raises(ValueError):
        Source("b", *catalogue)
    (folder / "synthetic.pdf").write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash"):
        Source("a", *catalogue)


@pytest.mark.skipif(not CORPUS.is_file(), reason="Local original archive unavailable")
def test_historical_originals():
    # Existing evidence only. No inference, relabeling or scoring.
    row = json.loads((HERE.parent / "decision_pipeline/checkpoint/decisions.json").read_text())[0]
    with closing(Source(row["document"])) as source:
        assert row["sha256"] == source.info["sha256"]
        assert source.pages == 1 and source.render(1, []).startswith(b"\xff\xd8")
        assert "41060" in source.text[1]
    with closing(Source("doc-08f1bdf212b90640f549")) as source:
        assert source.pages == 7 and "10/12/2025" in source.text[1]
        assert source.render(5, [90, 520, 920, 900]).startswith(b"\xff\xd8")
        assert len(json.loads(source.read("text", 4, 2, 0, "", [])[0])) == 2


def usage(i=1000, o=500, cached=20, write30=100, write12=0):
    return dict(input_tokens=i, output_tokens=o, total_tokens=i+o,
                input_tokens_details=dict(cached_tokens=cached, cache_write_tokens=write30+write12,
                    cache_write_tokens_details=dict(ttl_30m_tokens=write30, ttl_12h_tokens=write12)))


def tool(mode="image", count=3, box=None):
    return dict(type="function_call", name="inspect_original", call_id="call_1",
                arguments=encode(dict(mode=mode, page=1, count=count, query="", offset=0, box=box or [])))


def message(value):
    return dict(type="function_call", name="check_draft", call_id="draft", arguments=encode(value))


def seal(feedback):
    assert "receipt" not in feedback
    return dict(submit="current", audit="בדקתי את כל המקור והפערים שפורטו")


class Script:
    """One in-memory provider reply per create. A lost acknowledgement still incurs usage."""
    refuse_continuations = True

    def __init__(self, outputs, lose=None):
        self.outputs = iter(outputs)
        self.creates = []
        self.counts = []
        self.remote = {}
        self.lose = lose

    def call(self, path, key, body=None):
        if path == "/input_tokens":
            assert "tools" in body and "max_output_tokens" not in body
            self.counts.append(body)
            return 200, "count-id", b'{"input_tokens":1000}'
        if path:
            return 200, "get-id", encode(self.remote[path[1:]]).encode()
        self.creates.append(body)
        i = len(self.creates)
        assert key == body["metadata"]["decision_request"]
        assert body["model"] == "gpt-6.2-sol" and body["reasoning"] == {"effort": "low"}
        assert body["service_tier"] == "default" and body["background"] is False and body["store"]
        if self.refuse_continuations and body["input"][0].get("role") == "user" and body.get("previous_response_id"):
            feedback = json.loads(body["input"][0]["content"])["feedback"]
            assert body["tool_choice"] == "required"
            output = dict(type="message", content=[dict(type="output_text", text=encode(seal(feedback)))])
        elif body["input"][0].get("call_id")=="draft":
            feedback = json.loads(body["input"][0]["output"])
            output = dict(type="message",content=[dict(type="output_text",text=encode(seal(feedback)))])
        else:
            output = next(self.outputs)
            if callable(output):
                output = output(body)
        r = dict(id=f"resp_{i}", status="completed", usage=usage(), output=[output],
                 previous_response_id=body.get("previous_response_id"), metadata=body["metadata"],
                 background=False, service_tier="default", model=body["model"], reasoning=body["reasoning"])
        self.remote[r["id"]] = r
        if i == self.lose:
            raise TimeoutError("lost")
        return 200, "request-id", encode(r).encode()


def script(dispute=False, lose=None):
    from .test_readings import API, scenario
    return API(scenario(dispute), lose)


def test_investigation_blindness_resume_and_receipts(src, tmp_path):
    api = script(True)
    with workspace(tmp_path) as db:
        r = pipeline.run_document(src, Ledger(db, api, USD, USD), tmp_path / "a")
        assert r["status"] == "complete" and r["review"]["items:1"]["result"] == "corrected"
        assert len(api.counts) == len(api.creates) == 3
        for body in api.creates:
            assert "previous_response_id" not in body and not body["store"] and "tools" not in body
            assert "SECRET" not in encode(body)
            assert sum(c["type"]=="input_image" for m in body["input"] for c in m.get("content", [])) == 3
        assert "סודית" not in encode(api.creates[1])
        packet = json.loads(api.creates[2]["input"][-1]["content"][0]["text"])
        assert len(packet["proposals"]) == 10 and "סודית" in encode(packet)
        assert spending(db)["receipted_nanousd"] == 3 * receipt(usage())["cost"]
        assert not spending(db)["unknown"]
        assert db.execute("SELECT count(*) FROM events WHERE kind='create'").fetchone()[0] == 3
    with workspace(tmp_path) as db:
        assert pipeline.run_document(src, Ledger(db, api, USD, USD), tmp_path / "a") == r
        assert len(api.creates) == len(api.counts) == 3
        src.info["sha256"] = "changed"
        with pytest.raises(ValueError, match="Changed"):
            pipeline.run_document(src, Ledger(db, api, USD, USD), tmp_path / "a")


def test_timeout_preserves_reservation_and_siblings_and_reconciles(src, tmp_path):
    api = script(True, lose=3)
    folder = tmp_path / "a"
    with workspace(tmp_path) as db:
        ledger = Ledger(db, api, USD, USD)
        with pytest.raises(TimeoutError):
            pipeline.run_document(src, ledger, folder)
        r = json.loads((folder / "result.json").read_text())
        assert r["status"] == "validation_incomplete" and not r["records"] and r["stages"]["independent"]["complete"]
        rid = spending(db)["unknown"][0]["rid"]
    with workspace(tmp_path) as db:
        ledger = Ledger(db, api, USD, USD)
        with pytest.raises(ValueError, match="Uncertain"):
            pipeline.run_document(src, ledger, folder)
        with pytest.raises(ValueError, match="identity"):
            responses.reconcile(db, api, rid, "resp_2")
        assert spending(db)["reserved_nanousd"] == reserve(1000, 32768, short_write=True)
        responses.reconcile(db, api, rid, "resp_3")
        assert pipeline.run_document(src, ledger, folder)["status"] == "complete"
        assert len(api.creates) == 3 and not spending(db)["unknown"]


def test_raw_recovery_after_crash(src, tmp_path, monkeypatch):
    api = script()
    with workspace(tmp_path) as db:
        ledger = Ledger(db, api, USD, USD)
        def crash(*args):
            raise KeyboardInterrupt
        with monkeypatch.context() as patch:
            patch.setattr(responses, "settle", crash)
            with pytest.raises(KeyboardInterrupt):
                pipeline.run_document(src, ledger, tmp_path / "a")
        assert len(spending(db)["unknown"]) == 1
        assert pipeline.run_document(src, ledger, tmp_path / "a")["status"] == "complete"
        assert len(api.creates) == 3


def test_unrelated_document_continues(catalogue, tmp_path):
    from .test_readings import API, scenario
    api = API([scenario()[0], *scenario()], lose=1)
    with workspace(tmp_path) as db:
        batch = list(pipeline.run(["a", "a", "b"], Ledger(db, api, USD, USD), tmp_path,
                                  load=lambda key: Source(key, *catalogue)))
        assert [x["status"] for x in batch] == ["failed", "complete"]
        assert len(api.creates) == 4 and len(spending(db)["unknown"]) == 1


def test_budget_and_cache_accounting(src, tmp_path):
    assert receipt(usage(write12=50))["cost"] == 830*2000 + 20*100 + 100*2500 + 50*5000 + 500*10000
    assert reserve(272000, 100) == 272000*5000 + 100*10000
    assert reserve(272001, 100) == 272001*10000 + 100*15000
    assert receipt(usage(272001,write12=50))["cost"] == 271831*4000 + 20*200 + 100*5000 + 50*10000 + 500*15000
    with pytest.raises(ValueError):
        receipt(usage(160,write12=50))
    with workspace(tmp_path) as db:
        api = script()
        ceiling = reserve(1000, 32768, short_write=True)
        with pytest.raises(ValueError, match="Per-request"):
            pipeline.run_document(src, Ledger(db, api, ceiling-1, USD), tmp_path / "a")
        assert not api.creates
        with pytest.raises(ValueError, match="budget"):
            pipeline.run_document(src, Ledger(db, api, ceiling, ceiling), tmp_path / "a")
        assert len(api.creates) == 1 and not spending(db)["unknown"]
        pipeline.run_document(src, Ledger(db, api, USD, USD), tmp_path / "a")
        assert len(api.counts) == len(api.creates) == 3


@pytest.mark.parametrize("fault", ["model", "tier", "reasoning", "usage", "incomplete"])
def test_provider_fault_never_replayed(src, tmp_path, fault):
    from .test_readings import API
    class Fault(API):
        def call(self, path, key, body=None):
            status, trace, raw = super().call(path, key, body)
            if not path:
                reply = json.loads(raw)
                reply.update(dict(model=dict(model="gpt-6.2-sol-other"), tier=dict(service_tier="fast"),
                                  reasoning=dict(reasoning={"effort": "medium"}), usage=dict(usage=None),
                                  incomplete=dict(status="incomplete"))[fault])
                raw = encode(reply).encode()
            return status, trace, raw
    with workspace(tmp_path) as db:
        api = Fault()
        for _ in range(2):
            with pytest.raises((TypeError, ValueError)):
                pipeline.run_document(src, Ledger(db, api, USD, USD), tmp_path / "a")
        assert len(api.creates) == 1
        assert bool(spending(db)["unknown"]) == (fault != "incomplete")


@pytest.mark.parametrize("page", [1,2,3])
def test_coverage_requires_full_originals(src, tmp_path, page, monkeypatch):
    actual = src.render
    monkeypatch.setattr(src, "render", lambda n, box: b"" if n==page else actual(n, box))
    api = script()
    with workspace(tmp_path) as db, pytest.raises(ValueError, match="Original view"):
        pipeline.run_document(src, Ledger(db, api, USD, USD), tmp_path / "a")
    assert not api.creates and not api.counts


def test_unexpected_tool_and_limit(src, tmp_path):
    api = script()
    call = api.call
    def unexpected(path, key, body):
        status, trace, raw = call(path,key,body)
        if not path:
            raw = encode(dict(json.loads(raw),output=[tool()])).encode()
        return status, trace, raw
    api.call = unexpected
    with workspace(tmp_path) as db, pytest.raises(ValueError, match="Unexpected provider operation"):
        pipeline.run_document(src,Ledger(db,api,USD,USD),tmp_path/"a")
    assert len(api.creates) == 1


def test_cannot_pass_normalization_as_visual_or_borrow_meeting_date(src):
    a = answer()
    a["meeting"]["dates"][1].update(printed="2025-05-05", proof=proof("ביום 2025-05-05", 1, "visual"))
    assert not result(a, src)["records"]
    a = answer()
    d = dict(a["meeting"]["dates"][1], role="signature")
    a["items"][1].update(date_role="signature", action_date=d)
    r = result(a, src)
    assert len(r["records"]) == 1 and r["review"]["items:2"]["final"] is None


def test_cycles_and_duplicate_actions_block(src):
    a = answer()
    a["items"][0]["depends_on"] = [2]
    a["items"][1]["depends_on"] = [1]
    assert not result(a, src)["records"]
    a = answer()
    a["items"].append(deepcopy(a["items"][0]))
    assert len(result(a, src)["records"]) == 1


def test_duplicate_alias_cannot_resubmit(src, tmp_path):
    api = script()
    with workspace(tmp_path) as db:
        ledger = Ledger(db, api, USD, USD)
        pipeline.run_document(src, ledger, tmp_path / "a")
        src.info["document"] = "alias"
        with pytest.raises(ValueError, match="Identical"):
            pipeline.run_document(src, ledger, tmp_path / "alias")
        assert len(api.creates) == 3


def test_signed_amount_and_vote_total():
    with pytest.raises(ValueError):
        validation.check_vote(dict(unanimous=True, no=1))
    with pytest.raises(ValueError):
        validation.facts([amount()], [proof(TABLE.replace("1,200", "-1,200"))])


def test_fake_adjudication(src):
    a, b = answer(), answer()
    b["items"][0]["facts"].pop(3)
    assert result(a, src, b)["status"] == "partial"
    bad = ruling(citations=[proof("לא נכתב", 2)])
    assert result(a, src, b, [bad])["status"] == "partial"
    assert result(a, src, b, [ruling(choice="unable_to_judge")], seen=[])["review"]["items:1"][
        "result"] == "validation_incomplete"


def test_dual_calendar_and_printed_forms_are_preserved(src):
    a = answer()
    title = 'ביום ז׳ באייר התשפ״ה, 05.05.2025 בשעה 17:00'
    src.text[1] += "\n" + title
    dates = a["meeting"]["dates"]
    for printed in (title, "ז׳ באייר התשפ״ה"):
        dates.append(dict(role="meeting", printed=printed, value="2025-05-05", proof=proof(title)))
    r = result(a, src)
    assert r["meeting"]["dates"] == dates
    assert r["records"][0]["day"] == "2025-05-05"
    dates[:] = dates[-1:]
    assert result(a, src)["meeting"]["date"] == "2025-05-05"
    dates[0]["value"] = "2025-05-06"
    assert not result(a, src)["records"]


def test_unreadable_supplement_and_conflicting_day(src):
    a = answer()
    unknown = "תאריך משני בלתי קריא"
    src.text[1] += "\n" + unknown
    extra = dict(role="document", printed=unknown, value=None, proof=proof(unknown))
    a["meeting"]["dates"].append(extra)
    r = result(a, src, answer())
    assert len(r["records"]) == 2
    assert r["review"]["meeting"]["initial"]["gaps"][0]["date"] == extra
    extra.update(role="meeting", printed="12.05.2025", proof=proof(ISSUED))
    assert not result(a, src)["records"]
    b = answer()
    b["meeting"]["dates"] = [dict(b["meeting"]["dates"][0], role="meeting")]
    assert not result(answer(), src, b, [ruling("meeting", choice="unable_to_judge",
                                                citations=[proof(HEADER), proof(ISSUED)])])["records"]


def test_report_approved_as_one_with_distinct_followup(src):
    a = answer()
    agenda = "01 דוח רבעוני"
    intro = "הגזבר הציג את הדוח"
    decision = "המועצה אישרה את הדוח"
    instruction = "המועצה העבירה את הממצאים לוועדה"
    src.text[1] += "\n" + agenda
    src.text[2] += "\n" + intro + "\n" + decision
    src.text[3] += "\n" + instruction
    a["agenda"] = [dict(ref="01", subject="דוח רבעוני", proof=proof(agenda), reason=None)]
    report, follow = a["items"]
    for row, text, page in ((report,decision,2), (follow,instruction,3)):
        row.update(positions=[1],subject="דוח רבעוני",facts=[],
                   proof=[proof(text,page),proof(agenda)],summary=text)
    report["proof"].append(proof(intro, 2))
    follow["depends_on"] = [1]
    r = result(a, src)
    assert [v["type"] for v in r["records"]] == ["approved","referred"]
    assert r["records"][0]["proof"][-1]["quote"] == intro and r["records"][1]["depends_on"] == [1]


def test_unknown_signature_and_optional_explanations(src):
    a = answer()
    a["agenda"][0]["reason"] = None
    a["items"][1].update(date_role="signature", action_date=None, gaps=["חתימה ללא תאריך"])
    r = result(a, src)
    assert [v["day"] for v in r["records"]] == ["2025-05-05",None]
    assert r["records"][1]["gaps"] == ["חתימה ללא תאריך"]


def test_ambiguous_person_name():
    with pytest.raises(ValueError):
        validation.contained("דנה",[proof("עדנה")],name=True)


def test_check_lists_all_text_errors_and_repairs_without_other_reader(src):
    original = answer()
    original["items"][0]["proof"] = [proof("ציטוט חסר"), proof(TABLE, 3), proof(OUTCOME, 90)]
    original["items"][1]["proof"].append(proof("לא נמצא", 2))
    original["agenda"][0]["ref"] = "07"
    draft = drafts.Draft(src, contract.READING, {}, "independent")
    data = draft.check("check_draft", original, set(src.text))
    assert "ref" in data["blocked"]["agenda/0"] and "07" in data["blocked"]["agenda/0"]
    assert set(data["citation_issues"]) == {"items/0", "items/1"}
    issues = data["citation_issues"]["items/0"]
    assert [x["code"] for x in issues] == ["text", "text", "page"]
    assert [x["path"] for x in issues] == [f"items/0/proof/{i}" for i in range(3)]
    assert [x["quote"] for x in issues] == [p["quote"] for p in original["items"][0]["proof"]]
    assert all(x["repair"] for x in issues)
    assert "disputes" not in encode(data)
    assert draft.check("check_draft", answer(), set(src.text)) == dict(blocked={}, checks_left=1)


def test_secondary_date_quote_is_actionable_without_holding_valid_meeting(src):
    data = answer()
    date = data["meeting"]["dates"][0]
    date["proof"] = proof(ISSUED, 3)
    response = drafts.feedback(data, src, set(src.text), contract.READING, {})
    assert response["blocked"] == {}
    issue, = response["citation_issues"]["meeting/0"]
    assert issue["path"] == "meeting/dates/0/proof" and issue["page"] == 3
    assert issue["quote"] == ISSUED and issue["code"] == "text"
    assert result(data, src)["meeting"]["date"] == "2025-05-05"


def test_rewrite_and_ruling_proofs_reported_together(src):
    a, b = answer(), answer()
    b["items"][0]["subject"] = "רכש ציוד"
    _, pending = review.compare(units(a, src), units(b, src))
    replacement = deepcopy(a["items"][0])
    replacement["proof"].extend([proof("עוד החלטה בדויה", 1, "visual"), proof("סכום בדוי", 2, "visual")])
    bad = ruling(items=[replacement], citations=[proof("הוכחה בדויה", 1), proof(TABLE, 3)])
    draft = drafts.Draft(src, contract.RULING, dict(disputes=pending), "adjudication")
    feedback = draft.check("check_draft", dict(resolutions=[bad]), set(src.text))
    missing = feedback["citation_issues"]["resolutions/0"]
    assert [i["code"] for i in missing] == ["text", "text", "rewrite", "rewrite"]
    assert [i["path"] for i in missing][-2:] == ["resolutions/0/items/0/proof/6", "resolutions/0/items/0/proof/7"]
    assert "items:1" in result(a, src, b, [bad])["blocked"]


def test_native_text_missing_shorter_visual_evidence_stays_held(src):
    a, b = answer(), answer()
    b["items"][0]["proof"][0] = proof(OUTCOME, 2, "visual")
    a["items"][0]["proof"][0] = proof("שתי הבקשות", 2, "visual")
    src.text[2] = src.text[2].replace(OUTCOME, "")
    _, pending = review.compare(units(a, src), units(b, src))
    draft = drafts.Draft(src, contract.RULING, dict(disputes=pending), "adjudication")
    # Different wording, wrong page and a missing condition are all still insufficient.
    for q in [proof(OUTCOME.replace("אישרה", "דחתה"), 2, "visual"),
              proof(OUTCOME, 1, "visual"), proof("שתי הבקשות", 2, "visual")]:
        feedback = draft.check("check_draft", dict(resolutions=[ruling(citations=[q])]), set(src.text))
        issue, = feedback["citation_issues"]["resolutions/0"]
        assert issue["quote"] == OUTCOME and issue["page"] == 2
    assert not feedback["checks_left"]
    failed = draft.finish(seal(feedback), set(src.text))
    assert "items:1" in result(a, src, b, failed["answer"]["resolutions"])["blocked"]


@pytest.mark.parametrize("missing", ["a", "b"])
def test_one_sided_omission_is_reviewed(src, missing):
    a, b = answer(), answer()
    (a if missing == "a" else b)["items"].pop(0)
    _, pending = review.compare(units(a, src), units(b, src))
    choice = "b" if missing == "a" else "a"
    assert not pending["items"][missing] and list(pending["items"][choice]) == ["1"]
    held = result(a, src, b)
    assert [r["type"] for r in held["records"]] == ["referred"]
    pick = ruling(a=[] if missing == "a" else [1], b=[] if missing == "b" else [1], choice=choice)
    final = result(a, src, b, [pick])
    assert final["status"] == "complete" and {r["type"] for r in final["records"]} == {"approved", "referred"}


def test_one_group_vote_or_two_alternatives(src):
    a, b = answer(), answer()
    first = a["items"][0]
    a["items"][:1] = [dict(first, subject=s, facts=[]) for s in ("בית ספר צפון", "בית ספר דרום")]
    pick = ruling(a=[1, 2], b=[1])
    final = result(a, src, b, [pick])
    assert final["status"] == "complete" and len(final["records"]) == 2
    assert final["records"][0]["scope"] == "group"
    assert [m["position"] for m in final["review"]["items:1"]["members"]["initial"]] == [1, 2]
    # A different ruling can split the inventory. IDs remain unique.
    split = result(a, src, b, [dict(pick, choose="a")])
    assert len({r["id"] for r in split["records"]}) == 3
    assert result(a, src, b, [pick, pick])["records"] == final["records"][1:]


def test_identical_links_to_different_subjects_need_a_choice(src):
    a, b = answer(), answer()
    b["agenda"].reverse()
    assert not result(a, src, b)["records"]
    other = ruling(a=[2], b=[2], citations=[proof(OTHER, 3)], choice="a")
    final = result(a, src, b, [ruling(choice="a"), other])
    assert [r["positions"] for r in final["records"]] == [[1], [2]]


@pytest.mark.parametrize("reverse", [False, True])
def test_agenda_link_and_visual_gaps_reported_in_same_check(src, reverse):
    a, b = answer(), answer()
    for row in a["agenda"]:
        row["proof"]["source"] = "visual"
    if reverse:
        b["agenda"].reverse()
        for item in b["items"]:
            item["positions"] = [3 - item["positions"][0]]
    b["items"][0]["proof"][0] = proof(OUTCOME, 2, "visual")
    b["items"][1]["subject"] = "תכנית לדיון"
    _, pending = review.compare(units(a, src), units(b, src))
    draft = drafts.Draft(src, contract.RULING, dict(disputes=pending), "adjudication")
    refs = [2, 1] if reverse else [1, 2]
    topics = [e["proof"] for e in a["agenda"]]
    agenda = ruling("agenda", [1, 2], refs, "a", topics)
    picks = [agenda, ruling(citations=[proof(TABLE)]),
             ruling(a=[2], b=[2], choice="a", citations=[topics[1]])]
    response = draft.check("check_draft", dict(resolutions=picks), set(src.text))
    assert response["citation_issues"]["resolutions/1"][0]["quote"] == OUTCOME
    assert f"agenda/b/{refs[0]}" in response["blocked"]["resolutions/1/b/1/positions/0"]
    picks[1] = ruling()
    # Even equal indices do not establish which member of a grouped ruling was selected.
    held = result(a, src, b, picks)
    assert "items:1" in held["blocked"] and held["review"]["agenda:2"]["initial"]["position"] == 2
    picks[:1] = [ruling("agenda", [i], [ref], "a", [topics[i-1]]) for i, ref in enumerate(refs, 1)]
    assert not draft.check("check_draft", dict(resolutions=picks), set(src.text))["blocked"]
    final = result(a, src, b, picks)
    assert [r["positions"] for r in final["records"]] == [[1], [2]]
    assert not final["blocked"]


def test_dependencies_distinguish_joint_from_ambiguous_targets(src):
    a, b = answer(), answer()
    for data in (a, b):
        follow = dict(data["items"][1], subject="יישום", depends_on=[2])
        data["items"].append(follow)
    for entry in b["items"]:
        entry["subject"] += " לאחר הצבעה"
    _, pending = review.compare(units(a, src), units(b, src))
    draft = drafts.Draft(src, contract.RULING, dict(disputes=pending), "adjudication")
    picks = [ruling(a=[1, 2], b=[1, 2], choice="a"), ruling(a=[3], b=[3])]
    first = draft.check("check_draft", dict(resolutions=picks), set(src.text))
    assert "items/b/2" in first["blocked"]["resolutions/1/b/3/depends_on/0"]
    picks[0] = ruling(a=[1, 2], b=[1, 2], choice="a", items=[dict(a["items"][0], positions=[1, 2])])
    assert not draft.check("check_draft", dict(resolutions=picks), set(src.text))["blocked"]
    final = result(a, src, b, picks)
    assert final["status"] == "complete" and final["records"][1]["depends_on"] == [1]


def test_partial_adjudication_survives_a_malformed_sibling(src):
    a, b = answer(), answer()
    for it in b["items"]:
        it["type"] = "rejected"
    _, pending = review.compare(units(a, src), units(b, src))
    draft = drafts.Draft(src, contract.RULING, {"disputes": pending}, "adjudication")
    picks = [ruling(choice="a"), ruling(a=[2], b=[2])]
    del picks[1]["choose"]
    feedback = draft.check("check_draft", {"resolutions": picks}, set(src.text))
    assert "resolutions/1" in feedback["blocked"]
    with pytest.raises(ValueError, match="Correction required"):
        draft.finish(seal(feedback), set(src.text))
    for _ in range(2):
        feedback = draft.check("check_draft", {"resolutions": picks}, set(src.text))
    stage = draft.finish(seal(feedback), set(src.text))
    final = result(a, src, b, stage["answer"]["resolutions"])
    assert [i["type"] for i in final["records"]] == ["approved"]
    assert final["review"]["items:2"]["result"] == "validation_incomplete"


def test_material_doubt_unsupported_and_incomplete_are_distinct(src):
    a, b = answer(), answer()
    a["items"][0]["type"] = "rejected"
    b["items"][0]["uncertainty"] = "לא ברור אם ההצבעה מתייחסת לשתי הבקשות"
    for choice, status in [("unable_to_judge", "unable_to_judge"),
                           ("unsupported", "corrected"), ("b", "validation_incomplete")]:
        final = result(a, src, b, [ruling(choice=choice)])
        assert final["status"] == "partial" and [r["type"] for r in final["records"]] == ["referred"]
        reviewed = final["review"]["items:1"]
        assert reviewed["result"] == status and reviewed["final"] is None
        assert bool(reviewed.get("unsupported")) == (choice == "unsupported")
        assert reviewed["independent"]["value"]["uncertainty"]


@pytest.mark.parametrize("alteration", ["wrong_number", "made_up", "new_visual", "unseen", "unlinked"])
def test_rewrite_cannot_bypass_technical_evidence_checks(src, alteration):
    a, b = answer(), answer()
    b["items"][0]["subject"] = "רכישת ציוד"
    replacement = deepcopy(b["items"][0])
    if alteration == "wrong_number":
        replacement["facts"][2]["number"] = "1300"
    if alteration == "made_up":
        replacement["proof"].append(proof("ציטוט בדוי"))
    if alteration == "new_visual":
        replacement["proof"].append(proof("ציטוט בדוי", 2, "visual"))
    if alteration == "unseen":
        replacement["proof"].append(proof(OTHER, 3))
    if alteration == "unlinked":
        replacement["positions"] = [45]
    final = result(a, src, b, [ruling(items=[replacement])], seen=(1, 2))
    assert [i["type"] for i in final["records"]] == ["referred"]


def test_numeric_citation_cannot_hide_sign_or_leading_digits(src):
    for full in ["-1,200", "41,200", "1,200.05"]:
        src.text[1] = full
        with pytest.raises(ValueError, match="הסכום המלא"):
            validation.facts([amount()], [proof("1,200")], src)


def test_shorter_visual_attestation_needs_evidence(src):
    a, b = answer(), answer()
    for reading in (a, b):
        reading["items"][0]["proof"][0] = proof(OUTCOME, 2, "visual")
    src.text[2] = src.text[2].replace(OUTCOME, "")
    short = ruling(citations=[proof("שתי הבקשות בכפוף להיתר", 2, "visual")])
    assert result(a, src, b, [short])["status"] == "complete"
    a["items"][0]["proof"].pop(0)
    assert result(a, src, b, [short])["status"] == "partial"


@pytest.mark.parametrize("quote,literal,number", [
    ("אומדן העבודות מוערך בכ-3.5 מיליון ₪", "3.5", "3.5"),
    ("מימון ל-1,250.75 יחידות", "1,250.75", "1250.75"),
    ("הערכה כ־3.5 מיליון ₪", "3.5", "3.5"),
    ("סכום:3.5", "3.5", "3.5"),
    ("יתרה,3.5", "3.5", "3.5"),
    ("הפרש (-1,200.50)", "-1,200.50", "-1200.50"),
    ("גרעון −3.5", "−3.5", "-3.5"),
    ("הפרש +3.5", "+3.5", "3.5"),
])
def test_amount_token_boundaries(src, quote, literal, number):
    src.text[1] = quote
    for mode in ("text", "visual"):
        fact = amount(literal, number=number)
        citation = proof(quote, source=mode)
        assert validation.amount(fact, [citation], src)[0] == validation.decimal(number)
        assert citation["quote"] == quote


@pytest.mark.parametrize("quote,literal,number", [
    ("יתרה -3.5", "3.5", "3.5"),
    ("יתרה −3.5", "3.5", "3.5"),
    ("יתרה +3.5", "3.5", "3.5"),
    ("יתרה -3.5", "-3.5", "3.5"),
    ("יתרה 3.5", "3.5", "-3.5"),
    ("הערכה כ-3.5", "-3.5", "-3.5"),
    ("סך 13.5", "3.5", "3.5"),
    ("סך 1,003.5", "003.5", "3.5"),
    ("סך 3.50", "3.5", "3.5"),
    ("סך 3.5", "5", "5"),
    ("סך 3,500", "3", "3"),
    ("טווח 2-3.5", "3.5", "3.5"),
])
def test_amount_cannot_change_sign_or_slice_number(src, quote, literal, number):
    src.text[1] = quote
    for citation in (proof(quote), proof(quote, source="visual"), proof(literal)):
        with pytest.raises(ValueError):
            validation.amount(amount(literal, number=number), [citation], src)


def test_scale_checks_and_independent_estimates(src):
    a = answer()
    item = a["items"][0]
    estimates = []
    for page, name in enumerate(("מרכז צפון", "מרכז דרום"), 1):
        quote = name + " — אומדן שיפוץ של כ-3.5 מיליון ₪"
        src.text[page] += "\n" + quote
        item["proof"].append(proof(quote, page))
        estimates.append(amount("3.5", owner=name, scale="1000000", stage="אומדן משוער",
                                period=None, vat=None))
    item.update(summary="אושרה התכנית לשני המרכזים בכפוף להיתר", facts=estimates)
    for bad in ("0", "-1000", "1e6"):
        with pytest.raises(ValueError):
            validation.amount(dict(estimates[0], scale=bad), item["proof"], src)
    # An inconsistent declared sum is mechanical. The meaning of a unit is reviewed.
    with pytest.raises(ValueError, match="סך הכל"):
        validation.facts([dict(estimates[0], scale="1000", group="סכום", part="line"),
                          amount("3,500,000", group="סכום", part="total")],
                         item["proof"] + [proof("סך 3,500,000")])
    b = deepcopy(a)
    b["items"][0]["facts"][0]["scale"] = "1000"
    assert "items:1" in result(a, src, b)["blocked"]
    pick = ruling(choice="a", citations=item["proof"][-2:])
    saved = result(a, src, b, [pick])["records"][0]
    assert [(f["owner"], f["scale"], f["stage"]) for f in saved["facts"]] == [
        ("מרכז צפון", "1000000", "אומדן משוער"), ("מרכז דרום", "1000000", "אומדן משוער")]
    assert saved["proof"][-2:] == item["proof"][-2:]
