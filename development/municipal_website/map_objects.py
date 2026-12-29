"""Read official and archived GovMap features for the map details card."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import answer_timing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from gzip import GzipFile
from hashlib import sha256
from http.client import HTTPException
from io import BytesIO
import json
import logging
from math import isfinite
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Lock
from time import monotonic, time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request, urlopen
from zlib import error as ZlibError

from pyproj import Transformer
from shapely import STRtree, from_wkt, make_valid, transform as project, union_all
from shapely.errors import ShapelyError
from shapely.geometry import Point, box, shape
from shapely.ops import nearest_points, transform

ARCHIVE = 'https://www.over.org.il'
GOVMAP = 'https://www.govmap.gov.il/'
CADASTRE = 'https://open.govmap.gov.il/geoserver/opendata/wfs'
CADASTRAL_LAYERS = {'15': 'parcel_all', '21': 'sub_gush_all'}
TRANSPORT_LAYERS = {
    '20': ('41734d96-9e22-4730-8d51-eb673c9baadb', ('Point','MultiPoint')),
    '210506': ('c67dd5d7-9164-4708-845a-ec34b90445ce', ('LineString','MultiLineString')),
    '239488': ('26a20d33-645e-4b5e-836c-a5d22b3b43d2', ('Polygon','MultiPolygon')),
}
TENDER_LAYERS = {
    '362': '0ef99574-e510-4fa8-bb2e-7ce3d213b55a',
    '363': 'd38f49ea-99fc-448a-9c0c-fa79aa577db7',
}
TENDER_URL = 'https://apps.land.gov.il/MichrazimSite/#/michraz/'
TENDER_API = 'https://apps.land.gov.il/MichrazimSite/api/MichrazDetailsApi/Get?michrazID='
NATURE_LAYERS = {
    '303': 'a6318480-d115-4e81-90c6-456dcc1cfec6',
    '216477': '7649f8b1-2e81-4e21-b9b5-6ad63ec75cf3',
    '216478': '6aaa2164-55fb-4c2a-86cc-9fbef177b6a4',
}
LANDSCAPE_FIELDS = (
    ('tzomeh_hai', 'צומח וחי'), ('hydrolog', 'הידרולוגיה'), ('haklaut', 'חקלאות'),
    ('moreshet', 'מורשת'), ('physio', 'פיסיוגרפיה'), ('misla', 'מסלע'),
    ('histamrut', 'השתמרות'), ('nedirut', 'נדירות'), ('migvan', 'מגוון'),
    ('hazut', 'חזות'), ('tayarut', 'תיירות'),
)
# Separate the physical catchment from the organisation covering the point.
# Field names and dataset identifiers come from each published GovMap layer.
DRAINAGE_AREAS = {
    '142': ('c8307a26-913d-466a-9847-532ca140fb50', 'fname', 'basin_code'),
    '227366': ('334e6872-8ee7-4ce8-96c6-8e50361ab006', 'רשות_ניקוז_עברית', 'מספר_רשות_ניקוז'),
}
XPLAN = 'https://ags.iplan.gov.il/arcgisiplan/rest/services/PlanningPublic/Xplan/MapServer/1/query'
CANOPY = 'https://ags.iplan.gov.il/arcgisiplan/rest/services/PlanningPublic/nationalcanopytrees/MapServer/0'
CANOPY_SOURCE = 'https://ags.iplan.gov.il/services/?f=PlanningPublic&s=nationalcanopytrees/MapServer'
PLANNING_BOUNDARIES = 'https://ags.iplan.gov.il/arcgisiplan/rest/services/PlanningPublic/gvulot_retzef/MapServer/'
# GovMap display IDs and Planning Administration ArcGIS IDs differ. Keep
# authority, planning area and village committee codes in separate fields.
JURISDICTIONS = {
    '202': (3, {'MT_Heb':'name', 'CodeMT':'code', 'Sug_MT':'kind', 'Machoz':'district'}),
    '124': (2, {'Vaad_Heb':'name', 'CV_PNIM':'code', 'Muni_Heb':'authority', 'CR_PNIM':'authority_code'}),
    '224990': (4, {'Nafa':'name'}),
}
# On the municipal fringe, only explicitly requested national checks have
# coverage beyond the local edition's clipped search area.
NATIONAL_CHECKS = {'125', '203', '13', '53', 'canopy', *CADASTRAL_LAYERS, *DRAINAGE_AREAS,
                   *JURISDICTIONS, *TENDER_LAYERS, *NATURE_LAYERS, *TRANSPORT_LAYERS}
# Layer 3 of CBS's national statistical area viewer is the 2022 edition.
# Use its locality and area codes, never a GovMap object ID or authority code.
CBS_AREAS = ('https://services2.arcgis.com/xMRYm7cNgdR5RN6F/arcgis/rest/services/'
             + quote('אזורים_סטטיסטיים_WFL1') + '/FeatureServer/3/query')
CBS_CENSUS = 'https://data.gov.il/api/3/action/datastore_search?resource_id=9a9e085f-3bc8-41df-b15f-be0daaf99e30'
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
FROM_MERCATOR = Transformer.from_crs(3857, 2039, always_xy=True)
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
    'institut_1',
    'mosadname', 'shem_misgeret', 'stop_name', 'fname', 'station_name', 'pl_name',
    'name_he', 'name', 'adress',  # GovMap's public cardboard collection layer
)


# Public dataset identifiers and column aliases from the archive's /api/tables.
# These records let a service pin work even when the full catalogue times out.
# Omit historical phone numbers, hours and indicators of current availability.
HEALTH_TABLES = {
    '200555': ('a4ed52fb-4e2d-44c5-8fcd-d0fdb0384daf',
               'תחנות טיפות חלב', {'name': 'שם', 'hmo_desc': 'קופת חולים', 'city_desc': 'ישוב', 'address': 'כתובת'}),
    '100': ('ffbfc8f2-2b44-45c1-ab97-f6d40afe7243',
            'בתי חולים', {'institut_1': 'שם', 'institut_5': 'מאפיין', 'settleme_1': 'ישוב'}),
}


# One spatial archive supplies the directory and all of its feature pages.
# A retry on a different layer still spends the same provider allowance.
_archive_resume = 0.0
_archive_lock = Lock()


def _archive_delay(headers):
    value = (headers or {}).get('Retry-After', '').strip()
    if value.isascii() and value.isdigit() and len(value) <= 10:
        return int(value)
    try:
        return max(0, parsedate_to_datetime(value).timestamp() - time())
    except (ValueError, TypeError, OverflowError, OSError):
        return 30


def fetch_json(url, limit, *, timeout=6):
    # Ask the archive for compression on cold directory and spatial reads.
    # Bound both wire and decoded bytes; a damaged stream is an upstream error.
    archive = url.startswith(f'{ARCHIVE}/api/tables')
    request = Request(url, headers={'Accept-Encoding': 'gzip'}) if archive else url
    provider = {'www.govmap.gov.il':'GovMap','open.govmap.gov.il':'GovMap',
                'ags.iplan.gov.il':'Planning','apps.land.gov.il':'Land','www.over.org.il':'Archive',
                'data.gov.il':'Census','services2.arcgis.com':'Census'}.get(urlsplit(url).hostname,'Metadata')
    global _archive_resume
    with answer_timing.span(provider):
        if not archive:
            return _fetch_json(request,limit,timeout,archive)
        # launchd can restart a failed worker before the provider accepts
        # another request. Retain only the deadline in this release's state.
        state = os.environ.get('MUNICIPAL_SEARCH_STATE')
        deadline = Path(state) / 'archive-retry-after' if state else None
        with _archive_lock:
            if deadline and not _archive_resume:
                try:
                    delay = float(deadline.read_text()) - time()
                    if isfinite(delay) and delay > 0:
                        _archive_resume = monotonic() + delay
                except (OSError, ValueError):
                    pass
            if monotonic() < _archive_resume:
                raise HTTPError(url, 429, 'Spatial archive rate limit still active', {}, None)
        try:
            return _fetch_json(request,limit,timeout,archive)
        except HTTPError as error:
            if error.code == 429:
                until = monotonic() + _archive_delay(error.headers)
                with _archive_lock:
                    _archive_resume = max(_archive_resume, until)
                    if deadline:
                        try:
                            with tempfile.TemporaryDirectory(dir=deadline.parent) as tmp:
                                pending = Path(tmp) / deadline.name
                                pending.write_text(str(time() + _archive_resume - monotonic()))
                                pending.replace(deadline)
                        except OSError as exc:
                            logging.warning('Archive retry state unavailable (%s)', type(exc).__name__)
            raise


def _fetch_json(request,limit,timeout,archive):
    with urlopen(request, timeout=timeout) as response:
        data = response.read(limit + 1)
        if archive and response.headers.get('Content-Encoding', '').lower() == 'gzip' and len(data) <= limit:
            try:
                with GzipFile(fileobj=BytesIO(data)) as stream:
                    data = stream.read(limit + 1)
            except (EOFError, ZlibError) as exc:
                raise ValueError('Invalid compressed archive response') from exc
    if len(data) > limit:
        raise ValueError('Map archive response exceeded the expected size')
    return json.loads(data)


class ArchiveCatalogError(OSError):
    """The archive directory failed before any layer could be queried."""


def archive_outage(error):
    """A bad directory, missing layer or invalid page is not a transport outage."""
    if isinstance(error, ArchiveCatalogError):
        error = error.__cause__
    if isinstance(error, HTTPError):
        return error.code in (429, 502, 503, 504)
    if isinstance(error, URLError):
        error = error.reason
    return isinstance(error, (TimeoutError, ConnectionError))


def _map_tables(rows):
    tables = {}
    for row in rows:
        table = row['table']
        source = urlsplit(row.get('source_url') or '')
        if row.get('source_type') != 'govmap' or not row.get('field_flags', {}).get('has_geometry'):
            continue
        if source.scheme != 'https' or source.hostname != 'www.govmap.gov.il':
            continue
        match = re.fullmatch(r'govmap_(\d+)_[\da-f]+_[\da-f]+', table)
        if match and parse_qs(source.query).get('lay') == [match[1]]:
            tables[match[1]] = row
    if not tables:
        raise ValueError('Empty map archive directory')
    return tables


def _catalog_release():
    # Derive the identity from the pinned package containing this module,
    # never from the writable state directory or a value in the cache.
    site = Path(__file__).resolve().parents[2]
    if site.name == 'site':
        try:
            return sha256((site.parent / 'release.json').read_bytes()).hexdigest()
        except OSError:
            pass  # An unpinned development process uses memory only.
    return None


def _saved_catalog(path, hour, release):
    # Reapply the same origin, geometry and layer checks on every cold read.
    try:
        with path.open('rb') as stream:
            header, data = stream.read(16_000_129).split(b'\n', 1)
        if len(data) <= 16_000_000 and header == sha256(data).hexdigest().encode():
            entry = json.loads(data)
            if entry['hour'] == hour and entry['archive'] == ARCHIVE and entry['release'] == release:
                return _map_tables(entry['tables'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # Missing, damaged or obsolete metadata must go back to the source.
    return None


@lru_cache(maxsize=1)
def catalog(hour):
    # A rollback restarts the same release in a new process. Keep its existing
    # hourly directory in the release's private state. Features, marker sets
    # and readiness results never come from this file.
    state = os.environ.get('MUNICIPAL_SEARCH_STATE')
    release = _catalog_release() if state else None
    path = Path(state) / 'map-catalog-v1.cache' if release else None
    if path and (saved := _saved_catalog(path, hour, release)):
        logging.info('Reused current map archive directory for this release')
        return saved
    try:
        tables = _map_tables(fetch_json(f'{ARCHIVE}/api/tables', 16_000_000)['tables'])
    except (HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        # Log no search coordinates, URLs, keys or remote response bodies.
        reason = getattr(exc, 'reason', exc)
        logging.warning('Map archive directory unavailable (%s)', type(reason).__name__)
        raise ArchiveCatalogError('Map archive directory unavailable') from exc
    if path:
        data = json.dumps(dict(hour=hour, archive=ARCHIVE, release=release, tables=list(tables.values())),
                          ensure_ascii=False, separators=(',', ':')).encode()
        if len(data) <= 16_000_000:
            try:
                with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                    pending = Path(tmp) / path.name
                    pending.write_bytes(sha256(data).hexdigest().encode() + b'\n' + data)
                    pending.replace(path)
            except OSError as exc:
                logging.warning('Map directory cache unavailable (%s)', type(exc).__name__)
    return tables


def selected_tables(ids):
    tables = {}
    for key in ids:
        if key in HEALTH_TABLES:
            dataset, title, fields = HEALTH_TABLES[key]
            tables[key] = dict(dataset_id=dataset, title=title, source_url=f'{GOVMAP}?lay={key}',
                               archive_url='/archive/' + dataset,
                               columns=[dict(name=k, alias=v) for k, v in fields.items()])
    if set(ids) - tables.keys():
        try:
            return {**catalog(int(time() // 3600)), **tables}
        except (OSError, ValueError, KeyError):
            if not tables:
                raise
    return tables


def point_url(layer, bbox):
    url = f"{ARCHIVE}/api/tables/{layer['table']}/features"
    query = urlencode({'bbox': ','.join(map(str, bbox)), 'limit': 80})
    return f'{url}?{query}'


def fetch_layer_features(layer, bbox):
    return archive_features(point_url(layer, bbox), int(time() // 300))


@lru_cache(maxsize=16)
def archive_features(url, window):
    # Only valid responses are reusable. A failed layer is fetched again on
    # the next lookup while successful layers survive brief archive outages.
    return point_page(url, fetch_json(url, 4_000_000))


def point_page(url, result):
    table = Path(urlsplit(url).path).parent.name
    if (result.get('type') != 'FeatureCollection' or not isinstance(result.get('features'), list)
            or (url.startswith(ARCHIVE) and type(result.get('exceededTransferLimit')) is not bool)
            or result.get('offset', 0) != 0 or len(result['features']) > 80
            or result.get('table', table) != table
            or result.get('numberReturned', len(result['features'])) != len(result['features'])):
        raise ValueError('Invalid spatial response from the map archive')
    return result['features'], bool(result.get('exceededTransferLimit'))


def archive_snapshot(dataset_id):
    versions = fetch_json(f'{ARCHIVE}/api/datasets/{dataset_id}/versions', 2_000_000)
    latest = max(versions, key=lambda item: item['version_number'])
    version = latest['id']
    if not re.fullmatch(r'[0-9a-f-]{36}', version):
        raise ValueError('Invalid map layer version')
    url = f'{ARCHIVE}/api/versions/{version}/download/_geojson'
    # The complete reserve, stop and road layers are 14–16 MB uncompressed.
    large = (NATURE_LAYERS['216477'],TRANSPORT_LAYERS['20'][0],TRANSPORT_LAYERS['210506'][0])
    limit = 18_000_000 if dataset_id in large else 12_000_000
    with answer_timing.span('Archive'), urlopen(url, timeout=6) as response, GzipFile(fileobj=response) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Map layer snapshot exceeded the expected size')
    result = json.loads(data)
    if (result.get('type') != 'FeatureCollection' or not isinstance(result.get('features'), list)
            or result.get('crs', {}).get('properties', {}).get('name') not in
            ('urn:ogc:def:crs:OGC:1.3:CRS84', 'urn:ogc:def:crs:EPSG::4326')):
        raise ValueError('Invalid map layer snapshot')
    return result['features'], latest


@lru_cache(maxsize=4)
def latest_point_snapshot(dataset_id, hour):
    return archive_snapshot(dataset_id)[0]


def fetch_object_features(layer, bbox):
    layer_id = parse_qs(urlsplit(layer['source_url']).query)['lay'][0]
    if layer_id not in SNAPSHOT_POINT_LAYERS and layer_id not in HEALTH_TABLES:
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


def read_layer(layer, point, radius, bbox, *, captured=None):
    features, limited = fetch_object_features(layer, bbox) if captured is None else (captured, False)
    labels = {
        c['name']: c.get('alias') or LABELS.get(c['name'].lower(), c['name'])
        for c in layer['columns']
    }
    matches = nearby_features(features, labels, layer['title'], ARCHIVE + layer['archive_url'], point, radius)
    layer_id = parse_qs(urlsplit(layer['source_url']).query)['lay'][0]
    if layer_id in HEALTH_TABLES:
        for _, details in matches:
            details['health_layer'] = layer_id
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
def layer_snapshots(layer_id, directory=None):
    """Load the dated GovMap extracts already captured for the site."""
    snapshots = []
    for path in (directory or RESIDENT_GEOGRAPHY).glob(f'*/sources/govmap-{layer_id}.json'):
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


def facility_addresses(directory, atlas, town):
    """Attach published address text only to the same reviewed public facility.

    Coordinates remain those of the institution. Neither a house geocoder nor
    a source of additional locations. An absent or inconsistent row is skipped.
    """
    places = {**atlas.get('directory_points', {}), **atlas.get('objects', {})}
    addresses = {}
    for number, layer in [('17', 'schools'), ('18', 'preschools'), ('330', 'facilities')]:
        for date, _, _, features, _ in layer_snapshots(number, directory):
            for feature in features:
                try:
                    fields = feature['properties']
                    key = layer + '-' + str(fields['objectId'])
                    place = places.get(key)
                    if not place or place.get('date') != date[:10] or fields.get('settlement', fields.get('shem_yishuv')) != town:
                        continue
                    street = fields.get('streetname', fields.get('ktovet')) or ''
                    house = str(fields.get('housenum', fields.get('mispar_bait')) or '').strip()
                    if not any(c.isalpha() for c in street) or not re.fullmatch(r'[1-9][0-9]{0,3}[א-ת]?', house):
                        continue
                    geometry = shape(feature['geometry'])
                    if geometry.geom_type == 'MultiPoint' and len(geometry.geoms) == 1:
                        geometry = geometry.geoms[0]
                    if geometry.geom_type != 'Point' or place['geometry']['type'] != 'point':
                        continue
                    point = Point(*TO_ITM.transform(geometry.x, geometry.y))
                    if point.distance(Point(*place['geometry']['bounds'][:2])) <= .01:
                        addresses[key] = street.strip() + ' ' + house
                except (KeyError, ValueError, TypeError, ShapelyError):
                    continue
    return addresses


def read_saved_layer(layer_id, point, radius, bbox, directory=None):
    title, labels = CAPTURED_POINT_LAYERS[layer_id]
    for as_of, (west, south, east, north), archive, features, _ in layer_snapshots(layer_id, directory):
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
            for p in locations:
                if p.is_empty or not p.distance(center) <= radius:
                    continue
                item = {'x': p.x, 'y': p.y, 'name': str(name), 'layerId': layer_id}
                if layer_id in HEALTH_TABLES:
                    # Many service records only give a town. Never present the
                    # town name a second time as a street address.
                    town = str(properties.get('city_desc') or properties.get('settleme_1') or '').strip()
                    address = str(properties.get('address') or '').strip()
                    item.update(town=town, address=address if address != town else '',
                                provider=str(properties.get('hmo_desc') or '').strip())
                points.append(item)
        except (ValueError, KeyError, TypeError, ShapelyError):
            continue
    return points


@lru_cache(maxsize=64)
def saved_circle_points(x, y, radius, ids, directory=None):
    center = Point(x, y)
    bbox = TO_WGS84.transform_bounds(x-radius, y-radius, x+radius, y+radius)
    points, remaining = [], []
    for layer_id in ids:
        covered = False
        for _, (west, south, east, north), _, features, partial in layer_snapshots(layer_id, directory):
            if not (west <= bbox[2] and south <= bbox[3] and east >= bbox[0] and north >= bbox[1]):
                continue
            points.extend(circle_point_features(features, layer_id, center, radius))
            if not partial and (west <= bbox[0] <= bbox[2] <= east and south <= bbox[1] <= bbox[3] <= north):
                covered = True
                break
        if not covered:
            remaining.append(layer_id)
    return {'points': points, 'remaining_layers': remaining}


def _circle_features(layer_id, layer, bbox, *, request=None):
    if layer_id in SNAPSHOT_POINT_LAYERS or layer_id in HEALTH_TABLES:
        return fetch_object_features(layer, bbox)

    # Unlike a nearest-object preview, the circle needs every page in the
    # same extent. Share the existing six seconds and 4 MB across all pages.
    # Never use the preview cache or retain a partial result across retries.
    table = layer['table']
    url = f'{ARCHIVE}/api/tables/{table}/features'
    bounds = ','.join(map(str, bbox))
    deadline = monotonic() + 6
    rows = []
    for page in range(4):
        offset = len(rows)
        query = urlencode(dict(bbox=bounds, limit=256, offset=offset))
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ValueError('Spatial query deadline')
        try:
            data = (request or fetch_json)(f'{url}?{query}', 1_000_000, **({'timeout': remaining} if page else {}))
        except (HTTPException, OSError) as exc:
            if page:
                raise ValueError('Incomplete spatial continuation') from exc
            raise
        batch = data.get('features')
        more = data.get('exceededTransferLimit')
        if (monotonic() > deadline or data.get('type') != 'FeatureCollection'
                or not isinstance(batch, list) or type(more) is not bool
                or data.get('table', table) != table or data.get('offset', 0) != offset
                or data.get('numberReturned', len(batch)) != len(batch)
                or not 0 <= len(batch) <= data.get('limit', 256) <= 256):
            raise ValueError('Unverified spatial page')
        rows.extend(batch)
        if not more:
            return rows, False
        if not batch or 'offset' not in data:
            break
    return rows, True


def archived_circle_points(x, y, radius, ids, backup=None):
    center = Point(x, y)
    bbox = TO_WGS84.transform_bounds(x-radius, y-radius, x+radius, y+radius)
    if getattr(backup, 'frozen', False):
        points = [p for k in ids for p in circle_point_features(backup.circle[k], k, center, radius)]
        return dict(points=points, complete_layers=sorted(ids), archive_capture=backup.notice(ids))
    cached = set()
    try:
        tables = selected_tables(ids)
    except ArchiveCatalogError as exc:
        if not backup or not archive_outage(exc):
            raise
        tables = backup.tables
        cached.update(ids)
    incomplete = set(ids) - tables.keys()
    points = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        queries = {
            layer_id: pool.submit(copy_context().run, _circle_features, layer_id, tables[layer_id], bbox)
            for layer_id in ids if layer_id in tables and layer_id not in cached
        }
        for layer_id, future in queries.items():
            try:
                features, partial = future.result()
                if partial:
                    incomplete.add(layer_id)
                points.extend(circle_point_features(features, layer_id, center, radius))
            except (HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError, ShapelyError) as exc:
                if backup and archive_outage(exc) and tables[layer_id]['table'] == backup.tables[layer_id]['table']:
                    cached.add(layer_id)
                else:
                    logging.warning('Archive circle layer %s incomplete (%s)', layer_id, type(exc).__name__)
                    incomplete.add(layer_id)
    if incomplete or not backup or not backup.valid():
        incomplete.update(cached)
        cached.clear()
    for layer_id in sorted(cached):
        points.extend(circle_point_features(backup.circle[layer_id], layer_id, center, radius))
    result = {'points': points, 'complete_layers': sorted(set(ids) - incomplete)}
    if cached:
        result['archive_capture'] = backup.notice(cached)
    if incomplete:
        result['incomplete_layers'] = sorted(incomplete)
    return result


def circle_points(query, *, capture=None, directory=None):
    x, y, radius = (float(query[key]) for key in ('x', 'y', 'radius'))
    ids = tuple(dict.fromkeys(query.get('layers', '').split(',')))
    if (not (0 <= x <= 400_000 and 0 <= y <= 900_000 and 0 < radius <= 50_000)
            or not 1 <= len(ids) <= 10 or not all(re.fullmatch(r'\d{1,8}', layer) for layer in ids)):
        raise ValueError('Invalid map circle')
    ids = tuple(sorted(layer_id for layer_id in ids if layer_id not in CADASTRAL_LAYERS))
    if query.get('archive') == '1':
        backup = capture if capture and capture.covers(x, y, radius, ids) else None
        return archived_circle_points(x, y, radius, ids, backup)
    return saved_circle_points(x, y, radius, ids, directory)


def municipal_boundary(geography, city):
    """Read the published town outline, independently of the local records mask."""
    if geography.get('city') != city:
        return None
    local = geography.get('local_map') or {}
    geometry = (local.get('municipality_area') or {}).get('geometry') or {}
    if (geometry.get('crs') != 2039 or geometry.get('type') != 'polygon'
            or not isinstance(geometry.get('wkts'), list) or not geometry['wkts']):
        return None
    try:
        parts = from_wkt(geometry['wkts'])
        if any(part is None or part.geom_type not in ('Polygon', 'MultiPolygon')
               or part.is_empty or not part.is_valid for part in parts):
            return None
        area = union_all(parts)
        x0, y0, x1, y1 = area.bounds
        if area.is_valid and 0 <= x0 < x1 <= 400000 and 0 <= y0 < y1 <= 900000:
            return area
    except (ShapelyError, ValueError, TypeError):
        return None


def boundary_rings(area, *, web_mercator=False):
    if web_mercator:
        area = transform(TO_MERCATOR.transform, area)
    polygons = [area] if area.geom_type == 'Polygon' else area.geoms
    return [p.__geo_interface__['coordinates'] for p in polygons]


def area_pins(features, published_area):
    """Choose an interior pin inside both the source area and this edition's lookup scope."""
    pins = {}
    for feature in features:
        geometry = feature.get('geometry') or {}
        if not (feature.get('id') and feature.get('role_links') and geometry.get('type') == 'polygon'
                and geometry.get('crs') == 2039 and geometry.get('wkts')):
            continue
        try:
            area = union_all(from_wkt(geometry['wkts']))
            if area.is_empty or not area.is_valid or area.geom_type not in ('Polygon', 'MultiPolygon'):
                continue
            pin = area.representative_point()
            # Never clip the displayed source geometry. Only the sample point
            # must lie within the locally published area accepted by map_point.
            if not published_area.covers(pin):
                shared = area.intersection(published_area)
                if not shared.area:
                    continue
                pin = shared.representative_point()
            if area.contains(pin) and published_area.covers(pin):
                pins[feature['id']] = [pin.x, pin.y]
        except (ShapelyError, ValueError, TypeError):
            continue
    return pins


