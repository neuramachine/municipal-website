"""Project checked records into the decision dashboard only when embedded in the progress preview."""
import json
import logging
import sqlite3
from collections import Counter
from pathlib import Path

HERE=Path(__file__).resolve().parent
PILOT=HERE.parent/'progress_pilot/pilot.sqlite3'
PREFIX='citizen-source:progress-intake-'

def collection_config():
    from citizen_semantics import read
    paths=[HERE/'source-registry.json',HERE/'prior-selectable.json']
    with sqlite3.connect((HERE/'decisions.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        cards=[json.loads(r[0]) for r in db.execute('select card_json from decisions order by rowid')]
    prior=read(paths[1]);registry={s['id']:s for s in read(paths[0])['sources']+prior['sources']}
    # Read the cards from the same database as the visible timelines. A prepared
    # release is invisible until its transaction has committed.
    with sqlite3.connect(PILOT.as_uri()+'?mode=ro',uri=True) as db:
        if db.execute("select 1 from sqlite_master where name='tel_aviv_reviewed_decisions'").fetchone():
            path=HERE.parent/'tel_aviv_refresh/source-registry.json'
            paths.append(path)
            registry.update({s['id']:s for s in read(path)['sources']})
            cards.extend(json.loads(r[0]) for r in db.execute('select card_json from tel_aviv_reviewed_decisions order by rowid'))
        if db.execute("select 1 from sqlite_master where name='published_preview_cities'").fetchone():
            for city, path in db.execute('select city,registry_path from published_preview_cities order by city'):
                paths.append(Path(path))
                registry.update({s['id']:s for s in read(Path(path))['sources']})
                cards.extend(json.loads(r[0]) for r in db.execute(
                    'select card_json from published_preview_decisions where city=? order by rowid',(city,)))
    return dict(new_records=cards+prior['new_records'],source_registries=[str(p) for p in paths],source_titles={},text_hashes={}),registry

def source_file(identifier,page=None,raw=False):
    from citizen_semantics import source_file as original
    config,_=collection_config()
    return original(identifier,page,raw,config=config)

def add_published_stories(db, data, episodes):
    """Expose reviewed progress histories through the existing Stories catalogue."""
    from citizen_semantics import primary_route, record_source_view

    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='published_preview_stories'").fetchone():
        return
    graph = data['topic_graph']
    context = data['context_research']
    query = '''SELECT i.*,s.summary,h.stages_json,q.title AS lead
               FROM published_preview_stories s JOIN issues i ON i.id=s.issue
               JOIN published_preview_histories h ON h.issue=i.id
               JOIN questions q ON q.id=s.lead_question AND q.issue=i.id'''
    def publish(row, city, issue, case, ids, kind, lead=None):
        events = []
        for rid in ids:
            record = episodes[rid]
            if record['municipality_id'] != city:
                raise ValueError('Published story crosses municipalities')
            events.append(dict(id='record-' + rid, source_episode_id=rid, episode_id=rid,
                               date=record['date'], date_kind=record['date_role'], record_kind='reviewed_episode',
                               claim_ids=record['claim_ids'], evidence_ids=record['evidence_ids'], text=record['summary']))
        sid = 'research:' + case
        topics = dict.fromkeys(t for a in graph['assignments'] if a['episode_id'] in ids for t in a['topic_ids'])
        story = dict(id=sid, municipality_id=city, topic_ids=list(topics), kind='research_context',
                     label=row['title'], description=row['summary'], limitation=row['gap'], events=events,
                     links=[], research_case_id=case, display_kind_he=kind, catalogue_label_he='סיפור רוחב' if lead else 'עניין שנחקר',
                     review_status='independently_reviewed_codex')
        if lead:
            story['reviewed_question_id'] = lead
        graph['scenarios'].append(story)
        data['hebrew_presentation']['stories'][sid] = dict(label=row['title'], description=row['summary'],
                                                            limitation=row['gap'])
        view = record_source_view(data, ids, 'context:' + case)
        context['cases'][case] = dict(id=case, municipality_id=city, member_ids=ids, seed_ids=ids,
            title_he=row['title'], summary_he=row['summary'], limit_he=row['gap'],
            question=dict(question_he=row['lead'], rationale_he=row['why'], evidence_needs=[], unknown_he=row['gap']),
            contexts=[dict(id=case + ':sources', title_he=row['title'], body_he=row['summary'],
                           limit_he=row['gap'], source_refs=[], source_view=view)],
            delta_he=row['why'], pilot_id=issue, review_status='independently_reviewed_codex')
        context['case_routes'][case] = primary_route(story)

    # Published histories can cite a decision filed under a different topic in
    # the same municipality. Resolve each saved milestone to its own record.
    members = dict(db.execute('''SELECT m.id,r.id FROM milestones m
        JOIN records r ON r.id=m.record AND r.milestone=m.id
        WHERE r.is_decision=1 AND r.original_live=1'''))
    for row in db.execute(query):
        issue, city = row['id'], row['city']
        stages = json.loads(row['stages_json'])
        ids = [members.get(stage) for stage in stages]
        unresolved = [stage for stage,rid in zip(stages, ids)
                      if rid not in episodes or episodes[rid]['municipality_id'] != city]
        if not stages or unresolved:
            logging.getLogger(__name__).warning('Skipping published story %s with unresolved stages: %s',
                                                issue, unresolved or 'empty history')
            continue
        publish(row, city, issue, 'progress:' + issue, ids, 'סיפור מקומי')

    if db.execute("SELECT 1 FROM sqlite_master WHERE name='published_cross_topic_stories'").fetchone():
        query = '''SELECT s.id AS scenario,s.city,s.issue,s.title,s.reason AS summary,s.limitation AS gap,
                   q.id AS question,q.title AS lead,q.records,json_extract(m.detail,'$.action') AS why
                   FROM published_cross_topic_stories c JOIN research_scenarios s ON s.id=c.scenario
                   JOIN questions q ON q.id=c.lead_question AND q.city=s.city
                   JOIN menu_questions m ON m.city=q.city AND m.kind='question' AND m.id=q.id'''
        for row in db.execute(query):
            ids = sorted(json.loads(row['records']), key=lambda rid: (episodes[rid]['date'] or '', rid))
            publish(row, row['city'], row['issue'], row['scenario'], ids, 'סיפור רוחב', row['question'])


def project(data):
    from research_identity import aliases
    from citizen_semantics import add_reviewed_records
    from municipal_intelligence_refresh.progress_pilot.build import RELATIONS, published_decision_types, published_decision_subjects
    cities=aliases()
    config,registry=collection_config()
    add_reviewed_records(data,config,registry)
    profiles=data['resident_decision_context']
    episodes={r['id']:r for r in data['episodes']}
    with sqlite3.connect(PILOT.as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        if db.execute("select 1 from sqlite_master where name='published_preview_decisions'").fetchone():
            types = published_decision_types(db)
            subjects = published_decision_subjects(db)
            statuses = data['hebrew_presentation']['statuses']
            distinct_outcomes = {'rejected': 'ההצעה לא התקבלה', 'deferred': 'נדחה למועד אחר'}
            for row in db.execute("""select d.id,r.is_decision from published_preview_decisions d
                    join records r on r.id=d.id
                    join milestones m on m.id=r.milestone and m.record=d.id"""):
                record = episodes[row['id']]
                if not row['is_decision'] and record['id'] not in types:
                    continue
                if row['is_decision']:
                    record['is_protocol_decision'] = True
                else:
                    record['is_protocol_item'] = True
                # The source review and the council's procedural outcome are separate.
                if record['procedural_status'] == 'research:reviewed_source':
                    outcome = record['action']
                    if outcome in distinct_outcomes:
                        status = 'protocol:' + outcome
                        statuses[status] = distinct_outcomes[outcome]
                    elif outcome in statuses:
                        status = outcome
                    elif record['id'] in types:
                        procedure = types[record['id']]
                        status = procedure['code']
                        statuses.setdefault(status, procedure['label_he'])
                    else:
                        status = 'protocol:unclassified'
                        statuses[status] = 'תוצאת ההחלטה טרם סווגה'
                    record['procedural_status'] = status
                if record['id'] in types:
                    record['decision_type'] = types[record['id']]
                    record['action'] = record['decision_type']['code']
                if record['id'] in subjects:
                    record['decision_subject'] = subjects[record['id']]
        # Older validated timeline decisions now have native destinations too.
        # For links from new records, include earlier reviewed history when directly supported.
        pair_query="""select p.*, l.relation from preview_pairs p join records r on r.id=p.src
            left join records t on t.id=p.dst
            left join links l on l.src=r.milestone and l.dst=t.milestone
            order by p.src,p.rank"""
        additions={}
        for p in db.execute(pair_query):
            assert p['src'] in episodes and p['dst'] in episodes
            a=episodes[p['src']]['municipality_id'];b=episodes[p['dst']]['municipality_id']
            assert cities.get(a,a)==cities.get(b,b)
            link = dict(id=p['src']+'~'+p['dst'], other=p['dst'], theme_he=p['theme'], reason_he=p['reason'],
                        limit_he=p['limitation'], additional_context_he='', questions=[])
            if episodes[p['src']].get('is_protocol_decision') and p['relation'] in RELATIONS:
                link['relation_label_he'] = RELATIONS[p['relation']]
            additions.setdefault(p['src'],[]).append(link)
        for c in config['new_records']:
            profiles.setdefault(c['id'],dict(municipality_id=c['municipality_id'],direct=[],links=[],related_documents=[]))
        for rid,new in additions.items():
            row=profiles.setdefault(rid,dict(municipality_id=episodes[rid]['municipality_id'],direct=[],links=[],related_documents=[]))
            targets={l['other'] for l in new}
            row['links']=(new+[l for l in row['links'] if l['other'] not in targets])[:9]
        # The native decision panel consults this catalogue before it reads a
        # record's reviewed links. Include cities admitted by later releases.
        data['resident_context_cities'] = sorted(set(data['resident_context_cities']).union(
            profile['municipality_id'] for profile in profiles.values()))
        if db.execute("select 1 from sqlite_master where name='preview_context_documents'").fetchone():
            rows=db.execute("""select d.*,m.source_title,m.pages,m.sha,m.heading,m.issuer
                from preview_context_documents d join milestones m on m.id=d.stage_id
                order by d.record_id,d.rank,d.stage_id""")
            for evidence in rows:
                rid=evidence['record_id']
                assert rid in episodes
                profile=profiles.setdefault(rid,dict(municipality_id=episodes[rid]['municipality_id'],direct=[],links=[]))
                pages=json.loads(evidence['pages'])
                copy='http://127.0.0.1:8794/source?id='+evidence['sha']
                # Each link already targets the cited page in the checked copy. The
                # existing renderer also accepts sources without print pagination.
                refs=[dict(label=evidence['source_title']+' · עמ׳ '+str(p),href=copy+'#page='+str(p),pages=[]) for p in pages]
                if not refs:refs=[dict(label=evidence['source_title'],href=copy,pages=[])]
                profile.setdefault('context_documents',[]).append(dict(title_he=evidence['heading'],
                    reason_he=evidence['reason'],limit_he=evidence['limitation'],references=refs))
        add_published_stories(db, data, episodes)
    counts=Counter(e['municipality_id'] for e in data['episodes'])
    updated={e['municipality_id'] for e in config['new_records']}
    for city in data['municipalities']:
        if city['id'] in updated:city['episode_count']=counts[city['id']]
    return data

# The MDA motion discusses the mapped emergency-campus alternative and allocates a different
# site. That layer is available in the evidence viewer, never as the selected parcel on the map.
RECORD_PLANS={'intake-ta-school-june':'ta-nordau-plan','intake-ta-school-july':'ta-nordau-plan','archive-jf':'je-taylor-map'}

def release_features(db,rid):
    if not db.execute("select 1 from sqlite_master where name='published_preview_locations'").fetchone():
        return None
    if db.execute("select 1 from sqlite_master where name='resident_local_maps'").fetchone():
        # Detail links must resolve the same reviewed locations as the timeline,
        # including corrections made since the original edition was saved.
        from municipal_intelligence_refresh.resident_geography.local_maps import read_edition
        row=db.execute('SELECT city FROM published_preview_decisions WHERE id=?',(rid,)).fetchone()
        if row:
            edition=read_edition(db,row[0])
            if edition and rid in edition['records']:
                return edition['records'][rid]
    row=db.execute('select places_json from published_preview_locations where record_id=?',(rid,)).fetchone()
    return json.loads(row[0]) if row else None

def city_overview(city):
    """Newly admitted cities may have a map camera before any base-layer coverage."""
    with sqlite3.connect(PILOT.as_uri()+'?mode=ro',uri=True) as db:
        if not db.execute("select 1 from sqlite_master where name='published_preview_overviews'").fetchone():
            return None
        row=db.execute('select overview_json from published_preview_overviews where city=?',(city,)).fetchone()
        if not row:
            return None
        overview = json.loads(row[0])
        # Share only the reviewed office's geographic identity. A reason given
        # for one decision is not evidence about another decision.
        if db.execute("select 1 from sqlite_master where name='preview_office_references'").fetchone():
            offices = {}
            for raw, in db.execute('''select o.office_json from preview_office_references o
                join published_preview_decisions d on d.id=o.record_id where d.city=?''', (city,)):
                office = json.loads(raw)
                reference = {k:office[k] for k in ('name_he','address_he','center','points','precision','map_url','source_url')}
                offices[json.dumps(reference, sort_keys=True)] = reference
            if len(offices) == 1:
                overview['municipal_office'] = next(iter(offices.values()))
        return overview

def registered_place(rid,data,features):
    # Use the same source requirement as evidence_places. A context feature
    # with no archived location source cannot become a decision marker.
    features=[f for f in features if f.get('source_sha')]
    if not features:
        return None
    from urllib.parse import urlencode
    r=next(e for e in data['episodes'] if e['id']==rid);city=r['municipality_id'];eid=r['evidence_ids'][0]
    ev=next(e for e in data['evidence'] if e['id']==eid);page=ev['physical_pages'][0]
    href='/progress-timeline/?'+urlencode(dict(research=1,municipality=city,view='records',record=rid))
    source='/municipalities/api/source?'+urlencode(dict(research=1,id=eid,raw=1))+'#page='+str(page)
    def mention(f):
        return dict(record_id=rid,date=r['date'],title_he=r['subject'],role_he=f['limit_he'],source_refs=[eid],
                    href=href,physical_page=page,quote_he='',source_href=source,
                    location_source_url=f.get('viewer_url') or f.get('map_url'))
    def camera(f):
        # Some providers publish a downloadable layer instead of a viewer.
        # The center is only a navigation link. Preserve the original shape.
        if f.get('map_url'):
            return f['map_url']
        x,y,u,v=f['geometry']['bounds']
        return 'https://www.govmap.gov.il/?'+urlencode({'c':f'{(x+u)/2},{(y+v)/2}'})
    name=' · '.join(f['name_he'] for f in features)
    # Link a POST-based geographic search through its verified saved response.
    public=[{k:f[k] for k in ('id','kind','name_he','geometry','limit_he','provider')} |
            {'map_url':camera(f)} |
            {'source_url':camera(f) if f.get('external_source') else 'http://127.0.0.1:8794/source?id='+f['source_sha']} |
            {k:f[k] for k in ('map_symbol','role_links','local_clipped') if k in f} for f in features]
    return dict(id='preview-plan:'+rid,municipality_id=city,
                municipality_he=next(c.get('name_he') or c['name'] for c in data['municipalities'] if c['id']==city),
                kind=features[0]['kind'] if len(features)==1 else 'facility',name_he=name,
                limit_he=' '.join(f['limit_he'] for f in features),aliases=[],record_ids=[rid],
                record_count=1,mentions=[mention(f) for f in features],features=public,map_url=public[0]['map_url'],source_refs=[eid])

def place_for(rid,data):
    from urllib.parse import urlencode
    key=RECORD_PLANS.get(rid)
    with sqlite3.connect(PILOT.as_uri()+'?mode=ro',uri=True) as db:
        features=release_features(db,rid)
        if features is not None:
            return registered_place(rid,data,features)
        if key:
            raw=db.execute("select payload_json from research_results where name='expansion/map-points.json'").fetchone()
            g=json.loads(raw[0])[key]
        elif db.execute("select 1 from sqlite_master where name='preview_plan_maps'").fetchone():
            row=db.execute('select map_json from preview_plan_maps where record_id=?',(rid,)).fetchone()
            if not row:return None
            g=json.loads(row[0])
        else:return None
        src=db.execute('select original_url from sources where sha=?',(g['sha256'],)).fetchone()
    if not src or 'geometry' not in g:return None
    r=next(row for row in data['episodes'] if row['id']==rid);eid=r['evidence_ids'][0];ev=next(x for x in data['evidence'] if x['id']==eid)
    title=g['name_he']+' · '+g['number'];city=r['municipality_id'];bid='preview-plan:'+rid
    label=g.get('limit_he') or 'גבול התוכנית הרשמית '+g['number']+'. המפה מתארת את תחום התוכנית במרשם מינהל התכנון.'
    geo=dict(id='plan:'+g['number'],kind='plan',name_he=title,geometry=g['geometry'],limit_he=label,
             map_url='https://www.govmap.gov.il/?'+urlencode({'c':str(round(g['itm_x']))+','+str(round(g['itm_y'])),'z':9}),source_url=src[0],provider='מינהל התכנון')
    page=ev['physical_pages'][0];href='/progress-timeline/?'+urlencode(dict(research=1,municipality=city,view='records',record=rid))
    m=dict(record_id=rid,date=r['date'],title_he=r['subject'],role_he=label,source_refs=[eid],href=href,physical_page=page,
           quote_he='',source_href='/municipalities/api/source?'+urlencode(dict(research=1,id=eid,raw=1))+'#page='+str(page),location_source_url=g['viewer_url'])
    return dict(id=bid,municipality_id=city,municipality_he=next(c.get('name_he') or c['name'] for c in data['municipalities'] if c['id']==city),kind='plan',name_he=title,limit_he=label,aliases=[g['number']],record_ids=[rid],record_count=1,mentions=[m],features=[geo],map_url=geo['map_url'],source_refs=[eid])

def _record_context(value,data):
    ids=value.get('record_ids',[])
    if len(ids)!=1 or 'decision_map' not in value:return value
    rid=ids[0]
    with sqlite3.connect(PILOT.as_uri()+'?mode=ro',uri=True) as db:
        features=release_features(db,rid)
        office=None
        if features == [] and db.execute("select 1 from sqlite_master where name='preview_office_references'").fetchone():
            row=db.execute('select office_json from preview_office_references where record_id=?',(rid,)).fetchone()
            if row:
                office=json.loads(row[0])
    if features is not None:
        # The release owns the location evidence for these selected decisions.
        place=registered_place(rid,data,features)
        value['places']=[place] if place else []
        decision_map=value['decision_map']
        decision_map['office_as_reference']=False
        if office:
            # The office orients residents. It is not a project site for the citywide vote.
            decision_map.update(municipal_office=office,office_as_reference=True,administrative_scope=True,reviewed_no_site=True)
        decision_map['default_places']=[place['id']] if place else []
        value['layers']=[l for l in value.get('available_map_layers',[]) if l['id']=='planning' and any(f['kind']=='plan' for f in features)]
        return value
    geo=place_for(rid,data)
    if geo:
        value['places'].append(geo);value['decision_map']['default_places']=[geo['id']]
        value['decision_map']['office_as_reference']=False
        value['layers']=[l for l in value['available_map_layers'] if l['id']=='planning']
    elif rid.startswith(('intake-','progress-')) and not value['places']:
        value['decision_map']['office_as_reference']=True
    return value

def resident_geography(city):
    from municipal_intelligence_refresh.resident_geography.publish import city_pack
    with sqlite3.connect(PILOT.as_uri()+'?mode=ro',uri=True) as db:
        return city_pack(db,city)

def map_context(value,data):
    value=_record_context(value,data)
    city=value.get('municipality_id')
    if not city:return value
    with sqlite3.connect(PILOT.as_uri()+'?mode=ro',uri=True) as db:
        from municipal_intelligence_refresh.resident_geography.local_maps import read_edition, selected_atlas
        edition=read_edition(db,city)
        if edition:
            ids=value.get('record_ids',[])
            places=[registered_place(rid,data,edition['records'][rid]) for rid in ids if rid in edition['records']]
            value['places']=[place for place in places if place]
            if 'decision_map' in value:
                decision_map=value['decision_map']
                decision_map['default_places']=[place['id'] for place in value['places']]
                outside=list(dict.fromkeys(n for rid in ids for n in edition.get('outside',{}).get(rid,[])))
                if outside:
                    decision_map['local_scope_note']='מחוץ לתחום המפה המקומית: '+' · '.join(outside)+'.'
                    if not value['places']:
                        office=(city_overview(city) or {}).get('municipal_office')
                        if office:decision_map.update(municipal_office=office,office_as_reference=True)
            keys={f['id'] for place in value['places'] for f in place['features']}
            value['local_map']=selected_atlas(edition,ids,keys)
            value['local_record_ids']=ids
            value['preview_auto_layers']=list(dict.fromkeys(l for rid in ids for l in edition['decisions'].get(rid,{}).get('layers',[])))
            value['layers']=[]
            value['available_map_layers']=[]
            return value
        if not db.execute("select 1 from sqlite_master where name='resident_geography'").fetchone():return value
        # Reading the small catalogue and the active decision rows avoids sending
        # every neighborhood outline with each dashboard navigation.
        row=db.execute("select json_extract(pack,'$.extra_layers') from resident_geography where city=?",(city,)).fetchone()
        if not row:return value
        catalog={x['id']:x for x in value.get('available_map_layers',[])}
        catalog.update((x['id'],x) for x in json.loads(row[0]))
        value['available_map_layers']=list(catalog.values())
        ids=value.get('record_ids',[])
        if not ids or 'decision_map' not in value:return value
        readings=[]
        for rid in ids:
            found=db.execute('select layers,reason from resident_geography_decisions where city=? and record_id=?',(city,rid)).fetchone()
            if found:readings.append((rid,json.loads(found[0]),found[1]))
        if not readings:return value
        counts=Counter(layer for _,layers,_ in readings for layer in layers)
        active=[key for key,_ in counts.most_common(2)]
        value['layers']=[catalog[key] for key in active]
        value['preview_auto_layers']=active
        value['preview_layer_reasons']={rid:reason for rid,layers,reason in readings if layers}
        if len(ids)>1 and value.get('research_geography',{}).get('selection_kind')=='history':
            evidence=[registered_place(rid,data,release_features(db,rid)) for rid,_,_ in readings]
            places=[p for p in evidence if p]
            if places:
                old={p['id']:p for p in value['places']}
                old.update((p['id'],p) for p in places)
                value['places']=list(old.values())
                value['decision_map']['default_places']=list(dict.fromkeys(
                    value['decision_map'].get('default_places',[])+[p['id'] for p in places]))
    return value
