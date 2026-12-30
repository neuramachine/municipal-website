"""Decision runs. The scheduler owns assignments, never the decision rules."""

import json
import logging
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.parse import unquote

import decision_models as models
import pipeline
from collection_targets import TARGETS
from render import IMAGES, OFFICE
from store import RULES, STAGES, WORK, connect, dump, get, now, read_db, require, sha, single_source


class AssignmentChanged(ValueError):
    """A selected source no longer matches its preview."""


MODES = {
    "prepare": "Prepare pages",
    "draft": "One draft per document",
    "translate": "Validated translation",
    "full": "Full decision cycle",
}
BANDS = {"priority", "new", "linked", "archive", "other", "all"}
FORMATS = {"all", "pdf", "office", "web", "image"}


def archive_options(db):
    """Count each current original once, even if it covers several targets."""
    counts = dict.fromkeys(TARGETS, 0)
    total = assigned = 0
    for coverage, count in db.execute("""
        select json_extract(a.details,'$.coverage'), count(*) from docs d
        join aliases a on d.key=a.key and d.doc=a.doc where d.active group by 1
    """):
        total += count
        if coverage:
            assigned += count
            for kind in json.loads(coverage):
                counts[kind] += count
    return dict(targets=TARGETS, counts=counts, total=total, assigned=assigned)


TASKS = {
    "prepare": ["inbox"],
    "draft": ["inbox", "read", "extract"],
    "translate": ["inbox", "read", "check_read", "resolve_read"],
    "full": ["inbox", *models.ROLES],
}
MAX_COST = 100_000_000_000


def known_cities(db):
    return json.loads(db.execute("select value from meta where name='cities'").fetchone()[0])


def city_info(db):
    result = {
        k: {"name": v, "code": "", "he": "", "pending": 0, "priority": 0}
        for k, v in known_cities(db).items()
    }
    additions = db.execute("select value from meta where name='collection_authorities'").fetchone()
    if additions:
        for key, info in json.loads(additions[0]).items():
            result[key].update(info)
    history = Path(db.execute("select value from meta where name='history'").fetchone()[0])
    with closing(read_db(history)) as h:
        if "name_he" in {r[1] for r in h.execute("pragma table_info(cities)")}:
            for r in h.execute("select id,authority_code,name_he from cities"):
                if r["id"] in result:
                    result[r["id"]].update(code=r["authority_code"], he=r["name_he"])
    for (
        r
    ) in db.execute("""select city,count(*) pending,sum(band='priority') priority from docs where active
        and stage not in ('done','screened','hold','context') group by city"""):
        result[r["city"]].update(pending=r["pending"], priority=r["priority"])
    return result


def integer(n, low, high):
    require(type(n) is int and low <= n <= high, f"Enter a whole number from {low} to {high}.")
    return n


def validate(db, raw, catalog, *, candidate=None):
    require(isinstance(raw, dict), "Select a configuration.")
    if single_source(db):
        require(not candidate and raw.get("service") in ("local", "codex"),
                "Isolated selections support only local preparation and the Codex register")
    s = {
        k: raw[k]
        for k in (
            "cities",
            "mode",
            "band",
            "format",
            "limit",
            "maxPages",
            "topics",
            "exclude",
            "start",
            "end",
            "undated",
            "service",
            "budget",
        )
    }
    require(
        isinstance(s["cities"], list) and s["cities"] and set(s["cities"]) <= set(known_cities(db)),
        "Select at least one municipality.",
    )
    s["cities"] = sorted(set(s["cities"]))
    require(
        s["mode"] in (candidate or MODES) and s["format"] in FORMATS and s["band"] in BANDS,
        "Unknown stage or scope."
    )
    require(type(s["undated"]) is bool, "Choose whether to include undated records.")
    for k in ("topics", "exclude"):
        require(
            isinstance(s[k], str)
            and len(s[k]) <= 500
            and not re.search(r"sk-[A-Za-z0-9_-]{15,}", s[k]),
            "Use brief public search phrases only.",
        )
    integer(s["limit"], 0, 10000)
    integer(s["maxPages"], 0, 10000)
    for k in ("start", "end"):
        if s[k] is not None:
            integer(s[k], 1900, 2100)
    require(not s["start"] or not s["end"] or s["start"] <= s["end"], "Check the year range.")
    s["gap"] = raw.get("gap", "")
    require(
        isinstance(s["gap"], str) and (not s["gap"] or s["gap"] in TARGETS), "Unknown coverage target."
    )
    for key in ("archiveRole", "family"):
        value = raw.get(key, "")
        require(
            not (s["gap"] and value), "Clear older archive filters before choosing a coverage target."
        )
        require(
            isinstance(value, str)
            and len(value) <= 1000
            and not re.search(r"sk-[A-Za-z0-9_-]{15,}", value),
            "Invalid collection filter.",
        )
        s[key] = value
    if candidate:
        require(s["service"] == candidate[s["mode"]], "Incompatible candidate service.")
        s["budget"] = integer(s["budget"], 10000, MAX_COST) if s["service"] == "responses" else 0
        return s
    service = s["service"]
    require(
        service in ("local", "codex", "responses") and (s["mode"] == "prepare") == (service == "local"),
        "Local work prepares pages only. Choose a model service for other stages.",
    )
    s["roles"] = {}
    for role in sorted({models.ROLES[t] for t in TASKS[s["mode"]] if t in models.ROLES}):
        provider = service if role in ("translation", "extraction") else "codex"
        opt = raw["roles"][role]
        m, e = opt["model"], opt["effort"]
        if provider == "codex":
            require(
                m in catalog and e in catalog[m]["efforts"] and e not in ("ultra", "persistent"),
                "Check Codex access and choose an available model and effort.",
            )
        else:
            require(m in models.RATES and e in models.EFFORTS, "Unsupported API model or effort.")
        s["roles"][role] = {"provider": provider, "model": m, "effort": e}
    s["budget"] = integer(s["budget"], 10000, MAX_COST) if service == "responses" else 0
    return s


