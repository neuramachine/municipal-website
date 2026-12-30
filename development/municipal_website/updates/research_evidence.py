"""Private, additive resident evidence. No model, HTTP handler or edition activation."""
from collections import Counter
from copy import deepcopy
from pathlib import Path

from inputs import CODE, WORK, check, decisions, digest, live_epoch, read, sha, stamp
import content_export as export
import content_inventory as inventory
import content_jobs as jobs
import resident_dispatch as dispatch
import resident_intake as intake
import resident_state as state
import story_review
import story_worker_copy
from municipal_research import permit
from municipal_research.stories import reusable, sources

FORMAT='resident-evidence/1'
ROOTS=('research-answer','assertion')
USES=inventory.rights(attributed=True)
FACT_FIELDS=('english','original','limits','review','pages')


def study(job,base,packet,*,audit=story_worker_copy.audit_closed,managed=False):
    """Producer only. Audit is trusted local replay code, never read from a study."""
    case=permit.private(job/'case')
    verified=audit(case)
    desk=read(permit.private(case/'desk.json'))
    req=read(permit.private(job/'intake.json'))
    prior=intake.load(base,'editions',req['edition'])
    info=state.verify_packet(permit.private(packet),packet.name)
    body=info['body']
    expected_parent=prior['archive']['parent']
    if managed:
        # A new Reader can be the reason for the observation. Authenticate that
        # release through both sides of the proposal, not the superseded edition.
        check(job.parents[1]==base and packet.parent==base/'views' and
              (prior['mode']=='simulation' and req['mode']=='simulation' or
               prior['mode']=='local' and req['mode']=='live' and
               desk['resident_updates'].get('evidence_version')=='private-v1'),
              'Wrong managed workspace')
        expected_parent=body['review']['reader']
    check(verified==read(permit.private(job/'review/replay.json')) and
          verified['ledger']==sha(case/'research.sqlite3') and verified['phase']=='resident updates'
          and verified['originals_checked'] and not verified['publication'] and not verified['decision_admission']
          and verified['threads']==verified['assignments'] and verified['sources']==len(desk['documents'])
          and verified['before']==desk['parent']==expected_parent
          and req['edition']==desk['prior_edition'] and digest(req)==desk['intake']
          and req['resident_case']==desk['resident_updates']['case']
          and prior['code']==body['code']==CODE and not prior['publication'] and not body['review']['publication'],
          'Not the verified private resident job')
    if packet.parent.name=='views':
        import resident_revision
        proposal=resident_revision.proposal(job.parents[1],req['resident_case'])
        check(proposal['after']['view']==packet.name and proposal['review']==digest(verified),
              'Superseded or unscreened proposal')
    versions={v['review']:(q['id'],v) for p in body['data']['projects'] for q in p['questions']
              for v in q['versions'][-1:]}
    rows=state.rows_for(body['data'])
    previous=state.rows_for(prior['data'])
    if managed:
        before=proposal['before']['view']
        peer=state.verify_packet(packet.parent/before,before)['body']
        observed=intake.load(base,'observations',proposal['scope'])
        check(body['prior']==before and proposal['base']==req['edition']
              and peer['review']['reader']==observed['archive']['parent']==expected_parent
              and intake.load(base,'editions',proposal['target'])['archive']['parent']==expected_parent,
              'Different preceding projection or Reader')
        previous=state.rows_for(peer['data'])
    state.verify_records(packet,rows,changes(previous,rows),Path(req['parent'])/'site/resident')
    with story_review.database(case) as db:
        db.execute('begin')
        key,scope,status=story_review.job_info(db)
        check(status=='review' and key==verified['job'] and digest(desk)==scope['desk']
              and not db.execute("select 1 from turns where state!='returned'").fetchone(),
              'Unconfirmed investigation')
        def field(name):
            if name not in verified['fields']:
                return {}
            value=story_review.stored(db,key,name)
            check(digest(value)==verified['fields'][name],'Changed verified field')
            return value
        groups=[]
        for group in verified['deliveries']:
            tag='delivery'+str(group['number'])
            checked=field(tag+'.passages').get('checked',{})
            answers={}
            for t in group['topics']:
                review=t['review']
                if review not in versions:
                    continue  # editorial hold or superseded
                qid,v=versions[review]
                fact_ids={digest({k:r[k] for k in FACT_FIELDS}) for r in t['evidence'].values()}
                row=t['row']
                check(v['revision']==digest({k:x for k,x in v.items() if k!='revision'})
                      and v['scope']=='supported' and v['result']==t['result'] in ('confirmed','corrected')
                      and v['knowledge']['claims'].keys()==fact_ids
                      and all(checked[k]==r for k,r in t['evidence'].items())
                      and all(rows['resident-fact:'+k]['payload']==v['knowledge']['claims'][k]
                              and digest(v['knowledge']['claims'][k])==k for k in fact_ids)
                      and rows['question:'+qid]['payload']['metadata']['revision']==v['revision']
                      and all(v['knowledge'][k]==row[k] for k in ('role','event_date','deadline','claim'))
                      and (v['heading'],v['answer'],v['effect'],v['missing'],v['when'],v['delta'])==
                          tuple(row[k] for k in ('question','answer','effect','limit','when','change')),
                      'Unbound current answer')
                answers[review]=dict(question_id=qid,version=v['revision'],review=review,
                    coverage=v['coverage'],proof=t['proof']['receipt'],passages=sorted(t['evidence']),
                    **{k:row[k] for k in ('topic','question','action','views','aliases',*reusable.FIELDS)})
            groups.append(dict(number=group['number'],checked=checked,answers=answers,
                               assertions=field(tag+'.assertions')))
    binding=dict(job=str(job),key=key,review=digest(verified),base=str(base),packet=str(packet),
                 edition=req['edition'],case=req['resident_case'],parent=verified['before'],
                 index=info['index'],ledger=verified['ledger'],scope=scope['desk'],snapshot=scope['snapshot'])
    result=dict(binding=binding,groups=groups,unassigned=verified['unassigned'])
    return dict(result,verified=digest(result))


