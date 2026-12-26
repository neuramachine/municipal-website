"""Transfer independently reviewed updates without turning navigation into evidence."""
import json
from pathlib import Path
import re
import shutil
import unicodedata
from inputs import WORK, check, digest, encode, read, sha
import content_inventory as inventory
import story_inbox
from municipal_research import evidence, permit, qualification
from municipal_research.stories import series, sources


def reference_candidates(site, groups, old, now, catalogue, grants, characters, *, archive=()):
    """Offer prior Reader originals as optional leads. A listing cannot establish a change."""
    arrivals = {h for group in groups for h in group}
    room = 20-len(arrivals)
    if not room:
        return {}

    def heading(h):
        raw = (catalogue[h].get('listing') or {}).get('title') or ''
        words = re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',raw).casefold())
        return ' '+' '.join(words)+' ' if words else ''

    pool = {}
    previous={event['source']['sha'] for event in site['events'].values()}
    # An earlier overview may have no event. Preserve those source routes for
    # the next update, including originals behind separately reviewed answers.
    previous.update(s['sha'] for issue in site['issues'] for item in issue.get('source_checks',[])
                    for s in item.get('sources',[]) if s.get('sha'))
    previous.update(s['sha'] for q in site.get('questions',[]) for item in q.get('parts',[])
                    for s in item.get('sources',[]) if s.get('sha'))
    for h in sorted((previous | set(archive)) - arrivals):
        if h not in catalogue:
            continue
        row = now['rows'].get(h)
        grant = grants.get(h,{})
        if (not row or row.get('reader') is not True or row!=old['rows'].get(h) or
                grant.get('city')!=4100 or grant.get('withdrawn') or grant.get('pages') or
                not all(grant.get('uses',{}).get(k) is True for k in evidence.PROCESS) or
                any(row[k]!=grant.get(k) for k in ('file','owner')) or
                not any(x.strip() for x in catalogue[h]['words'].values())):
            continue
        name = heading(h)
        if name or h in archive:
            pool[h]=name
    # An issuer can add a prefix or suffix when updating a listing. Keep competing
    # leads together rather than letting hash order choose a particular version.
    def charge(h,preview):
        texts=catalogue[h]['words']
        if not archive:
            return len(encode(texts))
        # The signed survey sends bounded page previews. Charging the entire
        # book here can remove every prior lead before the researcher sees it.
        # Allow for handles, metadata and the minimum width on every page.
        return 350+sum(30+min(preview,max(80,len(encode(t)))) for t in texts.values())
    remaining = characters - len(encode([v['title'] for v in site['issues']])) - sum(
        charge(h,850) for h in arrivals) - (12000 if archive else 0)
    selected = {}
    for number,group in enumerate(groups):
        for h in group:
            title = heading(h)
            candidates = [k for k,name in pool.items() if k not in selected and
                          title and name and (name in title or title in name)]
            size = sum(charge(k,216) for k in candidates)
            if len(candidates)+len(selected)<=room and size<=remaining:
                selected.update(dict.fromkeys(candidates,number))
                remaining-=size
    if archive and remaining>0:
        # Search only the unchanged and eligible pool. Include searchable PDFs
        # without listing titles. A title or native text hit is never evidence.
        from subject_sources import rank,words
        def terms(h):
            return set(words(heading(h)+' '+' '.join(catalogue[h]['words'].values())))
        index={k:terms(k) for k in pool if k in archive}
        for number,group in enumerate(groups):
            for h in group:
                if len(selected)>=room:
                    return selected
                # A long source that does not fit must not cause an unbounded
                # walk down weaker matches to fill every remaining slot.
                leads=rank(index,terms(h))[:min(2,room-len(selected))]
                for key in leads:
                    if key in selected:
                        continue
                    size=charge(key,216)
                    if size<=remaining:
                        selected[key]=number
                        remaining-=size
    return selected


