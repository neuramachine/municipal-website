"""Project independently reviewed archive answers into research mode only."""
import copy
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from municipal_assets import registered_asset

ROOT = Path(__file__).resolve().parent


@lru_cache(maxsize=256)
def fingerprint(path, modified_ns, size):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bundles():
    index = ROOT / 'question_bundles.json'
    if not index.exists():
        return []
    out = []
    for path in json.loads(index.read_text())['paths']:
        value = json.loads(registered_asset(path).read_text())
        for name, expected in value['input_hashes'].items():
            source = registered_asset(name)
            stat = source.stat()
            if fingerprint(source, stat.st_mtime_ns, stat.st_size) != expected:
                raise ValueError('Archive answer evidence changed')
        approved = json.loads(registered_asset(value['reviewed_payload_path']).read_text())
        if value['items'] != approved['questions']:
            raise ValueError('Archive answers differ from their source review')
        out.append(value)
    return out


def registry():
    out = {}
    raw_sources = {}
    for value in bundles():
        approved = json.loads(registered_asset(value['reviewed_payload_path']).read_text())
        records = approved.get('new_records', []) + approved.get('reference_records', [])
        for sid, source in value['sources'].items():
            if sid in raw_sources and raw_sources[sid] != source:
                raise ValueError('Conflicting archive source identity')
            raw_sources[sid] = source
            public = copy.deepcopy(source)
            dated = [r for r in records if r.get('source_id') == sid and r.get('date')]
            dates = {r['date'] for r in dated}
            if len(dates) == 1 and all(r.get('date_role') in {'meeting_date', 'recorded_meeting_date'} for r in dated):
                public.setdefault('date', next(iter(dates)))
                public.setdefault('date_label_he', 'תאריך הישיבה')
            out[sid] = public
    return out


def apply(out, guidance):
    known = {(q['guidance_id'], q['question_he']) for q in out['questions']}
    for value in bundles():
        for item in value['items']:
            if not all(guidance['bindings'].get(rid) == binding for rid, binding in item['bindings'].items()):
                continue
            answer = copy.deepcopy(item['answer'])
            # The review contract calls unresolved answers "open"; the existing
            # reader calls that same state "unknown". Preserve the saved review
            # while exposing its explanation through the reader's semantic API.
            if answer.get('answerability') == 'open':
                answer['answerability'] = 'unknown'
            answer['review_ref'] = value['reviewed_payload_path']
            if answer['id'] in out['answers']:
                raise ValueError('Duplicate archive answer identity')
            out['answers'][answer['id']] = answer
            targets = [('stories', guidance['stories'].get(item['story_id']))]
            targets += [('records', guidance['records'].get(rid)) for rid in item['record_ids']]
            for kind, target in targets:
                if not target or item['question_he'] not in target['questions_he']:
                    continue
                key = (target['id'], item['question_he'])
                if key in known:
                    raise ValueError('Duplicate archive question placement')
                known.add(key)
                entry = {
                    'id': target['id'] + ':' + answer['id'], 'guidance_id': target['id'],
                    'kind': kind, 'municipality_id': item['municipality_id'],
                    'record_ids': item['record_ids'], 'question_he': item['question_he'],
                    'answer_id': answer['id'], 'bindings': item['bindings'],
                    'active_modes': ['research'], 'evidence_selection': 'question_created_from_reviewed_source',
                }
                if item.get('research_search'):
                    entry['research_search'] = copy.deepcopy(item['research_search'])
                out['questions'].append(entry)
    return out
