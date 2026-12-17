#!/bin/zsh
set -eu
root="${0:A:h}"
# Normal development always opens the reviewed Reader. The live archive
# can still be launched independently on an explicit test port.
port="${MUNICIPAL_READER_PORT:-31982}"
if [[ "$port" == 31982 ]]; then
  exec "$root/../municipal_website/deployment/macos/local-rag.command" --open "$@"
fi
[[ "$port" == <1-65535> ]] || exit 1
origin="http://127.0.0.1:$port"
if curl -sf --max-time 4 "$origin/reader-health" >/dev/null; then
  python3 -B "$root/start.py" --check
  open "$origin/"
  exit 0
fi
exec python3 -B -u "$root/start.py" --open
