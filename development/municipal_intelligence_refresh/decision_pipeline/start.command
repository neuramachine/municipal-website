#!/bin/zsh
set -eu
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
here="${0:A:h}"
link=()
if [[ "${1:-}" == --link-collection-key ]]; then
    link=(--link-collection-key)
fi
if curl --fail --silent --max-time 2 'http://127.0.0.1:8786/' | grep -q 'Decision desk · Municipal research'; then
    if (( ${#link[@]} )); then
        echo "Decision Desk is already running. Stop it after active batches finish before linking a browser."
        exit 1
    fi
    exec open 'http://127.0.0.1:8786/#process'
fi
exec "$here/../../../.venv/bin/python" -B "$here/server.py" --open "${link[@]}"
