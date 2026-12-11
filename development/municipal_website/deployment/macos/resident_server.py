"""Loopback resident runtime. Research services are unnecessary at runtime."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
from zipfile import ZipFile

import pymupdf
from shapely.geometry import Point, shape

from gateway import ASSETS, CITY, CORPUS_SOURCE, LOCAL, NARRATIVE_SOURCE, PAGE, POST
from resident_catalog import ResidentCatalog

SITE = Path(__file__).resolve().parents[2]
ROOT = SITE.parents[1]
DATA = ROOT / 'resident'
sys.path[:0] = [str(SITE), str(SITE.parent)]

import local_answers
import map_config
import search_index
from municipal_intelligence_refresh import corpus_api
from municipal_intelligence_refresh.progress_expansion.preview import registered_place
from municipal_intelligence_refresh.resident_geography.local_maps import geom, selected_atlas

CIRCLE_LAYERS = {'facilities':'330','schools':'17','preschools':'18','transport':'20'}
MIME = {'.js':'text/javascript', '.css':'text/css', '.html':'text/html', '.woff2':'font/woff2'}
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://www.govmap.gov.il; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data: https://www.govmap.gov.il; "
       "connect-src 'self' https://www.govmap.gov.il; frame-src 'self' https://www.govmap.gov.il; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")


def data(name):
    return json.loads((DATA / name).read_bytes())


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


class Edition:
    def __init__(self):
        self.collection = data('presentation.json')
        self.records = {row['id']:row for row in self.collection['episodes']}
        self.edition = data('local-map.json')
        if self.edition['city'] != CITY:
            raise ValueError('Wrong map edition')
        self.area = shape({'type':'MultiPolygon','coordinates':self.edition['itm_bounds']})
        self.objects = [(row,geom(row['geometry'])) for row in self.edition['atlas']['objects'].values()]
        self.aliases = data('evidence-aliases.json')
        self.publications = data('publishers.json')
        self.map_base = data('map-base.json')
        self.evidence = {row['id']:row for row in self.collection['evidence']}
        self.geography = data('geography.json')
        self.places = {}
        for ident, features in self.edition['records'].items():
            place = registered_place(ident, self.collection, features)
            if place:
                for detail, feature in zip(place['features'], features, strict=True):
                    witness = feature.get('viewer_url') or feature.get('map_url')
                    detail['source_url'] = witness if str(witness).startswith('https://') else ''
                self.places[place['id']] = place
        label = self.collection['hebrew_presentation']['municipalities'][CITY]
        cache = Path(os.environ['MUNICIPAL_SEARCH_STATE'])
        seed_text_cache(cache)
        self.catalog = ResidentCatalog(DATA, cache, 'Katzrin')
        self.coverage = {'inventory':{'documents':len(self.catalog.rows),
                                      'text_pages':self.catalog.text_pages,
                                      'statuses':{'image_only_needs_text':self.catalog.images_only,
                                                  'sealed_not_opened':0}},
                         'municipalities_items':len(self.records)}
        corpus_api.use_resident_catalog(self.catalog)
        menu = data('timeline.json')['menu_questions']
        search_index.use_resident_collection(CITY, 'Katzrin', label, self.records.values(),
                                             [(row['title'],row['records'][0]) for row in menu])
        self.dashboard = (DATA / 'dashboard.html').read_bytes()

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
                    'office_as_reference':False, 'local_scope_note':'',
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

    def map_point(self, query):
        x, y = (float(query[k]) for k in ('x','y'))
        point = Point(x,y)
        if not self.area.covers(point):
            raise ValueError('Map lookup outside the published area')
        return point

    def map_lookup(self, query):
        point = self.map_point(query)
        resolution = float(query['resolution'])
        if not 0 < resolution <= 10_000:
            raise ValueError('Invalid map resolution')
        threshold = min(30, resolution * 6)
        ranked = [(geometry.distance(point), row) for row,geometry in self.objects]
        nearby = [feature for distance,feature in sorted(ranked, key=lambda item:item[0])
                  if distance <= threshold]
        labels = self.edition['atlas']['labels']
        matches = [{
            'name':row['name'], 'layer':labels.get(row['layer'],row['layer']),
            'source_url':row['url'], 'fields':[{'label':'מקור','value':row['source']}],
        } for row in nearby[:6]]
        return {'govmap_url':'https://www.govmap.gov.il/?' + urlencode({'c':f'{point.x},{point.y}','z':12}),
                'matches':matches, 'limited':True}

    def circle_points(self, query):
        center = self.map_point(query)
        radius = float(query['radius'])
        if not 0 < radius <= 50_000:
            raise ValueError('Invalid map radius')
        layers = set(query.get('layers','').split(','))
        points = []
        for row,geometry in self.objects:
            lid = CIRCLE_LAYERS.get(row['layer'])
            if lid in layers and geometry.geom_type == 'Point' and geometry.distance(center) <= radius:
                points.append({'x':geometry.x, 'y':geometry.y, 'name':row['name'], 'layerId':lid})
        return {'points':points,'remaining_layers':[]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, kind, digest=None):
        self.send_response(200)
        self.send_header('Content-Type',kind)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if kind.startswith('text/html'):
            self.send_header('Content-Security-Policy',CSP)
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
            if path == '/municipalities/ask':
                return self.send(state.dashboard,'text/html; charset=utf-8')
            if path in ASSETS or path in {PAGE,'/govmap-focus.html'}:
                return self.asset(path)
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
                total = len(state.catalog.rows)
                return self.value({'total':total,'by_publisher':{'municipal':total}})
            if path == '/context-api/map-config':
                return self.value(map_config.browser_config())
            if path == '/context-api/map-center':
                x,y = (float(query[k]) for k in ('x','y'))
                if not (33 <= x <= 37 and 29 <= y <= 34):
                    raise ValueError('Outside the map bounds')
                from pyproj import Transformer
                east,north=Transformer.from_crs(4326,2039,always_xy=True).transform(x,y)
                return self.value(dict(x=round(east,2),y=round(north,2)))
            if path == '/context-api/resident-geography':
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
        except (ValueError, KeyError, OSError, TypeError, IndexError):
            return self.send_error(404)

    do_HEAD = do_GET

    def asset(self, url):
        if url in ('/context-assets/protocol-map.js','/context-assets/protocol-map.css'):
            file = SITE.parent / 'municipal_context_map/web' / Path(url).name
        else:
            file = SITE / 'site' / ('progress-timeline/index.html' if url == PAGE else url[1:])
        self.send(file.read_bytes(), MIME[file.suffix])

    def source(self, ident, image_page=None):
        file, kind, digest = self.server.edition.catalog.source(ident)
        if image_page is not None:
            if kind != 'application/pdf':
                return self.send_error(404)
            with pymupdf.open(file) as pdf:
                if not 1 <= image_page <= len(pdf):
                    return self.send_error(404)
                page = pdf[image_page-1]
                scale = min(1.3, 1800 / max(page.rect.width, page.rect.height))
                return self.send(page.get_pixmap(matrix=pymupdf.Matrix(scale,scale)).tobytes('png'),
                                 'image/png')
        if kind == 'text/html':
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
                return self.value(local_answers.ask(query,CITY,record if record in self.server.edition.records else ''))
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
