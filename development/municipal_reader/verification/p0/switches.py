"""Real packaged switching sequence with loopback processes in place of launchd."""
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
import secrets
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from fixture import HOSTS, ASSETS
from identity import require


def probe(lab,host,path,cookie='',payload=None):
    start=time.monotonic()
    result=dict(host=host,path=path)
    conn=HTTPConnection('127.0.0.1',lab.port,timeout=20 if payload else 3)
    headers={'Host':host,'X-Forwarded-Proto':'https','Cookie':cookie}
    if payload:
        headers.update({'Origin':'https://'+host,'Content-Type':'application/json'})
    try:
        conn.request('POST' if payload else 'GET',path,json.dumps(payload).encode() if payload else None,headers)
        r=conn.getresponse()
        data=r.read()
        result.update(status=r.status,pin=r.getheader('X-Reader-Release'),edition=r.getheader('X-Municipal-Edition'))
        if r.status==200:
            if path in ASSETS:
                result['digest']=hashlib.sha256(data).hexdigest()
            elif path=='/_account/register':
                result['cookies']='; '.join(v.split(';')[0] for k,v in r.getheaders() if k.lower()=='set-cookie')
            elif path=='/_account/session':
                result['email']=json.loads(data)['email']
                result['remaining']=json.loads(data)['search']['remaining']
            elif path=='/context-api/ask':
                body=json.loads(data)
                result['answers']=[i['text'] for i in body.get('statements',[])]
                result['state']=body['status']
            else:
                result['reader']=b'reader-welcome' in data
    except (ValueError,HTTPException,OSError,KeyError) as e:
        result['error']=type(e).__name__
    finally:
        conn.close()
    result['ms']=round(1000*(time.monotonic()-start))
    return result


@contextmanager
def resident(lab):
    proc=subprocess.Popen(['node',Path(__file__).with_name('transition.cjs'),lab.root,str(lab.port),lab.out],
                          start_new_session=True)
    try:
        yield proc
        require(proc.wait(timeout=20)==0,'Transition browser did not exit normally')
    finally:
        if proc.poll() is None:
            import signal
            os.killpg(proc.pid,signal.SIGTERM)
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def wait_file(file,proc):
    deadline=time.monotonic()+35
    while not file.exists():
        require(proc.poll() is None and time.monotonic()<deadline,'Browser synchronization failed')
        time.sleep(.04)


