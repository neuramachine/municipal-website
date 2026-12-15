"""Build and read a city's source-bounded map edition for the research preview."""
import json
import sqlite3
from hashlib import sha256
from pathlib import Path

from pyproj import Transformer
from shapely import force_2d, from_wkt, to_wkt, union_all
from shapely.geometry import Point, shape
from shapely.ops import transform

from .evidence_places import archived_layer

HERE = Path(__file__).resolve().parent
LABELS = {'transport':'תחנות אוטובוס', 'cadaster':'גושים וחלקות', 'plans':'תחומי תכניות · מינהל התכנון',
          'industry':'מגרשי תעשייה · משרד הכלכלה', 'neighborhoods':'גבולות שכונות ואזורים',
          'schools':'בתי ספר', 'preschools':'גני ילדים', 'facilities':'מבני ציבור'}
SYMBOLS = {'schools':'school', 'preschools':'school', 'school_buildings':'school', 'clinics':'health',
           'stops':'bus','libraries':'culture','sports':'sport','zone':'area','neighborhood':'area',
           'plan':'plan','lots':'industry','site':'building','address':'building','anchor':'anchor',
           'street':'street','transport':'bus','industry':'industry','facilities':'building','cadaster':'parcel',
           'plans':'plan','neighborhoods':'area','facility':'building'}
LIMITS = {'transport':300,'schools':130,'preschools':200,'facilities':150,'industry':150, 'sport_sites':180, 'health_sites':180}


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def geom(g):
    return union_all([from_wkt(w) for w in g['wkts']])


def elements(g, kind):
    if g.is_empty:
        return []
    if g.geom_type == {'point':'Point','line':'LineString','polygon':'Polygon'}[kind]:
        return [g]
    return [p for part in getattr(g, 'geoms', []) for p in elements(part, kind)]


def geometry(g, kind):
    parts = elements(g, kind)
    if parts:
        return dict(crs=2039, type=kind, bounds=list(union_all(parts).bounds),
                    wkts=[to_wkt(p, rounding_precision=6) for p in parts])


def complete_directory(edition):
    """Restore places omitted by the nearby limits of older local editions."""
    from .transit import add_transport
    add_transport(edition)
    atlas = edition['atlas']
    folder = HERE / 'local_sources' / edition['city'].removeprefix('municipality-')
    source = folder / 'extra-places.json'
    if not source.is_file():
        return
    extra = json.loads(source.read_bytes())
    if extra['city'] != edition['city'] or extra['geography'] != edition.get('inputs', {}).get('geography'):
        return
    atlas['point_comparisons'] = extra.get('comparisons', [])
    if 'directory_points' in atlas:
        return  # Newly compiled editions retain their full point inventory.
    project = Transformer.from_crs(4326,2039,always_xy=True)
    area = shape({'type':'MultiPolygon','coordinates':edition['itm_bounds']})
    points = {}
    for key, row in extra['points'].items():
        if key in atlas['objects']:
            continue
        layer = row['layer']
        info = extra['sources'][layer]
        point = Point(*project.transform(row['lon'], row['lat']))
        if layer in atlas['labels'] and area.covers(point):
            points[key] = dict(layer=layer, name=row['name'], geometry=geometry(point,'point'),
                               symbol=SYMBOLS[layer], clipped=False, url=info['url'],
                               source=info['source'], date=info['date'])
    atlas['directory_points'] = points


def read_edition(db, city):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='resident_local_maps'").fetchone():
        return None
    row = db.execute('SELECT edition FROM resident_local_maps WHERE city=?', (city,)).fetchone()
    if not row:
        return None
    edition = json.loads(row[0])
    if 'interest' in edition:
        # A revised answer needs a fresh map review, even if its title is unchanged.
        edition['interest'] = {
            key: value for key, value in edition['interest'].items()
            if value['answer_sha'] == answer_revision(db, city, key)
        }
    from .place_connections import apply_reviewed_locations
    add_event_layers(edition)
    apply_reviewed_locations(db, edition)
    from .address_updates import apply_address_updates
    apply_address_updates(db, edition)
    complete_directory(edition)
    return edition


