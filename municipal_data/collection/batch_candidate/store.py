"""One private pilot database, disjoint from the ledger and archive."""
import fcntl
import json
import sqlite3
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import ledger as L
from . import evidence as E, document as D, fidelity, text_recovery, passage_proof, topics, resolution, agent_source

ROOT=Path(__file__).resolve().parent/'work'
DB=ROOT/'candidate.sqlite3'
SCHEMA="""
CREATE TABLE IF NOT EXISTS config(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, seal TEXT UNIQUE, packet TEXT,
    state TEXT NOT NULL, detail TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, doc INTEGER NOT NULL REFERENCES docs,
    stage TEXT NOT NULL, model TEXT NOT NULL, estimate INTEGER, output_limit INTEGER,
    counted INTEGER, cost INTEGER, state TEXT NOT NULL, job TEXT, response TEXT,
    answer TEXT, error TEXT, section TEXT DEFAULT 's0001', seal TEXT, retries INTEGER DEFAULT 0, UNIQUE(doc,seal,section,stage));
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, state TEXT NOT NULL, file TEXT,
    remote TEXT UNIQUE, detail TEXT);
CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY, job TEXT REFERENCES jobs,
    kind TEXT, deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS revisions(doc INTEGER,seal TEXT,packet TEXT,state TEXT,detail TEXT,result TEXT,
    PRIMARY KEY(doc,seal));
CREATE TABLE IF NOT EXISTS allocations(doc INTEGER PRIMARY KEY,ceiling INTEGER,limits TEXT);
CREATE TABLE IF NOT EXISTS retries(id TEXT,job TEXT,cost INTEGER,response TEXT,reason TEXT,PRIMARY KEY(id,job));
CREATE TABLE IF NOT EXISTS invalid(job TEXT,raw BLOB,PRIMARY KEY(job,raw));
CREATE TABLE IF NOT EXISTS events(at TEXT DEFAULT CURRENT_TIMESTAMP, kind TEXT, detail TEXT);
"""


def init(db):
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript(SCHEMA)
    return db


@contextmanager
def open_pilot(name='candidate'):
    L.require(name in ('candidate','holdout','recovery'),'Unknown workspace')
    path=ROOT/(name+'.sqlite3')
    ROOT.mkdir(mode=0o700,exist_ok=True)
    L.require(not ROOT.is_symlink() and not path.is_symlink() and (not path.exists() or path.stat().st_nlink==1),'Unexpected pilot path')
    os.chmod(ROOT,0o700)
    with (ROOT/(name+'.lock')).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        db=sqlite3.connect(path)
        try:
            os.chmod(path,0o600)
            init(db)
            if name=='recovery' and setting(db,'config'):
                from . import recovery
                recovery.validate(db)
            yield db
        finally:
            db.close()


def setting(db,key,value=None):
    if value is not None:
        db.execute("INSERT OR REPLACE INTO config VALUES (?,?)",(key,L.encode(value)))
    row=db.execute('SELECT value FROM config WHERE name=?',(key,)).fetchone()
    return json.loads(row[0]) if row else None


def event(db,kind,detail):
    db.execute('INSERT INTO events(kind,detail) VALUES(?,?)',(kind,L.encode(detail)))


def packet(db,i):
    row=db.execute('SELECT seal,packet FROM docs WHERE id=?',(i,)).fetchone()
    L.require(row,'Item is outside this pilot')
    seal,raw=row
    L.require(raw and seal==L.sha(raw.encode()),'Pilot evidence changed')
    return json.loads(raw)


def source_packet(i,mode='primary',*,selective=False):
    L.require(mode in ('primary','verify'),'Unknown classification mode')
    p=E.prepare(i,selective=True) if selective else E.prepare(i)
    path=L.original(E.origin(i)[0]) if p['format'] in ('.pdf','.docx') else None
    return organize(p,path,mode,selective=selective)


