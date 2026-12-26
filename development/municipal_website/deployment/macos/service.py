"""Run the unprivileged macOS Katzrin service and its readiness gate."""

from contextlib import ExitStack
from hashlib import file_digest, sha256
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import platform
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import syslog
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit
from urllib.request import urlopen

try:
    from gateway import CITY, Gateway, LOCAL, PAGE, CORPUS_SOURCE, RESIDENT_RESOURCES
except Exception as error:
    syslog.syslog(syslog.LOG_ERR, f'Katzrin startup import failed: {type(error).__name__}: {error}')
    raise

BASELINE, RESEARCH, WEBSITE, GATEWAY, OLLAMA = range(29067, 29072)
PREFLIGHT_PORTS = range(29077, 29082)
OLLAMA_EXE = 'Ollama.app/Contents/Resources/ollama'
OLLAMA_VERSION = '0.40.21'
TUNNEL_METRICS = 29072
WARMUP_SOURCE = 'doc-db4876c9a4338c2cdb74'
QUESTION = 'כמה כסף אישרה מועצת קצרין בישיבה 312 לשיפוץ מוזיאון קצרין?'
AMOUNT = re.compile(r'(?<![\d.,])50[,. ]?000(?![\d.,])')
MAP_SMOKE = {
    'record': 'intake-kz-government-complex',
    'expected_names': [
        'קריית הממשלה השנייה · נקודת ייחוס לפי מגרש 401 ההיסטורי',
        'תא 217 · מבני ציבור בתכנית העדכנית',
    ],
}

class QuietLog:
    def __init__(self, path):
        self.path = path

    def consume(self, source):
        # The original HTTP handlers log request targets. Discard those lines
        # before persisting output so search terms and source queries stay out.
        with source:
            for line in source:
                if re.search(rb'"[A-Z]+ /.* HTTP/', line) or re.search(
                        rb'(?i)authorization|cookie|api.key|bearer|token=|proxy=', line):
                    continue
                if self.path.exists() and self.path.stat().st_size >= 2_000_000:
                    self.path.replace(self.path.with_suffix('.log.1'))
                with self.path.open('ab') as stream:
                    stream.write(line[:8192])


def start_worker(stack, args, name, root, env, site, verification):
    child = subprocess.Popen(args, cwd=site, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=verification)
    stack.callback(stop_worker, child, verification)
    log = QuietLog(root / 'logs' / (name + '.log'))
    Thread(target=log.consume, args=(child.stdout,), daemon=True).start()
    return child


def stop_worker(child, verification):
    try:
        if verification:
            os.killpg(child.pid, signal.SIGTERM)
        else:
            child.terminate()
    except ProcessLookupError:
        pass
    try:
        child.wait(8)
    except subprocess.TimeoutExpired:
        if verification:
            os.killpg(child.pid, signal.SIGKILL)
        else:
            child.kill()
        child.wait()


def expected_manifests(preview, directory):
    for model, filename in zip(preview.DIGESTS, ('instruct.json', 'encoder.json'), strict=True):
        raw = (directory / filename).read_bytes()
        if sha256(raw).hexdigest() != preview.DIGESTS[model]:
            raise RuntimeError(f'The pinned manifest for {model} differs')
        yield model, raw


def check_models(preview, root, support):
    for model, raw in expected_manifests(preview, support):
        manifest = root / 'models/manifests/registry.ollama.ai/library' / model.replace(':', '/')
        if manifest.read_bytes() != raw:
            raise RuntimeError(f'The installed manifest for {model} differs')
        data = json.loads(raw)
        for item in [data['config'], *data['layers']]:
            blob = root / 'models/blobs' / item['digest'].replace(':', '-')
            if blob.stat().st_size != item['size']:
                raise RuntimeError(f'The installed model files for {model} differ')