def include_references(case, desk, bank, parent, old, now, references):
    """Complete a new, unsigned case with explicitly selected, unchanged originals only."""
    desk.update(knowledge=1,references=sorted(references))
    if not references:
        return
    check(not (case/'research.sqlite3').exists() and not (case/'desk.json').exists()
          and set(references).isdisjoint(desk['documents']) and len(references)==len(set(references)),
          'Reference enrollment requires a fresh case and distinct documents')
    release,timeline,manifest=story_inbox.baseline(parent)
    allowed=set(story_inbox.preview.eligible_originals(timeline,manifest))
    keys=sorted(set(desk['documents']) | set(references))
    snap=read(permit.private(bank/'snapshot.json'))
    check(release==desk['parent']==now['parent'] and set(keys)<=allowed & snap['objects'].keys(),
          'Missing active Reader original or research grant')
    sources.check(snap,bank,keys)
    grants=read(permit.private(bank/'permissions.json'))
    records=qualification.load_catalogue(bank,snap)
    fresh=read(permit.private(case/'snapshot.json'))
    check(fresh['objects']=={h:snap['objects'][h] for h in desk['documents']},
          'Source bank changed while narrowing the research case')
    for h in sorted(references):
        row=now['rows'].get(h)
        check(row and row==old['rows'].get(h) and row['reader']
              and all(row[k]==grants[h][k] for k in ('file','owner'))
              and any(t.strip() for t in records[h]['words'].values()),
              'Use an unchanged, authorized, searchable original as a reference')
        path=case/(h+'.pdf')
        shutil.copyfile(permit.private(bank/path.name),path)
        path.chmod(0o600)
        check(sha(path)==h,'Changed earlier original')
        desk['documents'][h]=dict(kind='reference',classification=row['classification'])
    subset=dict(snap,objects={h:snap['objects'][h] for h in keys})
    subset=qualification.save_catalogue(case,subset,{h:records[h] for h in keys})
    for name,record in [('permissions',{h:grants[h] for h in keys}),('snapshot',subset)]:
        path=case/(name+'.pending')
        sources.save(path,record)
        path.replace(case/(name+'.json'))
    (case/(fresh['catalogue']+'.locators')).unlink()
    sources.check(subset,case,keys)


def anchor(directory, subject, ident):
    """The signed context of a prior event or answer, including its visible qualifications."""
    matches = [(kind+':'+ident, row) for group in directory.values() if group['id']==subject
               for name,kind in (('events','event'),('questions','question'))
               for row in group[name].values() if row['id']==ident]
    return matches[0] if len(matches)==1 else None


def connect(rows, story, directory, current, held):
    route = story['change']
    if route['action']!='extend':
        return
    # Placement is a decision about the proposal as a whole. It does not say
    # that each card changes every anchor, or that an earlier fact is obsolete.
    active = []
    destinations = []
    for card in story['cards']:
        key = 'card:'+card['id']
        if key not in rows:
            continue
        link = rows[key]['payload']['binding']
        check(link['proposal']==story['id'] and link['review']==card['review'] and
              link['subject']==route['target'], 'Wrong source review for update')
        active.append(key)
        if link.get('reader'):
            kind = 'question' if link['kind']=='answer' else 'event'
            destinations.append(kind+':'+link['reader'])
    if not active:
        return
    for ident in route['anchors']:
        uid = digest([story['id'],route['target'],ident])
        original = anchor(directory,route['target'],ident)
        live = anchor(current,route['target'],ident)
        if not original or original!=live or live[0] not in rows or not set(destinations)<=rows.keys():
            held[uid] = 'missing, ambiguous or revised endpoint'
            continue
        base = original[0]
        deps = sorted({base,*active,*destinations})
        item = dict(subject=route['target'], proposal=story['id'], prior=base, action=route['action'],
                    cards=sorted(active), outputs=sorted(destinations), placement=route['revision'],
                    prior_context=digest(original[1]), versions={k:rows[k]['revision'] for k in deps})
        inventory.add(rows,'update_link',uid,'research_navigation',item,inventory.rights(),deps)