def organize(p,path,mode,*,selective=False,policy=None):
    if mode=='verify':
        p=dict(p,topic_policy=topics.POLICY)
    if selective:
        L.require(mode=='verify' and p['proof_needed'],'New originals require independent review')
        if policy is None:
            from . import investigation
            policy=resolution.X.POLICY
            p=dict(p,investigation_policy=investigation.POLICY)
        p=dict(p,selective=True,resolution_policy=policy)
    elif mode=='verify':
        p=dict(p,read_policy=resolution.X.POLICY)
    if p['format']=='.docx' or p['format']=='.pdf' and p['excerpts']:
        p=text_recovery.prepare(fidelity.enrich(p,path),path,selective=p.get('selective',False))
    plan=D.organize(p,shared_views=resolution.X.active(p))
    p=passage_proof.plan(dict(plan,classification_mode=mode,source_review=True))
    return resolution.prepare(p) if selective else p


def current_contract(p):
    if 'agent_policy' in p:
        return agent_source.current(p)
    if 'investigation_policy' in p:
        from . import investigation
        if not investigation.active(p) or not resolution.X.revised(p) or not p.get('selective'):
            return False
    if 'read_policy' in p and (p['read_policy']!=resolution.X.POLICY or
            p.get('classification_mode')!='verify' or p.get('selective')):
        return False
    if resolution.X.active(p) and not resolution.X.complete(p):
        return False
    if any(bool(s.get('precision'))!=resolution.X.active(p) for s in p['sections'].values()):
        return False
    if 'resolution_policy' in p and (not resolution.active(p) or not topics.active(p)
            or not p.get('selective') or p!=resolution.prepare(p)):
        return False
    if p.get('selective') and (p['classification_mode']!='verify'
            or not p['proof_needed'] or not p.get('passage_plan') or p['defects']):
        return False
    if (p.get('source_review') is not True or p.get('classification_mode') not in ('primary','verify') or
            p.get('profile')!=D.PROFILE or p['revision']!=E.REVISION):
        return False
    if p['proof_needed'] and not p['defects'] and p.get('passage_plan',{}).get('version')!=passage_proof.VERSION:
        return False
    if p['proof_needed'] and p['excerpts'] and not p['defects'] and p['format'] in ('.pdf','.docx'):
        return p.get('text_recovery',{}).get('version')==text_recovery.VERSION
    return True


def prepare(db,ids=E.PILOT,*,mode='primary',selective=False,agent=False,agent_policy=agent_source.POLICY,
            scope_years=None,require_year=False,ocr_mode="after",catalogue_model='',nonbidder_run=None,desk_pilot=False,signed_pilot=False):
    L.require(not agent or (mode=='verify' and selective),'Source agent requires verified fields')
    L.require(not setting(db,'limit') and not db.execute('SELECT 1 FROM jobs').fetchone(),
              'Authorized or submitted sample is frozen')
    for i in ids:
        L.running()
        old=db.execute('SELECT * FROM docs WHERE id=?',(i,)).fetchone()
        try:
            if old and old['packet']:
                current=packet(db,i)
                item,b=E.origin(i)
                action=delta(current['bound'],b)
                if (current_contract(current) and current['classification_mode']==mode and
                        agent_source.active(current)==agent and action in ('unchanged','additional URL')):
                    if item['extraction']:
                        E.process.candidate(item)
                    if action=='additional URL':
                        with db:
                            setting(db,'aliases/'+str(i),b['links'])
                    continue
            if agent:
                p=agent_source.prepare(i,policy=agent_policy,ocr_mode=ocr_mode,catalogue_model=catalogue_model)
                if agent_policy in agent_source.SCOPE_POLICIES and scope_years:
                    p['scope_years']=sorted(scope_years)
                    if require_year and agent_policy in agent_source.REGISTER_POLICIES:
                        p['require_year']=True
                        agent_source.seal_scope(p,i)
                if nonbidder_run is not None and p.get('compact_review') == 4:
                    p['nonbidder_run'] = nonbidder_run
                    L.require(agent_source.valid_review(p), 'Invalid non-bidder declaration')
                    agent_source.use_search.attach(p)
                if desk_pilot and old is None:
                    from . import pilot
                    pilot.route(p,signed=signed_pilot)
                    if p.get('reader_flow',0) >= 4:
                        from . import reader_flow
                        reader_flow.seal_overlay(p,E.origin(i)[0])
                agent_source.seal_guidance(p)
            else:
                p=source_packet(i,mode,selective=True) if selective else source_packet(i,mode)
            raw=L.encode(p)
            seal=L.sha(raw.encode())
            detail=None
            state='ready'
            b=p['bound']
            if p['proof_needed'] and p.get('defects'):
                detail=' | '.join(p['defects'])
            if any(x['city']!=b['city'] for x in b['links']):
                state,detail='blocked','Conflicting municipal provenance'
            elif b['other_archive'] or b['other_editions']:
                state,detail='blocked','Changed edition at existing URL. Review provenance.'
            print(i,b['city'],p['format'],p['coverage']['units'],'units',len(p.get('sections',{})),
                  'sections',len(p['images']),'views',p.get('defects',[]),flush=True)
        except Exception as ex:
            L.running()
            raw=seal=None
            state,detail='blocked',str(ex)[:300]
            print(i,state,detail,flush=True)
        with db:
            if not raw:
                try:
                    item,b=E.origin(i)
                    setting(db,'blocked/'+str(i),dict(bound=b,media=item['media'],size=item['size']))
                except Exception:
                    pass
            if old and old['seal']:
                db.execute("UPDATE requests SET state='superseded' WHERE doc=? AND state='queued'",(i,))
                db.execute('INSERT OR IGNORE INTO revisions VALUES(?,?,?,?,?,?)',tuple(old))
            db.execute("""INSERT INTO docs VALUES(?,?,?,?,?,NULL) ON CONFLICT(id) DO UPDATE SET
                        seal=excluded.seal,packet=excluded.packet,state=excluded.state,
                        detail=excluded.detail,result=NULL""",(i,seal,raw,state,detail))