def parcel_documents(places, archive):
    """Only the server's reviewed source references can select a parcel file."""
    candidates = {}
    for records in places.get('records', {}).values():
        for place in records:
            key = place.get('object')
            doc = archive.get(place.get('sha'))
            if not doc or key not in places.get('objects', {}):
                continue
            source = place.get('source_url') or ''
            if not source.startswith(CADASTRE + '?'):
                continue
            query = parse_qs(urlsplit(source).query)
            # Some approved extracts preserve the CRS only in the source URL.
            if query.get('typeNames') != ['parcel_all'] or query.get('srsName') != ['EPSG:3857']:
                continue
            geom = places['objects'][key]['geometry']
            if geom.get('type') == 'polygon' and geom.get('crs') == 2039:
                candidates.setdefault(key, set()).add(doc)
    return {key: next(iter(docs)) for key, docs in candidates.items() if len(docs) == 1}


def parcel_components(geometry, point, raw, digest):
    """Return whole source parcels only when their union exactly equals the outline."""
    if sha256(raw).hexdigest() != digest:
        raise ValueError('Parcel source fingerprint mismatch')
    # A reviewed text copy may prepend a source citation to the GeoJSON.
    source = json.loads(raw[raw.index(b'{'):])
    crs = (source.get('crs') or {}).get('properties', {}).get('name')
    if source.get('type') != 'FeatureCollection' or crs not in (None, 'urn:ogc:def:crs:EPSG::3857', 'EPSG:3857'):
        raise ValueError('Unexpected parcel collection')
    target = union_all([from_wkt(wkt) for wkt in geometry['wkts']])
    if not target.is_valid or target.area <= 0 or not target.covers(point):
        return []
    # The envelope only reduces conversion work. Membership uses full polygons,
    # including holes. A click on a shared edge can belong to both parcels.
    window = box(*TO_MERCATOR.transform_bounds(*target.bounds))
    pieces = {}
    for feature in source['features']:
        original = shape(feature['geometry'])
        if original.geom_type not in ('MultiPolygon', 'Polygon') or not window.intersects(original):
            continue
        part = transform(FROM_MERCATOR.transform, original)
        if not part.is_valid or part.area <= 0 or not target.covers(part):
            continue
        values = feature['properties']
        key = (values['gush_num'], values.get('gush_suffix') or 0, values['parcel'])
        if not all(type(v) is int and v >= 0 for v in key):
            return []
        pieces.setdefault(key, []).append(part)
    combined = {key: union_all(parts) for key, parts in pieces.items()}
    if not combined or not union_all(list(combined.values())).equals(target):
        return []
    rows = []
    for key, part in sorted(combined.items()):
        if any(part.relate_pattern(other, 'T********') for k, other in combined.items() if k < key):
            return []  # Competing identifiers for the same ground.
        block, suffix, parcel = key
        row = dict(block=f'{block}/{suffix}' if suffix else str(block),
                   parcel=str(parcel), at_point=part.covers(point))
        # A sample is for comparison only. Verify the rounded GovMap URL
        # coordinates are interior, even for a thin or non-convex parcel.
        sample = part.representative_point()
        sample = Point(round(sample.x, 2), round(sample.y, 2))
        if part.contains(sample):
            row['sample'] = {'x': sample.x, 'y': sample.y}
        rows.append(row)
    return rows


