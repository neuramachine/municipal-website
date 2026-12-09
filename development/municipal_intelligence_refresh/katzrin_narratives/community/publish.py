"""Install reviewed municipal stories and their evidence into the research preview."""

import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('reviewed_services', HERE.parent / 'services/publish.py')
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)
CITY = shared.CITY
REVIEW_FILE = 'community-validation.json'


def catalog(db, edition, judgments):
    result = {}
    for key, row in edition['sources'].items():
        path = shared.asset(row['path'])
        sha = row['sha']
        if shared.sha256(path) != sha:
            raise ValueError('Reviewed source changed: ' + key)
        if 'original_sha' in row and shared.sha256(shared.asset(row['original_path'])) != row['original_sha']:
            raise ValueError('Underlying municipal protocol changed: ' + key)
        reviewed_pages = set()
        for item in row['reviews']:
            check = judgments[item]
            if check['result'] not in ('confirmed', 'corrected') or sha not in check['source_hashes']:
                raise ValueError('Missing source review: ' + key)
            reviewed_pages.update(check['source_hashes'][sha])
        if not set(row['pages']).issubset(reviewed_pages):
            raise ValueError('Unreviewed pages in the source catalog: ' + key)
        db.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?)',
                   (sha, str(path), path.suffix[1:], row['url'], ''))
        shared.node(db, 'doc:' + sha, 'document', row['title'])
        result[key] = {k: row[k] for k in ('sha', 'title', 'publisher', 'url')}
        result[key].update(reviewed_pages=sorted(reviewed_pages), copy_label=row.get('copy_label', 'העותק שנבדק'))
    return result


def add_places(db, edition, sources, prefix):
    pack = json.loads(db.execute('SELECT pack FROM resident_geography WHERE city=?', (CITY,)).fetchone()[0])
    maps = {m['features'][0]: m for m in edition['maps']}
    for key, place in edition['geo'].items():
        if key in pack['features']:
            raise ValueError('New geographic key already exists: ' + key)
        if 'reuse_feature' in place:
            previous = pack['features'][place['reuse_feature']]
            geometry = previous['geometry']
            if previous['kind'] != 'zone' or geometry['type'] != 'polygon' or not geometry['wkts']:
                raise ValueError('Expected a previously reviewed neighborhood boundary')
            kind = 'zone'
        else:
            x, y = place['coords']
            geometry = dict(crs=2039, type='point', wkts=[f'POINT ({x} {y})'], bounds=[x, y, x, y])
            kind = 'poi'
        source = sources[key]
        pack['features'][key] = dict(id=key, name_he=place['name'], kind=kind, source=prefix + key, geometry=geometry)
        shared.node(db, place['provider_id'], 'place', place['name'])
        for ref in maps[key]['sources']:
            s = sources[ref]
            pack['sources'][prefix + ref] = dict(title=s['title'], url=s['url'], origin=s['publisher'],
                                        copy='http://127.0.0.1:8794/source?id=' + s['sha'])
        feature = dict(id=place['provider_id'], kind=kind, provider='GovMap', name_he=place['name'],
                       limit_he=place['limit'], source_sha=source['sha'], map_url=source['url'],
                       viewer_url=source['url'], geometry=geometry)
        for record, keys in edition['record_places'].items():
            if key not in keys:
                continue
            sid, issue = db.execute('SELECT milestone,issue FROM records WHERE id=?', (record,)).fetchone()
            db.execute('INSERT INTO published_preview_locations VALUES(?,?)', (record, shared.encode([feature])))
            shared.edge(db, issue, sid, place['provider_id'], 'הקשר גאוגרפי', place['limit'])
            shared.edge(db, issue, place['provider_id'], 'doc:' + source['sha'], 'מקור למיקום', place['name'])
    # Citywide decisions use the already reviewed council building only for orientation.
    office = db.execute("""SELECT o.office_json,o.review FROM preview_office_references o
        JOIN published_preview_decisions d ON d.id=o.record_id WHERE o.record_id=? AND d.city=?""",
        (edition['office_reference'], CITY)).fetchone()
    if not office:
        raise ValueError('Reviewed citywide office reference is unavailable')
    for record in edition['office_records']:
        db.execute('INSERT INTO published_preview_locations VALUES(?,?)', (record, '[]'))
        db.execute('INSERT INTO preview_office_references VALUES(?,?,?)', (record, *office))
    pack['questions'].extend(dict(row, sources=[prefix + ref for ref in row['sources']],
                                 layers=[], label_each_feature=True) for row in edition['maps'])
    db.execute('UPDATE resident_geography SET pack=? WHERE city=?', (shared.encode(pack), CITY))