def _locations(studies):
    locators,grants={},{}
    for study in studies:
        for group in study['groups']:
            for v in group['checked'].values():
                check(v['pages'],'Missing page references')
                for p in v['pages']:
                    h=p['sha']
                    check(grants.setdefault(h,p['grant'])==p['grant'],'Conflicting grants')
                    loc=dict(doc='doc-'+h[:20],sha=h,page=p['physical'],image=p['image'],grant=p['grant'])
                    locators[digest(p)]=dict(kind='locator',payload=dict(locator=loc))
    return locators,grants


def access(studies,history,*,resident_tip=None):
    """Intersect signed and current grants with the receiver's own per-page rules."""
    from continuing_evidence import page_grants
    history.guard()
    scan,parent=jobs.latest()
    epoch=live_epoch([decisions.CORPUS])
    holds=jobs.text_holds()
    watched={}
    def track(p):
        watched[p]=stamp(permit.private(p))
        return p
    track(jobs.folder('live')/'setup.json')
    bank=Path(dispatch.bank()['bank'])
    grants=read(track(bank/'permissions.json'))
    snapshot=read(track(bank/'snapshot.json'))
    locations,bound=_locations(studies)
    accepted,denied={},set()
    seen={}
    screens={}
    for study in studies:
        b=study['binding']
        job,base,packet=(Path(b[k]) for k in ('job','base','packet'))
        check(all(path.is_relative_to(WORK) and path.resolve()==path for path in (job,base,packet)),
              'Expected a local private job')
        home=job.parents[1]
        if 'additional_review' in b:
            extra=b['additional_review']
            path=Path(extra['path'])
            check(path.is_relative_to(WORK) and sha(track(path))==extra['sha'],'Changed independent assessment')
        req=read(track(job/'intake.json'))
        desk=read(track(job/'case/desk.json'))
        track(packet/'receipt.json')
        info=state.verify_packet(packet,packet.name)
        if packet.parent.name=='views':
            import resident_revision
            path=resident_revision.screen_path(home,b['case'])
            screens[path]=stamp(permit.private(path)) if path.exists() else None
            track(home/'proposals'/(b['case']+'.json'))
            tip=resident_revision.proposal(home,b['case'])
            check(tip['after']['view']==packet.name and tip['review']==b['review'],'Superseded packet')
        pointer=read(track(home/'current.json'))
        observation=read(track(home/'observed.json'))
        expected_parent=b['parent']
        if resident_tip is None:
            check(pointer['edition']==b['edition'] and observation['case']==b['case'],'Stale job or Reader')
        else:
            # An accepted ancestor can remain valid across unrelated resident proposals.
            # Never accept an arbitrary past job, rollback or different simulation.
            import research_evidence_auto
            expected_parent=research_evidence_auto.check_member(home,b,resident_tip,pointer,observation,track)
        check(sha(track(packet/export.DB))==info['index']==b['index']
              and req['edition']==b['edition'] and req['resident_case']==b['case']
              and digest(read(track(job/'review/replay.json')))==b['review']
              and sha(track(job/'case/research.sqlite3'))==b['ledger']
              and digest(desk)==b['scope'] and digest(req)==desk['intake']
              and digest(read(track(job/'case/snapshot.json')))==b['snapshot']
              and expected_parent==history.export.manifest['parent'],'Stale job or Reader')
        track(base/'editions'/(b['edition']+'.json'))
        if b['edition'] not in seen:
            prior=intake.load(base,'editions',b['edition'])
            seen[b['edition']]=intake.observe(prior)
        observed,current,folder=seen[b['edition']]
        check((current,folder)==(scan,parent) and observed['archive']['parent']==expected_parent,
              'Different source edition')
        original=read(track(job/'case/permissions.json'))
        rows=req['observations']|req['references']
        for h in {p['sha'] for g in study['groups'] for v in g['checked'].values() for p in v['pages']}:
            grant=grants.get(h)
            row=observed['archive']['rows'].get(h)
            if (h in observed['denied'] or h in holds or not row or not row['reader']
                    or rows.get(h)!=row or not grant or grant!=original.get(h) or grant['city']!=CODE
                    or grant.get('pages') or grant.get('withdrawn') or digest(grant)!=bound[h]
                    or snapshot['objects'].get(h,{}).get('grant')!=bound[h]
                    or not all(grant['uses'].get(x) is True for x in ('inspect','research','model'))
                    or grant['uses'].get('publication') is not False):
                denied.add(h)
            else:
                accepted[h]=row
    allowed={h:v for h,v in bound.items() if h not in denied}
    if allowed:
        sources.check(snapshot,bank,set(allowed))
        live=sources.available()
        for h in allowed:
            # These are publisher originals in the owner archive, not private job files.
            path=Path(live[h]['path'])
            watched[path]=stamp(path)
            check(path.resolve()==path and digest(live[h])==grants[h]['owner']
                  and sha(path)==h and stamp(path)==watched[path],'Changed owner file')
    rights,files=page_grants(history,locations,dict(rows=accepted),allowed)
    watched.update(dict(files.values()))
    levels={}
    for token,entry in locations.items():
        loc=entry['payload']['locator']
        p=(loc['doc'],loc['page'])
        grant=rights.get(loc['sha'],{})
        levels[token]=(2 if p in grant.get('admitted_pages',()) else
                       1 if p in grant.get('reviewed_pages',()) else 0)
    def guard():
        history.guard()
        check(jobs.latest()==(scan,parent) and jobs.text_holds()==holds
              and all(not p.is_symlink() and (stamp(p) if p.exists() else None)==s for p,s in screens.items())
              and epoch==live_epoch([decisions.CORPUS])
              and all(not p.is_symlink() and stamp(p)==s for p,s in watched.items()),
              'Changed inputs. Reopen the evidence handoff.')
    guard()
    return levels,guard


