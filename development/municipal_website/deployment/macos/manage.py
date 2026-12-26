"""Install and operate the system LaunchDaemon from a Mac admin session."""

import argparse
from contextlib import contextmanager
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import plistlib
import pwd
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import time

ROOT = Path('/Library/Application Support/Katzrin')
ACCOUNT = '_katzrin'
LABEL = 'org.neuramachine.katzrin'
TARGET = 'system/' + LABEL
PLIST = Path('/Library/LaunchDaemons') / (LABEL + '.plist')
LAUNCHCTL = '/bin/launchctl'
PYTHON = '/opt/homebrew/bin/python3.14'
SUPPORT = Path('development/municipal_website/deployment/macos')
OLLAMA = Path('/Applications/Ollama.app')
PORTS = (*range(29067, 29073), *range(29087, 29092))


def run(*args, **options):
    return subprocess.run(args, check=True, **options)


def check(*args):
    return subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def launch(*args):
    return run(LAUNCHCTL, *args)


def listener(port):
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def ensure_free():
    # Try binding each address so wildcard listeners also count as conflicts.
    for port in PORTS:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(('127.0.0.1', port))
            except OSError as error:
                raise RuntimeError(f'Port {port} is unavailable. Existing listeners were left running.') from error


def mkdir(path, mode, uid=0, gid=0):
    path.mkdir(mode=mode, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid):
        raise RuntimeError(f'Unexpected directory owner or type at {path}')
    os.chown(path, uid, gid)
    path.chmod(mode)


def filehash(path):
    with path.open('rb') as source:
        digest = hashlib.sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
        return digest.hexdigest()


# Bound to the data snapshot, but hashed separately in the release inventory.
REVIEWED = SUPPORT.parents[1] / 'data/reviewed-questions.json'
# Only public lookup tables whose entries can be bound to an approved source.
LOOKUPS = tuple(SUPPORT.parents[1] / 'data' / name for name in (
    'municipal-directory.json', 'municipal-services.json', 'municipal-tenders.json',
    'construction-pages.json', 'reviewed-pdfs.json'))


def check_lookups(site, citations, city):
    for path in LOOKUPS:
        table = json.loads((site / path).read_bytes())
        if table['city'] != city or not table['records']:
            raise ValueError(f'Wrong or empty lookup edition: {path}')
        for row in table['records']:
            if (row.get('city', city) != city or not row.get('sha')
                    or citations.get(row['doc']) != row['sha']
                    or ('review' in row and row['review'] not in ('confirmed', 'corrected'))):
                raise ValueError(f'Unapproved lookup source in {path}: {row["doc"]}')


def snapshot_id(files):
    """Fingerprint the shared resident data independently of the page layouts."""
    data = {name: digest for name, digest in files.items()
            if Path(name) in LOOKUPS or (name.startswith('resident/') and name != 'resident/dashboard.html')
            or (name.startswith('development/municipal_intelligence_refresh/resident_geography/')
                and Path(name).suffix in {'.json', '.geojson'})}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def reader_routing(settings, config, hostname):
    primary = settings['hostname']
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.' + re.escape(primary), hostname):
        raise RuntimeError('Use a single Reader subdomain of the existing public hostname')
    ingress = config['ingress']
    route = next((item for item in ingress if item.get('hostname') == primary), {})
    if (route.get('service') != 'http://127.0.0.1:29070'
            or (ingress and ingress[-1] != {'service': 'http_status:404'})
            or any(item.get('hostname') == hostname for item in ingress)):
        raise RuntimeError('The current tunnel does not have the expected restricted ingress')
    return ({**settings, 'reader_hostname': hostname},
            {**config, 'ingress': [*ingress[:-1], {**route, 'hostname': hostname}, ingress[-1]]})


