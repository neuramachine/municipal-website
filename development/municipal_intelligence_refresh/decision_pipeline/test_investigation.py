"""Invented translations and deterministic test doubles only. No model or dataset judgments."""
from copy import deepcopy
import json
from pathlib import Path

import pytest
import batches
import decision_history
import decision_knowledge
import decision_models
import decision_transfer as transfer
import investigation as inv
import pipeline
import store
from test_batches import spec, start, tick
from test_decision_transfer import CITY, Example, READ, READING
from test_passages import fact


def action(anchor, **fields):
    return dict(dict(anchor=anchor, type="approved", scope="authorization", title=None, ref=None,
                     authority=None, date_role="meeting", action_date=None, table=None, evidence=[],
                     facts=[], gaps=[], depends=[], independence=None, reason="Signed operative clause"), **fields)


def evidence(role, *ids):
    return dict(role=role, ids=list(ids))


def exclude(*ids, into=None):
    return dict(ids=list(ids), into=into, reason="Header, repeated result or continuation")


def scripted(packet):
    header, first, second = packet["order"]
    return inventory(header, [action(first), action(second, facts=[
        fact("condition", "subject to funding", second, "Funding")])], [exclude(header)])


def inventory(header, items, excluded):
    return dict(meeting=dict(authority="Committee", passage=header, number="007", meeting_type="Meeting"),
                coverage="Every assigned occurrence inspected", items=items, excluded=excluded)


def reading(*lines):
    data = deepcopy(READ)
    data["pages"][0]["english"] = data["pages"][0]["source_date"]["quote"] + "\n" + "\n".join(lines)
    return data


def page(n, line, blocked=False):
    return dict(page=n, english=line, source_date=None, blocked=blocked, reason="Visual check")


def run(f, semantic, *, edit=None, pause=None):
    f.select()
    calls = []

    def invoke(role, key, data, usage):
        rules, text, images = data
        req = json.loads(text)
        stage = req["task"]
        assert role["provider"] == "codex" and not key
        assert "original" not in req and "token" not in req and "source_id" not in req
        assert stage.startswith("resolve") == ("disagreements" in req)
        assert (not images) == (stage == "extract")
        assert not stage.startswith("check") or "initial private reason" not in text
        decision_models.codex_schema(req)
        calls.append((stage, req.get("assignment", {}).get("first"), req["pages"]))
        if stage.endswith("read"):
            source = deepcopy(f.reading)
            pages = [p for p in source["pages"] if p["page"] in req["pages"]]
            value = dict(source, pages=pages) if 1 in req["pages"] else dict(pages=pages)
            if stage == "resolve_read":
                value = dict(resolutions={k:dict(choose="first", reason="Original examined", uncertainty="")
                                          for k in req["disagreements"]})
        elif stage == "resolve_extract":
            value = dict(resolutions={k:dict(choose="first", reason="Compared sources", uncertainty="")
                                      for k in req["disagreements"]})
        else:
            assert req["evidence_review"] == 3
            value = semantic(req)
        if edit:
            edit(stage, value, req)
        usage(100, 30, {"id":str(len(calls))})
        return store.dump(dict(inspected=True, data=value, page_checks=[
            dict(page=n+1, observation="Checked original") for n in range(len(images))]))

    with store.connect(f.work) as db:
        f.db = db
        f.manager = batches.Manager(f.work, invoke=invoke)
        f.manager.catalog = {"fake":{"efforts":["medium"]}}
        start(f, spec("codex", cities=[CITY], limit=1, maxPages=12))
        for _ in range(42):
            if not tick(f) or (pause and pause(db, calls)):
                break
        else:
            pytest.fail("Unbounded assignments")
        assert not db.execute("select note from batch_steps where state='failed'").fetchall(), [
            r[0] for r in db.execute("select note from batch_steps where state='failed'")]
        assert len(calls) == len({(a,b,tuple(c)) for a,b,c in calls})
    return calls


