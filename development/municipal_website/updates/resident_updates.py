"""On-demand local study. One source bank and one answer history per authority."""
import argparse
from pathlib import Path
from threading import Lock
import json
import os
import re
import sqlite3
import sys

import content_jobs as jobs
from inputs import CODE, WORK, check, digest, encode, live_epoch, live_reader, read, ro, sha, stamp
from municipal_research import permit
from municipal_research.stories import sources
import resident_followup as follow
import resident_questions as questions
import resident_sources as originals
import resident_state as state
import store
import story_inbox

PORTS={'resident-continuing':(32328,32329)}


def local_file(root,name,watched,expected=None):
    check(re.fullmatch('[a-z0-9-]+[.]json',name),'Unexpected case file')
    f=permit.private(root/name)
    check(not expected or sha(f)==expected,'Changed case input '+name)
    watched.add(f)
    return read(f)


def capture(parent, **options):
    observation=story_inbox.observe(parent,**options)
    for h in jobs.text_holds().keys() & observation['rows'].keys():
        observation['rows'][h]['reader']=False
    observation['version']=digest([observation['parent'],observation['rows']])
    return observation


def with_metadata(snapshot, changes):
    """A partial catalogue receipt never clears the rest of the catalogue."""
    rows={h:dict(row,classification=changes.get(h,row['classification']))
          for h,row in snapshot['rows'].items()}
    return dict(snapshot,rows=rows,version=digest([snapshot['parent'],rows]))


def catalogue(updates, identity, scan=None):
    if not updates:
        return {}
    if scan is None:
        with ro(updates) as db:
            row=db.execute("""select id from scans where result is not null
                and json_extract(result,'$.candidate.manifest')=? order by id desc limit 1""",
                (identity,)).fetchone()
        if not row:
            return {}
        scan=row[0]
    return story_inbox.classifications(updates,scan,identity)


def extend(snapshot, arrivals):
    """Add the observed archive rows without moving the previous evidence baseline."""
    check(not arrivals.keys() & snapshot['rows'].keys(),'An arrival cannot replace an existing row')
    rows=snapshot['rows'] | arrivals
    return dict(snapshot,rows=rows,version=digest([snapshot['parent'],rows]))


def reconsider(root, before, base, visible, row, watched, *, current, enrolled):
    """Apply a queued batch, whether new originals, classification receipts or both."""
    records=catalogue(WORK/'updates.sqlite3',before['parent'],row['scan']) if row.get('scan') else {}
    check(digest(records)==row['receipts'],'Different catalogue receipts')
    check(before['parent']==current['parent'],'Different archive edition')
    arrivals={h:current['rows'][h] for h in row.get('arrivals',[])}
    after=with_metadata(extend(before,arrivals),{h:r['after'] for h,r in records.items()})
    delta=story_inbox.changes(before,after)
    task=follow.assignment(visible,before,after,{h:publisher_hint(h) for h in delta})
    check(task and task['version']==row['job'] and
          local_file(root/'pending',row['job']+'.json',watched)==task,'Unbound investigation')
    stage=local_file(root/'reviews',row['stage']+'-reviewed.json',watched,row['approval'])
    check(row['stage']==stage['phase'],'Wrong investigation')
    review=follow.packet(root,stage,visible,CODE,watched)
    scope=read(root/'reviews'/(row['stage']+'-packet.json'))['scope']
    documents={r['sha'] for r in review[3].values() if 'page' in r}
    known={p['sha'] for q in follow.all_questions(visible).values()
           for v in q['versions'] for p in v['proof'] if 'page' in p}
    check(documents<=known | enrolled.keys(),'New original has no verified intake')
    consulted=documents & delta.keys()
    unassigned=set(row['not_enrolled'])
    check(consulted and all(task['documents'][h]['permitted'] for h in consulted)
          and set(delta)-consulted==unassigned and all(
              not task['documents'][h]['required'] for h in unassigned),
          'Unreviewed dependency or restricted source')
    if 'classification' in scope:
        check(any(scope['classification']==records[h] for h in consulted & records.keys()),
              'Unbound catalogue observation')
    result=follow.append(base,stage,review,expected=row['expected'])
    old,new=follow.all_questions(base),follow.all_questions(result)
    quiet={k for group in stage.get('unchanged',{}).values() for k in group}
    changed={k for k in new if old.get(k)!=new[k]}
    check(changed==set(row['expected']) and not (quiet & changed)
          and set(task['affected'])<=quiet|changed and set(old)<=set(new),
          'Missing disposition or unreviewed change')
    receipt=dict(job=task['version'],after=after['version'],approval=row['approval'],
        changed=sorted(changed),unchanged=sorted(set(old)-changed),retained=sorted(quiet),
        consulted=sorted(consulted),not_enrolled=sorted(unassigned),
        metadata={h:v['classification'] for h,v in after['rows'].items() if v['classification']})
    return result,after,receipt


