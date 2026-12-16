"""One-time bridge from the Dec 16 Reader to the existing signed switcher."""
import argparse
import grp
import os
from pathlib import Path
import plistlib
import pwd
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import account_copy
import g1
import manage
from g1 import read, load, require

LEGACY = '181ac41314ce81bfadaedc151aa7bb0162b5a4cecb3382e13c2aa2852e545a23'
ORIGIN = 'http://127.0.0.1:8769'


def configuration(root):
    config = root/'config'
    settings = load(read(config/'gateway.json'))
    tunnel = load(read(config/'cloudflared.json'))
    primary, secondary = g1.HOSTS
    require(settings.get('hostname') == primary and settings.get('anonymous') is True
            and len(tunnel['ingress']) == 2, 'Unexpected public routing')
    manage.reader_routing(settings, tunnel, secondary)
    google = config/'google.json'
    info = g1.regular(google)
    require(info.st_uid == g1.TRUST_UID and not info.st_mode & 0o027, 'Unsafe Google file')
    web = load(read(google))['web']
    callbacks = ['https://'+host+'/_account/google/callback' for host in g1.HOSTS]
    require(web['client_id'].endswith('.apps.googleusercontent.com') and web['client_secret'].strip()
            and sorted(web['redirect_uris']) == sorted(callbacks), 'Google configuration differs')
    job = plistlib.loads(read(manage.PLIST))
    require(job['Label'] == manage.LABEL and job['UserName'] == job['GroupName'] == manage.ACCOUNT
            and job['ProgramArguments'] == [str(root/'current/venv/bin/python'), '-B', '-u',
                str(root/'current/site'/manage.SUPPORT/'service.py'), str(root)], 'Unexpected launch job')


def ready(release, stable):
    root = manage.ROOT
    path = root/'run/ready.json'
    data = load(read(release/'release.json'))
    receipt = load(read(path))
    require(manage.current() == release and manage.listener(29070)
            and receipt['service_uid'] == path.stat().st_uid == pwd.getpwnam(manage.ACCOUNT).pw_uid
            and all(receipt[k] is True for k in ('ready','reader_only','email_accounts','google_accounts'))
            and receipt['verification_only'] is False and receipt['backend'] == 'Metal'
            and receipt['models'] == g1.MODELS and receipt['commit'] == data['commit']
            and receipt['snapshot'] == data['snapshot'], 'Wrong active receipt')
    if stable:
        # The supervisor publishes its initial receipt immediately before binding.
        for _ in range(50):
            if (root/'run/switch.sock').is_socket():
                break
            time.sleep(.1)
        require((root/'run/switch.sock').is_socket() and receipt['release'] == release.name and
                receipt['manifest_sha256'] == manage.filehash(release/'release.json'),
                'Missing switcher or incorrect active release')
        for host in g1.HOSTS:
            g1.observe(host, receipt, data)


def inspect_legacy():
    root = manage.ROOT
    old = manage.current()
    require(old and old.parent == root/'releases' and manage.check(manage.LAUNCHCTL,'print',manage.TARGET)
            and not os.path.lexists(root/'run/switch.sock'), 'Expected the running legacy service')
    raw = read(old/'release.json')
    require(g1.digest(raw) == LEGACY and load(raw)['release'] == old.name, 'Unexpected legacy release')
    files = load(raw)['files']
    require(g1.inventory(old/'site') == files and
            read(old/'reader-hostname').decode().strip() == g1.HOSTS[1], 'Legacy inventory or host differs')
    for name in ('manage.py','katzrinctl'):
        require(g1.digest(read(root/'bin'/name)) == files[str(manage.SUPPORT/name)],
                'Installed controller differs from the recovery copy')
    configuration(root)
    g1.model_inventory(root/'models')
    ready(old, False)
    return old


def snapshot(directory, name):
    target = directory/(name+'.sqlite3')
    source = manage.ROOT/'state/accounts/accounts.sqlite3'
    require(g1.regular(source).st_uid == pwd.getpwnam(manage.ACCOUNT).pw_uid,
            'Unexpected account file owner')
    checksum = account_copy.checked_copy(source, target)
    require(manage.filehash(target) == checksum, 'Backup verification failed')
    (directory/(name+'.sha256')).write_text(checksum+'\n')


