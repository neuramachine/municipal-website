"""Apply a reviewed address edition to the matching live votes, in memory."""
from hashlib import sha256
import json
from pathlib import Path

from .place_connections import SOURCES, _catalogue, _source_check


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(',', ':')).encode()).hexdigest()


def prior_revision(features, review):
    # File locations vary between checkouts. Source digests, roles and geometry
    # must match even when the decision number was reused.
    return fingerprint([[{k: v for k, v in f.items() if k != 'source_path'} for f in features], review])


def load_revisions(path, data):
    """Keep earlier releases reproducible. A supplement can revise a specific
    scope layer only when its reviewed predecessor still matches exactly."""
    path = path.with_name('address-revisions.json')
    if not path.is_file():
        return
    revision = json.loads(path.read_bytes())
    if revision['city'] != data['city']:
        raise ValueError('Different municipality in address revisions')
    for key, geometry in revision['geometry'].items():
        if data['geometry'].setdefault(key, geometry) != geometry:
            raise ValueError('Reused geometry identifier: '+key)
    for rid, change in revision['records'].items():
        previous = data['records'].get(rid)
        if previous is None:
            if 'supersedes' not in change:
                data['records'][rid] = change
        elif change.get('supersedes') == fingerprint(previous):
            edits = change.pop('reference_edits')
            references = [dict(f, **edits.get(f['id'], {})) for f in previous['references']
                          if edits.get(f['id'], {}) is not None]
            references.extend(change.pop('add_references'))
            previous.update(change, references=references)
    data['full_shapes'] = revision.get('full_shapes', {})


def apply_address_updates(db, edition):
    city = edition['city']
    folder = city.removeprefix('municipality-')
    if not folder or Path(folder).name != folder or folder == '..':
        return
    path = SOURCES / folder / 'address-updates.json'
    if not path.is_file():
        return
    data = json.loads(path.read_bytes())
    if data['city'] != city:
        raise ValueError('Different municipality in address review')
    load_revisions(path, data)
    catalogue = _catalogue(city)
    if not catalogue:
        return
    current = _source_check(db, city)
    records = edition['records']
    accepted = edition['address_updates'] = {}
    for rid, change in data['records'].items():
        vote = db.execute('''SELECT m.id, m.sha, m.pages, m.heading, s.original_url
            FROM records r JOIN issues i ON i.id=r.issue
            JOIN milestones m ON m.record=r.id AND m.id=r.milestone JOIN sources s ON s.sha=m.sha
            WHERE i.city=? AND r.id=? AND r.is_decision=1 AND r.original_live=1''', (city, rid)).fetchone()
        if not vote or dict(stage=vote[0], sha=vote[1], pages=json.loads(vote[2]),
                            title=vote[3], url=vote[4]) != change['vote']:
            continue
        old = records.get(rid, [])
        review = catalogue['records'].get(rid)
        if prior_revision(old, review) != change['prior_revision']:
            continue
        if review and not all(current(g['source']) for g in review['groups']):
            continue
        items = [f for f in old if f['id'] not in change['remove']]
        for f in items:
            f.update(change['captions'].get(f['id'], {}))
            if 'full_shape' in f:
                f['geometry'] = data['geometry'][f.pop('full_shape')]
                f.pop('local_clipped', None)
        # Keep optional context out of the default map, detail links, questions
        # and automatic nearby layers. It has an explicit owner and opt-in UI.
        for f in change['references']:
            f['geometry'] = data['geometry'][f['id']]
            if f['use'] != 'optional':
                items.append(f)
        records[rid] = items
        rule = edition['decisions'].setdefault(rid, dict(layers=[], background={}, specific={}))
        rule['note'] = change['note']
        if change.get('layer') and not items:
            rule.update(layers=[], background={}, specific={})
        accepted[rid] = change

    # A plan used for questions and background layers can also have been
    # cropped. Only restore the reviewed objects, never all overlapping sites.
    for key, binding in data.get('full_shapes', {}).items():
        for table, flag, digest in ((edition['features'], 'local_clipped', 'feature'),
                                    (edition['atlas']['objects'], 'clipped', 'layer')):
            item = table.get(key)
            if item and item.get(flag) and fingerprint(item) == binding[digest]:
                item['geometry'] = data['geometry'][binding['shape']]
                item.pop(flag)


def finish_addresses(edition, places):
    for rid, change in edition.get('address_updates', {}).items():
        info = places['record_info'][rid]
        info.update(review_state='reviewed', finding=change['finding'], note=change['note'])
        items = places['records'][rid]
        if 'unlocated_subject' in change:
            info['unlocated_subject'] = change['unlocated_subject']
            for item in items:
                if item['fallback']:
                    item['limit'] = change['note']
        for item in items:
            detail = change.get('unplaced', {}).get(item['site_id'])
            if detail and not item['object']:
                item.update(detail)
        if 'layer' in change:
            info['context_layer'] = dict(change['layer'], places=[
                p for p in items if p.get('use') == 'optional'])
            items[:] = [p for p in items if p.get('use') != 'optional']
        if 'text' in change:
            items[:] = [p for p in items if not p['fallback']]
            items.append(dict(change['text'], object=None, orientation_only=True, fallback=False,
                              evidence=info['source']))
        if not items:
            raise ValueError('Missing decision place list for '+rid)
