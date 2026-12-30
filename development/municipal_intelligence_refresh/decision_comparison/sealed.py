"""Explicit reuse of immutable Desk candidates. No extraction or historical grades."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from development.municipal_intelligence_refresh.decision_hebrew import drafts
from . import (EFFORT, MODEL, assessment, contract, digest, fingerprint, pipeline,
               plan, replay, require, runner, usage, validation)


def ledger(root, arm):
    path = root / arm / "ledger.sqlite3"
    require(path.is_file() and not path.with_name(path.name+"-wal").exists(),
            "Requires a closed, checkpointed candidate ledger")
    db = sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


def load_pair(source, root, expected):
    """Caller pins the original execution and version, even across an evaluator-only change."""
    job = replay.load(root/"job.json")
    manifest, doc = job["manifest"],source.info["document"]
    require(job["state"] in ("incomplete","review","finished") and manifest["spec"]["mode"]=="hebrew_pair"
            and manifest["version"]==expected["version"]
            and job["fingerprint"]==fingerprint(manifest)==expected["execution"],
            "Changed or unsealed paired execution")
    require(expected["contract"]==contract.INTERPRETATION and expected["engine"]==pipeline.version()
            and (manifest["model"],manifest["effort"],manifest["tier"])==(MODEL,EFFORT,"Standard"),
            "Incompatible contract, candidate version or settings")
    require([d["source"] for d in manifest["documents"] if d["doc"]==doc]==[source.info]
            and source.info==expected["source"]
            and [digest(source.render(n,[])) for n in source.text]==expected["pages"], "Changed original or pages")
    for arm in ("direct","api","evaluation"):
        with ledger(root,arm) as db:
            require([json.loads(x[0]) for x in db.execute("SELECT raw FROM events WHERE kind='pilot'")]
                    ==[[arm,job["fingerprint"]]], "Wrong ledger binding")
    with ledger(root,"api") as db:
        record = db.execute("SELECT provenance,version FROM documents WHERE doc=?",(doc,)).fetchone()
        require(record and json.loads(record[0])==source.info and record[1]==expected["engine"],
                "Changed candidate engine or source")
        roles = {r[0] for r in db.execute("SELECT role FROM requests WHERE doc=?",(doc,))}
        require({"initial","independent"}<=roles<=set(("initial","independent","adjudication"))
                and all(r["state"]=="completed" for r in usage.api_rows(db) if r["document"]==doc),
                "Incomplete API candidate")
    api, stages = replay.saved_api(source,root,roles=sorted(roles))
    require(api["version"]==expected["engine"], "Changed candidate version")
    current = "stages" in api
    if current:
        require(roles=={"initial","independent","adjudication"}, "Missing API source review")
    else:
        for stage in stages.values():
            validation.structure(stage["seal"],contract.SEAL)
    direct = replay.load(root/doc/"direct.json")
    with ledger(root,"direct") as db:
        turns = {t["role"]:t for t in db.execute("SELECT * FROM turns WHERE doc=?",(doc,))}
        roles = {name.split(":")[0] for name in turns}
        require({"initial","independent"}<=roles<={"initial","independent","adjudication"}
                and (not current or "adjudication" in roles), "Incomplete Direct candidate")
        for name,turn in turns.items():
            require(turn["state"]=="completed", "Interrupted candidate")
            inputs = [json.loads(r[0]) for r in db.execute(
                "SELECT raw FROM events WHERE rid=? AND kind='input'", (turn["rid"],))]
            if current:
                stage = json.loads(turn["output"])
                require(len(inputs)==1 and turn["binding"]==fingerprint([source.info,inputs[0]["request"]])
                        and stage["thread"] and stage["turn"] and [r[0] for r in db.execute(
                            "SELECT raw FROM events WHERE rid=? AND kind='sealed'",(turn["rid"],))]
                        == [fingerprint(stage)], "Changed Codex reading")
                continue
            schema = contract.RULING if name=="adjudication" else contract.READING
            instructions = contract.legacy_request(name,[])["instructions"]
            require(len(inputs)==1 and inputs[0]["schema"]==schema
                    and inputs[0]["instructions"]==instructions
                    and inputs[0]["packet"]["source"]==source.overview()
                    and turn["binding"]==fingerprint([source.info,MODEL,EFFORT,instructions,
                        inputs[0]["packet"],schema,contract.SEAL,contract.tools(schema)]),
                    "Changed Direct source or instructions")
            stage = json.loads(turn["output"])
            require([r[0] for r in db.execute("SELECT raw FROM events WHERE rid=? AND kind='sealed'",
                    (turn["rid"],))]==[fingerprint(stage)] and stage.get("seal"),"Changed Direct seal")
            validation.structure(stage["seal"],contract.SEAL)
            if name=="initial":
                require(drafts.initial_reading(stage)==direct["initial"],"Changed Direct snapshot")
    outputs = dict(api=(drafts.initial_reading(stages["initial"]),api),
                   direct=(direct["initial"],direct["final"]))
    # The old private order is used only to authenticate precisely what the judges saw.
    # No prior pair, result, reference, judgment, or assignment enters the fresh assessment.
    with ledger(root,"evaluation") as db:
        for stage in ("initial","final"):
            row = db.execute("SELECT private,binding FROM pairs WHERE doc=? AND stage=?",(doc,stage)).fetchone()
            require(row, "Missing sealed pair")
            order = json.loads(row["private"])
            require(set(order)=={"X","Y"} and set(order.values())==set(outputs),"Invalid historical binding")
            views = {key:assessment.neutral(first,None if stage=="initial" else last)
                     for key,(first,last) in outputs.items()}
            pair = {side:views[arm] for side,arm in order.items()}
            require(fingerprint([doc,stage,pair,order])==row["binding"], "Changed sealed projection")
    # Operational observations such as the hold reason are outside the anonymous projection.
    require(fingerprint(outputs)==expected.get("outputs"), "Changed or unpinned candidate snapshots")
    return outputs


def evaluate(source, root, expected, reference, reference_sha256, sessions, folder):
    """Use only an explicitly pinned, fresh source audit in a separate evaluation workspace."""
    require(not folder.exists() and not folder.resolve().is_relative_to(root.resolve()),
            "New assessment destination required")
    database = sessions.db.execute("PRAGMA database_list").fetchone()[2]
    require(database and not Path(database).resolve().is_relative_to(root.resolve())
            and 0 < sessions.limit <= plan.CREDIT_STOPS["evaluation"],
            "Separate evaluation ledger and bounded session required")
    doc = source.info["document"]
    require(fingerprint(reference)==reference_sha256 and reference.get("visibility")=="source_only"
            and reference.get("source_sha256")==source.info["sha256"]
            and reference.get("compatibility")==assessment.compatibility(source),
            "Incompatible independent reference")
    require(not sessions.db.execute("SELECT 1 FROM turns WHERE doc=? AND role NOT LIKE 'reference.%'",
                                    (doc,)).fetchone(), "Prior judgments cannot be reused")
    require(not sessions.db.execute("SELECT 1 FROM sqlite_master WHERE name='pairs'").fetchone()
            or not sessions.db.execute("SELECT 1 FROM pairs WHERE doc=?",(doc,)).fetchone(),
            "A new blind assignment is required")

    class SealedReference:
        def ask(self,src,role,instructions,packet,schema):
            # No fallback to a provider, even for a missing adjudication.
            request = fingerprint([src.info,MODEL,EFFORT,instructions+contract.WORK,packet,
                                   schema,contract.SEAL,contract.tools(schema)])
            rows = list(sessions.db.execute("""SELECT output,raw FROM turns JOIN events USING(rid)
                WHERE doc=? AND role=? AND binding=? AND state='completed' AND kind='sealed'""",
                (doc,role,request)))
            require(len(rows)==1, "Missing independent source seal")
            stage = json.loads(rows[0][0])
            require(fingerprint(stage)==rows[0][1] and stage.get("seal"), "Changed source review")
            validation.structure(stage["seal"],contract.SEAL)
            return stage

    checked = assessment.assess(SealedReference(),source,"reference",{})
    require(checked==reference, "Reference differs from independent review")
    ref = assessment.reference_view(checked)
    require(ref["actions"] or assessment.is_context(ref), "No eligible reference for reassessment")
    outputs = load_pair(source,root,expected)
    folder.mkdir(mode=0o700)
    pipeline.save(folder,"binding",dict(previous=expected["execution"],candidate_version=expected["version"],
                  outputs=expected["outputs"],reference=reference_sha256,**assessment.compatibility(source)))
    return runner.evaluate(source,sessions,ref,outputs,folder)