# Scoped to a verified, explicitly requested continuation. Never widen ordinary dispatch.
continuation = ContextVar('field_continuation',default=None)


def delta(previous,current,*,contract_ok=True):
    """Decide on evidence identity, never on a URL, city or catalogue title alone."""
    if any(x['city']!=current['city'] for x in current['links']):
        return 'conflicting attribution'
    if current['other_archive'] or current['other_editions']:
        return 'edition conflict'
    if not previous:
        info=current['archive_info']
        if not current['archive']:
            return 'new original'
        if not info.get('text_pages'):
            return 'missing text'
        if info['gaps']:
            return 'missing '+', '.join(info['gaps'])
        return 'existing archive, check verification'
    if current['sha']!=previous['sha']:
        return 'changed bytes'
    if not contract_ok:
        return 'changed contract'
    if (continuation.get() is not None and previous.get('id')==continuation.get()
            and previous.get('stage')=='processed' and previous.get('step')=='initial'
            and dict(previous,stage='held',step='review_failed',revision=previous['revision']+1)==current):
        return 'unchanged'
    if previous==current:
        return 'unchanged'
    if current['city']!=previous['city'] or current['published']!=previous['published']:
        return 'changed attribution'
    if current['saved']!=previous['saved']:
        return 'changed extraction'
    # Extra pointers cannot authenticate a new issuer. Preserve them separately and
    # allow reuse only if all old links and the primary authenticated chain survive.
    if (current['published'] and all(v in current['links'] for v in previous['links'])
            and dict(previous,links=current['links'])==current):
        return 'additional URL'
    return 'changed evidence'


def changes(db,ids):
    from . import contract as C
    for i in ids:
        try:
            item,b=E.origin(i)
            if item['extraction']:
                E.process.candidate(item)
            row=db.execute('SELECT state,seal,result FROM docs WHERE id=?',(i,)).fetchone()
            p=packet(db,i) if row and row['seal'] else None
            same=bool(p and current_contract(p) and setting(db,'contract')==C.REVISION)
            action=delta(p and p['bound'],b,contract_ok=same)
            valid=bool(row and row['result'] and row['state']=='pending_approval'
                       and action in ('unchanged','additional URL'))
            yield dict(id=i,action=action,archive=b['archive'],links=b['links'],
                       classification_reusable=valid,merge_authorized=False)
        except (ValueError,KeyError,OSError) as e:
            yield dict(id=i,action='blocked',reason=str(e),classification_reusable=False)
