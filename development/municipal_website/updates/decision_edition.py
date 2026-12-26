"""Add reviewed website decisions to an immutable, already verified Updates proposal."""
from contextlib import closing
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from inputs import CITY, check, digest, encode, read, ro, sha
import edition
import editorial
import build_research_index


def bindings(rows):
    return {r['id']:dict(resident=r['resident'],grant=r['grant'],revision=r['active_revision'],
                         identity=r['identity']) for r in rows if r['active']}


def project(history,root,rows):
    """Append only explicit new objects. Existing issue state and relationship edges are read-only."""
    import pymupdf
    t,p,aliases = deepcopy((history.timeline,history.presentation,history.aliases))
    pubs = read(root/'publishers.json')
    keys = set(history.records)
    expected = set()
    with ZipFile(root/'official-sources.zip') as archive:
        for row in rows:
            copy = row['active']
            key = row['resident']
            check(key not in keys,'Duplicate resident identity')
            keys.add(key)
            item = row['item']
            title,summary = copy['title'],copy['summary']
            issue = copy['issue']
            event_id = issue+'#'+key
            ev = 'citizen-source:'+key
            claim = 'citizen-claim:'+key
            check(event_id not in t['events'] and ev not in aliases and 'record:'+key not in p['item_source_passages']['views'],
                  'Conflicting milestone or evidence')
            if copy['new_issue']:
                check(not any(i['id']==issue for i in t['issues']),'Duplicate issue')
                t['issues'].append(dict(id=issue,city=CITY,seed=key,latest=event_id,place='',
                    council_questions=[],history_stages=[event_id],**copy['new_issue']))
                expected.add(('issue',issue))
            check(any(i['id']==issue for i in t['issues']),'Missing approved placement')
            c = row['identity']['citation']
            doc,h,pages = c['doc'],c['sha'],c['pages']
            check(pubs[doc]['sha256']==h and pubs[doc]['mime']=='application/pdf' and
                  t['source_copies'].get(h,doc)==doc,'Wrong citation version')
            raw = archive.read(doc+'.pdf')
            check(sha256(raw).hexdigest()==h,'Citation bytes changed')
            passages = []
            with pymupdf.open(stream=raw,filetype='pdf') as pdf:
                for page in pages:
                    check(type(page) is int and 0<page<=len(pdf),'Missing physical citation page')
                    image = pdf[page-1].get_pixmap()
                    passages.append(dict(evidence_id=ev,page=page,quote_he='',regions=[],
                        image_width=image.width,image_height=image.height,image_sha256=sha256(image.tobytes()).hexdigest()))
            t['source_copies'][h]=doc
            t['source_formats'][doc]='application/pdf'
            aliases[ev]=doc
            stamp = item['decision_day'] or ''
            meeting = row['meeting']
            check((item['date_role']=='meeting' and stamp==meeting['date']) or
                  (item['date_role']!='meeting' and stamp==(item['action_date'] or '')),'Date role mismatch')
            day = date.fromisoformat(stamp).strftime('%d.%m.%Y') if stamp else ''
            outcome = dict(code=item['outcome'],label_he=copy['outcome'])
            t['records'].append(dict(id=key,issue=issue,milestone=event_id,original_live=1,
                is_decision=1,role=copy['role'],decision_type=outcome,decision_subject=None))
            t['events'][event_id]=dict(id=event_id,issue=issue,record=key,kind='decision',
                seq=1+max((v['seq'] for v in t['events'].values() if v['issue']==issue),default=0),
                heading=title,body=summary,observed=stamp,display_date=day,date_role=copy['date_role'],
                role=copy['role'],issuer=copy['authority'],origin=copy['source_title'],source_title=copy['source_title'],
                selector=item['reference'],pages=pages,action_locator=item['evidence_locator'],
                source=dict(sha=h,format='pdf',original_url='' if c['scope'] else c['url'],
                            viewer_url='/context-api/corpus-source/'+doc+'#page='+str(pages[0])))
            status = 'synthetic_independent_review' if row['synthetic'] else 'reviewed_source_reference'
            document = 'citizen-document:'+h
            ep = dict(id=key,initial_record_id=key,municipality_id=CITY,document_id=document,
                meeting_id='citizen-meeting:'+digest([row['identity']['source'],meeting])[:24],
                meeting_date=meeting['date'],action_date=item['action_date'],authority=copy['authority'],
                date=stamp,date_role='meeting_date' if item['date_role']=='meeting' else item['date_role'],
                subject=title,summary=summary,procedural_status=item['outcome'],action=item['outcome'],
                decision_type=outcome,decision_subject=None,claim_ids=[claim],evidence_ids=[ev],uncertainty_ids=[],
                research_origin='private_review',review_status=status,human_review='not_documented',
                is_protocol_decision=True,conditions=copy['conditions'],qualifications=copy['qualifications'],
                limits=copy['uncertainty'],editorial_revision=row['active_revision'])
            p['episodes'].append(ep)
            p['claims'].append(dict(id=claim,episode_id=key,statement=summary,
                qualifications=copy['conditions']+copy['qualifications']+copy['uncertainty'],
                evidence_ids=[ev],review_status=status))
            p['evidence'].append(dict(id=ev,document_id=document,document_sha256=h,physical_pages=pages,
                source_urls=[] if c['scope'] else [c['url']],primary_page=pages[0],hebrew_text=''))
            p['hebrew_presentation']['records'][key]=dict(subject=title,summary=summary)
            p['resident_decision_context'][key]=dict(municipality_id=CITY,direct=[],links=[],
                                                     related_documents=[],context_documents=[])
            p['item_source_passages']['views']['record:'+key]=dict(id='record:'+key,kind='record',
                episode_id=key,text_he='',coverage='reference_only',passages=passages,evidence_ids=[ev])
            expected.update([('event',event_id),('decision',key)])
    # Reuse the release projection only for the additions. Existing research relationships stay frozen.
    versions = {'doc-'+h[:20]:(r['document_id'],r['sha256']) for h,r in history.versions.items()}
    research = build_research_index.research(t,p,read(root/'geography.json'),CITY,versions)
    added = [r for r in research if (r['kind'],r['id']) in expected]
    check(len(added)==len(expected),'Missing research objects')
    return {'timeline.json':t,'presentation.json':p,'evidence-aliases.json':aliases},added


