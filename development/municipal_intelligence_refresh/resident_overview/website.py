"""Read the reviewed research menu for the ten-city cohort."""
from functools import lru_cache
import hashlib
import json
import sqlite3
from municipal_assets import registered_asset

from ..resident_research.website import DB, same_file


@lru_cache(maxsize=6)
def read_release(revision, stage='resident_overview'):
    with sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True) as db:
        row = db.execute(
            'SELECT payload_json FROM research_stage_artifacts WHERE stage_id=? AND path=? AND sha256=?',
            (stage, 'publication.json', revision)
        ).fetchone()
    if not row or hashlib.sha256(row[0].encode()).hexdigest() != revision:
        raise ValueError('Resident question publication does not match its reviewed revision')
    return json.loads(row[0])


def snapshot():
    with sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True) as db:
        db.execute('BEGIN')
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE name IN ('city_question_release','resident_overview_release')")}
        revisions = []
        for stage, table in (('city_questions','city_question_release'), ('resident_overview','resident_overview_release')):
            if table in tables:
                row = db.execute('SELECT revision FROM ' + table + ' WHERE id=1').fetchone()
                if row:
                    revisions.append((stage, row[0]))
    return combined(tuple(revisions)) if revisions else None


@lru_cache(maxsize=4)
def combined(revisions):
    questions, sources, cities = [], {}, []
    for stage, revision in revisions:
        release = read_release(revision, stage)
        for key, source in release['sources'].items():
            if key in sources and sources[key]['sha256'] != source['sha256']:
                raise ValueError('Conflicting resident evidence: ' + key)
            sources.setdefault(key, source)
        questions.extend(dict(item, evidence_checked_on=release['as_of']) for item in release['questions'])
        cities.extend(release['cities'])
    return {'questions':questions, 'sources':sources, 'cities':list(dict.fromkeys(cities))}


def project(collection):
    release = snapshot()
    if release is None:
        return collection
    profiles = collection.get('resident_decision_context', {})
    originals = {qid for qid, src in release['sources'].items() if same_file(src['path'], src['sha256'])}
    existing = {q['id']: q for q in collection.get('citizen_questions', [])}
    featured = collection.setdefault('resident_city_questions', {})
    admitted = []
    broad = {}
    for item in release['questions']:
        city = item['municipality_id']
        if not all(profiles.get(rid, {}).get('binding') == binding for rid, binding in item['bindings'].items()):
            continue
        if any(ref['source_id'] not in originals for ref in item['answer']['sources']):
            continue
        route = {'answer_entry': item['id'], 'record_ids': item['record_ids'],
                 'primary_record_id': item['primary_record_id'], 'resident_route_kind': item['route_kind']}
        if item['kind'] == 'overview':
            broad.setdefault(city, []).append({key: item[key] for key in
                ('id','municipality_id','question_he','topic_he','why_he','demand_sources')} | route)
        else:
            question = existing.get(item['id'])
            if not question or question['question_he'] != item['question_he'] or question['municipality_id'] != city:
                continue
            question.update(route, source_record_ids=item['record_ids'])
        admitted.append(item['id'])
    for city, rows in broad.items():
        featured[city] = rows + [row for row in featured.get(city, []) if row['id'] not in admitted]
    collection['resident_question_research'] = {'cities':release['cities'], 'admitted':admitted}
    return collection


def answers(result, collection, guidance):
    release = snapshot()
    if release is None:
        return result
    admitted = set(collection.get('resident_question_research', {}).get('admitted', []))
    for q in release['questions']:
        if q['id'] not in admitted:
            continue
        for ref in q['answer']['sources']:
            sid = ref['source_id']
            src = release['sources'][sid]
            if sid in result['sources'] and result['sources'][sid]['sha256'] != src['sha256']:
                raise ValueError('Resident source changed: ' + sid)
            result['sources'].setdefault(sid, {k:v for k,v in src.items() if k not in ('path','images')})
        result['answers'][q['id']] = q['answer']
        result['questions'].append({
            'id':q['id'], 'answer_id':q['id'], 'guidance_id':q['id'], 'kind':'resident',
            'municipality_id':q['municipality_id'], 'question_he':q['question_he'],
            'active_modes':['research'], 'record_ids':q['record_ids'],
            'bindings':{rid:guidance['bindings'][rid] for rid in q['record_ids']},
            'evidence_checked_on':q['evidence_checked_on'], 'civic_routing':{'kind':q['route_kind'],'reason_he':q['routing_note_he']},
            'civic_research':{'topic_he':q['topic_he'],'why_he':q['why_he'],'demand_sources':q['demand_sources'],
                             'cite_parts':q.get('cite_parts',False)}})
    return result


def source_file(key, page=None):
    release = snapshot()
    source = (release or {}).get('sources', {}).get(key)
    if not source or not key.startswith('city-source-') or not same_file(source['path'], source['sha256']):
        raise KeyError(key)
    if page is not None:
        image = source.get('images', {})[str(int(page))]
        if not same_file(image['path'], image['sha256']):
            raise ValueError('Reviewed page changed')
        return registered_asset(image['path']), 'image/png'
    return registered_asset(source['path']), source['mime']
