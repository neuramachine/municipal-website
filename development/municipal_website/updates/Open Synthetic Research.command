#!/bin/zsh
set -eu
umask 077
cd "${0:A:h}"
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
python="${MUNICIPAL_PYTHON:-$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python}"
origin=http://127.0.0.1:32260
key="$HOME/Desktop/projects/DocSegmantation/runs/website-updates/phase6b/local/owner.key"
research_ready() {
  [[ -f "$key" ]] && curl -fs --max-time 2 "$origin/research.js" | cmp -s research.js - &&
    curl -fs --max-time 3 "$origin/state" | "$python" -B -c 'import json,sys,research_local as app; sys.exit(json.load(sys.stdin)["research"]["version"]!=app.version())'
}
if research_ready; then
  open "$origin/#owner=$(<"$key")"
  exit 0
fi
if /usr/sbin/lsof -nP -iTCP:32260-32262 -sTCP:LISTEN; then
  echo 'A different version or another service is using a synthetic preview port.'
  exit 1
fi
(
  for attempt in {1..40}; do
    if research_ready; then
      open "$origin/#owner=$(<"$key")"
      break
    fi
    sleep 0.5
  done
) &
exec "$python" -B -u "$PWD/research_local.py"
