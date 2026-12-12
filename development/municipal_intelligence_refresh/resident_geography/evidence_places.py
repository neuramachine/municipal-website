"""A read-only view of reviewed decision places and nearby published map objects."""

import json
from hashlib import sha256
from itertools import chain

from pyproj import Transformer
from shapely import from_wkt, to_wkt, union_all
from shapely.geometry import Point, box, shape
from shapely.ops import transform


def archived_layer(db, pack, filename):
    digest = pack.get('checks', {}).get('sources/' + (filename or ''))
    if digest:
        row = db.execute("SELECT payload_json FROM research_results WHERE name LIKE 'resident-geography/%' AND sha256=? LIMIT 1",
                         (digest,)).fetchone()
        if row and sha256(row[0].encode()).hexdigest() == digest:
            return json.loads(row[0])
    return {}


def context_areas(db, pack, project):
    """Read whole archived layer extracts, including features omitted from the question menu."""
    result = {}
    for source, prefix, id_field, name_field in (('zones', 'zone-', 'objectId', 'fname'),
                                                ('plans', 'plan-', 'pl_number', 'pl_name')):
        filename = pack.get('sources', {}).get(source, {}).get('file')
        for item in archived_layer(db, pack, filename).get('features', []):
            properties = item['properties']
            if source == 'zones' and properties.get('setl_name') != pack['name']:
                continue
            area = transform(project, shape(item['geometry']))
            if not area.is_empty and area.is_valid and area.geom_type in ('MultiPolygon', 'Polygon'):
                key = prefix + str(properties[id_field])
                result[key] = (area, properties[name_field], source)
    return result


def scheduled_stops(db, pack, project):
    saved = archived_layer(db, pack, 'transit.json')
    if not saved or 'transit' not in pack['sources']:
        return {}, None
    services = {service for day in saved['services'].values() for service in day}
    active = {stop for trip, stop, _ in saved['calls'] if saved['trips'][trip][1] in services}
    stops = {}
    for key in active:
        row = saved['stops'][key]
        if row.get('location_type') in (None, '', '0', 0):
            xy = project(float(row['stop_lon']), float(row['stop_lat']))
            stops['stop-' + key] = (Point(*xy), row['stop_name'], row['stop_code'])
    bbox = saved.get('bbox_wgs84')
    coverage = transform(project, box(*bbox)) if bbox and len(bbox) == 4 else None
    return stops, coverage


