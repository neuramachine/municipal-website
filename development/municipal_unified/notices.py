"""Loopback simulation only. No mail transport or scheduler.
Run 'python3 notices.py publish' after accepting an edition, then 'digest'
to prepare today's local mail. Both commands are safe to repeat.
"""
from contextlib import closing
from datetime import date
from hashlib import sha256
from html import escape
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import urlencode
import hmac
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import time

# Reuse the managed local Reader's session check. No account writes here.
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "municipal_website/deployment/macos"))
import membership

READER_DB = ROOT.parents[2] / "local-rag/accounts/accounts.sqlite3"
HOME = Path.home() / "Library/Application Support/municipal-unified"
DB = HOME / "notifications.sqlite"
PREFIX = "/_account/tracking/"
MAX_ITEMS = 200


def fingerprint(value):
    return sha256(value.encode()).hexdigest()


def account_key(user_id):
    # Email/password and Google accounts can have the same displayed address.
    return fingerprint("reader-notifications:" + str(user_id))


def normalized(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def changes(previous, current):
    """Compare only published material with evidence, never presentation hashes."""
    existing = {(tuple(f["proof"]), normalized(f["text"])) for f in previous.values()}
    found = {}
    owners = {}
    # Process milestones before the questions they support. Multiple follows
    # matching the same development yield one card and one email entry.
    for key, f in sorted(current.items(), key=lambda item: "refs" in item[1]):
        old = previous.get(key)
        if not f["proof"] or not f["match"] or not normalized(f["text"]):
            continue
        signature = tuple(f["proof"]), normalized(f["text"])
        if signature in existing:
            continue
        if old:
            if normalized(f["text"]) == normalized(old["text"]):
                continue
            # Editorial edits, moving a citation and rewriting a review alone
            # are insufficient. Require newly published support.
            if not set(f["proof"]).difference(old["proof"]) and not set(f.get("refs", [])).difference(old.get("refs", [])):
                continue
        elif "refs" in f:
            continue  # Newly listed answers aren't updates to existing ones.
        refs = {owners[r] for r in f.get("refs", []) if r in owners}
        identity = next(iter(refs)) if len(refs) == 1 else signature
        item = found.setdefault(identity, dict(f, key=key, match=[], routes={}))
        owners[key] = identity
        for k in f["match"]:
            if k not in item["match"]:
                item["match"].append(k)
            # A question follower must land on their own updated answer.
            item["routes"][k] = f["target"]
    return list(found.values())


def compact(item):
    fields = ("target", "title", "subject", "meaning", "match", "routes")
    data = {k: item[k] for k in fields if k in item}
    data["text"] = item.get("summary") or item["text"]
    return data


def digest_html(name, rows, origin, token, sample=False):
    manage = origin + "/?browse=saved"
    intro = "דוגמה בלבד · אין עדכונים חדשים" if sample else "עדכונים חדשים מהמעקב שלי"
    parts = [f"""<!doctype html><html dir="rtl" lang="he"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>המעקב שלי</title><body style="margin:0;background:#f2f5fa;color:#263954;font:17px/1.6 Arial,sans-serif">
<main style="max-width:590px;margin:auto;padding:20px">
<header style="background:#e8e3fc;border-radius:16px;padding:20px">
<strong style="color:#5845aa">הרשות שלי · {escape(name)}</strong>
<h1 style="font-size:23px;margin:6px 0">{intro}</h1></header>"""]
    for r in rows:
        kind, ident = r["target"].split(":", 1)
        params = {kind: ident, "layer": "1"}
        if r.get("seq"):
            params["update"] = r["seq"]
        url = origin + "/?" + urlencode(params)
        subject = escape(r.get("subject") or "")
        impact = escape(r.get("meaning") or "")
        parts.append(f"""<article style="background:white;border:1px solid #dce2ef;border-radius:14px;padding:18px;margin:14px 0">
<span style="font-size:15px;color:#5745ac">{subject}</span>
<h2 style="margin:0;font-size:19px">{escape(r['title'])}</h2>
<p>{escape(r['text'])}</p>""")
        if impact:
            parts.append(f"<strong>מה זה אומר עבורי?</strong><p>{impact}</p>")
        parts.append(f'<a style="color:#5745ac;font-weight:bold" href="{escape(url)}">לצפייה בפרטים ←</a></article>')
    parts.append(f"""<footer style="font-size:15px;text-align:center">
<a href="{manage}">ניהול המעקב שלי</a> · <a href="{manage}#unsubscribe={token}">הסרה מהעדכונים</a>
</footer></main></body></html>""")
    return "".join(parts)


class Notices:
    def __init__(self, path=DB, reader_db=READER_DB):
        self.reader_db = Path(reader_db)
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        with closing(self.open()) as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS edition(city TEXT PRIMARY KEY, data TEXT);
              CREATE TABLE IF NOT EXISTS imports(id TEXT PRIMARY KEY);
              CREATE TABLE IF NOT EXISTS feed(seq INTEGER PRIMARY KEY, payload TEXT);
              CREATE TABLE IF NOT EXISTS mailbox(owner TEXT PRIMARY KEY, email TEXT, stop TEXT UNIQUE, paused INT);
              CREATE TABLE IF NOT EXISTS selected(owner TEXT, key TEXT, since INT, PRIMARY KEY(owner,key));
              CREATE TABLE IF NOT EXISTS challenge(owner TEXT PRIMARY KEY, address TEXT, code TEXT, expires INT, tries INT);
              CREATE TABLE IF NOT EXISTS requests(address TEXT, stamp INT);
              CREATE TABLE IF NOT EXISTS outbox(owner TEXT, day TEXT, html TEXT, PRIMARY KEY(owner,day));
            """)

    def open(self):
        return sqlite3.connect(self.path, timeout=5)

    def reader(self):
        return sqlite3.connect(self.reader_db.as_uri() + "?mode=ro", uri=True, timeout=2)

    def owner(self, headers):
        # The Reader sends its session cookie only below /_account/. Ignore
        # anonymous search tickets and the former browser-only preview cookie.
        try:
            token = SimpleCookie(headers.get("Cookie", "")).get("municipal_local_sid")
        except CookieError:
            return None
        if not token or not token.value:
            return None
        with closing(self.reader()) as db:
            row = db.execute(membership.USER, (membership.digest(token.value), time.time())).fetchone()
        return account_key(row[0]) if row else None

    def active_accounts(self):
        with closing(self.reader()) as db:
            return {account_key(row[0]) for row in db.execute(
                "SELECT DISTINCT u.id FROM sessions s JOIN users u ON s.user=u.id WHERE s.expires>?", (time.time(),))}

    def publish(self, edition):
        if not edition["facts"] or not edition["subjects"]:
            raise ValueError("Incomplete edition")
        encoded = json.dumps(edition, sort_keys=True, ensure_ascii=False)
        with closing(self.open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT city,data FROM edition").fetchone()
            if before and before[0] != edition["city"]:
                raise ValueError("Different municipality")
            if not db.execute("INSERT OR IGNORE INTO imports VALUES(?)", (fingerprint(encoded),)).rowcount:
                return 0
            new = changes(json.loads(before[1])["facts"], edition["facts"]) if before else []
            for item in new:
                db.execute("INSERT INTO feed(payload) VALUES(?)", (json.dumps(compact(item), ensure_ascii=False),))
            db.execute("INSERT OR REPLACE INTO edition VALUES(?,?)", (edition["city"], encoded))
            return len(new)

    @staticmethod
    def edition(db):
        row = db.execute("SELECT data FROM edition").fetchone()
        if not row:
            raise ValueError("not_ready")
        return json.loads(row[0])

    @staticmethod
    def head(db):
        return db.execute("SELECT coalesce(max(seq),0) FROM feed").fetchone()[0]

    @staticmethod
    def prefs(db, owner):
        return dict(db.execute("SELECT key,since FROM selected WHERE owner=?", (owner,)))

    def state(self, db, owner):
        member = db.execute("SELECT email,paused FROM mailbox WHERE owner=?", (owner,)).fetchone()
        result = {"simulated": True, "scope": owner, "head": self.head(db) if owner else 0, "keys": []}
        if member:
            name, domain = member[0].split("@")
            result.update(address=name[:1] + "***@" + domain, paused=bool(member[1]),
                          keys=list(self.prefs(db, owner)))
        return result

    def feed(self, owner):
        with closing(self.open()) as db:
            db.execute("BEGIN")
            state = self.state(db, owner)
            city = db.execute("SELECT city FROM edition").fetchone()
            state["city"] = city and city[0]
            state["updates"] = [dict(json.loads(body), seq=seq) for seq, body in
                                db.execute("SELECT seq,payload FROM feed ORDER BY seq DESC")] if owner else []
            return state

    def change(self, owner, action, fields, now=None):
        if not owner and not (action == "unsubscribe" and fields.get("token")):
            return {"error": "login"}
        now = int(time.time()) if now is None else now
        with closing(self.open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM challenge WHERE expires<=?", (now,))
            if action == "start":
                address = fields.get("email")
                if (not isinstance(address, str) or len(address) > 254 or not re.fullmatch(
                        r"[\w.!#$%&'*+/=?^_{}|~-]+@[\w-]+(?:\.[\w-]+)+", address, re.ASCII)):
                    return {"error": "email"}
                db.execute("DELETE FROM requests WHERE stamp<=?", (now - 3600,))
                ident = fingerprint(address.lower())
                if db.execute("SELECT COUNT(*) FROM requests WHERE address=?", (ident,)).fetchone()[0] >= 5 or \
                        db.execute("SELECT COUNT(*) FROM requests").fetchone()[0] >= 60:
                    return {"error": "limit"}
                db.execute("INSERT INTO requests VALUES(?,?)", (ident, now))
                # Address verification stays separate from Reader sign-in.
                code = f"{secrets.randbelow(1000000):06d}"
                db.execute("INSERT OR REPLACE INTO challenge VALUES(?,?,?,?,5)", (owner, address, code, now+600))
                return {"simulated": True, "code": code}
            if action == "verify":
                current = db.execute("SELECT address,code,tries FROM challenge WHERE owner=?", (owner,)).fetchone()
                if not current:
                    return {"error": "expired"}
                if not hmac.compare_digest(str(fields.get("code")).encode(), current[1].encode()):
                    db.execute("UPDATE challenge SET tries=tries-1 WHERE owner=?", (owner,))
                    db.execute("DELETE FROM challenge WHERE tries<=0")
                    return {"error": "expired" if current[2] <= 1 else "code"}
                db.execute("DELETE FROM challenge WHERE owner=?", (owner,))
                db.execute("DELETE FROM outbox WHERE owner=?", (owner,))
                db.execute("INSERT INTO mailbox VALUES(?,?,?,0) ON CONFLICT(owner) DO UPDATE "
                           "SET email=excluded.email, stop=excluded.stop",
                           (owner, current[0], secrets.token_urlsafe(24)))
                db.execute("UPDATE selected SET since=? WHERE owner=?", (self.head(db), owner))
            elif action == "unsubscribe":
                if "token" in fields:
                    token = fields["token"]
                    if not isinstance(token, str) or not token:
                        return {"error": "expired"}
                    row = db.execute("SELECT owner FROM mailbox WHERE stop=?", (token,)).fetchone()
                    if not row:
                        return {"error": "expired"}
                    remove = row[0]
                else:
                    remove = owner
                for table in ("mailbox", "challenge", "selected", "outbox"):
                    db.execute("DELETE FROM "+table+" WHERE owner=?", (remove,))
            elif not db.execute("SELECT 1 FROM mailbox WHERE owner=?", (owner,)).fetchone():
                return {"error": "expired"}
            elif action == "pause" and isinstance(fields.get("paused"), bool):
                db.execute("UPDATE mailbox SET paused=? WHERE owner=?", (fields["paused"], owner))
                if not fields["paused"]:
                    db.execute("UPDATE selected SET since=? WHERE owner=?", (self.head(db), owner))
            elif action == "select" and isinstance(fields.get("enabled"), bool):
                key = fields.get("key")
                if not isinstance(key, str) or len(key) > 400:
                    return {"error": "item"}
                if fields["enabled"]:
                    if key not in self.edition(db)["subjects"] or len(self.prefs(db, owner)) >= MAX_ITEMS:
                        return {"error": "item"}
                    db.execute("INSERT OR IGNORE INTO selected VALUES(?,?,?)", (owner,key,self.head(db)))
                else:
                    db.execute("DELETE FROM selected WHERE owner=? AND key=?", (owner,key))
            else:
                return {"error": "request"}
            return self.state(db, owner)

    def messages(self, origin, owner=None, today=None):
        """A preview never advances the cursor. Digest is an explicit local command."""
        day = today or date.today().isoformat()
        active = self.active_accounts() if owner is None else {owner}
        with closing(self.open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            edition = self.edition(db)
            count = 0
            for account, token, paused in db.execute("SELECT owner,stop,paused FROM mailbox"):
                if account not in active:
                    continue
                preferences = self.prefs(db, account)
                if paused or not preferences:
                    continue
                last = db.execute("SELECT html FROM outbox WHERE owner=? AND day=?", (account,day)).fetchone()
                if last:
                    if owner is not None:
                        return last[0]
                    continue
                entries = []
                for seq, body in db.execute("SELECT seq,payload FROM feed WHERE seq>? ORDER BY seq DESC",
                                            (min(preferences.values()),)):
                    event = json.loads(body)
                    hits = [k for k in event["match"] if preferences.get(k, seq) < seq]
                    if hits:
                        target = event["routes"][hits[0]]
                        if target in edition["subjects"]:
                            entries.append(dict(event, target=target, seq=seq))
                sample = not entries
                if sample and owner is not None:
                    entries = [compact(f) for f in edition["facts"].values()
                               if any(key in preferences for key in f["match"])][:1]
                if not entries:
                    continue
                html = digest_html(edition["name"], entries, origin, token, sample)
                if owner is not None:
                    return html
                db.execute("INSERT INTO outbox VALUES(?,?,?)", (account,day,html))
                db.execute("UPDATE selected SET since=? WHERE owner=?", (self.head(db), account))
                count += 1
            return count if owner is None else None


def request(handler, store, origin, fields=None):
    extra = []
    try:
        owner = store.owner(handler.headers)
        stop_link = isinstance(fields, dict) and fields.get("action") == "unsubscribe" and fields.get("token")
        if fields is None and handler.path == PREFIX + "state":
            result = store.feed(owner)
        elif not stop_link and (not owner or (isinstance(fields, dict) and fields.get("scope") != owner)):
            return handler.reply(401, b'{"error":"login"}', "application/json")
        elif fields is None and handler.path == PREFIX + "preview":
            html = store.messages(origin, owner)
            if html:
                extra.extend([("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'"),
                              ("Referrer-Policy", "no-referrer")])
                return handler.reply(200, html.encode(), "text/html; charset=utf-8", extra)
            return handler.reply(200, "אין כרגע פריטים לתצוגה.".encode(), "text/plain; charset=utf-8", extra)
        elif isinstance(fields, dict) and handler.path == PREFIX + "preferences":
            result = store.change(owner, fields.get("action"), fields)
        else:
            return handler.send_error(404)
    except (sqlite3.Error, ValueError):
        result = {"error": "unavailable"}
    handler.reply(200, json.dumps(result).encode(), "application/json", extra)


if __name__ == "__main__":
    import argparse
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("action", choices=("publish","digest"))
    args.add_argument("--port", default=31990, type=int)
    args.add_argument("--db", default=DB, type=Path)
    opts = args.parse_args()
    notices = Notices(opts.db)
    if opts.action == "publish":
        env = os.environ.copy()
        if not env.get("NODE_PATH"):
            env["NODE_PATH"] = subprocess.check_output(["npm","root","-g"],text=True).strip()
        data = subprocess.check_output(["node",str(Path(__file__).with_name("edition.cjs")),str(opts.port)],
                                       env=env, timeout=90)
        print("New updates:", notices.publish(json.loads(data)))
    else:
        print("Simulated digests:", notices.messages(f"http://127.0.0.1:{opts.port}"))
