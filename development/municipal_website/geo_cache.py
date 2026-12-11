"""Persistent navigation cache, separate from the immutable source semantics.

Only reviewed GovMap bindings become decision features. Free searches stay
navigation-only. External address leads need their own source and GovMap check.
"""
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs, quote


ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get('MUNICIPAL_GEO_CACHE', ROOT / 'data/geo.sqlite3'))
SOURCE_DB = ROOT.parent / 'municipal_context_map/data/context.sqlite3'
DAY = 86400
_guard = threading.RLock()
_locks = {}


@contextmanager
def connect():
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def normalized(query):
    return ' '.join(unicodedata.normalize('NFKC', str(query)).split())[:250]


def convert(x, y, source_crs, target_crs):
    """Reuse coordinate conversion across reloads as well as across requests."""
    x, y = float(x), float(y)
    if source_crs not in {2039, 3857, 4326} or target_crs not in {2039, 4326} or not all(math.isfinite(n) for n in [x, y]):
        raise ValueError('Invalid coordinate conversion')
    with connect() as con:
        found = con.execute('SELECT target_x,target_y FROM coordinate_cache WHERE source_crs=? AND x=? AND y=? AND target_crs=?', (source_crs,x,y,target_crs)).fetchone()
        if found:
            return tuple(found)
    from pyproj import Transformer
    a, b = Transformer.from_crs(source_crs, target_crs, always_xy=True).transform(x,y)
    with connect() as con:
        con.execute('INSERT OR IGNORE INTO coordinate_cache VALUES(?,?,?,?,?,?)',(source_crs,x,y,target_crs,a,b))
    return a, b


