"""Read-only adapters shared by contextual research and the graph explorer.

The owner's catalog performs source registration, path and fingerprint checks.
Catalog descriptions and page matches stay retrieval context, never decisions.
"""
import copy,functools,hashlib,importlib.util,json,os,pathlib,re,sqlite3,threading,time
from contextlib import closing
from urllib.parse import quote, urlsplit
from municipal_assets import registered_asset
from municipal_intelligence_refresh import protocol_policy
ROOT=pathlib.Path(__file__).resolve().parent
PROJECT=ROOT.parents[1]
CORPUS=PROJECT/'municipal_data/database/corpus.sqlite3'
GRAPH=PROJECT/'development/municipal_corpus_research/data/research.sqlite3'
GRAPH_ENTITIES='municipal_entity_view'
SNAPSHOT_CONFIG=pathlib.Path(os.environ.get('MUNICIPAL_CATALOG_CONFIG', str(ROOT/'data/catalog_snapshot.json')))
# Existing registered identifiers, shared with the research presentation layer.
# This is an exact identity mapping, not a name-similarity rule.
CATALOG_ALIASES={'municipality-tel-aviv':'Tel Aviv-Yafo'}
spec=importlib.util.spec_from_file_location('municipal_source_library',PROJECT/'municipal_data/explorer/server.py')
library=importlib.util.module_from_spec(spec);spec.loader.exec_module(library)

_catalog_lock=threading.Lock()
_recent_catalog=None
_recent_catalog_at=0
_resident_catalog=None


def use_resident_catalog(catalog):
    """Bind this process to an immutable resident source edition."""
    global _resident_catalog
    _resident_catalog = catalog

CATALOG_DISPLAY_MAX_AGE_SECONDS=5
@functools.lru_cache(maxsize=1)
def _catalog(version):
    if SNAPSHOT_CONFIG.exists():
        from municipal_intelligence_refresh.snapshot_catalog import pinned_catalog
        return protocol_policy.catalog_metadata(pinned_catalog(library,json.loads(SNAPSHOT_CONFIG.read_text()),CORPUS))
    return protocol_policy.catalog_metadata(library.Catalog())
def catalog(recent=False):
    # lru_cache may run the same missing entry concurrently. Catalog building
    # also validates paths in Python, so duplicate builds can exhaust the
    # owner's wall-clock query limit even when the SQL itself is fast.
    # Serialize refreshes, including the version check, without weakening
    # source admission, read-only access, or the original reader deadline.
    global _recent_catalog,_recent_catalog_at
    if _resident_catalog is not None:
        return _resident_catalog
    with _catalog_lock:
        # Only display metadata may use this brief snapshot. Source and
        # document-content routes still request the current version below.
        if recent and _recent_catalog is not None and time.monotonic()-_recent_catalog_at<CATALOG_DISPLAY_MAX_AGE_SECONDS:
            return _recent_catalog
        version=[]
        # A research run can pin catalog membership without copying the large
        # text index or following arrivals from the source owner's importer.
        tracked=[CORPUS,CORPUS.with_name(CORPUS.name+'-wal')]
        if SNAPSHOT_CONFIG.exists():
            tracked=[SNAPSHOT_CONFIG,registered_asset(json.loads(SNAPSHOT_CONFIG.read_text())['snapshot_database'])]
        if protocol_policy.CONFIG.exists():
            tracked += [protocol_policy.CONFIG, registered_asset(json.loads(protocol_policy.CONFIG.read_text())['path'])]
        for path in tracked:
            try:
                state=path.stat();version.append((state.st_mtime_ns,state.st_size))
            except FileNotFoundError:
                if path==CORPUS:raise
                version.append(None)
        result=_catalog(tuple(version))
        _recent_catalog=result;_recent_catalog_at=time.monotonic()
        return result
def city_id(name):return 'municipality-'+re.sub(r'[^a-z0-9]+','-',name.casefold()).strip('-')
@functools.lru_cache(maxsize=2)
def registered_city_names(selected):
    # A catalog object is already bound to one metadata version. Read names
    # once for that version instead of scanning the full catalog for each
    # header entry. Query metadata so protected-only authorities remain valid.
    with library.connection(getattr(selected,'metadata_database',CORPUS)) as c:
        return tuple(r[0] for r in c.execute('SELECT DISTINCT municipality FROM documents WHERE municipality IS NOT NULL'))
