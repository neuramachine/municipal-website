"""Build the Reader's public, reviewed subset from the shared statistics view.

Run with the collection runtime: export_reader.py PATH/TO/national-statistics.js
Use --check to compare existing bytes. An edition change requires editorial review.
"""
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from ingest import DB, REVIEW, require


def render(db):
    raw = REVIEW.read_bytes()
    review = json.loads(raw)
    digest = sha256(raw).hexdigest()
    code = review['authority_code']
    by_hash = {info['sha256']: key for key, info in review['sources'].items()}
    db.row_factory = sqlite3.Row
    sources, series, checks = {}, {}, {}
    for row in db.execute("""SELECT * FROM municipal_statistics
            WHERE review_sha256=? AND (authority_code=? OR geography='national')
            ORDER BY metric,period,geography""", (digest, code)):
        key = row['review_item']
        item = review['items'][key]
        require(row['value'] is not None, f'Missing value for {key}')
        require(all(row[k] == v for k,v in item['final'].items()), f'Unexpected definition {key}')
        source = by_hash[row['sha256']]
        require(source == item['source'] and row['original_url'] == review['sources'][source]['url'],
                f'Unexpected source for {key}')
        sources[source] = dict(title=row['title'],url=row['original_url'],sha256=row['sha256'])
        metric = series.setdefault(row['metric'], {})
        period = row['period']
        if row['geography'] == 'authority':
            require(period not in metric, f'Duplicate reading {key}')
            metric[period] = dict(local=row['value'],unit=row['unit'],source=source,cell=row['source_locator'])
        else:
            metric[period].update(national=row['value'],nationalCell=row['source_locator'])
        checks.setdefault(key, []).append(row['value'])
    require(checks == {key: item['check_values'] for key,item in review['items'].items()},
            'Incomplete or changed edition')
    # Keep published migration totals and components comparable in the Reader.
    for period, record in series.get('net_internal', {}).items():
        match = db.execute("""SELECT difference FROM municipal_statistics_migration_check
            WHERE sha256=? AND authority_code=? AND period=?""",
            (sources[record['source']]['sha256'],code,period)).fetchone()
        require(match and match[0] == 0, f'Unreconciled migration figures in {period}')

    def lines(data):
        return ',\n'.join('    '+json.dumps(k)+': '+json.dumps(v,ensure_ascii=False,allow_nan=False)
                           for k,v in sorted(data.items()))
    return f"""// Generated from municipal_statistics by national_statistics/export_reader.py.
// Review SHA-256 {digest}. Keep each edition with its reviewed answers.
export const statistics={{
  authorityCode:{code},
  sources:{{
{lines(sources)}
  }},
  series:{{
{lines(series)}
  }}
}};
"""


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--check',action='store_true')
    args = parser.parse_args()
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)) as db:
        data = render(db).encode()
    if args.check:
        require(data == args.output.read_bytes(), 'Reader differs from the reviewed database edition')
    else:
        args.output.write_bytes(data)
    print(args.output, len(data), 'bytes', sha256(data).hexdigest())
