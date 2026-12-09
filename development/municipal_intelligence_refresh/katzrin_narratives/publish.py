"""Install two independently reviewed Katzrin stories in the progress preview."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from municipal_assets import registered_asset
REVIEW = HERE.parents[1] / 'municipal_website/verification/katzrin-narratives'
CITY = 'municipality-katzrin'
VOTE = 'katzrin/keshet-school-transport#school-choice-vote'
TENDER = 'katzrin/keshet-school-transport#route-310-tender'
SCHOOL = 'schools-213579'


def load(path):
    return json.loads(registered_asset(path).read_bytes())


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def digest(path):
    return hashlib.sha256(registered_asset(path).read_bytes()).hexdigest()


def node(db, key, kind, label):
    db.execute('INSERT OR IGNORE INTO nodes VALUES(?,?,?,?)', (key, CITY, kind, label))


def edge(db, issue, a, b, role, explanation):
    db.execute('INSERT OR IGNORE INTO edges VALUES(?,?,?,?,?)', (issue, a, b, role, explanation))


def sources(db, release, review):
    items = {q['item_id']: q for q in review['stories']}
    result = {}
    for key, (unit, sha, publisher, title) in release['sources'].items():
        item = items[unit]
        if item['comparison'] not in ('confirmed', 'corrected'):
            raise ValueError('Source review is incomplete for ' + unit)
        ref, = (s for s in item['sources'] if s['sha256'] == sha)
        path = registered_asset(ref['original_path'])
        if digest(path) != sha:
            raise ValueError('Reviewed original changed: ' + str(path))
        db.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?)',
                   (sha, str(path), path.suffix.lstrip('.'), ref['public_url'], ''))
        node(db, 'doc:' + sha, 'document', title)
        result[key] = dict(publisher=publisher, title=title, url=ref['public_url'],
                           sha=sha, copy_label='העותק שנבדק', reviewed_pages=ref['pages'])
    return result


def add_transport(db, info, files, pack):
    issue, record = info['issue'], info['record']
    vote, route = files['vote'], files['route']
    db.execute('INSERT INTO issues VALUES(?,?,?,?,?,?,?,?,?,?)',
               (issue, CITY, info['title'], record, TENDER, 'פורסם מכרז',
                'קצרין ובית הספר הצבי בקשת', 'משפחות ותלמידים', info['gap'],
                'דיון במימון הסעות לצד מפרט למסלול אחד בשנה אחרת.'))
    for seq, sid, rid, kind, title, body, date, date_role, source, pages in (
        (1, VOTE, record, 'vote', info['decision'], info['summary'], '2022-04-03',
         'תאריך ההצבעה', vote, [10]),
        (2, TENDER, None, 'tender', 'מפרט מכרז למסלול 310 לבית הספר הצבי',
         info['tender_text'], '2026-10-06', 'תאריך פרסום המכרז', route, [25]),
    ):
        db.execute('INSERT INTO milestones VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (sid, issue, seq, rid, kind, title, body, date, '.'.join(reversed(date.split('-'))),
                    date_role, source['sha'], encode(pages), source['title'], source['publisher'],
                    'מקור רשמי במאגר', 'עמ׳ ' + str(pages[0])))
        node(db, sid, 'record' if rid else 'evidence', title)
        edge(db, issue, sid, 'doc:' + source['sha'], 'מקור', 'עמ׳ ' + str(pages[0]))
    node(db, 'issue:' + issue, 'issue', info['title'])
    edge(db, issue, 'issue:' + issue, VOTE, 'הצבעה', info['summary'])
    edge(db, issue, 'issue:' + issue, TENDER, 'מכרז', info['tender_text'])
    edge(db, issue, VOTE, TENDER, 'הקשר למסלול בקשת', 'ההצבעה עסקה בהצעה רחבה יותר; הנספח עוסק במסלול אחד.')
    db.execute('INSERT INTO records VALUES(?,?,?,?,?,?)', (record, issue, VOTE, 1, 1, 'החלטת מליאה'))
    db.execute('INSERT INTO published_preview_histories VALUES(?,?)', (issue, encode([VOTE])))
    db.execute('INSERT INTO preview_context_documents VALUES(?,?,?,?,?)',
               (record, TENDER, 1, info['tender_text'], info['gap']))
    db.execute('INSERT INTO protocol_decision_types VALUES(?,?,?,?,?)',
               (record, 'rejected', vote['sha'], encode([10]), 'vote'))

    current, = db.execute('SELECT registry_path FROM published_preview_cities WHERE city=?', (CITY,)).fetchone()
    addition = load(HERE / 'evidence/transport-protocol.json')
    registry = Path(current)
    prior_sources = load(registry)['sources']
    new_registry = HERE / 'source-registry.json'
    doc = addition['source']
    if doc['sha256'] != vote['sha'] or doc['authority'] != 'official_protocol' or doc['municipality_id'] != CITY:
        raise ValueError('The transport decision must cite the independently reviewed Katzrin protocol')
    for asset, expected in [(doc['text_path'], doc['text_sha256']),
                            (doc['images']['10']['path'], doc['images']['10']['sha256'])]:
        if digest(Path(asset)) != expected:
            raise ValueError('Transport protocol asset changed')
    if load(new_registry)['sources'] != [*prior_sources, doc]:
        raise ValueError('Transport registry extension must preserve the preceding source registry')
    db.execute('UPDATE published_preview_cities SET registry_path=? WHERE city=?', (str(new_registry), CITY))
    card = dict(id=record, record_key=record, source_id=doc['id'], municipality_id=CITY,
                date='2022-04-03', date_role='meeting_date', action='rejected', topic_ids=['education'],
                title_he=info['decision'], summary_he=info['summary'], source_text_he=info['source_text'],
                pages=[10], review_status='independently_reviewed_codex',
                review_ref=str(REVIEW/'independent.json')+'#KZ-N1',
                evidence_id='citizen-source:'+doc['id']+':'+record)
    db.execute('INSERT INTO published_preview_decisions VALUES(?,?,?,?)', (record, CITY, 'KZ-N1', encode(card)))

    geo_path = HERE / 'evidence/keshet-govmap.json'
    geo = load(geo_path)
    validation = load(HERE / 'evidence/map-validation.json')
    if (digest(geo_path) != validation['extract_sha256'] or geo['national_sha256'] != validation['national_sha256']
            or geo['feature']['geometry']['coordinates'] != [validation['original_lon_lat']]
            or geo['feature']['properties']['semel_misgeret_irgunit'] != 213579):
        raise ValueError('The reviewed GovMap school location changed')
    x, y = validation['itm_reference']
    name = 'בית הספר הצבי בקשת'
    limit = 'נקודת ייחוס לבית הספר לפי שכבת מוסדות החינוך. תחנות האיסוף ומסלול הנסיעה עדיין לא אומתו.'
    gov_url = f'https://www.govmap.gov.il/?c={x},{y}&z=10&lay=17'
    shape = dict(crs=2039, type='point', wkts=[f'POINT ({x} {y})'], bounds=[x,y,x,y])
    sha = validation['extract_sha256']
    db.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?)', (sha, str(geo_path), 'json', geo['archive'], gov_url))
    feature = dict(id=SCHOOL, name_he=name, kind='schools', source='keshet-govmap', geometry=shape)
    pack['features'][SCHOOL] = feature
    pack['sources']['keshet-govmap'] = dict(title='GovMap · בתי ספר · סמל מוסד 213579',
                                           url=geo['archive'], origin='המרכז למיפוי ישראל', as_of=geo['as_of'][:10])
    place = dict(feature, kind='facility', provider='GovMap', limit_he=limit,
                 source_sha=sha, viewer_url=gov_url, map_url=gov_url)
    db.execute('INSERT INTO published_preview_locations VALUES(?,?)', (record, encode([place])))
    node(db, SCHOOL, 'place', name)
    node(db, 'doc:' + sha, 'document', 'GovMap · בתי ספר')
    edge(db, issue, TENDER, SCHOOL, 'יעד הנסיעה במכרז', name)
    edge(db, issue, SCHOOL, 'doc:' + sha, 'מקור למיקום בית הספר', limit)
    pack['questions'].append(dict(
        id='keshet-school-destination', title='איפה נמצא בית הספר הצבי בקשת?',
        answer='המכרז להסעות מתייחס לנסיעות מקצרין לבית הספר הצבי שבמושב קשת. במפה מופיע מיקום בית הספר.',
        limit=limit, features=[SCHOOL], layers=[], sources=['keshet-govmap'],
        story_question='katzrin/keshet-school-transport:family'))
    return record


def apply(db):
    release = load(HERE / 'release.json')
    receipt = 'katzrin-narratives/release.json'
    raw = (HERE / 'release.json').read_text()
    prior = db.execute('SELECT payload_json FROM research_results WHERE name=?', (receipt,)).fetchone()
    if prior:
        if prior[0] != raw:
            raise ValueError('Rebuild to install a revised Katzrin narrative release')
        return
    review = load(REVIEW / 'review.json')
    for name, expected in {**review['validation']['initial_files'], **review['validation']['independent_files']}.items():
        if digest(REVIEW / name) != expected:
            raise ValueError('Katzrin narrative review changed: ' + name)
    files = sources(db, release, review)
    pack = json.loads(db.execute('SELECT pack FROM resident_geography WHERE city=?', (CITY,)).fetchone()[0])
    growth, = (q for q in pack['questions'] if q['id'] == 'growth')
    if set(growth['features']) != {'plan-תמל/ 1032', 'plan-תמל/ 1035'}:
        raise ValueError('The mapped housing comparison must use both approved plan boundaries')
    growth['separate_plan_boundaries'] = True
    add_transport(db, release['school_transport'], files, pack)
    db.execute('UPDATE resident_geography SET pack=? WHERE city=?', (encode(pack), CITY))
    for q in release['questions']:
        record, = db.execute('''SELECT r.milestone FROM records r JOIN issues i ON i.id=r.issue
                WHERE r.id=? AND r.issue=? AND i.city=? AND r.is_decision AND r.original_live''',
                             (q['record'], q['issue'], CITY)).fetchone()
        parts = []
        for bit in q['parts']:
            citations = []
            for key, pages in bit['cites'].items():
                source = files[key]
                if not set(pages) <= set(source['reviewed_pages']):
                    raise ValueError('Citation is outside the reviewed pages: ' + key)
                citations.append({k: v for k,v in source.items() if k != 'reviewed_pages'} | {'pages':pages})
            parts.append(dict(basis=bit['basis'], text=bit['text'], kind='source_update',
                              refs=bit['refs'], sources=citations))
        parts[0]['map_question'] = dict(id=q['map'], title=q['map_label'])
        refs = list(dict.fromkeys(ref for part in parts for ref in part['refs']))
        if record not in refs or any(not db.execute('SELECT 1 FROM milestones WHERE id=?',(ref,)).fetchone() for ref in refs):
            raise ValueError('A linked decision or cited milestone is missing for ' + q['id'])
        records = encode([q['record']])
        db.execute('INSERT INTO questions VALUES(?,?,?,?,?,?,?,?,?)',
                   (q['id'], CITY, q['issue'], 'resident', q['title'],
                    '\n\n'.join(p['text'] for p in parts), encode(parts), records, encode(refs)))
        db.execute('INSERT INTO menu_questions VALUES(?,?,?,?,?,?,?,?,?)',
                   (CITY, 'question', q['id'], q['title'], 'resident', q['rank'], q['terms'], records, '{}'))
        qnode = 'q:' + q['id']
        node(db, qnode, 'question', q['title'])
        edge(db, q['issue'], qnode, record, 'החלטה שנוגעת לשאלה', 'החלטה מתוך פרוטוקול המליאה')
        for part in parts:
            for s in part['sources']:
                edge(db, q['issue'], qnode, 'doc:'+s['sha'], part['basis'], part['text'])
    for name, path in [('release.json', HERE/'release.json'), ('review.json', REVIEW/'review.json'),
                       ('map-validation.json', HERE/'evidence/map-validation.json')]:
        db.execute('INSERT INTO research_results VALUES(?,?,?)',
                   ('katzrin-narratives/'+name, digest(path), path.read_text()))
