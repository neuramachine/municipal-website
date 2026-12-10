"""Build and read a city's source-bounded map edition for the research preview."""
import json
import sqlite3
from hashlib import sha256
from pathlib import Path

from pyproj import Transformer
from shapely import force_2d, from_wkt, to_wkt, union_all
from shapely.geometry import shape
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
LIMITS = {'transport':300,'schools':130,'preschools':200,'facilities':150,'industry':150}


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


def read_edition(db, city):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='resident_local_maps'").fetchone():
        return None
    row = db.execute('SELECT edition FROM resident_local_maps WHERE city=?', (city,)).fetchone()
    return json.loads(row[0]) if row else None



def additional_locations(db, folder):
    """Resolve only reviewed decision-to-place bindings, keeping a citation for each component."""
    catalog = folder/'place-recall'/'bindings.json'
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
        for binding in item['sites']:
            site = data['places'][binding['site']]
            page = binding['page']
            source_link = dict(label=f'פרוטוקול המועצה · עמ׳ {page}', href=row[2].split('#')[0]+f'#page={page}')
            places.append(dict(site, name_he=binding.get('name', site['name_he']), limit_he=binding['role'],
                               role_links=[source_link, *binding.get('links', [])]))
        additions[rid] = places
    return additions, data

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
    candidates, shapes, nearby, anchors = {}, {}, {}, {}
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
    additional, _ = additional_locations(db, folder)
    if missing := additional.keys() - raw.keys():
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
        records[rid]=[s for f in places if (s:=local_site(f))]
        outside[rid]=[f['name_he'] for f in places if f['id'] not in {s['id'] for s in records[rid]}]
        if rule.get('links'):
            for s in records[rid]:s['role_links']=s.get('role_links',[])+rule['links']
        reviewed=pack['decisions'].get(rid,{}).get('layers',[])
        layers=rule.get('layers',reviewed+[l for t in topics[rid] for l in rules['topic_layers'].get(t,[])])
        decisions[rid]=dict(layers=list(dict.fromkeys(layers)),specific=rule.get('specific',{}),background=rule.get('background',{}),
                            note=rule.get('note',pack['decisions'].get(rid,{}).get('reason','') if 'background' in rule else ''))
    # Containment is required for a parcel or a plan used as context. Proximity
    # is appropriate for public services, but says nothing about service eligibility.
    for key,g in anchors.items():
        by_layer={}
        for layer in LABELS:
            ranked=[]
            for fid,site in shapes.items():
                if candidates[fid]['layer']!=layer:continue
                distance=site.distance(g)
                if layer in ('plans','cadaster','neighborhoods'):
                    if g.geom_type=='Point':
                        if not site.covers(g):continue
                    elif not g.area or site.intersection(g).area < 0.05*min(site.area,g.area):continue
                    if layer=='cadaster' and g.geom_type!='Point':continue
                elif distance>LIMITS[layer]:continue
                # For a large area, choose sites next to its representative point first.
                ranked.append((distance,site.distance(g.representative_point()),site.area,fid))
            if ranked:by_layer[layer]=[v[-1] for v in sorted(ranked)[:2]]
        nearby[key]=by_layer
    used={fid for row in nearby.values() for ids in row.values() for fid in ids}
    used.update(fid for rule in decisions.values() for group in rule['background'].values() for fid in group)
    if not used.issubset(candidates):raise ValueError('A referenced layer object is outside the local edition')
    # The scoped layer inventory is intentionally small enough for a single browser request.
    merc=transform(Transformer.from_crs(2039,3857,always_xy=True).transform,scope)
    mask=[poly.__geo_interface__['coordinates'] for poly in elements(merc,'polygon')]
    return dict(city=city,search_bounds=mask,itm_bounds=[p.__geo_interface__['coordinates'] for p in elements(scope,'polygon')],scope=geometry(scope,'polygon'),features=features,records=records,decisions=decisions,outside=outside,
                atlas=dict(labels=LABELS,near=nearby,objects={k:v for k,v in candidates.items() if k in used}),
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
    catalog = folder/'place-recall'/'bindings.json'
    if catalog.exists():
        supplement = json.loads(catalog.read_bytes())
        source_files.append(catalog)
        for filename, reference in supplement['sources'].items():
            path = catalog.parent/filename
            if sha256(path.read_bytes()).hexdigest() != reference['sha']:
                raise ValueError('Map source differs from reviewed copy: '+filename)
            db.execute('INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?)',
                       (reference['sha'],str(path.resolve()),'json',reference['url'],''))
            source_files.append(path)
        for site in supplement['places'].values():
            if not db.execute('SELECT 1 FROM sources WHERE sha=?',(site['source_sha'],)).fetchone():
                raise ValueError('Missing geographic source for '+site['name_he'])
    edition=compile_city(db, folder, pack)
    if catalog.exists():
        edition['inputs']['place_recall'] = sha256(catalog.read_bytes()).hexdigest()
    for path in source_files:
        raw=path.read_bytes()
        db.execute('INSERT OR REPLACE INTO research_results VALUES (?,?,?)',
                   ('resident-local-map/'+city+'/'+('place-recall/' if path.parent.name=='place-recall' else '')+path.name,sha256(raw).hexdigest(),raw.decode()))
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
    return dict(search_bounds=edition['search_bounds'],itm_bounds=edition['itm_bounds'],labels=whole['labels'],near=near,objects={fid:whole['objects'][fid] for fid in used},
                decisions=rules,record_sites={rid:[f['id'] for f in edition['records'][rid]] for rid in rules})


def project_questions(pack, edition):
    pack['features']=edition['features']
    for q in pack['questions']+pack['renters']:
        for part in [q]+q.get('choices',[]):
            if 'features' in part:
                allowed=[key for key in part['features'] if key in pack['features']]
                if len(allowed)!=len(part['features']):part['outside_local_map']=True
                part['features']=allowed
    keys=set(edition['features'])|{f['id'] for fs in edition['records'].values() for f in fs}
    pack['local_map']=selected_atlas(edition,edition['records'],keys)
