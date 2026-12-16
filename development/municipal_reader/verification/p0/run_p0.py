"""Offline-by-default P0 release qualification for trusted Mac Reader packages."""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import signal
import tempfile
import time
from zoneinfo import ZoneInfo

from fixture import HOSTS, ASSETS
from identity import inventory_hash, require, verify_attestation

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'regression'))
import run as regression

load,save,digest=regression.load,regression.save,regression.digest
EXPECTED={
    'G1':['bytes','approval','service','attestation'],
    'G3':['promote','rollback','failed-start'],
    'U2':[mode+'.'+profile for profile in regression.PROFILES for mode in
          ('rapid','presentation','timeline','direct')],
    'U3':['synchronized','R17','W05','R25','busy'],
    'G2':['deny.0','allow.0','deny.1','allow.1'],
    'G6':['guest','free','paid','parallel','throttle','membership','restart','revocation','follow','saved']
}
IDS=[k+'.'+s for k,items in EXPECTED.items() for s in items]


def verdict(rows):
    if Counter(r['id'] for r in rows)!=Counter(IDS):
        raise ValueError('Test inventory mismatch')
    def worst(states):
        return next((k for k in ('FAIL','BLOCKED','INCOMPLETE') if k in states),
                    'PASS' if set(states)=={'PASS'} else 'INCOMPLETE')
    return {k:worst([r['status'] for r in rows if r['id'].startswith(k+'.')]) for k in EXPECTED}