def placements(home, rows, state):
    """Replay the exact arrival order, including proposals withheld from display."""
    current = story_inbox.catalogue(state['site'])
    held = {}
    batch = None
    for story in state['reviewed_stories']:
        if story['batch']!=batch:
            batch = story['batch']
            path = home/'jobs'/batch/'case'/'desk.json'
            check(path in state['watched'],'Missing verified research directory')
            directory = read(permit.private(path))['subjects']
        connect(rows,story,directory,current,held)
        series.remember(directory,story,story['change'])
    return held


def _study_request(job,*,exclude=(),index_only=()):
    """Describe a proposed inclusion. This alone is never proof of a review."""
    check(job.is_relative_to(WORK) and permit.private(job)==job,'Expected a private study')
    check((job/'review/replay.json').is_file(),'Only a completed, independently replayed review can be indexed')
    record=permit.private(job/'review/replay.json')
    intake=read(permit.private(job/'intake.json'))
    check(intake.get('knowledge')==1 and intake.get('mode')=='simulation',
          'Expected a completed private simulation study')
    pin=dict(path=str(job),receipt=sha(record),exclude=sorted(set(exclude)))
    # Explicit local operator inclusion for an unplaced study finding. The
    # permission covers only this receipt. It never enrolls a Reader source.
    if index_only:
        snap=read(permit.private(job/'case/snapshot.json'))
        selected=set(index_only)
        check(selected<=snap['objects'].keys(),'Unknown study original')
        pin['index_only']={h:snap['objects'][h]['grant'] for h in sorted(selected)}
    return pin


def pin_study(job,*,exclude=(),index_only=()):
    """Operator-only. Reproduce returned calls and original pages, never run a new request."""
    import story_worker_copy
    pin=_study_request(job,exclude=exclude,index_only=index_only)
    if 'index_only' in pin:
        sources.check(read(permit.private(job/'case/snapshot.json')),job/'case',pin['index_only'].keys())
    record=job/'review/replay.json'
    verified=story_worker_copy.audit_closed(job/'case')
    check(verified==read(record) and sha(record)==pin['receipt'] and verified['state']=='private_review'
          and not verified['approved_for_publication'],'Review must be complete')
    return pin


def study_requests(home,retained,*,job=None,index_only=(),exclude=()):
    """Keep the current policy and collect completed managed studies for a private stage.

    Only a local operator can name an isolated study or add specific source grants.
    content_export.prepare authenticates every new or changed request before use.
    """
    import content_jobs as jobs
    check(job is not None or not (index_only or exclude),'Name the study for these permissions')
    requests={Path(pin['path']):pin for pin in retained}
    check(len(requests)==len(retained),'Duplicate private study')
    for path in jobs.jobs(home):
        if path==job or path in requests or not (path/'review/replay.json').is_file():
            continue
        intake=read(permit.private(path/'intake.json'))
        if intake.get('knowledge')==1:
            requests[path]=_study_request(path)
    if job is not None:
        old=requests.get(job,{})
        grants=old.get('index_only',{})
        request=_study_request(job,exclude=set(exclude).union(old.get('exclude',())),
                               index_only=set(index_only).union(grants))
        check(not old or (old['receipt']==request['receipt'] and
              grants.items()<=request.get('index_only',{}).items()),'Changed private study or source grant')
        requests[job]=request
    check(len({pin['receipt'] for pin in requests.values()})==len(requests),'Repeated study receipt')
    return [requests[path] for path in sorted(requests)]


