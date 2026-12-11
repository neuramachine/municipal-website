#!/bin/sh
set -eu

cd "${1:?Pass the verified cloud staging directory}"
if [ "$(cat status)" != verified ]; then
    printf '%s\n' 'Verify the staged release before starting the preview.' >&2
    exit 1
fi

export PYTHONHASHSEED=0
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$PWD/.playwright}"
exec flock -n preview.lock .venv/bin/python -B -u \
    site/development/municipal_website/deployment/cloud_preview.py preview-config.json