def _assertion(record,answers,ids):
    f=record['finding']
    if (record['verdict']['result'] not in ('confirmed','corrected') or not record['review']
            or not all(f[x].strip() for x in ('subject','statement','reason')) or not f['direct']
            or any(k not in ids for role in reusable.ROLES for k in f[role])
            or any(g['state'] not in reusable.STATES or not g['detail'].strip() for g in f['gaps'])
            or any(not x['role'].strip() or not x['value'].strip() for x in f['facets'])):
        return
    anchors=[]
    for a in f['anchors']:
        answer=answers.get(a['review'])
        if (not answer or a['field'] not in reusable.FIELDS or not a['span'].strip()
                or answer[a['field']].count(a['span'])!=1):
            return
        start=answer[a['field']].index(a['span'])
        anchors.append(dict(review=a['review'],version=answer['version'],field=a['field'],
                            start=start,end=start+len(a['span']),span_digest=digest(a['span'])))
    return dict({k:f[k] for k in ('subject','statement','limit','relation','facets','gaps')},
                anchors=anchors,review=record['review'],result=record['verdict']['result'],
                **{role:[ids[k] for k in f[role]] for role in reusable.ROLES})


def project(studies,levels,*,lookup=False):
    """Return a closed graph. Only answers and reviewed assertions are search roots."""
    facts,roots,log,seen,failures={},{},[],set(),[]
    def put(table,kind,key,origin,data,deps=()):
        name,row=inventory.entry(kind,key,origin,data,USES,deps)
        check(table.setdefault(name,row)==row,'Conflicting evidence identity')
        return name
    for study in studies:
        b=study['binding']
        for group in study['groups']:
            scope=[b['case'],group['number']]
            ids,blocked={},{}
            for key,v in group['checked'].items():
                check(v['pages'] and v['review'] and v['english'].strip() and v['original'].strip(),
                      'Missing reviewed reading')
                fact=digest({k:v[k] for k in FACT_FIELDS})
                allowed=min(levels.get(digest(p),0) for p in v['pages'])
                if allowed<(1 if lookup else 2):
                    blocked[key]='restricted'
                elif any(p['sha'] in study['unassigned'] for p in v['pages']):
                    blocked[key]='unresolved'
                else:
                    # No transcript or right to quote it. Keep the exact reviewed wording digest.
                    data=dict(original_digest=digest(v['original']),**{k:v[k] for k in FACT_FIELDS if k!='original'})
                    ids[key]=put(facts,'checked-passage',fact,'independent_translation',data)
                log.append(dict(job=b['key'],delivery=group['number'],passage=key,fact=fact,
                                disposition=blocked.get(key),level=allowed))
            answers=group['answers']
            ready={}
            for review,item in answers.items():
                if item['passages'] and all(k in ids for k in item['passages']):
                    refs=[ids[k] for k in item['passages']]
                    copy=dict(item,passages=refs,binding='whole_answer',job=b['key'])
                    ready[review]=put(roots,'research-answer',item['question_id'],'reviewed_website',copy,refs)
            available={}
            pending=dict(group['assertions'])
            while pending:
                before=len(pending)
                for key,record in list(pending.items()):
                    needed=record['finding']['requires']
                    if not all(k in available for k in needed):
                        continue
                    del pending[key]
                    item=_assertion(record,answers,ids)
                    if not item or any(a['review'] not in ready for a in item['anchors']):
                        failures.append([*scope,key,'missing permission, review or binding'])
                        continue
                    required=[available[k] for k in needed]
                    item.update(job=b['key'],delivery=group['number'],requires=required)
                    links=[p for role in reusable.ROLES for p in item[role]]
                    # Anchors are invalidation dependencies, never semantic support.
                    refs=links+required+[ready[a['review']] for a in item['anchors']]
                    available[key]=put(roots,'assertion',digest([*scope,key]),'reviewed_interpretation',item,refs)
                if len(pending)==before:
                    failures.extend([*scope,k,'missing or circular dependency'] for k in pending)
                    break
    used={k for v in roots.values() for k in v['dependencies'] if k in facts}
    for event in log:
        k='checked-passage:'+event['fact']
        if not event['disposition']:
            event['disposition']=('duplicate' if k in seen else 'eligible' if k in used else 'withheld')
            seen.add(k)
    return roots|{k:facts[k] for k in used},dict(passages=log,held_assertions=failures)


