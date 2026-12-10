"""Publish independently reviewed comparisons across existing municipal decision topics."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVIEW = HERE.parents[2] / 'municipal_website/verification/katzrin-narratives'
PREFIX = 'katzrin-narratives/cross-topic/'


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def publish_story(db, city, item, catalog, map_questions):
    # Keep topic timelines intact. A story is a set of documented comparisons,
    # and every paragraph links only to the council decisions it actually cites.
    qid, scenario = item['question'], item['scenario']
    records = {}
    parts = []
    locators = defaultdict(set)
    doc_edges = []
    for part in item['parts']:
        refs, citations = [], []
        for locator in part['sources']:
            key, pages = locator['key'], locator['pages']
            source = catalog[key]
            if not set(pages) <= set(source['pages']):
                raise ValueError('Unreviewed source page: ' + key)
            locators[key].update(pages)
            citations.append(dict(sha=source['sha'], title=source['title'], publisher=source['publisher'],
                                  url=source['url'], pages=pages, copy_label='העותק שנבדק'))
            doc_edges.append(('doc:' + source['sha'], part['heading'], part['text']))
        for stage in part['stages']:
            row = db.execute('''SELECT r.id, r.issue, m.sha FROM records r JOIN issues i ON i.id=r.issue
                        JOIN milestones m ON m.id=r.milestone AND m.record=r.id
                        WHERE r.milestone=? AND r.original_live=1 AND r.is_decision=1 AND i.city=?''',
                             (stage, city)).fetchone()
            if not row or row[2] not in {c['sha'] for c in citations}:
                raise ValueError('Unpublished or uncited decision: ' + stage)
            if row[0] in records:
                raise ValueError('Decision listed twice: ' + row[0])
            records[row[0]] = (row[1], stage, part['text'])
            refs.append(stage)
        if not refs or not citations:
            raise ValueError('Missing evidence or decision for ' + part['heading'])
        answer_part = dict(kind='source_update', basis=part['heading'], text=part['text'], refs=refs, sources=citations)
        if 'table' in part:
            answer_part['table'] = part['table']
        if 'map_question' in part:
            mapped = map_questions[part['map_question']]
            answer_part['map_question'] = dict(id=mapped['id'], title=mapped['title'])
        if 'service_link' in part:
            action = part['service_link']
            if action['key'] not in {ref['key'] for ref in part['sources']}:
                raise ValueError('Service link must be supported by this paragraph')
            answer_part['service_link'] = dict(label=action['label'], url=catalog[action['key']]['url'])
        parts.append(answer_part)
    topics = dict.fromkeys(issue for issue, _, _ in records.values())
    if len(topics) < 2 or len(locators) < 2:
        raise ValueError('Story requires different decision topics and original sources: ' + scenario)
    lead_issue = next(iter(topics))
    db.execute('INSERT INTO research_scenarios VALUES(?,?,?,?,?,?,?)',
               (scenario, city, lead_issue, item['title'], 'השוואה בין החלטות ומסמכי ביצוע', item['summary'], item['limitation']))
    for key, pages in locators.items():
        src = catalog[key]
        db.execute('INSERT INTO scenario_sources VALUES(?,?,?,?,?,?)', (scenario, src['sha'], src['title'],
                   src['publisher'], 'עותק מקורי בארכיון המחקר', ', '.join(map(str, sorted(pages))) or src['title']))
    text = '\n\n'.join([item['summary'], *(p['text'] for p in parts), item['limitation'], item['action']])
    members = encode(list(records))
    db.execute('INSERT INTO questions VALUES(?,?,?,?,?,?,?,?,?)',
               (qid, city, lead_issue, 'resident', item['title'], text, encode(parts), members,
                encode([ref for part in parts for ref in part['refs']])))
    db.execute('INSERT INTO scenario_question_index VALUES(?,?,?,?,?)',
               (qid, scenario, 'resident', item['order'], item['terms']))
    graph_node = 'q:' + qid
    detail = dict(graph_entity=graph_node, cross_topic_story='research:' + scenario,
                  summary=item['summary'], limitation=item['limitation'], action=item['action'])
    db.execute('INSERT INTO menu_questions VALUES(?,?,?,?,?,?,?,?,?)',
               (city,'question',qid,item['title'],'resident',item['rank'],item['terms'],members,encode(detail)))
    db.execute('INSERT INTO nodes VALUES(?,?,?,?)', (graph_node, city, 'question', item['title']))
    for issue, stage, explanation in records.values():
        db.execute('INSERT INTO edges VALUES(?,?,?,?,?)',
                   (issue, graph_node, stage, 'החלטה בסיפור', explanation))
    for other, role, explanation in doc_edges:
        db.execute('INSERT INTO edges VALUES(?,?,?,?,?)', (lead_issue, graph_node, other, role, explanation))
    db.execute('INSERT INTO published_cross_topic_stories VALUES(?,?)', (scenario, qid))


def apply(db):
    def read(path):
        return json.loads(path.read_bytes())

    publication = HERE / 'edition.json'
    validation = REVIEW / 'cross-topic-validation.json'
    review = read(validation)
    files = {publication.name: publication, validation.name: validation}
    files.update({name: REVIEW / name for name in review['receipts']})
    digests = {name: sha256(path.read_bytes()).hexdigest() for name, path in files.items()}
    if review['edition_sha256'] != digests[publication.name] or any(digests[k] != v for k,v in review['receipts'].items()):
        raise ValueError('Reviewed cross-topic edition or its evidence has changed')
    existing = dict(db.execute('SELECT name,sha256 FROM research_results WHERE name LIKE ?', (PREFIX + '%',)))
    if existing:
        if existing != {PREFIX + name: value for name, value in digests.items()}:
            raise ValueError('The attached research database has a different cross-topic edition')
        return
    edition = read(publication)
    catalog = edition['sources']
    for key, source in catalog.items():
        row = db.execute('SELECT path,original_url FROM sources WHERE sha=?', (source['sha'],)).fetchone()
        if not row or row[1] != source['url'] or sha256(Path(row[0]).read_bytes()).hexdigest() != source['sha']:
            raise ValueError('Original copy differs: ' + key)
    if set(review['items']) != {s['key'] for s in edition['stories']}:
        raise ValueError('Incomplete story review')
    db.execute('''CREATE TABLE IF NOT EXISTS published_cross_topic_stories(
                  scenario TEXT PRIMARY KEY REFERENCES research_scenarios(id),
                  lead_question TEXT NOT NULL UNIQUE REFERENCES questions(id))''')
    geo = db.execute('SELECT pack FROM resident_geography WHERE city=?', (edition['city'],)).fetchone()
    map_questions = {q['id']: q for q in json.loads(geo[0])['questions']} if geo else {}
    for story in edition['stories']:
        check = review['items'][story['key']]
        if check['result'] not in ('confirmed', 'corrected') or check['final'] != story:
            raise ValueError('Independent review missing: ' + story['key'])
        publish_story(db, edition['city'], story, catalog, map_questions)
    for name, path in files.items():
        db.execute('INSERT INTO research_results VALUES(?,?,?)', (PREFIX + name, digests[name], path.read_text()))