def in_year_range(s, years):
    return any((s["start"] or 1900) <= year <= (s["end"] or 2100) for year in years)


def selection(db, s, *, candidates=False, only_key=None):
    """Select exact source versions. Catalogue phrases only select work, never determine eligibility."""
    cities = s["cities"]
    stages = list(STAGES) if candidates else TASKS[s["mode"]]
    busy = {
        r[0]
        for r in db.execute(
            "select city from batch_runs where state in ('queued','running','paused','pausing','stopping')"
        )
    }
    groups = {c: [] for c in cities}
    counts = {c: 0 for c in cities}
    supervised = {c: 0 for c in cities}
    # Skip a known oversized packet until a supervised worker advances that
    # exact source version and page. Small batches must keep making progress.
    manual = {
        tuple(r)
        for r in db.execute("""select f.key,f.stage,f.cursor from batch_files f
        join batch_steps s on s.file=f.id where s.state='supervised'""")
    }
    # Explain otherwise matching exclusions without opening restricted originals.
    # Only the selected, approved alias may enter the Hebrew source check.
    # Paired runs start with a reference reader before either candidate.
    direct = ""
    if candidates:
        direct = """when d.key in (select key from aliases
                        where json_extract(details,'$.archive_access')='context') then 'Archive only'
                    when d.key in (select key from aliases
                        where json_extract(details,'$.archive_access') is not null)"""
        if s["mode"] in ("hebrew_api", "hebrew_direct"):
            direct += """ and json_extract(a.details,'$.archive_access') is not 'review'
                          then 'Select the approved Collection original'"""
        else:
            direct += """ then 'Collection originals require source review before comparison'"""
    gate = f"""case
        when json_extract(a.details,'$.edition.alternate')=1 then 'Equivalent original'
        when d.kind='archive_context' then 'Archive only'
        {direct}
        when exists(select 1 from jobs j where j.key=d.key and j.state='open') then 'Assigned'
        when json_extract(a.details,'$.sealed') is not null then 'Sealed'
        when exists(select 1 from issues i where i.key=d.key and blocking and closed is null)
            then 'Blocking issue'
        end"""
    q = (
        """select d.key,d.doc,d.stage,d.cursor,d.city,d.indexed,d.physical,d.title,d.band,d.format,d.url,d.updated,
        coalesce(json_extract(a.details,'$.catalog_year_strings'),json_extract(a.details,'$.catalog_date')) published,
        json_extract(a.details,'$.archive_role') kind, json_extract(a.details,'$.collection_hints') hints,
        json_extract(a.details,'$.source_topics') topics, json_extract(a.details,'$.document_type') raw_type,
        json_extract(a.details,'$.coverage') coverage"""
        + (""",d.sha,d.path,json_extract(a.details,'$.archive_access') archive_access,
               json_extract(a.details,'$.collection_evidence') collection_evidence,"""
           + gate + " excluded" if candidates else "")
        + """ from docs d join aliases a on a.doc=d.doc and a.key=d.key
        where d.active and d.city in ("""
        + ",".join("?" * len(cities))
        + ") and d.stage in ("
        + ",".join("?" * len(stages))
        + ")"
    )
    if not candidates:
        q += " and (" + gate + ") is null"
    args = [*cities, *stages]
    if only_key is not None:
        q += " and d.key=?"
        args.append(only_key)
    if s.get("gap"):
        q += " and json_extract(a.details,?) is not null"
        args.append("$.coverage." + s["gap"])
    if s.get("archiveRole") == "__missing__":
        q += " and json_extract(a.details,'$.archive_role') is null"
    elif s.get("archiveRole"):
        q += " and json_extract(a.details,'$.archive_role')=?"
        args.append(s["archiveRole"])
    if s.get("family") == "other":
        q += " and json_extract(a.details,'$.collection_hints')='[]'"
    elif s.get("family"):
        q += " and exists(select 1 from json_each(a.details,'$.collection_hints') where value=?)"
        args.append(s["family"])
    if s["band"] != "all":
        q += " and d.band=?"
        args.append(s["band"])
    if s["maxPages"] and not candidates:
        q += " and coalesce(d.physical,d.indexed) between 1 and ?"
        args.append(s["maxPages"])
    fmt = s["format"]
    if fmt != "all":
        allowed = sorted(
            {
                "office": OFFICE,
                "image": IMAGES,
                "web": {"txt", "html", "htm", "json", "csv"},
                "pdf": {"pdf"},
            }[fmt]
        )
        q += " and d.format in (" + ",".join("?" * len(allowed)) + ")"
        args.extend(allowed)
    q += " order by d.stage='inbox',case d.band when 'new' then 0 when 'priority' then 1 else 2 end,coalesce(d.physical,d.indexed,99999),d.doc"
    inc, exc = (
        [x.strip().casefold() for x in s[k].split(",") if x.strip()] for k in ("topics", "exclude")
    )
    for r in db.execute(q, args):
        c = r["city"]
        if c in busy:
            continue
        date = str(r["published"] or "")
        dates = re.findall(r"\b[0-9]{4}\b", date) if date.startswith("[") else [date]
        years = [int(str(v)[:4]) for v in dates if re.match(r"^[0-9]{4}", str(v))]
        if s.get("gap"):
            # One document can cover a meeting in December and the next fiscal year.
            years = json.loads(r["coverage"])[s["gap"]]["years"]
        if years:
            if not in_year_range(s, years):
                continue
        elif not s["undated"]:
            continue
        if inc or exc:
            t = " ".join(
                (
                    r["title"] or "",
                    r["doc"],
                    unquote(r["url"] or ""),
                    str(r["kind"] or ""),
                    str(r["raw_type"] or ""),
                    str(r["topics"] or ""),
                )
            ).casefold()
            if (inc and not any(i in t for i in inc)) or any(e in t for e in exc):
                continue
        if candidates:
            groups[c].append(dict(r))
            continue
        needs_images = s["mode"] != "prepare" and not (s["mode"] == "draft" and r["stage"] == "extract")
        if (r["key"], r["stage"], r["cursor"]) in manual or (
            needs_images
            and (
                r["format"] != "pdf"
                and r["format"] not in IMAGES
                or (r["physical"] or 0) > models.MAX_IMAGES
            )
        ):
            supervised[c] += 1
            continue
        counts[c] += 1
        if not s["limit"] or len(groups[c]) < s["limit"]:
            groups[c].append(dict(r))
    if candidates:
        return groups, busy
    fingerprint = sha(dump([RULES, s, groups]).encode())
    summary = []
    for city, rows in groups.items():
        summary.append(
            {
                "city": city,
                "available": counts[city],
                "supervised": supervised[city],
                "selected": len(rows),
                "busy": city in busy,
                "pages": sum(r["physical"] or r["indexed"] or 0 for r in rows),
                "sample": [
                    {
                        k: r[k]
                        for k in (
                            "key",
                            "doc",
                            "title",
                            "stage",
                            "format",
                            "physical",
                            "indexed",
                            "kind",
                        )
                    }
                    for r in rows[:3]
                ],
            }
        )
    return groups, {
        "fingerprint": fingerprint,
        "cities": summary,
        "total": sum(map(len, groups.values())),
        "eligible": sum(counts.values()),
        "supervised": sum(supervised.values()),
        "pages": sum(r["pages"] for r in summary),
    }


