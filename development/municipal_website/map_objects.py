"""Read official and archived GovMap features for the map details card."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from gzip import GzipFile
import json
from math import isfinite
from pathlib import Path
import re
from time import time
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

from pyproj import Transformer
from shapely.errors import ShapelyError
from shapely.geometry import Point, shape
from shapely.ops import transform

ARCHIVE = 'https://www.over.org.il'
GOVMAP = 'https://www.govmap.gov.il/'
CADASTRE = 'https://open.govmap.gov.il/geoserver/opendata/wfs'
CADASTRAL_LAYERS = {'15': 'parcel_all', '21': 'sub_gush_all'}
RESIDENT_GEOGRAPHY = Path(__file__).resolve().parents[1] / 'municipal_intelligence_refresh' / 'resident_geography'
SCHOOL_FIELDS = {
    'semel_misgeret_irgunit': 'סמל מוסד', 'shem_misgeret': 'שם מוסד',
    'sug_chinuch': 'סוג חינוך', 'shlav_chinuch': 'שלב חינוך', 'sug_pikuach': 'סוג פיקוח',
    'migzar': 'מגזר', 'maamad': 'מעמד', 'yechidat_divuach': 'יחידת דיווח',
    'herkev_uchlusiya': 'הרכב אוכלוסיה', 'shem_yishuv': 'ישוב',
    'ktovet': 'כתובת', 'mispar_bait': 'מספר בית',
}
CAPTURED_POINT_LAYERS = {
    '17': ('בתי ספר — משרד החינוך', SCHOOL_FIELDS),
    '18': ('גני ילדים — משרד החינוך', SCHOOL_FIELDS),
    '330': ('מוסדות ציבור — משרד הבינוי והשיכון', {
        'mosadstate': 'מצב מוסד', 'mosadtype': 'סוג מוסד', 'mosadname': 'שם מוסד',
        'mosadid': 'מזהה מוסד', 'rowid': 'מזהה חד ערכי', 'mezahe_edu': 'סמל מוסד',
        'multiplebuildings': 'האם המוסד מרובה מבנים', 'streetname': 'רחוב',
        'housenum': 'מספר בית', 'photo1_url': 'תמונה 1', 'photo2_url': 'תמונה 2',
        'settlement': 'שם ישוב',
    }),
}
# Public facilities, schools, kindergartens and bus stops can be looked up
# from the base map without switching on any of their thematic layers.
BASE_POINT_LAYER_IDS = ('330', '17', '18', '20')
# The archive's combined index can contain multiple positions for the same
# container. Use one dated snapshot when placing click targets for these layers.
SNAPSHOT_POINT_LAYERS = {'442', '444'}
TO_WGS84 = Transformer.from_crs(2039, 4326, always_xy=True)
TO_ITM = Transformer.from_crs(4326, 2039, always_xy=True)
TO_MERCATOR = Transformer.from_crs(2039, 3857, always_xy=True)
# Some archived layer schemas omit Hebrew aliases for these standard fields.
LABELS = {
    'stop_name': 'שם תחנה', 'stop_code': 'מספר תחנה', 'stop_desc': 'כתובת',
    'gush_num': 'גוש', 'parcel': 'חלקה', 'parcel_num': 'חלקה',
    'station_name': 'שם תחנה', 'name': 'שם', 'name_he': 'שם', 'address': 'כתובת',
}
# These are published identifiers of features, unlike the archive object ID
# which can change when a later version of the same layer is imported.
IDENTITY_FIELDS = ('mosadid', 'semel_misgeret_irgunit', 'stop_code', 'nbr_id', 'lotidstring', 'barcode')
NAME_FIELDS = (
    'mosadname', 'shem_misgeret', 'stop_name', 'fname', 'station_name', 'pl_name',
    'name_he', 'name', 'adress',  # GovMap's public cardboard collection layer
)


def fetch_json(url, limit):
    with urlopen(url, timeout=6) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Map archive response exceeded the expected size')
    return json.loads(data)


@lru_cache(maxsize=1)
def catalog(hour):
    tables = {}
    for row in fetch_json(f'{ARCHIVE}/api/tables', 16_000_000)['tables']:
        table = row['table']
        source = urlsplit(row.get('source_url') or '')
        if row.get('source_type') != 'govmap' or not row.get('field_flags', {}).get('has_geometry'):
            continue
        if source.scheme != 'https' or source.hostname != 'www.govmap.gov.il':
            continue
        match = re.fullmatch(r'govmap_(\d+)_[\da-f]+_[\da-f]+', table)
        if match and parse_qs(source.query).get('lay') == [match[1]]:
            tables[match[1]] = row
    return tables


def fetch_layer_features(layer, bbox):
    url = f"{ARCHIVE}/api/tables/{layer['table']}/features"
    query = urlencode({'bbox': ','.join(map(str, bbox)), 'limit': 80})
    return archive_features(f'{url}?{query}', int(time() // 300))


@lru_cache(maxsize=16)
def archive_features(url, window):
    # Only valid responses are reusable. A failed layer is fetched again on
    # the next lookup while successful layers survive brief archive outages.
    result = fetch_json(url, 4_000_000)
    if result.get('type') != 'FeatureCollection' or not isinstance(result.get('features'), list):
        raise ValueError('Invalid spatial response from the map archive')
    return result['features'], bool(result.get('exceededTransferLimit'))


@lru_cache(maxsize=4)
def latest_point_snapshot(dataset_id, hour):
    versions = fetch_json(f'{ARCHIVE}/api/datasets/{dataset_id}/versions', 2_000_000)
    version = max(versions, key=lambda item: item['version_number'])['id']
    if not re.fullmatch(r'[0-9a-f-]{36}', version):
        raise ValueError('Invalid point layer version')
    url = f'{ARCHIVE}/api/versions/{version}/download/_geojson'
    with urlopen(url, timeout=6) as response, GzipFile(fileobj=response) as stream:
        data = stream.read(12_000_001)
    if len(data) > 12_000_000:
        raise ValueError('Point layer snapshot exceeded the expected size')
    result = json.loads(data)
    if (result.get('type') != 'FeatureCollection'
            or result.get('crs', {}).get('properties', {}).get('name') not in
            ('urn:ogc:def:crs:OGC:1.3:CRS84', 'urn:ogc:def:crs:EPSG::4326')):
        raise ValueError('Invalid point layer snapshot')
    return result['features']


def fetch_object_features(layer, bbox):
    layer_id = parse_qs(urlsplit(layer['source_url']).query)['lay'][0]
    if layer_id not in SNAPSHOT_POINT_LAYERS:
        return fetch_layer_features(layer, bbox)
    features = latest_point_snapshot(layer['dataset_id'], int(time() // 3600))
    west, south, east, north = bbox
    matches = []
    for feature in features:
        geometry = feature.get('geometry') or {}
        if geometry.get('type') == 'Point':
            locations = [geometry['coordinates']]
        elif geometry.get('type') == 'MultiPoint':
            locations = geometry['coordinates']
        else:
            continue
        if any(west <= x <= east and south <= y <= north for x, y, *_ in locations):
            matches.append(feature)
    return matches, False


def read_layer(layer, point, radius, bbox):
    features, limited = fetch_object_features(layer, bbox)
    labels = {
        c['name']: c.get('alias') or LABELS.get(c['name'].lower(), c['name'])
        for c in layer['columns']
    }
    matches = nearby_features(features, labels, layer['title'], ARCHIVE + layer['archive_url'], point, radius)
    return matches, limited


def nearby_features(features, labels, title, archive_url, point, radius):
    found = []
    for row in features:
        geometry = row.get('geometry')
        if not geometry:
            continue
        distance = transform(TO_ITM.transform, shape(geometry)).distance(point)
        if not 0 <= distance <= radius:
            continue
        properties = row['properties']
        fields = [
            {'label': label, 'value': str(properties[key])}
            for key, label in labels.items()
            if re.search('[א-ת]', label) and isinstance(properties.get(key), (str, int, float))
            and str(properties[key]).strip()
        ]
        if not fields:
            continue
        name = next((properties[key] for key in NAME_FIELDS if properties.get(key)), title)
        details = {
            'name': str(name), 'layer': title, 'fields': fields,
            'distance_m': round(distance),
            'archive_url': archive_url,
        }
        published_id = next(((key, properties[key]) for key in IDENTITY_FIELDS if properties.get(key)), None)
        signature = (details['name'], details['distance_m'], tuple((f['label'], f['value']) for f in fields))
        found.append((distance, published_id or signature, details))
    found.sort(key=lambda row: row[0])
    # The archive indexes multiple versions. Identical fields at the same place
    # can be returned with different provider IDs.
    unique = {}
    for distance, key, details in found:
        unique.setdefault(key, (distance, details))
    return list(unique.values())


@lru_cache(maxsize=24)
def layer_snapshots(layer_id):
    """Load the dated GovMap extracts already captured for the site."""
    snapshots = []
    for path in RESIDENT_GEOGRAPHY.glob(f'*/sources/govmap-{layer_id}.json'):
        try:
            snapshot = json.loads(path.read_text(encoding='utf-8'))
            if snapshot.get('source') != f'{GOVMAP}?lay={layer_id}':
                continue
            crs = snapshot['collection_crs']['properties']['name']
            if crs not in ('urn:ogc:def:crs:OGC:1.3:CRS84', 'urn:ogc:def:crs:EPSG::4326'):
                continue
            archive = urlsplit(snapshot['archive'])
            version = re.fullmatch(r'/api/versions/([0-9a-f-]{36})/download/_geojson', archive.path)
            if archive.scheme != 'https' or archive.netloc != 'www.over.org.il' or not version:
                continue
            bounds = tuple(float(coordinate) for coordinate in snapshot['bbox_wgs84'])
            if len(bounds) != 4 or not all(map(isfinite, bounds)):
                continue
            snapshots.append((
                snapshot['as_of'], bounds, archive.geturl(), snapshot['features'],
                bool(snapshot.get('included_categories')),
            ))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(snapshots, key=lambda snapshot: snapshot[0], reverse=True)


def read_saved_layer(layer_id, point, radius, bbox):
    title, labels = CAPTURED_POINT_LAYERS[layer_id]
    for as_of, (west, south, east, north), archive, features, _ in layer_snapshots(layer_id):
        if not (west <= bbox[2] and south <= bbox[3] and east >= bbox[0] and north >= bbox[1]):
            continue
        try:
            matches = nearby_features(features, labels, title, archive, point, radius)
        except (ValueError, KeyError, TypeError, ShapelyError):
            continue
        if matches:
            for _, item in matches:
                item['archive_as_of'] = as_of[:10]
            return matches
    # The local extract can omit a feature. A miss still goes to the archive.
    return []


def circle_point_features(features, layer_id, center, radius):
    points = []
    for feature in features:
        geometry = feature.get('geometry') or {}
        if geometry.get('type') not in ('Point', 'MultiPoint'):
            continue
        properties = feature.get('properties') or {}
        name = next((properties[key] for key in NAME_FIELDS if properties.get(key)), None)
        if not name:
            continue
        try:
            projected = transform(TO_ITM.transform, shape(geometry))
            locations = [projected] if projected.geom_type == 'Point' else projected.geoms
            points.extend({'x': p.x, 'y': p.y, 'name': str(name), 'layerId': layer_id}
                          for p in locations if not p.is_empty and p.distance(center) <= radius)
        except (ValueError, KeyError, TypeError, ShapelyError):
            continue
    return points


@lru_cache(maxsize=64)
def saved_circle_points(x, y, radius, ids):
    center = Point(x, y)
    bbox = TO_WGS84.transform_bounds(x-radius, y-radius, x+radius, y+radius)
    points, remaining = [], []
    for layer_id in ids:
        covered = False
        for _, (west, south, east, north), _, features, partial in layer_snapshots(layer_id):
            if not (west <= bbox[2] and south <= bbox[3] and east >= bbox[0] and north >= bbox[1]):
                continue
            points.extend(circle_point_features(features, layer_id, center, radius))
            if not partial and (west <= bbox[0] <= bbox[2] <= east and south <= bbox[1] <= bbox[3] <= north):
                covered = True
                break
        if not covered:
            remaining.append(layer_id)
    return {'points': points, 'remaining_layers': remaining}


def archived_circle_points(x, y, radius, ids):
    center = Point(x, y)
    bbox = TO_WGS84.transform_bounds(x-radius, y-radius, x+radius, y+radius)
    tables = catalog(int(time() // 3600))
    points = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        queries = {
            layer_id: pool.submit(fetch_object_features, tables[layer_id], bbox)
            for layer_id in ids if layer_id in tables
        }
        for layer_id, future in queries.items():
            try:
                features, _ = future.result()
                points.extend(circle_point_features(features, layer_id, center, radius))
            except (OSError, ValueError, KeyError, ShapelyError):
                continue
    return {'points': points}


def circle_points(query):
    x, y, radius = (float(query[key]) for key in ('x', 'y', 'radius'))
    ids = tuple(dict.fromkeys(query.get('layers', '').split(',')))
    if (not (0 <= x <= 400_000 and 0 <= y <= 900_000 and 0 < radius <= 50_000)
            or not 1 <= len(ids) <= 10 or not all(re.fullmatch(r'\d{1,8}', layer) for layer in ids)):
        raise ValueError('Invalid map circle')
    ids = tuple(sorted(layer_id for layer_id in ids if layer_id not in CADASTRAL_LAYERS))
    if query.get('archive') == '1':
        return archived_circle_points(x, y, radius, ids)
    return saved_circle_points(x, y, radius, ids)


def read_cadastre(ids, x, y):
    """Use the official geometry at the click, without snapping to a nearby parcel."""
    east, north = TO_MERCATOR.transform(x, y)
    point = Point(east, north)
    for layer_id, layer_name in CADASTRAL_LAYERS.items():
        if layer_id not in ids:
            continue
        parcel_layer = layer_name == 'parcel_all'
        keys = ['gush_num', 'gush_suffix', 'status_text']
        if parcel_layer:
            keys.append('parcel')
        query = urlencode({
            'service': 'WFS', 'version': '2.0.0', 'request': 'GetFeature',
            'typeNames': layer_name, 'outputFormat': 'application/json',
            'srsName': 'EPSG:3857', 'count': 8,
            'CQL_FILTER': f'INTERSECTS(shape,POINT({east:.3f} {north:.3f}))',
            'propertyName': ','.join(['shape', *keys]),
        })
        url = f'{CADASTRE}?{query}'
        result = fetch_json(url, 4_000_000)
        if result.get('type') != 'FeatureCollection' or not isinstance(result.get('features'), list):
            raise ValueError('Invalid cadastral response')
        matches = {}
        for feature in result['features']:
            geometry = feature.get('geometry')
            if not geometry or not shape(geometry).covers(point):
                continue
            properties = feature['properties']
            block, parcel = properties.get('gush_num'), properties.get('parcel')
            if block is None or (parcel_layer and parcel is None):
                continue
            suffix = properties.get('gush_suffix')
            status = properties.get('status_text')
            block_label = f'{block}/{suffix}' if suffix else str(block)
            name = f'חלקה {parcel}' if parcel_layer else f'גוש {block_label}'
            fields = [{'label': 'גוש', 'value': block_label}]
            if status:
                fields.append({'label': 'מצב רישום', 'value': str(status)})
            matches[(block, suffix, parcel)] = {
                'name': name, 'layer': 'חלקות' if parcel_layer else 'גושים',
                'fields': fields, 'distance_m': 0, 'source_url': url,
            }
        if matches:
            return list(matches.values())
    return []


def read_archive_layers(ids, x, y, resolution):
    if not ids:
        return [], False
    # Approximate the clickable icon area with a small radius, then check
    # distance against the real geometry rather than the bounding box.
    radius = min(32, max(5, 12 * resolution))
    bbox = TO_WGS84.transform_bounds(x-radius, y-radius, x+radius, y+radius)
    point = Point(x, y)
    matches, remote_ids = [], []
    for layer_id in ids:
        saved = read_saved_layer(layer_id, point, radius, bbox) if layer_id in CAPTURED_POINT_LAYERS else []
        if saved:
            matches.extend(saved)
        else:
            remote_ids.append(layer_id)
    if not remote_ids:
        matches.sort(key=lambda row: row[0])
        return [details for _, details in matches], False
    try:
        tables = catalog(int(time() // 3600))
    except (OSError, ValueError, KeyError):
        return [details for _, details in matches], True
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(read_layer, tables[layer], point, radius, bbox) for layer in remote_ids if layer in tables]
        limited = len(jobs) < len(remote_ids)
        for job in jobs:
            try:
                nearby, incomplete = job.result()
                matches.extend(nearby)
                limited |= incomplete
            except (OSError, ValueError, KeyError, ShapelyError):
                limited = True
    matches.sort(key=lambda row: row[0])
    return [details for _, details in matches], limited


def lookup(query):
    x, y, resolution = (float(query[k]) for k in ('x', 'y', 'resolution'))
    layers = query.get('layers', '')
    ids = layers.split(',') if layers else BASE_POINT_LAYER_IDS
    if (not (0 <= x <= 400_000 and 0 <= y <= 900_000 and 0 < resolution <= 10000)
            or not 1 <= len(ids) <= 10 or not all(re.fullmatch(r'\d{1,8}', layer) for layer in ids)):
        raise ValueError('Invalid map click')
    ids = list(dict.fromkeys(ids))
    position = f'{x:.2f},{y:.2f}'
    source = GOVMAP + '?' + urlencode({
        'c': position, 'lay': ','.join(ids), 'bs': f"{','.join(ids)}|{position}",
        'z': max(0, min(17, int(query['level']))),
    })
    matches, limited = read_archive_layers([layer for layer in ids if layer not in CADASTRAL_LAYERS], x, y, resolution)
    # Append land records after other active layers so an underlying plot
    # does not take precedence over a clicked school or other map symbol.
    try:
        matches.extend(read_cadastre(ids, x, y))
    except (OSError, ValueError, KeyError, ShapelyError):
        limited = True
    return {'govmap_url': source, 'matches': matches[:6], 'limited': limited or len(matches) > 6}
