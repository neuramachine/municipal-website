"""Katzrin study editions. Use the existing private Reader, approved originals and local evidence index."""
from collections import defaultdict
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import json
import os
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Lock

from inputs import CITY, REFRESH, check, digest, encode, read, sha, live_epoch
sys.path.insert(0,str(REFRESH))
import research_knowledge as knowledge
import story_review as review
from municipal_research import ledger, evidence, permit
from municipal_research.stories import sources,subject as research

PORTS={"stories-inspection":(32302,32303),"stories-a":(32304,32305),"stories-before":(32306,32307),
       "stories-after":(32308,32309),"stories-c":(32310,32311),"stories-update":(32312,32313)}
RIGHTS=dict(inspect=True,research=True,include=True,display=True,saved=True,index=True,
            publication=False,registered_actions=False,local_answer=False)
FILES=("timeline.json","presentation.json","knowledge.sqlite3","study.json","permissions.json")
NOTICE="Katzrin private story comparison, local Reader and offline evidence retrieval only"


def eligible_originals(timeline, manifest):
    """A catalogue-only admission by itself confers no semantic use in this study."""
    for h,doc in timeline["source_copies"].items():
        if (doc==knowledge.doc(h) and manifest["citations"].get(doc)==h and
                timeline["source_formats"].get(doc)=="application/pdf" and
                doc not in manifest.get("preview_admissions",{})):
            yield h


def citation_versions(parent):
    path=parent/'site/resident/packing-parity.json'
    check(sha(path)==read(parent/'release.json')['files']['resident/packing-parity.json'],
          'Changed approved source versions')
    versions=read(path)['approved_citation_versions']
    return {knowledge.doc(h):(r['document_id'],r['sha256']) for h,r in versions.items()}


def enroll(stories, base, manifest, snapshot, parent, study_digest):
    permitted=set(eligible_originals(base,manifest))
    check(not review.invalidations(stories,snapshot['objects']),'Changed study permissions')
    trace=defaultdict(set)
    for value in stories:
        check(value['publication'] is False,'Private material only')
        for x in value['checked'].values():
            for page in x['pages']:
                h=page['sha']
                if h in permitted:
                    trace[h].add(value['qualification'])
    grants={h:dict(city=4100,uses=RIGHTS,parent=parent,source=snapshot['objects'][h]['grant'],
                   owner_reference=NOTICE,study=study_digest,reviews=sorted(refs)) for h,refs in trace.items()}
    bank={h:dict(snapshot['objects'][h],grant=digest(grant),rights=RIGHTS,doc=knowledge.doc(h)) for h,grant in grants.items()}
    return grants,bank


def unit_for(page, passage, bank):
    """Use verified pixels, preserving the exact read provenance without duplicating generated prose."""
    loc=dict(page,grant=bank[page['sha']]['grant'],original_grant=page['grant'],
             source_passage=passage)
    return dict(loc,id=digest(loc))


def checked_fact(value, subject, key, units):
    """The identity of a reviewed passage does not depend on any particular card."""
    check(units, 'Empty reviewed support')
    checked=value['checked'][key]
    text=checked['original'] if checked.get('language')=='he' else checked['english']
    ident=digest([subject,value['id'],'fact',key] if value.get('change') else [subject,'fact',key])
    obj=dict(id=ident,subject=subject,kind='fact',title=value['title'],value=text,stage='',
             date='',date_role='',limits='',money=[],evidence=units,support=[u['id'] for u in units],
             qualifications=checked['limits'],quotation=checked['original'],source_review=checked['review'])
    return dict(obj,revision=digest(obj))


def overview_lead(story,cards):
    """An independent subject overview may stand without an event or an assumed date."""
    if story.get('subject_research')!=1:
        return None
    statuses=[c for c in cards if c['kind']=='status' and c['support'] and c['body'].strip()]
    return statuses[0]['id'] if len(statuses)==1 else None