def changes(previous,current):
    return export.compare(export.revisions(previous),export.revisions(current),set())


def _pin(history):
    return dict(reader=history.snapshot,edition=history.export.manifest['edition'],
                export=history.export.manifest['index'])


def stage(root,studies,history,*,previous=None):
    """Write only to a separate, private directory. Keep rejected texts in their source ledgers."""
    check(root.resolve()==root and root.is_relative_to(WORK) and root!=WORK
          and not root.is_relative_to(WORK/'content'),'Use a private evidence directory')
    check(studies and len({s['binding']['case'] for s in studies})==len(studies),
          'Choose one reviewed version per case')
    studies=deepcopy(studies)
    for item in studies:
        check(item.pop('verified',None)==digest(item),'Changed evidence after producer verification')
    levels,guard=access(studies,history)
    projections={}
    for mode in ('lookup','local'):
        rows,account=project(studies,levels,lookup=mode=='lookup')
        projections[mode]=dict(rows=rows,account=account)
    # Only the hashes, locators and grants are needed to recheck rights after export.
    bindings=[dict(binding=s['binding'],groups=[dict(checked={
        k:dict(pages=v['pages']) for k,v in g['checked'].items()}) for g in s['groups']]) for s in studies]
    data=dict(format=FORMAT,code=CODE,publication=False,parent=_pin(history),
              studies=bindings,levels=levels,projections=projections)
    guard()
    # This pointer belongs only to this private supplement. Never move a Reader pointer.
    head=root/'evidence-head.json'
    with state.lock(state.private_folder(root)):
        old=read(permit.private(head))['pin'] if head.exists() else None
        pin=digest(data)
        check(old in (previous,pin),'Another evidence version is current')
        intake.save(root,'versions',data)
        guard()
        if old!=pin:
            intake.put(root,head.name,dict(pin=pin),replace=True)
    return pin