def verify_citation(preview, source_map, model):
    request = {'query': QUESTION, 'municipality': CITY}
    endpoint = preview.SITE + '/context-api/ask'
    answer = preview.fetch(endpoint, request, timeout=300)
    if answer.get('model') == model and answer.get('status') == 'timed_out':
        logging.info('The first cited-answer warm-up timed out. Retrying once.')
        answer = preview.fetch(endpoint, request, timeout=300)
    if answer.get('model') != model:
        raise RuntimeError(f'The website warm-up did not report {model}')
    if answer['status'] != 'answered' or len(answer['statements']) != 1:
        status = answer['status']
        if status not in {'address', 'busy', 'answered', 'insufficient_evidence', 'timed_out', 'model_unavailable'}:
            status = 'unexpected'
        raise RuntimeError(f'The warm-up did not return one cited statement (status {status})')
    statement = answer['statements'][0]
    ref = statement['reference']
    if (not AMOUNT.search(statement['text']) or type(ref) is not int or
            not 1 <= ref <= len(answer['results'])):
        raise RuntimeError('The warm-up amount or reference differs from the reviewed answer')
    evidence = answer['results'][ref - 1]
    source = evidence.get('source') or evidence['href']
    url = urlsplit(source)
    match = CORPUS_SOURCE.fullmatch(url.path)
    digest = source_map.get(match[1]) if match and not url.netloc and not url.scheme else None
    if not digest or match[1] != WARMUP_SOURCE:
        raise RuntimeError('The warm-up cited a source outside the approved register')
    # This readiness fixture was reviewed against the physical PDF. The
    # amount and the approving resolution are on different pages.
    links = evidence.get('sources', [])
    required = {35, 36}
    base = url._replace(fragment='').geturl()
    if (evidence.get('resolution_stage')!='approved' or not required <= {
            item['page'] for item in links if type(item.get('page')) is int and
            item.get('href') == base + '#page=' + str(item['page'])}
            or not AMOUNT.search(statement.get('quote',''))):
        raise RuntimeError('Incomplete warm-up amount and approval evidence')
    with urlopen(preview.SITE + source, timeout=25) as response:
        if response.headers.get_content_type() != 'application/pdf' or file_digest(response, 'sha256').hexdigest() != digest:
            raise RuntimeError('The cited PDF bytes did not match the approved source')
    return {'query': QUESTION, 'answer': statement['text'], 'citation': source, 'pages':sorted(required), 'sha256': digest}


def verify_map(preview, site):
    result = preview.fetch(preview.map_check_url(MAP_SMOKE), timeout=60)
    ids = result['local_map']['record_sites'][MAP_SMOKE['record']]
    features = {f['id']: f for place in result['places'] for f in place['features']}
    if sorted(features[key]['name_he'] for key in ids) != sorted(MAP_SMOKE['expected_names']):
        raise RuntimeError('The map points differ from the reviewed record')
    return ids


def check_gateway(stack, resources, source_map, aliases, snapshot, *, reader=False, accounts=None, resident=None):
    gateway = stack.enter_context(Gateway(
        (LOCAL, 0), WEBSITE, {'anonymous': True}, source_map, resources, aliases,
        local_reader=reader, snapshot=snapshot, resident=resident))
    gateway.accounts = accounts
    if reader and resident is not None:
        # Run the browser and exact unversioned byte checks with the same
        # asset protection that dispatched clients receive.
        from release_assets import pin_gateway
        pin_gateway(gateway, resident)
    gateway.ready = True
    worker = Thread(target=gateway.serve_forever, daemon=True)
    worker.start()
    stack.callback(worker.join)
    stack.callback(gateway.shutdown)
    return f'http://{LOCAL}:{gateway.server_port}'