def covering_features(layer, x, y, keys):
    """Restrict GovMap results to polygons that contain or touch the ITM point."""
    east, north = TO_MERCATOR.transform(x, y)
    point = Point(east, north)
    query = urlencode({
        'service': 'WFS', 'version': '2.0.0', 'request': 'GetFeature',
        'typeNames': layer, 'outputFormat': 'application/json',
        'srsName': 'EPSG:3857', 'count': 8,
        'CQL_FILTER': f'INTERSECTS(shape,POINT({east:.3f} {north:.3f}))',
        'propertyName': ','.join(['shape', *keys]),
    })
    url = f'{CADASTRE}?{query}'
    # Allow one more attempt for a lost connection to the mapping service.
    # An HTTP refusal, a malformed collection and an empty result are final.
    try:
        result = fetch_json(url, 4_000_000)
    except (TimeoutError, ConnectionError, URLError) as exc:
        if not isinstance(getattr(exc, 'reason', exc), (TimeoutError, ConnectionError)):
            raise
        result = fetch_json(url, 4_000_000)
    if result.get('type') != 'FeatureCollection' or not isinstance(result.get('features'), list):
        raise ValueError('Invalid polygon response')
    rows = []
    for feature in result['features']:
        if not feature.get('geometry'):
            raise ValueError('Missing polygon geometry')
        if shape(feature['geometry']).covers(point):
            rows.append(feature['properties'])
    return rows, url


