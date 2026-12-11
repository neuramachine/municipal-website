"""Start the private cloud preview and admit traffic when its checks pass."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
from hmac import compare_digest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from packing_parity import REFERENCE_FILE
import readiness

BASE = '127.0.0.1'
SITE_PORT = 29069
PROXY_PORT = 29070
SITE = f'http://{BASE}:{SITE_PORT}'
RUNTIME = f'http://{BASE}:11434'
CITY = 'municipality-katzrin'
MODEL = 'qwen3-vl:8b-instruct-q4_K_M'
ENCODER = 'bge-m3:latest'
DIGESTS = {MODEL: '0533d74300e4f9bc367d675d4e64ffd073d50ff16a2b4096cc2e8a1cf8c96319',
           ENCODER: '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab'}
FORWARDED = {'content-type', 'content-length', 'cookie', 'accept', 'if-none-match', 'if-modified-since', 'range'}
HOP_HEADERS = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te',
               'trailer', 'transfer-encoding', 'upgrade', 'server', 'date'}


def fetch(url, payload=None, timeout=15):
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(url, data=data, headers={'Content-Type': 'application/json', 'Origin': SITE})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def wait_for(check, seconds):
    end = monotonic() + seconds
    while monotonic() < end:
        try:
            value = check()
            if value:
                return value
        except (OSError, URLError):
            pass
        sleep(1)
    raise RuntimeError('Startup check timed out')


def probe(url):
    with urlopen(url, timeout=5) as response:
        return response.status == 200


class PreviewServer(ThreadingHTTPServer):
    request_queue_size = 128


class PreviewProxy(BaseHTTPRequestHandler):
    def do_GET(self):
        self.forward()

    do_HEAD = do_GET
    do_POST = do_GET

    def forward(self):
        public_host = self.server.public_host
        if not public_host or self.headers.get('Host') != public_host:
            return self.send_error(421)
        if not compare_digest(self.headers.get('Authorization', '').encode(), self.server.authorization):
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="Katzrin test website"')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if not self.server.ready:
            body = b'<!doctype html><meta charset="utf-8"><title>Starting</title><p>The website is starting. Please check back shortly.</p>'
            self.send_response(503)
            self.send_header('Retry-After', '10')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)
            return
        if not self.path.startswith('/') or self.path.startswith('//'):
            return self.send_error(400)
        headers = {key: value for key, value in self.headers.items() if key.lower() in FORWARDED}
        public_origin = f'https://{public_host}'
        body = None
        if self.command == 'POST':
            length = self.headers.get('Content-Length', '')
            if self.headers.get('Origin') != public_origin:
                return self.send_error(403)
            if not length.isdecimal() or not 0 < int(length) <= 100000 or self.headers.get('Transfer-Encoding'):
                return self.send_error(400)
            body = self.rfile.read(int(length))
            headers['Origin'] = SITE
        referer = self.headers.get('Referer', '')
        if referer.startswith(public_origin + '/'):
            headers['Referer'] = SITE + referer[len(public_origin):]
        headers['Host'] = f'{BASE}:{SITE_PORT}'
        upstream = HTTPConnection(BASE, SITE_PORT, timeout=135)
        try:
            upstream.request(self.command, self.path, body, headers)
            response = upstream.getresponse()
        except OSError:
            upstream.close()
            return self.send_error(502)
        try:
            self.send_response(response.status)
            for name, value in response.getheaders():
                if name.lower() not in HOP_HEADERS and name.lower() != 'cache-control':
                    self.send_header(name, value)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            if self.command != 'HEAD':
                shutil.copyfileobj(response, self.wfile, length=65536)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            upstream.close()


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start(stack, argv, logfile, environment, cwd):
    stream = stack.enter_context(logfile.open('a'))
    process = subprocess.Popen(argv, cwd=cwd, env=environment, stdout=stream, stderr=subprocess.STDOUT)
    stack.callback(stop, process)
    return process


def require_models():
    loaded = {model['name']: model for model in fetch(RUNTIME + '/api/ps')['models']}
    if set(loaded) != set(DIGESTS) or any(
            item['digest'] != DIGESTS[name] or item['size_vram'] != item['size'] or item['size'] <= 0
            for name, item in loaded.items()):
        raise RuntimeError('Both pinned models must be fully on the GPU')


def map_check_url(smoke):
    record = smoke['record']
    return SITE + '/context-api/context?' + urlencode(dict(
        research=1, progress_preview=1, municipality=CITY, view='records', record=record,
        scope='record:' + record, event='record-' + record))


def verify_map_edition(site):
    inventory = site / 'development/municipal_intelligence_refresh'
    bindings = inventory / 'resident_geography/local_sources/katzrin/place-recall/bindings.json'
    database = inventory / 'progress_pilot/pilot.sqlite3'
    with sqlite3.connect(database.as_uri()+'?mode=ro', uri=True) as db:
        row = db.execute("SELECT json_extract(edition,'$.inputs.place_recall') FROM resident_local_maps WHERE city=?",
                         (CITY,)).fetchone()
    if not row or row[0] != sha256(bindings.read_bytes()).hexdigest():
        raise RuntimeError('Map edition and deployed place bindings differ')


def warmup():
    result = fetch(SITE + '/context-api/ask', {
        'query': 'כמה כסף אישרה מועצת קצרין בישיבה 312 לשיפוץ מוזיאון קצרין?',
        'municipality': CITY,
    }, timeout=120)
    if result['status'] != 'answered' or len(result['statements']) != 1:
        raise RuntimeError('The warm-up question did not produce a cited answer')
    statement = result['statements'][0]
    reference = statement['reference']
    if '50,000' not in statement['text'] or not isinstance(reference, int) or reference < 1:
        raise RuntimeError('The warm-up answer did not match the reviewed amount')
    evidence = result['results'][reference - 1]
    source = evidence.get('source') or evidence['href']
    if not source.startswith('/context-api/corpus-source/'):
        raise RuntimeError('The warm-up citation did not reference a registered local source')
    with urlopen(SITE + source, timeout=20) as response:
        if response.read(5) != b'%PDF-':
            raise RuntimeError('The cited PDF could not be read')
    return source


def run(config):
    directory = config.resolve().parent
    receipt = directory / 'preview-ready.json'
    receipt.unlink(missing_ok=True)
    settings = json.loads(config.read_text())
    commit = settings.get('commit')
    if commit is None:
        commit = json.loads((directory / 'current-update.json').read_text())['staged']
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise RuntimeError('The verified preview requires a full Git revision')
    site = directory / 'site'
    parity = directory / REFERENCE_FILE
    if not parity.is_file():
        raise RuntimeError('The preview is missing the reviewed packing reference: ' + str(parity))
    verify_map_edition(site)
    smoke = json.loads(Path(__file__).with_name('map-smoke-input.json').read_text())
    env = os.environ | {
        'MUNICIPAL_BASELINE_PORT': '29067', 'MUNICIPAL_RESEARCH_PORT': '29068',
        'MUNICIPAL_AI_MAX_CONCURRENT': '1', 'MUNICIPAL_KEEP_ENCODER_LOADED': '1',
        'OLLAMA_HOST': BASE + ':11434', 'OLLAMA_MODELS': str(directory / 'models'),
        'OLLAMA_LLM_LIBRARY': 'cuda_v12', 'OLLAMA_NUM_PARALLEL': '1',
        'OLLAMA_MAX_LOADED_MODELS': '2', 'OLLAMA_FLASH_ATTENTION': '1',
        'OLLAMA_NOPRUNE': '1', 'OLLAMA_NO_CLOUD': '1',
    }
    for name in ('MUNICIPAL_AI_SHARE_REQUESTS', 'MUNICIPAL_CATALOG_CONFIG'):
        env.pop(name, None)
    started = monotonic()
    with ExitStack() as stack:
        stack.callback(receipt.unlink, missing_ok=True)
        proxy = stack.enter_context(PreviewServer((BASE, PROXY_PORT), PreviewProxy))
        proxy.authorization = settings['authorization'].encode()
        proxy.ready = False
        proxy.public_host = None
        Thread(target=proxy.serve_forever, daemon=True).start()
        stack.callback(proxy.shutdown)
        tunnel_log = directory / 'tunnel.log'
        tunnel_log.write_text('')
        tunnel = start(stack, [str(directory / 'cloudflared'), 'tunnel', '--protocol', 'http2',
                               '--url', f'http://{BASE}:{PROXY_PORT}'], tunnel_log, env, directory)
        pattern = r'https://([a-z0-9-]+\.trycloudflare\.com)'
        proxy.public_host = wait_for(lambda: next(iter(re.findall(pattern, tunnel_log.read_text())), None), 90)
        (directory / 'preview-url.txt').write_text(f'https://{proxy.public_host}\n')
        ollama_log = directory / 'preview-ollama.log'
        ollama_log.write_text('')
        processes = [tunnel, start(stack, [str(directory / 'runtime/bin/ollama'), 'serve'],
                                   ollama_log, env, directory)]
        if wait_for(lambda: fetch(RUNTIME + '/api/version')['version'], 60) != '0.40.21':
            raise RuntimeError('Unexpected Ollama release')
        for file, port, health in (
            ('development/codex_semantic_decisions_poc_v1/reference_poc.py', 29067, '/api/local-preview/health'),
            ('development/municipal_context_research_v2/server.py', 29068, '/api/health'),
        ):
            processes.append(start(stack, [sys.executable, '-B', '-u', str(site / file), '--port', str(port)],
                                   directory / f'preview-{port}.log', env, site))
            wait_for(lambda: probe(f'http://{BASE}:{port}{health}'), 45)
        processes.append(start(stack, [sys.executable, '-B', '-u',
                                       str(site / 'development/municipal_website/server.py'),
                                       '--port', str(SITE_PORT), '--prepare-catalog', '150', '--frozen-preview'],
                               directory / 'preview-site.log', env, site))
        fetch(RUNTIME + '/api/generate', {'model': MODEL, 'keep_alive': -1, 'stream': False,
                                         'options': {'num_ctx': 4096}}, timeout=135)
        fetch(RUNTIME + '/api/embed', {'model': ENCODER, 'input': ['warmup'], 'keep_alive': -1,
                                      'options': {'num_ctx': 2048}}, timeout=135)
        require_models()
        if '/cuda_v12/libggml-cuda.so' not in ollama_log.read_text():
            raise RuntimeError('CUDA 12 backend was not verified')
        wait_for(lambda: probe(SITE + '/progress-timeline/'), 165)
        print('Checking packing parity, saved questions, and browser regressions before Ready', flush=True)
        reviewed = site / 'development/municipal_website/site/progress-timeline/reviewed.json'
        release_checks = readiness.run(SITE, packing_reference=parity,
                                       reference=readiness.question_coverage(json.loads(reviewed.read_bytes())))
        source = warmup()
        require_models()
        map_context = fetch(map_check_url(smoke), timeout=90)
        ids = map_context['local_map']['record_sites'][smoke['record']]
        features = {f['id']: f for place in map_context['places'] for f in place['features']}
        if sorted(features[key]['name_he'] for key in ids) != sorted(smoke['expected_names']):
            raise RuntimeError('Preview map reference check failed')
        ready = {'ready': True, 'url': f'https://{proxy.public_host}', 'backend': 'cuda_v12',
                 'commit': commit, 'release_checks': release_checks, 'warmup_citation': source,
                 'map_verified': True, 'seconds': monotonic() - started}
        receipt.write_text(json.dumps(ready, indent=2) + '\n')
        proxy.ready = True
        print(json.dumps(ready), flush=True)
        while all(process.poll() is None for process in processes):
            sleep(3)
        raise RuntimeError('A preview worker exited')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('config', type=Path)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    run(args.config)
