"""Run or replay independent, private research on active versions in the Katzrin archive."""
from datetime import date
import argparse
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from inputs import CITY,NAME,WORK,check,digest,encode,read,ro,sha
import content_jobs as jobs
import source_html
import story_approval
import story_review
import story_worker_copy
from municipal_research import permit,qualification
from municipal_research.stories import runtime,series,sources,web_snapshots as web

HOME=WORK/'content'/'web'


def capture(parent,h):
    """Derive the body from the intact archive, never a search snippet or generated answer."""
    check(re.fullmatch('[0-9a-f]{64}',h),'Use the complete snapshot hash')
    release=read(permit.private(parent/'release.json'))
    check(release['preview_only'] and not release.get('replay') and not release.get('synthetic'),
          'Use a genuine private Reader edition')
    root=parent/'site/resident'
    def checked(name):
        f=permit.private(root/name)
        check(sha(f)==release['files']['resident/'+name],'Different retained '+name)
        return f
    doc='doc-'+h[:20]
    pages=read(checked('official-web.json'))
    check(pages['city']==CITY and doc not in pages['hidden'],'Withdrawn or unrelated webpage')
    matching=[p for p in pages['pages'] if p['doc']==doc]
    if matching:
        p,=matching
        check(p['city']==CITY and p['sha']==h and p['active'] and p['receipt']
              and sha(checked('web-copies/'+h+'.txt'))==h,'Inactive or changed text snapshot')
        raw=(root/'web-copies'/(h+'.txt')).read_text()
        check(all(s in raw for s in p['blocks']),'Detached web text')
        blocks=p['blocks']
        item=dict(doc=doc,title=p['title'],media='text/plain',url=p['final_url'],captured=p['retrieved'],
                  registry=digest(p),receipt=p['receipt'],original=p['original_sha'])
    else:
        check(release['citations'].get(doc)==h,'No active source version')
        with ro(checked('corpus.sqlite3')) as db:
            row=db.execute("""select metadata_json from documents where id=? and sha256=? and municipality=?
                and retrieval_status='native_text_indexed' and media_type='text/html' and source_path=?""",
                (doc,h,NAME,doc+'.html')).fetchone()
            check(row,'Not a searchable official HTML capture')
            meta=json.loads(row[0])
            check(meta.get('source_capture_type')=='official_web_page' and not meta.get('restrictions')
                  and meta.get('source_permissions') is None,'No authority to research this capture')
            urls={r[0] for r in db.execute('select url from source_urls where document_id=?',(doc,))}
        check(len(urls)==1,'Ambiguous webpage provenance')
        url=urls.pop()
        raw=web.verify_html(h,dict(doc=doc),root)
        article=source_html.read(raw.decode('utf-8-sig'),origin=url,clean=True)
        check(article and article['text'].strip(),'No complete readable content in the capture')
        blocks=[s for s in article['text'].splitlines() if s.strip()]
        item=dict(doc=doc,title=meta.get('publisher_title') or meta.get('catalog_title') or doc,
                  url=url,media='text/html',captured=None,original=h,registry=digest(meta),
                  parser=sha(Path(source_html.__file__)))
    parts=urlsplit(item['url'])
    check(parts.scheme=='https' and not parts.username and not parts.password and
          (parts.hostname or '').removeprefix('www.') in ('katsrin.com','katsrin.co.il')
          and blocks and all(b.strip() for b in blocks),'Unverified municipal webpage')
    # No PDF locator or inferred publication date. One handle per archive section.
    return dict(item,pages=0,words={str(i):b for i,b in enumerate(blocks,1)})


def recheck(job, *, closed=False):
    """Reconstruct the approved text at both ends of the worker boundary."""
    case=job/'case'
    snap=read(permit.private(case/'snapshot.json'))
    parent=jobs.latest()[1]
    check(snap.get('format')==web.FORMAT and snap['parent']==sha(parent/'release.json') and
          (snap['edition']==parent.name or closed and
           jobs.same_release(WORK/'candidates'/snap['edition'],parent)==snap['parent']),
          'Newer Reader edition. Check for changed webpages.')
    sources.check(snap,case)
    entries=qualification.load_catalogue(case,snap)
    for h,e in entries.items():
        check(e==dict(capture(parent,h),grant=snap['objects'][h]['grant']),'Different original archive text')
    return snap