def add_event_layers(edition, path=None):
    if path is None:
        folder = HERE / 'local_sources' / edition['city'].removeprefix('municipality-')
        path = folder / 'event-layers.json'
    if not path.is_file():
        return
    data = json.loads(path.read_bytes())
    if data['city'] != edition['city']:
        raise ValueError('Event layers belong to a different municipality')
    atlas = edition['atlas']
    atlas['event_layers'] = data['layers']
    atlas['site_links'] = data['site_links']
    atlas['site_notices'] = data.get('site_notices', {})
    atlas['site_context_from'] = data.get('site_context_from', {})
    # These are presentation choices. A shared junction can have different
    # roles in different votes, so keep record-specific symbols separate.
    atlas['display_symbols'] = data.get('display_symbols', {})
    atlas['record_symbols'] = data.get('record_symbols', {})
    atlas['matched_sites'] = data.get('matched_sites', {})
    atlas['labels'].update({key: layer['label_he'] for key, layer in data['layers'].items()})
    scope = geom(edition['scope'])
    for key, item in data['objects'].items():
        feature = geom(item['geometry'])
        if not scope.covers(feature):
            # Match the scope of the existing atlas when a planning feature
            # extends beyond its locally published area.
            clipped = geometry(feature.intersection(scope), item['geometry']['type'])
            if not clipped:
                continue
            item = dict(item, geometry=clipped, clipped=True)
        atlas['objects'][key] = item
    for site, groups in data['sites'].items():
        # A data update can retire a site. Never substitute a different anchor.
        if site in atlas['near']:
            atlas['near'][site].update({layer: [key for key in keys if key in atlas['objects']]
                                       for layer, keys in groups.items()})


def answer_revision(db, city, key):
    row = db.execute(
        'SELECT title,answer,parts,records,citations FROM questions WHERE city=? AND id=?',
        (city, key),
    ).fetchone()
    return sha256(encode(tuple(row)).encode()).hexdigest() if row else None


def additional_locations(db, catalog):
    """Resolve only reviewed decision-to-place bindings, keeping a citation for each component."""
    if not catalog.exists():
        return {}, {}
    data = json.loads(catalog.read_bytes())
    additions = {}
    for rid, item in data['records'].items():
        row = db.execute('SELECT m.sha,s.path,s.original_url FROM milestones m JOIN sources s ON s.sha=m.sha WHERE m.record=?',
                         (rid,)).fetchone()
        if not row or row[0] != item['protocol_sha'] or sha256(Path(row[1]).read_bytes()).hexdigest() != row[0]:
            raise ValueError('Protocol differs from place review: '+rid)
        places = []
        bound_ids = {binding['site'] for binding in item['sites']}
        for binding in item['sites']:
            site = data['places'][binding['site']]
            page = binding['page']
            source_link = dict(label=f'פרוטוקול המועצה · עמ׳ {page}', href=row[2].split('#')[0]+f'#page={page}')
            place = dict(site, name_he=binding.get('name', site['name_he']), limit_he=binding['role'],
                         role_links=[source_link, *binding.get('links', [])])
            if binding.get('orientation_only'):
                place['orientation_only'] = True
            if context_for := binding.get('context_for'):
                if context_for not in bound_ids - {site['id']}:
                    raise ValueError('Place context must cite a different site in the same decision: '+rid)
                place['context_for'] = context_for
            places.append(place)
        additions[rid] = places
    return additions, data

def nearby_objects(anchors, labels, shapes, candidates, decisions):
    nearby = {}
    # Containment is required for a parcel or a plan used as context. Proximity
    # is appropriate for public services, but says nothing about service eligibility.
    for key,g in anchors.items():
        by_layer={}
        for layer in labels:
            ranked=[]
            for fid,site in shapes.items():
                if candidates[fid]['layer']!=layer:continue
                distance=site.distance(g)
                if layer in ('plans','cadaster','neighborhoods','blocks','statistics'):
                    if g.geom_type=='Point':
                        if not site.covers(g):continue
                    elif g.area:
                        if site.intersection(g).area < 0.05*min(site.area,g.area):continue
                    elif layer != 'neighborhoods' or site.intersection(g).length < 0.05*g.length:
                        continue
                    if layer=='cadaster' and g.geom_type!='Point':continue
                elif distance > LIMITS[layer]:continue
                # For a large area, choose sites next to its representative point first.
                ranked.append((distance,site.distance(g.representative_point()),site.area,fid))
            if ranked:
                ordered = sorted(ranked)
                ids = [row[-1] for row in ordered[:2]]
                # A source-linked plan can be larger than the first two spatial matches.
                specified = {fid for rule in decisions.values() for fid in rule['specific'].get(layer, [])}
                ids.extend(fid for *_, fid in ordered if fid in specified and fid not in ids)
                by_layer[layer] = ids
        nearby[key]=by_layer
    return nearby


