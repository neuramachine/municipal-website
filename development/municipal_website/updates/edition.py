"""Verify the retained archive and build only private, non-installable previews."""
from contextlib import closing
from hashlib import file_digest
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

from inputs import CITY, NAME, PACKAGE, WORK, check, encode, read, ro, sha, stamp
import admission
import editorial
import build_resident
import compare  # Weekly Release inspection, including official-web and lookup bindings
import manage
import packing_parity as parity
import official_web
import research_index
import retrieval_vectors
import source_passages as passages
from reviewed_search import ReviewedSearch

MUTABLE = {'resident/'+f for f in ('corpus.sqlite3','research.sqlite3','reviewed-search.sqlite3','official-web.json')}


BINDINGS = {'resident/'+f for f in ('timeline.json','official-sources.zip','publishers.json')}


def check_retained(base,package=PACKAGE):
    check(sha(package/'release.json')==base['identity'] and
          all(stamp(package/'site'/name)==stat for name,stat in base['stamps'].items()),
          'Retained files changed during processing')


def verify(package=PACKAGE):
    identity = sha(package/'release.json')
    _, manifest = manage.source_package(package)
    stamps = {name:stamp(package/'site'/name) for name in manifest['files']}
    weekly = compare.inspect(package)
    root = package/'site/resident'
    refs = read(root/'packing-parity.json')
    citations = manifest['citations']
    versions = parity.approved_versions(refs,root,citations)
    additions = refs['approved_additional_catalog_ids']
    parity.catalogue_check(refs['catalog_ids'],citations,approved_additions=additions)
    check(set(additions)<=citations.keys(), 'Missing approved additions')
    timeline, presentation, geography = [read(root/(k+'.json')) for k in ('timeline','presentation','geography')]
    actual = parity.snapshot(timeline,presentation,geography,source_versions=versions)
    parity.content_check(refs['content'],actual)
    check(all(citations.get(doc)==h for h,doc in timeline['source_copies'].items()), 'Stale timeline copy')
    catalogue = {}
    with ro(root/'corpus.sqlite3') as db, ZipFile(root/'official-sources.zip') as originals:
        check(db.execute('pragma integrity_check').fetchall()==[('ok',)], 'Invalid catalogue')
        for doc,city,path,h,_,status,raw in db.execute('select * from documents'):
            check(city==NAME and citations.get(doc)==h, 'Catalogue/source mismatch '+doc)
            with originals.open(path) as stream:
                check(file_digest(stream,'sha256').hexdigest()==h,'Original mismatch '+doc)
            catalogue[doc] = dict(sha=h, status=status, meta=json.loads(raw))
        check(catalogue.keys()==citations.keys() and len(originals.infolist())==len(citations),'Unbound sources')
    indexes(root,catalogue)
    check_retained(dict(identity=identity,stamps=stamps),package)
    approved,approval_id=admission.approvals()
    return dict(manifest=manifest, identity=identity, stamps=stamps, catalogue=catalogue,
                publishers=read(root/'publishers.json'),approved=approved,approval_id=approval_id,
                versions=versions, additions=additions, hidden=weekly[0]['hidden'],
                weekly=weekly, timeline=timeline, geography=geography, presentation=presentation)


def indexes(root,catalogue):
    with ro(root/'research.sqlite3') as db, ro(root/'reviewed-search.sqlite3') as side:
        for conn in (db,side):
            check(conn.execute('pragma integrity_check').fetchall()==[('ok',)], 'Damaged index')
        settings = json.loads(db.execute('select data from settings').fetchone()[0])
        check(settings['city']==CITY and settings['signature']==research_index.signature(root,CITY),
              'Unbound research index')
        ReviewedSearch(root/'reviewed-search.sqlite3',db,settings)
        check({doc:json.loads(meta) for doc,meta in db.execute('select id,metadata from documents')}
              =={doc:v['meta'] for doc,v in catalogue.items()}, 'Stale search metadata')
        counts = dict(db.execute('select kind,count(*) from items group by kind'))
        check(counts==settings['counts'] and sum(counts.values())==db.execute('select count(*) from terms').fetchone()[0],
              'Wrong search counts')
        offset = 0
        for start,size in db.execute('select start,length(vectors) from embeddings order by start'):
            check(start==offset and size%2048==0,'Broken BGE-M3 vector block')
            offset += size//2048
        check(offset==sum(counts.values()),'Incomplete vectors')