class View:
    """Consumer must pin a trusted producer digest. No cache may outlive guard()."""
    def __init__(self,root,pin,history,*,lookup=False):
        head=permit.private(root/'evidence-head.json')
        watch_head=stamp(head)
        check(read(head)==dict(pin=pin),'Superseded evidence version')
        data=intake.load(root,'versions',pin)
        path=permit.private(root/'versions'/(pin+'.json'))
        before=stamp(path)
        check(sha(path)==pin,'Changed evidence version')
        check(data['format']==FORMAT and data['code']==CODE and not data['publication']
              and data['parent']==_pin(history),'Wrong evidence edition')
        levels,watch=access(data['studies'],history)
        check(levels==data['levels'],'Page access changed. Rebuild the private handoff.')
        def guard():
            watch()
            check(not head.is_symlink() and stamp(head)==watch_head and not path.is_symlink()
                  and stamp(path)==before,'Changed private handoff')
        self.guard=guard
        self.mode='lookup' if lookup else 'local'
        self._rows=data['projections'][self.mode]['rows']
        self._history=history
        self.guard()

    def inventory(self):
        self.guard()
        return {k:(v['revision'],list(v['dependencies'])) for k,v in self._rows.items()}

    def delta(self,previous):
        """previous is an inventory() mapping, not a previous permissions grant."""
        return export.compare(previous,self.inventory(),set())

    def historical(self):
        """Existing History.rows, including unlinked accounts and authored reasons. No replacements."""
        self.guard()
        return self._history.rows

    def mappings(self,key):
        """Exact mapped spans only. Missing or partial mappings leave the legacy scope intact."""
        self.guard()
        check(key in self._rows and self._rows[key]['kind']=='research-answer','Expected an answer')
        answer=self._rows[key]['payload']
        return {k:[dict(a) for a in v['payload']['anchors'] if a['version']==answer['version']]
                for k,v in self._rows.items() if v['kind']=='assertion' and key in v['dependencies']}

    def bundle(self,key):
        self.guard()
        check(key in self._rows and self._rows[key]['kind'] in ROOTS,'Expected an authorized search root')
        records={}
        def include(k):
            if k in records:
                return
            row=self._rows[k]
            records[k]=deepcopy(row)
            for dep in row['dependencies']:
                if self._rows[dep]['kind']!='research-answer':
                    include(dep)
        include(key)
        self.guard()
        return dict(root=key,mode=self.mode,records=records,quotations=False,publication=False)
