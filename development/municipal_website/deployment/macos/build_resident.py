"""Export an isolated resident release from an existing reviewed preview."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from urllib.parse import parse_qs, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

sys.path[:0] = [str(Path(__file__).resolve().parents[i]) for i in (1, 3)]
from macos import resident_content
from macos.resident_catalog import SOURCE_EXTENSIONS
from macos.manage import LOOKUPS, REVIEWED, check_lookups, reviewed_environment, snapshot_id
from municipal_intelligence_refresh.resident_geography.local_maps import read_edition
from municipal_intelligence_refresh.resident_geography.map_stories import compose as compose_map_stories
from municipal_website import reader_relationships as relationships
import packing_parity
from readiness import question_coverage

CITY = 'municipality-katzrin'
CITY_NAME = 'Katzrin'
PUBLIC_HOSTS = {'katsrin.com', 'www.katsrin.com'}
PUBLIC_LINK_HOSTS = PUBLIC_HOSTS | {
    'katsrin.co.il', 'www.gov.il', 'www.govmap.gov.il', 'mavat.iplan.gov.il', 'apps.land.gov.il',
    'kazrin.agronplus.org', 'education.metropolinet.co.il', 'www.golan.org.il',
    'www.yad2.co.il', 'realta.co.il',
}
PUBLIC_MAP_ARCHIVE_PATHS = {
    'www.over.org.il': re.compile(r'/api/versions/[0-9a-f-]{36}/download/_geojson'),
    'gtfs.mot.gov.il': re.compile(r'/gtfsfiles/israel-public-transportation\.zip'),
}
RECORDED = Path('/Users/igor/Desktop/projects/DocSegmantation')
WEB = Path('development/municipal_website')
MACOS = WEB / 'deployment/macos'
EVENT_MAP = Path('development/municipal_intelligence_refresh/resident_geography/local_sources/katzrin/event-layers.json')
READER = Path('development/municipal_reader')
EVENT_MAP_SOURCE_HOSTS = {'ags.iplan.gov.il', 'apps.land.gov.il', 'data.gov.il', 'www.gov.il',
                          'www.govmap.gov.il', 'www.over.org.il'}
EVENT_MAP_SOURCE_PARAMETERS = {
    'app', 'bbox', 'count', 'f', 'ma', 'outFields', 'outputFormat', 'outSR', 'q',
    'request', 'resource_id', 'resultRecordCount', 'returnGeometry', 'service',
    'srsName', 'typeNames', 'version', 'where',
}
CORPUS = Path('municipal_data/database/corpus.sqlite3')
PILOT = Path('development/municipal_intelligence_refresh/progress_pilot/pilot.sqlite3')
SNAPSHOT = Path('development/municipal_intelligence_refresh/archive/stage6/data/catalog.sqlite3')
CATALOG_FIELDS = ('catalog_title', 'publisher_title', 'catalog_date', 'catalog_year_strings',
                  'publisher_context', 'source_capture_type', 'discovery_category')
INTERNAL_KEYS = {'original_path', 'source_path', 'review_ref', 'review_refs', 'review_basis',
                 'validation_record_id', 'research_search', 'local_search', 'database_sha256',
                 'collection_sha256', 'file', 'copy', 'export_path'}


def load(path):
    return json.loads(path.read_bytes())


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n')


def sha(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def read_db(path):
    database = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    database.row_factory = sqlite3.Row
    return closing(database)


def publisher(url):
    parsed = urlsplit(url or '')
    return (parsed.scheme == 'https' and parsed.netloc in PUBLIC_HOSTS and
            parsed.hostname in PUBLIC_HOSTS)


def official_file(source, saved, digest):
    registered = Path(saved)
    if registered.is_relative_to(RECORDED):
        registered = source / registered.relative_to(RECORDED)
    expected = source / 'municipal_data/sources'
    path = registered.resolve()
    if (not path.is_relative_to(expected) or path.parent.name != 'originals'
            or not path.is_file() or sha(path) != digest):
        return None
    return path


def prepare_corpus(source, resident, additions, approvals=None):
    rows = {}
    with read_db(source / SNAPSHOT) as pinned:
        members = {tuple(row) for row in pinned.execute(
            'SELECT id,sha256 FROM documents WHERE municipality=?', (CITY_NAME,))}
    with read_db(source / CORPUS) as live, closing(sqlite3.connect(resident / 'corpus.sqlite3')) as out:
        urls = defaultdict(set)
        for ident, url in live.execute('SELECT document_id,url FROM source_urls'):
            if publisher(url):
                urls[ident].add(url)
        out.executescript("""
            CREATE TABLE documents(id TEXT PRIMARY KEY, municipality TEXT, source_path TEXT,
                sha256 TEXT, media_type TEXT, retrieval_status TEXT, metadata_json TEXT);
            CREATE TABLE source_urls(document_id TEXT, url TEXT);
            CREATE TABLE pages(document_id TEXT, page INTEGER, raw_text TEXT, PRIMARY KEY(document_id,page));
        """)
        with ZipFile(resident / 'official-sources.zip', 'x', ZIP_DEFLATED, compresslevel=3) as archive:
            for row in live.execute("""SELECT d.*,f.media_type FROM documents d
                    JOIN document_formats f ON d.id=f.document_id WHERE d.municipality=?
                    AND f.media_type IN ('text/html','application/pdf') ORDER BY d.id""", (CITY_NAME,)):
                ident, digest = row['id'], row['sha256']
                if approvals is not None and approvals.get(ident) != digest:
                    continue
                if (not re.fullmatch(r'doc-[0-9a-f]{20}', ident) or
                        row['retrieval_status'].startswith(('sealed','excluded'))):
                    continue
                meta = json.loads(row['metadata_json'])
                associated = urls[ident] | {url for url in (meta.get('source_url'), meta.get('final_url'))
                                           if publisher(url)}
                # The already-reviewed late addition is identified by its provenance:
                # the file in the verified reference preview has official publisher
                # metadata and exact decision evidence, even if no catalog URL row exists.
                if not associated or ((ident, digest) not in members and (ident, digest) not in additions):
                    continue
                file = official_file(source, row['source_path'], digest)
                if not file:
                    continue
                with file.open('rb') as original:
                    if row['media_type'] == 'application/pdf' and original.read(5) != b'%PDF-':
                        continue
                name = ident + ('.pdf' if row['media_type'] == 'application/pdf' else '.html')
                meta = {key: meta[key] for key in CATALOG_FIELDS if key in meta}
                meta['catalog_title'] = meta.get('catalog_title') or meta.get('publisher_title') or file.stem
                archive.write(file, name)
                rows[ident] = {'sha256': digest, 'urls': sorted(associated), 'mime': row['media_type']}
                out.execute('INSERT INTO documents VALUES (?,?,?,?,?,?,?)',
                            (ident, CITY_NAME, name, digest, row['media_type'],
                             row['retrieval_status'], json.dumps(meta, ensure_ascii=False)))
                out.executemany('INSERT INTO source_urls VALUES (?,?)',
                                ((ident, url) for url in sorted(associated)))
                out.executemany('INSERT INTO pages VALUES (?,?,?)', live.execute(
                    'SELECT document_id,page,raw_text FROM pages WHERE document_id=?', (ident,)))
        out.commit()
        if out.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise ValueError('Resident corpus did not pass its SQLite integrity check')
    return rows


def portable(value):
    """Drop private provenance pointers while retaining the reviewed display wording."""
    if isinstance(value, dict):
        cleaned = {key: portable(item) for key, item in value.items()
                   if key not in INTERNAL_KEYS and not key.startswith(('/Users/', '/private/', 'file:'))}
        for source, public in zip(value.get('map_sources', []), cleaned.get('map_sources', [])):
            # Keep the stable publisher archive URL without carrying local paths or signed links.
            url = urlsplit(source.get('copy') or '')
            allowed = PUBLIC_MAP_ARCHIVE_PATHS.get(url.netloc)
            if url.scheme == 'https' and allowed and allowed.fullmatch(url.path) and not (url.query or url.fragment):
                public['copy'] = source['copy']
        return cleaned
    if isinstance(value, list):
        return [portable(item) for item in value]
    if isinstance(value, str):
        if re.search(r'/Users/|/private/var/|file://|https?://(?:localhost|127\.0\.0\.1)(?::|/)', value):
            return ''
    return value


def portable_event_atlas(atlas):
    """Keep reviewed links for event map layers."""
    cleaned = portable(atlas)
    for ident, row in atlas['objects'].items():
        if row['layer'] not in atlas.get('event_layers', {}) or not row.get('copy'):
            continue
        link = urlsplit(row['copy'])
        if (link.scheme != 'https' or link.netloc not in EVENT_MAP_SOURCE_HOSTS
                or not set(parse_qs(link.query, keep_blank_values=True)) <= EVENT_MAP_SOURCE_PARAMETERS):
            raise ValueError(f'Event map source is outside the approved publisher routes: {ident}')
        cleaned['objects'][ident]['copy'] = row['copy']
    return cleaned


def by_id(table):
    return {row['id']: row for row in table}


def keys(table, allowed):
    return {key: value for key, value in table.items() if key in allowed}


def source_link(doc, pages=()):
    return '/context-api/corpus-source/' + doc + (f'#page={pages[0]}' if pages else '')


def archived_link(href, ids_by_sha, pages=()):
    url = urlsplit(href)
    if url.path != '/source' or url.hostname not in ('127.0.0.1', 'localhost'):
        return None
    doc = ids_by_sha.get(parse_qs(url.query).get('id', [''])[0])
    page = re.fullmatch(r'page=(\d+)', url.fragment)
    return source_link(doc, [page[1]] if page else pages) if doc else None


def context_cards(rows, ids_by_sha):
    result = []
    for row in rows:
        references = []
        for reference in row['references']:
            target = archived_link(reference['href'], ids_by_sha, reference.get('pages', []))
            if target is None:
                break
            references.append({**reference, 'href': target})
        else:
            if references:
                result.append({**row, 'references': references})
    return result


def place_citations(records, archive):
    for features in records.values():
        for feature in features:
            if 'role_links' not in feature:
                continue
            links = []
            for link in feature['role_links']:
                href = link['href']
                if urlsplit(href).hostname in ('127.0.0.1', 'localhost'):
                    href = archived_link(href, archive)
                    if href is None:
                        continue
                links.append({**link, 'href': href})
            feature['role_links'] = links


def evidence_documents(sources, versions):
    """A replacement may stand in for decision pages only with a page-preserving receipt."""
    documents = {row['sha256']: ident for ident, row in sources.items() if row['mime'] == 'application/pdf'}
    for original, version in versions.items():
        receipt = version['provenance']
        if (receipt['kind'] == 'publisher_page_render' and receipt['publisher_sha256'] == original
                and documents.get(version['sha256']) == version['document_id']):
            documents.setdefault(original, version['document_id'])
    return documents


def story_visible(row, events, question_ids):
    # Some reviewed cross-topic stories are supported by a saved answer
    # alone. Never treat a filtered-out event as an event-free story.
    return bool(events or (not row['events'] and row.get('reviewed_question_id') in question_ids))


def presentation(raw, sources, versions=None, question_ids=()):
    ids_by_sha = evidence_documents(sources, versions or {})
    archive = {item['sha256']: ident for ident, item in sources.items()}
    for original, version in (versions or {}).items():
        archive.setdefault(original, version['document_id'])
    evidence = by_id(raw['evidence'])
    aliases = {ident: ids_by_sha[item['document_sha256']] for ident, item in evidence.items()
               if item['document_sha256'] in ids_by_sha}
    records = [row for row in raw['episodes'] if row['municipality_id'] == CITY
               and row['evidence_ids'] and all(ident in aliases for ident in row['evidence_ids'])]
    ids = set(by_id(records))
    seen = {ident for row in records for ident in row['evidence_ids']}
    visible_evidence = [{**evidence[ident], 'source_urls': sources[aliases[ident]]['urls'],
                         'document_sha256': sources[aliases[ident]]['sha256']}
                        for ident in sorted(seen)]
    graph = raw['topic_graph']
    relationships.complete_topics(graph)
    stories = []
    for row in graph['scenarios']:
        if row['municipality_id'] != CITY:
            continue
        events = [event for event in row['events'] if event.get('episode_id') in ids
                  and all(i in seen for i in event.get('evidence_ids', []))]
        if story_visible(row, events, question_ids):
            stories.append({**row, 'events': events, 'links': [], 'research_case_id': None})
    story_ids = set(by_id(stories))
    records_he = raw['hebrew_presentation']
    he = {'municipalities': keys(records_he['municipalities'], {CITY}),
          'records': keys(records_he['records'], ids), 'statuses': records_he['statuses'],
          'stories': keys(records_he['stories'], story_ids),
          'qualifiers': {}, 'prior_events': {}}
    assignment_rows = [row for row in graph['assignments'] if row['episode_id'] in ids]
    topics = {i for row in assignment_rows for i in row['topic_ids']} | {
        i for story in stories for i in story['topic_ids']}
    nodes = by_id(graph['nodes'])
    parents = list(topics)
    for ident in parents:
        # Preserve the whole path to the category, not just the leaf.
        parent = nodes[ident].get('parent_id')
        if parent and parent not in topics:
            topics.add(parent)
            parents.append(parent)
    selected_claims = {i for row in records for i in row['claim_ids']}
    claims = [row for row in raw['claims'] if row['id'] in selected_claims and row['episode_id'] in ids]
    if set(by_id(claims)) != selected_claims:
        raise ValueError('A resident decision refers to a missing claim')
    linked = {}
    for ident, profile in keys(raw['resident_decision_context'], ids).items():
        links = [row for row in profile['links'] if row.get('other') in ids]
        linked[ident] = {**profile, 'links': links,
                         'context_documents': context_cards(profile.get('context_documents', []), archive),
                         'related_documents': [row for row in profile.get('related_documents', [])
                                               if row.get('document_id') in sources]}
    retained = {'schema_version': raw['schema_version'],
                'municipalities': [{**row, 'corpus_municipality':CITY, 'source_count':len(sources)}
                                   for row in raw['municipalities'] if row['id'] == CITY],
                'meetings': [row for row in raw['meetings'] if row['id'] in {r['meeting_id'] for r in records}],
                'episodes': records, 'evidence': visible_evidence, 'claims': claims, 'uncertainties': [],
                'topic_graph': {'nodes': [{k:n[k] for k in ('id','kind','label','label_he','parent_id','aliases','municipality_id')
                                           if k in n and (k != 'municipality_id' or n[k])} for n in graph['nodes'] if n['id'] in topics],
                                'assignments': assignment_rows,
                                'scenarios': stories},
                'item_source_passages': {'views': keys(raw['item_source_passages']['views'],
                                                        {'record:' + i for i in ids}),
                                         'presentation_corrections': keys(raw['item_source_passages']['presentation_corrections'],
                                                                           {'record:' + i for i in ids})},
                'source_highlights': {'items': keys(raw['source_highlights']['items'], seen)},
                'hebrew_presentation': he,
                'resident_context_cities': [CITY], 'resident_decision_context': linked,
                'resident_city_questions': {}, 'citizen_questions': [], 'context_research': None,
                'research_mode': {'enabled': True, 'live_research': False, 'expanded_corpus': False},
                'question_subjects': keys(raw['question_subjects'], {CITY})}
    return portable(retained), keys(aliases, seen), ids_by_sha


def timeline(raw, ids, docs):
    issue_ids = {row['id'] for row in raw['issues'] if row['city'] == CITY}
    events = {ident: {**event, 'source': dict(event['source'])} for ident, event in raw['events'].items() if
              event['issue'] in issue_ids and event.get('source', {}).get('sha') in docs}
    for row in events.values():
        row['source']['viewer_url'] = source_link(docs[row['source']['sha']], row['pages'])
    records = [r for r in raw['records'] if r['issue'] in issue_ids and r['milestone'] in events
               and (not r['original_live'] or r['id'] in ids)]
    tids = set(by_id(records))
    # A missing latest source blocks full parity. Preserve the earlier sourced
    # milestones so a held candidate can still be inspected and repaired.
    retained = defaultdict(list)
    for event in events.values():
        if event['record'] is None or event['record'] in tids:
            retained[event['issue']].append(event)
    retained_ids = {event['id'] for group in retained.values() for event in group}
    issues = []
    for row in raw['issues']:
        available = retained[row['id']]
        if row['id'] not in issue_ids or row['seed'] not in tids or not available:
            continue
        # The reviewed latest stage can be shared with another timeline.
        if row['latest'] not in retained_ids or (row['latest'] not in {event['id'] for event in available}
                                                  and row['latest'] not in row.get('history_stages', [])):
            latest = max(available, key=lambda event: (event['seq'], event['id']))
            row = {**row, 'latest': latest['id']}
        issues.append(row)
    keep = set(by_id(issues))
    # A cited audit or other source can belong to a retained issue without
    # representing a council record of its own.
    events = {i: row for i, row in events.items() if row['issue'] in keep
              and (row['record'] is None or row['record'] in tids)}
    records = [row for row in records if row['issue'] in keep]
    tids = set(by_id(records))
    web = [row for row in raw['web'] if row['issue'] in keep and row['sha'] in docs]
    citation_ids = events.keys() | {'web:' + row['sha'] for row in web}
    # Resident questions can cite sources directly without belonging to an
    # issue. Only a declared issue needs to survive the timeline filter.
    questions = [row for row in raw['questions'] if row['city'] == CITY
                 and (row.get('issue') is None or row['issue'] in keep)
                 and (set(row['citations']) | {ref for part in row['parts'] for ref in part['refs']}) <= citation_ids
                 and all(i in tids for i in row['records'])
                 and all(public_source(source, docs) for part in row['parts'] for source in part.get('sources', []))]
    qids = set(by_id(questions))
    menu = []
    for row in raw['menu_questions']:
        if row['city'] != CITY:
            continue
        detail = {key: value for key, value in row['detail'].items() if key != 'graph_entity'}
        eligible_records = tids if row['kind'] in ('comparison-question', 'service-question') else ids | tids
        row = {**row, 'records': [i for i in row['records'] if i in eligible_records], 'detail': detail}
        if row['kind'] == 'question' and row['id'] not in qids:
            menu.append({**row, 'detail': {'awaiting_source_review': True}})
            continue
        answer_sources = detail.get('sources', [])
        if row['kind'] in ('comparison-question', 'service-question') and (
                not answer_sources or not all(public_source(item, docs) for item in answer_sources)):
            row = {**row, 'detail': {'awaiting_source_review': True}}
        menu.append(row)
    sync_question_links(menu)
    return portable({'cities':[row for row in raw['cities'] if row['id'] == CITY],
                     'issues':issues, 'events':events, 'records':records,
                     'links':[row for row in raw['links'] if row['issue'] in keep and
                              row['src'] in events and row['dst'] in events],
                     'questions':questions, 'web':web, 'menu_questions':menu,
                     'source_copies':docs})


def public_source(source, docs):
    digest = source.get('sha256') or source.get('sha')
    if digest:
        return digest in docs
    # Reviewed link-only service/navigation entries use public publisher URLs.
    url = urlsplit(source.get('url') or '')
    private_params = {'token', 'access_token', 'session', 'api_key', 'apikey'}
    return (url.scheme == 'https' and url.netloc in PUBLIC_LINK_HOSTS
            and not private_params.intersection(key.lower() for key in parse_qs(url.query)))


def sync_question_links(menu):
    """Keep incomplete cards explicit when their supporting answers are filtered out."""
    available = {(row['kind'], row['id']) for row in menu if not row['detail'].get('awaiting_source_review')}
    while True:
        blocked = []
        for row in menu:
            key = row['kind'], row['id']
            if row['kind'] not in ('comparison-question', 'service-question') or key not in available:
                continue
            detail = row['detail']
            links = list(detail.get('parts', []))
            if detail.get('related_question'):
                links.append(detail['related_question'])
            if any(tuple(link) not in available for link in links):
                blocked.append(row)
        if not blocked:
            return
        for row in blocked:
            row['detail'] = {'awaiting_source_review': True}
            available.remove((row['kind'], row['id']))


def resolve_saved_questions(edition, reviewed, approved_hashes):
    """Repair saved cards within an existing resident edition's source and decision scope."""
    existing = by_id(edition['questions'])
    originals = by_id(row for row in reviewed['questions'] if row['city'] == CITY)
    issues, records = by_id(edition['issues']), by_id(edition['records'])
    events, docs = edition['events'], edition['source_copies']
    results = {}
    for entry in edition['menu_questions']:
        ident = entry['id']
        if entry['city'] != CITY or entry['kind'] != 'question' or ident in existing:
            continue
        answer = originals.get(ident)
        additions = {}
        reason = 'Saved answer is absent from the reviewed source'
        if answer is not None:
            reason = 'Related issue or decision falls outside the resident edition'
            if answer['issue'] in issues and set(answer['records']) <= records.keys():
                refs = set(answer['citations']) | {ref for part in answer['parts'] for ref in part['refs']}
                for ref in sorted(refs - events.keys()):
                    event = reviewed['events'].get(ref)
                    if not event or event['issue'] not in issues or event['record'] is not None:
                        continue
                    source = event['source']
                    if source['sha'] in docs:
                        additions[ref] = portable({**event, 'source': {
                            **source, 'viewer_url': source_link(docs[source['sha']], event['pages'])}})
                reason = 'One or more cited events or source files fall outside the resident edition'
                if (refs and refs <= events.keys() | additions.keys()
                        and all((source.get('sha256') or source.get('sha')) in approved_hashes
                                for part in answer['parts'] for source in part.get('sources', []))):
                    edition['questions'].append(portable(answer))
                    events.update(additions)
                    results[ident] = {'status': 'restored', 'sources': sorted(refs)}
                    continue
        entry['detail'] = {'awaiting_source_review': True}
        results[ident] = {'status': 'unavailable', 'reason': reason}
    return results