def compile_city(db, folder, pack):
    captured = json.loads((folder/'geography.json').read_bytes())
    rules = json.loads((folder/'presentation.json').read_bytes())
    city, name = captured['city'], pack['name']
    assert city == pack['city'] and name == captured['name']
    itm = {crs:Transformer.from_crs(crs, 2039, always_xy=True).transform for crs in (4326,3857)}
    def project(item, crs):
        return transform(itm[crs], force_2d(shape(item)))
    def archived(filename):
        return archived_layer(db, pack, filename)['features']
    zones = [f for f in archived('govmap-22.json') if f['properties']['setl_name'] == name]
    urban = union_all([project(f['geometry'], 4326) for f in zones])
    authority = project(captured['authority']['geometry'], captured['authority']['crs'])
    scope = authority.intersection(urban.buffer(captured['near_m']))
    labels = dict(LABELS)
    candidates, shapes, anchors = {}, {}, {}
    def add(key, layer, name_he, original, url, source, *, date='', symbol=None):
        if not original.is_valid or not original.intersects(scope):
            return
        kind = 'point' if original.geom_type.endswith('Point') else 'polygon'
        cropped = not scope.covers(original)
        # Intersect only partial features. Preserve holes and original geometry otherwise.
        g = original.intersection(scope) if cropped else original
        out = geometry(g, kind)
        if not out:
            return
        candidates[key] = dict(layer=layer,name=name_he,geometry=out,url=url,source=source,date=date,
                               clipped=cropped,symbol=symbol or SYMBOLS[layer])
        shapes[key] = g
    for f in zones:
        v = f['properties']
        add('zone-'+str(v['objectId']), 'neighborhoods',v['fname'],project(f['geometry'],4326),
            pack['sources']['zones']['url'],pack['sources']['zones']['title'])
    for f in archived('plans.json'):
        v = f['properties']
        if v['plan_county_name'] == name:
            add('plan-'+v['pl_number'], 'plans',v['pl_name']+' · '+v['pl_number'],project(f['geometry'],4326),
                v['pl_url'],'מינהל התכנון · XPLAN')
    for num, layer, locality, title in [('17','schools','shem_yishuv','shem_misgeret'),('18','preschools','shem_yishuv','shem_misgeret'),
                                        ('330','facilities','settlement','mosadname'),('143','industry','ipnameheb','lotnum')]:
        info = pack['sources'][layer]
        for f in archived('govmap-'+num+'.json'):
            v=f['properties']
            if v.get(locality) != name or v.get(title) in (None,''):
                continue
            label = ('מגרש '+str(v[title])+' · '+str(v.get('cdpnum') or name)) if layer=='industry' else str(v[title])
            add(layer+'-'+str(v['objectId']),layer,label,project(f['geometry'],4326),info['url'],info['title'],date=info['as_of'])
    for stop in captured['bus']['stops']:
        add('bus-'+str(stop['code']),'transport',stop['name']+' · תחנה '+str(stop['code']),project(stop['geometry'],4326),
            captured['bus']['source'],'משרד התחבורה · תחנות אוטובוס ב־GovMap',date=captured['bus']['date'])
        if 'bus-'+str(stop['code']) in candidates:candidates['bus-'+str(stop['code'])]['copy']=captured['bus']['version_url']
    for v in captured['parcels']:
        add('parcel-'+str(v['id']),'cadaster','גוש '+str(v['block'])+' · חלקה '+str(v['parcel']),project(v['geometry'],3857),
            v['url'],'המרכז למיפוי ישראל · קדסטר', date=captured['as_of'])
    supplement = folder/'interest-layers.json'
    if supplement.exists():
        # Keep geometry from its publisher. Source attribution and the local mask
        # travel with every object, including a parcel used only for orientation.
        styles = {
            'cadaster': ('גושים וחלקות', 'parcel', 'המרכז למיפוי ישראל · חלקות'),
            'blocks': ('גבולות גושים', 'block', 'המרכז למיפוי ישראל · גושים'),
            'plans': ('תחומי תכניות · מינהל התכנון', 'plan', 'מינהל התכנון · XPLAN'),
            'statistics': ('אזורים סטטיסטיים · למ״ס 2022', 'statistical', 'למ״ס · GovMap'),
            'sport_sites': ('מתקני ספורט', 'sport', 'מתקני ספורט · GovMap'),
            'health_sites': ('מוסדות ומרפאות', 'health', 'מוסדות ומרפאות · GovMap'),
        }
        for layer, dataset in json.loads(supplement.read_bytes()).items():
            label, symbol, publisher = styles[layer]
            labels[layer] = label
            for feature in dataset['features']:
                key = feature['id']
                if key in candidates:
                    continue
                add(key, layer, feature['label'], project(feature['geometry'], dataset['crs']),
                    feature.get('url', dataset['url']), publisher, date=dataset['as_of'][:10], symbol=symbol)
                if key in candidates and len(dataset['downloads']) == 1:
                    candidates[key]['copy'] = dataset['downloads'][0]['url']
    def local_site(f):
        original=geom(f['geometry'])
        if not scope.intersects(original):
            return None
        copy=dict(f)
        if not scope.covers(original):
            copy['geometry']=geometry(original.intersection(scope),f['geometry']['type'])
            if not copy['geometry']:return None
            copy['local_clipped']=True
        g=geom(copy['geometry'])
        tag=rules['symbols'].get(f['id'],f.get('map_symbol') or SYMBOLS.get(f['kind']))
        if not tag and f['id'].split('|')[0]=='street':tag='street'
        copy['map_symbol']=tag or 'landmark'
        anchors[f['id']]=g
        return copy
    features={k:site for k,f in pack['features'].items() if (site:=local_site(f))}
    raw={}; topics={}
    for rid, places, card in db.execute("""SELECT d.id,p.places_json,d.card_json FROM published_preview_decisions d
            JOIN published_preview_locations p ON p.record_id=d.id WHERE d.city=?""",(city,)):
        raw[rid]=json.loads(places);topics[rid]=json.loads(card)['topic_ids']
    records, decisions, outside = {}, {}, {}
    additional, _ = additional_locations(db, folder/'place-recall'/'bindings.json')
    detailed, detail = additional_locations(db, folder/'map-detail'/'bindings.json')
    if missing := (additional.keys() | detailed.keys()) - raw.keys():
        raise ValueError('Unknown decisions in place review: '+str(sorted(missing)))
    for rid, places in raw.items():
        rule=rules['decisions'].get(rid,{})
        places=[dict(site) for site in places]
        def minutes_link(page):
            digest=rules['review']['protocols'][rid]
            return dict(label='פרוטוקול המועצה · עמ׳ '+str(page),href='http://127.0.0.1:8794/source?id='+digest+'#page='+str(page))
        for site in places:
            role=rule.get('place_roles',{}).get(site['id'])
            if role:site.update(limit_he=role['role'],role_links=[minutes_link(role['minute_page'])])
        for link in rule.get('add',[]):
            site=next(f for f in raw[link['from']] if f['id']==link['feature'])
            citation=rules['evidence_file']
            places.append(dict(site,name_he=link['name'],limit_he=link['role'],role_links=[
                minutes_link(link['minute_page']),dict(label='מדריך מרכזי הצעירים · עמ׳ '+str(link['directory_page']),href=citation['url']+'#page='+str(link['directory_page']))]))
        # Extend a bundle; two names may legitimately share the same map point.
        known = {site['id'] for site in places}
        places.extend(site for site in additional.get(rid, []) if site['id'] not in known)
        update = detail.get('records', {}).get(rid, {})
        if update:
            hidden = set(update.get('replace', []))
            if hidden - {site['id'] for site in places}:
                raise ValueError('Superseded geometry differs from the place review: '+rid)
            # The reviewed geometry leads the decision map and any story it appears in.
            places = detailed[rid] + [site for site in places if site['id'] not in hidden]
            rule = {**rule, **update.get('presentation', {})}
        records[rid]=[s for f in places if (s:=local_site(f))]
        if update and not {site['id'] for site in detailed[rid]} <= {site['id'] for site in records[rid]}:
            raise ValueError('Reviewed geometry is outside the local map: '+rid)
        outside[rid]=[f['name_he'] for f in places if f['id'] not in {s['id'] for s in records[rid]}]
        if rule.get('links'):
            for s in records[rid]:s['role_links']=s.get('role_links',[])+rule['links']
        reviewed=pack['decisions'].get(rid,{}).get('layers',[])
        layers=rule.get('layers',reviewed+[l for t in topics[rid] for l in rules['topic_layers'].get(t,[])])
        decisions[rid]=dict(layers=list(dict.fromkeys(layers)),specific=rule.get('specific',{}),background=rule.get('background',{}),
                            note=rule.get('note',pack['decisions'].get(rid,{}).get('reason','') if 'background' in rule else ''))
        if 'fit_context' in rule:
            decisions[rid]['fit_context'] = rule['fit_context']
    if supplement.exists():
        for rid, rule in decisions.items():
            symbols = {f['map_symbol'] for f in records[rid]}
            layers = rule['layers']
            if 'sport' in symbols and 'facilities' in layers:
                layers.insert(layers.index('facilities'), 'sport_sites')
            if 'health' in symbols:
                layers.insert(0, 'health_sites')
            if records[rid] and 'property_agreements' in topics[rid]:
                layers.extend(['cadaster', 'neighborhoods'])
            if records[rid] and all(s.get('orientation_only') for s in records[rid]):
                layers = [k for k in layers if k not in ('plans','cadaster','blocks') or k in rule['specific']]
                layers.append('neighborhoods')
            if 'cadaster' in layers:
                layers.append('blocks')
            rule['layers'] = list(dict.fromkeys(layers))
            # With no verified project location the city statistics layer is
            # optional orientation. Never attach a parcel to the town hall.
            if not records[rid]:
                rule['background'].setdefault('statistics', [k for k,v in candidates.items() if v['layer']=='statistics'])
    interest = {}
    for key, question in detail.get('questions', {}).items():
        if answer_revision(db, city, key) != question['answer_sha']:
            continue
        sites = [detail['places'][ident] for ident in question['places']]
        local = [copy for site in sites if (copy := local_site(site))]
        if len(local) != len(sites):
            raise ValueError('Reviewed question geometry is outside the local map: '+key)
        interest[key] = {**question, 'places': local}
    nearby=nearby_objects(anchors,labels,shapes,candidates,decisions)
    used={fid for row in nearby.values() for ids in row.values() for fid in ids}
    used.update(fid for rule in decisions.values() for group in rule['background'].values() for fid in group)
    if not used.issubset(candidates):raise ValueError('A referenced layer object is outside the local edition')
    # The scoped layer inventory is intentionally small enough for a single browser request.
    merc=transform(Transformer.from_crs(2039,3857,always_xy=True).transform,scope)
    mask=[poly.__geo_interface__['coordinates'] for poly in elements(merc,'polygon')]
    return dict(city=city,search_bounds=mask,itm_bounds=[p.__geo_interface__['coordinates'] for p in elements(scope,'polygon')],scope=geometry(scope,'polygon'),features=features,records=records,decisions=decisions,outside=outside,interest=interest,
                atlas=dict(labels=labels,near=nearby,objects={k:v for k,v in candidates.items() if k in used},
                           directory_points={k:v for k,v in candidates.items()
                                             if k not in used and v['geometry']['type']=='point' and v['layer']!='transport'}),
                inputs=dict(geography=sha256((folder/'geography.json').read_bytes()).hexdigest(),
                            presentation=sha256((folder/'presentation.json').read_bytes()).hexdigest()))


