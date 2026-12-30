"""Private Katzrin change intake. Read the retained edition and owner archive without writing either."""
import json
from pathlib import Path
import shutil

from inputs import CITY, check, digest, read, ro, sha
import story_changes
import story_preview as preview
from municipal_research import permit, qualification
from municipal_research.stories import sources


def baseline(parent):
    """Only reviewed public-facing fields serve as navigation. Never pass website copy as evidence."""
    manifest=read(parent/'release.json')
    path=parent/'site/resident/timeline.json'
    check(manifest.get('preview_only') and not manifest.get('synthetic') and not manifest.get('replay')
          and manifest.get('resident_scope_approved') is False
          and sha(path)==manifest['files']['resident/timeline.json'], 'Expected retained Katzrin release')
    timeline=read(path)
    check(timeline['issues'] and all(i['city']==CITY for i in timeline['issues']), 'Wrong municipality')
    return sha(parent/'release.json'),timeline,manifest


def catalogue(timeline):
    """Short handles for navigation, stable Reader IDs for the private merge."""
    groups={i['id']:dict(id=i['id'],title=i['title'],events={},questions={}) for i in timeline['issues']}
    check(len(groups)==len(timeline['issues']), 'Ambiguous Reader project')
    for k,v in timeline['events'].items():
        group=groups[v['issue']]['events']
        group['E'+str(len(group)+1)]=dict(id=k,title=v['heading'],text=v['body'],
            date=v.get('observed',''),sha=v['source']['sha'],pages=v.get('pages',[]))
    for q in timeline['questions']:
        if q.get('issue') in groups:
            group=groups[q['issue']]['questions']
            group['Q'+str(len(group)+1)]=dict(id=q['id'],title=q['title'],text=q['answer'])
    return {'T'+str(i):row for i,row in enumerate(groups.values(),1)}


def subject_context(timeline,directory):
    """Reader context for locating prior work. Only signed original pages can support new copy."""
    issues={i['id']:i for i in timeline['issues']}
    decisions={}
    for record in timeline.get('records',[]):
        if record.get('is_decision') and record.get('milestone'):
            decisions.setdefault((record.get('issue'),record['milestone']),[]).append(dict(
                role=record.get('role',''),action=(record.get('decision_type') or {}).get('label_he','')))
    result={}
    for handle,topic in directory.items():
        issue=issues[topic['id']]
        fields={k:issue[k] for k in ('status','place','affected','why','gap') if issue.get(k)}
        # Reuse the same event handles as the existing placement contract. No database
        # paths, private decisions, model opinions or evaluator notes enter the packet.
        prior={}
        for event,v in topic['events'].items():
            rows=decisions.get((topic['id'],v['id']))
            if rows:
                prior[event]=rows
        result[handle]=dict(fields=fields,decisions=prior)
    return result


def classifications(path,scan,parent):
    """Use reviewed before/after receipts only. A catalogue observation cannot approve publication."""
    with ro(path) as db:
        row=db.execute('select result from scans where id=?',(scan,)).fetchone()
    check(row and row[0],'Unknown completed scan')
    data=json.loads(row[0])
    check(data['scan']==scan and data['candidate']['manifest']==parent,'Scan refers to another edition')
    changes={}
    for r in data['items']:
        if not (r.get('state')=='eligible' and r.get('completion') and r.get('exact') and r.get('receipt')):
            continue
        h=r['sha']
        check(h not in changes and r['doc']==preview.knowledge.doc(h),'Ambiguous classification')
        changes[h]={k:r[k] for k in ('before','after','receipt','run','fields','item')}
    return changes


def observation(parent, inventory, allowed, metadata):
    rows={h:dict(owner=item['owner'],file=item['file'],reader=h in allowed,
                 classification=metadata.get(h,{})) for h,item in inventory.items()}
    return dict(parent=parent,rows=rows,version=digest([parent,rows]))


def changes(old,now):
    """A prior date or unchanged PDF hash is never a reason to ignore a changed record."""
    for v in (old,now):
        check(v['version']==digest([v['parent'],v['rows']]),'Stale archive observation')
    before,after=old['rows'],now['rows']
    diff={}
    for h in sorted(before.keys()|after.keys()):
        a,b=before.get(h),after.get(h)
        if a==b:
            continue
        if not b:
            kind='withdrawn'
        elif not a:
            kind='first_seen'
        elif a['reader'] and not b['reader']:
            kind='reader_withdrawn'
        elif a['classification']!=b['classification']:
            kind='reclassified'
        elif a.get('reading')!=b.get('reading') or a['owner']!=b['owner']:
            kind='record_changed'
        elif a['file']!=b['file']:
            kind='binding_changed'
        else:
            kind='reader_available'
        diff[h]=dict(kind=kind,before=digest(a),after=digest(b))
    return diff