def study_records(pin,state):
    """Read only a pinned, independently replayed result. Raw drafts are never index rows."""
    import story_review
    job=Path(pin['path'])
    check(job.is_relative_to(WORK) and permit.private(job)==job,'Invalid research workspace')
    case=job/'case'
    record=permit.private(job/'review/replay.json')
    receipt=read(record)
    desk=read(permit.private(case/'desk.json'))
    intake=read(permit.private(job/'intake.json'))
    snapshot=read(permit.private(case/'snapshot.json'))
    stamp=sha(permit.private(case/'research.sqlite3'))
    check(sha(record)==pin['receipt'] and receipt['ledger']==stamp and receipt['originals_checked']
          and receipt['state']=='private_review' and not receipt['approved_for_publication']
          and desk.get('knowledge')==intake.get('knowledge')==1 and intake['mode']=='simulation'
          and digest(intake)==desk['intake'],'Changed private findings receipt')
    found={}
    with story_review.database(case) as db:
        db.execute('begin')
        key,scope,status=story_review.job_info(db)
        check(status=='review' and receipt['job']==key and scope['desk']==digest(desk)
              and scope['snapshot']==digest(snapshot) and scope['edition']==desk['parent']
              and scope['deliveries']==intake['deliveries']==desk['deliveries'],
              'Unbound knowledge inputs')
        started,=db.execute("select detail from history where job=? and stage='started'",(key,)).fetchall()
        story_review.signed_job(case,key,scope,json.loads(started[0]))
        owner=story_review.approval_records(key)
        closure=permit.private(owner/(key+'.revoked'))
        check(sha(case/'research.sqlite3')==stamp and dict(db.execute(
            'select field,revision from findings where job=?',(key,)))==receipt['fields'],
            'Different knowledge ledger')
        for name,revision in receipt['fields'].items():
            if not name.endswith('.knowledge'):
                continue
            report=story_review.stored(db,key,name)
            check(revision==digest(report) and not report['human'] and report['method']=='independent AI',
                  'Unexpected finding review')
            for ident,row in report['accepted'].items():
                check(ident not in found and row['status'] in ('confirmed','corrected') and
                      row['method'] in ('agreement','visual') and row['compared'] and
                      set(row['compared'])<=report['originals'].keys(),'Missing independent finding')
                found[ident]=(row,revision)
    check(set(pin['exclude'])<=found.keys(),'Unknown finding withdrawal')
    approved={p['sha'] for row,_ in found.values() for p in row['pages'].values()}
    check(set(pin.get('index_only',{}))<=approved,'Original has no independently approved finding')
    state['watched'].update({record,case/'research.sqlite3',case/'snapshot.json',case/'permissions.json',
                             case/'desk.json',job/'intake.json',closure,owner/(key+'.json'),
                             owner/(key+'.sig'),owner/'approver.pem'})
    return case,snapshot,intake,found


def add_finding(rows,state,record,review):
    """The source keys refer to this finding's own pages. Links never retire anything implicitly."""
    value=record['value']
    pages=record['pages']
    check(set(pages)=={s['page'] for s in value['support']},'Changed support coverage')
    copies=state['site']['source_copies']
    sources_used={p['sha'] for p in pages.values()}
    documents={h:'document:'+copies[h] for h in sources_used}
    locators={k:dict(p,document=documents[p['sha']]) for k,p in pages.items()}
    # Local page handles and model ordering do not define the identity.
    identity=digest([value['subject'],value['statement'],sorted((p['sha'],p['physical']) for p in pages.values())])
    finding={k:v for k,v in value.items() if k!='basis'}
    payload=dict(finding=finding,pages=locators,method=record['method'],status=record['status'],
                 review=review,human=False)
    inventory.add(rows,'finding',identity,'reviewed_finding',payload,
                  inventory.rights(attributed=True),documents.values())
    for relation in value['relations']:
        before,after=[locators[relation[k]] for k in ('from_page','to_page')]
        deps=['finding:'+identity,before['document'],after['document']]
        link=dict(relation=relation,earlier=before,related=after,finding=deps[0],review=review)
        inventory.add(rows,'finding_link',digest([identity,relation]),'reviewed_relationship',
                      link,inventory.rights(attributed=True),deps)
    return 'finding:'+identity