def encode_titles(values, encoder):
    # Same pinned, local indexing operation as build_research_index.add. No generation.
    check(retrieval_vectors.API=='http://127.0.0.1:11434/api/', 'Local indexing only')
    def models(endpoint):
        with urlopen(retrieval_vectors.API+endpoint,timeout=5) as response:
            return json.load(response)['models']
    if not any(m['name']==retrieval_vectors.MODEL and m['digest']==encoder for m in models('tags')):
        raise ValueError('Required local encoder digest unavailable')
    # Do not unload a shared encoder. Release a cold load immediately after use.
    keep = retrieval_vectors.KEEP_ALIVE
    if not any(m['digest']==encoder for m in models('ps')):
        retrieval_vectors.KEEP_ALIVE = 0
    store = retrieval_vectors.Store(WORK/'title-vectors.sqlite3')
    try:
        result = store.encode(values)
        check(store.digest==encoder,'Encoder changed')
        return result.astype('<f2')
    finally:
        store.db.close()
        retrieval_vectors.KEEP_ALIVE = keep


def add_sources(root, additions, replay):
    if not additions:
        return
    publications=read(root/'publishers.json')
    timeline=read(root/'timeline.json')
    with tempfile.TemporaryDirectory(dir=root.parent.parent) as folder:
        folder=Path(folder)
        incoming=[]
        for doc,record in additions.items():
            h=record['sha']
            admission.verify_selection(doc,record,replay=replay)
            check(doc not in publications
                  and h not in timeline['source_copies'], 'Missing or conflicting website approval')
            url=admission.public_url(record['url'])
            check(all(url not in p['urls'] for p in publications.values())
                  and all(url!=p['url'] for p in incoming),'Publisher URL reused by another original')
            source=admission.original(doc,h,url)
            target=folder/(h+'.pdf')
            subprocess.run(['/bin/cp','-c',str(source),str(target)],check=True)
            admission.inspect_pdf(target,record['pages'])
            incoming.append(dict(sha256=h,title=record['meta']['catalog_title'],format='pdf',url=url))
            # Only a historical replay restores a former timeline dependency.
            if replay:
                timeline['source_copies'][h]=doc
                timeline['source_formats'][doc]='application/pdf'
        (folder/'sources.json').write_text(encode(incoming))
        # Scope the existing importer to the verified private selection. Never rewrite release approvals.
        build_resident.add_verified_sources(folder,root,publications,dict(
            required_source_sha256=[],catalog_ids=[],approved_additional_catalog_ids=list(additions)),reproducible=True)
    (root/'publishers.json').write_text(encode(publications))
    if replay:
        (root/'timeline.json').write_text(encode(timeline))
    with closing(sqlite3.connect(root/'corpus.sqlite3')) as db:
        for doc,record in additions.items():
            db.execute('update documents set retrieval_status=?,metadata_json=? where id=?',
                       (admission.STATUS,encode(record['meta']),doc))
            db.executemany("insert into pages values(?,?,'')",((doc,n) for n in record['pages']))
        db.commit()