def publish(db, folder):
    city=json.loads((folder/'geography.json').read_bytes())['city']
    pack=json.loads(db.execute('SELECT pack FROM resident_geography WHERE city=?',(city,)).fetchone()[0])
    rules=json.loads((folder/'presentation.json').read_bytes())
    review=rules['review']
    source_files=[folder/'geography.json',folder/'presentation.json']
    for name,digest in review['files'].items():
        path=HERE.parents[1]/review['folder']/name
        if sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('Source review changed: '+name)
        source_files.append(path)
    for rid,digest in review['protocols'].items():
        row=db.execute('select m.sha,s.path from milestones m join sources s on m.sha=s.sha where m.record=?',(rid,)).fetchone()
        if not row or row[0]!=digest or sha256(Path(row[1]).read_bytes()).hexdigest()!=digest:
            raise ValueError('Source minutes changed: '+rid)
    catalogs = [folder / name / 'bindings.json' for name in ('place-recall', 'map-detail')]
    for catalog in catalogs:
        if not catalog.exists():
            continue
        supplement = json.loads(catalog.read_bytes())
        source_files.append(catalog)
        for filename, reference in supplement['sources'].items():
            path = catalog.parent/filename
            if sha256(path.read_bytes()).hexdigest() != reference['sha']:
                raise ValueError('Map source differs from reviewed copy: '+filename)
            db.execute('INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?)',
                       (reference['sha'],str(path.resolve()),path.suffix.lstrip('.'),reference['url'],''))
            if path.suffix == '.json':
                source_files.append(path)
        for site in supplement['places'].values():
            if not db.execute('SELECT 1 FROM sources WHERE sha=?',(site['source_sha'],)).fetchone():
                raise ValueError('Missing geographic source for '+site['name_he'])
    interest_layers = folder/'interest-layers.json'
    if interest_layers.exists():
        source_files.append(interest_layers)
    edition=compile_city(db, folder, pack)
    if interest_layers.exists():
        edition['inputs']['interest_layers'] = sha256(interest_layers.read_bytes()).hexdigest()
    for catalog in catalogs:
        if catalog.exists():
            edition['inputs'][catalog.parent.name.replace('-', '_')] = sha256(catalog.read_bytes()).hexdigest()
    for path in source_files:
        raw=path.read_bytes()
        key = path.name
        if path.parent in {catalog.parent for catalog in catalogs}:
            key = path.parent.name + '/' + key
        db.execute('INSERT OR REPLACE INTO research_results VALUES (?,?,?)',
                   ('resident-local-map/'+city+'/'+key,sha256(raw).hexdigest(),raw.decode()))
    document=json.loads((folder/'presentation.json').read_bytes())['evidence_file']
    path=(folder/document['name']).resolve()
    if sha256(path.read_bytes()).hexdigest()!=document['sha']:raise ValueError('Directory copy differs from cited version')
    db.execute('INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?)',(document['sha'],str(path),'pdf',document['url'],''))
    db.execute('CREATE TABLE IF NOT EXISTS resident_local_maps(city TEXT PRIMARY KEY REFERENCES cities(id), edition TEXT NOT NULL)')
    db.execute('INSERT INTO resident_local_maps VALUES (?,?) ON CONFLICT(city) DO UPDATE SET edition=excluded.edition',(city,encode(edition)))
    return edition


