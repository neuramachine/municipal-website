"""Compose map selections from one resident edition. Never geocode or draw new shapes."""
from collections import defaultdict
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                             allow_nan=False).encode()).hexdigest()


def drawable(shape):
    bounds, wkts = shape.get('bounds') or (), shape.get('wkts')
    return (shape.get('crs') == 2039 and shape.get('type') in ('point', 'line', 'polygon')
            and isinstance(wkts, list) and bool(wkts) and all(isinstance(w, str) and w.strip() for w in wkts)
            and len(bounds) == 4 and all(type(x) in (int, float) and isfinite(x) for x in bounds)
            and bounds[0] <= bounds[2] and bounds[1] <= bounds[3])


class StoryIndex:
    """Only admitted records, published map features and their own citations are candidates."""
    def __init__(self, geography, timeline, versions=None):
        self.city = geography['city']
        self.geo = geography
        self.atlas = geography['decision_places']
        self.local = geography['local_map']
        self.copies = timeline.get('source_copies', {})
        self.issues = {i['id']: i for i in timeline['issues'] if i['city'] == self.city}
        self.events = {e['id']: e for e in timeline['events'].values() if e['issue'] in self.issues}
        self.answers = {q['id']: q for q in timeline['questions'] if q['city'] == self.city}
        self.menu = [q for q in timeline['menu_questions'] if q['city'] == self.city]
        self.by_issue = defaultdict(list)
        self.provider_sites = defaultdict(dict)
        self.records, self.places = {}, {}
        for record in timeline['records']:
            rid = record['id']
            event = self.events.get(record['milestone'])
            if (not event or event.get('record') != rid or record['issue'] != event['issue']
                    or not record['original_live'] or not record['is_decision']):
                continue
            self.by_issue[record['issue']].append(rid)
            self.records[rid] = event
            info = self.atlas.get('record_info', {}).get(rid, {})
            source = info.get('source', {})
            digest = source.get('sha')
            replacement = (versions or {}).get(digest, {}).get('sha256')
            if (digest and source.get('stage') == event['id'] and source.get('pages') == event.get('pages')
                    and event.get('source', {}).get('sha') in (digest, replacement or digest)
                    and rid in self.atlas['records']):
                sites = [p for p in self.atlas['records'][rid] if p.get('object') and not p.get('fallback')]
                # A source review can determine that a vote is town-wide even
                # when its discussion named specific properties. The atlas
                # retains those references for inspection, not attribution.
                if info.get('finding') in ('no_specific_site', 'evidence_gap'):
                    sites = []
                elif info.get('finding') == 'named_site_context':
                    sites = [dict(p, orientation_only=True) for p in sites]
                # A broken member of a bundle must not make another site look unique.
                if (len({p.get('site_id') for p in sites}) == len(sites)
                        and all(p.get('site_id') and p.get('sha') and drawable(
                            self.atlas['objects'].get(p['object'], {}).get('geometry', {})) for p in sites)):
                    self.places[rid] = sites
                    for p in sites:
                        if p.get('context_for'):
                            continue
                        version = (versions or {}).get(p['sha'], {})
                        receipt = version.get('provenance', {})
                        if (receipt.get('kind') == 'publisher_structured_data'
                                and receipt.get('replaces_sha256') == p['sha']
                                and version.get('sha256') and version.get('document_id')
                                and self.copies.get(version['sha256']) == version['document_id']):
                            key = event['issue'], version['sha256']
                            self.provider_sites[key][p['object'], p['site_id']] = (rid, p)
        self.direct = defaultdict(list)
        self.stage_maps = defaultdict(dict)
        self.related = defaultdict(set)
        self.maps = {}
        for m in geography['questions']:
            groups = [c['features'] for c in m.get('choices', [])] or [m.get('features')]
            if not all(ids and all(drawable(geography['features'].get(s, {}).get('geometry', {}))
                                   for s in ids) for ids in groups):
                continue
            self.maps[m['id']] = m
            if m.get('choices'):
                continue
            features = m['features']
            q = self.answers.get(m.get('story_question'))
            # Require both published links. A map linked by a follow-up
            # question or a matching heading alone is not the answer's map.
            parts = [p for p in q['parts'] if p.get('kind') != 'record_request'
                     and (p.get('map_question') or {}).get('id') == m['id']] if q else []
            if parts:
                self.direct[q['id']].append(m)
            # A supporting document may have its own published map. Require
            # the exact stage and copy in the same passage as the map link.
            for part in parts:
                refs = part.get('refs', [])
                event = self.events.get(refs[0]) if len(refs) == 1 else None
                if (event and not event.get('record') and event['issue'] == q['issue']
                        and event['source'].get('sha') and any(s.get('sha') == event['source']['sha']
                                                               for s in part.get('sources', []))):
                    self.stage_maps[event['id']][m['id']] = m
            for record in m.get('decisions', []):
                rid = record['id'] if isinstance(record, dict) else record
                self.related[rid].update(features)

    def cited(self, answer):
        # Related reading in the menu is not evidence for this answer.
        refs = {r for part in answer['parts'] if part.get('kind') != 'record_request'
                for r in part.get('refs', [])}
        return list(dict.fromkeys(r for r in answer['records'] if r in self.records
                                  and self.records[r]['id'] in refs))

    def packet(self, key):
        """Review the *subject* of a ready object. No status, coordinates or prose is generated."""
        kind, ident = key.split(':', 1)
        if kind == 'question':
            answer = self.answers[ident]
            title, text = answer['title'], answer['answer']
            records = self.cited(answer)
            events = list(dict.fromkeys(ref for part in answer['parts'] if part.get('kind') != 'record_request'
                                        for ref in part.get('refs', []) if ref in self.events))
            citations = [s for part in answer['parts'] if part.get('kind') != 'record_request'
                         for s in part.get('sources', [])]
        elif kind == 'stage':
            event = self.events[ident]
            title, text = event['heading'], event['body']
            records = [event['record']] if event.get('record') else self.by_issue[event['issue']]
            events, citations = [ident], []
        else:
            raise ValueError('Only answers and timeline stages can be reviewed')
        sources = [{'sha': s.get('sha'), 'pages': s.get('pages', []), 'url': s.get('url')} for s in citations]
        for eid in events:
            e = self.events[eid]
            sources.append({'event': eid, 'sha': e['source'].get('sha'), 'pages': e.get('pages', []),
                            'url': e['source'].get('original_url'), 'date': e.get('observed')})
        candidates = {}
        def add(site, record, obj, shape, source):
            sid = site['site_id'] if record else site['id']
            if sid in candidates or not drawable(shape):
                return
            candidates[sid] = dict(record=record, name=site.get('name_he') or site.get('name'),
                                   kind=site['kind'], shape=shape['type'], geometry=fingerprint(shape),
                                   limit=site.get('limit_he') or site.get('limit', ''), source=source,
                                   digest=site.get('sha') or site.get('source_sha'), object=obj)

        for rid in records:
            for p in self.places.get(rid, ()):
                if not p.get('orientation_only') and not p.get('context_for'):
                    add(p, rid, p['object'], self.atlas['objects'][p['object']]['geometry'], p.get('source_url'))
        # A sibling map can supply candidates, never a final attribution. A reviewed
        # plan may show a cell that was not a separate object of the original vote.
        for sid in sorted({sid for r in records if r in self.places for sid in self.related[r]}):
            f = self.geo['features'].get(sid)
            if f and not (f.get('orientation_only') or f.get('fallback') or f.get('context_for')):
                source = self.geo['sources'].get(f.get('source'), {})
                add(f, '', '', f.get('geometry', {}), f.get('source_url') or source.get('url'))
        # Prefer the cited vote's reference over an alias of the very same geometry.
        seen, unique = set(), {}
        for sid, row in candidates.items():
            if row['geometry'] not in seen:
                unique[sid] = row
                seen.add(row['geometry'])
        payload = dict(city=self.city, key=key, title=title, text=text, sources=sources, candidates=unique)
        payload['revision'] = fingerprint(payload)
        return payload

    def service(self, row, binding):
        """A service point is only an orientation aid for this exact published answer."""
        site = binding.get('site')
        feature = self.geo.get('features', {}).get(site, {})
        source = self.geo.get('sources', {}).get(feature.get('source'))
        geometry = feature.get('geometry', {})
        if (not binding.get('independent') or not source or not row.get('detail', {}).get('sources')
                or not drawable(geometry) or geometry['type'] != 'point'
                or binding.get('revision') != fingerprint([row, feature, source])):
            return {'mode': 'needs_review'}
        return dict(mode='orientation', orientation=True, places=[['', site]], layers=[],
                    note='נקודת התמצאות במוסד. את הכניסה, הנגישות ושעות הפעילות יש לבדוק מול המקום.')

    def addresses(self, answer, review):
        """A reviewed directory address is a point of reference, never a verified entrance."""
        addresses = review.get('addresses')
        citations = {s['sha']: s for part in answer['parts'] if part.get('kind') != 'record_request'
                     for s in part.get('sources', []) if s.get('sha')}
        if (review.get('result') != 'confirmed' or not review.get('independent')
                or not isinstance(addresses, list) or not addresses
                or any(not isinstance(site, dict) or not all(type(site.get(k)) in (int, float)
                       and isfinite(site[k]) for k in ('x', 'y')) for site in addresses)
                or review.get('revision') != fingerprint([answer, addresses])):
            return {'mode': 'needs_review'}
        sites, sources = {}, {}
        for site in addresses:
            ident, sha = site.get('id'), site.get('document')
            if (not ident or ident in sites or not site.get('address') or not site.get('name')
                    or not site.get('source') or sha not in citations or not self.copies.get(sha)):
                return {'mode': 'needs_review'}
            x, y = site['x'], site['y']
            sites[ident] = dict(id=ident, name_he=site['name'], address=site['address'], kind='address',
                                map_symbol=site.get('symbol'), source_url=f'https://www.govmap.gov.il/?c={x},{y}&z=11',
                                geometry=dict(type='point', crs=2039, bounds=[x, y, x, y], wkts=[f'POINT({x} {y})']))
            sources[sha] = dict(sha=sha, title=citations[sha].get('title') or answer['title'],
                                pages=citations[sha].get('pages', []))
        return dict(mode='orientation', orientation=True, document_only=True, places=[['', k] for k in sites],
                    address_sites=sites, sources=list(sources.values()), layers=[],
                    note='הסימונים לפי הכתובות שפורסמו במדריכי השירות וב־GovMap. יש לבדוק כניסה, נגישות ושעות פעילות מול המקום.')

    def layers(self, records):
        rules = self.local['decisions']
        return list(dict.fromkeys(layer for rid in records for layer in rules.get(rid, {}).get('layers', [])
                                  if layer in self.local['labels']))

    def source_location(self, event):
        """The cited GIS export itself can locate a stage, without borrowing a vote's claims."""
        digest = event['source'].get('sha')
        matches = self.provider_sites.get((event['issue'], digest), {})
        if len(matches) != 1:
            return {'mode': 'overview'}
        rid, site = next(iter(matches.values()))
        note = ('תחום התוכנית לפי שכבת התכנון. הגבול אינו מעיד על היתר בנייה או על ביצוע עבודות.'
                if site['kind'] == 'plan' else 'סימון ממקור המפה של השלב. המיקום משמש להתמצאות בלבד.')
        return dict(mode='orientation', places=[[rid, site['site_id']]], layers=[], note=note,
                    source_stage=event['id'], orientation=True,
                    sources=[dict(sha=digest, title=event['source_title'], pages=event['pages'])])

    def context(self, records, *, compare=False):
        """A citation can locate its own vote. It cannot identify a component in a package."""
        groups = []
        records = dict.fromkeys(records)
        for rid in records:
            if rid not in self.places:
                return {'mode': 'needs_review'}
            sites = [p for p in self.places[rid] if not p.get('context_for')]
            main = [p for p in sites if not p.get('orientation_only')]
            groups.append({p['object']: (rid, p) for p in main or sites})
        if not any(groups):
            # A missing site named in the source is different from a decision
            # covering the whole town. Keep the former in the review queue.
            gap = any(self.atlas['record_info'].get(rid, {}).get('finding') == 'evidence_gap'
                      for rid in records)
            return {'mode': 'needs_review' if gap else 'overview'}
        shared = set(groups[0]).intersection(*groups[1:])
        if len(shared) == 1:
            places = [group[next(iter(shared))] for group in groups]
        elif compare and len(groups) > 1:
            # Show *only* the documented, unambiguous locations and report the
            # denominator. A town-wide vote cannot erase another vote's site.
            places = [next(iter(group.values())) for group in groups if len(group) == 1]
            if not places or any(p.get('orientation_only') for _, p in places):
                return {'mode': 'needs_review'}
        else:
            return {'mode': 'needs_review'}
        mode = 'comparison' if len({p['object'] for _, p in places}) > 1 else 'reference'
        if any(p.get('orientation_only') for _, p in places):
            mode = 'orientation'
        layers = [] if mode == 'orientation' else self.layers(rid for rid, _ in places)
        return dict(mode=mode, places=[[rid, p['site_id']] for rid, p in places],
                    coverage=[len(places), len(groups)], layers=layers)

    def selection_digest(self, review):
        """Detect a changed selection or background even when the question did not change."""
        fields = {key: review.get(key) for key in
                  ('revision', 'focus', 'context', 'independent', 'adjudication', 'result')}
        if review.get('context'):
            fields['background'] = self.local['objects'].get(review['context'])
        return fingerprint(fields)

    def reviewed(self, key, review):
        packet = self.packet(key)
        focus = review.get('focus')
        context = review.get('context')
        if not isinstance(focus, list) or (context is not None and not isinstance(context, str)):
            return {'mode': 'needs_review'}
        ids = focus + ([context] if context else [])
        candidates = packet['candidates']
        if (review.get('result') not in ('confirmed', 'corrected') or not review.get('independent')
                or review.get('selection_digest') != self.selection_digest(review)
                or (review['result'] == 'corrected' and not review.get('adjudication'))
                or review.get('revision') != packet['revision'] or not packet['sources']
                or not all(s.get('sha') and self.copies.get(s['sha']) for s in packet['sources'])
                or (not focus and context) or not all(isinstance(s, str) and s in candidates for s in ids)
                or len(set(ids)) != len(ids)):
            return {'mode': 'needs_review'}
        if not focus:
            return {'mode': 'overview'}
        places = [[candidates[s]['record'], s] for s in focus]
        # These sources support the answer as a whole. Do not attribute every
        # page of every document to each individual marker in a comparison.
        titles = {}
        if key.startswith('question:'):
            answer = self.answers[key.split(':', 1)[1]]
            titles = {s.get('sha'): s.get('title') for p in answer['parts'] for s in p.get('sources', [])}
        sources = {}
        for s in packet['sources']:
            event = self.events.get(s.get('event'), {})
            title = titles.get(s['sha']) or event.get('source_title') or packet['title']
            source = sources.setdefault(s['sha'], dict(sha=s['sha'], title=title, pages=[]))
            source['pages'] = sorted(set(source['pages']).union(s['pages']))
        result = dict(mode='reviewed', revision=packet['revision'], places=places, layers=[],
                      sources=list(sources.values()))
        if any(candidates[s]['shape'] == 'point' for s in focus):
            result['orientation'] = True
        if key.startswith('stage:'):
            # A reviewed parcel can be shared by several filings. Link the
            # selected document, never a sibling vote used to find the shape.
            result['document_only'] = True
        if review.get('note'):
            result['note'] = review['note']
        if review.get('labels'):
            result['labels'] = {s: review['labels'][s] for s in focus if s in review['labels']}
        if context:
            parent = candidates[context]
            if parent['shape'] != 'polygon':
                return {'mode': 'needs_review'}
            # Use the approved city's adjacency list and an exact provider ID.
            # Other plans overlapping these cells remain optional in the drawer.
            item = self.local['objects'].get(context)
            if (not item or not drawable(item.get('geometry', {})) or item['geometry']['type'] != 'polygon'
                    or item.get('layer') not in self.local['labels']
                    or not all(context in self.local['near'].get(s, {}).get(item['layer'], []) for s in focus)):
                return {'mode': 'needs_review'}
            result.update(context=context, context_record=parent['record'], layers=[item['layer']])
        return result

    def compose(self, scenarios, reviews):
        stories = {}
        def stage_key(ident):
            return 'stage:' + ident
        for rid, event in self.records.items():
            sites = [p for p in self.places.get(rid, []) if not p.get('context_for')]
            primary = [p for p in sites if not p.get('orientation_only')]
            finding = self.atlas['record_info'].get(rid, {}).get('finding')
            mode = ('decision' if primary else 'orientation' if sites else
                    'overview' if rid in self.places and finding != 'evidence_gap' else 'needs_review')
            stories['record:' + rid] = dict(mode=mode, places=[[rid, p['site_id']] for p in primary or sites],
                                             layers=self.layers([rid]) if primary else [], stage=event['id'])
        for eid, event in self.events.items():
            rid = event.get('record')
            key = stage_key(eid)
            if key in reviews:
                story = self.reviewed(key, reviews[key])
            elif rid in self.records and self.records[rid]['id'] == eid:
                story = stories['record:' + rid]
            elif rid:
                story = {'mode': 'needs_review'}
            elif len(self.stage_maps[eid]) == 1:
                m = next(iter(self.stage_maps[eid].values()))
                story = dict(mode='map', id=m['id'], background_title=m['title'])
            else:
                story = self.source_location(event)
                if self.stage_maps[eid] and story['mode'] == 'overview':
                    story = {'mode': 'needs_review'}
            stories[key] = dict(story, stage=eid, date=event.get('display_date', ''))
        for ident, issue in self.issues.items():
            # A project can end on a report rather than another vote. Its overview
            # may then locate its history. Never borrow that history for a stage.
            lead = stories.get(stage_key(issue['latest']), {'mode': 'overview'})
            if lead['mode'] == 'overview' and not self.events.get(issue['latest'], {}).get('record'):
                history = [self.events[e]['record'] for e in issue.get('history_stages', ())
                           if e in self.events and self.events[e].get('record')]
                lead = self.context(history, compare=True)
            stories['project:' + ident] = lead
        for ident, answer in self.answers.items():
            key = 'question:' + ident
            interest = self.atlas.get('interest', {}).get(ident, {})
            matches = self.direct[ident]
            if interest.get('places'):
                story = {'mode': 'interest', 'id': ident}
            elif key in reviews:
                review = reviews[key]
                story = self.addresses(answer, review) if 'addresses' in review else self.reviewed(key, review)
            elif len(matches) == 1:
                m = matches[0]
                story = {'mode': 'map', 'id': m['id']}
                if m['title'] != answer['title']:
                    story['background_title'] = m['title']
            else:
                cited = self.cited(answer)
                story = self.context(cited, compare=True)
                if not cited:
                    # An answer can explicitly compare sites in two different
                    # projects, e.g. an existing building and a proposed site.
                    linked = dict.fromkeys(e for part in answer['parts'] if part.get('kind') != 'record_request'
                                           for e in part.get('refs', [])
                                           if stories.get(stage_key(e), {}).get('source_stage'))
                    if linked:
                        refs = [stories[stage_key(e)] for e in linked]
                        locations = [s['places'][0] for s in refs]
                        labels = {sid: self.events[e]['heading'] for (_, sid), e in zip(locations, linked)}
                        note = 'להתמצאות בלבד. מוצגים רק המקומות שתועדו במקורות המפה המקושרים.'
                        story = dict(mode='orientation', places=locations, layers=[], labels=labels,
                                     orientation=True, source_stages=list(linked),
                                     sources=[s['sources'][0] for s in refs],
                                     note=note if len(refs)>1 else note+' '+next(iter(labels.values())))
                if matches and story['mode'] == 'overview':
                    story = {'mode': 'needs_review'}
            stories[key] = story
        for row in self.menu:
            key = row['kind'] + ':' + row['id']
            if row.get('detail', {}).get('awaiting_source_review'):
                stories[key] = {'mode': 'needs_review'}
            elif row['kind'] == 'service-question' and key in reviews:
                stories[key] = self.service(row, reviews[key])
            elif row['kind'] == 'map-question':
                stories[key] = ({'mode': 'map', 'id': row['id']} if row['id'] in self.maps
                                else {'mode': 'needs_review'})
            elif row['kind'] == 'renter-question':
                renter = next((r for r in self.geo['renters'] if r['id'] == row['id']), {})
                links = renter.get('related', [])
                linked = self.maps.get(links[0]) if len(links) == 1 else None
                stories[key] = (dict(mode='map', id=linked['id'], background_title=linked['title']) if linked
                                else {'mode': 'needs_review' if links else 'overview'})
            elif row['kind'] == 'question' and key not in stories:
                stories[key] = {'mode': 'needs_review'}
            elif row['kind'] != 'question':
                stories[key] = self.context(row['records'], compare=row['kind'] == 'comparison-question')
        for scenario in scenarios:
            if scenario['municipality_id'] != self.city:
                continue
            question = scenario.get('reviewed_question_id')
            records = [e['episode_id'] for e in scenario['events']]
            if question:
                answer = self.answers.get(question)
                story = (stories['question:' + question] if answer and set(self.cited(answer)) == set(records)
                         else {'mode': 'needs_review'})
            else:
                story = dict(self.context(records, compare=True), members=records)
            stories['scenario:' + scenario['id']] = story
        return stories


