"""Offline verification of an operator-issued, one-job execution permit. No issuing or login API."""
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import time
from .contracts import digest,require,CONTRACT

OWNER=Path(pwd.getpwuid(os.getuid()).pw_dir)/'.codex/municipal-research'
CLIENT=Path(__file__).resolve().parents[3]/'municipal_data/collection'

def file_sha(path):
    return sha256(path.read_bytes()).hexdigest()

def registration(name=None):
    """An additional operator registration must be hash-bound to its own signed case."""
    if name is None:
        return private(private(OWNER)/'profile.json')
    require(isinstance(name,str) and re.fullmatch('[a-f0-9]{64}',name),'Bad registration ID')
    path=private(private(OWNER)/('profile-'+name+'.json'))
    require(file_sha(path)==name,'Changed operator registration')
    return path

def binding(root,job,scope):
    folder=root.resolve(strict=True)
    db=folder/'research.sqlite3'
    require(folder==root and db.is_file() and db.resolve()==db and not (folder/'permissions.json').is_symlink(),
            'Unexpected case destination')
    reusable=scope.get('mode')=='target' and bool(scope.get('checked_sources'))
    require(not scope['synthetic'] and (scope['mode'] in ('A','B') or reusable) and scope['contract']==CONTRACT
            and job==digest([4100,scope]),'Different investigation')
    require(reusable==('checked_sources' in scope),'Qualification must remain blind to shared readings')
    study=scope.get("workflow")=="stories"
    require(study==("story_profile" in scope) and not (study and reusable),"Unexpected study profile")
    profile=registration(scope.get("story_profile"))
    accepted=None
    if scope['mode']=='B':
        # The operator attests evaluation separately from the AI verification in the case.
        # Bind only a receipt digest. The evaluator's findings never enter the bank.
        parent=scope['parent']
        require(re.fullmatch('[a-f0-9]{64}',parent),'Expected sealed A revision')
        verdict=json.loads(private(private(OWNER)/(parent+'.qualified.json')).read_bytes())
        require(verdict['revision']==parent and verdict['status']=='passed' and
                re.fullmatch('[a-f0-9]{64}',verdict['evaluation_sha256']),
                'Independent qualification of A required')
        accepted=digest(verdict)
    result=dict(city=4100,job=job,qualified_parent=accepted,objective=scope['objective'],mode=scope['mode'],limits=scope['limits'],
        inventory=scope['inventory'],permissions=file_sha(folder/'permissions.json'),contract=CONTRACT,
        registration=file_sha(profile),
        processor={f:file_sha(CLIENT/f) for f in ('codex_plan.py','ledger.py')},workspace=str(folder),
        output=str(db),identity=[db.stat().st_dev,db.stat().st_ino],parent=scope['parent'],cutoff=scope['horizon'])
    if study:
        require(scope["story_profile"] and scope["phase"] in ("reconstruction","arrival","discovery")
                and (scope["mode"]=="B")== (scope["phase"]=="arrival"),"Wrong story phase")
        result.update(story_profile=scope["story_profile"],phase=scope["phase"],
                      purpose="Private Katzrin story study",implementation=scope["implementation"])
        if 'resident_model' in scope:
            from .worker import resident_assignment
            require(resident_assignment(scope),'Wrong resident grant')
            result['resident_model']=scope['resident_model']
    if reusable:
        result.update(purpose='private municipal source review',checked_sources=digest(scope['checked_sources']))
    return result

def private(path):
    st=path.stat()
    require(path.resolve(strict=True)==path and st.st_uid==os.getuid() and not st.st_mode & 0o077,
            'Untrusted owner file')
    return path

def validate(spec,expected,now,revoked):
    require(set(spec)=={'binding','issued','expires','profile','pair','preflight'} and
            spec['binding']==expected and spec['issued']<=now<spec['expires'] and not revoked,
            'Expired, revoked or different approval')
    p=spec['profile']
    if 'resident_model' in expected:
        require({k:p[k] for k in ('model','effort')}==expected['resident_model'],'Different resident model')
    require(set(p)=={'account_sha256','binary','binary_sha256','model','effort','proxy_port'} and
        all(re.fullmatch('[a-f0-9]{64}',p[k]) for k in ('binary_sha256','account_sha256')) and
        Path(p['binary']).is_absolute() and p['model'] and p['effort'] and
        type(p['proxy_port']) is int and 1024<=p['proxy_port']<=65535,'Invalid signed-in profile')
    require(spec['preflight']==dict(account=True,isolated=True,images=True,restricted_egress=True,
        tools_disabled=True,usage=True) and re.fullmatch('[a-f0-9]{64}',spec['pair']),
        'Missing live qualification preflight')
    return spec

def authorization(root,job,scope):
    try:
        expected=binding(root,job,scope)
        base=private(OWNER)
        key=private(base/'approver.pem')
        signature=private(base/(job+'.sig'))
        raw=private(base/(job+'.json')).read_bytes()
        require(len(raw)<=32000,'Oversized permit')
        verified=subprocess.run(['/usr/bin/openssl','dgst','-sha256','-verify',str(key),'-signature',
                                str(signature)],input=raw,capture_output=True,timeout=5)
        require(verified.returncode==0,'Unsigned request')
        spec=json.loads(raw)
        validate(spec,expected,time.time(),(base/(job+'.revoked')).exists())
        return spec
    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError):
        return None

def check_current(spec):
    job=spec['binding']['job']
    require(time.time()<spec['expires'] and not (OWNER/(job+'.revoked')).exists()
            and digest(json.loads(private(OWNER/(job+'.json')).read_bytes()))==digest(spec)
            and (OWNER/(job+'.sig')).is_file()
            and file_sha(registration(spec['binding'].get('story_profile')))==spec['binding']['registration'],
            'Permission expired or revoked')
