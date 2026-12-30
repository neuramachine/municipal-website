"""Use source-reviewed authority scope before selecting new acquisition work.

The population review and user rules live separately from document content.
Unresolved category/source cases remain pending; they are never guessed from
an authority's name or website language. Existing archive files are retained.
"""
import json
import sqlite3
import collect_2020 as k


def require_collection(city):
    policy = json.loads((k.ROOT / 'metadata/population-scope.json').read_text())
    assert k.digest(policy['review_path']) == policy['review_sha256']
    db = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
    try:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            'SELECT * FROM municipal_collection_scope WHERE municipality=?',
            (city,)).fetchall()
    finally:
        db.close()
    if len(rows) != 1:
        raise ValueError('Authority scope binding is missing or ambiguous: ' + city)
    row = dict(rows[0])
    assert row['review_sha256'] == policy['review_sha256']
    if row['collection_decision'] != 'collect':
        raise ValueError('Authority is not admitted for new collection: ' + city
                         + ' (' + row['collection_decision'] + ')')
    return {key: row[key] for key in ('authority_code', 'municipality',
            'population_total', 'population_period', 'collection_decision',
            'review_path', 'review_sha256')}
