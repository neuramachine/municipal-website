"""Start the separate read-only explorer with a bounded catalog load."""
import argparse
import sys
import time
from pathlib import Path
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'explorer'))
import server as explorer

normal_connection = explorer.connection
def startup_connection(*args, **kwargs):
    connection = normal_connection(*args, **kwargs)
    deadline = time.monotonic() + 45
    connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
    return connection

explorer.connection = startup_connection
try:
    catalog = explorer.Catalog()
finally:
    explorer.connection = normal_connection
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--port', type=int, default=8770)
with ThreadingHTTPServer(('127.0.0.1', parser.parse_args().port), explorer.handler_for(catalog)) as http:
    print(f'Explorer ready with {len(catalog.rows):,} read-only records.', flush=True)
    http.serve_forever()
