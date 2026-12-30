"""Small, explicit Reader runtime tree. Never walk the weekly workspace or databases."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]
WEB = Path('development/municipal_website')
MAC = WEB/'deployment/macos'
READER = Path('development/municipal_reader')
GEO = Path('development/municipal_intelligence_refresh/resident_geography')
# Include lazily imported search, map and presentation modules as well as startup imports.
DIRECTORIES = {
    WEB/'deployment': '.py',
    Path('development/municipal_unified'): '.html .js .css',
    Path('development/municipal_resident'): '.js .css',
    WEB/'updates': '.js .css',
    WEB: '.py .json .sql', WEB/'data': '.json', MAC: '.py .json .html .js .css',
    READER: '.py', READER/'dev': '.py .js',
    Path('development'): '.py', Path('municipal_data/explorer'): '.py',
    Path('development/municipal_context_map/web'): '.css .js',
    **{Path('development')/name: '.py .sql' for name in (
        'municipal_dashboard/src/municipality', 'municipal_context_map',
        'municipal_context_map/citizen_experience', 'municipal_context_research_v2',
        'codex_semantic_decisions_poc_v1', 'codex_semantic_decisions_poc_v1/matter_context',
        'municipal_graph_followup/client', 'municipal_source_connections/tools',
        'municipal_intelligence_refresh', *('municipal_intelligence_refresh/'+part for part in (
            'progress_expansion','progress_pilot','answers','archive','decision_relevance',
            'answer_search','resident_geography','resident_overview','resident_research')))}
}
TREES = {WEB/'site': '.html .js .css .svg .woff2', READER/'site': '.html .js .css .svg',
         READER/'captures': '.csv .png', GEO/'local_sources': '.json'}
SKIP = {'verification','validation','tests','reports','logs','node_modules','__pycache__','tmp',
        'output','dist','build','coverage','cache','generated'}


def included(path):
    if path.parent==WEB/'updates' and path.name not in ('resident-guide.js','resident-guide.css'):
        return False
    if any(p in SKIP or p.startswith(('.', '~', '#')) for p in path.parts):
        return False
    if path.name.startswith(('test_', 'test-', 'tmp-', 'tmp_')) or path.stem.endswith(('.tmp','.bak','.test')):
        return False
    if path.parent == WEB/'deployment' and path.name != 'packing_parity.py':
        return False
    if path == READER/'dev/watch.py':  # Supervisor itself is outside the application.
        return False
    if path in (WEB/'site/local-osm.json', WEB/'site/municipality-menu.json'):
        return True
    return (path.suffix in DIRECTORIES.get(path.parent, '').split() or
            any(path.is_relative_to(base) and path.suffix in extensions.split()
                for base, extensions in TREES.items()))


def files(root):
    for base in DIRECTORIES:
        for path in (root/base).glob('*'):
            rel = path.relative_to(root)
            if included(rel) and path.is_file():
                yield rel
    for base in TREES:
        for folder, dirs, names in os.walk(root/base):
            dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith('.')]
            for name in names:
                rel = (Path(folder)/name).relative_to(root)
                if included(rel):
                    yield rel


def config(local):
    pointer = local.weekly/'config.json'
    yield pointer
    try:
        package = Path(json.loads(pointer.read_bytes())['package']).resolve()
    except (OSError, ValueError, KeyError, TypeError):
        pass  # Keep watching the pointer, let source_package report the rejection.
    else:
        yield package/'release.json'
    yield local.weekly/'state'/local.gateway.CITY/'current.json'
    yield local.state/'accounts/google.json'
    yield Path(os.getenv('GOVMAP_KEY_FILE', local.verification.parent/'.local/govmap-key')).expanduser()
    yield local.verification/'answer-repair/checks.json'
    if os.getenv('MUNICIPAL_REVIEWED_QUESTIONS'):
        yield Path(os.environ['MUNICIPAL_REVIEWED_QUESTIONS'])
    yield local.workspace/'web.json'


def fingerprint(entries):
    return sha256(json.dumps(sorted((str(k), v) for k, v in entries.items())).encode()).hexdigest()


class Scanner:
    def __init__(self, local, root=ROOT):
        self.root, self.local = root, local
        self.cache = {}

    def scan(self):
        cache = {}
        def read(path):
            try:
                stat = path.stat()
                key = path, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
                cache[key] = self.cache.get(key) or sha256(path.read_bytes()).hexdigest()
                return cache[key]
            except OSError as exc:
                return type(exc).__name__
        code = {p:read(self.root/p) for p in files(self.root)}
        settings = {p:read(p) for p in config(self.local)}
        self.cache = cache
        return code, settings

    def describe(self, code, settings):
        def git(*args):
            return subprocess.check_output(['git','--no-optional-locks','-C',self.root,*args],timeout=8,stderr=subprocess.DEVNULL)
        try:
            commit = git('rev-parse','HEAD').decode().strip()
            changed = git('status','--porcelain=v1','-z','--no-renames','--untracked-files=all','--',
                          *map(str,TREES), *(f':(glob){p}/*' for p in DIRECTORIES))
            dirty = any(included(Path(os.fsdecode(item[3:]))) for item in changed.split(b'\0') if item)
        except (OSError, subprocess.SubprocessError):
            commit = dirty = None
        return dict(commit=commit, dirty=dirty, source=fingerprint(code), version=fingerprint(code | settings))


def checked_bytes(rel, expected, *, validate=True):
    data = (ROOT/rel).read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f'{rel.name} changed during loading')
    if validate and rel.suffix == '.py':
        compile(data, rel.name, 'exec')
    if validate and rel.suffix == '.js':
        result = subprocess.run(['node','--check','--input-type=module'], input=data,
                                capture_output=True, timeout=10)
        if result.returncode:
            location = result.stderr.decode(errors='replace').splitlines()[0]
            raise ValueError(f'JavaScript syntax error in {rel.name} {location}')
    return data
