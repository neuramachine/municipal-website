"""Bounded cache/authority checks against a disposable database, never live data."""
import json
import sqlite3
import tempfile
import time
from pathlib import Path

import geo_cache


def run():
    results=[]
    def check(name,condition):
        results.append({'check':name,'pass':bool(condition)})
        if not condition:
            raise AssertionError(name)
    original=geo_cache.DB
    try:
        with tempfile.TemporaryDirectory(prefix='municipal-geo-check-') as folder:
            geo_cache.DB=Path(folder)/'geo.sqlite3'
            geo_cache.initialize()
            sample={'results':[{'id':'test:address','text':'כתובת בדיקה','type':'address','shape':'POINT(1 2)','untrusted':'discard'}]}
            geo_cache.save_govmap('  כתובת  בדיקה ', 'test-city',sample)
            hit=geo_cache.cached('govmap','כתובת בדיקה','test-city')
            check('persisted_lookup_and_normalized_key',hit['cache_hit'] and hit['data']['results'][0]['id']=='test:address')
            check('untrusted_payload_fields_discarded','untrusted' not in hit['data']['results'][0])
            check('municipalities_isolated',geo_cache.cached('govmap','כתובת בדיקה','other-city') is None)
            with sqlite3.connect(geo_cache.DB) as con:
                check('cache_available_to_new_connection',con.execute('SELECT count(*) FROM lookup_cache').fetchone()[0]==1)
                check('navigation_cache_does_not_admit_source_matches',con.execute("SELECT count(*) FROM locations WHERE provider_id='test:address'").fetchone()[0]==0)
            geo_cache.save_govmap('provider unavailable','test-city',{'provider_error':True})
            with geo_cache.connect() as con:
                row=con.execute("SELECT status,expires_at-checked_at ttl FROM lookup_cache WHERE query='provider unavailable'").fetchone()
                check('provider_error_has_short_retry_window',row['status']=='provider_error' and row['ttl']==60)
                con.execute("UPDATE lookup_cache SET expires_at=? WHERE query='provider unavailable'",(time.time()-1,))
            check('transient_failure_can_be_retried',geo_cache.cached('govmap','provider unavailable','test-city') is None)
            geo_cache.save_govmap('not found','test-city',{})
            check('no_match_saved',geo_cache.cached('govmap','not found','test-city')['status']=='no_match')
            with geo_cache.connect() as con:
                place=con.execute("SELECT place_id FROM locations WHERE status='reviewed' LIMIT 1").fetchone()[0]
                con.execute("UPDATE locations SET source_fingerprint='test-only-changed-source' WHERE place_id=?",(place,))
            geo_cache.initialize()
            geo_cache.initialize()
            row=geo_cache.location(place)
            check('changed_source_blocks_old_review_after_restarts',row['status']=='needs_review' and row['review_id'] is None and row['itm_x'] is None)
            with geo_cache.connect() as con:
                con.execute("UPDATE locations SET provider='google',status='reviewed',review_id='test',longitude=35,latitude=32 WHERE place_id=?",(place,))
            check('google_points_never_admitted_to_govmap',not geo_cache.decorate_place({'id':place,'name_he':'בדיקה','features':[]})['features'])
            check('conversion_reused',geo_cache.convert(200000,750000,2039,4326)==geo_cache.convert(200000,750000,2039,4326))
    finally:
        geo_cache.DB=original
    return {'fixture_only':True,'live_database_modified':False,'checks':results}


if __name__=='__main__':
    result=run()
    output=Path(__file__).parent/'validation/geo_cache/CACHE_CHECKS.json'
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))