def guidance(raw, ids, stories):
    return portable({'bindings':keys(raw['bindings'], ids), 'stories':keys(raw['stories'], stories),
                     'records':keys(raw['records'], ids), 'events':{},
                     'status':raw['status'], 'human_ground_truth':False})


def answers(raw, ids, docs):
    sources = {key: {**row, 'local_href':source_link(docs[row['sha256']])}
               for key, row in raw['sources'].items() if row['municipality_id'] == CITY
               and row.get('sha256') in docs}
    values = {key: row for key,row in raw['answers'].items() if row['municipality_id'] == CITY
              and row['sources'] and all(ref['source_id'] in sources for ref in row['sources'])}
    questions = [row for row in raw['questions'] if row['municipality_id'] == CITY
                 and row['answer_id'] in values and all(key in ids for key in row['record_ids'])]
    values = keys(values, {row['answer_id'] for row in questions})
    return portable({'schema_version':raw['schema_version'], 'questions':questions, 'answers':values,
                     'sources':keys(sources, {ref['source_id'] for row in values.values() for ref in row['sources']}),
                     'archive_coverage':keys(raw['archive_coverage'], {CITY}),
                     'document_identities':keys(raw['document_identities'], ids),
                     'human_ground_truth':False})


def stage_code(checkout, site, commit, *, reader=False, unified=False):
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Use the full Git commit ID to package the website')
    git = ['git', '-C', checkout]
    files = subprocess.check_output([*git, 'ls-tree', '--full-tree', '-rz', '--name-only', commit]).decode().split('\0')
    from macos.unified_site import PUBLIC
    selected = []
    for name in files:
        if name.startswith(('development/municipal_unified/', 'development/municipal_resident/')):
            if reader and unified and name in PUBLIC.values():
                selected.append(name)
            continue
        path = Path(name)
        if not name or 'verification' in path.parts or path.is_relative_to(WEB/'weekly'):
            continue
        if path.is_relative_to(READER):
            if reader and (path == READER / 'reader_dashboard.py'
                           or path.is_relative_to(READER / 'site') and path.suffix in {'.js','.css','.html','.svg'}
                           or path.is_relative_to(READER / 'captures') and path.suffix in {'.csv','.png'}):
                selected.append(name)
            continue
        if not (path.suffix == '.py' and path.parts[0] in ('development','municipal_data')
                or path in LOOKUPS or path in (WEB / 'data/reader-relationships.json', WEB / 'data/reader-facts.json',
                    WEB / 'data/reader-pages.json', WEB / 'data/reader-observations.json',
                    WEB / 'data/reader-public-images.json', WEB / 'data/reader-panels.json')
                or path.is_relative_to(MACOS)
                or path == WEB / 'site/local-osm.json'
                or path.is_relative_to(WEB / 'site') and path.suffix in {'.js','.css','.html','.woff2'}
                or name in (str(WEB / 'requirements.txt'), str(EVENT_MAP))
                or path.match('development/municipal_intelligence_refresh/resident_geography/local_sources/*/map-stories.json')
                or name in {'development/municipal_context_map/web/protocol-map.js',
                            'development/municipal_context_map/web/protocol-map.css'}):
            continue
        selected.append(name)
    if not selected:
        raise ValueError(f'Git commit {commit} does not contain website files')
    # Archive the commit itself so local edits cannot leak into the package.
    raw = subprocess.check_output([*git, 'archive', '--format=tar', commit, '--', *selected])
    with tarfile.open(fileobj=BytesIO(raw)) as archive:
        for name in selected:
            member = archive.getmember(name)
            if not member.isfile():
                raise ValueError(f'The committed website file must be a regular file: {name}')
            target = site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source:
                target.write_bytes(source.read())


