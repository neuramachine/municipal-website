"""Rebuild the separate city progress database from reconciled original-source readings."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

HERE = Path(__file__).resolve().parent

def published_decision_types(db):
    """Return procedural types only while the reviewed item, event kind and original match."""
    if 'stage_kind' not in {r[1] for r in db.execute('PRAGMA table_info(protocol_decision_types)')}:
        return {}
    return {rid: {'code': code, 'label_he': he} for rid,code,he in db.execute("""
        SELECT t.record_id,t.code,c.label_he FROM protocol_decision_types t
        JOIN decision_type_catalog c ON c.code=t.code JOIN records r ON r.id=t.record_id
        JOIN published_preview_decisions d ON d.id=r.id
        JOIN milestones m ON m.id=r.milestone AND m.record=r.id AND m.kind=t.stage_kind
          AND m.sha=t.source_sha AND json(m.pages)=json(t.pages)
    """)}


def published_decision_subjects(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='protocol_decision_subjects'").fetchone():
        return {}
    return {rid: {'code': code, 'label_he': he} for rid,code,he in db.execute("""
        SELECT t.record_id,t.code,c.label_he FROM protocol_decision_subjects t
        JOIN decision_subject_catalog c ON c.code=t.code JOIN records r ON r.id=t.record_id AND r.is_decision=1
        JOIN milestones m ON m.id=r.milestone AND m.record=r.id AND m.kind='vote'
          AND m.sha=t.source_sha AND json(m.pages)=json(t.pages)
    """)}


CITIES = dict(jerusalem='ירושלים', **{'tel-aviv':'תל אביב–יפו', 'raanana':'רעננה',
    'ramat-hasharon':'רמת השרון', 'pardes-hanna-karkur':'פרדס חנה–כרכור', 'harish':'חריש',
    'rahat':'רהט', 'ramat-gan':'רמת גן', 'ar-ara':'עארה–ערערה', 'gan-yavne':'גן יבנה'})
STATES = dict(publication='פורסם רשמית', planning='בהליך תכנון', disposition='התקבלה החלטה',
    rule='הסדרה ותעריפים', budget='תקציב או מימון', award='נבחר זוכה', agreement='אישור התקשרות',
    deferred='הדיון נדחה', tender='פורסם מכרז', request='בקשה לגורם חיצוני', appeal='הוגש ערר לפי דיווח')
ROLES = dict(vote='החלטה בפרוטוקול', procedure='הליך מתועד בפרוטוקול', report='דיווח',
    comparison='הקשר משווה', register='מרשם התכנון', document='מסמך נלווה', tender='מסמכי מכרז',
    notice='הודעת המפעיל', order='צו רשמי', award='טבלת זוכים', deferred='דיון שנדחה')
RELATIONS = dict(history='שלב באותו עניין', comparison='השוואה מוגבלת', background='רקע לבירור',
    ratification='אישור פרוטוקול קודם', same_sitting='תיעוד נוסף של אותה ישיבה', dependency='תלות בין נושאים')

def read(name):
    return json.loads((HERE/name).read_bytes())

def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

def digest(path):
    with path.open('rb') as stream:
        value=hashlib.sha256()
        for chunk in iter(lambda:stream.read(1 << 20),b''):
            value.update(chunk)
        return value.hexdigest()

def date_label(value):
    if not value:
        return 'תאריך לא צוין במקור'
    if value.endswith('-H2'):
        return 'המחצית השנייה של ' + value[:4]
    parts = value.split('-')
    return '.'.join(reversed(parts))

def add(db, table, **fields):
    cols = ','.join(fields)
    placeholders = ','.join('?' for _ in fields)
    db.execute(f'INSERT INTO {table} ({cols}) VALUES ({placeholders})',tuple(fields.values()))

def node(db, key, city, type_, label):
    db.execute('INSERT OR IGNORE INTO nodes VALUES (?,?,?,?)', (key,city,type_,label))

def edge(db, issue, a, b, role, explanation):
    db.execute('INSERT OR IGNORE INTO edges VALUES(?,?,?,?,?)',(issue,a,b,role,explanation))

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE cities (id TEXT PRIMARY KEY, label TEXT NOT NULL);
CREATE TABLE issues (id TEXT PRIMARY KEY,city TEXT NOT NULL REFERENCES cities,title TEXT NOT NULL,seed TEXT NOT NULL,
 latest TEXT NOT NULL,status TEXT NOT NULL,place TEXT NOT NULL,affected TEXT NOT NULL,gap TEXT NOT NULL,why TEXT NOT NULL);
CREATE TABLE sources (sha TEXT PRIMARY KEY,path TEXT NOT NULL,format TEXT NOT NULL,original_url TEXT NOT NULL,viewer_url TEXT NOT NULL);
CREATE TABLE milestones (id TEXT PRIMARY KEY,issue TEXT NOT NULL REFERENCES issues,seq INTEGER NOT NULL,record TEXT,
 kind TEXT NOT NULL,heading TEXT NOT NULL,body TEXT NOT NULL,observed TEXT NOT NULL,display_date TEXT NOT NULL,date_role TEXT NOT NULL,
 sha TEXT NOT NULL REFERENCES sources,pages TEXT NOT NULL,source_title TEXT NOT NULL,issuer TEXT NOT NULL,origin TEXT NOT NULL,selector TEXT NOT NULL,
 UNIQUE(issue,seq), UNIQUE(issue,sha,selector));
CREATE TABLE records (id TEXT PRIMARY KEY,issue TEXT NOT NULL REFERENCES issues,milestone TEXT NOT NULL REFERENCES milestones,
  original_live INTEGER NOT NULL,is_decision INTEGER NOT NULL,role TEXT NOT NULL);
CREATE TABLE links (issue TEXT NOT NULL REFERENCES issues,src TEXT NOT NULL REFERENCES milestones,
 dst TEXT NOT NULL REFERENCES milestones,rank INTEGER NOT NULL CHECK(rank BETWEEN 1 AND 9),relation TEXT NOT NULL,reason TEXT NOT NULL,
 PRIMARY KEY(src,dst),UNIQUE(src,rank),CHECK(src<>dst));
CREATE TABLE questions (id TEXT PRIMARY KEY,city TEXT NOT NULL REFERENCES cities,issue TEXT REFERENCES issues,category TEXT NOT NULL,
 title TEXT NOT NULL,answer TEXT NOT NULL,parts TEXT NOT NULL,records TEXT NOT NULL,citations TEXT NOT NULL);
CREATE TABLE nodes (id TEXT PRIMARY KEY,city TEXT NOT NULL REFERENCES cities,kind TEXT NOT NULL,label TEXT NOT NULL);
CREATE TABLE edges (issue TEXT NOT NULL REFERENCES issues,a TEXT NOT NULL REFERENCES nodes,b TEXT NOT NULL REFERENCES nodes,
 role TEXT NOT NULL,explanation TEXT NOT NULL, PRIMARY KEY(issue,a,b,role), CHECK(a<>b));
CREATE TABLE web_checks (issue TEXT NOT NULL REFERENCES issues,sha TEXT NOT NULL REFERENCES sources,body_json TEXT NOT NULL,PRIMARY KEY(issue,sha));
CREATE TABLE research_results (name TEXT PRIMARY KEY,sha256 TEXT NOT NULL,payload_json TEXT NOT NULL);
CREATE INDEX milestone_issue ON milestones(issue,seq);
CREATE INDEX links_source ON links(src,rank);
CREATE INDEX questions_city ON questions(city,issue);
CREATE INDEX edges_issue ON edges(issue);
"""

