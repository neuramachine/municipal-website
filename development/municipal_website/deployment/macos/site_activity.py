"""Daily counters for the two resident views. Never store a visitor or a query."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
import json
import sqlite3

from membership import LOCAL_TIME

MONTHS = 24
SITES = ('classic', 'reader')
OUTCOMES = ('answered', 'insufficient_evidence', 'busy', 'timed_out', 'failed',
            'sign_in', 'upgrade', 'daily_limit')
BROWSING = ('visit', 'reload', 'record', 'source')


def today():
    return datetime.now(LOCAL_TIME).date()


def first_month(end, months):
    """Include the current (possibly partial) calendar month."""
    year, index = divmod(end.year*12 + end.month - months, 12)
    return end.replace(year=year, month=index+1, day=1)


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
        self.edition = {}
        self.path = directory / 'activity.sqlite3'
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS collection(id INTEGER PRIMARY KEY, started TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS counts(
                    day TEXT NOT NULL, site TEXT NOT NULL, event TEXT NOT NULL, item TEXT NOT NULL,
                    n INTEGER NOT NULL, elapsed_ms INTEGER NOT NULL,
                    PRIMARY KEY(day,site,event,item)) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS item_details(
                    day TEXT NOT NULL, event TEXT NOT NULL, item TEXT NOT NULL,
                    title TEXT, topics TEXT NOT NULL, PRIMARY KEY(day,event,item)) WITHOUT ROWID;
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
            self.prune(db, now)
            # Keep approved display names with the counts even if a later
            # release removes the record. Never accept a title from the browser.
            if item and (event,item) in self.edition:
                title, topics = self.edition[event,item]
                db.execute('INSERT OR IGNORE INTO item_details VALUES(?,?,?,?,?)',
                           (now.isoformat(),event,item,title,json.dumps(topics)))
            db.execute("""INSERT INTO counts VALUES(?,?,?,?,1,?)
                          ON CONFLICT(day,site,event,item) DO UPDATE SET
                          n=n+1, elapsed_ms=elapsed_ms+excluded.elapsed_ms""",
                       (now.isoformat(), site, event, item, elapsed_ms))

    def prune(self, db, now):
        before = first_month(now, MONTHS).isoformat()
        db.execute('DELETE FROM counts WHERE day < ?', (before,))
        db.execute('DELETE FROM item_details WHERE day < ?', (before,))

    def summary(self, days, site, accounts, server, catalog):
        monthly = days in ('12m','24m')
        if (not monthly and (type(days) is not int or days not in (1, 7, 30))) or site not in ('all', *SITES):
            raise ValueError('Invalid filters')
        end = today()
        with closing(self.connect()) as db:
            db.execute('BEGIN')
            started = db.execute("SELECT started FROM collection WHERE id=1").fetchone()[0]
            cutoff = first_month(end,int(days[:-1])) if monthly else end-timedelta(days=days-1)
            first = max(cutoff, datetime.fromisoformat(started).date())
            daily = {(first+timedelta(days=i)).isoformat(): Counter() for i in range((end-first).days+1)}
            records, sources = Counter(), Counter()
            references, topics = {}, Counter()
            fallback = None
            duration = 0
            for day, event, item, n, ms, title, tags in db.execute("""
                    SELECT day,event,item,n,elapsed_ms,title,topics FROM counts
                    LEFT JOIN item_details USING(day,event,item)
                    WHERE day BETWEEN ? AND ? AND (?='all' OR site=?) ORDER BY day""",
                    (first.isoformat(), end.isoformat(), site, site)):
                daily[day][event] += n
                if event in ('visit', 'reload'):
                    daily[day]['loads'] += n
                elif event in ('record','source'):
                    (records if event == 'record' else sources)[item] += n
                    if tags is not None:
                        categories = json.loads(tags)
                    elif event == 'record':
                        if fallback is None:
                            fallback = record_details(server)
                        title, categories = fallback.get(('record',item),(item,[]))
                    else:
                        title, categories = catalog.rows.get(item,{}).get('title'), []
                    references[event,item] = title or item
                    for label in categories:
                        topics[label] += n
                elif event in OUTCOMES:
                    daily[day]['requests'] += n
                    if event in ('answered', 'insufficient_evidence'):
                        duration += ms
        totals = sum(daily.values(), Counter())
        completed = totals['answered'] + totals['insufficient_evidence']
        # Membership is a current, site-wide snapshot. Pending applicants still have free access.
        users = accounts.execute("""SELECT count(*),count(*) FILTER (WHERE m.state='paid'),
                    count(*) FILTER (WHERE m.state='requested')
                    FROM users u LEFT JOIN memberships m ON m.user=u.id WHERE u.admin=0""").fetchone() if accounts else None
        result = dict(started=started, through=end.isoformat(), totals=dict(totals), daily=daily,
                    average_ms=round(duration/completed) if completed else None,
                    accounts=dict(free=users[0]-users[1], members=users[1], pending=users[2]) if users else None,
                    **rankings(records, sources, topics, references))
        if monthly:
            buckets = {}
            for day, counts in daily.items():
                buckets.setdefault(day[:7], Counter()).update(counts)
            del result['daily']
            result['monthly'] = buckets
        return result


def record_details(server):
    presentation = json.loads(server.resources.get('/api/presentation', b'{}'))
    details = {('record',r['id']):(r.get('subject'),[]) for r in presentation.get('episodes', [])}
    graph = presentation.get('topic_graph', {})
    nodes = {r['id']: r for r in graph.get('nodes', [])}
    for entry in graph.get('assignments', []):
        item = ('record',entry['episode_id'])
        if item in details:
            # Count a category once even if a decision has both parent and child tags.
            categories = {nodes[k].get('parent_id') or k for k in entry['topic_ids'] if k in nodes}
            details[item][1].extend(nodes[k]['label'] for k in sorted(categories) if k in nodes)
    return details


def rankings(records, sources, topics, references):
    def top(counts, title):
        return [dict(id=key, title=title(key), count=n)
                for key, n in sorted(counts.items(), key=lambda row: (-row[1], row[0]))[:10]]

    return dict(records=top(records, lambda key: references['record',key]),
                topics=top(topics, lambda key: key),
                sources=top(sources, lambda key: references['source',key]))
