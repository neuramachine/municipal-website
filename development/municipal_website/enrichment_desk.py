"""Admin operations over the existing offline queue and the running local research index."""
from contextlib import closing
from copy import copy
from decimal import Decimal
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from threading import Lock

import answer_deadline
import enrich_batch as batch
import enrichment as e
from enrichment import check
import enrichment_review as review
import official_pages
from reviewed_search import ReviewedSearch
import search_index


def fingerprint(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def options(data):
    stage, limit, expand = data['stage'], data['limit'], data['expand']
    cap = data['budget']
    check(stage in e.STAGES and type(limit) is int and type(expand) is bool, 'Invalid batch settings.')
    check(isinstance(cap, str) and re.fullmatch(r'\d{1,2}(?:\.\d{1,6})?', cap)
          and 0 < Decimal(cap) <= 20, 'Choose a cumulative budget up to $20.')
    return stage, expand, limit, Decimal(cap)


def ledger(db):
    # Missing usage is an outstanding estimate even after a cancellation or a retry.
    totals = dict(estimated=0, reserved=0, unknown=0)
    for row in db.execute('SELECT * FROM work UNION ALL SELECT * FROM previous'):
        if row['charged'] is None:
            totals['reserved'] += row['reserved']
            continue
        raw = json.loads(row['raw'] or '{}')
        usage = ((raw.get('response') or {}).get('body') or {}).get('usage') or {}
        known = all(type(usage.get(k)) is int and usage[k] >= 0 for k in ('input_tokens','output_tokens'))
        totals['estimated' if known else 'unknown'] += row['charged']
    return {name: n / 1e9 for name, n in totals.items()}


def records(db):
    rows = []
    for row in db.execute("""SELECT a.*,p.k IS NOT NULL pilot,v.record,
            w.job,w.problem,r.job AS second,r.problem AS issue
        FROM active a LEFT JOIN pilot p USING(k) LEFT JOIN approvals v USING(k)
        LEFT JOIN work w ON a.k=w.k AND w.stage='wording'
        LEFT JOIN work r ON a.k=r.k AND r.stage='resolve'
        ORDER BY pilot DESC, a.needed DESC, a.k"""):
        card = json.loads(row['card'])
        error = row['issue'] if row['second'] else row['problem']
        if not row['needed']:
            state = 'Reused'
        elif row['record']:
            state = 'Approved' if json.loads(row['record'])['approved'] else 'Rejected'
        elif not row['job']:
            state = 'Waiting'
        elif error is None:
            state = 'Processing'
        elif error == '':
            state = 'Review'
        elif not row['second'] and error in ('ambiguous', 'invalid wording'):
            state = 'Resolve'
        else:
            state = 'Unresolved'
        rows.append(dict(key=row['k'], id=row['id'], subject=card['subject'], source=card['origin'],
                         doc=card['doc'], pages=card['pages'], state=state, pilot=bool(row['pilot'])))
    return rows


def detail(db, key):
    row = db.execute('SELECT * FROM active WHERE k=?', (key,)).fetchone()
    check(row, 'Unknown record.')
    card = json.loads(row['card'])
    history = []
    for task in db.execute("""SELECT job,stage,problem,result FROM work WHERE k=?
            UNION ALL SELECT job,stage,problem,result FROM previous WHERE k=? ORDER BY job""", (key,key)):
        history.append(dict(job=task['job'], stage=task['stage'], problem=task['problem'],
                            wording=json.loads(task['result']) if task['result'] else None))
    verdict = db.execute('SELECT record FROM approvals WHERE k=?', (key,)).fetchone()
    passages = []
    for rid in json.loads(row['rows']):
        body, meta = db.execute("SELECT body,details FROM src.items WHERE rowid=? AND kind='source'",
                                (rid,)).fetchone()
        source = json.loads(meta)
        check(source['doc']==card['doc'] and source['sha']==card['sha'] and
              set(source['pages']) & set(card['pages']), 'Source passage no longer matches.')
        passages.append(dict(row=rid, pages=source['pages'], text=body))
    # Search strips terminal punctuation. Show the independently reviewed question as written.
    existing = json.loads(row['questions'])
    if card['origin'] == 'official_web':
        originals = {official_pages.canonical(q): q
                     for record, in db.execute('SELECT DISTINCT record FROM pointers WHERE doc=?', (card['doc'],))
                     for q in json.loads(record)['queries']}
        existing = [originals.get(q,q) for q in existing]
    return dict(card=card, existing=existing, attempts=history, passages=passages,
                review=json.loads(verdict[0]) if verdict else None)


class EnrichmentDesk:
    """One immutable edition, one serialized queue. Readers keep their index during a switch."""
    def __init__(self, catalog, index, edition, desk, workspace, reviewed, web_records):
        self.catalog = catalog
        self.base = copy(catalog.research)
        self.base.enrichment = None
        self.web = desk / 'web'
        self.archive = edition / 'official-sources.zip'
        self.folder = workspace
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = Lock()
        self.api = batch.API
        self.progress = {}
        self.db = db = e.connect(index, workspace/'queue.sqlite3', edition/'packing-parity.json',
                                 desk/'checkpoint', web_records, check_same_thread=False)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS editions(
                id INTEGER PRIMARY KEY, sha TEXT, approved INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS selection(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), current INTEGER, previous INTEGER);
        """)
        self.original = reviewed
        self.original_hash = fingerprint(reviewed) if reviewed else None
        self.warning = ''
        with db:
            db.execute('INSERT OR IGNORE INTO selection VALUES (1,?,NULL)', (1 if reviewed else 0,))
        selected = self.selection()['current']
        if selected > 1 or selected == 0:
            try:
                self.catalog.research = self.load(selected)
            except (ValueError, OSError, sqlite3.Error):
                # A lost or outdated build must not take the website and the recovery UI offline.
                # The launcher has already verified the original companion against its manifest.
                if not reviewed:
                    raise
                self.warning = 'The selected build failed verification. Restored the original reviewed search.'
                with db:
                    db.execute('UPDATE selection SET current=1,previous=NULL')

    def close(self):
        self.db.close()

    def selection(self):
        return dict(self.db.execute('SELECT current,previous FROM selection').fetchone())

    def versions(self):
        versions = [dict(id=0, label='Base index', approved=0)]
        if self.original:
            versions.append(dict(id=1, label='Reviewed search', approved=0))
        for row in self.db.execute('SELECT id,approved,created FROM editions ORDER BY id DESC'):
            path = self.folder/f"build-{row['id']-1}.sqlite3"
            versions.append(dict(row, label='Build '+str(row['id']-1), missing=not path.is_file()))
        return versions

    def load(self, version):
        check(type(version) is int, 'Choose an index.')
        result = copy(self.base)
        if version == 0:
            return result
        if version == 1:
            path, expected = self.original, self.original_hash
        else:
            row = self.db.execute('SELECT sha FROM editions WHERE id=?', (version,)).fetchone()
            check(row, 'Unknown build.')
            path, expected = self.folder/f'build-{version-1}.sqlite3', row[0]
        check(path and path.is_file() and fingerprint(path)==expected, 'Index missing or changed. Rebuild it.')
        with closing(sqlite3.connect(self.base.uri, uri=True)) as src:
            result.enrichment = ReviewedSearch(path, src, self.base.settings)
        return result

    def build(self):
        # A build is selectable only after checking all of its source mappings.
        version = self.db.execute('SELECT coalesce(max(id),1)+1 FROM editions').fetchone()[0]
        while (self.folder/f'build-{version-1}.sqlite3').exists():
            version += 1
        target = self.folder/f'build-{version-1}.sqlite3'
        with TemporaryDirectory(dir=self.folder) as folder:
            path = Path(folder)/'search.sqlite3'
            result = review.build(self.db, path)
            sha = fingerprint(path)
            same = self.db.execute('SELECT id FROM editions WHERE sha=? ORDER BY id DESC', (sha,)).fetchone()
            if same:
                previous = self.folder/f'build-{same[0]-1}.sqlite3'
                if previous.is_file() and fingerprint(previous) == sha:
                    self.load(same[0])
                    return dict(version=same[0], reused=True)
            with closing(sqlite3.connect(self.base.uri, uri=True)) as src:
                ReviewedSearch(path, src, self.base.settings)
            target.hardlink_to(path)
            with self.db:
                self.db.execute('INSERT INTO editions(id,sha,approved) VALUES (?,?,?)',
                                (version, sha, result['approved_new_wording']))
        return dict(version=version, reused=False)

    def switch(self, action, data):
        state = self.selection()
        check(data.get('confirm') is True and data['current']==state['current'], 'Check the current index again.')
        version = data['version']
        if action == 'revert':
            check(version==state['previous'], 'Previous index changed. Refresh and try again.')
        check(version!=state['current'], 'Index already active.')
        candidate = self.load(version)
        with self.db:
            check(self.db.execute("""UPDATE selection SET previous=current,current=? WHERE current=?""",
                                  (version, state['current'])).rowcount, 'Index changed. Refresh and try again.')
        # Do not mutate the object in use by an ongoing resident query.
        self.catalog.research = candidate
        self.warning = ''
        return self.selection()

    def compare(self, data):
        query = data['query'].strip()
        check(1 <= len(query) <= 500, 'Enter a question of up to 500 characters.')
        check(data['before'] != data['after'], 'Choose two different indexes.')
        _, cities, names, _ = search_index.snapshot()
        city = self.base.city
        name = next(label for label, ident in names.items() if ident==city)
        scope = set(search_index.words(name) + search_index.words(cities[city]))
        results = {}
        with answer_deadline.budget():
            for side in ('before', 'after'):
                # The same resident retriever, without generating an answer or switching the site.
                view = self.load(data[side])
                results[side] = view.query(query, scope)
        return results

    def status(self):
        db = self.db
        inventory = e.inventory(db)
        rows = records(db)
        for job in inventory['jobs']:
            terminal = db.execute('SELECT terminal FROM jobs WHERE id=?', (job['id'],)).fetchone()[0]
            if terminal:
                job['outcome'] = terminal if terminal=='confirmed unsent' else json.loads(terminal)['status']
            elif job['id'] in self.progress:
                job['progress'] = self.progress[job['id']]
            job['retry'] = bool(db.execute("""SELECT 1 FROM work w JOIN active USING(k) WHERE job=?
                AND problem IN ('missing result','failed or incomplete response')
                AND NOT EXISTS(SELECT 1 FROM previous p WHERE p.stage=w.stage AND p.k=w.k)""",
                (job['id'],)).fetchone())
        pilot = [r for r in rows if r['pilot']]
        return dict(inventory=inventory, records=rows, ledger=ledger(db), warning=self.warning,
                    expanded=bool(pilot) and all(r['state']=='Approved' for r in pilot),
                    configured=bool(os.getenv('OPENAI_API_KEY')),
                    selection=self.selection(), versions=self.versions())

    def process(self, action, data):
        db = self.db
        if action in ('plan','submit'):
            opts = options(data)
            if action == 'plan':
                payload, items = batch.plan(db, *opts)
                stage, expand, limit, cap = opts
                return dict(requests=len(items), reserved=sum(items.values())/1e9, model=e.STAGES[stage][0],
                            items=[json.loads(line)['body']['input'] for line in payload.splitlines()],
                            plan=e.digest([stage,expand,limit,str(cap),items]))
            check(data.get('paid') is True and data.get('plan'), 'Preview and confirm the paid upload first.')
            return batch.submit(db, self.api(data.get('key')), *opts, expected=data['plan'])
        job = data['job']
        check(type(job) is int, 'Choose a job.')
        if action == 'retry':
            return batch.retry(db, job)
        if action == 'recover':
            if data.get('unsent') is True:
                return batch.reconcile(db, job)
            check(data.get('remote'), 'Enter the verified remote batch ID.')
            return batch.reconcile(db, job, self.api(data.get('key')), data['remote'])
        api = self.api(data.get('key'))
        if action == 'cancel':
            row = db.execute("SELECT remote,upload FROM jobs WHERE id=? AND status='submitted'", (job,)).fetchone()
            check(row and data.get('confirm') is True, 'Confirm cancellation of a submitted job.')
            remote = api.get(row['remote'])
            check(remote['id']==row['remote'] and remote['input_file_id']==row['upload'], 'Wrong batch.')
            if remote['status'] in ('validating','in_progress','finalizing'):
                remote = api.cancel(row['remote'])
                check(remote['id']==row['remote'] and remote['input_file_id']==row['upload'], 'Wrong batch.')
            result = dict(status=remote['status'], counts=remote.get('request_counts') or {})
        else:
            result = batch.collect(db, api, job)
        self.progress[job] = result
        return result

    def action(self, action, data):
        if not self.lock.acquire(blocking=False):
            raise ValueError('Another desk operation is in progress. Refresh in a moment.')
        try:
            if action == 'status':
                return self.status()
            if action == 'detail':
                return detail(self.db, data['id'])
            if action == 'build':
                return self.build()
            if action in ('activate','revert'):
                return self.switch(action, data)
            if action == 'compare':
                return self.compare(data)
            if action == 'packet':
                with TemporaryDirectory(dir=self.folder) as folder:
                    output = Path(folder)/'review.jsonl'
                    review.packet(self.db, self.archive, output, 100)
                    return dict(text=output.read_text(encoding='utf8'))
            if action == 'review':
                items = [json.loads(line) for line in data['text'].splitlines() if line.strip()]
                return review.record(self.db, items)
            if action in ('plan','submit','collect','cancel','retry','recover'):
                return self.process(action, data)
            raise ValueError('Unknown desk operation.')
        finally:
            self.lock.release()
