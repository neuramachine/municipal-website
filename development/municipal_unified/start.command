#!/bin/zsh
set -eu
cd "${0:A:h}"
# All normal starts open the same resident view. Retain the old --demo alias.
if (( $# )) && [[ "$1" != --demo ]]; then
  exec ../municipal_reader/start.command "$@"
fi
origin=http://127.0.0.1:31990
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
if /usr/sbin/lsof -nP -iTCP:31990 -sTCP:LISTEN >/dev/null; then
  curl -fs --max-time 5 "$origin/app.js" | cmp -s app.js - || {
    echo "Another service is using port 31990."
    exit 1
  }
  open "$origin/"
  exit 0
fi
# Like the other preview, stay available when the Terminal window closes.
# The job lasts for this login session. No system-wide agent is installed.
if ! launchctl list local.igor.municipal-unified >/dev/null 2>&1; then
  launchctl submit -l local.igor.municipal-unified -- /usr/bin/python3 -B "$PWD/serve.py"
fi
for attempt in {1..40}; do
  if curl -fs --max-time 1 "$origin/app.js" | cmp -s app.js -; then
    open "$origin/"
    exit 0
  fi
  sleep 0.25
done
echo "The unified preview didn't answer on port 31990."
exit 1