def pending_api(db, run):
    # After extraction only Codex review and adjudication can follow. Resuming
    # those stages must not ask for another project's key or spending consent.
    return bool(
        db.execute(
            """select 1 from batch_files where run=? and state='queued'
           and stage not in ('check_extract','resolve_extract') limit 1""",
            (run,),
        ).fetchone()
    )


def next_reservation(db, run, spec):
    """Match the scheduler's first pending file. A local or Codex step costs no API credit."""
    row = db.execute(
        "select stage from batch_files where run=? and state='queued' order by id limit 1", (run,)
    ).fetchone()
    role = spec["roles"].get(models.ROLES.get(row[0])) if row else None
    return models.reserve(role["model"]) if role and role["provider"] == "responses" else 0


# Only count unresolved agenda items adjudicated in this file's own batch.
# Joining by source alone would attribute a later ruling to an earlier draft.
UNRESOLVED = """(select count(*) from verdicts v where v.key=f.key and v.phase='item'
    and v.result='unable_to_judge' and exists(
        select 1 from batch_steps s where s.file=f.id and s.token=v.token))"""


def snapshot(db, scope=None):
    selector = " where b.id=?" if scope else ""
    args = [scope] if scope else []
    batches = {
        r["id"]: {
            **dict(r),
            "spec": json.loads(r["spec"]),
            "runs": [],
            "used": 0,
            "reserved": 0,
            "calls": 0,
            "input": 0,
            "output": 0,
        }
        for r in db.execute("select b.* from batches b" + selector + " order by b.id desc", args)
    }
    runs = {}
    for r in db.execute(
        f"""select r.*,count(*) total,sum(f.state='done') done,sum(f.state='attention') attention,
            sum({UNRESOLVED}) unresolved, sum(f.state='done' and f.stage='context') supporting,
            sum(f.state='failed') failed,sum(f.state='stopped') stopped,sum(f.outcomes) outcomes,
            max(case when f.state='running' then d.title end) current,
            max(case when f.state='running' then f.stage end) task
        from batches b join batch_runs r on b.id=r.batch join batch_files f on f.run=r.id join docs d using(key)"""
        + selector
        + " group by r.id order by r.id desc",
        args,
    ):
        row = dict(r)
        if r["state"] == "paused":
            row["nextReserve"] = next_reservation(db, r["id"], batches[r["batch"]]["spec"])
            row["pendingApi"] = pending_api(db, r["id"])
        runs[r["id"]] = row
        batches[r["batch"]]["runs"].append(row)
    for r in db.execute(
        """select r.batch,r.id,count(*) steps,sum(s.input) inp,sum(s.output) outp,
         sum(s.provider!='local' and s.state not in ('skipped','supervised')) calls,
         sum(case when s.input is null then s.charge else 0 end) reserved,
         sum(case when s.input is not null then s.charge else 0 end) used
         from batches b join batch_runs r on r.batch=b.id join batch_files f on f.run=r.id
         join batch_steps s on s.file=f.id"""
        + selector
        + " group by r.id",
        args,
    ):
        row = runs[r["id"]]
        row.update(steps=r["steps"], input=r["inp"] or 0, output=r["outp"] or 0, calls=r["calls"] or 0)
        for k in ("used", "reserved", "calls", "input", "output"):
            batches[r["batch"]][k] += (r[k] if k in ("used", "reserved") else row[k]) or 0
    count = db.execute("select value from meta where name='batch_workers'").fetchone()
    return {
        "batches": list(batches.values()),
        "workers": int(count[0]) if count else 2,
        "checked": now(),
    }