def projection(base, stories, bank, titles=None, *, independent_answers=False):
    """Add only reviewed, traceable proposals to a copy. Keep every prior entry and registered action."""
    timeline=deepcopy(base)
    graph,placements,holds,links={},{},[],{}
    retained={x['id']:x for x in timeline['issues']}
    changes={}
    occupied={knowledge.title_key(q['title']) for q in base['questions']}
    for value in stories:
        route=value.get('change')
        subject=(route or {}).get('target') or value['id']
        existing=retained.get(subject)
        if route:
            action=route['action']
            check(action in ('new','extend','correct') and route.get('revision')
                  and ((action=='new' and not route['target']) or
                       (action!='new' and existing and existing['city']==CITY)), 'Unverified Reader placement')
            known={k:v for k,v in base['events'].items() if v['issue']==subject}
            known.update({q['id']:q for q in base['questions'] if q.get('issue')==subject})
            check(set(route['anchors'])<=known.keys() and (action!='correct' or route['anchors']),
                  'Invalid editorial target')
            changes[value['id']]=dict(route,qualification=value['qualification'],
                 before={k:digest(known[k]) for k in route['anchors']})
            if action=='correct':
                # A new source can contradict prior copy without authorizing the retirement
                # of its citations or dependent answers. Keep the proposal outside BOTH indexes.
                holds.append(dict(story=value['id'],reason='Review superseded citations and dependent answers',
                                  target=subject,anchors=route['anchors'],cards=[c['id'] for c in value['cards']]))
                continue
        if not route or not route['target']:
            check(all(x['id']!=subject for x in timeline['issues']),'Occupied story ID')
        eligible={}
        for key,x in value['checked'].items():
            if all(page['sha'] in bank for page in x['pages']):
                eligible[key]=[unit_for(p,key,bank)for p in x['pages']]
        content=[]
        multiple=set()
        for card in value['cards']:
            needed=set(card['support'])
            if 'opening' in card and not card['opening']:
                holds.append(dict(card=card['id'],reason='Opening source page requires verification'))
            elif card['kind']=='decision':
                holds.append(dict(card=card['id'],reason='Independent Decision Desk referral'))
            elif not needed or not needed<=eligible.keys():
                holds.append(dict(card=card['id'],reason='Original unavailable in retained Reader'))
            elif route and card['kind']=='answer' and knowledge.title_key(card['heading']) in occupied:
                holds.append(dict(card=card['id'],reason='Existing question needs explicit revision'))
            else:
                content.append(card)
                if card['kind']=='milestone' and len({u['sha']for k in needed for u in eligible[k]})>1:
                    multiple.add(card['id'])
        # A reviewed answer can stand on its own in the resident menu. It cannot
        # supply a missing milestone, create an empty project or inherit a target.
        standalone=bool(independent_answers and route and route['action']=='new' and content
                        and all(c['kind']=='answer' for c in content))
        lead=overview_lead(value,content)
        if not content or (not existing and not standalone and not lead and not any(
                c['kind']=='milestone' and c['id'] not in multiple for c in content)):
            holds.extend(dict(card=k,reason='Reader needs a single primary event document')for k in sorted(multiple))
            holds.append(dict(story=subject,reason='No displayable timeline'))
            continue
        placements[subject]=None if standalone else subject
        if route:
            occupied.update(knowledge.title_key(c['heading']) for c in content if c['kind']=='answer')
        def add(key,kind,title,text,units,**extra):
            ident=digest([subject,kind,key] if not route else [subject,value['id'],kind,key])
            check(ident not in graph and units,"Ambiguous or empty knowledge item")
            obj=dict(id=ident,subject=subject,kind=kind,title=title,value=text,stage='',
                     date='',date_role='',limits='',money=[],evidence=units,
                     support=[u['id'] for u in units],**extra)
            graph[ident]=dict(obj,revision=digest(obj))
            return ident
        # An answer can depend on several independently checked passages. Losing one
        # original holds the whole answer, but does not change the others' evidence.
        used=sorted({k for card in (content if route else value['cards']) if card['kind']!='decision'
                     for k in card['support'] if k in eligible})
        facts={}
        for key in used:
            fact=checked_fact(value,subject,key,eligible[key])
            check(fact['id'] not in graph, 'Ambiguous checked fact')
            facts[key]=fact['id']
            graph[fact['id']]=fact
        alias_units=[u for k in used for u in eligible[k]]
        names=[value['title'],*value['aliases']]
        if existing:
            names.append(existing['title'])
        for title in dict.fromkeys(names):
            if title.strip():
                add(title,'alias',title,title,alias_units)
        issue=existing or dict(id=subject,city=CITY,title=value['title'],seed=None,latest=None,
                   source_timeline=True,source_aliases=value['aliases'],
                   status='',place='',affected='',gap='',why='',council_questions=[],history_stages=[])
        events={}
        offset=max((e['seq'] for e in timeline['events'].values() if e['issue']==subject),default=0) if existing else 0
        def comparison(card,*,field=None):
            # Keep the reviewed finding with its full support. Neither a primary event nor a
            # two-event relationship can be inferred from a list of source passages.
            trace=links[card['id']]
            refs=[dict(s,title=(titles or {}).get(s['sha']) or s['title']) for s in trace['sources']]
            issue['source_timeline']=True
            issue.setdefault('source_checks',[]).append(dict(id=card['id'],title=card['heading'],
                text=card['body'],sources=refs))
            if field:
                trace['field']=field
            else:
                trace['placement']='source_checks'
        for card in content:
            k=card['kind']
            ident='research-'+card['id']
            units=[u for key in card['support']for u in eligible[key]]
            choice={}
            if card.get('opening'):
                targets={(u['sha'],u['physical']) for u in units
                         if 'o'+u['sha'][:9]+'p'+str(u['physical'])==card['opening']}
                check(len(targets)==1,'Different or ambiguous opening page')
                (h,n),=targets
                choice=dict(opening=dict(sha=h,physical=n))
            refs=knowledge.source_refs(dict(evidence=units,**choice))
            labels={facts[key]:graph[facts[key]]['revision']for key in card['support']}
            check(card['id'] not in links,'Ambiguous reviewed card')
            links[card['id']]=dict(subject=subject,sources=refs,claims=labels,review=card['review'],kind=k)
            if route:
                links[card['id']].update(proposal=value['id'],heading=card['heading'])
            complete=value.get('subject_research')==1
            if card['id'] in multiple or k in ('story',*research.SPECIAL) or (
                    not complete and existing and k in ('status','context')):
                comparison(card)
            elif not complete and k in ('status','context'):
                field=research.OVERVIEW[k]
                issue[field]=(issue[field]+' '+card['body']).strip()
            elif k in research.OVERVIEW:
                field=research.OVERVIEW[k]
                # Never combine independently cited bodies and attribute the result
                # to just one card. Keep prior copy and a competing update side by side.
                if issue.get(field) or sum(c['kind']==k for c in content)>1:
                    comparison(card)
                else:
                    issue[field]=card['body']
                    comparison(card,field=field)
                    if lead==card['id']:
                        issue['source_overview']=lead
            elif k=='council':
                if complete:
                    links[card['id']]['reader']=ident
                questions=issue.setdefault('council_questions',[])
                questions.append(dict(id=ident,issue=subject,title=card['heading'],
                    records=[],order=len(questions)+1,request=card['body']))
                check(not any(r['id']==ident for r in timeline['menu_questions']),'Occupied council question')
                timeline['menu_questions'].append(dict(id=ident,city=CITY,kind='council-question',
                    title=card['heading'],audience='decision',rank=len(timeline['menu_questions'])+1,
                    records=[],terms=value['title'],detail=dict(sources=refs),priority_order=1))
                if not existing and not complete:
                    issue['gap']=(issue['gap']+' '+card['body']).strip()
            elif k=='milestone':
                ref,=refs
                check(ident not in timeline['events'],'Event ID collision')
                timeline['events'][ident]=dict(id=ident,issue=subject,seq=offset+len(events)+1,record=None,
                    kind='evidence',heading=card['heading'],body=card['body'],observed=card['date'],
                    display_date=card['date'],date_role=card['role'],pages=ref['pages'],
                    source_title=ref['title'],issuer='קצרין',role=card['role'],source=ref)
                events[ident]=card
                if not existing:
                    issue['history_stages'].append(ident)
                links[card['id']]['reader']=ident
            elif k=='answer':
                if standalone:
                    choice['standalone']=True
                    links[card['id']]['placement']='standalone'
                key=add(card['id'],'answer',card['heading'],card['body'],units,claims=labels,**choice)
                links[card['id']]['reader']='research-'+key[:22]
            elif k!='connection':
                raise ValueError('No Reader placement for reviewed card '+k)
        if not existing and not standalone and events:
            issue['latest']=max(events,key=lambda k:(events[k]['date'],timeline['events'][k]['seq']))
        for c in content:
            if c['kind']!='connection':
                continue
            supported=set(c['support'])
            endpoints=[i for i,e in events.items() if supported & set(e['support'])]
            if len(endpoints)==2 and {k for i in endpoints for k in events[i]['support']}>=supported:
                left,right=endpoints
                timeline['links'].append(dict(issue=subject,src=left,dst=right,rank=len(timeline['links'])+1,
                     relation='history',reason=c['body'],label=c['heading']))
                links[c['id']]['endpoints']=endpoints
            else:
                comparison(c)
        if not existing and not standalone:
            timeline['issues'].append(issue)
    detail=dict(holds=holds,links=links)
    if changes:
        detail['changes']=changes
    return timeline,graph,placements,detail