def preserved_polygon(polygon):
    # Some map rings touch at a vertex instead of encoding a separate
    # hole. Keep every edge and the original area, or decline the repair.
    if polygon.is_valid:
        return polygon
    split = make_valid(polygon)
    if (split.geom_type not in ('Polygon','MultiPolygon') or not split.is_valid
            or abs(split.area - polygon.area) > 1e-6 or not split.boundary.equals(polygon.boundary)):
        return None
    return split


@lru_cache(maxsize=3)
def transport_index(layer, hour):
    # Each layer has its own publication cycle. Do not merge old stop
    # locations from the archive's multi-version search into this snapshot.
    dataset, types = TRANSPORT_LAYERS[layer]
    features, version = archive_snapshot(dataset)
    summary = version.get('change_summary') or {}
    if (not features or summary.get('total_rows') != len(features)
            or version.get('dataset_source_type') != 'govmap'
            or (summary.get('scrape_metadata') or {}).get('source_url') != GOVMAP+'?lay='+layer):
        raise ValueError('Incomplete or unexpected transport snapshot')
    geometries, records = [], []
    for feature in features:
        props = feature['properties']
        geometry = shape(feature['geometry'])
        if geometry.geom_type not in types or geometry.is_empty:
            raise ValueError('Unexpected transport geometry')
        if layer == '20':
            # A parent station is not an additional platform. A stop
            # code can be shared by multiple distinct boarding points.
            if str(props['location_type']) == '1':
                continue
            if str(props['location_type']) != '0':
                raise ValueError('Unknown stop type')
            if geometry.geom_type == 'MultiPoint':
                if len(geometry.geoms) != 1:
                    raise ValueError('Ambiguous stop location')
                geometry = geometry.geoms[0]
        geometries.append(geometry)
        records.append(props)
    if not geometries:
        raise ValueError('Empty transport index')
    projected = project(geometries, TO_ITM.transform, interleaved=False)
    return STRtree(projected), records, datetime.fromisoformat(version['detected_at']).date().isoformat()


