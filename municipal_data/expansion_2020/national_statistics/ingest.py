"""Import a classified national edition with the collection runtime, never the Reader snapshot.

Run ../.runtime/bin/python ingest.py for a preflight, --apply to add the reviewed
edition, and --verify for a full readback. New editions require a new source and
field review. Use municipal_statistics for values and source locations. Before
interpreting a migration balance together with its components, check the matching
municipal_statistics_migration_check row. Only difference=0 confirms the identity.
NULL means at least one figure is unavailable. Keep the published values intact.
"""
from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
import sys

from bs4 import BeautifulSoup
from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1]
sys.path.insert(0, str(DATA / 'tools'))
from collect_2020 import DB, task_lock

REVIEW = HERE / 'review.json'
ORIGINALS = DATA / 'sources' / 'shared-national' / 'originals'
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS municipal_statistics_sources(
        sha256 TEXT PRIMARY KEY, publisher TEXT NOT NULL, document_type TEXT NOT NULL,
        title TEXT NOT NULL, edition TEXT NOT NULL, original_url TEXT NOT NULL, retrieved_on TEXT NOT NULL,
        source_path TEXT NOT NULL, review_path TEXT NOT NULL, review_sha256 TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS municipal_statistics_fields(
        field_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES municipal_statistics_sources,
        review_item TEXT NOT NULL, topic TEXT NOT NULL, metric TEXT NOT NULL, unit TEXT NOT NULL,
        period TEXT NOT NULL, definition TEXT NOT NULL, UNIQUE(sha256,review_item))""",
    """CREATE TABLE IF NOT EXISTS municipal_statistics_values(
        field_id TEXT NOT NULL REFERENCES municipal_statistics_fields,
        authority_code INTEGER REFERENCES municipal_collection_scope,
        publisher_code INTEGER, publisher_name TEXT NOT NULL, source_locator TEXT NOT NULL,
        raw_value TEXT NOT NULL, value REAL,
        PRIMARY KEY(field_id,source_locator))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS municipal_statistics_area
        ON municipal_statistics_values(ifnull(authority_code,-1),field_id)""",
    """CREATE VIEW IF NOT EXISTS municipal_statistics AS
        SELECT v.authority_code, a.municipality,
               CASE WHEN v.authority_code IS NULL THEN 'national' ELSE 'authority' END AS geography,
               f.topic, f.metric, f.period, f.unit, v.value, v.raw_value,
               v.publisher_code, v.publisher_name, f.definition, v.source_locator,
               s.publisher, s.title, s.edition, s.original_url, s.sha256, s.source_path,
               s.document_type, s.retrieved_on, s.review_path, s.review_sha256, f.review_item
        FROM municipal_statistics_values v JOIN municipal_statistics_fields f USING(field_id)
        JOIN municipal_statistics_sources s USING(sha256)
        LEFT JOIN municipal_authority_catalog a USING(authority_code)""",
    """CREATE VIEW IF NOT EXISTS municipal_statistics_migration_check AS
        WITH annual AS (
            SELECT sha256, authority_code, municipality, period,
                   MAX(value) FILTER (WHERE metric='net_internal') AS published,
                   MAX(value) FILTER (WHERE metric='arrivals') AS arrivals,
                   MAX(value) FILTER (WHERE metric='departures') AS departures
              FROM municipal_statistics WHERE metric IN ('net_internal','arrivals','departures')
              GROUP BY sha256, authority_code, municipality, period
        )
        SELECT *, arrivals - departures AS calculated,
               published - (arrivals - departures) AS difference
          FROM annual"""
]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def registry(db):
    rows = db.execute("""SELECT registry_name_he,authority_code,collection_decision
        FROM municipal_authority_catalog JOIN municipal_collection_scope USING(authority_code)""")
    names = {}
    for name, code, decision in rows:
        require(name not in names, f'Ambiguous official name {name}')
        names[name] = (code, decision)
    return names


def numeric(raw):
    # Preserve publisher symbols exactly, without turning suppression, a dash,
    # an unpublished cell or a missing period into a measured zero.
    if raw is None or raw in ('-', '..', '. .'):
        return None
    require(type(raw) in (int,float) and math.isfinite(raw), f'Unexpected value {raw!r}')
    return raw


def workbook_rows(file, items, names):
    book = load_workbook(file, read_only=True, data_only=True)
    try:
        sheets = {}
        for key in items:
            period, col = key.split(':')
            sheets.setdefault(period, {})[col] = key
        for period, columns in sheets.items():
            survey = period.startswith('W')
            sheet = book[period[1:]] if survey else book.worksheets[1]
            for n, row in enumerate(sheet.values, 1):
                if survey:
                    if n < 14 or (n > 14 and row[6] not in names):
                        continue
                    name, original_code = row[6], None
                    if n == 14:
                        require(row[0] == 'TOTAL', 'Missing national total')
                        code = None
                    else:
                        code, decision = names[name]  # exact, unique Hebrew name only
                        if decision != 'collect':
                            continue
                else:
                    if n < 10 or row[1] is None:
                        continue
                    name, original_code = row[:2]
                    code, decision = names[name]
                    # CBS 2024 notes, row 4. Old regional codes overlap city codes.
                    expected = original_code + (5500 if int(period) < 2024 and row[3] == 'מועצה אזורית' else 0)
                    require(code == expected, f'Authority mismatch at {period} row {n}')
                    if decision != 'collect':
                        continue
                for col, key in columns.items():
                    raw = row[column_index_from_string(col)-1]
                    yield key, code, original_code, name, f'{sheet.title}!{col}{n}', raw
    finally:
        book.close()


def profile_rows(file, items, names, local):
    doc = BeautifulSoup(file.read_bytes(), 'html.parser', from_encoding='utf-8')
    tables = doc.select('table.tbl')
    for key in items:
        table, row, col = map(int, key.split(':')[1:])
        rows = tables[table-1].select('tr')
        cells = rows[row-1].select('td,th')
        headers = [tag.get_text(strip=True) for tag in rows[0 if table == 4 else 1].select('th,td')]
        require(local in headers and 'ארצי' in headers, f'Unverified geography in {key}')
        for i, (name, code) in enumerate(((local, names[local][0]), ('ארצי', None))):
            text = cells[col+i-1].get_text(strip=True)
            number = float(text.replace(',', '').rstrip('%'))
            yield key, code, code, name, f'table.tbl {table}, row {row}, col {col+i}', number, text


def bulletin_rows(items, names, local):
    # The checked readings of the printed table are the transcription. No OCR.
    for key, item in items.items():
        year = item['final']['period']
        for label, code, value in zip((local, 'סך הכל ארצי'), (names[local][0], None),
                                      item['check_values'], strict=True):
            yield key, code, None, label, f'p.7, table A, {label}, {year}', value


def prepare(names):
    raw = REVIEW.read_bytes()
    review = json.loads(raw)
    proof = sha256(raw).hexdigest()
    local = review['local_name']
    require(names[local] == (review['authority_code'], 'collect'), 'Local authority not eligible')
    result = []
    for source, info in review['sources'].items():
        file = ORIGINALS / info['file']
        digest = sha256(file.read_bytes()).hexdigest()
        require(info['result'] in ('confirmed','corrected') and info['independent']
                and digest == info['sha256'] == info['initial']['sha256'],
                f'Unreviewed or changed source {file}')
        fields, observations = [], []
        source_row = (digest, info['final']['publisher'], info['final']['kind'], info['title'],
                      info['edition'], info['url'], info['retrieved_on'], str(file), str(REVIEW), proof)
        items = {k:v for k,v in review['items'].items() if v['source'] == source}
        require(items, f'No reviewed columns for {source}')
        for key, item in items.items():
            require(item['result'] in ('confirmed','corrected') and item['independent']
                    and item['independent']['check_values'] == item['check_values'], key)
            spec = item['final']
            fields.append((digest+'/'+key, digest, key, spec['topic'], spec['metric'],
                           spec['unit'], spec['period'], item['reason']))
        if file.suffix == '.xlsx':
            rows = workbook_rows(file, items, names)
        elif file.suffix == '.html':
            rows = profile_rows(file, items, names, local)
        else:
            require(file.suffix == '.pdf', 'Unknown source type')
            rows = bulletin_rows(items, names, local)
        checks = {}
        for key, code, original_code, name, locator, raw_value, *original in rows:
            value = numeric(raw_value)
            unit = items[key]['final']['unit']
            if value is not None:
                require(unit != 'percent' or 0 <= value <= 100, locator)
                require(value >= 0 or items[key]['final']['metric'] == 'net_internal', locator)
            checks[key,code] = value
            observations.append((digest+'/'+key, code, original_code, name, locator,
                                 original[0] if original else ('' if raw_value is None else str(raw_value)), value))
        require(len(checks) == len(observations), 'Duplicate authority or country row')
        for key, item in items.items():
            codes = (names[local][0], None) if len(item['check_values']) == 2 else (names[local][0],)
            for code, expected in zip(codes, item['check_values'], strict=True):
                require(math.isclose(checks[key,code],expected,rel_tol=1e-10), f'Source check failed {key}')
        if file.suffix == '.xlsx':
            # The first annual workbook and first waste survey both predate
            # separate reporting for the additional council. Check each sheet.
            for key in items:
                expected = review['coverage'][key.split(':')[0]]
                require(sum(k == key and code is not None for k, code in checks) == expected,
                        f'Unexpected geographic coverage in {key}')
        print(source, len(fields), 'fields,', len(observations), 'cells,',
              len({r[1] for r in observations if r[1] is not None}), 'authorities,',
              Counter(r[-2] for r in observations if r[-1] is None), 'unmeasured')
        result.append((source_row,fields,observations))
    require(sum(len(f) for _,f,_ in result) == len(review['items']), 'Unlinked field')
    return result


def verify(db, batches):
    for source, fields, observations in batches:
        sha = (source[0],)
        require(db.execute('SELECT * FROM municipal_statistics_sources WHERE sha256=?',sha).fetchone()
                == source, 'Source or evidence mismatch')
        require(set(db.execute('SELECT * FROM municipal_statistics_fields WHERE sha256=?',sha))
                == set(fields), 'Classification mismatch')
        actual = db.execute("""SELECT v.* FROM municipal_statistics_values v
                JOIN municipal_statistics_fields f USING(field_id) WHERE f.sha256=?""",sha)
        require(set(actual) == set(observations), 'Observation readback differs from source')
    for table in ('municipal_statistics_fields','municipal_statistics_values'):
        require(not db.execute(f'PRAGMA foreign_key_check({table})').fetchone(), table)


def apply(db, names, batches):
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('BEGIN IMMEDIATE')
    require(registry(db) == names, 'Authority registry changed')
    for statement in SCHEMA:
        db.execute(statement)
    for source, fields, observations in batches:
        if db.execute('SELECT 1 FROM municipal_statistics_sources WHERE sha256=?',(source[0],)).fetchone():
            continue  # verify existing rows below, never overwrite on a rerun
        db.execute('INSERT INTO municipal_statistics_sources VALUES(?,?,?,?,?,?,?,?,?,?)',source)
        db.executemany('INSERT INTO municipal_statistics_fields VALUES(?,?,?,?,?,?,?,?)', fields)
        db.executemany('INSERT INTO municipal_statistics_values VALUES(?,?,?,?,?,?,?)', observations)
    verify(db, batches)


def main():
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply',action='store_true')
    mode.add_argument('--verify',action='store_true')
    args = parser.parse_args()
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)) as db:
        names = registry(db)
    batches = prepare(names)
    if args.apply:
        with task_lock(), closing(sqlite3.connect(DB.as_uri()+'?mode=rw',uri=True)) as db, db:
            apply(db,names,batches)
    if args.apply or args.verify:
        with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)) as db:
            verify(db, batches)
        print('Full source readback passed')


if __name__ == '__main__':
    main()
