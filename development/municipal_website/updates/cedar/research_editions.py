"""Two immutable projections, one guarded pointer. All grants here are exercise-only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from cedar import research_knowledge as knowledge
from inputs import check, digest, encode, read, sha
from municipal_research.cedar import ledger
from municipal_research.cedar.evidence import original

BASE='baseline'
def reviewed(c,revision):
    if revision==BASE:
        row=c.execute('select data from snapshots order by rowid limit 1').fetchone()
        baseline=json.loads(row[0])
        scope={'bindings':ledger.binding(baseline,baseline['objects']),'contract':ledger.CONTRACT}
        data=None
    else:
        row=c.execute("select revisions.data from revisions join jobs on jobs.id=revisions.job "
                      "where revisions.id=? and jobs.state='proposed'",(revision,)).fetchone()
        check(row is not None,'Stale proposal')
        data=json.loads(row[0])
        check(digest(data)==revision,'Revision drift')
        found={x['field']:digest(json.loads(x['data'])) for x in c.execute(
            'select * from findings where job=?',(data['job'],))}
        check(found==data['findings'],'Review changed')
        scope=data['scope']
    snap=ledger.current(c)
    check(ledger.valid(snap,scope),'Stale dependencies')
    objects={k:snap['objects'][k] for k in scope['bindings']}
    # Unrelated issues pass through the retained edition without entering the investigation.
    parent=json.loads(c.execute('select data from snapshots order by rowid limit 1').fetchone()[0])
    for k,item in parent['objects'].items():
        if item['kind']=='issue' and k not in objects:
            objects[k]=item
    return data,objects

def permissions(root,objects,*uses):
    for x in objects.values():
        if x['kind']=='source':
            original(root,x,*uses)

def grant(root,revision,action):
    check(revision!=BASE and action in ('editorial','include'),'Invalid grant')
    with ledger.db(root,True) as c:
        data,objects=reviewed(c,revision)
        permissions(root,objects,'inspect','display','index')
        if action=='include':
            check(c.execute("select 1 from grants where revision=? and action='editorial'",(revision,)).fetchone(),
                  'Editorial signoff needed')
        c.execute('insert or ignore into grants(revision,action) values(?,?)',(revision,action))
        ledger.history(c,data['job'],'simulated '+action,revision)

def eligible(c,root,revision,*uses):
    data,objects=reviewed(c,revision)
    if data:
        check({x[0] for x in c.execute('select action from grants where revision=?',(revision,))}
              =={'editorial','include'},'Exact grants missing')
    permissions(root,objects,*uses)
    return data,objects

def select(c,root,key,*uses):
    row=c.execute('select * from editions where id=?',(key,)).fetchone()
    check(row,'Unknown edition')
    spec=json.loads(row['files'])
    check(digest([row['revision'],spec])==key and all(sha(root/key/k)==v for k,v in spec.items()),'Changed edition')
    _,objects=eligible(c,root,row['revision'],*uses)
    return objects

def activate(c,root,key):
    select(c,root,key,'inspect','display','index')
    c.execute('delete from active')
    c.execute('insert into active values(?)',(key,))
    ledger.history(c,None,'active pair',key)

def build(root,revision):
    with ledger.db(root,True) as c:
        data,objects=eligible(c,root,revision,'inspect','display','index')
        with TemporaryDirectory(dir=root) as stage:
            folder=Path(stage)
            files=knowledge.build(folder,root,objects,data)
            key=digest([revision,files])
            packet=knowledge.retrieve(root,folder,objects,objects['approval']['account'])[0]
            site=read(folder/'timeline.json')
            evidence={(x['doc'],x['physical']) for x in packet['evidence']}
            refs={(site['source_copies'][e['source']['sha']],p) for k in site['questions'][0]['citations']
                  for e in [site['events'][k]] for p in e['pages']}
            check(evidence==refs,'Answer and retrieval use different originals')
            if not (root/key).exists():
                folder.rename(root/key)
            c.execute('insert or ignore into editions values(?,?,?)',(key,revision,encode(files)))
            activate(c,root,key)
    return key

def rollback(root):
    with ledger.db(root,True) as c:
        key=c.execute('select id from editions where revision=?',(BASE,)).fetchone()[0]
        activate(c,root,key)
        return key

def resolve(c,root,side,*uses):
    check(side in ('retained','candidate','active'),'Invalid selection')
    if side=='active':
        key=c.execute('select id from active').fetchone()[0]
    else:
        row=c.execute('select id from editions where (revision=?)=? order by rowid desc limit 1',
                      (BASE,side=='retained')).fetchone()
        check(row,'Edition unavailable')
        key=row[0]
    return key,select(c,root,key,*uses)

def lookup(root,side,query,**filters):
    with ledger.db(root) as c:
        key,objects=resolve(c,root,side,'inspect','index')
        return dict(edition=key,hits=knowledge.retrieve(root,root/key,objects,query,**filters))