def reviewed(case, folder, stage):
    """A stopped discovery and its untouched topics can share a private inspection."""
    if stage=='inspection':
        with review.database(case) as db:
            _,scope,state=review.job_info(db)
        if scope['phase']=='discovery' and scope.get('continuation'):
            handoff=permit.private(case/'checked.json')
            data=read(handoff)
            check(digest(data)==scope['continuation'] and data['snapshot']==scope['snapshot']
                  and not data['items'] and not scope['topics'],'Different discovery handoff')
            prior=Path(data['case'])
            check(prior.parent==case.parent and prior!=case and prior.name.startswith('case-'),
                  'Wrong prior discovery workspace')
            previous=prior.parent/('review-'+prior.name.removeprefix('case-'))
            with review.database(prior) as db:
                job,original,earlier=review.job_info(db)
            proof=permit.private(previous/'interrupted.json')
            check(job==data['job'] and earlier=='submission_unknown' and not original.get('continuation')
                  and original['phase']=='discovery' and original['snapshot']==scope['snapshot']
                  and original['story_profile']==scope['story_profile'] and digest(read(proof))==data['receipt']
                  and sha(prior/'permissions.json')==sha(case/'permissions.json'),
                  'Unrelated source selection or grants')
            first,old,tracked=_single_study(prior,previous,'inspection')
            step='candidate' if state=='review' else 'inspection'
            next_rows,new,files=_single_study(case,folder,step)
            check(not {s['id']for s in first}&{s['id']for s in next_rows}
                  and {s['topic'] for s in next_rows}<=dict(data['pending']).keys(),
                  'Already attempted or unexpected subject')
            stamp=digest([old['fields']['inspection'],digest(data),new['fields'][step]])
            return sorted(first+next_rows,key=lambda s:s['id']),dict(fields=dict(inspection=stamp)),tracked|files|{handoff}
    return _single_study(case,folder,stage)


