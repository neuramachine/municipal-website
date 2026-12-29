"""The offline contract uses the real page parser, resident lookups and release switch."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path[:0] = [str(Path(__file__).resolve().parent / 'macos'), str(Path(__file__).resolve().parent)]
import resident_server
import archive_capture as archive
import packing_parity as parity
import map_objects as maps
from test_map_catalog import layer
import test_handoff
import manage


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.site = Path(self.enterContext(TemporaryDirectory())) / 'site'
        (self.site/'resident').mkdir(parents=True)
        self.path = self.site/archive.FILE
        self.query = dict(x=150000, y=600000, layers='71,91')
        self.enterContext(patch.object(parity, 'MAP_POINT', self.query))
        self.enterContext(patch.object(archive, 'time', return_value=100000))
        self.enterContext(patch.dict(maps.os.environ, MUNICIPAL_SEARCH_STATE=''))
        self.get = self.enterContext(patch.object(maps, 'fetch_json', side_effect=self.live))
        self.expected = dict(point_matches=[['Park', 'Places']], contexts={},
                             circle_markers=[['71','Park',150000,600000]],
                             archive_circle_markers=[['71','Park',150000,600000]])
        (self.site/'resident'/parity.REFERENCE_FILE).write_text(json.dumps({'map_behavior': self.expected}))
        for func in (maps.saved_circle_points, maps.catalog, maps.archive_features):
            func.cache_clear()
            self.addCleanup(func.cache_clear)
        archive.capture(self.site, 'edition')
        self.pin()
        self.capture = archive.load(self.site)
        self.circle = dict(self.query, radius=parity.CIRCLE_RADIUS, archive='1')
        self.point = dict(self.query, resolution=parity.CLICK_RESOLUTION, level=parity.CLICK_LEVEL)
        self.get.reset_mock()

    def live(self, url, *args, **kwargs):
        if url.endswith('/tables'):
            return dict(tables=[dict(layer(k), columns=[dict(name=maps.NAME_FIELDS[0], alias='שם')],
                                     title='Places', archive_url='/archive/example') for k in self.query['layers'].split(',')])
        coords = maps.TO_WGS84.transform(self.query['x'], self.query['y'])
        park = dict(geometry=dict(type='Point',coordinates=coords), properties={maps.NAME_FIELDS[0]:'Park'})
        return dict(type='FeatureCollection', features=[park] if 'govmap_71_' in url else [],
                    exceededTransferLimit=False)

    def pin(self, snapshot='edition'):
        manifest = dict(snapshot=snapshot, files={archive.FILE:sha256(self.path.read_bytes()).hexdigest()})
        (self.site.parent/'release.json').write_text(json.dumps(manifest))

    def check(self, capture):
        def lookup(path, origin, **params):
            if path.endswith('map-object'):
                return maps.lookup(params, capture=capture)
            if 'archive' in params:
                params['archive'] = str(params['archive'])
            return maps.circle_points(params, capture=capture)
        with patch.object(parity, 'lookup', side_effect=lookup), patch.object(parity,'CONTEXT_DECISIONS', ()), \
                patch.object(parity,'MAP_RETRY_DELAYS', ()):
            return parity.verify_map_behavior('http://127.0.0.1', self.expected, capture=capture)

    def test_build_reuse_preserves_age_and_requires_original_digest(self):
        raw = self.path.read_bytes()
        src = self.site.parent/'prior'
        self.path.rename(src)
        with self.assertRaises(ValueError):
            archive.install(self.site, 'edition', src, '0'*64)
        archive.install(self.site, 'edition', src, sha256(raw).hexdigest())
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(archive.load(self.site).at, self.capture.at)

    def test_published_map_keeps_original_date_and_refuses_drift(self):
        record = self.site.parent/'release.json'
        manifest = json.loads(record.read_bytes())
        key = 'resident/' + parity.REFERENCE_FILE
        manifest['files'][key] = sha256((self.site/key).read_bytes()).hexdigest()
        manifest['published_map'] = archive.edition_id(manifest)
        record.write_text(json.dumps(manifest))
        with patch.object(archive, 'time', return_value=100000 + 90*86400):
            self.get.side_effect = AssertionError('external request')
            for _ in range(2):
                frozen = archive.load(self.site)
                self.assertEqual(frozen.at, 100000)
                self.assertTrue(self.check(frozen))
                self.assertTrue(frozen.covers(150010,600010,50,['71']))
                self.assertFalse(frozen.covers(150000,600000,5000,['71']))
                self.assertFalse(frozen.covers(150000,600000,10,['900']))
            self.get.assert_not_called()
            record.write_text(json.dumps(dict(manifest, snapshot='different')))
            with self.assertRaises(ValueError):
                archive.load(self.site)
            transferred = dict(manifest, snapshot='new-resident-edition',
                               map_capture_snapshot=manifest['snapshot'])
            transferred['published_map'] = archive.edition_id(transferred)
            record.write_text(json.dumps(transferred))
            self.assertTrue(self.check(archive.load(self.site)))
            transferred['map_capture_snapshot'] = 'different'
            record.write_text(json.dumps(transferred))
            with self.assertRaises(ValueError):
                archive.load(self.site)
            record.write_text(json.dumps(manifest))
            self.path.write_bytes(self.path.read_bytes()+b' ')
            with self.assertRaises(ValueError):
                archive.load(self.site)
            self.path.unlink()
            with self.assertRaises(ValueError):
                archive.load(self.site)

    def test_code_only_release_rejects_source_database_and_map_drift(self):
        import build_resident as build
        from macos import manage as controller
        package = self.site.parent
        record = package/'release.json'
        prior = json.loads(record.read_bytes())
        key = 'resident/' + parity.REFERENCE_FILE
        prior['files'][key] = sha256((self.site/key).read_bytes()).hexdigest()
        prior.update(citations={'doc':'digest'}, published_map=archive.edition_id(prior))
        record.write_text(json.dumps(prior))
        pin = build.sha(record)
        dest = package/'out'
        dest.mkdir()
        with patch.object(controller, 'source_package', return_value=(package, prior)):
            for change in (dict(snapshot='changed'),dict(citations={}),
                           dict(files={**prior['files'],str(controller.REVIEWED):'new'})):
                with self.assertRaises(ValueError):
                    build.preserve_edition(package, pin, dest, dict(prior, **change))
            with self.assertRaises(ValueError):
                build.preserve_edition(package, '0'*64, dest, prior)
            build.preserve_edition(package, pin, dest, dict(prior, files=prior['files'].copy()))
            self.assertEqual((dest/archive.FILE).read_bytes(), self.path.read_bytes())
            (dest/archive.FILE).unlink()
            self.path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                build.preserve_edition(package, pin, dest, dict(prior, files=prior['files'].copy()))

    def test_cold_restart_then_live_recovery(self):
        for error in [HTTPError('archive', status, 'temporary', {}, None) for status in [502,503]] + [
                TimeoutError(), URLError(TimeoutError())]:
            with self.subTest(error=error):
                self.get.side_effect = error
                for _ in range(2):
                    maps.catalog.cache_clear()
                    maps.archive_features.cache_clear()
                    notes = self.check(archive.load(self.site))
                    self.assertEqual(len(notes), 3)
                    self.assertTrue(all(n['captured']==100000 and n['layers']==['71','91'] for n in notes))
                self.get.side_effect = self.live
                self.assertEqual(self.check(self.capture), [])

    def test_missing_corrupt_expired_or_wrong_edition(self):
        raw = self.path.read_bytes()
        self.path.unlink()
        self.assertIsNone(archive.load(self.site))
        self.get.side_effect = TimeoutError()
        with self.assertRaises(parity.MapBehaviorMismatch):
            self.check(None)
        self.path.write_bytes(raw+b' ')
        with self.assertRaisesRegex(ValueError,'fingerprint'):
            archive.load(self.site)
        self.path.write_bytes(raw)
        self.pin('another')
        with self.assertRaises(ValueError):
            archive.load(self.site)
        self.pin()
        with patch.object(archive, 'time', return_value=100000+archive.MAX_AGE):
            self.assertIsNone(archive.load(self.site))
            with self.assertRaises(parity.MapBehaviorMismatch):
                self.check(self.capture)
        with patch.object(archive, 'time', return_value=99999), self.assertRaises(ValueError):
            archive.load(self.site)

    def test_expired_rollback_uses_only_fresh_verified_partner(self):
        import service
        root = self.site.parent.resolve()
        (root/'run').mkdir()
        partner = root/'releases/new'
        (partner/'site').mkdir(parents=True)
        (root/'current').symlink_to(partner)
        data = json.loads(self.path.read_bytes())
        now = data['captured'] + archive.MAX_AGE
        data['captured'] = now
        pages = partner/'site'/archive.FILE

        def publish(snapshot='edition'):
            pages.write_text(json.dumps(data))
            manifest = dict(snapshot=snapshot, resident_scope_approved=True,
                            files={archive.FILE:sha256(pages.read_bytes()).hexdigest()})
            raw = json.dumps(manifest).encode()
            (partner/'release.json').write_bytes(raw)
            pin = sha256(raw).hexdigest()
            (root/'run/ready.json').write_text(json.dumps(dict(ready=True, verification_only=False, manifest_sha256=pin)))
            return json.dumps([str(partner), pin])

        self.get.side_effect = TimeoutError()
        with patch.object(archive, 'time', return_value=now):
            self.assertIsNone(archive.load(self.site))
            self.assertIsNone(archive.load(self.site, publish('other')))
            peer = publish()
            with patch.dict(maps.os.environ, MUNICIPAL_ARCHIVE_PARTNER='untrusted'):
                self.assertEqual(service.archive_partner(root, root, False), peer)
                self.assertIsNone(service.archive_partner(root, partner, False))
            with patch.dict(maps.os.environ, MUNICIPAL_ARCHIVE_PARTNER=peer):
                self.assertEqual(service.archive_partner(root, root, True), peer)
            proof = archive.load(self.site, peer)
            notes = self.check(proof)
            self.assertEqual(len(notes), 3)
            self.assertTrue(all(n['digest']==proof.digest and n['captured']==now for n in notes))
            self.get.side_effect = self.live
            self.assertEqual(self.check(proof), [])
            with patch.object(archive, 'time', return_value=now+archive.MAX_AGE):
                self.assertIsNone(archive.load(self.site, peer))
            pages.write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError, 'fingerprint'):
                archive.load(self.site, peer)
            data['query']['radius'] += 1
            changed = publish()
            with self.assertRaisesRegex(ValueError, 'manifest changed'):
                archive.load(self.site, peer)
            with self.assertRaisesRegex(ValueError, 'Incompatible'):
                archive.load(self.site, changed)
            (root/'run/ready.json').write_text('{"ready":true,"manifest_sha256":"bad"}')
            with self.assertRaisesRegex(RuntimeError, 'Unverified'):
                service.archive_partner(root, root, False)

    def test_changed_pages_and_wrong_request(self):
        raw = self.path.read_bytes()
        for change in ['page','marker','query','layer']:
            data = json.loads(raw)
            if change=='layer':
                data['tables'].pop()
            elif change=='query':
                data['query']['radius'] += 1
            else:
                page = next(p for p in data['pages'].values() if p['features'])
                if change=='marker':
                    page['features'].clear()
                else:
                    page['exceededTransferLimit'] = True
            self.path.write_text(json.dumps(data))
            self.pin()
            with self.assertRaises((KeyError,ValueError)):
                archive.load(self.site)
        self.get.side_effect = TimeoutError()
        for change in [dict(radius=100),dict(x=151000),dict(layers='71')]:
            with self.assertRaises(maps.ArchiveCatalogError):
                maps.circle_points(dict(self.circle, **change), capture=self.capture)
        self.assertTrue(maps.lookup(dict(self.point, level=8), capture=self.capture)['limited'])

    def test_invalid_directory_layer_gap_and_truncation_block(self):
        for tables in [[], [layer('71')]]:
            maps.catalog.cache_clear()
            self.get.side_effect = lambda *a, **kw: dict(tables=tables)
            with self.assertRaises(parity.MapBehaviorMismatch):
                self.check(self.capture)
        maps.catalog.cache_clear()
        self.get.side_effect = self.live
        maps.catalog(int(maps.time()//3600))
        for bad in [{},dict(exceededTransferLimit=True),dict(exceededTransferLimit=True,offset=0)]:
            def partial(url,*a,**kw):
                if 'offset=1' in url:
                    raise TimeoutError()
                return dict(type='FeatureCollection',features=[{}],**bad)
            self.get.side_effect = partial
            result = maps.circle_points(self.circle,capture=self.capture)
            self.assertEqual(result['complete_layers'], [])
            self.assertNotIn('archive_capture',result)

    def test_failure_of_one_layer_and_real_empty_layer(self):
        def unavailable(url,*args,**kwargs):
            if 'govmap_71_' in url:
                raise TimeoutError()
            return self.live(url)
        self.get.side_effect = unavailable
        result = maps.circle_points(self.circle, capture=self.capture)
        self.assertEqual(result['complete_layers'], ['71','91'])
        self.assertEqual(result['archive_capture']['layers'], ['71'])
        self.assertEqual(parity.markers(result['points']),self.expected['archive_circle_markers'])
        self.assertEqual(maps.circle_points(self.circle)['incomplete_layers'],['71'])

    def test_promotion_rollback_and_failed_activation(self):
        root = Path(self.enterContext(TemporaryDirectory(dir='/tmp'))).resolve()
        (root/'run').mkdir()
        old, new = [root/'releases'/name for name in ['old','new']]
        for dest in (old,new):
            dest.mkdir(parents=True)
            (dest/'release.json').write_text(dest.name)
        (root/'current').symlink_to(old)
        def check(dest):
            try:
                self.check(archive.load(self.site))
            except parity.MapBehaviorMismatch as exc:
                raise RuntimeError('Rejected by test') from exc
        box, _ = test_handoff.local_supervisor(self,root,check)
        box.activate(old,manage.filehash(old/'release.json'))
        self.get.side_effect = TimeoutError()
        maps.catalog.cache_clear()
        manage.switch(new)
        self.assertEqual(manage.current(),new)
        manage.switch(manage.current('previous'))
        self.assertEqual(manage.current(),old)
        worker = box.listener.active
        self.path.unlink()
        with self.assertRaisesRegex(RuntimeError,'Readiness rejected'):
            manage.switch(new)
        self.assertIs(box.listener.active,worker)
        self.assertEqual(manage.current(),old)
