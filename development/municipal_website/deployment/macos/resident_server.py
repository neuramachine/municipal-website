"""Loopback resident runtime. Research services are unnecessary at runtime."""

import argparse
from base64 import b64encode
from hashlib import sha256
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from urllib.parse import parse_qs, unquote, urlsplit
from zipfile import ZipFile

from shapely.geometry import Point, shape

from gateway import (ASSETS, CITY, CORPUS_SOURCE, LOCAL, NARRATIVE_SOURCE, PAGE, POST,
                     READER_ASSETS, READER_INTERNAL, READER_SOURCE)
from reader_views import ReaderPreviews, pdf_preview
from resident_catalog import ResidentCatalog

SITE = Path(__file__).resolve().parents[2]
ROOT = SITE.parents[1]
DATA = ROOT / 'resident'
READER = SITE.parent / 'municipal_reader'
sys.path[:0] = [str(SITE), str(SITE.parent)]

import answer_timing
import local_answers
import map_config
import map_objects
import search_index
from municipal_intelligence_refresh import corpus_api
from municipal_intelligence_refresh.progress_expansion.preview import registered_place
from municipal_intelligence_refresh.resident_geography.local_maps import complete_directory, selected_atlas
from municipal_intelligence_refresh.resident_geography.map_stories import compose as compose_map_stories

MIME = {'.json':'application/json', '.js':'text/javascript', '.css':'text/css', '.html':'text/html',
        '.woff2':'font/woff2', '.svg':'image/svg+xml'}
CSP = ("default-src 'self'; script-src {scripts}; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data: https://www.govmap.gov.il; "
       "connect-src 'self' https://www.govmap.gov.il; frame-src 'self' https://www.govmap.gov.il; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")


def data(name):
    return json.loads((DATA / name).read_bytes())


def geography_sources():
    # Address, point and radius lookups must use the same verified edition,
    # even when the development code is outside its release directory.
    return DATA.parent / 'development/municipal_intelligence_refresh/resident_geography'


def load_app_page(path, *, map_sdk=False, reader=False):
    """Build the script policy once from a verified, immutable release template."""
    body = path.read_bytes()
    if path.name == 'dashboard.html' and (READER/'reader_dashboard.py').is_file():
        from municipal_reader.reader_dashboard import archive_availability
        body = archive_availability(body)
    if reader:
        body = re.sub(rb'(<p id="timeline-launch"><a href=")http://127[.]0[.]0[.]1:[0-9]+/[^"]*"',
                      rb'\1/progress-timeline/"',body,count=1)
    scripts = "'self'"
    if map_sdk:
        scripts += ' https://www.govmap.gov.il'
    else:
        # Only the two packaged application pages have a plain startup script.
        # Public documents, request data and API responses never enter this path.
        blocks = re.findall(rb'<script>(.*?)</script>', body, re.DOTALL)
        if len(blocks) > 1:
            raise ValueError(f'Multiple application startup scripts in {path.name}')
        if blocks:
            # HTML parsing normalizes line endings before the browser computes its hash.
            script = blocks[0].replace(b'\r\n', b'\n').replace(b'\r', b'\n')
            digest = b64encode(sha256(script).digest()).decode('ascii')
            scripts += f" 'sha256-{digest}'"
    policy = CSP.format(scripts=scripts)
    if map_sdk:
        # Only the map host may check the two GovMap background services.
        policy = policy.replace("connect-src 'self'", "connect-src 'self' https://basemaps.govmap.gov.il/backgroundMaps/ "
                                "https://basemaps.govmap.gov.il/tms/")
    return body, policy


def seed_text_cache(cache):
    path = cache / 'source-text-v2'
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ZipFile(DATA / 'source-text-cache.zip') as archive:
        for name in archive.namelist():
            if not re.fullmatch(r'[0-9a-f]{64}\.json', name):
                raise ValueError('Unexpected source text archive member')
            destination = path / name
            if not destination.exists():
                with archive.open(name) as source, destination.open('xb') as output:
                    shutil.copyfileobj(source, output)


def map_documents(publications, approved_versions):
    # A page excerpt has provenance but does not necessarily replace the
    # whole source. Only explicit, verified replacements are map aliases.
    archive = {row['sha256']: key for key, row in publications.items()}
    for original, version in approved_versions.items():
        ident = version['document_id']
        if publications[ident]['sha256'] != version['sha256']:
            raise ValueError('Map source differs from its approved version')
        archive[original] = ident
    return archive


