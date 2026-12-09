#!/bin/zsh
TASK_DIR="${0:A:h}"
export PYTHONDONTWRITEBYTECODE=1
website_python="${MUNICIPAL_WEBSITE_PYTHON:-"$TASK_DIR/../municipal_website/.venv/bin/python"}"
exec "$website_python" "$TASK_DIR/reference_poc.py" --open-browser "$@"