def check_originals(root,code,definition,watched):
    """An access receipt belongs to a particular source and authority."""
    result={}
    for file,pin in definition['originals'].items():
        record=local_file(root/'reviews',file,watched,pin)
        info=record['info']
        h=info['sha']
        check(info['name']==definition['name'] and info['code']==code and h not in result
              and record==originals.prepare(root,code,h,[int(p) for p in record['images']]),
              'Source binding, authority or page image changed')
        result[h]=info
        watched.update(root/'originals'/row['file'] for row in record['images'].values())
    return result


def watch(watched,previous,code,identities):
    files={p:stamp(p) for p in watched}
    epoch=None
    def verify():
        nonlocal epoch
        previous()
        check(all(not p.is_symlink() and stamp(p)==s for p,s in files.items()),
              'Stale investigation. Reopen the current local edition.')
        check(not jobs.text_holds().keys() & identities.keys(),'Access withdrawn')
        new=live_epoch([store.CORPUS])
        if epoch!=new:
            for h,item in identities.items():
                check(originals.original(code,h)[1]==item,'Source metadata or permission changed')
            check(new==live_epoch([store.CORPUS]),'Archive changed while reading permissions')
            epoch=new
    verify()
    return verify


def assemble(root, code, *, baseline=None):
    check(root.is_relative_to(WORK) and permit.private(root)==root,'Expected private study')
    watched=set()
    config=local_file(root,'intake.json',watched)
    check(config['publication'] is config['dispatch'] is config['human'] is False,
          'Not a private evaluation')
    profile=config['authority'][str(code)]
    check(permit.private(root/'reviews')==root/'reviews','Invalid evidence directory')
    local_file(root,'criteria.json',watched,config['criteria'])
    for name,pin in config.get('verification',{}).items():
        if name.startswith('wording-') or code==CODE:
            local_file(root/'reviews',name,watched,pin)
    is_main=code==CODE
    parent=jobs.latest()[1] if is_main else None
    if is_main:
        jobs.same_release(config['parent'],parent)
        previous=Path(config['previous'])
        site,prior,earlier=baseline or questions.assemble(previous)
        check(prior==config['previous_edition'],'Different historical reference')
        data=site['resident_questions']
        full=local_file(root,'archive.json',watched,config['archive'])
        current=capture(parent)
        live=story_inbox.changes(full,current)
        changed=questions.affected(questions.inventory_rows(data),set(live))
        check(not changed,'Previously used sources changed. Revalidate affected historical questions.')
    else:
        earlier=lambda:None
        prior=None
        site={}
        data=dict(projects=[],interests=[],notices=[],as_of=config['as_of'])
    check(config['as_of']==data['as_of'],'Mismatched reference dates')
    originals_by_hash=check_originals(root,code,profile,watched)
    pending=set(originals_by_hash)
    if is_main:
        check(not set(live)&pending and all(full['rows'][h]['reader'] for h in pending),
              'Unreviewed source change')
        check(all(site['source_copies'].get(h)==info['doc'] for h,info in originals_by_hash.items()),
              'Private Reader does not carry this source version')
        def observation():
            rows={h:v for h,v in full['rows'].items() if h not in pending}
            return dict(parent=full['parent'],rows=rows,version=digest([full['parent'],rows]))
    else:
        def observation():
            return follow.observe(code,{h:v for h,v in originals_by_hash.items() if h not in pending})
    before=observation()
    chain=[]
    def receipt(phase,inputs):
        chain.append((data,dict(code=code,data=digest(data),phase=phase,inputs=inputs)))
    if data['projects']:
        receipt('retained',dict(edition=prior,archive=before['version']))
    for row in profile['stages']:
        stage=local_file(root/'reviews',row['tag']+'-reviewed.json',watched,row['digest'])
        review=follow.packet(root,stage,data,code,watched)
        originals_in_review={r['sha'] for r in review[3].values()}
        actual=pending & originals_in_review
        check(actual and sorted(actual)==row['new'] and stage['phase']==row['tag'],
              'Missing arrival or use of future evidence')
        # Original publisher metadata can suggest where to look, never prove relevance.
        pending-=actual
        now=observation()
        hints={h:publisher_hint(h) for h in actual}
        task=follow.assignment(data,before,now,hints)
        check(task and task['documents'].keys()==actual,'Mismatched archive observation')
        previous_data=data
        data=follow.append(data,stage,review,expected=row['expected'])
        check(digest(data)==row['result'],'Unexpected reviewed revision')
        old,new=follow.all_questions(previous_data),follow.all_questions(data)
        changed=sorted(k for k,v in new.items() if v!=old.get(k))
        check(changed==sorted(row['expected']) and set(task['affected'])<=set(changed),
              'Unexpected question impact')
        receipt(row['tag'],dict(job=task['version'],docs=task['documents'],after=now['version'],
                                approval=row['digest'],changed=changed,unchanged=sorted(set(old)-set(changed))))
        before=now
    check(not pending,'Missing source disposition')
    import resident_lenses
    raw=data
    data=resident_lenses.enrich(raw,code,profile['name'],root,parent,watched)
    receipt('resident',dict(index=digest(data['continuing'])))
    if is_main and (root/'continued.json').exists():
        approved=local_file(root,'continued.json',watched)
        check(approved['intake']==sha(root/'intake.json'),'Changed investigation intake')
        for row in approved['updates']:
            if row.get('originals'):
                extra=check_originals(root,code,dict(name=profile['name'],originals=row['originals']),watched)
                check(all(current['rows'][h]['reader'] and site['source_copies'].get(h)==info['doc']
                          for h,info in extra.items()),'Not authorized in this Reader')
                originals_by_hash.update(extra)
            raw,before,details=reconsider(root,before,raw,data,row,watched,
                                          current=current,enrolled=originals_by_hash)
            added=before['rows'].keys()-full['rows'].keys()
            if added:
                details['added']={h:before['rows'][h] for h in sorted(added)}
            data=resident_lenses.enrich(raw,code,profile['name'],root,parent,watched,
                                        revision=row['navigation'])
            check(digest(data)==row['result'],'Unexpected reviewed update')
            receipt('reviewed',details)
    guard=watch(watched,earlier,code,originals_by_hash)
    return dict(site,resident_questions=data),chain,guard