def rebuild(root, patches, additions=None, *, replay=False):
    additions=additions or {}
    add_sources(root,additions,replay)
    with closing(sqlite3.connect(root/'corpus.sqlite3')) as db:
        for doc,meta in patches.items():
            db.execute('update documents set metadata_json=? where id=?',(encode(meta),doc))
        db.commit()
    signature = research_index.signature(root,CITY)
    touched = []
    with closing(sqlite3.connect(root/'research.sqlite3')) as db:
        settings = json.loads(db.execute('select data from settings').fetchone()[0])
        db.executemany('insert into documents values(?,?,?)',
                       ((doc,r['sha'],encode(r['meta'])) for doc,r in additions.items()))
        for doc,meta in patches.items():
            db.execute('update documents set metadata=? where id=?',(encode(meta),doc))
        for rid,key,title,body,raw in db.execute("select rowid,id,title,body,details from items where kind='source'"):
            doc = json.loads(raw)['doc']
            if doc not in patches or title==patches[doc]['catalog_title']:
                continue
            new = patches[doc]['catalog_title']
            def value(t):
                return t+'\n'+body if body else t
            def words(t):
                return ' '.join(sorted(passages.vocabulary(value(t))))
            db.execute("insert into terms(terms,rowid,words) values('delete',?,?)",(rid,words(title)))
            db.execute('insert into terms(rowid,words) values(?,?)',(rid,words(new)))
            db.execute('update items set title=? where rowid=?',(new,rid))
            touched.append((rid-1,key,value(new)[:1600]))
        if touched:
            vectors = encode_titles([r[2] for r in touched],settings['encoder'])
            for (i,_,_),vector in zip(touched,vectors,strict=True):
                start,block = db.execute('select start,vectors from embeddings where start<=? order by start desc limit 1',
                                         (i,)).fetchone()
                offset = (i-start)*2048
                check(vector.nbytes==2048 and offset+2048<=len(block),'Vector position mismatch')
                db.execute('update embeddings set vectors=? where start=?',
                           (block[:offset]+vector.tobytes()+block[offset+2048:],start))
        db.execute("insert into terms(terms) values('integrity-check')")
        settings['signature'] = signature
        db.execute('update settings set data=?',(encode(settings),))
        db.commit()
    # No decision pointers or web pages changed. Bind their unchanged rows to the new signature.
    with closing(sqlite3.connect(root/'reviewed-search.sqlite3')) as side:
        side.execute('update metadata set signature=?',(encode(signature),))
        side.commit()
    web = read(root/'official-web.json')
    web['signature'] = official_web.digest(official_web.encoded(signature))
    (root/'official-web.json').write_text(encode(web))
    return [key for _,key,_ in touched]


