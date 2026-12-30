"""Private research ledger. Evidence access and execution are separate approvals."""
from contextlib import contextmanager, closing
import json
import sqlite3
from .contracts import digest, encode, require

SCHEMA = """
create table if not exists contracts(id text primary key, body text);
create table if not exists snapshots(id text primary key, data text);
create table if not exists history(at text default current_timestamp, job text, stage text, detail text);
create table if not exists current(id text);
create table if not exists jobs(id text primary key, snapshot text, scope text, state text, reason text);
create table if not exists turns(job text, seq integer, packet text, state text, result text, usage text,
                                 primary key(job,seq));
create table if not exists findings(job text, field text, revision text, data text, primary key(job,field));
create table if not exists revisions(id text primary key, job text unique, data text);
create table if not exists grants(revision text, action text, at text default current_timestamp,
                                   primary key(revision,action));
create table if not exists editions(id text primary key, revision text, files text);
create table if not exists active(id text);
create table if not exists desk(source text primary key, bindings text);
"""

@contextmanager
def db(root,write=False):
    with closing(sqlite3.connect(root/'research.sqlite3',timeout=15)) as c:
        c.row_factory=sqlite3.Row
        with c:
            c.execute('begin immediate' if write else 'begin')
            yield c

def current(c):
    return json.loads(c.execute('select data from snapshots join current using(id)').fetchone()[0])

def history(c,job,stage,detail):
    c.execute('insert into history(job,stage,detail) values(?,?,?)',(job,stage,encode(detail)))

def initialize(root):
    with closing(sqlite3.connect(root/'research.sqlite3')) as c:
        c.executescript(SCHEMA)

def watch_decisions(root, source, file, desk):
    """One explicitly selected Desk source. Consume private digests only. Fail closed on invalidation."""
    with db(root,True) as c:
        row=c.execute('select bindings from desk where source=?',(source,)).fetchone()
        old=json.loads(row[0]) if row else {}
        view=None
        try:
            if file:
                candidate=desk.live(file.parent.parent,file)
                require(candidate['synthetic'] is True and candidate['municipality']['code']==4100
                        and candidate['source']['doc']==source.split('@')[0],'Wrong Desk scope')
                view=candidate
        except Exception:
            history(c,None,'Desk source unavailable',source)
        delta=desk.changes(old,view)
        deps=desk.dependencies(view) if view else {}
        if old!=deps:
            c.execute('insert or replace into desk values(?,?)',(source,encode(deps)))
            invalid={k:v['revision'] for k,v in delta['invalidate'].items()}
            for link in delta['invalidate_prior']:
                invalid[link['id']]=link['revision']
            history(c,None,'private decision change',dict(delta,action='permission hold'))
            for job,key in c.execute("select id,scope from jobs where state!='invalidated'").fetchall():
                if any(invalid.get(k)==v for k,v in json.loads(key)['decisions'].items()):
                    invalidate(c,job,'Desk evidence or revision changed')
        return delta

def invalidate(c,job,reason):
    c.execute("update jobs set state='invalidated',reason=? where id=?",(reason,job))
    history(c,job,'invalidated',reason)

def projection(x):
    return {k:v for k,v in x.items() if k!='metadata'} if x else None

def binding(s,keys):
    return {k:digest(projection(s['objects'].get(k))) for k in sorted(keys)}

def affected(objects,seed):
    found=set(seed)
    while True:
        linked={k for k,v in objects.items() if set(v.get('uses',())) & found}
        if linked<=found:
            return found
        found |= linked

def changed(a,b):
    if not b or b.get('withdrawn'):
        return 'withdrawn'
    if not a:
        return {'decision':'new verified decision','source':'new historical original' if b.get('historical')
                else 'new original'}.get(b['kind'],'new reviewed content')
    if projection(a)==projection(b):
        return 'metadata only'
    if a.get('rights')!=b.get('rights'):
        return 'permission change'
    if a.get('sha')!=b.get('sha') or a.get('evidence')!=b.get('evidence'):
        return 'changed evidence'
    if a.get('role')!=b.get('role') or a.get('classification')!=b.get('classification'):
        return 'reclassification'
    if a.get('terms')!=b.get('terms'):
        return 'enriched discovery'
    return 'revised decision' if b['kind']=='decision' else 'changed reviewed content'

def permitted(item,*rights):
    return bool(item and not item.get('withdrawn') and item.get('available',True)
                and all(item.get('rights',{}).get(r) is True for r in rights))


def seal(c,rev):
    row=c.execute("select data from revisions where id=?",(rev,)).fetchone()
    require(row and digest(json.loads(row[0]))==rev,'Unknown or damaged revision')
    return json.loads(row[0])