def test_ordinary(tmp_path):
    f = Example(tmp_path)
    calls = run(f, scripted)
    assert [c[0] for c in calls] == ["read", "check_read", "extract", "check_extract"]
    assert transfer.status(f.work)["coverage"] == "complete"
    file = Path(transfer.export(f.work)["file"])
    assert decision_history.validate(f.work, file)["synthetic"]
    view = decision_knowledge.live(f.work, file)
    assert view["private"] and not view["permissions"]["publication"]
    assert len(view["decisions"]) == 2 and view["verification"]["evidence_review"] == 3
    assert not any(decision_knowledge.changes(decision_knowledge.dependencies(view), view).values())
    with transfer.workspace(f.work) as db:
        assert pipeline.audit(db, f.work)["checked_outcomes"] == 2


def test_blocked_opening_checked_annex_and_dependency(tmp_path):
    data = reading("Unconfirmed draft number.")
    data["pages"][0].update(english="DO NOT LEAK THIS HANDWRITING", blocked=True, source_date=None)
    data["pages"] += [page(2, "Checked heading.\n[[GAP]]\nRetained caption.", True),
                      page(3, "[blank]"), page(4, "Annex follows."),
                      dict(READ["pages"][0], page=5),
                      page(6, "Continuation approved as in opening.\nRenovation confirmed subject to continuation.")]
    f = Example(tmp_path, data)

    def respond(req):
        assert "DO NOT LEAK" not in store.dump(req["passages"])
        assert len(req["unresolved"]) == 2
        caption, other, blank, annex, head, first, dependent, last = req["order"]
        return inventory(head, [
            action(first, independence="The signed annex states this vote and all terms independently."),
            action(dependent, depends=req["unresolved"], independence=None),
            action(last, depends=[dependent], independence="Opening not needed for final sentence.")],
            [exclude(caption, other, blank, annex, head)])
    calls = run(f, respond)
    assert [v[2] for v in calls if v[0] == "read"] == [[1,2,3,4],[5,6]]
    assert [v[0] for v in calls].count("resolve_read") == 1
    status = transfer.status(f.work)
    assert status["coverage"] == "partial" and status["verified_decisions"] == 1
    assert len(status["unresolved_items"]) == len(status["unresolved_passages"]) == 2
    assert not any(status[k] for k in ("register_admitted", "processing_completed", "export_eligible"))
    with transfer.workspace(f.work) as db:
        assert not db.execute("select * from records").fetchall()
        assert not db.execute("select * from meta where name='register_seal'").fetchone()
        assert db.execute("select english from readings where page=1").fetchone()[0] == inv.GAP
    with pytest.raises(ValueError):
        transfer.export(f.work)


@pytest.mark.parametrize("problem", ["bad_ref","support","wrong_subject","bad_vote","missing",
                                    "disagreement","duplicate","missing_condition","abstain","bad_merge"])
def test_local_failure_never_admits(tmp_path, problem):
    f = Example(tmp_path)

    def edit(stage, value, req):
        if stage not in ("extract","check_extract"):
            return
        head, first, second = req["order"]
        bad = value["items"][1]
        if stage == "extract":
            if problem == "bad_ref":
                bad["ref"] = "9999"
            if problem == "support":
                bad["evidence"] = [evidence("context","unknown")]
            if problem == "wrong_subject":
                bad["facts"].append(fact("location", "funding", second, "subject to",
                                          subject="Other site", link=None, owner=None, unit=None))
            if problem == "bad_vote":
                bad["facts"].append(fact("vote", "funding", second, "tally",
                                          yes=9,no=None,total=None,abstain=None,unanimous=None))
            if problem == "missing":
                value["items"].pop()
            if problem == "duplicate":
                value["items"].append(bad)
            if problem == "bad_merge":
                value["items"].pop()
                value["excluded"].append(exclude(second, into=head))
            if problem == "abstain":
                bad.update(type="unresolved", scope="unresolved", gaps=["Amount uncertain"])
            bad["reason"] = "initial private reason"
        if stage == "check_extract":
            if problem == "disagreement":
                bad.update(scope="preliminary")
            if problem == "missing_condition":
                bad.update(facts=[])
    calls = run(f, scripted, edit=edit)
    assert len([s for s,_,_ in calls if s == "resolve_extract"]) == int(
        problem in ("disagreement","missing_condition","bad_merge"))
    status = transfer.status(f.work)
    assert status["action"] == "partial_review" and status["verified_decisions"] == 1
    assert len(status["unresolved_items"]) == 1 and not status["export_eligible"]
    with pytest.raises(ValueError):
        transfer.export(f.work)


