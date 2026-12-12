"""Refresh only the reader's shared decision-map dependencies before imports."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

WEB = Path('development/municipal_website/site')
TIMELINE = WEB / 'progress-timeline'
INTELLIGENCE = Path('development/municipal_intelligence_refresh')
GEO = INTELLIGENCE / 'resident_geography'
SHARED = (
    *(WEB / name for name in ('map-focus.js', 'govmap-focus.html', 'govmap-focus.js')),
    # The host creates source cards and layer controls outside the GovMap iframe.
    Path('development/municipal_context_map/web/protocol-map.js'),
    Path('development/municipal_context_map/web/protocol-map.css'),
    *(TIMELINE / name for name in ('decision-map.js', 'evidence-map.js', 'entity-places.js',
                                  'neighborhoods.js', 'timeline.css', 'reviewed.json')),
    INTELLIGENCE / 'progress_expansion/preview.py',
    *(GEO / name for name in ('address_updates.py', 'evidence_places.py', 'local_maps.py',
                              'place_connections.py', 'publish.py')),
)
CATALOGUES = ('event-layers.json', 'place-connections.json', 'address-updates.json',
              'address-revisions.json')


def snapshot(source, runtime):
    """Read one coherent input set without following an old overlay into the reader."""
    paths = set(SHARED)
    for name in CATALOGUES:
        relative = GEO / 'local_sources'
        # If an edition disappears, report the missing input instead of silently
        # retaining a different municipality's stale catalogue or deleting data.
        for root in (source, runtime):
            paths.update(p.relative_to(root) for p in (root / relative).glob('*/' + name))
    files = {}
    for rel in sorted(paths):
        path = source / rel
        if path.is_symlink() or not path.is_file() or source not in path.resolve().parents:
            raise ValueError(f'Missing or indirect map input {path}')
        if runtime not in (runtime / rel).parent.resolve().parents:
            raise ValueError(f'Invalid private runtime directory for {rel}')
        data = path.read_bytes()
        if not data.strip():
            raise ValueError(f'Empty map input {path}')
        if rel.suffix == '.py':
            compile(data, str(path), 'exec')
        elif rel.suffix == '.json':
            obj = json.loads(data)
            if rel.name == 'reviewed.json':
                if not all(obj.get(k) for k in ('issues', 'events', 'records')):
                    raise ValueError(f'Incomplete timeline {path}')
            elif obj.get('city') != 'municipality-' + rel.parent.name:
                raise ValueError(f'Municipality mismatch in {path}')
        files[rel] = data
    return files


def synchronize(source, runtime, *, check=False):
    """Keep the launcher's private databases and reader UI outside the copy set."""
    if not runtime.is_dir() or runtime.is_symlink():
        raise ValueError(f'Expected a private runtime directory at {runtime}')
    source, runtime = source.resolve(), runtime.resolve()
    if source == runtime:
        raise ValueError('The map source and reader must be separate.')
    files = snapshot(source, runtime)
    changed = []
    digest = hashlib.sha256()
    for rel, data in files.items():
        dest = runtime / rel
        digest.update(rel.as_posix().encode() + b'\0' + hashlib.sha256(data).digest())
        if dest.is_symlink() or not dest.is_file() or dest.read_bytes() != data:
            changed.append(rel)
    if changed and not check:
        # Stage beside the private copies. Replace symlinks themselves, never
        # their destinations. Roll back the batch on a failed install.
        with tempfile.TemporaryDirectory(dir=runtime) as name:
            staging = Path(name)
            for rel in changed:
                path = staging / 'new' / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(files[rel])
            if any((source / p).read_bytes() != data for p, data in files.items()):
                raise RuntimeError('Map inputs changed during synchronization. Restart the reader.')
            saved = []
            try:
                for rel in changed:
                    dest, old = runtime / rel, staging / 'old' / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if dest.exists() or dest.is_symlink():
                        old.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(dest, old)
                    saved.append((dest, old))
                    os.replace(staging / 'new' / rel, dest)
                for rel in changed:
                    if (runtime / rel).read_bytes() != files[rel]:
                        raise IOError(f'Readback mismatch at {rel}')
            except BaseException:
                for dest, old in reversed(saved):
                    if old.exists() or old.is_symlink():
                        os.replace(old, dest)
                    else:
                        dest.unlink(missing_ok=True)
                raise
    print('Map inputs', len(files), 'pending' if check else 'updated', len(changed),
          'SHA-256', digest.hexdigest(), flush=True)
    if check:
        for rel in changed:
            print(source / rel)
    return changed