if __name__=='__main__':
    import sys
    with sqlite3.connect(sys.argv[1]) as db:
        edition=publish(db,Path(sys.argv[2]))
        print('Local map edition:',edition['city'],len(edition['records']),'decisions,',len(edition['atlas']['objects']),'context objects')


def selected_atlas(edition, ids, keys):
    whole=edition['atlas']
    rules={rid:edition['decisions'][rid] for rid in ids if rid in edition['decisions']}
    near={key:whole['near'][key] for key in keys if key in whole['near']}
    used={fid for row in near.values() for fids in row.values() for fid in fids}
    used.update(fid for rule in rules.values() for group in rule['background'].values() for fid in group)
    # Nearby rows are recommendations. They are not a catalogue of stops, and
    # truncating them can hide the return journey on the other side of a road.
    inventory = whole.get('transport_inventory')
    if inventory:
        used.update(inventory['ids'])
    event_layers=whole.get('event_layers', {})
    event_objects={layer: [] for layer in event_layers}
    # The small, reviewed municipal catalogue is also available away from its
    # associated events. Keep its objects distinct from the nearby index.
    for fid, feature in whole['objects'].items():
        if feature['layer'] in event_objects:
            event_objects[feature['layer']].append(fid)
            used.add(fid)
    # Equal geometries share the first drawing ID. Give different server
    # processes the same order, even when their Python hash seeds differ.
    atlas = dict(search_bounds=edition['search_bounds'],itm_bounds=edition['itm_bounds'],labels=whole['labels'],near=near,objects={fid:whole['objects'][fid] for fid in sorted(used)},
                 decisions=rules,record_sites={rid:[f['id'] for f in edition['records'].get(rid, [])] for rid in rules})
    if inventory:
        atlas['transport_inventory'] = inventory
    if whole.get('point_comparisons'):
        atlas['point_comparisons'] = whole['point_comparisons']
    # A name lookup can cross the whole local edition. Keep the extra points
    # out of nearby rankings, automatic layers and evidence assignments.
    atlas['directory_points'] = dict(whole.get('directory_points', {}))
    atlas['directory_points'].update({fid: obj for fid, obj in whole['objects'].items()
                                      if fid not in used and obj['layer'] != 'transport'
                                      and obj['geometry']['type'] == 'point'})
    if event_layers:
        atlas.update(event_layers=event_layers,event_objects=event_objects)
        atlas['record_symbols'] = {rid: whole['record_symbols'][rid] for rid in rules
                                   if rid in whole.get('record_symbols', {})}
        for field in ('site_links', 'site_notices', 'matched_sites', 'site_context_from', 'display_symbols'):
            atlas[field] = {key: whole[field][key] for key in keys if key in whole.get(field, {})}
    return atlas