def observe(parent, *, updates=None, scan=None):
    identity,timeline,manifest=baseline(parent)
    receipts=classifications(updates,scan,identity) if updates else {}
    return observation(identity,story_changes.inventory({}),set(preview.eligible_originals(timeline,manifest)),
                       {h:r['after'] for h,r in receipts.items()})


def prepare(bank,root,parent,old,current,selected):
    """Narrow the enrolled bank. Nothing can expand its grants or enter from evaluation material."""
    identity,timeline,manifest=baseline(parent)
    check(identity==current['parent'] and not root.exists(),'Unexpected parent or used research destination')
    delta=changes(old,current)
    keys=sorted(set(selected))
    check(keys and len(keys)==len(selected) and set(keys)<=delta.keys() and
          all(delta[h]['kind'] not in ('withdrawn','reader_withdrawn') for h in keys),
          'Expected distinct changed, active originals')
    snap=read(permit.private(bank/'snapshot.json'))
    check(set(keys)<=snap['objects'].keys(), 'Enroll the changed originals before research')
    prior=read(permit.private(bank/'permissions.json'))
    sources.check(snap,bank,keys)
    cached=qualification.load_catalogue(bank,snap)
    allowed=set(preview.eligible_originals(timeline,manifest))
    for h in keys:
        v=current['rows'][h]
        check(prior[h]['owner']==v['owner'] and prior[h]['file']==v['file']
              and v['reader']==(h in allowed) and sha(bank/(h+'.pdf'))==h,
              'Different document, catalogue or source permission')
        check(any(t.strip() for t in cached[h]['words'].values()),'Scanned original needs separate review')
    root.mkdir(mode=0o700)
    for h in keys:
        shutil.copyfile(bank/(h+'.pdf'),root/(h+'.pdf'))
        (root/(h+'.pdf')).chmod(0o600)
    sources.save(root/'permissions.json',{h:prior[h] for h in keys})
    subset=dict(snap,objects={h:snap['objects'][h] for h in keys})
    snap=qualification.save_catalogue(root,subset,{h:cached[h] for h in keys})
    sources.save(root/'snapshot.json',snap)
    batch={h:dict(**delta[h],classification=current['rows'][h]['classification']) for h in keys}
    return dict(parent=identity,previous=old['version'],observation=current['version'],
                documents=batch,subjects=catalogue(timeline))


def checked(case,identity,base,scope):
    path=permit.private(case/'desk.json')
    doc=read(path)
    check(scope.get('desk')==digest(doc)==sha(path) and doc['parent']==identity
          and doc['subjects']==catalogue(base) and set(doc['documents'])==set(read(case/'permissions.json')),
          'Different editorial context or batch')
    return doc


def inspect_changes(parent,previous, *, updates,scan):
    """Read-only work list. Keep unchanged rows and noneligible documents out of research."""
    current=observe(parent,updates=updates,scan=scan)
    delta=changes(previous,current) if previous is not None else {}
    pending={h:r for h,r in delta.items() if r['kind'] not in ('withdrawn','reader_withdrawn')}
    restricted=sorted(set(delta)-pending.keys())
    return current,dict(baseline=previous is None,version=current['version'],parent=current['parent'],
                        changed=pending,withdrawn=restricted,research_started=False,publication=False)


if __name__=='__main__':
    import argparse
    import os
    from inputs import WORK,encode
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('parent',type=Path,help='Verified private Reader candidate directory')
    parser.add_argument('--scan',required=True,type=int,help='Website Updates scan that produced that edition')
    parser.add_argument('--previous',type=Path,help='Prior private observation')
    parser.add_argument('--save',type=Path,help='Unused observation filename')
    parser.add_argument('--bank',type=Path,help='Enrolled research bank')
    parser.add_argument('--prepare',type=Path,help='New private case for the selected originals')
    parser.add_argument('--select',action='append',default=[],metavar='FULL_SHA256')
    args=parser.parse_args()
    parent=args.parent.resolve(strict=True)
    old=read(permit.private(args.previous.absolute())) if args.previous else None
    current,report=inspect_changes(parent,old,updates=WORK/'updates.sqlite3',scan=args.scan)
    if args.prepare or args.bank or args.select:
        if not (args.prepare and args.bank and args.select and old):
            parser.error('Use --prepare with --bank, --previous and at least one --select')
        if not report['changed']:
            report['skipped']='No eligible changes'
        else:
            root=args.prepare.absolute()
            desk=prepare(args.bank.resolve(strict=True),root,parent,old,current,args.select)
            sources.save(root/'editorial-input.json',desk)
            report.update(prepared=str(root),input=digest(desk))
    if args.save:
        sources.save(args.save,current)
    print(encode(report))