def test_shared_evidence_and_separate_authority(tmp_path):
    data = reading("Tender No. 0042 for A.D. Playground Ltd.",
                   "A.D. Playground Ltd. requested a term of three months.",
                   "Committee recommended a joint package for Road and Park.",
                   "Only if funds are available.", "4 yes, 1 no, 5 total.",
                   "Chair accepted the recommendation.", "Chair signed on 2025-01-09.")
    f = Example(tmp_path, data)

    def respond(req):
        head, shared, request, rec, limit, vote, accept, signed = req["order"]
        assert req["passages"][shared]["quote"] == data["pages"][0]["english"].splitlines()[1]
        both = [evidence("reference", shared), evidence("proposal", request)]
        return inventory(head, [
            action(rec, type="recommended", scope="preliminary", title="joint package", ref="0042",
                   evidence=both+[evidence("condition", limit),evidence("vote",vote)],
                   facts=[fact("identifier","0042",shared,"Tender"),
                          fact("condition","Only if funds are available",limit,"Condition"),
                          fact("component","Road",rec,"Package"),fact("component","Park",rec,"Package"),
                          fact("vote","4 yes, 1 no, 5 total.",vote,"Vote",
                               yes=4,no=1,total=5,abstain=None,unanimous=False)]),
            action(accept, type="accepted", scope="authorization", date_role="signature", ref="0042",
                   depends=[rec], action_date="2025-01-09", authority="Chair",
                   evidence=both+[evidence("signature", signed),evidence("context",rec)],
                   facts=[fact("date","2025-01-09",signed,"signature",
                               subject="Chair",link=None,owner=None,unit=None)])],
            [exclude(head,shared,request),exclude(limit,vote,into=rec),exclude(signed,into=accept)])
    run(f, respond)
    view = decision_knowledge.live(f.work, Path(transfer.export(f.work)["file"]))
    rec, signed = view["decisions"].values()
    assert signed["interpretation"]["authority"] == "Chair"
    assert signed["interpretation"]["decision_day"] == "2025-01-09"
    assert rec["interpretation"]["decision_day"] == "2025-01-01"
    assert rec["interpretation"]["outcome"] == "recommended" and signed["depends"] == [rec["anchor"]]
    assert rec["interpretation"]["reference"] == signed["interpretation"]["reference"] == "0042"
    assert len([f for f in rec["facts"] if f["kind"]=="component"]) == 2
    assert any(p["role"] == "proposal" for p in signed["reviewed_english"])


def test_eligibility_payment_and_later_condition(tmp_path):
    data = reading("Eligibility approved for the group.", "Grant approved for payment.")
    data["pages"].append(page(2, "Only if funds remain."))
    f = Example(tmp_path, data)

    def respond(req):
        header, first, second, end = req["order"]
        return inventory(header, [action(first),action(second, scope="payment", depends=[first],
            evidence=[evidence("condition", end)], facts=[fact("condition","Only if funds remain",end,"Limit")])],
            [exclude(header),exclude(end,into=second)])
    run(f, respond)
    file = Path(transfer.export(f.work)["file"])
    first, second = json.loads(file.read_bytes())["decisions"]
    assert first["scope"] == "authorization" and second["scope"] == "payment"
    assert second["proof"][second["facts"][0]["proof"]]["page"] == 2
    assert first["register_id"] != second["register_id"]


