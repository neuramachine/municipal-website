"""Start the reader interface against the municipal website's live services."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
HOST = '127.0.0.1'
PORT = int(os.environ.get('MUNICIPAL_READER_PORT', '31981'))
BACKEND = 8769
WEB = Path('development/municipal_website')
DATABASE = Path('municipal_data/database/corpus.sqlite3')


def inputs():
    if os.environ.get('MUNICIPAL_INPUTS'):
        return Path(os.environ['MUNICIPAL_INPUTS']).expanduser().resolve()
    checkout = HERE.parents[1]
    # A reader-only worktree usually has no attached archive or environment.
    if (checkout / DATABASE).is_file():
        return checkout
    if (checkout / '.git').is_file():
        common = subprocess.check_output(
            ['git', '-C', str(checkout), 'rev-parse', '--path-format=absolute', '--git-common-dir'],
            text=True).strip()
        return Path(common).parent
    return checkout


def listening(port):
    try:
        with socket.create_connection((HOST, port), timeout=1):
            return True
    except ConnectionRefusedError:
        return False


def verify_backend(source):
    """Reject a different checkout instead of mixing its records with local previews."""
    connection = HTTPConnection(HOST, BACKEND, timeout=30)
    try:
        connection.request('GET', '/context-api/intelligence?research=1')
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f'Municipal backend returned HTTP {response.status}')
        path = json.load(response)['corpus']['database']
        if Path(path) != source / DATABASE:
            raise RuntimeError(f'Port {BACKEND} uses {path}. Expected {source / DATABASE}.')
    finally:
        connection.close()


@contextmanager
def services(source, python):
    """Reuse running services. On a cold start launch only missing dependencies."""
    children = []
    try:
        for port, script in (
            (8767, 'development/codex_semantic_decisions_poc_v1/reference_poc.py'),
            (8768, 'development/municipal_context_research_v2/server.py'),
            (BACKEND, 'development/municipal_website/server.py'),
        ):
            if listening(port):
                continue
            child = subprocess.Popen([python, '-B', '-u', str(source/script), '--port', str(port)],
                                     cwd=source)
            children.append(child)
            for _ in range(300):
                if child.poll() is not None:
                    raise RuntimeError(f'{script} exited with status {child.returncode}')
                if listening(port):
                    break
                time.sleep(.1)
            else:
                raise TimeoutError(f'Service {port} did not become ready')
        verify_backend(source)
        yield
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--check', '--check-maps', action='store_true',
                        help='Check the running shared backend and reader without starting services')
    args = parser.parse_args()
    source = inputs()
    if not (source/DATABASE).is_file() or not (source/WEB/'server.py').is_file():
        raise SystemExit(f'Set MUNICIPAL_INPUTS to the website checkout with attached data. Checked {source}')
    if args.check:
        verify_backend(source)
        connection = HTTPConnection(HOST, PORT, timeout=10)
        try:
            connection.request('GET', '/reader-health')
            status = json.load(connection.getresponse())
            if status.get('backend') != BACKEND or not status.get('connected'):
                raise SystemExit('Reader is not connected to the shared backend')
        finally:
            connection.close()
        # A working database connection cannot detect a stale ES module.
        from reader_dashboard import DATE_MODULES
        for path, asset in DATE_MODULES.items():
            connection = HTTPConnection(HOST, PORT, timeout=5)
            try:
                connection.request('GET', path)
                response = connection.getresponse()
                if response.status != 200 or response.read() != asset.read_bytes():
                    raise SystemExit(f'Reader {PORT} has an incompatible timeline module at {path}')
            finally:
                connection.close()
        print(f'Reader {PORT} connected to {BACKEND} using {source}')
        return
    python = source / WEB / '.venv/bin/python'
    if python.is_file() and Path(sys.prefix).resolve() != python.parent.parent.resolve():
        os.execv(python, [str(python), '-B', '-u', str(HERE/'start.py'), *sys.argv[1:]])
    sys.path.insert(0, str(source/WEB))
    from reader_http import Reader

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    # The managed launcher treats a listening archive as ready to check.
    with services(source, sys.executable), ThreadingHTTPServer((HOST, PORT), Reader) as http:
        http.backend_port = BACKEND
        print(f'Municipal reader http://{HOST}:{PORT}/ → {BACKEND} using {source}', flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(f'http://{HOST}:{PORT}/')
        http.serve_forever()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