def _single_study(case, folder, stage):
    """Assemble from the verified run and separate blinded judgments, without editing raw drafts."""
    inspection=stage=='inspection'
    prefix=stage=='finished_deliveries'
    if prefix:
        import story_worker_copy
        record=permit.private(case.parent/'operator/plan.json')
        stamp=story_worker_copy.audit_closed(case,prefix=True)
    else:
        record=folder/('interrupted.json' if inspection else 'replay.json')
        stamp=read(permit.private(record))
    check(stage in ('before','candidate','inspection','finished_deliveries')
          and stamp['ledger']==sha(permit.private(case/'research.sqlite3')),
          'Different study ledger')
    values=[]
    watched={record,case/'research.sqlite3',case/'permissions.json',case/'snapshot.json'}
    with review.database(case) as db:
        job,scope,state=review.job_info(db)
        if scope.get('desk'):
            check((stage,state) in (('candidate','review'),('finished_deliveries','partial'))
                  and scope['phase']=='discovery',
                  'Expected a closed editorial discovery')
            start,=db.execute("select detail from history where job=? and stage='started'",(job,)).fetchall()
            review.signed_job(case,job,scope,json.loads(start[0]))
            check(permit.private(review.approval_records(job)/(job+'.revoked')).is_file(), 'Editorial discovery still open')
            desk=read(permit.private(case/'desk.json'))
            check(digest(desk)==scope['desk'],'Different editorial instructions')
            watched.add(case/'desk.json')
        if prefix:
            check(job==stamp['job'] and stamp['originals_checked'] and not stamp['publication']
                  and scope.get('desk') and stamp['untouched'],'Invalid delivery inspection')
            raw={}
            for batch in stamp['deliveries']:
                for item in batch['topics']:
                    if item['state']!='reviewed' or item['review']==digest(None):
                        continue
                    tag=item['tag']
                    local=folder/tag
                    proposal=review.stored(db,job,tag+'.story')
                    check(proposal['id']==item['subject'] and proposal['id'] not in raw and
                          review.stored(db,job,tag+'.audit')==read(permit.private(local/'review.json'))
                          and item['review']==digest(read(permit.private(local/'reviewed.json'))),
                          'Unverified delivery item')
                    raw[proposal['id']]=proposal
        elif inspection:
            raw=review.completed_topics(case,db,stamp)
            stamp=dict(stamp,fields=dict(stamp['fields'],inspection=digest([stamp['ledger'],raw])))
        else:
            check(state=='review' and job==stamp['job'] and stamp['originals_checked'],'Missing study replay')
            raw=review.stored(db,job,stage)
            check(stamp['fields'][stage]==digest(raw),'Different edition')
        for key,proposal in raw.items():
            field,=db.execute("select field from findings where revision=? and field like '%.story'",
                               (digest(proposal),)).fetchone()
            local=folder/field.removesuffix('.story')
            check(stamp['fields'][field]==digest(proposal),'Unreplayed study topic')
            if not proposal['content']:
                continue
            report=review.integrate(proposal,local)
            story=review.reviewed_story(proposal,report)
            check(report==read(permit.private(local/'review.json')) and story==read(permit.private(local/'reviewed.json')),
                  'Different review outcome')
            watched.update(local.glob('*.json'))
            watched.update(local.glob('*.png'))
            if story:
                if scope.get('desk'):
                    route=proposal['routing']
                    field=field.removesuffix('.story')+'.resolution'
                    proof=review.stored(db,job,field)
                    check(stamp['fields'][field]==digest(proof)==route['revision']
                          and route==dict(proof['placement'],revision=digest(proof))
                          and all(v['review']==route['revision'] for v in story['checked'].values()),
                          'Unbound editorial placement')
                    for card in story['cards']:
                        required={'o'+p['sha'][:9]+'p'+str(p['physical'])
                            for k in card['support'] for p in story['checked'][k]['pages']}
                        finding=report['rows'][card['id']]
                        check(required<=set((finding['adjudication'] or finding['independent'])['pages']),
                              'Unreviewed editorial evidence')
                    story=dict(story,change=route)
                    if desk.get('subject_research')==1:
                        story['subject_research']=1
                values.append(story)
    check(values,'No reviewed stories')
    # Older cards can have a separate independent navigation review. It cannot
    # replace a researcher's chosen opening or change a card's cited evidence.
    for file in sorted(folder.glob('*openings.json')) if inspection else ():
        proof=permit.private(file)
        watched.add(proof)
        rows=read(proof)['rows']
        pending=set(rows)
        for story in values:
            for card in story['cards']:
                k=card['id']
                if k in rows:
                    item=rows[k]
                    page=item['page']
                    pages=[p for ref in card['support'] for p in story['checked'][ref]['pages']]
                    check(card['kind'] in ('answer','milestone','council') and 'opening' not in card
                          and item['id']==k and card['review']==item['review'] and item['status']=='confirmed'
                          and any(all(p[attr]==item['original'][attr] for attr in ('sha','physical','renderer','image'))
                                  for p in pages)
                          and page==item['initial']['page'] and page in item['independent']['pages']
                          and page=='o'+item['original']['sha'][:9]+'p'+str(item['original']['physical'])
                          and sha(permit.private(Path(item['original']['path'])))==item['original']['image'],
                          'Unverified opening citation')
                    card['opening']=page
                    pending.remove(k)
        check(not pending,'Unknown card in opening page review')
    return sorted(values,key=lambda s:s['id']),stamp,watched



