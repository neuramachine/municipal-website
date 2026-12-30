"""Read the stopped pilot without executing either the old or current extraction code."""
from contextlib import closing
import json
import sqlite3

from . import PILOT, RUN, digest, fingerprint, require

ARCHIVE = PILOT.parent.parent / "decision-hebrew-offline-v2/v1"
# Pinned projections captured by the original, binding-checked, offline direct.baseline.
SNAPSHOTS = {
    "af036961149626da6842b288a733287dca4051923c6c9687975899d3a9b8fd06",
    "904a98a81376b60dd49780379758098b13e4e931d64c7b88e1425a00e52fc1c7",
}


def audit(name):
    expected = {"report":"cb99a945465fcfaa06c9623a557c978fb954621588901a77ed3d83e4a9912d75",
                "unresolved":"4302f89b99dea5fa4807d5047b3629f508180e9886c4e89f3004230700ffec73"}
    raw = (RUN / (name+".json")).read_bytes()
    require(digest(raw) == expected[name], "Changed historical pilot audit")
    return json.loads(raw)


def saved(source):
    doc = source.info["document"]
    raw = (ARCHIVE / (doc + ".json")).read_bytes()
    require(digest(raw) in SNAPSHOTS, "Changed historical snapshot")
    record = json.loads(raw)
    pilot = json.loads(PILOT.read_bytes())
    require(record["source"] == source.info and record["contract"] == pilot["version"],
            "Changed historical contract or original")
    uri = (RUN / "direct/ledger.sqlite3").as_uri() + "?mode=ro"
    stages = {}
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("""SELECT role,binding,raw,state,output FROM turns JOIN events USING(rid)
                             WHERE kind='sealed' AND doc=? ORDER BY seq""", (doc,)).fetchall()
        require(len(rows) == len(record["turns"]), "Missing historical turns")
        for (role, binding, seal, state, output), expected in zip(rows, record["turns"]):
            stage = json.loads(output)
            require(expected == dict(role=role, binding=binding, sealed=seal)
                    and state == "completed" and fingerprint(stage) == seal, "Changed historical turn")
            stages[role] = stage
    require(record["initial"] == stages["initial"]["answer"], "Changed historical reading")
    return record, stages
