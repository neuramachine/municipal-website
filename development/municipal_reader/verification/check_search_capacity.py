"""Private Reader tests. Use --candidate, --sha256, --runtime and a fresh --output."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE/'p0'))
import run_p0 as qa


def check(args):
    os.umask(0o077)
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix='reader-capacity-') as scratch:
        lab = qa.Lab(Path(scratch).resolve(), args)
        try:
            lab.stage('candidate', args.candidate.resolve(), args.sha256)
            lab.start('candidate')
            lab.browser('concurrent')
            lab.browser('accounts')
            lab.stop()
            lab.start('candidate')
            lab.browser('return')
            subprocess.run(['node', HERE/'check-search-capacity.cjs', lab.root/'browser.json'],
                           check=True, timeout=160)
        finally:
            lab.stop()
            ports = all(not qa.regression.listening(p) for p in range(lab.first, lab.first+5))
            absent = all(subprocess.run(['ps', '-p', str(pid)], capture_output=True).returncode != 0
                         for pid in lab.workers)
            print('Closed ports', ports, 'workers stopped', absent)
    cleanup = dict(ports_closed=ports, workers_stopped=absent, removed=not Path(scratch).exists())
    rows = [json.loads(line) for line in lab.events.read_text().splitlines()]
    expected = [key for key in qa.IDS if key.startswith(('U3.', 'G6.'))]
    passed = (sorted(r['id'] for r in rows) == sorted(expected)
              and all(r['status'] == 'PASS' for r in rows) and all(cleanup.values()))
    qa.save(args.output/'checks.json', dict(identity=lab.packages['candidate']['identity'],
            cleanup=cleanup, passed=passed, events=rows, additional=qa.load(args.output/'additional.json')))
    if not passed:
        raise SystemExit('Reader capacity checks failed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('candidate', 'output', 'runtime'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    check(parser.parse_args())
