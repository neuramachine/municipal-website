"""Offline tests for changes and the local mailbox. No real residents or mail."""
import sqlite3
import time
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

from notices import Notices, changes, account_key, fingerprint, request, PREFIX

KEY = "record:one"


def event(text="A decision", proof="doc-a", **extra):
    return dict({"title": "School", "target": KEY, "text": text, "proof": [proof],
                 "match": [KEY, "project:school", "topic:education", "area:zone:east"]}, **extra)


class UpdateTests(unittest.TestCase):
    def test_evidence_required(self):
        base = {"item": event()}
        for item in (event(title="New title"), event("A decision!", "doc-b"),
                     event("Rephrased"), dict(event("New numbers"), proof=[])):
            self.assertFalse(changes(base, {"item": item}))
        self.assertFalse(changes(base, {"item": event(), "copy": event()}))
        self.assertFalse(changes({}, {"unknown": event(match=[])}))
        self.assertFalse(changes({}, {"question": event(refs=[])}))

    def test_one_update_for_overlapping_links(self):
        old = {"q": event("Earlier answer", refs=["r"])}
        new = {"phase": event("New requirements", "doc-b"),
               "q": event("Updated answer", "doc-b", refs=["phase"], target="question:q", match=["question:q"])}
        results = changes(old, new)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["routes"]["question:q"], "question:q")
        self.assertIn("area:zone:east", results[0]["match"])
        self.assertNotIn("area:zone:west", results[0]["match"])
        self.assertNotIn("record:unrelated", results[0]["match"])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Notices(Path(tmp.name) / "test.db", Path(tmp.name) / "accounts.db")
        with closing(sqlite3.connect(self.store.reader_db)) as db, db:
            db.executescript("""
                CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT, admin INT);
                CREATE TABLE sessions(token TEXT PRIMARY KEY, user INT, expires INT);
                CREATE TABLE memberships(user INT, state TEXT);
                INSERT INTO users VALUES (1,'same@example.test',0),(2,'same@example.test',0);
            """)
            for i, token in enumerate(("first","second"), 1):
                db.execute("INSERT INTO sessions VALUES (?,?,?)", (fingerprint(token), i, time.time()+600))
        self.visitor = account_key(1)
        self.city = dict(city="town", name="City", subjects={k: k for k in event()["match"]})
        self.edition = {**self.city, "facts": {"first": event()}}
        self.store.publish(self.edition)
        self.url = "http://127.0.0.1:31990"

    def action(self, action, **fields):
        return self.store.change(self.visitor, action, fields)

    def verify(self):
        code = self.action("start", email="test@example.test")["code"]
        self.assertNotIn("error", self.action("verify", code=code))
        self.assertEqual(self.action("verify", code=code)["error"], "expired")

    def test_authenticated_tracking(self):
        from types import SimpleNamespace
        def call(path, cookie="", **body):
            responses = []
            handler = SimpleNamespace(path=PREFIX+path, headers={"Cookie":cookie},
                                      reply=lambda status, response, *_: responses.append((status,response)))
            request(handler, self.store, self.url, body or None)
            return responses[0]
        first = "municipal_local_sid=first"
        second = "municipal_local_sid=second"
        self.assertEqual(self.store.owner({"Cookie":first}), self.visitor)
        for cookie in ("", "unified_preview="+"a"*64, "municipal_local_sid_trial=first", second):
            self.assertEqual(call("preferences",cookie,action="start",scope=self.visitor,email="a@example.test")[0],401)
        self.assertEqual(call("preview")[0],401)
        self.verify()
        self.action("select", key=KEY, enabled=True)
        self.assertIn(b"t***@",call("state",first)[1])
        self.assertNotIn(b"t***@",call("state",second)[1])
        self.assertIn(b"<article",call("preview",first)[1])
        self.assertNotIn(b"<article",call("preview",second)[1])
        self.store.publish({**self.city,"facts":{"next":event("News","doc-b")}})
        with closing(sqlite3.connect(self.store.reader_db)) as db, db:
            db.execute("UPDATE sessions SET expires=0 WHERE user=1")
        self.assertNotIn(b"News",call("state",first)[1])
        self.assertEqual(call("preferences",first,action="pause",scope=self.visitor,paused=True)[0],401)
        self.assertEqual(call("preview",first)[0],401)
        self.assertEqual(self.store.messages(self.url),0)

    def test_expiry_and_limits(self):
        self.assertEqual(self.action("select", key=KEY, enabled=True)["error"], "expired")
        self.assertEqual(self.action("start", email="bad")["error"], "email")
        code = self.store.change(self.visitor, "start", {"email":"test@example.test"}, 1)["code"]
        self.assertEqual(self.store.change(self.visitor,"verify",{"code":code},601)["error"],"expired")
        self.action("start",email="test@example.test")
        for _ in range(5):
            result = self.action("verify", code="bad")
        self.assertEqual(result["error"], "expired")
        for _ in range(5):
            self.action("start", email="rate@example.test")
        self.assertEqual(self.action("start",email="rate@example.test")["error"],"limit")

    def test_no_backfill_or_duplicate_digest(self):
        self.verify()
        self.action("select", key=KEY, enabled=True)
        self.action("select", key="topic:education", enabled=True)
        self.assertEqual(self.store.messages(self.url),0)
        self.assertIn("דוגמה בלבד", self.store.messages(self.url,self.visitor))
        self.assertEqual(self.store.feed("other")["keys"],[])
        new = {**self.city,"facts":{"first":event(), "second":event("<new>","doc-b")}}
        self.assertEqual(self.store.publish(new),1)
        self.assertEqual(self.store.publish(new),0)
        self.assertEqual(self.store.publish(self.edition),0)
        self.assertEqual(len(self.store.feed(self.visitor)["updates"]),1)
        preview = self.store.messages(self.url,self.visitor)
        self.assertEqual(preview.count("<article"),1)
        self.assertIn("&lt;new&gt;",preview)
        self.assertIn("record=one&amp;layer=1&amp;update=1",preview)
        self.assertEqual(self.store.messages(self.url),1)
        self.assertEqual(self.store.messages(self.url),0)
        self.assertEqual(self.store.messages(self.url, today="tomorrow"),0)
        with closing(self.store.open()) as db:
            token = db.execute("SELECT stop FROM mailbox").fetchone()[0]
        self.assertEqual(self.action("unsubscribe",token="wrong")["error"],"expired")
        self.store.change("other","unsubscribe",{"token":token})
        self.assertFalse(self.store.feed(self.visitor)["keys"])
        self.assertIsNone(self.store.messages(self.url,self.visitor))

    def test_change_address_preserves_pause_and_preferences(self):
        self.verify()
        self.action("select", key=KEY, enabled=True)
        self.action("pause", paused=True)
        code = self.action("start", email="new@example.test")["code"]
        self.assertEqual(self.store.feed(self.visitor)["address"], "t***@example.test")
        state = self.action("verify", code=code)
        self.assertEqual(state["address"], "n***@example.test")
        self.assertTrue(state["paused"])
        self.assertEqual(state["keys"], [KEY])
        self.assertIsNone(self.store.messages(self.url, self.visitor))

    def test_paused_removed_and_late_follow(self):
        self.verify()
        self.action("select", key=KEY, enabled=True)
        self.action("select", key=KEY, enabled=False)
        self.store.publish({**self.city,"facts":{"second":event("2","doc-b")}})
        self.assertEqual(self.store.messages(self.url),0)
        self.action("select", key=KEY, enabled=True)
        self.assertEqual(self.store.messages(self.url),0)
        self.action("pause",paused=True)
        self.store.publish({**self.city,"facts":{"third":event("3","doc-c")}})
        self.assertEqual(self.store.messages(self.url),0)
        self.action("pause",paused=False)
        self.assertEqual(self.store.messages(self.url),0)
        self.action("unsubscribe")
        self.store.publish({**self.city,"facts":{"fourth":event("4","doc-d")}})
        self.assertEqual(self.store.messages(self.url),0)


if __name__ == "__main__":
    unittest.main()