def atomic(path, raw, gid=0, mode=0o640):
    fd, filename = tempfile.mkstemp(dir=path.parent)
    pending = Path(filename)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            os.fchown(stream.fileno(), 0, gid)
            os.fchmod(stream.fileno(), mode)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def reviewed_environment(site, data):
    files = data['files']
    name = str(REVIEWED)
    if name not in files:
        return {}
    component = site / name
    if (not data.get('reader_only') or data.get('preview_only') or not data.get('snapshot')
            or data['snapshot'] != snapshot_id(files) or component.is_symlink()
            or filehash(component) != files[name]):
        raise RuntimeError('Invalid reviewed Reader component')
    catalogue = json.loads(component.read_bytes())
    inputs = catalogue['inputs']
    signature = inputs['signature']
    receipts = {p.name:files[str(p)] for p in LOOKUPS if p.name.startswith('municipal-')}
    if (catalogue['snapshot'] != data['snapshot'] or not catalogue['cards']
            or str(REVIEWED.parent.parent/'reviewed_questions.py') not in files
            or inputs['web'] != files['resident/official-web.json']
            or inputs['research'] != files['resident/research.sqlite3']
            or inputs['reviewed'] != files['resident/reviewed-search.sqlite3']
            or inputs['receipts'] != receipts
            or any(c['city'] != signature['city'] for c in catalogue['cards'])
            or any(files.get('resident/'+key)!=value for key,value in signature.items()
                   if key not in ('city','format'))):
        raise RuntimeError('Mismatched reviewed Reader edition')
    # Pending release QA cannot authorize serving reviewed answers.
    if data.get('resident_scope_approved') is not True:
        return {}
    return dict(MUNICIPAL_REVIEWED_QUESTIONS=str(component),
                MUNICIPAL_REVIEWED_QUESTIONS_SHA256=files[name])


