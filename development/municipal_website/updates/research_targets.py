"""Explicit backend revisions. Match IDs only. An uncertain match cannot activate a pair."""
from copy import deepcopy
from inputs import check,digest,CITY

def row(site,ident):
    candidates=[q for q in site['questions'] if q['id']==ident]
    if ident in site['events']:
        candidates.append(site['events'][ident])
    check(len(candidates)==1,'Missing or ambiguous target')
    obj=candidates[0]
    check(obj.get('city',CITY)==CITY and obj['issue'] in {i['id'] for i in site['issues'] if i['city']==CITY},
          'Outside municipality')
    return obj

def source_set(obj):
    sources=[dict(obj['source'],pages=obj['pages'])] if 'source' in obj else [
        s for part in obj['parts'] for s in part.get('sources',[])]
    return {(s.get('sha') or s['sha256'],n) for s in sources for n in s['pages']}

def apply(site,prior,graph,projected,plan):
    # The unedited site is a fresh projection over the frozen original. Rebind only reviewed destinations.
    changes={}
    withdrawn=set()
    targets=plan.get('targets',{})
    check(len({v['id'] for v in targets.values()})==len(targets),'Ambiguous target')
    ids={k:i for i,k in projected.items()}
    for k,spec in targets.items():
        ident,action=spec['id'],spec['action']
        check(action in ('confirm','extend','correct','evidence','withdraw') and spec['reason'].strip(),
              'Hold for target review')
        old=row(prior,ident)
        check(spec['before']==digest(old) and k in ids and spec['revision']==graph[k]['revision'],
              'Stale object or proposed revision')
        generated=ids[k]
        new=row(site,generated)
        event='heading' in old
        check(event==('heading' in new) and new['issue']==old['issue'] and
              (not event or not old.get('record')),'Mismatched issue or protected decision event')
        check(not any(i==ident and key!=k for i,key in projected.items()),'Colliding targets')
        changes[generated]=ident
        del projected[generated]
        if action=='withdraw':
            withdrawn.add(ident)
            continue
        removed=source_set(old)-source_set(new)
        check(removed=={tuple(p) for p in spec.get('retired',[])},'Missing or stale citation review')
        fields=('heading','body','observed','date_role') if event else ('title','answer')
        if action in ('confirm','evidence'):
            check(all(old[f]==new[f] for f in fields),'Unexpected visible change')
        if action=='confirm':
            check(source_set(old)==source_set(new),'Unreviewed change to support')
            replacement=deepcopy(old)
        elif event:
            update={f:new[f] for f in (*fields,'display_date','source','source_title','role','pages')}
            if source_set(old)==source_set(new):
                update.pop('source')
                update.pop('source_title')
            replacement=dict(old,**update)
        else:
            replacement=dict(old,title=new['title'],answer=new['answer'],parts=deepcopy(new['parts']))
            retained=[ref for ref in old['citations'] if ref not in spec.get('retired_events',[])]
            replacement['citations']=list(dict.fromkeys(retained+new['citations']))
            replacement['parts'][0]['refs']=replacement['citations'][:]
        projected[ident]=k
        if event:
            site['events'][ident]=replacement
        else:
            pos=next(i for i,q in enumerate(site['questions']) if q['id']==ident)
            site['questions'][pos]=replacement
            menus=[q for q in site['menu_questions'] if q['id']==ident and q['kind']=='question']
            check(len(menus)==1,'Ambiguous menu target')
            if menus[0]['title']!=replacement['title']:
                menus[0].update(title=replacement['title'],terms=replacement['title'])
    remove={k for k,v in changes.items() if k!=v}|withdrawn
    for k in remove:
        site['events'].pop(k,None)
    for name in ['questions','menu_questions']:
        site[name]=[q for q in site[name] if q['id'] not in remove]
    for q in site['questions']:
        for obj,field in [(q,'citations')]+[(p,'refs') for p in q['parts']]:
            if set(obj[field]) & changes.keys():
                obj[field]=list(dict.fromkeys(changes.get(v,v) for v in obj[field]))
            check(not withdrawn.intersection(obj[field]),'Referenced event requires a coordinated revision')
    for link in site.get('links',[]):
        check(not any(v in withdrawn for v in link.values() if isinstance(v,str)),'Unresolved issue link')
    return sorted(withdrawn)
