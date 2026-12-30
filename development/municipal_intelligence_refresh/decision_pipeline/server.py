"""Loopback-only web UI. Reading the queue never triggers a conversion or model call."""

import argparse
from datetime import datetime
import fcntl
import json
import mimetypes
import re
import secrets
import shlex
import sqlite3
import subprocess
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from urllib.parse import parse_qs, urlsplit

import automation
import batches
import decision_models
import hebrew_runs
import hebrew_results
from pipeline import DISPLAY_STAGE, TASKS, current, leads, overview, prepare, search
from render import manifest
from store import (
    CORPUS,
    HERE,
    STAGES,
    TYPES,
    WORK,
    connect,
    fingerprint,
    get,
    issue,
    require,
    resolve_note,
    sha,
    sync,
)

GROUPS = {
    "Incoming": ["inbox"],
    "Translation": ["read"],
    "Extraction": ["extract"],
    "Review": ["check_read", "check_extract", "resolve_read", "resolve_extract", "compare"],
    "On hold": ["hold"],
    "Reviewed": ["done", "context"],
    "Discovery": ["screened"],
}
NOTES = [
    "Evidence gap",
    "Reference",
    "Translation",
    "Pagination",
    "Edition",
    "Amount",
    "Vote",
    "Classification",
    "Privacy",
    "Note",
]
sync_lock = Lock()
preview_lock = Lock()
watch = {"error": "", "interval": 300}
COUNT = 25
manager = batches.Manager()
candidates = hebrew_runs.Manager()
automatic = automation.Automation(candidates)
COLLECTION = HERE.parents[2] / "municipal_data/collection/state/collection.sqlite3"


def refresh(force=False, *, collection_authorities=False):
    with sync_lock, connect() as db:
        s = automation.settings(db)
        watch["interval"] = s["interval"]
        last = db.execute("select fingerprint from syncs order by seq desc limit 1").fetchone()
        if not force and not s["interval"] and last:
            return None
        registry = fingerprint(COLLECTION) if s["expand"] else None
        changed = (force or not last or last[0] != fingerprint(CORPUS)
                   or registry != watch.get("registry") or collection_authorities)
        diff = sync(db, collection_authorities=s["expand"] or collection_authorities) if changed else None
        watch.update(error="", checked=time.time(), registry=registry)
        return diff


def watch_catalogue():
    while True:
        automatic.wake.clear()
        interval = watch["interval"]
        try:
            if interval and time.time() >= watch.get("checked", 0) + interval:
                refresh()
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError) as e:
            watch.update(error=str(e), checked=time.time())
            print("Sync failed", e, flush=True)
        if automatic.api and not watch["error"]:
            try:
                with sync_lock, connect() as db:
                    automatic.dispatch(db, datetime.now())
            except Exception as exc:
                automatic.suspend("Automatic processing paused. Check Results and confirm again.")
                print("Automation paused", type(exc).__name__, flush=True)
        delay = max(1, watch.get("checked", 0) + watch["interval"] - time.time()) if watch["interval"] else None
        if automatic.api:
            delay = min(delay or 60, 5 if candidates.worker and candidates.worker.is_alive() else 30)
        automatic.wake.wait(delay)


def info(db):
    base = overview(db)
    for job in base["open_jobs"]:
        job.pop("token")
    return dict(
        **base,
        stages_map=STAGES,
        targets=batches.TARGETS,
        groups=GROUPS,
        watch={k: v for k, v in watch.items() if k != "registry"},
        automation=automatic.status(db),
        note_choices=NOTES,
        cities=json.loads(db.execute("select value from meta where name='cities'").fetchone()[0]),
        collectionScope=bool(db.execute("select 1 from meta where name='collection_authorities'").fetchone()),
        codes=list(TYPES["types"]),
        bands=dict(db.execute("select band,count(*) from docs where active group by band")),
        categories=[r[0] for r in db.execute("select distinct category from issues order by category")],
        fresh=db.execute(
            "select count(*) from records join docs d using(key) where d.active and d.stage='done' and d.rules!='revision-29'"
        ).fetchone()[0],
    )