def compare_candidate(base, path, patches, touched, additions):
    new = compare.inspect(path)
    old = base['weekly']
    def non_editorial(rows):
        return {k:v for k,v in rows.items() if not k.startswith(('decision_brief:', 'editorial:'))}
    check(non_editorial(old[2])==non_editorial(new[2]) and old[3:5]==new[3:5]
          and old[0]['hidden']==new[0]['hidden'], 'Reviewed links, tables or web changed')
    editorial.validate(path,read(path/'release.json'))
    allowed=MUTABLE | (BINDINGS if additions else set())
    if 'replay_folder' not in base:
        allowed.discard('resident/timeline.json')
    check(new[5].keys()==old[5].keys()|editorial.COMPONENTS
          and not (set(compare.delta(old[5],new[5])['changed'])-allowed-editorial.COMPONENTS),
          'Unexpected package changes')
    root = path/'site/resident'
    check({k:v for k,v in read(root/'official-web.json').items() if k!='signature'}==
          {k:v for k,v in read(PACKAGE/'site/resident/official-web.json').items() if k!='signature'},
          'Official web content changed')
    expected = {doc:dict(row,meta=patches.get(doc,row['meta'])) for doc,row in base['catalogue'].items()}
    expected.update({doc:dict(sha=r['sha'],status=admission.STATUS,meta=r['meta']) for doc,r in additions.items()})
    publishers=dict(base['publishers'])
    timeline=read(root/'timeline.json')
    with ro(root/'corpus.sqlite3') as db, ZipFile(root/'official-sources.zip') as originals:
        check(db.execute('pragma integrity_check').fetchone()==('ok',), 'Candidate catalogue integrity')
        check({k:dict(sha=h,status=status,meta=json.loads(v)) for k,h,status,v in
              db.execute('select id,sha256,retrieval_status,metadata_json from documents')}==expected,
              'Unexpected catalogue or source changes')
        check(len(originals.infolist())==len(expected),'Duplicate or missing original')
        for doc,r in additions.items():
            h=r['sha']
            if 'replay_folder' in base:
                check(timeline['source_copies'].pop(h)==doc and timeline['source_formats'].pop(doc)=='application/pdf',
                      'Incorrect restored source binding')
            check(new[5]['resident/timeline.json']==old[5]['resident/timeline.json'] or 'replay_folder' in base,
                  'Timeline bytes changed during catalogue admission')
            publishers[doc]=dict(sha256=h,mime='application/pdf',urls=[r['url']])
            check(db.execute('select url from source_urls where document_id=?',(doc,)).fetchall()==[(r['url'],)]
                  and db.execute('select page,raw_text from pages where document_id=? order by page',(doc,)).fetchall()
                  ==[(n,'') for n in r['pages']], 'Unexpected searchable page or source URL')
        if additions:
            for doc,name in db.execute('select id,source_path from documents'):
                with originals.open(name) as member:
                    check(file_digest(member,'sha256').hexdigest()==expected[doc]['sha'],'Changed original '+doc)
    check(read(root/'publishers.json')==publishers and timeline==base['timeline'],'Changed publisher or timeline')
    indexes(root,expected)
    with ro(root/'research.sqlite3') as db, ro(PACKAGE/'site/resident/research.sqlite3') as before:
        updated = []
        for a,b in zip(before.execute('select rowid,* from items order by rowid'),
                       db.execute('select rowid,* from items order by rowid'),strict=True):
            if a!=b:
                check(a[:3]==b[:3] and a[4:]==b[4:] and b[1]=='source'
                      and b[3]==patches[json.loads(b[5])['doc']]['catalog_title'],'Search evidence changed')
                updated.append(b[2])
        check(updated==touched,'Unexpected title changes')
    return new[0]


def preview_manifest(stage, manifest, admissions, *, changed, replay=False, editorial_inputs=None):
    files = manifest['files'].copy()
    citations = {doc:v['sha256'] for doc,v in read(stage/'site/resident/publishers.json').items()}
    origin=editorial.stage(stage/'site',editorial_inputs or editorial.capture(),citations)
    for name in changed | editorial.COMPONENTS:
        files[name] = sha(stage/'site'/name)
    identity = manage.snapshot_id(files)
    candidate = dict(manifest,files=files,release='updates-'+identity[:12],snapshot=identity,
                     citations=citations,preview_only=True,resident_scope_approved=False,
                     preview_admissions=admissions,replay=replay,preview_origin=origin)
    (stage/'release.json').write_text(encode(candidate))
    return candidate


def build(base, patches, destination, additions=None, *, editorial_inputs=None):
    additions=additions or {}
    check_retained(base)
    check(not destination.exists(),'Existing candidate is immutable')
    destination.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent,prefix='building-') as folder:
        stage = Path(folder)
        # APFS copies are independent, including the databases. Never create hard links.
        source=base.get('replay_folder',PACKAGE)
        subprocess.run(['/bin/cp','-cR',str(source/'site'),str(stage/'site')],check=True)
        touched = (rebuild(stage/'site/resident',patches,additions,replay='replay_folder' in base)
                   if patches or additions else [])
        preview_manifest(stage,base['manifest'],additions,changed=MUTABLE | (BINDINGS if additions else set()),
                         replay='replay_folder' in base,editorial_inputs=editorial_inputs)
        summary = compare_candidate(base,stage,patches,touched,additions)
        check_retained(base)
        stage.rename(destination)
    return dict(summary=summary,path=str(destination),manifest=sha(destination/'release.json'),titles=touched)
