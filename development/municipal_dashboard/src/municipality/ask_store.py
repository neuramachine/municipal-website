"""Small SQLite store for /ask; JSON is the interchange format, not a DB shortcut.

Imports are explicit and atomic. Serving opens the separate database read-only.
The original Municipality application database is never opened or migrated here.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

ARTIFACTS = (
    'exports/municipal-decisions.json', 'data/DECISION_CONNECTIONS.json',
    'data/CROSS_DOCUMENT_ENTITIES.json', 'hebrew_ui/PRESENTATION.json',
    'hebrew_ui/FINAL_VALIDATION.json', 'data/ADDITIONAL_CONNECTIONS.json',
    'data/ADDITIONAL_CONNECTIONS_REVIEW.json', 'data/SOURCE_HIGHLIGHTS.json',
    'data/SOURCE_HIGHLIGHTS_REVIEW.json',
    'data/ITEM_SOURCE_PASSAGES.json', 'data/ITEM_SOURCE_PASSAGES_REVIEW.json',
)

def default_database() -> Path:
    return Path(os.environ.get('MUNICIPAL_ASK_DB', Path(__file__).resolve().parents[2] / 'data/ask/ask.sqlite3')).expanduser().resolve()

def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def connect_readonly(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    con.execute('PRAGMA foreign_keys=ON')
    con.execute('PRAGMA query_only=ON')
    return con

def read_collection(path: Path | None = None) -> dict:
    with closing(connect_readonly(path or default_database())) as con:
        if con.execute('PRAGMA user_version').fetchone()[0] not in (1, 2):
            raise ValueError('Unsupported /ask database schema.')
        meta = {key: json.loads(value) for key, value in con.execute('SELECT key,value_json FROM metadata')}
        data = meta['root']
        def rows(table, order='position', where='', args=()):
            return [json.loads(r[0]) for r in con.execute(f'SELECT payload FROM {table} {where} ORDER BY {order}', args)]
        for key, table, order in [('municipalities','municipalities','position'),('meetings','meetings','position'),('episodes','items','source_order'),('claims','claims','position'),('evidence','evidence','position'),('uncertainties','uncertainties','position')]:
            data[key] = rows(table, order)
        graph = meta['topic_graph']
        graph.update(nodes=rows('topics'), assignments=rows('topic_assignments'), scenarios=rows('chronicles'))
        for story in graph['scenarios']:
            story['events'] = rows('chronicle_events', where='WHERE chronicle_id=?', args=(story['id'],))
        data['topic_graph'] = graph
        for key, kind in [('decision_connections','decision'),('additional_connections','additional'),('cross_document_entities','entity')]:
            value = meta[key]
            if value is not None:
                value['connections'] = rows('connections', where='WHERE kind=?', args=(kind,))
                for link in value['connections']:
                    if kind != 'entity':
                        link['relations'] = rows('connection_relations', where='WHERE connection_kind=? AND connection_id=?', args=(kind,link['id']))
                if key == 'decision_connections':value['groups'] = rows('connection_groups')
                elif key == 'additional_connections':value['groups'] = []
                else:
                    value['profiles'] = rows('entities')
                    for profile in value['profiles']:
                        profile['occurrences'] = rows('entity_occurrences', where='WHERE entity_id=?', args=(profile['id'],))
            data[key] = value
        he = meta['hebrew_presentation']
        for section, key, payload in con.execute('SELECT section,record_key,payload FROM hebrew_copy'):
            he.setdefault(section,{})[key] = json.loads(payload)
        data['hebrew_presentation'] = he
        if 'source_highlights' in meta:
            highlights=meta['source_highlights']
            highlights['items']={}
            for eid,page,payload in con.execute('SELECT evidence_id,page,regions_json FROM evidence_regions ORDER BY evidence_id,page'):
                highlights['items'].setdefault(eid,{})[str(page)]=json.loads(payload)
            data['source_highlights']=highlights
        if 'item_source_passages' in meta:
            passages=meta['item_source_passages'];passages['views']={}
            for view in rows('item_source_views'):
                view['passages']=rows('item_source_passages',where='WHERE view_id=?',args=(view['id'],))
                passages['views'][view['id']]=view
            data['item_source_passages']=passages
        # Detect changed row content rather than silently serving a modified
        # semantic judgment without its original import and review binding.
        if digest(data) != meta['collection_digest']:
            raise ValueError('The /ask database no longer matches its reviewed import.')
        return data

def create_database(data: dict, artifacts: dict[str,str], destination: Path) -> dict:
    destination=destination.resolve();destination.parent.mkdir(parents=True,exist_ok=True)
    handle,tmp=tempfile.mkstemp(prefix='ask-import-',suffix='.sqlite3',dir=destination.parent)
    os.close(handle);temporary=Path(tmp)
    con=None
    try:
        con=sqlite3.connect(temporary)
        con.executescript(Path(__file__).with_name('ask_schema.sql').read_text())
        def insert(table, **values):
            columns=','.join(values)
            con.execute(f"INSERT INTO {table} ({columns}) VALUES ({','.join('?' for _ in values)})", tuple(values.values()))
        def meta(key,value):insert('metadata',key=key,value_json=encode(value))
        def skeleton(value,*keys):return {k:v for k,v in value.items() if k not in keys}
        with con:
            he=data['hebrew_presentation'];graph=data['topic_graph']
            root_keys=('municipalities','meetings','episodes','claims','evidence','uncertainties','topic_graph','decision_connections','additional_connections','cross_document_entities','hebrew_presentation','source_highlights','item_source_passages')
            meta('root',skeleton(data,*root_keys));meta('collection_digest',digest(data))
            meta('topic_graph',skeleton(graph,'nodes','assignments','scenarios'))
            for path,content in artifacts.items():
                insert('source_artifacts',path=path,content=content,sha256=hashlib.sha256(content.encode()).hexdigest())
            he_meta={}
            for section,value in he.items():
                if isinstance(value,dict):
                    he_meta[section]={}
                    for key,copy in value.items():insert('hebrew_copy',section=section,record_key=key,payload=encode(copy))
                else:he_meta[section]=value
            meta('hebrew_presentation',he_meta)
            for pos,row in enumerate(data['municipalities']):insert('municipalities',id=row['id'],name_he=he['municipalities'].get(row['id']),position=pos,payload=encode(row))
            city_by_doc={e['document_id']:e['municipality_id'] for e in data['episodes']}
            documents={e['document_id']:e for e in data['evidence']}
            for id,row in documents.items():insert('documents',id=id,municipality_id=city_by_doc[id],original_path=row['original_path'],sha256=row['document_sha256'])
            for pos,row in enumerate(data['meetings']):insert('meetings',id=row['id'],municipality_id=row['municipality_id'],date=row['date'],position=pos,payload=encode(row))
            corrections=data.get('item_source_passages',{}).get('presentation_corrections',{})
            for pos,row in enumerate(data['episodes']):
                # Queryable Hebrew copy follows the final adjudication. The
                # original payload and Hebrew audit remain intact for provenance.
                summary=corrections.get('record:'+row['id'],{}).get('final_text_he',he['records'][row['id']]['summary'])
                insert('items',id=row['id'],municipality_id=row['municipality_id'],document_id=row['document_id'],meeting_id=row['meeting_id'],date=row['date'],title_he=he['records'][row['id']]['subject'],summary_he=summary,status=row['procedural_status'],source_order=pos,payload=encode(row))
            for pos,row in enumerate(data['claims']):insert('claims',id=row['id'],item_id=row['episode_id'],position=pos,payload=encode(row))
            for pos,row in enumerate(data['evidence']):
                insert('evidence',id=row['id'],document_id=row['document_id'],quote_he=row['hebrew_text'],primary_page=row['primary_page'],position=pos,payload=encode(row))
                for page in row['page_locators']:insert('evidence_pages',evidence_id=row['id'],page=page['page'],image_path=page['image_path'],sha256=page['image_sha256'],locator_json=encode(page))
            for table,records,column in [('item_evidence',data['episodes'],'item_id'),('claim_evidence',data['claims'],'claim_id')]:
                for row in records:
                    for eid in row['evidence_ids']:insert(table,**{column:row['id'],'evidence_id':eid})
            for pos,row in enumerate(graph['nodes']):insert('topics',id=row['id'],parent_id=row['parent_id'],municipality_id=row.get('municipality_id'),label_he=row['label_he'],position=pos,payload=encode(row))
            for pos,row in enumerate(graph['assignments']):
                insert('topic_assignments',id=row['id'],item_id=row['episode_id'],position=pos,payload=encode(row))
                for tid in row['topic_ids']:insert('item_topics',item_id=row['episode_id'],topic_id=tid)
            for pos,row in enumerate(data['uncertainties']):insert('uncertainties',id=row['id'],item_id=row['episode_id'],position=pos,payload=encode(row))
            for pos,row in enumerate(graph['scenarios']):
                insert('chronicles',id=row['id'],municipality_id=row['municipality_id'],title_he=he['stories'][row['id']]['label'],position=pos,payload=encode(skeleton(row,'events')))
                for n,event in enumerate(row['events']):insert('chronicle_events',chronicle_id=row['id'],event_id=event['id'],item_id=event['source_episode_id'],municipality_id=row['municipality_id'],date=event['date'],record_kind=event['record_kind'],position=n,payload=encode(event))
            entities=data.get('cross_document_entities')
            for pos,row in enumerate((entities or {}).get('profiles',[])):
                name=he['profiles'][row['id']].get('label') or row['label_he']
                insert('entities',id=row['id'],municipality_id=row['municipality_id'],kind=row['kind'],name_he=name,position=pos,payload=encode(skeleton(row,'occurrences')))
                for n,occ in enumerate(row['occurrences']):insert('entity_occurrences',entity_id=row['id'],item_id=occ['episode_id'],municipality_id=row['municipality_id'],role_he=he['roles'][occ['role']],position=n,payload=encode(occ))
            for key,kind in [('decision_connections','decision'),('additional_connections','additional'),('cross_document_entities','entity')]:
                value=data.get(key);meta(key,skeleton(value,'connections','profiles',*(['groups'] if kind=='decision' else [])) if value is not None else None)
                for pos,row in enumerate((value or {}).get('connections',[])):
                    insert('connections',kind=kind,id=row['id'],municipality_id=row['municipality_id'],left_item_id=row['episode_ids'][0],right_item_id=row['episode_ids'][1],position=pos,payload=encode(skeleton(row,'relations') if kind!='entity' else row))
                    for n,relation in enumerate(row.get('relations',[])):
                        copy=he['relations'][encode([relation['reason'],relation['limits']])] if kind=='decision' else relation
                        insert('connection_relations',connection_kind=kind,connection_id=row['id'],position=n,relation=relation['relation'],level=relation['level'],reason_he=copy['reason'],limits_he=copy['limits'],payload=encode(relation))
                    for eid in row['evidence_ids']:insert('connection_evidence',connection_kind=kind,connection_id=row['id'],evidence_id=eid)
                    for eid in row.get('anchor_ids',[]):insert('connection_entities',connection_kind=kind,connection_id=row['id'],entity_id=eid)
            for pos,row in enumerate((data.get('decision_connections') or {}).get('groups',[])):
                insert('connection_groups',id=row['id'],municipality_id=row['municipality_id'],position=pos,payload=encode(row))
                for eid in row['episode_ids']:insert('group_items',group_id=row['id'],item_id=eid)
            if data.get('source_highlights'):
                meta('source_highlights',skeleton(data['source_highlights'],'items'))
                for eid,pages in data['source_highlights']['items'].items():
                    for page,regions in pages.items():insert('evidence_regions',evidence_id=eid,page=int(page),regions_json=encode(regions))
            if data.get('item_source_passages'):
                meta('item_source_passages',skeleton(data['item_source_passages'],'views'))
                documents_by_item={e['id']:e['document_id'] for e in data['episodes']}
                for pos,view in enumerate(data['item_source_passages']['views'].values()):
                    doc=documents_by_item[view['episode_id']]
                    insert('item_source_views',id=view['id'],item_id=view['episode_id'],document_id=doc,kind=view['kind'],text_he=view['text_he'],position=pos,payload=encode(skeleton(view,'passages')))
                    for n,part in enumerate(view['passages']):
                        insert('item_source_passages',view_id=view['id'],position=n,document_id=doc,evidence_id=part['evidence_id'],page=part['page'],quote_he=part['quote_he'],regions_json=encode(part['regions']),payload=encode(part))
            con.execute('PRAGMA user_version=2')
            if con.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('Broken /ask relationships.')
        counts={row[0]:con.execute(f'SELECT count(*) FROM {row[0]}').fetchone()[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if con.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Database integrity failed.')
        con.close()
        if read_collection(temporary)!=data:raise ValueError('Database import changed the reviewed JSON.')
        os.replace(temporary,destination)
        return {'status':'passed','database':str(destination),'tables':counts,'collection_digest':digest(data),'round_trip_equal':True,'foreign_key_check':'passed','integrity_check':'ok'}
    finally:
        if con is not None:con.close()
        temporary.unlink(missing_ok=True)

def export_json(database: Path, destination: Path) -> None:
    with closing(connect_readonly(database)) as con:
        artifacts={key:content for key,content in con.execute('SELECT path,content FROM source_artifacts ORDER BY path')}
    bundle={'format':'municipal-ask-1','collection':read_collection(database),'source_artifacts':artifacts}
    destination.write_text(json.dumps(bundle,ensure_ascii=False,indent=2)+'\n')

def import_json(source: Path, destination: Path) -> dict:
    from .rag_dashboard_narratives import load_reviewed_json_collection
    bundle=json.loads(source.read_text())
    if bundle.get('format')!='municipal-ask-1':raise ValueError('Unsupported /ask JSON interchange format.')
    artifacts=bundle['source_artifacts']
    if set(artifacts)-set(ARTIFACTS):raise ValueError('Unexpected source artifact in import.')
    # Replay the existing source-review admission gates; arbitrary JSON cannot
    # gain source-reviewed status merely by setting a field to "reviewed".
    with tempfile.TemporaryDirectory(prefix='ask-json-') as tmp:
        for relative,content in artifacts.items():
            target=Path(tmp)/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(content)
        reviewed=load_reviewed_json_collection(Path(tmp))
    if reviewed!=bundle['collection']:raise ValueError('JSON differs from its source-reviewed artifacts.')
    return create_database(reviewed,artifacts,destination)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    for action in ['import-reviewed','import-json','export-json']:
        p=sub.add_parser(action);p.add_argument('--database',type=Path,default=default_database())
        p.add_argument('--source' if action.startswith('import') else '--output',type=Path,required=True)
    args=parser.parse_args()
    if args.action=='import-reviewed':
        from .rag_dashboard_narratives import load_reviewed_json_collection
        artifacts={name:(args.source/name).read_text() for name in ARTIFACTS if (args.source/name).exists()}
        print(json.dumps(create_database(load_reviewed_json_collection(args.source),artifacts,args.database),ensure_ascii=False))
    elif args.action=='import-json':print(json.dumps(import_json(args.source,args.database)))
    else:export_json(args.database,args.output);print(str(args.output))

if __name__=='__main__':main()
