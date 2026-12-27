"""Check this source snapshot against an existing private study and run offline tests."""
import argparse
import os
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('workspace', type=Path)
root = parser.parse_args().workspace.resolve()
source = Path(__file__).resolve().parent
runs = root / 'runs'
desk = root / 'municipal_data/collection'
for path in sorted(source.glob('desk-*/**/*.py')):
    relative = path.relative_to(source)
    if path.read_bytes() != (runs / relative).read_bytes():
        raise SystemExit(f'Private source mismatch: {relative}')

agent = desk / 'batch_candidate/agent.py'
trial = runs / 'desk-loop-1227/tools/agent.py'
result = subprocess.run(['diff', '-u', '-L', 'a/' + str(agent.relative_to(root)),
                         '-L', 'b/' + str(agent.relative_to(root)), agent, trial],
                        stdout=subprocess.PIPE)
if result.returncode != 1 or result.stdout != (source / 'opening.patch').read_bytes():
    raise SystemExit('Private reader differs from the reviewed patch')

paths = ['desk-dates-1227', 'desk-qualification-1227', 'desk-loop-1227',
         'desk-savings-1227', 'collection-efficiency-20261227',
         'collection-validation-20261226', 'desk-evidence-routing']
env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(runs / d) for d in paths] + [str(desk)]))
python = desk.parent / 'expansion_2020/.runtime/bin/python'
for test in ['test_dates.py', 'offline_dates.py']:
    subprocess.run([python, '-B', runs / paths[0] / test], cwd=desk, env=env, check=True)
