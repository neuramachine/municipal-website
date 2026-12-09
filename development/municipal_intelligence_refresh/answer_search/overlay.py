"""Admit reviewed answer improvements without changing ordinary site data."""
import copy
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from municipal_assets import registered_asset

ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(Path(path).read_text())


@lru_cache(maxsize=256)
def fingerprint(path, modified_ns, size):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def admitted():
    path = ROOT / 'data/admitted.json'
    if not path.exists():
        return None
    value = read(path)
    for name, expected in value['input_hashes'].items():
        source = registered_asset(name)
        stat = source.stat()
        if fingerprint(source, stat.st_mtime_ns, stat.st_size) != expected:
            raise ValueError('Reviewed search-answer input changed')
    if value['items'] != read(ROOT / 'review/answer-final.json')['items']:
        raise ValueError('Search answers differ from their source review')
    return value


def registry():
    value = admitted()
    return value['sources'] if value else {}


def apply(out, guidance):
    value = admitted()
    if value is None:
        return out
    positions = {(q['guidance_id'], q['question_he']): i for i, q in enumerate(out['questions'])}
    improvements = {item['question_id']: item for item in value['items']}
    for searched in value['searches']:
        # Evidence identity is checked for unsuccessful searches too: a receipt
        # for an old decision must not silently follow a revised decision.
        if not all(guidance['bindings'].get(rid) == binding for rid, binding in searched['bindings'].items()):
            continue
        update = improvements.get(searched['id'])
        if update:
            answer = copy.deepcopy(update['answer'])
            answer['review_ref'] = str(ROOT / 'review/answer-final.json')
            out['answers'][answer['id']] = answer
        for placement in searched['placements']:
            key = (placement['guidance_id'], searched['question_he'])
            index = positions.get(key)
            if index is None:
                entry = {'id': placement['guidance_id'] + ':' + searched['id'],
                         'guidance_id': placement['guidance_id'], 'kind': placement['kind'],
                         'municipality_id': searched['municipality_id'], 'record_ids': searched['record_ids'],
                         'question_he': searched['question_he'], 'answer_id': None,
                         'bindings': searched['bindings'], 'active_modes': ['research']}
                positions[key] = len(out['questions']); out['questions'].append(entry)
            else:
                entry = out['questions'][index]
            if update:
                entry['answer_id'] = update['answer']['id']
                entry['bindings'] = searched['bindings']
            entry['research_search'] = copy.deepcopy(searched['search'])
            # These are retrieval facts, not a new unsupported answer label.
            entry['local_search'] = copy.deepcopy(searched['local_search'])
    out['as_of'] = value['as_of']
    out['version'] += '-brave-answer-search-1'
    out['search_refresh'] = value['summary']
    return out