def add_connections(db, edition, receipt):
    stages = {s['record']: s for s in edition['stages'] if s['record']}
    issues = {i['id']: i for i in edition['issues']}
    # A comparison can point back to an already published decision in the same municipality.
    for record, sha in edition.get('comparison_anchors', {}).items():
        source = db.execute('''SELECT r.milestone,r.issue FROM records r JOIN milestones m ON m.id=r.milestone
            JOIN issues i ON i.id=r.issue WHERE r.id=? AND m.sha=? AND i.city=?
            AND r.is_decision=1 AND r.original_live=1''', (record, sha, CITY)).fetchone()
        if not source:
            raise ValueError('Existing comparison decision differs from the reviewed source: ' + record)
        stages[record] = dict(id=source[0], issue=source[1])

    def relate(a, b, relation, reason, theme, limit):
        if a == b or not reason.strip():
            raise ValueError('Decision link needs two different decisions and a reason')
        for src, dst in ((a, b), (b, a)):
            source, target = stages[src], stages[dst]
            issue = source['issue']
            # A milestone can already have document links that are absent from the decision cards.
            link_rank = db.execute('SELECT coalesce(max(rank),0)+1 FROM links WHERE src=?',
                                   (source['id'],)).fetchone()[0]
            card_rank = db.execute('SELECT coalesce(max(rank),0)+1 FROM preview_pairs WHERE src=?',
                                   (src,)).fetchone()[0]
            db.execute('INSERT INTO links VALUES(?,?,?,?,?,?)',
                       (issue, source['id'], target['id'], link_rank, relation, reason))
            db.execute('INSERT INTO preview_pairs VALUES(?,?,?,?,?,?,?)',
                       (src, dst, card_rank, reason, limit, theme, receipt))
            shared.edge(db, issue, source['id'], target['id'],
                        'שלב באותו עניין' if relation == 'history' else 'השוואה מוגבלת', reason)

    for a, b, why in edition['decision_pairs']:
        issue = issues[stages[a]['issue']]
        if stages[b]['issue'] != issue['id']:
            raise ValueError('History cannot cross reviewed topics')
        relate(a, b, 'history', why, issue['title'], issue['gap'])
    # Related services can explain each other without extending either decision timeline.
    for row in edition.get('comparisons', []):
        a, b = row['records']
        if stages[a]['issue'] == stages[b]['issue']:
            raise ValueError('A cross-topic comparison must identify two different stories')
        relate(a, b, 'comparison', row['reason'], row['theme'], row['limit'])
    for rid, ids in edition['contexts'].items():
        for rank, sid in enumerate(ids, 1):
            reason, gap = db.execute('''SELECT m.body,i.gap FROM milestones m JOIN issues i ON i.id=m.issue
                WHERE m.id=? AND i.id=? AND m.record IS NULL''', (sid, stages[rid]['issue'])).fetchone()
            db.execute('INSERT INTO preview_context_documents VALUES(?,?,?,?,?)', (rid, sid, rank, reason, gap))
            shared.edge(db, stages[rid]['issue'], stages[rid]['id'], sid, 'מסמך משלים', reason)


