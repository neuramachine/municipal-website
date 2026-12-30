"""Run with the collection runtime. All writes go to an in-memory database."""
from contextlib import closing
import sqlite3
import unittest

import ingest


class Edition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with closing(sqlite3.connect(ingest.DB.as_uri()+'?mode=ro',uri=True)) as source:
            cls.names = ingest.registry(source)
        cls.batches = ingest.prepare(cls.names)

    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
          CREATE TABLE municipal_authority_catalog(
            registry_name_he TEXT,authority_code INTEGER PRIMARY KEY,municipality TEXT);
          CREATE TABLE municipal_collection_scope(
            authority_code INTEGER PRIMARY KEY,collection_decision TEXT);
        """)
        with self.db:
            self.db.executemany('INSERT INTO municipal_authority_catalog VALUES(?,?,?)',
                                ((n,c,n) for n,(c,d) in self.names.items()))
            self.db.executemany('INSERT INTO municipal_collection_scope VALUES(?,?)',
                                self.names.values())

    def load(self):
        with self.db:
            ingest.apply(self.db, self.names, self.batches)

    def test_rerun_and_coverage(self):
        self.load()
        self.load()
        self.assertEqual(self.db.execute("""SELECT count(*),count(value),
            count(distinct authority_code),count(distinct metric)
            FROM municipal_statistics""").fetchone(), (13454,12460,224,28))
        self.assertFalse(self.db.execute("""SELECT 1 FROM municipal_statistics
            JOIN municipal_collection_scope USING(authority_code)
            WHERE collection_decision != 'collect'""").fetchone())
        self.assertEqual(self.db.execute("""SELECT count(value), count(*) FROM
            municipal_statistics WHERE authority_code=4100 OR geography='national'""").fetchone(), (94,94))
        self.assertEqual(self.db.execute("""SELECT authority_code FROM municipal_statistics
            WHERE publisher_code=31 AND period='2022' AND metric='arrivals'
            ORDER BY 1""").fetchall(), [(31,), (5531,)])
        self.assertTrue(self.db.execute("SELECT 1 FROM municipal_statistics WHERE value=0").fetchone())
        self.assertEqual(set(self.db.execute("""SELECT DISTINCT raw_value FROM
            municipal_statistics WHERE value IS NULL""")), {('..',), ('. .',), ('-',)})
        with self.assertRaises(ValueError):
            ingest.numeric('n/a')

    def test_totals_are_preserved_even_if_the_components_disagree(self):
        self.load()
        self.assertEqual(self.db.execute("""SELECT COUNT(*),SUM(difference=0),
            SUM(difference!=0),SUM(difference IS NULL)
            FROM municipal_statistics_migration_check""").fetchone(), (671,559,97,15))
        self.assertEqual(self.db.execute("""SELECT period,published,calculated
            FROM municipal_statistics_migration_check
            WHERE authority_code=4100 ORDER BY period""").fetchall(),
            [('2022',107,107), ('2023',29,29), ('2024',34,34)])

    def test_rollback(self):
        src, fields, rows = self.batches[-1]
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            ingest.apply(self.db, self.names, [*self.batches[:-1], (src,fields,rows+rows[:1])])
        self.assertFalse(self.db.execute("""SELECT 1 FROM sqlite_master
            WHERE name LIKE 'municipal_statistics%'""").fetchone())
        self.load()
        with self.db:
            self.db.execute("UPDATE municipal_statistics_values SET value=0 WHERE authority_code=4100")
        with self.assertRaisesRegex(ValueError, 'readback'):
            self.load()


if __name__ == '__main__':
    unittest.main()