def initialize():
    DB.parent.mkdir(exist_ok=True)
    with connect() as con:
        con.executescript((ROOT/'geo_schema.sql').read_text())
        if 'reference_name_he' not in {r['name'] for r in con.execute('PRAGMA table_info(locations)')}:
            con.execute('ALTER TABLE locations ADD COLUMN reference_name_he TEXT')
    source = sqlite3.connect('file:'+str(SOURCE_DB)+'?mode=ro',uri=True)
    source.row_factory = sqlite3.Row
    try:
        for item in source.execute('SELECT * FROM places'):
            p = dict(item)
            fingerprint = hashlib.sha256(json.dumps(p,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            with connect() as con:
                saved=con.execute('SELECT source_fingerprint FROM locations WHERE place_id=?',(p['id'],)).fetchone()
                if saved and saved['source_fingerprint']!=fingerprint:
                    # Changed source identity invalidates its old review. A
                    # previously admitted coordinate cannot silently migrate.
                    con.execute("UPDATE locations SET municipality_id=?,source_name_he=?,source_kind=?,source_fingerprint=?,status='needs_review',provider=NULL,provider_id=NULL,provider_ids_json=NULL,longitude=NULL,latitude=NULL,itm_x=NULL,itm_y=NULL,review_id=NULL WHERE place_id=?",(p['municipality_id'],p['name_he'],p['kind'],fingerprint,p['id']))
                    con.execute('DELETE FROM lookup_aliases WHERE place_id=?',(p['id'],))
                    continue
                con.execute('INSERT OR IGNORE INTO locations(place_id,municipality_id,source_name_he,source_kind,source_fingerprint) VALUES(?,?,?,?,?)',(p['id'],p['municipality_id'],p['name_he'],p['kind'],fingerprint))
            old = source.execute('SELECT f.*,p.limit_he,p.validation_id review_id FROM features f JOIN place_features p ON p.feature_id=f.id WHERE p.place_id=?',(p['id'],)).fetchone()
            if not old:
                continue
            coords = parse_qs(urlsplit(old['map_url']).query).get('c', [''])[0].split(',')
            if len(coords) != 2:
                continue
            x,y = map(float,coords)
            lon,lat = convert(x,y,2039,4326)
            with connect() as con:
                con.execute("UPDATE locations SET status='reviewed',provider='govmap',provider_id=?,reference_kind=?,longitude=?,latitude=?,itm_x=?,itm_y=?,limit_he=?,review_id=?,checked_at=? WHERE place_id=? AND review_id IS NULL AND status='unresolved'",(old['id'],old['kind'],lon,lat,x,y,old['limit_he'],old['review_id'],time.time(),p['id']))
    finally:
        source.close()
    purge_expired()


def purge_expired():
    now = time.time()
    with connect() as con:
        # IDs and source judgments survive; expired provider coordinates do not.
        con.execute("UPDATE locations SET longitude=NULL,latitude=NULL,itm_x=NULL,itm_y=NULL,status='expired' WHERE provider='google' AND expires_at<=? AND longitude IS NOT NULL",(now,))
        con.execute('DELETE FROM lookup_cache WHERE expires_at<=?',(now,))


def _lock(key):
    with _guard:
        return _locks.setdefault(key,threading.Lock())


def cached(provider,query,city=''):
    purge_expired()
    with connect() as con:
        row = con.execute('SELECT * FROM lookup_cache WHERE provider=? AND municipality_id=? AND query=?',(provider,city,normalized(query))).fetchone()
        if not row:
            return None
        con.execute('UPDATE lookup_cache SET hit_count=hit_count+1 WHERE provider=? AND municipality_id=? AND query=?',(provider,city,normalized(query)))
        return {'status':row['status'],'data':json.loads(row['payload_json'] or '{}'),'cache_hit':True}


def save_lookup(provider,query,city,status,data):
    if provider not in {'govmap','google'}:
        raise ValueError('Unknown provider')
    now=time.time()
    ttl=60 if status=='provider_error' else DAY if status=='no_match' else 29*DAY
    with connect() as con:
        con.execute('INSERT OR REPLACE INTO lookup_cache(provider,municipality_id,query,status,payload_json,checked_at,expires_at,hit_count) VALUES(?,?,?,?,?,?,?,0)',(provider,city,normalized(query),status,json.dumps(data,ensure_ascii=False),now,now+ttl))
        con.execute('INSERT INTO lookup_attempts(provider,municipality_id,query,attempted_at,status) VALUES(?,?,?,?,?)',(provider,city,normalized(query),now,status))
    return {'status':status,'data':data,'cache_hit':False}


def save_govmap(query,city,data):
    """Browser lookup uses GovMap's supported CORS route; save its result once.

    The server's direct lookup is rejected by the provider. No forged origin or
    proxy headers are used. These candidates are never admitted source matches.
    """
    if not isinstance(data,dict):
        raise ValueError('Invalid lookup')
    clean={}
    for key in ['results','suggestions']:
        clean[key]=[{k:r[k] for k in ['id','text','originalText','partial_match','type','shape'] if k in r} for r in data.get(key,[])[:10] if isinstance(r,dict)]
    status='provider_error' if data.get('provider_error') else 'found' if clean['results'] or clean['suggestions'] else 'no_match'
    return save_lookup('govmap',query,city,status,clean)


def location(place_id):
    purge_expired()
    with connect() as con:
        row=con.execute('SELECT * FROM locations WHERE place_id=?',(place_id,)).fetchone()
    if not row:
        return None
    with connect() as con:
        con.execute('UPDATE locations SET read_count=read_count+1 WHERE place_id=?',(place_id,))
    return dict(row)


def decorate_place(place):
    row=location(place['id'])
    if not row:
        return place
    place={**place,'geo_status':row['status'],'geo_cache':{'provider':row['provider'],'checked_at':row['checked_at'],'expires_at':row['expires_at'],'review_id':row['review_id']}}
    if row['status']!='reviewed' or not row['review_id'] or row['provider'] not in {'govmap','municipality'}:
        return place
    center={'x':row['itm_x'],'y':row['itm_y'],'crs':2039}
    url='https://www.govmap.gov.il/?'+urlencode({'c':str(row['itm_x'])+','+str(row['itm_y'])})
    feature={'id':row['provider_id'] or place['id'],'provider':row['provider'],'kind':row['reference_kind'],'name_he':row['reference_name_he'] or place['name_he'],'map_url':url,'center':center,'context_radius_m':row['context_radius_m'],'relation':'reviewed_reference','limit_he':row['limit_he'],'review_id':row['review_id']}
    # Existing reviewed detail is richer; preserve it, adding the cached center.
    if place['features'] and row['provider']=='govmap':
        feature={**feature,**place['features'][0],'provider':'govmap','center':center}
    return {**place,'features':[feature]}


def decorate_context(data):
    return {**data,'places':[decorate_place(p) for p in data['places']]}


def summary():
    with connect() as con:
        return {'database':str(DB),'locations':[dict(r) for r in con.execute('SELECT status,provider,count(*) count FROM locations GROUP BY status,provider')], 'lookup_attempts':con.execute('SELECT count(*) FROM lookup_attempts').fetchone()[0], 'lookup_cache_hits':con.execute('SELECT coalesce(sum(hit_count),0) FROM lookup_cache').fetchone()[0]}


def search_plan(query,city=''):
    """Reuse independently confirmed address/name leads; never Google points."""
    with connect() as con:
        rows=con.execute('SELECT DISTINCT target_query FROM lookup_aliases WHERE municipality_id=? AND source_query=? ORDER BY target_query LIMIT 2',(city,normalized(query))).fetchall()
    return {'govmap':cached('govmap',query,city),'queries':[r[0] for r in rows]}