def archive_partner(root, release, verification):
    # Private rehearsals receive the inventory-verified candidate pin from QA.
    # Installed workers never take a path or pin from the caller's environment.
    if verification:
        return os.environ.get('MUNICIPAL_ARCHIVE_PARTNER')
    other = (root / 'current').resolve(strict=True)
    if other == release:
        return None
    if other.parent != root / 'releases':
        raise RuntimeError('Invalid active archive partner')
    raw = (other / 'release.json').read_bytes()
    pin = sha256(raw).hexdigest()
    receipt = json.loads((root / 'run/ready.json').read_bytes())
    if (json.loads(raw).get('resident_scope_approved') is not True
            or receipt['manifest_sha256'] != pin or receipt['ready'] is not True
            or receipt.get('verification_only') is not False):
        raise RuntimeError('Unverified active archive partner')
    return json.dumps([str(other), pin])


def run(root, verification=False, *, candidate=None, slot=None, channel=None):
    if os.geteuid() == 0 or platform.machine() != 'arm64':
        raise RuntimeError('Use an unprivileged native ARM64 process')
    if not verification and os.geteuid() != (root / 'home').stat().st_uid:
        raise RuntimeError('Run through the dedicated service account')
    if candidate is not None and not verification:
        raise RuntimeError('A separate candidate can only be used for verification')
    release = candidate or (Path(__file__).resolve().parents[5] if channel else
                            (root / 'current').resolve(strict=True))
    if candidate is None and release.parent != root / 'releases':
        raise RuntimeError('Invalid current release')
    site = release / 'site'
    support = site / 'development/municipal_website/deployment/macos'
    sys.path[:0] = [str(support.parents[1]), str(support.parent)]
    from answer_model import MODEL as answer_model
    import cloud_preview as preview
    import readiness

    preview.SITE = f'http://{LOCAL}:{WEBSITE}'
    preview.RUNTIME = f'http://{LOCAL}:{OLLAMA}'
    settings = json.loads((root / 'config/gateway.json').read_text())
    if verification and settings.get('hostname'):
        raise RuntimeError('Verification must stay on loopback')
    data = json.loads((release / 'release.json').read_text())
    if not verification and data.get('preview_only'):
        raise RuntimeError('Development overlays are for loopback testing only')
    if not (verification or data.get('resident_scope_approved') is True):
        raise RuntimeError('The resident-only data release has not been approved')
    commit = data['commit']
    interfaces = data.get('interfaces')
    reader_only = data.get('reader_only') is True
    if reader_only:
        if not interfaces:
            raise RuntimeError('Reader-only deployment is missing its Reader revision')
        settings = dict(settings, reader_only=True)
    snapshot = data.get('snapshot')
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise RuntimeError('Invalid release commit')
    if not verification or candidate is not None:
        logging.info('Verifying pinned release files and data')
        for name, digest in data['files'].items():
            path = site / name
            if not path.is_relative_to(site) or not path.is_file():
                raise RuntimeError(f'Required release file missing: {name}')
            with path.open('rb') as stream:
                if file_digest(stream, 'sha256').hexdigest() != digest:
                    raise RuntimeError(f'Release fingerprint differs: {name}')
    from manage import reviewed_environment, web_sources
    source_map = {**data['citations'], **web_sources(site, data)}
    if not source_map or not all(re.fullmatch(r'doc-[a-f0-9]{20}', k)
                                 and re.fullmatch(r'[a-f0-9]{64}', v) for k, v in source_map.items()):
        raise RuntimeError('Invalid approved citation register')
    resources = {}
    for route, filename in RESIDENT_RESOURCES.items():
        path = site / 'resident' / filename
        if path.is_file() or not verification:
            resources[route] = path.read_bytes()
            json.loads(resources[route])
    if 'resident/content.json' in data['files']:
        import resident_content
        resources[resident_content.ROUTE] = resident_content.packaged(site, data)
    aliases = json.loads((site / 'resident/evidence-aliases.json').read_text())
    tunnel_config = root / 'config/cloudflared.json'
    tunnel = bool(settings.get('hostname') and tunnel_config.is_file())
    if bool(settings.get('hostname')) != tunnel:
        raise RuntimeError('The gateway hostname and named tunnel must be configured together')
    reader_hostname = release / 'reader-hostname'
    if tunnel and reader_hostname.is_file():
        if not interfaces:
            raise RuntimeError('The Reader route requires a dual-interface release')
        from manage import reader_routing
        settings, combined = reader_routing(settings, json.loads(tunnel_config.read_text()),
                                             reader_hostname.read_text().strip())
        # The primary tunnel configuration remains the rollback baseline.
        tunnel_config = root / 'run/cloudflared-active.json'
    ports = [WEBSITE, OLLAMA] if channel else [WEBSITE, GATEWAY, OLLAMA]
    if tunnel and not channel:
        ports.append(TUNNEL_METRICS)
    for port in ports:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((LOCAL, port))
            except OSError as error:
                raise RuntimeError(f'Deployment port {port} is occupied') from error
    ready = root / 'run' / (f'worker-{slot}.json' if channel else 'ready.json')
    pending = ready.with_suffix('.tmp')
    ready.unlink(missing_ok=True)
    pending.unlink(missing_ok=True)
    state = root / 'state' / release.name
    if channel:
        # Never allow two releases or an interrupted install to share derived indexes.
        state = root / 'state' / sha256((release/'release.json').read_bytes()).hexdigest()
    state.mkdir(mode=0o700, exist_ok=True)
    env = {
        'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': str(root / 'home'),
        'TMPDIR': str(root / 'run'), 'PYTHONUTF8': '1', 'PYTHONHASHSEED': '0',
        'MUNICIPAL_BASELINE_PORT': str(BASELINE), 'MUNICIPAL_RESEARCH_PORT': str(RESEARCH),
        'MUNICIPAL_SEARCH_STATE': str(state), 'MUNICIPAL_GEO_CACHE': str(state / 'geo.sqlite3'),
        'MUNICIPAL_OLLAMA_API': preview.RUNTIME + '/api/', 'MUNICIPAL_KEEP_ENCODER_LOADED': '1',
        'MUNICIPAL_AI_MAX_CONCURRENT': '1', 'GOVMAP_KEY_FILE': str(root / 'config/govmap-key'),
        'OLLAMA_HOST': f'{LOCAL}:{OLLAMA}', 'OLLAMA_MODELS': str(root / 'models'),
        'OLLAMA_NUM_PARALLEL': '1', 'OLLAMA_MAX_LOADED_MODELS': '2',
        'OLLAMA_NOPRUNE': '1', 'OLLAMA_NO_CLOUD': '1',
    }
    if channel:
        # Share immutable blobs only. Ollama may write its own metadata.
        models = state/'models'
        models.mkdir(exist_ok=True)
        for name in ('blobs', 'manifests'):
            link = models/name
            if not link.exists():
                link.symlink_to(root/'models'/name)
            if link.resolve(strict=True) != (root/'models'/name).resolve(strict=True):
                raise RuntimeError('Unexpected model store')
        env['OLLAMA_MODELS'] = str(models)
    partner = archive_partner(root, release, verification) if channel else None
    if partner:
        env['MUNICIPAL_ARCHIVE_PARTNER'] = partner
    env.update(reviewed_environment(site, data))
    if 'resident/official-web.json' in data['files']:
        env['MUNICIPAL_WEB_DIGEST'] = data['files']['resident/official-web.json']
    index = 'resident/research.sqlite3'
    if index in data['files']:
        env['MUNICIPAL_RESEARCH_INDEX'] = str(site / index)
        env['MUNICIPAL_AI_SHARE_REQUESTS'] = '0'
        companion = 'resident/reviewed-search.sqlite3'
        if companion in data['files']:
            env['MUNICIPAL_REVIEWED_ENRICHMENT'] = str(site / companion)
    with ExitStack() as stack:
        gateway = stack.enter_context(Gateway((LOCAL, GATEWAY), WEBSITE, settings, source_map, resources,
                                              aliases, snapshot=snapshot, resident=site/'resident',
                                              dispatched=channel is not None))
        if channel:
            from release_assets import pin_gateway
            pin_gateway(gateway, site/'resident')
            gateway.throttle = root/'state/answer-rate.sqlite3'
        # Accounts survive edition changes. The public service never receives a Decision Desk.
        if data.get('email_accounts') or (root / 'config/enable-accounts').is_file():
            from accounts import Accounts
            gateway.accounts = Accounts(root / 'state/accounts', email_only=bool(data.get('email_accounts')))
        # Loopback preflight never needs access to production credentials.
        if data.get('google_accounts') and not verification:
            if not data.get('email_accounts'):
                raise RuntimeError('Google requires resident accounts')
            origins = {url for url in gateway.hosts.values() if url.startswith('https://')}
            gateway.accounts.configure_public_google(root / 'config/google.json', origins)
        if not channel:
            Thread(target=gateway.serve_forever, daemon=True).start()
            stack.callback(gateway.shutdown)
        stack.callback(ready.unlink, missing_ok=True)
        if answer_model != preview.MODEL or answer_model not in preview.DIGESTS:
            raise RuntimeError(f'Configured answer model {answer_model} does not match the pinned deployment model')
        check_models(preview, root, support)
        model_log = f'ollama-{slot}' if channel else 'ollama'
        log = root / 'logs' / (model_log+'.log')
        if log.exists():
            log.replace(log.with_suffix('.log.1'))
        logging.info('Starting pinned ARM64 Ollama and preparing Katzrin search')
        workers = [start_worker(stack, ['/usr/bin/arch', '-arm64', str(root / OLLAMA_EXE), 'serve'],
                                model_log, root, env, site, verification)]
        if tunnel and not channel:
            workers.append(start_worker(
                stack, [str(root / 'bin/cloudflared'), 'tunnel', '--no-autoupdate',
                        '--config', str(tunnel_config), 'run'], 'cloudflared',
                root, env, site, verification))
        version = preview.wait_for(lambda: preview.fetch(preview.RUNTIME + '/api/version')['version'], 45)
        if version != OLLAMA_VERSION:
            raise RuntimeError('Unexpected Ollama version')
        installed = preview.fetch(preview.RUNTIME + '/api/tags')['models']
        if {row['name']: row['digest'] for row in installed} != preview.DIGESTS:
            raise RuntimeError('Ollama did not report the two pinned model digests')
        workers.append(start_worker(
            stack, [sys.executable, '-B', '-u', str(support / 'resident_server.py'),
                    '--port', str(WEBSITE)], f'web-{WEBSITE}', root, env, site, verification))
        warmup = preview.fetch(preview.RUNTIME + '/api/generate',
                               {'model': answer_model, 'keep_alive': -1, 'stream': False,
                                'options': {'num_ctx': 4096}}, timeout=135)
        if warmup.get('model') != answer_model:
            raise RuntimeError(f'Ollama warm-up did not report {answer_model}')
        preview.fetch(preview.RUNTIME + '/api/embed',
                      {'model': preview.ENCODER, 'input': ['warmup'], 'keep_alive': -1,
                       'options': {'num_ctx': 2048}}, timeout=135)
        preview.require_models()
        if not log.exists() or not re.search(r'(?im)library[= ]metal\b|ggml_metal', log.read_text()):
            raise RuntimeError('Ollama did not log the Metal backend')
        def site_up():
            if workers[-1].poll() is not None:
                raise RuntimeError('The resident origin exited during startup. Check its log.')
            return preview.probe(preview.SITE + PAGE)

        preview.wait_for(site_up, 165)
        logging.info('Checking packing parity, saved questions, and browser regressions before Ready')
        # The resident resources are served by the gateway. Use the same
        # routes on a temporary loopback listener while the public one is closed.
        with ExitStack() as checks:
            # Exercise the real login flow without consuming a visitor's quota.
            test_accounts = None
            if gateway.accounts:
                scratch = checks.enter_context(TemporaryDirectory(dir=root / 'run'))
                test_accounts = Accounts(Path(scratch), email_only=True)
            original = check_gateway(checks, resources, source_map, aliases, snapshot, accounts=test_accounts)
            # Standalone preflight proves native imagery before promotion. A
            # supervised start (including rollback) must also work without the SDK.
            offline = reader_only and channel is not None
            release_checks = readiness.run(original, resident_dir=site / 'resident', manifest=data,
                                           archive_peer=partner, offline=offline)
            logging.info('Checking the council-minutes answer and approved citation')
            citation = verify_citation(preview, source_map, answer_model)
            if interfaces:
                from dual_readiness import verify
                reader = check_gateway(checks, resources, source_map, aliases, snapshot, reader=True, accounts=test_accounts, resident=site/'resident')
                # The compatibility checks above run entirely on a temporary
                # loopback port. Verify the effective public views separately.
                primary = check_gateway(checks, resources, source_map, aliases, snapshot,
                                        reader=True, accounts=test_accounts, resident=site/'resident') if reader_only else original
                release_checks['interfaces'] = verify(
                    primary, reader, data, test_recovery=verification or channel is not None, offline=offline)
        logging.info('Checking the reviewed map record')
        places = verify_map(preview, site)
        preview.require_models()
        receipt = {'ready': True, 'commit': commit, 'service_uid': os.geteuid(), 'backend': 'Metal',
                   'verification_only': verification, 'ollama_version': version,
                   'answer_model': answer_model, 'models': preview.DIGESTS,
                   'release_checks': release_checks, 'warmup': citation, 'map_site_ids': places}
        receipt['email_accounts'] = bool(gateway.accounts)
        receipt['google_accounts'] = bool(gateway.accounts and gateway.accounts.google_origins)
        if index in data['files']:
            receipt['research_index_sha256'] = data['files'][index]
        if interfaces:
            receipt.update(interfaces=interfaces, snapshot=snapshot, reader_only=reader_only)
        receipt.update(manifest_sha256=sha256((release/'release.json').read_bytes()).hexdigest(),
                       pid=os.getpid(), release=release.name)
        if candidate is not None and not channel:
            return receipt
        # Only the public gateway records traffic. Candidate, parity and smoke
        # checks use independent gateways and never touch production counters.
        if tunnel and not verification:
            from production_activity import PublicActivity, serve
            from operation_log import Operations
            gateway.public_activity = PublicActivity(root)
            gateway.public_log = True
            gateway.operations = stack.enter_context(Operations(root/'state/diagnostics', release.name))
            gateway.operations.emit('Service','worker_ready')
            try:
                stack.enter_context(serve(gateway,site/'resident', **(
                    {'address': root/'run'/f'analytics-{slot}.sock'} if channel else {})))
            except OSError:
                if channel:
                    raise
                logging.exception('Local analytics connection unavailable. Collection continues.')
            receipt['public_analytics'] = True
        gateway.ready = True
        pending.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
        pending.replace(ready)
        logging.info('Ready: pinned Metal models, approved cited answer, and map record')
        next_backup_check = 0
        def healthy():
            return all(proc.poll() is None for proc in workers)
        def maintain():
            nonlocal next_backup_check
            if gateway.public_activity and monotonic() >= next_backup_check:
                next_backup_check = monotonic()+60
                try:
                    gateway.public_activity.maintain()
                except (OSError, sqlite3.Error):
                    logging.exception('Daily analytics backup failed')
                    next_backup_check = monotonic()+3600
        try:
            if channel:
                from handoff import receive
                return receive(channel, gateway, healthy, maintain)
            while healthy():
                sleep(1)
                maintain()
            if gateway.operations:
                gateway.operations.emit('Service','worker_exited','error')
            raise RuntimeError('A deployment worker exited')
        finally:
            gateway.ready = False