def source_package(folder, *, manifest=None):
    folder = folder.resolve(strict=True)
    record = folder / 'release.json'
    data = json.loads(record.read_text() if manifest is None else manifest)
    if (data.get('resident_scope_approved') is not True or
            not re.fullmatch(r'[0-9a-f]{40}', data.get('commit', '')) or
            not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', data.get('release', ''))):
        raise RuntimeError('An approved resident-only release manifest is required')
    if data.get('preview_only'):
        raise RuntimeError('A development overlay cannot be installed')
    index = data['files']
    if 'snapshot' in data and data['snapshot'] != snapshot_id(index):
        raise RuntimeError('The shared resident snapshot fingerprint differs from the manifest')
    if data.get('reader_only'):
        if not data.get('interfaces') or any(str(path) not in index for path in LOOKUPS):
            raise RuntimeError('Reader-only package lacks the interface or reviewed search tables')
    if 'interfaces' in data:
        interfaces = data['interfaces']
        if (not isinstance(interfaces, dict) or set(interfaces) != {'original', 'reader'}
                or not all(isinstance(revision, str) and re.fullmatch(r'[0-9a-f]{40}', revision)
                           for revision in interfaces.values())
                or data.get('snapshot') != snapshot_id(index)
                or 'development/municipal_reader/site/progress-timeline/index.html' not in index
                or str(SUPPORT / 'reader_views.py') not in index):
            raise RuntimeError('Invalid dual-interface release manifest')
    required = [SUPPORT / n for n in ('service.py', 'preflight.py', 'manage.py', 'katzrinctl',
                                     'gateway.py', 'encoder.json', 'instruct.json',
                                     'resident_server.py', 'resident_catalog.py')]
    required += [SUPPORT.parent / name for name in ('cloud_preview.py', 'packing_parity.py', 'readiness.py')]
    required += [SUPPORT.parent / name for name in ('test_macos_preflight.py', 'test_packing_parity.py',
                                                   'test_readiness.py')]
    required += [SUPPORT.parents[1] / 'requirements.txt',
                 SUPPORT.parents[1] / 'server.py']
    required += [Path('resident') / n for n in ('presentation.json', 'timeline.json',
                                               'packing-parity.json', 'question-coverage.json',
                                               'guidance.json', 'answers.json', 'municipalities.json',
                                               'dashboard.html', 'evidence-aliases.json', 'publishers.json',
                                               'geography.json', 'map-base.json', 'local-map.json',
                                               'corpus.sqlite3', 'official-sources.zip', 'source-text-cache.zip')]
    if any(str(path) not in index for path in required) or not data.get('citations'):
        raise RuntimeError('Release manifest is missing the launcher, application, or citations')
    site = folder / 'site'
    if site.is_symlink():
        raise RuntimeError('Release site cannot be a symbolic link')
    for member, digest in index.items():
        relative = Path(member)
        if (relative.is_absolute() or '..' in relative.parts or str(relative) != member or
                any(part.startswith('.') for part in relative.parts) or
                not re.fullmatch(r'[a-f0-9]{64}', digest)):
            raise RuntimeError(f'Invalid release file entry {member}')
        item = site / relative
        if (item.resolve(strict=True) != item or not item.is_file()
                or filehash(item) != digest):
            raise RuntimeError(f'Release file check failed for {member}')
    if 'resident/content.json' in index:
        if __package__:
            from . import resident_content
        else:
            import resident_content
        if str(SUPPORT/'resident_content.py') not in index:
            raise RuntimeError('Missing release bindings for resident content')
        prepared = json.loads(resident_content.packaged(site, data))
        if prepared['format'] == 2 and str(SUPPORT/'decision_comparisons.py') not in index:
            raise RuntimeError('Missing comparison validator')
    web_sources(site, data)
    reviewed_environment(site, data)
    return folder, data


def setup_account():
    dscl = '/usr/bin/dscl'
    user = '/Users/' + ACCOUNT
    group = '/Groups/' + ACCOUNT
    try:
        identity = pwd.getpwnam(ACCOUNT)
    except KeyError:
        used = {p.pw_uid for p in pwd.getpwall()} | {g.gr_gid for g in grp.getgrall()}
        uid = next(n for n in range(450, 499) if n not in used)
        run(dscl, '.', '-create', group)
        run(dscl, '.', '-create', group, 'PrimaryGroupID', str(uid))
        run(dscl, '.', '-create', user)
        for key, value in {
            'UniqueID': str(uid), 'PrimaryGroupID': str(uid), 'UserShell': '/usr/bin/false',
            'NFSHomeDirectory': str(ROOT / 'home'), 'IsHidden': '1', 'Password': '*',
            'RealName': 'Katzrin municipal service',
        }.items():
            run(dscl, '.', '-create', user, key, value)
        identity = pwd.getpwnam(ACCOUNT)
    groups = set(subprocess.check_output(['/usr/bin/id', '-Gn', ACCOUNT], text=True).split())
    # macOS nests localaccounts in the print group and everyone in the
    # default share-point group. The service still has no interactive shell,
    # privileged group membership, or access to the operator's home.
    system_groups = {ACCOUNT, 'everyone', 'localaccounts', '_lpoperator', 'com.apple.sharepoint.group.1'}
    if (identity.pw_uid == 0 or identity.pw_gid != grp.getgrnam(ACCOUNT).gr_gid or
            identity.pw_dir != str(ROOT / 'home') or identity.pw_shell != '/usr/bin/false'
            or groups - system_groups):
        raise RuntimeError('The existing macOS account does not have the required restrictions')
    for path in ('/Users/igor', '/Users/igor/.ssh', '/Users/igor/Desktop/projects/DocSegmantation'):
        if check('/usr/bin/sudo', '-u', ACCOUNT, '/bin/test', '-x', path):
            raise RuntimeError(f'The service account can traverse {path}')
    return identity


@contextmanager
def lock():
    # Serialize root operations without placing privileged state in a writable directory.
    with (ROOT / 'control.lock').open('a') as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def import_models(source, site, gid):
    dest = ROOT / 'models'
    mkdir(dest, 0o750, gid=gid)
    # Ollama 0.40.21 checks the v2 directory before falling back to the
    # pinned legacy manifests. Keep its runtime metadata separate and writable.
    mkdir(dest / 'manifests-v2', 0o750, gid=gid)
    mkdir(dest / 'metadata', 0o700, pwd.getpwnam(ACCOUNT).pw_uid, gid)
    for model, tag, filename, expected in (
        ('qwen3-vl', '8b-instruct-q4_K_M', 'instruct.json',
         '0533d74300e4f9bc367d675d4e64ffd073d50ff16a2b4096cc2e8a1cf8c96319'),
        ('bge-m3', 'latest', 'encoder.json',
         '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab'),
    ):
        manifest = site / SUPPORT / filename
        if filehash(manifest) != expected:
            raise RuntimeError(f'Unexpected model manifest for {model}')
        for item in [json.loads(manifest.read_text())['config'], *json.loads(manifest.read_text())['layers']]:
            digest = item['digest'].removeprefix('sha256:')
            if not re.fullmatch(r'[a-f0-9]{64}', digest):
                raise RuntimeError('Invalid model blob fingerprint')
            mkdir(dest / 'blobs', 0o750, gid=gid)
            filename = 'sha256-' + digest
            target = dest / 'blobs' / filename
            if not target.exists():
                pending = target.with_suffix('.pending')
                shutil.copyfile(source / 'blobs' / filename, pending)
                if pending.stat().st_size != item['size'] or filehash(pending) != digest:
                    pending.unlink()
                    raise RuntimeError(f'Invalid pinned model blob for {model}')
                os.chown(pending, 0, gid)
                pending.chmod(0o640)
                pending.replace(target)
            elif target.stat().st_size != item['size'] or filehash(target) != digest:
                raise RuntimeError(f'The installed model blob for {model} is corrupt')
        marker = dest / 'manifests/registry.ollama.ai/library' / model / tag
        marker.parent.mkdir(parents=True, exist_ok=True)
        for parent in marker.parents:
            if parent == dest:
                break
            mkdir(parent, 0o750, gid=gid)
        atomic(marker, manifest.read_bytes(), gid)


def allow_service_link(path, gid):
    # Darwin uses the link's mode during resolution. The installer's private
    # umask otherwise leaves release and Python links readable only by root.
    os.lchown(path, 0, gid)
    run('/bin/chmod', '-h', '750', str(path))


def independent_check(*args):
    # Only the separately provisioned inspector is trusted. A candidate cannot
    # supply its own authorization, verifier, interpreter or Python modules.
    inspector = ROOT.with_name('KatzrinQA') / 'g1.py'
    for path in (inspector.parent, inspector):
        info = path.lstat()
        if (path.resolve(strict=True) != path or info.st_uid != 0 or info.st_mode & 0o022
                or (path == inspector and not stat.S_ISREG(info.st_mode))):
            raise RuntimeError('Unsafe G1 inspector')
    run('/usr/bin/python3', '-I', '-B', str(inspector), *args,
        cwd='/', env={'PATH':'/usr/bin:/bin'}, timeout=300)


def approved_bytes(folder, data, manifest=None):
    raw = (folder/'release.json').read_bytes() if manifest is None else manifest
    if json.loads(raw) != data:
        raise RuntimeError('Release changed since package verification')
    independent_check('permit', hashlib.sha256(raw).hexdigest())
    return raw


def install_release(folder, data, gid, *, manifest=None):
    raw = approved_bytes(folder, data, manifest)
    dest = ROOT / 'releases' / data['release']
    if dest.exists():
        if (dest.resolve(strict=True) != dest or (dest/'release.json').read_bytes() != raw):
            raise RuntimeError('This release name already identifies different content')
        # A resumed installation must be checked before running any staged code.
        installed_pin(dest)
        return dest
    with tempfile.TemporaryDirectory(dir=dest.parent) as work:
        stage = Path(work) / dest.name
        site = stage / 'site'
        site.mkdir(parents=True)
        for name, digest in data['files'].items():
            target = site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / 'site' / name, target)
            if filehash(target) != digest:
                raise RuntimeError(f'Release file changed while copying {name}')
        # QA pins the byte digest. Reformatting JSON here invalidates authorization.
        (stage/'release.json').write_bytes(raw)
        # Keep the installation recipe fixed to binary packages and the
        # versioned requirements shipped in this reviewed release.
        requirements = site / SUPPORT.parents[1] / 'requirements.txt'
        for line in requirements.read_text().splitlines():
            if not re.fullmatch(r'[A-Za-z0-9_-]+==[A-Za-z0-9._-]+', line):
                raise RuntimeError('Use only pinned binary Python dependencies')
        run(PYTHON, '-I', '-m', 'venv', str(stage / 'venv'))
        python = str(stage / 'venv/bin/python')
        run(python, '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check',
            'install', '--only-binary=:all:', '--no-cache-dir', '-r', str(requirements))
        run(python, '-I', '-m', 'pip', '--isolated', 'check')
        for directory, dirs, files in os.walk(stage):
            mkdir(Path(directory), 0o750, gid=gid)
            for filename in files:
                f = Path(directory) / filename
                if f.is_symlink():
                    allow_service_link(f, gid)
                    continue
                mode = 0o750 if f.stat().st_mode & 0o100 else 0o640
                os.chown(f, 0, gid)
                f.chmod(mode)
        stage.replace(dest)
    return dest