def validate_revision(c,revision,contract):
    from . import shared
    layer=_reviewed_history(c,revision,contract)
    scope=json.loads(c.execute('select scope from jobs where id=?',(layer['job'],)).fetchone()[0])
    shared.validate(c,scope,layer)
    return layer

def _reviewed_history(c,revision,contract):
    # Reuse requires both the sealed material and its review records, including
    # any ancestor that supplied an unchanged unit. Withdrawals are handled separately.
    seen=set()
    while revision:
        require(revision not in seen,'Circular revision')
        seen.add(revision)
        layer=seal(c,revision)
        job=c.execute('select scope,snapshot from jobs where id=?',(layer['job'],)).fetchone()
        require(job and layer['contract']==contract and layer['snapshot']==job['snapshot'],'Changed research rules')
        scope=json.loads(job['scope'])
        require(digest([4100,scope])==layer['job'] and scope['parent']==layer['parent'] and
                scope['contract']==contract and scope['objective']==layer['objective'] and
                scope.get('workflow')=='investigation','Different parent workflow')
        snap=c.execute('select data from snapshots where id=?',(layer['snapshot'],)).fetchone()
        require(snap and digest(json.loads(snap[0]))==layer['snapshot'],'Changed snapshot')
        rows=list(c.execute('select field,data,revision from findings where job=?',(layer['job'],)))
        require({k:h for k,data,h in rows}==layer['reviews'] and
                all(digest(json.loads(data))==h for k,data,h in rows),'Stale review evidence')
        if len(seen)==1:
            result=layer
            validate_evidence(layer)
            for item in layer['objects'].values():
                for tag,ref in item.get('qualification_reviews',{}).items():
                    record=c.execute('select data,revision from findings where job=? and field=?',
                                     (item['review_job'],ref['field'])).fetchone()
                    require(record and record['revision']==ref['revision']==digest(json.loads(record['data'])),
                            'Missing source qualification review')
                    review=json.loads(record['data'])
                    require(review['phase']=='qualification' and review['final'] and
                            all(review[role]['unaffected'] and review[role]['binding']==item['restrictions'][tag]
                                for role in ('initial','independent')),'Uncleared source qualification')
        revision=layer['parent']
    return result

def restriction_bindings(units,observations):
    """A new qualification, even of the same type, changes the review binding."""
    result={}
    for sha,n in {(u['sha'],u['physical']) for u in units}:
        d='d'+digest(['document',sha])[:16]
        relevant=[v for v in observations.get(d,[]) if v['scope']=='document' or v['physical']==n]
        if relevant:
            result[d+':'+str(n)]=digest([sha,n,sorted(digest(v) for v in relevant)])
    return result

def validate_evidence(layer):
    """Recheck the same passage boundary at sealing, reuse and edition construction."""
    units,needs=layer['units'],layer['requires']
    eligible=set()
    warnings={}
    for h,state in layer['coverage'].items():
        for n,reading in state.get('passages',{}).items():
            for x in reading.get('limitations',[]):
                warnings.setdefault('d'+digest(['document',h])[:16],[]).append(dict(physical=int(n),**x))
            require(reading['complete']==(not any(reading.get(k) for k in ('held','issues','uncovered','withheld','limitations'))),
                    'Unresolved evidence marked complete')
            require(reading['complete']==(int(n) in state['translated']) and
                    reading['complete']!=(int(n) in state.get('incomplete',[])),
                    'Inconsistent passage coverage')
            require(not (set(reading['eligible']) & set(reading['withheld'])) and
                    all(k in units and (units[k]['sha'],units[k]['physical'])==(h,int(n))
                        for k in reading['eligible']),'Unbound passage')
            eligible.update(reading['eligible'])
        require(not state.get('incomplete') or layer['verification']=='partial','Partial coverage lost')
    require(eligible==units.keys()==needs.keys() and all(
            k==u['id']==digest({f:v for f,v in u.items() if f!='id'}) and set(needs[k])<=eligible
            for k,u in units.items()),'Ineligible or changed reading')
    for item in layer['objects'].values():
        support=set(item['support'])
        require(all(units.get(u['id'])==u and set(needs[u['id']])<=support for u in item['evidence']),
                'Unsupported passage or missing context')
        expected=restriction_bindings(item['evidence'],warnings)
        require(item.get('restrictions',{})==expected and expected.keys()==item.get('qualification_reviews',{}).keys(),
                'Unreviewed source qualification')
        for tag,ref in item.get('qualification_reviews',{}).items():
            require(ref['field'].endswith('/'+tag) and (item['review_job']!=layer['job'] or
                    layer['reviews'].get(ref['field'])==ref['revision']),'Unbound qualification decision')
    validate_dependencies(layer['objects'])

