"""Deploy an explicitly authorized qualified pair through the existing switcher."""
import argparse
import fcntl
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
ARCHIVE_ORIGIN = 'http://127.0.0.1:28768'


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


def prepare(candidate, rollback):
    # The source directories stay pending. Only the approved metadata projected
    # by G1 can enter the installed copy. Check both inventories before authority.
    sources = {}
    pins = {}
    for role, path in (('rollback', rollback), ('candidate', candidate)):
        pending = read(path/'release.json')
        raw, data, _ = g1.check_package(path, proposal=True)
        pin = g1.digest(raw)
        require(raw == g1.projected_manifest(pending) and
                pending == read(g1.trusted(pin+'.pending.json')), 'Wrong pending package')
        folder, parsed = manage.source_package(path, manifest=raw)
        require(parsed == data and data['google_accounts'] is True and data['email_accounts'] is True,
                'Wrong package or account settings')
        pins[role] = pin
        sources[role] = folder, data, raw
    require(g1.mandatory_qa(pins['candidate']) == pins, 'Wrong deployment pair or order')
    return sources, pins


def stage(source, gid, origin=None):
    folder, data, raw = source
    dest = manage.install_release(folder, data, gid, manifest=raw)
    manage.stage_reader_route(dest, data, g1.HOSTS[1], gid)
    require(manage.installed_pin(dest) == g1.digest(raw), 'Wrong staged package')
    manage.verify_candidate(dest, origin or ORIGIN)
    return dest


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
            manage.publish_controller(old, gid, legacy=True)
        require(manage.current() == old, 'Ambiguous migration state. Inspect before recovery')
        manage.start()
        wait_legacy(old)
        raise
    promote(baseline, candidate)


def promote(baseline, candidate, *, before_commit=None):
    # Once stable, never fall back to stop/start or overwrite live accounts.
    try:
        if before_commit is None:
            manage.switch(candidate)
        else:
            manage.switch(candidate, before_commit=before_commit)
        ready(candidate, True)
        require(manage.current('previous') == baseline, 'Missing rollback link')
    except BaseException:
        if manage.current() == candidate:
            manage.switch(baseline)
        ready(baseline, True)
        raise


# Protected evidence saved by the stopped installation. Never take the
# recovery identity or the previous link from the caller or a pending package.
STOP_BACKUP = 'recovery-4urzbtt8'
STOP_PROGRESS = 'progress-release-e0229a5-taILZc'
STOP_DIGEST = '00426f90a4a609c2a8c5c6d1bd32fc58b037ef9db380cf6f9a251e1e5b11f8de'


def check_original_links():
    links = load(read(g1.trusted(STOP_BACKUP+'/links.json', private=True)))
    for name in ('current', 'previous'):
        target = manage.current(name)
        require(links[name] == str(target) and
                (target is not None or not os.path.lexists(manage.ROOT/name)),
                'Release links differ from the stopped deployment')


def check_stopped_installation():
    stopped = g1.stopped_transition()
    require(g1.digest(read(g1.trusted(STOP_PROGRESS))) == STOP_DIGEST,
            'Wrong archive stop evidence')
    folder = g1.TRUST/STOP_BACKUP
    require(folder.is_dir() and folder.resolve(strict=True) == folder and
            folder.stat().st_uid == g1.TRUST_UID and not folder.stat().st_mode & 0o077,
            'Unsafe prior backup')
    check_original_links()
    db = g1.trusted(STOP_BACKUP+'/online.sqlite3', private=True)
    checksum = read(g1.trusted(STOP_BACKUP+'/online.sha256', private=True))
    require(checksum == (manage.filehash(db)+'\n').encode(), 'Prior backup changed')
    require(g1.permit(g1.STOPPED_PAIR['candidate']) == g1.STOPPED_PAIR,
            'Previous authorization differs')
    releases = manage.ROOT/'releases'
    for role, pin in g1.STOPPED_PAIR.items():
        raw = g1.projected_manifest(read(g1.trusted(pin+'.pending.json')))
        require(g1.digest(raw) == pin, 'Previous package differs')
        path = releases / load(raw)['release']
        if role == 'candidate':
            require(not os.path.lexists(path), 'Previous candidate was installed')
        else:
            require(path.parent == releases and path.resolve(strict=True) == path and
                    g1.check_package(path)[0] == raw, 'Previous staged rollback differs')
    return stopped


