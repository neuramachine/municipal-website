"""Project reviewed browsing subjects onto the website's decision topic tree."""
import hashlib
import json
from pathlib import Path

SUBJECTS = Path(__file__).with_name('data') / 'question-subjects.json'


def apply_subjects(collection):
    edition = json.loads(SUBJECTS.read_text())
    graph = collection['topic_graph']
    for node in graph['nodes']:
        label = edition['category_labels'].get(node['id'])
        if label and node['label_he'] != label:
            node['aliases'] = list(dict.fromkeys([*node['aliases'], node['label_he']]))
            node['label_he'] = label

    tax = dict(id='municipal_taxes', parent_id=None, kind='category', municipality_id=None,
               label='Municipal taxes and levies', label_he=edition['category_labels']['municipal_taxes'],
               aliases=[], definition='Municipal taxes, levies, billing and relief',
               review_status='independently_reviewed_codex')
    finance_index = next(i for i, node in enumerate(graph['nodes']) if node['id'] == 'finance')
    graph['nodes'].insert(finance_index, tax)
    evidence = {item['id']: item['hebrew_text'] for item in collection['evidence']}
    records = {row['id']: row for row in collection['episodes']}
    for assignment in graph['assignments']:
        record_id = assignment['episode_id']
        change = edition['decisions'].get(record_id)
        if not change:
            continue
        # Recheck the reviewed passage when the attached archive changes. New or
        # revised evidence keeps its existing topics until its review is updated.
        excerpts = [evidence[key] for key in records[record_id]['evidence_ids']]
        digest = hashlib.sha256(json.dumps(excerpts, ensure_ascii=False).encode()).hexdigest()
        if digest != change['evidence_sha256']:
            continue
        previous = assignment['topic_ids']
        kept = [topic for topic in previous if topic not in change['remove']]
        assignment['topic_ids'] = list(dict.fromkeys([change['subject'], *kept]))
    if __package__:
        from .reader_relationships import complete_topics
    else:
        from reader_relationships import complete_topics
    complete_topics(graph)
    collection['question_subjects'] = edition['questions']
    return collection