def listing(db, q):
    view = q.get("view", "queue")
    require(view in ("queue", "issues", "decisions"), "Choose a view")
    offset = max(0, int(q.get("offset", "0")))
    args = []
    filters = []

    def where(sql, *values):
        filters.append(sql)
        args.extend(values)

    if q.get("city"):
        where("d.city=?", q["city"])
    term = q.get("q", "").strip().lower()
    require(len(term) <= 170, "Search is too long")
    join = "docs d"
    cols = """d.key,d.doc,d.city,d.title,d.band,d.format,d.indexed,d.physical,d.stage,d.kind,
      d.rules='revision-29' legacy,d.active,d.text_pages,
      (select count(*) from issues where key=d.key and closed is null) gaps,
      (select count(*) from issues where key=d.key and closed is null and blocking=1) blocked"""
    text = ["d.doc", "d.title", "d.key"]
    if view == "issues":
        join = "issues i left join docs d using(key)"
        cols += ",i.id,i.category,i.note,i.page,i.item,i.target,i.origin,i.opened,i.closed,i.blocking,i.resolution"
        if q.get("category"):
            where("i.category=?", q["category"])
        if q.get("status") == "closed":
            where("i.closed is not null")
        elif q.get("status") != "all":
            where("i.closed is null")
        if q.get("status") == "blocked":
            where("i.blocking")
        order = "i.id desc"
        text += ["i.note", "i.item", "i.resolution", "i.category"]
    else:
        where("d.active=1")
        if view == "decisions":
            join = "records r join docs d using(key)"
            cols += ",r.id,r.title label,r.day,r.body,r.code,r.position"
            where("d.stage='done'")
            if q.get("code"):
                where("r.code=?", q["code"])
            if q.get("generation") == "new":
                where("d.rules!='revision-29'")
            if q.get("generation") == "legacy":
                where("d.rules='revision-29'")
            order = "legacy,d.updated desc,r.day desc,r.key,r.position"
            text += ["r.search", "r.id", "r.body", "r.title", "r.day"]
        else:
            if q.get("gap"):
                require(q["gap"] in batches.TARGETS, "Unknown coverage target.")
                join += " join aliases a on d.key=a.key and d.doc=a.doc"
                where("json_extract(a.details,?) is not null", "$.coverage." + q["gap"])
            if q.get("band"):
                where("d.band=?", q["band"])
            if q.get("stage"):
                where(DISPLAY_STAGE + "=?", q["stage"])
            if q.get("group"):
                members = GROUPS[q["group"]]
                where(DISPLAY_STAGE + " in (" + ",".join("?" * len(members)) + ")", *members)
            if q.get("only") == "issues":
                where("exists(select 1 from issues where key=d.key and closed is null)")
            if q.get("only") == "workers":
                where("exists(select 1 from jobs where key=d.key and state='open')")
            if q.get("only") == "images":
                where("coalesce(d.text_pages,0)=0")
            if q.get("only") == "blocked":
                where("exists(select 1 from issues where key=d.key and closed is null and blocking)")
            cols += ", (select actor from jobs where key=d.key and state='open') worker"
            order = """d.updated desc,case d.band when 'new' then 0 when 'priority' then 1
                   when 'linked' then 2 when 'archive' then 3 else 4 end, d.city,d.doc"""
    if term:
        where("(" + " or ".join("instr(lower(" + x + "),?)" for x in text) + ")", *[term] * len(text))
    clause = " from " + join + " where " + (" and ".join(filters) or "1")
    count = db.execute("select count(*)" + clause, args).fetchone()[0]
    rows = db.execute(
        "select " + cols + clause + " order by " + order + " limit ? offset ?", [*args, COUNT, offset]
    )
    return {"rows": [dict(x) for x in rows], "total": count, "offset": offset, "limit": COUNT}


