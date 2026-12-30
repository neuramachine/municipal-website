"""Paired private Readers for the retained and proposed resident answer editions."""
from pathlib import Path
import sqlite3
import sys
from threading import Lock

import content_control as control
import content_jobs as jobs
from inputs import check,CODE,digest,encode,live_epoch,live_reader,read,read_attempts,sha,stamp,WORK
import store
from municipal_research import permit
from municipal_research.stories import sources
import resident_dispatch as dispatch
import resident_intake as intake
import resident_revision as revision
import resident_state as state
import story_inbox

PORTS={'resident-local-'+name:(port-1,port) for name,port in control.companions.items()}
# Local, read-only comparisons can coexist with the operator's active test.
# No HTTP request supplies a path or changes either operator workspace.
INSPECTIONS={'review-a':32341,'review-b':32345,'local-review':32349}
PORTS.update({'resident-local-'+mode+'-'+side:(first+i-1,first+i)
              for mode,first in INSPECTIONS.items() for side,i in (('before',0),('after',2))})


def validate(home,case,key):
    item=intake.load(home,'queue',case)
    base=intake.load(home,'editions',item['base'])
    seen,n,parent=intake.observe(base)
    check(state.pointer(home)==key and read(permit.private(home/'observed.json'))['case']==case
          and digest(seen)==item['observation'],'Evidence or edition changed. Scan resident updates again.')
    result=None
    if (home/'proposals'/(case+'.json')).exists():
        result=revision.proposal(home,case)
        check(key in (result['target'],result['base']) and result['base']==item['base']
              and result['scope']==item['observation'],'Outdated proposal')
    else:
        check(key==item['base'],'The comparison has moved on')
    return item,base,seen,n,parent,result


def prepare(home,case,key):
    item,base,seen,_,parent,result=validate(home,case,key)
    if result:
        views={k:result[k] for k in ('before','after')}
    else:
        _,site,_=story_inbox.baseline(parent)
        views=dict(before=revision.materialize(home,key,base,seen,site,parent))
    check(state.pointer(home)==key,'Edition changed before preview')
    opened=dict(case=case,**views)
    if not (home/'open.json').exists() or read(permit.private(home/'open.json'))!=opened:
        intake.put(home,'open.json',opened,replace=True)
    return views


def watched(home,base,seen,folder,parent,opened,result):
    paths={home/'open.json',folder/'receipt.json',folder/state.export.DB,parent/'release.json'}
    paths.update(home/'editions'/(opened[k]['edition']+'.json') for k in ('before','after') if k in opened)
    live=sources.available()
    denied=set(seen['denied'])
    protected=set(base['bindings'])-denied
    grants=base['web']
    if result:
        paths.add(home/'proposals'/(opened['case']+'.json'))
        if 'screen' in result:
            paths.add(revision.screen_path(home,opened['case']))
        job=dispatch.folder(home,opened['case'])
        paths.update(job/name for name in ('intake.json','review/replay.json','case/desk.json',
                     'case/snapshot.json','case/permissions.json'))
        snapshot=read(permit.private(job/'case/snapshot.json'))
        sources.check(snapshot,job/'case',snapshot['objects'])
        protected.update(snapshot['objects'])
        paths.update(job/'case'/(h+'.pdf') for h in snapshot['objects'])
    paths.update(Path(live[h]['path']) for h in protected)
    site=parent/'site/resident'
    for h,record in grants.items():
        if h in denied:
            continue
        paths.add(WORK/'web-rights'/(record['grant']+'.json'))
        paths.add(site/'official-web.json')
        text=site/'web-copies'/(h+'.txt')
        if text.is_file():
            paths.add(text)
        else:
            paths.update({site/'corpus.sqlite3',site/'official-sources.zip'})
            with live_reader(store.CORPUS) as db:
                row=db.execute('select source_path from documents where id=? and sha256=?',('doc-'+h[:20],h)).fetchone()
            check(row and sha(Path(row[0]))==h,'Changed archived web original')
            paths.add(Path(row[0]))
        root=intake.web.HOME/'jobs'/record['job']/'case'
        paths.update({root/'snapshot.json',root/'permissions.json'})
    revoked=[WORK/'web-rights'/(v['grant']+'.revoked') for h,v in grants.items() if h not in denied]
    markers={p:stamp(p) for p in paths}
    last=None
    def guard():
        nonlocal last
        if result:
            check(revision.screen_path(home,opened['case']).exists()==('screen' in result),
                  'The independent review changed. Reopen the comparison.')
        check(all(not p.is_symlink() and stamp(p)==s for p,s in markers.items()) and
              not any(p.exists() for p in revoked) and not protected.intersection(jobs.text_holds()),
              'Changed source, approval or research hold')
        check(state.pointer(home) in {opened[k]['edition'] for k in ('before','after') if k in opened}
              and read(permit.private(home/'observed.json'))['case']==opened['case'],'Superseded comparison')
        # The parent Reader independently guards all its admission ledgers. For the
        # resident overlay, only the archive and selected scan supply live data.
        dependencies=[store.CORPUS,WORK/'updates.sqlite3']
        for _ in read_attempts():
            epoch=live_epoch(dependencies)
            if last==epoch:
                return
            try:
                now,_,current=intake.observe(base)
            except (OSError,ValueError,sqlite3.Error):
                if epoch!=live_epoch(dependencies):
                    continue
                raise
            check(now==seen and sha(current/'release.json')==seen['archive']['parent'],
                  'Changed source rights or Reader')
            if epoch==live_epoch(dependencies):
                last=epoch
                return
        raise ValueError('Could not verify stable source rights')
    guard()
    return guard