def compose(geography, timeline, collection, versions=None, *, directory=None):
    """Called once at edition build, or on loading an older, immutable local snapshot."""
    if not geography.get('local_map') or not geography.get('decision_places', {}).get('records'):
        return {}
    city = geography['city']
    directory = directory if directory is not None else Path(__file__).parent / 'local_sources'
    slug = city.removeprefix('municipality-')
    if not slug or slug in ('.', '..') or Path(slug).name != slug:
        raise ValueError('Invalid map municipality')
    bindings = directory / slug / 'map-stories.json'
    reviews = {}
    data = {}
    if bindings.exists():
        data = json.loads(bindings.read_bytes())
        if data['city'] != city:
            raise ValueError('Map reviews belong to another municipality')
        reviews = data['reviews']
    index = StoryIndex(geography, timeline, versions)
    stories = index.compose(collection['topic_graph']['scenarios'], reviews)
    # Navigation between already published maps is separate from evidence.
    # A suggested comparison must never resolve an ambiguous location.
    guides = []
    for guide in data.get('guides', []):
        maps = [mid for mid in guide['maps'] if mid in index.maps and not index.maps[mid].get('choices')]
        guides.append(dict(guide, maps=maps))
    overlaps = {}
    for mid, item in data.get('overlaps', {}).items():
        mapping = index.maps.get(mid)
        if not mapping or mapping.get('features') != item['features']:
            continue
        features = [geography['features'][sid] for sid in item['features']]
        if item['digest'] == fingerprint([features, item['parts']]):
            overlaps[mid] = item['parts']
    # Offer an explicit project view only when every decision in the
    # history identifies the same single object. Keep the stage untouched.
    backgrounds = {}
    for issue, records in index.by_issue.items():
        locations = []
        for rid in records:
            story = stories['record:' + rid]
            if story['mode'] != 'decision' or len(story['places']) != 1:
                break
            site = story['places'][0][1]
            locations.append(next(p['object'] for p in index.places[rid] if p['site_id'] == site))
        if len(locations) == len(records) and len(set(locations)) == 1:
            backgrounds[issue] = [index.records[rid]['id'] for rid in records]
    geography['map_guides'] = dict(groups=guides, overlaps=overlaps, backgrounds=backgrounds)
    return stories
