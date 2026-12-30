"""Run the Reader against the local edition. Ctrl-C stops this instance."""
from contextlib import ExitStack, contextmanager
from html import escape
import argparse
from hashlib import file_digest, sha256
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from secrets import compare_digest
import signal
import socket
import subprocess
import sys
from threading import Thread
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import URLError
import webbrowser

import gateway
from accounts import Accounts

host = gateway.LOCAL
home = Path(__file__).resolve().parents[5]
verification = Path.home()/'Desktop/projects/DocSegmantation/development/municipal_website/verification'
weekly = Path(os.environ.get('WEEKLY_WORKSPACE',home/'weekly-release'))
reader_port = 31982
state = home/'local-rag'
desk = verification.parents[1]/'municipal_intelligence_refresh/decision_pipeline'
workspace = verification/'offline-enrichment'
admin_port = 31985
admin_origin = f'http://{host}:{admin_port + 1}'


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def development_data():
    """Use the verified resident data, never the code from the retained release."""
    from manage import source_package
    config = json.loads((weekly/'config.json').read_bytes())
    folder, manifest = source_package(Path(config['package']))
    edition = folder/'site/resident'
    for name in ('research.sqlite3','reviewed-search.sqlite3'):
        if 'resident/'+name not in manifest['files']:
            raise ValueError(f'Unverified development index: {name}')
    print('Development data:', manifest['release'], manifest['snapshot'], flush=True)
    return edition, manifest


