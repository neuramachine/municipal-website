"""Launch or reuse loopback Readers for exactly the two packages being compared."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
from urllib.request import Request, urlopen

from prepare import SITE, baseline, check, read, save, week

HERE = Path(__file__).resolve().parent
TESTS = SITE/'verification/weekly'
PORTS = {'baseline':32140,'candidate':32150}


def online(root, port, release):
    try:
        receipt = read(root/'run/ready.json')
        if not (receipt['ready'] and receipt['verification_only'] and
                receipt['snapshot']==release['snapshot'] and receipt['commit']==release['commit'] and
                read(root/'current/release.json')==release):
            return False
        with urlopen(Request(f'http://127.0.0.1:{port+3}/progress-timeline/',method='HEAD'),timeout=3) as r:
            return r.status==200 and r.headers['X-Municipal-Edition']==release['snapshot']
    except (OSError,KeyError,ValueError):
        return False


def owned(root, port):
    """Never signal a shared Reader or a process that has reused a PID."""
    path = root/'owner.json'
    if not path.exists():
        return None
    record = read(path)
    pid = record['pid']
    if type(pid)!=int or pid<=1:
        return None
    cmd = subprocess.run(['ps','-ww','-p',str(pid),'-o','command='],capture_output=True,text=True)
    suffix = f" -I -B -u {HERE/'preview.py'} {root.parent/'config.json'} {record['package']} {root} {port}"
    return pid if cmd.returncode==0 and cmd.stdout.strip().endswith(suffix) else None


def stop(work):
    for name,port in PORTS.items():
        root = work/name
        if pid := owned(root,port):
            os.kill(pid,signal.SIGTERM)
            for _ in range(60):
                if not owned(root,port):
                    break
                time.sleep(.5)
            check(not owned(root,port),'Preview still stopping')


def start(work, name, package):
    config = read(work/'config.json')
    root, port = work/name, PORTS[name]
    data = read(package/'release.json')
    if online(root,port,data):
        return
    check(not owned(root,port),'Stop the old weekly previews first')
    pressure = subprocess.check_output(['memory_pressure','-Q'],text=True)
    free = int(pressure.rsplit(':',1)[-1].strip().rstrip('%'))
    ram = int(subprocess.check_output(['sysctl','-n','hw.memsize']))
    check(ram*free/100 > 12*1024**3,'Less than 12 GiB available for a preview')
    for num in range(port,port+5):
        import socket
        with socket.socket() as s:
            s.bind(('127.0.0.1',num))
    root.mkdir(exist_ok=True)
    if name=='baseline':
        release = root/'releases'/data['release']
        if not release.exists():
            release.parent.mkdir(exist_ok=True)
            shutil.copytree(package,release)
        check(read(release/'release.json')==data,'Baseline release name reused')
        package = release
    link = root/'current'
    if link.is_symlink():
        check(link.resolve().parent==root/'releases','Unexpected local release link')
        link.unlink()
    with (root/'launch.log').open('ab') as stream:
        child = subprocess.Popen([config['reader_python'],'-I','-B','-u',HERE/'preview.py',
                                  work/'config.json',package,root,str(port)],stdout=stream,
                                  stderr=subprocess.STDOUT,start_new_session=True)
    save(root/'owner.json',dict(pid=child.pid,package=str(package)))
    for _ in range(210):
        check(child.poll() is None,'Readiness failed. See '+str(root/'launch.log'))
        if online(root,port,data):
            return
        time.sleep(1)
    if owned(root,port)==child.pid:
        child.terminate()
    raise ValueError('Readiness timed out')


def results(folder, name):
    path = folder/(name+'.jsonl')
    return {r['id']:r for r in map(json.loads,path.read_text().splitlines())} if path.exists() else {}


def report(folder, diff):
    questions = read(TESTS/'questions.json')
    both = []
    for name,key in [('baseline','before'),('candidate','after')]:
        rows = results(folder,name)
        check(rows.keys()==questions.keys() and all(r['q']==questions[i] and
              r['snapshot']==diff[key]['snapshot'] for i,r in rows.items()),'Incomplete or stale browser checks')
        both.append(rows)
    output = []
    for i,q in questions.items():
        old,new = (r[i] for r in both)
        def summary(row):
            return dict(status=row['status'],answers=row['answers'],
                        sources=[[s.get('original') or s['hash'],s['page']] for s in row['sources']],
                        navigation=[x[0] for x in row['nav']])
        a,b = summary(old),summary(new)
        output.append(dict(id=i,question=q,before=a,after=b,changed=a!=b,
                           lost=bool(a['answers'] and not b['answers'] and not b['navigation'])))
    data = dict(questions=output,changed=sum(r['changed'] for r in output),
                lost=sum(r['lost'] for r in output),snapshot=diff['after']['snapshot'],
                status='Requires review' if any(r['changed'] for r in output) else 'No visible changes')
    save(folder/'reader-diff.json',data)
    return data


def test_pair(work, progress):
    run = work/week()
    config = read(work/'config.json')
    base,live = baseline(config)
    build = read(run/'build.json')
    candidate = Path(build['package'])
    diff = read(run/'diff.json')
    check(live['snapshot']==diff['before']['snapshot'] and build['snapshot']==diff['after']['snapshot']
          and build['state']==read(run/'collection.json')['latest'],'Rebuild the comparison first')
    folder = run/build['release']
    folder.mkdir(exist_ok=True)
    for name,package in [('baseline',base),('candidate',candidate)]:
        progress('Checking '+name+' Reader')
        start(work,name,package)
        save(folder/(name+'-ready.json'),read(work/name/'run/ready.json'))
        env = dict(os.environ,NODE_PATH=subprocess.check_output(['npm','root','-g'],text=True).strip())
        subprocess.run(['node',TESTS/'reader.cjs',package,str(PORTS[name]+3),folder/(name+'.jsonl')],
                       check=True,env=env,timeout=900)
    baseline(config)
    return report(folder,diff)