def stage_govmap(preview, site):
    directory = Path('development/municipal_intelligence_refresh/resident_geography/katzrin/sources')
    target = site / directory
    target.mkdir(parents=True, exist_ok=True)
    for layer in ('17', '18', '22', '143', '330'):
        name = f'govmap-{layer}.json'
        source = preview / directory / name
        if layer in ('22', '143') and not source.is_file():
            continue
        row = load(source)
        link = urlsplit(row['archive'])
        if (row['source'] != f'https://www.govmap.gov.il/?lay={layer}'
                or link.scheme != 'https' or link.netloc != 'www.over.org.il'
                or not re.fullmatch(r'/api/versions/[0-9a-f-]{36}/download/_geojson', link.path)
                or link.query or not isinstance(row['features'], list)):
            raise ValueError(f'Unexpected public provenance for GovMap layer {layer}')
        dump(target / name, portable(row))


def reuse_corpus(package, resident):
    manifest = load(package / 'release.json')
    source = package / 'site/resident'
    for name in ('official-sources.zip', 'corpus.sqlite3', 'publishers.json', 'source-text-cache.zip'):
        item = source / name
        if sha(item) != manifest['files']['resident/' + name]:
            raise ValueError(f'The existing resident archive file changed: {name}')
        target = resident / name
        # A private APFS clone shares identical blocks without sharing mutable
        # files. The fallback also works on non-APFS volumes.
        if sys.platform != 'darwin' or subprocess.run(
                ['/bin/cp', '-c', item, target], capture_output=True).returncode:
            shutil.copyfile(item, target)
        if sha(target) != manifest['files']['resident/' + name]:
            raise ValueError(f'The copied resident archive changed: {name}')
    sources = load(source / 'publishers.json')
    if {ident: row['sha256'] for ident, row in sources.items()} != manifest['citations']:
        raise ValueError('The existing resident catalog differs from its citation manifest')
    return sources


