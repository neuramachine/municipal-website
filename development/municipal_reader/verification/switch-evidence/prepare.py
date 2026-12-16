"""Create an evidence-only companion for the independently owned P0 runner."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess


SOURCES = {
    'switches.py': '00a51f99f3f9b7f411f2240b96e53e79feda4251d906bb77bab1e65830e1f03f',
    'transition.cjs': '077503be63648069a0358d2380c6a4565b454378963c179bd4be5669b8853185',
}


def prepare(source, destination):
    files = {name: (source / name).read_bytes() for name in SOURCES}
    if {name: sha256(data).hexdigest() for name, data in files.items()} != SOURCES:
        raise ValueError('Review the observer against this QA revision before use')
    destination.mkdir(mode=0o700)
    for name, data in files.items():
        (destination / name).write_bytes(data)
    # Never edit the independent tests. The observer only adds durable
    # event capture and requests a final signed-in observation on error.
    changes = Path(__file__).resolve().with_name('observe.patch')
    subprocess.run(['/usr/bin/patch', '-p1', '-F0', '-i', changes],
                   cwd=destination, check=True, stdin=subprocess.DEVNULL)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('p0', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    prepare(args.p0, args.destination)