def prepare(hashes,owner_reference):
    """Local operator only. A Reader grant by itself cannot send any webpage to a model."""
    check(owner_reference.strip() and 1<=len(hashes)<=5 and len(hashes)==len(set(hashes)),
          'Use one to five distinct, explicitly authorized captures')
    scan,parent=jobs.latest()
    identity=sha(parent/'release.json')
    registration=jobs.settings(jobs.folder('simulation'))['registration']
    standing=story_approval.policy(registration)
    check(standing,'Missing standing private research authority')
    entries={h:capture(parent,h) for h in sorted(hashes)}
    web.packet({h:dict(item,grant='') for h,item in entries.items()})
    grants={}
    objects={}
    for h,item in entries.items():
        g=dict(city=4100,sha=h,uses=web.USES,owner_reference=owner_reference,
               parent=identity,content=digest(item))
        grants[h]=g
        item['grant']=digest(g)
        objects[h]=dict(kind='source',sha=h,grant=digest(g),rights=web.USES,publisher_date=None,
                        publisher=urlsplit(item['url']).hostname)
    # One immutable operation per exact set, even across restarts.
    job=HOME/'jobs'/str(int(digest([identity,sorted(entries)])[:24],16))
    job.mkdir(mode=0o700,parents=True)
    case=job/'case'
    case.mkdir(mode=0o700)
    rights=WORK/'web-rights'
    rights.mkdir(mode=0o700,exist_ok=True)
    permit.private(rights)
    for g in grants.values():
        path=rights/(digest(g)+'.json')
        if not path.exists():
            sources.save(path,g)
        check(sha(permit.private(path))==digest(g) and not path.with_suffix('.revoked').exists(),
              'Withdrawn private capture permission')
    snapshot=dict(format=web.FORMAT,city=4100,parent=identity,edition=parent.name,
                  horizon=date.today().isoformat(),objects=objects,synthetic=False)
    sources.save(case/'permissions.json',grants)
    sources.save(case/'snapshot.json',qualification.save_catalogue(case,snapshot,entries))
    recheck(job)
    desk=dict(archive_research=web.FORMAT,deliveries=[sorted(entries)],documents=objects,parent=identity,
              previous=digest([]),observation=digest(objects),subjects={k:dict(title=v['title']) for k,v in entries.items()},
              standing=standing)
    limits=series.capacity(desk,dict(runtime.LIMITS,images=16))
    intake=dict(mode='simulation',parent=str(parent),scan=scan,observations=objects,
                archive_research=web.FORMAT,budget=limits,deliveries=desk['deliveries'])
    desk.update(intake=digest(intake),budget=limits)
    op=job/'operator'
    files=story_worker_copy.prepare(op/'worker')
    story_worker_copy.retain_release(files)
    sources.save(job/'intake.json',intake)
    sources.save(op/'files.json',files)
    sources.save(op/'registration.json',dict(id=registration))
    sources.save(op/'input.json',desk)
    finish_preflight(job)
    return job


def finish_preflight(job):
    """An occupied model connection can interrupt startup before a plan exists."""
    check(job.parent==HOME/'jobs' and job.name.isdigit() and permit.private(job)==job,
          'Unknown local research job')
    op=job/'operator'
    check(not any((job/name).exists() for name in ('case/research.sqlite3','case/desk.json',
              'operator/preflight.json','operator/plan.json','review')),'Preflight already recorded')
    snap=recheck(job)
    intake=read(permit.private(job/'intake.json'))
    desk=read(permit.private(op/'input.json'))
    hashes=sorted(snap['objects'])
    check(job.name==str(int(digest([snap['parent'],hashes])[:24],16)) and
          intake['archive_research']==desk['archive_research']==web.FORMAT and
          desk['intake']==digest(intake) and desk['parent']==snap['parent'] and
          intake['observations']==desk['documents']==snap['objects'] and
          desk['deliveries']==intake['deliveries']==[hashes],'Different archived study')
    files=read(permit.private(op/'files.json'))
    release=permit.private(WORK/'replay-releases'/digest(files))
    check(read(permit.private(release/'release.json'))['files']==files,'Unregistered worker')
    story_worker_copy.verify_tree(release,files)
    story_worker_copy.verify_tree(op,files)
    jobs.worker(job,'prepare')
    recheck(job)
    story_approval.issue(job)


def current(job):
    check(job.parent==HOME/'jobs' and job.name.isdigit(),'Unknown local research job')
    snapshot=recheck(permit.private(job),closed=True)
    replay=story_worker_copy.audit_closed(job/'case')
    check(replay==read(permit.private(job/'review/replay.json')) and replay['phase']=='archived webpages'
          and replay['sources']==len(snapshot['objects']) and replay['originals_checked']
          and not replay['publication'] and not replay['decision_admission'],'Changed website research receipt')
    with story_review.database(job/'case') as db:
        reviewed=story_review.stored(db,replay['job'],'web.reviewed')
    check(replay['revision']==replay['fields']['web.reviewed']==digest(reviewed),'Changed archived claims')
    return dict(reviewed,job=replay['job'],model=replay['model'],turns=replay['assignments'],
                tokens=replay['tokens'],unassigned=replay['unassigned'],publication=False)


def run(job):
    check(job.parent==HOME/'jobs' and job.name.isdigit(),'Unknown local research job')
    if not (job/'operator/plan.json').exists():
        finish_preflight(job)
    if not (job/'review/replay.json').is_file():
        recheck(permit.private(job))
        if jobs.progress(job)['state']=='verifying':
            # The model has already returned. An interrupted receipt write is offline work.
            replay=story_worker_copy.audit_closed(job/'case')
            folder=job/'review'
            folder.mkdir(mode=0o700,exist_ok=True)
            story_review.artifact(permit.private(folder)/'replay.json',replay)
        else:
            jobs.worker(job,'run')
    return current(job)


if __name__=='__main__':
    os.umask(0o077)
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=['prepare','run','verify'])
    cli.add_argument('ids',nargs='+')
    cli.add_argument('--owner-reference')
    args=cli.parse_args()
    if args.action=='prepare':
        print(prepare(args.ids,args.owner_reference or ''))
    else:
        ident,=args.ids
        check(ident.isdigit(),'Expected numeric job identifier')
        print(encode((run if args.action=='run' else current)(HOME/'jobs'/ident)))
