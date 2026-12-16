"""Read-only Reader regression driver. Runs a private copy, never an installed URL."""
import argparse
from contextlib import ExitStack
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
WEB = REPO / 'development/municipal_website'
PROFILES = {
    'desktop': ('chromium', 1365, 900, False),
    'mobile': ('chromium', 360, 800, True),
    'webkit': ('webkit', 390, 844, True),
}


def load(path):
    return json.loads(path.read_bytes())


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    tmp.replace(path)


def digest(path):
    with path.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def inventory(cases):
    tests = {}
    def add(key, expectation, *, control=False, profiles=PROFILES, severity='high'):
        for profile in profiles:
            if key + '.' + profile in tests:
                raise ValueError('Duplicate test identifier: ' + key)
            tests[key + '.' + profile] = dict(test=key, profile=profile, expected=expectation,
                                             severity=severity, control=control)
    add('D1.action', 'A visible named answer action activates the reviewed form URL.')
    add('D1.service', 'The published service action activates the reviewed reporting URL.', control=True)
    add('D2.return', 'The question, visible answer, citation, focusable search and scroll position survive a source visit without resubmission.')
    add('D2.return-control', 'A native new-tab source visit preserves a scrolled answer and its search state.', control=True)
    add('D3.selection', 'The selected question opens its own answer with reviewed responsive content.')
    add('D3.service', 'The selected question opens its reviewed heading and answer.', control=True)
    for claim in cases['claims']:
        add('D4.' + claim['name'], 'Preserve the reviewed abstention and show no factual answer.' if claim.get('abstain')
            else f"Display the reviewed claim and reachable evidence on all pages {claim['pages']} of {claim['digest']}.",
            control=claim['control'])
    for suffix, control in [('', False), ('-control', True)]:
        add('D5.skip' + suffix, 'Enter moves focus to the declared visible home target and leaves the feed active.', control=control)
        add('D6.text' + suffix, 'The reviewed text fits the mobile viewport, has language and direction, and readable text.',
            control=control, profiles=['mobile', 'webkit'], severity='medium')
    for case in cases['previews']:
        add('D7.' + case['name'], 'Open the selected answer. Use supported, visible previews or accessible evidence alternatives, with no failed preview request.',
            control=case['control'], severity='medium')
    for key in ['topics', 'topics-control']:
        add('D8.' + key, 'All published assignments, scenarios and parent topics resolve to defined nodes.',
            control=key.endswith('-control'), profiles=['static'], severity='medium')
    for n in range(1,9):
        for control in (True,False):
            if not any(r['test'].startswith(f'D{n}.') and r['control']==control for r in tests.values()):
                raise ValueError(f'Incomplete D{n} inventory')
    return tests


def topic_result(graph):
    """Check all published references. A missing collection is not an empty success."""
    groups = ('nodes', 'assignments', 'scenarios')
    if not all(isinstance(graph.get(k), list) for k in groups) or not graph['nodes']:
        return 'incomplete', dict(reason='Missing topic graph collections')
    nodes = {n['id'] for n in graph['nodes']}
    issues, count = [], 0
    for group in groups:
        for node in graph[group]:
            refs = ([node['parent_id']] if node.get('parent_id') else []) if group == 'nodes' else node['topic_ids']
            if not isinstance(refs, list):
                return 'incomplete', dict(reason='Invalid reference list', item=node['id'])
            for ref in refs:
                count += 1
                if ref not in nodes:
                    issues.append(dict(collection=group, item=node['id'], missing=ref))
    status = 'fail' if issues else ('pass' if count else 'incomplete')
    return status, dict(checked=count, nodes=len(nodes), missing=issues)


def copy_private(src, dst):
    # APFS clone, not hardlinks. Changes to the private model store cannot reach the original.
    subprocess.run(['/bin/cp', '-cR', str(src), str(dst)], check=True)
    if any(p.is_symlink() for p in dst.rglob('*')):
        raise ValueError('Use self-contained package and model directories, without symlinks')


