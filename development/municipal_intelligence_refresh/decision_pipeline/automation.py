"""Local catalogue monitoring and opt-in, single-document Hebrew API runs."""
from contextlib import closing
from datetime import datetime
import json
import re
import threading

import batches
import hebrew_runs as runs
from store import CORPUS, dump, read_db, require, single_source

DEFAULT = dict(interval=300, expand=False, enabled=False, daily=0, start="", end="")
INTERVALS = (0, 60, 300, 900, 1800, 3600)


def settings(db):
    if single_source(db):
        return dict(DEFAULT, interval=0)
    row = db.execute("select value from meta where name='automation'").fetchone()
    return json.loads(row[0]) if row else DEFAULT.copy()


def validate(body):
    s = {k: body.get(k) for k in DEFAULT}
    require(type(s["interval"]) is int and s["interval"] in INTERVALS, "Choose a monitoring interval.")
    require(all(type(s[k]) is bool for k in ("expand", "enabled")), "Choose the automation switches.")
    require(type(s["daily"]) is int and 0 <= s["daily"] <= batches.MAX_COST
            and (not s["enabled"] or s["daily"] >= runs.MINIMUM), "Set a daily limit of at least $1.")
    require((s["start"] == s["end"] == "") or
            (all(isinstance(t, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t)
                 for t in (s["start"], s["end"])) and s["start"] != s["end"]),
            "Choose different start and end times.")
    return s


def in_window(s, now):
    a, b = s["start"], s["end"]
    t = now.strftime("%H:%M")
    return not a or (a <= t < b if a < b else t >= a or t < b)


def spending(manager, today):
    """Attribute charges to the local day of each submission. Never age out unknown costs."""
    used = reserved = 0
    for job in manager.jobs.values():
        if not job.get("automatic"):
            continue
        if (job["state"] in ("finished", "review") and
                datetime.fromtimestamp(job["updated"]).date() < today):
            continue
        with closing(read_db(manager.home / job["id"] / "api/ledger.sqlite3")) as ledger:
            paid, held = ledger.execute("""
                select coalesce(sum(case when date(e.stamp,'localtime')=? then r.cost end),0),
                       coalesce(sum(case when r.cost is null then r.held end),0)
                from requests r left join events e on e.seq=(
                    select max(seq) from events where rid=r.rid and kind='intent'
                )
            """, (today.isoformat(),)).fetchone()
            used += paid
            reserved += held
    return used, reserved


class Automation:
    def __init__(self, manager):
        self.manager = manager
        self.wake = threading.Event()
        self.api = None  # session only, including when using Keychain
        self.note = ""
        self.last_run = None

    def status(self, db):
        with self.manager.lock:
            s = settings(db)
            used, reserved = spending(self.manager, datetime.now().date())
            note = self.note
            if self.last_run and self.api and self.manager.jobs[self.last_run]["state"] in ("finished", "review"):
                note = "Last run saved in Results."
            return dict(**s, armed=self.api is not None, used=used, reserved=reserved,
                        note=note or ("Confirm to resume after restart." if s["enabled"] else ""))

    def suspend(self, note):
        with self.manager.lock:
            self.api = None
            self.note = note
            for job in self.manager.jobs.values():
                if job.get("automatic") and job["state"] in ("queued", "running"):
                    self.manager.update(job, state="pausing")

    def save(self, db, body, corpus=CORPUS):
        require(not single_source(db), "Isolated selections cannot enable automation")
        s = validate(body)
        api = None
        if s["enabled"]:
            api = runs.authorize(dict(service="responses", mode="hebrew_api", budget=s["daily"]), body)
        with self.manager.lock, db:
            old = settings(db)
            if api:
                require(not any(j.get("automatic") and j["state"] in runs.OPEN
                                for j in self.manager.jobs.values()),
                        "Pause the automatic batch before changing its settings, or turn automation off.")
                if not old["enabled"]:
                    # Exclude the whole catalogue, even municipalities outside today's scope.
                    db.execute("create table if not exists automatic_seen(sha text primary key)")
                    db.execute("delete from automatic_seen")
                    with closing(read_db(corpus)) as src:
                        db.executemany("insert or ignore into automatic_seen(sha) values(?)",
                                       src.execute("select lower(sha256) from documents where sha256 is not null"))
            db.execute("insert or replace into meta values('automation',?)", (dump(s),))
            db.commit()
            if not api:
                self.suspend("")
            self.api = api
            self.last_run = None
            self.note = "Waiting for new documents." if api else ""

    def resume_budget(self, db, job):
        """Explicit resume still shares today's cap and the original batch ceiling."""
        used, reserved = spending(self.manager, datetime.now().date())
        current = settings(db)
        require(not reserved, "Check outstanding automatic reservations before resuming.")
        limit = current["daily"] or job["daily"]
        with closing(read_db(self.manager.home / job["id"] / "api/ledger.sqlite3")) as ledger:
            paid = runs.responses.spending(ledger)["receipted_nanousd"]
        require(limit * 1000 > used, "Automatic daily limit reached.")
        return min(job["manifest"]["spec"]["budget"] * 1000, paid + limit * 1000 - used)

    def dispatch(self, db, now):
        """Called by the single server watcher, never by a read or preview."""
        m = self.manager
        with m.lock:
            if self.api is None:
                return
            s = settings(db)
            if not s["enabled"]:
                return
            if m.worker and m.worker.is_alive():
                self.note = "Waiting for the current batch to finish."
                return
            if self.last_run and m.jobs[self.last_run]["state"] == "failed":
                self.suspend("Last run failed. Check Results before confirming again.")
                return
            self.last_run = None
            if not in_window(s, now):
                self.note = "Waiting for the next processing window."
                return
            used, reserved = spending(m, now.date())
            if reserved:
                self.suspend("Check outstanding API reservations before re-enabling.")
                return
            remaining = s["daily"] - (used + 999) // 1000
            if remaining < runs.MINIMUM:
                self.note = "Less than $1 available. New starts wait until tomorrow."
                return
            # Job files survive interruption between durable job creation and marking seen.
            attempted = {d["source"]["sha256"] for j in m.jobs.values() for d in j["manifest"]["documents"]}
            skipped = 0
            for row in db.execute("""select key,city,sha from docs d
                    where active and origin='live' and stage='inbox' and length(sha)=64
                    and not exists(select 1 from automatic_seen a where a.sha=d.sha)
                    and not exists(select 1 from batch_runs b where b.city=d.city
                        and b.state in ('queued','running','paused','pausing','stopping'))
                    order by added,key"""):
                if row["sha"] in attempted:
                    continue
                spec = dict(mode="hebrew_api", service="responses", budget=remaining, cities=[row["city"]],
                            band="all", format="all", maxPages=0, limit=1, topics="", exclude="",
                            start=None, end=None, undated=True)
                manifest, preview = runs.scope(db, spec, only_key=row["key"])
                if not preview["total"]:
                    skipped += 1
                    continue
                self.last_run = m.create(manifest, preview, self.api, automatic=True, daily=s["daily"])["batch"]
                with db:
                    db.execute("insert into automatic_seen(sha) values(?)", (row["sha"],))
                self.note = "Processing one document. See Process for progress."
                return
            self.note = (f"{skipped} pending eligibility checks. See Documents." if skipped
                         else "Waiting for new eligible documents.")
