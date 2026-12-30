"""Local Reader compatibility modules for the backend's reviewed catalogue."""
from hashlib import sha256
import json
from pathlib import Path

MODULES = {
    'national-statistics': ('statistics',),
    'finance-cases': ('financeCases',),
    'duty-records': ('names', 'institutions', 'roleSources', 'roster', 'team', 'activity'),
    'city-questions': ('byCity',),
}


def section_assets(development=None):
    root = development or Path(__file__).resolve().parents[3]
    records = json.loads((root/'municipal_website/data/reader-sections.json').read_bytes())
    # The packaged reader still uses its original snapshot. Only reuse presentation
    # functions here. Never execute that snapshot's editorial data or calculations.
    questions = (root/'municipal_reader/site/progress-timeline/city-questions.js').read_text()
    marker = 'export function insightUrl('
    if questions.count(marker) != 1 or records.keys() != MODULES.keys():
        raise ValueError('Incompatible Reader presentation or catalogue')
    assets = {}
    for name, keys in MODULES.items():
        row = records[name]
        if set(keys) != row.keys():
            raise ValueError('Incomplete Reader catalogue for '+name)
        body = '// Backend Reader catalogue\n'
        for key in keys:
            value = json.dumps(row[key], ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            # Parse as JSON, including keys that have special object literal semantics.
            expr = 'JSON.parse('+json.dumps(value, ensure_ascii=False)+')'
            if key == 'institutions':
                expr = 'new Set('+expr+')'
            body += ('' if key == 'byCity' else 'export ')+f'const {key} = {expr};\n'
        if name == 'city-questions':
            body += questions[questions.index(marker):]
        content = body.encode()
        assets['/progress-timeline/'+name+'.js'] = (
            content, '"'+sha256(content).hexdigest()+'"', 'text/javascript; charset=utf-8')
    return assets
