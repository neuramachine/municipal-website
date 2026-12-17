"""Run the existing independent QA browser journeys under the private P0 lab."""
import argparse
import hashlib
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
    'journeys_v2/map.cjs': '66181f953cd2f20d9cff695531ebb366fc739938109e915494f4ac5c8b2279dc',
    'journeys_v2/tab-contrast.cjs': '0a67e171e0e531d82b91e4069c640799edf39c612d8f100fbb9a4c1a43feabf6',
    'journeys_v2/search-delivery.cjs': '545a4933648040aa6cdee8c032e885f74c27d4511ba36ef79c10d492532c2a41',
    'journeys_v2/nearby.cjs': 'e6ce3d0922189775866d6620a774b84bae3ac1d125e4cf58fd961535c571de6d',
    'journeys_v2/layers.cjs': '6a3a3a9d3a936ae60095b7c66e0ae232111e67661cff7e155fc8bac2ade678a7',
    '../../../municipal_reader/verification/check-reader-reflow.cjs': '2ca201cc30a0534aac0a90c0d7fa13606100e9e378b9b62d97cf6a3697dbf6c0',
    '../../../municipal_reader/verification/map-retry.cjs': 'fc4d08e7bc39e2740902e248a423c47cd75fe79de5bbd77a86c202f4b3234533',
    '../macos/map-evidence.js': 'be8170d085f6416d1cc6dc488583f075024d6e4110a8bd1a0b1bde31cd2ca440',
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
