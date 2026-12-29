"""Independent root-controlled Reader QA, deployment authorization and installed proof."""
import argparse
import base64
import fcntl
import hashlib
import http.client
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import time

ROOT = Path('/Library/Application Support/Katzrin')
TRUST = ROOT.with_name('KatzrinQA')
HOSTS = ('municipalityguide.org', 'new.municipalityguide.org')
TRUST_UID = 0
OWNER = 'Mac administrator'
SERVICE = '_katzrin'
MODELS = {
    'qwen3-vl:8b-instruct-q4_K_M': '0533d74300e4f9bc367d675d4e64ffd073d50ff16a2b4096cc2e8a1cf8c96319',
    'bge-m3:latest': '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab',
}
HEX = r'[0-9a-f]{64}'
OPENSSL = '/usr/bin/openssl'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def unique(items):
    result = dict(items)
    require(len(result) == len(items), 'Duplicate JSON member')
    return result


def load(raw):
    return json.loads(raw, object_pairs_hook=unique)


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and path.resolve(strict=True) == path,
            'Unexpected file type or link: ' + path.name)
    return info


def read(path, limit=16_000_000):
    info = regular(path)
    require(info.st_size <= limit, 'Oversized file')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        raw = stream.read(limit+1)
        require(os.path.samestat(info, os.fstat(stream.fileno())) and len(raw) == info.st_size,
                'File changed during inspection')
    return raw


def inventory(folder):
    """Enumerate the disk itself, including unlisted files. Propagate traversal failures."""
    require(folder.resolve(strict=True) == folder and folder.is_dir(), 'Invalid inventory root')
    result = {}
    def walk(directory):
        for item in directory.iterdir():
            require(not item.is_symlink(), 'Link in inventory')
            if item.is_dir():
                walk(item)
                continue
            info = regular(item)
            checksum = hashlib.sha256()
            with item.open('rb') as source:
                for chunk in iter(lambda: source.read(1024*1024), b''):
                    checksum.update(chunk)
            after = item.stat()
            require(os.path.samestat(info, after) and info.st_ctime_ns == after.st_ctime_ns,
                    'File changed during hashing')
            result[item.relative_to(folder).as_posix()] = checksum.hexdigest()
    walk(folder)
    return result


def model_inventory(store):
    markers = store/'manifests'
    expected = {'registry.ollama.ai/library/'+tag.replace(':','/'):sha for tag,sha in MODELS.items()}
    require(inventory(markers) == expected, 'Unexpected installed model manifests')
    blobs = {}
    for name, sha in expected.items():
        raw = read(markers/name)
        require(digest(raw) == sha, 'Changed model manifest')
        manifest = load(raw)
        for part in [manifest['config'], *manifest['layers']]:
            require(re.fullmatch('sha256:'+HEX, part['digest']), 'Invalid model reference')
            blob = part['digest'].replace(':','-')
            require((store/'blobs'/blob).stat().st_size == part['size'], 'Wrong model size')
            blobs[blob] = part['digest'][7:]
    # Ollama can also retain a byte-for-byte copy of a pinned tag in blobs.
    # Accept only the content-addressed copy. Never ignore unknown files.
    observed = inventory(store/'blobs')
    for sha in MODELS.values():
        if 'sha256-'+sha in observed:
            blobs['sha256-'+sha] = sha
    require(observed == blobs, 'Installed model blobs differ')
    return dict(MODELS)


def projected_manifest(raw):
    """Derive the only permitted byte change without writing an approval."""
    data = load(raw)
    require(data['resident_scope_approved'] is False, 'Expected a pending manifest')
    proposed, count = re.subn(rb'("resident_scope_approved"\s*:\s*)false', rb'\g<1>true', raw)
    require(count == 1 and load(proposed) == dict(data, resident_scope_approved=True),
            'Ambiguous approval metadata')
    return proposed