def detail(db, key):
    d = get(db, key, False)
    key = d["key"]

    def rows(sql):
        return [dict(x) for x in db.execute(sql, (key,))]

    d.pop("path")
    alias = db.execute("select details from aliases where key=? and doc=?", (key, d["doc"])).fetchone()
    metadata = json.loads(alias[0]) if alias else {}
    d["archiveRole"] = metadata.get("archive_role")
    d["edition"] = metadata.get("edition")
    d["editionCandidates"] = metadata.get("editionCandidates", [])
    alternate = (d["edition"] or {}).get("alternate")
    # Operator context only after independent source review. Never added to a reading packet.
    if d["stage"] in ("extract", "check_extract", "resolve_extract", "done"):
        d["collectionObservations"] = [
            dict(reason=v["warning"]["reason"], sources=v["sources"])
            for v in metadata.get("collection_observations") or []
            if isinstance(v, dict) and isinstance(v.get("warning"), dict)
            and isinstance(v["warning"].get("reason"), str) and isinstance(v.get("sources"), list)
        ]
    d["coverage"] = [
        dict(kind=k, label=v, **metadata["coverage"][k])
        for k, v in batches.TARGETS.items()
        if k in metadata.get("coverage", {})
    ]
    d["sealed"] = bool(metadata.get("sealed"))
    if d["meeting"]:
        d["meeting"] = json.loads(d["meeting"])
    d["issues"] = rows("select * from issues where key=? order by closed is not null,id desc")
    d["incoming"] = rows(
        "select i.key,d.title,i.note from issues i join docs d using(key) where i.target=? and i.closed is null"
    )
    d["records"] = rows("select id,position,title,code,data from records where key=? order by position")
    for r in d["records"]:
        r["data"] = json.loads(r["data"])
    d["events"] = rows("select at,event,detail from events where key=? order by seq desc limit 50")
    d["outcomes"] = rows("select phase,unit,result,reason from verdicts where key=? order by rowid")
    d["jobs"] = rows("select stage,actor,expires from jobs where key=? and state='open'")
    d["batch"] = rows("""select r.batch,r.state from batch_files f join batch_runs r on r.id=f.run
                         where f.key=? and f.state in ('queued','running')""")
    d["can_prepare"] = (
        d["active"]
        and not alternate
        and not d["sealed"]
        and not d["batch"]
        and d["stage"] in ("inbox", "hold")
        and not any(
            i["blocking"] and not i["closed"] and i["category"] != "Rendering" for i in d["issues"]
        )
    )
    if (
        d["active"]
        and not alternate
        and d["stage"] in TASKS
        and not d["sealed"]
        and not d["batch"]
        and not d["jobs"]
        and not any(i["blocking"] and not i["closed"] for i in d["issues"])
    ):
        d["command"] = shlex.join(
            [
                sys.executable,
                str(HERE / "pipeline.py"),
                "claim",
                "--doc",
                key,
                "--stage",
                d["stage"],
                "--actor",
            ]
        )
    return d


def preview(db, q):
    d = get(db, q["key"])
    require(
        not db.execute(
            "select 1 from aliases where doc=? and json_extract(details,'$.sealed')", (d["doc"],)
        ).fetchone(),
        "Sealed source",
    )
    n = int(q["page"])
    require(1 <= n <= (d["physical"] or d["indexed"] or 1), "Page outside source")
    if d["manifest"]:
        entry = manifest(d)["pages"][n - 1]
        data = (WORK / "pages" / d["sha"] / f"page-{n}.png").read_bytes()
        require(sha(data) == entry["image_sha"], "Image no longer matches manifest")
        return data
    require(d["format"] == "pdf", "Prepare this format first")
    with preview_lock:
        current(db, d)
        return subprocess.run(
            [sys.executable, str(HERE / "render.py"), "--preview", d["path"], str(n), d["sha"]],
            capture_output=True,
            check=True,
            timeout=35,
        ).stdout