def add_reviewed_excerpts(directory, resident, sources):
    if not directory:
        return
    with (closing(sqlite3.connect(resident / 'corpus.sqlite3')) as db,
          ZipFile(resident / 'official-sources.zip', 'a', ZIP_DEFLATED, compresslevel=3) as archive):
        for entry in load(directory / 'excerpts.json'):
            digest = entry['sha256']
            publisher_digest = entry['publisher_sha256']
            if (not re.fullmatch(r'[0-9a-f]{64}', digest) or not re.fullmatch(r'[0-9a-f]{64}', publisher_digest)
                    or not publisher(entry['url']) or not entry['publisher_pages']):
                raise ValueError('The reviewed excerpt needs its digest, publisher version and exact pages')
            source = directory / (digest + '.pdf')
            with source.open('rb') as stream:
                if stream.read(5) != b'%PDF-' or sha(source) != digest:
                    raise ValueError('The reviewed PDF excerpt differs from the recorded digest')
            ident = 'doc-' + digest[:20]
            if ident in sources:
                raise ValueError(f'The reviewed excerpt already exists: {ident}')
            member = ident + '.pdf'
            archive.write(source, member)
            version = {'publisher_sha256': publisher_digest, 'publisher_pages': entry['publisher_pages']}
            metadata = {'catalog_title': entry['title'], **version}
            db.execute('INSERT INTO documents VALUES (?,?,?,?,?,?,?)',
                       (ident, CITY_NAME, member, digest, 'application/pdf', 'metadata_only', json.dumps(metadata)))
            db.execute('INSERT INTO source_urls VALUES (?,?)', (ident, entry['url']))
            sources[ident] = {'sha256': digest, 'urls': [entry['url']], 'mime': 'application/pdf',
                              'source_version': version}
        db.commit()


