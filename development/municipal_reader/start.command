#!/bin/zsh
set -eu
root="${0:A:h}"
if curl -sf --max-time 4 http://127.0.0.1:8890/reader-health | grep -q 'municipal-reader'; then
  python3 -B "$root/start.py" --check
  open http://127.0.0.1:8890/
  exit 0
fi
exec python3 -B -u "$root/start.py" --open