def publisher_hint(h):
    """Archive wording for navigation. No substantive interpretation."""
    with live_reader(store.CORPUS) as db:
        row=db.execute('select metadata_json from documents where sha256=?',(h,)).fetchone()
    if not row:
        return ''
    m=json.loads(row[0])
    return ' '.join((m.get(k) or '') for k in ('publisher_title','publisher_page_title','publisher_link_text'))[:600]


def build(root,code,*,baseline=None):
    home=root/'state'/str(code)
    expected=state.pointer(home)
    site,chain,guard=assemble(root,code,baseline=baseline)
    resident=jobs.latest()[1]/'site/resident' if code==CODE else None
    folder,history=state.activate(root,code,chain,guard,resident=resident,expected=expected)
    files={p:stamp(p) for p in [folder/'receipt.json',folder/state.export.DB,home/'current.json']}
    def active():
        guard()
        check(all(not p.is_symlink() and stamp(p)==s for p,s in files.items())
              and state.pointer(home)==folder.name,'Local edition changed')
    active()
    return site,folder,history,active


def rescan(root, *, scan=None, updates=None):
    """A new investigation is queued once, irrespective of resident count.

    Even when an old approval has expired, report affected IDs. Do not return
    stored answer text, do not attempt to open newly withdrawn sources.
    """
    profile=read(permit.private(root/'intake.json'))
    archive=permit.private(root/'archive.json')
    parent=jobs.latest()[1]
    check(sha(archive)==profile['archive'] and
          jobs.same_release(profile['parent'],parent)==read(archive)['parent'],'Changed parent scan')
    old=read(archive)
    home=root/'state'/str(CODE)
    key=state.pointer(home)
    record=state.verify_packet(permit.private(home/key),key)
    check(record['body']['code']==CODE,'Mismatched authority')
    data=record['body']['data']
    inputs=record['body']['review']['inputs']
    metadata=inputs.get('metadata',{})
    old=with_metadata(extend(old,inputs.get('added',{})),metadata)
    receipts=catalogue(updates,old['parent'],scan)
    now=with_metadata(capture(parent),metadata|{h:r['after'] for h,r in receipts.items()})
    changes=story_inbox.changes(old,now)
    hints={h:publisher_hint(h) for h in changes if now['rows'].get(h,{}).get('reader')}
    task=follow.assignment(data,old,now,hints)
    if not task:
        return dict(changes=0,edition=key,queued=False)
    denied={h for h,v in task['documents'].items() if not v['permitted']}
    remaining=follow.all_questions(follow.without(data,denied))
    withheld=sorted(set(follow.all_questions(data))-remaining.keys())
    out=state.private_folder(root/'pending')/(task['version']+'.json')
    with state.lock(home),state.lock(out.parent):
        check(state.pointer(home)==key,'Another reviewed update finished during this scan')
        if out.exists():
            check(read(permit.private(out))==task,'Conflicting queued investigation')
            queued=False
        else:
            sources.save(out,task)
            queued=True
    return dict(changes=len(changes),affected=task['affected'],withheld=withheld,
                edition=key,queued=queued,case=str(out))