def public_parameter(url, key, values):
    if len(values) != 1:
        return False
    value = values[0]
    if key == 'id' and url.netloc == 'data.gov.il' and url.path == '/api/3/action/package_show':
        return re.fullmatch('[a-zA-Z0-9_-]{1,120}', value) is not None
    if key == 'permit':
        return (url.netloc == 'qatzrin.erpgis.co.il' and url.path == '/pub/rtl/VaadaMainPageRishuy'
                and re.fullmatch(r'[0-9]{1,8}-[0-9]{1,4}\.[0-9]{4}', value) is not None)
    if key == 'michrazID':
        return (url.netloc == 'apps.land.gov.il' and url.path == '/MichrazimSite/api/MichrazDetailsApi/Get'
                and re.fullmatch('[0-9]{8}', value) is not None)
    if key == 'lang':
        return value in ('he', 'en', 'ar')
    return (key in {'id', 'serviceCode', 'PageID', 'type', 'catID', 'storeId', 'lay', 'ItemKeyIndex',
                    'RequestId', 'ddeptcode', 'resource_id', 'year'}
            and re.fullmatch('[0-9a-zA-Z-]+', value) is not None)


def add_verified_sources(directory, resident, sources, parity, *, reproducible=False):
    """Import verified publisher copies and identified, reviewed excerpts."""
    if directory is None:
        return
    required = set(parity['required_source_sha256'])
    approved_ids = set(parity['catalog_ids']) | set(parity['approved_additional_catalog_ids'])
    with (closing(sqlite3.connect(resident / 'corpus.sqlite3')) as db,
          ZipFile(resident / 'official-sources.zip', 'a', ZIP_DEFLATED) as archive):
        for row in load(directory / 'sources.json'):
            digest = row['sha256']
            if not re.fullmatch('[0-9a-f]{64}', digest):
                raise ValueError('Invalid source digest')
            version = row.get('source_version')
            ident = row.get('catalogue_id', 'doc-' + digest[:20])
            if 'catalogue_id' in row and (version is None or ident not in parity['catalog_ids']
                                         or ident != 'doc-' + version['replaces_sha256'][:20]):
                raise ValueError(f'Invalid catalogue identity for a source version: {ident}')
            if ident not in approved_ids and digest not in required:
                raise ValueError(f'Unexpected source outside the reviewed edition: {ident}')
            url = urlsplit(row['url'])
            fmt = row['format']
            # Reviewed directory URLs can carry a public search identifier,
            # but a saved session or access token never belongs in the package.
            public_query = parse_qs(url.query, keep_blank_values=True, strict_parsing=True)
            if (fmt not in SOURCE_EXTENSIONS.values() or url.scheme != 'https' or not url.hostname
                    or url.netloc != url.hostname or url.fragment
                    or not all(public_parameter(url, key, values) for key, values in public_query.items())):
                raise ValueError(f'Invalid verified publisher source: {ident}')
            member = ident + '.' + fmt
            path = directory / (digest + '.' + fmt)
            body = path.read_bytes()
            magic = {'pdf': b'%PDF-', 'jpg': b'\xff\xd8\xff', 'png': b'\x89PNG\r\n\x1a\n',
                     'xlsx': b'PK\x03\x04'}
            if sha(path) != digest or (fmt in magic and not body.startswith(magic[fmt])):
                raise ValueError(f'Publisher copy differs from reviewed source: {ident}')
            if ident in sources:
                if sources[ident]['sha256'] != digest:
                    raise ValueError(f'Conflicting resident source: {ident}')
                continue
            mime = next(kind for kind, extension in SOURCE_EXTENSIONS.items() if extension == fmt)
            metadata = {'catalog_title': row['title']}
            if 'publisher_record_id' in row:
                metadata['publisher_record_id'] = row['publisher_record_id']
            if version is not None:
                kind = version.get('kind')
                proof = 'review_receipt_sha256' if kind == 'reviewed_public_summary' else 'publisher_sha256'
                if (set(version) != {proof, 'replaces_sha256', 'kind'}
                        or not all(re.fullmatch('[0-9a-f]{64}', version[key])
                                   for key in (proof, 'replaces_sha256'))
                        or kind not in {'publisher_text_excerpt', 'publisher_geojson_subset',
                                        'publisher_text_view', 'publisher_image_render',
                                        'publisher_original', 'publisher_structured_data', 'publisher_page_render',
                                        'reviewed_public_summary'}):
                    raise ValueError(f'Invalid source version provenance: {ident}')
                metadata['source_version'] = version
            # A private rebuild must not depend on the clock at insertion.
            archive.writestr(ZipInfo(member) if reproducible else member, body, compress_type=ZIP_DEFLATED)
            db.execute('INSERT INTO documents VALUES (?,?,?,?,?,?,?)',
                       (ident, CITY_NAME, member, digest, mime, 'metadata_only', json.dumps(metadata)))
            db.execute('INSERT INTO source_urls VALUES (?,?)', (ident, row['url']))
            sources[ident] = {'sha256': digest, 'mime': mime, 'urls': [row['url']]}
            if version is not None:
                sources[ident]['source_version'] = version
        db.commit()