def price_layout():
    return dict(subject=2, outcome=5, other_columns=[1], prices=[
        dict(column=3,stage="original",currency=None,scale=None,unit="bus",basis="per bus",basis_column=None),
        dict(column=4,stage="negotiated",currency=None,scale=None,unit="bus",basis="per bus",basis_column=3)])


def table_fixture():
    data = reading("Carrier A")
    for page_no in range(1, 7):
        lines = ["[[HEAD]] |Ref|Activity|Offer per bus|New|Outcome|"]
        for i in range((page_no-1)*9,min(51,page_no*9)):
            label = "Rejected" if i >= 47 else "Approved"
            value = "120+30" if i == 2 else "90"
            lines.append(f"[[ROW]] |077|Activity {i}|100|{value}|{label}|")
        if page_no == 1:
            data["pages"][0]["english"] += "\n" + "\n".join(lines)
        else:
            data["pages"].append(page(page_no, "\n".join(lines)))
    data["pages"][-1]["english"] += "\nOpen a new procedure for the four rejected activities."
    return data


def table_response(req):
    head, caption, *_ = req["order"]
    acts, context = [], []
    rejected = [key for key in req["order"] if req["passages"][key].get("kind") == "ROW"
                and req["passages"][key]["cells"][-1] == "Rejected"]
    for key in req["assignment"]["anchors"]:
        entry = req["passages"][key]
        if entry.get("kind") == "ROW":
            acts.append(action(key, type="rejected" if key in rejected else "approved",
                               table=price_layout(), evidence=[evidence("caption",caption)]))
        elif key == req["order"][-1]:
            acts.append(action(key, scope="preliminary", evidence=[evidence("related_row",*rejected)],
                               depends=rejected))
        else:
            context.append(key)
    return inventory(head, acts, [exclude(*context)] if context else [])


def test_dense_individual_rows_repeat_ids_and_shared_instruction(tmp_path):
    f = Example(tmp_path, table_fixture())
    calls = run(f, table_response)
    assert [start for stage,start,_ in calls if stage == "extract"] == [1,13,25,37,49]
    assert len(calls) == 14
    assert transfer.status(f.work)["verified_decisions"] == 52
    file = Path(transfer.export(f.work)["file"])
    view = decision_knowledge.live(f.work, file)
    decisions = list(view["decisions"].values())
    assert len({d["locator"] for d in decisions}) == 52
    assert sum(d["interpretation"]["outcome"] == "rejected" for d in decisions) == 4
    for n, record in enumerate(decisions[:-1]):
        row = record["table"]
        assert row["cells"][:2] == ["077",f"Activity {n}"]
        assert row["printed_outcome"] == ("Rejected" if n>=47 else "Approved")
        assert len(record["facts"]) == 2
        for price in record["facts"]:
            assert price["value"] == row["cells"][price["column"]-1]
            assert price["role"] == row["headings"][price["column"]-1]
            assert price["currency"] is None and price["basis"] == "per bus"
            assert record["reviewed_english"][price["header_proof"]]["id"] == row["header"]
            assert record["reviewed_english"][price["proof"]]["id"] == row["row"]
            if price["value"] == "120+30":
                assert price["number"] is None
    assert decisions[-1]["interpretation"]["scope"] == "preliminary"
    assert set(decisions[-1]["depends"]) == {r["anchor"] for r in decisions[-5:-1]}


@pytest.mark.parametrize("field,value", [("currency","EUR"),("unit","vehicle"),("scale","1000"),
                                          ("column",6),("column",4),("basis","per day")])