def resident_place(record, collection, features, archive=None):
    # registered_place excludes contextual shapes without source evidence.
    # Pair the witnesses with that same subset, even for interleaved shapes.
    markers = [row for row in features if row.get('source_sha')]
    place = registered_place(record, collection, markers)
    if place:
        for detail, feature in zip(place['features'], markers, strict=True):
            if detail['id'] != feature['id']:
                raise ValueError('Map feature and witness disagree')
            document = (archive or {}).get(feature['source_sha'])
            if document:
                detail['source_url'] = '/context-api/corpus-source/' + document
                continue
            witness = feature.get('viewer_url') or feature.get('map_url')
            detail['source_url'] = witness if str(witness).startswith('https://') else ''
    return place


def street_preview(city):
    """A small, static road sketch in the same ITM coordinates as the home camera."""
    from shapely.wkt import loads
    source = SITE / 'site/local-osm.json'
    if not source.is_file():
        return None
    streets = json.loads(source.read_bytes())
    if streets['city'] != city or streets['crs'] != 2039:
        return None
    minor, major = [], []
    for _, kind, wkt in streets['roads']:
        if kind in ('footway', 'steps', 'path', 'cycleway', 'track', 'service'):
            continue
        road = loads(wkt).simplify(12)
        group = minor if kind in ('residential', 'living_street', 'pedestrian') else major
        group.append([round(v) for xy in road.coords for v in xy])
    return [minor, major]


