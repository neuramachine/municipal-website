"""Private, inventory-pinned archive pages for the reviewed Reader map requests."""
from hashlib import sha256
import json
import logging
from pathlib import Path
import sys
from time import sleep, time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent)]
import map_objects as maps
import packing_parity as parity

FILE = 'archive-pages.json'
MAX_AGE = 24 * 3600


def edition_id(manifest):
    """Bind the archived pages, evidence and all resident inputs to one edition."""
    files = manifest['files']
    inputs = [manifest['snapshot'], files[FILE], files['resident/' + parity.REFERENCE_FILE]]
    if 'map_capture_snapshot' in manifest:
        inputs.append(manifest['map_capture_snapshot'])
    return sha256(json.dumps(inputs, separators=(',', ':')).encode()).hexdigest()


class Capture:
    frozen = False

    """Re-parse the original spatial pages, including proof of empty layers."""

    def __init__(self, data, snapshot, reference, *, directory=None):
        query = parity.MAP_POINT
        self.source = maps.ARCHIVE
        self.at = data['captured']
        if (data['source'] != maps.ARCHIVE or data['snapshot'] != snapshot
                or data['query'] != parity.archive_request() or not self.valid()):
            raise ValueError('Incompatible or expired archive capture')
        self.tables = maps._map_tables(data['tables'])
        self.ids = sorted(query['layers'].split(','))
        if sorted(self.tables) != self.ids or len(data['tables']) != len(self.ids):
            raise ValueError('Incomplete archive directory')
        x, y = query['x'], query['y']
        saved = maps.circle_points(dict(query, radius=parity.CIRCLE_RADIUS), directory=directory)
        self.pending = sorted(saved['remaining_layers'])
        pages = data['pages'].copy()

        def read(url, limit, **kwargs):
            return pages.pop(url)

        self.point, self.circle = {}, {}
        # The click uses the exact click box with full pagination, never
        # the capped nearby preview. This also verifies genuinely empty tables.
        for dest, radius in [(self.point, maps.click_radius(parity.CLICK_RESOLUTION)),
                             (self.circle, parity.CIRCLE_RADIUS)]:
            for key, layer in self.tables.items():
                if key in maps.SNAPSHOT_POINT_LAYERS or key in maps.HEALTH_TABLES:
                    raise ValueError('Only spatial table layers can be captured')
                rows, partial = maps._circle_features(key, layer, bounds(x, y, radius), request=read)
                if partial or (dest is self.point and len(rows) > 80):
                    raise ValueError('Truncated archive capture')
                dest[key] = rows
        if pages:
            raise ValueError('Unexpected archive pages')
        center = maps.Point(x, y)
        points = {k: maps.circle_point_features(rows, k, center, parity.CIRCLE_RADIUS)
                  for k, rows in self.circle.items()}
        matches = []
        for key, layer in self.tables.items():
            nearby, _ = maps.read_layer(layer, center, maps.click_radius(parity.CLICK_RESOLUTION),
                                        None, captured=self.point[key])
            matches.extend(nearby)
        # The earlier approved inventory is independent of this download.
        if (not reference['archive_circle_markers'] or
                sorted([r['name'], r['layer']] for _, r in matches) != sorted(reference['point_matches']) or
                parity.markers([p for k in self.ids for p in points[k]]) != sorted(reference['archive_circle_markers']) or
                parity.markers(saved['points'] + [p for k in self.pending for p in points[k]]) != sorted(reference['circle_markers'])):
            raise ValueError('Archive capture differs from reviewed map')

    def valid(self):
        return type(self.at) is int and 0 <= time() - self.at < MAX_AGE

    def covers(self, x, y, radius, ids):
        return (self.valid() and (x, y) == (parity.MAP_POINT['x'], parity.MAP_POINT['y'])
                and radius == parity.CIRCLE_RADIUS and sorted(ids) in (self.pending, self.ids))

    def covers_point(self, x, y, resolution, ids, level):
        return (self.covers(x, y, parity.CIRCLE_RADIUS, ids) and sorted(ids) == self.ids
                and resolution == parity.CLICK_RESOLUTION and level == parity.CLICK_LEVEL)

    def notice(self, layers):
        if not self.frozen:
            logging.warning('Archive transport unavailable, using verified capture from %s for layers %s',
                            self.at, sorted(layers))
        return {'captured': self.at, 'digest': self.digest, 'layers': sorted(layers), 'source': maps.ARCHIVE}


class PublishedMap(Capture):
    """A dated source of record. Never a substitute for a fresh live survey."""
    frozen = True

    def valid(self):
        return type(self.at) is int and 0 < self.at <= time()

    def covers(self, x, y, radius, ids):
        # Only claim the intersection covered by every requested source page.
        west, south, east, north = bounds(parity.MAP_POINT['x'], parity.MAP_POINT['y'], parity.CIRCLE_RADIUS)
        left, bottom, right, top = bounds(x, y, radius)
        return (self.valid() and set(ids) <= set(self.ids)
                and west <= left <= right <= east and south <= bottom <= top <= north)

    def covers_point(self, x, y, resolution, ids, level):
        return self.covers(x, y, maps.click_radius(resolution), ids)


