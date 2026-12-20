"""Single writer ledger. A committed intent can only be consumed or reconciled, never resent."""
from contextlib import contextmanager, closing
import fcntl
from http.client import HTTPSConnection
import json
import os
import re
import secrets
import sqlite3

from .evidence import WORK, digest, encode, require

USD = 10**9  # integer nanodollars
SHORT = 272_000
# Standard, 2026-12-17. Ordinary, cached, 30m write, 12h write, output per token.
# https://developers.openai.com/api/docs/pricing.md (Standard, both context lengths)
RATES = ((2000, 100, 2500, 5000, 10000), (4000, 200, 5000, 10000, 15000))


def reserve(inputs, limit):
    require(type(inputs) is int and 0 < inputs <= 1_050_000 - limit, "Invalid input count or context")
    *_, longest, output = RATES[inputs > SHORT]
    return longest * inputs + output * limit


def receipt(u):
    i, o = u["input_tokens"], u["output_tokens"]
    d = u["input_tokens_details"]
    c, w = d["cached_tokens"], d["cache_write_tokens"]
    t = d.get("cache_write_tokens_details")
    x, y = (0, 0) if t is None and w == 0 else (t["ttl_30m_tokens"], t["ttl_12h_tokens"])
    require(all(type(n) is int and n >= 0 for n in (i, o, c, w, x, y, u["total_tokens"]))
            and i > 0 and x+y == w and c+w <= i and u["total_tokens"] == i+o,
            "Inconsistent usage")
    tokens = (i-c-w, c, x, y, o)
    rates = RATES[i > SHORT]
    cost = sum(n*r for n, r in zip(tokens, rates))
    return dict(input=i, ordinary=i-c-w, cached=c, write30=x, write12=y, output=o,
                long=i > SHORT, cost=cost, cache_savings=i*rates[0] + o*rates[-1] - cost)


class API:
    def __init__(self):
        self.key = os.environ.get("OPENAI_API_KEY")
        require(self.key and not re.search(r"\s", self.key), "Set OPENAI_API_KEY")

    def call(self, path, client_id, body=None):
        # No redirects, SDK defaults, alternative endpoints or automatic retries.
        with closing(HTTPSConnection("api.openai.com", timeout=150)) as conn:
            headers = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json",
                       "X-Client-Request-Id": client_id}
            phase = "connect"
            trace = status = None
            try:
                conn.connect()
                phase = "upload"
                conn.request("POST" if body else "GET", "/v1/responses" + path,
                             encode(body).encode() if body else None, headers)
                phase = "response_headers"
                if not path and body:
                    # Only generation can spend minutes waiting for the first byte.
                    conn.sock.settimeout(900)
                with conn.getresponse() as r:
                    status, trace = r.status, r.getheader("x-request-id")
                    phase = "response_body"
                    return status, trace, r.read()
            except Exception as error:
                error.transport = (phase, status, trace)
                raise


@contextmanager
def workspace(folder=WORK):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder / "writer.lock").open("a") as lock, closing(sqlite3.connect(folder / "ledger.sqlite3")) as db:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db.row_factory = sqlite3.Row
        db.executescript("""
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS documents(
                doc TEXT PRIMARY KEY, provenance TEXT NOT NULL, version TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS requests(
                rid TEXT PRIMARY KEY, doc TEXT, role TEXT, turn INTEGER, sha TEXT, counted INTEGER,
                held INTEGER, cost INTEGER, receipt TEXT, remote TEXT UNIQUE, accepted INTEGER,
                UNIQUE(doc,role,turn));
            CREATE TABLE IF NOT EXISTS events(
                seq INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP,
                rid TEXT, kind TEXT, http INTEGER, request_id TEXT, raw BLOB);
        """)
        yield db


def event(db, rid, kind, raw, http=None, request_id=None):
    with db:
        return db.execute("INSERT INTO events(rid,kind,http,request_id,raw) VALUES(?,?,?,?,?)",
                          (rid, kind, http, request_id, raw)).lastrowid


def spending(db):
    row = db.execute("""SELECT coalesce(sum(cost),0) paid,
        coalesce(sum(CASE WHEN cost IS NULL THEN held ELSE 0 END),0) pending FROM requests""").fetchone()
    unknown = [dict(r) for r in db.execute("""SELECT rid,doc,role,turn,remote,held FROM requests
                                             WHERE held IS NOT NULL AND cost IS NULL""")]
    return dict(receipted_nanousd=row["paid"], reserved_nanousd=row["pending"], unknown=unknown)


def exchange(db, api, rid, kind, path, body=None):
    try:
        status, trace, raw = api.call(path, rid if kind == "create" else secrets.token_hex(16), body)
    except Exception as error:
        phase, status, trace = getattr(error, "transport", (None, None, None))
        detail = type(error).__name__
        if phase:
            detail = encode(dict(error=detail, phase=phase))
        event(db, rid, kind + "_error", detail, status, trace)
        raise
    seq = event(db, rid, kind, raw, status, trace)
    require(status == 200, f"{kind} HTTP {status}, inspect ledger {rid}")
    return seq, json.loads(raw)


