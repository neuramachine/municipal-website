#!/bin/zsh
set -eu
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
here="${0:A:h}"
if curl --fail --silent --max-time 2 'http://127.0.0.1:8786/' | grep -q 'Decision desk · Municipal research'; then
    exec open 'http://127.0.0.1:8786/#process'
fi
exec "$here/../../../.venv/bin/python" -B "$here/server.py" --open
