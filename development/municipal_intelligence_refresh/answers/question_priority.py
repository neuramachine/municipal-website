"""Research-only answer projection, with exact review and document identity."""
import copy
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from municipal_assets import registered_asset
from municipal_intelligence_refresh.answer_search import overlay as search_answers
from municipal_intelligence_refresh.archive import questions as archive_answers

ROOT = Path(__file__).resolve().parent
SITE = ROOT.parents[1] / 'municipal_website'


def read(path):
    return json.loads(Path(path).read_text())


@lru_cache(maxsize=256)
def checked_hash(path, modified_ns, size):
    # Cache only an exact filesystem version, never an unversioned source ID.
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bundle():
    value = read(ROOT / 'data/admitted.json')
    for reference, expected in value['input_hashes'].items():
        path = registered_asset(reference)
        stat = path.stat()
        if checked_hash(path, stat.st_mtime_ns, stat.st_size) != expected:
            raise ValueError('Reviewed question input changed')
    final = read(ROOT / 'review/final.json')
    if value['items'] != final['items']:
        raise ValueError('Questions differ from the admitted source review')
    return value


def current(item, guidance):
    """A changed decision invalidates its additions without hiding old guidance."""
    return all(guidance['bindings'].get(rid) == expected
               for rid, expected in item['bindings'].items())


def guidance(base):
    out = copy.deepcopy(base)
    for item in bundle()['items']:
        if not current(item, base):
            continue
        targets = [out['stories'].get(item['story_id'])]
        targets += [out['records'].get(rid) for rid in item['record_ids']]
        for target in targets:
            if target and item['question_he'] not in target['questions_he']:
                target['questions_he'].insert(0, item['question_he'])
    return out


def answers(collection, base_guidance):
    out = read(SITE / 'site/question-answers.json')
    registry = read(ROOT / 'data/source_registry.json')
    registry.update(search_answers.registry())
    registry.update(archive_answers.registry())
    admitted = bundle()
    episodes = {e['id']: e for e in collection['episodes']}
    evidence = {e['id']: e for e in collection['evidence']}
    # Hash identity distinguishes the selected protocol from another protocol
    # of the same council. Finding a PDF online does not lower its source rank.
    out['document_identities'] = {}
    for rid, record in episodes.items():
        refs = [evidence[eid] for eid in record['evidence_ids'] if eid in evidence]
        out['document_identities'][rid] = {
            'date': record['date'], 'municipality_id': record['municipality_id'],
            'sha256': sorted({e['document_sha256'] for e in refs}),
            'hosts': sorted({(urlsplit(url).hostname or '').removeprefix('www.')
                             for e in refs for url in e.get('source_urls', [])}),
        }
    for sid, source in registry.items():
        public = {k: source[k] for k in ['id', 'url', 'title_he', 'municipality_id',
                    'authority', 'date', 'date_label_he', 'issued_date', 'page_label_he'] if k in source}
        public.update(sha256=source['sha256'],
                      publisher_host=(urlsplit(source.get('url', '')).hostname or '').removeprefix('www.'),
                      local_href='/research-answer-source/' + sid,
                      discovery_provider=source.get('discovery_provider'))
        out['sources'][sid] = public
    for item in admitted['items']:
        if not current(item, base_guidance):
            continue
        answer = {k: copy.deepcopy(item[k]) for k in ['id', 'municipality_id', 'answerability',
                  'basis', 'answer_he', 'parts', 'sources', 'missing_he', 'confidence',
                  'confidence_reason_he', 'validation_status']}
        answer['review_ref'] = str(ROOT / 'review/final.json')
        out['answers'][item['id']] = answer
        targets = [('stories', base_guidance['stories'].get(item['story_id']))]
        targets += [('records', base_guidance['records'].get(rid)) for rid in item['record_ids']]
        for kind, target in targets:
            if not target:
                continue
            out['questions'].append({
                'id': target['id'] + ':' + item['id'], 'guidance_id': target['id'], 'kind': kind,
                'municipality_id': item['municipality_id'], 'record_ids': item['record_ids'],
                'question_he': item['question_he'], 'answer_id': item['id'],
                'bindings': item['bindings'], 'active_modes': ['research'],
                'evidence_selection': 'question_created_from_reviewed_source',
            })
    out['source_priority'] = {
        'order': ['selected_document', 'same_city_documents', 'web', 'interpretation'],
        'question_order': 'documented_full_then_partial_by_source_priority_then_interpretation_then_open',
        'web_search_on_open': False,
        'unknown_is_not_absence': True,
    }
    out['version'] += '-source-priority-1'
    out['coverage_status'] = 'reviewed_answers_plus_explicit_pending_questions'
    return search_answers.apply(archive_answers.apply(out, base_guidance), base_guidance)


def source_file(identifier, page=None):
    sources = read(ROOT / 'data/source_registry.json')
    sources.update(search_answers.registry())
    sources.update(archive_answers.registry())
    source = sources[identifier]
    original = registered_asset(source['path'])
    if hashlib.sha256(original.read_bytes()).hexdigest() != source['sha256']:
        raise ValueError('Answer original changed')
    if page is not None:
        image = source['images'][str(int(page))]
        path = registered_asset(image['path'])
        if hashlib.sha256(path.read_bytes()).hexdigest() != image['sha256']:
            raise ValueError('Answer original page changed')
        return path, 'image/png'
    safe = {'application/pdf', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
    return original, source['mime'] if source['mime'] in safe else 'text/plain; charset=utf-8'
