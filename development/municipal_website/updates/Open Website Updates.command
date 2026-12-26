#!/bin/zsh
set -eu
umask 077
cd "${0:A:h}"
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
python="${MUNICIPAL_PYTHON:-$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python}"
origin=http://127.0.0.1:32240
key="$HOME/Desktop/projects/DocSegmantation/runs/website-updates/owner.key"
if curl -fs --max-time 3 "$origin/" | cmp -s index.html -; then
  open "$origin/#owner=$(<"$key")"
  exit 0
fi
if /usr/sbin/lsof -nP -iTCP:32240-32242 -iTCP:32245-32246 -sTCP:LISTEN; then
  echo 'A preview port is already in use.'
  exit 1
fi
(
  for attempt in {1..60}; do
    if curl -fs --max-time 2 "$origin/" | cmp -s index.html -; then
      open "$origin/#owner=$(<"$key")"
      break
    fi
    sleep 0.5
  done
) &
exec "$python" -B -u "$PWD/server.py"
