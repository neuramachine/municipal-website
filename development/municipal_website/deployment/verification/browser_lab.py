"""Run the existing independent QA browser journeys under the private P0 lab."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# The original keys.cjs remains in the mandatory external fixtures lock.
DISCLOSURE_SHA256 = 'cc20e2029a97985c79202bfbd9a5691704bee31df10c93958140fbfe2f726f8e'


def disclosure_observer():
    path = Path(__file__).with_name('disclosure_v2')/'keys.cjs'
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != DISCLOSURE_SHA256:
        raise ValueError('Changed independent QA disclosure observer')
    print('WebKit disclosure observer', DISCLOSURE_SHA256, flush=True)
    return path


# The original journeys remain immutable and covered by qa_inputs.json.
JOURNEY_SHA256 = {
    'journeys_v2/topics-contrast.cjs': '7cffcdb201ca62780d250703f3fbdc69e490e85a7bf7d5d4c0770e6983ba2327',
    'journeys_v2/finish.cjs': 'c1c18c268dbd8c89112d0a90298a4f17aaa110a0de35fbd7447b4ba781c0a994',
    'journeys_v2/recovery.cjs': 'e16d440dfa7b3f7e8e9dd385656a244e8a00e33c3f7cb7254f6aace6716656b9',
    'journeys_v2/map.cjs': '7bdbea887b9f94e57d7336a84f8e5a7d112ee40b08b3e7b39ad8edfe8d279b8a',
    'journeys_v2/tab-contrast.cjs': '0a67e171e0e531d82b91e4069c640799edf39c612d8f100fbb9a4c1a43feabf6',
    'journeys_v2/search-delivery.cjs': '545a4933648040aa6cdee8c032e885f74c27d4511ba36ef79c10d492532c2a41',
    'journeys_v2/witness.cjs': '6a99550c47e5d1e0e326a338810ace7eeb2647099bd5436e01579b7b0546f8c3',
    'journeys_v2/nearby.cjs': '80350628dec53411820ccda6e0cbd04e973ca67a977b096f9d337ff4b2aef473',
    'journeys_v2/layers.cjs': '2902a1243512c1094e3a3f0a79a11064a15bea1ec1ecf62b9108933fe9c707e7',
    '../../../municipal_reader/verification/check-resident.cjs': 'ac90349aa6122fce5f60b27e8bd54fb5bd7c62686b89503e97e9af5ac8bef377',
    '../../../municipal_reader/verification/check-reader-reflow.cjs': '2ca201cc30a0534aac0a90c0d7fa13606100e9e378b9b62d97cf6a3697dbf6c0',
    '../../../municipal_reader/verification/map-retry.cjs': 'c082d93fbdaca2a80116eded188c19f2b26c81729170079688644f0b41bdf045',
    '../macos/map-evidence.js': '2c975eb69576c376df08ce73fb4bfd853853b7a744facef9efdfe2060bb7efd9',
}


def unified_topics(package):
    shell = (package/'site/development/municipal_reader/site/progress-timeline/shell.js').read_bytes()
    separate = b'<button data-tab="projects"' in shell
    directory = b'rh-directory-link' in shell
    if separate == directory or b'<button data-tab="topics"' not in shell:
        raise ValueError('Unknown Reader navigation')
    return directory


def journey_observers():
    root = Path(__file__).parent
    for name, digest in JOURNEY_SHA256.items():
        path = root/name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Changed independent QA journey '+name)
    print('Verified browser observers', JOURNEY_SHA256, flush=True)
    return root/'journeys_v2'


def navigation_witness(package, observers, legacy):
    manifest = json.loads((package/'release.json').read_bytes())
    return observers/'witness.cjs' if manifest.get('unified_reader') is True else legacy


def run(args):
    b = args.workspace
    qa = b.parent/'reader-phase3b/municipal-website/development/municipal_reader/verification'
    sys.path.insert(0,str(qa/'p0'))
    from run_p0 import Lab, regression, save, require
    out = args.output
    out.mkdir(parents=True)
    s = b/'reader-step3/qa'
    final = b/'reader-step3-final/qa'
    follow = b/'reader-rollback-acceptance/qa'
    nav = b/'reader-navigation'
    # The follow-ups inspect the current scanner targets, never a previous DOM.
    env = dict(os.environ, B=str(b), K=str(qa/'p1'), U=str(qa/'p1'), J=str(qa/'p0'),
               X=str(qa/'regression'), C=str(qa), Q=str(b/'reader-phase3b'),
               Y=str(b/'reader-recheck'), LAST=str(out.parent), F2=str(args.candidate))
    observers=journey_observers()
    tabs='topics-contrast.cjs' if unified_topics(args.candidate) else 'tab-contrast.cjs'
    failures=[]
    with tempfile.TemporaryDirectory(prefix='reader-qualification-') as tmp:
        lab=Lab(Path(tmp).resolve(),args)
        try:
            dest=lab.stage('candidate',args.candidate,args.sha256)
            lab.start('candidate')
            identity=lab.packages['candidate']['identity']
            require(not identity['development'] and identity['manifest_sha256']==args.sha256,'Overlay or wrong package')
            config=lab.root/'config.json'
            save(config,dict(port=lab.port,root=str(dest/'releases/candidate'),out=str(out),
                             identity=identity,profiles=regression.PROFILES,axe=str(nav/'axe.min.js')))
            witness=navigation_witness(args.candidate,observers,nav/'witness.cjs')
            tasks=[qa/'p1/access.cjs',b/'reader-recheck/instrument/accessible.cjs',follow/'manual.cjs',
                   observers/tabs,disclosure_observer(),args.reader/'check-reader-reflow.cjs',qa/'p1/focused.cjs',
                   witness,observers/'search-delivery.cjs',Path(__file__).with_name('timing.cjs')]
            if args.reflow_only:
                tasks=[args.reader/'check-reader-reflow.cjs']
            if args.full:
                tasks.extend([final/'docs.cjs',observers/'map.cjs',observers/'nearby.cjs'])
            for task in tasks:
                print('Browser', task,flush=True)
                extra=dict(env,MUNICIPAL_READER_PORT=str(lab.port))
                if task.name not in ('check-reader-reflow.cjs','map.cjs','nearby.cjs'):
                    extra['NODE_OPTIONS']=f"--require={s/'watch.cjs'} --require={observers/'finish.cjs'}"
                result=subprocess.run(['node',task,config],env=extra,timeout=360)
                if result.returncode:
                    failures.append(task.name)
        finally:
            lab.stop()
    clean=not Path(tmp).exists() and not any(regression.listening(p) for p in range(lab.first,lab.first+5))
    save(out/'run.json',dict(identity=identity,cleanup=clean,failures=failures))
    require(clean and not failures,'Browser execution incomplete: '+str(failures))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ('workspace','output','candidate','runtime','reader'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--sha256',required=True)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--full',action='store_true')
    mode.add_argument('--reflow-only',action='store_true')
    run(parser.parse_args())