def city_name(identifier):
    if not identifier:return ''
    # A protected-only catalog city is still a valid filter, with zero
    # accessible results. It must not silently expand to other cities.
    selected=catalog(recent=True)
    names=registered_city_names(selected)
    # Resolve only registered names/IDs. Unknown filters cannot widen to all cities.
    match=next((name for name in names if identifier in [name,city_id(name)]),None)
    match=match or CATALOG_ALIASES.get(identifier)
    if not match:raise ValueError('Unknown municipality filter')
    return match
def stats(selected=None):
    selected=selected or catalog(recent=True)
    data=selected.stats()
    with library.connection(getattr(selected,'metadata_database',CORPUS)) as c:
        data['catalog_rows']=c.execute('SELECT count(*) FROM documents').fetchone()[0]
        # A live total may advance while a display snapshot is in use. New
        # arrivals are not protected records; count explicit exclusions.
        data['protected_catalog_rows']=c.execute("SELECT count(*) FROM documents WHERE retrieval_status IN ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli')").fetchone()[0]
    data['display_catalog_max_age_seconds']=CATALOG_DISPLAY_MAX_AGE_SECONDS
    data['semantic_limit']='Imported source text is unvalidated retrieval context. Only separately reviewed relationships are findings.'
    return data

def publisher_url(value):
    try:
        return urlsplit(value or '')
    except ValueError:
        return urlsplit('')


def municipality_document_counts(identifier):
    """Count accessible live database records, independently of the browsing snapshot."""
    if not identifier:
        raise ValueError('Municipality required')
    name = city_name(identifier)
    counts = dict(municipal=0, affiliate=0, public=0, external=0, unclassified=0)
    with closing(library.connection(CORPUS)) as db:
        authority = db.execute('SELECT primary_site_candidate FROM municipal_authority_catalog WHERE municipality=?', (name,)).fetchone()
        site = publisher_url(authority[0] if authority else None)
        city_host = (site.hostname or '').removeprefix('www.')
        city_path = site.path.rstrip('/')
        rows = db.execute("""
            SELECT metadata_json FROM documents
            WHERE municipality=? AND source_path IS NOT NULL AND source_path<>''
              AND coalesce(retrieval_status,'') NOT LIKE 'sealed%'
              AND coalesce(retrieval_status,'') NOT LIKE 'excluded%'
        """, (name,))
        for (raw_metadata,) in rows:
            metadata = json.loads(raw_metadata or '{}')
            origin = metadata.get('publisher_origin') or {}
            scope = origin.get('scope')
            publisher = origin.get('publisher') or {}
            url = publisher_url(origin.get('source_url') or metadata.get('final_url') or metadata.get('source_url'))
            host = (publisher.get('host') or url.hostname or '').removeprefix('www.').lower()
            # Saved publisher information takes precedence over the delivery URL.
            if scope in {'municipal_source', 'municipal_council'}:
                category = 'municipal'
            elif scope == 'municipal_affiliate':
                category = 'affiliate'
            elif not scope and (
                metadata.get('source_capture_type') == 'official_public_municipal_written_post_representation'
                or (city_host and host == city_host
                    and (not city_path or url.path == city_path or url.path.startswith(city_path + '/')))
            ):
                category = 'municipal'
            elif host == 'gov.il' or host.endswith(('.gov.il', '.muni.il')) or publisher.get('kind') == 'central_bank':
                category = 'public'
            elif scope == 'external_context':
                category = 'external'
            else:
                category = 'unclassified'
            counts[category] += 1
    return {'total': sum(counts.values()), 'by_publisher': counts}


@functools.lru_cache(maxsize=4)
def _municipal_catalog(name, version):
    return protocol_policy.catalog_metadata(library.Catalog(municipality=name), require_all=False)


def municipal_catalog(name):
    if not name:
        raise ValueError('Municipality required for current documents')
    # Keep the live browser scoped to one municipality without changing the
    # snapshot used by saved research. Importer writes invalidate this cache.
    version = []
    database = CORPUS.resolve()
    for path in (database, database.with_name(database.name + '-wal'), protocol_policy.CONFIG):
        try:
            stat = path.stat()
            version.append((stat.st_ino, stat.st_mtime_ns, stat.st_size))
        except FileNotFoundError:
            version.append(None)
    return _municipal_catalog(name, tuple(version))


