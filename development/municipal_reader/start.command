#!/bin/zsh
set -eu
root="${0:A:h}"
inputs="${MUNICIPAL_INPUTS:-$root/../..}"
python="$inputs/development/municipal_website/.venv/bin/python"
if [[ ! -x "$python" ]]; then python="$(command -v python3.14)"; fi
if curl -sf --max-time 1 http://127.0.0.1:8890/reader-health | grep -q municipal-reader; then
  open http://127.0.0.1:8890/
  exit 0
fi
exec "$python" -B -u "$root/start.py" --open
