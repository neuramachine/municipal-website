"""Join reviewed place references to decisions, independent of map coverage."""
import json
from pathlib import Path

SOURCES = Path(__file__).resolve().parent / 'local_sources'


def _catalogue(city):
    folder = city.removeprefix('municipality-')
    if not folder or Path(folder).name != folder or folder == '..':
        return
    path = SOURCES / folder / 'place-connections.json'
    if not path.is_file():
        return
    catalogue = json.loads(path.read_bytes())
    if catalogue['city'] != city:
        raise ValueError('Place catalogue belongs to a different municipality')
    return catalogue


def _source_check(db, city, *, require_archive=False):
    stages = {mid:(digest, url) for mid, digest, url in db.execute('''
        SELECT m.id, m.sha, s.original_url FROM milestones m
        JOIN issues i ON i.id=m.issue JOIN sources s ON s.sha=m.sha WHERE i.city=?''', (city,))}

    def current(citation):
        if 'stage' in citation and stages.get(citation['stage']) != (citation['sha'], citation['url']):
            return False
        # Some text-only research citations live outside the map archive.
        # A new location assignment, however, requires archived evidence.
        if require_archive and 'stage' not in citation and citation.get('sha') and not db.execute(
                'SELECT 1 FROM sources WHERE sha=? AND original_url=?',
                (citation['sha'], citation['url'])).fetchone():
            return False
        return all(current(extra) for extra in citation.get('also', []))
    return current


def apply_reviewed_locations(db, edition):
    """Use the same verified assignments for the decision API and the timeline."""
    city = edition['city']
    catalogue = _catalogue(city)
    if not catalogue:
        return
    reviews = {rid: row for rid, row in catalogue['records'].items() if row.get('locations')}
    if not reviews:
        return
    current = _source_check(db, city, require_archive=True)
    records = edition['records']
    # Reuse only the mapped feature. The other vote's role, date and sources
    # cannot establish this decision's connection to it.
    features = {(f['id'], f['source_sha']): f for row in records.values() for f in row if f.get('source_sha')}
    for rid, review in reviews.items():
        if rid not in records or not current(review['source']):
            continue
        vote = db.execute('''SELECT m.id, m.pages FROM milestones m JOIN records r
            ON r.id=m.record AND r.milestone=m.id WHERE r.id=? AND r.is_decision=1 AND r.original_live=1''',
                          (rid,)).fetchone()
        if not vote or vote[0] != review['source']['stage'] or json.loads(vote[1]) != review['source']['pages']:
            continue
        mentions = {p['site_id']: g['source'] for g in review['groups'] for p in g['places']}
        bindings = review['locations']
        if not all(current(c) for c in mentions.values()) or not all(current(b) for b in bindings):
            continue
        if any((b['id'], b['source_sha']) not in features or not db.execute(
                'SELECT 1 FROM sources WHERE sha=?', (b['source_sha'],)).fetchone() for b in bindings):
            continue
        mapped = []
        replaced = set()
        for binding in bindings:
            key = binding['id']
            source = mentions[binding['mention']]
            feature = features[key, binding['source_sha']]
            fields = ('id', 'kind', 'geometry', 'provider', 'source_sha', 'map_url', 'viewer_url',
                      'map_symbol', 'local_clipped')
            place = {k: feature[k] for k in fields if k in feature}
            links = [dict(label=f'פרוטוקול ההחלטה · עמ׳ {p}', href=source['url']+f'#page={p}')
                     for p in source['pages']]
            links.extend(dict(label=c['label'], href=c['url']+'#page='+str(c['page']))
                         for c in binding.get('also', []))
            place.update(name_he=binding['name_he'], limit_he=binding['limit_he'], role_links=links,
                         orientation_only=binding['orientation_only'], mention_id=binding['mention'])
            if binding.get('symbol'):
                place['map_symbol'] = binding['symbol']
                edition['atlas'].setdefault('record_symbols', {}).setdefault(rid, {})[key] = binding['symbol']
            mapped.append(place)
            replaced.update((key, binding.get('replaces')))
        records[rid] = mapped + [f for f in records[rid] if f['id'] not in replaced]
        edition['decisions'][rid]['note'] = review['map_note']


def connect_places(db, city, pack, places):
    """Keep the original map objects. Text references never supply coordinates."""
    catalogue = _catalogue(city)
    if not catalogue:
        return
    current = _source_check(db, city)
    rows = db.execute('''SELECT r.id, m.id, m.sha, m.pages, m.heading, s.original_url
        FROM records r JOIN issues i ON i.id=r.issue
        JOIN milestones m ON m.id=r.milestone AND m.record=r.id
        JOIN sources s ON s.sha=m.sha
        WHERE i.city=? AND r.is_decision=1 AND r.original_live=1 ORDER BY r.id''', (city,))
    # Start from the published votes. A missing location row must not hide a vote.
    records = places['records']
    info = places['record_info'] = {}
    for rid, stage, sha, raw_pages, title, url in rows:
        source = dict(stage=stage, sha=sha, pages=json.loads(raw_pages), url=url)
        listed = records.setdefault(rid, [])
        for item in listed:
            item.update(role='orientation' if item['orientation_only'] else 'mapped_reference', fallback=False)
            identity = catalogue.get('identities', {}).get(item['site_id'])
            if identity:
                item.update(identity)
        review = catalogue['records'].get(rid)
        state = 'existing' if listed else 'unreviewed'
        if review:
            # A reused record ID alone is insufficient to carry a judgment forward.
            if review['source'] != source or not all(current(g['source']) for g in review['groups']):
                state = 'source_changed'
            else:
                state = 'reviewed'
                for group in review['groups']:
                    citation = group['source']
                    for site in group['places']:
                        # A later geographic edition can cover an already researched
                        # site. Merge by an explicit verified identity, never proximity.
                        existing = next((item for item in listed if site['site_id'] in
                                         (item['site_id'], item.get('entity_id'), item.get('mention_id'))), None)
                        connection = dict(site, role=group['role'], limit=group['limit'],
                                          source_url=citation['url'], sha=citation.get('sha'), evidence=citation)
                        if existing:
                            existing.setdefault('connections', []).append(connection)
                        else:
                            listed.append(dict(connection, object=None, orientation_only=True, fallback=False))
        metadata = dict(title=title, source=source, review_state=state)
        if state == 'reviewed':
            metadata.update(review_ids=review['review_ids'], finding=review['finding'], note=review['note'])
            for field in ('unlocated_subject', 'non_site_context', 'uncertain_mentions'):
                if field in review:
                    metadata[field] = review[field]
        if not listed:
            # A jurisdiction is a useful last resort. It does not locate the work
            # at the council offices and carries no site or building geometry.
            listed.append(dict(site_id=city, name=pack['name'], kind='municipality',
                               object=None, role='municipality_default', fallback=True,
                               orientation_only=True, source_url=url, sha=sha, evidence=source,
                               limit='תחום הרשות להתמצאות בלבד. לא זוהה מיקום מסוים להחלטה.'))
        info[rid] = metadata