def words(title,body):
    return ' '.join(sorted(edition.passages.vocabulary(title+'\n'+body if body else title)))


def index(root,added):
    """The runtime requires entities before passages. Keep every existing passage in order."""
    sig = edition.research_index.signature(root,CITY)
    n = len(added)
    with closing(sqlite3.connect(root/'research.sqlite3')) as db,closing(sqlite3.connect(root/'reviewed-search.sqlite3')) as side:
        settings = json.loads(db.execute('select data from settings').fetchone()[0])
        count = db.execute('select count(*) from items').fetchone()[0]
        split = db.execute("select min(rowid) from items where kind='source'").fetchone()[0]
        vectors = edition.encode_titles([(x['title']+'\n'+x['text'])[:1600] for x in added],settings['encoder'])
        # The index is contentless. Preserve the exact tokens, even when the current tokenizer differs.
        db.execute('create virtual table temp.vocab using fts5vocab(main,terms,instance)')
        db.execute("""create temp table tokens as select doc,group_concat(term,' ') words from vocab group by doc""")
        db.execute('create unique index temp.token_doc on tokens(doc)')
        db.execute("insert into terms(terms) values('delete-all')")
        db.execute("update items set rowid=-rowid where kind='source'")
        db.execute('update items set rowid=?-rowid where rowid<0',(n,))
        db.execute("""insert into terms(rowid,words) select i.rowid,coalesce(t.words,'') from items i left join tokens t
                   on t.doc=case when i.kind='source' then i.rowid-? else i.rowid end order by i.rowid""",(n,))
        side.execute('update links set rid=-rid')
        side.execute('update links set rid=?-rid',(n,))
        start=(split-1)*2048
        matrix=b''.join(x for x, in db.execute('select vectors from embeddings order by start'))
        check(len(matrix)==count*2048 and vectors.nbytes==n*2048,'Invalid encoder layout')
        matrix=matrix[:start]+vectors.tobytes()+matrix[start:]
        db.execute('delete from embeddings')
        db.executemany('insert into embeddings values(?,?)',
                       ((i,matrix[i*2048:(i+256)*2048]) for i in range(0,count+n,256)))
        for i,x in enumerate(added):
            rid = split+i
            terms = words(x['title'],x['text'])
            details = encode(dict(links=x['links'],metadata=x['metadata']))
            db.execute('insert into items(rowid,kind,id,title,body,details) values(?,?,?,?,?,?)',
                       (rid,x['kind'],x['id'],x['title'],x['text'],details))
            db.execute('insert into terms(rowid,words) values(?,?)',(rid,terms))
            settings['counts'][x['kind']]+=1
            if x['kind']=='decision':
                (doc,pages), = x['links']
                h = db.execute('select sha from documents where id=?',(doc,)).fetchone()[0]
                card = dict(id=x['id'],origin='site',rid=rid,doc=doc,sha=h,pages=pages,title=x['title'],
                            revision=x['metadata']['editorial_revision'],proof=[],facts=[],gaps=[],question='')
                side.execute('insert into decisions values(?,?,?,?,?,?,?,?,?,?)',
                             (x['id'],'site',doc,h,encode(pages),encode(card),'[]','[]',1,rid))
                side.execute('insert into hints(id,words) values(?,?)',(x['id'],terms))
        settings['signature']=sig
        linked = {doc for raw, in db.execute("select details from items where kind!='source'")
                  for doc,_ in json.loads(raw)['links']}
        indexed = {json.loads(raw)['doc'] for raw, in db.execute("select details from items where kind='source'")}
        settings.update(linked=len(linked),linked_readable=len(linked&indexed),without_passages=sorted(linked-indexed))
        db.execute('update settings set data=?',(encode(settings),))
        side.execute('update metadata set signature=?',(encode(sig),))
        for conn,table in ((db,'terms'),(side,'hints')):
            conn.execute(f"insert into {table}({table}) values('integrity-check')")
            conn.commit()
    web = read(root/'official-web.json')
    web['signature'] = edition.official_web.digest(edition.official_web.encoded(sig))
    (root/'official-web.json').write_text(encode(web))