def current(name='current'):
    try:
        return (ROOT / name).resolve(strict=True)
    except FileNotFoundError:
        return None


def set_link(name, release):
    if release.parent != ROOT / 'releases':
        raise RuntimeError('Invalid release location')
    pending = ROOT / (name + '.pending')
    pending.unlink(missing_ok=True)
    pending.symlink_to(release.relative_to(ROOT))
    allow_service_link(pending, grp.getgrnam(ACCOUNT).gr_gid)
    pending.replace(ROOT / name)


def verify_candidate(release, reviewed_origin):
    print('Checking the staged site against development on separate loopback ports.', flush=True)
    run('/usr/bin/sudo', '-u', ACCOUNT, str(release / 'venv/bin/python'), '-B', '-u',
        str(release / 'site' / SUPPORT / 'service.py'), str(ROOT), '--preflight', str(release),
        reviewed_origin, cwd=ROOT)


def publish_controller(release, gid, *, legacy=False):
    for filename in ('manage.py', 'katzrinctl'):
        source = release / 'site' / SUPPORT / filename
        # Qualified sites may embed an older controller. Keep the independently
        # enrolled admin implementation, except during full legacy recovery.
        if filename == 'manage.py' and not legacy:
            source = ROOT.with_name('KatzrinQA') / filename
            if source.resolve(strict=True) != source or any(
                    p.stat().st_uid != 0 or p.stat().st_mode & 0o022 for p in (source, source.parent)):
                raise RuntimeError('Unsafe enrolled controller')
        atomic(ROOT / 'bin' / filename, source.read_bytes(), gid, 0o755 if filename == 'katzrinctl' else 0o640)