def evidence_places(db, city, pack, edition=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='published_preview_locations'").fetchone():
        return {}
    rows = db.execute("""SELECT r.id, p.places_json FROM records r
        JOIN issues i ON i.id=r.issue
        JOIN published_preview_locations p ON p.record_id=r.id
        WHERE i.city=? AND r.is_decision=1 AND r.original_live=1 ORDER BY r.id""", (city,))
    records, objects, interest = {}, {}, {}
    updates = edition.get('address_updates', {}) if edition else {}

    def decision_features():
        seen = set()
        for rid, raw in rows:
            seen.add(rid)
            yield rid, edition['records'].get(rid, []) if edition else json.loads(raw)
        # A new vote can have a review before its first base map edition.
        for rid in updates.keys() - seen:
            yield rid, edition['records'][rid]
    reviewed_questions = edition.get('interest', {}) if edition else {}
    project = Transformer.from_crs(4326, 2039, always_xy=True).transform
    areas = context_areas(db, pack, project)
    stops, coverage = scheduled_stops(db, pack, project)
    for rid, features in chain(decision_features(), ((qid, q['places']) for qid, q in reviewed_questions.items())):
        places = []
        reviewed = updates.get(rid, {}).get('references', [])
        for feature in chain(features, (f for f in reviewed if f['use'] == 'optional')):
            geometry = feature.get('geometry') or {}
            digest = feature.get('source_sha')
            if (geometry.get('crs') != 2039 or not geometry.get('wkts') or
                    geometry.get('type') not in ('point', 'line', 'polygon') or not digest):
                continue
            source = db.execute("SELECT original_url FROM sources WHERE sha=?", (digest,)).fetchone()
            # An external lookup has a reviewed digest and public viewer URL,
            # but no local /source copy. Only the matched review can supply it.
            external = feature.get('external_source') and any(feature is f for f in reviewed)
            if external:
                source = (feature['map_url'],)
            if not source:
                continue
            shape = union_all([from_wkt(w) for w in geometry['wkts']])
            if shape.is_empty or not shape.is_valid:
                continue
            # A repeated vote can refer to the same geometry with a different
            # explanation. Share the symbol, keep every decision's own citation.
            key = sha256(shape.normalize().wkb).hexdigest()
            if key not in objects:
                # Context refers only to a documented point. It makes no claim
                # about the area served, a construction site, or project status.
                nearby = [area for area, (boundary, _, _) in areas.items() if boundary.covers(shape)] if geometry['type'] == 'point' else []
                if edition:
                    # The local atlas supplies clipped context through the map drawer.
                    nearby=[]
                objects[key] = dict(geometry=geometry, areas=nearby, site_id=feature['id'], symbol=feature.get('map_symbol'))
                if shape.geom_type == 'Point' and not edition:
                    distances = {area: shape.distance(areas[area][0].boundary) for area in nearby}
                    objects[key]['near_boundary_m'] = {area: round(d, 1) for area, d in distances.items() if d <= 10}
                    if coverage is not None:
                        objects[key]['transit_coverage'] = ('outside' if not coverage.covers(shape) else
                                                            'edge' if coverage.boundary.distance(shape) <= 300 else 'inside')
                    ranked = sorted((shape.distance(site), sid) for sid,(site, _, _) in stops.items())
                    objects[key]['stops'] = [dict(id=sid, metres=round(distance))
                                             for distance,sid in ranked[:2] if distance <= 300]
                if geometry['type'] == 'polygon':
                    polygons = shape.geoms if shape.geom_type == 'MultiPolygon' else [shape]
                    objects[key]['rings'] = [poly.__geo_interface__['coordinates'] for poly in polygons]
            places.append(dict(object=key, name=feature['name_he'], limit=feature['limit_he']+(' מוצג החלק שבתוך תחום המפה המקומית.' if feature.get('local_clipped') else ''),
                               kind=feature['kind'], provider=feature.get('provider', ''), sha=digest,
                               site_id=feature['id'], orientation_only=bool(feature.get('orientation_only')), role_links=feature.get('role_links',[]),
                               context_for=feature.get('context_for'),
                               map_url=feature.get('viewer_url') or feature.get('map_url'), source_url=source[0]))
            if 'address_role' in feature:
                for field in ('address_role', 'precision', 'use', 'mention_ids', 'external_source'):
                    if field in feature:
                        places[-1][field] = feature[field]
            if 'mention_id' in feature:
                places[-1]['mention_id'] = feature['mention_id']
        if rid in reviewed_questions:
            question = reviewed_questions[rid]
            interest[rid] = dict(places=places, note=question['note'], layers=question['layers'])
        else:
            records[rid] = places
    used = {key for obj in objects.values() for key in obj['areas']}
    context = {}
    for key in sorted(used):
        area, name, source = areas[key]
        parts = area.geoms if area.geom_type == 'MultiPolygon' else [area]
        context[key] = dict(name_he=name, source=source, type='polygon', wkts=[to_wkt(p, rounding_precision=3) for p in parts])
    used_stops = {s['id'] for obj in objects.values() for s in obj.get('stops', [])}
    for key in sorted(used_stops):
        point, name, code = stops[key]
        context[key] = dict(name_he=name, code=code, source='transit', type='point',
                            xy=[point.x, point.y], wkts=[to_wkt(point, rounding_precision=3)])
    return dict(records=records, objects=objects, context=context, interest=interest)