def verify(history,folder,rows,projected,added,extra):
    """Prove exact deltas against the parent, including private search and citation mappings."""
    root = folder/'site/resident'
    current = edition.compare.inspect(folder)
    prior = edition.compare.inspect(history.folder)
    manifest = read(folder/'release.json')
    expected = sorted(x['kind']+':'+x['id'] for x in added)
    check(edition.compare.delta(prior[2],current[2])==dict(added=expected,removed=[],changed=[])
          and prior[1]==current[1] and prior[4]==current[4],'Unexpected weekly difference')
    check(all(read(root/k)==v for k,v in projected.items()),'Unexpected resident content')
    # Check the declared extension independently of the projection that wrote it.
    t=projected['timeline.json']
    p=projected['presentation.json']
    new={r['resident'] for r in rows}
    milestones={r['active']['issue']+'#'+r['resident'] for r in rows}
    issues={r['active']['issue'] for r in rows if r['active']['new_issue']}
    check({r['id'] for r in t['records'][len(history.timeline['records']):]}==new
          and set(t['events'])-history.timeline['events'].keys()==milestones
          and {x['id'] for x in t['issues'][len(history.timeline['issues']):]}==issues,
          'Wrong decision or issue membership')
    for k,v in history.timeline.items():
        if k in ('records','issues'):
            check(t[k][:len(v)]==v,'Prior decision or issue changed')
        elif k in ('events','source_formats','source_copies'):
            check(all(t[k].get(key)==item for key,item in v.items()),'Existing milestone or source changed')
        else:
            check(t[k]==v,'Unrelated timeline change')
    for k in ('episodes','claims','evidence'):
        previous=history.presentation[k]
        check(p[k][:len(previous)]==previous and len(p[k])==len(previous)+len(rows),'Prior presentation changed')
    check({x['id'] for x in p['episodes'][-len(rows):]}==new,'Wrong episode identity')
    for name in ('publishers.json','official-web.json'):
        after,before = read(root/name),read(history.root/name)
        if name=='official-web.json':
            after.pop('signature')
            before.pop('signature')
        elif extra:
            before[extra['doc']]=extra['publisher']
        check(after==before,'Unrelated web or publisher change')
    for name in ('decision_briefs','comparisons'):
        check(read(root/'content.json')[name]==read(history.root/'content.json')[name],'Editorial dependency changed')
    editorial.validate(folder,manifest)
    check(manifest['decision_admissions']==bindings(rows),'Wrong private authorization')
    with ro(root/'research.sqlite3') as db,ro(history.root/'research.sqlite3') as orig:
        def vectors(conn):
            return b''.join(r[0] for r in conn.execute('select vectors from embeddings order by start'))
        a,b = vectors(orig),vectors(db)
        start = (orig.execute("select min(rowid) from items where kind='source'").fetchone()[0]-1)*2048
        end = start+2048*len(added)
        check(a==b[:start]+b[end:],'Existing retrieval vectors changed')
        for x in added:
            value = db.execute('select title,body,details from items where kind=? and id=?',(x['kind'],x['id'])).fetchone()
            check(value==(x['title'],x['text'],encode(dict(links=x['links'],metadata=x['metadata']))),'Wrong research item')
        check(json.loads(db.execute('select data from settings').fetchone()[0])['signature']
              ==edition.research_index.signature(root,CITY),'Wrong research signature')
    with ro(root/'corpus.sqlite3') as db:
        catalogue = {k:dict(meta=json.loads(v)) for k,v in db.execute('select id,metadata_json from documents')}
        if extra:
            check(db.execute("select page,raw_text from pages where document_id=?",(extra['doc'],)).fetchall()
                  ==[(1,'')],'Synthetic text admission')
    edition.indexes(root,catalogue)
    with ro(root/'reviewed-search.sqlite3') as db,ro(history.root/'reviewed-search.sqlite3') as orig:
        check(orig.execute('select * from links order by id,rid').fetchall()==
              db.execute('select id,rid-? from links order by id,rid',(len(added),)).fetchall(),'Changed evidence links')
        for name in ('pointers','sightings','decisions','hints'):
            old = orig.execute('select * from '+name).fetchall()
            new = db.execute('select * from '+name).fetchall()
            check(old==new[:len(old)] and len(new)==len(old)+(len(rows) if name in ('decisions','hints') else 0),
                  'Unrelated reviewed search change')
    return current[0],expected


