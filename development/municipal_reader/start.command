#!/bin/zsh
set -eu
root="${0:A:h}"
# Open the managed Reader. The investigation guide now uses its account and source gateway.
port="${MUNICIPAL_READER_PORT:-31982}"
if [[ "$port" == 31982 ]]; then
  if (( $# == 0 )); then
    exec "$root/../municipal_unified/start.command"
  fi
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
