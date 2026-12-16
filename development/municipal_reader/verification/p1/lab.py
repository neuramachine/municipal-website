"""Private Reader browser runs with mandatory cleanup checks."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'p0'))
from run_p0 import Lab, regression, save, require


def run(args):
    os.umask(0o077)
    args.output.mkdir(parents=True)
    require(len(set(args.tasks))==len(args.tasks),'Duplicate browser tasks')
    failed=[]
    with tempfile.TemporaryDirectory(prefix='reader-p1-') as scratch:
        lab=Lab(Path(scratch).resolve(),args)
        try:
            dest=lab.stage('candidate',args.candidate,args.sha256)
            lab.start('candidate')
            staged=dest/'releases/candidate'
            cfg=lab.root/'config.json'
            save(cfg,dict(port=lab.port,root=str(staged),out=str(args.output.resolve()),
                          identity=lab.packages['candidate']['identity'],profiles=regression.PROFILES,
                          axe=str(args.axe.resolve()) if args.axe else None))
            for name in args.tasks:
                try:
                    result=subprocess.run(['node',HERE/(name+'.cjs'),cfg],
                        env=dict(os.environ,MUNICIPAL_READER_PORT=str(lab.port)))
                    if result.returncode:
                        failed.append(name)
                except OSError as exc:
                    print(type(exc).__name__)
                    failed.append(name)
        finally:
            lab.stop()
    cleanup=dict(removed=not Path(scratch).exists(),ports_closed=all(
        not regression.listening(p) for p in range(lab.first,lab.first+5)),workers_absent=all(
        subprocess.run(['ps','-p',str(p)],capture_output=True).returncode!=0 for p in lab.workers))
    save(args.output/'run.json',dict(identity=lab.packages['candidate']['identity'],cleanup=cleanup,
                                     tasks=args.tasks,execution_errors=failed))
    print('Cleanup',cleanup)
    require(all(cleanup.values()) and not failed,'Incomplete execution')
    rows=[json.loads(line) for f in args.output.glob('*.jsonl') for line in f.read_text().splitlines()]
    return 2 if not rows or any(r['status']!='PASS' for r in rows) else 0


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ('candidate','runtime','output','axe'):
        parser.add_argument('--'+k,required=k!='axe',type=Path)
    parser.add_argument('--sha256',required=True)
    parser.add_argument('tasks',choices=['claims','routes','access','nearby','forms','focused','fallback'],nargs='+')
    sys.exit(run(parser.parse_args()))
