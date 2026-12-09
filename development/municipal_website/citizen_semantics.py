"""Research-only data projection into the existing municipal UI contracts.

The renderer, geometry, source databases and existing records stay unchanged.
An independently reviewed archive passage can gain a separate research-only
record. Stable reviewed record IDs bind each research case to its evidence.
"""
import copy
import hashlib
import json
import re
import struct
from pathlib import Path
from urllib.parse import urlencode
from municipal_assets import registered_asset
from municipal_intelligence_refresh import protocol_policy

ROOT = Path(__file__).resolve().parent.parent
DELIVERY = ROOT / 'citizen_semantic_integration'
PILOT = ROOT / 'citizen_intelligence_v1'
DATA = DELIVERY / 'data/semantic.json'
BUNDLE_INDEX = Path(__file__).resolve().parent / 'semantic_bundles.json'
GUIDANCE = ROOT / 'municipal_website/site/citizen-guidance.json'
# Coordinates are reviewed against the exact archived raster for each decision.
CROP_REGIONS = json.loads(Path(__file__).with_name('source-crop-regions.json').read_text())


def read(path):
    return json.loads(registered_asset(path).read_text())


def digest(path):
    return hashlib.sha256(registered_asset(path).read_bytes()).hexdigest()


def case_digest(case):
    """Bind a revision to the exact earlier case, independent of JSON spacing."""
    return hashlib.sha256(json.dumps(case, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def apply_revisions(cases, revisions, input_hashes):
    """Replace reviewed semantics without duplicating a story or its questions.

    A new source must not silently overwrite another investigation. Admission
    requires both an unchanged predecessor and the exact independently reviewed
    replacement. The review itself is hash-bound by the containing bundle.
    """
    positions = {case['id']: i for i, case in enumerate(cases)}
    seen = set()
    for revision in revisions:
        identifier = revision['id']
        if identifier in seen or identifier not in positions:
            raise ValueError('Unknown or duplicate research revision')
        seen.add(identifier)
        old = cases[positions[identifier]]
        new = revision['replacement']
        if case_digest(old) != revision['prior_sha256']:
            raise ValueError('Research revision predecessor changed')
        if any(old[key] != new[key] for key in ('id', 'municipality_id', 'record_keys')):
            raise ValueError('Research revision changes evidence membership')
        review_path = new.get('review_ref')
        if new.get('review_status') != 'independently_reviewed_codex' or review_path not in input_hashes:
            raise ValueError('Research revision lacks bound independent review')
        review = read(review_path)
        items = [item for item in review['items'] if item['id'] == identifier]
        if (len(items) != 1 or items[0].get('final_label') != 'source_supported'
                or items[0].get('result') not in {'confirmed', 'corrected'}
                or items[0].get('final_case') != new):
            raise ValueError('Research revision differs from admitted judgment')
        cases[positions[identifier]] = copy.deepcopy(new)


def bundle():
    paths = read(BUNDLE_INDEX)['paths'] if BUNDLE_INDEX.exists() else [str(DATA)]
    combined = {'cases': [], 'new_records': [], 'input_hashes': {}, 'text_hashes': {},
                'source_titles': {}, 'source_registries': [], 'status': 'source_reviewed'}
    for path in paths:
        value = read(path)
        if value['status'] != 'source_reviewed':
            raise ValueError('Research language review is incomplete')
        for name, expected in value['input_hashes'].items():
            if digest(Path(name)) != expected:
                raise ValueError('Reviewed research input changed: ' + name)
        # New bundles may bind the exact admitted text, not only its sources.
        # Keep historical bundles compatible while preventing an unreviewed
        # edit to a newly validated case or source record from being served.
        payload_path = value.get('reviewed_payload_path')
        if payload_path:
            if payload_path not in value['input_hashes']:
                raise ValueError('Research payload review is not hash-bound')
            approved = read(payload_path)
            if any(value.get(key, []) != approved.get(key, []) for key in ('cases', 'new_records')):
                raise ValueError('Research content differs from the admitted review')
        for key in ('cases', 'new_records'):
            known = {x['id'] for x in combined[key]}
            incoming = [x['id'] for x in value.get(key, [])]
            if len(incoming) != len(set(incoming)) or known.intersection(incoming):
                raise ValueError('Duplicate research identity')
            combined[key].extend(value.get(key, []))
        apply_revisions(combined['cases'], value.get('case_revisions', []), value['input_hashes'])
        for key in ('input_hashes', 'text_hashes', 'source_titles'):
            combined[key].update(value.get(key, {}))
        combined['source_registries'].extend(value.get('source_registries', []))
    return combined


def unique(values):
    return list(dict.fromkeys(values))


def sources(config=None):
    config = config or bundle()
    out = {s['id']: s for s in read(PILOT / 'inputs/source_registry.json')['sources']}
    for path in config['source_registries']:
        for source in read(path)['sources']:
            if source['id'] in out and out[source['id']] != source:
                raise ValueError('Conflicting original-source identity')
            out[source['id']] = source
    return out


def source_file(identifier, page=None, raw=False, config=None):
    """Serve only registered, hash-bound evidence; never accept a caller path."""
    if not identifier.startswith('citizen-source:'):
        raise KeyError(identifier)
    config = config or bundle()
    registry = sources(config)
    source = registry.get(identifier.split(':', 1)[1])
    if source is None:
        # Decision-specific evidence occurrences share a registered document.
        # Resolve the exact reviewed occurrence, never a caller-supplied path
        # or a guessed split of a compound identifier.
        matches = [r for r in config.get('new_records', []) if r.get('evidence_id') == identifier]
        if len(matches) != 1:
            raise KeyError(identifier)
        source = registry[matches[0]['source_id']]
    if digest(source['path']) != source['sha256']:
        raise ValueError('Original evidence changed')
    if page is not None:
        image = source['images'][str(int(page))]
        if digest(image['path']) != image['sha256']:
            raise ValueError('Reviewed image changed')
        return registered_asset(image['path']), 'image/png'
    if raw:
        return registered_asset(source['path']), source.get('mime', 'application/pdf')
    text = registered_asset(source.get('text_path', Path(source['path']).parent / 'text.txt'))
    expected = source.get('text_sha256') or bundle()['text_hashes'].get(str(text))
    if not expected or digest(text) != expected:
        raise ValueError('Unregistered evidence text')
    return text, 'text/plain; charset=utf-8'


def primary_route(story):
    return {'municipality': story['municipality_id'], 'view': 'stories',
            'history': story['id'], 'scope': 'history:' + story['id']}


def question(identifier, city, text, ids, route, layers=(), review_ref=None):
    return {'id': identifier, 'municipality_id': city, 'question_he': text,
            'aspect_he': 'בירור מבוסס מקורות', 'route': route,
            'source_record_ids': ids, 'layer_ids': list(layers),
            'resident_demand_measured': False, 'validation_status': 'source_reviewed_ai',
            'review_ref': review_ref or str(DELIVERY / 'review/hebrew_final.json')}


def add_reviewed_records(data, config, registry):
    """Admit an independently reviewed archive passage in research mode only.

    The original archive chunks stay unreviewed. A new bounded source record
    gets its own identity, exact page images and saved review reference.
    """
    known = {e['id'] for e in data['episodes']}
    for item in config['new_records']:
        if item['id'] in known or item['review_status'] != 'independently_reviewed_codex':
            raise ValueError('New source record lacks independent admission')
        source = registry[item['source_id']]
        if source['municipality_id'] != item['municipality_id'] or digest(source['path']) != source['sha256']:
            raise ValueError('New source record evidence does not match')
        # Separate decisions can share a PDF while citing different passages.
        # Preserve old IDs, and let newly reviewed bundles bind a unique
        # evidence occurrence to each decision instead of overwriting a sibling.
        document_eid = 'citizen-source:' + source['id']
        eid = item.get('evidence_id', document_eid)
        docid = 'citizen-document:' + source['sha256']
        claim = 'citizen-claim:' + item['id']
        state = 'research:reviewed_source'
        data['hebrew_presentation']['statuses'][state] = 'מתועד במקור שנבדק'
        record = {'id': item['id'], 'initial_record_id': item['record_key'],
            'municipality_id': item['municipality_id'], 'date': item['date'],
            'date_role': item.get('date_role', 'meeting_date'),
            'document_id': docid, 'meeting_id': 'citizen-meeting:' + source['id'],
            'subject': item['title_he'], 'summary': item['summary_he'],
            'procedural_status': state, 'action': item.get('action', 'recorded_decision'), 'claim_ids': [claim],
            'evidence_ids': [eid], 'uncertainty_ids': [], 'research_origin': 'independently_reviewed_archive',
            'review_ref': item['review_ref'], 'review_status': item['review_status'],
            'human_review': 'not_performed'}
        data['episodes'].append(record)
        data['claims'].append({'id': claim, 'episode_id': item['id'], 'statement': item['summary_he'],
                              'qualifications': [], 'evidence_ids': [eid], 'review_status': item['review_status']})
        data['evidence'].append({'id': eid, 'document_id': docid, 'document_sha256': source['sha256'],
            'original_path': str(registered_asset(source['path'])), 'source_urls': [source['url']],
            'physical_pages': item['pages'], 'primary_page': item['pages'][0], 'hebrew_text': item['source_text_he']})
        data['hebrew_presentation']['records'][item['id']] = {'subject': item['title_he'], 'summary': item['summary_he']}
        data['topic_graph']['assignments'].append({'id': 'assignment:' + item['id'],
            'episode_id': item['id'], 'topic_ids': item['topic_ids'], 'review_status': item['review_status']})
        passages = []
        for page in item['pages']:
            img = source['images'][str(page)]
            if digest(img['path']) != img['sha256']:
                raise ValueError('New source image changed')
            width, height = struct.unpack('>II', registered_asset(img['path']).read_bytes()[16:24])
            passages.append({'evidence_id': eid, 'page': page, 'quote_he': '',
                'regions': CROP_REGIONS.get(item['id'], {}).get(img['sha256'], [[0, 0, 1, 1]]),
                'image_width': width, 'image_height': height,
                'image_sha256': img['sha256']})
        data['item_source_passages']['views']['record:' + item['id']] = {
            'id': 'record:' + item['id'], 'kind': 'record', 'episode_id': item['id'],
            'text_he': item['source_text_he'], 'coverage': 'supported',
            'passages': passages, 'evidence_ids': [eid], 'review_basis': item['review_ref']}
        data['context_research']['sources'][eid] = {**source, 'id': eid,
            'title_he': config['source_titles'].get(source['id'], item['title_he'])}
        data['context_research']['source_routes'][eid] = eid
        if eid != document_eid:
            # The document-level link remains available for the source viewer.
            # It is not substituted for a decision's exact evidence occurrence.
            data['context_research']['sources'].setdefault(document_eid, {**source, 'id': document_eid})
            data['context_research']['source_routes'].setdefault(document_eid, document_eid)
        known.add(item['id'])


def record_source_view(data, ids, identifier):
    """Reuse exact original passages; research prose is never a source quote."""
    views = [data['item_source_passages']['views']['record:' + rid] for rid in ids]
    passages = []
    for view in views:
        for passage in view['passages']:
            if passage not in passages:
                passages.append(copy.deepcopy(passage))
    return {'id': identifier, 'text_he': '\n\n'.join(v['text_he'] for v in views),
            'coverage': 'supported', 'passages': passages,
            'evidence_ids': unique(e for v in views for e in
                                   v.get('evidence_ids', [p['evidence_id'] for p in v['passages']])),
            'web_refs': [],
            'source_caption_he': 'קטעי המקור להקשר · המסקנה המחקרית נפרדת מהחלטת הרשות'}


def project(data):
    """Called only for the research mode; the regular collection is untouched."""
    config = bundle()
    data = copy.deepcopy(data)
    registry = sources(config)
    add_reviewed_records(data, config, registry)
    episodes = {e['id']: e for e in data['episodes']}
    by_key = {e.get('initial_record_id'): e['id'] for e in data['episodes']}
    context = data['context_research']
    graph = data['topic_graph']
    he = data['hebrew_presentation']
    original_guidance = read(GUIDANCE)

    # Older saved research may have its own route although its members are
    # already displayed in a canonical story. Exact reviewed membership allows
    # that context to be shown without merging stories or guessing identities.
    for story in graph['scenarios']:
        if story.get('research_case_id'):
            continue
        members = {e['source_episode_id'] for e in story['events']}
        candidates = [c for c in context['cases'].values()
                      if c['municipality_id'] == story['municipality_id'] and members
                      and members <= set(c['member_ids'])]
        if len(candidates) == 1:
            story['research_case_id'] = candidates[0]['id']

    # Some admitted older cases only stored a summary. Expose that same saved
    # summary through the existing context component and its original evidence.
    for case in context['cases'].values():
        if case.get('contexts') or case.get('review_status') != 'reviewed_ai':
            continue
        if not case.get('summary_he') or not case.get('final_label'):
            continue
        if any('record:' + rid not in data['item_source_passages']['views'] for rid in case['member_ids']):
            continue  # Keep historical-event-only cases in their existing presentation.
        case['contexts'] = [{'id': case['id'] + ':saved-summary',
            'title_he': case.get('summary_title_he', case['title_he']),
            'body_he': case['summary_he'], 'limit_he': case['limit_he'],
            'source_refs': [],
            'source_view': record_source_view(data, case['member_ids'], 'context:' + case['id'])}]

    projected = []
    for case in config['cases']:
        ids = [by_key[k] for k in case['record_keys']]
        # A reviewed story can contain many separately approved items from one
        # protocol. Validate exact unique membership and city, not pilot size.
        if not ids or len(set(ids)) != len(ids) or any(episodes[x]['municipality_id'] != case['municipality_id'] for x in ids):
            raise ValueError('Invalid reviewed case membership')
        cid = 'citizen:' + case['id']
        sid = 'research:' + cid
        events = []
        for rid in ids:
            e = episodes[rid]
            events.append({'id': 'record-' + rid, 'source_episode_id': rid, 'episode_id': rid,
                           'date': e['date'], 'date_kind': e.get('date_role', 'meeting_date'),
                           'record_kind': 'reviewed_episode', 'claim_ids': e['claim_ids'],
                           'evidence_ids': e['evidence_ids'], 'text': he['records'][rid]['summary']})
        story = {'id': sid, 'municipality_id': case['municipality_id'],
                 'topic_ids': unique(t for a in graph['assignments'] if a['episode_id'] in ids for t in a['topic_ids']),
                 'kind': case.get('story_kind', 'research_context'),
                 'label': case['title_he'], 'description': case['body_he'],
                 'limitation': case['limit_he'], 'events': events, 'links': [],
                 'research_case_id': cid, 'display_kind_he': case.get('display_kind_he', 'בירור מבוסס מקורות'),
                 'catalogue_label_he': 'עניין שנחקר', 'review_status': 'reused_saved_research'}
        graph['scenarios'].append(story)
        he['stories'][sid] = {'label': case['title_he'], 'description': case['body_he'], 'limitation': case['limit_he']}
        route = primary_route(story)
        question_records = case.get('question_record_keys', {})
        qs = [question(f'{cid}:q{i+1}', case['municipality_id'], text,
                       [by_key[k] for k in question_records[text]] if text in question_records else ids,
                       route, case['map_layer_ids'], case.get('review_ref'))
              for i, text in enumerate(case['questions_he'])]
        data['citizen_questions'].extend(qs)
        source_view = record_source_view(data, ids, 'context:' + cid)
        refs = source_view['web_refs']
        evidence_ids = source_view['evidence_ids']
        for source_id in case['evidence_ids']:
            source = registry[source_id]
            if source['kind'] == 'existing_protocol':
                continue  # Preserve the original record-specific crops and routes.
            public_id = 'citizen-source:' + source_id
            context['sources'][public_id] = {**source, 'id': public_id,
                'title_he': config['source_titles'][source_id],
                'date_limit_he': 'תאריך השמירה אינו תאריך האירוע. המקור אינו מוכיח כשלעצמו ביצוע או עמידה בתנאים.'}
            ref = {'source_id': public_id}
            refs.append(ref)
            evidence_ids.append(public_id)
            context['source_routes'][public_id] = public_id
            data['evidence'].append({'id': public_id, 'document_id': 'citizen-document:' + source['sha256'],
                                    'document_sha256': source['sha256'], 'source_urls': [source['url']],
                                    'original_path': source['path'], 'physical_pages': [], 'hebrew_text': ''})
        source_view['evidence_ids'] = unique(evidence_ids)
        context['cases'][cid] = {'id': cid, 'municipality_id': case['municipality_id'],
            'member_ids': ids, 'seed_ids': ids, 'summary_he': case['body_he'], 'limit_he': case['limit_he'],
            'question': {'question_he': case['questions_he'][0], 'rationale_he': case['story_he'],
                         'evidence_needs': [], 'unknown_he': case['limit_he']},
            'contexts': [{'id': cid + ':insight', 'title_he': case['title_he'], 'body_he': case['body_he'],
                          'limit_he': case['limit_he'], 'source_refs': refs, 'source_view': source_view}],
            'delta_he': 'מחקר Codex שנבדק מול המקורות. שאלות וכיווני סיפור אינם קביעה שהאירוע התרחש.',
            'pilot_id': case['id']}
        context['case_routes'][cid] = route
        # This edge means a reviewed comparison, not causation, common project,
        # repeated payment or confirmed spatial identity.
        if case.get('decision_links') is not None:
            # New source reviews bind exact pairs and explanations. Being in
            # the same story alone must not invent a decision-to-decision link.
            for index,link in enumerate(case['decision_links'],1):
                pair=[by_key[link['left']],by_key[link['right']]]
                if len(set(pair))!=2 or not set(pair).issubset(ids):
                    raise ValueError('Reviewed decision link has invalid membership')
                data['additional_connections']['connections'].append({
                    'id':cid+':connection:'+str(index),'municipality_id':case['municipality_id'],'episode_ids':pair,
                    'relations':[{'relation':'reviewed_research_context','level':'context',
                        'display_label_he':link['label_he'],'reason':link['reason_he'],'limits':link['limit_he']}],
                    'research_relation':True,'review_status':'reused_saved_research','research_case_id':cid})
        elif len(ids) > 1:
            data['additional_connections']['connections'].append({
                'id': cid + ':connection', 'municipality_id': case['municipality_id'], 'episode_ids': ids,
                'relations': [{'relation': 'reviewed_research_context', 'level': 'context',
                               'display_label_he': case.get('connection_label_he', 'השוואה במחקר'),
                               'reason': case['body_he'], 'limits': case['limit_he']}],
                'research_relation': True, 'review_status': 'reused_saved_research', 'research_case_id': cid})
        projected.append({**case, 'record_ids': ids, 'story_id': sid, 'case_id': cid,
                          'question_ids': [q['id'] for q in qs]})

    # Reuse existing validated guidance on canonical saved-research stories,
    # including the selected deputy/authority story, without new factual labels.
    for story in graph['scenarios']:
        old = original_guidance['stories'].get(story['id'])
        if not story.get('research_case_id') or not old or old['validation_status'] != 'source_reviewed':
            continue
        for i, text in enumerate(old['questions_he']):
            data['citizen_questions'].append(question('saved-research:' + story['id'] + ':' + str(i),
                story['municipality_id'], text, old['record_ids'], primary_route(story)))
    data['citizen_research'] = {'version': 1, 'cases': projected,
        'human_review': 'not_performed', 'automatic_inference': False,
        'review_ref': str(DELIVERY / 'review/hebrew_final.json')}
    data['citizen_research']['review_refs'] = unique(c.get('review_ref', str(DELIVERY / 'review/hebrew_final.json')) for c in projected)
    data['research_mode'].update(citizen_intelligence_cases=len(projected),
                                 research_cases=len(context['cases']), semantic_fields=[
        'citizen_questions', 'story_questions', 'record_questions', 'stories', 'decision_connections',
        'source_evidence', 'uncertainties', 'entity_profiles', 'map_context', 'search'])
    return protocol_policy.project(data)


def guidance(data):
    """Serve the existing guidance schema with research-only content."""
    out = copy.deepcopy(read(GUIDANCE))
    episodes = {e['id']: e for e in data['episodes'] + data.get('research_context_records', [])}
    active_ids = {e['id'] for e in data['episodes']}
    def bind(rid):
        e = episodes[rid]
        text = (data['item_source_passages'].get('presentation_corrections', {}).get('record:' + rid, {}).get('final_text_he')
                or data['item_source_passages']['views'].get('record:' + rid, {}).get('text_he')
                or data['hebrew_presentation']['records'][rid]['summary'])
        out['bindings'][rid] = {'municipality_id': e['municipality_id'], 'date': e['date'],
                                'text_he': text, 'evidence_ids': e['evidence_ids']}
    # Context documents still bind their existing reviewed answers, but do not
    # regain a decision card or decision-specific guidance entry.
    for record in data.get('research_context_records', []):
        bind(record['id'])
    # A reviewed decision can first appear in a resident answer, before it has
    # its own story. Bind that destination to the same admitted source passage.
    for rid in data.get('resident_decision_context', {}):
        if rid in active_ids and rid not in out['bindings']:
            bind(rid)
    for case in data['citizen_research']['cases']:
        ids = case['record_ids']
        for rid in ids:
            bind(rid)
            item = out['records'].setdefault(rid, {'id': 'record:' + rid,
                'municipality_id': case['municipality_id'], 'record_ids': ids,
                'questions_he': [], 'validation_status': 'source_reviewed'})
            item['record_ids'] = unique(item['record_ids'] + ids)
            scoped = case.get('question_record_keys', {})
            record_key = episodes[rid].get('initial_record_id')
            questions = [q for q in case['questions_he'] if q not in scoped or record_key in scoped[q]]
            item['questions_he'] = unique(item['questions_he'] + questions)
        story = next(s for s in data['topic_graph']['scenarios'] if s['id'] == case['story_id'])
        out['stories'][story['id']] = {'id': 'story:' + story['id'], 'municipality_id': case['municipality_id'],
            'record_ids': ids, 'event_ids': [e['id'] for e in story['events']],
            'takeaway_he': case['body_he'] + ' ' + case['limit_he'],
            'questions_he': case['questions_he'], 'validation_status': 'source_reviewed'}
    for story in data['topic_graph']['scenarios']:
        item = out['stories'].get(story['id'])
        if not story.get('research_case_id') or not item:
            continue
        scoped_case = next((c for c in data['citizen_research']['cases'] if c['story_id'] == story['id']), {})
        for rid in item['record_ids']:
            if rid not in active_ids:
                continue
            bind(rid)
            record = out['records'].get(rid)
            if record:
                record['record_ids'] = unique(record['record_ids'] + item['record_ids'])
                scopes = scoped_case.get('question_record_keys', {})
                record_key = episodes[rid].get('initial_record_id')
                questions = [q for q in item['questions_he'] if q not in scopes or record_key in scopes[q]]
                record['questions_he'] = unique(record['questions_he'] + questions)
    for rid, profile in data.get('resident_decision_context', {}).items():
        if rid in active_ids and rid not in out['records'] and profile.get('direct'):
            questions = {q['question_he']: q['guidance_id'] for q in profile['direct']}
            out['records'][rid] = {'id': 'record:' + rid, 'municipality_id': episodes[rid]['municipality_id'],
                                   'record_ids': [rid], 'validation_status': 'source_reviewed',
                                   'questions_he': list(questions), 'question_ids': questions}
    out['records'] = {rid: item for rid, item in out['records'].items() if rid in active_ids}
    active_stories = {s['id'] for s in data['topic_graph']['scenarios']}
    out['stories'] = {sid: item for sid, item in out['stories'].items() if sid in active_stories}
    return out


def map_context(current, params, data, context_store):
    """Join reviewed source mentions, never geocode a research assertion."""
    qs = {q['id']: q for q in data['citizen_questions']}
    selected_q = qs.get(params.get('citizen_question'))
    scope = params.get('scope', '')
    city = params.get('municipality')
    # Scope is the renderer's current selection. Ignore stale history, record
    # and event parameters belonging to a previously displayed selection.
    kind, _, selected = scope.partition(':')
    if kind not in {'history', 'record', 'connection', 'profile'}:
        kind = next((k for k in ('history', 'connection', 'profile', 'record') if params.get(k)), '')
        selected = params.get(kind)
    history = selected if kind == 'history' else None
    cases = [c for c in data['citizen_research']['cases'] if c['municipality_id'] == city]
    case = next((c for c in cases if c['story_id'] == history), None)
    table = {'history': data['topic_graph']['scenarios'], 'record': data['episodes'],
             'connection': data.get('decision_connections', {}).get('connections', []) + data['additional_connections']['connections'],
             'profile': data['cross_document_entities']['profiles']}.get(kind, [])
    item = next((x for x in table if x['id'] == selected and x.get('municipality_id') == city), None)
    if not item:
        if selected:
            current.update(record_ids=[], places=[], layers=[], question=None, citizen_question=None)
            current.pop('map_layer_context', None)
        return current
    if kind == 'history':
        ids = unique(e['source_episode_id'] for e in item['events'])
        if params.get('event'):
            ids = [e['source_episode_id'] for e in item['events'] if e['id'] == params['event']]
    elif kind == 'record':
        ids = [item['id']]
    else:
        ids = item['episode_ids']
    if kind == 'connection':
        case = next((c for c in cases if c['case_id'] == item.get('research_case_id')), None)
    if selected_q and selected_q['municipality_id'] == city and history and selected_q['route'].get('history') == history:
        current['citizen_question'] = selected_q
    else:
        selected_q = None
        current['citizen_question'] = None
    places = {}
    for rid in ids:
        part = context_store.context({'municipality': params['municipality'], 'record': rid,
                                      'section': params.get('section', 'municipalities')})
        for place in part['places']:
            places[place['id']] = place
    # New archive locations live in the same hash-bound research bundle as
    # their source review. Do not write them into the ordinary map database,
    # or borrow a location from another event in the selected story.
    for place in reviewed_places(data).values():
        if place['municipality_id'] == city and set(place['record_ids']).intersection(ids):
            places[place['id']] = place
    current.update(record_ids=ids, places=list(places.values()))
    if selected_q or case:
        layer_ids = selected_q['layer_ids'] if selected_q else case['map_layer_ids']
        current['layers'] = [l for l in current['available_map_layers'] if l['id'] in layer_ids]
    elif kind != 'history':
        current.update(layers=[], question=None)
        current.pop('map_layer_context', None)
    current['research_geography'] = {'case_id': case['id'] if case else None,
        'new_coordinates': False, 'exact_record_mentions_only': True,
        'selection_kind': kind, 'selection_id': selected}
    if case:
        current['question'] = {'question_he': case['questions_he'][0]}
        current['research_geography']['limit_he'] = case['map_limit_he']
    return current


def reviewed_places(data):
    """Project only source-reviewed research mentions into existing map fields."""
    context_ids = {r['id'] for r in data.get('research_context_records', [])}
    records = {r['id']: r for r in data['episodes'] + data.get('research_context_records', [])}
    result = {}
    for case in data.get('citizen_research', {}).get('cases', []):
        for original in case.get('map_places', []):
            place = copy.deepcopy(original)
            ids = place['record_ids']
            if (not ids or not set(ids).issubset(case['record_ids'] + case.get('context_record_ids', []))
                    or place['municipality_id'] != case['municipality_id']
                    or any(records[rid]['municipality_id'] != place['municipality_id'] for rid in ids)):
                raise ValueError('Research place does not match its reviewed records')
            place['mentions'] = []
            for rid in ids:
                record = records[rid]
                # Supporting evidence may retain a checked place. Open its
                # original source instead of a decision card that no longer exists.
                href = ('/municipalities/api/source?' + urlencode({'research': '1', 'id': record['evidence_ids'][0], 'raw': '1'})
                        if rid in context_ids else '/?' + urlencode({'research': '1', 'municipality': place['municipality_id'],
                            'view': 'records', 'record': rid, 'scope': 'record:' + rid}))
                place['mentions'].append({'record_id': rid, 'date': record['date'],
                    'title_he': data['hebrew_presentation']['records'][rid]['subject'],
                    'role_he': place['limit_he'], 'source_refs': record['evidence_ids'],
                    'source_role': 'supporting_context' if rid in context_ids else 'municipal_protocol',
                    'href': href})
            place['record_count'] = len(ids)
            if place['id'] in result and result[place['id']] != place:
                raise ValueError('Conflicting reviewed research place')
            result[place['id']] = place
    return result


def place_detail(identifier, data):
    """Return a reviewed research place, or let the ordinary store handle it."""
    return reviewed_places(data).get(identifier)


def search_places(original, query, city, data):
    """Reuse saved research mentions; search matches are never new geocoding."""
    terms = re.sub(r'[^\w]+', ' ', (query or '').lower()).split()
    result = copy.deepcopy(original)
    known = {p['id'] for p in result['places']}
    for place in reviewed_places(data).values():
        if city and place['municipality_id'] != city:
            continue
        tokens = re.sub(r'[^\w]+', ' ', ' '.join([place['name_he'], place['municipality_he'],
            *place.get('aliases', [])]).lower()).split()
        if all(any(t == v if t.isdigit() else t in v for v in tokens) for t in terms) and place['id'] not in known:
            result['places'].append(place)
            known.add(place['id'])
    result['count'] = len(result['places'])
    return result


def search(original, params, data):
    """Include admitted research text in discovery without creating decisions."""
    from municipal_intelligence_refresh.archive.temporal import in_date_range
    norm = lambda text: re.sub(r'[^\w]+', ' ', text.lower()).split()
    terms = norm(params.get('query', ''))
    if not terms:
        return original
    episodes = {e['id']: e for e in data['episodes']}
    existing = {r['id'] for r in original['results']}
    topics = {params['topic']} if params.get('topic') else set()
    # Match the unchanged renderer's category/descendant filter contract.
    while topics:
        expanded = topics | {n['id'] for n in data['topic_graph']['nodes'] if n.get('parent_id') in topics}
        if expanded == topics:
            break
        topics = expanded
    added = []
    for case in data['citizen_research']['cases']:
        if params.get('city') and case['municipality_id'] != params['city']:
            continue
        words = norm(' '.join([case['title_he'], case['body_he'], case['limit_he'], *case['questions_he']]))
        if not all(t in words for t in terms):
            continue
        for rid in case['record_ids']:
            e = episodes[rid]
            if rid in existing or not in_date_range(e['date'], params.get('date_from', ''), params.get('date_to', '')):
                continue
            if topics and not any(a['episode_id'] == rid and topics.intersection(a['topic_ids']) for a in data['topic_graph']['assignments']):
                continue
            added.append({'id': rid, 'municipality_id': e['municipality_id'], 'date': e['date'],
                          'title_he': data['hebrew_presentation']['records'][rid]['subject'],
                          'body_he': case['body_he'], 'origin': 'citizen_research',
                          'status': 'reviewed_ai', 'research_case_id': case['case_id']})
            existing.add(rid)
    original['results'].extend(added)
    original['count'] += len(added)
    original['citizen_research_matches'] = len(added)
    return original