def change(db, action, q):
    require(isinstance(q, dict), "Expected an object")
    if action == "automation":
        with sync_lock:
            automatic.save(db, q, CORPUS)
            watch["interval"] = q["interval"]
            if q["interval"] and q["expand"] and watch.get("registry") is None:
                watch["checked"] = 0
        automatic.wake.set()
        return {"ok": True}
    if action == "candidate-control":
        with candidates.lock:
            result = candidates.control(q, resume_budget=lambda job: automatic.resume_budget(db, job))
            if q["action"] in ("pause", "stop") and candidates.jobs[q["id"]].get("automatic"):
                automatic.suspend("Automatic starts paused. Confirm to resume.")
            return result
    if action in ("batch-preview", "batch-start") and q["spec"]["mode"] in hebrew_runs.MODES:
        if action == "batch-preview":
            return hebrew_runs.scope(db, q["spec"])[1]
        return candidates.start(db, q)
    if action == "batch-control" and q.get("action") == "pause_all":
        if automatic.api:
            automatic.suspend("Automatic starts paused. Confirm to resume.")
        candidates.pause_all()
    if action.startswith("batch-"):
        return manager.post(db, action, q)
    if action == "sync":
        try:
            result = refresh(True, collection_authorities=q.get("collectionAuthorities") is True)
        except Exception as exc:
            watch.update(error=str(exc), checked=time.time())
            raise
        automatic.wake.set()
        return result
    if action == "prepare":
        return prepare(db, q["key"])
    if action == "close":
        resolve_note(db, int(q["id"]), q["resolution"])
        return {"ok": True}
    require(action == "issue" and q["category"] in NOTES, "Choose an issue category")
    with db:
        db.execute("begin immediate")
        d = get(db, q["key"])
        target = get(db, q["target"])["key"] if q.get("target") else None
        return {
            "id": issue(
                db,
                d["key"],
                q["category"],
                q["note"],
                target=target,
                origin="manual",
                page=int(q["page"]) if q.get("page") else None,
                item=q.get("item") or None,
                block=q.get("block") is True,
            )
        }


class DesktopLink:
    """Pair a browser once. Never put a key or a Keychain reference in a URL."""

    def __init__(self):
        self.lock = Lock()
        self.pending = None

    def issue(self):
        # security without -g/-w returns metadata only. Always retrieve the
        # password through Collection Desk's own helper by exact account.
        result = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-s",
                decision_models.mac_key._SERVICE.decode(),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        match = re.search(rb'"acct"<blob>="(mac-[A-Za-z0-9_-]{43})"', result.stdout)
        require(result.returncode == 0 and match, "No Collection Desk key found in Mac Keychain.")
        code = secrets.token_urlsafe(32)
        with self.lock:
            self.pending = (code, time.monotonic() + 90, match[1].decode())
        return code

    def redeem(self, code):
        with self.lock:
            require(
                self.pending
                and time.monotonic() < self.pending[1]
                and isinstance(code, str)
                and code.isascii()
                and secrets.compare_digest(self.pending[0], code),
                "Link invalid or expired. Reopen from the desktop launcher.",
            )
            ref = self.pending[2]
            self.pending = None
        return {"tabRef": ref}