def drawing_groups(edition, objects):
    """Recognize repeat drawings without replacing source IDs or legal limits."""
    # Positions are in the Israeli metre grid. Bucket by one bound to avoid
    # comparing the full Cartesian product of sites and layer geometries.
    buckets, groups, seen = {}, {}, set()
    # A question can store the same plan clipped at the municipal edge.
    # Compare its published local version with the layers in that same area.
    # The source record's original geometry remains available for drawing.
    sites = list(edition['features'].values())
    sites.extend(f for rows in edition['records'].values() for f in rows)
    sites.extend(f for value in edition.get('interest', {}).values() for f in value['places'])
    sites.extend(dict(id='layer/'+key, geometry=obj['geometry'], layer=obj['layer'])
                 for key, obj in objects.items())
    for item in sites:
        key, geometry = item['id'], item['geometry']
        if key in seen or geometry['crs'] != 2039:
            continue
        seen.add(key)
        kind = geometry['type']
        is_plan = kind == 'polygon' and (item.get('kind') == 'plan' or item.get('layer') == 'plans')
        bounds = geometry['bounds']
        column = int(bounds[0])
        current = geom(geometry)
        for x in range(column - 1, column + 2):
            for other, box, shape, plan in buckets.get((kind, x), []):
                # Two plan exports can use different projections and vertex
                # order. Require almost complete overlap as well as small
                # displacement. Never absorb a parcel into a nearby plan.
                tolerance = 0.5 if is_plan and plan else 0.01
                if max(abs(a-b) for a,b in zip(bounds, box)) > tolerance:
                    continue
                if current.hausdorff_distance(shape) > tolerance:
                    continue
                if kind == 'polygon' and (not current.is_valid or not shape.is_valid or
                        current.symmetric_difference(shape).area > 0.01 * min(shape.area, current.area)):
                    continue
                groups[key] = other
                break
            if key in groups:
                break
        else:
            buckets.setdefault((kind, column), []).append((key, bounds, current, is_plan))
    return groups