def search(params, *, live=False):
    values=dict(params)
    if values.get('municipality'):values['municipality']=city_name(values['municipality'])
    selected=municipal_catalog(values.get('municipality')) if live else catalog()
    start,end=values.get('date_from',''),values.get('date_to','')
    if start or end:
        for value in [start,end]:
            if value and not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):raise ValueError('Invalid catalog date filter')
        # Filter the saved catalog date only. Do not turn a filename year or
        # a date mentioned in page text into the document's decision date.
        selected=copy.copy(selected)
        selected.rows={i:r for i,r in selected.rows.items()
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}',str(r.get('catalog_date') or ''))
            and (not start or r['catalog_date']>=start) and (not end or r['catalog_date']<=end)}
        selected.ordered=[i for i in selected.ordered if i in selected.rows]
    result=selected.search(values);result['retrieval_only']=True
    for row in result['results']:
        row['municipality_id']=city_id(row['municipality'])
        row['semantic_status']=selected.rows[row['id']]['semantic_status']
        for key in ('reviewed_meeting_year', 'reviewed_source_kind', 'reviewed_date_role', 'metadata_review'):
            if key in selected.rows[row['id']]:row[key]=selected.rows[row['id']][key]
    return result
def enrich_search(value,params):
    """Attach corpus discovery separately from admitted decision results."""
    value=copy.deepcopy(value)
    found=search({'q':params.get('query',''),'municipality':params.get('city','')})
    value['corpus_results']=found['results'];value['corpus_total']=found['total']
    return value
def detail(identifier,page=1):
    selected=catalog()
    result=selected.detail(identifier,page)
    for key in ('reviewed_meeting_year','reviewed_source_kind','reviewed_date_role','metadata_review'):
        if key in selected.rows[identifier]:result[key]=selected.rows[identifier][key]
    return result
def source(identifier, *, live=False, municipality=''):
    if not live:
        return catalog().source(identifier)
    selected = municipal_catalog(city_name(municipality))
    # Re-check the current identity and access status before serving the file.
    with closing(library.connection(CORPUS)) as db:
        row = db.execute('SELECT sha256, retrieval_status FROM documents WHERE id=? AND municipality=?',
                         (identifier, selected.rows[identifier]['municipality'])).fetchone()
    if not row or row['sha256'] != selected.rows[identifier]['sha256'] or (row['retrieval_status'] or '').startswith(('sealed', 'excluded')):
        raise ValueError('Saved document identity or access changed')
    return selected.source(identifier)
def archive(query,city='',offset=0):
    """Existing archive UI contract, using current corpus page-level matches."""
    name=city_name(city);expr=library.expression(query)
    if not expr:return {'count':0,'results':[],'retrieval_only':True,'offset':offset}
    values=[expr];where="page_search MATCH ? AND d.retrieval_status NOT LIKE 'sealed%' AND d.retrieval_status NOT LIKE 'excluded%'"
    if name:where+=' AND d.municipality=?';values.append(name)
    join='page_search s JOIN documents d ON d.id=s.document_id'
    selected=catalog()
    with library.connection() as c:
        if hasattr(selected,'metadata_database'):
            c.execute('ATTACH DATABASE ? AS pinned',(selected.metadata_database.as_uri()+'?mode=ro',))
            join+=' JOIN pinned.documents pin ON pin.id=d.id AND pin.sha256=d.sha256'
        count=c.execute('SELECT count(*) FROM '+join+' WHERE '+where,values).fetchone()[0]
        rows=c.execute('SELECT d.id,d.municipality,s.page,d.retrieval_status,d.semantic_status FROM '+join+' WHERE '+where+' ORDER BY rank,d.id,CAST(s.page AS INTEGER) LIMIT 20 OFFSET ?',values+[max(0,int(offset))]).fetchall()
    results=[]
    for row in rows:
        d=dict(row)
        if d['id'] not in selected.rows:continue
        d['municipality_he']=d['municipality'];d['source_href']='/context-api/corpus-source/'+quote(d['id'])+'?research=1#page='+str(d['page'])
        results.append(d)
    return {'count':count,'results':results,'offset':offset,'retrieval_only':True,'partial_query_match':False}