def settle(db, rid, seq, reply, expected=None):
    row = db.execute("SELECT * FROM requests WHERE rid=?", (rid,)).fetchone()
    remote = reply["id"]
    require(row and row["held"] and row["cost"] is None and
            re.fullmatch(r"resp_[A-Za-z0-9_-]{1,180}", remote) and
            (not expected or remote == expected) and row["remote"] in (None, remote)
            and reply.get("metadata") == {"decision_request": rid}, "Response identity mismatch")
    with db:
        db.execute("UPDATE requests SET remote=? WHERE rid=?", (remote, rid))
    require(re.fullmatch(r"gpt-6\.2-sol(?:-\d{4}-\d\d-\d\d)?", reply["model"]) and
            reply["reasoning"]["effort"] == "low" and reply["service_tier"] == "default"
            and reply.get("background") is False, "Unverified model, effort or processing tier")
    require(reply["status"] in ("completed", "incomplete", "failed", "cancelled"), "Nonterminal response")
    info = receipt(reply["usage"])
    with db:
        db.execute("UPDATE requests SET cost=?,receipt=?,accepted=? WHERE rid=?",
                   (info["cost"], encode(info), seq, rid))
    return reply


def reconcile(db, api, rid, remote):
    row = db.execute("SELECT * FROM requests WHERE rid=?", (rid,)).fetchone()
    require(row and row["held"] and row["cost"] is None and row["remote"] in (None, remote)
            and re.fullmatch(r"resp_[A-Za-z0-9_-]{1,180}", remote), "No matching open request")
    seq, reply = exchange(db, api, rid, "retrieve", "/" + remote)
    return settle(db, rid, seq, reply, remote)


class Ledger:
    def __init__(self, db, api, per_request, budget):
        self.db, self.api = db, api
        self.per_request, self.budget = per_request, budget

    def seal(self, rid, stage):
        sha = digest(encode(stage).encode())
        saved = self.db.execute("SELECT raw FROM events WHERE rid=? AND kind='sealed'",(rid,)).fetchone()
        if saved:
            require(saved[0]==sha, "Changed reading on replay")
        else:
            event(self.db,rid,"sealed",sha)

    def record_views(self, rid, receipts):
        """One atomic set of tool results per acknowledged, hash-bound input."""
        with self.db:
            saved = [json.loads(r[0]) for r in self.db.execute(
                "SELECT raw FROM events WHERE rid=? AND kind='viewer' ORDER BY seq", (rid,))]
            if saved:
                require(saved == receipts, "Evidence changed during replay")
                return
            self.db.executemany("INSERT INTO events(rid,kind,raw) VALUES(?,'viewer',?)",
                                [(rid, encode(v)) for v in receipts])

    def send(self, doc, role, turn, body):
        db = self.db
        sha = digest(encode(body).encode())
        row = db.execute("SELECT * FROM requests WHERE doc=? AND role=? AND turn=?",
                         (doc, role, turn)).fetchone()
        if row is None:
            rid = secrets.token_hex(24)
            with db:
                db.execute("INSERT INTO requests(rid,doc,role,turn,sha) VALUES(?,?,?,?,?)",
                           (rid, doc, role, turn, sha))
            row = db.execute("SELECT * FROM requests WHERE rid=?", (rid,)).fetchone()
        rid = row["rid"]
        require(sha == row["sha"], "Request changed during replay")
        if row["held"] is not None:
            # A crash after recording the reply but before settlement is recoverable offline.
            saved = db.execute("""SELECT seq,kind,raw FROM events WHERE rid=? AND http=200
                AND kind IN ('create','retrieve') ORDER BY seq""", (rid,)).fetchall()
            if row["accepted"]:
                return json.loads(next(e["raw"] for e in saved if e["seq"] == row["accepted"]))
            for e in saved:
                try:
                    # Only the explicit reconcile operation can bind a retrieved response.
                    if e["kind"] == "create":
                        return settle(db, rid, e["seq"], json.loads(e["raw"]))
                except (KeyError, ValueError, TypeError):
                    continue
            raise ValueError("Uncertain submission, reconcile before continuing " + rid)

        require(not db.execute("SELECT 1 FROM requests WHERE cost>held").fetchone(),
                "Receipt exceeded reservation, check tariff and ledger")
        counted = row["counted"]
        if counted is None:
            count_body = {k: body[k] for k in ("model", "instructions", "input", "text", "tools",
                                               "reasoning", "previous_response_id", "tool_choice") if k in body}
            prior = db.execute("""SELECT kind,http,raw FROM events WHERE rid=? AND
                                  kind IN ('count_intent','count','count_error') ORDER BY seq DESC""",
                               (rid,)).fetchone()
            if prior:
                require(prior["kind"]=="count" and prior["http"]==200,
                        "Uncertain token count. Do not resubmit " + rid)
                result = json.loads(prior["raw"])
            else:
                event(db,rid,"count_intent",sha)
                _, result = exchange(db, self.api, rid, "count", "/input_tokens", count_body)
            counted = result["input_tokens"]
            reserve(counted, body["max_output_tokens"])
            with db:
                db.execute("UPDATE requests SET counted=? WHERE rid=?", (counted, rid))
        hold = reserve(counted, body["max_output_tokens"])
        require(hold <= self.per_request, "Per-request reservation exceeds ceiling")
        with db:
            change = db.execute("UPDATE requests SET held=? WHERE rid=? AND held IS NULL", (hold, rid))
            require(change.rowcount == 1, "Duplicate submission")
            total = db.execute("SELECT sum(coalesce(cost,held)) FROM requests").fetchone()[0]
            require(total <= self.budget, "Workspace budget insufficient")
            db.execute("INSERT INTO events(rid,kind,raw) VALUES(?,?,?)",
                       (rid, "intent", encode(dict(hold=hold, ceiling=self.per_request, budget=self.budget,
                                                  rates=RATES, sha=sha))))
        seq, reply = exchange(db, self.api, rid, "create", "", dict(body, metadata={"decision_request": rid}))
        return settle(db, rid, seq, reply)
