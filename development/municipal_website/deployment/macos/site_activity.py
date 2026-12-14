"""Daily counters for the two resident views. Never store a visitor or a query."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
import json
import sqlite3

from membership import LOCAL_TIME

DAYS = 30
SITES = ('classic', 'reader')
OUTCOMES = ('answered', 'insufficient_evidence', 'busy', 'timed_out', 'failed',
            'sign_in', 'upgrade', 'daily_limit')
BROWSING = ('visit', 'reload', 'record', 'source')


def today():
    return datetime.now(LOCAL_TIME).date()


def browser_event(data, server):
    """Only accept exact action names and identifiers from the resident edition."""
    event, item = data.get('event'), data.get('item', '')
    if event in ('visit', 'reload') and set(data) == {'event'}:
        return event, ''
    if set(data) == {'event', 'item'} and isinstance(item, str) and item:
        if event == 'record' and item in server.records:
            return event, item
        if event == 'source':
            item = server.evidence.get(item, item)
            if item in server.citations:
                return event, item
    raise ValueError('Unknown site action')


class Activity:
    def __init__(self, directory):
        self.path = directory / 'activity.sqlite3'
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS collection(id INTEGER PRIMARY KEY, started TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS counts(
                    day TEXT NOT NULL, site TEXT NOT NULL, event TEXT NOT NULL, item TEXT NOT NULL,
                    n INTEGER NOT NULL, elapsed_ms INTEGER NOT NULL,
                    PRIMARY KEY(day,site,event,item)) WITHOUT ROWID;
            """)
            db.execute("INSERT OR IGNORE INTO collection VALUES(1,?)", (today().isoformat(),))
        self.path.chmod(0o600)

    def connect(self):
        return sqlite3.connect(self.path, timeout=0.5)

    def count(self, site, event, item='', elapsed_ms=0):
        if site not in SITES or event not in BROWSING + OUTCOMES:
            raise ValueError('Unknown counter')
        now = today()
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM counts WHERE day < ?", ((now-timedelta(days=DAYS-1)).isoformat(),))
            db.execute("""INSERT INTO counts VALUES(?,?,?,?,1,?)
                          ON CONFLICT(day,site,event,item) DO UPDATE SET
                          n=n+1, elapsed_ms=elapsed_ms+excluded.elapsed_ms""",
                       (now.isoformat(), site, event, item, elapsed_ms))

    def summary(self, days, site, accounts, server, catalog):
        if type(days) is not int or days not in (1, 7, DAYS) or site not in ('all', *SITES):
            raise ValueError('Invalid filters')
        end = today()
        with closing(self.connect()) as db:
            db.execute('BEGIN')
            started = db.execute("SELECT started FROM collection WHERE id=1").fetchone()[0]
            first = max(end-timedelta(days=days-1), datetime.fromisoformat(started).date())
            daily = {(first+timedelta(days=i)).isoformat(): Counter() for i in range((end-first).days+1)}
            records, sources = Counter(), Counter()
            duration = 0
            for day, event, item, n, ms in db.execute("""
                    SELECT day,event,item,n,elapsed_ms FROM counts
                    WHERE day BETWEEN ? AND ? AND (?='all' OR site=?)""",
                    (first.isoformat(), end.isoformat(), site, site)):
                daily[day][event] += n
                if event in ('visit', 'reload'):
                    daily[day]['loads'] += n
                elif event == 'record':
                    records[item] += n
                elif event == 'source':
                    sources[item] += n
                elif event in OUTCOMES:
                    daily[day]['requests'] += n
                    if event in ('answered', 'insufficient_evidence'):
                        duration += ms
        totals = sum(daily.values(), Counter())
        completed = totals['answered'] + totals['insufficient_evidence']
        # Membership is a current, site-wide snapshot. Pending applicants still have free access.
        users = accounts.execute("""SELECT count(*),count(*) FILTER (WHERE m.state='paid'),
                    count(*) FILTER (WHERE m.state='requested')
                    FROM users u LEFT JOIN memberships m ON m.user=u.id WHERE u.admin=0""").fetchone()
        return dict(started=started, through=end.isoformat(), totals=dict(totals), daily=daily,
                    average_ms=round(duration/completed) if completed else None,
                    accounts=dict(free=users[0]-users[1], members=users[1], pending=users[2]),
                    **rankings(records, sources, server, catalog))


def rankings(records, sources, server, catalog):
    """Resolve labels from the current edition. A record can span several broad topics."""
    presentation = json.loads(server.resources.get('/api/presentation', b'{}')) if records else {}
    titles = {r['id']: r['subject'] for r in presentation.get('episodes', []) if r['id'] in records}
    graph = presentation.get('topic_graph', {})
    nodes = {r['id']: r for r in graph.get('nodes', [])}
    topics = Counter()
    for entry in graph.get('assignments', []):
        n = records[entry['episode_id']]
        if n:
            # Count a category once even if a decision has both parent and child tags.
            categories = {nodes[k].get('parent_id') or k for k in entry['topic_ids'] if k in nodes}
            for key in categories:
                if key in nodes:
                    topics[nodes[key]['label']] += n

    def top(counts, title):
        return [dict(id=key, title=title(key), count=n)
                for key, n in sorted(counts.items(), key=lambda row: (-row[1], row[0]))[:10]]

    return dict(records=top(records, lambda key: titles.get(key) or key),
                topics=top(topics, lambda key: key),
                sources=top(sources, lambda key: catalog.rows.get(key, {}).get('title') or key))
