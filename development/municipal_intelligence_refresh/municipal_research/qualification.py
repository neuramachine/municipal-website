"""Two-snapshot qualification. No authenticating, dispatch, answer or evaluator imports."""
from datetime import date
from hashlib import sha256
import json
from .contracts import digest,encode,require,CONTRACT,LIMITS,navigation
from .evidence import PROCESS,Inventory,RENDER
from .ledger import current,seal,source_slice,history

OBJECTIVE='Investigate Gamla School in Katzrin from the available original records through the stated cutoff. What changed for families, what can be verified, and what remains open?'

# Planning ceiling only. Normal jobs keep LIMITS. Both signed scopes bind the same
# chosen values, including the unchanged packet and per-turn constraints.
CEILING=dict(LIMITS,turns=70,tokens=450000,seconds=7200,documents=16,pages=128,
             image_views=256,depth=8)

def check_limits(caps,*,paired):
    maximum=CEILING if paired else LIMITS
    require(set(caps)==set(maximum) and all(type(n) is int and 0<n<=maximum[k] for k,n in caps.items()),
            'Invalid or expanded limits')

def inventory(root,rows,cutoff,*,exclude=(),previous=None,synthetic=False):
    """Operator-side authoring from a vetted register. Keep the register and exclusions outside this root."""
    limit=date.fromisoformat(cutoff)
    grants=json.loads((root/'permissions.json').read_bytes())
    denied=set(exclude)
    records={}
    for r in rows:
        require(r['city']==4100 and r['family'] and r['publisher'] and type(r['original']) is bool,
                'Missing publisher, family or authority')
        h=r['sha']
        if not r['original'] or r['family'] in denied or h in denied:
            denied.add(h)
        if h in records:
            require(all(records[h].get(k)==r.get(k) for k in
                        ('publisher','publisher_date','observed_on','family','original','paid')),
                    'Conflicting duplicate metadata')
        records[h]=r
    # Propagate the exclusion across publisher duplicates, mirrors and related originals.
    families={v['family'] for h,v in records.items() if h in denied and v['original']}
    docs={}
    for h,r in sorted(records.items()):
        if h in denied or r['family'] in families or not r['original'] or r.get('paid') is not False:
            continue
        # A file observed in the approved dated archive may lack a publication
        # date. Never report retrieval, fiscal or meeting dates as publication.
        published=r['publisher_date']
        observed=r.get('observed_on')
        require(published or observed,'No dated evidence of availability')
        if any(date.fromisoformat(s)>limit for s in (published,observed) if s is not None):
            continue
        g=grants.get(h)
        if not g or g['city']!=4100 or not all(g['uses'].get(u) is True for u in PROCESS):
            continue
        require(not any(g.get('pages',{}).get(u) is not None for u in PROCESS),
                'Qualification requires full original access without curated page hints')
        docs[h]=dict(kind='source',sha=h,publisher_date=r['publisher_date'],publisher=r['publisher'],
                     rights=g['uses'],grant=digest(g))
        if observed:
            docs[h]['observed_on']=observed
    require(docs and set(docs)==set(grants),'Only separately permitted enrolled originals in this workspace')
    require({p.name for p in root.glob('*.pdf')}=={h+'.pdf' for h in docs},'Unexpected original in worker bank')
    snapshot=dict(city=4100,synthetic=synthetic,horizon=cutoff,objects=docs)
    fresh=dict(docs)
    cache={}
    if previous:
        old=previous['objects']
        require(previous['synthetic']==synthetic and previous['horizon']==cutoff and
                len(docs)==len(old)+1 and all(docs.get(h)==x for h,x in old.items()),'Expected one new original')
        fresh={h:x for h,x in docs.items() if h not in old}
        added,=fresh.values()
        added['historical']=True
        cache=load_catalogue(root,previous)
        for h in old:
            require(sha256((root/(h+'.pdf')).read_bytes()).hexdigest()==h,'Prior original drift')
    inv=Inventory(root,dict(snapshot,objects=fresh))
    for handle,x in inv.docs.items():
        state=inv.state[handle]
        cache[x['sha']]=dict(pages=state['total'],words=inv.text[handle],grant=x['grant'])
    require(len(cache)==len(docs),'Incomplete inventory')
    return save_catalogue(root,snapshot,cache)

