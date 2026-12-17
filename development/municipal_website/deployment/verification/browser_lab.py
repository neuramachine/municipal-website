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
    'journeys_v2/recovery.cjs': 'f51297895f5ea7481b8fc399d003e4cf5e109017f0601c08ed1749c8f02d3825',
    'journeys_v2/map.cjs': 'f752475283709c60ad19424f3ba079511f59229414ba2c570433521283c75186',
    'journeys_v2/tab-contrast.cjs': '0a67e171e0e531d82b91e4069c640799edf39c612d8f100fbb9a4c1a43feabf6',
    'journeys_v2/search-delivery.cjs': '545a4933648040aa6cdee8c032e885f74c27d4511ba36ef79c10d492532c2a41',
    'journeys_v2/nearby.cjs': 'bddc48b241c9cbec9c66af53b8144f122ee58c3414539eda8b1522d3a219d722',
    'journeys_v2/layers.cjs': '54c720b4e8f14b223b6944de3f123590930ada6b61c150a80eaba73b6843d152',
    '../../../municipal_reader/verification/check-reader-reflow.cjs': '2ca201cc30a0534aac0a90c0d7fa13606100e9e378b9b62d97cf6a3697dbf6c0',
    '../../../municipal_reader/verification/map-retry.cjs': 'a8d8eaa4f49b36dd126dc1628bf39cfd0aec9ca25292b4e45bcab26022ed4fb9',
    '../macos/map-evidence.js': '2c975eb69576c376df08ce73fb4bfd853853b7a744facef9efdfe2060bb7efd9',
}


def journey_observers():
    root = Path(__file__).parent
    for name, digest in JOURNEY_SHA256.items():
        path = root/name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Changed independent QA journey '+name)
    print('Verified browser observers', JOURNEY_SHA256, flush=True)
    return root/'journeys_v2'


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
            tasks=[qa/'p1/access.cjs',b/'reader-recheck/instrument/accessible.cjs',follow/'manual.cjs',
                   observers/'tab-contrast.cjs',disclosure_observer(),args.reader/'check-reader-reflow.cjs',qa/'p1/focused.cjs',
                   nav/'witness.cjs',observers/'search-delivery.cjs',Path(__file__).with_name('timing.cjs')]
            if args.reflow_only:
                tasks=[args.reader/'check-reader-reflow.cjs']
            if args.full:
                tasks.extend([final/'docs.cjs',observers/'map.cjs',observers/'nearby.cjs'])
            for task in tasks:
                print('Browser', task,flush=True)
                extra=dict(env,MUNICIPAL_READER_PORT=str(lab.port))
                if task.name not in ('check-reader-reflow.cjs','map.cjs','nearby.cjs'):
                    extra['NODE_OPTIONS']='--require='+str(s/'watch.cjs')
                if task.name=='nearby.cjs':
                    # The two map observers share one HTTP recovery per package.
                    maps=out/'map.jsonl'
                    used=not maps.exists() or any('first' in json.loads(line) for line in maps.read_text().splitlines())
                    extra['READER_MAP_REPLAY_USED']='1' if used else '0'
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
