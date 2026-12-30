"""Compile reviewed question references into resident views, without inferring claims."""
from copy import deepcopy
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from inputs import CODE, check, digest, read, sha
from municipal_research import permit
from resident_followup import all_questions


def window(row, as_of, *, now=None):
    """Historical precision is explicit. A future end alone never proves eligibility."""
    if row.get('conflict'):
        check(not row.get('date') and not row.get('hour'),'Disputed deadline scheduled')
        return dict(row,status='disputed')
    zone=ZoneInfo('Asia/Jerusalem')
    date=datetime.strptime(row['date'],'%Y-%m-%d')
    hh,mm=(int(n) for n in row['hour'].split(':'))
    check(0<=mm<60 and (0<=hh<24 or hh==24 and mm==0),'Invalid source time')
    end=(date+timedelta(hours=hh,minutes=mm)).replace(tzinfo=zone)
    cut=now if now is not None else datetime.strptime(as_of,'%d.%m.%Y').replace(tzinfo=zone)
    # A snapshot dated only to the day cannot resolve a cutoff within that day.
    status='ended' if cut>end else 'unconfirmed'
    return dict(row,status=status,deadline=end.isoformat(),display=date.strftime('%d.%m.%Y')+' · '+row['hour'])


def collection(group, resolve):
    check(group['steps'] and group['title'] and group['id'],'Empty collection')
    for action in group['steps']:
        v=resolve(action)
        check(action['field'] in ('answer','effect','missing','delta','lead')
              and v.get(action['field']) and action['label'],'Unreviewed summary')
    values=group.get('numbers',[])
    for x in values:
        check(type(x['amount']) is int and 1<=x['step']<=len(group['steps']),
              'Missing amount evidence or imprecise currency')
    for rule in group.get('calculations',[]):
        i,j=rule['left'],rule['right']
        check(all(type(k) is int and 0<=k<len(values) for k in (i,j))
              and values[i]['amount']-values[j]['amount']==rule['result'],
              'Unbalanced financial comparison')
    return group


def locate(public, packet, first, independent, projects):
    """Show only reviewed intersections in the published coordinate system."""
    from shapely import from_wkt, union_all
    check(public['geometry_crs']==packet['crs']==2039 and
          first['human'] is independent['human'] is False and
          first['method']!=independent['method'],'Missing original geographic review')
    zones=packet['boundaries']
    points=packet['points']
    checks=set(points+packet['focus'])
    check(set(first['answers'])==set(independent['answers'])==checks and
          set(packet['inputs'])==set(zones)|checks,
          'Incomplete location review')
    rows={}
    shapes={}
    for key,raw in packet['inputs'].items():
        f=public['features'][key]
        source=public['sources'][f['source']]
        shape=f['geometry']
        check(raw==f and source==packet['layers'][f['source']] and shape['crs']==packet['crs']
              and shape['wkts'],'Missing or mixed map features')
        obj=union_all([from_wkt(x) for x in shape['wkts']])
        check(obj.is_valid and not obj.is_empty,'Invalid map geometry')
        shapes[key]=obj
        rows[key]=dict(id=key,name=f['name_he'],kind=f['kind'],source=source['title'],
                       as_of=source.get('as_of'),binding=digest([f,source]))
    areas={z:dict(rows[z],points=[],projects=[]) for z in zones}
    for k in sorted(checks):
        a,b=first['answers'][k],independent['answers'][k]
        check(a['label']==b['label']=='supported' and a['reason'] and b['reason']
              and a['evidence'] and b['evidence'],'Pending spatial judgment')
        item=shapes[k]
        if item.geom_type=='Point':
            matches=sorted(z for z in zones if shapes[z].covers(item))
            check(matches==a['zones']==b['zones'],'Disputed point coverage')
            for z in matches:
                if k in points:
                    areas[z]['points'].append(rows[k])
        else:
            check(item.geom_type in ('Polygon','MultiPolygon') and item.area>0,'Unsupported boundary')
            matches={z:round(area/item.area*100,1) for z in zones
                     if (area:=shapes[z].intersection(item).area)>0}
            check(matches==a['overlap']==b['overlap'],'Disputed polygon coverage')
        for p in projects:
            ref=p.get('map')
            if not ref or ref['id']!=k:
                continue
            check(ref['binding']==rows[k]['binding'],'Unrelated map reference')
            for z in matches:
                areas[z]['projects'].append(dict(project=p['id'],feature=rows[k],
                    share=matches[z] if isinstance(matches,dict) else None,
                    same=shapes[z].equals(item),limit=ref['note']))
    return sorted(areas.values(),key=lambda a:(not a['projects'],a['name']))


def enrich(original,code,name,root,parent,paths,*,revision=None):
    data=deepcopy(original)
    def load(key):
        f=permit.private(root/'reviews'/(key+'.json'))
        paths.add(f)
        return read(f)
    spec=load('navigation')
    check(spec['private'] and spec['intake']==sha(root/'intake.json'),'Different reviewed inventory')
    options=spec['authorities'][str(code)]
    if revision is not None:
        check(revision['previous']==digest(options),'Changed navigation approvals')
        options=dict(options, data=revision['data'])
        for field in ('collections','checks','windows','choices','related'):
            if field in revision:
                options[field]=revision[field]
    check(options['data']==digest(data) and options['standalone']==(code!=CODE),
          'Reassess the answer relationships after an update')
    qs=all_questions(data)
    def resolve(reference):
        q=qs[reference['question']]
        i=reference['step']
        check(type(i) is int and 1<=i<=len(q['versions']),'Invalid version')
        v=q['versions'][i-1]
        check(v['revision']==reference['revision'] and v['proof'] and v['notice']!='hold',
              'Unconfirmed evidence cannot drive a recommendation')
        return v
    extension=dict(code=code,name=name,standalone=options['standalone'],places=[],
                   collections=[],windows=[],checks=[],related=[])
    if code==CODE:
        from pathlib import Path
        from content_jobs import same_release
        geo_path=parent/'site/resident/geography.json'
        paths.add(geo_path)
        packet,first,blind=map(load,('geo-packet','geo-initial','geo-independent'))
        origin=Path(packet['reference'])
        check(origin==origin.parents[2]/'site/resident/geography.json'
              and same_release(origin.parents[2],parent) and sha(origin)==packet['digest'],
              'Unverified historical geography')
        check(sha(root/'reviews/geo-packet.json')==first['packet_sha256']==blind['packet_sha256']
              and sha(geo_path)==packet['digest']
              and packet['digest']==read(parent/'release.json')['files']['resident/geography.json'],
              'Changed geographical layer or review')
        extension['places']=locate(read(geo_path),packet,first,blind,data['projects'])
    for choice in options.get('choices',[]):
        check(choice['id'] not in {s['id'] for s in data['interests']},'Duplicate interest')
        for pick in choice['picks']:
            check(pick['why'] and qs[pick['question']]['versions'][-1]['revision']==pick['revision'],
                  'Outdated recommendation')
        data['interests'].append(choice)
    for group in options.get('collections',[]):
        extension['collections'].append(collection(group,resolve))
    for key in ('windows','checks'):
        for row in options.get(key,[]):
            v=resolve(row)
            check(v==qs[row['question']]['versions'][-1],'Superseded answer')
            extension[key].append(window(row,data['as_of']) if key=='windows' else row)
    for a,b in options.get('related',[]):
        check(a in qs and b in qs and a!=b,'Unbound follow-up')
        extension['related'].append([a,b])
    data['continuing']=extension
    return data
