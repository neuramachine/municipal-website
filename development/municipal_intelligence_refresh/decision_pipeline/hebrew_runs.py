"""Decision Desk candidate batches. All writes go into the selected Desk work directory."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import secrets
import sqlite3
import sys
import threading
import time

import batches
import editions
import decision_models as models
from store import ROOT, WORK, archive_access, live_access, read_db, require

# server.py also runs as a standalone script.
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
from municipal_data.collection import agent_inputs
from development.municipal_intelligence_refresh.decision_comparison import (
    MODEL, EFFORT, Source, assessment, direct, fingerprint, pipeline, plan,
    responses, runner, evidence,
)

MODES = {"hebrew_api": "Hebrew decisions · API", "hebrew_direct": "Hebrew decisions · Direct Codex",
         "hebrew_pair": "Hebrew decisions · Paired quality & cost"}
SERVICES = {"hebrew_api": "responses", "hebrew_direct": "codex", "hebrew_pair": "responses"}
OPEN = ("queued", "running", "pausing", "stopping")
MINIMUM = plan.PER_REQUEST * 1_000_000
# PyMuPDF documents cannot be shared between handler threads.
source_lock = threading.RLock()


def collection_review(db, row):
    """Use the same live Collection permission as the register, for source review only."""
    meta = json.loads(row["metadata_json"] or "{}")
    sha, city = row["sha256"], row["municipality"]
    require(isinstance(meta, dict) and
            archive_access(meta, row["marker"], sha, row["retrieval_status"]) == "review",
            "Collection Desk has not authorized review of this original.")
    editions.require_primary(city, sha)
    record = meta["collection_evidence"]
    basis, stamp = record["date_basis"], record["date_value"]
    require(live_access(db, sha, city) == {(basis, stamp)} and not db.execute(
        "select 1 from documents where sha256=? and municipality=? and retrieval_status='sealed_not_opened'",
        (sha, city)).fetchone(), "Conflicting or restricted Collection originals. Sync before continuing.")
    # Collection locators select pages only. Neither the claim nor its role goes to a reader.
    refs = (meta["collection_review"].get("sources") or {}).get("date", [])
    pages = {1}
    for ref in refs or []:
        if isinstance(ref, str) and evidence.ADDRESS.fullmatch(ref):
            pages.add(evidence.address(ref)[0])
    return dict(role="meeting" if basis == "meeting" else "document", value=stamp, pages=sorted(pages),
                evidence=record, binding=fingerprint(list(row)))


def source_options(case):
    return {"archive_check": collection_review} if case["source"].get("archive_review") else {}


class WorkerSource(Source):
    # Serialize only native PDF operations. Network waits must not block browsing.
    pdf_lock = source_lock

    def __init__(self, doc, **options):
        with source_lock:
            super().__init__(doc, **options)

    def render(self, page, box):
        with source_lock:
            return super().render(page, box)

    def close(self):
        with source_lock:
            super().close()


def scope(db, raw, *, only_key=None):
    s = batches.validate(db, raw, {}, candidate=SERVICES)
    if "apiFirst" in raw:
        require(s["mode"] == "hebrew_pair" and type(raw["apiFirst"]) is bool, "Invalid candidate order.")
        if raw["apiFirst"]:
            s["apiFirst"] = True
    groups, busy = batches.selection(db, s, candidates=True, only_key=only_key)
    docs, excluded, cities = [], [], []
    windows = 0
    for city, rows in groups.items():
        before = len(docs)
        for row in rows:
            if s["limit"] and len(docs) - before >= s["limit"]:
                break
            basic = dict(doc=row["doc"], title=row["title"], key=row["key"], city=city)
            if row["excluded"]:
                excluded.append(dict(basic, reason=row["excluded"]))
                continue
            require(Path(row["doc"]).name == row["doc"] and row["doc"] not in (".", "..", ""),
                    "Invalid catalogue ID.")
            if row["format"] not in ("pdf", "png", "jpg", "jpeg", "tif", "tiff", "bmp"):
                excluded.append(dict(basic, reason="Original format has no supported physical pages"))
                continue
            try:
                managed = row["archive_access"] == "review"
                options = {"archive_check": collection_review} if managed else {}
                with source_lock, closing(Source(row["doc"], **options)) as src:
                    require(src.info["sha256"] == row["sha"], "Catalogue changed. Sync before starting.")
                    if managed:
                        cities_by_id = json.loads(db.execute("select value from meta where name='cities'").fetchone()[0])
                        require(src.info["municipality"] == cities_by_id[city]
                                and Path(src.info["source"]) == Path(row["path"]).resolve()
                                and src.archive_review["evidence"] == json.loads(row["collection_evidence"]),
                                "Collection approval changed. Sync before starting.")
                    require(not s["maxPages"] or src.pages <= s["maxPages"], "Over page limit")
                    windows += len(evidence.batches(src))
                    docs.append(dict(basic, source=src.info))
            except (ValueError, OSError, RuntimeError) as exc:
                excluded.append(dict(basic, reason=str(exc) if isinstance(exc, ValueError)
                                     else "Original unavailable or unreadable"))
        chosen = docs[before:]
        cities.append(dict(city=city, selected=len(chosen), available=len(rows), busy=city in busy,
                           sample=[dict(doc=d["doc"], title=d["title"], key=d["key"],
                                        physical=d["source"]["pages"]) for d in chosen]))
    manifest = dict(spec=s, documents=docs, version=plan.version(), model=MODEL, effort=EFFORT,
                    tier="Standard", creditStops=dict(plan.CREDIT_STOPS), perRequest=plan.PER_REQUEST)
    total = len(docs)
    reviews = sum("archive_review" in doc["source"] for doc in docs)
    estimate = (windows * 3 + reviews) * responses.reserve(20000, 8000) if s["budget"] else 0
    preview = dict(fingerprint=fingerprint(manifest), total=total, eligible=sum(c["available"] for c in cities),
                   pages=sum(d["source"]["pages"] for d in docs), cities=cities, excluded=excluded,
                   sourceReviews=reviews,
                   creditStops=manifest["creditStops"],
                   estimateNano=estimate, minimum=MINIMUM if s["budget"] else 0)
    if s["mode"] == "hebrew_pair":
        preview["apiFirst"] = s.get("apiFirst", False)
    return manifest, preview


class ProjectAPI(responses.API):
    def __init__(self, key):
        self.key = key  # Never change process environment or send the key to a Codex child.


def authorize(s, body):
    require(body.get("confirmed") is True and body.get("authorizeModels") is True,
            "Confirm the selected documents and evidence transmission.")
    api = None
    if s["service"] == "responses":
        require(body.get("authorizeAPI") is True, "Confirm the API charges and token counting.")
        require(s["budget"] >= MINIMUM, "Insufficient batch limit. Allow at least $1 per request.")
        key = models.project_key(body)
        require(MODEL in {m["id"] for m in models.api_request(key)["data"]},
                "GPT-6.2 Sol is unavailable to this project.")
        api = ProjectAPI(key)
    if s["mode"] != "hebrew_api":
        require(EFFORT in models.codex_models().get(MODEL, {}).get("efforts", []),
                "Sign in to Codex with access to GPT-6.2 Sol Low.")
    return api


def signed_in(*args):
    # Override a user's Priority preference only for this ephemeral thread.
    with models.codex_plan.session(lambda: None, review=True) as (client, cwd):
        models.codex_plan.signed_in(client)
        call = client.call

        def standard(method, params):
            if method == "thread/start":
                params = dict(params, serviceTier="default",
                              config=dict(params["config"], service_tier="default"))
            return call(method, params)

        client.call = standard
        return direct.interact(client, cwd, *args)


class Boundary(responses.api_retry.RetryBoundary):
    """Pause before submission without saving a false pipeline failure."""


def process(src, dbs, api, job, folder, checkpoint):
    spec = job["manifest"]["spec"]
    paired = spec["mode"] == "hebrew_pair"
    doc = src.info["document"]

    class Session(direct.Sessions):
        def ask(self, source, role, instructions, packet, schema):
            checkpoint(role.split(":")[0])
            # Other signed-in turns already retain their packet in the input event.
            if not paired and self.db is dbs["direct"] and schema in direct.findings.READING_SCHEMAS:
                key = (job.get("id"), fingerprint([doc, role]), None)
                agent_inputs.capture(self.db, key, dict(packet, instructions=instructions))
            return super().ask(source, role, instructions, packet, schema)

    class Ledger(runner.MeasuredLedger):
        def send(self, document, role, turn, body):
            checkpoint(role, turn)
            if not paired:
                request = [document, role, turn]
                agent_inputs.capture(self.db, (job.get("id"), fingerprint(request), request), body)
            with responses.api_retry.guard(lambda: checkpoint(role, turn)):
                return super().send(document, role, turn, body)

    # Resuming in another Desk must never increase the approved credit stops.
    sessions = {k: Session(dbs[k], min(limit, job["manifest"]["creditStops"][k]), signed_in)
                for k, limit in plan.CREDIT_STOPS.items()}
    if paired:
        audit = assessment.assess(sessions["evaluation"], src, "reference", {})
        pipeline.save(folder, "reference", audit)
        ref = assessment.reference_view(audit)
    outputs = {}
    arms = ["api"] if api else ["direct"]
    if paired:
        api_first = spec.get("apiFirst") or len(job["finished"]) % 2
        arms = ["api", "direct"] if api_first else ["direct", "api"]
    for arm in arms:
        if paired:
            # A stopped provider must not erase the completed arm or turn absence into zero actions.
            runner.observe(src, ref, outputs, folder)
        if arm == "api":
            ledger = Ledger(dbs["api"], api, plan.PER_REQUEST * responses.USD,
                            job.get("resumeCeiling", spec["budget"] * 1000))
            path = folder.parent / "api" / doc
            final = pipeline.run_document(src, ledger, path)
            initial = load(path / "initial.json")["answer"] if paired else {}
            require(not responses.spending(dbs["api"])["unknown"], "Open API reservation")
        else:
            initial, final = direct.baseline(src, sessions["direct"], folder)
        checkpoint("Saving results")
        outputs[arm] = (initial, final)
    if paired:
        result = runner.evaluate(src, sessions["evaluation"], ref, outputs, folder)
        if result["incomplete"]:
            raise ValueError("Unresolved assessment. Only eligible paired units were scored.")
    return {k: dict(status=v["status"], count=len(v["records"])) for k, (_, v) in outputs.items()}


def load(path):
    return json.loads(path.read_text())


def safe_resume(root):
    with closing(read_db(root / "api/ledger.sqlite3")) as db:
        require(not responses.spending(db)["unknown"], "Unconfirmed API reservation. Do not resubmit.")
        for rid, in db.execute("SELECT rid FROM requests WHERE counted IS NULL"):
            last = responses.count_outcome(db, rid)
            require(last and last["kind"] == "count_paused",
                    "Interrupted token count. Check the ledger before continuing.")
    for arm in ("direct", "evaluation"):
        with closing(read_db(root / arm / "ledger.sqlite3")) as db:
            require(not db.execute("SELECT 1 FROM turns WHERE state!='completed'").fetchone(),
                    "Interrupted Codex turn. Do not resubmit.")


class Manager:
    """One candidate worker, separate from register assignments. No automatic paid restart."""
    def __init__(self, work=WORK):
        self.home = work / "hebrew"
        self.lock = threading.RLock()
        self.jobs = {}
        self.worker = None

    def recover(self):
        for path in self.home.glob("*/job.json"):
            job = load(path)
            require(job["id"] == path.parent.name, "Mismatched candidate folder.")
            self.jobs[path.parent.name] = job
            if job["state"] in OPEN:
                try:
                    job["elapsed"] += max(0, job["updated"] - job["since"])
                    safe_resume(path.parent)
                    state = "stopped" if job["state"] == "stopping" else "paused"
                    self.update(job, state=state, note="Interrupted. Completed calls are retained.")
                except (ValueError, OSError, sqlite3.Error) as exc:
                    self.update(job, state="failed", note=str(exc))

    def update(self, job, **changes):
        with self.lock:
            job.update(changes, updated=time.time())
            pipeline.save(self.home / job["id"], "job", job)

    def start(self, db, body):
        manifest, preview = scope(db, body["spec"])
        require(preview["total"] and body.get("fingerprint") == preview["fingerprint"],
                "Scope or source state changed. Preview again.")
        with self.lock:
            require(not any(j["fingerprint"] == preview["fingerprint"] for j in self.jobs.values()),
                    "This candidate batch already exists. Inspect Results or resume from Work.")
            self.available()
            api = authorize(manifest["spec"], body)
            return self.create(manifest, preview, api)

    def create(self, manifest, preview, api, **metadata):
        """Caller holds the candidate lock and has checked scope and authorization."""
        key = secrets.token_hex(8)
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        with ExitStack() as stack:
            runner.open_ledgers(stack, self.home / key, preview["fingerprint"], True)
        job = dict(**metadata, id=key, manifest=manifest, fingerprint=preview["fingerprint"], started=time.time(),
                   finished=[], elapsed=0, activity=[], note="", stage="Reading document")
        self.jobs[key] = job
        self.launch(job, api)
        return dict(batch=key, documents=preview["total"])

    def available(self):
        require(not self.worker or not self.worker.is_alive(), "A candidate batch is already running.")

    def pause_all(self):
        with self.lock:
            for job in self.jobs.values():
                if job["state"] in ("queued", "running"):
                    self.update(job, state="pausing")

    def control(self, body, *, resume_budget=None):
        with self.lock:
            job = self.jobs.get(body.get("id"))
            require(job and job["state"] in OPEN + ("paused",), "No active candidate batch.")
            action = body["action"]
            if action == "resume":
                require(job["state"] == "paused", "Only paused work can resume.")
                self.available()
                safe_resume(self.home / job["id"])
                require(fingerprint(job["manifest"]) == job["fingerprint"]
                        and job["manifest"]["version"] == plan.version(), "Candidate binding changed.")
                api = authorize(job["manifest"]["spec"], body)
                if job.get("automatic"):
                    require(resume_budget, "Check the automatic spending limit before resuming.")
                    job["resumeCeiling"] = resume_budget(job)
                self.launch(job, api)
            elif action == "pause" and job["state"] in ("running", "queued"):
                self.update(job, state="pausing")
            elif action == "stop":
                require(body.get("confirmed") is True, "Confirm stop first.")
                self.update(job, state="stopped" if job["state"] == "paused" else "stopping")
            else:
                raise ValueError("Invalid candidate action.")
            return {"ok": True}

    def launch(self, job, api):
        self.update(job, state="queued", since=time.time(), note="")
        self.worker = threading.Thread(target=self.run, args=(job, api), daemon=True)
        self.worker.start()

    def run(self, job, api):
        root = self.home / job["id"]
        manifest = job["manifest"]
        state, note = "failed", ""
        doc = job.get("current")

        def checkpoint(role, turn=0):
            stage = {"source_review": "Hebrew source review", "background_review": "Checking for recorded proceedings",
                     "revision_review": "Checking new findings independently", "initial": "Reading document",
                     "independent": "Independent review", "adjudication": "Resolving findings"}.get(
                         role.split(".")[-1], role)
            if "." in role:
                stage = {"reference": "Source reference", "initial": "Initial assessment",
                         "final": "Final assessment"}[role.split(".")[0]] + " · " + stage
            with self.lock:
                if job["state"] in ("pausing", "stopping"):
                    raise Boundary()
                if stage != job["stage"] or not job["activity"]:
                    job["activity"].append(dict(at=time.time(), stage=stage, doc=doc))
                self.update(job, state="running", stage=stage, current=doc)

        try:
            with ExitStack() as stack:
                dbs = runner.open_ledgers(stack, root, job["fingerprint"], False)
                for case in manifest["documents"][len(job["finished"]):]:
                    doc = case["doc"]
                    checkpoint("Reading document")
                    require(plan.version() == manifest["version"], "Engine or assessment version changed.")
                    folder = root / doc
                    folder.mkdir(exist_ok=True)
                    with closing(WorkerSource(doc, **source_options(case))) as src:
                        require(src.info == case["source"], "Evidence changed since preview.")
                        src.scan_work = self.home.parent
                        def check_scan():
                            if job["state"] in ("pausing", "stopping"):
                                raise Boundary()
                            if job["stage"] != "Finding scan evidence":
                                checkpoint("Finding scan evidence")
                        src.scan_check = check_scan
                        summary = process(src, dbs, api, job, folder, checkpoint)
                    with self.lock:
                        job["finished"].append(dict(doc=doc, arms=summary))
                        stage = ("Completed" if all(v["status"] in ("complete", "context")
                                 for v in summary.values()) else "Needs review")
                        job["activity"].append(dict(at=time.time(), stage=stage, doc=doc))
                        self.update(job, stage=stage)
                state = "review" if any(e["stage"] == "Needs review" for e in job["activity"]) else "finished"
        except Boundary:
            state = "paused" if job["state"] == "pausing" else "stopped"
        except Exception as exc:
            # Never echo a provider response or credential.
            note = (str(exc)[:240] if isinstance(exc, ValueError)
                    and not isinstance(exc, json.JSONDecodeError) else type(exc).__name__)
            if isinstance(exc, (TimeoutError, ConnectionError)):
                note = "Provider connection interrupted. Check outstanding usage before resuming."
            if "sk-" in note:
                note = "Provider request failed. Check access and the usage ledger."
            if "HTTP 402" in note or "HTTP 429" in note:
                note = "API quota, funds or rate limit unavailable. Check the project and outstanding reservations."
            if "Unresolved assessment" in note:
                state = "incomplete"
            elif "Workspace budget insufficient" in note:
                note = "Insufficient remaining batch funds. No new request was submitted."
        finally:
            with self.lock:
                if state in ("failed", "incomplete", "paused", "stopped"):
                    label = "Validation incomplete" if state == "incomplete" else state.title()
                    job["activity"].append(dict(at=time.time(), stage=label, doc=doc))
                    job["stage"] = label
                self.update(job, state=state, note=note, elapsed=job["elapsed"] + time.time() - job["since"])
