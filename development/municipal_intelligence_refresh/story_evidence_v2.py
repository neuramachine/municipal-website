"""Build an isolated evidence-first processor before signing. Never edit an old worker."""
from hashlib import sha256
from pathlib import Path
import subprocess

import story_worker_copy


def prepare(destination, *, configure=None):
    """configure is the operator's trusted profile builder. No inputs from a job."""
    files=story_worker_copy.prepare(destination)
    if configure:
        configure(destination)
    package=destination/'development/municipal_intelligence_refresh/municipal_research/stories'
    changes=Path(__file__).with_suffix('.patch')
    if changes.resolve()!=changes:
        raise ValueError('Expected the installed evidence upgrade')
    paths=[package/name for name in ('reading.py','reusable.py','continuing.py')]
    for p in paths:
        p.chmod(0o600)
    subprocess.run(['/usr/bin/patch','-s','-f','-F','0','-p0','-i',str(changes)],
                   cwd=package,check=True)
    for p in paths:
        p.chmod(0o400)
        compile(p.read_bytes(),str(p),'exec')
    for name in files:
        path=destination/name
        if path.resolve()!=path or path.stat().st_mode & 0o277:
            raise ValueError('Processor is not sealed')
    return {name:sha256((destination/name).read_bytes()).hexdigest() for name in files}
