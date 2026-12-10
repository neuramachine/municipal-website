"""Install the reviewed public-money edition with the shared story publisher."""

import hashlib
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('reviewed_stories', HERE.parent / 'community/publish.py')
stories = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stories)


def apply(db):
    # Reused readings are bound to the original reviewed edition, including any adjudication.
    # Restore must fail if its receipt or recorded result has changed.
    validation = stories.shared.load(stories.shared.REVIEW / 'public-money-validation.json')
    for item in validation['items'].values():
        if 'reused' not in item:
            continue
        prior = item['reused']
        row = db.execute('SELECT sha256,payload_json FROM research_results WHERE name=?', (prior['file'],)).fetchone()
        if not row or row[0] != prior['sha256'] or hashlib.sha256(row[1].encode()).hexdigest() != row[0]:
            raise ValueError('Changed earlier review: ' + prior['file'])
        original = json.loads(row[1])[prior['group']][prior['id']]
        if original.get('status', original.get('result')) != item['result'] or original['final'] != item['final']:
            raise ValueError('Earlier source judgment differs: ' + prior['id'])
    stories.apply(db, HERE, 'public-money-validation.json')
