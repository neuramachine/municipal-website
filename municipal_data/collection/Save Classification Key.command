#!/bin/zsh
set -eu
cd "$(dirname "$0")"
exec ../expansion_2020/.runtime/bin/python -B classification_keys.py "$@"
