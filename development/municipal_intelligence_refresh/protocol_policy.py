"""Reviewed protocol eligibility and dates, applied only to research views.

Original documents and historical judgments are preserved. A word in a title,
an imported year, or a shared topic never admits a municipal decision.
"""
import copy
import hashlib
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path
from municipal_assets import registered_asset

CONFIG = Path(__file__).resolve().parent / 'data/protocol_policy.json'


@lru_cache(maxsize=4096)
def fingerprint(path, modified_ns, size):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digest(path):
    path = registered_asset(path)
    state = path.stat()
    return fingerprint(str(path), state.st_mtime_ns, state.st_size)


def policy():
    if not CONFIG.exists():
        return None
    binding = json.loads(CONFIG.read_text())
    if digest(binding['path']) != binding['sha256']:
        raise ValueError('Reviewed protocol policy changed')
    value = json.loads(registered_asset(binding['path']).read_text())
    if value['status'] != 'source_reviewed':
        raise ValueError('Protocol eligibility review is incomplete')
    for path, expected in value['input_hashes'].items():
        if digest(path) != expected:
            raise ValueError('Protocol source review binding changed')
    return value


def catalog_metadata(selected, *, require_all=True):
    """Correct only reviewed metadata in the private research catalog copy."""
    value = policy()
    if not value:
        return selected
    for item in value.get('documents', []):
        row = selected.rows.get(item['document_id'])
        if row is None or row['sha256'] != item['sha256']:
            if not require_all:
                continue  # A live municipal catalog may have different membership.
            raise ValueError('Reviewed protocol is outside the pinned snapshot')
        row['original_catalog_years'] = row['years']
        row['original_catalog_date'] = row.get('catalog_date')
        row['years'] = [str(item['meeting_year'])]
        row['catalog_date'] = item.get('meeting_date')
        row['reviewed_meeting_year'] = item['meeting_year']
        row['reviewed_source_kind'] = item.get('source_kind', 'municipal_protocol')
        row['reviewed_date_role'] = item.get('date_role', 'recorded_meeting_date')
        row['metadata_review'] = item['review_ref']
        row['group'] = 'reviewed_protocol' if row['reviewed_source_kind'] == 'municipal_protocol' else 'reviewed_draft_protocol'
        row['group_label'] = 'פרוטוקולים — מקור שנבדק' if row['group'] == 'reviewed_protocol' else 'טיוטות פרוטוקול — לא החלטות סופיות'
        row['recent'] = 2020 <= item['meeting_year'] <= 2026
    # The pinned reader caches statistics at construction. Update only the
    # derived display fields after applying reviewed metadata, not membership.
    if hasattr(selected, 'snapshot_stats'):
        counts = Counter(row['group'] for row in selected.rows.values())
        labels = {row['group']: row['group_label'] for row in selected.rows.values()}
        selected.snapshot_stats['groups'] = [{'key': key, 'label': labels[key], 'count': count}
                                            for key, count in counts.most_common()]
        selected.snapshot_stats['years'] = sorted({y for r in selected.rows.values() for y in r['years']}, reverse=True)
        selected.snapshot_stats['reviewed_protocol_year_coverage'] = value.get('year_coverage', {})
    return selected


def project(data):
    value = policy()
    if not value:
        return data
    cities = set(value['municipality_ids'])
    def update_counts():
        counts = Counter(e['municipality_id'] for e in data['episodes'])
        for city in data['municipalities']:
            if city['id'] in cities:
                city['episode_count'] = counts[city['id']]
    judgments = {x['id']: x for x in value['records']}
    evidence = {x['id']: x for x in data['evidence']}
    removed = {}
    for record in data['episodes']:
        if record['municipality_id'] not in cities:
            continue
        judgment = judgments.get(record['id'])
        hashes = {evidence[e]['document_sha256'] for e in record['evidence_ids'] if e in evidence}
        admitted = bool(judgment and judgment['eligible'] and hashes
                        and hashes <= set(judgment['source_sha256']))
        if not admitted:
            removed[record['id']] = copy.deepcopy(record)
            removed[record['id']]['decision_eligibility'] = 'supporting_context' if judgment and not judgment['eligible'] else 'review_required'
    if not removed:
        update_counts()
        data['research_mode']['protocol_only'] = True
        return data
    # Keep context records and all exact source passages available to answers.
    # They no longer count as decisions or serve as decision-link endpoints.
    data['research_context_records'] = list(removed.values())
    data['episodes'] = [e for e in data['episodes'] if e['id'] not in removed]
    update_counts()
    active = {e['id'] for e in data['episodes']}
    graph = data['topic_graph']
    graph['assignments'] = [a for a in graph['assignments'] if a['episode_id'] not in removed]
    hidden_stories = set()
    for story in graph['scenarios']:
        story['events'] = [e for e in story['events'] if e.get('source_episode_id') not in removed]
        event_ids = {e['id'] for e in story['events']}
        if 'links' in story:
            story['links'] = [link for link in story['links']
                              if all(link.get(k) in event_ids for k in ('source', 'target') if k in link)]
        if not story['events']:
            hidden_stories.add(story['id'])
    graph['scenarios'] = [s for s in graph['scenarios'] if s['id'] not in hidden_stories]
    for key in ('decision_connections', 'additional_connections'):
        data[key]['connections'] = [c for c in data[key]['connections']
                                   if not set(c.get('episode_ids', [])) & removed.keys()]
    for profile in data['cross_document_entities']['profiles']:
        profile['episode_ids'] = [i for i in profile.get('episode_ids', []) if i not in removed]
        profile['occurrences'] = [o for o in profile.get('occurrences', []) if o.get('episode_id') not in removed]
    context = data['context_research']
    for case in context['cases'].values():
        case['context_record_ids'] = [i for i in case['member_ids'] if i in removed]
        case['member_ids'] = [i for i in case['member_ids'] if i not in removed]
        case['seed_ids'] = [i for i in case.get('seed_ids', []) if i not in removed]
    context['cases'] = {k: c for k, c in context['cases'].items() if c['member_ids']}
    cases = []
    for case in data['citizen_research']['cases']:
        case['context_record_ids'] = [i for i in case['record_ids'] if i in removed]
        case['record_ids'] = [i for i in case['record_ids'] if i not in removed]
        if case['record_ids']:
            cases.append(case)
    data['citizen_research']['cases'] = cases
    questions = []
    for question in data['citizen_questions']:
        if question.get('route', {}).get('history') in hidden_stories:
            continue
        ids = question.get('source_record_ids', [])
        if ids and all(i in removed for i in ids):
            continue
        question['context_record_ids'] = [i for i in ids if i in removed]
        question['source_record_ids'] = [i for i in ids if i not in removed]
        questions.append(question)
    data['citizen_questions'] = questions
    data['research_mode'].update(protocol_only=True, protocol_policy_review=value['review_ref'],
                                context_records_excluded_from_decisions=len(removed),
                                citizen_intelligence_cases=len(cases), research_cases=len(context['cases']))
    return data