class Lab:
    def __init__(self,root,args):
        self.root,self.args,self.first=root,args,regression.isolated_ports()
        self.out=args.output
        self.events=self.out/'events.jsonl'
        self.child=None
        self.workers=[]
        self.packages={}
        self.port=self.first+3
        self.controls=load(HERE/'controls.json')
        self.cfg=None
        self.clock=root/'clock'
        self.clock.write_text(str(int(datetime(2026,12,16,22,30,tzinfo=ZoneInfo('Asia/Jerusalem')).timestamp())))
        (root/'releases').mkdir()
        (root/'run').mkdir()

    def record(self,key,status,expected,**observed):
        row=dict(id=key,status=status,expected=expected,observed=observed,attempt=1,profile='private-mac')
        with self.events.open('a') as log:
            print(json.dumps(row,ensure_ascii=False),file=log)
        print(key,status,observed.get('reason',''),flush=True)

    def stage(self,label,path,pin):
        require(digest(path/'release.json')==pin,'Unexpected manifest for '+label)
        dest=self.root/'releases'/label
        dest.mkdir()
        package,ident=regression.stage(path,dest,False)
        require(ident['manifest_sha256']==pin,'Changed during copy')
        m=load(package/'release.json')
        self.packages[label]=dict(identity=ident,path=dest,manifest=m)
        if self.cfg is None:
            self.cfg=load(self.args.runtime)
        (dest/'private-test').touch()
        (dest/'models').mkdir()
        for name in ('blobs','manifests'):
            regression.copy_private((Path(self.cfg['models'])/name).resolve(strict=True),dest/'models'/name)
        save(dest/'config.json',dict(key=str(Path(self.cfg['key']).resolve(strict=True))))
        return dest

    def start(self,label):
        require(self.child is None,'Existing private process')
        root=self.packages[label]['path']
        # Only the disposable account store persists across restarts.
        for name in ('run','state','logs','home'):
            if (root/name).exists():
                (root/name).rename(root/(name+'-'+str(len(self.workers))))
        with (root/'private.log').open('ab') as stream:
            self.child=subprocess.Popen([sys.executable,'-I','-B',HERE/'fixture.py',root,str(self.first)],
                                        stdout=stream,stderr=stream)
        self.active=label
        deadline=time.monotonic()+260
        receipt=root/'run/ready.json'
        while not receipt.exists():
            if self.child.poll() is not None or time.monotonic()>deadline:
                raise RuntimeError(regression.safe_message((root/'private.log').read_text()[-440:]) or 'Startup timeout')
            time.sleep(.2)
        data=load(receipt)
        self.workers.extend(data['workers'])
        m=self.packages[label]['manifest']
        require(data['ready'] and data['verification_only'] and not data['google_accounts']
                and all(m[k]==data[k] for k in ('snapshot','commit')),'Bad private receipt')
        self.receipt=data
        print('Private gateway ready',label,self.port,flush=True)

    def stop(self,**kw):
        if self.child is not None:
            regression.stop(self.child)
            status=self.child.returncode
            self.child=None
            require(status==0,'Private fixture exited '+str(status))

    def browser(self,phase):
        m=self.packages['candidate']['manifest']
        config=self.root/'browser.json'
        save(config,dict(root=str(self.packages['candidate']['path']),output=str(self.out),
                         profiles=regression.PROFILES,port=self.port,snapshot=m['snapshot'],
                         assets={k:m['files']['resident/'+v] for k,v in ASSETS.items()},
                         python=sys.executable))
        script='direct.cjs' if phase=='direct' else 'journeys.cjs'
        subprocess.run(['node',HERE/script,config,phase],check=True,timeout=360)

    def identity(self):
        from switches import probe
        folder=self.packages['candidate']['path']
        m=self.packages['candidate']['manifest']
        # The pinned model manifest identifies blobs by content. Verify every
        # byte in the cloned store, beyond the runtime's normal length check.
        seen=set()
        for tag,sha in self.receipt['models'].items():
            file=folder/'models/manifests/registry.ollama.ai/library'/tag.replace(':','/')
            require(digest(file)==sha,'Wrong model manifest')
            model=load(file)
            for layer in [model['config'],*model['layers']]:
                blob=layer['digest']
                if blob not in seen:
                    require('sha256:'+digest(folder/'models/blobs'/blob.replace(':','-'))==blob,'Wrong model layer')
                    seen.add(blob)
        hosts=[probe(self,h,'/progress-timeline/') for h in HOSTS]
        matched=all(p.get('status')==200 and p.get('edition')==m['snapshot'] and p.get('reader') for p in hosts)
        self.record('G1.service','PASS' if matched else 'FAIL','Both private host routes serve Reader on the verified edition',
                    hosts=hosts,receipt=self.receipt,blobs=len(seen))
        expected=dict(commit=m['commit'],snapshot=m['snapshot'],manifest_sha256=self.args.sha256,
                      models=self.receipt['models'],inventory_sha256=inventory_hash(m['files']))
        args=self.args
        if not (args.attestation and args.attestation.is_file() and args.key and args.key.is_file() and args.hosts):
            self.record('G1.attestation','BLOCKED','Independent signed installed inventory and service proof',
                        reason='Need trusted QA public key, two expected hosts and fresh signed host receipt')
        else:
            try:
                require(len(set(args.hosts))==2,'Distinct hosts required')
                expected['hosts']={h:m['snapshot'] for h in args.hosts}
                sha=verify_attestation(load(args.attestation),args.key,expected)
                self.record('G1.attestation','PASS','Approved installed bytes, models, hosts and serving receipt',digest=sha)
            except Exception as e:
                self.record('G1.attestation','FAIL','Valid signed deployment evidence',reason=str(e)[:200])

    def google(self):
        args=self.args
        enabled=self.packages['candidate']['manifest'].get('google_accounts')
        if args.google and args.google.is_file():
            subprocess.run(['node',HERE/'google.cjs',args.google,self.events,
                            self.packages['candidate']['manifest']['snapshot'],args.sha256,'enabled' if enabled else 'disabled'],check=True,timeout=900)
        else:
            for key in EXPECTED['G2']:
                self.record('G2.'+key,'BLOCKED','Real provider flow on an authorized isolated host',
                            reason=('Dedicated Google QA identity, two isolated HTTPS callback hosts and consent operator required'
                                    if enabled else 'Need two isolated HTTPS hosts to verify provider absence'))

    def run(self):
        from switches import transitions
        try:
            self.stage('candidate',self.args.candidate,self.args.sha256)
        except (ValueError,OSError,subprocess.CalledProcessError) as e:
            self.record('G1.bytes','FAIL' if isinstance(e,ValueError) else 'BLOCKED',
                        'Pinned package, byte inventory and private runtime available',
                        reason=regression.safe_message(str(e)),pin=self.args.sha256)
            raise
        pkg=self.packages['candidate']
        m=pkg['manifest']
        self.record('G1.bytes','PASS','Independent manifest pin and exact private file inventory',**pkg['identity'])
        ok=m.get('resident_scope_approved') is True and not m.get('preview_only',False)
        self.record('G1.approval','PASS' if ok else 'FAIL','Approved resident scope, no preview restriction',
                    preview=m.get('preview_only'),approved=m.get('resident_scope_approved'))
        self.start('candidate')
        self.identity()
        for phase in ('navigation','direct','concurrent','accounts'):
            self.attempt(lambda:self.browser(phase))
        self.stop()
        self.start('candidate')
        self.attempt(lambda:self.browser('return'))
        self.stop()
        self.attempt(self.google)
        if self.args.previous and (self.args.previous/'release.json').is_file() and self.args.previous_sha256:
            self.stage('previous',self.args.previous,self.args.previous_sha256)
            transitions(self)
        else:
            for name in EXPECTED['G3']:
                self.record('G3.'+name,'BLOCKED','Cross-edition transition',reason='Previous package and manifest pin needed')

    def attempt(self,task):
        try:
            task()
        except Exception as e:
            self.errors.append(regression.safe_message(str(e)))
            print('Runner error',self.errors[-1],flush=True)