def check_baseline(old, pins, bridge):
    active = manage.installed_pin(old)
    stopped = None
    if bridge:
        require(active == g1.ARCHIVE_ORIGINAL and pins == g1.ARCHIVE_PAIR,
                'Wrong archive transition packages')
        require(not os.path.lexists(g1.TRUST/g1.ARCHIVE_RECOVERY), 'Archive recovery already consumed')
        require(not os.path.lexists(g1.TRUST/g1.ARCHIVE_PREPARING), 'Inspect interrupted archive preparation')
        stopped = check_stopped_installation()
    else:
        require(active == pins['rollback'], 'Wrong live rollback partner')
    ready(old, True)
    return stopped


def activate_archive_baseline(old, sources, pins, gid, backup):
    # Called under the controller lock after a fresh snapshot and authorization.
    stopped = check_baseline(old, pins, True)
    require(g1.permit(pins['candidate']) == pins, 'Archive transition is not authorized')
    path = g1.TRUST/g1.ARCHIVE_PREPARING
    spent = g1.TRUST/g1.ARCHIVE_RECOVERY
    record = g1.canonical(dict(pid=os.getpid(), original=g1.ARCHIVE_ORIGINAL, pair=pins,
                               stopped=stopped))

    def consume():
        # The supervisor has verified the worker and its private routes. It
        # still serves the original. Keep this callback local and short.
        check_original_links()
        require(manage.current() == old and read(path) == record and g1.stopped_transition() == stopped and
                manage.filehash(old/'release.json') == g1.ARCHIVE_ORIGINAL,
                'Archive preparation changed')
        # No overwrite. An interruption between link and unlink fails closed.
        os.link(path, spent)
        path.unlink()
        directory = os.open(g1.TRUST, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    with path.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.write(record)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            baseline = stage(sources['rollback'], gid, ARCHIVE_ORIGIN)
            require(manage.current() == old and manage.installed_pin(old) == g1.ARCHIVE_ORIGINAL,
                    'Running release changed during archive staging')
            promote(old, baseline, before_commit=consume)
        except BaseException:
            # Preserve a rejected preparation only after reconfirming both
            # live routes. Leave an ambiguous interruption blocked for review.
            if not os.path.lexists(spent):
                check_original_links()
                ready(old, True)
                path.rename(backup/g1.ARCHIVE_PREPARING)
            raise
    check_baseline(baseline, pins, False)
    return baseline


def check_refresh_unused():
    require(not os.path.lexists(g1.TRUST/g1.MAP_SPENT), 'Map refresh already consumed')
    require(not os.path.lexists(g1.TRUST/g1.MAP_REFRESH), 'Inspect interrupted map refresh')


def refresh_baseline(old, original, sources, pins, gid, backup):
    check_refresh_unused()
    require(manage.current() == old and manage.installed_pin(old) == original,
            'Running release changed before map refresh')
    g1.check_map_refresh(original, pins)
    require(g1.permit(pins['candidate']) == g1.permit(pins['rollback']) == pins,
            'Unauthorized map refresh')
    path = g1.TRUST/g1.MAP_REFRESH
    spent = g1.TRUST/g1.MAP_SPENT
    record = g1.canonical(dict(pid=os.getpid(), original=original, pair=pins))
    with path.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.write(record)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            baseline = stage(sources['rollback'], gid, ARCHIVE_ORIGIN)

            def guard():
                require(read(path) == record and manage.current() == old and
                        manage.filehash(old/'release.json') == original, 'Map refresh changed')
                # Spend permission only after the private worker answers prepared.
                # Keep the same lock on the inode for immediate restoration only.
                os.link(path, spent)
                path.unlink()
                directory = os.open(g1.TRUST, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)

            promote(old, baseline, before_commit=guard)
        except BaseException:
            if not os.path.lexists(spent):
                ready(old, True)
                require(read(path) == record, 'Interrupted map preparation')
                path.rename(backup/g1.MAP_REFRESH)
            raise
    check_baseline(baseline, pins, False)
    print('Qualified map rollback active on both hosts.', flush=True)
    return baseline


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('inspect')
    inspect = actions.add_parser('inspect-recovery',
                                 help='Check the recorded stop and enrolled pair without staging or switching')
    run = actions.add_parser('deploy', allow_abbrev=False)
    run.add_argument('--authorize-deployment', required=True, metavar='QUALIFICATION_SHA256')
    mode = run.add_mutually_exclusive_group()
    mode.add_argument('--refresh-map-rollback', metavar='ACTIVE_MANIFEST_SHA256',
                      help='Stage the qualified map-only update of this running release first')
    mode.add_argument('--recover-archive-transition', action='store_true',
                     help='Recover only the recorded stop with its newly qualified pair')
    for command in (inspect, run):
        command.add_argument('candidate', type=Path)
        command.add_argument('rollback', type=Path)
    args = parser.parse_args()
    require(os.geteuid() == 0 and HERE == g1.TRUST, 'Use only the enrolled administrator copy')
    for name in ('migrate.py','manage.py','g1.py','account_copy.py'):
        g1.trusted(name)
    if args.action == 'inspect':
        inspect_legacy()
        print('Legacy identity, models, routing, Google configuration and receipt checked')
        return
    recovery = args.action == 'inspect-recovery' or args.recover_archive_transition
    refresh = getattr(args, 'refresh_map_rollback', None)
    gid = grp.getgrnam(manage.ACCOUNT).gr_gid
    with manage.lock():
        stable = (manage.ROOT/'run/switch.sock').is_socket()
        require(stable or not recovery, 'Archive transition requires the stable listener')
        require(stable or refresh is None, 'Map refresh requires the stable listener')
        old = manage.current() if stable else inspect_legacy()
        sources, pins = prepare(args.candidate, args.rollback)
        if stable:
            configuration(manage.ROOT)
            if refresh is None:
                check_baseline(old, pins, recovery)
            else:
                check_refresh_unused()
                require(manage.installed_pin(old) == refresh, 'Wrong running release for map refresh')
                g1.check_map_refresh(refresh, pins)
                ready(old, True)
        if args.action == 'inspect-recovery':
            print('Previous stop, backup, active routes and enrolled replacement pair checked. No switch.')
            return
        backup = Path(tempfile.mkdtemp(prefix='recovery-', dir=g1.TRUST))
        print('Private recovery directory:', backup, flush=True)
        (backup/'launch.plist').write_bytes(read(manage.PLIST))
        (backup/'links.json').write_bytes(g1.canonical(
            {k:str(manage.current(k)) for k in ('current','previous')}))
        for name in ('manage.py','katzrinctl'):
            (backup/name).write_bytes(read(manage.ROOT/'bin'/name))
        snapshot(backup, 'online')
        g1.authorize(pins, args.authorize_deployment)
        if refresh is not None:
            baseline = refresh_baseline(old, refresh, sources, pins, gid, backup)
        elif recovery:
            baseline = activate_archive_baseline(old, sources, pins, gid, backup)
        else:
            baseline = old if stable else stage(sources['rollback'], gid)
        candidate = stage(sources['candidate'], gid, ARCHIVE_ORIGIN if recovery or refresh is not None else ORIGIN)
        if stable:
            require(manage.current() == baseline, 'Running release changed')
            promote(baseline, candidate)
        else:
            require(inspect_legacy() == old, 'Legacy changed while staging')
            transition(old, baseline, candidate, gid, backup)
        print('Both routes verified. Collect independent installed proof immediately.')


if __name__ == '__main__':
    os.umask(0o077)
    main()