def eligible(record,state,originals,now,retired,*,index_only=None):
    for page in record['pages'].values():
        h=page['sha']
        grant=state['permissions'].get(h,{})
        if (h not in originals or not originals[h]['reader'] or (h,page['physical']) in retired):
            return 'inactive source, page or grant'
        if h not in now:
            return 'source withdrawn'
        if not now[h]['reader']:
            return 'Reader access withdrawn'
        if originals[h]!=now[h]:
            return 'source record changed, review required'
        if h in state['bank'] or h in state['permissions']:
            if (h not in state['bank'] or grant.get('source')!=page['grant'] or
                    not all(grant.get('uses',{}).get(k) is True for k in ('index','inspect','include','research'))):
                return 'inactive source, page or grant'
        elif not index_only or h not in index_only or index_only[h]!=page['grant']:
            return 'no private inclusion for this original'
    return ''


def private_sources(pin,snapshot,state,allowed):
    """A private study pin cannot override denied uses, retired pages or a missing original."""
    result={}
    for h,grant in pin.get('index_only',{}).items():
        item=snapshot['objects'][h]
        rights=item['rights']
        if (h in allowed and h in state['site']['source_copies'] and item['sha']==h
                and item['grant']==grant and rights.get('publication') is False
                and all(rights.get(u) is True for u in evidence.PROCESS)
                and all(rights.get(u,True) is True for u in ('index','include'))):
            result[h]=grant
    return result


def study_rows(pins,state):
    """Attach only granted findings. A missing card does not decide a finding's eligibility."""
    import content_jobs as jobs
    rows,held={},{}
    if not pins:
        return rows,held
    scan,path=jobs.latest()
    current=story_inbox.observe(path,updates=WORK/'updates.sqlite3',scan=scan)
    allowed=set()
    if any(p.get('index_only') for p in pins):
        from content_editions import parent_for
        _,base,release=story_inbox.baseline(parent_for(state['parent']))
        allowed=set(story_inbox.preview.eligible_originals(base,release))
    retired={tuple(page) for edit in state['retirements'] for page in edit['retired']}
    withdrawn={ident for pin in pins for ident in pin['exclude']}
    proposals={}
    for pin in pins:
        case,snapshot,intake,found=study_records(pin,state)
        index_only=private_sources(pin,snapshot,state,allowed)
        original=intake['observations']|intake['references']
        keys=set()
        verified=set()
        for ident,(row,review) in found.items():
            reason=eligible(row,state,original,current['rows'],retired,index_only=index_only)
            if ident in withdrawn or reason:
                held[ident]='withdrawn by operator' if ident in withdrawn else reason
                continue
            for p in row['pages'].values():
                h=p['sha']
                keys.add(h)
                if digest(p) not in verified:
                    item=snapshot['objects'][h]
                    check(p['grant']==item['grant'],'Wrong source grant')
                    evidence.verify(case,item,dict(p,id=digest(p)),'inspect','research')
                    state['watched'].add(case/(h+'.pdf'))
                    verified.add(digest(p))
            bundle={}
            key=add_finding(bundle,state,row,review)
            proposals.setdefault(key,[]).append((ident,bundle))
        if keys:
            state['roots'].setdefault(case,set()).update(keys)
            sources.check(snapshot,case,keys)
    # The index has one revision per key. Never pick a winner by arrival order
    # or keep a relationship after withholding its supporting statement.
    for versions in proposals.values():
        first=versions[0][1]
        if any(bundle!=first for _,bundle in versions[1:]):
            for ident,_ in versions:
                held[ident]='competing reviewed versions, review required'
            continue
        check(rows.keys().isdisjoint(first),'Conflicting study relationship')
        rows.update(first)
        for ident,_ in versions:
            held.pop(ident,None)  # An independently eligible copy supplied this exact finding.
    check((scan,path)==jobs.latest(),'Source observations changed during preparation')
    state['observed_scan']=(scan,path)
    return rows,held