def open_pair(root,parent,identity,name):
    check(name in PORTS and parent==jobs.latest()[1] and sha(parent/'release.json')==identity,
          'Changed Reader parent')
    site,folder,_,guard=build(root,CODE)
    checking=Lock()
    def allowed():
        try:
            with checking:
                guard()
            return True
        except (ValueError,KeyError,OSError,sqlite3.Error) as exc:
            print('Local investigation withheld:',exc,file=sys.stderr)
            return False
    def answer(payload):
        check(set(payload)=={'resident_search'} and allowed(),'Only reviewed local lookup is available')
        with checking:
            return state.lookup(folder,CODE,payload['resident_search'],guard=guard)
    return dict(timeline=encode(site).encode(),edition=folder.name,answer=answer),allowed


def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--serve',action='store_true')
    p.add_argument('--city',type=int,default=CODE)
    p.add_argument('--port',type=int)
    p.add_argument('--scan',action='store_true')
    p.add_argument('--classification-scan',type=int)
    args=p.parse_args()
    root=permit.private(args.root.resolve(strict=True))
    check(root.is_relative_to(WORK),'Expected a private study')
    if args.scan:
        check(args.city==CODE and not args.serve,'Scan the enrolled archive only')
        print(encode(rescan(root,scan=args.classification_scan,updates=WORK/'updates.sqlite3')))
    elif args.serve and args.city==CODE:
        import reader
        parent=jobs.latest()[1]
        reader.serve(parent,'resident-continuing',sha(parent/'release.json'),registered_case=root)
    elif args.serve:
        import resident_transfer
        resident_transfer.serve(root,args.city,args.port)
    else:
        _,folder,history,_=build(root,args.city)
        print(encode(dict(authority=args.city,local=str(folder),history=history)))


if __name__=='__main__':
    main()