def update_release(folder, data, settings):
    gid = grp.getgrnam(ACCOUNT).gr_gid
    release = install_release(folder, data, gid)
    verify_candidate(release, settings.reviewed_origin)
    stage_reader_route(release, data, getattr(settings, 'reader_hostname', None), gid)
    switch(release, anonymous_local=settings.anonymous_local)
    publish_controller(release, gid)


def stage_reader_route(release, data, hostname, gid):
    active = current()
    inherited = active / 'reader-hostname' if active else None
    if hostname is None and inherited and inherited.is_file():
        hostname = inherited.read_text().strip()
    if hostname is None:
        return
    if 'interfaces' not in data:
        raise RuntimeError('The active Reader hostname requires a dual-interface package')
    target = release / 'reader-hostname'
    if active == release and (not target.is_file() or target.read_text().strip() != hostname):
        raise RuntimeError('Use a new release name when changing the Reader hostname')
    config = ROOT / 'config'
    settings = json.loads((config / 'gateway.json').read_text())
    tunnel = json.loads((config / 'cloudflared.json').read_text())
    _, combined = reader_routing(settings, tunnel, hostname)
    pending = release / 'cloudflared-validation.json'
    atomic(pending, json.dumps(combined).encode(), gid)
    try:
        run('/usr/bin/sudo', '-u', ACCOUNT, str(ROOT / 'bin/cloudflared'),
            'tunnel', '--config', str(pending), 'ingress', 'validate')
        atomic(target, (hostname + '\n').encode(), gid)
    finally:
        pending.unlink(missing_ok=True)


def setup(settings, folder, data):
    if not os.access(PYTHON, os.X_OK):
        raise RuntimeError('Python 3.14 must be installed and executable')
    if not check('/usr/bin/codesign', '--verify', '--deep', '--strict', str(OLLAMA)):
        raise RuntimeError('Ollama.app failed signature verification')
    if not check(LAUNCHCTL, 'print', TARGET):
        ensure_free()
    identity = setup_account()
    uid, gid = identity.pw_uid, identity.pw_gid
    if not check('/usr/bin/sudo', '-u', ACCOUNT, '/bin/test', '-x', PYTHON):
        raise RuntimeError('The service account cannot execute Python 3.14')
    mkdir(ROOT, 0o750, gid=gid)
    for name in ('home', 'state', 'logs', 'run'):
        mkdir(ROOT / name, 0o700, uid, gid)
    for name in ('releases', 'config', 'bin', 'diagnostics'):
        mkdir(ROOT / name, 0o750, gid=gid)
    for name in ('launchd-error.log', 'launchd-output.log'):
        path = ROOT / 'diagnostics' / name
        if not path.exists():
            atomic(path, b'', gid, 0o640)
            os.chown(path, uid, gid)
    with lock():
        existing = current()
        release = install_release(folder, data, gid)
        if existing and existing != release:
            raise RuntimeError('Use update to switch from the installed release')
        import_models(settings.models, release / 'site', gid)
        installed_pin(release)
        app = ROOT / 'Ollama.app'
        if not app.exists():
            run('/usr/bin/ditto', str(OLLAMA), str(app))
            run('/usr/sbin/chown', '-Rh', 'root:wheel', str(app))
            run('/bin/chmod', '-R', 'go-w', str(app))
        run('/usr/bin/codesign', '--verify', '--deep', '--strict', str(app))
        if not (ROOT / 'config/govmap-key').exists():
            raw = settings.govmap_key.read_bytes()
            if not 16 <= len(raw.strip()) <= 140 or b'\x00' in raw:
                raise RuntimeError('The GovMap browser key file is invalid')
            atomic(ROOT / 'config/govmap-key', raw, gid)
        if not (ROOT / 'config/gateway.json').exists():
            digest = settings.preview_auth_hash.read_text().strip()
            if not re.fullmatch(r'[a-f0-9]{64}', digest):
                raise RuntimeError('The local preview credential fingerprint is invalid')
            atomic(ROOT / 'config/gateway.json',
                   json.dumps({'authorization_sha256': digest}).encode(), gid)
        verify_candidate(release, settings.reviewed_origin)
        publish_controller(release, gid)
        set_link('current', release)
        site = ROOT / 'current/site' / SUPPORT
        plist = {'Label': LABEL, 'UserName': ACCOUNT, 'GroupName': ACCOUNT,
                 'ProgramArguments': [str(ROOT / 'current/venv/bin/python'), '-B', '-u',
                                      str(site / 'service.py'), str(ROOT)],
                 'RunAtLoad': True, 'KeepAlive': {'SuccessfulExit': False},
                 'ThrottleInterval': 30, 'ExitTimeOut': 45, 'Umask': 0o077,
                 'WorkingDirectory': str(ROOT),
                 'StandardErrorPath': str(ROOT / 'diagnostics/launchd-error.log'),
                 'StandardOutPath': str(ROOT / 'diagnostics/launchd-output.log')}
        atomic(PLIST, plistlib.dumps(plist), mode=0o644)
        run('/usr/bin/plutil', '-lint', str(PLIST))
    print('Installed the loopback-only Katzrin LaunchDaemon. Use start to check readiness.')


