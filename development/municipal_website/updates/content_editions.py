"""Cumulative private editions. Rebuild from immutable reviews, keep one pointer for both consumers."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import sqlite3
import time

from inputs import WORK, CITY, check, sha, read, ro, digest, encode, stamp
import content_jobs as jobs
import story_inbox as inbox
import story_preview as preview
import research_targets as targets
from municipal_research import permit
from municipal_research.stories import sources
from story_review import database,stored,job_info
from story_preview import knowledge

PORTS={'content-live':(32316,32317),'content-simulation':(32314,32315)}
POLICY='Private Katzrin proposals and offline answers'
KEYS=('timeline.json','study.json','knowledge.sqlite3','permissions.json','search.sqlite3','decisions.json')


def current(home):
    setup=jobs.settings(home)
    pointer=home/'current.json'
    if not pointer.exists():
        return dict(edition=setup['edition'],path=setup['seed'],seed=True)
    entry=read(permit.private(pointer))
    folder=home/'editions'/entry['edition']
    check(folder.parent==home/'editions' and len(entry['edition'])==64 and
          sha(permit.private(folder/'edition.json'))==entry['receipt'],'Different active content receipt')
    if 'export' in entry:
        pin=entry['export']
        check(isinstance(pin,str) and len(pin)==64 and all(c in '0123456789abcdef' for c in pin),
              'Invalid private export')
        manifest=permit.private(home/'exports'/pin/'manifest.json')
        pair=read(manifest)
        check(sha(manifest)==pin and pair['edition']==entry['edition'] and pair['receipt']==entry['receipt'],
              'Unpaired private export')
    return dict(edition=entry['edition'],path=str(folder),seed=False)


def history(home):
    entries=[]
    for path in sorted((home/'editions').glob('*/edition.json')):
        row=read(permit.private(path))
        entries.append({k:row[k]for k in ('edition','previous','created','counts','mode')})
    return sorted(entries,key=lambda r:r['created'],reverse=True)


def parent_for(identity):
    with ro(WORK/'updates.sqlite3')as db:
        row=db.execute("""select json_extract(result,'$.candidate.path') from scans
            where status='complete' and json_extract(result,'$.candidate.manifest')=? order by id desc limit 1""",
            (identity,)).fetchone()
    check(row,'Unknown private source version')
    parent=Path(row[0])
    check(parent.parent==WORK/'candidates' and parent.resolve()==parent and
          sha(parent/'release.json')==identity,'Changed source edition')
    return parent


def context(home,view,parent):
    folder=Path(view['path'])
    if view['seed']:
        seed=jobs.settings(home)
        info,_,_=preview.verify(folder,parent_for(seed['parent']),seed['parent'])
    else:
        info=verify(home,folder)[0]
    check(view['edition']==info['edition'],'Different earlier content')
    timeline=read(folder/'timeline.json')
    anchor=parent_for(info['parent'])
    if anchor!=parent:
        # Catalogue-only edits do not change the previous authored work.
        _,base,_=inbox.baseline(parent)
        prior=read(anchor/'site/resident/timeline.json')
        check(all(base[k]==prior[k] for k in ('issues','events','questions','records','links','menu_questions')),
              'Reconcile the changed Reader content before adding an update')
    return timeline


def read_batch(job):
    """Authenticate the job, blinded reviews, resolutions and previous navigation context."""
    folder=job/'review'
    root=job/'case'
    receipt=read(permit.private(folder/'replay.json'))
    intro=read(permit.private(job/'intake.json'))
    desk=read(permit.private(root/'desk.json'))
    with database(root) as db:
        key,scope,state=job_info(db)
        check(receipt['job']==key and receipt['ledger']==sha(root/'research.sqlite3') and
              state=='review' and scope['desk']==digest(desk)==sha(root/'desk.json') and
              desk['intake']==digest(intro) and intro['edition']==desk['prior_edition'] and
              intro['deliveries']==scope['deliveries']==desk['deliveries'] and
              receipt['deliveries']==stored(db,key,'receipt')['deliveries'],'Changed editorial batch')
        original=stored(db,key,'candidate')
        held=stored(db,key,'pending')
        for item in receipt['deliveries']:
            check(item==stored(db,key,'delivery'+str(item['number'])),'Different delivery')
            for row in item['topics']:
                if row['state']!='reviewed':
                    continue
                audit=read(permit.private(folder/row['tag']/'review.json'))
                check(audit==stored(db,key,row['tag']+'.audit') and
                      row['review']==digest(read(permit.private(folder/row['tag']/'reviewed.json'))),
                      'Unbound source review')
    if not any(x['state']=='reviewed' and x['review']!=digest(None)
               for g in receipt['deliveries']for x in g['topics']):
        return [],receipt,set(),held
    values,_,watched=preview._single_study(root,folder,'candidate')
    by_id={x['id']:x for x in values}
    ordered=[]
    for batch in receipt['deliveries']:
        for row in batch['topics']:
            sid=row['subject']
            if sid in by_id:
                ordered.append(dict(by_id[sid],batch=job.name,delivery=batch['number'],tag=row['tag']))
    check(len(ordered)==len(values) and set(by_id)<=original.keys(),'Unbound delivery')
    return ordered,receipt,watched|{job/'intake.json'},held


def source_pages(value,card):
    return sorted({(p['sha'],p['physical']) for k in card['support'] for p in value['checked'][k]['pages']})


def review_token(story,card):
    return digest([story['batch'],story['qualification'],story['change'],card])


def correction(site,story,card,ident):
    """An approval applies to one exact earlier row and only the specified retirement."""
    check(story['change']['action']=='correct' and ident in story['change']['anchors'],
          'No independent correction for this item')
    old=targets.row(site,ident)
    event='heading' in old
    check(old['issue']==story['change']['target'] and
          card['kind']==('milestone' if event else 'answer'),'Incompatible correction')
    if event:
        check(not old.get('record') and not any(x.get('milestone')==ident for x in site['records']),
              'Protected Decision Desk event')
        check(not any(ident in (r.get('src'),r.get('dst')) for r in site['links']) and
              not any(ident in q.get('citations',[]) or
                      any(ident in p.get('refs',[]) for p in q.get('parts',[])) for q in site['questions']),
              'Review the dependent links or answers together')
    else:
        check(not old.get('records'),'Review decision-linked answers in Decision Desk')
    return dict(target=ident,before=digest(old),retired=[list(x)for x in sorted(
                targets.source_set(old)-set(source_pages(story,card)))])


def amend(site,prior,story,card,details,graph,spec):
    """Use the established explicit replacement contract. Never modify the retained version."""
    ident=spec['target']
    check(correction(prior,story,card,ident)==spec,'Earlier claim or retired citations changed')
    old=targets.row(prior,ident)
    link=details['links'][card['id']]
    generated=link['reader']
    key=next((k for k,x in graph.items()if x['kind']=='answer' and 'research-'+k[:22]==generated),None)
    if key is None:
        check(card['kind']=='milestone','Correction has no answer target')
        key=card['id']
        graph={key:dict(revision=card['review'])}
    plan=dict(targets={key:dict(id=ident,action='correct',reason='Explicit private revision',
        before=spec['before'],revision=graph[key]['revision'],retired=spec['retired'],
        retired_events=old.get('citations',[]))})
    targets.apply(site,prior,graph,{generated:key},plan)
    link.update(reader=ident,correction=spec)
    return generated


def add(state,story,bank,selected,titles):
    """Assemble one reviewed proposal against the output of the preceding proposal."""
    active=[c for c in story['cards'] if c['id'] in selected]
    if not active:
        return
    for card in active:
        check(selected[card['id']]['token']==review_token(story,card),'Different accepted proposal')
    route=story['change']
    previous=state['site']
    editing=route['action']=='correct'
    if editing:
        check(len(active)==1,'Select one reviewed correction for a target at a time')
        card=active[0]
        edit=selected[card['id']]['correction']
        check(correction(previous,story,card,edit['target'])==edit,'Changed correction')
    known={e['id'] for e in previous['issues']}
    if (route['action']=='new' and story['id'] in known) or (route['target'] and route['target'] not in known):
        raise ValueError('The subject depends on a missing or conflicting earlier topic')
    limited=dict(story,cards=active,change=dict(route,action='extend') if editing else route)
    base=previous
    if editing and card['kind']=='answer':
        # A correction may keep the identical question heading.
        base=dict(previous,questions=[q for q in previous['questions'] if q['id']!=edit['target']])
        limited['change']=dict(limited['change'],anchors=[])
    site,new,placements,detail=preview.projection(base,[limited],bank,titles,independent_answers=True)
    check(set(detail['links'])=={c['id']for c in active},'A proposal needs a valid original, unique title and primary milestone')
    if editing and card['kind']=='answer':
        site['questions']=deepcopy(previous['questions'])
    site,views,held=knowledge.website(site,new,placements,bank)
    check(not held,'An accepted card is missing evidence')
    if editing:
        generated=amend(site,previous,story,card,detail,new,edit)
        target=edit['target']
        for k,link in list(state['links'].items()):
            if link.get('reader')==target:
                del state['links'][k]
                state['superseded'].append(k)
        original=state['views'].pop(target,None)
        if original:
            state['graph'].pop(original)
        if generated in views:
            views[target]=views.pop(generated)
        state['retirements'].append(dict(card=card['id'],**edit))
    check(not set(views)&state['views'].keys() and not set(detail['links'])&state['links'].keys(),
          'Conflicting Reader identity')
    for k,v in new.items():
        check(k not in state['graph'] or v==state['graph'][k],'Conflicting evidence revision')
    state['graph'].update(new)
    state['links'].update(detail['links'])
    state['views'].update(views)
    state['site']=site
    state['placements'].update(placements)
    if route['target'] and any(c['kind']=='milestone' for c in active):
        # Only maintain the fields that were computed here for a private timeline.
        # Leave editorial choices on retained projects intact.
        subject=route['target']
        issue=next(i for i in site['issues'] if i['id']==subject)
        owned={l.get('reader') for l in state['links'].values() if l['kind']=='milestone'}
        events=[e for e in site['events'].values() if e['issue']==subject]
        if events and all(e['id'] in owned for e in events):
            issue['history_stages']=[e['id'] for e in sorted(events,key=lambda e:e['seq'])]
            issue['latest']=max(events,key=lambda e:(e['observed'],e['seq']))['id']


def prune(state):
    wanted={k for link in state['links'].values()for k in link['claims']}
    units={x['id'] for k in wanted for x in state['graph'][k]['evidence']}
    for k,v in list(state['graph'].items()):
        if v['kind']=='fact' and k not in wanted or v['kind']=='alias' and not set(v['support'])<=units:
            del state['graph'][k]
    for link in state['links'].values():
        check(link['claims'] and all(state['graph'][k]['revision']==r for k,r in link['claims'].items()),
              'Stale dependent claim')
    return {u['sha'] for v in state['graph'].values()for u in v['evidence']}


def reuse_grant(prior,extra):
    """A new classification can add a review to identical, still authorized bytes.

    Keep the original locator grant stable. Verify the second signed study separately
    and carry its private review binding in the edition. Never merge a rights change.
    """
    fields=('city','uses','source','owner_reference')
    check(prior['city']==4100 and all(prior[k]==extra[k] for k in fields) and
          prior['uses']==preview.RIGHTS and extra['study'] and extra['reviews'],
          'Reconcile the changed original or grant before reusing evidence')
    return dict(parent=extra['parent'],source=extra['source'],study=extra['study'],reviews=extra['reviews'])


def assemble(home,parent,choices):
    import reader
    settings=jobs.settings(home)
    seed=Path(settings['seed'])
    base_parent=parent_for(settings['parent'])
    info,_,watched=preview.verify(seed,base_parent,settings['parent'])
    check(info['edition']==settings['edition'],'Seed version differs')
    base=Path(info['case'])
    timeline,_,graph,positions,details,grants,bank,proof=preview.payload(
        base,Path(info['review']),base_parent,info['stage'])
    original=read(seed/'timeline.json')
    pin,active,manifest=inbox.baseline(parent)
    check(reader.access_guard(manifest)(),'Inactive Reader parent')
    if parent!=base_parent:
        anchor=read(base_parent/'site/resident/timeline.json')
        check(all(active[k]==anchor[k] for k in ('records','questions','issues','menu_questions','events','links')),
              'Existing Reader copy changed. Review the earlier edition before building.')
        original.update({k:active[k] for k in ('source_copies','source_formats','web')})
    state=dict(site=original,graph=graph,views=read(seed/'study.json')['views'],links=details['links'],
               placements=positions,retirements=[],superseded=[],additional_reviews={},reviewed_stories=[])
    watched.update(proof)
    paths={h:base for h in bank}
    used={base:set(paths)}
    accepted={k:v for k,v in choices.items() if v['action']=='accept'}
    processed=set()
    eligible=set(preview.eligible_originals(active,manifest))
    for job in jobs.jobs(home):
        selected={k:v for k,v in accepted.items() if v['batch']==job.name}
        if not selected:
            continue
        values,receipt,files,held=read_batch(job)
        watched.update(files)
        root=job/'case'
        snapshot=read(permit.private(root/'snapshot.json'))
        verified=[row for row in values if any(card['id'] in selected for card in row['cards'])]
        # This transient inventory includes only independently reviewed study results.
        state['reviewed_stories'].extend(values)
        new_grants,new_bank=preview.enroll(verified,active,manifest,snapshot,pin,receipt['fields']['candidate'])
        needed={h for row in verified for c in row['cards'] if c['id'] in selected
                for h,n in source_pages(row,c)}
        check(needed<=new_bank.keys(),'Reader or research permission missing')
        sources.check(snapshot,root,needed)
        used[root]=needed
        for h in needed:
            if h in bank:
                binding=reuse_grant(grants[h],new_grants[h])
                state['additional_reviews'].setdefault(h,[]).append(binding)
                continue
            paths[h]=root
            bank[h]=new_bank[h]
            grants[h]=new_grants[h]
        with ro(parent/'site/resident/corpus.sqlite3') as db:
            titles={h:json.loads(m or '{}').get('catalog_title')for h,m in db.execute(
                'select sha256,metadata_json from documents')if h in needed}
        for row in verified:
            active_cards={c['id'] for c in row['cards'] if c['id'] in selected}
            check(not active_cards&processed,'Duplicate review selection')
            add(state,row,bank,selected,titles)
            processed.update(active_cards)
    check(processed==set(accepted),'Missing independent review')
    kept=prune(state)
    check(kept<=eligible and kept<=bank.keys(),'An original is no longer Reader eligible')
    # The earlier standalone previews remain lookup-only. This separate, private
    # model grant is bound to this workspace and to the original source permissions.
    policy=read(permit.private(home/'answers.json'))
    check(policy==dict(mode=home.name,scope='local reviewed quotations',seed=settings['edition'],
                       city=4100,publication=False),'Different local answer scope')
    access={}
    for case,keys in used.items():
        source=read(permit.private(case/'permissions.json'))
        for h in kept & keys:
            if source[h]['uses'].get('model') and source[h]['uses'].get('research'):
                access[h]=digest([policy,source[h],grants[h]])
    watched.add(home/'answers.json')
    state['model_access']=access
    state.update(parent=pin,permissions={h:grants[h]for h in kept},bank={h:bank[h]for h in kept},
                 watched=watched|{parent/'release.json'},roots=used,paths=paths)
    check(active['records']==state['site']['records'],'Decision register changed')
    return state


def pair_index(work,state,parent,previous):
    """Index only live claims. Preserve ordering and stable identifiers in the Reader."""
    t,graph,views=state['site'],state['graph'],state['views']
    clean=deepcopy(t)
    normal={ident for ident,key in views.items() if ident=='research-'+key[:22]}
    for field in ('menu_questions','questions'):
        clean[field]=[q for q in t[field]if q['id'] not in normal]
    # Corrected answers were already rebound by targets.apply. Verify those destinations again.
    edits={key:dict(id=ident,before=digest(targets.row(t,ident)),revision=graph[key]['revision'],
             action='confirm',reason='Check final stored destination')
             for ident,key in views.items() if ident not in normal}
    old=read(previous/'study.json')
    retired={knowledge.title_key(x['heading'])for k,x in old['links'].items()
             if k not in state['links'] and x.get('heading')}
    present={knowledge.title_key(x['heading'])for x in state['links'].values() if x.get('heading')}
    prior=previous if not (old['links'].keys()-state['links'].keys()) else None
    with TemporaryDirectory(dir=work) as tmp:
        dest=Path(tmp)
        result=knowledge.prepare(dest,clean,read(parent/'site/resident/presentation.json'),
            graph,state['placements'],state['bank'],previous=prior,plan=dict(targets=edits),
            versions=preview.citation_versions(parent),
            withdrawn_titles=sorted((set(old.get('withdrawn_titles',[]))|retired)-present),
            headings=preview.heading_routes(state))
        check(not result['held'] and result['projected']==views,'Mismatched active evidence')
        paired=read(dest/'timeline.json')
        for key in ('events','records','issues','links'):
            check(paired[key]==t[key],'Different projected website content')
        for key in ('questions','menu_questions'):
            def by_id(rows):
                # Input order and resident menu rank belong to the original Renderer.
                return {x['id']:{k:v for k,v in x.items()if k!='rank'} for x in rows}
            check(len(t[key])==len(paired[key]) and by_id(paired[key])==by_id(t[key]),
                  'Different question or menu evidence')
        (dest/'knowledge.sqlite3').rename(work/'knowledge.sqlite3')
    return result


def validate_index(root,state):
    site=state['site']
    projected=state['views']
    graph=state['graph']
    with ro(root/'knowledge.sqlite3')as db:
        check(db.execute('pragma quick_check').fetchone()==('ok',),'Invalid evidence index')
        preview.verify_questions(db,graph,projected)
        options=json.loads(db.execute('select data from settings').fetchone()[0])
        check(options['projected']==projected and options.get('headings',{})==preview.heading_routes(state),
              'Unexpected title route')
        all_objects={k:v for k,v in graph.items() if v['kind']!='answer'}
        check({k:(r,json.loads(p)) for k,r,p in db.execute('select id,revision,payload from knowledge_objects')}==
              {k:(v['revision'],{a:b for a,b in v.items() if a not in ('reason','evidence')})
               for k,v in all_objects.items()},'Changed knowledge objects')
        check(set(db.execute('select object,evidence from knowledge_support'))==
              {(k,unit['id'])for k,v in all_objects.items()for unit in v['evidence']},'Changed evidence membership')
        check(dict(db.execute('select id,locator from knowledge_locators'))==
              {u['id']:encode(u) for v in all_objects.values() for u in v['evidence']},'Changed page provenance')
        for k,row in state['links'].items():
            pages={(p['sha'],n)for p in row['sources']for n in p['pages']}
            check({(u['sha'],u['physical']) for key in row['claims']for u in graph[key]['evidence']}==pages,
                  'Different citation versions')
            if row.get('reader') and row['kind'] in ('milestone','answer'):
                subject=row['subject']
                if row.get('placement')=='standalone':
                    check(row['kind']=='answer' and state['placements'][subject] is None
                          and graph[projected[row['reader']]].get('standalone') is True,
                          'Unbound standalone answer')
                    original,=[q for q in site['questions'] if q['id']==row['reader'] and q['city']==CITY]
                    subject=None
                else:
                    original=targets.row(site,row['reader'])
                check(original['issue']==subject and targets.source_set(original)==pages,
                      'Different original link')


def verify(home,root):
    import content_rag
    receipt=read(permit.private(root/'edition.json'))
    check(receipt['policy']==POLICY and receipt['mode']==home.name and receipt['publication'] is False and
          digest(receipt['files'])==receipt['edition'] and set(receipt['files'])==set(KEYS) and
          all(sha(permit.private(root/n))==h for n,h in receipt['files'].items()),'Different content files')
    parent=parent_for(receipt['parent'])
    choices=read(root/'decisions.json')
    state=assemble(home,parent,choices)
    detail=read(root/'study.json')
    check(state['site']==read(root/'timeline.json') and state['permissions']==read(root/'permissions.json') and
          state['additional_reviews']==detail.get('additional_reviews',{}) and
          all(state[k]==detail[k] for k in ('links','views','retirements','superseded','placements','parent','model_access')),
          'Website and source review differ')
    validate_index(root,state)
    content_rag.verify(root,state)
    state['watched'].update(root/f for f in (*KEYS,'edition.json'))
    for h,src in state['bank'].items():
        check(sha(permit.private(root/(h+'.pdf')))==h,'Different embedded source PDF')
        state['watched'].update([root/(h+'.pdf'),state['paths'][h]/(h+'.pdf')])
    return receipt,state


def swap(home,root,expected,*,export_options=None):
    info,state=verify(home,root)
    check(current(home)['edition']==expected,'Another content version is already active')
    check(info['parent']==sha(jobs.latest()[1]/'release.json'),'Different Reader baseline')
    pointer=home/'current.json'
    prior=read(pointer) if pointer.exists() else {}
    next_view=dict(edition=info['edition'],receipt=sha(root/'edition.json'))
    guard=None
    if 'export' in prior or export_options is not None:
        import content_export
        next_view['export'],guard=content_export.prepare(home,root,info,state,prior,**(export_options or {}))
    with TemporaryDirectory(dir=home)as tmp:
        path=Path(tmp)/'active'
        sources.save(path,next_view)
        if guard:
            guard()
            check(prior==read(pointer) and info['parent']==sha(jobs.latest()[1]/'release.json'),
                  'Edition changed during export')
        os.replace(path,pointer)
    return info


def build(home,choices,version):
    import content_rag
    old=current(home)
    check(old['edition']==version,'This view has changed')
    previous=Path(old['path'])
    parent=jobs.latest()[1]
    if not old['seed'] and choices==read(previous/'decisions.json') and read(previous/'edition.json')['parent']==sha(parent/'release.json'):
        return verify(home,previous)[0]
    state=assemble(home,parent,choices)
    editions=home/'editions'
    editions.mkdir(mode=0o700,exist_ok=True)
    with TemporaryDirectory(dir=home)as tmp:
        work=Path(tmp)
        sources.save(work/'decisions.json',choices)
        sources.save(work/'permissions.json',state['permissions'])
        sources.save(work/'timeline.json',state['site'])
        for h,obj in state['bank'].items():
            name=h+'.pdf'
            (work/name).write_bytes((state['paths'][h]/name).read_bytes())
            preview.evidence.original(work,obj,'inspect','include','index')
        settings=pair_index(work,state,parent,previous)
        search=content_rag.index(work,state,previous)
        detail={k:state[k]for k in ('views','links','retirements','superseded','placements','parent','model_access','additional_reviews')}
        detail.update(reused=len(settings['reused_objects']),written=len(settings['written_objects']),
                      withdrawn_titles=settings.get('withdrawn_titles',[]),search=search)
        sources.save(work/'study.json',detail)
        files={n:sha(permit.private(work/n)) for n in KEYS}
        counts={k:len(state['site'][k]) for k in ('records','issues','events','questions')}
        info=dict(files=files,edition=digest(files),mode=home.name,previous=version,created=time.time(),
                  counts=counts,parent=state['parent'],policy=POLICY,publication=False)
        sources.save(work/'edition.json',info)
        final=editions/info['edition']
        if not final.exists():
            work.rename(final)
    return swap(home,final,version)


def open_pair(root,parent,identity,name):
    import store
    import content_rag
    from inputs import live_epoch
    home=root.parent.parent
    info,state=verify(home,root)
    check(name=='content-'+home.name and home==jobs.folder(home.name) and info['parent']==identity
          and parent==parent_for(identity),'Wrong private edition')
    files=state['watched']|{home/'current.json',Path(__file__),Path(preview.__file__),Path(content_rag.__file__)}
    pointer=read(home/'current.json')
    if 'export' in pointer:
        import content_export
        meta,path=content_export.pinned(home/'exports',pointer['export'])
        check(meta['edition']==info['edition'],'Different paired retrieval inventory')
        files.update([path/'manifest.json',path/content_export.DB])
    initial={p:stamp(p) for p in files}
    epoch=live_epoch([store.CORPUS])
    def active():
        nonlocal epoch
        try:
            if any(stamp(p)!=s for p,s in initial.items()) or current(home)['edition']!=info['edition']:
                return False
            now=live_epoch([store.CORPUS])
            if now!=epoch:
                for case,keys in state['roots'].items():
                    sources.check(read(case/'snapshot.json'),case,keys)
                if now!=live_epoch([store.CORPUS]):
                    return False
                epoch=now
            return True
        except (ValueError,KeyError,OSError,sqlite3.Error):
            return False
    check(active(),'Inactive edition')
    def answer(payload):
        if not active():
            return content_rag.empty()
        return content_rag.respond(root,state,payload)
    return dict(timeline=(root/'timeline.json').read_bytes(),edition=info['edition'],answer=answer),active
