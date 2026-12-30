"""Build only a new, isolated processor before signing. No change to installed workers."""
from hashlib import sha256
from pathlib import Path
import subprocess

import story_evidence_v2


def prepare(destination, *, configure=None):
    files = story_evidence_v2.prepare(destination, configure=configure)
    package = destination/'development/municipal_intelligence_refresh/municipal_research/stories'
    changes = Path(__file__).with_suffix('.patch')
    if changes.resolve() != changes:
        raise ValueError('Expected the installed evidence upgrade')
    paths = [package/name for name in ('reading.py', 'reusable.py', 'continuing.py')]
    for path in paths:
        path.chmod(0o600)
    try:
        subprocess.run(['/usr/bin/patch', '-s', '-f', '-F', '0', '-p0', '-i', str(changes)],
                       cwd=package, check=True)
        for path in paths:
            compile(path.read_bytes(), str(path), 'exec')
    finally:
        for path in paths:
            path.chmod(0o400)
    for name in files:
        path = destination/name
        if path.resolve() != path or path.stat().st_mode & 0o277:
            raise ValueError('Processor is not sealed')
    return {name: sha256((destination/name).read_bytes()).hexdigest() for name in files}
