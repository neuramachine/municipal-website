"""Daily counters for the two resident views. Never store a visitor or a query."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
from hmac import digest
import json
from secrets import token_bytes
import sqlite3
from threading import Lock

from membership import LOCAL_TIME

MONTHS = 24
SITES = ('classic', 'reader')
OUTCOMES = ('answered', 'insufficient_evidence', 'busy', 'timed_out', 'failed',
            'sign_in', 'upgrade', 'daily_limit')
BROWSING = ('visit', 'reload', 'record', 'source')
QUESTIONS = ('question', 'question_gap')


def wording(text):
    # Keep numbers, operators and qualifiers. Never infer an intent from shared terms.
    return ' '.join(text.strip().removesuffix('?').split())


class QuestionCatalog:
    """Map only current, published questions to aggregate counter keys."""
    def __init__(self, city, resources):
        self.city = city
        self.version = None
        self.titles, self.by_id, self.exact = {}, {}, {}
        timeline = json.loads(resources.get('/progress-timeline/reviewed.json', b'{}'))
        for row in timeline.get('menu_questions', []):
            if (row.get('city') != city or row.get('audience') not in ('resident', 'decision')
                    or (row.get('detail') or {}).get('awaiting_source_review') or not row.get('title')):
                continue
            self.add(row['kind']+':'+row['id'], [row['title'], *(row.get('aliases') or [])])

    def add(self, name, titles):
        # IDs may survive an editorial change. An edited question starts over.
        key = sha256(json.dumps([self.city, name, titles]).encode()).hexdigest()
        self.by_id[name] = key
        self.titles[key] = titles[0]
        for title in titles:
            label = wording(title)
            if self.exact.setdefault(label, key) != key:
                self.exact[label] = None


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
        if event == 'question' and item in server.questions.by_id:
            return event, server.questions.by_id[item]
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
        self._lock = Lock()
        self._seen = set()
        self._day = None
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
        if site not in SITES or event not in BROWSING + OUTCOMES + QUESTIONS:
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

    def question(self, server, origin, headers, key, *, gap=False):
        if not key or key not in server.questions.titles or not server.accounts:
            return
        credential = server.accounts.question_credential(headers, origin)
        if not credential:
            return
        # Dedupe in RAM only. Tags differ across questions and days, including
        # for the same requester. Never persist a credential or a visitor key.
        now = today()
        with self._lock:
            if self._day != now:
                self._day, self._salt = now, token_bytes(32)
                self._seen.clear()
            event = 'question_gap' if gap else 'question'
            tag = digest(self._salt, (event+key+credential).encode(), 'sha256')
            if tag in self._seen or len(self._seen) >= 50000:
                return
            self.count('reader', event, key)
            self._seen.add(tag)

    def question_levels(self, catalog):
        # Only coarse interest levels leave the server. Require three
        # qualifying actions in 30 days and give the last week double weight.
        end = today()
        with closing(self.connect()) as db:
            scores = dict(db.execute("""
                SELECT item, SUM(n * CASE WHEN day >= ? THEN 2 ELSE 1 END)
                FROM counts WHERE site='reader' AND event='question' AND day BETWEEN ? AND ?
                GROUP BY item HAVING SUM(n) >= 3""",
                (str(end-timedelta(days=6)), str(end-timedelta(days=29)), str(end))))
        return {name: min(4, scores[key].bit_length()-1)
                for name,key in catalog.by_id.items() if key in scores}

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
            questions = {event: Counter() for event in QUESTIONS}
            titles = server.questions.titles if hasattr(server, 'questions') else {}
            references, topics = {}, Counter()
            fallback = None
            duration = 0
            for day, event, item, n, ms, title, tags in db.execute("""
                    SELECT day,event,item,n,elapsed_ms,title,topics FROM counts
                    LEFT JOIN item_details USING(day,event,item)
                    WHERE day BETWEEN ? AND ? AND (?='all' OR site=?) ORDER BY day""",
                    (first.isoformat(), end.isoformat(), site, site)):
                if event in questions:
                    if item in titles:
                        questions[event][item] += n
                    continue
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
        for event, items in questions.items():
            result[event] = [dict(title=titles[key], count=n) for key,n in items.most_common(10)]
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