def details(db, q):
    batch = int(q["batch"])
    run = int(q.get("run") or 0)
    terms = "r.batch=?"
    params = [batch]
    if run:
        terms += " and r.id=?"
        params.append(run)
    base = " from batch_runs r join batch_files f on f.run=r.id join docs d using(key)"
    activity = q.get("tab") == "activity"
    decisions = q.get("tab") == "decisions"
    if decisions:
        # Only show decisions admitted by this batch. A later follow-up batch
        # must never make an earlier draft appear to have produced a decision.
        base += " join records o on o.key=f.key"
        terms += " and f.outcomes>0 and f.state='done' and d.active and d.stage='done'"
        cols = (
            "o.id,o.position,o.code,o.title label,json_extract(o.data,'$.summary') body,o.day,f.updated"
        )
        order = "f.updated desc,f.id desc,o.position"
    elif activity:
        base += " join batch_steps s on s.file=f.id"
        cols = "s.id,s.stage,s.started,s.ended,s.provider,s.model,s.effort,s.state,s.note,s.input,s.output,s.charge,s.receipt"
        order = "s.id desc"
    else:
        cols = f"""f.id,f.state,f.note,f.outcomes,f.initial,f.stage,d.stage current,d.path,d.format,d.physical,d.indexed,
        {UNRESOLVED} unresolved,
        (select count(*) from issues where key=d.key and closed is null) gaps,
        d.manifest is not null prepared,
        exists(select 1 from batch_steps s where s.file=f.id and s.token is not null and s.ended is not null) passes,
        (select i.note from issues i where i.key=d.key and i.closed is null and i.blocking
         order by i.id desc limit 1) blocker,
        f.state='failed' and r.state in ('failed','paused') and exists(
            select 1 from batch_steps s join jobs j using(token)
            where s.file=f.id and s.state='failed' and j.state='open') recheck"""
        order = "case when f.state in ('done','failed','attention') then 0 when f.state='running' then 1 else 2 end, f.updated desc,f.id"
        if q.get("filter") == "outcomes":
            terms += " and f.outcomes>0"
        elif q.get("filter") == "gaps":
            terms += " and exists(select 1 from issues i where i.key=d.key and i.closed is null)"
        elif q.get("filter"):
            terms += " and f.state=?"
            params.append(q["filter"])
    if q.get("search"):
        extra = "||' '||o.search||' '||o.title||' '||o.id" if decisions else ""
        terms += " and instr(lower(d.title||' '||d.doc||' '||r.city" + extra + "),lower(?))>0"
        params.append(q["search"].strip())
    base += " where " + terms
    offset = max(0, int(q.get("offset", 0)))
    rows = db.execute(
        "select r.city,d.key,d.doc,d.title,"
        + cols
        + base
        + " order by "
        + order
        + " limit 30 offset ?",
        [*params, offset],
    )
    return {
        "rows": [dict(r) for r in rows],
        "total": db.execute("select count(*)" + base, params).fetchone()[0],
        "offset": offset,
    }


def parse_saved(db, d, packet, raw):
    stage = packet["task"]
    response = models.parse_answer(
        raw,
        packet["token"],
        0 if stage == "extract" else d["physical"],
        english=pipeline.english(db, d) if stage.endswith("extract") else None,
        strict_evidence=bool(packet.get("evidence_review")),
        compact="passages" in packet,
        disputes=packet.get("disagreements"),
    )
    if "passages" in packet:
        en = pipeline.english(db, d)
        return pipeline.bind_submission(json.loads(response), packet, en, pipeline.reviewed_date(db, d, en)["value"], raw)
    return response


def readings(db, file, work=WORK):
    """Operator view only. Never return claim tokens or include these rows in model inputs."""
    rows = []
    for row in db.execute(
        """select s.stage,s.provider,s.model,s.effort,s.note,j.state,j.first,j.response,j.token
        from batch_steps s join jobs j on j.token=s.token
        where s.file=? and s.ended is not null order by s.id""",
        (file,),
    ):
        result = {k: row[k] for k in ("stage", "provider", "model", "effort", "note", "state", "first")}
        if row["response"]:
            reply = json.loads(row["response"])
            result.update(data=reply["data"], checks=reply.get("page_checks", []))
        else:
            # Keep a rejected provider response visibly separate from saved judgments.
            path = work / "packets" / row["token"] / "provider.txt"
            if path.is_file():
                with path.open() as raw:
                    result["unaccepted"] = raw.read(10000)
        rows.append(result)
    return {"rows": rows}


def source_text(db, key, page, work=WORK):
    doc = get(db, key, False)
    n = integer(page, 1, doc["physical"] or 1)
    require(doc["manifest"], "No prepared pages yet.")
    directory = work / "pages" / doc["sha"]
    data = models.manifest(doc, work, False)
    raw = (directory / f"page-{n}.txt").read_bytes()
    require(sha(raw) == data["pages"][n - 1]["text_sha"], "Page text changed.")
    tr = db.execute(
        "select english,digest from readings where key=? and page=?", (doc["key"], n)
    ).fetchone()
    if tr:
        require(sha(tr[0].encode()) == tr[1], "English text changed.")
    return {
        "title": doc["title"],
        "pages": doc["physical"],
        "page": n,
        "native": raw.decode(),
        "english": tr[0] if tr else None,
    }