def stage(candidate, root, development, include=()):
    base = load(candidate / 'release.json')
    if not base.get('reader_only') or not base.get('files'):
        raise ValueError('Expected a Reader package')
    package = root / 'releases' / 'candidate'
    package.parent.mkdir()
    copy_private(candidate, package)
    site = package / 'site'
    actual = {str(p.relative_to(site)): digest(p) for p in site.rglob('*') if p.is_file()}
    if actual != base['files']:
        raise ValueError('Package files differ from the supplied manifest')
    manifest = dict(base)
    edits = {}
    if development:
        # Stage the committed runtime just as the weekly preview does. Keep the same
        # approved data, including the generated maps and indexes, on both runs.
        sys.path.insert(0, str(WEB / 'deployment/macos'))
        import build_resident as build
        git = ['git', '-C', str(REPO)]
        head = subprocess.check_output(git + ['rev-parse', 'HEAD'], text=True).strip()
        current = root / 'code'
        build.stage_code(REPO, current, head, reader=True)
        # Use a frozen copy of tracked working-tree edits as well. Record their
        # digests separately so an uncommitted build is never called plain HEAD.
        def edited_runtime():
            changes = subprocess.check_output(git + ['diff', '--name-only', '-z', head]).decode()
            result = {}
            for name in filter(None, changes.split('\0')):
                if not (current / name).is_file():
                    continue
                src = REPO / name
                if not src.is_file() or src.is_symlink():
                    raise ValueError('Missing or indirect development module: ' + name)
                result[name] = digest(src)
            for path in include:
                path = path.resolve(strict=True)
                if not path.is_file() or not any(path.is_relative_to(folder) for folder in
                    (WEB/'deployment/macos', WEB/'site', REPO/'development/municipal_reader/site')):
                    raise ValueError('Include only explicit runtime companions within development')
                name = str(path.relative_to(REPO))
                # Explicit companions remain in both snapshots after staging.
                result[name] = digest(path)
            return result
        edits = edited_runtime()
        for name, sha in edits.items():
            (current / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(REPO / name, current / name)
            if digest(current / name) != sha:
                raise ValueError('Development changed during copying')
        if edits != edited_runtime() or head != subprocess.check_output(git + ['rev-parse','HEAD'],text=True).strip():
            raise ValueError('Development changed during copying')
        files = dict(actual)
        for p in current.rglob('*'):
            if not p.is_file():
                continue
            key = str(p.relative_to(current))
            if key.startswith('resident/'):
                raise ValueError('Development stage contains resident data')
            files[key] = digest(p)
            if files[key] != actual.get(key):
                (site / key).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, site / key)
        if build.snapshot_id(files) != base['snapshot']:
            raise ValueError('Development code stage changes the approved data snapshot')
        manifest.update(files=files, commit=head, release='development-preview', preview_only=True,
                        resident_scope_approved=False, interfaces=dict(original=head, reader=head),
                        base_release=base['release'])
        save(package / 'release.json', manifest)
    identity = {k: manifest[k] for k in ('release', 'commit', 'snapshot')}
    identity.update(manifest_sha256=digest(package / 'release.json'), base_manifest=digest(candidate / 'release.json'),
                    files_checked=len(manifest['files']), development=development, working_edits=edits,
                    changed_files={k: v for k, v in manifest['files'].items() if actual.get(k) != v})
    return package, identity


def isolated_ports():
    # Reserve all five loopback ports during selection. Never connect to a running shared service.
    for first in range(35510, 64000, 5):
        with ExitStack() as stack:
            try:
                for port in range(first, first + 5):
                    stack.enter_context(socket.socket()).bind(('127.0.0.1', port))
                return first
            except OSError:
                continue
    raise RuntimeError('No free port block')


def stop(child):
    if child.poll() is None:
        child.terminate()
        child.wait(timeout=60)


def safe_message(error):
    return re.sub(r'(?i)(token|key|secret)=[^&\s]+', r'\1=[removed]', str(error))[:500]


