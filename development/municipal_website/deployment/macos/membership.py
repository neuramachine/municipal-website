"""Feature access for the resident gateway. No payment provider or search text here."""
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import secrets
from time import time
from zoneinfo import ZoneInfo

# A zero allowance makes a feature unavailable to that tier. None means no
# membership quota. Only a verified local admin also skips the minute limit.
LIMITS = {'ai_search': {'guest': 10, 'free': 20, 'paid': 100, 'admin': None}}
LOCAL_TIME = ZoneInfo('Asia/Jerusalem')
TRIAL = 30 * 86400
SCHEMA = """
    CREATE TABLE IF NOT EXISTS memberships(
        user INTEGER PRIMARY KEY REFERENCES users(id),
        state TEXT NOT NULL CHECK(state IN ('requested','paid')));
    CREATE TABLE IF NOT EXISTS search_keys(
        key TEXT PRIMARY KEY, session TEXT, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS usage(
        id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT NOT NULL, feature TEXT NOT NULL,
        expires INTEGER NOT NULL, pending_until INTEGER);
    CREATE INDEX IF NOT EXISTS usage_subject ON usage(subject,feature);
"""
USER = """SELECT u.id,u.email,u.admin,m.state FROM sessions s JOIN users u ON s.user=u.id
          LEFT JOIN memberships m ON m.user=u.id WHERE s.token=? AND s.expires>?"""


def digest(value):
    return sha256(value.encode()).hexdigest()


def tier(user, local):
    if user is None:
        return 'guest'
    if local and user['admin']:
        return 'admin'
    return 'paid' if user['state'] == 'paid' else 'free'


def key_for(db, token, signed_in, now):
    """Issue a separate, scoped usage credential. It cannot open the account or Desk."""
    if signed_in:
        session = digest(token)
        expires = db.execute('SELECT expires FROM sessions WHERE token=?', (session,)).fetchone()[0]
    else:
        session = None
        row = db.execute('SELECT expires FROM search_keys WHERE key=? AND session IS NULL AND expires>?',
                         (digest(digest('meter:'+token)), now)).fetchone() if token else None
        if row:
            return token, digest('meter:'+token), row[0]
        token = secrets.token_urlsafe(32)
        expires = now + TRIAL
    ticket = digest('meter:'+token)
    db.execute('INSERT OR IGNORE INTO search_keys VALUES(?,?,?)', (digest(ticket), session, expires))
    return token, ticket, expires


def midnight_after(now):
    tomorrow = datetime.fromtimestamp(now, LOCAL_TIME).date() + timedelta(days=1)
    return int(datetime.combine(tomorrow, datetime.min.time(), LOCAL_TIME).timestamp())


def allowance(db, feature, level, subject, now):
    limit = LIMITS[feature][level]
    if limit is None:
        return dict(limit=None, remaining=None)
    used = db.execute("""SELECT count(*) FROM usage WHERE subject=? AND feature=? AND expires>?
                         AND (pending_until IS NULL OR pending_until>?)""",
                      (subject, feature, now, now)).fetchone()[0]
    return dict(limit=limit, remaining=max(0,limit-used))


def subject_for(user, key):
    return 'user:'+str(user['id']) if user else 'guest:'+key


class Reservation:
    """Reserve before inference, then release errors and address-only lookups."""
    def __init__(self, connect, row=None, denial=None, *, admin=False, replay=None):
        self.replay = replay
        self.admin = admin
        self.connect = connect
        self.row = row
        self.denial = denial

    def finish(self, completed):
        if self.row is not None:
            with closing(self.connect()) as db, db:
                db.execute('UPDATE usage SET pending_until=NULL WHERE id=?' if completed else
                           'DELETE FROM usage WHERE id=?', (self.row,))
            self.row = None


def reserve(connect, feature, ticket, local, previous=None):
    now = int(time())
    key = digest(ticket)
    with closing(connect()) as db, db:
        # Do not hold the write lock while waiting for a model or the network.
        db.execute('BEGIN IMMEDIATE')
        access = db.execute('SELECT * FROM search_keys WHERE key=? AND expires>?', (key,now)).fetchone()
        if not access:
            return Reservation(connect, denial=(401, 'sign_in'))
        user = None
        if access['session']:
            user = db.execute(USER, (access['session'],now)).fetchone()
            if not user:  # Revoked or expired session cannot spend another person's quota.
                return Reservation(connect, denial=(401, 'sign_in'))
        # Check retries only after validating the exact session. A completed
        # last-credit request can be replayed even when no more credit remains.
        if previous is not None and (prior := previous(key)) is not None:
            return Reservation(connect, replay=prior)
        level = tier(user, local)
        subject = subject_for(user,key)
        quota = allowance(db, feature, level, subject, now)
        if quota['limit'] is None:
            return Reservation(connect, admin=level == 'admin')
        if not quota['remaining']:
            return Reservation(connect, denial={'guest':(401,'sign_in'), 'free':(403,'upgrade'),
                                                'paid':(429,'daily_limit')}[level])
        # Signed-in usage follows the account across devices and plan changes.
        expires = midnight_after(now) if user else access['expires']
        db.execute('DELETE FROM usage WHERE expires<=? OR pending_until<=?', (now,now))
        db.execute('DELETE FROM search_keys WHERE expires<=?', (now,))
        row = db.execute('INSERT INTO usage(subject,feature,expires,pending_until) VALUES (?,?,?,?)',
                         (subject,feature,expires,now+180)).lastrowid
        return Reservation(connect, row)
