"""Municipalities-only semantic context; shared source stores stay read-only."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def project(source, policy=None):
    policy = policy or json.loads((ROOT / 'policy.json').read_text())
    if policy['status'] != 'source_reviewed_ai' or digest(source) != policy['source_digest']:
        raise ValueError('Municipalities context does not match its reviewed source')
    data = copy.deepcopy(source)
    original_stories = {s['id']: s for s in source['topic_graph']['scenarios']}
    episodes = {e['id']: e for e in source['episodes']}
    he = data['hebrew_presentation']
    context = {
        'policy_version': 1, 'automatic': True, 'max_events': 3,
        'source_digest': policy['source_digest'],
        'human_review': 'not_performed',
        'original_histories': copy.deepcopy(source['topic_graph']['scenarios']),
        'original_groups': copy.deepcopy(source['decision_connections']['groups']),
        'original_connections': {
            key: copy.deepcopy(source[key]['connections'])
            for key in ('decision_connections', 'additional_connections')
        },
        'background_connections': [], 'record_routes': {}, 'scope_routes': {},
        'ambiguous_records': [],
        'background_units': copy.deepcopy(policy['background_units']),
        'empty_message_he': 'אלה אזכורים משלימים לעניינים נפרדים. לא הוכח כאן רצף של אותו עניין.',
        'single_message_he': 'לא נמצא באוסף המשך מבוסס לאותה החלטה. מוצג הרישום עצמו.',
        'ambiguous_message_he': 'הרישום מתייחס לכמה עניינים נפרדים; אין לצרפם לרצף אחד. מוצג הרישום עצמו.',
    }
    stories = []
    bindings = {}
    for matter in policy['matters']:
        city = matter['municipality_id']
        if not 1 <= len(matter['events']) <= 3:
            raise ValueError('Invalid reviewed timeline size')
        members = matter['bound_record_ids']
        if any(episodes[i]['municipality_id'] != city for i in members):
            raise ValueError('Cross-municipality context')
        old = original_stories.get(matter['id'], {})
        story = {
            **copy.deepcopy(old), 'id': matter['id'], 'municipality_id': city,
            'kind': matter['kind'], 'label': matter['title_he'],
            'description': matter['reason_he'], 'limitation': matter['limit_he'],
            'events': copy.deepcopy(matter['events']), 'links': [],
            'topic_ids': old.get('topic_ids', []),
            'review_status': 'codex_source_reviewed', 'human_review': 'not_performed',
            'context_policy_unit': matter['unit_id'],
            'record_scope_limits_he': copy.deepcopy(matter['record_scope_limits_he']),
        }
        stories.append(story)
        bindings[story['id']] = set(members)
        he['stories'][story['id']] = {k: story[k] for k in ('label', 'description', 'limitation')}
        context['scope_routes']['history:' + story['id']] = story['id']
    # A requirement can belong to an application without becoming a later
    # fulfillment milestone. Such membership is separately source-reviewed.
    for relation in policy['supporting_memberships']:
        bindings[relation['matter_id']].update(relation['record_ids'])
    for record_id in episodes:
        matches = [key for key, members in bindings.items() if record_id in members]
        context['record_routes'][record_id] = matches[0] if len(matches) == 1 else None
        if len(matches) > 1:
            context['ambiguous_records'].append(record_id)

    allowed_relations = {'same_budget', 'same_application', 'same_facility',
                         'explicit_follow_up', 'conditions_for',
                         'budget_update_to_closure', 'agenda_to_decision',
                         'responsibility_assignment'}
    for section in ('decision_connections', 'additional_connections'):
        keep = []
        for original in (source.get(section) or {}).get('connections', []):
            members = set(original['episode_ids'])
            matches = [key for key, bound in bindings.items() if members and members <= bound]
            # Shared members never bridge two matters. Only an existing direct
            # identity/dependency judgment within one reviewed matter is admitted.
            relations = [r for r in original['relations']
                         if r['level'] in ('identity', 'dependency')
                         and r['relation'] in allowed_relations]
            if len(matches) == 1 and relations:
                link = copy.deepcopy(original)
                link['relations'] = copy.deepcopy(relations)
                keep.append(link)
                context['scope_routes']['connection:' + link['id']] = matches[0]
            else:
                context['background_connections'].append(copy.deepcopy(original))
        if data.get(section) is not None:
            data[section]['connections'] = keep
            data[section]['groups'] = []
    # Entity profiles remain searchable supporting context. Their occurrences do
    # not become timeline candidates; the binding uses only the reviewed routes.
    for profile in data['cross_document_entities']['profiles']:
        profile['context_role'] = 'supporting_context'
        context['scope_routes']['profile:' + profile['id']] = None
    context['entity_context_connections'] = copy.deepcopy(data['cross_document_entities']['connections'])
    data['cross_document_entities']['connections'] = []
    data['topic_graph']['scenarios'] = stories
    # A saved correction of a historical summary must remain active. All current
    # history corrections concern retained histories; no evidence text is changed.
    for key in data['item_source_passages'].get('presentation_corrections', {}):
        if key.startswith('story:') and key[6:] not in bindings:
            raise ValueError('A removed context history has a source correction')
    context['matter_memberships'] = {key: sorted(value) for key, value in bindings.items()}
    data['automatic_context'] = context
    return data


def bind_automatic_context(html):
    """Bind the user-confirmed automatic context without editing shared UI files.

    The original browser binding would reconstruct alternative stories from
    profiles. Replace only that context choice with the reviewed semantic route.
    Styling, controls, event handlers and source presentation remain unchanged.
    """
    start = "    const selectedItem=itemFor(state.selected.kind,state.selected.id),own=makeScope(state.selected.kind,selectedItem);"
    end = "const scope=choices.find(s=>s.key===state.scope)||preferred;state.scope=scope.key;activeTimelineScope=scope;"
    first = html.index(start)
    last = html.index(end, first) + len(end)
    if html.count(start) != 1 or html.count(end) != 1:
        raise ValueError('The original context binding changed')
    resolver = (ROOT / 'resolve_context.js').read_text()
    return html[:first] + resolver + html[last:]
