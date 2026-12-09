"""Apply source-reviewed timeline selections from the research SQL store.

This layer changes semantic scope membership only. It retains the complete
scope and every decision/evidence record; the existing website renders the
selected membership without any client-side truncation or design changes.
"""
from __future__ import annotations

import copy
import hashlib
import json

from research_store import DB, ro


def scopes(data):
    for kind, items in (
        ('history', data['topic_graph']['scenarios']),
        ('group', data['decision_connections']['groups']),
        ('profile', data['cross_document_entities']['profiles']),
    ):
        for item in items:
            yield kind + ':' + item['id'], kind, item


def member_ids(kind, item):
    return ([e['id'] for e in item['events']] if kind == 'history'
            else item['episode_ids'])


def input_digest(data, kind, item):
    """Bind a selection to the complete scope and its original member facts."""
    ids = ([e['source_episode_id'] for e in item['events']] if kind == 'history'
           else item['episode_ids'])
    episodes = {e['id']: e for e in data['episodes']}
    value = [item, [[episodes[i], data['hebrew_presentation']['records'][i]]
                    for i in ids]]
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()


def apply(data):
    """Admit saved selections; changed/unreviewed memberships must be reviewed."""
    with ro(DB) as connection:
        selections = {row['scope_id']: dict(row) for row in connection.execute(
            'SELECT * FROM timeline_selections ORDER BY scope_id')}
    seen = set()
    original_scopes = {}
    previous_corrections = {}
    for key, kind, item in scopes(data):
        ids = member_ids(kind, item)
        row = selections.get(key)
        if row is None:
            if len(ids) > 3:
                raise ValueError('Timeline selection requires source review: ' + key)
            continue
        seen.add(key)
        selected = json.loads(row['selected_ids_json'])
        if (row['validation_status'] not in ('confirmed', 'corrected')
                or row['input_sha256'] != input_digest(data, kind, item)
                or not 1 <= len(selected) <= 3
                or len(set(selected)) != len(selected)
                or not set(selected).issubset(ids)
                or row['municipality_id'] != item['municipality_id']):
            raise ValueError('Stale or invalid timeline selection: ' + key)
        # Store the complete scope outside the renderer's selected arrays.
        # This is a view selection, never deletion or semantic invalidation.
        original_scopes[key] = copy.deepcopy(item)
        item['timeline_selection'] = {
            'all_member_ids': list(ids), 'selected_member_ids': selected,
            'relation_he': row['relation_he'],
            'selection_reason_he': row['reason_he'],
            'review_status': row['validation_status'],
            'judgment_ref': row['judgment_ref'],
            'human_review': 'not_performed',
        }
        chosen = set(selected)
        if kind == 'history':
            item['events'] = [e for e in item['events'] if e['id'] in chosen]
        else:
            item['episode_ids'] = [i for i in ids if i in chosen]
            if kind == 'profile':
                item['occurrences'] = [o for o in item['occurrences']
                                       if o['episode_id'] in chosen]
            if 'source_keys' in item:
                episodes = {e['id']: e for e in data['episodes']}
                item['source_keys'] = [episodes[i]['initial_record_id']
                                       for i in item['episode_ids']]
        he_key = {'history': 'stories', 'group': 'groups', 'profile': 'profiles'}[kind]
        text = data['hebrew_presentation'][he_key][item['id']]
        description_key = 'reason' if kind == 'group' else 'description'
        limit_key = 'limitation' if kind == 'history' else 'limits'
        note = (f'מוצגים {len(selected)} מתוך {len(ids)} רישומים שנבדקו לקבוצה זו. '
                'יתר הרישומים נשמרים וזמינים בחיפוש. ')
        item[description_key] = text[description_key] = row['relation_he']
        # Existing uncertainty is retained, even when the shortened selection
        # supplies a more specific explanation of what it does and does not mean.
        original_limit = text.get(limit_key, '')
        item[limit_key] = text[limit_key] = ' '.join(
            part for part in (note, row['limit_he'], original_limit) if part)
        # A baseline story correction is applied after the Hebrew projection by
        # the existing reader. Keep its audit copy but project the newly reviewed
        # scope description; record/event corrections and their sources stay intact.
        correction_key = 'story:' + item['id']
        corrections = data['item_source_passages'].get('presentation_corrections', {})
        if kind == 'history' and correction_key in corrections:
            previous_corrections[correction_key] = copy.deepcopy(corrections[correction_key])
            corrections[correction_key] = {
                **corrections[correction_key],
                'final_text_he': row['relation_he'],
                'source_limitation_he': row['limit_he'],
                'reason_he': row['reason_he'],
                'selection_judgment_ref': row['judgment_ref'],
            }
    if set(selections) != seen:
        raise ValueError('Timeline selection refers to a missing scope')
    data['timeline_selection'] = {
        'max_items': 3, 'scope_count': len(seen),
        'review_status': 'source_reviewed_ai_selection',
        'human_review': 'not_performed',
        'original_scopes': original_scopes,
        'previous_presentation_corrections': previous_corrections,
    }
    return data
