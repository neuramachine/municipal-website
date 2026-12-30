import json
from ..ledger import (db, current, initialize, watch_decisions, binding, history, affected, changed,
                      permitted, invalidate, projection)
from .contracts import CONTRACT, encode, digest, require

def valid(s,scope):
    return scope['bindings']==binding(s,scope['bindings']) and scope['contract']==CONTRACT

def scan(root,snapshot):
    """Freeze supplied observations. This function can never dispatch a worker."""
    require(snapshot['city']==4100 and snapshot['synthetic'] is True,'Wrong scope')
    key=digest(snapshot)
    new=snapshot['objects']
    with db(root,True) as c:
        last=c.execute('select id from current').fetchone()
        if last and last[0]==key:
            return []
        old=current(c)['objects'] if last else new
        c.execute('insert or ignore into snapshots values(?,?)',(key,encode(snapshot)))
        c.execute('delete from current')
        c.execute('insert into current values(?)',(key,))
        revisit={}
        for job,scope in c.execute("select id,scope from jobs where state!='invalidated'").fetchall():
            fields=json.loads(scope)['bindings']
            for name,h in binding(snapshot,fields).items():
                if h!=fields[name]:
                    revisit.setdefault(name,[]).extend(x[0] for x in c.execute(
                        'select revision from findings where job=?',(job,)))
            if not valid(snapshot,json.loads(scope)):
                invalidate(c,job,'Dependency changed')
        changes=[]
        for k in sorted(set(old)|set(new)):
            a,b=old.get(k),new.get(k)
            if a==b:
                continue
            trigger=changed(a,b)
            hard=affected(old,[k])|affected(new,[k])
            terms=set((a or {}).get('terms',[]))|set((b or {}).get('terms',[]))
            leads={i:sorted(terms.intersection(x.get('terms',[]))) for i,x in new.items()
                   if i not in hard and terms.intersection(x.get('terms',[]))}
            impacted=affected(new,leads)-hard
            scope=dict(trigger=trigger,source=k,revalidate=sorted(revisit.get(k,[])),confirmed=sorted(hard-{k}),leads=leads,
                       potential=sorted(impacted),contract=CONTRACT)
            state='queued'
            if trigger=='metadata only':
                state='no semantic work'
            elif not b or b.get('withdrawn') or not b.get('available',True):
                state='missing evidence'
            elif b['kind']=='source' and not permitted(b,'inspect','research','model'):
                state='permission hold'
            elif b['kind']=='decision' and not b.get('reviewed'):
                state='permission hold'
            elif trigger=='enriched discovery' and not leads:
                state='routing only'
            # Include prerequisites of every nominated endpoint. Never traverse a second speculative hop.
            keys=(hard|impacted)&set(new)
            while True:
                more={j for i in keys for j in new[i].get('uses',[])}-keys
                if not more:
                    break
                if more-set(new):
                    state='missing evidence'
                    break
                keys|=more
            objects={i:new[i] for i in keys}
            if state=='queued' and any(v['kind']=='source' and not permitted(v,'inspect','research','model')
                                       for v in objects.values()):
                state='permission hold'
            scope.update(bindings=binding(snapshot,keys),decisions={
                i:v['revision'] for i,v in objects.items() if v['kind']=='decision'},
                subject='known' if any(v['kind']=='issue' for v in objects.values()) else 'unknown subject')
            job=digest([4100,snapshot['horizon'],scope])
            if state=='queued':
                c.execute('insert or ignore into jobs values(?,?,?,?,?)',(job,key,encode(scope),state,''))
                state=c.execute('select state from jobs where id=?',(job,)).fetchone()[0]
            history(c,job,'scan',dict(scope,state=state))
            changes.append(dict(scope,state=state,job=job))
        if not last:
            history(c,None,'baseline',key)
        return changes
