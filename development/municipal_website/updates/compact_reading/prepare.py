"""Opt-in Website Updates worker preparation. No registration, signing or dispatch.

Use prepare(tree) in place of story_evidence_atomic.prepare(tree) for a fresh
private tree before signing. Run this file with the external processor on
PYTHONPATH to verify the patch in a temporary tree. Existing jobs keep their
original replay implementation.
"""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import story_evidence_atomic as atomic

STORIES = atomic.PROGRAM + '/municipal_research/stories/'
BASE = '3324ec2a9183e3892d64daebed002ef3bd25685f19f28ebc2a186cacd1c53fa3'
PACKET = 'e390e52a265755cd076aa0e18fb6b388124b3746a361090a0c83b7a098666f71'
COMPACT = 'a50d5cb1d8790d6f5856824ced3c09e9b05071ecadab3249c9a98727dc9c750a'


def prepare(tree):
    files = atomic.prepare(tree)
    for name, expected in [('reading.py', BASE), ('packet.py', PACKET)]:
        key = STORIES + name
        if files[key] != expected or sha256((tree / key).read_bytes()).hexdigest() != expected:
            raise ValueError(f'Unverified processor version for {name}')
    key = STORIES + 'reading.py'
    source = tree / key
    patch = Path(__file__).resolve().with_name('reading.patch')
    source.chmod(0o600)
    try:
        subprocess.run(['/usr/bin/patch', '-s', '-f', '-F', '0', '-p0', '-i', str(patch)],
                       cwd=source.parent, check=True)
        raw = source.read_bytes()
        if sha256(raw).hexdigest() != COMPACT:
            raise ValueError('Unexpected reading implementation')
        compile(raw, str(source), 'exec')
        files[key] = COMPACT
    finally:
        source.chmod(0o400)
    return files


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        prepare(Path(tmp).resolve() / 'worker')
        print('Verified compact reading worker', COMPACT)
