"""Read source-reviewed map bindings for the research site, in its ten-city scope."""
import json
import re
import sqlite3
from contextlib import closing
from urllib.parse import urlencode

from municipal_intelligence_refresh import corpus_api


def connect():
    db = sqlite3.connect(corpus_api.GRAPH.as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


def overview(city):
    with connect() as db:
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('decision_map_overviews','decision_map_offices')")}
        if 'decision_map_overviews' not in tables:
            return None
        row = db.execute('SELECT payload FROM decision_map_overviews WHERE city=?', (city,)).fetchone()
        if not row:
            return None
        result = json.loads(row[0])
        if 'decision_map_offices' in tables:
            office = db.execute('SELECT payload FROM decision_map_offices WHERE city=?', (city,)).fetchone()
            if office:
                result['municipal_office'] = json.loads(office[0])
    return result


def selection(params, data, city_overview):
    """A typed record may open inside a story without selecting a timeline event."""
    if not city_overview or params.get('view') != 'records':
        return params
    rid = params.get('record')
    if not rid or not any(r['id'] == rid and r['municipality_id'] == params['municipality'] for r in data['episodes']):
        return params
    scope = params.get('scope', '')
    if scope.startswith('history:'):
        story_id = scope[len('history:'):]
        story = next((s for s in data['topic_graph']['scenarios'] if s['id'] == story_id and s['municipality_id'] == params['municipality']), None)
        if story:
            if any(e['id'] == params.get('event') for e in story['events']):
                return params
            if not any(e['source_episode_id'] == rid for e in story['events']):
                return params
    elif scope and scope != 'record:' + rid:
        return params
    return {**params, 'scope': 'record:' + rid, 'record': rid, 'history': '', 'event': ''}


def bindings(data, city, record_ids=None, place_id=None):
    # Bind the saved judgment to the selected public record and its original
    # evidence occurrence/hash. A revised or removed source loses the binding.
    sql = '''SELECT b.*, f.payload AS feature FROM decision_map_bindings b
             LEFT JOIN decision_map_features f ON f.id=b.feature_id WHERE b.city=?'''
    args = [city]
    if record_ids is not None:
        if not record_ids:
            return []
        sql += ' AND b.record_id IN (' + ','.join('?' for _ in record_ids) + ')'
        args.extend(record_ids)
    if place_id:
        sql += ' AND b.id=?'
        args.append(place_id)
    episodes = {r['id']: r for r in data['episodes'] if r['municipality_id'] == city}
    evidence = {e['id']: e for e in data['evidence']}
    found = []
    with connect() as db:
        for row in db.execute(sql+' ORDER BY b.id', args):
            rid, eid = row['record_id'], row['evidence_id']
            ev = evidence.get(eid, {})
            if rid not in episodes or eid not in episodes[rid]['evidence_ids'] or ev.get('document_sha256') != row['sha256']:
                continue
            meta = json.loads(row['place'])
            if meta['page'] not in ev['physical_pages']:
                continue
            # An event program can locate a venue without locating the action
            # in the minutes. Keep the reviewed venue available by its own ID.
            if not place_id and meta.get('precision') == 'event_context':
                continue
            feature = json.loads(row['feature']) if row['feature'] else None
            if feature:
                feature.update(limit_he=meta['limit_he'], review_id=row['id'])
                # A single address may represent a campus in one decision and
                # a building in another. Keep this label on its source binding.
                if meta.get('map_label_he'):
                    feature['name_he'] = meta['map_label_he']
            record = episodes[rid]
            route = '/?' + urlencode({'research': 1, 'municipality': city, 'view': 'records', 'record': rid, 'scope': 'record:' + rid})
            mention = {'record_id': rid, 'date': record.get('date'), 'title_he': data['hebrew_presentation']['records'][rid]['subject'],
                       'role_he': meta['limit_he'], 'source_refs': [eid], 'href': route, 'physical_page': meta['page'],
                       'quote_he': meta['quote_he'],
                       'source_href': '/municipalities/api/source?' + urlencode({'id':eid,'raw':'1','research':'1'}) + '#page=' + str(meta['page'])}
            if meta.get('location_source_url'):
                mention['location_source_url'] = meta['location_source_url']
            found.append({**meta, 'id':row['id'],'municipality_id':city,'record_count':1,'record_ids':[rid],
                          'mentions':[mention], 'features':[feature] if feature else [], 'aliases':meta.get('aliases', [])})
    return found


def place(identifier, data):
    with connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='decision_map_bindings'").fetchone():
            return None
        row = db.execute('SELECT city FROM decision_map_bindings WHERE id=?', (identifier,)).fetchone()
    return next(iter(bindings(data, row[0], place_id=identifier)), None) if row else None


def search(value, query, city, data):
    if not city or not overview(city):
        return value
    words = lambda text: re.findall(r'\w+', text.casefold())
    terms = words(query)
    # A shared name can occur in several records. Group only identical
    # reviewed feature IDs. Two different places with one name stay separate.
    grouped = {}
    for place in bindings(data, city):
        tokens = words(' '.join([place['name_he'],place['municipality_he'],*place['aliases']]))
        if not all(any(t == w if t.isdigit() else t in w for w in tokens) for t in terms):
            continue
        feature_id = place['features'][0]['id'] if place['features'] else place['id']
        existing = grouped.get(feature_id)
        if existing is None:
            grouped[feature_id] = place
        elif place['record_ids'][0] not in existing['record_ids']:
            existing['record_ids'].extend(place['record_ids'])
            existing['mentions'].extend(place['mentions'])
            existing['record_count'] = len(existing['record_ids'])
    listed = {f['id'] for p in value['places'] for f in p['features']}
    value['places'].extend(place for fid, place in grouped.items() if fid not in listed)
    value['count'] = len(value['places'])
    return value


def administrative_scope(graph, rid):
    # An untagged geographic project must not inherit a city-hall pin merely
    # because the map index has no geometry for it yet.
    parents = {n['id']:n.get('parent_id') for n in graph['nodes']}
    topics = {t for a in graph['assignments'] if a['episode_id']==rid for t in a['topic_ids']}
    roots = set()
    for topic in topics:
        visited = set()
        while topic in parents and parents[topic] and topic not in visited:
            visited.add(topic)
            topic = parents[topic]
        roots.add(topic)
    return bool(roots) and roots.issubset({'administration','employment','finance'})


def reviewed_no_site(data, city, record_ids):
    """Every selected record must have a no-site review of its current source."""
    wanted = set(record_ids)
    refs = {(r['id'], eid) for r in data['episodes'] if r['id'] in wanted and r['municipality_id'] == city
            for eid in r['evidence_ids']}
    hashes = {e['id']: e.get('document_sha256') for e in data['evidence']}
    with connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='decision_map_no_site'").fetchone():
            return False
        rows = db.execute('SELECT record_id,evidence_id,sha256 FROM decision_map_no_site WHERE city=?', (city,))
        confirmed = {rid for rid, eid, digest in rows if (rid, eid) in refs and digest and hashes.get(eid) == digest}
    return bool(wanted) and wanted == confirmed


def context(current, params, data, city_overview):
    if not city_overview:
        return current
    current['municipality_overview'] = current.get('municipality_overview') or {
        key:value for key,value in city_overview.items() if key != 'municipal_office'}
    record_ids = current['record_ids']
    additions = bindings(data, params['municipality'], record_ids)
    current['places'].extend(additions)
    # With a precise protocol-linked plan or parcel, a second, much broader
    # neighborhood should remain selectable without forcing the initial zoom out.
    default_features = {}
    for rid in record_ids:
        places = [p for p in additions if rid in p['record_ids'] and p['features']]
        boundaries = [p for p in places if p['kind'] in {'plan','parcel'}]
        for p in boundaries or places:
            feature = p['features'][0]
            default_features.setdefault(feature['id'], p['id'])
    title = data['hebrew_presentation']['records'][record_ids[0]]['subject'] if len(record_ids) == 1 else ''
    current['decision_map'] = {'default_places':list(default_features.values()), 'city_he':city_overview['name_he'],
                               'record_title_he':title,'selected_records':len(record_ids)}
    if record_ids and not current['places']:
        single = len(record_ids) == 1
        if single:
            current['decision_map']['administrative_scope'] = administrative_scope(data['topic_graph'], record_ids[0])
        if single or current.get('research_geography', {}).get('selection_kind') == 'history':
            current['decision_map']['reviewed_no_site'] = reviewed_no_site(data, params['municipality'], record_ids)
    if city_overview.get('municipal_office'):
        # A civic landmark is a navigation reference. Never attach it to a
        # decision's evidence, list of places, source search, or graph.
        current['decision_map']['municipal_office'] = city_overview['municipal_office']
    # Respect existing independently reviewed question/layer choices.
    if not current['layers'] and not current.get('citizen_question'):
        contextual_layers = {'parcel':'cadaster','plan':'planning','neighborhood':'neighborhoods'}
        types = {contextual_layers.get(p['kind']) for p in additions if p['id'] in default_features.values()}
        current['layers'] = [layer for layer in current['available_map_layers'] if layer['id'] in types]
    return current
