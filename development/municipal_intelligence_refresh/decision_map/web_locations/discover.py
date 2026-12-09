"""List decisions without a saved map match, or collect local and web leads for one.

discover.py                         # current decisions in the reviewed map municipalities
discover.py RECORD OUTPUT [--place HEBREW_NAME]   # investigate one of those decisions
Results are research inputs. Source review and publication happen separately.
"""
import argparse
import hashlib
import importlib.util
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

DEV = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(DEV))
from municipal_assets import registered_asset

if __package__:
    from .search_plans import search as search_plans
else:
    from search_plans import search as search_plans

GRAPH = DEV/'municipal_corpus_research/data/research.sqlite3'
SITE = 'http://127.0.0.1:8769'


def api(path, **params):
    with urlopen(SITE+path+'?'+urlencode(dict(research='1',**params)),timeout=60) as res:
        return json.load(res)


def page_plan_numbers(evidence):
    """Municipal PDFs sometimes print only the seven-digit national suffix."""
    import pymupdf
    numbers = {}
    for e in evidence:
        file = registered_asset(e['original_path'])
        if file.suffix.lower() != '.pdf' or not file.is_file():
            continue
        sha = hashlib.sha256()
        with file.open('rb') as raw:
            for chunk in iter(lambda:raw.read(1024*1024),b''):
                sha.update(chunk)
        if sha.hexdigest() != e['document_sha256']:
            raise ValueError('Cited municipal source changed')
        page = e.get('primary_page') or next(iter(e['physical_pages']), None)
        if not page:
            continue
        with pymupdf.open(file) as doc:
            text = doc[page-1].get_text()
        # PDF text order can put the telephone prefix on either side.
        # Remove the whole contact number before looking for planning suffixes.
        text = re.sub(r'(?<!\d)(?:0\d{1,2}[^\S\n]*[-־–‑][^\S\n]*\d{7}|\d{7}[^\S\n]*[-־–‑][^\S\n]*0\d{1,2})(?!\d)', ' ', text)
        # Save the page for review: several agenda items may share it.
        for n in dict.fromkeys(re.findall(r'(?<![\d,.])(?:\d{3}[-־])?\d{7}(?![\d,.])',text)):
            numbers.setdefault(n.replace('־','-'),[]).append({'evidence':e['id'],'page':page})
    return numbers


def investigate(rid, city, city_name, title, evidence, places, archive_search=None):
    numbers = page_plan_numbers(evidence)
    term = places[0] if places else title
    purpose = 'מיקום כתובת' if places or numbers else 'מסמכי העירייה ומיקום המיזם הציבורי'
    query = ' '.join([city_name,term,*list(numbers)[:2],purpose])
    local_terms = list(dict.fromkeys([term,*places,*numbers]))
    local, errors = {}, []
    for q in local_terms:
        try:
            local[q] = archive_search(q,city) if archive_search else api('/context-api/archive',q=q,municipality=city)
        except (OSError,ValueError) as exc:
            errors.append({'provider':'municipal_archive','query':q,'error':type(exc).__name__})
    # Reuse the municipal research provider's persistent successful-result
    # cache. Web rankings are discovery leads; never send their pins to GovMap.
    spec = importlib.util.spec_from_file_location('municipal_web', DEV/'municipal_source_connections/tools/connect.py')
    provider = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(provider)
    def search_web(text):
        try:
            return provider.search(text,count=6,country='ALL',search_lang='he',spellcheck=False)
        except (OSError,ValueError,sqlite3.Error) as exc:
            return {'status':'request_failed','query':text,'error':type(exc).__name__}

    web = search_web(query)
    # Each unresolved venue needs its own search even if a sibling already has a pin.
    per_place = {term:web} if places else {}
    for name in places[1:]:
        per_place[name] = search_web(' '.join([city_name,name,'מיקום כתובת']))
    terms = list(places) + list(numbers)
    for text in [title]+[e.get('hebrew_text','') for e in evidence]:
        terms.extend(re.findall(r'(?<!\d)\d{3}-\d{7}(?!\d)',text))
    plan_searches = []
    for q in dict.fromkeys(terms):
        try:
            plan_searches.append(search_plans(q,city_name))
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            errors.append({'provider':'planning_register','query':q,'error':type(exc).__name__})
    return dict(record=rid,municipality_id=city,subject_he=title,query=query,
                evidence=[{k:e[k] for k in ['id','document_sha256','physical_pages','original_path']} for e in evidence],
                local_results=local,web_results=web,place_web_results=per_place,planning_results=plan_searches,page_number_leads=numbers,
                errors=errors,admission='discovery_only')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('record',nargs='?');p.add_argument('output',type=Path,nargs='?');p.add_argument('--place')
    a=p.parse_args()
    data=api('/municipalities/api/presentation')
    if a.record:
        if not a.output or a.output.exists():p.error('Supply an unused output path')
        record=next((r for r in data['episodes'] if r['id']==a.record),None)
        if record is None:p.error('Unknown decision')
        city=record['municipality_id']
        ctx=api('/context-api/context',section='municipalities',municipality=city,view='records',record=a.record,scope='record:'+a.record)
        he=data['hebrew_presentation']
        city_name=(ctx.get('decision_map') or {}).get('city_he') or he['municipalities'][city]
        places=[a.place] if a.place else [p['name_he'] for p in ctx['places'] if not p['features'] and p['name_he']!=city_name]
        evidence=[e for e in data['evidence'] if e['id'] in record['evidence_ids']]
        results=investigate(a.record,city,city_name,he['records'][a.record]['subject'],evidence,places)
        with a.output.open('x') as f:json.dump(results,f,ensure_ascii=False,indent=2)
        print(results['record'],sum(r['count'] for r in results['local_results'].values()),results['web_results']['status'],
              sum(len(packet['response']['features']) for packet in results['planning_results']))
    else:
        with sqlite3.connect(GRAPH.as_uri()+'?mode=ro',uri=True) as db:
            cities={r[0] for r in db.execute('SELECT city FROM decision_map_overviews')}
            saved=set(db.execute('SELECT city,record_id,evidence_id,sha256 FROM decision_map_bindings WHERE feature_id IS NOT NULL'))
        hashes={e['id']:e['document_sha256'] for e in data['evidence']}
        for r in data['episodes']:
            city,rid=r['municipality_id'],r['id']
            if city in cities and not any((city,rid,e,hashes.get(e)) in saved for e in r['evidence_ids']):
                print(city,rid,data['hebrew_presentation']['records'][rid]['subject'],sep='\t')