def build(history,rows,destination,extra,revalidate):
    check(not destination.exists(),'Immutable candidate already exists')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=destination.parent,prefix='decision-build-') as tmp:
        stage = Path(tmp)
        subprocess.run(['/bin/cp','-cR',str(history.folder/'site'),str(stage/'site')],check=True)
        root = stage/'site/resident'
        if extra:
            extra['stage'](root)
        projected,added = project(history,root,rows)
        for name,value in projected.items():
            (root/name).write_text(encode(value))
        index(root,added)
        parent = history.manifest
        citations = dict(parent['citations'])
        if extra:
            citations[extra['doc']]=extra['publisher']['sha256']
        content = editorial.content.prepare(read(history.root/'content.json'),root,citations)
        (root/'content.json').write_bytes(editorial.content.encoded(content))
        files = dict(parent['files'])
        changed = set(projected)|{'content.json','research.sqlite3','reviewed-search.sqlite3','official-web.json'}
        if extra:
            changed.update(('publishers.json','official-sources.zip','corpus.sqlite3'))
        for name in changed:
            files['resident/'+name]=sha(root/name)
        snapshot = edition.manage.snapshot_id(files)
        manifest = dict(parent,files=files,snapshot=snapshot,release='updates-'+snapshot[:12],
                        citations=citations,decision_parent=history.base['manifest'],decision_admissions=bindings(rows),
                        synthetic=bool(extra),preview_only=True,resident_scope_approved=False)
        (stage/'release.json').write_text(encode(manifest))
        summary,weekly = verify(history,stage,rows,projected,added,extra)
        result = dict(path=str(destination),manifest=sha(stage/'release.json'),summary=summary,
                      titles=history.base['titles'],weekly=weekly)
        revalidate()
        stage.rename(destination)
    return result