def read_transport(layer, x, y, radius):
    tree, records, archived = transport_index(layer, int(time() // 3600))
    pin = Point(x, y)
    # A delegated site must contain the selected point. For a road we
    # report distance to its line, never transfer its authority to the pin.
    is_site = layer == '239488'
    extent = pin if is_site else box(x-radius,y-radius,x+radius,y+radius)
    items, stops = [], {}
    partial = False
    for index in tree.query(extent):
        geometry, row = tree.geometries[index], records[index]
        if is_site:
            # A single authority can have disconnected components spanning
            # many cities. Check only components whose bounds contain the pin.
            parts = geometry.geoms if geometry.geom_type=='MultiPolygon' else [geometry]
            candidates = [preserved_polygon(p) for p in parts if p.envelope.covers(pin)]
            partial |= any(p is None for p in candidates)
            if not any(p is not None and p.covers(pin) for p in candidates):
                continue
        elif not geometry.is_valid:
            partial = True
            continue
        distance = 0 if is_site else geometry.distance(pin)
        if not isfinite(distance):
            partial = True
            continue
        if distance > radius:
            continue
        if layer == '20':
            item = dict(code=str(row.get('stop_code') or '').strip(),
                        name=(row.get('stop_name') or '').strip())
            if not item['name'] or not item['code']:
                partial = True
                continue
            # A terminal can publish many platforms at a single position.
            # Use the full coordinates, not rounded distances or names alone.
            key = (item['code'], item['name'], geometry.x, geometry.y)
            if key in stops:
                stops[key]['records'] += 1
                if desc := (row.get('stop_desc') or '').strip():
                    stops[key]['descriptions'].append(desc)
                continue
            item['records'] = 1
            desc = (row.get('stop_desc') or '').strip()
            item['descriptions'] = [desc] if desc else []
            stops[key] = item
        else:
            item = dict(authority=(row.get('trafauth') or '').strip(),
                        code=str(row.get('trafcode') or '').strip(),
                        name=(row.get('name' if is_site else 'roadname') or '').strip())
            if not item['authority'] or not item['code'].isdecimal():
                partial = True
                continue
            if not is_site:
                item['number'] = row.get('roadnumber')
        p = pin if is_site else nearest_points(pin, geometry)[1]
        item.update(distance_m=round(distance,2), point=dict(x=p.x,y=p.y))
        items.append(item)
    for stop in stops.values():
        stop['descriptions'] = sorted(set(stop['descriptions']))
    items.sort(key=lambda item:(item['distance_m'],item['code'],item['name'],item['point']['x'],item['point']['y']))
    # Keep every overlapping authority and all ties at the display cutoff.
    visible = items if is_site or len(items)<=10 else [r for r in items if r['distance_m']<=items[9]['distance_m']]
    return dict(status='partial' if partial else 'ok' if items else 'empty',
                items=visible, total=len(items), archived_at=archived,
                source_url=f'{ARCHIVE}/archive/{TRANSPORT_LAYERS[layer][0]}')


@lru_cache(maxsize=4)
def drainage_boundaries(layer, hour):
    dataset, label_key, code_key = DRAINAGE_AREAS[layer]
    features, version = archive_snapshot(dataset)
    expected = (version.get('change_summary') or {}).get('total_rows')
    if not features or expected != len(features) or version.get('dataset_source_type') != 'govmap':
        raise ValueError('Incomplete drainage layer')
    rows = []
    for feature in features:
        polygon = shape(feature['geometry'])
        properties = feature['properties']
        name = properties[label_key]
        if (polygon.geom_type not in ('Polygon', 'MultiPolygon') or polygon.is_empty
                or not polygon.is_valid or not isinstance(name, str) or not name.strip()):
            raise ValueError('Invalid drainage boundary')
        code = str(properties.get(code_key) or '').strip()
        rows.append((polygon, dict(name=name.strip(), code=code if code.isdecimal() else None)))
    return rows, datetime.fromisoformat(version['detected_at']).date().isoformat()


def read_drainage_area(layer, x, y):
    rows, archived_at = drainage_boundaries(layer, int(time() // 3600))
    # Preserve shared boundaries. Do not substitute a nearby polygon for an
    # uncovered point, or infer a river's name from the basin containing it.
    pin = Point(*TO_WGS84.transform(x, y))
    matches = [item for polygon, item in rows if polygon.covers(pin)]
    return dict(status='ok' if matches else 'empty', areas=matches, archived_at=archived_at,
                source_url=f'{ARCHIVE}/archive/{DRAINAGE_AREAS[layer][0]}')


@lru_cache(maxsize=4)
def tender_boundaries(layer, hour):
    features, version = archive_snapshot(TENDER_LAYERS[layer])
    if (not features or version.get('dataset_source_type') != 'govmap'
            or (version.get('change_summary') or {}).get('total_rows') != len(features)):
        raise ValueError('Incomplete land tender layer')
    rows, seen, repeated = [], set(), set()
    for feature in features:
        polygon = shape(feature['geometry'])
        fields = feature['properties']
        number = fields['michrazname'].strip()
        if (polygon.geom_type not in ('Polygon', 'MultiPolygon') or polygon.is_empty
                or not polygon.is_valid or not re.fullmatch(r'[0-9]{1,4}/[0-9]{4}', number)):
            raise ValueError('Invalid land tender geometry or identifier')
        item = dict(number=number)
        if layer == '362':
            serial, year = number.split('/')
            url = TENDER_URL + year + serial.zfill(4)
            # Never follow a URL supplied by an archive row.
            if fields.get('url') == url:
                item['url'] = url
        else:
            item['area'] = fields['mismigrash'].strip()
            if not item['area']:
                raise ValueError('Missing tender area identifier')
        key = (number, item.get('area'))
        if key in seen:
            repeated.add(key)
        seen.add(key)
        rows.append((polygon, item))
    for _, item in rows:
        if (item['number'], item.get('area')) in repeated:
            item['ambiguous'] = True
    return rows, datetime.fromisoformat(version['detected_at']).date().isoformat()


def tender_at(layer, pin):
    try:
        rows, date = tender_boundaries(layer, int(time() // 3600))
        items = [item for polygon, item in rows if polygon.covers(pin)]
        return dict(status='ok' if items else 'empty', items=items, archived_at=date,
                    source_url=f'{ARCHIVE}/archive/{TENDER_LAYERS[layer]}')
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ShapelyError):
        return dict(status='unavailable', items=[])


@lru_cache(maxsize=64)
def tender_register(number, area, hour):
    # The symbol on the tender map is a MitchamName. It can refer to
    # multiple planning plots and parcels. Never pair those lists by index.
    serial, year = number.split('/')
    identifier = year + serial.zfill(4)
    record = fetch_json(TENDER_API + identifier, 2_000_000)
    if str(record['MichrazID']) != identifier or record['MichrazName'].strip() != number:
        raise ValueError('Tender mismatch')
    rows = [row for row in record['Tik'] if (row.get('MitchamName') or '').strip() == area]
    if len(rows) != 1:
        return dict(status='unmatched')
    row = rows[0]
    ticket = row['TikID']
    if not ticket or str(row['MichrazID']) != identifier:
        raise ValueError('Tender area mismatch')

    def pairs(name, left, right):
        result = []
        for item in row.get(name) or []:
            if item['TikID'] != ticket or str(item['MichrazID']) != identifier:
                raise ValueError('Tender detail mismatch')
            pair = [item[left].strip(), item[right].strip()]
            if not all(pair):
                raise ValueError('Incomplete tender detail')
            result.append(pair)
        return result

    plots = pairs('TochnitMigrash', 'Tochnit', 'MigrashName')
    parcels = pairs('GushHelka', 'Gush', 'Helka')
    return dict(status='ok' if plots or parcels else 'unmatched', plots=plots, parcels=parcels)


def read_tenders(ids, x, y):
    pin = Point(*TO_WGS84.transform(x, y))
    layers = [key for key in TENDER_LAYERS if key in ids]
    # Independent publication dates mean one archive may lag the other.
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {layer: pool.submit(copy_context().run, tender_at, layer, pin) for layer in layers}
        data = {layer: job.result() for layer, job in jobs.items()}
    if len(layers) == 2:
        bounds, areas = data['362']['items'], data['363']['items']
        if (len(bounds) == len(areas) == 1 and bounds[0].get('url')
                and not bounds[0].get('ambiguous') and not areas[0].get('ambiguous')
                and bounds[0]['number'] == areas[0]['number']):
            try:
                data['register'] = tender_register(bounds[0]['number'], areas[0]['area'], int(time() // 3600))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
                data['register'] = dict(status='unavailable')
    return data


@lru_cache(maxsize=3)
def nature_boundaries(layer, hour):
    features, version = archive_snapshot(NATURE_LAYERS[layer])
    if (not features or version.get('dataset_source_type') != 'govmap'
            or (version.get('change_summary') or {}).get('total_rows') != len(features)):
        raise ValueError('Incomplete open space layer')
    rows = []
    for feature in features:
        polygon = transform(TO_ITM.transform, shape(feature['geometry']))
        fields = feature['properties']
        if (polygon.geom_type not in ('Polygon', 'MultiPolygon') or polygon.is_empty
                or not all(map(isfinite, polygon.bounds)) or not isinstance(fields, dict)):
            raise ValueError('Invalid open space feature')
        # An invalid ring cannot support a containment or distance claim.
        # Its envelope lets us warn only on queries that could be affected.
        if not polygon.is_valid:
            rows.append((polygon.envelope, None))
            continue
        if layer == '303':
            # Preserve the overall value published by the source. Some units
            # have no individual ratings, and one has no ratings at all.
            km2 = fields.get('km2')
            item = dict(region=fields.get('name_hativ'), unit=fields.get('name_yehid'),
                        km2=km2 if isinstance(km2, (float, int)) and 0 < km2 < 100000 else None,
                        overall=fields.get('regishut_k'),
                        ratings=[dict(label=label, value=fields[key]) for key, label in LANDSCAPE_FIELDS
                                 if fields.get(key)])
        else:
            item = dict(name=fields['park_heb_n'], category=fields['park_type_'],
                        plan=fields.get('plan_numbe'), designation=fields['status_des'])
            if not all((item['name'], item['category'], item['designation'])):
                raise ValueError('Missing reserve information')
        rows.append((polygon, item))
    return rows, datetime.fromisoformat(version['detected_at']).date().isoformat()


def read_nature(layer, x, y, radius):
    rows, date = nature_boundaries(layer, int(time() // 3600))
    pin = Point(x, y)
    # Landscape ratings always refer to the unit at the pin. Only the two
    # park layers can use the Reader's chosen radius, measured in ITM metres.
    reach = 0 if layer == '303' else radius
    items, partial = [], False
    for polygon, item in rows:
        if not polygon.dwithin(pin, reach):
            continue
        if item is None:
            partial = True
            continue
        if layer == '303':
            items.append(item)
        else:
            items.append(dict(item, at_point=polygon.covers(pin), distance_m=polygon.distance(pin)))
    items.sort(key=lambda item: item.get('distance_m', 0))
    return dict(status='partial' if partial else 'ok' if items else 'empty', items=items, radius_m=reach,
                archived_at=date, source_url=f'{ARCHIVE}/archive/{NATURE_LAYERS[layer]}')


def read_water_lines(x, y, radius):
    # GovMap supplies a rectangular search, while the Reader displays a circle.
    # Work in the Israeli grid (metres), including for the closest point on a line.
    url = CADASTRE + '?' + urlencode({
        'service': 'WFS', 'version': '2.0.0', 'request': 'GetFeature',
        'typeNames': 'water_flow', 'outputFormat': 'application/json', 'srsName': 'EPSG:2039',
        'count': 1500, 'propertyName': 'shape,fname,data_year,uniq_id',
        'bbox': f'{x-radius},{y-radius},{x+radius},{y+radius},EPSG:2039',
    })
    data = fetch_json(url, 5_000_000)
    rows = data['features']
    if (data.get('type') != 'FeatureCollection' or not isinstance(rows, list)
            or data.get('numberReturned') != len(rows)
            or (rows and data['crs']['properties']['name'] != 'urn:ogc:def:crs:EPSG::2039')):
        raise ValueError('Invalid water line response')
    # A truncated result cannot establish either the nearest line or absence.
    if data.get('numberMatched') != len(rows) or data.get('exceededTransferLimit'):
        return {'status': 'partial'}
    pin = Point(x, y)
    hits = []
    for feature in rows:
        line = shape(feature['geometry'])
        if line.geom_type not in ('LineString', 'MultiLineString') or line.is_empty or not line.is_valid:
            raise ValueError('Invalid water line')
        distance = line.distance(pin)
        if distance <= radius:
            attrs = feature['properties']
            hits.append((distance, line, attrs))
    if not hits:
        return {'status': 'empty', 'radius_m': radius}
    hits.sort(key=lambda hit: hit[0])
    # At a junction more than one line can be equally close. A named line
    # farther away must never lend its name to an unnamed segment.
    nearest = []
    for distance, line, attrs in hits:
        if distance > hits[0][0] + 0.001:
            break
        p = nearest_points(pin, line)[1]
        name = str(attrs.get('fname') or '').strip()
        year = attrs.get('data_year')
        nearest.append(dict(name=name or None, year=year if type(year) is int and 1800 <= year <= 2100 else None,
                            point={'x': p.x, 'y': p.y}))
    return dict(status='ok', radius_m=radius, distance_m=round(hits[0][0], 2), nearest=nearest)


def read_authorities(x, y):
    # Multiple administrative polygons may meet on a boundary. Return each
    # authority with its source caveat rather than choosing the closest town.
    fields = {'sug_muni': 'סוג רשות', 'cr_pnim': 'קוד רשות משרד הפנים',
              'machoz': 'מחוז', 'hearot': 'הערות המקור'}
    rows, url = covering_features('regional_authorities', x, y, ['muni_heb', *fields])
    matches = []
    for row in rows:
        if not row.get('muni_heb'):
            raise ValueError('Missing authority name')
        matches.append({
            'name': row['muni_heb'], 'layer': 'רשויות מקומיות', 'distance_m': 0,
            'fields': [{'label': label, 'value': str(row[key])}
                       for key, label in fields.items() if row.get(key) is not None and str(row[key]).strip()],
            'source_url': url,
        })
    return matches


def read_cadastre(ids, x, y):
    """Use the official geometry at the click, without snapping to a nearby parcel."""
    for layer_id, layer_name in CADASTRAL_LAYERS.items():
        if layer_id not in ids:
            continue
        parcel_layer = layer_name == 'parcel_all'
        keys = ['gush_num', 'gush_suffix', 'status_text']
        if parcel_layer:
            keys.append('parcel')
        rows, url = covering_features(layer_name, x, y, keys)
        matches = {}
        for properties in rows:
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


def click_radius(resolution):
    return min(32, max(5, 12 * resolution))


def read_archive_layers(ids, x, y, resolution, *, backup=None, status=None, directory=None):
    if not ids:
        return [], False
    # Approximate the clickable icon area with a small radius, then check
    # distance against the real geometry rather than the bounding box.
    radius = click_radius(resolution)
    bbox = TO_WGS84.transform_bounds(x-radius, y-radius, x+radius, y+radius)
    point = Point(x, y)
    matches, remote_ids = [], []
    for layer_id in ids:
        saved = read_saved_layer(layer_id, point, radius, bbox, directory) if layer_id in CAPTURED_POINT_LAYERS else []
        if saved:
            matches.extend(saved)
        else:
            remote_ids.append(layer_id)
    if not remote_ids:
        matches.sort(key=lambda row: row[0])
        return [details for _, details in matches], False
    if getattr(backup, 'frozen', False):
        status['archive_capture'] = backup.notice(remote_ids)
        for layer in remote_ids:
            nearby, _ = read_layer(backup.tables[layer], point, radius, bbox, captured=backup.circle[layer])
            matches.extend(nearby)
        matches.sort(key=lambda row: row[0])
        return [details for _, details in matches], False
    cached = set()
    try:
        tables = selected_tables(remote_ids)
    except (OSError, ValueError, KeyError) as exc:
        if not backup or not archive_outage(exc):
            return [details for _, details in matches], True
        tables = backup.tables
        cached.update(remote_ids)
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {layer: pool.submit(copy_context().run, read_layer, tables[layer], point, radius, bbox)
                for layer in remote_ids if layer in tables and layer not in cached}
        limited = len(jobs) + len(cached) < len(remote_ids)
        for layer, job in jobs.items():
            try:
                nearby, incomplete = job.result()
                matches.extend(nearby)
                limited |= incomplete
            except (HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError, ShapelyError) as exc:
                if backup and archive_outage(exc) and tables[layer]['table'] == backup.tables[layer]['table']:
                    cached.add(layer)
                else:
                    limited = True
    if cached and not limited and backup.valid():
        status['archive_capture'] = backup.notice(cached)
        for layer in sorted(cached):
            nearby, _ = read_layer(backup.tables[layer], point, radius, bbox, captured=backup.point[layer])
            matches.extend(nearby)
    elif cached:
        limited = True
    matches.sort(key=lambda row: row[0])
    return [details for _, details in matches], limited


@lru_cache(maxsize=64)
def census_rows(code, hour):
    # Only the locality code goes to the table service. A truncated table
    # must never make a subdivided city look like a single reporting area.
    url = CBS_CENSUS + '&' + urlencode({
        'filters': json.dumps({'LocalityCode': code}, separators=(',', ':')),
        'fields': 'LocalityCode,LocNameHeb,StatArea,StatAreaCmb,pop_approx,age0_19_pcnt,age20_64_pcnt,age65_pcnt',
        'limit': 500,
    })
    data = fetch_json(url, 500_000)
    result = data['result']
    rows = result['records']
    if (data.get('success') is not True or not isinstance(rows, list) or result['total'] != len(rows)
            or any(row['LocalityCode'] != code for row in rows)):
        raise ValueError('Incomplete or unrelated census records')
    return rows, url


def read_census(x, y):
    data = fetch_json(CBS_AREAS + '?' + urlencode({
        'f': 'json', 'geometry': f'{x},{y}', 'inSR': 2039, 'geometryType': 'esriGeometryPoint',
        'spatialRel': 'esriSpatialRelIntersects', 'returnGeometry': 'false',
        'outFields': 'SEMEL_YISHUV,STAT_2022',
    }), 64_000)
    areas = data['features']
    if not isinstance(areas, list) or data.get('error') or data.get('exceededTransferLimit'):
        raise ValueError('Incomplete census area response')
    if not areas:
        return {'status': 'outside'}
    if len(areas) != 1:
        return {'status': 'boundary'}
    location = areas[0]['attributes']
    code, area = location['SEMEL_YISHUV'], location['STAT_2022']
    if type(code) is not int or code <= 0 or type(area) is not int or area <= 0:
        return {'status': 'unpublished'}
    rows, url = census_rows(str(code), int(time() // 3600))
    # A combined publication (e.g. 12+11) belongs to every listed area.
    # Never silently substitute the city total for a missing area in a city
    # which publishes finer data. Some small localities have only a total.
    specific = [r for r in rows if r['StatArea'] is not None or r['StatAreaCmb'] is not None]
    matches = [(r, r['StatAreaCmb'].split('+')) for r in specific
               if str(area) in r['StatAreaCmb'].split('+')]
    if not specific and len(rows) == 1:
        matches = [(rows[0], [])]
    if len(matches) != 1:
        return {'status': 'unpublished'}
    row, members = matches[0]
    if members and (members[0] != row['StatArea'] or len(set(members)) != len(members)
                    or not all(m.isdecimal() for m in members)):
        return {'status': 'unpublished'}
    count, name = row['pop_approx'], row['LocNameHeb']
    if type(count) is not int or count <= 0 or not isinstance(name, str) or not name.strip():
        return {'status': 'unpublished'}
    percentages = []
    for field in ('age0_19_pcnt', 'age20_64_pcnt', 'age65_pcnt'):
        value = row.get(field)
        # Suppressed cells stay empty. Do not reconstruct from rounded shares.
        if value is None:
            percentages.append(None)
        elif type(value) not in (float, int, str) or not 0 <= float(value) <= 100:
            raise ValueError('Invalid census percentage')
        else:
            percentages.append(float(value))
    return dict(status='ok', locality=name, code=code, area=area, members=members,
                population=count, age_percent=percentages, source_url=url)


def planning_point(endpoint, x, y, fields, **options):
    with answer_timing.span('Planning'):
        return _planning_point(endpoint, x, y, fields, **options)


def _planning_point(endpoint, x, y, fields, **options):
    url = endpoint + '?' + urlencode({
        'geometry': f'{x},{y}', 'geometryType':'esriGeometryPoint', 'inSR':2039,
        'spatialRel':'esriSpatialRelIntersects', 'where':'1=1', 'f':'json',
        'outFields':fields, 'returnGeometry':'false', **options,
    })
    # The Planning Administration endpoint rejected the Python runtime's TLS
    # handshake on macOS. Use the system HTTPS client with certificate checks
    # enabled, no user config and a fixed origin. Never pass a shell command.
    # One fresh connection after a curl timeout stays inside the Reader's
    # 18-second budget. Do not repeat HTTP errors or invalid replies.
    for attempt in range(2):
        try:
            response = subprocess.run(['curl','-q','--proto','=https','--fail','--silent','--compressed',
                '--max-time','7','--max-filesize','2000000',url],
                check=True, capture_output=True, timeout=9)
            break
        except subprocess.SubprocessError as exc:
            if not attempt and isinstance(exc, subprocess.CalledProcessError) and exc.returncode == 28:
                continue
            raise OSError('Planning service unavailable') from exc
    data = json.loads(response.stdout)
    if not isinstance(data,dict) or not isinstance(data.get('features'),list) or data.get('error'):
        raise ValueError('Invalid planning service response')
    return data


def read_canopy(x, y, radius):
    """Measure the union of mapped crowns inside a small ITM circle."""
    bounds = box(x-radius, y-radius, x+radius, y+radius)
    data = planning_point(CANOPY + '/query', x, y, 'FID', f='geojson',
                          geometry=','.join(map(str, bounds.bounds)), outSR=2039,
                          geometryType='esriGeometryEnvelope', returnGeometry='true')
    # This service does not support paging. A truncated response cannot
    # establish an area, even if every returned polygon looks plausible.
    if (data.get('type') != 'FeatureCollection' or data.get('exceededTransferLimit')
            or (data.get('properties') or {}).get('exceededTransferLimit')
            or len(data['features']) >= 2000
            or data.get('crs', {}).get('properties', {}).get('name') != 'EPSG:2039'):
        raise ValueError('Incomplete tree canopy or unknown coordinates')
    circle = Point(x, y).buffer(radius, quad_segs=128)
    parts = []
    for feature in data['features']:
        raw = feature['geometry']
        if raw['type'] not in ('Polygon', 'MultiPolygon'):
            raise ValueError('Unexpected canopy geometry')
        crown = preserved_polygon(shape(raw))
        if crown is None or crown.is_empty or not bounds.intersects(crown):
            raise ValueError('Invalid canopy footprint')
        clipped = circle.intersection(crown)
        if clipped.area > 0:
            parts.append(clipped)
    if not parts:
        return dict(status='empty')
    # Merge overlapping outlines before measuring. Keep the inner rings
    # so openings in a crown are also left clear on the map.
    merged = union_all(parts)
    polygons = [merged] if merged.geom_type == 'Polygon' else list(merged.geoms)
    wkts = [part.wkt for part in polygons if part.geom_type == 'Polygon']
    if not wkts or not merged.is_valid or not 0 < merged.area <= circle.area + .001:
        raise ValueError('Inconsistent canopy area')
    return dict(status='ok', radius_m=radius, area_m2=merged.area, wkts=wkts)


def read_jurisdiction(layer, x, y):
    service, fields = JURISDICTIONS[layer]
    # This service rejects pagination, including resultRecordCount. Its
    # advertised maximum is 1,000 features. Never select a nearest town.
    url = f'{PLANNING_BOUNDARIES}{service}'
    data = planning_point(url + '/query', x, y, ','.join(fields))
    partial = data.get('exceededTransferLimit') or len(data['features']) >= 1000
    rows = []
    for feature in data['features']:
        row = feature.get('attributes') if isinstance(feature, dict) else None
        if not isinstance(row, dict) or not fields.keys() <= row.keys():
            partial = True
            continue
        if any(value is not None and not isinstance(value, str) for key, value in row.items() if key in fields):
            partial = True
            continue
        item = {dest:(row[key] or '').strip() for key,dest in fields.items()}
        # A municipality polygon can have blank committee fields. The
        # authority name must never be used to fill in the committee.
        if layer == '124' and not item['name'] and not item['code'] and item['authority']:
            item = {'name':None}
        elif not item['name'] or (layer == '202' and not item['code'].isdecimal()):
            partial = True
            continue
        if item not in rows:
            rows.append(item)
    return dict(status='partial' if partial else 'ok' if rows else 'empty', items=rows, source_url=url)


def read_plans(x, y):
    """Request the blue lines intersecting the actual point, independent of map zoom."""
    fields = ('pl_id,pl_number,pl_name,pl_url,station_desc,entity_subtype_desc,'
              'pl_date_8,last_update_date,pl_landuse_string')
    data = planning_point(XPLAN, x, y, fields, resultRecordCount=100)
    plans = {}
    # Some ArcGIS services omit the transfer flag even at the page limit.
    incomplete = bool(data.get('exceededTransferLimit', len(data['features']) >= 100))
    for feature in data['features']:
        row = feature.get('attributes') if isinstance(feature, dict) else None
        if not isinstance(row, dict):
            incomplete = True
            continue
        number = str(row.get('pl_number') or '').strip()
        if not number:
            incomplete = True
            continue
        fields = [{'label':'מספר תכנית','value':number}]
        if row.get('entity_subtype_desc'):
            fields.append({'label':'סוג תכנית','value':str(row['entity_subtype_desc'])})
        if row.get('station_desc'):
            fields.append({'label':'סטטוס במקור','value':str(row['station_desc'])})
        # The record update can be much later than publication. A missing
        # publication date is never filled from the status or update date.
        for key, label in [('pl_date_8', 'פרסום ברשומות'), ('last_update_date', 'עדכון במקור')]:
            stamp = row.get(key)
            if type(stamp) in (float, int) and 0 < stamp < 4102444800000:
                fields.append({'label':label,'value':datetime.fromtimestamp(
                    stamp/1000, timezone.utc).strftime('%d.%m.%Y')})
            elif key == 'pl_date_8':
                fields.append({'label':label,'value':'אין תאריך במקור'})
        item = dict(name=row.get('pl_name') or number, layer='קווים כחולים · מינהל התכנון',
                    fields=fields, distance_m=0)
        # The blue line describes a whole plan. Its uses must stay separate
        # from the parcel and from the designation of any individual cell.
        uses = row.get('pl_landuse_string')
        if isinstance(uses, str) and uses.strip():
            item['plan_land_uses'] = uses.strip()
        # GovMap layer 14 exposes the edition (pl_id), whereas the Mavat
        # document link contains the master ID. Never substitute one for the other.
        edition = row.get('pl_id')
        if type(edition) in (int, float) and 0 < edition < 2**53 and edition == int(edition):
            item['edition_id'] = str(int(edition))
        link = row.get('pl_url') or ''
        if isinstance(link, str) and link.startswith('https://mavat.iplan.gov.il/'):
            item['plan_url'] = link
        plans[(number, item.get('edition_id'))] = item
    return list(plans.values()), incomplete


def lookup(query, *, capture=None, directory=None):
    x, y, resolution = (float(query[k]) for k in ('x', 'y', 'resolution'))
    layers = query.get('layers', '')
    ids = layers.split(',') if layers else BASE_POINT_LAYER_IDS
    if not (0 <= x <= 400_000 and 0 <= y <= 900_000 and 0 < resolution <= 10000):
        raise ValueError('Invalid map click')
    # This is a separate Planning Administration service, without a
    # corresponding numeric GovMap layer ID. Never send it to GovMap.
    if layers == 'canopy':
        radius = float(query.get('radius', 0))
        if not 0 < radius <= 100:
            raise ValueError('Invalid canopy radius')
        try:
            canopy = read_canopy(x,y,radius)
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ShapelyError):
            canopy = dict(status='unavailable')
        return dict(canopy=canopy, source_url=CANOPY_SOURCE)
    if not 1 <= len(ids) <= 10 or not all(re.fullmatch(r'\d{1,8}', layer) for layer in ids):
        raise ValueError('Invalid map click')
    ids = list(dict.fromkeys(ids))
    position = f'{x:.2f},{y:.2f}'
    source = GOVMAP + '?' + urlencode({
        'c': position, 'lay': ','.join(ids), 'bs': f"{','.join(ids)}|{position}",
        'z': max(0, min(17, int(query['level']))),
    })
    # Never substitute a nearby polygon for the parcel or plan at the click.
    # A dense neighbourhood can have more than six overlapping plans. Keep
    # those results separate from the short list of nearby map features.
    if '53' in ids:
        radius = float(query.get('radius', 500))
        if not 0 < radius <= 2000:
            raise ValueError('Invalid water line radius')
    if NATURE_LAYERS.keys() & set(ids):
        nature_radius = float(query.get('radius', 0))
        if not 0 <= nature_radius <= 2000:
            raise ValueError('Invalid open space radius')
    # Keep ordinary base-map stop clicks on the existing point lookup.
    transport = TRANSPORT_LAYERS.keys() & set(ids) if layers and 'radius' in query else set()
    if transport:
        transport_radius = float(query['radius'])
        if not 0 < transport_radius <= 2000:
            raise ValueError('Invalid transport radius')
    other = [layer for layer in ids if layer not in transport
             and layer not in CADASTRAL_LAYERS and layer not in DRAINAGE_AREAS
             and layer not in TENDER_LAYERS and layer not in NATURE_LAYERS
             and layer not in JURISDICTIONS and layer not in ('203', '125', '13', '53')]
    status = {}
    backup = capture if capture and capture.covers_point(x, y, resolution, other, int(query['level'])) else None
    matches, limited = read_archive_layers(other, x, y, resolution, backup=backup, status=status,
                                           directory=directory)
    result = {'govmap_url':source, 'matches':matches[:6], 'limited':limited or len(matches)>6, **status}
    for layer in transport:
        try:
            part = read_transport(layer, x, y, transport_radius)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ShapelyError):
            part = dict(status='unavailable')
        result.setdefault('transport', {})[layer] = part
        result['limited'] |= part['status'] in ('partial','unavailable')
    if TENDER_LAYERS.keys() & set(ids):
        result['tenders'] = read_tenders(ids, x, y)
        result['limited'] |= any(part['status'] in ('unavailable', 'unmatched')
                                 for part in result['tenders'].values())
    for layer in ids:
        if layer in JURISDICTIONS:
            try:
                region = read_jurisdiction(layer, x, y)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                region = {'status': 'unavailable'}
            result.setdefault('jurisdictions', {})[layer] = region
            result['limited'] |= region['status'] in ('unavailable', 'partial')
            continue
        if layer in NATURE_LAYERS:
            try:
                nature = read_nature(layer, x, y, nature_radius)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ShapelyError):
                nature = {'status': 'unavailable'}
            result.setdefault('nature', {})[layer] = nature
            result['limited'] |= nature['status'] in ('partial', 'unavailable')
            continue
        if layer != '53' and layer not in DRAINAGE_AREAS:
            continue
        try:
            water = read_water_lines(x, y, radius) if layer == '53' else read_drainage_area(layer, x, y)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ShapelyError):
            water = {'status': 'unavailable'}
        result.setdefault('drainage', {})[layer] = water
        result['limited'] |= water['status'] in ('partial', 'unavailable')
    if '13' in ids:
        try:
            result['census'] = read_census(x, y)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            result.update(census={'status': 'unavailable'}, limited=True)
    if '125' in ids:
        try:
            authorities = read_authorities(x, y)
            result['matches'].extend(authorities)
            result['authority_status'] = 'ok' if authorities else 'empty'
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ShapelyError):
            result.update(authority_status='unavailable', limited=True)
    if '203' in ids:
        try:
            plans, partial = read_plans(x,y)
            result['plans'] = plans
            result['plans_status'] = 'partial' if partial else 'ok'
            result['limited'] |= partial
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            result.update(plans=[], plans_status='unavailable', limited=True)
    if not any(layer in CADASTRAL_LAYERS for layer in ids):
        return result
    try:
        land = read_cadastre(ids, x, y)
        result['matches'].extend(land)
        result['cadastre_status'] = 'ok' if land else 'empty'
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ShapelyError):
        result.update(cadastre_status='unavailable', limited=True)
    return result