def check_package(folder, *, proposal=False):
    raw = read(folder/'release.json')
    data = load(raw)
    require(re.fullmatch('[a-z0-9][a-z0-9-]{0,39}', data['release']) and
            re.fullmatch('[a-f0-9]{40}', data['commit']) and re.fullmatch(HEX, data['snapshot']),
            'Invalid release identity')
    require(data.get('preview_only', False) is False and 'development_overlay' not in data and
            data.get('reader_only') is True, 'Requires a non-preview Reader package')
    require(type(data['resident_scope_approved']) is bool, 'Invalid approval flag')
    if proposal and not data['resident_scope_approved']:
        raw = projected_manifest(raw)
        data = load(raw)
    require(data['resident_scope_approved'] is True, 'Unapproved scope')
    observed = inventory(folder/'site')
    require(observed == data['files'], 'Installed inventory differs from manifest')
    required = {'resident/'+name for name in ('presentation.json','timeline.json','corpus.sqlite3',
                                               'official-sources.zip','source-text-cache.zip')}
    require(required <= observed.keys(), 'Missing resident databases or sources')
    # Reconstruct the edition independently of the installer.
    lookups = {'development/municipal_website/data/'+n+'.json' for n in
               ('municipal-directory','municipal-services','municipal-tenders','construction-pages','reviewed-pdfs')}
    resident = {k:v for k,v in observed.items() if k in lookups or
                (k.startswith('resident/') and k != 'resident/dashboard.html') or
                (k.startswith('development/municipal_intelligence_refresh/resident_geography/')
                 and Path(k).suffix in ('.json','.geojson'))}
    require(digest(canonical(resident)) == data['snapshot'], 'Incorrect resident snapshot')
    return raw, data, digest(canonical(observed))


def trusted(filename, private=False):
    path = TRUST/filename
    info = regular(path)
    for item in (TRUST.stat(), info):
        require(item.st_uid == TRUST_UID and not item.st_mode & 0o022, 'Untrusted QA ownership or permissions')
    if private:
        require(not info.st_mode & 0o077, 'Inspector private key must be root-only')
    return path


def sign(key, payload):
    with tempfile.TemporaryDirectory() as temp:
        message = Path(temp)/'payload'
        message.write_bytes(payload)
        return subprocess.check_output([OPENSSL,'dgst','-sha256','-sign',str(key),str(message)],timeout=120)


def verify(public, payload, signature):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)/'signature'
        path.write_bytes(signature)
        result = subprocess.run([OPENSSL,'dgst','-sha256','-verify',str(public),'-signature',str(path)],
                                input=payload, capture_output=True, timeout=10)
    require(result.returncode == 0, 'Signature does not match the trusted key and exact release')


# Independent QA closes the pre-install checks only. Administrator authorization,
# staged readiness and post-install attestation remain separate.
QA_POLICY = 'reader-automated-v2'
REQUIRED_QA = frozenset(('release_qa', 'automated_accessibility', 'mobile_webkit',
                         'mobile_chromium', 'oauth_integration', 'recovery', 'rollback'))


def acceptance(pending, record):
    data, qa = load(pending), load(record)
    require(data.get('reader_only') is True and data.get('preview_only', False) is False
            and 'development_overlay' not in data, 'Invalid QA package')
    require(qa['manifest_sha256'] == digest(pending) and qa['commit'] == data['commit'],
            'QA belongs to another release')
    require(qa['application'] == 'GO' and qa['production_authorized'] is False,
            'Missing independent application acceptance')
    evidence = qa['historical_evidence_sha256']
    require(isinstance(evidence, dict) and evidence and all(
        path and re.fullmatch(HEX, sha) for path, sha in evidence.items()), 'Missing QA evidence')
    return digest(projected_manifest(pending))


def qa_record(pin, fetch):
    require(re.fullmatch(HEX, pin), 'Invalid manifest hash')
    # Never follow paths from a build or a QA report as root. Use only the
    # independently provisioned copies, including the exact pending bytes.
    pending = fetch(pin+'.pending.json')
    record = fetch(pin+'.acceptance.json')
    require(acceptance(pending, record) == pin, 'Changes beyond approval metadata')
    checks = load(fetch(pin+'.checks.json'))
    require(set(checks) == {'manifest_sha256','acceptance_sha256','decision','status','errors',
                            'policy','pair','qualification_sha256'},
            'Unexpected or incomplete pre-install QA summary')
    require(checks['manifest_sha256'] == digest(pending) and
            checks['acceptance_sha256'] == digest(record), 'Wrong QA results or acceptance')
    require(checks['policy'] == QA_POLICY and re.fullmatch(HEX, checks['qualification_sha256']),
            'Wrong qualification policy or missing evidence digest')
    pair = checks['pair']
    require(isinstance(pair, dict) and set(pair) == {'candidate','rollback'} and
            all(re.fullmatch(HEX, value) for value in pair.values()) and
            len(set(pair.values())) == 2 and pin in pair.values(), 'Invalid release pair')
    status = checks['status']
    require(checks['decision'] == 'GO' and checks['errors'] == [] and isinstance(status, dict)
            and REQUIRED_QA == status.keys() and all(v == 'PASS' for v in status.values()),
            'Mandatory pre-install QA failed or incomplete')
    return pair, checks['qualification_sha256']


