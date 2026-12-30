"""Device-bound standing approval for the local Katzrin updates inbox only.

The batch CLI is a fresh process for one action. No other workflow selects the
new signing identity. Never pass a key path or an operator profile from a request.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import time

from municipal_research import permit,worker
from municipal_research.contracts import require,digest
from municipal_research.stories import series,runtime,sources

BASE=permit.OWNER
HOME=BASE/'updates'
POLICY=HOME/'standing.json'
PROGRAM=Path(__file__).with_name('story_sign.swift')
WORK=Path.home()/'Desktop/projects/DocSegmantation/runs/website-updates'
OBJECTIVE='Katzrin private incremental updates and independent original-page checks. No admission or publication.'


def records(job):
    """Old signatures remain verifiable with their original public key, even after disabling signing."""
    require(re.fullmatch('[0-9a-f]{64}',job),'Invalid research identity')
    if (HOME/(job+'.json')).exists():
        require(not (BASE/(job+'.json')).exists(),'Ambiguous signed request')
        return permit.private(HOME)
    return permit.private(BASE)


def device(*args):
    result=subprocess.run(['/usr/bin/swift',str(PROGRAM),*args],stdin=subprocess.DEVNULL,
                          capture_output=True,timeout=30)
    require(result.returncode==0,'Noninteractive device signing is unavailable. No job dispatched.')


def enable(profile):
    """Local setup only. The copy is the registered public configuration, never a login file."""
    require(permit.OWNER==BASE and permit.private(BASE)==BASE,'Expected operator setup')
    spec,_=worker.registered_profile(profile)
    require((spec['model'],spec['effort'])==('gpt-6.2-sol','low'),'Unexpected research profile')
    HOME.mkdir(mode=0o700,exist_ok=True)
    permit.private(HOME)
    pub=HOME/'approver.pem'
    if not pub.exists() and not (HOME/'device.blob').exists():
        device('enroll')
    device('check')
    config=permit.registration(profile)
    public=sources.read(config)
    require(set(public)<=set(('profile','access','login_file')),'Unexpected profile fields')
    target=HOME/config.name
    if not target.exists():
        with target.open('xb') as out:
            os.fchmod(out.fileno(),0o600)
            out.write(config.read_bytes())
    require(permit.file_sha(permit.private(target))==profile,'Different standing registration')
    setting=dict(registration=profile,public_key=permit.file_sha(permit.private(pub)))
    if not POLICY.exists():
        sources.save(POLICY,setting)
    require(policy(profile)==digest(setting),'Different standing approval')
    return digest(setting)


def policy(profile):
    if not POLICY.exists():
        return None
    permit.private(HOME)
    setting=sources.read(permit.private(POLICY))
    require(isinstance(profile,str) and re.fullmatch('[0-9a-f]{64}',profile)
            and setting==dict(registration=profile,public_key=permit.file_sha(permit.private(HOME/'approver.pem')))
            and permit.file_sha(permit.private(BASE/('profile-'+profile+'.json')))==profile
            and permit.file_sha(permit.private(HOME/('profile-'+profile+'.json')))==profile,
            'Standing key or registration changed')
    return digest(setting)


def operator_policy(home,request,profile,plan=None):
    """An explicitly selected operator can prepare a study on the registered research
    account. Signing and execution also require a private, exact, single-use approval.
    Nothing read from a study can register an account or create that approval.
    """
    if 'research_account' not in request:
        return policy(profile)
    setting=sources.read(permit.private(POLICY))
    standing=policy(setting['registration'])
    require(request['research_account']==profile==permit.file_sha(permit.private(BASE/'profile.json'))
            and profile!=setting['registration'] and request['standing']==standing
            and permit.file_sha(permit.private(BASE/('profile-'+profile+'.json')))==profile
            and permit.file_sha(permit.private(HOME/('profile-'+profile+'.json')))==profile,
            'Different registered research account or inactive standing policy')
    if plan is not None:
        job=plan['job']
        require(re.fullmatch('[0-9a-f]{64}',job),'Invalid job identity')
        approval=permit.private(HOME/('once-'+job+'.json'))
        require(sources.read(approval)==dict(job=job,registration=profile,standing=permit.file_sha(POLICY),
                public_key=setting['public_key'],workspace=str(home/'case'),permit=plan['permit']),
                'Different one-time study or account')
    return standing


def select_for_process(home,action):
    """Select the separate owner directory only inside the isolated, single-job CLI."""
    request=sources.read(permit.private(home/'operator/input.json'))
    if 'standing' not in request:
        return
    require(home.is_relative_to(WORK) and home.parent.name=='jobs' and home.name.isdigit()
            and home==permit.private(home),'Unexpected updates destination')
    profile=sources.read(permit.private(home/'operator/registration.json'))['id']
    plan=sources.read(permit.private(home/'operator/plan.json')) if action=='run' else None
    require(request['standing'] and (action=='audit' or operator_policy(home,request,profile,plan)==request['standing']),
            'Standing approval inactive or changed')
    if action=='run':
        require(records(plan['job'])==HOME,'Wrong signing authority')
        eligible(plan,request,profile)
    permit.OWNER=permit.private(HOME)


def eligible(plan,desk,profile):
    scope=plan['scope']
    resident='resident_updates' in desk
    expected=worker.RESIDENT_MODEL if resident else dict(model='gpt-6.2-sol',effort='low')
    require(plan['job']==digest([4100,scope]) and plan['publication'] is False and
            plan['paid_api'] is False and plan['retries']==0 and
            resident==worker.resident_assignment(scope) and
            {k:plan[k] for k in ('model','effort')}==expected and
            scope['mode']=='A' and scope['phase']=='discovery' and scope['workflow']=='stories'
            and scope['synthetic'] is False and not scope['parent'] and not scope['arrivals']
            and not set(scope).intersection(('remainder','continuation','matched_pages','checked_sources'))
            and scope['objective']==OBJECTIVE and scope['story_profile']==profile
            and scope['desk']==digest(desk) and scope['deliveries']==desk['deliveries']
            and scope['limits']==desk['budget']==series.capacity(desk,dict(runtime.LIMITS,images=16))
            and scope['implementation']==runtime.code() and scope['reviewer']==series.reviewer_version(),
            'Outside standing Katzrin approval')


def issue(home):
    """One signature for a prepared, unused, exact batch. This operation cannot start research."""
    import story_review
    op=home/'operator'
    case=home/'case'
    plan=sources.read(permit.private(op/'plan.json'))
    desk=sources.read(permit.private(case/'desk.json'))
    profile=sources.read(permit.private(op/'registration.json'))['id']
    require(home.is_relative_to(WORK) and home.parent.name=='jobs' and home.name.isdigit()
            and home==permit.private(home) and permit.OWNER==BASE and
            desk.get('standing') and desk['standing']==operator_policy(home,desk,profile,plan),'Operator approval unavailable')
    eligible(plan,desk,profile)
    job,scope=plan['job'],plan['scope']
    spec=permit.private(HOME/(job+'.json'))
    require(records(job)==HOME and not (HOME/(job+'.sig')).exists() and
            not (HOME/(job+'.revoked')).exists(),'Already signed or closed')
    doc=sources.read(spec)
    permission=permit.binding(case,job,scope)
    permit.validate(doc,permission,time.time(),False)
    intake=sources.read(permit.private(home/'intake.json'))
    preflight=sources.read(permit.private(op/'preflight.json'))
    require(digest(doc)==plan['permit']==permit.file_sha(spec)
            and doc['profile']==worker.registered_profile(profile,resident=worker.resident_assignment(scope))[0]
            and all(preflight[k]==plan[k]==doc['profile'][k] for k in ('model','effort'))
            and doc['pair']==digest([scope['snapshot'],scope['implementation'],'discovery',job])
            and preflight['available'] and preflight['image_capable'] and preflight['identity_verified']
            and preflight['containment']['passed'] and preflight['submitted'] is False
            and preflight['removed'] and intake['mode'] in ('simulation','live')
            and digest(intake)==desk['intake'] and intake['budget']==scope['limits']
            and intake['deliveries']==scope['deliveries']
            and set(desk['documents'])==set(intake['observations'])|set(intake.get('references',{})),
            'Unverified update inputs')
    with story_review.database(case) as db:
        require(story_review.job_info(db)==(job,scope,'queued')
                and not db.execute('select 1 from turns').fetchone()
                and not db.execute("select 1 from history where stage='started'").fetchone(),
                'Standing approval requires an unstarted batch')
    snapshot=sources.read(permit.private(case/'snapshot.json'))
    require(digest(snapshot)==scope['snapshot'],'Different source inventory')
    sources.check(snapshot,case,desk['documents'])
    device('sign-once' if 'research_account' in desk else 'sign',job,plan['permit'])
    require(story_review.signature(job,plan)==doc,'Device signature readback failed')