desktop_link = DesktopLink()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, content="application/json", status=200):
        # Preserve the intended stage ordering in the interface.
        data = (
            body
            if isinstance(body, bytes)
            else json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", content)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        self.end_headers()
        self.wfile.write(data)

    def handle_route(self):
        host = "127.0.0.1:" + str(self.server.server_port)
        if self.headers.get("Host") != host:
            return self.send({"error": "Use the loopback address"}, status=403)
        u = urlsplit(self.path)
        if self.command == "POST":
            if (
                self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"
            ):
                return self.send({"error": "Local JSON requests only"}, status=403)
            size = int(self.headers["Content-Length"])
            require(0 < size < 100000 and u.path.startswith("/api/"), "Invalid request")
            q = json.loads(self.rfile.read(size))
            if u.path == "/api/link-key":
                grant = desktop_link.redeem(q["code"])
                self.send(grant)
                print("Browser received the Collection Desk Keychain reference.", flush=True)
                return
            with connect() as db:
                return self.send(change(db, u.path[5:], q))
        if u.path in ("/", "/app.js", "/style.css", "/mark.svg", "/batches.js", "/batches.css", "/hebrew.js", "/hebrew.css"):
            file = HERE / "web" / (u.path[1:] or "index.html")
            return self.send(file.read_bytes(), mimetypes.guess_type(file)[0] + "; charset=utf-8")
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        with connect() as db:
            db.execute("begin")
            if u.path == "/api/info":
                return self.send(info(db))
            if u.path == "/api/batch-options":
                return self.send(
                    {
                        "cities": batches.city_info(db),
                        "archive": batches.archive_options(db),
                        "api": {
                            k: {"rates": list(v), "reserve": decision_models.reserve(k)}
                            for k, v in decision_models.RATES.items()
                        },
                        "efforts": decision_models.EFFORTS,
                        "modes": {**batches.MODES, **hebrew_runs.MODES},
                        "candidateServices": hebrew_runs.SERVICES,
                        "workspace": str(WORK / "desk.sqlite3"),
                        "candidateVersion": hebrew_runs.plan.version(),
                    }
                )
            if u.path == "/api/candidate":
                return self.send(hebrew_results.details(candidates, q["id"]))
            if u.path == "/api/candidate-source":
                return self.send(*hebrew_results.original(candidates, q))
            if u.path == "/api/batches":
                state = batches.snapshot(db)
                state["candidates"] = hebrew_results.summaries(candidates)
                for b in state["batches"]:
                    b["needsKey"] = b["spec"]["service"] == "responses" and b["id"] not in manager.keys
                return self.send(state)
            if u.path == "/api/batch-results":
                return self.send(batches.details(db, q))
            if u.path == "/api/batch-text":
                return self.send(batches.source_text(db, q["key"], int(q["page"])))
            if u.path == "/api/batch-passes":
                return self.send(batches.readings(db, int(q["file"])))
            if u.path == "/api/list":
                return self.send(listing(db, q))
            if u.path == "/api/source":
                return self.send(detail(db, q["key"]))
            if u.path == "/api/find":
                return self.send(search(db, q["q"], q["city"], 15))
            if u.path == "/api/leads":
                return self.send(leads(db, q["key"]))
            if u.path == "/api/page":
                return self.send(preview(db, q), "image/png")
        self.send({"error": "Unknown path"}, status=404)

    def do_GET(self):
        try:
            self.handle_route()
        except (ConnectionError, BrokenPipeError):
            pass
        except (
            ValueError,
            TypeError,
            IndexError,
            KeyError,
            sqlite3.Error,
            OSError,
            subprocess.SubprocessError,
        ) as exc:
            self.send({"error": str(exc)}, status=400)

    do_POST = do_GET


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--open", action="store_true")
    p.add_argument(
        "--link-collection-key",
        action="store_true",
        help="Open this browser with the existing Collection Desk Keychain reference",
    )
    p.add_argument("--port", type=int, default=8786)
    args = p.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        WORK.mkdir(parents=True, exist_ok=True)
        # Only one scheduler may recover claims in the same work directory.
        lock = (WORK / "batch.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        refresh()
        with connect() as db:
            manager.recover(db)
        candidates.recover()
        Thread(target=manager.loop, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True)
        Thread(target=watch_catalogue, daemon=True).start()
        if args.link_collection_key:
            try:
                code = desktop_link.issue()
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                print("Keychain link unavailable.", exc, flush=True)
                webbrowser.open(url + "#process")
            else:
                webbrowser.open(url + "#link-key=" + code)
        elif args.open:
            webbrowser.open(url + "#process")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