def adjust(db, run, state, note=""):
    db.execute(
        "update batch_runs set state=?,note=?,updated=? where id=?", (state, note, time.time(), run)
    )
    if state == "stopped":
        db.execute(
            "update batch_files set state='stopped',updated=? where run=? and state='queued'",
            (time.time(), run),
        )


def finish_run(db, run, note=""):
    state = db.execute("select state from batch_runs where id=?", (run,)).fetchone()[0]
    pending = db.execute("select 1 from batch_files where run=? and state='queued'", (run,)).fetchone()
    if state == "stopping":
        adjust(db, run, "stopped", "Stopped after the current step.")
    elif not pending:
        states = {
            r[0] for r in db.execute("select distinct state from batch_files where run=?", (run,))
        }
        final = "failed" if "failed" in states else "review" if "attention" in states else "finished"
        adjust(db, run, final, note if final != "finished" else "")
    elif state == "pausing":
        adjust(db, run, "paused", note or "Paused at a safe checkpoint.")
    else:
        adjust(db, run, "queued")


def settle(doc, s):
    stage = doc["stage"]
    if not doc["active"]:
        return "attention", "Source retired. Check the new version."
    if stage == "hold":
        return "attention", "Held for evidence review. See issues."
    if s["maxPages"] and (doc["physical"] or 0) > s["maxPages"]:
        return "attention", "Rendered pages exceed the limit. Kept for a larger assignment."
    if stage in ("done", "context"):
        return "done", STAGES[stage]
    if s["mode"] == "prepare":
        return "done", "Pages ready for translation."
    if stage == "compare":
        return "attention", "Compare the candidate editions against the originals."
    if stage not in TASKS[s["mode"]]:
        return "done", "Reached the selected boundary. Next step · " + STAGES[stage]
    return "queued", ""