def payload(case, folder, parent, stage, excluded=()):
    values,receipt,watched=reviewed(case,folder,stage)
    manifest=read(parent/'release.json')
    identity=sha(parent/'release.json')
    check(manifest.get('preview_only') and manifest.get('resident_scope_approved') is False
          and not any(manifest.get(k) for k in ('replay','synthetic','decision_admissions')),
          'Only a verified private source edition is eligible')
    root=parent/'site/resident'
    watched.update((parent/'release.json',root/'presentation.json',root/'timeline.json',root/'packing-parity.json'))
    for filename in ('timeline.json','presentation.json'):
        check(sha(root/filename)==manifest['files']['resident/'+filename],'Changed Reader parent')
    base=read(root/'timeline.json')
    snapshot=read(permit.private(case/'snapshot.json'))
    with review.database(case) as db:
        scope=review.job_info(db)[1]
        check(digest(snapshot)==scope['snapshot'],'Different snapshot')
    if scope.get('desk'):
        import story_inbox
        story_inbox.checked(case,identity,base,scope)
        watched.add(Path(story_inbox.__file__))
    grants,bank=enroll(values,base,manifest,snapshot,identity,receipt['fields'][stage])
    check(set(excluded)<=bank.keys(), 'Withdrawal outside this study')
    for h in excluded:
        del grants[h], bank[h]
    sources.check(snapshot,case,bank.keys())
    # Catalogue titles label already accepted citations only, after the blinded source reviews.
    corpus=root/'corpus.sqlite3'
    watched.add(corpus)
    check(sha(corpus)==manifest['files']['resident/corpus.sqlite3'],'Changed Reader catalogue')
    with knowledge.ro(corpus) as db:
        titles={h:json.loads(raw).get('catalog_title') for doc,h,raw in
                db.execute('select id,sha256,metadata_json from documents')
                if h in bank and knowledge.doc(h)==doc}
    timeline,graph,placements,detail=projection(base,values,bank,titles)
    if excluded:
        # Assemble a clean database, never a copy with removed source data in unused pages.
        # Old question titles can only prevent a fallback to unrelated evidence.
        current={knowledge.title_key(x['title']) for x in graph.values() if x['kind']=='answer'}
        old={knowledge.title_key(c['heading']) for s in values for c in s['cards']
             if c['kind']=='answer' or scope.get('desk') and c['kind']!='decision'}
        current.update(heading_routes(detail))
        detail.update(excluded=sorted(excluded),withdrawn_titles=sorted(old-current))
    detail.update(records=len(base['records']),unchanged_questions=len(base['questions']),
                  parent=identity,study=receipt['fields'][stage],stage=stage,stories=placements,
                  approval=False,publication=False)
    return timeline,read(root/'presentation.json'),graph,placements,detail,grants,bank,watched