def test_table_checks(field,value):
    en = {1:"Committee 007\n[[HEAD]] |Ref|Activity|Offer per bus|New per bus|Outcome|\n"
            "[[ROW]] |077|A|100|90|Approved|"}
    env = inv.plan(en,1)
    h,head,row = env["order"]
    layout = price_layout()
    layout["prices"][0][field] = value
    entry = inventory(h,[action(row,table=layout)],[exclude(h,head)])
    result = inv.assemble(entry,env,en,"2025-01-01")
    assert result["entries"][row]["error"] == "Invalid evidence selection"


@pytest.mark.parametrize("file", ["image", "english", "provider", "packet"])
def test_stale_source_blocks_reuse(tmp_path,file):
    f = Example(tmp_path)
    run(f,scripted)
    export = Path(transfer.export(f.work)["file"])
    with transfer.workspace(f.work) as db:
        token = db.execute("select token from jobs where stage='check_extract'").fetchone()[0]
    path = f.work/"packets"/token
    target = {"image":f.work/"pages"/f.sha/"page-1.png", "english":path/"1.txt",
              "provider":path/"provider.txt","packet":path/"request.json"}[file]
    target.unlink() if file == "image" else target.write_text(target.read_text().replace("0411","1411") + " ")
    with pytest.raises((ValueError,OSError)):
        decision_knowledge.live(f.work,export)
    assert not transfer.status(f.work)["export_eligible"]


def test_replay_and_different_reviewers(tmp_path):
    f = Example(tmp_path)
    run(f,scripted)
    with store.connect(f.work) as db:
        token,raw = db.execute("select token,response from jobs where stage='extract'").fetchone()
        assert pipeline.submit(db,token,raw,f.work)["state"] == "already accepted"
        with pytest.raises(ValueError,match="no longer open"):
            pipeline.submit(db,token,raw+" ",f.work)
        assert db.execute("select count(*) from records").fetchone()[0] == 2
        assert not pipeline.audit(db,f.work)["errors"]
        assert db.execute("select count(distinct actor) from jobs").fetchone()[0] == 4


def test_missing_meeting_date_never_dates_a_signature(tmp_path):
    data = reading("Committee 007 proceedings", "Meeting motion accepted.",
                   "Chair accepted the recommendation.", "Chair signed on 2025-01-09.")
    data["pages"][0].update(source_date=None, blocked=True,
                             english=inv.GAP + "\n" + data["pages"][0]["english"].split("\n",1)[1])
    f = Example(tmp_path, data)

    def respond(req):
        header, motion, accept, date = req["order"]
        return inventory(header, [
            action(motion, independence="Motion printed on the checked portion."),
            action(accept, type="accepted", date_role="signature", action_date="2025-01-09",
                   authority="Chair", evidence=[evidence("signature",date)],
                   facts=[fact("date","2025-01-09",date,"signature",subject="Chair",link=None,
                               owner=None,unit=None)],
                   independence="Signature names the authority and carries its own date and subject.")],
            [exclude(header),exclude(date, into=accept)])
    run(f, respond)
    status = transfer.status(f.work)
    assert status["verified_decisions"] == 1 and not status["register_admitted"]
    with transfer.workspace(f.work) as db:
        token = db.execute("select token from jobs where stage='check_read'").fetchone()[0]
        assert json.loads(db.execute("select meeting from docs").fetchone()[0])["date"] is None
    (f.work/"packets"/token/"provider.txt").unlink()
    after = transfer.status(f.work)
    assert "verified_decisions" not in after and not after["export_eligible"]


def test_bounded_title_adjudication(tmp_path):
    f = Example(tmp_path)

    def edit(stage, value, req):
        if stage == "check_extract":
            value["items"][0].update(title="Request 0410")
        if stage == "resolve_extract":
            assert set(req["disagreements"]) == {"2"}
            assert "0411" not in store.dump(req["disagreements"])
            value["resolutions"]["2"]["choose"] = "second"
    assert [a[0] for a in run(f,scripted,edit=edit)].count("resolve_extract") == 1
    data = json.loads(Path(transfer.export(f.work)["file"]).read_bytes())
    assert data["decisions"][0]["subject"] == "Request 0410"
    assert sum(bool(c["adjudication"]) for c in data["verification"]["checks"]) == 1