def recite_timeline(timeline, replacements, sources):
    by_hash = {row['sha256']: row for row in sources.values()}
    eligible = {old: row for old, row in replacements.items()
                if row['new_sha256'] in by_hash
                and row['publisher_url'] in by_hash[row['new_sha256']]['urls']}

    def update(value):
        if isinstance(value, list):
            return [update(item) for item in value]
        if isinstance(value, dict):
            updated = {key: update(item) for key, item in value.items()}
            for key in ('sha', 'sha256'):
                replacement = eligible.get(value.get(key))
                if replacement:
                    updated[key] = replacement['new_sha256']
                    for field in ('url', 'original_url'):
                        if field in updated:
                            updated[field] = replacement['publisher_url']
                    if 'format' in updated:
                        mime = by_hash[replacement['new_sha256']]['mime']
                        updated['format'] = SOURCE_EXTENSIONS[mime]
                    if 'viewer_url' in updated:
                        updated['viewer_url'] = ''
            return updated
        if isinstance(value, str) and value.startswith('web:') and value[4:] in eligible:
            return 'web:' + eligible[value[4:]]['new_sha256']
        return value

    return update(timeline)


def attach_research_index(source, resident, web_records=None):
    """Only attach an offline index matching this exact resident edition."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import cloud_preview
    import research_index
    target = resident.resolve() / 'research.sqlite3'
    shutil.copyfile(source, target)
    with closing(sqlite3.connect(target.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        (raw,), = db.execute('SELECT data FROM settings').fetchall()
        settings = json.loads(raw)
        if (settings['signature'] != research_index.signature(resident, CITY)
                or settings['encoder'] != cloud_preview.DIGESTS[cloud_preview.ENCODER]
                or db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]):
            raise ValueError('Research index does not match the release or pinned encoder')

    if web_records:
        # Revalidate reviewed excerpts against the new archive. Never import
        # a local admin queue, private desk export or an older hints database.
        import enrichment
        import enrichment_review
        with closing(enrichment.connect(target, parity=resident / 'packing-parity.json',
                                        web_records=web_records)) as db:
            enrichment_review.build(db, resident / 'reviewed-search.sqlite3')


def attach_official_web(root, resident, key=None):
    """Project independently reviewed HTML into inert, self-contained public evidence."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import official_web as web
    import research_index
    def allowed(url):
        parsed = urlsplit(url)
        return publisher(url) and not parsed.fragment and all(
            public_parameter(parsed, k, values)
            for k, values in parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True).items())

    with read_db(resident.resolve() / 'research.sqlite3') as db:
        signature = json.loads(db.execute('SELECT data FROM settings').fetchone()[0])['signature']
    web.check(signature == research_index.signature(resident, CITY), 'Different research edition')
    fingerprint = web.digest(web.encoded(signature))
    key = key or load(root / 'current.json')['active']
    release = web.load_release(root, key, fingerprint, CITY, verify=True)
    queue = load(root / 'queue.json')
    rows = {(r['key'], r['sha']): r for r in queue['history'] if r['change'] != 'decoration'}
    copies = resident / 'web-copies'
    copies.mkdir()
    pages = []
    for page in release['pages']:
        proof = queue['reviews'][page['key']]
        row = rows[page['key'], page['sha']]
        checked = web.version(root, row, proof)
        web.check(all(checked[k] == page[k] for k in
                      ('doc','city','title','url','final_url','meaning','terms','blocks','proof','dates')),
                  'Unverified web content')
        web.check(not page['conflict'] and allowed(page['url'])
                  and allowed(page['final_url']), 'Conflicting or restricted web source')
        raw = web.verified_object(root, page['sha']).read_bytes()
        text = web.content(raw, page['final_url'])['text']
        if re.search(r'(?i)(?:[?&](?:nonce|_wpnonce|password|token|access_token|signature|key)=|file://|/Users/)', text):
            raise ValueError('Private link in web evidence')
        copy = (page['title']+'\n'+page['final_url']+'\n\n'+text+'\n').encode()
        digest = web.digest(copy)
        (copies / (digest+'.txt')).write_bytes(copy)
        public = {k: page[k] for k in ('city','title','url','final_url','meaning','retrieved',
                                       'dates','active','blocks','terms')}
        pages.append(dict(public, sha=digest, doc='doc-'+digest[:20], original_sha=page['sha'],
                          receipt=proof['review_digest']))
    dump(resident / 'official-web.json', dict(format=1, signature=fingerprint, city=CITY,
                                              pages=pages, hidden=release['hidden']))


def attach_questions(site, manifest, path, reference):
    """Only an unchanged subset of the committed questions and source-bound answers."""
    catalogue = load(path)
    originals = {c['id']:c for c in reference['cards']}
    if set(catalogue)!={'cards','snapshot','inputs'} or catalogue['snapshot']!=manifest['snapshot']:
        raise ValueError('Refresh questions against the approved target edition first')
    for card in catalogue['cards']:
        original = originals.pop(card['id'])
        questions = card['questions']
        if (not questions or questions!=[q for q in original['questions'] if q in questions]
                or card!=dict(original,questions=questions)):
            raise ValueError('Changed reviewed question or answer')
        # The runtime has no use for the reviewers’ notes or approximate search aliases.
        for field in ('reason','limit','aliases'):
            card.pop(field,None)
    target = site / REVIEWED
    dump(target,catalogue)
    manifest['files'][str(REVIEWED)] = sha(target)
    reviewed_environment(site,manifest)


def stage_content(resident, citations, checkout, commit, editorial=None):
    site = resident.parent
    # Code-only staging and historical commits do not opt into a new data family.
    if not (site/MACOS/'resident_content.py').is_file():
        if editorial is not None:
            raise ValueError('The pinned Reader does not support decision briefs')
        return
    source = (editorial.read_bytes() if editorial is not None else subprocess.check_output(
        ['git', '-C', checkout, 'show', f'{commit}:{resident_content.EDITORIAL}']))
    content = resident_content.prepare(json.loads(source), resident, citations)
    (site/resident_content.FILE).write_bytes(resident_content.encoded(content))


def preserve_edition(package, pin, site, manifest):
    """Code-only builds keep the entire approved data edition and dated map."""
    from macos import archive_capture as archive
    from macos.manage import source_package
    raw = (package/'release.json').read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError('Unexpected approved release fingerprint')
    _, prior = source_package(package, manifest=raw)
    if (prior['snapshot'] != manifest['snapshot'] or prior['citations'] != manifest['citations']
            or prior['files'].get(str(REVIEWED)) != manifest['files'].get(str(REVIEWED))):
        raise ValueError('Resident data changed during a code-only build')
    if prior.get('published_map') != archive.edition_id(prior):
        raise ValueError('Expected an approved published map')
    source = package/'site'/archive.FILE
    target = site/archive.FILE
    with target.open('xb') as output:
        output.write(source.read_bytes())
    manifest['files'][archive.FILE] = sha(target)
    if 'map_capture_snapshot' in prior:
        manifest['map_capture_snapshot'] = prior['map_capture_snapshot']
    if archive.edition_id(manifest) != prior['published_map']:
        raise ValueError('Published map changed during copy')