def heading_routes(detail):
    routes=defaultdict(list)
    for key,v in detail['links'].items():
        if v.get('heading') and v['kind']!='answer':
            routes[knowledge.title_key(v['heading'])].append(dict(
                id=key,route_only=True,claims=v['claims'],links=v['sources']))
    return dict(routes)


def build(case,folder,parent,destination,stage,previous=None,*,excluded=()):
    """Only an independently checked study can produce an isolated local copy."""
    import reader
    from compare import inspect
    inspect(parent)
    check(reader.access_guard(read(parent/'release.json'))(),'Withdrawn private Reader')
    check(not excluded or not previous,'Cannot copy an index with withdrawn material')
    timeline,design,graph,positions,detail,grants,bank,_=payload(case,folder,parent,stage,excluded)
    check(positions and not destination.exists() and destination.parent.resolve()==destination.parent,
          'Choose an unused isolated edition')
    with TemporaryDirectory(dir=destination.parent) as path:
        work=Path(path)/'edition'
        work.mkdir(mode=0o700)
        sources.save(work/'permissions.json',grants)
        for h,obj in bank.items():
            file=work/(h+'.pdf')
            shutil.copyfile(case/file.name,file)
            os.chmod(file,0o600)
            evidence.original(work,obj,'inspect','include','index')
        if previous:
            checked=read(permit.private(previous/'edition.json'))
            check(checked['case']==str(case) and checked['stage']=='before' and stage=='candidate' and
                  all(sha(previous/f)==v for f,v in checked['files'].items()),'Different private predecessor')
        settings=knowledge.prepare(work,timeline,design,graph,positions,bank,previous=previous,
                                   versions=citation_versions(parent),withdrawn_titles=detail.get('withdrawn_titles',()),
                                   headings=heading_routes(detail))
        check(not settings['held'] and settings['generation'] is False,'Ineligible projection')
        current=read(work/'timeline.json')
        check(current['records']==timeline['records'] and len(current['questions'])-len(timeline['questions'])==
              len([o for o in graph.values()if o['kind']=='answer']),'Decision or answer drift')
        detail.update(written=len(settings['written_objects']),reused=len(settings['reused_objects']),
                      retired=len(settings['removed_objects']),views=settings['projected'])
        sources.save(work/'study.json',detail)
        files={f:sha(permit.private(work/f)) for f in FILES}
        info=dict(edition=digest(files),files=files,case=str(case),review=str(folder),
                  parent=detail['parent'],stage=stage,scope=NOTICE,publication=False)
        sources.save(work/'edition.json',info)
        work.rename(destination)
    return info


