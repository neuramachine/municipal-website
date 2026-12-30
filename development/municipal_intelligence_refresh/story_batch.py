"""Operator entry for a pinned, on-demand job. Signing takes place outside this process."""
import json
import os
from pathlib import Path
import sys
import time
from municipal_research import ledger,permit,worker
from municipal_research.preflight import containment
from municipal_research.contracts import digest,require
from municipal_research.stories import runtime,series,sources,study
import story_review as review


def pinned(home):
    folder=permit.private(home/'operator/worker')
    receipt=sources.read(permit.private(home/'operator/files.json'))
    require(Path(runtime.__file__).resolve().is_relative_to(folder) and
            Path(review.__file__).resolve().is_relative_to(folder),'Use the pinned worker')
    for name,key in receipt.items():
        path=folder/name
        require(path.is_relative_to(folder) and permit.file_sha(permit.private(path))==key,'Different worker files')
    return folder


def prepare(home):
    pinned(home)
    case=home/'case'
    operator=home/'operator'
    profile=sources.read(permit.private(operator/'registration.json'))['id']
    desk=sources.read(permit.private(operator/'input.json'))
    resident='resident_updates' in desk
    model=worker.registered_profile(profile,resident=resident)[0]
    held=containment.check()
    require(held['passed'],'Isolation test failed')
    result={}
    worker.verify_startup(result,profile=profile,resident=resident)
    require(result['image_capable'] and result['available'] and result['closed'] and result['removed']
            and not result['submitted'] and result['account_sha256']==model['account_sha256'],
            'Unable to confirm private model or identity')
    probe={k:result[k] for k in ('image_capable','stage','model','effort','removed','submitted','available')}
    sources.save(operator/'preflight.json',dict(probe,containment=held,identity_verified=True))
    limits=series.capacity(desk,dict(runtime.LIMITS,images=16))
    require(desk['budget']==limits,'Inconsistent budget')
    snapshot,inv=sources.inventory(case)
    sources.check(snapshot,case,snapshot['objects'].keys())
    directory=operator/'processors'/runtime.code()
    directory.mkdir(mode=0o700)
    for p in Path(runtime.__file__).parent.glob('*.py'):
        (directory/p.name).write_bytes(p.read_bytes())
    require(digest({p.name:permit.file_sha(p)for p in directory.glob('*.py')})==runtime.code(),
            'Failed to archive the signed worker')
    job,scope=runtime.plan(case,[],'discovery',profile,desk=desk,limits=limits)
    binding=permit.binding(case,job,scope)
    now=time.time()
    document=dict(binding=binding,issued=now,expires=now+limits['seconds']+7200,profile=model,
           pair=digest([scope['snapshot'],scope['implementation'],scope['phase'],job]),
           preflight=dict(account=True,isolated=True,images=True,restricted_egress=True,tools_disabled=True,usage=True))
    permit.validate(document,binding,now,False)
    require(not permit.authorization(case,job,scope),'Existing signature')
    sources.save(operator/'plan.json',dict(job=job,scope=scope,permit=digest(document),model=model['model'],
                  effort=model['effort'],retries=0,paid_api=False,publication=False))
    sources.save(permit.OWNER/(job+'.json'),document)
    print('Ready for external signature',job,flush=True)


def run(home):
    pinned(home)
    case=home/'case'
    ref=sources.read(permit.private(home/'operator/plan.json'))
    job=ref['job']
    require(digest(permit.authorization(case,job,ref['scope']))==ref['permit'],'This exact plan needs its Mac signature')
    with review.database(case)as db:
        require(review.job_info(db)==(job,ref['scope'],'queued') and
                not db.execute('select 1 from turns').fetchone(),'A submitted job cannot run twice')
    try:
        study.run(case,job)
    finally:
        with review.database(case)as db:
            status=db.execute('select state from jobs where id=?',(job,)).fetchone()[0]
        path=permit.OWNER/(job+'.revoked')
        if not path.exists():
            sources.save(path,dict(job=job,state=status,closed=time.time()))
        require(not permit.authorization(case,job,ref['scope']),'Job did not close')
    audit(home)


def audit(home):
    pinned(home)
    record=review.audit(home/'case')
    (home/'review').mkdir(mode=0o700,exist_ok=True)
    permit.private(home/'review')
    review.artifact(home/'review/replay.json',record)
    print('Verified',record['sources'],'originals and',record['assignments'],'returned assignments')


if __name__=='__main__':
    import story_approval
    os.umask(0o077)
    action,folder=sys.argv[1:]
    story_approval.select_for_process(permit.private(Path(folder)),action)
    {'prepare':prepare,'run':run,'audit':audit}[action](permit.private(Path(folder)))