def preflight(root, release, reviewed_origin):
    """Run the staged release with its own gateway, state and native models."""
    if os.geteuid() == 0 or os.geteuid() != (root / 'home').stat().st_uid:
        raise RuntimeError('Preflight must run under the Mac service account')
    release = release.resolve(strict=True)
    if release.parent != root / 'releases':
        raise RuntimeError('Preflight requires a staged Katzrin release')
    from handoff import capacity
    capacity()
    from preflight import compare_package
    import packing_parity

    with TemporaryDirectory(prefix='preflight-', dir=root / 'state') as scratch:
        runtime = Path(scratch)
        site = release / 'site'
        deployment = Path(__file__).resolve().parents[1]
        test_env = {'HOME': scratch, 'TMPDIR': scratch, 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
                    'PYTHONUTF8': '1'}
        subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', str(deployment),
                        '-p', 'test_*.py'], cwd=site, env=test_env, check=True, timeout=60)
        comparison = compare_package(site, reviewed_origin)
        reference = json.loads((site / 'resident' / packing_parity.REFERENCE_FILE).read_text())
        import archive_capture
        proof = archive_capture.load(site)
        notices = packing_parity.verify_map_behavior(reviewed_origin.rstrip('/'), reference['map_behavior'], capture=proof)
        if notices:
            comparison['archive_capture'] = notices

        global BASELINE, RESEARCH, WEBSITE, GATEWAY, OLLAMA
        BASELINE, RESEARCH, WEBSITE, GATEWAY, OLLAMA = PREFLIGHT_PORTS
        for name in ('config', 'logs', 'run', 'state', 'home', 'models'):
            (runtime / name).mkdir()
        (runtime / 'Ollama.app').symlink_to(root / 'Ollama.app')
        # Ollama gets its own temporary state and uses the installed read-only
        # weights. Neither launcher nor tunnel configuration is shared.
        for name in ('blobs', 'manifests'):
            (runtime / 'models' / name).symlink_to(root / 'models' / name, target_is_directory=True)
        for name in ('manifests-v2', 'metadata'):
            (runtime / 'models' / name).mkdir()
        (runtime / 'config/govmap-key').symlink_to(root / 'config/govmap-key')
        (runtime / 'config/gateway.json').write_text('{"anonymous":true}\n')
        receipt = run(runtime, verification=True, candidate=release)
    print(json.dumps({'reviewed_comparison': comparison, **receipt}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    os.umask(0o077)
    syslog.openlog('org.neuramachine.katzrin')
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        if len(sys.argv) == 5 and sys.argv[2] == '--preflight':
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
            logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
            preflight(Path(sys.argv[1]).resolve(), Path(sys.argv[3]), sys.argv[4])
            sys.exit(0)
        if len(sys.argv) == 5 and sys.argv[2] == '--worker':
            import handoff
            slot = int(sys.argv[3])
            if slot not in handoff.SLOTS:
                raise ValueError('Invalid slot')
            BASELINE, RESEARCH, WEBSITE, _, OLLAMA = range(slot, slot+5)
            logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(
                Path(sys.argv[1])/'logs'/f'service-{slot}.log',maxBytes=100_000,backupCount=1)])
            with socket.socket(fileno=int(sys.argv[4])) as channel:
                run(Path(sys.argv[1]).resolve(), slot=slot, channel=channel)
            sys.exit(0)
        if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] != '--verification'):
            raise RuntimeError('Pass the deployment root')
        root = Path(sys.argv[1]).resolve()
        logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s',
                            handlers=[RotatingFileHandler(root / 'logs/service.log', maxBytes=100_000,
                                                          backupCount=1), logging.StreamHandler()])
        if len(sys.argv) == 3:
            run(root, True)
        else:
            import handoff
            handoff.run(root, GATEWAY)
    except Exception as error:
        message = f'Katzrin startup or runtime check failed: {type(error).__name__}: {error}'
        logging.error('%s', message)
        syslog.syslog(syslog.LOG_ERR, message)
        sys.exit(1)
