"""Project saved research into the original /ask UI, without a second design.

This is a presentation adapter, not another extraction or labeling pass. Source
text, reviewed memberships, date roles and uncertainty come from the SQL stores.
The original Municipality renderer and its CSS/markup remain read-only inputs.
"""
from __future__ import annotations
import copy
import json
import struct
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode
from research_store import ROOT, DB, DASHBOARD, ASK_DB, BASE, ro, digest
from municipal_assets import registered_asset
import place_research
import timeline_selection
sys.path.insert(0, str(ROOT.parent))
from municipal_context_map.semantic_projection import correct_source_names

sys.path.insert(0, str(DASHBOARD / 'src'))
from municipality.rag_dashboard_narratives import load_decision_collection
from municipality.rag_dashboard_ui import render_rag_dashboard_page

ASSETS = DASHBOARD / 'src/municipality'


def collection():
    # Read-only snapshots are cached only while both owning databases are unchanged.
    return _collection(DB.stat().st_mtime_ns, ASK_DB.stat().st_mtime_ns)


@lru_cache(maxsize=1)
def _collection(research_version, baseline_version):
    data=load_decision_collection()
    he=data['hebrew_presentation'];graph=data['topic_graph']
    episodes={e['id']:e for e in data['episodes']}
    original_stories=copy.deepcopy(graph['scenarios'])
    prior_events={e['id']:e for s in original_stories for e in s['events'] if e['record_kind']=='reported_prior_event'}
    with ro(DB) as c:
        records={r['id']:dict(r) for r in c.execute("SELECT * FROM records WHERE origin!='legacy' ORDER BY rowid")}
        cases=[json.loads(r[0]) for r in c.execute('SELECT payload FROM cases ORDER BY rowid')]
        sources={r[0]:json.loads(r[1]) for r in c.execute('SELECT id,payload FROM sources')}
        facets=[dict(r) for r in c.execute('SELECT * FROM facets')]
        links=[dict(r) for r in c.execute('SELECT * FROM links ORDER BY id')]
        place_links=[dict(r) for r in c.execute('SELECT * FROM place_relations WHERE admitted=1 ORDER BY id')]
        cities=[dict(r) for r in c.execute("SELECT m.*,count(r.id) archive_count FROM municipalities m JOIN records r ON r.municipality_id=m.id WHERE r.origin='legacy' GROUP BY m.id")]
    views=data['item_source_passages']['views']
    source_routes={}
    for city in cities:
        existing=next((m for m in data['municipalities'] if m['id']==city['id']),None)
        if existing:existing['archive_count']=city['archive_count']
        else:data['municipalities'].append({'id':city['id'],'name':city['name_he'],'archive_count':city['archive_count']})
        he['municipalities'][city['id']]=city['name_he']

    def source_view(refs,text,id):
        passages=[];evidence_ids=[]
        for i,ref in enumerate(refs):
            sid=ref['source_id'];page=ref.get('page')
            if sid.startswith('base:'):
                ev_id=sid[5:];ev=next(e for e in data['evidence'] if e['id']==ev_id)
                locator=next(p for p in ev['page_locators'] if p['page']==page)
                image=BASE/locator['image_path']
            else:
                s=sources[sid];ev_id='research-source:'+sid
                source_routes[ev_id]=sid
                if not any(e['id']==ev_id for e in data['evidence']):
                    data['evidence'].append({'id':ev_id,'document_id':'research-document:'+s['sha256'],
                        'document_sha256':s['sha256'],'original_path':s['path'],'source_urls':[s['url']],
                        'physical_pages':list(range(1,s.get('pages',0)+1)), 'primary_page':page,
                        'hebrew_text':ref.get('quote_he','')})
                if page:image=registered_asset(s['path']).parent/f'page-{page}.png'
            evidence_ids.append(ev_id)
            if page:
                raw=image.read_bytes()
                if raw[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError('Expected a saved PNG page')
                width,height=struct.unpack('>II',raw[16:24])
                passages.append({'evidence_id':ev_id,'page':page,'quote_he':ref.get('quote_he',''),
                    'regions':ref.get('regions',[]),'image_width':width,'image_height':height,'image_sha256':digest(image)})
        return {'id':id,'text_he':text,'text_sha256':digest_text(text),'coverage':'supported',
                'passages':passages,'evidence_ids':evidence_ids,'web_refs':[r for r in refs if not r.get('page')]}
    topic_ids={n['id'] for n in graph['nodes']}
    for row in records.values():
        if row['origin']!='research':continue
        if row['status']!='reviewed_ai':raise ValueError('Unreviewed research record')
        p=json.loads(row['payload']);eid=row['id']
        view=source_view(p['source_refs'],row['body_he'],'record:'+eid);evidence_ids=view['evidence_ids']
        first=sources[p['source_refs'][0]['source_id']]
        claim_id='research-claim:'+p['id'];status='research:'+p['action']
        # The source action is retained verbatim; this badge describes provenance.
        he['statuses'][status]='מתועד במקור נוסף'
        he['records'][eid]={'subject':row['title_he'],'summary':row['body_he']}
        item={'id':eid,'initial_record_id':p['id'],'municipality_id':row['municipality_id'],
            'meeting_id':'research-meeting:'+first['id'],'document_id':'research-document:'+first['sha256'],
            'date':row['date'],'date_role':p.get('date_role'),'other_dates':p.get('other_dates',[]),
            'subject':row['title_he'],'summary':row['body_he'],'procedural_status':status,
            'action':p['action'],'claim_ids':[claim_id],'evidence_ids':evidence_ids,'uncertainty_ids':[],
            'review_status':p['review_status'],'research_origin':row['origin'],'reason_he':p.get('reason_he'),
            'source_refs':p['source_refs']}
        episodes[eid]=item;data['episodes'].append(item)
        data['claims'].append({'id':claim_id,'episode_id':eid,'statement':row['body_he'],
            'qualifications':[],'evidence_ids':evidence_ids,'review_status':p['review_status']})
        for field in ['limit_he']:
            if not p.get(field):continue
            uid=f'research-note:{p["id"]}:{field}';item['uncertainty_ids'].append(uid)
            data['uncertainties'].append({'id':uid,'description':p[field]});he['qualifiers'][p[field]]=p[field]
        graph['assignments'].append({'id':'research-assignment:'+p['id'],'episode_id':eid,
            'topic_ids':[f['value'] for f in facets if f['record_id']==eid and f['kind']=='topic' and f['value'] in topic_ids],
            'review_status':'reused_reviewed_fields'})
        if view['passages']:
            views['record:'+eid]={**view,'episode_id':eid,'kind':'record','review_basis':'saved research admission: '+p['id']}

    def event(record_id):
        row=records[record_id]
        if row['origin']=='baseline_prior':
            p=json.loads(row['payload']);return copy.deepcopy(prior_events[p['view_id'][6:]])
        e=episodes[record_id]
        return {'id':'record-'+e['id'],'source_episode_id':e['id'],'episode_id':e['id'],
            'date':e['date'],'date_kind':e.get('date_role','meeting_date'),
            'record_kind':'reviewed_episode','claim_ids':e['claim_ids'],'evidence_ids':e['evidence_ids'],
            'text':he['records'][e['id']]['summary']}

    case_routes={};research_cases={}
    for case in cases:
        extra=place_research.case_research(case['id'])
        research_cases[case['id']]={**case,**{'question':extra['question'],
            'contexts':case.get('contexts',[])+extra['contexts'],'searches':extra['searches']}}
        for context in research_cases[case['id']]['contexts']:
            context['source_view']=source_view(context['source_refs'],context['body_he'],'context:'+context['id'])
            context['source_view']['source_caption_he']='מקור להקשר · אין לראות ברקע ראיה לפעולה עירונית נוספת'
        branches=case.get('branches') or [{'id':None,'member_ids':case['member_ids']}]
        for branch in branches:
            members=branch['member_ids'];existing=None
            # Reuse an existing history ID only for the exact saved seed set.
            # This preserves bookmarks without inferring a new identity match.
            if not branch['id']:
                existing=next((s for s in original_stories if s['municipality_id']==case['municipality_id']
                    and set(e['source_episode_id'] for e in s['events'])==set(case['seed_ids'])),None)
            sid=existing['id'] if existing else 'research:'+case['id']+(':'+branch['id'] if branch['id'] else '')
            label=(extra['question'] or {}).get('question_he') or (he['stories'][sid]['label'] if existing else case['title_he'])
            if branch['id']:label+=' · '+branch['label_he']
            summary=case['summary_he'] if not branch['id'] else branch['note_he']
            limits=case['limit_he']
            if extra['question']:limits+=' '+extra['question']['unknown_he']
            story={'id':sid,'municipality_id':case['municipality_id'],'topic_ids':[x for x in case['topic_ids'] if x in topic_ids],
                'kind':existing['kind'] if existing else 'research_context','label':label,'description':summary,
                'limitation':limits,'events':[event(eid) for eid in members],'links':[],
                'research_case_id':case['id'],'research_branch_id':branch['id'],
                'display_kind_he':case['connection_label_he'],'catalogue_label_he':'עניין שנחקר',
                'review_status':'reused_saved_research'}
            if existing:
                # Keep reviewed prior-event IDs and historical links when still applicable.
                old_by_source={e['source_episode_id']:e for e in existing['events'] if e['record_kind']!='reported_prior_event'}
                for e in story['events']:
                    if e['record_kind']!='reported_prior_event' and e['source_episode_id'] in old_by_source:e['id']=old_by_source[e['source_episode_id']]['id']
                graph['scenarios']=[story if s['id']==sid else s for s in graph['scenarios']]
            else:graph['scenarios'].append(story)
            story['events'].sort(key=lambda e:(e.get('date') or '',e['id']))
            he['stories'][sid]={'label':label,'description':summary,'limitation':limits}
            case_routes.setdefault(case['id'],{'municipality':case['municipality_id'],'view':'stories','history':sid,'scope':'history:'+sid})

    # The reviewed place profiles reuse the original people/places view.
    for p in place_research.list_places():
        detail=place_research.detail(p['id']);pid='research-place:'+p['id'];ids=[m['id'] for m in detail['mentions']]
        terms=[p[k] for k in ['street_he','house_number','neighborhood_he','block_number','parcel_number'] if p[k]]
        aliases=detail['aliases']+[' '.join(terms)]
        profile={'id':pid,'kind':'place','label':p['name_he'],'label_he':p['name_he'],'municipality_id':p['municipality_id'],
            'description':p['location_limit_he'],'limits':p['location_limit_he'],
            'aliases':aliases,'episode_ids':ids,'occurrences':[],'research_place_id':p['id']}
        he['profiles'][pid]={'label':p['name_he'],'description':p['location_limit_he'],'limits':p['location_limit_he']}
        for m in detail['mentions']:
            role=m['role_he'];he['roles'][role]=role
            profile['occurrences'].append({'episode_id':m['id'],'role':role,'description':episodes[m['id']].get('summary',''),
                'evidence_ids':episodes[m['id']]['evidence_ids'],'source_refs':m['source_refs']})
        data['cross_document_entities']['profiles'].append(profile)

    saved_links={l['id']:l for c in cases for l in c.get('links',[])}
    additions=data.setdefault('additional_connections',{'connections':[]})
    if additions is None:additions={'connections':[]};data['additional_connections']=additions
    for link in links:
        saved=saved_links[link['id']]
        append_connection(additions,episodes,'research-link:'+link['id'],link['from_id'],link['to_id'],
            link['relation'],saved['reason_he'],saved.get('limit_he',''),saved['label_he'])
    for link in place_links:
        append_connection(additions,episodes,'research-place-link:'+link['id'],link['from_record'],link['to_record'],
            link['relation'],link['explanation_he'],link['limit_he'],'קשר מקום שנבדק')
    data['context_research']={'version':2,'cases':research_cases,'case_routes':case_routes,'source_routes':source_routes,
        'sources':sources,'questions':place_research.list_questions(),
        'places':[place_research.detail(p['id']) for p in place_research.list_places()],
        'database_sha256':digest(DB),'legacy_in_timelines':False}
    return correct_source_names(timeline_selection.apply(data))


def append_connection(target,episodes,id,left,right,relation,reason,limits,label):
    if left not in episodes or right not in episodes:return
    if episodes[left]['municipality_id']!=episodes[right]['municipality_id']:raise ValueError('Cross-city research connection')
    target['connections'].append({'id':id,'municipality_id':episodes[left]['municipality_id'],
        'episode_ids':[left,right],'relations':[{'relation':relation,'level':'context','reason':reason,'limits':limits,
        'display_label_he':label}],'research_relation':True,'review_status':'reused_saved_research'})


def digest_text(text):
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()


def page():
    """The CSS and markup are byte-for-byte the reference renderer's output."""
    html=render_rag_dashboard_page(narrative_mode=True,decision_collection=None)
    original=(ASSETS/'rag_dashboard_narratives.js').read_text()
    extension=(ROOT/'web/research_adapter.js').read_text()
    # Content hooks only. Fail explicitly if the owning renderer changes.
    replacements=[
      ("const kind={entity_history:","const kind=story.display_kind_he||{entity_history:"),
      ('badge="סיפור מתמשך";', 'badge=item.catalogue_label_he||"סיפור מתמשך";'),
      ("label:'סיפור מתמשך',rank:0", "label:item.catalogue_label_he||'סיפור מתמשך',rank:0"),
      ("    timeline(story.events,'history');related(ids);", "    appendResearchContext(story.research_case_id);timeline(story.events,'history');related(ids);"),
      ("  function matchingEpisodes(){", "  function localMatchingEpisodes(){"),
      ("    renderContext(rows,sets);", "    renderContext(rows,sets);if(state.q)queueResearchSearch();"),
      ("    const hadSelected=Boolean(state.selected.id)", "    if(state.selected.kind==='record'&&state.selected.id.startsWith('legacy:')){showArchive(state.selected.id);saveState();return;}\n    const hadSelected=Boolean(state.selected.id)"),
      ("  function render(){", "  function render(refresh=false){"),
      ("const hadSelected=Boolean(state.selected.id),rows=", "const hadSelected=Boolean(state.selected.id)&&!refresh,rows="),
      ("if(scope.ids.some(id=>contains.has(id)))out.push(scope);", "if(scope.ids.some(id=>contains.has(id))||(item.research_case_id&&item.research_case_id===itemFor(state.selected.kind,state.selected.id)?.research_case_id))out.push(scope);"),
      ("  function openSource(e,event){", "  function openSource(e,event){\n    $('narrative-full-page').hidden=false;\n    if(e.source_refs?.some(r=>!r.page)){openResearchWeb(e.subject,e.summary,e.source_refs);return;}"),
      ("el('p',`${e.municipality} · ${formatDate(e.date)} · פרוטוקול הרשות`,'nMuted'),el('h3'", "el('p',view.source_caption_he||`${e.municipality} · ${formatDate(e.date)} · פרוטוקול הרשות`,'nMuted'),el('h3'"),
      ("const original=el('a','פתיחת הפרוטוקול המקורי','nSourceButton');", "const original=el('a',view.source_caption_he?'פתיחת המסמך המקורי':'פתיחת הפרוטוקול המקורי','nSourceButton');"),
      ("    related(s.ids);setPanel", "    appendResearchContext(s.item.research_case_id);related(s.ids);setPanel"),
      ("    return box;", "    if(!prior&&e.reason_he)box.append(el('p','הנימוק המתועד: '+e.reason_he,'nMuted'));return box;"),
      ("date_kind:'meeting_date',record_kind", "date_kind:e.date_role||'meeting_date',record_kind"),
      ("if(!rs.length)continue;", "if(!rs.length&&!m.archive_count)continue;"),
      ("`${rs.length} רישומים · ${new Set(rs.map(e=>e.document_id)).size} מסמכים`", "rs.length?`${rs.length} רישומים · ${new Set(rs.map(e=>e.document_id)).size} מסמכים`:`${m.archive_count} קטעי ארכיון שטרם נבדקו`"),
      ("renderSearchResults(data.episodes.filter(e=>words.every(word=>projection.get(e.id).includes(word))));", "renderSearchResults(matchingGlobalEpisodes(words));queueResearchSearch();")]
    adapted=original
    for old,new in replacements:
        if adapted.count(old)!=1:raise ValueError('Reference UI hook changed: '+old[:70])
        adapted=adapted.replace(old,new)
    # Municipality availability is data coverage, not a visual-design change.
    adapted=adapted.replace('m=>data.episodes.some(e=>e.municipality_id===m.id)',
                            'm=>m.archive_count||data.episodes.some(e=>e.municipality_id===m.id)')
    adapted=adapted.replace('  const params=new URLSearchParams(location.search);',
                           extension+'\n  const params=new URLSearchParams(location.search);')
    # One SQL-backed API load; saved research never triggers live search or AI.
    boot="""(async()=>{try{const response=await fetch('/api/presentation');if(!response.ok)throw Error('collection');document.getElementById('decision-collection').textContent=JSON.stringify(await response.json());\n"""+adapted+"""\n}catch(error){const root=document.getElementById('narrative-intro');root.replaceChildren();const p=document.createElement('p');p.className='nNotice';p.textContent='האוסף לא נטען. אפשר לנסות שוב.';const b=document.createElement('button');b.className='headerButton';b.textContent='ניסיון נוסף';b.onclick=()=>location.reload();root.append(p,b);document.getElementById('rag-dashboard').dataset.loaded='unavailable';}})();"""
    return html.replace('<script>'+original+'</script>','<script>'+boot+'</script>')


def compatible_query(query):
    """Keep earlier research bookmarks usable with the reference URL contract."""
    if not any(k in query for k in ['case','city','item','place']):return None
    data=collection();params=dict(data['context_research']['case_routes'].get(query.get('case'),{}))
    if query.get('city'):params['municipality']=query['city']
    if query.get('place'):
        params.update(view='profiles',profile='research-place:'+query['place']);params.pop('history',None);params.pop('scope',None)
    if query.get('item'):
        params.update(view='records',record=query['item']);params.pop('history',None);params.pop('scope',None)
    return '/ask?'+urlencode(params)