class Edition:
    def __init__(self, *, local_suggestions=False):
        self.archive_capture = None
        record = DATA.parent.parent / 'release.json'
        if DATA == ROOT / 'resident' or (record.is_file() and 'published_map' in json.loads(record.read_bytes())):
            from archive_capture import load
            self.archive_capture = load(DATA.parent, os.environ.get('MUNICIPAL_ARCHIVE_PARTNER'))
        preview = DATA != ROOT / 'resident' and not getattr(self.archive_capture, 'frozen', False)
        self.collection = data('presentation.json')
        self.records = {row['id']:row for row in self.collection['episodes']}
        self.edition = data('local-map.json')
        if self.edition['city'] != CITY:
            raise ValueError('Wrong map edition')
        self.area = shape({'type':'MultiPolygon','coordinates':self.edition['itm_bounds']})
        self.aliases = data('evidence-aliases.json')
        self.publications = data('publishers.json')
        self.map_base = data('map-base.json')
        self.evidence = {row['id']:row for row in self.collection['evidence']}
        self.geography = data('geography.json')
        self.street_preview = street_preview(self.geography['city'])
        # Only the national layers can use the full municipality. Local search
        # data, saved points and document access retain the edition's mask.
        self.municipality = map_objects.municipal_boundary(self.geography, CITY)
        if self.municipality is not None:
            local = self.geography['local_map']
            local['national_bounds'] = map_objects.boundary_rings(self.municipality)
            local['national_search_bounds'] = map_objects.boundary_rings(self.municipality, web_mercator=True)
        # Derived navigation points stay in memory. They do not modify the
        # approved feature geometry or attach any decision to an area.
        pin_area = self.area if self.municipality is None else self.municipality
        if pins := map_objects.area_pins(self.geography.get('features', {}).values(), pin_area):
            self.geography['area_pins'] = pins
        if preview and self.geography.get('local_map'):
            # The local preview can use an older immutable snapshot. Complete
            # its index in memory only when the captured source hash matches.
            # Packaged releases always use their own published map data.
            complete_directory(self.edition)
        # Decision and neighbourhood requests must share the same edition,
        # including when the exported geography predates the directory.
        atlas = self.edition['atlas']
        if self.geography.get('local_map') and self.geography.get('city') == self.edition.get('city'):
            local = self.geography['local_map']
            local.setdefault('directory_points', {}).update(atlas.get('directory_points', {}))
            if atlas.get('point_comparisons'):
                local['point_comparisons'] = atlas['point_comparisons']
            if inventory := atlas.get('transport_inventory'):
                local['transport_inventory'] = inventory
                local['objects'].update({k: atlas['objects'][k] for k in inventory['ids']})
            local['facility_addresses'] = map_objects.facility_addresses(geography_sources(), local, self.geography['name'])
            areas = (dict(id=key, geometry=item['geometry'], role_links=[item['url']])
                     for key, item in local['objects'].items()
                     if item.get('layer') in ('neighborhoods', 'plans', 'cadaster', 'blocks')
                     and item.get('url', '').startswith('https://'))
            local['area_pins'] = map_objects.area_pins(areas, pin_area)
        # Use the same verified source versions as the timeline and Reader.
        versions = data('packing-parity.json').get('approved_citation_versions', {})
        archive = map_documents(self.publications, versions)
        timeline = data('timeline.json')
        # A reused index can predate map navigation. Derive only missing
        # navigation from this release's sealed inputs, never a preview tree.
        if preview:
            from municipal_website import reader_relationships
            titles = {q['id']: q['title'] for q in timeline['menu_questions']
                      if q['kind'] == 'map-question' and q.get('city') == self.geography.get('city')}
            reader_relationships.project_geography(self.geography, titles)
        if preview or 'map_stories' not in self.geography:
            self.geography['map_stories'] = compose_map_stories(self.geography, timeline, self.collection, versions)
        decision_places = self.geography.get('decision_places', {})
        self.parcel_documents = map_objects.parcel_documents(decision_places, archive)
        for key in self.parcel_documents:
            decision_places['objects'][key]['has_parcel_source'] = True
        self.places = {}
        for ident, features in self.edition['records'].items():
            place = resident_place(ident, self.collection, features, archive)
            if place:
                self.places[place['id']] = place
        label = self.collection['hebrew_presentation']['municipalities'][CITY]
        cache = Path(os.environ['MUNICIPAL_SEARCH_STATE'])
        seed_text_cache(cache)
        self.catalog = ResidentCatalog(DATA, cache, 'Katzrin')
        if index_path := os.environ.get('MUNICIPAL_RESEARCH_INDEX'):
            from research_index import ResearchIndex
            self.catalog.research = ResearchIndex(Path(index_path), DATA, CITY, self.catalog)
            facts = getattr(self.catalog.research.context, 'facts', None)
            if observation := getattr(facts, 'observation', None):
                self.geography['observation_topics'] = [observation['topic']]
        self.reviewed = None
        if catalogue := os.getenv('MUNICIPAL_REVIEWED_QUESTIONS'):
            from reviewed_questions import ReviewedQuestions
            self.reviewed = ReviewedQuestions(self.catalog.research, DATA, catalogue,
                                              os.getenv('MUNICIPAL_REVIEWED_QUESTIONS_SHA256'),
                                              local_suggestions=local_suggestions)
        self.coverage = {'inventory':{'documents':len(self.catalog.rows),
                                      'text_pages':self.catalog.text_pages,
                                      'statuses':{'image_only_needs_text':self.catalog.images_only,
                                                  'sealed_not_opened':0}},
                         'municipalities_items':len(self.records)}
        corpus_api.use_resident_catalog(self.catalog)
        menu = timeline['menu_questions']
        search_index.use_resident_collection(CITY, 'Katzrin', label, self.records.values(),
                                             [(row['title'],row['records'][0]) for row in menu if row['records']])
        self.pages = {
            PAGE: load_app_page(SITE / 'site/progress-timeline/index.html'),
            '/municipalities/ask': load_app_page(DATA / 'dashboard.html'),
            '/govmap-focus.html': load_app_page(SITE / 'site/govmap-focus.html', map_sdk=True),
        }
        if (READER / 'site/progress-timeline/index.html').is_file():
            self.pages[READER_INTERNAL + PAGE] = load_app_page(READER / 'site/progress-timeline/index.html',
                                                             reader=True)
            menu = b''
            if self.reviewed:
                content = escape(json.dumps(self.reviewed.menu(),ensure_ascii=False))
                menu = f'<meta name="reviewed-questions" content="{content}">'.encode()
                home, policy = self.pages[READER_INTERNAL + PAGE]
                self.pages[READER_INTERNAL + PAGE] = home.replace(b'</head>',menu+b'</head>',1), policy
            self.pages[READER_INTERNAL + '/progress-timeline/index.html'] = self.pages[READER_INTERNAL + PAGE]
            body, policy = self.pages['/municipalities/ask']
            extras = (b'<script defer src="/source-viewer.js"></script><link rel="stylesheet" href="/source-viewer.css">'
                      b'<script defer src="/reader.js"></script><link rel="stylesheet" href="/reader.css">')
            extras += menu
            if b'</head>' not in body:
                raise ValueError('Reader requires the shared dashboard template')
            self.pages[READER_INTERNAL + '/municipalities/ask'] = body.replace(b'</head>', extras + b'</head>', 1), policy
            self.reader_previews = ReaderPreviews(READER, self.catalog, self.publications)

    def context(self, query):
        record = query.get('record')
        story = next((row for row in self.collection['topic_graph']['scenarios']
                      if row['id'] == query.get('history')), None)
        record_ids = [record] if record in self.records else []
        if story and not record_ids:
            record_ids = list(dict.fromkeys(event['episode_id'] for event in story['events']))
        places = [self.places['preview-plan:'+rid] for rid in record_ids if 'preview-plan:'+rid in self.places]
        objects = {feature['id'] for place in places for feature in place['features']}
        atlas = selected_atlas(self.edition, record_ids, objects)
        decision = {**self.map_base['decision_map'], 'default_places':[p['id'] for p in places],
                    'office_as_reference':False, 'administrative_scope':False, 'reviewed_no_site':False,
                    'local_scope_note':'',
                    'selected_records':len(record_ids),
                    'record_title_he':self.records.get(record, {}).get('subject','')}
        if len(record_ids) == 1 and not places:
            office = self.edition.get('office_references', {}).get(record_ids[0])
            if office:
                decision.update(municipal_office=office, office_as_reference=True,
                                administrative_scope=True, reviewed_no_site=True)
        outside = list(dict.fromkeys(name for rid in record_ids for name in self.edition['outside'].get(rid, [])))
        if outside:
            decision['local_scope_note'] = 'מחוץ לתחום המפה המקומית: ' + ' · '.join(outside)
        labels = [layer for rid in record_ids for layer in self.edition['decisions'].get(rid, {}).get('layers', [])]
        return {**self.map_base, 'municipality_id':CITY, 'record_ids':record_ids,
                'decision_map':decision, 'places':places, 'section':query.get('section', ''),
                'local_map':atlas, 'local_record_ids':record_ids, 'preview_auto_layers':list(dict.fromkeys(labels)),
                'layers':[], 'available_map_layers':[], 'question':None,
                'citizen_question':None, 'indexed_place_count':len(self.places),'coverage':self.coverage}

    def map_point(self, query, *, national=False):
        x, y = (float(query[k]) for k in ('x','y'))
        if not (0 <= x <= 400000 and 0 <= y <= 900000):
            raise ValueError('Invalid map point')
        point = Point(x,y)
        if not self.area.covers(point) and not (
                national and self.municipality is not None and self.municipality.covers(point)):
            raise ValueError('Map lookup outside the published area')
        return point

    def map_lookup(self, query):
        national = ('shape' not in query and 'layer' not in query
                    and set(query.get('layers', '').split(',')) <= map_objects.NATIONAL_CHECKS)
        point = self.map_point(query, national=national)
        if query.get('layer') == 'parcel_all' and 'shape' in query:
            # Resolve the clicked outline and its document inside this edition.
            # No client-supplied filename, geometry or remote URL is accepted.
            key = query['shape']
            doc = self.parcel_documents[key]
            geometry = self.geography['decision_places']['objects'][key]['geometry']
            try:
                path, kind, digest = self.catalog.source(doc)
                if (kind not in ('text/plain', 'application/json') or path.stat().st_size > 12_000_000
                        or digest != self.publications[doc]['sha256']):
                    raise ValueError('Invalid parcel witness')
                parcels = map_objects.parcel_components(geometry, point, path.read_bytes(), digest)
                return {'parcels': parcels, 'status': 'matched' if parcels else 'unconfirmed'}
            except (ValueError, OSError, KeyError, AttributeError, TypeError, IndexError, map_objects.ShapelyError):
                return {'parcels': [], 'status': 'unavailable'}
        return map_objects.lookup(query, capture=self.archive_capture, directory=geography_sources())

    def circle_points(self, query):
        archive = (query.get('archive') == '1' and 0 < float(query['radius']) <= 2000
                   and set(query.get('layers', '').split(',')) <= map_objects.HEALTH_TABLES.keys())
        self.map_point(query, national=archive)
        return map_objects.circle_points(query, capture=self.archive_capture, directory=geography_sources())