def project_questions(pack, edition):
    pack['features']=edition['features']
    for q in pack['questions']+pack['renters']:
        for part in [q]+q.get('choices',[]):
            if 'features' in part:
                allowed=[key for key in part['features'] if key in pack['features']]
                if len(allowed)!=len(part['features']):part['outside_local_map']=True
                part['features']=allowed
    keys=set(edition['features'])|{f['id'] for fs in edition['records'].values() for f in fs}
    keys.update(f['id'] for q in edition.get('interest', {}).values() for f in q['places'])
    pack['local_map']=selected_atlas(edition,edition['records'],keys)
    # Later additions to a saved edition can have geometry but no proximity
    # index. Apply the same spatial tests to the published object subset.
    # Event objects still require explicit bindings in the source catalogue.
    atlas = pack['local_map']
    atlas['drawing_groups'] = drawing_groups(edition, atlas['objects'])
    missing = {f['id']: geom(f['geometry']) for places in [*edition['records'].values(), edition['features'].values()]
               for f in places if f['id'] not in atlas['near']}
    if missing:
        objects = atlas['objects']
        layers = [key for key in atlas['labels'] if key not in atlas.get('event_layers', {})]
        shapes = {key: geom(obj['geometry']) for key, obj in objects.items() if obj['layer'] in layers}
        atlas['near'].update(nearby_objects(missing, layers, shapes, objects, atlas['decisions']))
    # The clipped search area excludes land outside the built-up area. Only
    # the original authority polygon can represent a town-wide reference.
    path = HERE / 'local_sources' / edition['city'].removeprefix('municipality-') / 'geography.json'
    if path.is_file():
        captured = json.loads(path.read_bytes())
        authority = captured.get('authority')
        if authority and captured['city'] == pack['city']:
            project = Transformer.from_crs(authority['crs'], 2039, always_xy=True).transform
            area = transform(project, force_2d(shape(authority['geometry'])))
            pack['local_map']['municipality_area'] = {
                'geometry': geometry(area, 'polygon'), 'url': authority['url'], 'date': captured['as_of']
            }
