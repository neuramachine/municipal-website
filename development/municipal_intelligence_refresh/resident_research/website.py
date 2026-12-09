"""Versioned research-only decision context and the independently researched city question menu."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sqlite3
from municipal_assets import registered_asset

ROOT = Path(__file__).resolve().parent
DB = ROOT.parents[1] / 'municipal_corpus_research/data/research.sqlite3'


@lru_cache(maxsize=6)
def read_revision(phase, revision):
    with sqlite3.connect(DB.as_uri()+'?mode=ro', uri=True) as db:
        row=db.execute("SELECT payload_json FROM research_stage_artifacts WHERE stage_id=? AND path=? AND sha256=?",
                       ('resident_research',phase+'.json',revision)).fetchone()
    if not row or hashlib.sha256(row[0].encode()).hexdigest()!=revision:
        raise ValueError('Resident research revision differs from its saved data')
    return json.loads(row[0])


def snapshots():
    with sqlite3.connect(DB.as_uri()+'?mode=ro', uri=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='civic_publications'").fetchone():
            return {}
        rows=db.execute('SELECT phase,revision FROM civic_publications').fetchall()
    return {phase:read_revision(phase,rev) for phase,rev in rows}


@lru_cache(maxsize=160)
def file_digest(path, size, mtime):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def same_file(path, expected):
    try:
        path = registered_asset(path)
        stat = path.stat()
        return file_digest(str(path),stat.st_size,stat.st_mtime_ns)==expected
    except OSError:
        return False


def admitted(item, profiles, sources):
    return all(profiles.get(k,{}).get('binding')==v for k,v in item['bindings'].items()) and all(
        key in sources and same_file(sources[key]['path'],sources[key]['sha256']) for key in item.get('checked_sources',[]))


def project(data):
    phases=snapshots()
    profiles=data.get('resident_decision_context',{})
    context=phases.get('context',{})
    sources=context.get('sources',{})
    active={}
    for conn in context.get('items',[]):
        if not admitted(conn,profiles,sources):
            continue
        active[conn['id']]=conn
        for rid in conn['bindings']:
            profile=profiles[rid]
            refs=[{'label':sources[ref['source_id']]['title_he'],'href':sources[ref['source_id']]['local_href'],'pages':ref['pages']} for ref in conn['references']]
            profile.setdefault('context_documents',[]).append({k:conn[k] for k in ('id','title_he','reason_he','limit_he')}|{'references':refs})
            if conn.get('guide'):
                profile.setdefault('context_questions',[]).append({'theme_he':conn['title_he'],'questions':[conn['guide']]})
            # Corroboration must explicitly bind both endpoint decisions.
            others=conn['bindings'].keys()-{rid}
            for edge in profile['links']:
                if edge['other'] in others:
                    edge['additional_context_he']=conn['reason_he']
            profile['links']=sorted(profile['links'],key=lambda e:not bool(e.get('additional_context_he')))
    study=phases.get('resident-study',{})
    if study.get('context_revision')==context.get('identity') and study:
        menus={}
        study_sources={**sources,**study['sources']}
        for item in study['questions']:
            if admitted(item,profiles,study_sources) and all(i in active for i in item.get('context_ids',[])):
                menus.setdefault(item['municipality_id'],[]).append({k:item[k] for k in
                    ('id','record_ids','question_he','topic_he','why_he','demand_sources','answer_entry','municipality_id')})
        data['resident_city_questions']=menus
    return data


def answers(result, collection, guidance):
    from research_identity import aliases, project as public_identity
    phases=snapshots()
    sources=phases.get('context',{}).get('sources',{})
    profiles=collection.get('resident_decision_context',{})
    for key,src in sources.items():
        if key.startswith('civic-doc-'):
            result['sources'][key]={k:v for k,v in src.items() if k not in ('path','images')}
    for c in phases.get('context',{}).get('items',[]):
        if not c.get('guide') or not admitted(c,profiles,sources):continue
        key=c['guide']['guidance_id']
        result['answers'][key]=c['answer']
        result['questions'].append({'id':key,'guidance_id':key,'kind':'resident','municipality_id':c['municipality_id'],
            'record_ids':list(c['bindings']),'question_he':c['guide']['question_he'],'answer_id':key,
            'bindings':{rid:guidance['bindings'][rid] for rid in c['bindings']},'evidence_checked_on':c['checked_on']})
    study=phases.get('resident-study',{})
    live={i['id'] for menu in collection.get('resident_city_questions',{}).values() for i in menu}
    existing={q['id']:q for q in result['questions']}
    city_names=aliases()
    def digest(value):
        encoded=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        return hashlib.sha256(encoded).hexdigest()
    for item in study.get('questions',[]):
        if item['id'] not in live:continue
        originals=[existing.get(key) for key in item['origin_entries']]
        if any(not q or city_names.get(q['municipality_id'],q['municipality_id'])!=item['municipality_id'] for q in originals):continue
        values=[result['answers'].get(q['answer_id'],{}) for q in originals]
        # Research proposals bind the website's public city identity. Older answers
        # may still carry the municipality's registered archive alias on disk.
        revisions=[digest(public_identity(v)) if v.get('municipality_id')!=item['municipality_id'] else digest(v) for v in values]
        if revisions!=item['origin_revisions'] or any(v.get('validation_status')!='independently_reviewed' for v in values):continue
        key=item['answer_entry']
        result['answers'][key]=item['answer']
        result['questions'].append({'id':key,'guidance_id':key,'answer_id':key,'kind':'resident','municipality_id':item['municipality_id'],
            'question_he':item['question_he'],'evidence_checked_on':study['as_of'][:10],'active_modes':['research'],
            'record_ids':item['record_ids'],'bindings':{rid:guidance['bindings'][rid] for rid in item['bindings']},
            'civic_research':{k:item[k] for k in ('topic_he','why_he','demand_sources')}})
    return result


def recovered_page(key, page):
    if page is None:raise KeyError(key)
    src=snapshots()['resident-study']['sources'][key]
    image=src['images'][str(int(page))]
    if not same_file(src['path'],src['sha256']) or not same_file(image['path'],image['sha256']):
        raise ValueError('Source changed')
    return registered_asset(image['path']),'image/png'


def source_file(key, page):
    src=snapshots()['context']['sources'][key]
    if not same_file(src['path'],src['sha256']):raise ValueError('Original changed')
    if page is None:return registered_asset(src['path']),'application/pdf'
    image=src['images'][str(int(page))]
    if not same_file(image['path'],image['sha256']):raise ValueError('Original page changed')
    return registered_asset(image['path']),'image/png'