def start():
    if check(LAUNCHCTL, 'print', TARGET):
        return
    ensure_free()
    launch('enable', TARGET)
    launch('bootstrap', 'system', str(PLIST))


def stop(disable=True):
    if disable:
        launch('disable', TARGET)
    if check(LAUNCHCTL, 'print', TARGET):
        launch('bootout', TARGET)
    for _ in range(30):
        if not any(map(listener, PORTS)):
            return
        time.sleep(1)
    raise RuntimeError('One or more deployment ports are still open')


def wait_ready(release):
    commit = json.loads((release / 'release.json').read_text())['commit']
    ready = ROOT / 'run/ready.json'
    if not ready.is_file():
        print('Starting. Waiting for the readiness checks.', flush=True)
    end = time.monotonic() + 660
    while time.monotonic() < end:
        try:
            receipt = json.loads(ready.read_text())
            if (receipt.get('ready') and receipt.get('commit') == commit and listener(29070)
                    and receipt.get('manifest_sha256') == filehash(release / 'release.json')):
                print(f'Ready on http://127.0.0.1:29070/ (commit {commit})')
                return
        except (FileNotFoundError, ValueError):
            pass
        time.sleep(2)
    raise RuntimeError('Readiness timed out. See the deployment logs.')


def switch(dest, *, anonymous_local=False, before_commit=None):
    """Commit only after the live supervisor has prepared the exact target."""
    old = current()
    if dest == old:
        wait_ready(dest)
        return
    if anonymous_local and not json.loads((ROOT/'config/gateway.json').read_bytes()).get('anonymous'):
        raise RuntimeError('Access policy changes require separate maintenance')
    address = ROOT/'run/switch.sock'
    if not address.is_socket():
        raise RuntimeError('Stable supervisor required. No stop/start fallback.')
    request_switch(dest, installed_pin(dest), before_commit=before_commit)


def installed_pin(dest):
    folder, data = source_package(dest)
    if (folder != dest or dest.parent != ROOT/'releases' or dest.name != data['release']
            or not data.get('reader_only') or str(SUPPORT/'handoff.py') not in data['files']):
        raise RuntimeError('Expected a handoff-capable installed Reader')
    site = folder/'site'
    seen = set()
    for path in site.rglob('*'):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise RuntimeError('Unexpected object in installed site')
        if path.is_file():
            seen.add(str(path.relative_to(site)))
    if seen != set(data['files']):
        raise RuntimeError('Installed inventory differs from manifest')
    pin = filehash(dest/'release.json')
    independent_check('installed', dest.name, pin)
    return pin


