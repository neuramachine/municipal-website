"""Publish reviewed city packs and their evidence into the municipal research preview."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def city_pack(db, city):
    if not db.execute("select 1 from sqlite_master where name='resident_geography'").fetchone():
        return None
    row = db.execute('select pack from resident_geography where city=?', (city,)).fetchone()
    if not row:
        return None
    pack = json.loads(row[0])
    # The archive stores the full survey. Serve the same selection and titles
    # as the resident menu, including for a visitor opening a saved answer.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='menu_questions'").fetchone():
        titles = dict(db.execute("SELECT id,title FROM menu_questions WHERE city=? AND kind='renter-question'", (city,)))
        pack["renters"] = [dict(q, title=titles[q["id"]]) for q in pack["renters"] if q["id"] in titles]
        from municipal_website.reader_relationships import project_geography
        map_titles = dict(db.execute("SELECT id,title FROM menu_questions WHERE city=? AND kind='map-question'", (city,)))
        project_geography(pack, map_titles)
    from municipal_intelligence_refresh.resident_geography.evidence_places import evidence_places
    from municipal_intelligence_refresh.resident_geography.local_maps import read_edition, project_questions
    edition=read_edition(db,city)
    if edition:project_questions(pack,edition)
    pack['decision_places'] = evidence_places(db, city, pack, edition)
    if 'records' in pack['decision_places']:
        from municipal_intelligence_refresh.resident_geography.place_connections import connect_places
        connect_places(db, city, pack, pack['decision_places'])
        if edition and edition.get('address_updates'):
            from municipal_intelligence_refresh.resident_geography.address_updates import finish_addresses
            finish_addresses(edition, pack['decision_places'])
    return pack


def register_archived_sources(db, folder, sources):
    # The ordinary catalogue has a historical cutoff. Bind research citations to
    # the exact reviewed file in the preview's existing content-addressed viewer.
    root = HERE.parents[2]/'municipal_data/sources'
    for filename in ('renters/sources/evidence.json', 'renters/facebook-sources.json'):
        for item in json.loads((folder/filename).read_bytes())['sources']:
            if not item.get('corpus_id') or 'renters:'+item['id'] not in sources:
                continue
            path = Path(item.get('original_file') or item['archive_original_file']).resolve()
            digest = item.get('sha256') or item['archive_original_sha256']
            if root not in path.parents or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError('Archived source changed: '+item['id'])
            db.execute('insert into sources values (?,?,?,?,?) on conflict(sha) do nothing',
                       (digest, str(path), path.suffix.lstrip('.'), item['url'], ''))


def apply(db):
    db.execute("create table if not exists resident_geography(city text primary key references cities(id), pack text not null)")
    db.execute("""create table if not exists resident_geography_decisions(
        record_id text primary key references records(id), city text not null references resident_geography(city),
        layers text not null, reason text not null)""")
    db.execute("""create table if not exists resident_geography_edges(
        city text not null references resident_geography(city), question text not null, relation text not null,
        target text not null, explanation text not null, primary key(city,question,relation,target))""")
    for path in sorted(HERE.glob('*/release.json')):
        folder = path.parent
        pack = json.loads(path.read_bytes())
        for rel, expected in pack['checks'].items():
            if hashlib.sha256((folder/rel).read_bytes()).hexdigest()!=expected:
                raise ValueError('Reviewed geographic evidence changed: '+rel)
        if pack['questions']!=json.loads((folder/'final-questions.json').read_bytes()) or pack['renters']!=json.loads((folder/'renters/final.json').read_bytes())['items']:
            raise ValueError('Published wording differs from the final source review')
        city = pack['city']
        sources, features = pack['sources'], pack['features']
        register_archived_sources(db, folder, sources)
        rows = pack['questions'] + pack['renters']
        if len({q['id'] for q in rows}) != len(rows):
            raise ValueError('Duplicate question in '+city)
        policy = pack['decisions']
        db.execute("""insert into resident_geography values (?,?)
            on conflict(city) do update set pack=excluded.pack""", (city, encode(pack)))
        db.execute('delete from resident_geography_decisions where city=?', (city,))
        for rid, ruling in policy.items():
            if not db.execute('select 1 from records r join issues i on r.issue=i.id where r.id=? and i.city=? and r.is_decision=1', (rid,city)).fetchone():
                raise ValueError('Decision does not belong to the published city: '+rid)
            db.execute('insert into resident_geography_decisions values (?,?,?,?)',
                       (rid, city, encode(ruling['layers']), ruling['reason']))
        edges = []
        for q in rows:
            def add(relation, target, why):
                edges.append((city, q['id'], relation, target, why))
            for s in q['sources']:
                add('source', s, sources[s]['title'])
            if 'group' in q:
                add('survey_criterion','survey',q['criterion']+' · '+str(q['percent'])+'% מהמשתתפים בסקר הארצי')
            mapped = q.get('features', []) + [f for choice in q.get('choices', []) for f in choice['features']]
            for f in dict.fromkeys(mapped):
                add('map_feature', f, features[f]['name_he'])
            for d in q.get('decisions', []):
                if d['id'] not in policy:
                    raise ValueError('Unreviewed decision link: '+d['id'])
                add('decision', d['id'], d['why'])
            for item in q.get('related', []):
                if item not in {x['id'] for x in pack['questions']}:
                    raise ValueError('Missing linked geographic answer: '+item)
                add('related_question',item,next(x['title'] for x in pack['questions'] if x['id']==item))
        db.execute('delete from resident_geography_edges where city=?', (city,))
        db.executemany('insert into resident_geography_edges values (?,?,?,?,?)', edges)
        for file in sorted(folder.rglob('*.json')):
            if file.name in {'delivery-manifest.json','result-files.json'}:
                continue
            raw = file.read_bytes()
            db.execute("""insert into research_results values (?,?,?) on conflict(name)
                do update set sha256=excluded.sha256,payload_json=excluded.payload_json""",
                ('resident-geography/'+str(file.relative_to(HERE)),hashlib.sha256(raw).hexdigest(),raw.decode()))

    from municipal_intelligence_refresh.resident_geography.local_maps import publish as publish_local_map
    for path in sorted((HERE/'local_sources').glob('*/geography.json')):
        if db.execute('select 1 from resident_geography where city=?',(json.loads(path.read_bytes())['city'],)).fetchone():
            publish_local_map(db,path.parent)
