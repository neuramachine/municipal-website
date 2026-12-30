"""Isolate the private resident workflow's planner, signer checks, worker and trusted replay on one tree."""
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory

import story_evidence_auto as previous

BASE=Path(previous.__file__).resolve().parent
PROGRAM = 'development/municipal_intelligence_refresh'


def prepare(tree):
    files = previous.prepare(tree)
    stories = tree/PROGRAM/'municipal_research/stories'

    patch = Path(__file__).with_suffix('.patch')
    if patch.resolve()!=patch:
        raise ValueError('Expected installed processor patch')
    paths = [stories/p for p in ('reading.py','reusable.py','continuing.py')]
    try:
        for p in paths:
            p.chmod(0o600)
        subprocess.run(['/usr/bin/patch','-s','-f','-F','0','-p0','-i',str(patch)],cwd=stories,check=True)
        for p in paths:
            compile(p.read_bytes(),str(p),'exec')
            files[str(p.relative_to(tree))] = sha256(p.read_bytes()).hexdigest()
    finally:
        for p in paths:
            p.chmod(0o400)
    return files


def launch(home, case, *, check_only=False):
    """Import in a fresh interpreter. No request-controlled paths, settings or code."""
    with TemporaryDirectory() as tmp:
        tree = Path(tmp).resolve()/'source'
        files = prepare(tree)
        program = tree/PROGRAM
        for name in ('story_worker_copy.py','story_sign.swift'):
            path = program/name
            path.write_bytes((BASE/name).read_bytes())
            path.chmod(0o400)
        script = """
import json, sys, os
from pathlib import Path
os.umask(0o077)
program,tree,home,case,test,files,paths=json.load(sys.stdin)
sys.path[:]=[program,tree,*paths]
import story_worker_copy,story_approval,story_review
from municipal_research.stories import continuing,runtime,reusable
import resident_dispatch
sys.path[:0]=[program,tree]
from municipal_research.contracts import require,digest
prefix='development/municipal_intelligence_refresh/municipal_research/stories/'
require(reusable.ATOM_STATES and continuing.AUTOMATIC_EVIDENCE and Path(story_worker_copy.__file__).parent==Path(program)
        and runtime.code()==digest({k[len(prefix):]:v for k,v in files.items() if k.startswith(prefix)}),
        'Wrong private processor')
if test:
    story_approval.WORK=Path(tree).parent
    require(story_worker_copy.prepare(story_approval.WORK/'prepared')==files,'Prepared different code')
    receipt=story_worker_copy.retain_release(files)
    print(json.dumps(dict(implementation=runtime.code(),files=len(files),release=receipt.parent.name)))
else:
    resident_dispatch._execute(Path(home),case,automatic=True)
"""
        result = subprocess.run([sys.executable,'-IB','-c',script],text=True,stdout=subprocess.PIPE,
            input=json.dumps([str(program),str(tree),str(home),case,check_only,files,sys.path]),check=True)
        if check_only:
            return json.loads(result.stdout)
