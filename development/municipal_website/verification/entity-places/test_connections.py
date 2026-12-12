"""Exercise the read-only join independently of any particular municipality."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from municipal_intelligence_refresh.resident_geography import place_connections


class TestConnections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / 'sample'
        folder.mkdir()
        sources = patch.object(place_connections, 'SOURCES', folder.parent)
        sources.start()
        self.addCleanup(sources.stop)
        self.path = folder / 'place-connections.json'
        self.city = 'municipality-sample'
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE records(id, issue, milestone, is_decision, original_live);
            CREATE TABLE issues(id, city);
            CREATE TABLE milestones(id, issue, record, sha, pages, heading);
            CREATE TABLE sources(sha, original_url);
            INSERT INTO issues VALUES ('i','municipality-sample'),('other','outside');
            INSERT INTO sources VALUES ('vote','a'),('annex','b');
            INSERT INTO records VALUES ('one','i','s1',1,1), ('two','i','s2',1,1),
                ('three','i','s3',1,1), ('other','other','s4',1,1), ('draft','i','s5',1,0);
            INSERT INTO milestones VALUES ('s1','i','one','vote','[4]','Vote one'),
                ('s2','i','two','vote','[4]','Vote two'), ('s3','i','three','vote','[5]','Vote three'),
                ('s4','other','other','vote','[4]','Elsewhere'), ('s5','i','draft','vote','[4]','Draft'),
                ('e','i',NULL,'annex','[9]','Annex');
        """)
        a = dict(sha='vote',stage='s1',pages=[4],url='a')
        b = dict(sha='annex',stage='e',pages=[9],url='b')
        group = dict(source=b,role='proposal_only',limit='Proposed sites',
                     places=[dict(name='East',site_id='E'),dict(name='West',site_id='W')])
        self.review = dict(source=a,review_ids=['r1'],finding='context',note='scope',groups=[group])
        self.catalogue = dict(city=self.city,records={'one':self.review})

    def collect(self, city=None):
        self.path.write_text(json.dumps(self.catalogue))
        places = {'records':{'one':[], 'three':[dict(site_id='G',object='g',orientation_only=False)]}}
        place_connections.connect_places(self.db,city or self.city,dict(name='Town'),places)
        return places

    def test_coverage_and_scope(self):
        p = self.collect()
        self.assertEqual(set(p['records']), {'one','two','three'})
        self.assertEqual([x['name'] for x in p['records']['one']], ['East','West'])
        self.assertTrue(all(x['object'] is None and not x['fallback'] for x in p['records']['one']))
        self.assertEqual(p['records']['one'][1]['evidence']['pages'], [9])
        self.assertEqual(p['records']['three'][0]['object'], 'g')
        self.assertFalse(p['records']['three'][0]['fallback'])
        fallback, = p['records']['two']
        self.assertTrue(fallback['fallback'])
        self.assertIsNone(fallback['object'])
        self.assertEqual(fallback['site_id'], self.city)
        self.assertEqual(p['record_info']['two']['review_state'], 'unreviewed')

    def test_later_site_merges_only_with_verified_identity(self):
        self.catalogue['identities'] = {'old':dict(entity_id='E', aliases=['East'])}
        self.path.write_text(json.dumps(self.catalogue))
        places = {'records':{'one':[dict(site_id='old', name='Old', object='a', orientation_only=True),
                                    dict(site_id='different', name='West', object='b', orientation_only=True)]}}
        place_connections.connect_places(self.db,self.city,dict(name='Town'),places)
        first, other, separate = places['records']['one']
        self.assertEqual(first['object'], 'a')
        self.assertEqual(first['connections'][0]['name'], 'East')
        self.assertEqual(other['object'], 'b')
        self.assertEqual(separate['name'], 'West')
        self.assertIsNone(separate['object'])

    def test_reviewed_location_keeps_own_role_and_requires_all_sources(self):
        feature = dict(id='old', source_sha='annex', provider='gazetteer', geometry={'type':'point'},
                       name_he='Other vote', limit_he='Other role', role_links=[dict(href='other')])
        citation = dict(stage='e', sha='annex', url='b', page=9, label='Later evidence')
        binding = dict(id='old', source_sha='annex', mention='E', name_he='East', limit_he='Approximate',
                       orientation_only=True, symbol='community', also=[citation], replaces='obsolete')
        self.review.update(locations=[binding], map_note='Two dates')
        self.review['groups'][0]['source'] = self.review['source']

        def resolve():
            self.path.write_text(json.dumps(self.catalogue))
            edition = dict(city=self.city, records={'one':[dict(id='obsolete')], 'two':[feature]},
                           decisions={'one':{}}, atlas={})
            place_connections.apply_reviewed_locations(self.db, edition)
            return edition

        edition = resolve()
        site, = edition['records']['one']
        self.assertEqual((site['name_he'], site['limit_he'], site['mention_id']), ('East','Approximate','E'))
        self.assertEqual([s['href'] for s in site['role_links']], ['a#page=4', 'b#page=9'])
        self.assertEqual(feature['limit_he'], 'Other role')
        self.assertTrue(site['orientation_only'])
        self.assertEqual(edition['atlas']['record_symbols']['one']['old'], 'community')
        for item, field, change in [(binding, 'source_sha', 'vote'), (citation, 'sha', 'vote'),
                                    (self.review['source'], 'pages', [12]), (citation, 'stage', 's4')]:
            with self.subTest(field=field, change=change):
                original, item[field] = item[field], change
                self.assertEqual(resolve()['records']['one'], [dict(id='obsolete')])
                item[field] = original

    def test_external_text_reference_does_not_require_a_map_source(self):
        self.review['groups'][0]['source']['also'] = [dict(sha='external', url='external-note')]
        self.assertEqual(self.collect()['record_info']['one']['review_state'], 'reviewed')

    def test_revision_change(self):
        self.review['source']['pages'] = [3]
        self.assertEqual(self.collect()['record_info']['one']['review_state'], 'source_changed')
        self.review['source']['pages'] = [4]
        self.db.execute("UPDATE milestones SET sha='vote' WHERE id='e'")
        self.assertTrue(self.collect()['records']['one'][0]['fallback'])

    def test_no_catalogue_and_wrong_city(self):
        self.assertNotIn('record_info', self.collect('municipality-elsewhere'))
        self.catalogue['city'] = 'municipality-elsewhere'
        with self.assertRaises(ValueError):
            self.collect()


if __name__ == '__main__':
    unittest.main()