def check_pair(pin, fetch):
    # Both roles must be qualified together. Do not recursively trust a
    # release's own account of its partner or mix two different rehearsals.
    pair, proof = qa_record(pin, fetch)
    other = next(value for value in pair.values() if value != pin)
    require(qa_record(other, fetch) == (pair, proof), 'Unmatched rollback qualification')
    return pair


def evidence(pin, name):
    # A later candidate can reuse a prior release as its rollback. In that
    # case its new partner evidence is kept alongside the original records.
    require(re.fullmatch(HEX, pin), 'Invalid manifest hash')
    scoped = pin+'-'+name
    return read(trusted(scoped if os.path.lexists(TRUST/scoped) else name))


def mandatory_qa(pin):
    return check_pair(pin, lambda name: evidence(pin, name))


def authorization(pin):
    # Bind the admin decision to all six immutable records, including the
    # qualification digest, role order and both pre-publication manifests.
    pair = mandatory_qa(pin)
    records = {name: digest(evidence(pin, name)) for p in pair.values()
               for name in (p+'.pending.json', p+'.acceptance.json', p+'.checks.json')}
    raw = canonical(dict(pair=pair, records=records, models=MODELS, hosts=HOSTS, policy=QA_POLICY))
    return pair, 'deployment-'+pair['candidate']+'.json', raw


def authorize(pins, qualification):
    require(os.geteuid() == TRUST_UID, 'Administrator deployment required')
    pair, name, raw = authorization(pins['candidate'])
    require(pair == pins, 'Wrong deployment pair or order')
    checks = load(read(trusted(pair['candidate']+'.checks.json')))
    require(checks['qualification_sha256'] == qualification, 'Wrong qualification')
    if not os.path.lexists(TRUST/name):
        with (TRUST/name).open('xb') as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
    permit(pair['candidate'])


def permit(pin):
    pair, name, raw = authorization(pin)
    require(read(trusted(name, private=True)) == raw, 'Deployment authorization differs')
    return pair


def review(folder):
    raw, data, inventory_pin = check_package(folder, proposal=True)
    print(json.dumps(dict(release=data['release'], commit=data['commit'], snapshot=data['snapshot'],
          manifest_sha256=digest(raw), inventory_sha256=inventory_pin, files=len(data['files']),
          hosts=HOSTS, action='proposed resident publication'), indent=2))


def protected_tree(folder):
    # The web account can write its own readiness file, never the installed
    # code, data, model layers, approval or any of their enclosing folders.
    def check(path):
        info = path.lstat()
        require((stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)) and
                info.st_uid == TRUST_UID and not info.st_mode & 0o022,
                'Untrusted installed file or directory: '+path.name)

    def tree(directory):
        check(directory)
        for path in directory.iterdir():
            if stat.S_ISDIR(path.lstat().st_mode):
                tree(path)
            else:
                check(path)

    for path in (ROOT, ROOT/'releases', folder, folder/'release.json', ROOT/'models'):
        check(path)
    for path in (folder/'site',ROOT/'models/manifests',ROOT/'models/blobs'):
        tree(path)


# The last live-only Reader, its archive and startup backport, and the new Reader.
# These are projected manifest pins, not commits or mutable release names.
ARCHIVE_ORIGINAL = '3b56957801dc9dabc160f0a8dbf0141f5d928ecfdf0b7c5614118f3f4ac5ce52'
STOPPED_PAIR = dict(rollback='8575478780ef57dbe024887429eee05bd396981e4533f882081fb7a33765f971',
                    candidate='127f2a79b0380489dbc04f5b8ec1d5e94509c7f4921114a033c158e673971214')
ARCHIVE_STEP = 'archive-transition.json'
ARCHIVE_PAIR = dict(rollback='53ef788e1482ff0cbf827cd05eba13d65f89a97a857476fc374494ad9c4a5a9d',
                    candidate='d14b99a7d72b08f49773ae39ae351a3019d884d644cb3d2647f65ecb8d286fa2')
ARCHIVE_PREPARING = 'archive-preparing.json'
ARCHIVE_RECOVERY = 'archive-recovery.json'


def stopped_transition():
    # This exception follows only the recorded pre-switch stop. The old
    # authority stays consumed and is never used to authorize a new edge.
    path = trusted(ARCHIVE_STEP, private=True)
    with path.open('rb') as stream:
        fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        raw = read(path)
        item = load(raw)
        require(isinstance(item, dict) and type(item.get('pid')) is int and item['pid'] > 0
                and raw == canonical(dict(pid=item['pid'], original=ARCHIVE_ORIGINAL, pair=STOPPED_PAIR)),
                'Wrong prior archive transition')
    return digest(raw)