def apply(db, edition_dir=HERE, review_file=REVIEW_FILE):
    prefix = 'katzrin-narratives/' + edition_dir.name + '/'
    edition = shared.load(edition_dir / 'edition.json')
    validation = shared.load(shared.REVIEW / review_file)
    checks = validation['items']
    files = {review_file: shared.REVIEW / review_file, 'edition.json': edition_dir / 'edition.json',
             'source-registry.json': edition_dir / 'source-registry.json'}
    for name in validation['reviews']:
        files[name] = shared.REVIEW / name
    for name, sha in (validation['reviews'] | validation['publication']).items():
        if shared.sha256(files[name]) != sha:
            raise ValueError('Changed validated artifact: ' + name)
    if db.execute('SELECT 1 FROM research_results WHERE name=?', (prefix + 'edition.json',)).fetchone():
        for name, path in files.items():
            receipt = db.execute('SELECT sha256 FROM research_results WHERE name=?', (prefix + name,)).fetchone()
            if not receipt or receipt[0] != shared.sha256(path):
                raise ValueError('Existing edition differs. Rebuild on a fresh copy.')
        return

    sources = catalog(db, edition, checks)
    registry = edition_dir / 'source-registry.json'
    prior_path = db.execute('SELECT registry_path FROM published_preview_cities WHERE city=?', (CITY,)).fetchone()[0]
    previous = shared.load(shared.asset(prior_path))['sources']
    combined = shared.load(registry)['sources']
    docs = {doc['sha256']: doc for doc in combined[len(previous):]}
    required = {sources[s['source']]['sha'] for s in edition['stages'] if s['record']}
    if combined[:len(previous)] != previous or set(docs) != required:
        raise ValueError('The source registry must extend the existing municipal sources')

    db.execute('''CREATE TABLE IF NOT EXISTS published_preview_stories (
        issue TEXT PRIMARY KEY REFERENCES issues(id), summary TEXT NOT NULL,
        lead_question TEXT NOT NULL REFERENCES questions(id))''')
    for issue in edition['issues']:
        fields = ('title', 'seed', 'latest', 'status', 'place', 'affected', 'gap', 'why')
        db.execute('INSERT INTO issues VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (issue['id'], CITY, *(issue[k] for k in fields)))
        shared.node(db, 'issue:' + issue['id'], 'issue', issue['title'])
    for stage in edition['stages']:
        shared.publish_stage(db, stage, sources, docs, checks, review_file)
    db.execute('UPDATE published_preview_cities SET registry_path=? WHERE city=?', (str(registry), CITY))
    for issue, ordered in edition['decision_histories'].items():
        decisions = {s['id'] for s in edition['stages'] if s['issue'] == issue and s['record']}
        if len(ordered) != len(decisions) or set(ordered) != decisions:
            raise ValueError('Story membership must match the distinct protocol decisions')
        # The timeline header follows the last published decision. Later evidence lives in its source panel.
        if not ordered or db.execute('SELECT latest FROM issues WHERE id=?', (issue,)).fetchone()[0] != ordered[-1]:
            raise ValueError('A story must end on its last protocol decision: ' + issue)
        db.execute('INSERT INTO published_preview_histories VALUES(?,?)', (issue, shared.encode(ordered)))
    add_connections(db, edition, prefix + review_file)
    add_places(db, edition, sources, prefix)
    for q in edition['questions']:
        shared.publish_question(db, q, sources, {m['id']: m for m in edition['maps']}, edition['geo'])
        if q.get('year_stage'):
            stage = db.execute('SELECT observed,date_role FROM milestones WHERE id=? AND issue=?',
                               (q['year_stage'], q['issue'])).fetchone()
            if not stage or q['audience'] != 'decision':
                raise ValueError('Missing date for this decision question')
            date, role = stage
            basis = dict(year=int(date[:4]), date=date, kind='document', id=q['year_stage'], role=role)
            db.execute('UPDATE menu_question_years SET relevance_year=?,basis_json=? WHERE city=? AND kind=? AND id=?',
                       (basis['year'], shared.encode(basis), CITY, 'question', q['id']))
    for issue in edition['issues']:
        db.execute('INSERT INTO published_preview_stories VALUES(?,?,?)',
                   (issue['id'], issue['summary'], issue['lead_question']))
    for key, path in files.items():
        db.execute('INSERT INTO research_results VALUES(?,?,?)',
                   (prefix + key, shared.sha256(path), path.read_text()))