def stage(candidate, rollback, gid):
    # Check BOTH signatures and their exact roles before installing either.
    sources = {}
    pins = {}
    for role, path in (('rollback', rollback), ('candidate', candidate)):
        folder, data = manage.source_package(path)
        raw, _ = manage.approved_bytes(folder, data)
        pins[role] = g1.digest(raw)
        sources[role] = folder, data
    require(g1.mandatory_qa(pins['candidate']) == pins, 'Wrong signed pair or order')
    for name in ('manage.py', 'katzrinctl'):
        key = str(manage.SUPPORT/name)
        require(sources['rollback'][1]['files'][key] == sources['candidate'][1]['files'][key],
                'This bridge requires one shared controller')
    result = {}
    for role, (folder, data) in sources.items():
        dest = manage.install_release(folder, data, gid)
        manage.stage_reader_route(dest, data, g1.HOSTS[1], gid)
        require(manage.installed_pin(dest) == pins[role], 'Wrong staged package')
        manage.verify_candidate(dest, ORIGIN)
        result[role] = dest
    return result['rollback'], result['candidate']


def wait_legacy(old):
    end = time.monotonic()+660
    while time.monotonic() < end:
        try:
            ready(old, False)
            return
        except (FileNotFoundError, KeyError, ValueError):
            time.sleep(2)
    raise RuntimeError('Legacy recovery did not reach Ready')


def transition(old, baseline, candidate, gid, backup):
    # Previous stays untouched until the standard stable switch commits.
    require(manage.current() == old, 'Legacy release changed')
    try:
        manage.stop(disable=False)
        snapshot(backup, 'drained')
        manage.set_link('current', baseline)
        manage.publish_controller(baseline, gid)
        manage.start()
        manage.wait_ready(baseline)
        ready(baseline, True)
    except BaseException:
        if manage.current() == baseline:
            manage.stop(disable=False)
            manage.set_link('current', old)
            manage.publish_controller(old, gid)
        require(manage.current() == old, 'Ambiguous migration state. Inspect before recovery')
        manage.start()
        wait_legacy(old)
        raise
    # Once stable, never fall back to stop/start or overwrite live accounts.
    try:
        manage.switch(candidate)
        ready(candidate, True)
        require(manage.current('previous') == baseline, 'Missing rollback link')
    except BaseException:
        if manage.current() == candidate:
            manage.switch(baseline)
        ready(baseline, True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('inspect')
    run = actions.add_parser('migrate')
    run.add_argument('candidate', type=Path)
    run.add_argument('rollback', type=Path)
    args = parser.parse_args()
    require(os.geteuid() == 0 and HERE == g1.TRUST, 'Use only the enrolled administrator copy')
    for name in ('migrate.py','manage.py','g1.py','account_copy.py'):
        g1.trusted(name)
    if args.action == 'inspect':
        inspect_legacy()
        print('Legacy identity, models, routing, Google configuration and receipt checked')
        return
    gid = grp.getgrnam(manage.ACCOUNT).gr_gid
    with manage.lock():
        old = inspect_legacy()
        backup = Path(tempfile.mkdtemp(prefix='recovery-', dir=g1.TRUST))
        print('Private recovery directory:', backup, flush=True)
        (backup/'launch.plist').write_bytes(read(manage.PLIST))
        (backup/'links.json').write_bytes(g1.canonical(
            {k:str(manage.current(k)) for k in ('current','previous')}))
        for name in ('manage.py','katzrinctl'):
            (backup/name).write_bytes(read(manage.ROOT/'bin'/name))
        snapshot(backup, 'online')
        baseline, candidate = stage(args.candidate, args.rollback, gid)
        require(inspect_legacy() == old, 'Legacy changed while staging')
        transition(old, baseline, candidate, gid, backup)
        print('Both routes verified. Collect independent installed proof immediately.')


if __name__ == '__main__':
    os.umask(0o077)
    main()