class Manager:
    """One short transaction per transition. Conversion and inference run outside SQLite locks."""

    def __init__(self, work=WORK, invoke=models.invoke):
        self.work = work
        self.invoke = invoke
        self.keys = {}
        self.catalog = {}
        self.wake = Event()
        self.lock = Lock()
        self.closing = False

    def recover(self, db):
        # Recover only our own interrupted steps. Never resubmit a paid operation.
        with db:
            db.execute("begin immediate")
            for r in db.execute(
                "select * from batch_runs where state in ('queued','running','pausing','stopping')"
            ).fetchall():
                run = r["id"]
                for f in db.execute(
                    "select * from batch_files where run=? and state='running'", (run,)
                ).fetchall():
                    d = get(db, f["key"], False)
                    step = db.execute(
                        "select * from batch_steps where file=? order by id desc limit 1", (f["id"],)
                    ).fetchone()
                    job = db.execute(
                        "select state from jobs where token=?", (step["token"],)
                    ).fetchone()
                    if job and job[0] == "accepted" or f["stage"] == "inbox" and d["stage"] == "read":
                        spec = json.loads(
                            db.execute("select spec from batches where id=?", (r["batch"],)).fetchone()[
                                0
                            ]
                        )
                        state, note = settle(d, spec)
                        message = "Recovered the committed step."
                        outcome = "done"
                    else:
                        state = "attention" if step["provider"] != "local" else "queued"
                        message = note = (
                            "Interrupted. Inspect the original assignment and any usage before retrying."
                        )
                        outcome = "interrupted"
                    count = db.execute(
                        "select count(*) from records where key=?", (d["key"],)
                    ).fetchone()[0]
                    db.execute(
                        "update batch_steps set state=?,ended=?,note=? where id=?",
                        (outcome, time.time(), message, step["id"]),
                    )
                    db.execute(
                        "update batch_files set state=?,stage=?,cursor=?,note=?,outcomes=?,updated=? where id=?",
                        (state, d["stage"], d["cursor"], note, count, time.time(), f["id"]),
                    )
                if r["state"] != "stopping":
                    adjust(db, run, "pausing")
                finish_run(db, run, "Server restarted. Inspect progress before resuming.")

    def start(self, db, body):
        require(body.get("confirmed") is True, "Confirm the reviewed scope first.")
        if scope := single_source(db):
            require(not scope["paths"].get("research"), "Use the supervised whole-document dispatcher")
            pipeline.current(db, get(db, scope["key"]))
        s = validate(db, body["spec"], self.catalog)
        if s["service"] != "local":
            require(body.get("authorizeModels") is True, "Authorize the selected model calls.")
        if s["service"] == "responses":
            require(body.get("authorizeAPI") is True, "Authorize API usage for this batch.")
            key = models.project_key(body)
            require(
                s["budget"]
                >= max(
                    models.reserve(r["model"])
                    for r in s["roles"].values()
                    if r["provider"] == "responses"
                ),
                "Raise the batch limit to cover one call.",
            )
        with self.lock, db:
            db.execute("begin immediate")
            groups, preview = selection(db, s)
            require(
                body.get("fingerprint") == preview["fingerprint"],
                "Scope or source state changed. Preview again.",
            )
            require(preview["total"], "No eligible work. Adjust the scope.")
            bid = db.execute(
                "insert into batches(started,spec,budget) values(?,?,?)", (now(), dump(s), s["budget"])
            ).lastrowid
            for city, rows in groups.items():
                if not rows:
                    continue
                run = db.execute(
                    "insert into batch_runs(batch,city,state,updated) values(?,?,'queued',?)",
                    (bid, city, time.time()),
                ).lastrowid
                db.executemany(
                    """insert into batch_files(run,key,initial,stage,cursor,state,updated)
                     values(?,?,?,?,?,'queued',?)""",
                    [(run, d["key"], d["stage"], d["stage"], d["cursor"], time.time()) for d in rows],
                )
            if s["service"] == "responses":
                self.keys[bid] = key
        self.wake.set()
        return {"batch": bid, "documents": preview["total"]}

    def control(self, db, body):
        action = body["action"]
        with self.lock, db:
            db.execute("begin immediate")
            if action == "workers":
                db.execute(
                    "insert or replace into meta values('batch_workers',?)",
                    (str(integer(body["workers"], 1, 8)),),
                )
            else:
                bid = body.get("batch")
                run = body.get("run")
                if action != "pause_all":
                    b = db.execute("select * from batches where id=?", (bid,)).fetchone()
                    require(b, "Unknown batch")
                    spec = json.loads(b["spec"])
                if action == "budget":
                    require(spec["service"] == "responses", "This batch does not use API credits.")
                    budget = integer(body["budget"], 10000, MAX_COST)
                    require(budget >= charged(db, bid), "Limit below current usage and reservations.")
                    db.execute("update batches set budget=? where id=?", (budget, bid))
                else:
                    require(action in {"pause", "resume", "stop", "pause_all"}, "Unknown batch action.")
                    if action == "stop":
                        require(body.get("confirmed") is True, "Confirm stop first.")
                    rows = db.execute(
                        "select * from batch_runs"
                        if action == "pause_all"
                        else "select * from batch_runs where batch=? and (? is null or id=?)",
                        () if action == "pause_all" else (bid, run, run),
                    ).fetchall()
                    replace_key = False
                    if action == "resume" and spec["service"] == "responses":
                        replace_key = bid not in self.keys and any(
                            r["state"] == "paused" and pending_api(db, r["id"]) for r in rows
                        )
                        costs = [
                            next_reservation(db, r["id"], spec) for r in rows if r["state"] == "paused"
                        ]
                        if costs and min(costs) > 0:
                            minimum = charged(db, bid) + min(costs)
                            require(
                                b["budget"] >= minimum,
                                f"Insufficient remaining budget. The next call requires a batch limit"
                                f" of at least ${(minimum + 9999) // 10000 / 100:.2f} at current usage.",
                            )
                    if replace_key:
                        require(body.get("authorizeAPI") is True, "Confirm the API key for this batch.")
                        key = models.project_key(body)
                    changed = 0
                    for r in rows:
                        state = r["state"]
                        if action in ("pause", "pause_all") and state in ("running", "queued"):
                            adjust(
                                db,
                                r["id"],
                                "pausing" if state == "running" else "paused",
                                "Paused by operator.",
                            )
                        elif action == "resume" and state == "paused":
                            adjust(db, r["id"], "queued")
                        elif action == "stop" and state in ("queued", "running", "pausing", "paused"):
                            adjust(
                                db,
                                r["id"],
                                "stopping" if state in ("running", "pausing") else "stopped",
                                "Stopped by operator.",
                            )
                        else:
                            continue
                        changed += 1
                    # Pause all also covers Hebrew candidates outside batch_runs.
                    require(changed or action == "pause_all", "No matching runs can take this action. Refresh the batch.")
                    if replace_key:
                        self.keys[bid] = key
                if bid:
                    self.forget_if_closed(db, bid)
        self.wake.set()
        return {"ok": True}

    def forget_if_closed(self, db, bid):
        if not db.execute(
            "select 1 from batch_runs where batch=? and state in ('queued','running','paused','pausing','stopping')",
            (bid,),
        ).fetchone():
            self.keys.pop(bid, None)

    def next_step(self, db):
        with self.lock, db:
            db.execute("begin immediate")
            slots = db.execute("select value from meta where name='batch_workers'").fetchone()
            if db.execute(
                "select count(*) from batch_runs where state in ('running','pausing','stopping')"
            ).fetchone()[0] >= (int(slots[0]) if slots else 2):
                return None
            rows = db.execute("""select r.id run,r.batch,b.spec,b.budget from batch_runs r join batches b on b.id=r.batch
                       where r.state='queued' order by r.updated,r.id""").fetchall()
            for r in rows:
                run = r["run"]
                bid = r["batch"]
                f = db.execute(
                    "select * from batch_files where run=? and state='queued' order by id limit 1",
                    (run,),
                ).fetchone()
                if not f:
                    finish_run(db, run)
                    continue
                s = json.loads(r["spec"])
                role = (
                    {"provider": "local", "model": "", "effort": ""}
                    if f["stage"] == "inbox"
                    else s["roles"][models.ROLES[f["stage"]]]
                )
                provider = role["provider"]
                cost = 0
                if provider == "responses":
                    cost = models.reserve(role["model"])
                    if bid not in self.keys or charged(db, bid) + cost > r["budget"]:
                        # A simultaneous request can return its unused allowance.
                        # Wait for that receipt before pausing the rest of the cities.
                        if (
                            bid in self.keys
                            and db.execute(
                                """select 1 from batch_steps s
                            join batch_files f on f.id=s.file join batch_runs r on r.id=f.run
                            where r.batch=? and s.state='running' and s.provider='responses'
                            and s.input is null""",
                                (bid,),
                            ).fetchone()
                        ):
                            continue
                        adjust(
                            db,
                            run,
                            "paused",
                            "Confirm API access to resume."
                            if bid not in self.keys
                            else f"Insufficient budget. The next call reserves ${cost / 1e6:.6f}.",
                        )
                        continue
                step = db.execute(
                    """insert into batch_steps(file,stage,started,provider,model,effort,state,charge)
                     values(?,?,?,?,?,?,'running',?)""",
                    (f["id"], f["stage"], time.time(), provider, role["model"], role["effort"], cost),
                ).lastrowid
                db.execute(
                    "update batch_files set state='running',updated=? where id=?",
                    (time.time(), f["id"]),
                )
                adjust(db, run, "running")
                return {"step": step, "spec": s, "role": role, "batch": bid, "file": dict(f)}
        return None

    def perform(self, db, work):
        f = work["file"]
        run = f["run"]
        sid = work["step"]
        stage = f["stage"]
        role = work["role"]
        provider = role["provider"]
        key = f["key"]
        spec = work["spec"]
        called = False
        received = False
        task = None
        status = "done"

        def usage(i, o, receipt):
            require(
                type(i) is int and type(o) is int and min(i, o) >= 0,
                "Invalid usage. Check the provider receipt.",
            )
            with db:
                db.execute(
                    "update batch_steps set input=?,output=?,charge=?,receipt=? where id=?",
                    (
                        i,
                        o,
                        models.price(role["model"], i, o) if provider == "responses" else 0,
                        dump(receipt),
                        sid,
                    ),
                )

        try:
            d = get(db, key, False)
            if not d["active"] or (stage, f["cursor"]) != (d["stage"], d["cursor"]):
                raise AssignmentChanged(
                    "Source or workflow changed since preview. Recheck this source."
                )
            if spec.get("gap"):
                claim = db.execute(
                    "select json_extract(details,?) from aliases where key=? and doc=?",
                    ("$.coverage." + spec["gap"], key, d["doc"]),
                ).fetchone()
                if not claim or not claim[0] or not in_year_range(spec, json.loads(claim[0])["years"]):
                    raise AssignmentChanged(
                        "Collection Desk coverage changed. Preview this document again."
                    )
            if not pipeline.available(db, stage, key, run_id=run):
                raise AssignmentChanged("A blocking note or other assignment prevents this step.")
            if stage == "inbox":
                pipeline.prepare(db, key, self.work, run_id=run)
            else:
                models.check_size(d, stage, self.work)
                task = pipeline.claim(
                    db,
                    f"batch-{work['batch']}-{stage}",
                    stage=stage,
                    doc=key,
                    work=self.work,
                    run_id=run,
                )
                require(task.get("token"), "No claim available.")
                with db:
                    db.execute("update batch_steps set token=? where id=?", (task["token"], sid))
                packet_path = Path(task["request"])
                packet = json.loads(
                    db.execute("select packet from jobs where token=?", (task["token"],)).fetchone()[0]
                )
                data = models.inputs(d, packet, packet_path.parent, self.work)
                if single_source(db):
                    require(provider == "codex", "Only signed-in register calls are allowed")
                    pipeline.current(db, d)
                # The worker is read-only. Save usage, raw response and the bound
                # submission separately. Never expose a previous answer to a blind check.
                called = True
                def check_retry():
                    require(db.execute("select 1 from batch_runs where id=? and state='running'", (run,)).fetchone()
                            and work["batch"] in self.keys, "Batch stopped before API retry.")
                with models.api_retry.guard(check_retry):
                    raw = self.invoke(
                        role, self.keys.get(work["batch"]) if provider == "responses" else None, data, usage
                    )
                received = True
                (packet_path.parent / "provider.txt").write_text(raw)
                reply = parse_saved(db, d, packet, raw)
                (packet_path.parent / "reply.json").write_text(reply)
                pipeline.submit(db, task["token"], reply, self.work)
            d = get(db, key, False)
            state, note = settle(d, spec)
            message = note or "Next · " + STAGES[d["stage"]]
        except pipeline.BlankConversion as exc:
            state, status = "attention", "supervised"
            message = note = str(exc)
        except models.InvalidRequest as exc:
            # A definite input rejection has no outstanding call. Leave ambiguous
            # failures (e.g. a dropped connection) reserved for reconciliation.
            called = False
            state = status = "failed"
            message = note = str(exc)
        except (AssignmentChanged, models.ManualReview) as e:
            state, status = (
                "attention",
                "supervised" if isinstance(e, models.ManualReview) else "skipped",
            )
            message = note = str(e)
        except Exception as exc:
            # Provider/renderer exceptions must not strand a run. Avoid copying
            # unknown exception details (including possible credentials) into history.
            state, status = "failed", "failed"
            message = note = (
                str(exc)[:350]
                if isinstance(exc, (ValueError, OSError))
                else "Invalid response or state. Inspect the assignment before retrying."
            )
            if isinstance(exc, AssertionError):
                raise
            if work["batch"] in self.keys:
                message = note = message.replace(self.keys[work["batch"]], "[redacted]")
            if received:
                message = note = "Review saved reply before retrying. " + message
        if task and task.get("token") and not received:
            job = db.execute("select state from jobs where token=?", (task["token"],)).fetchone()
            if job and job[0] == "open":
                pipeline.release(db, task["token"], message)
        with self.lock, db:
            db.execute("begin immediate")
            d = get(db, key, False)
            count = (
                db.execute("select count(*) from records where key=?", (key,)).fetchone()[0]
                if status == "done" and d["stage"] == "done"
                else 0
            )
            db.execute(
                """update batch_steps set ended=?,state=?,note=?,charge=case when ? then charge else 0 end where id=?""",
                (time.time(), status, message, called, sid),
            )
            db.execute(
                "update batch_files set state=?,stage=?,cursor=?,updated=?,note=?,outcomes=? where id=?",
                (state, d["stage"], d["cursor"], time.time(), note, count, f["id"]),
            )
            if status == "failed" and provider != "local":
                db.execute(
                    """update batch_runs set state=case when state='running' then 'pausing' else 'paused' end,
                       note='Model step failed. Inspect activity before resuming.' where batch=? and state in ('running','queued')""",
                    (work["batch"],),
                )
            finish_run(db, run, note)
            self.forget_if_closed(db, work["batch"])

    def loop(self):
        while not self.closing:
            self.wake.wait()
            self.wake.clear()
            try:
                with connect(self.work) as db:
                    while not self.closing and (step := self.next_step(db)):
                        Thread(target=self.one, args=(step,), daemon=True).start()
            except sqlite3.OperationalError:
                logging.exception("Batch scheduler could not read the queue")
                self.wake.wait(5)
                self.wake.set()

    def one(self, step):
        try:
            with connect(self.work) as db:
                self.perform(db, step)
        except Exception:
            # Preserve a possible provider submission even if finalization failed.
            # The original assignment remains available for inspection.
            logging.error("Failed to finalize batch step %s", step["step"])
            with self.lock, connect(self.work) as db, db:
                db.execute("begin immediate")
                note = "Unexpected interruption. Check the assignment, receipts and document before continuing."
                t = time.time()
                changed = db.execute(
                    "update batch_steps set state='interrupted',ended=?,note=? where id=? and state='running'",
                    (t, note, step["step"]),
                ).rowcount
                if changed:
                    db.execute(
                        "update batch_files set state='attention',updated=?,note=? where id=?",
                        (t, note, step["file"]["id"]),
                    )
                    db.execute(
                        """update batch_runs set state=case when state='running' then 'pausing' else 'paused' end,
                         note=? where batch=? and state in ('running','queued')""",
                        (note, step["batch"]),
                    )
                    finish_run(db, step["file"]["run"], note)
                    self.forget_if_closed(db, step["batch"])
        finally:
            self.wake.set()

    def recheck(self, db, file):
        """Retry local parsing only. Keep the original failure and its usage intact."""
        with self.lock:
            row = db.execute(
                """select j.token,j.key,j.packet,f.run,b.spec from batch_files f
                   join batch_runs r on r.id=f.run join batches b on b.id=r.batch
                   join batch_steps s on s.file=f.id join jobs j using(token)
                   where f.id=? and f.state='failed' and s.state='failed' and j.state='open'
                   and j.key=f.key and j.stage=f.stage and r.state in ('failed','paused')""",
                (file,),
            ).fetchone()
            require(row, "This file has no failed open assignment to recheck.")
            d = get(db, row["key"])
            folder = self.work / "packets" / row["token"]
            require((folder / "provider.txt").is_file(), "No saved provider reply for this step.")
            raw = (folder / "provider.txt").read_text()
            reply = parse_saved(db, d, json.loads(row["packet"]), raw)
            if "passages" in json.loads(row["packet"]):
                path = folder / "reply.json"
                if not path.exists():
                    path.write_text(reply)

            def reconcile(doc):
                state, note = settle(doc, json.loads(row["spec"]))
                note = "Saved reply accepted. " + (note or "Next step · " + STAGES[doc["stage"]])
                run = row["run"]
                current = db.execute("select state from batch_runs where id=?", (run,)).fetchone()
                require(current[0] in ("failed", "paused"), "Run changed. Refresh before rechecking.")
                db.execute(
                    """update batch_files set state=?,stage=?,cursor=?,updated=?,note=?,
                       outcomes=(select count(*) from records where key=?) where id=?""",
                    (state, doc["stage"], doc["cursor"], time.time(), note, doc["key"], file),
                )
                if db.execute(
                    "select 1 from batch_files where run=? and state='queued'", (run,)
                ).fetchone():
                    adjust(db, run, "paused", "Saved reply accepted. Resume to continue.")
                else:
                    finish_run(db, run, note)

            return pipeline.submit(db, row["token"], reply, self.work, on_accept=reconcile)

    def post(self, db, action, body):
        if action == "batch-recheck":
            return self.recheck(db, integer(body["file"], 1, 2**63 - 1))
        if action == "batch-models":
            if scope := single_source(db):
                require(body.get("service") != "responses", "Isolated register uses signed-in Codex only")
                pipeline.current(db, get(db, scope["key"]))
            if body.get("service") == "responses":
                return {"models": models.api_models(models.project_key(body))}
            catalog = models.codex_models()
            for v in catalog.values():
                v["efforts"] = [e for e in v["efforts"] if e not in ("persistent", "ultra")]
            self.catalog = {m: v for m, v in catalog.items() if v["efforts"]}
            require(self.catalog, "No compatible models found. Check the Codex sign-in and retry.")
            return {"models": self.catalog}
        if action == "batch-preview":
            spec = validate(db, body["spec"], self.catalog)
            return selection(db, spec)[1]
        if action == "batch-start":
            return self.start(db, body)
        if action == "batch-control":
            return self.control(db, body)
        raise ValueError("Unknown batch operation.")


def charged(db, bid):
    return db.execute(
        """select coalesce(sum(s.charge),0) from batch_steps s join batch_files f on f.id=s.file
                      join batch_runs r on f.run=r.id where r.batch=?""",
        (bid,),
    ).fetchone()[0]
