"""Local search over the website's published objects and source catalog."""
import json
import math
import re
import sqlite3
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, urlencode

import answer_deadline
import answer_timing
import source_passages
from municipal_intelligence_refresh import corpus_api


PASSAGE_PILOT = 'municipality-katzrin'


def route(city, **values):
    return '/municipalities/ask?' + urlencode({'research': '1', 'municipality': city, **values})


def original(doc, page=1):
    return '/context-api/corpus-source/' + quote(doc, safe='') + '?research=1#page=' + str(page or 1)


def graph_link(node):
    return 'http://127.0.0.1:8785/?' + urlencode({'entity': node})


def words(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    return re.findall(r'[^\W_]+', re.sub(r'[\u0591-\u05bd\u05bf-\u05c2\u05c4-\u05c5\u05c7]', '', text))


# Function words only. Names, subjects, numbers and field values come from data.
STOP = set('a an the was were is are am do does did what which who when where how why of for in on to from and have has had can could would about it this that me tell regarding did they at by with מה מי מתי איפה כיצד איך מדוע איזה אילו האם על של את עם או זה זו לי בין כדי אפשר לפי לגבי בנושא אשר ומה ומי'.split())


def terms(text):
    return list(dict.fromkeys(w for w in words(text) if w not in STOP and (len(w) > 1 or w.isdigit())))[:20]


def token_forms(token):
    forms = [token]
    if re.fullmatch('[א-ת]{3,}', token):
        forms.extend(prefix + token for prefix in ('ה', 'ב', 'ל', 'מ', 'ו', 'ש'))
        if len(token) > 4 and token[0] in 'הבלמו':
            forms.append(token[1:])
    return forms


def field_lines(value, key=''):
    """Keep both field names and scalar values, including unfamiliar nested fields."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from field_lines(v, str(k))
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from field_lines(v, key)
    elif value is not None and value != '' and not str(value).startswith(('/Users/', '/private/', 'file:')):
        yield key.replace('_', ' ') + ' = ' + str(value)


def fields(*objects):
    return '\n'.join(dict.fromkeys(line for obj in objects for line in field_lines(obj)))


def doc_row(kind, city, title, body, href, values, source='', status='published', ident=''):
    if isinstance(source,list):
        source = json.dumps(source,ensure_ascii=False)
    return (title or ident, body or '', values, city, kind, href, source or '', status, ident)


class Index:
    """SQLite uses a private temporary file and a bounded page cache, even for all cities."""
    def __init__(self, rows):
        self.db = sqlite3.connect('', check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.db.execute('PRAGMA cache_size=-6000')
        self.db.execute('CREATE VIRTUAL TABLE items USING fts5(title,body,fields,city UNINDEXED,kind UNINDEXED,href UNINDEXED,source UNINDEXED,status UNINDEXED,ident UNINDEXED)')
        self.db.executemany('INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?)', rows)
        self.db.commit()

    def query(self, text, city, limit=80, record_id='', *, passage=False, scope_words=(), web=False):
        # The city name already acts as a filter for passages. Counting it as
        # a match would rank routine local mentions above the subject itself.
        tokens = [t for t in terms(text) if not any(form in scope_words for form in token_forms(t))]
        if not tokens:
            return []
        parts = ['"' + v + '"' + ('*' if not passage and len(v) >= 3 and not v.isdigit() else '')
                 for token in tokens for v in token_forms(token)]
        body = "CASE WHEN length(body) <= 550 THEN body ELSE snippet(items,1,'','',' … ',52) END" if passage else 'body'
        sql = f"""SELECT title,{body} AS body,city,kind,href,source,status,ident,
                        snippet(items,2,char(1),char(2),' … ',24) AS matched
                 FROM items WHERE items MATCH ?"""
        match = ' OR '.join(parts)
        args = ['{title body}: (' + match + ')' if passage else match]
        sort = 'bm25(items,9,4,1),rowid'
        if web:
            sql += " AND fields='publisher_page'"
            # Web pages with a matching heading are useful independently of
            # the longer minutes and attachment text found by the body search.
            sort = 'instr(highlight(items,0,char(1),char(2)),char(1))>0 DESC,' + sort
        if city:
            sql += ' AND city=?'
            args.append(city)
        if record_id:
            # Exact record and answer destinations only when the question refers
            # to the current selection. Shared identifier tokens are insufficient.
            sql += " AND (ident=? OR (kind='question' AND instr(href,?)>0))"
            args.extend([record_id,'&'+urlencode({'record':record_id})+'&'])
        with answer_deadline.locked(self.lock):
            rows = [dict(r) for r in self.db.execute(sql + ' ORDER BY ' + sort + ' LIMIT ?', (*args, limit))]
        for r in rows:
            match = r['matched']
            r['matched'] = match.replace(chr(1),'').replace(chr(2),'') if chr(1) in match else ''
            if r['source'].startswith('['):
                r['sources'] = json.loads(r['source'])
                r['source'] = next((s['href'] for s in r['sources']),'')
        return rows


def published_rows(data, answers, city_names, menu):
    import citizen_semantics
    import decision_geography
    from municipal_context_map import store as place_store

    he, graph = data['hebrew_presentation'], data['topic_graph']
    evidence = {r['id']: r for r in data['evidence']}
    records = {r['id']: r for r in data['episodes']}
    by_record = defaultdict(list)
    for row in data['claims'] + graph['assignments']:
        by_record[row['episode_id']].append(row)
    with closing(corpus_api.library.connection(corpus_api.CORPUS)) as db:
        for rid, kind, value, label in db.execute('SELECT record_id,kind,value,label_he FROM research_facets'):
            if rid in records:
                by_record[rid].append({kind:[label,value]})
    notes = {u['id']:u for u in data['uncertainties']}
    meetings = {r['id']: r for r in data['meetings']}
    topic_cities = defaultdict(set)
    for a in graph['assignments']:
        for topic in a['topic_ids']:
            topic_cities[topic].add(records[a['episode_id']]['municipality_id'])
    for topic in reversed(graph['nodes']):
        if topic.get('parent_id'):
            topic_cities[topic['parent_id']].update(topic_cities[topic['id']])
    views = data['item_source_passages']
    for record in list(records.values()) + data.get('research_context_records', []):
        rid, city = record['id'], record['municipality_id']
        display = he['records'][rid]
        view = views['views'].get('record:' + rid, {})
        evs = [evidence[i] for i in record['evidence_ids'] if i in evidence]
        sources = []
        for ev in evs:
            # The same physical-page endpoint used by the decision viewer.
            base = '/municipalities/api/ui/rag-dashboard/narratives/source/' + quote(ev['id'],safe='')
            for page in ev.get('physical_pages') or [ev.get('primary_page') or 1]:
                sources.append({'href':base+'?'+urlencode({'research':1,'page':page}), 'page':page})
        body = ' · '.join(filter(None, (record.get('date'), display.get('summary'), view.get('uncertainty_he'))))
        attrs = fields(record, display, by_record[rid], [notes.get(i) for i in record.get('uncertainty_ids', [])],
                       evs, view, meetings.get(record.get('meeting_id')),
                       views.get('presentation_corrections', {}).get('record:' + rid),
                       data.get('resident_decision_context', {}).get(rid))
        target = route(city, view='records', record=rid) if rid in records else next((s['href'] for s in sources),'')
        if target:
            yield doc_row('decision' if rid in records else 'document', city, display['subject'], body, target, attrs, sources, ident=rid)

    # Reuse the answer viewer's exact binding; a changed decision cannot retain an old answer.
    seen = set()
    for entry in sorted(answers['questions'], key=lambda e: e['kind'] != 'records'):
        city, title, aid = entry['municipality_id'], entry['question_he'], entry.get('answer_id')
        answer = answers['answers'].get(aid, {})
        key = (city, title, aid)
        bindings = entry.get('bindings') or {}
        if key in seen or not bindings or answer.get('validation_status') != 'independently_reviewed':
            continue
        def current(rid, b):
            v = 'record:' + rid
            r = records.get(rid)
            text = (views.get('presentation_corrections', {}).get(v, {}).get('final_text_he')
                    or views['views'].get(v, {}).get('text_he') or he['records'].get(rid, {}).get('summary'))
            return r and r['municipality_id'] == city == b['municipality_id'] and r.get('date') == b.get('date') and r['evidence_ids'] == b['evidence_ids'] and text == b['text_he']
        if not all(current(rid, b) for rid, b in bindings.items()):
            continue
        seen.add(key)
        rid = next((i for i in entry['record_ids'] if i in bindings), None)
        if not rid:
            continue
        sources = []
        for ref in answer.get('sources') or []:
            s = answers['sources'].get(ref['source_id'])
            if s:
                base = s.get('local_href') or '/question-answer-source/' + quote(s['id'],safe='')
                for page in ref.get('pages') or [None]:
                    sources.append({'href':base+'?page='+str(page) if page else base,'page':page,'title':s['title_he']})
        body = ' '.join(filter(None, (answer.get('answer_he'), answer.get('missing_he'))))
        status = 'saved_answer' if answer.get('answerability') in ('full', 'partial') else 'open_question'
        yield doc_row('question', city, title, body, route(city, view='records', record=rid, answer=entry['id']),
                      fields(entry, answer), sources, status, entry['id'])

    answered = {(c, q) for c, q, _ in seen}
    for q in data['citizen_questions'] + data['context_research'].get('questions', []):
        city, title = q['municipality_id'], q['question_he']
        target = q.get('route') or data['context_research']['case_routes'].get(q.get('case_id'))
        if target and (city, title) not in answered:
            yield doc_row('question', city, title, q.get('unknown_he', ''), route(city, **{k:v for k,v in target.items() if k != 'municipality'}, citizen_question=q['id']), fields(q), status='open_question', ident=q['id'])
    for node in graph['nodes']:
        for city in topic_cities[node['id']]:
            yield doc_row('topic', city, node.get('label_he') or node['label'], node.get('definition'),
                          route(city, view='records', topic=node['id']), fields(node), ident=node['id'])
    research = data['context_research']
    cases = defaultdict(list)
    for case in data['citizen_research']['cases'] + list(research['cases'].values()):
        history = case.get('story_id') or research['case_routes'].get(case.get('id'), {}).get('history')
        if history:
            cases[history].append(case)
    for story in graph['scenarios']:
        city, ident = story['municipality_id'], story['id']
        view = he['stories'].get(ident, story)
        yield doc_row('story', city, view.get('label'), ' '.join(filter(None, (view.get('description'), view.get('limitation')))),
                      route(city, view='stories', history=ident), fields(story, view, cases[ident]), ident=ident)
    for p in data['cross_document_entities']['profiles']:
        if not p.get('episode_ids'):
            continue
        city, ident = p['municipality_id'], p['id']
        view = he['profiles'].get(ident, p)
        yield doc_row('person' if p['kind']=='person' else 'entity', city, view.get('label') or p['label_he'],
                      ' '.join(filter(None,(view.get('description'),view.get('limits')))),
                      route(city, view='profiles', profile=ident), fields(p, view), ident=ident)
    for layer in ('decision_connections', 'additional_connections'):
        for r in data[layer]['connections']:
            rel = (r.get('relations') or [{}])[0]
            view = he['relations'].get(rel.get('id'), rel)
            city, rid = r['municipality_id'], r['id']
            titles = [he['records'][i]['subject'] for i in r.get('episode_ids', []) if i in records]
            yield doc_row('connection', city, ' · '.join(titles) or rid, ' '.join(filter(None, (view.get('reason'), view.get('limits')))),
                          route(city, view='connections', connection=rid), fields(r, view), ident=rid)
    for c in data['research_intelligence']['cards']:
        sources = c.get('sources') or []
        yield doc_row('entity', c['municipality_id'], c['title_he'], c['body_he'] + ' ' + c['limit_he'],
                      graph_link(c['entity_id']), fields(c), sources[0]['href'] if sources else '', ident=c['entity_id'])

    places = citizen_semantics.reviewed_places(data)
    for p in place_store.search_places()['places']:
        places.setdefault(p['id'], place_store.place_detail(p['id']))
    with decision_geography.connect() as db:
        mapped = [r[0] for r in db.execute('SELECT DISTINCT city FROM decision_map_bindings')]
    for city in mapped:
        places.update((p['id'], p) for p in decision_geography.bindings(data, city))
    for ident, p in places.items():
        city = p['municipality_id']
        mention = next((m for m in p.get('mentions', []) if (m.get('record_id') or m.get('id')) in records), {})
        rid = mention.get('record_id') or mention.get('id')
        target = route(city, view='records', search_place=ident, **({'record':rid} if rid else {}))
        body = ' · '.join(filter(None,(p.get('name_he'),p.get('street_he'),str(p.get('house_number') or ''),p.get('limit_he'),mention.get('quote_he'))))
        yield doc_row('address', city, p['name_he'], body, target, fields(p), mention.get('source_href',''), ident=ident)

    for m in data['municipalities']:
        city = m['id']
        entry = menu['municipalities'].get(city,{})
        yield doc_row('municipality', city, entry.get('name_he') or he['municipalities'].get(city,m['name']), m['name'], route(city),
                      fields(m,entry,{'population_period':menu['population_period']} if entry.get('population') else {}),
                      menu['source_url'] if entry.get('population') else '', ident=city)
    # Follow the graph explorer's published endpoints, including future entity kinds and properties.
    with decision_geography.connect() as db:
        edges = corpus_api.accepted_connections()
        ids = {e[k] for e in edges for k in ('subject_id','object_id')}
        for ident in sorted(ids):
            r = db.execute('SELECT * FROM municipal_entity_view WHERE id=?',(ident,)).fetchone()
            if not r or r['kind'] == 'document':
                continue
            city = city_names.get(r['municipality'], r['municipality'] or '')
            attrs = dict(r)
            attrs['properties_json'] = json.loads(r['properties_json'] or '{}')
            yield doc_row('entity', city, r['label'], r['kind'], graph_link(ident), fields(attrs), status='graph_field', ident=ident)
        edge_fields = {}
        for row in db.execute('SELECT id,valid_from,valid_to,recorded_at,evidence_id,properties_json FROM accepted_edges'):
            detail = dict(row)
            detail['properties_json'] = json.loads(detail['properties_json'] or '{}')
            edge_fields[row['id']] = detail
        for row in db.execute('SELECT id,source_id,locator,status FROM accepted_integration_links'):
            edge_fields[row['id']] = dict(row)
        for e in edges:
            city = city_names.get(e['municipality'], e['municipality'] or '')
            yield doc_row('connection', city, e['subject_label']+' · '+e['object_label'], e['predicate'],
                          graph_link(e['subject_id']), fields(e,edge_fields.get(e['id'])),
                          'http://127.0.0.1:8785/api/evidence?'+urlencode({'id':e['id']}), 'graph_field', e['id'])


_semantic_lock = threading.Lock()
_snapshot = None
_snapshot_at = 0
_resident_snapshot = None


def use_resident_collection(city, name, label, records, answers):
    """Index the selected resident view without attaching a research store."""
    global _resident_snapshot
    episodes = {row['id']: row['subject'] for row in records}
    rows = [doc_row('decision', city, row['subject'], row.get('summary', ''),
                    route(city, view='records', record=row['id']),
                    row.get('date') or '', ident=row['id']) for row in records]
    for question, record in answers:
        if record in episodes:
            rows.append(doc_row('question', city, question, '',
                                route(city, view='records', record=record), '',
                                status='published', ident=record))
    _resident_snapshot = (Index(rows), {city:label}, {name:city},
                          {ident:(city,title) for ident,title in episodes.items()})


def snapshot():
    global _snapshot, _snapshot_at
    if _resident_snapshot is not None:
        return _resident_snapshot
    import citizen_semantics
    import context_mode
    import research_identity
    from municipal_intelligence_refresh.answers import question_priority
    from municipal_intelligence_refresh.decision_relevance import website as resident_decisions

    with answer_deadline.locked(_semantic_lock):
        if _snapshot is not None and time.monotonic() - _snapshot_at < 120:
            return _snapshot
        raw = context_mode.collection()
        guidance = citizen_semantics.guidance(raw)
        answers = resident_decisions.answer_overlay(question_priority.answers(raw, guidance), raw, guidance)
        data = research_identity.project(raw)
        city_names = {m.get('corpus_municipality',m['name']):m['id'] for m in data['municipalities']}
        menu = json.loads((Path(__file__).with_name('site')/'municipality-menu.json').read_text())
        city_labels = data['hebrew_presentation']['municipalities'].copy()
        pilot_label = menu['municipalities'].get(PASSAGE_PILOT, {}).get('name_he')
        if pilot_label and PASSAGE_PILOT in city_labels:
            city_labels[PASSAGE_PILOT] = pilot_label
        index = Index(published_rows(data, research_identity.project(answers), city_names, menu))
        _snapshot = (index, city_labels, city_names,
                     {r['id']:(r['municipality_id'],data['hebrew_presentation']['records'][r['id']]['subject']) for r in data['episodes']})
        _snapshot_at = time.monotonic()
        return _snapshot


def metadata_rows(catalog, name, city_names):
    # The snapshot supplies catalog membership and metadata. Only eligible rows enter the index.
    path = getattr(catalog,'metadata_database', catalog.database)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        urls = defaultdict(list)
        for ident, url in db.execute('SELECT document_id,url FROM source_urls'):
            owner = catalog.rows.get(ident)
            if owner and (not name or owner['municipality']==name):
                urls[ident].append(url)
        sql = 'SELECT id, metadata_json FROM documents' + (' WHERE municipality=?' if name else '')
        for ident, raw in db.execute(sql, (name,) if name else ()):
            row = catalog.rows.get(ident)
            if row is None:
                continue
            detail = {k:v for k,v in row.items() if not k.startswith('_')}
            meta = json.loads(raw or '{}')
            yield doc_row('document', city_names.get(row['municipality'],corpus_api.city_id(row['municipality'])),
                          row['title'], row.get('description') or row['filename'],
                          'http://127.0.0.1:8770/?'+urlencode({'id':ident,'tab':'details'}),
                          fields(detail, meta, {'source_url':urls.get(ident,[])}), original(ident), 'catalog', ident)


_meta_lock = threading.Lock()
_metadata = {}


def metadata_index(catalog, name, city_names):
    with answer_deadline.locked(_meta_lock):
        key = (catalog, name)
        if key not in _metadata:
            if len(_metadata) >= 2:
                _metadata.pop(next(iter(_metadata)))
            index = Index(metadata_rows(catalog, name, city_names))
            # A title can be the only searchable part of a scan. Keep a
            # separate path to that document, never to the answer prompt.
            index.names = defaultdict(list)
            for row in index.db.execute('SELECT rowid,title FROM items'):
                title = tuple(words(row['title']))
                if title:
                    index.names[title].append(row['rowid'])
            _metadata[key] = index
        return _metadata[key]


def named_documents(index, query, city, limit=5):
    """Recognize a whole public title inside a question, longest first.
    A small incidental match should not outrank a broader subject.
    """
    tokens = words(query)
    if not 0 < len(tokens) <= 128:
        return []
    minimum = max(1, math.ceil(len(terms(query))/2))
    for size in range(len(tokens), minimum-1, -1):
        ids = {rid for i in range(len(tokens)-size+1)
               for rid in index.names.get(tuple(tokens[i:i+size]), ())}
        if not ids:
            continue
        # Repeated titles do not identify a particular document.
        if len(ids)>limit:
            return []
        with answer_deadline.locked(index.lock):
            rows = [dict(r) for r in index.db.execute(
                "SELECT title,'' AS body,city,kind,href,source,status,ident,'' AS matched "
                "FROM items WHERE rowid IN ("+','.join('?'*len(ids))+") AND city=? ORDER BY rowid", (*ids,city))]
        return rows
    return []


def page_hits(catalog, name, city_names, queries):
    out = {}
    # Limit each page lookup in the existing large full-text index. Recheck the live
    # fingerprint, exclusions and city before any passage can enter a model prompt.
    with closing(corpus_api.library.connection(catalog.database)) as db:
        for query in queries[:3]:
            ts = terms(query)[:5]
            if not ts:
                continue
            expr = corpus_api.library.expression(' '.join(ts))
            sql = """SELECT s.document_id,s.page,d.sha256
                     FROM page_search s CROSS JOIN documents d ON d.id=s.document_id
                     WHERE page_search MATCH ? AND d.retrieval_status NOT LIKE 'sealed%'
                     AND d.retrieval_status NOT LIKE 'excluded%'"""
            args = [expr]
            if name:
                sql += ' AND d.municipality=?'
                args.append(name)
            for ident, page, digest in db.execute(sql+' LIMIT 30', args):
                row = catalog.rows.get(ident)
                if not row or digest != row['sha256'] or (ident, page) in out:
                    continue
                if not source_passages.eligible(catalog,ident,[page]):
                    continue
                raw = db.execute('SELECT raw_text FROM pages WHERE document_id=? AND page=?',(ident,page)).fetchone()
                if not raw or not raw[0].strip():
                    continue
                snippet = corpus_api.library.excerpt(raw[0], ts + [w[::-1] for w in ts])
                href = original(ident, page)
                out[ident,page] = dict(city=city_names.get(row['municipality'],corpus_api.city_id(row['municipality'])),
                    ident=ident, title=row['title'], body=snippet, matched='', href=href, source=href,
                    status='page_text', kind='document', page=page)
                if len(out) >= 12:
                    return list(out.values())
    return list(out.values())


def city_page_rows(catalog, name, city):
    # The corpus is read-only. The temporary index contains only pages in the
    # active website catalog whose live document still has the same identity.
    with closing(corpus_api.library.connection(catalog.database)) as db:
        for row in db.execute("""SELECT d.id,d.sha256,p.page,p.raw_text,
                       json_extract(d.metadata_json,'$.source_capture_type') AS capture_type
                FROM documents d JOIN pages p ON p.document_id=d.id
                WHERE d.municipality=? AND d.retrieval_status NOT LIKE 'sealed%'
                AND d.retrieval_status NOT LIKE 'excluded%' AND p.raw_text<>''""", (name,)):
            doc = catalog.rows.get(row['id'])
            if not source_passages.eligible(catalog,row['id'],[row['page']]) or not doc or doc['municipality'] != name or doc['sha256'] != row['sha256']:
                continue
            href = original(row['id'], row['page'])
            channel = 'publisher_page' if row['capture_type'] == 'official_web_page' and not doc['years'] else ''
            yield doc_row('document', city, doc['title'], row['raw_text'], href, channel, href,
                          'page_text', row['id'])


_passage_lock = threading.Lock()
_passage_key = _passage_index = None


def city_page_hits(catalog, name, city, scope_words, queries, select_sources=None):
    research = getattr(catalog, 'research', None)
    if research is not None:
        if city != research.city:
            raise ValueError('Wrong research edition')
        index = research
        # A rewrite cannot relax the explicit identifiers of the submitted query.
        if getattr(research, 'strict_selection', False):
            queries = queries[:1]
    else:
        index = cached_passages(catalog, name, city)
    hits, scores = {}, Counter()
    for query in queries:
        for position, item in enumerate(index.query(query, scope_words, select_sources=select_sources)):
            if not source_passages.eligible(catalog,item['ident'],item['pages']):
                continue
            key = item['ident'], item['page']
            href = original(*key)
            distinct = (item['unit'] in ('decision','record','answer_record','report','directory','directory_result','tender_result','service_result','pdf_result','public_line')
                        or getattr(research,'answers',None) and item['unit']=='refreshed_web'
                        and not getattr(select_sources,'ordinary_only',False)
                        or getattr(research,'synthesis',False) and item['unit'] in ('synthesis','reviewed_context'))
            if item['unit']=='reviewed_claim':
                # Two decisions can share a page and even a short operative quote.
                key += (item['focus']['record'],)
            elif item['unit']=='public_line':
                # A row can supply several answers, e.g. the local and national
                # columns. Each still points to the complete original row.
                key += (item['focus']['kind'], item['focus']['text'], item['body'])
            elif getattr(research, 'render_answer', None) and (distinct or
                    getattr(select_sources, 'scope', '') == 'context' and item['unit'] == 'original'):
                key += (item['body'],)
            scores[key] += 1 / (12 + position)
            hits.setdefault(key, dict(city=city, ident=item['ident'], title=item['title'], body=item['body'],
                matched='', href=href, source=href, status='page_text', kind='document', page=item['page'],
                pages=item['pages'], unit=item['unit'], score=item['score'],
                **({'directory':item['directory']} if 'directory' in item else {}),
                **({'related':item['related']} if 'related' in item else {}),
                **({'focus':item['focus']} if 'focus' in item else {})))
            # Expose the physical pages of this selected unit, never a range
            # inferred from prose or adjacent matches in the same document.
            if len(item['pages'])>1 and hits[key]['body']==item['body']:
                hits[key]['sources'] = [dict(page=n,href=original(item['ident'],n))
                                       for n in dict.fromkeys(item['pages'])]
    return [hits[key] for key in sorted(hits, key=lambda key: -scores[key])[:18]]


def cached_passages(catalog, name, city):
    global _passage_key, _passage_index
    def file_state(path):
        try:
            stat = path.stat()
            return stat.st_ino, stat.st_size, stat.st_mtime_ns
        except FileNotFoundError:
            return None

    database = catalog.database
    key = (catalog, city, file_state(database), file_state(database.with_name(database.name + '-wal')))
    with answer_timing.span('passage_index'):
        with answer_deadline.locked(_passage_lock):
            if key != _passage_key:
                _passage_index = source_passages.SourceIndex(corpus_api, catalog, name, city)
                _passage_key = key
            return _passage_index


def rank(groups, preferred, query, limit, cities, scope_words=()):
    # Reciprocal ranks combine queries with different vocabularies without comparing
    # BM25 scores from different indexes. Keep several useful destination types.
    scores, hits = Counter(), {}
    for weight, rows in groups:
        for pos, row in enumerate(rows):
            key = (row['kind'], row['href'], row['ident'])
            scores[key] += weight / (5 + pos)
            hits.setdefault(key, row)
    # Whole words in a title/answer are stronger than coincidental prefixes in metadata.
    requested = {t for t in terms(query) if not any(form in scope_words for form in token_forms(t))}
    for key, row in hits.items():
        visible = set(words(row['title']+' '+row['body']))
        coverage = len(requested & visible)/max(1,len(requested))
        scores[key] *= (1+2*coverage) * (1.5 if key[0] in preferred else 1)
        if row['status']=='saved_answer' and coverage:
            scores[key] *= 1.3
        if words(row['title']) == words(query) or row['ident']==query:
            scores[key] += 4
    counts, result = Counter(), []
    for key in sorted(hits, key=lambda k: -scores[k]):
        row = hits[key].copy()
        if counts[row['kind']] >= max(4, math.ceil(limit*.45)):
            continue
        counts[row['kind']] += 1
        row['municipality'] = cities.get(row['city'],row['city'])
        row['body'] = row['body'][:850]
        row['matched'] = row['matched'][:420] if row.get('matched') else ''
        result.append(row)
        if len(result) >= limit:
            break
    return result


def retrieve(query, city, expansions=(), preferred=(), *, full=False, anchor='', select_sources=None):
    index, cities, names, records = snapshot()
    if city and city not in cities:
        raise ValueError('Unknown municipality')
    queries = list(dict.fromkeys([query, *expansions]))
    warnings = []
    scope_words = ()
    registered = False
    if full or city:
        catalog = corpus_api.catalog(recent=not full)
        name = next((name for name,ident in names.items() if ident==city),None) if city else ''
        # Website-only authorities have no catalog. They must not expand to all cities.
        registered = not city or name in corpus_api.registered_city_names(catalog)
        if registered and full and city:
            scope_words = set(words(name) + words(cities[city]))
            try:
                pages = city_page_hits(catalog, name, city, scope_words, queries[:3], select_sources)
            except sqlite3.OperationalError:
                warnings.append('pages_unavailable')
                if getattr(getattr(catalog, 'research', None), 'strict_selection', False):
                    return [], warnings
            else:
                for page in pages:
                    page['municipality'] = cities[city]
                return pages, warnings

    groups = [(2.6 if i==0 else 1.1, index.query(q,city)) for i,q in enumerate(queries)]
    if anchor in records and records[anchor][0] == city:
        groups.append((4.5,index.query(anchor,city,8,record_id=anchor)))
    if registered:
        meta = metadata_index(catalog, name, names)
        for i,q in enumerate(queries):
            matches = meta.query(q, city, 10)
            named = named_documents(meta, q, city) if city and not full and not i else []
            rows = []
            promoted = []
            for r in [*named,*matches]:
                try:
                    if (r['ident'] in getattr(getattr(catalog,'web',None),'hidden',()) or
                            catalog.rows[r['ident']].get('retrieval_status','').startswith(('sealed','excluded'))):
                        continue
                    if hasattr(catalog, 'check_current'):
                        catalog.check_current(r['ident'])
                    (promoted if r in named else rows).append(r)
                except (ValueError, KeyError):
                    continue
            if promoted:
                # Navigation results can rank above the ordinary metadata
                # search. Promote exact titles only in the browse response.
                groups.append((5, promoted))
            groups.append((1.25 if i==0 else .75, rows))
        if full and not city:
            try:
                pages = page_hits(catalog,name,names,[*expansions,query] if expansions else queries)
                groups.append((1.6,pages))
            except sqlite3.OperationalError:
                warnings.append('pages_unavailable')
    return rank(groups,preferred,query,18 if full else 9,cities,scope_words), warnings