def run(args):
    out = args.output.resolve()
    pkg = args.candidate.resolve()
    if out.is_relative_to(pkg):
        raise ValueError('Put evidence outside the supplied candidate')
    out.mkdir(parents=True, exist_ok=False)
    cases = load(args.cases)
    expected = inventory(cases)
    records, errors = {}, []
    identity = dict(release=str(pkg), commit=None, snapshot=None)
    cleanup = dict(service_started=False, temporary_directory_removed=False)
    def record(key, status, observed, **more):
        if key not in expected or status not in ('pass','fail','incomplete') or key in records:
            raise ValueError('Duplicate or unknown test record: ' + key)
        spec = expected[key]
        engine, width, height, touch = PROFILES.get(spec['profile'], ('python', None, None, False))
        records[key] = dict(**spec, id=key, browser=engine, device=dict(width=width, height=height, touch=touch),
                            identity={k: identity[k] for k in ('release','commit','snapshot')},
                            attempt=1, retry_of=None, observed=observed, status=status, **more)
    root = proc = port = None
    try:
        if args.development and not pkg.is_dir():
            raise ValueError('Missing base package')
        with tempfile.TemporaryDirectory(prefix='reader-qa-') as scratch:
            root = Path(scratch).resolve()
            if args.include and not args.development:
                raise ValueError('--include requires --development')
            package, identity = stage(pkg, root, args.development, args.include)
            print('Isolated target', identity['release'], identity['commit'], identity['snapshot'], flush=True)
            resident = package / 'site/resident'
            graph = load(resident / 'presentation.json')['topic_graph']
            record('D8.topics.static', *topic_result(graph), evidence=['resident/presentation.json#topic_graph'])
            control = dict(nodes=[dict(id='one'),dict(id='two',parent_id='one')],
                           assignments=[dict(id='a',topic_ids=['two'])], scenarios=[dict(id='b',topic_ids=['one'])])
            record('D8.topics-control.static', *topic_result(control), evidence=['synthetic foreign keys'])
            cfg = load(args.runtime)
            models = Path(cfg['models']).resolve(strict=True)
            key = Path(cfg['key']).resolve(strict=True)
            weights = root / 'models'
            weights.mkdir()
            for path in ('blobs','manifests'):
                copy_private((models / path).resolve(strict=True), weights / path)
            save(root / 'config.json', dict(models=str(weights), key=str(key)))
            port = isolated_ports()
            log = root / 'preview.log'
            # Exercise the same packaged handlers without making unrelated release
            # checks or live map availability a prerequisite for these tests.
            with log.open('wb') as stream, ExitStack() as guards:
                proc = subprocess.Popen([sys.executable,'-I','-B','-u',HERE/'serve.py',root,str(port)],stdout=stream,stderr=stream)
                cleanup['service_started'] = True
                guards.callback(stop, proc)
                deadline = time.monotonic()+360
                receipt = root / 'run/ready.json'
                while not receipt.exists():
                    if proc.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError('Private preview unavailable. ' + safe_message(log.read_text()[-450:]))
                    time.sleep(.5)
                ready = load(receipt)
                if not (ready['ready'] and ready['verification_only'] and ready['commit']==identity['commit']
                        and ready['snapshot']==identity['snapshot'] and not ready.get('google_accounts')):
                    raise ValueError('Readiness did not confirm the isolated release')
                identity.update(models=ready['models'], version=ready['ollama_version'], worker_pids=ready['workers'])
                print('Preview verified on loopback', port+3, flush=True)
                payload = root / 'input.json'
                events = root / 'events.jsonl'
                save(payload, dict(cases=cases, profiles=PROFILES, port=port+3, resident=str(resident),
                                   output=str(out), events=str(events), snapshot=identity['snapshot']))
                try:
                    result = subprocess.run(['node',HERE/'browser.cjs',payload], timeout=540)
                    if result.returncode:
                        errors.append('Browser process exited '+str(result.returncode))
                finally:
                    if events.is_file():
                        for line in events.read_text().splitlines():
                            event = json.loads(line)
                            record(event.pop('id'), **event)
                if proc.poll() is not None:
                    errors.append('Isolated service exited during checks')
    except (Exception, KeyboardInterrupt) as e:
        errors.append(type(e).__name__ + ' ' + safe_message(e))
    finally:
        cleanup['temporary_directory_removed'] = bool(root and not root.exists())
        if proc:
            cleanup['preview_exit'] = proc.poll()
            cleanup['ports_closed'] = all(not listening(p) for p in range(port,port+5))
            if proc.poll()!=0 or not cleanup['ports_closed']:
                errors.append('Private service shutdown not confirmed')
        if not cleanup['temporary_directory_removed']:
            errors.append('Private workspace cleanup not confirmed')
        missing = sorted(expected.keys() - records.keys())
        for key in missing:
            record(key, 'incomplete', dict(reason=errors or ['No observation returned']), evidence=['runner'])
        counts = {s: sum(r['status']==s for r in records.values()) for s in ('pass','fail','incomplete')}
        status = 'incomplete' if errors or counts['incomplete'] else ('fail' if counts['fail'] else 'pass')
        report = dict(status=status, execution='complete' if not errors and not missing else 'incomplete',
                      identity=identity, cases_sha256=digest(args.cases), cleanup=cleanup, errors=errors,
                      suite={k:digest(HERE/k) for k in ('run.py','serve.py','browser.cjs','checks.cjs')},
                      retry_policy='One scored attempt. No automatic retry. Preview readiness runs independently.',
                      counts=counts, tests=[records[k] for k in sorted(records)])
        save(out / 'results.json', report)
        print('Execution',report['execution'],'Acceptance',status,counts,errors,out/'results.json',flush=True)
    return {'pass':0,'fail':1,'incomplete':2}[status]


def listening(port):
    with socket.socket() as probe:
        probe.settimeout(.5)
        return probe.connect_ex(('127.0.0.1',port)) == 0


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('candidate','runtime','output'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--cases', type=Path, default=HERE/'cases.json')
    parser.add_argument('--development', action='store_true', help='Compare tracked development files on this approved snapshot')
    parser.add_argument('--include',type=Path,action='append',default=[],help='Additional untracked development runtime file')
    def interrupted(*_):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, interrupted)
    sys.exit(run(parser.parse_args()))
