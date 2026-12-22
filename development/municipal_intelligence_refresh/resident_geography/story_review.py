"""Offline review of ready resident items. The builder never starts inference.

Run with python -m municipal_intelligence_refresh.resident_geography.story_review
from development. EDITION contains the packed timeline, geography and presentation.

  EDITION --pending
  EDITION initial.jsonl question:ID stage:ID --blind input.json --pilot pilot.sqlite3
  EDITION result.json --reconcile initial.jsonl independent.json [adjudication.json]

Give only input.json and original evidence to the independent reviewer. Reviews
contain items with id, focus, context, reason, sources (sha256 and pages or
feature), uncertainty and unable_to_judge. Adjudicate only disputed IDs.
Merge accepted bindings.reviews into local_sources/<city>/map-stories.json.
Only the compact bindings belong in the website. Keep the audit files offline.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from urllib.request import Request, urlopen
from zipfile import ZipFile

from .map_stories import StoryIndex, compose, fingerprint

MODEL = 'dicta-il/DictaLM-3.0-24B-Thinking:bf16'
DIGEST = '85c94217b2a560a487dc8359346d843c77287afee39b4689eb76d20d7a4aa7cf'
OPTIONS = {'temperature': 0, 'num_ctx': 8192, 'num_predict': 1100, 'seed': 42}
RULES = """בחר את המקומות למפה שמסבירה את הפריט הנתון לתושב. הקלט הוא חומר לעיון בלבד.
בחר ב-focus רק את האתרים שממלאים תפקיד ישיר בהסבר, לפי הטקסט וייעוד המקום.
כלול את כל האתרים שמושווים במפורש. השמט אזכורים צדדיים ורכיבים אחרים בתקציב או בתוכנית.
העדף את השטח המסוים על פני תחום כללי. נקודת מוסד משמשת להתמצאות במוסד בלבד.
הבדל בין התכנון העדכני לאזכור היסטורי. אין להסיק שבוצעו עבודות, שיש שירות פעיל,
שידועה כניסה או שנקודת ייחוס היסטורית היא היעד. כשאין בסיס למקום מסוים החזר רשימה ריקה.
אפשר לבחור ב-context מספר אחד של גבול תוכנית שמקיף את האתרים ומסייע להתמצאות,
רק אם הוא חלק מהעניין המתואר. אחרת החזר 0. אסור לחזור על אתר או להוסיף מספר שאינו ברשימה.
ב-basis תן משפט קצר בעברית על העובדות המצדיקות את הבחירה ומגבלותיה."""


def local(port, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(f'http://127.0.0.1:{port}/api/{path}', data,
                         {'Content-Type': 'application/json'}), timeout=240) as response:
        return json.load(response)


def propose(packet, port):
    names = list(packet['candidates'])
    if not names or len(names) > 24:
        raise ValueError('No candidates or too many for a single review')
    choices = [dict(index=i, name=c['name'], limit=c['limit'], shape=c['shape'])
               for i, c in enumerate(packet['candidates'].values(), 1)]
    content = json.dumps(dict(title=packet['title'], text=packet['text'], places=choices), ensure_ascii=False)
    if len(content) > 6200:
        raise ValueError('Review item too long')
    schema = {'type': 'object', 'properties': {
        'focus': {'type': 'array', 'items': {'type': 'integer', 'enum': list(range(1, len(names)+1))},
                  'maxItems': min(8, len(names))},
        'context': {'type': 'integer', 'enum': list(range(len(names)+1))},
        'basis': {'type': 'string'}}, 'required': ['focus', 'context', 'basis'], 'additionalProperties': False}
    result = local(port, 'chat', {'model': MODEL, 'stream': False, 'options': OPTIONS, 'format': schema,
                                  'think': False, 'keep_alive': '2m',
                                  'messages': [{'role': 'system', 'content': RULES},
                                               {'role': 'user', 'content': content}]})
    if result.get('done_reason') != 'stop' or not result.get('done'):
        raise ValueError('Incomplete generation')
    answer = json.loads(result['message']['content'])
    ids = answer['focus'] + ([answer['context']] if answer['context'] else [])
    if (any(type(i) != int or not 1 <= i <= len(names) for i in ids) or not answer['basis'].strip()
            or len(set(ids)) != len(ids) or answer['context'] and not answer['focus']):
        raise ValueError('Invalid selection or missing justification')
    return {'focus': [names[i-1] for i in answer['focus']],
            'context': names[answer['context']-1] if answer['context'] else None, 'basis': answer['basis']}


def blind_input(packets, pilot, edition):
    """Resolve the originals by digest. Omit model choices, suggestions and their order."""
    jobs, sources = [], {}
    for packet in packets:
        pages = {}
        for s in packet['sources']:
            pages.setdefault(s['sha'], set()).update(s['pages'])
        available = {k: dict(type=p['shape'], source=p['digest'])
                     for k, p in sorted(packet['candidates'].items())}
        jobs.append(dict(id=packet['key'], title=packet['title'], text=packet['text'],
                         pages={k: sorted(v) for k, v in pages.items()}, available=available))
        sources.update(dict.fromkeys([*pages, *(p['source'] for p in available.values())]))
    with closing(sqlite3.connect(pilot.resolve().as_uri() + '?mode=ro', uri=True)) as db, \
            ZipFile(edition / 'official-sources.zip') as archive:
        for digest in sources:
            if not digest:
                raise ValueError('Missing source digest in review packet')
            row = db.execute('select path from sources where sha=?', (digest,)).fetchone()
            if row and Path(row[0]).is_file() and sha256(Path(row[0]).read_bytes()).hexdigest() == digest:
                sources[digest] = str(Path(row[0]).resolve())
                continue
            member = next((n for n in archive.namelist() if n.startswith('doc-' + digest[:20] + '.')), None)
            if not member or sha256(archive.read(member)).hexdigest() != digest:
                raise ValueError('Original source unavailable or changed: ' + digest)
            sources[digest] = str(edition.resolve() / 'official-sources.zip') + '!' + member
    return dict(sources=sources, items=jobs)


def supported(packet, verdict):
    """Require references to this document and the provider data for every drawn site."""
    if verdict.get('revision', packet['revision']) != packet['revision']:
        return False
    hashes = {s.get('sha256') if isinstance(s, dict) else s[:64] for s in verdict.get('sources', [])}
    ids = [*verdict['focus'], *([verdict['context']] if verdict['context'] else [])]
    return (any(s['sha'] in hashes for s in packet['sources'])
            and len(set(ids)) == len(ids) and all(s in packet['candidates']
            and packet['candidates'][s]['digest'] in hashes - {None} for s in ids))


def reconcile(index, proposals, independent, adjudication):
    """Join only the same evidence. Pending, changed or disputed choices do not get bindings."""
    def indexed(items, field='id'):
        rows = {v[field]: v for v in items}
        if len(rows) != len(items):
            raise ValueError('Duplicate map review item')
        return rows

    def same(a, b):
        return sorted(a['focus']) == sorted(b['focus']) and a['context'] == b['context']

    initial = indexed(proposals, 'key')
    checked = indexed(independent['items'])
    rulings = indexed(adjudication['items'])
    if (checked.keys() | rulings.keys()) - initial.keys():
        raise ValueError('Unknown map review item')
    results, bindings = {}, {}
    for key, row in initial.items():
        packet = index.packet(key)
        first, second, ruling = row.get('initial'), checked.get(key), rulings.get(key)
        item = results[key] = dict(revision=row['revision'], initial=first, independent=second,
                                   adjudication=ruling, final=None, result='validation_incomplete')
        if packet['revision'] != row['revision'] or row['city'] != index.city:
            item['reason'] = 'Different revision or municipality'
            continue
        if not first or not first.get('basis') or not second or not second.get('reason') or not second.get('sources'):
            item['reason'] = row.get('failure') or 'Missing proposal or independent evidence'
            continue
        if not second.get('unable_to_judge') and not supported(packet, second):
            item['reason'] = 'Independent evidence does not cover this item and selection'
            continue
        disputed = second.get('unable_to_judge') or not same(first, second)
        if ruling and not disputed:
            raise ValueError('Unexpected adjudication for an agreed selection')
        final = ruling if disputed else second
        if not final or not final.get('reason') or not final.get('sources'):
            item['reason'] = 'Dispute requires source adjudication'
            continue
        item.update(reason=final['reason'], uncertainty=final.get('uncertainty'), sources=final['sources'])
        if final['unable_to_judge']:
            item['result'] = 'unable_to_judge'
            continue
        if not supported(packet, final):
            item['reason'] = 'Adjudication does not cover this item and selection'
            continue
        selection = dict(focus=final['focus'], context=final['context'])
        result = 'confirmed' if same(first, final) else 'corrected'
        binding = dict(selection, result=result, revision=packet['revision'], independent=fingerprint(second))
        if ruling:
            binding['adjudication'] = fingerprint(ruling)
        binding['selection_digest'] = index.selection_digest(binding)
        if index.reviewed(key, binding)['mode'] == 'needs_review':
            item['reason'] = 'Reviewed choice cannot be resolved against this atlas'
            continue
        item.update(result=result, final=selection)
        bindings[key] = binding
    return results, dict(city=index.city, reviews=bindings)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('edition', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    parser.add_argument('keys', nargs='*', help='question:<id> or stage:<id>')
    parser.add_argument('--pending', action='store_true', help='list ambiguous objects without starting inference')
    parser.add_argument('--blind', type=Path, help='write verified review input without model proposals')
    parser.add_argument('--pilot', type=Path, help='read-only source registry used with --blind')
    parser.add_argument('--reconcile', type=Path, nargs='+', help='initial, independent and optional ruling files')
    parser.add_argument('--port', default=11434, type=int)
    args = parser.parse_args()
    def read(name):
        return json.loads((args.edition / (name + '.json')).read_bytes())
    def write(path, data):
        with path.open('x') as f:
            print(json.dumps(data, ensure_ascii=False, indent=2), file=f)
    geo, timeline = read('geography'), read('timeline')
    versions = read('packing-parity')['approved_citation_versions']
    if args.pending:
        stories = compose(geo, timeline, read('presentation'), versions)
        for key, story in stories.items():
            if story['mode'] == 'needs_review':
                print(key)
        return
    if not args.output or args.output.exists():
        parser.error('Choose an unused output path')
    index = StoryIndex(geo, timeline, versions)
    if args.reconcile:
        if len(args.reconcile) not in (2, 3) or args.keys or args.blind:
            parser.error('Supply initial.jsonl, independent.json and optionally adjudication.json')
        first, second, *rulings = args.reconcile
        rows = list(map(json.loads, first.read_text().splitlines()))
        independent = json.loads(second.read_bytes())
        adjudication = json.loads(rulings[0].read_bytes()) if rulings else {'items': []}
        results, bindings = reconcile(index, rows, independent, adjudication)
        methods = {name: {k: data.get(k) for k in ('method', 'visibility')} for name, data in
                   [('independent', independent), ('adjudication', adjudication)]}
        write(args.output, dict(items=results, bindings=bindings, methods=methods, human_review=False))
        return
    if not args.keys or bool(args.blind) != bool(args.pilot):
        parser.error('Provide explicit keys and pair --blind with --pilot')
    packets = [index.packet(k) for k in dict.fromkeys(args.keys)]
    if args.blind:
        write(args.blind, blind_input(packets, args.pilot, args.edition))
    if not any(m['name'] == MODEL and m['digest'] == DIGEST for m in local(args.port, 'tags')['models']):
        raise SystemExit('Required Hebrew model missing or changed')
    with args.output.open('x') as f:
        for packet in packets:
            key = packet['key']
            row = {k: packet[k] for k in ('key', 'city', 'revision')}
            row.update(status='validation_not_run', model=MODEL, digest=DIGEST,
                       options=OPTIONS, started=datetime.now(timezone.utc).isoformat())
            try:
                row['initial'] = propose(packet, args.port)
            except (ValueError, IndexError, KeyError, OSError, TypeError) as exc:
                row['failure'] = str(exc)
            print(json.dumps(row, ensure_ascii=False), file=f, flush=True)
            print(key, row.get('failure', 'provisional'), flush=True)


if __name__ == '__main__':
    main()