@contextmanager
def archive_reader():
    """Serve the live multi-city Reader separately. Never proxy archive requests
    through the single-city gateway or submit them to its search index.
    """
    reader = Path(__file__).resolve().parents[3]/'municipal_reader'
    port = reader_port - 1
    url = f'http://{host}:{port}'
    env = dict(os.environ, MUNICIPAL_READER_PORT=str(port))
    # The shared adapter loads its own checkout and dependencies. Start it
    # before configuring the resident process's edition-bound search.
    args = ['python3', '-B', '-u', str(reader/'start.py')]
    child = None
    try:
        try:
            with socket.create_connection((host,port),timeout=2):
                pass
        except ConnectionRefusedError:
            child = subprocess.Popen(args, env=env, cwd=reader)
            for _ in range(300):
                if child.poll() is not None:
                    raise RuntimeError('Live archive failed to start')
                try:
                    with socket.create_connection((host,port),timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(.1)
        subprocess.run([*args,'--check'], env=env, cwd=reader, check=True)
        with urlopen(url+'/progress-timeline/shell.js', timeout=5) as response:
            if response.read() != (reader/'site/progress-timeline/shell.js').read_bytes():
                raise RuntimeError('Another Reader version is using the archive port')
        with urlopen(url+'/progress-timeline/reviewed.json', timeout=30) as response:
            cities = json.load(response)['cities']
        reviewed = {r['id']:r['label'] for r in cities if r['id'] != gateway.CITY}
        with urlopen(url+'/api/presentation?research=1&progress_preview=1',timeout=60) as response:
            available = json.load(response)['municipalities']
        with urlopen(url+'/municipality-menu.json',timeout=10) as response:
            menu = json.load(response)['municipalities']
        # A city with source documents alone must open its archive, never an
        # empty decision feed. Do not expose unpublished options.
        documents = {row['id']:menu.get(row['id'],{}).get('name_he') or row['name']
                     for row in available if row['id'] != gateway.CITY and row['id'] not in reviewed
                     and (row.get('episode_count') or row.get('source_count'))}
        yield dict(reviewed=reviewed, documents=documents)
    finally:
        if child and child.poll() is None:
            child.terminate()
            child.wait(timeout=15)


def existing_preview(origin):
    """Only recognize another local preview sharing this account store."""
    if not (state/'accounts/accounts.sqlite3').is_file():
        return False
    try:
        with urlopen(origin+'/_account/launcher', timeout=2) as response:
            marker = json.load(response)['instance']
    except URLError:
        return False
    local = Accounts(state/'accounts', desk)
    if not compare_digest(marker, local.launcher_id()):
        raise RuntimeError('Another preview is using the administration port.')
    return local


def reopen(origin=None):
    """Reissue an expired first-run link from this Mac, never from a web request."""
    origin = origin or admin_origin
    local = existing_preview(origin)
    if not local:
        return False
    webbrowser.open(local.setup_link(origin))
    return True


@contextmanager
def application(edition, manifest, cities, ports, backend_port, model_port, *, dispatched=False):
    index = edition/'research.sqlite3'
    api = f'http://{host}:{model_port}/api/'
    os.environ.update(MUNICIPAL_SEARCH_STATE=str(state), MUNICIPAL_RESEARCH_INDEX=str(index),
                      MUNICIPAL_OLLAMA_API=api, MUNICIPAL_AI_SHARE_REQUESTS='0', MUNICIPAL_KEEP_ENCODER_LOADED='1')
    # Load the reviewed companion index alongside the base index on every
    # local start. An explicit empty override allows baseline troubleshooting.
    reviewed = edition/'reviewed-search.sqlite3'
    published = 'published_map' in manifest
    if published:
        from manage import reviewed_environment
        for key in ('MUNICIPAL_WEB_DIGEST','MUNICIPAL_REVIEWED_QUESTIONS','MUNICIPAL_REVIEWED_QUESTIONS_SHA256'):
            os.environ.pop(key, None)
        os.environ.update(reviewed_environment(edition.parent, manifest))
        if 'resident/official-web.json' in manifest['files']:
            os.environ['MUNICIPAL_WEB_DIGEST'] = manifest['files']['resident/official-web.json']
        os.environ['MUNICIPAL_REVIEWED_ENRICHMENT'] = str(reviewed)
    selected = os.environ.setdefault('MUNICIPAL_REVIEWED_ENRICHMENT', str(reviewed))
    print('Reviewed search:', selected or 'disabled', flush=True)
    os.environ.setdefault("GOVMAP_KEY_FILE", str(verification.parent/".local/govmap-key"))
    import resident_server as resident
    resident.DATA = edition
    # The release manifest covers both indexes and all source bytes. Edition()
    # additionally checks their signatures against this data and each other.
    with ExitStack() as stack:
        backend = stack.enter_context(ThreadingHTTPServer((host, backend_port),resident.Handler))
        backend.edition = app = resident.Edition()
        resources = {k:(edition/name).read_bytes() for k,name in gateway.RESIDENT_RESOURCES.items()}
        citations = {k:v['sha256'] for k,v in app.publications.items()}
        from manage import snapshot_id
        import resident_content as content
        prepared = content.packaged(edition.parent, manifest)
        if published and prepared is None:
            raise ValueError('Published preview requires packaged Reader content')
        if prepared is None:
            # Managed development overlays only the retained pre-migration base.
            # The authoring data and validators are in the worker source fingerprint.
            checkout = Path(__file__).resolve().parents[4]
            editorial = json.loads((checkout/content.EDITORIAL).read_bytes())
            prepared = content.encoded(content.prepare(editorial, edition, citations))
        resources[content.ROUTE] = prepared
        edition_id = snapshot_id({**manifest['files'], content.FILE:sha256(prepared).hexdigest()})
        # This opt-in companion is local only. The signed release and research
        # index are still verified above and remain the rollback baseline.
        if selected and not published:
            from official_web import WebIndex
            web_root = weekly/'state'/app.catalog.research.city
            if not (web_root/'current.json').is_file():
                raise ValueError('Missing reviewed local web edition')
            web = WebIndex(web_root,app.catalog.research,citations)
            if web.key is None:
                raise ValueError('Web evidence does not match the development data')
            app.catalog.web = app.catalog.research.web = web
        # Keep the classic interface off both the gateway and the private backend.
        del app.pages[gateway.PAGE], app.pages['/municipalities/ask']
        if cities:
            # Only this local launcher advertises the archive. Keep the
            # approved presentation, account origins and script policy intact.
            body, policy = app.pages[gateway.READER_INTERNAL + gateway.PAGE]
            names = escape(json.dumps(cities,ensure_ascii=False)).encode()
            marker = b'<meta name="reader-archive" content="'+names+b'">'
            app.pages[gateway.READER_INTERNAL + gateway.PAGE] = body.replace(b'</head>',marker+b'</head>',1), policy
        sites = [stack.enter_context(gateway.Gateway((host,port),backend.server_port,
                 {'anonymous':True},citations,resources,app.aliases,local_reader=True,resident=edition,
                 dispatched=dispatched))
                 for port in ports]
        from reader_sections import section_assets
        catalogue = section_assets()
        for site in sites:
            site.section_assets = catalogue
            site.resource_edition = edition_id
            site.katzrin_admin = site.server_port == admin_port+1
        tools = None
        if selected == str(reviewed):
            from enrichment_desk import EnrichmentDesk
            tools = EnrichmentDesk(app.catalog, index, edition, desk, workspace, reviewed,
                                   workspace/'web.json')
            stack.callback(tools.close)
        accounts = Accounts(state/'accounts', tools)
        operations = stack.enter_context(gateway.operation_log.Operations(state/'diagnostics',edition.parent.parent.name))
        if tools and workspace == verification/'offline-enrichment':
            accounts.agent_root = verification.parents[2]
        for site in sites:
            site.accounts = accounts
            site.operations = operations
            site.archive_cities = {city: group for group, names in cities.items() for city in names}
        operations.emit('Service','reader_ready')
        yield backend, sites


@contextmanager
def model_service(model_port):
    # Never connect this instance to another job's model server.
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((host,model_port))
    env = dict(os.environ, OLLAMA_HOST=f'{host}:{model_port}',OLLAMA_NO_CLOUD='1',
               OLLAMA_NOPRUNE='1',OLLAMA_NUM_PARALLEL='1',OLLAMA_MAX_LOADED_MODELS='2')
    for key in ('OPENAI_API_KEY', 'MUNICIPAL_GOOGLE_CLIENT_SECRET'):
        env.pop(key, None)
    worker = subprocess.Popen(['ollama','serve'],env=env,start_new_session=True,stdout=sys.stderr)
    try:
        yield worker
    finally:
        if worker.poll() is None:
            worker.terminate()
            worker.wait(timeout=15)


def check_models(api, pid):
    import resident_server as resident
    import retrieval_vectors
    receipt = json.loads((verification/'answer-repair/checks.json').read_bytes())
    port = str(urlsplit(api).port)
    # Check the actual listener before sending even a warmup to the private API.
    for _ in range(80):
        owner = subprocess.run(['/usr/sbin/lsof','-nP','-t','-iTCP:'+port,'-sTCP:LISTEN'],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        if owner:
            if owner != str(pid):
                raise RuntimeError('Another process owns the model port')
            break
        time.sleep(.15)
    else:
        raise RuntimeError('Private Ollama did not become ready')
    with urlopen(api+'tags', timeout=5) as response:
        models = {m['name']:m['digest'] for m in json.load(response)['models']}
    expected = {resident.local_answers.MODEL:digest(Path(__file__).with_name('instruct.json')),
                retrieval_vectors.MODEL:receipt['encoder']}
    if any(models.get(k)!=v for k,v in expected.items()):
        raise ValueError('Local models differ from accepted manifests')
    # Cold model loading must not consume a resident's request deadline.
    # Empty messages load the weights without requesting an answer.
    print('Loading local models...',flush=True)
    payload = dict(model=resident.local_answers.MODEL, messages=[], stream=False,
                   options={'num_ctx':resident.local_answers.CONTEXT}, keep_alive=-1)
    req = Request(api+'chat', data=json.dumps(payload).encode(),
                  headers={'Content-Type':'application/json'})
    with urlopen(req, timeout=150) as response:
        if json.load(response).get('model') != payload['model']:
            raise RuntimeError('Unexpected model on startup')
    retrieval_vectors.Store._embed(['warmup'])
    print(expected, flush=True)


def admin_preview(open_browser):
    if open_browser and reopen():
        return
    edition, manifest = development_data()
    ports = [admin_port, admin_port+1]
    with application(edition, manifest, {}, ports, admin_port+2, admin_port+3) as (backend, sites), \
            model_service(admin_port+3) as worker, ExitStack() as stack:
        check_models(os.environ['MUNICIPAL_OLLAMA_API'], worker.pid)
        for server in [backend,*sites]:
            server.ready = True
            Thread(target=server.serve_forever,daemon=True).start()
            stack.callback(server.shutdown)
        for site in sites:
            print(f'http://{host}:{site.server_port}{gateway.PAGE}',flush=True)
        if open_browser:
            webbrowser.open(sites[1].accounts.setup_link(admin_origin))
        worker.wait()


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_: exit(0))
    parser = argparse.ArgumentParser()
    parser.add_argument('--admin', action='store_true', help='Run alongside an older preview')
    parser.add_argument('--open', action='store_true', help='Open local admin setup or sign in')
    parser.add_argument('--check', action='store_true', help='Verify managed Reader against this checkout without starting it')
    parser.add_argument('--no-reload', action='store_true', help='Run a fixed development version for QA')
    parser.add_argument('--port', type=int, default=reader_port, help='Separate test instance and account store')
    args = parser.parse_args()
    if args.admin and (args.check or args.port != reader_port or args.no_reload):
        parser.error('Use the Reader launcher for development options')
    os.umask(0o077)
    try:
        if args.admin:
            state.mkdir(exist_ok=True)
            admin_preview(args.open)
        else:
            dev = Path(__file__).resolve().parents[3]/'municipal_reader/dev'
            if not (dev/'watch.py').is_file():
                raise SystemExit('Run this launcher from the development checkout')
            sys.path.insert(0, str(dev))
            import watch
            watch.main(args, sys.modules[__name__])
    except KeyboardInterrupt:
        pass
