"""Read historic diagnostics and signed turns without evaluating old inputs again."""
from contextlib import closing
import json
import sqlite3

from . import RUN, direct, fingerprint, require, usage
from .replay import load

RUNS = RUN.parents[1]
DESK = {
    "doc-65474eb4ff62fc156a15": RUNS/"decision-desk-hebrew-v2/hebrew/51ee917e693ff5bb",
    "doc-1326ef9fa98acce37379": RUNS/"decision-desk-hebrew-v3/hebrew/d606b05665d014b7",
}


def ledger(root, arm):
    db = sqlite3.connect((root/arm/"ledger.sqlite3").as_uri()+"?mode=ro&immutable=1",uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


def signed(root, doc, arm):
    with ledger(root,arm) as db:
        stages = {}
        for row in db.execute("""SELECT role, state, output, raw FROM turns JOIN events USING(rid)
                                 WHERE kind='sealed' AND doc=?""",(doc,)):
            result = json.loads(row["output"])
            require(row["state"]=="completed" and fingerprint(result)==row["raw"],"Changed signed-in turn")
            stages[row["role"]] = result
        rows = [r for r in direct.rows(db) if r["document"]==doc]
        require(len(stages)==len(rows),"Missing completed turn")
        return stages, dict(turns=len(rows),estimated_credits=usage.totals(rows,"estimated_credits"))


def saved_diagnostic():
    return load(RUNS / "decision-hebrew-offline-v3/diagnostic-c8896202b71d.json")
