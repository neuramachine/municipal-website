"""Run the municipal website and its local services."""
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
SERVICES = (
    ('Decision dashboard', 8767, 'development/codex_semantic_decisions_poc_v1/reference_poc.py'),
    ('Research dashboard', 8768, 'development/municipal_context_research_v2/server.py'),
    ('Source explorer', 8770, 'municipal_data/expansion_2020/finalization/checkpoint_92/start_explorer_retry.py'),
    ('Decision graph', 8785, 'development/municipal_graph_followup/client/server.py'),
    ('Evidence viewer', 8794, 'development/municipal_intelligence_refresh/progress_pilot/serve.py'),
    ('Website', 8769, 'development/municipal_website/server.py'),
)


def check_ports(services):
    for name, port, _ in services:
        with socket.socket() as listener:
            try:
                listener.bind(('127.0.0.1', port))
            except OSError as exc:
                raise SystemExit(f'{name} cannot use local port {port}: {exc.strerror}') from None


def stop_children(children):
    for _, child in children:
        if child.poll() is None:
            child.terminate()
    for _, child in children:
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def run(services=SERVICES):
    check_ports(services)
    children = []
    try:
        for name, port, script in services:
            command = [sys.executable, '-B', '-u', str(ROOT / script), '--port', str(port)]
            children.append((name, subprocess.Popen(command, cwd=ROOT)))
        while True:
            for name, child in children:
                status = child.poll()
                if status is not None:
                    raise SystemExit(f'{name} exited with status {status}. See the service output above.')
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop_children(children)


def handle_sigterm(signum, frame):
    raise KeyboardInterrupt


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, handle_sigterm)
    run()
