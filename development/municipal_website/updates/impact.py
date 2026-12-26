"""Trace stored identities only. No similarity or inferred subject edges."""
from collections import defaultdict
from urllib.parse import urlsplit
from inputs import PACKAGE, ro
import json


def comparison_links(graph,aliases,book):
    # Trace potential impact in both editions without changing counts of
    # direct research citations or inferring a sequence from a shared source.
    steps=book.get('steps',{})
    for record,step in steps.items():
        if doc:=aliases.get(step['sha']):
            graph[doc]['comparison step'].add(record)
    for record,sha in book.get('conflicts',{}).items():
        if doc:=aliases.get(sha):
            graph[doc]['conflict warning'].add(record)
    for key,group in book.get('groups',{}).items():
        for _,sha,*pages in group['sources']:
            if doc:=aliases.get(sha):
                graph[doc]['comparison'].add(key)
        for chain in group['chains']:
            for record in book['chains'].get(chain,{}).get('members',[]):
                for sha in (steps.get(record,{}).get('sha'),book['conflicts'].get(record)):
                    if doc:=aliases.get(sha):
                        graph[doc]['decision chain'].add(chain)
                        graph[doc]['comparison'].add(key)


def relationships(base):
    graph = defaultdict(lambda: defaultdict(set))
    names = {}
    citations = base['manifest']['citations']
    aliases = {h:doc for doc,h in citations.items()}
    aliases.update({h:v['document_id'] for h,v in base['versions'].items()})
    for doc in citations:
        graph[doc]['catalogue'].add(doc)
    with ro(PACKAGE/'site/resident/research.sqlite3') as db:
        for kind,key,title,raw in db.execute('select kind,id,title,details from items'):
            data = json.loads(raw)
            if kind=='source':
                graph[data['doc']]['passage'].add(key)
                continue
            names[kind,key] = title
            for doc,_ in data['links']:
                graph[doc][kind].add(key)
    with ro(PACKAGE/'site/resident/reviewed-search.sqlite3') as db:
        for key,doc in db.execute('select id,doc from decisions'):
            graph[doc]['reviewed search'].add(key)
        for key,doc in db.execute('select query,doc from pointers'):
            graph[doc]['search pointer'].add(key)
    t,g,p = base['timeline'],base['geography'],base['presentation']
    def source(value):
        if not isinstance(value,str):
            return None
        if value in aliases:
            return aliases[value]
        path = urlsplit(value).path
        key = path.rsplit('/',1)[-1]
        return key if key in citations else None

    for record,card in p['resident_decision_context'].items():
        for context in card.get('context_documents',[]):
            for ref in context.get('references',[]):
                if doc:=source(ref.get('href')):
                    graph[doc]['decision context'].add(record)
    for slot,row in g['sources'].items():
        if doc:=source(row.get('sha') or row.get('sha256')):
            graph[doc]['map source'].add(slot)
    places = g['decision_places']['records']
    for decision, entries in places.items():
        for entry in entries:
            if doc:=source(entry.get('sha')):
                graph[doc]['map object'].add(entry['object'])
                graph[doc]['map decision'].add(decision)
    for item in g.get('features',{}).values():
        if doc:=source(item.get('source_sha')):
            graph[doc]['map feature'].add(item['id'])
    for q in t['questions']:
        # Questions may be unassigned. Include raw references even if the index withheld routing.
        names['question',q['id']] = q['title']
        for part in q['parts']:
            for ref in part.get('sources',[])+part.get('map_sources',[]):
                if isinstance(ref,dict) and (doc:=source(ref.get('sha') or ref.get('sha256') or ref.get('href'))):
                    graph[doc]['answer source'].add(q['id'])
    for edges in graph.values():
        records = edges.get('decision',set()) | edges.get('decision context',set()) | edges.get('map decision',set())
        if not records and not edges.get('event') and not edges.get('issue') and not edges.get('question'):
            continue
        for event in t['events'].values():
            if event['record'] in records and event['id'] not in edges['event']:
                edges['related event'].add(event['id'])
            if event['id'] in edges['event'] or event['record'] in records:
                edges['issue'].add(event['issue'])
        for decision in records:
            for entry in places.get(decision,[]):
                edges['map object'].add(entry['object'])
            for site in g['local_map']['record_sites'].get(decision,[]):
                edges['map site'].add(site)
            for layer in g['local_map']['decisions'].get(decision,{}).get('layers',[]):
                edges['map layer'].add(layer)
        for q in t['questions']:
            refs = set(q['citations'])
            for part in q['parts']:
                refs.update(part.get('refs',[]))
            if q['id'] in edges['question']:
                if not q.get('issue'):
                    edges['unassigned question'].add(q['id'])
            elif (refs & (edges['event'] | edges['related event']) or records.intersection(q.get('records') or [])
                  or q.get('issue') and q['issue'] in edges['issue']):
                edges['related question'].add(q['id'])
        for q in t['menu_questions']:
            if records.intersection(q.get('records') or []):
                edges['menu'].add(q['kind']+'/'+q['id'])
        for story in p['topic_graph']['scenarios']:
            if any(e.get('episode_id') in records for e in story['events']):
                edges['story'].add(story['id'])
    for book in base.get('comparison_dependencies',()):
        comparison_links(graph,aliases,book)
    return graph, names, aliases


def display(edges,names):
    return {kind:[dict(id=k,title=names.get((kind.removeprefix('related '),k),''))
                  for k in sorted(keys-{None})] for kind,keys in edges.items() if keys-{None}}
