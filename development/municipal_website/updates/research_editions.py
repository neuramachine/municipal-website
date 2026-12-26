"""Immutable review-bound pairs in a private research workspace, no production admission."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from inputs import check,read,encode,sha,digest
import research_knowledge as knowledge
import research_targets as targets

def propose(root,revision,base_hash,edits):
    """Freeze a specific parent, target rows and proposed object revisions before either approval."""
    with db(root,True) as c:
        proposal=seal(c,revision)
        base=read(root/'website.json')
        check(proposal['synthetic'] and digest(base)==base_hash and edits,'Wrong parent')
        active=c.execute('select id from active').fetchone()
        parent=active[0] if active else None
        site=base['timeline']
        if parent:
            select(c,root,parent)
            earlier=c.execute('select revision,files from editions where id=?',(parent,)).fetchone()
            check(earlier[0]==proposal['parent'],'Different research lineage')
            site=read(root/parent/'timeline.json')
            previous=json.loads(earlier[1])['settings'].get('targets',{})
            check(all(k in edits and edits[k]['id']==v['id'] for k,v in previous.items()),'Missing previous target')
        for k,spec in edits.items():
            check(spec['before']==digest(targets.row(site,spec['id'])) and
                  spec['revision']==proposal['objects'][k]['revision'],'Stale object')
        plan=dict(base=base_hash,parent=parent,targets=edits)
        c.execute('create table if not exists web_changes(revision text primary key,plan text)')
        c.execute('insert or ignore into web_changes values(?,?)',(revision,encode(plan)))
        check(c.execute('select plan from web_changes where revision=?',(revision,)).fetchone()[0]==encode(plan),
              'Conflicting target review')
        history(c,proposal['job'],'proposed website changes',plan)
        return digest(plan)

def plan_for(c,revision):
    if c.execute("select 1 from sqlite_master where name='web_changes'").fetchone():
        row=c.execute('select plan from web_changes where revision=?',(revision,)).fetchone()
        if row:
            return json.loads(row[0])
    return {}

from municipal_research.ledger import db,current,history,seal,permitted,source_slice
from municipal_research.contracts import CONTRACT
from municipal_research.evidence import original,verify

def bindings(c,root,revision):
    proposal=seal(c,revision)
    check(proposal['synthetic'] and (root/'.exercise').is_file(),'Genuine preview not authorized')
    if proposal.get('workflow')=='investigation':
        from municipal_research.ledger import validate_revision
        validate_revision(c,revision,CONTRACT)
    # Confirm every review in the chain, including the unchanged objects of the earlier edition.
    layer=proposal
    while layer:
        spec=c.execute('select body from contracts where id=?',(layer['contract'],)).fetchone()
        check(spec and digest(json.loads(spec[0]))==layer['contract']==CONTRACT,'Changed research rules')
        saved={f:digest(json.loads(x)) for f,x in c.execute('select field,data from findings where job=?',(layer['job'],))}
        check(saved==layer['reviews'],'Stale review evidence')
        layer=seal(c,layer['parent']) if layer['parent'] else None
    base=read(root/'website.json')
    plan=plan_for(c,revision)
    if plan:
        check(digest(base)==plan['base'],'Parent content changed')
        base['plan']=plan
    snap=current(c)
    for obj in proposal['objects'].values():
        for k,v in obj.get('decisions',{}).items():
            d=snap['objects'].get(k)
            check(permitted(d,'research','model') and d.get('reviewed') and d['revision']==v and
                  d['kind']=='decision','Changed decision evidence')
    bank={x['sha']:x for x in snap['objects'].values() if x['kind']=='source'}
    bank.update(base['retained'])
    used=set(base['retained'])|{u['sha'] for x in proposal['objects'].values() for u in x['evidence']}
    check(used<=bank.keys() and used-base['retained'].keys()<=source_slice(snap).keys(),'Source unavailable')
    frozen=json.loads(c.execute('select data from snapshots where id=?',(proposal['snapshot'],)).fetchone()[0])
    check(digest(frozen)==proposal['snapshot'],'Changed snapshot')
    frozen_sources={x['sha']:x for x in frozen['objects'].values() if x['kind']=='source'}
    for h in used-base['retained'].keys():
        fields=('grant','rights','publisher_date','publisher','evidence')
        if proposal.get('workflow')!='investigation':
            fields+=('role',)
        check(all(bank[h].get(k)==frozen_sources[h].get(k) for k in fields),'Changed source binding')
    sources={h:bank[h] for h in sorted(used)}
    binding=digest([revision,digest(base),{h:(v['grant'],None if proposal.get('workflow')=='investigation'
                                                    else v.get('role'),v.get('evidence'))
                    for h,v in sources.items()},knowledge.FORMAT,sha(Path(targets.__file__)),sha(Path(knowledge.__file__)),sha(Path(__file__))])
    return binding,proposal,base,sources

def approve(root,revision,expected,action):
    check(action in ('editorial','include','revoke'),'Unsupported action')
    with db(root,True) as c:
        binding,_,_,_=bindings(c,root,revision)
        check(binding==expected,'Different proposal')
        previous={x[0] for x in c.execute('select action from grants where revision=?',(binding,))}
        check('revoke' not in previous and (action!='include' or 'editorial' in previous),'Inactive grant')
        c.execute('insert or ignore into grants(revision,action) values(?,?)',(binding,action))
        history(c,None,'exercise '+action,dict(binding=binding,revision=revision))

def checked(c,root,revision):
    binding,proposal,base,sources=bindings(c,root,revision)
    grants={x[0] for x in c.execute('select action from grants where revision=?',(binding,))}
    check(grants=={'editorial','include'},'Missing or revoked approval')
    for h in base['retained']:
        original(root,sources[h],'inspect','display','include')
    for h,item in sources.items():
        original(root,item,'inspect',pages=[])
    for x in proposal['objects'].values():
        for u in x['evidence']:
            item=sources[u['sha']]
            check(item['grant']==u['grant'],'Changed permission')
            check(permitted(item,'inspect'),'Source withdrawn')
    return binding,proposal,base,sources

def select(c,root,key):
    row=c.execute('select revision,files from editions where id=?',(key,)).fetchone()
    check(row,'Unknown edition')
    binding,proposal,base,sources=checked(c,root,row['revision'])
    spec=json.loads(row['files'])
    check(digest(spec)==key and spec['binding']==binding and all(
        sha(root/key/name)==h for name,h in spec['files'].items()),'Edition drift')
    return sources

def resolve(c,root,side,*uses):
    if side=='active':
        key=c.execute('select id from active').fetchone()[0]
    else:
        key=side
    sources=select(c,root,key)
    if 'display' in uses:
        approved=read(root/key/'timeline.json')['source_copies']
        sources={h:x for h,x in sources.items() if h in approved}
        for item in sources.values():
            original(root,item,'inspect','display','include')
    return key,sources

def activate(c,root,key):
    select(c,root,key)
    c.execute('delete from active')
    c.execute('insert into active values(?)',(key,))
    history(c,None,'active preview pair',key)

def build(root,revision):
    with db(root,True) as c:
        binding,proposal,base,sources=checked(c,root,revision)
        if proposal.get('workflow')=='investigation':
            active=c.execute('select id from active').fetchone()
            if active and c.execute('select 1 from editions where id=? and revision=?',
                                    (active[0],revision)).fetchone():
                select(c,root,active[0])
                return active[0]
            if active:
                check(c.execute('select revision from editions where id=?',(active[0],)).fetchone()[0]
                      ==proposal['parent'],'Different active parent')
        prior=c.execute('select id from editions where revision=?',(proposal['parent'],)).fetchone()
        if prior:
            previous=json.loads(c.execute('select files from editions where id=?',(prior[0],)).fetchone()[0])
            check(digest(previous)==prior[0] and all(sha(root/prior[0]/name)==h
                  for name,h in previous['files'].items()),'Predecessor file drift')
        plan=base.get('plan',{})
        if plan:
            active=c.execute('select id from active').fetchone()
            if active and c.execute('select 1 from editions where id=? and revision=?',
                                    (active[0],revision)).fetchone():
                select(c,root,active[0])
                return active[0]
            check((active[0] if active else None)==plan['parent'],'Parent replaced before build')
            if active:
                select(c,root,active[0])
                prior=active
        elif prior:
            check(not plan_for(c,proposal['parent']),'Targeted revision required')
        with TemporaryDirectory(dir=root) as stage:
            folder=Path(stage)
            for u in proposal['units'].values():
                if u['sha'] in sources:
                    verify(root,sources[u['sha']],u,'inspect')
            settings=knowledge.prepare(folder,base['timeline'],base['presentation'],proposal['objects'],
                                       base['placements'],sources,root/prior[0] if prior else None,plan)
            site=read(folder/'timeline.json')
            check(site['records']==base['timeline']['records'],'Unexpected decision write')
            for key,x in proposal['objects'].items():
                if x['kind']!='alias' and key in settings['objects']:
                    hits=knowledge.retrieve(root,folder,sources,x['subject'],kind=x['kind'])
                    check(any(h['item']['id']==key for h in hits),'Lost knowledge object')
            spec=dict(binding=binding,revision=revision,preview_only=True,resident_scope_approved=False,
                      settings=settings,files={f.name:sha(f) for f in folder.iterdir()})
            key=digest(spec)
            if not (root/key).exists():
                folder.rename(root/key)
            c.execute('insert or ignore into editions values(?,?,?)',(key,revision,encode(spec)))
            activate(c,root,key)
    return key

def rollback(root,key):
    with db(root,True) as c:
        activate(c,root,key)

def lookup(root,side,query,**options):
    with db(root) as c:
        key,sources=resolve(c,root,side,'index')
        hits=knowledge.retrieve(root,root/key,sources,query,**options)
        select(c,root,key)
        return dict(edition=key,hits=hits)