def main(args):
    os.umask(0o077)
    args.output=args.output.resolve()
    args.output.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='reader-p0-') as scratch:
        lab=Lab(Path(scratch).resolve(),args)
        lab.errors=[]
        try:
            lab.attempt(lab.run)
        finally:
            lab.attempt(lab.stop)
        rows=list(map(json.loads,lab.events.read_text().splitlines())) if lab.events.exists() else []
        for key in IDS:
            if not any(r['id']==key for r in rows):
                lab.record(key,'INCOMPLETE','Mandatory observation',reason='No observation returned')
        rows=list(map(json.loads,lab.events.read_text().splitlines()))
        ports=all(not regression.listening(p) for p in getattr(lab,'extra_ports',range(lab.first,lab.first+5)))
        absent=all(subprocess.run(['ps','-p',str(pid)],capture_output=True).returncode!=0 for pid in lab.workers)
    cleanup=dict(ports_closed=ports,workers_absent=absent,removed=not Path(scratch).exists())
    status=verdict(rows)
    passed=all(v=='PASS' for v in status.values()) and all(cleanup.values()) and not lab.errors
    report=dict(decision='GO' if passed else 'NO-GO',status=status,errors=lab.errors,cleanup=cleanup,
                identity={k:v['identity'] for k,v in lab.packages.items()},profiles=regression.PROFILES,
                counts=Counter(r['status'] for r in rows),tests={r['id']:r['status'] for r in rows},
                observations='events.jsonl',policy='One first attempt. One deliberate recovery for a retryable search. No rerun of a failed assertion.')
    save(lab.out/'results.json',report)
    print(report['decision'],status,cleanup)
    return 0 if passed else 1


if __name__=='__main__':
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted)
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('candidate','runtime','output','previous','attestation','key','google'):
        p.add_argument('--'+name,type=Path,required=name in ('candidate','runtime','output'))
    p.add_argument('--sha256',required=True)
    p.add_argument('--previous-sha256')
    p.add_argument('--hosts',nargs=2)
    sys.exit(main(p.parse_args()))
