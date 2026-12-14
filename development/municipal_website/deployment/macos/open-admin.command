#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1
exec "${MUNICIPAL_PYTHON:-$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python}" local_rag.py --admin --open
