"""Read-only composition of the current decisions and previously reviewed research.

Stable IDs and the saved alias registry are the only joins. This module does
not propose relationships, geocode places, or run external searches/models.
"""
import copy
import json
from os import environ
from html.parser import HTMLParser
from http.client import HTTPConnection
from urllib.parse import urlencode

BASELINE_PORT = int(environ.get('MUNICIPAL_BASELINE_PORT', '8767'))
RESEARCH_PORT = int(environ.get('MUNICIPAL_RESEARCH_PORT', '8768'))


def fetch(port, path):
    connection = HTTPConnection('127.0.0.1', port, timeout=20)
    try:
        connection.request('GET', path)
        response = connection.getresponse()
        body = response.read()
        if response.status != 200:
            raise OSError('Saved collection unavailable')
        return body
    finally:
        connection.close()


class CollectionParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == 'script' and dict(attrs).get('id') == 'decision-collection':
            self.active = True

    def handle_endtag(self, tag):
        if tag == 'script':
            self.active = False

    def handle_data(self, value):
        if self.active:
            self.parts.append(value)


def baseline():
    parser = CollectionParser()
    parser.feed(fetch(BASELINE_PORT, '/ask').decode())
    return json.loads(''.join(parser.parts))


def union(primary, extra):
    """Keep the current reviewed item intact on every exact-ID collision."""
    result = copy.deepcopy(primary)
    known = {item['id'] for item in result}
    for item in extra:
        if item['id'] not in known:
            result.append(copy.deepcopy(item))
            known.add(item['id'])
    return result


def compose(base, research):
    data = copy.deepcopy(base)
    aliases = base['automatic_context']['scope_routes']
    # The research renderer has its own explicit branches. Do not imply that
    # the baseline's automatic-routing policy also admits those branches.
    data.pop('automatic_context', None)
    for key in ('municipalities', 'episodes', 'claims', 'evidence', 'uncertainties'):
        data[key] = union(base[key], research[key])
    for key in ('nodes', 'assignments'):
        data['topic_graph'][key] = union(base['topic_graph'][key], research['topic_graph'][key])
    for group, values in research['hebrew_presentation'].items():
        if not isinstance(values, dict):
            data['hebrew_presentation'].setdefault(group, copy.deepcopy(values))
            continue
        target = data['hebrew_presentation'].setdefault(group, {})
        for key, value in values.items():
            target.setdefault(key, copy.deepcopy(value))
    for key, view in research['item_source_passages']['views'].items():
        data['item_source_passages']['views'].setdefault(key, copy.deepcopy(view))
    data['cross_document_entities']['profiles'] = union(
        base['cross_document_entities']['profiles'], research['cross_document_entities']['profiles'])
    stories = {s['id']: s for s in data['topic_graph']['scenarios']}
    story_routes = {}
    for saved in research['topic_graph']['scenarios']:
        if not saved.get('research_case_id'):
            continue  # Older general associations are not newly admitted research.
        target = aliases.get('history:' + saved['id']) or saved['id']
        story_routes[saved['id']] = target
        if target in stories:
            assert stories[target]['municipality_id'] == saved['municipality_id']
            stories[target]['research_case_id'] = saved['research_case_id']
        else:
            story = copy.deepcopy(saved)
            story['id'] = target
            stories[target] = story
    data['topic_graph']['scenarios'] = list(stories.values())
    links = [x for x in research['additional_connections']['connections']
             if x.get('research_relation') and x.get('review_status') == 'reused_saved_research']
    data['additional_connections']['connections'] = union(
        base['additional_connections']['connections'], links)
    context = copy.deepcopy(research['context_research'])
    for route in context['case_routes'].values():
        target = story_routes.get(route['history'], route['history'])
        route.update(history=target, scope='history:' + target)
    data['context_research'] = context
    data['research_mode'] = {
        'enabled': True, 'source_kind': 'saved_reviewed_research',
        'live_research': False, 'story_routes': story_routes,
        'added_connections': len(links), 'research_cases': len(context['cases']),
        'human_review': 'not_performed',
    }
    episodes = {e['id']: e for e in data['episodes']}
    for story in stories.values():
        assert len(story['events']) <= 3
        assert all(episodes[e['source_episode_id']]['municipality_id'] == story['municipality_id']
                   for e in story['events'])
    for link in links:
        assert all(episodes[e]['municipality_id'] == link['municipality_id'] for e in link['episode_ids'])
    return data


def collection():
    from citizen_semantics import project
    from municipal_intelligence_refresh import corpus_api
    from municipal_intelligence_refresh.decision_relevance import website as resident_decisions
    from municipal_intelligence_refresh.resident_research import website as civic
    from municipal_intelligence_refresh.resident_overview import website as resident_overview
    collection = civic.project(resident_decisions.project(corpus_api.project(project(compose(baseline(), json.loads(fetch(RESEARCH_PORT, '/api/presentation')))))))
    return resident_overview.project(collection)


def mode_route(params):
    """Keep exact, still-available selections; never guess an equivalent story."""
    import research_identity
    enabled = params.get('enabled') == '1'
    data = research_identity.project(collection()) if enabled else baseline()
    allowed = ('municipality', 'view', 'history', 'scope', 'record', 'connection',
               'profile', 'event', 'q', 'topic', 'from', 'to', 'citizen_question',
               'document_q', 'document_from', 'document_to', 'outcome')
    route = {k: params[k] for k in allowed if params.get(k)}
    route = research_identity.params(route)
    if route.get('scope', '').startswith('history:'):
        route['history'] = route['scope'][8:]
    if enabled and route.get('history'):
        target = data['research_mode']['story_routes'].get(route['history'], route['history'])
        route.update(history=target, scope='history:' + target)
    city = route.get('municipality')
    tables = {
        'history': data['topic_graph']['scenarios'],
        'record': data['episodes'],
        'connection': sum([data.get(k, {}).get('connections', [])
                           for k in ('decision_connections', 'additional_connections')], []),
        'profile': data['cross_document_entities']['profiles'],
    }
    for kind, values in tables.items():
        selected = route.get(kind)
        if selected and not any(x['id'] == selected and x.get('municipality_id') == city for x in values):
            # A research-only branch has no asserted counterpart in the base.
            # Prefer one of its exact source records, if it exists in the base.
            fallback = None
            if kind == 'history' and not enabled:
                old = next((s for s in json.loads(fetch(RESEARCH_PORT, '/api/presentation'))['topic_graph']['scenarios']
                            if s['id'] == selected), None)
                if old:
                    ids = {e['id'] for e in data['episodes'] if e['municipality_id'] == city}
                    fallback = next((e['source_episode_id'] for e in old['events'] if e['source_episode_id'] in ids), None)
            for key in ('history', 'scope', 'record', 'connection', 'profile', 'event', 'citizen_question'):
                route.pop(key, None)
            route['view'] = 'records' if fallback else 'stories'
            if fallback:
                route['record'] = fallback
            break
    route['research'] = '1' if enabled else '0'
    return {'href': '/municipalities/ask?' + urlencode(route), 'enabled': enabled}