def request_switch(dest, pin, *, before_commit=None):
    old = current()
    address = ROOT/'run/switch.sock'
    prior = current('previous')
    with socket.socket(socket.AF_UNIX) as control:
        control.settimeout(1100)
        control.connect(str(address))
        control.sendall(f'{dest.name} {pin}\n'.encode())
        with control.makefile('rb') as replies:
            if replies.readline(40) != b'prepared\n':
                raise RuntimeError('Readiness rejected')
            if current() != old or filehash(dest/'release.json') != pin:
                raise RuntimeError('Release changed during preparation')
            # A failed worker must never spend a one-time transition.
            # A failed guard must leave both release links untouched.
            if before_commit is not None:
                before_commit()
            # The durable commit point is the current link. A disconnect after
            # this rename also authorizes the supervisor to finish the handoff.
            try:
                set_link('previous', old)
                set_link('current', dest)
                control.sendall(b'C')
                if replies.readline(40) == b'active\n':
                    return
            except (OSError, KeyboardInterrupt):
                if current() != dest:
                    if prior:
                        set_link('previous', prior)
                    else:
                        (ROOT/'previous').unlink(missing_ok=True)
                    raise
                control.close()
    ready = json.loads((ROOT/'run/ready.json').read_bytes())
    if ready.get('manifest_sha256') != pin:
        set_link('current', old)
        if prior:
            set_link('previous', prior)
        else:
            (ROOT/'previous').unlink(missing_ok=True)
        raise RuntimeError('Activation rejected')


