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
processes={}
operation={}
errors={}
base=WORK/'content'


def invoke(mode,action,payload=None):
    if mode not in ports or action not in ('serve','read','write'):
        raise ValueError('Unknown content scope')
    env={k:v for k,v in os.environ.items() if k in ('HOME','USER','TMPDIR','PATH','LANG','LC_ALL')}
    dirs=[DOCS/'.venv',Path(sys.prefix)]
    env['PYTHONPATH']=os.pathsep.join(map(str,[REFRESH/'decision_pipeline',REFRESH,DOCS,
         *(x/'lib/python3.14/site-packages' for x in dirs)]))
    cmd=[str(dirs[0]/'bin/python'),'-Bu',str(HERE/'content_actions.py'),mode,action]
    with (base/mode/'control.log').open('ab') as log:
        if action=='serve':
            return subprocess.Popen(cmd,cwd=HERE,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log)
        out=subprocess.run(cmd,cwd=HERE,env=env,input=encode(payload).encode(),capture_output=True,
                           timeout=11800 if payload.get('action')=='process' else 600)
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
    return 'http://127.0.0.1:'+str(ports[mode])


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


def status(mode,owner):
    try:
        result=invoke(mode,'write' if owner else 'read',dict(action='status'))
        result['preview']=origin(mode) if ready(mode,result['view']) else ''
        result['problem']=errors.get(mode,'') if owner else ''
    except Exception as e:
        result=dict(mode=mode,problem=str(e) if owner else 'Private evidence is currently unavailable.')
    return dict(result,operation=operation.get(mode,''),busy=bool(operation))


def run(mode,payload,gate):
    try:
        result=invoke(mode,'write',payload)
        if payload['action'] in ('open','restore','build'):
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
    operation[mode]=payload['action']
    Thread(target=run,args=(mode,payload,gate),daemon=True).start()
    return True
