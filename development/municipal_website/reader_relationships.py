"""Resolve reviewed definitions at export, then check the actual published graph."""
from hashlib import sha256
import json
from pathlib import Path

EDITION = Path(__file__).with_name('data') / 'reader-relationships.json'


def definitions():
    return json.loads(EDITION.read_bytes())


def unique(rows, key, name):
    index = {}
    for row in rows:
        identity = key(row)
        if not identity or identity in index:
            raise ValueError(f'Duplicate or empty {name}: {identity}')
        index[identity] = row
    return index


def complete_topics(graph):
    nodes = unique(graph['nodes'], lambda n:n['id'], 'topic')
    used = {key for field in ('assignments','scenarios') for row in graph[field] for key in row['topic_ids']}
    for topic in definitions()['topics']:
        if topic['id'] in used and topic['id'] not in nodes:
            graph['nodes'].append(topic)
    check_topics(graph)


def check_topics(graph, cities=None):
    nodes = unique(graph['nodes'], lambda n:n['id'], 'topic')
    labels = set()
    for key, node in nodes.items():
        if node['kind'] not in ('topic','category','entity'):
            raise ValueError(f'Unknown topic type: {key}')
        label = (node.get('municipality_id'),node.get('parent_id'),node.get('label_he') or node.get('label'))
        if not label[2] or label in labels:
            raise ValueError(f'Missing or duplicate topic label: {key}')
        labels.add(label)
        seen = set()
        while node.get('parent_id'):
            if node['id'] in seen or node['parent_id'] not in nodes:
                raise ValueError(f'Cyclic or missing parent: {key}')
            seen.add(node['id'])
            node = nodes[node['parent_id']]
        if node['kind'] != 'category':
            raise ValueError(f'No category for topic: {key}')
    for field in ('assignments','scenarios'):
        for item in graph[field]:
            city = item.get('municipality_id') or (cities or {}).get(item.get('episode_id'))
            for key in item['topic_ids']:
                node = nodes.get(key)
                if not node:
                    raise ValueError(f'Unresolved topic {key} on {item["id"]}')
                while node:
                    if city and node.get('municipality_id') not in (None,city):
                        raise ValueError(f'Wrong city for topic {key} on {item["id"]}')
                    node = nodes.get(node.get('parent_id'))


def fingerprint(row):
    return sha256(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def project_geography(pack, titles):
    # A later map update can supersede a geometry without superseding a
    # resident question. Apply a reviewed answer only to the reviewed revision.
    reviewed = {(r['city'],r['id']):r for r in definitions()['map_answers']}
    for row in pack['questions']:
        entry = reviewed.get((pack['city'],row['id']))
        if entry and fingerprint(row) == entry['previous']:
            # Private exports also carry a local filename or cached-copy URL.
            if not all({key:value for key,value in pack['sources'].get(k,{}).items()
                        if key not in ('file','copy')} == v for k,v in entry['bindings'].items()):
                raise ValueError('Map source changed since answer review')
            row.update(entry['content'])
        if entry and all(row.get(k)==v for k,v in entry['content'].items()):
            for key, link in entry['citations'].items():
                if not all(pack['sources'][key].get(k)==v for k,v in entry['bindings'][key].items()):
                    raise ValueError('Different map source for reviewed citation')
                pack['sources'][key].update(link)
        if row['id'] in titles and row['title'] != titles[row['id']]:
            raise ValueError(f'Conflicting map question: {row["id"]}')


def check_questions(timeline, geography, presentation, *, prepare=False):
    city = geography['city']
    local = lambda rows: (r for r in rows if r.get('city',city)==city)
    menu = unique(local(timeline['menu_questions']), lambda r:(r['kind'],r['id']), 'menu question')
    tables = {
        'question':local(timeline['questions']),
        'map-question':geography['questions'],
        'renter-question':geography['renters'],
        'council-question':(q for issue in local(timeline['issues']) for q in issue.get('council_questions',[])),
    }
    destinations = {kind:unique(rows,lambda r:r['id'],kind) for kind,rows in tables.items()}
    for (kind,key), entry in menu.items():
        if entry['detail'].get('awaiting_source_review'):
            continue
        if kind in ('comparison-question','service-question'):
            # These two types own their answers in the menu itself.
            if not entry['detail'].get('answer'):
                raise ValueError(f'Empty answer: {kind} {key}')
            continue
        target = destinations.get(kind,{}).get(key)
        if not target or target['title'] != entry['title']:
            raise ValueError(f'Question destination mismatch: {kind} {key}')
    for row in destinations['question'].values():
        for part in row.get('parts',[]):
            link = part.get('map_question')
            if link and link['id'] not in destinations['map-question']:
                raise ValueError(f'Unresolved map link on {row["id"]}')
    for entry in definitions()['map_answers']:
        if entry['city'] != city or entry['id'] not in destinations['map-question']:
            continue
        row = destinations['map-question'][entry['id']]
        if any(row.get(k)!=v for k,v in entry['content'].items()):
            raise ValueError(f'Unreviewed map answer revision: {row["id"]}')
        for key, fields in entry['citations'].items():
            if any(geography['sources'][key].get(k)!=v for k,v in fields.items()):
                raise ValueError(f'Unreviewed source version: {key}')
    for row in destinations['map-question'].values():
        for source in row.get('sources',[]):
            entry = geography['sources'].get(source,{})
            if entry.get('sha') and entry.get('pages') and entry['sha'] not in timeline['source_copies']:
                raise ValueError(f'Unknown archived map source: {source}')
        if row.get('story_question') and row['story_question'] not in destinations['question']:
            raise ValueError(f'Unresolved story on {row["id"]}')
    # Subject labels are title-bound review receipts, never alternate question
    # definitions. Preserve inactive receipts separately without reclassifying.
    subjects = presentation.get('question_subjects',{}).get(city,{})
    for kind, items in subjects.items():
        for key, binding in list(items.items()):
            entry = menu.get((kind,key))
            if entry and entry['title'] != binding[0]:
                if not prepare:
                    raise ValueError(f'Conflicting active subject title: {kind} {key}')
                inactive = presentation.setdefault('inactive_question_subjects',{}).setdefault(city,{})
                inactive.setdefault(kind,{})[key] = items.pop(key)
    return len(menu)
