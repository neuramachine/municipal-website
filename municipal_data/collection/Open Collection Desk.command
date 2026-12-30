#!/bin/zsh
# Run the local UI only. Starting a run requires an explicit action in the desk.
set -eu
cd "$(dirname "$0")"
dir="$PWD"
py="$dir/../expansion_2020/.runtime/bin/python"
url="http://127.0.0.1:8817"
path_suffix="/?simple"
export COLLECTION_SUPERVISED_AGENT=1
if [[ "${1:-}" == "--full" ]]; then
  path_suffix="/?full"
fi
function collection_desk_ready {
  curl -fsS --max-time 4 "$url/api/overview" 2>/dev/null | "$py" -c 'import json,sys;sys.exit(json.load(sys.stdin).get("service")!="municipal-collection")' 2>/dev/null
}
if collection_desk_ready; then
  open "$url$path_suffix"
  exit
fi
if lsof -nP -iTCP:8817 -sTCP:LISTEN >/dev/null; then
  echo "Another service owns port 8817. Nothing was stopped."
  exit 1
fi
mkdir -p "$dir/state"
nohup "$py" -Bu "$dir/collect.py" serve >>"$dir/state/desk.log" 2>&1 </dev/null &
for attempt in {1..160}; do
  if collection_desk_ready; then
    open "$url$path_suffix"
    exit
  fi
  sleep 0.5
done
echo "See $dir/state/desk.log for startup details."
exit 1