def configure_tunnel(args):
    if check(LAUNCHCTL, 'print', TARGET):
        raise RuntimeError('Stop Katzrin before configuring the named tunnel')
    hostname, team, audience = args.hostname, args.team, args.audience
    if args.public:
        if team is not None or audience is not None:
            raise RuntimeError('Select public access or provide Access settings')
    elif (not re.fullmatch(r'[a-z0-9-]+', team or '') or
          not re.fullmatch(r'[a-f0-9]{64}', audience or '')):
        raise RuntimeError('Invited access requires the Access team and audience')
    creds = json.loads(args.credentials.read_text())
    tunnel_id = creds.get('TunnelID', '')
    if (not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)+', hostname) or
            not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', tunnel_id) or
            not isinstance(creds.get('TunnelSecret'), str)):
        raise RuntimeError('Provide a hostname and valid named-tunnel credentials')
    gid = grp.getgrnam(ACCOUNT).gr_gid
    config = ROOT / 'config'
    gateway = json.loads((config / 'gateway.json').read_text())
    if not args.public and not re.fullmatch(r'[a-f0-9]{64}', gateway.get('authorization_sha256', '')):
        raise RuntimeError('Invited access requires a local preview credential fingerprint')
    route = {'hostname': hostname, 'service': 'http://127.0.0.1:29070'}
    if not args.public:
        route['originRequest'] = {'access': {'required': True, 'teamName': team, 'audTag': [audience]}}
    credential_path = config / 'cloudflared-credentials.json'
    executable = ROOT / 'bin/cloudflared'
    atomic(executable, args.cloudflared.read_bytes(), mode=0o755)
    atomic(credential_path, json.dumps(creds).encode(), gid)
    data = {
        'tunnel': tunnel_id, 'credentials-file': str(credential_path),
        'metrics': '127.0.0.1:29072',
        'ingress': [route, {'service': 'http_status:404'}],
    }
    target = config / 'cloudflared.json'
    pending = config / 'cloudflared.pending.json'
    atomic(pending, json.dumps(data).encode(), gid)
    try:
        if not check('/usr/bin/sudo', '-u', ACCOUNT, str(executable), 'tunnel',
                     '--config', str(pending), 'ingress', 'validate'):
            raise RuntimeError('cloudflared rejected the restricted ingress configuration')
        pending.replace(target)
        gateway.update(hostname=hostname, anonymous=args.public)
        atomic(config / 'gateway.json', json.dumps(gateway).encode(), gid)
    finally:
        pending.unlink(missing_ok=True)
    mode = 'public without sign-in' if args.public else 'invited access'
    print(f'Named tunnel configuration saved for {mode}. Apply DNS separately.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    install = commands.add_parser('setup')
    install.add_argument('package', type=Path)
    install.add_argument('--models', type=Path, required=True)
    install.add_argument('--govmap-key', type=Path, required=True)
    install.add_argument('--preview-auth-hash', type=Path, required=True)
    install.add_argument('--reviewed-origin', default='http://127.0.0.1:8769')
    update = commands.add_parser('update')
    update.add_argument('package', type=Path)
    update.add_argument('--reviewed-origin', default='http://127.0.0.1:8769')
    update.add_argument('--reader-hostname', help='approved Reader subdomain on the existing named tunnel')
    update.add_argument('--anonymous-local', action='store_true',
                        help='allow local visitors without sign-in, with no tunnel configured')
    commands.add_parser('verify-package').add_argument('package', type=Path)
    tunnel = commands.add_parser('configure-tunnel')
    tunnel.add_argument('--hostname', required=True)
    tunnel.add_argument('--public', action='store_true', help='allow visitors without sign-in')
    tunnel.add_argument('--team')
    tunnel.add_argument('--audience')
    tunnel.add_argument('--credentials', type=Path, required=True)
    tunnel.add_argument('--cloudflared', type=Path, required=True)
    for command in ('start', 'stop', 'status', 'logs', 'rollback'):
        commands.add_parser(command)
    args = parser.parse_args()
    if args.command == 'verify-package':
        _, data = source_package(args.package)
        print(f'Fingerprints verified for {data["release"]} {data["commit"]}')
        return
    if args.command == 'status' and not ROOT.exists():
        print('Katzrin is not installed.')
        return
    if os.geteuid() != 0:
        parser.exit(1, 'Run this command with sudo from your Mac Terminal.\n')
    if args.command == 'update' and not (ROOT/'run/switch.sock').is_socket():
        raise RuntimeError('Migrate to the stable supervisor before updating')
    if args.command in ('setup', 'update'):
        folder, data = source_package(args.package)
        # Block before setup can touch the service account or launchd.
        if args.command == 'setup':
            approved_bytes(folder, data)
            setup(args, folder, data)
            return
    if not PLIST.is_file():
        parser.exit(1, 'Katzrin setup is required.\n')
    with lock():
        if args.command == 'status':
            for name in ('current', 'previous'):
                release = current(name)
                if release:
                    meta = json.loads((release / 'release.json').read_text())
                    print(f'{name}: {meta["release"]} {meta["commit"]}')
            loaded = check(LAUNCHCTL, 'print', TARGET)
            ready = loaded and (ROOT / 'run/ready.json').is_file() and listener(29070)
            print('Ready' if ready else 'Starting or failed' if loaded else 'Stopped')
            print('Listening:', ', '.join(str(p) for p in PORTS if listener(p)) or 'none')
        elif args.command == 'logs':
            for path in sorted((ROOT / 'logs').glob('*.log')) + sorted((ROOT / 'diagnostics').glob('*.log')):
                print(f'\n{path}', flush=True)
                # Files are owned by the service UID. Never follow a symlink as root.
                if path.is_file() and not path.is_symlink():
                    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as f:
                        f.seek(max(0, path.stat().st_size - 4096))
                        print(f.read(4096).decode(errors='replace'))
        elif args.command == 'start':
            start()
            wait_ready(current())
        elif args.command == 'stop':
            stop()
            print('Stopped. Deployment listeners closed.')
        elif args.command == 'configure-tunnel':
            configure_tunnel(args)
        elif args.command == 'update':
            update_release(folder, data, args)
        else:
            dest = current('previous')
            if dest is None:
                raise RuntimeError('No previous Ready release is available')
            switch(dest)


def web_sources(site, manifest):
    """Additional immutable text copies. Keep the signed base catalogue separate."""
    name = 'resident/official-web.json'
    index = site / name
    files = manifest['files']
    if name not in files:
        if index.exists() or any(k.startswith('resident/web-copies/') for k in files):
            raise ValueError('Unexpected web release content')
        return {}
    if not {'resident/research.sqlite3','resident/reviewed-search.sqlite3'} <= files.keys():
        raise ValueError('The web release requires both reviewed indexes')
    if index.is_symlink() or filehash(index) != files[name]:
        raise ValueError('Changed web release')
    web = json.loads(index.read_bytes())
    sources = {}
    paths = set()
    for page in web['pages']:
        doc, sha = page['doc'], page['sha']
        if (not re.fullmatch('[0-9a-f]{64}',sha) or doc != 'doc-'+sha[:20]
                or doc in sources or doc in manifest['citations'] or page['city']!=web['city']
                or not re.fullmatch('[0-9a-f]{64}',page['receipt'])
                or not re.fullmatch('[0-9a-f]{64}',page['original_sha'])):
            raise ValueError('Unbound web source')
        path = 'resident/web-copies/'+sha+'.txt'
        original = site / path
        if (files.get(path)!=sha or original.is_symlink() or filehash(original)!=sha
                or not page['blocks'] or not all(t in original.read_text() for t in page['blocks'])):
            raise ValueError('Incomplete web source')
        sources[doc] = sha
        paths.add(path)
    if paths!={k for k in files if k.startswith('resident/web-copies/')}:
        raise ValueError('Unexpected web copies')
    return sources


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
