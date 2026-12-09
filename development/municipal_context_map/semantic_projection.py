"""Extend the Municipalities collection with admitted source facts and matters.

The old collection and research database remain read-only. No retrieval hit or
shared map feature can admit a timeline relationship through this adapter.
"""
import copy,hashlib,json,mimetypes
from functools import lru_cache
from pathlib import Path
from municipal_assets import registered_asset
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data/semantic-extension.json'

def sha(path):return hashlib.sha256(registered_asset(path).read_bytes()).hexdigest()

@lru_cache(maxsize=2)
def load(version):
    data=json.loads(DATA.read_text())
    if data['status']!='source_reviewed_ai':raise ValueError('Context extension has not passed source review')
    for source in data['inputs'].values():
        if sha(source['path'])!=source['sha256']:raise ValueError('Reviewed context source changed: '+source['path'])
    return data

def additions():return load(DATA.stat().st_mtime_ns)

def extend(collection):
    extra=additions();data=copy.deepcopy(collection)
    for key in ['episodes','claims','evidence','uncertainties']:
        ids={x['id'] for x in data[key]}
        data[key].extend(copy.deepcopy(x) for x in extra[key] if x['id'] not in ids)
    data['topic_graph']['assignments'].extend(copy.deepcopy(extra['assignments']))
    data['item_source_passages']['views'].update(copy.deepcopy(extra['views']))
    he=data['hebrew_presentation']
    for key,values in extra['hebrew_presentation'].items():he[key].update(copy.deepcopy(values))
    context=data['automatic_context'];episodes={e['id']:e for e in data['episodes']}
    for matter in extra['matters']:
        story=copy.deepcopy(matter['story']);sid=story['id'];members=matter['member_ids']
        if len(story['events'])>3 or any(episodes[x]['municipality_id']!=story['municipality_id'] for x in members):
            raise ValueError('Invalid same-municipality timeline')
        old=next((s for s in data['topic_graph']['scenarios'] if s['id']==sid),None)
        if old:
            context.setdefault('extended_original_histories',[]).append(old)
            data['topic_graph']['scenarios']=[s for s in data['topic_graph']['scenarios'] if s['id']!=sid]
        data['topic_graph']['scenarios'].append(story)
        context['matter_memberships'][sid]=members
        for alias in [sid]+matter['aliases']:context['scope_routes']['history:'+alias]=sid
        for record in members:context['record_routes'][record]=sid
        # Preserve the old correction as audit history while its changed matter
        # now uses the independently reviewed wider source chronology.
        correction='story:'+sid
        corrections=data['item_source_passages'].get('presentation_corrections',{})
        if correction in corrections:
            context.setdefault('extended_original_corrections',{})[correction]=corrections.pop(correction)
    context['policy_version']=2
    context['reviewed_extension']=str(DATA)
    context['single_message_he']='במקורות שנבדקו לעניין זה לא הוכח המשך. באוסף קיימים גם מסמכים שטרם נבדקו סמנטית.'
    # Geographic labels and any adjudicated source-name corrections live in a
    # separate store. They never create timeline members.
    from .citizen_experience.content import questions
    data['citizen_questions']=questions()
    return correct_source_names(data)


def correct_source_names(data):
    """Apply the one adjudicated address correction to either presentation.

    Original SQL/source artifacts and prior review judgments remain unchanged.
    This function is called after old selection hash checks, never inside them.
    """
    catalog=ROOT/'data/context.sqlite3'
    if catalog.exists():
        from .store import presentation_corrections
        for correction in presentation_corrections():
            record=data['hebrew_presentation']['records'][correction['record_id']]
            for field,value in correction['fields'].items():record[field]=value
            view=data['item_source_passages']['views'].get('record:'+correction['record_id'])
            if view:
                view['previous_text_he']=view['text_he']
                view['text_he']=record['summary']
                view['text_sha256']=hashlib.sha256(record['summary'].encode()).hexdigest()
                view['correction_review']=correction['source_ref']
            data.setdefault('source_name_corrections',[]).append(correction)
    return data

def source_file(evidence_id,page=None):
    entry=additions()['source_registry'].get(evidence_id)
    if entry is None:raise KeyError(evidence_id)
    if sha(entry['path'])!=entry['sha256']:raise ValueError('Original evidence changed')
    if page is not None:
        target=entry['images'].get(str(page))
        if not target:raise KeyError(page)
        kind='image/png'
    elif entry.get('text'):
        target=entry['text'];kind='text/plain; charset=utf-8'
    else:
        target=entry;kind=mimetypes.guess_type(entry['path'])[0] or 'application/octet-stream'
    path=registered_asset(target['path'])
    if sha(path)!=target['sha256']:raise ValueError('Evidence asset changed')
    return path,kind