def archive_step(current, target):
    # Only a child inspector of the enrolled migration may check this edge.
    # The reverse direction is for failure recovery during that step alone.
    if {current, target} != {ARCHIVE_ORIGINAL, ARCHIVE_PAIR['rollback']}:
        return False
    forward = current == ARCHIVE_ORIGINAL
    name = ARCHIVE_PREPARING if forward else ARCHIVE_RECOVERY
    if not os.path.lexists(TRUST/name):
        return False
    require(not os.path.lexists(TRUST/(ARCHIVE_RECOVERY if forward else ARCHIVE_PREPARING)),
            'Conflicting archive recovery state')
    path = trusted(name, private=True)
    record = load(read(path))
    # A crashed installer can leave a record and its PID can be reused.
    # The exclusive lock goes away when the original installer exits.
    with path.open('rb') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise ValueError('Inactive archive transition')
    require(record == dict(pid=os.getppid(), original=ARCHIVE_ORIGINAL, pair=ARCHIVE_PAIR,
                           stopped=stopped_transition()),
            'Archive transition is not active for this installer')
    require(permit(ARCHIVE_ORIGINAL)['candidate'] == ARCHIVE_ORIGINAL
            and permit(ARCHIVE_PAIR['rollback']) == ARCHIVE_PAIR
            and permit(ARCHIVE_PAIR['candidate']) == ARCHIVE_PAIR, 'Archive transition authority differs')
    return True


# The live Reader predates the verified GovMap startup fixes. Permit only
# this reviewed upgrade of its rollback, never a general partner override.
MAP_ORIGINAL = '53ef788e1482ff0cbf827cd05eba13d65f89a97a857476fc374494ad9c4a5a9d'
MAP_PAIR = dict(rollback='4e42dbc49b438cb0e3960569e6e76f76664e140900e01b75121ddee27fbadf49',
                candidate='3b39e6d579943a28f2fd96d2fc60c33f290e78b29872b89028666c0c2db8c9f8')
MAP_REFRESH = 'map-refresh.json'
MAP_SPENT = 'map-refresh-spent.json'


def check_map_refresh(original, pair):
    require(original == MAP_ORIGINAL and pair == MAP_PAIR, 'Wrong map refresh packages')
    permit(original)
    require(mandatory_qa(pair['candidate']) == mandatory_qa(pair['rollback']) == pair,
            'Different map refresh pair')


def map_refresh_step(current, target):
    # Only direct children of the active, locked administrator operation
    # can inspect this edge. Reverse is for restoration before promotion.
    if {current, target} != {MAP_ORIGINAL, MAP_PAIR['rollback']}:
        return False
    name, other = (MAP_REFRESH, MAP_SPENT) if current == MAP_ORIGINAL else (MAP_SPENT, MAP_REFRESH)
    if not os.path.lexists(TRUST/name):
        return False
    require(not os.path.lexists(TRUST/other), 'Conflicting map refresh records')
    path = trusted(name, private=True)
    with path.open('rb') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise ValueError('Inactive map refresh')
        record = load(read(path))
        require(record == dict(pid=os.getppid(), original=MAP_ORIGINAL, pair=MAP_PAIR),
                'Outside active map refresh')
        permit(MAP_ORIGINAL)
        require(permit(MAP_PAIR['candidate']) == permit(MAP_PAIR['rollback']) == MAP_PAIR,
                'Unauthorized map refresh')
    return True


def installed(name, pin):
    require(re.fullmatch('[a-z0-9][a-z0-9-]{0,39}', name), 'Invalid installed name')
    folder = ROOT/'releases'/name
    protected_tree(folder)
    authority = pin
    pair = permit(pin)
    # A stable switch makes current the next rollback. An otherwise valid
    # destination tested against a different partner cannot replace it.
    if (ROOT/'run/switch.sock').is_socket():
        active = (ROOT/'current').resolve(strict=True)
        require(active.parent == ROOT/'releases', 'Invalid active release')
        current = digest(read(active/'release.json'))
        if (current not in pair.values() and not archive_step(current, pin)
                and not map_refresh_step(current, pin)):
            # Rolling back to a release that was previously a candidate.
            require((TRUST/(current+'.checks.json')).is_file(),
                    'Running release is outside the qualified switch pair')
            pair = permit(current)
            require(pair == dict(candidate=current, rollback=pin),
                    'Running release is outside the qualified switch pair')
            authority = current
    raw, data, files = check_package(folder)
    require(data['release'] == name and digest(raw) == pin, 'Installed release differs from approval')
    models = model_inventory(ROOT/'models')
    require(read(folder/'release.json') == raw, 'Manifest changed during inspection')
    return dict(commit=data['commit'], snapshot=data['snapshot'], models=models, manifest_sha256=pin,
                inventory_sha256=files, authorization_sha256=digest(authorization(authority)[2])), data


