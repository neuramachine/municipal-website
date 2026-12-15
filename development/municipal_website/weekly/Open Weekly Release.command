#!/bin/zsh
# A foreground timer only. Nothing is installed at login.
set -eu
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "$0")"
here="$PWD"
work="${WEEKLY_WORKSPACE:-$(cd ../../../.. && pwd)/weekly-release}"
url="http://127.0.0.1:32139/"
py=$(/usr/bin/python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["reader_python"])' "$work/config.json")
function weekly_release_ready {
  /usr/bin/curl -fsS --max-time 5 "${url}state" 2>/dev/null | "$py" -c 'import json,sys; sys.exit(not {"timer","ready","week","tests"}.issubset(json.load(sys.stdin)))' 2>/dev/null
}
if weekly_release_ready; then
  /usr/bin/open "$url"
  exit 0
fi
(
  for attempt in {1..24}; do
    if weekly_release_ready; then
      /usr/bin/open "$url"
      exit 0
    fi
    sleep 0.5
  done
) &
echo "Keep this window open while a collection is scheduled. Closing the browser tab is fine."
exec "$py" -B -u "$here/weekly.py" "$work"
