"""Run the Reader against the local edition. Ctrl-C stops this instance."""
from contextlib import ExitStack
import argparse
from hashlib import file_digest
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from secrets import compare_digest
import signal
import socket
import subprocess
from threading import Thread
import time
from urllib.request import Request, urlopen
from urllib.error import URLError
import webbrowser

import gateway
from accounts import Accounts

host = gateway.LOCAL
home = Path(__file__).resolve().parents[5]
verification = Path.home()/'Desktop/projects/DocSegmantation/development/municipal_website/verification'
index = verification/'research-retrieval/research.sqlite3'
edition = home/'repair/edition6/site/resident'
state = home/'local-rag'
desk = verification.parents[1]/'municipal_intelligence_refresh/decision_pipeline'
workspace = verification/'offline-enrichment'
admin_port = 31985
admin_origin = f'http://{host}:{admin_port + 1}'


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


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


def main(*, admin=False, open_browser=False):
    os.umask(0o077)
    state.mkdir(exist_ok=True)
    # Both launch modes should open the Reader. Verify its instance before
    # sending an invitation, including when the regular launcher got here first.
    if open_browser and (reopen() or reopen(f'http://{host}:31982')):
        return
    # A pre-existing preview may still be in use. Never restart its workers or share its model port.
    first = admin_port if admin else 31981
    model_port = first + 3
    api = f'http://{host}:{model_port}/api/'
    os.environ.update(MUNICIPAL_SEARCH_STATE=str(state), MUNICIPAL_RESEARCH_INDEX=str(index),
                      MUNICIPAL_OLLAMA_API=api, MUNICIPAL_AI_SHARE_REQUESTS='0', MUNICIPAL_KEEP_ENCODER_LOADED='1')
    # Load the reviewed companion index alongside the base index on every
    # local start. An explicit empty override allows baseline troubleshooting.
    reviewed = verification/'offline-enrichment/search.sqlite3'
    selected = os.environ.setdefault('MUNICIPAL_REVIEWED_ENRICHMENT', str(reviewed))
    if selected == str(reviewed):
        manifest = json.loads(reviewed.with_name('manifest.json').read_bytes())
        if not any(row['path'] == str(reviewed.relative_to(verification.parents[2]))
                   and row['sha256'] == digest(reviewed) for row in manifest['outputs']):
            raise ValueError('Local search index differs from the reviewed companion file')
    print('Reviewed search:', selected or 'disabled', flush=True)
    os.environ.setdefault("GOVMAP_KEY_FILE", str(verification.parent/".local/govmap-key"))
    import resident_server as resident
    import retrieval_vectors
    resident.DATA = edition
    receipt = json.loads((verification/'answer-repair/checks.json').read_bytes())
    if digest(index) != receipt['sha256'] or any(
            digest(edition/Path(k).name) != v for k,v in receipt['edition_hashes'].items()):
        raise ValueError('Index or resident edition differs from accepted data')
    with ExitStack() as stack:
        backend = stack.enter_context(ThreadingHTTPServer((host, first+2),resident.Handler))
        backend.edition = app = resident.Edition()
        resources = {k:(edition/name).read_bytes() for k,name in gateway.RESIDENT_RESOURCES.items()}
        citations = {k:v['sha256'] for k,v in app.publications.items()}
        # This opt-in companion is local only. The signed release and research
        # index are still verified above and remain the rollback baseline.
        if selected and (state/'official-web').is_dir():
            from official_web import WebIndex
            web = WebIndex(state/'official-web'/app.catalog.research.city,app.catalog.research,citations)
            app.catalog.web = app.catalog.research.web = web
        # Keep the classic interface off both the gateway and the private backend.
        del app.pages[gateway.PAGE], app.pages['/municipalities/ask']
        ports = [] if admin else [first+1]
        # Keep the Desk link and registered Google callback available when
        # the regular launcher runs alone. Both ports now serve Reader.
        if admin or not existing_preview(admin_origin):
            ports.extend((admin_port, admin_port+1))
        sites = [stack.enter_context(gateway.Gateway((host,port),backend.server_port,
                 {'anonymous':True},citations,resources,app.aliases,local_reader=True))
                 for port in ports]
        tools = None
        if selected == str(reviewed):
            from enrichment_desk import EnrichmentDesk
            tools = EnrichmentDesk(app.catalog, index, edition, desk, workspace, reviewed,
                                   reviewed.with_name('web.json'))
            stack.callback(tools.close)
        accounts = Accounts(state/'accounts', tools)
        for site in sites:
            site.accounts = accounts
        # Never connect this instance to another job's model server.
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((host,model_port))
        env = dict(os.environ, OLLAMA_HOST=f'{host}:{model_port}',OLLAMA_NO_CLOUD='1',
                   OLLAMA_NOPRUNE='1',OLLAMA_NUM_PARALLEL='1',OLLAMA_MAX_LOADED_MODELS='2')
        for key in ('OPENAI_API_KEY', 'MUNICIPAL_GOOGLE_CLIENT_SECRET'):
            env.pop(key, None)
        worker = subprocess.Popen(['ollama','serve'],env=env,start_new_session=True)
        try:
            for _ in range(80):
                if worker.poll() is not None:
                    raise RuntimeError('Private Ollama failed to start')
                try:
                    with urlopen(api+'tags', timeout=2) as response:
                        models = {m['name']:m['digest'] for m in json.load(response)['models']}
                    break
                except OSError:
                    time.sleep(.15)
            else:
                raise RuntimeError('Private Ollama did not become ready')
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
            print(expected, index, flush=True)
            for server in [backend,*sites]:
                server.ready = True
                Thread(target=server.serve_forever,daemon=True).start()
                stack.callback(server.shutdown)
            for site in sites:
                print(f'http://{host}:{site.server_port}{gateway.PAGE}',flush=True)
            if open_browser:
                reader = f'http://{host}:{first+1}'
                webbrowser.open(accounts.setup_link(reader) if tools else reader+gateway.PAGE)
            worker.wait()
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=15)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_: exit(0))
    parser = argparse.ArgumentParser()
    parser.add_argument('--admin', action='store_true', help='Run alongside an older preview')
    parser.add_argument('--open', action='store_true', help='Open local admin setup or sign in')
    args = parser.parse_args()
    try:
        main(admin=args.admin, open_browser=args.open)
    except KeyboardInterrupt:
        pass