def save_catalogue(root,snapshot,cache):
    require(set(cache)==set(source_slice(snapshot)),'Unexpected locator membership')
    data=dict(renderer=RENDER,investigation=navigation.VERSION,inventory=digest(source_slice(snapshot)),entries=cache)
    key=digest(json.loads(encode(data)))
    file=root/(key+'.locators')
    if not file.exists():
        with file.open('x') as f:
            f.write(encode(data))
    snapshot=dict(snapshot,catalogue=key)
    load_catalogue(root,snapshot)
    return snapshot

def load_catalogue(root,snap,*,search_only=False):
    path=root/(snap['catalogue']+'.locators')
    require(path.resolve()==path,'Unexpected locator path')
    data=json.loads(path.read_bytes())
    require(digest(data)==snap['catalogue'] and data['renderer']==RENDER and
            data['inventory']==digest(source_slice(snap)),'Locator inventory changed')
    require(data.get('investigation')==navigation.VERSION or (search_only and 'investigation' not in data),
            'Different locator version. Rebuild from permitted originals.')
    return data['entries']

def plan(root,parent=None,limits=None):
    # This is planning only. Actual dispatch still requires the signed per-job permit.
    from . import ledger
    return ledger.plan(root,OBJECTIVE,'B' if parent else 'A',parent,limits=limits,investigation=True)

def pair(scope,profile):
    return digest([4100,scope['objective'],scope['horizon'],scope['limits'],scope.get('workflow'),CONTRACT,profile])

def guard(c,root,job,scope,grant):
    snap=current(c)
    mode=scope['mode']
    check_limits(scope['limits'],paired=True)
    require('checked_sources' not in scope and scope.get('workflow')=='investigation' and mode in ('A','B') and scope['objective']==OBJECTIVE and snap.get('catalogue') and scope['catalogue']==snap['catalogue'] and
            not scope['decisions'] and not scope['targets'] and not snap['synthetic'] and
            grant['pair']==pair(scope,grant['profile']),'Different qualification case')
    load_catalogue(root,snap)
    previous={json.loads(x)['mode']:(j,json.loads(x)['pair']) for j,x in c.execute(
        "select job,detail from history where stage='qualification'")}
    require(mode not in previous or previous[mode]==(job,grant['pair']),'Duplicate qualification')
    if mode=='A':
        require(not scope['parent'] and not scope['changes'],'Unblinded reconstruction')
    else:
        from .ledger import validate_revision
        prior=(validate_revision(c,scope['parent'],CONTRACT) if scope.get('workflow')=='investigation'
               else seal(c,scope['parent']))
        require(prior.get('workflow')==scope.get('workflow') and
                prior.get('verification','verified')=='verified','Incomplete or incompatible parent')
        old=json.loads(c.execute('select data from snapshots where id=?',(prior['snapshot'],)).fetchone()[0])
        require(previous.get('A')==(prior['job'],grant['pair']) and prior['objects'] and
                prior['parent'] is None and prior['disposition']=='change' and
                len(scope['changes'])==1 and scope['changes'][0]['cause']=='new historical original' and
                len(old['objects'])+1==len(snap['objects']) and
                all(snap['objects'].get(h)==x for h,x in old['objects'].items()),'Invalid parent or arrival')
        reviews={k:digest(json.loads(x)) for k,x in c.execute('select field,data from findings where job=?',(prior['job'],))}
        require(reviews==prior['reviews'],'Parent reviews changed')
    if mode not in previous:
        history(c,job,'qualification',dict(pair=grant['pair'],mode=mode))
