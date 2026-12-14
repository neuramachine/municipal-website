"""Run both interfaces against the same local edition. Ctrl-C stops this instance."""
from contextlib import ExitStack
from hashlib import file_digest
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
from threading import Thread
import time
from urllib.request import Request, urlopen

import gateway

host = gateway.LOCAL
home = Path(__file__).resolve().parents[5]
verification = Path.home()/'Desktop/projects/DocSegmantation/development/municipal_website/verification'
index = verification/'research-retrieval/research.sqlite3'
edition = home/'repair/edition6/site/resident'
state = home/'local-rag'
api = f'http://{host}:31984/api/'


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def main():
    os.umask(0o077)
    state.mkdir(exist_ok=True)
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
        backend = stack.enter_context(ThreadingHTTPServer((host, 31983),resident.Handler))
        backend.edition = app = resident.Edition()
        resources = {k:(edition/name).read_bytes() for k,name in gateway.RESIDENT_RESOURCES.items()}
        citations = {k:v['sha256'] for k,v in app.publications.items()}
        sites = [stack.enter_context(gateway.Gateway((host,port),backend.server_port,
                 {'anonymous':True},citations,resources,app.aliases,local_reader=reader))
                 for port,reader in [(31981,False),(31982,True)]]
        # Never connect this instance to another job's model server.
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((host,31984))
        env = dict(os.environ, OLLAMA_HOST=f'{host}:31984',OLLAMA_NO_CLOUD='1',
                   OLLAMA_NOPRUNE='1',OLLAMA_NUM_PARALLEL='1',OLLAMA_MAX_LOADED_MODELS='2')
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
            worker.wait()
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=15)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_: exit(0))
    try:
        main()
    except KeyboardInterrupt:
        pass