def transitions(lab):
    """Use the packaged link/switch/restore logic. Only the service-manager
    boundary, root permissions and local readiness transport are substituted."""
    folder=lab.packages['candidate']['path']/'releases/candidate/site/development/municipal_website/deployment/macos'
    sys.path[:0]=[str(folder),str(folder.parent),str(folder.parents[1])]
    import manage
    require(Path(manage.__file__).parent==folder,'Wrong controller')
    roots={k:v['path'] for k,v in lab.packages.items()}
    editions={v['manifest']['snapshot']:v['manifest'] for v in lab.packages.values()}
    require(len(editions)==2,'Need distinct editions')
    stable=(folder/'handoff.py').is_file()
    if stable:
        from stable import supervise, FAULT
    @contextmanager
    def legacy():
        with patch.multiple(manage,ROOT=lab.root,grp=SimpleNamespace(getgrnam=lambda _:SimpleNamespace(gr_gid=os.getgid())),
                            allow_service_link=lambda *args:None,start=lambda:lab.start(manage.current().name),
                            stop=lab.stop,wait_ready=ready):
            manage.set_link('current',roots['previous'])
            lab.start('previous')
            yield
    def ready(dest):
        expected=lab.packages[dest.name]['manifest']['snapshot']
        if any(probe(lab,h,'/progress-timeline/').get('edition')!=expected for h in HOSTS):
            raise RuntimeError('Readiness rejected')
    with supervise(lab,manage,roots) if stable else legacy():
        ready(roots['previous'])
        spent={h:0 for h in HOSTS}
        pins={v['manifest']['snapshot']:v['identity']['manifest_sha256'] for v in lab.packages.values()}
        visitors={}
        for n,host in enumerate(HOSTS):
            email=f'switch{n}@example.invalid'
            record=probe(lab,host,'/_account/register',payload=dict(email=email,password=secrets.token_urlsafe(22)))
            require(record.get('cookies'),'Failed to set up isolated switch account')
            visitors[host]=(email,record['cookies'])
        with resident(lab) as browser:
            for key,target in [('promote','candidate'),('rollback','previous'),('failed-start','candidate')]:
                if stable and key!='promote':
                    print('Waiting for shared minute allowance before',key,flush=True)
                    time.sleep(61)
                begin=time.monotonic()
                original=manage.current()
                injected=key=='failed-start'
                expected=original if injected else roots[target]
                history=[]
                done=threading.Event()
                def check(host,path,phase):
                    email,cookie=visitors[host]
                    ref=lab.controls['queries']['R17']
                    body=dict(query=ref['query'],municipality=lab.controls['city']) if path=='/context-api/ask' else None
                    at=round(1000*(time.monotonic()-begin))
                    r=probe(lab,host,path,cookie,body)
                    version=editions.get(r.get('edition'))
                    ok=bool(version and r.get('status')==200 and not r.get('error'))
                    if stable:
                        ok=ok and r.get('pin')==pins.get(r.get('edition'))
                    if phase in ('before','after'):
                        label=original.name if phase=='before' else expected.name
                        ok=ok and version==lab.packages[label]['manifest']
                    if path in ASSETS:
                        ok=ok and r.get('digest')==version['files']['resident/'+ASSETS[path]]
                    elif body:
                        spent[host]+=1
                        ok=ok and r.get('state')=='answered' and r.get('answers')==ref['answers']
                    elif path=='/_account/session':
                        r['expected_remaining']=lab.controls['limits']['free']-spent[host]
                        ok=ok and r.get('email')==email and r.get('remaining')==r['expected_remaining']
                    else:
                        ok=ok and r.get('reader') is True
                    history.append(dict(r,phase=phase,at=at,ok=ok))
                    if stable and body:
                        # The last post-switch search also needs a receipt.
                        # A subsequent transition may never be run.
                        check(host,'/_account/session',phase)
                def continuous(host):
                    n=0
                    while not done.wait(.1):
                        check(host,'/progress-timeline/','during')
                        check(host,'/_account/session','during')
                        if n%5==0:
                            check(host,list(ASSETS)[(n//5)%2],'during')
                        if n==4:
                            check(host,'/context-api/ask','during')
                        n+=1
                def boundary(phase):
                    for host in HOSTS:
                        for path in ('/progress-timeline/',*ASSETS,'/_account/session','/context-api/ask'):
                            check(host,path,phase)
                def marker(suffix):
                    return lab.root/(key+'.'+suffix)
                plan=dict(before=lab.packages[original.name]['manifest']['snapshot'],
                          after=lab.packages[expected.name]['manifest']['snapshot'],pins=pins if stable else {})
                pending=marker('pending')
                pending.write_text(json.dumps(plan))
                pending.rename(marker('plan'))
                wait_file(marker('ready'),browser)
                boundary('before')
                workers=[threading.Thread(target=continuous,args=(h,)) for h in HOSTS]
                if injected:
                    (roots[target]/'reject').touch()
                for t in workers:
                    t.start()
                rejected=False
                try:
                    marker('start').touch()
                    manage.switch(roots[target])
                except RuntimeError as e:
                    if not injected or str(e)!='Readiness rejected':
                        raise
                    if stable:
                        require(FAULT in (lab.out/'worker-4.log').read_text(),'No verified injected failure')
                    rejected=True
                finally:
                    done.set()
                    for t in workers:
                        t.join()
                marker('end').touch()
                boundary('after')
                wait_file(marker('result'),browser)
                journey=json.loads(marker('result').read_text())
                user_ok=all(journey[k]['ok'] for k in ('prior','during','after')) and not journey['errors']
                if stable:
                    user_ok=user_ok and not journey['network'] and bool(journey['samples']) and all(v['ok'] for v in journey['samples'])
                    require(json.loads((lab.root/'run/ready.json').read_bytes())['manifest_sha256']==pins[plan['after']],
                            'Supervisor receipt does not match final edition')
                mistakes=[i for i in history if not i['ok']]
                correct=manage.current()==expected and injected==rejected and all(
                    any(i['phase']=='during' and i['host']==h and i['path']==p for i in history)
                    for h in HOSTS for p in ('/progress-timeline/',*ASSETS,'/_account/session','/context-api/ask'))
                # Retain all probes, omitting credentials.
                with (lab.out/'probes.jsonl').open('a') as stream:
                    for item in sorted(history,key=lambda i:i['at']):
                        print(json.dumps(dict(item,transition=key),ensure_ascii=False),file=stream)
                lab.record('G3.'+key,'FAIL' if mistakes or not user_ok else 'PASS' if correct else 'INCOMPLETE',
                           'Continuous Reader, search, session and correct edition on both hosts',
                           browser=journey,elapsed_ms=round(1000*(time.monotonic()-begin)),probes=len(history),failed=len(mistakes),
                           first_error=mistakes[:1],restored_or_promoted=manage.current()==expected,
                           readiness_rejected=rejected,after_errors=sum(i['phase']=='after' for i in mistakes),
                           by_host={h:sum(i['host']==h for i in mistakes) for h in HOSTS})
