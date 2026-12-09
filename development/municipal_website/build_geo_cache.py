"""Admit separately reviewed source-location references to the UI cache.

Run with a source/candidate packet and the saved initial, independent and
adjudication files. The API itself has no endpoint that can admit candidates.
"""
import argparse
import json
import math
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import geo_cache


def build(packet_path, review_dir):
    packet={x['id']:x for x in json.loads(packet_path.read_text())}
    initial={x['id']:x['initial'] for x in json.loads((review_dir/'INITIAL_MATCHES.json').read_text())}
    independent={x['id']:x for x in json.loads((review_dir/'INDEPENDENT_MATCHES.json').read_text())['matches']}
    adjudicated={x['id']:x for x in json.loads((review_dir/'ADJUDICATION.json').read_text())['decisions']}
    if not set(packet)==set(initial)==set(independent):
        raise ValueError('Review cohort mismatch')
    follow_initial={x['id']:x['initial'] for x in json.loads((review_dir/'GOVMAP_ONLY_INITIAL.json').read_text())}
    follow_review={x['id']:x for x in json.loads((review_dir/'GOVMAP_ONLY_INDEPENDENT.json').read_text())['matches']}
    follow_adj_path=review_dir/'GOVMAP_ONLY_ADJUDICATION.json'
    follow_adj={x['id']:x for x in json.loads(follow_adj_path.read_text())['decisions']} if follow_adj_path.exists() else {}
    follow_lookups=json.loads((review_dir/'GOVMAP_FOLLOWUP_CANDIDATES.json').read_text())
    if set(follow_initial)!=set(follow_review):raise ValueError('Follow-up review cohort mismatch')
    geo_cache.initialize()
    final_records=[]
    for place_id,item in packet.items():
        before,review=initial[place_id],independent[place_id]
        differs=any(before.get(k)!=review.get(k) for k in ['decision','provider','candidate_id','reference_kind'])
        if differs and place_id not in adjudicated:
            raise ValueError('Unadjudicated reference: '+place_id)
        final=adjudicated.get(place_id,review)
        previous={'initial':before,'independent':review,'adjudication':adjudicated.get(place_id),'final':final}
        if place_id in follow_initial:
            before,review=follow_initial[place_id],follow_review[place_id]
            differs=any(before.get(k)!=review.get(k) for k in ['decision','provider','candidate_id','reference_kind'])
            if differs and place_id not in follow_adj:raise ValueError('Unadjudicated follow-up: '+place_id)
            final=follow_adj.get(place_id,review)
        accepted=final['decision']=='accepted_reference'
        outcome='unable_to_judge' if not accepted else 'corrected' if differs else 'confirmed'
        record={'id':place_id,'initial':before,'independent':review,'adjudication':follow_adj.get(place_id) if place_id in follow_initial else adjudicated.get(place_id),'result':outcome,'final':final,'human_review':'not_performed','previous_round':previous if place_id in follow_initial else None}
        final_records.append(record)
        provider=final.get('provider');ids=final.get('candidate_ids') or ([final['candidate_id']] if final.get('candidate_id') else [])
        lon=lat=east=north=radius=expiry=None
        kind=final.get('reference_kind')
        reference_name=item['source_name_he']
        limit='לא נמצאה התאמה חד־משמעית למיקום מתוך המקור ותוצאות החיפוש שנבדקו.'
        if accepted:
            if provider not in {'govmap','municipality'}:raise ValueError('Only GovMap references may be displayed')
            base={'address':'נקודת הכתובת וסביבתה; אין כאן גבול מגרש או מבנה.',
                  'facility':'נקודת ייחוס למתקן; גבול המתקן או תחום העבודות לא נקבעו.',
                  'street':'נקודת ייחוס לרחוב בלבד; מיקום מדויק בתוך הרחוב לא נקבע.',
                  'neighborhood':'נקודת ייחוס לשכונה בלבד; מיקום המבנה או הפרויקט בתוכה לא נקבע.',
                  'area':'נקודת ייחוס לאזור שנזכר; גבול האזור ותחום העבודות לא נקבעו.',
                  'parcel':'נקודת ייחוס לחלקה; אין כאן סימון של גבולותיה או של תת־חלקה.',
                  'municipality':'הרשות היא נקודת הייחוס; לא נקבע כאן מיקום של אדם או מבנה.'}
            limit=base[kind]
            if item.get('web_evidence'):
                limit+=' הכתובת היא נקודת ייחוס ממקור משלים, ולא תיחום של השטח הנדון בפרוטוקול.'
            if provider=='municipality':
                citydb=geo_cache.ROOT.parent/'municipal_context_map/citizen_experience/data/citizen.sqlite3'
                with sqlite3.connect('file:'+str(citydb)+'?mode=ro',uri=True) as con:
                    row=con.execute('SELECT payload_json FROM municipality_overviews WHERE id=?',(item['municipality_id'],)).fetchone()
                data=json.loads(row[0]);east,north=map(float,parse_qs(urlsplit(data['map_url']).query)['c'][0].split(','));lon,lat=geo_cache.convert(east,north,2039,4326)
            else:
                selected=[]
                for identifier in ids:
                    matches=[c for c in item['candidates'] if c['provider']==provider and c['candidate_id']==identifier]
                    if len(matches)!=1:raise ValueError('Candidate identity mismatch')
                    selected.append(matches[0])
                if provider=='govmap':
                    reference_name=' · '.join(c['name_he'] for c in selected)
                    points=[]
                    for candidate in selected:
                        match=re.fullmatch(r'POINT\s*\(\s*([-+\d.eE]+)\s+([-+\d.eE]+)\s*\)',candidate.get('shape',''))
                        if not match:raise ValueError('Unsupported geometry; source review cannot fabricate a center')
                        points.append(geo_cache.convert(float(match[1]),float(match[2]),3857,2039))
                    east=(min(p[0] for p in points)+max(p[0] for p in points))/2
                    north=(min(p[1] for p in points)+max(p[1] for p in points))/2
                    lon,lat=geo_cache.convert(east,north,2039,4326)
                    if len(points)>1:
                        # Keep every reviewed reference point in view, with a
                        # local margin. This is display context, not a boundary.
                        radius=max(300, max(math.hypot(x-east,y-north) for x,y in points)+150)
                        limit='העיגול מקיף נקודות ייחוס של כל החלקות שנזכרו וסביבה נוספת; הוא אינו מסמן את גבולות החלקות.'
            if not (33<=lon<=37 and 29<=lat<=34):raise ValueError('Reference outside the supported geographic region')
        with geo_cache.connect() as con:
            con.execute('INSERT OR REPLACE INTO review_history VALUES(?,?,?)',(place_id,'initial-providers',json.dumps(previous,ensure_ascii=False)))
            con.execute('INSERT OR REPLACE INTO review_history VALUES(?,?,?)',(place_id,'govmap-only',json.dumps(record,ensure_ascii=False)))
            con.execute('INSERT OR REPLACE INTO location_reviews VALUES(?,?,?,?,?,?,?)',(place_id,json.dumps(before,ensure_ascii=False),json.dumps(review,ensure_ascii=False),json.dumps(record['adjudication'],ensure_ascii=False) if record['adjudication'] else None,outcome,json.dumps(final,ensure_ascii=False),json.dumps(final.get('source_refs',item['source_refs']),ensure_ascii=False)))
            con.execute('UPDATE locations SET status=?,provider=?,provider_id=?,provider_ids_json=?,reference_kind=?,context_radius_m=?,longitude=?,latitude=?,itm_x=?,itm_y=?,limit_he=?,review_id=?,checked_at=?,expires_at=?,retry_after=NULL WHERE place_id=?',('reviewed' if accepted else 'unresolved',provider,ids[0] if len(ids)==1 else None,json.dumps(ids),kind,radius,lon,lat,east,north,limit,'geo-review:'+place_id,time.time(),expiry,place_id))
            con.execute('UPDATE locations SET reference_name_he=? WHERE place_id=?',(reference_name,place_id))
            con.execute('DELETE FROM lookup_aliases WHERE place_id=?',(place_id,))
            if accepted and place_id in follow_initial:
                # Both source wording and full source-city wording can reuse
                # the reviewed provider query; never persist a Google point.
                target=next((q['query'] for q in follow_lookups if any(c.get('id') in ids for c in q['data'].get('results',[])+q['data'].get('suggestions',[]))),reference_name.replace(' · ',' '))
                for source_query in [item['source_name_he'],item['source_name_he']+' '+item['municipality_he']]:
                    con.execute('INSERT OR IGNORE INTO lookup_aliases VALUES(?,?,?,?,?,?)',(item['municipality_id'],geo_cache.normalized(source_query),target,place_id,'geo-review:'+place_id,json.dumps(item.get('web_evidence') or item['source_refs'],ensure_ascii=False)))
    (review_dir/'GOVMAP_FINAL_MATCHES.json').write_text(json.dumps({'authority':'Codex source judgments, not human ground truth','records':final_records},ensure_ascii=False,indent=2)+'\n')
    summary=geo_cache.summary()
    summary['reviewed_new_references']=sum(x['final']['decision']=='accepted_reference' for x in final_records)
    summary['unresolved_new_references']=sum(x['final']['decision']=='unresolved' for x in final_records)
    summary['adjudicated_items']=len(adjudicated)+len(follow_adj)
    summary['map_provider']='govmap_only'
    summary['followup_reviewed_items']=len(follow_review)
    (review_dir/'GOVMAP_CACHE_BUILD.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--packet',type=Path,required=True)
    parser.add_argument('--reviews',type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(build(args.packet,args.reviews),ensure_ascii=False,indent=2))
