"""Verify the reader's update boundary using temporary, synthetic files."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import sync_maps as maps


class TestMapSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name).resolve() / 'source'
        self.runtime = Path(tmp.name).resolve() / 'runtime'
        self.runtime.mkdir()
        for path in maps.SHARED:
            data = '{"issues":[1],"events":[1],"records":[1]}' if path.suffix == '.json' else '# fixture'
            self.write(path, data)
        self.catalogue = maps.GEO / 'local_sources/example/address-updates.json'
        self.write(self.catalogue, '{"city":"municipality-example"}')
        self.overlay = self.source.parent / 'reader.js'
        self.overlay.write_text('reader override')
        original = self.runtime / maps.WEB / 'map-focus.js'
        original.parent.mkdir(parents=True)
        original.symlink_to(self.overlay)

    def write(self, path, data):
        file = self.source / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data)

    def test_drift_refresh_and_local_overrides(self):
        custom = maps.WEB / 'reader.js'
        self.write(custom, 'other dashboard')
        (self.runtime / custom).symlink_to(self.overlay)
        self.assertIn(self.catalogue, maps.synchronize(self.source, self.runtime, check=True))
        self.assertFalse((self.runtime / self.catalogue).exists())
        maps.synchronize(self.source, self.runtime)
        self.assertEqual((self.runtime / custom).read_text(), 'reader override')
        self.assertTrue((self.runtime / custom).is_symlink())
        self.assertFalse((self.runtime / maps.WEB / 'map-focus.js').is_symlink())
        self.assertEqual(self.overlay.read_text(), 'reader override')
        self.assertEqual(maps.synchronize(self.source, self.runtime), [])
        self.write(self.catalogue, '{"city":"municipality-example","records":{}}')
        self.assertEqual(maps.synchronize(self.source, self.runtime), [self.catalogue])

    def test_torn_and_missing_catalogues(self):
        maps.synchronize(self.source, self.runtime)
        self.write(maps.WEB / 'map-focus.js', 'new')
        for bad in ('{', '{"city":"municipality-other"}', None):
            if bad is not None:
                self.write(self.catalogue, bad)
            else:
                (self.source / self.catalogue).unlink()
            with self.assertRaises(ValueError):
                maps.synchronize(self.source, self.runtime)
            self.assertEqual((self.runtime / maps.WEB / 'map-focus.js').read_text(), '# fixture')

    def test_copy_failure_restores_previous_files(self):
        maps.synchronize(self.source, self.runtime)
        paths = [maps.WEB / 'govmap-focus.js', maps.WEB / 'map-focus.js']
        for f in paths:
            self.write(f, 'new version')
        replace = os.replace
        def fail_once(src, dst):
            if dst == self.runtime / paths[1] and 'new' in src.parts:
                raise OSError('simulated interrupted installation')
            replace(src, dst)
        with patch.object(maps.os, 'replace', side_effect=fail_once):
            with self.assertRaises(OSError):
                maps.synchronize(self.source, self.runtime)
        for f in paths:
            self.assertEqual((self.runtime / f).read_text(), '# fixture')


if __name__ == '__main__':
    unittest.main()