def validate_dependencies(graph):
    done=set()
    def visit(k,path):
        if k in done:
            return
        require(k not in path,'Circular research support')
        x=graph[k]
        require(x['id']==k and digest({a:b for a,b in x.items() if a!='revision'})==x['revision']
                and x['support'] and {u['id'] for u in x['evidence']}==set(x['support']),'Damaged research object')
        for j,rev in x.get('claims',{}).items():
            require(j in graph and graph[j]['revision']==rev,'Broken claim revision')
            visit(j,path|{k})
        if x['kind']=='answer':
            require(x['claims'] and {u for j in x['claims'] for u in graph[j]['support']}==set(x['support']),
                    'Unbound answer')
        done.add(k)
    for k in graph:
        visit(k,set())

def source_slice(snapshot):
    """Blind enrolment happens before handles, order, count, searches or task hashes exist."""
    excluded=set(snapshot.get('excluded_families',()))
    sources=[x for x in snapshot['objects'].values() if x['kind']=='source']
    # Even aliases with conflicting family tags must not reopen withheld bytes.
    excluded.update(x['sha'] for x in sources if x.get('excluded') or x.get('derived'))
    while True:
        linked={k for x in sources for k in (x['sha'],x.get('family',x['sha']))
                if excluded.intersection((x['sha'],x.get('family',x['sha'])))}
        if linked<=excluded:
            break
        excluded.update(linked)
    allowed={}
    for x in sources:
        if (not permitted(x,'inspect','research','model') or x.get('derived') or x.get('excluded')
                or x['sha'] in excluded):
            continue
        entry={f:x[f] for f in ('kind','sha','grant','rights','publisher_date','publisher','observed_on') if f in x}
        require(x['sha'] not in allowed or allowed[x['sha']]==entry,'Conflicting duplicate source')
        allowed[x['sha']]=entry
    return allowed

def changes(old,new):
    """Compare authority objects without asserting that a missing feed is a withdrawal."""
    result=[]
    for key in sorted(set(old)|set(new)):
        a,b=old.get(key),new.get(key)
        if a==b:
            continue
        cause=changed(a,b) if b else 'unavailable'
        terms=set((a or {}).get('terms',()))|set((b or {}).get('terms',()))
        hard=affected(old,[key])|affected(new,[key])
        lead={k for k,v in new.items() if terms.intersection(v.get('terms',()))}
        result.append(dict(id=key,cause=cause,confirmed=sorted(hard),potential=sorted(affected(new,lead)-hard)))
    return result

def observe(root,snapshot):
    require(snapshot['city']==4100 and type(snapshot['synthetic']) is bool and snapshot['horizon'],
            'Invalid research scope')
    key=digest(snapshot)
    with db(root,True) as c:
        row=c.execute('select id from current').fetchone()
        if row and row[0]==key:
            return []
        old=current(c)['objects'] if row else {}
        delta=changes(old,snapshot['objects'])
        c.execute('insert or ignore into snapshots values(?,?)',(key,encode(snapshot)))
        c.execute('delete from current')
        c.execute('insert into current values(?)',(key,))
        for job,raw in c.execute("select id,scope from jobs where state not in ('invalidated','submission_unknown')").fetchall():
            scope=json.loads(raw)
            if binding(snapshot,scope['bindings'])!=scope['bindings']:
                invalidate(c,job,'Consumed input or permission changed')
        history(c,None,'observed',dict(snapshot=key,delta=delta))
        return delta

