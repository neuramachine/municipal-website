"""Serve signed content jobs outside the retained Reader's PDF environment."""
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
import time
from urllib.request import urlopen

from inputs import DOCS, HERE, WORK, REFRESH, encode, read

ports={'simulation':32315,'live':32317}
resident={'resident':(WORK/'content'/'resident',32333),'resident-test':(WORK/'phase24'/'qualification',32337)}
companions={mode+'-'+side:first+offset for mode,(_,first) in resident.items()
            for side,offset in (('before',0),('after',2))}
processes={}
operation={}
errors={}
summary={}
base=WORK/'content'


def invoke(mode,action,payload=None):
    if (mode not in (ports|companions if action=='serve' else ports|resident)
            or action not in ('serve','read','write')):
        raise ValueError('Unknown content scope')
    env={k:v for k,v in os.environ.items() if k in ('HOME','USER','TMPDIR','PATH','LANG','LC_ALL')}
    dirs=[DOCS/'.venv',Path(sys.prefix)]
    env['PYTHONPATH']=os.pathsep.join(map(str,[REFRESH/'decision_pipeline',REFRESH,DOCS,
         *(x/'lib/python3.14/site-packages' for x in dirs)]))
    updating=mode in resident or mode in companions
    script='resident_actions.py' if updating else 'content_actions.py'
    cmd=[str(dirs[0]/'bin/python'),'-Bu',str(HERE/script),mode,action]
    with (base/('resident' if updating else mode)/'control.log').open('ab') as log:
        if action=='serve':
            return subprocess.Popen(cmd,cwd=HERE,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log)
        out=subprocess.run(cmd,cwd=HERE,env=env,input=encode(payload).encode(),capture_output=True,
                           timeout=11800 if payload.get('action') in ('process','update') else 600)
        if out.stderr:
            log.write(out.stderr)
        if out.returncode:
            reason=out.stderr.decode(errors='replace').strip().splitlines()
            if reason and reason[-1].startswith(('ValueError: ','BlockingIOError: ')):
                raise ValueError(reason[-1].split(': ',1)[1][:250])
            raise RuntimeError('Content operation stopped. Inspect the private control log.')
    return json.loads(out.stdout)


def stop(mode=None):
    for key in list(processes):
        if mode and mode!=key:
            continue
        process,_=processes.pop(key)
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=18)


def origin(mode):
    return 'http://127.0.0.1:'+str((ports|companions)[mode])


def ready(mode,edition):
    entry=processes.get(mode)
    if not entry or entry[0].poll() is not None or entry[1]!=edition:
        return False
    try:
        with urlopen(origin(mode)+'/_account/session',timeout=2)as r:
            return r.status==200 and r.headers.get('X-Municipal-Edition')==edition
    except OSError:
        return False


def serve(mode,edition):
    if ready(mode,edition):
        return
    stop(mode)
    proc=invoke(mode,'serve')
    processes[mode]=(proc,edition)
    deadline=time.monotonic()+90
    while time.monotonic()<deadline and proc.poll() is None:
        if ready(mode,edition):
            return
        time.sleep(.25)
    stop(mode)
    raise ValueError('Preview could not start. Check the local ports and the current evidence.')


def resume():
    for mode in ports:
        pointer=base/mode/'current.json'
        if pointer.exists():
            try:
                serve(mode,read(pointer)['edition'])
            except Exception as e:
                errors[mode]=str(e)
    # Comparisons are now read on demand by the managed local Reader.
    for mode,(home,_) in resident.items():
        if mode!='resident' and (home/'open.json').exists():
            try:
                open_resident(mode,read(home/'open.json'))
            except Exception as e:
                errors[mode]=str(e)


def open_resident(mode,views):
    if mode=='resident':
        return
    for side in ('before','after'):
        name=mode+'-'+side
        if side in views:
            serve(name,views[side]['view'])
        else:
            stop(name)


def status(mode,owner):
    # A request can race the last Reader startup. Keep polling until a full
    # status snapshot has been read after this operation finished.
    started=operation.get(mode,'') if mode in resident else ''
    try:
        result=invoke(mode,'write' if owner else 'read',dict(action='status'))
        if mode=='resident':
            result['previews']={side:'http://127.0.0.1:31986/progress-timeline/?research='+side
                                for side in result.pop('views',{})}
        elif mode in resident:
            result['previews']={side:origin(mode+'-'+side) for side,r in result.pop('views',{}).items()
                if ready(mode+'-'+side,r['view'])}
        else:
            result['preview']=origin(mode) if ready(mode,result['view']) else ''
        result['problem']=errors.get(mode,'') if owner else ''
    except Exception as e:
        result=dict(mode=mode,problem=str(e) if owner else 'Private evidence is currently unavailable.')
    return dict(result,update_message=summary.get(mode,'') if owner else '',operation=operation.get(mode,started),busy=bool(started or operation))


def run(mode,payload,gate):
    try:
        result=invoke(mode,'write',payload)
        if mode in resident:
            if 'views' in result:
                open_resident(mode,result['views'])
        elif payload['action'] in ('open','restore','build'):
            serve(mode,result['edition'])
    except Exception as e:
        errors[mode]=str(e)
    finally:
        operation.pop(mode,None)
        gate.release()


def start(mode,payload,gate):
    if not gate.acquire(blocking=False):
        return False
    errors.pop(mode,None)
    summary.pop(mode,None)
    operation[mode]=payload['action']
    Thread(target=run,args=(mode,payload,gate),daemon=True).start()
    return True
