"""Start the independent local reader, including its own two data services."""
from pathlib import Path
import copy
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from sync_maps import SHARED, synchronize

HERE = Path(__file__).resolve().parent
BASE = HERE / '.runtime'
SOURCE = Path(os.environ.get('MUNICIPAL_INPUTS', HERE.parents[1])).resolve()
WEB = Path('development/municipal_website')
HOST = '127.0.0.1'
PORT = 8890
DATA_SERVICES = {
    8891: 'development/codex_semantic_decisions_poc_v1/reference_poc.py',
    8892: 'development/municipal_context_research_v2/server.py',
}


def prepare():
    """Reuse application inputs once. Never run setup in the input checkout."""
    if BASE.is_symlink():
        raise RuntimeError('The private runtime must be a local directory.')
    if BASE.is_dir():
        return
    with tempfile.TemporaryDirectory(dir=HERE) as name:
        staging = Path(name)
        manifest = json.loads((SOURCE/'runtime-data.json').read_text())
        paths = subprocess.check_output(['git','--no-optional-locks','-C',str(SOURCE),'ls-files','-z','development','municipal_data'])
        # Include the local map modules that may still be awaiting a commit.
        files = {Path(p) for p in paths.decode().split('\0') if p}
        for folder in [WEB/'site',Path('development/municipal_intelligence_refresh/resident_geography')]:
            files.update(p.relative_to(SOURCE) for p in (SOURCE/folder).rglob('*')
                         if p.is_file() and not p.is_symlink() and p.suffix in {'.py','.js','.css','.json','.html','.woff2'}
                         and not any(k.startswith('.') for k in p.relative_to(SOURCE).parts))
        for rel in files:
            # This reader is an overlay, not an input to its own runtime.
            if rel.is_relative_to('development/municipal_reader'):
                continue
            if rel.parts[1] == 'municipal_website' and len(rel.parts)>3 and rel.parts[2] not in ('site','data','sources'):
                continue
            if rel.suffix in {'.zip','.pyc'} or rel.as_posix() in manifest['read_only']:
                continue
            dest = staging / rel
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(SOURCE / rel, dest)
        for entry in manifest['read_only']:
            target = staging / entry
            target.parent.mkdir(parents=True,exist_ok=True)
            original = SOURCE/entry if (SOURCE/entry).exists() else SOURCE.parent/entry
            target.symlink_to(original.resolve(strict=True))
        for entry in manifest['sqlite_caches']:
            dest = staging / entry
            dest.parent.mkdir(parents=True,exist_ok=True)
            # Use a consistent snapshot, including any pending SQLite pages.
            with closing(sqlite3.connect((SOURCE/entry).as_uri()+'?mode=ro',uri=True)) as src:
                with closing(sqlite3.connect(dest)) as db:
                    src.backup(db)
        staging.rename(BASE)


def serve():
    prepare()
    # Refresh map code and catalogues together before any module is imported.
    # Reader-owned layout, search and source viewers retain their own versions.
    synchronize(SOURCE, BASE)
    web = BASE / WEB
    # The editable reader assets always live outside the frozen dependencies.
    for asset in (HERE/'site').rglob('*'):
        if asset.is_file() and not asset.name.startswith('.'):
            dest = web/'site'/asset.relative_to(HERE/'site')
            if dest.relative_to(BASE) in SHARED:
                continue
            dest.parent.mkdir(exist_ok=True, parents=True)
            if not dest.is_symlink() or dest.resolve()!=asset:
                dest.unlink(missing_ok=True)
                dest.symlink_to(asset)
    os.environ.update(MUNICIPAL_BASELINE_PORT='8891',MUNICIPAL_RESEARCH_PORT='8892')
    os.environ.setdefault('GOVMAP_KEY_FILE',str(SOURCE/WEB/'.local/govmap-key'))
    sys.path.insert(0,str(web))
    import server
    from source_viewer import serve_preview
    server.LAYOUT += '<script defer src="/source-viewer.js"></script><link rel="stylesheet" href="/source-viewer.css">'
    server.LAYOUT += '<script defer src="/reader.js"></script><link rel="stylesheet" href="/reader.css">'
    server.geo_cache.initialize()
    # Build once for this process. A caller that decorates a response receives
    # its own copy. Restart the reader to pick up a refreshed archive.
    original = server.context_mode.collection
    collection = None
    lock = threading.RLock()
    def snapshot():
        nonlocal collection
        with lock:
            if collection is None:
                collection = original()
        return copy.deepcopy(collection)
    server.context_mode.collection = snapshot

    class Reader(server.Handler):
        def context_api(self, path):
            if path.startswith('/context-api/reader-source/'):
                return serve_preview(self, server.corpus_api, path)
            return super().context_api(path)

        def log_message(self, fmt, *args):
            if len(args)>1 and str(args[1]).startswith('5'):
                super().log_message(fmt,*args)
        def do_GET(self):
            if self.path=='/reader-health' and self.headers.get('Host') in self.local_hosts():
                return self.send_context({'app':'municipal-reader','port':PORT})
            return super().do_GET()
        def list_directory(self, path):
            self.send_error(404)
    children = []
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    try:
        with server.ThreadingHTTPServer((HOST,PORT),Reader) as http:
            for port in DATA_SERVICES:
                with socket.socket() as listener:
                    # Match ThreadingHTTPServer on a quick restart after a sync.
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    listener.bind((HOST,port))
            for port, script in DATA_SERVICES.items():
                children.append(subprocess.Popen([sys.executable,'-B','-u',str(BASE/script),'--port',str(port)],cwd=BASE))
            for child,port in zip(children,DATA_SERVICES):
                for _ in range(200):
                    if child.poll() is not None:
                        raise RuntimeError(f'Could not start data service on port {port}')
                    try:
                        with socket.create_connection((HOST,port),timeout=0.2):
                            break
                    except OSError:
                        time.sleep(.1)
                else:
                    raise TimeoutError(f'Service {port} did not become ready')
            print(f'Municipal reader  http://{HOST}:{PORT}/',flush=True)
            if '--open' in sys.argv:
                import webbrowser
                webbrowser.open(f'http://{HOST}:{PORT}/')
            http.timeout=1
            deadline=time.monotonic()+60
            while all(p.poll() is None for p in children):
                http.handle_request()
                if time.monotonic()>=deadline:
                    server.geo_cache.purge_expired()
                    deadline=time.monotonic()+60
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__=='__main__':
    if '--check-maps' in sys.argv:
        sys.exit(1 if synchronize(SOURCE, BASE, check=True) else 0)
    serve()