def cards(selected=None):
    index=ROOT/'data/card_bundles.json'
    paths=json.loads(index.read_text())['paths'] if index.exists() else [str(ROOT/'data/cards.json')]
    rows=[];known=set()
    for path in paths:
        path = registered_asset(path)
        if not path.exists():raise ValueError('Reviewed presentation bundle missing')
        data=json.loads(path.read_text())
        for source,expected in data['input_hashes'].items():
            if hashlib.sha256(registered_asset(source).read_bytes()).hexdigest()!=expected:raise ValueError('Reviewed presentation input changed')
        approved_path=data.get('reviewed_payload_path')
        if approved_path:
            if approved_path not in data['input_hashes']:raise ValueError('Card content review is not hash-bound')
            approved={c['id']:c for c in json.loads(registered_asset(approved_path).read_text())['cases']}
            for card in data['cards']:
                case=approved.get(card.get('site_case_id'))
                if not case or any(card[k]!=case[k] for k in ['title_he','body_he','limit_he','questions_he']):
                    raise ValueError('Card content differs from its admitted case')
        for card in data['cards']:
            if card['id'] in known:raise ValueError('Duplicate reviewed presentation identity')
            known.add(card['id']);rows.append(card)
    # The expanded corpus moved originals into its registered source tree.
    # Resolve unchanged source identity by fingerprint, never by filename.
    registered={row['sha256']:row for row in (selected or catalog(recent=True)).rows.values()}
    with sqlite3.connect('file:'+str(GRAPH)+'?mode=ro',uri=True) as c:
        findings={ident:json.loads(payload) for ident,payload in c.execute('SELECT id,payload_json FROM findings')}
    for card in rows:
        seen={item['id'] for item in card['sources']}
        for edge in findings.get(card['id'],{}).get('graph_edges',[]):
            for reference in edge.get('evidence',[]):
                original=registered.get(reference.get('sha256'))
                if original and original['id'] not in seen:
                    seen.add(original['id'])
                    card['sources'].append({'id':original['id'],'label':original['title'],
                        'href':'/context-api/corpus-source/'+quote(original['id'])+'?research=1',
                        'locator':reference.get('pages')})
    return rows

def accepted_connections(city=''):
    name=city_name(city) if city else None
    with sqlite3.connect('file:'+str(GRAPH)+'?mode=ro',uri=True) as c:
        c.row_factory=sqlite3.Row
        edges=[dict(r) for r in c.execute(f'''SELECT e.id,e.subject_id,e.predicate,e.object_id,a.label AS subject_label,b.label AS object_label,a.municipality,b.municipality AS other_municipality
           FROM accepted_edges e JOIN {GRAPH_ENTITIES} a ON a.id=e.subject_id JOIN {GRAPH_ENTITIES} b ON b.id=e.object_id
           UNION ALL SELECT e.id,e.subject_id,e.predicate,e.object_id,a.label,b.label,a.municipality,b.municipality
           FROM accepted_integration_links e JOIN {GRAPH_ENTITIES} a ON a.id=e.subject_id JOIN {GRAPH_ENTITIES} b ON b.id=e.object_id''')]
    if name:edges=[e for e in edges if any(v in [name,city_id(name)] for v in [e['municipality'],e['other_municipality']])]
    return edges

def question_record_links(connections, collection):
    """Resolve accepted question edges to decisions the right panel can open."""
    targets = {}
    for record in collection['episodes']:
        rid = record['id']
        # These are the three registered identifiers used by the graph writer.
        for ident in (rid, 'record:' + rid, 'episode:' + rid):
            targets[ident] = (record['municipality_id'], rid)
    links = {}
    for edge in connections:
        if edge['predicate'] == 'asks_about_documented_decision' and edge['object_id'] in targets:
            city_id, rid = targets[edge['object_id']]
            ids = links.setdefault((edge['subject_id'], city_id), [])
            if rid not in ids:
                ids.append(rid)
    return links

