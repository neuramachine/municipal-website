"""Check the served records and local layers against both original geographic limits."""
import json
import sqlite3
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from pyproj import Transformer
from shapely import force_2d, from_wkt, union_all
from shapely.geometry import Point, shape
from shapely.ops import transform

folder=Path(__file__).resolve().parent
development=folder.parents[2]
db=sqlite3.connect(development/'municipal_intelligence_refresh/progress_pilot/pilot.sqlite3')
city='municipality-katzrin'
source=development/'municipal_intelligence_refresh/resident_geography'
raw=json.loads((source/'local_sources/katzrin/geography.json').read_bytes())
source_pack=json.loads(db.execute('select pack from resident_geography where city=?',(city,)).fetchone()[0])
source_zones=source_pack['checks']['sources/govmap-22.json']
zones=json.loads(db.execute('select payload_json from research_results where sha256=? limit 1',(source_zones,)).fetchone()[0])
project=lambda g,crs:transform(Transformer.from_crs(crs,2039,always_xy=True).transform,force_2d(shape(g)))
authority=project(raw['authority']['geometry'],3857)
urban=union_all([project(f['geometry'],4326) for f in zones['features'] if f['properties']['setl_name']=='קצרין'])
scope=authority.intersection(urban.buffer(350))
def fetch(endpoint,**args):
    with urlopen('http://127.0.0.1:8769/context-api/'+endpoint+'?'+urlencode(args),timeout=70) as result:return json.load(result)
def geometry(f):
    return union_all(list(map(from_wkt,f['geometry']['wkts'])))
pack=fetch('resident-geography',research=1,progress_preview=1,municipality=city)
assert set(pack['decision_places']['records'])=={r[0] for r in db.execute('select r.id from records r join issues i on i.id=r.issue where i.city=? and r.original_live and r.is_decision',(city,))}
sources=pack['features'];decisions=pack['decision_places'];atlas=pack['local_map'];m=Counter()
for bucket,features in [('resident',sources),('decision',decisions['objects']),('layer',atlas['objects'])]:
    for key,f in features.items():
        g=geometry(f)
        # Stored WKT is rounded to the nearest micrometre in ITM.
        assert scope.buffer(.000005).covers(g),(bucket,key)
        m[bucket]+=1
    assert m[bucket]>0
assert not decisions['records']['intake-kz-school-choice-transport-rejected']
assert not any(q['features'] for q in pack['questions'] if q['id']=='keshet-school-destination')
assert 'schools-213579' not in sources
cases={}
for rid in ['intake-kz-park-finance','intake-kz-daliyot-budget-cancellation','intake-kz-basalt-hub-agreement']:
    ctx=fetch('context',research=1,progress_preview=1,municipality=city,section='municipalities',view='records',scope='record:'+rid,record=rid,event='record-'+rid)
    assert ctx['local_record_ids']==[rid]
    assert ctx['available_map_layers']==[]
    sites={f['id']:f for place in ctx['places'] for f in place['features']}
    cases[rid]={'source_places':[f['name_he'] for f in sites.values()],'layers':ctx['preview_auto_layers']}
    for f in sites.values():assert scope.buffer(.000005).covers(geometry(f))
    if 'park' in rid:
        g=geometry(next(iter(sites.values())))
        for key in ['plan-220-0346916','parcel-474723']:
            assert geometry(atlas['objects'][key]).covers(g)
    if 'daliyot' in rid:
        f=next(iter(sites.values()))
        actual={k:round(geometry(f).distance(geometry(atlas['objects'][k]))) for k in atlas['near'][f['id']]['transport']}
        assert actual=={'bus-53060':164,'bus-53391':270}
        assert not any(r.get('STREETNAME')=='דליות' for data in raw['cycle'].values() for r in data['records'])
        cases[rid]['nearby_stops_metres']=actual
    if 'basalt' in rid:
        assert len(sites)==2
        assert geometry(atlas['objects']['zone-24434']).covers(geometry(sites['neighborhood|LAYER_NEIGHBORHOODS_AREA|67468738']))
        assert not geometry(atlas['objects']['zone-24434']).covers(geometry(sites['poi|POI_MID_POINT|13917']))
for params in [dict(research=1,progress_preview=1,municipality='municipality-tel-aviv',view='records',record='archive-s7-ta35-583',scope='record:archive-s7-ta35-583'),dict(research=1,municipality=city,view='records')]:
    assert 'local_map' not in fetch('context',section='municipalities',**params)
context_only=[rid for rid,rule in atlas['decisions'].items() if rule.get('background') and not decisions['records'][rid]]
assert set(context_only)=={'intake-kz-camp-and-hubs','intake-kz-audit-reports-2023-24'}
for rid in context_only:
    for ids in atlas['decisions'][rid]['background'].values():
        assert all(fid in atlas['objects'] for fid in ids)
out=dict(city=city,context_without_specific_site=context_only,records=len(decisions['records']),records_with_local_sites=sum(bool(v) for v in decisions['records'].values()),geometry_counts=m,context_layers=dict(Counter(f['layer'] for f in atlas['objects'].values())),boundary='Authority 4100 intersected with 350 m around GovMap layer 22 Katzrin neighborhoods, including industrial zone',outside_site='schools-213579',cases=cases,other_city_and_non_preview_controls=True)
(folder/'scope.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n');print(json.dumps(out,ensure_ascii=False)[:450])
