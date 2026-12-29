"""Offline archive-directory, process restart and readiness error contracts."""
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parent / 'macos'))
from resident_server import Handler, LOCAL, map_objects as maps


def layer(n):
    return dict(table=f'govmap_{n}_abcd_ef01', source_type='govmap',
                source_url=f'https://www.govmap.gov.il/?lay={n}', field_flags=dict(has_geometry=True))


class ArchiveRateTests(unittest.TestCase):
    def test_restart_preserves_provider_deadline_without_caching_results(self):
        url = maps.ARCHIVE + '/api/tables'
        limit = maps.HTTPError(url, 429, 'busy', {'Retry-After': '60'}, None)
        self.addCleanup(limit.close)
        with (TemporaryDirectory() as state, patch.dict(os.environ, MUNICIPAL_SEARCH_STATE=state),
              patch.object(maps, '_archive_resume', 0), patch.object(maps, 'time', return_value=100) as clock,
              patch.object(maps, 'monotonic', return_value=10) as now,
              patch.object(maps, '_fetch_json', side_effect=[limit, {'live': True}]) as fetch):
            with self.assertRaises(maps.HTTPError):
                maps.fetch_json(url, 100)
            maps._archive_resume = 0
            clock.return_value = 150
            now.return_value = 5
            with self.assertRaises(maps.HTTPError) as blocked:
                maps.fetch_json(url + '/features', 100)
            blocked.exception.close()
            fetch.assert_called_once()
            now.return_value = 15
            clock.return_value = 160
            self.assertEqual(maps.fetch_json(url, 100), {'live': True})
            self.assertEqual(fetch.call_count, 2)

    def test_rate_limit_applies_to_next_layer_only_until_retry_after(self):
        url = maps.ARCHIVE+'/api/tables'
        limit = maps.HTTPError(url,429,'busy',{'Retry-After':'60'},None)
        self.addCleanup(limit.close)
        with (patch.object(maps,'_archive_resume',0), patch.object(maps,'monotonic',return_value=10) as now,
              patch.object(maps,'_fetch_json',side_effect=[limit,{},{}]) as fetch):
            with self.assertRaises(maps.HTTPError):
                maps.fetch_json(url,100)
            now.return_value=69
            with self.assertRaises(maps.HTTPError) as stopped:
                maps.fetch_json(url+'/other/features',100)
            self.assertTrue(maps.archive_outage(stopped.exception))
            stopped.exception.close()
            fetch.assert_called_once()
            self.assertEqual(maps.fetch_json(maps.GOVMAP,100),{})
            now.return_value=70
            self.assertEqual(maps.fetch_json(url+'/other/features',100),{})
            self.assertEqual(fetch.call_count,3)

    def test_archive_retry_date_and_missing_header(self):
        with patch.object(maps,'time',return_value=10):
            self.assertEqual(maps._archive_delay({'Retry-After':'Thu, 01 Jan 1970 00:01:10 GMT'}),60)
            self.assertEqual(maps._archive_delay(None),30)
            self.assertEqual(maps._archive_delay({'Retry-After':'invalid'}),30)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, MUNICIPAL_SEARCH_STATE=str(self.state)))
        self.release = self.enterContext(patch.object(maps, '_catalog_release', return_value='a'*64))
        self.real_fetch = maps.fetch_json
        self.fetch = self.enterContext(patch.object(maps, 'fetch_json'))
        self.fetch.return_value = dict(tables=[layer(71), layer(91)])
        self.enterContext(patch.object(maps, 'time', return_value=7201))
        maps.catalog.cache_clear()
        self.addCleanup(maps.catalog.cache_clear)
        self.addCleanup(maps.archive_features.cache_clear)

    def test_restart_requires_live_features_for_every_layer(self):
        tables = maps.catalog(2)
        self.assertEqual(set(tables), {'71', '91'})
        maps.catalog.cache_clear()
        self.fetch.reset_mock()
        self.fetch.return_value = dict(type='FeatureCollection', features=[], exceededTransferLimit=False)
        result = maps.archived_circle_points(100000, 500000, 100, ['71', '91'])
        self.assertEqual(result, dict(points=[], complete_layers=['71', '91']))
        self.assertEqual(self.fetch.call_count, 2)
        self.assertEqual({call.args[0].split('/features?')[0] for call in self.fetch.call_args_list},
                         {maps.ARCHIVE+'/api/tables/'+table['table'] for table in tables.values()})
        self.fetch.side_effect = TimeoutError()
        self.assertEqual(maps.archived_circle_points(100000, 500000, 110, ['71']),
                         dict(points=[], complete_layers=[], incomplete_layers=['71']))

    def test_same_hour_only_and_other_release_is_cold(self):
        maps.catalog(2)
        maps.catalog.cache_clear()
        self.fetch.side_effect = TimeoutError()
        with TemporaryDirectory() as other, patch.dict(os.environ, MUNICIPAL_SEARCH_STATE=other):
            with self.assertRaises(maps.ArchiveCatalogError):
                maps.catalog(2)
        with self.assertRaises(maps.ArchiveCatalogError):
            maps.catalog(3)
        self.assertEqual(self.fetch.call_count, 3)

    def test_corruption_and_foreign_metadata_are_cache_misses(self):
        maps.catalog(2)
        path = self.state / 'map-catalog-v1.cache'
        bad = layer(71)
        bad['source_url'] = 'https://example.invalid/?lay=71'
        data = json.dumps(dict(hour=2, archive=maps.ARCHIVE, tables=[bad])).encode()
        for invalid in (b'truncated', path.read_bytes()+b' ', sha256(data).hexdigest().encode()+b'\n'+data):
            path.write_bytes(invalid)
            maps.catalog.cache_clear()
            self.assertEqual(maps.catalog(2)['71'], layer(71))
        self.assertEqual(self.fetch.call_count, 4)

    def test_cold_timeout_bad_catalog_and_bad_input_are_distinct(self):
        self.fetch.side_effect = [TimeoutError(), URLError(TimeoutError()), {'tables': []}, {'tables':[layer(71)]}]
        with ThreadingHTTPServer((LOCAL, 0), Handler) as server:
            server.edition = SimpleNamespace(pages={}, circle_points=maps.circle_points)
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                def request(radius):
                    conn = HTTPConnection(LOCAL, server.server_port, timeout=3)
                    try:
                        conn.request('GET', '/context-api/map-circle-points?x=100000&y=500000'
                                     '&layers=71&archive=1&radius='+str(radius))
                        response = conn.getresponse()
                        response.read()
                        return response.status
                    finally:
                        conn.close()

                self.assertEqual(request(-1), 404)
                with self.assertLogs(level='WARNING') as log:
                    self.assertEqual([request(100) for _ in range(3)], [504, 504, 502])
                self.assertIn('TimeoutError', log.output[0])
                self.assertNotIn('100000', str(log.output))
                self.assertFalse(list(self.state.iterdir()))
                self.assertEqual(maps.catalog(2)['71'], layer(71))
            finally:
                server.shutdown()
                thread.join()

    def test_transfer_requires_a_new_live_directory(self):
        maps.catalog(2)
        maps.catalog.cache_clear()
        self.release.return_value = 'b'*64
        self.fetch.return_value = dict(tables=[layer(9)])
        self.assertEqual(set(maps.catalog(2)), {'9'})
        self.assertEqual(self.fetch.call_count, 2)

    def test_spatial_continuation_and_resource_bounds(self):
        def batch(offset, more):
            return dict(type='FeatureCollection', features=[{'id': offset}], limit=1, offset=offset,
                        numberReturned=1, exceededTransferLimit=more)

        bbox = (30, 31, 32, 33)
        self.fetch.side_effect = [batch(0, True), batch(1, False)]
        self.assertEqual(maps._circle_features('71', layer(71), bbox), ([{'id': 0}, {'id': 1}], False))
        self.assertEqual([maps.parse_qs(maps.urlsplit(c.args[0]).query)['offset']
                          for c in self.fetch.call_args_list], [['0'], ['1']])
        self.assertLessEqual(sum(c.args[1] for c in self.fetch.call_args_list), 4_000_000)
        self.assertLessEqual(self.fetch.call_args.kwargs['timeout'], 6)
        for invalid in (batch(0, False), dict(batch(1, False), numberReturned=0),
                        dict(batch(1, False), exceededTransferLimit=None)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.fetch.side_effect = [batch(0, True), invalid]
                maps._circle_features('71', layer(71), bbox)
        self.fetch.side_effect = [batch(i, True) for i in range(4)]
        self.assertTrue(maps._circle_features('71', layer(71), bbox)[1])

    def test_matching_rows_without_full_coverage_never_pass(self):
        import packing_parity as parity
        layers = sorted(parity.MAP_POINT['layers'].split(','))
        empty = dict(points=[], complete_layers=layers)
        for fault in (dict(points=[]), dict(empty, complete_layers=layers[1:]),
                      dict(empty, incomplete_layers=layers[:1]), dict(empty, complete_layers=layers*2)):
            with self.subTest(fault=fault), patch.object(parity, 'lookup', side_effect=[
                    {'matches': []}, dict(points=[], remaining_layers=[]), fault]):
                with self.assertRaises(parity.MapBehaviorMismatch):
                    parity.map_behavior('http://127.0.0.1')

    def test_compressed_directory_is_bounded_and_checked(self):
        from gzip import compress
        from io import BytesIO

        raw = json.dumps({'tables': [layer(71)]}).encode()
        payload = compress(raw)
        for body, cap, expected in [(payload, len(raw), True), (payload, len(raw)-1, False),
                                    (payload[:-2], len(raw), False)]:
            stream = BytesIO(body)
            stream.headers = {'Content-Encoding': 'gzip'}
            with patch.object(maps, 'urlopen', return_value=stream):
                if expected:
                    self.assertEqual(self.real_fetch(maps.ARCHIVE+'/api/tables', cap), json.loads(raw))
                else:
                    with self.assertRaises((ValueError, OSError)):
                        self.real_fetch(maps.ARCHIVE+'/api/tables', cap)
