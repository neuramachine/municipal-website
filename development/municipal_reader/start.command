#!/bin/zsh
set -eu
root="${0:A:h}"
# Leave a running older Reader alone. Prefer an explicit local port, then
# the normal Reader port, with a separate preview port if it is occupied.
ports=(8890 8893)
if [[ -n "${MUNICIPAL_READER_PORT:-}" ]]; then
  ports=("$MUNICIPAL_READER_PORT")
fi
for port in "${ports[@]}"; do
  [[ "$port" == <1-65535> ]] || exit 1
  export MUNICIPAL_READER_PORT="$port"
  origin="http://127.0.0.1:$port"
  if ! curl -s --max-time 4 "$origin/reader-health" >/dev/null; then
    break
  fi
  if curl -sf --max-time 4 "$origin/progress-timeline/" | grep -q 'id="reader-home"'; then
    python3 -B "$root/start.py" --check
    open "$origin/"
    exit 0
  fi
done
exec python3 -B -u "$root/start.py" --open
