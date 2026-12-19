#!/bin/zsh
set -eu
cd "${0:A:h}"
origin=http://127.0.0.1:31989
reader=../municipal_website/deployment/macos/local-rag.command

# The maintained Reader owns the data, account and search processes.
if ! /usr/sbin/lsof -nP -iTCP:31982 -sTCP:LISTEN >/dev/null; then
  open "$reader"
  for attempt in {1..150}; do
    if curl -fs --max-time 2 http://127.0.0.1:31982/progress-timeline/question-header.js >/dev/null; then break; fi
    sleep 1
  done
fi
"$reader" --check
if /usr/sbin/lsof -nP -iTCP:31989 -sTCP:LISTEN >/dev/null; then
  curl -fs --max-time 5 "$origin/resident.js" | cmp -s resident.js - || {
    echo "Another service is using port 31989."
    exit 1
  }
  open "$origin/"
  exit 0
fi
(
  for attempt in {1..30}; do
    if curl -fs --max-time 1 "$origin/resident.js" | cmp -s resident.js -; then
      open "$origin/"
      exit
    fi
    sleep 0.2
  done
) &
exec python3 -B serve.py