def stage_archive(site, files, previous=None, *, verified=None):
    # Run the staged edition against its own local extracts. Add the raw pages
    # to the package inventory without changing the approved resident snapshot.
    script = site / MACOS / 'archive_capture.py'
    source = verified or ([previous] if previous else [])
    subprocess.run([sys.executable, '-IB', script, snapshot_id(files), *source], check=True, timeout=90)
    files['archive-pages.json'] = sha(site / 'archive-pages.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path)
    parser.add_argument('preview', type=Path)
    parser.add_argument('raw_exports', type=Path)
    parser.add_argument('package', type=Path)
    parser.add_argument('--release', required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--decision-briefs', type=Path, help='Reviewed decision briefs and comparisons for the pinned Reader')
    parser.add_argument('--reviewed-reader-origin', help='Local Reader with the reviewed transport inventory')
    parser.add_argument('--original-commit', help='pinned original interface revision')
    parser.add_argument('--reader-commit', help='pinned Reader interface revision')
    parser.add_argument('--allow-source', nargs='*', default=[], metavar='DOC-ID:SHA256',
                        help='Publisher-verified additions to the pinned catalog')
    parser.add_argument('--archive-capture', nargs=2, metavar=('PATH','SHA256'),
                        help='Use this independently pinned recent capture for an identical edition')
    parser.add_argument('--published-edition', metavar='APPROVED_MANIFEST_SHA256',
                        help='Require identical resident data and map from --reuse-corpus')
    parser.add_argument('--reuse-corpus', type=Path, help='Previously prepared resident source package')
    parser.add_argument('--rebuild-search', action='store_true',
                        help='Regenerate text from a reused approved archive with the staged code')
    parser.add_argument('--reviewed-excerpts', type=Path, help='Directory of verified public PDF excerpts')
    parser.add_argument('--verified-sources', type=Path, help='Exact publisher copies of reviewed sources')
    parser.add_argument('--source-approvals', type=Path,
                        help='Restrict the fresh corpus to previously approved ID and SHA-256 pairs')
    parser.add_argument('--citation-replacements', type=Path, help='Reviewed replacement citations')
    parser.add_argument('--research-index', type=Path, help='Offline research index for this exact snapshot')
    parser.add_argument('--official-web', type=Path, help='Private reviewed web state for this municipality')
    parser.add_argument('--reviewed-questions', type=Path, help='Optional catalogue from approved-edition refresh')
    parser.add_argument('--reviewed-web', type=Path, help='Reviewed official website excerpts for this index')
    parser.add_argument('--email-accounts', action='store_true', help='Enable resident email accounts and AI quotas')
    parser.add_argument('--google-accounts', action='store_true',
                        help='Add Google sign-in to a dual-site email release')
    parser.add_argument('--unified-reader', action='store_true',
                        help='Serve the reviewed resident application at both public roots')
    parser.add_argument('--reader-only', action='store_true',
                        help='Use Reader for every public hostname, keeping the shared backend')
    args = parser.parse_args()
    if args.published_edition and (not args.reader_only or not args.reuse_corpus or args.archive_capture):
        parser.error('--published-edition requires --reader-only and --reuse-corpus without --archive-capture')
    if (args.reader_only and args.reuse_corpus and not args.published_edition
            and 'published_map' in load(args.reuse_corpus/'release.json')):
        parser.error('Supply --published-edition for code-only reuse or build a fresh data edition')
    if args.unified_reader and not (args.reader_only and args.google_accounts and args.email_accounts):
        parser.error('--unified-reader requires Reader-only delivery with email and Google accounts')
    if args.reader_only and not (args.original_commit and args.reader_commit):
        parser.error('--reader-only requires the shared backend and Reader revisions')
    if args.google_accounts and not (args.email_accounts and args.original_commit and args.reader_commit):
        parser.error('--google-accounts requires --email-accounts and both interface commits')
    if args.reviewed_questions and not (args.reader_only and args.research_index and args.reviewed_web and args.official_web):
        parser.error('--reviewed-questions requires --reader-only, --research-index, --reviewed-web and --official-web')
    if args.reviewed_web and not args.research_index:
        parser.error('--reviewed-web requires --research-index')
    interfaces = {'original': args.original_commit, 'reader': args.reader_commit}
    dual = any(interfaces.values())
    if dual:
        for revision in interfaces.values():
            if not re.fullmatch(r'[0-9a-f]{40}', revision or '') or subprocess.run(
                    ['git', '-C', str(args.checkout), 'merge-base', '--is-ancestor', revision, args.commit],
                    check=False).returncode:
                parser.error('Both full interface commits must be included in the deployment commit')
    additions = {tuple(value.split(':',1)) for value in args.allow_source}
    raw = lambda item: load(args.raw_exports / (item + '.json'))
    reviewed_presentation = raw('presentation')
    reviewed_timeline = raw('timeline')
    geo = raw('geography')
    parity = raw('packing-parity')
    packing_parity.content_check(parity['content'], packing_parity.snapshot(reviewed_timeline, reviewed_presentation, geo))

    resident = args.package / 'site/resident'
    resident.mkdir(parents=True, exist_ok=False)
    stage_code(args.checkout, resident.parent, args.commit, reader=dual, unified=args.unified_reader)
    if dual and not (resident.parent / READER / 'site/progress-timeline/index.html').is_file():
        raise RuntimeError('The pinned release is missing the Reader interface')
    stage_govmap(args.preview, resident.parent)
    if args.reuse_corpus and additions:
        parser.error('--allow-source requires building the corpus from the reviewed preview')
    if args.reuse_corpus and args.source_approvals:
        parser.error('--source-approvals requires building the corpus from the reviewed preview')
    approvals = load(args.source_approvals) if args.source_approvals else None
    sources = (reuse_corpus(args.reuse_corpus, resident) if args.reuse_corpus
               else prepare_corpus(args.preview, resident, additions, approvals))
    add_reviewed_excerpts(args.reviewed_excerpts, resident, sources)
    add_verified_sources(args.verified_sources, resident, sources, parity)
    dump(resident / 'publishers.json', sources)
    citations = {ident: row['sha256'] for ident, row in sources.items()}
    versions = packing_parity.approved_versions(parity, resident, citations)
    question_ids = {row['id'] for row in reviewed_timeline['questions'] if row['city'] == CITY}
    collection, aliases, docs = presentation(reviewed_presentation, sources, versions, question_ids)
    ids = set(by_id(collection['episodes']))
    stories = set(by_id(collection['topic_graph']['scenarios']))
    relationships.check_topics(collection['topic_graph'], {r['id']:r['municipality_id'] for r in collection['episodes']})
    dump(resident / 'question-coverage.json', question_coverage(reviewed_timeline))
    archive_docs = {row['sha256']: ident for ident, row in sources.items()}
    replacements = load(args.citation_replacements) if args.citation_replacements else {}
    # Use the same verified receipt for every route, including newly added
    # questions that refer to a previously replaced source.
    for original, version in versions.items():
        replacements[original] = {'new_sha256': version['sha256'], 'publisher_url': version['publisher_url']}
    timeline_input = recite_timeline(reviewed_timeline, replacements, sources) if replacements else reviewed_timeline
    packed = timeline(timeline_input, ids, archive_docs)
    # Use the same admitted byte versions as the source route, including
    # approved replacements. A physical page field alone says nothing about MIME.
    packed['source_formats'] = {doc: sources[doc]['mime'] for doc in sorted(set(packed['source_copies'].values()))}
    answers_present = set(by_id(packed['questions']))
    if any(not story['events'] and story['reviewed_question_id'] not in answers_present
           for story in collection['topic_graph']['scenarios']):
        raise ValueError('An answer-only story lost its supporting question')
    titles = {q['id']:q['title'] for q in packed['menu_questions'] if q['kind']=='map-question'}
    relationships.project_geography(geo, titles)
    relationships.check_questions(packed, geo, collection, prepare=True)
    dump(resident / 'presentation.json', collection)
    dump(resident / 'timeline.json', packed)
    dump(resident / packing_parity.REFERENCE_FILE, parity)
    dump(resident / 'guidance.json', guidance(raw('guidance'), ids, stories))
    dump(resident / 'answers.json', answers(raw('answers'), ids, docs))
    dump(resident / 'municipalities.json', {'municipalities':keys(raw('municipalities')['municipalities'], {CITY})})
    dump(resident / 'evidence-aliases.json', aliases)
    map_sample = raw('map-sample')
    geo['checks'] = []
    geo['decision_places']['records'] = keys(geo['decision_places']['records'], ids)
    map_archive = {**archive_docs, **{old: row['document_id'] for old, row in versions.items()}}
    place_citations(geo['decision_places']['records'], map_archive)
    geo['decisions'] = keys(geo['decisions'], ids)
    for key in ('decisions','record_sites'):
        geo['local_map'][key] = keys(geo['local_map'][key], ids)
    for row in geo['questions'] + geo['renters']:
        row['decisions'] = [item for item in row.get('decisions', [])
                            if (item['id'] if isinstance(item,dict) else item) in ids]
    geography_payload = portable(geo)
    geography_payload['local_map'] = portable_event_atlas(geo['local_map'])
    geography_payload['map_stories'] = compose_map_stories(
        geography_payload, packed, collection, versions,
        directory=resident.parent / EVENT_MAP.parent.parent)
    dump(resident / 'geography.json', geography_payload)
    with read_db(args.preview / PILOT) as db:
        # Use the same reviewed map projection as the development origin,
        # including its document-bound address and place assignments.
        edition = read_edition(db, CITY)
        if not edition:
            raise ValueError('The reviewed Katzrin map edition is missing')
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='preview_office_references'").fetchone():
            edition['office_references'] = {
                ident: json.loads(office) for ident, office in
                db.execute('SELECT record_id,office_json FROM preview_office_references') if ident in ids
            }
    for name in ('records','decisions','outside'):
        edition[name] = keys(edition[name], ids)
    place_citations(edition['records'], map_archive)
    local_map_payload = portable(edition)
    local_map_payload['atlas'] = portable_event_atlas(edition['atlas'])
    dump(resident / 'local-map.json', local_map_payload)
    if args.reviewed_reader_origin:
        origin = packing_parity.reviewed_origin(args.reviewed_reader_origin)
        reviewed = packing_parity.lookup('/context-api/resident-geography', origin)['local_map']
        additions = packing_parity.transport_reference(parity['content'], reviewed, local_map_payload['atlas'])
        dump(resident / packing_parity.TRANSPORT_REFERENCE, additions)
    dump(resident / 'map-base.json', portable({key:map_sample[key] for key in
                                             ('municipality_overview','decision_map','section')}))
    html_path = args.raw_exports / 'dashboard.html'
    html = html_path.read_text()
    if html.count('id="decision-collection">null</script>') != 1 or '/Users/' in html:
        raise ValueError('The dashboard template contains an unexpected embedded collection')
    (resident / 'dashboard.html').write_text(
        html.replace('</head>', '<style>.protocolArchive{display:none}</style></head>', 1))
    if not args.reuse_corpus or args.rebuild_search:
        subprocess.run([sys.executable, '-I', '-B', resident.parent / MACOS / 'prepare_search.py'], check=True)
    if args.official_web and not args.research_index:
        parser.error('--official-web requires --research-index and a reviewed search index')
    if args.research_index:
        attach_research_index(args.research_index, resident, args.reviewed_web)
    if args.official_web:
        attach_official_web(args.official_web, resident)
    if dual:
        stage_content(resident, citations, args.checkout, args.commit, args.decision_briefs)
    elif args.decision_briefs:
        parser.error('--decision-briefs requires a Reader interface')
    check_lookups(resident.parent, citations, CITY)
    files = {str(path.relative_to(resident.parent)):sha(path) for path in sorted(resident.parent.rglob('*'))
             if path.is_file()}
    if args.reader_only and not args.published_edition:
        stage_archive(resident.parent, files, args.reuse_corpus, verified=args.archive_capture)
    manifest = {'release':args.release, 'commit':args.commit, 'snapshot':snapshot_id(files),
         'resident_scope_approved': False, 'files':files,
         'citations': citations}
    if args.email_accounts:
        manifest['email_accounts'] = True
    if args.reader_only:
        manifest['reader_only'] = True
    if args.unified_reader:
        from macos.unified_site import PUBLIC
        if not all(f in files for f in PUBLIC.values()):
            raise ValueError('Missing unified Reader files')
        manifest['unified_reader'] = True
    if args.google_accounts:
        manifest['google_accounts'] = True
    if dual:
        manifest['interfaces'] = interfaces
    from macos.manage import web_sources
    web_sources(resident.parent, manifest)
    if args.reviewed_questions:
        source = WEB / 'verification/reviewed-questions/catalogue.json'
        reference = json.loads(subprocess.check_output(
            ['git','-C',args.checkout,'show',f'{args.commit}:{source}']))
        attach_questions(resident.parent, manifest, args.reviewed_questions, reference)
    if args.reader_only:
        from macos import archive_capture
        if args.published_edition:
            preserve_edition(args.reuse_corpus, args.published_edition, resident.parent, manifest)
        manifest['published_map'] = archive_capture.edition_id(manifest)
    dump(args.package / 'release.json', manifest)
    if args.reader_only:
        archive_capture.load(resident.parent)
    print('Scoped files prepared', {'documents':len(sources), 'decisions':len(ids), 'stories':len(stories),
                                     'source_types':dict(Counter(row['mime'] for row in sources.values()))})


if __name__ == '__main__':
    main()