# The researcher assigns views. These labels only route an already reviewed answer.
SECTIONS={
    'issue':('נושאים','topics'), 'story':('סיפורים','projects'), 'timeline':('ציר זמן','projects'),
    'decision-referral':('הפניות לבדיקת החלטה · טרם אושרו',''),
    'commitment':('התחייבויות','finance'), 'finance':('כסף ומימון','finance'),
    'financial_execution':('ביצוע תקציבי','finance'), 'place':('מקומות','area'),
    'participation':('שיתוף הציבור','topics'), 'fact_check':('בדיקת עובדות','insights'),
    'official':('בעלי תפקידים','officials'), 'committee':('ועדות','officials'),
    'planning':('תכנון','topics'), 'connection':('קשרים','insights'),
    'service':('שירותים','topics'), 'directory':('מדריך','officials'),
    'comparison':('השוואות','insights'), 'chain':('השתלשלות האירועים','insights'),
    'insight':('מגמות ואירועים','insights'), 'tender':('מכרזים','topics'),
}


def reader_sections(data,sources):
    """Use only the latest version of each answer from the verified Reader packet."""
    result={}
    for project in data['projects']:
        for question in project['questions']:
            latest=question['versions'][-1]
            if 'knowledge' not in latest:
                continue
            check(latest.get('review') and latest['proof'] and all(
                sources.get(s['sha'])==s['doc'] for s in latest['proof']),'Unbound Reader section')
            for key in dict.fromkeys(latest['knowledge']['views']):
                check(key in SECTIONS,'Unsupported section')
                label,tab=SECTIONS[key]
                group=result.setdefault(key,dict(id=key,label=label,tab=tab,items=[]))
                group['items'].append(dict(question=question['id'],revision=latest['revision']))
    return list(result.values())


def open_pair(home,parent,identity,name):
    key=name.removeprefix('resident-local-')
    mode,side=key.rsplit('-',1)
    study=mode in INSPECTIONS
    check(name in PORTS and parent==jobs.latest()[1]
          and sha(parent/'release.json')==identity,'Wrong private Reader or authority')
    if study:
        check(home.is_relative_to(WORK) and permit.private(home)==home and
              home not in [v[0] for v in control.resident.values()],'Expected a separate private simulation')
    else:
        check(home==control.resident[mode][0],'Wrong operator workspace')
    opened=read(permit.private(home/'open.json'))
    case=opened['case']
    item,base,seen,_,source,result=validate(home,case,state.pointer(home))
    if study:
        check(result and base['mode']==('local' if mode=='local-review' else 'simulation')
              and set(opened)=={'case','before','after'},
              'Only a completed private comparison can be inspected')
    if mode=='local-review':
        import resident_delivery
        resident_delivery.verify(home,result['target'])
    info=opened[side]
    view=info['view']
    folder=permit.private(home/'views'/view)
    record=state.verify_packet(folder,view)
    data=record['body']['data']
    review=record['body']['review']
    check(identity==seen['archive']['parent']==review['reader'] and source==parent
          and review['edition']==info['edition'] and record['index']==info['index']
          and record['body']['code']==CODE and not review['publication'],'Unbound preview')
    if result:
        desk,verified=dispatch.reviewed(home,case)
        check(digest(verified)==result['review'] and result[side]==info,'Unbound comparison')
    else:
        check(side=='before' and info['edition']==item['base'],'No reviewed proposal')
    edition=intake.load(home,'editions',info['edition'])
    check(data==revision.visible_data(edition,seen,updated=side=='after'),
          'Selected questions no longer match this edition')
    _,site,_=story_inbox.baseline(parent)
    projected,links,refs=revision.overlay(site,data)
    check(digest(projected)==info['content']==review['content'] and
          links==review['links'] and refs==review['referrals'],'Mixed presentation and search evidence')
    # Bind destinations while review and citation metadata are still available.
    sections=reader_sections(data,projected['source_copies'])
    # Only the private evidence inventory needs the translated passages and grant bindings.
    for q in intake.follow.all_questions(data).values():
        for v in q['versions']:
            v.pop('knowledge',None)
            for proof in v['proof']:
                for field in ('image','grant','source_review'):
                    proof.pop(field,None)
    checking=Lock()
    guard=watched(home,base,seen,folder,parent,opened,result)
    def allowed():
        try:
            with checking:
                guard()
            return True
        except (ValueError,KeyError,OSError,sqlite3.Error) as e:
            print('Private comparison withheld',e,file=sys.stderr)
            return False
    def answer(payload):
        check(set(payload)=={'resident_search'},'Only reviewed local lookup is available')
        with checking:
            return state.lookup(folder,CODE,payload['resident_search'],guard=guard,pinned=lambda:view)
    return dict(timeline=encode(projected).encode(),edition=view,answer=answer,sections=sections),allowed
