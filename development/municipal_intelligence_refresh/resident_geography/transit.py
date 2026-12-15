"""Read local stop coverage separately from the short list of nearby suggestions."""
import csv
import json
from collections import defaultdict
from datetime import date
from hashlib import file_digest, sha256
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

from pyproj import Transformer
from shapely.geometry import Point, shape


GTFS = 'https://gtfs.mot.gov.il/gtfsfiles/israel-public-transportation.zip'


def rows(feed, filename):
    with feed.open(filename) as raw, TextIOWrapper(raw, 'utf-8-sig', newline='') as text:
        yield from csv.DictReader(text)


def service_ids(feed, day):
    stamp = day.strftime('%Y%m%d')
    weekday = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')[day.weekday()]
    active = set()
    if 'calendar.txt' in feed.namelist():
        active = {r['service_id'] for r in rows(feed, 'calendar.txt')
                  if r['start_date'] <= stamp <= r['end_date'] and r[weekday] == '1'}
    if 'calendar_dates.txt' in feed.namelist():
        for r in rows(feed, 'calendar_dates.txt'):
            if r['date'] == stamp:
                (active.add if r['exception_type'] == '1' else active.discard)(r['service_id'])
    return active


def directions(geography, archive, day):
    """Extract actual headsigns for regular boarding on one specified service date."""
    raw = geography.read_bytes()
    places = json.loads(raw)
    stops = {str(s['code']): s for s in places['bus']['stops']}
    if len(stops) != len(places['bus']['stops']):
        raise ValueError('Duplicate public stop code in captured geography')
    with archive.open('rb') as source:
        digest = file_digest(source, 'sha256').hexdigest()
    with ZipFile(archive) as feed:
        codes = {}
        for row in rows(feed, 'stops.txt'):
            code = row['stop_code']
            if code not in stops or row.get('location_type') not in ('', '0', None):
                continue
            # Never attach a schedule to a moved stop just because the number survived.
            point = Point(float(row['stop_lon']), float(row['stop_lat']))
            if shape(stops[code]['geometry']).distance(point) <= 1e-6:
                codes[row['stop_id']] = code
        if len(set(codes.values())) != len(codes):
            raise ValueError('Ambiguous public stop code in timetable')
        active = service_ids(feed, day)
        routes = {r['route_id']: r['route_short_name'] for r in rows(feed, 'routes.txt') if r['route_type'] == '3'}
        trips = {r['trip_id']: (routes[r['route_id']], r.get('trip_headsign', ''))
                 for r in rows(feed, 'trips.txt') if r['service_id'] in active and r['route_id'] in routes}
        calls = defaultdict(set)
        # Stream the national table. Only materialize records for this municipality.
        with feed.open('stop_times.txt') as raw_times, TextIOWrapper(raw_times, 'utf-8-sig', newline='') as text:
            reader = csv.reader(text)
            columns = next(reader)
            trip, stop = columns.index('trip_id'), columns.index('stop_id')
            pickup = columns.index('pickup_type') if 'pickup_type' in columns else None
            sign = columns.index('stop_headsign') if 'stop_headsign' in columns else None
            for row in reader:
                if not row or row[stop] not in codes or row[trip] not in trips:
                    continue
                if pickup is not None and row[pickup] not in ('', '0'):
                    continue
                line, destination = trips[row[trip]]
                if sign is not None and row[sign]:
                    destination = row[sign]
                # A blank sign is still a boarding opportunity. Never borrow a
                # destination from another trip on the same line.
                if line:
                    calls[row[stop]].add((line, destination))
        feed_date = date(*feed.getinfo('stops.txt').date_time[:3])
    return dict(city=places['city'], geography_sha256=sha256(raw).hexdigest(),
                url=GTFS, feed_sha256=digest, feed_date=feed_date.isoformat(), service_date=day.isoformat(),
                stops={code: dict(stop_id=ident, departures=sorted(calls[ident], key=lambda v: (len(v[0]), *v)))
                       for ident, code in sorted(codes.items())})


def add_transport(edition, folder=None):
    """Restore in-scope stops from the exact input pinned by the map edition."""
    if folder is None:
        folder = Path(__file__).parent / 'local_sources' / edition['city'].removeprefix('municipality-')
    path = folder / 'geography.json'
    digest = edition.get('inputs', {}).get('geography')
    if not digest or not path.is_file():
        return
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        return
    data = json.loads(raw)
    if data['city'] != edition['city'] or not data.get('bus'):
        return
    source = data['bus']
    feed = folder / 'bus-directions.json'
    schedule = json.loads(feed.read_bytes()) if feed.is_file() else {}
    if schedule.get('geography_sha256') != digest or schedule.get('city') != edition['city']:
        schedule = {}
    project = Transformer.from_crs(4326, 2039, always_xy=True)
    area = shape({'type': 'MultiPolygon', 'coordinates': edition['itm_bounds']})
    atlas = edition['atlas']
    ids = []
    for stop in source['stops']:
        geometry = shape(stop['geometry'])
        if geometry.geom_type == 'MultiPoint' and len(geometry.geoms) == 1:
            geometry = geometry.geoms[0]
        if geometry.geom_type != 'Point' or geometry.is_empty:
            continue
        x, y = project.transform(geometry.x, geometry.y)
        if not area.covers(Point(x, y)):
            continue
        code = str(stop['code'])
        key = 'bus-' + code
        point = dict(type='point', crs=2039, bounds=[x, y, x, y], wkts=[f'POINT ({x:.6f} {y:.6f})'])
        obj = atlas['objects'].setdefault(key, dict(layer='transport', symbol='bus', clipped=False,
            name=f"{stop['name']} · תחנה {code}", geometry=point, date=source['date'],
            source='משרד התחבורה · תחנות אוטובוס ב־GovMap', url=source['source']))
        obj.update(stop_code=code, stop_name=stop['name'],
                   url=f'https://www.govmap.gov.il/?c={x:.2f},{y:.2f}&z=11&lay=20&bs=20%7C{x:.2f},{y:.2f}')
        if item := schedule.get('stops', {}).get(code):
            obj.update(stop_id=item['stop_id'], departures=item['departures'])
        ids.append(key)
    if ids:
        atlas['transport_inventory'] = dict(ids=sorted(ids), date=source['date'],
            service_date=schedule.get('service_date'), feed_date=schedule.get('feed_date'))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=directions.__doc__)
    parser.add_argument('geography', type=Path)
    parser.add_argument('archive', type=Path)
    parser.add_argument('day', type=date.fromisoformat)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = directions(args.geography, args.archive, args.day)
    with args.output.open('x', encoding='utf-8') as out:
        json.dump(result, out, ensure_ascii=False, sort_keys=True)
        out.write('\n')
    print(args.output, len(result['stops']), 'matched stops for', args.day)
