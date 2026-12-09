#!/usr/bin/env bash
# Serve the website layout once the local data services are running.
set -eu
website_directory="$(cd "$(dirname "$0")" && pwd)"
website_python="${MUNICIPAL_WEBSITE_PYTHON:-"$website_directory/.venv/bin/python"}"
if [[ -z "${MUNICIPAL_WEBSITE_PYTHON:-}" && ! -x "$website_python" ]]; then
  website_python=python3
fi
exec "$website_python" -u "$website_directory/server.py" "$@"