def project(data):
    """Research-mode enrichment only; no source document becomes an episode."""
    data=copy.deepcopy(data);known={m['name']:m['id'] for m in data['municipalities']}
    # Keep counts, source links and authority names on one catalog snapshot
    # even when the source database changes during this response.
    selected=catalog(recent=True)
    live=stats(selected);rows=cards(selected);available={name for name,count in live['municipalities']}
    for name in sorted(available):
        if name not in known:
            ident=city_id(name);known[name]=ident
            data['municipalities'].append({'id':ident,'name':name})
            data['hebrew_presentation']['municipalities'][ident]=name
    episode_cities={e['municipality_id'] for e in data['episodes']}
    # The decision renderer previously removed authorities without reviewed
    # episodes. Source counts give it an explicit, separate admission reason.
    # Prefer an existing active alias so one authority is not listed twice.
    for name,count in live['municipalities']:
        matches=[m for m in data['municipalities'] if m['id'] in [city_id(name),known.get(name)]
                 or (m.get('archive_count') and city_name(m['id'])==name)]
        preferred=max(matches,key=lambda m:(m['id'] in episode_cities,bool(m.get('archive_count')),m['id']==city_id(name)))
        preferred['source_count']=count;preferred['corpus_municipality']=name
        # Older reviewed records can use a registered city alias. Each active
        # alias must show the same corpus count instead of a false zero.
        for match in matches:
            if match['id'] in episode_cities:
                match['source_count']=count;match['corpus_municipality']=name
        known[name]=preferred['id']
    # Some authorities already existed as catalog-only entries and therefore
    # skipped the new-entry branch above. Never replace their real name with
    # an absent translation in the shared renderer.
    for municipality in data['municipalities']:
        label=data['hebrew_presentation']['municipalities'].get(municipality['id'])
        if not isinstance(label,str) or not label.strip():
            data['hebrew_presentation']['municipalities'][municipality['id']]=municipality['name']
    connections = accepted_connections()
    question_records = question_record_links(connections, data)
    for row in rows:
        row['municipality_id']=known[row['municipality']]
        row['graph_href']='http://127.0.0.1:8785/?entity='+quote(row['entity_id'],safe='')
        # A card and its story are two views of one reviewed case. Reuse its
        # existing questions instead of doubling the resident-menu count.
        if row.get('site_case_id') in {c['id'] for c in data.get('citizen_research',{}).get('cases',[])}:
            continue
        for i,q in enumerate(row['questions_he']):
            qid = 'intelligence:'+row['id']+':q'+str(i+1)
            data['citizen_questions'].append({'id':qid,
                'municipality_id':row['municipality_id'],'question_he':q,'aspect_he':'מחקר מבוסס מקורות',
                'route':{'municipality':row['municipality_id'],'view':'stories'},
                'source_record_ids':question_records.get((qid, row['municipality_id']), []),
                'layer_ids':[],'resident_demand_measured':False,'validation_status':'source_reviewed_ai',
                'review_ref':row['review_path'],'intelligence_card_id':row['id']})
    data['research_intelligence']={'cards':rows,'corpus':live,'graph_href':'http://127.0.0.1:8785/',
        'source_discovery_href':'http://127.0.0.1:8770/','human_review':'not_performed',
        'automatic_inference':False,'reviewed_connections':len(connections)}
    data['research_mode']['expanded_corpus']=True
    policy=protocol_policy.policy()
    if policy:
        # Catalog-only authorities are appended after decision projection.
        # Their counts must reflect admitted protocols, not stale catalog zeros.
        from collections import Counter
        counts=Counter(e['municipality_id'] for e in data['episodes'])
        for municipality in data['municipalities']:
            if municipality['id'] in policy['municipality_ids']:
                municipality['episode_count']=counts[municipality['id']]
    return data

def decorate_context(value,city=''):
    value=copy.deepcopy(value);selected=catalog(recent=True);live=stats(selected);name=city_name(city) if city else ''
    rows=[r for r in selected.rows.values() if not name or r['municipality']==name]
    counts={}
    for row in rows:counts[row['retrieval_status']]=counts.get(row['retrieval_status'],0)+1
    counts.setdefault('image_only_needs_text',0);counts.setdefault('sealed_not_opened',0)
    value['coverage']['inventory']={'documents':len(rows),'text_pages':sum(r['text_pages'] for r in rows),'pages':sum(r['pages'] for r in rows),'statuses':counts}
    value['expanded_source_corpus']={k:live[k] for k in ['documents','authorities','pages','text_pages','facebook_captions']}
    return value
