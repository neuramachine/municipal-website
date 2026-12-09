"""Read the admitted, source-bound resident context from the research database."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from municipal_assets import registered_asset
import sqlite3

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT.parents[1] / 'municipal_corpus_research/data/research.sqlite3'


def fingerprint(record, data, evidence, aliases=None):
    rid = record['id']
    key = 'record:' + rid
    views = data['item_source_passages']
    text = (views.get('presentation_corrections', {}).get(key, {}).get('final_text_he')
            or views['views'].get(key, {}).get('text_he')
            or data['hebrew_presentation']['records'][rid].get('summary'))
    city=record['municipality_id']
    binding = [(aliases or {}).get(city,city), record['date'], record['document_id'],
               data['hebrew_presentation']['records'][rid], text,
               [(eid, evidence[eid].get('document_sha256'), evidence[eid].get('physical_pages')) for eid in record['evidence_ids']]]
    return hashlib.sha256(json.dumps(binding, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@lru_cache(maxsize=1)
def published(revision):
    with sqlite3.connect(DATABASE.as_uri() + '?mode=ro', uri=True) as db:
        row = db.execute("SELECT payload_json FROM research_stage_artifacts WHERE stage_id='decision_relevance' AND path='publication.json' AND sha256=?", (revision,)).fetchone()
    if not row or hashlib.sha256(row[0].encode()).hexdigest() != revision:
        raise ValueError('Research publication differs from admitted revision')
    return json.loads(row[0])


def publication():
    if not DATABASE.is_file():
        return None
    with sqlite3.connect(DATABASE.as_uri()+'?mode=ro', uri=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='resident_decision_publication'").fetchone():
            return None
        row=db.execute('SELECT revision FROM resident_decision_publication WHERE id=1').fetchone()
    return published(row[0]) if row else None


@lru_cache(maxsize=48)
def original_digest(path, modified_ns, size):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def available(source):
    path=registered_asset(source['path'])
    try:
        stat=path.stat()
        return original_digest(str(path),stat.st_mtime_ns,stat.st_size)==source['sha256']
    except OSError:
        return False


def unavailable_questions(bundle):
    changed={sid for sid,source in bundle['sources'].items() if not available(source)}
    return {key for key,answer in bundle['answers'].items()
            if any(ref['source_id'] in changed for ref in answer['sources'])}


def project(data):
    from research_identity import aliases
    bundle = publication()
    if not bundle:
        return data
    city_aliases=aliases()
    evidence = {e['id']: e for e in data['evidence']}
    profiles = {}
    for record in data['episodes']:
        rid = record['id']
        profile = bundle['records'].get(rid)
        if profile and fingerprint(record, data, evidence,city_aliases) == profile['binding']:
            profiles[rid] = profile
    # An endpoint or source change invalidates both orientations. No new record
    # or inherited group membership can stand in for a reviewed target.
    unavailable=unavailable_questions(bundle)
    def allowed(questions):
        return [q for q in questions if q['guidance_id'] not in unavailable]
    data['resident_decision_context']={}
    for rid,p in profiles.items():
        sources=[{**s,'questions':allowed(s['questions'])} for s in p['related_documents']]
        eligible=[e for e in p['links'] if e['other'] in profiles]
        # Keep every supported edge in the DB. Limit only the displayed list,
        # after checking both endpoints, so a stale target cannot use a place.
        # Later research layers append evidence and questions to these lists.
        # Each request needs its own lists so the cached publication stays immutable.
        context={k:list(p[k]) for k in ('context_documents','context_questions') if k in p}
        data['resident_decision_context'][rid]={**p,**context,'direct':allowed(p['direct']),
            'links':[{**e,'questions':allowed(e['questions'])} for e in eligible[:9]],
            'related_documents':[s for s in sources if s['questions']]}
    data['resident_context_cities']=sorted({p['municipality_id'] for p in bundle['records'].values()})
    return data


def answer_overlay(data, collection, guidance):
    bundle = publication()
    if not bundle:
        return data
    profiles = collection.get('resident_decision_context', {})
    blocked=unavailable_questions(bundle)
    for entry in bundle['questions']:
        if entry['answer_id'] in blocked or not all(rid in profiles for rid in entry['record_ids']):
            continue
        data['questions'].append({**entry, 'bindings': {rid:guidance['bindings'][rid] for rid in entry['record_ids']}})
        data['answers'][entry['answer_id']] = bundle['answers'][entry['answer_id']]
    data['sources'].update({key: {k:v for k,v in value.items() if k not in ('path','image','image_sha256','page')}
                           for key,value in bundle['sources'].items()})
    return data


def source_file(identifier, page):
    bundle=publication()
    if not bundle:
        raise KeyError(identifier)
    source = bundle['sources'][identifier]
    original=registered_asset(source['path'])
    if hashlib.sha256(original.read_bytes()).hexdigest()!=source['sha256']:
        raise ValueError('Municipal source has changed')
    if page is None:
        return original,'application/pdf'
    if int(page)!=source['page']:
        raise KeyError(page)
    image=ROOT/source['image']
    if hashlib.sha256(image.read_bytes()).hexdigest()!=source['image_sha256']:
        raise ValueError('Source page has changed')
    return image,'image/png'