class Handler(BaseHTTPRequestHandler):
    def end_headers(self):
        if getattr(self,'headers',None) and self.headers.get('X-Municipal-Trace'):
            detail = answer_timing.summary()
            if 2<len(detail)<=4096:
                self.send_header('X-Municipal-Steps',detail)
        super().end_headers()

    def handle_one_request(self):
        with answer_timing.request(None):
            super().handle_one_request()

    def log_message(self, *args):
        pass

    def send(self, body, kind, digest=None, *, policy=None):
        self.send_response(200)
        self.send_header('Content-Type',kind)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if kind.startswith('text/html'):
            self.send_header('Content-Security-Policy', policy or CSP.format(scripts="'self'"))
        if digest:
            self.send_header('ETag','"' + digest + '"')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def value(self, value):
        self.send(json.dumps(value, ensure_ascii=False).encode(),'application/json; charset=utf-8')

    def scoped(self):
        return self.headers.get('Host') == f'{LOCAL}:{self.server.server_port}'

    def do_GET(self):
        if not self.scoped():
            return self.send_error(421)
        parsed = urlsplit(self.path)
        path, query = parsed.path, {k:v[0] for k,v in parse_qs(parsed.query).items()}
        if query.get('municipality',CITY) != CITY:
            return self.send_error(404)
        state = self.server.edition
        try:
            if path in state.pages:
                body, policy = state.pages[path]
                if path == '/govmap-focus.html' and query.get('view') == 'overview':
                    # Let the browser fetch the SDK alongside the host scripts.
                    # Only the direct GovMap homepage requests this hint.
                    body = body.replace(b'</head>', b'<link rel="preload" as="script" fetchpriority="high" '
                                        b'href="https://www.govmap.gov.il/govmap/api/govmap.api.js"></head>', 1)
                return self.send(body, 'text/html; charset=utf-8', policy=policy)
            if path in ASSETS:
                return self.asset(path)
            if path.startswith(READER_INTERNAL + '/'):
                return self.reader(path.removeprefix(READER_INTERNAL), query)
            if match := CORPUS_SOURCE.fullmatch(path):
                return self.source(match[1])
            if path == '/municipalities/api/source' or path.startswith(NARRATIVE_SOURCE):
                evidence = query['id'] if path == '/municipalities/api/source' else unquote(path.removeprefix(NARRATIVE_SOURCE))
                ident = state.aliases[evidence]
                if query.get('raw') == '1' or (path.startswith(NARRATIVE_SOURCE) and 'page' not in query):
                    return self.source(ident)
                page = query.get('page') or state.evidence[evidence]['physical_pages'][0]
                return self.source(ident, image_page=int(page))
            if path == '/question-source-page':
                ident = next((i for i,r in state.publications.items() if r['sha256'] == query['sha']), None)
                return self.source(ident, image_page=int(query['page']))
            if path == '/context-api/corpus':
                return self.value(state.catalog.browse(query))
            if path == '/context-api/municipality-document-counts':
                # The optional web companion registers additional citation IDs
                # after startup. They are not rows in the browsable document DB.
                total = state.coverage['inventory']['documents']
                web = state.catalog.web
                return self.value({'total':total, 'by_publisher':{'municipal':total},
                                   'web_pages':len(web.paths) if web else 0})
            if path == '/context-api/map-config':
                # Local tangent plane for sampling GovMap's Web Mercator tile
                # grid, never for feature placement. No resident pin is sent.
                x, y = state.area.centroid.coords[0]
                project = map_objects.TO_MERCATOR.transform
                grid = [(x, y), project(x, y), project(x+1, y), project(x, y+1)]
                return self.value(dict(map_config.browser_config(), tile_grid=grid))
            if path == '/context-api/map-center':
                x,y = (float(query[k]) for k in ('x','y'))
                if not (33 <= x <= 37 and 29 <= y <= 34):
                    raise ValueError('Outside the map bounds')
                from pyproj import Transformer
                east,north=Transformer.from_crs(4326,2039,always_xy=True).transform(x,y)
                return self.value(dict(x=round(east,2),y=round(north,2)))
            if path == '/context-api/resident-geography':
                if query.get('view') == 'overview':
                    # No buildings, layer directory or decision records on first paint.
                    data = state.geography
                    return self.value({'city': data['city'], 'name': data['name'],
                                       'streets': state.street_preview,
                                       'local_map': {'municipality_area': data['local_map']['municipality_area']}})
                return self.value(state.geography)
            if path == '/context-api/context':
                return self.value(state.context(query))
            if path == '/context-api/place':
                return self.value(state.places[query['id']])
            if path == '/context-api/places':
                needle = query.get('q','').strip().casefold()
                results = [row for row in state.places.values() if needle in row['name_he'].casefold()][:20]
                return self.value({'count':len(results),'places':results})
            if path == '/context-api/geo-search':
                return self.value({'govmap':None,'queries':[]})
            if path == '/context-api/map-object':
                return self.value(state.map_lookup(query))
            if path == '/context-api/map-circle-points':
                return self.value(state.circle_points(query))
            return self.send_error(404)
        except map_objects.ArchiveCatalogError as error:
            cause = getattr(error.__cause__, 'reason', error.__cause__)
            return self.send_error(504 if isinstance(cause, TimeoutError) else 502)
        except (BrokenPipeError, ConnectionResetError):
            # A navigation can abandon an in-flight map or source response.
            # The socket is gone, so sending a second 404 would itself fail.
            self.close_connection = True
        except (ValueError, KeyError, OSError, TypeError, IndexError):
            return self.send_error(404)

    do_HEAD = do_GET

    def asset(self, url):
        if url in ('/context-assets/protocol-map.js','/context-assets/protocol-map.css'):
            file = SITE.parent / 'municipal_context_map/web' / Path(url).name
        else:
            file = SITE / 'site' / url[1:]
        self.send(file.read_bytes(), MIME[file.suffix])

    def reader(self, path, query):
        previews = getattr(self.server.edition, 'reader_previews', None)
        if previews is None:
            return self.send_error(404)
        if path in READER_ASSETS:
            file = READER / 'site' / path[1:]
            return self.send(file.read_bytes(), MIME[file.suffix])
        match = READER_SOURCE.fullmatch(path)
        if match is None or query.get('live', '0') != '0':
            return self.send_error(404)
        body, mime, digest = previews.get(match[1], int(query.get('page', '0')))
        return self.send(body, mime, digest)

    def source(self, ident, image_page=None):
        catalog = self.server.edition.catalog
        file, kind, digest = getattr(catalog, 'view_source', catalog.source)(ident)
        if image_page is not None:
            if kind != 'application/pdf':
                return self.send_error(404)
            if image_page < 1:
                return self.send_error(404)
            return self.send(pdf_preview(file, image_page, 1800, max_scale=1.3, digest=digest), 'image/png')
        if kind in ('text/html', 'application/xml', 'application/json'):
            # Keep the registered byte fingerprint. The response type and
            # nosniff header prevent the original HTML from executing.
            kind = 'text/plain; charset=utf-8'
        self.send(file.read_bytes(),kind,digest)

    def do_POST(self):
        if not self.scoped() or self.headers.get('Origin') != f'http://{LOCAL}:{self.server.server_port}':
            return self.send_error(403)
        if self.path not in POST:
            return self.send_error(404)
        try:
            length = int(self.headers.get('Content-Length',0))
            if not 0 < length <= 8192 or self.headers.get_content_type() != 'application/json':
                return self.send_error(400)
            row = json.loads(self.rfile.read(length))
            query = row['query'].strip()
            if row['municipality'] != CITY or not 1 <= len(query) <= 500:
                return self.send_error(400)
            if self.path.endswith('/ask'):
                record = row.get('record','')
                if 'context' in row or row.get('scope') == 'context':
                    from gateway import resolve_context
                    selection = resolve_context(row.get('context'), self.server.edition.records,
                                                self.server.edition.publications)
                    if record or row.get('scope') != 'context' or selection is None:
                        return self.send_error(400)
                    return self.value(local_answers.ask(query, CITY, '', scope='context', selection=selection))
                if 'scope' in row:
                    return self.value(local_answers.ask(query, CITY, record, scope=row['scope']))
                return self.value(local_answers.ask(query,CITY,record if record in self.server.edition.records else ''))
            if 'reviewed' in row:
                reviewed = self.server.edition.reviewed
                if not reviewed:
                    return self.send_error(404)
                if row.get('catalogue') != reviewed.version:
                    return self.value(dict(status='unavailable',results=[],statements=[],questions=[]))
                return self.value(reviewed.lookup(query,row['reviewed']))
            hits, warnings = search_index.retrieve(query,CITY)
            return self.value({'results':hits,'warnings':warnings})
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.send_error(400)
        except (OSError, sqlite3.Error):
            return self.send_error(503)


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    with ThreadingHTTPServer((LOCAL,args.port), Handler) as server:
        server.edition = Edition()
        print(f'Katzrin resident origin: http://{LOCAL}:{args.port}/', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