def observe(host, identity, data):
    unified = data.get('unified_reader') is True
    home = '/_account/reader/' if unified else '/progress-timeline/'
    routes = [(home, None), ('/api/presentation','presentation.json'),
              ('/progress-timeline/reviewed.json','timeline.json')]
    if unified:
        routes.append(('/api/resident-content','content.json'))
    for route, filename in routes:
        connection = HTTPSConnection(host, timeout=15)
        try:
            connection.request('GET', route, headers={'Cache-Control':'no-cache','Accept-Encoding':'identity'})
            with connection.getresponse() as response:
                edition = response.getheader('X-Municipal-Edition')
                require(response.status == 200 and edition == identity['snapshot'] and
                        response.getheader('X-Reader-Release') == identity['manifest_sha256'],
                        'Wrong serving identity on '+host+route)
                if filename:
                    checksum = hashlib.sha256()
                    for chunk in iter(lambda: response.read(1024*1024), b''):
                        checksum.update(chunk)
                    require(checksum.hexdigest() == data['files']['resident/'+filename],
                            'Wrong served data on '+host+route)
                else:
                    body = response.read(4_000_000)
                    if unified:
                        require(b'id="near-map"' in body and b'./app.js' in body,
                                'Missing unified Reader home')
                    else:
                        require(b'reader-welcome' in body, 'Missing Reader home')
        finally:
            connection.close()
    return edition


def attest(pin):
    link = ROOT/'current'
    folder = link.resolve(strict=True)
    require(link.is_symlink() and folder.parent == ROOT/'releases', 'Invalid current link')
    identity, data = installed(folder.name, pin)
    path = ROOT/'run/ready.json'
    before = regular(path)
    raw = read(path)
    ready = load(raw)
    require(ready['ready'] is True and ready['verification_only'] is False and ready['reader_only'] is True
            and ready['release'] == folder.name and ready['backend'] == 'Metal'
            and ready['service_uid'] == before.st_uid == pwd.getpwnam(SERVICE).pw_uid
            and ready['release_checks']['awaiting_source_review'] == 0, 'Untrusted service receipt')
    receipt = {k:ready[k] for k in ('commit','snapshot','models','manifest_sha256')}
    require(all(identity[k] == v for k,v in receipt.items()), 'Service differs from installed release')
    hosts = {h:observe(h, identity, data) for h in HOSTS}
    now = int(time.time())
    require(0 <= now-int(before.st_mtime) <= 900, 'Stale or future service receipt')
    require(link.resolve(strict=True) == folder and read(path) == raw and
            os.path.samestat(before, regular(path)) and digest(read(folder/'release.json')) == pin,
            'Installation changed during host checks')
    message = canonical(dict(identity, receipt=receipt, hosts=hosts, scope_approved=True, preview_only=False,
                             ready=True, receipt_time=int(before.st_mtime), issued=now, approver=OWNER))
    public = trusted('inspector.pem')
    signature = sign(trusted('inspector.key', private=True), message)
    verify(public, message, signature)
    return dict(payload=base64.b64encode(message).decode(), signature=base64.b64encode(signature).decode())


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('review','qa'):
        commands.add_parser(action).add_argument('package', type=Path)
    for action in ('permit','installed','attest'):
        sub = commands.add_parser(action)
        if action == 'installed':
            sub.add_argument('release')
        sub.add_argument('pin')
    args = parser.parse_args()
    if args.action == 'review':
        review(args.package.resolve(strict=True))
    elif args.action == 'qa':
        raw, _, _ = check_package(args.package.resolve(strict=True), proposal=True)
        mandatory_qa(digest(raw))
        print('Pre-install QA complete for '+digest(raw)+'. No deployment authorization or installation checked.')
    elif args.action == 'permit':
        permit(args.pin)
    else:
        require(os.geteuid() == 0, 'Run the separately installed inspector as administrator')
        if args.action == 'installed':
            installed(args.release, args.pin)
        else:
            print(json.dumps(attest(args.pin)))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, http.client.HTTPException) as e:
        sys.exit('G1 blocked: '+str(e))
