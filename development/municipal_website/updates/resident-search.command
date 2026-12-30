#!/bin/bash
# Trusted installation paths only. Read the current inclusion at each invocation.
set -eu
umask 077
site="$(cd "$(dirname "$0")" && pwd -P)"
project="$HOME/Desktop/projects/DocSegmantation"
root="$project/runs/website-updates"
code="$project/development/municipal_intelligence_refresh"
receiver="$HOME/.codex/worktrees/katzrin-dual/offline-evidence-delivery/development/municipal_website/updates/offline_search"
old="$root/research-evidence-atomic"
guards="$root/research-evidence-concurrency"
export R="$receiver"
export PYTHONPATH="$root/research-evidence-full:$receiver:$old/producer:$old:$guards/producer:$guards:$root/research-evidence-auto:$site:$site/..:$code:$code/decision_pipeline:$project:$project/.venv/lib/python3.14/site-packages:$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/lib/python3.14/site-packages"
cd "$site"
exec "$project/.venv/bin/python" -BP -m resident_rag "$@"