def build(destination):
    cohort = read('cohort.json')
    baseline = read('baseline.json')
    validation = read('validation.json')
    priorities = read('priorities.json')
    issues = validation['histories']
    frozen = {r['id']:r for r in cohort['issues']}
    if set(issues) != set(frozen) or set(priorities) != set(frozen):
        raise ValueError('Reviewed histories and frozen cohort differ')
    destination = Path(destination).resolve()
    if destination.parent != HERE or destination.suffix != '.sqlite3':
        raise ValueError('Write the staged database beside this builder')
    fd, temp = tempfile.mkstemp(prefix='.building-',dir=HERE)
    os.close(fd)
    try:
        with sqlite3.connect(temp) as db:
            db.executescript(SCHEMA)
            for slug,label in CITIES.items():
                add(db,'cities',id='municipality-'+slug,label=label)
            visited = set()
            for iid,h in issues.items():
                order=priorities[iid]
                es=h['events']
                if set(order['rank'])!=set(range(1,len(es)+1)) or len(order['rank'])!=len(es):
                    raise ValueError('Invalid priority list for '+iid)
                city=frozen[iid]['city']
                seed=frozen[iid]['seed']
                latest=es[order['latest']-1]['id']
                add(db,'issues',id=iid,city=city,title=h['title_he'],seed=seed,latest=latest,
                    status=STATES[order['status']],place=order['place_he'],affected=h['affected_he'],
                    gap=h['next_evidence_he'],why=order['relation_he'])
                node(db,'issue:'+iid,city,'issue',h['title_he'])
                for event in es:
                    sid=event['id']
                    if validation['items'][sid]['result'] not in ('confirmed','corrected'):
                        raise ValueError('Unreviewed event '+sid)
                    s=event['source']
                    path=Path(s['path'])
                    if s['sha256'] not in visited:
                        if digest(path)!=s['sha256']:
                            raise ValueError('Original source changed: '+sid)
                        viewer=''
                        if event['kind']=='register' and s['format']=='json':
                            viewer=json.loads(path.read_bytes())['features'][0]['attributes'].get('pl_url','')
                        add(db,'sources',sha=s['sha256'],path=str(path),format=s['format'],original_url=s['url'],viewer_url=viewer)
                        visited.add(s['sha256'])
                    rid=event['record']
                    if rid and rid.startswith('progress-') and (event['kind']!='vote' or not event['protocol_decision'] or s['format']!='pdf'):
                        raise ValueError('New decision requires a reviewed original protocol resolution: '+sid)
                    add(db,'milestones',id=sid,issue=iid,seq=int(sid.split('#')[-1]),record=rid,kind=event['kind'],
                        heading=event['heading_he'],body=event['text_he'],observed=event['date'],display_date=date_label(event['date']),
                        date_role=event['date_role_he'],sha=s['sha256'],pages=encode(s['pages']),source_title=s['document_label'],issuer=event['issuer_he'],
                        origin=event['origin_he'],selector=event['item_locator'] or sid)
                    if rid:
                        add(db,'records',id=rid,issue=iid,milestone=sid,original_live=int(not rid.startswith('progress-')),
                            is_decision=int(event['protocol_decision']),role=ROLES[event['kind']])
                    node(db,sid,city,'record' if rid else 'evidence',event['heading_he'])
                    node(db,'doc:'+s['sha256'],city,'document','מסמך המקור · '+event['issuer_he'])
                    edge(db,iid,'issue:'+iid,sid,ROLES[event['kind']],event['text_he'])
                    edge(db,iid,sid,'doc:'+s['sha256'],'אסמכתה',event['origin_he'])
                # Only named places connect issues. A citywide location is not evidence of a common project.
                if not order['place_he'].startswith('כלל '):
                    pk='place:'+city+':'+order['place_he']
                    node(db,pk,city,'place',order['place_he'])
                    edge(db,iid,'issue:'+iid,pk,'מקום הנזכר במקורות',order['relation_he'])
            for iid,h in issues.items():
                policy=priorities[iid]
                es=h['events']
                city=frozen[iid]['city']
                seed=frozen[iid]['seed']
                current=es[policy['latest']-1]
                dependency=policy.get('dependency')
                for src in es:
                    candidates=[]
                    for n in policy['rank']:
                        dst=es[n-1]
                        if dst==src:
                            continue
                        role=policy.get('special',{}).get(str(n),'history')
                        source_index=src['id'].split('#')[-1]
                        source_role=policy.get('special',{}).get(source_index)
                        if source_role in ('background','comparison'):
                            role=source_role
                        if role=='same_sitting' and src['date']!=dst['date']:
                            role='history'
                        if source_role=='same_sitting' and src['date']==dst['date'] and dst['record']:
                            role='same_sitting'
                        candidates.append((dst,role,policy['relation_he']))
                    if dependency and (src['record']==seed or src==es[dependency['via_event']-1]):
                        dst=issues[dependency['issue']]['events'][dependency['event']-1]
                        # Direct later developments first; a documented prerequisite precedes general background.
                        candidates.insert(min(len(candidates),2),(dst,'dependency',dependency['basis_he']))
                    for rank,(dst,role,why) in enumerate(candidates[:9],1):
                        add(db,'links',issue=iid,src=src['id'],dst=dst['id'],rank=rank,relation=role,reason=why)
                        if role=='dependency' and src!=es[dependency['via_event']-1]:
                            continue
                        if role=='dependency' or int(src['id'].split('#')[-1])<int(dst['id'].split('#')[-1]):
                            edge(db,iid,src['id'],dst['id'],RELATIONS[role],why)
                if dependency:
                    edge(db,iid,'issue:'+iid,'issue:'+dependency['issue'],RELATIONS['dependency'],dependency['basis_he'])
                result=f"{date_label(current['date'])} · {current['date_role_he']} — {current['text_he']}"
                earlier=[es[n-1]['text_he'] for n in policy['rank'] if es[n-1]['id']!=current['id']]
                if earlier: result+='\n\n'+earlier[0]
                ordered_ids=list(dict.fromkeys([seed]+[es[n-1]['record'] for n in policy['rank'] if es[n-1]['record'] and es[n-1]['protocol_decision']]))
                if dependency:
                    dep_id=issues[dependency['issue']]['events'][dependency['event']-1]['record']
                    if dep_id and dep_id not in ordered_ids: ordered_ids.append(dep_id)
                citations=[current['id']]+[es[n-1]['id'] for n in policy['rank'] if es[n-1]!=current]
                qrows=[('main','resident',h['question_he'],result+'\n\nמה עוד דרוש לבירור? '+h['next_evidence_he']),
                       ('people','guidance','מי מושפע ומה עדיין צריך לברר בנושא '+h['title_he']+'?',h['affected_he']+'\n\n'+result+'\n\nמה עוד דרוש לבירור? '+h['next_evidence_he'])]
                if len(es)>1:
                    qrows.append(('connection','guidance','איך המסמכים על '+h['title_he']+' מתחברים זה לזה?',policy['relation_he']+'\n\n'+result))
                for qid,cat,title,answer in qrows:
                    parts=[]
                    if qid=='people':
                        parts.append(dict(text=h['affected_he'],basis='מי מושפע לפי האוכלוסייה והמקום שבמקורות',refs=[current['id']]))
                    if qid=='connection':
                        parts.append(dict(text=policy['relation_he'],basis='פירוש הקשר בין המקורות',refs=citations))
                    parts.append(dict(text=result.split('\n\n')[0],basis='השלב האחרון המתועד',refs=[current['id']]))
                    if len(citations)>1:
                        parts.append(dict(text=earlier[0],basis='שלב או הקשר נוסף',refs=[citations[1]]))
                    if qid!='connection':
                        parts.append(dict(text=h['next_evidence_he'],basis='מה חסר לפי המסמכים שנבדקו',refs=citations))
                    qkey=iid+':'+qid
                    add(db,'questions',id=qkey,city=city,issue=iid,category=cat,title=title,answer=answer,parts=encode(parts),records=encode(ordered_ids),citations=encode(citations))
                    node(db,'q:'+qkey,city,'question',title)
                    edge(db,iid,'q:'+qkey,'issue:'+iid,'שאלה על הנושא',h['question_he'])
            for slug,label in CITIES.items():
                city='municipality-'+slug
                group=[(k,issues[k]) for k in frozen if frozen[k]['city']==city]
                assert len(group)==3
                records=[]; citations=[]; parts=[]
                for iid,h in group:
                    cur=h['events'][priorities[iid]['latest']-1]
                    records.append(frozen[iid]['seed']);citations.append(cur['id'])
                    parts.append(f"{h['title_he']} · {date_label(cur['date'])} · {cur['heading_he']}. {cur['text_he']}")
                add(db,'questions',id=city+':roundup',city=city,issue=None,category='overview',
                    title='מה השתנה בנושאים שנבדקו ב'+label+'?',answer='\n\n'.join(parts),parts=encode([dict(text=t,basis='השלב האחרון המתועד',refs=[ref]) for t,ref in zip(parts,citations)]),records=encode(records),citations=encode(citations))
            for entry in read('web-evidence.json'):
                w=dict(entry)
                path=Path(w.pop('path'))
                if w['sha'] not in visited:
                    if digest(path)!=w['sha']:raise ValueError('Web source changed: '+str(path))
                    add(db,'sources',sha=w['sha'],path=str(path),format=w['format'],original_url=w['url'],viewer_url='')
                    visited.add(w['sha'])
                add(db,'web_checks',issue=w['issue'],sha=w['sha'],body_json=encode(w))
                if w.get('classification')!='excluded' and not w['role_he'].startswith('תוצאה שנפסלה'):
                    city=frozen[w['issue']]['city']
                    doc_key='doc:'+w['sha']
                    node(db,doc_key,city,'document',w['title_he'])
                    edge(db,w['issue'],'issue:'+w['issue'],doc_key,w['role_he'],w['text_he'])
                    if w.get('location'):
                        place='place:'+city+':'+w['location']['place_he']
                        node(db,place,city,'place',w['location']['place_he'])
                        edge(db,w['issue'],doc_key,place,'מיקום ברשומה העירונית',w['location']['place_he'])
            for q in read('public-questions.json'):
                city=frozen[q['issue']]['city']
                refs=list(dict.fromkeys(ref for part in q['parts'] for ref in part['refs']))
                for r in q['records']:
                    if not db.execute('SELECT 1 FROM records WHERE id=? AND issue=?',(r,q['issue'])).fetchone():raise ValueError('Invalid public question decision')
                for ref in refs:
                    if ref.startswith('web:'):
                        if not db.execute('SELECT 1 FROM web_checks WHERE issue=? AND sha=?',(q['issue'],ref[4:])).fetchone():raise ValueError('Missing web evidence')
                    elif ref not in validation['items']:raise ValueError('Missing protocol evidence')
                add(db,'questions',id=q['id'],city=city,issue=q['issue'],category=q['category'],title=q['title'],
                    answer='\n\n'.join(p['text'] for p in q['parts']),parts=encode(q['parts']),records=encode(q['records']),citations=encode(refs))
                node(db,'q:'+q['id'],city,'question',q['title'])
                edge(db,q['issue'],'q:'+q['id'],'issue:'+q['issue'],'שאלה על הנושא',q['title'])
                for ref in refs:
                    target='doc:'+ref[4:] if ref.startswith('web:') else ref
                    edge(db,q['issue'],'q:'+q['id'],target,'המקור לתשובה',q['title'])
            for path in sorted(HERE.glob('*.json')):
                if path.name.startswith(('output-manifest','result-files')): continue
                raw=path.read_bytes()
                add(db,'research_results',name=path.name,sha256=hashlib.sha256(raw).hexdigest(),payload_json=raw.decode())
            if (HERE/'council-questions.json').is_file():
                evidence=HERE.parents[1]/'municipal_website/verification/question-audiences'
                names=['initial.json','source-review.json','additional-source-review.json','validation.json']
                names.extend(name for name in ('browser-check.json','map-check.json','legacy-check.json') if (evidence/name).is_file())
                for name in names:
                    raw=(evidence/name).read_bytes()
                    add(db,'research_results',name='question-audiences/'+name,
                        sha256=hashlib.sha256(raw).hexdigest(),payload_json=raw.decode())
            extension=HERE.parent/'progress_expansion'
            # The complete, independently reconciled expansion is opt-in at build time.
            # Existing pilot validation and evaluation continue to describe the original cohort.
            if (extension/'release.json').is_file():
                import sys
                sys.path.insert(0,str(extension))
                from publish import apply
                apply(db)
            tel_aviv = HERE.parent/'tel_aviv_refresh'
            if (tel_aviv/'release.json').is_file():
                from importlib.util import spec_from_file_location, module_from_spec
                spec = spec_from_file_location('tel_aviv_progress_release', tel_aviv/'apply_release.py')
                extension_module = module_from_spec(spec)
                spec.loader.exec_module(extension_module)
                extension_module.apply(db)
            katzrin = HERE.parent/'katzrin_refresh'
            if (katzrin/'release.json').is_file():
                from importlib.util import spec_from_file_location, module_from_spec
                spec = spec_from_file_location('katzrin_progress_release', katzrin/'apply_release.py')
                module = module_from_spec(spec)
                spec.loader.exec_module(module)
                module.apply(db)
                supplement = HERE.parent/'katzrin_guidance'
                if (supplement/'release.json').is_file():
                    spec = spec_from_file_location('katzrin_question_update', supplement/'publish.py')
                    module = module_from_spec(spec)
                    spec.loader.exec_module(module)
                    module.apply(db)
                connections = HERE.parent/'katzrin_connections'
                if (connections/'release.json').is_file():
                    spec = spec_from_file_location('katzrin_reviewed_connections', connections/'publish.py')
                    module = module_from_spec(spec)
                    spec.loader.exec_module(module)
                    module.apply(db)
            geography = HERE.parent/'resident_geography'
            if any(geography.glob('*/release.json')):
                from importlib.util import spec_from_file_location, module_from_spec
                spec = spec_from_file_location('resident_geography_publish', geography/'publish.py')
                module = module_from_spec(spec)
                spec.loader.exec_module(module)
                module.apply(db)
            types = HERE.parent/'decision_types'
            if (types/'validation.json').is_file():
                from importlib.util import spec_from_file_location, module_from_spec
                spec = spec_from_file_location('protocol_decision_types', types/'publish.py')
                module = module_from_spec(spec)
                spec.loader.exec_module(module)
                module.apply(db)
            # Multi-source research can introduce a protocol decision and new menu destinations.
            # Install it after procedural types exist and before indexing questions and their years.
            for research_name in ('business_context', 'resident_outcomes', 'katzrin_gap_review', 'commercial_evidence'):
                research = HERE.parent/research_name
                if not (research/'validation.json').is_file():
                    continue
                from importlib.util import spec_from_file_location, module_from_spec
                spec = spec_from_file_location(research_name+'_publish', research/'publish.py')
                module = module_from_spec(spec)
                spec.loader.exec_module(module)
                module.apply(db)
            menu = HERE.parent/'question_menu'
            if (menu/'release.json').is_file():
                from importlib.util import spec_from_file_location, module_from_spec
                spec = spec_from_file_location('question_menu_publish', menu/'publish.py')
                module = module_from_spec(spec)
                spec.loader.exec_module(module)
                module.apply(db)
            # Later editions extend the same reviewed records and preserve their bookmarks.
            for name, marker in [('katzrin_narratives','release.json'), ('katzrin_narratives/services','edition.json'),
                                 ('katzrin_narratives/community','edition.json'), ('katzrin_narratives/public-space','edition.json'),
                                 ('katzrin_narratives/resident-followup','edition.json'),
                                 ('katzrin_narratives/public-money','edition.json'),
                                 ('katzrin_narratives/municipal-balances','edition.json'),
                                 ('katzrin_narratives/schools-and-facilities','edition.json'),
                                 ('katzrin_narratives/community-investment','edition.json'),
                                 ('katzrin_narratives/everyday-services','edition.json'),
                                 ('katzrin_narratives/cross-topic','edition.json')]:
                edition = HERE.parent/name
                if (edition/marker).is_file():
                    from importlib.util import spec_from_file_location, module_from_spec
                    spec = spec_from_file_location('reviewed_narrative_publish', edition/'publish.py')
                    module = module_from_spec(spec)
                    spec.loader.exec_module(module)
                    module.apply(db)
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                raise RuntimeError('Staging database integrity check failed')
            assert db.execute('SELECT count(*) FROM issues i LEFT JOIN records r ON r.id=i.seed WHERE r.id IS NULL').fetchone()[0]==0
            assert db.execute('SELECT count(*) FROM links l JOIN milestones m ON l.dst=m.id JOIN issues d ON m.issue=d.id JOIN issues s ON l.issue=s.id WHERE d.city!=s.city').fetchone()[0]==0
        os.replace(temp,destination)
    finally:
        if os.path.exists(temp):os.unlink(temp)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,default=HERE/'pilot.sqlite3')
    build(parser.parse_args().output)