def test_verified_zero_is_not_a_failure(tmp_path):
    f = Example(tmp_path,reading("The proposal was presented for discussion only."))
    run(f, lambda req:inventory(req["order"][0],[],[exclude(*req["order"])]))
    status = transfer.status(f.work)
    assert status["coverage"] == "complete" and status["verified_decisions"] == 0
    assert status["register_admitted"] and not status["export_eligible"]


def test_pending_window_survives_restart_without_redispatch(tmp_path):
    f = Example(tmp_path,table_fixture())
    def stop(db,calls):
        return calls and calls[-1][0] == "check_extract"
    run(f,table_response,pause=stop)
    with store.connect(f.work) as db:
        manager = batches.Manager(f.work,invoke=lambda *args:pytest.fail("Unexpected recovery call"))
        manager.recover(db)
        assert not manager.next_step(db)
        assert db.execute("select cursor from docs").fetchone()[0] == 13
        assert db.execute("select count(*) from jobs where state='accepted' and first=1 "
                          "and stage like '%extract'").fetchone()[0] == 2
        assert db.execute("select count(*) from records").fetchone()[0] == 0
    assert not transfer.status(f.work)["export_eligible"]


def test_explicit_lookup_cites_once_and_never_becomes_action(tmp_path):
    f = Example(tmp_path, reading("File reference 0009-B", "Works recommended.", "Works approved."))

    def respond(req):
        head, reference, rec, approve = req["order"]
        acts = [action(k, type=kind, ref="0009-B", facts=[fact("identifier","0009-B",reference,"File")])
                for k,kind in ((rec,"recommended"), (approve,"approved"))]
        return inventory(head, acts, [exclude(head,reference)])
    run(f,respond)
    file = Path(transfer.export(f.work)["file"])
    for decision in json.loads(file.read_bytes())["decisions"]:
        assert "File reference" not in decision["content"]
        pos, = decision["reference_proofs"]
        assert pos == decision["facts"][0]["proof"]
        assert decision["proof"][pos]["english_quote"] == "File reference 0009-B"


@pytest.mark.parametrize("name", ["County Board", "District Assembly", "Public Works Committee"])
def test_abbreviated_subject_and_literal_relationship(name):
    line = "B.C. Services received USD 180."
    en = {1:f"{name} 007\n{line}"}
    env = inv.plan(en,1)
    header, anchor = env["order"]
    amount = fact("amount", "USD 180", anchor, "received", link=None, subject="B.C. Services",
                  owner="B.C. Services", number="180", currency="USD", scale="1",
                  unit=None, stage="received", period=None, vat=None, group=None, part=None)
    data = inventory(header,[action(anchor,facts=[amount])],[exclude(header)])
    data["meeting"]["authority"] = name
    result = inv.assemble(data,env,en,"2025-01-01")
    assert result["entries"][anchor]["facts"][0]["link"] == line
    amount["subject"] = "Other Services"
    assert inv.assemble(data,env,en,"2025-01-01")["entries"][anchor]["error"]


def test_missing_column_and_incomplete_row():
    en = {1:"Committee 007\n[[HEAD]] |Ref|Activity|Offer per bus|New|Outcome|\n"
            "[[ROW]] |077|A|100|90|Approved|\n[[ROW]] |077|B|100|Approved|"}
    env = inv.plan(en,1)
    h,head,first,last = env["order"]
    layout = price_layout()
    layout["prices"].pop()
    entry = inventory(h,[action(first,table=layout),action(last,table=price_layout())],[exclude(h,head)])
    entries = inv.assemble(entry,env,en,"2025-01-01")["entries"]
    assert "column" in entries[first]["detail"] and "misaligned" in entries[last]["detail"]