def verify_questions(db,graph,projected,withdrawn=None):
    """This private story edition indexes saved titles only, never answer bodies."""
    expected={}
    for ident,key in projected.items():
        x=graph[key]
        check(x['kind']=='answer','Unexpected story route')
        title=x['title']
        details=encode(dict(route_only=True,claims=x['claims'],links=knowledge.source_refs(x)))
        words=' '.join(sorted(knowledge.sp.vocabulary(title)))
        value=title[:1600]
        expected[ident]=(title,'',details,words,value,digest([knowledge.retrieval_vectors.MODEL,value]))
    rows=db.execute("""select i.id,i.title,i.body,i.details,t.words,v.input,v.digest
                       from items i join terms t on t.rowid=i.rowid
                       join vector_inputs v on v.id=i.id and v.kind=i.kind
                       where i.kind='question'""")
    check({k:tuple(values) for k,*values in rows}==expected
          and all(db.execute('select count(*) from '+table).fetchone()[0]==len(expected)
                  for table in ('items','terms','vector_inputs')), 'Changed question routing or citations')
    if withdrawn is not None:
        settings,=db.execute('select data from settings').fetchall()
        check(json.loads(settings[0]).get('withdrawn_titles',[])==withdrawn,'Missing title withdrawal')


def verify(root,parent,identity):
    info=read(permit.private(root/'edition.json'))
    case,folder=Path(info['case']),Path(info['review'])
    check(info['scope']==NOTICE and info['publication'] is False and info['parent']==identity and
          info['edition']==digest(info['files']) and set(info['files'])==set(FILES) and
          all(sha(permit.private(root/f))==h for f,h in info['files'].items()),'Edition mismatch')
    actual=read(root/'study.json')
    excluded=actual.get('excluded',[])
    check(excluded==sorted(set(excluded)), 'Different removal list')
    timeline,presentation,graph,positions,detail,grants,bank,watched=payload(case,folder,parent,info['stage'],excluded)
    check(all(not (root/(h+'.pdf')).exists() for h in excluded),'Unexpected copy of a withdrawn source')
    expected,projected,held=knowledge.website(timeline,graph,positions,bank)
    check(not held and expected==read(root/'timeline.json') and presentation==read(root/'presentation.json')
          and grants==read(root/'permissions.json') and all(detail[k]==actual.get(k)for k in detail)
          and projected==actual['views'] and info['parent']==detail['parent'],'Different story content')
    with closing(sqlite3.connect((root/'knowledge.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        check(db.execute('pragma quick_check').fetchone()==('ok',),'Damaged knowledge index')
        verify_questions(db,graph,projected,detail.get('withdrawn_titles'))
        settings,=db.execute('select data from settings').fetchall()
        check(json.loads(settings[0]).get('headings',{})==heading_routes(detail),'Changed title routes')
        keys={k for k,x in graph.items() if x['kind']!='answer'}
        check(dict(db.execute("select id,revision from knowledge_objects"))==
              {k:graph[k]['revision']for k in keys},'Changed research objects')
        for k,data in db.execute("select id,payload from knowledge_objects"):
            check(json.loads(data)=={a:b for a,b in graph[k].items() if a not in ('reason','evidence')},
                  'Changed research payload')
        check(set(db.execute('select object,evidence from knowledge_support').fetchall())==
              {(k,u['id'])for k in keys for u in graph[k]['evidence']},'Changed evidence links')
        check(dict(db.execute('select id,locator from knowledge_locators'))==
              {u['id']:encode(u)for k in keys for u in graph[k]['evidence']},'Changed page locators')
    for h in bank:
        check(sha(permit.private(root/(h+'.pdf')))==h,'Reader study original changed')
        watched.update([root/(h+'.pdf'),case/(h+'.pdf')])
    watched.update(root/f for f in (*FILES,'edition.json'))
    watched.update(map(Path,(__file__,review.__file__,knowledge.__file__)))
    return info,bank,watched


def open_pair(root,parent,identity,name):
    import store
    from inputs import stamp
    info,bank,files=verify(root,parent,identity)
    check(name in PORTS and (name=='stories-before')==(info['stage']=='before')
          and (name=='stories-c' or (name=='stories-inspection')==(info['stage']=='inspection')),
          'Unexpected view for this private edition')
    case=Path(info['case'])
    snapshot=read(case/'snapshot.json')
    with review.database(case)as db:
        scope=review.job_info(db)[1]
    check((name=='stories-update')==bool(scope.get('desk')),'Different maintenance scope')
    check(scope['phase']=={'stories-inspection':'reconstruction','stories-a':'reconstruction','stories-c':'discovery','stories-update':'discovery',
                           'stories-before':'arrival','stories-after':'arrival'}[name],'Wrong study view')
    watched={f:stamp(f)for f in files}
    epoch=live_epoch([store.CORPUS])
    lock=Lock()
    def active():
        nonlocal epoch
        try:
            with lock:
                if any(stamp(f)!=s for f,s in watched.items()):
                    return False
                now=live_epoch([store.CORPUS])
                if now!=epoch:
                    sources.check(snapshot,case,bank.keys())
                    if live_epoch([store.CORPUS])!=now:
                        return False
                    epoch=now
                return True
        except (OSError,KeyError,ValueError,sqlite3.Error):
            return False
    timeline=(root/'timeline.json').read_bytes()
    check(review.sha256(timeline).hexdigest()==info['files']['timeline.json'] and active(),'Changed local copy')
    return dict(timeline=timeline,edition=info['edition']),active



if __name__=='__main__':
    import argparse
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['build','verify','lookup',*PORTS])
    parser.add_argument('root',type=Path)
    parser.add_argument('parent',type=Path)
    parser.add_argument('--case',type=Path)
    parser.add_argument('--review',type=Path)
    parser.add_argument('--stage',choices=['before','candidate','inspection'],default='candidate')
    parser.add_argument('--previous',type=Path)
    parser.add_argument('--query')
    args=parser.parse_args()
    root=args.root.resolve()
    parent=args.parent.resolve()
    identity=sha(parent/'release.json')
    if args.action=='build':
        check(args.case and args.review,'Specify sealed job and independent reviews')
        info=build(args.case.resolve(),args.review.resolve(),parent,root,args.stage,args.previous)
        print(encode(verify(root,parent,identity)[0]))
    elif args.action in ('verify','lookup'):
        info,bank,_=verify(root,parent,identity)
        if args.action=='lookup':
            check(args.query,'Use a nonempty search')
            print(encode(knowledge.retrieve(root,root,bank,args.query)))
        else:
            print(encode(info))
    else:
        import reader
        reader.serve(parent,args.action,identity,registered_case=root)

