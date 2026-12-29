"""Offline contracts for national overlays. All records here are synthetic."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from pyproj import Transformer
from shapely import Point, Polygon
from shapely.geometry import LineString, MultiPoint, MultiPolygon, box, mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import map_objects as maps


class TransportChecks(unittest.TestCase):
    def setUp(self):
        maps.transport_index.cache_clear()
        self.addCleanup(maps.transport_index.cache_clear)
        self.source = self.enterContext(patch.object(maps, 'archive_snapshot'))
        self.query = dict(x=200000, y=700000, level=11, resolution=1, radius=100)
        # Synthetic metre fixtures keep shared edges exact. A separate check
        # below uses the real WGS84 projection with a known reference point.
        self.grid = Transformer.from_crs(2039,2039,always_xy=True)

    @staticmethod
    def snapshot(layer, *rows):
        source = dict(source_url=maps.GOVMAP+'?lay='+layer)
        summary = dict(total_rows=len(rows), scrape_metadata=source)
        return ([{'geometry':mapping(g),'properties':p} for g,p in rows],
                dict(dataset_source_type='govmap',detected_at='2026-04-22T12:30:00+00:00',
                     change_summary=summary))

    def check_layer(self, layer, *rows, **params):
        self.source.return_value = self.snapshot(layer,*rows)
        with patch.object(maps,'TO_ITM',self.grid):
            return maps.lookup(dict(self.query,layers=layer,**params))['transport'][layer]

    def test_sites_keep_shared_edges_holes_and_multipart_gaps(self):
        square = box(199990,699990,200010,700010)
        donut = square.difference(box(199999,699999,200001,700001))
        gap = MultiPolygon([box(199900,699990,199910,700010),box(200090,699990,200100,700010)])
        result = self.check_layer('239488',
            (box(199990,699990,200000,700010),dict(trafcode=2,trafauth='East',name='First')),
            (box(200000,699990,200010,700010),dict(trafcode=3,trafauth='West',name='Second')),
            (donut,dict(trafcode=4,trafauth='Hole',name='Third')),
            (gap,dict(trafcode=5,trafauth='Gap',name='Fourth')))
        self.assertEqual(result['status'],'ok')
        self.assertEqual([item['code'] for item in result['items']],['2','3'])
        self.assertTrue(all(item['point']==dict(x=200000,y=700000) for item in result['items']))

    def test_nearest_point_on_each_road_and_no_unnamed_road_inference(self):
        result = self.check_layer('210506',
            (LineString([(199990,700003),(200010,700003)]),dict(trafcode=2,trafauth='A')),
            (LineString([(200010,699980),(200010,700020)]),dict(trafcode=4,trafauth='B',roadnumber=123)),
            (LineString([(200090,700090),(200130,700120)]),dict(trafcode=7,trafauth='Corner')))
        self.assertEqual([v['distance_m'] for v in result['items']],[3,10])
        first, second = result['items']
        self.assertEqual(first['point'],dict(x=200000,y=700003))
        self.assertIsNone(first['number'])
        self.assertEqual(second['number'],123)
        self.assertEqual(second['point'],dict(x=200010,y=700000))

    def test_stop_grouping_keeps_real_positions_codes_and_platform_details(self):
        base = dict(location_type='0',stop_code='001',stop_name='Centre')
        both = MultiPoint([(200000,700000)])
        result = self.check_layer('20',
            (both,dict(base,location_type='1')), (both,dict(base,stop_desc='Platform B')),
            (both,dict(base,stop_desc='Platform A')), (both,dict(base,stop_code='002')),
            (Point(200100,700000),base), (Point(200100.01,700000),base))
        self.assertEqual(result['total'],3)
        self.assertEqual([(r['code'],r['distance_m']) for r in result['items']],
                         [('001',0),('002',0),('001',100)])
        self.assertEqual(result['items'][0]['records'],2)
        self.assertEqual(result['items'][0]['descriptions'],['Platform A','Platform B'])
        self.assertEqual(result['archived_at'],'2026-04-22')

    def test_display_limit_keeps_ties_and_preserves_full_count(self):
        rows = [(Point(200000+i,700000),dict(location_type='0',stop_code=str(i),stop_name='S'))
                for i in list(range(1,13))+[-10]]
        result = self.check_layer('20',*rows)
        self.assertEqual((result['total'],len(result['items'])),(13,11))
        self.assertEqual([i['distance_m'] for i in result['items'][-2:]],[10,10])

    def test_unusable_record_is_not_an_empty_layer(self):
        site = box(199990,699990,200010,700010)
        self.assertEqual(self.check_layer('239488',(site,dict(name='Unknown')))['status'],'partial')
        self.assertEqual(self.check_layer('20',(Point(200000,700000),dict(location_type='7')))['status'],'unavailable')

    def test_independent_layers_and_cross_layer_metadata_guard(self):
        rows, version = self.snapshot('210506',(Point(35,32),dict(location_type='0',stop_code='21',stop_name='S')))
        self.source.return_value = (rows,version)
        result = maps.lookup(dict(self.query,layers='20'))
        self.assertEqual(result['transport']['20']['status'],'unavailable')
        version['change_summary']['scrape_metadata']['source_url'] = maps.GOVMAP+'?lay=20'
        version['change_summary']['total_rows'] = 2
        self.assertEqual(maps.lookup(dict(self.query,layers='20'))['transport']['20']['status'],'unavailable')
        version['change_summary']['total_rows'] = 1
        road = maps.TRANSPORT_LAYERS['210506'][0]
        def load(dataset):
            if dataset==road:
                raise OSError('offline')
            return rows,version
        self.source.side_effect = load
        response = maps.lookup(dict(self.query,layers='210506,20',x=200138,y=656337))
        self.assertTrue(response['limited'])
        self.assertEqual(response['transport']['210506']['status'],'unavailable')
        self.assertEqual(response['transport']['20']['status'],'ok')
        self.assertLess(response['transport']['20']['items'][0]['distance_m'],2)

    def test_bounded_radius_and_preserve_plain_stop_click(self):
        for radius in (0,2000.1,float('inf'),float('nan')):
            with self.assertRaises(ValueError):
                maps.lookup(dict(self.query,radius=radius,layers='20'))
        with patch.object(maps,'read_archive_layers',return_value=([{'name':'Stop'}],False)) as old:
            result = maps.lookup(dict(x=200000,y=700000,resolution=1,level=11,layers='20'))
            self.assertEqual(result['matches'],[dict(name='Stop')])
            self.assertNotIn('transport',result)
            self.assertEqual(old.call_args.args[0],['20'])
        self.source.assert_not_called()


class CanopyChecks(unittest.TestCase):
    def setUp(self):
        self.fetch = self.enterContext(patch.object(maps.subprocess,'run'))
        self.query = dict(x=180000,y=650000,radius=100,layers='canopy',level=11,resolution=1)
        self.square = box(179990,649990,180010,650010)

    def result(self, parts, **options):
        data = dict(type='FeatureCollection',crs={'properties':{'name':'EPSG:2039'}},
                    features=[{'geometry':mapping(part)} for part in parts])
        data.update(options)
        self.fetch.return_value.stdout = json.dumps(data).encode()
        return maps.lookup(self.query)['canopy']

    def test_merge_overlaps_preserve_holes_and_reject_box_corners(self):
        gap = box(179995,649995,180000,650000)
        overlap = box(180005,649990,180015,650010)
        corner = box(180090,650090,180095,650095)
        result = self.result([self.square.difference(gap), overlap, corner])
        self.assertEqual(result['status'],'ok')
        self.assertAlmostEqual(result['area_m2'],475)
        self.assertEqual(len(result['wkts']),1)
        drawn = maps.from_wkt(result['wkts'][0])
        self.assertAlmostEqual(drawn.area,475)
        self.assertFalse(drawn.intersects(Point(179998,649998)))
        url = self.fetch.call_args.args[0][-1]
        self.assertTrue(url.startswith(maps.CANOPY+'/query?'))
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params['geometry'],['179900.0,649900.0,180100.0,650100.0'])
        self.assertEqual(params['geometryType'],['esriGeometryEnvelope'])
        self.assertEqual(params['outSR'],['2039'])

    def test_clip_to_the_requested_circle_and_never_enlarge_it(self):
        self.query['radius'] = 5
        result = self.result([self.square])
        self.assertAlmostEqual(result['area_m2'],78.54,places=2)
        self.assertEqual(result['radius_m'],5)
        self.assertTrue(all(Point(180000,650000).distance(Point(x,y))<=5.00001
                            for x,y in maps.from_wkt(result['wkts'][0]).exterior.coords))
        self.assertEqual(self.result([box(180004,650004,180005,650005)]),dict(status='empty'))

    def test_preserve_self_touching_ring_without_filling_a_hole(self):
        def ring(points):
            return Polygon([(180000+x,650000+y) for x,y in points])
        contact = ring([(0,0),(10,0),(10,10),(0,10),(0,5),(2,7),(4,5),(2,3),(0,5)])
        self.assertFalse(contact.is_valid)
        result = self.result([contact])
        self.assertEqual(result['area_m2'],92)
        drawn = maps.from_wkt(result['wkts'][0])
        self.assertTrue(drawn.is_valid and drawn.boundary.equals(contact.boundary))
        self.assertFalse(drawn.covers(Point(180002,650005)))
        for ambiguous in [ring([(0,0),(4,4),(0,4),(4,0)]),
                          ring([(0,0),(4,0),(4,4),(0,4),(0,2),(-1,2),(0,2)])]:
            self.assertEqual(self.result([contact,ambiguous]),dict(status='unavailable'))

    def test_empty_and_incomplete_coverage_never_claim_zero(self):
        self.assertEqual(self.result([]),dict(status='empty'))
        for options in [dict(exceededTransferLimit=True),dict(properties={'exceededTransferLimit':True}),
                        dict(crs={'properties':{'name':'EPSG:4326'}})]:
            self.assertEqual(self.result([self.square],**options),dict(status='unavailable'))
        for other in (Point(180001,650001),box(0,0,1,1),Polygon([(0,0),(1,1),(0,1),(1,0)])):
            self.assertEqual(self.result([self.square,other]),dict(status='unavailable'))
        self.fetch.side_effect = OSError('offline')
        self.assertEqual(maps.lookup(self.query)['canopy'],dict(status='unavailable'))

    def test_reject_mixed_layers_and_unbounded_inputs(self):
        for params in [dict(layers='canopy,15'),dict(radius=101),dict(radius=0),
                       dict(radius=float('nan')),dict(x=float('nan')),dict(y=900001)]:
            with self.assertRaises(ValueError):
                maps.lookup(dict(self.query,**params))
        self.fetch.assert_not_called()


class PlanningChecks(unittest.TestCase):
    def setUp(self):
        self.land = self.enterContext(patch.object(maps, 'read_cadastre', return_value=[{'name': 'A'}]))
        self.fetch = self.enterContext(patch.object(maps.subprocess, 'run'))
        self.query = dict(x=180000, y=650000, layers='203,15,21', resolution=30, level=6)

    def reply(self, rows, **metadata):
        self.fetch.return_value.stdout = json.dumps(dict(features=rows, **metadata)).encode()
        return maps.lookup(self.query)

    def test_point_not_buffer_and_no_six_plan_cutoff(self):
        rows = [{'attributes': {'pl_id': n, 'pl_number': f'P-{n}'}} for n in range(1, 10)]
        rows[0]['attributes'].update(pl_url='https://mavat.iplan.gov.il/plan/1',
                                     station_desc='source status', last_update_date=1704067200000,
                                     entity_subtype_desc='example plan type', pl_date_8=1672531200000)
        rows[1]['attributes'].update(pl_date_8=None, last_update_date=1704067200000)
        result = self.reply(rows + [rows[1]])
        self.assertEqual(len(result['plans']), 9)
        self.assertEqual(result['plans_status'], 'ok')
        self.assertFalse(result['limited'])
        self.assertEqual(result['matches'], [{'name': 'A'}])
        first = result['plans'][0]
        self.assertEqual(first['plan_url'], rows[0]['attributes']['pl_url'])
        self.assertEqual([f['value'] for f in first['fields']],
                         ['P-1', 'example plan type', 'source status', '01.01.2023', '01.01.2024'])
        self.assertEqual([f['value'] for f in result['plans'][1]['fields']],
                         ['P-2', 'אין תאריך במקור', '01.01.2024'])
        args = self.fetch.call_args.args[0]
        self.assertTrue(args[-1].startswith(maps.XPLAN + '?'))
        params = parse_qs(urlsplit(args[-1]).query)
        self.assertEqual(params['inSR'], ['2039'])
        self.assertEqual(params['geometry'], ['180000.0,650000.0'])
        self.assertEqual(params['spatialRel'], ['esriSpatialRelIntersects'])
        self.assertNotIn('distance', params)
        self.assertNotIn('--insecure', args)

    def test_land_uses_are_scoped_to_each_plan_edition(self):
        common = dict(pl_number='P/ 5', mp_id=4321)
        mixed = {'attributes':dict(common, pl_id=99000001234.0, pl_landuse_string="  גן ציבורי,מגורים א' ")}
        referral = {'attributes':dict(common, pl_id=12345, pl_landuse_string='לפי תכנית אחרת')}
        result = self.reply([mixed, referral, mixed])
        self.assertEqual(result['plans_status'], 'ok')
        self.assertEqual([(p['edition_id'], p['plan_land_uses']) for p in result['plans']],
                         [('99000001234', "גן ציבורי,מגורים א'"), ('12345', 'לפי תכנית אחרת')])
        self.assertEqual(result['matches'], [{'name':'A'}])
        self.assertTrue(all('plan_land_uses' not in f for p in result['plans'] for f in p['fields']))
        self.fetch.assert_called_once()
        params = parse_qs(urlsplit(self.fetch.call_args.args[0][-1]).query)
        self.assertIn('pl_landuse_string', params['outFields'][0].split(','))

    def test_missing_use_and_invalid_edition_do_not_create_a_designation(self):
        for uses, edition in [(None,None), ('  ',True), (['A'],3.7), (123,0), ({},2**53)]:
            with self.subTest(uses=uses, edition=edition):
                result = self.reply([{'attributes':dict(pl_number='P', mp_id=87,
                                                        pl_landuse_string=uses, pl_id=edition)}])
                self.assertEqual(result['plans_status'], 'ok')
                self.assertNotIn('edition_id', result['plans'][0])
                self.assertNotIn('plan_land_uses', result['plans'][0])

    def test_partial_records_and_untrusted_source_links(self):
        valid = {'attributes': {'pl_number': 'P', 'pl_url': 'https://mavat.iplan.gov.il.example.org/'}}
        for rows, meta in (([valid], {'exceededTransferLimit': True}),
                           ([valid, {}, None], {}), ([valid] * 100, {})):
            with self.subTest(metadata=meta, row_count=len(rows)):
                result = self.reply(rows, **meta)
                self.assertTrue(result['limited'])
                self.assertEqual(result['plans_status'], 'partial')
                self.assertEqual(len(result['plans']), 1)
                self.assertNotIn('plan_url', result['plans'][0])

    def test_provider_error_does_not_hide_parcel(self):
        for data in (b'{"error":{"message":"unavailable"}}', b'<html>', b'{}'):
            self.fetch.return_value.stdout = data
            result = maps.lookup(self.query)
            self.assertEqual(result['plans_status'], 'unavailable')
            self.assertEqual(result['cadastre_status'], 'ok')
            self.assertTrue(result['limited'])
        self.fetch.side_effect = subprocess.TimeoutExpired('curl', 9)
        self.assertEqual(maps.lookup(self.query)['plans_status'], 'unavailable')

    def test_only_a_curl_timeout_retries_once(self):
        timeout = subprocess.CalledProcessError(28,'curl')
        self.fetch.side_effect = [timeout,subprocess.CompletedProcess('curl',0,stdout=b'{"features":[]}')]
        self.assertEqual(maps.lookup(self.query)['plans_status'],'ok')
        self.assertEqual(self.fetch.call_count,2)
        self.assertEqual(self.fetch.call_args_list[0],self.fetch.call_args_list[1])
        for code, count in [(28,2),(22,1),(63,1)]:
            self.fetch.reset_mock()
            self.fetch.side_effect = subprocess.CalledProcessError(code,'curl')
            self.assertEqual(maps.lookup(self.query)['plans_status'],'unavailable')
            self.assertEqual(self.fetch.call_count,count)

    def test_empty_and_unavailable_are_distinct(self):
        self.land.return_value = []
        result = self.reply([])
        self.assertEqual((result['cadastre_status'], result['plans_status']), ('empty', 'ok'))
        self.assertFalse(result['limited'])
        self.land.side_effect = OSError()
        result = self.reply([{'attributes': {'pl_number': 'P'}}])
        self.assertEqual((result['cadastre_status'], result['plans_status']), ('unavailable', 'ok'))
        self.assertEqual(result['plans'][0]['name'], 'P')
        self.assertTrue(result['limited'])

    def test_only_requested_sources_and_valid_coordinates(self):
        result = maps.lookup(dict(self.query, layers='21,15'))
        self.assertNotIn('plans', result)
        self.fetch.assert_not_called()
        self.land.reset_mock()
        for invalid in (dict(x=float('nan')), dict(y=910000), dict(layers='203,15,*')):
            with self.assertRaises(ValueError):
                maps.lookup(dict(self.query, **invalid))
        self.land.assert_not_called()
        self.fetch.assert_not_called()


class BoundaryChecks(unittest.TestCase):
    query = dict(x=220000, y=645000, layers='125', resolution=1, level=10)

    @staticmethod
    def feature(west, east, name):
        return dict(geometry=mapping(box(west, -1, east, 1)),
                    properties=dict(muni_heb=name, hearot='source caveat',
                                    cr_pnim='0001', parcel=8, gush_num=100))

    def setUp(self):
        coords = self.enterContext(patch.object(maps, 'TO_MERCATOR'))
        coords.transform.return_value = (0, 0)
        self.get = self.enterContext(patch.object(maps, 'fetch_json'))
        archive = self.enterContext(patch.object(maps, 'catalog'))
        archive.side_effect = AssertionError('A nearby archive entry cannot establish a boundary')

    def test_shared_boundary_retains_both_authorities_and_source_caveat(self):
        self.get.return_value = dict(type='FeatureCollection', features=[
            self.feature(-1, 0, 'A'), self.feature(0, 2, 'B'), self.feature(0.01, 2, 'C')])
        result = maps.lookup(self.query)
        self.assertEqual(result['authority_status'], 'ok')
        self.assertEqual([item['name'] for item in result['matches']], ['A', 'B'])
        fields = [f['value'] for f in result['matches'][0]['fields']]
        self.assertEqual(fields, ['0001', 'source caveat'])
        query = parse_qs(urlsplit(self.get.call_args.args[0]).query)
        self.assertEqual(query['typeNames'], ['regional_authorities'])
        self.assertEqual(query['srsName'], ['EPSG:3857'])

    def test_retry_only_a_lost_connection_and_only_once(self):
        ok = dict(type='FeatureCollection', features=[self.feature(-1, 1, 'A')])
        for problem in (TimeoutError(), URLError(ConnectionResetError())):
            self.get.reset_mock()
            self.get.side_effect = [problem, ok]
            self.assertEqual(maps.lookup(self.query)['authority_status'], 'ok')
            self.assertEqual(self.get.call_count, 2)
            self.assertEqual(self.get.call_args_list[0], self.get.call_args_list[1])
        self.get.reset_mock()
        self.get.side_effect = [TimeoutError(), TimeoutError(), ok]
        self.assertEqual(maps.lookup(self.query)['authority_status'], 'unavailable')
        self.assertEqual(self.get.call_count, 2)
        denied = self.enterContext(HTTPError(maps.CADASTRE, 403, 'Forbidden', {}, None))
        for final, expected in ((denied, 'unavailable'),
                                ({}, 'unavailable'), (dict(type='FeatureCollection', features=[]), 'empty')):
            self.get.reset_mock()
            self.get.side_effect = [final, ok]
            self.assertEqual(maps.lookup(self.query)['authority_status'], expected)
            self.assertEqual(self.get.call_count, 1)

    def test_no_nearest_parcel_or_authority_and_invalid_source_is_not_empty(self):
        self.get.return_value = dict(type='FeatureCollection', features=[self.feature(.1, 1, 'N')])
        result = maps.lookup(dict(self.query, layers='125,21,15'))
        self.assertEqual(result['matches'], [])
        self.assertEqual((result['authority_status'], result['cadastre_status']), ('empty', 'empty'))
        self.get.return_value = dict(type='FeatureCollection', features=[{'properties': {}}])
        result = maps.lookup(self.query)
        self.assertEqual(result['authority_status'], 'unavailable')
        self.assertTrue(result['limited'])


class JurisdictionChecks(unittest.TestCase):
    query = dict(x=190000.4, y=685000.8, layers='202', level=8, resolution=50)

    def setUp(self):
        self.fetch = self.enterContext(patch.object(maps.subprocess, 'run'))
        self.enterContext(patch.object(maps, 'catalog', side_effect=AssertionError('Nearby search')))

    def answer(self, layer, rows, **meta):
        data = dict(features=[dict(attributes=row) for row in rows], **meta)
        self.fetch.return_value.stdout = json.dumps(data).encode()
        result = maps.lookup(dict(self.query, layers=layer))
        self.assertEqual(result['matches'], [])
        return result['jurisdictions'][layer]

    def test_exact_area_codes_overlap_and_no_town_inference(self):
        region = dict(CodeMT=' 003 ', MT_Heb='Region', Sug_MT='Type', Machoz='District',
                      Muni_In_MT='Misleading', Area_sqm=500)
        result = self.answer('202', [region, region, dict(region, CodeMT='004')])
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['items'], [dict(name='Region', code=code, kind='Type', district='District')
                                           for code in ['003', '004']])
        request = self.fetch.call_args.args[0][-1]
        self.assertTrue(request.startswith(maps.PLANNING_BOUNDARIES+'3/query?'))
        params = parse_qs(urlsplit(request).query)
        self.assertEqual(params['inSR'], ['2039'])
        self.assertEqual(params['geometry'], ['190000.4,685000.8'])
        self.assertEqual(params['spatialRel'], ['esriSpatialRelIntersects'])
        self.assertNotIn('resultRecordCount', params)
        self.assertNotIn('distance', params)
        self.assertEqual(params['outFields'], ['MT_Heb,CodeMT,Sug_MT,Machoz'])

    def test_committee_is_distinct_from_authority_or_planning_area(self):
        fields = dict(Vaad_Heb=' ', CV_PNIM=' ', Muni_Heb='Council', CR_PNIM='0012')
        item = self.answer('124', [fields])['items'][0]
        self.assertIsNone(item['name'])
        named = self.answer('124', [dict(fields, Vaad_Heb='Village', CV_PNIM='0015')])
        self.assertEqual(named['items'], [dict(name='Village', code='0015', authority='Council',
                                              authority_code='0012')])
        self.assertTrue(named['source_url'].endswith('/2'))
        district = self.answer('224990',[dict(Nafa='Subdistrict')])
        self.assertEqual(district['items'], [dict(name='Subdistrict')])
        self.assertTrue(district['source_url'].endswith('/4'))

    def test_incomplete_empty_and_failed_sources_are_separate(self):
        self.assertEqual(self.answer('124', [])['status'], 'empty')
        self.assertEqual(self.answer('202', [{}])['status'], 'partial')
        self.assertEqual(self.answer('224990', [dict(Nafa=[])])['status'], 'partial')
        self.assertEqual(self.answer('124', [], exceededTransferLimit=True)['status'], 'partial')
        self.assertEqual(self.answer('224990', [dict(Nafa='A')]*1000)['status'], 'partial')
        self.fetch.return_value.stdout = b'{"error":{"code":400}}'
        with patch.object(maps, 'read_authorities', return_value=[dict(name='Town')]):
            result = maps.lookup(dict(self.query,layers='125,202'))
        self.assertTrue(result['limited'])
        self.assertEqual(result['matches'], [dict(name='Town')])
        self.assertEqual(result['jurisdictions']['202']['status'], 'unavailable')


class MunicipalCoverageChecks(unittest.TestCase):
    def setUp(self):
        runtime = str(Path(maps.__file__).parent/'deployment'/'macos')
        with patch.object(sys, 'path', [runtime, *sys.path]):
            from resident_server import Edition
        self.state = Edition.__new__(Edition)
        self.state.archive_capture = None
        self.state.area = box(10,10,20,20)
        self.outline = box(1,1,40,40).difference(box(22,22,24,24))
        self.geometry = dict(crs=2039, type='polygon', wkts=[self.outline.wkt,box(50,50,55,55).wkt])
        self.geo = dict(city='city',local_map=dict(municipality_area=dict(geometry=self.geometry)))
        self.state.municipality = maps.municipal_boundary(self.geo, 'city')
        self.fringe = dict(x=30,y=30,level=7,resolution=3)

    def test_preserve_holes_separate_parts_and_city_identity(self):
        area = self.state.municipality
        self.assertFalse(area.covers(Point(23,23)))
        self.assertTrue(area.covers(Point(51,51)))
        self.assertEqual(len(maps.boundary_rings(area)),2)
        self.assertTrue(maps.shape(dict(type='MultiPolygon',coordinates=maps.boundary_rings(area))).equals(area))
        self.assertIsNone(maps.municipal_boundary(self.geo, 'other'))
        for fields in [dict(crs=4326),dict(wkts=['broken']),dict(wkts=['POINT(10 10)']),dict(wkts=[])]:
            self.geometry.update(fields)
            self.assertIsNone(maps.municipal_boundary(self.geo, 'city'))
            self.geometry.update(crs=2039)

    def test_only_explicit_national_checks_outside_search_mask(self):
        with patch.object(maps,'lookup',return_value='national') as get:
            for ids in ('125,202,124,224990','15,21','203','13','362,363','53','303','canopy','20,210506,239488'):
                self.assertEqual(self.state.map_lookup(dict(self.fringe,layers=ids)), 'national')
            get.reset_mock()
            for params in ({},dict(layers=''),dict(layers='202,9999'),dict(layers='15',shape='record',layer='parcel_all'),
                           dict(layers='125',x=45),dict(layers='202',x=23,y=23),dict(layers='124',y=float('nan'))):
                with self.subTest(params=params), self.assertRaises(ValueError):
                    self.state.map_lookup(dict(self.fringe,**params))
            get.assert_not_called()
            self.state.municipality = None
            with self.assertRaises(ValueError):
                self.state.map_lookup(dict(self.fringe,layers='202'))
            self.state.map_lookup(dict(self.fringe,x=12,y=13,layers='202'))
            get.assert_called_once()

    def test_saved_circles_still_require_local_coverage(self):
        query=dict(self.fringe,layers='100',radius=2000,archive='1')
        with patch.object(maps,'circle_points',return_value='public') as get:
            self.assertEqual(self.state.circle_points(query), 'public')
            for change in (dict(archive='0'),dict(layers='100,20'),dict(radius=2001),dict(x=100)):
                with self.assertRaises(ValueError):
                    self.state.circle_points(dict(query,**change))
            get.assert_called_once()


    def test_point_and_radius_share_the_current_edition(self):
        import resident_server
        x, y = maps.TO_ITM.transform(35, 32)
        self.state.area = box(x-100, y-100, x+100, y+100)
        query = dict(x=x, y=y, level=11, resolution=1, layers='17', radius=50)
        self.addCleanup(maps.saved_circle_points.cache_clear)
        with patch.object(maps, 'fetch_json', side_effect=AssertionError('Unexpected remote lookup')):
            # Repeat the same coordinates and layer after changing editions.
            # A cached circle from the previous source must not survive.
            for name in ('first', 'second'):
                folder = Path('/example') / name
                sources = folder / 'development/municipal_intelligence_refresh/resident_geography'
                row = dict(geometry=mapping(Point(35, 32)), properties={'shem_misgeret': name})
                sample = [('2026-11-07', (34,31,36,33), 'https://example.org/', [row], False)]
                with (patch.object(resident_server, 'DATA', folder/'resident'),
                      patch.object(maps, 'layer_snapshots', return_value=sample) as load):
                    point = self.state.map_lookup(query)
                    circle = self.state.circle_points(query)
                self.assertEqual([r['name'] for r in point['matches']], [name])
                self.assertEqual([r['name'] for r in circle['points']], [name])
                self.assertEqual(circle['remaining_layers'], [])
                self.assertEqual([c.args for c in load.call_args_list], [('17', sources)] * 2)


class CensusChecks(unittest.TestCase):
    query = dict(x=215000, y=647000, layers='13', resolution=90, level=5)
    area = dict(attributes={'SEMEL_YISHUV': 42, 'STAT_2022': 7})
    total = dict(LocalityCode='42', LocNameHeb='Town', StatArea=None, StatAreaCmb=None,
                 pop_approx=8000, age0_19_pcnt=25, age20_64_pcnt=61, age65_pcnt='14')

    def setUp(self):
        self.get = self.enterContext(patch.object(maps, 'fetch_json'))
        self.enterContext(patch.object(maps, 'catalog', side_effect=AssertionError('Nearby search')))
        self.addCleanup(maps.census_rows.cache_clear)

    def read(self, rows, total=None):
        maps.census_rows.cache_clear()
        self.get.side_effect = [dict(features=[self.area]), dict(success=True, result={
            'total': len(rows) if total is None else total, 'records': rows})]
        return maps.lookup(self.query)['census']

    def test_only_published_locality_total_and_missing_age(self):
        result = self.read([dict(self.total, age65_pcnt=None)])
        self.assertEqual((result['members'], result['population']), ([], 8000))
        self.assertEqual(result['age_percent'], [25, 61, None])
        spatial, table = [parse_qs(urlsplit(call.args[0]).query) for call in self.get.call_args_list]
        self.assertEqual(spatial['geometry'], ['215000.0,647000.0'])
        self.assertEqual(spatial['spatialRel'], ['esriSpatialRelIntersects'])
        self.assertEqual(spatial['inSR'], ['2039'])
        self.assertNotIn('distance', spatial)
        self.assertEqual(json.loads(table['filters'][0]), {'LocalityCode': '42'})

    def test_single_and_combined_areas_preserve_scope(self):
        for key in ('7', '11+7', '7+5+4'):
            area = dict(self.total, StatArea=key.split('+')[0], StatAreaCmb=key, pop_approx=1500)
            result = self.read([self.total, area])
            self.assertEqual((result['area'], result['population']), (7, 1500))
            self.assertEqual(result['members'], key.split('+'))
            self.assertEqual(result['age_percent'], [25, 61, 14])

    def test_never_guess_area_or_fall_back_to_town(self):
        for groups in [('17',), ('7+7',), ('7', '8+7'), ('7+X',)]:
            rows = [dict(self.total, StatArea=key.split('+')[0], StatAreaCmb=key) for key in groups]
            self.assertEqual(self.read([self.total, *rows]), {'status': 'unpublished'})
        self.assertEqual(self.read([]), {'status': 'unpublished'})
        self.assertEqual(self.read([self.total], total=2), {'status': 'unavailable'})
        self.assertEqual(self.read([dict(self.total, LocalityCode='24')]), {'status': 'unavailable'})
        self.assertEqual(self.read([dict(self.total, age65_pcnt='NaN')]), {'status': 'unavailable'})

    def test_outside_boundary_and_outage_leave_other_sources_intact(self):
        self.enterContext(patch.object(maps, 'read_authorities', return_value=[{'name': 'Authority'}]))
        for response, expected in ((dict(features=[]), 'outside'),
                                   (dict(features=[self.area, self.area]), 'boundary'),
                                   (dict(features=[self.area], exceededTransferLimit=True), 'unavailable'),
                                   (TimeoutError(), 'unavailable')):
            self.get.side_effect = [response]
            result = maps.lookup(dict(self.query, layers='125,13'))
            self.assertEqual(result['census'], {'status': expected})
            self.assertEqual(result['authority_status'], 'ok')
            self.assertEqual(result['limited'], expected == 'unavailable')


class DrainageChecks(unittest.TestCase):
    query = dict(x=200000, y=650000, layers='53', level=6, resolution=50, radius=100)

    def setUp(self):
        self.fetch = self.enterContext(patch.object(maps, 'fetch_json'))
        self.snapshot = self.enterContext(patch.object(maps, 'archive_snapshot'))
        self.enterContext(patch.object(maps, 'catalog', side_effect=AssertionError('Nearby archive search')))
        maps.drainage_boundaries.cache_clear()
        self.addCleanup(maps.drainage_boundaries.cache_clear)

    @staticmethod
    def line(x, y, name=None):
        coords = [[200000+x, 650000+y], [200000+x, 650100+y]]
        return dict(properties=dict(fname=name, data_year=2014),
                    geometry=dict(type='MultiLineString', coordinates=[coords]))

    def lines(self, *rows, **meta):
        self.fetch.return_value = {
            'type': 'FeatureCollection', 'numberMatched': len(rows), 'numberReturned': len(rows),
            'features': list(rows), 'crs': {'properties': {'name': 'urn:ogc:def:crs:EPSG::2039'}}, **meta}
        return maps.lookup(self.query)['drainage']['53']

    def test_nearest_line_ignores_bbox_corners_and_zoom(self):
        unnamed = self.line(32, -55)
        result = self.lines(self.line(55, -2, 'Other line'), unnamed, self.line(-80, 80))
        self.assertEqual(result['distance_m'], 32)
        self.assertEqual(result['nearest'], [dict(name=None, year=2014, point=dict(x=200032, y=650000))])
        self.assertEqual(self.lines(self.line(-80, 80))['status'], 'empty')
        self.assertEqual(self.lines(self.line(60, 80))['distance_m'], 100)
        tied = self.lines(unnamed, self.line(-32, -25, 'Another'))
        self.assertEqual(len(tied['nearest']), 2)
        params = parse_qs(urlsplit(self.fetch.call_args.args[0]).query)
        self.assertEqual(params['bbox'], ['199900.0,649900.0,200100.0,650100.0,EPSG:2039'])
        self.assertEqual(params['typeNames'], ['water_flow'])

    def test_empty_incomplete_wrong_projection_and_error(self):
        self.assertEqual(self.lines(crs=None)['status'], 'empty')
        self.assertEqual(self.lines(self.line(1, 0), numberMatched=2), {'status': 'partial'})
        self.assertEqual(self.lines(exceededTransferLimit=True), {'status': 'partial'})
        self.assertEqual(self.lines(self.line(1, 0), crs={'properties': {'name':'EPSG:3857'}}),
                         {'status': 'unavailable'})
        self.assertEqual(self.lines(dict(geometry=None)), {'status': 'unavailable'})
        for radius in (float('nan'), 0, 2001):
            with self.assertRaises(ValueError):
                maps.lookup(dict(self.query, radius=radius))

    def test_boundary_and_source_independence(self):
        xy = self.enterContext(patch.object(maps, 'TO_WGS84'))
        xy.transform.return_value = (0, 0)
        def basin(west, east, name):
            return dict(geometry=mapping(box(west,-1,east,1)), properties=dict(fname=name, basin_code=12))
        rows=[basin(-1,0,'West'),basin(0,1,'East'),basin(0.01,0.5,'Nearby')]
        meta=dict(detected_at='2026-05-01T12:00:00+00:00', dataset_source_type='govmap',
                  change_summary=dict(total_rows=len(rows)))
        self.snapshot.side_effect = [(rows,meta),TimeoutError()]
        self.fetch.side_effect = TimeoutError()
        result=maps.lookup(dict(self.query, layers='142,227366,53'))
        data=result['drainage']
        self.assertEqual([a['name'] for a in data['142']['areas']], ['West','East'])
        self.assertEqual(data['142']['archived_at'], '2026-05-01')
        self.assertEqual(data['227366'], {'status':'unavailable'})
        self.assertEqual(data['53'], {'status':'unavailable'})
        self.assertTrue(result['limited'])
        xy.transform.return_value = (2, 2)
        self.assertEqual(maps.lookup(dict(self.query, layers='142'))['drainage']['142']['status'],'empty')

    def test_reject_partial_or_invalid_area_snapshot(self):
        meta=dict(detected_at='2026-05-01',dataset_source_type='govmap',change_summary=dict(total_rows=1))
        for rows in ([], [dict(geometry=mapping(box(1,1,1,1)),properties=dict(fname='Broken'))]):
            self.snapshot.return_value=rows,meta
            result=maps.lookup(dict(self.query,layers='142'))
            self.assertEqual(result['drainage']['142'], {'status': 'unavailable'})


class TenderChecks(unittest.TestCase):
    query = dict(x=200000, y=650000, layers='362,363', level=6, resolution=50)

    def setUp(self):
        for fn in (maps.tender_register, maps.tender_boundaries):
            fn.cache_clear()
            self.addCleanup(fn.cache_clear)
        self.fetch = self.enterContext(patch.object(maps, 'fetch_json'))
        self.enterContext(patch.object(maps, 'catalog', side_effect=AssertionError('Nearby search')))
        self.x, self.y = maps.TO_WGS84.transform(self.query['x'], self.query['y'])
        self.geometry = mapping(box(self.x-.001, self.y-.001, self.x+.001, self.y+.001))
        self.boundary = dict(michrazname='7/2024', url=maps.TENDER_URL+'20240007', statusmichraz='private')
        self.area = dict(michrazname='7/2024', mismigrash=' ב ')
        self.layers = {
            '362': [dict(geometry=self.geometry, properties=self.boundary)],
            '363': [dict(geometry=self.geometry, properties=self.area)],
        }
        self.enterContext(patch.object(maps, 'archive_snapshot', side_effect=self.snapshot))
        key = dict(TikID='01', MichrazID=20240007)
        self.row = dict(**key, MitchamName='ב', Winner='private',
                        TochnitMigrash=[dict(**key, Tochnit='P', MigrashName=n) for n in ('13  ', '17')],
                        GushHelka=[dict(**key, Gush='200', Helka='93')])
        self.fetch.return_value = dict(MichrazID=20240007, MichrazName='7/2024', Tik=[self.row])

    def snapshot(self, dataset):
        layer = next(k for k, value in maps.TENDER_LAYERS.items() if value == dataset)
        rows = self.layers[layer]
        date = '2026-01-02' if layer == '362' else '2026-01-05'
        return rows, dict(change_summary=dict(total_rows=len(rows)), dataset_source_type='govmap', detected_at=date)

    def test_exact_keys_distinct_dates_and_separate_lists(self):
        data = maps.lookup(self.query)
        self.assertFalse(data['limited'])
        self.assertEqual(data['matches'], [])
        t = data['tenders']
        self.assertEqual(t['362']['archived_at'], '2026-01-02')
        self.assertEqual(t['363']['archived_at'], '2026-01-05')
        self.assertEqual(t['register'], dict(status='ok', plots=[['P','13'],['P','17']], parcels=[['200','93']]))
        self.assertNotIn('private', json.dumps(data))
        self.fetch.assert_called_once_with(maps.TENDER_API + '20240007', 2_000_000)

    def test_nearby_polygon_or_hole_is_not_a_match(self):
        hole = box(self.x-.00001, self.y-.00001, self.x+.00001, self.y+.00001)
        self.layers['363'][0]['geometry'] = mapping(Polygon(self.geometry['coordinates'][0], [hole.exterior.coords]))
        result = maps.lookup(self.query)['tenders']
        self.assertEqual(result['363']['status'], 'empty')
        self.assertEqual(result['362']['status'], 'ok')
        self.assertNotIn('register', result)
        self.fetch.assert_not_called()

    def test_overlapping_area_or_reused_key_is_ambiguous(self):
        self.layers['363'].append(dict(geometry=mapping(box(34, 31, 34.1, 31.1)), properties=self.area))
        result = maps.lookup(self.query)['tenders']
        self.assertTrue(result['363']['items'][0]['ambiguous'])
        self.assertNotIn('register', result)
        maps.tender_boundaries.cache_clear()
        self.layers['363'][1] = dict(geometry=self.geometry, properties=dict(self.area, mismigrash='ג'))
        result = maps.lookup(self.query)['tenders']
        self.assertEqual(len(result['363']['items']), 2)
        self.assertNotIn('register', result)
        self.fetch.assert_not_called()

    def test_no_join_when_number_or_official_url_differs(self):
        self.area['michrazname'] = '8/2024'
        self.assertNotIn('register', maps.lookup(self.query)['tenders'])
        maps.tender_boundaries.cache_clear()
        self.area['michrazname'] = '7/2024'
        self.boundary['url'] = maps.TENDER_URL+'20240008'
        result = maps.lookup(self.query)['tenders']
        self.assertNotIn('url', result['362']['items'][0])
        self.assertNotIn('register', result)
        self.fetch.assert_not_called()

    def test_no_guess_from_plot_number_or_mismatched_child(self):
        self.row['MitchamName'] = '13'
        self.assertEqual(maps.lookup(self.query)['tenders']['register'], dict(status='unmatched'))
        maps.tender_register.cache_clear()
        self.row['MitchamName'] = 'ב'
        self.row['GushHelka'][0]['TikID'] = '1'
        self.assertEqual(maps.lookup(self.query)['tenders']['register'], dict(status='unavailable'))
        self.fetch.return_value['Tik'].append(self.row)
        self.assertEqual(maps.lookup(self.query)['tenders']['register'], dict(status='unmatched'))

    def test_failed_layer_isolated_and_retryable(self):
        rows = self.layers['363']
        self.layers['363'] = []
        data = maps.lookup(self.query)
        self.assertTrue(data['limited'])
        self.assertEqual(data['tenders']['363']['status'], 'unavailable')
        self.assertEqual(data['tenders']['362']['status'], 'ok')
        self.fetch.assert_not_called()
        self.layers['363'] = rows
        self.fetch.side_effect = URLError('offline')
        self.assertEqual(maps.lookup(self.query)['tenders']['register']['status'], 'unavailable')
        self.fetch.side_effect = None
        self.assertEqual(maps.lookup(self.query)['tenders']['register']['status'], 'ok')

    def test_sample_point_is_inside_a_sourced_non_rectangular_area(self):
        area = box(10, 20, 80, 90).difference(box(15, 25, 75, 85))
        row = dict(id='tested', geometry=dict(type='polygon', crs=2039, wkts=[area.wkt]), role_links=[{}])
        published = box(78, 20, 100, 90)
        result = maps.area_pins([row, dict(row, id='uncited', role_links=[]),
                                 dict(row, id='other', geometry=dict(row['geometry'], crs=4326))], published)
        self.assertEqual(list(result), ['tested'])
        self.assertTrue(area.contains(Point(*result['tested'])))
        self.assertTrue(published.contains(Point(*result['tested'])))
        self.assertEqual(maps.area_pins([row], box(15, 25, 75, 85)), {})


class NatureChecks(unittest.TestCase):
    query = dict(x=200000, y=650000, layers='303,216477,216478', level=6, resolution=50)

    def setUp(self):
        self.snapshot = self.enterContext(patch.object(maps, 'archive_snapshot'))
        self.enterContext(patch.object(maps, 'catalog', side_effect=AssertionError('Nearby search')))
        maps.nature_boundaries.cache_clear()
        self.addCleanup(maps.nature_boundaries.cache_clear)
        self.unit = dict(name_hativ='Region', name_yehid='Unit', km2=220.5, regishut_k='B',
                         tzomeh_hai='C', hydrolog=None, moreshet='A', other='omit')
        self.park = dict(park_heb_n='Reserve', park_type_='Type', plan_numbe='Plan', status_des='Status')
        self.proposal = dict(self.park, park_heb_n='Proposed', plan_numbe=None, status_des='Proposal')
        self.data = {
            '303': [self.row(-500, 100, self.unit), self.row(100, 300, dict(self.unit, name_yehid='Other'))],
            '216477': [self.row(100, 170, self.park)],
            '216478': [self.row(-10, 10, self.proposal)],
        }
        self.snapshot.side_effect = self.source

    @staticmethod
    def row(left, right, fields):
        x, y = maps.TO_WGS84.transform(200000, 650000)
        polygon = box(x+left/95000, y-.0001, x+right/95000, y+.0001)
        return dict(properties=fields, geometry=mapping(polygon))

    def source(self, dataset):
        layer = next(k for k, value in maps.NATURE_LAYERS.items() if value == dataset)
        rows = self.data[layer]
        return rows, dict(change_summary=dict(total_rows=len(rows)), dataset_source_type='govmap',
                          detected_at='2026-02-01T23:00:00Z')

    def test_radius_only_applies_to_reserves_and_keeps_sources_separate(self):
        data = maps.lookup(dict(self.query, radius=120))
        self.assertFalse(data['limited'])
        self.assertEqual(data['matches'], [])
        nature = data['nature']
        unit = nature['303']
        self.assertEqual(unit['radius_m'], 0)
        self.assertEqual(len(unit['items']), 1)
        self.assertEqual(unit['items'][0], dict(region='Region', unit='Unit', km2=220.5, overall='B',
                         ratings=[dict(label='צומח וחי', value='C'), dict(label='מורשת', value='A')]))
        park = nature['216477']['items'][0]
        self.assertFalse(park['at_point'])
        self.assertAlmostEqual(park['distance_m'], 100, delta=2)
        self.assertEqual(park['plan'], 'Plan')
        proposed = nature['216478']['items'][0]
        self.assertTrue(proposed['at_point'])
        self.assertIsNone(proposed['plan'])
        self.assertEqual(proposed['designation'], 'Proposal')
        for reach in (0, 80):
            result = maps.lookup(dict(self.query, radius=reach))['nature']
            self.assertEqual(result['303'], unit)
            self.assertEqual(result['216477']['status'], 'empty')
            self.assertEqual(result['216478']['items'], [proposed])

    def test_unnamed_or_unrated_units_remain_unknown(self):
        self.unit.update(name_yehid='', regishut_k=None, tzomeh_hai=None, moreshet=None, km2=None)
        item = maps.lookup(dict(self.query, layers='303'))['nature']['303']['items'][0]
        self.assertFalse(item['unit'])
        self.assertIsNone(item['overall'])
        self.assertEqual(item['ratings'], [])
        self.assertIsNone(item['km2'])
        self.assertEqual(self.snapshot.call_count, 1)

    def test_hole_shared_edge_and_invalid_ring(self):
        outer = box(199950,649950,200050,650050)
        inner = box(199980,649980,200020,650020)
        park = outer.difference(inner)
        item = dict(name='A')
        bad = box(200100,650000,200110,650010)
        with patch.object(maps, 'nature_boundaries', return_value=([(park,item),(inner,item),(bad,None)],'2026-01-01')):
            self.assertEqual(len(maps.read_nature('216477',200020,650000,0)['items']), 2)
            result = maps.read_nature('216477',200000,650000,20)
            self.assertEqual(result['status'],'ok')
            self.assertEqual([r['distance_m'] for r in result['items']], [0,20])
            self.assertEqual([r['at_point'] for r in result['items']], [True,False])
            self.assertEqual(maps.read_nature('216477',200000,650000,100)['status'],'partial')

    def test_real_self_intersection_limits_only_affected_searches(self):
        x, y = maps.TO_WGS84.transform(200000,650000)
        bow = Polygon([(x-.001,y-.001),(x+.001,y+.001),(x-.001,y+.001),(x+.001,y-.001)])
        self.data['216477'] = [dict(properties=self.park, geometry=mapping(bow))]
        result = maps.lookup(self.query)
        self.assertTrue(result['limited'])
        self.assertEqual(result['nature']['216477']['status'],'partial')
        self.assertEqual(result['nature']['216477']['items'],[])
        self.assertEqual(result['nature']['216478']['status'],'ok')
        self.assertEqual(maps.lookup(dict(self.query,x=201000))['nature']['216477']['status'],'empty')

    def test_unavailable_does_not_mean_no_match(self):
        self.data['216477'] = []
        result = maps.lookup(self.query)
        self.assertTrue(result['limited'])
        self.assertEqual(result['nature']['216477']['status'], 'unavailable')
        self.assertEqual(result['nature']['303']['status'], 'ok')
        for reach in (-1,2001,'nan','inf'):
            with self.assertRaises(ValueError):
                maps.lookup(dict(self.query, radius=reach))


class HealthChecks(unittest.TestCase):
    def setUp(self):
        self.catalog = self.enterContext(patch.object(maps, 'catalog', side_effect=TimeoutError()))
        self.snapshot = self.enterContext(patch.object(maps, 'latest_point_snapshot'))
        self.query = dict(x=215000, y=647000, layers='200555', archive='1', radius=250)

    def marker(self, offset, **fields):
        xy = maps.TO_WGS84.transform(self.query['x'] + offset, self.query['y'])
        return dict(geometry=dict(type='Point', coordinates=xy), properties=fields)

    def test_single_snapshot_exact_circle_and_town_only_address(self):
        station = self.marker(249, name='Station', hmo_desc='Provider', city_desc='Town',
                              address='Town', phone1='obsolete')
        self.snapshot.return_value = [station, self.marker(251, name='Other station')]
        result = maps.circle_points(self.query)
        self.assertNotIn('incomplete_layers', result)
        self.assertEqual(len(result['points']), 1)
        place = result['points'][0]
        self.assertEqual((place['provider'], place['address']), ('Provider', ''))
        self.assertNotIn('obsolete', str(result))
        self.assertEqual(maps.circle_points(dict(self.query, radius=100)), {'points': [], 'complete_layers': ['200555']})
        self.catalog.assert_not_called()

    def test_pinned_service_dataset_survives_missing_catalogue(self):
        self.snapshot.return_value = [self.marker(0, institut_1='Hospital', settleme_1='Town',
                                                  tel_no='obsolete')]
        result = maps.lookup(dict(self.query, layers='100,400', level=10, resolution=1))
        self.assertTrue(result['limited'])
        self.assertEqual(len(result['matches']), 1)
        self.assertEqual(result['matches'][0]['name'], 'Hospital')
        self.assertEqual(result['matches'][0]['health_layer'], '100')
        self.assertNotIn('obsolete', str(result))

    def test_outage_does_not_become_empty_coverage(self):
        self.snapshot.side_effect = TimeoutError()
        self.assertEqual(maps.circle_points(self.query), {'points': [], 'complete_layers': [], 'incomplete_layers': ['200555']})


class ParcelOutlineChecks(unittest.TestCase):
    """Use small, explicit squares to check boundaries without network requests."""

    def setUp(self):
        identity = Transformer.from_crs(2039, 2039, always_xy=True)
        for name in ('TO_MERCATOR', 'FROM_MERCATOR'):
            self.enterContext(patch.object(maps, name, identity))
        self.left = box(0, 0, 1, 1)
        self.right = box(1, 0, 2, 1)
        self.both = box(0, 0, 2, 1)

    @staticmethod
    def source(parts):
        rows = [{'type': 'Feature', 'geometry': mapping(poly),
                 'properties': {'gush_num': block, 'gush_suffix': suffix, 'parcel': parcel}}
                for poly, block, suffix, parcel in parts]
        return b'Archive citation\n' + json.dumps(dict(type='FeatureCollection', features=rows)).encode()

    def components(self, target, point, parts):
        raw = self.source(parts)
        return maps.parcel_components({'wkts': [target.wkt]}, point, raw, sha256(raw).hexdigest())

    def test_outline_and_click_are_independent(self):
        parts = [(self.left, 31, 1, 9), (self.right, 32, 0, 9), (box(2, 0, 3, 1), 32, 0, 10)]
        rows = self.components(self.both, Point(.5, .5), parts)
        self.assertEqual([(p['block'], p['parcel'], p['at_point']) for p in rows],
                         [('31/1', '9', True), ('32', '9', False)])
        for row, (polygon, *_) in zip(rows, parts):
            self.assertTrue(polygon.contains(Point(row['sample']['x'], row['sample']['y'])))
        edge = self.components(self.both, Point(1, .5), parts)
        self.assertEqual([p['at_point'] for p in edge], [True, True])
        self.assertEqual(self.components(self.both, Point(2.1, .5), parts), [])

    def test_gaps_crossing_parts_holes_and_conflicts(self):
        left = (self.left, 31, 0, 1)
        for other in [box(1.001, 0, 2, 1), box(1, 0, 2.01, 1), box(.6, 0, 2, 1)]:
            self.assertEqual(self.components(self.both, Point(.5, .5), [left, (other, 31, 0, 2)]), [])
        ring = Polygon(self.both.exterior, [box(.75, .25, 1.25, .75).exterior])
        self.assertEqual(self.components(ring, Point(1, .5), [(ring, 31, 0, 9)]), [])
        row, = self.components(ring, Point(.25, .25), [(ring, 31, 0, 9)])
        self.assertTrue(ring.contains(Point(row['sample']['x'], row['sample']['y'])))

    def test_only_verified_source_geometry_can_supply_numbers(self):
        source = maps.CADASTRE + '?typeNames=parcel_all&srsName=EPSG%3A3857'
        entry = dict(object='shape', sha='reviewed', source_url=source, site_id='govmap:1:2')
        places = dict(objects={'shape': dict(geometry=dict(type='polygon', crs=2039))},
                      records={'decision': [entry]})
        self.assertEqual(maps.parcel_documents(places, {}), {})
        documents = {'reviewed':'copy', 'other':'another'}
        self.assertEqual(maps.parcel_documents(places, documents), {'shape':'copy'})
        places['records']['decision'].append(dict(entry, sha='other'))
        self.assertEqual(maps.parcel_documents(places, documents), {})
        places['records']['decision'] = [dict(entry, source_url=source.replace('parcel_all','other'))]
        self.assertEqual(maps.parcel_documents(places, documents), {})
        with self.assertRaises(ValueError):
            maps.parcel_components({'wkts': [self.left.wkt]}, Point(.2, .2), b'{}', 'wrong')


if __name__ == '__main__':
    unittest.main()