def bounds(x, y, radius):
    return maps.TO_WGS84.transform_bounds(x-radius, y-radius, x+radius, y+radius)


def load(site, peer=None):
    path = site / FILE
    if not path.is_file():
        record = site.parent / 'release.json'
        if record.is_file() and 'published_map' in json.loads(record.read_bytes()):
            raise ValueError('Missing published map')
        return None
    manifest = json.loads((site.parent / 'release.json').read_bytes())
    reference = json.loads((site / 'resident' / parity.REFERENCE_FILE).read_bytes())

    if 'published_map' in manifest:
        if manifest['published_map'] != edition_id(manifest):
            raise ValueError('Published map belongs to another edition')
        digest = manifest['files'][FILE]
        raw = path.read_bytes()
        key = 'resident/' + parity.REFERENCE_FILE
        if (sha256(raw).hexdigest() != digest or
                sha256((site / key).read_bytes()).hexdigest() != manifest['files'][key]):
            raise ValueError('Published map inventory changed')
        result = PublishedMap(json.loads(raw), manifest.get('map_capture_snapshot', manifest['snapshot']),
                              reference['map_behavior'],
                              directory=site/'development/municipal_intelligence_refresh/resident_geography')
        result.digest = digest
        return result

    def checked(path, digest):
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError('Archive capture fingerprint mismatch')
        data = json.loads(raw)
        if type(data['captured']) is int and time() - data['captured'] >= MAX_AGE:
            return None
        # Always replay with the receiving worker's parser and approved reference.
        capture = Capture(data, manifest['snapshot'], reference['map_behavior'])
        capture.digest = digest
        return capture

    own = checked(path, manifest['files'].get(FILE))
    if own or not peer:
        return own
    folder, pin = json.loads(peer)
    other = Path(folder)
    raw = (other / 'release.json').read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError('Archive partner manifest changed')
    partner = json.loads(raw)
    if partner['snapshot'] != manifest['snapshot'] or FILE not in partner['files']:
        return None
    fresh = checked(other / 'site' / FILE, partner['files'][FILE])
    if fresh:
        logging.info('Expired local archive, verified matching partner %s capture %s', pin, fresh.digest)
    return fresh


def download(url, limit, **kwargs):
    # The build is serial. Retry only a failed first request, never an
    # incomplete continuation, invalid payload or mismatched inventory.
    try:
        return maps.fetch_json(url, limit, **kwargs)
    except OSError as error:
        if kwargs or not maps.archive_outage(error):
            raise
        logging.warning('Retrying archive transport once (%s)', type(error).__name__)
        sleep(1)
        return maps.fetch_json(url, limit)


def capture(site, snapshot):
    query = parity.MAP_POINT
    start = int(time())
    tables = maps._map_tables(download(maps.ARCHIVE + '/api/tables', 16_000_000)['tables'])
    layers = [tables[k] for k in query['layers'].split(',')]
    pages = {}

    def record(url, limit, **kwargs):
        pages[url] = download(url, limit, **kwargs)
        return pages[url]

    for radius in (maps.click_radius(parity.CLICK_RESOLUTION), parity.CIRCLE_RADIUS):
        bbox = bounds(query['x'], query['y'], radius)
        for key in query['layers'].split(','):
            if key in maps.SNAPSHOT_POINT_LAYERS or key in maps.HEALTH_TABLES:
                raise ValueError('Only spatial table layers can be captured')
            _, partial = maps._circle_features(key, tables[key], bbox, request=record)
            if partial:
                raise ValueError('Incomplete archive pagination')
    data = dict(source=maps.ARCHIVE, captured=start, snapshot=snapshot,
                query=parity.archive_request(), tables=layers, pages=pages)
    reference = json.loads((site / 'resident' / parity.REFERENCE_FILE).read_bytes())
    Capture(data, snapshot, reference['map_behavior'])
    with (site / FILE).open('x') as output:
        json.dump(data, output, separators=(',', ':'), ensure_ascii=False)


def install(site, snapshot, path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError('Archive capture fingerprint mismatch')
    reference = json.loads((site / 'resident' / parity.REFERENCE_FILE).read_bytes())
    Capture(json.loads(raw), snapshot, reference['map_behavior'])
    with (site / FILE).open('xb') as dest:
        dest.write(raw)


if __name__ == '__main__':
    site, snapshot = HERE.parents[3], sys.argv[1]
    if len(sys.argv) == 4:
        install(site, snapshot, Path(sys.argv[2]), sys.argv[3])
        sys.exit(0)
    try:
        capture(site, snapshot)
    except OSError as error:
        # Only a previously pinned capture for the identical resident snapshot
        # may bridge an outage during a code-only rebuild. Keep its original age.
        if len(sys.argv) != 3 or not maps.archive_outage(error):
            raise
        prior = Path(sys.argv[2]) / 'site'
        manifest = json.loads((prior.parent / 'release.json').read_bytes())
        if manifest['snapshot'] != snapshot:
            raise ValueError('Foreign archive capture')
        logging.warning('Reusing unexpired verified archive pages during build outage')
        install(site, snapshot, prior / FILE, manifest['files'][FILE])