def plan(root,objective,mode='A',parent=None,targets=(),limits=None,*,investigation=False,checked_sources=None):
    """Plan after observe(). Only a separate explicit run can dispatch work."""
    from .contracts import LIMITS,CONTRACT,DEFINITION
    require(mode in ('A','B','target') and bool(parent)==(mode=='B') and objective.strip() and len(objective)<=800,
            'Need a neutral objective and the correct sealed parent')
    caps={**LIMITS,**(limits or {})}
    from .qualification import OBJECTIVE,check_limits
    with db(root,True) as c:
        c.execute('insert or ignore into contracts values(?,?)',(CONTRACT,encode(DEFINITION)))
        require(c.execute('select body from contracts where id=?',(CONTRACT,)).fetchone()[0]==encode(DEFINITION),
                'Damaged contract')
        snap=current(c)
        check_limits(caps,paired=investigation and mode in ('A','B') and objective==OBJECTIVE
                     and not targets and snap['synthetic'] is False and bool(snap.get('catalogue')))
        authority=source_slice(snap)
        if parent:
            prior=validate_revision(c,parent,CONTRACT) if investigation else seal(c,parent)
            require('checked_sources' not in prior,'Private source authority cannot be inherited by another case')
            if investigation:
                require(prior.get('workflow')=='investigation' and prior['objects'] and
                        prior.get('verification') in ('verified','partial'),'Unverified parent')
            require(prior['objective']==objective and prior['synthetic']==snap['synthetic'] and prior['contract']==CONTRACT,'Different parent scope')
            old=json.loads(c.execute('select data from snapshots where id=?',(prior['snapshot'],)).fetchone()[0])
            delta=[r for r in changes(old['objects'],snap['objects']) if r['cause']!='metadata only']
        else:
            delta=[]
        keys=set(targets)|{x['id'] for x in delta}
        require(set(targets)<=snap['objects'].keys(),'Unknown operator selection')
        relevant=affected(snap['objects'],keys)
        for r in delta:
            relevant.update(r['potential'])
        while True:
            more={j for i in relevant for j in snap['objects'].get(i,{}).get('uses',())}-relevant
            if not more:break
            relevant|=more
        if mode=='A':
            relevant=set()
        if mode=='target':
            require(targets,'Select a source, issue, question, event, relationship or verified record')
        approved={i:x['revision'] for i,x in snap['objects'].items() if i in relevant and
                  x['kind']=='decision' and x.get('reviewed') and permitted(x,'research','model')}
        scope=dict(mode=mode,catalogue=snap.get('catalogue'),objective=objective,parent=parent,limits=caps,contract=CONTRACT,
                   decisions=approved,bindings=binding(snap,relevant),targets=sorted(targets) if mode!='A' else [],
                   inventory=digest(authority),changes=delta,horizon=snap['horizon'],synthetic=snap['synthetic'])
        if parent and prior.get('workflow')=='investigation':
            require(investigation,'Agent-led parent requires agent-led continuation')
        if investigation:
            scope['workflow']='investigation'
            if mode!='A':
                # Relevant decision references only. The source and the reviewed
                # Desk revision must both remain permitted before each use.
                scope['decisions'].update({k:v for x in (prior['objects'].values() if parent else [])
                    for k,v in x.get('decisions',{}).items() if snap['objects'].get(k,{}).get('revision')==v
                    and snap['objects'][k].get('reviewed') and permitted(snap['objects'][k],'research','model')})
                scope['bindings'].update(binding(snap,scope['decisions']))
            if parent and old['horizon']!=snap['horizon']:
                scope['changes'].append(dict(id='',cause='coverage cutoff',confirmed=[],potential=[]))
                keys.add('')
        if checked_sources:
            from . import shared
            scope['checked_sources']=shared.bind(root,snap,scope,checked_sources)
        job=digest([4100,scope])
        if not authority:
            state='permission hold'
        elif any(k not in snap['objects'] for k in relevant) and not parent:
            state='missing evidence'
        elif parent and not keys:
            state='no semantic work'
        else:
            state='queued'
        if c.execute('insert or ignore into jobs values(?,?,?,?,?)',
                     (job,digest(snap),encode(scope),state,'')).rowcount:
            history(c,job,state,scope)
        return job

def control(root,job,command):
    with db(root,True) as c:
        state=c.execute('select state from jobs where id=?',(job,)).fetchone()[0]
        require(command in ('pause','resume','cancel'),'Unknown command')
        if command=='resume':
            require(state=='paused','No safe paused job')
            next_state='queued'
        else:
            require(state in ('queued','paused','running'),'Inactive job')
            next_state='cancelled' if command=='cancel' else 'paused'
        c.execute('update jobs set state=? where id=?',(next_state,job))
        history(c,job,command,dict(previous=state))

def status(root,job):
    with db(root) as c:
        row=dict(c.execute('select * from jobs where id=?',(job,)).fetchone())
        row['scope']=json.loads(row['scope'])
        turns=list(c.execute('select state,usage from turns where job=?',(job,)))
        row['turns']=len(turns)
        values=[json.loads(x['usage'] or 'null') for x in turns]
        tokens=[v['totalTokens'] for v in values if isinstance(v,dict) and type(v.get('totalTokens'))==int
                and v['totalTokens']>=0 and not v.get('provisional')]
        row['tokens']=sum(tokens)
        row['unknown_usage']=len(turns)-len(tokens)
        row['review_status']='validation_incomplete' if row['state'] in ('failed','partial','submission_unknown',
            'invalidated','cancelled','held') else 'validation_not_run' if not turns else row['state']
        return row
